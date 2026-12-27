"""Detached first shared-left-opening seat check. No persistence or DXF authority."""
from bisect import bisect_right
from dataclasses import dataclass
from math import isclose
from shapely.geometry import Polygon, box
from shapely.ops import unary_union
from ..assembly_contact import resolve_legal_coplanar_contact
from ..physical_sheet_features import with_physical_sheet_features
from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ..sheetmetal_feature_surface import _feature_footprint
from ..sheetmetal_geometry import Vec2
from ..assembly_geometry_primitives import thicken_orthogonal_inside_surface, triangle_bounds
from ..box_body_fold_profile import apply_outside_dimension_compensation, outside_profile_to_material
from ..contracts import FoldProfileSegment, ResolvedLegalContact, ResolvedPhysicalMatingRegion
from .wire_pull_face_selection import project_left_flat_cover_nominal_dimensions, project_right_flat_cover_nominal_dimensions
from .wire_pull_holes import _uv, _world, confirm_topology, left_opening_bounds, left_split_openings, right_opening_bounds
from .wire_pull_left_pair_check import build_cover_slot_feature
from .wire_pull_saved_export import _volume
from .wire_pull_project import KEY, _resolved_geometry, _restore_project, _side_flat_cover_contact_skins
from .wire_pull_topology import (
    GAP_MM, TOL, MountFace, PhysicalPart, _flat_overlay_on_mount_face,
    _mapped, _number, _profile_geometry, _render, _require_closed,
)

_LEG_MATERIAL_MM = 12.0
_HOST = ('box_body', 'left')


@dataclass(frozen=True)
class StripScrewPlacement:
    """One explicit shared X axis on the original host MountFace."""
    group_id: str
    cover_index: int
    host_u: float
    host_v: float
    cover_slot_width_mm: float
    cover_slot_length_mm: float
    cover_slot_rotation_deg: int
    strip_diameter_mm: float


@dataclass(frozen=True)
class StripScrewPair:
    group_id: str
    cover_id: str
    strip_uv: tuple[float, float]
    cover_uv: tuple[float, float]
    strip_world: tuple[float, float, float]
    cover_world: tuple[float, float, float]


@dataclass(frozen=True)
class SharedLeftOpeningStripCheck:
    identity: tuple[str, str]
    opening_uv: tuple[float, float, float, float]
    seam_u: float | None
    fw_mm: float
    covers: tuple[PhysicalPart, PhysicalPart]
    strip: PhysicalPart
    seat_contact_areas: tuple[float, float]
    screw_pairs: tuple[StripScrewPair, ...] = ()
    warning_code: str = 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'
    end_contacts: tuple[ResolvedLegalContact, ...] = ()
    seam_v: float | None = None


def _folded_strip(face, center, span_min, span_max, fw, t, *, along_u=False, features=(),
                  key='left_shared_opening_u_strip'):
    rows = [
        dict(len=_LEG_MATERIAL_MM, angle=-90., phase6_key='left_leg'),
        dict(len=2*fw, angle=-90., core='W', phase6_key='seat'),
        dict(len=_LEG_MATERIAL_MM, phase6_key='right_leg'),
    ]
    # Seat uses the confirmed formed width, but 12 mm legs are material.
    for i, row in enumerate(apply_outside_dimension_compensation(rows,t)):
        if i in (0, 2):
            rows[i]['len'] += row['ui_len_add']
    x = tuple(FoldProfileSegment(_number(row['len'],row['phase6_key']),
                                 row.get('angle'), row.get('core'), row['phase6_key'])
              for row in outside_profile_to_material(rows,t))
    return _strip_from_profile(face, center, span_min, span_max, fw, t, x,
                               along_u=along_u, features=features, key=key)


def _validate_l_material_profile(profile, *, error_code='WIRE_PULL_MIXED_L_PROFILE_REQUIRED'):
    """Validate the existing authored two-segment L strip material contract."""
    if (type(profile) is not tuple or len(profile) != 2
            or any(type(seg) is not FoldProfileSegment or seg.formed_length is not None
                   for seg in profile)
            or tuple((seg.phase6_key, seg.core) for seg in profile) not in (
                (('left_leg', None), ('seat', 'W')),
                (('seat', 'W'), ('right_leg', None)))
            or profile[0].angle != -90. or profile[1].angle is not None):
        raise ValueError(error_code)
    for segment in profile:
        _number(segment.length, segment.phase6_key)
    return profile


