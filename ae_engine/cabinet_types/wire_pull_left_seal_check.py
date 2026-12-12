"""Shared single-side flat-cover seal placement, using the existing overlay cut owner."""
from dataclasses import dataclass, replace
from math import isfinite

from shapely.geometry import Polygon, box

from ..project_feature_codec import _decode, _encode
from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ..sheetmetal_geometry import Vec2
from .wire_pull_holes import _positive, _uv, _world, left_opening_bounds, right_opening_bounds
from .wire_pull_left_pair_check import (
    _side_pair_context, _side_pair_cut, _validate_pair_on_side,
)
from .wire_pull_project import (
    KEY, _bare_proposal, _normalized_snapshot_from_restored_project, _resolved_geometry, _restore_project,
)
from .wire_pull_topology import TOL


@dataclass(frozen=True)
class LeftSealMemberPair:
    group_id: str
    host_feature: CircleFeature
    cover_feature: CircleFeature
    host_world: tuple
    cover_world: tuple


@dataclass(frozen=True)
class LeftSealPairsCheck:
    geometry: object
    pairs: tuple[LeftSealMemberPair, ...]
    warnings: tuple = ('WIRE_PULL_LEFT_SEAL_CHECK_ONLY',)


def _solve(snapshot, *, expected_snapshot, identity, positions, enabled=True, side='left'):
    """Prove explicit host U/V positions for one confirmed side flat cover.

    Positions are (stable group_id, host_u, host_v) rows. The established overlay
    owner finds the matching cover coordinates, actual contact and closed solids.
    This preview cannot save or authorize manufacturing.
    """
    source, record = _source(snapshot, expected_snapshot, identity, enabled, side)
    _validate_positions(positions, side)
    return _solve_prepared(_prepare(source, record, side), positions, enabled)


def _source(snapshot, expected_snapshot, identity, enabled, side):
    if side not in ('left','right'):
        raise ValueError('WIRE_PULL_SIDE_SEAL_FACE_REQUIRED')
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    if identity != ('box_body', side):
        raise ValueError(prefix+'FACE_REQUIRED')
    if not isinstance(snapshot, dict) or expected_snapshot is None or _encode(snapshot)!=_encode(expected_snapshot):
        raise ValueError(prefix+'SOURCE_CHANGED')
    if type(enabled) is not bool:
        raise ValueError(prefix+'ENABLE_INVALID')
    source=_decode(snapshot)
    record=source.get(KEY)
    if not isinstance(record,dict) or record.get('version') not in ((4,9) if side=='left' else (5,)):
        raise ValueError(prefix+'SINGLE_'+side.upper()+'_COVER_REQUIRED')
    return source, record


def _validate_positions(positions, side):
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    if not isinstance(positions,(list,tuple)) or not positions:
        raise ValueError(prefix+'POSITIONS_REQUIRED')
    seen=set()
    for row in positions:
        if (not isinstance(row,(tuple,list)) or len(row)!=3 or type(row[0]) is not str
                or not row[0].strip()
                or any(type(v) not in (int,float) or not isfinite(v) for v in row[1:])):
            raise ValueError(prefix+'POSITIONS_INVALID')
        if row[0] in seen:
            raise ValueError(prefix+'GROUP_DUPLICATE')
        seen.add(row[0])


def _prepare(source, record, side):
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    restored=_restore_project(source,return_fixed_holes=True)
    # v9 restore has already validated its saved fixed-pair digest and its
    # canonical v4 base; serializing its physical result as v4 would erase
    # the existing fixed-pair source. Compare ordinary and opposed stock directly.
    if record['version'] in (4,5,6):
        canonical=_normalized_snapshot_from_restored_project(source,restored)
        if _encode(canonical)!=_encode(source):
            raise ValueError(prefix+'SOURCE_CHANGED')
    proposal,_,physical,fixed=restored
    if physical is None or fixed is not None:
        raise ValueError(prefix+'SINGLE_'+side.upper()+'_COVER_REQUIRED')
    parts,faces,contact=_side_pair_context(physical, side)
    return record, proposal, physical, parts, faces, contact, side


