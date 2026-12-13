"""Physical mixed-strip terminals for a left shared aperture; detached CHECK only."""
from dataclasses import dataclass, replace
from itertools import combinations

from shapely.geometry import Polygon, box

from ..assembly_contact import resolve_legal_coplanar_contact
from ..assembly_geometry_primitives import triangle_bounds
from ..contracts import ResolvedLegalContact
from ..physical_sheet_features import with_physical_sheet_features
from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ..sheetmetal_feature_surface import _feature_footprint
from ..sheetmetal_geometry import Vec2
from .wire_pull_face_selection import project_left_flat_cover_nominal_dimensions
from .wire_pull_holes import _face, _uv, _world, confirm_topology, left_opening_bounds, left_split_openings
from .wire_pull_left_pair_check import _feature, _validate_overlay_pair, build_cover_slot_feature
from .wire_pull_project import KEY, _resolved_geometry, _restore_project, _side_flat_cover_contact_skins
from .wire_pull_shared_opening_strip_check import (
    StripScrewPair, StripScrewPlacement, _cover, _folded_strip, _strip_from_profile, _require_strip_outside_body_boundary,
    _require_through_cuts, _screw_features, _strip_end_contacts, _terminal_boundary_region,
)
from .wire_pull_topology import GAP_MM, PhysicalPart, TOL, _number, resolve as resolve_topology

_PREFIX = 'WIRE_PULL_MIXED_U_STRIP_'


@dataclass(frozen=True)
class MixedStripSeat:
    strip_id: str
    cover_id: str
    area_mm2: float


@dataclass(frozen=True)
class MixedStripScrewPair(StripScrewPair):
    strip_id: str


@dataclass(frozen=True)
class _MixedJunction:
    opening_uv: tuple[float, float, float, float]
    primary_axis: str
    span_intervals_uv: tuple[tuple[float, float], ...]
    strips: tuple[PhysicalPart, ...]
    covers: tuple[PhysicalPart, ...]
    cover_seats: tuple[MixedStripSeat, ...]
    host_contacts: tuple[ResolvedLegalContact, ...]
    junction_contacts: tuple[ResolvedLegalContact, ...]
    body: PhysicalPart
    screw_pairs: tuple[MixedStripScrewPair, ...] = ()


@dataclass(frozen=True)
class MixedUStripJunctionCheck(_MixedJunction):
    warning_code: str = _PREFIX + 'CHECK_ONLY'


@dataclass(frozen=True)
class MixedLPrimaryCheck(_MixedJunction):
    warning_code: str = 'WIRE_PULL_MIXED_L_PRIMARY_CHECK_ONLY'


@dataclass(frozen=True)
class MixedFlatPrimaryCheck(_MixedJunction):
    warning_code: str = 'WIRE_PULL_MIXED_FLAT_PRIMARY_CHECK_ONLY'


def _contact(locator, locator_id, subject, subject_id, axis, coord, locator_normal, window):
    locator_region = _terminal_boundary_region(
        locator, locator_id, coord, locator_normal, window, axis=axis,
    )
    subject_region = _terminal_boundary_region(
        subject, subject_id, coord, -locator_normal, window, axis=axis,
    )
    result = resolve_legal_coplanar_contact(locator_region, subject_region)
    if result.status != 'LEGAL_CONTACT' or result.contact is None:
        raise ValueError(_PREFIX + 'TERMINAL_SUPPORT_UNRESOLVED')
    return result.contact


def _require_separated(a, b):
    lhs, rhs = triangle_bounds(a.world_triangles), triangle_bounds(b.world_triangles)
    if not any(x[1] <= y[0]+TOL or y[1] <= x[0]+TOL for x, y in zip(lhs, rhs)):
        raise ValueError(_PREFIX + 'SOLID_SEPARATION_UNPROVEN')


