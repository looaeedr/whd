"""The ordinary marking owner must bind the same verified EndCap as DXF."""
from copy import deepcopy
import hashlib
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from gui import BoxCalculatorGUI, Phase6PrimaryApplication
from gui_modules.project.export_actions import export_selected_dxf
from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
from phase6_project_file import read_project
from phase6_manufacturing_adapter import (
    build_manufacturing_request, build_scene_payload_for_app,
    operator_finished_dimensions_for_app,
)
from tests.test_issue3414_root_owner_native_modal import _actual_editor_confirm
from tests.test_issue3414_scoped_marking_proto import _raw_write
from tests.test_issue2517_direct_door_partspec_original_source_engine_gate import _row
import fold_designer_bridge as bridge


def _head_request(app):
    request = build_manufacturing_request(
        app, scene_payload_builder=lambda key: build_scene_payload_for_app(app, key),
        render_data_provider=app._scene_query_callback,
        part_spec_provider=app._part_spec_query_callback,
        finished_dimensions_provider=lambda key=None: operator_finished_dimensions_for_app(app, key),
    )
    result = api.resolve_manufacturing_request(request)
    raw = next(part for part in request.parts if part.part_key == "head").render_data
    resolved = next(part for part in result.geometry.parts if part.part_key == "head").render_data
    solution = result.diagnostics.relief_solutions["head"]
    assert solution.verified and not solution.cut_polygon_2d.is_empty
    return raw, resolved, solution, result.geometry


