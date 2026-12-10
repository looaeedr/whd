"""Explicit source-only manufacturing confirmation for three independent covers."""
from copy import deepcopy

from ..project_feature_codec import _decode
from . import wire_pull_three_cover_fixed_pair_project as paired
from .wire_pull_folded_cover_project import _digest
from .wire_pull_independent_cover_project import _require_current
from .wire_pull_project import KEY, _strict_record

VERSION = 22
RECORD = 'left_three_independent_cover_manufacturing'
FORM = 'confirmed_three_independent_cover_paired_cut_v1'
COMPOSED_REQUIRED = 'WIRE_PULL_THREE_INDEPENDENT_COVER_COMPOSED_DXF_REQUIRED'
CHANGED = 'WIRE_PULL_THREE_INDEPENDENT_COVER_MANUFACTURING_SOURCE_CHANGED'
HOST = ('box_body', 'left')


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
