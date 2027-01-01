"""Native Main confirms and replays a CHECK, never manufacturing."""
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_confirms_reopens_and_withdraws_folded_pair(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    spec = WirePullBoxSpec(637, 411, 223, 3)
    plan = api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec),
                                          flat_bounds=(65, 20, 125, 70))
    base = api.build_wire_pull_project_snapshot(spec, plan)
    v8 = api.confirm_wire_pull_operator_folded_cover_check(
        base, face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
        fold_length=20, core_length=180, span=100, thickness=4)
    source = write_project(tmp_path / 'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': v8})
    source_raw = source.read_bytes()
    saved = tmp_path / 'paired.p6fold'
    withdrawn = tmp_path / 'withdrawn.p6fold'
    errors, callbacks, choosers = [], [], []
    monkeypatch.setattr(messagebox, 'showerror', lambda _title, msg, **_k: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_a, **_k: None)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_k: choosers.append(True))
    root = tk.Tk()
    root.report_callback_exception = lambda *_a: callbacks.append(_a[-1])
    try:
        host = Phase6PrimaryApplication(root)
        d = host.fold_designer_app
        c = host.project_controller

        def open_(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_k: str(path))
            d.project_file_menu.invoke(0)
            root.update()
            return d._wire_pull_source_controls

        def saveas(path):
            monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_k: str(path))
            d.project_file_menu.invoke(2)
            root.update()

        pair = open_(source)

        def enter_pair():
            for name, value in dict(
                    host_type='圓孔', host_diameter='5.3', host_u='145', host_v='80',
                    cover_type='長條孔', cover_u='140', cover_v='80', group='saved-main',
                    cover_slot_width='9', cover_slot_length='13', cover_slot_direction='沿 U').items():
                pair.left_pair_fields[name].set(value)

        enter_pair()
        assert pair.preview_left_pair(), pair.status.get()
        source.write_bytes(source_raw + b'\n')
        assert not pair.confirm_left_pair()
        assert '來源已變更' in pair.status.get() and c.committed_snapshot() == v8
        assert not saved.exists()
        source.write_bytes(source_raw)
        pair = open_(source)
        enter_pair()
        assert pair.preview_left_pair(), pair.status.get()
        pair.left_pair_confirm_button.invoke()
        root.update()
        snapshot = c.committed_snapshot()
        assert snapshot['wire_pull_standard']['version'] == 34, (pair.status.get(), callbacks)
        saveas(saved)
        before = saved.read_bytes(), saved.stat().st_mtime_ns
        assert read_project(saved)['snapshot'] == snapshot
        pair = open_(saved)
        assert c.committed_snapshot() == snapshot
        replay = api.replay_wire_pull_left_folded_cover_fixed_pair_check_source(snapshot)
        assert d._phase6_committed_source_result.geometry == replay.geometry
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_k: choosers.append(True))
        d.output_export_button.invoke()
        assert errors and '不可正式出圖' in errors[-1] and not choosers
        pair.left_pair_remove_button.invoke()
        root.update()
        assert c.committed_snapshot() == snapshot
        pair.left_pair_cancel_button.invoke()
        root.update()
        assert c.committed_snapshot() == snapshot
        pair.left_pair_remove_button.invoke()
        pair.left_pair_confirm_button.invoke()
        root.update()
        assert c.committed_snapshot() == v8, (pair.status.get(), callbacks)
        saveas(withdrawn)
        open_(withdrawn)
        assert c.committed_snapshot() == v8
        assert (saved.read_bytes(), saved.stat().st_mtime_ns) == before
        assert source.read_bytes() == source_raw and not callbacks
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_confirms_saved_folded_pair_for_one_dxf_and_can_revoke(tmp_path, monkeypatch):
    from hashlib import sha256
    import ezdxf
    from gui import Phase6PrimaryApplication

    spec = WirePullBoxSpec(710, 411, 223, 4)
    plan = api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec),
                                          flat_bounds=(65, 20, 125, 70))
    v8 = api.confirm_wire_pull_operator_folded_cover_check(
        api.build_wire_pull_project_snapshot(spec, plan),
        face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
        fold_length=27, core_length=180, span=100, thickness=5)
    src = write_project(tmp_path/'plain.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': v8})
    _, view, _ = api.project_wire_pull_folded_cover_check_view(v8)
    joint = next(j for j in view.geometry.joints if j.subject_part == 'left-folded-cover')
    check = api.confirm_wire_pull_left_folded_cover_fixed_pair_check_source(
        src, expected_source_sha256=sha256(src.read_bytes()).hexdigest(),
        identity=('box_body','left'), group_id='main-formal',
        host_feature=api.CircleFeature(5.3, api.FeatureAnchor.ABSOLUTE_FINISHED_FACE, api.Vec2(150,80)),
        cover_feature=api.build_wire_pull_left_pair_cover_slot_feature(
            u=152, v=80, width_mm=9, length_mm=13, rotation_deg=90),
        overlay_joint=joint)
    chk = write_project(tmp_path/'check.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': check})
    check_raw = chk.read_bytes()
    use_path = tmp_path/'formal.p6fold'
    dx = tmp_path/'left-fold-composed.dxf'
    errors, callbacks = [], []
    monkeypatch.setattr(messagebox, 'showerror', lambda _title, msg, **_k: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_a, **_k: None)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_k: pytest.fail('expected composed DXF'))
    root = tk.Tk()
    root.report_callback_exception = lambda *_a: callbacks.append(_a[-1])
    try:
        host = Phase6PrimaryApplication(root)
        designer, controller = host.fold_designer_app, host.project_controller
        def open_(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_k: str(path))
            designer.project_file_menu.invoke(0)
            root.update()
            return designer._wire_pull_source_controls

        ui = open_(chk)
        monkeypatch.setattr(messagebox, 'askyesno', lambda *_a, **_k: False)
        ui.folded_pair_manufacturing_button.invoke()
        root.update()
        assert controller.committed_snapshot() == check
        assert '已取消' in ui.status.get(), (ui.status.get(), callbacks)
        def drift(*_a, **_k):
            chk.write_bytes(check_raw + b'\n')
            return True
        monkeypatch.setattr(messagebox, 'askyesno', drift)
        ui.folded_pair_manufacturing_button.invoke()
        root.update()
        assert controller.committed_snapshot() == check and '已變更' in ui.status.get()
        assert not use_path.exists()
        chk.write_bytes(check_raw)
        ui = open_(chk)
        check_stamp = (chk.read_bytes(), chk.stat().st_mtime_ns)
        monkeypatch.setattr(messagebox, 'askyesno', lambda *_a, **_k: True)
        ui.folded_pair_manufacturing_button.invoke()
        root.update()
        formal = controller.committed_snapshot()
        assert formal['wire_pull_standard']['version'] == 35, (ui.status.get(), callbacks)
        assert not use_path.exists()
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_k: str(use_path))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(use_path)['snapshot'] == formal
        ui = open_(use_path)
        assert controller.committed_snapshot() == formal
        view = designer._phase6_committed_source_result.geometry
        assert tuple(p.part_key for p in view.parts) == ('box_body','head','tail','lid','left-folded-cover')
        assert designer._phase6_committed_source_dimensions[0] == 737
        from phase6_part_navigation import operator_part_label
        assert operator_part_label(view.parts[-1].part_key) == "左側折邊蓋"
        assert not callbacks and not errors
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_k: str(dx))
        designer.output_export_button.invoke()
        root.update()
        assert dx.exists() and not errors and not callbacks
        doc = ezdxf.readfile(dx)
        assert doc.units == 4 and not doc.audit().errors
        original_dxf = dx.read_bytes(), dx.stat().st_mtime_ns
        formal_raw = use_path.read_bytes()
        assert check_raw != formal_raw
        use_path.write_bytes(check_raw)
        replacement = use_path.read_bytes(), use_path.stat().st_mtime_ns
        assert read_project(use_path)['snapshot'] == check
        assert controller.committed_snapshot() == formal
        assert not ui.left_pair_remove_button.instate(('disabled',))
        ui.left_pair_remove_button.invoke()
        root.update()
        status = ui.status.get()
        print(f'V35_WITHDRAW_DRIFT_STATUS={status!r}', flush=True)
        assert status == '專案來源已變更，請重新開啟專案，再預覽撤回。'
        assert controller.committed_snapshot() == formal
        assert ui._left_pair_pending is None and not callbacks
        assert (use_path.read_bytes(), use_path.stat().st_mtime_ns) == replacement
        assert (dx.read_bytes(), dx.stat().st_mtime_ns) == original_dxf
        use_path.write_bytes(formal_raw)
        ui = open_(use_path)
        assert controller.committed_snapshot() == formal
        ui.left_pair_remove_button.invoke()
        root.update()
        assert ui._left_pair_pending is not None
        use_path.write_bytes(check_raw)
        before_confirm = use_path.read_bytes(), use_path.stat().st_mtime_ns
        ui.left_pair_confirm_button.invoke()
        root.update()
        assert ui.status.get() == '專案來源已變更，請重新開啟專案，再預覽撤回。'
        assert controller.committed_snapshot() == formal
        assert (use_path.read_bytes(), use_path.stat().st_mtime_ns) == before_confirm
        assert (dx.read_bytes(), dx.stat().st_mtime_ns) == original_dxf
        use_path.write_bytes(formal_raw)
        ui = open_(use_path)
        ui.left_pair_remove_button.invoke()
        ui.left_pair_confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == check, (ui.status.get(), callbacks)
        saved_formal = use_path.read_bytes(), use_path.stat().st_mtime_ns
        assert read_project(use_path)['snapshot'] == formal
        ui.left_pair_remove_button.invoke()
        root.update()
        assert ui._left_pair_pending is None, ui.status.get()
        assert ui.status.get() == '請先存檔，再預覽撤回配對孔。'
        assert (use_path.read_bytes(), use_path.stat().st_mtime_ns) == saved_formal
        use_path.write_bytes(formal_raw + b'\n')
        changed = use_path.read_bytes(), use_path.stat().st_mtime_ns
        ui.left_pair_remove_button.invoke()
        root.update()
        assert ui._left_pair_pending is None
        assert ui.status.get() == '專案來源已變更，請重新開啟專案，再預覽撤回。'
        assert (use_path.read_bytes(), use_path.stat().st_mtime_ns) == changed
        assert controller.committed_snapshot() == check
        assert (dx.read_bytes(), dx.stat().st_mtime_ns) == original_dxf
        use_path.write_bytes(formal_raw)
        withdrawn = tmp_path/'withdrawn-check.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_k: str(withdrawn))
        designer.project_file_menu.invoke(2)
        root.update()
        open_(withdrawn)
        assert not errors and not callbacks
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_k: pytest.fail('CHECK opened chooser'))
        designer.output_export_button.invoke()
        assert errors and '不可正式出圖' in errors[-1]
        assert (chk.read_bytes(), chk.stat().st_mtime_ns) == check_stamp
        assert (dx.read_bytes(), dx.stat().st_mtime_ns) == original_dxf
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_folded_cover_default_edit_keeps_check_and_formal_scope(tmp_path, monkeypatch, caplog):
    import ezdxf
    from gui import Phase6PrimaryApplication
    from tests.test_issue3508_folded_pair_check_project import _anchored_folded_sources

    _, checked, formal = _anchored_folded_sources(tmp_path)
    active, saved = [None], [None]
    output = tmp_path/'edited-fold.dxf'
    choices, errors = [], []
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **_:str(active[0]))
    def choose(**kw):
        path = output if 'DXF' in kw.get('title','') else saved[0]
        choices.append(path)
        return str(path)
    monkeypatch.setattr(filedialog,'asksaveasfilename',choose)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **_:pytest.fail('Unexpected directory chooser'))
    monkeypatch.setattr(messagebox,'showerror',lambda _,msg,**kw:errors.append(msg))
    monkeypatch.setattr(messagebox,'showinfo',lambda *_,**kw:None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *_,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *_,**kw:pytest.fail('No new manufacturing consent'))
    root=tk.Tk()
    root.geometry('1600x1000+0+0')
    root.report_callback_exception=lambda *a:errors.append(str(a[-1]))
    try:
        app=Phase6PrimaryApplication(root)
        root.update()
        designer=app.fold_designer_app
        for v,source in ((34,checked),(35,formal)):
            path=write_project(tmp_path/f'original-{v}.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
            old_bytes=path.read_bytes()
            active[0]=path
            saved[0]=tmp_path/f'edited-{v}.p6fold'
            designer.project_file_menu.invoke(0)
            root.update()
            ctl=designer._wire_pull_source_controls._hole_defaults_controls
            assert ctl.preview_button.instate(('!disabled',))
            ctl.fields['anchor_near'].set('110')
            for key, value in ctl.anchor_face_vars.items():
                value.set(key=='lid')
            assert ctl.preview(),ctl.status.get()
            assert app.project_controller.committed_snapshot()==source
            assert ctl.cancel(),ctl.status.get()
            assert app.project_controller.committed_snapshot()==source
            ctl.fields['anchor_near'].set('110')
            for key,value in ctl.anchor_face_vars.items():
                value.set(key=='lid')
            assert ctl.preview(),ctl.status.get()
            assert ctl.confirm(),ctl.status.get()
            candidate=app.project_controller.committed_snapshot()
            assert candidate['wire_pull_standard']['version']==v
            assert candidate['wire_pull_standard']['options']['defaults']['anchor_near']==110.
            if v==35:
                assert designer._phase6_committed_source_dimensions[0]==737
            designer.project_file_menu.invoke(2)
            root.update()
            assert read_project(saved[0])['snapshot']==candidate
            active[0]=saved[0]
            designer.project_file_menu.invoke(0)
            root.update()
            assert app.project_controller.committed_snapshot()==candidate
            designer.output_export_button.invoke()
            root.update()
            if v==34:
                assert len(errors)==1 and errors.pop()=="折邊蓋配對孔僅供檢查，不可正式出圖。"
                assert "WIRE_PULL_FOLDED_COVER_PAIR_CHECK_ONLY" in caplog.text
                assert not output.exists() and choices==[saved[0]]
            else:
                doc=ezdxf.readfile(output)
                assert doc.units==4 and not doc.audit().errors
                assert choices[-1]==output
            assert not errors,errors
            assert path.read_bytes()==old_bytes
    finally:
        root.destroy()
