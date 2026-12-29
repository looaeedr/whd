"""Explicit material profiles, never product defaults."""
from copy import deepcopy
from dataclasses import replace

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.contracts import FoldProfileSegment as Segment
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from tests.test_issue3509_mixed_formal_source import _source, _rows


def _profile(side):
    seat = Segment(48., core='W', phase6_key='seat')
    leg = Segment(12., phase6_key=side + '_leg')
    if side == 'left':
        return replace(leg, angle=-90.), seat
    return replace(seat, angle=-90.), leg


@pytest.fixture(scope='module')
def source(tmp_path_factory):
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project

    base = _source()
    snapshot, original = api.confirm_wire_pull_left_mixed_u_strip_project_check(
        base, expected_snapshot=base, identity=('box_body', 'left'),
        seam_u=130., seam_v=195., strip_thickness_mm=2., screw_rows=_rows()[0])
    path = write_project(tmp_path_factory.mktemp('l') / 'u.p6fold',
                         {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
    before = path.read_bytes()
    yield read_project(path)['snapshot'], original
    assert path.read_bytes() == before


@pytest.mark.parametrize('side', ['left', 'right'])
def test_primary(source, side):
    saved, old = source
    before = deepcopy(saved)
    result = api.resolve_wire_pull_left_mixed_l_primary_check(
        saved, expected_snapshot=before, identity=('box_body', 'left'), profile=_profile(side))
    primary, *branches = result.strips
    assert primary.x_profile == _profile(side)
    assert primary.part_key == 'left_mixed_l_strip_primary'
    assert len(primary.render_data.fold_guides) == 1
    assert diagnose_world_mesh_triangle_edge_incidence(primary.world_triangles).edges_manifold_closed
    assert result.warning_code == 'WIRE_PULL_MIXED_L_PRIMARY_CHECK_ONLY'
    assert result.span_intervals_uv == old.span_intervals_uv
    assert [b.world_triangles for b in branches] == [b.world_triangles for b in old.strips[1:]]
    assert len(result.cover_seats) == 8 and all(s.area_mm2 > 0 for s in result.cover_seats)
    assert len(result.host_contacts) == 4 and len(result.junction_contacts) == 2
    areas = [c.evidence['overlap_area'] for c in result.junction_contacts]
    print(side, 'junction areas', areas, 'primary screws', len(result.screw_pairs))
    assert areas == pytest.approx([148., 100.] if side == 'left' else [100., 148.])
    assert len(primary.render_data.material.interiors) == 4
    assert all(c.render_data.material.equals(o.render_data.material)
               for c, o in zip(result.covers, old.covers))
    assert len(result.screw_pairs) == 4
    for pair, previous in zip(result.screw_pairs, old.screw_pairs):
        assert pair.strip_id == primary.part_key
        assert pair.strip_world == previous.strip_world
        assert pair.strip_world[1:] == pair.cover_world[1:]
        assert pair.strip_world[0] != pair.cover_world[0]
    assert saved == before
    replay = api.project_wire_pull_left_mixed_u_strip_project_check_view(saved)
    assert replay.strips[0].world_triangles == old.strips[0].world_triangles


def test_reject(source):
    saved, _ = source
    solve = api.resolve_wire_pull_left_mixed_l_primary_check
    leg, seat = _profile('left')
    args = dict(expected_snapshot=saved, identity=('box_body', 'left'))
    with pytest.raises(TypeError):
        solve(saved, **args)
    for profile, code in [
            ((leg,), 'PROFILE_REQUIRED'),
            ((replace(leg, angle=90.), seat), 'PROFILE_REQUIRED'),
            ((replace(leg, phase6_key='right_leg'), seat), 'PROFILE_REQUIRED'),
            ((leg, replace(seat, length=47.)), 'PLACEMENT_CHANGED'),
            ((replace(leg, length=750.), seat), 'CLEARANCE_UNPROVEN')]:
        with pytest.raises(ValueError, match=code) as error:
            solve(saved, **args, profile=profile)
        print(error.value)
    with pytest.raises(ValueError, match='FACE_REQUIRED'):
        solve(saved, expected_snapshot=saved, identity=('box_body', 'rear'), profile=(leg, seat))
    bad = deepcopy(saved)
    bad['wire_pull_standard']['left_mixed_u_strip_check']['seam_u'] += 1
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        solve(bad, **args, profile=(leg, seat))
    with pytest.raises(ValueError, match='RECORD_CHANGED'):
        solve(bad, expected_snapshot=bad, identity=args['identity'], profile=(leg, seat))


def test_missing_primary_pair():
    base = _source()
    saved, _ = api.confirm_wire_pull_left_mixed_u_strip_project_check(
        base, expected_snapshot=base, identity=('box_body', 'left'),
        seam_u=130., seam_v=195., strip_thickness_mm=2., screw_rows=_rows()[0][:-1])
    with pytest.raises(ValueError, match='PRIMARY_PAIRS_REQUIRED'):
        api.resolve_wire_pull_left_mixed_l_primary_check(
            saved, expected_snapshot=saved, identity=('box_body', 'left'), profile=_profile('right'))
