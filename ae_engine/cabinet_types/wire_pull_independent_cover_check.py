"""Check independent flat overlays on the saved left split openings."""
from dataclasses import dataclass, replace
from hashlib import sha256
from itertools import combinations
from math import isclose, isfinite
from pathlib import Path

from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from ..assembly_geometry_primitives import triangle_bounds
from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph
from .wire_pull_holes import _world, confirm_topology, left_split_openings
from .wire_pull_project import KEY, _resolved_geometry, _side_flat_cover_contact_skins
from .wire_pull_saved_export import _read, _volume
from .wire_pull_shared_opening_strip_check import _cover
from .wire_pull_topology import TOL, _require_closed

_PREFIX = 'WIRE_PULL_INDEPENDENT_COVER_'


@dataclass(frozen=True)
class IndependentCoversCheck:
    source_sha256: str
    geometry: object
    opening_ids: tuple[str, ...]
    contact_areas_mm2: tuple[float, ...]
    clearance_mm: float | None
    warning_code: str = 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'
    fixed_pairs: tuple = ()


def _project_uv_rectangle(host, bounds):
    return Polygon([_world(host,u,v)[1:] for u,v in tuple(box(*bounds).exterior.coords)])


def _checked_seat(host, body, spec, part_key, footprint, thickness, own_opening, other_opening):
    u0,v0,u1,v1 = footprint
    if not u0 < u1 or not v0 < v1 or not box(*host.flat_bounds).covers(box(*footprint)):
        raise ValueError(_PREFIX+'FOOTPRINT_INVALID')
    du,dv = host.flat_bounds[:2]
    cover = _cover(host,part_key,spec,(u0-du,v0-dv,u1-du,v1-dv),thickness)
    _require_closed(cover.world_triangles)
    plane = host.world_origin[0]
    lo,hi = triangle_bounds(cover.world_triangles)[0]
    if abs(hi-plane)>TOL or abs(hi-lo-thickness)>TOL:
        raise ValueError(_PREFIX+'EXTERIOR_PLACEMENT_REQUIRED')
    body_skin, cover_skin = _side_flat_cover_contact_skins(body,cover,plane,-1)
    if (cover_skin.geom_type!='Polygon' or not cover_skin.is_valid or cover_skin.interiors
            or cover_skin.symmetric_difference(_project_uv_rectangle(host,footprint)).area>TOL
            or not isclose(_volume(cover.world_triangles),cover_skin.area*(hi-lo),rel_tol=1e-10,abs_tol=TOL)):
        raise ValueError(_PREFIX+'PHYSICAL_FOOTPRINT_CHANGED')
    if not cover_skin.contains_properly(own_opening):
        raise ValueError(_PREFIX+'OPENING_MISMATCH')
    if cover_skin.intersects(other_opening):
        raise ValueError(_PREFIX+'OTHER_OPENING_INTERSECTION')
    contact = cover_skin.intersection(body_skin)
    if contact.area<=TOL or cover_skin.difference(body_skin).symmetric_difference(own_opening).area>TOL:
        raise ValueError(_PREFIX+'SEAT_CONTACT_UNVERIFIED')
    return cover,cover_skin,(lo,hi),contact.area


def _parse_placements(placements, *, partial=False, detached=False, three_replay=False):
    # v14 confirm/replay retains its original two-seat (or withdrawal) contract.
    counts = (1, 2, 3) if three_replay else ((2, 3) if detached else ((1, 2) if partial else (2,)))
    if not isinstance(placements, (tuple, list)) or len(placements) not in counts:
        raise ValueError(_PREFIX+('TWO_OR_THREE_PLACEMENTS_REQUIRED' if detached else 'TWO_PLACEMENTS_REQUIRED'))
    inputs = {}
    for row in placements:
        if not isinstance(row,(tuple,list)) or len(row)!=3:
            raise ValueError(_PREFIX+'PLACEMENT_INVALID')
        opening_id, footprint, thickness = row
        if (type(opening_id) is not str or not opening_id or opening_id in inputs
                or not isinstance(footprint,(tuple,list)) or len(footprint)!=4
                or any(type(x) not in (int,float) or not isfinite(x) for x in (*footprint,thickness))
                or thickness<=0):
            raise ValueError(_PREFIX+'PLACEMENT_INVALID')
        inputs[opening_id] = (footprint, thickness)

    return inputs


