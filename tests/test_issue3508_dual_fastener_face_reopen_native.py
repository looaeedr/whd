from pathlib import Path
import pytest
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA,write_project,read_project
from gui import Phase6PrimaryApplication
from tests.test_issue3508_wire_pull_front_face_selection import _click_face

@pytest.mark.requires_tk_display
def test_formal_endcap_pairing_preserves_right_face_after_reopen(tmp_path, monkeypatch):
    work = tmp_path
    sp=WirePullBoxSpec(637,411,223,3)
    p=api.propose_wire_pull_holes(sp)
    p=api.set_wire_pull_head_opening(p,flat_bounds=(90,70,150,110))
    p=api.set_wire_pull_tail_opening(p,flat_bounds=(95,65,150,105))
    src=api.build_wire_pull_project_snapshot(sp,p)
    ids=(('head','outer'),('tail','outer'))
    for i in ids: src=api.edit_wire_pull_head_tail_flat_cover_source(src,expected_snapshot=src,identity=i,enabled=True)
    _,before=api.project_wire_pull_head_tail_flat_cover_source(src)
    bands={c.identity:dict(band_id=c.identity[0],band_polygon_uv=((90,115),(365,115),(365,145),(90,145)),centerline_uv=((100,130),(355,130)),overlay_joint=c.geometry.joints[-1].to_dict()) for c in before.cover_checks}
    checked=api.confirm_wire_pull_dual_endcap_fastener_check_source(src,expected_snapshot=src,bands=bands)
    formal=api.confirm_wire_pull_dual_endcap_fastener_manufacturing_source(checked,expected_snapshot=checked,identities=ids,manufacturing_confirmed=True)
    paths=[Path(write_project(work/f'case-{i}.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':x})) for i,x in ((20,src),(24,formal))]
    state=[None]; errors=[]; cb=[]
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(state[0]))
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: errors.append(args))
    marks=lambda:[(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in paths]
    before_marks=marks()
    values=[]
    for path in paths:
        state[0]=path
        root=tk.Tk()
        root.geometry('1460x940+0+0')
        root.report_callback_exception=lambda *args:cb.append(repr(args[-1]))
        try:
            host=Phase6PrimaryApplication(root); root.update()
            design=host.fold_designer_app
            design.project_file_menu.invoke(0); root.update()
            assert host.project_controller.committed_snapshot()==read_project(path)['snapshot'], (errors,cb)
            ctl=design._wire_pull_source_controls
            g=design._phase6_committed_source_result.geometry
            assert len(g.parts)==6
            face=next(f for f in g.part('box_body').mounting_faces if f.face_id=='right')
            ctl.axis.view_init(elev=0,azim=0); ctl.axis.figure.canvas.draw(); root.update()
            _click_face(root,ctl,face)
            val=(len(ctl._identities),ctl._mesh_selected_face)
            print(path.name,len(g.parts),val,flush=True)
            values.append(val)
            assert not errors and not cb,(errors,cb)
        finally:
            root.destroy()
    assert marks() == before_marks and not list(work.glob('*.dxf'))
    assert values[0] == (6, ('box_body', 'right')), values
    assert values[1] == (6, ('box_body', 'right')), values
    assert marks()==before_marks and not list(work.glob('*.dxf'))
