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


def _selected_d4_trial_source(tmp_path, axes=("x","x")):
    from ae_engine.operator_tail_v_saved_2d_source import _resolve_saved_marked_tail_inputs
    source, snapshot = saved(tmp_path)
    spec, raw, _, _ = _resolve_saved_marked_tail_inputs(snapshot)
    selected = api.commit_operator_tail_lower_v_first_bends(
        snapshot, dict(zip(("bottom_left","bottom_right"), axes)),
        spec=spec, render_data=raw,
    )
    payload = project.read_project(source)
    payload["snapshot"] = selected
    target = tmp_path / "selected.p6fold"
    project.write_project(target, payload)
    readback = project.read_project(target)["snapshot"]
    return target, readback, sha256(target.read_bytes()).hexdigest()


@pytest.mark.parametrize("axis", ("x", "y"))
def test_saved_d4_first_article_is_explicit_same_stock_uncertified(tmp_path, axis):
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    from ae_engine.operator_tail_v_saved_2d_source import _resolve_saved_marked_tail_inputs
    from ae_engine.dxf_acceptance import _actual_material
    source, snapshot, digest = _selected_d4_trial_source(tmp_path, (axis,axis))
    before = source.read_bytes(), source.stat().st_mtime_ns
    spec, raw, resolved, record = _resolve_saved_marked_tail_inputs(snapshot)
    flat, proof = api.build_operator_tail_d4_check_from_original(
        spec, original_render_data=raw, resolved_render_data=resolved,
        factory_square_marking=record,
    )
    assert not proof[axis].manufacturing_approved
    from ae_engine.manufacturing_render_data import material_polygon_from_final_scene
    stock = material_polygon_from_final_scene(flat.result_scene)
    dest = tmp_path/"one_TRIAL_UNCERTIFIED_1PC.dxf"
    out = api.save_saved_tail_d4_trial_dxf(
        source,snapshot,dest,expected_source_sha256=digest,confirmed=True,
        pre_commit_guard=lambda:None,
    )
    assert Path(out)==dest
    doc=ezdxf.readfile(dest)
    assert doc.units==4 and not doc.audit().errors
    assert _actual_material(doc.modelspace(),1e-6).symmetric_difference(stock).area < 1e-6
    assert {p.dxf.layer for p in doc.modelspace()} == {"CUTTING","BEND","MARKING","CHECK"}
    ink,=doc.modelspace().query('LWPOLYLINE[layer=="MARKING"]')
    assert Polygon(ink.get_points("xy")).bounds==(3.,18.,7.,22.)
    assert stock.covers(Polygon(ink.get_points("xy")))
    label,=doc.modelspace().query('MTEXT[layer=="CHECK"]')
    assert "TRIAL - UNCERTIFIED - ONE PIECE ONLY - NOT PRODUCTION" in label.text
    assert "NOT MEASURED" in label.text and digest in label.text
    assert f"first {axis.upper()}/{axis.upper()}" in label.text
    originals=unary_union([LineString(((p.p1.x,p.p1.y),(p.p2.x,p.p2.y)))
                          for p in raw.scene.primitives if p.layer=="BEND"])
    bends=unary_union([LineString((tuple(p.dxf.start)[:2],tuple(p.dxf.end)[:2]))
                      for p in doc.modelspace().query('LINE[layer=="BEND"]')])
    assert bends.difference(originals.buffer(1e-7)).length<1e-7
    for row in doc.modelspace().query('LINE[layer=="MARKING"]'):
        segment=LineString((tuple(row.dxf.start)[:2],tuple(row.dxf.end)[:2]))
        assert segment.difference(bends.buffer(1e-7)).length<1e-7
        assert segment.difference(stock.buffer(1e-7)).length<1e-7
    assert len(doc.modelspace().query('LINE[layer=="MARKING"]'))>0
    old=dest.read_bytes(),dest.stat().st_mtime_ns
    with pytest.raises(FileExistsError):
        api.save_saved_tail_d4_trial_dxf(source,snapshot,dest,expected_source_sha256=digest,
                                         confirmed=True,pre_commit_guard=lambda:None)
    assert (dest.read_bytes(),dest.stat().st_mtime_ns)==old
    assert (source.read_bytes(),source.stat().st_mtime_ns)==before
    assert (FIXTURE.read_bytes() and sha256(FIXTURE.read_bytes()).hexdigest()==SHA)
    preview = api.project_saved_tail_v_marking_preview(source,snapshot,expected_source_sha256=digest)
    with pytest.raises(ValueError):
        api.save_part_render_data_dxf(preview,tmp_path/"ordinary.dxf")
    assert not (tmp_path/"ordinary.dxf").exists()