def _validate_explicit_strip_profile(profile):
    """Accept only a flat seat or the existing left/right L material profile."""
    if type(profile) is not tuple:
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROFILE_REQUIRED')
    if len(profile) == 2:
        return _validate_l_material_profile(
            profile, error_code='WIRE_PULL_SHARED_STRIP_PROFILE_REQUIRED')
    if (len(profile) != 1 or type(profile[0]) is not FoldProfileSegment
            or profile[0].formed_length is not None or profile[0].angle is not None
            or profile[0].core != 'W' or profile[0].phase6_key != 'seat'):
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROFILE_REQUIRED')
    _number(profile[0].length, 'seat')
    return profile


def _strip_from_profile(face, center, span_min, span_max, fw, t, x, *, along_u, features, key):
    length = _number(span_max - span_min, 'strip_span')
    y = (FoldProfileSegment(length, phase6_key='span'),)
    render = with_physical_sheet_features(key, _render(key, x, length), features)
    mapped = _mapped(render, x, y, exact_material=True)
    boundaries, _ = _profile_geometry(x)
    normals = {'left_leg': (-1,0,0), 'seat': (0,0,-1), 'right_leg': (1,0,0)}
    norms = tuple(normals[segment.phase6_key] for segment in x)
    seat = next(i for i, segment in enumerate(x) if segment.phase6_key == 'seat')
    faces = tuple(norms[bisect_right(boundaries,sum(uv[0] for uv in tri.flat)/3.)-1]
                  for tri in mapped)
    local = thicken_orthogonal_inside_surface(tuple(tri.local for tri in mapped),faces,t)
    n = face.outward_normal
    # A single bend offsets the outside envelope from the seat datum.
    # Register the measured thick shell between the original branch terminals.
    if len(x) == 2:
        low, high = triangle_bounds(local)[0]
        center -= (low + high) / 2
    midpoint = (span_min+span_max)/2
    if along_u:
        origin = _world(face,midpoint,center)
        u,v = face.v_direction,tuple(-component for component in face.u_direction)
        seat_origin = _world(face,span_max,center-x[seat].length/2)
        across_axis, span_axis = 1, 2
    else:
        origin = _world(face,center,midpoint)
        u,v = face.u_direction,face.v_direction
        seat_origin = _world(face,center-x[seat].length/2,span_min)
        across_axis, span_axis = 2, 1
    mesh = tuple(tuple(tuple(origin[i] + p[0]*u[i] + p[1]*v[i] - (p[2]+t)*n[i]
                              for i in range(3)) for p in tri) for tri in local)
    _require_closed(mesh)
    bounds = triangle_bounds(mesh)
    if (abs(bounds[across_axis][1]-bounds[across_axis][0]-2*fw)>TOL
            or abs(bounds[span_axis][1]-bounds[span_axis][0]-length)>TOL
            or abs(bounds[0][0 if n[0] < 0 else 1]-origin[0])>TOL):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PLACEMENT_CHANGED')
    mount = MountFace(key,'seat',(boundaries[seat],0.,boundaries[seat+1],length),
                      seat_origin,u,v,n)
    return PhysicalPart(key,render,x,y,mesh,(mount,))


def _cover(host, key, spec, footprint, t, *, features=(), base_render=None):
    u0,v0,u1,v1 = footprint
    # Common exterior helper accepts source bounds and applies the perimeter inset.
    expanded = (u0-GAP_MM,v0-GAP_MM,u1+GAP_MM,v1+GAP_MM)
    return _flat_overlay_on_mount_face(key,u1-u0,v1-v0,t,
                                      (spec.width,spec.height,spec.depth),host,expanded,
                                      render_transform=lambda key,render: with_physical_sheet_features(
                                          key, render if base_render is None else base_render, features))


