"""#3317 exact saved W620 2D review (not a manufacturing gate)."""
from pathlib import Path
from hashlib import sha256
from copy import deepcopy
from collections import Counter
import shutil

import ezdxf
import pytest
from shapely.geometry import Polygon
import phase6_project_file as project
from ae_engine import manufacturing_api as api

FIXTURE = Path(__file__).parent / "fixtures" / "whd3317_w620_marked_fresh_open.p6fold"
SHA = "3322af70eba6b966b959b02d34a6af11af53dd0ded651261f5426b40bc649685"


def saved(tmp_path):
    source = tmp_path / "W620-saved.p6fold"
    shutil.copyfile(FIXTURE, source)
    assert sha256(source.read_bytes()).hexdigest() == SHA
    return source, project.read_project(source)["snapshot"]


def out(source, snapshot, target, guard=lambda: None):
    return api.save_tail_v_2d_review_dxf(source, snapshot, target,
                                        expected_source_sha256=SHA, pre_commit_guard=guard)


def verify(dxf):
    document = ezdxf.readfile(dxf)
    assert document.header["$INSUNITS"] == 4 and not document.audit().errors
    assert Counter(e.dxf.layer for e in document.modelspace()) == {"CUTTING":5,"BEND":5,"MARKING":1}
    mark, = document.modelspace().query('LWPOLYLINE[layer=="MARKING"]')
    assert mark.closed and Polygon(mark.get_points("xy")).area == 16.
    assert Polygon(mark.get_points("xy")).bounds == (3.,18.,7.,22.)
    openings = [Polygon(e.get_points("xy")) for e in document.modelspace().query('LWPOLYLINE[layer=="CUTTING"]') if e.closed]
    assert any(abs(p.area-80.) < 1e-8 for p in openings)


def test_exact_saved_review_preserves_original_stock_and_ink(tmp_path):
    source, snapshot = saved(tmp_path)
    original = source.read_bytes(), source.stat().st_mtime_ns
    preview = api.project_saved_tail_v_marking_preview(source,snapshot,expected_source_sha256=SHA)
    mark, = [p for p in preview.scene.primitives if getattr(p,"semantic_id",None)=="WHD_VAULT_ENDCAP_FACTORY_SQUARE_V1"]
    assert preview.material.covers(Polygon([(p.x,p.y) for p in mark.points]))
    assert len(preview.fold_guides)==5
    with pytest.raises(ValueError):
        api.reject_tail_lower_v_preview_for_dxf(preview)
    target = tmp_path / "sharp_REVIEW_ONLY_NOT_FOR_NC.dxf"
    out(source,snapshot,target)
    verify(target)
    before = target.read_bytes(),target.stat().st_mtime_ns
    with pytest.raises(FileExistsError):
        out(source,snapshot,target)
    assert (target.read_bytes(),target.stat().st_mtime_ns)==before
    assert (source.read_bytes(),source.stat().st_mtime_ns)==original
    # Preserve the earlier draft's distinct atomic byte-seal rejection:
    # a guard may run after serialization, but must not publish altered ink.
    late = tmp_path/"late-mark_REVIEW_ONLY_NOT_FOR_NC.dxf"
    seen = []
    def mutate_staged():
        staged = tuple(tmp_path.glob(".whd-tail-review-*/"+late.name))
        if staged:
            assert len(staged)==1
            doc = ezdxf.readfile(staged[0])
            ink, = doc.modelspace().query('LWPOLYLINE[layer=="MARKING"]')
            ink.translate(1.,0.,0.)
            doc.saveas(staged[0])
            seen.append(staged[0])
    with pytest.raises(ValueError,match="WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED"):
        out(source,snapshot,late,mutate_staged)
    assert seen and not late.exists()
    assert not tuple(tmp_path.glob(".whd-tail-review-*"))
    # Python equality aliases a false setting and numeric zero; the
    # persisted typed witness must reject even an otherwise equal snapshot.
    assert snapshot["use_box_distance"] is False
    alias=deepcopy(snapshot);alias["use_box_distance"]=0
    with pytest.raises(ValueError,match="TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED"):
        out(source,alias,late)
    assert not late.exists()
    assert (target.read_bytes(),target.stat().st_mtime_ns)==before
    assert (source.read_bytes(),source.stat().st_mtime_ns)==original


