"""Real Main assembly transactions for head/tail flat-cover CHECK sources."""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from mpl_toolkits.mplot3d import proj3d
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_wire_pull_front_face_selection import _click_face


def _save_assembly_evidence(designer, path):
    import numpy as np
    from PIL import Image, ImageGrab

    if os.name == "nt":
        # Save pixels from the actual Tk canvas, not the user's desktop.
        canvas = designer.final_scene_view.renderer.canvas
        canvas.draw()
        Image.fromarray(np.asarray(canvas.buffer_rgba())).save(path)
    else:
        ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(path)


def _fingerprints(folder):
    return {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in folder.iterdir() if p.is_file()}


def _assembly_dimension_title(designer):
    rows = [artist.get_text() for artist in designer.final_scene_view.renderer.ax3d.texts]
    rows = [row for row in rows if row.startswith("組合體 3D：")]
    assert len(rows) == 1, rows
    return rows[0]


def _click_cover_outer_skin(root, controls, side):
    """Click a real Engine cover-mesh triangle on its outward skin."""
    part = controls._geometry.part(side + '_flat_cover')
    sign = 1.0 if side == 'head' else -1.0
    points = tuple(point for triangle in part.formed_world_triangles for point in triangle)
    outer_plane = max(sign * point[1] for point in points)
    candidates = []
    for triangle in part.formed_world_triangles:
        if not all(abs(sign * point[1] - outer_plane) <= 1e-6 for point in triangle):
            continue
        a, b, c = triangle
        ab = tuple(b[i] - a[i] for i in range(3))
        ac = tuple(c[i] - a[i] for i in range(3))
        normal = (ab[1]*ac[2]-ab[2]*ac[1], ab[2]*ac[0]-ab[0]*ac[2], ab[0]*ac[1]-ab[1]*ac[0])
        outward = sign * normal[1]
        if outward > 1e-9:
            candidates.append((outward, triangle))
    assert candidates, f'no outward cover skin triangles for {side}'
    _area_proxy, triangle = max(candidates, key=lambda row: row[0])
    point = tuple(sum(vertex[i] for vertex in triangle) / 3 for i in range(3))
    axis = controls.axis
    canvas = axis.figure.canvas
    x, y, _ = proj3d.proj_transform(*point, axis.get_proj())
    x, y = axis.transData.transform((x, y))
    widget = canvas.get_tk_widget()
    x, y = round(x), widget.winfo_height() - round(y)
    widget.event_generate('<ButtonPress-1>', x=x, y=y)
    widget.event_generate('<ButtonRelease-1>', x=x, y=y)
    root.update()


