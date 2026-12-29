from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_joint import AssemblyJoint,AssemblyJointRelation,AssemblyJointSource
from ae_engine.contracts import FoldProfileSegment
from ae_engine.sheetmetal_feature_core import CircleFeature,FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import read_project,write_project,PROJECT_SCHEMA
from tests.test_issue3508_wire_pull_part_fold_inputs import _operator_rows


def test_fold_check_source_roundtrip_withdraw_and_export_gate(tmp_path):
    spec=WirePullBoxSpec(637,411,223,3)
    hole=CircleFeature(4,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(400,260))
    mark=replace(hole,layer='MARKING',diameter=2,offset=Vec2(460,280))
    proposal=api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,mark)),))
    base=api.build_wire_pull_project_snapshot(spec,proposal);before=deepcopy(base)
    joint=AssemblyJoint('check-cover-left','check-cover','box_body','inner','left',
        AssemblyJointRelation.OVERLAY,source=AssemblyJointSource.USER_ADDED,direction='-X')
    profile=(FoldProfileSegment(20,-90,phase6_key='fold'),FoldProfileSegment(180,None,core='core',phase6_key='core'))
    args=dict(host_identity=('box_body','left'),host_edge='u_min',fold_axis='X',profile=profile,span=100,thickness=4,joint=joint)
    preview=api.resolve_wire_pull_left_u_min_folded_cover_check(base,**args)
    assert base==before and not preview.manufacturing_verified
    candidate=api.confirm_wire_pull_folded_cover_check_source(base,**args)
    assert base==before and candidate['wire_pull_standard']['version']==8
    path=write_project(tmp_path/'fold.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    raw=path.read_bytes(); opened=read_project(path)['snapshot'];assert opened==candidate
    replay=api.replay_wire_pull_folded_cover_check_source(opened)
    assert replay==preview and not replay.manufacturing_verified
    assert 'cover_triangles' not in str(candidate['wire_pull_standard']['folded_cover_check'])
    withdrawn=api.withdraw_wire_pull_folded_cover_check_source(opened)
    assert withdrawn==base
    withdrawn_path=write_project(tmp_path/'withdrawn.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':withdrawn})
    assert read_project(withdrawn_path)['snapshot']==base
    for change in ('wrong_edge','wrong_axis','wrong_joint','wrong_base','wrong_face'):
        tampered=deepcopy(opened); row=tampered['wire_pull_standard']['folded_cover_check']
        if change=='wrong_edge':row['host_edge']='v_max'
        if change=='wrong_axis':row['fold_axis']='Y'
        if change=='wrong_joint':row['joint']['target_region']='right'
        if change=='wrong_base':tampered['wire_pull_standard']['spec']['width']+=1
        if change=='wrong_face':row['face_witness']['edge_world'][0][0]+=1
        with pytest.raises(ValueError): write_project(path,{'schema':PROJECT_SCHEMA,'snapshot':tampered})
        assert path.read_bytes()==raw
    old=tmp_path/'output';old.mkdir()
    receipt=api.inspect_wire_pull_saved_export(withdrawn_path)
    api.save_wire_pull_saved_project_dxf(withdrawn_path,old,expected_source_sha256=receipt.source_sha256)
    def fingerprint(): return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in old.iterdir()}
    before_files=fingerprint()
    assert before_files
    with pytest.raises(ValueError,match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(path)
    with pytest.raises(ValueError,match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=opened))
    with pytest.raises(ValueError,match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(path,old,expected_source_sha256=sha256(raw).hexdigest(),overwrite=True)
    assert fingerprint()==before_files


def test_folded_cover_spans_only_the_saved_left_aperture(tmp_path):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    joint = AssemblyJoint(
        'check-cover-left', 'check-cover', 'box_body', 'inner', 'left',
        AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.USER_ADDED, direction='-X')
    profile = (FoldProfileSegment(20, -90, phase6_key='fold'),
               FoldProfileSegment(180, None, core='core', phase6_key='core'))
    inputs = dict(host_identity=('box_body', 'left'), host_edge='u_min', fold_axis='X',
                  profile=profile, span=100, thickness=4, joint=joint)

    def source(bounds):
        proposal = api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec), flat_bounds=bounds)
        return api.build_wire_pull_project_snapshot(spec, proposal)

    base = source((65, 20, 125, 70))
    path = write_project(tmp_path / 'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': base})
    stamp = path.read_bytes(), path.stat().st_mtime_ns
    base = read_project(path)['snapshot']
    checked = api.resolve_wire_pull_left_u_min_folded_cover_check(base, **inputs)
    assert checked.contact_area_mm2 == pytest.approx(15000.)
    candidate = api.confirm_wire_pull_folded_cover_check_source(base, **inputs)
    dest = write_project(tmp_path / 'checked.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': candidate})
    reopened = read_project(dest)['snapshot']
    assert api.replay_wire_pull_folded_cover_check_source(reopened) == checked
    assert api.withdraw_wire_pull_folded_cover_check_source(reopened) == base
    dxf = tmp_path / 'existing.dxf'
    dxf.write_bytes(b'preserve')
    before = dxf.read_bytes(), dxf.stat().st_mtime_ns
    with pytest.raises(ValueError, match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            dest, dxf, expected_source_sha256=sha256(dest.read_bytes()).hexdigest(), overwrite=True)
    with pytest.raises(ValueError, match='OPENING_NOT_COVERED'):
        api.resolve_wire_pull_left_u_min_folded_cover_check(source((65, 70, 125, 130)), **inputs)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == stamp
    assert (dxf.read_bytes(), dxf.stat().st_mtime_ns) == before


