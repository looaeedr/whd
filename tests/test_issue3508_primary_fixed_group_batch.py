"""Native Primary transaction for paired fixed-hole group batch edits."""
import os
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


LEFT = "fixed:front_left_return:bottom"
RIGHT = "fixed:front_right_return:top"


def _source():
    spec = WirePullBoxSpec(637., 1200., 223., 3.)
    manual_hole = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400., 600.))
    mark = replace(manual_hole, layer="MARKING", diameter=2., offset=Vec2(420., 620.))
    sizes = (
        api.make_wire_pull_hole_size_override(LEFT, "box_body", diameter=6.1),
        api.make_wire_pull_hole_size_override(RIGHT, "lid", slot_width=10., slot_length=18.),
    )
    manual = (("box_body", (manual_hole, mark)),)
    plain = api.propose_wire_pull_holes(spec, manual=manual, sizes=sizes)
    assert not plain.conflicts
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400., 150., 500., 210.),
        manual=manual, overrides=plain.overrides, additions=plain.additions,
        removed=plain.removed, sizes=sizes,
    )
    assert not proposal.conflicts
    for group in (LEFT, RIGHT):
        assert {member.part_key for member in proposal.members if member.group_id == group} == {
            "box_body", "lid",
        }
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    return snapshot, plain, proposal, manual_hole, mark, sizes


def _descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from _descendants(child)


def _select_fixed_groups(controls, wanted):
    rows = controls.fixed_group_list.get(0, "end")
    indices = [i for i, row in enumerate(rows) if any(group in row for group in wanted)]
    assert len(indices) == len(wanted), (wanted, rows)
    controls.fixed_group_list.selection_clear(0, "end")
    for index in indices:
        controls.fixed_group_list.selection_set(index)


def _fingerprints(folder):
    return {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in Path(folder).glob("*.dxf")
    }


