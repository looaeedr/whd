"""Source-bound nominal sharp-solid upper retention (#3317).

The flat shelf is the exact source material beyond the first upper BEND and
outside the continued central FW. In an orthogonal T-thick sharp fold, the
existing miter corner already occupies that flat shelf prism. Remove only
its redundant upright tab, and expose the real planar shelf and central FW
end wall. This is NOT a UV material-flow or manufacturing certificate.
"""
from math import fsum
from shapely.geometry import LineString, box
from .manufacturing_render_data import fold_guides_from_final_scene
from .v_miter_tail_no_ba_sequential import stations_from_real_flat
from .sheetmetal_geometry_core import GeometryError

EPS=1e-7

def source_retention_rectangles(flat):
    st=stations_from_real_flat(flat)
    stock=flat.original_factory_material
    guides=tuple(g for g in fold_guides_from_final_scene(flat.original_scene) if g.axis=='y')
    first,=tuple(g for g in guides if abs(g.position-st.upper_start)<EPS)
    second,=tuple(g for g in guides if abs(g.position-st.upper_crease)<EPS)
    y0=float(first.position)
    levels=sorted(set(float(y) for x,y in stock.exterior.coords if y>y0+EPS))
    if not levels or not y0<levels[0]<second.position:
        raise GeometryError('TAIL_RETENTION_SHELF_UNVERIFIED')
    shelf=levels[0]
    # Derive central width from the *actual CUTTING* above the shelf. The
    # second guide is a separate readback, not the first crease's endpoint.
    cut=stock.intersection(LineString(((st.xmin,(shelf+second.position)/2), (st.xmax,(shelf+second.position)/2))))
    if cut.geom_type!='LineString':raise GeometryError('TAIL_RETENTION_CENTRAL_CUTTING_UNVERIFIED')
    lo,_,hi,_=cut.bounds
    t=float(flat.source_spec.thickness)
    if (abs(shelf-y0-t)>EPS or abs(lo-second.span_start)>EPS or abs(hi-second.span_end)>EPS
        or not first.span_start<lo<hi<first.span_end):
        raise GeometryError('TAIL_RETENTION_SHARP_SOURCE_UNVERIFIED')
    rects=((float(first.span_start),lo,y0,shelf),(hi,float(first.span_end),y0,shelf))
    for a,b,c,d in rects:
        r=box(a,c,b,d)
        if r.difference(stock).area>EPS or r.difference(flat.result_material).area>EPS:
            raise GeometryError('TAIL_RETENTION_SOURCE_CHANGED')
    return rects


def _cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def _sub(a,b):return tuple(x-y for x,y in zip(a,b))
def _dot(a,b):return sum(x*y for x,y in zip(a,b))

def _clip(poly,axis,value,sign):
    """Closed halfspace; callers discard degenerate polygons."""
    out=[]
    if not poly:return out
    for a,b in zip(poly,poly[1:]+poly[:1]):
        da=sign*(a[axis]-value);db=sign*(b[axis]-value)
        ina=da>=-EPS;inb=db>=-EPS
        if ina:out.append(a)
        if ina!=inb:
            f=da/(da-db);p=[a[i]+f*(b[i]-a[i]) for i in range(3)];p[axis]=value;out.append(tuple(p))
    result=[]
    for p in out:
        if not result or sum((x-y)**2 for x,y in zip(p,result[-1]))>EPS**2:result.append(p)
    if len(result)>1 and sum((x-y)**2 for x,y in zip(result[0],result[-1]))<=EPS**2:result.pop()
    return result


def _triangulate(poly):
    for b,c in zip(poly[1:],poly[2:]):
        n=_cross(_sub(b,poly[0]),_sub(c,poly[0]))
        if _dot(n,n)>EPS**4:yield (poly[0],b,c)


def _subtract_tab(tri,bounds):
    # Unaffected faces must remain byte-identical, particularly V contact.
    if any(max(p[i] for p in tri)<lo-EPS or min(p[i] for p in tri)>hi+EPS for i,(lo,hi) in enumerate(bounds)):
        return (tri,)
    poly=list(tri);out=[]
    for i,(lo,hi) in enumerate(bounds):
        for v,sign in ((lo,1),(hi,-1)):
            if not poly:break
            # A polygon on the subtraction boundary is inside the removed
            # prism, never retained as duplicate coincident exterior skin.
            if any(sign*(p[i]-v)<-EPS for p in poly):
                out.extend(_triangulate(_clip(poly,i,v,-sign)))
            poly=_clip(poly,i,v,sign)
    return tuple(out)


