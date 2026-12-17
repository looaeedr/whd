"""Detached head/tail flat-overlay geometry check.

This is an Engine CHECK only. It replays an existing version-1 Project source,
uses the real endcap MountFace and outer mesh, and never saves a cover or grants
manufacturing/export qualification.
"""
from dataclasses import dataclass, replace
from hashlib import sha256
from math import isfinite
from pathlib import Path

from shapely.affinity import translate
from shapely.geometry import Polygon, box
from shapely.ops import triangulate, unary_union

from ..assembly_contact import resolve_legal_coplanar_contact
from ..assembly_geometry_primitives import thicken_orthogonal_inside_surface, triangle_bounds
from ..assembly_joint import (
    AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph,
)
from ..contracts import ResolvedPhysicalMatingRegion
from ..manufacturing_render_data import PartRenderData
from ..sheetmetal_drawing import DrawingScene, PolylinePrimitive
from ..sheetmetal_geometry import Vec2
from .wire_pull_holes import _uv, _world, confirm_topology, head_opening_bounds, tail_opening_bounds
from .wire_pull_project import KEY, _resolved_geometry
from .wire_pull_saved_export import _read, _volume
from .wire_pull_topology import GAP_MM, TOL, PhysicalPart, _require_closed

_PREFIX = "WIRE_PULL_HEAD_TAIL_FLAT_COVER_"
_IDENTITIES = {
    ("head", "outer"): (1, "head_flat_cover"),
    ("tail", "outer"): (-1, "tail_flat_cover"),
}


@dataclass(frozen=True)
class HeadTailFlatCoverCheck:
    source_sha256: str
    identity: tuple[str, str]
    geometry: object
    thickness_mm: float
    footprint_area_mm2: float
    contact_area_mm2: float
    uncovered_opening_area_mm2: float
    outside_bounds: tuple
    contact_witnesses: tuple
    preview_envelope_dimensions: tuple
    warning_code: str = "WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY"


def _joint_for(identity, cover_key, face):
    side, face_id = identity
    sign = face.outward_normal[1]
    direction = "+Y" if sign > 0 else "-Y"
    return AssemblyJoint(
        cover_key + ":" + side,
        cover_key,
        side,
        "inner",
        face_id,
        AssemblyJointRelation.OVERLAY,
        source=AssemblyJointSource.USER_ADDED,
        direction=direction,
    )


def _require_joint(joint, identity, cover_key, face):
    if not isinstance(joint, AssemblyJoint):
        raise ValueError(_PREFIX + "JOINT_SOURCE_REQUIRED")
    side, face_id = identity
    direction = "+Y" if face.outward_normal[1] > 0 else "-Y"
    expected = (
        cover_key + ":" + side, cover_key, side, "inner", face_id,
        AssemblyJointRelation.OVERLAY, AssemblyJointSource.USER_ADDED, direction,
    )
    actual = (
        joint.joint_id, joint.subject_part, joint.target_part, joint.subject_region,
        joint.target_region, joint.relation, joint.source, joint.direction,
    )
    if actual != expected:
        raise ValueError(_PREFIX + "JOINT_SOURCE_REQUIRED")


def _projected_outer_skin(part, face, expected_normal):
    return _projected_skin(part.world_triangles, face, expected_normal)


def _projected_skin(triangles, face, expected_normal):
    axis = 1
    plane = face.world_origin[axis]
    rows = []
    for tri in triangles:
        if not all(abs(point[axis] - plane) <= TOL for point in tri):
            continue
        a, b, c = tri
        cross = (
            (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]),
            (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]),
            (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]),
        )
        alignment = sum(x * n for x, n in zip(cross, expected_normal))
        if alignment <= TOL:
            continue
        uv = tuple(_uv(face, point) for point in tri)
        polygon = Polygon(uv)
        if polygon.is_valid and polygon.area > TOL:
            rows.append((uv, polygon))
    if not rows:
        raise ValueError(_PREFIX + "HOST_OUTER_SKIN_REQUIRED")
    surface = unary_union(tuple(row[1] for row in rows))
    if (surface.geom_type != "Polygon" or not surface.is_valid or surface.is_empty
            or surface.area <= TOL):
        raise ValueError(_PREFIX + "HOST_OUTER_SKIN_UNRESOLVED")
    # The MountFace UV box is a feature-coordinate domain, not the formed
    # outer perimeter: real endcap relief triangles can project beyond it.
    # The face identity/plane comes from MountFace; its footprint comes only
    # from the actual oriented outer-skin triangles above.
    return tuple(rows), surface


