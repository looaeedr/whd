"""Opt-in embedded presentation of an already rendered native assembly."""
import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

from gui_modules.application.embedded_wire_pull_canvas import (
    EmbeddedCanvas,
    rendered_assembly_payload,
)


_VAULT = "金庫型"
_RECEIVING = "受電箱"


class NativeAssemblyCanvas(EmbeddedCanvas):
    def __init__(self, app, renderer, row, config):
        self.app = app
        self.renderer = renderer
        owner = SimpleNamespace(axis=app.renderer.ax3d, status=tk.StringVar(master=row))
        super().__init__(owner, row, config)
        ttk.Label(row, textvariable=owner.status, wraplength=260).pack(side="left", padx=4)

    def _session_context(self):
        host = getattr(getattr(self.app, "_scene_query_callback", None), "__self__", None)
        controller = getattr(host, "project_controller", None)
        signature = getattr(self.app, "_phase6_last_resolved_manufacturing_signature", None)
        if controller is None or not signature:
            return None
        path = getattr(controller, "project_path", None)
        family = self.app.baseline_model_var.get()
        if family == _RECEIVING:
            snapshot = getattr(self.app, "_phase6_input_snapshot", None)
            if not isinstance(snapshot, dict) or snapshot.get("active_mode", "set_bay") != "set_bay":
                return None
            selection = snapshot.get("_receiving_runtime_selection")
            if not isinstance(selection, dict):
                return None
            identity = (selection.get("set_id"), selection.get("bay_id"))
            if not all(isinstance(value, str) and value.strip() == value and value for value in identity):
                return None
            return (controller.project_load_epoch, str(path) if path is not None else None, str(signature), identity)
        if family == _VAULT:
            return (controller.project_load_epoch, str(path) if path is not None else None, str(signature))
        return None

    def _candidate(self):
        app = self.app
        renderer = self.renderer
        scheduler = getattr(app, "_phase6_update_scheduler", None)
        context = self._session_context()
        if (app.baseline_model_var.get() not in (_VAULT, _RECEIVING)
                or getattr(app, "_phase6_3d_display_mode", None) != "assembly"
                or not getattr(app, "preview_3d_enabled", False)
                or getattr(app, "_phase6_committed_source_result", None) is not None
                or getattr(app, "_phase6_pending_settings", None)
                or any(getattr(scheduler, key, None) for key in ("dirty", "staged", "depth", "_flushing"))
                or renderer.cutting_mesh_error or context is None
                or renderer.embedded_assembly_context != context):
            return None
        return renderer.embedded_assembly_frame

    def _encode_candidate(self, frame):
        if self.app.baseline_model_var.get() == _RECEIVING:
            from gui_modules.application.embedded_receiving_canvas import receiving_embedded_rows

            captured = self.renderer.embedded_assembly_context
            current = self._session_context()
            if captured is None or current is None or len(captured) != 4 or len(current) != 4:
                raise ValueError("RECEIVING_EMBEDDED_SCOPE_UNVERIFIED")
            return rendered_assembly_payload(receiving_embedded_rows(
                frame, request=frame[0], expected_identity=captured[3], current_identity=current[3],
                expected_source_token=captured, current_source_token=current,
                native_display_identity=captured[3],
            ))
        from gui_modules.application.embedded_vault_canvas import (
            VaultCanvasContext,
            select_vault_canvas_frame,
        )

        epoch, _path, signature = self._session_context()
        request = frame[0]
        visible = request.render_data.visible_part_keys
        context = VaultCanvasContext(
            family=self.app.baseline_model_var.get(),
            mode=self.app._phase6_3d_display_mode,
            project_epoch=epoch,
            source_signature=signature,
            visibility_signature=(None if visible is None else tuple(visible),),
        )
        return rendered_assembly_payload(select_vault_canvas_frame(
            frame, captured_context=context, current_context=context,
        ))


def install_vault_assembly_canvas(app, renderer):
    config = os.environ.get("WHD_EMBEDDED_CANVAS_ROOT")
    panel = getattr(app, "_phase6_assembly_panel_owner", None)
    if sys.platform != "win32" or not config or panel is None:
        return None
    row = ttk.Frame(panel.host)
    canvas = NativeAssemblyCanvas(app, renderer, row, Path(config))
    renderer.embedded_assembly_context_provider = canvas._session_context

    def update_family(*_):
        supported = app.baseline_model_var.get() in (_VAULT, _RECEIVING)
        canvas.close()
        renderer.embedded_assembly_frame = None
        renderer.embedded_assembly_context = None
        renderer.capture_embedded_assembly = supported
        if supported:
            row.pack(side="top", fill="x", before=panel.canvas.master)
        else:
            row.pack_forget()

    trace = app.baseline_model_var.trace_add("write", update_family)
    row.bind("<Destroy>", lambda _event: app.baseline_model_var.trace_remove("write", trace), add="+")
    update_family()
    app._phase6_vault_canvas_trial = canvas
    return canvas
