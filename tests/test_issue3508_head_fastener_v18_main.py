"""Real Main v18 head-manufacturing confirmation node for #3508."""
import os
from hashlib import sha256
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_head_tail_flat_cover_check_main import (
    _click_cover_outer_skin, _fingerprints,
)


@pytest.mark.requires_tk_display
def test_main_explicit_head_manufacturing_confirm_save_open_uses_composed_export(
        tmp_path, monkeypatch, caplog):
    """Only an explicit Main consent promotes saved head v17 CHECK to Engine v18."""
    import gui
    import ezdxf
    from tests._issue3508_head_tail_fastener_test_support import (
        _saved_v17_head_with_opening_and_original_features,
    )
    from tests._issue3508_head_tail_fastener_test_support import _saved_v17_band

    v17, source_path, _joint = _saved_v17_head_with_opening_and_original_features(tmp_path)
    original_bytes = source_path.read_bytes()
    original_mtime = source_path.stat().st_mtime_ns

    # Preserve existing formal P1 outputs as a sentinel across v17 rejection
    # and the later v18 composed export.
    spec = WirePullBoxSpec(637, 411, 223, 3)
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    manual = (
        CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(300., 200.),
                      source_type='MANUAL_body'),
        CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(330., 200.),
                      layer='MARKING', source_type='MANUAL_body'),
    )
    p1_proposal = api.propose_wire_pull_holes(spec, manual=(('box_body', manual),))
    p1_proposal = api.set_wire_pull_head_opening(
        p1_proposal, flat_bounds=(90., 70., 150., 110.),
    )
    p1 = api.build_wire_pull_project_snapshot(p1_proposal.spec, p1_proposal)
    p1_path = write_project(tmp_path / 'p1-head-open.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': p1,
    })
    old_dxf = tmp_path / 'old-p1-dxf'
    old_dxf.mkdir()
    receipt = api.inspect_wire_pull_saved_export(p1_path)
    api.save_wire_pull_saved_project_dxf(
        p1_path, old_dxf, expected_source_sha256=receipt.source_sha256,
    )
    old_dxfs = _fingerprints(old_dxf)
    assert len(old_dxfs) == 4

    tail_v17, tail_path = _saved_v17_band(tmp_path, 'tail')
    tail_bytes = tail_path.read_bytes()
    saved_v18_path = tmp_path / 'head-v18-main-saveas.p6fold'
    composed_dxf = tmp_path / 'head-v18-main-composed.dxf'
    errors, infos, confirm_calls, pickers = [], [], [], []
    mutate_after_consent = [False]
    consent_results = [False, True, True]
    askyesno_calls = [0]

    def askyesno(title, message, **_kwargs):
        askyesno_calls[0] += 1
        confirm_calls.append((title, message))
        if mutate_after_consent[0]:
            mutate_after_consent[0] = False
            source_path.write_bytes(original_bytes + b' ')
            return True
        return consent_results.pop(0)

    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **k: infos.append(a))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'askyesno', askyesno)
    monkeypatch.setattr(messagebox, 'askokcancel', lambda *a, **k: True)
    active_path = [source_path]
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(active_path[0]))

    def ask_saveas(**kwargs):
        title = kwargs.get('title', '')
        return str(composed_dxf if 'DXF' in title else saved_v18_path)

    monkeypatch.setattr(filedialog, 'asksaveasfilename', ask_saveas)
    monkeypatch.setattr(
        filedialog, 'askdirectory',
        lambda **_kw: pickers.append('directory') or str(tmp_path / 'unexpected-split-export'),
    )
    original_confirm = api.confirm_wire_pull_head_fastener_manufacturing_source

    def tracked_confirm(*args, **kwargs):
        confirm_calls.append(('Engine v18 API', kwargs.get('confirmed')))
        return original_confirm(*args, **kwargs)

    monkeypatch.setattr(api, 'confirm_wire_pull_head_fastener_manufacturing_source', tracked_confirm)

    callback_errors = []
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *_args: callback_errors.append(_args[-1])
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert host.project_controller.committed_snapshot() == v17
        assert host.project_controller.project_path == str(source_path)

        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        for key, variable in panel.visible_vars.items():
            wanted = key in ('head', 'head_flat_cover')
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()
        controls.axis.view_init(elev=82, azim=0, vertical_axis='y')
        controls.axis.figure.canvas.draw()
        _click_cover_outer_skin(root, controls, 'head')
        assert controls._mesh_selected_face == ('head', 'outer')
        assert controls._head_fastener_manufacturing_frame.winfo_viewable()
        assert host.project_controller.committed_snapshot()['wire_pull_standard']['version'] == 17

        # The ordinary Main DXF button remains fail-closed on unconfirmed v17.
        designer.output_export_button.invoke()
        root.update()
        assert errors and '固定帶' in str(errors[-1]) and '不可正式出圖' in str(errors[-1])
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY' not in str(errors[-1])
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY' in caplog.text
        assert pickers == []
        assert _fingerprints(old_dxf) == old_dxfs

        # A visible preview button must not expose raw errors when the
        # selected v17 saved file is independently replaced or moved.
        assert controls.head_fastener_manufacturing_preview_button.instate(('!disabled',))
        caplog.clear()
        source_path.write_bytes(tail_bytes)
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        assert '來源已變更' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED' in caplog.text
        assert controls._head_fastener_manufacturing_pending is None
        assert host.project_controller.committed_snapshot() == v17
        assert source_path.read_bytes() == tail_bytes and _fingerprints(old_dxf) == old_dxfs
        source_path.write_bytes(original_bytes)
        os.utime(source_path, ns=(source_path.stat().st_atime_ns, original_mtime))
        moved = tmp_path/'moved-source.p6fold'
        source_path.rename(moved)
        caplog.clear()
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        assert '重新開啟' in controls.status.get() and 'No such file' not in controls.status.get()
        assert 'No such file or directory' in caplog.text
        assert controls._head_fastener_manufacturing_pending is None
        assert moved.read_bytes() == original_bytes and _fingerprints(old_dxf) == old_dxfs
        assert host.project_controller.committed_snapshot() == v17 and askyesno_calls[0] == 0
        moved.rename(source_path)
        os.utime(source_path, ns=(source_path.stat().st_atime_ns, original_mtime))

        # Preview and explicit cancel do not update the project or old DXFs.
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        assert controls._head_fastener_manufacturing_pending is not None
        controls.head_fastener_manufacturing_cancel_button.invoke()
        root.update()
        assert controls._head_fastener_manufacturing_pending is None
        assert host.project_controller.committed_snapshot() == v17
        assert source_path.read_bytes() == original_bytes
        assert source_path.stat().st_mtime_ns == original_mtime
        assert _fingerprints(old_dxf) == old_dxfs

        # Declining the separate confirmation also leaves v17 untouched.
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        controls.head_fastener_manufacturing_confirm_button.invoke()
        root.update()
        assert controls._head_fastener_manufacturing_pending is None
        assert host.project_controller.committed_snapshot() == v17
        assert source_path.read_bytes() == original_bytes
        assert _fingerprints(old_dxf) == old_dxfs

        # A real CHECK call that changes the saved source before returning is
        # rejected by the post-preview guard with the same operator guidance.
        original_band_check = api.project_wire_pull_head_tail_fastener_band_check

        def check_then_rewrite_source(*args, **kwargs):
            result = original_band_check(*args, **kwargs)
            source_path.write_bytes(original_bytes + b' ')
            return result

        monkeypatch.setattr(
            api, 'project_wire_pull_head_tail_fastener_band_check', check_then_rewrite_source,
        )
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        monkeypatch.setattr(
            api, 'project_wire_pull_head_tail_fastener_band_check', original_band_check,
        )
        assert controls.status.get() == (
            '封頭／封尾固定帶加工來源已變更，請重新開啟專案並重新預覽確認。'
        )
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED' not in controls.status.get()
        assert controls._head_fastener_manufacturing_pending is None
        assert host.project_controller.committed_snapshot() == v17
        assert source_path.read_bytes() == original_bytes + b' '
        assert _fingerprints(old_dxf) == old_dxfs
        source_path.write_bytes(original_bytes)
        os.utime(source_path, ns=(source_path.stat().st_atime_ns, original_mtime))

        # A stale source between preview and opening the consent dialog must
        # be presented in Traditional Chinese without showing the dialog.
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        assert controls._head_fastener_manufacturing_pending is not None
        source_path.write_bytes(original_bytes + b' ')
        dialog_calls_before_stale_confirm = askyesno_calls[0]
        controls.head_fastener_manufacturing_confirm_button.invoke()
        root.update()
        assert controls.status.get() == (
            '封頭／封尾固定帶加工來源已變更，請重新開啟專案並重新預覽確認。'
        )
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED' not in controls.status.get()
        assert askyesno_calls[0] == dialog_calls_before_stale_confirm
        assert not [row for row in confirm_calls if row[0] == 'Engine v18 API']
        assert controls._head_fastener_manufacturing_pending is None
        assert host.project_controller.committed_snapshot() == v17
        assert source_path.read_bytes() == original_bytes + b' '
        assert _fingerprints(old_dxf) == old_dxfs
        source_path.write_bytes(original_bytes)
        os.utime(source_path, ns=(source_path.stat().st_atime_ns, original_mtime))

        # A source rewrite while the consent dialog is active is caught by the
        # post-dialog hash/epoch/snapshot/Joint guard before Engine v18 is called.
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        mutate_after_consent[0] = True
        controls.head_fastener_manufacturing_confirm_button.invoke()
        root.update()
        assert controls.status.get() == (
            '封頭／封尾固定帶加工來源已變更，請重新開啟專案並重新預覽確認。'
        )
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED' not in controls.status.get()
        assert not [row for row in confirm_calls if row[0] == 'Engine v18 API']
        assert host.project_controller.committed_snapshot() == v17
        assert source_path.read_bytes() == original_bytes + b' '
        assert _fingerprints(old_dxf) == old_dxfs
        source_path.write_bytes(original_bytes)
        os.utime(source_path, ns=(source_path.stat().st_atime_ns, original_mtime))

        # A source rewrite after the real Engine resolve is still rejected
        # before the candidate can become committed project state.
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        original_resolve = api.resolve_manufacturing_request

        def resolve_then_rewrite_source(*args, **kwargs):
            result = original_resolve(*args, **kwargs)
            source_path.write_bytes(original_bytes + b' ')
            return result

        monkeypatch.setattr(api, 'resolve_manufacturing_request', resolve_then_rewrite_source)
        controls.head_fastener_manufacturing_confirm_button.invoke()
        root.update()
        monkeypatch.setattr(api, 'resolve_manufacturing_request', original_resolve)
        assert controls.status.get() == (
            '封頭／封尾固定帶加工來源已變更，請重新開啟專案並重新預覽確認。'
        )
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED' not in controls.status.get()
        assert host.project_controller.committed_snapshot() == v17
        assert source_path.read_bytes() == original_bytes + b' '
        assert _fingerprints(old_dxf) == old_dxfs
        stale_resolve_calls = [row for row in confirm_calls if row[0] == 'Engine v18 API']
        assert len(stale_resolve_calls) == 1
        confirm_calls[:] = [row for row in confirm_calls if row[0] != 'Engine v18 API']
        source_path.write_bytes(original_bytes)
        os.utime(source_path, ns=(source_path.stat().st_atime_ns, original_mtime))

        # Fresh source, fresh preview, then the explicit Yes is the only v18 call.
        controls.head_fastener_manufacturing_preview_button.invoke()
        root.update()
        assert controls._head_fastener_manufacturing_pending is not None
        controls.head_fastener_manufacturing_confirm_button.invoke()
        root.update()
        confirmed = host.project_controller.committed_snapshot()
        assert confirmed['wire_pull_standard']['version'] == 18
        assert confirmed['wire_pull_standard']['head_tail_fastener_band_check'] == v17['wire_pull_standard']['head_tail_fastener_band_check']
        assert len([row for row in confirm_calls if row[0] == 'Engine v18 API']) == 1
        assert source_path.read_bytes() == original_bytes
        assert source_path.stat().st_mtime_ns == original_mtime

        # Use the existing Main SaveAs/Open controls; v18 replay must restore
        # the committed source before the unmodified Primary DXF button routes
        # through receipt.composed_output and the common Engine writer.
        designer.project_file_menu.invoke(2)
        root.update()
        assert saved_v18_path.is_file()
        saved_v18 = read_project(saved_v18_path)['snapshot']
        assert saved_v18 == confirmed
        assert api.inspect_wire_pull_saved_export(saved_v18_path).composed_output is True
        active_path[0] = saved_v18_path
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller.committed_snapshot() == confirmed
        assert '正式來源已由 Engine 確認' in controls.status.get()

        before_renders = dict(api.restore_wire_pull_project_snapshot(v17)[1])
        reopened_renders = dict(api.restore_wire_pull_project_snapshot(confirmed)[1])
        for key in ('box_body', 'head', 'tail', 'lid'):
            original_process = tuple(
                primitive for primitive in before_renders[key].scene.primitives
                if primitive.layer in ('CUTTING', 'BEND', 'MARKING', 'BLIND_HOLE')
            )
            assert all(
                primitive in reopened_renders[key].scene.primitives
                for primitive in original_process
            )

        designer.output_export_button.invoke()
        root.update()
        assert composed_dxf.is_file()
        assert pickers == []
        doc = ezdxf.readfile(composed_dxf)
        assert doc.header['$INSUNITS'] == 4
        assert not doc.audit().errors
        entities = tuple(doc.modelspace())
        layers = {str(entity.dxf.layer).upper() for entity in entities}
        assert {'CUTTING', 'BEND', 'MARKING'} <= layers
        assert sum(
            entity.dxftype() == 'CIRCLE' and entity.dxf.layer.upper() == 'CUTTING'
            for entity in entities
        ) >= 2
        assert len(tuple(tmp_path.glob('head-v18-main-composed.dxf'))) == 1
        assert _fingerprints(old_dxf) == old_dxfs
        assert source_path.read_bytes() == original_bytes

        # A saved tail CHECK exposes its own explicit confirmation entry;
        # without that confirmation the standard Main DXF still refuses it.
        active_path[0] = tail_path
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller.committed_snapshot() == tail_v17
        controls = designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke()
        root.update()
        panel = designer._phase6_assembly_panel_owner
        for key, variable in panel.visible_vars.items():
            wanted = key in ('tail', 'tail_flat_cover')
            if bool(variable.get()) != wanted and key in panel.checkbuttons:
                panel.checkbuttons[key].invoke()
                root.update()
        controls.axis.view_init(elev=-82, azim=0, vertical_axis='y')
        controls.axis.figure.canvas.draw()
        _click_cover_outer_skin(root, controls, 'tail')
        assert controls._mesh_selected_face == ('tail', 'outer')
        assert controls._head_fastener_manufacturing_frame.winfo_viewable()
        assert '封尾' in controls._head_fastener_manufacturing_frame.cget('text')
        assert controls.head_fastener_manufacturing_preview_button.instate(('!disabled',))
        assert not controls.head_fastener_manufacturing_confirm_button.instate(('!disabled',))
        designer.output_export_button.invoke()
        root.update()
        assert '固定帶' in str(errors[-1]) and '不可正式出圖' in str(errors[-1])
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY' not in str(errors[-1])
        assert 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY' in caplog.text
        assert host.project_controller.committed_snapshot() == tail_v17
        assert pickers == []
        assert _fingerprints(old_dxf) == old_dxfs
        assert tail_path.read_bytes() == tail_bytes
        assert len([row for row in confirm_calls if row[0] == 'Engine v18 API']) == 1
        assert not callback_errors
        assert any('正式 DXF 出圖完成' in str(info) for info in infos)
        print(
            'Main v17 explicit consent -> v18 Save/Open -> primary composed DXF; '
            'v17/tail fail closed; mm/audit 0; old DXFs preserved',
            flush=True,
        )
    finally:
        root.destroy()


