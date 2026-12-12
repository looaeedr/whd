"""True Main selection, transaction and single-file export after one withdrawal."""
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest
from matplotlib.backend_bases import MouseEvent
from mpl_toolkits.mplot3d import proj3d

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_three_cover_fixed_pair_project import HOST, IDS, PAIRS, source


@pytest.mark.requires_tk_display
def test_main_withdraws_one_formal_independent_cover(tmp_path, source, monkeypatch):
    original, _ = source
    checked = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
        original, expected_snapshot=original, identity=HOST, pair_rows=PAIRS)
    formal = api.confirm_wire_pull_three_independent_cover_manufacturing_source(
        checked, expected_snapshot=checked, identity=HOST, manufacturing_confirmed=True)
    path = write_project(tmp_path / 'formal.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':formal})
    saved, output = tmp_path / 'two.p6fold', tmp_path / 'two.dxf'
    active, errors, callbacks, choices = [path], [], [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(active[0]))
    def choose_save(**k):
        target = output if 'DXF' in k.get('title', '') else saved
        choices.append(target)
        return str(target)

    monkeypatch.setattr(filedialog, 'asksaveasfilename', choose_save)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('composed must not ask for directory'))
    monkeypatch.setattr(messagebox, 'showerror', lambda _title, msg, **_: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *_a, **_k: None)
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_a, **_k: None)

    import gui
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *_a: callbacks.append(str(_a[-1]))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        ctl = designer._wire_pull_source_controls
        assert host.project_controller.committed_snapshot() == formal
        if ctl._assembly_face_mode.get() != 'cover':
            ctl.assembly_cover_mode_button.invoke()

        def keys():
            return tuple(p.part_key for p in designer._phase6_committed_source_result.geometry.parts)

        selected_key = 'left_independent_cover:' + IDS[1]
        def pick_selected():
            face = next(f for f in designer._phase6_committed_source_result.geometry.part(selected_key).mounting_faces
                        if f.face_id == 'outer')
            u0, v0, u1, v1 = face.flat_bounds
            xyz = tuple(o+(u1-u0)*u/2+(v1-v0)*v/2
                        for o,u,v in zip(face.world_origin,face.u_direction,face.v_direction))
            axis = ctl.axis
            canvas = axis.figure.canvas
            axis.view_init(elev=0, azim=180)
            canvas.draw()
            u,v,_ = proj3d.proj_transform(*xyz, axis.get_proj())
            x,y = axis.transData.transform((u,v))
            for kind in ('button_press_event', 'button_release_event'):
                canvas.callbacks.process(kind, MouseEvent(kind, canvas, x, y, button=1))
            root.update()
            assert ctl._three_selected_cover == IDS[1], ctl.status.get()

        assert not ctl.independent_cover_remove_button.instate(('disabled',))
        pick_selected()
        assert ctl.independent_cover_remove_button.invoke(), ctl.status.get()
        root.update()
        assert selected_key not in keys() and len(keys()) == 6
        assert host.project_controller.committed_snapshot() == formal
        assert designer._phase6_committed_source_dimensions == (640., 411., 223., 3.)
        designer.output_export_button.invoke()
        root.update()
        assert not choices and not output.exists() and '取消撤除預覽' in errors.pop()
        assert ctl.independent_cover_cancel_button.invoke(), ctl.status.get()
        root.update()
        assert len(keys()) == 7 and selected_key in keys()
        assert designer._phase6_committed_source_dimensions == (641., 411., 223., 3.)

        pick_selected()
        assert ctl.independent_cover_remove_button.invoke(), ctl.status.get()
        original_bytes = path.read_bytes()
        path.write_bytes(original_bytes + b'\n')
        assert not ctl.independent_cover_confirm_button.invoke()
        assert '來源已變更' in ctl.status.get()
        assert host.project_controller.committed_snapshot() == formal
        path.write_bytes(original_bytes)
        original_state = path.read_bytes(), path.stat().st_mtime_ns
        assert ctl.independent_cover_confirm_button.invoke(), ctl.status.get()
        root.update()
        after = host.project_controller.committed_snapshot()
        assert after['wire_pull_standard']['version'] == 27
        assert selected_key not in keys() and len(keys()) == 6
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved)['snapshot'] == after
        active[0] = saved
        previous_epoch = host.project_controller.project_load_epoch
        designer.project_file_menu.invoke(0)
        root.update()
        assert not errors and not callbacks, (errors, callbacks)
        assert host.project_controller.project_load_epoch > previous_epoch
        assert host.project_controller.project_path == str(saved)
        assert host.project_controller.committed_snapshot() == after
        assert selected_key not in keys() and len(keys()) == 6
        designer.output_export_button.invoke()
        root.update()
        doc = ezdxf.readfile(output)
        assert doc.units == 4 and not doc.audit().errors
        assert list(tmp_path.glob('*.dxf')) == [output]
        assert (path.read_bytes(), path.stat().st_mtime_ns) == original_state
        assert choices == [saved, output]
        assert not errors and not callbacks, (errors, callbacks)
    finally:
        root.destroy()
