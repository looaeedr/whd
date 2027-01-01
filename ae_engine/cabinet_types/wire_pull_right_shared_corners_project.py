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

def validate(snapshot, *, _return_validated_strip=False):
    source = deepcopy(_strict_record(snapshot, ('model', KEY)))
    raw = source[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError(INVALID)
    row = _strict_record(raw.pop(RECORD, None), _FIELDS)
    raw['version'] = 37
    bounds, pitch = _canonical(row['bounds_by_cover'], row['max_pitch_mm'])
    if row['base_sha256'] != _digest(source) or row['record_sha256'] != _digest({k: v for k, v in row.items() if k != 'record_sha256'}):
        raise ValueError(CHANGED)
    return source, resolve(source, expected_snapshot=source, bounds_by_cover=bounds, max_pitch_mm=pitch,
                           _return_validated_strip=_return_validated_strip)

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

def _compose_verified_right_pair_geometry(view, validated_strip, *, source_changed):
    """Project only exact validated replacements over the original nine-part owner."""
    from dataclasses import replace
    from types import SimpleNamespace
    from .wire_pull_project import _resolved_geometry
    proposal, result, _, base_rows = validated_strip
    geometry=result.geometry;keys=('box_body','head','tail','lid','head_flat_cover','tail_flat_cover','right_shared_opening_cover_a','right_shared_opening_cover_b','right_shared_opening_u_strip')
    if tuple(p.part_key for p in geometry.parts)!=keys or tuple(k for k,_,_ in base_rows)!=keys[:6]: raise ValueError(source_changed)
    old=geometry.part('box_body').render_data;new=view.body.render_data
    if not old.material.covers(new.material) or any(p not in new.scene.primitives for p in old.scene.primitives): raise ValueError(source_changed)
    if tuple(p.part_key for p in (*view.covers,view.strip))!=keys[6:]: raise ValueError(source_changed)
    replacement=_resolved_geometry(SimpleNamespace(parts=(view.body,*view.covers,view.strip),joints=geometry.joints))
    bykey={p.part_key:p for p in replacement.parts};parts=tuple(bykey.get(p.part_key,p) for p in geometry.parts)
    geometry=replace(geometry,parts=parts)
    return proposal, result, geometry


def project_workspace(snapshot):
    """Read-only v38 CHECK: actual saved corner cuts, never formal admission."""
    from dataclasses import replace
    _, (view, validated_strip) = validate(snapshot, _return_validated_strip=True)
    proposal, result, geometry = _compose_verified_right_pair_geometry(
        view, validated_strip, source_changed=CHANGED)
    return proposal, replace(result, geometry=geometry,
        diagnostics=replace(result.diagnostics, warnings=(CHECK_ONLY,))), validated_strip[2]



def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Preserve the authenticated explicit corner CHECK over the shared strip."""
    from . import wire_pull_right_shared_strip_project as parent

    source, previous = validate(snapshot)
    row = snapshot[KEY][RECORD]
    proposal, edited, old_base, new_base = parent._replay_hole_defaults_with_views(
        source, defaults=defaults, anchor_faces=anchor_faces,
    )
    candidate, current = confirm(
        edited, expected_snapshot=edited, bounds_by_cover=row['bounds_by_cover'],
        max_pitch_mm=row['max_pitch_mm'],
    )

    def added_body_ops(view, baseline):
        original = baseline.part('box_body').render_data.scene.primitives
        return tuple(op for op in view.body.render_data.scene.primitives if op not in original)

    if (current.pairs != previous.pairs or current.covers != previous.covers
            or current.strip != previous.strip
            or added_body_ops(previous, old_base) != added_body_ops(current, new_base)):
        raise ValueError(CHANGED)
    return proposal, candidate