def test_saved_d4_trial_rejects_unselected_unconfirmed_drift_and_wrong_filename(tmp_path):
    source,snapshot=saved(tmp_path)
    dest=tmp_path/"bad_TRIAL_UNCERTIFIED_1PC.dxf"
    call=api.save_saved_tail_d4_trial_dxf
    with pytest.raises(ValueError,match="EXPLICIT_SAME_AXIS"):
        call(source,snapshot,dest,expected_source_sha256=SHA,confirmed=True,pre_commit_guard=lambda:None)
    with pytest.raises(ValueError,match="CONFIRMATION"):
        call(source,snapshot,dest,expected_source_sha256=SHA,confirmed=False,pre_commit_guard=lambda:None)
    with pytest.raises(ValueError,match="FILENAME"):
        call(source,snapshot,tmp_path/"ordinary.dxf",expected_source_sha256=SHA,confirmed=True,pre_commit_guard=lambda:None)
    selected,ss,digest=_selected_d4_trial_source(tmp_path,("x","y"))
    with pytest.raises(ValueError,match="EXPLICIT_SAME_AXIS"):
        call(selected,ss,dest,expected_source_sha256=digest,confirmed=True,pre_commit_guard=lambda:None)
    with pytest.raises(ValueError,match="BYTES_CHANGED"):
        call(selected,ss,dest,expected_source_sha256="0"*64,confirmed=True,pre_commit_guard=lambda:None)
    assert not dest.exists() and not (tmp_path/"ordinary.dxf").exists()


def test_saved_d4_trial_rejects_late_stage_mark_edit_and_preserves_source(tmp_path):
    source,snapshot,digest=_selected_d4_trial_source(tmp_path)
    dest=tmp_path/"late_TRIAL_UNCERTIFIED_1PC.dxf"
    original=source.read_bytes()
    seen=[]
    def drift():
        staged=tuple(tmp_path.glob(".whd-tail-trial-*/"+dest.name))
        if staged and not seen:
            doc=ezdxf.readfile(staged[0])
            mark=doc.modelspace().query('LINE[layer=="MARKING"]')[0]
            mark.translate(1.,0.,0.)
            doc.saveas(staged[0])
            seen.append(staged[0])
    with pytest.raises(ValueError,match="WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED"):
        api.save_saved_tail_d4_trial_dxf(source,snapshot,dest,expected_source_sha256=digest,
                                         confirmed=True,pre_commit_guard=drift)
    assert seen and not dest.exists()
    assert source.read_bytes()==original
    assert not tuple(tmp_path.glob(".whd-tail-trial-*"))


