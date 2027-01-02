"""Explicit manufacture confirmation of a saved single-left Fold pair."""
from copy import deepcopy
from pathlib import Path

from ..assembly_joint import AssemblyJoint
from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_pair_project import RECORD as CHECK_RECORD
from .wire_pull_folded_cover_pair_project import VERSION as CHECK_VERSION
from .wire_pull_folded_cover_pair_project import validate as validate_check
from .wire_pull_folded_cover_project import _digest, project_check_view
from .wire_pull_head_tail_flat_cover_project import _require_current
from .wire_pull_project import KEY, _strict_record

VERSION = 35
RECORD = 'left_folded_cover_manufacturing'
FORM = 'confirmed_left_folded_overlay_pair_v1'
COMPOSED_REQUIRED = 'WIRE_PULL_FOLDED_PAIR_COMPOSED_DXF_REQUIRED'
_PREFIX = 'WIRE_PULL_FOLDED_PAIR_MANUFACTURING_'
_IDENTITY = ('box_body', 'left')
_COVER = 'left-folded-cover'
_FIELDS = ('form', 'check_source_sha256', 'pair_record_sha256',
           'identity', 'group_id', 'overlay_joint', 'record_sha256')


def _confirmable(snapshot):
    if (not isinstance(snapshot, dict) or not isinstance(snapshot.get(KEY), dict)
            or type(snapshot[KEY].get('version')) is not int
            or snapshot[KEY]['version'] != CHECK_VERSION):
        raise ValueError(_PREFIX + 'CHECK_SOURCE_REQUIRED')
    check = snapshot[KEY].get(CHECK_RECORD)
    if not isinstance(check, dict) or not {'record_sha256', 'group_id', 'overlay_joint'} <= check.keys():
        raise ValueError(_PREFIX + 'CHECK_SOURCE_REQUIRED')
    return check


def _rows(base, check_row):
    stock_source, cut = validate_check(base)
    proposal, stock_view, bounds = project_check_view(stock_source)
    geometry = cut.geometry
    joints = tuple(j for j in geometry.joints if j.subject_part == _COVER)
    if (len(joints) != 1 or joints[0].to_dict() != check_row['overlay_joint']
            or cut.group_id != check_row['group_id']):
        raise ValueError(_PREFIX + 'OVERLAY_CHANGED')
    renders = tuple((p.part_key, p.render_data) for p in geometry.parts)
    if tuple(k for k, _ in renders) != ('box_body', 'head', 'tail', 'lid', _COVER):
        raise ValueError('WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED')
    from .wire_pull_saved_export import _validate_attached_cover_rows
    result = _validate_attached_cover_rows(
        geometry, renders, stock_view.geometry, cover_joint=joints[0],
        cover_thickness=stock_source[KEY]['folded_cover_check']['thickness'],
        body_thickness=proposal.spec.thickness,
    )
    return proposal, renders, geometry, result, bounds


def validate(snapshot):
    current = deepcopy(_decode(snapshot))
    _strict_record(current, ('model', KEY))
    standard = current[KEY]
    if (not isinstance(standard, dict) or type(standard.get('version')) is not int
            or standard['version'] != VERSION):
        raise ValueError(_PREFIX + 'PROJECT_REQUIRED')
    row = _strict_record(standard.pop(RECORD, None), _FIELDS)
    if (row['form'] != FORM or row['identity'] != list(_IDENTITY)
            or row['record_sha256'] != _digest({k: v for k, v in row.items()
                                               if k != 'record_sha256'})):
        raise ValueError(_PREFIX + 'RECORD_CHANGED')
    standard['version'] = CHECK_VERSION
    check = _confirmable(current)
    if (row['check_source_sha256'] != _digest(current)
            or row['pair_record_sha256'] != check['record_sha256']
            or row['group_id'] != check['group_id']
            or row['overlay_joint'] != check['overlay_joint']):
        raise ValueError(_PREFIX + 'CHECK_SOURCE_CHANGED')
    return current, _rows(current, check)


def confirm(project_path, *, expected_source_sha256, identity, group_id,
            overlay_joint, manufacturing_confirmed):
    """Save no derived geometry; authorize only the selected, saved v34 pair."""
    if manufacturing_confirmed is not True:
        raise ValueError(_PREFIX + 'CONFIRMATION_REQUIRED')
    if identity != _IDENTITY:
        raise ValueError(_PREFIX + 'FACE_REQUIRED')
    if (type(expected_source_sha256) is not str or len(expected_source_sha256) != 64
            or any(c not in '0123456789abcdef' for c in expected_source_sha256)):
        raise ValueError('WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED')
    from .wire_pull_saved_export import _read_project_file
    path = Path(project_path)
    loaded_digest, base = _read_project_file(path, expected_source_sha256)
    check = _confirmable(base)
    if (not isinstance(overlay_joint, AssemblyJoint)
            or overlay_joint.to_dict() != check['overlay_joint']
            or group_id != check['group_id']):
        raise ValueError(_PREFIX + 'OVERLAY_CHANGED')
    row = {
        'form': FORM, 'check_source_sha256': _digest(base),
        'pair_record_sha256': check['record_sha256'],
        'identity': list(_IDENTITY), 'group_id': group_id,
        'overlay_joint': overlay_joint.to_dict(),
    }
    row['record_sha256'] = _digest(row)
    result = deepcopy(base)
    result[KEY].update(version=VERSION, **{RECORD: row})
    validate(result)
    _read_project_file(path, loaded_digest)
    return result


def saved_export_rows(snapshot):
    return validate(snapshot)[1][:4]


def project_workspace(snapshot):
    """Project the same qualified parts and real formed envelope for Main."""
    from ..assembly_geometry_primitives import triangle_bounds
    from ..manufacturing_contracts import (
        ManufacturingCacheReceipt, ManufacturingDiagnosticsResult, ManufacturingEffects,
        ManufacturingMutationResult, ManufacturingResolveResult,
    )
    _, (proposal, _, geometry, _, opening_bounds) = validate(snapshot)
    bounds = triangle_bounds(tuple(t for p in geometry.parts for t in p.formed_world_triangles))
    result = ManufacturingResolveResult(
        geometry, ManufacturingDiagnosticsResult(), ManufacturingMutationResult(),
        ManufacturingEffects(), ManufacturingCacheReceipt())
    return proposal, result, opening_bounds, (*tuple(hi-lo for lo, hi in bounds), proposal.spec.thickness)


def withdraw(snapshot, *, expected_snapshot):
    _require_current(snapshot, expected_snapshot)
    return validate(_decode(_encode(snapshot)))[0]


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Revalidate an already confirmed pair without authorizing a new one."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    checked, _ = validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        checked, expected_snapshot=checked, defaults=defaults, anchor_faces=anchor_faces,
    )
    row = deepcopy(snapshot[KEY][RECORD])
    row['check_source_sha256'] = _digest(edited)
    row['pair_record_sha256'] = edited[KEY][CHECK_RECORD]['record_sha256']
    row['record_sha256'] = _digest({k: v for k, v in row.items() if k != 'record_sha256'})
    result = deepcopy(edited)
    result[KEY].update(version=VERSION, **{RECORD: row})
    validate(result)
    return proposal, result
