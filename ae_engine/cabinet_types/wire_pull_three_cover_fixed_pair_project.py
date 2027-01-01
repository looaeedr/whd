"""Source-only confirmation of ordinary pairs on three independent covers."""
from copy import deepcopy

from ..project_feature_codec import _decode
from . import wire_pull_three_cover_project as covers
from .wire_pull_folded_cover_project import _digest
from .wire_pull_independent_cover_check import _parse_placements, _solve
from .wire_pull_independent_cover_fixed_pairs import canonical_rows, parse_rows
from .wire_pull_independent_cover_project import _proposal, _require_current
from .wire_pull_project import KEY, _strict_record

VERSION = 21
RECORD = 'left_three_independent_cover_fixed_pairs_check'
BLOCKER = 'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVER_FIXED_PAIRS_CHECK_ONLY'
_SOURCE = 'WIRE_PULL_THREE_COVER_FIXED_PAIR_SOURCE_CHANGED'
_FACE = 'WIRE_PULL_THREE_COVER_FIXED_PAIR_FACE_REQUIRED'
_ALL = 'WIRE_PULL_THREE_COVER_FIXED_PAIR_ALL_COVERS_REQUIRED'
_HOST = ('box_body', 'left')


def _canonical_pairs(pair_rows, source_ids, active_ids):
    if len(source_ids) != 3 or tuple(active_ids) != tuple(source_ids):
        raise ValueError(_ALL)
    inputs = parse_rows(pair_rows, source_ids)
    if set(inputs) != set(source_ids):
        raise ValueError(_ALL)
    return canonical_rows(inputs, source_ids)


def _as_v19(snapshot):
    result = deepcopy(_decode(snapshot))
    _strict_record(result, ('model', KEY))
    raw = result[KEY]
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw.get('version') != VERSION:
        raise ValueError('WIRE_PULL_THREE_COVER_FIXED_PAIR_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    _strict_record(row, ('cover_source_sha256', 'host_identity', 'pairs', 'record_sha256'))
    raw['version'] = covers.VERSION
    return result, row


def validate(snapshot):
    original, row = _as_v19(snapshot)
    if row['host_identity'] != list(_HOST):
        raise ValueError(_FACE)
    base, before = covers.validate(original)
    raw = original[KEY][covers.RECORD]
    rows = _canonical_pairs(row['pairs'], raw['opening_ids'], before.opening_ids)
    expected = {**row}
    recorded_digest = expected.pop('record_sha256')
    if rows != row['pairs'] or row['cover_source_sha256'] != _digest(original) or recorded_digest != _digest(expected):
        raise ValueError(_SOURCE)
    placements = _parse_placements(raw['placements'], three_replay=True)
    result = _solve(_proposal(base), placements, _digest(base), three_replay=True, fixed_rows=rows)
    if result.opening_ids != before.opening_ids or result.geometry.joints != before.geometry.joints:
        raise ValueError(_SOURCE)
    return original, result


def confirm(snapshot, *, expected_snapshot, identity, pair_rows):
    _require_current(snapshot, expected_snapshot)
    if identity != _HOST:
        raise ValueError(_FACE)
    original = _decode(snapshot)
    _, before = covers.validate(original)
    raw = original[KEY][covers.RECORD]
    rows = _canonical_pairs(pair_rows, raw['opening_ids'], before.opening_ids)
    row = {'cover_source_sha256': _digest(original), 'host_identity': list(_HOST), 'pairs': rows}
    result = deepcopy(original)
    result[KEY]['version'] = VERSION
    result[KEY][RECORD] = {**row, 'record_sha256': _digest(row)}
    validate(result)
    return result


def withdraw(snapshot, *, expected_snapshot):
    _require_current(snapshot, expected_snapshot)
    original, _ = validate(snapshot)
    return original


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Keep the original operator pair inputs and CHECK status."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    original, before = validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        original, expected_snapshot=original, defaults=defaults, anchor_faces=anchor_faces,
    )
    row = deepcopy(snapshot[KEY][RECORD])
    row["cover_source_sha256"] = _digest(edited)
    row["record_sha256"] = _digest({k: v for k, v in row.items() if k != "record_sha256"})
    result = deepcopy(edited)
    result[KEY]["version"] = VERSION
    result[KEY][RECORD] = row
    _, after = validate(result)
    if after.opening_ids != before.opening_ids or after.geometry.joints != before.geometry.joints:
        raise ValueError(_SOURCE)
    return proposal, result
