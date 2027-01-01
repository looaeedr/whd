"""Independent overlay source transaction; saved export is separately validated."""
from copy import deepcopy
from dataclasses import dataclass, field, replace

from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_independent_cover_check import _parse_placements, _solve
from .wire_pull_project import KEY, _restore_project, _strict_record, normalize_wire_pull_project_snapshot

VERSION = 14
RECORD = 'left_independent_cover_check'
BLOCKER = 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'
SAVED_EXPORT_REQUIRES_VALIDATION = 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_SAVED_EXPORT_REQUIRES_VALIDATION'
_CHANGED = 'WIRE_PULL_INDEPENDENT_COVER_SOURCE_CHANGED'
_FIXED = 'ordinary_fixed_pairs'


def _require_current(snapshot, expected_snapshot):
    if expected_snapshot is None or _encode(snapshot) != _encode(expected_snapshot):
        raise ValueError('WIRE_PULL_PROJECT_SOURCE_CHANGED')


def _proposal(base):
    _strict_record(base, ('model', KEY))
    if not isinstance(base[KEY], dict) or base[KEY].get('version') != 1:
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_SPLIT_SOURCE_REQUIRED')
    proposal, _, physical = _restore_project(base)
    if physical is not None or _encode(base) != _encode(normalize_wire_pull_project_snapshot(base)):
        raise ValueError(_CHANGED)
    return proposal


def _rows(inputs, check):
    return [[key, list(inputs[key][0]), inputs[key][1]] for key in check.opening_ids]


def _pack(base, rows, fixed_rows=()):
    result = deepcopy(base)
    body = {'base_sha256': _digest(base), 'placements': rows}
    if fixed_rows:
        body[_FIXED] = fixed_rows
    result[KEY]['version'] = VERSION
    result[KEY][RECORD] = {**body, 'record_sha256': _digest(body)}
    return result


def confirm(snapshot, *, expected_snapshot, identity, placements):
    _require_current(snapshot, expected_snapshot)
    if identity != ('box_body', 'left'):
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_FACE_REQUIRED')
    base = _decode(snapshot)
    proposal = _proposal(base)
    inputs = _parse_placements(placements)
    return _pack(base, _rows(inputs, _solve(proposal, inputs, _digest(base))))


def validate(snapshot):
    base = deepcopy(_decode(snapshot))
    _strict_record(base, ('model', KEY))
    raw = base[KEY]
    if not isinstance(raw, dict) or raw.get('version') != VERSION:
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    fields = ('base_sha256', 'placements', 'record_sha256')
    if isinstance(row,dict) and _FIXED in row:
        fields = (*fields,_FIXED)
    _strict_record(row,fields)
    raw['version'] = 1
    digest = _digest(base)
    if (row['base_sha256'] != digest or row['record_sha256'] != _digest(
            {k:v for k,v in row.items() if k!='record_sha256'})):
        raise ValueError(_CHANGED)
    proposal = _proposal(base)
    inputs = _parse_placements(row['placements'], partial=True)
    fixed_rows = row.get(_FIXED,())
    if _FIXED in row:
        from .wire_pull_independent_cover_fixed_pairs import parse_rows,canonical_rows
        parsed = parse_rows(fixed_rows,tuple(inputs))
        if fixed_rows!=canonical_rows(parsed,tuple(inputs)):
            raise ValueError(_CHANGED)
    check = _solve(proposal, inputs, digest, fixed_rows=fixed_rows)
    if row['placements'] != _rows(inputs, check):
        raise ValueError(_CHANGED)
    return base, check


@dataclass(frozen=True)
class _SelectionSource:
    """In-memory view evidence from the v14 replay owner, never saved or exported."""
    opening_ids: tuple[str, ...]
    source_sha256: str
    parts: tuple = field(repr=False)
    joints: tuple = field(repr=False)


def _selection_view(check):
    geometry = check.geometry
    source = _SelectionSource(check.opening_ids, check.source_sha256,
                              geometry.parts, geometry.joints)
    return replace(check, geometry=replace(geometry, diagnostics=(*geometry.diagnostics, source)))


