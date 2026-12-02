from ae_engine import WirePullBoxSpec, manufacturing_api as api
import pytest


def test_right_cover_uses_actual_right_mount_face():
    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    proposal = api.propose_wire_pull_holes(spec)
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    geometry = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source)).geometry
    face = next(f for f in geometry.part('box_body').mounting_faces if f.face_id == 'right')
    assert face.world_origin[0] == 318.5
    assert face.outward_normal == (1, 0, 0)
    assert face.u_direction == (0, 0, 1)
    assert api.pick_wire_pull_selectable_face(geometry, (330, 0, 0), (-1, 0, 0)) == ('box_body', 'right')
    result = api.project_wire_pull_right_flat_cover_nominal_dimensions(geometry, ('box_body', 'right'))
    assert result.source_face == ('box_body', 'right')
    assert all(v > 0 for v in result.nominal_size_uv_mm)
    with pytest.raises(ValueError, match='WIRE_PULL_RIGHT_COVER_FACE_REQUIRED'):
        api.project_wire_pull_right_flat_cover_nominal_dimensions(geometry, ('box_body', 'left'))


def test_right_cover_projection_retains_existing_opening():
    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=(900, 100, 960, 150))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    geometry = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source)).geometry
    witness = api.project_wire_pull_right_flat_cover_nominal_dimensions(geometry, ('box_body', 'right'))
    assert witness.source_face == ('box_body', 'right')
    reopened, _ = api.restore_wire_pull_project_snapshot(source)
    assert api.wire_pull_right_opening_bounds(reopened) == (900, 100, 960, 150)


@pytest.mark.parametrize('with_opening', (False, True))
def test_right_plate_uses_actual_host_skin_and_does_not_penetrate(with_opening):
    from ae_engine.cabinet_types.wire_pull_project import _restore_project
    from ae_engine.cabinet_types.wire_pull_holes import confirm_topology
    from ae_engine.cabinet_types.wire_pull_topology import _flat_overlay_on_mount_face
    from ae_engine.assembly_geometry_primitives import triangle_bounds
    from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    proposal = api.propose_wire_pull_holes(spec)
    if with_opening:
        proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=(900, 100, 960, 150))
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    proposal, _, _ = _restore_project(snapshot)
    body = confirm_topology(spec, proposal, manual=proposal.manual).part('box_body')
    geometry = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot)).geometry
    witness = api.project_wire_pull_right_flat_cover_nominal_dimensions(geometry, ('box_body', 'right'))
    face = next(f for f in body.mounting_faces if f.face_id == 'right')
    cover = _flat_overlay_on_mount_face('right_flat_cover', *witness.nominal_size_uv_mm,
        4, (637, 411, 223), face, witness.source_outer_bounds_uv_mm)
    body_bounds = triangle_bounds(body.world_triangles)
    cover_bounds = triangle_bounds(cover.world_triangles)
    assert body_bounds[0] == pytest.approx((-318.5, 318.5))
    assert cover_bounds[0] == pytest.approx((318.5, 322.5))
    assert diagnose_world_mesh_triangle_edge_incidence(cover.world_triangles).edges_manifold_closed
    assert cover.mounting_faces[0].outward_normal == face.outward_normal
    from dataclasses import replace
    for invalid_face in (replace(face, outward_normal=(-1, 0, 0)),
                         replace(face, u_direction=(0, 0, -1))):
        with pytest.raises(ValueError, match='HOST_FACE_REQUIRED'):
            _flat_overlay_on_mount_face('right_flat_cover', *witness.nominal_size_uv_mm,
                4, (637, 411, 223), invalid_face, witness.source_outer_bounds_uv_mm)
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    def skin(triangles, direction):
        polygons = []
        for tri in triangles:
            if all(abs(point[0]-318.5) < 1e-7 for point in tri):
                a,b,c = tri
                cross = (b[1]-a[1])*(c[2]-a[2]) - (b[2]-a[2])*(c[1]-a[1])
                if cross * direction > 0:
                    polygons.append(Polygon([(p[1],p[2]) for p in tri]))
        return unary_union(polygons)
    host_skin = skin(body.world_triangles, 1)
    cover_skin = skin(cover.world_triangles, -1)
    contact = host_skin.intersection(cover_skin)
    assert contact.area > 0
    assert cover_skin.difference(host_skin).area == pytest.approx(3000 if with_opening else 0)
    print('RIGHT_SKIN', 'contact_mm2', contact.area, 'gap_mm2', cover_skin.difference(host_skin).area)


