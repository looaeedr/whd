"""Source-only replacement of a confirmed mixed U primary. No DXF admission."""
from copy import deepcopy
from dataclasses import asdict, fields

from ..contracts import FoldProfileSegment
from ..project_feature_codec import _decode
from . import wire_pull_mixed_strip_project as parent
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY

VERSION = 30
RECORD = 'left_mixed_l_primary_check'
BLOCKER = 'WIRE_PULL_MIXED_L_PRIMARY_CHECK_ONLY'
_FORM = 'left_mixed_l_primary_check'
_HOST = ('box_body', 'left')
_FIELDS = {'form', 'identity', 'parent_sha256', 'profile', 'part_keys', 'seat_keys',
           'resolved_sha256', 'record_sha256'}
_SEGMENT = {field.name for field in fields(FoldProfileSegment)}


def _solve(source, identity, profile):
    from ..manufacturing_api import resolve_wire_pull_left_mixed_l_primary_check
    return resolve_wire_pull_left_mixed_l_primary_check(
        source, expected_snapshot=source, identity=identity, profile=profile)


def _witness(view):
    # Bind the re-derived fold, actual strip identities and shared hole axes.
    # No tessellation or cached scene is part of the project.
    return _digest({
        'opening': list(view.opening_uv),
        'axis': view.primary_axis,
        'strips': [[part.part_key, [asdict(seg) for seg in part.x_profile],
                    [asdict(seg) for seg in part.y_profile]] for part in view.strips],
        'pairs': [asdict(pair) for pair in view.screw_pairs],
    })


def confirm(snapshot, *, expected_snapshot, identity, profile):
    parent._same_source(snapshot, expected_snapshot)
    source = deepcopy(_decode(snapshot))
    view = _solve(source, identity, profile)
    row = dict(form=_FORM, identity=list(identity), parent_sha256=_digest(source),
               profile=[asdict(segment) for segment in profile],
               resolved_sha256=_witness(view), **parent._identity_witness(view))
    row['record_sha256'] = _digest(row)
    source[KEY].update(version=VERSION, **{RECORD: row})
    return source, view


def validate(snapshot):
    source = deepcopy(_decode(snapshot))
    raw = source.get(KEY) if type(source) is dict else None
    if (type(raw) is not dict or type(raw.get('version')) is not int
            or raw['version'] != VERSION or set(source) != {'model', KEY}):
        raise ValueError('WIRE_PULL_MIXED_L_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    raw['version'] = parent.VERSION
    if (type(row) is not dict or set(row) != _FIELDS or row['form'] != _FORM
            or type(row['profile']) is not list or len(row['profile']) != 2
            or any(type(seg) is not dict or set(seg) != _SEGMENT for seg in row['profile'])):
        raise ValueError('WIRE_PULL_MIXED_L_SCHEMA_INVALID')
    if (row['identity'] != list(_HOST) or row['parent_sha256'] != _digest(source)
            or row['record_sha256'] != _digest({k:v for k,v in row.items() if k != 'record_sha256'})):
        raise ValueError('WIRE_PULL_MIXED_L_SOURCE_CHANGED')
    profile = tuple(FoldProfileSegment(**seg) for seg in row['profile'])
    view = _solve(source, _HOST, profile)
    if (any(row[k] != v for k,v in parent._identity_witness(view).items())
            or row['resolved_sha256'] != _witness(view)):
        raise ValueError('WIRE_PULL_MIXED_L_PHYSICAL_SOURCE_CHANGED')
    return source, view


def edit_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    def rebuild(source, original_snapshot):
        row = original_snapshot[KEY][RECORD]
        profile = tuple(FoldProfileSegment(**seg) for seg in row['profile'])
        return confirm(source, expected_snapshot=source, identity=_HOST, profile=profile)
    return parent._edit_derived_fold_source(
        snapshot, part_key, axis, operator_rows, opening_bounds=opening_bounds,
        validate_owner=validate, rebuild_owner=rebuild)


def withdraw(snapshot, *, expected_snapshot):
    parent._same_source(snapshot, expected_snapshot)
    return validate(snapshot)[0]


def confirm_operator(snapshot, *, expected_snapshot, side, seat_mm, leg_mm):
    """Both lengths are authored material lengths. No inferred width or allowance."""
    if side not in ('left', 'right'):
        raise ValueError('WIRE_PULL_MIXED_L_SIDE_REQUIRED')
    if side == 'left':
        profile = (FoldProfileSegment(leg_mm, -90., phase6_key='left_leg'),
                   FoldProfileSegment(seat_mm, core='W', phase6_key='seat'))
    else:
        profile = (FoldProfileSegment(seat_mm, -90., core='W', phase6_key='seat'),
                   FoldProfileSegment(leg_mm, phase6_key='right_leg'))
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=_HOST, profile=profile)


def workspace_view(snapshot):
    source, check = validate(snapshot)
    # The parent and its aperture have already been replayed by validate.
    base = deepcopy(source)
    del base[KEY][parent.RECORD]
    base[KEY]['version'] = 1
    first, second = check.strips[0].x_profile
    inputs = (('left', second.length, first.length) if first.phase6_key == 'left_leg'
              else ('right', first.length, second.length))
    return (*parent._project_workspace(base, check), inputs)


def _replay_hole_defaults_with_views(snapshot, *, defaults, anchor_faces):
    from . import wire_pull_flat_primary_project as flatcheck

    is_flat = snapshot[KEY]['version'] == flatcheck.VERSION
    validation, confirmation, record = (
        (flatcheck.validate, flatcheck.confirm, flatcheck.RECORD) if is_flat
        else (validate, confirm, RECORD)
    )
    source, prior = validation(snapshot)
    row = snapshot[KEY][record]
    proposal, edited = parent.replay_hole_defaults(
        source, defaults=defaults, anchor_faces=anchor_faces,
    )
    fields = ({'seat_mm': row['seat_mm']} if is_flat else
              {'profile': tuple(FoldProfileSegment(**segment) for segment in row['profile'])})
    candidate, current = confirmation(
        edited, expected_snapshot=edited, identity=_HOST, **fields,
    )
    if not parent._same_detached_geometry(prior, current):
        raise ValueError('WIRE_PULL_MIXED_PRIMARY_PHYSICAL_SOURCE_CHANGED')
    return proposal, candidate, prior, current


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    proposal, candidate, _, _ = _replay_hole_defaults_with_views(
        snapshot, defaults=defaults, anchor_faces=anchor_faces,
    )
    return proposal, candidate
