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
def test_main_left_cover_seals_preview_save_export_and_disable(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    spec=WirePullBoxSpec(637,411,223,3)
    bare=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    base=api.edit_wire_pull_left_flat_cover_source(bare,enabled=True,cover_thickness_mm=3)
    original=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    original_bytes=original.read_bytes()
    out=tmp_path/'formal'
    out.mkdir()
    receipt=api.inspect_wire_pull_saved_export(original)
    baseline=api.save_wire_pull_saved_project_dxf(original,tmp_path/'before',
        expected_source_sha256=receipt.source_sha256)
    errors=[]
    callbacks=[]
    root=tk.Tk()
    root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**_k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *_a,**_k:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *_a,**_k:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **_k:str(out))
    try:
        host=Phase6PrimaryApplication(root);root.update()
        designer=host.fold_designer_app
        controller=host.project_controller

        def open_(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **_k:str(path))
            designer.project_file_menu.invoke(0);root.update()
            return designer._wire_pull_source_controls

        control=open_(original)
        assert control._left_seal_frame.winfo_manager() and controller.committed_snapshot()==base
        control.left_seal_enabled.set(True)
        control.left_seal_positions.set('A,45,105; B,193,311')
        control.left_seal_preview_button.invoke();root.update()
        assert control._left_seal_pending and controller.committed_snapshot()==base,(control.status.get(),callbacks)
        control.left_seal_positions.set('A,45,107; B,193,311')
        control.left_seal_confirm_button.invoke();root.update()
        assert '重新預覽' in control.status.get() and controller.committed_snapshot()==base
        control.left_seal_cancel_button.invoke();root.update()
        assert controller.committed_snapshot()==base and not control._left_seal_pending
        control.left_seal_enabled.set(True)
        control.left_seal_positions.set('A,45,105; B,193,311')
        control.left_seal_preview_button.invoke();root.update()
        control.left_seal_confirm_button.invoke();root.update()
        confirmed=controller.committed_snapshot()
        assert confirmed['wire_pull_standard']['version']==12,(control.status.get(),callbacks)
        assert confirmed['wire_pull_standard']['left_flat_cover_seal_check']['enabled']
        saved=tmp_path/'sealed.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **_k:str(saved))
        designer.project_file_menu.invoke(2);root.update()
        assert read_project(saved)['snapshot']==confirmed
        control=open_(saved)
        assert controller.committed_snapshot()==confirmed and control.left_seal_enabled.get()
        designer.output_export_button.invoke();root.update()
        assert not callbacks and not errors,(callbacks,errors)
        def circles(path,radius):
            doc=ezdxf.readfile(path)
            assert doc.header['$INSUNITS']==4 and not doc.audit().errors
            return Counter(tuple(e.dxf.center)[:2] for e in doc.modelspace().query('CIRCLE')
                           if float(e.dxf.radius)==radius and e.dxf.layer=='CUTTING')
        for key,radius in (('box_body',6.5),('left_flat_cover',8)):
            old=circles(baseline[key],radius)
            new=circles(out/(key+'.dxf'),radius)
            assert not old-new and sum((new-old).values())==2
        control.left_seal_enabled.set(False)
        control.left_seal_preview_button.invoke();root.update()
        control.left_seal_confirm_button.invoke();root.update()
        assert not controller.committed_snapshot()['wire_pull_standard']['left_flat_cover_seal_check']['enabled']
        assert original.read_bytes()==original_bytes and not callbacks and not errors
    finally:
        root.destroy()