def _terminal_boundary_region(part, region_id, coord, normal_sign, window, *, axis=1, host_side="left"):
    """Extract only actual, outward-facing material on the nominated wall."""
    if axis == 1:
        project = lambda p: (p[0],p[2])
        lift = lambda p: (p[0],coord,p[1])
    else:
        project = lambda p: (p[0],p[1])
        lift = lambda p: (p[0],p[1],coord)
    patches = []
    for points in part.world_triangles:
        if any(abs(point[axis] - coord) > TOL for point in points):
            continue
        a,b,c = points
        if axis == 1:
            signed = (b[2]-a[2])*(c[0]-a[0]) - (b[0]-a[0])*(c[2]-a[2])
        else:
            signed = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
        if signed*normal_sign <= TOL:
            continue
        patches.append(Polygon(tuple(map(project,points))))
    shape = unary_union(patches).intersection(window)
    if (shape.geom_type != 'Polygon' or not shape.is_valid or shape.interiors
            or shape.area <= TOL):
        raise ValueError('WIRE_PULL_SHARED_STRIP_TERMINAL_SUPPORT_UNRESOLVED')
    normal = tuple(float(normal_sign) if i==axis else 0. for i in range(3))
    polygon = tuple(lift(p) for p in tuple(shape.exterior.coords)[:-1])
    return ResolvedPhysicalMatingRegion(
        part.part_key, region_id, 'WIRE_PULL_SHARED_STRIP_TERMINAL',
        'TERMINAL_BOUNDARY_WALL', (polygon[0],normal), normal, polygon,
        provenance={'source': 'FAMILY_GEOMETRY', 'mount_face': 'box_body/'+host_side},
    )


def _require_strip_outside_body_boundary(body, strip, *, normal_x=-1):
    """Prove a through-aperture corridor, not absence of sampled collisions.

    The open corridor extends to negative world X (the exterior of the left
    face), ending at the deepest strip point. If no body boundary can enter
    this connected set, all of it is on the exterior side of the body.
    Triangles on the actual end planes do not enter the open corridor and
    remain separately checked for terminal contact. If triangle bounds could
    enter, this narrow proof cannot decide: do not infer positive overlap.
    """
    _require_closed(body.world_triangles)
    (x0,x1),(y0,y1),(z0,z1) = triangle_bounds(strip.world_triangles)
    if normal_x not in (-1, 1):
        raise ValueError("WIRE_PULL_SHARED_STRIP_HOST_NORMAL_INVALID")
    for tri in body.world_triangles:
        xs, ys, zs = zip(*tri)
        if ((min(xs)<x1 if normal_x < 0 else max(xs)>x0)
                and min(ys)<y1 and max(ys)>y0 and min(zs)<z1 and max(zs)>z0):
            raise ValueError('WIRE_PULL_SHARED_STRIP_APERTURE_CLEARANCE_UNPROVEN')


def _strip_end_contacts(body, strip, host, opening, *, along_u=False):
    """Verify two real physical ends independently of the cover seat."""
    if (host.v_direction != (0.,1.,0.) or host.part_key != body.part_key
            or (along_u and host.u_direction != (0.,0.,-1.))):
        raise ValueError('WIRE_PULL_SHARED_STRIP_TERMINAL_SOURCE_CHANGED')
    side = host.face_id
    if side not in ('left', 'right') or (along_u and side != 'left'):
        raise ValueError('WIRE_PULL_SHARED_STRIP_TERMINAL_SOURCE_CHANGED')
    u0,v0,u1,v1 = opening
    bounds = triangle_bounds(strip.world_triangles)
    axis = 2 if along_u else 1
    transverse = 1 if along_u else 2
    window = box(bounds[0][0],bounds[transverse][0],bounds[0][1],bounds[transverse][1])
    if along_u:
        endpoints = (('u_min',_world(host,u0,(v0+v1)/2)[2],-1),
                     ('u_max',_world(host,u1,(v0+v1)/2)[2],1))
    else:
        endpoints = (('v_min',_world(host,(u0+u1)/2,v0)[1],1),
                     ('v_max',_world(host,(u0+u1)/2,v1)[1],-1))
    contacts = []
    for name,coord,body_normal in endpoints:
        wall = _terminal_boundary_region(body, side+'_opening:'+name, coord, body_normal, window, axis=axis, host_side=side)
        terminal = _terminal_boundary_region(strip, 'terminal:'+name, coord, -body_normal, window, axis=axis, host_side=side)
        contact = resolve_legal_coplanar_contact(wall,terminal)
        if contact.status != 'LEGAL_CONTACT' or contact.contact is None:
            raise ValueError('WIRE_PULL_SHARED_STRIP_TERMINAL_SUPPORT_UNRESOLVED')
        contacts.append(contact.contact)
    return tuple(contacts)


