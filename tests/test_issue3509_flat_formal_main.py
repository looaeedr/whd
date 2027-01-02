"""True Main route for the saved, explicitly confirmed L-primary source."""
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
from pathlib import Path

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_l_primary_main import _base
from tests.test_issue3509_mixed_formal_source import _rows, _source


pytestmark = [pytest.mark.requires_tk_display,
    pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                       reason='requires native Tk display')]


def _body_text(rows):
    return '; '.join(','.join(map(str, (
        row['group_id'], row['cover_id'].rsplit('_', 1)[-1], row['host_u'], row['host_v'],
        row['cover_slot_width_mm'], row['cover_slot_length_mm'],
        row['cover_slot_rotation_deg'], row['strip_diameter_mm'],
    ))) for row in rows)


def test_flat_main_preview_cancel_stale_and_confirm(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    base = _base()
    source = Path(write_project(tmp_path / 'parent.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': base}))
    before = source.read_bytes()
    errors, callbacks = [], []
    root = tk.Tk()
    root.report_callback_exception = lambda *args: callbacks.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: errors.append(args))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(source))
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callbacks
        controls = app._wire_pull_source_controls
        app.parameter_lock_button.invoke()
        controls.l_side.set('平板')
        controls.l_seat.set('50')
        controls.strip_preview_button.invoke()
        assert controls._strip_pending and host.project_controller.committed_snapshot() == base, controls.status.get()
        controls.l_seat.set('49')
        controls.strip_confirm_button.invoke()
        assert host.project_controller.committed_snapshot() == base
        assert '重新預覽' in controls.status.get()
        controls.strip_cancel_button.invoke()
        assert host.project_controller.committed_snapshot() == base and source.read_bytes() == before
        controls.l_side.set('平板')
        controls.l_seat.set('50')
        controls.strip_preview_button.invoke()
        assert controls._strip_pending, controls.status.get()
        source.write_bytes(before + b'\n')
        controls.strip_confirm_button.invoke()
        assert host.project_controller.committed_snapshot() == base
        assert '來源已變更' in controls.status.get()
        source.write_bytes(before)
        controls.strip_confirm_button.invoke()
        assert host.project_controller.committed_snapshot()['wire_pull_standard']['version'] == 32, controls.status.get()
        assert source.read_bytes() == before and not errors and not callbacks
    finally:
        root.destroy()


