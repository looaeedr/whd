# -*- coding: utf-8 -*-
# WHD 尺寸硬契約（CURRENT：個人AI檔案庫/第二層_專案與SOP/07_Phase6尺寸語意與標準截角母規則.md）：
# 3D 操作輸入為唯一資料來源，輸入的是折後包外尺寸及折彎方向；不可用下游組合體回寫輸入。
# 同一拓樸／板厚 T：料長 = 包外 − 實際相鄰 BEND 數(0/1/2)*T；包外 = 料長 + 同一折彎數*T。
# 展開 BEND = 料長前綴和；由展開邊界與 BEND 差分得料長，再按拓樸/T 可反算包外，正反算須一致。
# 單板3D、組合3D、2D及製造/DXF都由這份輸入推導；角度正負只定折彎方向，WRAP/OVERLAY 是裝配語意.

"""Shared assembly-space geometry transforms.

This module owns only pure 3D coordinate placement.  It does not know about
GUI state, rendering, DXF output, or collision ownership.  Both the FinalScene
viewer and manufacturing-side assembly collision code consume this same
transform so an assembled part has one world-coordinate definition.
"""
from __future__ import annotations

from .assembly_mesh_reuse import reuse_local_mesh

from dataclasses import dataclass
import math


from .assembly_geometry_primitives import (
    triangle_bounds,
    thicken_triangle_surface,
    place_assembly_points,
    place_assembly_triangles,
    place_endcap_against_box_body,
)

from .assembly_geometry_folded_mesh import (
    _segment_value,
    _as_float,
    _profile_base_index,
    place_box_body_structure_points,
    _profile_geometry,
    folded_profile_segment_center_from_envelope,
    folded_profile_segment_center_from_full_envelope,
    _profile_segment_index,
    _profile_map,
    _profile_flat_map,
    _fold_mask_for_cross_coordinate,
    _profile_map_with_guides,
    _prepare_profile_mapper,
    folded_mesh_from_polygon,
    folded_world_mesh_from_render_data,
)

@dataclass(frozen=True)
class MeshInterferenceDiagnostic:
    """UI diagnostics for real world-space sheet-surface crossings.

    Coplanar contact is intentionally ignored: a mating skin touching another
    skin is not automatically an interference.  The highlighted target
    triangles are the EndCap/Tail physical-solid faces whose edges actually
    cross the retained Box Body physical-solid faces.
    """

    target_triangles: tuple
    intersection_points: tuple[tuple[float, float, float], ...]
    pair_count: int = 0
    intersection_segments: tuple = ()
    target_face_indices: tuple[int, ...] = ()

    @property
    def has_interference(self) -> bool:
        return bool(self.target_triangles)


def restore_unrelieved_endcap_material(material):
    """Restore exterior corner reliefs for *assembly diagnostics only*.

    The current EndCap manufacturing material already contains fixed corner
    relief on its exterior ring.  To see the raw interference that those
    legacy/fixed cuts hide, rebuild the rectangular blank envelope while
    preserving every through-hole interior.  This helper must never replace
    production CUTTING geometry.
    """
    from shapely.geometry import MultiPolygon, Polygon, box
    from shapely.ops import unary_union

    if material is None or getattr(material, "is_empty", True):
        return material
    minx, miny, maxx, maxy = map(float, material.bounds)
    restored = box(minx, miny, maxx, maxy)
    polygons = ()
    if isinstance(material, Polygon):
        polygons = (material,)
    elif isinstance(material, MultiPolygon):
        polygons = tuple(material.geoms)
    else:
        return material
    holes = []
    for polygon in polygons:
        for ring in polygon.interiors:
            try:
                hole = Polygon(ring)
            except Exception:
                continue
            if not hole.is_empty and float(hole.area) > 1e-9:
                holes.append(hole)
    if holes:
        restored = restored.difference(unary_union(holes))
    if not restored.is_valid:
        restored = restored.buffer(0)
    return restored



def restored_endcap_relief_delta(material):
    """Return only material added back when fixed EndCap relief is ignored.

    Assembly diagnostics must not run collision tests against the entire
    restored EndCap because normal mating seams then dominate the result.
    The physically interesting diagnostic target is only the material that
    legacy/fixed corner relief removed.  Production CUTTING remains unchanged.
    """
    restored = restore_unrelieved_endcap_material(material)
    if restored is None or getattr(restored, "is_empty", True):
        return restored
    if material is None or getattr(material, "is_empty", True):
        return restored
    delta = restored.difference(material)
    if not delta.is_valid:
        delta = delta.buffer(0)
    return delta

def _segment_triangle_intersection(p0, p1, tri, *, tolerance=1e-7):
    """Moller-Trumbore segment/triangle hit; parallel/coplanar => None."""
    import math

    def sub(a, b):
        return (a[0]-b[0], a[1]-b[1], a[2]-b[2])
    def add(a, b):
        return (a[0]+b[0], a[1]+b[1], a[2]+b[2])
    def mul(a, k):
        return (a[0]*k, a[1]*k, a[2]*k)
    def dot(a, b):
        return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]
    def cross(a, b):
        return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])

    v0, v1, v2 = tri
    direction = sub(p1, p0)
    if dot(direction, direction) <= tolerance * tolerance:
        return None
    edge1 = sub(v1, v0)
    edge2 = sub(v2, v0)
    h = cross(direction, edge2)
    a = dot(edge1, h)
    if abs(a) <= tolerance:
        return None
    f = 1.0 / a
    s = sub(p0, v0)
    u = f * dot(s, h)
    if u < -tolerance or u > 1.0 + tolerance:
        return None
    q = cross(s, edge1)
    v = f * dot(direction, q)
    if v < -tolerance or u + v > 1.0 + tolerance:
        return None
    t = f * dot(edge2, q)
    if t < -tolerance or t > 1.0 + tolerance:
        return None
    return add(p0, mul(direction, t))


def detect_world_mesh_surface_interference(
    source_triangles, target_triangles, *, tolerance=1e-6, _pair_observer=None,
):
    """Detect non-coplanar physical surface crossings in shared world space.

    This is a diagnostic overlay, not yet the production relief solver.  It
    highlights EndCap/Tail physical-solid faces which genuinely cross the Box
    Body physical-solid surface.  Coplanar mating contact is deliberately
    ignored so a correctly seated face is not painted as a collision.
    """
    import numpy as np

    source = tuple(tuple(tuple(map(float, p)) for p in tri) for tri in (source_triangles or ()))
    target = tuple(tuple(tuple(map(float, p)) for p in tri) for tri in (target_triangles or ()))
    if not source or not target:
        return MeshInterferenceDiagnostic((), (), 0, ())

    src = np.asarray(source, dtype=float)
    src_min = src.min(axis=1)
    src_max = src.max(axis=1)
    target_hits = []
    target_face_indices = []
    points = []
    pair_count = 0
    segments = []
    segment_keys = set()
    point_keys = set()

    def record(point):
        key = tuple(round(float(v), 6) for v in point)
        if key not in point_keys:
            point_keys.add(key)
            points.append(tuple(float(v) for v in point))

    for face_index, target_tri in enumerate(target):
        arr = np.asarray(target_tri, dtype=float)
        tmin = arr.min(axis=0) - float(tolerance)
        tmax = arr.max(axis=0) + float(tolerance)
        mask = np.all(src_max + tolerance >= tmin, axis=1) & np.all(src_min - tolerance <= tmax, axis=1)
        candidate_indexes = np.nonzero(mask)[0]
        hit_target = False
        for idx in candidate_indexes:
            source_tri = source[int(idx)]
            pair_points = []
            for a, b in ((target_tri[0], target_tri[1]), (target_tri[1], target_tri[2]), (target_tri[2], target_tri[0])):
                hit = _segment_triangle_intersection(a, b, source_tri, tolerance=tolerance)
                if hit is not None:
                    pair_points.append(hit)
            for a, b in ((source_tri[0], source_tri[1]), (source_tri[1], source_tri[2]), (source_tri[2], source_tri[0])):
                hit = _segment_triangle_intersection(a, b, target_tri, tolerance=tolerance)
                if hit is not None:
                    pair_points.append(hit)
            unique_pair = []
            seen_pair = set()
            for point in pair_points:
                key = tuple(round(float(v), 6) for v in point)
                if key not in seen_pair:
                    seen_pair.add(key)
                    unique_pair.append(tuple(float(v) for v in point))
            # A true non-coplanar triangle/triangle crossing is a segment.
            # One isolated point is only a touch and is not painted as an
            # interference region.
            if len(unique_pair) >= 2:
                best = None
                best_d2 = -1.0
                for i in range(len(unique_pair)):
                    for j in range(i + 1, len(unique_pair)):
                        a, b = unique_pair[i], unique_pair[j]
                        d2 = sum((a[k] - b[k]) ** 2 for k in range(3))
                        if d2 > best_d2:
                            best_d2 = d2
                            best = (a, b)
                if best is not None and best_d2 > tolerance * tolerance:
                    pair_count += 1
                    if _pair_observer is not None:
                        _pair_observer(int(idx), face_index, source_tri, target_tri,
                                       best, tolerance)
                    hit_target = True
                    skey = tuple(sorted((
                        tuple(round(v, 6) for v in best[0]),
                        tuple(round(v, 6) for v in best[1]),
                    )))
                    if skey not in segment_keys:
                        segment_keys.add(skey)
                        segments.append(best)
                    for point in unique_pair:
                        record(point)
        if hit_target:
            target_hits.append(target_tri)
            target_face_indices.append(face_index)

    return MeshInterferenceDiagnostic(
        tuple(target_hits), tuple(points), pair_count, tuple(segments),
        tuple(target_face_indices),
    )




