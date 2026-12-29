"""Exercise the detached right CHECK through the real Main workspace."""
import os
import sys
from hashlib import sha256
import ezdxf
import tkinter as tk
from tkinter import filedialog, messagebox
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from ae_engine import WirePullBoxSpec


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'), reason='requires native Tk display')
def test_right_cover_individual_thickness_main(tmp_path, monkeypatch):
    import gui
    import fold_designer_bridge as bridge
    from phase6_part_navigation import operator_part_label
    from mpl_toolkits.mplot3d import proj3d

    spec = WirePullBoxSpec(637, 411, 223, 3, left_return_material_mm=25, right_return_material_mm=25)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=(929,125,1029,265))
    proposal = api.set_wire_pull_head_opening(proposal, flat_bounds=(90,70,150,110))
    proposal = api.set_wire_pull_tail_opening(proposal, flat_bounds=(95,65,150,105))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    identities = (('head','outer'), ('tail','outer'))
    for identity in identities:
        source = api.edit_wire_pull_head_tail_flat_cover_source(
            source, expected_snapshot=source, identity=identity, enabled=True)
    _, view = api.project_wire_pull_head_tail_flat_cover_source(source)
    bands = {cover.identity: dict(
        band_id=cover.identity[0], overlay_joint=cover.geometry.joints[-1].to_dict(),
        band_polygon_uv=((90,115),(365,115),(365,145),(90,145)),
        centerline_uv=((100,130),(355,130))) for cover in view.cover_checks}
    checked = api.confirm_wire_pull_dual_endcap_fastener_check_source(
        source, expected_snapshot=source, bands=bands)
    formal = api.confirm_wire_pull_dual_endcap_fastener_manufacturing_source(
        checked, expected_snapshot=checked, identities=identities, manufacturing_confirmed=True)
    path = write_project(tmp_path / 'confirmed-v24.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': formal})
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    snapshot = read_project(path)['snapshot']
    original_out = tmp_path / 'prior-dxfs'
    original_out.mkdir()
    out = original_out / 'original.dxf'
    receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=snapshot)
    assert len(receipt.part_keys) == 6
    api.save_wire_pull_saved_project_composed_dxf(path, out, expected_source_sha256=receipt.source_sha256)
    old_dxfs = (out,)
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
        controls.right_strip_fields['cover_t'].set('2')
        controls.right_strip_fields['cover_t_b'].set('4')
        controls.right_strip_use_screws.set(True)
        for fields, row in zip(controls.right_strip_screw_fields, ((966,180,9,13,0,5.3),(992,180,9,13,90,5.3))):
            for key, value in zip(('u','v','slot_width','slot_length','angle','diameter'),row):
                fields[key].set(str(value))
        controls.right_strip_preview_button.invoke()
        root.update()
        assert controls._right_strip_pending is not None, controls.status.get()
        result, keys = controls._right_strip_pending
        assert len(result.geometry.parts) == 9 and len(keys) == 3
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
        assert errors and (path.read_bytes(), path.stat().st_mtime_ns) == before and fingerprints() == original_fingerprints
        assert not controls.confirm()
        assert controls.cancel_right_strip()
        root.update()
        assert len(app._phase6_committed_source_result.geometry.parts) == 6
        assert not keys & {key for _, key in app.final_scene_view._hole_pick_artists}
        assert host.project_controller.committed_snapshot() == snapshot
        assert result.geometry.parts[:6] == geometry.parts
        assert result.geometry.joints[:len(geometry.joints)] == geometry.joints
        assert not callbacks
        print('TRUE_MAIN_NINE_PART_CHECK; CANCEL_TO_SIX; OLD_DXF_SHA_MTIME_INTACT')
        # Start from the same six real parts, confirm explicitly and use
        # the user's actual File menu (not direct test reconstruction).
        controls.right_strip_preview_button.invoke()
        root.update()
        assert controls._right_strip_pending is not None, controls.status.get()
        assert not controls.right_strip_confirm_button.instate(('disabled',))
        controls.right_strip_confirm_button.invoke()
        root.update()
        committed = host.project_controller.committed_snapshot()
        assert committed['wire_pull_standard']['version'] == 37, (errors, controls.status.get())
        assert committed['wire_pull_standard']['right_shared_strip_check']['cover_thickness_by_id_mm'] == {'right_shared_opening_cover_a':2.,'right_shared_opening_cover_b':4.}
        assert not controls._right_strip_pending
        assert len(app._phase6_committed_source_result.geometry.parts) == 9
        saved_path = tmp_path / 'right-confirmed-check.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(saved_path))
        app.project_file_menu.invoke(2)
        root.update()
        assert saved_path.exists(), (errors, controls.status.get())
        assert read_project(saved_path)['snapshot'] == committed
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(saved_path))
        app.project_file_menu.invoke(0)
        root.update()
        controls = app._wire_pull_source_controls
        assert str(host.project_controller.project_path) == str(saved_path), errors
        assert len(app._phase6_committed_source_result.geometry.parts) == 9
        assert controls.right_strip_fields['cover_t'].get() == '2.0'
        assert controls.right_strip_fields['cover_t_b'].get() == '4.0'
        from ae_engine.assembly_geometry_primitives import triangle_bounds
        for key,t in (('right_shared_opening_cover_a',2.),('right_shared_opening_cover_b',4.)):
            assert triangle_bounds(app._phase6_committed_source_result.geometry.part(key).formed_world_triangles)[0] == pytest.approx((318.5,318.5+t))
        assert keys <= {key for _, key in app.final_scene_view._hole_pick_artists}
        assert '不可正式出圖' in controls._check_banner.cget('text')
        assert not controls.right_strip_withdraw_button.instate(('disabled',))
        pickers.clear()
        app.output_export_button.invoke()
        assert '右側雙蓋與固定條僅供檢查' in errors[-1], errors
        assert not pickers and fingerprints() == original_fingerprints
        assert controls.activate_part('right_shared_opening_u_strip')
        root.update()
        assert bridge._phase6_final_scene_view_request(app).render_data.visible_part_keys == ('right_shared_opening_u_strip',)
        assert app.final_scene_view.last_cutting_material[0].equals(
            result.geometry.part('right_shared_opening_u_strip').render_data.material)
        controls.right_strip_withdraw_button.invoke()
        root.update()
        assert host.project_controller.committed_snapshot() == snapshot, controls.status.get()
        assert len(app._phase6_committed_source_result.geometry.parts) == 6
        assert read_project(saved_path)['snapshot'] == committed
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before
        assert fingerprints() == original_fingerprints and not callbacks
        print('TRUE_MAIN_RIGHT_CHECK_SAVE_OPEN_WITHDRAW; OLD_DXF_SHA_MTIME_INTACT')
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
        app.project_file_menu.invoke(0); root.update()
        controls=app._wire_pull_source_controls
        app.parameter_lock_button.invoke(); root.update()
        controls._select(('box_body','right')); controls._confirm_face(); root.update()
        for key,value in (('seam',979),('strip_t',3),('cover_t',4),('cover_t_b',2)):
            controls.right_strip_fields[key].set(str(value))
        controls.right_strip_use_screws.set(True)
        for fields,row in zip(controls.right_strip_screw_fields,((966,180,9,13,0,5.3),(992,180,9,13,90,5.3))):
            for key,value in zip(('u','v','slot_width','slot_length','angle','diameter'),row): fields[key].set(str(value))
        controls.right_strip_preview_button.invoke();root.update()
        assert controls._right_strip_pending is not None, controls.status.get()
        controls.right_strip_confirm_button.invoke();root.update()
        swap=host.project_controller.committed_snapshot()
        assert swap['wire_pull_standard']['right_shared_strip_check']['cover_thickness_by_id_mm']=={'right_shared_opening_cover_a':4.,'right_shared_opening_cover_b':2.}
        swap_path=tmp_path/'right-swapped.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw: str(swap_path))
        app.project_file_menu.invoke(2);root.update()
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw: str(swap_path))
        app.project_file_menu.invoke(0);root.update()
        controls=app._wire_pull_source_controls
        for key,t in (('right_shared_opening_cover_a',4.),('right_shared_opening_cover_b',2.)):
            assert triangle_bounds(app._phase6_committed_source_result.geometry.part(key).formed_world_triangles)[0]==pytest.approx((318.5,318.5+t))
        assert fingerprints()==original_fingerprints and not callbacks
        legacy_rows=tuple(dict(group_id=f'right-{i+1}',cover_index=i,host_u=u,host_v=180.,
            cover_slot_width_mm=9.,cover_slot_length_mm=13.,cover_slot_rotation_deg=angle,strip_diameter_mm=5.3)
            for i,(u,angle) in enumerate(((966.,0),(992.,90))))
        legacy,_=api.confirm_wire_pull_right_shared_strip_check_source(snapshot,expected_snapshot=snapshot,
            identity=('box_body','right'),seam_u=979.,strip_thickness_mm=3.,cover_thickness_mm=3.,screw_rows=legacy_rows)
        legacy_path=write_project(tmp_path/'legacy-check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':legacy})
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(legacy_path))
        app.project_file_menu.invoke(0);root.update()
        controls=app._wire_pull_source_controls
        assert controls.right_strip_fields['cover_t'].get()=='3.0'
        assert controls.right_strip_fields['cover_t_b'].get()==''
        for key in ('right_shared_opening_cover_a','right_shared_opening_cover_b'):
            assert triangle_bounds(app._phase6_committed_source_result.geometry.part(key).formed_world_triangles)[0]==pytest.approx((318.5,321.5))
        pickers.clear();app.output_export_button.invoke();root.update()
        assert not pickers and fingerprints()==original_fingerprints and not callbacks

    finally:
        root.destroy()