def test_native_saved_d4_window_explicit_trial_and_review_stay_separate(tmp_path, monkeypatch, caplog):
    import os
    if os.name!="nt" and not os.environ.get("DISPLAY"):
        pytest.skip("native Tk display unavailable")
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import gui
    source, snapshot, digest = _selected_d4_trial_source(tmp_path)
    out=tmp_path/"trial";out.mkdir()
    review=tmp_path/"review";review.mkdir()
    errors=[];callbacks=[];consents=[]
    root=tk.Tk();root.geometry("1600x1050+0+0")
    root.report_callback_exception=lambda *args:callbacks.append(args[-1])
    monkeypatch.setattr(messagebox,"showerror",lambda title,text,**kw:errors.append((title,text)))
    monkeypatch.setattr(messagebox,"showinfo",lambda *args,**kw:None)
    monkeypatch.setattr(messagebox,"askyesno",lambda title,text,**kw:consents.append(title) or True)
    monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(out))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        host.load_phase6_project(source,open_designer=True);root.update()
        designer=host.fold_designer_app
        designer.activate_part("tail");root.update()
        for name in ("export_z_var","export_head_var","export_tail_var","export_door_var",
                     "export_base_plate_var","export_ib_var","export_ib_door_var"):
            getattr(host,name).set(name=="export_tail_var")
        host.draw_stock_var.set(False);root.update()
        page=designer.settings_panel.render_context("tail")
        page["extension_state"]["tail_d4_check_widget"].invoke()
        root.update()
        windows=[w for w in designer.root.winfo_children()
                 if isinstance(w,tk.Toplevel) and hasattr(w, "_tail_d4_check_figure")]
        assert len(windows)==1, designer.settings_status_var.get()
        win=windows[0]
        def widgets(w):
            for child in w.winfo_children():
                yield child
                yield from widgets(child)
        assert "檢查圖（不得加工）" in win.title() and "CHECK_NOT_CNC" not in win.title()
        assert "檢查圖（不得加工）" in win._tail_d4_check_figure._suptitle.get_text()
        check_button, = [w for w in widgets(win) if w.winfo_class() in ("TButton", "Button")
                         and "另存看圖 DXF" in w.cget("text")]
        invalid = tmp_path / "bad-check.dxf"
        check_path = tmp_path / "saved_CHECK_NOT_CNC.dxf"
        filenames = iter((invalid, check_path, check_path))
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(next(filenames)))
        check_button.invoke(); root.update()
        assert len(errors) == 1 and "預設檔名" in errors[-1][1]
        assert "TAIL_D4_CHECK_DXF" not in errors[-1][1]
        assert "TAIL_D4_CHECK_DXF_FILENAME_MUST_DECLARE_CHECK_NOT_CNC" in caplog.text
        assert not invalid.exists()
        errors.clear()
        check_button.invoke(); root.update()
        check_doc = ezdxf.readfile(check_path)
        assert check_doc.units == 4 and not check_doc.audit().errors
        assert {entity.dxf.layer for entity in check_doc.modelspace()} == {"CHECK", "DATUM"}
        old_check = check_path.read_bytes(), check_path.stat().st_mtime_ns
        check_button.invoke(); root.update()
        assert len(errors) == 1 and "已有同名" in errors[-1][1]
        assert (check_path.read_bytes(), check_path.stat().st_mtime_ns) == old_check
        errors.clear()
        button,=[w for w in widgets(win) if w.winfo_class() in ("TButton","Button")
                  and w.cget("text")=="首件試作匯出（未認證）"]
        button.invoke();root.update()
        assert not errors and not callbacks,(errors,callbacks)
        assert consents==["封尾 Ø4 首件試作匯出"]
        trial,=out.glob("*.dxf")
        assert trial.name.endswith("_TRIAL_UNCERTIFIED_1PC.dxf")
        doc=ezdxf.readfile(trial)
        assert doc.units==4 and not doc.audit().errors
        from ae_engine.dxf_acceptance import _actual_material
        from ae_engine.manufacturing_render_data import material_polygon_from_final_scene
        assert _actual_material(doc.modelspace(),1e-6).symmetric_difference(
            material_polygon_from_final_scene(win._tail_d4_check_flat.result_scene)).area < 1e-6
        assert len(doc.modelspace().query('LWPOLYLINE[layer=="MARKING"]'))==1
        win.destroy()
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(review))
        designer.output_export_button.invoke();root.update()
        assert not errors and not callbacks,(errors,callbacks)
        verify(review/"tail_V_2D_REVIEW_ONLY_NOT_FOR_NC.dxf")
        assert sha256(source.read_bytes()).hexdigest()==digest
    finally:
        root.destroy()



