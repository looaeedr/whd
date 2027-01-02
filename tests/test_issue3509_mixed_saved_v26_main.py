"""True Main: open a saved qualified mixed source and export via its button."""
import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_mixed_strip_junction import _source
from tests.test_issue3509_mixed_formal_source import _rows

pytestmark = [pytest.mark.requires_tk_display,
    pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'), reason='requires native Tk display')]


def test_saved_v26_main_open_save_cancel_reopen_and_composed_export(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    strip, body = _rows(); base = _source()
    initial = Path(write_project(tmp_path/'ordinary.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':base}))
    olddir = tmp_path/'old'
    old = Path(next(iter(api.save_wire_pull_saved_project_dxf(initial, olddir,
        expected_source_sha256=sha256(initial.read_bytes()).hexdigest()).values())))
    old_doc=ezdxf.readfile(old); assert old_doc.units==4 and not old_doc.audit().errors
    old_state=(old.read_bytes(),old.stat().st_mtime_ns)
    checked,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,
        identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=strip)
    saved=api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(checked,expected_snapshot=checked,
        identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    source=Path(write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':saved}))
    saved_as=tmp_path/'saved-as.p6fold'; output=tmp_path/'formal.dxf'
    errors=[];callbacks=[];dialogs=[]
    root=tk.Tk();root.geometry('1500x1000+0+0');root.report_callback_exception=lambda *a:callbacks.append(a)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:dialogs.append(kw) or '')
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *a,**kw:None)
    for name in ('askyesno','askyesnocancel','askokcancel'):
        monkeypatch.setattr(messagebox,name,lambda *a,**kw:False)
    try:
        host=Phase6PrimaryApplication(root); root.update(); app=host.fold_designer_app; controller=host.project_controller
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(source))
        app.project_file_menu.invoke(0);root.update()
        assert not errors and not callbacks
        controls=app._wire_pull_source_controls
        assert controller.committed_snapshot()==saved
        assert len(app._phase6_committed_source_result.geometry.parts)==11
        assert controls.preview_button.instate(('disabled',))
        assert controls.strip_preview_button.instate(('disabled',))
        assert len(controls.mixed_strip_rows.get().split('; ')) == 16
        assert '箱身' in controls.mixed_strip_rows.get()
        assert '正式出圖' in controls.status.get()
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(saved_as))
        app.project_file_menu.invoke(2);root.update()
        assert read_project(saved_as)['snapshot']==saved
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(saved_as))
        app.project_file_menu.invoke(0);root.update()
        assert not errors and not callbacks and controller.committed_snapshot()==saved
        controls=app._wire_pull_source_controls
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:dialogs.append(kw) or '')
        app.output_export_button.invoke();root.update()
        assert dialogs and not errors and not output.exists()
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(old))
        app.output_export_button.invoke();root.update()
        assert (old.read_bytes(),old.stat().st_mtime_ns)==old_state
        actual=saved_as.read_bytes();saved_as.write_bytes(initial.read_bytes());dialogs.clear()
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:dialogs.append(kw) or str(output))
        app.output_export_button.invoke();root.update()
        assert errors and not dialogs and not output.exists()
        assert (old.read_bytes(),old.stat().st_mtime_ns)==old_state
        saved_as.write_bytes(actual);errors.clear()
        app.project_file_menu.invoke(0);root.update()
        assert not errors and controller.committed_snapshot()==saved
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(output))
        app.output_export_button.invoke();root.update()
        assert not errors and not callbacks
        doc=ezdxf.readfile(output);assert doc.units==4 and not doc.audit().errors
        assert (old.read_bytes(),old.stat().st_mtime_ns)==old_state

        formal_output = output.read_bytes(), output.stat().st_mtime_ns
        assert not controls.strip_remove_button.instate(('disabled',))
        controls.strip_remove_button.invoke(); root.update()
        assert controls._preview is not None and controller.committed_snapshot() == saved
        controls.strip_cancel_button.invoke(); root.update()
        assert controls._preview is None and controller.committed_snapshot() == saved
        assert len(app._phase6_committed_source_result.geometry.parts) == 11
        controls.strip_remove_button.invoke(); root.update()
        saved_as.write_bytes(actual + b'\n')
        controls.strip_confirm_button.invoke(); root.update()
        assert controller.committed_snapshot() == saved
        assert '來源已變更' in controls.status.get()
        saved_as.write_bytes(actual)
        source_state = saved_as.read_bytes(), saved_as.stat().st_mtime_ns
        controls.strip_confirm_button.invoke(); root.update()
        assert controller.committed_snapshot() == base
        assert len(app._phase6_committed_source_result.geometry.parts) == 4
        restored_path = tmp_path / 'restored.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(restored_path))
        app.project_file_menu.invoke(2); root.update()
        assert read_project(restored_path)['snapshot'] == base
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(restored_path))
        app.project_file_menu.invoke(0); root.update()
        assert controller.committed_snapshot() == base
        assert (saved_as.read_bytes(), saved_as.stat().st_mtime_ns) == source_state
        assert (old.read_bytes(), old.stat().st_mtime_ns) == old_state
        assert (output.read_bytes(), output.stat().st_mtime_ns) == formal_output
        assert not errors and not callbacks
    finally:
        root.destroy()


