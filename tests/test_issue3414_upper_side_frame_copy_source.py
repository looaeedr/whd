"""Saved side-frame marks may donate through the existing ordinary-copy route."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.receiving_upper_inner_side_frame_owner import KEYS, open_receiving_upper_side_frame_owner_receipt
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_saved_c_divider_marking import actual_sources, _bytes, _raw
from tests.test_issue3414_top_frame_marking import _button, _dialogs
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm


def _source_binding(path, snapshot, *, side="left"):
    return dict(
        source_snapshot=snapshot,
        source_project_path=path,
        source_project_sha256=sha256(path.read_bytes()).hexdigest(),
        source_part_key=api.select_saved_upper_side_frame_marking_copy_part(
            snapshot, side=side,
        ),
        resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,
    )


def _target_binding(snapshot, path):
    return dict(
        target_snapshot=snapshot,
        target_project_path=path,
        target_project_sha256=sha256(path.read_bytes()).hexdigest(),
        target_part_key="door",
        target_live_snapshot=snapshot,
        target_live_geometry=api.resolve_saved_ordinary_copy_geometry(snapshot, "door"),
        resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,
    )


def test_side_frame_copy_selection_key_binds_occupant_and_side():
    from types import SimpleNamespace
    from uuid import uuid4
    from ae_engine.operator_manual_marking import _build_manual_straight_feature
    from ae_engine.operator_manual_marking_copy import _saved_copy_selection_key

    mark = _build_manual_straight_feature(Vec2(0, 0), 5, 0, "solid", 10, 5)
    old_owner = "inner-side-frame-owner:" + uuid4().hex
    new_owner = "inner-side-frame-owner:" + uuid4().hex
    left = SimpleNamespace(part_key=KEYS["left"], owner_id=old_owner, source_sha256="a" * 64)
    replacement = SimpleNamespace(part_key=KEYS["left"], owner_id=new_owner, source_sha256="a" * 64)
    right = SimpleNamespace(part_key=KEYS["right"], owner_id=old_owner, source_sha256="a" * 64)
    file_digest = "b" * 64
    left_choice = _saved_copy_selection_key(mark, "/donor.p6fold", left, file_digest)
    assert left_choice != _saved_copy_selection_key(mark, "/donor.p6fold", replacement, file_digest)
    assert left_choice != _saved_copy_selection_key(mark, "/donor.p6fold", right, file_digest)


def _main_export(host, root, monkeypatch, folder):
    folder.mkdir()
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


def test_native_saved_side_frame_copy_to_ordinary_door_main_save_open_dxf(
    actual_sources, tmp_path, monkeypatch,
):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    errors = _dialogs(monkeypatch)
    baseline = actual_sources[0][0]
    donor_input = write_project(
        tmp_path / "donor-input.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": baseline},
    )
    target_input = tmp_path / "target-input.p6fold"
    target_input.write_bytes((Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        def save(name):
            path = tmp_path / f"{name}.p6fold"
            monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path, read_project(path)["snapshot"]

        def open_marking_editor(key):
            if key == "door":
                host.fold_designer_app.activate_part(key)
                root.update()
            editor = host.open_part_hole_editor(key)
            root.update()
            if key != "door":
                _button(editor, "打標").invoke()
                root.update()
                editor = host.last_unified_hole_editor
            callback = editor._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars,
                             (cell.cell_contents for cell in callback.__closure__)))['s']
            return editor, state

        load(donor_input)
        editor, state = open_marking_editor(KEYS["left"])
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped()
        point = state.manual_marking_draft.context.render_data.material.representative_point()
        state.manual_mark_length.set("5")
        state.manual_mark_angle.set("0")
        editor._manual_marking_controls[0].invoke()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        donor_marks = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        assert len(donor_marks) == 1 and api.is_manual_straight_mark(donor_marks[0])
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors
        donor_path, donor_snapshot = save("donor-marked")
        donor_original = donor_path.read_bytes()
        donor_snapshot = read_project(donor_path)["snapshot"]
        donor_key = api.select_saved_upper_side_frame_marking_copy_part(donor_snapshot, side="left")
        donor_receipt = open_receiving_upper_side_frame_owner_receipt(
            donor_snapshot, donor_key, set_index=0, bay_index=0,
        )
        donor_geometry = api.selected_normal_marking_inventory(
            donor_key,
            api.resolve_saved_upper_side_frame_stock(
                donor_snapshot, donor_key, expected_owner=donor_receipt,
            ),
        )
        donor_opened = api.open_selected_ordinary_marking_modal_source(
            donor_snapshot, donor_geometry, donor_key,
        )
        assert api.open_workspace_owner_marking_draft(donor_snapshot, donor_opened).saved_marks == donor_marks
        choices = api.list_saved_endcap_marking_copy_candidates(
            _source_binding(donor_path, donor_snapshot),
        )
        assert len(choices) == 1 and choices[0][1] == "line"
        # The list comes from the owner ledger's authored marks; automatic Joint
        # marks in rendered stock are not copy candidates.

        load(target_input)
        target_path, target_snapshot = save("target")
        load(target_path)
        before = _main_export(host, root, monkeypatch, tmp_path / "before")
        assert before, "Main selected-DXF action produced no files"
        before_files = _bytes(tmp_path / "before")
        before_map = {name: _raw(path, {"CUTTING", "BEND", "BLIND_HOLE", "MARKING"})
                      for name, path in before.items()}
        target_original = target_path.read_bytes()

        editor, state = open_marking_editor("door")
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped(), "ordinary target copy control hidden"
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(donor_path))
        monkeypatch.setattr(simpledialog, "askstring", lambda *a, **kw: "上層內門左側框")
        state.manual_mark_copy_button.invoke()
        root.update()
        assert not errors, errors
        assert "點選目標" in state.manual_mark_status.cget("text")
        target_point = state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(target_point.x, target_point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        copied, = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        assert api.is_manual_straight_mark(copied) and copied != donor_marks[0]

        donor_path.write_bytes(donor_original + b"\n")
        changed_donor = sha256(donor_path.read_bytes()).hexdigest()
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists()
        assert ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors, errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert sha256(donor_path.read_bytes()).hexdigest() == changed_donor
        assert target_path.read_bytes() == target_original
        assert _bytes(tmp_path / "before") == before_files
        errors.clear()

        donor_path.write_bytes(donor_original)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        copied_path, copied_snapshot = save("copied")
        load(copied_path)
        copied_snapshot = read_project(copied_path)["snapshot"]
        owner = api.resolve_workspace_physical_root_owner(copied_snapshot, "door")
        record = api.read_workspace_marking_owner_record(copied_snapshot, owner)
        assert record is not None and record["features"] == (copied,)

        after = _main_export(host, root, monkeypatch, tmp_path / "after")
        # The single selected physical door keeps its stock; an authored
        # mark can change the geometry-derived DXF filename.
        old_path, = before.values()
        new_path, = after.values()
        assert _bytes(tmp_path / "before") == before_files
        stock_layers = {"CUTTING", "BEND", "BLIND_HOLE"}
        for path in (old_path, new_path):
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
        assert _raw(old_path, stock_layers) == _raw(new_path, stock_layers)
        before_marks = _raw(old_path, {"MARKING"})
        after_marks = _raw(new_path, {"MARKING"})
        assert len(after_marks) == len(before_marks) + 1
        added = list(after_marks)
        for original in before_marks:
            added.remove(original)
        assert len(added) == 1
        changed_mark_rows = [(new_path.name, len(before_marks), len(after_marks))]
        assert donor_path.read_bytes() == donor_original
        print("Main saved side-frame donor -> ordinary door: late source drift refused without replacing old DXFs; restored source accepted; Save/Open/DXF parity", changed_mark_rows, flush=True)
    finally:
        root.destroy()


def test_native_saved_explicit_bay2_side_frame_donor_to_ordinary_door(
    actual_sources, tmp_path, monkeypatch,
):
    """A stable Bay-2 owner, not its shared part key, identifies the donor."""
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from tests.test_issue3414_selected_side_frame_marking import (
        _draw_line, _open_marking, _save_as, _select_main_bay,
    )

    errors = _dialogs(monkeypatch)
    single = deepcopy(actual_sources[0][0])
    two_bay_layout, _removed = api.resize_receiving_operator_topology_with_removed_ids(
        single["receiving_layout"], set_index=0, bay_count=2,
    )
    seed = write_project(
        tmp_path / "two-bay-seed.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": {**single, "receiving_layout": two_bay_layout}},
    )
    target_input = tmp_path / "door-target-input.p6fold"
    target_input.write_bytes(
        (Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes(),
    )
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        # Main saves the actual two-Bay donor, then the operator selects Bay 2
        # through the existing Set/Bay adapter before marking that occupant.
        load(seed)
        source_path, _ = _save_as(host, monkeypatch, tmp_path, "two-bay-main-saved")
        load(source_path)
        _select_main_bay(host, root, 1)
        editor, state = _open_marking(host, root, KEYS["left"], errors)
        owner_1 = open_receiving_upper_side_frame_owner_receipt(
            current_workspace_marking_source(host.fold_designer_app, host=host),
            KEYS["left"], set_index=0, bay_index=0,
        )
        owner_2 = open_receiving_upper_side_frame_owner_receipt(
            current_workspace_marking_source(host.fold_designer_app, host=host),
            KEYS["left"], set_index=0, bay_index=1,
        )
        assert state.manual_marking_draft.owner_id == owner_2.owner_id
        assert owner_1.part_key == owner_2.part_key == KEYS["left"]
        assert owner_1.set_id == owner_2.set_id and owner_1.bay_id != owner_2.bay_id
        assert owner_1.owner_id != owner_2.owner_id
        donor_mark = _draw_line(host, root, editor, state)
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors
        source_path, _ = _save_as(host, monkeypatch, tmp_path, "bay2-marked-main-saved")
        donor_original = source_path.read_bytes()
        load(source_path)
        donor_snapshot = read_project(source_path)["snapshot"]
        donor_owner_1 = open_receiving_upper_side_frame_owner_receipt(
            donor_snapshot, KEYS["left"], set_index=0, bay_index=0,
        )
        donor_owner_2 = open_receiving_upper_side_frame_owner_receipt(
            donor_snapshot, KEYS["left"], set_index=0, bay_index=1,
        )
        assert donor_owner_1 == owner_1 and donor_owner_2 == owner_2
        assert api.read_workspace_marking_owner_record(donor_snapshot, owner_1.owner_id) is None
        bay2_record = api.read_workspace_marking_owner_record(donor_snapshot, owner_2.owner_id)
        assert bay2_record is not None and bay2_record["features"] == (donor_mark,)

        owner_choices = api.list_saved_upper_side_frame_marking_copy_owners(
            source_snapshot=donor_snapshot,
            source_project_path=source_path,
            source_project_sha256=sha256(donor_original).hexdigest(),
            side="left",
        )
        assert owner_choices == (donor_owner_1, donor_owner_2)
        from dataclasses import replace
        from gui_modules.editors.hole_editor_composition import _saved_copy_owner_labels
        # These receipts are from the real reopened saved two-Bay source;
        # filtering to just Bay 2 changes its chooser row, never its actual Bay.
        assert _saved_copy_owner_labels(api, donor_snapshot, (donor_owner_2,),
                                        "上層內門左側框") == ["1. 第1套／第2連：上層內門左側框"]
        with pytest.raises(ValueError, match="MANUAL_COPY_SET_BAY_OWNER_UNRESOLVED"):
            _saved_copy_owner_labels(api, donor_snapshot,
                                     (replace(donor_owner_2, bay_id="missing-bay"),),
                                     "上層內門左側框")
        with pytest.raises(ValueError, match="MANUAL_COPY_SET_BAY_OWNER_UNRESOLVED"):
            _saved_copy_owner_labels(api, donor_snapshot, (donor_owner_2, donor_owner_2),
                                     "上層內門左側框")
        source = dict(
            source_snapshot=donor_snapshot,
            source_project_path=source_path,
            source_project_sha256=sha256(donor_original).hexdigest(),
            source_part_key=KEYS["left"],
            source_owner_receipt=donor_owner_2,
            resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,
        )
        options = api.list_saved_endcap_marking_copy_candidates(source)
        assert len(options) == 1 and options[0][1] == "line"

        # Same part key at Bay 1 is not a donor alias for the Bay-2 mark.
        wrong_bay_source = {**source, "source_owner_receipt": donor_owner_1}
        with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP_MISSING"):
            api.list_saved_endcap_marking_copy_candidates(wrong_bay_source)

        # Retire and recreate Bay 2's same-shaped frame. Its old receipt must
        # remain stale even though the derived part key and Bay ID are reused.
        original_door = deepcopy(donor_snapshot["receiving_layout"]["sets"][0]["bays"][1]["door_state"])
        removed_door = deepcopy(original_door)
        removed_door["inner_doors"][0]["included_frame_sides"].remove("left")
        retired_layout = api.update_receiving_bay(
            donor_snapshot["receiving_layout"], set_index=0, bay_index=1,
            door_state=removed_door,
        )
        replaced_layout = api.update_receiving_bay(
            retired_layout, set_index=0, bay_index=1, door_state=original_door,
        )
        replaced = {**donor_snapshot, "receiving_layout": replaced_layout}
        replacement_path = write_project(
            tmp_path / "same-name-replacement.p6fold",
            {"schema": PROJECT_SCHEMA, "snapshot": replaced},
        )
        replacement_snapshot = read_project(replacement_path)["snapshot"]
        replacement_owner = open_receiving_upper_side_frame_owner_receipt(
            replacement_snapshot, KEYS["left"], set_index=0, bay_index=1,
        )
        assert replacement_owner.part_key == donor_owner_2.part_key
        assert replacement_owner.set_id == donor_owner_2.set_id
        assert replacement_owner.bay_id == donor_owner_2.bay_id
        assert replacement_owner.owner_id != donor_owner_2.owner_id
        stale_owner_source = {
            **source,
            "source_snapshot": replacement_snapshot,
            "source_project_path": replacement_path,
            "source_project_sha256": sha256(replacement_path.read_bytes()).hexdigest(),
        }
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_STALE"):
            api.list_saved_endcap_marking_copy_candidates(stale_owner_source)

        load(target_input)
        target_path, _target_snapshot = _save_as(host, monkeypatch, tmp_path, "ordinary-door-target")
        load(target_path)
        before_dir = tmp_path / "door-before"
        before = _main_export(host, root, monkeypatch, before_dir)
        assert len(before) == 1, sorted(before)
        before_bytes = _bytes(before_dir)
        before_stamps = {
            path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in before.values()
        }
        target_original = target_path.read_bytes()

        editor, state = _open_marking(host, root, "door", errors)
        assert state.manual_marking_draft.output_capability == "verified_normal"
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(source_path))
        monkeypatch.setattr(simpledialog, "askstring", lambda *a, **kw: "上層內門左側框")
        owner_choice = {"value": 1}
        owner_prompts = []

        def choose_owner(title, prompt, **kwargs):
            owner_prompts.append((title, prompt, kwargs["minvalue"], kwargs["maxvalue"]))
            return owner_choice["value"]

        monkeypatch.setattr(simpledialog, "askinteger", choose_owner)
        state.manual_mark_copy_button.invoke()
        root.update()
        assert owner_prompts == [(
            "選擇來源套／連",
            "明確選擇已存來源實體：\n"
            "1. 第1套／第1連：上層內門左側框\n"
            "2. 第1套／第2連：上層內門左側框",
            1, 2,
        )], owner_prompts
        for owner in owner_choices:
            assert all(identity not in owner_prompts[0][1]
                       for identity in (owner.set_id, owner.bay_id, owner.owner_id))
        assert "來源板件沒有可複製的打標群組" in state.manual_mark_status.cget("text")
        assert "MANUAL_COPY_SOURCE_GROUP_MISSING" not in state.manual_mark_status.cget("text")
        assert "點選目標" not in state.manual_mark_status.cget("text")
        assert target_path.read_bytes() == target_original
        assert _bytes(before_dir) == before_bytes
        assert {
            path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in before.values()
        } == before_stamps

        errors.clear()
        owner_choice["value"] = None
        state.manual_mark_copy_button.invoke()
        root.update()
        assert owner_prompts[-1] == owner_prompts[0]
        assert not errors and "點選目標" not in state.manual_mark_status.cget("text")
        assert not any(api.is_manual_mark(mark) for mark in state.live_context.feature_list)
        assert target_path.read_bytes() == target_original and _bytes(before_dir) == before_bytes

        owner_choice["value"] = 2
        state.manual_mark_copy_button.invoke()
        root.update()
        assert owner_prompts[-1] == owner_prompts[0]
        assert not errors, errors
        assert "點選目標" in state.manual_mark_status.cget("text")
        target_point = state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(target_point.x, target_point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        copied, = tuple(
            mark for mark in state.live_context.feature_list if api.is_manual_mark(mark)
        )
        assert api.is_manual_straight_mark(copied) and copied != donor_mark

        # A saved-source byte change after preview is rejected without changing
        # the target project or the already-existing formal DXF.
        source_path.write_bytes(donor_original + b"\n")
        changed_source_sha = sha256(source_path.read_bytes()).hexdigest()
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists()
        assert ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors, errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert sha256(source_path.read_bytes()).hexdigest() == changed_source_sha
        assert target_path.read_bytes() == target_original
        assert _bytes(before_dir) == before_bytes
        assert {
            path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in before.values()
        } == before_stamps
        errors.clear()

        source_path.write_bytes(donor_original)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        copied_path, _ = _save_as(host, monkeypatch, tmp_path, "door-after-bay2-copy")
        load(copied_path)
        copied_snapshot = read_project(copied_path)["snapshot"]
        target_owner = api.resolve_workspace_physical_root_owner(copied_snapshot, "door")
        record = api.read_workspace_marking_owner_record(copied_snapshot, target_owner)
        assert record is not None and record["features"] == (copied,)

        after_dir = tmp_path / "door-after"
        after = _main_export(host, root, monkeypatch, after_dir)
        assert len(after) == 1
        old_path, = before.values()
        new_path, = after.values()
        for path in (old_path, new_path):
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
        stock_layers = {"CUTTING", "BEND", "BLIND_HOLE"}
        assert _raw(old_path, stock_layers) == _raw(new_path, stock_layers)
        before_marks = _raw(old_path, {"MARKING"})
        after_marks = _raw(new_path, {"MARKING"})
        assert len(after_marks) == len(before_marks) + 1
        added = list(after_marks)
        for original in before_marks:
            added.remove(original)
        assert len(added) == 1
        assert source_path.read_bytes() == donor_original
        print(
            "Main Bay-2 owner donor -> ordinary door: explicit stable owner, same-name Bay rejected, "
            "late source drift refused, Save/Open and formal DXF passed",
            {"source_bay_id": owner_2.bay_id, "owner_id": owner_2.owner_id,
             "marking_delta": len(after_marks) - len(before_marks)},
            flush=True,
        )
    finally:
        root.destroy()


def test_side_frame_copy_rejects_reauthored_same_shape_retired_owner(actual_sources, tmp_path):
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit

    # Use the saved Main-generated project shape. A fresh in-memory receiving
    # draft has no persisted settings/workspace and is intentionally not an
    # admissible saved donor.
    snapshot = actual_sources[0][0]
    side_key = KEYS["left"]

    def mark_side(current):
        owner = open_receiving_upper_side_frame_owner_receipt(
            current, side_key, set_index=0, bay_index=0,
        )
        canonical = api.resolve_saved_upper_side_frame_stock(
            current, side_key, expected_owner=owner,
        )
        geometry = api.selected_normal_marking_inventory(side_key, canonical)
        receipt = api.open_selected_ordinary_marking_modal_source(current, geometry, side_key)
        draft = api.open_workspace_owner_marking_draft(current, receipt)
        point = receipt.context.render_data.material.representative_point()
        mark = api.create_physical_sheet_mark(
            receipt, (), tool="line", midpoint=Vec2(point.x, point.y), length=5, angle_deg=0,
        )
        update = api.prepare_workspace_owner_marking_commit(current, draft, receipt, (mark,))
        result = deepcopy(current)
        result[api.ROOT_MARKING_STORE_KEY] = apply_workspace_owner_marking_commit(current, update, receipt)
        return result, mark

    first, old_mark = mark_side(snapshot)
    source_path = write_project(
        tmp_path / "donor.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": first},
    )
    first = read_project(source_path)["snapshot"]
    old_source = _source_binding(source_path, first)
    old_choice, old_kind, old_x, old_y, old_size = api.list_saved_endcap_marking_copy_candidates(old_source)[0]
    old_owner = api.resolve_saved_upper_side_frame_occupant(first, side_key)

    original_door = deepcopy(first["receiving_layout"]["sets"][0]["bays"][0]["door_state"])
    removed_door = deepcopy(original_door)
    removed_door["inner_doors"][0]["included_frame_sides"].remove("left")

    def set_door(current, door):
        return {
            **current,
            "receiving_layout": api.update_receiving_bay(
                current["receiving_layout"], set_index=0, bay_index=0, door_state=door,
            ),
        }

    retired = set_door(first, removed_door)
    replacement = set_door(retired, original_door)
    new_owner = api.resolve_saved_upper_side_frame_occupant(replacement, side_key)
    assert new_owner and new_owner != old_owner
    replacement, new_mark = mark_side(replacement)
    assert api.is_manual_straight_mark(old_mark) and api.is_manual_straight_mark(new_mark)
    assert old_mark.points == new_mark.points
    write_project(source_path, {"schema": PROJECT_SCHEMA, "snapshot": replacement})
    replacement = read_project(source_path)["snapshot"]
    new_source = _source_binding(source_path, replacement)
    new_choice, new_kind, new_x, new_y, new_size = api.list_saved_endcap_marking_copy_candidates(new_source)[0]
    assert (new_kind, new_x, new_y, new_size) == (old_kind, old_x, old_y, old_size)
    assert new_choice != old_choice

    target_path = tmp_path / "target.p6fold"
    target_path.write_bytes((Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    target_snapshot = read_project(target_path)["snapshot"]
    target = _target_binding(target_snapshot, target_path)
    before_dir = tmp_path / "target-before"
    before = api.save_selected_resolved_manufacturing_dxf(
        target_snapshot, target["target_live_geometry"], {"door": True}, before_dir,
    )
    old_files = _bytes(before_dir)
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS"):
        api.verify_saved_endcap_marking_copy(
            source_group_id=old_choice, source=new_source, target=target,
        )
    assert _bytes(before_dir) == old_files
    assert before
    with pytest.raises(ValueError, match="MANUAL_COPY_SIDE_FRAME_ORDINARY_TARGET_REQUIRED"):
        api.verify_saved_endcap_marking_copy(
            source_group_id=new_choice,
            source=new_source,
            target={**target, "target_part_key": "head"},
        )
    assert _bytes(before_dir) == old_files
    print("same-shape replacement rejected: owner", old_owner, "->", new_owner,
          "manual mark choice", old_choice, "->", new_choice, flush=True)


def test_native_right_donor_distinguishes_left_owner_and_preserves_stock(
    actual_sources, tmp_path, monkeypatch,
):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    errors = _dialogs(monkeypatch)
    baseline = actual_sources[0][0]
    donor_input = write_project(
        tmp_path / "donor-input.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": baseline},
    )
    target_input = tmp_path / "target-input.p6fold"
    target_input.write_bytes((Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        def save(name):
            path = tmp_path / f"{name}.p6fold"
            monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path, read_project(path)["snapshot"]

        def open_marking_editor(key):
            if key == "door":
                host.fold_designer_app.activate_part(key)
                root.update()
            editor = host.open_part_hole_editor(key)
            root.update()
            if key != "door":
                _button(editor, "打標").invoke()
                root.update()
                editor = host.last_unified_hole_editor
            callback = editor._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars,
                             (cell.cell_contents for cell in callback.__closure__)))['s']
            return editor, state

        load(donor_input)

        def draw_side(side, length):
            editor, state = open_marking_editor(KEYS[side])
            assert state.manual_marking_draft.output_capability == "verified_normal"
            assert state.manual_mark_copy_button.winfo_ismapped()
            point = state.manual_marking_draft.context.render_data.material.representative_point()
            state.manual_mark_length.set(str(length))
            state.manual_mark_angle.set("0")
            editor._manual_marking_controls[0].invoke()
            x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
            host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
            root.update()
            marks = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
            assert len(marks) == 1 and api.is_manual_straight_mark(marks[0])
            _actual_editor_confirm(editor)
            root.update()
            assert not errors and not editor.winfo_exists(), errors
            return marks
        left_marks = draw_side("left", 5)
        donor_marks = draw_side("right", 7)
        assert left_marks != donor_marks
        donor_path, donor_snapshot = save("donor-marked")
        donor_original = donor_path.read_bytes()
        donor_snapshot = read_project(donor_path)["snapshot"]
        owners = [api.resolve_saved_upper_side_frame_occupant(donor_snapshot, KEYS[x]) for x in ("left","right")]
        assert all(owners) and owners[0] != owners[1], owners
        assert api.read_workspace_marking_owner_record(donor_snapshot, owners[0])["features"] == left_marks
        assert api.read_workspace_marking_owner_record(donor_snapshot, owners[1])["features"] == donor_marks

        donor_key = api.select_saved_upper_side_frame_marking_copy_part(donor_snapshot, side="right")
        donor_receipt = open_receiving_upper_side_frame_owner_receipt(
            donor_snapshot, donor_key, set_index=0, bay_index=0,
        )
        donor_geometry = api.selected_normal_marking_inventory(
            donor_key,
            api.resolve_saved_upper_side_frame_stock(
                donor_snapshot, donor_key, expected_owner=donor_receipt,
            ),
        )
        donor_opened = api.open_selected_ordinary_marking_modal_source(
            donor_snapshot, donor_geometry, donor_key,
        )
        assert api.open_workspace_owner_marking_draft(donor_snapshot, donor_opened).saved_marks == donor_marks
        choices = api.list_saved_endcap_marking_copy_candidates(
            _source_binding(donor_path, donor_snapshot, side="right"),
        )
        assert len(choices) == 1 and choices[0][1] == "line"
        # The list comes from the owner ledger's authored marks; automatic Joint
        # marks in rendered stock are not copy candidates.

        load(target_input)
        target_path, target_snapshot = save("target")
        load(target_path)
        before = _main_export(host, root, monkeypatch, tmp_path / "before")
        assert before, "Main selected-DXF action produced no files"
        before_files = _bytes(tmp_path / "before")
        before_map = {name: _raw(path, {"CUTTING", "BEND", "BLIND_HOLE", "MARKING"})
                      for name, path in before.items()}
        target_original = target_path.read_bytes()

        editor, state = open_marking_editor("door")
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped(), "ordinary target copy control hidden"
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(donor_path))
        monkeypatch.setattr(simpledialog, "askstring", lambda *a, **kw: "上層內門右側框")
        state.manual_mark_copy_button.invoke()
        root.update()
        assert not errors, errors
        assert "點選目標" in state.manual_mark_status.cget("text")
        target_point = state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(target_point.x, target_point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        copied, = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        assert api.is_manual_straight_mark(copied) and copied != donor_marks[0]

        donor_path.write_bytes(donor_original + b"\n")
        changed_donor = sha256(donor_path.read_bytes()).hexdigest()
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists()
        assert ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors, errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert sha256(donor_path.read_bytes()).hexdigest() == changed_donor
        assert target_path.read_bytes() == target_original
        assert _bytes(tmp_path / "before") == before_files
        errors.clear()

        donor_path.write_bytes(donor_original)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        copied_path, copied_snapshot = save("copied")
        load(copied_path)
        copied_snapshot = read_project(copied_path)["snapshot"]
        owner = api.resolve_workspace_physical_root_owner(copied_snapshot, "door")
        record = api.read_workspace_marking_owner_record(copied_snapshot, owner)
        assert record is not None and record["features"] == (copied,)

        after = _main_export(host, root, monkeypatch, tmp_path / "after")
        # The single selected physical door keeps its stock; an authored
        # mark can change the geometry-derived DXF filename.
        old_path, = before.values()
        new_path, = after.values()
        assert _bytes(tmp_path / "before") == before_files
        stock_layers = {"CUTTING", "BEND", "BLIND_HOLE"}
        for path in (old_path, new_path):
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
        assert _raw(old_path, stock_layers) == _raw(new_path, stock_layers)
        before_marks = _raw(old_path, {"MARKING"})
        after_marks = _raw(new_path, {"MARKING"})
        assert len(after_marks) == len(before_marks) + 1
        added = list(after_marks)
        for original in before_marks:
            added.remove(original)
        assert len(added) == 1
        import math
        from collections import Counter
        def dxf_lines(path):
            rows = []
            for e in ezdxf.readfile(path).modelspace():
                if e.dxf.layer != "MARKING":
                    continue
                if e.dxftype() == "LINE":
                    points = [tuple(e.dxf.start)[:2], tuple(e.dxf.end)[:2]]
                elif e.dxftype() == "LWPOLYLINE" and not e.closed and len(e) == 2:
                    raw = list(e.get_points("xyb"))
                    assert all(abs(v[2]) < 1e-9 for v in raw)
                    points = [tuple(v[:2]) for v in raw]
                else:
                    continue
                rows.append(tuple(sorted(tuple(round(float(v),8) for v in pt) for pt in points)))
            return Counter(rows)
        gained = list((dxf_lines(new_path) - dxf_lines(old_path)).elements())
        assert len(gained) == 1, gained
        assert abs(math.dist(*gained[0])-7.0) < 1e-6, gained
        print("RIGHT_ONLY_LINE",gained[0],"LENGTH",math.dist(*gained[0]),"DISTINCT_OWNERS",len(set(owners)),flush=True)

        changed_mark_rows = [(new_path.name, len(before_marks), len(after_marks))]
        assert donor_path.read_bytes() == donor_original
        print("Main saved side-frame donor -> ordinary door: late source drift refused without replacing old DXFs; restored source accepted; Save/Open/DXF parity", changed_mark_rows, flush=True)
    finally:
        root.destroy()
