"""Real merged hardware source plus first two-fold strip seat; never an export."""
import pytest
from ae_engine.contracts import FoldProfileSegment as Segment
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


@pytest.mark.parametrize('strip_t,area',[(2.,104.),(4.,150.)])
def test_check_replays_true_terminal_walls_before_any_admission(tmp_path,strip_t,area):
    from dataclasses import replace
    from ae_engine.cabinet_types.wire_pull_holes import confirm_topology
    from ae_engine.cabinet_types import wire_pull_shared_opening_strip_check as owner

    source=make(25.,3.)
    screws=(owner.StripScrewPlacement('a',0,117.,180.,9.,13.,0,5.3),
            owner.StripScrewPlacement('b',1,143.,180.,9.,13.,90,5.3))
    saved,_=api.confirm_wire_pull_left_shared_opening_strip_check(
        source,expected_snapshot=source,identity=('box_body','left'),seam_u=130.,
        strip_thickness_mm=strip_t,cover_thickness_mm=2.5,screws=screws)
    project=write_project(tmp_path/'terminal.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':saved})
    original=project.read_bytes()
    view=api.project_wire_pull_left_shared_opening_strip_check_view(read_project(project)['snapshot'])
    contacts=view.end_contacts
    assert [(c.locator_region.region_id,c.attached_region.region_id) for c in contacts]==[
        ('left_opening:v_min','terminal:v_min'),('left_opening:v_max','terminal:v_max')]
    assert all(c.locator_part_id=='box_body' and c.attached_part_id==view.strip.part_key
               and c.locator_outward_normal==tuple(-a for a in c.attached_outward_normal)
               and c.evidence['plane_separation']==pytest.approx(0.) for c in contacts)
    assert [c.evidence['overlap_area'] for c in contacts]==pytest.approx([area,area])
    assert view.strip.render_data.material.is_valid and len(view.screw_pairs)==2
    assert api.inspect_wire_pull_saved_export(project,expected_snapshot=saved).manufacturing_blocker is None
    assert project.read_bytes()==original
    # A genuinely displaced terminal cannot borrow overlap from another plane.
    proposal,_=api.project_wire_pull_opening_controls(source)
    body=confirm_topology(proposal.spec,proposal,manual=proposal.manual).part('box_body')
    host=next(f for f in body.mounting_faces if f.face_id=='left')
    shifted=replace(view.strip,world_triangles=tuple(
        tuple((x,y+.25,z) for x,y,z in triangle) for triangle in view.strip.world_triangles))
    with pytest.raises(ValueError,match='TERMINAL_SUPPORT_UNRESOLVED'):
        owner._strip_end_contacts(body,shifted,host,view.opening_uv)


@pytest.mark.parametrize('fw,body_t',[(25.,3.),(30.,2.5)])
def test_strip_crosses_empty_aperture_corridor_but_not_cut_wall(fw,body_t):
    from dataclasses import replace
    from ae_engine.cabinet_types.wire_pull_holes import confirm_topology
    from ae_engine.cabinet_types import wire_pull_shared_opening_strip_check as owner
    source=make(fw,body_t)
    proposal,_=api.project_wire_pull_opening_controls(source)
    body=confirm_topology(proposal.spec,proposal,manual=proposal.manual).part('box_body')
    for thickness in (2.,4.):
        view=solve(source,identity=('box_body','left'),seam_u=130.,
                   strip_thickness_mm=thickness,cover_thickness_mm=2.5)
        assert len(view.end_contacts)==2
        owner._require_strip_outside_body_boundary(body,view.strip)
        for dy in (-.25,.25):
            moved=replace(view.strip,world_triangles=tuple(
                tuple((x,y+dy,z) for x,y,z in tri) for tri in view.strip.world_triangles))
            with pytest.raises(ValueError,match='APERTURE_CLEARANCE_UNPROVEN'):
                owner._require_strip_outside_body_boundary(body,moved)

def test_top_bottom_strip_uses_actual_u_walls_and_keeps_holes_coaxial(tmp_path):
    from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement

    path = write_project(tmp_path / 'base.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': make(25., 3.)})
    raw = path.read_bytes()
    src = read_project(path)['snapshot']
    args = dict(identity=('box_body','left'), seam_v=195., strip_thickness_mm=3., cover_thickness_mm=3.)
    from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
    screws = (StripScrewPlacement('bottom',0,130.,185.,9.,13.,0,5.3),
              StripScrewPlacement('top',1,130.,205.,9.,13.,90,5.3))
    result = solve(src, **args, screws=screws)
    assert result.seam_u is None and result.seam_v == 195.
    assert [c.locator_region.region_id for c in result.end_contacts] == ['left_opening:u_min','left_opening:u_max']
    assert [c.evidence['overlap_area'] for c in result.end_contacts] == pytest.approx((150.,150.))
    lo, vertical, depth = triangle_bounds(result.strip.world_triangles)
    assert vertical[1]-vertical[0] == pytest.approx(50.)
    assert depth[1]-depth[0] == pytest.approx(100.)
    assert diagnose_world_mesh_triangle_edge_incidence(result.strip.world_triangles).edges_manifold_closed
    assert len(result.strip.render_data.material.interiors) == 2
    v_bounds = [triangle_bounds(c.world_triangles)[1] for c in result.covers]
    assert v_bounds[1][0]-v_bounds[0][1] == pytest.approx(1.)
    for pair, cover in zip(result.screw_pairs, result.covers):
        assert pair.strip_world[1:] == pytest.approx(pair.cover_world[1:])
        assert len(cover.render_data.material.interiors) == 1
    assert len(result.screw_pairs) == 2 and path.read_bytes() == raw
    with pytest.raises(ValueError, match='SEAM_AXIS_REQUIRED'):
        solve(src, **args, seam_u=130.)
    with pytest.raises(ValueError, match='TOO_NARROW'):
        solve(src, **{**args,'seam_v':130.})
    with pytest.raises(ValueError, match='MATERIAL_OR_OVERLAP'):
        solve(src, **args,screws=(StripScrewPlacement('off',0,130.,225.,9.,13.,0,5.3),))

