"""Independent left covers: explicit ordinary fixed-pair CHECK transaction."""
from copy import deepcopy
from hashlib import sha256

import pytest
from ae_engine import manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.cabinet_types.wire_pull_saved_export import _volume
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from test_issue3509_wire_pull_split_openings import _source, OPENINGS

HOST = ('box_body', 'left')
NARROW = (('slice-a', (37,258,79.5,332),1), ('slice-b',(80.5,258,114,332),4))
WIDE_OPENINGS = (('slice-a',(48,270,80,320)), ('slice-b',(119,270,150,320)))
WIDE = (('slice-a',(30,248,99,342),1), ('slice-b',(100,248,169,342),4))
A = (40,258,89,332)
B = (110,258,159,332)


@pytest.fixture
def original():
    spec, proposal, _, _ = _source()
    return api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(proposal, openings=OPENINGS))


def _covers(base, placements):
    return api.confirm_wire_pull_left_independent_covers_check_source(base, expected_snapshot=deepcopy(base), identity=HOST, placements=placements)


def _confirm(snapshot, key, corners, **kwargs):
    return api.confirm_wire_pull_left_independent_cover_fixed_pairs_check_source(snapshot,
        expected_snapshot=kwargs.pop('expected_snapshot', deepcopy(snapshot)),
        identity=kwargs.pop('identity', HOST), opening_id=key,
        corner_centers_uv=corners, first_rotation_deg=kwargs.pop('first_rotation_deg', 0), **kwargs)


def _parts(snapshot):
    return {p.part_key:p for p in api.project_wire_pull_left_independent_covers_check(snapshot).geometry.parts}


def test_fixed_pairs_save_reopen_withdraw_and_writer(tmp_path, original):
    base = api.edit_wire_pull_left_split_openings_source(original, identity=HOST, openings=WIDE_OPENINGS, expected_snapshot=original)
    old = _covers(base, WIDE)
    old_parts = _parts(old)
    one = _confirm(old, 'slice-a', A)
    both = _confirm(one, 'slice-b', B)
    assert old == _covers(base, WIDE)
    path = tmp_path/'pairs.p6fold'
    write_project(path, {'schema':PROJECT_SCHEMA,'snapshot':both})
    raw = path.read_bytes()
    reopened = read_project(path)['snapshot']
    assert reopened == both
    check = api.project_wire_pull_left_independent_covers_check(reopened)
    dedicated = api.project_wire_pull_left_independent_covers_workspace(reopened)[1]
    common = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=reopened))
    assert common == dedicated
    assert common.diagnostics.warnings == ('WIRE_PULL_LEFT_INDEPENDENT_COVERS_SAVED_EXPORT_REQUIRES_VALIDATION',)
    assert any(type(item).__name__ == '_SelectionSource' for item in common.geometry.diagnostics)
    with pytest.raises(ValueError, match='WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=old))
    float_source = deepcopy(reopened)
    float_source['wire_pull_standard']['version'] = 14.0
    with pytest.raises(ValueError, match='WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=float_source))
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from ae_engine.cabinet_types.wire_pull_independent_cover_project import RECORD
    bad = deepcopy(reopened)
    record = bad['wire_pull_standard'][RECORD]
    record['placements'][0][0] = 'missing'
    record['record_sha256'] = _digest({k: v for k, v in record.items() if k != 'record_sha256'})
    with pytest.raises(ValueError, match='OPENING_IDS_CHANGED'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=bad))
    assert check.opening_ids == ('slice-a','slice-b') and check.clearance_mm == 1
    assert check.geometry.joints == api.project_wire_pull_left_independent_covers_check(old).geometry.joints
    assert len(check.fixed_pairs) == 8
    assert HOST in api.wire_pull_selectable_face_ids(check.geometry)
    assert api.pick_wire_pull_selectable_face(check.geometry, (-1000.,0.,-30.), (1.,0.,0.)) == HOST
    assert api.wire_pull_selectable_face_render_part(check.geometry, HOST) == 'box_body'
    assert api.wire_pull_body_outer_face_triangle_indices(check.geometry, HOST)
    old_check=api.project_wire_pull_left_independent_covers_check(old)
    assert all(a>b>0 for a,b in zip(old_check.contact_areas_mm2,check.contact_areas_mm2))
    for key in check.opening_ids:
        pairs = [p for p in check.fixed_pairs if p.opening_id == key]
        assert [p.rotation_deg for p in pairs] == [0,90,0,90]
        assert all(p.host_world[1:] == pytest.approx(p.cover_world[1:]) for p in pairs)
    parts = _parts(reopened)
    for key, count, t in (('box_body',8,3),('left_independent_cover:slice-a',4,1),('left_independent_cover:slice-b',4,4)):
        before, after = old_parts[key], parts[key]
        a,b = before.render_data.material,after.render_data.material
        assert a.covers(b) and len(b.interiors) == len(a.interiors)+count
        assert diagnose_world_mesh_triangle_edge_incidence(after.formed_world_triangles).edges_manifold_closed
        assert _volume(before.formed_world_triangles)-_volume(after.formed_world_triangles) == pytest.approx((a.area-b.area)*t,abs=1e-6)
        assert before.mounting_faces == after.mounting_faces
        assert all(p in after.render_data.scene.primitives for p in before.render_data.scene.primitives)
        assert tuple(p for p in before.render_data.scene.primitives if p.layer!='CUTTING') == tuple(p for p in after.render_data.scene.primitives if p.layer!='CUTTING')
    for key in ('head','tail','lid'):
        assert parts[key] == old_parts[key]
    # Generate actual old formal outputs on a separate unsplit source, not a sentinel.
    legacy=api.edit_wire_pull_left_split_openings_source(original,identity=HOST,openings=(),expected_snapshot=original)
    legacy_path=tmp_path/'legacy.p6fold'; write_project(legacy_path,{'schema':PROJECT_SCHEMA,'snapshot':legacy})
    output=tmp_path/'formal'
    api.save_wire_pull_saved_project_dxf(legacy_path,output,expected_source_sha256=sha256(legacy_path.read_bytes()).hexdigest())
    witness={p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in output.iterdir()}
    assert len(witness)==4
    for name, incomplete in (('old', old), ('one', one)):
        incomplete_path = tmp_path/(name+'.p6fold')
        write_project(incomplete_path, {'schema':PROJECT_SCHEMA,'snapshot':incomplete})
        with pytest.raises(ValueError,match='WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'):
            api.save_wire_pull_saved_project_dxf(incomplete_path, output, overwrite=True,
                expected_source_sha256=sha256(incomplete_path.read_bytes()).hexdigest())
    receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=reopened)
    assert receipt.manufacturing_blocker is None
    assert receipt.part_keys == tuple(parts)
    result = api.save_wire_pull_saved_project_dxf(path, tmp_path/'independent',
        expected_source_sha256=receipt.source_sha256)
    _verify_dxf_rows(result, check)
    assert {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in output.iterdir()}==witness
    assert path.read_bytes()==raw
    remaining=api.withdraw_wire_pull_left_independent_cover_check_source(reopened, expected_snapshot=reopened, opening_id='slice-a')
    remaining_path=tmp_path/'remaining.p6fold'
    write_project(remaining_path,{'schema':PROJECT_SCHEMA,'snapshot':remaining})
    remaining=read_project(remaining_path)['snapshot']
    rparts=_parts(remaining)
    assert rparts['left_independent_cover:slice-b']==parts['left_independent_cover:slice-b']
    assert 'left_independent_cover:slice-a' not in rparts
    assert len(rparts['box_body'].render_data.material.interiors)==len(old_parts['box_body'].render_data.material.interiors)+4
    assert api.withdraw_wire_pull_left_independent_cover_check_source(remaining,expected_snapshot=remaining,opening_id='slice-b')==base
    assert len(api.project_wire_pull_left_split_openings(base))==2
    with pytest.raises(ValueError,match='WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(remaining_path,output,overwrite=True,
            expected_source_sha256=sha256(remaining_path.read_bytes()).hexdigest())
    assert {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in output.iterdir()}==witness