def _covers_and_seats(physical, host, body, spec, opening, u, v, strips):
    nominal = project_left_flat_cover_nominal_dimensions(
        _resolved_geometry(physical), ('box_body', 'left'),
    )
    ul, vl, ur, vr = nominal.source_outer_bounds_uv_mm
    host_u0, host_v0, _, _ = host.flat_bounds
    u, v = u-host_u0, v-host_v0
    footprints = [
        (a,b,c,d) for a,c in ((ul+GAP_MM,u-GAP_MM/2), (u+GAP_MM/2,ur-GAP_MM))
        for b,d in ((vl+GAP_MM,v-GAP_MM/2), (v+GAP_MM/2,vr-GAP_MM))
    ]
    if any(a >= c or b >= d for a,b,c,d in footprints):
        raise ValueError(_PREFIX + 'COVER_FOOTPRINT_INVALID')
    covers = tuple(_cover(host, f'left_mixed_cover_{i+1}', spec, footprint, spec.thickness)
                   for i,footprint in enumerate(footprints))
    un,vn,ux,vx = opening
    aperture = Polygon([_world(host,a,b)[1:] for a,b in ((un,vn),(ux,vn),(ux,vx),(un,vx))])
    plane = host.world_origin[0]
    body_skin, _ = _side_flat_cover_contact_skins(body, covers[0], plane, -1)
    seats = []
    for cover in covers:
        supported = []
        for strip in strips:
            seat, inner = _side_flat_cover_contact_skins(strip, cover, plane, -1)
            if (seat.is_empty or not aperture.covers(seat)
                    or body_skin.intersection(seat).area > TOL or inner.is_empty):
                raise ValueError(_PREFIX + 'COVER_SEAT_SOURCE_CHANGED')
            area = seat.intersection(inner).area
            if area > TOL:
                supported.append(MixedStripSeat(strip.part_key, cover.part_key, area))
        if len(supported) != 2 or supported[0].strip_id != strips[0].part_key:
            raise ValueError(_PREFIX + 'COVER_SEAT_INCOMPLETE')
        seats.extend(supported)
    return covers, tuple(seats), footprints


def _seat_polygon(host, strip, cover):
    a, b = _side_flat_cover_contact_skins(strip, cover, host.world_origin[0], -1)
    return a.intersection(b)


_SCREW_FIELDS = {
    'group_id', 'strip_id', 'cover_id', 'host_u', 'host_v', 'cover_slot_width_mm',
    'cover_slot_length_mm', 'cover_slot_rotation_deg', 'strip_diameter_mm',
}


def _screw_row(row):
    return (type(row) is dict and row.keys() == _SCREW_FIELDS
            and all(type(row[key]) is str and row[key].strip()
                    for key in ('strip_id', 'cover_id', 'group_id')))


