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
from .wire_pull_face_selection import project_left_flat_cover_nominal_dimensions
from .wire_pull_holes import _uv, _world, confirm_topology, left_opening_bounds, left_split_openings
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
    seam_u: float
    fw_mm: float
    covers: tuple[PhysicalPart, PhysicalPart]
    strip: PhysicalPart
    seat_contact_areas: tuple[float, float]
    screw_pairs: tuple[StripScrewPair, ...] = ()
    warning_code: str = 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'
    end_contacts: tuple[ResolvedLegalContact, ...] = ()


def _folded_strip(face, u_center, v0, v1, fw, t, *, features=()):
    key = 'left_shared_opening_u_strip'
    length = _number(v1 - v0, 'strip_span')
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
    y = (FoldProfileSegment(length, phase6_key='span'),)
    render = with_physical_sheet_features(key, _render(key, x, length), features)
    mapped = _mapped(render, x, y, exact_material=True)
    boundaries, _ = _profile_geometry(x)
    norms = ((-1,0,0),(0,0,-1),(1,0,0))
    faces = tuple(norms[bisect_right(boundaries,sum(uv[0] for uv in tri.flat)/3.)-1]
                  for tri in mapped)
    local = thicken_orthogonal_inside_surface(tuple(tri.local for tri in mapped),faces,t)
    origin = _world(face,u_center,(v0+v1)/2)
    u,v,n = face.u_direction,face.v_direction,face.outward_normal
    mesh = tuple(tuple(tuple(origin[i] + p[0]*u[i] + p[1]*v[i] - (p[2]+t)*n[i]
                              for i in range(3)) for p in tri) for tri in local)
    _require_closed(mesh)
    bounds = triangle_bounds(mesh)
    if (abs(bounds[2][1]-bounds[2][0]-2*fw)>TOL
            or abs(bounds[1][1]-bounds[1][0]-length)>TOL
            or abs(bounds[0][0]-origin[0])>TOL):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PLACEMENT_CHANGED')
    mount = MountFace(key,'seat',(boundaries[1],0.,boundaries[2],length),
                      _world(face,u_center-x[1].length/2,v0),u,v,n)
    return PhysicalPart(key,render,x,y,mesh,(mount,))


def _cover(host, key, spec, footprint, t, *, features=()):
    u0,v0,u1,v1 = footprint
    # Common exterior helper accepts source bounds and applies the perimeter inset.
    expanded = (u0-GAP_MM,v0-GAP_MM,u1+GAP_MM,v1+GAP_MM)
    return _flat_overlay_on_mount_face(key,u1-u0,v1-v0,t,
                                      (spec.width,spec.height,spec.depth),host,expanded,
                                      render_transform=lambda key,render: with_physical_sheet_features(key,render,features))


def _terminal_boundary_region(part, region_id, y, normal_y, window):
    """Extract only actual, outward-facing material on the nominated wall."""
    patches = []
    for points in part.world_triangles:
        if any(abs(point[1] - y) > TOL for point in points):
            continue
        a, b, c = points
        signed_y = (b[2]-a[2])*(c[0]-a[0]) - (b[0]-a[0])*(c[2]-a[2])
        if signed_y * normal_y <= TOL:
            continue
        patches.append(Polygon(tuple((x,z) for x,_,z in points)))
    shape = unary_union(patches).intersection(window)
    if (shape.geom_type != 'Polygon' or not shape.is_valid or shape.interiors
            or shape.area <= TOL):
        raise ValueError('WIRE_PULL_SHARED_STRIP_TERMINAL_SUPPORT_UNRESOLVED')
    normal = (0.,float(normal_y),0.)
    polygon = tuple((x,y,z) for x,z in tuple(shape.exterior.coords)[:-1])
    return ResolvedPhysicalMatingRegion(
        part.part_key, region_id, 'WIRE_PULL_SHARED_STRIP_TERMINAL',
        'TERMINAL_BOUNDARY_WALL', (polygon[0],normal), normal, polygon,
        provenance={'source': 'FAMILY_GEOMETRY', 'mount_face': 'box_body/left'},
    )


