"""First-type single left exterior flat-cover Engine and Main round trip."""
from dataclasses import replace as dc_replace
from hashlib import sha256
import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest
from shapely.geometry import Polygon
from shapely.ops import unary_union

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.assembly_geometry_primitives import triangle_bounds
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


BLOCKER = 'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED'
BASE_PARTS = {'box_body', 'head', 'tail', 'lid'}
LEFT_PARTS = BASE_PARTS | {'left_flat_cover'}


def _source():
    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    proposal = api.propose_wire_pull_holes(spec)
    return api.build_wire_pull_project_snapshot(spec, proposal)


def _fingerprints(paths):
    return {str(path): (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in paths}


def test_engine_left_external_flat_cover_check_save_open_selection_and_export_gate(tmp_path):
    source = _source()
    installed = api.edit_wire_pull_left_flat_cover_source(
        source, enabled=True, cover_thickness_mm=4,
    )
    assert installed['wire_pull_standard']['version'] == 4
    assert installed['wire_pull_standard']['left_flat_cover'] == {
        'part_key': 'left_flat_cover', 'host_part': 'box_body', 'host_face': 'left',
        'form': 'flat_overlay', 'thickness_mm': 4.0,
    }
    assert 'left_flat_cover_thickness_mm' not in installed['wire_pull_standard']['spec']

    bare = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=source),
    ).geometry
    result = api.resolve_wire_pull_left_flat_cover_check(source, cover_thickness_mm=4)
    geometry = result.geometry
    assert result.diagnostics.warnings == (
        'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED', 'WIRE_PULL_LEFT_FLAT_COVER_CHECK_ONLY',
    )
    assert {part.part_key for part in geometry.parts} == LEFT_PARTS
    assert {part.part_key for part in bare.parts} == BASE_PARTS
    bounds = triangle_bounds(tuple(tri for part in geometry.parts
                                   for tri in part.formed_world_triangles))
    assert tuple(high-low for low, high in bounds) == (641, 411, 223)
    assert api.project_wire_pull_plain_overlay_view_dimensions(geometry) == (641, 411, 223)
    assert api.project_wire_pull_plain_overlay_view_dimensions(bare) is None
    missing = dc_replace(geometry, parts=tuple(dc_replace(p, formed_world_triangles=None) if p.part_key == 'left_flat_cover' else p for p in geometry.parts))
    with pytest.raises(ValueError, match='WIRE_PULL_PLAIN_OVERLAY_VIEW_SOURCE_REQUIRED'):
        api.project_wire_pull_plain_overlay_view_dimensions(missing)
    from phase6_final_scene_view import build_wire_pull_committed_view_request
    view = build_wire_pull_committed_view_request(result, (637, 411, 223, 4), None)
    assert view.finished_dimensions == (641, 411, 223)
    original_scope = build_wire_pull_committed_view_request(result, (637, 411, 223, 4), None, finished_dimensions_scope='原箱體尺寸')
    assert original_scope.finished_dimensions == (637, 411, 223)
    assert bounds[0] == pytest.approx((-322.5, 318.5))
    body = geometry.part('box_body')
    cover = geometry.part('left_flat_cover')
    for key in BASE_PARTS:
        assert geometry.part(key).formed_world_triangles == bare.part(key).formed_world_triangles
        assert geometry.part(key).mounting_faces == bare.part(key).mounting_faces
        assert geometry.part(key).render_data.scene.primitives == bare.part(key).render_data.scene.primitives
    assert cover.mounting_faces[0].outward_normal == (-1, 0, 0)
    assert cover.mounting_faces[0].world_origin[0] == pytest.approx(-322.5)
    assert diagnose_world_mesh_triangle_edge_incidence(
        cover.formed_world_triangles,
    ).edges_manifold_closed
    assert [joint for joint in geometry.joints if joint.subject_part == 'left_flat_cover'] == [
        next(joint for joint in geometry.joints if joint.joint_id == 'left_flat_cover:left')
    ]
    joint = geometry.joints[-1]
    assert (joint.joint_id, joint.target_part, joint.target_region,
            joint.relation.value, joint.direction) == (
        'left_flat_cover:left', 'box_body', 'left', 'OVERLAY', '-X',
    )
    # Independent projection of the opposed real skins proves finite contact.
    plane = -318.5
    body_skin, cover_skin = [], []
    for part, target, sign in ((body, body_skin, -1), (cover, cover_skin, 1)):
        for tri in part.formed_world_triangles:
            if all(abs(point[0] - plane) < 1e-6 for point in tri):
                a, b, c = tri
                normal_x = ((b[1]-a[1])*(c[2]-a[2])
                            - (b[2]-a[2])*(c[1]-a[1]))
                if normal_x * sign > 0:
                    target.append(Polygon([(point[1], point[2]) for point in tri]))
    contact = unary_union(body_skin).intersection(unary_union(cover_skin))
    assert contact.is_valid and contact.area > 0
    assert contact.area == pytest.approx(88753.0)
    assert contact.area == pytest.approx(unary_union(cover_skin).area)

    selectable = api.wire_pull_selectable_face_ids(geometry)
    assert selectable == api.wire_pull_selectable_face_ids(bare)
    assert api.pick_wire_pull_selectable_face(geometry, (-330, 0, 0), (1, 0, 0)) == (
        'box_body', 'left',
    )
    assert api.wire_pull_selectable_face_render_part(
        geometry, ('box_body', 'left'),
    ) == 'left_flat_cover'

    def assert_unselectable(candidate):
        assert api.wire_pull_selectable_face_ids(candidate) == ()
        assert api.wire_pull_selectable_face_render_part(
            candidate, ('box_body', 'left'),
        ) is None
        assert api.pick_wire_pull_selectable_face(
            candidate, (-330, 0, 0), (1, 0, 0),
        ) is None

    wrong_joint = dc_replace(geometry.joints[-1], direction='-Y')
    assert_unselectable(dc_replace(
        geometry, joints=geometry.joints[:-1] + (wrong_joint,),
    ))
    wrong_normal_cover = dc_replace(
        cover, mounting_faces=(dc_replace(cover.mounting_faces[0],
                                          outward_normal=(1, 0, 0)),),
    )
    assert_unselectable(dc_replace(
        geometry, parts=tuple(wrong_normal_cover if part.part_key == 'left_flat_cover'
                              else part for part in geometry.parts),
    ))
    missing_face_cover = dc_replace(cover, mounting_faces=())
    assert_unselectable(dc_replace(
        geometry, parts=tuple(missing_face_cover if part.part_key == 'left_flat_cover'
                              else part for part in geometry.parts),
    ))
    foreign_cover = dc_replace(cover, part_key='foreign_flat_cover')
    assert_unselectable(dc_replace(
        geometry, parts=tuple(foreign_cover if part.part_key == 'left_flat_cover'
                              else part for part in geometry.parts),
    ))

    assert api.pick_wire_pull_selectable_face(bare, (-330, 0, 0), (1, 0, 0)) == (
        'box_body', 'left',
    )
    restored = api.edit_wire_pull_left_flat_cover_source(installed, enabled=False)
    assert restored == source
    assert tuple(key for key, _ in api.restore_wire_pull_project_snapshot(restored)[1]) == (
        'box_body', 'head', 'tail', 'lid',
    )

    for invalid in (0, -1, True, float('nan')):
        with pytest.raises(ValueError):
            api.edit_wire_pull_left_flat_cover_source(
                source, enabled=True, cover_thickness_mm=invalid,
            )
    tampered = json.loads(json.dumps(installed))
    tampered['wire_pull_standard']['left_flat_cover']['host_face'] = 'right'
    with pytest.raises(ValueError, match='WIRE_PULL_LEFT_COVER_PROJECT_OWNER_INVALID'):
        api.restore_wire_pull_project_snapshot(tampered)

    original_path = write_project(tmp_path / 'left-source.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': source,
    })
    left_path = write_project(tmp_path / 'left-cover.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': installed,
    })
    assert read_project(left_path)['snapshot'] == installed
    opened, renders = api.restore_wire_pull_project_snapshot(read_project(left_path)['snapshot'])
    assert opened.spec.left_flat_cover_thickness_mm == 4
    assert tuple(key for key, _ in renders) == ('box_body', 'head', 'tail', 'lid', 'left_flat_cover')
    receipt = api.inspect_wire_pull_saved_export(left_path, expected_snapshot=installed)
    assert receipt.part_keys == ('box_body', 'head', 'tail', 'lid', 'left_flat_cover')
    assert receipt.manufacturing_blocker is None
    old_dir = tmp_path / 'old-p1-dxf'
    old_dir.mkdir()
    base_receipt = api.inspect_wire_pull_saved_export(original_path)
    api.save_wire_pull_saved_project_dxf(
        original_path, old_dir, expected_source_sha256=base_receipt.source_sha256,
    )
    old_files = _fingerprints(old_dir.glob('*.dxf'))
    assert len(old_files) == 4
    output = tmp_path / 'left-cover-dxf'
    output.mkdir()
    api.save_wire_pull_saved_project_dxf(left_path, output, expected_source_sha256=receipt.source_sha256)
    import ezdxf
    files = {p.stem: p for p in output.glob('*.dxf')}
    assert set(files) == set(receipt.part_keys)
    for path in files.values():
        doc = ezdxf.readfile(path)
        assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    assert _fingerprints(old_dir.glob('*.dxf')) == old_files


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk or X display')
def test_main_left_flat_cover_confirm_cancel_save_open_and_export_block(
        tmp_path, monkeypatch, caplog):
    import gui

    source = _source()
    project = write_project(tmp_path / 'main-left-source.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': source,
    })
    prior_bytes = project.read_bytes()
    old_dir = tmp_path / 'main-old-dxf'
    old_dir.mkdir()
    receipt = api.inspect_wire_pull_saved_export(project)
    api.save_wire_pull_saved_project_dxf(
        project, old_dir, expected_source_sha256=receipt.source_sha256,
    )
    old_files = _fingerprints(old_dir.glob('*.dxf'))
    output_dir = tmp_path / 'main-cover-dxf'
    output_dir.mkdir()
    root = tk.Tk()
    errors, messages, pickers = [], [], []
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **_kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **_kw: None)
    monkeypatch.setattr(filedialog, 'askdirectory',
                        lambda **_kw: pickers.append(True) or str(output_dir))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer, controller = host.fold_designer_app, host.project_controller

        def open_main(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(path))
            designer.project_file_menu.invoke(0)
            root.update()
            return designer._wire_pull_source_controls

        controls = open_main(project)
        if not designer.parameter_settings_window.winfo_viewable():
            designer.parameter_lock_button.invoke()
            root.update()
        assert controls.left_cover_button.winfo_viewable()
        assert not controls.left_cover_enabled.get()
        controls.left_cover_enabled.set(True)
        controls.left_cover_thickness.set('4')
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        assert controller.committed_snapshot() == source
        assert project.read_bytes() == prior_bytes
        assert set(designer.designer_workspace.available_parts) == LEFT_PARTS
        preview = controls._preview[2].geometry
        assert tuple(hi-lo for lo, hi in triangle_bounds(
            tuple(t for part in preview.parts for t in part.formed_world_triangles))) == (641,411,223)
        from phase6_final_scene_view import build_wire_pull_committed_view_request
        def view_dimensions():
            return build_wire_pull_committed_view_request(designer._phase6_committed_source_result,
                designer._phase6_committed_source_dimensions, None).finished_dimensions
        assert view_dimensions() == (641,411,223)
        assert controller.committed_snapshot()['wire_pull_standard']['spec']['width'] == 637
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert project.read_bytes() == prior_bytes
        assert controls._preview is None
        assert set(designer.designer_workspace.available_parts) == BASE_PARTS
        assert view_dimensions() == (637,411,223)

        controls.left_cover_enabled.set(True)
        controls.left_cover_thickness.set('0')
        controls.confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert '左蓋板厚' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_INVALID_DIMENSION' in caplog.text
        controls.left_cover_thickness.set('4')
        controls.preview_button.invoke()
        root.update()
        controls.confirm_button.invoke()
        root.update()
        installed = api.edit_wire_pull_left_flat_cover_source(
            source, enabled=True, cover_thickness_mm=4,
        )
        assert controller.committed_snapshot() == installed
        geometry = designer._phase6_committed_source_result.geometry
        assert set(designer.designer_workspace.available_parts) == LEFT_PARTS
        assert tuple(hi-lo for lo, hi in triangle_bounds(
            tuple(t for part in geometry.parts for t in part.formed_world_triangles))) == (641,411,223)
        designer.project_file_menu.invoke(1)
        root.update()
        assert read_project(project)['snapshot'] == installed

        saved_as = tmp_path / 'main-left-save-as.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_kw: str(saved_as))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_as)['snapshot'] == installed
        controls = open_main(saved_as)
        assert controller.committed_snapshot() == installed
        assert controls.left_cover_enabled.get()
        assert float(controls.left_cover_thickness.get()) == 4
        assert view_dimensions() == (641,411,223)
        assert designer._phase6_committed_source_dimensions[:3] == (637,411,223)
        assert 'W641.000' in controls.left_face_bounds.get()
        designer.output_export_button.invoke()
        root.update()
        assert pickers and (output_dir / 'left_flat_cover.dxf').is_file()
        assert _fingerprints(old_dir.glob('*.dxf')) == old_files

        controls.left_cover_enabled.set(False)
        controls.confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert set(designer.designer_workspace.available_parts) == BASE_PARTS
        withdrawn = tmp_path / 'main-left-withdrawn.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_kw: str(withdrawn))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(withdrawn)['snapshot'] == source
        controls = open_main(withdrawn)
        assert not controls.left_cover_enabled.get()
        assert view_dimensions() == (637,411,223)
        assert not errors, errors
        assert _fingerprints(old_dir.glob('*.dxf')) == old_files
        print('MAIN_LEFT_COVER_CANCEL_CONFIRM_SAVE_OPEN_EXPORT_BLOCK_WITHDRAW_PASS', flush=True)
    finally:
        root.destroy()