def _opening_polygon(identity, proposal):
    side = identity[0]
    bounds = head_opening_bounds(proposal) if side == "head" else tail_opening_bounds(proposal)
    if bounds is None:
        return Polygon()
    return box(*bounds)


def _require_no_penetration(physical, face, footprint, thickness):
    """Prove separation conservatively for the detached CHECK.

    This is not a general exact mesh-intersection solver.  It accepts a source
    solid only when its signed-axis bounds or projected bounds prove it is
    disjoint from the cover slab; an unresolved bounding overlap is rejected.
    """
    axis = 1
    plane = face.world_origin[axis]
    sign = face.outward_normal[axis]
    for part in physical.parts:
        try:
            triangles = tuple(tuple(tuple(float(value) for value in point) for point in tri)
                              for tri in part.world_triangles)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(_PREFIX + "SOLID_PENETRATION") from None
        if not triangles or any(len(tri) != 3 for tri in triangles):
            raise ValueError(_PREFIX + "SOLID_PENETRATION")
        points = tuple(point for tri in triangles for point in tri)
        if any(len(point) != 3 or not all(isfinite(value) for value in point)
               for point in points):
            raise ValueError(_PREFIX + "SOLID_PENETRATION")
        signed = tuple(sign * (point[axis] - plane) for point in points)
        if max(signed) <= TOL or min(signed) >= thickness - TOL:
            continue
        uv = tuple(_uv(face, point) for point in points)
        u, v = zip(*uv)
        # An unresolved positive bounding overlap is rejected for CHECK; do
        # not infer no interference from zero-area projected side-wall faces.
        possible = box(min(u), min(v), max(u), max(v)).intersection(footprint)
        if possible.area > TOL:
            raise ValueError(_PREFIX + "SOLID_PENETRATION")


def _legal_contact_witnesses(rows, face, footprint, identity, cover_key):
    side, face_id = identity
    normal = tuple(float(value) for value in face.outward_normal)
    opposite = tuple(-value for value in normal)
    plane_point = tuple(float(value) for value in face.world_origin)
    cover_world = tuple(_world(face, u, v) for u, v in tuple(footprint.exterior.coords)[:-1])
    cover_region = ResolvedPhysicalMatingRegion(
        cover_key, "inner", "OVERLAY_INNER_SKIN", "FLAT_COVER_INNER_SKIN",
        (plane_point, opposite), opposite, cover_world,
        provenance={"source": "WIRE_PULL_DETACHED_CHECK", "identity": identity},
    )
    contacts = []
    contact_area = 0.0
    for _, host_triangle in rows:
        overlap = host_triangle.intersection(footprint)
        if overlap.is_empty or overlap.area <= TOL:
            continue
        pieces = (overlap,) if overlap.geom_type == "Polygon" else tuple(
            piece for piece in getattr(overlap, "geoms", ())
            if piece.geom_type == "Polygon" and piece.area > TOL
        )
        for piece in pieces:
            host_world = tuple(_world(face, u, v) for u, v in tuple(piece.exterior.coords)[:-1])
            host_region = ResolvedPhysicalMatingRegion(
                side, face_id, "ENDCAP_OUTER_SKIN", "FLAT_ENDCAP_OUTER_SKIN",
                (plane_point, normal), normal, host_world,
                provenance={"source": "WIRE_PULL_ENGINE_MOUNT_FACE", "identity": identity},
            )
            result = resolve_legal_coplanar_contact(host_region, cover_region)
            if result.status != "LEGAL_CONTACT" or result.contact is None:
                raise ValueError(_PREFIX + "OVERLAY_CONTACT_UNRESOLVED")
            area = float(result.evidence.get("overlap_area", 0.0))
            if not isfinite(area) or area <= TOL:
                raise ValueError(_PREFIX + "OVERLAY_CONTACT_UNRESOLVED")
            contacts.append(result.contact)
            contact_area += area
    expected_area = float(unary_union(tuple(row[1] for row in rows)).intersection(footprint).area)
    if not contacts or abs(contact_area - expected_area) > TOL:
        raise ValueError(_PREFIX + "CONTACT_AREA_UNVERIFIED")
    return tuple(contacts), contact_area


