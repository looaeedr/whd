"""True Main for the optional seal on one confirmed rear/box pair."""
import os
import sys
import tkinter as tk
from hashlib import sha256
from tkinter import filedialog, messagebox

import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import read_project
from tests.test_issue3508_rear_cover_seal_project import _assert_only_rear_seals_added
from tests.test_issue3508_rear_fixed_pairs_main_gui import (
    V3_FIXTURE, _open_main_project, _save_as_main_project,
)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires Tk display')
def test_main_rear_seal_confirm_cancel_open_formal_and_disabled(tmp_path, monkeypatch, caplog):
    from gui import Phase6PrimaryApplication

    path = tmp_path/'v3.p6fold'
    original_bytes = V3_FIXTURE.read_bytes()
    path.write_bytes(original_bytes)
    base = read_project(path)['snapshot']
    receipt = api.inspect_wire_pull_saved_export(path)
    out = tmp_path/'formal'
    baseline = api.save_wire_pull_saved_project_dxf(path, out, expected_source_sha256=receipt.source_sha256)
    destination = tmp_path/'with-seals'
    destination.mkdir()

    def signature(folder=out):
        return {f.name: (sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns)
                for f in folder.glob('*.dxf')}

    old = signature()
    assert len(old) == len(receipt.part_keys)
    issues, picker, callbacks = [], [], []
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: issues.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *args, **kw: True)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: picker.append(kw) or str(destination))
    root = tk.Tk()
    root.report_callback_exception = lambda *args: callbacks.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        app, controller = host.fold_designer_app, host.project_controller
        _open_main_project(app, root, monkeypatch, path)
        assert not callbacks and not issues, (callbacks, issues)
        control = app._wire_pull_source_controls
        assert control._left_seal_frame.cget('text') == '後蓋封印孔'
        assert control._left_seal_frame.winfo_manager() and control._seal_rear_rail.winfo_manager()
        assert not control.left_seal_enabled.get() and not control.left_seal_offset.get()

        def set_recipe():
            control.left_seal_enabled.set(True)
            control.rear_seal_rail.set('水平')
            control.left_seal_offset.set('16')
            control.left_seal_flip.set(True)

        set_recipe()
        control.left_seal_preview_button.invoke()
        assert control._left_seal_pending, control.status.get()
        control.rear_seal_rail.set('垂直')
        control.left_seal_confirm_button.invoke()
        assert '重新預覽' in control.status.get(), control.status.get()
        assert controller.committed_snapshot() == base
        control.left_seal_cancel_button.invoke()
        assert control._left_seal_pending is None and controller.committed_snapshot() == base
        set_recipe()
        control.left_seal_preview_button.invoke()
        control.left_seal_confirm_button.invoke()
        sealed = controller.committed_snapshot()
        assert sealed['wire_pull_standard']['version'] == 15, control.status.get()
        checked = tmp_path/'checked.p6fold'
        _save_as_main_project(app, root, monkeypatch, checked)
        assert read_project(checked)['snapshot'] == sealed
        _open_main_project(app, root, monkeypatch, checked)
        control = app._wire_pull_source_controls
        assert control.rear_seal_rail.get() == '水平' and float(control.left_seal_offset.get()) == 16
        assert control.left_seal_flip.get() and control.left_seal_enabled.get()
        assert not control._committed_result.diagnostics.warnings
        app.output_export_button.invoke()
        root.update()
        assert len(picker)==1 and not issues, issues
        _assert_only_rear_seals_added({key:destination/(key+'.dxf') for key in baseline},baseline)
        new_state=signature(destination)
        assert signature() == old
        active_bytes=checked.read_bytes()

        def drift_chooser(**kwargs):
            checked.write_bytes(active_bytes+b'\n')
            return str(destination)

        monkeypatch.setattr(filedialog,'askdirectory',drift_chooser)
        app.output_export_button.invoke()
        root.update()
        assert '來源已變更' in str(issues) and '重新開啟專案' in str(issues), issues
        assert 'WIRE_PULL_SAVED_SOURCE_CHANGED' not in str(issues)
        assert 'WIRE_PULL_SAVED_SOURCE_CHANGED' in caplog.text
        assert signature(destination)==new_state and signature()==old
        checked.write_bytes(active_bytes)
        issues.clear()

        control.left_seal_enabled.set(False)
        control.left_seal_preview_button.invoke()
        assert control._left_seal_pending, control.status.get()
        control.left_seal_confirm_button.invoke()
        disabled = controller.committed_snapshot()['wire_pull_standard']['rear_flat_cover_seal_check']
        assert disabled['enabled'] is False and disabled['rail_offset_mm']==16,control.status.get()
        removed = tmp_path/'off.p6fold'
        _save_as_main_project(app, root, monkeypatch, removed)
        _open_main_project(app, root, monkeypatch, removed)
        control=app._wire_pull_source_controls
        assert not control.left_seal_enabled.get() and float(control.left_seal_offset.get())==16
        assert api.inspect_wire_pull_saved_export(removed).manufacturing_blocker is None
        control.left_seal_remove_button.invoke()
        assert control._left_seal_pending,control.status.get()
        control.left_seal_confirm_button.invoke()
        assert controller.committed_snapshot() == base,control.status.get()
        assert path.read_bytes() == original_bytes and signature() == old
        assert signature(destination)==new_state
        assert not callbacks and not issues, (callbacks, issues)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires Tk display')
