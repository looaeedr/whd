"""Default opening margins come from the physical source FW, not a UI constant."""
from dataclasses import replace
from hashlib import sha256
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


@pytest.mark.parametrize('material,fw', [(18,21), (31,34)])
def test_left_default_uses_actual_formed_fw_and_preserves_saved_opening(tmp_path, material, fw):
    spec=WirePullBoxSpec(637,411,223,3,left_return_material_mm=material,right_return_material_mm=material)
    proposal=api.propose_wire_pull_holes(spec)
    snapshot=api.build_wire_pull_project_snapshot(spec,proposal)
    topology=api.resolve_standard_cabinet_topology(spec)
    face=next(f for f in topology.part('box_body').mounting_faces if f.face_id=='left')
    u0,v0,u1,v1=face.flat_bounds
    bounds=api.project_wire_pull_default_opening_bounds(snapshot,identity=('box_body','left'))
    assert bounds == pytest.approx((u0+fw,v0+fw,u1-fw,v1-fw))
    edited=api.set_wire_pull_left_opening(proposal,flat_bounds=bounds)
    saved=api.build_wire_pull_project_snapshot(spec,edited)
    path=write_project(tmp_path/'opening.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':saved})
    original=path.read_bytes();opened=read_project(path)['snapshot']
    assert api.project_wire_pull_default_opening_bounds(opened,identity=('box_body','left')) == pytest.approx(bounds)
    assert path.read_bytes()==original
    with pytest.raises(ValueError,match='FACE_UNSUPPORTED'):
        api.project_wire_pull_default_opening_bounds(snapshot,identity=('box_body','not-a-face'))


def test_narrow_face_and_cover_thickness_source(tmp_path):
    spec=WirePullBoxSpec(637,411,76,3,left_return_material_mm=31,right_return_material_mm=31)
    snapshot=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    with pytest.raises(ValueError):
        api.project_wire_pull_default_opening_bounds(snapshot,identity=('box_body','left'))
    normal=replace(spec,depth=223)
    base=api.build_wire_pull_project_snapshot(normal,api.propose_wire_pull_holes(normal))
    default=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=None)
    assert api.restore_wire_pull_project_snapshot(default)[0].spec.left_flat_cover_thickness_mm==3
    explicit=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'cover.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':explicit})
    raw=path.read_bytes();opened=read_project(path)['snapshot']
    assert api.restore_wire_pull_project_snapshot(opened)[0].spec.left_flat_cover_thickness_mm==4
    assert api.edit_wire_pull_left_flat_cover_source(opened,enabled=True,cover_thickness_mm=None)==opened
    assert path.read_bytes()==raw
    proposal=api.set_wire_pull_left_opening(api.propose_wire_pull_holes(normal),flat_bounds=(45,270,105,320))
    with_opening=api.build_wire_pull_project_snapshot(normal,proposal)
    covered=api.edit_wire_pull_left_flat_cover_source(with_opening,enabled=True,cover_thickness_mm=4)
    assert api.project_wire_pull_default_opening_bounds(covered,identity=('box_body','left'))==(45,270,105,320)
    with pytest.raises(ValueError,match='SOURCE_UNSUPPORTED'):
        api.project_wire_pull_default_opening_bounds(covered,identity=('box_body','right'))


@pytest.mark.parametrize('identity', [('box_body','left'),('box_body','right'),('box_body','rear'),('head','outer'),('tail','outer')])
def test_each_supported_face_uses_actual_mount_face(identity):
    spec=WirePullBoxSpec(637,411,223,3,left_return_material_mm=18,right_return_material_mm=18)
    options=replace(api.wire_pull_default_hole_options(),fixed=False,seal=False,anchor=False)
    snapshot=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec,options))
    face=next(f for f in api.resolve_standard_cabinet_topology(spec).part(identity[0]).mounting_faces if f.face_id==identity[1])
    u0,v0,u1,v1=face.flat_bounds
    assert api.project_wire_pull_default_opening_bounds(snapshot,identity=identity)==pytest.approx((u0+21,v0+21,u1-21,v1-21))


