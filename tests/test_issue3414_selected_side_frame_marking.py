"""#3414: an explicitly selected Bay owner stays bound through Main Save/Open and export."""
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.receiving_upper_inner_side_frame_owner import (
    KEYS, OCCUPANCY, open_receiving_upper_side_frame_owner_receipt,
)
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_saved_c_divider_marking import actual_sources
from tests.test_issue3414_top_frame_marking import _button, _dialogs
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
from tests.test_issue3414_upper_side_frame_copy_source import _bytes, _raw


def _select_main_bay(host, root, bay_index):
    """Use Main's existing Set/Bay adapter and sync path, not a snapshot edit."""
    import fold_designer_bridge
    from fold_designer_bridge import _phase6_composition

    composition = _phase6_composition(host.fold_designer_app)
    namespace = vars(fold_designer_bridge)
    adapter = composition.receiving_adapter(namespace)
    adapter.select_set(1)
    adapter.select_bay(bay_index + 1)
    composition.sync_receiving_current_bay(namespace, refresh_controls=False)
    root.update()
    return composition


def _main_export(host, root, monkeypatch, folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name in (
        "export_z_var", "export_head_var", "export_tail_var", "export_door_var",
        "export_base_plate_var", "export_ib_var", "export_ib_door_var",
    ):
        getattr(host, name).set(name == "export_door_var")
    monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(folder))
    from fold_designer_bridge import _phase6_composition

    _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
    root.update()
    return {path.name: path for path in folder.glob("*.dxf")}


def _save_as(host, monkeypatch, tmp_path, name):
    path = tmp_path / f"{name}.p6fold"
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
    assert host.save_phase6_project_as() and path.is_file()
    return path, read_project(path)["snapshot"]


def _open_marking(host, root, key, errors):
    host.open_part_hole_editor(key)
    root.update()
    assert not errors, errors
    hole_editor = host.last_unified_hole_editor
    # With an explicit multi-Bay owner, Main opens the owner-bound marking
    # editor directly; ordinary one-Bay side frames use the shared entry button.
    if hasattr(hole_editor, "_manual_marking_place"):
        editor = hole_editor
    else:
        _button(hole_editor, "打標").invoke()
        root.update()
        assert not errors, errors
        editor = host.last_unified_hole_editor
    place = editor._manual_marking_place
    closure = dict(zip(
        place.__code__.co_freevars,
        (cell.cell_contents for cell in place.__closure__),
    ))
    state = closure["s"]
    assert state.manual_marking_draft.part_key == key
    return editor, state


def _draw_line(host, root, editor, state):
    point = state.manual_marking_draft.context.render_data.material.representative_point()
    state.manual_mark_length.set("5")
    state.manual_mark_angle.set("0")
    editor._manual_marking_controls[0].invoke()
    x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
    host.last_hole_editor_canvas.event_generate(
        "<Button-1>", x=round(x), y=round(y),
    )
    root.update()
    marks = tuple(row for row in state.live_context.feature_list if api.is_manual_mark(row))
    assert len(marks) == 1
    return marks[0]


def _entity_signature(path):
    return _raw(path, {"CUTTING", "BEND", "BLIND_HOLE", "MARKING"})


def _reverse_saved_bays(layout):
    """Reverse a valid two-Bay layout, keeping its adjacent Joint endpoints valid."""
    row = layout["sets"][0]
    row["bays"].reverse()
    for joint in row["joints"]:
        joint["left_bay_id"], joint["right_bay_id"] = (
            joint["right_bay_id"], joint["left_bay_id"],
        )