def _apply_pairs(host, strips, covers, seats, rows, rebuild_strip, rebuild_cover, strip_t, cover_t):
    strip_index = {part.part_key: i for i, part in enumerate(strips)}
    cover_index = {part.part_key: i for i, part in enumerate(covers)}
    seat_ids = {(seat.strip_id, seat.cover_id) for seat in seats}
    grouped = [[] for _ in strips]
    order = {}
    for row in rows:
        if (not _screw_row(row) or row['strip_id'] not in strip_index or row['cover_id'] not in cover_index
                or row['group_id'] in order):
            raise ValueError(_PREFIX + 'SCREW_ID_INVALID')
        if (row['strip_id'], row['cover_id']) not in seat_ids:
            raise ValueError(_PREFIX + 'SCREW_SEAT_REQUIRED')
        order[row['group_id']] = len(order)
        grouped[strip_index[row['strip_id']]].append(StripScrewPlacement(
            cover_index=cover_index[row['cover_id']],
            **{key: row[key] for key in _SCREW_FIELDS - {'strip_id', 'cover_id'}},
        ))

    strip_features, cover_features = [[] for _ in strips], [[] for _ in covers]
    cover_footprints = [[] for _ in covers]
    loss = {}
    pairs = []
    for s, placements in enumerate(grouped):
        if not placements:
            continue
        strip = strips[s]
        contacts = tuple(_seat_polygon(host, strip, cover) for cover in covers)
        features, projected = _screw_features(host, strip, covers, contacts, placements)
        strip_features[s] = features[0]
        for c, slots in enumerate(features[1:]):
            area = 0.
            for slot in slots:
                footprint = _feature_footprint(slot, 0., 0.)
                if any(footprint.intersects(existing) for existing in cover_footprints[c]):
                    raise ValueError(_PREFIX + 'SCREW_MATERIAL_OR_OVERLAP')
                cover_footprints[c].append(footprint)
                area += footprint.area
            cover_features[c].extend(slots)
            loss[(strip.part_key, covers[c].part_key)] = area
        pairs.extend(MixedStripScrewPair(
            pair.group_id, pair.cover_id, pair.strip_uv, pair.cover_uv,
            pair.strip_world, pair.cover_world, strip.part_key,
        ) for pair in projected)
    built = []
    for base, row_features, rebuild, thickness in (
            (strips, strip_features, rebuild_strip, strip_t),
            (covers, cover_features, rebuild_cover, cover_t)):
        parts = []
        for i, (part, features) in enumerate(zip(base, row_features)):
            candidate = rebuild(i, features) if features else part
            if features:
                _require_through_cuts(part, candidate, thickness, features)
            parts.append(candidate)
        built.append(tuple(parts))
    cut_strips, cut_covers = built
    remaining = []
    for seat in seats:
        area = _seat_polygon(host, cut_strips[strip_index[seat.strip_id]],
                             cut_covers[cover_index[seat.cover_id]]).area
        if area <= TOL or abs(area - seat.area_mm2 + loss.get((seat.strip_id, seat.cover_id), 0.)) > TOL:
            raise ValueError(_PREFIX + 'SCREW_CONTACT_CHANGED')
        remaining.append(replace(seat, area_mm2=area))
    return cut_strips, cut_covers, tuple(remaining), tuple(sorted(pairs, key=lambda p: order[p.group_id]))


def _apply_body_pairs(physical, proposal, host, body, covers, footprints, rows, existing_pairs):
    """Only accept explicit centers through both actual outer support skins."""
    by_cover = {part.part_key: i for i, part in enumerate(covers)}
    ids = {pair.group_id for pair in existing_pairs} | {member.group_id for member in proposal.members}
    for row in rows:
        if (not _screw_row(row) or row['strip_id'] != body.part_key or row['cover_id'] not in by_cover
                or row['group_id'] in ids):
            raise ValueError(_PREFIX + 'SCREW_ID_INVALID')
        ids.add(row['group_id'])
    by_part = {body.part_key: [], **{part.part_key: [] for part in covers}}
    prior = {key: [] for key in by_part}
    pairs = []
    contacts = {part.part_key: _seat_polygon(host, body, part) for part in covers}
    for row in rows:
        key = row['group_id']
        u = _number(row['host_u'], 'mixed_body_pair_u', allow_zero=True)
        v = _number(row['host_v'], 'mixed_body_pair_v', allow_zero=True)
        cover = covers[by_cover[row['cover_id']]]
        face = _face(cover, 'outer')
        uv = _uv(face, _world(host, u, v))
        diameter = _number(row['strip_diameter_mm'], 'mixed_body_pair_diameter')
        width = _number(row['cover_slot_width_mm'], 'mixed_body_slot_width')
        length = _number(row['cover_slot_length_mm'], 'mixed_body_slot_length')
        if not diameter <= width < length:
            raise ValueError(_PREFIX + 'SCREW_SIZE_INVALID')
        hole = CircleFeature(diameter, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(u, v))
        slot = build_cover_slot_feature(
            u=uv[0], v=uv[1], width_mm=width, length_mm=length,
            rotation_deg=row['cover_slot_rotation_deg'],
        )
        features = (_feature(hole, key, 'left'), _feature(slot, key, 'outer'))
        worlds, outlines = _validate_overlay_pair(
            (body, cover), (host, face), contacts[cover.part_key], features, (1, 2), _PREFIX,
        )
        if abs(worlds[0][0] - worlds[1][0] + host.outward_normal[0]*proposal.spec.thickness) > TOL:
            raise ValueError(_PREFIX + 'SCREW_THICKNESS_SOURCE_CHANGED')
        for part, feature, outline in zip((body, cover), features, outlines):
            if any(outline.intersects(existing) for existing in prior[part.part_key]):
                raise ValueError(_PREFIX + 'SCREW_MATERIAL_OR_OVERLAP')
            prior[part.part_key].append(outline)
            by_part[part.part_key].append(feature)
        pairs.append(MixedStripScrewPair(key, cover.part_key, (u, v), uv, *worlds, body.part_key))
    # Existing CUTTING/BEND/MARKING comes from the canonical proposal render,
    # not from re-created features or by attaching a nominal stand-in sheet.
    baseline = {part.part_key: part.render_data for part in physical.parts}
    baseline[body.part_key] = with_physical_sheet_features(
        body.part_key, body.render_data, by_part[body.part_key],
    )
    replay = resolve_topology(proposal.spec, render_transform=lambda key, _: baseline[key])
    if (replay.joints != physical.joints or replay.outside_bounds != physical.outside_bounds
            or any(replay.part(key) != physical.part(key) for key in ('head', 'tail', 'lid'))):
        raise ValueError(_PREFIX + 'BODY_SOURCE_CHANGED')
    cut_body = replay.part(body.part_key)
    t = proposal.spec.thickness
    _require_through_cuts(body, cut_body, t, by_part[body.part_key])
    cut_covers = []
    for old, footprint in zip(covers, footprints):
        features = by_part[old.part_key]
        # Re-use the exact already-derived footprint and the renderer of the
        # validated cover; retain the existing strip holes in its material.
        if features:
            new = _cover(host, old.part_key, proposal.spec, footprint, t,
                         features=features, base_render=old.render_data)
            _require_through_cuts(old, new, t, features)
        else:
            new = old
        before = contacts[old.part_key].area
        after = _seat_polygon(host, cut_body, new).area
        if after <= TOL or abs(before - after - sum(p.area for p in prior[old.part_key])) > TOL:
            raise ValueError(_PREFIX + 'BODY_CONTACT_CHANGED')
        cut_covers.append(new)
    return cut_body, tuple(cut_covers), tuple(pairs)


