from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from test_issue3509_three_cover_check_main import _source, _text, OPENINGS, ROWS, FACE, pytestmark


def test_three_cover_main_transaction(tmp_path, monkeypatch, caplog):
    from gui import Phase6PrimaryApplication
    from matplotlib.backend_bases import MouseEvent
    from mpl_toolkits.mplot3d import proj3d
    original,_ = _source()
    snapshot = api.edit_wire_pull_left_split_openings_source(original,identity=FACE,openings=OPENINGS,expected_snapshot=original)
    path = write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':snapshot})
    savepath = tmp_path/'saved.p6fold'
    ordinary=write_project(tmp_path/'ordinary.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':original})
    receipt=api.inspect_wire_pull_saved_export(ordinary)
    old=Path(next(iter(api.save_wire_pull_saved_project_dxf(ordinary,tmp_path/'formal',expected_source_sha256=receipt.source_sha256).values())))
    import ezdxf
    doc=ezdxf.readfile(old);assert doc.units == 4 and not doc.audit().errors
    before = (sha256(old.read_bytes()).hexdigest(),old.stat().st_mtime_ns)
    dialogs=[]; messages=[]; errors=[]
    root=tk.Tk(); root.geometry('1600x1050+0+0'); root.report_callback_exception=lambda *a: errors.append(a)
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
    monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw: dialogs.append(kw) or str(savepath))
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw: dialogs.append(kw) or str(tmp_path))
    for name in ('showerror','showinfo','showwarning'): monkeypatch.setattr(messagebox,name,lambda *a,**kw:messages.append(a))
    for name in ('askyesno','askyesnocancel','askokcancel'): monkeypatch.setattr(messagebox,name,lambda *a,**kw:False)
    try:
        host=Phase6PrimaryApplication(root);root.update(); designer=host.fold_designer_app; controller=host.project_controller
        designer.project_file_menu.invoke(0);root.update();controls=designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke();axis=controls.axis;canvas=axis.figure.canvas;axis.view_init(elev=0,azim=180);canvas.draw()
        def click(x,y,z):
            u,v,_=proj3d.proj_transform(x,y,z,axis.get_proj());px,py=axis.transData.transform((u,v))
            for kind in ('button_press_event','button_release_event'): canvas.callbacks.process(kind,MouseEvent(kind,canvas,px,py,button=1))
            root.update()
        click(-318.5,0,0); assert controls._mesh_selected_face==FACE
        controls.independent_cover_placements.set(_text(ROWS));assert controls.preview_independent_covers(),controls.status.get()
        assert controller.committed_snapshot()==snapshot
        assert controls.cancel_independent_covers();assert controller.committed_snapshot()==snapshot
        if controls._assembly_face_mode.get() != 'cover': controls.assembly_cover_mode_button.invoke()
        canvas.draw(); click(-318.5,0,0)
        assert controls.preview_independent_covers(),controls.status.get()
        old_epoch=controller.project_load_epoch
        designer.project_file_menu.invoke(0);root.update();controls=designer._wire_pull_source_controls
        assert controller.project_load_epoch != old_epoch
        assert not controls.confirm_independent_covers()
        assert controller.committed_snapshot()==snapshot
        if controls._assembly_face_mode.get() != 'cover': controls.assembly_cover_mode_button.invoke()
        axis=controls.axis;canvas=axis.figure.canvas;axis.view_init(elev=0,azim=180);canvas.draw();click(-318.5,0,0)
        controls.independent_cover_placements.set(_text(ROWS))
        assert controls.preview_independent_covers(),controls.status.get()
        controls.independent_cover_placements.set(_text(ROWS).replace('37,258','38,258',1))
        assert not controls.confirm_independent_covers()
        assert controller.committed_snapshot()==snapshot
        controls.independent_cover_placements.set(_text(ROWS))
        if controls._independent_detached_pending is not None: assert controls.cancel_independent_covers()
        if controls._assembly_face_mode.get() != 'cover': controls.assembly_cover_mode_button.invoke()
        canvas.draw(); click(-318.5,0,0)
        assert controls.preview_independent_covers(),controls.status.get()
        assert controls.confirm_independent_covers(),controls.status.get()
        assert controller.committed_snapshot()['wire_pull_standard']['version']==19
        designer.project_file_menu.invoke(2);root.update()
        assert savepath.exists()
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(savepath));designer.project_file_menu.invoke(0);root.update();controls=designer._wire_pull_source_controls
        assert controller.committed_snapshot()==read_project(savepath)['snapshot']
        dialogs.clear();messages.clear();designer.output_export_button.invoke();root.update()
        assert not dialogs and any('獨立蓋板' in str(m) and '不可正式出圖' in str(m) for m in messages)
        assert all('WIRE_PULL_' not in str(m) for m in messages)
        assert 'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVERS_CHECK_ONLY' in caplog.text
        assert (sha256(old.read_bytes()).hexdigest(),old.stat().st_mtime_ns)==before
        if controls._assembly_face_mode.get()!='cover': controls.assembly_cover_mode_button.invoke()
        axis=controls.axis;canvas=axis.figure.canvas;axis.view_init(elev=0,azim=180);canvas.draw()
        geom=designer._phase6_committed_source_result.geometry;face=geom.part('left_independent_cover:slice-c').mounting_faces[0];b=face.flat_bounds
        point=tuple(o+u*(b[2]-b[0])/2+v*(b[3]-b[1])/2 for o,u,v in zip(face.world_origin,face.u_direction,face.v_direction))
        click(*point);assert controls._three_selected_cover=='slice-c',controls.status.get()
        assert controls.preview_independent_covers(remove=True),controls.status.get();assert controls.confirm_independent_covers(),controls.status.get()
        current=controller.committed_snapshot();assert api.project_wire_pull_three_independent_covers_check(current).opening_ids==('slice-a','slice-b')
        assert current['wire_pull_standard']['manual'] == snapshot['wire_pull_standard']['manual']
        designer.project_file_menu.invoke(1); root.update()
        assert read_project(savepath)['snapshot'] == current
        designer.project_file_menu.invoke(0); root.update()
        assert api.project_wire_pull_three_independent_covers_check(controller.committed_snapshot()).opening_ids == ('slice-a','slice-b')
        assert controller.committed_snapshot()['wire_pull_standard']['manual'] == snapshot['wire_pull_standard']['manual']
        controls=designer._wire_pull_source_controls
        assert not controls.independent_cover_preview_button.instate(('disabled',))
        if controls._assembly_face_mode.get()!='cover': controls.assembly_cover_mode_button.invoke()
        axis=controls.axis; canvas=axis.figure.canvas; axis.view_init(elev=0,azim=180); canvas.draw()
        click(-318.5,0,0)
        assert controls._mesh_selected_face==FACE
        controls.independent_cover_placements.set(_text(ROWS[-1:]))
        assert controls.preview_independent_covers(),controls.status.get()
        assert controller.committed_snapshot()==current
        raw=savepath.read_bytes()
        savepath.write_bytes(raw+b'\n')
        try:
            assert not controls.confirm_independent_covers()
            assert controls.status.get() == '專案來源已變更，請重新開啟專案後再預覽三片蓋板。'
            assert controller.committed_snapshot()==current
        finally:
            savepath.write_bytes(raw)
        assert controls.cancel_independent_covers()
        if controls._assembly_face_mode.get()!='cover': controls.assembly_cover_mode_button.invoke()
        axis=controls.axis; canvas=axis.figure.canvas; axis.view_init(elev=0,azim=180); canvas.draw()
        click(-318.5,0,0)
        controls.independent_cover_placements.set(_text(ROWS[-1:]))
        assert controls.preview_independent_covers(),controls.status.get()
        assert controls.confirm_independent_covers(),controls.status.get()
        check_before=api.project_wire_pull_three_independent_covers_check(current)
        designer.project_file_menu.invoke(1); root.update()
        designer.project_file_menu.invoke(0); root.update()
        check_after=api.project_wire_pull_three_independent_covers_check(controller.committed_snapshot())
        assert check_after.opening_ids==('slice-a','slice-b','slice-c')
        assert all(check_after.geometry.part(p.part_key)==p for p in check_before.geometry.parts)
        assert all(j in check_after.geometry.joints for j in check_before.geometry.joints)
        assert controller.committed_snapshot()['wire_pull_standard']['manual']==snapshot['wire_pull_standard']['manual']
        dialogs.clear();messages.clear();designer.output_export_button.invoke();root.update()
        assert not dialogs and any('獨立蓋板' in str(m) and '不可正式出圖' in str(m) for m in messages)
        assert all('WIRE_PULL_' not in str(m) for m in messages)
        assert 'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVERS_CHECK_ONLY' in caplog.text
        assert (sha256(old.read_bytes()).hexdigest(),old.stat().st_mtime_ns)==before
        assert not errors
    finally:
        root.destroy()
