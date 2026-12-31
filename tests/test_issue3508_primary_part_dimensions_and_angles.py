"""Real Main single-part input must use the selected committed Engine part."""
from __future__ import annotations

import os
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _menu_choice(menu, label):
    for index in range(menu.index("end") + 1):
        if menu.type(index) != "separator" and menu.entrycget(index, "label") == label:
            menu.invoke(index)
            return
    raise AssertionError(f"missing part menu entry: {label}")


def _settle(root, milliseconds=125):
    root.after(milliseconds, root.quit)
    root.mainloop()
    root.update_idletasks()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a real Tk display")
def test_primary_opened_source_binds_existing_single_part_fold_inputs_to_engine_profile(
    tmp_path, monkeypatch,
):
    """Main Open → part navigation must not leave the previous part's Fold rows active."""
    import gui

    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    mark = replace(hole, layer="MARKING", diameter=2, offset=Vec2(460, 280))
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400, 150, 500, 210), manual=(("box_body", (hole, mark)),),
    )
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    project = Path(write_project(
        tmp_path / "part-inputs.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": snapshot},
    ))

    root = tk.Tk()
    app = None
    try:
        app = gui.Phase6PrimaryApplication(root)
        root.update_idletasks()
        root.update()
        designer = app.fold_designer_app
        controller = app.project_controller
        workspace = designer.designer_workspace
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kwargs: str(project))
        designer.project_file_menu.invoke(0)  # The real Main File > Open route.
        root.update_idletasks()
        root.update()

        assert app.project_controller is controller
        assert app.fold_designer_app is designer
        assert designer.designer_workspace is workspace
        assert controller.committed_snapshot() == snapshot
        result = api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=snapshot)
        )
        _menu_choice(designer.part_choice_menu, "封頭")
        root.update_idletasks()
        root.update()

        expected = tuple(
            (row["phase6_key"], row["len"], row.get("angle"))
            for row in result.geometry.part("head").x_profile
        )
        actual = tuple(
            (row["phase6_key"], row["len"], row.get("angle"))
            for row in designer.bend_ui.get_active_dict()["X"]
        )
        print("MAIN_OPEN_PART", workspace.active_part)
        print("ENGINE_HEAD_X", expected)
        print("MAIN_FOLD_X", actual)
        assert workspace.active_part == "head"
        assert actual == expected
        assert len(designer.bend_ui.controls) == len(expected)
        assert designer._phase6_3d_display_mode == "single"
        request = __import__("fold_designer_bridge")._phase6_final_scene_view_request(designer)
        assert request.render_data.visible_part_keys == ("head",)
        active_length = designer.bend_ui.controls[0]["len"]
        active_angle = designer.bend_ui.controls[0]["angle"]
        active_widget = next(
            widget for widget in designer.bend_ui.container.winfo_children()
            if isinstance(widget, tk.Entry)
            and widget.cget("textvariable") == str(active_length)
        )
        assert active_widget.instate(("!disabled",))

        source_controls = designer._wire_pull_source_controls
        before_triangles = tuple(result.geometry.part("head").formed_world_triangles)
        left_material = api.restore_wire_pull_project_snapshot(snapshot)[0].spec.head_left_material_mm
        original_length = int(active_length.get())
        active_length.set(str(original_length + 5))
        _settle(root)
        assert source_controls._preview is not None
        draft = source_controls._preview[1]
        draft_spec = api.restore_wire_pull_project_snapshot(draft)[0].spec
        draft_result = source_controls._preview[2]
        assert draft_spec.head_left_material_mm == left_material + 5
        assert tuple(draft_result.geometry.part("head").formed_world_triangles) != before_triangles
        assert controller.committed_snapshot() == snapshot
        assert source_controls.status.get() == "Engine 預覽；未確認，不寫入專案。"

        active_angle = designer.bend_ui.controls[0]["angle"]
        supported_angle = active_angle.get()
        active_angle.set("-60")
        _settle(root)
        assert source_controls.status.get() == "此板件目前只支援既有直角折彎，請恢復原折彎角度後再預覽。"
        assert controller.committed_snapshot() == snapshot
        assert source_controls._preview[1] == draft
        active_angle.set(supported_angle)
        _settle(root)
        assert source_controls._pending_part_fold_edit is None
        assert source_controls._preview[1] == draft

        source_controls.confirm_button.invoke()
        root.update_idletasks()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed != snapshot
        confirmed_proposal, _ = api.restore_wire_pull_project_snapshot(confirmed)
        assert confirmed_proposal.spec.head_left_material_mm == left_material + 5
        assert api.wire_pull_rear_opening_bounds(confirmed_proposal) == (400, 150, 500, 210)
        assert confirmed_proposal.manual == proposal.manual
        assert api.inspect_wire_pull_saved_export(project).manufacturing_blocker is None

        designer.project_file_menu.invoke(1)  # The real Main File > Save route.
        root.update_idletasks()
        root.update()
        assert read_project(project)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kwargs: str(project))
        designer.project_file_menu.invoke(0)
        root.update_idletasks()
        root.update()
        assert controller.committed_snapshot() == confirmed
        _menu_choice(designer.part_choice_menu, "封頭")
        root.update_idletasks()
        root.update()
        reopened = api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=confirmed)
        )
        reopened_profile = tuple(
            (row["phase6_key"], row["len"], row.get("angle"))
            for row in designer.bend_ui.get_active_dict()["X"]
        )
        assert reopened_profile == tuple(
            (row["phase6_key"], row["len"], row.get("angle"))
            for row in reopened.geometry.part("head").x_profile
        )

        # A second staged edit is canceled through the existing shared control.
        cancel_core = designer.bend_ui.controls[1]["len"]
        saved_core = int(cancel_core.get())
        cancel_core.set(str(saved_core + 4))
        _settle(root)
        assert source_controls._preview is not None
        cancelled_spec = api.restore_wire_pull_project_snapshot(source_controls._preview[1])[0].spec
        assert cancelled_spec.width == confirmed_proposal.spec.width + 4
        cancelled_result = source_controls._preview[2]
        assert cancelled_result.geometry.part("head").x_profile[1]["len"] == reopened.geometry.part("head").x_profile[1]["len"] + 4
        assert tuple(cancelled_result.geometry.part("head").formed_world_triangles) != tuple(reopened.geometry.part("head").formed_world_triangles)
        assert source_controls.fields["width"].get() == str(float(cancelled_spec.width))
        assert designer._phase6_3d_display_mode == "single"
        assert __import__("fold_designer_bridge")._phase6_final_scene_view_request(designer).render_data.visible_part_keys == ("head",)
        assert controller.committed_snapshot() == confirmed
        source_controls.cancel_button.invoke()
        root.update_idletasks()
        root.update()
        assert controller.committed_snapshot() == confirmed
        assert source_controls._preview is None
        assert source_controls.fields["width"].get() == str(float(confirmed_proposal.spec.width))
        assert designer.bend_ui.get_active_dict()["X"][0]["len"] == reopened.geometry.part("head").x_profile[0]["len"]

        # Formal output remains the saved pre-edit source. Reopen actual DXFs
        # and compare their bytes/stamps after a rejected single-side edit.
        from hashlib import sha256
        import ezdxf
        receipt = api.inspect_wire_pull_saved_export(project)
        assert receipt.manufacturing_blocker is None
        output = tmp_path / "before-body-fold"
        api.save_wire_pull_saved_project_dxf(project, output, expected_source_sha256=receipt.source_sha256)
        old_dxf = {f: (sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns)
                   for f in output.glob("*.dxf")}
        assert len(old_dxf)==4
        assert all(ezdxf.readfile(f).units==4 and not ezdxf.readfile(f).audit().errors for f in old_dxf)
        saved_stamp=(sha256(project.read_bytes()).hexdigest(),project.stat().st_mtime_ns)
        _menu_choice(designer.part_choice_menu, "箱身")
        root.update_idletasks(); root.update()
        rows=designer.bend_ui.get_active_dict()["X"]
        left_index=next(i for i,row in enumerate(rows) if row.get("phase6_key")=="left")
        control=designer.bend_ui.controls[left_index]["len"]
        original=control.get()
        control.set(str(float(original)+4))
        _settle(root)
        assert source_controls.status.get()=="此尺寸無法獨立變更，請核對相連板件尺寸與原折彎資料後再預覽。"
        assert controller.committed_snapshot()==confirmed
        assert source_controls._preview is None
        assert (sha256(project.read_bytes()).hexdigest(),project.stat().st_mtime_ns)==saved_stamp
        assert all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==v for f,v in old_dxf.items())
        control.set(original)
        _settle(root)
        source_controls.cancel_button.invoke()
        root.update_idletasks(); root.update()
        assert controller.committed_snapshot()==confirmed
    finally:
        if app is not None:
            try:
                if app.fold_designer_window is not None:
                    app.fold_designer_window.destroy()
            except Exception:
                pass
        try:
            if root.winfo_exists():
                root.destroy()
        except tk.TclError:
            pass


