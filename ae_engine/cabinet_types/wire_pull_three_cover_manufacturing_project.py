"""Explicit source-only manufacturing confirmation for three independent covers."""
from copy import deepcopy

from ..project_feature_codec import _decode
from . import wire_pull_three_cover_fixed_pair_project as paired
from . import wire_pull_three_cover_project as covers
from .wire_pull_folded_cover_project import _digest
from .wire_pull_independent_cover_check import _parse_placements, _solve
from .wire_pull_independent_cover_project import _proposal, _require_current
from .wire_pull_project import KEY, _strict_record

VERSION = 22
RECORD = 'left_three_independent_cover_manufacturing'
FORM = 'confirmed_three_independent_cover_paired_cut_v1'
COMPOSED_REQUIRED = 'WIRE_PULL_THREE_INDEPENDENT_COVER_COMPOSED_DXF_REQUIRED'
CHANGED = 'WIRE_PULL_THREE_INDEPENDENT_COVER_MANUFACTURING_SOURCE_CHANGED'
HOST = ('box_body', 'left')
WITHDRAWAL_VERSION = 27
WITHDRAWAL_RECORD = 'left_independent_cover_single_withdrawal'
WITHDRAWAL_FORM = 'confirmed_one_withdrawal_from_three_v1'
WITHDRAWAL_CHANGED = 'WIRE_PULL_INDEPENDENT_COVER_WITHDRAWAL_SOURCE_CHANGED'


