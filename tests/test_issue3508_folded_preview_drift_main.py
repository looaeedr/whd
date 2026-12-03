import os,sys,tkinter as tk
from hashlib import sha256
from tkinter import filedialog,messagebox
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import read_project,write_project,PROJECT_SCHEMA
from tests.test_issue3508_wire_pull_part_fold_inputs import _source

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_fold_preview_rejects_changed_inputs_and_project_switch(tmp_path,monkeypatch):
    import gui
    base=_source(WirePullBoxSpec(637,411,223,3))
    other=_source(WirePullBoxSpec(647,411,223,3))
    path=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    otherpath=write_project(tmp_path/'other.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':other})
    raw=path.read_bytes();other_raw=otherpath.read_bytes()
    out=tmp_path/'old';out.mkdir();receipt=api.inspect_wire_pull_saved_export(path)
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    def fp(): return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}
    old=fp();errors=[];pickers=[];callbacks=[];root=tk.Tk()
    root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **k:pickers.append(True) or str(out))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();designer=host.fold_designer_app;controller=host.project_controller
        def open_(target):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(target))
            designer.project_file_menu.invoke(0);root.update()
            return designer._wire_pull_source_controls
        control=open_(path)
        values=dict(face='left',edge='u_min',axis='X',angle='-90',relation='OVERLAY',fold_length='19',core_length='160',span='83',thickness='2.6')
        def fill():
            for key,value in values.items():control.fold_check_fields[key].set(value)
        fill()
        for field,changed in (('fold_length','20'),('angle','90')):
            control.fold_add_preview_button.invoke();root.update()
            assert control._fold_check_pending is not None
            control.fold_check_fields[field].set(changed)
            control.fold_confirm_button.invoke();root.update()
            assert controller.committed_snapshot()==base and '重新預覽' in control.status.get()
            assert path.read_bytes()==raw and fp()==old
            control.fold_cancel_button.invoke();root.update()
            assert controller.committed_snapshot()==base and control._fold_check_pending is None
            fill()
        control.fold_add_preview_button.invoke();root.update()
        assert control._fold_check_pending is not None
        assert 'left-folded-cover' in {p.part_key for p in designer._phase6_committed_source_result.geometry.parts}
        control=open_(otherpath)
        assert controller.committed_snapshot()==other and control._fold_check_pending is None
        assert 'left-folded-cover' not in {p.part_key for p in designer._phase6_committed_source_result.geometry.parts}
        control.fold_confirm_button.invoke();root.update()
        assert controller.committed_snapshot()==other
        control.fold_remove_preview_button.invoke();root.update()
        assert controller.committed_snapshot()==other and control._fold_check_pending is None
        assert path.read_bytes()==raw and otherpath.read_bytes()==other_raw and fp()==old
        fill();control.fold_add_preview_button.invoke();root.update()
        assert control._fold_check_pending is not None and controller.committed_snapshot()==other
        control.fold_confirm_button.invoke();root.update();saved=controller.committed_snapshot()
        assert saved['wire_pull_standard']['version']==8 and saved['wire_pull_standard']['spec']['width']==647
        assert saved['wire_pull_standard']['manual']==other['wire_pull_standard']['manual']
        saveas=tmp_path/'new-fold.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **k:str(saveas))
        designer.project_file_menu.invoke(2);root.update();assert read_project(saveas)['snapshot']==saved
        with pytest.raises(ValueError,match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
            api.inspect_wire_pull_saved_export(saveas)
        with pytest.raises(ValueError,match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
            api.save_wire_pull_saved_project_dxf(saveas,out,expected_source_sha256=sha256(saveas.read_bytes()).hexdigest(),overwrite=True)
        assert fp()==old
        control=open_(saveas);assert controller.committed_snapshot()==saved
        designer.output_export_button.invoke();root.update()
        assert errors and 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' in errors[-1][1] and not pickers
        assert path.read_bytes()==raw and otherpath.read_bytes()==other_raw and fp()==old and not callbacks
    finally:root.destroy()