def resolve_l_primary(snapshot, *, expected_snapshot, identity, profile, body_screw_rows=()):
    """Replace only the primary in a validated U layout. No persisted L identity."""
    from ..contracts import FoldProfileSegment
    from .wire_pull_mixed_strip_project import _same_source

    _same_source(snapshot, expected_snapshot)
    if identity != ('box_body', 'left'):
        raise ValueError('WIRE_PULL_MIXED_L_FACE_REQUIRED')
    if (type(profile) is not tuple or len(profile) != 2
            or any(type(seg) is not FoldProfileSegment or seg.formed_length is not None
                   for seg in profile)
            or tuple((seg.phase6_key, seg.core) for seg in profile) not in (
                (('left_leg', None), ('seat', 'W')), (('seat', 'W'), ('right_leg', None)))
            or profile[0].angle != -90. or profile[1].angle is not None):
        raise ValueError('WIRE_PULL_MIXED_L_PROFILE_REQUIRED')
    for seg in profile:
        _number(seg.length, seg.phase6_key)
    return _replace_primary(snapshot, identity, profile, body_screw_rows, style='l')


def resolve_flat_primary(snapshot, *, expected_snapshot, identity, seat_mm, body_screw_rows=()):
    """Check a caller-specified unbent seat on the original saved terminals."""
    from ..contracts import FoldProfileSegment
    from .wire_pull_mixed_strip_project import _same_source

    _same_source(snapshot, expected_snapshot)
    if identity != ('box_body', 'left'):
        raise ValueError('WIRE_PULL_MIXED_FLAT_FACE_REQUIRED')
    profile = (FoldProfileSegment(_number(seat_mm, 'flat_primary_seat_mm'),
                                  core='W', phase6_key='seat'),)
    return _replace_primary(snapshot, identity, profile, body_screw_rows, style='flat')


