"""#3414 real Primary target editor: operator chooses saved source file, copy→Undo→DXF."""
from __future__ import annotations

from pathlib import Path
from hashlib import sha256
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from phase6_project_file import write_project, read_project, PROJECT_SCHEMA
from tests.test_issue3412_manual_marking_first_sheet import actual_sheet
from tests.test_issue3413_manual_group_engine import _group
from tests.test_issue3413_primary_group_real_tk import (
    _actual_editor_confirm, _real_part,
)
from tests.test_issue2517_baseplate_alias_snapshot_finalscene_dxf_parity import _configured
from tests.test_issue3414_box_body_piece_marking_native import (
    test_three_piece_drawing_double_click_save_reopen_and_dxf as _run_saved_box_body_piece_copy_main,
)
from tests.test_issue3414_box_body_piece_copy_vault_targets import (
    assert_receiving_target_remains_ineligible as _assert_receiving_target_ineligible,
    test_true_main_actual_piece_donor as _run_saved_piece_copy_to_vault_ordinary_target,
)


@pytest.mark.requires_tk_display
def test_primary_true_main_saved_box_body_piece_copy_to_endcap(tmp_path, monkeypatch):
    """Canonical Main owner for split-piece copying to certified ordinary targets."""
    _run_saved_box_body_piece_copy_main(tmp_path, monkeypatch)
    door_case = tmp_path / "vault-door-target"
    door_case.mkdir()
    _run_saved_piece_copy_to_vault_ordinary_target(
        "box_body:left_side", "door", "箱身左側片", door_case, monkeypatch,
    )
    base_case = tmp_path / "vault-base-target"
    base_case.mkdir()
    _run_saved_piece_copy_to_vault_ordinary_target(
        "box_body:back", "base_plate", "箱身後片", base_case, monkeypatch,
    )
    _assert_receiving_target_ineligible(tmp_path, "door")
    _assert_receiving_target_ineligible(tmp_path, "base_plate")


