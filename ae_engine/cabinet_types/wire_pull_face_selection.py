"""Physical face selection against the canonical wire-pull assembly scene."""
from __future__ import annotations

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


def _canonical_faces(geometry):
    if not isinstance(geometry, ResolvedManufacturingGeometry):
        raise TypeError("WIRE_PULL_FACE_SELECTION_REQUIRES_RESOLVED_GEOMETRY")
    parts = tuple(geometry.parts or ())
    if {part.part_key for part in parts} != {"box_body", "head", "tail", "lid"}:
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
            triangles.append(points)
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
        hit for triangle in triangles
        if (hit := _triangle_hit(origin, direction, triangle)) is not None
    )
    if not distances:
        return None
    nearest = min(distances)
    point = tuple(origin[index] + nearest * direction[index] for index in range(3))
    matches = tuple(identity for identity, face in faces if _face_contains_point(face, point))
    return matches[0] if len(matches) == 1 else None
