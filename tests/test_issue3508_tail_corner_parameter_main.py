"""The existing parameter unlock previews the Engine's actual folded tail."""
import os
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_primary_part_dimensions_and_angles import _menu_choice


def test_tail_corner_known_operator_messages_remain_actionable(caplog):
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls

    display = WirePullSourceControls._tail_corner_error_text
    for message in ('請先選取封尾。', '請先確認或取消目前變更。',
                    '請先對目前封尾重新預覽截角。', '截角尺寸已變更，請先重新預覽。'):
        assert display(ValueError(message)) == message
    assert display(ValueError('unrecognized engine failure')) == '封尾截角操作未完成；請核對目前專案及截角尺寸，必要時重新開啟已存專案。'
    assert 'unrecognized engine failure' in caplog.text


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != 'nt' and not os.environ.get('DISPLAY'), reason='requires a real Tk display')
def test_tail_corner_parameter_unlock_previews_engine_2d_3d_without_committing(tmp_path, monkeypatch, caplog):
    import gui
    import fold_designer_bridge as bridge

    spec = WirePullBoxSpec(637, 411, 223, 3)
    mark = CircleFeature(2, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(85, 75), layer='MARKING')
    proposal = api.propose_wire_pull_holes(spec, manual=(('tail', (mark,)),))
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    saved = tmp_path / 'tail-corner.p6fold'
    write_project(saved, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
    original = saved.read_bytes()
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: errors.append(args))
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(saved))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pytest.fail('CHECK opened DXF chooser'))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: pytest.fail('CHECK opened Save As'))
    root = tk.Tk()
    try:
        app = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = app.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        _menu_choice(designer.part_choice_menu, '封尾')
        root.update()
        baseline = designer._phase6_committed_source_result.geometry
        before = baseline.part('tail')
        designer.parameter_lock_button.invoke()
        root.update()
        assert controls._tail_corner_frame.winfo_ismapped()
        assert not controls._head_corner_frame.winfo_ismapped()
        controls.tail_corner_amount.set('.25')
        caplog.clear()
        controls.tail_corner_preview_button.invoke()
        assert '封尾尺寸不能小於目前截角' in controls.status.get()
        assert '重新預覽' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_TAIL_REAR_CORNER_CHECK_ADDS_MATERIAL' in caplog.text
        assert designer._phase6_committed_source_result.geometry is baseline

        controls.tail_corner_amount.set('.75')
        controls.tail_corner_preview_button.invoke()
        root.update()
        assert '封尾截角預覽已更新' in controls.status.get(), controls.status.get()
        result = designer._phase6_committed_source_result
        after = result.geometry.part('tail')
        assert 'WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY' in result.diagnostics.warnings
        assert before.render_data.material.difference(after.render_data.material).area == pytest.approx(50.625)
        assert after.formed_world_triangles != before.formed_world_triangles
        assert after.mounting_faces == before.mounting_faces
        assert result.geometry.part('box_body').formed_world_triangles == baseline.part('box_body').formed_world_triangles
        assert result.geometry.part('head').formed_world_triangles == baseline.part('head').formed_world_triangles
        assert result.geometry.part('lid').formed_world_triangles == baseline.part('lid').formed_world_triangles
        request = bridge._phase6_final_scene_view_request(designer)
        assert request.render_data.visible_part_keys == ('tail',)
        artist = next(artist for artist, key in designer.final_scene_view._hole_pick_artists if key == 'tail')
        assert designer.final_scene_view._formed_pick_meshes[artist] == after.formed_world_triangles
        assert designer.final_scene_view.last_cutting_material[0].equals(after.render_data.material)
        marks = lambda part: tuple(p for p in part.render_data.scene.primitives if p.layer == 'MARKING')
        assert marks(after) and marks(after) == marks(before)
        assert app.project_controller.committed_snapshot() == snapshot
        designer.project_file_menu.invoke(1)
        designer.project_file_menu.invoke(2)
        designer.output_export_button.invoke()
        save_errors = [detail for title, detail in errors if title == '存檔失敗']
        assert save_errors == ['截角 CHECK 只供預覽；請先取消預覽。'] * 2
        assert errors[-1] == ('正式 DXF 出圖來源不可用',
                              '封尾截角仍在預覽，請先取消預覽。已確認的截角也只能存檔，不可正式出圖。')
        assert all('WIRE_PULL_' not in str(error) for error in errors)
        assert saved.read_bytes() == original
        controls.cancel_tail_corner()
        root.update()
        restored = designer._phase6_committed_source_result.geometry.part('tail')
        assert restored.render_data.material.equals(before.render_data.material)
        assert restored.formed_world_triangles == before.formed_world_triangles
        assert saved.read_bytes() == original

        controls.tail_corner_amount.set('.75')
        controls.tail_corner_preview_button.invoke()
        controls.tail_corner_amount.set('.80')
        controls.tail_corner_confirm_button.invoke()
        assert '重新預覽' in controls.status.get()
        assert app.project_controller.committed_snapshot() == snapshot
        controls.tail_corner_amount.set('.75')
        controls.tail_corner_confirm_button.invoke()
        assert '已確認' in controls.status.get(), controls.status.get()
        confirmed = app.project_controller.committed_snapshot()
        assert confirmed['wire_pull_standard']['version'] == 36
        target = tmp_path / 'corner-check.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(target))
        designer.project_file_menu.invoke(2)
        assert read_project(target)['snapshot'] == confirmed
        assert saved.read_bytes() == original
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(target))
        prior_error_count=len(errors)
        designer.project_file_menu.invoke(0)
        root.update()
        assert len(errors)==prior_error_count,errors
        assert app.project_controller.project_path==str(target)
        _menu_choice(designer.part_choice_menu, '封尾')
        root.update()
        controls = designer._wire_pull_source_controls
        assert controls.tail_corner_amount.get() == '0.75'
        reopened = designer._phase6_committed_source_result.geometry.part('tail')
        assert reopened.render_data.material.equals(after.render_data.material)
        assert reopened.formed_world_triangles == after.formed_world_triangles
        designer.output_export_button.invoke()
        assert errors[-1] == ('正式 DXF 出圖來源不可用', '封尾後側兩角截角 CHECK 僅供檢查，不可正式出圖。')
        with pytest.raises(ValueError, match='WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY'):
            api.inspect_wire_pull_saved_export(target)
        saved_bytes = target.read_bytes()
        controls.tail_corner_amount.set('.80')
        controls.tail_corner_preview_button.invoke()
        root.update()
        assert '預覽已更新' in controls.status.get(), controls.status.get()
        assert app.project_controller.committed_snapshot() == confirmed
        edited = designer._phase6_committed_source_result.geometry.part('tail')
        assert reopened.render_data.material.difference(edited.render_data.material).area > 0.
        controls.cancel_tail_corner()
        root.update()
        cancelled = designer._phase6_committed_source_result.geometry.part('tail')
        assert cancelled.formed_world_triangles == reopened.formed_world_triangles
        assert cancelled.render_data.scene.primitives == reopened.render_data.scene.primitives
        assert target.read_bytes() == saved_bytes
        assert controls.preview_tail_corner(withdraw=True)
        controls.tail_corner_confirm_button.invoke()
        assert app.project_controller.committed_snapshot() == snapshot
        assert saved.read_bytes() == original
        assert read_project(target)['snapshot'] == confirmed
        print('真 Main：封尾解鎖、0.25T 拒絕、0.75T 同源 2D/3D、取消、拒漂移、確認、SaveAs/Open、出圖保護、還原')
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name!="nt" and not os.environ.get("DISPLAY"),reason="requires native Tk display")
def test_fresh_main_open_saved_tail_corner_check(tmp_path,monkeypatch):
    from gui import Phase6PrimaryApplication
    from tests.test_issue3508_tail_corner_check_engine_api import _source
    source,_,_=api.confirm_wire_pull_tail_rear_corner_check(_source(),amount_t=.75)
    saved=tmp_path/"fresh-tail-check.p6fold"
    write_project(saved,{"schema":PROJECT_SCHEMA,"snapshot":source})
    original=saved.read_bytes(),saved.stat().st_mtime_ns
    expected=api.project_wire_pull_tail_rear_corner_check_view(source)[1].geometry
    root=tk.Tk()
    errors=[]
    try:
        host=Phase6PrimaryApplication(root)
        designer=host.fold_designer_app
        monkeypatch.setattr(messagebox,"showerror",lambda *args,**kw:errors.append(args))
        monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(saved))
        designer.project_file_menu.invoke(0);root.update()
        assert host.project_controller.project_path==str(saved) and not errors,errors
        assert host.project_controller.committed_snapshot()==source
        actual=designer._phase6_committed_source_result.geometry
        assert tuple(p.part_key for p in actual.parts)==tuple(p.part_key for p in expected.parts)
        for p,q in zip(actual.parts,expected.parts,strict=True):
            assert p.formed_world_triangles==q.formed_world_triangles
            assert p.render_data.material.equals_exact(q.render_data.material,0.)
            assert p.render_data.scene.primitives==q.render_data.scene.primitives
        assert designer._wire_pull_source_controls.tail_corner_amount.get()=="0.75"
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:pytest.fail("CHECK opened DXF chooser"))
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:pytest.fail("CHECK opened DXF chooser"))
        designer.output_export_button.invoke();root.update()
        assert errors and "WIRE_PULL_" not in str(errors[-1])
        assert (saved.read_bytes(),saved.stat().st_mtime_ns)==original
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(__import__('sys').platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires a real Tk display')
def test_main_saved_corner_defaults_keep_check_only(tmp_path, monkeypatch, caplog):
    import gui
    spec = WirePullBoxSpec(637, 411, 223, 3)
    base = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
    source, _, _ = api.confirm_wire_pull_tail_rear_corner_check(base, amount_t=.75)
    path = write_project(tmp_path/'old.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source})
    original = path.read_bytes()
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: errors.append(a))
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pytest.fail('CHECK opened DXF chooser'))
    root = tk.Tk()
    root.report_callback_exception = lambda *a: errors.append(a)
    try:
        host = gui.Phase6PrimaryApplication(root); root.update()
        app, controller = host.fold_designer_app, host.project_controller
        app.project_file_menu.invoke(0); root.update()
        _menu_choice(app.part_choice_menu, '封尾'); root.update()
        if not app.parameter_settings_window.winfo_viewable():
            app.parameter_lock_button.invoke(); root.update()
        c = app._wire_pull_source_controls._hole_defaults_controls
        assert c.entries['anchor_near'].instate(['!disabled'])
        old_geometry = app._phase6_committed_source_result.geometry
        def preview():
            c.fields['anchor_near'].set('110')
            c.anchor_face_vars['rear'].set(False)
            c.anchor_face_vars['lid'].set(True)
            assert c.preview_button.invoke() == 1, c.status.get()
            root.update()
        preview()
        assert controller.committed_snapshot() == source
        assert 'WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY' in app._phase6_preview_source_result.diagnostics.warnings
        assert c.cancel_button.invoke() == 1, c.status.get()
        root.update()
        assert controller.committed_snapshot() == source
        assert app._phase6_committed_source_result.geometry == old_geometry
        preview()
        assert c.confirm_button.invoke() == 1, c.status.get()
        root.update()
        candidate = controller.committed_snapshot()
        row = candidate['wire_pull_standard']
        assert row['version'] == 36 and row['tail_rear_corner_check']['amount_t'] == .75
        assert row['options']['defaults']['anchor_near'] == 110.
        target = tmp_path/'edited.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw: str(target))
        app.project_file_menu.invoke(2); root.update()
        assert read_project(target)['snapshot'] == candidate
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw: str(target))
        app.project_file_menu.invoke(0); root.update()
        assert controller.committed_snapshot() == candidate
        assert not errors, errors
        app.output_export_button.invoke()
        assert errors[-1] == ("正式 DXF 出圖來源不可用", "封尾後側兩角截角 CHECK 僅供檢查，不可正式出圖。")
        assert "WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY" in caplog.text
        assert path.read_bytes() == original
    finally:
        root.destroy()
