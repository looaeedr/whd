"""Right shared opening: a saved formal transaction, not a CHECK export bypass."""
from copy import deepcopy
from hashlib import sha256

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from test_issue3509_right_individual_thickness import A, B, ROWS, _v24


def test_individual_right_covers_confirm_save_reopen_and_export_one_dxf(tmp_path):
    original = write_project(
        tmp_path / 'original.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': _v24()})
    original_source = read_project(original)['snapshot']
    original_receipt = api.inspect_wire_pull_saved_export(original, expected_snapshot=original_source)
    prior_output = tmp_path / 'previous.dxf'
    api.save_wire_pull_saved_project_composed_dxf(
        original, prior_output, expected_source_sha256=original_receipt.source_sha256)
    previous = (prior_output.read_bytes(), prior_output.stat().st_mtime_ns)

    checked, _ = api.confirm_wire_pull_right_shared_strip_check_source(
        original_source, expected_snapshot=original_source, identity=('box_body', 'right'),
        seam_u=979., strip_thickness_mm=3., cover_thickness_by_id_mm={A: 2., B: 4.},
        screw_rows=ROWS)
    check_path = write_project(
        tmp_path / 'right-check.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': checked})
    check = read_project(check_path)['snapshot']
    assert check == checked
    check_bytes = check_path.read_bytes()
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            check_path, prior_output, overwrite=True,
            expected_source_sha256=sha256(check_bytes).hexdigest())

    # Explicit fixture values; these are not defaults for a user workpiece.
    bounds = {
        A: {'corner_centers_uv': (900., 30., 960., 380.), 'first_rotation_deg': 0},
        B: {'corner_centers_uv': (1000., 30., 1060., 380.), 'first_rotation_deg': 0},
    }
    additions = tuple(
        dict(row, group_id=f'test-extra-{i}', host_v=240., cover_slot_rotation_deg=angle)
        for i, (row, angle) in enumerate(zip(ROWS, (90, 0)))
    )
    options = dict(expected_snapshot=check, bounds_by_cover=bounds, max_pitch_mm=500.)
    confirm = api.confirm_wire_pull_right_full_pairs_manufacturing_source
    with pytest.raises(ValueError, match='CONFIRMATION_REQUIRED'):
        confirm(check, extra_screw_rows=additions, manufacturing_confirmed=False, **options)
    with pytest.raises(ValueError, match='ONE_EXPLICIT_PAIR_PER_COVER_REQUIRED'):
        confirm(check, extra_screw_rows=additions[:1], manufacturing_confirmed=True, **options)

    formal = confirm(check, extra_screw_rows=additions, manufacturing_confirmed=True, **options)
    assert formal['wire_pull_standard']['version'] == 39
    assert formal['wire_pull_standard']['right_shared_strip_check']['screws'] == list(ROWS)
    formal_path = write_project(
        tmp_path / 'right-formal.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': formal})
    reopened = read_project(formal_path)['snapshot']
    assert reopened == formal
    _, replayed, _ = api.project_wire_pull_right_full_pairs_workspace(reopened)
    common = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=reopened))
    assert common.geometry == replayed.geometry
    assert common.diagnostics.warnings == replayed.diagnostics.warnings == ()
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=check))
    from ae_engine.manufacturing_export import resolved_physical_render_parts
    with pytest.raises(ValueError, match='CABINET_FAMILY_NOT_IMPLEMENTED'):
        resolved_physical_render_parts(common.geometry)
    strip = 'right_shared_opening_u_strip'
    for key, thickness in ((A, 2.), (B, 4.)):
        part = replayed.geometry.part(key)
        assert triangle_bounds(part.formed_world_triangles)[0] == pytest.approx((318.5, 318.5+thickness))
        assert len(part.render_data.material.interiors) == 6
    assert len(replayed.geometry.part(strip).render_data.material.interiors) == 4

    receipt = api.inspect_wire_pull_saved_export(formal_path, expected_snapshot=reopened)
    assert tuple(receipt.part_keys) == (*original_receipt.part_keys, A, B, strip)
    output = tmp_path / 'right-formal.dxf'
    api.save_wire_pull_saved_project_composed_dxf(
        formal_path, output, expected_source_sha256=receipt.source_sha256)
    dxf = ezdxf.readfile(output)
    audit = dxf.audit()
    assert dxf.units == 4 and not audit.errors and not audit.fixes
    assert {entity.plain_text() for entity in dxf.modelspace().query('MTEXT')} >= set(receipt.part_keys)
    assert {path.name for path in tmp_path.glob('*.dxf')} == {output.name, prior_output.name}
    assert check_path.read_bytes() == check_bytes
    assert (prior_output.read_bytes(), prior_output.stat().st_mtime_ns) == previous

    tampered = deepcopy(reopened)
    tampered['wire_pull_standard']['right_full_pairs_formal']['max_pitch_mm'] = 501.
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=tampered))
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        write_project(tmp_path / 'invalid.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': tampered})
    assert not (tmp_path / 'invalid.p6fold').exists()