def resolved_endcap_overlay_has_contact(host, cover, face):
    """Verify an actual opposed-skin contact for a replayed selectable cover."""
    normal = tuple(face.outward_normal)
    mesh = cover.formed_world_triangles
    plane = face.world_origin[1]
    if any(normal[1] * (point[1] - plane) < -TOL for tri in mesh for point in tri):
        return False
    host_rows, host_surface = _projected_skin(host.formed_world_triangles, face, normal)
    cover_rows, cover_surface = _projected_skin(mesh, face, tuple(-n for n in normal))
    if host_surface.intersection(cover_surface).area <= TOL:
        return False
    # Use real triangle footprints, so no witness fills an existing cut hole.
    for _, cover_triangle in cover_rows:
        touching = tuple(row for row in host_rows
                         if row[1].intersection(cover_triangle).area > TOL)
        if touching:
            contacts, _ = _legal_contact_witnesses(
                touching, face, cover_triangle, (host.part_key, face.face_id), cover.part_key,
            )
            return bool(contacts)
    return False


def _cover_part(identity, face, footprint, thickness):
    side, _ = identity
    cover_key = _IDENTITIES[identity][1]
    x0, y0, x1, y1 = footprint.bounds
    local_material = translate(footprint, xoff=-x0, yoff=-y0)
    scene = DrawingScene()
    scene.add(PolylinePrimitive(
        tuple(Vec2(float(x - x0), float(y - y0))
              for x, y in tuple(footprint.exterior.coords)[:-1]),
        "CHECK",
        closed=True,
        color=5,
        semantic_id=cover_key + ":outline",
    ))
    render = PartRenderData(
        scene=scene,
        material=local_material,
        fold_guides=(),
        metadata={
            "stable_id": cover_key,
            "standard_cabinet_family": "拉線箱",
            "formed_geometry_verified": False,
            "check_only": True,
            "source_part": side,
            "source_face": "outer",
        },
    )
    planar_triangles = []
    for piece in triangulate(footprint):
        if not footprint.covers(piece) or piece.area <= TOL:
            continue
        coords = tuple(piece.exterior.coords)[:3]
        tri = tuple((float(x), float(y), 0.0) for x, y in coords)
        a, b, c = tri
        cross_z = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
        planar_triangles.append(tri if cross_z > 0 else (tri[0], tri[2], tri[1]))
    triangulated = unary_union(tuple(Polygon(tuple((p[0], p[1]) for p in tri))
                                      for tri in planar_triangles))
    if not planar_triangles or triangulated.symmetric_difference(footprint).area > TOL:
        raise ValueError(_PREFIX + "FOOTPRINT_TRIANGULATION_UNRESOLVED")
    local_solid = thicken_orthogonal_inside_surface(
        tuple(planar_triangles), ((0, 0, 1),) * len(planar_triangles), thickness,
    )
    normal = tuple(float(value) for value in face.outward_normal)
    mesh = tuple(tuple(
        tuple(_world(face, point[0], point[1])[axis] + normal[axis] * point[2]
              for axis in range(3))
        for point in tri
    ) for tri in local_solid)
    _require_closed(mesh)
    return PhysicalPart(cover_key, render, (), (), mesh, ())


