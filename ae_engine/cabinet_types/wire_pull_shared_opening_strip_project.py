"""Source-only persistence for the two-cover shared left opening CHECK."""

from copy import deepcopy
from dataclasses import asdict
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY, _strict_record, normalize_wire_pull_project_snapshot
from .wire_pull_shared_opening_strip_check import StripScrewPlacement, resolve_left_shared_opening_strip_check

VERSION = 11
_RECORD = 'left_shared_opening_strip_check'
_FIELDS = ('base_sha256', 'seam_u', 'strip_thickness_mm', 'cover_thickness_mm', 'screws')
_SCREW_FIELDS = tuple(StripScrewPlacement.__dataclass_fields__)
_HOST = ('box_body', 'left')


def _base(snapshot):
    _strict_record(snapshot, ('model', KEY))
    raw = deepcopy(snapshot[KEY])
    if not isinstance(raw, dict) or raw.get('version') != VERSION:
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_REQUIRED')
    row = raw.pop(_RECORD, None)
    fields = tuple('seam_v' if field=='seam_u' else field for field in _FIELDS) \
        if isinstance(row,dict) and 'seam_v' in row else _FIELDS
    row = _strict_record(row, fields)
    raw['version'] = 1
    base = {'model': snapshot['model'], KEY: raw}
    canonical = normalize_wire_pull_project_snapshot(base)
    if canonical != base or row['base_sha256'] != _digest(canonical):
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
    return canonical, row


def _require_two_covers(screws):
    if (not isinstance(screws, (tuple, list))
            or any(not isinstance(screw, StripScrewPlacement)
                   or type(screw.cover_index) is not int for screw in screws)
            or {screw.cover_index for screw in screws} != {0, 1}):
        raise ValueError('WIRE_PULL_SHARED_STRIP_TWO_COVER_SCREWS_REQUIRED')
    return tuple(screws)


def confirm(snapshot, *, expected_snapshot, identity, strip_thickness_mm,
            cover_thickness_mm, screws, seam_u=None, seam_v=None):
    if snapshot != expected_snapshot:
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
    if identity != _HOST:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SOURCE_REQUIRED')
    if snapshot.get(KEY, {}).get('version') == VERSION:
        base, _ = _base(snapshot)
    else:
        base = normalize_wire_pull_project_snapshot(snapshot)
        if base != snapshot or base[KEY]['version'] != 1:
            raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_REQUIRED')
    screws = _require_two_covers(screws)
    view = resolve_left_shared_opening_strip_check(base, identity=identity, seam_u=seam_u, seam_v=seam_v,
        strip_thickness_mm=strip_thickness_mm, cover_thickness_mm=cover_thickness_mm, screws=screws)
    source = deepcopy(base)
    source[KEY].update(version=VERSION, **{_RECORD: {
        'base_sha256': _digest(base), **({'seam_u': seam_u} if seam_v is None else {'seam_v': seam_v}),
        'strip_thickness_mm': strip_thickness_mm, 'cover_thickness_mm': cover_thickness_mm,
        'screws': [asdict(screw) for screw in screws],
    }})
    return source, view


def _replay(base, row):
    if not isinstance(row['screws'], list):
        raise ValueError('WIRE_PULL_SHARED_STRIP_TWO_COVER_SCREWS_REQUIRED')
    screws = tuple(StripScrewPlacement(**_strict_record(screw, _SCREW_FIELDS)) for screw in row['screws'])
    return resolve_left_shared_opening_strip_check(base, identity=_HOST, seam_u=row.get('seam_u'), seam_v=row.get('seam_v'),
        strip_thickness_mm=row['strip_thickness_mm'], cover_thickness_mm=row['cover_thickness_mm'],
        screws=_require_two_covers(screws))



def _fold_owner_source(snapshot):
    base, row = _base(snapshot)
    return base, row, _replay(base, row)


def _reconfirm_fold_owner(base, row):
    screws = tuple(StripScrewPlacement(**_strict_record(screw, _SCREW_FIELDS))
                   for screw in row['screws'])
    return confirm(base, expected_snapshot=base, identity=_HOST,
                   seam_u=row.get('seam_u'), seam_v=row.get('seam_v'),
                   strip_thickness_mm=row['strip_thickness_mm'],
                   cover_thickness_mm=row['cover_thickness_mm'], screws=screws)


def _original_fold_admission(snapshot):
    # Reuse the saved writer's actual qualification; never infer from version.
    try:
        _saved_export_rows(snapshot)
    except ValueError as exc:
        if str(exc) != 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY':
            raise
        return False
    return True


