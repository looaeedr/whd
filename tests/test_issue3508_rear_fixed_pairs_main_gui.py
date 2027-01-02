"""True Main Tk confirmation/cancel flow for saved rear fixed-pair IDs."""
import os
from hashlib import sha256
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import read_project


IDENTITY = ("box_body", "rear")
FACE_LABEL = "後面"
WRONG_FACE_LABEL = "前面"
FIXTURE = Path(__file__).parent / "fixtures" / "issue3508_wire_pull_rear_4mm.p6fold"
V3_FIXTURE = Path(__file__).parent / "fixtures" / "issue3508_wire_pull_rear_fixed_pairs_v3.p6fold"
EXPECTED_GROUPS = (
    "fixed:rear_flat_cover:bl",
    "fixed:rear_flat_cover:br",
    "fixed:rear_flat_cover:tr",
    "fixed:rear_flat_cover:tl",
)


def _select_face(controls, root, label):
    values = tuple(controls._mesh_face_selector["values"])
    controls._mesh_face_selector.current(values.index(label))
    controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
    root.update()
    controls._mesh_confirm_face_button.invoke()
    root.update()


def _select_groups(controls, groups):
    rows = controls.fixed_group_list.get(0, "end")
    indices = [i for i, row in enumerate(rows) if any(group in row for group in groups)]
    assert len(indices) == len(groups), (groups, rows)
    controls.fixed_group_list.selection_clear(0, "end")
    for index in indices:
        controls.fixed_group_list.selection_set(index)


def _open_main_project(designer, root, monkeypatch, path):
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kwargs: str(path))
    designer.project_file_menu.invoke(0)
    root.update()


def _save_as_main_project(designer, root, monkeypatch, path):
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kwargs: str(path))
    designer.project_file_menu.invoke(2)
    root.update()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a live Tk display")
def test_main_rear_fixed_pairs_confirmation_status_and_saved_export(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    source_path = tmp_path / "source.p6fold"
    source_path.write_bytes(FIXTURE.read_bytes())
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        _open_main_project(designer, root, monkeypatch, source_path)
        controls = designer._wire_pull_source_controls
        _select_face(controls, root, FACE_LABEL)
        _select_groups(controls, EXPECTED_GROUPS)
        assert controls.confirm_button.invoke()
        root.update()
        observed_status = controls.status.get()
        saved = tmp_path / "confirmed.p6fold"
        _save_as_main_project(designer, root, monkeypatch, saved)
        snapshot = read_project(saved)["snapshot"]
        receipt = api.inspect_wire_pull_saved_export(saved, expected_snapshot=snapshot)
        print("CONFIRM_STATUS", observed_status)
        print("SAVED_EXPORT_BLOCKER", receipt.manufacturing_blocker, "PART_KEYS", receipt.part_keys)
        assert receipt.manufacturing_blocker is None
        assert len(receipt.part_keys) == 5
        assert observed_status == "已確認後蓋配對孔；請存檔後使用正式 DXF 出圖。"
        assert not errors, errors
    finally:
        root.destroy()




@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a live Tk display")
def test_main_saved_v3_fixed_pairs_export_and_rejects_stale_source(tmp_path, monkeypatch, caplog):
    """Main exports confirmed plates, then rejects a substituted project file."""
    from gui import Phase6PrimaryApplication

    v3_bytes = V3_FIXTURE.read_bytes()
    project_path = tmp_path / "rear-fixed-pairs-v3.p6fold"
    project_path.write_bytes(v3_bytes)
    snapshot = read_project(project_path)["snapshot"]
    standard = snapshot["wire_pull_standard"]
    assert standard["version"] == 3
    assert len(standard["identity"]["holes"]) == 24
    assert standard["rear_fixed_holes"] == {
        "joint_id": "rear_flat_cover:rear", "group_ids": list(EXPECTED_GROUPS),
    }

    # This is the already-saved, valid 4 mm source. Swapping it after Main Open
    # proves the stale-source check still wins over the manufacturing blocker.
    v2_bytes = FIXTURE.read_bytes()
    assert read_project(FIXTURE)["snapshot"]["wire_pull_standard"]["version"] == 2
    output_dir = tmp_path / "formal-dxf"
    assert not output_dir.exists()

    errors = []
    picker_calls = []
    callback_errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        filedialog, "askdirectory",
        lambda **kwargs: picker_calls.append(kwargs) or str(output_dir),
    )

    root = tk.Tk()
    root.geometry("1400x900+0+0")
    root.report_callback_exception = lambda *args: callback_errors.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        _open_main_project(designer, root, monkeypatch, project_path)
        assert Path(controller.project_path) == project_path
        assert controller.committed_snapshot() == snapshot

        # The user's existing Main control invokes the formal DXF route. Only
        # the native error display and folder picker are captured for proof.
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert not errors, errors
        assert len(picker_calls) == 1
        produced = _read_verified_v3_dxfs(output_dir)

        project_path.write_bytes(v2_bytes)
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert errors and "來源已變更" in errors[-1][1] and "重新開啟專案" in errors[-1][1]
        assert "WIRE_PULL_SAVED_SOURCE_CHANGED" not in errors[-1][1]
        assert "WIRE_PULL_SAVED_SOURCE_CHANGED" in caplog.text
        assert len(picker_calls) == 1
        assert _read_verified_v3_dxfs(output_dir) == produced

        project_path.write_bytes(v3_bytes)
        assert project_path.read_bytes() == v3_bytes
    finally:
        root.destroy()

