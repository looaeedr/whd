import os,sys,tkinter as tk
from hashlib import sha256
from tkinter import filedialog,messagebox,ttk
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import read_project,write_project,PROJECT_SCHEMA
from tests.test_issue3508_wire_pull_part_fold_inputs import _source

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_fold_preview_rejects_changed_inputs_and_project_switch(tmp_path,monkeypatch, caplog):
    import gui
    base=_source(WirePullBoxSpec(637,411,223,3))
    other=_source(WirePullBoxSpec(647,411,223,3))
    path=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    otherpath=write_project(tmp_path/'other.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':other})
    raw=path.read_bytes();other_raw=otherpath.read_bytes()
    out=tmp_path/'old';out.mkdir();receipt=api.inspect_wire_pull_saved_export(path)
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    def fp(): return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}
    old=fp();errors=[];pickers=[];callbacks=[];root=tk.Tk()
    root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **k:pickers.append(True) or str(out))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();designer=host.fold_designer_app;controller=host.project_controller
        def open_(target):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(target))
            designer.project_file_menu.invoke(0);root.update()
            return designer._wire_pull_source_controls
        control=open_(path)
        values=dict(face='左面',edge='U 起點邊',axis='沿 X 軸',angle='-90',relation='貼外',fold_length='19',core_length='160',span='83',thickness='2.6')
        def fill():
            for key,value in values.items():control.fold_check_fields[key].set(value)
        fill()
        for field,changed in (('fold_length','20'),('angle','90')):
            control.fold_add_preview_button.invoke();root.update()
            assert control._fold_check_pending is not None
            control.fold_check_fields[field].set(changed)
            control.fold_confirm_button.invoke();root.update()
            assert controller.committed_snapshot()==base and '重新預覽' in control.status.get()
            assert path.read_bytes()==raw and fp()==old
            control.fold_cancel_button.invoke();root.update()
            assert controller.committed_snapshot()==base and control._fold_check_pending is None
            fill()
        control.fold_add_preview_button.invoke();root.update()
        assert control._fold_check_pending is not None
        assert 'left-folded-cover' in {p.part_key for p in designer._phase6_committed_source_result.geometry.parts}
        control=open_(otherpath)
        assert controller.committed_snapshot()==other and control._fold_check_pending is None
        assert 'left-folded-cover' not in {p.part_key for p in designer._phase6_committed_source_result.geometry.parts}
        control.fold_confirm_button.invoke();root.update()
        assert controller.committed_snapshot()==other
        control.fold_remove_preview_button.invoke();root.update()
        assert controller.committed_snapshot()==other and control._fold_check_pending is None
        assert path.read_bytes()==raw and otherpath.read_bytes()==other_raw and fp()==old
        fill();control.fold_add_preview_button.invoke();root.update()
        assert control._fold_check_pending is not None and controller.committed_snapshot()==other
        control.fold_confirm_button.invoke();root.update();saved=controller.committed_snapshot()
        assert saved['wire_pull_standard']['version']==8 and saved['wire_pull_standard']['spec']['width']==647
        assert saved['wire_pull_standard']['manual']==other['wire_pull_standard']['manual']
        saveas=tmp_path/'new-fold.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **k:str(saveas))
        designer.project_file_menu.invoke(2);root.update();assert read_project(saveas)['snapshot']==saved
        with pytest.raises(ValueError,match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
            api.inspect_wire_pull_saved_export(saveas)
        with pytest.raises(ValueError,match='WIRE_PULL_FOLDED_COVER_CHECK_ONLY'):
            api.save_wire_pull_saved_project_dxf(saveas,out,expected_source_sha256=sha256(saveas.read_bytes()).hexdigest(),overwrite=True)
        assert fp()==old
        control=open_(saveas);assert controller.committed_snapshot()==saved
        designer.output_export_button.invoke();root.update()
        assert errors and '折邊蓋' in errors[-1][1] and '不可正式出圖' in errors[-1][1] and not pickers
        assert 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' not in errors[-1][1]
        assert 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' in caplog.text
        assert path.read_bytes()==raw and otherpath.read_bytes()==other_raw and fp()==old and not callbacks
    finally:root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_saved_width_main(tmp_path,monkeypatch,caplog):
    import gui
    spec=WirePullBoxSpec(710,411,223,4)
    raw=api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec),flat_bounds=(65,20,125,70))
    base=api.build_wire_pull_project_snapshot(spec,raw)
    v8=api.confirm_wire_pull_operator_folded_cover_check(base,face="left",edge="u_min",axis="X",angle=-90,relation="OVERLAY",fold_length=27,core_length=180,span=100,thickness=5)
    source=write_project(tmp_path/"test.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":v8})
    intact=source.read_bytes()
    dest=tmp_path/"new.p6fold"
    errors=[]
    monkeypatch.setattr(messagebox,"showerror",lambda *a,**k: errors.append(a))
    monkeypatch.setattr(messagebox,"showinfo",lambda *a,**k: None)
    monkeypatch.setattr(messagebox,"askyesno",lambda *a,**k: True)
    root=tk.Tk()
    callbacks=[]
    root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    try:
        host=gui.Phase6PrimaryApplication(root); root.update()
        d=host.fold_designer_app
        c=host.project_controller
        def open_(path):
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **k:str(path))
            d.project_file_menu.invoke(0); root.update()
            return d._wire_pull_source_controls
        ui=open_(source)
        entry=next(w for w in ui._raw_widgets if isinstance(w,ttk.Entry) and str(w.cget("textvariable"))==str(ui.fields["width"]))
        assert entry.instate(("!disabled",))
        for name in ("height","depth","thickness"):
            assert next(w for w in ui._raw_widgets if isinstance(w,ttk.Entry) and str(w.cget("textvariable"))==str(ui.fields[name])).instate(("disabled",))
        def preview():
            entry.delete(0,"end"); entry.insert(0,"730"); ui.preview_button.invoke(); root.update()
            assert ui._fold_width_pending is not None,(ui.status.get(),callbacks)
            assert c.committed_snapshot()==v8 and source.read_bytes()==intact
        preview()
        ui.cancel_button.invoke(); root.update()
        assert float(ui.fields["width"].get())==710 and ui._fold_width_pending is None
        for drift, guidance in ((b"{invalid", "無法讀取"), (None, "找不到"), (intact+b"\n", "專案來源已變更")):
            preview()
            caplog.clear()
            if drift is None:
                source.unlink()
            else:
                source.write_bytes(drift)
            ui.confirm_button.invoke(); root.update()
            assert ui._fold_width_pending is None and ui._preview is None
            assert guidance in ui.status.get() and not callbacks
            assert "Wire-pull folded-cover width rejected" in caplog.text
            assert float(ui.fields["width"].get())==710
            assert d._phase6_committed_source_dimensions[0]==710
            assert c.committed_snapshot()==v8 and source.exists()==(drift is not None)
            if drift is not None:
                assert source.read_bytes()==drift
            source.write_bytes(intact)
            ui.confirm_button.invoke(); root.update()
            assert c.committed_snapshot()==v8 and ui._fold_width_pending is None
            assert "請先預覽箱寬" in ui.status.get()
        preview()
        ui.confirm_button.invoke(); root.update()
        assert not callbacks
        new=c.committed_snapshot()
        assert new==api.resize_wire_pull_folded_cover_check_width(v8,width=730)
        assert source.read_bytes()==intact
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **k:str(dest))
        d.project_file_menu.invoke(2); root.update()
        assert read_project(dest)["snapshot"]==new
        ui=open_(dest)
        assert float(ui.fields["width"].get())==730 and c.committed_snapshot()==new
        assert "left-folded-cover" in {p.part_key for p in d._phase6_committed_source_result.geometry.parts}
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **k:pytest.fail("unexpected export picker"))
        monkeypatch.setattr(filedialog,"askdirectory",lambda **k:pytest.fail("unexpected export picker"))
        d.output_export_button.invoke(); root.update()
        assert errors and not callbacks
    finally:
        root.destroy()


