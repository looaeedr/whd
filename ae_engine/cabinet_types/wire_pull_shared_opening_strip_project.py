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
    row = _strict_record(raw.pop(_RECORD, None), _FIELDS)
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


def confirm(snapshot, *, expected_snapshot, identity, seam_u, strip_thickness_mm,
            cover_thickness_mm, screws):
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
    view = resolve_left_shared_opening_strip_check(base, identity=identity, seam_u=seam_u,
        strip_thickness_mm=strip_thickness_mm, cover_thickness_mm=cover_thickness_mm, screws=screws)
    source = deepcopy(base)
    source[KEY].update(version=VERSION, **{_RECORD: {
        'base_sha256': _digest(base), 'seam_u': seam_u,
        'strip_thickness_mm': strip_thickness_mm, 'cover_thickness_mm': cover_thickness_mm,
        'screws': [asdict(screw) for screw in screws],
    }})
    return source, view


def _replay(base, row):
    if not isinstance(row['screws'], list):
        raise ValueError('WIRE_PULL_SHARED_STRIP_TWO_COVER_SCREWS_REQUIRED')
    screws = tuple(StripScrewPlacement(**_strict_record(screw, _SCREW_FIELDS)) for screw in row['screws'])
    return resolve_left_shared_opening_strip_check(base, identity=_HOST, seam_u=row['seam_u'],
        strip_thickness_mm=row['strip_thickness_mm'], cover_thickness_mm=row['cover_thickness_mm'],
        screws=_require_two_covers(screws))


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

    _, check, proposal, _, assembly, bounds = _assembled_source(snapshot)
    result = ManufacturingResolveResult(_resolved_geometry(assembly),
        ManufacturingDiagnosticsResult(warnings=(
            'WIRE_PULL_SHARED_STRIP_SAVED_EXPORT_REQUIRES_VALIDATION',
        )),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt())
    return proposal,result,bounds