def test_primary_true_canvas_target_selected_saved_group_copy_undo_reopen_normal_dxf(
    actual_sheet, tmp_path, monkeypatch, caplog,
):
    import gui
    from gui_modules.application.physical_part_hole_editor import (
        open_workspace_sheet_editor,
    )

    source = _configured("受電箱")
    group = _group(actual_sheet, kind="quad_l", pattern="dashed", dash=2, gap=5)
    source["part_features"] = {"base_plate": [group]}
    source["workspace"] = {"part_features": {"base_plate": [group]}}
    origin = Path(write_project(
        tmp_path / "source-A.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": source},
    ))
    target = _configured("受電箱")
    # Bottom-left corner of the copied group at (150, 110) is (130, 95).
    # The real target already has a CUTTING hole at that point.
    existing_hole = CircleFeature(diameter=12, anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,
                                  offset=Vec2(130, 95), layer="CUTTING")
    target["part_features"] = {"base_plate": [existing_hole]}
    target["workspace"] = {"part_features": {"base_plate": [existing_hole]}}
    destination = Path(write_project(
        tmp_path / "target-B.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": target},
    ))
    final_target = tmp_path / "target-B-copy.p6fold"
    dxf = tmp_path / "target-B-copy.dxf"
    old_id = api.group_parameters(group)["group_id"]

    root = tk.Tk()
    root.geometry("1400x900+0+0")
    root.update_idletasks()
    root.update()
    try:
        host = gui.Phase6PrimaryApplication(root)
        designer = host.fold_designer_app
        host.load_phase6_project(destination, open_designer=True)
        assert host.fold_designer_window is root
        assert host.project_controller.project_path == str(destination)
        designer._refresh_add_part_menu()
        menu = designer.add_part_menu
        plate_rows = [i for i in range(menu.index("end") + 1)
                      if menu.type(i) == "command"
                      and "底板" in menu.entrycget(i, "label")]
        assert len(plate_rows) == 1
        menu.invoke(plate_rows[0])
        root.update()
        assert "base_plate" in designer.designer_workspace.available_parts
        # The checkout intentionally need not contain the operator's private
        # hole catalogs. Supply one genuine OpenHole CSV through the existing
        # resource-root dependency, not a replacement loader or fake row.
        from ae_engine import ae_endcap
        fixture_root = tmp_path / "catalog-resource"
        catalog_dir = fixture_root / "基準檔" / "開孔"
        catalog_dir.mkdir(parents=True)
        (catalog_dir / "開孔.csv").write_text(
            "器具開孔名稱,加工孔徑尺寸,\nQA圓孔6,6,\n", encoding="utf-8-sig",
        )
        original_resource_path = ae_endcap.get_resource_path
        with monkeypatch.context() as resource_patch:
            resource_patch.setattr(
                ae_endcap, "get_resource_path",
                lambda relative: str(fixture_root / relative)
                if relative == "基準檔" else original_resource_path(relative),
            )
            assert Path(api.operator_hole_catalog_root_path()) == catalog_dir
            open_workspace_sheet_editor(host, "base_plate")
        editor = host.last_unified_hole_editor
        root.update()
        assert editor.winfo_exists() == 1
        copied = getattr(editor, "_manual_group_copy_from_saved", None)
        assert callable(copied), "COPY_MUST_BE_REAL_PRIMARY_HOLE_EDITOR_ACTION"
        state = dict(zip(
            editor._manual_marking_place.__code__.co_freevars,
            (cell.cell_contents for cell in editor._manual_marking_place.__closure__),
        ))["s"]
        assert state.manual_mark_copy_button.winfo_ismapped()
        assert state.manual_mark_copy_button.cget("text") == "從另存專案複製群組"
        # The native Tk controls and real catalog loader are unchanged.
        monkeypatch.setattr(
            filedialog, "askopenfilename", lambda **kwargs: str(origin),
        )
        def click_target(point, *, event_time=None):
            px, py = state.canvas_view.transform.world_to_canvas(point)
            world = state.canvas_view.canvas_to_world(round(px), round(py))
            assert world is not None
            event_options = {} if event_time is None else {"time": event_time}
            state.canvas.event_generate("<ButtonPress-1>", x=round(px), y=round(py), **event_options)
            state.canvas.event_generate("<ButtonRelease-1>", x=round(px), y=round(py), **event_options)
            root.update()
            return world

        def choose():
            state.manual_mark_copy_button.invoke()
            root.update()
            assert not any(api.is_manual_group(f) for f in state.live_context.feature_list)
            assert "目標群組中心" in state.manual_mark_status.cget("text")

        source_before, target_before = origin.read_bytes(), destination.read_bytes()

        # The actual Main Canvas must show the Engine's missing-spacing
        # rejection in Traditional Chinese and not create a draft row.
        original_rows = tuple(state.live_context.feature_list)
        state.manual_group_spacing_x.set("")
        state.manual_group_spacing_y.set("30")
        state.manual_group_tools["quad_l"].invoke()
        click_target(Vec2(110, 100))
        message = state.manual_mark_status.cget("text")
        assert "請輸入大於零的 X 向群組間距" in message
        assert "MANUAL_GROUP_" not in message
        assert "MANUAL_GROUP_SPACING_X_REQUIRED" in caplog.text
        assert tuple(state.live_context.feature_list) == original_rows
        assert str(state.confirm_all_btn.cget("state")) == "disabled"
        state.manual_mark_select_button.invoke()
        root.update()
        assert not state.manual_mark_status.cget("text")
        assert str(state.confirm_all_btn.cget("state")) == "normal"

        # Keep an unrelated valid hole draft while exercising the real
        # Copy button's file-selection stage (not canvas placement).
        state.selected_catalog_text.set("＋ 自訂圓孔")
        state.var_d.set("6")
        state.var_blind.set(False)
        state.insert_btn.invoke()
        click_target(Vec2(200, 140))
        assert len(state.live_context.feature_list) == 2
        assert not any(api.is_manual_group(f) for f in state.live_context.feature_list)
        if state.insert_mode[0]:
            state.insert_btn.invoke()
        root.update()
        unrelated = state.hole_session.snapshot()
        assert str(state.confirm_all_btn.cget("state")) == "normal"

        # Canceling the chooser is not a rejected source.
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: "")
        state.manual_mark_copy_button.invoke()
        root.update()
        state.canvas.event_generate("<Configure>")
        root.update()
        assert not state.manual_mark_status.cget("text")
        assert not state.manual_mark_mode[0]
        assert state.hole_session.snapshot() == unrelated

        # Replace the selected saved source with another valid project
        # containing no manual group, before opening the file chooser.
        clean_source = _configured("受電箱")
        clean_source["part_features"] = {"base_plate": []}
        clean_source["workspace"] = {"part_features": {"base_plate": []}}
        write_project(origin, {"schema": PROJECT_SCHEMA, "snapshot": clean_source})
        clean_bytes = origin.read_bytes()
        assert not read_project(origin)["snapshot"]["part_features"]["base_plate"]
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(origin))
        state.manual_mark_copy_button.invoke()
        root.update()
        selection_warning = state.manual_mark_status.cget("text")
        assert "來源板件沒有可複製的打標群組" in selection_warning, selection_warning
        assert "MANUAL_COPY_SOURCE_GROUP_MISSING" not in selection_warning
        assert "MANUAL_COPY_SOURCE_GROUP_MISSING" in caplog.text
        assert not state.manual_mark_mode[0]
        state.canvas.event_generate("<Configure>")
        root.update()
        assert state.manual_mark_status.cget("text") == selection_warning
        assert str(state.confirm_all_btn.cget("state")) == "normal"
        assert state.hole_session.snapshot() == unrelated
        assert origin.read_bytes() == clean_bytes
        assert destination.read_bytes() == target_before

        # A deliberate tool selection clears the warning, not the draft.
        state.manual_mark_select_button.invoke()
        root.update()
        assert not state.manual_mark_status.cget("text")
        assert state.hole_session.snapshot() == unrelated
        state.undo_btn.invoke()
        root.update()
        assert tuple(state.live_context.feature_list) == (existing_hole,)
        origin.write_bytes(source_before)

        # Source selection alone never inserts a draft or Undo action.
        depth = state.hole_session.snapshot().undo_depth
        choose()
        assert state.hole_session.snapshot().undo_depth == depth
        state.manual_mark_escape()
        root.update()
        assert state.hole_session.snapshot().undo_depth == depth
        choose()
        state.undo_btn.invoke()
        root.update()
        assert state.hole_session.snapshot().undo_depth == depth
        # A valid source cannot authorize a real hole collision. Configure
        # events and passive redraw must retain the warning and pending source.
        choose()
        click_target(Vec2(150, 110))
        assert not any(api.is_manual_group(f) for f in state.live_context.feature_list)
        assert state.hole_session.snapshot().undo_depth == depth
        warning = state.manual_mark_status.cget("text")
        assert "跨板定位被拒絕" in warning and "重新選點" in warning
        assert "完整筆畫" in warning and "孔" in warning, warning
        state.canvas.event_generate("<Configure>")
        root.update()
        assert state.manual_mark_status.cget("text") == warning
        assert str(state.confirm_all_btn.cget("state")) == "disabled"
        # No second file picker: a new valid click immediately places it.
        click_target(Vec2(200, 140))
        assert len([f for f in state.live_context.feature_list if api.is_manual_group(f)]) == 1
        state.undo_btn.invoke()
        root.update()
        assert tuple(state.live_context.feature_list) == (existing_hole,)
        assert state.hole_session.snapshot().undo_depth == depth

        # Native insert button and ordinary catalog double-click must both
        # abandon the copy before the very first real hole canvas click.
        for route in ("button", "catalog"):
            choose()
            if route == "button":
                state.selected_catalog_text.set("＋ 自訂圓孔")
                state.var_d.set("6")
                state.var_blind.set(False)
                state.insert_btn.invoke()
            else:
                # A real small round catalog opening, not a custom shortcut.
                rows = state.catalog_list.get(0, "end")
                matches = [i for i, label in enumerate(rows)
                           if label in state.catalog_by_label
                           and state.catalog_by_label[label].name == "QA圓孔6"]
                assert len(matches) == 1, "real CSV fixture must populate the Tk catalog"
                index, = matches
                definition = state.catalog_by_label[rows[index]]
                assert (definition.shape, definition.process, definition.diameter) == (
                    "circle", "CUTTING", 6.0,
                )
                state.catalog_list.see(index)
                root.update()
                x, y, w, h = state.catalog_list.bbox(index)
                # Tk synthesizes Double from consecutive real presses.
                for _ in range(2):
                    state.catalog_list.event_generate("<ButtonPress-1>", x=x+3, y=y+h//2)
                    state.catalog_list.event_generate("<ButtonRelease-1>", x=x+3, y=y+h//2)
                root.update()
            assert state.insert_mode[0]
            assert not state.manual_mark_mode[0]
            assert "目標群組中心" not in state.manual_mark_status.cget("text")
            click_target(Vec2(200, 140))
            assert len(state.live_context.feature_list) == 2
            assert not any(api.is_manual_group(f) for f in state.live_context.feature_list)
            assert state.live_context.feature_list[-1].layer in ("CUTTING", "BLIND_HOLE")
            if route == "catalog":
                inserted = state.live_context.feature_list[-1]
                assert (inserted.source_type, inserted.layer, inserted.diameter) == (
                    "QA圓孔6", "CUTTING", 6.0,
                )
            state.undo_btn.invoke()
            root.update()
            assert tuple(state.live_context.feature_list) == (existing_hole,)
            if state.insert_mode[0]:
                state.insert_btn.invoke()
            root.update()

        # Saved source changed while waiting for the click.
        choose()
        origin.write_bytes(source_before + b"\n")
        click_target(Vec2(150, 110))
        assert not any(api.is_manual_group(f) for f in state.live_context.feature_list)
        assert "來源專案儲存後已變更" in state.manual_mark_status.cget("text")
        assert "SOURCE_SAVED_SOURCE_CHANGED" not in state.manual_mark_status.cget("text")
        assert "SOURCE_SAVED_SOURCE_CHANGED" in caplog.text
        stale_warning = state.manual_mark_status.cget("text")
        state.canvas.event_generate("<Configure>")
        root.update()
        assert state.manual_mark_status.cget("text") == stale_warning
        origin.write_bytes(source_before)
        assert not state.manual_mark_mode[0]
        # Native Tk can classify the second physical press at the same
        # coordinates as a multi-click, even after the user rearms Copy.
        click_target(Vec2(200, 140), event_time=20000)
        assert not any(api.is_manual_group(f) for f in state.live_context.feature_list)
        choose()
        placed_at = click_target(Vec2(200, 140), event_time=20050)
        candidates = [
            f for f in state.live_context.feature_list if api.is_manual_group(f)
        ]
        assert len(candidates) == 1, state.manual_mark_status.cget("text")
        clone = candidates[0]
        clone_id = api.group_parameters(clone)["group_id"]
        assert clone_id != old_id
        assert api.group_parameters(clone)["members"] == api.group_parameters(group)["members"]
        assert (clone.offset.x, clone.offset.y) == pytest.approx(
            (placed_at.x, placed_at.y),
        )
        assert clone.offset != group.offset
        for member_id, point in api.group_member_world_points(clone):
            old = dict(api.group_member_world_points(group))[member_id]
            assert (point.x-old.x, point.y-old.y) == pytest.approx(
                (placed_at.x-group.offset.x, placed_at.y-group.offset.y),
            )

        state.undo_btn.invoke()
        root.update()
        assert not any(api.is_manual_group(f)
                       for f in state.live_context.feature_list)
        choose()
        placed_at = click_target(Vec2(210, 140))
        assert len([f for f in state.live_context.feature_list
                    if api.is_manual_group(f)]) == 1
        # The source and target files are checked again at final Confirm,
        # not merely when the source dialog was first closed.
        errors = []
        monkeypatch.setattr(messagebox, "showerror", lambda title, message, **kw: errors.append((title, message)))
        destination.write_bytes(target_before + b"\n")
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists(), errors
        assert errors == [("跨板打標無法確認", "目標專案儲存後已變更。請重開目標專案。")], errors
        assert "MANUAL_COPY_TARGET_SAVED_SOURCE_CHANGED" in caplog.text
        assert "TARGET_SAVED_SOURCE_CHANGED" not in str(errors)
        assert designer.designer_workspace.features_for("base_plate") == [existing_hole]
        destination.write_bytes(target_before)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists(), errors
        assert origin.read_bytes() == source_before
        assert destination.read_bytes() == target_before
        from tests.test_issue3415_primary_marking_menu_roundtrip import _workspace_confirmed_marks, _bound_marking_export
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        assert designer.designer_workspace.features_for("base_plate") == [existing_hole]
        live = _workspace_confirmed_marks(current_workspace_marking_source(designer))
        final_mark = next(f for f in live if api.is_manual_group(f))
        assert api.group_parameters(final_mark)["group_id"] != old_id

        monkeypatch.setattr(
            filedialog, "asksaveasfilename", lambda **kwargs: str(final_target),
        )
        project_menu = designer.project_file_menu
        assert "另存" in project_menu.entrycget(2, "label")
        project_menu.invoke(2)
        root.update()
        assert final_target.is_file()
        saved = read_project(final_target)["snapshot"]
        stored = _workspace_confirmed_marks(saved)
        assert len([f for f in stored if api.is_manual_group(f)]) == 1
        assert tuple(saved["part_features"]["base_plate"]) == (existing_hole,)
        stored_group = next(f for f in stored if api.is_manual_group(f))
        assert api.group_parameters(stored_group)["group_id"] == api.group_parameters(final_mark)["group_id"]
        assert (stored_group.offset.x, stored_group.offset.y) == pytest.approx(
            (placed_at.x, placed_at.y),
        )

        monkeypatch.setattr(
            filedialog, "askopenfilename", lambda **kwargs: str(final_target),
        )
        project_menu.invoke(0)
        root.update()
        assert host.project_controller.project_path == str(final_target)
        assert host.fold_designer_app is designer
        spec, ctx = _real_part(host)
        reopened = _workspace_confirmed_marks(current_workspace_marking_source(designer))
        assert api.group_parameters(next(f for f in reopened if api.is_manual_group(f)))["group_id"] != old_id
        baseline = _bound_marking_export(host, dxf, spec, ctx)
        assert dxf.is_file()
        data = ezdxf.readfile(dxf)
        assert data.header["$INSUNITS"] == 4
        assert {"CUTTING", "BEND", "MARKING"} <= {
            row.dxf.layer for row in data.modelspace()
        }
        render = api.with_physical_sheet_features("base_plate", baseline, reopened)
        assert api.verify_saved_part_render_data_dxf(render, dxf).ok
    finally:
        if root.winfo_exists():
            root.destroy()



def test_marking_copy_operator_error_text_keeps_technical_diagnostics_in_log(caplog):
    from gui_modules.editors.hole_editor_composition import _marking_copy_error_text

    for code, reason in (
        ("MANUAL_COPY_SAME_PHYSICAL_OWNER", "同一實體板件"),
        ("MANUAL_COPY_SOURCE_GROUP_MISSING", "沒有可複製的打標群組"),
        ("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE", "編輯狀態已變更"),
        ("MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED", "來源專案儲存後已變更"),
    ):
        result = _marking_copy_error_text(ValueError(code + ":private-id"))
        assert reason in result
        assert code not in result and "private-id" not in result
        assert code + ":private-id" in caplog.text
    known = "手動打標完整筆畫碰觸孔位（含虛線留白）"
    assert _marking_copy_error_text(ValueError(known), retryable=True) == known
    for raw in ("來源錯誤 MANUAL_COPY_UNKNOWN", "混合诊断 UNKNOWN_ID", "unrecognized failure"):
        for retryable in (False, True):
            result = _marking_copy_error_text(ValueError(raw), retryable=retryable)
            assert raw not in result and "UNKNOWN" not in result
            assert "打標" in result
            assert raw in caplog.text


@pytest.mark.requires_tk_display
def test_primary_scoped_receiving_box_piece_external_copy(tmp_path, monkeypatch):
    from tests.test_issue3414_scoped_marking_proto import test_external_box_piece_source_picker_scoped_receiving_save_reopen
    test_external_box_piece_source_picker_scoped_receiving_save_reopen(tmp_path, monkeypatch)


@pytest.mark.requires_tk_display
@pytest.mark.parametrize("source_piece", ("box_body:back", "box_body:right_side"))
def test_primary_scoped_receiving_other_box_piece_external_copy(tmp_path, monkeypatch, source_piece):
    from tests.test_issue3414_scoped_marking_proto import test_external_box_piece_source_picker_scoped_receiving_save_reopen
    test_external_box_piece_source_picker_scoped_receiving_save_reopen(tmp_path, monkeypatch, source_piece)

@pytest.mark.requires_tk_display
def test_primary_scoped_receiving_ordinary_vault_external_copy(tmp_path, monkeypatch):
    from tests.test_issue3414_scoped_marking_proto import test_external_box_piece_source_picker_scoped_receiving_save_reopen
    test_external_box_piece_source_picker_scoped_receiving_save_reopen(tmp_path, monkeypatch, "head")


@pytest.mark.requires_tk_display
def test_primary_saved_vault_head_copy_to_unowned_split_body_piece(tmp_path, monkeypatch):
    _native_copy_to_unowned_split_body_piece(tmp_path,monkeypatch,same_project=False)


@pytest.mark.requires_tk_display
def test_primary_same_project_left_copy_to_right_split_body_piece(tmp_path, monkeypatch):
    _native_copy_to_unowned_split_body_piece(tmp_path,monkeypatch,same_project=True)


@pytest.mark.requires_tk_display
def test_primary_scoped_receiving_donor_copy_to_unowned_split_body_piece(tmp_path,monkeypatch):
    _native_copy_to_unowned_split_body_piece(tmp_path,monkeypatch,same_project=False,donor_kind="scoped-base")


@pytest.mark.requires_tk_display
def test_primary_scoped_body_donor_copy_to_unowned_ordinary_split_body_piece(tmp_path,monkeypatch):
    _native_copy_to_unowned_split_body_piece(tmp_path,monkeypatch,same_project=False,donor_kind="scoped-body")


@pytest.mark.requires_tk_display
def test_primary_same_project_scoped_base_mark_to_split_body_with_original_ear_export(tmp_path,monkeypatch):
    _native_copy_to_unowned_split_body_piece(tmp_path,monkeypatch,same_project=True,donor_kind="scoped-base")


@pytest.mark.requires_tk_display
@pytest.mark.parametrize("donor_kind",("custom","top"))
def test_primary_saved_receipted_donor_copy_to_unowned_split_body_piece(tmp_path,monkeypatch,donor_kind):
    _native_copy_to_unowned_split_body_piece(tmp_path,monkeypatch,same_project=False,donor_kind=donor_kind)


def _native_copy_to_unowned_split_body_piece(tmp_path, monkeypatch, *, same_project, donor_kind=None):
    import fold_designer_bridge as bridge
    from tkinter import simpledialog
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from tests.test_issue3414_door_to_custom_target import make_saved_vault_endcap_donor
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    target=tmp_path/"body.p6fold"
    scoped_same=bool(same_project and donor_kind=="scoped-base")
    if scoped_same:
        from tests.test_issue3414_ordinary_endcap_copy_candidate import make_same_project_scoped_split_donor
        make_same_project_scoped_split_donor(target)
    else:
        target.write_bytes((Path(__file__).parent/"fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold").read_bytes())
    if same_project:
        source=target
    elif donor_kind=="scoped-base":
        from tests.test_issue3414_scoped_marking_proto import _marked_external_scoped_donor
        source=Path(_marked_external_scoped_donor(tmp_path,"line"))
    elif donor_kind=="scoped-body":
        from tests.test_issue3414_ordinary_endcap_copy_candidate import _saved_scoped_body_donor_fixture
        source,_,_,_=_saved_scoped_body_donor_fixture(tmp_path,"line","box_body:left_side")
        source=Path(source)
    elif donor_kind is not None:
        from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor
        donor,mark=make_saved_receipted_copy_donor(tmp_path,donor_kind)
        source=Path(donor["source_project_path"])
    else:
        donor, mark=make_saved_vault_endcap_donor(tmp_path,"head")
        source=Path(donor["source_project_path"])
    original=source.read_bytes()
    key="box_body:right_side"
    errors=[]
    monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
    root=tk.Tk();root.geometry("1400x900+0+0")
    try:
        host=Phase6PrimaryApplication(root); app=host.fold_designer_app
        def load(path):
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
            app.project_file_menu.invoke(0);root.update()
            assert str(host.project_controller.project_path)==str(path) and not errors,errors
        def current():
            return current_workspace_marking_source(app),app._phase6_resolve_manufacturing_geometry()
        def export(folder):
            snapshot,g=current()
            return api.save_selected_resolved_manufacturing_dxf(snapshot,g,{"box_body":True},
                     tmp_path/folder,read_current_owner_source=current)
        load(target)
        before=export("before")
        before_fingerprints={k:(Path(f).read_bytes(),Path(f).stat().st_mtime_ns) for k,f in before.items()}
        bridge._phase6_show_corner_data(app);bridge._phase6_select_corner_data_part(app,key);root.update()
        canvas=app.corner_data_canvas
        for tick in (1000,1050):
            canvas.event_generate("<ButtonPress-1>",x=80,y=100,time=tick)
            canvas.event_generate("<ButtonRelease-1>",x=80,y=100,time=tick)
        root.update()
        modal=host.last_unified_hole_editor
        callback=modal._manual_marking_place
        state=dict(zip(callback.__code__.co_freevars,(c.cell_contents for c in callback.__closure__)))["s"]
        assert state.manual_marking_draft.part_key==key and state.manual_marking_draft.owner_id is None
        assert state.manual_mark_copy_button.winfo_ismapped()
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(source))
        def choose_label(title,prompt,**kw):
            if donor_kind in ("scoped-base","scoped-body"):
                raise AssertionError("scoped receiving donor must use the explicit owner chooser")
            if donor_kind=="top":
                assert "上層內門上框" in prompt
                return "上層內門上框"
            return "封頭"
        monkeypatch.setattr(simpledialog,"askstring",choose_label)
        def pick_integer(title,prompt,**kw):
            if "選擇來源板件" in title:
                if donor_kind=="scoped-base":
                    rows=[line for line in prompt.splitlines() if "受電箱第1套／第1連底板" in line]
                    assert len(rows)==1
                    return int(rows[0].split(".")[0].strip())
                if donor_kind=="scoped-body":
                    rows=[line for line in prompt.splitlines() if "受電箱第1套／第1連箱身左側片" in line]
                    assert len(rows)==1 and "受電箱第1套／第2連箱身左側片" not in prompt
                    return int(rows[0].split(".")[0].strip())
                if donor_kind=="custom":
                    rows=[line for line in prompt.splitlines() if "自訂板件：加強板" in line]
                    assert len(rows)==1
                    return int(rows[0].split(".")[0].strip())
                rows=[line for line in prompt.splitlines() if "箱身左側片" in line]
                assert same_project and len(rows)==1 and "箱身右側片" not in prompt
                return int(rows[0].split(".")[0].strip())
            return 1
        monkeypatch.setattr(simpledialog,"askinteger",pick_integer)
        state.manual_mark_copy_button.invoke();root.update()
        assert not errors and "點選目標" in state.manual_mark_status.cget("text"),errors
        centre=state.manual_marking_draft.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(centre.x,centre.y+30))
        host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y));root.update()
        clone,=tuple(row for row in state.live_context.feature_list if api.is_manual_mark(row))
        source.write_bytes(original+b"\n")
        _actual_editor_confirm(modal);root.update()
        assert modal.winfo_exists() and errors
        source.write_bytes(original);errors.clear()
        _actual_editor_confirm(modal);root.update()
        assert not modal.winfo_exists() and not errors,errors
        dest=tmp_path/"reopened.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(dest))
        app.project_file_menu.invoke(2);root.update();load(dest)
        draft,_=api.open_box_body_piece_marking_modal_source(*current(),key)
        assert draft.saved_marks==(clone,) and draft.owner_id
        after=export("after")
        assert len(before)==len(after)==(6 if scoped_same else 3)
        if scoped_same:
            from collections import Counter
            from ezdxf.lldxf.tagwriter import TagCollector
            from ae_engine import manufacturing_export
            def tags(doc, *, marking):
                return Counter(tuple((tag.code,tag.value) for tag in TagCollector.dxftags(entity)
                                     if tag.code not in (5,330))
                               for entity in doc.modelspace() if (entity.dxf.layer=="MARKING")==marking)
            assert set(before)==set(after)
            for part in before:
                p,q=(ezdxf.readfile(f) for f in (before[part],after[part]))
                assert p.units==q.units==4 and not p.audit().errors and not q.audit().errors
                assert tags(p,marking=False)==tags(q,marking=False)
                orig,new=tags(p,marking=True),tags(q,marking=True)
                assert not (orig-new)
                assert sum((new-orig).values())==(part==draft.physical_key)
            old_saved=read_project(source)["snapshot"]
            new_saved=read_project(dest)["snapshot"]
            assert old_saved[api.SCOPED_BASE_PLATE_MARKS]==new_saved[api.SCOPED_BASE_PLATE_MARKS]
            assert set(new_saved[api.ROOT_MARKING_STORE_KEY]["records"]) - set(old_saved.get(api.ROOT_MARKING_STORE_KEY,{}).get("records",{})) == {draft.owner_id}
            # User-facing selected export must also use this existing witness
            # through Main's outer stage/publish transaction, not only the API.
            from gui_modules.project.export_actions import export_selected_dxf
            assert getattr(host,"receiving_dxf_group_mode_var",None) is None
            main_out=tmp_path/"main-output";main_out.mkdir()
            for attr in ("z","head","tail","door","base_plate","ib","ib_door"):
                getattr(host,f"export_{attr}_var").set(attr=="z")
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(main_out))
            monkeypatch.setattr(messagebox,"showwarning",lambda *a,**kw:errors.append(a))
            monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
            export_selected_dxf(host)
            assert not errors,errors
            main_files={p.name:p for p in main_out.glob("*.dxf")}
            assert set(main_files)=={Path(p).name for p in after.values()}
            for path in after.values():
                x,y=ezdxf.readfile(path),ezdxf.readfile(main_files[Path(path).name])
                assert y.units==4 and not y.audit().errors
                assert tags(x,marking=True)==tags(y,marking=True)
                assert tags(x,marking=False)==tags(y,marking=False)
            snap,geometry=current()
            with pytest.raises(ValueError,match="ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED"):
                api.save_selected_resolved_manufacturing_dxf(snap,geometry,{"box_body":True,"head":True},
                    tmp_path/"before",read_current_owner_source=current)
            # Real publish starts then current source drifts; the existing atomic
            # backup transaction must restore all six prior DXFs.
            from copy import deepcopy
            drift=[False]
            replace_actual=manufacturing_export.os.replace
            target_dir=tmp_path/"before"
            def replace_with_drift(src,dst):
                result=replace_actual(src,dst)
                if Path(dst).parent==target_dir and Path(dst).suffix==".dxf":
                    drift[0]=True
                return result
            def read_drifting():
                state,geom=current()
                if drift[0]:
                    state=deepcopy(state)
                    state[api.SCOPED_BASE_PLATE_MARKS]={}
                return state,geom
            with monkeypatch.context() as patch:
                patch.setattr(manufacturing_export.os,"replace",replace_with_drift)
                with pytest.raises(ValueError):
                    api.save_selected_resolved_manufacturing_dxf(snap,geometry,{"box_body":True},
                        target_dir,read_current_owner_source=read_drifting)
            assert drift[0]
            for part,f in before.items():
                assert before_fingerprints[part]==(Path(f).read_bytes(),Path(f).stat().st_mtime_ns)
        for part in before:
            p,q=before[part],after[part]
            for f in p,q:
                doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
            assert _raw(p,{"CUTTING","BEND","BLIND_HOLE"})==_raw(q,{"CUTTING","BEND","BLIND_HOLE"})
            assert len(_raw(q,{"MARKING"}))==len(_raw(p,{"MARKING"}))+(part==draft.physical_key)
        assert source.read_bytes()==original
    finally:
        root.destroy()

