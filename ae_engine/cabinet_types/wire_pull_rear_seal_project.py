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
    if enabled and rail_offset_mm is None:
        # A blank operator field uses this project's confirmed default, not
        # the factory default. _solve independently validates the entire v3
        # source and this resolved offset before any geometry is accepted.
        try:
            rail_offset_mm = source[KEY]['options']['defaults']['seal_offset']
        except (KeyError, TypeError) as exc:
            raise ValueError(_CHANGED) from exc
    inputs = ({key: old[key] for key in _INPUT} if not enabled else
              dict(rail_direction=rail_direction,
                   rail_offset_mm=rail_offset_mm,
                   opposite_diagonal=opposite_diagonal))
    # Disabling retains the exact recipe already replayed by validate above.
    # An enabled/new recipe must still be solved independently.
    if enabled:
        base, _, _ = _solve(source, expected_snapshot=source, identity=identity, **inputs)
    else:
        base = source
    return _with_validated_recipe(base, inputs, enabled)


def _with_validated_recipe(base, inputs, enabled):
    row = {**inputs, 'enabled': enabled, 'base_sha256': _digest(base)}
    result = deepcopy(base)
    result[KEY].update(version=VERSION, **{RECORD: {**row, 'record_sha256': _digest(row)}})
    return result


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    # Replay the authenticated v3 owner, not the geometry or hole records
    # from the old sealed project. Preserve the explicit seal placement and
    # enabled state; even a disabled recipe must still be physically valid.
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, _, _, enabled = validate(snapshot)
    inputs = {key: snapshot[KEY][RECORD][key] for key in _INPUT}
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces)
    validated, _, _ = _solve(edited, expected_snapshot=edited,
                             identity=('box_body', 'rear'), **inputs)
    return proposal, _with_validated_recipe(validated, inputs, enabled)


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
