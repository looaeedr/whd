"""Bounded first-type saved-source admission for the existing atomic DXF sink.

No caller-supplied render, qualification flag or legacy PartSpec is accepted.
The project file is the operator source; no saved derived scene is authority.
"""
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from math import fsum, isclose, isfinite
from pathlib import Path

from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ..assembly_geometry_primitives import triangle_bounds
from ..manufacturing_render_data import material_polygon_from_final_scene, fold_guides_from_final_scene
from ..operator_project_persistence import project_operator_project_for_read, PROJECT_SCHEMA_V1
from ..project_feature_codec import _decode
from ..operator_manual_marking import verify_manual_marking_output
from ..sheetmetal_drawing import CirclePrimitive, PolylinePrimitive
from ..sheetmetal_feature_core import CircleFeature, ProfileFeature, FeatureAnchor
from shapely.geometry import Polygon
from .wire_pull_project import _restore_project, _source_snapshot
from .wire_pull_holes import _slot, confirm_topology
from .wire_pull_topology import PART_KEYS, GAP_MM, TOL, resolve


@dataclass(frozen=True)
class WirePullSavedExportSource:
    """Readback identity only; not an export authorization or a render receipt."""
    source_sha256: str
    part_keys: tuple[str, ...]
    manufacturing_blocker: str | None = None
    composed_output: bool = False


def _endcap_blocker(spec):
    # Flat INSERT was a withdrawn preview, not an approved folded EndCap.
    # Preserve its source for readback; do not use it for manufacturing.
    if spec.head_form == "flat" or spec.tail_form == "flat":
        return "WIRE_PULL_FLAT_ENDCAP_WITHDRAWN: 封頭尾需已確認的折邊來源"
    if spec.head_form != 'folded' or spec.tail_form != 'folded':
        return "WIRE_PULL_FOLDED_ENDCAP_RELIEF_UNVERIFIED: 封頭尾折邊來源未確認"
    return None


def _has_left_split_opening_source(proposal):
    from .wire_pull_holes import LEFT_SPLIT_OPENING
    return any(
        feature.source_type == LEFT_SPLIT_OPENING
        for _, features in proposal.manual for feature in features
    )


def _volume(triangles):
    return fsum(a[0]*(b[1]*c[2]-b[2]*c[1]) + a[1]*(b[2]*c[0]-b[0]*c[2])
                + a[2]*(b[0]*c[1]-b[1]*c[0]) for a,b,c in triangles)/6.


def _close(actual, expected):
    return isclose(actual, expected, rel_tol=0., abs_tol=TOL)


def _read_project_file(path, expected=None):
    if path.suffix.lower() != '.p6fold':
        raise ValueError('WIRE_PULL_SAVED_PROJECT_REQUIRED')
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
    payload = _decode(json.loads(raw.decode('utf-8')))
    if not isinstance(payload, dict) or payload.get('schema') != PROJECT_SCHEMA_V1:
        raise ValueError('WIRE_PULL_SAVED_PROJECT_REQUIRED')
    # Validate through the same persisted source authority as Main Open.
    payload = project_operator_project_for_read(payload)
    return digest, payload['snapshot']


def _read(path, expected=None, *, _loaded=None):
    """Ordinary saved source readback, including independent left-pair clients."""
    digest, snapshot = _read_project_file(path, expected) if _loaded is None else _loaded
    proposal, renders, physical, fixed = _restore_project(snapshot, return_fixed_holes=True, allow_rear_seal_check=True)
    return digest, proposal, renders, snapshot, physical, fixed


def _read_for_saved_export(path, expected=None):
    from .wire_pull_right_full_pairs_formal import _read_with_v39_export_replay
    from . import wire_pull_mixed_strip_manufacturing_project as mixed_v26
    with mixed_v26._saved_export_witness_scope():
        loaded, v39_rows = _read_with_v39_export_replay(_read_project_file, path, expected)
        digest, snapshot = loaded
        standard = snapshot.get('wire_pull_standard') if isinstance(snapshot, dict) else None
        if isinstance(standard, dict) and standard.get('version') == 26:
            proposal, renders, physical, rows = mixed_v26.saved_export_rows(snapshot)
            return digest, proposal, renders, snapshot, physical, None, rows
    if v39_rows is not None:
        proposal, renders, physical, rows = v39_rows
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') == 11:
        from .wire_pull_shared_opening_strip_project import _saved_export_rows
        proposal, renders, physical, rows = _saved_export_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') == 40:
        from .wire_pull_shared_opening_strip_profile_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(standard, dict) and standard.get('version') == 14:
        proposal, renders, physical, rows = _saved_independent_cover_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') == 18:
        from .wire_pull_head_tail_fastener_manufacturing_project import saved_export_rows
        proposal, renders, physical, rows = saved_export_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') in (22, 27):
        proposal, renders, physical, rows = _saved_three_independent_cover_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') == 33:
        from .wire_pull_l_formal_project import saved_flat_export_rows
        proposal, renders, physical, rows = saved_flat_export_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') == 31:
        from .wire_pull_l_formal_project import saved_export_rows
        proposal, renders, physical, rows = saved_export_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') == 29:
        from .wire_pull_opposed_right_seal_manufacturing_project import saved_export_rows
        proposal, renders, physical, rows = saved_export_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') == 24:
        from .wire_pull_dual_endcap_fastener_manufacturing_project import saved_export_rows
        proposal, renders, physical, rows = saved_export_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    if isinstance(standard, dict) and standard.get('version') == 35:
        from .wire_pull_folded_cover_manufacturing_project import saved_export_rows
        proposal, renders, physical, rows = saved_export_rows(snapshot)
        return digest, proposal, renders, snapshot, physical, None, rows
    return (*_read(path, expected, _loaded=loaded), None)


def inspect(project_path, *, expected_snapshot=None):
    path = Path(project_path).absolute()
    digest, proposal, renders, snapshot, physical, fixed, scoped_rows = _read_for_saved_export(path)
    if expected_snapshot is not None:
        # V3 replay already validates the persisted rear-hole identity against
        # current geometry; rebuilding from the bare proposal loses it.
        current_source = (snapshot if snapshot['wire_pull_standard']['version'] in (3,7,9,11,12,13,14,15,16,17,18,20,22,24,26,27,29,31,33,35,39)
                          else _source_snapshot(proposal.spec, proposal))
        if expected_snapshot != current_source:
            raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
    expected_keys = (tuple(part.part_key for part in physical.parts)
                     if physical is not None else PART_KEYS)
    if tuple(key for key, _ in renders) != expected_keys:
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    blocker = None if scoped_rows is not None else _saved_rows_blocker(proposal, renders, physical, fixed, snapshot=snapshot)
    composed_output = blocker is None and _uses_composed_scoped_output(snapshot, scoped_rows)
    return WirePullSavedExportSource(digest, expected_keys, blocker, composed_output)