@pytest.mark.parametrize("raw,expected", [
    ("WIRE_PULL_PART_FOLD_ANGLE_UNSUPPORTED", "此板件目前只支援既有直角折彎，請恢復原折彎角度後再預覽。"),
    ("WIRE_PULL_PART_FOLD_COMPOSED_SOURCE_REQUIRED", "已有組合蓋板或配對資料，請先使用原組合的變更或撤除操作，再編輯原板件。"),
    ("WIRE_PULL_HEAD_TAIL_FLAT_COVER_FOLD_OPENINGS_CHANGED", "編輯原板尺寸時不能同時變更已儲存的蓋板開口，請恢復原開口後再預覽。"),
    ("WIRE_PULL_PART_DIMENSION_SOURCE_UNSUPPORTED", "此尺寸無法獨立變更，請核對相連板件尺寸與原折彎資料後再預覽。"),
    ("WIRE_PULL_PART_FOLD_TOPOLOGY_UNSUPPORTED", "目前不能增加、刪除或改變原折彎分段，請恢復原板件折彎資料。"),
    ("WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED", "折彎變更會影響已確認的後壁蓋配對來源，請恢復原尺寸或先處理配對孔。"),
    ("WIRE_PULL_REAR_COVER_FOLD_OPENINGS_CHANGED", "編輯原板尺寸時不得同時變更後壁蓋的已儲存開口，請恢復原開口後再預覽。"),
    ("WIRE_PULL_INVALID_DIMENSION: left", "折彎尺寸無效，請輸入有效的正數料長，並核對相連板件。"),
    ("UNRECOGNIZED_FOLD_CODE", "無法預覽板件折彎變更，請核對原板件、尺寸與角度後再試。"),
])
def test_fold_presenter_uses_precise_operator_text_and_keeps_engine_diagnostic(raw,expected,caplog):
    from gui_modules.application.wire_pull_operator_copy import part_fold_error_text
    observed=part_fold_error_text(ValueError(raw))
    assert observed==expected and raw not in observed
    assert raw in caplog.text


