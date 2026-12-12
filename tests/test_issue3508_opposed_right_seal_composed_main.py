"""Existing Main: saved opposed CHECK to a separately saved, one-file DXF."""
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_opposed_right_seal_check import _both


@pytest.mark.requires_tk_display
def test_opposed_right_seal_main_exports_only_after_confirm_and_reopen(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    base = _both()
    checked = api.configure_wire_pull_opposed_right_seal_check(
        base, expected_snapshot=base, identity=('box_body', 'right'), enabled=True,
        rail_offset_mm=105., opposite_diagonal=True,
    )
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
