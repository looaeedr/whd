"""Accelerated Windows canvas display. Consumes a committed Engine scene, never edits it."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk


def _point(v):
    return (v.x, v.y)


def _drawing(primitive):
    # The already-resolved scene is the authority. Do not rebuild from dimensions.
    out = {"layer": primitive.layer}
    if hasattr(primitive, "points"):
        return dict(out, kind="path", points=[_point(v) for v in primitive.points],
                    closed=primitive.closed)
    if hasattr(primitive, "p1") and hasattr(primitive, "p2"):
        return dict(out, kind="path", points=[_point(primitive.p1), _point(primitive.p2)])
    if hasattr(primitive, "radius"):
        return dict(out, kind="circle", center=_point(primitive.center), radius=primitive.radius)
    if hasattr(primitive, "text") and hasattr(primitive, "insert"):
        return dict(out, kind="text", center=_point(primitive.insert),
                    text=primitive.text, size=primitive.char_height)
    raise ValueError("Unsupported Engine drawing primitive")


def _payload(geometry):
    rows = []
    seen = set()
    for part in geometry.parts:
        key = part.part_key
        if key in seen or not part.formed_world_triangles or not part.render_data.scene.primitives:
            raise ValueError("Incomplete Engine display geometry")
        seen.add(key)
        rows.append({"id": key, "triangles": part.formed_world_triangles,
                     "flat": [_drawing(p) for p in part.render_data.scene.primitives]})
    if not rows:
        raise ValueError("No Engine display geometry")
    return json.dumps({"parts": rows}, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def rendered_assembly_payload(rows):
    """Serialize display rows without recalculating or granting DXF eligibility."""
    parts, auxiliary, seen = [], [], set()
    for key, label, scene, triangles, selectable in rows:
        if not isinstance(key, str) or not key or key in seen or not triangles:
            raise ValueError("Incomplete or ambiguous native display row")
        seen.add(key)
        row = {"id": key, "label": str(label), "triangles": triangles}
        if selectable is True:
            if scene is None or not scene.primitives:
                raise ValueError("Physical display row has no matching drawing")
            parts.append(dict(row, flat=[_drawing(p) for p in scene.primitives]))
        elif selectable is False and scene is None:
            auxiliary.append(row)
        else:
            raise ValueError("Render-only row cannot be a physical drawing")
    if not parts:
        raise ValueError("No selectable native display rows")
    return json.dumps({"parts": parts, "auxiliary": auxiliary},
                      ensure_ascii=True, allow_nan=False, separators=(",", ":"))


_RUNTIME_FILES = (
    "WhdCanvasHost.exe",
    "Microsoft.Web.WebView2.Core.dll",
    "WebView2Loader.dll",
    "site/index.html",
    "site/viewer.js",
)


def embedded_canvas_root():
    """Locate the shipped runtime without depending on the working directory."""
    if sys.platform != "win32":
        return None
    override = os.environ.get("WHD_EMBEDDED_CANVAS_ROOT")
    app_root = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2]
    )
    root = Path(override) if override else app_root / "integrations" / "embedded_canvas" / "dist"
    try:
        root = root.resolve(strict=True)
        return root if all((root / file).is_file() for file in _RUNTIME_FILES) else None
    except (OSError, RuntimeError):
        return None


def install_embedded_canvas(owner, row):
    config = embedded_canvas_root()
    return EmbeddedCanvas(owner, row, config) if config is not None else None


class EmbeddedCanvas:
    def __init__(self, owner, row, config):
        self.owner = owner
        self.config = config
        self.session = None
        self._auto_enabled = True
        self._sync_pending = False
        self._opening = False
        self._committed_draw = False
        self.button = ttk.Button(row, text="加速畫布", command=self.toggle)
        self.button.pack(side="left")
        self.button.bind("<Destroy>", lambda _event: self.close(), add="+")
        self.button.bind("<Map>", self._on_controls_mapped, add="+")

    def _on_controls_mapped(self, _event):
        # Loading a saved project can commit and draw before the controls map.
        # Keep that draw eligible for the first map, but never a detached view.
        if self._committed_draw:
            self.sync_after_native_draw()

    def toggle(self):
        if self.session is not None:
            self._auto_enabled = False
            self.close()
        else:
            self._auto_enabled = True
            self.open()

    def sync_after_native_draw(self, *, committed=True):
        """Prefer the current committed assembly after Tk finishes the redraw."""
        self._committed_draw = committed
        if not committed:
            self.close()
            return
        if self._sync_pending or self._opening or (not self._auto_enabled and self.session is None):
            return
        try:
            self._sync_pending = True
            self.button.after_idle(self._sync_display)
        except tk.TclError:
            self._sync_pending = False

    def _sync_display(self):
        try:
            if not self._committed_draw or not self.button.winfo_viewable():
                self.close()
                return
            widget = self.owner.axis.figure.canvas.get_tk_widget()
            if not widget.winfo_viewable():
                self.close()
                return
            if self.session is not None and not self._session_is_current(self.session):
                self.close()
            if self.session is None and self._auto_enabled and self._candidate() is not None:
                self.open()
        except tk.TclError:
            self.close()
        finally:
            self._sync_pending = False

    def _session_is_current(self, session):
        widget, committed, previous_source = session[3]
        return (self._candidate() is committed and self._session_context() == previous_source
                and self.owner.axis.figure.canvas.get_tk_widget() is widget)

    def _candidate(self):
        app = self.owner.designer
        snapshot = self.owner.controller.committed_snapshot() or {}
        standard = snapshot.get("wire_pull_standard", {})
        if (getattr(app, "_phase6_3d_display_mode", None) != "assembly"
                or standard.get("version") not in (1, 4, 5)
                or self.owner._preview is not None
                or getattr(self.owner, "_pending_part_fold_edit", None) is not None
                or self.owner._dirty
                or getattr(app, "_phase6_committed_source_result", None) is None):
            return None
        return app._phase6_committed_source_result

    def _session_context(self):
        return self.owner.controller.committed_snapshot()

    def _encode_candidate(self, committed):
        return _payload(committed.geometry)

    def open(self):
        if self._opening or self.session is not None:
            return
        committed = self._candidate()
        if committed is None:
            self.owner.status.set("加速畫布只接受已確認的組合體，請先退出其他預覽。")
            return
        tmp = None
        frame = None
        self._opening = True
        try:
            host = self.config / "WhdCanvasHost.exe"
            site = self.config / "site"
            if not all(item.is_file() for item in (host, site / "index.html", site / "viewer.js")):
                raise ValueError("找不到加速畫布元件。")
            widget = self.owner.axis.figure.canvas.get_tk_widget()
            if not widget.winfo_viewable():
                raise ValueError("組合圖目前不可見。")
            payload = self._encode_candidate(committed)
            tmp = Path(tempfile.mkdtemp(prefix="whd-embedded-canvas-"))
            webroot = tmp / "site"
            webroot.mkdir()
            for name in ("index.html", "viewer.js"):
                shutil.copyfile(site / name, webroot / name)
            (webroot / "scene.json").write_text(payload, encoding="utf-8")
            # Keep the native display usable while the mapped host starts.
            frame = tk.Frame(widget.master, bg="#0d1929", bd=0, highlightthickness=0)
            frame.place(in_=widget, x=0, y=0, relwidth=1, relheight=1)
            frame.lower(widget)
            token = (widget, committed, self._session_context())
            proc = subprocess.Popen([str(host.resolve()), str(frame.winfo_id()), str(os.getpid()), str(tmp)],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            self.session = (tmp, frame, proc, token)
            self.button.configure(text="切回原畫布")
            self.owner.status.set("加速畫布啟動中。")
            self._poll(self.session, time.monotonic() + 15, False)
        except (AttributeError, OSError, TypeError, ValueError, tk.TclError) as exc:
            self._auto_enabled = False
            if self.session is not None:
                self.close()
            else:
                if frame is not None:
                    frame.destroy()
                if tmp is not None:
                    shutil.rmtree(tmp, ignore_errors=True)
            self.owner.status.set("加速畫布未啟動，保留原畫布：" + str(exc))
        finally:
            self._opening = False

    def _poll(self, session, deadline, was_ready):
        if session is not self.session:
            return
        tmp, frame, proc, (widget, _, _) = session
        if not self._session_is_current(session):
            self.close("來源或檢視已變更，已切回原畫布。")
            return
        try:
            if proc.poll() is not None or (tmp / "error").exists():
                self._auto_enabled = False
                self.close("加速畫布無法啟動或已中斷，已切回原畫布。")
                return
            ready = (tmp / "ready").is_file()
            if not ready and time.monotonic() > deadline:
                self._auto_enabled = False
                self.close("加速畫布啟動逾時，已切回原畫布。")
                return
            if ready and not was_ready:
                frame.lift(widget)
                self.owner.status.set("加速畫布：唯讀檢視。若要套蓋或編輯，請先切回原畫布。")
            frame.after(170, lambda: self._poll(session, deadline, ready))
        except (OSError, tk.TclError):
            self._auto_enabled = False
            self.close()

    def close(self, message=None):
        session, self.session = self.session, None
        if session is None:
            return
        tmp, frame, proc, _ = session
        try:
            (tmp / "close").touch()
        except OSError:
            pass
        for action in (frame.destroy, lambda: self.button.configure(text="加速畫布")):
            try:
                action()
            except tk.TclError:
                pass
        if message:
            self.owner.status.set(message)

        # Never block Tk waiting for another UI process.
        import threading

        def release():
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    return
            for _ in range(20):
                try:
                    shutil.rmtree(tmp)
                    return
                except FileNotFoundError:
                    return
                except OSError:
                    time.sleep(.15)

        threading.Thread(target=release, daemon=True).start()