@pytest.mark.parametrize('profile, expected_profile, folds, part_key', [
    ((Segment(12., -90., phase6_key='left_leg'),
      Segment(48., core='W', phase6_key='seat')),
     (12., 48.), 1, 'left_shared_opening_l_strip'),
    ((Segment(48., -90., core='W', phase6_key='seat'),
      Segment(12., phase6_key='right_leg')),
     (48., 12.), 1, 'left_shared_opening_l_strip'),
    ((Segment(50., core='W', phase6_key='seat'),), (50.,), 0,
     'left_shared_opening_flat_strip'),
])
def test_public_detached_check_accepts_explicit_profile(profile, expected_profile, folds, part_key):
    from pathlib import Path
    from hashlib import sha256

    fixture = Path(__file__).parent / 'fixtures' / 'issue3509_left_shared_opening_strip_source.p6fold'
    source_bytes = fixture.read_bytes()
    assert sha256(source_bytes).hexdigest() == '0e958908862d14119a8d8e6bded2d2ab6450327a0d5bc4f1b899345792bf52bb'
    source = read_project(fixture)['snapshot']
    from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
    from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
    screws = (StripScrewPlacement('left_a', 0, 117., 180., 9., 13., 0, 5.3),
              StripScrewPlacement('left_b', 1, 143., 180., 9., 13., 90, 5.3))

    result = api.resolve_wire_pull_left_shared_opening_strip_check(
        source, expected_snapshot=source, identity=('box_body', 'left'),
        seam_u=130., strip_thickness_mm=2., cover_thickness_mm=2.,
        profile=profile, screws=screws)

    assert result.opening_uv == (80., 125., 180., 265.)
    assert result.strip.part_key == part_key
    assert tuple(segment.length for segment in result.strip.x_profile) == expected_profile
    assert len(result.strip.render_data.fold_guides) == folds
    assert all(0. < area < 3430. for area in result.seat_contact_areas)
    assert [contact.evidence['overlap_area'] for contact in result.end_contacts] == pytest.approx((100., 100.))
    assert all(contact.locator_part_id == 'box_body' and contact.attached_part_id == part_key
               for contact in result.end_contacts)
    assert len(result.screw_pairs) == 2
    assert all(pair.strip_world[1:] == pytest.approx(pair.cover_world[1:]) for pair in result.screw_pairs)
    assert result.warning_code == 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'
    assert diagnose_world_mesh_triangle_edge_incidence(result.strip.world_triangles).edges_manifold_closed
    assert len(result.strip.render_data.material.interiors) == 2
    assert fixture.read_bytes() == source_bytes

def _profile_rows():
    return (
        (Segment(12., -90., phase6_key='left_leg'), Segment(48., core='W', phase6_key='seat')),
        (Segment(48., -90., core='W', phase6_key='seat'), Segment(12., phase6_key='right_leg')),
        (Segment(50., core='W', phase6_key='seat'),),
    )


def _exact_source():
    from pathlib import Path
    from hashlib import sha256

    fixture = Path(__file__).parent / 'fixtures' / 'issue3509_left_shared_opening_strip_source.p6fold'
    raw = fixture.read_bytes()
    assert sha256(raw).hexdigest() == '0e958908862d14119a8d8e6bded2d2ab6450327a0d5bc4f1b899345792bf52bb'
    return fixture, raw, read_project(fixture)['snapshot']


def test_public_detached_check_keeps_legacy_u_when_profile_omitted():
    fixture, raw, source = _exact_source()
    result = api.resolve_wire_pull_left_shared_opening_strip_check(
        source, expected_snapshot=source, identity=('box_body', 'left'), seam_u=130.,
        strip_thickness_mm=2., cover_thickness_mm=2.)
    assert result.opening_uv == (80., 125., 180., 265.)
    assert tuple(segment.length for segment in result.strip.x_profile) == (12., 46., 12.)
    assert result.strip.part_key == 'left_shared_opening_u_strip'
    assert len(result.strip.render_data.fold_guides) == 2
    assert result.seat_contact_areas == pytest.approx((3430., 3430.))
    assert result.warning_code == 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'
    assert fixture.read_bytes() == raw


