"""Persist explicitly confirmed mixed-strip pair sources, without DXF admission."""
from copy import deepcopy
from contextvars import ContextVar
from contextlib import contextmanager
from math import isfinite

from ..project_feature_codec import _decode
from . import wire_pull_mixed_strip_project as check
from .wire_pull_folded_cover_project import _digest
from .wire_pull_mixed_strip_junction_check import resolve, _screw_row
from .wire_pull_project import KEY, _restore_project

VERSION = 26
RECORD = 'left_mixed_u_strip_manufacturing'
BLOCKER = 'WIRE_PULL_MIXED_U_STRIP_MANUFACTURING_CHECK_ONLY'
FORM = 'confirmed_left_mixed_u_strip_pairs_semantic_v2'
HOST = ('box_body', 'left')
_FIELDS = {'form', 'identity', 'confirmed_check_sha256', 'body_screw_rows',
           'physical_sha256', 'record_sha256'}


# The persisted reader must still fully replay and verify v26. Its witness may
# be used only by the same saved-export invocation, not Open or a future write.
_SAVED_EXPORT_WITNESS = ContextVar('wire_pull_v26_saved_export_witness', default=None)


@contextmanager
def _saved_export_witness_scope():
    token = _SAVED_EXPORT_WITNESS.set([])
    try:
        yield
    finally:
        _SAVED_EXPORT_WITNESS.reset(token)


