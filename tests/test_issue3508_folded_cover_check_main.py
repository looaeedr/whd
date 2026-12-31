import json,os,sys,tkinter as tk
from hashlib import sha256
from pathlib import Path
from tkinter import filedialog,messagebox
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.contracts import FoldProfileSegment
from ae_engine.assembly_joint import AssemblyJoint,AssemblyJointRelation,AssemblyJointSource
from phase6_project_file import read_project,write_project,PROJECT_SCHEMA
from tests.test_issue3508_wire_pull_part_fold_inputs import _source

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_open_fold_check_replay_export_denied_and_bad_source(tmp_path,monkeypatch,caplog):
    import gui
    base=_source();basepath=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    joint=AssemblyJoint('check-cover-left','check-cover','box_body','inner','left',AssemblyJointRelation.OVERLAY,source=AssemblyJointSource.USER_ADDED,direction='-X')
    p=(FoldProfileSegment(20,-90,phase6_key='fold'),FoldProfileSegment(180,None,core='core',phase6_key='core'))
    v8=api.confirm_wire_pull_folded_cover_check_source(base,host_identity=('box_body','left'),host_edge='u_min',fold_axis='X',profile=p,span=100,thickness=4,joint=joint)
    path=write_project(tmp_path/'check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':v8});original=path.read_bytes()
    out=tmp_path/'out';out.mkdir();receipt=api.inspect_wire_pull_saved_export(basepath)
    api.save_wire_pull_saved_project_dxf(basepath,out,expected_source_sha256=receipt.source_sha256)
    def fp():return {f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in out.iterdir()}
    old=fp();errors=[];pickers=[];root=tk.Tk();callbacks=[]
    root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **k:pickers.append(True) or str(out))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();d=host.fold_designer_app;c=host.project_controller
        def open_(p):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(p));d.project_file_menu.invoke(0);root.update()
        open_(basepath);assert c.committed_snapshot()==base
        open_(path);assert c.committed_snapshot()==v8 and not errors
        result=d._phase6_committed_source_result
        assert {'box_body','head','tail','lid','check-cover'}=={p.part_key for p in result.geometry.parts}
        cover=result.geometry.part('check-cover')
        assert cover.formed_world_triangles and cover.render_data.fold_guides
        assert 'check-cover' in tuple(key for _,key in d.final_scene_view._hole_pick_artists)
        controls=d._wire_pull_source_controls
        assert 'CHECK' in controls.status.get() and '未授權' in controls.status.get()
        assert controls.preview_button.instate(('!disabled',)) and controls._check_banner.winfo_ismapped()
        assert all(w.instate(('disabled',)) for w in (controls.cover_button,controls.left_cover_button,controls.right_cover_button))
        import fold_designer_bridge as bridge
        assert controls.activate_part('check-cover')
        root.update()
        assert d._phase6_3d_display_mode=='single' and controls._check_banner.winfo_ismapped()
        assert bridge._phase6_final_scene_view_request(d).render_data.visible_part_keys==('check-cover',)
        saveas=tmp_path/'copy.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **k:str(saveas))
        d.project_file_menu.invoke(2);root.update();assert read_project(saveas)['snapshot']==v8
        open_(saveas);assert c.committed_snapshot()==v8
        d.output_export_button.invoke();root.update()
        assert errors and '折邊蓋' in errors[-1][1] and '不可正式出圖' in errors[-1][1]
        assert 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' not in errors[-1][1]
        assert 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' in caplog.text
        assert not pickers and fp()==old and path.read_bytes()==original
        before=c.committed_snapshot(); geometry=d._phase6_committed_source_result
        payload=json.loads(original);payload['snapshot']['wire_pull_standard']['spec']['width']+=1
        bad=tmp_path/'bad.p6fold';bad.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8');badbytes=bad.read_bytes()
        caplog.clear()
        open_(bad)
        assert errors and "折蓋的來源已變更" in errors[-1][1] and "重新開啟原始存檔" in errors[-1][1]
        assert "WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED" not in errors[-1][1]
        assert "WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED" in caplog.text
        assert c.committed_snapshot()==before and d._phase6_committed_source_result is geometry
        assert bad.read_bytes()==badbytes and path.read_bytes()==original and fp()==old and not callbacks
        left=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
        leftpath=write_project(tmp_path/'left.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':left})
        open_(leftpath);assert c.committed_snapshot()==left
        assert not d._wire_pull_source_controls._check_banner.winfo_ismapped()
        assert d._wire_pull_source_controls.preview_button.instate(('!disabled',))
        assert not callbacks
    finally:root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
                    reason="requires Tk display")