def _solve(proposal, identity, digest, *, joint=None):
    expected_sign, cover_key = _IDENTITIES[identity]
    physical = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    host = physical.part(identity[0])
    faces = tuple(face for face in host.mounting_faces if face.face_id == identity[1])
    if (len(faces) != 1 or faces[0].part_key != identity[0]
            or faces[0].outward_normal != (0, expected_sign, 0)):
        raise ValueError(_PREFIX + "HOST_FACE_SOURCE_REQUIRED")
    face = faces[0]
    rows, surface = _projected_outer_skin(host, face, face.outward_normal)
    outline = Polygon(surface.exterior)
    footprint = outline.buffer(-GAP_MM, join_style="mitre")
    if (footprint.geom_type != "Polygon" or not footprint.is_valid or footprint.is_empty
            or footprint.interiors or footprint.area <= TOL):
        raise ValueError(_PREFIX + "INSET_FOOTPRINT_UNRESOLVED")
    opening = _opening_polygon(identity, proposal)
    expected_gap = Polygon()
    if not opening.is_empty:
        if not footprint.buffer(TOL).covers(opening):
            raise ValueError(_PREFIX + "OPENING_NOT_COVERED")
        expected_gap = footprint.intersection(opening)
    uncovered = footprint.difference(surface)
    if uncovered.symmetric_difference(expected_gap).area > TOL:
        raise ValueError(_PREFIX + "UNAUTHORIZED_MATERIAL_GAP")
    thickness = float(proposal.spec.thickness)
    if not isfinite(thickness) or thickness <= TOL:
        raise ValueError(_PREFIX + "BOX_THICKNESS_SOURCE_REQUIRED")
    _require_no_penetration(physical, face, footprint, thickness)
    contacts, contact_area = _legal_contact_witnesses(rows, face, footprint, identity, cover_key)
    cover = _cover_part(identity, face, footprint, thickness)
    bounds = triangle_bounds(cover.world_triangles)
    axis = 1
    plane = face.world_origin[axis]
    sign = face.outward_normal[axis]
    projected = (bounds[axis][0] - plane) * sign, (bounds[axis][1] - plane) * sign
    if (abs(min(projected)) > TOL or abs(max(projected) - thickness) > TOL
            or abs(_volume(cover.world_triangles) - footprint.area * thickness) > TOL):
        raise ValueError(_PREFIX + "PHYSICAL_THICKNESS_OR_PLACEMENT_CHANGED")
    joint = _joint_for(identity, cover_key, face) if joint is None else joint
    _require_joint(joint, identity, cover_key, face)
    parts = (*physical.parts, cover)
    graph = ResolvedAssemblyGraph(
        tuple(part.part_key for part in parts),
        (*physical.joints, joint),
    )
    outside = triangle_bounds(tuple(
        triangle for part in parts for triangle in part.world_triangles
    ))
    detached = replace(
        physical, parts=parts, joint_graph=graph, outside_bounds=outside,
    )
    return HeadTailFlatCoverCheck(
        digest, identity, _resolved_geometry(detached), thickness, float(footprint.area),
        contact_area, float(uncovered.area), outside, contacts,
        tuple(float(high - low) for low, high in outside),
    )


def preview(project_path, *, expected_source_sha256, identity):
    """Check one source-bound, detached flat overlay on head/outer or tail/outer."""
    if identity not in _IDENTITIES:
        raise ValueError(_PREFIX + "FACE_REQUIRED")
    if (not isinstance(expected_source_sha256, str) or len(expected_source_sha256) != 64
            or any(char not in "0123456789abcdef" for char in expected_source_sha256)):
        raise ValueError("WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED")
    path = Path(project_path).absolute()
    digest, proposal, _, snapshot, _, fixed = _read(path, expected_source_sha256)
    if (snapshot.get(KEY, {}).get("version") != 1 or fixed is not None):
        raise ValueError(_PREFIX + "ORIGINAL_PROJECT_SOURCE_REQUIRED")
    result = _solve(proposal, identity, digest)
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("WIRE_PULL_SAVED_SOURCE_CHANGED")
    return result