def test_saved_d4_trial_same_rule_without_square_marking_receipt(tmp_path):
    # Explicit unmarked source variant: use the actual saved Factory spec,
    # do not silently reinterpret the user's signed marked original.
    from ae_engine.operator_tail_v_saved_2d_source import _resolve_saved_marked_tail_inputs
    source, snapshot = saved(tmp_path)
    original=source.read_bytes()
    snapshot.pop("tail_lower_v_factory_square_marking")
    spec, raw, _, _ = _resolve_saved_marked_tail_inputs(snapshot, require_marking=False)
    snapshot=api.commit_operator_tail_lower_v_first_bends(
        snapshot,{"bottom_left":"x","bottom_right":"x"},spec=spec,render_data=raw,
    )
    payload=project.read_project(source);payload["snapshot"]=snapshot
    trial_source=tmp_path/"unmarked_source.p6fold"
    project.write_project(trial_source,payload)
    restored=project.read_project(trial_source)["snapshot"]
    digest=sha256(trial_source.read_bytes()).hexdigest()
    api.resolve_saved_tail_v_review_snapshot(trial_source,restored,restored,
                                               expected_source_sha256=digest,for_trial=True)
    target=tmp_path/"unmarked_TRIAL_UNCERTIFIED_1PC.dxf"
    api.save_saved_tail_d4_trial_dxf(trial_source,restored,target,expected_source_sha256=digest,
                                     confirmed=True,pre_commit_guard=lambda:None)
    doc=ezdxf.readfile(target)
    assert doc.units==4 and not doc.audit().errors
    assert not tuple(doc.modelspace().query('LWPOLYLINE[layer=="MARKING"]'))
    assert any(Polygon(e.get_points("xy")).bounds==(3.,18.,7.,22.)
               for e in doc.modelspace().query('LWPOLYLINE[layer=="CUTTING"]'))
    assert source.read_bytes()==original


def _live_trial_dimensions(snapshot, w, h, d):
    """Replay the authored current GUI linked Fold controls through Engine."""
    source=deepcopy(snapshot)
    changes=dict(w=float(w),h=float(h),d=float(d))
    source.update(changes)
    source["settings"].update(changes)
    body=api.merge_box_body_fold_profile(source["box_body_profile"],source)
    linked=api.build_linked_endcap_xy_fold_profiles(source,body)
    source["box_body_profile"]=deepcopy(body)
    source["workspace"]["box_body_profile"]=deepcopy(body)
    source["part_profiles"].update(deepcopy(linked))
    source["workspace"]["part_profiles"].update(deepcopy(linked))
    return source