def test_saved_flat_cover_fold_callbacks_keep_source_and_candidate_envelope(tmp_path):
    _check_saved_flat_cover_fold_callbacks(tmp_path, dual=False)


def test_saved_dual_flat_cover_fold_callbacks_keep_source_and_candidate_envelope(tmp_path):
    _check_saved_flat_cover_fold_callbacks(tmp_path, dual=True)


def test_saved_rear_flat_cover_fold_callbacks_keep_source_and_candidate_envelope(tmp_path):
    _check_saved_flat_cover_fold_callbacks(tmp_path, dual=False, rear=True)


def test_saved_rear_paired_fold_callbacks_keep_confirmed_pairs(tmp_path):
    _check_saved_flat_cover_fold_callbacks(tmp_path, dual=False, rear=True, paired=True)


def _check_saved_flat_cover_fold_callbacks(tmp_path, dual, rear=False, paired=False):
    """Real controller + Tcl controls; only drawing widgets are observed."""
    from copy import deepcopy
    from types import SimpleNamespace
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from phase6_project_controller import Phase6ProjectController
    from tests._issue3508_head_tail_fastener_test_support import _saved_v16_cover
    from tests.test_issue3508_wire_pull_part_fold_inputs import _rows, _operator_rows

    if rear:
        from pathlib import Path
        path=tmp_path/"rear.p6fold"
        fixture=("issue3508_wire_pull_rear_fixed_pairs_v3.p6fold" if paired else "issue3508_wire_pull_rear_4mm.p6fold")
        path.write_bytes((Path(__file__).parent/"fixtures"/fixture).read_bytes())
    else:
        _, path, _, _ = _saved_v16_cover(tmp_path, "head", opening=True, manual_features=True)
    saved = read_project(path)["snapshot"]
    if dual:
        saved = api.edit_wire_pull_head_tail_flat_cover_source(
            saved, expected_snapshot=saved, identity=("tail","outer"), enabled=True)
        path = write_project(tmp_path/"dual.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":saved})
        saved=read_project(path)["snapshot"]
    old_bytes = path.read_bytes()
    ctl = WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                           schema=PROJECT_SCHEMA, route_wire_pull=True)
    ctl.controller.load_wire_pull_preview(path)
    if rear:
        proposal, _ = api.restore_wire_pull_project_snapshot(saved)
        from ae_engine.cabinet_types.wire_pull_project import _bare_proposal
        source_spec=_bare_proposal(proposal).spec
        old_check=None
    else:
        proposal, old_check = api.project_wire_pull_head_tail_flat_cover_source(saved)
        source_spec=proposal.spec
    result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=saved))
    ctl.designer = SimpleNamespace(
        _phase6_3d_display_mode="single", _phase6_input_snapshot=deepcopy(saved),
        _phase6_committed_source_result=result,
        designer_workspace=SimpleNamespace(active_part="tail"),
    )
    ctl.host = SimpleNamespace(fold_designer_app=ctl.designer)
    ctl.designer._wire_pull_source_controls = ctl
    ctl._source_snapshot = deepcopy(saved)
    ctl._source_epoch = ctl.controller.project_load_epoch
    ctl._committed_proposal, ctl._committed_result = proposal, result
    ctl._source_opening_bounds = api.project_wire_pull_opening_controls(saved)[1]
    ctl._draft_removed = tuple(proposal.removed)
    ctl._dirty_fields, ctl._dirty, ctl._loading = set(), False, False
    for name in (
        "_preview", "_flat_cover_fold_edit", "_pending_part_fold_edit", "_independent_pending",
        "_independent_detached_pending", "_right_strip_pending", "_strip_pending",
        "_corner_preview_active", "_head_tail_check_pending", "_head_tail_fastener_band_pending",
        "_folded_pair_pending", "_left_pair_pending", "_head_fastener_manufacturing_pending",
        "_hole_defaults_controls", "_left_seal_pending",
    ):
        setattr(ctl, name, None)
    interp = tk.Tcl()
    ctl.status = tk.StringVar(interp)
    ctl._assembly_face_mode = tk.StringVar(interp, value="opening")
    ctl.cover_enabled = tk.BooleanVar(interp, value=rear)
    ctl.cover_thickness = tk.StringVar(interp,value=str(proposal.spec.rear_flat_cover_thickness_mm) if rear else "")
    ctl.left_cover_enabled = tk.BooleanVar(interp, value=False)
    ctl.right_cover_enabled = tk.BooleanVar(interp, value=False)
    assert ctl._cover_transaction(), "saved CHECK must not enter ordinary source reconstruction"
    ctl.front_seal_enabled = tk.BooleanVar(interp, value=proposal.options.seal)
    for name, bounds in zip(("rear","right","left","head","tail"),ctl._source_opening_bounds):
        setattr(ctl, name+"_opening_enabled", tk.BooleanVar(interp,value=bounds is not None))
        setattr(ctl,name+"_opening_fields",{
            str(index):tk.StringVar(interp,value=value) for index,value in enumerate(bounds or ("",)*4)
        })
    inputs = _operator_rows(_rows(api.resolve_standard_cabinet_topology(source_spec), "tail", "X"), proposal.spec.thickness)
    fields = [{k:tk.StringVar(interp,value=v) for k,v in row.items()} for row in inputs]
    rendered = []
    def display(current, result, **kw):
        ctl.designer._phase6_committed_source_result = result
        rendered.append((current, result, kw.get("display_dimensions")))
    def restore(snapshot):
        ctl._preview = ctl._flat_cover_fold_edit = ctl._pending_part_fold_edit = None
        ctl._dirty = False
        ctl._dirty_fields.clear()
        ctl._source_snapshot = deepcopy(snapshot)
        ctl._committed_proposal = api.restore_wire_pull_project_snapshot(snapshot)[0]
        ctl._committed_result = ctl.designer._phase6_committed_source_result
    ctl._display, ctl.restore = display, restore
    ctl._sync_dimension_fields = lambda spec: None
    ctl._bind_active_part_profiles = lambda key, result=None: True
    ctl._refresh_fixed_group_list = lambda *a, **kw: None
    ctl._sync_assembly_cover_actions = lambda: None

    # The native restore disables generic controls for CHECKs. Only the
    # eligible original single-part view may enable the same three buttons.
    states={}
    for name in ("preview_button","confirm_button","cancel_button"):
        setattr(ctl,name,SimpleNamespace(state=lambda value,key=name:states.__setitem__(key,value)))
    ctl._sync_flat_cover_fold_buttons()
    assert all(states[key]==("!disabled",) for key in states) and len(states)==3
    ctl.designer._phase6_3d_display_mode="assembly"
    ctl._sync_flat_cover_fold_buttons()
    # Rear cover already had ordinary assembly cover/withdraw transactions.
    # Returning from the Fold view must preserve their enabled buttons.
    assert all(value==(("!disabled",) if rear else ("disabled",)) for value in states.values())
    ctl.designer._phase6_3d_display_mode="single"
    ctl._sync_flat_cover_fold_buttons()
    assert all(value==("!disabled",) for value in states.values())

    core = (0 if rear else next(i for i,row in enumerate(_rows(api.resolve_standard_cabinet_topology(source_spec),"tail","X"))
                if row.phase6_key == "endcap_w_core"))
    ctl.stage_part_fold_inputs("X", fields)
    assert ctl.preview_part_fold_inputs()
    assert ctl._flat_cover_fold_edit is None and ctl._preview is None
    assert ctl.controller.committed_snapshot() == saved
    fields[core]["len"].set(str(int(fields[core]["len"].get())+4))
    def stage():
        ctl.stage_part_fold_inputs("X", fields)
        assert ctl._pending_part_fold_edit is not None, ctl.status.get()
        assert ctl.preview_part_fold_inputs(), ctl.status.get()
    stage()
    assert ctl.controller.committed_snapshot() == saved
    candidate = ctl._preview[1]
    assert candidate["wire_pull_standard"]["version"] == (3 if paired else 2 if rear else 20 if dual else 16)
    if paired:
        assert candidate["wire_pull_standard"]["rear_fixed_holes"] == saved["wire_pull_standard"]["rear_fixed_holes"]
    if rear:
        new_proposal,_=api.restore_wire_pull_project_snapshot(candidate)
        assert new_proposal.spec.tail_left_material_mm==proposal.spec.tail_left_material_mm+4
        assert rendered[-1][1].geometry.part("rear_flat_cover")==result.geometry.part("rear_flat_cover")
        assert rendered[-1][2]==(proposal.spec.width,proposal.spec.height,proposal.spec.depth,proposal.spec.thickness)
        old_cover_t=ctl.cover_thickness.get()
        ctl.cover_thickness.set("5")
        assert not ctl.confirm()
        assert ctl.controller.committed_snapshot()==saved
        ctl.cover_thickness.set(old_cover_t)
    else:
        new_proposal, new_check = api.project_wire_pull_head_tail_flat_cover_source(candidate)
        assert new_proposal.spec.width == proposal.spec.width + 4
        assert new_check.preview_envelope_dimensions != old_check.preview_envelope_dimensions
        assert rendered[-1][2] == (*new_check.preview_envelope_dimensions, proposal.spec.thickness)
    ctl._assembly_face_mode.set("cover")
    ctl._assembly_face_mode_changed()
    assert ctl._assembly_face_mode.get()=="opening" and ctl._preview[1]==candidate
    raw_opening=ctl.head_opening_fields["0"]
    old_opening=raw_opening.get()
    raw_opening.set("91")
    assert not ctl.confirm()
    assert ctl.controller.committed_snapshot()==saved
    raw_opening.set(old_opening)
    staged=ctl._preview
    ctl._preview=tuple(list(staged))
    assert ctl._preview is not staged
    assert not ctl.confirm()
    assert ctl.controller.committed_snapshot()==saved
    ctl._preview=staged
    assert ctl.cancel()
    assert ctl.controller.committed_snapshot() == saved and path.read_bytes() == old_bytes
    stage()
    # The file changed independently, but the in-memory controller is unmodified.
    path.write_bytes(old_bytes+b"\n")
    try:
        assert not ctl.confirm()
        assert ctl.controller.committed_snapshot() == saved
    finally:
        path.write_bytes(old_bytes)
    assert ctl.cancel()
    stage()
    assert ctl.confirm(), ctl.status.get()
    final = ctl.controller.committed_snapshot()
    assert final == candidate
    target=write_project(tmp_path/"confirmed-fold.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":final})
    assert read_project(target)["snapshot"] == final
    receipt=api.inspect_wire_pull_saved_export(target)
    assert receipt.manufacturing_blocker == (None if paired else "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED" if rear else "WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY")
    assert path.read_bytes() == old_bytes


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="requires a real Tk display")
def test_saved_flat_cover_fold_main_open_preview_cancel_confirm_reopen(tmp_path, monkeypatch):
    _check_saved_flat_cover_fold_main(tmp_path, monkeypatch, dual=False)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="requires a real Tk display")
