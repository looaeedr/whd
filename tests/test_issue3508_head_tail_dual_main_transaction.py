import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_head_tail_flat_cover_check_main import (
    _assembly_dimension_title,
    _click_cover_outer_skin,
)
from tests.test_issue3508_wire_pull_front_face_selection import _click_face


@pytest.mark.requires_tk_display
def test_main_add_opposite_endcap_then_withdraw_only_selected_cover(tmp_path, monkeypatch):
    import gui

    spec = WirePullBoxSpec(637, 411, 223, 3)
    base = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
    def edit(snapshot, side, enabled):
        return api.edit_wire_pull_head_tail_flat_cover_source(
            snapshot, expected_snapshot=snapshot, identity=(side, 'outer'), enabled=enabled,
        )
    head = edit(base, 'head', True)
    both = edit(head, 'tail', True)
    tail = edit(both, 'head', False)
    native_head = write_project(tmp_path / 'head.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': head})
    read_path = [native_head]
    save_path = [tmp_path / 'both.p6fold']
    original = native_head.read_bytes()
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(read_path[0]))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(save_path[0]))
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: errors.append(a))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **kw: True)
    monkeypatch.setattr(messagebox, 'askokcancel', lambda *a, **kw: True)
    root = tk.Tk()
    root.geometry('1600x1000+0+0')
    root.report_callback_exception = lambda *a: errors.append(a[-1])
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        ds = host.fold_designer_app

        def open_cover_view():
            ds.project_file_menu.invoke(0)
            root.update()
            controls = ds._wire_pull_source_controls
            controls.assembly_cover_mode_button.invoke()
            root.update()
            assert not errors
            assert controls._assembly_face_mode.get() == 'cover'
            return controls

        def select(controls, side, *, installed):
            key = side + '_flat_cover' if installed else side
            panel = ds._phase6_assembly_panel_owner
            for part, var in panel.visible_vars.items():
                if bool(var.get()) != (part == key):
                    panel.checkbuttons[part].invoke()
                    root.update()
            controls.axis.view_init(elev=65 if side == 'head' else -65, azim=35, vertical_axis='y')
            controls.axis.figure.canvas.draw()
            if installed:
                _click_cover_outer_skin(root, controls, side)
            else:
                face = next(face for face in controls._geometry.part(side).mounting_faces
                            if face.face_id == 'outer')
                _click_face(root, controls, face)
            assert controls._mesh_selected_face == (side, 'outer')
            assert controls.assembly_cover_preview_button.instate(('!disabled',))

        def preview(controls, height, source):
            controls.assembly_cover_preview_button.invoke()
            root.update()
            assert controls._head_tail_check_pending is not None, controls.status.get()
            assert f'637 × {height} × 223 mm' in _assembly_dimension_title(ds)
            assert host.project_controller.committed_snapshot() == source

        def confirm(controls, expected, height):
            controls.assembly_cover_confirm_button.invoke()
            root.update()
            assert not errors
            assert host.project_controller.committed_snapshot() == expected, controls.status.get()
            assert f'637 × {height} × 223 mm' in _assembly_dimension_title(ds)

        controls = open_cover_view()
        select(controls, 'tail', installed=False)
        preview(controls, 417, head)
        controls.assembly_cover_cancel_button.invoke()
        root.update()
        assert controls._head_tail_check_pending is None
        assert host.project_controller.committed_snapshot() == head
        assert '637 × 414 × 223 mm' in _assembly_dimension_title(ds)
        select(controls, 'tail', installed=False)
        preview(controls, 417, head)
        confirm(controls, both, 417)
        ds.project_file_menu.invoke(2)
        root.update()
        assert read_project(save_path[0])['snapshot'] == both
        assert api.inspect_wire_pull_saved_export(save_path[0]).manufacturing_blocker == (
            'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY'
        )

        read_path[0] = save_path[0]
        both_bytes = read_path[0].read_bytes()
        controls = open_cover_view()
        select(controls, 'head', installed=True)
        preview(controls, 414, both)
        controls.assembly_cover_cancel_button.invoke()
        root.update()
        assert host.project_controller.committed_snapshot() == both
        assert '637 × 417 × 223 mm' in _assembly_dimension_title(ds)
        select(controls, 'head', installed=True)
        preview(controls, 414, both)
        confirm(controls, tail, 414)

        save_path[0] = tmp_path / 'tail.p6fold'
        ds.project_file_menu.invoke(2)
        root.update()
        read_path[0] = save_path[0]
        controls = open_cover_view()
        assert host.project_controller.committed_snapshot() == tail
        assert '637 × 414 × 223 mm' in _assembly_dimension_title(ds)
        assert {p.part_key for p in controls._geometry.parts} == {
            'box_body','head','tail','lid','tail_flat_cover',
        }
        assert native_head.read_bytes() == original
        assert (tmp_path / 'both.p6fold').read_bytes() == both_bytes
        assert not errors
    finally:
        root.destroy()