@pytest.mark.requires_tk_display
def test_primary_scoped_receiving_external_scoped_base_plate_copy(tmp_path, monkeypatch):
    from tests.test_issue3414_scoped_marking_proto import test_external_box_piece_source_picker_scoped_receiving_save_reopen
    test_external_box_piece_source_picker_scoped_receiving_save_reopen(tmp_path, monkeypatch, "scoped-base-plate")

@pytest.mark.requires_tk_display
def test_primary_scoped_body_piece_donor_to_selected_receiving_base_plate(tmp_path, monkeypatch):
    from tests.test_issue3414_scoped_marking_proto import test_external_box_piece_source_picker_scoped_receiving_save_reopen
    test_external_box_piece_source_picker_scoped_receiving_save_reopen(tmp_path, monkeypatch, "scoped-body-piece")


@pytest.mark.requires_tk_display
def test_primary_scoped_receiving_donor_to_vault_head(tmp_path,monkeypatch):
    from tests.test_issue3414_scoped_marking_proto import test_true_main_scoped_donor_to_vault_head
    test_true_main_scoped_donor_to_vault_head(tmp_path,monkeypatch)


@pytest.mark.requires_tk_display
def test_primary_scoped_body_donor_to_vault_head(tmp_path, monkeypatch):
    from tests.test_issue3414_scoped_marking_proto import test_true_main_scoped_donor_to_vault_head
    test_true_main_scoped_donor_to_vault_head(tmp_path,monkeypatch,body_piece=True)


