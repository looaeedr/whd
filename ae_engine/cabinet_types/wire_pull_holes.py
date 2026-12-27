"""Standard wire-pull P1 hole candidate. No production admission or GUI math."""
from dataclasses import dataclass, replace
from math import ceil, isfinite

from shapely.geometry import LineString, Point, box

from ..assembly_geometry_primitives import triangle_bounds
from ..physical_sheet_features import with_physical_sheet_features
from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor, ProfileFeature
from ..sheetmetal_feature_surface import _feature_footprint
from ..sheetmetal_geometry import Vec2
from ..sheetmetal_drawing import CirclePrimitive, LinePrimitive, PolylinePrimitive
from .policy import resolve_standard_cabinet_topology as resolve
from .wire_pull_topology import TOL


FIXED_LAYOUT_LEGACY = "legacy_pitch"
FIXED_LAYOUT_SPAN_TIERS = "span_tiers_600_1300_1900"


@dataclass(frozen=True)
class HoleDefaults:
    fixed_pitch: float = 500.
    seal_offset: float = 100.
    anchor_break: float = 1000.
    anchor_near: float = 100.
    anchor_far: float = 150.
    anchor_extra: float = 1800.


@dataclass(frozen=True)
class HoleOptions:
    defaults: HoleDefaults = HoleDefaults()
    fixed: bool = True
    seal: bool = True
    anchor: bool = True
    opposite_diagonal: bool = False
    # Legacy persisted snapshots omit this key and retain their exact pitch.
    fixed_layout: str = FIXED_LAYOUT_LEGACY
    # None preserves the legacy rear-only automatic anchor source. An explicit
    # tuple is the Engine-owned set of original physical faces to generate.
    anchor_faces: tuple[tuple[str, str], ...] | None = None


def _fixed_division_count(span, options):
    if options.fixed_layout == FIXED_LAYOUT_SPAN_TIERS:
        # Endpoints already belong to the support. Strict tiers add interior
        # centers, not a cumulative number of holes or a maximum pitch.
        return 1 + sum(span > limit for limit in (600., 1300., 1900.))
    count = max(1, ceil(span / options.defaults.fixed_pitch))
    if count > 10000:
        raise ValueError("WIRE_PULL_HOLE_COUNT_EXCESSIVE")
    return count


@dataclass(frozen=True)
class HoleMember:
    group_id: str
    kind: str
    part_key: str
    face_id: str
    world: tuple
    feature: object


@dataclass(frozen=True)
class HoleAddition:
    """A stable explicit group: legacy world XY or selected-face flat UV.

    A selected-face UV source may name one of the original physical plates.
    Old rear XY and body-side UV records retain their original owner encoding.
    """
    group_id: str
    kind: str
    face_id: str
    xy: tuple[float, float] | None
    face_uv: tuple[float, float] | None = None
    part_key: str | None = None


_BODY_UV_ANCHOR_NORMALS = {("box_body", "left"): (-1, 0, 0),
                           ("box_body", "right"): (1, 0, 0)}
_OUTER_UV_ANCHOR_NORMALS = {("head", "outer"): (0, 1, 0),
                            ("tail", "outer"): (0, -1, 0),
                            ("lid", "outer"): (0, 0, 1)}
UV_ANCHOR_NORMALS = {**_BODY_UV_ANCHOR_NORMALS, **_OUTER_UV_ANCHOR_NORMALS}


def addition_owner(addition):
    """Resolve the discriminated source identity, never infer an outer owner."""
    if not isinstance(addition.face_id, str) or (addition.part_key is not None and not isinstance(addition.part_key, str)):
        raise ValueError("WIRE_PULL_HOLE_ADDITION_OWNER_UNSUPPORTED")
    identity = (addition.part_key, addition.face_id)
    if addition.part_key is None:
        if addition.face_id == "outer":
            raise ValueError("WIRE_PULL_HOLE_ADDITION_OWNER_UNSUPPORTED")
        return ("box_body", addition.face_id)
    if (addition.kind != "anchor" or identity not in _OUTER_UV_ANCHOR_NORMALS
            or addition.xy is not None or addition.face_uv is None):
        raise ValueError("WIRE_PULL_HOLE_ADDITION_OWNER_UNSUPPORTED")
    return identity


def addition_position_space(kind, face_id, part_key=None):
    if not isinstance(face_id, str) or (part_key is not None and not isinstance(part_key, str)):
        return "XY"
    identity = ("box_body" if part_key is None else part_key, face_id)
    return "UV" if kind == "anchor" and identity in UV_ANCHOR_NORMALS else "XY"


def _side_source(addition):
    return addition_position_space(addition.kind, addition.face_id, addition.part_key) == "UV"


def group_position(proposal, group_id):
    """Project the current group input in the same coordinate space it owns."""
    addition = next((a for a in proposal.additions if a.group_id == group_id), None)
    auto_identity = None
    if isinstance(group_id, str):
        parts = group_id.split(":")
        if len(parts) == 4 and parts[:2] == ["anchor", "auto"]:
            auto_identity = next(((owner, face_id) for name, owner, face_id in _AUTO_ANCHOR_FACE_OWNERS
                                  if name == parts[2]), None)
    uv = (addition is not None and _side_source(addition)) or auto_identity is not None
    if uv:
        owner, face_id = addition_owner(addition) if addition is not None else auto_identity
        matches = [m for m in proposal.members if m.group_id == group_id
                   and (m.part_key, m.face_id) == (owner, face_id)]
    else:
        matches = [m for m in proposal.members if m.group_id == group_id and m.part_key == "box_body"]
    if len(matches) != 1:
        raise ValueError("WIRE_PULL_HOLE_GROUP_SOURCE_REQUIRED")
    member = matches[0]
    if uv:
        return "UV", (member.feature.offset.x, member.feature.offset.y)
    return "XY", member.world[:2]


@dataclass(frozen=True)
class HoleSizeOverride:
    """Explicit member dimensions; defaults remain independent of edits."""
    group_id: str
    part_key: str
    diameter: float | None = None
    slot_width: float | None = None
    slot_length: float | None = None


@dataclass(frozen=True)
class HoleAlternative:
    group_id: str
    xy: tuple[float, float]
    overrides: tuple


@dataclass(frozen=True)
class HoleProposal:
    spec: object
    options: HoleOptions
    overrides: tuple
    manual: tuple
    members: tuple
    conflicts: tuple
    additions: tuple = ()
    removed: tuple = ()
    alternatives: tuple = ()
    sizes: tuple = ()


def member_size(proposal, group_id, part_key):
    """Read the selected physical member's current dimensions, not defaults.

    Profile points are the Engine's unrotated capsule source. This projection
    never changes a Feature, and does not admit any additional hole type.
    """
    matches = [m for m in proposal.members
               if m.group_id == group_id and m.part_key == part_key]
    if len(matches) != 1:
        raise ValueError("WIRE_PULL_HOLE_MEMBER_SOURCE_REQUIRED")
    member = matches[0]
    feature = member.feature
    if isinstance(feature, CircleFeature):
        return HoleSizeOverride(group_id, part_key, diameter=feature.diameter)
    if (isinstance(feature, ProfileFeature) and member.kind == "fixed"
            and member.part_key == "lid"):
        xs = [p.x for p in feature.points]
        ys = [p.y for p in feature.points]
        return HoleSizeOverride(group_id, part_key,
                                slot_width=max(ys)-min(ys), slot_length=max(xs)-min(xs))
    raise ValueError("WIRE_PULL_HOLE_MEMBER_KIND_UNSUPPORTED")