def test_fixed_pair_rejects_narrow_wrong_opening_stale_and_conflicts(tmp_path, original):
    narrow=_covers(original,NARROW)
    with pytest.raises(ValueError,match='MATERIAL_OR_MARKING_CONFLICT|CONTACT_INSUFFICIENT'):
        _confirm(narrow,'slice-a',(45,264,71,326))
    base=api.edit_wire_pull_left_split_openings_source(original,identity=HOST,openings=WIDE_OPENINGS,expected_snapshot=original)
    wide=_covers(base,WIDE); pristine=deepcopy(wide)
    with pytest.raises(ValueError,match='MATERIAL_OR_MARKING_CONFLICT|CONTACT_INSUFFICIENT'):
        _confirm(wide,'slice-b',A)
    with pytest.raises(ValueError,match='OPENING_IDS_CHANGED'):
        _confirm(wide,'missing',A)
    with pytest.raises(ValueError,match='FACE_REQUIRED'):
        _confirm(wide,'slice-a',A,identity=('box_body','right'))
    with pytest.raises(ValueError,match='PROJECT_SOURCE_CHANGED'):
        _confirm(wide,'slice-a',A,expected_snapshot=narrow)
    with pytest.raises(ValueError,match='CONFLICT|CONTACT_INSUFFICIENT'):
        _confirm(wide,'slice-a',(40,258,44,332))
    assert wide==pristine
    good=_confirm(wide,'slice-a',A)
    path=tmp_path/'good.p6fold'; write_project(path,{'schema':PROJECT_SCHEMA,'snapshot':good}); raw=path.read_bytes()
    bad=deepcopy(good); bad['wire_pull_standard']['left_independent_cover_check']['ordinary_fixed_pairs'][0][1][0]+=1
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        write_project(path,{'schema':PROJECT_SCHEMA,'snapshot':bad})
    assert path.read_bytes()==raw


