from hashlib import sha256
from pathlib import Path
import ezdxf
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_mixed_formal_source import _rows


def test_mixed_saved_source_qualifies_single_composed_dxf(tmp_path, monkeypatch):
    strip, body = _rows()
    spec = WirePullBoxSpec(637, 411, 223, 3., left_return_material_mm=25.)
    anchor = FeatureAnchor.ABSOLUTE_FINISHED_FACE
    hole = CircleFeature(6, anchor, Vec2(400, 100))
    mark = CircleFeature(2, anchor, Vec2(420, 100), layer='MARKING')
    proposal = api.propose_wire_pull_holes(spec, manual=(('box_body', (hole, mark)),))
    proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=(80.,125.,180.,265.))
    assert not proposal.conflicts
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    save = lambda name, snapshot: Path(write_project(tmp_path/name, {'schema':PROJECT_SCHEMA,'snapshot':snapshot}))
    base_path = save('base.p6fold',base)
    outdir = tmp_path/'old'
    api.save_wire_pull_saved_project_dxf(base_path, outdir, expected_source_sha256=sha256(base_path.read_bytes()).hexdigest())
    old = next(outdir.glob('*.dxf'))
    assert ezdxf.readfile(old).units == 4 and not ezdxf.readfile(old).audit().errors
    original = old.read_bytes(), old.stat().st_mtime_ns
    check, _ = api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base, identity=('box_body','left'), seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=strip)
    check_path=save('check.p6fold',check)
    confirmed=api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(check,expected_snapshot=check,identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    path=save('source.p6fold',confirmed)
    loaded=read_project(path)['snapshot']
    digest=sha256(path.read_bytes()).hexdigest()
    from copy import deepcopy
    from ae_engine.cabinet_types import wire_pull_mixed_strip_manufacturing_project as owner
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    dedicated = api.project_wire_pull_left_mixed_u_strip_manufacturing_workspace(loaded)[1]
    common = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=loaded))
    assert common == dedicated and not common.diagnostics.warnings
    with pytest.raises(ValueError, match='WIRE_PULL_MIXED_U_STRIP_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=check))
    bad = deepcopy(loaded)
    bad['wire_pull_standard']['version'] = 26.0
    with pytest.raises(ValueError, match='WIRE_PULL_MIXED_U_STRIP_MANUFACTURING_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=bad))
    bad = deepcopy(loaded)
    record = bad['wire_pull_standard'][owner.RECORD]
    record['physical_sha256'] = '0' * 64
    record['record_sha256'] = _digest({k: v for k, v in record.items() if k != 'record_sha256'})
    with pytest.raises(ValueError, match='WIRE_PULL_MIXED_FORMAL_PHYSICAL_SOURCE_CHANGED'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=bad))
    real_solve = owner._solve
    replay_calls = []
    def measure(*args, **kwargs):
        replay_calls.append(1)
        return real_solve(*args, **kwargs)
    monkeypatch.setattr(owner, '_solve', measure)
    info=api.inspect_wire_pull_saved_export(path,expected_snapshot=loaded)
    assert len(replay_calls) == 1
    assert owner._SAVED_EXPORT_WITNESS.get() is None
    assert info.composed_output and info.manufacturing_blocker is None
    assert len(info.part_keys)==11 and len(set(info.part_keys))==11
    with pytest.raises(ValueError):
        api.save_wire_pull_saved_project_composed_dxf(check_path,old,expected_source_sha256=sha256(check_path.read_bytes()).hexdigest(),overwrite=True)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_composed_dxf(path,old,expected_source_sha256='0'*64,overwrite=True)
    assert (old.read_bytes(),old.stat().st_mtime_ns)==original
    assert owner._SAVED_EXPORT_WITNESS.get() is None
    replay_calls.clear()
    output=tmp_path/'mixed.dxf'
    result=api.save_wire_pull_saved_project_composed_dxf(path,output,expected_source_sha256=digest)
    # A later writer must re-open and validate the real saved source independently.
    assert len(replay_calls) == 1
    assert owner._SAVED_EXPORT_WITNESS.get() is None
    doc=ezdxf.readfile(output)
    assert doc.units==4 and not doc.audit().errors
    assert {e.dxf.layer.upper() for e in doc.modelspace()} >= {'CUTTING', 'BEND', 'MARKING'}
    assert len(result.sheets)==11
    assert {row.physical_id for row in result.sheets}==set(info.part_keys)
    assert (old.read_bytes(),old.stat().st_mtime_ns)==original


def test_confirmed_source_exceeding_saved_pitch_cannot_replace_old_dxf(tmp_path):
    from dataclasses import replace
    strip, body = _rows()
    spec = WirePullBoxSpec(637,411,223,3.,left_return_material_mm=25.)
    options = api.wire_pull_default_hole_options()
    options = replace(options, defaults=replace(options.defaults, fixed_pitch=50.), fixed=False, seal=False, anchor=False)
    p = api.propose_wire_pull_holes(spec, options)
    p = api.set_wire_pull_left_opening(p, flat_bounds=(80.,125.,180.,265.))
    base = api.build_wire_pull_project_snapshot(spec,p)
    base_path = Path(write_project(tmp_path/'base.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':base}))
    outdir = tmp_path/'old'
    api.save_wire_pull_saved_project_dxf(base_path,outdir,expected_source_sha256=sha256(base_path.read_bytes()).hexdigest())
    old = next(outdir.glob('*.dxf'))
    assert ezdxf.readfile(old).units == 4 and not ezdxf.readfile(old).audit().errors
    original = old.read_bytes(),old.stat().st_mtime_ns
    check,_ = api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=strip)
    confirmed = api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(check,expected_snapshot=check,identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    path = Path(write_project(tmp_path/'over-pitch.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':confirmed}))
    # A validly saved preview may still fail manufacturing pitch qualification.
    with pytest.raises(ValueError, match='WIRE_PULL_MIXED_FORMAL_PITCH_EXCEEDED'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=read_project(path)['snapshot']))
    with pytest.raises(ValueError,match='PITCH_EXCEEDED'):
        api.save_wire_pull_saved_project_composed_dxf(path,old,expected_source_sha256=sha256(path.read_bytes()).hexdigest(),overwrite=True)
    assert (old.read_bytes(),old.stat().st_mtime_ns)==original