def _positive(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value <= 0:
        raise ValueError("WIRE_PULL_HOLE_INVALID_DEFAULT")
    return float(value)


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _world(face, u, v):
    u0, v0, _, _ = face.flat_bounds
    return tuple(o+(u-u0)*a+(v-v0)*b for o,a,b in
                 zip(face.world_origin, face.u_direction, face.v_direction))


def _uv(face, world):
    delta = tuple(a-b for a,b in zip(world, face.world_origin))
    return (face.flat_bounds[0]+_dot(delta,face.u_direction),
            face.flat_bounds[1]+_dot(delta,face.v_direction))


def _face(part, key):
    found = [f for f in part.mounting_faces if f.face_id == key]
    if len(found) != 1 or found[0].part_key != part.part_key:
        raise ValueError("WIRE_PULL_HOLE_FACE_SOURCE_REQUIRED:"+key)
    return found[0]


def _face_world_bounds(face):
    u0,v0,u1,v1 = face.flat_bounds
    pts = [_world(face,u,v) for u in (u0,u1) for v in (v0,v1)]
    return tuple((min(p[i] for p in pts),max(p[i] for p in pts)) for i in range(3))


def _rear_bounds(body, rear):
    # Formed exterior skin includes the adjacent corner miter extension;
    # flat UV bounds are NOT the outside width for threshold decisions.
    if rear.outward_normal != (0,0,-1):
        raise ValueError("WIRE_PULL_REAR_DIRECTION_UNSUPPORTED")
    plane = rear.world_origin[2]
    pts = [p for tri in body.world_triangles
           if all(abs(p[2]-plane) <= TOL for p in tri) for p in tri]
    if not pts:
        raise ValueError("WIRE_PULL_REAR_OUTSIDE_SOURCE_REQUIRED")
    return tuple((min(p[i] for p in pts),max(p[i] for p in pts)) for i in (0,1))


def _anchor_points(bounds, d):
    rows=[]
    for lo,hi in bounds:
        span=hi-lo
        inset=d.anchor_near if span <= d.anchor_break+TOL else d.anchor_far
        if hi-inset <= lo+inset+TOL:
            raise ValueError("WIRE_PULL_ANCHOR_MATERIAL_INSUFFICIENT")
        rows.append((lo+inset,hi-inset,(lo+hi)/2,span>d.anchor_extra+TOL))
    x0,x1,xm,extra_x=rows[0]; y0,y1,ym,extra_y=rows[1]
    points=[("bl",x0,y0),("br",x1,y0),("tl",x0,y1),("tr",x1,y1)]
    if extra_x: points.extend((("bottom-mid",xm,y0),("top-mid",xm,y1)))
    if extra_y: points.extend((("left-mid",x0,ym),("right-mid",x1,ym)))
    return points


_AUTO_ANCHOR_FACE_OWNERS = (
    ("rear", "box_body", "rear"),
    ("left", "box_body", "left"),
    ("right", "box_body", "right"),
    ("head", "head", "outer"),
    ("tail", "tail", "outer"),
    ("lid", "lid", "outer"),
)


def _formed_face_plane_bounds(part, face):
    """Measure the real formed skin in the MountFace's own world datum."""
    origin = face.world_origin
    normal = face.outward_normal
    points = []
    for triangle in part.world_triangles:
        if all(abs(sum((point[i] - origin[i]) * normal[i] for i in range(3))) <= TOL
               for point in triangle):
            points.extend(triangle)
    if not points:
        raise ValueError("WIRE_PULL_ANCHOR_FACE_SOURCE_REQUIRED:" + face.face_id)
    projected = [
        (sum((point[i] - origin[i]) * face.u_direction[i] for i in range(3)),
         sum((point[i] - origin[i]) * face.v_direction[i] for i in range(3)))
        for point in points
    ]
    return tuple((min(point[axis] for point in projected),
                  max(point[axis] for point in projected)) for axis in (0, 1))


def _slot(width, length):
    width,length=_positive(width),_positive(length)
    if length<=width:
        raise ValueError("WIRE_PULL_HOLE_SLOT_LENGTH_INVALID")
    a=(length-width)/2
    shape=LineString(((-a,0.),(a,0.))).buffer(width/2,quad_segs=32)
    return tuple(Vec2(x,y) for x,y in shape.exterior.coords[:-1])


def _member(group, kind, part, face, xy, diameter, *, slot_rotation=None):
    # Use the actual face plane and its own UV transform; this P1 has Z-normal
    # front/rear only, and the two paired world points are deliberately distinct.
    if face.outward_normal not in ((0,0,1),(0,0,-1)):
        raise ValueError("WIRE_PULL_HOLE_DIRECTION_UNSUPPORTED")
    p=(xy[0],xy[1],face.world_origin[2])
    return _member_at_world(group, kind, part, face, p, diameter, slot_rotation=slot_rotation)


def _member_at_world(group, kind, part, face, p, diameter, *, slot_rotation=None):
    u,v=_uv(face,p)
    kw=dict(anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,offset=Vec2(u,v),
            layer="CUTTING",source_type="WIRE_PULL_"+kind.upper(),
            source_params=(("group_id",group),("face_id",face.face_id)))
    if slot_rotation is None:
        feature=CircleFeature(diameter=diameter,**kw)
    else:
        # Existing ProfileFeature/FinalScene path for a 9 x 13 capsule.
        feature=ProfileFeature(points=_slot(9.,13.),
                               rotation_deg=slot_rotation,**kw)
    return HoleMember(group,kind,part.part_key,face.face_id,p,feature)


def _protected_ink(render):
    for p in render.scene.primitives:
        if p.layer not in ("MARKING", "BLIND_HOLE"):
            continue
        if isinstance(p,CirclePrimitive):
            disk=Point(p.center.x,p.center.y).buffer(p.radius,quad_segs=32)
            yield disk if p.layer=="BLIND_HOLE" else disk.boundary
        elif isinstance(p,LinePrimitive):
            yield LineString(((p.p1.x,p.p1.y),(p.p2.x,p.p2.y)))
        elif isinstance(p,PolylinePrimitive):
            pts=[(v.x,v.y) for v in p.points]
            if p.closed: pts.append(pts[0])
            yield LineString(pts)
        else:
            raise ValueError("WIRE_PULL_HOLE_PROTECTED_INK_UNSUPPORTED")


# One rear opening on the original body in the first P2 slice. The shared
# ProfileFeature serializer persists the source tag along with the contour.
REAR_OPENING = "WIRE_PULL:box_body:rear:cover_opening"
RIGHT_OPENING = "WIRE_PULL:box_body:right:side_opening"
LEFT_OPENING = "WIRE_PULL:box_body:left:side_opening"
LEFT_SPLIT_OPENING = "WIRE_PULL:box_body:left:split_opening:v1"
HEAD_OPENING = "WIRE_PULL:head:outer:cover_opening"
TAIL_OPENING = "WIRE_PULL:tail:outer:cover_opening"
_UNSET_LEFT_OPENING_BOUNDS = object()
_UNSET_HEAD_OPENING_BOUNDS = object()
_UNSET_TAIL_OPENING_BOUNDS = object()


def _opening_profile(bounds, source_type, error_prefix):
    if not isinstance(bounds, (tuple, list)) or len(bounds) != 4:
        raise ValueError(error_prefix + "_BOUNDS_INVALID")
    x, y, right, top = bounds
    if any(type(n) not in (float, int) or not isfinite(n) for n in bounds) or right <= x or top <= y:
        raise ValueError(error_prefix + "_BOUNDS_INVALID")
    w, h = right-x, top-y
    return ProfileFeature(tuple(Vec2(u,v) for u,v in ((0,0),(w,0),(w,h),(0,h))),
                          FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(x,y), source_type=source_type)


def _rear_profile(bounds):
    if not isinstance(bounds, (tuple, list)) or len(bounds) != 4:
        raise ValueError("WIRE_PULL_REAR_OPENING_BOUNDS_INVALID")
    x, y, right, top = bounds
    if any(type(n) not in (float, int) or not isfinite(n) for n in bounds) or right <= x or top <= y:
        raise ValueError("WIRE_PULL_REAR_OPENING_BOUNDS_INVALID")
    w, h = right-x, top-y
    return ProfileFeature(tuple(Vec2(u,v) for u,v in ((0,0),(w,0),(w,h),(0,h))),
                          FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(x,y), source_type=REAR_OPENING)


def _right_profile(bounds):
    return _opening_profile(bounds, RIGHT_OPENING, "WIRE_PULL_RIGHT_OPENING")


def _left_profile(bounds):
    return _opening_profile(bounds, LEFT_OPENING, "WIRE_PULL_LEFT_OPENING")


def _head_profile(bounds):
    return _opening_profile(bounds, HEAD_OPENING, "WIRE_PULL_HEAD_OPENING")


def _tail_profile(bounds):
    return _opening_profile(bounds, TAIL_OPENING, "WIRE_PULL_TAIL_OPENING")


def _set_body_opening(proposal, source_type, profile_factory, bounds):
    confirm(proposal.spec, proposal, manual=proposal.manual)
    manual = dict(proposal.manual)
    previous = manual.get("box_body", ())
    retained = tuple(f for f in previous if f.source_type != source_type)
    if bounds is None and retained == previous:
        return proposal
    if bounds is not None:
        retained += (profile_factory(bounds),)
    if retained:
        manual["box_body"] = retained
    else:
        manual.pop("box_body", None)
    fresh = propose(proposal.spec, proposal.options, manual=manual.items(),
                    overrides=proposal.overrides, additions=proposal.additions,
                    removed=proposal.removed, sizes=proposal.sizes)
    confirm(proposal.spec, fresh, manual=fresh.manual)
    return fresh


def _body_opening_bounds(proposal, source_type, profile_factory, error_prefix):
    confirm(proposal.spec, proposal, manual=proposal.manual)
    openings = tuple(f for f in dict(proposal.manual).get("box_body", ())
                     if f.source_type == source_type)
    if not openings:
        return None
    if len(openings) != 1 or not isinstance(openings[0], ProfileFeature):
        raise ValueError(error_prefix + "_PROFILE_INVALID")
    feature = openings[0]
    if len(feature.points) != 4:
        raise ValueError(error_prefix + "_PROFILE_INVALID")
    x, y = feature.offset.x, feature.offset.y
    corner = feature.points[2]
    bounds = (x, y, x + corner.x, y + corner.y)
    if feature != profile_factory(bounds):
        raise ValueError(error_prefix + "_PROFILE_INVALID")
    return bounds


def set_rear_opening(proposal, bounds):
    """Replace the single rear configuration, or selectively cancel with None."""
    confirm(proposal.spec, proposal, manual=proposal.manual)
    manual = dict(proposal.manual)
    retained = tuple(f for f in manual.get("box_body", ()) if f.source_type != REAR_OPENING)
    if bounds is None and retained == manual.get("box_body", ()):
        return proposal
    if bounds is not None:
        retained += (_rear_profile(bounds),)
    if retained:
        manual["box_body"] = retained
    else:
        manual.pop("box_body", None)
    fresh = propose(proposal.spec, proposal.options, manual=manual.items(),
                    overrides=proposal.overrides, additions=proposal.additions,
                    removed=proposal.removed, sizes=proposal.sizes)
    confirm(proposal.spec, fresh, manual=fresh.manual)
    return fresh


def rear_opening_bounds(proposal):
    """Read the saved canonical rear opening bounds from an Engine proposal."""
    confirm(proposal.spec, proposal, manual=proposal.manual)
    openings = tuple(f for f in dict(proposal.manual).get("box_body", ())
                     if f.source_type == REAR_OPENING)
    if not openings:
        return None
    if len(openings) != 1 or not isinstance(openings[0], ProfileFeature):
        raise ValueError("WIRE_PULL_REAR_OPENING_PROFILE_INVALID")
    feature = openings[0]
    if len(feature.points) != 4:
        raise ValueError("WIRE_PULL_REAR_OPENING_PROFILE_INVALID")
    x, y = feature.offset.x, feature.offset.y
    corner = feature.points[2]
    bounds = (x, y, x + corner.x, y + corner.y)
    if feature != _rear_profile(bounds):
        raise ValueError("WIRE_PULL_REAR_OPENING_PROFILE_INVALID")
    return bounds


def set_right_opening(proposal, bounds):
    """Replace the operator-entered CUTTING rectangle on the Engine right MountFace."""
    return _set_body_opening(proposal, RIGHT_OPENING, _right_profile, bounds)


def right_opening_bounds(proposal):
    """Read the saved canonical right-side opening bounds, or None."""
    return _body_opening_bounds(
        proposal, RIGHT_OPENING, _right_profile, "WIRE_PULL_RIGHT_OPENING",
    )


def set_left_opening(proposal, bounds):
    """Replace the operator-entered CUTTING rectangle on the Engine left MountFace."""
    return _set_body_opening(proposal, LEFT_OPENING, _left_profile, bounds)


def left_opening_bounds(proposal):
    """Read the saved canonical left-side opening bounds, or None."""
    return _body_opening_bounds(
        proposal, LEFT_OPENING, _left_profile, "WIRE_PULL_LEFT_OPENING",
    )


def _left_split_opening_id(value):
    if (not isinstance(value, str) or not value or len(value) > 64
            or not value[0].isascii() or not value[0].isalnum()
            or any(not (c.isascii() and (c.isalnum() or c in "._-")) for c in value)):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_ID_INVALID")
    return value


def _left_split_profile(opening_id, bounds):
    opening_id = _left_split_opening_id(opening_id)
    feature = _left_profile(bounds)
    return replace(
        feature,
        source_type=LEFT_SPLIT_OPENING,
        source_params=(("face_id", "left"), ("opening_id", opening_id)),
    )


def _left_split_opening_record(feature):
    if not isinstance(feature, ProfileFeature) or len(feature.points) != 4:
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_PROFILE_INVALID")
    params = feature.source_params
    if (not isinstance(params, tuple) or len(params) != 2
            or params[0] != ("face_id", "left")
            or not isinstance(params[1], tuple) or len(params[1]) != 2
            or params[1][0] != "opening_id"):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_FACE_SOURCE_INVALID")
    opening_id = _left_split_opening_id(params[1][1])
    x, y = feature.offset.x, feature.offset.y
    corner = feature.points[2]
    bounds = (x, y, x + corner.x, y + corner.y)
    if feature != _left_split_profile(opening_id, bounds):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_PROFILE_INVALID")
    return opening_id, bounds


def set_left_split_openings(proposal, openings):
    """Replace only explicitly ID-tagged left-face split openings.

    Each row is ``(opening_id, (left, bottom, right, top))`` in the actual
    Engine left MountFace UV frame. No spacing, size, or cutout is inferred.
    The legacy single-opening source remains an independent compatible owner.
    """
    confirm(proposal.spec, proposal, manual=proposal.manual)
    if not isinstance(openings, (tuple, list)):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENINGS_REQUIRED")
    parsed = []
    seen = set()
    for row in openings:
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_SOURCE_INVALID")
        opening_id = _left_split_opening_id(row[0])
        if opening_id in seen:
            raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_ID_DUPLICATE")
        seen.add(opening_id)
        parsed.append(_left_split_profile(opening_id, row[1]))

    manual = dict(proposal.manual)
    previous = tuple(manual.get("box_body", ()))
    retained = tuple(f for f in previous if f.source_type != LEFT_SPLIT_OPENING)
    updated = retained + tuple(parsed)
    if updated:
        manual["box_body"] = updated
    else:
        manual.pop("box_body", None)
    fresh = propose(
        proposal.spec, proposal.options, manual=manual.items(),
        overrides=proposal.overrides, additions=proposal.additions,
        removed=proposal.removed, sizes=proposal.sizes,
    )
    confirm(fresh.spec, fresh, manual=fresh.manual)
    return fresh


def left_split_openings(proposal):
    """Return canonical stable IDs and bounds for saved left split openings."""
    confirm(proposal.spec, proposal, manual=proposal.manual)
    rows = []
    for feature in dict(proposal.manual).get("box_body", ()):
        if feature.source_type == LEFT_SPLIT_OPENING:
            rows.append(_left_split_opening_record(feature))
    ids = [opening_id for opening_id, _ in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_ID_DUPLICATE")
    return tuple(sorted(rows, key=lambda row: row[0]))


def remove_left_split_opening(proposal, opening_id):
    """Remove exactly one saved split opening while preserving other sources."""
    opening_id = _left_split_opening_id(opening_id)
    rows = left_split_openings(proposal)
    if not any(current_id == opening_id for current_id, _ in rows):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_NOT_FOUND")
    return set_left_split_openings(
        proposal, tuple(row for row in rows if row[0] != opening_id),
    )


def set_head_opening(proposal, bounds):
    """Replace the operator-entered CUTTING rectangle on head/outer."""
    confirm(proposal.spec, proposal, manual=proposal.manual)
    manual = dict(proposal.manual)
    previous = manual.get("head", ())
    retained = tuple(f for f in previous if f.source_type != HEAD_OPENING)
    if bounds is None and retained == previous:
        return proposal
    if bounds is not None:
        retained += (_head_profile(bounds),)
    if retained:
        manual["head"] = retained
    else:
        manual.pop("head", None)
    fresh = propose(proposal.spec, proposal.options, manual=manual.items(),
                    overrides=proposal.overrides, additions=proposal.additions,
                    removed=proposal.removed, sizes=proposal.sizes)
    confirm(proposal.spec, fresh, manual=fresh.manual)
    return fresh


def head_opening_bounds(proposal):
    """Read the Engine-owned canonical head/outer opening bounds, or None."""
    confirm(proposal.spec, proposal, manual=proposal.manual)
    openings = tuple(f for f in dict(proposal.manual).get("head", ())
                     if f.source_type == HEAD_OPENING)
    if not openings:
        return None
    if len(openings) != 1 or not isinstance(openings[0], ProfileFeature):
        raise ValueError("WIRE_PULL_HEAD_OPENING_PROFILE_INVALID")
    feature = openings[0]
    if len(feature.points) != 4:
        raise ValueError("WIRE_PULL_HEAD_OPENING_PROFILE_INVALID")
    x, y = feature.offset.x, feature.offset.y
    corner = feature.points[2]
    bounds = (x, y, x + corner.x, y + corner.y)
    if feature != _head_profile(bounds):
        raise ValueError("WIRE_PULL_HEAD_OPENING_PROFILE_INVALID")
    return bounds


def set_tail_opening(proposal, bounds):
    """Replace the operator-entered CUTTING rectangle on tail/outer."""
    confirm(proposal.spec, proposal, manual=proposal.manual)
    manual = dict(proposal.manual)
    previous = manual.get("tail", ())
    retained = tuple(f for f in previous if f.source_type != TAIL_OPENING)
    if bounds is None and retained == previous:
        return proposal
    if bounds is not None:
        retained += (_tail_profile(bounds),)
    if retained:
        manual["tail"] = retained
    else:
        manual.pop("tail", None)
    fresh = propose(proposal.spec, proposal.options, manual=manual.items(),
                    overrides=proposal.overrides, additions=proposal.additions,
                    removed=proposal.removed, sizes=proposal.sizes)
    confirm(proposal.spec, fresh, manual=fresh.manual)
    return fresh


def tail_opening_bounds(proposal):
    """Read the Engine-owned canonical tail/outer opening bounds, or None."""
    confirm(proposal.spec, proposal, manual=proposal.manual)
    openings = tuple(f for f in dict(proposal.manual).get("tail", ())
                     if f.source_type == TAIL_OPENING)
    if not openings:
        return None
    if len(openings) != 1 or not isinstance(openings[0], ProfileFeature):
        raise ValueError("WIRE_PULL_TAIL_OPENING_PROFILE_INVALID")
    feature = openings[0]
    if len(feature.points) != 4:
        raise ValueError("WIRE_PULL_TAIL_OPENING_PROFILE_INVALID")
    x, y = feature.offset.x, feature.offset.y
    corner = feature.points[2]
    bounds = (x, y, x + corner.x, y + corner.y)
    if feature != _tail_profile(bounds):
        raise ValueError("WIRE_PULL_TAIL_OPENING_PROFILE_INVALID")
    return bounds


def propose_with_rear_opening(spec, options=HoleOptions(), *, flat_bounds,
                              manual=(), overrides=(), additions=(), removed=(), sizes=()):
    """Atomically replace or clear the rear opening before validating a proposal."""
    manual_map = dict(manual)
    retained = tuple(feature for feature in manual_map.get("box_body", ())
                     if feature.source_type != REAR_OPENING)
    if flat_bounds is not None:
        retained += (_rear_profile(flat_bounds),)
    if retained:
        manual_map["box_body"] = retained
    else:
        manual_map.pop("box_body", None)
    return propose(spec, options, manual=tuple(manual_map.items()), overrides=overrides,
                   additions=additions, removed=removed, sizes=sizes)


def propose_with_openings(spec, options=HoleOptions(), *, rear_bounds, right_bounds,
                          left_bounds=_UNSET_LEFT_OPENING_BOUNDS,
                          head_bounds=_UNSET_HEAD_OPENING_BOUNDS,
                          tail_bounds=_UNSET_TAIL_OPENING_BOUNDS,
                          manual=(), overrides=(), additions=(), removed=(), sizes=()):
    """Replace requested openings before validating one proposal.

    A same-edit dimension change and opening replacement are checked together;
    the existing proposal path remains the sole geometry and material authority.
    Omitted ``left_bounds`` preserves the current left source for validation;
    passing None clears it explicitly.
    """
    manual_map = dict(manual)
    left_was_provided = left_bounds is not _UNSET_LEFT_OPENING_BOUNDS
    head_was_provided = head_bounds is not _UNSET_HEAD_OPENING_BOUNDS
    tail_was_provided = tail_bounds is not _UNSET_TAIL_OPENING_BOUNDS
    retained = tuple(
        feature for feature in manual_map.get("box_body", ())
        if feature.source_type not in (REAR_OPENING, RIGHT_OPENING)
        and (not left_was_provided or feature.source_type != LEFT_OPENING)
    )
    if rear_bounds is not None:
        retained += (_rear_profile(rear_bounds),)
    if right_bounds is not None:
        retained += (_right_profile(right_bounds),)
    if left_was_provided and left_bounds is not None:
        retained += (_left_profile(left_bounds),)
    if retained:
        manual_map["box_body"] = retained
    else:
        manual_map.pop("box_body", None)
    head_features = tuple(
        feature for feature in manual_map.get("head", ())
        if not head_was_provided or feature.source_type != HEAD_OPENING
    )
    if head_was_provided and head_bounds is not None:
        head_features += (_head_profile(head_bounds),)
    if head_features:
        manual_map["head"] = head_features
    else:
        manual_map.pop("head", None)
    tail_features = tuple(
        feature for feature in manual_map.get("tail", ())
        if not tail_was_provided or feature.source_type != TAIL_OPENING
    )
    if tail_was_provided and tail_bounds is not None:
        tail_features += (_tail_profile(tail_bounds),)
    if tail_features:
        manual_map["tail"] = tail_features
    else:
        manual_map.pop("tail", None)
    return propose(spec, options, manual=tuple(manual_map.items()), overrides=overrides,
                   additions=additions, removed=removed, sizes=sizes)


def _check_rear_opening(part, features):
    openings = [f for f in features if f.source_type == REAR_OPENING]
    if not openings:
        return
    if len(openings) != 1 or part.part_key != "box_body":
        raise ValueError("WIRE_PULL_REAR_OPENING_OWNER_INVALID")
    opening = openings[0]
    if not isinstance(opening, ProfileFeature) or len(opening.points) != 4:
        raise ValueError("WIRE_PULL_REAR_OPENING_PROFILE_INVALID")
    x, y = opening.offset.x, opening.offset.y
    corner = opening.points[2]
    bounds = (x,y,x+corner.x,y+corner.y)
    if opening != _rear_profile(bounds):
        raise ValueError("WIRE_PULL_REAR_OPENING_PROFILE_INVALID")
    footprint = box(*bounds)
    rear = box(*_face(part,"rear").flat_bounds)
    prior = with_physical_sheet_features(part.part_key, part.render_data,
                                         tuple(f for f in features if f is not opening))
    from ..operator_manual_marking import _circle_crosses_path
    if (not rear.contains_properly(footprint) or not prior.material.contains_properly(footprint)
            or any(ink.intersects(footprint) for ink in _protected_ink(prior))
            or any(isinstance(p, CirclePrimitive) and p.layer == "MARKING"
                   and _circle_crosses_path(p, footprint.exterior) for p in prior.scene.primitives)):
        raise ValueError("WIRE_PULL_REAR_OPENING_MATERIAL_CONFLICT")


def _check_right_opening(part, features):
    _check_body_opening(
        part, features, RIGHT_OPENING, "right", _right_profile,
        "WIRE_PULL_RIGHT_OPENING",
    )


def _check_left_opening(part, features):
    _check_body_opening(
        part, features, LEFT_OPENING, "left", _left_profile,
        "WIRE_PULL_LEFT_OPENING",
    )
    split_rows = [(index, feature) for index, feature in enumerate(features)
                  if feature.source_type == LEFT_SPLIT_OPENING]
    if not split_rows:
        return
    if part.part_key != "box_body":
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_OWNER_INVALID")
    identifiers = []
    for index, opening in split_rows:
        opening_id, bounds = _left_split_opening_record(opening)
        identifiers.append(opening_id)
        footprint = box(*bounds)
        face_region = box(*_face(part, "left").flat_bounds)
        prior_features = tuple(features[:index]) + tuple(features[index + 1:])
        prior = with_physical_sheet_features(
            part.part_key, part.render_data, prior_features,
        )
        from ..operator_manual_marking import _circle_crosses_path
        if (not face_region.contains_properly(footprint)
                or not prior.material.contains_properly(footprint)
                or any(ink.intersects(footprint) for ink in _protected_ink(prior))
                or any(isinstance(p, CirclePrimitive) and p.layer == "MARKING"
                       and _circle_crosses_path(p, footprint.exterior)
                       for p in prior.scene.primitives)):
            raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_MATERIAL_CONFLICT")
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_ID_DUPLICATE")


def _check_head_opening(part, features):
    _check_owned_opening(
        part, features, HEAD_OPENING, "head", "outer", _head_profile,
        "WIRE_PULL_HEAD_OPENING",
    )


def _check_tail_opening(part, features):
    _check_owned_opening(
        part, features, TAIL_OPENING, "tail", "outer", _tail_profile,
        "WIRE_PULL_TAIL_OPENING",
    )


def _check_body_opening(part, features, source_type, face_id, profile_factory, error_prefix):
    _check_owned_opening(
        part, features, source_type, "box_body", face_id, profile_factory,
        error_prefix,
    )


def _check_owned_opening(part, features, source_type, owner, face_id,
                         profile_factory, error_prefix):
    openings = [f for f in features if f.source_type == source_type]
    if not openings:
        return
    if len(openings) != 1 or part.part_key != owner:
        raise ValueError(error_prefix + "_OWNER_INVALID")
    opening = openings[0]
    if not isinstance(opening, ProfileFeature) or len(opening.points) != 4:
        raise ValueError(error_prefix + "_PROFILE_INVALID")
    x, y = opening.offset.x, opening.offset.y
    corner = opening.points[2]
    bounds = (x,y,x+corner.x,y+corner.y)
    if opening != profile_factory(bounds):
        raise ValueError(error_prefix + "_PROFILE_INVALID")
    footprint = box(*bounds)
    face_region = box(*_face(part, face_id).flat_bounds)
    prior = with_physical_sheet_features(part.part_key, part.render_data,
                                         tuple(f for f in features if f is not opening))
    from ..operator_manual_marking import _circle_crosses_path
    if (not face_region.contains_properly(footprint)
            or not prior.material.contains_properly(footprint)
            or any(ink.intersects(footprint) for ink in _protected_ink(prior))
            or any(isinstance(p, CirclePrimitive) and p.layer == "MARKING"
                   and _circle_crosses_path(p, footprint.exterior) for p in prior.scene.primitives)):
        raise ValueError(error_prefix + "_MATERIAL_CONFLICT")


def _build(spec, options, *, manual=(), overrides=(), additions=(), removed=(), sizes=(), topology=None):
    """Pure candidate generation. Manual is ((part_key, tuple(Feature)), ...).

    Overrides are ((group_id, (world_x,world_y)), ...); one override moves
    the whole pair. No scene is changed on proposal/cancel or on conflict.
    """
    if not isinstance(options,HoleOptions) or not isinstance(options.defaults,HoleDefaults):
        raise ValueError("WIRE_PULL_HOLE_OPTIONS_REQUIRED")
    for v in vars(options.defaults).values(): _positive(v)
    if any(type(v) is not bool for v in (options.fixed,options.seal,options.anchor,options.opposite_diagonal)):
        raise ValueError("WIRE_PULL_HOLE_ENABLE_INVALID")
    if options.anchor_faces is not None:
        valid_identities = tuple((owner, face_id) for _name, owner, face_id in _AUTO_ANCHOR_FACE_OWNERS)
        if (not isinstance(options.anchor_faces, tuple)
                or any(not isinstance(identity, tuple) or len(identity) != 2
                       or any(type(value) is not str for value in identity)
                       for identity in options.anchor_faces)
                or len(set(options.anchor_faces)) != len(options.anchor_faces)
                or tuple(identity for identity in valid_identities if identity in options.anchor_faces)
                != options.anchor_faces):
            raise ValueError("WIRE_PULL_ANCHOR_FACE_SELECTION_INVALID")
    if options.fixed_layout not in (FIXED_LAYOUT_LEGACY, FIXED_LAYOUT_SPAN_TIERS):
        raise ValueError("WIRE_PULL_FIXED_LAYOUT_INVALID")
    d=options.defaults
    topology=resolve(spec) if topology is None else topology
    body=topology.part("box_body"); lid=topology.part("lid")
    lid_face=_face(lid,"outer"); rear=_face(body,"rear")
    manual=tuple((key,tuple(features)) for key,features in manual)
    manual_map=dict(manual)
    if len(manual_map)!=len(manual) or set(manual_map)-{p.part_key for p in topology.parts}:
        raise ValueError("WIRE_PULL_HOLE_MANUAL_OWNER_INVALID")
    overrides=tuple((key,tuple(point)) for key,point in overrides)
    moves=dict(overrides)
    if len(moves)!=len(overrides) or any(len(p)!=2 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not isfinite(v) for v in p) for p in moves.values()):
        raise ValueError("WIRE_PULL_HOLE_OVERRIDE_INVALID")
    additions=tuple(additions); removed=tuple(removed)
    if any(not isinstance(a,HoleAddition) or not isinstance(a.group_id,str)
           or not a.group_id.startswith("added:") or not a.group_id[6:]
           or a.kind not in ("fixed","seal","anchor") for a in additions):
        raise ValueError("WIRE_PULL_HOLE_ADDITION_INVALID")
    if len({a.group_id for a in additions})!=len(additions):
        raise ValueError("WIRE_PULL_HOLE_ADDITION_DUPLICATE")
    if any(not isinstance(k,str) or not k for k in removed) or len(set(removed))!=len(removed):
        raise ValueError("WIRE_PULL_HOLE_REMOVAL_INVALID")
    removed_ids=set(removed)
    members=[]; conflicts=[]; used=set()
    def xy(group,x,y):
        used.add(group); return moves.get(group,(x,y))
    supports=[]
    for key in ("front_left_return","front_right_return"):
        face=_face(body,key)
        matches=[j for j in topology.joints if j.subject_part=="lid" and j.target_part=="box_body" and j.target_region==key and j.relation.value=="OVERLAY" and j.direction=="+Z"]
        if len(matches)!=1 or face.outward_normal!=(0,0,1):
            raise ValueError("WIRE_PULL_HOLE_SUPPORT_SOURCE_REQUIRED:"+key)
        bounds=_face_world_bounds(face)
        if abs(bounds[2][0]-triangle_bounds(lid.world_triangles)[2][0])>TOL:
            raise ValueError("WIRE_PULL_HOLE_SUPPORT_NOT_CONTACTING:"+key)
        supports.append((face,bounds))
    def pair(group,kind,face,x,y,rotation=None):
        center=xy(group,x,y)
        if group in removed_ids: return
        members.extend((_member(group,kind,body,face,center,5.3 if kind=="fixed" else 13.),
                        _member(group,kind,lid,lid_face,center,16.,slot_rotation=rotation)))
    if options.fixed:
        # Only the two actual continuous support rails exist in this P1.
        # A candidate end setback uses the larger rail half-width, not a
        # guessed factory distance. Pitch applies along each supported rail.
        setback=max((b[0][1]-b[0][0])/2 for _,b in supports)
        low=max(b[1][0] for _,b in supports)+setback
        high=min(b[1][1] for _,b in supports)-setback
        if high<=low: conflicts.append("WIRE_PULL_FIXED_MATERIAL_INSUFFICIENT")
        else:
            n=_fixed_division_count(high-low,options)
            for side,(face,b) in enumerate(supports):
                x=sum(b[0])/2
                for i in range(n+1):
                    label="bottom" if i==0 else "top" if i==n else str(i)
                    order=i if side==0 else 2*n+1-i
                    pair(f"fixed:{face.face_id}:{label}","fixed",face,x,low+(high-low)*i/n,90*(order%2))
    if options.seal:
        for i,(face,b) in enumerate(supports):
            top=(i==0)!=options.opposite_diagonal
            pair(f"seal:{face.face_id}","seal",face,sum(b[0])/2,
                 b[1][1]-d.seal_offset if top else b[1][0]+d.seal_offset)
    if options.anchor:
        selected_anchor_faces = ((("box_body", "rear"),) if options.anchor_faces is None
                                 else options.anchor_faces)
        by_face = {(owner, face_id): (name, topology.part(owner), _face(topology.part(owner), face_id))
                   for name, owner, face_id in _AUTO_ANCHOR_FACE_OWNERS}
        for identity in selected_anchor_faces:
            selected, part, face = by_face[identity]
            bounds = (_rear_bounds(body, face) if selected == "rear"
                      else _formed_face_plane_bounds(part, face))
            for label, x, y in _anchor_points(bounds, d):
                group = "anchor:" + label if selected == "rear" else "anchor:auto:" + selected + ":" + label
                used.add(group)
                if group in removed_ids:
                    continue
                if selected == "rear":
                    center = moves.get(group, (x, y))
                    members.append(_member(group, "anchor", part, face, center, 16.))
                else:
                    default_world = tuple(face.world_origin[i] + x * face.u_direction[i]
                                          + y * face.v_direction[i] for i in range(3))
                    default_uv = _uv(face, default_world)
                    uv = moves.get(group, default_uv)
                    if (not isinstance(uv, tuple) or len(uv) != 2
                            or any(isinstance(value, bool) or not isinstance(value, (int, float))
                                   or not isfinite(value) for value in uv)):
                        raise ValueError("WIRE_PULL_HOLE_OVERRIDE_INVALID")
                    world = _world(face, *uv)
                    members.append(_member_at_world(group, "anchor", part, face, world, 16.))
    # Additional groups are explicit sources, never guessed new support faces.
    for a in additions:
        identity = addition_owner(a)
        owner, face_id = identity
        part = topology.part(owner)
        face = _face(part, face_id)
        side = _side_source(a)
        if (a.kind == "anchor" and identity not in UV_ANCHOR_NORMALS and identity != ("box_body", "rear")
                or a.kind != "anchor" and (owner != "box_body" or face not in tuple(f for f,_ in supports))):
            raise ValueError("WIRE_PULL_HOLE_ADDITION_FACE_UNSUPPORTED")
        if side and a.xy is not None or not side and a.face_uv is not None:
            raise ValueError("WIRE_PULL_HOLE_ADDITION_POSITION_INVALID")
        point = a.face_uv if side else a.xy
        if not isinstance(point,tuple) or len(point)!=2 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not isfinite(v) for v in point):
            raise ValueError("WIRE_PULL_HOLE_ADDITION_POSITION_INVALID")
        used.add(a.group_id)
        if not getattr(options,a.kind) or a.group_id in removed_ids:
            continue
        if side:
            # Selected physical MountFace owns its UV input and override.
            # Keep the actual world transform and require the recognized orientation.
            if face.outward_normal != UV_ANCHOR_NORMALS[identity]:
                raise ValueError("WIRE_PULL_HOLE_DIRECTION_UNSUPPORTED")
            world = _world(face, *xy(a.group_id, *point))
            members.append(_member_at_world(a.group_id,"anchor",part,face,world,16.))
        elif a.kind=="anchor":
            members.append(_member(a.group_id,a.kind,body,face,xy(a.group_id,*point),16.))
        else:
            pair(a.group_id,a.kind,face,*point,0 if a.kind=="fixed" else None)
    def dormant_kind(key):
        # Disabling a category hides only its derived members. Retain explicit
        # operator edit sources, so re-enable can replay them. Unrecognized
        # identities or stale active IDs still fail closed.
        parts=key.split(":") if isinstance(key,str) else ()
        if len(parts)==3 and parts[0]=="fixed" and parts[1] in {f.face_id for f,_ in supports}:
            if parts[2] in ("bottom","top") or (parts[2].isdigit() and int(parts[2])>0):
                return "fixed" if not options.fixed else None
        if len(parts)==2 and parts[0]=="seal" and parts[1] in {f.face_id for f,_ in supports}:
            return "seal" if not options.seal else None
        if len(parts)==2 and parts[0]=="anchor" and parts[1] in ("bl","br","tl","tr","bottom-mid","top-mid","left-mid","right-mid"):
            rear_selected = (options.anchor_faces is None
                             or ("box_body", "rear") in options.anchor_faces)
            return "anchor" if not options.anchor or not rear_selected else None
        if (len(parts) == 4 and parts[:2] == ["anchor", "auto"]
                and parts[2] in {row[0] for row in _AUTO_ANCHOR_FACE_OWNERS}
                and parts[3] in ("bl", "br", "tl", "tr", "bottom-mid", "top-mid", "left-mid", "right-mid")):
            selected = set((("box_body", "rear"),) if options.anchor_faces is None
                           else options.anchor_faces)
            identity = next(((owner, face_id) for name, owner, face_id in _AUTO_ANCHOR_FACE_OWNERS
                             if name == parts[2]), None)
            return "anchor" if not options.anchor or identity not in selected else None
        return None
    if any(not dormant_kind(k) for k in (set(moves)|removed_ids)-used):
        conflicts.append("WIRE_PULL_HOLE_OVERRIDE_SOURCE_CHANGED")
    # Explicit fixed-group edits may change the cyclic parity. Reassign only
    # the derived slots after add/remove, not on an ordinary position override.
    if any(a.kind=="fixed" for a in additions) or any(k.startswith("fixed:") for k in removed):
        order=[]
        for i,(face,_) in enumerate(supports):
            order.extend(m.group_id for m in sorted((m for m in members if m.kind=="fixed" and m.part_key=="box_body" and m.face_id==face.face_id),key=lambda m:m.world[1],reverse=bool(i)))
        rotations={k:90*(i%2) for i,k in enumerate(order)}
        members=[replace(m,feature=replace(m.feature,rotation_deg=rotations[m.group_id]))
                 if m.kind=="fixed" and m.part_key=="lid" else m for m in members]
    sizes=tuple(sizes)
    if any(not isinstance(e,HoleSizeOverride) for e in sizes):
        raise ValueError("WIRE_PULL_HOLE_SIZE_OVERRIDE_INVALID")
    by_member={(e.group_id,e.part_key):e for e in sizes}
    if len(by_member)!=len(sizes):
        raise ValueError("WIRE_PULL_HOLE_SIZE_OVERRIDE_DUPLICATE")
    found=set()
    for i,m in enumerate(members):
        key=(m.group_id,m.part_key)
        if key not in by_member: continue
        edit=by_member[key]; found.add(key)
        if isinstance(m.feature,CircleFeature):
            if edit.slot_width is not None or edit.slot_length is not None:
                raise ValueError("WIRE_PULL_HOLE_SIZE_OVERRIDE_KIND_MISMATCH")
            feature=replace(m.feature,diameter=_positive(edit.diameter))
        else:
            if edit.diameter is not None:
                raise ValueError("WIRE_PULL_HOLE_SIZE_OVERRIDE_KIND_MISMATCH")
            feature=replace(m.feature,points=_slot(edit.slot_width,edit.slot_length))
        members[i]=replace(m,feature=feature)
    added_by_group = {a.group_id:a for a in additions}
    for group,part_key in set(by_member)-found:
        addition = added_by_group.get(group)
        kind = addition.kind if addition is not None else dormant_kind(group)
        if kind is None and group in used and group in removed_ids:
            kind=group.split(":")[0]
        if kind == "anchor":
            owners = (addition_owner(addition)[0],) if addition is not None else ("box_body",)
        else:
            owners = ("box_body", "lid")
        if (kind not in ("fixed","seal","anchor") or part_key not in owners
                or (group not in removed_ids and getattr(options,kind))):
            conflicts.append("WIRE_PULL_HOLE_SIZE_OVERRIDE_SOURCE_CHANGED")
    # Canonical existing feature renderer preserves manual CUTTING and MARKING.
    # Validate complete footprints against both the actual face and material.
    occupied={}
    for part in topology.parts:
        _check_rear_opening(part, manual_map.get(part.part_key, ()))
        _check_right_opening(part, manual_map.get(part.part_key, ()))
        _check_left_opening(part, manual_map.get(part.part_key, ()))
        _check_head_opening(part, manual_map.get(part.part_key, ()))
        _check_tail_opening(part, manual_map.get(part.part_key, ()))
        old=with_physical_sheet_features(part.part_key,part.render_data,manual_map.get(part.part_key,()))
        occupied[part.part_key]=[]
        protected=tuple(_protected_ink(old))
        rows=[m for m in members if m.part_key==part.part_key]
        for m in rows:
            face=_face(part,m.face_id)
            footprint=_feature_footprint(m.feature,0.,0.)
            region=box(*face.flat_bounds)
            if not region.contains(footprint) or region.boundary.intersects(footprint):
                conflicts.append(m.group_id+":"+m.part_key+":FACE_MATERIAL_INSUFFICIENT")
            elif not old.material.contains(footprint) or old.material.boundary.intersects(footprint):
                conflicts.append(m.group_id+":"+m.part_key+":EXISTING_CUTTING_OR_MATERIAL")
            if any(footprint.intersects(ink) for ink in protected):
                conflicts.append(m.group_id+":"+m.part_key+":EXISTING_MARKING_OR_BLIND_HOLE")
            for other,shape in occupied[part.part_key]:
                if footprint.intersects(shape): conflicts.append(m.group_id+":OVERLAP:"+other)
            occupied[part.part_key].append((m.group_id,footprint))
        # Existing shared marking validator sees the entire proposed CUTTING
        # inventory and refuses marks made stale by a new hole.
        if not conflicts:
            try:
                with_physical_sheet_features(part.part_key,part.render_data,
                    (*manual_map.get(part.part_key,()),*(m.feature for m in rows)))
            except ValueError as exc: conflicts.append(part.part_key+":"+str(exc))
    if options.fixed:
        # Keep alternating long axes in the actual order after a user move.
        lid_slots={m.group_id:m.feature.rotation_deg for m in members if m.kind=="fixed" and m.part_key=="lid"}
        cycle=[]
        for i,(face,_) in enumerate(supports):
            row=sorted((m for m in members if m.kind=="fixed" and m.part_key=="box_body" and m.face_id==face.face_id),key=lambda m:m.world[1],reverse=bool(i))
            cycle.extend(lid_slots[m.group_id] for m in row)
        if len(cycle)%2 or (cycle and any(a==b for a,b in zip(cycle,cycle[1:]+cycle[:1]))):
            conflicts.append("WIRE_PULL_FIXED_SLOT_ALTERNATION_CONFLICT")
        for face,_ in supports:
            rows=sorted((m.world[1] for m in members if m.kind=="fixed" and m.part_key=="box_body" and m.face_id==face.face_id))
            if len(rows)<2:
                conflicts.append("WIRE_PULL_FIXED_SUPPORT_COUNT_INSUFFICIENT:"+face.face_id)
            if (options.fixed_layout == FIXED_LAYOUT_LEGACY
                    and any(b-a>d.fixed_pitch+TOL for a,b in zip(rows,rows[1:]))):
                conflicts.append("WIRE_PULL_FIXED_PITCH_EXCEEDED:"+face.face_id)
    return HoleProposal(spec,options,overrides,manual,tuple(members),tuple(dict.fromkeys(conflicts)),additions,removed,sizes=sizes)