def test_live_d4_trial_rebuilds_current_dimensions_without_saved_receipt(tmp_path):
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    from ae_engine.operator_tail_v_saved_2d_source import (
        _resolve_saved_marked_tail_inputs, _typed_snapshot,
    )
    from ae_engine.operator_tail_v_first_article import _saved_d4_trial_render
    from ae_engine.dxf_acceptance import _actual_material

    oldfile, original, _ = _selected_d4_trial_source(tmp_path,("x","x"))
    oldbytes, oldstamp=oldfile.read_bytes(),oldfile.stat().st_mtime_ns
    old_mark=deepcopy(original["tail_lower_v_factory_square_marking"])
    old_bends=deepcopy(original[api.TAIL_LOWER_V_FIRST_BENDS_KEY])
    for w,h,d in ((620.,600.,185.),(400.,500.,200.),(800.,1000.,300.)):
        snapshot=_live_trial_dimensions(original,w,h,d)
        # Old marking digest and finite BEND receipt deliberately remain in
        # current editor state. No project is written/reopened for these edits.
        assert snapshot["tail_lower_v_factory_square_marking"]==old_mark
        assert snapshot[api.TAIL_LOWER_V_FIRST_BENDS_KEY]==old_bends
        data=_typed_snapshot(snapshot)
        dimensions=dict(w=w,h=h,d=d,t=2.)
        target=tmp_path/f"W{w:g}_TRIAL_UNCERTIFIED_1PC.dxf"
        api.save_live_tail_d4_trial_dxf(snapshot,{"tail":True},target,
            live_dimensions=dimensions,draw_stock=False,group_mode=None,
            confirmed=True,pre_commit_guard=lambda:None)
        doc=ezdxf.readfile(target)
        assert doc.units==4 and not doc.audit().errors
        assert {e.dxf.layer for e in doc.modelspace()}=={"CUTTING","BEND","MARKING","CHECK"}
        label,=doc.modelspace().query('MTEXT[layer=="CHECK"]')
        assert f"W{w:g} H{h:g} D{d:g} FW25 T2" in label.text
        assert "first X/X" in label.text and "NOT MEASURED" in label.text
        assert "TRIAL - UNCERTIFIED - ONE PIECE ONLY - NOT PRODUCTION" in label.text
        assert "live snapshot SHA256 "+sha256(data.encode("utf-8")).hexdigest() in label.text
        ink,=doc.modelspace().query('LWPOLYLINE[layer=="MARKING"]')
        stock=_actual_material(doc.modelspace(),1e-6)
        assert stock.covers(Polygon(ink.get_points("xy")))
        spec,raw,_,_=_resolve_saved_marked_tail_inputs(snapshot,require_marking=False)
        assert (spec.width,spec.height,spec.depth)==(w,h,d)
        originals=unary_union([LineString(((p.p1.x,p.p1.y),(p.p2.x,p.p2.y)))
                              for p in raw.scene.primitives if p.layer=="BEND"])
        bends=unary_union([LineString((tuple(e.dxf.start)[:2],tuple(e.dxf.end)[:2]))
                           for e in doc.modelspace().query('LINE[layer=="BEND"]')])
        assert bends.difference(originals.buffer(1e-7)).length<1e-7
        # Ordinary writer must not consume a live-trial RenderData.
        _,_,part=_saved_d4_trial_render(snapshot,live_trial=True,live_dimensions=dimensions)
        with pytest.raises(ValueError):
            api.save_part_render_data_dxf(part,tmp_path/"ordinary.dxf")
        assert _typed_snapshot(snapshot)==data
        assert (oldfile.read_bytes(),oldfile.stat().st_mtime_ns)==(oldbytes,oldstamp)
        assert not (tmp_path/"ordinary.dxf").exists()


def test_live_d4_trial_rejects_invalid_intent_and_late_source_change(tmp_path):
    from ae_engine.operator_tail_v_saved_2d_source import _typed_snapshot
    _,source,_=_selected_d4_trial_source(tmp_path)
    source=_live_trial_dimensions(source,400.,500.,200.)
    dimensions={"w":400.,"h":500.,"d":200.,"t":2.}
    dest=tmp_path/"test_TRIAL_UNCERTIFIED_1PC.dxf"
    kwargs=dict(live_dimensions=dimensions,draw_stock=False,group_mode=None,
                confirmed=True,pre_commit_guard=lambda:None)
    with pytest.raises(ValueError,match="CONFIRMATION"):
        api.save_live_tail_d4_trial_dxf(source,{"tail":True},dest,**{**kwargs,"confirmed":False})
    with pytest.raises(ValueError,match="FILENAME"):
        api.save_live_tail_d4_trial_dxf(source,{"tail":True},tmp_path/"plain.dxf",**kwargs)
    with pytest.raises(ValueError):
        api.save_live_tail_d4_trial_dxf(source,{"tail":True,"head":True},dest,**kwargs)
    with pytest.raises(ValueError):
        api.save_live_tail_d4_trial_dxf(source,{"tail":True},dest,**{**kwargs,"draw_stock":True})
    with pytest.raises(ValueError,match="DIMENSIONS_CHANGED"):
        api.save_live_tail_d4_trial_dxf(source,{"tail":True},dest,
                                        **{**kwargs,"live_dimensions":{**dimensions,"w":401.}})
    unselected=deepcopy(source);unselected.pop(api.TAIL_LOWER_V_FIRST_BENDS_KEY)
    with pytest.raises(ValueError,match="EXPLICIT_SAME_AXIS"):
        api.save_live_tail_d4_trial_dxf(unselected,{"tail":True},dest,**kwargs)
    mixed=deepcopy(source)
    mixed[api.TAIL_LOWER_V_FIRST_BENDS_KEY]["bottom_right"]["first"]="y"
    with pytest.raises(ValueError,match="EXPLICIT_SAME_AXIS"):
        api.save_live_tail_d4_trial_dxf(mixed,{"tail":True},dest,**kwargs)
    # No prior flag or receipt grants permission; a changed source after
    # serialization rolls the entire trial back without another file.
    before=_typed_snapshot(source)
    seen=[]
    def drift():
        if tuple(tmp_path.glob(".whd-tail-trial-*/"+dest.name)) and not seen:
            seen.append(True); source["w"]=401.
    with pytest.raises(ValueError,match="SOURCE_CHANGED"):
        api.save_live_tail_d4_trial_dxf(source,{"tail":True},dest,**{**kwargs,"pre_commit_guard":drift})
    assert seen and not dest.exists()
    assert not tuple(tmp_path.glob(".whd-tail-trial-*"))
    source["w"]=400.
    assert _typed_snapshot(source)==before
    dest.write_bytes(b"old")
    stamp=dest.stat().st_mtime_ns
    with pytest.raises(FileExistsError):
        api.save_live_tail_d4_trial_dxf(source,{"tail":True},dest,**kwargs)
    assert dest.read_bytes()==b"old" and dest.stat().st_mtime_ns==stamp