def resolve_left_shared_opening_strip_check(snapshot, *, identity, strip_thickness_mm,
                                             cover_thickness_mm, seam_u=None, seam_v=None, screws=(),
                                             profile=None):
    return _resolve_shared_opening_strip_check(snapshot, identity=identity, strip_thickness_mm=strip_thickness_mm,
        cover_thickness_mm=cover_thickness_mm, seam_u=seam_u, seam_v=seam_v, screws=screws,
        profile=profile, side='left')


def resolve_right_shared_opening_strip_check(snapshot, *, identity, strip_thickness_mm,
                                              cover_thickness_mm, seam_u, screws=()):
    """Detached CHECK for one vertical seam; does not admit saved or DXF output."""
    return _resolve_shared_opening_strip_check(snapshot, identity=identity, strip_thickness_mm=strip_thickness_mm,
        cover_thickness_mm=cover_thickness_mm, seam_u=seam_u, screws=screws, side='right')


def _resolve_shared_opening_strip_check(snapshot, *, identity, strip_thickness_mm,
                                         cover_thickness_mm, seam_u=None, seam_v=None, screws=(),
                                         profile=None, side):
    if identity != ('box_body', side) or snapshot.get(KEY, {}).get('version') != 1:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SOURCE_REQUIRED')
    if (seam_u is None) == (seam_v is None):
        raise ValueError("WIRE_PULL_SHARED_OPENING_STRIP_SEAM_AXIS_REQUIRED")
    along_u = seam_v is not None
    proposal, _, _ = _restore_project(snapshot)
    cut = (left_opening_bounds if side == 'left' else right_opening_bounds)(proposal)
    if cut is None or (side == 'left' and left_split_openings(proposal)):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_COMMON_CUT_REQUIRED')
    spec = proposal.spec
    physical = confirm_topology(spec, proposal, manual=proposal.manual)
    host = next((face for face in physical.part('box_body').mounting_faces
                 if face.face_id==side), None)
    if host is None:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SOURCE_REQUIRED')
    outer = (project_left_flat_cover_nominal_dimensions if side == 'left' else project_right_flat_cover_nominal_dimensions)(_resolved_geometry(physical), identity)
    fw = _number(getattr(spec, side+'_return_material_mm'), side+'_return_material')
    strip_t = _number(strip_thickness_mm,'strip_thickness')
    if side == 'right' and isinstance(cover_thickness_mm, dict):
        expected_ids = ('right_shared_opening_cover_a', 'right_shared_opening_cover_b')
        if set(cover_thickness_mm) != set(expected_ids):
            raise ValueError('WIRE_PULL_RIGHT_STRIP_COVER_THICKNESS_ID_INVALID')
        cover_ts = tuple(_number(cover_thickness_mm[key], 'cover_thickness') for key in expected_ids)
    else:
        cover_t = _number(cover_thickness_mm, 'cover_thickness')
        cover_ts = (cover_t, cover_t)
    seam = _number(seam_v if along_u else seam_u,'left_shared_seam')
    u0,v0,u1,v1 = cut
    limit_min,limit_max = (v0,v1) if along_u else (u0,u1)
    span_min,span_max = (u0,u1) if along_u else (v0,v1)
    if seam-fw < limit_min+TOL or seam+fw > limit_max-TOL or fw <= GAP_MM/2+TOL:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_TOO_NARROW')
    strip_key = side+'_shared_opening_u_strip'
    if profile is None:
        strip = _folded_strip(host,seam,span_min,span_max,fw,strip_t,along_u=along_u,
                              key=strip_key)
    else:
        material_profile = _validate_explicit_strip_profile(profile)
        strip_key = side + ('_shared_opening_l_strip' if len(material_profile) == 2
                            else '_shared_opening_flat_strip')
        strip = _strip_from_profile(host,seam,span_min,span_max,fw,strip_t,material_profile,
                                    along_u=along_u,features=(),key=strip_key)
    o0,p0,o1,p1 = outer.source_outer_bounds_uv_mm
    host_u0,host_v0,*_ = host.flat_bounds
    if along_u:
        offset = seam-host_v0
        cover_boxes = (
            (o0+GAP_MM,p0+GAP_MM,o1-GAP_MM,offset-GAP_MM/2),
            (o0+GAP_MM,offset+GAP_MM/2,o1-GAP_MM,p1-GAP_MM),
        )
    else:
        offset = seam-host_u0
        cover_boxes = (
            (o0+GAP_MM,p0+GAP_MM,offset-GAP_MM/2,p1-GAP_MM),
            (offset+GAP_MM/2,p0+GAP_MM,o1-GAP_MM,p1-GAP_MM),
        )
    cover_keys = (side+'_shared_opening_cover_a',side+'_shared_opening_cover_b')
    covers = tuple(_cover(host,key,spec,footprint,t)
                   for key,footprint,t in zip(cover_keys,cover_boxes,cover_ts))
    expected_span = triangle_bounds(strip.world_triangles)
    for key in ('head','tail','lid'):
        b = triangle_bounds(physical.part(key).world_triangles)
        if not any(x[1]<=y[0]+TOL or y[1]<=x[0]+TOL for x,y in zip(b,expected_span)):
            raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_OBSTRUCTED')
    aperture = Polygon([_world(host,u,v)[1:] for u,v in ((u0,v0),(u1,v0),(u1,v1),(u0,v1))])
    areas=[]
    contacts=[]
    plane=host.world_origin[0]
    normal_x = host.outward_normal[0]
    if normal_x != (-1 if side == 'left' else 1):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SOURCE_REQUIRED')
    main, _ = _side_flat_cover_contact_skins(physical.part('box_body'),strip,plane,normal_x)
    # At the contact layer, actual aperture allows the complete strip seat,
    # and actual host metal cannot cover any positive-area part of that seat.
    for cover in covers:
        seat, inner = _side_flat_cover_contact_skins(strip,cover,plane,normal_x)
        if (seat.is_empty or not aperture.covers(seat)
                or main.intersection(seat).area>TOL or inner.is_empty):
            raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_OBSTRUCTED')
        contact=seat.intersection(inner)
        area=contact.area
        if area<=TOL or abs(area-(fw-GAP_MM/2)*(span_max-span_min))>TOL:
            raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SEAT_MISMATCH')
        areas.append(area)
        contacts.append(contact)
    features,pairs=_screw_features(host,strip,covers,contacts,screws)
    if pairs:
        if profile is None:
            cut_strip=_folded_strip(host,seam,span_min,span_max,fw,strip_t,along_u=along_u,
                                    features=features[0],key=strip.part_key)
        else:
            cut_strip=_strip_from_profile(host,seam,span_min,span_max,fw,strip_t,material_profile,
                                          along_u=along_u,features=features[0],key=strip.part_key)
        cut_covers=tuple(_cover(host,key,spec,footprint,t,features=features[i+1])
                         for i,(key,footprint,t) in enumerate(zip(cover_keys,cover_boxes,cover_ts)))
        _require_through_cuts(strip,cut_strip,strip_t,features[0])
        for i,(base,cut_sheet) in enumerate(zip(covers,cut_covers)):
            _require_through_cuts(base,cut_sheet,cover_ts[i],features[i+1])
            new_seat,new_inner=_side_flat_cover_contact_skins(cut_strip,cut_sheet,plane,normal_x)
            retained_contact=new_seat.intersection(new_inner).area
            cover_loss=base.render_data.material.area-cut_sheet.render_data.material.area
            # Coaxial round bore lies inside its slot footprint; do not
            # count the same loss twice or credit unsupported contact.
            if retained_contact<=TOL or abs(retained_contact-(areas[i]-cover_loss))>TOL:
                raise ValueError('WIRE_PULL_SHARED_STRIP_SCREW_CONTACT_CHANGED')
            areas[i]=retained_contact
        strip,covers=cut_strip,cut_covers
    body = physical.part('box_body')
    end_contacts = _strip_end_contacts(body,strip,host,cut,along_u=along_u)
    _require_strip_outside_body_boundary(body,strip,normal_x=normal_x)
    return SharedLeftOpeningStripCheck(identity,cut,None if along_u else seam,fw,covers,strip,tuple(areas),pairs,
                                        end_contacts=end_contacts,seam_v=seam if along_u else None)