def test_flat_formal_main_confirm_save_open_and_single_dxf(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    base = _base()
    check, _ = api.confirm_wire_pull_left_mixed_flat_primary_check(
        base, expected_snapshot=base, identity=('box_body', 'left'), seat_mm=50.)
    source_path = Path(write_project(
        tmp_path / 'saved-v30.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': check}))
    source_bytes = source_path.read_bytes()

    legal = Path(write_project(
        tmp_path / 'ordinary.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': _source()}))
    old_folder = tmp_path / 'old-dxfs'
    old_dxf = Path(next(iter(api.save_wire_pull_saved_project_dxf(
        legal, old_folder, expected_source_sha256=sha256(legal.read_bytes()).hexdigest()).values())))
    old_doc = ezdxf.readfile(old_dxf)
    assert old_doc.units == 4 and not old_doc.audit().errors
    old_state = old_dxf.read_bytes(), old_dxf.stat().st_mtime_ns

    saved_as = tmp_path / 'saved-v31.p6fold'
    output = tmp_path / 'l-formal-composed.dxf'
    errors, callbacks, dialogs = [], [], []
    root = tk.Tk()
    root.geometry('1500x1000+0+0')
    root.report_callback_exception = lambda *args: callbacks.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda title, text, **kw: errors.append((title, text)))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kw: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *args, **kw: None)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: dialogs.append(('directory', kw)) or '')
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: dialogs.append(('save', kw)) or '')
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        controller = host.project_controller

        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(source_path))
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callbacks
        controls = app._wire_pull_source_controls
        pairs = app._wire_pull_mixed_body_pairs_controls
        assert controller.committed_snapshot() == check
        assert check['wire_pull_standard']['version'] == 32
        assert pairs.frame.winfo_manager() and pairs.entry.instate(('!disabled',))

        # A saved v30 CHECK remains blocked before either output chooser.
        dialogs.clear()
        app.output_export_button.invoke()
        root.update()
        assert errors and not dialogs
        assert '平板主固定條只供檢查' in errors[-1][1]
        errors.clear()

        _strip_rows, body_rows = _rows()
        pairs.rows.set(_body_text(body_rows))
        original_rows = pairs.rows.get()
        monkeypatch.setattr(messagebox, 'askyesno', lambda *args, **kw: False)
        pairs.button.invoke()
        root.update()
        assert controller.committed_snapshot() == check
        assert pairs.rows.get() == original_rows and source_path.read_bytes() == source_bytes
        assert '已取消確認' in pairs.status.get()

        monkeypatch.setattr(messagebox, 'askyesno', lambda *args, **kw: True)
        pairs.button.invoke()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed['wire_pull_standard']['version'] == 33
        assert source_path.read_bytes() == source_bytes
        assert len(app._phase6_committed_source_result.geometry.parts) == 11
        print('Main confirmed explicit L body pairs; v30 file remained unchanged', flush=True)

        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(saved_as))
        app.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_as)['snapshot'] == confirmed
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(saved_as))
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callbacks and controller.committed_snapshot() == confirmed
        controls = app._wire_pull_source_controls
        pairs = app._wire_pull_mixed_body_pairs_controls
        assert pairs.entry.instate(('disabled',)) and pairs.button.instate(('disabled',))
        assert pairs.rows.get() == _body_text(body_rows)
        assert '正式出圖' in controls.status.get()

        proposal, expected, _bounds, _dimensions, fields = (
            api.project_wire_pull_left_mixed_flat_manufacturing_workspace(confirmed))
        assert fields == 50.
        actual = app._phase6_committed_source_result
        assert tuple(p.part_key for p in actual.geometry.parts) == tuple(
            p.part_key for p in expected.geometry.parts)
        for part in expected.geometry.parts:
            replayed = actual.geometry.part(part.part_key)
            assert replayed.formed_world_triangles == part.formed_world_triangles
            assert replayed.render_data.material.equals(part.render_data.material)
        primary = next(p for p in expected.geometry.parts if p.part_key == 'left_mixed_flat_strip_primary')
        assert app.activate_part(primary.part_key)
        root.update()
        assert app.final_scene_view.last_cutting_material[0].equals(primary.render_data.material)
        print('Save/Open 2D material and 3D triangles match the same Engine projection', flush=True)

        dialogs.clear()
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(output))
        app.output_export_button.invoke()
        root.update()
        assert output.exists() and not errors and not callbacks
        exported = ezdxf.readfile(output)
        assert exported.units == 4 and not exported.audit().errors
        assert (old_dxf.read_bytes(), old_dxf.stat().st_mtime_ns) == old_state
        assert source_path.read_bytes() == source_bytes
        assert not (tmp_path / 'l-formal-composed').exists()
        print('Main formal button wrote one composed DXF; mm/audit 0; prior DXF preserved', flush=True)
    finally:
        root.destroy()


def test_native_flat_formal_defaults_keep_pairs_and_envelope(tmp_path,monkeypatch):
    from gui import Phase6PrimaryApplication
    u=_base();_,body=_rows()
    check,_=api.confirm_wire_pull_left_mixed_flat_primary_check(
        u,expected_snapshot=u,identity=('box_body','left'),seat_mm=50.)
    source=api.confirm_wire_pull_left_mixed_flat_manufacturing_source(
        check,expected_snapshot=check,body_screw_rows=body,manufacturing_confirmed=True)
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
        assert row['version']==33 and row['options']['defaults']['anchor_near']==110.
        assert row['left_mixed_flat_primary_check']['seat_mm']==50.
        assert row['left_mixed_flat_primary_formal']['body_screw_rows']==source['wire_pull_standard']['left_mixed_flat_primary_formal']['body_screw_rows']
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
