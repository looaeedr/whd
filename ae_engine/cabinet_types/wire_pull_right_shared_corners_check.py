"""Explicit right shared-cover corner pair proof; detached CHECK only."""
from dataclasses import dataclass
from copy import deepcopy
from shapely.geometry import Polygon
from shapely.ops import unary_union
from ..physical_sheet_features import with_physical_sheet_features
from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ..sheetmetal_geometry import Vec2
from .wire_pull_holes import (_face, _uv, _world, confirm_topology, _fixed_division_count,
                              HoleDefaults, HoleOptions, FIXED_LAYOUT_LEGACY)
from .wire_pull_left_pair_check import _feature, _validate_overlay_pair, build_cover_slot_feature
from .wire_pull_project import _resolved_geometry, _side_flat_cover_contact_skins
from .wire_pull_topology import TOL, resolve as resolve_topology
from .wire_pull_shared_opening_strip_check import _cover, resolve_right_shared_opening_strip_check
from .wire_pull_independent_cover_fixed_pairs import _verify_cut
from . import wire_pull_right_shared_strip_project as saved

_PREFIX = 'WIRE_PULL_RIGHT_SHARED_CORNERS_'
_IDS = ('right_shared_opening_cover_a', 'right_shared_opening_cover_b')


@dataclass(frozen=True)
class RightSharedCornersCheck:
    body: object
    covers: tuple
    strip: object
    pairs: tuple
    warning_code: str = _PREFIX+'CHECK_ONLY'


def _explicit_inputs(bounds_by_cover, pitch_mm):
    if not isinstance(bounds_by_cover, dict) or set(bounds_by_cover) != set(_IDS):
        raise ValueError(_PREFIX+'EXPLICIT_CORNER_SOURCES_REQUIRED')
    pitch = saved._record_field(pitch_mm, 'max_pitch_mm')
    if pitch <= TOL:
        raise ValueError(_PREFIX+'PITCH_INVALID')
    options = HoleOptions(defaults=HoleDefaults(fixed_pitch=pitch), fixed_layout=FIXED_LAYOUT_LEGACY)
    output = {}
    for key in _IDS:
        item = bounds_by_cover[key]
        if not isinstance(item, dict) or set(item) != {'corner_centers_uv', 'first_rotation_deg'}:
            raise ValueError(_PREFIX+'EXPLICIT_CORNER_SOURCES_REQUIRED')
        raw = item['corner_centers_uv']
        if not isinstance(raw,(list,tuple)) or len(raw)!=4:
            raise ValueError(_PREFIX+'EXPLICIT_CORNER_SOURCES_REQUIRED')
        vals = tuple(saved._record_field(v,'corner_center') for v in raw)
        u0,v0,u1,v1 = vals
        rot=item['first_rotation_deg']
        if u0>=u1 or v0>=v1 or type(rot) is not int or rot not in (0,90):
            raise ValueError(_PREFIX+'CORNER_SOURCE_INVALID')
        corners=((u0,v0),(u1,v0),(u1,v1),(u0,v1))
        points=[]
        for a,b in zip(corners,(*corners[1:],corners[0])):
            span=max(abs(b[0]-a[0]),abs(b[1]-a[1]))
            n=_fixed_division_count(span,options)
            points.extend(tuple(x+(y-x)*i/n for x,y in zip(a,b)) for i in range(n))
        output[key]=tuple((point,(rot+90*i)%180) for i,point in enumerate(points))
    return output


def resolve(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm, _return_validated_strip=False):
    """Check explicit centres and real through cuts; does not change/save source."""
    if snapshot != expected_snapshot:
        raise ValueError(_PREFIX+'SOURCE_CHANGED')
    source = deepcopy(snapshot)
    points = _explicit_inputs(bounds_by_cover,max_pitch_mm)
    base, validated_strip = saved.validate(source, _return_base_rows=_return_validated_strip)
    result = _resolve_validated(source, base, validated_strip, points)
    if snapshot != source or expected_snapshot != source:
        raise ValueError(_PREFIX+'SOURCE_CHANGED')
    return (result, validated_strip) if _return_validated_strip else result