def _replace_primary(snapshot, identity, profile, body_screw_rows, *, style):
    from .wire_pull_mixed_strip_project import RECORD, validate

    base, original = validate(snapshot)
    row = snapshot[KEY][RECORD]
    primary_key = original.strips[0].part_key
    rows = row['screw_rows']
    if (any(r['strip_id'] != primary_key for r in rows)
            or {r['cover_id'] for r in rows} != {p.part_key for p in original.covers}):
        raise ValueError(f'WIRE_PULL_MIXED_{style.upper()}_PRIMARY_PAIRS_REQUIRED')
    result = _resolve(
        base, identity=identity, seam_u=row['seam_u'], seam_v=row['seam_v'],
        strip_thickness_mm=row['strip_thickness_mm'], priority=row['priority'],
        screw_rows=[dict(r, strip_id=f'left_mixed_{style}_strip_primary') for r in rows],
        primary_profile=profile, primary_style=style, body_screw_rows=body_screw_rows,
    )
    if (result.span_intervals_uv != original.span_intervals_uv
            or any(new.world_triangles != old.world_triangles
                   for new, old in zip(result.strips[1:], original.strips[1:]))):
        raise ValueError(f'WIRE_PULL_MIXED_{style.upper()}_BRANCH_CHANGED')
    return result


def resolve(snapshot, *, identity, seam_u, seam_v, strip_thickness_mm, priority=None,
            screw_rows=(), body_screw_rows=()):
    return _resolve(snapshot, identity=identity, seam_u=seam_u, seam_v=seam_v,
                    strip_thickness_mm=strip_thickness_mm, priority=priority,
                    screw_rows=screw_rows, body_screw_rows=body_screw_rows, primary_profile=None)