@pytest.mark.parametrize('profile, expected_profile, folds, part_key', [
    (_profile_rows()[0], (12., 48.), 1, 'left_shared_opening_l_strip'),
    (_profile_rows()[1], (48., 12.), 1, 'left_shared_opening_l_strip'),
    (_profile_rows()[2], (50.,), 0, 'left_shared_opening_flat_strip'),
])
def test_public_detached_check_reuses_same_source_for_horizontal_seam(profile, expected_profile, folds, part_key):
    fixture, raw, source = _exact_source()
    from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
    screws = (StripScrewPlacement('bottom', 0, 130., 185., 9., 13., 0, 5.3),
              StripScrewPlacement('top', 1, 130., 205., 9., 13., 90, 5.3))
    result = api.resolve_wire_pull_left_shared_opening_strip_check(
        source, expected_snapshot=source, identity=('box_body', 'left'), seam_v=195.,
        strip_thickness_mm=2., cover_thickness_mm=2., profile=profile, screws=screws)
    assert result.seam_u is None and result.seam_v == 195.
    assert result.strip.part_key == part_key
    assert tuple(segment.length for segment in result.strip.x_profile) == expected_profile
    assert len(result.strip.render_data.fold_guides) == folds
    assert [contact.evidence['overlap_area'] for contact in result.end_contacts] == pytest.approx((100., 100.))
    assert all(contact.locator_part_id == 'box_body' and contact.attached_part_id == part_key
               for contact in result.end_contacts)
    assert all(0. < area < 2450. for area in result.seat_contact_areas)
    assert len(result.screw_pairs) == 2
    assert all(pair.strip_world[1:] == pytest.approx(pair.cover_world[1:]) for pair in result.screw_pairs)
    assert diagnose_world_mesh_triangle_edge_incidence(result.strip.world_triangles).edges_manifold_closed
    assert fixture.read_bytes() == raw


def test_public_detached_check_rejects_stale_owner_split_openings_and_invalid_profiles():
    from copy import deepcopy

    _, _, source = _exact_source()
    left = _profile_rows()[0]
    with pytest.raises(ValueError, match='PROJECT_SOURCE_CHANGED'):
        api.resolve_wire_pull_left_shared_opening_strip_check(
            source, expected_snapshot={}, identity=('box_body', 'left'), seam_u=130.,
            strip_thickness_mm=2., cover_thickness_mm=2., profile=left)
    with pytest.raises(ValueError, match='SOURCE_REQUIRED'):
        api.resolve_wire_pull_left_shared_opening_strip_check(
            source, expected_snapshot=source, identity=('box_body', 'right'), seam_u=130.,
            strip_thickness_mm=2., cover_thickness_mm=2., profile=left)

    spec = WirePullBoxSpec(637, 411, 223, 2.)
    split = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(
        api.propose_wire_pull_holes(spec), openings=(('lower', (80., 125., 180., 180.)),
                                                     ('upper', (80., 195., 180., 265.)))))
    with pytest.raises(ValueError, match='COMMON_CUT_REQUIRED'):
        api.resolve_wire_pull_left_shared_opening_strip_check(
            split, expected_snapshot=split, identity=('box_body', 'left'), seam_u=130.,
            strip_thickness_mm=2., cover_thickness_mm=2., profile=left)

    for profile in (
            (Segment(12., 90., phase6_key='left_leg'), Segment(48., core='W', phase6_key='seat')),
            (Segment(12., -90., phase6_key='unknown_leg'), Segment(48., core='W', phase6_key='seat')),
            (Segment(12., -90., phase6_key='left_leg'), Segment(47., core='W', phase6_key='seat')),
            (Segment(49., core='W', phase6_key='seat'),),
            [Segment(50., core='W', phase6_key='seat')],
    ):
        with pytest.raises(ValueError, match='PROFILE_REQUIRED|PLACEMENT_CHANGED'):
            api.resolve_wire_pull_left_shared_opening_strip_check(
                source, expected_snapshot=source, identity=('box_body', 'left'), seam_u=130.,
                strip_thickness_mm=2., cover_thickness_mm=2., profile=profile)

    changed = deepcopy(source)
    changed['wire_pull_standard']['version'] += 1
    with pytest.raises(ValueError, match='PROJECT_SOURCE_CHANGED'):
        api.resolve_wire_pull_left_shared_opening_strip_check(
            changed, expected_snapshot=source, identity=('box_body', 'left'), seam_u=130.,
            strip_thickness_mm=2., cover_thickness_mm=2., profile=left)
    with pytest.raises(ValueError, match='SEAM_AXIS_REQUIRED'):
        api.resolve_wire_pull_left_shared_opening_strip_check(
            source, expected_snapshot=source, identity=('box_body', 'left'), seam_u=130., seam_v=195.,
            strip_thickness_mm=2., cover_thickness_mm=2., profile=left)
    with pytest.raises(ValueError, match='TOO_NARROW'):
        api.resolve_wire_pull_left_shared_opening_strip_check(
            source, expected_snapshot=source, identity=('box_body', 'left'), seam_u=95.,
            strip_thickness_mm=2., cover_thickness_mm=2., profile=left)
