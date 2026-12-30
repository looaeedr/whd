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


def test_v38_actual_view_keeps_original_physical_owner_and_formal_writer(tmp_path):
    from pathlib import Path
    from phase6_project_controller import Phase6ProjectController
    path=Path(__file__).parent/'fixtures'/'issue3509_right_shared_corners_v38.p6fold'
    old=(path.read_bytes(),path.stat().st_mtime_ns)
    # Fixture identity is newline-stable across Git checkouts; writer guards use raw bytes.
    assert sha256(old[0].replace(b'\r\n', b'\n')).hexdigest() == 'b6450928fa3ad63d99063288bcdd997ad067cf3268c97bfb0cf514bff75b9fea'
    source=read_project(path)['snapshot']; assert source['wire_pull_standard']['version']==38
    proposal,result,bounds=api.project_wire_pull_right_shared_corners_workspace(source)
    check=api.project_wire_pull_right_shared_corners_check_source(source)
    base=api.withdraw_wire_pull_right_shared_corners_check_source(source,expected_snapshot=source)
    p0,base_view,b0=api.project_wire_pull_right_shared_strip_check_source(base)
    assert proposal==p0 and bounds==b0 and len(check.pairs)==8
    assert result.diagnostics.warnings==('WIRE_PULL_RIGHT_SHARED_CORNERS_CHECK_ONLY',)
    keys=tuple(x.part_key for x in base_view.geometry.parts)
    assert len(keys)==9 and tuple(x.part_key for x in result.geometry.parts)==keys
    assert result.geometry.joints==base_view.geometry.joints
    replacement={p.part_key:p for p in (check.body,*check.covers,check.strip)}
    for key in keys:
        actual=result.geometry.part(key); prior=base_view.geometry.part(key)
        if key in replacement:
            assert actual.render_data==replacement[key].render_data
            assert actual.formed_world_triangles==replacement[key].world_triangles
        else: assert actual==prior
    controller=Phase6ProjectController(read_project=read_project,write_project=write_project,schema=PROJECT_SCHEMA,route_wire_pull=True)
    restored,_,rows=controller.load_wire_pull_preview(path,snapshot=source)
    assert restored==source and tuple(rows)==tuple((p.part_key,p.render_data) for p in result.geometry.parts)
    invalid=deepcopy(source);invalid['wire_pull_standard']['right_shared_corners_check']['base_sha256']='0'*64
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        controller.load_wire_pull_preview(path,snapshot=invalid)
    assert controller.committed_snapshot()==source
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source))
    formal_path=Path(__file__).parent/'fixtures'/'issue3509_right_full_pairs_v39.p6fold'; receipt=api.inspect_wire_pull_saved_export(formal_path); assert receipt.manufacturing_blocker is None
    prior_dxf=tmp_path/'old-formal.dxf';api.save_wire_pull_saved_project_composed_dxf(formal_path,prior_dxf,expected_source_sha256=receipt.source_sha256)
    doc=ezdxf.readfile(prior_dxf); audit=doc.audit();assert doc.units==4 and not audit.errors and not audit.fixes
    old_dxf=prior_dxf.read_bytes(),prior_dxf.stat().st_mtime_ns
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(path,prior_dxf,overwrite=True,expected_source_sha256=sha256(old[0]).hexdigest())
    assert (prior_dxf.read_bytes(),prior_dxf.stat().st_mtime_ns)==old_dxf
    assert (path.read_bytes(),path.stat().st_mtime_ns)==old