def _left_opening_source():
    source = _source()
    proposal, _ = api.restore_wire_pull_project_snapshot(source)
    proposal = api.set_wire_pull_left_opening(
        proposal, flat_bounds=(45.0, 270.0, 105.0, 320.0),
    )
    return api.build_wire_pull_project_snapshot(proposal.spec, proposal)


def test_engine_left_flat_cover_preserves_existing_opening_without_claiming_contact(tmp_path):
    from ae_engine.manufacturing_contracts import ManufacturingResolveRequest

    source = _left_opening_source()
    source_path = write_project(tmp_path / 'left-opening-source.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': source,
    })
    source_bytes = source_path.read_bytes()
    saved_source = read_project(source_path)['snapshot']
    proposal, _ = api.restore_wire_pull_project_snapshot(saved_source)
    assert api.wire_pull_left_opening_bounds(proposal) == (45.0, 270.0, 105.0, 320.0)
    assert saved_source['wire_pull_standard']['manual'] == source['wire_pull_standard']['manual']

    receipt = api.inspect_wire_pull_saved_export(source_path)
    assert receipt.manufacturing_blocker is None
    old_dir = tmp_path / 'prior-lawful-four-dxfs'
    old_dir.mkdir()
    api.save_wire_pull_saved_project_dxf(
        source_path, old_dir, expected_source_sha256=receipt.source_sha256,
    )
    old_files = _fingerprints(old_dir.glob('*.dxf'))
    assert len(old_files) == 4

    bare_result = api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=saved_source),
    )
    assert bare_result.geometry is not None

    installed = api.edit_wire_pull_left_flat_cover_source(
        saved_source, enabled=True, cover_thickness_mm=4,
    )
    assert installed['wire_pull_standard']['manual'] == saved_source['wire_pull_standard']['manual']
    result = api.resolve_wire_pull_left_flat_cover_check(saved_source, cover_thickness_mm=4)
    geometry = result.geometry
    assert result.diagnostics.warnings == (
        'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED', 'WIRE_PULL_LEFT_FLAT_COVER_CHECK_ONLY',
    )
    assert geometry.part('box_body').formed_world_triangles == (
        bare_result.geometry.part('box_body').formed_world_triangles
    )
    assert geometry.part('box_body').render_data.scene.primitives == (
        bare_result.geometry.part('box_body').render_data.scene.primitives
    )
    for key in ('head', 'tail', 'lid'):
        assert geometry.part(key).formed_world_triangles == (
            bare_result.geometry.part(key).formed_world_triangles
        )

    bounds = triangle_bounds(tuple(
        tri for part in geometry.parts for tri in part.formed_world_triangles
    ))
    assert tuple(high - low for low, high in bounds) == (641, 411, 223)
    assert bounds[0] == pytest.approx((-322.5, 318.5))
    assert api.wire_pull_selectable_face_ids(geometry) == api.wire_pull_selectable_face_ids(
        bare_result.geometry,
    )
    assert api.pick_wire_pull_selectable_face(
        geometry, (-330, 0, 0), (1, 0, 0),
    ) == ('box_body', 'left')

    plane = -318.5
    def skin(part, sign):
        triangles = []
        for tri in part.formed_world_triangles:
            if all(abs(point[0] - plane) < 1e-6 for point in tri):
                a, b, c = tri
                normal_x = ((b[1]-a[1])*(c[2]-a[2])
                            - (b[2]-a[2])*(c[1]-a[1]))
                if normal_x * sign > 0:
                    triangles.append(Polygon([(point[1], point[2]) for point in tri]))
        return unary_union(triangles)

    body_skin = skin(geometry.part('box_body'), -1)
    cover_inner_skin = skin(geometry.part('left_flat_cover'), 1)
    face = next(face for face in bare_result.geometry.part('box_body').mounting_faces
                if face.face_id == 'left')
    opening_bounds = (45.0, 270.0, 105.0, 320.0)
    opening_points = []
    for u, v in ((45.0, 270.0), (105.0, 270.0),
                 (105.0, 320.0), (45.0, 320.0)):
        opening_points.append(tuple(
            face.world_origin[i] + face.u_direction[i] * (u-face.flat_bounds[0])
            + face.v_direction[i] * (v-face.flat_bounds[1]) for i in range(3)
        ))
    opening_world = Polygon([(point[1], point[2]) for point in opening_points])
    expected_gap = cover_inner_skin.intersection(opening_world)
    actual_gap = cover_inner_skin.difference(body_skin)
    assert expected_gap.area == pytest.approx(3000.0)
    assert actual_gap.symmetric_difference(expected_gap).area < 1e-6
    contact = body_skin.intersection(cover_inner_skin)
    assert contact.is_valid and contact.area > 0
    assert contact.area == pytest.approx(cover_inner_skin.area - expected_gap.area)
    print('LEFT_OPENING_CONTACT_PROOF', 'contact_mm2', contact.area,
          'cover_inner_mm2', cover_inner_skin.area, 'saved_opening_gap_mm2', expected_gap.area,
          'bounds_mm', tuple(high-low for low, high in bounds), flush=True)
    print('LAWFUL_OPENING_FOUR_DXF_SHA_MTIME', old_files, flush=True)

    installed_path = write_project(tmp_path / 'left-opening-plus-cover.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': installed,
    })
    assert read_project(installed_path)['snapshot'] == installed
    opening_receipt = api.inspect_wire_pull_saved_export(source_path)
    assert opening_receipt.manufacturing_blocker is None
    installed_receipt = api.inspect_wire_pull_saved_export(installed_path)
    assert installed_receipt.manufacturing_blocker is None
    output = tmp_path / 'left-cover-output'
    output.mkdir()
    api.save_wire_pull_saved_project_dxf(
        installed_path, output, expected_source_sha256=installed_receipt.source_sha256,
    )
    import ezdxf
    files = {p.stem: p for p in output.glob('*.dxf')}
    assert set(files) == set(installed_receipt.part_keys)
    assert 'left_flat_cover' in files
    for path in files.values():
        doc = ezdxf.readfile(path)
        assert doc.header['$INSUNITS'] == 4
        assert not doc.audit().errors
    assert _fingerprints(old_dir.glob('*.dxf')) == old_files
    assert source_path.read_bytes() == source_bytes
    installed_snapshot = read_project(installed_path)['snapshot']
    reopened, renders = api.restore_wire_pull_project_snapshot(installed_snapshot)
    assert api.project_wire_pull_opening_controls(installed_snapshot)[1][2] == opening_bounds
    assert tuple(key for key, _ in renders) == (
        'box_body', 'head', 'tail', 'lid', 'left_flat_cover',
    )


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk or X display')
def test_main_left_flat_cover_with_existing_opening_round_trips_and_stays_blocked(
        tmp_path, monkeypatch):
    import gui

    source = _left_opening_source()
    project = write_project(tmp_path / 'main-left-opening-source.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': source,
    })
    source_bytes = project.read_bytes()
    baseline = api.inspect_wire_pull_saved_export(project)
    assert baseline.manufacturing_blocker is None
    old_dir = tmp_path / 'main-old-four-dxfs'
    old_dir.mkdir()
    api.save_wire_pull_saved_project_dxf(
        project, old_dir, expected_source_sha256=baseline.source_sha256,
    )
    old_files = _fingerprints(old_dir.glob('*.dxf'))
    assert len(old_files) == 4
    print('MAIN_LAWFUL_OPENING_DXF_SHA_MTIME', old_files, flush=True)

    output_dir = tmp_path / 'main-cover-dxf'
    output_dir.mkdir()
    root = tk.Tk()
    errors, messages, pickers = [], [], []
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **_kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **_kw: None)
    monkeypatch.setattr(filedialog, 'askdirectory',
                        lambda **_kw: pickers.append(True) or str(output_dir))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer, controller = host.fold_designer_app, host.project_controller

        def open_main(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(path))
            designer.project_file_menu.invoke(0)
            root.update()
            return designer._wire_pull_source_controls

        controls = open_main(project)
        assert controller.committed_snapshot() == source
        if not designer.parameter_settings_window.winfo_viewable():
            designer.parameter_lock_button.invoke()
            root.update()
        assert controls.left_cover_button.winfo_viewable()
        controls.left_cover_enabled.set(True)
        controls.left_cover_thickness.set('4')
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        assert controller.committed_snapshot() == source
        assert project.read_bytes() == source_bytes
        assert set(designer.designer_workspace.available_parts) == LEFT_PARTS
        preview_geometry = controls._preview[2].geometry
        preview_bounds = triangle_bounds(tuple(
            tri for part in preview_geometry.parts for tri in part.formed_world_triangles
        ))
        assert tuple(high-low for low, high in preview_bounds) == (641, 411, 223)
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert project.read_bytes() == source_bytes
        assert controls._preview is None
        assert set(designer.designer_workspace.available_parts) == BASE_PARTS

        controls.left_cover_enabled.set(True)
        controls.left_cover_thickness.set('4')
        controls.preview_button.invoke()
        root.update()
        changed_proposal, _ = api.restore_wire_pull_project_snapshot(source)
        changed_proposal = api.set_wire_pull_left_opening(
            changed_proposal, flat_bounds=(50.0, 270.0, 110.0, 320.0),
        )
        changed_source = api.build_wire_pull_project_snapshot(
            changed_proposal.spec, changed_proposal,
        )
        controller.confirm_designer(changed_source)
        assert not controls.confirm_button.invoke()
        root.update()
        assert controls.status.get() == "目前視窗的專案來源已變更，請重新開啟專案後再預覽。"
        assert controller.committed_snapshot() == changed_source
        assert project.read_bytes() == source_bytes

        controls = open_main(project)
        assert controller.committed_snapshot() == source
        controls.left_cover_enabled.set(True)
        controls.left_cover_thickness.set('4')
        assert controls.preview_button.invoke(), controls.status.get()
        root.update()
        assert controller.committed_snapshot() == source
        assert project.read_bytes() == source_bytes
        assert controls.confirm_button.invoke(), controls.status.get()
        root.update()
        installed = api.edit_wire_pull_left_flat_cover_source(
            source, enabled=True, cover_thickness_mm=4,
        )
        assert controller.committed_snapshot() == installed
        assert installed['wire_pull_standard']['manual'] == source['wire_pull_standard']['manual']
        assert set(designer.designer_workspace.available_parts) == LEFT_PARTS
        geometry = designer._phase6_committed_source_result.geometry
        assert tuple(high-low for low, high in triangle_bounds(tuple(
            tri for part in geometry.parts for tri in part.formed_world_triangles
        ))) == (641, 411, 223)

        designer.project_file_menu.invoke(1)
        root.update()
        assert read_project(project)['snapshot'] == installed
        saved_as = tmp_path / 'main-left-opening-cover-save-as.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_kw: str(saved_as))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_as)['snapshot'] == installed
        controls = open_main(saved_as)
        assert controller.committed_snapshot() == installed
        assert controls.left_cover_enabled.get()
        assert float(controls.left_cover_thickness.get()) == 4
        assert api.project_wire_pull_opening_controls(installed)[1][2] == (
            45.0, 270.0, 105.0, 320.0,
        )

        designer.output_export_button.invoke()
        root.update()
        assert pickers and (output_dir / 'left_flat_cover.dxf').is_file()
        assert _fingerprints(old_dir.glob('*.dxf')) == old_files
        print('MAIN_INSTALLED_COVER_EXPORT', str(output_dir),
              'OLD_DXF_SNAPSHOT_UNCHANGED', old_files, flush=True)

        controls.left_cover_enabled.set(False)
        assert controls.confirm_button.invoke(), controls.status.get()
        root.update()
        assert controller.committed_snapshot() == source
        withdrawn = tmp_path / 'main-left-opening-cover-withdrawn.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_kw: str(withdrawn))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(withdrawn)['snapshot'] == source
        controls = open_main(withdrawn)
        assert controller.committed_snapshot() == source
        assert not controls.left_cover_enabled.get()
        assert api.project_wire_pull_opening_controls(
            read_project(withdrawn)['snapshot'],
        )[1][2] == (45.0, 270.0, 105.0, 320.0)
        assert not errors, errors
        assert _fingerprints(old_dir.glob('*.dxf')) == old_files
        print('MAIN_LEFT_COVER_WITH_EXISTING_OPENING_SAVE_OPEN_WITHDRAW_EXPORT_BLOCK_STALE_PASS',
              flush=True)
    finally:
        root.destroy()


