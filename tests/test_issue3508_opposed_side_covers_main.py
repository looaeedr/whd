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
