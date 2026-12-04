"""Native parameter lock and canonical endcap geometry across known Families."""
from copy import deepcopy
from pathlib import Path

import pytest

from tests.test_issue3414_scoped_marking_proto import _raw_write, _real_source, _resize


@pytest.mark.parametrize("model", ["金庫型", "受電箱"])
def test_native_known_endcap_corner_amount_tracks_material_and_reloads(model, tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from phase6_project_file import read_project
    from phase6_manufacturing_adapter import build_scene_payload_for_app
    from ae_engine import manufacturing_api as api
    import gui

    if model == "金庫型":
        source = Path(__file__).parent / "fixtures/vault_overlay_w400_t2_fw25.p6fold"
    else:
        original = _resize(_real_source(), 1)
        original["existing_parts"] = ["box_body", "head", "base_plate"]
        source = _raw_write(tmp_path / "receiving.p6fold", original)

    original_bytes = source.read_bytes()
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors = []
    monkeypatch.setattr(root, "report_callback_exception", lambda *args: errors.append(args))
    monkeypatch.setattr(messagebox, "showerror", lambda title, message, **kw: errors.append(message))
    try:
        host = gui.Phase6PrimaryApplication(root)
        def pump():
            root.update_idletasks()
            root.update()
            assert not errors, errors

        def open_project(path):
            monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(path))
            host.fold_designer_app.project_file_menu.invoke(0)
            pump()
            app = host.fold_designer_app
            app.activate_part("head")
            pump()
            assert app.designer_workspace.active_part == "head"
            return app

        def geometry(app):
            payload = build_scene_payload_for_app(app, "head")
            spec, context = host._fold_designer_part_spec_from_payload("head", payload)
            assert spec.model_name == model
            rendered = api.build_operator_part_render_data(spec, context)
            return spec, rendered

        app = open_project(source)
        before_spec, before = geometry(app)
        before_row = before_spec.corner_policy.bottom_left
        assert not app.corner_amount_vars
        original_state = deepcopy(app._phase6_corner_state)
        app.parameter_lock_button.invoke()
        pump()
        assert app._phase6_corner_state == original_state
        assert geometry(app)[1].material.equals(before.material)
        if model == "受電箱":
            # BOTTOM = WRAP uses the certified U/V reserves, not CROSS amount_t.
            assert before.metadata["receiving_bottom_relief_rule"]["rule_id"]
            assert not {"bottom", "bottom_left", "bottom_right"} & app.corner_amount_vars.keys()
            var = app.bottom_wrap_reserve_u_var
            rows = app.bottom_wrap_widget
            edited = "3.5"
        else:
            target = "bottom" if "bottom" in app.corner_amount_vars else "bottom_left"
            var = app.corner_amount_vars[target]
            rows = app.corner_detail_frames[target]
            edited = "0.75"

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        entry = next(widget for widget in descendants(rows)
                     if isinstance(widget, ttk.Entry)
                     and str(widget.cget("textvariable")) == str(var))
        entry.focus_force()
        pump()
        entry.delete(0, "end")
        entry.insert(0, edited)
        entry.event_generate("<Return>")
        pump()
        changed_spec, changed = geometry(app)
        print(model, "blank area", before.material.area, "→", changed.material.area, flush=True)
        assert changed_spec.corner_policy.top_left == before_spec.corner_policy.top_left
        assert changed_spec.corner_policy.top_right == before_spec.corner_policy.top_right
        if model == "金庫型":
            assert changed_spec.corner_policy.bottom_left.type_id == before_row.type_id
            assert changed_spec.corner_policy.bottom_left.amount_t == float(edited)
        else:
            assert changed_spec.corner_policy.bottom_left == before_row
        assert not before.material.equals(changed.material)
        saved = tmp_path / "edited.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(saved))
        app.project_file_menu.invoke(2)
        pump()
        snapshot = read_project(saved)["snapshot"]
        if model == "金庫型":
            assert snapshot["corner_state"]["head"]["bottom_left"]["amount_t"] == float(edited)
        else:
            assert api.resolve_endcap_bottom_wrap(snapshot, "head")["reserve_u"] == float(edited)
        reopened = open_project(saved)
        reopened_spec, reopened_result = geometry(reopened)
        assert reopened_spec.corner_policy == changed_spec.corner_policy
        assert reopened_result.material.equals(changed.material)
        assert source.read_bytes() == original_bytes
    finally:
        root.destroy()