def _read_verified_v3_dxfs(folder):
    import ezdxf

    files = dict((p.stem,p) for p in folder.glob("*.dxf"))
    assert set(files) == {"box_body","head","tail","lid","rear_flat_cover"}
    docs = {k:ezdxf.readfile(v) for k,v in files.items()}
    for doc in docs.values():
        assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
    rear = tuple(e for e in docs["rear_flat_cover"].modelspace()
                 if e.dxf.layer == "CUTTING")
    assert len(rear) == 5
    assert all(e.dxftype() == "LWPOLYLINE" and e.closed for e in rear)
    dims = []
    for e in rear:
        x, y = zip(*e.get_points("xy"))
        dims.append(tuple(sorted((max(x)-min(x),max(y)-min(y)))))
    for actual, expected in zip(sorted(dims), [(9,13)]*4+[(409,635)]):
        assert actual == pytest.approx(expected)
    circles = [e for e in docs["box_body"].modelspace()
               if e.dxftype() == "CIRCLE" and e.dxf.layer == "CUTTING"
               and abs(e.dxf.radius-2.65) < 1e-6]
    assert len(circles) >= 4
    return {k:(sha256(v.read_bytes()).hexdigest(),v.stat().st_mtime_ns)
            for k,v in files.items()}


def test_confirmed_saved_rear_cover_uses_normal_atomic_export_and_old_files_survive(tmp_path):
    import json

    v3 = tmp_path / "installed.p6fold"
    v3.write_bytes(V3_FIXTURE.read_bytes())
    snapshot = read_project(v3)["snapshot"]
    receipt = api.inspect_wire_pull_saved_export(v3, expected_snapshot=snapshot)
    assert receipt.manufacturing_blocker is None
    out = tmp_path / "output"
    api.save_wire_pull_saved_project_dxf(v3, out, expected_source_sha256=receipt.source_sha256)
    previous = _read_verified_v3_dxfs(out)

    payload = json.loads(v3.read_text(encoding="utf-8"))
    payload["snapshot"]["wire_pull_standard"]["rear_fixed_holes"]["group_ids"].pop()
    v3.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="WIRE_PULL_SAVED_SOURCE_CHANGED"):
        api.save_wire_pull_saved_project_dxf(v3, out, expected_source_sha256=receipt.source_sha256, overwrite=True)
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED"):
        api.inspect_wire_pull_saved_export(v3)
    assert _read_verified_v3_dxfs(out) == previous

    unchecked = api.inspect_wire_pull_saved_export(FIXTURE)
    assert unchecked.manufacturing_blocker == "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"):
        api.save_wire_pull_saved_project_dxf(FIXTURE, out, expected_source_sha256=unchecked.source_sha256, overwrite=True)
    assert _read_verified_v3_dxfs(out) == previous


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="requires a live Tk display")
def test_main_saved_v3_defaults_preview_cancel_confirm_save_open_and_five_dxf(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    import ezdxf
    source_bytes = V3_FIXTURE.read_bytes()
    source_path = tmp_path / "v3-original.p6fold"
    source_path.write_bytes(source_bytes)
    snapshot = read_project(source_path)["snapshot"]
    old_dir = tmp_path / "old-formal"
    old_dir.mkdir()
    api.save_wire_pull_saved_project_dxf(source_path, old_dir, expected_source_sha256=sha256(source_bytes).hexdigest())
    fingerprints = lambda folder: {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                                   for p in folder.glob("*.dxf")}
    old_fps = fingerprints(old_dir)
    assert len(old_fps) == 5
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **kwargs: errors.append(args))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **kwargs: None)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        controller = host.project_controller
        _open_main_project(app, root, monkeypatch, source_path)
        assert controller.committed_snapshot() == snapshot and not errors, errors
        if not app.parameter_settings_window.winfo_viewable():
            app.parameter_lock_button.invoke()
            root.update()
        controls = app._wire_pull_source_controls._hole_defaults_controls
        assert controls.frame.winfo_viewable() and controls.entries["anchor_near"].instate(["!disabled"])
        original_result = app._phase6_committed_source_result
        controls.fields["anchor_near"].set("110")
        assert controls.preview_button.invoke() == 1
        root.update()
        assert controls._pending and controller.committed_snapshot() == snapshot
        assert app._phase6_committed_source_result is original_result
        assert controls._pending[4].geometry != original_result.geometry
        pickers = []
        monkeypatch.setattr(filedialog, "askdirectory", lambda **kwargs: pickers.append(kwargs) or str(old_dir))
        app.output_export_button.invoke()
        root.update()
        assert not pickers and errors and fingerprints(old_dir) == old_fps
        errors.clear()
        controls.cancel_button.invoke()
        root.update()
        assert controls._pending is None and controller.committed_snapshot() == snapshot
        assert float(controls.fields["anchor_near"].get()) == 100.
        controls.fields["anchor_near"].set("nan")
        assert controls.preview_button.invoke() == 0
        root.update()
        assert not controls._pending and controller.committed_snapshot() == snapshot
        controls.fields["anchor_near"].set("110")
        assert controls.preview_button.invoke() == 1
        root.update()
        assert controls._pending is not None
        controls.confirm_button.invoke()
        root.update()
        assert not errors, errors
        candidate = controller.committed_snapshot()
        assert candidate["wire_pull_standard"]["version"] == 3
        assert candidate["wire_pull_standard"]["options"]["defaults"]["anchor_near"] == 110.
        assert candidate["wire_pull_standard"]["rear_fixed_holes"] == snapshot["wire_pull_standard"]["rear_fixed_holes"]
        assert candidate["wire_pull_standard"]["manual"] == snapshot["wire_pull_standard"]["manual"]
        saved = tmp_path / "updated-v3.p6fold"
        _save_as_main_project(app, root, monkeypatch, saved)
        assert read_project(saved)["snapshot"] == candidate
        _open_main_project(app, root, monkeypatch, saved)
        assert controller.committed_snapshot() == candidate and not errors, errors
        assert float(app._wire_pull_source_controls._hole_defaults_controls.fields["anchor_near"].get()) == 110.
        new_dir = tmp_path / "new-formal"
        monkeypatch.setattr(filedialog, "askdirectory", lambda **kwargs: str(new_dir))
        app.output_export_button.invoke()
        root.update()
        assert not errors, errors
        assert {p.name for p in new_dir.glob("*.dxf")} == set(old_fps)
        from ezdxf.lldxf.tagwriter import TagCollector
        def is_anchor(e):
            return (e.dxftype() == "CIRCLE" and e.dxf.layer == "CUTTING"
                    and e.dxf.radius == 8.)
        def tags(doc, skip_anchors=False):
            return [tuple((tag.code, tag.value) for tag in TagCollector.dxftags(entity)
                          if tag.code not in (5, 330))
                    for entity in doc.modelspace() if not (skip_anchors and is_anchor(entity))]
        # Compare the original modelspace content, not file timestamps or entity
        # counts. Only the four rear-wall anchor circles may move.
        for f in new_dir.glob("*.dxf"):
            doc = ezdxf.readfile(f)
            assert doc.units == 4 and not doc.audit().errors
            previous = ezdxf.readfile(old_dir / f.name)
            if f.stem != "box_body":
                assert tags(doc) == tags(previous)
            else:
                assert tags(doc, True) == tags(previous, True)
                old_centers = sorted(tuple(e.dxf.center) for e in previous.modelspace() if is_anchor(e))
                new_centers = sorted(tuple(e.dxf.center) for e in doc.modelspace() if is_anchor(e))
                assert len(old_centers) == len(new_centers) == 4
                assert all(abs(a[0]-b[0]) == pytest.approx(10.) and
                           abs(a[1]-b[1]) == pytest.approx(10.)
                           for a,b in zip(old_centers,new_centers))
        assert source_path.read_bytes() == source_bytes
        assert V3_FIXTURE.read_bytes() == source_bytes
        assert fingerprints(old_dir) == old_fps
    finally:
        root.destroy()


