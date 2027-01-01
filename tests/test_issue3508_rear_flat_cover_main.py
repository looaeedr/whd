"""Original Main lifecycle for a single source-owned rear overlay (CHECK only)."""
from copy import deepcopy
from hashlib import sha256
import json
import os
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest
from ae_engine import manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


BLOCKER = 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
PARTS = {'box_body', 'head', 'tail', 'lid', 'rear_flat_cover'}


def fingerprints(paths):
    return {str(p): (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in paths}


def exercise_main(source, original, opened, old_dxfs, tmp_path, monkeypatch, caplog):
    import gui
    from mpl_toolkits.mplot3d import proj3d
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    two = read_project(source)['snapshot']
    bare = read_project(original)['snapshot']
    opening = read_project(opened)['snapshot']
    old = fingerprints(old_dxfs.glob('*.dxf'))
    assert len(old) == 4
    four = api.edit_wire_pull_rear_flat_cover_source(two, enabled=True, cover_thickness_mm=4)
    resolved = {t: api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=s))
                for t, s in ((2, two), (4, four), (0, bare))}
    root = tk.Tk()
    errors, messages, picker = [], [], []
    root.report_callback_exception = lambda *args: errors.append(str(args[1]))
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: messages.append(a))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: picker.append(kw) or str(old_dxfs))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer, controller = host.fold_designer_app, host.project_controller
        workspace = designer.designer_workspace
        toplevels = tuple(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))

        def open_main(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
            designer.project_file_menu.invoke(0)
            root.update()
            assert host.fold_designer_app is designer and host.project_controller is controller
            assert designer.designer_workspace is workspace
            return designer._wire_pull_source_controls

        def view(t, snapshot):
            assert not errors, errors
            assert controller.committed_snapshot() == snapshot
            g = designer._phase6_committed_source_result.geometry
            assert g == resolved[t].geometry
            expected_keys = PARTS if t else PARTS - {'rear_flat_cover'}
            assert set(workspace.available_parts) == expected_keys
            assert set(p.part_key for p in g.parts) == expected_keys
            assert tuple(hi-lo for lo,hi in triangle_bounds(tuple(tri for p in g.parts for tri in p.formed_world_triangles))) == (637,411,223)
            assert g.part('lid').formed_world_triangles == resolved[0].geometry.part('lid').formed_world_triangles
            assert g.joints[:4] == resolved[0].geometry.joints
            meshes = designer.final_scene_view._formed_pick_meshes
            artists = dict(designer.final_scene_view._hole_pick_artists)
            visible = {artists[a]: mesh for a,mesh in meshes.items() if a in artists}
            assert set(visible) == expected_keys, visible.keys()
            assert all(visible[k] == g.part(k).formed_world_triangles for k in expected_keys)
            assert tuple(w for w in root.winfo_children() if isinstance(w, tk.Toplevel)) == toplevels
            if t:
                z = triangle_bounds(g.part('rear_flat_cover').formed_world_triangles)[2]
                assert z == (-111.5, -111.5+t)
                body = g.part('box_body')
                assert triangle_bounds(body.formed_world_triangles)[2][0] == z[1]
                # Actual rear outer skin cutout, not nominal UV on a shortened blank.
                skin = unary_union([Polygon([(x,y) for x,y,_ in tri]) for tri in body.formed_world_triangles
                                    if all(abs(p[2]-z[1])<1e-6 for p in tri)])
                aperture = [Polygon(r) for r in skin.interiors if abs(Polygon(r).area-6000)<1e-6]
                assert len(aperture)==1
                assert aperture[0].bounds == pytest.approx((-154.5,-55.5,-54.5,4.5))
            print('MAIN VIEW',t,sorted(visible),'D223',flush=True)

        controls = open_main(source)
        assert not messages, messages
        if not designer.parameter_settings_window.winfo_viewable():
            designer.parameter_lock_button.invoke()
            root.update()
        assert controls.frame.winfo_viewable() and controls.cover_button.winfo_viewable()
        assert controls.cover_enabled.get() and float(controls.cover_thickness.get()) == 2
        assert controls.rear_button.instate(('disabled',))
        # Existing assembly actions share these controls with the new
        # original-panel Fold transaction; restore must not disable them.
        assert all(widget.instate(('!disabled',)) for widget in
                   (controls.preview_button, controls.confirm_button, controls.cancel_button))
        view(2, two)
        # Click the actual cover, mapped by the existing physical rear Joint to the rear source.
        face = resolved[2].geometry.part('rear_flat_cover').mounting_faces[0]
        a = controls.axis
        a.view_init(elev=0, azim=180, vertical_axis='y')
        canvas=a.figure.canvas;canvas.draw()
        u0,v0,u1,v1=face.flat_bounds
        point=tuple(o+(u1-u0)/2*u+(v1-v0)/2*v for o,u,v in zip(face.world_origin,face.u_direction,face.v_direction))
        x,y,_=proj3d.proj_transform(*point,a.get_proj());x,y=a.transData.transform((x,y))
        w=canvas.get_tk_widget();x,y=round(x),w.winfo_height()-round(y)
        w.event_generate('<ButtonPress-1>',x=x,y=y);w.event_generate('<ButtonRelease-1>',x=x,y=y);root.update()
        assert controls._mesh_selected_face == ('box_body','rear')
        assert api.wire_pull_selectable_face_render_part(controls._geometry,controls._mesh_selected_face)=='rear_flat_cover'
        print('MAIN REAR PHYSICAL CLICK PASS',flush=True)
        before=source.read_bytes()
        controls.cover_thickness.set('4');controls.preview_button.invoke();root.update()
        assert controls._preview is not None, controls.status.get()
        view(4,two)
        assert source.read_bytes()==before
        controls.cancel_button.invoke();root.update()
        assert float(controls.cover_thickness.get())==2 and controls._preview is None
        view(2,two)
        # Invalid thickness cannot replace the prior source/result.
        controls.cover_thickness.set('0');controls.confirm_button.invoke();root.update()
        assert controller.committed_snapshot()==two and source.read_bytes()==before
        assert '後蓋板厚' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_INVALID_DIMENSION: rear_cover_thickness' in caplog.text
        controls.cover_thickness.set('4');controls.confirm_button.invoke();root.update()
        view(4,four)
        assert four['wire_pull_standard']['manual']==two['wire_pull_standard']['manual']
        assert four['wire_pull_standard']['identity']['holes']==two['wire_pull_standard']['identity']['holes']
        designer.project_file_menu.invoke(1);root.update()
        assert read_project(source)['snapshot']==four
        saved=tmp_path/'main-save-as-4.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(saved))
        designer.project_file_menu.invoke(2);root.update()
        assert read_project(saved)['snapshot']==four and json.loads(saved.read_text(encoding="utf-8"))['final_geometry']=={}
        controls=open_main(saved);view(4,four)
        assert float(controls.cover_thickness.get())==4
        assert not messages, messages
        # Corrupt a detached on-disk source. Original working source/path and files survive.
        bad=tmp_path/'wrong-owner.p6fold'
        raw=json.loads(saved.read_text(encoding="utf-8"));raw['snapshot']['wire_pull_standard']['rear_flat_cover']['host_face']='right'
        bad.write_text(json.dumps(raw,ensure_ascii=False), encoding="utf-8")
        files_before=fingerprints((source,saved,bad))
        caplog.clear()
        open_main(bad)
        assert messages and "後蓋" in messages[-1][1] and "來源" in messages[-1][1] and "請重新選擇" in messages[-1][1], messages
        assert "WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID" not in messages[-1][1]
        assert "WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID" in caplog.text
        assert Path(controller.project_path)==saved
        view(4,four)
        assert fingerprints((source,saved,bad))==files_before
        caplog.clear()
        designer.output_export_button.invoke();root.update()
        message = messages[-1][1]
        assert "配對孔尚未確認" in message and "確認後蓋配對孔並儲存專案" in message, messages
        assert BLOCKER not in message
        assert BLOCKER in caplog.text
        assert not picker and fingerprints(old_dxfs.glob('*.dxf'))==old
        print('MAIN SAVE SAVE_AS REOPEN WRONG_OWNER DXF_BLOCK PASS',flush=True)
        # Withdraw the confirmed cover through the same controls; no v1 migration.
        controls.cover_button.invoke();controls.confirm_button.invoke();root.update()
        assert controller.committed_snapshot()==bare,controls.status.get()
        view(0,bare)
        assert not controls.cover_enabled.get() and not controls.rear_opening_enabled.get()
        assert controls.rear_button.instate(('!disabled',))
        withdrawn=tmp_path/'main-withdrawn.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(withdrawn))
        designer.project_file_menu.invoke(2);root.update()
        assert read_project(withdrawn)['snapshot']==bare
        controls=open_main(withdrawn);view(0,bare)
        assert read_project(original)['snapshot']==bare and read_project(opened)['snapshot']==opening
        assert fingerprints(old_dxfs.glob('*.dxf'))==old
        print('MAIN WITHDRAW SAVE REOPEN V1 PASS',flush=True)
        # Original no-cover v1 with an already-confirmed rear opening: use the
        # very same visible cover checkbox/preview/confirm and original file menu.
        controls=open_main(opened)
        assert controller.committed_snapshot()==opening and not controls.cover_enabled.get()
        assert controls.rear_opening_enabled.get()
        assert controls.rear_button.instate(('!disabled',))
        assert set(workspace.available_parts)==PARTS-{'rear_flat_cover'}
        # Never silently discard an unconfirmed original-panel dimension edit.
        caplog.clear()
        controls.fields['width'].set('638')
        controls.cover_button.invoke();controls.confirm_button.invoke();root.update()
        assert controller.committed_snapshot()==opening
        assert '請先確認或取消' in controls.status.get() and '原板' in controls.status.get()
        assert 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED' in caplog.text
        controls.cancel_button.invoke();root.update()
        controls.cover_button.invoke();controls.cover_thickness.set('2')
        controls.preview_button.invoke();root.update()
        view(2,opening)
        controls.cover_button.invoke();controls.confirm_button.invoke();root.update()
        assert controller.committed_snapshot()==opening
        assert controls.rear_button.instate(('!disabled',))
        assert controls.rear_opening_enabled.get()
        assert set(workspace.available_parts)==PARTS-{'rear_flat_cover'}
        controls.cover_button.invoke();controls.cover_thickness.set('2')
        controls.confirm_button.invoke();root.update()
        view(2,two)
        new_path=tmp_path/'main-installed-from-v1.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(new_path))
        designer.project_file_menu.invoke(2);root.update()
        assert read_project(new_path)['snapshot']==two
        controls=open_main(new_path);view(2,two)
        assert not errors
        assert read_project(opened)['snapshot']==opening
        assert fingerprints(old_dxfs.glob('*.dxf'))==old
        print('MAIN V1 INSTALL CONFIRMED_SOURCE DRAFT_GUARD SAVE_REOPEN PASS',flush=True)
    finally:
        root.destroy()


@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk or X display')
def test_main_rear_flat_cover_source_roundtrip(tmp_path, monkeypatch, caplog):
    from test_issue3508_wire_pull_physical_face_selection_engine_api import _rear_project_source
    bare, opening = _rear_project_source()
    two = api.edit_wire_pull_rear_flat_cover_source(opening, enabled=True, cover_thickness_mm=2)
    paths = tuple(write_project(tmp_path/name, {'schema':PROJECT_SCHEMA,'snapshot':snapshot})
                  for name,snapshot in (('installed-2.p6fold',two),('no-cover.p6fold',bare),('opening.p6fold',opening)))
    old = tmp_path/'old-dxfs';old.mkdir()
    receipt=api.inspect_wire_pull_saved_export(paths[1])
    api.save_wire_pull_saved_project_dxf(paths[1],old,expected_source_sha256=receipt.source_sha256)
    exercise_main(*paths, old, tmp_path, monkeypatch, caplog)


@pytest.mark.parametrize("entry", ("designer", "main"))
@pytest.mark.parametrize("reason", ("rear_owner", "folded_source", "shared_strip", "invalid_json", "missing", "schema", "missing_snapshot"))
def test_project_read_refusal_is_chinese_and_keeps_original_project(
    tmp_path, monkeypatch, caplog, entry, reason,
):
    from types import SimpleNamespace
    import phase6_project_file as file_owner
    from phase6_project_controller import Phase6ProjectController
    from gui_modules.application import fold_designer_composition_state as designer_actions
    from gui_modules import project_actions
    from test_issue3508_wire_pull_physical_face_selection_engine_api import _rear_project_source

    bare, opening = _rear_project_source()
    source = write_project(tmp_path / "original.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": bare})
    active = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                    schema=PROJECT_SCHEMA, route_wire_pull=True)
    active.load_wire_pull_preview(source)
    before = active.committed_snapshot(), active.project_path, active.project_load_epoch
    receipt = api.inspect_wire_pull_saved_export(source)
    out = tmp_path / "original-dxf"
    api.save_wire_pull_saved_project_dxf(source, out, expected_source_sha256=receipt.source_sha256)
    old = fingerprints(out.glob("*.dxf"))
    assert len(old) == 4
    import ezdxf
    assert all(ezdxf.readfile(p).units == 4 and not ezdxf.readfile(p).audit().errors
               for p in out.glob("*.dxf"))

    bad = tmp_path / "invalid.p6fold"
    if reason == "rear_owner":
        cover = api.edit_wire_pull_rear_flat_cover_source(opening, enabled=True, cover_thickness_mm=2)
        write_project(bad, {"schema": PROJECT_SCHEMA, "snapshot": cover})
        raw = json.loads(bad.read_text(encoding="utf-8"))
        raw["snapshot"]["wire_pull_standard"]["rear_flat_cover"]["host_face"] = "right"
        bad.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        expected = ("後蓋", "來源", "請重新")
        exc_type = ValueError
    elif reason == "folded_source":
        from ae_engine.contracts import FoldProfileSegment
        from ae_engine.assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource
        from tests.test_issue3508_wire_pull_part_fold_inputs import _source
        joint = AssemblyJoint("check-cover-left", "check-cover", "box_body", "inner", "left",
                              AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.USER_ADDED, direction="-X")
        profile = (FoldProfileSegment(20, -90, phase6_key="fold"),
                   FoldProfileSegment(180, None, core="core", phase6_key="core"))
        saved = api.confirm_wire_pull_folded_cover_check_source(
            _source(), host_identity=("box_body", "left"), host_edge="u_min", fold_axis="X",
            profile=profile, span=100, thickness=4, joint=joint)
        write_project(bad, {"schema": PROJECT_SCHEMA, "snapshot": saved})
        raw = json.loads(bad.read_text(encoding="utf-8"))
        raw["snapshot"]["wire_pull_standard"]["spec"]["width"] += 1
        bad.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        expected = ("折蓋", "來源", "請重新")
        exc_type = ValueError
    elif reason == "shared_strip":
        from tests.test_issue3509_left_shared_opening_folded_strip_check import make
        from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
        source_strip = make(25., 3.)
        saved, _ = api.confirm_wire_pull_left_shared_opening_strip_check(
            source_strip, expected_snapshot=source_strip, identity=("box_body", "left"),
            seam_u=130., strip_thickness_mm=3., cover_thickness_mm=3.,
            screws=(StripScrewPlacement("a", 0, 117., 180., 9., 13., 0, 5.1),
                    StripScrewPlacement("b", 1, 143., 180., 9., 13., 90, 5.1)))
        write_project(bad, {"schema": PROJECT_SCHEMA, "snapshot": saved})
        raw = json.loads(bad.read_text(encoding="utf-8"))
        raw["snapshot"]["wire_pull_standard"]["left_shared_opening_strip_check"]["base_sha256"] = "0"*64
        bad.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        expected = ("共開口固定條", "板件來源與原專案不一致", "重新選擇有效的原始存檔")
        exc_type = ValueError
    elif reason == "invalid_json":
        bad.write_text('{"snapshot":', encoding="utf-8")
        expected = ("檔案內容", "不完整", "請重新")
        exc_type = json.JSONDecodeError
    elif reason == "missing":
        expected = ("找不到", "專案檔案", "請重新")
        exc_type = FileNotFoundError
    elif reason == "schema":
        raw = json.loads(source.read_text(encoding="utf-8"))
        raw["schema"] = "unknown_schema"
        bad.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        expected = ("專案格式", "不支援", "請重新")
        exc_type = ValueError
    else:
        raw = json.loads(source.read_text(encoding="utf-8"))
        raw.pop("snapshot")
        bad.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        expected = ("專案資料未通過驗證", "重新選擇有效的原始存檔", "診斷紀錄")
        exc_type = ValueError
    originals = fingerprints(p for p in (source, bad) if p.exists())
    with pytest.raises(exc_type) as physical:
        read_project(bad)
    original_reason = str(physical.value)
    if reason == "rear_owner":
        assert original_reason == "WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID"
    if reason == "folded_source":
        assert original_reason == "WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED"
    if reason == "shared_strip":
        assert original_reason == "WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED"
    shown, callback_calls = [], []
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(bad))
    monkeypatch.setattr(messagebox, "showerror", lambda title, message, **kw: shown.append((title, message)))

    def actual_load(path, **_):
        callback_calls.append(str(path))
        return active.load_wire_pull_preview(path)

    root = tk.Tcl()
    if entry == "designer":
        composition = SimpleNamespace(app=SimpleNamespace(root=root, _project_load_callback=actual_load),
                                      _required=lambda ns, name: ns[name])
        assert designer_actions.load_project_file(composition, {"_phase6_project_file": file_owner}) is None
        assert not callback_calls  # real reader rejects before the existing callback
    else:
        host = SimpleNamespace(root=root, load_phase6_project=actual_load)
        assert project_actions.open_phase6_project(host) is None
        assert callback_calls == [str(bad)]  # real controller rejects before adoption
    assert len(shown) == 1 and shown[0][0] == "讀檔失敗"
    assert all(piece in shown[0][1] for piece in expected), shown
    assert original_reason not in shown[0][1]
    assert original_reason in caplog.text
    assert (active.committed_snapshot(), active.project_path, active.project_load_epoch) == before
    assert fingerprints(p for p in (source, bad) if p.exists()) == originals
    assert bad.exists() == (reason != "missing")
    assert fingerprints(out.glob("*.dxf")) == old