def test_main_rear_seal_blank_uses_saved_project_default(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    from phase6_project_file import PROJECT_SCHEMA, write_project

    original_bytes = V3_FIXTURE.read_bytes()
    source = read_project(V3_FIXTURE)['snapshot']
    defaults = dict(source['wire_pull_standard']['options']['defaults'], seal_offset=110.)
    _, edited = api.propose_wire_pull_hole_defaults(
        source, expected_snapshot=source, defaults=defaults)
    path = write_project(tmp_path/'v3-default110.p6fold',
                         {'schema':PROJECT_SCHEMA,'snapshot':edited})
    saved_bytes = path.read_bytes()
    expected = api.configure_wire_pull_rear_flat_cover_seal_pairs(
        edited, expected_snapshot=edited, identity=('box_body','rear'),
        rail_direction='vertical', rail_offset_mm=110., opposite_diagonal=False)
    issues, callbacks = [], []
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: issues.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *args, **kw: True)
    root = tk.Tk()
    root.report_callback_exception = lambda *args: callbacks.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        app, controller = host.fold_designer_app, host.project_controller
        _open_main_project(app, root, monkeypatch, path)
        control = app._wire_pull_source_controls
        assert not control.left_seal_offset.get()
        control.left_seal_enabled.set(True)
        control.rear_seal_rail.set('垂直')
        control.left_seal_flip.set(False)
        control.left_seal_preview_button.invoke()
        assert control._left_seal_pending, control.status.get()
        assert controller.committed_snapshot() == edited
        control.left_seal_confirm_button.invoke()
        assert controller.committed_snapshot() == expected, control.status.get()
        saved = tmp_path/'sealed.p6fold'
        _save_as_main_project(app, root, monkeypatch, saved)
        _open_main_project(app, root, monkeypatch, saved)
        assert read_project(saved)['snapshot'] == expected
        assert float(app._wire_pull_source_controls.left_seal_offset.get()) == 110.
        assert api.inspect_wire_pull_saved_export(saved).manufacturing_blocker is None
        assert path.read_bytes() == saved_bytes and V3_FIXTURE.read_bytes() == original_bytes
        assert not callbacks and not issues, (callbacks,issues)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires Tk display')
def test_main_saved_v15_defaults_preserve_seal_reopen_and_formal_dxf(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    from phase6_project_file import PROJECT_SCHEMA, write_project
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector

    v3 = read_project(V3_FIXTURE)['snapshot']
    source = api.configure_wire_pull_rear_flat_cover_seal_pairs(
        v3, expected_snapshot=v3, identity=('box_body','rear'),
        rail_direction='horizontal', rail_offset_mm=16, opposite_diagonal=True)
    path = write_project(tmp_path/'old-v15.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':source})
    original_bytes = path.read_bytes()
    receipt = api.inspect_wire_pull_saved_export(path)
    old_dir = tmp_path/'old-formal'
    api.save_wire_pull_saved_project_dxf(path, old_dir, expected_source_sha256=receipt.source_sha256)
    fingerprint = lambda: {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
                           for p in old_dir.glob('*.dxf')}
    before = fingerprint()
    assert len(before) == 5
    errors, pickers = [], []
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    root.report_callback_exception = lambda *args: errors.append(args)
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw: errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw: None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw: True)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        app, controller = host.fold_designer_app, host.project_controller
        _open_main_project(app,root,monkeypatch,path)
        if not app.parameter_settings_window.winfo_viewable():
            app.parameter_lock_button.invoke()
            root.update()
        controls = app._wire_pull_source_controls._hole_defaults_controls
        assert controls.frame.winfo_viewable() and controls.entries['anchor_near'].instate(['!disabled'])
        def edit():
            controls.fields['anchor_near'].set('110')
            controls.anchor_face_vars['rear'].set(False)
            controls.anchor_face_vars['lid'].set(True)
        edit()
        assert controls.preview_button.invoke() == 1, controls.status.get()
        root.update()
        assert controls._pending and controller.committed_snapshot() == source
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kwargs: pickers.append(kwargs) or str(old_dir))
        app.output_export_button.invoke()
        root.update()
        assert not pickers and errors and fingerprint() == before
        errors.clear()
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source and not controls._pending
        assert controls.anchor_face_vars['rear'].get() and not controls.anchor_face_vars['lid'].get()
        edit()
        assert controls.preview_button.invoke() == 1, controls.status.get()
        controls.confirm_button.invoke()
        root.update()
        assert not errors, errors
        candidate = controller.committed_snapshot()
        row = candidate['wire_pull_standard']
        assert row['version'] == 15 and row['rear_flat_cover_seal_check']['enabled']
        assert row['rear_flat_cover_seal_check']['rail_offset_mm'] == 16
        assert row['rear_fixed_holes'] == source['wire_pull_standard']['rear_fixed_holes']
        assert row['options']['defaults']['anchor_near'] == 110.
        assert row['options']['anchor_faces'] == [['lid','outer']]
        saved = tmp_path/'updated-v15.p6fold'
        _save_as_main_project(app,root,monkeypatch,saved)
        _open_main_project(app,root,monkeypatch,saved)
        assert controller.committed_snapshot() == candidate == read_project(saved)['snapshot']
        restored = app._wire_pull_source_controls._hole_defaults_controls
        assert restored.anchor_face_vars['lid'].get() and not restored.anchor_face_vars['rear'].get()
        new_dir=tmp_path/'new-formal'
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kwargs: str(new_dir))
        app.output_export_button.invoke()
        root.update()
        assert not errors, errors
        assert {p.name for p in new_dir.glob('*.dxf')} == set(before)
        def tags(p):
            doc=ezdxf.readfile(p)
            assert doc.units == 4 and not doc.audit().errors
            return sorted(repr([(t.code,t.value) for t in TagCollector.dxftags(e)
                                if t.code not in (5,330)]) for e in doc.modelspace())
        assert {p.stem for p in new_dir.glob('*.dxf') if tags(p) != tags(old_dir/p.name)} == {'box_body','lid'}
        assert path.read_bytes() == original_bytes and fingerprint() == before
    finally:
        root.destroy()
