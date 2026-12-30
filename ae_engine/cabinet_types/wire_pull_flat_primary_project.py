"""Source-only confirmation of a flat primary on the original v25 terminals."""
from copy import deepcopy

from ..project_feature_codec import _decode
from . import wire_pull_mixed_strip_project as parent
from .wire_pull_folded_cover_project import _digest
from .wire_pull_l_primary_project import _witness
from .wire_pull_mixed_strip_junction_check import resolve_flat_primary
from .wire_pull_project import KEY

VERSION = 32
RECORD = 'left_mixed_flat_primary_check'
BLOCKER = 'WIRE_PULL_MIXED_FLAT_PRIMARY_CHECK_ONLY'
_HOST = ('box_body', 'left')
_FIELDS = {'identity', 'parent_sha256', 'seat_mm', 'part_keys', 'seat_keys',
           'resolved_sha256', 'record_sha256'}


def confirm(snapshot, *, expected_snapshot, identity, seat_mm):
    parent._same_source(snapshot, expected_snapshot)
    source = deepcopy(_decode(snapshot))
    view = resolve_flat_primary(source, expected_snapshot=source, identity=identity, seat_mm=seat_mm)
    row = dict(identity=list(identity), parent_sha256=_digest(source),
               seat_mm=view.strips[0].x_profile[0].length,
               resolved_sha256=_witness(view), **parent._identity_witness(view))
    row['record_sha256'] = _digest(row)
    source[KEY].update(version=VERSION, **{RECORD: row})
    return source, view


def validate(snapshot):
    source = deepcopy(_decode(snapshot))
    raw = source.get(KEY) if type(source) is dict else None
    if (type(raw) is not dict or type(raw.get('version')) is not int
            or raw['version'] != VERSION or set(source) != {'model', KEY}):
        raise ValueError('WIRE_PULL_MIXED_FLAT_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    raw['version'] = parent.VERSION
    if type(row) is not dict or row.keys() != _FIELDS:
        raise ValueError('WIRE_PULL_MIXED_FLAT_SCHEMA_INVALID')
    if (row['identity'] != list(_HOST) or row['parent_sha256'] != _digest(source)
            or row['record_sha256'] != _digest({k: v for k, v in row.items() if k != 'record_sha256'})):
        raise ValueError('WIRE_PULL_MIXED_FLAT_SOURCE_CHANGED')
    view = resolve_flat_primary(source, expected_snapshot=source, identity=_HOST, seat_mm=row['seat_mm'])
    if (any(row[key] != value for key, value in parent._identity_witness(view).items())
            or row['resolved_sha256'] != _witness(view)):
        raise ValueError('WIRE_PULL_MIXED_FLAT_PHYSICAL_SOURCE_CHANGED')
    return source, view


def edit_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    def rebuild(source, original_snapshot):
        row = original_snapshot[KEY][RECORD]
        return confirm(source, expected_snapshot=source, identity=_HOST, seat_mm=row['seat_mm'])
    return parent._edit_derived_fold_source(
        snapshot, part_key, axis, operator_rows, opening_bounds=opening_bounds,
        validate_owner=validate, rebuild_owner=rebuild)


def withdraw(snapshot, *, expected_snapshot):
    parent._same_source(snapshot, expected_snapshot)
    return validate(snapshot)[0]


def workspace_view(snapshot):
    source, view = validate(snapshot)
    del source[KEY][parent.RECORD]
    source[KEY]['version'] = 1
    return (*parent._project_workspace(source, view), view.strips[0].x_profile[0].length)
