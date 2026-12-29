"""Real Main withdrawal of the saved production-qualified flat fixing strip."""
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
from pathlib import Path

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_l_primary_main import _base
from tests.test_issue3509_mixed_formal_source import _rows


pytestmark = [pytest.mark.requires_tk_display,
    pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                       reason='requires native Tk display')]


def test_saved_flat_manufacturing_withdraws_only_to_original_check(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    base = _base()
    check, _ = api.confirm_wire_pull_left_mixed_flat_primary_check(
        base, expected_snapshot=base, identity=('box_body', 'left'), seat_mm=50.)
    _, body_rows = _rows()
    formal = api.confirm_wire_pull_left_mixed_flat_manufacturing_source(
        check, expected_snapshot=check, body_screw_rows=body_rows, manufacturing_confirmed=True)
    path = Path(write_project(tmp_path / 'production.p6fold',
                              {'schema': PROJECT_SCHEMA, 'snapshot': formal}))
    original = path.read_bytes()
    dx = tmp_path / 'production.dxf'
    api.save_wire_pull_saved_project_composed_dxf(
        path, dx, expected_source_sha256=sha256(original).hexdigest())
    prior_dxf = dx.read_bytes(), dx.stat().st_mtime_ns
    retracted = tmp_path / 'retracted.p6fold'
    errors, callbacks, choosers = [], [], []
    root = tk.Tk()
    root.report_callback_exception = lambda *args: callbacks.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda title, msg, **kw: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **kw: True)
    try:
        host = Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        controller = host.project_controller

        def open_project(target):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(target))
            app.project_file_menu.invoke(0)
            root.update()
            return app._wire_pull_source_controls

        controls = open_project(path)
        assert controller.committed_snapshot() == formal
        initial_dimensions = app._phase6_committed_source_dimensions
        initial_result = app._phase6_committed_source_result
        initial_geometry = tuple(
            (part.part_key, part.formed_world_triangles,
             part.render_data.material.wkb_hex, part.render_data.scene)
            for part in initial_result.geometry.parts
        )
        assert controls.strip_remove_button.instate(('!disabled',))
        controls.strip_remove_button.invoke()
        root.update()
        assert controls._strip_pending and controller.committed_snapshot() == formal
        with monkeypatch.context() as cancel_patch:
            project = api.project_wire_pull_left_mixed_flat_manufacturing_workspace
            calls = []
            def counted_projection(snapshot):
                calls.append(snapshot)
                return project(snapshot)
            cancel_patch.setattr(api, 'project_wire_pull_left_mixed_flat_manufacturing_workspace', counted_projection)
            controls.strip_cancel_button.invoke()
            root.update()
            assert calls == [formal]
        assert controls._strip_pending is None and controller.committed_snapshot() == formal
        assert app._phase6_committed_source_dimensions == initial_dimensions
        assert tuple(
            (part.part_key, part.formed_world_triangles,
             part.render_data.material.wkb_hex, part.render_data.scene)
            for part in app._phase6_committed_source_result.geometry.parts
        ) == initial_geometry
        assert path.read_bytes() == original
        controls.strip_remove_button.invoke()
        root.update()
        path.write_bytes(original + b'\n')
        controls.strip_confirm_button.invoke()
        root.update()
        assert '來源已變更' in controls.status.get()
        assert controller.committed_snapshot() == formal
        assert path.read_bytes() == original + b'\n'
        path.write_bytes(original)
        controls.strip_cancel_button.invoke()
        controls.strip_remove_button.invoke()
        controls.strip_confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == check, controls.status.get()
        assert '只供檢查' in controls.status.get()
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(retracted))
        app.project_file_menu.invoke(2)
        root.update()
        assert read_project(retracted)['snapshot'] == check
        open_project(retracted)
        assert controller.committed_snapshot() == check
        assert not errors and not callbacks
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: choosers.append('file') or '')
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: choosers.append('directory') or '')
        app.output_export_button.invoke()
        root.update()
        assert errors and '平板主固定條只供檢查' in errors[-1]
        assert not choosers and not callbacks
        assert path.read_bytes() == original
        assert (dx.read_bytes(), dx.stat().st_mtime_ns) == prior_dxf
    finally:
        root.destroy()