@pytest.mark.requires_tk_display
def test_main_assembly_head_tail_cover_preview_cancel_and_stale_source(tmp_path, monkeypatch, caplog):
    import gui

    spec = WirePullBoxSpec(637, 411, 223, 3)
    cases = []
    for side, opened in (("head", False), ("head", True),
                         ("tail", False), ("tail", True)):
        proposal = api.propose_wire_pull_holes(spec)
        if opened:
            edit = (api.set_wire_pull_head_opening if side == "head"
                    else api.set_wire_pull_tail_opening)
            proposal = edit(proposal, flat_bounds=(90., 70., 150., 110.))
        snapshot = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
        path = write_project(tmp_path / f"{side}-{'open' if opened else 'plain'}.p6fold", {
            "schema": PROJECT_SCHEMA, "snapshot": snapshot,
        })
        cases.append((side, opened, snapshot, path, path.read_bytes()))

    old_dxf = tmp_path / "existing-dxf"
    old_dxf.mkdir()
    receipt = api.inspect_wire_pull_saved_export(cases[0][3])
    assert receipt.manufacturing_blocker is None
    api.save_wire_pull_saved_project_dxf(
        cases[0][3], old_dxf, expected_source_sha256=receipt.source_sha256,
    )
    old_dxfs = _fingerprints(old_dxf)
    assert len(old_dxfs) == 4
    screenshot_saved = False

    root = tk.Tk()
    root.geometry("1600x1000+0+0")
    errors = []
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **k: True)
    active_path = [cases[0][3]]
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(active_path[0]))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke()
        root.update()
        assert controls._assembly_face_mode.get() == "cover"
        panel = designer._phase6_assembly_panel_owner
        assert designer._phase6_3d_display_mode == "assembly"

        for case_index, (side, opened, snapshot, path, original_bytes) in enumerate(cases):
            if case_index:
                prior_epoch = controls.controller.project_load_epoch
                active_path[0] = path
                designer.project_file_menu.invoke(0)
                root.update()
                assert controls.controller.project_load_epoch > prior_epoch
                controls.assembly_cover_mode_button.invoke()
                root.update()
            assert controls.controller.committed_snapshot() == snapshot
            assert controls.controller.project_path == str(path)
            loaded_result = designer._phase6_committed_source_result
            epoch = controls.controller.project_load_epoch

            # Use the real Assembly visibility controls so the clicked physical
            # end face is the frontmost visible mesh, then restore them after.
            visibility = {key: var.get() for key, var in panel.visible_vars.items()}
            for key, variable in panel.visible_vars.items():
                wanted = key == side
                if bool(variable.get()) != wanted and key in panel.checkbuttons:
                    panel.checkbuttons[key].invoke()
                    root.update()
            assert panel.visible_vars[side].get()

            geometry = controls._geometry
            face = next(face for face in geometry.part(side).mounting_faces
                        if face.face_id == "outer")
            controls.axis.view_init(
                elev=65 if side == "head" else -65, azim=35, vertical_axis="y",
            )
            controls.axis.figure.canvas.draw()
            _click_face(root, controls, face)
            assert controls._mesh_selected_face == (side, "outer")
            opening_enabled = (controls.head_opening_enabled if side == "head"
                               else controls.tail_opening_enabled)
            assert bool(opening_enabled.get()) is opened

            caplog.clear()
            controls.assembly_cover_preview_button.invoke()
            root.update()
            status = controls.status.get()
            assert "封頭／封尾" in status and "未確認" in status and "未授權正式出圖" in status
            assert "WIRE_PULL_" not in status and "WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY" in caplog.text
            preview_title = _assembly_dimension_title(designer)
            assert "預覽包外（未確認）" in preview_title
            assert "637 × 414 × 223 mm" in preview_title
            pending = controls._head_tail_check_pending
            assert pending is not None
            check = pending["check"]
            cover_key = f"{side}_flat_cover"
            assert check.identity == (side, "outer")
            assert controls._preview is None
            assert controls.controller.committed_snapshot() == snapshot
            assert controls.controller.project_load_epoch == epoch
            assert designer._phase6_committed_source_result is loaded_result
            assert tuple(part.part_key for part in loaded_result.geometry.parts) == (
                "box_body", "head", "tail", "lid",
            )
            cover = check.geometry.part(cover_key)
            assert {primitive.layer for primitive in cover.render_data.scene.primitives} == {"CHECK"}
            assert cover.render_data.material in designer.final_scene_view.last_cutting_material
            rendered_mesh = designer.final_scene_view.last_cutting_mesh
            assert all(triangle in rendered_mesh for triangle in cover.formed_world_triangles)
            artists = {key for artist, key in designer.final_scene_view._hole_pick_artists
                       if artist.get_visible()}
            assert cover_key in artists
            assert ("tail_flat_cover" if side == "head" else "head_flat_cover") not in artists
            assert designer._phase6_3d_display_mode == "assembly"
            if side == "head" and not screenshot_saved:
                evidence = Path(os.environ.get("WHD_ASSEMBLY_EVIDENCE", str(tmp_path)))
                evidence.mkdir(parents=True, exist_ok=True)
                _save_assembly_evidence(designer, evidence / "main-head-flat-cover-check.png")
                screenshot_saved = True
            assert not controls.assembly_cover_confirm_button.instate(("disabled",))
            assert controls.controller.committed_snapshot() == snapshot

            controls.assembly_cover_cancel_button.invoke()
            root.update()
            assert controls._head_tail_check_pending is None
            restored_title = _assembly_dimension_title(designer)
            assert "637 × 411 × 223 mm" in restored_title
            assert "預覽包外（未確認）" not in restored_title
            assert controls.controller.committed_snapshot() == snapshot
            assert designer._phase6_committed_source_result is loaded_result
            visible_after_cancel = {
                artist_key for artist, artist_key in designer.final_scene_view._hole_pick_artists
                if artist.get_visible()
            }
            assert not {"head_flat_cover", "tail_flat_cover"} & visible_after_cancel
            assert path.read_bytes() == original_bytes
            assert _fingerprints(old_dxf) == old_dxfs

            for key, variable in panel.visible_vars.items():
                wanted = visibility[key]
                if bool(variable.get()) != wanted and key in panel.checkbuttons:
                    panel.checkbuttons[key].invoke()
                    root.update()
            assert all(bool(panel.visible_vars[key].get()) == bool(value)
                       for key, value in visibility.items())

        # A byte revision after Preview makes the detached view stale. It is
        # discarded before another API replay can display that older source.
        side, _opened, snapshot, path, _original_bytes = cases[0]
        active_path[0] = path
        designer.project_file_menu.invoke(0)
        root.update()
        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        for key, variable in panel.visible_vars.items():
            wanted = key == side
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()
        face = next(face for face in controls._geometry.part(side).mounting_faces
                    if face.face_id == "outer")
        controls.axis.view_init(elev=65, azim=35, vertical_axis="y")
        controls.axis.figure.canvas.draw()
        _click_face(root, controls, face)
        controls.assembly_cover_preview_button.invoke()
        root.update()
        assert controls._head_tail_check_pending is not None
        path.write_bytes(path.read_bytes() + b" ")
        changed_bytes = path.read_bytes()
        # The preview button is disabled while a pending transaction owns the
        # actions. Confirm must recheck and discard the stale transaction.
        caplog.clear()
        controls.assembly_cover_confirm_button.invoke()
        root.update()
        assert controls._head_tail_check_pending is None
        assert "來源已變更" in controls.status.get() and "重新" in controls.status.get()
        assert "WIRE_PULL_" not in controls.status.get() and "WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED" in caplog.text
        assert path.read_bytes() == changed_bytes
        assert controls.controller.committed_snapshot() == snapshot
        assert _fingerprints(old_dxf) == old_dxfs

        # Loading a different saved project while CHECK is still displayed
        # advances the epoch and replaces that view with the new source.
        fresh_tail = cases[2][3]
        prior_epoch = controls.controller.project_load_epoch
        active_path[0] = fresh_tail
        designer.project_file_menu.invoke(0)
        root.update()
        assert controls.controller.project_load_epoch > prior_epoch
        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        for key, variable in panel.visible_vars.items():
            wanted = key == "tail"
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()
        face = next(face for face in controls._geometry.part("tail").mounting_faces
                    if face.face_id == "outer")
        controls.axis.view_init(elev=-65, azim=35, vertical_axis="y")
        controls.axis.figure.canvas.draw()
        _click_face(root, controls, face)
        controls.assembly_cover_preview_button.invoke()
        root.update()
        assert controls._head_tail_check_pending is not None

        prior_epoch = controls.controller.project_load_epoch
        active_path[0] = cases[3][3]
        designer.project_file_menu.invoke(0)
        root.update()
        assert controls.controller.project_load_epoch > prior_epoch
        assert controls._head_tail_check_pending is None
        visible = {key for artist, key in designer.final_scene_view._hole_pick_artists
                   if artist.get_visible()}
        assert "head_flat_cover" not in visible and "tail_flat_cover" not in visible
        assert controls.controller.committed_snapshot() == cases[3][2]
        assert _fingerprints(old_dxf) == old_dxfs
        assert not errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_main_confirm_save_open_withdraw_head_tail_flat_cover_check(tmp_path, monkeypatch):
    import gui
    from gui_modules.application.wire_pull_window import open_wire_pull_window

    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400., 260.),
                         source_type='MANUAL_TEST')
    marking = replace(hole, layer='MARKING', diameter=2., offset=Vec2(460., 280.))
    proposal = api.propose_wire_pull_holes(spec, manual=(('box_body', (hole, marking)),))
    bases = {}
    for side in ('head', 'tail'):
        edit_opening = (api.set_wire_pull_head_opening if side == 'head'
                        else api.set_wire_pull_tail_opening)
        opened = edit_opening(proposal, flat_bounds=(90., 70., 150., 110.))
        snapshot = api.build_wire_pull_project_snapshot(opened.spec, opened)
        path = write_project(tmp_path / f'{side}-source.p6fold', {
            'schema': PROJECT_SCHEMA, 'snapshot': snapshot,
        })
        bases[side] = (snapshot, path, path.read_bytes())

    old_dxf = tmp_path / 'old-p1-dxf'
    old_dxf.mkdir()
    old_receipt = api.inspect_wire_pull_saved_export(bases['head'][1])
    assert old_receipt.manufacturing_blocker is None
    api.save_wire_pull_saved_project_dxf(
        bases['head'][1], old_dxf, expected_source_sha256=old_receipt.source_sha256,
    )
    old_dxfs = _fingerprints(old_dxf)
    assert len(old_dxfs) == 4

    root = tk.Tk()
    root.geometry('1600x1000+0+0')
    errors = []
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **k: True)
    monkeypatch.setattr(messagebox, 'askokcancel', lambda *a, **k: True)
    active_path = [bases['head'][1]]
    active_save = [None]
    picker_calls = []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(active_path[0]))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_kw: str(active_save[0]))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_kw: picker_calls.append(True) or str(tmp_path / 'unexpected-export'))
    evidence = Path(os.environ.get('WHD_ASSEMBLY_EVIDENCE', str(tmp_path)))
    evidence.mkdir(parents=True, exist_ok=True)
    screenshot_saved = False
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app

        for side in ('head', 'tail'):
            base, source_path, original_bytes = bases[side]
            prior_epoch = host.project_controller.project_load_epoch
            active_path[0] = source_path
            designer.project_file_menu.invoke(0)
            root.update()
            assert host.project_controller.project_load_epoch > prior_epoch
            controls = designer._wire_pull_source_controls
            controls.assembly_cover_mode_button.invoke()
            root.update()
            panel = designer._phase6_assembly_panel_owner
            assert designer._phase6_3d_display_mode == 'assembly'
            assert host.project_controller.committed_snapshot() == base

            def isolate_visible(part_key):
                for key, variable in panel.visible_vars.items():
                    wanted = key == part_key
                    if bool(variable.get()) != wanted and key in panel.checkbuttons:
                        panel.checkbuttons[key].invoke()
                        root.update()

            def click_current_cover_face(part_key, face_id='outer'):
                geometry = controls._geometry
                side = (part_key.removesuffix('_flat_cover')
                        if part_key.endswith('_flat_cover') else part_key)
                if part_key in ('head_flat_cover', 'tail_flat_cover'):
                    controls.axis.view_init(
                        elev=65 if side == 'head' else -65, azim=35, vertical_axis='y',
                    )
                    controls.axis.figure.canvas.draw()
                    _click_cover_outer_skin(root, controls, side)
                    return None
                face = next(face for face in geometry.part(part_key).mounting_faces
                            if face.face_id == face_id)
                controls.axis.view_init(
                    elev=65 if side == 'head' else -65, azim=35, vertical_axis='y',
                )
                controls.axis.figure.canvas.draw()
                _click_face(root, controls, face)
                return face

            isolate_visible(side)
            click_current_cover_face(side)
            assert controls._mesh_selected_face == (side, 'outer')
            opening_enabled = (controls.head_opening_enabled if side == 'head'
                               else controls.tail_opening_enabled)
            assert opening_enabled.get()

            # Cancel an install preview before confirming; neither the loaded
            # source bytes nor the established P1 DXF generation may change.
            controls.assembly_cover_preview_button.invoke()
            root.update()
            pending = controls._head_tail_check_pending
            assert pending is not None and pending['operation'] == 'install'
            assert controls.assembly_cover_confirm_button.instate(('!disabled',))
            preview_title = _assembly_dimension_title(designer)
            assert '預覽包外（未確認）' in preview_title
            assert '637 × 414 × 223 mm' in preview_title
            assert controls.controller.committed_snapshot() == base
            assert source_path.read_bytes() == original_bytes
            assert _fingerprints(old_dxf) == old_dxfs
            controls.assembly_cover_cancel_button.invoke()
            root.update()
            assert controls._head_tail_check_pending is None
            assert controls.controller.committed_snapshot() == base
            assert '637 × 411 × 223 mm' in _assembly_dimension_title(designer)

            # Click the same physical source face again, then commit only the
            # Engine Project transaction. Main remains on the same assembly.
            isolate_visible(side)
            click_current_cover_face(side)
            controls.assembly_cover_preview_button.invoke()
            root.update()
            install_pending = controls._head_tail_check_pending
            assert install_pending['operation'] == 'install'
            controls.assembly_cover_confirm_button.invoke()
            root.update()
            installed = controls.controller.committed_snapshot()
            assert installed['wire_pull_standard']['version'] == 16
            assert controls.controller.project_load_epoch == prior_epoch + 1
            assert controls.controller.project_path == str(source_path)
            assert controls.status.get().startswith('已確認封頭／封尾平板蓋 CHECK')
            assert designer._phase6_3d_display_mode == 'assembly'
            assert tuple(part.part_key for part in designer._phase6_committed_source_result.geometry.parts) == (
                'box_body', 'head', 'tail', 'lid', f'{side}_flat_cover',
            )
            assert '637 × 414 × 223 mm' in _assembly_dimension_title(designer)
            for part in api.resolve_manufacturing_request(
                    api.ManufacturingResolveRequest(input_snapshot=base)).geometry.parts:
                assert designer._phase6_committed_source_result.geometry.part(part.part_key).render_data == part.render_data
            assert api.project_wire_pull_opening_controls(installed)[1][3 if side == 'head' else 4] == (90., 70., 150., 110.)
            assert source_path.read_bytes() == original_bytes

            installed_path = tmp_path / f'{side}-installed.p6fold'
            active_save[0] = installed_path
            designer.project_file_menu.invoke(2)
            root.update()
            assert read_project(installed_path)['snapshot'] == installed
            saved_receipt = api.inspect_wire_pull_saved_export(installed_path, expected_snapshot=installed)
            assert saved_receipt.part_keys == ('box_body', 'head', 'tail', 'lid', f'{side}_flat_cover')
            assert saved_receipt.manufacturing_blocker == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY'
            assert len(saved_receipt.part_keys) == 5
            installed_saved_bytes = installed_path.read_bytes()
            assert source_path.read_bytes() == original_bytes
            assert _fingerprints(old_dxf) == old_dxfs

            active_path[0] = installed_path
            designer.project_file_menu.invoke(0)
            root.update()
            installed = host.project_controller.committed_snapshot()
            assert installed['wire_pull_standard']['version'] == 16
            assert host.project_controller.project_path == str(installed_path)
            assert '637 × 414 × 223 mm' in _assembly_dimension_title(designer)
            loaded_result = designer._phase6_committed_source_result
            assert len(loaded_result.geometry.parts) == 5
            assert 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY' in loaded_result.diagnostics.warnings
            assert f'WIRE_PULL_{side.upper()}_COVER_JOINT_UNVERIFIED' in loaded_result.diagnostics.warnings
            controls.assembly_cover_mode_button.invoke()
            root.update()

            if not screenshot_saved:
                _save_assembly_evidence(designer, evidence / 'main-head-tail-cover-v16-open.png')
                screenshot_saved = True

            # Use the real Main formal DXF window/button. A valid v16 saved
            # source remains a CHECK diagnosis and must stop before askdirectory.
            window = open_wire_pull_window(host, snapshot=installed, path=installed_path)
            window.export_button.invoke()
            root.update()
            assert not picker_calls
            assert window.status.get() == '封頭／封尾外貼蓋目前僅供檢視與來源重播，未授權正式 DXF 出圖。'
            assert _fingerprints(old_dxf) == old_dxfs
            window.window.destroy()
            root.update()

            # The physical 3D cover face maps back to its host identity, so the
            # same face control previews only this saved cover's withdrawal.
            isolate_visible(f'{side}_flat_cover')
            click_current_cover_face(f'{side}_flat_cover')
            assert controls._mesh_selected_face == (side, 'outer')
            assert controls.assembly_cover_preview_button['text'] == ('預覽撤除封頭蓋' if side == 'head'
                                                                       else '預覽撤除封尾蓋')
            controls.assembly_cover_preview_button.invoke()
            root.update()
            withdraw_pending = controls._head_tail_check_pending
            assert withdraw_pending is not None and withdraw_pending['operation'] == 'withdraw'
            withdrawal_title = _assembly_dimension_title(designer)
            assert '637 × 411 × 223 mm' in withdrawal_title
            assert host.project_controller.committed_snapshot() == installed
            assert installed_path.read_bytes() == installed_saved_bytes

            # Cancel is a view rollback; the installed source replays to 414.
            controls.assembly_cover_cancel_button.invoke()
            root.update()
            assert controls._head_tail_check_pending is None
            assert host.project_controller.committed_snapshot() == installed
            assert '637 × 414 × 223 mm' in _assembly_dimension_title(designer)
            assert _fingerprints(old_dxf) == old_dxfs

            isolate_visible(f'{side}_flat_cover')
            click_current_cover_face(f'{side}_flat_cover')
            controls.assembly_cover_preview_button.invoke()
            root.update()
            assert controls._head_tail_check_pending['operation'] == 'withdraw'
            controls.assembly_cover_confirm_button.invoke()
            root.update()
            withdrawn = host.project_controller.committed_snapshot()
            assert withdrawn == base
            assert host.project_controller.project_path == str(installed_path)
            assert '637 × 411 × 223 mm' in _assembly_dimension_title(designer)
            assert not any(part.part_key.endswith('_flat_cover')
                           for part in designer._phase6_committed_source_result.geometry.parts)
            assert source_path.read_bytes() == original_bytes
            assert _fingerprints(old_dxf) == old_dxfs

            withdrawn_path = tmp_path / f'{side}-withdrawn.p6fold'
            active_save[0] = withdrawn_path
            designer.project_file_menu.invoke(2)
            root.update()
            assert read_project(withdrawn_path)['snapshot'] == base
            assert api.inspect_wire_pull_saved_export(withdrawn_path, expected_snapshot=base).manufacturing_blocker is None
            active_path[0] = withdrawn_path
            designer.project_file_menu.invoke(0)
            root.update()
            assert host.project_controller.committed_snapshot() == base
            assert '637 × 411 × 223 mm' in _assembly_dimension_title(designer)
            assert source_path.read_bytes() == original_bytes
            assert _fingerprints(old_dxf) == old_dxfs

        assert not picker_calls
        assert not errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_main_head_tail_explicit_fastener_band_check_preview_cancel_drift_and_wrong_face(
        tmp_path, monkeypatch, caplog):
    """The assembly Main only presents the Engine's detached CHECK receipt."""
    import gui
    from tests.test_issue3508_head_tail_fastener_band_check import _saved_v16_cover

    cases = {}
    for side in ('head', 'tail'):
        installed, path, digest, _joint = _saved_v16_cover(
            tmp_path, side, opening=True,
        )
        cases[side] = (installed, path, digest, path.read_bytes(),
                       path.stat().st_mtime_ns)

    # Capture an existing, legal P1 output set so every Main preview/cancel
    # path can prove the old DXFs were neither replaced nor touched.
    p1 = api.build_wire_pull_project_snapshot(
        WirePullBoxSpec(637, 411, 223, 3),
        api.propose_wire_pull_holes(WirePullBoxSpec(637, 411, 223, 3)),
    )
    p1_path = write_project(tmp_path / 'old-p1.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': p1,
    })
    old_dxf = tmp_path / 'old-p1-dxf'
    old_dxf.mkdir()
    receipt = api.inspect_wire_pull_saved_export(p1_path)
    assert receipt.manufacturing_blocker is None
    api.save_wire_pull_saved_project_dxf(
        p1_path, old_dxf, expected_source_sha256=receipt.source_sha256,
    )
    old_dxfs = _fingerprints(old_dxf)
    assert len(old_dxfs) == 4

    errors = []
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **k: True)
    monkeypatch.setattr(messagebox, 'askokcancel', lambda *a, **k: True)
    active_path = [cases['head'][1]]
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(active_path[0]))
    evidence = Path(os.environ.get('WHD_FASTENER_BAND_EVIDENCE', str(tmp_path)))
    evidence.mkdir(parents=True, exist_ok=True)

    def isolate_visible(panel, side):
        for key, variable in panel.visible_vars.items():
            wanted = key in (side, side + '_flat_cover')
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()

    def click_cover(controls, side):
        controls.axis.view_init(
            elev=82 if side == 'head' else -82, azim=0, vertical_axis='y',
        )
        controls.axis.figure.canvas.draw()
        _click_cover_outer_skin(root, controls, side)

    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        screenshot_sides = set()
        for side in ('head', 'tail'):
            installed, path, _digest, original_bytes, original_mtime = cases[side]
            active_path[0] = path
            designer.project_file_menu.invoke(0)
            root.update()
            controls = designer._wire_pull_source_controls
            controls.assembly_cover_mode_button.invoke()
            root.update()
            panel = designer._phase6_assembly_panel_owner
            assert designer._phase6_3d_display_mode == 'assembly'
            assert host.project_controller.committed_snapshot() == installed
            isolate_visible(panel, side)
            click_cover(controls, side)
            assert controls._mesh_selected_face == (side, 'outer')
            assert controls._head_tail_fastener_band_frame.winfo_manager()
            assert controls.head_tail_fastener_band_id.get() == ''
            assert controls.head_tail_fastener_band_polygon.get() == ''
            assert controls.head_tail_fastener_band_centerline.get() == ''

            controls.head_tail_fastener_band_id.set(f'operator-{side}-band-A')
            controls.head_tail_fastener_band_polygon.set(
                '90,115;365,115;365,145;90,145',
            )
            controls.head_tail_fastener_band_centerline.set('100,130;355,130')
            before_result = designer._phase6_committed_source_result
            if side == 'head':
                controls.head_tail_fastener_band_polygon.set('bad,115;365,115;365,145;90,145')
                caplog.clear()
                controls.head_tail_fastener_band_preview_button.invoke()
                root.update()
                assert controls._head_tail_fastener_band_pending is None
                assert '座標不合法' in controls.status.get() and 'could not convert' not in controls.status.get()
                assert 'could not convert string to float' in caplog.text
                assert controls.controller.committed_snapshot() == installed
                assert (path.read_bytes(), path.stat().st_mtime_ns) == (original_bytes, original_mtime)
                assert _fingerprints(old_dxf) == old_dxfs
                controls.head_tail_fastener_band_polygon.set('90,115;365,115;365,145;90,145')
            caplog.clear()
            controls.head_tail_fastener_band_preview_button.invoke()
            root.update()

            pending = controls._head_tail_fastener_band_pending
            assert pending is not None
            check = pending['check']
            assert check.identity == (side, 'outer')
            assert check.source_sha256 == cases[side][2]
            assert check.warning_code == 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY'
            assert len(check.host_centers_world) == len(check.cover_centers_world) == 2
            assert all(primitive.layer == 'CHECK'
                       for scene in (check.host_scene, check.cover_scene)
                       for primitive in scene.primitives)
            assert controls._head_tail_fastener_host_canvas.find_all()
            assert controls._head_tail_fastener_cover_canvas.find_all()
            assert len(controls._head_tail_fastener_band_markers) == 2
            assert all(marker.get_visible()
                       for marker in controls._head_tail_fastener_band_markers)
            renderer = controls.axis.figure.canvas.get_renderer()
            marker_centers = [marker.get_window_extent(renderer).get_points().mean(axis=0)
                              for marker in controls._head_tail_fastener_band_markers]
            import numpy as np
            assert np.linalg.norm(marker_centers[0] - marker_centers[1]) > 6
            assert '固定帶僅供檢查' in controls.status.get()
            assert 'WIRE_PULL_' not in controls.status.get()
            assert 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY' in caplog.text
            assert controls.controller.committed_snapshot() == installed
            assert designer._phase6_committed_source_result is before_result
            assert path.read_bytes() == original_bytes
            assert path.stat().st_mtime_ns == original_mtime
            assert _fingerprints(old_dxf) == old_dxfs
            root.update()
            if side not in screenshot_sides:
                _save_assembly_evidence(
                    designer, evidence / f'main-{side}-fastener-band-check.png',
                )
                screenshot_sides.add(side)

            controls.head_tail_fastener_band_cancel_button.invoke()
            root.update()
            assert controls._head_tail_fastener_band_pending is None
            assert controls._head_tail_fastener_band_markers == []
            assert controls._head_tail_fastener_host_canvas.find_all() == ()
            assert controls._head_tail_fastener_cover_canvas.find_all() == ()
            assert host.project_controller.committed_snapshot() == installed
            assert designer._phase6_committed_source_result is before_result
            assert path.read_bytes() == original_bytes
            assert path.stat().st_mtime_ns == original_mtime
            assert _fingerprints(old_dxf) == old_dxfs

        # A saved head cover cannot be used to preview a different physical
        # face. Click the true tail outer skin and assert Engine is not called.
        active_path[0] = cases['head'][1]
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        for key, variable in panel.visible_vars.items():
            wanted = key == 'tail'
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()
        tail_outer = next(face for face in controls._geometry.part('tail').mounting_faces
                          if face.face_id == 'outer')
        controls.axis.view_init(elev=-65, azim=35, vertical_axis='y')
        controls.axis.figure.canvas.draw()
        _click_face(root, controls, tail_outer)
        assert controls._mesh_selected_face == ('tail', 'outer')
        assert not controls._head_tail_fastener_band_frame.winfo_manager()
        wrong_face_bytes = cases['head'][1].read_bytes()
        wrong_face_mtime = cases['head'][1].stat().st_mtime_ns
        engine_calls = []
        original_fastener_preview = api.preview_wire_pull_head_tail_fastener_band_check
        monkeypatch.setattr(
            api, 'preview_wire_pull_head_tail_fastener_band_check',
            lambda *a, **k: engine_calls.append((a, k)),
        )
        caplog.clear()
        assert not controls.preview_head_tail_fastener_band_check()
        assert '所選外皮與已存封頭／封尾蓋板不符' in controls.status.get()
        assert 'WIRE_PULL_' not in controls.status.get()
        assert ('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_FACE_REQUIRED' in caplog.text
                or 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SAVED_COVER_REQUIRED' in caplog.text)
        assert not engine_calls
        assert cases['head'][1].read_bytes() == wrong_face_bytes
        assert cases['head'][1].stat().st_mtime_ns == wrong_face_mtime
        assert _fingerprints(old_dxf) == old_dxfs
        monkeypatch.setattr(
            api, 'preview_wire_pull_head_tail_fastener_band_check',
            original_fastener_preview,
        )

        # External revision after a valid preview expires the view before it
        # can be reused; the Main leaves the externally changed bytes intact.
        active_path[0] = cases['tail'][1]
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        isolate_visible(panel, 'tail')
        click_cover(controls, 'tail')
        controls.head_tail_fastener_band_id.set('operator-tail-band-A')
        controls.head_tail_fastener_band_polygon.set('90,115;365,115;365,145;90,145')
        controls.head_tail_fastener_band_centerline.set('100,130;355,130')
        controls.head_tail_fastener_band_preview_button.invoke()
        root.update()
        assert controls._head_tail_fastener_band_pending is not None
        path = cases['tail'][1]
        path.write_bytes(path.read_bytes() + b'\n')
        changed_bytes = path.read_bytes()
        changed_mtime = path.stat().st_mtime_ns
        caplog.clear()
        controls.head_tail_fastener_band_preview_button.invoke()
        root.update()
        assert controls._head_tail_fastener_band_pending is None
        assert controls._head_tail_fastener_band_markers == []
        assert controls._head_tail_fastener_host_canvas.find_all() == ()
        assert controls._head_tail_fastener_cover_canvas.find_all() == ()
        assert '專案來源已變更' in controls.status.get()
        assert 'WIRE_PULL_' not in controls.status.get() and 'WIRE_PULL_SAVED_SOURCE_CHANGED' in caplog.text
        assert path.read_bytes() == changed_bytes
        assert path.stat().st_mtime_ns == changed_mtime
        assert _fingerprints(old_dxf) == old_dxfs
        assert screenshot_sides == {'head', 'tail'}
        assert not errors

        # The actual Confirm callback must refuse a stale saved receipt as well.
        path.write_bytes(cases['tail'][3])
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke()
        root.update()
        isolate_visible(designer._phase6_assembly_panel_owner, 'tail')
        click_cover(controls, 'tail')
        controls.head_tail_fastener_band_id.set('operator-tail-band-A')
        controls.head_tail_fastener_band_polygon.set('90,115;365,115;365,145;90,145')
        controls.head_tail_fastener_band_centerline.set('100,130;355,130')
        controls.head_tail_fastener_band_preview_button.invoke()
        root.update()
        assert controls._head_tail_fastener_band_pending is not None
        path.write_bytes(path.read_bytes() + b'\n')
        changed_bytes, changed_mtime = path.read_bytes(), path.stat().st_mtime_ns
        caplog.clear()
        controls.head_tail_fastener_band_confirm_button.invoke()
        root.update()
        assert '專案來源已變更' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SOURCE_CHANGED' in caplog.text
        assert controls._head_tail_fastener_band_pending is None
        assert controls._head_tail_fastener_band_markers == []
        assert host.project_controller.committed_snapshot() == cases['tail'][0]
        assert (path.read_bytes(), path.stat().st_mtime_ns) == (changed_bytes, changed_mtime)
        assert _fingerprints(old_dxf) == old_dxfs and not errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.parametrize('side', ('head', 'tail'))
def test_main_confirm_save_open_replays_head_tail_fastener_band_check(
        tmp_path, monkeypatch, side):
    """Main confirms only explicit source input; Open reruns the same Engine CHECK."""
    import gui
    from gui_modules.application.wire_pull_window import open_wire_pull_window
    from tests.test_issue3508_head_tail_fastener_band_check import _saved_v16_cover

    installed, source_path, _source_digest, _joint = _saved_v16_cover(
        tmp_path, side, opening=True,
    )
    original_bytes = source_path.read_bytes()
    original_mtime = source_path.stat().st_mtime_ns
    old_dxf = tmp_path / 'old-p1-dxf'
    old_dxf.mkdir()
    p1 = api.build_wire_pull_project_snapshot(
        WirePullBoxSpec(637, 411, 223, 3),
        api.propose_wire_pull_holes(WirePullBoxSpec(637, 411, 223, 3)),
    )
    p1_path = write_project(tmp_path / 'old-p1.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': p1,
    })
    receipt = api.inspect_wire_pull_saved_export(p1_path)
    api.save_wire_pull_saved_project_dxf(
        p1_path, old_dxf, expected_source_sha256=receipt.source_sha256,
    )
    old_dxfs = _fingerprints(old_dxf)

    errors = []
    picker_calls = []
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **k: True)
    monkeypatch.setattr(messagebox, 'askokcancel', lambda *a, **k: True)
    active_path = [source_path]
    saved_path = tmp_path / f'{side}-fixed-band-v17.p6fold'
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(active_path[0]))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_kw: str(saved_path))
    monkeypatch.setattr(
        filedialog, 'askdirectory',
        lambda **_kw: picker_calls.append(True) or str(tmp_path / 'unexpected-export'),
    )
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        for key, variable in panel.visible_vars.items():
            wanted = key in (side, f'{side}_flat_cover')
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()
        controls.axis.view_init(
            elev=82 if side == 'head' else -82, azim=0, vertical_axis='y',
        )
        controls.axis.figure.canvas.draw()
        _click_cover_outer_skin(root, controls, side)
        assert controls._mesh_selected_face == (side, 'outer')

        controls.head_tail_fastener_band_id.set(f'operator-{side}-band-A')
        controls.head_tail_fastener_band_polygon.set('90,115;365,115;365,145;90,145')
        controls.head_tail_fastener_band_centerline.set('100,130;355,130')
        controls.head_tail_fastener_band_preview_button.invoke()
        root.update()
        assert controls._head_tail_fastener_band_pending is not None
        check = controls._head_tail_fastener_band_pending['check']

        # Cancel leaves the v16 source and existing formal outputs untouched.
        controls.head_tail_fastener_band_cancel_button.invoke()
        root.update()
        assert controls._head_tail_fastener_band_pending is None
        assert host.project_controller.committed_snapshot() == installed
        assert source_path.read_bytes() == original_bytes
        assert source_path.stat().st_mtime_ns == original_mtime
        assert _fingerprints(old_dxf) == old_dxfs

        # Changing an input invalidates a preview before confirmation.
        controls.head_tail_fastener_band_preview_button.invoke()
        root.update()
        assert controls._head_tail_fastener_band_pending is not None
        controls.head_tail_fastener_band_centerline.set('100,130;354,130')
        root.update()
        assert controls._head_tail_fastener_band_pending is None
        assert not controls.head_tail_fastener_band_confirm_button.instate(('!disabled',))
        assert host.project_controller.committed_snapshot() == installed
        assert source_path.read_bytes() == original_bytes
        assert _fingerprints(old_dxf) == old_dxfs

        # Fresh preview is required; the confirm action commits only Engine
        # source inputs, not holes, render geometry, or output permission.
        controls.head_tail_fastener_band_centerline.set('100,130;355,130')
        controls.head_tail_fastener_band_preview_button.invoke()
        root.update()
        assert controls._head_tail_fastener_band_pending is not None
        controls.head_tail_fastener_band_confirm_button.invoke()
        root.update()
        confirmed = host.project_controller.committed_snapshot()
        assert confirmed['wire_pull_standard']['version'] == 17
        assert confirmed['wire_pull_standard']['head_tail_fastener_band_check']['band_id'] == f'operator-{side}-band-A'
        assert confirmed['wire_pull_standard']['head_tail_fastener_band_check']['centerline_uv'] == [[100., 130.], [355., 130.]]
        assert controls._head_tail_fastener_band_pending is None
        assert controls._head_tail_fastener_band_committed_check is not None
        assert controls._head_tail_fastener_band_committed_check.host_centers_uv == check.host_centers_uv
        assert source_path.read_bytes() == original_bytes
        assert source_path.stat().st_mtime_ns == original_mtime
        assert _fingerprints(old_dxf) == old_dxfs

        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_path)['snapshot'] == confirmed
        receipt = api.inspect_wire_pull_saved_export(saved_path, expected_snapshot=confirmed)
        assert receipt.manufacturing_blocker == 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY'

        # Reopening must regenerate the 2D inputs and check centers from the
        # Project source, and the normal DXF entry must stop before its picker.
        active_path[0] = saved_path
        designer.project_file_menu.invoke(0)
        root.update()
        reopened = host.project_controller.committed_snapshot()
        assert reopened == confirmed
        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        for key, variable in panel.visible_vars.items():
            wanted = key in (side, f'{side}_flat_cover')
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()
        controls.axis.view_init(
            elev=82 if side == 'head' else -82, azim=0, vertical_axis='y',
        )
        controls.axis.figure.canvas.draw()
        _click_cover_outer_skin(root, controls, side)
        assert controls._head_tail_fastener_band_committed_check is not None
        replayed = controls._head_tail_fastener_band_committed_check
        assert replayed.band_id == f'operator-{side}-band-A'
        assert replayed.host_centers_uv == check.host_centers_uv
        assert replayed.cover_centers_uv == check.cover_centers_uv
        assert controls._head_tail_fastener_host_canvas.find_all()
        assert controls._head_tail_fastener_cover_canvas.find_all()
        assert controls.head_tail_fastener_band_id_entry.instate(('disabled',))
        assert controls.head_tail_fastener_band_preview_button.instate(('disabled',))
        assert controls.head_tail_fastener_band_confirm_button.instate(('disabled',))

        window = open_wire_pull_window(host, snapshot=reopened, path=saved_path)
        window.export_button.invoke()
        root.update()
        assert not picker_calls
        assert window.status.get() == '封頭／封尾固定帶 CHECK 僅供檢視；未新增加工孔，未授權正式 DXF 出圖。'
        assert _fingerprints(old_dxf) == old_dxfs
        window.window.destroy()
        assert not errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.parametrize('side', ('head', 'tail'))
