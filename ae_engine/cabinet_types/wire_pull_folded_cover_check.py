"""Detached, source-bound one-edge Fold CHECK; never a manufacturing receipt."""
from bisect import bisect_right
from dataclasses import dataclass
from math import isfinite
from types import SimpleNamespace
from shapely.geometry import LineString, Polygon
from ..assembly_geometry_primitives import thicken_orthogonal_inside_surface, triangle_bounds
from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, ResolvedAssemblyGraph
from ..contracts import FoldProfileSegment
from .wire_pull_holes import _world, confirm_topology, left_opening_bounds
from .wire_pull_project import restore_wire_pull_project_snapshot, _side_flat_cover_contact_skins
from .wire_pull_topology import _render, _mapped, _profile_geometry, _require_closed, TOL


@dataclass(frozen=True)
class FoldedCoverEdgeCheck:
    host_identity: tuple
    host_edge: str
    edge_world: tuple
    fold_tangent_world: tuple
    contact_area_mm2: float
    cover_bounds: tuple
    assembly_bounds: tuple
    cover_triangles: tuple
    joint: AssemblyJoint
    manufacturing_verified: bool = False


def resolve_left_u_min_fold_check(snapshot, *, host_identity, host_edge, fold_axis,
                                  profile, span, thickness, joint):
    """One left host edge and one outward 90-degree Fold, detached only."""
    if tuple(host_identity or ()) != ('box_body','left'):
        raise ValueError('WIRE_PULL_FOLD_CHECK_HOST_UNSUPPORTED')
    if host_edge != 'u_min':
        raise ValueError('WIRE_PULL_FOLD_CHECK_EDGE_UNSUPPORTED')
    if fold_axis != 'X':
        raise ValueError('WIRE_PULL_FOLD_CHECK_AXIS_UNSUPPORTED')
    if (not isinstance(profile,(tuple,list)) or len(profile)!=2
            or any(not isinstance(p,FoldProfileSegment) for p in profile)
            or profile[0].angle != -90 or profile[1].angle is not None
            or profile[1].core != 'core' or any(p.formed_length is not None for p in profile)):
        raise ValueError('WIRE_PULL_FOLD_CHECK_PROFILE_UNSUPPORTED')
    for v in (profile[0].length,profile[1].length,span,thickness):
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not isfinite(v) or v<=TOL:
            raise ValueError('WIRE_PULL_FOLD_CHECK_DIMENSION_INVALID')
    if (not isinstance(joint,AssemblyJoint) or joint.target_part!='box_body'
            or joint.target_region!='left' or joint.subject_region!='inner'
            or joint.relation is not AssemblyJointRelation.OVERLAY or joint.direction!='-X'):
        raise ValueError('WIRE_PULL_FOLD_CHECK_JOINT_INVALID')
    proposal,_=restore_wire_pull_project_snapshot(snapshot)
    physical=confirm_topology(proposal.spec,proposal,manual=proposal.manual)
    if joint.subject_part in {p.part_key for p in physical.parts}:
        raise ValueError('WIRE_PULL_FOLD_CHECK_JOINT_INVALID')
    ResolvedAssemblyGraph((*tuple(p.part_key for p in physical.parts),joint.subject_part),(*physical.joints,joint))
    host=physical.part('box_body')
    face=next((f for f in host.mounting_faces if f.face_id=='left' and f.part_key=='box_body'),None)
    if face is None or face.outward_normal!=(-1,0,0):
        raise ValueError('WIRE_PULL_FOLD_CHECK_HOST_UNSUPPORTED')
    u0,v0,u1,v1=face.flat_bounds
    if profile[1].length > u1-u0+TOL or span > v1-v0+TOL:
        raise ValueError('WIRE_PULL_FOLD_CHECK_EDGE_SUPPORT_INSUFFICIENT')
    x=tuple(profile);y=(FoldProfileSegment(span,phase6_key='span'),)
    data=_render(joint.subject_part,x,span)
    mesh=_folded_cover_mesh(data,x,y,face,span,thickness)
    v=face.v_direction
    body=SimpleNamespace(world_triangles=host.world_triangles)
    host_skin,inner=_side_flat_cover_contact_skins(body,SimpleNamespace(world_triangles=mesh),face.world_origin[0],-1)
    # A single saved aperture may interrupt contact, but it must be fully
    # covered and match the actual missing skin on this exact MountFace.
    gap = Polygon()
    bounds = left_opening_bounds(proposal)
    if bounds is not None:
        lo_u, lo_v, hi_u, hi_v = bounds
        aperture_world = tuple(_world(face, u, v) for u, v in (
            (lo_u, lo_v), (hi_u, lo_v), (hi_u, hi_v), (lo_u, hi_v)))
        if any(abs(point[0] - face.world_origin[0]) > TOL for point in aperture_world):
            raise ValueError('WIRE_PULL_FOLD_CHECK_OPENING_SOURCE_INVALID')
        gap = Polygon([(point[1], point[2]) for point in aperture_world])
        if not gap.is_valid or gap.area <= TOL:
            raise ValueError('WIRE_PULL_FOLD_CHECK_OPENING_SOURCE_INVALID')
        if not inner.buffer(TOL).covers(gap):
            raise ValueError('WIRE_PULL_FOLD_CHECK_OPENING_NOT_COVERED')
    contact=host_skin.intersection(inner)
    if (inner.is_empty or not inner.is_valid or not host_skin.is_valid or contact.area <= TOL
            or inner.difference(host_skin).symmetric_difference(gap).area > TOL
            or abs(contact.area + gap.area - profile[1].length * span) > TOL):
        raise ValueError('WIRE_PULL_FOLD_CHECK_CONTACT_UNSUPPORTED')
    edge=(face.world_origin,tuple(face.world_origin[i]+v[i]*span for i in range(3)))
    edge_yz=LineString([(p[1],p[2]) for p in edge])
    # MountFace edge may be an internal physical fold seam, not the boundary
    # of the union of all coplanar skins. Require support along the full seam.
    if host_skin.intersection(edge_yz).length < span-TOL:
        raise ValueError('WIRE_PULL_FOLD_CHECK_EDGE_SUPPORT_INSUFFICIENT')
    cb=triangle_bounds(mesh)
    if cb[0][1] > face.world_origin[0]+TOL:
        raise ValueError('WIRE_PULL_FOLD_CHECK_SOLID_PENETRATION')
    existing=tuple(t for p in physical.parts for t in p.world_triangles)
    if any(triangle_bounds(p.world_triangles)[0][0] < face.world_origin[0]-TOL for p in physical.parts):
        raise ValueError('WIRE_PULL_FOLD_CHECK_SOLID_PENETRATION')
    return FoldedCoverEdgeCheck(tuple(host_identity),host_edge,edge,tuple(v),contact.area,cb,
        triangle_bounds((*existing,*mesh)),mesh,joint)


def _folded_cover_mesh(data, x, y, face, span, thickness, *, exact_material=False):
    """Apply the same witnessed MountFace placement to a folded cover render."""
    mapped=_mapped(data,x,y,exact_material=exact_material)
    cumulative,folded=_profile_geometry(x)
    normals=tuple((1,0,0) if bisect_right(cumulative,sum(p[0] for p in tri.flat)/3)-1==0
                  else (0,0,1) for tri in mapped)
    local=thicken_orthogonal_inside_surface(tuple(tri.local for tri in mapped),normals,thickness)
    u,v,n=face.u_direction,face.v_direction,face.outward_normal
    hinge=folded[1][0]
    def world(q):
        return tuple(face.world_origin[i]+u[i]*(q[0]-hinge)+v[i]*(q[1]+span/2)+n[i]*q[2] for i in range(3))
    # host U,V,N is reflected; restore winding.
    mesh=tuple(tuple(world(q) for q in (a,c,b)) for a,b,c in local)
    _require_closed(mesh)
    return mesh
