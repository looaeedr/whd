"""Explicit, detached fixed-band CHECK for a saved head/tail flat cover.

The caller supplies the actual band region and centreline.  This module never
selects a band from a bounding box, never edits the Project, and emits only
CHECK-layer drawings.  The existing v16 Project owner remains authoritative
for the saved cover and its OVERLAY Joint.
"""
from dataclasses import dataclass
from hashlib import sha256
from math import atan2, degrees, isfinite
from pathlib import Path

from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from ..assembly_joint import AssemblyJoint, AssemblyJointRelation
from ..sheetmetal_drawing import (
    CirclePrimitive, DrawingScene, LinePrimitive, PolylinePrimitive,
)
from ..sheetmetal_geometry import Vec2
from .wire_pull_head_tail_flat_cover_check import _IDENTITIES
from .wire_pull_holes import (
    _fixed_division_count, _slot, _uv, _world,
)
from .wire_pull_saved_export import _read
from .wire_pull_topology import TOL

CHECK_ONLY = "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
_PREFIX = "WIRE_PULL_HEAD_TAIL_FASTENER_"
_HOST_HOLE_DIAMETER_MM = 5.3
_COVER_SLOT_WIDTH_MM = 9.0
_COVER_SLOT_LENGTH_MM = 13.0


@dataclass(frozen=True)
class HeadTailFastenerBandCheck:
    """CHECK geometry; host UV follows MountFace, cover UV is developed-local."""
    source_sha256: str
    identity: tuple[str, str]
    joint: AssemblyJoint
    band_id: str
    band_polygon_uv: tuple[tuple[float, float], ...]
    centerline_uv: tuple[tuple[float, float], tuple[float, float]]
    pitch_mm: float
    host_centers_uv: tuple[tuple[float, float], ...]
    cover_centers_uv: tuple[tuple[float, float], ...]
    host_centers_world: tuple[tuple[float, float, float], ...]
    cover_centers_world: tuple[tuple[float, float, float], ...]
    host_scene: DrawingScene
    cover_scene: DrawingScene
    warning_code: str = CHECK_ONLY


def _point2(value, code):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(code)
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value):
        raise ValueError(code)
    point = tuple(float(v) for v in value)
    if not all(isfinite(v) for v in point):
        raise ValueError(code)
    return point


def _explicit_band(band_id, band_polygon_uv, centerline_uv):
    if (type(band_id) is not str or not band_id.strip() or len(band_id) > 96
            or band_id != band_id.strip()):
        raise ValueError(_PREFIX + "BAND_ID_REQUIRED")
    if not isinstance(band_polygon_uv, (tuple, list)) or len(band_polygon_uv) < 3:
        raise ValueError(_PREFIX + "BAND_POLYGON_REQUIRED")
    points = tuple(_point2(row, _PREFIX + "BAND_POLYGON_INVALID")
                   for row in band_polygon_uv)
    if points[0] == points[-1]:
        points = points[:-1]
    polygon = Polygon(points)
    if (not polygon.is_valid or polygon.is_empty or polygon.area <= TOL
            or polygon.interiors):
        raise ValueError(_PREFIX + "BAND_POLYGON_INVALID")
    if not isinstance(centerline_uv, (tuple, list)) or len(centerline_uv) != 2:
        raise ValueError(_PREFIX + "CENTERLINE_REQUIRED")
    line_points = tuple(_point2(row, _PREFIX + "CENTERLINE_INVALID")
                        for row in centerline_uv)
    line = LineString(line_points)
    if line.is_empty or line.length <= TOL or not polygon.covers(line):
        raise ValueError(_PREFIX + "CENTERLINE_OUTSIDE_BAND")
    return polygon, line, points, line_points


def _oriented_surface(part, face, *, plane, expected_normal):
    axis = 1
    rows = []
    for tri in _part_triangles(part):
        if not all(abs(point[axis] - plane) <= TOL for point in tri):
            continue
        a, b, c = tri
        cross = (
            (b[1]-a[1])*(c[2]-a[2])-(b[2]-a[2])*(c[1]-a[1]),
            (b[2]-a[2])*(c[0]-a[0])-(b[0]-a[0])*(c[2]-a[2]),
            (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]),
        )
        if sum(x*n for x, n in zip(cross, expected_normal)) <= TOL:
            continue
        uv = tuple(_uv(face, point) for point in tri)
        poly = Polygon(uv)
        if poly.is_valid and poly.area > TOL:
            rows.append(poly)
    if not rows:
        raise ValueError(_PREFIX + "COVER_OUTER_SKIN_REQUIRED")
    surface = unary_union(tuple(rows))
    if (surface.geom_type != "Polygon" or surface.is_empty
            or not surface.is_valid or surface.area <= TOL):
        raise ValueError(_PREFIX + "OUTER_SKIN_UNRESOLVED")
    return surface