def probe_native_world_mesh_axis_faces(triangles, *, axis, fixed_xyz,
                                      tolerance=1e-7):
    """Read the exact mesh's physical faces on an axis-aligned world line.

    Returned sorted coordinates are surface hits ONLY. A paired set of hits
    is not assumed to be a watertight solid, or a licence to edit the mesh.
    This exact-source diagnostic also works when the Box Body is open.
    """
    import math
    if axis not in (0, 1, 2):
        raise ValueError("NATIVE_WORLD_PROBE_AXIS_INVALID")
    fixed = tuple(float(v) for v in fixed_xyz)
    if len(fixed) != 3 or not all(math.isfinite(v) for v in fixed):
        raise ValueError("NATIVE_WORLD_PROBE_POINT_INVALID")
    mesh = tuple(triangles)
    if not mesh:
        raise ValueError("NATIVE_WORLD_PROBE_MESH_REQUIRED")
    low = min(float(p[axis]) for tri in mesh for p in tri) - 1.
    high = max(float(p[axis]) for tri in mesh for p in tri) + 1.
    start = list(fixed)
    end = list(fixed)
    start[axis] = low
    end[axis] = high
    hits = set()
    for triangle in mesh:
        xyz = _segment_triangle_intersection(
            start, end, triangle, tolerance=tolerance,
        )
        if xyz is not None:
            hits.add(round(float(xyz[axis]), 6))
    return tuple(sorted(hits))


@dataclass(frozen=True)
class NativeD4SurfacePair:
    body_triangle_index: int
    tail_triangle_index: int
    kind: str
    segment: tuple


def _classify_native_d4_pair(body_tri, tail_tri, segment, tolerance):
    """Classify only reported segments, not real mating or enclosed volume."""
    import numpy as np

    def triangle_geometry(triangle):
        points = np.asarray(triangle, dtype=float)
        edges = np.roll(points, -1, axis=0) - points
        normal = np.cross(edges[0], edges[1])
        size = np.linalg.norm(normal)
        if size <= tolerance * max(np.linalg.norm(edges, axis=1)):
            return points, edges, None
        return points, edges, normal / size

    a, ae, an = triangle_geometry(body_tri)
    b, be, bn = triangle_geometry(tail_tri)
    if an is None or bn is None:
        return "DEGENERATE_UNRESOLVED"
    if (max(abs((b - a[0]) @ an)) <= tolerance
            and max(abs((a - b[0]) @ bn)) <= tolerance):
        return "NEAR_COPLANAR_UNRESOLVED"

    midpoint = (np.asarray(segment[0]) + segment[1]) / 2.0

    def containment(points, edges, normal):
        if abs((midpoint - points[0]) @ normal) > tolerance:
            return None
        # Signed in-plane edge distances in mm, with the same existing
        # intersection tolerance (not a second machining clearance).
        d = (np.cross(edges, midpoint - points) @ normal) / np.linalg.norm(edges, axis=1)
        if min(d) < -tolerance:
            return None
        return min(d) > tolerance

    ia = containment(a, ae, an)
    ib = containment(b, be, bn)
    if ia is None or ib is None:
        return "PAIR_CLASSIFICATION_UNRESOLVED"
    if ia and ib:
        return "STRICT_TRIANGLE_INTERIOR"
    if ia:
        return "TAIL_TRIANGLE_EDGE"
    if ib:
        return "BODY_TRIANGLE_EDGE"
    return "BOTH_TRIANGLE_EDGES"


def _native_d4_surface_crossing_records(body, tail):
    rows = []
    def record(i, j, source, target, segment, tolerance):
        rows.append(NativeD4SurfacePair(
            i, j, _classify_native_d4_pair(source, target, segment, tolerance), segment,
        ))
    result = detect_world_mesh_surface_interference(body, tail, _pair_observer=record)
    return result, tuple(rows)


@dataclass(frozen=True)
class NativeD4AssemblyCheck:
    """CHECK-only result for the exact meshes displayed in the native window."""

    body_triangle_count: int
    tail_triangle_count: int
    body_edges_manifold_closed: bool
    crossing_pair_count: int
    crossing_segments: tuple
    crossing_points: tuple
    volume_verdict: str
    crossing_tail_uv_bounds: tuple | None = None
    crossing_world_bounds: tuple | None = None
    crossing_regions: tuple = ()
    crossing_target_face_indices: tuple = ()
    manufacturing_approved: bool = False
    classified_surface_pairs: tuple[NativeD4SurfacePair, ...] = ()
    original_classified_surface_pairs: tuple[NativeD4SurfacePair, ...] | None = None


def inspect_native_d4_assembly_world(
    body_world, placed_world, *, tail_faces=None, source_uv=None,
    openings=None, original_tail_world=None,
):
    """Inspect *the displayed* Body and Ø4 Tail, without remesh or relocation.

    Surface crossing is evidence, not an intersection volume or minimum
    clearance. Coplanar contact is handled by the existing surface checker;
    an open Body cannot support an enclosed-volume verdict.
    """
    body = tuple(body_world)
    tail = tuple(placed_world)
    if not body or not tail:
        raise ValueError("TAIL_D4_ASSEMBLY_NATIVE_MESH_REQUIRED")
    closure = diagnose_world_mesh_triangle_edge_incidence(body)
    crossing, records = _native_d4_surface_crossing_records(body, tail)
    original_records = None
    if original_tail_world:
        _, original_records = _native_d4_surface_crossing_records(body, original_tail_world)
    # Map actual hit Tail triangles back to their ORIGINAL source UV.
    # This is evidence, not material removal or a second fold model.
    uv_bounds = None
    regions = ()
    if tail_faces is not None or source_uv is not None:
        if tail_faces is None or source_uv is None:
            raise ValueError("TAIL_D4_ASSEMBLY_UV_SOURCE_INCOMPLETE")
        faces = tuple(tail_faces)
        uv = tuple(source_uv)
        if len(faces) != len(tail) or not uv:
            raise ValueError("TAIL_D4_ASSEMBLY_UV_SOURCE_MISMATCH")
        all_uv = []
        hits_by_region = {"bottom_left": 0, "bottom_right": 0, "other": 0}
        apexes = {str(item[0]): tuple(item[2]) for item in (openings or ())}
        for index in crossing.target_face_indices:
            coords = tuple(uv[int(i) % len(uv)] for i in faces[index])
            all_uv.extend(coords)
            region = "other"
            for name, apex in apexes.items():
                if name in hits_by_region and all(
                    abs(float(p[0]) - float(apex[0])) <= 26.
                    and abs(float(p[1]) - float(apex[1])) <= 26.
                    for p in coords
                ):
                    region = name
                    break
            hits_by_region[region] += 1
        if all_uv:
            uv_bounds = tuple(
                (min(float(p[k]) for p in all_uv),
                 max(float(p[k]) for p in all_uv))
                for k in (0, 1)
            )
        regions = tuple(hits_by_region.items())
    world_bounds = None
    if crossing.intersection_points:
        world_bounds = tuple(
            (min(p[k] for p in crossing.intersection_points),
             max(p[k] for p in crossing.intersection_points))
            for k in range(3)
        )
    return NativeD4AssemblyCheck(
        body_triangle_count=len(body),
        tail_triangle_count=len(tail),
        body_edges_manifold_closed=closure.edges_manifold_closed,
        crossing_pair_count=crossing.pair_count,
        crossing_segments=crossing.intersection_segments,
        crossing_points=crossing.intersection_points,
        crossing_tail_uv_bounds=uv_bounds,
        crossing_world_bounds=world_bounds,
        crossing_regions=regions,
        crossing_target_face_indices=crossing.target_face_indices,
        classified_surface_pairs=records,
        original_classified_surface_pairs=original_records,
        volume_verdict=(
            "VOLUME_INTERFERENCE_UNVERIFIABLE_BODY_OPEN"
            if not closure.edges_manifold_closed
            else "VOLUME_INTERFERENCE_NOT_ESTABLISHED_BY_SURFACE_CROSSINGS"
        ),
    )


@dataclass(frozen=True)
class MeshTriangleEdgeIncidenceDiagnostic:
    """Physical 3D triangle shell edge evidence, CHECK-only, never a solid proof."""

    triangle_count: int
    boundary_edge_count: int
    nonmanifold_edge_count: int
    degenerate_triangle_count: int
    boundary_edge_examples_xyz: tuple = ()
    geometry_model: str = "WORLD_TRUE_T_TRIANGLE_EDGE_INCIDENCE_CHECK"
    manufacturing_status: str = "TRUE_T_MESH_TOPOLOGY_UNCERTIFIED"
    nonmanifold_vertex_count: int = 0
    nonmanifold_vertex_examples_xyz: tuple = ()

    @property
    def edges_manifold_closed(self) -> bool:
        # Edge pairing is necessary but insufficient: two closed shells
        # touching at ONE vertex can still have every edge used twice.
        # A valid local 2-manifold vertex link must be one closed cycle.
        # Even this is not a full self-intersection-free solid certificate.
        return (
            self.triangle_count > 0
            and not self.boundary_edge_count
            and not self.nonmanifold_edge_count
            and not self.nonmanifold_vertex_count
            and not self.degenerate_triangle_count
        )


