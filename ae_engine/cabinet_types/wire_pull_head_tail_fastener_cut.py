"""Detached physical cuts for one saved head/tail fastener-band source.

The v17 source remains a CHECK-only Project record.  This owner revalidates
that source, then creates actual paired CUTTING features and closed solids in
memory.  It does not mutate the Project or grant saved-export eligibility.
"""
from dataclasses import dataclass, replace
from math import atan2, degrees, isclose, isfinite

from shapely.affinity import translate
from shapely.geometry import Polygon
from shapely.ops import triangulate, unary_union

from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ..assembly_geometry_primitives import thicken_orthogonal_inside_surface, triangle_bounds
from ..manufacturing_render_data import PartRenderData, material_polygon_from_final_scene
from ..physical_sheet_features import with_physical_sheet_features
from ..sheetmetal_drawing import DrawingScene, PolylinePrimitive
from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ..sheetmetal_feature_surface import _feature_footprint
from ..sheetmetal_geometry import Vec2
from .wire_pull_head_tail_fastener_check import (
    _COVER_SLOT_LENGTH_MM, _COVER_SLOT_WIDTH_MM, _HOST_HOLE_DIAMETER_MM,
    _oriented_surface,
)
from .wire_pull_head_tail_flat_cover_check import _IDENTITIES
from .wire_pull_left_pair_check import _feature, build_cover_slot_feature
from .wire_pull_project import _resolved_geometry
from .wire_pull_saved_export import _volume
from .wire_pull_topology import TOL, _require_closed
from .wire_pull_holes import _face, _world, confirm_topology

_PREFIX = "WIRE_PULL_HEAD_TAIL_FASTENER_CUT_"
_WARNING = _PREFIX + "CHECK_ONLY"


@dataclass(frozen=True)
class HeadTailFastenerCutPair:
    """One traceable Ø5.3 host circle and 9×13 cover slot."""

    group_id: str
    host_center_world: tuple[float, float, float]
    cover_center_world: tuple[float, float, float]
    world_axis: tuple[float, float, float]
    slot_rotation_deg: int
    host_feature: object
    cover_feature: object


@dataclass(frozen=True)
class HeadTailFastenerBandCutCheck:
    """Detached physical CUTTING result; neither a saved receipt nor DXF permit."""

    source_sha256: str
    check_record_sha256: str
    identity: tuple[str, str]
    band_id: str
    overlay_joint: object
    pairs: tuple[HeadTailFastenerCutPair, ...]
    geometry: object
    outside_bounds: tuple
    host_removed_volume_mm3: float
    cover_removed_volume_mm3: float
    warning_code: str = _WARNING


def _features(proposal, band_check, host_face, cover_offset):
    side, _face_id = band_check.identity
    if len(band_check.host_centers_uv) != len(band_check.cover_centers_uv):
        raise ValueError(_PREFIX + "PAIR_COUNT_CHANGED")
    start, end = band_check.centerline_uv
    angle = degrees(atan2(end[1] - start[1], end[0] - start[0]))
    quarter = round(angle / 90.0)
    if abs(angle - quarter * 90.0) > TOL:
        # Existing ProfileFeature rotation is intentionally limited to the
        # canonical 0/90/180/270 feature frames.
        raise ValueError(_PREFIX + "SLOT_ROTATION_UNSUPPORTED")
    base_rotation = int(quarter * 90) % 180
    existing_ids = {member.group_id for member in proposal.members}
    host_features, cover_features, pairs = [], [], []
    normal_y = float(host_face.outward_normal[1])
    cover_thickness = float(proposal.spec.thickness)
    for index, (host_uv, cover_uv, host_world, cover_world) in enumerate(zip(
            band_check.host_centers_uv, band_check.cover_centers_uv,
            band_check.host_centers_world, band_check.cover_centers_world)):
        group_id = f"fixed:{side}_flat_cover:{band_check.band_id}:{index}"
        if group_id in existing_ids:
            raise ValueError(_PREFIX + "FEATURE_GROUP_CONFLICT")
        rotation = (base_rotation + 90 * (index % 2)) % 180
        host_feature = _feature(CircleFeature(
            diameter=_HOST_HOLE_DIAMETER_MM,
            anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,
            offset=Vec2(*host_uv),
        ), group_id, host_face.face_id)
        cover_feature = _feature(build_cover_slot_feature(
            u=cover_uv[0], v=cover_uv[1], width_mm=_COVER_SLOT_WIDTH_MM,
            length_mm=_COVER_SLOT_LENGTH_MM, rotation_deg=rotation,
        ), group_id, "outer")
        expected_cover = tuple(
            host_world[axis] + (normal_y * cover_thickness if axis == 1 else 0.0)
            for axis in range(3)
        )
        if (any(abs(float(a) - float(b)) > TOL
                for a, b in zip(expected_cover, cover_world))
                or abs(float(host_world[0]) - float(cover_world[0])) > TOL
                or abs(float(host_world[2]) - float(cover_world[2])) > TOL):
            raise ValueError(_PREFIX + "COAXIAL_AXIS_CHANGED")
        host_features.append(host_feature)
        cover_features.append(cover_feature)
        pairs.append(HeadTailFastenerCutPair(
            group_id, tuple(host_world), tuple(cover_world),
            (0.0, normal_y, 0.0), rotation, host_feature, cover_feature,
        ))
    return tuple(host_features), tuple(cover_features), tuple(pairs)