def _layout(strip_rows, body_rows, *, primary_id='left_mixed_u_strip_primary'):
    """Narrow four-corner layout: actual hosts are checked by the solver."""
    if type(strip_rows) is not list or type(body_rows) is not list:
        raise ValueError('WIRE_PULL_MIXED_PAIR_ROWS_REQUIRED')
    rows = strip_rows + body_rows
    if any(not _screw_row(r) for r in rows):
        raise ValueError('WIRE_PULL_MIXED_PAIR_ROWS_INVALID')
    ids = [r['group_id'] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError('WIRE_PULL_MIXED_PAIR_ID_INVALID')
    covers = {f'left_mixed_cover_{i}' for i in range(1, 5)}
    if {r['cover_id'] for r in rows} != covers:
        raise ValueError('WIRE_PULL_MIXED_PAIR_COVERS_REQUIRED')
    for cover in covers:
        group = [r for r in rows if r['cover_id'] == cover]
        if (len(group) != 4 or sum(r['strip_id'] == 'box_body' for r in group) != 3
                or sum(r['strip_id'] == primary_id for r in group) != 1):
            raise ValueError('WIRE_PULL_MIXED_PAIR_CORNERS_REQUIRED')
        for r in group:
            if ((r['cover_slot_width_mm'], r['cover_slot_length_mm'], r['strip_diameter_mm']) != (9., 13., 5.3)
                    or type(r['cover_slot_rotation_deg']) not in (int, float)
                    or r['cover_slot_rotation_deg'] not in (0, 90)
                    or any(type(r[k]) not in (int, float) or not isfinite(r[k]) for k in ('host_u','host_v'))):
                raise ValueError('WIRE_PULL_MIXED_PAIR_DIMENSIONS_INVALID')
        us = sorted({r['host_u'] for r in group})
        vs = sorted({r['host_v'] for r in group})
        if len(us) != 2 or len(vs) != 2 or {(r['host_u'],r['host_v']) for r in group} != {(u,v) for u in us for v in vs}:
            raise ValueError('WIRE_PULL_MIXED_PAIR_CORNERS_REQUIRED')
        rotations = {(r['host_u'],r['host_v']):r['cover_slot_rotation_deg'] for r in group}
        if (rotations[(us[0],vs[0])] != rotations[(us[1],vs[1])]
                or rotations[(us[0],vs[1])] != rotations[(us[1],vs[0])]
                or rotations[(us[0],vs[0])] == rotations[(us[0],vs[1])]):
            raise ValueError('WIRE_PULL_MIXED_PAIR_ROTATION_INVALID')
    if any(r['strip_id'] != 'box_body' for r in body_rows) or any(r['strip_id'] != primary_id for r in strip_rows):
        raise ValueError('WIRE_PULL_MIXED_PAIR_HOST_INVALID')


def _mesh_witness(triangles):
    """Describe a closed piece independently of coplanar triangulation.

    Exact source vertices are retained. Edges shared by non-coplanar faces
    retain the formed-surface connectivity; coplanar diagonals are excluded.
    The angular comparison addresses floating-point normals only and never
    rounds vertex positions or admits a manufacturing clearance.
    """
    from collections import defaultdict
    from math import fsum, sqrt

    vertices, edges, signed_volume = set(), defaultdict(list), []
    for triangle in triangles:
        a, b, c = (tuple(point) for point in triangle)
        vertices.update((a, b, c))
        signed_volume.append(a[0]*(b[1]*c[2]-b[2]*c[1]) + a[1]*(b[2]*c[0]-b[0]*c[2]) + a[2]*(b[0]*c[1]-b[1]*c[0]))
        u = tuple(b[i]-a[i] for i in range(3))
        v = tuple(c[i]-a[i] for i in range(3))
        n = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
        length = sqrt(sum(x*x for x in n))
        if not isfinite(length) or length == 0:
            raise ValueError('WIRE_PULL_MIXED_FORMAL_MESH_INVALID')
        normal = tuple(x/length for x in n)
        for x, y in ((a,b), (b,c), (c,a)):
            key = tuple(sorted((x,y)))
            edges[key].append((normal, 1 if (x,y) == key else -1))
    creases = []
    for edge, normals in edges.items():
        if len(normals) != 2 or sum(item[1] for item in normals) != 0:
            raise ValueError('WIRE_PULL_MIXED_FORMAL_MESH_INVALID')
        if abs(sum(a*b for a,b in zip(normals[0][0], normals[1][0]))) < 1-1e-12:
            creases.append(edge)
    if not signed_volume or fsum(signed_volume) <= 0:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_MESH_INVALID')
    return {'vertices': sorted(vertices), 'formed_edges': sorted(creases)}


def _physical_digest(view, check_source):
    # Persist only a digest, not geometry. Recomputed from the actual replayed
    # closed solids, feature scenes, mount faces, pair positions and contacts.
    base = deepcopy(check_source)
    base[KEY].pop(check.RECORD)
    base[KEY]['version'] = 1
    proposal, _, _ = _restore_project(base)
    from .wire_pull_holes import confirm_topology
    original = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    parts = (view.body, *(p for p in original.parts if p.part_key != 'box_body'), *view.strips, *view.covers)
    return _digest({'original_joints': original.joints, 'parts': [{'id': p.part_key, 'mesh': _mesh_witness(p.world_triangles),
                               'material_wkb': p.render_data.material.normalize().wkb_hex,
                               'scene': p.render_data.scene, 'folds': p.render_data.fold_guides,
                               'faces': p.mounting_faces} for p in parts],
                    'pairs': view.screw_pairs, 'seats': view.cover_seats,
                    'contacts': [{'locator': c.locator_part_id, 'attached': c.attached_part_id,
                                  'plane': c.contact_plane, 'overlap': c.overlap_world,
                                  'normal': c.locator_outward_normal, 'evidence': c.evidence}
                                 for c in (*view.host_contacts, *view.junction_contacts)]})


def _solve(check_source, body_rows):
    base, _ = check.validate(check_source)
    row = check_source[KEY][check.RECORD]
    _layout(row['screw_rows'], body_rows)
    return resolve(base, identity=HOST, **{k: row[k] for k in check._OPERANDS}, body_screw_rows=body_rows)


def validate(snapshot):
    source = deepcopy(_decode(snapshot))
    if type(source) is not dict or set(source) != {'model', KEY}:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_PROJECT_REQUIRED')
    raw = source[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    if type(row) is not dict or set(row) != _FIELDS:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_SCHEMA_INVALID')
    raw['version'] = check.VERSION
    if (row['form'] != FORM or row['identity'] != list(HOST)
            or row['confirmed_check_sha256'] != _digest(source)
            or row['record_sha256'] != _digest({k:v for k,v in row.items() if k != 'record_sha256'})):
        raise ValueError('WIRE_PULL_MIXED_FORMAL_SOURCE_CHANGED')
    view = _solve(source, row['body_screw_rows'])
    if row['physical_sha256'] != _physical_digest(view, source):
        raise ValueError('WIRE_PULL_MIXED_FORMAL_PHYSICAL_SOURCE_CHANGED')
    memo = _SAVED_EXPORT_WITNESS.get()
    if memo is not None and not memo:
        memo.append((_digest(snapshot), deepcopy(_decode(snapshot)), source, view))
    return source, view


def confirm(snapshot, *, expected_snapshot, identity, body_screw_rows, manufacturing_confirmed):
    check._same_source(snapshot, expected_snapshot)
    if identity != HOST:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_FACE_REQUIRED')
    if manufacturing_confirmed is not True:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_CONFIRMATION_REQUIRED')
    if type(body_screw_rows) not in (list, tuple):
        raise ValueError('WIRE_PULL_MIXED_PAIR_ROWS_REQUIRED')
    source = deepcopy(_decode(snapshot))
    rows = deepcopy(list(body_screw_rows))
    view = _solve(source, rows)
    row = {'form': FORM, 'identity': list(HOST), 'confirmed_check_sha256': _digest(source),
           'body_screw_rows': rows, 'physical_sha256': _physical_digest(view, source)}
    row['record_sha256'] = _digest(row)
    result = deepcopy(source)
    result[KEY]['version'] = VERSION
    result[KEY][RECORD] = row
    return result


def withdraw(snapshot, *, expected_snapshot):
    """Remove the confirmed four-cover configuration, not its original opening."""
    check._same_source(snapshot, expected_snapshot)
    checked, _ = validate(snapshot)
    return check.withdraw(checked, expected_snapshot=checked)


def saved_export_rows(snapshot):
    """Rebuild and qualify the bounded four-cover source for composed export."""
    memo = _SAVED_EXPORT_WITNESS.get()
    if memo:
        digest, original, check_source, view = memo.pop()
        if digest == _digest(snapshot) and original == _decode(snapshot):
            return _validated_export_rows(check_source, view, snapshot[KEY][RECORD]['body_screw_rows'])
    check_source, view = validate(snapshot)
    return _validated_export_rows(check_source, view, snapshot[KEY][RECORD]['body_screw_rows'])


def _validated_export_rows(check_source, view, body_rows, *, l_profile=None, primary_style='l'):
    """Shared material and axis qualification for the confirmed physical source."""
    from dataclasses import replace
    from math import isclose
    from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from ..assembly_geometry_primitives import triangle_bounds
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph
    from ..manufacturing_render_data import material_polygon_from_final_scene, fold_guides_from_final_scene
    from ..manufacturing_export import safe_dxf_part_stem
    from ..operator_manual_marking import verify_manual_marking_output
    from .wire_pull_holes import confirm_topology
    from .wire_pull_saved_export import _validate_physical, _validate_process_shapes, _volume
    from .wire_pull_topology import PART_KEYS, TOL

    base, _ = check.validate(check_source)
    proposal, _, _ = _restore_project(base)
    raw = check_source[KEY][check.RECORD]
    strip_rows = ([dict(row, strip_id=f'left_mixed_{primary_style}_strip_primary') for row in raw['screw_rows']]
                  if l_profile is not None else raw['screw_rows'])
    all_rows = strip_rows + body_rows
    # The previously confirmed operator source owns the spacing setting. A
    # four-corner perimeter with a span beyond it needs intermediate pairs.
    pitch = proposal.options.defaults.fixed_pitch
    if type(pitch) not in (int, float) or not isfinite(pitch) or pitch <= 0:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_PITCH_REQUIRED')
    for cover in (f'left_mixed_cover_{n}' for n in range(1,5)):
        rows = [r for r in all_rows if r['cover_id'] == cover]
        for axis in ('host_u', 'host_v'):
            values = sorted({r[axis] for r in rows})
            if len(values) != 2 or values[1]-values[0] > pitch + TOL:
                raise ValueError('WIRE_PULL_MIXED_FORMAL_PITCH_EXCEEDED')
    initial = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    _validate_physical(proposal, tuple((p.part_key,p.render_data) for p in initial.parts))
    operands = {k:raw[k] for k in check._OPERANDS if k != 'screw_rows'}
    if l_profile is None:
        baseline = resolve(base, identity=HOST, **operands, screw_rows=(), body_screw_rows=())
    else:
        from .wire_pull_mixed_strip_junction_check import _resolve
        baseline = _resolve(base, identity=HOST, **operands, primary_profile=l_profile, primary_style=primary_style,
                            screw_rows=(), body_screw_rows=())
    old_parts = (initial.part('box_body'), *(initial.part(k) for k in PART_KEYS[1:]),
                 *baseline.strips, *baseline.covers)
    new_parts = (view.body, *(initial.part(k) for k in PART_KEYS[1:]), *view.strips, *view.covers)
    expected = (*PART_KEYS, *(p.part_key for p in baseline.strips), *(p.part_key for p in baseline.covers))
    if len(expected) != 11 or len(set(expected)) != len(expected) or tuple(p.part_key for p in new_parts) != expected:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_PART_IDENTITY_CHANGED')
    if (len(view.cover_seats) != 8 or any(s.area_mm2 <= TOL for s in view.cover_seats)
            or len(view.host_contacts) != 4 or len(view.junction_contacts) != 2
            or {p.group_id for p in view.screw_pairs} != {r['group_id'] for r in all_rows}):
        raise ValueError('WIRE_PULL_MIXED_FORMAL_CONTACT_UNPROVEN')
    for before, after in zip(old_parts, new_parts, strict=True):
        key = after.part_key
        old, new = before.render_data, after.render_data
        prior, final = old.scene.primitives, new.scene.primitives
        pair_count = sum(key in (r['strip_id'], r['cover_id']) for r in all_rows)
        thickness = raw['strip_thickness_mm'] if key in {p.part_key for p in view.strips} else proposal.spec.thickness
        if (any(p not in final for p in prior)
                or tuple(p for p in prior if p.layer != 'CUTTING') != tuple(p for p in final if p.layer != 'CUTTING')
                or old.fold_guides != new.fold_guides or new.fold_guides != fold_guides_from_final_scene(new.scene)
                or before.mounting_faces != after.mounting_faces
                or not old.material.covers(new.material) or not old.material.exterior.equals(new.material.exterior)
                or not new.material.equals(material_polygon_from_final_scene(new.scene))
                or len(new.material.interiors)-len(old.material.interiors) != pair_count
                or not diagnose_world_mesh_triangle_edge_incidence(after.world_triangles).edges_manifold_closed
                or not isclose(_volume(before.world_triangles)-_volume(after.world_triangles),
                               (old.material.area-new.material.area)*thickness,rel_tol=1e-10,abs_tol=TOL)):
            raise ValueError('WIRE_PULL_MIXED_FORMAL_MATERIAL_CHANGED: '+key)
        _validate_process_shapes(new,key)
        verify_manual_marking_output(new)
    # Independently intersect the centre axis of each actual pair with its
    # pre/post closed solid. These are the already-resolved MountFace world
    # coordinates; no hole placement or machining allowance is inferred.
    def axis_hits(part, point, thickness):
        x, y, z = point
        hits = []
        for a, b, c in part.world_triangles:
            dy, dz = b[1]-a[1], b[2]-a[2]
            ey, ez = c[1]-a[1], c[2]-a[2]
            det = dy*ez-dz*ey
            if abs(det) <= 1e-12:
                continue
            alpha = ((y-a[1])*ez-(z-a[2])*ey)/det
            beta = (dy*(z-a[2])-dz*(y-a[1]))/det
            if min(alpha, beta, 1-alpha-beta) >= -1e-9:
                hit = a[0]+alpha*(b[0]-a[0])+beta*(c[0]-a[0])
                if abs(hit-x) <= thickness+TOL and not any(abs(hit-h) <= TOL for h in hits):
                    hits.append(hit)
        return sorted(hits)
    old_by_key = {p.part_key:p for p in old_parts}
    new_by_key = {p.part_key:p for p in new_parts}
    strip_keys = {p.part_key for p in view.strips}
    for pair in view.screw_pairs:
        for key, point in ((pair.strip_id, pair.strip_world), (pair.cover_id, pair.cover_world)):
            thickness = raw['strip_thickness_mm'] if key in strip_keys else proposal.spec.thickness
            before = axis_hits(old_by_key[key], point, thickness)
            after = axis_hits(new_by_key[key], point, thickness)
            if len(before) != 2 or abs(before[1]-before[0]-thickness) > TOL or after:
                raise ValueError('WIRE_PULL_MIXED_FORMAL_HOLE_THROUGH_UNPROVEN: '+pair.group_id)
    joints = tuple(AssemblyJoint(f'{s.cover_id}:mixed-seat:{s.strip_id}', s.cover_id, s.strip_id,
        'inner', 'seat', AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.FAMILY_GEOMETRY,
        direction='-X') for s in view.cover_seats)
    graph = ResolvedAssemblyGraph(expected, (*initial.joints, *joints))
    envelope = triangle_bounds(tuple(triangle for part in new_parts for triangle in part.world_triangles))
    assembly = replace(initial, parts=new_parts, joint_graph=graph, outside_bounds=envelope)
    renders = tuple((p.part_key,p.render_data) for p in new_parts)
    stems = tuple(safe_dxf_part_stem(key) for key in expected)
    if len({s.casefold() for s in stems}) != len(stems):
        raise ValueError('WIRE_PULL_SAVED_DXF_NAME_CONFLICT')
    return proposal, renders, assembly, tuple((key,stem+'.dxf',render) for (key,render),stem in zip(renders,stems))


def workspace_view(snapshot):
    """Project the validated saved physical source without granting export."""
    from dataclasses import replace
    from ..assembly_geometry_primitives import triangle_bounds
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    from .wire_pull_holes import confirm_topology
    from .wire_pull_project import _resolved_geometry, project_wire_pull_opening_controls

    check_source, view = validate(snapshot)
    base, _ = check.validate(check_source)
    proposal, bounds = project_wire_pull_opening_controls(base)
    original = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    parts = (view.body, *(part for part in original.parts if part.part_key != 'box_body'), *view.strips, *view.covers)
    joints = tuple(AssemblyJoint(f'{seat.cover_id}:mixed-seat:{seat.strip_id}', seat.cover_id, seat.strip_id,
        'inner', 'seat', AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.FAMILY_GEOMETRY,
        direction='-X') for seat in view.cover_seats)
    graph = ResolvedAssemblyGraph(tuple(part.part_key for part in parts), (*original.joints, *joints))
    envelope = triangle_bounds(tuple(triangle for part in parts for triangle in part.world_triangles))
    assembly = replace(original, parts=parts, joint_graph=graph, outside_bounds=envelope)
    result = ManufacturingResolveResult(_resolved_geometry(assembly), ManufacturingDiagnosticsResult(),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt())
    return proposal, result, bounds, (*(high-low for low, high in envelope), proposal.spec.thickness)


def resolve_l_pairs(snapshot, *, expected_snapshot, body_screw_rows):
    """Replay a saved v30 and check explicit body pairs without qualifying DXF."""
    from ..contracts import FoldProfileSegment
    from . import wire_pull_l_primary_project as lcheck
    from .wire_pull_mixed_strip_junction_check import resolve_l_primary
    check._same_source(snapshot, expected_snapshot)
    source, _ = lcheck.validate(snapshot)
    row = snapshot[KEY][lcheck.RECORD]
    profile = tuple(FoldProfileSegment(**segment) for segment in row['profile'])
    strips = [dict(r, strip_id='left_mixed_l_strip_primary')
              for r in source[KEY][check.RECORD]['screw_rows']]
    _layout(strips, body_screw_rows, primary_id='left_mixed_l_strip_primary')
    return resolve_l_primary(source, expected_snapshot=source, identity=HOST,
                             profile=profile, body_screw_rows=body_screw_rows)


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Keep the authenticated consent and same physical pair set."""
    source, prior = validate(snapshot)
    row = deepcopy(snapshot[KEY][RECORD])
    body_rows = row['body_screw_rows']

    def qualification(checked, view):
        try:
            _validated_export_rows(checked, view, body_rows)
        except ValueError as exc:
            return str(exc)
        return None

    previous_blocker = qualification(source, prior)
    proposal, edited, old_check, new_check = check._replay_hole_defaults_with_views(
        source, defaults=defaults, anchor_faces=anchor_faces,
    )
    current = _solve(edited, body_rows)

    def added_body_ops(view, baseline):
        existing = baseline.body.render_data.scene.primitives
        return tuple(op for op in view.body.render_data.scene.primitives if op not in existing)

    if (not check._same_detached_geometry(prior, current)
            or added_body_ops(prior, old_check) != added_body_ops(current, new_check)):
        raise ValueError('WIRE_PULL_MIXED_FORMAL_PHYSICAL_SOURCE_CHANGED')
    if qualification(edited, current) != previous_blocker:
        raise ValueError('WIRE_PULL_MIXED_FORMAL_DEFAULTS_QUALIFICATION_CHANGED')
    row['confirmed_check_sha256'] = _digest(edited)
    row['physical_sha256'] = _physical_digest(current, edited)
    row['record_sha256'] = _digest({key: value for key, value in row.items() if key != 'record_sha256'})
    candidate = deepcopy(edited)
    candidate[KEY].update(version=VERSION, **{RECORD: row})
    return proposal, candidate