def test_primary_head_marking_uses_verified_relief_and_rejects_real_relief_change(tmp_path, monkeypatch, caplog):
    row = _row()
    row.update(zl1=15.0, zl2=20.0, zr1=15.0, zr2=20.0, z_comp=-10.0,
               multi_door_enabled=False, existing_parts=["box_body", "head", "door"])
    original = _raw_write(tmp_path / "original.p6fold", row)
    failures = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, text, **kw: failures.append((title, text)))
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **kw: True)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(original))
        app.project_file_menu.invoke(0)
        root.update()
        app.activate_part("head")
        root.update()
        raw, resolved, solution, geometry = _head_request(app)
        unmarked = tmp_path / "unmarked.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(unmarked))
        app.project_file_menu.invoke(2)
        root.update()
        assert unmarked.is_file() and not failures, failures
        assert raw.material.wkb != resolved.material.wkb
        editor = host.open_part_hole_editor("head")
        root.update()
        assert editor is not None and not failures, failures
        callback = editor._manual_marking_place
        state = dict(zip(callback.__code__.co_freevars, (c.cell_contents for c in callback.__closure__)))['s']
        receipt = state.manual_marking_draft
        assert receipt.output_capability == "verified_normal"
        assert receipt.context.render_data.material.wkb == resolved.material.wkb
        assert tuple(receipt.context.render_data.fold_guides) == tuple(resolved.fold_guides)
        before_seal = receipt.source_sha256
        point = receipt.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        state.manual_mark_length.set("8")
        state.manual_mark_angle.set("82")
        editor._manual_marking_controls[0].invoke()
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        mark, = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not failures, failures
        snapshot = current_workspace_marking_source(app)
        owner = api.resolve_workspace_physical_root_owner(snapshot, "head")
        record = deepcopy(api.read_workspace_marking_owner_record(snapshot, owner))
        assert record["source_sha256"] == before_seal
        assert record["features"] == (mark,)
        saved = tmp_path / "saved.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(saved))
        app.project_file_menu.invoke(2)
        root.update()
        assert not failures and saved.is_file(), failures
        saved_sha = hashlib.sha256(saved.read_bytes()).hexdigest()
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(saved))
        app.project_file_menu.invoke(0)
        root.update()
        assert host.fold_designer_app is app and not failures, failures
        raw2, resolved2, solution2, geometry2 = _head_request(app)
        assert raw2.material.wkb == raw.material.wkb
        assert resolved2.material.wkb == resolved.material.wkb
        assert solution2.cut_polygon_2d.wkb == solution.cut_polygon_2d.wkb
        assert api.read_workspace_marking_owner_record(read_project(saved)["snapshot"], owner) == record
        assert api.open_selected_ordinary_marking_modal_source(
            current_workspace_marking_source(app), geometry2, "head").source_sha256 == before_seal
        saved_snapshot = read_project(saved)["snapshot"]
        detached_receipt = api.open_selected_ordinary_marking_modal_source(
            saved_snapshot, api.resolve_saved_endcap_copy_geometry(saved_snapshot, "head"), "head",
        )
        assert detached_receipt.source_sha256 == before_seal
        assert api.open_workspace_owner_marking_draft(saved_snapshot, detached_receipt).saved_marks == (mark,)
        stale = deepcopy(saved_snapshot)
        stale["w"] += 1.0
        stale_receipt = api.open_selected_ordinary_marking_modal_source(
            stale, api.resolve_saved_endcap_copy_geometry(stale, "head"), "head",
        )
        with pytest.raises(ValueError, match="ROOT_MARKING_SOURCE_STALE"):
            api.open_workspace_owner_marking_draft(stale, stale_receipt)
        flags = ("z", "head", "tail", "door", "base_plate", "ib", "ib_door")
        legacy_root = tk.Toplevel(root)
        legacy_root.withdraw()
        try:
            legacy = BoxCalculatorGUI(legacy_root)
            legacy.load_phase6_project(unmarked, open_designer=False)
            assert getattr(legacy, "fold_designer_app", None) is None
            assert legacy.assembly_relief_state.get("enabled") is True
            for key in flags:
                getattr(legacy, f"export_{key}_var").set(key == "head")
            legacy_out = tmp_path / "legacy"
            legacy_out.mkdir()
            monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(legacy_out))
            export_selected_dxf(legacy)
            assert not failures, failures
            legacy_path, = legacy_out.glob("*.dxf")
            legacy_dxf = ezdxf.readfile(legacy_path)
            assert legacy_dxf.units == 4 and not legacy_dxf.audit().errors
            msp = legacy_dxf.modelspace()
            exterior, hole = sorted(
                msp.query('LWPOLYLINE[layer=="CUTTING"]'), key=len, reverse=True,
            )
            assert exterior.closed and len(exterior) == 17
            assert hole.closed and len(hole) == 4
            assert len(msp.query('CIRCLE[layer=="CUTTING"]')) == 3
            assert len(msp.query('LINE[layer=="BEND"]')) == 5
            before = (hashlib.sha256(legacy_path.read_bytes()).hexdigest(), legacy_path.stat().st_mtime_ns)

            legacy.load_phase6_project(saved, open_designer=False)
            for key in flags:
                getattr(legacy, f"export_{key}_var").set(key == "head")
            assert legacy.receiving_dxf_group_mode_var.get() == "ALL"
            formal = tmp_path / "saved-head-output"
            formal.mkdir()
            formal_path = formal / "head.dxf"
            formal_path.write_bytes(legacy_path.read_bytes())

            def state(path):
                return (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)

            requested = []
            monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: requested.append(kw) or str(formal))
            old_formal = state(formal_path)
            original_saved = saved.read_bytes()
            monkeypatch.setattr(messagebox, "askyesno", lambda *args, **kw: False)
            export_selected_dxf(legacy)
            assert len(requested) == 1 and not failures and state(formal_path) == old_formal, failures

            monkeypatch.setattr(messagebox, "askyesno", lambda *args, **kw: True)
            export_selected_dxf(legacy)
            assert len(requested) == 2 and not failures, failures
            assert list(formal.iterdir()) == [formal_path]
            normal = ezdxf.readfile(formal_path)
            assert normal.units == 4 and not normal.audit().errors
            shape = max(normal.modelspace().query('LWPOLYLINE[layer=="CUTTING"]'), key=len)
            xvalues, yvalues = zip(*shape.get_points("xy"))
            assert (max(xvalues) - min(xvalues), max(yvalues) - min(yvalues)) == pytest.approx((822.0, 400.0))
            line, = normal.modelspace().query('LWPOLYLINE[layer=="MARKING"]')
            assert tuple(map(tuple, line.get_points("xy"))) == tuple((p.x, p.y) for p in mark.points)

            old_formal = state(formal_path)
            def change_saved_file(*args, **kwargs):
                saved.write_bytes(original_saved + b"\n")
                return True
            monkeypatch.setattr(messagebox, "askyesno", change_saved_file)
            export_selected_dxf(legacy)
            assert any("\u5b58\u6a94\u4f86\u6e90\u5df2\u8b8a\u66f4" in text for _, text in failures)
            assert "VAULT_SAVED_HEAD_EXPORT_SOURCE_CHANGED" not in str(failures)
            assert "VAULT_SAVED_HEAD_EXPORT_SOURCE_CHANGED" in caplog.text
            caplog.clear()
            assert state(formal_path) == old_formal
            failures.clear()
            saved.write_bytes(original_saved)

            changed = []
            def replace_approved_target(*args, **kwargs):
                other = ezdxf.readfile(legacy_path)
                other.saveas(formal_path)
                changed.append(state(formal_path))
                return True
            monkeypatch.setattr(messagebox, "askyesno", replace_approved_target)
            export_selected_dxf(legacy)
            assert any("\u76ee\u7684\u6a94\u6848\u5df2\u8b8a\u66f4" in text for _, text in failures)
            assert "WHD_DXF_DESTINATION_CHANGED" not in str(failures)
            assert "WHD_DXF_DESTINATION_CHANGED" in caplog.text
            caplog.clear()
            assert changed == [state(formal_path)]
            failures.clear()

            def change_head_corner():
                legacy.workspace_controller.set_active_part("head")
                legacy.select_manual_corner("bottom")
                if not legacy._manual_corner_parameters_unlocked("head"):
                    legacy.manual_corner_param_lock_button.invoke()
                root.update()
                assert legacy._current_manual_corner_part_key() == "head"
                assert legacy._manual_corner_parameters_editable("head")
                before_corner = deepcopy(legacy._serialize_manual_corner_state()["head"])
                legacy.manual_corner_amount_var.set("0.75")
                legacy.on_manual_corner_parameter_changed()
                root.update()
                after_corner = legacy._serialize_manual_corner_state()["head"]
                assert after_corner != before_corner
                assert after_corner["bottom_left"]["amount_t"] == 0.75
                assert getattr(legacy, "fold_designer_app", None) is None

            def reload_saved_head():
                legacy.load_phase6_project(saved, open_designer=False)
                for key in flags:
                    getattr(legacy, f"export_{key}_var").set(key == "head")

            change_head_corner()
            previous_count = len(requested)
            monkeypatch.setattr(messagebox, "askyesno", lambda *a, **kw: True)
            export_selected_dxf(legacy)
            assert len(requested) == previous_count, "unsaved corner must not reach chooser"
            assert any("\u5b58\u6a94\u4f86\u6e90\u5df2\u8b8a\u66f4" in text for _, text in failures)
            assert "VAULT_SAVED_HEAD_EXPORT_SOURCE_CHANGED" not in str(failures)
            assert "VAULT_SAVED_HEAD_EXPORT_SOURCE_CHANGED" in caplog.text
            caplog.clear()
            assert changed == [state(formal_path)]
            print("unsaved head corner changed to 0.75T; rejected before chooser, old DXF intact", flush=True)
            failures.clear()
            reload_saved_head()

            late_calls = []
            def change_corner_after_approval(*args, **kwargs):
                change_head_corner()
                late_calls.append(True)
                return True
            monkeypatch.setattr(messagebox, "askyesno", change_corner_after_approval)
            export_selected_dxf(legacy)
            assert late_calls == [True]
            assert any("\u5b58\u6a94\u4f86\u6e90\u5df2\u8b8a\u66f4" in text for _, text in failures)
            assert "VAULT_SAVED_HEAD_EXPORT_SOURCE_CHANGED" not in str(failures)
            assert "VAULT_SAVED_HEAD_EXPORT_SOURCE_CHANGED" in caplog.text
            caplog.clear()
            assert changed == [state(formal_path)]
            print("head corner changed during overwrite approval; rejected, old DXF intact", flush=True)
            failures.clear()
            reload_saved_head()
            monkeypatch.setattr(messagebox, "askyesno", lambda *a, **kw: True)

            prior_relief = deepcopy(legacy.assembly_relief_state)
            assert prior_relief.get("enabled") is True
            legacy.assembly_relief_state = {**prior_relief, "enabled": False}
            previous_count = len(requested)
            export_selected_dxf(legacy)
            assert len(requested) == previous_count
            assert any("\u51fa\u5716\u8a2d\u5b9a\u5df2\u8b8a\u66f4" in text for _, text in failures)
            assert "VAULT_SAVED_HEAD_EXPORT_CONTROLS_CHANGED" not in str(failures)
            assert "VAULT_SAVED_HEAD_EXPORT_CONTROLS_CHANGED" in caplog.text
            caplog.clear()
            assert changed == [state(formal_path)]
            failures.clear()
            legacy.assembly_relief_state = prior_relief

            legacy.export_door_var.set(True)
            previous_count = len(requested)
            export_selected_dxf(legacy)
            assert len(requested) == previous_count
            assert any("\u4e0d\u7b26\u5408\u539f\u677f\u4ef6\u7684\u6b63\u5f0f\u51fa\u5716\u689d\u4ef6" in text for _, text in failures)
            assert "ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED" not in str(failures)
            assert "ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED" in caplog.text
            caplog.clear()
            assert changed == [state(formal_path)]
            assert state(legacy_path) == before
            assert hashlib.sha256(saved.read_bytes()).hexdigest() == saved_sha
            failures.clear()
            monkeypatch.setattr(messagebox, "askyesno", lambda *args, **kw: True)
        finally:
            legacy_root.destroy()
        for key in flags:
            getattr(host, f"export_{key}_var").set(key == "head")
        out = tmp_path / "out"
        out.mkdir()
        monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(out))
        export_selected_dxf(host)
        assert not failures, failures
        path, = out.glob("*.dxf")
        dxf = ezdxf.readfile(path)
        assert dxf.units == 4 and not dxf.audit().errors
        ink, = dxf.modelspace().query('LWPOLYLINE[layer=="MARKING"]')
        assert tuple(map(tuple, ink.get_points("xy"))) == tuple((p.x, p.y) for p in mark.points)
        prior = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir()}

        # Actual operator assembly transaction: same raw sheet, another
        # verified Registry rule and different physical relief. No synthetic
        # cut, changed rounding, or re-sealing is permitted.
        app.assembly_type_var.set("嵌入")
        bridge._phase6_on_assembly_type_selected(app)
        root.update()
        raw3, resolved3, solution3, geometry3 = _head_request(app)
        assert raw3.material.wkb == raw2.material.wkb
        assert solution3.rule_id != solution2.rule_id
        assert not solution3.cut_polygon_2d.equals(solution2.cut_polygon_2d)
        assert not resolved3.material.equals(resolved2.material)
        current = current_workspace_marking_source(app)
        assert api.read_workspace_marking_owner_record(current, owner) == record
        assert api.open_selected_ordinary_marking_modal_source(current, geometry3, "head").source_sha256 != before_seal
        assert host.open_part_hole_editor("head") is None
        assert any("ROOT_MARKING_SOURCE_STALE" in str(text) for _, text in failures), failures
        failures.clear()
        export_selected_dxf(host)
        assert any("ROOT_MARKING_SOURCE_STALE" in str(text) for _, text in failures), failures
        assert api.read_workspace_marking_owner_record(current_workspace_marking_source(app), owner) == record
        assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir()} == prior
        assert hashlib.sha256(saved.read_bytes()).hexdigest() == saved_sha
        print("verified relief source preserved", solution.rule_id, before_seal,
              "changed rule rejected", solution3.rule_id, "raw unchanged; DXF SHA256", prior)
    finally:
        root.destroy()