def diagnose_world_mesh_triangle_edge_incidence(triangles, *, tolerance=None):
    """Report real physical missing/nonmanifold edges of the SAME 3D shell.

    Reuse the numerical point-key contract of the existing strict parity
    closure checker. Never repair via convex hull, welding tolerance,
    fictitious triangles, or silent snapping: this is diagnostic evidence
    for the one source-owned CHECK mesh, not a manufacturing correction.
    """
    from collections import Counter
    import numpy as np

    if tolerance is None:
        from .contracts import PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES
        tolerance = PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES.boundary_separation_tolerance
    tol = float(tolerance)
    if not np.isfinite(tol) or tol <= 0:
        raise ValueError("true-T mesh edge numerical tolerance must be positive and finite")
    try:
        mesh = np.asarray(tuple(triangles if triangles is not None else ()), dtype=float)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("true-T edge witness needs actual finite 3D triangles") from None
    if mesh.ndim != 3 or mesh.shape[1:] != (3, 3) or not np.isfinite(mesh).all():
        raise ValueError("true-T edge witness needs actual finite 3D triangles")

    from collections import defaultdict

    counts = Counter()
    representatives = {}
    vertex_links = defaultdict(list)
    vertex_positions = {}
    degenerate = 0
    # Batch the elementwise cross products, keeping the original point
    # keys, duplicate-key short circuit, scalar norm, and tolerance test.
    # No mesh coordinates, adjacency, representatives, or gates change.
    key_rows = [
        [tuple(int(round(float(c) / tol)) for c in p) for p in tri]
        for tri in mesh
    ]
    valid_indices = [i for i, keys in enumerate(key_rows) if len(set(keys)) == 3]
    valid_mesh = mesh[valid_indices]
    cross_rows = iter(np.cross(
        valid_mesh[:, 1] - valid_mesh[:, 0],
        valid_mesh[:, 2] - valid_mesh[:, 0],
    ))
    for tri, keys in zip(mesh, key_rows):
        if len(set(keys)) != 3 or np.linalg.norm(next(cross_rows)) <= tol * tol:
            degenerate += 1
            continue
        for i in range(3):
            j = (i + 1) % 3
            key = tuple(sorted((keys[i], keys[j])))
            counts[key] += 1
            if key not in representatives:
                representatives[key] = (
                    tuple(float(c) for c in tri[i]),
                    tuple(float(c) for c in tri[j]),
                )
            # A triangle contributes the opposite-neighbor edge to each
            # source vertex's local triangulated surface link.
            vertex_links[keys[i]].append((keys[j], keys[(i + 2) % 3]))
            vertex_positions.setdefault(keys[i], tuple(float(c) for c in tri[i]))

    def one_closed_vertex_fan(links):
        if len(links) < 3:
            return False
        neighbors = defaultdict(set)
        link_edges = set()
        for a, b in links:
            pair = tuple(sorted((a, b)))
            if a == b or pair in link_edges:
                return False
            link_edges.add(pair)
            neighbors[a].add(b)
            neighbors[b].add(a)
        # A single 2-manifold vertex has exactly one connected degree-two
        # cycle, not several fans that just happen to share its origin.
        if len(neighbors) < 3 or any(len(row) != 2 for row in neighbors.values()):
            return False
        visited = set()
        pending = [next(iter(neighbors))]
        while pending:
            node = pending.pop()
            if node in visited:
                continue
            visited.add(node)
            pending.extend(neighbors[node] - visited)
        return len(visited) == len(neighbors) and len(link_edges) == len(neighbors)

    invalid_vertices = tuple(
        key for key, links in vertex_links.items()
        if not one_closed_vertex_fan(links)
    )
    boundary = tuple(key for key, count in counts.items() if count == 1)
    nonmanifold = sum(count > 2 for count in counts.values())
    return MeshTriangleEdgeIncidenceDiagnostic(
        triangle_count=len(mesh),
        boundary_edge_count=len(boundary),
        nonmanifold_edge_count=nonmanifold,
        degenerate_triangle_count=degenerate,
        boundary_edge_examples_xyz=tuple(
            representatives[key] for key in boundary[:8]
        ),
        nonmanifold_vertex_count=len(invalid_vertices),
        nonmanifold_vertex_examples_xyz=tuple(
            vertex_positions[key] for key in invalid_vertices[:8]
        ),
    )


@dataclass(frozen=True)
class MeshSurfaceSelfIntersectionDiagnostic:
    """Observed forbidden self-crossings of one *source* 3D shell, CHECK only.

    Zero detected pairs is necessary, not a globally certified watertight
    Boolean solid. An exhausted numerical work budget is explicitly UNKNOWN.
    """

    tested_nonadjacent_pairs: int
    crossing_pair_count: int
    coplanar_overlap_pair_count: int
    numerical_budget_exhausted: bool
    first_source_triangle_pair: tuple[int, int] | None = None
    geometry_model: str = "WORLD_TRUE_T_SELF_SURFACE_INTERSECTION_CHECK"
    manufacturing_status: str = "TRUE_T_SELF_INTERSECTION_UNCERTIFIED"

    @property
    def permits_strict_volume_sampling(self) -> bool:
        return (
            not self.numerical_budget_exhausted
            and self.crossing_pair_count == 0
            and self.coplanar_overlap_pair_count == 0
        )


def diagnose_world_mesh_self_intersections(
    triangles, *, tolerance=None, max_nonadjacent_pairs=12000,
):
    """Find genuine non-neighbor triangle intersections in an actual T shell.

    Bounds cull non-overlapping 3D triangle pairs. Faces sharing a complete
    source edge are normal triangulation neighbors and are skipped; a pair
    sharing zero/one vertices is checked for a nonzero crossing segment or
    positive-area coplanar overlap. One-point contacts are not invented into
    penetration. All comparisons use Engine NUMERICAL tolerance, not a
    factory gap. Work exhaustion fails closed rather than claiming no hit.

    This is a finite triangle-surface check. It is not a general-purpose
    exact mesh Boolean, proof of global contact, or manufacturing approval.
    """
    import numpy as np

    if tolerance is None:
        from .contracts import PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES
        tolerance = PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES.boundary_separation_tolerance
    tol = float(tolerance)
    if not np.isfinite(tol) or tol <= 0:
        raise ValueError("true-T self-intersection tolerance must be finite and positive")
    if isinstance(max_nonadjacent_pairs, bool) or not isinstance(max_nonadjacent_pairs, int) or max_nonadjacent_pairs < 1:
        raise ValueError("true-T self-intersection work budget must be positive")
    try:
        mesh = np.asarray(tuple(triangles if triangles is not None else ()), dtype=float)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("true-T self-intersection needs finite triangles") from None
    if mesh.ndim != 3 or mesh.shape[1:] != (3, 3) or not np.isfinite(mesh).all():
        raise ValueError("true-T self-intersection needs finite triangles")

    mins = mesh.min(axis=1)
    maxs = mesh.max(axis=1)
    cross = np.cross(mesh[:, 1] - mesh[:, 0], mesh[:, 2] - mesh[:, 0])
    magnitude = np.linalg.norm(cross, axis=1)
    if np.any(magnitude <= tol * tol):
        return MeshSurfaceSelfIntersectionDiagnostic(0, 0, 0, True)
    unit = cross / magnitude[:, None]
    lengths = np.maximum.reduce((
        np.linalg.norm(mesh[:, 1] - mesh[:, 0], axis=1),
        np.linalg.norm(mesh[:, 2] - mesh[:, 1], axis=1),
        np.linalg.norm(mesh[:, 0] - mesh[:, 2], axis=1),
    ))
    keys = [
        frozenset(tuple(int(round(float(v) / tol)) for v in p) for p in tri)
        for tri in mesh
    ]
    checked = 0

    def result(crossed=0, coplanar=0, exhausted=False, pair=None):
        return MeshSurfaceSelfIntersectionDiagnostic(
            checked, crossed, coplanar, exhausted, pair,
        )

    # The broad-phase is vectorized, but each real pair keeps its own
    # physical triangle provenance; no surrogate convex hull is created.
    for i in range(len(mesh)):
        mask = np.all(maxs[i + 1:] + tol >= mins[i], axis=1) & np.all(
            mins[i + 1:] - tol <= maxs[i], axis=1,
        )
        for j0 in np.flatnonzero(mask):
            j = i + 1 + int(j0)
            # Exactly two shared endpoints make a real triangulation
            # hinge; identical three-vertex triangles instead duplicate a
            # physical face and MUST be tested as coplanar overlap.
            if len(keys[i].intersection(keys[j])) == 2:
                continue
            if checked >= max_nonadjacent_pairs:
                return result(exhausted=True)
            checked += 1
            a, b = mesh[i], mesh[j]
            parallel = abs(float(np.dot(unit[i], unit[j]))) >= 1.0 - 1e-10
            if parallel:
                # Parallel but distinct physical layers must not be treated
                # as coplanar self-intersections.
                plane_dist = np.abs((b - a[0]) @ unit[i])
                if np.any(plane_dist > tol):
                    continue
                from shapely.geometry import Polygon
                axes = [axis for axis in range(3) if axis != int(np.argmax(np.abs(unit[i])))]
                pa = Polygon(a[:, axes])
                pb = Polygon(b[:, axes])
                if pa.intersection(pb).area > tol * max(float(lengths[i]), float(lengths[j])):
                    return result(coplanar=1, pair=(i, j))
                continue

            hits = []
            for source, target in ((a, b), (b, a)):
                for k in range(3):
                    hit = _segment_triangle_intersection(
                        source[k], source[(k + 1) % 3], target, tolerance=tol,
                    )
                    if hit is None:
                        continue
                    p = np.asarray(hit, dtype=float)
                    if all(np.linalg.norm(p - existing) > tol for existing in hits):
                        hits.append(p)
            # A genuine noncoplanar triangle crossing occupies a positive
            # line segment. A single common endpoint is not evidence of it.
            if len(hits) >= 2 and any(
                np.linalg.norm(p - q) > 4 * tol
                for ix, p in enumerate(hits) for q in hits[ix + 1:]
            ):
                return result(crossed=1, pair=(i, j))
    return result()


