"""Save confirmed right-side CHECK inputs on the verified dual-endcap source."""
from copy import deepcopy
from dataclasses import asdict
from math import isfinite

from .wire_pull_dual_endcap_fastener_manufacturing_project import VERSION as BASE_VERSION
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY, _strict_record
from .wire_pull_shared_opening_strip_check import StripScrewPlacement, right_shared_opening_strip_workspace

VERSION = 37
RECORD = 'right_shared_strip_check'
HOST = ('box_body', 'right')
CHECK_ONLY = 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'
INVALID = 'WIRE_PULL_RIGHT_STRIP_CHECK_SOURCE_REQUIRED'
CHANGED = 'WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED'
_FIELDS = ('base_sha256', 'identity', 'seam_u', 'strip_thickness_mm',
           'cover_thickness_mm', 'screws', 'record_sha256')
_SCREW_FIELDS = tuple(StripScrewPlacement.__dataclass_fields__)
_INDIVIDUAL_FIELDS = tuple('cover_thickness_by_id_mm' if key == 'cover_thickness_mm' else key for key in _FIELDS)
_COVER_IDS = ('right_shared_opening_cover_a', 'right_shared_opening_cover_b')


def _individual_thicknesses(value):
    value = _strict_record(value, _COVER_IDS)
    result = {key: _record_field(value[key], key) for key in _COVER_IDS}
    if any(v <= 0 for v in result.values()):
        raise ValueError(INVALID)
    return result



def _record_field(value, name):
    if type(value) not in (int, float):
        raise ValueError(f'{INVALID}: {name}')
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise ValueError(f'{INVALID}: {name}') from exc
    if not isfinite(numeric):
        raise ValueError(f'{INVALID}: {name}')
    return numeric


def _screw_rows(rows):
    if not isinstance(rows, (list, tuple)):
        raise ValueError(INVALID)
    clean = []
    for row in rows:
        row = _strict_record(row, _SCREW_FIELDS)
        if (type(row['group_id']) is not str or not row['group_id']
                or type(row['cover_index']) is not int
                or type(row['cover_slot_rotation_deg']) is not int):
            raise ValueError(INVALID)
        clean.append(StripScrewPlacement(
            row['group_id'], row['cover_index'], _record_field(row['host_u'], 'host_u'),
            _record_field(row['host_v'], 'host_v'),
            _record_field(row['cover_slot_width_mm'], 'cover_slot_width_mm'),
            _record_field(row['cover_slot_length_mm'], 'cover_slot_length_mm'),
            row['cover_slot_rotation_deg'], _record_field(row['strip_diameter_mm'], 'strip_diameter_mm'),
        ))
    return tuple(clean)


def _resolve(base, row, *, _return_base_rows=False):
    return right_shared_opening_strip_workspace(
        base, expected_snapshot=base, identity=HOST,
        seam_u=_record_field(row['seam_u'], 'seam_u'),
        strip_thickness_mm=_record_field(row['strip_thickness_mm'], 'strip_thickness_mm'),
        cover_thickness_mm=(_individual_thicknesses(row['cover_thickness_by_id_mm'])
                            if 'cover_thickness_by_id_mm' in row else
                            _record_field(row['cover_thickness_mm'], 'cover_thickness_mm')),
        screws=_screw_rows(row['screws']), _return_base_rows=_return_base_rows,
    )


def validate(snapshot, *, _return_base_rows=False):
    source = deepcopy(_strict_record(snapshot, ('model', KEY)))
    raw = source[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError(INVALID)
    record = raw.pop(RECORD, None)
    fields = _INDIVIDUAL_FIELDS if isinstance(record, dict) and 'cover_thickness_by_id_mm' in record else _FIELDS
    row = _strict_record(record, fields)
    raw['version'] = BASE_VERSION
    if (row['identity'] != list(HOST) or type(row['screws']) is not list
            or row['base_sha256'] != _digest(source)):
        raise ValueError(CHANGED)
    try:
        digest = _digest({k: v for k, v in row.items() if k != 'record_sha256'})
    except OverflowError as exc:
        raise ValueError(INVALID) from exc
    if row['record_sha256'] != digest:
        raise ValueError(CHANGED)
    return source, _resolve(source, row, _return_base_rows=_return_base_rows)


def confirm(snapshot, *, expected_snapshot, identity, seam_u, strip_thickness_mm,
            cover_thickness_mm=None, cover_thickness_by_id_mm=None, screw_rows):
    return _confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity,
        seam_u=seam_u, strip_thickness_mm=strip_thickness_mm,
        cover_thickness_mm=cover_thickness_mm, cover_thickness_by_id_mm=cover_thickness_by_id_mm,
        screw_rows=screw_rows)


def _confirm(snapshot, *, expected_snapshot, identity, seam_u, strip_thickness_mm,
             cover_thickness_mm=None, cover_thickness_by_id_mm=None, screw_rows,
             _return_base_rows=False):
    # Only the internal full-pair transaction consumes these freshly resolved
    # rows. Public confirmation still returns the existing CHECK result.
    if snapshot != expected_snapshot:
        raise ValueError(CHANGED)
    if identity != HOST:
        raise ValueError(INVALID)
    base = deepcopy(_strict_record(snapshot, ('model', KEY)))
    raw = base[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != BASE_VERSION:
        raise ValueError(INVALID)
    if (cover_thickness_mm is None) == (cover_thickness_by_id_mm is None):
        raise ValueError(INVALID)
    thickness = ({'cover_thickness_mm': _record_field(cover_thickness_mm, 'cover_thickness_mm')}
                 if cover_thickness_by_id_mm is None else
                 {'cover_thickness_by_id_mm': _individual_thicknesses(cover_thickness_by_id_mm)})
    row = {
        'base_sha256': _digest(base), 'identity': list(HOST),
        'seam_u': _record_field(seam_u, 'seam_u'),
        'strip_thickness_mm': _record_field(strip_thickness_mm, 'strip_thickness_mm'),
        **thickness,
        'screws': [asdict(s) for s in _screw_rows(screw_rows)],
    }
    view = _resolve(base, row, _return_base_rows=_return_base_rows)
    if snapshot != expected_snapshot or snapshot != base:
        raise ValueError(CHANGED)
    raw.update(version=VERSION, **{RECORD: {**row, 'record_sha256': _digest(row)}})
    return base, view


def withdraw(snapshot, *, expected_snapshot):
    if snapshot != expected_snapshot:
        raise ValueError(CHANGED)
    return validate(snapshot)[0]


def _replay_hole_defaults_with_views(snapshot, *, defaults, anchor_faces):
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, (_, previous, _) = validate(snapshot)
    row = snapshot[KEY][RECORD]
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    candidate, (_, current, _) = confirm(
        edited, expected_snapshot=edited, identity=HOST, seam_u=row['seam_u'],
        strip_thickness_mm=row['strip_thickness_mm'], screw_rows=row['screws'],
        cover_thickness_mm=row.get('cover_thickness_mm'),
        cover_thickness_by_id_mm=row.get('cover_thickness_by_id_mm'),
    )
    if (current.geometry.joints != previous.geometry.joints
            or current.geometry.parts[-3:] != previous.geometry.parts[-3:]):
        raise ValueError(CHANGED)
    return proposal, candidate, previous.geometry, current.geometry


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    proposal, candidate, _, _ = _replay_hole_defaults_with_views(
        snapshot, defaults=defaults, anchor_faces=anchor_faces,
    )
    return proposal, candidate