def _require_strip_outside_body_boundary(body, strip):
    """Prove a through-aperture corridor, not absence of sampled collisions.

    The open corridor extends to negative world X (the exterior of the left
    face), ending at the deepest strip point. If no body boundary can enter
    this connected set, all of it is on the exterior side of the body.
    Triangles on the actual end planes do not enter the open corridor and
    remain separately checked for terminal contact. If triangle bounds could
    enter, this narrow proof cannot decide: do not infer positive overlap.
    """
    _require_closed(body.world_triangles)
    (_,x1),(y0,y1),(z0,z1) = triangle_bounds(strip.world_triangles)
    for tri in body.world_triangles:
        xs, ys, zs = zip(*tri)
        if min(xs)<x1 and min(ys)<y1 and max(ys)>y0 and min(zs)<z1 and max(zs)>z0:
            raise ValueError('WIRE_PULL_SHARED_STRIP_APERTURE_CLEARANCE_UNPROVEN')


def _strip_end_contacts(body, strip, host, opening):
    """Verify the direct ends; cover seat contact does not prove body support."""
    if host.v_direction != (0.,1.,0.) or host.part_key != body.part_key:
        raise ValueError('WIRE_PULL_SHARED_STRIP_TERMINAL_SOURCE_CHANGED')
    u0,v0,u1,v1 = opening
    bounds = triangle_bounds(strip.world_triangles)
    window = box(bounds[0][0],bounds[2][0],bounds[0][1],bounds[2][1])
    contacts = []
    for name,v,body_normal in (('v_min',v0,1),('v_max',v1,-1)):
        y = _world(host,(u0+u1)/2,v)[1]
        wall = _terminal_boundary_region(body, 'left_opening:'+name, y, body_normal, window)
        terminal = _terminal_boundary_region(strip, 'terminal:'+name, y, -body_normal, window)
        contact = resolve_legal_coplanar_contact(wall,terminal)
        if contact.status != 'LEGAL_CONTACT' or contact.contact is None:
            raise ValueError('WIRE_PULL_SHARED_STRIP_TERMINAL_SUPPORT_UNRESOLVED')
        contacts.append(contact.contact)
    return tuple(contacts)


