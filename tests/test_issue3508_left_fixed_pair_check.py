from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.assembly_joint import ResolvedAssemblyGraph
from ae_engine.sheetmetal_feature_core import CircleFeature,ProfileFeature,FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA,read_project,write_project
from tests.test_issue3508_wire_pull_part_fold_inputs import _source


def test_explicit_saved_left_pair_same_axis_and_fail_closed(tmp_path,monkeypatch):
    from ae_engine.cabinet_types import wire_pull_left_pair_check as owner
    base=_source();source=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'left.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source});raw=path.read_bytes()
    assert read_project(path)['snapshot']==source
    receipt=api.inspect_wire_pull_saved_export(path,expected_snapshot=source);out=tmp_path/'out';out.mkdir()
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    def fp():return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}
    old=fp()
    host=CircleFeature(5,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(130.5,105.5))
    cover=ProfileFeature(tuple(Vec2(x,y) for x,y in ((-4,-3),(4,-3),(4,3),(-4,3))),FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(110.5,104.5))
    args=dict(expected_source_sha256=receipt.source_sha256,identity=('box_body','left'),group_id='operator:one',axis=(-1,0,0),host_feature=host,cover_feature=cover)
    result=api.propose_wire_pull_left_flat_cover_fixed_pair_check(path,**args)
    assert result.host_world==pytest.approx((-318.5,-100,0))
    assert result.cover_world==pytest.approx((-322.5,-100,0))
    assert result.warnings==('WIRE_PULL_LEFT_FIXED_PAIR_CHECK_ONLY',)
    for p in ('box_body','left_flat_cover'):
        part=result.geometry.part(p);assert part.formed_world_triangles
    assert path.read_bytes()==raw and fp()==old
    for patch,code in [({'axis':(0,0,1)},'AXIS_OR_FACE_INVALID'),
        ({'cover_feature':replace(cover,offset=Vec2(111.5,104.5))},'NOT_COAXIAL'),
        ({'host_feature':replace(host,offset=Vec2(25,0)), 'cover_feature':replace(cover,offset=Vec2(216,-1))},'MATERIAL_OR_MARKING_CONFLICT'),
        ({'cover_feature':replace(cover,points=tuple(Vec2(p.x+2,p.y) for p in cover.points))},'FEATURE_CENTER_INVALID'),
        ({'expected_source_sha256':'0'*64},'SAVED_SOURCE_CHANGED')]:
        with pytest.raises(ValueError,match=code):
            api.propose_wire_pull_left_flat_cover_fixed_pair_check(path,**(args|patch))
        assert path.read_bytes()==raw and fp()==old
    from shapely.geometry import Point
    real_skins=owner._side_flat_cover_contact_skins
    with monkeypatch.context() as m:
        def missing_contact(*a,**k):
            host_skin,inner=real_skins(*a,**k)
            return host_skin.difference(Point(-100,0).buffer(20)),inner
        m.setattr(owner,'_side_flat_cover_contact_skins',missing_contact)
        with pytest.raises(ValueError,match='CONTACT_INSUFFICIENT'):
            api.propose_wire_pull_left_flat_cover_fixed_pair_check(path,**args)
    assert path.read_bytes()==raw and fp()==old
    real_read=owner._read
    def wrong_joint(*a,**kw):
        digest,p,r,s,physical,fixed=real_read(*a,**kw)
        j=physical.joints[-1]; assert j.target_region=='left'
        graph=ResolvedAssemblyGraph(tuple(part.part_key for part in physical.parts),(*physical.joints[:-1],replace(j,target_region='right')))
        return digest,p,r,s,replace(physical,joint_graph=graph),fixed
    monkeypatch.setattr(owner,'_read',wrong_joint)
    with pytest.raises(ValueError,match='JOINT_SOURCE_REQUIRED'):
        api.propose_wire_pull_left_flat_cover_fixed_pair_check(path,**args)
    assert path.read_bytes()==raw and fp()==old


