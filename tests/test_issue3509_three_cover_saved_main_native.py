"""Native Main opens the saved source and invokes the existing composed writer."""
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_three_cover_fixed_pair_project import HOST, IDS, PAIRS, source
from tests.test_issue3508_head_tail_flat_cover_check_main import _assembly_dimension_title


@pytest.mark.requires_tk_display
def test_three_cover_saved_main_native_composed(tmp_path, source, monkeypatch, caplog):
    v19, original_path = source
    check=api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
        v19,expected_snapshot=v19,identity=HOST,pair_rows=PAIRS)
    formal=api.confirm_wire_pull_three_independent_cover_manufacturing_source(
        check,expected_snapshot=check,identity=HOST,manufacturing_confirmed=True)
    paths=[original_path]
    for filename,snapshot in (('paired.p6fold',check),):
        paths.append(write_project(tmp_path/filename,{'schema':PROJECT_SCHEMA,'snapshot':snapshot}))
    active=[paths[0]]
    saved_again=tmp_path/'saved-again.p6fold'
    output=tmp_path/'assembled.dxf'
    choices=[]
    errors=[]
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw: str(active[0]))
    def choose_save(**kw):
        target=output if 'DXF' in kw.get('title','') else saved_again
        choices.append(target)
        return str(target)
    monkeypatch.setattr(filedialog,'asksaveasfilename',choose_save)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **_: pytest.fail('must not request output directory'))
    monkeypatch.setattr(messagebox,'showerror',lambda label, detail, **_: errors.append(detail))
    monkeypatch.setattr(messagebox,'showinfo',lambda *_,**__:None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *_,**__:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *_,**__:True)
    import gui
    root=tk.Tk()
    root.geometry('1600x1000+0+0')
    root.report_callback_exception=lambda *a: errors.append(str(a[-1]))
    try:
        host=gui.Phase6PrimaryApplication(root)
        root.update()
        designer=host.fold_designer_app
        for path,expected in zip(paths,(v19,check)):
            active[0]=path
            designer.project_file_menu.invoke(0)
            root.update()
            assert not errors,errors
            assert host.project_controller.committed_snapshot()==expected
            parts=designer._phase6_committed_source_result.geometry.parts
            assert len(parts)==7
            assert tuple(part.part_key for part in parts[-3:])==tuple('left_independent_cover:'+i for i in IDS)
            assert '641 × 411 × 223 mm' in _assembly_dimension_title(designer)
            if expected==check:
                saved_before=path.read_bytes(),path.stat().st_mtime_ns
                caplog.clear()
                designer.output_export_button.invoke()
                root.update()
                assert len(errors)==1 and '配對孔' in errors[0] and '不可正式出圖' in errors[0]
                assert 'WIRE_PULL_' not in errors[0]
                assert 'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVER_FIXED_PAIRS_CHECK_ONLY' in caplog.text
                errors.clear()
                assert not choices and not output.exists()
                assert (path.read_bytes(),path.stat().st_mtime_ns)==saved_before
                assert host.project_controller.committed_snapshot()==check
        ctl = designer._wire_pull_source_controls
        assert ctl.independent_formal_confirm_button.winfo_ismapped()
        ctl.independent_formal_confirm_button.invoke()
        root.update()
        assert host.project_controller.committed_snapshot() == formal, ctl.status.get()
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_again)['snapshot']==formal
        active[0] = saved_again
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller.committed_snapshot() == formal
        designer.output_export_button.invoke()
        root.update()
        assert not errors,errors
        assert choices == [saved_again,output]
        assert list(tmp_path.glob('*.dxf'))==[output]
        doc=ezdxf.readfile(output)
        assert doc.header['$INSUNITS']==4 and not doc.audit().errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_main_three_cover_default_edit_keeps_checked_and_withdrawn_scope(tmp_path, monkeypatch, caplog):
    from tests.test_issue3509_three_cover_formal_composed import _anchored_three_sources
    _, checked, _, withdrawn = _anchored_three_sources()
    active = [None]
    saved = [None]
    output = tmp_path / 'edited-remaining.dxf'
    choices, errors = [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(active[0]))
    def choose(**kw):
        path = output if 'DXF' in kw.get('title','') else saved[0]
        choices.append(path)
        return str(path)
    monkeypatch.setattr(filedialog, 'asksaveasfilename', choose)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('Unexpected folder chooser'))
    monkeypatch.setattr(messagebox, 'showerror', lambda _, msg, **kw: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *_, **kw: None)
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *_, **kw: pytest.fail('No new manufacturing consent'))
    import gui
    root = tk.Tk()
    root.geometry('1600x1000+0+0')
    root.report_callback_exception = lambda *a: errors.append(str(a[-1]))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        for source in (checked, withdrawn):
            v = source['wire_pull_standard']['version']
            path = write_project(tmp_path / f'prior-{v}.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source})
            old_bytes = path.read_bytes()
            active[0] = path
            saved[0] = tmp_path / f'edited-{v}.p6fold'
            designer.project_file_menu.invoke(0)
            root.update()
            controls = designer._wire_pull_source_controls._hole_defaults_controls
            assert controls.preview_button.instate(('!disabled',))
            controls.fields['anchor_near'].set('110')
            for key, value in controls.anchor_face_vars.items():
                value.set(key == 'lid')
            assert controls.preview(), controls.status.get()
            assert host.project_controller.committed_snapshot() == source
            if v == 21:
                assert controls.cancel(), controls.status.get()
                assert host.project_controller.committed_snapshot() == source
                controls.fields['anchor_near'].set('110')
                for key, value in controls.anchor_face_vars.items():
                    value.set(key == 'lid')
                assert controls.preview(), controls.status.get()
            assert controls.confirm(), controls.status.get()
            candidate = host.project_controller.committed_snapshot()
            assert candidate['wire_pull_standard']['version'] == v
            assert candidate['wire_pull_standard']['options']['defaults']['anchor_near'] == 110.
            assert ('641 × 411 × 223 mm' if v == 21 else '640 × 411 × 223 mm') in _assembly_dimension_title(designer)
            designer.project_file_menu.invoke(2)
            root.update()
            assert read_project(saved[0])['snapshot'] == candidate
            active[0] = saved[0]
            designer.project_file_menu.invoke(0)
            root.update()
            assert host.project_controller.committed_snapshot() == candidate
            designer.output_export_button.invoke()
            root.update()
            if v == 21:
                assert len(errors)==1 and errors.pop()=="三片獨立蓋板的配對孔目前只供檢查，不可正式出圖；請保留檢查專案，勿將試配當成正式加工。"
                assert "WIRE_PULL_LEFT_THREE_INDEPENDENT_COVER_FIXED_PAIRS_CHECK_ONLY" in caplog.text
                assert not output.exists()
            else:
                doc = ezdxf.readfile(output)
                assert doc.units == 4 and not doc.audit().errors
            assert not errors, errors
            assert path.read_bytes() == old_bytes
    finally:
        root.destroy()
