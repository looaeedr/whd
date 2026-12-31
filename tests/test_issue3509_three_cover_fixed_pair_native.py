"""Real display witness, separate from the headless callback transaction test."""
import tkinter as tk
from tkinter import filedialog, messagebox

from matplotlib.backend_bases import MouseEvent
from mpl_toolkits.mplot3d import proj3d
import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import read_project
from tests.test_issue3509_three_cover_fixed_pair_project import PAIRS, source


@pytest.mark.requires_tk_display
def test_three_cover_native_pick_pairs_and_reopen(tmp_path, source, monkeypatch, caplog):
    import gui
    before, path = source
    raw = path.read_bytes()
    saved = tmp_path/'three-pairs.p6fold'
    choices, errors, callback_errors = [], [], []
    active = [path]

    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(active[0]))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_: choices.append(saved) or str(saved))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('CHECK must not open a chooser'))
    monkeypatch.setattr(messagebox, 'showerror', lambda _title, msg, **_: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showwarning', lambda _title, msg, **_: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_a, **_kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *_a, **_kw: True)
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *_a: callback_errors.append(str(_a[-1]))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        ctl = designer._wire_pull_source_controls
        if ctl._assembly_face_mode.get() != 'cover':
            ctl.assembly_cover_mode_button.invoke()
        axis = ctl.axis
        canvas = axis.figure.canvas
        axis.view_init(elev=0, azim=180)
        canvas.draw()

        for key, corners, rotation in PAIRS:
            part = designer._phase6_committed_source_result.geometry.part('left_independent_cover:'+key)
            face = next(f for f in part.mounting_faces if f.face_id == 'outer')
            u0, v0, u1, v1 = face.flat_bounds
            xyz = tuple(o+(u1-u0)*u/2+(v1-v0)*v/2
                        for o,u,v in zip(face.world_origin,face.u_direction,face.v_direction))
            u,v,_ = proj3d.proj_transform(*xyz, axis.get_proj())
            x,y = axis.transData.transform((u,v))
            for kind in ('button_press_event','button_release_event'):
                canvas.callbacks.process(kind, MouseEvent(kind,canvas,x,y,button=1))
            root.update()
            assert ctl.independent_fixed_id.get() == key, ctl.status.get()
            ctl.independent_fixed_bounds.set(','.join(map(str,corners)))
            ctl.independent_fixed_rotation.set(str(rotation))
            assert ctl.independent_fixed_collect_button.invoke(), ctl.status.get()
        assert ctl.independent_fixed_preview_button.invoke(), ctl.status.get()
        assert host.project_controller.committed_snapshot() == before
        assert ctl.independent_cover_confirm_button.invoke(), ctl.status.get()
        designer.project_file_menu.invoke(2)
        root.update()
        active[0] = saved
        designer.project_file_menu.invoke(0)
        root.update()
        assert choices == [saved] and not errors and not callback_errors, (errors, callback_errors)
        after = host.project_controller.committed_snapshot()
        assert after == read_project(saved)['snapshot']
        assert len(api.project_wire_pull_three_independent_cover_fixed_pairs_check(after).fixed_pairs) == 12
        saved_before = saved.read_bytes(), saved.stat().st_mtime_ns
        caplog.clear()
        designer.output_export_button.invoke()
        root.update()
        assert len(errors) == 1 and '配對孔' in errors[0] and '不可正式出圖' in errors[0]
        assert 'WIRE_PULL_' not in errors[0]
        assert 'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVER_FIXED_PAIRS_CHECK_ONLY' in caplog.text
        assert not callback_errors and choices == [saved] and path.read_bytes() == raw
        assert (saved.read_bytes(), saved.stat().st_mtime_ns) == saved_before
        assert host.project_controller.committed_snapshot() == after
    finally:
        root.destroy()
