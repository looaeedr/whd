"""Exercise the detached right CHECK through the real Main workspace."""
import os
import sys
from hashlib import sha256
import ezdxf
import tkinter as tk
from tkinter import filedialog, messagebox
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, write_project
from tests.test_issue3509_right_shared_strip_detached import source


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'), reason='requires native Tk display')
def test_right_check_preview_cancel_and_source_protection(tmp_path, monkeypatch):
    import gui
    import fold_designer_bridge as bridge
    from phase6_part_navigation import operator_part_label
    from mpl_toolkits.mplot3d import proj3d

    snapshot = source()
    path = write_project(tmp_path / 'right.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
    before = path.read_bytes()
    base_project = write_project(tmp_path / 'confirmed-original.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': source(opening=False)})
    original_out = tmp_path / 'prior-dxfs'
    original_out.mkdir()
    api.save_wire_pull_saved_project_dxf(
        base_project, original_out, expected_source_sha256=sha256(base_project.read_bytes()).hexdigest())
    old_dxfs = tuple(sorted(original_out.glob('*.dxf')))
    assert len(old_dxfs) == 4, old_dxfs
    for sheet in old_dxfs:
        doc = ezdxf.readfile(sheet)
        assert doc.units == 4 and not doc.audit().errors and len(doc.modelspace())
    def fingerprints():
        return {f.name: (sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns)
                for f in original_out.iterdir()}
    original_fingerprints = fingerprints()
    errors, callbacks = [], []
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    root.report_callback_exception = lambda *a: callbacks.append(a[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: errors.append(a[1]))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
        app.project_file_menu.invoke(0)
        root.update()
        controls = app._wire_pull_source_controls
        app.parameter_lock_button.invoke()
        root.update()
        geometry = app._phase6_committed_source_result.geometry
        face = next(f for f in geometry.part('box_body').mounting_faces if f.face_id == 'right')
        u0, v0, u1, _ = face.flat_bounds
        point = tuple(o + (u1-u0)/2*u + (75-v0)*v for o,u,v in zip(face.world_origin,face.u_direction,face.v_direction))
        assert api.pick_wire_pull_selectable_face(geometry, tuple(p+100*n for p,n in zip(point,face.outward_normal)), tuple(-n for n in face.outward_normal)) == ('box_body','right')
        axis = controls.axis
        axis.view_init(elev=0, azim=90, vertical_axis='y')
        canvas = axis.figure.canvas
        canvas.draw()
        x,y,_ = proj3d.proj_transform(*point, axis.get_proj())
        x,y = axis.transData.transform((x,y))
        widget = canvas.get_tk_widget()
        event = dict(x=round(x), y=widget.winfo_height()-round(y))
        widget.event_generate('<ButtonPress-1>', **event)
        widget.event_generate('<ButtonRelease-1>', **event)
        root.update()
        assert controls._mesh_selected_face == ('box_body','right')
        controls._mesh_confirm_face_button.invoke()
        root.update()
        assert controls._right_strip_frame.winfo_manager() == 'pack'
        for key, value in (('seam',979),('strip_t',3),('cover_t',3)):
            controls.right_strip_fields[key].set(str(value))
        controls.right_strip_use_screws.set(True)
        for fields, row in zip(controls.right_strip_screw_fields, ((966,180,9,13,0,5.3),(992,180,9,13,90,5.3))):
            for key, value in zip(('u','v','slot_width','slot_length','angle','diameter'),row):
                fields[key].set(str(value))
        controls.right_strip_preview_button.invoke()
        root.update()
        assert controls._right_strip_pending is not None, controls.status.get()
        result, keys = controls._right_strip_pending
        assert len(result.geometry.parts) == 7 and len(keys) == 3
        assert '不可正式出圖' in controls._check_banner.cget('text')
        assert keys <= {key for _, key in app.final_scene_view._hole_pick_artists}
        plot_text = tuple(t.get_text() for t in controls.axis.texts)
        assert any('雙蓋與固定條只供檢查，不可正式出圖。' in t for t in plot_text), plot_text
        assert not any('WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY' in t for t in plot_text)
        assert {key: operator_part_label(key) for key in keys} == {
            'right_shared_opening_cover_a': '右側蓋板一',
            'right_shared_opening_cover_b': '右側蓋板二',
            'right_shared_opening_u_strip': '右側 U 型固定條',
        }
        for key in keys:
            assert controls.activate_part(key)
            root.update()
            assert bridge._phase6_final_scene_view_request(app).render_data.visible_part_keys == (key,)
            assert app.final_scene_view.last_cutting_material[0].equals(result.geometry.part(key).render_data.material)
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: pytest.fail('preview reached save chooser'))
        pickers = []
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pickers.append('directory') or str(original_out))
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: pickers.append('open') or '')
        app.project_file_menu.invoke(2)
        error_count = len(errors)
        app.output_export_button.invoke()
        assert errors[-1] == '右側雙蓋與固定條仍在預覽，只供檢查，不可正式出圖。請先取消預覽。', errors
        root.update()
        assert len(errors) > error_count and not pickers, (errors, pickers)
        assert errors and path.read_bytes() == before and fingerprints() == original_fingerprints
        assert not controls.confirm()
        assert controls.cancel_right_strip()
        root.update()
        assert len(app._phase6_committed_source_result.geometry.parts) == 4
        assert not keys & {key for _, key in app.final_scene_view._hole_pick_artists}
        assert host.project_controller.committed_snapshot() == snapshot
        controls._select(('box_body','right'))
        controls._confirm_face()
        assert controls.preview_right_strip(), controls.status.get()
        controls.right_strip_fields['seam'].set('980')
        root.update()
        assert controls._right_strip_pending is None
        assert len(app._phase6_committed_source_result.geometry.parts) == 4
        assert path.read_bytes() == before and fingerprints() == original_fingerprints
        controls.right_strip_fields['seam'].set('979')
        controls._select(('box_body','right'))
        controls._confirm_face()
        assert controls.preview_right_strip(), controls.status.get()
        app._phase6_input_snapshot['width'] = -1
        controls._watch_right_strip()
        root.update()
        assert controls._right_strip_pending is None
        assert len(app._phase6_committed_source_result.geometry.parts) == 4
        assert path.read_bytes() == before and fingerprints() == original_fingerprints
        assert not callbacks

        # The watchdog must invalidate the detached scene when the saved source
        # file changes outside Main, while preserving an existing DXF exactly.
        controls.right_strip_fields['seam'].set('979')
        controls._select(('box_body','right'))
        controls._confirm_face()
        assert controls.preview_right_strip(), controls.status.get()
        path.write_bytes(before + b'\n')
        changed_project_bytes = path.read_bytes()
        root.after(600, root.quit)
        root.mainloop()
        assert controls._right_strip_pending is None
        assert len(app._phase6_committed_source_result.geometry.parts) == 4
        assert host.project_controller.committed_snapshot() == snapshot
        assert path.read_bytes() == changed_project_bytes
        assert fingerprints() == original_fingerprints
        assert not (tmp_path / 'preview-export.dxf').exists()
        print('FOUR_REAL_BASELINE_DXFS_MM_AUDIT_ZERO_SHA_MTIME_INTACT')
        assert not callbacks
    finally:
        root.destroy()