def _uses_composed_scoped_output(snapshot, scoped_rows):
    """Only independently qualified source owners can use the composed writer."""
    return scoped_rows is not None and snapshot['wire_pull_standard']['version'] in (11, 14, 18, 22, 24, 26, 27, 29, 31, 33, 35, 39)


def _saved_rows_blocker(proposal, renders, physical, fixed, *, snapshot=None):
    """One qualification decision for restored-source readback and export."""
    blocker = _endcap_blocker(proposal.spec)
    if blocker is not None:
        return blocker
    if _has_left_split_opening_source(proposal):
        return "WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY"
    try:
        _validate_saved_rows(proposal, renders, physical, fixed, snapshot=snapshot)
    except ValueError as exc:
        return str(exc)
    return None


def _validate_process_shapes(render, key):
    # P1 permits closed individual cutting contours only. The common material
    # parser can repair/merge legacy linework; that must not hide duplicate,
    # nested or open manual cuts in this new operation.
    cuts = [p for p in render.scene.primitives if p.layer == 'CUTTING']
    for p in cuts:
        if isinstance(p, CirclePrimitive):
            valid = isfinite(p.radius) and p.radius > 0
        elif isinstance(p, PolylinePrimitive):
            polygon = Polygon([(v.x,v.y) for v in p.points])
            valid = p.closed and polygon.is_valid and polygon.area > 0
        else:
            valid = False
        if not valid:
            raise ValueError('WIRE_PULL_SAVED_CUTTING_CONTOUR_UNSUPPORTED: '+key)
    if (sum(getattr(p,'semantic_id',None)=='OUTER_BOUNDARY' for p in cuts)!=1
            or len(cuts)!=len(render.material.interiors)+1):
        raise ValueError('WIRE_PULL_SAVED_CUTTING_CONTOUR_CONFLICT: '+key)
    # Shared reopen currently compares MARKING polylines/circles, not generic
    # line ink or blind-hole geometry. Do not manufacture unproven operations.
    for p in render.scene.primitives:
        if p.layer=='BLIND_HOLE' or (p.layer=='MARKING' and not isinstance(p,(PolylinePrimitive,CirclePrimitive))):
            raise ValueError('WIRE_PULL_SAVED_PROCESS_UNSUPPORTED: '+key)


def _verify_standard_solid_contact(physical, t):
    """Bounded P1 proof using actual closed-solid triangles, not relief inputs.

    Body/cap pairs separate in their *complete* XZ projections; all other
    pairs separate in Y or Z. Thus no positive-volume overlap can be hidden
    between sampled sections. Positive-area actual coplanar skins prove
    contact (not a coincident bbox or line/point). Unknown topology fails.
    """
    from shapely.ops import unary_union
    from shapely.geometry import box
    from itertools import combinations

    def projected(part, axes, plane=None):
        polygons = []
        for tri in part.world_triangles:
            if plane is not None and not all(_close(p[plane[0]],plane[1]) for p in tri):
                continue
            poly = Polygon([(p[axes[0]],p[axes[1]]) for p in tri])
            if poly.area > 0:
                polygons.append(poly)
        return unary_union(polygons)

    def contact(a,b,axis,coordinate,region=None):
        axes = tuple(i for i in range(3) if i!=axis)
        common = projected(a,axes,(axis,coordinate)).intersection(projected(b,axes,(axis,coordinate)))
        return (common if region is None else common.intersection(region)).area

    body,head,tail,lid = physical.parts
    bounds = {p.part_key:triangle_bounds(p.world_triangles) for p in physical.parts}
    b,l = bounds['box_body'],bounds['lid']
    faces = {f.face_id:f for f in body.mounting_faces}
    xmin,xmax,zmin,front = (faces['left'].world_origin[0]+t,faces['right'].world_origin[0]-t,
                             faces['rear'].world_origin[2]+t,l[2][0])
    bp = projected(body,(0,2))
    evidence = {}
    for cap,side in ((head,1),(tail,0)):
        cb = bounds[cap.part_key]
        if not all(_close(a,e) for a,e in zip(
                (cb[0][0],cb[0][1],cb[2][0],cb[2][1],cb[1][side]),
                (xmin,xmax,zmin,front,b[1][side]))):
            raise ValueError('WIRE_PULL_SAVED_INSERT_CONTACT_MISMATCH: '+cap.part_key)
        if bp.intersection(projected(cap,(0,2))).area > TOL:
            raise ValueError('WIRE_PULL_SAVED_SOLID_PENETRATION: '+cap.part_key)
        contacts = tuple(contact(body,cap,axis,coord) for axis,coord in ((0,xmin),(0,xmax),(2,zmin)))
        contacts += (contact(cap,lid,2,front),)
        if min(contacts)<=TOL:
            raise ValueError('WIRE_PULL_SAVED_INSERT_CONTACT_MISMATCH: '+cap.part_key)
        evidence[cap.part_key] = contacts
    # The other four pairs must be separated along an actual world axis.
    for a,c in combinations(physical.parts,2):
        if a is body and c in (head,tail):
            continue
        ba,bc=bounds[a.part_key],bounds[c.part_key]
        if not any(x[1]<=y[0]+TOL or y[1]<=x[0]+TOL for x,y in zip(ba,bc)):
            raise ValueError('WIRE_PULL_SAVED_SOLID_PENETRATION: '+a.part_key+'/'+c.part_key)
    rail_areas=[]
    for name in ('front_left_return','front_right_return'):
        from .wire_pull_topology import _face_x_extent
        lo,hi = _face_x_extent(faces[name])
        rail_areas.append(contact(body,lid,2,front,box(lo,b[1][0],hi,b[1][1])))
    if min(rail_areas)<=TOL:
        raise ValueError('WIRE_PULL_SAVED_LID_CONTACT_MISMATCH')
    evidence['lid'] = tuple(rail_areas)
    return evidence