def test_fold_width_invalid_saved_source_drops_actual_controller_preview(tmp_path, caplog):
    """Use the real source/width transaction; only the native render sink is omitted."""
    from copy import deepcopy
    from types import SimpleNamespace
    from phase6_project_controller import Phase6ProjectController
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    import ezdxf

    spec = WirePullBoxSpec(710,411,223,4)
    proposal = api.set_wire_pull_left_opening(
        api.propose_wire_pull_holes(spec), flat_bounds=(65,20,125,70))
    bare = api.build_wire_pull_project_snapshot(spec,proposal)
    saved = api.confirm_wire_pull_operator_folded_cover_check(
        bare, face="left", edge="u_min", axis="X", angle=-90,
        relation="OVERLAY", fold_length=27, core_length=180, span=100, thickness=5)
    source = write_project(tmp_path/"folded.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":saved})
    original = source.read_bytes()
    bare_path = write_project(tmp_path/"bare.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":bare})
    out = tmp_path/"formal"; out.mkdir()
    receipt = api.inspect_wire_pull_saved_export(bare_path)
    api.save_wire_pull_saved_project_dxf(bare_path,out,expected_source_sha256=receipt.source_sha256)
    files = sorted(out.glob("*.dxf"))
    assert len(files)==4
    def fp():
        return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in files}
    old = fp()
    for p in files:
        doc=ezdxf.readfile(p); audit=doc.audit()
        assert doc.units==4 and not audit.errors and not audit.fixes

    ctl = WirePullSourceControls.__new__(WirePullSourceControls)
    c = Phase6ProjectController(read_project=read_project,write_project=write_project,
                                schema=PROJECT_SCHEMA,route_wire_pull=True)
    snapshot,_,_ = c.load_wire_pull_preview(source)
    assert snapshot==saved
    d=SimpleNamespace(_phase6_input_snapshot=deepcopy(snapshot))
    ctl.controller=c; ctl.designer=d; ctl.host=SimpleNamespace(fold_designer_app=d)
    d._wire_pull_source_controls=ctl
    ctl._source_snapshot=deepcopy(snapshot); ctl._source_epoch=c.project_load_epoch
    ctl._dirty_fields={"width"}
    for field in ("_pending_part_fold_edit","_fold_check_pending","_folded_pair_pending",
                  "_left_pair_pending","_preview","_fold_width_pending","_hole_defaults_controls",
                  "_flat_cover_fold_edit","_right_strip_pending"):
        setattr(ctl,field,None)
    interp=tk.Tcl(); ctl.fields={"width":tk.StringVar(interp,value="730")}
    ctl.status=tk.StringVar(interp)
    displayed=[]
    ctl._display=lambda p,r,**kw:displayed.append((p.spec.width,r,kw))
    def restore(s):
        assert s==saved
        ctl._fold_width_pending=None; ctl._preview=None
        ctl._dirty_fields.clear(); ctl.fields["width"].set(str(s["wire_pull_standard"]["spec"]["width"]))
    ctl.restore=restore
    for bad,guidance in ((b"{invalid","無法讀取"), (b"\xff\xfe","無法讀取"),
                         (b'{"schema":"other","snapshot":{}}',"無法讀取"),
                         (None,"找不到"), (bare_path.read_bytes(),"專案來源已變更")):
        ctl.fields["width"].set("730"); ctl._dirty_fields={"width"}
        assert ctl._preview_fold_width()
        assert displayed[-1][0]==730
        caplog.clear()
        if bad is None:source.unlink()
        else:source.write_bytes(bad)
        assert not ctl._confirm_fold_width()
        assert ctl._fold_width_pending is None and ctl._preview is None
        assert guidance in ctl.status.get()
        assert "Wire-pull folded-cover width rejected" in caplog.text
        assert displayed[-1][0]==710 and c.committed_snapshot()==saved and fp()==old
        assert source.exists()==(bad is not None)
        if bad is not None:assert source.read_bytes()==bad
        source.write_bytes(original)
        assert not ctl._confirm_fold_width() and "請先預覽箱寬" in ctl.status.get()
        assert c.committed_snapshot()==saved and fp()==old
    with pytest.raises(ValueError,match="WIRE_PULL_FOLDED_COVER_CHECK_ONLY"):
        api.save_wire_pull_saved_project_dxf(source,out,
            expected_source_sha256=sha256(original).hexdigest(),overwrite=True)
    assert fp()==old
    ctl.fields["width"].set("730"); ctl._dirty_fields={"width"}
    assert ctl._preview_fold_width()
    preceding=len(displayed)
    new_snapshot,_,_=c.load_wire_pull_preview(bare_path)
    d._phase6_input_snapshot=deepcopy(new_snapshot)
    d._wire_pull_source_controls=object()
    assert not ctl._confirm_fold_width()
    assert ctl._fold_width_pending is None and ctl._preview is None
    assert len(displayed)==preceding and c.committed_snapshot()==new_snapshot==bare
    assert fp()==old
    print("REAL_DXF_REOPEN",len(files),"mm/audit0/fixes0")
