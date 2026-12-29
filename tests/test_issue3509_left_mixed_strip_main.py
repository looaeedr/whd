"""True Main: mixed shared aperture uses the existing assembly and file paths."""
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_mixed_strip_junction import _source


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_mixed_strip_selected_face_preview_save_reopen_and_withdraw(tmp_path, monkeypatch, caplog):
    from mpl_toolkits.mplot3d import proj3d
    import gui

    base = _source()
    source = write_project(tmp_path/'source.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=base))
    original = source.read_bytes()
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    errors, callbacks = [], []
    root.report_callback_exception = lambda *args: callbacks.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda _title, message, **_: errors.append(message))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        controller = host.project_controller

        def open_(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(path))
            app.project_file_menu.invoke(0)
            root.update()
            assert not errors and not callbacks

        open_(source)
        controls = app._wire_pull_source_controls
        app.parameter_lock_button.invoke()
        root.update()
        controls._strip_axis_picker.current(2)
        controls._strip_axis_picker.event_generate('<<ComboboxSelected>>')
        control = controls.strip_fields
        control['seam'].set('130')
        control['thickness'].set('2')
        controls.mixed_strip_seam_v.set('195')
        controls.mixed_strip_rows.set(
            'p,主,1,100,185,9,13,0,5.3;a,低段,1,118,146,9,13,0,5.3;b,高段,4,143,244,9,13,0,5.3')
        controls.strip_preview_button.invoke()
        assert controls._strip_pending is None
        geometry = app._phase6_committed_source_result.geometry
        face = next(face for face in geometry.part('box_body').mounting_faces if face.face_id=='left')
        u0, v0, u1, _ = face.flat_bounds
        point = tuple(o+(u1-u0)/2*u+(75-v0)*v for o,u,v in
                      zip(face.world_origin, face.u_direction, face.v_direction))
        normal = face.outward_normal
        assert api.pick_wire_pull_selectable_face(
            geometry, tuple(p+100*n for p,n in zip(point,normal)), tuple(-n for n in normal),
        ) == ('box_body','left')
        axis = controls.axis
        axis.view_init(elev=0, azim=270, vertical_axis='y')
        canvas = axis.figure.canvas
        canvas.draw()
        x,y,_ = proj3d.proj_transform(*point, axis.get_proj())
        x,y = axis.transData.transform((x,y))
        widget = canvas.get_tk_widget()
        event = dict(x=round(x), y=widget.winfo_height()-round(y))
        widget.event_generate('<ButtonPress-1>', **event)
        widget.event_generate('<ButtonRelease-1>', **event)
        root.update()
        controls._mesh_confirm_face_button.invoke()
        assert controls._confirmed_face == ('box_body','left')

        controls.strip_preview_button.invoke()
        root.update()
        assert controls._strip_pending, controls.status.get()
        assert controller.committed_snapshot() == base
        assert len(app._phase6_committed_source_result.geometry.parts) == 11
        source.write_bytes(original+b'\n')
        controls.strip_confirm_button.invoke()
        assert controller.committed_snapshot() == base
        assert controls.status.get() == '固定條的專案來源已變更，請重新開啟專案後再預覽。'
        assert 'WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED' in caplog.text
        source.write_bytes(original)
        controls.strip_cancel_button.invoke()
        root.update()
        assert len(app._phase6_committed_source_result.geometry.parts) == 4

        controls.strip_preview_button.invoke()
        controls.strip_confirm_button.invoke()
        root.update()
        committed = controller.committed_snapshot()
        assert committed['wire_pull_standard']['version'] == 25, controls.status.get()
        target = tmp_path/'mixed.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_: str(target))
        app.project_file_menu.invoke(2)
        assert read_project(target)['snapshot'] == committed
        open_(target)
        controls = app._wire_pull_source_controls
        check = api.project_wire_pull_left_mixed_u_strip_project_check_view(committed)
        faces = {key for _,key in app.final_scene_view._hole_pick_artists}
        for part in (*check.strips, *check.covers):
            assert part.part_key in faces
            actual = app._phase6_committed_source_result.geometry.part(part.part_key)
            assert actual.formed_world_triangles == part.world_triangles
        assert '不可正式出圖' in controls.status.get()
        assert controls.preview_button.instate(('disabled',))
        assert controls.activate_part(check.strips[0].part_key)
        root.update()
        assert app.part_var.get() == "左側主固定條"
        assert app.final_scene_view.last_cutting_material[0].equals(check.strips[0].render_data.material)
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_: pytest.fail('CHECK opened DXF chooser'))
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('CHECK opened DXF chooser'))
        app.output_export_button.invoke()
        root.update()
        assert errors.pop() == '混合固定條目前只供檢查，不能輸出正式 DXF。'
        assert 'WIRE_PULL_MIXED_U_STRIP_CHECK_ONLY' in caplog.text
        saved_bytes = target.read_bytes()
        controls.strip_remove_button.invoke()
        assert len(app._phase6_committed_source_result.geometry.parts) == 4
        controls.strip_cancel_button.invoke()
        assert len(app._phase6_committed_source_result.geometry.parts) == 11
        controls.strip_remove_button.invoke()
        controls.strip_confirm_button.invoke()
        assert controller.committed_snapshot() == base
        assert len(app._phase6_committed_source_result.geometry.parts) == 4
        assert target.read_bytes() == saved_bytes and source.read_bytes() == original
        assert not errors and not callbacks
    finally:
        root.destroy()


def test_wire_pull_cover_and_strip_labels_keep_stable_identity():
    import fold_designer_bridge as bridge
    import phase6_part_navigation as nav

    labels = {
        "head_flat_cover": "封頭外貼平蓋",
        "tail_flat_cover": "封尾外貼平蓋",
        "left_mixed_u_strip_primary": "左側主固定條",
        "left_mixed_u_strip_branch_min": "左側固定條（低段）",
        "left_mixed_u_strip_branch_max": "左側固定條（高段）",
        **{f"left_mixed_cover_{i}": f"左側蓋板 {i}" for i in range(1, 5)},
    }
    for key, expected in labels.items():
        assert bridge._phase6_part_label(key) == expected
        selected = nav.resolve_navigation(
            labels, nav.NavigationRequest(requested_key=key)
        )
        assert selected.resolved_key == key
    custom = {"custom_parts": {"items": {"custom:17": {"display_name": "自訂名稱"}}}}
    assert nav.operator_part_label("custom:17", snapshot=custom) == "自訂名稱"
    assert nav.operator_part_label("left_mixed_cover_5") == "left_mixed_cover_5"


def test_mixed_strip_operator_errors_show_chinese_and_keep_codes_in_diagnostics(caplog):
    from gui_modules.application.wire_pull_operator_copy import strip_error_text

    assert strip_error_text(ValueError('WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED')) == (
        '固定條的專案來源已變更，請重新開啟專案後再預覽。'
    )
    assert strip_error_text(ValueError('WIRE_PULL_MIXED_U_STRIP_CHECK_ONLY')) == (
        '混合固定條目前只供檢查，不能輸出正式 DXF。'
    )
    native_error = ValueError("could not convert string to float: 'abc'")
    assert '數字' in strip_error_text(native_error)
    unknown = 'WIRE_PULL_FUTURE_UNTRANSLATED_CODE'
    message = strip_error_text(ValueError(unknown))
    assert message == '固定條操作未完成，請檢查來源及輸入後重試。'
    assert unknown in caplog.text and unknown not in message