def resolve_left_shared_opening_strip_check(snapshot, *, identity, seam_u, strip_thickness_mm,
                                            cover_thickness_mm, screws=()):
    """Fit a two-fold support to the actual left aperture and two derived cover skins."""
    if identity != _HOST or snapshot.get(KEY, {}).get('version') != 1:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SOURCE_REQUIRED')
    proposal, _, _ = _restore_project(snapshot)
    cut = left_opening_bounds(proposal)
    if cut is None or left_split_openings(proposal):
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_COMMON_CUT_REQUIRED')
    spec = proposal.spec
    physical = confirm_topology(spec, proposal, manual=proposal.manual)
    host = next((face for face in physical.part('box_body').mounting_faces
                 if face.face_id=='left'), None)
    if host is None:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SOURCE_REQUIRED')
    outer = project_left_flat_cover_nominal_dimensions(_resolved_geometry(physical),identity)
    fw = _number(spec.left_return_material_mm,'left_return_material')
    strip_t = _number(strip_thickness_mm,'strip_thickness')
    cover_t = _number(cover_thickness_mm,'cover_thickness')
    seam = _number(seam_u,'left_shared_seam')
    u0,v0,u1,v1 = cut
    if seam-fw < u0+TOL or seam+fw > u1-TOL or fw <= GAP_MM/2+TOL:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_TOO_NARROW')
    strip = _folded_strip(host,seam,v0,v1,fw,strip_t)
    o0,p0,o1,p1 = outer.source_outer_bounds_uv_mm
    host_u0,host_v0,*_ = host.flat_bounds
    offset = seam-host_u0
    cover_boxes = (
        (o0+GAP_MM,p0+GAP_MM,offset-GAP_MM/2,p1-GAP_MM),
        (offset+GAP_MM/2,p0+GAP_MM,o1-GAP_MM,p1-GAP_MM),
    )
    cover_keys = ('left_shared_opening_cover_a','left_shared_opening_cover_b')
    covers = tuple(_cover(host,key,spec,footprint,cover_t)
                   for key,footprint in zip(cover_keys,cover_boxes))
    expected_span = triangle_bounds(strip.world_triangles)
    for key in ('head','tail','lid'):
        b = triangle_bounds(physical.part(key).world_triangles)
        if not any(x[1]<=y[0]+TOL or y[1]<=x[0]+TOL for x,y in zip(b,expected_span)):
            raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_OBSTRUCTED')
    aperture = Polygon([_world(host,u,v)[1:] for u,v in ((u0,v0),(u1,v0),(u1,v1),(u0,v1))])
    areas=[]
    contacts=[]
    plane=host.world_origin[0]
    main, _ = _side_flat_cover_contact_skins(physical.part('box_body'),strip,plane,-1)
    # At the contact layer, actual aperture allows the complete strip seat,
    # and actual host metal cannot cover any positive-area part of that seat.
    for cover in covers:
        seat, inner = _side_flat_cover_contact_skins(strip,cover,plane,-1)
        if (seat.is_empty or not aperture.covers(seat)
                or main.intersection(seat).area>TOL or inner.is_empty):
            raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_OBSTRUCTED')
        contact=seat.intersection(inner)
        area=contact.area
        if area<=TOL or abs(area-(fw-GAP_MM/2)*(v1-v0))>TOL:
            raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_SEAT_MISMATCH')
        areas.append(area)
        contacts.append(contact)
    features,pairs=_screw_features(host,strip,covers,contacts,screws)
    if pairs:
        cut_strip=_folded_strip(host,seam,v0,v1,fw,strip_t,features=features[0])
        cut_covers=tuple(_cover(host,key,spec,footprint,cover_t,features=features[i+1])
                         for i,(key,footprint) in enumerate(zip(cover_keys,cover_boxes)))
        _require_through_cuts(strip,cut_strip,strip_t,features[0])
        for i,(base,cut_sheet) in enumerate(zip(covers,cut_covers)):
            _require_through_cuts(base,cut_sheet,cover_t,features[i+1])
            new_seat,new_inner=_side_flat_cover_contact_skins(cut_strip,cut_sheet,plane,-1)
            retained_contact=new_seat.intersection(new_inner).area
            cover_loss=base.render_data.material.area-cut_sheet.render_data.material.area
            # Coaxial round bore lies inside its slot footprint; do not
            # count the same loss twice or credit unsupported contact.
            if retained_contact<=TOL or abs(retained_contact-(areas[i]-cover_loss))>TOL:
                raise ValueError('WIRE_PULL_SHARED_STRIP_SCREW_CONTACT_CHANGED')
            areas[i]=retained_contact
        strip,covers=cut_strip,cut_covers
    body = physical.part('box_body')
    end_contacts = _strip_end_contacts(body,strip,host,cut)
    _require_strip_outside_body_boundary(body,strip)
    return SharedLeftOpeningStripCheck(identity,cut,seam,fw,covers,strip,tuple(areas),pairs,
                                       end_contacts=end_contacts)


def _screw_features(host, strip, covers, contacts, screws):
    if not isinstance(screws,(tuple,list)):
        raise ValueError('WIRE_PULL_SHARED_STRIP_SCREWS_REQUIRED')
    sheet_features=([],[],[])
    sheet_footprints=([],[],[])
    seen=set()
    pairs=[]
    for row in screws:
        if (not isinstance(row,StripScrewPlacement) or not isinstance(row.group_id,str)
                or not row.group_id.strip() or row.group_id in seen
                or type(row.cover_index) is not int or row.cover_index not in (0,1)):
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
