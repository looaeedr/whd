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
    assert api.inspect_wire_pull_saved_export(pair_path).manufacturing_blocker == 'WIRE_PULL_LEFT_PAIR_CHECK_ONLY'
    with pytest.raises(ValueError,match='LEFT_PAIR_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(pair_path,tmp_path,expected_source_sha256=sha256(pair_path.read_bytes()).hexdigest())
    assert (old.read_bytes(),old.stat().st_mtime_ns)==before and path.read_bytes()==raw


def test_saved_v9_standard_slot_uses_replayed_physical_rows_and_preserves_old_dxf(tmp_path, monkeypatch):
    from copy import deepcopy
    from ae_engine import WirePullBoxSpec, manufacturing_export
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from ae_engine.cabinet_types.wire_pull_holes import LEFT_OPENING
    from phase6_project_file import _encode
    import json
    import ezdxf

    anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE
    spec=WirePullBoxSpec(637,411,223,3)
    manual_hole=CircleFeature(4,anchor,Vec2(400,260))
    manual_mark=CircleFeature(2,anchor,Vec2(460,280),layer='MARKING')
    proposal=api.propose_wire_pull_holes(spec,manual=(('box_body',(manual_hole,manual_mark)),))
    proposal=api.set_wire_pull_left_opening(proposal,flat_bounds=(45,270,105,320))
    bare=api.build_wire_pull_project_snapshot(spec,proposal)
    v4=api.edit_wire_pull_left_flat_cover_source(bare,enabled=True,cover_thickness_mm=4)
    v4_path=write_project(tmp_path/'v4.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':v4})
    v4_receipt=api.inspect_wire_pull_saved_export(v4_path,expected_snapshot=v4)

    host=CircleFeature(5.3,anchor,Vec2(142.5,145.5))
    slot=api.build_wire_pull_left_pair_cover_slot_feature(
        u=98.5,v=144.5,width_mm=9,length_mm=13,rotation_deg=0)
    v9=api.confirm_wire_pull_left_fixed_pair_source(v4_path,
        expected_source_sha256=v4_receipt.source_sha256,identity=('box_body','left'),
        group_id='formal:slot',axis=(-1,0,0),host_feature=host,cover_feature=slot)
    v9_path=write_project(tmp_path/'v9.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':v9})
    opened=read_project(v9_path)['snapshot']
    assert opened==v9
    receipt=api.inspect_wire_pull_saved_export(v9_path,expected_snapshot=opened)
    assert receipt.manufacturing_blocker is None
    assert receipt.part_keys==tuple(key for key,_ in api.restore_wire_pull_project_snapshot(opened)[1])
    check=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=opened))
    assert 'WIRE_PULL_LEFT_PAIR_CHECK_ONLY' not in check.diagnostics.warnings
    assert 'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED' not in check.diagnostics.warnings
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.inspect_wire_pull_saved_export(v9_path,expected_snapshot=v4)

    # The old four-piece P1 release remains intact while v9 is staged and
    # verified in a separate destination.
    old_dir=tmp_path/'old-v4-dxf';old_dir.mkdir()
    api.save_wire_pull_saved_project_dxf(v4_path,old_dir,expected_source_sha256=v4_receipt.source_sha256)
    def fingerprint(folder):
        return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
                for p in folder.glob('*.dxf')}
    old=fingerprint(old_dir)
    output=tmp_path/'v9-dxf';output.mkdir()
    result=api.save_wire_pull_saved_project_dxf(v9_path,output,expected_source_sha256=receipt.source_sha256)
    assert set(result)==set(receipt.part_keys)
    reopened_proposal,renders=api.restore_wire_pull_project_snapshot(opened)
    render_by_key=dict(renders)
    assert manual_hole in dict(reopened_proposal.manual)['box_body']
    assert manual_mark in dict(reopened_proposal.manual)['box_body']
    assert any(feature.source_type==LEFT_OPENING
               for features in dict(reopened_proposal.manual).values() for feature in features)
    _,v4_renders=api.restore_wire_pull_project_snapshot(v4)
    original_by_key=dict(v4_renders)
    for key,render in render_by_key.items():
        original=original_by_key[key]
        if key in ('box_body','left_flat_cover'):
            assert render.material.exterior.equals(original.material.exterior)
            assert len(render.material.interiors)==len(original.material.interiors)+1
        else:
            assert render==original
    for key,target in result.items():
        path=Path(target)
        doc=ezdxf.readfile(path)
        assert doc.header['$INSUNITS']==4 and not doc.audit().errors
        assert api.verify_saved_part_render_data_dxf(render_by_key[key],path).ok
        layers={entity.dxf.layer for entity in doc.modelspace()}
        assert 'CUTTING' in layers
        if any(p.layer=='BEND' for p in render_by_key[key].scene.primitives):
            assert 'BEND' in layers
    for key in ('box_body','left_flat_cover'):
        assert any(p.layer=='CUTTING' for p in render_by_key[key].scene.primitives)
    assert any(p.layer=='MARKING' for p in render_by_key['box_body'].scene.primitives)
    assert fingerprint(old_dir)==old

    def assert_old_output_unchanged(project, expected_digest, blocker):
        with pytest.raises(ValueError,match=blocker):
            api.save_wire_pull_saved_project_dxf(project,old_dir,
                expected_source_sha256=expected_digest,overwrite=True)
        assert fingerprint(old_dir)==old

    # Valid but non-spec slot size and a generic circular cover opening both
    # remain CHECK-only and cannot reach staging.
    bad_slot=api.build_wire_pull_left_pair_cover_slot_feature(
        u=98.5,v=144.5,width_mm=8,length_mm=12,rotation_deg=0)
    for label,feature in (
        ('wrong-size',bad_slot),
        ('cover-circle',CircleFeature(5.3,anchor,Vec2(98.5,144.5))),
    ):
        bad_snapshot=api.confirm_wire_pull_left_fixed_pair_source(v4_path,
            expected_source_sha256=v4_receipt.source_sha256,identity=('box_body','left'),
            group_id='formal:'+label,axis=(-1,0,0),host_feature=host,cover_feature=feature)
        bad_path=write_project(tmp_path/(label+'.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':bad_snapshot})
        bad_receipt=api.inspect_wire_pull_saved_export(bad_path)
        blocker=('WIRE_PULL_LEFT_PAIR_CHECK_ONLY' if label=='cover-circle'
                 else 'WIRE_PULL_LEFT_PAIR_FORMAL_SLOT_REQUIRED')
        assert bad_receipt.manufacturing_blocker==blocker
        bad_result=api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=read_project(bad_path)['snapshot']))
        assert blocker in bad_result.diagnostics.warnings
        assert_old_output_unchanged(bad_path,bad_receipt.source_sha256,blocker)

    wrong_joint=deepcopy(v9)
    row=wrong_joint['wire_pull_standard']['left_fixed_pair_check']
    row['joint_id']='right_flat_cover:right'
    row['record_sha256']=_digest({k:value for k,value in row.items() if k!='record_sha256'})
    wrong_joint_path=tmp_path/'wrong-joint.p6fold'
    wrong_joint_path.write_text(json.dumps(_encode({'schema':PROJECT_SCHEMA,'snapshot':wrong_joint}),
                                            ensure_ascii=False,indent=2),encoding='utf-8')
    with pytest.raises(ValueError,match='WIRE_PULL_LEFT_PAIR_JOINT_SOURCE_REQUIRED'):
        api.inspect_wire_pull_saved_export(wrong_joint_path)
    assert_old_output_unchanged(wrong_joint_path,
        sha256(wrong_joint_path.read_bytes()).hexdigest(),'WIRE_PULL_LEFT_PAIR_JOINT_SOURCE_REQUIRED')

    # The existing receipt is tied to exact persisted bytes. A late source
    # change during the atomic move is caught before any old output is replaced.
    original_commit=manufacturing_export._atomic_commit_staged_dxfs
    def late_drift(staged,root,**kwargs):
        v9_path.write_bytes(v9_path.read_bytes()+b'\n')
        return original_commit(staged,root,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(manufacturing_export,'_atomic_commit_staged_dxfs',late_drift)
        with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
            api.save_wire_pull_saved_project_dxf(v9_path,old_dir,
                expected_source_sha256=receipt.source_sha256,overwrite=True)
    assert fingerprint(old_dir)==old


def test_explicit_left_cover_slot_source_horizontal_and_vertical():
    from ae_engine.sheetmetal_feature_surface import _feature_footprint

    inputs = dict(u=98.5, v=144.5, width_mm=9.0, length_mm=13.0)
    make = api.build_wire_pull_left_pair_cover_slot_feature
    horizontal = make(**inputs, rotation_deg=0)
    vertical = make(**inputs, rotation_deg=90)
    assert horizontal.anchor is api.FeatureAnchor.ABSOLUTE_FINISHED_FACE
    assert horizontal.layer == 'CUTTING' and horizontal.source_type is None
    assert horizontal.offset == vertical.offset == api.Vec2(98.5,144.5)
    assert _feature_footprint(horizontal,0.,0.).bounds == pytest.approx((92.,140.,105.,149.))
    assert _feature_footprint(vertical,0.,0.).bounds == pytest.approx((94.,138.,103.,151.))
    for changed in ({'rotation_deg':45}, {'rotation_deg':False}, {'u':float('nan')},
                    {'v':'144.5'}, {'width_mm':13.0}, {'width_mm':True}, {'length_mm':float('inf')}):
        with pytest.raises(ValueError):
            make(**(inputs | {'rotation_deg':0} | changed))


def test_wire_pull_v9_preview_request_preserves_exact_signed_slot_profile():
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from ae_engine.manufacturing_value_thaw import thaw_manufacturing_value

    slot=api.build_wire_pull_left_pair_cover_slot_feature(
        u=98.5,v=144.5,width_mm=9.0,length_mm=13.0,rotation_deg=0,
    )
    row={'cover_feature':slot}
    snapshot={'model':'拉線箱','wire_pull_standard':{
        'version':9,'left_fixed_pair_check':{**row,'record_sha256':_digest(row)},
    }}
    req=api.ManufacturingResolveRequest(input_snapshot=snapshot)
    payload=thaw_manufacturing_value(req.input_snapshot)
    decoded=payload['wire_pull_standard']['left_fixed_pair_check']
    assert decoded.pop('record_sha256')==_digest(decoded)==_digest(row)
    # Prior unsigned DTOs still retain their established numeric normalization.
    point=slot.points[1].x
    legacy=api.ManufacturingResolveRequest(input_snapshot={'sample':point})
    assert legacy.input_snapshot['sample']==round(point,12)


def _left_pair_default_sources(folder):
    from ae_engine import WirePullBoxSpec
    spec = WirePullBoxSpec(637,411,223,3)
    left = api.edit_wire_pull_left_flat_cover_source(
        api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec)),
        enabled=True,cover_thickness_mm=3)
    path=write_project(folder/'left-input.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':left})
    results=[]
    for formal in (True,False):
        host=CircleFeature(5.3,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(142.5,145.5))
        cover=(api.build_wire_pull_left_pair_cover_slot_feature(u=98.5,v=144.5,width_mm=9,length_mm=13,rotation_deg=0)
               if formal else CircleFeature(5.3,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(98.5,144.5)))
        results.append(api.confirm_wire_pull_left_fixed_pair_source(
            path,expected_source_sha256=sha256(path.read_bytes()).hexdigest(),
            identity=('box_body','left'),group_id='kept-fixed',axis=(-1,0,0),
            host_feature=host,cover_feature=cover))
    return left,*results