def _solve_prepared(prepared, positions, enabled, *, opposed_preview=False):
    record, proposal, physical, parts, faces, contact, side = prepared
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    host,cover=faces
    prior_footprints=([],[])
    typed_features=([],[])
    results=[]
    original_groups={member.group_id for member in proposal.members}
    if record['version']==9:
        original_groups.add(record['left_fixed_pair_check']['group_id'])
    for group,u,v in positions:
        group_id='seal:'+side+'_flat_cover:'+group
        if group_id in original_groups:
            raise ValueError(prefix+'GROUP_CONFLICT')
        cu,cv=_uv(cover,_world(host,u,v))
        features=tuple(CircleFeature(
            diameter, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(*center),
            source_type='WIRE_PULL_SEAL',
            source_params=(('group_id',group_id),('face_id',face.face_id)),
        ) for diameter,center,face in ((13.,(u,v),host),(16.,(cu,cv),cover)))
        worlds,footprints=_validate_pair_on_side(parts,faces,contact,features,side)
        for i,(footprint,feature) in enumerate(zip(footprints,features)):
            if any(footprint.intersects(other) for other in prior_footprints[i]):
                raise ValueError(prefix+'GROUPS_OVERLAP')
            prior_footprints[i].append(footprint)
            typed_features[i].append(feature)
        results.append(LeftSealMemberPair(group_id,*features,*worlds))
    cut = (_side_pair_cut(physical, proposal, parts, tuple(tuple(row) for row in typed_features), side,
                          opposed_preview=opposed_preview) if enabled else physical)
    pairs=tuple(results) if enabled else ()
    return proposal,cut,LeftSealPairsCheck(_resolved_geometry(cut),pairs,(prefix+'CHECK_ONLY',))


def preview(snapshot, *, expected_snapshot, identity, positions, side='left'):
    return _solve(snapshot,expected_snapshot=expected_snapshot,identity=identity,positions=positions,side=side)[2]


@dataclass(frozen=True)
class LeftSealDefaultPreview:
    positions: tuple[tuple[str, float, float], ...]
    rail_centerlines_u: tuple[float, float]
    rail_corner_ends_v: tuple[float, float]
    rail_offset_mm: float
    opposite_diagonal: bool
    check: LeftSealPairsCheck


def _rectangular_side_seal_rail_source(proposal, host, contact, side):
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    # This operation only has an authority for a single confirmed rectangular
    # aperture. A flat contact patch without a cut does not name a frame.
    opening_bounds = (left_opening_bounds if side=='left' else right_opening_bounds)(_bare_proposal(proposal))
    if opening_bounds is None:
        raise ValueError(prefix+'RETAINED_RIM_REQUIRED')
    opening = box(*opening_bounds)
    if contact.geom_type != 'Polygon' or not contact.is_valid:
        raise ValueError(prefix+'RETAINED_RIM_REQUIRED')

    def host_uv(ring):
        return [_uv(host, (host.world_origin[0], y, z)) for y, z in ring.coords]

    supported = Polygon(host_uv(contact.exterior), [host_uv(r) for r in contact.interiors])
    supported = supported.intersection(box(*host.flat_bounds))
    if supported.geom_type != 'Polygon' or not supported.is_valid:
        raise ValueError(prefix+'RETAINED_RIM_REQUIRED')
    outer = Polygon(supported.exterior)
    if (not outer.equals(box(*outer.bounds)) or not outer.contains_properly(opening)
            or supported.intersection(opening).area > TOL
            or opening.boundary.difference(supported.boundary.buffer(TOL)).length > TOL):
        raise ValueError(prefix+'RETAINED_RIM_REQUIRED')

    # For a rectangular retained rim, side-rail corner ends are the
    # intersections with the two cross-rail centerlines. Derive those rails
    # from the proven actual contact and CUTTING opening, not nominal stock.
    u0, v0, u1, v1 = outer.bounds
    a, b, c, d = opening.bounds
    return ((u0 + a) / 2, (u1 + c) / 2), ((v0 + b) / 2, (v1 + d) / 2)