@pytest.mark.requires_tk_display
def test_primary_two_bay_body_piece_marking_save_reopen_original_dxf(tmp_path, monkeypatch):
    """Native user-facing path for the independently owned two-Bay sheets."""
    from copy import deepcopy
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    import fold_designer_bridge as bridge
    from gui import Phase6PrimaryApplication
    from gui_modules.project.export_actions import export_selected_dxf
    from tests.test_issue3414_ordinary_endcap_copy_candidate import make_same_project_scoped_split_donor
    from tests.test_issue3414_scoped_marking_proto import _real_source, _resize, _state
    from phase6_project_file import write_project, PROJECT_SCHEMA
    start=read_project(make_same_project_scoped_split_donor(tmp_path/"one.p6fold"))["snapshot"]
    start=_resize(start,2)
    original=_real_source()
    for i in range(2):
        cfg=original["receiving_layout"]["sets"][0]["bays"][i]["nfb_config"]
        start["receiving_layout"]=api.update_receiving_bay(start["receiving_layout"],set_index=0,bay_index=i,
            nfb_config_submitted=True,nfb_config=deepcopy(cfg))
    target=write_project(tmp_path/"two.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":start})
    key="box_body:right_side"
    # A separately saved, explicitly authored physical donor (not a cached
    # drawing or label). The target is the other Bay and remains unmodified.
    donor_source=deepcopy(start)
    donor=api.open_receiving_body_piece_marking_draft(donor_source,key,set_index=0,bay_index=0)
    point=donor.receipt.context.render_data.material.representative_point()
    original_group=api.create_physical_sheet_mark(donor.receipt,(),tool="l",
        center=Vec2(point.x,point.y),arm_x=4,arm_y=6)
    donor_source=api.prepare_receiving_body_piece_marking_commit(donor_source,donor,(original_group,),
        set_index=0,bay_index=0)
    donor_path=write_project(tmp_path/"external.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":donor_source})
    donor_bytes=donor_path.read_bytes()
    errors=[]
    monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,"showwarning",lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
    root=tk.Tk();root.geometry("1400x900+0+0")
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app
        def load(path):
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
            app.project_file_menu.invoke(0);root.update()
            assert str(host.project_controller.project_path)==str(path) and not errors,errors
        def export(path,*,scoped=False):
            path.mkdir()
            for attr in ("z","head","tail","door","base_plate","ib","ib_door"):
                getattr(host,f"export_{attr}_var").set(attr=="z")
            mode=getattr(host,"receiving_dxf_group_mode_var",None)
            if mode is not None:
                assert scoped, "Primary native path must use original ungrouped output before authoring"
                mode.set(api.SCOPED_BODY_PIECE_PHYSICAL_EXPORT_MODE)
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(path))
            export_selected_dxf(host);root.update()
            assert not errors,errors
            files={f.name:f for f in path.glob("*.dxf")}
            assert len(files)==12
            return files
        def select_bay(index):
            win=bridge._phase6_open_receiving_multi_settings(app);root.update()
            def find_button(parent):
                for child in parent.winfo_children():
                    if child.winfo_class() in ("TButton","Button") and child.cget("text")=="套用":
                        return child
                    result=find_button(child)
                    if result is not None:
                        return result
            find_button(win._receiving_multi_rows_host).invoke();root.update()
            canvas=win._receiving_multi_canvas
            def click(i):
                x0,y0,x1,y1=canvas._receiving_bay_hitboxes[i]
                canvas.event_generate("<ButtonPress-1>",x=round((x0+x1)/2),y=round((y0+y1)/2))
                canvas.event_generate("<ButtonRelease-1>",x=round((x0+x1)/2),y=round((y0+y1)/2))
                root.update()
            for i in tuple(win._receiving_multi_applied["selected_bays"]):
                if i!=index:
                    click(i)
            if index not in win._receiving_multi_applied["selected_bays"]:
                click(index)
            assert win._receiving_multi_applied["selected_bays"]==(index,)
            win._receiving_multi_close();root.update()
            assert app._phase6_input_snapshot["_receiving_runtime_selection"]["bay_index"]==index
        load(target)
        prior=export(tmp_path/"before")
        for index,length in enumerate((5,7)):
            select_bay(index)
            bridge._phase6_show_corner_data(app)
            assert bridge._phase6_select_corner_data_part(app,key)==key, app.designer_workspace.available_parts
            root.update()
            canvas=app.corner_data_canvas
            assert canvas.winfo_ismapped() and canvas.bind("<Double-Button-1>"), app.corner_data_info_text
            for tick in (1000+index*500,1050+index*500):
                canvas.event_generate("<ButtonPress-1>",x=80,y=100,time=tick)
                canvas.event_generate("<ButtonRelease-1>",x=80,y=100,time=tick)
            root.update()
            assert not errors,errors
            editor=getattr(host,"last_unified_hole_editor",None)
            assert editor is not None and editor.winfo_exists(), "Selected Bay did not open its physical editor"
            state=_state(editor)
            assert state.manual_marking_draft.part_key==key and not state.live_context.feature_list
            pt=state.manual_marking_draft.context.render_data.material.representative_point()
            x,y=state.canvas_view.transform.world_to_canvas(Vec2(pt.x,pt.y))
            state.manual_mark_length.set(str(length));state.manual_mark_angle.set("0")
            state.manual_mark_draw_button.invoke()
            state.canvas.event_generate("<ButtonPress-1>",x=round(x),y=round(y))
            state.canvas.event_generate("<ButtonRelease-1>",x=round(x),y=round(y));root.update()
            assert len(state.live_context.feature_list)==1
            _actual_editor_confirm(editor);root.update()
            assert not editor.winfo_exists() and not errors,errors
        saved=tmp_path/"reopened.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(saved))
        app.project_file_menu.invoke(2);root.update();load(saved)
        snap=read_project(saved)["snapshot"]
        drafts=[api.open_receiving_body_piece_marking_draft(snap,key,set_index=0,bay_index=i) for i in range(2)]
        assert drafts[0].owner_id!=drafts[1].owner_id and all(len(d.saved_marks)==1 for d in drafts)
        # Same-project picker must present the saved different physical Bay,
        # and must keep the other-Bay source untouched after Confirm.
        from tkinter import simpledialog
        select_bay(1)
        bridge._phase6_show_corner_data(app)
        assert bridge._phase6_select_corner_data_part(app,key)==key, app.designer_workspace.available_parts
        root.update()
        canvas=app.corner_data_canvas
        assert canvas.winfo_ismapped() and canvas.bind("<Double-Button-1>"), app.corner_data_info_text
        for tick in (3000,3050):
            canvas.event_generate("<ButtonPress-1>",x=80,y=100,time=tick)
            canvas.event_generate("<ButtonRelease-1>",x=80,y=100,time=tick)
        root.update()
        assert not errors,errors
        editor=host.last_unified_hole_editor;state=_state(editor)
        assert state.manual_mark_copy_button.winfo_ismapped()
        def choose_literal(title,prompt,**kw):
            rows=[line for line in prompt.splitlines() if "第1套／第1連箱身右側片" in line]
            assert len(rows)==1 and "第1套／第2連箱身右側片" not in prompt
            return int(rows[0].split(".")[0].strip())
        monkeypatch.setattr(simpledialog,"askinteger",choose_literal)
        state.manual_mark_copy_button.invoke();root.update()
        assert not errors and "點選目標" in state.manual_mark_status.cget("text"),errors
        centre=state.manual_marking_draft.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(centre.x,centre.y+30))
        host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y));root.update()
        assert len(state.live_context.feature_list)==2
        # The real dialog must also permit a different saved project. Select
        # its verified compound group through the same copy/position workflow.
        def choose_external(title,prompt,**kw):
            if title=="選擇來源板件":
                assert "選擇其他已儲存受電箱專案" in prompt
                return kw["maxvalue"]
            assert title=="選擇其他專案來源板件"
            rows=[line for line in prompt.splitlines() if "第1套／第1連箱身右側片：L" in line]
            assert len(rows)==1
            return int(rows[0].split(".")[0].strip())
        monkeypatch.setattr(simpledialog,"askinteger",choose_external)
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(donor_path))
        state.manual_mark_copy_button.invoke();root.update()
        assert not errors and "點選目標" in state.manual_mark_status.cget("text"),errors
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(centre.x,centre.y+60))
        host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y));root.update()
        assert len(state.live_context.feature_list)==3
        copied_group=state.live_context.feature_list[-1]
        assert api.group_parameters(copied_group)["group_id"]!=api.group_parameters(original_group)["group_id"]
        assert api.group_parameters(copied_group)["members"]==api.group_parameters(original_group)["members"]
        _actual_editor_confirm(editor);root.update();assert not errors and not editor.winfo_exists(),errors
        assert donor_path.read_bytes()==donor_bytes
        copied=tmp_path/"copied.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(copied))
        app.project_file_menu.invoke(2);root.update();load(copied)
        snap=read_project(copied)["snapshot"]
        a,b=(api.open_receiving_body_piece_marking_draft(snap,key,set_index=0,bay_index=i) for i in range(2))
        assert a.saved_marks==drafts[0].saved_marks and len(b.saved_marks)==3
        after=export(tmp_path/"after",scoped=True)
        def tags(doc,marking):
            return Counter(tuple((t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330))
                           for e in doc.modelspace() if (e.dxf.layer=="MARKING")==marking)
        assert set(prior)==set(after)
        changed=0
        for name in prior:
            a,b=(ezdxf.readfile(x) for x in (prior[name],after[name]))
            assert a.units==b.units==4 and not a.audit().errors and not b.audit().errors
            assert tags(a,False)==tags(b,False)
            old,new=tags(a,True),tags(b,True)
            assert not (old-new)
            count=sum((new-old).values())
            if "right_side" in name:
                assert count in (1,4)
            else:
                assert not count
            changed+=count
        assert changed==5
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_vault_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch):
    _run_primary_vault_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch, "line")


@pytest.mark.requires_tk_display
def test_primary_vault_group_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch):
    _run_primary_vault_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch, "quad_l")


@pytest.mark.requires_tk_display
def test_primary_ordinary_receiving_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch):
    _run_primary_vault_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch, "ordinary_receiving")


@pytest.mark.requires_tk_display
def test_primary_receiving_top_frame_donor_to_explicit_body_piece(tmp_path, monkeypatch):
    _run_primary_vault_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch, "derived_top")


@pytest.mark.requires_tk_display
def test_primary_custom_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch):
    _run_primary_vault_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch, "custom")


@pytest.mark.requires_tk_display
def test_primary_vault_quantity_version_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch):
    _run_primary_vault_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch, "quantity_head")


