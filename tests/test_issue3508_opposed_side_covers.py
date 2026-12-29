from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import pytest
import ezdxf
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def finger(paths):
    return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in paths}


@pytest.mark.parametrize('first',('left','right'))
@pytest.mark.parametrize('with_opening',(False,True))
def test_opposed_sources_save_export_and_withdraw(tmp_path, first, with_opening):
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    hole=CircleFeature(4.,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(400,260))
    mark=replace(hole,layer='MARKING',diameter=2.,offset=Vec2(460,280))
    p=api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,mark)),))
    if with_opening:
        p=api.set_wire_pull_right_opening(p,flat_bounds=(900,100,960,150))
    source=api.build_wire_pull_project_snapshot(spec,p)
    edits={'left':api.edit_wire_pull_left_flat_cover_source,'right':api.edit_wire_pull_right_flat_cover_source}
    other='right' if first=='left' else 'left'
    ts={'left':4,'right':3}
    one=edits[first](source,enabled=True,cover_thickness_mm=ts[first])
    both=edits[other](one,enabled=True,cover_thickness_mm=ts[other])
    assert both['wire_pull_standard']['version']==6
    assert both['wire_pull_standard']['manual']==source['wire_pull_standard']['manual']
    path=write_project(tmp_path/'both.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':both})
    saved=read_project(path)['snapshot'];assert saved==both
    restored,renders=api.restore_wire_pull_project_snapshot(saved)
    assert {k for k,_ in renders}=={'box_body','head','tail','lid','left_flat_cover','right_flat_cover'}
    assert (restored.spec.width,restored.spec.left_flat_cover_thickness_mm,restored.spec.right_flat_cover_thickness_mm)==(637,4,3)
    assert api.project_wire_pull_opening_controls(saved)[1][1]==((900,100,960,150) if with_opening else None)
    assert hole in dict(restored.manual)['box_body'] and mark in dict(restored.manual)['box_body']
    g=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=saved)).geometry
    bounds=triangle_bounds(tuple(t for part in g.parts for t in part.formed_world_triangles))
    assert bounds[0]==pytest.approx((-322.5,321.5))
    assert api.pick_wire_pull_selectable_face(g,(-330,0,0),(1,0,0))==('box_body','left')
    assert api.pick_wire_pull_selectable_face(g,(330,0,0),(-1,0,0))==('box_body','right')
    assert edits[other](saved,enabled=False)==one
    remaining=edits[first](saved,enabled=False)
    assert remaining==edits[other](source,enabled=True,cover_thickness_mm=ts[other])
    assert edits[other](remaining,enabled=False)==source
    receipt=api.inspect_wire_pull_saved_export(path,expected_snapshot=saved)
    assert receipt.manufacturing_blocker is None
    out=tmp_path/'out';out.mkdir()
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    files={p.stem:p for p in out.glob('*.dxf')}
    assert set(files)==set(receipt.part_keys)
    for f in files.values():
        doc=ezdxf.readfile(f);assert doc.header['$INSUNITS']==4 and not doc.audit().errors
    assert any(e.dxf.layer=='MARKING' for e in ezdxf.readfile(files['box_body']).modelspace())
    before=finger(out.glob('*.dxf'))
    path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256,overwrite=True)
    assert finger(out.glob('*.dxf'))==before
    wrong=deepcopy(saved);wrong['wire_pull_standard']['right_flat_cover']['host_face']='left'
    with pytest.raises(ValueError,match='WIRE_PULL_RIGHT_COVER_PROJECT_OWNER_INVALID'):
        api.edit_wire_pull_left_flat_cover_source(wrong,enabled=False)


def test_opposed_wrong_joint_is_rejected_before_staging(tmp_path,monkeypatch):
    from ae_engine.cabinet_types import wire_pull_saved_export as saved
    from ae_engine import manufacturing_export
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    p=api.propose_wire_pull_holes(spec);source=api.build_wire_pull_project_snapshot(spec,p)
    dual=api.edit_wire_pull_left_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    dual=api.edit_wire_pull_right_flat_cover_source(dual,enabled=True,cover_thickness_mm=3)
    path=write_project(tmp_path/'dual.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':dual})
    bare=write_project(tmp_path/'bare.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    out=tmp_path/'out';out.mkdir()
    old=api.inspect_wire_pull_saved_export(bare)
    api.save_wire_pull_saved_project_dxf(bare,out,expected_source_sha256=old.source_sha256)
    before=finger(out.glob('*.dxf'))
    receipt=api.inspect_wire_pull_saved_export(path)
    digest,proposal,renders,snapshot,physical,fixed=saved._read(path)
    bad=replace(physical.joints[-1],target_region='left')
    graph=replace(physical.joint_graph,joints=(*physical.joints[:-1],bad))
    altered=replace(physical,joint_graph=graph)
    monkeypatch.setattr(saved,'_read',lambda *a,**k:(digest,proposal,renders,snapshot,altered,fixed))
    calls=[];monkeypatch.setattr(manufacturing_export,'_save_resolved_rows_atomic',lambda *a,**k:calls.append(True))
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED'):
        api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256,overwrite=True)
    assert not calls and finger(out.glob('*.dxf'))==before