def propose(spec, options=HoleOptions(), *, manual=(), overrides=(), additions=(), removed=(), sizes=()):
    """Return original conflicts plus optional verified, unapplied alternatives.

    Bounded deterministic search: 5..100 mm along the same rail (or the two
    rear axes). No automatic relocation and no promise of a global solution.
    """
    topology=resolve(spec)
    plan=_build(spec,options,manual=manual,overrides=overrides,additions=additions,
                removed=removed,sizes=sizes,topology=topology)
    if not plan.conflicts or any("FACE_MATERIAL_INSUFFICIENT" in c for c in plan.conflicts):
        return plan
    alternatives=[]
    # Existing alternatives are limited to body groups. A conflict on a
    # separate physical outer plate is refused, never relocated to another face.
    groups={m.group_id:m for m in plan.members if m.part_key=="box_body"}
    moved=dict(plan.overrides)
    # A narrow support cannot be repaired by sliding its holes along the rail.
    relevant=[k for k in groups if any((c.startswith(k+":") or c.endswith(":OVERLAP:"+k))
                  and (":OVERLAP:" in c or ":EXISTING_" in c) for c in plan.conflicts)]
    relevant.sort(key=lambda k:(k not in moved,groups[k].kind!="seal",k))
    for key in relevant[:4]:
        member=groups[key]; _, (x,y)=group_position(plan,key)
        directions=((0,1),(0,-1)) if member.kind!="anchor" else ((0,1),(0,-1),(1,0),(-1,0))
        for distance in (5.,10.,15.,20.,30.,40.,60.,80.,100.):
            for dx,dy in directions:
                point=(x+distance*dx,y+distance*dy)
                trial=dict(moved); trial[key]=point
                candidate=_build(spec,options,manual=plan.manual,overrides=tuple(trial.items()),
                                 additions=plan.additions,removed=plan.removed,sizes=plan.sizes,topology=topology)
                if not candidate.conflicts:
                    alternatives.append(HoleAlternative(key,point,candidate.overrides))
                    if len(alternatives)>=3:
                        return replace(plan,alternatives=tuple(alternatives))
        if alternatives:
            break
    return replace(plan,alternatives=tuple(alternatives))