def preview(project_path, *, expected_source_sha256, identity, placements):
    if identity != ('box_body','left'):
        raise ValueError(_PREFIX+'FACE_REQUIRED')
    if (not isinstance(expected_source_sha256,str) or len(expected_source_sha256)!=64
            or any(c not in '0123456789abcdef' for c in expected_source_sha256)):
        raise ValueError('WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED')
    inputs = _parse_placements(placements, detached=True)
    path = Path(project_path).absolute()
    digest, proposal, _, snapshot, _, fixed = _read(path,expected_source_sha256)
    if snapshot[KEY]['version']!=1 or fixed is not None:
        raise ValueError(_PREFIX+'SPLIT_SOURCE_REQUIRED')
    result = _solve(proposal, inputs, digest, detached=True)
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
    return result


def _solve(proposal, inputs, digest, *, fixed_rows=(), detached=False, three_replay=False,
           retained_pairs_preview=False):
    """Solve physical contact from canonical source for both preview and replay."""
    opening_rows = left_split_openings(proposal)
    ids = tuple(key for key, _ in opening_rows)
    if retained_pairs_preview:
        from .wire_pull_independent_cover_fixed_pairs import parse_rows
        valid = (three_replay and not detached and len(ids) == 3 and len(inputs) == 2
                 and set(inputs).issubset(ids) and set(parse_rows(fixed_rows, ids)) == set(inputs))
    elif three_replay:
        # V19 replay never supplies fixed_rows. The separate v21 owner may
        # use the existing cutter only after validating all three saved seats.
        valid = (len(ids) == 3 and bool(inputs) and set(inputs).issubset(ids)
                 and (not fixed_rows or set(inputs) == set(ids)))
    elif detached:
        valid = len(ids) in (2, 3) and set(inputs) == set(ids) and not fixed_rows
    else:
        valid = len(ids) == 2 and bool(inputs) and set(inputs).issubset(ids)
    if not valid:
        raise ValueError(_PREFIX+'OPENING_IDS_CHANGED')
    physical = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    body = physical.part('box_body')
    host, = (face for face in body.mounting_faces if face.face_id == 'left')
    if (host.outward_normal != (-1, 0, 0)
            or any(triangle_bounds(p.world_triangles)[0][0] < host.world_origin[0]-TOL
                   for p in physical.parts)):
        raise ValueError(_PREFIX+'EXTERIOR_SOURCE_REQUIRED')
    apertures = tuple(_project_uv_rectangle(host, uv) for _, uv in opening_rows)
    active = tuple((i, key) for i, key in enumerate(ids) if key in inputs)
    keys = tuple('left_independent_cover:'+key for _, key in active)
    checked = tuple(_checked_seat(host, body, proposal.spec, part_key, *inputs[key],
                                  apertures[i], unary_union(tuple(a for j, a in enumerate(apertures) if j != i)))
                    for part_key, (i, key) in zip(keys, active))
    clearance = None
    for (_, skin_a, span_a, _), (_, skin_b, span_b, _) in combinations(checked, 2):
        area = skin_a.intersection(skin_b).area
        normal_depth = min(span_a[1], span_b[1])-max(span_a[0], span_b[0])
        if area > TOL and normal_depth > TOL:
            raise ValueError(_PREFIX+f'PAIR_PENETRATION: {area*normal_depth:g} mm³')
        gap = skin_a.distance(skin_b)
        if gap <= TOL:
            raise ValueError(_PREFIX+'PAIR_CLEARANCE_UNVERIFIED')
        clearance = gap if clearance is None else min(clearance, gap)
    joints = tuple(AssemblyJoint(key+':left', key, 'box_body', 'inner', 'left',
                   AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.USER_ADDED, direction='-X')
                   for key in keys)
    covers = tuple(row[0] for row in checked)
    pairs = ()
    areas = tuple(row[3] for row in checked)
    if fixed_rows:
        from .wire_pull_independent_cover_fixed_pairs import cut
        physical,covers,pairs,areas = cut(physical,proposal,host,inputs,checked,
                                     tuple(key for _,key in active),fixed_rows)
    parts = (*physical.parts, *covers)
    graph = ResolvedAssemblyGraph(tuple(p.part_key for p in parts), (*physical.joints, *joints))
    bounds = triangle_bounds(tuple(t for p in parts for t in p.world_triangles))
    detached = replace(physical, parts=parts, joint_graph=graph, outside_bounds=bounds)
    return IndependentCoversCheck(digest, _resolved_geometry(detached),
                                  tuple(key for _, key in active),
                                  areas, clearance, fixed_pairs=pairs)