def test_saved_folded_cover_detached_fixed_pair_and_rejections(tmp_path):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    mark = CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(160, 80), layer='MARKING')
    proposal = api.set_wire_pull_left_opening(
        api.propose_wire_pull_holes(spec, manual=(('box_body', (mark,)),)),
        flat_bounds=(65, 20, 125, 70))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    v8 = api.confirm_wire_pull_operator_folded_cover_check(
        source, face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
        fold_length=20, core_length=180, span=100, thickness=4)
    path = write_project(tmp_path / 'fold.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': v8})
    raw = path.read_bytes()
    stamp = path.stat().st_mtime_ns
    digest = sha256(raw).hexdigest()

    def call(u, v, *, du=0, identity=('box_body', 'left'), source_sha=digest, diameter=5.3):
        return api.propose_wire_pull_left_folded_cover_fixed_pair_check(
            path, expected_source_sha256=source_sha, identity=identity, group_id='authored-test',
            host_feature=CircleFeature(diameter, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(u, v)),
            cover_feature=api.build_wire_pull_left_pair_cover_slot_feature(
                u=u-5+du, v=v, width_mm=9, length_mm=13, rotation_deg=0))

    candidate = call(145, 80)
    assert candidate.source_sha256 == digest
    assert candidate.centers_world[0] == candidate.centers_world[1] == (-318.5,-125.5,-14.5)
    assert candidate.warning == 'WIRE_PULL_FOLDED_COVER_PAIR_CHECK_ONLY'
    from shapely.geometry import Point
    assert not candidate.body.render_data.material.covers(Point(145, 80))
    assert not candidate.cover_render.material.covers(Point(140, 80))
    assert candidate.cover_render.fold_guides[0].position == 20
    _, view, _ = api.project_wire_pull_folded_cover_check_view(v8)
    assert tuple(x.part_key for x in candidate.geometry.parts) == tuple(x.part_key for x in view.geometry.parts)
    assert candidate.geometry.joints == view.geometry.joints
    placed_cover = candidate.geometry.part('left-folded-cover')
    assert placed_cover.render_data is candidate.cover_render
    assert placed_cover.formed_world_triangles == candidate.cover_world_triangles
    placed_body = candidate.geometry.part('box_body')
    assert placed_body.render_data is candidate.body.render_data
    assert placed_body.formed_world_triangles == candidate.body.world_triangles
    for name in ('head','tail','lid'):
        assert candidate.geometry.part(name) == view.geometry.part(name)
    for coords, kw, why in (
            ((95,45), {}, 'MATERIAL_OR_MARKING_CONFLICT'),
            ((145,115), {}, 'CONTACT_INSUFFICIENT'),
            ((160,80), {}, 'MATERIAL_OR_MARKING_CONFLICT'),
            ((27,80), {}, 'MATERIAL_OR_MARKING_CONFLICT'),
            ((145,80), {'du':1}, 'NOT_COAXIAL'),
            ((145,80), {'identity':('box_body','right')}, 'SOURCE_REQUIRED'),
            ((145,80), {'diameter':6}, 'FEATURES_REQUIRED'),
            ((145,80), {'source_sha':'0'*64}, 'SOURCE_CHANGED')):
        with pytest.raises(ValueError, match=why):
            call(*coords, **kw)
    with pytest.raises(ValueError, match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(path)
    assert path.read_bytes() == raw and path.stat().st_mtime_ns == stamp


def test_saved_v8_width_replay_and_refusal(tmp_path):
    spec=WirePullBoxSpec(710,411,223,4)
    drill=CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400,260))
    mark=replace(drill,layer="MARKING",diameter=2,offset=Vec2(460,280))
    raw=api.propose_wire_pull_holes(spec,manual=(("box_body",(drill,mark)),))
    base=api.build_wire_pull_project_snapshot(spec,api.set_wire_pull_left_opening(raw,flat_bounds=(65,20,125,70)))
    v8=api.confirm_wire_pull_operator_folded_cover_check(base,face="left",edge="u_min",axis="X",angle=-90,relation="OVERLAY",fold_length=27,core_length=180,span=100,thickness=5)
    def save(name,snapshot):
        return write_project(tmp_path/(name+".p6fold"),{"schema":PROJECT_SCHEMA,"snapshot":snapshot})
    def stamp(path): return sha256(path.read_bytes()).hexdigest(),path.stat().st_mtime_ns
    source=save("old-check",v8)
    raw_source=save("original",base)
    old_dir=tmp_path/"prior"; old_dir.mkdir()
    api.save_wire_pull_saved_project_dxf(raw_source,old_dir,expected_source_sha256=stamp(raw_source)[0])
    old_dxf=next(iter(old_dir.glob("*.dxf")))
    preserved=(source,raw_source,*sorted(old_dir.glob("*.dxf")))
    stamps=tuple(map(stamp,preserved))
    loaded=read_project(source)["snapshot"]
    old=deepcopy(loaded)
    old_geometry=api.replay_wire_pull_folded_cover_check_source(loaded)
    endcap=api.resolve_standard_cabinet_topology(spec).part("tail").x_profile
    rows=list(_operator_rows(endcap,spec.thickness))
    core=next(i for i,row in enumerate(endcap) if row.phase6_key=="endcap_w_core")
    rows[core]["len"]=str(int(rows[core]["len"])+20)
    revised=api.edit_wire_pull_part_fold_source(loaded,"tail","X",rows)
    assert api.resize_wire_pull_folded_cover_check_width(loaded,width=730)==revised
    assert api.resize_wire_pull_folded_cover_check_width(loaded,width=710)==loaded
    with pytest.raises(ValueError,match="DIMENSION_INVALID"):
        api.resize_wire_pull_folded_cover_check_width(loaded,width=float("nan"))
    out=save("new-check",revised)
    assert read_project(out)["snapshot"]==revised
    rbase=api.withdraw_wire_pull_folded_cover_check_source(revised)
    before,bounds=api.project_wire_pull_opening_controls(base)
    after,after_bounds=api.project_wire_pull_opening_controls(rbase)
    assert after.spec==replace(before.spec,width=730)
    assert after.manual==before.manual and after_bounds==bounds
    r=api.replay_wire_pull_folded_cover_check_source(revised)
    assert old_geometry.joint==r.joint and old_geometry.edge_world!=r.edge_world
    assert r.contact_area_mm2==pytest.approx(old_geometry.contact_area_mm2)
    assert not r.manufacturing_verified and revised["wire_pull_standard"]["version"]==8
    with pytest.raises(ValueError,match="CHECK_ONLY"):
        api.save_wire_pull_saved_project_composed_dxf(out,old_dxf,expected_source_sha256=stamp(out)[0],overwrite=True)
    for changed in ((65,20,125,60),(65,70,125,130)):
        with pytest.raises(ValueError,match="WIRE_PULL_FOLD_CHECK_OPENING_EDIT_REQUIRED"):
            api.edit_wire_pull_part_fold_source(loaded,"tail","X",rows,opening_bounds=(None,None,changed))
    assert api.edit_wire_pull_part_fold_source(loaded,"tail","X",rows,opening_bounds=bounds)==revised
    wrong_rows=list(_operator_rows(endcap,spec.thickness))
    wrong_rows[0]["len"]=str(int(wrong_rows[0]["len"])+5)
    with pytest.raises(ValueError,match="WIRE_PULL_FOLD_CHECK_WIDTH_EDIT_REQUIRED"):
        api.edit_wire_pull_part_fold_source(loaded,"tail","X",wrong_rows)
    tampered=deepcopy(loaded)
    tampered["wire_pull_standard"]["folded_cover_check"]["face_witness"]["edge_world"][0][0]+=1
    with pytest.raises(ValueError,match="WIRE_PULL_FOLD_CHECK_FACE_CHANGED"):
        api.edit_wire_pull_part_fold_source(tampered,"tail","X",rows)
    assert loaded==old and tuple(map(stamp,preserved))==stamps