def _validate_physical(proposal, renders):
    spec = proposal.spec
    blocker = _endcap_blocker(spec)
    if blocker is not None:
        raise ValueError(blocker)
    # Admit only the specified first-type folded topology, not a Family unlock.
    if (spec.model_name != '拉線箱' or spec.head_form != 'folded' or spec.tail_form != 'folded'
            or spec.head_clearance_mm != 0 or spec.tail_clearance_mm != 0):
        raise ValueError('WIRE_PULL_SAVED_STANDARD_SCOPE_REQUIRED')
    # Existing Family topology + confirmed holes are the single geometry owner.
    bare = resolve(spec)
    physical = confirm_topology(spec, proposal, manual=proposal.manual)
    if (tuple(p.part_key for p in physical.parts) != PART_KEYS
            or tuple(key for key,_ in renders) != PART_KEYS
            or physical.joint_graph != bare.joint_graph
            or any(j.clearance_policy != 'ZERO' or j.clearance_intent != 'ZERO' or j.solver_constraints
                   for j in physical.joints)):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    bounds = triangle_bounds(tuple(tri for part in physical.parts for tri in part.world_triangles))
    if not all(_close(hi-lo,size) for (lo,hi),size in zip(bounds,(spec.width,spec.height,spec.depth))):
        raise ValueError('WIRE_PULL_SAVED_OUTSIDE_MISMATCH')
    body, head, tail, lid = physical.parts
    b,l = triangle_bounds(body.world_triangles),triangle_bounds(lid.world_triangles)
    t=spec.thickness
    if (not all(_close(gap,GAP_MM) for axis in (0,1) for gap in
                (l[axis][0]-b[axis][0],b[axis][1]-l[axis][1]))
            or not _close(l[2][0],b[2][1]) or not _close(l[2][1]-l[2][0],t)):
        raise ValueError('WIRE_PULL_SAVED_LID_CONTACT_MISMATCH')
    _verify_standard_solid_contact(physical, t)
    for part,(key,render) in zip(physical.parts,renders):
        original=bare.part(key)
        material=render.material
        if (part.render_data != render or render.metadata.get('stable_id') != key
                or render.unfolded_topology != original.render_data.unfolded_topology
                or render.unfolded_topology.source != 'WIRE_PULL_EXPLICIT_TOPOLOGY'
                or render.fold_guides != original.render_data.fold_guides
                or render.fold_guides != fold_guides_from_final_scene(render.scene)
                or len(render.fold_guides) != (0 if key=='lid' else 4)
                or render.metadata.get('wire_pull_corner_rules') != original.render_data.metadata.get('wire_pull_corner_rules')
                or not material.is_valid or material.is_empty
                or not material.equals(material_polygon_from_final_scene(render.scene))
                or not original.render_data.material.covers(material)
                or not material.exterior.equals(original.render_data.material.exterior)
                or any(p.layer not in ('CUTTING','BEND','MARKING','BLIND_HOLE') for p in render.scene.primitives)
                or part.mounting_faces != original.mounting_faces
                or not diagnose_world_mesh_triangle_edge_incidence(part.world_triangles).edges_manifold_closed):
            raise ValueError('WIRE_PULL_SAVED_RENDER_SOURCE_CHANGED: '+key)
        if key in ('head','tail'):
            from .wire_pull_topology import _endcap_relief_witness
            witness = _endcap_relief_witness(key, original.render_data, bare.part('box_body'),
                                              original.x_profile, original.y_profile, t)
            if render.metadata.get('wire_pull_corner_rules') != witness:
                raise ValueError('WIRE_PULL_SAVED_ENDCAP_RULE_CHANGED: '+key)
        _validate_process_shapes(render,key)
        # Thickness/removed material readback: no invented bend allowance.
        # For the folded body use its unchanged thick baseline (hinge miters).
        volume=_volume(part.world_triangles)
        expected=_volume(original.world_triangles)-(original.render_data.material.area-material.area)*t
        if volume <= 0 or not isclose(volume,expected,rel_tol=1e-10,abs_tol=TOL):
            raise ValueError('WIRE_PULL_SAVED_THICK_MATERIAL_MISMATCH: '+key)
        verify_manual_marking_output(render)  # preserve existing V1 family gate
    return tuple((key,key+'.dxf',render) for key,render in renders)


def _validate_attached_cover_rows(physical, renders, bare, *, cover_joint, cover_thickness, body_thickness, additional_covers=()):
    """Validate the actual attachment and its canonical physical output rows."""
    keys = tuple(part.part_key for part in physical.parts)
    cover_rows = ((cover_joint, cover_thickness), *additional_covers)
    if (len({joint.subject_part for joint,_ in cover_rows}) != len(cover_rows)
            or any(joint not in physical.joints or joint.subject_part not in keys or joint.target_part not in keys
                   for joint,_ in cover_rows)):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    thicknesses = {joint.subject_part: thickness for joint,thickness in cover_rows}
    if (keys != tuple(part.part_key for part in bare.parts)
            or keys != tuple(key for key, _ in renders) or len(set(keys)) != len(keys)
            or physical.joints != bare.joints or cover_joint not in physical.joints
            or cover_joint.subject_part not in keys or cover_joint.target_part not in keys):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    def triangles(part):
        return part.world_triangles if hasattr(part, 'world_triangles') else part.formed_world_triangles
    for part, (key, render) in zip(physical.parts, renders):
        original = bare.part(key)
        material = render.material
        if (part.render_data is not render or render.metadata.get('stable_id') != key
                or render.unfolded_topology != original.render_data.unfolded_topology
                or render.fold_guides != original.render_data.fold_guides
                or render.fold_guides != fold_guides_from_final_scene(render.scene)
                or render.metadata.get('wire_pull_corner_rules') != original.render_data.metadata.get('wire_pull_corner_rules')
                or part.mounting_faces != original.mounting_faces
                or not material.is_valid or material.is_empty
                or not material.equals(material_polygon_from_final_scene(render.scene))
                or not original.render_data.material.covers(material)
                or not material.exterior.equals(original.render_data.material.exterior)
                or any(p.layer not in ('CUTTING','BEND','MARKING','BLIND_HOLE') for p in render.scene.primitives)
                or not diagnose_world_mesh_triangle_edge_incidence(triangles(part)).edges_manifold_closed):
            raise ValueError('WIRE_PULL_SAVED_RENDER_SOURCE_CHANGED: '+key)
        _validate_process_shapes(render, key)
        thickness = thicknesses.get(key, body_thickness)
        volume = _volume(triangles(part))
        expected = _volume(triangles(original)) - (original.render_data.material.area-material.area)*thickness
        if volume <= 0 or not isclose(volume, expected, rel_tol=1e-10, abs_tol=TOL):
            raise ValueError('WIRE_PULL_SAVED_THICK_MATERIAL_MISMATCH: '+key)
        verify_manual_marking_output(render)
    return tuple((key, key+'.dxf', render) for key, render in renders)