def choose_alternative(spec, proposal, alternative, *, manual=()):
    """Select a candidate, not commit it. Revalidate against the current source."""
    fresh=propose(spec,proposal.options,manual=manual,overrides=proposal.overrides,
                  additions=proposal.additions,removed=proposal.removed,sizes=proposal.sizes)
    if fresh!=proposal or alternative not in fresh.alternatives:
        raise ValueError("WIRE_PULL_HOLE_SOURCE_CHANGED")
    chosen=propose(spec,proposal.options,manual=manual,overrides=alternative.overrides,
                   additions=proposal.additions,removed=proposal.removed,sizes=proposal.sizes)
    if chosen.conflicts:
        raise ValueError("WIRE_PULL_HOLE_CONFLICT:"+";".join(chosen.conflicts))
    return chosen


def _confirmed_renders(spec, proposal, *, manual=(), rear_flat_cover=None, left_flat_cover=None,
                       physical_feature_additions=None):
    """One source check and canonical render owner, independent of hole meshing."""
    if rear_flat_cover is None and left_flat_cover is None:
        source=resolve(spec)
    else:
        from .wire_pull_topology import resolve as resolve_physical
        source=resolve_physical(spec, rear_flat_cover=rear_flat_cover,
                                left_flat_cover=left_flat_cover)
    fresh=_build(spec,proposal.options,manual=manual,overrides=proposal.overrides,
                 additions=proposal.additions,removed=proposal.removed,sizes=proposal.sizes,
                 topology=source)
    if fresh!=replace(proposal,alternatives=()):
        raise ValueError("WIRE_PULL_HOLE_SOURCE_CHANGED")
    if fresh.conflicts:
        raise ValueError("WIRE_PULL_HOLE_CONFLICT:"+";".join(fresh.conflicts))
    additions_by_part = {} if physical_feature_additions is None else dict(physical_feature_additions)
    def valid_head_tail_fixed_additions(key, rows):
        if key not in {"head", "tail"} or not isinstance(rows, (tuple, list)) or len(rows) < 2:
            return False
        groups = []
        band_groups = []
        group_indices = []
        for feature in rows:
            if (not isinstance(feature, CircleFeature)
                    or feature.diameter != 5.3
                    or feature.anchor is not FeatureAnchor.ABSOLUTE_FINISHED_FACE
                    or feature.layer != "CUTTING" or feature.add_centerline
                    or feature.rotation_deg != 0
                    or feature.source_type != "WIRE_PULL_FIXED"
                    or len(feature.source_params) != 2
                    or feature.source_params[1] != ("face_id", "outer")):
                return False
            group = feature.source_params[0][1]
            if (feature.source_params[0][0] != "group_id"
                    or type(group) is not str
                    or not group.startswith(f"fixed:{key}_flat_cover:")
                    or not group.rsplit(":", 1)[-1].isdigit()):
                return False
            groups.append(group)
            band_groups.append(group.rsplit(":", 1)[0])
            group_indices.append(int(group.rsplit(":", 1)[-1]))
        return (len(set(groups)) == len(rows)
                and len(set(band_groups)) == 1
                and sorted(group_indices) == list(range(len(rows))))

    if (len(additions_by_part) > 1
            or any(not valid_head_tail_fixed_additions(key, rows)
                   for key, rows in additions_by_part.items())):
        raise ValueError("WIRE_PULL_ENDCAP_DETACHED_FEATURE_SOURCE_INVALID")
    old=dict(fresh.manual)
    def render_transform(key, render):
        return with_physical_sheet_features(key,render,
                   (*old.get(key,()),*(m.feature for m in fresh.members if m.part_key==key),
                    *additions_by_part.get(key,())))
    # Reuse the existing topology owner's material/identity/hinge checks.
    # Use the original physical part's canonical scene, including dual-axis end caps.
    from .wire_pull_topology import _render_with_features
    renders=tuple((part.part_key,_render_with_features(
        part.part_key,part.x_profile,part.y_profile,
        sum(row.length for row in part.y_profile),render_transform,source=part.render_data,
    )[0]) for part in source.parts)
    return source,renders