def test_saved_dual_flat_cover_fold_main_open_preview_cancel_confirm_reopen(tmp_path, monkeypatch):
    _check_saved_flat_cover_fold_main(tmp_path, monkeypatch, dual=True)


def _check_saved_flat_cover_fold_main(tmp_path, monkeypatch, dual):
    """Native Main: original board Fold input, same committed cover CHECK."""
    import gui
    from tkinter import messagebox
    from tests._issue3508_head_tail_fastener_test_support import _saved_v16_cover

    _, path, _, _ = _saved_v16_cover(tmp_path,"head",opening=True,manual_features=True)
    old = read_project(path)["snapshot"]
    if dual:
        old = api.edit_wire_pull_head_tail_flat_cover_source(
            old, expected_snapshot=old, identity=("tail","outer"), enabled=True)
        path=write_project(tmp_path/"dual-main.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":old})
        old=read_project(path)["snapshot"]
    old_bytes = path.read_bytes()
    old_proposal, old_check = api.project_wire_pull_head_tail_flat_cover_source(old)
    root = tk.Tk()
    app = None
    failures = []
    try:
        app = gui.Phase6PrimaryApplication(root)
        root.update()
        designer, controller = app.fold_designer_app, app.project_controller
        monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:failures.append(a))
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
        designer.project_file_menu.invoke(0)
        root.update()
        ctl=designer._wire_pull_source_controls
        ctl.assembly_opening_mode_button.invoke()
        _menu_choice(designer.part_choice_menu,"封尾")
        root.update()
        assert designer._phase6_3d_display_mode=="single"
        assert designer.designer_workspace.active_part=="tail"
        assert all(button.instate(("!disabled",)) for button in
                   (ctl.preview_button,ctl.confirm_button,ctl.cancel_button))
        rows=designer.bend_ui.get_active_dict()["X"]
        index=next(i for i,r in enumerate(rows) if r.get("phase6_key")=="yl1")
        def stage():
            var=designer.bend_ui.controls[index]["len"]
            var.set(str(int(var.get())+3))
            _settle(root)
            assert ctl._preview is not None, ctl.status.get()
            assert controller.committed_snapshot()==old
            assert ctl._preview[1]["wire_pull_standard"]["version"]==(20 if dual else 16)
        stage()
        preview=ctl._preview[1]
        props,check=api.project_wire_pull_head_tail_flat_cover_source(preview)
        assert props.spec.tail_left_material_mm==old_proposal.spec.tail_left_material_mm+3
        assert check.geometry.part("head_flat_cover")==old_check.geometry.part("head_flat_cover")
        assert designer._phase6_committed_source_dimensions==(*check.preview_envelope_dimensions,props.spec.thickness)
        assert ctl.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot()==old and path.read_bytes()==old_bytes
        assert designer._phase6_3d_display_mode=="single"
        stage()
        path.write_bytes(old_bytes+b"\n")
        try:
            assert not ctl.confirm_button.invoke()
            assert controller.committed_snapshot()==old
        finally:
            path.write_bytes(old_bytes)
        assert ctl.cancel_button.invoke()
        root.update()
        stage()
        assert ctl.confirm_button.invoke(), ctl.status.get()
        root.update()
        assert controller.committed_snapshot()==preview
        designer.project_file_menu.invoke(1)
        root.update()
        assert read_project(path)["snapshot"]==preview
        assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker=="WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY"
        designer.project_file_menu.invoke(0)
        root.update()
        assert controller.committed_snapshot()==preview
        ctl=designer._wire_pull_source_controls
        ctl.assembly_cover_mode_button.invoke()
        _menu_choice(designer.part_choice_menu,"封頭")
        root.update()
        assert designer._phase6_3d_display_mode=="assembly"
        assert ctl._mesh_selected_face==("head","outer")
        assert all(button.instate(("disabled",)) for button in
                   (ctl.preview_button,ctl.confirm_button,ctl.cancel_button))
        assert ctl.assembly_cover_preview_button["text"]=="預覽撤除封頭蓋"
        assert not failures, failures
    finally:
        root.destroy()