def test_left_pair_default_edit_preserves_formal_slot_and_circle_check(tmp_path):
    import ezdxf
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from gui_modules.project_actions import _source_view_result

    _, slot, circle = _left_pair_default_sources(tmp_path)
    for index,old in enumerate((slot,circle)):
        path=write_project(tmp_path/f'before-{index}.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':old})
        saved=read_project(path)['snapshot']
        raw=path.read_bytes()
        defaults=dict(saved['wire_pull_standard']['options']['defaults'],anchor_near=110.)
        assert api.supports_wire_pull_hole_defaults_source(saved)
        p,new=api.propose_wire_pull_hole_defaults(saved,expected_snapshot=saved,defaults=defaults,anchor_faces=(('lid','outer'),))
        row=new['wire_pull_standard']
        assert row['version']==9 and row['options']['defaults']['anchor_near']==110.
        assert [(m.part_key,m.face_id) for m in p.members if m.kind=='anchor']==[('lid','outer')]*4
        old_row=saved['wire_pull_standard']
        for key in ('spec','manual','overrides','additions','removed','sizes','left_flat_cover'):
            assert old_row[key]==row[key]
        for key,value in old_row['left_fixed_pair_check'].items():
            if key not in ('base_sha256','record_sha256'):
                assert row['left_fixed_pair_check'][key]==value
        after=write_project(tmp_path/f'after-{index}.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':new})
        assert read_project(after)['snapshot']==new
        v0,b0=_source_view_result(None,saved)
        v1,b1=_source_view_result(None,new)
        assert b0==b1 and v0.geometry.joints==v1.geometry.joints
        assert v0.diagnostics.warnings==v1.diagnostics.warnings
        assert {a.part_key for a in v0.geometry.parts if a.render_data.scene.primitives!=v1.geometry.part(a.part_key).render_data.scene.primitives}=={'box_body','lid'}
        for src in (path,after):
            receipt=api.inspect_wire_pull_saved_export(src)
            if index==0:
                assert receipt.manufacturing_blocker is None
                outputs=api.save_wire_pull_saved_project_dxf(src,tmp_path/src.stem,expected_source_sha256=receipt.source_sha256)
                assert len(outputs)==5
                for file in outputs.values():
                    doc=ezdxf.readfile(file)
                    assert doc.units==4 and not doc.audit().errors
            else:
                assert receipt.manufacturing_blocker=='WIRE_PULL_LEFT_PAIR_CHECK_ONLY'
                with pytest.raises(ValueError,match='CHECK_ONLY'):
                    api.save_wire_pull_saved_project_dxf(src,tmp_path/'blocked',expected_source_sha256=receipt.source_sha256)
                assert not (tmp_path/'blocked').exists()
        assert path.read_bytes()==raw
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(slot,expected_snapshot={},defaults=defaults)
    from copy import deepcopy
    forged=deepcopy(slot)
    row=forged['wire_pull_standard']['left_fixed_pair_check']
    row['world'][0][0]+=1
    row['record_sha256']=_digest({k:v for k,v in row.items() if k!='record_sha256'})
    with pytest.raises(ValueError,match='WORLD_CHANGED'):
        api.propose_wire_pull_hole_defaults(forged,expected_snapshot=forged,defaults=defaults)
