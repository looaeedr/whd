import os
import sys
import tkinter as tk
from collections import Counter
from tkinter import filedialog, messagebox

import ezdxf
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires Tk display')
def test_main_right_cover_seal_confirm_cancel_reopen_formal_writer(tmp_path, monkeypatch, caplog):
    from gui import Phase6PrimaryApplication
    from hashlib import sha256

    spec=WirePullBoxSpec(637,411,223,3)
    proposal=api.set_wire_pull_right_opening(api.propose_wire_pull_holes(spec),
                                          flat_bounds=(900.,100.,960.,290.))
    base=api.edit_wire_pull_right_flat_cover_source(
        api.build_wire_pull_project_snapshot(spec,proposal),enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'opening-cover.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    saved_bytes=path.read_bytes()
    before=api.inspect_wire_pull_saved_export(path)
    baseline=api.save_wire_pull_saved_project_dxf(path,tmp_path/'baseline',
        expected_source_sha256=before.source_sha256)
    out=tmp_path/'out'
    out.mkdir()
    errors=[]
    root=tk.Tk()
    root.report_callback_exception=lambda *args:errors.append(args[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *args,**kw:errors.append(args))
    monkeypatch.setattr(messagebox,'showinfo',lambda *args,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *args,**kw:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(out))

    try:
        host=Phase6PrimaryApplication(root)
        root.update()
        app=host.fold_designer_app
        controller=host.project_controller

        def open_file(source):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(source))
            app.project_file_menu.invoke(0)
            root.update()
            assert not errors,errors
            return app._wire_pull_source_controls

        control=open_file(path)
        assert control._left_seal_frame.winfo_manager()
        assert control._left_seal_frame.cget("text")=="右蓋封印孔"
        print("MAIN_OPEN_RIGHT_V5",flush=True)
        assert not control.left_seal_auto.get()
        control.left_seal_enabled.set(True)
        control.left_seal_auto.set(True)
        control.left_seal_offset.set('105')
        control.left_seal_flip.set(True)
        control.left_seal_positions.set('ignored while using Engine defaults')
        control.left_seal_preview_button.invoke()
        assert control._left_seal_pending,control.status.get()
        control.left_seal_offset.set('106')
        control.left_seal_confirm_button.invoke()
        assert '重新預覽' in control.status.get()
        assert controller.committed_snapshot()==base
        control.left_seal_cancel_button.invoke()
        assert control._left_seal_pending is None and controller.committed_snapshot()==base
        print('PREVIEW_DRIFT_AND_CANCEL_PASS',flush=True)
        control.left_seal_enabled.set(True)
        control.left_seal_auto.set(True)
        control.left_seal_offset.set('105')
        control.left_seal_flip.set(True)
        control.left_seal_preview_button.invoke()
        assert control._left_seal_pending,control.status.get()
        control.left_seal_confirm_button.invoke()
        active=controller.committed_snapshot()
        key='right_flat_cover_seal_check'
        row=active['wire_pull_standard'][key]
        assert active['wire_pull_standard']['version']==13
        print('CONFIRMED_RIGHT_V13',flush=True)
        assert row['default_placement']=={'rail_offset_mm':105.,'opposite_diagonal':True}
        assert [location[1:] for location in row['positions']]==[[885.,155.5],[1022.,245.]]

        destination=tmp_path/'auto.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(destination))
        app.project_file_menu.invoke(2)
        root.update()
        assert read_project(destination)['snapshot']==active
        control=open_file(destination)
        assert control.left_seal_auto.get() and control.left_seal_flip.get()
        assert float(control.left_seal_offset.get())==105
        app.output_export_button.invoke()
        root.update()
        assert not errors,errors
        assert {f.stem for f in out.glob('*.dxf')}==set(baseline)=={'box_body','head','tail','lid','right_flat_cover'}
        for f in out.glob('*.dxf'):
            doc=ezdxf.readfile(f)
            assert doc.units==4 and not doc.audit().errors
        def geometry(doc):
            return [(e.dxftype(),e.dxf.layer,tuple(e.get_points()) if e.dxftype()=='LWPOLYLINE'
                     else (tuple(e.dxf.center),e.dxf.radius) if e.dxftype()=='CIRCLE'
                     else (tuple(e.dxf.start),tuple(e.dxf.end)) if e.dxftype()=='LINE'
                     else e.dxftype()) for e in doc.modelspace()]
        for stem in ('head','tail','lid'):
            assert geometry(ezdxf.readfile(out/(stem+'.dxf')))==geometry(ezdxf.readfile(baseline[stem]))
        print('MAIN_FORMAL_FIVE_DXF_REOPEN_PASS',flush=True)
        for stem,radius in (('box_body',6.5),('right_flat_cover',8.)):
            d=ezdxf.readfile(out/(stem+'.dxf'))
            assert d.units==4 and not d.audit().errors
            old=ezdxf.readfile(baseline[stem])
            def circles(document):
                return Counter(tuple(e.dxf.center)[:2] for e in document.modelspace().query('CIRCLE')
                               if e.dxf.layer=='CUTTING' and e.dxf.radius==radius)
            assert not circles(old)-circles(d) and sum((circles(d)-circles(old)).values())==2
        original_dxf={f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in out.glob('*.dxf')}
        # Mutate the real saved source after the original chooser opens.
        active_bytes=destination.read_bytes()
        def drift_chooser(**kw):
            destination.write_bytes(active_bytes+b'\n')
            return str(out)
        monkeypatch.setattr(filedialog,'askdirectory',drift_chooser)
        caplog.clear()
        app.output_export_button.invoke()
        root.update()
        assert errors and "專案來源已變更" in str(errors[-1]) and "重新開啟專案" in str(errors[-1]), errors
        assert "WIRE_PULL_SAVED_SOURCE_CHANGED" not in str(errors[-1])
        assert "WIRE_PULL_SAVED_SOURCE_CHANGED" in caplog.text
        assert original_dxf=={f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)
                              for f in out.glob('*.dxf')}
        destination.write_bytes(active_bytes)
        errors.clear()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(out))
        print('MAIN_EXPORT_SOURCE_DRIFT_REJECTED',flush=True)
        control.left_seal_enabled.set(False)
        control.left_seal_preview_button.invoke()
        assert control._left_seal_pending,control.status.get()
        control.left_seal_confirm_button.invoke()
        off=controller.committed_snapshot()['wire_pull_standard'][key]
        assert not off['enabled'] and off['default_placement']==row['default_placement']
        assert original_dxf=={f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)
                              for f in out.glob('*.dxf')}
        disabled=tmp_path/'off.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(disabled))
        app.project_file_menu.invoke(2)
        root.update()
        assert read_project(disabled)['snapshot']==controller.committed_snapshot()
        control=open_file(disabled)
        assert not control.left_seal_enabled.get() and control.left_seal_auto.get()
        assert original_dxf=={f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)
                              for f in out.glob('*.dxf')}
        assert path.read_bytes()==saved_bytes
        print('MAIN_OFF_SAVE_OPEN_AND_OLD_DXF_PASS',flush=True)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires Tk display')
