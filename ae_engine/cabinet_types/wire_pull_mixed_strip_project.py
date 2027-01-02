"""Persist the confirmed mixed layout as source only, never as manufacturing admission."""
from copy import deepcopy

from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_mixed_strip_junction_check import resolve
from .wire_pull_project import KEY, normalize_wire_pull_project_snapshot

VERSION = 25
RECORD = 'left_mixed_u_strip_check'
BLOCKER = 'WIRE_PULL_MIXED_U_STRIP_CHECK_ONLY'
_PREFIX = 'WIRE_PULL_MIXED_U_STRIP_PROJECT_'
_FORM = 'left_shared_opening_mixed_u_strip_check'
_IDENTITY = ('box_body', 'left')
_OPERANDS = ('seam_u', 'seam_v', 'strip_thickness_mm', 'priority', 'screw_rows')
_FIELDS = {'form', 'identity', 'base_sha256', 'record_sha256', 'part_keys', 'seat_keys', *_OPERANDS}


def _same_source(snapshot, expected):
    if (snapshot is None or expected is None
            or _encode(snapshot) != _encode(expected)
            or _digest(snapshot) != _digest(expected)):
        raise ValueError(_PREFIX + 'SOURCE_CHANGED')


def _identity_witness(view):
    return {
        'part_keys': [part.part_key for part in (*view.strips, *view.covers)],
        'seat_keys': [[seat.strip_id, seat.cover_id] for seat in view.cover_seats],
    }


def _replay(base, row):
    if row['identity'] != list(_IDENTITY):
        raise ValueError(_PREFIX + 'FACE_REQUIRED')
    if type(row['screw_rows']) is not list:
        raise ValueError(_PREFIX + 'SCREWS_REQUIRED')
    return resolve(base, identity=_IDENTITY, **{key: row[key] for key in _OPERANDS})


