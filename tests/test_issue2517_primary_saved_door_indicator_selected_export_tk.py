"""#2517: actual Primary Main Save/Open -> attached Designer -> selected DXF."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.drawing_annotation_layout import annotate_quantity_render_data
from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from gui_modules.project import export_actions
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _has_tk_display() -> bool:
    return (
        os.name == "nt"
        or sys.platform == "darwin"
        or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    )


pytestmark = pytest.mark.skipif(
    not _has_tk_display(), reason="requires a real Tk display (run on R5 or under Xvfb)"
)


def _saved_two_cell_snapshot(host):
    """Start from the running Primary app's canonical snapshot, then add saved inputs."""
    from phase6_fold_profiles import build_box_body_profile

    snapshot = deepcopy(host._compose_phase6_project_snapshot_from_main_gui())
    values = {
        "model": "金庫型",
        "w": 970.0,
        "h": 1110.0,
        "d": 350.0,
        "t": 2.0,
        "fw": 25.0,
        "door_gap_w": 3.5,
        "door_gap_h": 3.5,
        "door_fold_l": 12.0,
        "door_fold_r": 12.0,
        "door_fold_t": 12.0,
        "door_fold_b": 12.0,
    }
    snapshot.update(values)
    settings = deepcopy(snapshot.get("settings") or {})
    for key, value in values.items():
        if key in settings:
            settings[key] = value
    snapshot["settings"] = settings
    snapshot["multi_door_enabled"] = True
    snapshot["door_layout_columns"] = [[970.0, [550.0, 560.0]]]
    snapshot["door_layout_indicator_states"] = api.project_operator_door_layout_indicator_snapshot_states({
        "0:0": {
            "mode": "indicator_box", "layers": 1, "groups": [2],
            "offset_x": -25.0, "offset_y": 20.0, "is_box_dist": False,
        },
        "0:1": {
            "mode": "indicator", "layers": 1, "groups": [3],
            "offset_x": 30.0, "offset_y": -20.0, "is_box_dist": False,
        },
    })
    features = {
        "door_c1_r1": [CircleFeature(
            10.0, FeatureAnchor.PANEL_CENTER, Vec2(-40.0, 30.0),
            layer="CUTTING", source_type="manual",
        )],
        "door_c1_r2": [CircleFeature(
            14.0, FeatureAnchor.PANEL_CENTER, Vec2(45.0, -35.0),
            layer="CUTTING", source_type="manual",
        )],
    }
    snapshot["part_features"] = deepcopy(features)
    snapshot["existing_parts"] = ["box_body", "door"]
    snapshot["active_part"] = "box_body"
    workspace = deepcopy(snapshot.get("workspace") or {})
    workspace.update({
        "existing_parts": ["box_body", "door"],
        "active_part": "box_body",
        "part_features": deepcopy(features),
    })
    snapshot["workspace"] = workspace
    profile = build_box_body_profile(snapshot)
    snapshot["box_body_profile"] = deepcopy(profile)
    workspace["box_body_profile"] = deepcopy(profile)
    return snapshot


def _fingerprint(path: Path):
    return sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