def _run_primary_vault_donor_to_explicit_receiving_body_piece(tmp_path, monkeypatch, tool):
    """Actual Main selected Bay, ordinary donor chooser, stale/Cancel, original writer."""
    from tkinter import simpledialog
    from gui import Phase6PrimaryApplication
    from tests.test_issue3414_ordinary_endcap_copy_candidate import (
        _saved_two_bay_scoped_body_copy_target, _make_saved_vault_scoped_body_copy_donor,
    )
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from tests.test_issue3414_selected_side_frame_marking import _select_main_bay
    from tests.test_issue3414_box_body_piece_marking_export import _raw
    import fold_designer_bridge as bridge

    if tool == "quantity_head":
        from tests.test_issue3414_ordinary_endcap_copy_candidate import _saved_vault_two_version_copy_target
        donor_path, source, first, second, mark = _saved_vault_two_version_copy_target(tmp_path, "head")
        assert api.read_quantity_physical_marking(source, "head", version_id=second) is None
    elif tool == "ordinary_receiving":
        donor_path = tmp_path / "ordinary-receiving-source.p6fold"
        donor_path.write_bytes((Path(__file__).parent / "fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold").read_bytes())
        source = read_project(donor_path)["snapshot"]
        stock = {**source, "box_body_structure": source["workspace"]["box_body_structure"]}
        geometry = api.resolve_saved_ordinary_copy_geometry(stock, "box_body:left_side")
        donor, receipt = api.open_box_body_piece_marking_modal_source(stock, geometry, "box_body:left_side")
        assert receipt.output_capability == "verified_normal"
        mark, = donor.saved_marks
    elif tool == "custom":
        from tests.test_issue3414_ordinary_endcap_copy_candidate import _make_saved_two_named_custom_copy_donor
        donor, mark, second_custom, other_custom = _make_saved_two_named_custom_copy_donor(tmp_path)
        donor_path = Path(donor["source_project_path"])
    elif tool == "derived_top":
        from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor
        donor, mark = make_saved_receipted_copy_donor(tmp_path, "top")
        from phase6_project_file import PROJECT_SCHEMA, write_project
        from tests.test_issue3414_scoped_marking_proto import _resize
        donor_path = write_project(tmp_path/"two-bay-top-source.p6fold", {
            "schema":PROJECT_SCHEMA,"snapshot":_resize(donor["source_snapshot"],2)})
        expanded = read_project(donor_path)["snapshot"]
        owner, = api.list_saved_upper_top_frame_marking_copy_owners(
            source_snapshot=expanded, source_project_path=donor_path,
            source_project_sha256=sha256(donor_path.read_bytes()).hexdigest())
        sibling = api.open_receiving_upper_top_frame_owner_receipt(
            expanded, owner.part_key, set_index=0, bay_index=1)
        assert owner.owner_id != sibling.owner_id
    else:
        donor, mark=_make_saved_vault_scoped_body_copy_donor(tmp_path,"head",tool)
        donor_path=Path(donor["source_project_path"])
    original=donor_path.read_bytes()
    target,saved=_saved_two_bay_scoped_body_copy_target(tmp_path)
    target_bytes=target.read_bytes()
    key="box_body:right_side"
    def fp(p): return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
    protected={target:fp(target)}
    flags={"box_body":True}
    errors=[]; choices=[]
    monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,"showwarning",lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
    root=tk.Tk();root.geometry("1400x900+0+0")
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app
        def load(path):
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
            app.project_file_menu.invoke(0);root.update()
            assert Path(host.project_controller.project_path)==path and not errors,errors
            _select_main_bay(host,root,1)
        def export_main(folder, *, scoped=False):
            folder.mkdir()
            for part in ("z","head","tail","door","base_plate","ib","ib_door"):
                getattr(host,f"export_{part}_var").set(part=="z")
            mode=getattr(host,"receiving_dxf_group_mode_var",None)
            if scoped and mode is not None:
                mode.set(api.SCOPED_BODY_PIECE_PHYSICAL_EXPORT_MODE)
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(folder))
            bridge._phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d();root.update()
            assert not errors,errors
            result={p.name:p for p in folder.glob("*.dxf")}
            assert len(result)==12
            return result
        load(target)
        # Baseline includes Main's original actual auto-joint/paired ink and
        # original saved preview-layout source, not a different factory test DTO.
        prior=export_main(tmp_path/"before-main")
        protected.update({p:fp(p) for p in prior.values()})
        def pick(title,prompt,**kw):
            choices.append(prompt)
            if title=="選擇來源板件":
                assert "選擇其他已儲存" in prompt
                return kw["maxvalue"]
            if title=="選擇來源孔型版本":
                assert tool=="quantity_head" and f"{first}（2 件）" in prompt and f"{second}（3 件）" in prompt
                row, = [line for line in prompt.splitlines() if f"{first}（2 件）" in line]
                return int(row.split(".",1)[0])
            assert title=="選擇其他專案來源板件"
            if tool=="quantity_head":
                assert f"來源版本：{first}（2 件）" in prompt and second not in prompt
            if tool == "ordinary_receiving":
                rows=[line for line in prompt.splitlines() if "第1套／第1連箱身左側片" in line]
                assert len(rows)==1 and "金庫型" not in rows[0]
            elif tool == "custom":
                rows=[line for line in prompt.splitlines() if f"自訂板件：加強板（{donor['source_part_key']}）" in line]
                assert len(rows)==1 and f"自訂板件：加強板（{second_custom}）" in prompt
            elif tool == "derived_top":
                rows=[line for line in prompt.splitlines() if "第1套／第1連上層內門上框" in line]
                assert len(rows)==1 and "inner_door:" not in rows[0]
                assert "第1套／第2連上層內門上框" not in prompt
            else:
                rows=[line for line in prompt.splitlines() if "金庫型封頭" in line]
                assert len(rows)==1 and "套／第" not in rows[0]
            if tool=="quad_l":
                assert "四角 L 形" in rows[0] and "quad_l" not in rows[0]
            return int(rows[0].split(".",1)[0])
        monkeypatch.setattr(simpledialog,"askinteger",pick)
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(donor_path))
        def place():
            host.open_part_hole_editor(key);root.update()
            modal=host.last_unified_hole_editor
            callback=modal._manual_marking_place
            state=dict(zip(callback.__code__.co_freevars,(c.cell_contents for c in callback.__closure__)))["s"]
            receipt=state.manual_marking_draft
            assert receipt.part_key==key and receipt.receiving_body_piece_scope[:2]==(0,1)
            assert state.manual_mark_copy_button.winfo_ismapped()
            state.manual_mark_copy_button.invoke();root.update()
            pt=receipt.context.render_data.material.representative_point()
            x,y=state.canvas_view.transform.world_to_canvas(Vec2(pt.x,pt.y))
            state.canvas.event_generate("<ButtonPress-1>",x=round(x),y=round(y))
            state.canvas.event_generate("<ButtonRelease-1>",x=round(x),y=round(y));root.update()
            assert not errors,errors
            clone,=state.live_context.feature_list
            return modal,state,clone
        modal,state,_=place();state.cancel_all_btn.invoke();root.update()
        assert not modal.winfo_exists() and not errors and target.read_bytes()==target_bytes
        modal,state,clone=place()
        if tool == "custom":
            from math import hypot
            def length(stroke):
                a,b=stroke.points
                return hypot(b.x-a.x,b.y-a.y)
            assert length(clone) == pytest.approx(length(mark))
            assert length(clone) != pytest.approx(length(other_custom))
        if tool=="quad_l":
            a=api.group_parameters(mark); b=api.group_parameters(clone)
            assert a["group_id"]!=b["group_id"]
            assert {k:v for k,v in a.items() if k!="group_id"}=={k:v for k,v in b.items() if k!="group_id"}
        donor_path.write_bytes(original+b"\n")
        _actual_editor_confirm(modal);root.update()
        assert modal.winfo_exists() and errors
        assert target.read_bytes()==target_bytes and all(fp(Path(p))==v for p,v in protected.items())
        donor_path.write_bytes(original);errors.clear()
        _actual_editor_confirm(modal);root.update()
        assert not modal.winfo_exists() and not errors,errors
        final=tmp_path/"confirmed.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(final))
        app.project_file_menu.invoke(2);root.update()
        assert final.is_file() and not errors
        final_saved=read_project(final)["snapshot"]
        marked=api.open_receiving_body_piece_marking_draft(final_saved,key,set_index=0,bay_index=1)
        assert marked.saved_marks==(clone,) and not api.open_receiving_body_piece_marking_draft(final_saved,key,set_index=0,bay_index=0).saved_marks
        load(final)
        actual=export_main(tmp_path/"main",scoped=True)
        # Direct public Engine writer over identical real bound Bay inputs.
        # The separate factory test also independently verifies stock/ink
        # invariance, but is not the same auto-marking request as this Main.
        live=current_workspace_marking_source(app,host=host,include_scoped_body=True)
        plan=api.plan_receiving_multibay_export_source(live,flags,None)
        composition=bridge._phase6_composition(app)
        def provider(si,bi):
            preview=plan.preview_layout_for_bay(si,bi)
            request=composition.receiving_bay_preview_request(vars(bridge),si,bi,
                preview_layout=preview,selected_export_flags=flags) if preview is not None else (
                composition.receiving_bay_preview_request(vars(bridge),si,bi,selected_export_flags=flags))
            return api.resolve_receiving_bound_bay_export_geometry(request,plan.layout,set_index=si,bay_index=bi)
        direct=api.export_current_receiving_multibay_dxf(live,physical_bay_geometry_provider=provider,
            require_bay_identity=True,flags=flags,output_dir=tmp_path/"after-direct",pre_commit_guard=lambda:None)
        assert len(actual)==len(direct)==len(prior)==12 and set(actual)==set(prior)=={Path(p).name for p in direct.values()}
        for part,p in direct.items():
            name=Path(p).name
            d=ezdxf.readfile(p);m=ezdxf.readfile(actual[name]);old=ezdxf.readfile(prior[name])
            assert d.units==m.units==old.units==4 and not d.audit().errors and not m.audit().errors and not old.audit().errors
            layers={e.dxf.layer for e in d.modelspace()}|{e.dxf.layer for e in old.modelspace()}|{e.dxf.layer for e in m.modelspace()}
            assert _raw(p,layers)==_raw(actual[name],layers)
            assert _raw(actual[name],layers-{"MARKING"})==_raw(prior[name],layers-{"MARKING"})
            before,after=_raw(prior[name],{"MARKING"}),_raw(actual[name],{"MARKING"})
            assert after[:len(before)]==before
            added_count=len(clone.layered_profiles) if tool=="quad_l" else 1
            assert len(after)==len(before)+(added_count if "bay_2" in part and part.endswith("box_body_right_side") else 0)
        assert donor_path.read_bytes()==original and target.read_bytes()==target_bytes
        assert all(fp(Path(p))==v for p,v in protected.items())
    finally:root.destroy()



@pytest.mark.requires_tk_display
@pytest.mark.parametrize("donor_kind", ("receipted-top", "receipted-custom"))
def test_primary_receipted_donor_to_selected_receiving_base_plate(tmp_path, monkeypatch, donor_kind):
    from tests.test_issue3414_scoped_marking_proto import test_external_box_piece_source_picker_scoped_receiving_save_reopen
    test_external_box_piece_source_picker_scoped_receiving_save_reopen(tmp_path, monkeypatch, donor_kind)