def test_saved_v26_pitch_rejection_is_localized_before_chooser(tmp_path, monkeypatch, caplog):
    from dataclasses import replace

    from ae_engine import WirePullBoxSpec
    from gui import Phase6PrimaryApplication

    spec = WirePullBoxSpec(637, 411, 223, 3., left_return_material_mm=25.)
    defaults = api.wire_pull_default_hole_options()
    options = replace(defaults, defaults=replace(defaults.defaults, fixed_pitch=50.),
                      fixed=False, seal=False, anchor=False)
    proposal = api.propose_wire_pull_holes(spec, options)
    proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=(80., 125., 180., 265.))
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    initial = Path(write_project(tmp_path / 'initial.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': base}))
    old = Path(next(iter(api.save_wire_pull_saved_project_dxf(
        initial, tmp_path / 'old', expected_source_sha256=sha256(initial.read_bytes()).hexdigest(),
    ).values())))
    assert not ezdxf.readfile(old).audit().errors
    previous = old.read_bytes(), old.stat().st_mtime_ns
    strip, body = _rows()
    checked, _ = api.confirm_wire_pull_left_mixed_u_strip_project_check(
        base, expected_snapshot=base, identity=('box_body', 'left'), seam_u=130., seam_v=195.,
        strip_thickness_mm=2., screw_rows=strip,
    )
    v26 = api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
        checked, expected_snapshot=checked, identity=('box_body', 'left'),
        body_screw_rows=body, manufacturing_confirmed=True,
    )
    source = Path(write_project(tmp_path / 'over-pitch.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': v26}))
    source_bytes = source.read_bytes(), source.stat().st_mtime_ns
    errors, dialogs, callbacks = [], [], []
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda *args: callbacks.append(args)
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kwargs: str(source))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kwargs: dialogs.append(kwargs) or str(old))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kwargs: dialogs.append(kwargs) or str(old.parent))
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kwargs: errors.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kwargs: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *args, **kwargs: None)
    for name in ('askyesno', 'askyesnocancel', 'askokcancel'):
        monkeypatch.setattr(messagebox, name, lambda *args, **kwargs: False)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callbacks and host.project_controller.committed_snapshot() == v26
        assert len(app._phase6_committed_source_result.geometry.parts) == 11
        app.output_export_button.invoke()
        root.update()
        assert not dialogs and not callbacks
        assert len(errors) == 1
        assert (old.read_bytes(), old.stat().st_mtime_ns) == previous
        assert (source.read_bytes(), source.stat().st_mtime_ns) == source_bytes
        assert '孔距' in errors[0][1] and 'WIRE_PULL_' not in errors[0][1], errors
        assert 'WIRE_PULL_MIXED_FORMAL_PITCH_EXCEEDED' in caplog.text
    finally:
        root.destroy()


def test_native_v26_hole_defaults_keep_confirmed_pairs_and_envelope(tmp_path,monkeypatch):
    from gui import Phase6PrimaryApplication
    strip,body=_rows();base=_source()
    checked,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,
        identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=strip)
    source=api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(checked,expected_snapshot=checked,
        identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    path=write_project(tmp_path/'old.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    original=path.read_bytes();errors=[];root=tk.Tk()
    root.report_callback_exception=lambda *a:errors.append(a)
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('expected one composed DXF'))
    try:
        host=Phase6PrimaryApplication(root);root.update();app=host.fold_designer_app
        def opened(p):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(p))
            app.project_file_menu.invoke(0);root.update()
            if not app.parameter_settings_window.winfo_viewable():
                app.parameter_lock_button.invoke();root.update()
            c=app._wire_pull_source_controls._hole_defaults_controls
            assert c.entries['anchor_near'].instate(['!disabled'])
            return c
        c=opened(path);dims=app._phase6_committed_source_dimensions
        def preview():
            c.fields['anchor_near'].set('110')
            c.anchor_face_vars['rear'].set(False);c.anchor_face_vars['lid'].set(True)
            assert c.preview_button.invoke()==1,c.status.get()
            root.update()
        preview()
        assert host.project_controller.committed_snapshot()==source
        assert c.cancel_button.invoke()==1,c.status.get()
        root.update()
        assert host.project_controller.committed_snapshot()==source
        preview()
        assert c.confirm_button.invoke()==1,c.status.get()
        root.update()
        candidate=host.project_controller.committed_snapshot()
        row=candidate['wire_pull_standard']
        assert row['version']==26 and row['options']['defaults']['anchor_near']==110.
        assert row['left_mixed_u_strip_manufacturing']['body_screw_rows']==source['wire_pull_standard']['left_mixed_u_strip_manufacturing']['body_screw_rows']
        assert app._phase6_committed_source_dimensions==dims
        assert len(app._phase6_committed_source_result.geometry.parts)==11
        dest=tmp_path/'new.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(dest))
        app.project_file_menu.invoke(2);root.update()
        assert read_project(dest)['snapshot']==candidate
        opened(dest)
        out=tmp_path/'one.dxf'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(out))
        app.output_export_button.invoke();root.update()
        assert not errors,errors
        doc=ezdxf.readfile(out);assert doc.units==4 and not doc.audit().errors
        assert path.read_bytes()==original
    finally:
        root.destroy()