def test_live_d4_trial_recomputes_current_relief_not_resigned_cached_cut(tmp_path):
    """Replay the actual W400 native failure: W620 polygons with W400 signature."""
    from types import SimpleNamespace
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from gui_modules.project.export_actions import _capture_live_tail_d4_trial_source
    from ae_engine.operator_tail_v_saved_2d_source import (
        _resolve_saved_marked_tail_inputs, _typed_snapshot,
    )
    from ae_engine.v_miter_tail_d4_delivery import build_tail_d4_check_from_original
    _, original, _ = _selected_d4_trial_source(tmp_path)
    source = _live_trial_dimensions(original,400.,500.,200.)
    source["active_part"] = source["workspace"]["active_part"] = "tail"
    workspace = Phase6DesignerWorkspace.from_snapshot(source)
    signature = api.build_operator_current_relief_source_signature(
        scalar_source=source, joint_state=source,
        structure_state=workspace.box_body_structure_state(),
        box_body_profile=source["box_body_profile"],
        part_profiles={key:source["part_profiles"][key] for key in ("head","tail")},
    )
    old_relief=deepcopy(source["assembly_relief"])
    # The actual failing Main had copied the former verified solution polygons
    # while replacing source dimensions and Fold signature with current values.
    signature["registry_rules"]=deepcopy(old_relief["source"]["registry_rules"])
    source["assembly_relief"]["source"]=signature
    spec,raw,resolved,_=_resolve_saved_marked_tail_inputs(source,require_marking=False)
    assert raw.material.symmetric_difference(resolved.material).area == pytest.approx(600.)
    with pytest.raises(ValueError, match="V_MITER_REPLAY_FINITE_BEND_CHANGED"):
        build_tail_d4_check_from_original(spec,original_render_data=raw,resolved_render_data=resolved)
    before=_typed_snapshot(source)
    app=SimpleNamespace(
        _phase6_input_snapshot=source, _settings_values=source["settings"],
        _phase6_box_whd={key:source[key] for key in ("w","h","d")},
        _phase6_corner_state=source.get("corner_state",{}),
        _phase6_corner_pair_same=source.get("corner_pair_same",{}),
        _phase6_endcap_fw_state=source.get("endcap_fw",{}),
        _phase6_endcap_bottom_wrap_state=source.get("endcap_bottom_wrap",{}),
        _phase6_assembly_type=source.get("assembly_type"),
        _phase6_sync_revision=0, _phase6_baseline_initial_model=source["model"],
        active_part_key="tail", designer_workspace=workspace,
        state=SimpleNamespace(
            profiles=deepcopy(source["part_profiles"]["tail"]),
            profiles_vault={"箱身":deepcopy(source["box_body_profile"])},
        ),
        baseline_model_var=SimpleNamespace(get=lambda:source["model"]),
        assembly_relief_clearance_var="0", assembly_ignore_fixed_corner_var=True,
        _save_current_part=lambda notify=False:None,
        _scene_query_callback=lambda *args:pytest.fail("old display consulted"),
    )
    fresh=_capture_live_tail_d4_trial_source(app)
    api.require_tail_v_review_source_unchanged(fresh,_capture_live_tail_d4_trial_source(app))
    assert _typed_snapshot(source)==before
    spec,raw,resolved,_=_resolve_saved_marked_tail_inputs(fresh,require_marking=False)
    assert raw.material.symmetric_difference(resolved.material).area < 1e-7
    assert fresh["assembly_relief"]["parts"]["tail"]["cuts"] != old_relief["parts"]["tail"]["cuts"]
    dest=tmp_path/"fresh_TRIAL_UNCERTIFIED_1PC.dxf"
    api.save_live_tail_d4_trial_dxf(
        fresh,{"tail":True},dest,live_dimensions={"w":400.,"h":500.,"d":200.,"t":2.},
        draw_stock=False,group_mode=None,confirmed=True,pre_commit_guard=lambda:None,
    )
    doc=ezdxf.readfile(dest)
    assert doc.units==4 and not doc.audit().errors
    assert _typed_snapshot(source)==before