@dataclass(frozen=True)
class MeshEnclosedVolumeDiagnostic:
    """Conservative true-3D interior-overlap witness, not a clearance certificate.

    Surface-crossing detectors miss both nested closed solids AND coincident
    coplanar shells. A positive STRICT interior point proves real 3D shared
    volume; a negative finite sample is NOT a no-penetration certification.
    The historical attribute names remain for callers' compatibility.
    """

    meshes_closed: bool
    sample_count: int
    strictly_inside_points: tuple[tuple[float, float, float], ...]
    geometry_model: str = "CLOSED_MESH_STRICT_CONTAINMENT_SAMPLE_UNCERTIFIED"

    @property
    def has_enclosed_overlap(self) -> bool:
        return bool(self.strictly_inside_points)



def _convex_closed_mesh_overlap_candidate(first_mesh, second_mesh, *, tolerance):
    """Derive a *candidate* common interior from real 3D closed-mesh planes.

    Each genuine triangle plane must support ALL vertices of its own mesh
    on one side. Only then is that component convex for this limited proof.
    For two convex meshes, all intersections of triples of face planes
    determine their closed polyhedral intersection. A full-dimensional
    intersection has a strictly interior vertex barycentre. The caller
    MUST still validate this candidate with independent strict 3D ray
    parity against BOTH original physical meshes; a bounding box, hull
    approximation, candidate, or boundary-only contact proves nothing.

    Non-convex, near-degenerate and overly complex solids return UNKNOWN
    here and continue using the existing source-mesh witness checks.
    Budget limits are numerical-work limits, NOT acceptable factory gaps.
    """
    from itertools import combinations
    import numpy as np

    tol = float(tolerance)
    max_planes = 24

    def supporting_planes(mesh):
        points = mesh.reshape(-1, 3)
        rows = []
        for tri in mesh:
            p, q, r = tri
            normal = np.cross(q - p, r - p)
            magnitude = float(np.linalg.norm(normal))
            if not np.isfinite(magnitude) or magnitude <= tol * tol:
                return None
            normal /= magnitude
            offset = float(np.dot(normal, p))
            signed = points @ normal - offset
            high, low = float(signed.max()), float(signed.min())
            # A triangle cutting THROUGH the mesh's own vertices cannot
            # serve as a supporting face of a convex *closed* volume.
            if low < -tol and high > tol:
                return None
            if -tol <= low and high <= tol:
                return None
            # Determine outward-facing normals from actual source material,
            # independent of imported triangle winding.
            if high > tol:
                normal = -normal
                offset = -offset
            if np.any(points @ normal - offset > tol):
                return None
            if not any(
                float(np.linalg.norm(normal - prior_normal)) <= 1e-10
                and abs(offset - prior_offset) <= tol
                for prior_normal, prior_offset in rows
            ):
                rows.append((normal, offset))
                if len(rows) > max_planes:
                    return None
        return rows if len(rows) >= 4 else None

    first_planes = supporting_planes(first_mesh)
    second_planes = supporting_planes(second_mesh)
    if first_planes is None or second_planes is None:
        return None
    rows = first_planes + second_planes
    if len(rows) > max_planes:
        return None
    normals = np.stack([row[0] for row in rows], axis=0)
    offsets = np.asarray([row[1] for row in rows], dtype=float)
    lower = np.maximum(
        first_mesh.min(axis=(0, 1)), second_mesh.min(axis=(0, 1))
    )
    upper = np.minimum(
        first_mesh.max(axis=(0, 1)), second_mesh.max(axis=(0, 1))
    )
    if np.any(upper - lower <= 2 * tol):
        return None

    feasible_vertices = []
    # A physical full-dimensional polyhedral intersection has vertices
    # defined by three independent actual supporting planes. Enumerate
    # these, not any guessed sampling grid or synthetic mating surface.
    for ids in combinations(range(len(rows)), 3):
        mat = normals[list(ids)]
        if abs(float(np.linalg.det(mat))) <= 1e-10:
            continue
        try:
            candidate = np.linalg.solve(mat, offsets[list(ids)])
        except np.linalg.LinAlgError:
            continue
        if not np.isfinite(candidate).all():
            continue
        if np.any(candidate < lower - tol) or np.any(candidate > upper + tol):
            continue
        if np.all(normals @ candidate - offsets <= tol):
            feasible_vertices.append(candidate)
    if len(feasible_vertices) < 4:
        return None
    vertices = np.stack(feasible_vertices, axis=0)
    centre = vertices.mean(axis=0)
    # A surface-only contact polygon / common edge has zero volume. Check
    # the 3D affine rank rather than treating an overlapping 2D face as
    # a forbidden volume intersection.
    singular = np.linalg.svd(vertices - centre, compute_uv=False)
    if len(singular) != 3 or singular[-1] <= tol:
        return None
    if not np.isfinite(centre).all():
        return None
    return tuple(float(value) for value in centre)


def detect_world_mesh_enclosed_volume_witness(
    source_triangles, target_triangles, *, tolerance=None,
):
    """Find proven positive overlap of already-meshed closed T-thick solids.

    Requires finite, nondegenerate, edge- and vertex-manifold closed triangles,
    and no detected forbidden non-neighbor source-surface self-crossing.
    Original two-direction checks see nested solids when a *surface* point
    lies strictly inside the other. For coincident coplanar shells ALL source
    surface vertices and face centroids lie ON the other shell and that
    sampling alone returns false: also sample independent shared interior
    candidates within the intersection of the two real mesh AABBs and
    require strict parity *inside both solids*. Touching faces have no 3D
    AABB interior, so contact alone cannot be treated as positive overlap.

    Ambiguous boundary/ray hits never become positive evidence. For closed,
    genuinely convex polyhedral meshes, a final exact supporting-plane
    intersection candidate can expose thin shared regions missed by ALL
    finite surface and AABB samples; it must also pass strict parity inside
    both actual meshes. General nonconvex meshes remain finite-sample
    diagnostics, NOT complete collision-free proof or factory fit acceptance.
    """
    import numpy as np

    if tolerance is None:
        from .contracts import PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES
        tolerance = PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES.boundary_separation_tolerance
    tol = float(tolerance)
    if not np.isfinite(tol) or tol <= 0:
        raise ValueError("mesh containment numerical tolerance must be finite and positive")

    def prepared(rows):
        try:
            mesh = np.asarray(tuple(rows if rows is not None else ()), dtype=float)
        except (TypeError, ValueError, OverflowError):
            return None
        if mesh.ndim != 3 or mesh.shape[1:] != (3, 3) or not np.isfinite(mesh).all():
            return None
        # Use the SAME physical edge + vertex manifold test as source
        # topology diagnostics. Two edge-closed shells pinched at a vertex
        # are NOT one closed solid with reliable strict interior parity.
        topology = diagnose_world_mesh_triangle_edge_incidence(
            mesh, tolerance=tol,
        )
        if not topology.edges_manifold_closed:
            return None
        # Pairwise edge/vertex closure does not rule out two individually
        # closed source shells occupying each other's interior. An actual
        # non-neighbor surface crossing or unresolved search is UNKNOWN for
        # strict volume parity; never accept it as a closed physical part.
        own_surface = diagnose_world_mesh_self_intersections(
            mesh, tolerance=tol,
        )
        if not own_surface.permits_strict_volume_sampling:
            return None
        return mesh

    src = prepared(source_triangles)
    dst = prepared(target_triangles)
    if src is None or dst is None:
        return MeshEnclosedVolumeDiagnostic(False, 0, ())

    directions = np.asarray((
        (1.0, .373, .619),
        (.227, 1.0, .461),
        (.583, .291, 1.0),
    ))
    unit = directions / np.linalg.norm(directions, axis=1)[:, None]

    def is_strictly_inside(point, mesh):
        # Consistent odd parity along at least two independent rays. A point
        # on a face or an edge-aligned hit is numerically indeterminate.
        v0 = mesh[:, 0, :]
        e1 = mesh[:, 1, :] - v0
        e2 = mesh[:, 2, :] - v0
        votes = []
        for ray in unit:
            pvec = np.cross(ray, e2)
            det = np.einsum("ij,ij->i", e1, pvec)
            valid = np.abs(det) > 1e-12
            inv = np.zeros_like(det)
            inv[valid] = 1.0 / det[valid]
            tv = point - v0
            u = np.einsum("ij,ij->i", tv, pvec) * inv
            qvec = np.cross(tv, e1)
            v = qvec @ ray * inv
            t = np.einsum("ij,ij->i", e2, qvec) * inv
            inside_face = valid & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9)
            if np.any(inside_face & (np.abs(t) <= tol)):
                continue
            forward = inside_face & (t > tol)
            if np.any(forward & ((u <= 1e-9) | (v <= 1e-9) | (u + v >= 1 - 1e-9))):
                continue
            distances = sorted(float(value) for value in t[forward])
            unique = []
            for distance in distances:
                if not unique or distance - unique[-1] > max(tol, abs(distance) * 1e-9):
                    unique.append(distance)
            votes.append(bool(len(unique) % 2))
        return len(votes) >= 2 and all(votes)

    points_checked = 0
    def check_samples(candidate, enclosure):
        nonlocal points_checked
        lower = enclosure.min(axis=(0, 1)) + tol
        upper = enclosure.max(axis=(0, 1)) - tol
        # vertices plus face-centres: a nested small shell may have its
        # vertices strictly inside even when no surfaces intersect.
        pts = np.vstack((candidate.reshape(-1, 3), candidate.mean(axis=1)))
        viable = pts[np.all((pts > lower) & (pts < upper), axis=1)]
        if len(viable) == 0:
            return None
        # Fixed diagnostic work cap, not a factory length/clearance value.
        ids = np.linspace(0, len(viable) - 1, min(48, len(viable)), dtype=int)
        seen = set()
        for i in ids:
            p = viable[i]
            key = tuple(float(v) for v in p)
            if key in seen:
                continue
            seen.add(key)
            points_checked += 1
            if is_strictly_inside(p, enclosure):
                return key
        return None

    # Both shells must be checked; one may be completely enclosed by the
    # other and the surface-segment detector would report zero crossings.
    for a, b in ((src, dst), (dst, src)):
        witness = check_samples(a, b)
        if witness is not None:
            return MeshEnclosedVolumeDiagnostic(True, points_checked, (witness,))

    # #3317 TRUE-T: coincident / matched coplanar shells have no source
    # *surface* point strictly inside the other. Their SHARED INTERIOR,
    # however, is real physical volume interference. Derive deterministic
    # candidates solely from the two existing world 3D closed meshes.
    # The AABB intersection is a permissive search *domain*, not proof:
    # each candidate MUST be strictly inside BOTH triangle meshes.
    # No threshold here is a permitted factory gap or kerf allowance.
    lower = np.maximum(src.min(axis=(0, 1)), dst.min(axis=(0, 1))) + tol
    upper = np.minimum(src.max(axis=(0, 1)), dst.max(axis=(0, 1))) - tol
    if np.all(lower < upper):
        extent = upper - lower
        # Centre first catches exactly coincident solids; the eight
        # octants discover positive regions displaced from the AABB centre.
        # Finite fixed sample budget (nine), never a no-overlap certificate.
        fractions = ((.5, .5, .5),) + tuple(
            (x, y, z)
            for x in (.25, .75)
            for y in (.25, .75)
            for z in (.25, .75)
        )
        for frac in fractions:
            point = lower + extent * np.asarray(frac)
            points_checked += 1
            if is_strictly_inside(point, src) and is_strictly_inside(point, dst):
                witness = tuple(float(v) for v in point)
                return MeshEnclosedVolumeDiagnostic(
                    True, points_checked, (witness,),
                )

    # Positive common-volume witness for simple CLOSED CONVEX true-T
    # polyhedra with a narrow overlap missed by all nine AABB candidates.
    # The plane intersection is ONLY a candidate: ray parity against
    # BOTH original world meshes remains mandatory. For arbitrary curved
    # non-convex V folds no convex assumption is made, and a negative
    # answer stays an uncertified finite diagnostic.
    candidate = _convex_closed_mesh_overlap_candidate(
        src, dst, tolerance=tol,
    )
    if candidate is not None:
        points_checked += 1
        if is_strictly_inside(np.asarray(candidate), src) and is_strictly_inside(
            np.asarray(candidate), dst
        ):
            return MeshEnclosedVolumeDiagnostic(
                True, points_checked, (candidate,),
            )
    return MeshEnclosedVolumeDiagnostic(True, points_checked, ())