def test_selected_left_side_frame_selector_skips_quantity_but_keeps_stale_set_bay_guard():
    from ae_engine.receiving_layout import RECEIVING_RUNTIME_SELECTION_KEY
    from phase6_receiving_modes import fresh_receiving_mode

    dimensions = {"w": 800, "h": 1600, "d": 350, "t": 2}
    quantity = fresh_receiving_mode("quantity", dimensions)
    assert api.select_saved_selected_left_side_frame_marking_owner(
        quantity, part_key=KEYS["left"],
    ) is None

    set_bay = fresh_receiving_mode("set_bay", dimensions)
    first_set = set_bay["receiving_layout"]["sets"][0]
    set_bay[RECEIVING_RUNTIME_SELECTION_KEY] = {
        "set_index": 0, "bay_index": 0,
        "set_id": first_set["stable_id"], "bay_id": "removed-bay",
    }
    with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_SELECTION_STALE"):
        api.select_saved_selected_left_side_frame_marking_owner(
            set_bay, part_key=KEYS["left"],
        )


@pytest.mark.parametrize("bay_index", (0, 1), ids=("explicit-bay-1", "explicit-bay-2"))
def test_selected_left_side_frame_owner_survives_main_save_open_and_dxf(
    actual_sources, tmp_path, monkeypatch, bay_index,
):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from ae_engine.receiving_layout import RECEIVING_RUNTIME_SELECTION_KEY

    errors = _dialogs(monkeypatch)
    single = deepcopy(actual_sources[0][0])
    two_bay_layout, _removed = api.resize_receiving_operator_topology_with_removed_ids(
        single["receiving_layout"], set_index=0, bay_count=2,
    )
    two_bay = {**single, "receiving_layout": two_bay_layout}
    initial_path = write_project(
        tmp_path / "two-bay-seed.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": two_bay},
    )
    root = tk.Tk()
    root.geometry("1300x800+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        # Create the actual saved two-Bay source from Main, then reopen it.
        load(initial_path)
        two_bay_path, _ = _save_as(host, monkeypatch, tmp_path, "two-bay-main-saved")
        load(two_bay_path)
        saved_two_bay = read_project(two_bay_path)["snapshot"]
        owners = tuple(
            open_receiving_upper_side_frame_owner_receipt(
                saved_two_bay, KEYS["left"], set_index=0, bay_index=index,
            )
            for index in (0, 1)
        )
        assert owners[0].part_key == owners[1].part_key == KEYS["left"]
        assert owners[0].set_id == owners[1].set_id
        assert owners[0].bay_id != owners[1].bay_id
        assert owners[0].owner_id != owners[1].owner_id

        _select_main_bay(host, root, bay_index)
        app = host.fold_designer_app
        selected_source = current_workspace_marking_source(app, host=host)
        selection = selected_source[RECEIVING_RUNTIME_SELECTION_KEY]
        assert (selection["set_id"], selection["bay_id"]) == (
            owners[bay_index].set_id, owners[bay_index].bay_id,
        )
        assert api.select_saved_selected_left_side_frame_marking_owner(
            selected_source,
        ) == owners[bay_index]
        assert api.select_saved_selected_left_side_frame_marking_owner(
            selected_source, part_key=KEYS["right"],
        ) is None
        assert api.select_saved_selected_left_side_frame_marking_owner(
            selected_source, part_key=object(),
        ) is None

        # No carrier and stale/reordered identities must not fall back to Bay 1.
        missing_selection = dict(selected_source)
        missing_selection.pop(RECEIVING_RUNTIME_SELECTION_KEY)
        assert api.select_saved_selected_left_side_frame_marking_owner(
            missing_selection,
        ) is None
        stale_order = deepcopy(selected_source)
        _reverse_saved_bays(stale_order["receiving_layout"])
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_SELECTION_STALE"):
            api.select_saved_selected_left_side_frame_marking_owner(stale_order)
        removed_owner = deepcopy(selected_source)
        removed_owner["receiving_layout"]["sets"][0]["bays"][bay_index][
            OCCUPANCY["left"]
        ] = None
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_REQUIRED"):
            api.select_saved_selected_left_side_frame_marking_owner(removed_owner)
        with pytest.raises(ValueError, match="ROOT_MARKING_OWNER_STALE"):
            api.open_selected_left_side_frame_marking_draft(
                selected_source, owners[1 - bay_index],
            )

        before_dir = tmp_path / "baseline-dxfs"
        before = _main_export(host, root, monkeypatch, before_dir)
        assert len(before) == 14, sorted(before)
        protected_dir = tmp_path / "protected-dxfs"
        protected_dir.mkdir()
        for path in before.values():
            target = protected_dir / path.name
            target.write_bytes(path.read_bytes())
            os.utime(target, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns))
        protected = _bytes(protected_dir)
        # Repeat the fail-closed owner checks with real old files in place.
        with pytest.raises(ValueError, match="ROOT_MARKING_OWNER_STALE"):
            api.open_selected_left_side_frame_marking_draft(
                selected_source, owners[1 - bay_index],
            )
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_SELECTION_STALE"):
            api.select_saved_selected_left_side_frame_marking_owner(stale_order)
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_REQUIRED"):
            api.select_saved_selected_left_side_frame_marking_owner(removed_owner)
        assert _bytes(protected_dir) == protected
        original_project_bytes = two_bay_path.read_bytes()
        original_workspace = deepcopy(app.designer_workspace.snapshot())

        # Cancelled editing leaves both the Main project and every old DXF intact.
        editor, _state = _open_marking(host, root, KEYS["left"], errors)
        _button(editor, "取消全部").invoke()
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        assert two_bay_path.read_bytes() == original_project_bytes
        assert app.designer_workspace.snapshot() == original_workspace
        assert _bytes(protected_dir) == protected

        editor, state = _open_marking(host, root, KEYS["left"], errors)
        assert state.manual_marking_draft.owner_id == owners[bay_index].owner_id
        mark = _draw_line(host, root, editor, state)
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors
        marked_path, _marked_snapshot = _save_as(
            host, monkeypatch, tmp_path, f"marked-bay-{bay_index + 1}",
        )
        marked_project_bytes = marked_path.read_bytes()
        load(marked_path)
        marked_snapshot = read_project(marked_path)["snapshot"]
        marked_owner = open_receiving_upper_side_frame_owner_receipt(
            marked_snapshot, KEYS["left"], set_index=0, bay_index=bay_index,
        )
        assert marked_owner == owners[bay_index]
        stored = api.read_workspace_marking_owner_record(
            marked_snapshot, marked_owner.owner_id,
        )
        assert stored is not None and stored["features"] == (mark,)

        # The true Main button overwrites the protected complete DXF set atomically.
        after = _main_export(host, root, monkeypatch, protected_dir)
        assert set(after) == set(before)
        target_bay_name = marked_owner.bay_id.replace(":", "_")
        target_name = next(
            name for name in after
            if f"__{target_bay_name}__inner_door_upper_left_frame.dxf" in name
        )
        for name in sorted(before):
            old_doc, new_doc = ezdxf.readfile(before[name]), ezdxf.readfile(after[name])
            assert old_doc.header["$INSUNITS"] == new_doc.header["$INSUNITS"] == 4
            assert not old_doc.audit().errors and not new_doc.audit().errors
            if name != target_name:
                assert _entity_signature(before[name]) == _entity_signature(after[name]), name
            else:
                assert _raw(before[name], {"CUTTING", "BEND", "BLIND_HOLE"}) == _raw(
                    after[name], {"CUTTING", "BEND", "BLIND_HOLE"},
                )
                old_marking = _raw(before[name], {"MARKING"})
                new_marking = _raw(after[name], {"MARKING"})
                additions = list(new_marking)
                for row in old_marking:
                    additions.remove(row)
                assert len(additions) == 1 and additions[0][0] == "LWPOLYLINE"

        marked_manifest = _bytes(protected_dir)
        assert marked_manifest != protected
        assert marked_path.read_bytes() == marked_project_bytes

        # Fresh owner resolution after reorder follows IDs; a stale Main selection
        # remains rejected. All rejected owner/source cases preserve old SHA+mtime.
        live = current_workspace_marking_source(host.fold_designer_app, host=host)
        _select_main_bay(host, root, bay_index)
        live = current_workspace_marking_source(host.fold_designer_app, host=host)
        reordered_fresh = deepcopy(live)
        _reverse_saved_bays(reordered_fresh["receiving_layout"])
        selection = reordered_fresh[RECEIVING_RUNTIME_SELECTION_KEY]
        selection["bay_index"] = 1 - selection["bay_index"]
        assert api.select_saved_selected_left_side_frame_marking_owner(
            reordered_fresh,
        ) == marked_owner
        stale_order = deepcopy(live)
        _reverse_saved_bays(stale_order["receiving_layout"])
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_SELECTION_STALE"):
            api.select_saved_selected_left_side_frame_marking_owner(stale_order)
        changed_source = deepcopy(marked_snapshot)
        changed_source["t"] += 0.5
        changed_source["settings"]["t"] = changed_source["t"]
        with pytest.raises(ValueError, match="ROOT_MARKING_SOURCE_STALE"):
            api.plan_selected_left_side_frame_marking_export(
                changed_source, {"door": True},
            )
        assert _bytes(protected_dir) == marked_manifest

        # Inject a real Main source change after every staged DXF moved. The
        # export's captured Main source witness must roll all replacements back.
        moved = []
        original_replace = os.replace

        def change_main_source():
            host.fold_designer_app._phase6_input_snapshot = deepcopy(changed_source)
            root.update()

        def late_replace(src, dst, *args, **kwargs):
            result = original_replace(src, dst, *args, **kwargs)
            if (Path(dst).parent == protected_dir
                    and Path(src).parent.name.startswith(".whd-export-stage-")):
                moved.append(Path(dst).name)
                if len(moved) == len(after):
                    change_main_source()
            return result

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", late_replace)
            _main_export(host, root, monkeypatch, protected_dir)
        assert len(moved) == len(after)
        assert errors and any(
            token in str(row) for row in errors
            for token in ("STALE", "OWNER", "SOURCE", "CHANGED", "變更")
        ), errors
        assert _bytes(protected_dir) == marked_manifest
        assert marked_path.read_bytes() == marked_project_bytes
        assert not tuple(protected_dir.glob(".whd-export-*"))
    finally:
        root.destroy()