def confirm_topology(spec, proposal, *, manual=(), rear_flat_cover=None, left_flat_cover=None,
                     physical_feature_additions=None, _head_rear_amount_check=None,
                     _tail_rear_amount_check=None):
    """Atomic confirmed canonical scene + matching closed physical mesh."""
    source,renders=_confirmed_renders(spec,proposal,manual=manual,
        rear_flat_cover=rear_flat_cover,left_flat_cover=left_flat_cover,
        physical_feature_additions=physical_feature_additions)
    by_key=dict(renders)
    from .wire_pull_topology import resolve as resolve_physical
    # Consume the already-confirmed renders. The physical resolver retains
    # its own source identity, exact triangulation and closed-shell checks.
    def render_transform(key, render):
        check_amount = (_head_rear_amount_check if key == "head"
                        else _tail_rear_amount_check if key == "tail" else None)
        if check_amount is None:
            return by_key[key]
        # Apply the original feature sources to the new structural scene, not
        # the old CUTTING. The shared feature owner rejects invalid stock.
        features = (*dict(manual).get(key, ()),
                    *(member.feature for member in proposal.members if member.part_key == key),
                    *(dict(physical_feature_additions or ()).get(key, ())))
        return with_physical_sheet_features(key, render, features)

    result=resolve_physical(spec,render_transform=render_transform,
                            rear_flat_cover=rear_flat_cover,left_flat_cover=left_flat_cover,
                            _head_rear_amount_check=_head_rear_amount_check,
                            _tail_rear_amount_check=_tail_rear_amount_check)
    check_part = ("head" if _head_rear_amount_check is not None else
                  "tail" if _tail_rear_amount_check is not None else None)
    if check_part is not None:
        old_material = by_key[check_part].material
        new_material = result.part(check_part).render_data.material
        if (new_material.difference(old_material).area > TOL
                or not old_material.covers(new_material)):
            raise ValueError(f"WIRE_PULL_{check_part.upper()}_REAR_CORNER_CHECK_ADDS_MATERIAL")
    if (result.joint_graph!=source.joint_graph or result.manufacturing_verified
            or any(a.mounting_faces!=b.mounting_faces for a,b in zip(result.parts,source.parts))
            or any(abs(a-b)>TOL for ab,bb in zip(result.outside_bounds,source.outside_bounds) for a,b in zip(ab,bb))):
        raise ValueError("WIRE_PULL_HOLE_ASSEMBLY_IDENTITY_CHANGED")
    return result