def _edit_shared_parent_fold(snapshot, part_key, axis, operator_rows, *,
                             opening_bounds, validate_owner, reconfirm_owner,
                             error_prefix, admission=None):
    from .wire_pull_project import _edit_verified_parent_fold_source

    original = deepcopy(snapshot)
    base, row, before = validate_owner(original)
    updated = _edit_verified_parent_fold_source(base, part_key, axis, operator_rows,
                                               opening_bounds=opening_bounds, error_prefix=error_prefix)
    if updated == base:
        if snapshot != original or _digest(snapshot) != _digest(original):
            raise ValueError(error_prefix + 'SOURCE_CHANGED')
        return deepcopy(original)
    candidate, after = reconfirm_owner(updated, row)
    if (before.identity != after.identity or before.opening_uv != after.opening_uv
            or before.seam_u != after.seam_u or before.seam_v != after.seam_v
            or before.screw_pairs != after.screw_pairs
            or before.end_contacts != after.end_contacts
            or before.seat_contact_areas != after.seat_contact_areas
            or any(a.part_key != b.part_key or a.world_triangles != b.world_triangles
                   or not a.render_data.material.equals_exact(b.render_data.material, 0.)
                   for a, b in zip((before.strip, *before.covers),
                                   (after.strip, *after.covers), strict=True))):
        raise ValueError(error_prefix + 'FOLD_PHYSICAL_SOURCE_CHANGED')
    if admission is not None and admission(original) != admission(candidate):
        raise ValueError(error_prefix + 'FOLD_ADMISSION_CHANGED')
    if snapshot != original or _digest(snapshot) != _digest(original):
        raise ValueError(error_prefix + 'SOURCE_CHANGED')
    return candidate


def edit_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    return _edit_shared_parent_fold(
        snapshot, part_key, axis, operator_rows, opening_bounds=opening_bounds,
        validate_owner=_fold_owner_source, reconfirm_owner=_reconfirm_fold_owner,
        error_prefix='WIRE_PULL_SHARED_STRIP_PROJECT_', admission=_original_fold_admission)


def project_view(snapshot):
    base, row = _base(snapshot)
    return _replay(base, row)


def withdraw(snapshot):
    base, row = _base(snapshot)
    _replay(base, row)
    return base


def _assembled_source(snapshot):
    from dataclasses import replace
    from ..assembly_geometry_primitives import triangle_bounds
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph
    from .wire_pull_holes import confirm_topology
    from .wire_pull_project import project_wire_pull_opening_controls

    if (isinstance(snapshot, dict) and isinstance(snapshot.get(KEY), dict)
            and snapshot[KEY].get('version') == 40):
        from .wire_pull_shared_opening_strip_profile_project import validate
        base, check = validate(snapshot)
        row = snapshot[KEY]['left_shared_opening_strip_profile_check']
    else:
        base, row = _base(snapshot)
        check = _replay(base, row)
    proposal, bounds = project_wire_pull_opening_controls(base)
    original = confirm_topology(proposal.spec,proposal,manual=proposal.manual)
    parts = (*original.parts,*check.covers,check.strip)
    seat_joints = tuple(AssemblyJoint(
        cover.part_key+':strip-seat',cover.part_key,check.strip.part_key,
        'inner','seat',AssemblyJointRelation.OVERLAY,
        source=AssemblyJointSource.FAMILY_GEOMETRY,direction='-X',
    ) for cover in check.covers)
    graph = ResolvedAssemblyGraph(tuple(p.part_key for p in parts),(*original.joints,*seat_joints))
    assembly = replace(original,parts=parts,joint_graph=graph,
                       outside_bounds=triangle_bounds(tuple(t for p in parts for t in p.world_triangles)))
    return row, check, proposal, original, assembly, bounds


def _verify_saved_v_terminals(check, original):
    from .wire_pull_holes import _world
    from .wire_pull_topology import TOL

    body = original.part(_HOST[0])
    host = next((face for face in body.mounting_faces if face.face_id==_HOST[1]),None)
    error = 'WIRE_PULL_SHARED_STRIP_TERMINAL_SOURCE_CHANGED'
    if host is None or check.identity!=_HOST or len(check.end_contacts)!=2:
        raise ValueError(error)
    low,_,high,_ = check.opening_uv
    for contact,name,coordinate,sign in zip(check.end_contacts,('u_min','u_max'),(low,high),(1.,-1.)):
        n = tuple(sign*component for component in host.u_direction)
        expected = _world(host,coordinate,check.seam_v)
        body_face,strip_face = contact.locator_region,contact.attached_region
        if (contact.locator_part_id!=body.part_key or contact.attached_part_id!=check.strip.part_key
                or body_face.part_id!=body.part_key or strip_face.part_id!=check.strip.part_key
                or body_face.region_id!='left_opening:'+name or strip_face.region_id!='terminal:'+name
                or body_face.outward_normal!=n or strip_face.outward_normal!=tuple(-v for v in n)
                or contact.locator_outward_normal!=n or contact.attached_outward_normal!=tuple(-v for v in n)
                or body_face.provenance.get('mount_face')!='box_body/left'
                or strip_face.provenance.get('mount_face')!='box_body/left'
                or not contact.evidence.get('overlap_area',0)>TOL
                or any(abs(sum((q-p)*v for p,q,v in zip(expected,point,n)))>TOL
                       for point in (body_face.supporting_plane[0],strip_face.supporting_plane[0],
                                     contact.contact_plane[0],*contact.overlap_world))):
            raise ValueError(error)


