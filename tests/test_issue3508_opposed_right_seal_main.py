"""Exercise the existing Main seal controls on a saved opposed-cover assembly."""
from tkinter import filedialog, messagebox
import tkinter as tk

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_opposed_right_seal_check import _both


@pytest.mark.requires_tk_display
def test_opposed_right_seal_main_confirm_reopen_and_withdraw(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    base = _both()
    original = write_project(tmp_path/'opposed.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':base})
    prior = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=base)).geometry
    receipt = api.inspect_wire_pull_saved_export(original)
    outputs = api.save_wire_pull_saved_project_dxf(
        original, tmp_path/'existing', expected_source_sha256=receipt.source_sha256)
    def file_state(path):
        return path.read_bytes(), path.stat().st_mtime_ns
    from pathlib import Path
    existing = {Path(f): file_state(Path(f)) for f in outputs.values()}
    original_state = file_state(original)
    errors, callbacks, choices = [], [], []
    active = [original]
    saved = tmp_path/'right-seal.p6fold'
    composed = tmp_path/'right-seal.dxf'

    def save_choice(**kwargs):
        selected = composed if 'DXF' in kwargs.get('title', '') else saved
        choices.append(selected)
        return str(selected)

    monkeypatch.setattr(filedialog,'askopenfilename',lambda **_:str(active[0]))
    monkeypatch.setattr(filedialog,'asksaveasfilename',save_choice)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **_:pytest.fail('CHECK must not choose output directory'))
    monkeypatch.setattr(messagebox,'showerror',lambda title,msg,**_:errors.append(msg))
    monkeypatch.setattr(messagebox,'showinfo',lambda *_a,**_k:None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *_a,**_k:None)
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *_a: callbacks.append(str(_a[-1]))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        controller = host.project_controller
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callbacks
        control = app._wire_pull_source_controls
        assert control._left_seal_frame.winfo_manager()
        assert control._left_seal_frame.cget('text') == '右蓋封印孔'
        assert control.left_seal_auto.get() and not control.left_seal_enabled.get()
        def preview():
            control.left_seal_enabled.set(True)
            control.left_seal_offset.set('105')
            control.left_seal_flip.set(True)
            assert control.left_seal_preview_button.invoke(), control.status.get()

        preview()
        assert controller.committed_snapshot() == base
        assert app._phase6_committed_source_result.geometry.part('left_flat_cover') == prior.part('left_flat_cover')
        app.output_export_button.invoke()
        root.update()
        assert '封印預覽' in errors.pop() and not choices
        control.left_seal_offset.set('106')
        assert not control.left_seal_confirm_button.invoke()
        assert '重新預覽' in control.status.get()
        assert controller.committed_snapshot() == base
        assert control.left_seal_cancel_button.invoke()
        assert app._phase6_committed_source_result.geometry == prior

        preview()
        assert control.left_seal_confirm_button.invoke(), control.status.get()
        root.update()
        on = controller.committed_snapshot()
        assert on['wire_pull_standard']['version'] == 29
        assert '已正式確認' in control._check_banner.cget('text')
        app.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved)['snapshot'] == on
        active[0] = saved
        epoch = controller.project_load_epoch
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callbacks
        assert controller.committed_snapshot() == on
        assert controller.project_path == str(saved) and controller.project_load_epoch > epoch
        geometry = app._phase6_committed_source_result.geometry
        assert len(geometry.parts) == 6 and geometry.joints == prior.joints
        assert geometry.part('left_flat_cover') == prior.part('left_flat_cover')
        assert len(geometry.part('right_flat_cover').render_data.material.interiors) == (
            len(prior.part('right_flat_cover').render_data.material.interiors)+2)
        app.output_export_button.invoke()
        root.update()
        assert choices == [saved, composed]
        doc = ezdxf.readfile(composed)
        assert doc.units == 4 and not doc.audit().has_errors
        assert control.left_seal_remove_button.invoke(), control.status.get()
        assert control.left_seal_confirm_button.invoke(), control.status.get()
        root.update()
        assert controller.committed_snapshot() == base
        assert app._phase6_committed_source_result.geometry == prior
        assert not errors and not callbacks, (errors,callbacks)
        assert file_state(original) == original_state
        assert {f:file_state(f) for f in existing} == existing
    finally:
        root.destroy()