def _saved_independent_cover_rows(snapshot):
    """Qualify only a saved, fully paired two-seat left assembly.

    The v14 owner authenticates and re-solves the source, including the
    individual aperture contacts, clearance, paired through cuts and ink
    conflicts. The workspace uses the same replay qualification,
    but only the saved file inspector/writer can admit an export.
    """
    from . import wire_pull_independent_cover_project as owner

    base, check = owner.validate(snapshot)
    return _independent_cover_rows_from_replay(snapshot, base, check)


def _independent_cover_rows_from_replay(snapshot, base, check):
    """Qualify the existing v14 owner without broadening its two-seat contract."""
    from . import wire_pull_independent_cover_project as owner
    from .wire_pull_independent_cover_fixed_pairs import parse_rows

    record = snapshot['wire_pull_standard'][owner.RECORD]
    ids = check.opening_ids
    if len(ids) != 2 or owner._FIXED not in record:
        raise ValueError(owner.BLOCKER)
    fixed = parse_rows(record[owner._FIXED], ids)
    if set(fixed) != set(ids):
        raise ValueError(owner.BLOCKER)
    proposal = owner._proposal(base)
    inputs = owner._parse_placements(record['placements'], partial=True)
    bare = owner._solve(proposal, inputs, check.source_sha256).geometry
    return _qualify_independent_cover_rows(proposal, bare, check, inputs, 2, owner.BLOCKER)


def _saved_three_independent_cover_rows(snapshot):
    """Qualify confirmed independent sources; v19/v21 remain CHECK-only."""
    from . import wire_pull_three_cover_project as covers
    from . import wire_pull_three_cover_manufacturing_project as owner
    from .wire_pull_independent_cover_project import _proposal

    if snapshot[covers.KEY].get('version') == owner.WITHDRAWAL_VERSION:
        base, inputs, check = owner.validate_withdrawal(snapshot)
        proposal = _proposal(base)
        bare = covers._solve(proposal, inputs, check.source_sha256, three_replay=True).geometry
        return _qualify_independent_cover_rows(proposal, bare, check, inputs, 2, owner.WITHDRAWAL_CHANGED)
    _, cover_source, check = owner.validate(snapshot)
    base, before = covers.validate(cover_source)
    raw = cover_source[covers.KEY][covers.RECORD]
    inputs = covers._parse_placements(raw['placements'], three_replay=True)
    return _qualify_independent_cover_rows(
        _proposal(base), before.geometry, check, inputs, 3, owner.CHANGED,
    )


def _qualify_independent_cover_rows(proposal, bare, check, inputs, expected_count, blocker):
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource
    from ..manufacturing_export import safe_dxf_part_stem

    ids = check.opening_ids
    if len(ids) != expected_count or set(inputs) != set(ids):
        raise ValueError(blocker)
    if (check.clearance_mm is None or check.clearance_mm <= TOL
            or len(check.contact_areas_mm2) != expected_count
            or any(area <= TOL for area in check.contact_areas_mm2)):
        raise ValueError(blocker)
    pairs = check.fixed_pairs
    if (len({pair.group_id for pair in pairs}) != len(pairs)
            or {pair.opening_id for pair in pairs} != set(ids)
            or any(sum(pair.opening_id == key for pair in pairs) < 4 for key in ids)):
        raise ValueError(blocker)
    baseline = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    _validate_physical(proposal, tuple((p.part_key, p.render_data) for p in baseline.parts))
    physical = check.geometry
    cover_keys = tuple('left_independent_cover:' + key for key in ids)
    joints = tuple(AssemblyJoint(key+':left', key, 'box_body', 'inner', 'left',
                   AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.USER_ADDED, direction='-X')
                   for key in cover_keys)
    keys = (*PART_KEYS, *cover_keys)
    if (tuple(p.part_key for p in physical.parts) != keys
            or physical.joints != (*baseline.joints, *joints)):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    renders = tuple((p.part_key, p.render_data) for p in physical.parts)
    for part in physical.parts:
        original = bare.part(part.part_key)
        before = original.render_data.scene.primitives
        after = part.render_data.scene.primitives
        if (any(primitive not in after for primitive in before)
                or tuple(p for p in before if p.layer != 'CUTTING') !=
                   tuple(p for p in after if p.layer != 'CUTTING')
                or (part.part_key in ('head','tail','lid') and part != original)):
            raise ValueError('WIRE_PULL_SAVED_RENDER_SOURCE_CHANGED: '+part.part_key)
    _validate_attached_cover_rows(physical, renders, bare, cover_joint=joints[0],
        cover_thickness=inputs[ids[0]][1], body_thickness=proposal.spec.thickness,
        additional_covers=tuple((joint, inputs[key][1]) for joint, key in zip(joints[1:], ids[1:])))
    stems = tuple(safe_dxf_part_stem(key) for key in keys)
    if (len({stem.casefold() for stem in stems}) != len(keys)
            or any(stem.endswith(('.', ' ')) or any(ord(c) < 32 for c in stem) for stem in stems)):
        raise ValueError('WIRE_PULL_SAVED_DXF_NAME_CONFLICT')
    rows = tuple((key, stem+'.dxf', render) for (key, render), stem in zip(renders, stems))
    return proposal, renders, physical, rows


