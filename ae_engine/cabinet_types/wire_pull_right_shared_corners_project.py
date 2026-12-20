"""Replayable explicit right-cover corner CHECK, never manufacturing authority."""
from copy import deepcopy
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY, _strict_record
from .wire_pull_right_shared_corners_check import resolve, _explicit_inputs

VERSION = 38
RECORD = 'right_shared_corners_check'
CHECK_ONLY = 'WIRE_PULL_RIGHT_SHARED_CORNERS_CHECK_ONLY'
INVALID = 'WIRE_PULL_RIGHT_SHARED_CORNERS_PROJECT_SOURCE_REQUIRED'
CHANGED = 'WIRE_PULL_RIGHT_SHARED_CORNERS_PROJECT_SOURCE_CHANGED'
_FIELDS = ('base_sha256', 'bounds_by_cover', 'max_pitch_mm', 'record_sha256')

def _canonical(bounds, pitch):
    _explicit_inputs(bounds, pitch)
    return ({key: {'corner_centers_uv': [float(x) for x in row['corner_centers_uv']],
                   'first_rotation_deg': row['first_rotation_deg']}
             for key, row in bounds.items()}, float(pitch))

def validate(snapshot):
    source = deepcopy(_strict_record(snapshot, ('model', KEY)))
    raw = source[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError(INVALID)
    row = _strict_record(raw.pop(RECORD, None), _FIELDS)
    raw['version'] = 37
    bounds, pitch = _canonical(row['bounds_by_cover'], row['max_pitch_mm'])
    if row['base_sha256'] != _digest(source) or row['record_sha256'] != _digest({k: v for k, v in row.items() if k != 'record_sha256'}):
        raise ValueError(CHANGED)
    return source, resolve(source, expected_snapshot=source, bounds_by_cover=bounds, max_pitch_mm=pitch)

def confirm(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm):
    if snapshot != expected_snapshot:
        raise ValueError(CHANGED)
    source = deepcopy(_strict_record(snapshot, ('model', KEY)))
    if type(source[KEY]) is not dict or type(source[KEY].get('version')) is not int or source[KEY]['version'] != 37:
        raise ValueError(INVALID)
    bounds, pitch = _canonical(bounds_by_cover, max_pitch_mm)
    view = resolve(source, expected_snapshot=source, bounds_by_cover=bounds, max_pitch_mm=pitch)
    if snapshot != expected_snapshot or snapshot != source:
        raise ValueError(CHANGED)
    row = {'base_sha256': _digest(source), 'bounds_by_cover': bounds, 'max_pitch_mm': pitch}
    source[KEY].update(version=VERSION, **{RECORD: {**row, 'record_sha256': _digest(row)}})
    return source, view

def withdraw(snapshot, *, expected_snapshot):
    if snapshot != expected_snapshot:
        raise ValueError(CHANGED)
    base, _ = validate(snapshot)
    if snapshot != expected_snapshot:
        raise ValueError(CHANGED)
    return base