def test_wire_pull_source_panel_keeps_plot_visible_in_small_main(tmp_path, monkeypatch):
    import gui

    snapshot = _source()
    path = write_project(tmp_path / "wire-pull.p6fold",
                         {"schema": PROJECT_SCHEMA, "snapshot": snapshot})
    original = path.read_bytes()
    errors = []
    root = tk.Tk()
    root.geometry("1280x800+0+0")
    root.report_callback_exception = lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **kw: errors.append(args))
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(path))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        source = designer._wire_pull_source_controls
        plot = source.axis.figure.canvas.get_tk_widget()
        assert host.project_controller.committed_snapshot() == snapshot
        assert "box_body" in {key for _, key in designer.final_scene_view._hole_pick_artists}
        assert plot.winfo_ismapped() and plot.winfo_height() >= 180
        assert plot.winfo_rooty() + plot.winfo_height() <= root.winfo_rooty() + root.winfo_height()
        parameter_window = designer.parameter_settings_window
        assert source.frame.winfo_toplevel() is parameter_window
        assert not source._scroll_viewport.winfo_viewable()
        assert not any(widget.winfo_manager() for widget in (
            source.cover_thickness_entry, source.left_cover_thickness_entry,
            source.right_cover_thickness_entry,
        ))
        designer.parameter_lock_button.invoke()
        root.update()
        assert source._scroll_viewport.winfo_viewable()
        assert source._scroll_viewport.yview()[1] < 1.0
        source._scroll_viewport.yview_moveto(1)
        root.update()
        assert source._scroll_viewport.yview()[0] > 0.0
        assert plot.winfo_ismapped() and plot.winfo_height() >= 180
        designer.parameter_settings_close_button.invoke()
        root.update()
        assert not source._scroll_viewport.winfo_viewable()
        assert source.activate_part("box_body")
        root.update()
        assert designer._phase6_3d_display_mode == "single"
        assert plot.winfo_ismapped() and plot.winfo_height() >= 180
        assert path.read_bytes() == original and not errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_saved_folded_cover_pair_main_view_only_and_drift(tmp_path, monkeypatch, caplog):
    import gui
    from ae_engine import WirePullBoxSpec

    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec),
                                              flat_bounds=(65, 20, 125, 70))
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    v8 = api.confirm_wire_pull_operator_folded_cover_check(
        base, face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
        fold_length=20, core_length=180, span=100, thickness=4)
    path = write_project(tmp_path / 'fold.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': v8})
    raw = path.read_bytes()
    stamp = path.stat().st_mtime_ns
    errors, chooser, callbacks = [], [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_k: str(path))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_k: chooser.append(True))
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **_k: errors.append(args))
    root = tk.Tk()
    root.report_callback_exception = lambda *_a: callbacks.append(_a[-1])
    try:
        host = gui.Phase6PrimaryApplication(root)
        d = host.fold_designer_app
        d.project_file_menu.invoke(0)
        root.update()
        c = host.project_controller
        controls = d._wire_pull_source_controls
        committed = d._phase6_committed_source_result
        assert c.committed_snapshot() == v8 and not errors
        assert controls.left_pair_confirm_button.instate(('disabled',))
        assert controls.left_pair_remove_button.instate(('disabled',))
        for name, value in dict(host_type='圓孔', host_diameter='5.3', host_u='145', host_v='80',
                                cover_type='長條孔', cover_u='140', cover_v='80', group='actual-main',
                                cover_slot_width='9', cover_slot_length='13', cover_slot_direction='沿 U').items():
            controls.left_pair_fields[name].set(value)

        requests = []
        view = d.final_scene_view
        render = view.render_view_only_request

        def record(request):
            requests.append(request)
            return render(request)

        monkeypatch.setattr(view, 'render_view_only_request', record)
        controls.left_pair_preview_button.invoke()
        root.update()
        assert controls._folded_pair_pending is not None, (controls.status.get(), callbacks)
        assert len(requests) == 1 and all(canvas.find_all() for canvas in controls._folded_pair_canvases)
        assert not view.cutting_mesh_error
        assert c.committed_snapshot() == v8 and d._phase6_committed_source_result is committed
        assert '不可正式出圖' in controls.status.get()
        assert controls.left_pair_confirm_button.instate(('!disabled',))
        controls.left_pair_cancel_button.invoke()
        assert controls._folded_pair_pending is None
        assert all(not canvas.find_all() for canvas in controls._folded_pair_canvases)
        assert (path.read_bytes(), path.stat().st_mtime_ns) == (raw, stamp)
        d.output_export_button.invoke()
        assert errors and not chooser and '折邊蓋' in errors[-1][1] and '不可正式出圖' in errors[-1][1]
        assert 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' not in errors[-1][1]
        assert 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' in caplog.text

        controls.left_pair_preview_button.invoke()
        assert controls._folded_pair_pending is not None
        controls.left_pair_fields['host_u'].set('146')
        assert controls._folded_pair_pending is None and '輸入已變更' in controls.status.get()
        controls.left_pair_fields['host_u'].set('145')
        controls.left_pair_preview_button.invoke()
        assert controls._folded_pair_pending is not None
        changed = raw + b'\n'
        path.write_bytes(changed)
        root.after(320, root.quit)
        root.mainloop()
        assert controls._folded_pair_pending is None and '來源已變更' in controls.status.get()
        assert c.committed_snapshot() == v8 and path.read_bytes() == changed and not callbacks
    finally:
        root.destroy()
