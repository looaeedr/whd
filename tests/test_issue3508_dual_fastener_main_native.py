"""Real Main opens v23 on the existing assembly and refuses formal export."""
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from tests.test_issue3508_dual_fastener_main_routing import saved_dual_check, saved_left_qualification_cases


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


@pytest.mark.requires_tk_display
def test_main_saved_left_material_and_opening_export_guidance(monkeypatch, caplog, saved_left_qualification_cases):
    """Real Main, actual source and actual export button for two refused classes."""
    import ezdxf
    from ae_engine import manufacturing_api as api
    from gui import Phase6PrimaryApplication

    cases, folder, fingerprint, before = saved_left_qualification_cases
    errors, callback_errors = [], []
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('unqualified chooser'))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_: pytest.fail('unqualified chooser'))
    monkeypatch.setattr(messagebox, 'showerror', lambda _title, msg, **_: errors.append(msg))
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *a: callback_errors.append(str(a[-1]))
    try:
        app = Phase6PrimaryApplication(root)
        root.update()
        designer = app.fold_designer_app
        for path, expected, raw, guide in cases:
            original = path.read_bytes(), path.stat().st_mtime_ns
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(path))
            errors.clear(); caplog.clear()
            designer.project_file_menu.invoke(0)
            root.update()
            assert not errors and not callback_errors
            assert app.project_controller.committed_snapshot() == expected
            assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker == raw
            designer.output_export_button.invoke()
            root.update()
            assert len(errors) == 1 and guide in errors[0] and '不可正式出圖' in errors[0]
            assert 'WIRE_PULL_' not in errors[0] and raw in caplog.text
            assert not callback_errors and app.project_controller.committed_snapshot() == expected
            assert (path.read_bytes(), path.stat().st_mtime_ns) == original and fingerprint() == before
        for p in folder.glob('*.dxf'):
            doc = ezdxf.readfile(p); assert doc.units == 4 and not doc.audit().errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_main_saved_source_removed_during_export_is_operator_chinese(tmp_path, monkeypatch, caplog):
    from hashlib import sha256
    from pathlib import Path
    import ezdxf
    from ae_engine import WirePullBoxSpec, manufacturing_api as api
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from gui import Phase6PrimaryApplication

    spec = WirePullBoxSpec(637, 411, 223, 3)
    snapshot = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
    path = Path(write_project(tmp_path/'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': snapshot}))
    held = tmp_path/'held.p6fold'
    old = path.read_bytes(), path.stat().st_mtime_ns
    folder = tmp_path/'existing'; folder.mkdir()
    receipt = api.inspect_wire_pull_saved_export(path)
    api.save_wire_pull_saved_project_dxf(path, folder, expected_source_sha256=receipt.source_sha256)
    fingerprints = lambda: {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                            for p in folder.glob('*.dxf')}
    before = fingerprints()
    assert len(before) == 4
    errors, callback_errors = [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(path))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_: pytest.fail('wrong chooser'))
    monkeypatch.setattr(messagebox, 'showerror', lambda title, msg, **_: errors.append((title, msg)))
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **_: pytest.fail('missing source attempted overwrite'))
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *a: callback_errors.append(str(a[-1]))
    try:
        app = Phase6PrimaryApplication(root)
        root.update()
        designer = app.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callback_errors
        assert app.project_controller.committed_snapshot() == snapshot
        for during_chooser in (False, True):
            caplog.clear(); errors.clear()
            def choose(**_):
                assert during_chooser
                path.rename(held)
                return str(folder)
            monkeypatch.setattr(filedialog, 'askdirectory', choose)
            if not during_chooser:
                path.rename(held)
            try:
                designer.output_export_button.invoke()
                root.update()
                assert len(errors) == 1 and '找不到已儲存的專案' in errors[0][1]
                assert 'Errno' not in errors[0][1] and 'No such file' not in errors[0][1]
                assert 'source.p6fold' in caplog.text and not callback_errors
                assert app.project_controller.committed_snapshot() == snapshot
                assert fingerprints() == before
            finally:
                held.rename(path)
        assert (path.read_bytes(), path.stat().st_mtime_ns) == old
        assert api.inspect_wire_pull_saved_export(path).source_sha256 == receipt.source_sha256
        for p in folder.glob('*.dxf'):
            doc = ezdxf.readfile(p); assert doc.units == 4 and not doc.audit().errors
    finally:
        root.destroy()