def test_opposed_covers_preserve_four_original_physical_parts():
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    p=api.propose_wire_pull_holes(spec)
    p=api.set_wire_pull_right_opening(p,flat_bounds=(900,100,960,150))
    source=api.build_wire_pull_project_snapshot(spec,p)
    base=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source)).geometry
    both=api.edit_wire_pull_left_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    both=api.edit_wire_pull_right_flat_cover_source(both,enabled=True,cover_thickness_mm=3)
    assembled=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=both)).geometry
    for key in ('box_body','head','tail','lid'):
        assert assembled.part(key).formed_world_triangles==base.part(key).formed_world_triangles
        assert assembled.part(key).render_data.scene.primitives==base.part(key).render_data.scene.primitives


def test_opposed_diagnostics_fail_closed_without_rear_mislabel(tmp_path,monkeypatch):
    from ae_engine.cabinet_types import wire_pull_saved_export
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    p=api.propose_wire_pull_holes(spec);source=api.build_wire_pull_project_snapshot(spec,p)
    both=api.edit_wire_pull_left_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    both=api.edit_wire_pull_right_flat_cover_source(both,enabled=True,cover_thickness_mm=3)
    path=write_project(tmp_path/'both.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':both})
    def fail(*args,**kwargs):
        raise ValueError('TEST_UNVERIFIED_JOINT')
    monkeypatch.setattr(wire_pull_saved_export,'_validate_saved_rows',fail)
    result=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=both))
    assert 'TEST_UNVERIFIED_JOINT' in result.diagnostics.warnings
    assert 'WIRE_PULL_OPPOSED_SIDE_COVERS_CHECK_ONLY' in result.diagnostics.warnings
    assert 'WIRE_PULL_REAR_FLAT_COVER_CHECK_ONLY' not in result.diagnostics.warnings
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker=='TEST_UNVERIFIED_JOINT'


def test_both_openings_keep_original_body_mesh_and_face_world_frames():
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    p=api.propose_wire_pull_holes(spec)
    p=api.set_wire_pull_left_opening(p,flat_bounds=(45,270,105,320))
    p=api.set_wire_pull_right_opening(p,flat_bounds=(900,100,960,150))
    source=api.build_wire_pull_project_snapshot(spec,p)
    bare=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source)).geometry
    both=api.edit_wire_pull_left_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    both=api.edit_wire_pull_right_flat_cover_source(both,enabled=True,cover_thickness_mm=3)
    geometry=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=both)).geometry
    for key in ('box_body','head','tail','lid'):
        assert geometry.part(key).formed_world_triangles==bare.part(key).formed_world_triangles
        assert geometry.part(key).render_data.scene.primitives==bare.part(key).render_data.scene.primitives
        assert geometry.part(key).mounting_faces==bare.part(key).mounting_faces


