"""Source-bound seal holes on one confirmed rear overlay, for CHECK only."""
from dataclasses import dataclass
from math import isclose
from types import SimpleNamespace

from shapely.geometry import box

from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ..assembly_geometry_primitives import triangle_bounds
from ..physical_sheet_features import with_physical_sheet_features
from ..project_feature_codec import _decode, _encode
from .wire_pull_face_selection import _rear_overlay_face
from .wire_pull_holes import HoleMember, _face, _member
from .wire_pull_left_pair_check import _validate_overlay_pair
from .wire_pull_project import (
    KEY, _bare_proposal, _normalized_snapshot_from_restored_project,
    _rear_flat_cover_contact_skins, _resolved_geometry, _restore_project,
    _verify_rear_flat_cover_check,
)
from .wire_pull_saved_export import _volume
from .wire_pull_topology import TOL, resolve

_PREFIX = 'WIRE_PULL_REAR_SEAL_'


@dataclass(frozen=True)
class RearSealCheck:
    geometry: object
    members: tuple[HoleMember, ...]
    fixed_member_ids: tuple[tuple[str, str, str], ...]
    warnings: tuple[str, ...] = (_PREFIX+'CHECK_ONLY',)


def _rail_points(fixed, direction, offset, opposite):
    prefix = 'fixed:rear_flat_cover:'
    labels = ('bl', 'br', 'tr', 'tl')
    corners = {m.group_id[len(prefix):]: m.world[:2] for m in fixed.members
               if m.part_key == 'box_body' and m.face_id == 'rear'
               and m.group_id in tuple(prefix+label for label in labels)}
    if set(corners) != set(labels):
        raise ValueError(_PREFIX+'RETAINED_RIM_REQUIRED')
    left, bottom = corners['bl']
    right, top = corners['tr']
    if (not left < right or not bottom < top or corners['tl'] != (left, top)
            or corners['br'] != (right, bottom)):
        raise ValueError(_PREFIX+'RETAINED_RIM_REQUIRED')
    if offset >= (right-left if direction == 'horizontal' else top-bottom):
        raise ValueError(_PREFIX+'RAIL_OFFSET_EXCEEDS_SPAN')
    if direction == 'horizontal':
        return ((left+offset, bottom if opposite else top),
                (right-offset, top if opposite else bottom))
    return ((left, bottom+offset if opposite else top-offset),
            (right, top-offset if opposite else bottom+offset))


def preview(snapshot, *, expected_snapshot, identity, rail_direction, rail_offset_mm, opposite_diagonal):
    _, _, check = _solve(snapshot, expected_snapshot=expected_snapshot, identity=identity,
        rail_direction=rail_direction, rail_offset_mm=rail_offset_mm,
        opposite_diagonal=opposite_diagonal)
    return check