def test_rear_cover_confirm_rejects_unconfirmed_dimensions_in_chinese(tmp_path, caplog):
    from types import SimpleNamespace
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from phase6_project_controller import Phase6ProjectController
    from test_issue3508_wire_pull_physical_face_selection_engine_api import _rear_project_source
    import ezdxf

    _, opening = _rear_project_source()
    path = write_project(tmp_path / "opening.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": opening})
    ctl = WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                              schema=PROJECT_SCHEMA, route_wire_pull=True)
    ctl.controller.load_wire_pull_preview(path)
    saved = ctl.controller.committed_snapshot()
    proposal, _ = api.restore_wire_pull_project_snapshot(saved)
    receipt = api.inspect_wire_pull_saved_export(path)
    out = tmp_path / "original-dxf"
    api.save_wire_pull_saved_project_dxf(path, out, expected_source_sha256=receipt.source_sha256)
    assert len(tuple(out.glob("*.dxf"))) == 4
    assert all(ezdxf.readfile(p).units == 4 and not ezdxf.readfile(p).audit().errors
               for p in out.glob("*.dxf"))
    before = fingerprints([path, *out.glob("*.dxf")])
    ctl.designer = SimpleNamespace(_phase6_input_snapshot=deepcopy(saved))
    ctl.designer._wire_pull_source_controls = ctl
    ctl.host = SimpleNamespace(fold_designer_app=ctl.designer)
    ctl._source_snapshot = deepcopy(saved)
    ctl._source_epoch = ctl.controller.project_load_epoch
    ctl._committed_proposal = proposal
    ctl._draft_removed = tuple(proposal.removed)
    ctl._source_opening_bounds = api.project_wire_pull_opening_controls(saved)[1]
    ctl._dirty_fields = {"width"}
    for name in ("_preview", "_flat_cover_fold_edit", "_pending_part_fold_edit",
                 "_independent_pending", "_independent_detached_pending", "_right_strip_pending",
                 "_strip_pending", "_corner_preview_active", "_head_tail_check_pending",
                 "_folded_pair_pending", "_left_pair_pending", "_fixed_pair_check",
                 "_left_seal_pending", "_hole_defaults_controls", "_mesh_selected_face"):
        setattr(ctl, name, None)
    interp = tk.Tcl()
    ctl.status = tk.StringVar(interp)
    ctl._assembly_face_mode = tk.StringVar(interp, value="opening")
    ctl.cover_enabled = tk.BooleanVar(interp, value=True)
    ctl.left_cover_enabled = tk.BooleanVar(interp, value=False)
    ctl.right_cover_enabled = tk.BooleanVar(interp, value=False)
    ctl.front_seal_enabled = tk.BooleanVar(interp, value=proposal.options.seal)
    for name, bounds in zip(("rear", "right", "left", "head", "tail"), ctl._source_opening_bounds):
        setattr(ctl, name + "_opening_enabled", tk.BooleanVar(interp, value=bounds is not None))
        setattr(ctl, name + "_opening_fields", {
            str(i): tk.StringVar(interp, value=value)
            for i, value in enumerate(bounds or ("",) * 4)
        })
    ctl.fields = {"width": tk.StringVar(interp, value="638")}
    assert ctl._cover_transaction()
    assert not ctl.confirm()
    assert ctl.controller.committed_snapshot() == saved and ctl._preview is None
    assert fingerprints([path, *out.glob("*.dxf")]) == before
    assert "請先確認或取消" in ctl.status.get() and "原板" in ctl.status.get(), ctl.status.get()
    assert "WIRE_PULL_" not in ctl.status.get()
    assert "WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED" in caplog.text