def _resolve(snapshot, *, primary_profile, identity, seam_u, seam_v, strip_thickness_mm, priority=None,
             primary_style='l',
            screw_rows=(), body_screw_rows=()):
    if identity != ('box_body', 'left') or snapshot.get(KEY, {}).get('version') != 1:
        raise ValueError(_PREFIX + 'SOURCE_REQUIRED')
    if type(screw_rows) not in (tuple, list) or type(body_screw_rows) not in (tuple, list):
        raise ValueError(_PREFIX + 'SCREWS_REQUIRED')
    if priority not in (None, 'u', 'v'):
        raise ValueError(_PREFIX + 'PRIORITY_INVALID')
    proposal, _, _ = _restore_project(snapshot)
    opening = left_opening_bounds(proposal)
    if opening is None or left_split_openings(proposal):
        raise ValueError(_PREFIX + 'COMMON_CUT_REQUIRED')

    spec = proposal.spec
    t = _number(strip_thickness_mm, 'mixed_strip_thickness')
    fw = _number(spec.left_return_material_mm, 'left_return_material')
    u0, v0, u1, v1 = opening
    u, v = _number(seam_u, 'mixed_strip_seam_u'), _number(seam_v, 'mixed_strip_seam_v')
    if min(u-u0, u1-u, v-v0, v1-v) <= fw + TOL:
        raise ValueError(_PREFIX + 'TOO_NARROW')
    axis = priority if priority is not None else ('u' if u1-u0 <= v1-v0 else 'v')
    along_u = axis == 'u'
    primary_span, other_span = ((u0, u1), (v0, v1)) if along_u else ((v0, v1), (u0, u1))
    primary_center, branch_center = (v, u) if along_u else (u, v)

    physical = confirm_topology(spec, proposal, manual=proposal.manual)
    body = physical.part('box_body')
    host = _face(body, 'left')
    if (host.u_direction, host.v_direction, host.outward_normal) != (
            (0., 0., -1.), (0., 1., 0.), (-1., 0., 0.)):
        raise ValueError(_PREFIX + 'MOUNT_FACE_SOURCE_CHANGED')
    def build_primary(features=()):
        if primary_profile is not None:
            return _strip_from_profile(host, primary_center, *primary_span, fw, t, primary_profile,
                                       along_u=along_u, features=features, key=f'left_mixed_{primary_style}_strip_primary')
        return _folded_strip(host, primary_center, *primary_span, fw, t, along_u=along_u,
                             features=features, key='left_mixed_u_strip_primary')

    primary = build_primary()
    # Branch spans stop at the actual formed side walls, not the opposite
    # strip's centreline, material width, or either neutral plane.
    across = 1 if along_u else 0
    across_coords = [_uv(host, point)[across] for tri in primary.world_triangles for point in tri]
    stops = min(across_coords), max(across_coords)
    fragments = (other_span[0], stops[0]), (stops[1], other_span[1])
    branches = []
    host_contacts = list(_strip_end_contacts(body, primary, host, opening, along_u=along_u))
    junction_contacts = []
    world_axis, transverse = (1, 2) if along_u else (2, 1)

    def plane(coord):
        uv = (branch_center, coord) if along_u else (coord, branch_center)
        return _world(host, *uv)[world_axis]

    for index, span in enumerate(fragments):
        if span[1]-span[0] <= TOL:
            raise ValueError(_PREFIX + 'TOO_NARROW')
        name = ('min', 'max')[index]
        branch = _folded_strip(host, branch_center, *span, fw, t, along_u=not along_u,
                               key=f'left_mixed_u_strip_branch_{name}')
        branches.append(branch)
        bounds = triangle_bounds(branch.world_triangles)
        window = box(bounds[0][0], bounds[transverse][0], bounds[0][1], bounds[transverse][1])
        sign = (1 if along_u else -1) * (-1 if index == 0 else 1)
        junction_contacts.append(_contact(
            primary, f'junction:{name}', branch, 'terminal:junction',
            world_axis, plane(stops[index]), sign, window,
        ))
        boundary_axis = 'v' if along_u else 'u'
        host_contacts.append(_contact(
            body, f'left_opening:{boundary_axis}_{name}', branch, 'terminal:opening',
            world_axis, plane(other_span[index]), -sign, window,
        ))

    strips = (primary, *branches)
    for strip in strips:
        _require_strip_outside_body_boundary(body, strip)
    # Closed meshes proven by the Fold owner. A separating world axis is
    # mandatory for every pair; coplanar terminals then permit only contact.
    covers, seats, footprints = _covers_and_seats(physical, host, body, spec, opening, u, v, strips)
    pairs = ()
    if screw_rows:
        def rebuild_strip(index, features):
            if index == 0:
                return build_primary(features)
            return _folded_strip(
                host, branch_center, *fragments[index-1], fw, t,
                along_u=not along_u, features=features,
                key=strips[index].part_key,
            )

        def rebuild_cover(index, features):
            return _cover(host, covers[index].part_key, spec, footprints[index],
                          spec.thickness, features=features)

        strips, covers, seats, pairs = _apply_pairs(
            host, strips, covers, seats, screw_rows, rebuild_strip, rebuild_cover, t, spec.thickness,
        )
    if body_screw_rows:
        body, covers, host_pairs = _apply_body_pairs(
            physical, proposal, host, body, covers, footprints, body_screw_rows, pairs,
        )
        pairs = (*pairs, *host_pairs)
        for strip in strips:
            _require_strip_outside_body_boundary(body, strip)
        if any(abs(_seat_polygon(host, strip, cover).area-seat.area_mm2) > TOL
               for seat in seats for strip in strips for cover in covers
               if (seat.strip_id, seat.cover_id) == (strip.part_key, cover.part_key)):
            raise ValueError(_PREFIX + 'SCREW_CONTACT_CHANGED')
    added = (*strips, *covers)
    obstacles = tuple(physical.part(key) for key in ('head', 'tail', 'lid'))
    for a, b in combinations(added, 2):
        _require_separated(a, b)
    for part in added:
        for obstacle in obstacles:
            _require_separated(part, obstacle)
    for cover in covers:
        _require_separated(cover, body)
    if primary_profile is None:
        result_type = MixedUStripJunctionCheck
    else:
        result_type = {'flat': MixedFlatPrimaryCheck, 'l': MixedLPrimaryCheck}[primary_style]
    return result_type(
        opening, axis, (primary_span, *fragments), strips, covers, seats,
        tuple(host_contacts), tuple(junction_contacts), body, pairs,
    )