def _resolve_validated(source, base, validated_strip, points):
    # Called only from public source validation above or the same full-pair
    # transaction that generated and resolved the derived strip record.
    _, view, _ = validated_strip[:3]
    row=source['wire_pull_standard'][saved.RECORD]
    from .wire_pull_dual_endcap_fastener_manufacturing_project import validate as validate_v24
    from .wire_pull_dual_endcap_fastener_project import _base_and_bands
    from .wire_pull_head_tail_flat_cover_project import _dual_validate
    from .wire_pull_project import project_wire_pull_opening_controls
    checked, _, _, _ = validate_v24(base)
    dual, _, _ = _base_and_bands(checked)
    original, _, _ = _dual_validate(dual)
    proposal,_ = project_wire_pull_opening_controls(original)
    stock=confirm_topology(proposal.spec,proposal,manual=proposal.manual)
    body=stock.part('box_body');host=_face(body,'right')
    if host.outward_normal != (1.,0.,0.) or _resolved_geometry(stock).part('box_body') != view.geometry.part('box_body'):
        raise ValueError(_PREFIX+'HOST_SOURCE_CHANGED')
    cover_t=(saved._individual_thicknesses(row['cover_thickness_by_id_mm'])
             if 'cover_thickness_by_id_mm' in row else {key:saved._record_field(row['cover_thickness_mm'],'cover_thickness_mm') for key in _IDS})
    bare=resolve_right_shared_opening_strip_check(original,identity=('box_body','right'),seam_u=row['seam_u'],
        strip_thickness_mm=row['strip_thickness_mm'],cover_thickness_mm=cover_t,screws=saved._screw_rows(row['screws']))
    if tuple(p.part_key for p in bare.covers)!=_IDS:
        raise ValueError(_PREFIX+'COVER_IDS_CHANGED')
    body_features=[];body_footprints=[];cover_features={key:[] for key in _IDS};cover_footprints={key:[] for key in _IDS};pairs=[]
    contact_witnesses={}
    used_groups={r.group_id for r in saved._screw_rows(row['screws'])} | {m.group_id for m in proposal.members}
    for cover in bare.covers:
        face=_face(cover,'outer')
        outer,inner=_side_flat_cover_contact_skins(body,cover,host.world_origin[0],1)
        contact=outer.intersection(inner)
        projected_slots=[]
        for i,((u,v),angle) in enumerate(points[cover.part_key]):
            group=cover.part_key+':body-corner:'+str(i)
            if group in used_groups: raise ValueError(_PREFIX+'GROUP_CONFLICT')
            used_groups.add(group)
            cu,cv=_uv(face,_world(host,u,v))
            hole=_feature(CircleFeature(5.3,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(u,v)),group,'right')
            slot=_feature(build_cover_slot_feature(u=cu,v=cv,width_mm=9.,length_mm=13.,rotation_deg=angle),group,'outer')
            worlds,shapes=_validate_overlay_pair((body,cover),(host,face),contact,(hole,slot),(1,2),_PREFIX)
            if abs(worlds[1][0]-worlds[0][0]-cover_t[cover.part_key])>TOL:
                raise ValueError(_PREFIX+'THICKNESS_SOURCE_CHANGED')
            if any(shapes[0].distance(p)<=TOL for p in body_footprints) or any(shapes[1].distance(p)<=TOL for p in cover_footprints[cover.part_key]):
                raise ValueError(_PREFIX+'PAIR_CONFLICT')
            body_features.append(hole);body_footprints.append(shapes[0])
            cover_features[cover.part_key].append(slot);cover_footprints[cover.part_key].append(shapes[1])
            projected_slots.append(Polygon([_world(face,x,y)[1:] for x,y in shapes[1].exterior.coords]))
            pairs.append((group,cover.part_key,worlds,angle))
        contact_witnesses[cover.part_key]=contact.difference(unary_union(projected_slots))
    renders={p.part_key:p.render_data for p in stock.parts}
    renders['box_body']=with_physical_sheet_features('box_body',body.render_data,tuple(body_features))
    rebuilt=resolve_topology(proposal.spec,render_transform=lambda key,_:renders[key])
    new_body=rebuilt.part('box_body');_verify_cut(body,new_body,body_footprints,proposal.spec.thickness)
    if (rebuilt.joint_graph!=stock.joint_graph or rebuilt.outside_bounds!=stock.outside_bounds
            or any(rebuilt.part(p.part_key)!=p for p in stock.parts if p.part_key!='box_body')):
        raise ValueError(_PREFIX+'OTHER_SOURCE_CHANGED')
    covers=[]
    for old in bare.covers:
        face=_face(old,'outer'); _,_,w,h=face.flat_bounds
        c0=_uv(host,_world(face,0.,0.)); c1=_uv(host,_world(face,w,h))
        hu,hv,_,_=host.flat_bounds
        footprint=(min(c0[0],c1[0])-hu,min(c0[1],c1[1])-hv,max(c0[0],c1[0])-hu,max(c0[1],c1[1])-hv)
        new=_cover(host,old.part_key,proposal.spec,footprint,cover_t[old.part_key],
                   features=cover_features[old.part_key],base_render=old.render_data)
        _verify_cut(old,new,cover_footprints[old.part_key],cover_t[old.part_key])
        host_skin, cover_skin = _side_flat_cover_contact_skins(new_body,new,host.world_origin[0],1)
        remaining = host_skin.intersection(cover_skin)
        if remaining.area <= TOL or remaining.symmetric_difference(contact_witnesses[old.part_key]).area > TOL:
            raise ValueError(_PREFIX+'BODY_CONTACT_CHANGED')
        old_s,new_s=_side_flat_cover_contact_skins(bare.strip,old,host.world_origin[0],1),_side_flat_cover_contact_skins(bare.strip,new,host.world_origin[0],1)
        if old_s[0].intersection(old_s[1]).symmetric_difference(new_s[0].intersection(new_s[1])).area>TOL:
            raise ValueError(_PREFIX+'STRIP_SEAT_CHANGED')
        covers.append(new)
    return RightSharedCornersCheck(new_body,tuple(covers),bare.strip,tuple(pairs))