def test_main_saved_seal_hole_defaults_keep_original_placement(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    from test_issue3508_right_cover_seal_pairs import _right_source
    base=_right_source()
    source,_=api.configure_wire_pull_right_cover_default_seal_pairs(
        base,expected_snapshot=base,identity=('box_body','right'),enabled=True,
        rail_offset_mm=105.,opposite_diagonal=True)
    path=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    data=path.read_bytes()
    errors=[]
    root=tk.Tk(); root.geometry('1400x900+0+0')
    root.report_callback_exception=lambda *a:errors.append(a)
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw:True)
    try:
        host=Phase6PrimaryApplication(root); root.update()
        app,controller=host.fold_designer_app,host.project_controller
        def opened(p):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(p))
            app.project_file_menu.invoke(0); root.update()
            if not app.parameter_settings_window.winfo_viewable():
                app.parameter_lock_button.invoke(); root.update()
            c=app._wire_pull_source_controls._hole_defaults_controls
            assert c.entries['anchor_near'].instate(['!disabled'])
            return c
        c=opened(path)
        def edit(c):
            c.fields['anchor_near'].set('110')
            c.anchor_face_vars['rear'].set(False)
            c.anchor_face_vars['lid'].set(True)
            assert c.preview_button.invoke()==1,c.status.get()
            root.update()
        edit(c)
        assert controller.committed_snapshot()==source
        c.cancel_button.invoke();root.update()
        assert controller.committed_snapshot()==source and not c._pending
        edit(c)
        c.confirm_button.invoke();root.update()
        candidate=controller.committed_snapshot()
        row=candidate['wire_pull_standard']
        assert row['options']['defaults']['anchor_near']==110.
        saved=row['right_flat_cover_seal_check']; prior=source['wire_pull_standard']['right_flat_cover_seal_check']
        assert saved['positions']==prior['positions'] and saved['default_placement']==prior['default_placement'] and saved['enabled']
        final=tmp_path/'final.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(final))
        app.project_file_menu.invoke(2);root.update()
        assert read_project(final)['snapshot']==candidate
        opened(final)
        out=tmp_path/'output';out.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(out))
        app.output_export_button.invoke();root.update()
        assert not errors,errors
        assert {f.stem for f in out.glob('*.dxf')}=={'box_body','head','tail','lid','right_flat_cover'}
        for f in out.glob('*.dxf'):
            doc=ezdxf.readfile(f)
            assert doc.units==4 and not doc.audit().errors
        assert path.read_bytes()==data
    finally:
        root.destroy()