def _left_pair_is_formal_slot(snapshot):
    """Recognize only the dimensions and process shape authorized by PR-28–30.

    The saved v9 owner has already authenticated and replayed the real source
    before this check. This function limits that replay to the one fixed-pair
    shape with a formal manufacturing definition; it does not qualify generic
    CHECK profiles or introduce a second geometry solver.
    """
    standard = snapshot.get('wire_pull_standard') if isinstance(snapshot, dict) else None
    if not isinstance(standard, dict) or standard.get('version') != 9:
        return False
    row = standard.get('left_fixed_pair_check')
    if not isinstance(row, dict):
        return False
    group = row.get('group_id')
    host = row.get('host_feature')
    cover = row.get('cover_feature')
    if not isinstance(group, str) or not group.strip():
        return False
    if (not isinstance(host, CircleFeature)
            or host.anchor is not FeatureAnchor.ABSOLUTE_FINISHED_FACE
            or host.layer != 'CUTTING' or host.source_type is not None
            or host.source_params
            or type(host.rotation_deg) is not int or host.rotation_deg != 0
            or host.add_centerline
            or isinstance(host.diameter, bool) or not isinstance(host.diameter, (int, float))
            or not _close(host.diameter, 5.3)):
        return False
    if (not isinstance(cover, ProfileFeature)
            or cover.anchor is not FeatureAnchor.ABSOLUTE_FINISHED_FACE
            or cover.layer != 'CUTTING' or cover.source_type is not None
            or cover.source_params
            or type(cover.rotation_deg) is not int or cover.rotation_deg not in (0, 90)
            or cover.layered_profiles
            or cover.points != _slot(9.0, 13.0)):
        return False
    return True


def _validate_left_cover_rows(proposal, renders, physical, fixed, *, snapshot=None):
    from .wire_pull_project import _bare_proposal, _resolve_left_flat_cover_physical, _left_flat_cover_baseline
    spec = proposal.spec
    if (physical is None or fixed is not None or spec.left_flat_cover_thickness_mm is None
            or spec.rear_flat_cover_thickness_mm is not None or _endcap_blocker(spec) is not None
            or spec.model_name != '拉線箱' or spec.head_form != 'folded'
            or spec.tail_form != 'folded' or spec.head_clearance_mm != 0
            or spec.tail_clearance_mm != 0):
        raise ValueError('WIRE_PULL_SAVED_STANDARD_SCOPE_REQUIRED')
    source = _bare_proposal(proposal)
    checked = _resolve_left_flat_cover_physical(source, spec.left_flat_cover_thickness_mm)
    if snapshot is not None and isinstance(snapshot.get('wire_pull_standard'), dict) and snapshot['wire_pull_standard'].get('version') == 9:
        if not _left_pair_is_formal_slot(snapshot):
            raise ValueError('WIRE_PULL_LEFT_PAIR_FORMAL_SLOT_REQUIRED')
        # The Project owner has already replayed both cuts through the same
        # source-bound OVERLAY Joint. Compare its non-cut assembly evidence to
        # the original v4 left-cover solution, then validate the actual v9
        # physical rows, meshes, materials and DXF process shapes below.
        if (tuple(part.part_key for part in physical.parts)
                != tuple(part.part_key for part in checked.parts)
                or physical.joints != checked.joints
                or physical.joint_graph != checked.joint_graph
                or physical.outside_bounds != checked.outside_bounds
                or any(a.mounting_faces != b.mounting_faces
                       for a, b in zip(physical.parts, checked.parts))
                or any(physical.part(key) != checked.part(key)
                       for key in ('head', 'tail', 'lid'))):
            raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    elif physical != checked:
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    bare = _left_flat_cover_baseline(source, spec.left_flat_cover_thickness_mm)
    return _validate_attached_cover_rows(physical, renders, bare,
        cover_joint=checked.joints[-1], cover_thickness=spec.left_flat_cover_thickness_mm, body_thickness=spec.thickness)


def _validate_right_cover_rows(proposal, renders, physical, fixed):
    from .wire_pull_project import _bare_proposal, _resolve_right_flat_cover_physical, _right_flat_cover_baseline
    spec=proposal.spec
    if (physical is None or fixed is not None or spec.right_flat_cover_thickness_mm is None
            or spec.left_flat_cover_thickness_mm is not None or spec.rear_flat_cover_thickness_mm is not None
            or _endcap_blocker(spec) is not None or spec.model_name != '拉線箱'
            or spec.head_form != 'folded' or spec.tail_form != 'folded'
            or spec.head_clearance_mm != 0 or spec.tail_clearance_mm != 0):
        raise ValueError('WIRE_PULL_SAVED_STANDARD_SCOPE_REQUIRED')
    source=_bare_proposal(proposal)
    checked=_resolve_right_flat_cover_physical(source,spec.right_flat_cover_thickness_mm)
    if physical != checked:
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    bare=_right_flat_cover_baseline(source,spec.right_flat_cover_thickness_mm)
    return _validate_attached_cover_rows(physical,renders,bare,cover_joint=checked.joints[-1],
        cover_thickness=spec.right_flat_cover_thickness_mm,body_thickness=spec.thickness)


def _validate_opposed_covers_rows(proposal, renders, physical, fixed):
    from .wire_pull_project import (_bare_proposal, _resolve_both_side_covers,
        _left_flat_cover_baseline, _right_flat_cover_baseline, _merge_opposed_side_covers)
    spec=proposal.spec
    if (physical is None or fixed is not None or spec.rear_flat_cover_thickness_mm is not None
            or spec.left_flat_cover_thickness_mm is None or spec.right_flat_cover_thickness_mm is None
            or _endcap_blocker(spec) is not None or spec.model_name != '拉線箱'
            or spec.head_clearance_mm != 0 or spec.tail_clearance_mm != 0):
        raise ValueError('WIRE_PULL_SAVED_STANDARD_SCOPE_REQUIRED')
    source=_bare_proposal(proposal)
    checked=_resolve_both_side_covers(source,spec.left_flat_cover_thickness_mm,spec.right_flat_cover_thickness_mm)
    if physical != checked:
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    bare=_merge_opposed_side_covers(_left_flat_cover_baseline(source,spec.left_flat_cover_thickness_mm),
        _right_flat_cover_baseline(source,spec.right_flat_cover_thickness_mm))
    joints={joint.subject_part:joint for joint in checked.joints}
    return _validate_attached_cover_rows(physical,renders,bare,
        cover_joint=joints['left_flat_cover'],cover_thickness=spec.left_flat_cover_thickness_mm,
        additional_covers=((joints['right_flat_cover'],spec.right_flat_cover_thickness_mm),),
        body_thickness=spec.thickness)