def test_saved_formal_cover_generic_preview_cannot_discard_composed_source(tmp_path):
    """A generic no-op Preview must not reinterpret a confirmed five-piece source."""
    from copy import deepcopy
    from types import SimpleNamespace
    import ezdxf
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from phase6_project_controller import Phase6ProjectController
    from tests._issue3508_head_tail_fastener_test_support import _saved_v17_head_with_opening_and_original_features

    v17, _, joint = _saved_v17_head_with_opening_and_original_features(tmp_path)
    formal = api.confirm_wire_pull_head_fastener_manufacturing_source(
        v17, expected_snapshot=v17, identity=("head","outer"),
        overlay_joint=joint.to_dict(),confirmed=True)
    path=write_project(tmp_path/"formal.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":formal})
    saved=read_project(path)["snapshot"]
    source_bytes=path.read_bytes()
    receipt=api.inspect_wire_pull_saved_export(path,expected_snapshot=saved)
    assert receipt.composed_output and receipt.manufacturing_blocker is None
    output=tmp_path/"existing.dxf"
    archive=api.save_wire_pull_saved_project_composed_dxf(path,output,expected_source_sha256=receipt.source_sha256)
    assert len(archive.sheets)==5
    doc=ezdxf.readfile(output)
    assert doc.units==4 and not doc.audit().errors
    original_output=(output.read_bytes(),output.stat().st_mtime_ns)

    ctl=WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller=Phase6ProjectController(read_project=read_project,write_project=write_project,
                                           schema=PROJECT_SCHEMA,route_wire_pull=True)
    ctl.controller.load_wire_pull_preview(path)
    original,_=api.restore_wire_pull_project_snapshot(saved)
    result=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=saved))
    ctl.designer=SimpleNamespace(_phase6_input_snapshot=deepcopy(saved),
        _phase6_committed_source_result=result,_phase6_3d_display_mode="assembly",
        designer_workspace=SimpleNamespace(active_part=None))
    ctl.designer._wire_pull_source_controls=ctl
    ctl.host=SimpleNamespace(fold_designer_app=ctl.designer)
    ctl._source_snapshot=deepcopy(saved)
    ctl._source_epoch=ctl.controller.project_load_epoch
    ctl._committed_proposal,ctl._committed_result=original,result
    ctl._source_opening_bounds=api.project_wire_pull_opening_controls(saved)[1]
    ctl._draft_removed=tuple(original.removed)
    ctl._dirty_fields=set()
    ctl._dirty=False
    for key in ("_preview","_pending_part_fold_edit","_flat_cover_fold_edit","_left_seal_pending",
                "_right_strip_pending","_folded_pair_pending","_independent_detached_pending",
                "_independent_pending","_strip_pending","_corner_preview_active","_left_pair_pending",
                "_head_tail_check_pending","_fixed_pair_check","_mesh_selected_face","_hole_defaults_controls"):
        setattr(ctl,key,None)
    interp=tk.Tcl()
    ctl.status=tk.StringVar(interp)
    ctl._assembly_face_mode=tk.StringVar(interp,value="opening")
    ctl.front_seal_enabled=tk.BooleanVar(interp,value=original.options.seal)
    for key in ("cover_enabled","left_cover_enabled","right_cover_enabled"):
        setattr(ctl,key,tk.BooleanVar(interp,value=False))
    for side,bounds in zip(("rear","right","left","head","tail"),ctl._source_opening_bounds):
        setattr(ctl,side+"_opening_enabled",tk.BooleanVar(interp,value=bounds is not None))
        setattr(ctl,side+"_opening_fields",{str(i):tk.StringVar(interp,value=v)
                                        for i,v in enumerate(bounds or ("",)*4)})
    ctl._show_bounds=lambda spec:None
    ctl._sync_dimension_fields=lambda spec:None
    ctl._display=lambda *a,**kw:None
    ctl._refresh_fixed_group_list=lambda *a,**kw:None

    import ae_engine
    assert ae_engine.read_wire_pull_ordinary_edit_proposal is api.read_wire_pull_ordinary_edit_proposal
    ordinary_spec=WirePullBoxSpec(637,411,223,3)
    ordinary=api.build_wire_pull_project_snapshot(ordinary_spec,api.propose_wire_pull_holes(ordinary_spec))
    assert api.read_wire_pull_ordinary_edit_proposal(ordinary)==api.restore_wire_pull_project_snapshot(ordinary)[0]
    with pytest.raises(ValueError,match="WIRE_PULL_ORDINARY_EDIT_SOURCE_REQUIRED"):
        api.read_wire_pull_ordinary_edit_proposal(saved)
    assert not ctl.preview(), (ctl._preview[1]["wire_pull_standard"]["version"] if ctl._preview else ctl.status.get())
    assert ctl.status.get()=="目前專案已有組合或配對來源，請使用該組合的專用變更操作，不可用一般設定重建原板。"
    assert ctl._preview is None and ctl.controller.committed_snapshot()==saved
    assert not ctl.confirm()
    assert ctl.controller.committed_snapshot()==saved
    assert ctl.designer._phase6_committed_source_result is result
    # A genuine ordinary candidate cannot become trusted just because it
    # was left in the preview slot while a composed source is committed.
    ctl._preview=(api.restore_wire_pull_project_snapshot(ordinary)[0],ordinary,
                  api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=ordinary)))
    assert not ctl.confirm()
    assert ctl.controller.committed_snapshot()==saved
    ctl._preview=None
    assert path.read_bytes()==source_bytes
    assert (output.read_bytes(),output.stat().st_mtime_ns)==original_output

    # A real ordinary source still uses the same generic preview entry.
    plain_path=write_project(tmp_path/"plain.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":ordinary})
    ctl.controller.load_wire_pull_preview(plain_path)
    ctl._source_snapshot=deepcopy(ordinary)
    ctl._source_epoch=ctl.controller.project_load_epoch
    ctl.designer._phase6_input_snapshot=deepcopy(ordinary)
    ctl._committed_proposal=api.read_wire_pull_ordinary_edit_proposal(ordinary)
    ctl._committed_result=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=ordinary))
    ctl.designer._phase6_committed_source_result=ctl._committed_result
    ctl._source_opening_bounds=api.project_wire_pull_opening_controls(ordinary)[1]
    ctl._draft_removed=tuple(ctl._committed_proposal.removed)
    for side in ("rear","right","left","head","tail"):
        getattr(ctl,side+"_opening_enabled").set(False)
        for var in getattr(ctl,side+"_opening_fields").values():
            var.set("")
    ctl.front_seal_enabled.set(ctl._committed_proposal.options.seal)
    ctl.fields={"width":tk.StringVar(interp,value="641")}
    ctl._dirty_fields={"width"}
    ctl._dirty=True
    assert ctl.preview(),ctl.status.get()
    assert ctl._preview[1]["wire_pull_standard"]["version"]==1
    assert ctl._preview[0].spec.width==641
    assert ctl.controller.committed_snapshot()==ordinary
    assert path.read_bytes()==source_bytes
    assert (output.read_bytes(),output.stat().st_mtime_ns)==original_output


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="requires a real Tk display")
def test_saved_rear_flat_cover_fold_main_open_preview_cancel_confirm_reopen(tmp_path, monkeypatch):
    _check_saved_rear_fold_main(tmp_path, monkeypatch, paired=False)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="requires a real Tk display")
