"""Mixed strip CHECK persistence through a real project file and real DXF gate."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_mixed_strip_junction import _row, _source

KEY = 'wire_pull_standard'
RECORD = 'left_mixed_u_strip_check'


def _confirmed(base, **overrides):
    args = dict(expected_snapshot=base, identity=('box_body', 'left'),
                seam_u=130., seam_v=195., strip_thickness_mm=2., screw_rows=(
                    _row('p', 'primary', 1, 100., 185.),
                    _row('a', 'branch_min', 1, 118., 146.),
                    _row('b', 'branch_max', 4, 143., 244.),
                ))
    return api.confirm_wire_pull_left_mixed_u_strip_project_check(base, **{**args, **overrides})


def test_mixed_check_saved_source_replays_and_withdraws_without_exporting(tmp_path):
    base = _source()
    source = write_project(tmp_path/'before.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=base))
    original = source.read_bytes()
    production = tmp_path/'existing'
    api.save_wire_pull_saved_project_dxf(
        source, production, expected_source_sha256=sha256(original).hexdigest(),
    )
    old = {p.name:(p.read_bytes(), p.stat().st_mtime_ns) for p in production.glob('*.dxf')}
    assert len(old) == 4
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        _confirmed(base, expected_snapshot={})
    saved, before = _confirmed(base)
    assert read_project(source)['snapshot'] == base and source.read_bytes() == original
    assert saved[KEY]['version'] == 25
    assert set(saved[KEY][RECORD]) == {
        'form', 'base_sha256', 'record_sha256', 'identity', 'seam_u', 'seam_v',
        'strip_thickness_mm', 'priority', 'screw_rows', 'part_keys', 'seat_keys',
    }
    path = write_project(tmp_path/'mixed.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=saved))
    saved_bytes = path.read_bytes()
    reopened = read_project(path)['snapshot']
    after = api.project_wire_pull_left_mixed_u_strip_project_check_view(reopened)
    assert before.screw_pairs == after.screw_pairs and before.cover_seats == after.cover_seats
    for a,b in zip((*before.strips,*before.covers), (*after.strips,*after.covers), strict=True):
        assert a.part_key == b.part_key
        assert a.render_data.material.equals_exact(b.render_data.material, 0.)
        assert a.world_triangles == b.world_triangles
    with pytest.raises(ValueError, match='MIXED_U_STRIP_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(path, expected_snapshot=reopened)
    single = production / 'never.dxf'
    for writer, target in [(api.save_wire_pull_saved_project_dxf, production),
                           (api.save_wire_pull_saved_project_composed_dxf, single)]:
        with pytest.raises(ValueError, match='MIXED_U_STRIP_CHECK_ONLY'):
            writer(path, target, expected_source_sha256=sha256(saved_bytes).hexdigest(), overwrite=True)
    assert old == {p.name:(p.read_bytes(), p.stat().st_mtime_ns) for p in production.glob('*.dxf')}
    assert not single.exists() and path.read_bytes() == saved_bytes
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_left_mixed_u_strip_project_check(reopened, expected_snapshot=saved[KEY])
    revoked = api.withdraw_wire_pull_left_mixed_u_strip_project_check(reopened, expected_snapshot=reopened)
    assert revoked == base
    out = write_project(tmp_path/'revoked.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=revoked))
    assert read_project(out)['snapshot'] == base


def test_mixed_check_rejects_drift_invalid_identity_and_changed_form(tmp_path):
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest

    saved, _ = _confirmed(_source())
    good = write_project(tmp_path/'mixed.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=saved))
    before = good.read_bytes(), good.stat().st_mtime_ns

    def resign(row):
        row['record_sha256'] = _digest({k:v for k,v in row.items() if k!='record_sha256'})

    for mutate, error, signed in [
        (lambda data,row: data.update(version=25.), 'PROJECT_REQUIRED', False),
        (lambda data,row: row.update(form='formal'), 'RECORD_CHANGED', True),
        (lambda data,row: row.update(base_sha256='0'*64), 'SOURCE_CHANGED', True),
        (lambda data,row: row['part_keys'].reverse(), 'PHYSICAL_IDENTITY_CHANGED', True),
        (lambda data,row: row.update(mesh=[]), 'SCHEMA', False),
        (lambda data,row: row['screw_rows'][0].update(strip_id='left_mixed_u_strip_branch_max'),
         'SCREW_SEAT_REQUIRED', True),
        (lambda data,row: row.update(seam_v=198.), 'RECORD_CHANGED', False),
    ]:
        bad = deepcopy(saved)
        data,row = bad[KEY],bad[KEY][RECORD]
        mutate(data,row)
        if signed:
            resign(row)
        with pytest.raises(ValueError, match=error):
            write_project(good, dict(schema=PROJECT_SCHEMA, snapshot=bad))
        assert (good.read_bytes(), good.stat().st_mtime_ns) == before
        forged = tmp_path/'forged.p6fold'
        payload = json.loads(before[0])
        payload['snapshot'] = api.encode_project_value(bad)
        forged.write_text(json.dumps(payload), encoding='utf-8')
        with pytest.raises(ValueError, match=error):
            read_project(forged)


def test_existing_source_controller_loads_eleven_real_sheets_in_source_order(tmp_path):
    from phase6_project_controller import Phase6ProjectController
    from gui_modules.project_actions import _source_view_result

    base = _source()
    saved, check = _confirmed(base)
    path = write_project(tmp_path/'mixed-view.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=saved))
    controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                         schema=PROJECT_SCHEMA, route_wire_pull=True)
    committed, proposal, renders = controller.load_wire_pull_preview(path)
    result, dims = _source_view_result(None, committed)
    assert committed == saved and proposal.spec.thickness == 3.
    keys = tuple(key for key, _ in renders)
    assert keys[:4] == ('box_body', 'head', 'tail', 'lid') and len(keys) == 11
    assert keys == tuple(part.part_key for part in result.geometry.parts)
    assert dims == pytest.approx((640., 411., 223., 3.))
    assert result.diagnostics.warnings == ('WIRE_PULL_MIXED_U_STRIP_CHECK_ONLY',)
    assert len([joint for joint in result.geometry.joints if ':mixed-seat:' in joint.joint_id]) == 8
    for part in (*check.strips, *check.covers):
        actual = result.geometry.part(part.part_key)
        assert actual.render_data.material.equals_exact(part.render_data.material, 0.)
        assert actual.formed_world_triangles == part.world_triangles


def test_saved_mixed_priority_change_rebuilds_only_this_aperture_check(tmp_path):
    from ae_engine import WirePullBoxSpec
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2

    spec = WirePullBoxSpec(637, 411, 223, 3., left_return_material_mm=25.)
    marking = CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(65., 100.), layer='MARKING')
    opening = api.set_wire_pull_left_opening(
        api.propose_wire_pull_holes(spec, manual=(('box_body', (marking,)),)),
        flat_bounds=(80., 125., 180., 265.))
    base = api.build_wire_pull_project_snapshot(spec, opening)
    v25, prior = _confirmed(base, priority='u', screw_rows=())
    path = write_project(tmp_path / 'prior.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=v25))
    old = path.read_bytes(), path.stat().st_mtime_ns
    opened = read_project(path)['snapshot']
    change = api.change_wire_pull_left_mixed_u_strip_project_check_priority
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        change(opened, expected_snapshot=base, priority='v')
    updated, preview = change(opened, expected_snapshot=opened, priority='v')
    assert preview.primary_axis == 'v' and prior.primary_axis == 'u'
    assert preview.opening_uv == prior.opening_uv == (80., 125., 180., 265.)
    assert preview.span_intervals_uv == ((125., 265.), (80., 105.), (155., 180.))
    assert all(a.world_triangles != b.world_triangles for a, b in zip(prior.strips, preview.strips, strict=True))
    assert len(preview.cover_seats) == 8 and all(x.area_mm2 > 0 for x in preview.cover_seats)
    assert len(preview.host_contacts) == 4 and len(preview.junction_contacts) == 2
    copy = write_project(tmp_path / 'alternate.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=updated))
    reopened = read_project(copy)['snapshot']
    replay = api.project_wire_pull_left_mixed_u_strip_project_check_view(reopened)
    assert replay.cover_seats == preview.cover_seats
    assert tuple(p.world_triangles for p in replay.strips) == tuple(p.world_triangles for p in preview.strips)
    assert api.withdraw_wire_pull_left_mixed_u_strip_project_check(reopened, expected_snapshot=reopened) == base
    with pytest.raises(ValueError, match='MIXED_U_STRIP_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(copy)
    with pytest.raises(ValueError, match='PRIORITY_INVALID'):
        change(opened, expected_snapshot=opened, priority='unknown')
    assert (path.read_bytes(), path.stat().st_mtime_ns) == old

    paired, _ = _confirmed(base, priority='u')
    with pytest.raises(ValueError, match='PAIRS_REQUIRE_WITHDRAWAL'):
        change(paired, expected_snapshot=paired, priority='v')
    assert paired[KEY][RECORD]['screw_rows']
    assert change(paired, expected_snapshot=paired, priority='u')[0] == paired
    with pytest.raises(ValueError, match='PROJECT_REQUIRED'):
        change(base, expected_snapshot=base, priority='v')
