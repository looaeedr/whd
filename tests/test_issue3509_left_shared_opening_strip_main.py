"""Native Main opens and saves the persisted folded strip proof, without granting DXF."""
import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_shared_opening_folded_strip_check import make


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_opens_strip_two_covers_and_shared_screws_without_allowing_dxf(tmp_path, monkeypatch):
    import gui
    import fold_designer_bridge as bridge

    before=make(25.,3.)
    original=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':before})
    after,check=api.confirm_wire_pull_left_shared_opening_strip_check(before,expected_snapshot=before,
        identity=('box_body','left'),seam_u=130.,strip_thickness_mm=3.,cover_thickness_mm=3.,
        screws=(StripScrewPlacement('a',0,117.,180.,9.,13.,0,5.1),
                StripScrewPlacement('b',1,143.,180.,9.,13.,90,5.1)))
    confirmed=write_project(tmp_path/'strip-check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':after})
    before_bytes=confirmed.read_bytes()
    errors=[]; root=tk.Tk(); callbacks=[]
    root.report_callback_exception=lambda *_a: callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a[1]))
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('CHECK reached DXF chooser'))
    try:
        host=gui.Phase6PrimaryApplication(root)
        root.update()
        d=host.fold_designer_app
        def open_(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            d.project_file_menu.invoke(0);root.update()
        open_(original)
        assert host.project_controller.committed_snapshot()==before
        open_(confirmed)
        assert host.project_controller.committed_snapshot()==after and not errors
        result=d._phase6_committed_source_result
        keys=tuple(p.part_key for p in (check.strip,*check.covers))
        assert set(keys)<={key for _,key in d.final_scene_view._hole_pick_artists}
        for part in (check.strip,*check.covers):
            actual=result.geometry.part(part.part_key)
            assert actual.formed_world_triangles==part.world_triangles
            assert actual.render_data.material.equals(part.render_data.material)
        controls=d._wire_pull_source_controls
        assert 'Engine 來源驗證' in controls.status.get()
        assert controls.preview_button.instate(('disabled',))
        assert controls.activate_part(check.strip.part_key)
        root.update()
        assert bridge._phase6_final_scene_view_request(d).render_data.visible_part_keys==(check.strip.part_key,)
        assert d.final_scene_view.last_cutting_material[0].equals(check.strip.render_data.material)
        new=tmp_path/'strip-copy.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(new))
        d.project_file_menu.invoke(2)
        assert read_project(new)['snapshot']==after
        open_(new)
        assert host.project_controller.committed_snapshot()==after
        d.output_export_button.invoke();root.update()
        assert 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY' in errors[-1]
        assert confirmed.read_bytes()==before_bytes

        bad_payload=json.loads(before_bytes)
        bad_payload['snapshot']['wire_pull_standard']['left_shared_opening_strip_check']['base_sha256']='0'*64
        bad=tmp_path/'bad.p6fold'
        bad.write_text(json.dumps(bad_payload,ensure_ascii=False),encoding='utf-8')
        current=d._phase6_committed_source_result
        open_(bad)
        assert 'WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED' in errors[-1]
        assert host.project_controller.committed_snapshot()==after and d._phase6_committed_source_result is current
        assert sha256(confirmed.read_bytes()).hexdigest()==sha256(before_bytes).hexdigest()
        assert not callbacks
        open_(original)
        assert host.project_controller.committed_snapshot()==before
        assert not set(keys)&{key for _,key in d.final_scene_view._hole_pick_artists}
        assert controls.preview_button.instate(('!disabled',))
        assert not callbacks
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_operator_creates_cancels_saves_and_withdraws_folded_strip(tmp_path, monkeypatch):
    before = make(25., 3.)
    src = write_project(tmp_path/'original.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': before})
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: errors.append(a[1]))
    before_bytes = src.read_bytes()
    try:
        host = __import__('gui').Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app

        def open_project(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
            app.project_file_menu.invoke(0)
            root.update()
            assert not errors

        open_project(src)
        controls = app._wire_pull_source_controls
        app.parameter_lock_button.invoke()
        root.update()
        assert controls._strip_frame.winfo_manager() == 'pack'
        controls.strip_preview_button.invoke()
        assert controls._strip_pending is None

        # Click the original left skin below the aperture in the true assembly.
        from mpl_toolkits.mplot3d import proj3d
        g = app._phase6_committed_source_result.geometry
        face = next(face for face in g.part('box_body').mounting_faces if face.face_id == 'left')
        u0, v0, u1, _ = face.flat_bounds
        point = tuple(o + (u1-u0)/2*u + (75-v0)*v for o,u,v in
                      zip(face.world_origin, face.u_direction, face.v_direction))
        normal = face.outward_normal
        assert api.pick_wire_pull_selectable_face(g, tuple(p+100*n for p,n in zip(point,normal)),
                                                 tuple(-n for n in normal)) == ('box_body','left')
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
        assert controls._mesh_selected_face == ('box_body','left')
        controls._mesh_confirm_face_button.invoke()
        root.update()
        assert controls._confirmed_face == ('box_body', 'left')
        controls.strip_fields['seam'].set('130')
        controls.strip_fields['thickness'].set('3')
        for fields, data in zip(controls.strip_screw_fields, ((117,180,9,13,0,5.3),(143,180,9,13,90,5.3))):
            for key, value in zip(('u','v','slot_width','slot_length','angle','diameter'), data):
                fields[key].set(str(value))
        controls.strip_preview_button.invoke()
        root.update()
        assert controls._strip_pending is not None, controls.status.get()
        _, candidate, _ = controls._preview
        assert host.project_controller.committed_snapshot()==before
        assert candidate['wire_pull_standard']['version']==11
        proof=api.project_wire_pull_left_shared_opening_strip_check_view(candidate)
        result=app._phase6_committed_source_result
        assert {p.part_key for p in (*proof.covers,proof.strip)} <= {key for _,key in app.final_scene_view._hole_pick_artists}
        assert result.geometry.part(proof.strip.part_key).formed_world_triangles==proof.strip.world_triangles
        controls.strip_fields['seam'].set('131')
        controls.strip_confirm_button.invoke()
        assert host.project_controller.committed_snapshot()==before
        assert '已變更' in controls.status.get()
        controls.strip_cancel_button.invoke()
        root.update()
        assert controls._strip_pending is None and src.read_bytes()==before_bytes
        assert proof.strip.part_key not in {key for _,key in app.final_scene_view._hole_pick_artists}

        controls.strip_fields['seam'].set('130')
        controls.strip_preview_button.invoke()
        assert controls._strip_pending is not None, controls.status.get()
        controls.strip_confirm_button.invoke()
        root.update()
        assert host.project_controller.committed_snapshot()==candidate, controls.status.get()
        path=tmp_path/'strip-created.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(path))
        app.project_file_menu.invoke(2)
        root.update()
        assert read_project(path)['snapshot']==candidate and not errors
        open_project(path)

        # Exercise the ordinary Main export button on the actual reopened v11.
        import ezdxf
        export_dir=tmp_path/'main-dxf'; export_dir.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(export_dir))
        monkeypatch.setattr(messagebox,'showinfo',lambda *args,**kw:None)
        app.output_export_button.invoke(); root.update()
        assert not errors,errors
        receipt=api.inspect_wire_pull_saved_export(path,expected_snapshot=candidate)
        assert receipt.manufacturing_blocker is None
        assert {f.stem for f in export_dir.glob('*.dxf')}==set(receipt.part_keys)
        for f in export_dir.glob('*.dxf'):
            drawing=ezdxf.readfile(f)
            assert drawing.units==4 and not drawing.audit().errors
        drawing=ezdxf.readfile(export_dir/(proof.strip.part_key+'.dxf'))
        bores=[e for e in drawing.modelspace().query('CIRCLE')
               if e.dxf.layer=='CUTTING' and e.dxf.radius==2.65]
        assert len(bores)==2
        controls=app._wire_pull_source_controls
        controls.strip_remove_button.invoke()
        root.update()
        assert controls._strip_pending is not None, controls.status.get()
        assert host.project_controller.committed_snapshot()==candidate
        controls.strip_cancel_button.invoke()
        assert host.project_controller.committed_snapshot()==candidate
        controls.strip_remove_button.invoke()
        controls.strip_confirm_button.invoke()
        root.update()
        assert host.project_controller.committed_snapshot()==before, controls.status.get()
        assert src.read_bytes()==before_bytes and not errors
    finally:
        root.destroy()