def _solve(snapshot, *, expected_snapshot, identity, rail_direction, rail_offset_mm, opposite_diagonal):
    if identity != ('box_body', 'rear'):
        raise ValueError(_PREFIX+'FACE_REQUIRED')
    if not isinstance(snapshot, dict) or expected_snapshot is None or _encode(snapshot) != _encode(expected_snapshot):
        raise ValueError(_PREFIX+'SOURCE_CHANGED')
    if type(rail_offset_mm) not in (int,float) or not 1 <= rail_offset_mm <= 200:
        raise ValueError(_PREFIX+'RAIL_OFFSET_INVALID')
    if rail_direction not in ('horizontal', 'vertical') or type(opposite_diagonal) is not bool:
        raise ValueError(_PREFIX+'DIRECTION_OR_DIAGONAL_INVALID')
    source = _decode(snapshot)
    record = source.get(KEY)
    if not isinstance(record,dict) or record.get('version') != 3:
        raise ValueError(_PREFIX+'SINGLE_CONFIRMED_REAR_REQUIRED')
    restored = _restore_project(source, return_fixed_holes=True)
    proposal, _, physical, fixed = restored
    if physical is None or fixed is None:
        raise ValueError(_PREFIX+'SINGLE_CONFIRMED_REAR_REQUIRED')
    if _encode(_normalized_snapshot_from_restored_project(source, restored)) != _encode(source):
        raise ValueError(_PREFIX+'SOURCE_CHANGED')

    body, cover = physical.part('box_body'), physical.part('rear_flat_cover')
    parts = (body, cover)
    faces = (_face(body,'rear'), _face(cover,'outer'))
    if (_rear_overlay_face(_resolved_geometry(physical)) != faces[1]
            or fixed.joint_id != 'rear_flat_cover:rear'
            or any(f.outward_normal != (0,0,-1) for f in faces)):
        raise ValueError(_PREFIX+'JOINT_SOURCE_REQUIRED')
    skins_source = SimpleNamespace(part=lambda key: SimpleNamespace(
        world_triangles=physical.part(key).formed_world_triangles))
    host_skin, cover_skin = _rear_flat_cover_contact_skins(skins_source, faces[0].world_origin[2])
    contact = host_skin.intersection(cover_skin)
    if not contact.is_valid or contact.geom_type != 'Polygon':
        raise ValueError(_PREFIX+'CONTACT_INSUFFICIENT')
    points = _rail_points(fixed, rail_direction, rail_offset_mm, opposite_diagonal)

    members, prior = [], ([], [])
    existing = {m.group_id for m in (*proposal.members, *fixed.members)}
    for label, center in zip(('first','second'), points):
        group = 'seal:rear_flat_cover:'+label
        if group in existing:
            raise ValueError(_PREFIX+'GROUP_CONFLICT')
        pair = tuple(_member(group,'seal',part,face,center,diameter)
                     for part,face,diameter in zip(parts,faces,(13.,16.)))
        _, footprints = _validate_overlay_pair(parts,faces,contact,
                                               tuple(m.feature for m in pair),(0,1),_PREFIX)
        for seen, footprint in zip(prior, footprints):
            if any(footprint.intersects(p) for p in seen):
                raise ValueError(_PREFIX+'GROUPS_OVERLAP')
            seen.append(footprint)
        members.extend(pair)

    renders = {p.part_key:p.render_data for p in physical.parts}
    for part in parts:
        renders[part.part_key] = with_physical_sheet_features(
            part.part_key, part.render_data, tuple(m.feature for m in members if m.part_key == part.part_key))
    bare = _bare_proposal(proposal)
    u0,v0,u1,v1 = faces[1].flat_bounds
    thickness = proposal.spec.rear_flat_cover_thickness_mm
    cut = resolve(bare.spec, render_transform=lambda key,_: renders[key],
                  rear_flat_cover=(u1-u0,v1-v0,thickness))
    before_bounds = triangle_bounds(tuple(t for p in physical.parts for t in p.formed_world_triangles))
    geometry = _resolved_geometry(cut)
    if (cut.joints != physical.joints or cut.outside_bounds != before_bounds
            or cut.manufacturing_verified
            or any(a.mounting_faces != b.mounting_faces for a,b in zip(cut.parts,physical.parts))
            or any(geometry.part(key) != physical.part(key) for key in ('head','tail','lid'))):
        raise ValueError(_PREFIX+'ASSEMBLY_CHANGED')
    _verify_rear_flat_cover_check(cut, bare.spec.thickness, box(*fixed.opening_bounds_xy))
    for part, span in zip(parts, (bare.spec.thickness, thickness)):
        new = cut.part(part.part_key)
        expected = _volume(part.formed_world_triangles)-(part.render_data.material.area-new.render_data.material.area)*span
        if (not diagnose_world_mesh_triangle_edge_incidence(new.world_triangles).edges_manifold_closed
                or not isclose(_volume(new.world_triangles),expected,rel_tol=1e-10,abs_tol=TOL)):
            raise ValueError(_PREFIX+'THROUGH_MATERIAL_UNVERIFIED')

    fixed_ids = tuple((m.group_id,m.part_key,m.face_id) for m in fixed.members)
    return source, restored, RearSealCheck(geometry,tuple(members),fixed_ids)