def test_saved_mixed_u_defaults_preserve_authored_pairs_and_qualification(tmp_path):
    from copy import deepcopy
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    from tests.test_issue3509_left_mixed_strip_junction import _source
    strip,body=_rows();base=_source()
    args=dict(identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=strip)
    checked,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,**args)
    paired=api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(checked,expected_snapshot=checked,
        identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    path=write_project(tmp_path/'old.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':paired})
    old=path.read_bytes(),path.stat().st_mtime_ns
    source=read_project(path)['snapshot']
    defaults=dict(source['wire_pull_standard']['options']['defaults'],anchor_near=110.)
    faces=(('lid','outer'),)
    proposal,candidate=api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,defaults=defaults,anchor_faces=faces)
    _,edited_base=api.propose_wire_pull_hole_defaults(base,expected_snapshot=base,defaults=defaults,anchor_faces=faces)
    expected_check,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(edited_base,expected_snapshot=edited_base,**args)
    expected=api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(expected_check,expected_snapshot=expected_check,
        identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    assert candidate==expected
    assert api.withdraw_wire_pull_left_mixed_u_strip_manufacturing_configuration(candidate,expected_snapshot=candidate)==edited_base
    old_view=api.project_wire_pull_left_mixed_u_strip_manufacturing_source(source)
    new_view=api.project_wire_pull_left_mixed_u_strip_manufacturing_source(candidate)
    assert new_view.screw_pairs==old_view.screw_pairs and len(new_view.screw_pairs)==16
    assert new_view.cover_seats==old_view.cover_seats
    assert new_view.host_contacts==old_view.host_contacts and new_view.junction_contacts==old_view.junction_contacts
    assert tuple(p.world_triangles for p in (*new_view.strips,*new_view.covers))==tuple(p.world_triangles for p in (*old_view.strips,*old_view.covers))
    assert len([m for m in proposal.members if m.kind=='anchor' and m.part_key=='lid'])==4
    target=write_project(tmp_path/'new.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    assert read_project(target)['snapshot']==candidate
    docs=[]
    for p,name in ((path,'old.dxf'),(target,'new.dxf')):
        receipt=api.inspect_wire_pull_saved_export(p)
        assert receipt.manufacturing_blocker is None and len(receipt.part_keys)==11 and receipt.composed_output
        out=tmp_path/name
        api.save_wire_pull_saved_project_composed_dxf(p,out,expected_source_sha256=receipt.source_sha256)
        doc=ezdxf.readfile(out);assert doc.units==4 and not doc.audit().errors
        docs.append(doc)
    def tags(doc):
        return Counter(repr([(t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)])
            for e in doc.modelspace() if not(e.dxftype()=='CIRCLE' and e.dxf.layer=='CUTTING' and e.dxf.radius==8.))
    assert tags(docs[0])==tags(docs[1])
    checked_path=write_project(tmp_path/'check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':expected_check})
    out=tmp_path/'new.dxf';frozen=out.read_bytes(),out.stat().st_mtime_ns
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(checked_path,out,overwrite=True,
            expected_source_sha256=sha256(checked_path.read_bytes()).hexdigest())
    assert (out.read_bytes(),out.stat().st_mtime_ns)==frozen
    bad=deepcopy(source);bad['wire_pull_standard']['left_mixed_u_strip_manufacturing']['record_sha256']='0'*64
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(bad,expected_snapshot=bad,defaults=defaults)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(source,expected_snapshot=candidate,defaults=defaults)
    # The normal automatic fixed holes conflict with the existing seals at
    # this pitch; the underlying public v1 rejection must also be preserved.
    with pytest.raises(ValueError,match='WIRE_PULL_HOLE_DEFAULTS_CONFLICT:seal:front_left_return:OVERLAP'):
        api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,
            defaults=dict(defaults,fixed_pitch=50.),anchor_faces=faces)
    assert (path.read_bytes(),path.stat().st_mtime_ns)==old