@pytest.mark.parametrize('both', (False, True, None), ids=('right-v5','opposed-v6','left-v4'))
def test_saved_side_overlay_hole_defaults_preserve_physical_cover_sources(tmp_path, both):
    from ezdxf.lldxf.tagwriter import TagCollector

    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    hole = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    mark = replace(hole, layer='MARKING', diameter=2., offset=Vec2(460, 280))
    bare_proposal = api.propose_wire_pull_holes(spec, manual=(('box_body', (hole, mark)),))
    if both is not None:
        bare_proposal = api.set_wire_pull_right_opening(bare_proposal, flat_bounds=(900, 100, 960, 150))
    bare = api.build_wire_pull_project_snapshot(spec, bare_proposal)

    def install(snapshot):
        if both is None:
            return api.edit_wire_pull_left_flat_cover_source(snapshot, enabled=True, cover_thickness_mm=4)
        result = api.edit_wire_pull_right_flat_cover_source(snapshot, enabled=True, cover_thickness_mm=3)
        if both:
            result = api.edit_wire_pull_left_flat_cover_source(result, enabled=True, cover_thickness_mm=4)
        return result

    source = install(bare)
    row = source['wire_pull_standard']
    assert row['version'] == (4 if both is None else 6 if both else 5)
    defaults = dict(row['options']['defaults'], anchor_near=110., seal_offset=115.)
    faces = (('lid', 'outer'),)
    _, edited_bare = api.propose_wire_pull_hole_defaults(
        bare, expected_snapshot=bare, defaults=defaults, anchor_faces=faces)
    expected = install(edited_bare)
    path = write_project(tmp_path/'old.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source})
    original = path.read_bytes()
    saved_source = read_project(path)['snapshot']
    proposal, candidate = api.propose_wire_pull_hole_defaults(
        saved_source, expected_snapshot=saved_source, defaults=defaults, anchor_faces=faces)
    assert candidate == expected
    assert proposal == api.restore_wire_pull_project_snapshot(candidate)[0]
    new_row = candidate['wire_pull_standard']
    for field in ('version', 'spec', 'manual', 'overrides', 'additions', 'removed', 'sizes'):
        assert new_row[field] == row[field]
    for field in ('left_flat_cover','right_flat_cover'):
        assert new_row.get(field) == row.get(field)
    anchors = tuple(m for m in proposal.members if m.kind == 'anchor')
    assert len(anchors) == 4 and {(m.part_key,m.face_id) for m in anchors} == {('lid','outer')}
    assert hole in dict(proposal.manual)['box_body'] and mark in dict(proposal.manual)['box_body']
    before_assembly = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source)).geometry
    after_assembly = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=candidate)).geometry
    assert before_assembly.joints == after_assembly.joints
    for key in ('left_flat_cover',) if both is None else ('right_flat_cover', 'left_flat_cover') if both else ('right_flat_cover',):
        assert before_assembly.part(key) == after_assembly.part(key)
    new_path = write_project(tmp_path/'new.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': candidate})
    assert read_project(new_path)['snapshot'] == candidate

    def output(project, snapshot, folder):
        receipt = api.inspect_wire_pull_saved_export(project, expected_snapshot=snapshot)
        assert receipt.manufacturing_blocker is None
        paths = api.save_wire_pull_saved_project_dxf(project, folder, expected_source_sha256=receipt.source_sha256)
        result = {}
        for key, dxf in paths.items():
            doc = ezdxf.readfile(dxf)
            assert doc.units == 4 and not doc.audit().errors
            result[key] = sorted(repr([(t.code,t.value) for t in TagCollector.dxftags(e)
                                       if t.code not in (5,330)]) for e in doc.modelspace())
        return result

    old, new = output(path, source, tmp_path/'old'), output(new_path, candidate, tmp_path/'new')
    assert set(old) == set(new) and {k for k in old if old[k] != new[k]} == {'box_body','lid'}
    old_fingerprint = finger((tmp_path/'old').glob('*.dxf'))
    with pytest.raises(ValueError, match='WIRE_PULL_PROJECT_SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(source, expected_snapshot=candidate, defaults=defaults)
    wrong = deepcopy(source)
    side = 'left' if both is None else 'right'
    wrong['wire_pull_standard'][side+'_flat_cover']['host_face'] = 'right' if side == 'left' else 'left'
    with pytest.raises(ValueError, match='WIRE_PULL_'+side.upper()+'_COVER_PROJECT_OWNER_INVALID'):
        api.propose_wire_pull_hole_defaults(wrong, expected_snapshot=wrong, defaults=defaults)
    with pytest.raises(ValueError):
        api.propose_wire_pull_hole_defaults(source, expected_snapshot=source, defaults=dict(defaults,anchor_near=float('nan')))
    # An unconfirmed rear-cover source still cannot use the side-overlay edit.
    check_bare = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_rear_opening(api.propose_wire_pull_holes(spec), flat_bounds=(400,150,500,210)))
    check_only = api.edit_wire_pull_rear_flat_cover_source(check_bare, enabled=True, cover_thickness_mm=4)
    assert check_only['wire_pull_standard']['version'] == 2
    with pytest.raises(ValueError, match='WIRE_PULL_HOLE_DEFAULTS_PROJECT_VERSION_UNSUPPORTED'):
        api.propose_wire_pull_hole_defaults(check_only, expected_snapshot=check_only, defaults=defaults)
    # A covered side can still be selected in the editor, but the original
    # physical contact guard must reject an incompatible automatic anchor.
    for face in (('left',) if both is None else ('right', 'left') if both else ('right',)):
        with pytest.raises(ValueError, match='WIRE_PULL_'+face.upper()+'_COVER_CONTACT_AREA_REQUIRED'):
            api.propose_wire_pull_hole_defaults(
                source, expected_snapshot=source, defaults=dict(defaults,anchor_near=90.),
                anchor_faces=(('box_body',face),))
    assert path.read_bytes() == original and finger((tmp_path/'old').glob('*.dxf')) == old_fingerprint