def test_selected_right_side_frame_has_owner_bound_main_marking_route(actual_sources, tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    errors = _dialogs(monkeypatch)
    single = deepcopy(actual_sources[0][0])
    two_bay_layout, _removed = api.resize_receiving_operator_topology_with_removed_ids(
        single["receiving_layout"], set_index=0, bay_count=2,
    )
    seed = write_project(
        tmp_path / "two-bay-seed.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": {**single, "receiving_layout": two_bay_layout}},
    )
    root = tk.Tk()
    root.geometry("1300x800+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        host.load_phase6_project(seed, open_designer=True)
        root.update()
        saved, snapshot = _save_as(host, monkeypatch, tmp_path, "two-bay-main-saved")
        host.load_phase6_project(saved, open_designer=True)
        root.update()
        assert not errors, errors

        owners = tuple(
            open_receiving_upper_side_frame_owner_receipt(
                snapshot, KEYS["right"], set_index=0, bay_index=index,
            )
            for index in (0, 1)
        )
        assert owners[0].part_key == owners[1].part_key == KEYS["right"]
        assert owners[0].bay_id != owners[1].bay_id
        assert owners[0].owner_id != owners[1].owner_id

        _select_main_bay(host, root, 1)
        selected = current_workspace_marking_source(host.fold_designer_app, host=host)
        from ae_engine.receiving_layout import RECEIVING_RUNTIME_SELECTION_KEY
        selection = selected[RECEIVING_RUNTIME_SELECTION_KEY]
        assert (selection["set_id"], selection["bay_id"]) == (
            owners[1].set_id, owners[1].bay_id,
        )
        assert api.select_saved_selected_side_frame_marking_owner(
            selected, part_key=KEYS["right"],
        ) == owners[1]
        assert api.select_saved_selected_left_side_frame_marking_owner(
            selected, part_key=KEYS["right"],
        ) is None
        with pytest.raises(ValueError, match="ROOT_MARKING_OWNER_STALE"):
            api.open_selected_side_frame_marking_draft(selected, owners[0])
        with pytest.raises(ValueError, match="SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED"):
            api.open_selected_left_side_frame_marking_draft(selected, owners[1])
        removed_owner = deepcopy(selected)
        removed_owner["receiving_layout"]["sets"][0]["bays"][1][OCCUPANCY["right"]] = None
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_REQUIRED"):
            api.select_saved_selected_side_frame_marking_owner(
                removed_owner, part_key=KEYS["right"],
            )

        # Save a full true Main baseline and keep exact old files for cancel/stale checks.
        baseline_dir = tmp_path / "baseline-dxfs"
        baseline = _main_export(host, root, monkeypatch, baseline_dir)
        assert len(baseline) == 14
        protected_dir = tmp_path / "protected-dxfs"
        protected_dir.mkdir()
        for path in baseline.values():
            target = protected_dir / path.name
            target.write_bytes(path.read_bytes())
            os.utime(target, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns))
        protected = _bytes(protected_dir)
        original_project_bytes = saved.read_bytes()
        original_workspace = deepcopy(host.fold_designer_app.designer_workspace.snapshot())

        # The invalid owner/side/version routes also leave existing files untouched.
        with pytest.raises(ValueError, match="ROOT_MARKING_OWNER_STALE"):
            api.open_selected_side_frame_marking_draft(selected, owners[0])
        with pytest.raises(ValueError, match="SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED"):
            api.open_selected_left_side_frame_marking_draft(selected, owners[1])
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_REQUIRED"):
            api.select_saved_selected_side_frame_marking_owner(
                removed_owner, part_key=KEYS["right"],
            )
        stale_order = deepcopy(selected)
        _reverse_saved_bays(stale_order["receiving_layout"])
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_SELECTION_STALE"):
            api.select_saved_selected_side_frame_marking_owner(
                stale_order, part_key=KEYS["right"],
            )
        assert _bytes(protected_dir) == protected

        host.open_part_hole_editor(KEYS["right"])
        root.update()
        assert not errors, errors
        hole_editor = host.last_unified_hole_editor
        button = getattr(hole_editor, "_saved_c_marking_open_button", None)
        if not hasattr(hole_editor, "_manual_marking_place"):
            assert button is not None, (
                "Main omitted the owner-bound manual-marking entry for the explicitly selected "
                f"right frame; owner={owners[1]!r}, editor={type(hole_editor).__name__}, errors={errors!r}"
            )
            _button(hole_editor, "打標").invoke()
            root.update()
            hole_editor = host.last_unified_hole_editor
        editor = hole_editor
        place = editor._manual_marking_place
        closure = dict(zip(
            place.__code__.co_freevars,
            (cell.cell_contents for cell in place.__closure__),
        ))
        _state = closure["s"]
        assert _state.manual_marking_draft.owner_id == owners[1].owner_id

        # Cancel keeps both the saved project and every prior DXF byte/mtime intact.
        _button(editor, "取消全部").invoke()
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        assert saved.read_bytes() == original_project_bytes
        assert host.fold_designer_app.designer_workspace.snapshot() == original_workspace
        assert _bytes(protected_dir) == protected

        editor, state = _open_marking(host, root, KEYS["right"], errors)
        assert state.manual_marking_draft.owner_id == owners[1].owner_id
        mark = _draw_line(host, root, editor, state)
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors
        marked_path, _ = _save_as(host, monkeypatch, tmp_path, "marked-right-bay-2")
        marked_project_bytes = marked_path.read_bytes()
        host.load_phase6_project(marked_path, open_designer=True)
        root.update()
        assert not errors, errors
        marked_snapshot = read_project(marked_path)["snapshot"]
        marked_owner = open_receiving_upper_side_frame_owner_receipt(
            marked_snapshot, KEYS["right"], set_index=0, bay_index=1,
        )
        assert marked_owner == owners[1]
        stored = api.read_workspace_marking_owner_record(marked_snapshot, marked_owner.owner_id)
        assert stored is not None and stored["features"] == (mark,)

        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        live_marking_source = current_workspace_marking_source(host.fold_designer_app, host=host)
        planned_witness = api.plan_selected_side_frame_marking_export(
            live_marking_source, {"door": True},
        )
        assert planned_witness is not None and planned_witness.owner == marked_owner
        after = _main_export(host, root, monkeypatch, protected_dir)
        assert not errors, errors
        assert set(after) == set(baseline)
        target_bay_name = marked_owner.bay_id.replace(":", "_")
        target_name = next(
            name for name in after
            if f"__{target_bay_name}__inner_door_upper_right_frame.dxf" in name
        )
        for name in sorted(baseline):
            old_doc, new_doc = ezdxf.readfile(baseline[name]), ezdxf.readfile(after[name])
            assert old_doc.header["$INSUNITS"] == new_doc.header["$INSUNITS"] == 4
            assert not old_doc.audit().errors and not new_doc.audit().errors
            if name != target_name:
                assert _entity_signature(baseline[name]) == _entity_signature(after[name]), name
            else:
                assert _raw(baseline[name], {"CUTTING", "BEND", "BLIND_HOLE"}) == _raw(
                    after[name], {"CUTTING", "BEND", "BLIND_HOLE"},
                )
                old_marking = _raw(baseline[name], {"MARKING"})
                new_marking = _raw(after[name], {"MARKING"})
                additions = list(new_marking)
                for row in old_marking:
                    additions.remove(row)
                assert len(additions) == 1 and additions[0][0] == "LWPOLYLINE"
        marked_manifest = _bytes(protected_dir)
        assert marked_manifest != protected
        assert marked_path.read_bytes() == marked_project_bytes

        # A real Main source drift during atomic publish rolls every old DXF back.
        changed_source = deepcopy(marked_snapshot)
        changed_source["t"] += 0.5
        changed_source["settings"]["t"] = changed_source["t"]
        with pytest.raises(ValueError, match="ROOT_MARKING_SOURCE_STALE"):
            api.plan_selected_side_frame_marking_export(changed_source, {"door": True})
        moved = []
        original_replace = os.replace

        def late_replace(src, dst, *args, **kwargs):
            result = original_replace(src, dst, *args, **kwargs)
            if (Path(dst).parent == protected_dir
                    and Path(src).parent.name.startswith(".whd-export-stage-")):
                moved.append(Path(dst).name)
                if len(moved) == len(after):
                    host.fold_designer_app._phase6_input_snapshot = deepcopy(changed_source)
                    root.update()
            return result

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", late_replace)
            _main_export(host, root, monkeypatch, protected_dir)
        assert len(moved) == len(after)
        assert errors and any(
            token in str(row) for row in errors
            for token in ("STALE", "OWNER", "SOURCE", "CHANGED", "變更")
        ), errors
        assert _bytes(protected_dir) == marked_manifest
        assert marked_path.read_bytes() == marked_project_bytes
        assert not tuple(protected_dir.glob(".whd-export-*"))
    finally:
        root.destroy()