def _default_layout(prepared, rail_offset_mm, opposite_diagonal):
    """Derive exactly two positions on a confirmed side-opening rim."""
    _, proposal, _, _, (host, _), contact, side = prepared
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    rails, ends = _rectangular_side_seal_rail_source(proposal, host, contact, side)
    try:
        offset = _positive(proposal.options.defaults.seal_offset if rail_offset_mm is None else rail_offset_mm)
    except (ValueError, OverflowError):
        raise ValueError(prefix+'RAIL_OFFSET_INVALID') from None
    opposite = proposal.options.opposite_diagonal if opposite_diagonal is None else opposite_diagonal
    if type(opposite) is not bool:
        raise ValueError(prefix+'DIAGONAL_INVALID')
    lo, hi = ends
    if offset >= hi - lo:
        raise ValueError(prefix+'RAIL_OFFSET_EXCEEDS_SPAN')
    left, right = rails
    bottom, top = lo + offset, hi - offset
    positions = (('default-low-u', left, bottom if opposite else top),
                 ('default-high-u', right, top if opposite else bottom))
    return positions, rails, ends, offset, opposite


def _solve_default(snapshot, *, expected_snapshot, identity, enabled=True,
                   rail_offset_mm=None, opposite_diagonal=None, saved_positions=None, side='left'):
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    # Reuse evidence within this request only. A new preview, confirm, or
    # reopen always validates current source independently.
    source, record = _source(snapshot, expected_snapshot, identity, enabled, side)
    prepared = _prepare(source, record, side)
    positions, rails, ends, offset, opposite = _default_layout(
        prepared, rail_offset_mm, opposite_diagonal,
    )
    if saved_positions is not None and saved_positions != [list(item) for item in positions]:
        raise ValueError(prefix+'DEFAULT_SOURCE_CHANGED')
    _validate_positions(positions, side)
    proposal, physical, check = _solve_prepared(prepared, positions, enabled)
    return proposal, physical, LeftSealDefaultPreview(positions, rails, ends, offset, opposite, check)


def preview_default(snapshot, *, expected_snapshot, identity, rail_offset_mm=None, opposite_diagonal=None, side='left'):
    return _solve_default(
        snapshot, expected_snapshot=expected_snapshot, identity=identity,
        rail_offset_mm=rail_offset_mm, opposite_diagonal=opposite_diagonal, side=side,
    )[2]


def _prepare_opposed_right(snapshot, expected_snapshot, identity):
    prefix = 'WIRE_PULL_OPPOSED_RIGHT_SEAL_'
    if identity != ('box_body', 'right'):
        raise ValueError(prefix+'FACE_REQUIRED')
    if not isinstance(snapshot, dict) or expected_snapshot is None or _encode(snapshot) != _encode(expected_snapshot):
        raise ValueError(prefix+'SOURCE_CHANGED')
    source = _decode(snapshot)
    record = source.get(KEY)
    if not isinstance(record, dict) or type(record.get('version')) is not int or record['version'] != 6:
        raise ValueError(prefix+'DUAL_COVER_SOURCE_REQUIRED')
    return _prepare(source, record, 'right')


def _opposed_right_check(prepared, positions):
    _validate_positions(positions, 'right')
    _, _, check = _solve_prepared(prepared, positions, True, opposed_preview=True)
    return replace(check, warnings=('WIRE_PULL_OPPOSED_RIGHT_SEAL_CHECK_ONLY',))


def preview_opposed_right(snapshot, *, expected_snapshot, identity, positions):
    """Detached only: the original v6 source stays the sole manufacturing input."""
    return _opposed_right_check(_prepare_opposed_right(snapshot, expected_snapshot, identity), positions)


def preview_opposed_right_default(snapshot, *, expected_snapshot, identity, rail_offset_mm, opposite_diagonal):
    prepared = _prepare_opposed_right(snapshot, expected_snapshot, identity)
    positions, rails, ends, offset, opposite = _default_layout(prepared, rail_offset_mm, opposite_diagonal)
    return LeftSealDefaultPreview(positions, rails, ends, offset, opposite,
                                  _opposed_right_check(prepared, positions))
