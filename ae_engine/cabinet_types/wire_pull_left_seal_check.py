"""Independent left flat-cover seal placement, using the existing overlay cut owner."""
from dataclasses import dataclass
from math import isfinite

from shapely.geometry import Polygon, box

from ..project_feature_codec import _decode, _encode
from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ..sheetmetal_geometry import Vec2
from .wire_pull_holes import _positive, _uv, _world, left_opening_bounds
from .wire_pull_left_pair_check import (
    _left_pair_context, _left_pair_cut, _validate_pair_on_left,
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


def _solve(snapshot, *, expected_snapshot, identity, positions, enabled=True):
    """Prove explicit host U/V positions for one confirmed left flat cover.

    Positions are (stable group_id, host_u, host_v) rows. The established overlay
    owner finds the matching cover coordinates, actual contact and closed solids.
    This preview cannot save or authorize manufacturing.
    """
    source, record = _source(snapshot, expected_snapshot, identity, enabled)
    _validate_positions(positions)
    return _solve_prepared(_prepare(source, record), positions, enabled)


def _source(snapshot, expected_snapshot, identity, enabled):
    if identity != ('box_body', 'left'):
        raise ValueError('WIRE_PULL_LEFT_SEAL_FACE_REQUIRED')
    if not isinstance(snapshot, dict) or expected_snapshot is None or _encode(snapshot)!=_encode(expected_snapshot):
        raise ValueError('WIRE_PULL_LEFT_SEAL_SOURCE_CHANGED')
    if type(enabled) is not bool:
        raise ValueError('WIRE_PULL_LEFT_SEAL_ENABLE_INVALID')
    source=_decode(snapshot)
    record=source.get(KEY)
    if not isinstance(record,dict) or record.get('version') not in (4,9):
        raise ValueError('WIRE_PULL_LEFT_SEAL_SINGLE_LEFT_COVER_REQUIRED')
    return source, record


def _validate_positions(positions):
    if not isinstance(positions,(list,tuple)) or not positions:
        raise ValueError('WIRE_PULL_LEFT_SEAL_POSITIONS_REQUIRED')
    seen=set()
    for row in positions:
        if (not isinstance(row,(tuple,list)) or len(row)!=3 or type(row[0]) is not str
                or not row[0].strip()
                or any(type(v) not in (int,float) or not isfinite(v) for v in row[1:])):
            raise ValueError('WIRE_PULL_LEFT_SEAL_POSITIONS_INVALID')
        if row[0] in seen:
            raise ValueError('WIRE_PULL_LEFT_SEAL_GROUP_DUPLICATE')
        seen.add(row[0])


def _prepare(source, record):
    restored=_restore_project(source,return_fixed_holes=True)
    # v9 restore has already validated its saved fixed-pair digest and its
    # canonical v4 base; serializing its physical result as v4 would erase
    # the existing fixed-pair source, so compare only ordinary v4 directly.
    if record['version']==4:
        canonical=_normalized_snapshot_from_restored_project(source,restored)
        if _encode(canonical)!=_encode(source):
            raise ValueError('WIRE_PULL_LEFT_SEAL_SOURCE_CHANGED')
    proposal,_,physical,fixed=restored
    if physical is None or fixed is not None:
        raise ValueError('WIRE_PULL_LEFT_SEAL_SINGLE_LEFT_COVER_REQUIRED')
    parts,faces,contact=_left_pair_context(physical)
    return record, proposal, physical, parts, faces, contact


def _solve_prepared(prepared, positions, enabled):
    record, proposal, physical, parts, faces, contact = prepared
    host,cover=faces
    prior_footprints=([],[])
    typed_features=([],[])
    results=[]
    original_groups={member.group_id for member in proposal.members}
    if record['version']==9:
        original_groups.add(record['left_fixed_pair_check']['group_id'])
    for group,u,v in positions:
        group_id='seal:left_flat_cover:'+group
        if group_id in original_groups:
            raise ValueError('WIRE_PULL_LEFT_SEAL_GROUP_CONFLICT')
        cu,cv=_uv(cover,_world(host,u,v))
        features=tuple(CircleFeature(
            diameter, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(*center),
            source_type='WIRE_PULL_SEAL',
            source_params=(('group_id',group_id),('face_id',face.face_id)),
        ) for diameter,center,face in ((13.,(u,v),host),(16.,(cu,cv),cover)))
        worlds,footprints=_validate_pair_on_left(parts,faces,contact,features)
        for i,(footprint,feature) in enumerate(zip(footprints,features)):
            if any(footprint.intersects(other) for other in prior_footprints[i]):
                raise ValueError('WIRE_PULL_LEFT_SEAL_GROUPS_OVERLAP')
            prior_footprints[i].append(footprint)
            typed_features[i].append(feature)
        results.append(LeftSealMemberPair(group_id,*features,*worlds))
    cut=_left_pair_cut(physical,proposal,parts,tuple(tuple(row) for row in typed_features)) if enabled else physical
    pairs=tuple(results) if enabled else ()
    return proposal,cut,LeftSealPairsCheck(_resolved_geometry(cut),pairs)


def preview(snapshot, *, expected_snapshot, identity, positions):
    return _solve(snapshot,expected_snapshot=expected_snapshot,identity=identity,positions=positions)[2]


@dataclass(frozen=True)
class LeftSealDefaultPreview:
    positions: tuple[tuple[str, float, float], ...]
    rail_centerlines_u: tuple[float, float]
    rail_corner_ends_v: tuple[float, float]
    rail_offset_mm: float
    opposite_diagonal: bool
    check: LeftSealPairsCheck


def _rectangular_left_seal_rail_source(proposal, host, contact):
    # This operation only has an authority for a single confirmed rectangular
    # aperture. A flat contact patch without a cut does not name a frame.
    opening_bounds = left_opening_bounds(_bare_proposal(proposal))
    if opening_bounds is None:
        raise ValueError('WIRE_PULL_LEFT_SEAL_RETAINED_RIM_REQUIRED')
    opening = box(*opening_bounds)
    if contact.geom_type != 'Polygon' or not contact.is_valid:
        raise ValueError('WIRE_PULL_LEFT_SEAL_RETAINED_RIM_REQUIRED')

    def host_uv(ring):
        return [_uv(host, (host.world_origin[0], y, z)) for y, z in ring.coords]

    supported = Polygon(host_uv(contact.exterior), [host_uv(r) for r in contact.interiors])
    supported = supported.intersection(box(*host.flat_bounds))
    if supported.geom_type != 'Polygon' or not supported.is_valid:
        raise ValueError('WIRE_PULL_LEFT_SEAL_RETAINED_RIM_REQUIRED')
    outer = Polygon(supported.exterior)
    if (not outer.equals(box(*outer.bounds)) or not outer.contains_properly(opening)
            or supported.intersection(opening).area > TOL
            or opening.boundary.difference(supported.boundary.buffer(TOL)).length > TOL):
        raise ValueError('WIRE_PULL_LEFT_SEAL_RETAINED_RIM_REQUIRED')

    # For a rectangular retained rim, side-rail corner ends are the
    # intersections with the two cross-rail centerlines. Derive those rails
    # from the proven actual contact and CUTTING opening, not nominal stock.
    u0, v0, u1, v1 = outer.bounds
    a, b, c, d = opening.bounds
    return ((u0 + a) / 2, (u1 + c) / 2), ((v0 + b) / 2, (v1 + d) / 2)


def _default_layout(prepared, rail_offset_mm, opposite_diagonal):
    """Derive exactly two positions on a confirmed left-opening rim."""
    _, proposal, _, _, (host, _), contact = prepared
    rails, ends = _rectangular_left_seal_rail_source(proposal, host, contact)
    try:
        offset = _positive(proposal.options.defaults.seal_offset if rail_offset_mm is None else rail_offset_mm)
    except (ValueError, OverflowError):
        raise ValueError('WIRE_PULL_LEFT_SEAL_RAIL_OFFSET_INVALID') from None
    opposite = proposal.options.opposite_diagonal if opposite_diagonal is None else opposite_diagonal
    if type(opposite) is not bool:
        raise ValueError('WIRE_PULL_LEFT_SEAL_DIAGONAL_INVALID')
    lo, hi = ends
    if offset >= hi - lo:
        raise ValueError('WIRE_PULL_LEFT_SEAL_RAIL_OFFSET_EXCEEDS_SPAN')
    left, right = rails
    bottom, top = lo + offset, hi - offset
    positions = (('default-low-u', left, bottom if opposite else top),
                 ('default-high-u', right, top if opposite else bottom))
    return positions, rails, ends, offset, opposite


def _solve_default(snapshot, *, expected_snapshot, identity, enabled=True,
                   rail_offset_mm=None, opposite_diagonal=None, saved_positions=None):
    # Reuse evidence within this request only. A new preview, confirm, or
    # reopen always validates current source independently.
    source, record = _source(snapshot, expected_snapshot, identity, enabled)
    prepared = _prepare(source, record)
    positions, rails, ends, offset, opposite = _default_layout(
        prepared, rail_offset_mm, opposite_diagonal,
    )
    if saved_positions is not None and saved_positions != [list(item) for item in positions]:
        raise ValueError('WIRE_PULL_LEFT_SEAL_DEFAULT_SOURCE_CHANGED')
    _validate_positions(positions)
    proposal, physical, check = _solve_prepared(prepared, positions, enabled)
    return proposal, physical, LeftSealDefaultPreview(positions, rails, ends, offset, opposite, check)


def preview_default(snapshot, *, expected_snapshot, identity, rail_offset_mm=None, opposite_diagonal=None):
    return _solve_default(
        snapshot, expected_snapshot=expected_snapshot, identity=identity,
        rail_offset_mm=rail_offset_mm, opposite_diagonal=opposite_diagonal,
    )[2]
