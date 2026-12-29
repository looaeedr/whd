"""True Main: substitute only the primary, then return to the saved U source."""
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_l_primary import _profile, _rows, _source


def _base():
    initial = _source()
    return api.confirm_wire_pull_left_mixed_u_strip_project_check(
        initial, expected_snapshot=initial, identity=('box_body', 'left'), seam_u=130.,
        seam_v=195., strip_thickness_mm=2., screw_rows=_rows()[0])[0]


def test_opposite_fold_and_stale_parent():
    base = _base()
    right, view = api.confirm_wire_pull_operator_l_primary_check(
        base, expected_snapshot=base, side='right', seat_mm=48., leg_mm=12.)
    assert view.strips[0].x_profile == _profile('right')
    assert [c.evidence['overlap_area'] for c in view.junction_contacts] == pytest.approx([100., 148.])
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.confirm_wire_pull_operator_l_primary_check(
            base, expected_snapshot=right, side='left', seat_mm=48., leg_mm=12.)
    with pytest.raises(ValueError, match='SIDE_REQUIRED'):
        api.confirm_wire_pull_operator_l_primary_check(
            base, expected_snapshot=base, side='', seat_mm=48., leg_mm=12.)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'), reason='native Tk')
def test_l_primary_main(tmp_path, monkeypatch):
    import gui

    base = _base()
    path = write_project(tmp_path/'u.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=base))
    original = path.read_bytes()
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    errors, callbacks, dialogs = [], [], []
    root.report_callback_exception = lambda *args: callbacks.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda title, message, **kw: errors.append(message))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        committed = host.project_controller.committed_snapshot

        def open_(target):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(target))
            app.project_file_menu.invoke(0)
            root.update()
            assert not errors and not callbacks, (errors, callbacks)
            return app._wire_pull_source_controls

        c = open_(path)
        app.parameter_lock_button.invoke()
        root.update()
        assert c.l_side.get() == c.l_seat.get() == c.l_leg.get() == ''
        c.l_picker.current(0)
        c.l_seat_entry.insert(0, '48')
        c.l_leg_entry.insert(0, '12')
        c.strip_preview_button.invoke()
        assert c._strip_pending and committed() == base, c.status.get()
        c.l_picker.current(1)
        c.strip_confirm_button.invoke()
        assert committed() == base and '重新預覽' in c.status.get()
        c.strip_cancel_button.invoke()
        root.update()
        assert not c._strip_pending and committed() == base and path.read_bytes() == original
        print('changed draft rejected, cancel preserved v25', flush=True)
        c.l_picker.current(0)
        c.l_seat.set('48')
        c.l_leg.set('12')
        c.strip_preview_button.invoke()
        assert c._strip_pending, c.status.get()
        c.strip_confirm_button.invoke()
        root.update()
        saved = committed()
        assert saved['wire_pull_standard']['version'] == 30, (c.status.get(), callbacks)
        target = tmp_path/'l.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(target))
        app.project_file_menu.invoke(2)
        assert target.exists(), (errors, callbacks)
        before = target.read_bytes()
        c = open_(target)
        assert committed() == saved and c.l_side.get() == '左折'
        pairs = app._wire_pull_mixed_body_pairs_controls
        assert pairs.frame.winfo_manager() and pairs.entry.instate(('!disabled',))
        result = app._phase6_committed_source_result
        assert result.diagnostics.warnings == ('WIRE_PULL_MIXED_L_PRIMARY_CHECK_ONLY',)
        part = api.project_wire_pull_left_mixed_l_primary_check_view(saved).strips[0]
        assert part.x_profile == _profile('left')
        assert result.geometry.part(part.part_key).formed_world_triangles == part.world_triangles
        assert part.part_key in {key for _, key in app.final_scene_view._hole_pick_artists}
        assert c.activate_part(part.part_key)
        root.update()
        assert app.final_scene_view.last_cutting_material[0].equals(part.render_data.material)
        assert app.part_var.get() == '左側 L 型主固定條'
        print('saved and reopened L, 3D mesh and 2D material matched', flush=True)
        for name in ('asksaveasfilename', 'askdirectory'):
            monkeypatch.setattr(filedialog, name, lambda **kw: dialogs.append(kw))
        app.output_export_button.invoke()
        root.update()
        assert not dialogs and errors == ['L 型主固定條只供檢查，不能輸出正式 DXF。'], (errors, callbacks)
        errors.clear()
        c.strip_remove_button.invoke()
        assert c._strip_pending and committed() == saved, c.status.get()
        c.strip_confirm_button.invoke()
        root.update()
        assert committed() == base, (c.status.get(), callbacks)
        assert app._wire_pull_mixed_body_pairs_controls.frame.winfo_manager()
        assert path.read_bytes() == original and target.read_bytes() == before
        assert not errors and not callbacks
        print('DXF blocked before chooser, withdrawal restored v25, both files unchanged')
    finally:
        root.destroy()