@dataclass(frozen=True)
class FoldedTriangleMap:
    """One folded triangle with its authoritative flat-pattern UV coordinates."""

    flat: tuple[tuple[float, float], tuple[float, float], tuple[float, float]]
    local: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]


@dataclass(frozen=True)
class MappedSkinTriangle:
    """One physical sheet skin triangle retaining the flat-pattern UV mapping."""

    flat: tuple[tuple[float, float], tuple[float, float], tuple[float, float]]
    world: tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]
    side: int


@reuse_local_mesh
def folded_mesh_with_flat_uv_from_polygon(
    material,
    x_profile,
    y_profile,
    *,
    fold_exemptions=(),
    fold_guides=(),
    fold_tip_continuity=(),
    exact_material=False,
):
    """Fold material exactly like :func:`folded_mesh_from_polygon`, preserving 2D UV.

    The fold transform is piecewise affine inside each triangulated cell.  Keeping
    the original flat vertices makes later barycentric world->flat backprojection
    exact for the sharp-bend model instead of reconstructing coordinates from
    display-space bounds.
    """
    from shapely.geometry import box
    from shapely.ops import triangulate

    xb, xf = _profile_geometry(x_profile)
    yb, yf = _profile_geometry(y_profile)
    tip_kwargs = (
        {"fold_tip_continuity": fold_tip_continuity}
        if fold_tip_continuity else {}
    )
    x_mapper = _prepare_profile_mapper(
        x_profile,axis="x",fold_guides=fold_guides,
        geometry=(xb,xf),**tip_kwargs,
    )
    y_mapper = _prepare_profile_mapper(
        y_profile,axis="y",fold_guides=fold_guides,
        geometry=(yb,yf),**tip_kwargs,
    )
    total_x, total_y = float(xb[-1]), float(yb[-1])
    # Physical hole projection needs the actual CUTTING contour, not the
    # legacy display simplification. Opt in; other callers stay unchanged.
    display_material = material if exact_material else material.simplify(0.05, preserve_topology=True)
    if exact_material:
        try:
            from shapely import constrained_delaunay_triangles
        except ImportError as exc:
            raise ValueError("WHD_EXACT_MATERIAL_TRIANGULATION_UNAVAILABLE") from exc
    clipped_material = display_material.intersection(box(0.0, 0.0, total_x, total_y))
    mapped_triangles = []

    def polygon_parts(geom):
        if geom.is_empty:
            return []
        if getattr(geom, "geom_type", "") == "Polygon":
            return [geom] if geom.area > 1e-9 else []
        return [
            g for g in getattr(geom, "geoms", ())
            if getattr(g, "geom_type", "") == "Polygon" and g.area > 1e-9
        ]

    x_cuts = set(float(v) for v in xb)
    y_cuts = set(float(v) for v in yb)
    for guide in tuple(fold_guides or ()):
        if str(getattr(guide, "axis", "")) == "y":
            for value in (float(guide.span_start), float(guide.span_end)):
                if 0.0 < value < total_x:
                    x_cuts.add(value)
        elif str(getattr(guide, "axis", "")) == "x":
            for value in (float(guide.span_start), float(guide.span_end)):
                if 0.0 < value < total_y:
                    y_cuts.add(value)
    # Mirror the existing folded_mesh_from_polygon finite-tip
    # tessellation EXACTLY. This only subdivides connected V stock; it
    # neither extends nor edits the operator's real source BEND.
    for axis, station, outer_min, outer_max in tuple(fold_tip_continuity or ()):
        dest = x_cuts if str(axis) == "y" else y_cuts
        matched = [guide for guide in tuple(fold_guides or ())
                   if str(guide.axis) == str(axis)
                   and abs(float(guide.position)-float(station))<=1e-6]
        if len(matched)!=1:
            raise ValueError("WHD_FOLD_TIP_TESSELLATION_BEND_MISSING")
        for start,stop in (
            (float(outer_min),float(matched[0].span_start)),
            (float(matched[0].span_end),float(outer_max)),
        ):
            for step in range(1,8):
                point=start+(stop-start)*step/8.
                if 0.<point<(total_x if str(axis)=="y" else total_y):
                    dest.add(point)
    x_cuts = sorted(x_cuts)
    y_cuts = sorted(y_cuts)

    for xi in range(len(x_cuts) - 1):
        for yi in range(len(y_cuts) - 1):
            cell = box(x_cuts[xi], y_cuts[yi], x_cuts[xi + 1], y_cuts[yi + 1])
            clipped = clipped_material.intersection(cell)
            if clipped.is_empty:
                continue
            regions = [(piece, frozenset()) for piece in polygon_parts(clipped)]
            for axis, exemption in tuple(fold_exemptions or ()):
                next_regions = []
                for geom, flags in regions:
                    inside = geom.intersection(exemption)
                    outside = geom.difference(exemption)
                    next_regions.extend((g, flags | {str(axis)}) for g in polygon_parts(inside))
                    next_regions.extend((g, flags) for g in polygon_parts(outside))
                regions = next_regions

            for piece, flags in regions:
                if exact_material:
                    triangles = tuple(constrained_delaunay_triangles(piece).geoms)
                    if (not triangles or any(not piece.covers(tri) for tri in triangles)
                            or abs(sum(tri.area for tri in triangles)-piece.area)>max(1e-6,piece.area*1e-10)):
                        raise ValueError("WHD_EXACT_MATERIAL_TRIANGULATION_INCOMPLETE")
                else:
                    triangles = triangulate(piece)
                for tri in triangles:
                    if not piece.covers(tri):
                        continue
                    flat = tuple(
                        (float(x), float(y))
                        for x, y in list(tri.exterior.coords)[:3]
                    )
                    local = []
                    for x, y in flat:
                        if "x" in flags:
                            ux, zx = _profile_flat_map(x, xb, profile=x_profile)
                        elif fold_guides:
                            ux, zx = x_mapper(x, y)
                        else:
                            ux, zx = _profile_map(x, xb, xf)

                        if "y" in flags:
                            uy, zy = _profile_flat_map(y, yb, profile=y_profile)
                        elif fold_guides:
                            uy, zy = y_mapper(y, x)
                        else:
                            uy, zy = _profile_map(y, yb, yf)
                        local.append((float(ux), float(uy), float(zx + zy)))
                    mapped_triangles.append(FoldedTriangleMap(flat=flat, local=tuple(local)))
    return tuple(mapped_triangles)


