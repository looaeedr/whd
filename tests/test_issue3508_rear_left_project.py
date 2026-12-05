from copy import deepcopy
from pathlib import Path
import pytest
from phase6_project_file import PROJECT_SCHEMA,read_project,write_project
from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_project import _restore_project

V3=Path(__file__).parent/'fixtures'/'issue3508_wire_pull_rear_fixed_pairs_v3.p6fold'
V2=Path(__file__).parent/'fixtures'/'issue3508_wire_pull_rear_4mm.p6fold'


def test_real_v3_rear_pairs_left_project_roundtrip_and_withdraw(tmp_path):
    raw=V3.read_bytes();source=read_project(V3)['snapshot']
    p,_,base,fixed=_restore_project(source,return_fixed_holes=True)
    before=tuple((m.group_id,m.part_key,m.face_id,m.world) for m in fixed.members)
    candidate=api.edit_wire_pull_left_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    assert V3.read_bytes()==raw and source['wire_pull_standard']['version']==3
    assert candidate['wire_pull_standard']['version']==7
    path=write_project(tmp_path/'rear-left.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    reopened=read_project(path)['snapshot'];assert reopened==candidate
    p2,renders,physical,fixed2=_restore_project(reopened,return_fixed_holes=True)
    assert tuple((m.group_id,m.part_key,m.face_id,m.world) for m in fixed2.members)==before
    assert candidate['wire_pull_standard']['identity']['holes']==source['wire_pull_standard']['identity']['holes']
    assert candidate['wire_pull_standard']['manual']==source['wire_pull_standard']['manual']
    assert tuple(k for k,_ in renders)==('box_body','head','tail','lid','rear_flat_cover','left_flat_cover')
    for part in base.parts:
        assert physical.part(part.part_key)==part
    assert physical.joints[:-1]==base.joints
    joint=physical.joints[-1]
    assert (joint.joint_id,joint.subject_part,joint.target_part,joint.target_region,joint.direction)==(
        'left_flat_cover:left','left_flat_cover','box_body','left','-X')
    assert api.edit_wire_pull_left_flat_cover_source(reopened,enabled=False)==source
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker is None
    broken=deepcopy(reopened);broken['wire_pull_standard']['rear_fixed_holes']['joint_id']='wrong'
    with pytest.raises(ValueError): api.edit_wire_pull_left_flat_cover_source(broken,enabled=False)
    with pytest.raises(ValueError,match='WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED'):
        api.edit_wire_pull_left_flat_cover_source(read_project(V2)['snapshot'],enabled=True,cover_thickness_mm=4)


def test_real_v3_unmatched_manual_source_or_fake_gap_rejects(monkeypatch):
    from shapely.geometry import Point, Polygon
    from ae_engine.cabinet_types import wire_pull_project as project
    source=read_project(V3)['snapshot']
    original_gap=project._verified_manual_side_circle_gaps
    monkeypatch.setattr(project,'_verified_manual_side_circle_gaps',lambda *args: Polygon())
    with pytest.raises(ValueError,match='WIRE_PULL_SIDE_COVER_CONTACT_AREA_REQUIRED'):
        api.edit_wire_pull_left_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    monkeypatch.setattr(project,'_verified_manual_side_circle_gaps',original_gap)
    read_skins=project._side_flat_cover_contact_skins
    def fake_skin(*args):
        host,inner=read_skins(*args)
        return host.difference(Point(-30,20).buffer(1)),inner
    monkeypatch.setattr(project,'_side_flat_cover_contact_skins',fake_skin)
    with pytest.raises(ValueError,match='WIRE_PULL_SIDE_COVER_CONTACT_AREA_REQUIRED'):
        api.edit_wire_pull_left_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