@pytest.mark.requires_tk_display
def test_native_live_d4_direct_button_after_dimension_edit_no_save(tmp_path, monkeypatch):
    import os
    if os.name!="nt" and not os.environ.get("DISPLAY"):
        pytest.skip("native Tk display unavailable")
    import tkinter as tk
    from tkinter import filedialog,messagebox
    import gui
    from tests.test_issue3508_primary_part_dimensions_and_angles import _settle

    source,_,_= _selected_d4_trial_source(tmp_path,("x","x"))
    original=source.read_bytes(),source.stat().st_mtime_ns
    root=tk.Tk()
    errors=[];callbacks=[]
    root.report_callback_exception=lambda *args:callbacks.append(args[-1])
    monkeypatch.setattr(messagebox,"showerror",lambda title,text,**kw:errors.append((title,text)))
    monkeypatch.setattr(messagebox,"showinfo",lambda *args,**kw:None)
    monkeypatch.setattr(messagebox,"askyesno",lambda *args,**kw:True)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        host.load_phase6_project(source,open_designer=True);root.update()
        designer=host.fold_designer_app
        designer.activate_part("tail");root.update()
        for name in ("export_z_var","export_head_var","export_tail_var","export_door_var",
                     "export_base_plate_var","export_ib_var","export_ib_door_var"):
            getattr(host,name).set(name=="export_tail_var")
        host.draw_stock_var.set(False);root.update()
        monkeypatch.setattr(host.project_controller,"save",
                            lambda *args,**kw:pytest.fail("live trial required project save"))
        # Observe the real request only if the existing trial guard rejects it.
        # The exact finite endpoints and verified relief owner matter more than
        # a generic dialog, and the original API/guard still executes unchanged.
        original_trial=api.save_live_tail_d4_trial_dxf
        def observed_trial(snapshot, flags, dest, **kwargs):
            try:
                return original_trial(snapshot, flags, dest, **kwargs)
            except ValueError:
                from ae_engine.operator_tail_v_saved_2d_source import _resolve_saved_marked_tail_inputs
                spec,raw,resolved,_=_resolve_saved_marked_tail_inputs(snapshot, require_marking=False)
                def bends(render):
                    return [(p.p1.x,p.p1.y,p.p2.x,p.p2.y,p.color)
                            for p in render.scene.primitives if p.layer=="BEND"]
                print("D4 NATIVE TRACE", kwargs["live_dimensions"], "spec", spec,
                      "RAW BENDS", bends(raw), "RESOLVED BENDS", bends(resolved),
                      "MATERIAL DELTA", raw.material.symmetric_difference(resolved.material).area,
                      "RELIEF", snapshot.get("assembly_relief"), flush=True)
                raise
        monkeypatch.setattr(api,"save_live_tail_d4_trial_dxf",observed_trial)
        monkeypatch.setattr(filedialog,"askopenfilename",
                            lambda **kw:pytest.fail("live trial required project reopen"))
        for w,h,d in ((400,500,200),(800,1000,300)):
            host.w_var.set(str(w));host.h_var.set(str(h));host.d_var.set(str(d))
            _settle(root)
            host._flush_phase6_authoritative_state();root.update()
            folder=tmp_path/f"W{w}";folder.mkdir()
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(folder))
            page=designer.settings_panel.render_context("tail")
            trial=page["extension_state"]["tail_d4_trial_widget"]
            trial.invoke();root.update()
            assert not errors and not callbacks,(errors,callbacks)
            output,=folder.glob("*.dxf")
            doc=ezdxf.readfile(output);assert doc.units==4 and not doc.audit().errors
            label,=doc.modelspace().query('MTEXT[layer=="CHECK"]')
            assert f"W{w} H{h} D{d}" in label.text and "live snapshot SHA256" in label.text
            assert (source.read_bytes(),source.stat().st_mtime_ns)==original
    finally:
        root.destroy()


