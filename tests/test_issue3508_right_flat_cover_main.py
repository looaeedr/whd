import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def fingerprints(paths):
    return {str(p):(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in paths}


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'), reason='requires native Tk or X display')
@pytest.mark.parametrize('with_opening', (False,True))
def test_main_right_cover_save_open_export_withdraw(tmp_path, monkeypatch, with_opening):
    import gui
    import ezdxf
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    proposal=api.propose_wire_pull_holes(spec)
    bare=api.build_wire_pull_project_snapshot(spec,proposal)
    if with_opening:
        proposal=api.set_wire_pull_right_opening(proposal,flat_bounds=(900,100,960,150))
    source=api.build_wire_pull_project_snapshot(spec,proposal)
    project=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    source_bytes=project.read_bytes()
    old_project=write_project(tmp_path/'old.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':bare})
    old_dir=tmp_path/'old-dxf'; old_dir.mkdir()
    old_receipt=api.inspect_wire_pull_saved_export(old_project)
    api.save_wire_pull_saved_project_dxf(old_project,old_dir,expected_source_sha256=old_receipt.source_sha256)
    old_files=fingerprints(old_dir.glob('*.dxf'))
    output=tmp_path/'output'; output.mkdir()
    root=tk.Tk(); errors=[]; messages=[]; pickers=[]
    root.report_callback_exception=lambda *_args: errors.append(_args[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *args,**kw: messages.append(args))
    monkeypatch.setattr(messagebox,'showinfo',lambda *args,**kw: None)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw: pickers.append(True) or str(output))
    try:
        host=gui.Phase6PrimaryApplication(root); root.update()
        designer,controller=host.fold_designer_app,host.project_controller
        def open_main(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            designer.project_file_menu.invoke(0); root.update()
            return designer._wire_pull_source_controls
        controls=open_main(project)
        if not designer.parameter_settings_window.winfo_viewable():
            designer.parameter_lock_button.invoke()
            root.update()
        assert controls.right_cover_button.winfo_viewable()
        controls.right_cover_enabled.set(True); controls.right_cover_thickness.set('4')
        assert controls.preview_button.invoke(), controls.status.get(); root.update()
        assert controller.committed_snapshot()==source and project.read_bytes()==source_bytes
        geometry=controls._preview[2].geometry
        assert api.pick_wire_pull_selectable_face(geometry,(330,0,0),(-1,0,0))==('box_body','right')
        assert tuple(hi-lo for lo,hi in triangle_bounds(tuple(t for p in geometry.parts for t in p.formed_world_triangles)))==(641,411,223)
        controls.cancel_button.invoke(); root.update()
        assert controller.committed_snapshot()==source and project.read_bytes()==source_bytes
        if with_opening:
            controls.right_cover_enabled.set(True); controls.right_cover_thickness.set('4')
            assert controls.preview_button.invoke(), controls.status.get(); root.update()
            drifted,_=api.restore_wire_pull_project_snapshot(source)
            drifted=api.set_wire_pull_right_opening(drifted,flat_bounds=(905,100,965,150))
            changed=api.build_wire_pull_project_snapshot(drifted.spec,drifted)
            controller.confirm_designer(changed)
            assert not controls.confirm_button.invoke(); root.update()
            assert 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE' in controls.status.get()
            assert controller.committed_snapshot()==changed and project.read_bytes()==source_bytes
            controls=open_main(project)
        controls.right_cover_enabled.set(True); controls.right_cover_thickness.set('4')
        assert controls.preview_button.invoke(), controls.status.get(); root.update()
        assert controls.confirm_button.invoke(), controls.status.get(); root.update()
        installed=api.edit_wire_pull_right_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
        assert controller.committed_snapshot()==installed
        designer.project_file_menu.invoke(1); root.update()
        assert read_project(project)['snapshot']==installed
        saved=tmp_path/'saved-as.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(saved))
        designer.project_file_menu.invoke(2); root.update()
        assert read_project(saved)['snapshot']==installed
        controls=open_main(saved)
        assert controls.right_cover_enabled.get()
        assert api.project_wire_pull_opening_controls(installed)[1][1]==((900,100,960,150) if with_opening else None)
        designer.output_export_button.invoke(); root.update()
        assert pickers and (output/'right_flat_cover.dxf').is_file(), messages
        receipt=api.inspect_wire_pull_saved_export(saved)
        files={p.stem:p for p in output.glob('*.dxf')}
        assert set(files)==set(receipt.part_keys)
        for path in files.values():
            doc=ezdxf.readfile(path); assert doc.header['$INSUNITS']==4 and not doc.audit().errors
        assert fingerprints(old_dir.glob('*.dxf'))==old_files
        controls.right_cover_enabled.set(False)
        assert controls.confirm_button.invoke(), controls.status.get(); root.update()
        assert controller.committed_snapshot()==source
        removed=tmp_path/'removed.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(removed))
        designer.project_file_menu.invoke(2); root.update()
        assert read_project(removed)['snapshot']==source
        controls=open_main(removed)
        assert not controls.right_cover_enabled.get() and not errors
        assert fingerprints(old_dir.glob('*.dxf'))==old_files
    finally:
        root.destroy()