def test_saved_mixed_defaults_cannot_change_existing_pitch_qualification(tmp_path):
    from dataclasses import replace
    strip,body=_rows()
    spec=WirePullBoxSpec(637,411,223,3.,left_return_material_mm=25.)
    # Disable automatic fixed/seal holes as in the existing over-pitch test,
    # so 50 mm reaches the genuine manual pair pitch qualification, not
    # the earlier ordinary-board automatic hole conflict.
    opts=replace(api.wire_pull_default_hole_options(),fixed=False,seal=False)
    p=api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec,opts),
        flat_bounds=(80.,125.,180.,265.))
    base=api.build_wire_pull_project_snapshot(spec,p)
    args=dict(identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=strip)
    checked,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,**args)
    formal=api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
        checked,expected_snapshot=checked,identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    path=write_project(tmp_path/'qualified.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':formal})
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker is None
    defaults=dict(base['wire_pull_standard']['options']['defaults'],fixed_pitch=50.)
    _,edited=api.propose_wire_pull_hole_defaults(base,expected_snapshot=base,defaults=defaults)
    over_check,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(edited,expected_snapshot=edited,**args)
    obstructed=api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
        over_check,expected_snapshot=over_check,identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    over=write_project(tmp_path/'over-pitch.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':obstructed})
    with pytest.raises(ValueError,match='PITCH_EXCEEDED'):
        api.inspect_wire_pull_saved_export(over)
    for source,values in ((formal,defaults),(obstructed,dict(defaults,fixed_pitch=500.))):
        with pytest.raises(ValueError,match='QUALIFICATION_CHANGED'):
            api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,defaults=values)
