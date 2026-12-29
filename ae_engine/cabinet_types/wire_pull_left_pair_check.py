"""Detached explicit left-cover pair proof; not a saved or export receipt."""
from dataclasses import dataclass, replace
from math import isclose, isfinite
from pathlib import Path
from shapely.geometry import Polygon, box
from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ..physical_sheet_features import with_physical_sheet_features
from ..project_feature_codec import _encode
from ..sheetmetal_feature_core import CircleFeature, ProfileFeature, FeatureAnchor
from ..sheetmetal_feature_surface import _feature_footprint
from ..sheetmetal_geometry import Vec2
from .wire_pull_face_selection import _left_overlay_face, _right_overlay_face
from .wire_pull_holes import _face, _uv, _world, _protected_ink, _slot
from .wire_pull_project import (_bare_proposal, _left_flat_cover_source, _resolved_geometry,
    _side_flat_cover_contact_skins, _attach_right_flat_cover, _merge_opposed_side_covers)
from .wire_pull_saved_export import _read, _volume
from .wire_pull_topology import resolve, TOL


@dataclass(frozen=True)
class LeftFixedPairCheck:
    source_sha256: str
    group_id: str
    host_feature: object
    cover_feature: object
    host_world: tuple
    cover_world: tuple
    geometry: object
    warnings: tuple = ('WIRE_PULL_LEFT_FIXED_PAIR_CHECK_ONLY',)


def build_cover_slot_feature(*, u, v, width_mm, length_mm, rotation_deg):
    """Create one explicit finished-face slot input; not a manufacturing receipt."""
    if (any(type(value) not in (int, float) or not isfinite(value)
            for value in (u, v, width_mm, length_mm, rotation_deg))
            or rotation_deg not in (0, 90)):
        raise ValueError('WIRE_PULL_LEFT_PAIR_EXPLICIT_SLOT_INVALID')
    return ProfileFeature(
        points=_slot(width_mm, length_mm),
        anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,
        offset=Vec2(u, v),
        rotation_deg=rotation_deg,
    )


def _feature(feature, group, face):
    if (not isinstance(feature,(CircleFeature,ProfileFeature))
            or feature.anchor is not FeatureAnchor.ABSOLUTE_FINISHED_FACE
            or feature.layer!='CUTTING' or feature.source_type is not None
            or feature.source_params or (isinstance(feature,ProfileFeature) and feature.layered_profiles)):
        raise ValueError('WIRE_PULL_LEFT_PAIR_EXPLICIT_FEATURE_REQUIRED')
    _encode(feature)
    point=feature.offset
    if (any(isinstance(v,bool) or not isinstance(v,(int,float)) or not isfinite(v) for v in (point.x,point.y))):
        raise ValueError('WIRE_PULL_LEFT_PAIR_EXPLICIT_FEATURE_REQUIRED')
    return replace(feature,source_type='WIRE_PULL_FIXED',source_params=(('group_id',group),('face_id',face)))


def propose(project_path, *, expected_source_sha256, identity, group_id, axis, host_feature, cover_feature):
    if (not isinstance(expected_source_sha256,str) or len(expected_source_sha256)!=64
            or any(c not in '0123456789abcdef' for c in expected_source_sha256)):
        raise ValueError('WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED')
    if (identity!=('box_body','left') or not isinstance(axis,tuple)
            or any(type(value) is not int for value in axis) or axis not in ((1,0,0),(-1,0,0))):
        raise ValueError('WIRE_PULL_LEFT_PAIR_AXIS_OR_FACE_INVALID')
    if not isinstance(group_id,str) or not group_id.strip():
        raise ValueError('WIRE_PULL_LEFT_PAIR_GROUP_REQUIRED')
    digest,proposal,renders,snapshot,physical,fixed=_read(Path(project_path).absolute(),expected_source_sha256)
    return _from_source(digest,proposal,snapshot,physical,fixed,identity=identity,group_id=group_id,axis=axis,host_feature=host_feature,cover_feature=cover_feature)[0]


def _side_pair_context(physical, side):
    if side not in ('left', 'right'):
        raise ValueError('WIRE_PULL_SIDE_PAIR_FACE_REQUIRED')
    prefix = 'WIRE_PULL_'+side.upper()+'_PAIR_'
    sign = -1 if side == 'left' else 1
    overlay = _left_overlay_face if side == 'left' else _right_overlay_face
    geometry=_resolved_geometry(physical)
    body=physical.part('box_body');cover=physical.part(side+'_flat_cover')
    host_face=_face(body,side);cover_face=_face(cover,'outer')
    if (overlay(geometry)!=cover_face or host_face.outward_normal!=(sign,0,0)
            or cover_face.outward_normal!=(sign,0,0)):
        raise ValueError(prefix+'JOINT_SOURCE_REQUIRED')
    host,inner=_side_flat_cover_contact_skins(body,cover,host_face.world_origin[0],sign)
    contact=host.intersection(inner)
    return (body,cover),(host_face,cover_face),contact


def _validate_pair_on_side(parts,faces,contact,features,side):
    return _validate_overlay_pair(parts, faces, contact, features, (1, 2),
                                  'WIRE_PULL_'+side.upper()+'_PAIR_')