def _part_triangles(part):
    """Read the Engine-resolved solid from either internal or public rows."""
    triangles = getattr(part, "formed_world_triangles", None)
    if triangles is None:
        triangles = getattr(part, "world_triangles", ())
    return tuple(triangles or ())


def _primitive_shape(primitive):
    if isinstance(primitive, CirclePrimitive):
        return Point(primitive.center.x, primitive.center.y).buffer(
            primitive.radius + TOL, quad_segs=128,
        )
    if isinstance(primitive, PolylinePrimitive):
        pts = tuple((point.x, point.y) for point in primitive.points)
        if primitive.closed:
            return Polygon(pts)
        return LineString(pts)
    if isinstance(primitive, LinePrimitive):
        return LineString(((primitive.p1.x, primitive.p1.y),
                           (primitive.p2.x, primitive.p2.y)))
    return None


def _require_clear_of_features(shape, render, *, part_key, local_offset=(0.0, 0.0)):
    dx, dy = local_offset
    local_shape = translate(shape, xoff=-dx, yoff=-dy)
    for primitive in render.scene.primitives:
        layer = str(getattr(primitive, "layer", "")).upper()
        if layer not in {"BEND", "CUTTING", "MARKING", "BLIND_HOLE"}:
            continue
        if (layer == "CUTTING"
                and getattr(primitive, "semantic_id", None) == "OUTER_BOUNDARY"):
            continue
        obstacle = _primitive_shape(primitive)
        if obstacle is None:
            raise ValueError(_PREFIX + "PROCESS_FEATURE_UNSUPPORTED:" + part_key)
        if local_shape.intersects(obstacle):
            if layer == "BEND":
                raise ValueError(_PREFIX + "BEND_CONFLICT:" + part_key)
            if layer == "MARKING" or layer == "BLIND_HOLE":
                raise ValueError(_PREFIX + "MARKING_OR_BLIND_HOLE_CONFLICT:" + part_key)
            if layer == "CUTTING":
                raise ValueError(_PREFIX + "EXISTING_CUTTING_CONFLICT:" + part_key)


def _slot_at(center, angle_deg):
    base = Polygon(tuple((point.x, point.y) for point in _slot(
        _COVER_SLOT_WIDTH_MM, _COVER_SLOT_LENGTH_MM,
    )))
    return translate(rotate(base, angle_deg, origin=(0.0, 0.0), use_radians=False),
                     xoff=center[0], yoff=center[1])


def _check_scenes(band, line, centers, slots, cover_offset):
    host_scene, cover_scene = DrawingScene(), DrawingScene()
    u0, v0 = cover_offset
    band_points = tuple(Vec2(float(x), float(y)) for x, y in band.exterior.coords[:-1])
    host_scene.add(PolylinePrimitive(band_points, "CHECK", closed=True, color=5,
                                     semantic_id="explicit-fastener-band"))
    cover_scene.add(PolylinePrimitive(
        tuple(Vec2(point.x-u0, point.y-v0) for point in band_points),
        "CHECK", closed=True, color=5,
                                      semantic_id="explicit-fastener-band"))
    host_scene.add(PolylinePrimitive(tuple(Vec2(*point) for point in line.coords),
                                     "CHECK", color=5,
                                     semantic_id="explicit-fastener-centerline"))
    cover_scene.add(PolylinePrimitive(
        tuple(Vec2(point[0]-u0, point[1]-v0) for point in line.coords),
                                      "CHECK", color=5,
                                      semantic_id="explicit-fastener-centerline"))
    for index, center in enumerate(centers):
        host_scene.add(CirclePrimitive(Vec2(*center), _HOST_HOLE_DIAMETER_MM/2,
                                       "CHECK", color=5,
                                       source_type="HOST_TAP_DRILL_CHECK",
                                       source_id=f"{index}"))
        # 2D drawings use each part's actual local developed coordinates.
        local_center = Vec2(center[0]-u0, center[1]-v0)
        local_slot = translate(slots[index], xoff=-u0, yoff=-v0)
        cover_scene.add(PolylinePrimitive(
            tuple(Vec2(float(x), float(y)) for x, y in local_slot.exterior.coords[:-1]),
            "CHECK", closed=True, color=5,
            semantic_id=f"cover-slot-check:{index}",
        ))
        cover_scene.add(CirclePrimitive(local_center, _HOST_HOLE_DIAMETER_MM/2,
                                        "CHECK", color=5,
                                        source_type="COAXIAL_CENTER_CHECK",
                                        source_id=f"{index}"))
    return host_scene, cover_scene


