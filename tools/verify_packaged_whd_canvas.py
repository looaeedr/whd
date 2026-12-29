"""Verify a cleanly extracted Windows EXE opens a saved assembly by default."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile


def _fixture(folder: Path) -> Path:
    from ae_engine import WirePullBoxSpec, manufacturing_api as api
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project

    spec = WirePullBoxSpec(637, 411, 223, 4, model_name="拉線箱")
    opening = (900, 100, 960, 150)
    proposal = api.set_wire_pull_right_opening(
        api.propose_wire_pull_holes(spec), flat_bounds=opening,
    )
    saved = api.edit_wire_pull_right_flat_cover_source(
        api.build_wire_pull_project_snapshot(spec, proposal),
        enabled=True, cover_thickness_mm=4,
    )
    path = write_project(folder / "opening and right cover.p6fold",
                         {"schema": PROJECT_SCHEMA, "snapshot": saved})
    if api.project_wire_pull_opening_controls(read_project(path)["snapshot"])[1][1] != opening:
        raise RuntimeError("PACKAGED_CANVAS_FIXTURE_OPENING_MISSING")
    return Path(path)


def _wait_for_draw(process, runtime: Path):
    saw_session = False
    saw_scene = False
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"PACKAGED_CANVAS_EXE_EXITED: {process.returncode}")
        for session in sorted(runtime.glob("whd-embedded-canvas-*")):
            saw_session = True
            scene = session / "site" / "scene.json"
            saw_scene |= scene.is_file()
            try:
                if (session / "error").is_file():
                    raise RuntimeError("PACKAGED_CANVAS_WEBVIEW_ERROR: " +
                                       (session / "error").read_text(encoding="utf-8-sig"))
                if (session / "ready").is_file() and (
                        session / "ready").read_text(encoding="utf-8-sig") == "WebView2":
                    # The actual host grants ready only after its first WebGL draw.
                    return json.loads(scene.read_text(encoding="utf-8"))
            except FileNotFoundError:
                # The application can retire an old scene during startup.
                continue
        time.sleep(0.25)
    raise RuntimeError("PACKAGED_CANVAS_DID_NOT_DRAW_WITHOUT_OVERRIDE: "
                       f"session_created={saw_session}, scene_written={saw_scene}")


def main(archive: Path) -> None:
    if sys.platform != "win32":
        raise RuntimeError("PACKAGED_CANVAS_REQUIRES_WINDOWS")
    with tempfile.TemporaryDirectory(prefix="whd-extracted-exe-", ignore_cleanup_errors=True) as scratch:
        work = Path(scratch)
        extracted, runtime = work / "extracted", work / "runtime"
        runtime.mkdir()
        with ZipFile(archive) as zf:
            zf.extractall(extracted)
        folder = extracted / "WHD"
        fixture = _fixture(work)
        original = hashlib.sha256(fixture.read_bytes()).digest()
        env = {k: v for k, v in os.environ.items()
               if k.upper() not in {"WHD_EMBEDDED_CANVAS_ROOT", "PYTHONPATH", "PYTHONHOME",
                                    "TMPDIR", "TEMP", "TMP"}}
        env.update(TMPDIR=str(runtime), TEMP=str(runtime), TMP=str(runtime))
        # Run from outside both the checkout and the package like a file association.
        process = subprocess.Popen([str(folder / "WHD.exe"), str(fixture)], cwd=work, env=env)
        try:
            scene = _wait_for_draw(process, runtime)
            expected = ["box_body", "head", "tail", "lid", "right_flat_cover"]
            parts = scene.get("parts", [])
            if ([p["id"] for p in parts] != expected or
                    not all(p["triangles"] and p["flat"] for p in parts)):
                raise RuntimeError("PACKAGED_CANVAS_SAVED_ASSEMBLY_SCENE_MISMATCH")
            if hashlib.sha256(fixture.read_bytes()).digest() != original:
                raise RuntimeError("PACKAGED_CANVAS_CHANGED_SAVED_FIXTURE")
            print("PACKAGED_CANVAS_READY_WITHOUT_OVERRIDE parts=" + ",".join(expected))
        except RuntimeError:
            log = folder / "logs" / "runtime_error.log"
            if log.is_file():
                print(log.read_text(encoding="utf-8", errors="replace")[-12000:], flush=True)
            else:
                print("PACKAGED_CANVAS_NO_TK_RUNTIME_ERROR_LOG", flush=True)
            raise
        finally:
            for session in runtime.glob("whd-embedded-canvas-*"):
                if session.is_dir():
                    (session / "close").touch()
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m tools.verify_packaged_whd_canvas ARCHIVE.zip")
    main(Path(sys.argv[1]).resolve(strict=True))