@pytest.mark.parametrize('span,divisions', [(600,1),(600.01,2),(1300,2),(1300.01,3),(1900,3),(1900.01,4)])
def test_strict_center_span_tiers(span,divisions):
    from ae_engine.cabinet_types.wire_pull_holes import HoleOptions
    from ae_engine.cabinet_types.wire_pull_independent_cover_fixed_pairs import _perimeter
    points=tuple(_perimeter((10,20,10+span,100),HoleOptions()))
    assert len(points)==2*divisions+2
    assert len(set(points))==len(points)
    assert points[:divisions+1]==tuple((pytest.approx(10+span*i/divisions),20) for i in range(divisions+1))


def _verify_dxf_rows(rows, check):
    import ezdxf
    from pathlib import Path
    from ae_engine.manufacturing_export import safe_dxf_part_stem
    from ae_engine.dxf_acceptance import verify_saved_part_render_data_dxf
    parts = {p.part_key:p for p in check.geometry.parts}
    assert set(rows) == set(parts) and len(rows)==6
    for key, path in rows.items():
        assert Path(path).name == safe_dxf_part_stem(key)+'.dxf'
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors
        result = verify_saved_part_render_data_dxf(parts[key].render_data, path,
                                                  verify_all_marking_circles=True)
        assert result.ok, result.issues
        print(key, Path(path).name, 'DXF reopen PASS', flush=True)


def _anchored_two_sources():
    from dataclasses import replace

    spec, original, _, _ = _source()
    original = api.propose_wire_pull_holes(spec, replace(original.options, anchor=True), manual=original.manual)
    base = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(original, openings=WIDE_OPENINGS))
    zero = _covers(base, WIDE)
    one = _confirm(zero, 'slice-a', A)
    both = _confirm(one, 'slice-b', B, first_rotation_deg=90)
    remaining = api.withdraw_wire_pull_left_independent_cover_check_source(both, expected_snapshot=both, opening_id='slice-a')
    return zero, one, both, remaining


def test_two_cover_default_edit_preserves_saved_pairs_and_check_scope(tmp_path):
    import ezdxf
    from ae_engine.cabinet_types.wire_pull_independent_cover_project import KEY, RECORD
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from gui_modules.project_actions import _source_view_result

    sources = _anchored_two_sources()
    for index, original in enumerate(sources):
        old_path = write_project(tmp_path / f'before-{index}.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': original})
        old = read_project(old_path)['snapshot']
        old_bytes = old_path.read_bytes()
        defaults = dict(old[KEY]['options']['defaults'], anchor_near=110.)
        assert api.supports_wire_pull_hole_defaults_source(old)
        proposal, candidate = api.propose_wire_pull_hole_defaults(
            old, expected_snapshot=old, defaults=defaults, anchor_faces=(('lid','outer'),))
        assert candidate[KEY]['version'] == 14
        assert candidate[KEY]['options']['defaults']['anchor_near'] == 110.
        assert [(m.part_key, m.face_id) for m in proposal.members if m.kind == 'anchor'] == [('lid','outer')]*4
        for key in ('spec','manual','overrides','additions','removed','sizes'):
            assert candidate[KEY][key] == old[KEY][key]
        for key in ('placements','ordinary_fixed_pairs'):
            assert candidate[KEY][RECORD].get(key) == old[KEY][RECORD].get(key)
        new_path = write_project(tmp_path / f'after-{index}.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': candidate})
        assert read_project(new_path)['snapshot'] == candidate
        v0,b0 = _source_view_result(None,old)
        v1,b1 = _source_view_result(None,candidate)
        assert b0 == b1 and v0.geometry.joints == v1.geometry.joints
        assert v0.diagnostics.warnings == v1.diagnostics.warnings
        assert {p.part_key for p in v0.geometry.parts if p.render_data.scene.primitives != v1.geometry.part(p.part_key).render_data.scene.primitives} == {'box_body','lid'}
        if index == 2:
            for path in (old_path,new_path):
                receipt = api.inspect_wire_pull_saved_export(path)
                assert receipt.composed_output and receipt.manufacturing_blocker is None
                output = tmp_path / (path.stem + '.dxf')
                result = api.save_wire_pull_saved_project_composed_dxf(path,output,expected_source_sha256=receipt.source_sha256)
                assert len(result.sheets) == 6
                doc = ezdxf.readfile(output)
                assert doc.units == 4 and not doc.audit().errors
        else:
            output = tmp_path / f'blocked-{index}.dxf'
            with pytest.raises(ValueError, match='CHECK_ONLY'):
                api.save_wire_pull_saved_project_composed_dxf(new_path,output,expected_source_sha256=sha256(new_path.read_bytes()).hexdigest())
            assert not output.exists()
        assert old_path.read_bytes() == old_bytes
    old = sources[2]
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(old,expected_snapshot={},defaults=defaults)
    forged = deepcopy(old)
    row = forged[KEY][RECORD]
    row['base_sha256'] = '0'*64
    row['record_sha256'] = _digest({k:v for k,v in row.items() if k!='record_sha256'})
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(forged,expected_snapshot=forged,defaults=defaults)