def test_saved_left_opening_and_marking_reject_pair_collision(tmp_path):
    from ae_engine import WirePullBoxSpec
    spec=WirePullBoxSpec(637,411,223,3)
    anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE
    cover_shape=tuple(Vec2(x,y) for x,y in ((-4,-3),(4,-3),(4,3),(-4,3)))
    mark=CircleFeature(2,anchor,Vec2(130.5,105.5),layer='MARKING')
    marked=api.propose_wire_pull_holes(spec,manual=(('box_body',(mark,)),))
    opening=api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec),flat_bounds=(45,270,105,320))
    for label,proposal,host_xy,cover_xy in (
        ('mark',marked,(130.5,105.5),(110.5,104.5)),
        ('opening',opening,(75,295),(166,294)),
    ):
        base=api.build_wire_pull_project_snapshot(spec,proposal)
        source=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
        path=write_project(tmp_path/(label+'.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':source})
        raw=path.read_bytes();receipt=api.inspect_wire_pull_saved_export(path)
        args=dict(expected_source_sha256=receipt.source_sha256,identity=('box_body','left'),
                  group_id='operator:'+label,axis=(-1,0,0),
                  host_feature=CircleFeature(5,anchor,Vec2(*host_xy)),
                  cover_feature=ProfileFeature(cover_shape,anchor,Vec2(*cover_xy)))
        with pytest.raises(ValueError,match='MATERIAL_OR_MARKING_CONFLICT'):
            api.propose_wire_pull_left_flat_cover_fixed_pair_check(path,**args)
        assert path.read_bytes()==raw and read_project(path)['snapshot']==source


def test_existing_manual_circle_with_left_cover_and_pair(tmp_path, monkeypatch):
    from ae_engine import WirePullBoxSpec
    from ae_engine.cabinet_types import wire_pull_project as owner
    from shapely.geometry import Polygon
    anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE
    hole=CircleFeature(8,anchor,Vec2(132.5,125.5))
    spec=WirePullBoxSpec(637,411,223,3)
    proposal=api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,)),))
    base=api.build_wire_pull_project_snapshot(spec,proposal)
    with monkeypatch.context() as m:
        m.setattr(owner,'_verified_manual_side_circle_gaps',lambda *a,**k: Polygon())
        with pytest.raises(ValueError,match='CONTACT_AREA_REQUIRED'):
            api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
    source=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'manual.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    raw=path.read_bytes()
    assert read_project(path)['snapshot']==source
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker == 'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED'
    out=tmp_path/'existing';out.mkdir(); old=out/'box_body.dxf';old.write_bytes(b'old-dxf')
    before=(old.read_bytes(),old.stat().st_mtime_ns)
    with pytest.raises(ValueError,match='WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED'):
        api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=sha256(raw).hexdigest())
    assert (old.read_bytes(),old.stat().st_mtime_ns)==before and list(out.iterdir())==[old]
    args=dict(expected_source_sha256=sha256(raw).hexdigest(),identity=('box_body','left'),
              group_id='manual-test',axis=(1,0,0),host_feature=CircleFeature(4,anchor,Vec2(132.5,125.5)),
              cover_feature=CircleFeature(5,anchor,Vec2(108.5,124.5)))
    with pytest.raises(ValueError,match='MATERIAL_OR_MARKING_CONFLICT'):
        api.propose_wire_pull_left_flat_cover_fixed_pair_check(path,**args)
    args.update(host_feature=CircleFeature(4,anchor,Vec2(142.5,145.5)),
                cover_feature=CircleFeature(5,anchor,Vec2(98.5,144.5)))
    result=api.propose_wire_pull_left_flat_cover_fixed_pair_check(path,**args)
    assert result.host_world==pytest.approx((-318.5,-60,-12))
    assert result.cover_world==pytest.approx((-322.5,-60,-12))
    with pytest.raises(ValueError,match='AXIS_OR_FACE_INVALID'):
        api.propose_wire_pull_left_flat_cover_fixed_pair_check(path,**(args|{'axis':(True,False,False)}))
    assert path.read_bytes()==raw