def _triangle_unit_normal(triangle):
    import math

    a, b, c = triangle
    u = tuple(float(b[i]) - float(a[i]) for i in range(3))
    v = tuple(float(c[i]) - float(a[i]) for i in range(3))
    n = (
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    )
    mag = math.sqrt(sum(value * value for value in n))
    if mag <= 1e-12:
        return None
    return tuple(value / mag for value in n)


def world_skin_with_flat_uv(
    mapped_triangles, placement, dimensions, *, offset=(0.0, 0.0, 0.0), sheet_thickness=0.0
):
    """Place UV-aware mapped triangles for non-EndCap parts and build both skins."""
    half = max(0.0, float(sheet_thickness or 0.0)) / 2.0
    mapped_all = tuple(mapped_triangles or ())
    if not mapped_all:
        return tuple()
    placed_all = place_assembly_triangles(
        tuple(mapped.local for mapped in mapped_all), placement, dimensions, offset
    )
    out = []
    for mapped, world_mid in zip(mapped_all, placed_all):
        normal = _triangle_unit_normal(world_mid)
        if normal is None:
            continue
        for side in (-1, 1):
            delta = tuple(float(side) * half * value for value in normal)
            world = tuple(
                tuple(float(point[i]) + delta[i] for i in range(3))
                for point in world_mid
            )
            out.append(MappedSkinTriangle(flat=mapped.flat, world=world, side=side))
    return tuple(out)



def _mating_vec_sub(a, b):
    return tuple(float(a[i]) - float(b[i]) for i in range(3))


def _mating_vec_add(a, b):
    return tuple(float(a[i]) + float(b[i]) for i in range(3))


def _mating_vec_scale(v, k):
    return tuple(float(v[i]) * float(k) for i in range(3))


def _mating_dot(a, b):
    return sum(float(a[i]) * float(b[i]) for i in range(3))


def _mating_cross(a, b):
    return (
        float(a[1]) * float(b[2]) - float(a[2]) * float(b[1]),
        float(a[2]) * float(b[0]) - float(a[0]) * float(b[2]),
        float(a[0]) * float(b[1]) - float(a[1]) * float(b[0]),
    )


def _mating_normalize(v):
    import math

    mag = math.sqrt(sum(float(value) * float(value) for value in v))
    if mag <= 1e-12:
        raise ValueError("physical mating-region direction is degenerate")
    return tuple(float(value) / mag for value in v)


def _physical_face_plane_section_polygon(
    triangles,
    *,
    plane_point,
    plane_normal,
    numerical_tolerance=None,
):
    """Section a true-solid surface on one semantic plane into one bounded face.

    The plane itself comes from owner semantics plus authoritative placement.
    This helper only performs numerical surface/plane sectioning; its tolerance
    comes from the canonical T1 assembly-geometry owner and is not a product clearance.
    """
    from shapely.geometry import LineString
    from shapely.ops import polygonize, unary_union

    if numerical_tolerance is None:
        from .contracts import PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES
        numerical_tolerance = (
            PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES.boundary_separation_tolerance
        )
    tol = max(float(numerical_tolerance), 1e-12)
    origin = tuple(float(v) for v in plane_point)
    normal = _mating_normalize(plane_normal)
    segments = []

    def signed_distance(point):
        return _mating_dot(_mating_vec_sub(point, origin), normal)

    def close(a, b):
        return all(abs(float(a[i]) - float(b[i])) <= tol for i in range(3))

    for raw in tuple(triangles or ()):
        tri = tuple(tuple(float(v) for v in p) for p in raw[:3])
        if len(tri) != 3:
            continue
        distances = tuple(signed_distance(p) for p in tri)
        if all(abs(value) <= tol for value in distances):
            segments.extend(((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])))
            continue

        intersections = []
        for index in range(3):
            a = tri[index]
            b = tri[(index + 1) % 3]
            da = distances[index]
            db = distances[(index + 1) % 3]
            if abs(da) <= tol and abs(db) <= tol:
                segments.append((a, b))
                continue
            if abs(da) <= tol:
                intersections.append(a)
            if abs(db) <= tol:
                intersections.append(b)
            if da * db < 0.0:
                ratio = da / (da - db)
                intersections.append(tuple(
                    float(a[i]) + ratio * (float(b[i]) - float(a[i]))
                    for i in range(3)
                ))

        unique = []
        for point in intersections:
            if not any(close(point, seen) for seen in unique):
                unique.append(point)
        if len(unique) == 2 and not close(unique[0], unique[1]):
            segments.append((unique[0], unique[1]))

    nonzero = [
        pair for pair in segments
        if not close(pair[0], pair[1])
    ]
    if not nonzero:
        raise ValueError("semantic mating plane does not section the true-thickness solid")

    axis_u = _mating_normalize(_mating_vec_sub(nonzero[0][1], nonzero[0][0]))
    axis_v = _mating_normalize(_mating_cross(normal, axis_u))

    def project(point):
        delta = _mating_vec_sub(point, origin)
        return (_mating_dot(delta, axis_u), _mating_dot(delta, axis_v))

    lines = [LineString((project(a), project(b))) for a, b in nonzero]
    polygons = tuple(polygonize(unary_union(lines)))
    if not polygons:
        raise ValueError("semantic mating plane section did not produce a bounded physical face")

    face = unary_union(polygons)
    if str(getattr(face, "geom_type", "")) != "Polygon":
        raise ValueError(
            "semantic mating region must resolve to exactly one connected physical face"
        )
    if float(getattr(face, "area", 0.0)) <= tol * tol:
        raise ValueError("semantic mating region physical face has zero area")

    coords = tuple(face.exterior.coords)
    world = []
    for x, y in coords[:-1]:
        point = _mating_vec_add(
            origin,
            _mating_vec_add(
                _mating_vec_scale(axis_u, float(x)),
                _mating_vec_scale(axis_v, float(y)),
            ),
        )
        world.append(tuple(float(v) for v in point))
    if len(world) < 3:
        raise ValueError("semantic mating region polygon is degenerate")
    return tuple(world)


def resolve_physical_mating_region(
    *,
    part_id,
    semantic,
    render_data,
    x_profile,
    y_profile,
    placement,
    dimensions,
    offset=(0.0, 0.0, 0.0),
    sheet_thickness,
):
    """Resolve an owner-published semantic region to its actual world physical face.

    T0 deliberately supports the first required neutral case: a longitudinal-Y
    terminal boundary wall such as Inner Door Frame LOWER_TERMINAL_FACE.  The
    face is sectioned from the real true-thickness solid.  No bbox extrema,
    renderer coordinates, collision probes, or fixture values select the region.
    """
    from .contracts import ResolvedPhysicalMatingRegion

    stable_id = str(part_id or "").strip()
    if not stable_id:
        raise ValueError("physical mating region requires stable part_id")
    if semantic is None:
        raise ValueError("physical mating region requires owner-published semantic")
    t = float(sheet_thickness or 0.0)
    if t <= 0.0:
        raise ValueError("physical mating region requires true sheet thickness > 0")

    axis = str(getattr(semantic, "flat_boundary_axis", "") or "").strip().upper()
    side = str(getattr(semantic, "flat_boundary_side", "") or "").strip().upper()
    face_kind = str(getattr(semantic, "physical_face_kind", "") or "").strip()
    if face_kind != "TERMINAL_BOUNDARY_WALL":
        raise ValueError(f"unsupported physical mating face kind: {face_kind!r}")
    if axis != "Y":
        raise ValueError("T0 terminal boundary-wall resolver currently requires flat Y ownership")
    if side not in {"MIN", "MAX"}:
        raise ValueError(f"unsupported terminal boundary side: {side!r}")

    mapped = tuple(folded_mesh_with_flat_uv_from_polygon(
        render_data.material,
        x_profile,
        y_profile,
        fold_guides=tuple(getattr(render_data, "fold_guides", ()) or ()),
    ))
    if not mapped:
        raise ValueError("physical mating region cannot resolve empty folded material")
    mid_triangles = tuple(tuple(row.local) for row in mapped)

    total_y = sum(float(_segment_value(row, "len", 0.0) or 0.0) for row in tuple(y_profile or ()))
    boundary_value = 0.0 if side == "MIN" else float(total_y)
    from .contracts import PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES
    numerical_tolerance = (
        PRODUCTION_ASSEMBLY_GEOMETRY_TOLERANCES.boundary_separation_tolerance
    )

    witnesses = []
    for row in mapped:
        for flat, local in zip(tuple(row.flat), tuple(row.local)):
            if abs(float(flat[1]) - boundary_value) <= numerical_tolerance:
                witnesses.append(tuple(float(v) for v in local))
    if not witnesses:
        raise ValueError("owner semantic terminal boundary is absent from canonical folded topology")
    witness_local = witnesses[0]

    flat_normal = tuple(float(v) for v in getattr(semantic, "flat_outward_normal", ()))
    if len(flat_normal) != 2 or abs(flat_normal[0]) > numerical_tolerance:
        raise ValueError("T0 Y-terminal semantic requires flat outward normal parallel to Y")
    if abs(flat_normal[1]) <= numerical_tolerance:
        raise ValueError("owner semantic terminal outward normal is degenerate")
    expected_sign = -1.0 if side == "MIN" else 1.0
    if flat_normal[1] * expected_sign <= 0.0:
        raise ValueError("owner semantic terminal outward normal disagrees with boundary side")

    local_normal = (0.0, expected_sign, 0.0)
    normal_probe = (
        witness_local,
        _mating_vec_add(witness_local, local_normal),
    )
    world_probe = place_assembly_points(
        normal_probe,
        mid_triangles,
        placement,
        dimensions,
        offset,
    )
    if len(world_probe) != 2:
        raise ValueError("authoritative placement could not resolve mating-region normal")
    world_normal = _mating_normalize(_mating_vec_sub(world_probe[1], world_probe[0]))
    plane_point = tuple(float(v) for v in world_probe[0])

    solid_local = tuple(thicken_triangle_surface(
        mid_triangles, t, tolerance=numerical_tolerance
    ))
    solid_points = [point for tri in solid_local for point in tri[:3]]
    placed_points = place_assembly_points(
        solid_points,
        mid_triangles,
        placement,
        dimensions,
        offset,
    )
    solid_world = tuple(
        tuple(placed_points[index:index + 3])
        for index in range(0, len(placed_points), 3)
    )
    world_polygon = _physical_face_plane_section_polygon(
        solid_world,
        plane_point=plane_point,
        plane_normal=world_normal,
        numerical_tolerance=numerical_tolerance,
    )

    return ResolvedPhysicalMatingRegion(
        part_id=stable_id,
        region_id=str(getattr(semantic, "region_id", "") or ""),
        region_role=str(getattr(semantic, "region_role", "") or ""),
        physical_face_kind=face_kind,
        supporting_plane=(plane_point, world_normal),
        outward_normal=world_normal,
        world_polygon=world_polygon,
        flat_mapping=None,
        provenance={
            "source": "OWNER_SEMANTIC_FINAL_MATERIAL_TRUE_SOLID_ASSEMBLY_PLACEMENT",
            "semantic_owner": str(getattr(type(semantic), "__module__", "") or ""),
            "semantic_type": str(getattr(type(semantic), "__name__", "") or ""),
            "flat_boundary_axis": axis,
            "flat_boundary_side": side,
            "true_thickness": t,
            "mapping_status": "BOUNDARY_WALL_WORLD_FACE_ONLY",
        },
    )