def test_d4_check_dialog_rejection_displays_chinese_and_preserves_real_check(
    tmp_path, monkeypatch, caplog,
):
    from ae_engine.operator_tail_v_saved_2d_source import _resolve_saved_marked_tail_inputs
    from gui_modules.application import tail_d4_check_view as view
    source, snapshot, digest = _selected_d4_trial_source(tmp_path)
    spec, raw, resolved, record = _resolve_saved_marked_tail_inputs(snapshot)
    flat, checks = api.build_operator_tail_d4_check_from_original(
        spec, original_render_data=raw, resolved_render_data=resolved,
        factory_square_marking=record,
    )
    assert not checks["x"].manufacturing_approved
    target = tmp_path / "original_CHECK_NOT_CNC.dxf"
    invalid = tmp_path / "not-a-check.dxf"
    api.save_operator_tail_d4_check_dxf(flat, target, first_axis="x")
    original = target.read_bytes(), target.stat().st_mtime_ns
    doc = ezdxf.readfile(target)
    assert doc.units == 4 and not doc.audit().errors
    assert {entity.dxf.layer for entity in doc.modelspace()} == {"CHECK", "DATUM"}
    assert not {"CUTTING", "BEND", "MARKING"}.intersection({layer.dxf.name for layer in doc.layers})
    errors = []
    monkeypatch.setattr(view.messagebox, "showerror", lambda title, text, **kw:
                        errors.append((title, text)))
    monkeypatch.setattr(view.messagebox, "showinfo", lambda *a, **kw: pytest.fail("拒絕卻顯示成功"))
    chosen = iter((invalid, target))
    monkeypatch.setattr(view.filedialog, "asksaveasfilename", lambda **kw: str(next(chosen)))
    # This is the actual toolbar dialog handler and existing Engine CHECK
    # writer. Only the modal visual sinks are replaced for headless testing.
    for _ in range(2):
        view._save_tail_d4_check_dialog(
            None, "x", lambda path: api.save_operator_tail_d4_check_dxf(
                flat, path, first_axis="x", overwrite=False,
            ),
        )
    assert len(errors) == 2
    assert "預設檔名" in errors[0][1] and "TAIL_D4_CHECK_DXF" not in errors[0][1]
    assert "已有同名" in errors[1][1] and str(target) not in errors[1][1]
    assert "TAIL_D4_CHECK_DXF_FILENAME_MUST_DECLARE_CHECK_NOT_CNC" in caplog.text
    assert str(target) in caplog.text
    assert not invalid.exists() and (target.read_bytes(), target.stat().st_mtime_ns) == original
    assert sha256(source.read_bytes()).hexdigest() == digest