@pytest.mark.requires_tk_display
def test_primary_same_project_derived_donor_and_original_export(tmp_path, monkeypatch):
    """Mixed original Bay placements; saved donor, exact target, approved body writer."""
    from tests.test_issue3414_ordinary_endcap_copy_candidate import _same_project_derived_copy_fixture
    path, saved, owner, mark = _same_project_derived_copy_fixture(tmp_path)
    digest=sha256(path.read_bytes()).hexdigest()
    import tkinter as tk
    from tkinter import simpledialog,filedialog,messagebox
    from gui import Phase6PrimaryApplication
    import fold_designer_bridge as bridge
    import ezdxf
    from tests.test_issue3414_selected_side_frame_marking import _select_main_bay
    root=tk.Tk();root.geometry("1400x900+0+0")
    errors=[]; choices=[]
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app
        monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:errors.append(a))
        monkeypatch.setattr(messagebox,"showwarning",lambda *a,**kw:errors.append(a))
        monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
        monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
        app.project_file_menu.invoke(0);root.update()
        assert Path(host.project_controller.project_path)==path and not errors,errors
        _select_main_bay(host,root,1)
        for part in ("z","head","tail","door","base_plate","ib","ib_door"):
            getattr(host,f"export_{part}_var").set(part=="z")
        folder=tmp_path/"before-main";folder.mkdir()
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(folder))
        bridge._phase6_composition(app).export_selected_dxf_from_3d();root.update()
        paths=list(folder.glob("*.dxf")); print("FORMAL_BASELINE",len(paths),errors)
        for p in paths:
            d=ezdxf.readfile(p);assert d.units==4 and not d.audit().errors
        assert len(paths)==10 and not errors, errors
        before={p.name:p for p in paths}
        protected={p:sha256(p.read_bytes()).hexdigest() for p in paths}
        errors.clear()
        def choose(title,prompt,**kwargs):
            choices.append((title,prompt))
            rows=[line for line in prompt.splitlines() if "第1套／第1連上層內門上框" in line]
            assert len(rows)==1 and "5.00 mm" in rows[0]
            assert "第1套／第2連上層內門上框" not in prompt
            return int(rows[0].split(".",1)[0])
        monkeypatch.setattr(simpledialog,"askinteger",choose)
        def place():
            host.open_part_hole_editor("box_body:right_side");root.update()
            modal=host.last_unified_hole_editor
            callback=modal._manual_marking_place
            state=dict(zip(callback.__code__.co_freevars,(c.cell_contents for c in callback.__closure__)))["s"]
            receipt=state.manual_marking_draft
            assert receipt.receiving_body_piece_scope[:2]==(0,1) and state.manual_mark_copy_button.winfo_ismapped()
            state.manual_mark_copy_button.invoke();root.update()
            p=receipt.context.render_data.material.representative_point()
            x,y=state.canvas_view.transform.world_to_canvas(Vec2(p.x,p.y))
            state.canvas.event_generate("<ButtonPress-1>",x=round(x),y=round(y))
            state.canvas.event_generate("<ButtonRelease-1>",x=round(x),y=round(y));root.update()
            assert not errors,errors
            clone,=state.live_context.feature_list
            return modal,state,clone
        from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
        modal,state,_=place();state.cancel_all_btn.invoke();root.update()
        assert not modal.winfo_exists() and sha256(path.read_bytes()).hexdigest()==digest
        modal,state,clone=place()
        from math import hypot
        p,q=clone.points
        assert hypot(q.x-p.x,q.y-p.y)==pytest.approx(5)
        raw=path.read_bytes();path.write_bytes(raw+b"\n")
        _actual_editor_confirm(modal);root.update()
        assert modal.winfo_exists() and errors
        path.write_bytes(raw);errors.clear()
        _actual_editor_confirm(modal);root.update()
        assert not modal.winfo_exists() and not errors,errors
        final=tmp_path/"confirmed.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(final))
        app.project_file_menu.invoke(2);root.update()
        assert final.is_file() and not errors,errors
        final_saved=read_project(final)["snapshot"]
        assert api.open_receiving_body_piece_marking_draft(final_saved,"box_body:right_side",set_index=0,bay_index=1).saved_marks==(clone,)
        assert not api.open_receiving_body_piece_marking_draft(final_saved,"box_body:right_side",set_index=0,bay_index=0).saved_marks
        assert tuple(api.read_workspace_marking_owner_record(final_saved,owner.owner_id)["features"])==(mark,)
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(final))
        app.project_file_menu.invoke(0);root.update();_select_main_bay(host,root,1)
        after=tmp_path/"after-main";after.mkdir()
        for part in ("z","head","tail","door","base_plate","ib","ib_door"):
            getattr(host,f"export_{part}_var").set(part=="z")
        mode=getattr(host,"receiving_dxf_group_mode_var",None)
        if mode is not None:
            mode.set(api.SCOPED_BODY_PIECE_PHYSICAL_EXPORT_MODE)
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(after))
        bridge._phase6_composition(app).export_selected_dxf_from_3d();root.update()
        outputs={p.name:p for p in after.glob("*.dxf")}
        print("FORMAL_AFTER",len(outputs),errors)
        assert not errors and set(outputs)==set(before),errors
        from ezdxf.lldxf.tagwriter import TagCollector
        for name,p in outputs.items():
            d=ezdxf.readfile(p);old=ezdxf.readfile(before[name]);assert d.units==old.units==4 and not d.audit().errors and not old.audit().errors
            def tags(doc,marking):
                return tuple((e.dxftype(),tuple((t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330))) for e in doc.modelspace() if (e.dxf.layer=="MARKING")==marking)
            assert tags(d,False)==tags(old,False),name
            a,b=tags(old,True),tags(d,True)
            assert b[:len(a)]==a and len(b)==len(a)+("bay_2" in name and "box_body_right_side" in name),name
        assert all(sha256(p.read_bytes()).hexdigest()==v for p,v in protected.items())
        assert sha256(path.read_bytes()).hexdigest()==digest
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_same_project_receipted_donor_to_selected_base_plate(tmp_path, monkeypatch):
    _check_primary_same_project_receipted_donor_to_base_plate(tmp_path, monkeypatch, body=False)


@pytest.mark.requires_tk_display
def test_primary_same_project_scoped_body_donor_to_selected_base_plate(tmp_path, monkeypatch):
    _check_primary_same_project_receipted_donor_to_base_plate(tmp_path, monkeypatch, body=True)