def _verify_pair_clearance(features, band_polygon, *, local_offset=(0.0, 0.0)):
    shapes = tuple(_feature_footprint(feature, 0.0, 0.0) for feature in features)
    for index, shape in enumerate(shapes):
        if (shape.is_empty or not shape.is_valid or shape.area <= TOL
                or not band_polygon.contains_properly(
                    translate(shape, xoff=local_offset[0], yoff=local_offset[1]))):
            raise ValueError(_PREFIX + "BAND_MATERIAL_REQUIRED")
        if any(shape.distance(other) <= TOL for other in shapes[index + 1:]):
            raise ValueError(_PREFIX + "PAIR_FEATURES_OVERLAP")
    return shapes


def _outer_boundary_render(cover, features):
    material = cover.render_data.material
    if (material.geom_type != "Polygon" or not material.is_valid
            or material.is_empty or material.interiors or material.area <= TOL):
        raise ValueError(_PREFIX + "COVER_STOCK_SOURCE_CHANGED")
    points = tuple(Vec2(float(x), float(y)) for x, y in material.exterior.coords[:-1])
    scene = DrawingScene()
    # Rebuild the manufacturing stock outline from the physical material
    # polygon.  No CHECK primitive is copied or relabelled.
    scene.add(PolylinePrimitive(
        points, "CUTTING", closed=True, color=3, semantic_id="OUTER_BOUNDARY",
    ))
    resolved_stock = material_polygon_from_final_scene(scene)
    if resolved_stock.symmetric_difference(material).area > TOL:
        raise ValueError(_PREFIX + "COVER_STOCK_OUTLINE_CHANGED")
    metadata = dict(cover.render_data.metadata or {})
    metadata.pop("check_only", None)
    metadata.update({
        "stable_id": cover.part_key,
        "formed_geometry_verified": False,
        "detached_cut_candidate": True,
        "detached_cut_owner": "WIRE_PULL_HEAD_TAIL_FASTENER_BAND",
    })
    source = PartRenderData(
        scene=scene, material=material, fold_guides=(), metadata=metadata,
        unfolded_topology=cover.render_data.unfolded_topology,
        box_body_face_contexts=cover.render_data.box_body_face_contexts,
    )
    result = with_physical_sheet_features(cover.part_key, source, features)
    if (not result.material.is_valid or result.material.is_empty
            or not material.covers(result.material)
            or not result.material.exterior.equals(material.exterior)
            or not result.material.equals(material_polygon_from_final_scene(result.scene))):
        raise ValueError(_PREFIX + "COVER_CUT_MATERIAL_UNVERIFIED")
    return result