@pytest.mark.parametrize("mutate",["bool_alias","changed_dimension","changed_receipt"])
def test_saved_review_rejects_changed_committed_source(tmp_path, mutate):
    source,snapshot=saved(tmp_path)
    bad=deepcopy(snapshot)
    if mutate=="bool_alias": bad["tail_lower_v_factory_square_marking"]["version"]=True
    if mutate=="changed_dimension": bad["w"]=621.
    if mutate=="changed_receipt": bad["tail_lower_v_factory_square_marking"]["source_sha256"]="0"*64
    target=tmp_path/"bad_REVIEW_ONLY_NOT_FOR_NC.dxf"
    with pytest.raises(ValueError,match="TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED"):
        out(source,bad,target)
    assert not target.exists()


@pytest.mark.parametrize("defect",["cut_bulge","cut_width","bend_z","mark_bulge"])
def test_readback_rejects_same_xy_corrupt_stroke(tmp_path,monkeypatch,defect):
    from ae_engine import dxf_serialization
    source,snapshot=saved(tmp_path)
    actual=dxf_serialization.save_scene_dxf
    def save_corrupt(path,scene):
        actual(path,scene)
        doc=ezdxf.readfile(path)
        if defect=="bend_z":
            ent=doc.modelspace().query('LINE[layer=="BEND"]')[0]
            ent.dxf.start=(ent.dxf.start.x,ent.dxf.start.y,1)
        else:
            query='LWPOLYLINE[layer=="MARKING"]' if defect=="mark_bulge" else 'LWPOLYLINE[layer=="CUTTING"]'
            ent=doc.modelspace().query(query)[0]
            if defect=="cut_width": ent.dxf.const_width=1
            else:
                vertices=list(ent.get_points("xyseb"))
                vertices[0]=(*vertices[0][:4],0.25)
                ent.set_points(vertices,format="xyseb")
        doc.saveas(path)
    monkeypatch.setattr(dxf_serialization,"save_scene_dxf",save_corrupt)
    target=tmp_path/"bad_REVIEW_ONLY_NOT_FOR_NC.dxf"
    with pytest.raises(ValueError,match="TAIL_V_REVIEW_DXF_READBACK_CHANGED"):
        out(source,snapshot,target)
    assert not target.exists()


def test_native_primary_selected_review_and_late_selection_rejection(tmp_path, monkeypatch):
    import os
    if os.name!="nt" and not os.environ.get("DISPLAY"):
        pytest.skip("native Tk display unavailable")
    import tkinter as tk
    from tkinter import filedialog,messagebox
    import gui
    source,snapshot=saved(tmp_path)
    before=source.read_bytes(),source.stat().st_mtime_ns
    output=tmp_path/"review";output.mkdir()
    changed=tmp_path/"changed";changed.mkdir()
    errors=[]; callbacks=[]; choosers=[]
    root=tk.Tk();root.geometry("1600x1050+0+0")
    root.report_callback_exception=lambda *args:callbacks.append(args[-1])
    monkeypatch.setattr(messagebox,"showerror",lambda title,detail,**kw:errors.append((title,detail)))
    monkeypatch.setattr(messagebox,"showinfo",lambda *args,**kw:None)
    def choose(**kw):
        choosers.append(kw)
        return str(output)
    monkeypatch.setattr(filedialog,"askdirectory",choose)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        host.load_phase6_project(source,open_designer=True);root.update()
        designer=host.fold_designer_app
        designer.activate_part("tail");root.update()
        assert designer._phase6_input_snapshot["tail_lower_v_factory_square_marking"]==snapshot["tail_lower_v_factory_square_marking"]
        for name in ("export_z_var","export_head_var","export_tail_var","export_door_var","export_base_plate_var","export_ib_var","export_ib_door_var"):
            getattr(host,name).set(name=="export_tail_var")
        host.draw_stock_var.set(False);root.update()
        assert not errors and not callbacks
        designer.output_export_button.invoke();root.update()
        assert not errors and not callbacks,(errors,callbacks)
        target=output/"tail_V_2D_REVIEW_ONLY_NOT_FOR_NC.dxf"
        assert len(choosers)==1 and tuple(output.glob("*.dxf"))==(target,)
        verify(target)
        old=target.read_bytes(),target.stat().st_mtime_ns
        def choose_after_edit(**kw):
            host.export_head_var.set(True)
            return str(changed)
        monkeypatch.setattr(filedialog,"askdirectory",choose_after_edit)
        designer.output_export_button.invoke();root.update()
        assert errors and not callbacks
        assert not tuple(changed.glob("*.dxf"))
        assert (target.read_bytes(),target.stat().st_mtime_ns)==old
        assert (source.read_bytes(),source.stat().st_mtime_ns)==before
        # Python maps alias True with 1. A late genuine Designer receipt
        # mutation must still fail typed source witness after the chooser.
        host.export_head_var.set(False)
        alias=tmp_path/"alias"; alias.mkdir()
        def choose_with_alias(**kw):
            designer._phase6_input_snapshot["tail_lower_v_factory_square_marking"]["version"]=True
            return str(alias)
        monkeypatch.setattr(filedialog,"askdirectory",choose_with_alias)
        old_errors=len(errors)
        designer.output_export_button.invoke();root.update()
        assert len(errors)==old_errors+1 and not callbacks
        assert not tuple(alias.glob("*.dxf"))
        assert (target.read_bytes(),target.stat().st_mtime_ns)==old
        assert (source.read_bytes(),source.stat().st_mtime_ns)==before
    finally:
        root.destroy()


