"""Mixed U-strip junctions use one physical opening and actual terminal walls."""
from copy import deepcopy

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api


def _source():
    spec = WirePullBoxSpec(637, 411, 223, 3., left_return_material_mm=25.)
    initial = api.propose_wire_pull_holes(spec)
    cut = api.set_wire_pull_left_opening(initial, flat_bounds=(80., 125., 180., 265.))
    return api.build_wire_pull_project_snapshot(spec, cut)


@pytest.mark.parametrize("priority, axis, spans", [
    (None, 'u', ((80., 180.), (125., 170.), (220., 265.))),
    ('v', 'v', ((125., 265.), (80., 105.), (155., 180.))),
])
def test_resolved_three_closed_strips_have_two_junctions_and_four_wall_contacts(
        priority, axis, spans):
    from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from ae_engine.assembly_geometry_primitives import triangle_bounds

    source = _source()
    original = deepcopy(source)
    result = api.resolve_wire_pull_left_mixed_u_strip_junction_check(
        source, identity=('box_body', 'left'), seam_u=130., seam_v=195.,
        strip_thickness_mm=3., priority=priority,
    )
    assert result.primary_axis == axis and result.span_intervals_uv == spans
    assert result.opening_uv == (80., 125., 180., 265.)
    assert len({part.part_key for part in result.strips}) == 3
    for part in result.strips:
        assert len(part.render_data.fold_guides) == 2
        assert diagnose_world_mesh_triangle_edge_incidence(part.world_triangles).edges_manifold_closed
        assert part.mounting_faces[0].part_key == part.part_key
    assert len(result.covers) == 4 and len(result.cover_seats) == 8
    primary = result.strips[0].part_key
    for cover in result.covers:
        assert diagnose_world_mesh_triangle_edge_incidence(cover.world_triangles).edges_manifold_closed
        seats = [seat for seat in result.cover_seats if seat.cover_id == cover.part_key]
        assert len(seats) == 2
        assert primary in {seat.strip_id for seat in seats}
        assert all(seat.area_mm2 > 0 for seat in seats)
    a, b, c, d = [triangle_bounds(part.world_triangles) for part in result.covers]
    assert [hi-lo for (lo,hi),_,_ in (a,b,c,d)] == pytest.approx([3.]*4)
    # V is +Y, U is -Z on this actual MountFace.
    assert (b[1][0]-a[1][1], d[1][0]-c[1][1],
            a[2][0]-c[2][1], b[2][0]-d[2][1]) == pytest.approx([1.]*4)
    assert len(result.host_contacts) == 4 and len(result.junction_contacts) == 2
    assert [c.evidence['overlap_area'] for c in result.junction_contacts] == pytest.approx([222., 222.])
    assert all(c.locator_part_id == result.strips[0].part_key for c in result.junction_contacts)
    assert all(c.locator_part_id == 'box_body' for c in result.host_contacts)
    assert result.warning_code.endswith('CHECK_ONLY')
    assert source == original


def test_mixed_junction_rejects_wrong_face_invalid_priority_and_no_branch_length():
    source = _source()
    solve = api.resolve_wire_pull_left_mixed_u_strip_junction_check
    args = dict(identity=('box_body', 'left'), seam_u=130., seam_v=195.,
                strip_thickness_mm=3.)
    for override, error in [
        (dict(identity=('box_body', 'rear')), 'SOURCE_REQUIRED'),
        (dict(priority='short'), 'PRIORITY_INVALID'),
        (dict(seam_u=100.), 'TOO_NARROW'),
    ]:
        with pytest.raises(ValueError, match=error):
            solve(source, **{**args, **override})


