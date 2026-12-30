"""Saved source owner for explicit left shared-opening strip CHECK profiles."""
from copy import deepcopy
from dataclasses import asdict, fields

from ..contracts import FoldProfileSegment
from ..project_feature_codec import _decode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY, _strict_record, normalize_wire_pull_project_snapshot
from .wire_pull_shared_opening_strip_check import (
    StripScrewPlacement, _validate_explicit_strip_profile,
    resolve_left_shared_opening_strip_check,
)

VERSION = 40
RECORD = 'left_shared_opening_strip_profile_check'
BLOCKER = 'WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY'
_FORM = 'left_shared_opening_strip_profile_check'
_HOST = ('box_body', 'left')
_SEGMENT_FIELDS = {field.name for field in fields(FoldProfileSegment)}
_SCREW_FIELDS = tuple(StripScrewPlacement.__dataclass_fields__)
_FIELDS = {
    'form', 'identity', 'base_sha256', 'seam_u', 'seam_v',
    'strip_thickness_mm', 'cover_thickness_mm', 'profile', 'screws',
    'part_key', 'resolved_sha256', 'record_sha256',
}


def _same_source(snapshot, expected):
    if (snapshot is None or expected is None
            or _digest(snapshot) != _digest(expected)
            or snapshot != expected):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_SOURCE_CHANGED')


def _witness(view):
    return _digest({
        'opening_uv': list(view.opening_uv),
        'seam_u': view.seam_u,
        'seam_v': view.seam_v,
        'part_key': view.strip.part_key,
        'x_profile': [asdict(segment) for segment in view.strip.x_profile],
        'y_profile': [asdict(segment) for segment in view.strip.y_profile],
        'screw_pairs': [asdict(pair) for pair in view.screw_pairs],
        'seat_contact_areas': list(view.seat_contact_areas),
    })


def _base(snapshot):
    decoded = deepcopy(_decode(snapshot))
    if type(decoded) is not dict or decoded.keys() != {'model', KEY}:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_PROJECT_REQUIRED')
    raw = decoded[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    if type(row) is not dict or row.keys() != _FIELDS:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_SCHEMA_INVALID')
    if (row['form'] != _FORM
            or row['record_sha256'] != _digest({key: value for key, value in row.items()
                                                if key != 'record_sha256'})):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_RECORD_CHANGED')
    if row['identity'] != list(_HOST):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_OWNER_INVALID')
    raw['version'] = 1
    if row['base_sha256'] != _digest(decoded):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_SOURCE_CHANGED')
    return decoded, row


def _replay(base, row):
    if row['identity'] != list(_HOST):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_OWNER_INVALID')
    if type(row['profile']) is not list or any(
            type(segment) is not dict or segment.keys() != _SEGMENT_FIELDS
            for segment in row['profile']):
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROFILE_REQUIRED')
    if type(row['screws']) is not list:
        raise ValueError('WIRE_PULL_SHARED_STRIP_TWO_COVER_SCREWS_REQUIRED')
    profile = tuple(FoldProfileSegment(**segment) for segment in row['profile'])
    profile = _validate_explicit_strip_profile(profile)
    screws = tuple(StripScrewPlacement(**_strict_record(screw, _SCREW_FIELDS))
                   for screw in row['screws'])
    if (row['seam_u'] is None) == (row['seam_v'] is None):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SEAM_AXIS_REQUIRED')
    return resolve_left_shared_opening_strip_check(
        base, identity=_HOST, seam_u=row['seam_u'], seam_v=row['seam_v'],
        strip_thickness_mm=row['strip_thickness_mm'],
        cover_thickness_mm=row['cover_thickness_mm'], profile=profile, screws=screws)


def confirm(snapshot, *, expected_snapshot, identity, strip_thickness_mm,
            cover_thickness_mm, screws, profile, seam_u=None, seam_v=None):
    _same_source(snapshot, expected_snapshot)
    if identity != _HOST:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_OWNER_INVALID')
    raw = snapshot.get(KEY) if type(snapshot) is dict else None
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != 1:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_PROJECT_REQUIRED')
    base = normalize_wire_pull_project_snapshot(snapshot)
    if base != snapshot:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_SOURCE_CHANGED')
    if (seam_u is None) == (seam_v is None):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SEAM_AXIS_REQUIRED')
    profile = _validate_explicit_strip_profile(profile)
    if (not isinstance(screws, (tuple, list))
            or any(not isinstance(screw, StripScrewPlacement) for screw in screws)
            or {screw.cover_index for screw in screws} != {0, 1}):
        raise ValueError('WIRE_PULL_SHARED_STRIP_TWO_COVER_SCREWS_REQUIRED')
    screws = tuple(screws)
    view = resolve_left_shared_opening_strip_check(
        base, identity=_HOST, seam_u=seam_u, seam_v=seam_v,
        strip_thickness_mm=strip_thickness_mm, cover_thickness_mm=cover_thickness_mm,
        profile=profile, screws=screws)
    row = dict(
        form=_FORM, identity=list(_HOST), base_sha256=_digest(base),
        seam_u=seam_u, seam_v=seam_v, strip_thickness_mm=strip_thickness_mm,
        cover_thickness_mm=cover_thickness_mm,
        profile=[asdict(segment) for segment in profile],
        screws=[asdict(screw) for screw in screws], part_key=view.strip.part_key,
        resolved_sha256=_witness(view),
    )
    row['record_sha256'] = _digest(row)
    saved = deepcopy(base)
    saved[KEY].update(version=VERSION, **{RECORD: row})
    return saved, view


def validate(snapshot):
    base, row = _base(snapshot)
    view = _replay(base, row)
    if row['part_key'] != view.strip.part_key or row['resolved_sha256'] != _witness(view):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_PHYSICAL_SOURCE_CHANGED')
    return base, view



def _fold_owner_source(snapshot):
    base, view = validate(snapshot)
    return base, snapshot[KEY][RECORD], view


def _reconfirm_fold_owner(base, row):
    profile = tuple(FoldProfileSegment(**segment) for segment in row['profile'])
    screws = tuple(StripScrewPlacement(**_strict_record(screw, _SCREW_FIELDS))
                   for screw in row['screws'])
    return confirm(base, expected_snapshot=base, identity=_HOST,
                   seam_u=row['seam_u'], seam_v=row['seam_v'],
                   strip_thickness_mm=row['strip_thickness_mm'],
                   cover_thickness_mm=row['cover_thickness_mm'],
                   profile=profile, screws=screws)


def edit_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    from .wire_pull_shared_opening_strip_project import _edit_shared_parent_fold
    # The explicit profile owner remains CHECK-only; no saved writer is added.
    return _edit_shared_parent_fold(
        snapshot, part_key, axis, operator_rows, opening_bounds=opening_bounds,
        validate_owner=_fold_owner_source, reconfirm_owner=_reconfirm_fold_owner,
        error_prefix='WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_')


def project_view(snapshot):
    return validate(snapshot)[1]


def withdraw(snapshot, *, expected_snapshot=None):
    if expected_snapshot is not None:
        _same_source(snapshot, expected_snapshot)
    return validate(snapshot)[0]


def workspace_view(snapshot):
    validate(snapshot)
    from .wire_pull_shared_opening_strip_project import workspace_view as project_workspace
    return project_workspace(snapshot)
