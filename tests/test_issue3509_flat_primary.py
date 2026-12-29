"""Detached flat primary checked against the real four-cover saved source."""
from copy import deepcopy

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_l_primary_main import _base
from tests.test_issue3509_mixed_formal_source import _rows


def test_saved_flat_primary_checks_same_seats_and_preserves_formal_gate(tmp_path):
    resolve = api.resolve_wire_pull_left_mixed_flat_primary_check
    source = write_project(tmp_path / 'u.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': _base()})
    old = source.read_bytes(), source.stat().st_mtime_ns
    saved = read_project(source)['snapshot']
    _, body = _rows()
    expected = deepcopy(saved)
    original = api.project_wire_pull_left_mixed_u_strip_project_check_view(saved)
    view = resolve(saved, expected_snapshot=expected, identity=('box_body', 'left'),
                   seat_mm=50., body_screw_rows=body)
    primary, *branches = view.strips
    assert view.warning_code == 'WIRE_PULL_MIXED_FLAT_PRIMARY_CHECK_ONLY'
    assert primary.part_key == 'left_mixed_flat_strip_primary'
    assert len(primary.x_profile) == 1 and primary.x_profile[0].angle is None
    assert not primary.render_data.fold_guides and len(primary.render_data.material.interiors) == 4
    assert diagnose_world_mesh_triangle_edge_incidence(primary.world_triangles).edges_manifold_closed
    assert view.span_intervals_uv == original.span_intervals_uv
    assert [p.world_triangles for p in branches] == [p.world_triangles for p in original.strips[1:]]
    assert [c.evidence['overlap_area'] for c in view.junction_contacts] == pytest.approx([100., 100.])
    assert len(view.screw_pairs) == 16
    for p in view.screw_pairs:
        assert p.strip_world[1:] == pytest.approx(p.cover_world[1:])
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        resolve(saved, expected_snapshot={}, identity=('box_body', 'left'), seat_mm=50.)
    with pytest.raises(ValueError, match='FACE_REQUIRED'):
        resolve(saved, expected_snapshot=expected, identity=('box_body', 'right'), seat_mm=50.)
    with pytest.raises(ValueError, match='PLACEMENT_CHANGED'):
        resolve(saved, expected_snapshot=expected, identity=('box_body', 'left'), seat_mm=49.)
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(source)
    assert saved == expected and (source.read_bytes(), source.stat().st_mtime_ns) == old


