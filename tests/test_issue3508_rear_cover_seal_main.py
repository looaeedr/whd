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
def test_main_rear_seal_confirm_cancel_open_formal_and_disabled(tmp_path, monkeypatch):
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
        assert 'WIRE_PULL_SAVED_SOURCE_CHANGED' in str(issues),issues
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