def endcap_world_skin_with_flat_uv(
    mapped_triangles,
    placement,
    box_body_world_triangles,
    *,
    offset=(0.0, 0.0, 0.0),
    sheet_thickness=0.0,
    reference_triangles=None,
    preserve_core_origin=False,
):
    """Place UV-aware EndCap triangles and create both physical skins.

    Skin offsets are parallel to each folded panel, so barycentric coordinates
    on either skin are identical to those on the authoritative mid-surface.
    """
    half = max(0.0, float(sheet_thickness or 0.0)) / 2.0
    mapped_all = tuple(mapped_triangles or ())
    if not mapped_all:
        return tuple()
    placed_all = place_endcap_against_box_body(
        tuple(mapped.local for mapped in mapped_all),
        placement,
        box_body_world_triangles,
        offset,
        sheet_thickness=sheet_thickness,
        reference_triangles=reference_triangles,
        preserve_core_origin=preserve_core_origin,
    )
    out = []
    for mapped, world_mid in zip(mapped_all, placed_all):
        normal = _triangle_unit_normal(world_mid)
        if normal is None:
            continue
        for side in (-1, 1):
            delta = tuple(float(side) * half * value for value in normal)
            world = tuple(
                tuple(float(point[i]) + delta[i] for i in range(3))
                for point in world_mid
            )
            out.append(MappedSkinTriangle(flat=mapped.flat, world=world, side=side))
    return tuple(out)


def derive_side_back_split_endcap_bottom_relief(
    *, width: float, height: float, thickness: float,
    side_fold_left: float, side_fold_right: float,
    side_rear_bend: float, bottom_fold: float,
):
    """Project the corrected side/back-split lower-corner 3D overlap to flat UV.

    This is a geometry helper, not a Cabinet Family policy.  It models the
    corrected formed placement used by receiving-style side/back split boxes:

    * side rear flange occupies the outer rear layer;
    * rear panel is one sheet thickness inward;
    * EndCap lower face is positioned from the D-core origin, so its WRAP skin
      contacts the rear panel while its corner can still collide with the side
      rear flange.

    The returned two-stage relief is the flat-pattern projection of that side
    flange penetration.  Legal rear-panel WRAP face contact is not relief.
    """
    from .sheetmetal_geometry import ResolvedCornerRelief

    w = float(width)
    h = float(height)
    t = float(thickness)
    rear = float(side_rear_bend)
    bottom = float(bottom_fold)
    if w <= 0.0 or t <= 0.0 or rear <= 0.0 or bottom <= 0.0:
        raise ValueError("side/back split relief requires positive W/T/rear/bottom geometry")

    # Corrected world-space formed-face references.  W/H intentionally remain
    # in the derivation even though the final overlap cancels them algebraically.
    left_endcap_core_edge = -w / 2.0 + 2.0 * t
    left_side_rear_inner = -w / 2.0 + t + rear
    right_endcap_core_edge = w / 2.0 - 2.0 * t
    right_side_rear_inner = w / 2.0 - t - rear
    illegal_u_left = max(0.0, left_side_rear_inner - left_endcap_core_edge)
    illegal_u_right = max(0.0, right_endcap_core_edge - right_side_rear_inner)

    body_side_limit = h / 2.0 - t
    endcap_wrap_outer_edge = h / 2.0 - 0.5 * t
    endcap_bottom_inner_edge = endcap_wrap_outer_edge - bottom
    illegal_v = max(0.0, body_side_limit - endcap_bottom_inner_edge)
    wrap_contact_depth = max(0.0, endcap_wrap_outer_edge - body_side_limit)

    def row(side_fold, illegal_u, side):
        side_fold = float(side_fold)
        relief = ResolvedCornerRelief(
            primary_u=max(0.0, side_fold + illegal_u),
            primary_v=illegal_v,
            secondary_u=max(0.0, side_fold),
            secondary_depth=wrap_contact_depth,
        )
        return {
            "relief": relief,
            "world_evidence": {
                "side": side,
                "endcap_core_edge": left_endcap_core_edge if side == "left" else right_endcap_core_edge,
                "side_rear_inner_edge": left_side_rear_inner if side == "left" else right_side_rear_inner,
                "body_side_limit": body_side_limit,
                "endcap_wrap_outer_edge": endcap_wrap_outer_edge,
                "endcap_bottom_inner_edge": endcap_bottom_inner_edge,
                "illegal_overlap_u": illegal_u,
                "illegal_overlap_v": illegal_v,
                "wrap_contact_depth": wrap_contact_depth,
                "rear_panel_midplane_offset": t,
            },
        }

    return {
        "left": row(side_fold_left, illegal_u_left, "left"),
        "right": row(side_fold_right, illegal_u_right, "right"),
    }


def _has_integral_dwd_fold_owner(part):
    """Only an authored, source-keyed one-piece D-W-D BoxBody owns this skin."""
    render=getattr(part,"render_data",None)
    topology=getattr(render,"unfolded_topology",None)
    if (str(getattr(part,"part_key",""))!="box_body"
            or str(getattr(part,"placement","")) not in {"box_body","body","cabinet"}
            or getattr(render,"pieces",None)
            or getattr(topology,"source",None)!="BOX_BODY_FOLD_PROFILE"):
        return False
    profile=tuple(getattr(part,"x_profile",()) or ())
    keys=tuple(str(_segment_value(row,"phase6_key","") or "") for row in profile)
    core=tuple((i,str(_segment_value(row,"core","") or ""))
               for i,row in enumerate(profile) if _segment_value(row,"core"))
    if (len(profile)!=9 or keys!=(
            "zl1","zl2","fw_left","d_left","w","d_right",
            "fw_right","zr2","zr1")
            or core!=((3,"D"),(4,"W"),(5,"D"))):
        return False
    angles=tuple(_segment_value(row,"angle",None) for row in profile)
    return all(
        angle is not None and abs(abs(float(angle))-90.)<=1e-7
        for angle in angles[:-1]
    ) and angles[-1] is None