def _validate_rear_left_cover_rows(proposal, renders, physical, fixed):
    """Qualify the already-replayed v3 rear before adding the left overlay."""
    from ..assembly_joint import ResolvedAssemblyGraph
    from .wire_pull_face_selection import _left_overlay_face, project_left_flat_cover_nominal_dimensions
    from .wire_pull_holes import _face
    from .wire_pull_project import _bare_proposal, _resolved_geometry, _left_flat_cover_joint
    from .wire_pull_topology import _flat_overlay_on_mount_face

    spec = proposal.spec
    if (physical is None or fixed is None or spec.right_flat_cover_thickness_mm is not None
            or spec.rear_flat_cover_thickness_mm is None or spec.left_flat_cover_thickness_mm is None
            or physical.parts[-1].part_key != 'left_flat_cover'):
        raise ValueError('WIRE_PULL_SAVED_STANDARD_SCOPE_REQUIRED')
    if _left_overlay_face(physical) is None:
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    # Replay validated the original v3 before constructing this physical scene.
    # Retain all of its established source, alignment and export checks.
    rear = replace(physical, parts=physical.parts[:-1], joints=physical.joints[:-1])
    rear_proposal = replace(proposal, spec=replace(spec, left_flat_cover_thickness_mm=None))
    _validate_saved_rows(rear_proposal, renders[:-1], rear, fixed)
    rf = _face(rear.part('rear_flat_cover'), 'outer')
    x0, y0, x1, y1 = rf.flat_bounds
    bare = resolve(_bare_proposal(proposal).spec,
        rear_flat_cover=(x1-x0, y1-y0, spec.rear_flat_cover_thickness_mm))
    geometry = _resolved_geometry(bare)
    subset = replace(geometry, parts=geometry.parts[:4], joints=geometry.joints[:4])
    witness = project_left_flat_cover_nominal_dimensions(subset, ('box_body', 'left'))
    left = _flat_overlay_on_mount_face('left_flat_cover', *witness.nominal_size_uv_mm,
        spec.left_flat_cover_thickness_mm, (spec.width, spec.height, spec.depth),
        _face(subset.part('box_body'), 'left'), witness.source_outer_bounds_uv_mm)
    parts = (*bare.parts, left)
    expected = triangle_bounds(tuple(t for part in parts for t in part.world_triangles))
    actual = triangle_bounds(tuple(t for part in physical.parts for t in part.formed_world_triangles))
    if not all(_close(a,b) for axis, expected_axis in zip(actual,expected)
               for a,b in zip(axis,expected_axis)):
        raise ValueError('WIRE_PULL_SAVED_OUTSIDE_MISMATCH')
    baseline = replace(bare, parts=parts,
        joint_graph=ResolvedAssemblyGraph(tuple(p.part_key for p in parts),
                                          (*bare.joints, _left_flat_cover_joint())),
        outside_bounds=expected)
    return _validate_attached_cover_rows(physical, renders, baseline,
        cover_joint=physical.joints[-2], cover_thickness=spec.rear_flat_cover_thickness_mm,
        additional_covers=((physical.joints[-1], spec.left_flat_cover_thickness_mm),),
        body_thickness=spec.thickness)


def _validate_enabled_side_seal_rows(snapshot, physical, renders):
    from .wire_pull_left_seal_project import validate
    from .wire_pull_project import _bare_proposal, _left_flat_cover_baseline, _right_flat_cover_baseline

    base,proposal,solved,check = validate(snapshot)
    side='left' if snapshot['wire_pull_standard']['version']==12 else 'right'
    original,base_renders,base_physical,base_fixed = _restore_project(base, return_fixed_holes=True)
    # A seal never upgrades the existing cover or fixed-pair qualification.
    _validate_saved_rows(original, base_renders, base_physical, base_fixed, snapshot=base)
    if (not check.pairs or physical != solved or physical.joints != base_physical.joints
            or physical.joint_graph != base_physical.joint_graph
            or physical.outside_bounds != base_physical.outside_bounds):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    # Validate all actual output rows and finished material against the
    # established canonical left cover, after the source-aware seal replay.
    thickness = getattr(proposal.spec,side+'_flat_cover_thickness_mm')
    baseline_owner = _left_flat_cover_baseline if side=='left' else _right_flat_cover_baseline
    baseline = baseline_owner(_bare_proposal(proposal), thickness)
    return _validate_attached_cover_rows(physical, renders, baseline,
        cover_joint=baseline.joints[-1], cover_thickness=thickness,
        body_thickness=proposal.spec.thickness)


def _validate_enabled_rear_seal_rows(snapshot, proposal, physical, renders, fixed):
    """The confirmed rear v3 still owns all original fixed-pair qualification."""
    from .wire_pull_rear_seal_project import validate
    from .wire_pull_project import _bare_proposal
    from .wire_pull_holes import _face

    base, (original, original_renders, original_physical, original_fixed), seal, enabled = validate(snapshot)
    original_rows = _validate_saved_rows(original, original_renders, original_physical, original_fixed, snapshot=base)
    if not enabled:
        if (physical != original_physical or renders != original_renders
                or proposal != original or fixed != original_fixed):
            raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
        return original_rows
    def bounds(geometry):
        return triangle_bounds(tuple(t for part in geometry.parts for t in part.formed_world_triangles))
    if (proposal != original or fixed != original_fixed
            or physical != seal.geometry
            or physical.joints != original_physical.joints
            or bounds(physical) != bounds(original_physical)
            or tuple(m.feature.diameter for m in seal.members) != (13., 16., 13., 16.)):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')

    cover = original_physical.part('rear_flat_cover')
    x0, y0, x1, y1 = _face(cover, 'outer').flat_bounds
    spec = original.spec
    bare = resolve(_bare_proposal(original).spec,
                   rear_flat_cover=(x1-x0, y1-y0, spec.rear_flat_cover_thickness_mm))
    joint = next(j for j in original_physical.joints if j.joint_id == original_fixed.joint_id)
    return _validate_attached_cover_rows(physical, renders, bare,
        cover_joint=joint, cover_thickness=spec.rear_flat_cover_thickness_mm,
        body_thickness=spec.thickness)