def _install_dialog_captures(monkeypatch, folder):
    errors, infos, warnings = [], [], []
    monkeypatch.setattr(export_actions.filedialog, "askdirectory", lambda **_kw: str(folder))
    monkeypatch.setattr(export_actions.messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    monkeypatch.setattr(export_actions.messagebox, "showinfo", lambda *args, **_kw: infos.append(args))
    monkeypatch.setattr(export_actions.messagebox, "showwarning", lambda *args, **_kw: warnings.append(args))
    monkeypatch.setattr(export_actions.messagebox, "askyesno", lambda *_args, **_kw: True)
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    return errors, infos, warnings


def test_saved_component_main_rejects_live_thickness_change_during_dialog(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        source = _saved_two_cell_snapshot(host)
        source["door_layout_indicator_states"]["0:1"]["mode"] = "indicator_box"
        source_path = write_project(tmp_path / "source.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": source})
        host.load_phase6_project(source_path, open_designer=True)
        root.update()
        saved = tmp_path / "saved.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_: str(saved))
        assert host.save_phase6_project_as() == str(saved)
        host.load_phase6_project(saved, open_designer=True)
        root.update()
        designer = host.fold_designer_app
        assert designer._phase6_input_snapshot["t"] == 2.0
        for key, check in designer.output_export_checks.items():
            selected = key in {"indicator_box", "indicator_door"}
            if selected != ("selected" in check.state()):
                check.invoke()
        output = tmp_path / "output"
        output.mkdir()
        errors, infos, warnings = _install_dialog_captures(monkeypatch, output)
        def change(**_kwargs):
            host.t_var.set("3")
            return str(output)
        monkeypatch.setattr(export_actions.filedialog, "askdirectory", change)
        designer.output_export_button.invoke()
        root.update()
        assert errors and not infos and not warnings
        assert not list(output.glob("*.dxf"))
    finally:
        root.destroy()


def test_primary_saved_indicator_map_reaches_attached_designer_and_real_selected_export(
    tmp_path, monkeypatch,
):
    """Use the real Primary host, its attached Designer, project file and export route."""
    from gui import Phase6PrimaryApplication

    root = tk.Tk()
    root.geometry("1400x900+0+0")
    host = None
    try:
        host = Phase6PrimaryApplication(root)
        root.update_idletasks()
        root.update()
        designer = host.fold_designer_app
        assert designer is not None and designer.root is root

        # This is a real .p6fold source fixture. The product Main then opens,
        # saves, and opens it again through its own project controller.
        saved_source = _saved_two_cell_snapshot(host)
        source_path = write_project(
            tmp_path / "two-cell-indicators-source.p6fold",
            {"schema": PROJECT_SCHEMA, "snapshot": saved_source},
        )
        host.load_phase6_project(source_path, open_designer=True)
        root.update_idletasks()
        root.update()
        expected_states = api.project_operator_door_layout_indicator_snapshot_states(
            saved_source["door_layout_indicator_states"]
        )
        assert api.project_operator_door_layout_indicator_snapshot_states(
            host.door_layout_indicator_states
        ) == expected_states
        assert api.project_operator_door_layout_indicator_snapshot_states(
            designer._phase6_input_snapshot["door_layout_indicator_states"]
        ) == expected_states
        assert host.door_layout_features["0:0"] == saved_source["part_features"]["door_c1_r1"]
        assert host.door_layout_features["0:1"] == saved_source["part_features"]["door_c1_r2"]

        # Save As is the actual Main project method; it serializes the live
        # project controller snapshot, not a test-provided export callback.
        save_path = tmp_path / "main-saved-two-cell.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(save_path))
        save_errors = []
        monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: save_errors.append(args))
        assert host.save_phase6_project_as() == str(save_path)
        assert save_path.is_file() and not save_errors
        persisted = read_project(save_path)["snapshot"]
        assert api.project_operator_door_layout_indicator_snapshot_states(
            persisted["door_layout_indicator_states"]
        ) == expected_states
        assert persisted["part_features"]["door_c1_r1"] == saved_source["part_features"]["door_c1_r1"]
        assert persisted["part_features"]["door_c1_r2"] == saved_source["part_features"]["door_c1_r2"]

        # Open the Main-saved file into the already attached Phase6 Designer.
        host.load_phase6_project(save_path, open_designer=True)
        root.update_idletasks()
        root.update()
        designer = host.fold_designer_app
        assert api.project_operator_door_layout_indicator_snapshot_states(
            designer._phase6_input_snapshot["door_layout_indicator_states"]
        ) == expected_states
        assert designer.designer_workspace.active_mode == "quantity"
        cells = tuple(host.get_door_layout_cells())
        assert [(cell.column_index, cell.row_index, cell.start_width, cell.start_height)
                for cell in cells] == [(0, 0, 970.0, 550.0), (0, 1, 970.0, 560.0)]

        # Resolve expected physical identities with the public Engine planner.
        # The attached Designer's Main route is quantity-backed; it must
        # preserve the same saved cell inventory instead of exporting only the
        # logical root Door.
        values = host.get_float_values()
        planned = api.plan_operator_multi_door_layout_export(
            cells, values,
            model_name=host._baseline_source_model(),
            door_layout_features=host.door_layout_features,
            door_layout_indicator_states=host.door_layout_indicator_states,
            corner_policy=host._manual_corner_policy(
                "door", host._door_material_frame_width(values["fw"], values["t"]),
            ),
            nameplate_center_datum_top=host.door_nameplate_center_datum_top,
        )
        assert [name for name, _spec in planned] == ["door_c1_r1.dxf", "door_c1_r2.dxf"]
        first_spec, second_spec = [spec for _name, spec in planned]
        assert (first_spec.width, first_spec.height) == (970.0, 550.0)
        assert (second_spec.width, second_spec.height) == (970.0, 560.0)
        assert first_spec.indicator_hole is not None and first_spec.door_indicator is None
        assert second_spec.indicator_hole is None and second_spec.door_indicator == (3,)

        resolved = designer._phase6_resolve_manufacturing_geometry()
        door_renders = {
            part.part_key: part.render_data
            for part in resolved.parts if part.part_key.startswith("door_c")
        }
        assert set(door_renders) == {"door_c1_r1", "door_c1_r2"}
        for name in ("box_body", "head", "tail", "base_plate", "indicator_box", "indicator_door"):
            variable = getattr(host, {
                "box_body": "export_z_var", "indicator_box": "export_ib_var",
                "indicator_door": "export_ib_door_var",
            }.get(name, f"export_{name}_var"), None)
            if variable is not None:
                variable.set(False)
        host.export_door_var.set(True)
        host.draw_stock_var.set(False)
        output = tmp_path / "selected-dxf"
        output.mkdir()
        errors, infos, _warnings = _install_dialog_captures(monkeypatch, output)
        actual_stage = api.stage_quantity_operator_export
        quantity_requests = []

        def capture_actual_quantity_request(request, *args, **kwargs):
            quantity_requests.append(request)
            return actual_stage(request, *args, **kwargs)

        # Observe the immutable payload while still executing the real Engine
        # staging function and its genuine serializers/verifiers.
        monkeypatch.setattr(
            api, "stage_quantity_operator_export", capture_actual_quantity_request,
        )
        # Invoke the actual Main button bound to export_selected_dxf.
        assert designer.output_export_button.winfo_ismapped()
        designer.output_export_button.invoke()
        root.update_idletasks()
        root.update()
        paths = sorted(output.glob("*.dxf"))
        assert len(paths) == 2
        assert not errors and infos
        selected_request = quantity_requests[-1]
        assert selected_request.canonical_part_keys == (
            "box_body", "door_c1_r1", "door_c1_r2",
        )
        assert api.project_operator_door_layout_indicator_snapshot_states(
            selected_request.input_snapshot["door_layout_indicator_states"]
        ) == expected_states
        request_parts = {part.part_key: part for part in selected_request.parts}
        for key in ("door_c1_r1", "door_c1_r2"):
            assert len(request_parts[key].scene_values["features"]) == len(saved_source["part_features"][key])
            for frozen, source in zip(request_parts[key].scene_values["features"], saved_source["part_features"][key]):
                assert frozen["diameter"] == source.diameter
                assert frozen["offset"]["x"] == source.offset.x
                assert frozen["offset"]["y"] == source.offset.y
                assert frozen["anchor"] == source.anchor.value
                assert frozen["layer"] == source.layer
                assert frozen["source_type"] == source.source_type
            assert api.project_operator_door_layout_indicator_snapshot_states(
                request_parts[key].scene_values["door_layout_indicator_states"]
            ) == expected_states
        for path in paths:
            drawing = ezdxf.readfile(path)
            assert drawing.units == 4 and drawing.audit().errors == []
            assert any(entity.dxf.layer == "CUTTING" for entity in drawing.modelspace())
        quantity = designer.designer_workspace.quantity_model.selected_piece_count
        paths_by_cell = {}
        for key, diameter in (("door_c1_r1", 10.0), ("door_c1_r2", 14.0)):
            expected = annotate_quantity_render_data(door_renders[key], quantity)
            matches = [
                path for path in paths
                if api.verify_saved_part_render_data_dxf(expected, path).ok
            ]
            assert len(matches) == 1, (key, matches)
            paths_by_cell[key] = matches[0]
            drawing = ezdxf.readfile(matches[0])
            assert diameter in {
                round(entity.dxf.radius * 2.0, 6)
                for entity in drawing.modelspace().query("CIRCLE")
                if entity.dxf.layer == "CUTTING"
            }
        assert set(paths_by_cell.values()) == set(paths)
        before = {path.name: _fingerprint(path) for path in paths}

        # A live physical source change inside the real output-folder dialog
        # must be rejected by Main's final guard, preserving both old DXFs.
        def change_source_during_dialog(**_kw):
            export_actions._apply_multi_door_indicator_state(
                host, "0:0", {
                    "mode": "indicator_box", "layers": 1, "groups": [4],
                    "offset_x": -24.0, "offset_y": 20.0, "is_box_dist": False,
                },
            )
            return str(output)

        monkeypatch.setattr(export_actions.filedialog, "askdirectory", change_source_during_dialog)
        designer.output_export_button.invoke()
        root.update_idletasks()
        root.update()
        assert errors and any("DXF" in str(args) and "來源" in str(args) for args in errors)
        assert {path.name: _fingerprint(path) for path in paths} == before

        # Load an older real project without the new indicator field while
        # Main and its Designer currently hold a stale, valid cell source.
        legacy_snapshot = deepcopy(saved_source)
        legacy_snapshot.pop("door_layout_indicator_states", None)
        legacy_snapshot.get("workspace", {}).pop("door_layout_indicator_states", None)
        legacy_path = write_project(
            tmp_path / "legacy-without-indicator-map.p6fold",
            {"schema": PROJECT_SCHEMA, "snapshot": legacy_snapshot},
        )
        assert host.door_layout_indicator_states
        host.load_phase6_project(legacy_path, open_designer=True)
        root.update_idletasks()
        root.update()
        designer = host.fold_designer_app
        assert host.door_layout_indicator_states == {}
        assert designer._phase6_input_snapshot.get("door_layout_indicator_states", {}) == {}
        legacy_plan = api.plan_operator_multi_door_layout_export(
            tuple(host.get_door_layout_cells()), host.get_float_values(),
            model_name=host._baseline_source_model(),
            door_layout_features=host.door_layout_features,
            door_layout_indicator_states=designer._phase6_input_snapshot.get(
                "door_layout_indicator_states", {}
            ),
            corner_policy=host._manual_corner_policy(
                "door", host._door_material_frame_width(values["fw"], values["t"]),
            ),
            nameplate_center_datum_top=host.door_nameplate_center_datum_top,
        )
        assert all(spec.indicator_hole is None and spec.door_indicator is None
                   for _name, spec in legacy_plan)

        # The real Main button now exports from this reopened legacy source.
        # It must use the absent saved indicator map, never the previous live
        # map retained by a Main widget or an attached Designer editor.
        errors.clear()
        infos.clear()
        legacy_resolved = designer._phase6_resolve_manufacturing_geometry()
        legacy_renders = {
            part.part_key: part.render_data for part in legacy_resolved.parts
            if part.part_key.startswith("door_c")
        }
        assert set(legacy_renders) == {"door_c1_r1", "door_c1_r2"}
        legacy_output = tmp_path / "legacy-selected-dxf"
        legacy_output.mkdir()
        monkeypatch.setattr(
            export_actions.filedialog, "askdirectory", lambda **_kw: str(legacy_output),
        )
        designer.output_export_button.invoke()
        root.update_idletasks()
        root.update()
        legacy_paths = sorted(legacy_output.glob("*.dxf"))
        assert len(legacy_paths) == 2
        assert not errors and infos
        legacy_request = quantity_requests[-1]
        assert legacy_request.canonical_part_keys == (
            "box_body", "door_c1_r1", "door_c1_r2",
        )
        assert legacy_request.input_snapshot.get("door_layout_indicator_states", {}) == {}
        legacy_request_parts = {part.part_key: part for part in legacy_request.parts}
        assert all(
            part.scene_values.get("door_layout_indicator_states", {}) == {}
            for key, part in legacy_request_parts.items()
            if key in {"door_c1_r1", "door_c1_r2"}
        )
        for path in legacy_paths:
            drawing = ezdxf.readfile(path)
            assert drawing.units == 4 and drawing.audit().errors == []
            assert any(entity.dxf.layer == "CUTTING" for entity in drawing.modelspace())
        legacy_by_cell = {}
        for key, diameter in (("door_c1_r1", 10.0), ("door_c1_r2", 14.0)):
            expected = annotate_quantity_render_data(legacy_renders[key], quantity)
            matches = [
                path for path in legacy_paths
                if api.verify_saved_part_render_data_dxf(expected, path).ok
            ]
            assert len(matches) == 1, (key, matches)
            legacy_by_cell[key] = matches[0]
            drawing = ezdxf.readfile(matches[0])
            assert diameter in {
                round(entity.dxf.radius * 2.0, 6)
                for entity in drawing.modelspace().query("CIRCLE")
                if entity.dxf.layer == "CUTTING"
            }
        assert set(legacy_by_cell.values()) == set(legacy_paths)
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass


@pytest.mark.requires_tk_display
def test_native_saved_indicator_cell_layout_uses_public_engine(tmp_path, monkeypatch):
    import gui
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors = []
    callback_errors = []
    root.report_callback_exception = lambda *a: callback_errors.append(str(a[-1]))
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **kw: errors.append(str(a[-1])))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        snapshot = _saved_two_cell_snapshot(host)
        path = write_project(tmp_path/"source.p6fold", {"schema":PROJECT_SCHEMA, "snapshot":snapshot})
        source_before = (Path(path).read_bytes(), Path(path).stat().st_mtime_ns)
        host.load_phase6_project(path, open_designer=True)
        root.update()
        original = api.resolve_door_indicator_layout
        public = []
        legacy = []
        def public_call(*args, **kwargs):
            result = original(*args, **kwargs)
            if sys._getframe(1).f_code.co_name == "draw_extra":
                public.append(result)
            return result
        monkeypatch.setattr(api, "resolve_door_indicator_layout", public_call)
        old = getattr(gui, "resolve_door_indicator_layout", None)
        if old is not None:
            def legacy_call(*args, **kwargs):
                result = old(*args, **kwargs)
                if sys._getframe(1).f_code.co_name == "draw_extra":
                    legacy.append(result)
                return result
            monkeypatch.setattr(gui, "resolve_door_indicator_layout", legacy_call)
        host.open_door_layout_cell_editor(0,1)
        root.update()
        root.after(200, root.quit)
        root.mainloop()
        editor = host.last_unified_hole_editor
        assert editor is not None and editor.winfo_exists()
        assert not errors and not callback_errors, (errors, callback_errors)
        actual=public+legacy
        assert actual, "real modal never reached indicator layout"
        for layout in actual:
            assert layout.layer_groups == (3,)
            assert (layout.offset.x,layout.offset.y)==(30.0,-20.0)
            assert len(layout.features) == 17
            assert sum(f.source_type=="indicator_lamp" for f in layout.features)==9
            assert layout == original(layout.context,layout.layer_groups,layout.offset)
        print("REAL_INDICATOR_MODAL", "public",len(public),"legacy",len(legacy),
              "features",len(actual[-1].features), "bounds",actual[-1].interaction_bounds)
        assert public, "actual rendered saved indicator bypassed public Engine layout API"
        assert not legacy, "actual rendered saved indicator still invokes legacy GUI namespace private layout"
        editor.tk.call(editor.protocol("WM_DELETE_WINDOW"))
        root.update()
        assert not editor.winfo_exists()
        assert (Path(path).read_bytes(), Path(path).stat().st_mtime_ns) == source_before
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_native_saved_indicator_reference_measure_move_cancel_confirm_public_engine(tmp_path, monkeypatch):
    """Use the real saved C1-R2 physical hole, operator edge field, and public owners."""
    import ae_engine
    import gui
    from ae_engine.sheetmetal_features import (
        door_enclosure_reference_guide, door_enclosure_reference_offsets,
    )
    from ae_engine.sheetmetal_feature_reference import reference_distances

    routes = {
        "guide": ("project_operator_door_enclosure_reference_guide", "door_enclosure_reference_guide", door_enclosure_reference_guide),
        "offsets": ("project_operator_door_enclosure_reference_offsets", "door_enclosure_reference_offsets", door_enclosure_reference_offsets),
        "distances": ("project_operator_hole_reference_distances", "reference_distances", reference_distances),
    }
    public = {key: [] for key in routes}
    legacy = {key: [] for key in routes}
    for key, (name, old_name, owner) in routes.items():
        assert getattr(api, name) is owner and getattr(ae_engine, name) is owner
        def public_spy(*args, _key=key, _owner=owner, **kwargs):
            result = _owner(*args, **kwargs)
            public[_key].append((args, kwargs, result))
            return result
        monkeypatch.setattr(api, name, public_spy)
        if hasattr(gui, old_name):
            old = getattr(gui, old_name)
            def legacy_spy(*args, _key=key, _old=old, **kwargs):
                result = _old(*args, **kwargs)
                legacy[_key].append(result)
                return result
            monkeypatch.setattr(gui, old_name, legacy_spy)

    def walk(widget):
        yield widget
        for child in widget.winfo_children():
            yield from walk(child)

    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors, callbacks, moves = [], [], []
    root.report_callback_exception = lambda *a: callbacks.append(str(a[-1]))
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **kw: errors.append(str(a[-1])))
    move = gui.move_feature_by_reference_distance
    assert move is api.operator_hole_move_feature_by_reference_distance
    def move_spy(*args, **kwargs):
        old = args[1][args[2]]
        result = move(*args, **kwargs)
        moves.append((old, result, kwargs))
        return result
    monkeypatch.setattr(gui, "move_feature_by_reference_distance", move_spy)

    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        snapshot = _saved_two_cell_snapshot(host)
        snapshot["door_layout_indicator_states"]["0:1"]["is_box_dist"] = True
        source = write_project(tmp_path/"source.p6fold", {"schema":PROJECT_SCHEMA, "snapshot":snapshot})
        source_before = _fingerprint(Path(source))
        host.load_phase6_project(source, open_designer=True)
        root.update()
        original = tuple(host.door_layout_features["0:1"])
        assert len(original)==1 and original[0].diameter==14.0
        peer = tuple(host.door_layout_features["0:0"])

        def move_real_editor():
            host.open_door_layout_cell_editor(0, 1)
            root.update()
            root.after(180, root.quit)
            root.mainloop()
            dialog = host.last_unified_hole_editor
            assert dialog is not None and dialog.winfo_exists()
            created = [w for w in walk(dialog) if isinstance(w, tk.Listbox) and w.size()==1 and "14" in str(w.get(0))]
            assert len(created)==1
            created[0].selection_set(0)
            created[0].event_generate("<<ListboxSelect>>")
            root.update()
            assert all(public.values()), {key:len(calls) for key,calls in public.items()}
            dist = public["distances"][-1][-1]
            guide = public["guide"][-1][-1]
            assert (guide.min_point.x,guide.min_point.y,guide.max_point.x,guide.max_point.y)==(-22.5,-22.5,947.5,537.5)
            assert dist.x_side=="right" and dist.y_side=="bottom"
            assert (dist.x_edge_distance,dist.y_edge_distance)==(440.0,245.0)
            entries = [w for w in walk(dialog) if isinstance(w,tk.Entry) and w.get()==f"{dist.x_edge_distance:.2f}"]
            assert len(entries)==1
            entry=entries[0]
            entry.delete(0,tk.END)
            entry.insert(0,"441.00")
            entry.focus_force()
            root.update()
            entry.event_generate("<Return>")
            root.update()
            changed=[(old,new,kw) for old,new,kw in moves if old!=new]
            assert changed
            old,moved,request=changed[-1]
            assert (old.offset.x,old.offset.y)==(45.,-35.)
            assert (moved.offset.x,moved.offset.y)==(44.,-35.)
            assert request["reference_guide"]==guide and request["value"]==441.
            assert not errors and not callbacks,(errors,callbacks)
            return dialog,moved

        dialog,_=move_real_editor()
        dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
        root.update()
        assert not dialog.winfo_exists()
        assert tuple(host.door_layout_features["0:1"])==original
        assert _fingerprint(Path(source))==source_before

        moves.clear()
        dialog,moved=move_real_editor()
        buttons=[w for w in walk(dialog) if isinstance(w,tk.Button) and w.cget("text")=="確定全部"]
        assert len(buttons)==1 and buttons[0].cget("state")!="disabled"
        buttons[0].invoke()
        root.update()
        assert not dialog.winfo_exists()
        assert tuple(host.door_layout_features["0:1"])==(moved,)
        assert tuple(host.door_layout_features["0:0"])==peer

        saved=tmp_path/"confirmed.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(saved))
        assert host.save_phase6_project_as()==str(saved)
        reopened=read_project(saved)["snapshot"]
        assert reopened["part_features"]["door_c1_r2"]==[moved]
        assert tuple(reopened["part_features"]["door_c1_r1"])==peer
        host.load_phase6_project(saved,open_designer=True)
        root.update()
        designer=host.fold_designer_app
        assert tuple(host.door_layout_features["0:1"])==(moved,)
        resolved=designer._phase6_resolve_manufacturing_geometry()
        renders={part.part_key:part.render_data for part in resolved.parts if part.part_key.startswith("door_c")}
        assert set(renders)=={"door_c1_r1","door_c1_r2"}
        for name in ("box_body","head","tail","base_plate","indicator_box","indicator_door"):
            var=getattr(host,{"box_body":"export_z_var","indicator_box":"export_ib_var","indicator_door":"export_ib_door_var"}.get(name,f"export_{name}_var"),None)
            if var is not None: var.set(False)
        host.export_door_var.set(True)
        host.draw_stock_var.set(False)
        out=tmp_path/"selected-dxf";out.mkdir()
        export_errors,infos,warnings=_install_dialog_captures(monkeypatch,out)
        designer.output_export_button.invoke()
        root.update()
        paths=sorted(out.glob("*.dxf"))
        assert len(paths)==2 and infos and not export_errors and not warnings,(paths,export_errors,warnings)
        quantity=designer.designer_workspace.quantity_model.selected_piece_count
        expected=annotate_quantity_render_data(renders["door_c1_r2"],quantity)
        matches=[path for path in paths if api.verify_saved_part_render_data_dxf(expected,path).ok]
        assert len(matches)==1
        doc=ezdxf.readfile(matches[0])
        assert doc.units==4 and not doc.audit().errors
        assert 14.0 in {round(e.dxf.radius*2,6) for e in doc.modelspace().query("CIRCLE") if e.dxf.layer=="CUTTING"}
        assert all(public.values()) and not any(legacy.values()), (public.keys(), {k:len(v) for k,v in legacy.items()})
        assert _fingerprint(Path(source))==source_before
        print("PUBLIC_REFERENCE", {key:len(calls) for key,calls in public.items()}, "legacy0", "X440->441", "offset45->44", "cancel-confirm-save-reopen-DXF", len(doc.modelspace()))
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_native_indicator_editor_numeric_refusal_uses_current_operator_caption(tmp_path, monkeypatch, caplog):
    """Open a real saved grid and exercise the current Main's numeric refusal."""
    from gui import Phase6PrimaryApplication

    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        source = _saved_two_cell_snapshot(host)
        source_path = Path(write_project(
            tmp_path / "source.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": source},
        ))
        host.load_phase6_project(source_path, open_designer=False)
        root.update()
        before = _fingerprint(source_path)
        states_before = deepcopy(host.door_layout_indicator_states)
        box_before = deepcopy(host.door_layout_indicator_box_features)
        door_before = deepcopy(host.door_layout_indicator_door_features)
        errors = []
        opened = []
        monkeypatch.setattr(messagebox, "showerror", lambda *args, **kw: errors.append(args))
        monkeypatch.setattr(host, "_open_unified_hole_editor",
                            lambda *args, **kw: opened.append(args))
        previous = host.door_gap_w_var.get()
        host.door_gap_w_var.set("not-a-number")
        host.open_door_indicator_component_editor("0:0", "indicator_box")
        assert errors[-1] == ("開孔失敗", "請輸入有效的數字格式：門間隙W")
        assert "Invalid operator numeric field: door_gap_w" in caplog.text
        assert host.door_gap_w_var.get() == "not-a-number"
        assert opened == []
        assert _fingerprint(source_path) == before
        assert host.door_layout_indicator_states == states_before
        assert host.door_layout_indicator_box_features == box_before
        assert host.door_layout_indicator_door_features == door_before
        host.door_gap_w_var.set(previous)
        host.open_door_indicator_component_editor("0:0", "indicator_box")
        assert len(opened) == 1
        direct = api.resolve_operator_indicator_editor_components(
            states_before["0:0"], host.get_float_values(),
            door_features=door_before.get("0:0", ()),
        ).components["indicator_box"]
        assert opened[0][3:5] == (direct.width, direct.height)
        assert _fingerprint(source_path) == before
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_main_selected_export_destination_removed_refuses_and_recovers(tmp_path, monkeypatch, caplog):
    """Real Main door output; folder disappears after picker; retry to valid folder."""
    from gui import Phase6PrimaryApplication
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    source=tmp_path/"ordinary.p6fold"
    source.write_bytes((Path(__file__).parent/"fixtures/vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    original=source.read_bytes()
    root=tk.Tk()
    root.geometry("1400x900+0+0")
    callback_errors=[]
    root.report_callback_exception=lambda *args:callback_errors.append(args)
    chosen=tmp_path/"chosen"
    chosen.mkdir()
    errors,infos,warnings=_install_dialog_captures(monkeypatch,chosen)
    try:
        host=Phase6PrimaryApplication(root)
        host.load_phase6_project(source,open_designer=True)
        root.update()
        designer=host.fold_designer_app
        for key,check in designer.output_export_checks.items():
            selected=key=="door"
            if selected != ("selected" in check.state()):
                check.invoke()
        root.update()
        designer.output_export_button.invoke()
        root.update()
        assert not errors and not callback_errors and infos,(errors,callback_errors)
        files={p.name:p for p in chosen.glob("*.dxf")}
        assert files
        def signature(path):
            doc=ezdxf.readfile(path)
            assert doc.units==4 and not doc.audit().errors
            return Counter(tuple((t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)) for e in doc.modelspace())
        protected={n:(p.read_bytes(),p.stat().st_mtime_ns,signature(p)) for n,p in files.items()}
        retained=tmp_path/"retained"
        infos.clear()
        def disappeared(**kw):
            chosen.rename(retained)
            return str(chosen)
        monkeypatch.setattr(export_actions.filedialog,"askdirectory",disappeared)
        monkeypatch.setattr(export_actions.messagebox,"askyesno",lambda *a,**kw:pytest.fail("missing folder must not request overwrite"))
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors and not infos and len(errors)==1,(errors,callback_errors)
        assert "輸出資料夾" in errors[0][1] and "暫存" in errors[0][1]
        assert "Selected DXF stage directory unavailable" in caplog.text
        assert not chosen.exists()
        assert {n:(p.read_bytes(),p.stat().st_mtime_ns,signature(p)) for n,p in ((p.name,p) for p in retained.glob("*.dxf"))}==protected
        errors.clear()
        retry=tmp_path/"retry"
        retry.mkdir()
        monkeypatch.setattr(export_actions.filedialog,"askdirectory",lambda **kw:str(retry))
        designer.output_export_button.invoke()
        root.update()
        assert not errors and not callback_errors and infos
        assert {p.name:signature(p) for p in retry.glob("*.dxf")}=={n:v[2] for n,v in protected.items()}
        assert source.read_bytes()==original
    finally:
        root.destroy()