def right_shared_opening_strip_workspace(snapshot, *, expected_snapshot, identity, seam_u,
                                         strip_thickness_mm, cover_thickness_mm, screws=(), _return_base_rows=False):
    """Project a detached right-side CHECK into the ordinary assembly view.

    This result is transient display data, not a Project source or export authority.
    """
    from copy import deepcopy
    from dataclasses import replace
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    from .wire_pull_project import project_wire_pull_opening_controls

    if snapshot != expected_snapshot:
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
    source = deepcopy(snapshot)
    standard = source.get(KEY, {})
    if type(standard.get('version')) is int and standard['version'] == 24:
        result = _right_strip_on_confirmed_dual_endcaps(
            source, identity=identity, seam_u=seam_u, strip_thickness_mm=strip_thickness_mm,
            cover_thickness_mm=cover_thickness_mm, screws=screws, _return_base_rows=_return_base_rows)
        if snapshot != source or snapshot != expected_snapshot:
            raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
        return result
    check = resolve_right_shared_opening_strip_check(source, identity=identity, seam_u=seam_u,
        strip_thickness_mm=strip_thickness_mm, cover_thickness_mm=cover_thickness_mm, screws=screws)
    proposal, bounds = project_wire_pull_opening_controls(source)
    original = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    host = next((face for face in original.part('box_body').mounting_faces if face.face_id == 'right'), None)
    if host is None or host.outward_normal != (1., 0., 0.):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SOURCE_REQUIRED')
    parts = (*original.parts, *check.covers, check.strip)
    seats = tuple(AssemblyJoint(cover.part_key+':strip-seat', cover.part_key, check.strip.part_key,
        'inner', 'seat', AssemblyJointRelation.OVERLAY,
        source=AssemblyJointSource.FAMILY_GEOMETRY, direction='+X') for cover in check.covers)
    graph = ResolvedAssemblyGraph(tuple(p.part_key for p in parts), (*original.joints, *seats))
    assembly = replace(original, parts=parts, joint_graph=graph,
        outside_bounds=triangle_bounds(tuple(t for p in parts for t in p.world_triangles)))
    if snapshot != source or snapshot != expected_snapshot:
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
    return proposal, ManufacturingResolveResult(_resolved_geometry(assembly),
        ManufacturingDiagnosticsResult(warnings=(check.warning_code,)),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt()), bounds