def test_project_confirm_reopen_and_selective_withdraw(tmp_path):
    from copy import deepcopy
    from ae_engine import WirePullBoxSpec
    anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE
    spec=WirePullBoxSpec(637,411,223,3)
    hole=CircleFeature(8,anchor,Vec2(132.5,125.5))
    mark=CircleFeature(2,anchor,Vec2(175,200),layer='MARKING')
    proposal=api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,mark)),))
    proposal=api.set_wire_pull_left_opening(proposal,flat_bounds=(45,270,105,320))
    bare=api.build_wire_pull_project_snapshot(spec,proposal)
    base=api.edit_wire_pull_left_flat_cover_source(bare,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    raw=path.read_bytes()
    args=dict(expected_source_sha256=sha256(raw).hexdigest(),identity=('box_body','left'),group_id='operator:pair',axis=(1,0,0),
              host_feature=CircleFeature(4,anchor,Vec2(142.5,145.5)),cover_feature=CircleFeature(5,anchor,Vec2(98.5,144.5)))
    with pytest.raises(ValueError):
        api.confirm_wire_pull_left_fixed_pair_source(path,**(args|{'expected_source_sha256':'0'*64}))
    with pytest.raises(ValueError):
        api.confirm_wire_pull_left_fixed_pair_source(path,**(args|{'identity':('box_body','right')}))
    with pytest.raises(ValueError,match='MATERIAL_OR_MARKING_CONFLICT'):
        api.confirm_wire_pull_left_fixed_pair_source(path,**(args|{
            'host_feature':CircleFeature(4,anchor,Vec2(132.5,125.5)),
            'cover_feature':CircleFeature(5,anchor,Vec2(108.5,124.5))}))
    result=api.confirm_wire_pull_left_fixed_pair_source(path,**args)
    pair_path=write_project(tmp_path/'pair.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':result})
    opened=read_project(pair_path)['snapshot']
    assert opened==result
    proposal,renders=api.restore_wire_pull_project_snapshot(opened)
    assert tuple(k for k,_ in renders)==('box_body','head','tail','lid','left_flat_cover')
    assert api.withdraw_wire_pull_left_fixed_pair_source(opened)==base
    assert api.edit_wire_pull_left_flat_cover_source(opened,enabled=False)==bare
    with pytest.raises(ValueError,match='PROJECT_EDIT_REQUIRED'):
        api.edit_wire_pull_right_flat_cover_source(opened,enabled=True,cover_thickness_mm=4)
    from ae_engine.cabinet_types.wire_pull_manual_hole_editor import open_editor
    with pytest.raises(ValueError,match='PROJECT_EDIT_REQUIRED'):
        open_editor(opened,'box_body')
    changed=deepcopy(opened);changed['wire_pull_standard']['manual'][0][1][0]=CircleFeature(9,anchor,Vec2(132.5,125.5))
    with pytest.raises(ValueError):
        api.withdraw_wire_pull_left_fixed_pair_source(changed)
    changed=deepcopy(opened);changed['wire_pull_standard']['left_fixed_pair_check']['world'][0][1]+=1
    with pytest.raises(ValueError):
        api.withdraw_wire_pull_left_fixed_pair_source(changed)
    changed=deepcopy(opened);changed['wire_pull_standard']['left_fixed_pair_check']['cover_identity'][1]='left'
    with pytest.raises(ValueError):
        api.withdraw_wire_pull_left_fixed_pair_source(changed)
    import ezdxf
    old=tmp_path/'box_body.dxf';document=ezdxf.new();document.units=4;document.saveas(old)
    before=(old.read_bytes(),old.stat().st_mtime_ns)
    with pytest.raises(ValueError,match='LEFT_PAIR_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(pair_path,tmp_path,expected_source_sha256=sha256(pair_path.read_bytes()).hexdigest())
    assert (old.read_bytes(),old.stat().st_mtime_ns)==before and path.read_bytes()==raw
