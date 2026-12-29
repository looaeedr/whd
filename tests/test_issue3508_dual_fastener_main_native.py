"""Real Main opens v23 on the existing assembly and refuses formal export."""
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from tests.test_issue3508_dual_fastener_main_routing import saved_dual_check


@pytest.mark.requires_tk_display
def test_main_reopens_saved_dual_fastener_check_in_real_tk(tmp_path, monkeypatch, saved_dual_check):
    from gui import Phase6PrimaryApplication
    from tests.test_issue3508_head_tail_flat_cover_check_main import _assembly_dimension_title

    old_path, old, path, expected = saved_dual_check
    errors, callback_errors = [], []
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **_:str(path))
    monkeypatch.setattr(filedialog,'askdirectory',lambda **_:pytest.fail('CHECK opened directory chooser'))
    monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **_:pytest.fail('CHECK opened save chooser'))
    monkeypatch.setattr(messagebox,'showerror',lambda _title, msg, **_:errors.append(msg))
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception=lambda *a:callback_errors.append(str(a[-1]))
    try:
        app = Phase6PrimaryApplication(root)
        root.update()
        designer = app.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callback_errors, (errors,callback_errors)
        assert app.project_controller.committed_snapshot()==expected
        assert '637 × 417 × 223 mm' in _assembly_dimension_title(designer)
        actual = designer._phase6_committed_source_result.geometry
        assert {p.part_key for p in actual.parts} == {
            'box_body','lid','head','tail','head_flat_cover','tail_flat_cover',
        }
        banner = designer._wire_pull_source_controls._check_banner.cget('text')
        assert '只供檢查' in banner and '確認雙蓋正式配對孔' in banner
        designer.output_export_button.invoke()
        root.update()
        assert len(errors) == 1 and errors[0] == banner
        assert '另存' in errors[0] and 'WIRE_PULL_' not in errors[0]
        assert not callback_errors and old_path.read_bytes()==old and not list(tmp_path.glob('*.dxf'))
    finally:
        root.destroy()