def _validate_overlay_pair(parts, faces, contact, features, plane_axes, prefix):
    def project(point):
        return tuple(point[i] for i in plane_axes)

    worlds = tuple(_world(face, f.offset.x, f.offset.y) for face, f in zip(faces, features))
    if any(abs(a-b)>TOL for a,b in zip(project(worlds[0]), project(worlds[1]))):
        raise ValueError(prefix+'NOT_COAXIAL')
    footprints=[]
    for part,face,feature in zip(parts,faces,features):
        footprint=_feature_footprint(feature,0.,0.)
        if (not footprint.is_empty and (abs(footprint.centroid.x-feature.offset.x)>TOL
                or abs(footprint.centroid.y-feature.offset.y)>TOL)):
            raise ValueError(prefix+'FEATURE_CENTER_INVALID')
        if (footprint.is_empty or not footprint.is_valid or footprint.area<=TOL
                or not box(*face.flat_bounds).contains_properly(footprint)
                or not part.render_data.material.contains_properly(footprint)
                or any(footprint.intersects(ink) for ink in _protected_ink(part.render_data))):
            raise ValueError(prefix+'MATERIAL_OR_MARKING_CONFLICT')
        projected=Polygon([project(_world(face,u,v)) for u,v in footprint.exterior.coords])
        if not contact.contains_properly(projected):
            raise ValueError(prefix+'CONTACT_INSUFFICIENT')
        footprints.append(footprint)
    return worlds,tuple(footprints)


def _side_pair_cut(physical,proposal,parts,features_by_part,side, *, opposed_preview=False):
    prefix = 'WIRE_PULL_'+side.upper()+'_PAIR_'
    by_key={p.part_key:p.render_data for p in physical.parts}
    body,cover=parts
    for part,features in zip(parts,features_by_part):
        by_key[part.part_key]=with_physical_sheet_features(part.part_key,part.render_data,features)
    bare=_bare_proposal(proposal)
    thickness=getattr(proposal.spec,side+'_flat_cover_thickness_mm')
    transform=lambda key,_:by_key[key]
    if side=='left':
        cut=resolve(bare.spec,left_flat_cover=_left_flat_cover_source(bare,thickness),
                    render_transform=transform)
    elif side=='right':
        cut=_attach_right_flat_cover(resolve(bare.spec,render_transform=transform),
            bare.spec,thickness,render_transform=transform)
    else:
        raise ValueError('WIRE_PULL_SIDE_PAIR_FACE_REQUIRED')
    if opposed_preview:
        left_thickness = proposal.spec.left_flat_cover_thickness_mm
        if side != 'right' or left_thickness is None:
            raise ValueError(prefix+'ASSEMBLY_CHANGED')
        left = resolve(bare.spec, left_flat_cover=_left_flat_cover_source(bare, left_thickness),
                       render_transform=transform)
        cut = _merge_opposed_side_covers(left, cut)
        if (tuple(p.part_key for p in cut.parts) != tuple(p.part_key for p in physical.parts)
                or cut.part('left_flat_cover') != physical.part('left_flat_cover')):
            raise ValueError(prefix+'ASSEMBLY_CHANGED')
    if (cut.joints!=physical.joints or cut.outside_bounds!=physical.outside_bounds
            or any(a.mounting_faces!=b.mounting_faces for a,b in zip(cut.parts,physical.parts))
            or any(cut.part(key)!=physical.part(key) for key in ('head','tail','lid'))):
        raise ValueError(prefix+'ASSEMBLY_CHANGED')
    for old,new,thickness in ((body,cut.part('box_body'),bare.spec.thickness),
                              (cover,cut.part(side+'_flat_cover'),thickness)):
        expected=_volume(old.world_triangles)-(old.render_data.material.area-new.render_data.material.area)*thickness
        if (not diagnose_world_mesh_triangle_edge_incidence(new.world_triangles).edges_manifold_closed
                or not isclose(_volume(new.world_triangles),expected,rel_tol=1e-10,abs_tol=TOL)):
            raise ValueError(prefix+'THROUGH_MATERIAL_UNVERIFIED')
    return cut



def _left_pair_context(physical):
    return _side_pair_context(physical, 'left')


def _validate_pair_on_left(parts, faces, contact, features):
    return _validate_pair_on_side(parts, faces, contact, features, 'left')


def _left_pair_cut(physical, proposal, parts, features_by_part):
    return _side_pair_cut(physical, proposal, parts, features_by_part, 'left')

def _from_source(digest,proposal,snapshot,physical,fixed, *, identity,group_id,axis,host_feature,cover_feature):
    if (identity!=('box_body','left') or not isinstance(axis,tuple)
            or any(type(value) is not int for value in axis) or axis not in ((1,0,0),(-1,0,0))):
        raise ValueError('WIRE_PULL_LEFT_PAIR_AXIS_OR_FACE_INVALID')
    if not isinstance(group_id,str) or not group_id.strip():
        raise ValueError('WIRE_PULL_LEFT_PAIR_GROUP_REQUIRED')
    if snapshot['wire_pull_standard']['version']!=4 or physical is None or fixed is not None:
        raise ValueError('WIRE_PULL_LEFT_PAIR_SINGLE_COVER_SOURCE_REQUIRED')
    if any(m.group_id==group_id for m in proposal.members):
        raise ValueError('WIRE_PULL_LEFT_PAIR_GROUP_CONFLICT')
    features=(_feature(host_feature,group_id,'left'),_feature(cover_feature,group_id,'outer'))
    parts,faces,contact=_left_pair_context(physical)
    worlds,_=_validate_pair_on_left(parts,faces,contact,features)
    cut=_left_pair_cut(physical,proposal,parts,tuple((feature,) for feature in features))
    return LeftFixedPairCheck(digest,group_id,*features,*worlds,_resolved_geometry(cut)),cut
