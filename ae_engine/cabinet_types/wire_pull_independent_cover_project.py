"""Source-only independent overlay transaction; formal manufacture stays blocked."""
from copy import deepcopy

from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_independent_cover_check import _parse_placements, _solve
from .wire_pull_project import KEY, _restore_project, _strict_record, normalize_wire_pull_project_snapshot

VERSION = 14
RECORD = 'left_independent_cover_check'
BLOCKER = 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'
_CHANGED = 'WIRE_PULL_INDEPENDENT_COVER_SOURCE_CHANGED'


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


def _pack(base, rows):
    result = deepcopy(base)
    body = {'base_sha256': _digest(base), 'placements': rows}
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
    row = _strict_record(raw.pop(RECORD, None), ('base_sha256', 'placements', 'record_sha256'))
    raw['version'] = 1
    digest = _digest(base)
    if (row['base_sha256'] != digest or row['record_sha256'] != _digest(
            {'base_sha256': digest, 'placements': row['placements']})):
        raise ValueError(_CHANGED)
    proposal = _proposal(base)
    inputs = _parse_placements(row['placements'], partial=True)
    check = _solve(proposal, inputs, digest)
    if row['placements'] != _rows(inputs, check):
        raise ValueError(_CHANGED)
    return base, check


def project_view(snapshot):
    return validate(snapshot)[1]


def withdraw(snapshot, *, expected_snapshot, opening_id):
    _require_current(snapshot, expected_snapshot)
    base, check = validate(snapshot)
    if opening_id not in check.opening_ids:
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_OPENING_IDS_CHANGED')
    rows = [deepcopy(row) for row in _decode(snapshot)[KEY][RECORD]['placements'] if row[0] != opening_id]
    return _pack(base, rows) if rows else base


def workspace_view(snapshot):
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    from .wire_pull_project import project_wire_pull_opening_controls

    base, check = validate(snapshot)
    proposal, bounds = project_wire_pull_opening_controls(base)
    return proposal, ManufacturingResolveResult(check.geometry,
        ManufacturingDiagnosticsResult(warnings=(BLOCKER,)), ManufacturingMutationResult(),
        ManufacturingEffects(), ManufacturingCacheReceipt()), bounds