def test_late_source_change_rolls_back_review(tmp_path):
    source,snapshot=saved(tmp_path)
    raw=source.read_bytes()
    target=tmp_path/"late_REVIEW_ONLY_NOT_FOR_NC.dxf"
    calls=[]
    def mutate():
        calls.append(1)
        if len(calls)==3:
            source.write_bytes(raw+b"\\n")
    with pytest.raises(ValueError,match="TAIL_V_SAVED_PROJECT_BYTES_CHANGED"):
        out(source,snapshot,target,guard=mutate)
    assert not target.exists() and source.read_bytes()==raw+b"\\n"


def test_reopened_source_after_saveas_and_wrong_filename(tmp_path):
    source,snapshot=saved(tmp_path)
    from phase6_project_controller import Phase6ProjectController
    control=Phase6ProjectController(read_project=project.read_project,write_project=project.write_project,schema=project.PROJECT_SCHEMA)
    _, first=control.load(source)
    destination=tmp_path/"resaved.p6fold"
    control.save(destination,control.committed_snapshot,active_part_hint="tail")
    _, reopened=control.load(destination)
    assert first==reopened==snapshot
    new_sha=sha256(destination.read_bytes()).hexdigest()
    assert not api.requires_saved_tail_v_2d_review({**reopened, "w":400., "h":600., "d":250., "t":2., "fw":25., "yl1":15., "yr1":15., "ytop1":16., "ybottom1":48.},{"tail":True},draw_stock=False,group_mode=None)
    assert api.requires_saved_tail_v_2d_review(reopened,{"tail":True},draw_stock=False,group_mode=None)
    with pytest.raises(ValueError,match="TAIL_V_REVIEW_ONLY_FILENAME_REQUIRED"):
        api.save_tail_v_2d_review_dxf(destination,reopened,tmp_path/"ordinary.dxf",expected_source_sha256=new_sha,pre_commit_guard=lambda:None)
    target=tmp_path/"resaved_REVIEW_ONLY_NOT_FOR_NC.dxf"
    api.save_tail_v_2d_review_dxf(destination,reopened,target,expected_source_sha256=new_sha,pre_commit_guard=lambda:None)
    verify(target)