def is_independent_cover_selection_scene(geometry):
    """Recognize only the actual source-owned v14 view, not guessed part names.

    The source owner already proved opening identity, contact and clearance.
    Reuse that exact scene rather than re-solving or borrowing a v1 mesh.
    """
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource
    from .wire_pull_topology import MountFace

    sources = tuple(item for item in (geometry.diagnostics or ()) if isinstance(item, _SelectionSource))
    if len(sources) != 1:
        return False
    source = sources[0]
    ids = source.opening_ids
    if (len(ids) not in (1, 2) or len(set(ids)) != len(ids)
            or geometry.parts != source.parts or geometry.joints != source.joints):
        return False
    keys = tuple('left_independent_cover:' + key for key in ids)
    if {p.part_key for p in geometry.parts} != {'box_body', 'head', 'tail', 'lid', *keys}:
        return False
    host_faces = tuple(f for f in geometry.part('box_body').mounting_faces
                       if isinstance(f, MountFace) and (f.part_key, f.face_id) == ('box_body', 'left'))
    if len(host_faces) != 1 or host_faces[0].outward_normal != (-1, 0, 0):
        return False
    for key in keys:
        part = geometry.part(key)
        joint = AssemblyJoint(key+':left', key, 'box_body', 'inner', 'left',
                              AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.USER_ADDED, direction='-X')
        if geometry.joints_for(key) != (joint,) or not part.formed_world_triangles:
            return False
        faces = part.mounting_faces
        if (len(faces) != 1 or not isinstance(faces[0], MountFace)
                or (faces[0].part_key, faces[0].face_id, faces[0].outward_normal) != (key, 'outer', (-1, 0, 0))):
            return False
    return True


def project_view(snapshot):
    return _selection_view(validate(snapshot)[1])


def withdraw(snapshot, *, expected_snapshot, opening_id):
    _require_current(snapshot, expected_snapshot)
    base, check = validate(snapshot)
    if opening_id not in check.opening_ids:
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_OPENING_IDS_CHANGED')
    rows = [deepcopy(row) for row in _decode(snapshot)[KEY][RECORD]['placements'] if row[0] != opening_id]
    fixed_rows = [deepcopy(row) for row in _decode(snapshot)[KEY][RECORD].get(_FIXED,())
                  if row[0]!=opening_id]
    result = _pack(base, rows, fixed_rows) if rows else base
    if rows:
        validate(result)
    return result



def confirm_fixed_pairs(snapshot, *, expected_snapshot, identity, opening_id,
                        corner_centers_uv, first_rotation_deg):
    """Confirm one explicit ordinary perimeter, not a saved export receipt."""
    _require_current(snapshot,expected_snapshot)
    if identity!=('box_body','left'):
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_FIXED_FACE_REQUIRED')
    base,check=validate(snapshot)
    from .wire_pull_independent_cover_fixed_pairs import parse_rows,canonical_rows
    row = deepcopy(_decode(snapshot)[KEY][RECORD])
    current = row.get(_FIXED,())
    inputs = parse_rows(current,check.opening_ids) if current else {}
    inputs.update(parse_rows(((opening_id,corner_centers_uv,first_rotation_deg),),check.opening_ids))
    result = _pack(base,row['placements'],canonical_rows(inputs,check.opening_ids))
    validate(result)
    return result


def workspace_view(snapshot):
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    from .wire_pull_project import project_wire_pull_opening_controls

    from .wire_pull_saved_export import _independent_cover_rows_from_replay

    base, check = validate(snapshot)
    # This is still a workspace snapshot (possibly a staged preview). Reuse
    # the same qualification as saved export without granting a file receipt.
    try:
        _independent_cover_rows_from_replay(_decode(snapshot), base, check)
    except ValueError as exc:
        warning = str(exc)
    else:
        warning = SAVED_EXPORT_REQUIRES_VALIDATION
    check = _selection_view(check)
    proposal, bounds = project_wire_pull_opening_controls(base)
    return proposal, ManufacturingResolveResult(check.geometry,
        ManufacturingDiagnosticsResult(warnings=(warning,)), ManufacturingMutationResult(),
        ManufacturingEffects(), ManufacturingCacheReceipt()), bounds


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Edit the original board while keeping the saved cover and pair owners."""
    from .wire_pull_project import propose_wire_pull_hole_defaults
    from .wire_pull_saved_export import _independent_cover_rows_from_replay

    base, before = validate(snapshot)
    row = _decode(snapshot)[KEY][RECORD]
    fixed_rows = row.get(_FIXED, ())
    has_all_pairs = (len(before.opening_ids) == 2
                     and {item[0] for item in fixed_rows} == set(before.opening_ids))
    if has_all_pairs:
        _independent_cover_rows_from_replay(snapshot, base, before)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    result = _pack(edited, deepcopy(row['placements']), deepcopy(fixed_rows))
    _, after = validate(result)
    if (after.opening_ids != before.opening_ids
            or after.fixed_pairs != before.fixed_pairs
            or after.geometry.joints != before.geometry.joints):
        raise ValueError(_CHANGED)
    if has_all_pairs:
        _independent_cover_rows_from_replay(result, edited, after)
    return proposal, result
