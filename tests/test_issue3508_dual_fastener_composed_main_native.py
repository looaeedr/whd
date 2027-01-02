"""Existing Main: checked two ends -> consent -> Save/Open -> one composed DXF."""
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from phase6_project_file import read_project
from tests.test_issue3508_dual_fastener_main_routing import saved_dual_check


@pytest.mark.requires_tk_display
def test_main_keeps_dual_check_until_consented_and_saved(tmp_path, monkeypatch, saved_dual_check, caplog):
    from gui import Phase6PrimaryApplication
    from tests.test_issue3508_head_tail_flat_cover_check_main import _assembly_dimension_title

    old_path, old, checked_path, checked = saved_dual_check
    checked_bytes = checked_path.read_bytes()
    saved = tmp_path / 'confirmed.p6fold'
    output = tmp_path / 'endcaps.dxf'
    active = [checked_path]
    confirm = [False]
    choices, errors, callbacks = [], [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(active[0]))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('No folder chooser'))
    def choose_save(**kw):
        choice = output if 'DXF' in kw.get('title', '') else saved
        choices.append(choice)
        return str(choice)
    monkeypatch.setattr(filedialog, 'asksaveasfilename', choose_save)
    monkeypatch.setattr(messagebox, 'showerror', lambda _, msg, **kw: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *_, **kw: None)
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *_, **kw: confirm[0])
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *a: callbacks.append(str(a[-1]))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert host.project_controller.committed_snapshot() == checked
        assert controls.dual_fastener_formal_confirm_button.winfo_ismapped()
        assert '確認雙蓋正式配對孔' in controls._check_banner.cget('text')
        designer.output_export_button.invoke()
        root.update()
        assert len(errors) == 1
        blocked = errors.pop()
        assert '確認雙蓋正式配對孔' in blocked and '另存' in blocked
        assert 'WIRE_PULL_' not in blocked
        assert not choices and not output.exists()

        controls.dual_fastener_formal_confirm_button.invoke()
        assert host.project_controller.committed_snapshot() == checked
        assert checked_bytes == checked_path.read_bytes()
        assert '已取消' in controls.status.get()

        caplog.clear()
        def drift_during_consent(*_, **kw):
            checked_path.write_bytes(checked_bytes+b'\n')
            return True
        monkeypatch.setattr(messagebox, 'askyesno', drift_during_consent)
        controls.dual_fastener_formal_confirm_button.invoke()
        root.update()
        assert host.project_controller.committed_snapshot() == checked
        assert checked_path.read_bytes() == checked_bytes+b'\n'
        assert '來源已變更' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_SAVED_SOURCE_CHANGED' in caplog.text
        assert not choices and not output.exists()
        checked_path.write_bytes(checked_bytes)
        confirm[:] = [True]
        monkeypatch.setattr(messagebox, 'askyesno', lambda *_, **kw: confirm[0])
        controls.dual_fastener_formal_confirm_button.invoke()
        root.update()
        formal = host.project_controller.committed_snapshot()
        assert formal['wire_pull_standard']['version'] == 24, (controls.status.get(), callbacks)
        assert not controls.dual_fastener_formal_confirm_button.winfo_ismapped()
        assert '637 × 417 × 223 mm' in _assembly_dimension_title(designer)
        assert not errors and not callbacks
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved)['snapshot'] == formal

        active[:] = [saved]
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller.committed_snapshot() == formal
        assert '637 × 417 × 223 mm' in _assembly_dimension_title(designer)
        assert len(designer._phase6_committed_source_result.geometry.parts) == 6
        designer.output_export_button.invoke()
        root.update()
        assert not errors and not callbacks, (errors, callbacks)
        assert choices == [saved, output]
        assert list(tmp_path.glob('*.dxf')) == [output]
        document = ezdxf.readfile(output)
        assert document.units == 4 and not document.audit().has_errors
        assert checked_path.read_bytes() == checked_bytes and old_path.read_bytes() == old
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_main_dual_endcap_defaults_keeps_existing_check_and_formal_scope(tmp_path, monkeypatch, saved_dual_check):
    from ae_engine import manufacturing_api as api
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from gui import Phase6PrimaryApplication
    from tests.test_issue3508_head_tail_flat_cover_check_main import _assembly_dimension_title

    old_path, old_bytes, checked_path, checked = saved_dual_check
    checked_bytes = checked_path.read_bytes()
    formal = api.confirm_wire_pull_dual_endcap_fastener_manufacturing_source(
        checked, expected_snapshot=checked, identities=(('head', 'outer'), ('tail', 'outer')),
        manufacturing_confirmed=True,
    )
    formal_path = write_project(tmp_path / 'prior-formal.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': formal})
    formal_bytes = formal_path.read_bytes()
    active = [checked_path]
    output = tmp_path / 'edited-composed.dxf'
    saved = [tmp_path / 'edited-check.p6fold']
    errors, callbacks, choices = [], [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(active[0]))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('No folder chooser'))
    def choose_save(**kw):
        path = output if 'DXF' in kw.get('title', '') else saved[0]
        choices.append(path)
        return str(path)
    monkeypatch.setattr(filedialog, 'asksaveasfilename', choose_save)
    monkeypatch.setattr(messagebox, 'showerror', lambda _, msg, **kw: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *_, **kw: None)
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *_, **kw: pytest.fail('No new manufacturing consent'))
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *a: callbacks.append(str(a[-1]))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        for prior, path in ((checked, checked_path), (formal, formal_path)):
            version = prior['wire_pull_standard']['version']
            active[0] = path
            saved[0] = tmp_path / f'edited-{version}.p6fold'
            designer.project_file_menu.invoke(0)
            root.update()
            controls = designer._wire_pull_source_controls
            defaults = controls._hole_defaults_controls
            assert host.project_controller.committed_snapshot() == prior
            assert defaults.preview_button.instate(('!disabled',))
            defaults.fields['anchor_near'].set('110')
            for key, variable in defaults.anchor_face_vars.items():
                variable.set(key == 'lid')
            assert defaults.preview(), defaults.status.get()
            assert host.project_controller.committed_snapshot() == prior
            assert len(designer._phase6_preview_source_result.geometry.parts) == 6
            if version == 23:
                assert designer._phase6_preview_source_result.diagnostics.warnings == ('WIRE_PULL_DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY',)
                assert defaults.cancel(), defaults.status.get()
                assert defaults.preview_button.instate(('!disabled',))
                assert host.project_controller.committed_snapshot() == prior
                defaults.fields['anchor_near'].set('110')
                for key, variable in defaults.anchor_face_vars.items():
                    variable.set(key == 'lid')
                assert defaults.preview(), defaults.status.get()
            assert defaults.confirm(), defaults.status.get()
            candidate = host.project_controller.committed_snapshot()
            assert '637 × 417 × 223 mm' in _assembly_dimension_title(designer)
            assert candidate['wire_pull_standard']['version'] == version
            assert candidate['wire_pull_standard']['options']['defaults']['anchor_near'] == 110.
            designer.project_file_menu.invoke(2)
            root.update()
            assert read_project(saved[0])['snapshot'] == candidate
            active[0] = saved[0]
            designer.project_file_menu.invoke(0)
            root.update()
            assert host.project_controller.committed_snapshot() == candidate
            assert '637 × 417 × 223 mm' in _assembly_dimension_title(designer)
            designer.output_export_button.invoke()
            root.update()
            if version == 23:
                assert len(errors) == 1 and '確認雙蓋正式配對孔' in errors.pop()
                assert not output.exists() and output not in choices
            else:
                doc = ezdxf.readfile(output)
                assert doc.units == 4 and not doc.audit().errors
            assert not callbacks and not errors, (callbacks, errors)
        assert old_path.read_bytes() == old_bytes
        assert checked_path.read_bytes() == checked_bytes
        assert formal_path.read_bytes() == formal_bytes
    finally:
        root.destroy()