def test_flat_check_save_replay_and_withdraw_without_admitting_dxf(tmp_path):
    from hashlib import sha256

    parent = _base()
    before = deepcopy(parent)
    checked, view = api.confirm_wire_pull_left_mixed_flat_primary_check(
        parent, expected_snapshot=before, identity=('box_body', 'left'), seat_mm=50.)
    path = write_project(tmp_path / 'flat-check.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': checked})
    source_stamp = path.read_bytes(), path.stat().st_mtime_ns
    opened = read_project(path)['snapshot']
    assert opened == checked and parent == before
    raw = opened['wire_pull_standard']['left_mixed_flat_primary_check']
    assert raw['seat_mm'] == 50. and 'mesh' not in raw and 'scene' not in raw
    replay = api.project_wire_pull_left_mixed_flat_primary_check_view(opened)
    assert [p.world_triangles for p in replay.strips] == [p.world_triangles for p in view.strips]
    assert replay.warning_code == 'WIRE_PULL_MIXED_FLAT_PRIMARY_CHECK_ONLY'
    assert api.withdraw_wire_pull_left_mixed_flat_primary_check(opened, expected_snapshot=opened) == parent

    with pytest.raises(ValueError, match='MIXED_FLAT_PRIMARY_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(path)
    old_dxf = tmp_path / 'existing.dxf'
    old_dxf.write_bytes(b'preserve-this-output')
    dxf_stamp = old_dxf.read_bytes(), old_dxf.stat().st_mtime_ns
    with pytest.raises(ValueError, match='MIXED_FLAT_PRIMARY_CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            path, old_dxf, expected_source_sha256=sha256(source_stamp[0]).hexdigest(), overwrite=True)
    tampered = deepcopy(opened)
    tampered['wire_pull_standard']['left_mixed_flat_primary_check']['seat_mm'] = 49.
    invalid = tmp_path / 'bad.p6fold'
    with pytest.raises(ValueError, match='FLAT_SOURCE_CHANGED'):
        write_project(invalid, {'schema': PROJECT_SCHEMA, 'snapshot': tampered})
    assert not invalid.exists()
    assert (path.read_bytes(), path.stat().st_mtime_ns) == source_stamp
    assert (old_dxf.read_bytes(), old_dxf.stat().st_mtime_ns) == dxf_stamp


def test_flat_formal_replays_exact_pairs_and_exports_one_dxf(tmp_path):
    from hashlib import sha256
    import ezdxf
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest

    confirm = api.confirm_wire_pull_left_mixed_flat_manufacturing_source
    parent = _base()
    checked, _ = api.confirm_wire_pull_left_mixed_flat_primary_check(
        parent, expected_snapshot=parent, identity=('box_body', 'left'), seat_mm=50.)
    check_path = write_project(tmp_path / 'check.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': checked})
    checked = read_project(check_path)['snapshot']
    check_stamp = check_path.read_bytes(), check_path.stat().st_mtime_ns
    _, rows = _rows()
    with pytest.raises(ValueError, match='CONFIRMATION_REQUIRED'):
        confirm(checked, expected_snapshot=checked, body_screw_rows=rows, manufacturing_confirmed=False)
    with pytest.raises(ValueError):
        confirm(checked, expected_snapshot=checked, body_screw_rows=rows[:-1], manufacturing_confirmed=True)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        confirm(checked, expected_snapshot=parent, body_screw_rows=rows, manufacturing_confirmed=True)
    formal = confirm(checked, expected_snapshot=checked, body_screw_rows=rows, manufacturing_confirmed=True)
    path = write_project(tmp_path / 'formal.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': formal})
    opened = read_project(path)['snapshot']
    assert opened == formal
    direct = api.project_wire_pull_left_mixed_flat_manufacturing_workspace(opened)[1]
    common = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=opened))
    assert len(common.geometry.parts) == 11
    assert common.geometry == direct.geometry
    assert common.diagnostics.warnings == direct.diagnostics.warnings == ()
    with pytest.raises(ValueError, match='WIRE_PULL_COMMON_REQUEST_SOURCE_CONFLICT'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(
            input_snapshot=opened, cabinet_model='金庫型'))
    with pytest.raises(ValueError, match='WIRE_PULL_MIXED_FLAT_PRIMARY_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=checked))
    assert api.withdraw_wire_pull_left_mixed_flat_manufacturing_source(formal, expected_snapshot=formal) == checked
    tampered = deepcopy(formal)
    record = tampered['wire_pull_standard']['left_mixed_flat_primary_formal']
    record['body_screw_rows'][0]['strip_id'] = 'wrong'
    record['record_sha256'] = _digest({k: v for k, v in record.items() if k != 'record_sha256'})
    with pytest.raises(ValueError):
        write_project(tmp_path / 'tampered.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': tampered})
    with pytest.raises(ValueError):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=tampered))
    digest = sha256(path.read_bytes()).hexdigest()
    target = tmp_path / 'flat.dxf'
    receipt = api.save_wire_pull_saved_project_composed_dxf(path, target, expected_source_sha256=digest)
    doc = ezdxf.readfile(target)
    assert doc.units == 4 and not doc.audit().errors
    physical_ids = {sheet.physical_id for sheet in receipt.sheets}
    assert len(physical_ids) == 11 and 'left_mixed_flat_strip_primary' in physical_ids
    assert list(tmp_path.glob('*.dxf')) == [target]
    old = target.read_bytes(), target.stat().st_mtime_ns
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            check_path, target, expected_source_sha256=sha256(check_stamp[0]).hexdigest(), overwrite=True)
    calls = []
    def drift():
        calls.append(1)
        if len(calls) == 2:
            path.write_bytes(path.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_composed_dxf(
            path, target, expected_source_sha256=digest, overwrite=True, pre_commit_guard=drift)
    assert len(calls) >= 2 and (target.read_bytes(), target.stat().st_mtime_ns) == old
    assert (check_path.read_bytes(), check_path.stat().st_mtime_ns) == check_stamp
