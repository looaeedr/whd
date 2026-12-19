"""Public Engine/Project regression for saved right-side CHECK on dual endcaps."""
import json
from copy import deepcopy

from hashlib import sha256
import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from ae_engine import WirePullBoxSpec



def test_right_strip_saved_source_and_export_gate(tmp_path):
    spec = WirePullBoxSpec(637, 411, 223, 3, left_return_material_mm=25, right_return_material_mm=25)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=(929,125,1029,265))
    proposal = api.set_wire_pull_head_opening(proposal, flat_bounds=(90,70,150,110))
    proposal = api.set_wire_pull_tail_opening(proposal, flat_bounds=(95,65,150,105))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    identities = (('head','outer'), ('tail','outer'))
    for identity in identities:
        source = api.edit_wire_pull_head_tail_flat_cover_source(
            source, expected_snapshot=source, identity=identity, enabled=True)
    _, view = api.project_wire_pull_head_tail_flat_cover_source(source)
    bands = {cover.identity: dict(
        band_id=cover.identity[0], overlay_joint=cover.geometry.joints[-1].to_dict(),
        band_polygon_uv=((90,115),(365,115),(365,145),(90,145)),
        centerline_uv=((100,130),(355,130))) for cover in view.cover_checks}
    checked = api.confirm_wire_pull_dual_endcap_fastener_check_source(
        source, expected_snapshot=source, bands=bands)
    formal = api.confirm_wire_pull_dual_endcap_fastener_manufacturing_source(
        checked, expected_snapshot=checked, identities=identities, manufacturing_confirmed=True)
    path = write_project(tmp_path / 'confirmed-v24.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': formal})
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    snapshot = read_project(path)['snapshot']
    original_out = tmp_path / 'prior-dxfs'
    original_out.mkdir()
    out = original_out / 'original.dxf'
    receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=snapshot)
    assert len(receipt.part_keys) == 6
    api.save_wire_pull_saved_project_composed_dxf(path, out, expected_source_sha256=receipt.source_sha256)
    old_dxfs = (out,)
    for sheet in old_dxfs:
        doc = ezdxf.readfile(sheet)
        assert doc.units == 4 and not doc.audit().errors and len(doc.modelspace())
    def fingerprints():
        return {f.name: (sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns)
                for f in original_out.iterdir()}
    original_fingerprints = fingerprints()
    pairs = tuple(dict(group_id=f'right-{i+1}', cover_index=i, host_u=u, host_v=180.,
                       cover_slot_width_mm=9., cover_slot_length_mm=13.,
                       cover_slot_rotation_deg=angle, strip_diameter_mm=5.3)
                  for i, (u, angle) in enumerate(((966., 0), (992., 90))))
    options = dict(identity=('box_body', 'right'), seam_u=979., strip_thickness_mm=3.,
                   cover_thickness_mm=3., screw_rows=pairs)
    confirm = api.confirm_wire_pull_right_shared_strip_check_source
    with pytest.raises(ValueError, match='WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED'):
        confirm(snapshot, expected_snapshot={}, **options)
    with pytest.raises(ValueError, match='WIRE_PULL_RIGHT_STRIP_CHECK_SOURCE_REQUIRED'):
        confirm(snapshot, expected_snapshot=snapshot, **dict(options, identity=('box_body', 'left')))
    saved, (_, view, bounds) = confirm(snapshot, expected_snapshot=snapshot, **options)
    assert len(view.geometry.parts) == 9
    assert tuple(part.part_key for part in view.geometry.parts[:6]) == receipt.part_keys
    assert tuple(part.part_key for part in view.geometry.parts[-3:]) == (
        'right_shared_opening_cover_a', 'right_shared_opening_cover_b', 'right_shared_opening_u_strip')
    check_path = write_project(tmp_path / 'right-check.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': saved})
    opened = read_project(check_path)['snapshot']
    assert opened == saved
    _, reopened, reopened_bounds = api.project_wire_pull_right_shared_strip_check_source(opened)
    assert reopened.geometry == view.geometry and reopened_bounds == bounds
    assert reopened.diagnostics.warnings == ('WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY',)
    with pytest.raises(ValueError, match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(check_path, expected_snapshot=opened)
    with pytest.raises(ValueError, match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            check_path, out, overwrite=True, expected_source_sha256=sha256(check_path.read_bytes()).hexdigest())
    assert fingerprints() == original_fingerprints
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert api.withdraw_wire_pull_right_shared_strip_check_source(opened, expected_snapshot=opened) == snapshot
    bad = deepcopy(opened)
    bad['wire_pull_standard']['right_shared_strip_check']['seam_u'] += 1
    frozen = check_path.read_bytes(), check_path.stat().st_mtime_ns
    with pytest.raises(ValueError, match='WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED'):
        write_project(check_path, {'schema': PROJECT_SCHEMA, 'snapshot': bad})
    assert (check_path.read_bytes(), check_path.stat().st_mtime_ns) == frozen
    raw = json.loads(check_path.read_text(encoding='utf8'))
    raw['snapshot']['wire_pull_standard']['version'] = 37.0
    bad_path = tmp_path / 'malformed.p6fold'
    bad_path.write_text(json.dumps(raw), encoding='utf8')
    with pytest.raises(ValueError, match='WIRE_PULL_RIGHT_STRIP_CHECK_SOURCE_REQUIRED'):
        read_project(bad_path)

    # The source owner must reject numbers outside the finite float domain on
    # both live confirmation and persisted replays, without rewriting outputs.
    error = 'WIRE_PULL_RIGHT_STRIP_CHECK_SOURCE_REQUIRED'
    for field in ('seam_u', 'host_u', 'host_v', 'cover_slot_width_mm'):
        invalid_options = deepcopy(options)
        invalid_raw = json.loads(check_path.read_text(encoding='utf8'))
        saved_row = invalid_raw['snapshot']['wire_pull_standard']['right_shared_strip_check']
        if field == 'seam_u':
            live_row, persisted_row = invalid_options, saved_row
        else:
            live_row, persisted_row = invalid_options['screw_rows'][0], saved_row['screws'][0]
        live_row[field] = persisted_row[field] = 10**400
        with pytest.raises(ValueError, match=error):
            confirm(snapshot, expected_snapshot=snapshot, **invalid_options)
        bad_path.write_text(json.dumps(invalid_raw), encoding='utf8')
        bad_bytes = bad_path.read_bytes()
        with pytest.raises(ValueError, match=error):
            read_project(bad_path)
        with pytest.raises(ValueError, match=error):
            write_project(check_path, {'schema': PROJECT_SCHEMA, 'snapshot': invalid_raw['snapshot']})
        with pytest.raises(ValueError, match=error):
            api.inspect_wire_pull_saved_export(bad_path, expected_snapshot=opened)
        with pytest.raises(ValueError, match=error):
            api.save_wire_pull_saved_project_composed_dxf(
                bad_path, out, overwrite=True, expected_source_sha256=sha256(bad_bytes).hexdigest())
        assert bad_path.read_bytes() == bad_bytes
    assert (check_path.read_bytes(), check_path.stat().st_mtime_ns) == frozen
    assert fingerprints() == original_fingerprints
