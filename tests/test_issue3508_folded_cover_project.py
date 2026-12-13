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