def validate(snapshot):
    check_source = deepcopy(_decode(snapshot))
    _strict_record(check_source, ('model', KEY))
    raw = check_source[KEY]
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw.get('version') != VERSION:
        raise ValueError('WIRE_PULL_THREE_INDEPENDENT_COVER_MANUFACTURING_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    _strict_record(row, ('confirmed_check_sha256', 'host_identity', 'form', 'record_sha256'))
    raw['version'] = paired.VERSION
    if (row['host_identity'] != list(HOST) or row['form'] != FORM
            or row['confirmed_check_sha256'] != _digest(check_source)
            or row['record_sha256'] != _digest({k:v for k,v in row.items() if k!='record_sha256'})):
        raise ValueError(CHANGED)
    cover_source, replayed = paired.validate(check_source)
    return check_source, cover_source, replayed


def confirm(snapshot, *, expected_snapshot, identity, manufacturing_confirmed):
    _require_current(snapshot, expected_snapshot)
    if identity != HOST:
        raise ValueError('WIRE_PULL_THREE_INDEPENDENT_COVER_MANUFACTURING_FACE_REQUIRED')
    if manufacturing_confirmed is not True:
        raise ValueError('WIRE_PULL_THREE_INDEPENDENT_COVER_MANUFACTURING_CONFIRMATION_REQUIRED')
    check_source = _decode(snapshot)
    row = {'confirmed_check_sha256': _digest(check_source), 'host_identity': list(HOST), 'form': FORM}
    result = deepcopy(check_source)
    result[KEY]['version'] = VERSION
    result[KEY][RECORD] = {**row, 'record_sha256': _digest(row)}
    from .wire_pull_saved_export import _saved_three_independent_cover_rows
    _saved_three_independent_cover_rows(result)
    return result


def withdraw(snapshot, *, expected_snapshot):
    _require_current(snapshot, expected_snapshot)
    check_source, _, _ = validate(snapshot)
    return check_source

def project_withdrawal(snapshot, *, expected_snapshot, opening_id, include_envelope=False):
    """Project one removal from the saved formal source without altering admission."""
    _require_current(snapshot, expected_snapshot)
    base, _, check = _reduced_source(snapshot, opening_id)
    if include_envelope:
        return check, covers._envelope(check.geometry, _proposal(base).spec.thickness)
    return check


def _reduced_source(snapshot, opening_id):
    checked, installed, before = validate(snapshot)
    if type(opening_id) is not str or opening_id not in before.opening_ids:
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_OPENING_IDS_CHANGED')
    base, _ = covers.validate(installed)
    placements = _parse_placements(installed[KEY][covers.RECORD]['placements'], three_replay=True)
    del placements[opening_id]
    retained_rows = [row for row in checked[KEY][paired.RECORD]['pairs'] if row[0] != opening_id]
    result = _solve(_proposal(base), placements, _digest(base), three_replay=True,
                    fixed_rows=retained_rows, retained_pairs_preview=True)
    removed = 'left_independent_cover:' + opening_id
    if (result.opening_ids != tuple(key for key in before.opening_ids if key != opening_id)
            or result.fixed_pairs != tuple(pair for pair in before.fixed_pairs if pair.opening_id != opening_id)
            or result.geometry.joints != tuple(joint for joint in before.geometry.joints if joint.subject_part != removed)
            or tuple(part.part_key for part in result.geometry.parts)
               != tuple(part.part_key for part in before.geometry.parts if part.part_key != removed)
            or any(part != before.geometry.part(part.part_key)
                   for part in result.geometry.parts if part.part_key != 'box_body')):
        raise ValueError(CHANGED)
    return base, placements, result


def validate_withdrawal(snapshot):
    original = deepcopy(_decode(snapshot))
    _strict_record(original, ('model', KEY))
    raw = original[KEY]
    if (not isinstance(raw, dict) or type(raw.get('version')) is not int
            or raw['version'] != WITHDRAWAL_VERSION):
        raise ValueError(WITHDRAWAL_CHANGED)
    row = raw.pop(WITHDRAWAL_RECORD, None)
    _strict_record(row, ('formal_source_sha256', 'opening_id', 'form', 'record_sha256'))
    raw['version'] = VERSION
    if (row['form'] != WITHDRAWAL_FORM
            or row['record_sha256'] != _digest({k: v for k, v in row.items() if k != 'record_sha256'})
            or row['formal_source_sha256'] != _digest(original)):
        raise ValueError(WITHDRAWAL_CHANGED)
    return _reduced_source(original, row['opening_id'])


def confirm_withdrawal(snapshot, *, expected_snapshot, opening_id, withdrawal_confirmed):
    """Record the exact formal v22 source and selected withdrawal; never store geometry."""
    _require_current(snapshot, expected_snapshot)
    if withdrawal_confirmed is not True:
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_WITHDRAWAL_CONFIRMATION_REQUIRED')
    result = deepcopy(_decode(snapshot))
    raw = result.get(KEY)
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError(WITHDRAWAL_CHANGED)
    row = {'formal_source_sha256': _digest(result), 'opening_id': opening_id, 'form': WITHDRAWAL_FORM}
    raw['version'] = WITHDRAWAL_VERSION
    raw[WITHDRAWAL_RECORD] = {**row, 'record_sha256': _digest(row)}
    from .wire_pull_saved_export import _saved_three_independent_cover_rows
    _saved_three_independent_cover_rows(result)
    return result


def _require_same_pairs(before, after, blocker):
    if (before.opening_ids != after.opening_ids
            or before.fixed_pairs != after.fixed_pairs
            or before.geometry.joints != after.geometry.joints):
        raise ValueError(blocker)


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Revalidate only existing signed-off pair and withdrawal sources."""
    from .wire_pull_project import propose_wire_pull_hole_defaults
    from .wire_pull_saved_export import _saved_three_independent_cover_rows

    _saved_three_independent_cover_rows(snapshot)
    if snapshot[KEY]["version"] == WITHDRAWAL_VERSION:
        _, _, before = validate_withdrawal(snapshot)
        original = deepcopy(snapshot)
        row = original[KEY].pop(WITHDRAWAL_RECORD)
        original[KEY]["version"] = VERSION
        proposal, edited = propose_wire_pull_hole_defaults(
            original, expected_snapshot=original, defaults=defaults, anchor_faces=anchor_faces,
        )
        row["formal_source_sha256"] = _digest(edited)
        row["record_sha256"] = _digest({k: v for k, v in row.items() if k != "record_sha256"})
        result = deepcopy(edited)
        result[KEY]["version"] = WITHDRAWAL_VERSION
        result[KEY][WITHDRAWAL_RECORD] = row
        _, _, after = validate_withdrawal(result)
        _require_same_pairs(before, after, WITHDRAWAL_CHANGED)
    else:
        checked, _, before = validate(snapshot)
        proposal, edited = propose_wire_pull_hole_defaults(
            checked, expected_snapshot=checked, defaults=defaults, anchor_faces=anchor_faces,
        )
        row = deepcopy(snapshot[KEY][RECORD])
        row["confirmed_check_sha256"] = _digest(edited)
        row["record_sha256"] = _digest({k: v for k, v in row.items() if k != "record_sha256"})
        result = deepcopy(edited)
        result[KEY]["version"] = VERSION
        result[KEY][RECORD] = row
        _, _, after = validate(result)
        _require_same_pairs(before, after, CHANGED)
    _saved_three_independent_cover_rows(result)
    return proposal, result