def confirm(spec, proposal, *, manual=()):
    """Canonical 2D only; no perforated mesh or manufacturing admission."""
    return _confirmed_renders(spec,proposal,manual=manual)[1]


@dataclass(frozen=True)
class RearFixedHoleCheck:
    """Detached paired-hole CHECK; neither saved state nor export authority."""
    joint_id: str
    pitch_mm: float | None
    support_bounds_xy: tuple
    opening_bounds_xy: tuple
    members: tuple
    existing_member_ids: tuple
    geometry: object
    warnings: tuple = ("WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED",
                       "WIRE_PULL_REAR_FIXED_HOLES_CHECK_ONLY")


def _rear_fixed_ring(support, opening, options):
    """PR-29: center of each real retained strip, corners shared once."""
    x0, y0, x1, y1 = support.bounds
    a, b, c, d = opening.bounds
    left, right = (x0+a)/2, (x1+c)/2
    bottom, top = (y0+b)/2, (y1+d)/2
    corners = ((left,bottom), (right,bottom), (right,top), (left,top))
    labels = ("bl", "br", "tr", "tl")
    for i, (x,y) in enumerate(corners):
        u,v = corners[(i+1)%4]
        count = _fixed_division_count(((u-x)**2+(v-y)**2)**.5, options)
        for j in range(count):
            label = labels[i] if j == 0 else labels[i]+":"+str(j)
            yield label, (x+(u-x)*j/count, y+(v-y)*j/count)