@pytest.mark.parametrize('with_opening', (False, True))
def test_right_check_uses_source_joint_and_real_selection(with_opening, tmp_path):
    from ae_engine.assembly_geometry_primitives import triangle_bounds
    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    proposal = api.propose_wire_pull_holes(spec)
    if with_opening:
        proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=(900, 100, 960, 150))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    path = write_project(tmp_path / 'right-source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source})
    source = read_project(path)['snapshot']
    baseline = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source)).geometry
    result = api.resolve_wire_pull_right_flat_cover_check(source, cover_thickness_mm=4)
    geometry = result.geometry
    assert 'WIRE_PULL_RIGHT_FLAT_COVER_CHECK_ONLY' in result.diagnostics.warnings
    assert triangle_bounds(tuple(t for p in geometry.parts for t in p.formed_world_triangles))[0] == pytest.approx((-318.5, 322.5))
    for key in ('box_body', 'head', 'tail', 'lid'):
        assert geometry.part(key).formed_world_triangles == baseline.part(key).formed_world_triangles
    joint = next(j for j in geometry.joints if j.subject_part == 'right_flat_cover')
    assert (joint.target_part, joint.target_region, joint.direction) == ('box_body', 'right', '+X')
    assert api.pick_wire_pull_selectable_face(geometry, (330, 0, 0), (-1, 0, 0)) == ('box_body', 'right')
    assert api.wire_pull_selectable_face_render_part(geometry, ('box_body', 'right')) == 'right_flat_cover'


def test_right_check_rejects_foreign_joint_and_unsupported_opening():
    from dataclasses import replace
    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    proposal = api.propose_wire_pull_holes(spec)
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    geometry = api.resolve_wire_pull_right_flat_cover_check(source, cover_thickness_mm=4).geometry
    bad = replace(geometry.joints[-1], target_region='left')
    altered = replace(geometry, joints=(*geometry.joints[:-1], bad))
    assert api.pick_wire_pull_selectable_face(altered, (330,0,0), (-1,0,0)) is None
    proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=(45,270,105,320))
    other = api.build_wire_pull_project_snapshot(spec, proposal)
    with pytest.raises(ValueError, match='WIRE_PULL_RIGHT_COVER_OTHER_OPENINGS_UNSUPPORTED'):
        api.resolve_wire_pull_right_flat_cover_check(other, cover_thickness_mm=4)


@pytest.mark.parametrize('with_opening', (False, True))
def test_right_project_transaction_roundtrip_and_withdrawal(tmp_path, with_opening, monkeypatch):
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    proposal = api.propose_wire_pull_holes(spec)
    if with_opening:
        proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=(900,100,960,150))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    installed = api.edit_wire_pull_right_flat_cover_source(source, enabled=True, cover_thickness_mm=4)
    assert installed['wire_pull_standard']['version'] == 5
    path = write_project(tmp_path / 'right-installed.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':installed})
    restored = read_project(path)['snapshot']
    assert restored == installed
    proposal_after, renders = api.restore_wire_pull_project_snapshot(restored)
    assert proposal_after.spec.right_flat_cover_thickness_mm == 4
    assert any(key == 'right_flat_cover' for key,_ in renders)
    assert api.project_wire_pull_opening_controls(restored)[1][1] == ((900,100,960,150) if with_opening else None)
    assert api.edit_wire_pull_right_flat_cover_source(restored, enabled=False) == source
    with pytest.raises(ValueError, match='WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED'):
        api.resolve_wire_pull_left_flat_cover_check(restored)
    with pytest.raises(ValueError, match='WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED'):
        api.resolve_wire_pull_rear_flat_cover_check(restored)
    receipt = api.inspect_wire_pull_saved_export(path)
    assert receipt.manufacturing_blocker is None
    diagnostics = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=restored)).diagnostics
    assert 'WIRE_PULL_RIGHT_COVER_JOINT_UNVERIFIED' not in diagnostics.warnings
    assert 'WIRE_PULL_RIGHT_FLAT_COVER_CHECK_ONLY' not in diagnostics.warnings
    assert 'WIRE_PULL_RIGHT_SIDE_OPENING_UNVERIFIED' not in diagnostics.warnings
    out = tmp_path / 'output'
    out.mkdir()
    api.save_wire_pull_saved_project_dxf(path, out, expected_source_sha256=receipt.source_sha256)
    import ezdxf
    files = {p.stem:p for p in out.glob('*.dxf')}
    assert set(files) == set(receipt.part_keys) and 'right_flat_cover' in files
    for dxf in files.values():
        doc = ezdxf.readfile(dxf)
        assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    from copy import deepcopy
    wrong = deepcopy(restored)
    wrong['wire_pull_standard']['right_flat_cover']['host_face'] = 'left'
    with pytest.raises(ValueError, match='WIRE_PULL_RIGHT_COVER_PROJECT_OWNER_INVALID'):
        api.edit_wire_pull_right_flat_cover_source(wrong, enabled=False)
    from ae_engine.cabinet_types import wire_pull_saved_export
    def deny(*args, **kwargs):
        raise ValueError('TEST_UNVERIFIED_ATTACHMENT')
    monkeypatch.setattr(wire_pull_saved_export, '_validate_saved_rows', deny)
    rejected=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=restored))
    assert 'TEST_UNVERIFIED_ATTACHMENT' in rejected.diagnostics.warnings
    assert 'WIRE_PULL_RIGHT_COVER_JOINT_UNVERIFIED' in rejected.diagnostics.warnings
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker == 'TEST_UNVERIFIED_ATTACHMENT'