def _saved_export_rows(snapshot):
    """Only the existing canonical, saved assembly can qualify in this path."""
    from itertools import combinations
    from ..assembly_geometry_primitives import triangle_bounds
    from .wire_pull_saved_export import _validate_physical, _validate_process_shapes, verify_manual_marking_output

    row, check, proposal, original, assembly, _ = _assembled_source(snapshot)
    if (len(check.end_contacts)!=2 or any(
            (r['cover_slot_width_mm'],r['cover_slot_length_mm'],r['strip_diameter_mm'])!=(9.,13.,5.3)
            or r['cover_slot_rotation_deg'] not in (0,90)
            for r in row['screws'])):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY')

    if 'seam_v' in row:
        _verify_saved_v_terminals(check,original)

    original_parts = {p.part_key for p in original.parts}
    extras = (*check.covers,check.strip)
    # The strip and original body have the stronger continuous through-cut
    # proof in canonical replay. For every other new pair a full-axis separation
    # is sufficient, including legal tangency at the existing seat planes.
    bounds = {p.part_key:triangle_bounds(p.world_triangles) for p in assembly.parts}
    for a,b in combinations(bounds, 2):
        if {a,b} <= original_parts or {a,b}=={'box_body',check.strip.part_key}:
            continue
        if not any(a_hi<=b_lo or b_hi<=a_lo
                   for (a_lo,a_hi),(b_lo,b_hi) in zip(bounds[a],bounds[b])):
            raise ValueError('WIRE_PULL_SHARED_STRIP_ASSEMBLY_CLEARANCE_UNPROVEN')

    renders = tuple((p.part_key,p.render_data) for p in assembly.parts)
    base_rows = _validate_physical(proposal,tuple((p.part_key,p.render_data) for p in original.parts))
    new_rows = []
    for part in extras:
        key,render = part.part_key,part.render_data
        _validate_process_shapes(render,key)
        verify_manual_marking_output(render)
        new_rows.append((key,key+'.dxf',render))
    return proposal, renders, assembly, (*base_rows,*new_rows)


def workspace_view(snapshot):
    """Project the persisted proof into the ordinary view."""
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    from .wire_pull_project import _resolved_geometry

    _, _, proposal, _, assembly, bounds = _assembled_source(snapshot)
    warning = 'WIRE_PULL_SHARED_STRIP_SAVED_EXPORT_REQUIRES_VALIDATION'
    result = ManufacturingResolveResult(_resolved_geometry(assembly),
        ManufacturingDiagnosticsResult(warnings=(warning,)),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt())
    return proposal,result,bounds


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Edit the original box, retaining the validated strip recipe and status."""
    from .wire_pull_project import propose_wire_pull_hole_defaults
    from . import wire_pull_shared_opening_strip_profile_project as explicit

    is_explicit = snapshot[KEY]['version'] == explicit.VERSION
    if is_explicit:
        from ..contracts import FoldProfileSegment
        base, _ = explicit.validate(snapshot)
        row = snapshot[KEY][explicit.RECORD]
        extra = {'profile': tuple(FoldProfileSegment(**segment) for segment in row['profile'])}
        confirm_owner = explicit.confirm
    else:
        base = withdraw(snapshot)
        row = snapshot[KEY][_RECORD]
        extra = {}
        confirm_owner = confirm

    def qualification(source):
        try:
            _saved_export_rows(source)
        except ValueError as exc:
            return str(exc)
        return None

    previous_blocker = None if is_explicit else qualification(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    candidate, _ = confirm_owner(
        edited, expected_snapshot=edited, identity=_HOST,
        seam_u=row.get('seam_u'), seam_v=row.get('seam_v'),
        strip_thickness_mm=row['strip_thickness_mm'],
        cover_thickness_mm=row['cover_thickness_mm'],
        screws=tuple(StripScrewPlacement(**screw) for screw in row['screws']),
        **extra,
    )
    if not is_explicit and qualification(candidate) != previous_blocker:
        raise ValueError('WIRE_PULL_SHARED_STRIP_DEFAULTS_QUALIFICATION_CHANGED')
    return proposal, candidate