def _propose_rear_flat_cover_fixed_holes_check_from_source(proposal, physical, identity):
    """Resolve the detached candidate from an already restored project source."""
    from shapely.geometry import Polygon
    from .wire_pull_project import (_bare_proposal, _resolved_geometry,
                                    _rear_flat_cover_contact_skins, _verify_rear_flat_cover_check)
    from .wire_pull_face_selection import _rear_overlay_face
    from .wire_pull_topology import resolve as resolve_physical

    if identity != ("box_body", "rear"):
        raise ValueError("WIRE_PULL_REAR_FIXED_FACE_REQUIRED")
    if physical is None:
        raise ValueError("WIRE_PULL_REAR_FIXED_INSTALLED_SOURCE_REQUIRED")
    body, cover = physical.part("box_body"), physical.part("rear_flat_cover")
    host_face, cover_face = _face(body,"rear"), _face(cover,"outer")
    if (_rear_overlay_face(_resolved_geometry(physical)) != cover_face
            or any((f.u_direction,f.v_direction,f.outward_normal) != ((1,0,0),(0,1,0),(0,0,-1))
                   for f in (host_face,cover_face))):
        raise ValueError("WIRE_PULL_REAR_FIXED_JOINT_SOURCE_REQUIRED")
    bare = _bare_proposal(proposal)
    old_face = _face(resolve(bare.spec).part("box_body"),"rear")
    u0,v0,u1,v1 = rear_opening_bounds(bare)
    opening = Polygon([_world(old_face,u,v)[:2] for u,v in
                       ((u0,v0),(u1,v0),(u1,v1),(u0,v1))])
    # The prior solver has already established opposed contact. Reuse its
    # exact skin union, then exclude the non-cuttable formed fold extension.
    plane = host_face.world_origin[2]
    host, inner = _rear_flat_cover_contact_skins(physical,plane)
    contact = host.intersection(inner)
    if contact.geom_type != "Polygon" or not contact.is_valid:
        raise ValueError("WIRE_PULL_REAR_FIXED_CONTACT_SOURCE_REQUIRED")
    exterior = Polygon(contact.exterior)
    (lx,hx),(ly,hy),_ = _face_world_bounds(host_face)
    support = exterior.intersection(box(lx,ly,hx,hy))
    if (support.geom_type != "Polygon" or not support.is_valid
            or not support.equals(box(*support.bounds))
            or not opening.equals(box(*opening.bounds))
            or not support.contains_properly(opening)):
        raise ValueError("WIRE_PULL_REAR_FIXED_RIM_SOURCE_REQUIRED")
    options = proposal.options
    pitch = (_positive(options.defaults.fixed_pitch)
             if options.fixed_layout == FIXED_LAYOUT_LEGACY else None)
    members, footprints = [], {body.part_key: [], cover.part_key: []}
    for index,(label,center) in enumerate(_rear_fixed_ring(support,opening,options)):
        group = "fixed:rear_flat_cover:"+label
        for part,face,diameter,rotation in ((body,host_face,5.3,None),
                                            (cover,cover_face,5.3,90*(index%2))):
            m = _member(group,"fixed",part,face,center,diameter,slot_rotation=rotation)
            footprint = _feature_footprint(m.feature,0.,0.)
            if not box(*face.flat_bounds).contains_properly(footprint):
                raise ValueError(group+":"+part.part_key+":FACE_MATERIAL_INSUFFICIENT")
            render = part.render_data
            if not render.material.contains_properly(footprint):
                raise ValueError(group+":"+part.part_key+":EXISTING_CUTTING_OR_MATERIAL")
            if any(footprint.intersects(ink) for ink in _protected_ink(render)):
                raise ValueError(group+":"+part.part_key+":EXISTING_MARKING_OR_BLIND_HOLE")
            projected = Polygon([_world(face,u,v)[:2] for u,v in footprint.exterior.coords])
            if not contact.contains_properly(projected):
                raise ValueError(group+":"+part.part_key+":CONTACT_MATERIAL_INSUFFICIENT")
            if any(footprint.intersects(other) for other in footprints[part.part_key]):
                raise ValueError(group+":"+part.part_key+":OVERLAP")
            footprints[part.part_key].append(footprint)
            members.append(m)
    # Keep every confirmed render, add only the new paired features with the
    # shared cutting owner, then let the original topology remesh all parts.
    renders = {p.part_key:p.render_data for p in physical.parts}
    for key in footprints:
        renders[key] = with_physical_sheet_features(key,renders[key],
                        tuple(m.feature for m in members if m.part_key==key))
    cu0,cv0,cu1,cv1 = cover_face.flat_bounds
    replay = resolve_physical(bare.spec,render_transform=lambda key,_:renders[key],
                   rear_flat_cover=(cu1-cu0,cv1-cv0,proposal.spec.rear_flat_cover_thickness_mm))
    if (replay.joint_graph != physical.joint_graph or replay.outside_bounds != physical.outside_bounds
            or replay.manufacturing_verified
            or any(a.mounting_faces != b.mounting_faces for a,b in zip(replay.parts,physical.parts))):
        raise ValueError("WIRE_PULL_REAR_FIXED_ASSEMBLY_SOURCE_CHANGED")
    _verify_rear_flat_cover_check(replay,bare.spec.thickness,opening)
    return RearFixedHoleCheck("rear_flat_cover:rear",pitch,support.bounds,opening.bounds,tuple(members),
               tuple((m.group_id,m.kind,m.part_key,m.face_id) for m in proposal.members),
               _resolved_geometry(replay))


def propose_rear_flat_cover_fixed_holes_check(snapshot, identity):
    """Single saved rear OVERLAY: derive a detached fixed pair candidate.

    Source UV comes from the confirmed opening and the same actual MountFace
    transforms as P1. The four real common, unbent retained strips own the
    centers, not nominal cover size or front rail end setbacks. No collision
    adjustment is implicit, and this CHECK API does not persist its result.
    """
    from ..project_feature_codec import _decode
    from .wire_pull_project import _restore_project
    source = _decode(snapshot)
    proposal, _, physical, saved_check = _restore_project(
        source, include_rear_fixed_holes=False, return_fixed_holes=True,
    )
    if identity != ("box_body", "rear"):
        raise ValueError("WIRE_PULL_REAR_FIXED_FACE_REQUIRED")
    if saved_check is not None:
        return saved_check
    return _propose_rear_flat_cover_fixed_holes_check_from_source(proposal, physical, identity)
