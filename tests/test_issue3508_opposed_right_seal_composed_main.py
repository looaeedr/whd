"""Existing Main: saved opposed CHECK to a separately saved, one-file DXF."""
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_opposed_right_seal_check import _checked_both


@pytest.mark.requires_tk_display
def test_opposed_right_seal_main_exports_only_after_confirm_and_reopen(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    checked = _checked_both()
    check_file = write_project(tmp_path/'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': checked})
    check_state = (check_file.read_bytes(), check_file.stat().st_mtime_ns)
    formal_file, output = tmp_path/'formal.p6fold', tmp_path/'formal.dxf'
    active, choices, errors, callbacks = [check_file], [], [], []

    def save_choice(**kw):
        path = output if 'DXF' in kw.get('title', '') else formal_file
        choices.append(path)
        return str(path)

    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(active[0]))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', save_choice)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('正式合圖應使用單檔對話框'))
    monkeypatch.setattr(messagebox, 'askyesno', lambda *_, **__: pytest.fail('封印不應跳第二次確認'))
    monkeypatch.setattr(messagebox, 'showerror', lambda _, msg, **__: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_, **__: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *_, **__: None)
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *a: callbacks.append(str(a[-1]))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert controller.committed_snapshot() == checked
        assert not hasattr(controls, 'opposed_seal_formal_confirm_button')
        controls.left_seal_offset.set('106')
        assert not controls.left_seal_confirm_button.invoke()
        assert controller.committed_snapshot() == checked and not choices
        controls.left_seal_offset.set('105')
        before = designer._phase6_committed_source_result.geometry
        designer.output_export_button.invoke()
        root.update()
        assert errors and '不能輸出正式 DXF' in errors.pop()
        assert not choices
        assert controls.left_seal_confirm_button.invoke(), (controls.status.get(), callbacks)
        root.update()
        formal = controller.committed_snapshot()
        assert formal['wire_pull_standard']['version'] == 29
        assert not hasattr(controls, 'opposed_seal_formal_confirm_button')
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(formal_file)['snapshot'] == formal
        active[0] = formal_file
        epoch = controller.project_load_epoch
        designer.project_file_menu.invoke(0)
        root.update()
        assert controller.project_load_epoch > epoch
        assert controller.committed_snapshot() == formal
        after = designer._phase6_committed_source_result.geometry
        assert after == before
        designer.output_export_button.invoke()
        root.update()
        assert not errors and not callbacks, (errors, callbacks)
        assert choices == [formal_file, output] and list(tmp_path.glob('*.dxf')) == [output]
        doc = ezdxf.readfile(output)
        assert len(after.parts) == 6 and doc.units == 4 and not doc.audit().has_errors
        assert (check_file.read_bytes(), check_file.stat().st_mtime_ns) == check_state
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_main_opposed_seal_hole_defaults_preserve_confirmed_scope(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    checked=_checked_both()
    formal=api.confirm_wire_pull_opposed_right_seal_manufacturing_source(
        checked,expected_snapshot=checked,identity=('box_body','right'),manufacturing_confirmed=True)
    check_path=write_project(tmp_path/'check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':checked})
    formal_path=write_project(tmp_path/'formal.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':formal})
    original=check_path.read_bytes(),formal_path.read_bytes()
    root=tk.Tk();root.geometry('1600x1050+0+0')
    errors,callbacks,choices=[],[],[]
    root.report_callback_exception=lambda *a:callbacks.append(str(a[-1]))
    monkeypatch.setattr(messagebox,'showerror',lambda _,msg,**kw:errors.append(msg))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('六件合圖應走單檔'))
    output=tmp_path/'result.dxf';destination=tmp_path/'edited.p6fold'
    def choose(**kw):
        p=output if 'DXF' in kw.get('title','') else destination
        choices.append(p);return str(p)
    monkeypatch.setattr(filedialog,'asksaveasfilename',choose)
    try:
        host=Phase6PrimaryApplication(root);root.update()
        app,controller=host.fold_designer_app,host.project_controller
        def open_file(p):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(p))
            app.project_file_menu.invoke(0);root.update()
            if not app.parameter_settings_window.winfo_viewable():
                app.parameter_lock_button.invoke();root.update()
            controls=app._wire_pull_source_controls._hole_defaults_controls
            assert controls.entries['anchor_near'].instate(['!disabled'])
            assert not callbacks,callbacks
            return controls
        def preview(c):
            c.fields['anchor_near'].set('110')
            c.anchor_face_vars['rear'].set(False)
            c.anchor_face_vars['lid'].set(True)
            assert c.preview_button.invoke()==1,c.status.get()
            root.update()
        c=open_file(check_path);preview(c)
        assert controller.committed_snapshot()==checked
        assert c.cancel_button.invoke()==1,c.status.get()
        assert controller.committed_snapshot()==checked
        preview(c);c.confirm_button.invoke();root.update()
        assert controller.committed_snapshot()['wire_pull_standard']['version']==28
        app.output_export_button.invoke();root.update()
        assert errors and '不能輸出正式 DXF' in errors.pop() and not choices
        c=open_file(formal_path);preview(c)
        assert controller.committed_snapshot()==formal
        c.confirm_button.invoke();root.update()
        candidate=controller.committed_snapshot()
        assert candidate['wire_pull_standard']['version']==29
        row=candidate['wire_pull_standard']['opposed_right_seal_check']
        assert row['positions']==formal['wire_pull_standard']['opposed_right_seal_check']['positions']
        assert candidate['wire_pull_standard']['options']['defaults']['anchor_near']==110.
        app.project_file_menu.invoke(2);root.update()
        assert read_project(destination)['snapshot']==candidate
        open_file(destination)
        app.output_export_button.invoke();root.update()
        assert not errors and not callbacks,(errors,callbacks)
        assert choices==[destination,output]
        doc=ezdxf.readfile(output)
        assert doc.units==4 and not doc.audit().has_errors
        assert (check_path.read_bytes(),formal_path.read_bytes())==original
    finally:
        root.destroy()
