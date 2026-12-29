import os, sys, tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
import pytest, ezdxf
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def fp(paths):
    return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in paths}


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires native Tk or X display')
@pytest.mark.parametrize('first',('left','right'))
def test_main_opposed_cover_install_cancel_export_withdraw(tmp_path,monkeypatch,first):
    import gui
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    p=api.propose_wire_pull_holes(spec)
    bare=api.build_wire_pull_project_snapshot(spec,p)
    if first=='right':
        p=api.set_wire_pull_right_opening(p,flat_bounds=(900,100,960,150))
        p=api.set_wire_pull_left_opening(p,flat_bounds=(45,270,105,320))
    source=api.build_wire_pull_project_snapshot(spec,p)
    project=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    before_source=project.read_bytes()
    old=write_project(tmp_path/'old.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':bare})
    old_dir=tmp_path/'old';old_dir.mkdir()
    receipt=api.inspect_wire_pull_saved_export(old)
    api.save_wire_pull_saved_project_dxf(old,old_dir,expected_source_sha256=receipt.source_sha256)
    old_files=fp(old_dir.glob('*.dxf'))
    out=tmp_path/'out';out.mkdir()
    root=tk.Tk();errors=[];messages=[];pickers=[]
    root.report_callback_exception=lambda *_args:errors.append(_args[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *args,**kw:messages.append(args))
    monkeypatch.setattr(messagebox,'showinfo',lambda *args,**kw:None)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pickers.append(True) or str(out))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        designer,controller=host.fold_designer_app,host.project_controller
        def open_main(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            designer.project_file_menu.invoke(0);root.update()
            return designer._wire_pull_source_controls
        c=open_main(project)
        other='right' if first=='left' else 'left'
        for side,t in ((first,4 if first=='left' else 3),(other,3 if other=='right' else 4)):
            getattr(c,side+'_cover_enabled').set(True)
            getattr(c,side+'_cover_thickness').set(str(t))
            assert c.preview_button.invoke(),c.status.get();root.update()
            before=controller.committed_snapshot()
            assert c.cancel_button.invoke() is not False;root.update()
            assert controller.committed_snapshot()==before and project.read_bytes()==before_source
            getattr(c,side+'_cover_enabled').set(True)
            getattr(c,side+'_cover_thickness').set(str(t))
            assert c.preview_button.invoke(),c.status.get();root.update()
            assert c.confirm_button.invoke(),c.status.get();root.update()
        both=controller.committed_snapshot()
        assert both['wire_pull_standard']['version']==6
        designer.project_file_menu.invoke(1);root.update()
        assert read_project(project)['snapshot']==both
        controls=open_main(project)
        assert controls.left_cover_enabled.get() and controls.right_cover_enabled.get()
        geometry=designer._phase6_committed_source_result.geometry
        assert api.pick_wire_pull_selectable_face(geometry,(-330,0,0),(1,0,0))==('box_body','left')
        assert api.pick_wire_pull_selectable_face(geometry,(330,0,0),(-1,0,0))==('box_body','right')
        designer.output_export_button.invoke();root.update()
        assert pickers,messages
        receipt=api.inspect_wire_pull_saved_export(project); files={p.stem:p for p in out.glob('*.dxf')}
        assert set(files)==set(receipt.part_keys)
        for f in files.values():
            doc=ezdxf.readfile(f);assert doc.header['$INSUNITS']==4 and not doc.audit().errors
        assert fp(old_dir.glob('*.dxf'))==old_files
        getattr(controls,first+'_cover_enabled').set(False)
        assert controls.confirm_button.invoke(),controls.status.get();root.update()
        kept=controller.committed_snapshot()
        assert kept['wire_pull_standard']['version']==(5 if other=='right' else 4)
        saved=tmp_path/'remaining.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(saved))
        designer.project_file_menu.invoke(2);root.update()
        assert read_project(saved)['snapshot']==kept
        controls=open_main(saved)
        assert getattr(controls,other+'_cover_enabled').get() and not getattr(controls,first+'_cover_enabled').get()
        assert not errors and fp(old_dir.glob('*.dxf'))==old_files
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk or X display')
def test_main_saved_side_overlays_edit_defaults_without_losing_covers(tmp_path, monkeypatch):
    import gui
    from ezdxf.lldxf.tagwriter import TagCollector

    spec = WirePullBoxSpec(637, 411, 223, 4, model_name='拉線箱')
    bare_proposal = api.propose_wire_pull_holes(spec)
    bare_proposal = api.set_wire_pull_right_opening(bare_proposal, flat_bounds=(900, 100, 960, 150))
    bare = api.build_wire_pull_project_snapshot(spec, bare_proposal)
    right = api.edit_wire_pull_right_flat_cover_source(bare, enabled=True, cover_thickness_mm=3)
    both = api.edit_wire_pull_left_flat_cover_source(right, enabled=True, cover_thickness_mm=4)
    path = write_project(tmp_path/'old-v6.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': both})
    original_bytes = path.read_bytes()
    original_dir = tmp_path/'old-formal'
    receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=both)
    api.save_wire_pull_saved_project_dxf(path, original_dir, expected_source_sha256=receipt.source_sha256)
    old_files = fp(original_dir.glob('*.dxf'))
    assert len(old_files) == 6
    root = tk.Tk(); root.geometry('1400x900+0+0')
    errors, messages, pickers = [], [], []
    root.report_callback_exception = lambda *a: errors.append(a)
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: messages.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **kw: True)
    try:
        host = gui.Phase6PrimaryApplication(root); root.update()
        app, controller = host.fold_designer_app, host.project_controller
        def opened(source_path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(source_path))
            app.project_file_menu.invoke(0); root.update()
            if not app.parameter_settings_window.winfo_viewable():
                app.parameter_lock_button.invoke(); root.update()
            controls = app._wire_pull_source_controls._hole_defaults_controls
            assert controls.frame.winfo_viewable() and controls.entries['anchor_near'].instate(['!disabled'])
            return controls
        def save_as(target):
            monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(target))
            app.project_file_menu.invoke(2); root.update()
        controls = opened(path)
        controls.fields['anchor_near'].set('90')
        controls.anchor_face_vars['rear'].set(False)
        controls.anchor_face_vars['right'].set(True)
        assert not controls.preview_button.invoke()
        root.update()
        assert '右側蓋接觸面未通過孔位檢查' in controls.status.get()
        assert 'WIRE_PULL_' not in controls.status.get()
        assert controller.committed_snapshot() == both and not controls._pending
        assert fp(original_dir.glob('*.dxf')) == old_files and path.read_bytes() == original_bytes
        controls.anchor_face_vars['right'].set(False)
        def edit(c, near):
            c.fields['anchor_near'].set(str(near))
            c.anchor_face_vars['rear'].set(False)
            c.anchor_face_vars['lid'].set(True)
        edit(controls, 110)
        assert controls.preview_button.invoke() == 1, controls.status.get()
        root.update()
        assert controls._pending and controller.committed_snapshot() == both
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pickers.append(kw) or str(original_dir))
        app.output_export_button.invoke(); root.update()
        assert not pickers and messages and fp(original_dir.glob('*.dxf')) == old_files
        messages.clear()
        controls.cancel_button.invoke(); root.update()
        assert controller.committed_snapshot() == both and not controls._pending
        assert controls.anchor_face_vars['rear'].get() and not controls.anchor_face_vars['lid'].get()
        edit(controls, 110)
        assert controls.preview_button.invoke() == 1, controls.status.get()
        controls.confirm_button.invoke(); root.update()
        candidate = controller.committed_snapshot()
        row = candidate['wire_pull_standard']
        assert row['version'] == 6 and row['options']['defaults']['anchor_near'] == 110.
        assert row['options']['anchor_faces'] == [['lid','outer']]
        for field in ('left_flat_cover','right_flat_cover','manual','spec'):
            assert row[field] == both['wire_pull_standard'][field]
        saved = tmp_path/'new-v6.p6fold'; save_as(saved)
        controls = opened(saved)
        assert read_project(saved)['snapshot'] == controller.committed_snapshot() == candidate
        assert controls.anchor_face_vars['lid'].get() and not controls.anchor_face_vars['rear'].get()
        new_dir = tmp_path/'new-formal'
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: str(new_dir))
        app.output_export_button.invoke(); root.update()
        assert not messages and not errors, (messages,errors)
        assert {p.name for p in new_dir.glob('*.dxf')} == set(old_files)
        def tags(p):
            doc = ezdxf.readfile(p); assert doc.units == 4 and not doc.audit().errors
            return sorted(repr([(t.code,t.value) for t in TagCollector.dxftags(e)
                                if t.code not in (5,330)]) for e in doc.modelspace())
        assert {p.stem for p in new_dir.glob('*.dxf') if tags(p) != tags(original_dir/p.name)} == {'box_body','lid'}
        # The same Main controls remain available on the saved single right cover.
        right_path = write_project(tmp_path/'old-v5.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':right})
        controls = opened(right_path)
        edit(controls, 110)
        assert controls.preview_button.invoke() == 1, controls.status.get()
        controls.confirm_button.invoke(); root.update()
        right_candidate = controller.committed_snapshot()
        assert right_candidate['wire_pull_standard']['version'] == 5
        assert right_candidate['wire_pull_standard']['right_flat_cover'] == right['wire_pull_standard']['right_flat_cover']
        saved_right = tmp_path/'new-v5.p6fold'; save_as(saved_right); opened(saved_right)
        assert read_project(saved_right)['snapshot'] == controller.committed_snapshot() == right_candidate
        left = api.edit_wire_pull_left_flat_cover_source(
            api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec)),
            enabled=True, cover_thickness_mm=4)
        left_path = write_project(tmp_path/'old-v4.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':left})
        left_raw = left_path.read_bytes()
        controls = opened(left_path)
        edit(controls, 110)
        assert controls.preview_button.invoke() == 1, controls.status.get()
        controls.confirm_button.invoke(); root.update()
        left_candidate = controller.committed_snapshot()
        assert left_candidate['wire_pull_standard']['version'] == 4
        assert left_candidate['wire_pull_standard']['left_flat_cover'] == left['wire_pull_standard']['left_flat_cover']
        saved_left = tmp_path/'new-v4.p6fold'; save_as(saved_left); opened(saved_left)
        assert read_project(saved_left)['snapshot'] == controller.committed_snapshot() == left_candidate
        assert left_path.read_bytes() == left_raw
        assert path.read_bytes() == original_bytes and fp(original_dir.glob('*.dxf')) == old_files
        assert not messages and not errors, (messages,errors)
    finally:
        root.destroy()