def test_shorter_v_is_derived_from_a_real_saved_opening_not_from_face_size(tmp_path):
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project

    spec = WirePullBoxSpec(637, 411, 223, 3., left_return_material_mm=25.)
    raw = api.propose_wire_pull_holes(spec)
    cut = api.set_wire_pull_left_opening(raw, flat_bounds=(65., 125., 225., 245.))
    source = api.build_wire_pull_project_snapshot(spec, cut)
    saved = write_project(tmp_path/'single-aperture.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source})
    before = saved.read_bytes()
    result = api.resolve_wire_pull_left_mixed_u_strip_junction_check(
        read_project(saved)['snapshot'], identity=('box_body', 'left'), seam_u=145., seam_v=185.,
        strip_thickness_mm=3.,
    )
    assert result.primary_axis == 'v'
    assert result.span_intervals_uv == ((125., 245.), (65., 120.), (170., 225.))
    assert len(result.junction_contacts) == 2 and len(result.host_contacts) == 4
    assert saved.read_bytes() == before

    independent = api.set_wire_pull_left_split_openings(
        raw, openings=(('one', (80., 125., 180., 180.)), ('two', (80., 195., 180., 265.))),
    )
    with pytest.raises(ValueError, match='COMMON_CUT_REQUIRED'):
        api.resolve_wire_pull_left_mixed_u_strip_junction_check(
            api.build_wire_pull_project_snapshot(spec, independent),
            identity=('box_body', 'left'), seam_u=145., seam_v=185., strip_thickness_mm=3.,
        )


def _row(group, strip, cover, u, v):
    return dict(group_id=group, strip_id=f'left_mixed_u_strip_{strip}',
                cover_id=f'left_mixed_cover_{cover}', host_u=u, host_v=v,
                cover_slot_width_mm=9., cover_slot_length_mm=13.,
                cover_slot_rotation_deg=0, strip_diameter_mm=5.3)


def test_explicit_pairs_only_cut_the_bound_strips_and_covers():
    from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from ae_engine.cabinet_types.wire_pull_saved_export import _volume

    args = dict(identity=('box_body', 'left'), seam_u=130., seam_v=195., strip_thickness_mm=2.)
    source = _source()
    original = deepcopy(source)
    solve = api.resolve_wire_pull_left_mixed_u_strip_junction_check
    base = solve(source, **args)
    rows = (_row('p', 'primary', 1, 100., 185.),
            _row('a', 'branch_min', 1, 118., 146.),
            _row('b', 'branch_max', 4, 143., 244.))
    cut = solve(source, **args, screw_rows=rows)
    assert source == original
    assert cut.warning_code.endswith('CHECK_ONLY')
    assert [p.group_id for p in cut.screw_pairs] == ['p', 'a', 'b']
    for row, pair in zip(rows, cut.screw_pairs):
        assert (pair.strip_id, pair.cover_id) == (row['strip_id'], row['cover_id'])
        assert pair.strip_world[1:] == pytest.approx(pair.cover_world[1:])
        assert abs(pair.strip_world[0]-pair.cover_world[0]) == pytest.approx(3.)
    for old,new,t,count in zip((*base.strips,*base.covers), (*cut.strips,*cut.covers),
                               (2.,)*3+(3.,)*4, (1,1,1,2,0,0,1)):
        a,b = old.render_data.material,new.render_data.material
        assert len(b.interiors)-len(a.interiors) == count
        assert _volume(old.world_triangles)-_volume(new.world_triangles) == pytest.approx((a.area-b.area)*t)
        assert diagnose_world_mesh_triangle_edge_incidence(new.world_triangles).edges_manifold_closed
        assert old.render_data.fold_guides == new.render_data.fold_guides
    assert len(cut.cover_seats) == 8
    assert cut.host_contacts == base.host_contacts
    assert cut.junction_contacts == base.junction_contacts


def test_explicit_pairs_reject_wrong_branch_duplicate_id_and_overlapping_cuts():
    solve = api.resolve_wire_pull_left_mixed_u_strip_junction_check
    source = _source()
    original = deepcopy(source)
    first = _row('a', 'branch_min', 1, 118., 146.)
    args = dict(identity=('box_body', 'left'), seam_u=130., seam_v=195., strip_thickness_mm=3.)
    for rows, error in [
        ((_row('b', 'branch_max', 1, 118., 146.),), 'SCREW_SEAT_REQUIRED'),
        ((_row('b', 'branch_min', 1, 118., 244.),), 'SCREW_MATERIAL_OR_OVERLAP'),
        ((first, _row('a', 'primary', 1, 100., 185.)), 'SCREW_ID_INVALID'),
        ((first, dict(first, group_id='overlap')), 'SCREW_MATERIAL_OR_OVERLAP'),
        ((dict(first, strip_id='box_body'),), 'SCREW_ID_INVALID'),
    ]:
        with pytest.raises(ValueError, match=error):
            solve(source, **args, screw_rows=rows)
    assert source == original


def test_explicit_outer_pairs_cut_original_body_and_only_bound_covers():
    from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from ae_engine.cabinet_types.wire_pull_saved_export import _volume

    args = dict(identity=('box_body', 'left'), seam_u=130., seam_v=195., strip_thickness_mm=2.,
                screw_rows=(_row('p', 'primary', 1, 100., 185.),))
    source = _source()
    original = deepcopy(source)
    api_solve = api.resolve_wire_pull_left_mixed_u_strip_junction_check
    check = api_solve(source, **args)
    rows = (dict(_row('x','primary',1,60.,100.), strip_id='box_body'),
            dict(_row('z','primary',4,205.,310.), strip_id='box_body', cover_slot_rotation_deg=90))
    with_body = api_solve(source, **args, body_screw_rows=rows)
    assert source == original and with_body.warning_code.endswith('CHECK_ONLY')
    assert with_body.strips == check.strips and with_body.cover_seats == check.cover_seats
    assert with_body.host_contacts == check.host_contacts and with_body.junction_contacts == check.junction_contacts
    assert with_body.covers[1:3] == check.covers[1:3]
    assert [pair.strip_id for pair in with_body.screw_pairs] == ['left_mixed_u_strip_primary','box_body','box_body']
    assert [pair.cover_id for pair in with_body.screw_pairs[1:]] == ['left_mixed_cover_1','left_mixed_cover_4']
    for pair in with_body.screw_pairs[1:]:
        assert pair.strip_world[1:] == pytest.approx(pair.cover_world[1:])
    for a,b,n in zip((check.body,*check.covers),(with_body.body,*with_body.covers),(2,1,0,0,1)):
        m, cut = a.render_data.material,b.render_data.material
        assert len(cut.interiors)-len(m.interiors) == n
        assert b.render_data.fold_guides == a.render_data.fold_guides
        assert diagnose_world_mesh_triangle_edge_incidence(b.world_triangles).edges_manifold_closed
        assert _volume(a.world_triangles)-_volume(b.world_triangles) == pytest.approx(3.*(m.area-cut.area))


def test_outer_pairs_cannot_borrow_strip_or_opening_material():
    source = _source()
    solve = api.resolve_wire_pull_left_mixed_u_strip_junction_check
    args = dict(identity=('box_body', 'left'), seam_u=130., seam_v=195., strip_thickness_mm=3.,
                screw_rows=(_row('p','primary',1,100.,185.),))
    row = dict(_row('a','primary',1,60.,100.), strip_id='box_body')
    for other,error in (
        (dict(row, host_u=110., host_v=160.), 'MATERIAL_OR_MARKING_CONFLICT|CONTACT_INSUFFICIENT'),
        (dict(row, cover_id='left_mixed_cover_4'), 'CONTACT_INSUFFICIENT'),
        (dict(row, group_id='p'), 'SCREW_ID_INVALID'),
        (dict(row, strip_id='left_mixed_u_strip_primary'), 'SCREW_ID_INVALID'),
    ):
        with pytest.raises(ValueError, match=error):
            solve(source, **args, body_screw_rows=(other,))
