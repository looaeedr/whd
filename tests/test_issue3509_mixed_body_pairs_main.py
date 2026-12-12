"""Operator-entered body pairs bind to the saved mixed source in true Main."""
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA,read_project,write_project
from tests.test_issue3509_left_mixed_strip_junction import _source
from tests.test_issue3509_mixed_formal_source import _rows

pytestmark=[pytest.mark.requires_tk_display,pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires native Tk display')]


def test_main_v25_explicit_body_pairs_confirmation_cancel_and_stale(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    strip,body=_rows();base=_source()
    source,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=strip)
    path=Path(write_project(tmp_path/'v25.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source}))
    original=path.read_bytes(); target=tmp_path/'v26.p6fold'
    root=tk.Tk();root.geometry('1500x1000+0+0');errors=[];callbacks=[]
    root.report_callback_exception=lambda *args:callbacks.append(args)
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
    monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(target))
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'askyesnocancel',lambda *a,**kw:False)
    monkeypatch.setattr(messagebox,'askokcancel',lambda *a,**kw:False)
    try:
        host=Phase6PrimaryApplication(root);root.update();app=host.fold_designer_app
        app.project_file_menu.invoke(0);root.update(); editor=app._wire_pull_mixed_body_pairs_controls
        assert not errors and not callbacks and host.project_controller.committed_snapshot()==source
        assert editor.rows.get()==''
        text='; '.join(','.join(map(str,(r['group_id'],r['cover_id'][-1],r['host_u'],r['host_v'],r['cover_slot_width_mm'],r['cover_slot_length_mm'],r['cover_slot_rotation_deg'],r['strip_diameter_mm']))) for r in body)
        editor.entry.insert(0,text)
        monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw:False)
        editor.button.invoke();root.update()
        assert host.project_controller.committed_snapshot()==source and path.read_bytes()==original
        def stale(*a,**kw):
            path.write_bytes(original+b'\n'); return True
        monkeypatch.setattr(messagebox,'askyesno',stale)
        editor.button.invoke();root.update()
        assert host.project_controller.committed_snapshot()==source
        assert '來源已變更' in editor.status.get()
        assert 'WIRE_PULL' not in editor.status.get()
        path.write_bytes(original)
        monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw:True)
        editor.button.invoke();root.update()
        committed=host.project_controller.committed_snapshot()
        assert committed['wire_pull_standard']['version']==26,editor.status.get()
        assert len(committed['wire_pull_standard']['left_mixed_u_strip_manufacturing']['body_screw_rows'])==12
        assert len(app._phase6_committed_source_result.geometry.parts)==11
        assert path.read_bytes()==original and not errors and not callbacks
        app.project_file_menu.invoke(2);root.update()
        assert read_project(target)['snapshot']==committed
    finally:
        root.destroy()


def test_diagnostics_are_chinese_and_raw_codes_stay_in_log(caplog):
    from gui_modules.application.wire_pull_mixed_body_pairs_controls import _diagnostic
    cases = (
        (ValueError('WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED'), '來源已變更'),
        (ValueError('WIRE_PULL_MIXED_PAIR_ROWS_INVALID'), '配對孔'),
        (ValueError('invalid numeric input'), '無法確認'),
        (RuntimeError('INTERNAL_UNEXPECTED_SECRET'), '無法確認'),
    )
    for error, expected in cases:
        visible = _diagnostic(error)
        assert expected in visible and str(error) not in visible
    assert 'WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED' in caplog.text
    assert 'INTERNAL_UNEXPECTED_SECRET' in caplog.text


def test_main_leaves_pair_controls_on_family_switch_and_reopens(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    strip,_=_rows();base=_source()
    source,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=strip)
    path=Path(write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source}))
    root=tk.Tk();root.geometry('1500x1000+0+0'); errors=[]; callbacks=[]
    root.report_callback_exception=lambda *args:callbacks.append(args)
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
    for name in ('showerror','showinfo','showwarning'):
        monkeypatch.setattr(messagebox,name,lambda *a,**kw:errors.append(a))
    for name in ('askyesno','askyesnocancel','askokcancel'):
        monkeypatch.setattr(messagebox,name,lambda *a,**kw:False)
    try:
        host=Phase6PrimaryApplication(root);root.update();app=host.fold_designer_app
        app.project_file_menu.invoke(0);root.update()
        previous=app._wire_pull_mixed_body_pairs_controls
        previous.entry.insert(0,'舊資料')
        app.baseline_model_var.set('受電箱');root.update()
        assert app._wire_pull_mixed_body_pairs_controls is None
        assert not previous.frame.winfo_exists()
        app.project_file_menu.invoke(0);root.update()
        current=app._wire_pull_mixed_body_pairs_controls
        assert current is not previous and current.source_controls is app._wire_pull_source_controls
        assert current.rows.get()=='' and current.frame.winfo_exists()
        assert host.project_controller.committed_snapshot()==source and not errors and not callbacks
    finally:
        root.destroy()