def test_main_head_tail_fastener_preview_reclick_same_source_does_not_recompute(
        tmp_path, monkeypatch, side):
    """The real Preview button rechecks a pending v16 source without rerendering."""
    import gui
    from tests.test_issue3508_head_tail_fastener_band_check import _saved_v16_cover

    installed, source_path, _source_digest, _joint = _saved_v16_cover(
        tmp_path, side, opening=True,
    )
    original_bytes = source_path.read_bytes()
    original_mtime = source_path.stat().st_mtime_ns
    errors = []
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **k: True)
    monkeypatch.setattr(messagebox, 'askokcancel', lambda *a, **k: True)
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(source_path))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        for key, variable in panel.visible_vars.items():
            wanted = key in (side, f'{side}_flat_cover')
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()
        controls.axis.view_init(
            elev=82 if side == 'head' else -82, azim=0, vertical_axis='y',
        )
        controls.axis.figure.canvas.draw()
        _click_cover_outer_skin(root, controls, side)
        assert controls._mesh_selected_face == (side, 'outer')
        controls.head_tail_fastener_band_id.set(f'operator-{side}-band-A')
        controls.head_tail_fastener_band_polygon.set('90,115;365,115;365,145;90,145')
        controls.head_tail_fastener_band_centerline.set('100,130;355,130')

        calls = []
        original_preview = api.preview_wire_pull_head_tail_fastener_band_check
        def count_preview(*args, **kwargs):
            calls.append((args, kwargs))
            return original_preview(*args, **kwargs)
        monkeypatch.setattr(api, 'preview_wire_pull_head_tail_fastener_band_check', count_preview)

        # These are real ttk button invocations. A disabled button would skip
        # the existing source-SHA check in the preview command entirely.
        controls.head_tail_fastener_band_preview_button.invoke()
        root.update()
        pending = controls._head_tail_fastener_band_pending
        assert pending is not None
        assert len(calls) == 1
        assert controls.head_tail_fastener_band_preview_button.instate(('!disabled',))
        assert host.project_controller.committed_snapshot() == installed
        assert source_path.read_bytes() == original_bytes
        assert source_path.stat().st_mtime_ns == original_mtime

        controls.head_tail_fastener_band_preview_button.invoke()
        root.update()
        assert len(calls) == 1
        assert controls._head_tail_fastener_band_pending is pending
        assert controls.status.get() == '請先取消目前固定帶 CHECK，再重新預覽。'
        assert controls._head_tail_fastener_host_canvas.find_all()
        assert controls._head_tail_fastener_cover_canvas.find_all()
        assert len(controls._head_tail_fastener_band_markers) == 2
        assert host.project_controller.committed_snapshot() == installed
        assert source_path.read_bytes() == original_bytes
        assert source_path.stat().st_mtime_ns == original_mtime

        controls.head_tail_fastener_band_cancel_button.invoke()
        root.update()
        assert controls._head_tail_fastener_band_pending is None
        assert controls._head_tail_fastener_host_canvas.find_all() == ()
        assert controls._head_tail_fastener_cover_canvas.find_all() == ()
        assert controls._head_tail_fastener_band_markers == []
        assert source_path.read_bytes() == original_bytes
        assert source_path.stat().st_mtime_ns == original_mtime
        assert not errors
    finally:
        root.destroy()
