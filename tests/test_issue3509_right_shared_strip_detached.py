"""Right-side detached CHECK, using the real saved side aperture and mount face."""
from copy import deepcopy
from dataclasses import replace
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.assembly_geometry_primitives import triangle_bounds
from ae_engine.cabinet_types import wire_pull_shared_opening_strip_check as owner
from ae_engine.cabinet_types.wire_pull_holes import confirm_topology
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def source(opening=True):
    spec = WirePullBoxSpec(637, 411, 223, 3, left_return_material_mm=25, right_return_material_mm=25)
    proposal = api.propose_wire_pull_holes(spec)
    if opening:
        proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=(929,125,1029,265))
    return api.build_wire_pull_project_snapshot(spec, proposal)


def solve(s, **overrides):
    args = dict(identity=('box_body','right'), seam_u=979, strip_thickness_mm=3, cover_thickness_mm=3)
    args.update(overrides)
    return api.resolve_wire_pull_right_shared_opening_strip_check(s, **args)


def test_right_real_seats_terminals_and_original_source(tmp_path):
    original = source()
    path = write_project(tmp_path/'right.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':original})
    raw = path.read_bytes()
    reopened = read_project(path)['snapshot']
    unchanged = deepcopy(reopened)
    view = solve(reopened)
    assert view.warning_code.endswith('CHECK_ONLY')
    assert view.identity == ('box_body','right')
    assert view.seat_contact_areas == pytest.approx((3430,3430))
    assert [x.evidence['overlap_area'] for x in view.end_contacts] == pytest.approx([150,150])
    assert all(x.locator_region.provenance['mount_face']=='box_body/right' for x in view.end_contacts)
    assert all(diagnose_world_mesh_triangle_edge_incidence(p.world_triangles).edges_manifold_closed
               for p in (*view.covers, view.strip))
    covers = sorted((triangle_bounds(p.world_triangles) for p in view.covers), key=lambda b:b[2][0])
    assert covers[1][2][0]-covers[0][2][1] == pytest.approx(1)
    assert triangle_bounds(view.strip.world_triangles)[0][1] == pytest.approx(318.5)
    original_geometry = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=reopened)).geometry
    strip_bounds = triangle_bounds(view.strip.world_triangles)
    for key in ('head', 'tail', 'lid'):
        other = triangle_bounds(original_geometry.part(key).formed_world_triangles)
        assert any(a[1] <= b[0] or b[1] <= a[0] for a,b in zip(strip_bounds, other))
    assert reopened == unchanged and path.read_bytes() == raw


def test_wrong_face_no_opening_and_seat_across_metal_rejected():
    with pytest.raises(ValueError, match='SOURCE_REQUIRED'):
        solve(source(), identity=('box_body','left'))
    with pytest.raises(ValueError, match='COMMON_CUT_REQUIRED'):
        solve(source(False))
    with pytest.raises(ValueError, match='TOO_NARROW'):
        solve(source(), seam_u=935)


def test_displaced_real_terminal_is_not_contact():
    s = source()
    view = solve(s)
    proposal, _ = api.restore_wire_pull_project_snapshot(s)
    body = confirm_topology(proposal.spec, proposal, manual=proposal.manual).part('box_body')
    host = next(f for f in body.mounting_faces if f.face_id == 'right')
    shifted = replace(view.strip, world_triangles=tuple(
        tuple((x,y+0.25,z) for x,y,z in tri) for tri in view.strip.world_triangles))
    with pytest.raises(ValueError, match='TERMINAL_SUPPORT_UNRESOLVED'):
        owner._strip_end_contacts(body, shifted, host, view.opening_uv)


def test_explicit_right_screw_pairs_cut_through_real_material_and_reject_bad_positions(tmp_path):
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from ae_engine.cabinet_types.wire_pull_saved_export import _volume
    spec = WirePullBoxSpec(637,411,223,3,left_return_material_mm=25,right_return_material_mm=25)
    anchor = FeatureAnchor.ABSOLUTE_FINISHED_FACE
    hole = CircleFeature(6,anchor,Vec2(400,100))
    mark = CircleFeature(2,anchor,Vec2(420,100),layer='MARKING')
    proposal = api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,mark)),))
    proposal = api.set_wire_pull_right_opening(proposal,flat_bounds=(929,125,1029,265))
    original = api.build_wire_pull_project_snapshot(spec,proposal)
    path = write_project(tmp_path/'pairs-source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':original})
    raw = path.read_bytes()
    saved = read_project(path)['snapshot']
    before = deepcopy(saved)
    prior_proposal,_ = api.restore_wire_pull_project_snapshot(saved)
    prior_body = confirm_topology(prior_proposal.spec,prior_proposal,manual=prior_proposal.manual).part("box_body")
    base = solve(saved)
    pairs = (owner.StripScrewPlacement('a',0,966,180,9,13,0,5.3),
             owner.StripScrewPlacement('b',1,992,180,9,13,90,5.3))
    cut = solve(saved,screws=pairs)
    assert cut.strip.part_key == base.strip.part_key == 'right_shared_opening_u_strip'
    assert len(cut.strip.render_data.material.interiors) == len(base.strip.render_data.material.interiors)+2
    assert len(cut.screw_pairs)==2 and cut.warning_code.endswith('CHECK_ONLY')
    for row, unc, piece in zip(cut.screw_pairs,base.covers,cut.covers):
        assert row.strip_world[1:] == pytest.approx(row.cover_world[1:])
        assert abs(row.strip_world[0]-row.cover_world[0]) == pytest.approx(3)
        assert len(piece.render_data.material.interiors)==len(unc.render_data.material.interiors)+1
        loss=unc.render_data.material.area-piece.render_data.material.area
        assert _volume(unc.world_triangles)-_volume(piece.world_triangles) == pytest.approx(loss*3,rel=1e-10,abs=1e-7)
        assert diagnose_world_mesh_triangle_edge_incidence(piece.world_triangles).edges_manifold_closed
    loss=base.strip.render_data.material.area-cut.strip.render_data.material.area
    assert _volume(base.strip.world_triangles)-_volume(cut.strip.world_triangles) == pytest.approx(loss*3,rel=1e-10,abs=1e-7)
    assert diagnose_world_mesh_triangle_edge_incidence(cut.strip.world_triangles).edges_manifold_closed
    assert [c.evidence['overlap_area'] for c in cut.end_contacts] == pytest.approx([150,150])
    assert saved==before and path.read_bytes()==raw
    restored,_=api.restore_wire_pull_project_snapshot(saved)
    assert restored.manual == proposal.manual
    body_after = confirm_topology(restored.spec,restored,manual=restored.manual).part("box_body")
    assert body_after.world_triangles == prior_body.world_triangles
    assert body_after.render_data.scene == prior_body.render_data.scene
    assert any(p.layer == "MARKING" for p in body_after.render_data.scene.primitives)
    for bad in ((pairs[0],replace(pairs[0],group_id='overlap')),
                (replace(pairs[0],host_u=979),),
                (replace(pairs[0],host_u=930),)):
        with pytest.raises(ValueError,match='MATERIAL_OR_OVERLAP|CONTACT_REQUIRED'):
            solve(saved,screws=bad)