@pytest.fixture(scope="module")
def _original_rear_export_warning_dxfs(tmp_path_factory):
    root = tmp_path_factory.mktemp("rear-warning-original")
    path = root / "confirmed.p6fold"
    path.write_bytes(V3_FIXTURE.read_bytes())
    receipt = api.inspect_wire_pull_saved_export(path)
    out = root / "previous"
    api.save_wire_pull_saved_project_dxf(path, out, expected_source_sha256=receipt.source_sha256)
    assert _read_verified_v3_dxfs(out)
    return out


@pytest.mark.parametrize("timing", ["before_picker", "after_picker", "unverified", "unsaved", "switch_picker", "new_unsaved", "stale_controls", "broken_json", "invalid_utf8", "wrong_schema"])
def test_saved_rear_export_refusal_operator_chinese_and_original_dxfs(
    tmp_path, monkeypatch, caplog, timing, _original_rear_export_warning_dxfs,
):
    """Exercise the real Primary callback, file controller, source guard and writer."""
    from copy import deepcopy
    from types import SimpleNamespace
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project import export_actions
    from phase6_project_controller import Phase6ProjectController
    from phase6_project_file import PROJECT_SCHEMA, write_project
    path = tmp_path / "confirmed.p6fold"
    path.write_bytes(V3_FIXTURE.read_bytes())
    import shutil
    out = tmp_path / "previous"
    shutil.copytree(_original_rear_export_warning_dxfs, out)
    previous = _read_verified_v3_dxfs(out)
    if timing == "unverified":
        path.write_bytes(FIXTURE.read_bytes())
    controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                         schema=PROJECT_SCHEMA, route_wire_pull=True)
    if timing == "new_unsaved":
        # Same new-family source and unsaved project session as the native selector.
        spec = api.WirePullBoxSpec(637, 411, 223, 3)
        proposal = api.propose_wire_pull_holes(spec, api.wire_pull_new_project_hole_options())
        source = api.build_wire_pull_project_snapshot(spec, proposal)
        snapshot, _, _ = controller.load_wire_pull_preview(None, snapshot=source)
        assert controller.project_path is None
    else:
        snapshot, _, _ = controller.load_wire_pull_preview(path)
    result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
    designer = SimpleNamespace(_phase6_committed_source_result=result,
                               _phase6_input_snapshot=deepcopy(snapshot))
    host = SimpleNamespace(project_controller=controller, fold_designer_app=designer, root=None)
    controls = WirePullSourceControls.__new__(WirePullSourceControls)
    controls.host, controls.designer, controls.controller = host, designer, controller
    controls._source_snapshot = deepcopy(snapshot)
    controls._source_epoch = controller.project_load_epoch
    designer._wire_pull_source_controls = controls
    chooser, errors = [], []
    switched = {}
    if timing == "unsaved":
        # Real Tcl dimension edit invokes the original controller trace callback.
        # Only the unrelated visual selection sink is supplied by this harness.
        interp = tk.Tcl()
        controls.fields = {"width": tk.StringVar(interp, value="637")}
        controls.status = tk.StringVar(interp)
        controls._loading = False
        controls._dirty_fields = set()
        controls._dirty = False
        controls._writing_face_selection_draft = False
        controls._confirmed_face = ("box_body", "rear")
        selected = []
        controls._select = selected.append
        controls.fields["width"].trace_add("write", lambda *_: controls._changed("width"))
        controls.fields["width"].set("700")
        assert controls._dirty and controls._dirty_fields == {"width"}
        assert controls._confirmed_face is None and selected == [None]
    if timing == "stale_controls":
        # Actual controller reload advances its source epoch; prior controls
        # must be rejected rather than silently bound to the new source.
        controller.load_wire_pull_preview(path)
        assert controller.project_load_epoch != controls._source_epoch
    def pick(**kw):
        chooser.append(kw)
        if timing == "after_picker":
            path.write_bytes(path.read_bytes() + b"\n")
        elif timing == "switch_picker":
            other = tmp_path / "other.p6fold"
            other.write_bytes(FIXTURE.read_bytes())
            next_snapshot, _, _ = controller.load_wire_pull_preview(other)
            designer._phase6_input_snapshot = deepcopy(next_snapshot)
            designer._phase6_committed_source_result = controller.resolve_committed_source_geometry()
            switched.update(snapshot=next_snapshot, path=other)
        return str(out)
    monkeypatch.setattr(filedialog, "askdirectory", pick)
    monkeypatch.setattr(messagebox, "showerror", lambda title, body, **kw: errors.append((title, body)))
    monkeypatch.setattr(messagebox, "askyesno", lambda **kw: pytest.fail("stale source must not ask overwrite"))
    if timing == "before_picker":
        path.write_bytes(FIXTURE.read_bytes())
    elif timing in ("broken_json", "invalid_utf8", "wrong_schema"):
        # Previously opened valid source was externally damaged/replaced.
        # The actual read-and-restore Engine boundary must refuse before
        # displaying the folder chooser and preserve all prior DXFs.
        damaged = {"broken_json": b'{"schema":', "invalid_utf8": b'\xff',
                   "wrong_schema": b'{"schema":"wrong","snapshot":{}}'}[timing]
        path.write_bytes(damaged)
    assert export_actions.export_selected_dxf(host) is None
    assert len(errors) == 1 and "WIRE_PULL_" not in errors[0][1]
    if timing == "unverified":
        assert "後蓋" in errors[0][1] and "配對" in errors[0][1] and "確認" in errors[0][1]
        assert "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED" in caplog.text
    elif timing == "unsaved":
        assert "確認或取消" in errors[0][1] and "儲存" in errors[0][1]
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" in caplog.text
        assert controls._dirty and controls.fields["width"].get() == "700"
    elif timing == "new_unsaved":
        assert "儲存" in errors[0][1] and "出圖" in errors[0][1]
        assert "WIRE_PULL_PRIMARY_SAVED_PROJECT_REQUIRED" in caplog.text
        assert controller.project_path is None
    elif timing == "stale_controls":
        assert "來源已變更" in errors[0][1] and "重新開啟" in errors[0][1]
        assert "WIRE_PULL_FIXED_GROUP_SOURCE_STALE" in caplog.text
    elif timing in ("broken_json", "invalid_utf8", "wrong_schema"):
        assert "專案檔" in errors[0][1] and "重新開啟" in errors[0][1], errors
        assert "Expecting" not in errors[0][1] and "codec" not in errors[0][1]
        code = {"broken_json": "Expecting value", "invalid_utf8": "codec",
                "wrong_schema": "WIRE_PULL_SAVED_PROJECT_REQUIRED"}[timing]
        assert code in caplog.text
        assert path.read_bytes() == damaged
    elif timing == "switch_picker":
        assert "專案已切換" in errors[0][1] and "重新" in errors[0][1]
        assert "WIRE_PULL_PRIMARY_PROJECT_SWITCHED" in caplog.text
    else:
        assert "來源已變更" in errors[0][1] and "重新開啟專案" in errors[0][1]
        assert "WIRE_PULL_SAVED_SOURCE_CHANGED" in caplog.text
    assert len(chooser) == (1 if timing in ("after_picker", "switch_picker") else 0)
    if timing == "switch_picker":
        assert Path(controller.project_path) == switched["path"]
        assert controller.committed_snapshot() == designer._phase6_input_snapshot == switched["snapshot"]
    else:
        assert controller.committed_snapshot() == designer._phase6_input_snapshot == snapshot
    assert _read_verified_v3_dxfs(out) == previous


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="requires a live Tk display")
def test_main_saved_unpaired_rear_defaults_reset_confirm_open_stays_check(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    import ezdxf
    source_bytes=FIXTURE.read_bytes()
    source_path=tmp_path/'rear-unconfirmed.p6fold'; source_path.write_bytes(source_bytes)
    source=read_project(source_path)['snapshot']
    defaults=dict(source['wire_pull_standard']['options']['defaults'],fixed_pitch=510.,seal_offset=115.,
                  anchor_break=1050.,anchor_near=110.,anchor_far=155.,anchor_extra=1850.)
    old_dir=tmp_path/'prior'
    old_receipt=api.inspect_wire_pull_saved_export(V3_FIXTURE)
    assert old_receipt.manufacturing_blocker is None
    api.save_wire_pull_saved_project_dxf(V3_FIXTURE,old_dir,expected_source_sha256=old_receipt.source_sha256)
    fingerprints=lambda:{p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in old_dir.glob('*.dxf')}
    old_fps=fingerprints(); assert len(old_fps)==5
    root=tk.Tk();root.geometry("1400x900+0+0")
    errors=[];callback_errors=[]
    root.report_callback_exception=lambda *args:callback_errors.append(args)
    monkeypatch.setattr(messagebox,'showerror',lambda *args,**kw:errors.append(args))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    try:
        host=Phase6PrimaryApplication(root);root.update()
        app=host.fold_designer_app;controller=host.project_controller
        _open_main_project(app,root,monkeypatch,source_path)
        assert controller.committed_snapshot()==source and not errors and not callback_errors
        if not app.parameter_settings_window.winfo_viewable():
            app.parameter_lock_button.invoke();root.update()
        controls=app._wire_pull_source_controls._hole_defaults_controls
        assert controls.frame.winfo_viewable() and all(w.instate(('!disabled',)) for w in controls.entries.values())
        original_result=app._phase6_committed_source_result
        original_mesh=tuple(app.final_scene_view.last_cutting_mesh)
        def preview():
            for k,v in defaults.items():
                controls.fields[k].set(str(v))
            assert controls.preview_button.invoke()==1;root.update()
            assert controls._pending and controller.committed_snapshot()==source
            assert app._phase6_preview_source_result is controls._pending[4]
            assert tuple(app.final_scene_view.last_cutting_mesh)!=original_mesh
        preview()
        controls.reset_button.invoke();root.update()
        # Reset changes input values only. It must discard its abandoned
        # geometry preview, not leave a stale assembly displayed as current.
        assert controls._pending is None and app._phase6_preview_source_result is None
        assert app._phase6_committed_source_result is original_result
        assert tuple(app.final_scene_view.last_cutting_mesh)==original_mesh and controller.committed_snapshot()==source
        assert all(float(controls.fields[k].get())==v for k,v in source['wire_pull_standard']['options']['defaults'].items())
        preview()
        controls.cancel_button.invoke();root.update()
        assert not controls._pending and controller.committed_snapshot()==source
        assert tuple(app.final_scene_view.last_cutting_mesh)==original_mesh
        preview()
        controls.confirm_button.invoke();root.update()
        assert not errors and not callback_errors
        candidate=controller.committed_snapshot()
        assert candidate['wire_pull_standard']['version']==2
        assert candidate['wire_pull_standard']['options']['defaults']==defaults
        assert candidate['wire_pull_standard']['rear_flat_cover']==source['wire_pull_standard']['rear_flat_cover']
        assert candidate['wire_pull_standard']['manual']==source['wire_pull_standard']['manual']
        assert 'rear_fixed_holes' not in candidate['wire_pull_standard']
        saved=tmp_path/'rear-edited.p6fold'
        _save_as_main_project(app,root,monkeypatch,saved)
        assert read_project(saved)['snapshot']==candidate
        _open_main_project(app,root,monkeypatch,saved)
        assert controller.committed_snapshot()==candidate and not errors and not callback_errors
        assert {k:float(app._wire_pull_source_controls._hole_defaults_controls.fields[k].get()) for k in defaults}==defaults
        assert api.inspect_wire_pull_saved_export(saved).manufacturing_blocker=='WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
        monkeypatch.setattr(filedialog,'askdirectory',lambda **_:pytest.fail('unpaired source must not open formal chooser'))
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **_:pytest.fail('unpaired source must not open formal chooser'))
        app.output_export_button.invoke();root.update()
        assert len(errors)==1 and '後蓋' in str(errors[0]) and '配對孔' in str(errors[0])
        assert not callback_errors and fingerprints()==old_fps and source_path.read_bytes()==source_bytes
        for p in old_dir.glob('*.dxf'):
            d=ezdxf.readfile(p); a=d.audit(); assert d.units==4 and not a.errors and not a.fixes
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="requires a live Tk display")
def test_main_new_wire_pull_export_requires_save_in_chinese(
    tmp_path, monkeypatch, caplog, _original_rear_export_warning_dxfs,
):
    from gui import Phase6PrimaryApplication
    from tests.test_issue3508_primary_source_workspace import _menu_choice
    from tests.test_issue3508_rear_opening_gui import _assert_main_formal_four_dxfs
    import shutil
    previous = tmp_path / "previous"
    shutil.copytree(_original_rear_export_warning_dxfs, previous)
    old_dxf = _read_verified_v3_dxfs(previous)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors, exceptions, pickers = [], [], []
    root.report_callback_exception = lambda *args: exceptions.append(args)
    monkeypatch.setattr(messagebox, "showerror", lambda title, body, **kw: errors.append((title, body)))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        menu = designer.baseline_model_combo._phase6_menu
        _menu_choice(menu, '拉線箱')
        root.update()
        controller = host.project_controller
        assert not errors and not exceptions, (errors, exceptions)
        assert controller.project_path is None
        snapshot = controller.committed_snapshot()
        assert snapshot['wire_pull_standard']['version'] == 1
        with monkeypatch.context() as dialogs:
            dialogs.setattr(filedialog, "askdirectory", lambda **kw: pickers.append(kw) or str(previous))
            dialogs.setattr(messagebox, "askyesno", lambda **kw: pytest.fail("new unsaved source may not overwrite"))
            designer.output_export_button.invoke()
            root.update()
        assert not pickers and not exceptions
        assert len(errors) == 1 and '儲存' in errors[0][1] and '出圖' in errors[0][1]
        assert 'WIRE_PULL_' not in errors[0][1]
        assert 'WIRE_PULL_PRIMARY_SAVED_PROJECT_REQUIRED' in caplog.text
        assert controller.committed_snapshot() == snapshot and controller.project_path is None
        assert _read_verified_v3_dxfs(previous) == old_dxf
        errors.clear()
        target = tmp_path / 'new-wire-pull.p6fold'
        _save_as_main_project(designer, root, monkeypatch, target)
        _open_main_project(designer, root, monkeypatch, target)
        assert controller.committed_snapshot() == snapshot
        assert api.inspect_wire_pull_saved_export(target).manufacturing_blocker is None
        _assert_main_formal_four_dxfs(root, designer, monkeypatch, tmp_path / 'formal')
        assert not errors and not exceptions and _read_verified_v3_dxfs(previous) == old_dxf
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="requires a live Tk display")
def test_main_saved_wire_pull_damaged_file_refuses_in_chinese(tmp_path, monkeypatch, caplog):
    """Real Main Open, saved writer, corrupt on-disk file, and recovery by Open."""
    from gui import Phase6PrimaryApplication
    source = tmp_path / "confirmed.p6fold"
    original = V3_FIXTURE.read_bytes()
    source.write_bytes(original)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors, callback_errors, chooser = [], [], []
    root.report_callback_exception = lambda *args: callback_errors.append(args)
    monkeypatch.setattr(messagebox,"showerror",lambda title,body,**kw:errors.append((title,body)))
    monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,"askyesno",lambda **kw:pytest.fail("invalid source must not overwrite"))
    try:
        host=Phase6PrimaryApplication(root)
        root.update()
        designer=host.fold_designer_app
        controller=host.project_controller
        _open_main_project(designer,root,monkeypatch,source)
        saved=controller.committed_snapshot()
        before=tmp_path/"before"
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:chooser.append(kw) or str(before))
        designer.output_export_button.invoke()
        root.update()
        assert len(chooser)==1 and not errors and not callback_errors
        protected=_read_verified_v3_dxfs(before)
        for damaged,code in ((b'{"schema":',"Expecting value"),(b'\xff',"codec"),
                             (b'{"schema":"wrong","snapshot":{}}',"WIRE_PULL_SAVED_PROJECT_REQUIRED")):
            source.write_bytes(damaged)
            designer.output_export_button.invoke()
            root.update()
            title,body=errors.pop()
            assert title=="正式 DXF 出圖來源不可用"
            assert "專案檔" in body and "重新開啟" in body
            assert code not in body and code in caplog.text
            assert not errors and not callback_errors and len(chooser)==1
            assert controller.committed_snapshot()==saved and source.read_bytes()==damaged
            assert _read_verified_v3_dxfs(before)==protected
        source.write_bytes(original)
        _open_main_project(designer,root,monkeypatch,source)
        after=tmp_path/"reopened"
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:chooser.append(kw) or str(after))
        designer.output_export_button.invoke()
        root.update()
        assert len(chooser)==2 and not errors and not callback_errors
        _read_verified_v3_dxfs(after)
        assert _read_verified_v3_dxfs(before)==protected
        assert controller.committed_snapshot()==saved and source.read_bytes()==original
    finally:
        root.destroy()