@pytest.mark.parametrize("left,right", (("x","x"),("x","y"),("y","x")))
def test_native_marked_nominal_v_carry_same_source(tmp_path, monkeypatch,left,right):
    import os
    if os.name!="nt" and not os.environ.get("DISPLAY"):
        pytest.skip("native Tk display unavailable")
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import gui
    source,snapshot=saved(tmp_path)
    before=source.read_bytes(),source.stat().st_mtime_ns
    expected=api.project_saved_tail_v_marking_preview(source,snapshot,expected_source_sha256=SHA)
    destination=tmp_path/"resaved-marked-V15.p6fold"
    output=tmp_path/"review";output.mkdir()
    errors=[];callbacks=[]
    root=tk.Tk();root.geometry("1600x1050+0+0")
    root.report_callback_exception=lambda *args:callbacks.append(args[-1])
    monkeypatch.setattr(messagebox,"showerror",lambda title,detail,**kw:errors.append((title,detail)))
    monkeypatch.setattr(messagebox,"showinfo",lambda *args,**kw:None)
    monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(destination))
    monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(destination))
    monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(output))
    def resolved(designer):
        return designer._phase6_resolve_manufacturing_geometry().part("tail").render_data
    def prove(rd):
        assert rd.scene.primitives==expected.scene.primitives
        assert rd.fold_guides==expected.fold_guides
        assert rd.material.symmetric_difference(expected.material).area<1e-7
        mark,=[p for p in rd.scene.primitives if getattr(p,"semantic_id",None)=="WHD_VAULT_ENDCAP_FACTORY_SQUARE_V1"]
        assert mark.layer=="MARKING"
        assert rd.material.intersection(Polygon([(p.x,p.y) for p in mark.points])).area==16.
        assert len(rd.material.interiors)==4
        assert rd.metadata["tail_lower_v_nominal_formed_outer_mm"]==pytest.approx((616.,183.,50.))
        assert api.tail_lower_v_preview_mesh(rd)
        with pytest.raises(ValueError):
            api.reject_tail_lower_v_preview_for_dxf(rd)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        host.load_phase6_project(source,open_designer=True);root.update()
        designer=host.fold_designer_app
        designer.activate_part("tail");root.update()
        prove(resolved(designer))
        controls=designer.settings_panel.render_context("tail")["extension_state"]
        for corner,axis in (("bottom_left",left),("bottom_right",right)):
            widget=controls["tail_lower_v_first_"+corner+"_widget"]
            widget._phase6_menu.invoke(1 if axis=="x" else 2)
        controls["tail_lower_v_first_confirm_widget"].invoke()
        root.update_idletasks();root.update()
        rd=resolved(designer);prove(rd)
        order=left if left==right else left+right
        assert rd.metadata["tail_lower_v_operator_first_axis"]==order
        stage=api.tail_lower_v_first_stage_mesh(rd)
        assert stage
        pts=[q for tri in stage for q in tri]
        assert max(q[0] for q in pts)-min(q[0] for q in pts)==pytest.approx(612. if left==right else 627.)
        middle=api.tail_lower_v_middle_stage_mesh(rd)
        assert (middle is None)==(left==right)
        tracks=rd.metadata["tail_lower_v_operator_midpoint_tracks"]
        assert {(row[0],row[1]) for row in tracks}=={
            (corner,limb) for corner in ("bottom_left","bottom_right") for limb in ("lower","upper")}
        for corner,limb,uv,first,final,normal in tracks:
            side=left if corner=="bottom_left" else right
            if side=="x":
                assert first[0]==pytest.approx(15. if corner=="bottom_left" else 627.)
                assert first[2]==pytest.approx(7.5)
            else:
                assert first==pytest.approx((*uv,0.))
        designer.project_file_menu.invoke(2);root.update()
        assert destination.is_file(),(errors,callbacks)
        saved_snapshot=project.read_project(destination)["snapshot"]
        assert saved_snapshot["tail_lower_v_factory_square_marking"]==snapshot["tail_lower_v_factory_square_marking"]
        assert saved_snapshot[api.TAIL_LOWER_V_FIRST_BENDS_KEY]["bottom_left"]["first"]==left
        assert saved_snapshot[api.TAIL_LOWER_V_FIRST_BENDS_KEY]["bottom_right"]["first"]==right
        designer.project_file_menu.invoke(0);root.update()
        reopened=host.fold_designer_app
        reopened.activate_part("tail");root.update()
        same=resolved(reopened);prove(same)
        assert api.tail_lower_v_first_stage_mesh(same)==stage
        assert api.tail_lower_v_middle_stage_mesh(same)==middle
        for name in ("export_z_var","export_head_var","export_tail_var","export_door_var","export_base_plate_var","export_ib_var","export_ib_door_var"):
            getattr(host,name).set(name=="export_tail_var")
        host.draw_stock_var.set(False);root.update()
        reopened.output_export_button.invoke();root.update()
        assert not errors and not callbacks,(errors,callbacks)
        target=output/"tail_V_2D_REVIEW_ONLY_NOT_FOR_NC.dxf"
        assert tuple(output.glob("*.dxf"))==(target,)
        verify(target)
        assert before==(source.read_bytes(),source.stat().st_mtime_ns)
    finally:
        root.destroy()
