"""Real merged hardware source plus first two-fold strip seat; never an export."""
import pytest
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import (
    resolve_left_shared_opening_strip_check as solve,
)


def make(fw, thickness):
    spec=WirePullBoxSpec(637,411,223,thickness,left_return_material_mm=fw,right_return_material_mm=fw)
    p=api.propose_wire_pull_holes(spec)
    return api.build_wire_pull_project_snapshot(spec,api.set_wire_pull_left_opening(p,flat_bounds=(80.,125.,180.,265.)))


@pytest.mark.parametrize('fw,t,core', [(25.,3.,44.),(30.,2.5,55.)])
def test_source_seam_returns_closed_two_fold_strip_and_two_real_seats(tmp_path,fw,t,core):
    project=tmp_path/"source.p6fold"
    write_project(project,{"schema":PROJECT_SCHEMA,"snapshot":make(fw,t)})
    before=project.read_bytes()
    source=read_project(project)["snapshot"]
    result=solve(source,identity=('box_body','left'),seam_u=130.,strip_thickness_mm=t,cover_thickness_mm=t)
    part=result.strip
    assert result.opening_uv==(80.,125.,180.,265.)
    assert tuple(seg.length for seg in part.x_profile)==(12.,core,12.)
    assert len(part.render_data.fold_guides)==2
    assert part.render_data.material.area==pytest.approx((core+24)*140)
    assert diagnose_world_mesh_triangle_edge_incidence(part.world_triangles).edges_manifold_closed
    b=triangle_bounds(part.world_triangles)
    assert b[2][1]-b[2][0]==pytest.approx(2*fw)
    assert b[1][1]-b[1][0]==pytest.approx(140)
    assert result.seat_contact_areas==pytest.approx(((fw-.5)*140,)*2)
    assert result.warning_code.endswith('CHECK_ONLY')
    assert project.read_bytes()==before
    assert all(seg.angle is None for seg in part.y_profile)
    with pytest.raises(ValueError, match='TOO_NARROW'):
        solve(source,identity=('box_body','left'),seam_u=95.,strip_thickness_mm=t,cover_thickness_mm=t)


def test_two_independent_cutouts_are_not_an_authority_for_a_strip():
    spec=WirePullBoxSpec(637,411,223,3.)
    src=api.build_wire_pull_project_snapshot(spec,api.set_wire_pull_left_split_openings(
        api.propose_wire_pull_holes(spec),openings=(('lower',(80.,125.,180.,180.)),('upper',(80.,195.,180.,265.)))))
    with pytest.raises(ValueError, match='COMMON_CUT_REQUIRED'):
        solve(src,identity=('box_body','left'),seam_u=130.,strip_thickness_mm=3.,cover_thickness_mm=3.)


def test_two_explicit_screws_have_real_cover_slots_and_strip_round_holes(tmp_path):
    from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
    from ae_engine.sheetmetal_drawing import CirclePrimitive, PolylinePrimitive

    project = tmp_path / 'source.p6fold'
    write_project(project, {'schema': PROJECT_SCHEMA, 'snapshot': make(25.,3.)})
    raw = project.read_bytes()
    source = read_project(project)['snapshot']
    args = dict(identity=('box_body','left'),seam_u=130.,strip_thickness_mm=3.,cover_thickness_mm=3.)
    screws=(StripScrewPlacement('left_a',0,117.,180.,9.,13.,0,5.3),
            StripScrewPlacement('left_b',1,143.,180.,9.,13.,90,5.3))
    result=solve(source,**args,screws=screws)
    assert len(result.screw_pairs)==2
    assert len(result.strip.render_data.material.interiors)==2
    assert all(0 < area < 3430. for area in result.seat_contact_areas)
    circles=[p for p in result.strip.render_data.scene.primitives if isinstance(p,CirclePrimitive)]
    assert [p.radius*2 for p in circles]==[5.3,5.3]
    for row,part,expected in zip(result.screw_pairs,result.covers,((13.,9.),(9.,13.))):
        assert row.strip_world[1:]==pytest.approx(row.cover_world[1:])
        assert abs(row.strip_world[0]-row.cover_world[0])==pytest.approx(3)
        assert row.strip_uv!=row.cover_uv
        assert len(part.render_data.material.interiors)==1
        [slot]=[p for p in part.render_data.scene.primitives if isinstance(p,PolylinePrimitive)
                 and p.layer=='CUTTING' and p.semantic_id!='OUTER_BOUNDARY']
        assert slot.closed
        ux=[p.x for p in slot.points]
        vy=[p.y for p in slot.points]
        assert (max(ux)-min(ux),max(vy)-min(vy))==pytest.approx(expected)
        assert ((max(ux)+min(ux))/2,(max(vy)+min(vy))/2)==pytest.approx(row.cover_uv)
    assert project.read_bytes()==raw
    with pytest.raises(ValueError,match='CONTACT_REQUIRED|MATERIAL_OR_OVERLAP'):
        solve(source,**args,screws=(StripScrewPlacement('gap',0,130.,180.,9.,13.,0,5.3),))
    with pytest.raises(ValueError,match='MATERIAL_OR_OVERLAP'):
        solve(source,**args,screws=(*screws,StripScrewPlacement('collision',0,118.,180.,9.,13.,0,5.3)))
    with pytest.raises(ValueError,match='MATERIAL_OR_OVERLAP'):
        solve(source,**args,screws=(StripScrewPlacement('leg',1,153.,180.,9.,13.,0,5.3),))