def _right_strip_on_confirmed_dual_endcaps(source, *, _return_base_rows=False, **args):
    from dataclasses import replace
    from ..assembly_joint import ResolvedAssemblyGraph
    from .wire_pull_dual_endcap_fastener_manufacturing_project import (
        _validated_export_rows, validate,
    )
    from .wire_pull_dual_endcap_fastener_project import _base_and_bands
    from .wire_pull_head_tail_flat_cover_project import _dual_validate

    checked, proposal, before, cut = validate(source)
    _, _, committed, base_rows = _validated_export_rows(proposal, before, cut)
    dual, _, _ = _base_and_bands(checked)
    original, _, _ = _dual_validate(dual)
    _, ordinary, bounds = right_shared_opening_strip_workspace(
        original, expected_snapshot=original, **args)
    preview = ordinary.geometry
    if any(committed.part(key) != preview.part(key) for key in ('box_body', 'lid')):
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
    added = preview.parts[-3:]
    seats = preview.joints[-2:]
    # The v1 solver already proves actual host/strip and seat/cover contact.
    # For the changed endcaps require positively separated envelopes: no
    # overlap inferred legal from a display result or from v1 endcap meshes.
    caps = tuple(triangle_bounds(committed.part(key).formed_world_triangles)
                 for key in ('head', 'tail', 'head_flat_cover', 'tail_flat_cover'))
    for part in added:
        extent = triangle_bounds(part.formed_world_triangles)
        if any(not any(a[1] + TOL < b[0] or b[1] + TOL < a[0]
                       for a, b in zip(extent, cap)) for cap in caps):
            raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_OBSTRUCTED')
    parts = (*committed.parts, *added)
    graph = ResolvedAssemblyGraph(tuple(p.part_key for p in parts), (*committed.joints, *seats))
    result = (proposal, replace(ordinary, geometry=replace(committed, parts=parts, joints=graph.joints)), bounds)
    return (*result, base_rows) if _return_base_rows else result