def _validate_saved_rows(proposal, renders, physical, fixed, *, snapshot=None):
    """Use the established saved-source checks; do not admit detached previews."""
    if _has_left_split_opening_source(proposal):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY")
    # _read has already authenticated and replayed this persisted v9 source.
    # Circular cover pairs remain CHECK-only; do not misclassify their cut
    # as an unverified overlay contact gap.
    standard = snapshot.get('wire_pull_standard') if isinstance(snapshot, dict) else None
    if isinstance(standard, dict) and standard.get('version') == 18:
        return _head_fastener_manufacturing_rows(
            snapshot, proposal=proposal, renders=renders, physical=physical,
        )
    # V17 adds only source-bound, operator-confirmed fixed-band CHECK inputs
    # around the already validated v16 overlay. It never grants output.
    if isinstance(standard, dict) and standard.get('version') == 17:
        raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY')
    # _read has already authenticated and replayed v16 through its Project owner.
    # Preserve its physical rows for diagnosis, but never classify this CHECK as
    # an unrelated rear-cover joint failure or grant formal export permission.
    if isinstance(standard, dict) and standard.get('version') in (16,20):
        raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY')
    if isinstance(standard, dict) and standard.get('version') == 15:
        return _validate_enabled_rear_seal_rows(snapshot, proposal, physical, renders, fixed)
    if isinstance(standard, dict) and standard.get('version') in (12,13):
        from .wire_pull_left_seal_project import saved_manufacturing_base
        base, enabled = saved_manufacturing_base(snapshot)
        if enabled:
            return _validate_enabled_side_seal_rows(snapshot, physical, renders)
        # Restore returned the original physical rows, but the writer still
        # binds the transaction to the outer project and its fingerprint.
        snapshot = base
        standard = snapshot['wire_pull_standard']
    if isinstance(standard, dict) and standard.get('version') == 9:
        pair = standard.get('left_fixed_pair_check')
        if isinstance(pair, dict) and isinstance(pair.get('cover_feature'), CircleFeature):
            raise ValueError('WIRE_PULL_LEFT_PAIR_CHECK_ONLY')
        if not _left_pair_is_formal_slot(snapshot):
            raise ValueError('WIRE_PULL_LEFT_PAIR_FORMAL_SLOT_REQUIRED')
    if (physical is not None and proposal.spec.left_flat_cover_thickness_mm is not None
            and proposal.spec.rear_flat_cover_thickness_mm is None):
        from .wire_pull_project import _side_flat_cover_contact_skins, _verified_manual_side_circle_gaps
        from .wire_pull_holes import _face
        body=physical.part('box_body')
        face=_face(body,'left')
        _,inner=_side_flat_cover_contact_skins(body,physical.part('left_flat_cover'),face.world_origin[0],-1)
        if _verified_manual_side_circle_gaps(proposal,body,face,inner,allow_untyped=True).area > TOL:
            raise ValueError('WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED')
    if (proposal.spec.rear_flat_cover_thickness_mm is not None
            and proposal.spec.left_flat_cover_thickness_mm is not None):
        return _validate_rear_left_cover_rows(proposal, renders, physical, fixed)
    if proposal.spec.right_flat_cover_thickness_mm is not None and proposal.spec.left_flat_cover_thickness_mm is not None:
        return _validate_opposed_covers_rows(proposal, renders, physical, fixed)
    if proposal.spec.right_flat_cover_thickness_mm is not None:
        return _validate_right_cover_rows(proposal, renders, physical, fixed)
    if proposal.spec.left_flat_cover_thickness_mm is not None:
        return _validate_left_cover_rows(proposal, renders, physical, fixed, snapshot=snapshot)
    if fixed is None:
        # Restore has already distinguished a bare v1 project from an installed
        # cover. A rear opening alone is not an installed cover or a cover joint.
        if physical is not None or proposal.spec.rear_flat_cover_thickness_mm is not None:
            raise ValueError("WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED")
        return _validate_physical(proposal, renders)
    from .wire_pull_holes import LEFT_OPENING
    if any(f.source_type == LEFT_OPENING for _, features in proposal.manual for f in features):
        # Fixed rear pairs authorize the rear-cover part. They do not certify
        # an independent cut on the left physical face.
        raise ValueError("WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED")
    from .wire_pull_project import _bare_proposal
    from .wire_pull_topology import REAR_FLAT_COVER_KEY
    from .wire_pull_holes import _face

    spec = proposal.spec
    if physical is None or _endcap_blocker(spec) is not None or (
            spec.model_name != '拉線箱' or spec.head_clearance_mm != 0 or spec.tail_clearance_mm != 0):
        raise ValueError('WIRE_PULL_SAVED_STANDARD_SCOPE_REQUIRED')
    # Restore has already checked exact owner/joint, performed the same closed
    # assembled contact proof after cutting, and regenerated every saved fixed
    # pair on its actual host and cover. Its immutable ordered parts own the
    # output rows. No caller-supplied geometry or approval flag enters here.
    cover = physical.part(REAR_FLAT_COVER_KEY)
    host = physical.part('box_body')
    rear_face = _face(host, 'rear')
    cover_face = _face(cover, 'outer')
    bounds = triangle_bounds(tuple(t for part in physical.parts for t in part.formed_world_triangles))
    if (not all(_close(hi-lo,size) for (lo,hi),size in zip(bounds,(spec.width,spec.height,spec.depth)))
            or not fixed.members or len(fixed.members) % 2):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    for a,b in zip(fixed.members[::2], fixed.members[1::2]):
        if (a.group_id != b.group_id
                or (a.part_key,a.face_id,b.part_key,b.face_id)
                   != (host.part_key,rear_face.face_id,cover.part_key,cover_face.face_id)
                or not all(abs(sum((x-y)*v for x,y,v in zip(a.world,b.world,axis))) <= TOL
                           for axis in (rear_face.u_direction,rear_face.v_direction))):
            raise ValueError('WIRE_PULL_REAR_FIXED_SAVED_ALIGNMENT_MISMATCH')

    geometric_spec = _bare_proposal(proposal).spec
    x0,y0,x1,y1 = cover_face.flat_bounds
    bare = resolve(geometric_spec, rear_flat_cover=(x1-x0,y1-y0,spec.rear_flat_cover_thickness_mm))
    return _validate_attached_cover_rows(physical, renders, bare,
        cover_joint=next(j for j in physical.joints if j.subject_part == cover.part_key),
        cover_thickness=spec.rear_flat_cover_thickness_mm, body_thickness=spec.thickness)


def _head_fastener_manufacturing_rows(snapshot, *, proposal=None, renders=None, physical=None):
    """Requalify the exact head-only v18 source through its Project owner."""
    from .wire_pull_head_tail_fastener_manufacturing_project import saved_export_rows

    saved_proposal, saved_renders, saved_physical, rows = saved_export_rows(snapshot)
    if ((proposal is not None and proposal != saved_proposal)
            or (renders is not None and renders != saved_renders)
            or (physical is not None and physical != saved_physical)):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    return rows



