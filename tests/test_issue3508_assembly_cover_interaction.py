"""Real Main assembly display and source-backed face-to-cover operation."""
import os
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
from pathlib import Path
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_wire_pull_front_face_selection import _click_face


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_main_wire_pull_assembly_visibility_and_face_cover(tmp_path, monkeypatch):
    import gui
    spec = WirePullBoxSpec(637, 411, 223, 4)
    anchor = FeatureAnchor.ABSOLUTE_FINISHED_FACE
    manual = (("box_body", (CircleFeature(8, anchor, Vec2(132.5, 125.5)),
                            CircleFeature(2, anchor, Vec2(175, 200), layer="MARKING"))),)
    source = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec, manual=manual))
    project=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    raw=project.read_bytes(); out=tmp_path/'old-dxf'; out.mkdir()
    receipt=api.inspect_wire_pull_saved_export(project)
    api.save_wire_pull_saved_project_dxf(project,out,expected_source_sha256=receipt.source_sha256)
    fingerprints=lambda: {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}
    old=fingerprints(); root=tk.Tk();root.geometry('1600x1000+0+0'); errors=[]
    root.report_callback_exception=lambda *a:errors.append(a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *a,**k:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**k:True)
    monkeypatch.setattr(messagebox,'askokcancel',lambda *a,**k:True)
    import faulthandler
    faulthandler.dump_traceback_later(90)
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(project))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();d=host.fold_designer_app
        d.project_file_menu.invoke(0);root.update(); ctl=d._wire_pull_source_controls
        assert d._phase6_3d_display_mode=='assembly'
        panel=d._phase6_assembly_panel_owner
        assert ctl.assembly_cover_mode_button.winfo_viewable()
        ctl.assembly_cover_mode_button.invoke(); root.update()
        assert ctl._assembly_face_mode.get() == 'cover'
        assert {'box_body','head','tail','lid'} <= set(panel.checkbuttons)
        def artists():return {key for artist,key in d.final_scene_view._hole_pick_artists if artist.get_visible()}
        assert {'box_body','head','tail','lid'} <= artists()
        panel.checkbuttons['head'].invoke();root.update()
        assert not panel.visible_vars['head'].get() and 'head' not in artists()
        head_face=next(f for f in ctl._geometry.part('head').mounting_faces if f.face_id=='outer')
        ctl.axis.view_init(elev=65,azim=35,vertical_axis='y');ctl.axis.figure.canvas.draw()
        _click_face(root,ctl,head_face);assert ctl._mesh_selected_face != ('head','outer')
        panel.checkbuttons['head'].invoke();root.update();assert 'head' in artists()
        for key in ('box_body', 'tail', 'lid'):
            panel.checkbuttons[key].invoke(); root.update(); assert key not in artists()
            panel.checkbuttons[key].invoke(); root.update(); assert key in artists()
        baseline_mesh={p.part_key:p.formed_world_triangles for p in d._phase6_committed_source_result.geometry.parts}
        face=next(f for f in ctl._geometry.part('box_body').mounting_faces if f.face_id=='left')
        ctl.axis.view_init(elev=20,azim=270,vertical_axis='y');ctl.axis.figure.canvas.draw()
        _click_face(root,ctl,face);assert ctl._mesh_selected_face==('box_body','left')
        assert not ctl.left_opening_enabled.get() and not ctl.left_cover_enabled.get()
        assert ctl.assembly_cover_preview_button.winfo_viewable()
        ctl.assembly_cover_preview_button.invoke();root.update()
        assert ctl._preview is not None, ctl.status.get()
        assert host.project_controller.committed_snapshot()==source
        assert 'left_flat_cover' in artists() and d._phase6_3d_display_mode=='assembly'
        ctl.assembly_cover_cancel_button.invoke();root.update()
        assert host.project_controller.committed_snapshot()==source and 'left_flat_cover' not in artists()
        ctl.axis.view_init(elev=20,azim=270,vertical_axis='y');ctl.axis.figure.canvas.draw()
        _click_face(root,ctl,face)
        ctl.assembly_cover_preview_button.invoke();root.update();assert ctl._preview is not None,ctl.status.get()
        ctl.assembly_cover_confirm_button.invoke();root.update()
        confirmed=host.project_controller.committed_snapshot()
        assert confirmed!=source and 'left_flat_cover' in artists() and d._phase6_3d_display_mode=='assembly'
        assert confirmed['wire_pull_standard']['left_flat_cover']['thickness_mm'] == 4
        assert confirmed['wire_pull_standard']['manual'] == source['wire_pull_standard']['manual']
        panel.checkbuttons['left_flat_cover'].invoke(); root.update(); assert 'left_flat_cover' not in artists()
        panel.checkbuttons['left_flat_cover'].invoke(); root.update(); assert 'left_flat_cover' in artists()
        assert all(d._phase6_committed_source_result.geometry.part(k).formed_world_triangles == mesh for k,mesh in baseline_mesh.items())
        assert fingerprints()==old and project.read_bytes()==raw and not errors
        saved=tmp_path/'saved.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **k:str(saved))
        d.project_file_menu.invoke(2);root.update();assert read_project(saved)['snapshot']==confirmed
        d.renderer.canvas.draw(); d.renderer.canvas.figure.savefig(str(Path(os.environ.get('WHD_ASSEMBLY_EVIDENCE',str(tmp_path)))/'assembly-green.png'))
        from PIL import ImageGrab
        ImageGrab.grab(xdisplay=os.environ['DISPLAY']).save(str(Path(os.environ.get('WHD_ASSEMBLY_EVIDENCE',str(tmp_path)))/'main-assembly-green.png'))
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(saved))
        d.project_file_menu.invoke(0);root.update();assert host.project_controller.committed_snapshot()==confirmed
    finally:
        faulthandler.cancel_dump_traceback_later()
        root.destroy()