def _screw_features(host, strip, covers, contacts, screws):
    if not isinstance(screws,(tuple,list)):
        raise ValueError('WIRE_PULL_SHARED_STRIP_SCREWS_REQUIRED')
    sheet_features=tuple([] for _ in range(len(covers)+1))
    sheet_footprints=tuple([] for _ in sheet_features)
    seen=set()
    pairs=[]
    for row in screws:
        if (not isinstance(row,StripScrewPlacement) or not isinstance(row.group_id,str)
                or not row.group_id.strip() or row.group_id in seen
                or type(row.cover_index) is not int or not 0 <= row.cover_index < len(covers)):
            raise ValueError('WIRE_PULL_SHARED_STRIP_SCREW_ID_INVALID')
        seen.add(row.group_id)
        u=_number(row.host_u,'strip_screw_host_u',allow_zero=True)
        v=_number(row.host_v,'strip_screw_host_v',allow_zero=True)
        diameter=_number(row.strip_diameter_mm,'strip_screw_diameter')
        width=_number(row.cover_slot_width_mm,'strip_cover_slot_width')
        length=_number(row.cover_slot_length_mm,'strip_cover_slot_length')
        if not diameter <= width < length:
            raise ValueError('WIRE_PULL_SHARED_STRIP_SCREW_SIZE_INVALID')
        cover=covers[row.cover_index]
        center=_world(host,u,v)
        strip_face,cover_face=strip.mounting_faces[0],cover.mounting_faces[0]
        strip_uv,cover_uv=(_uv(face,center) for face in (strip_face,cover_face))
        strip_world,cover_world=(_world(face,*uv) for face,uv in
                                 ((strip_face,strip_uv),(cover_face,cover_uv)))
        if (any(abs(a-b)>TOL for a,b in zip(strip_world[1:],cover_world[1:]))
                or abs(strip_world[0]-cover_world[0])<=TOL):
            raise ValueError('WIRE_PULL_SHARED_STRIP_SCREW_NOT_COAXIAL')
        hole=CircleFeature(diameter,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(*strip_uv))
        slot=build_cover_slot_feature(u=cover_uv[0],v=cover_uv[1],width_mm=width,
                                      length_mm=length,rotation_deg=row.cover_slot_rotation_deg)
        for i,part,face,f in ((0,strip,strip_face,hole),(row.cover_index+1,cover,cover_face,slot)):
            footprint=_feature_footprint(f,0.,0.)
            if (footprint.is_empty or not footprint.is_valid
                    or not box(*face.flat_bounds).contains_properly(footprint)
                    or not part.render_data.material.contains_properly(footprint)
                    or any(footprint.intersects(other) for other in sheet_footprints[i])):
                raise ValueError('WIRE_PULL_SHARED_STRIP_SCREW_MATERIAL_OR_OVERLAP')
            world_footprint=Polygon([_world(face,u,v)[1:] for u,v in footprint.exterior.coords])
            if not contacts[row.cover_index].contains_properly(world_footprint):
                raise ValueError('WIRE_PULL_SHARED_STRIP_SCREW_CONTACT_REQUIRED')
            sheet_footprints[i].append(footprint)
            sheet_features[i].append(f)
        pairs.append(StripScrewPair(row.group_id,cover.part_key,strip_uv,cover_uv,strip_world,cover_world))
    return sheet_features,tuple(pairs)


def _require_through_cuts(base, cut, thickness, features):
    a,b=base.render_data.material,cut.render_data.material
    area=a.area-b.area
    if (not a.covers(b) or not a.exterior.equals(b.exterior)
            or len(b.interiors)-len(a.interiors)!=len(features)
            or cut.mounting_faces!=base.mounting_faces
            or triangle_bounds(cut.world_triangles)!=triangle_bounds(base.world_triangles)
            or not isclose(_volume(base.world_triangles)-_volume(cut.world_triangles),
                           area*thickness,rel_tol=1e-10,abs_tol=TOL)):
        raise ValueError('WIRE_PULL_SHARED_STRIP_SCREW_THROUGH_MATERIAL_UNVERIFIED')