def _closed_cover_mesh(material, face, offset, thickness):
    cells = tuple(
        polygon for polygon in triangulate(material)
        if material.covers(polygon) and polygon.area > TOL
    )
    if not cells or unary_union(cells).symmetric_difference(material).area > TOL:
        raise ValueError(_PREFIX + "COVER_CUT_TRIANGULATION_UNRESOLVED")
    triangles = []
    for polygon in cells:
        points = tuple(polygon.exterior.coords)[:3]
        if len(points) != 3:
            raise ValueError(_PREFIX + "COVER_CUT_TRIANGULATION_UNRESOLVED")
        a, b, c = points
        area2 = ((b[0] - a[0]) * (c[1] - a[1])
                 - (b[1] - a[1]) * (c[0] - a[0]))
        if abs(area2) <= TOL:
            raise ValueError(_PREFIX + "COVER_CUT_TRIANGULATION_UNRESOLVED")
        if area2 < 0:
            b, c = c, b
        triangles.append(tuple((float(x), float(y), 0.0) for x, y in (a, b, c)))
    local = thicken_orthogonal_inside_surface(
        tuple(triangles), ((0, 0, 1),) * len(triangles), thickness,
    )
    origin_u, origin_v = float(offset[0]), float(offset[1])
    normal = tuple(float(value) for value in face.outward_normal)
    mesh = tuple(tuple(
        tuple(_world(face, origin_u + point[0], origin_v + point[1])[axis]
              + normal[axis] * point[2] for axis in range(3))
        for point in triangle
    ) for triangle in local)
    _require_closed(mesh)
    return mesh


def _verify_through_cut(old, new, features, thickness, part_key):
    old_material, new_material = old.render_data.material, new.render_data.material
    footprints = tuple(_feature_footprint(feature, 0.0, 0.0) for feature in features)
    removed = old_material.difference(new_material)
    if (not old_material.covers(new_material)
            or not new_material.exterior.equals(old_material.exterior)
            or removed.symmetric_difference(unary_union(footprints)).area > TOL):
        raise ValueError(_PREFIX + "CUT_MATERIAL_UNVERIFIED:" + part_key)
    _require_closed(new.formed_world_triangles)
    if not diagnose_world_mesh_triangle_edge_incidence(
            new.formed_world_triangles).edges_manifold_closed:
        raise ValueError(_PREFIX + "CUT_SOLID_NOT_CLOSED:" + part_key)
    removed_volume = _volume(old.formed_world_triangles) - _volume(new.formed_world_triangles)
    expected = (old_material.area - new_material.area) * thickness
    if (removed_volume <= TOL or not isclose(
            removed_volume, expected, rel_tol=1e-10, abs_tol=TOL)):
        raise ValueError(_PREFIX + "CUT_THROUGH_THICKNESS_UNVERIFIED:" + part_key)
    return removed_volume


def resolve(snapshot):
    """Resolve actual paired CUTTING geometry from a validated v17 source.

    The function is deliberately detached: it returns remeshed parts only and
    does not persist those parts or alter any saved-export admission rule.
    """
    from .wire_pull_head_tail_fastener_project import validate as validate_source

    _, proposal, cover_check, band_check = validate_source(snapshot)
    return _resolve_replayed_cut(snapshot, proposal, cover_check, band_check)