def preview(project_path, *, expected_source_sha256, identity, band_id,
            band_polygon_uv, centerline_uv, overlay_joint):
    """Replay a real saved v16 cover and check explicit paired centres.

    ``band_polygon_uv`` and ``centerline_uv`` are expressed in the selected
    head/tail MountFace's own UV frame. ``overlay_joint`` must exactly match
    the saved v16 OVERLAY Joint. The source file is read-only.
    """
    path = Path(project_path).absolute()
    digest, proposal, _, snapshot, physical, fixed = _read(path, expected_source_sha256)
    return _preview_resolved(
        path, digest, proposal, snapshot, physical, fixed,
        identity=identity, band_id=band_id, band_polygon_uv=band_polygon_uv,
        centerline_uv=centerline_uv, overlay_joint=overlay_joint,
    )


def preview_snapshot(snapshot, *, identity, band_id, band_polygon_uv,
                     centerline_uv, overlay_joint):
    """Recompute a saved fixed-band CHECK from a source-only v16 snapshot."""
    from .wire_pull_head_tail_flat_cover_project import _digest, validate as validate_cover

    if snapshot.get("wire_pull_standard", {}).get("version") != 16:
        raise ValueError(_PREFIX + "SAVED_V16_COVER_REQUIRED")
    _base, proposal, cover_check = validate_cover(snapshot)
    return _preview_resolved(
        None, _digest(snapshot), proposal, snapshot, cover_check.geometry, None,
        _replayed_cover=(proposal, cover_check),
        identity=identity, band_id=band_id, band_polygon_uv=band_polygon_uv,
        centerline_uv=centerline_uv, overlay_joint=overlay_joint,
    )


