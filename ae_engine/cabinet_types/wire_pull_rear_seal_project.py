"""Source-only seal settings for one confirmed rear v3 overlay."""

from copy import deepcopy

from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY, _strict_record
from .wire_pull_rear_seal_check import _solve

VERSION = 15
RECORD = 'rear_flat_cover_seal_check'
BLOCKER = 'WIRE_PULL_REAR_SEAL_CHECK_ONLY'
_CHANGED = 'WIRE_PULL_REAR_SEAL_SOURCE_CHANGED'
_INPUT = ('rail_direction', 'rail_offset_mm', 'opposite_diagonal')
_RECEIPT = (*_INPUT, 'enabled', 'base_sha256', 'record_sha256')


def _require_current(snapshot, expected_snapshot):
    if expected_snapshot is None or _encode(snapshot) != _encode(expected_snapshot):
        raise ValueError(_CHANGED)


def configure(snapshot, *, expected_snapshot, identity, rail_direction,
              rail_offset_mm, opposite_diagonal, enabled=True):
    _require_current(snapshot, expected_snapshot)
    if identity != ('box_body', 'rear') or type(enabled) is not bool:
        raise ValueError('WIRE_PULL_REAR_SEAL_PROJECT_INPUT_INVALID')
    source = _decode(snapshot)
    if source.get(KEY, {}).get('version') == VERSION:
        old = source[KEY].get(RECORD)
        source, _, _, _ = validate(source)
    else:
        old = None
    if not enabled and old is None:
        raise ValueError('WIRE_PULL_REAR_SEAL_PROJECT_REQUIRED')
    inputs = ({key: old[key] for key in _INPUT} if not enabled else
              dict(rail_direction=rail_direction,
                   rail_offset_mm=100.0 if rail_offset_mm is None else rail_offset_mm,
                   opposite_diagonal=opposite_diagonal))
    # Disabling retains the exact recipe already replayed by validate above.
    # An enabled/new recipe must still be solved independently.
    if enabled:
        base, _, _ = _solve(source, expected_snapshot=source, identity=identity, **inputs)
    else:
        base = source
    row = {**inputs, 'enabled': enabled, 'base_sha256': _digest(base)}
    result = deepcopy(base)
    result[KEY].update(version=VERSION, **{RECORD: {**row, 'record_sha256': _digest(row)}})
    return result


def validate(snapshot):
    base = deepcopy(_decode(snapshot))
    _strict_record(base, ('model', KEY))
    raw = base[KEY]
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError('WIRE_PULL_REAR_SEAL_PROJECT_REQUIRED')
    row = _strict_record(raw.pop(RECORD, None), _RECEIPT)
    raw['version'] = 3
    if (type(row['enabled']) is not bool or row['base_sha256'] != _digest(base)
            or row['record_sha256'] != _digest({key: row[key] for key in _RECEIPT[:-1]})):
        raise ValueError(_CHANGED)
    return (*_solve(base, expected_snapshot=base, identity=('box_body', 'rear'),
                    **{key: row[key] for key in _INPUT}), row['enabled'])


def withdraw(snapshot, *, expected_snapshot):
    _require_current(snapshot, expected_snapshot)
    return validate(snapshot)[0]