def test_dot_two_saved_right_frames_keep_both_records_and_both_marks(actual_sources, tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    errors = _dialogs(monkeypatch)
    single = deepcopy(actual_sources[0][0])
    layout, _ = api.resize_receiving_operator_topology_with_removed_ids(single["receiving_layout"], set_index=0, bay_count=2)
    seed = write_project(tmp_path/"seed.p6fold", {"schema":PROJECT_SCHEMA, "snapshot":{**single,"receiving_layout":layout}})
    root = tk.Tk()
    root.geometry("1300x800+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        host.load_phase6_project(seed, open_designer=True)
        root.update()
        saved, snapshot = _save_as(host,monkeypatch,tmp_path,"seed-main")
        host.load_phase6_project(saved,open_designer=True)
        root.update()
        owners = tuple(open_receiving_upper_side_frame_owner_receipt(snapshot, KEYS["right"],set_index=0,bay_index=i) for i in (0,1))
        assert len({o.owner_id for o in owners}) == 2
        folder=tmp_path/"output"
        baseline=_main_export(host,root,monkeypatch,folder)
        assert len(baseline)==14 and not errors, errors
        prior = _bytes(folder)
        original_geometry = {name: _raw(path, {"CUTTING", "BEND", "BLIND_HOLE"}) for name, path in baseline.items()}
        original_ink = {name: _raw(path, {"MARKING"}) for name, path in baseline.items()}
        marks=[]
        for i, owner in enumerate(owners):
            _select_main_bay(host,root,i)
            editor,state=_open_marking(host,root,KEYS["right"],errors)
            assert state.manual_marking_draft.owner_id == owner.owner_id
            point=state.manual_marking_draft.context.render_data.material.representative_point()
            state.manual_mark_length.set(str(5+3*i))
            state.manual_mark_angle.set("0")
            editor._manual_marking_controls[0].invoke()
            x,y=state.canvas_view.transform.world_to_canvas(Vec2(point.x,point.y))
            host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y))
            root.update()
            mark,=tuple(row for row in state.live_context.feature_list if api.is_manual_mark(row))
            _actual_editor_confirm(editor)
            root.update()
            assert not editor.winfo_exists() and not errors,errors
            marks.append(mark)
        marked, snapshot = _save_as(host,monkeypatch,tmp_path,"two-authored")
        before=marked.read_bytes()
        host.load_phase6_project(marked,open_designer=True)
        root.update()
        assert not errors, errors
        for owner,mark in zip(owners,marks):
            record=api.read_workspace_marking_owner_record(snapshot,owner.owner_id)
            assert record["features"]==(mark,)
        _select_main_bay(host,root,1)
        output=_main_export(host,root,monkeypatch,folder)
        if errors:
            assert _bytes(folder)==prior and marked.read_bytes()==before
            print("BOTH_REAL_MARKS_SAVED_AND_REOPENED; formal Main blocked; all 14 prior files unchanged", errors)
        assert not errors,errors
        assert set(output)==set(baseline)
        targets = {}
        for owner, mark in zip(owners, marks):
            token = f"__{owner.bay_id.replace(':', '_')}__inner_door_upper_right_frame.dxf"
            name, = (n for n in output if token in n)
            targets[name] = mark
        assert len(targets) == 2
        for name, path in output.items():
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
            assert _raw(path, {"CUTTING", "BEND", "BLIND_HOLE"}) == original_geometry[name]
            ink = list(_raw(path, {"MARKING"}))
            for row in original_ink[name]:
                ink.remove(row)
            if name in targets:
                assert len(ink) == 1
                expected = tuple((p.x, p.y) for p in targets[name].points)
                assert expected in [tuple(map(tuple, e.get_points("xy")))
                                    for e in doc.modelspace().query('LWPOLYLINE[layer=="MARKING"]')]
            else:
                assert not ink
        print("Verified 14 real DXFs: distinct right-frame marks, mm/audit0, all stock geometry unchanged")

        live = current_workspace_marking_source(host.fold_designer_app, host=host)
        stale = deepcopy(live)
        stale[api.ROOT_MARKING_STORE_KEY]["records"][owners[1].owner_id]["source_sha256"] = "0" * 64
        with pytest.raises(ValueError, match="ROOT_MARKING_SOURCE_STALE"):
            api.plan_selected_side_frame_marking_export(stale, {"door": True})
        protected = _bytes(folder)
        moved = []
        original_replace = os.replace

        def replace_then_drift(src, dst, *args, **kwargs):
            result = original_replace(src, dst, *args, **kwargs)
            if Path(dst).parent == folder and Path(src).parent.name.startswith(".whd-export-stage-"):
                moved.append(Path(dst).name)
                if len(moved) == len(output):
                    live_input = deepcopy(host.fold_designer_app._phase6_input_snapshot)
                    live_input["t"] += 0.5
                    host.fold_designer_app._phase6_input_snapshot = live_input
            return result

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", replace_then_drift)
            _main_export(host, root, patch, folder)
        assert len(moved) == 14 and errors, errors
        assert _bytes(folder) == protected and marked.read_bytes() == before
        assert not tuple(folder.glob(".whd-*"))
        print("Selected stale second owner rejected; live drift after moves rolled back all 14 DXFs")
    finally:
        root.destroy()
