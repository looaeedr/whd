from dataclasses import replace
import pytest
from copy import deepcopy
import tkinter as tk
from tkinter import filedialog, messagebox
import ezdxf
from ae_engine import manufacturing_api as api
from ae_engine.contracts import ManufacturingContext
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue2517_primary_saved_door_indicator_selected_export_tk import _saved_two_cell_snapshot, _install_dialog_captures

def test_primary_marked_head_only(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    callbacks=[]
    root.report_callback_exception=lambda *a: callbacks.append(tuple(map(str,a)))
    try:
        host=Phase6PrimaryApplication(root)
        root.update()
        src=_saved_two_cell_snapshot(host)
        src["door_layout_indicator_states"] = {}
        path=write_project(tmp_path/"two-saved-boxes.p6fold", {"schema":PROJECT_SCHEMA, "snapshot":src})
        assert host.load_phase6_project(path,open_designer=True)
        root.update_idletasks()
        root.update()
        designer=host.fold_designer_app
        save_path=tmp_path/"main-saved.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(save_path))
        save_errors=[]
        monkeypatch.setattr(messagebox, "showerror", lambda *a, **_kw: save_errors.append(a))
        assert host.save_phase6_project_as() == str(save_path) and not save_errors
        host.load_phase6_project(save_path,open_designer=True)
        root.update()
        designer=host.fold_designer_app
        from ae_engine.sheetmetal_geometry import Vec2
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
        designer.add_part("head");root.update()
        designer.activate_part("head");root.update()
        editor=host.open_part_hole_editor("head");root.update()
        callback=editor._manual_marking_place
        state=dict(zip(callback.__code__.co_freevars,(c.cell_contents for c in callback.__closure__)))["s"]
        assert state.manual_marking_draft.output_capability == "verified_normal"
        loc=state.manual_marking_draft.context.render_data.material.representative_point()
        state.manual_mark_length.set("8")
        editor._manual_marking_controls[0].invoke()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(loc.x+30,loc.y+20))
        host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y))
        root.update()
        assert any(api.is_manual_straight_mark(f) for f in state.live_context.feature_list)
        _actual_editor_confirm(editor);root.update()
        assert not editor.winfo_exists()
        from phase6_manufacturing_adapter import build_scene_payload_for_app
        def current_head():
            snapshot = current_workspace_marking_source(designer, host=host)
            payload = build_scene_payload_for_app(designer, "head")
            render = host._query_fold_designer_render_data("head", payload)
            receipt = api.open_selected_ordinary_marking_modal_source(
                snapshot, api.selected_normal_marking_inventory("head", render), "head")
            spec, _ = host._fold_designer_part_spec_from_payload("head", payload)
            return spec, render, receipt
        pre, pre_render, pre_receipt = current_head()
        marked=current_workspace_marking_source(designer,host=host)
        assert "head" in api.require_existing_normal_owner_marking_route(marked,{"head":True},ordinary=True)
        dest=tmp_path/"head-and-components.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **_:str(dest))
        assert host.save_phase6_project_as() == str(dest)
        host.load_phase6_project(dest,open_designer=True);root.update()
        designer=host.fold_designer_app
        assert "head" in api.require_existing_normal_owner_marking_route(current_workspace_marking_source(designer,host=host),{"head":True},ordinary=True)
        post, post_render, post_receipt = current_head()
        assert pre_receipt.owner_id == post_receipt.owner_id
        assert pre_receipt.source_sha256 == post_receipt.source_sha256
        assert pre_render.material.equals_exact(post_render.material, 0)
        checks=designer.output_export_checks
        wanted={"head"}
        for k,w in checks.items():
            if (k in wanted) != ("selected" in w.state()) and "disabled" not in w.state():
                w.invoke()
        chosen={k for k,w in checks.items() if "selected" in w.state()}
        assert chosen == wanted, chosen
        out=tmp_path/"components";out.mkdir()
        errs,infos,warns=_install_dialog_captures(monkeypatch,out)
        button=designer.output_export_button
        assert button.winfo_ismapped()
        button.invoke()
        root.update_idletasks()
        root.update()
        assert not callbacks
        names={p.name for p in out.glob("*.dxf")}
        assert not errs and not warns and len(names) == 1, (errs,warns,names)
        [head] = out.glob("*.dxf")
        doc = ezdxf.readfile(head)
        assert doc.units == 4 and not doc.audit().errors
        assert any(e.dxf.layer == "MARKING" for e in doc.modelspace())
        from tests.test_issue3414_saved_c_divider_marking import _raw
        baseline = tmp_path / "head-original.dxf"
        api.save_part_render_data_dxf(pre_render, baseline, verify_reopen=True)
        layers = {"CUTTING", "BEND", "BLIND_HOLE"}
        assert _raw(baseline, layers) == _raw(head, layers)
        original_ink = _raw(baseline, {"MARKING"})
        exported_ink = _raw(head, {"MARKING"})
        assert len(exported_ink) == len(original_ink) + 1
        for ink in original_ink:
            exported_ink.remove(ink)
        from math import dist
        ink, = exported_ink
        assert ink[0] == "LWPOLYLINE" and len(ink[2]) == 2
        assert dist(tuple(ink[2][0][:2]), tuple(ink[2][1][:2])) == pytest.approx(8)
        from hashlib import sha256
        before = {p.name:(sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in out.iterdir()}
        from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor
        changed = deepcopy(read_project(dest)["snapshot"])
        hole = CircleFeature(8.0, FeatureAnchor.PANEL_CENTER, Vec2(0, 0), layer="CUTTING", source_type="manual")
        changed.setdefault("part_features", {}).setdefault("head", []).append(hole)
        changed.setdefault("workspace", {}).setdefault("part_features", {}).setdefault("head", []).append(hole)
        changed_path = write_project(tmp_path / "changed.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": changed})
        changed = read_project(changed_path)["snapshot"]
        changed_spec = replace(post, holes=tuple(post.holes) + (hole,))
        changed_render = api.build_part_render_data(changed_spec, ManufacturingContext())
        changed_geometry = api.selected_normal_marking_inventory("head", changed_render)
        with pytest.raises(ValueError, match="ROOT_MARKING_SOURCE_STALE"):
            api.save_confirmed_workspace_owner_marking_dxf(
                "head", head, read_current=lambda: (changed, changed_geometry), overwrite=True)
        assert before == {p.name:(sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in out.iterdir()}
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_root_marking_stage_integrity_warning(tmp_path, monkeypatch, caplog):
    """Protect two verified ordinary endcaps through the real selected-DXF path."""
    from tests.test_issue3414_root_owner_marking_store import (
        test_native_same_store_two_boards_replay_edit_replace_and_legacy_clear,
    )
    test_native_same_store_two_boards_replay_edit_replace_and_legacy_clear(
        tmp_path, monkeypatch, caplog,
    )