def test_default_rejects_existing_marking_conflict():
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    spec=WirePullBoxSpec(637,411,223,3,left_return_material_mm=18,right_return_material_mm=18)
    anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE
    mark=CircleFeature(8,anchor,Vec2(39,100),layer='MARKING')
    proposal=api.propose_wire_pull_holes(spec,manual=(('box_body',(mark,)),))
    snapshot=api.build_wire_pull_project_snapshot(spec,proposal)
    with pytest.raises(ValueError,match='WIRE_PULL_LEFT_OPENING_MATERIAL_CONFLICT'):
        api.project_wire_pull_default_opening_bounds(snapshot,identity=('box_body','left'))


def test_rear_default_rejects_existing_anchor_conflict():
    spec=WirePullBoxSpec(637,411,223,3,left_return_material_mm=18,right_return_material_mm=18)
    snapshot=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    with pytest.raises(ValueError,match='WIRE_PULL_HOLE_CONFLICT'):
        api.project_wire_pull_default_opening_bounds(snapshot,identity=('box_body','rear'))


def test_unequal_front_returns_remain_rejected_by_existing_owner():
    spec=WirePullBoxSpec(637,411,223,3,left_return_material_mm=18,right_return_material_mm=31)
    with pytest.raises(ValueError,match='WIRE_PULL_ENDCAP_FRONT_FOLD_SOURCE_AMBIGUOUS'):
        api.propose_wire_pull_holes(spec)


@pytest.mark.requires_tk_display
def test_main_uses_fw_on_untouched_uv_fields_and_new_flat_cover_uses_body_th(tmp_path, monkeypatch):
    import sys
    from os import environ
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import gui

    if sys.platform.startswith("linux") and not environ.get("DISPLAY"):
        pytest.skip("requires native Tk")
    spec = WirePullBoxSpec(637, 411, 223, 3, left_return_material_mm=31,
                           right_return_material_mm=31)
    options = replace(api.wire_pull_default_hole_options(), fixed=False, seal=False, anchor=False)
    orig = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec, options))
    path = write_project(tmp_path / "source.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": orig})
    before = path.read_bytes()
    errors = []
    root = tk.Tk()
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(path))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.geometry("1280x800+0+0")
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        designer.parameter_lock_button.invoke()
        root.update()
        assert controls.frame.winfo_viewable()
        assert all(not w.winfo_manager() for w in controls._opening_override_widgets)
        assert not controls.left_cover_thickness_entry.winfo_manager()
        controls.fields["height"].set("431")
        labels = tuple(controls._mesh_face_selector["values"])
        controls._mesh_face_selector.current(labels.index("左側"))
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        assert controls._mesh_selected_face == ("box_body", "left")
        assert controls.left_opening_enabled.get()
        assert not any(v.get().strip() for v in controls.left_opening_fields.values())
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        assert host.project_controller.committed_snapshot() == orig
        assert path.read_bytes() == before
        assert controls.confirm_button.invoke()
        root.update()
        opened = host.project_controller.committed_snapshot()
        proposal, bounds = api.project_wire_pull_opening_controls(opened)
        assert proposal.spec.height == 431.0
        face = next(f for f in api.resolve_standard_cabinet_topology(proposal.spec)
                    .part("box_body").mounting_faces if f.face_id == "left")
        u0,v0,u1,v1 = face.flat_bounds
        assert bounds[2] == pytest.approx((u0+34,v0+34,u1-34,v1-34))
        controls.left_cover_enabled.set(True)
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        assert controls.confirm_button.invoke()
        root.update()
        final = host.project_controller.committed_snapshot()
        saved = tmp_path/"fw-and-cover.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(saved))
        designer.project_file_menu.invoke(2)
        root.update()
        replay = read_project(saved)["snapshot"]
        assert replay == final
        proposal, bounds = api.project_wire_pull_opening_controls(replay)
        assert proposal.spec.left_flat_cover_thickness_mm == spec.thickness
        assert bounds[2] == pytest.approx((u0+34,v0+34,u1-34,v1-34))
        assert path.read_bytes() == before and not errors
    finally:
        root.destroy()