def _preview_resolved(path, digest, proposal, snapshot, physical, fixed, *,
                      identity, band_id, band_polygon_uv, centerline_uv,
                      overlay_joint, _replayed_cover=None):
    if (not isinstance(identity, tuple) or len(identity) != 2
            or any(type(value) is not str for value in identity)
            or identity not in _IDENTITIES):
        raise ValueError(_PREFIX + "FACE_REQUIRED")
    if (not isinstance(digest, str) or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)):
        raise ValueError("WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED")
    band, line, band_points, line_points = _explicit_band(
        band_id, band_polygon_uv, centerline_uv,
    )
    if (snapshot.get("wire_pull_standard", {}).get("version") != 16 or fixed is not None
            or physical is None):
        raise ValueError(_PREFIX + "SAVED_V16_COVER_REQUIRED")
    if snapshot["wire_pull_standard"].get("head_tail_flat_cover", {}).get("identity") != list(identity):
        raise ValueError(_PREFIX + "FACE_SOURCE_REQUIRED")
    side, face_id = identity
    host = physical.part(side)
    cover_key = _IDENTITIES[identity][1]
    cover = physical.part(cover_key)
    faces = tuple(face for face in host.mounting_faces if face.face_id == face_id)
    if len(faces) != 1 or faces[0].part_key != side:
        raise ValueError(_PREFIX + "MOUNT_FACE_SOURCE_REQUIRED")
    face = faces[0]
    normal = tuple(float(value) for value in face.outward_normal)
    if normal not in ((0.0, 1.0, 0.0), (0.0, -1.0, 0.0)):
        raise ValueError(_PREFIX + "MOUNT_FACE_DIRECTION_UNSUPPORTED")

    if _replayed_cover is None:
        from .wire_pull_head_tail_flat_cover_project import validate as validate_cover
        _, cover_proposal, cover_check = validate_cover(snapshot)
    else:
        cover_proposal, cover_check = _replayed_cover
    if cover_check.geometry != physical or cover_proposal != proposal:
        raise ValueError(_PREFIX + "SAVED_SOURCE_REPLAY_CHANGED")
    try:
        supplied_joint = (overlay_joint if isinstance(overlay_joint, AssemblyJoint)
                          else AssemblyJoint.from_dict(overlay_joint))
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise ValueError(_PREFIX + "OVERLAY_JOINT_REQUIRED") from exc
    try:
        recorded_joint_data = snapshot["wire_pull_standard"]["head_tail_flat_cover"]["joint"]
        canonical_joint = AssemblyJoint.from_dict(recorded_joint_data)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError(_PREFIX + "OVERLAY_JOINT_CHANGED") from exc
    canonical_rows = tuple(
        joint for joint in cover_check.geometry.joints
        if (joint.subject_part == cover_key and joint.target_part == side
            and joint.subject_region == "inner" and joint.target_region == face_id
            and joint.relation == AssemblyJointRelation.OVERLAY)
    )
    if (canonical_joint.to_dict() != recorded_joint_data
            or len(canonical_rows) != 1
            or canonical_rows[0].to_dict() != canonical_joint.to_dict()
            or supplied_joint.to_dict() != canonical_joint.to_dict()):
        raise ValueError(_PREFIX + "OVERLAY_JOINT_CHANGED")

    host_surface = _oriented_surface(
        host, face, plane=float(face.world_origin[1]),
        expected_normal=face.outward_normal,
    )
    plane = float(face.world_origin[1])
    sign = float(face.outward_normal[1])
    cover_triangles = _part_triangles(cover)
    all_cover_points = tuple(point for tri in cover_triangles for point in tri)
    signed = tuple(sign * (float(point[1]) - plane) for point in all_cover_points)
    thickness = float(proposal.spec.thickness)
    if (not all_cover_points or not all(isfinite(value) for value in signed)
            or abs(min(signed)) > TOL or abs(max(signed)-thickness) > TOL):
        raise ValueError(_PREFIX + "COVER_THICKNESS_SOURCE_CHANGED")
    outer_plane = plane + sign * thickness
    cover_surface = _oriented_surface(
        cover, face, plane=outer_plane, expected_normal=face.outward_normal,
    )
    # Check the named developed band against actual fold/process linework
    # before containment diagnostics, so a band deliberately crossing a bend
    # reports that physical conflict even when it also reaches an edge.
    _require_clear_of_features(band, host.render_data, part_key=side)
    cover_offset = cover_surface.bounds[0], cover_surface.bounds[1]
    _require_clear_of_features(
        band, cover.render_data, part_key=cover_key, local_offset=cover_offset,
    )
    common = host_surface.intersection(cover_surface)
    if (common.is_empty or not common.is_valid
            or not common.covers(band)):
        raise ValueError(_PREFIX + "BAND_MATERIAL_OR_OPENING_CONFLICT")
    if (not host_surface.covers(band) or not cover_surface.covers(band)):
        raise ValueError(_PREFIX + "BAND_MATERIAL_REQUIRED")

    distance = float(line.length)
    divisions = _fixed_division_count(distance, proposal.options)
    if type(divisions) is not int or divisions < 1:
        raise ValueError(_PREFIX + "PITCH_RULE_SOURCE_REQUIRED")
    pitch = distance / divisions
    start, end = line_points
    base_angle = degrees(atan2(end[1]-start[1], end[0]-start[0]))
    centers = tuple((start[0] + (end[0]-start[0])*index/divisions,
                     start[1] + (end[1]-start[1])*index/divisions)
                    for index in range(divisions+1))
    slots = tuple(_slot_at(center, base_angle + (90.0 if index % 2 else 0.0))
                  for index, center in enumerate(centers))
    host_disks = tuple(Point(center).buffer(
                           _HOST_HOLE_DIAMETER_MM/2 + TOL, quad_segs=128,
                       )
                       for center in centers)
    for index, shape in enumerate(host_disks):
        if any(shape.distance(other) <= TOL for other in host_disks[index+1:]):
            raise ValueError(_PREFIX + "HOST_HOLE_OVERLAP:" + side)
    for index, shape in enumerate(slots):
        if any(shape.distance(other) <= TOL for other in slots[index+1:]):
            raise ValueError(_PREFIX + "COVER_SLOT_OVERLAP:" + cover_key)
    for center, disk in zip(centers, host_disks):
        if not band.contains_properly(disk) or not host_surface.contains_properly(disk):
            raise ValueError(_PREFIX + "HOST_HOLE_MATERIAL_REQUIRED")
        _require_clear_of_features(disk, host.render_data, part_key=side)
    # The saved overlay owner supplies cover thickness and placement.  Its
    # developed view uses this same face UV frame with the real face origin.
    for slot in slots:
        if not band.contains_properly(slot) or not cover_surface.contains_properly(slot):
            raise ValueError(_PREFIX + "COVER_SLOT_MATERIAL_REQUIRED")
        _require_clear_of_features(
            slot, cover.render_data, part_key=cover_key, local_offset=cover_offset,
        )

    host_world = tuple(_world(face, u, v) for u, v in centers)
    cover_world = tuple((point[0], outer_plane, point[2]) for point in host_world)
    for center, first, second in zip(centers, host_world, cover_world):
        delta = tuple(b-a for a, b in zip(first, second))
        if (abs(delta[0]) > TOL or abs(delta[2]) > TOL
                or abs(abs(delta[1])-thickness) > TOL
                or not common.covers(Point(center))):
            raise ValueError(_PREFIX + "COAXIAL_CENTER_UNRESOLVED")
    host_scene, cover_scene = _check_scenes(
        band, line, centers, slots, cover_offset,
    )
    if path is not None and sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("WIRE_PULL_SAVED_SOURCE_CHANGED")
    return HeadTailFastenerBandCheck(
        digest, identity, supplied_joint, band_id, band_points, line_points,
        float(pitch), centers,
        tuple((u-cover_offset[0], v-cover_offset[1]) for u, v in centers),
        host_world, cover_world,
        host_scene, cover_scene,
    )
