"""Explicit ordinary screw pairs on already validated independent left seats.

Only operator corner centres and initial orientation are persisted. The existing
physical feature/overlay owners derive the matching CUTTING and closed shells.
"""
from dataclasses import dataclass, replace
from math import isclose, isfinite

from shapely.geometry import Polygon
from shapely.ops import unary_union

from ..physical_sheet_features import with_physical_sheet_features
from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ..sheetmetal_geometry import Vec2
from .wire_pull_holes import (_face, _uv, _world, _fixed_division_count,
                              FIXED_LAYOUT_SPAN_TIERS)
from .wire_pull_left_pair_check import (_feature, _validate_overlay_pair,
                                        build_cover_slot_feature)
from .wire_pull_project import _side_flat_cover_contact_skins
from .wire_pull_saved_export import _volume
from .wire_pull_shared_opening_strip_check import _cover
from .wire_pull_topology import TOL, _require_closed, resolve

_PREFIX = 'WIRE_PULL_INDEPENDENT_COVER_FIXED_'


@dataclass(frozen=True)
class IndependentFixedPair:
    opening_id: str
    group_id: str
    host_world: tuple
    cover_world: tuple
    rotation_deg: int
    host_feature: object
    cover_feature: object


def parse_rows(rows, active_ids):
    if not isinstance(rows, (list, tuple)) or not rows:
        raise ValueError(_PREFIX+'SOURCE_INVALID')
    result = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            raise ValueError(_PREFIX+'SOURCE_INVALID')
        key, bounds, rotation = row
        if (type(key) is not str or key not in active_ids or key in result):
            raise ValueError(_PREFIX+'OPENING_IDS_CHANGED')
        if (not isinstance(bounds, (list, tuple)) or len(bounds) != 4
                or any(type(v) not in (int,float) or not isfinite(v) for v in bounds)
                or type(rotation) is not int or rotation not in (0,90)
                or not bounds[0] < bounds[2] or not bounds[1] < bounds[3]):
            raise ValueError(_PREFIX+'SOURCE_INVALID')
        result[key] = (tuple(float(v) for v in bounds), rotation)
    return result


def canonical_rows(inputs, active_ids):
    return [[key, list(inputs[key][0]), inputs[key][1]] for key in active_ids if key in inputs]


def _perimeter(bounds, options):
    """Four explicit corner centres, plus strict tier division on each edge.

    The clockwise sequence visits each corner once; opposite edges have the
    same number of divisions, so alternating orientation also closes the loop.
    """
    u0,v0,u1,v1 = bounds
    corners = ((u0,v0),(u1,v0),(u1,v1),(u0,v1))
    options = replace(options, fixed_layout=FIXED_LAYOUT_SPAN_TIERS)
    for a,b in zip(corners, (*corners[1:],corners[0])):
        span = max(abs(b[0]-a[0]),abs(b[1]-a[1]))
        n = _fixed_division_count(span, options)
        for i in range(n):
            yield tuple(x+(y-x)*i/n for x,y in zip(a,b))


def _verify_cut(old, new, footprints, thickness):
    if old.mounting_faces != new.mounting_faces:
        raise ValueError(_PREFIX+'FACE_CHANGED')
    a,b = old.render_data.material,new.render_data.material
    if (not a.covers(b) or len(b.interiors)!=len(a.interiors)+len(footprints)
            or a.difference(b).symmetric_difference(unary_union(footprints)).area>TOL
            or not isclose(_volume(old.world_triangles)-_volume(new.world_triangles),
                           (a.area-b.area)*thickness,rel_tol=1e-10,abs_tol=TOL)):
        raise ValueError(_PREFIX+'THROUGH_MATERIAL_UNVERIFIED')
    _require_closed(new.world_triangles)