def _row_signature(rows):
    return tuple((key,name,tuple(render.scene.primitives),render.material.wkb,
                  render.fold_guides,render.unfolded_topology,repr(render.metadata))
                 for key,name,render in rows)


@dataclass(frozen=True, init=False)
class _SavedProjectRows:
    """Private, transaction-local source check, never a reusable qualification."""
    path: Path
    digest: str
    rows: tuple
    signature: tuple
    operator_guard: object
    composed_geometry: object
    split_blocker: str | None

    def __init__(self, project_path, expected_source_sha256, operator_guard=None):
        if operator_guard is not None and not callable(operator_guard):
            raise TypeError('WHD_PRECOMMIT_SOURCE_GUARD_INVALID')
        if (not isinstance(expected_source_sha256,str) or len(expected_source_sha256)!=64
                or any(c not in '0123456789abcdef' for c in expected_source_sha256)):
            raise ValueError('WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED')
        path=Path(project_path).absolute()
        digest, proposal, renders, snapshot, physical, fixed, scoped_rows = _read_for_saved_export(path,expected_source_sha256)
        rows=(scoped_rows if scoped_rows is not None else
              _validate_saved_rows(proposal,renders,physical,fixed,snapshot=snapshot))
        object.__setattr__(self,'path',path)
        object.__setattr__(self,'digest',digest)
        object.__setattr__(self,'rows',rows)
        object.__setattr__(self,'signature',_row_signature(rows))
        object.__setattr__(self,'operator_guard',operator_guard)
        geometry = None
        if _uses_composed_scoped_output(snapshot, scoped_rows):
            from .wire_pull_project import _resolved_geometry
            geometry = _resolved_geometry(physical)
        object.__setattr__(self, 'composed_geometry', geometry)
        split_blocker = (
            'WIRE_PULL_HEAD_TAIL_FASTENER_COMPOSED_DXF_REQUIRED'
            if snapshot.get('wire_pull_standard', {}).get('version') == 18 else None
        )
        if snapshot.get('wire_pull_standard', {}).get('version') in (22, 27):
            from .wire_pull_three_cover_manufacturing_project import COMPOSED_REQUIRED
            split_blocker = COMPOSED_REQUIRED
        if snapshot.get('wire_pull_standard', {}).get('version') == 24:
            from .wire_pull_dual_endcap_fastener_manufacturing_project import COMPOSED_REQUIRED
            split_blocker = COMPOSED_REQUIRED
        if snapshot.get('wire_pull_standard', {}).get('version') == 29:
            from .wire_pull_opposed_right_seal_manufacturing_project import COMPOSED_REQUIRED
            split_blocker = COMPOSED_REQUIRED
        if snapshot.get('wire_pull_standard', {}).get('version') in (26, 31, 33):
            split_blocker = 'WIRE_PULL_MIXED_STRIP_COMPOSED_DXF_REQUIRED'
        if snapshot.get('wire_pull_standard', {}).get('version') == 39:
            split_blocker = 'WIRE_PULL_RIGHT_FULL_PAIRS_COMPOSED_DXF_REQUIRED'
        if snapshot.get('wire_pull_standard', {}).get('version') == 35:
            from .wire_pull_folded_cover_manufacturing_project import COMPOSED_REQUIRED
            split_blocker = COMPOSED_REQUIRED
        object.__setattr__(self, 'split_blocker', split_blocker)
        self.assert_current()

    def assert_rows(self, rows):
        if (len(rows)!=len(self.rows) or _row_signature(rows)!=self.signature
                or any(a[2] is not b[2] for a,b in zip(rows,self.rows))):
            raise ValueError('WIRE_PULL_SAVED_EXPORT_ROWS_CHANGED')
        self.assert_current()

    def verified_composed_parts(self, geometry):
        if (geometry is None or geometry is not self.composed_geometry
                or tuple(p.part_key for p in geometry.parts) != tuple(key for key, _, _ in self.rows)
                or any(p.render_data is not render for p, (_, _, render) in zip(geometry.parts, self.rows))):
            raise ValueError('WIRE_PULL_SAVED_COMPOSED_SOURCE_MISMATCH')
        self.assert_rows(self.rows)
        return tuple((key, render) for key, _, render in self.rows)

    def assert_current(self):
        if self.operator_guard is not None:
            self.operator_guard()
        if sha256(self.path.read_bytes()).hexdigest()!=self.digest:
            raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
        if _row_signature(self.rows)!=self.signature:
            raise ValueError('WIRE_PULL_SAVED_EXPORT_ROWS_CHANGED')


def save_composed(project_path, output_path, *, expected_source_sha256, overwrite=False, pre_commit_guard=None):
    from ..composed_panel_dxf import save_composed_panel_dxf
    from ..manufacturing_export import require_dxf_overwrite_boolean
    require_dxf_overwrite_boolean(overwrite)
    source = _SavedProjectRows(project_path, expected_source_sha256, pre_commit_guard)
    if source.composed_geometry is None:
        raise ValueError('WIRE_PULL_SAVED_COMPOSED_SOURCE_UNSUPPORTED')
    return save_composed_panel_dxf(
        (('拉線箱', source.composed_geometry),), output_path, overwrite=overwrite,
        pre_commit_guard=source.assert_current, _wire_pull_saved_source=source,
    )


def save(project_path, output_dir, *, expected_source_sha256, overwrite=False, pre_commit_guard=None):
    from .. import manufacturing_export
    from ..dxf_serialization import save_scene_dxf
    manufacturing_export.require_dxf_overwrite_boolean(overwrite)
    source=_SavedProjectRows(project_path,expected_source_sha256,pre_commit_guard)
    if source.split_blocker is not None:
        raise ValueError(source.split_blocker)
    # Reuse the original stage, writer, independent reopen and rollback. No
    # generic caller render is ever relabeled as manufacturing_verified.
    return manufacturing_export._save_resolved_rows_atomic(
        source.rows,output_dir,overwrite=overwrite,verify_all_staged=True,
        save_part_render_data_dxf=lambda render,target,*,overwrite:
            manufacturing_export.save_part_render_data_dxf(render.scene,target,
                serializer=save_scene_dxf,overwrite=overwrite),
        pre_commit_guard=source.assert_current,guard_during_atomic_move=True,
        _wire_pull_saved_source=source,
    )