def test_right_export_rejects_stale_and_wrong_joint_before_staging(tmp_path, monkeypatch):
    from copy import deepcopy
    from dataclasses import replace
    from hashlib import sha256
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    from ae_engine import manufacturing_export
    from ae_engine.cabinet_types import wire_pull_saved_export
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    proposal=api.propose_wire_pull_holes(spec)
    source=api.build_wire_pull_project_snapshot(spec,proposal)
    installed=api.edit_wire_pull_right_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'right.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':installed})
    old_project=write_project(tmp_path/'old.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    old_dir=tmp_path/'old';old_dir.mkdir()
    original=api.inspect_wire_pull_saved_export(old_project)
    api.save_wire_pull_saved_project_dxf(old_project,old_dir,expected_source_sha256=original.source_sha256)
    def fingerprint():
        return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in old_dir.glob('*.dxf')}
    before=fingerprint()
    receipt=api.inspect_wire_pull_saved_export(path)
    assert receipt.manufacturing_blocker is None
    raw=path.read_bytes();path.write_bytes(raw+b' ')
    calls=[]
    monkeypatch.setattr(manufacturing_export,'_save_resolved_rows_atomic',lambda *a,**k:calls.append(True))
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_dxf(path,old_dir,expected_source_sha256=receipt.source_sha256,overwrite=True)
    assert not calls and fingerprint()==before
    path.write_bytes(raw)
    original_read=wire_pull_saved_export._read
    digest,proposal,renders,snapshot,physical,fixed=original_read(path)
    bad_joint=replace(physical.joints[-1],target_region='left')
    bad_graph=replace(physical.joint_graph,joints=(*physical.joints[:-1],bad_joint))
    foreign=replace(physical.parts[-1],part_key='foreign')
    for bad in (replace(physical,joint_graph=bad_graph),replace(physical,parts=(*physical.parts,foreign))):
        monkeypatch.setattr(wire_pull_saved_export,'_read',lambda *a,**k:(digest,proposal,renders,snapshot,bad,fixed))
        with pytest.raises(ValueError,match='WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED'):
            api.save_wire_pull_saved_project_dxf(path,old_dir,expected_source_sha256=receipt.source_sha256,overwrite=True)
        assert not calls and fingerprint()==before
    wrong=deepcopy(installed);wrong['wire_pull_standard']['right_flat_cover']['host_face']='left'
    with pytest.raises(ValueError,match='WIRE_PULL_RIGHT_COVER_PROJECT_OWNER_INVALID'):
        api.edit_wire_pull_right_flat_cover_source(wrong,enabled=False)


def test_right_cover_preserves_manual_cut_and_mark_in_saved_dxf(tmp_path):
    from dataclasses import replace
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    import ezdxf
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    hole=CircleFeature(4.,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(400,260))
    mark=replace(hole,layer='MARKING',diameter=2.,offset=Vec2(460,280))
    proposal=api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,mark)),))
    proposal=api.set_wire_pull_right_opening(proposal,flat_bounds=(900,100,960,150))
    source=api.build_wire_pull_project_snapshot(spec,proposal)
    installed=api.edit_wire_pull_right_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    assert installed['wire_pull_standard']['manual']==source['wire_pull_standard']['manual']
    path=write_project(tmp_path/'manual.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':installed})
    reopened=read_project(path)['snapshot']; restored,renders=api.restore_wire_pull_project_snapshot(reopened)
    assert hole in dict(restored.manual)['box_body'] and mark in dict(restored.manual)['box_body']
    receipt=api.inspect_wire_pull_saved_export(path); assert receipt.manufacturing_blocker is None
    out=tmp_path/'out';out.mkdir()
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    doc=ezdxf.readfile(out/'box_body.dxf')
    assert doc.header['$INSUNITS']==4 and not doc.audit().errors
    assert any(e.dxf.layer=='CUTTING' for e in doc.modelspace())
    assert any(e.dxf.layer=='MARKING' for e in doc.modelspace())
    assert api.edit_wire_pull_right_flat_cover_source(reopened,enabled=False)==source


def test_existing_v1_v2_v3_v4_sources_reopen_without_mutation(tmp_path):
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    p=api.propose_wire_pull_holes(spec)
    bare=api.build_wire_pull_project_snapshot(spec,p)
    left=api.edit_wire_pull_left_flat_cover_source(bare,enabled=True,cover_thickness_mm=4)
    v1=write_project(tmp_path/'v1.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':bare})
    v4=write_project(tmp_path/'v4.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':left})
    fixtures=Path(__file__).parent/'fixtures'
    v2=fixtures/'issue3508_wire_pull_rear_4mm.p6fold'
    v3=fixtures/'issue3508_wire_pull_rear_fixed_pairs_v3.p6fold'
    for expected,path in ((1,v1),(2,v2),(3,v3),(4,v4)):
        raw=path.read_bytes()
        snapshot=read_project(path)['snapshot']
        assert snapshot['wire_pull_standard']['version']==expected
        proposal,renders=api.restore_wire_pull_project_snapshot(snapshot)
        assert renders and proposal.spec.right_flat_cover_thickness_mm is None
        assert path.read_bytes()==raw