def _resolve_replayed_cut(snapshot, proposal, cover_check, band_check):
    """Consume the freshly verified cover, joint and band in the same operation."""
    identity = band_check.identity
    if identity not in _IDENTITIES or cover_check.identity != identity:
        raise ValueError(_PREFIX + "FACE_SOURCE_REQUIRED")
    source_geometry = cover_check.geometry
    side, face_id = identity
    cover_key = _IDENTITIES[identity][1]
    source_host = source_geometry.part(side)
    source_cover = source_geometry.part(cover_key)
    faces = tuple(face for face in source_host.mounting_faces
                  if face.face_id == face_id and face.part_key == side)
    if len(faces) != 1 or faces[0].outward_normal not in (
            (0, 1, 0), (0, -1, 0)):
        raise ValueError(_PREFIX + "MOUNT_FACE_SOURCE_REQUIRED")
    host_face = faces[0]
    normal_y = float(host_face.outward_normal[1])
    if normal_y != float(_IDENTITIES[identity][0]):
        raise ValueError(_PREFIX + "MOUNT_FACE_DIRECTION_CHANGED")

    canonical_joints = tuple(
        joint for joint in source_geometry.joints
        if (joint.subject_part == cover_key and joint.target_part == side
            and joint.subject_region == "inner" and joint.target_region == face_id
            and joint.relation.value == "OVERLAY")
    )
    if (len(canonical_joints) != 1 or canonical_joints[0] != band_check.joint
            or band_check.joint not in source_geometry.joints):
        raise ValueError(_PREFIX + "OVERLAY_JOINT_SOURCE_REQUIRED")

    outer_plane = (float(host_face.world_origin[1])
                   + normal_y * float(proposal.spec.thickness))
    cover_surface = _oriented_surface(
        source_cover, host_face, plane=outer_plane,
        expected_normal=host_face.outward_normal,
    )
    cover_offset = (float(cover_surface.bounds[0]), float(cover_surface.bounds[1]))
    cover_local = translate(
        source_cover.render_data.material,
        xoff=cover_offset[0], yoff=cover_offset[1],
    )
    if cover_local.symmetric_difference(cover_surface).area > TOL:
        raise ValueError(_PREFIX + "COVER_MOUNT_FACE_SOURCE_CHANGED")

    host_features, cover_features, pairs = _features(
        proposal, band_check, host_face, cover_offset,
    )
    from shapely.geometry import Polygon
    band_polygon = Polygon(band_check.band_polygon_uv)
    host_shapes = _verify_pair_clearance(host_features, band_polygon)
    cover_shapes = _verify_pair_clearance(
        cover_features, band_polygon, local_offset=cover_offset,
    )

    # Re-enter the existing four-part source/Fold/feature owner.  Added
    # features are ephemeral inputs; proposal/manual data remain untouched.
    topology = confirm_topology(
        proposal.spec, proposal, manual=proposal.manual,
        physical_feature_additions={side: host_features},
    )
    base_geometry = _resolved_geometry(topology)
    expected_base_joints = tuple(joint for joint in source_geometry.joints
                                 if joint != band_check.joint)
    if base_geometry.joints != expected_base_joints:
        raise ValueError(_PREFIX + "HOST_JOINT_GRAPH_CHANGED")
    for key in ("box_body", "head", "tail", "lid"):
        if key != side and base_geometry.part(key) != source_geometry.part(key):
            raise ValueError(_PREFIX + "UNRELATED_PART_CHANGED:" + key)

    cut_host = base_geometry.part(side)
    host_removed = _verify_through_cut(
        source_host, cut_host, host_features, proposal.spec.thickness, side,
    )
    cover_render = _outer_boundary_render(source_cover, cover_features)
    cover_mesh = _closed_cover_mesh(
        cover_render.material, host_face, cover_offset, proposal.spec.thickness,
    )
    cut_cover = replace(
        source_cover, render_data=cover_render, formed_world_triangles=cover_mesh,
    )
    cover_removed = _verify_through_cut(
        source_cover, cut_cover, cover_features, proposal.spec.thickness, cover_key,
    )

    replacements = {part.part_key: part for part in base_geometry.parts}
    replacements[cover_key] = cut_cover
    parts = tuple(replacements[part.part_key] for part in source_geometry.parts)
    if tuple(part.part_key for part in parts) != tuple(
            part.part_key for part in source_geometry.parts):
        raise ValueError(_PREFIX + "PART_IDENTITY_CHANGED")
    geometry = replace(source_geometry, parts=parts)
    bounds = triangle_bounds(tuple(
        triangle for part in geometry.parts
        for triangle in tuple(part.formed_world_triangles or ())
    ))
    if bounds != cover_check.outside_bounds:
        raise ValueError(_PREFIX + "ASSEMBLY_ENVELOPE_CHANGED")
    for part_key in (side, cover_key):
        part = geometry.part(part_key)
        if not diagnose_world_mesh_triangle_edge_incidence(
                part.formed_world_triangles).edges_manifold_closed:
            raise ValueError(_PREFIX + "CUT_SOLID_NOT_CLOSED:" + part_key)

    # These footprints are the exact features consumed by the existing
    # physical-sheet renderer and checked against each part's stock above.
    if len(host_shapes) != len(cover_shapes) or len(pairs) != len(host_shapes):
        raise ValueError(_PREFIX + "PAIR_COUNT_CHANGED")
    record = snapshot["wire_pull_standard"]["head_tail_fastener_band_check"]
    return HeadTailFastenerBandCutCheck(
        band_check.source_sha256, record["record_sha256"], identity,
        band_check.band_id, band_check.joint, pairs, geometry, bounds,
        float(host_removed), float(cover_removed),
    )
