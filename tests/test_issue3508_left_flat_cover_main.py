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
    assert receipt.manufacturing_blocker == BLOCKER
    old_dir = tmp_path / 'old-p1-dxf'
    old_dir.mkdir()
    base_receipt = api.inspect_wire_pull_saved_export(original_path)
    api.save_wire_pull_saved_project_dxf(
        original_path, old_dir, expected_source_sha256=base_receipt.source_sha256,
    )
    old_files = _fingerprints(old_dir.glob('*.dxf'))
    assert len(old_files) == 4
    with pytest.raises(ValueError, match=BLOCKER):
        api.save_wire_pull_saved_project_dxf(
            left_path, old_dir, expected_source_sha256=receipt.source_sha256, overwrite=True,
        )
    assert _fingerprints(old_dir.glob('*.dxf')) == old_files


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk or X display')
def test_main_left_flat_cover_confirm_cancel_save_open_and_export_block(
        tmp_path, monkeypatch):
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
    root = tk.Tk()
    errors, messages, pickers = [], [], []
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **_kw: messages.append(args))
    monkeypatch.setattr(filedialog, 'askdirectory',
                        lambda **_kw: pickers.append(True) or str(old_dir))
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
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert project.read_bytes() == prior_bytes
        assert controls._preview is None
        assert set(designer.designer_workspace.available_parts) == BASE_PARTS

        controls.left_cover_enabled.set(True)
        controls.left_cover_thickness.set('0')
        controls.confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert 'WIRE_PULL_INVALID_DIMENSION' in controls.status.get()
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
        designer.output_export_button.invoke()
        root.update()
        assert messages and BLOCKER in messages[-1][1]
        assert not pickers and _fingerprints(old_dir.glob('*.dxf')) == old_files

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
        assert not errors, errors
        assert _fingerprints(old_dir.glob('*.dxf')) == old_files
        print('MAIN_LEFT_COVER_CANCEL_CONFIRM_SAVE_OPEN_EXPORT_BLOCK_WITHDRAW_PASS', flush=True)
    finally:
        root.destroy()