def test_fixed_group_operator_copy_keeps_raw_mixed_diagnostics_out_of_status(caplog):
    from gui_modules.application.wire_pull_operator_copy import fixed_group_error_text

    raw = 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE：讀取路徑 /專案/工件.p6fold 失敗'
    text = fixed_group_error_text(ValueError(raw))
    assert text == '固定孔組操作未完成，請核對專案來源、所選孔組及輸入後重試。'
    assert 'WIRE_PULL_' not in text and '/專案/' not in text
    assert raw in caplog.text
    authored = '請先確認、取消或撤除蓋板封印設定，再編輯箱體。'
    assert fixed_group_error_text(ValueError(authored)) == authored
    assert fixed_group_error_text(ValueError('WIRE_PULL_REAR_FIXED_RIM_SOURCE_REQUIRED')) == (
        '找不到可配置配對孔的後蓋留邊，請檢查開口與板料。'
    )
    assert 'WIRE_PULL_REAR_FIXED_RIM_SOURCE_REQUIRED' in caplog.text


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires native Tk display")
def test_primary_fixed_groups_batch_cancel_save_open_restore_and_stale(tmp_path, monkeypatch, caplog):
    from gui import Phase6PrimaryApplication

    source, plain, original_proposal, manual_hole, mark, sizes = _source()
    source_path = write_project(tmp_path / "source.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": source,
    })
    receipt = api.inspect_wire_pull_saved_export(source_path)
    assert receipt.manufacturing_blocker is None

    qualified = api.build_wire_pull_project_snapshot(
        plain.spec,
        api.propose_wire_pull_holes(plain.spec, manual=plain.manual, sizes=sizes),
    )
    qualified_path = write_project(tmp_path / "qualified.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": qualified,
    })
    qualified_receipt = api.inspect_wire_pull_saved_export(qualified_path)
    assert qualified_receipt.manufacturing_blocker is None
    dxf_folder = tmp_path / "existing_dxf"
    dxf_folder.mkdir()
    assert len(api.save_wire_pull_saved_project_dxf(
        qualified_path, dxf_folder, expected_source_sha256=qualified_receipt.source_sha256,
    )) == 4
    old_dxf = _fingerprints(dxf_folder)
    assert len(old_dxf) == 4

    errors, messages = [], []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **kw: messages.append(a))
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    root.report_callback_exception = lambda *a: errors.append(a)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(source_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert not errors and not messages, (errors, messages)
        controls = designer._wire_pull_source_controls
        assert controller.committed_snapshot() == source

        # Actual operator controls must explain the refusal without leaking an Engine ID.
        controls.fixed_group_list.selection_clear(0, "end")
        for button in (controls.remove_fixed_groups_button, controls.restore_fixed_groups_button):
            assert not button.invoke()
            root.update()
            assert controls.status.get() == "請先選取要變更的固定孔組。"
            assert controls._preview is None
            assert controller.committed_snapshot() == source
        _select_fixed_groups(controls, (LEFT,))
        for button in (controls.remove_fixed_groups_button, controls.restore_fixed_groups_button):
            assert not button.invoke()
            root.update()
            assert controls.status.get() == "批次變更至少需要選取兩組固定孔。"
            assert controls._preview is None
            assert controller.committed_snapshot() == source
        _select_fixed_groups(controls, (LEFT, RIGHT))
        assert not controls.restore_fixed_groups_button.invoke()
        root.update()
        assert controls.status.get() == "所選固定孔組的狀態不符；請重新選取可移除或已移除的固定孔組。"
        assert controls._preview is None
        assert controller.committed_snapshot() == source
        assert _fingerprints(dxf_folder) == old_dxf
        for diagnostic in ("WIRE_PULL_FIXED_GROUP_SELECTION_REQUIRED",
                           "WIRE_PULL_FIXED_GROUP_BATCH_REQUIRED",
                           "WIRE_PULL_FIXED_GROUP_STATE_CHANGED"):
            assert diagnostic in caplog.text

        _select_fixed_groups(controls, (LEFT, RIGHT))
        controls.remove_fixed_groups_button.invoke()
        root.update()
        assert not errors, errors
        assert controller.committed_snapshot() == source
        deleted_proposal, _ = api.restore_wire_pull_project_snapshot(controls._preview[1])
        assert {LEFT, RIGHT}.issubset(set(deleted_proposal.removed))
        assert not any(m.group_id in (LEFT, RIGHT) for m in deleted_proposal.members)
        assert dict(deleted_proposal.manual)["box_body"] == dict(original_proposal.manual)["box_body"]
        assert deleted_proposal.sizes == sizes
        assert api.wire_pull_rear_opening_bounds(deleted_proposal) == (400., 150., 500., 210.)

        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert controls._preview is None

        _select_fixed_groups(controls, (LEFT, RIGHT))
        controls.remove_fixed_groups_button.invoke()
        root.update()
        controls.confirm_button.invoke()
        root.update()
        assert not errors, errors
        deleted = controller.committed_snapshot()
        deleted_proposal, _ = api.restore_wire_pull_project_snapshot(deleted)
        assert {LEFT, RIGHT}.issubset(set(deleted_proposal.removed))
        assert not any(m.group_id in (LEFT, RIGHT) for m in deleted_proposal.members)
        assert dict(deleted_proposal.manual)["box_body"] == dict(original_proposal.manual)["box_body"]
        assert deleted_proposal.sizes == sizes
        assert api.wire_pull_rear_opening_bounds(deleted_proposal) == (400., 150., 500., 210.)
        assert manual_hole in dict(deleted_proposal.manual)["box_body"]
        assert mark in dict(deleted_proposal.manual)["box_body"]

        deleted_path = tmp_path / "deleted.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(deleted_path))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(deleted_path)["snapshot"] == deleted
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(deleted_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert controller.committed_snapshot() == deleted

        from tests.test_issue3508_rear_opening_gui import _assert_main_formal_four_dxfs
        _assert_main_formal_four_dxfs(root, designer, monkeypatch, tmp_path / "formal-dxf")
        assert _fingerprints(dxf_folder) == old_dxf

        _select_fixed_groups(controls, (LEFT, RIGHT))
        controls.restore_fixed_groups_button.invoke()
        root.update()
        assert not errors, errors
        staged_restore, _ = api.restore_wire_pull_project_snapshot(controls._preview[1])
        assert not ({LEFT, RIGHT} & set(staged_restore.removed))
        for group in (LEFT, RIGHT):
            assert tuple(m for m in staged_restore.members if m.group_id == group) == tuple(
                m for m in original_proposal.members if m.group_id == group
            )
        assert controller.committed_snapshot() == deleted
        controls.confirm_button.invoke()
        root.update()
        restored = controller.committed_snapshot()
        restored_proposal, _ = api.restore_wire_pull_project_snapshot(restored)
        for group in (LEFT, RIGHT):
            assert tuple(m for m in restored_proposal.members if m.group_id == group) == tuple(
                m for m in original_proposal.members if m.group_id == group
            )
        assert restored_proposal.sizes == sizes
        assert dict(restored_proposal.manual)["box_body"] == dict(original_proposal.manual)["box_body"]
        assert api.wire_pull_rear_opening_bounds(restored_proposal) == (400., 150., 500., 210.)

        restored_path = tmp_path / "restored.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(restored_path))
        designer.project_file_menu.invoke(2)
        root.update()
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(restored_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert read_project(restored_path)["snapshot"] == restored
        assert controller.committed_snapshot() == restored

        _select_fixed_groups(controls, (LEFT, RIGHT))
        controls.remove_fixed_groups_button.invoke()
        root.update()
        stale_preview = controls._preview
        assert stale_preview is not None
        other_proposal = api.propose_wire_pull_holes_with_rear_opening(
            original_proposal.spec,
            replace(original_proposal.options, opposite_diagonal=not original_proposal.options.opposite_diagonal),
            flat_bounds=(400., 150., 500., 210.), manual=original_proposal.manual,
            overrides=original_proposal.overrides, additions=original_proposal.additions,
            removed=original_proposal.removed, sizes=original_proposal.sizes,
        )
        other_source = api.build_wire_pull_project_snapshot(other_proposal.spec, other_proposal)
        controller.confirm_designer(other_source)
        controls.confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == other_source
        assert controls.status.get() == "目前視窗的專案來源已變更，請重新開啟專案後再預覽。"
        assert "WIRE_PULL_FIXED_GROUP_SOURCE_STALE" in caplog.text
        assert controls._preview is stale_preview
        assert _fingerprints(dxf_folder) == old_dxf
        assert not errors, errors
    finally:
        root.destroy()