def _quad(a,b,c,d):return ((a,b,c),(a,c,d))


def _conform_edges(triangles):
    """Split actual T-junction edges, not a change of shape or tolerance.

    The cut-prism patch can insert a point on an existing adjacent long
    triangle edge. Refine both incidences at the existing geometric points,
    retaining winding. No vertex is moved, no crossing ignored.
    """
    import numpy as np
    # Use original geometric coordinates, deduplicated only by the existing
    # numeric tolerance. Refinement is not a source topology weld.
    points={}
    for tri in triangles:
        for p in tri:points.setdefault(tuple(round(q/EPS) for q in p),p)
    verts=np.asarray(tuple(points.values()),float)
    out=[]
    for tri in triangles:
        ring=[];split=False
        for a,b in zip(tri,tri[1:]+tri[:1]):
            ring.append(a)
            av,bv=np.asarray(a),np.asarray(b);d=bv-av;length=float(np.linalg.norm(d))
            if length<=EPS:raise GeometryError('TAIL_RETENTION_DEGENERATE_EDGE')
            # AABB prefilter, then true distance to the same line segment.
            ids=np.flatnonzero(np.all(verts>=np.minimum(av,bv)-EPS,axis=1)&np.all(verts<=np.maximum(av,bv)+EPS,axis=1))
            rel=verts[ids]-av;u=rel@d/(length*length)
            valid=(u>EPS/length)&(u<1-EPS/length)&(np.linalg.norm(rel-u[:,None]*d,axis=1)<=EPS)
            for k in np.argsort(u[valid]):
                p=tuple(verts[ids[valid][k]])
                ring.append(p);split=True
        if not split:out.append(tri);continue
        c=tuple(sum(p[j] for p in tri)/3 for j in range(3))
        for a,b in zip(ring,ring[1:]+ring[:1]):
            n=_cross(_sub(a,c),_sub(b,c))
            if _dot(n,n)<=EPS**4:raise GeometryError('TAIL_RETENTION_DEGENERATE_REFINEMENT')
            out.append((c,a,b))
    return tuple(out)


def _triangle_key(tri):
    return tuple(sorted(tuple(round(q / EPS) for q in p) for p in tri))


def _contact_pair_inventory(triangles):
    from collections import defaultdict

    groups = defaultdict(list)
    for tri in triangles:
        groups[_triangle_key(tri)].append(tri)
    duplicates = {}
    for key, rows in groups.items():
        if len(rows) == 1:
            continue
        if len(rows) != 2:
            raise GeometryError("TAIL_RETENTION_EXTRA_COINCIDENT_FACE")
        normals = tuple(_cross(_sub(b, a), _sub(c, a)) for a, b, c in rows)
        lengths = tuple(_dot(n, n) ** .5 for n in normals)
        if min(lengths) <= EPS**2 or _dot(*normals) / (lengths[0] * lengths[1]) > -1. + EPS:
            raise GeometryError("TAIL_RETENTION_COINCIDENT_FACE_NOT_OPPOSED")
        duplicates[key] = 2
    return duplicates


def _verified_contact_inventory(original, corrected):
    # The original full-T solver already checks paired V CUTTING walls by
    # source IDs and excludes only one of those from its intersection audit.
    # This upper-only projection must preserve those exact opposing faces.
    known = _contact_pair_inventory(original)
    if not known or _contact_pair_inventory(corrected) != known:
        raise GeometryError("TAIL_RETENTION_V_CONTACT_INVENTORY_CHANGED")
    return known


def nominal_retention_exterior_shell(original, corrected):
    """Exterior union for verification; internal source V contact remains in preview."""
    known = _verified_contact_inventory(original, corrected)
    return tuple(tri for tri in corrected if _triangle_key(tri) not in known)