def test_saved_rear_paired_fold_main_open_preview_cancel_confirm_reopen(tmp_path, monkeypatch):
    _check_saved_rear_fold_main(tmp_path, monkeypatch, paired=True)


def _check_saved_rear_fold_main(tmp_path, monkeypatch, *, paired):
    """Real Main uses one source-backed Fold transaction for rear cover."""
    from pathlib import Path
    from tkinter import messagebox
    import gui
    path=tmp_path/"rear-check.p6fold"
    fixture=("issue3508_wire_pull_rear_fixed_pairs_v3.p6fold" if paired else "issue3508_wire_pull_rear_4mm.p6fold")
    path.write_bytes((Path(__file__).parent/"fixtures"/fixture).read_bytes())
    saved=read_project(path)["snapshot"]
    original_bytes=path.read_bytes()
    proposal, _=api.restore_wire_pull_project_snapshot(saved)
    old=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=saved))
    errors=[]
    root=tk.Tk()
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        designer,controller=host.fold_designer_app,host.project_controller
        monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:errors.append(a))
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
        designer.project_file_menu.invoke(0);root.update()
        ctl=designer._wire_pull_source_controls
        if paired:
            from tests.test_issue3508_rear_fixed_pairs_main_gui import _read_verified_v3_dxfs
            from collections import Counter
            from ezdxf.lldxf.tagwriter import TagCollector
            import ezdxf
            monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(tmp_path/"before"))
            designer.output_export_button.invoke();root.update()
            assert not errors,errors
            previous=_read_verified_v3_dxfs(tmp_path/"before")
        ctl.assembly_opening_mode_button.invoke()
        _menu_choice(designer.part_choice_menu,"封頭");root.update()
        assert designer._phase6_3d_display_mode=="single" and ctl.cover_enabled.get()
        assert designer.designer_workspace.active_part=="head"
        assert all(b.instate(("!disabled",)) for b in (ctl.preview_button,ctl.confirm_button,ctl.cancel_button))
        def stage():
            v=designer.bend_ui.controls[0]["len"]
            v.set(str(int(v.get())+5));_settle(root)
            assert ctl._preview is not None,ctl.status.get()
            assert controller.committed_snapshot()==saved
            assert ctl._preview[1]["wire_pull_standard"]["version"]==(3 if paired else 2)
            if paired:
                assert ctl._preview[1]["wire_pull_standard"]["rear_fixed_holes"]==saved["wire_pull_standard"]["rear_fixed_holes"]
            assert ctl._preview[2].geometry.part("rear_flat_cover")==old.geometry.part("rear_flat_cover")
        stage()
        expected=ctl._preview[1]
        assert ctl._preview[0].spec.head_left_material_mm==proposal.spec.head_left_material_mm+5
        assert ctl.cancel_button.invoke();root.update()
        assert controller.committed_snapshot()==saved and path.read_bytes()==original_bytes
        stage()
        path.write_bytes(original_bytes+b"\n")
        try:
            assert not ctl.confirm_button.invoke()
            assert controller.committed_snapshot()==saved
        finally:
            path.write_bytes(original_bytes)
        assert ctl.cancel_button.invoke();root.update()
        stage()
        assert ctl.confirm_button.invoke(),ctl.status.get()
        root.update()
        assert controller.committed_snapshot()==expected
        designer.project_file_menu.invoke(1);root.update()
        assert read_project(path)["snapshot"]==expected
        assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker==(None if paired else "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED")
        designer.project_file_menu.invoke(0);root.update()
        assert controller.committed_snapshot()==expected
        if paired:
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(tmp_path/"after"))
            designer.output_export_button.invoke();root.update()
            assert not errors,errors
            _read_verified_v3_dxfs(tmp_path/"after")
            tags=lambda doc: Counter(tuple((tag.code,tag.value) for tag in TagCollector.dxftags(e) if tag.code not in (5,330)) for e in doc.modelspace())
            for key in previous:
                before=tags(ezdxf.readfile(tmp_path/"before"/(key+".dxf")))
                after=tags(ezdxf.readfile(tmp_path/"after"/(key+".dxf")))
                assert (before==after)==(key!="head")
            assert _read_verified_v3_dxfs(tmp_path/"before")==previous
        assert not errors,errors
    finally:
        root.destroy()