def cut(physical, proposal, host, placements, checked, active_ids, rows):
    """Validate the entire request against the unchanged canonical seat stock.

    Check all pairs before cutting; reject duplicate/touching footprints across
    the entire body, rather than validating each cover in isolation.
    """
    inputs = parse_rows(rows, active_ids)
    body = physical.part('box_body')
    host_features, host_footprints, pairs = [], [], []
    cover_features, cover_footprints, contact_witnesses = {}, {}, {}
    for key, seat in zip(active_ids, checked):
        if key not in inputs:
            continue
        cover = seat[0]
        face = _face(cover,'outer')
        bounds, rotation = inputs[key]
        contact_skins = _side_flat_cover_contact_skins(body,cover,host.world_origin[0],-1)
        contact = contact_skins[0].intersection(contact_skins[1])
        features, footprints, projected = [], [], []
        for index,(u,v) in enumerate(_perimeter(bounds,proposal.options)):
            group = cover.part_key+':ordinary:'+str(index)
            if any(m.group_id==group for m in proposal.members):
                raise ValueError(_PREFIX+'GROUP_CONFLICT')
            cu,cv = _uv(face,_world(host,u,v))
            angle = (rotation+90*index)%180
            h = _feature(CircleFeature(5.3,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(u,v)),group,'left')
            c = _feature(build_cover_slot_feature(u=cu,v=cv,width_mm=9,length_mm=13,rotation_deg=angle),group,'outer')
            worlds,shapes = _validate_overlay_pair((body,cover),(host,face),contact,(h,c),(1,2),_PREFIX)
            if (any(shapes[0].distance(p)<=TOL for p in host_footprints)
                    or any(shapes[1].distance(p)<=TOL for p in footprints)):
                raise ValueError(_PREFIX+'HOLE_CONFLICT')
            host_footprints.append(shapes[0]); footprints.append(shapes[1])
            for surface,shape in zip((host,face),shapes):
                projected.append(Polygon([_world(surface,u,v)[1:] for u,v in shape.exterior.coords]))
            host_features.append(h); features.append(c)
            pairs.append(IndependentFixedPair(key,group,*worlds,angle,h,c))
        cover_features[key] = tuple(features)
        cover_footprints[key] = tuple(footprints)
        contact_witnesses[key] = contact.difference(unary_union(projected))
    renders = {p.part_key:p.render_data for p in physical.parts}
    renders['box_body'] = with_physical_sheet_features('box_body',body.render_data,tuple(host_features))
    rebuilt = resolve(proposal.spec,render_transform=lambda key,_:renders[key])
    new_body = rebuilt.part('box_body')
    _verify_cut(body,new_body,host_footprints,proposal.spec.thickness)
    if (rebuilt.joint_graph!=physical.joint_graph or rebuilt.outside_bounds!=physical.outside_bounds
            or any(rebuilt.part(p.part_key)!=p for p in physical.parts if p.part_key!='box_body')):
        raise ValueError(_PREFIX+'ASSEMBLY_CHANGED')
    covers, areas = [], []
    for key,seat in zip(active_ids,checked):
        old = seat[0]
        if key not in cover_features:
            covers.append(old)
            skins = _side_flat_cover_contact_skins(new_body,old,host.world_origin[0],-1)
            actual = skins[0].intersection(skins[1])
            if not isclose(actual.area,seat[3],abs_tol=TOL,rel_tol=0.):
                raise ValueError(_PREFIX+'OTHER_CONTACT_CHANGED')
            areas.append(actual.area)
            continue
        bounds,t = placements[key]
        local = tuple(v-host.flat_bounds[i%2] for i,v in enumerate(bounds))
        features = cover_features[key]
        new = _cover(host,old.part_key,proposal.spec,local,t,features=features)
        _verify_cut(old,new,cover_footprints[key],t)
        skins = _side_flat_cover_contact_skins(new_body,new,host.world_origin[0],-1)
        contact = skins[0].intersection(skins[1])
        if contact.area<=TOL or contact.symmetric_difference(contact_witnesses[key]).area>TOL:
            raise ValueError(_PREFIX+'CONTACT_CHANGED')
        areas.append(contact.area)
        covers.append(new)
    return rebuilt,tuple(covers),tuple(pairs),tuple(areas)