def nominal_upper_retention_shell(flat, *, solid):
    """Project retained upper wings using the already-resolved source solid.

    This corrects only the nominal sharp envelope. The source-keyed lower
    fold/UV evidence is left with the original solver; no physical-flow or
    export certificate follows from this nominal union.
    """
    if solid.manufacturing_approved:
        raise GeometryError("TAIL_RETENTION_UNEXPECTED_EXPORT_APPROVAL")
    if (fold_guides_from_final_scene(solid.source_scene)
            != fold_guides_from_final_scene(flat.result_scene)):
        raise GeometryError("TAIL_RETENTION_RESOLVED_BEND_SOURCE_CHANGED")
    t=solid.thickness_mm
    rects=source_retention_rectangles(flat)
    for a,b,y0,y1 in rects:
        r=box(a,y0,b,y1)
        if r.difference(solid.source_material_with_holes).area>EPS:
            raise GeometryError('TAIL_RETENTION_AUTHORED_HOLE_CONFLICT')
    # Actual source feature identity still belongs to the existing solver.
    # A later release must validate root material flow, not just these skins.
    tris=tuple(tuple(solid.vertices_xyz[i] for i in face) for face in solid.indexed_triangle_faces)
    original=tris
    for index,(a,b,y0,y1) in enumerate(rects):
        # Existing miter at the crease already fills y0..y1,z=-T..0.
        # Remove the superfluous upright source-shelf volume above it.
        tris=tuple(p for tri in tris for p in _subtract_tab(tri,((a,b),(y0,y1),(0.,t))))
        # Exposed planar retained sheet and the actual FW end cut wall.
        tris+=_quad((a,y0,0.),(b,y0,0.),(b,y1,0.),(a,y1,0.))
        x=b if index==0 else a
        wall=_quad((x,y0,0.),(x,y0,t),(x,y1,t),(x,y1,0.))
        tris+=wall if index==0 else tuple((p,r,q) for p,q,r in wall)
    # Original lower V triangles cannot be removed by the upper cut. New
    # subdivisions on the interface may legitimately appear below the cap
    # plane; conform exact shared edges without moving their points.
    cutoff=min(rect[2] for rect in rects)
    lower_before=set(tri for tri in original if max(p[1] for p in tri)<cutoff-EPS)
    if not lower_before.issubset(set(tris)):
        raise GeometryError("TAIL_RETENTION_LOWER_V_CHANGED")
    tris=_conform_edges(tris)
    known = _verified_contact_inventory(original, tris)
    from .assembly_geometry import diagnose_world_mesh_self_intersections
    seen = set()
    checked = []
    for tri in tris:
        # No point below this plane was moved; lower faces only undergo
        # exact collinear subdivision, and the original lower mesh already
        # passed the full source-owned audit. Include every triangle that
        # can reach the changed upper region, including long side faces.
        if max(point[1] for point in tri) < cutoff - EPS:
            continue
        key = _triangle_key(tri)
        if key in known and key in seen:
            continue  # Only the exact pre-verified opposing V wall counterpart.
        seen.add(key)
        checked.append(tri)
    report = diagnose_world_mesh_self_intersections(
        tuple(checked), max_nonadjacent_pairs=len(checked)*(len(checked)-1)//2,
    )
    if (report.numerical_budget_exhausted or report.crossing_pair_count
            or report.coplanar_overlap_pair_count):
        raise GeometryError("TAIL_RETENTION_NOMINAL_SURFACE_INTERSECTION")
    # Independent signed volume is an exact orthogonal solid check; it
    # cannot turn a nominal sharp corner into a material-flow witness.
    signed=fsum(_dot(a,_cross(b,c))/6 for a,b,c in tris)
    removed=fsum((b-a)*(y1-y0)*t for a,b,y0,y1 in rects)
    if abs(signed-(solid.shell_signed_volume_mm3-removed))>1e-5:
        raise GeometryError('TAIL_RETENTION_SHARP_VOLUME_MISMATCH')
    from .assembly_geometry_primitives import triangle_bounds
    if any(abs(a-b)>EPS for expected, actual in
           zip(triangle_bounds(original), triangle_bounds(tris))
           for a,b in zip(expected,actual)):
        raise GeometryError("TAIL_RETENTION_FORMED_OUTSIDE_CHANGED")
    return tris,rects
