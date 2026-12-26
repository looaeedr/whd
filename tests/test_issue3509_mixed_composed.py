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
