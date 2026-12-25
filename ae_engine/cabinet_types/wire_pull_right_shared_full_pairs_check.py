"""Explicit supplemental strip pairs and all-cover perimeter CHECK only."""
from copy import deepcopy
from dataclasses import asdict
from math import hypot
from shapely.geometry import Point
from . import wire_pull_right_shared_strip_project as saved
from .wire_pull_holes import _face, _uv, _world
from .wire_pull_right_shared_corners_check import _explicit_inputs, _resolve_validated

PREFIX = 'WIRE_PULL_RIGHT_SHARED_FULL_PAIRS_'

def resolve(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm, extra_screw_rows, _return_derived=False):
    if snapshot != expected_snapshot:
        raise ValueError(PREFIX+'SOURCE_CHANGED')
    original = deepcopy(snapshot)
    base, _ = saved.validate(original)
    row = original['wire_pull_standard'][saved.RECORD]
    extra = saved._screw_rows(extra_screw_rows)
    if len(extra) != 2 or {p.cover_index for p in extra} != {0, 1}:
        raise ValueError(PREFIX+'ONE_EXPLICIT_PAIR_PER_COVER_REQUIRED')
    old = saved._screw_rows(row['screws'])
    if any((p.cover_slot_width_mm, p.cover_slot_length_mm, p.strip_diameter_mm) != (9.,13.,5.3)
           or p.cover_slot_rotation_deg not in (0,90) for p in (*old,*extra)):
        raise ValueError(PREFIX+'PAIR_SPECIFICATION_CHANGED')
    opts = ({'cover_thickness_by_id_mm':row['cover_thickness_by_id_mm']}
            if 'cover_thickness_by_id_mm' in row else {'cover_thickness_mm':row['cover_thickness_mm']})
    derived, validated_strip = saved._confirm(base, expected_snapshot=base, identity=saved.HOST,
        seam_u=row['seam_u'], strip_thickness_mm=row['strip_thickness_mm'],
        screw_rows=[asdict(p) for p in (*old,*extra)], _return_base_rows=_return_derived, **opts)
    derived_before = deepcopy(derived)
    points = _explicit_inputs(bounds_by_cover, max_pitch_mm)
    view = _resolve_validated(derived, base, validated_strip, points)
    if derived != derived_before or saved._digest(derived) != saved._digest(derived_before):
        raise ValueError(PREFIX+'SOURCE_CHANGED')
    host = _face(view.body, 'right')
    for index, cover in enumerate(view.covers):
        face = _face(cover, 'outer')
        boundary = cover.render_data.material.exterior
        holes = []
        for group, key, worlds, angle in view.pairs:
            if key == cover.part_key:
                point = _uv(face, worlds[1]); holes.append((boundary.project(Point(point)), group, point, angle))
        for pair in (*old,*extra):
            if pair.cover_index == index:
                point = _uv(face, _world(host,pair.host_u,pair.host_v))
                holes.append((boundary.project(Point(point)),pair.group_id,point,pair.cover_slot_rotation_deg))
        holes.sort(key=lambda h: h[0])
        if len(holes) < 4 or len(holes)%2 or any(abs(a[0]-b[0]) <= 1e-7 for a,b in zip(holes,holes[1:])):
            raise ValueError(PREFIX+'PERIMETER_AMBIGUOUS_OR_ODD')
        for a,b in zip(holes,(*holes[1:],holes[0])):
            if a[3] == b[3]:
                raise ValueError(PREFIX+'ADJACENT_SLOT_ORIENTATION_CONFLICT')
            if hypot(a[2][0]-b[2][0],a[2][1]-b[2][1]) > max_pitch_mm:
                raise ValueError(PREFIX+'MAX_PITCH_EXCEEDED')
    if snapshot != expected_snapshot or snapshot != original:
        raise ValueError(PREFIX+'SOURCE_CHANGED')
    return (view, derived, validated_strip) if _return_derived else view
