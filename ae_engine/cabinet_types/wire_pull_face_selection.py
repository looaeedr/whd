"""Physical face selection against the canonical wire-pull assembly scene."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite, sqrt
from numbers import Real

from ..contracts import ResolvedManufacturingGeometry


_SELECTABLE_IDENTITIES = (
    ("lid", "outer"),
    ("box_body", "rear"),
    ("box_body", "left"),
    ("box_body", "right"),
    ("head", "outer"),
    ("tail", "outer"),
)
_RAY_EPSILON = 1e-9
_FACE_TOLERANCE_MM = 1e-5


def _rear_overlay_face(geometry):
    from ..assembly_joint import AssemblyJointRelation, AssemblyJointSource
    keys = {part.part_key for part in geometry.parts}
    if keys not in ({"box_body", "head", "tail", "lid", "rear_flat_cover"},
                    {"box_body", "head", "tail", "lid", "rear_flat_cover", "left_flat_cover"}):
        return None
    joints = tuple(j for j in geometry.joints_for("rear_flat_cover") if
                   (j.joint_id, j.subject_part, j.target_part, j.subject_region,
                    j.target_region, j.relation, j.source, j.direction) ==
                   ("rear_flat_cover:rear", "rear_flat_cover", "box_body", "inner", "rear",
                    AssemblyJointRelation.OVERLAY, AssemblyJointSource.FAMILY_GEOMETRY, "-Z"))
    cover = geometry.part("rear_flat_cover")
    faces = tuple(f for f in cover.mounting_faces if
                  (f.part_key, f.face_id, f.outward_normal) ==
                  ("rear_flat_cover", "outer", (0, 0, -1)))
    if len(joints) == len(faces) == 1 and cover.formed_world_triangles:
        return faces[0]
    return None


def _left_overlay_face(geometry):
    from ..assembly_joint import AssemblyJointRelation, AssemblyJointSource
    keys={part.part_key for part in geometry.parts}
    if keys not in ({"box_body","head","tail","lid","left_flat_cover"},
                    {"box_body","head","tail","lid","left_flat_cover","right_flat_cover"},
                    {"box_body","head","tail","lid","left_flat_cover","rear_flat_cover"}):
        return None
    joints=tuple(j for j in geometry.joints_for("left_flat_cover") if
        (j.joint_id,j.subject_part,j.target_part,j.subject_region,j.target_region,
         j.relation,j.source,j.direction)==
        ("left_flat_cover:left","left_flat_cover","box_body","inner","left",
         AssemblyJointRelation.OVERLAY,AssemblyJointSource.FAMILY_GEOMETRY,"-X"))
    cover=geometry.part("left_flat_cover")
    faces=tuple(f for f in cover.mounting_faces if
        (f.part_key,f.face_id,f.outward_normal)==
        ("left_flat_cover","outer",(-1,0,0)))
    return faces[0] if len(joints)==len(faces)==1 and cover.formed_world_triangles else None


def _right_overlay_face(geometry):
    from ..assembly_joint import AssemblyJointRelation, AssemblyJointSource
    keys={part.part_key for part in geometry.parts}
    if keys not in ({"box_body","head","tail","lid","right_flat_cover"},
                    {"box_body","head","tail","lid","left_flat_cover","right_flat_cover"}):
        return None
    joints=tuple(j for j in geometry.joints_for("right_flat_cover") if
        (j.joint_id,j.subject_part,j.target_part,j.subject_region,j.target_region,
         j.relation,j.source,j.direction)==
        ("right_flat_cover:right","right_flat_cover","box_body","inner","right",
         AssemblyJointRelation.OVERLAY,AssemblyJointSource.FAMILY_GEOMETRY,"+X"))
    cover=geometry.part("right_flat_cover")
    faces=tuple(f for f in cover.mounting_faces if
        (f.part_key,f.face_id,f.outward_normal)==
        ("right_flat_cover","outer",(1,0,0)))
    return faces[0] if len(joints)==len(faces)==1 and cover.formed_world_triangles else None


def _head_tail_overlay_face(geometry, side):
    """Return the logical host face for a canonical replayed endcap overlay."""
    from ..assembly_joint import AssemblyJointRelation, AssemblyJointSource
    if side not in ("head", "tail"):
        return None
    cover_key = side + "_flat_cover"
    keys = {part.part_key for part in geometry.parts}
    host_keys = {"box_body", "head", "tail", "lid"}
    dual_keys = host_keys | {"head_flat_cover", "tail_flat_cover"}
    if keys == dual_keys:
        if len(geometry.parts) != len(dual_keys) or len(geometry.joints_for(cover_key)) != 1:
            return None
    elif keys != (host_keys | {cover_key}):
        return None
    direction = "+Y" if side == "head" else "-Y"
    normal = (0, 1, 0) if side == "head" else (0, -1, 0)
    joints = tuple(joint for joint in geometry.joints_for(cover_key) if (
        joint.joint_id, joint.subject_part, joint.target_part, joint.subject_region,
        joint.target_region, joint.relation, joint.source, joint.direction,
    ) == (
        cover_key + ":" + side, cover_key, side, "inner", "outer",
        AssemblyJointRelation.OVERLAY, AssemblyJointSource.USER_ADDED, direction,
    ))
    cover = geometry.part(cover_key)
    host = geometry.part(side)
    faces = tuple(face for face in host.mounting_faces if (
        face.part_key, face.face_id, face.outward_normal,
    ) == (side, "outer", normal))
    metadata = getattr(getattr(cover, "render_data", None), "metadata", {})
    if (len(joints) != 1 or len(faces) != 1 or not cover.formed_world_triangles
            or not isinstance(metadata, Mapping)
            or metadata.get("stable_id") != cover_key
            or metadata.get("standard_cabinet_family") != "拉線箱"
            or metadata.get("source_part") != side
            or metadata.get("source_face") != "outer"):
        return None
    is_check = metadata.get("check_only") is True
    is_paired_cut = (metadata.get("check_only") is None
                     and metadata.get("detached_cut_candidate") is True
                     and metadata.get("detached_cut_owner") == "WIRE_PULL_HEAD_TAIL_FASTENER_BAND")
    if not (is_check or is_paired_cut):
        return None
    try:
        from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
        from .wire_pull_head_tail_flat_cover_check import resolved_endcap_overlay_has_contact
        if (not diagnose_world_mesh_triangle_edge_incidence(
                cover.formed_world_triangles).edges_manifold_closed
                or not resolved_endcap_overlay_has_contact(host, cover, faces[0])):
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return faces[0]


def _head_tail_overlay_outer_triangle(geometry, side, triangle):
    """Recognize an actual outward skin triangle of a replayed endcap overlay."""
    if _head_tail_overlay_face(geometry, side) is None:
        return False
    part = geometry.part(side + "_flat_cover")
    sign = 1.0 if side == "head" else -1.0
    try:
        points = tuple(_vector3(point, "triangle") for point in triangle)
        mesh_points = tuple(_vector3(point, "triangle")
                            for row in part.formed_world_triangles for point in row)
    except (TypeError, ValueError):
        return False
    if len(points) != 3 or not mesh_points:
        return False
    a, b, c = points
    winding = _dot(_cross(_subtract(b, a), _subtract(c, a)), (0.0, sign, 0.0))
    if winding <= _RAY_EPSILON:
        return False
    outer_plane = max(sign * point[1] for point in mesh_points)
    return all(abs(sign * point[1] - outer_plane) <= _FACE_TOLERANCE_MM
               for point in points)


def _canonical_faces(geometry):
    if not isinstance(geometry, ResolvedManufacturingGeometry):
        raise TypeError("WIRE_PULL_FACE_SELECTION_REQUIRES_RESOLVED_GEOMETRY")
    parts = tuple(geometry.parts or ())
    base={"box_body","head","tail","lid"}
    keys={part.part_key for part in parts}
    head_cover = _head_tail_overlay_face(geometry, "head")
    tail_cover = _head_tail_overlay_face(geometry, "tail")
    if keys == base | {"head_flat_cover"} and head_cover is None:
        return ()
    if keys == base | {"tail_flat_cover"} and tail_cover is None:
        return ()
    if keys == base | {"head_flat_cover", "tail_flat_cover"} and (
            head_cover is None or tail_cover is None):
        return ()
    if keys == base | {"left_flat_cover","rear_flat_cover"} and (
            _left_overlay_face(geometry) is None or _rear_overlay_face(geometry) is None):
        return ()
    if keys == base | {"left_flat_cover","right_flat_cover"} and (
            _left_overlay_face(geometry) is None or _right_overlay_face(geometry) is None):
        return ()
    if (keys != base
            and _rear_overlay_face(geometry) is None
            and _left_overlay_face(geometry) is None
            and _right_overlay_face(geometry) is None
            and head_cover is None
            and tail_cover is None):
        from .wire_pull_independent_cover_project import is_independent_cover_selection_scene
        if not is_independent_cover_selection_scene(geometry):
            return ()
    faces = []
    for part_key, face_id in _SELECTABLE_IDENTITIES:
        part = geometry.part(part_key)
        matches = tuple(
            face for face in tuple(part.mounting_faces or ())
            if (getattr(face, "part_key", None), getattr(face, "face_id", None))
            == (part_key, face_id)
        )
        if len(matches) != 1 or not tuple(part.formed_world_triangles or ()):
            continue
        faces.append(((part_key, face_id), matches[0]))
    return tuple(faces)


def selectable_face_ids(geometry):
    """Return only the supported physical face IDs carried by this scene."""
    return tuple(identity for identity, _face in _canonical_faces(geometry))


def selectable_face_render_part(geometry, identity):
    if identity not in selectable_face_ids(geometry):
        return None
    if identity == ("box_body", "rear") and _rear_overlay_face(geometry) is not None:
        return "rear_flat_cover"
    if identity == ("box_body","left") and _left_overlay_face(geometry) is not None:
        return "left_flat_cover"
    if identity == ("box_body","right") and _right_overlay_face(geometry) is not None:
        return "right_flat_cover"
    if identity == ("head", "outer") and _head_tail_overlay_face(geometry, "head") is not None:
        return "head_flat_cover"
    if identity == ("tail", "outer") and _head_tail_overlay_face(geometry, "tail") is not None:
        return "tail_flat_cover"
    return identity[0]


def _vector3(value, name):
    try:
        values = tuple(value)
    except TypeError as exc:
        raise ValueError("WIRE_PULL_FACE_SELECTION_RAY_INVALID: " + name) from exc
    if len(values) != 3 or any(
        isinstance(item, bool) or not isinstance(item, Real) or not isfinite(float(item))
        for item in values
    ):
        raise ValueError("WIRE_PULL_FACE_SELECTION_RAY_INVALID: " + name)
    return tuple(float(item) for item in values)


def _cross(left, right):
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _dot(left, right):
    return sum(a * b for a, b in zip(left, right))


def _subtract(left, right):
    return tuple(a - b for a, b in zip(left, right))


def _triangle_hit(origin, direction, triangle):
    a, b, c = triangle
    edge_1, edge_2 = _subtract(b, a), _subtract(c, a)
    pvec = _cross(direction, edge_2)
    determinant = _dot(edge_1, pvec)
    if abs(determinant) <= _RAY_EPSILON:
        return None
    inverse = 1.0 / determinant
    tvec = _subtract(origin, a)
    u = _dot(tvec, pvec) * inverse
    if u < -_RAY_EPSILON or u > 1.0 + _RAY_EPSILON:
        return None
    qvec = _cross(tvec, edge_1)
    v = _dot(direction, qvec) * inverse
    if v < -_RAY_EPSILON or u + v > 1.0 + _RAY_EPSILON:
        return None
    distance = _dot(edge_2, qvec) * inverse
    return distance if distance >= -_RAY_EPSILON else None


def _validated_scene_triangles(geometry):
    triangles = []
    for part in tuple(geometry.parts or ()):
        raw = tuple(part.formed_world_triangles or ())
        if not raw:
            return None
        for triangle in raw:
            try:
                points = tuple(_vector3(point, "triangle") for point in triangle)
            except (TypeError, ValueError):
                return None
            if len(points) != 3:
                return None
            triangles.append((part.part_key, points))
    return tuple(triangles) if triangles else None


def _face_contains_point(face, point):
    origin = _vector3(face.world_origin, "face_origin")
    u_axis = _vector3(face.u_direction, "face_u")
    v_axis = _vector3(face.v_direction, "face_v")
    normal = _vector3(face.outward_normal, "face_normal")
    normal_length = sqrt(_dot(normal, normal))
    if normal_length <= _RAY_EPSILON:
        return False
    normal = tuple(value / normal_length for value in normal)
    delta = _subtract(point, origin)
    if abs(_dot(delta, normal)) > _FACE_TOLERANCE_MM:
        return False
    bounds = tuple(float(value) for value in face.flat_bounds)
    if len(bounds) != 4 or any(not isfinite(value) for value in bounds):
        return False
    u, v = _dot(delta, u_axis), _dot(delta, v_axis)
    return (
        -_FACE_TOLERANCE_MM <= u <= bounds[2] - bounds[0] + _FACE_TOLERANCE_MM
        and -_FACE_TOLERANCE_MM <= v <= bounds[3] - bounds[1] + _FACE_TOLERANCE_MM
    )


def body_outer_face_triangle_indices(geometry, identity):
    """Read-only indices in the canonical formed mesh for a body outer skin.

    The actual outer skin extends to the Engine's miter intersections at
    folds. Its triangles are on the MountFace's outward plane and have its
    outward winding; clipping to nominal flat UV bounds would drop real
    material at those joins. Never create triangles across holes or returns.
    """
    if identity not in (("box_body", "rear"), ("box_body", "left"), ("box_body", "right")):
        return ()
    face = dict(_canonical_faces(geometry)).get(identity)
    if face is None:
        return ()
    origin = _vector3(face.world_origin, "face_origin")
    normal = _vector3(face.outward_normal, "face_normal")
    length = sqrt(_dot(normal, normal))
    if length <= _RAY_EPSILON:
        return ()
    normal = tuple(value / length for value in normal)
    indices = []
    for index, triangle in enumerate(geometry.part(identity[0]).formed_world_triangles):
        try:
            points = tuple(_vector3(point, "triangle") for point in triangle)
        except (TypeError, ValueError):
            return ()
        if len(points) != 3:
            return ()
        if not all(abs(_dot(_subtract(point, origin), normal)) <= _FACE_TOLERANCE_MM
                   for point in points):
            continue
        a, b, c = points
        if _dot(_cross(_subtract(b, a), _subtract(c, a)), normal) > 0:
            indices.append(index)
    return tuple(indices)


@dataclass(frozen=True)
class RearFlatCoverNominalDimensions:
    """Read-only planar sizing witness, not a part, Joint or export receipt.

    Bounds are in the selected outer skin's local U/V axes relative to its
    world origin, NOT unfolded material coordinates or a placement intent.
    """
    source_face: tuple[str, str]
    source_outer_bounds_uv_mm: tuple[float, float, float, float]
    nominal_size_uv_mm: tuple[float, float]
    edge_inset_mm: float


def project_rear_flat_cover_nominal_dimensions(geometry, identity):
    """PR-04/20: measure the real rear exterior ring before planar inset.

    Only the canonical first-type rear skin is supported here. Interior
    openings/holes do not define the exterior edge. No rectangle is inferred
    from an arbitrary envelope, no mesh is generated, and no installation
    depth, thickness, contact or manufacturing qualification is implied.
    """
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from .wire_pull_topology import GAP_MM, MountFace

    required = ("box_body", "rear")
    if identity != required:
        raise ValueError("WIRE_PULL_REAR_COVER_FACE_REQUIRED")
    if (not isinstance(geometry, ResolvedManufacturingGeometry)
            or {p.part_key for p in geometry.parts} != {"box_body", "head", "tail", "lid"}):
        raise ValueError("WIRE_PULL_REAR_COVER_OUTER_SOURCE_REQUIRED")
    face = dict(_canonical_faces(geometry)).get(required)
    if not isinstance(face, MountFace):
        raise ValueError("WIRE_PULL_REAR_COVER_OUTER_SOURCE_REQUIRED")
    part = geometry.part(required[0])
    metadata = getattr(part.render_data, "metadata", {})
    if (not isinstance(metadata, Mapping)
            or metadata.get("standard_cabinet_family") != "拉線箱"
            or metadata.get("stable_id") != required[0]
            or face.u_direction != (1, 0, 0) or face.v_direction != (0, 1, 0)
            or face.outward_normal != (0, 0, -1)):
        raise ValueError("WIRE_PULL_REAR_COVER_OUTER_SOURCE_REQUIRED")
    mesh = part.formed_world_triangles
    try:
        origin = _vector3(face.world_origin, "face_origin")
        closed = diagnose_world_mesh_triangle_edge_incidence(mesh).edges_manifold_closed
        indices = body_outer_face_triangle_indices(geometry, required)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("WIRE_PULL_REAR_COVER_OUTER_SOURCE_REQUIRED") from None
    if not closed or not indices:
        raise ValueError("WIRE_PULL_REAR_COVER_OUTER_SOURCE_REQUIRED")

    # Project only existing outward-facing skin triangles. Unlike a hull or
    # bbox, the union retains actual edge topology and existing interior holes.
    polygons = tuple(Polygon([
        (_dot(_subtract(vertex, origin), face.u_direction),
         _dot(_subtract(vertex, origin), face.v_direction))
        for vertex in mesh[index]
    ]) for index in indices)
    skin = unary_union(polygons)
    if skin.geom_type != "Polygon" or not skin.is_valid or skin.is_empty:
        raise ValueError("WIRE_PULL_REAR_COVER_OUTER_SOURCE_REQUIRED")
    exterior = Polygon(skin.exterior)
    bounds = exterior.bounds
    if not exterior.equals(box(*bounds)):
        raise ValueError("WIRE_PULL_REAR_COVER_OUTER_NOT_RECTANGULAR")
    # GAP_MM is the existing T-independent exterior-cover planar gap (PR-20),
    # not the front lid's Joint/placement constants.
    sizes = (bounds[2] - bounds[0] - 2 * GAP_MM,
             bounds[3] - bounds[1] - 2 * GAP_MM)
    if min(sizes) <= 0:
        raise ValueError("WIRE_PULL_REAR_COVER_NOMINAL_SIZE_INVALID")
    return RearFlatCoverNominalDimensions(required, bounds, sizes, GAP_MM)


def _project_side_flat_cover_nominal_dimensions(geometry, identity, side):
    """Measure the real left outer skin for a planar CHECK overlay."""
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from .wire_pull_topology import GAP_MM, MountFace
    required=("box_body",side)
    error_prefix="WIRE_PULL_"+side.upper()+"_COVER"
    normal_x = -1 if side == "left" else 1
    if identity!=required:
        raise ValueError(error_prefix+"_FACE_REQUIRED")
    if (not isinstance(geometry,ResolvedManufacturingGeometry)
            or {p.part_key for p in geometry.parts}!={"box_body","head","tail","lid"}):
        raise ValueError(error_prefix+"_OUTER_SOURCE_REQUIRED")
    face=dict(_canonical_faces(geometry)).get(required)
    if not isinstance(face,MountFace):
        raise ValueError(error_prefix+"_OUTER_SOURCE_REQUIRED")
    body=geometry.part("box_body")
    metadata=getattr(body.render_data,"metadata",{})
    if (not isinstance(metadata,Mapping)
            or metadata.get("standard_cabinet_family")!="拉線箱"
            or metadata.get("stable_id")!="box_body"
            or face.u_direction!=(0,0,normal_x) or face.v_direction!=(0,1,0)
            or face.outward_normal!=(normal_x,0,0)):
        raise ValueError(error_prefix+"_OUTER_SOURCE_REQUIRED")
    try:
        origin=_vector3(face.world_origin,"face_origin")
        closed=diagnose_world_mesh_triangle_edge_incidence(body.formed_world_triangles).edges_manifold_closed
        indices=body_outer_face_triangle_indices(geometry,required)
    except (TypeError,ValueError,OverflowError):
        raise ValueError(error_prefix+"_OUTER_SOURCE_REQUIRED") from None
    if not closed or not indices:
        raise ValueError(error_prefix+"_OUTER_SOURCE_REQUIRED")
    polygons=tuple(Polygon([(_dot(_subtract(p,origin),face.u_direction),
                             _dot(_subtract(p,origin),face.v_direction)) for p in body.formed_world_triangles[i]])
                   for i in indices)
    skin=unary_union(polygons)
    if skin.geom_type!="Polygon" or not skin.is_valid or skin.is_empty:
        raise ValueError(error_prefix+"_OUTER_SOURCE_REQUIRED")
    exterior=Polygon(skin.exterior)
    bounds=exterior.bounds
    if not exterior.equals(box(*bounds)):
        raise ValueError(error_prefix+"_OUTER_NOT_RECTANGULAR")
    sizes=(bounds[2]-bounds[0]-2*GAP_MM,bounds[3]-bounds[1]-2*GAP_MM)
    if min(sizes)<=0:
        raise ValueError(error_prefix+"_NOMINAL_SIZE_INVALID")
    return RearFlatCoverNominalDimensions(required,bounds,sizes,GAP_MM)


def project_left_flat_cover_nominal_dimensions(geometry, identity):
    return _project_side_flat_cover_nominal_dimensions(geometry, identity, 'left')


def project_right_flat_cover_nominal_dimensions(geometry, identity):
    return _project_side_flat_cover_nominal_dimensions(geometry, identity, 'right')


def pick_selectable_face(geometry, ray_origin, ray_direction):
    """Return the Engine face ID at the nearest physical scene hit, if selectable.

    The ray is a view input from the caller. Physical meshes, mounting-face IDs,
    and the decision about which surface is in front all come from this same
    immutable resolved manufacturing geometry.
    """
    faces = _canonical_faces(geometry)
    if not faces:
        return None
    origin = _vector3(ray_origin, "origin")
    direction = _vector3(ray_direction, "direction")
    length = sqrt(_dot(direction, direction))
    if length <= _RAY_EPSILON:
        raise ValueError("WIRE_PULL_FACE_SELECTION_RAY_INVALID: direction")
    direction = tuple(value / length for value in direction)
    triangles = _validated_scene_triangles(geometry)
    if triangles is None:
        return None
    distances = tuple(
        (hit, part_key, triangle) for part_key, triangle in triangles
        if (hit := _triangle_hit(origin, direction, triangle)) is not None
    )
    if not distances:
        return None
    nearest, part_key, triangle = min(distances, key=lambda item: item[0])
    point = tuple(origin[index] + nearest * direction[index] for index in range(3))
    if part_key == "head_flat_cover" and _head_tail_overlay_outer_triangle(geometry, "head", triangle):
        return ("head", "outer")
    if part_key == "tail_flat_cover" and _head_tail_overlay_outer_triangle(geometry, "tail", triangle):
        return ("tail", "outer")
    overlay = _rear_overlay_face(geometry)
    if overlay is not None:
        faces += ((("box_body", "rear"), overlay),)
    overlay = _left_overlay_face(geometry)
    if overlay is not None:
        faces += ((("box_body","left"),overlay),)
    overlay = _right_overlay_face(geometry)
    if overlay is not None:
        faces += ((("box_body", "right"), overlay),)
    overlay = _head_tail_overlay_face(geometry, "head")
    if overlay is not None:
        faces += ((("head", "outer"), overlay),)
    overlay = _head_tail_overlay_face(geometry, "tail")
    if overlay is not None:
        faces += ((("tail", "outer"), overlay),)
    matches = tuple(dict.fromkeys(identity for identity, face in faces
                                  if _face_contains_point(face, point)))
    return matches[0] if len(matches) == 1 else None
