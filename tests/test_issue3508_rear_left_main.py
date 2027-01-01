import os,sys,tkinter as tk
from tkinter import filedialog,messagebox
from hashlib import sha256
from pathlib import Path
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import read_project

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_real_v3_main_preview_confirm_reopen_and_withdraw(tmp_path,monkeypatch):
    import gui
    fixture=Path(__file__).parent/'fixtures'/'issue3508_wire_pull_rear_fixed_pairs_v3.p6fold'
    source=read_project(fixture)['snapshot'];path=tmp_path/'v3.p6fold';path.write_bytes(fixture.read_bytes())
    before=path.read_bytes();out=tmp_path/'old';out.mkdir()
    receipt=api.inspect_wire_pull_saved_export(path)
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    def fp(): return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.glob('*.dxf')}
    old=fp();root=tk.Tk();errors=[];messages=[];pickers=[]
    root.report_callback_exception=lambda *_args:errors.append(_args[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *args,**kw:messages.append(args))
    monkeypatch.setattr(messagebox,'showinfo',lambda *args,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *args,**kw:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pickers.append(True) or str(out))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();designer,controller=host.fold_designer_app,host.project_controller
        def open_main(p):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(p))
            designer.project_file_menu.invoke(0);root.update()
            return designer._wire_pull_source_controls
        c=open_main(path)
        c.left_cover_enabled.set(True);c.left_cover_thickness.set('4')
        assert c.preview_button.invoke(),c.status.get();root.update()
        assert controller.committed_snapshot()==source and path.read_bytes()==before
        g=c._preview[2].geometry
        assert api.pick_wire_pull_selectable_face(g,(-330,0,0),(1,0,0))==('box_body','left')
        c.cancel_button.invoke();root.update()
        assert controller.committed_snapshot()==source and path.read_bytes()==before
        c.left_cover_enabled.set(True);c.left_cover_thickness.set('4')
        assert c.preview_button.invoke(),c.status.get();root.update()
        assert c.confirm_button.invoke(),c.status.get();root.update()
        saved=controller.committed_snapshot();assert saved['wire_pull_standard']['version']==7
        designer.project_file_menu.invoke(1);root.update()
        assert read_project(path)['snapshot']==saved
        c=open_main(path);assert controller.committed_snapshot()==saved
        designer.output_export_button.invoke();root.update()
        assert pickers and not messages
        assert 'left_flat_cover.dxf' in fp() and 'rear_flat_cover.dxf' in fp()
        c.left_cover_enabled.set(False)
        assert c.confirm_button.invoke(),c.status.get();root.update()
        assert controller.committed_snapshot()==source
        final=tmp_path/'withdrawn.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(final))
        designer.project_file_menu.invoke(2);root.update()
        assert read_project(final)['snapshot']==source and not errors
    finally:root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_rear_left_defaults_keep_original_cover_and_pairs(tmp_path,monkeypatch):
    import gui
    import ezdxf
    from phase6_project_file import PROJECT_SCHEMA,write_project
    fixture=Path(__file__).parent/'fixtures'/'issue3508_wire_pull_rear_fixed_pairs_v3.p6fold'
    base=read_project(fixture)['snapshot']
    source=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    original=path.read_bytes()
    root=tk.Tk();root.geometry('1400x900+0+0')
    errors=[]
    root.report_callback_exception=lambda *a:errors.append(a)
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw:True)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        app,controller=host.fold_designer_app,host.project_controller
        def opened(p):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(p))
            app.project_file_menu.invoke(0);root.update()
            if not app.parameter_settings_window.winfo_viewable():
                app.parameter_lock_button.invoke();root.update()
            c=app._wire_pull_source_controls._hole_defaults_controls
            assert c.entries['anchor_near'].instate(['!disabled'])
            return c
        def preview(c):
            c.fields['anchor_near'].set('110')
            c.anchor_face_vars['rear'].set(False)
            c.anchor_face_vars['lid'].set(True)
            assert c.preview_button.invoke()==1,c.status.get()
            root.update()
        c=opened(path);preview(c)
        assert controller.committed_snapshot()==source
        c.cancel_button.invoke();root.update()
        assert controller.committed_snapshot()==source
        preview(c);c.confirm_button.invoke();root.update()
        candidate=controller.committed_snapshot();row=candidate['wire_pull_standard']
        assert row['version']==7 and row['options']['defaults']['anchor_near']==110.
        for k in ('rear_fixed_holes','left_flat_cover','rear_flat_cover'):
            assert row[k]==source['wire_pull_standard'][k]
        dest=tmp_path/'edited.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(dest))
        app.project_file_menu.invoke(2);root.update()
        assert read_project(dest)['snapshot']==candidate
        opened(dest)
        out=tmp_path/'out';out.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(out))
        app.output_export_button.invoke();root.update()
        assert not errors,errors
        assert {f.stem for f in out.glob('*.dxf')}=={'box_body','head','tail','lid','left_flat_cover','rear_flat_cover'}
        for f in out.glob('*.dxf'):
            d=ezdxf.readfile(f);assert d.units==4 and not d.audit().errors
        assert path.read_bytes()==original
    finally:
        root.destroy()