def test_saved_cover_rejects_drift_wrong_joint_and_foreign_part_before_staging(tmp_path, monkeypatch):
    from ae_engine.cabinet_types import wire_pull_saved_export as saved_export
    from ae_engine import manufacturing_export

    source = _source()
    installed = api.edit_wire_pull_left_flat_cover_source(source, enabled=True, cover_thickness_mm=4)
    source_path = write_project(tmp_path / 'cover.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': installed})
    old_dir = tmp_path / 'old'
    old_dir.mkdir()
    bare_path = write_project(tmp_path / 'bare.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source})
    bare_receipt = api.inspect_wire_pull_saved_export(bare_path)
    api.save_wire_pull_saved_project_dxf(bare_path, old_dir, expected_source_sha256=bare_receipt.source_sha256)
    old_files = tuple(old_dir.glob('*.dxf'))
    assert old_files
    before = _fingerprints(old_files)
    receipt = api.inspect_wire_pull_saved_export(source_path)
    assert receipt.manufacturing_blocker is None
    original_read = saved_export._read
    real = original_read(source_path)
    stage_calls = []
    monkeypatch.setattr(manufacturing_export, '_save_resolved_rows_atomic',
                        lambda *a, **k: stage_calls.append(True))
    with pytest.raises(ValueError, match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_dxf(source_path, old_dir, expected_source_sha256='0'*64, overwrite=True)
    assert not stage_calls and _fingerprints(old_files) == before
    source_bytes = source_path.read_bytes()
    source_path.write_bytes(source_bytes + b' ')
    try:
        with pytest.raises(ValueError, match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
            api.save_wire_pull_saved_project_dxf(source_path, old_dir,
                expected_source_sha256=receipt.source_sha256, overwrite=True)
        assert not stage_calls and _fingerprints(old_files) == before
    finally:
        source_path.write_bytes(source_bytes)

    digest, proposal, renders, snapshot, physical, fixed = real
    joint = physical.joints[-1]
    bad_joint = dc_replace(joint, target_region='right')
    graph = dc_replace(physical.joint_graph, joints=(*physical.joints[:-1], bad_joint))
    foreign = dc_replace(physical.parts[-1], part_key='foreign_attachment')
    for bad in (dc_replace(physical, joint_graph=graph),
                dc_replace(physical, parts=(*physical.parts, foreign))):
        monkeypatch.setattr(saved_export, '_read', lambda *a, **k: (digest, proposal, renders, snapshot, bad, fixed))
        with pytest.raises(ValueError, match='WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED'):
            api.save_wire_pull_saved_project_dxf(source_path, old_dir,
                expected_source_sha256=receipt.source_sha256, overwrite=True)
        assert not stage_calls and _fingerprints(old_files) == before


@pytest.mark.parametrize('with_opening', (False, True))
def test_saved_v4_diagnostics_share_formal_qualification(tmp_path, monkeypatch, with_opening):
    from ae_engine.cabinet_types import wire_pull_saved_export
    source = _left_opening_source() if with_opening else _source()
    installed = api.edit_wire_pull_left_flat_cover_source(source, enabled=True, cover_thickness_mm=4)
    path = write_project(tmp_path / 'confirmed.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': installed})
    snapshot = read_project(path)['snapshot']
    receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=snapshot)
    assert receipt.manufacturing_blocker is None
    request = api.ManufacturingResolveRequest(input_snapshot=snapshot)
    result = api.resolve_manufacturing_request(request)
    assert 'WIRE_PULL_LEFT_FLAT_COVER_CHECK_ONLY' not in result.diagnostics.warnings
    assert 'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED' not in result.diagnostics.warnings
    assert 'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED' not in result.diagnostics.warnings
    detached = api.resolve_wire_pull_left_flat_cover_check(source, cover_thickness_mm=4)
    assert 'WIRE_PULL_LEFT_FLAT_COVER_CHECK_ONLY' in detached.diagnostics.warnings
    assert 'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED' in detached.diagnostics.warnings
    def reject(*args, **kwargs):
        raise ValueError('TEST_UNVERIFIED_ATTACHMENT')
    monkeypatch.setattr(wire_pull_saved_export, '_validate_saved_rows', reject)
    denied = api.resolve_manufacturing_request(request)
    assert 'TEST_UNVERIFIED_ATTACHMENT' in denied.diagnostics.warnings
    assert 'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED' in denied.diagnostics.warnings
    assert 'WIRE_PULL_LEFT_FLAT_COVER_CHECK_ONLY' in denied.diagnostics.warnings
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker == 'TEST_UNVERIFIED_ATTACHMENT'


@pytest.mark.parametrize("case", ("right", "opposed", "rear"))
def test_plain_cover_display_reads_actual_resolved_envelope(case):
    """Same public display projection for other installed planar overlays."""
    from phase6_final_scene_view import build_wire_pull_committed_view_request
    source = _source()
    if case == "right":
        installed = api.edit_wire_pull_right_flat_cover_source(source, enabled=True, cover_thickness_mm=3.)
        expected = (640., 411., 223.)
    elif case == "opposed":
        left = api.edit_wire_pull_left_flat_cover_source(source, enabled=True, cover_thickness_mm=4.)
        installed = api.edit_wire_pull_right_flat_cover_source(left, enabled=True, cover_thickness_mm=3.)
        expected = (644., 411., 223.)
    else:
        spec = WirePullBoxSpec(637., 411., 223., 4., model_name="拉線箱")
        opening = api.propose_wire_pull_holes_with_rear_opening(spec, flat_bounds=(400.,150.,500.,210.))
        opened = api.build_wire_pull_project_snapshot(spec, opening)
        installed = api.edit_wire_pull_rear_flat_cover_source(opened, enabled=True, cover_thickness_mm=2.)
        expected = (637., 411., 223.)
    result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=installed))
    world = triangle_bounds(tuple(t for part in result.geometry.parts for t in part.formed_world_triangles))
    measured = tuple(high-low for low,high in world)
    assert measured == expected
    assert api.project_wire_pull_plain_overlay_view_dimensions(result.geometry) == measured
    assert build_wire_pull_committed_view_request(result, (637.,411.,223.,4.), None).finished_dimensions == measured
    assert installed['wire_pull_standard']['spec']['width'] == 637.