def test_saved_rear_fold_navigation_retains_physical_manual_editor_target(tmp_path):
    """Original menu controller selects an actual physical v3 sheet, not the overlay."""
    from types import SimpleNamespace
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from phase6_project_controller import Phase6ProjectController

    path = tmp_path / "v3.p6fold"
    path.write_bytes((Path(__file__).parent / "fixtures/issue3508_wire_pull_rear_fixed_pairs_v3.p6fold").read_bytes())
    saved = read_project(path)["snapshot"]
    result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=saved))
    ctl = WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                             schema=PROJECT_SCHEMA, route_wire_pull=True)
    ctl.controller.load_wire_pull_preview(path)
    ctl._committed_result = result
    ctl._identities = api.wire_pull_selectable_face_ids(result.geometry)
    ctl._mesh_selected_face, ctl._confirmed_face = ("box_body", "rear"), None
    ctl._face_selection_opening_draft = None
    ctl._flat_cover_fold_edit = ctl._preview = None
    ctl._dirty = False
    interp = tk.Tcl()
    ctl._assembly_face_mode = tk.StringVar(interp, value="opening")
    ctl.designer = SimpleNamespace(_phase6_3d_display_mode="assembly",
                                   designer_workspace=SimpleNamespace(active_part=None))
    def bind(key):
        ctl.designer.designer_workspace.active_part = key
        ctl.designer._phase6_3d_display_mode = "single"
        return True
    ctl._bind_active_part_profiles = bind
    ctl._select = lambda identity: setattr(ctl, "_mesh_selected_face", identity)
    ctl._sync_flat_cover_fold_buttons = lambda: None
    assert ctl._saved_rear_manual_part() is None
    for key in ("box_body", "head", "tail", "lid"):
        assert ctl.activate_part(key)
        assert ctl.designer._phase6_3d_display_mode == "single"
        assert ctl._saved_rear_manual_part() == key
        assert api.wire_pull_selectable_face_render_part(result.geometry, ctl._mesh_selected_face) == key
        assert ctl._mesh_selected_face != ("box_body", "rear")
    assert ctl.controller.committed_snapshot() == saved