def _integral_body_formed_outside_skins(mapped, placed, *, thickness, x_profile):
    """Physical integral D-W-D Box Body skins from its Fold INSIDE datum.

    The source Fold chain is material-length geometry; a real adjacent
    90-degree BEND owns the operator outside +T, so this is NOT a mid-surface
    with a symmetric +/-T/2. Keep source vertices/triangles unchanged, with
    one skin at the Fold datum and the other exactly T toward the cabinet
    exterior. No XY scaling, changed CUTTING, BA or synthetic bend.
    """
    # The placed mesh is world-space; its own X/Z folded envelope is the
    # translation-equivariant cabinet datum. A GLOBAL origin test turns
    # left/rear skins inside-out when the cabinet receives an offset.
    triangles=tuple(placed)
    items=tuple(mapped)
    if len(triangles)!=len(items):
        raise ValueError("BOX_BODY_INTEGRAL_FOLD_SKIN_SOURCE_MISMATCH")
    t=float(thickness)
    if not math.isfinite(t) or t<=0:
        raise ValueError("BOX_BODY_INTEGRAL_SHEET_THICKNESS_INVALID")
    bounds=triangle_bounds(triangles)
    center_x=(bounds[0][0]+bounds[0][1])/2.
    center_z=(bounds[2][0]+bounds[2][1])/2.
    # Determine one material-side orientation from the source UV and the W
    # core's known exterior. Transport that SAME side over the fold chain:
    # a radial choice at each face reverses material side on the return folds.
    limits=[0.]
    for row in tuple(x_profile or ()):
        limits.append(limits[-1]+float(_segment_value(row,"len",0.)))
    core=[i for i,row in enumerate(tuple(x_profile or ()))
          if str(_segment_value(row,"core","") or "")=="W"]
    if len(core)!=1:
        raise ValueError("BOX_BODY_INTEGRAL_W_SOURCE_REQUIRED")
    def source_normal(item, mid):
        n=_triangle_unit_normal(mid)
        if n is None:
            raise ValueError("BOX_BODY_INTEGRAL_DEGENERATE_PHYSICAL_FACE")
        (ax,ay),(bx,by),(cx,cy)=item.flat
        area=(bx-ax)*(cy-ay)-(by-ay)*(cx-ax)
        if area==0:
            raise ValueError("BOX_BODY_INTEGRAL_DEGENERATE_SOURCE_UV")
        return tuple(v if area>0 else -v for v in n)
    index=core[0]
    anchor=None
    for item,mid in zip(items,triangles):
        u=sum(float(p[0]) for p in item.flat)/3.
        if limits[index]<u<limits[index+1]:
            n=source_normal(item,mid)
            centroid=tuple(sum(float(p[k]) for p in mid)/3. for k in range(3))
            radial=n[0]*(centroid[0]-center_x)+n[2]*(centroid[2]-center_z)
            if abs(radial)>1e-8:
                anchor=1. if radial>0. else -1.
                break
    if anchor is None:
        raise ValueError("BOX_BODY_INTEGRAL_OUTSIDE_FACE_DIRECTION_AMBIGUOUS")
    result=[]
    for item,mid in zip(items,triangles):
        n=source_normal(item,mid)
        outer=tuple(
            tuple(float(p[k])+anchor*t*n[k] for k in range(3))
            for p in mid
        )
        result.extend((
            MappedSkinTriangle(flat=item.flat,world=mid,side=-1),
            MappedSkinTriangle(flat=item.flat,world=outer,side=1),
        ))
    return tuple(result)


def build_joint_world_geometry(parts, finished_dimensions, sheet_thickness):
    """Build Joint Solver v2 world/UV maps from canonical AssemblyScenePart objects.

    Multi-piece Box Body structures expose one world-space aggregate for preserve
    checks plus one UV-aware entry per physical piece.  The aggregate intentionally
    has no flat-material map: unrelated piece UV planes must never be forged into a
    single backprojection coordinate system.
    """
    from .assembly_geometry_folded_mesh import (
        expand_box_body_fw_world_mid,
        shift_multistage_terminal_fold_world_mid,
        fit_receiving_left_zl1_world_mid,
    )

    # Source-complete world solids do not yet expose the common flat-UV skin
    # map needed by the legacy joint solver. Never fabricate one by re-folding.
    parts = tuple(parts or ())
    if any(getattr(part, "formed_world_triangles", None) is not None for part in parts):
        raise ValueError("RESOLVED_FORMED_WORLD_JOINT_UV_REQUIRED")
    by_key = {str(part.part_key): part for part in parts}
    flat_material_by_part = {}
    mapped_skin_triangles_by_part = {}
    world_triangles_by_part = {}
    body_world_mid = ()

    body = by_key.get("box_body")
    if body is not None:
        body_pieces = tuple(getattr(body.render_data, "pieces", ()) or ())
        if body_pieces:
            total_w = max(float(getattr(piece, "formed_w_end", 0.0)) for piece in body_pieces)
            mapped_rows = []
            structure_mid = []
            piece_counts = []
            for piece in body_pieces:
                data = piece.render_data
                _minx, miny, _maxx, maxy = map(float, data.material.bounds)
                y_profile = ({"len": max(0.0, maxy - miny), "core": True},)
                x_profile = tuple(getattr(piece, "fold_profile", ()) or ())
                mapped = folded_mesh_with_flat_uv_from_polygon(
                    data.material, x_profile, y_profile,
                    fold_guides=tuple(getattr(data, "fold_guides", ()) or ()),
                )
                piece_structure = []
                for item in mapped:
                    placed = place_box_body_structure_points(
                        item.local, piece, total_w=total_w,
                        thickness=sheet_thickness, x_profile=x_profile,
                    )
                    piece_structure.append(tuple(placed))
                mapped_rows.append((piece, tuple(mapped), tuple(piece_structure)))
                structure_mid.extend(piece_structure)
                piece_counts.append(len(piece_structure))

            structure_mid = tuple(structure_mid)
            if structure_mid:
                all_points = [point for tri in structure_mid for point in tri]
                placed_points = place_assembly_points(
                    all_points, structure_mid, body.placement,
                    finished_dimensions, body.offset,
                )
                body_world_mid = tuple(
                    tuple(placed_points[i:i + 3])
                    for i in range(0, len(placed_points), 3)
                )

            half = max(0.0, float(sheet_thickness or 0.0)) / 2.0
            cursor = 0
            aggregate_skins = []
            for piece, mapped, _piece_structure in mapped_rows:
                count = len(mapped)
                world_mid_piece = body_world_mid[cursor:cursor + count]
                cursor += count
                world_mid_piece = expand_box_body_fw_world_mid(
                    piece, mapped, world_mid_piece,
                    sheet_thickness=sheet_thickness,
                )
                world_mid_piece = shift_multistage_terminal_fold_world_mid(
                    piece, mapped, world_mid_piece
                )
                world_mid_piece = fit_receiving_left_zl1_world_mid(
                    piece, mapped, world_mid_piece, sheet_thickness=sheet_thickness,
                )
                if (str(getattr(piece,"role","") or "").lower()=="integral"
                        and _has_integral_dwd_fold_owner(body)):
                    skins=list(_integral_body_formed_outside_skins(
                        mapped,world_mid_piece,thickness=sheet_thickness,
                        x_profile=body.x_profile,
                    ))
                else:
                    skins = []
                    for item, world_mid in zip(mapped, world_mid_piece):
                        normal = _triangle_unit_normal(world_mid)
                        if normal is None:
                            continue
                        for side in (-1, 1):
                            delta = tuple(float(side) * half * value for value in normal)
                            world = tuple(
                                tuple(float(point[i]) + delta[i] for i in range(3))
                                for point in world_mid
                            )
                            skins.append(MappedSkinTriangle(flat=item.flat, world=world, side=side))
                piece_key = f"box_body:{str(getattr(piece, 'role', '') or '').strip().lower()}"
                flat_material_by_part[piece_key] = piece.render_data.material
                mapped_skin_triangles_by_part[piece_key] = tuple(skins)
                world_triangles_by_part[piece_key] = tuple(item.world for item in skins)
                aggregate_skins.extend(item.world for item in skins)
            world_triangles_by_part["box_body"] = tuple(aggregate_skins)
        else:
            mapped = folded_mesh_with_flat_uv_from_polygon(
                body.render_data.material, tuple(body.x_profile or ()), tuple(body.y_profile or ()),
                fold_guides=tuple(getattr(body.render_data, "fold_guides", ()) or ()),
            )
            body_world_mid = place_assembly_triangles(
                tuple(item.local for item in mapped), body.placement, finished_dimensions, body.offset
            )
            # The operator's true D-W-D BoxBody Fold is an inside skin;
            # other plain parts keep their original symmetric mid-surface.
            if _has_integral_dwd_fold_owner(body):
                skins = _integral_body_formed_outside_skins(
                    mapped,body_world_mid,thickness=sheet_thickness,
                    x_profile=body.x_profile,
                )
            else:
                skins = world_skin_with_flat_uv(
                    mapped,body.placement,finished_dimensions,
                    offset=body.offset,sheet_thickness=sheet_thickness,
                )
            flat_material_by_part["box_body"] = body.render_data.material
            mapped_skin_triangles_by_part["box_body"] = tuple(skins)
            world_triangles_by_part["box_body"] = tuple(item.world for item in skins)

    for key, part in by_key.items():
        if key == "box_body" or getattr(part.render_data, "pieces", None):
            continue
        mapped = folded_mesh_with_flat_uv_from_polygon(
            part.render_data.material, tuple(part.x_profile or ()), tuple(part.y_profile or ()),
            fold_guides=tuple(getattr(part.render_data, "fold_guides", ()) or ()),
        )
        placement = str(part.placement or "offset")
        if placement in {"top", "head", "bottom", "tail"} and body_world_mid:
            skins = endcap_world_skin_with_flat_uv(
                mapped, placement, body_world_mid, offset=part.offset,
                sheet_thickness=sheet_thickness,
                reference_triangles=tuple(item.local for item in mapped),
                preserve_core_origin=True,
            )
        else:
            skins = world_skin_with_flat_uv(
                mapped, placement, finished_dimensions, offset=part.offset,
                sheet_thickness=sheet_thickness,
            )
        flat_material_by_part[key] = part.render_data.material
        mapped_skin_triangles_by_part[key] = tuple(skins)
        world_triangles_by_part[key] = tuple(item.world for item in skins)

    return {
        "flat_material_by_part": flat_material_by_part,
        "mapped_skin_triangles_by_part": mapped_skin_triangles_by_part,
        "world_triangles_by_part": world_triangles_by_part,
    }