def validate(snapshot):
    decoded = deepcopy(_decode(snapshot))
    if type(decoded) is not dict or decoded.keys() != {'model', KEY}:
        raise ValueError(_PREFIX + 'PROJECT_REQUIRED')
    raw = decoded[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError(_PREFIX + 'PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    if type(row) is not dict or row.keys() != _FIELDS:
        raise ValueError(_PREFIX + 'SCHEMA_INVALID')
    if (row['form'] != _FORM
            or row['record_sha256'] != _digest({key: value for key, value in row.items() if key != 'record_sha256'})):
        raise ValueError(_PREFIX + 'RECORD_CHANGED')
    raw['version'] = 1
    if row['base_sha256'] != _digest(decoded):
        raise ValueError(_PREFIX + 'SOURCE_CHANGED')
    # resolve restores and validates the actual v1 aperture and physical
    # source before deriving this record's seven detached sheets.
    view = _replay(decoded, row)
    if any(row[key] != value for key, value in _identity_witness(view).items()):
        raise ValueError(_PREFIX + 'PHYSICAL_IDENTITY_CHANGED')
    return decoded, view


def confirm(snapshot, *, expected_snapshot, identity, seam_u, seam_v,
            strip_thickness_mm, priority=None, screw_rows=()):
    _same_source(snapshot, expected_snapshot)
    if identity != _IDENTITY:
        raise ValueError(_PREFIX + 'FACE_REQUIRED')
    raw = snapshot.get(KEY)
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != 1:
        raise ValueError(_PREFIX + 'PROJECT_REQUIRED')
    base = normalize_wire_pull_project_snapshot(snapshot)
    if _encode(base) != _encode(snapshot):
        raise ValueError(_PREFIX + 'SOURCE_CHANGED')
    if type(screw_rows) not in (list, tuple):
        raise ValueError(_PREFIX + 'SCREWS_REQUIRED')
    row = dict(form=_FORM, identity=list(identity), base_sha256=_digest(base),
               seam_u=seam_u, seam_v=seam_v, strip_thickness_mm=strip_thickness_mm,
               priority=priority, screw_rows=deepcopy(list(screw_rows)))
    view = _replay(base, row)
    row.update(_identity_witness(view))
    row['record_sha256'] = _digest(row)
    updated = deepcopy(base)
    updated[KEY].update(version=VERSION, **{RECORD: row})
    return updated, view


def change_priority(snapshot, *, expected_snapshot, priority):
    """Rebuild one saved CHECK from its original aperture, never by moving old holes."""
    _same_source(snapshot, expected_snapshot)
    if priority is not None and (type(priority) is not str or priority not in ('u', 'v')):
        raise ValueError(_PREFIX + 'PRIORITY_INVALID')
    base, current = validate(snapshot)
    row = _decode(snapshot)[KEY][RECORD]
    if priority == row['priority']:
        return deepcopy(snapshot), current
    if row['screw_rows']:
        # The same branch keys name different physical material after a
        # direction change. Do not discard, inherit, or remap any authored pair.
        raise ValueError(_PREFIX + 'PAIRS_REQUIRE_WITHDRAWAL')
    return confirm(base, expected_snapshot=base, identity=_IDENTITY,
                   seam_u=row['seam_u'], seam_v=row['seam_v'],
                   strip_thickness_mm=row['strip_thickness_mm'], priority=priority)


def change_seam(snapshot, *, expected_snapshot, axis, position):
    """Rebuild one authored seam on the exact saved unpaired CHECK source."""
    _same_source(snapshot, expected_snapshot)
    if axis not in ('u', 'v') or type(axis) is not str:
        raise ValueError(_PREFIX + 'SEAM_AXIS_INVALID')
    from math import isfinite
    if type(position) not in (int, float) or not isfinite(position):
        raise ValueError(_PREFIX + 'SEAM_POSITION_INVALID')
    base, current = validate(snapshot)
    row = _decode(snapshot)[KEY][RECORD]
    key = 'seam_' + axis
    if position == row[key]:
        return deepcopy(snapshot), current
    if row['screw_rows']:
        raise ValueError(_PREFIX + 'PAIRS_REQUIRE_WITHDRAWAL')
    return confirm(base, expected_snapshot=base, identity=_IDENTITY,
                   seam_u=position if axis == 'u' else row['seam_u'],
                   seam_v=position if axis == 'v' else row['seam_v'],
                   strip_thickness_mm=row['strip_thickness_mm'], priority=row['priority'])


def edit_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    """Edit the original panel through P1; rederive only this saved CHECK.

    Original split identity, authored seam and pair/contact evidence are
    mandatory. Neither the prior CHECK geometry nor its digest authorizes a
    replacement; the existing confirm owner replays the edited base.
    """
    from .wire_pull_project import _edit_verified_parent_fold_source

    original_snapshot = deepcopy(_decode(snapshot))
    base, previous = validate(original_snapshot)
    updated = _edit_verified_parent_fold_source(base, part_key, axis, operator_rows,
                                               opening_bounds=opening_bounds, error_prefix=_PREFIX)
    if updated == base:
        _same_source(snapshot, original_snapshot)
        return deepcopy(snapshot)
    row = original_snapshot[KEY][RECORD]
    candidate, view = confirm(updated, expected_snapshot=updated, identity=_IDENTITY,
                              **{key: row[key] for key in _OPERANDS})
    _require_same_fold_physical_source(previous, view)
    _same_source(snapshot, original_snapshot)
    return candidate


def _require_same_fold_physical_source(previous, view):
    # The parent and the authored replacement use the same physical checks.
    if (_identity_witness(view) != _identity_witness(previous)
            or view.opening_uv != previous.opening_uv
            or view.screw_pairs != previous.screw_pairs
            or view.cover_seats != previous.cover_seats
            or view.host_contacts != previous.host_contacts
            or view.junction_contacts != previous.junction_contacts):
        raise ValueError(_PREFIX + 'FOLD_PHYSICAL_SOURCE_CHANGED')


def _edit_derived_fold_source(snapshot, part_key, axis, operator_rows, *,
                              opening_bounds, validate_owner, rebuild_owner):
    """Edit the validated U parent, then replay the existing CHECK owner."""
    original_snapshot = deepcopy(_decode(snapshot))
    source, previous = validate_owner(original_snapshot)
    updated = edit_fold_source(source, part_key, axis, operator_rows,
                               opening_bounds=opening_bounds)
    if updated == source:
        _same_source(snapshot, original_snapshot)
        return deepcopy(snapshot)
    candidate, view = rebuild_owner(updated, original_snapshot)
    _require_same_fold_physical_source(previous, view)
    _same_source(snapshot, original_snapshot)
    return candidate


def project_view(snapshot):
    return validate(snapshot)[1]


def withdraw(snapshot, *, expected_snapshot):
    _same_source(snapshot, expected_snapshot)
    return validate(snapshot)[0]


def workspace_view(snapshot):
    """Use the common visual geometry; never pass CHECK to the formal resolver."""
    base, check = validate(snapshot)
    return _project_workspace(base, check)


def _project_workspace(base, check):
    """Share the assembly projection, preserving the resolved CHECK owner."""
    from dataclasses import replace

    from ..assembly_geometry_primitives import triangle_bounds
    from ..assembly_joint import (
        AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph,
    )
    from ..manufacturing_contracts import (
        ManufacturingCacheReceipt, ManufacturingDiagnosticsResult, ManufacturingEffects,
        ManufacturingMutationResult, ManufacturingResolveResult,
    )
    from .wire_pull_holes import confirm_topology
    from .wire_pull_project import _resolved_geometry, project_wire_pull_opening_controls

    proposal, bounds = project_wire_pull_opening_controls(base)
    original = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    parts = (*original.parts, *check.strips, *check.covers)
    seat_joints = tuple(AssemblyJoint(
        f'{seat.cover_id}:mixed-seat:{seat.strip_id}', seat.cover_id, seat.strip_id,
        'inner', 'seat', AssemblyJointRelation.OVERLAY,
        source=AssemblyJointSource.FAMILY_GEOMETRY, direction='-X',
    ) for seat in check.cover_seats)
    graph = ResolvedAssemblyGraph(tuple(part.part_key for part in parts), (*original.joints, *seat_joints))
    envelope = triangle_bounds(tuple(triangle for part in parts for triangle in part.world_triangles))
    assembly = replace(original, parts=parts, joint_graph=graph, outside_bounds=envelope)
    result = ManufacturingResolveResult(
        _resolved_geometry(assembly), ManufacturingDiagnosticsResult(warnings=(check.warning_code,)),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
    )
    return proposal, result, bounds, (*(high-low for low, high in envelope), proposal.spec.thickness)


def _same_detached_geometry(prior, current):
    return all(getattr(prior, key) == getattr(current, key) for key in (
        'opening_uv', 'primary_axis', 'span_intervals_uv', 'strips', 'covers',
        'cover_seats', 'host_contacts', 'junction_contacts', 'screw_pairs',
    ))


def _replay_hole_defaults_with_views(snapshot, *, defaults, anchor_faces):
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, prior = validate(snapshot)
    row = snapshot[KEY][RECORD]
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    candidate, current = confirm(
        edited, expected_snapshot=edited, identity=_IDENTITY,
        **{key: row[key] for key in _OPERANDS},
    )
    if not _same_detached_geometry(prior, current):
        raise ValueError(_PREFIX + 'PHYSICAL_IDENTITY_CHANGED')
    return proposal, candidate, prior, current


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    proposal, candidate, _, _ = _replay_hole_defaults_with_views(
        snapshot, defaults=defaults, anchor_faces=anchor_faces,
    )
    return proposal, candidate