def test_shared_opening_and_flat_cover_refusals_are_chinese(tmp_path, caplog):
    """Real Tcl inputs and shared Preview/Confirm; original source and four DXFs stay intact."""
    from types import SimpleNamespace
    import ezdxf
    from ae_engine import WirePullBoxSpec
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from phase6_project_controller import Phase6ProjectController

    spec = WirePullBoxSpec(637, 411, 223, 3)
    original = api.propose_wire_pull_holes(spec)
    saved = api.build_wire_pull_project_snapshot(spec, original)
    source = write_project(tmp_path / 'original.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': saved})
    out = tmp_path / 'original-dxf'
    receipt = api.inspect_wire_pull_saved_export(source)
    assert receipt.manufacturing_blocker is None
    assert len(api.save_wire_pull_saved_project_dxf(source, out, expected_source_sha256=receipt.source_sha256)) == 4
    before = fingerprints([source, *out.glob('*.dxf')])

    ctl = WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                              schema=PROJECT_SCHEMA, route_wire_pull=True)
    ctl.controller.load_wire_pull_preview(source)
    ctl.designer = SimpleNamespace(_phase6_input_snapshot=deepcopy(saved))
    ctl.designer._wire_pull_source_controls = ctl
    ctl.host = SimpleNamespace(fold_designer_app=ctl.designer)
    ctl._source_snapshot = deepcopy(saved)
    ctl._source_epoch = ctl.controller.project_load_epoch
    ctl._committed_proposal = original
    ctl._draft_removed = tuple(original.removed)
    ctl._source_opening_bounds = api.project_wire_pull_opening_controls(saved)[1]
    ctl._dirty_fields = set()
    for name in ('_preview', '_flat_cover_fold_edit', '_pending_part_fold_edit',
                 '_independent_pending', '_independent_detached_pending', '_right_strip_pending',
                 '_strip_pending', '_corner_preview_active', '_head_tail_check_pending',
                 '_folded_pair_pending', '_left_pair_pending', '_fixed_pair_check',
                 '_left_seal_pending', '_hole_defaults_controls', '_mesh_selected_face'):
        setattr(ctl, name, None)
    tcl = tk.Tcl()
    ctl.status = tk.StringVar(tcl)
    ctl._assembly_face_mode = tk.StringVar(tcl, value='opening')
    ctl.front_seal_enabled = tk.BooleanVar(tcl, value=original.options.seal)
    ctl.cover_enabled = tk.BooleanVar(tcl)
    ctl.cover_thickness = tk.StringVar(tcl)
    ctl.fields = {name: tk.StringVar(tcl, value=getattr(spec, name))
                  for name in ('width', 'height', 'depth', 'thickness')}
    for side in ('left', 'right'):
        setattr(ctl, side + '_cover_enabled', tk.BooleanVar(tcl))
        setattr(ctl, side + '_cover_thickness', tk.StringVar(tcl))
    for name in ('rear', 'right', 'left', 'head', 'tail'):
        setattr(ctl, name + '_opening_enabled', tk.BooleanVar(tcl))
        setattr(ctl, name + '_opening_fields', {str(i): tk.StringVar(tcl) for i in range(4)})
        setattr(ctl, name + '_face_bounds', tk.StringVar(tcl))
    observed = []
    def refused(callback, diagnostic, phrase):
        caplog.clear()
        assert not callback()
        observed.append((ctl.status.get(), diagnostic, phrase, diagnostic in caplog.text))
        assert ctl._preview is None and ctl.controller.committed_snapshot() == saved
        assert fingerprints([source, *out.glob('*.dxf')]) == before

    # One shared formatting/preview rule, not five different manufacturing formulas.
    for name, label in (('rear', '後面'), ('right', '右側'), ('left', '左側'),
                        ('head', '封頭上面'), ('tail', '封尾下面')):
        enabled = getattr(ctl, name + '_opening_enabled')
        fields = getattr(ctl, name + '_opening_fields')
        enabled.set(True)
        fields['0'].set('40')
        refused(ctl.preview, f'WIRE_PULL_{name.upper()}_OPENING_BOUNDS_REQUIRED', label)
        fields['0'].set('')
        enabled.set(False)

    ctl.rear_opening_enabled.set(True)
    fields = ctl.rear_opening_fields
    for var, value in zip(fields.values(), (500, 210, 400, 150)):
        var.set(value)
    with pytest.raises(ValueError) as engine:
        api.propose_wire_pull_holes_with_openings(spec, original.options, rear_bounds=(500,210,400,150),
                                                right_bounds=None, left_bounds=None, head_bounds=None, tail_bounds=None)
    refused(ctl.preview, str(engine.value), '範圍')
    fields['0'].set('invalid')
    refused(ctl.preview, "could not convert string to float:", '數字')
    ctl.rear_opening_enabled.set(False)

    for side, label in (('left', '左蓋'), ('right', '右蓋')):
        enabled = getattr(ctl, side + '_cover_enabled')
        enabled.set(True)
        getattr(ctl, side + '_cover_thickness').set('0')
        with pytest.raises(ValueError) as engine:
            getattr(api, 'edit_wire_pull_' + side + '_flat_cover_source')(
                saved, enabled=True, cover_thickness_mm=0)
        refused(ctl.confirm, str(engine.value), label + '板厚')
        enabled.set(False)
    for path in out.glob('*.dxf'):
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors
    assert all(phrase in status and 'WIRE_PULL_' not in status
               and 'could not convert' not in status and logged
               for status, _diagnostic, phrase, logged in observed), observed