def test_saved_single_fastener_manufacturing_preview_refusals_are_operator_chinese(
        tmp_path, caplog):
    """Real saved v17, controller/Tcl and an independently saved replacement."""
    from pathlib import Path
    from types import SimpleNamespace
    import ezdxf
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from phase6_project_controller import Phase6ProjectController
    from tests._issue3508_head_tail_fastener_test_support import _saved_v17_band

    source, path = _saved_v17_band(tmp_path, 'head')
    raw = path.read_bytes()
    spec = WirePullBoxSpec(637, 411, 223, 3)
    plain = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
    replacement = Path(write_project(tmp_path/'replacement.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': plain,
    }))
    folder = tmp_path/'existing'
    api.save_wire_pull_saved_project_dxf(replacement, folder,
        expected_source_sha256=api.inspect_wire_pull_saved_export(replacement).source_sha256)
    old = _fingerprints(folder)
    assert len(old) == 4
    for f in folder.glob('*.dxf'):
        doc = ezdxf.readfile(f)
        assert doc.units == 4 and not doc.audit().errors
    controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                         schema=PROJECT_SCHEMA, route_wire_pull=True)
    committed, _, _ = controller.load_wire_pull_preview(path)
    assert committed == source
    control = WirePullSourceControls.__new__(WirePullSourceControls)
    designer = SimpleNamespace(_phase6_input_snapshot=source,
        _phase6_3d_display_mode='assembly', _wire_pull_source_controls=control)
    control.controller=controller
    control.designer=designer
    control.host=SimpleNamespace(fold_designer_app=designer)
    control._source_snapshot=source
    control._source_epoch=controller.project_load_epoch
    control._hole_defaults_controls=None
    control._dirty=False
    control._dirty_fields=set()
    control._preview=control._pending_part_fold_edit=None
    control._head_fastener_manufacturing_pending=None
    control._mesh_selected_face=('head','outer')
    interp=tk.Tcl()
    control.status=tk.StringVar(interp)
    control._assembly_face_mode=tk.StringVar(interp,value='cover')
    observed=[]
    def rejection(raw_code, guide):
        caplog.clear()
        assert not control.preview_head_fastener_manufacturing()
        assert control._head_fastener_manufacturing_pending is None
        assert controller.committed_snapshot()==source and _fingerprints(folder)==old
        observed.append((control.status.get(), guide, raw_code in caplog.text))
    control._dirty=True
    rejection('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_STALE','確認或取消')
    control._dirty=False
    controller.set_project_path(None)
    rejection('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SAVED_PROJECT_REQUIRED','儲存')
    controller.set_project_path(path)
    path.write_bytes(replacement.read_bytes())
    changed=(path.read_bytes(),path.stat().st_mtime_ns)
    assert read_project(path)['snapshot']==plain != source
    rejection('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED','來源已變更')
    assert (path.read_bytes(),path.stat().st_mtime_ns)==changed
    path.write_bytes(raw)
    absent = tmp_path/'moved-v17.p6fold'
    path.rename(absent)
    rejection('No such file or directory','重新開啟')
    assert not path.exists() and absent.read_bytes()==raw
    absent.rename(path)
    assert all(guide in message and 'WIRE_PULL_' not in message
               and 'No such file' not in message and logged
               for message, guide, logged in observed),observed


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != "nt" and not os.environ.get("DISPLAY"),
                    reason="requires a live Tk display")