def _check_primary_same_project_receipted_donor_to_base_plate(tmp_path, monkeypatch, *, body):
    import tkinter as tk
    from copy import deepcopy
    from ae_engine.manufacturing_contracts import canonical_manufacturing_json
    from tkinter import filedialog, messagebox, simpledialog
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import open_scoped_receiving_base_plate_editor
    from tests.test_issue3413_primary_group_real_tk import _actual_editor_confirm
    from tests.test_issue3414_scoped_marking_proto import _ids, _state
    from tests.test_issue3414_selected_side_frame_marking import _select_main_bay
    from tests.test_issue3414_ordinary_endcap_copy_candidate import (
        _same_project_derived_copy_fixture, _saved_scoped_body_donor_fixture,
    )
    from ae_engine.sheetmetal_drawing import LinePrimitive

    if body:
        path, saved, owner, mark = _saved_scoped_body_donor_fixture(tmp_path, "line", "box_body:left_side")
        source_label = "箱身左側片"
    else:
        path, saved, owner, mark = _same_project_derived_copy_fixture(tmp_path)
        source_label = "上層內門上框"
    initial = path.read_bytes()
    a,b = _ids(saved)
    before = saved.get(api.SCOPED_BASE_PLATE_MARKS,{})
    root=tk.Tk();root.geometry("1400x900+0+0")
    errors=[]; choices=[]
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app
        monkeypatch.setattr(messagebox,"showerror",lambda *args,**kw:errors.append(args))
        monkeypatch.setattr(messagebox,"showwarning",lambda *args,**kw:errors.append(args))
        monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
        monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
        def load(p):
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(p))
            app.project_file_menu.invoke(0);root.update()
            assert Path(host.project_controller.project_path)==p and not errors,errors
            _select_main_bay(host,root,1)
        load(path)
        before_live=deepcopy(app._phase6_input_snapshot.get(api.SCOPED_BASE_PLATE_MARKS,{}))
        assert canonical_manufacturing_json(before_live)==canonical_manufacturing_json(before)
        def choose(title,prompt,**kw):
            choices.append((title,prompt))
            assert title=="選擇來源連與打標"
            rows=[line for line in prompt.splitlines() if f"第1套／第1連{source_label}" in line]
            assert len(rows)==1 and "5.00 mm" in rows[0],prompt
            assert f"第1套／第2連{source_label}" not in prompt
            return int(rows[0].split(".",1)[0])
        monkeypatch.setattr(simpledialog,"askinteger",choose)
        def no_other_file(**kw):
            raise AssertionError("same project copy must not ask for a second file")
        monkeypatch.setattr(filedialog,"askopenfilename",no_other_file)
        def place():
            editor=open_scoped_receiving_base_plate_editor(host,0,1,expected_owner=b)
            root.update();state=_state(editor)
            assert state.manual_mark_copy_button.winfo_ismapped()
            state.manual_mark_copy_button.invoke();root.update()
            receipt=state.manual_marking_draft
            guide=next(p for p in receipt.context.render_data.scene.primitives
                       if isinstance(p,LinePrimitive) and p.layer=="BEND")
            pos=Vec2((guide.p1.x+guide.p2.x)/2+35,(guide.p1.y+guide.p2.y)/2)
            x,y=state.canvas_view.transform.world_to_canvas(pos)
            state.canvas.event_generate("<ButtonPress-1>",x=round(x),y=round(y))
            state.canvas.event_generate("<ButtonRelease-1>",x=round(x),y=round(y));root.update()
            clone,=state.live_context.feature_list
            assert app._phase6_input_snapshot.get(api.SCOPED_BASE_PLATE_MARKS,{})==before_live
            return editor,state,clone
        editor,state,_=place();state.cancel_all_btn.invoke();root.update()
        assert not editor.winfo_exists() and not errors and path.read_bytes()==initial
        editor,state,clone=place()
        path.write_bytes(initial+b"\n")
        _actual_editor_confirm(editor);root.update()
        assert editor.winfo_exists() and errors,errors
        assert app._phase6_input_snapshot.get(api.SCOPED_BASE_PLATE_MARKS,{})==before_live
        path.write_bytes(initial);errors.clear()
        _actual_editor_confirm(editor);root.update()
        assert not editor.winfo_exists() and not errors,errors
        assert len(choices)==2
        destination=tmp_path/"same-project-base-confirmed.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(destination))
        app.project_file_menu.invoke(2);root.update()
        final=read_project(destination)["snapshot"]
        store=api.SCOPED_BASE_PLATE_MARKS
        assert final[store].get(a)==before.get(a) and final[store][b]["features"] == [clone]
        if body:
            assert api.open_receiving_body_piece_marking_draft(
                final, "box_body:left_side", set_index=0, bay_index=0).saved_marks == (mark,)
            assert not api.open_receiving_body_piece_marking_draft(
                final, "box_body:left_side", set_index=0, bay_index=1).saved_marks
        else:
            assert tuple(api.read_workspace_marking_owner_record(final,owner.owner_id)["features"])==(mark,)
        load(destination)
        editor=open_scoped_receiving_base_plate_editor(host,0,1,expected_owner=b)
        root.update();state=_state(editor)
        from ae_engine.manufacturing_contracts import freeze_manufacturing_value
        assert freeze_manufacturing_value(tuple(state.live_context.feature_list))==freeze_manufacturing_value((clone,))
        state.cancel_all_btn.invoke();root.update()
        assert not errors and path.read_bytes()==initial
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_same_project_ordinary_single_bay_body_to_bottom(tmp_path, monkeypatch):
    """Real chooser, literal placement, stale file, confirm, Save/Open for root donor."""
    import tkinter as tk
    from copy import deepcopy
    from tkinter import filedialog, messagebox, simpledialog
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import open_scoped_receiving_base_plate_editor
    from tests.test_issue3414_scoped_marking_proto import _state
    from tests.test_issue3413_primary_group_real_tk import _actual_editor_confirm
    from tests.test_issue3414_ordinary_endcap_copy_candidate import make_same_project_scoped_split_donor
    from tests.test_issue3414_scoped_marking_proto import _ids
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ae_engine.manufacturing_contracts import canonical_manufacturing_json, freeze_manufacturing_value
    from ae_engine.sheetmetal_geometry import Vec2

    # Keep the original root-donor RED fixture in the Engine test. For the
    # Main writer use the existing native single-Bay/NFB source; a different
    # fixture's unrelated inverse-CROSS collision must not be waived.
    src=read_project(make_same_project_scoped_split_donor(tmp_path/"stock.p6fold"))["snapshot"]
    live={**src,"box_body_structure":src["workspace"]["box_body_structure"]}
    key="box_body:back"
    geometry=api.resolve_saved_ordinary_copy_geometry(live,key)
    draft,receipt=api.open_box_body_piece_marking_modal_source(live,geometry,key)
    point=receipt.context.render_data.material.representative_point()
    mark=receipt.create((),midpoint=Vec2(point.x,point.y),length=5,angle_deg=37)
    workspace=Phase6DesignerWorkspace.from_snapshot(src)
    assert workspace.commit_box_body_piece_marking(draft,(*draft.saved_marks,mark),
        read_current=lambda:(live,geometry))
    ws=workspace.snapshot()
    path=write_project(tmp_path/"same.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":
        {**src,"workspace":ws,api.ROOT_MARKING_STORE_KEY:ws[api.ROOT_MARKING_STORE_KEY]}})
    saved=read_project(path)["snapshot"]
    owner,=_ids(saved)
    opened=api.open_physical_sheet_marking("base_plate",snapshot=saved,selection=(0,0),expected_owner=owner)
    bottom,=opened.saved_marks
    p,q=bottom.points
    center=Vec2((p.x+q.x)/2,(p.y+q.y)/2)
    initial=path.read_bytes()
    store=api.SCOPED_BASE_PLATE_MARKS
    root=tk.Tk();root.geometry("1400x900+0+0")
    errors=[];choices=[]
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app
        monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:errors.append(a))
        monkeypatch.setattr(messagebox,"showwarning",lambda *a,**kw:errors.append(a))
        monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
        monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
        def load(p):
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(p))
            app.project_file_menu.invoke(0);root.update()
            assert Path(host.project_controller.project_path)==p and not errors,errors
        def export_bottom(folder):
            from gui_modules.project.export_actions import export_selected_dxf
            folder.mkdir()
            for part in ("z","head","tail","door","base_plate","ib","ib_door"):
                getattr(host,f"export_{part}_var").set(part=="base_plate")
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(folder))
            export_selected_dxf(host);root.update()
            assert not errors,errors
            paths=list(folder.glob("*.dxf"))
            assert len(paths)==1
            return paths[0]
        load(path)
        baseline=export_bottom(tmp_path/"baseline")
        old_bytes=baseline.read_bytes(),baseline.stat().st_mtime_ns
        before=deepcopy(app._phase6_input_snapshot.get(store,{}))
        assert canonical_manufacturing_json(before)==canonical_manufacturing_json(saved[store])
        def choose(title,prompt,**kw):
            choices.append(prompt)
            assert title=="選擇來源連與打標"
            lines=[line for line in prompt.splitlines() if "第1套／第1連箱身後片" in line]
            assert len(lines)==1,prompt
            return int(lines[0].split(".",1)[0])
        monkeypatch.setattr(simpledialog,"askinteger",choose)
        def no_other_file(**kw):
            raise AssertionError("same saved project must not request another path")
        monkeypatch.setattr(filedialog,"askopenfilename",no_other_file)
        def place():
            editor=open_scoped_receiving_base_plate_editor(host,0,0,expected_owner=owner)
            root.update();state=_state(editor)
            assert state.manual_mark_copy_button.winfo_ismapped()
            state.manual_mark_copy_button.invoke();root.update()
            pos=Vec2(center.x+20,center.y)
            x,y=state.canvas_view.transform.world_to_canvas(pos)
            state.canvas.event_generate("<ButtonPress-1>",x=round(x),y=round(y))
            state.canvas.event_generate("<ButtonRelease-1>",x=round(x),y=round(y));root.update()
            assert not errors,errors
            old,clone=state.live_context.feature_list
            assert freeze_manufacturing_value(old)==freeze_manufacturing_value(bottom)
            assert app._phase6_input_snapshot.get(store,{})==before
            return editor,state,clone
        editor,state,_=place();state.cancel_all_btn.invoke();root.update()
        assert not editor.winfo_exists() and not errors and path.read_bytes()==initial
        editor,state,clone=place()
        path.write_bytes(initial+b"\n")
        _actual_editor_confirm(editor);root.update()
        assert editor.winfo_exists() and errors
        assert app._phase6_input_snapshot.get(store,{})==before
        path.write_bytes(initial);errors.clear()
        _actual_editor_confirm(editor);root.update()
        assert not editor.winfo_exists() and not errors and len(choices)==2,errors
        destination=tmp_path/"copied.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(destination))
        app.project_file_menu.invoke(2);root.update()
        final=read_project(destination)["snapshot"]
        assert final[api.ROOT_MARKING_STORE_KEY]==saved[api.ROOT_MARKING_STORE_KEY]
        assert tuple(final[store][owner]["features"])==(bottom,clone)
        load(destination)
        editor=open_scoped_receiving_base_plate_editor(host,0,0,expected_owner=owner)
        root.update();state=_state(editor)
        assert freeze_manufacturing_value(tuple(state.live_context.feature_list))==freeze_manufacturing_value((bottom,clone))
        state.cancel_all_btn.invoke();root.update()
        output=export_bottom(tmp_path/"final")
        from tests.test_issue3414_box_body_piece_marking_export import _raw
        for p in (baseline,output):
            d=ezdxf.readfile(p);audit=d.audit()
            assert d.units==4 and not audit.errors and not audit.fixes
        assert _raw(baseline,{"CUTTING","BEND","BLIND_HOLE"})==_raw(output,{"CUTTING","BEND","BLIND_HOLE"})
        orig,updated=_raw(baseline,{"MARKING"}),_raw(output,{"MARKING"})
        assert updated[:len(orig)]==orig and len(updated)==len(orig)+1
        assert (baseline.read_bytes(),baseline.stat().st_mtime_ns)==old_bytes
        assert not errors and path.read_bytes()==initial
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_single_bay_unrelieved_geometry_export_is_chinese(tmp_path, monkeypatch, caplog):
    """Original real collision still refuses publication; raw diagnostics remain in the log."""
    import tkinter as tk
    from tkinter import filedialog, messagebox
    from gui import Phase6PrimaryApplication
    from gui_modules.project.export_actions import export_selected_dxf
    from tests.test_issue3414_ordinary_endcap_copy_candidate import (
        _same_project_ordinary_single_bay_body_fixture, make_same_project_scoped_split_donor,
    )
    from tests.test_issue1502_current_csv_multi_bay_once import _provider

    path,_,_,_,_=_same_project_ordinary_single_bay_body_fixture(tmp_path)
    original=path.read_bytes(),path.stat().st_mtime_ns
    clean=read_project(make_same_project_scoped_split_donor(tmp_path/"qualified-stock.p6fold"))["snapshot"]
    provider,_=_provider(clean)
    folder=tmp_path/"output"
    old=api.export_current_receiving_multibay_dxf(clean,flags={"base_plate":True},
        output_dir=folder,physical_bay_geometry_provider=provider,pre_commit_guard=lambda:None)
    assert len(old)==1
    def fp(p):
        p=Path(p)
        return p.read_bytes(),p.stat().st_mtime_ns
    previous={Path(p):fp(p) for p in old.values()}
    root=tk.Tk();root.geometry("1400x900+0+0");errors=[]
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app
        monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:errors.append(a))
        monkeypatch.setattr(messagebox,"showwarning",lambda *a,**kw:errors.append(a))
        monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
        monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
        app.project_file_menu.invoke(0);root.update()
        assert Path(host.project_controller.project_path)==path and not errors,errors
        for part in ("z","head","tail","door","base_plate","ib","ib_door"):
            getattr(host,f"export_{part}_var").set(part=="base_plate")
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(folder))
        caplog.clear()
        export_selected_dxf(host);root.update()
        assert errors==[("輸出失敗","受電箱板件折後仍有實體干涉，請核對該連的截角與折彎設定後再出圖；本次不覆寫既有圖檔。")]
        assert "RECEIVING_BAY_RESOLVE_SOURCE_DIAGNOSTIC" in caplog.text
        assert "inverse CROSS leaves real 3D collision unrelieved:" in caplog.text
        assert {p for p in folder.glob("*.dxf")}==set(previous)
        assert all(fp(p)==v for p,v in previous.items())
        for p in previous:
            d=ezdxf.readfile(p);audit=d.audit();assert d.units==4 and not audit.errors and not audit.fixes
        assert (path.read_bytes(),path.stat().st_mtime_ns)==original
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_external_scoped_body_copy_to_selected_vault_quantity_version(tmp_path, monkeypatch):
    """Real Main chooser, selected version, Save/Open and ordinary quantity DXF."""
    import re
    from collections import Counter
    from hashlib import sha256
    from pathlib import Path
    from tkinter import simpledialog
    from ezdxf.lldxf.tagwriter import TagCollector
    from tests.test_issue3414_ordinary_endcap_copy_candidate import (
        _saved_scoped_body_donor_fixture, _saved_vault_two_version_copy_target,
    )
    from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
    from gui import Phase6PrimaryApplication
    from gui_modules.project.export_actions import export_selected_dxf

    source, _, _, _ = _saved_scoped_body_donor_fixture(tmp_path, "line", "box_body:left_side")
    target, saved, first, second, first_mark = _saved_vault_two_version_copy_target(tmp_path)
    source, target = Path(source), Path(target)
    def fp(p):
        return sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns
    protected = {p: fp(p) for p in (source, target)}
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **kw: errors.append(args))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **kw: None)
    try:
        host = Phase6PrimaryApplication(root)
        host.load_phase6_project(target, open_designer=True)
        root.update()
        app = host.fold_designer_app
        assert app.designer_workspace.quantity_model.selected_version_id == second
        def export(folder):
            folder.mkdir()
            for key in ("z", "head", "tail", "door", "base_plate", "ib", "ib_door"):
                getattr(host, f"export_{key}_var").set(key == "door")
            monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(folder))
            export_selected_dxf(host)
            root.update()
            assert not errors, errors
            result = {}
            for path in folder.glob("*.dxf"):
                doc = ezdxf.readfile(path)
                assert doc.units == 4 and not doc.audit().errors
                qty, = (e.plain_text() for e in doc.modelspace().query('MTEXT[layer=="CHECK"]')
                        if e.plain_text().startswith("Q"))
                tags = Counter((e.dxftype(), e.dxf.layer, tuple((t.code, t.value)
                    for t in TagCollector.dxftags(e) if t.code not in (5, 330)))
                    for e in doc.modelspace())
                assert qty not in result
                result[qty] = (path, tags)
            assert set(result) == {"Q2", "Q3"}
            return result
        before = export(tmp_path / "before-version-copy")
        protected.update({p: fp(p) for p, _ in before.values()})
        app.activate_part("door")
        root.update()
        modal = host.open_part_hole_editor("door")
        root.update()
        assert modal is not None
        cb = modal._manual_marking_place
        state = dict(zip(cb.__code__.co_freevars, (cell.cell_contents for cell in cb.__closure__)))["s"]
        choices = []
        def select_donor(title, prompt, **kwargs):
            assert title == "選擇來源板件", (title, prompt)
            matches = [line for line in prompt.splitlines()
                       if "第1套／第1連箱身左側片" in line and "直線" in line]
            row, = matches
            choices.append(row)
            return int(re.match(r"(\d+)\.", row).group(1))
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(source))
        monkeypatch.setattr(simpledialog, "askinteger", select_donor)
        state.manual_mark_copy_button.invoke()
        root.update()
        assert choices and not errors, (choices, errors, state.manual_mark_status.cget("text"))
        center = state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(center.x + 25., center.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        clone, = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        _actual_editor_confirm(modal)
        root.update()
        assert not modal.winfo_exists() and not errors, errors
        copied = tmp_path / "copied-quantity.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(copied))
        assert host.save_phase6_project_as() == str(copied)
        host.load_phase6_project(copied, open_designer=True)
        root.update()
        final = read_project(copied)["snapshot"]
        assert api.read_quantity_physical_marking(final, "door", version_id=first)["features"] == (first_mark,)
        assert api.read_quantity_physical_marking(final, "door", version_id=second)["features"] == (clone,)
        after = export(tmp_path / "after-version-copy")
        assert after["Q2"][1] == before["Q2"][1]
        assert not before["Q3"][1] - after["Q3"][1]
        extra = tuple((after["Q3"][1] - before["Q3"][1]).elements())
        assert len(extra) == 1 and extra[0][1] == "MARKING"
        assert all(fp(p) == value for p, value in protected.items())
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_vault_quantity_version_donor_to_selected_receiving_base_plate(tmp_path, monkeypatch):
    from tests.test_issue3414_scoped_marking_proto import test_external_box_piece_source_picker_scoped_receiving_save_reopen
    test_external_box_piece_source_picker_scoped_receiving_save_reopen(tmp_path, monkeypatch, "quantity-head")


@pytest.mark.requires_tk_display
def test_primary_scoped_donor_to_existing_receiving_top_frame(tmp_path, monkeypatch):
    """Actual saved scoped source chooser, placement, confirm, Save/Open and DXF."""
    _exercise_saved_donor_to_existing_receiving_top_frame(tmp_path, monkeypatch)


@pytest.mark.requires_tk_display
def test_primary_versioned_vault_donor_to_existing_receiving_top_frame(tmp_path, monkeypatch):
    """Actual explicit Vault quantity selector through the same existing editor."""
    _exercise_saved_donor_to_existing_receiving_top_frame(tmp_path, monkeypatch, versioned=True)


def _exercise_saved_donor_to_existing_receiving_top_frame(tmp_path, monkeypatch, *, versioned=False):
    import tkinter as tk
    from tkinter import filedialog, simpledialog
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from tests.test_issue3414_top_frame_marking import KEY, _dialogs, _button, _check
    from tests.test_issue3414_saved_c_divider_marking import _raw, _bytes
    from tests.test_issue3414_ordinary_endcap_copy_candidate import _saved_scoped_body_donor_fixture
    from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
    import ezdxf

    if versioned:
        from tests.test_issue3414_ordinary_endcap_copy_candidate import _saved_vault_two_version_copy_target
        source, _, first, second, mark = _saved_vault_two_version_copy_target(tmp_path, "door")
    else:
        source, _, _, mark = _saved_scoped_body_donor_fixture(tmp_path,"line","box_body:left_side")
    source_bytes=source.read_bytes()
    errors=_dialogs(monkeypatch)
    root=tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host=Phase6PrimaryApplication(root)
        initial=write_project(tmp_path/"initial.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":
            api.fresh_receiving_mode("set_bay",{"w":800,"h":1600,"d":350},thickness=2)})
        def load(path):
            host.load_phase6_project(path,open_designer=True)
            root.update()
            assert not errors,errors
        def save(name):
            path=tmp_path/(name+".p6fold")
            monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path
        def current():
            app=host.fold_designer_app
            return current_workspace_marking_source(app,host=host),app._phase6_resolve_manufacturing_geometry()
        load(initial)
        target=save("target")
        load(target)
        target_bytes=target.read_bytes()
        s,g=current()
        before=api.save_selected_resolved_manufacturing_dxf(s,g,{"door":True},tmp_path/"before",read_current_owner_source=current)
        _check(before[KEY],0)
        old=_bytes(tmp_path/"before")
        host.fold_designer_app.activate_part(KEY)
        root.update()
        host.open_part_hole_editor(KEY)
        root.update()
        _button(host.last_unified_hole_editor,"打標").invoke()
        root.update()
        window=host.last_unified_hole_editor
        cb=window._manual_marking_place
        state=dict(zip(cb.__code__.co_freevars,(c.cell_contents for c in cb.__closure__)))["s"]
        opened=state.manual_marking_draft
        assert opened.output_capability=="verified_normal"
        selected=[]
        def choose(title,prompt,**kw):
            if title=="選擇來源孔型版本" and versioned:
                row,=[line for line in prompt.splitlines() if first in line and "2 件" in line]
            else:
                assert title=="選擇來源板件"
                row,=[line for line in prompt.splitlines()
                      if (line.endswith(". 門板") if versioned else "第1套／第1連箱身左側片" in line and "直線" in line)]
            selected.append(row)
            return int(row.split(".",1)[0])
        def choose_label(title,prompt,**kw):
            assert versioned and title=="選擇來源板件"
            selected.append("門板")
            return "門板"
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(source))
        monkeypatch.setattr(simpledialog,"askinteger",choose)
        if versioned:
            monkeypatch.setattr(simpledialog,"askstring",choose_label)
        state.manual_mark_copy_button.invoke()
        root.update()
        assert selected and "點選目標" in state.manual_mark_status.cget("text")
        if versioned:
            assert len(selected)==2 and first in selected[1] and second not in selected[1]
        point=opened.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(point.x,point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y))
        root.update()
        clone,=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert clone!=mark
        source.write_bytes(source_bytes+b"\n")
        _actual_editor_confirm(window)
        root.update()
        assert window.winfo_exists() and ("跨板打標無法確認","來源專案儲存後已變更。請重新選擇來源專案。") in errors
        assert target.read_bytes()==target_bytes and _bytes(tmp_path/"before")==old
        source.write_bytes(source_bytes)
        errors.clear()
        _actual_editor_confirm(window)
        root.update()
        assert not window.winfo_exists() and not errors,errors
        final=save("final")
        load(final)
        final_snapshot=read_project(final)["snapshot"]
        assert api.read_workspace_marking_owner_record(final_snapshot,opened.owner_id)["features"]==(clone,)
        s,g=current()
        after=api.save_selected_resolved_manufacturing_dxf(s,g,{"door":True},tmp_path/"after",read_current_owner_source=current)
        _check(after[KEY],1)
        assert set(before)==set(after)
        for part in before:
            for path in (before[part],after[part]):
                doc=ezdxf.readfile(path)
                assert doc.units==4 and not doc.audit().errors
            assert _raw(before[part],{"CUTTING","BEND","BLIND_HOLE"})==_raw(after[part],{"CUTTING","BEND","BLIND_HOLE"})
            assert len(_raw(after[part],{"MARKING"}))==len(_raw(before[part],{"MARKING"}))+(part==KEY)
            if part!=KEY:
                assert _raw(before[part],{"MARKING"})==_raw(after[part],{"MARKING"})
        assert source.read_bytes()==source_bytes and _bytes(tmp_path/"before")==old
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_same_project_body_donor_to_selected_bay2_side_frame(tmp_path, monkeypatch):
    """Same-file chooser with actual explicit Bay2 side frame and original door DXF."""
    from tkinter import simpledialog
    from gui import Phase6PrimaryApplication
    from tests.test_issue3414_upper_side_frame_marking import _dialogs
    from tests.test_issue3414_selected_side_frame_marking import (
        _entity_signature,_main_export,_open_marking,_save_as,_select_main_bay,
    )
    from tests.test_issue3414_ordinary_endcap_copy_candidate import _saved_normal_two_bay_body_donor_for_side_frame
    from tests.test_issue3414_saved_c_divider_marking import _raw,_bytes
    from ae_engine.receiving_upper_inner_side_frame_owner import KEYS

    path,saved,donor,mark=_saved_normal_two_bay_body_donor_for_side_frame(tmp_path/"same.p6fold")
    original=path.read_bytes()
    key=KEYS["left"]
    errors=_dialogs(monkeypatch)
    root=tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host=Phase6PrimaryApplication(root)
        host.load_phase6_project(path,open_designer=True)
        root.update()
        assert not errors,errors
        _select_main_bay(host,root,1)
        target_owner=api.open_receiving_upper_side_frame_owner_receipt(saved,key,set_index=0,bay_index=1)
        before=_main_export(host,root,monkeypatch,tmp_path/"before")
        assert before and not errors,errors
        protected=_bytes(tmp_path/"before")
        window,state=_open_marking(host,root,key,errors)
        assert state.manual_marking_draft.owner_id==target_owner.owner_id
        assert state.manual_marking_draft.output_capability=="verified_normal"
        choose=[]
        def source_choice(title,prompt,**kw):
            assert title=="選擇來源板件"
            row,=[line for line in prompt.splitlines() if "第1套／第1連箱身左側片" in line and "直線" in line]
            choose.append(row)
            return int(row.split(".",1)[0])
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
        monkeypatch.setattr(simpledialog,"askinteger",source_choice)
        state.manual_mark_copy_button.invoke()
        root.update()
        assert choose and "點選目標" in state.manual_mark_status.cget("text"),state.manual_mark_status.cget("text")
        point=state.manual_marking_draft.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(point.x,point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y))
        root.update()
        copied,=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert copied!=mark
        _actual_editor_confirm(window)
        root.update()
        assert not errors and not window.winfo_exists(),errors
        final,fs=_save_as(host,monkeypatch,tmp_path,"copied")
        host.load_phase6_project(final,open_designer=True)
        root.update()
        assert api.read_workspace_marking_owner_record(fs,target_owner.owner_id)["features"]==(copied,)
        assert api.read_workspace_marking_owner_record(fs,donor.owner_id)==api.read_workspace_marking_owner_record(saved,donor.owner_id)
        _select_main_bay(host,root,1)
        after=_main_export(host,root,monkeypatch,tmp_path/"after")
        assert not errors and set(before)==set(after),errors
        target_name,=[n for n in before if f"__{target_owner.bay_id.replace(':','_')}__inner_door_upper_left_frame.dxf" in n]
        for n in before:
            for p in (before[n],after[n]):
                doc=ezdxf.readfile(p)
                assert doc.units==4 and not doc.audit().errors
            if n==target_name:
                assert _raw(before[n],{"CUTTING","BEND","BLIND_HOLE"})==_raw(after[n],{"CUTTING","BEND","BLIND_HOLE"})
                assert len(_raw(after[n],{"MARKING"}))==len(_raw(before[n],{"MARKING"}))+1
            else:
                assert _entity_signature(before[n])==_entity_signature(after[n]),n
        assert _bytes(tmp_path/"before")==protected and path.read_bytes()==original
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_primary_saved_two_owner_export_source_refusal_is_localized(tmp_path, monkeypatch, caplog):
    """Canonical Main owner for the original staged two-owner DXF source test."""
    from tests.test_issue3414_root_owner_native_modal import (
        test_vault_two_saved_physical_owners_export_distinct_ink as exercise,
    )
    exercise(tmp_path, monkeypatch, caplog)