def test_main_confirmed_endcap_cover_defaults_preview_cancel_save_open(tmp_path, monkeypatch):
    """Main shares the same confirmed-source default edit and composed writer."""
    import gui
    import ezdxf
    from tests._issue3508_head_tail_fastener_test_support import (
        _saved_v17_head_with_opening_and_original_features,
    )
    from tests.test_issue3508_rear_fixed_pairs_main_gui import (
        _open_main_project, _save_as_main_project,
    )
    v17, _, joint = _saved_v17_head_with_opening_and_original_features(tmp_path)
    src = api.confirm_wire_pull_head_fastener_manufacturing_source(
        v17, expected_snapshot=v17, identity=("head","outer"),
        overlay_joint=joint.to_dict(), confirmed=True)
    path = write_project(tmp_path/"head-source.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":src})
    original = path.read_bytes()
    receipt=api.inspect_wire_pull_saved_export(path)
    old=tmp_path/"old-composed.dxf"
    api.save_wire_pull_saved_project_composed_dxf(path,old,expected_source_sha256=receipt.source_sha256)
    old_state=(old.read_bytes(),old.stat().st_mtime_ns)
    errors,pickers,callbacks=[],[],[]
    monkeypatch.setattr(messagebox,"showerror",lambda *args,**kw:errors.append(args))
    monkeypatch.setattr(messagebox,"showinfo",lambda *args,**kw:None)
    monkeypatch.setattr(messagebox,"askyesno",lambda *args,**kw:True)
    monkeypatch.setattr(messagebox,"askokcancel",lambda *args,**kw:True)
    root=tk.Tk()
    root.geometry("1600x1050+0+0")
    root.report_callback_exception=lambda *a:callbacks.append(a[-1])
    try:
        host=gui.Phase6PrimaryApplication(root); root.update()
        app=host.fold_designer_app
        controller=host.project_controller
        _open_main_project(app,root,monkeypatch,path)
        if not app.parameter_settings_window.winfo_viewable():
            app.parameter_lock_button.invoke(); root.update()
        c=app._wire_pull_source_controls._hole_defaults_controls
        assert c.frame.winfo_viewable() and c.entries["anchor_near"].instate(["!disabled"])
        def choose():
            c.fields["anchor_near"].set("110")
            c.anchor_face_vars["rear"].set(False)
            c.anchor_face_vars["lid"].set(True)
        choose()
        assert c.preview_button.invoke()==1,c.status.get()
        assert c._pending and controller.committed_snapshot()==src
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:pickers.append(kw) or str(old))
        app.output_export_button.invoke();root.update()
        assert not pickers and errors and (old.read_bytes(),old.stat().st_mtime_ns)==old_state
        errors.clear()
        c.cancel_button.invoke();root.update()
        assert controller.committed_snapshot()==src and not c._pending
        assert c.anchor_face_vars["rear"].get() and not c.anchor_face_vars["lid"].get()
        choose()
        assert c.preview_button.invoke()==1,c.status.get()
        assert c.confirm_button.invoke()==1,c.status.get()
        candidate=controller.committed_snapshot()
        row=candidate["wire_pull_standard"]
        assert row["version"]==18 and row["options"]["anchor_faces"]==[["lid","outer"]]
        assert row["head_fastener_manufacturing"]["cutting_sources"]==src["wire_pull_standard"]["head_fastener_manufacturing"]["cutting_sources"]
        saved=tmp_path/"updated.p6fold"
        _save_as_main_project(app,root,monkeypatch,saved)
        _open_main_project(app,root,monkeypatch,saved)
        assert controller.committed_snapshot()==candidate==read_project(saved)["snapshot"]
        c=app._wire_pull_source_controls._hole_defaults_controls
        assert c.anchor_face_vars["lid"].get() and not c.anchor_face_vars["rear"].get()
        output=tmp_path/"new-composed.dxf"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(output))
        app.output_export_button.invoke();root.update()
        assert not errors and not callbacks,(errors,callbacks)
        doc=ezdxf.readfile(output); assert doc.units==4 and not doc.audit().errors
        assert path.read_bytes()==original and (old.read_bytes(),old.stat().st_mtime_ns)==old_state
    finally:
        root.destroy()
