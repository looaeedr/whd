import os,sys,tkinter as tk
from hashlib import sha256
from tkinter import filedialog,messagebox
import pytest
from ae_engine import WirePullBoxSpec,manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature,FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import read_project,write_project,PROJECT_SCHEMA
from tests.test_issue3508_wire_pull_part_fold_inputs import _source

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_left_pair_explicit_slot_save_open_exports_formally(tmp_path,monkeypatch):
    from gui import Phase6PrimaryApplication
    from ae_engine.sheetmetal_feature_core import ProfileFeature
    from ae_engine.sheetmetal_feature_surface import _feature_footprint

    base=api.edit_wire_pull_left_flat_cover_source(_source(),enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    source_bytes=path.read_bytes()
    out=tmp_path/'old';out.mkdir()
    receipt=api.inspect_wire_pull_saved_export(path)
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    def fp():
        return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}
    old=fp();errors=[];pickers=[];callbacks=[];root=tk.Tk()
    root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**k:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **_k:pickers.append(True) or str(out))
    try:
        host=Phase6PrimaryApplication(root);root.update();d=host.fold_designer_app;c=host.project_controller
        def open_(target):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **_k:str(target))
            d.project_file_menu.invoke(0);root.update()
            return d._wire_pull_source_controls
        control=open_(path)
        assert c.committed_snapshot()==base
        values=dict(group='ui:slot',host_type='圓孔',host_diameter='5.3',host_u='142.5',host_v='145.5',
                    cover_type='長條孔',cover_u='98.5',cover_v='144.5',
                    cover_slot_width='9',cover_slot_length='13')
        for key,value in values.items():
            control.left_pair_fields[key].set(value)
        control.left_pair_preview_button.invoke();root.update()
        assert not control._left_pair_pending and c.committed_snapshot()==base
        control.left_pair_fields['cover_slot_direction'].set('沿 U')
        control.left_pair_preview_button.invoke();root.update()
        assert control._left_pair_pending and c.committed_snapshot()==base, (control.status.get(), callbacks)
        control.left_pair_fields['cover_slot_direction'].set('沿 V')
        control.left_pair_confirm_button.invoke();root.update()
        assert '重新預覽' in control.status.get() and c.committed_snapshot()==base
        control.left_pair_cancel_button.invoke();root.update()
        control.left_pair_preview_button.invoke();root.update()
        assert control._left_pair_pending and c.committed_snapshot()==base, (control.status.get(), callbacks)
        control.left_pair_confirm_button.invoke();root.update()
        pair=c.committed_snapshot();record=pair['wire_pull_standard']['left_fixed_pair_check']
        assert pair['wire_pull_standard']['version']==9
        confirmed_status=control.status.get()
        feature=record['cover_feature']
        assert isinstance(feature,ProfileFeature) and feature.rotation_deg==90
        assert _feature_footprint(feature,0.,0.).bounds==pytest.approx((94.,138.,103.,151.))
        assert record['world'][0][1:]==pytest.approx(record['world'][1][1:])
        save_path=tmp_path/'slot.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **_k:str(save_path))
        d.project_file_menu.invoke(2);root.update()
        assert read_project(save_path)['snapshot']==pair
        control=open_(save_path);assert c.committed_snapshot()==pair
        reopened_status=control.status.get(); reopened_banner=control._check_banner.winfo_manager()
        d.output_export_button.invoke();root.update()
        assert not errors and len(pickers)==1 and path.read_bytes()==source_bytes and not callbacks
        new=fp()
        assert set(new)==set(old)
        assert new['box_body.dxf']!=old['box_body.dxf']
        assert new['left_flat_cover.dxf']!=old['left_flat_cover.dxf']
        _,baseline_renders=api.restore_wire_pull_project_snapshot(base)
        baseline_by_key=dict(baseline_renders)
        for key in ('head','tail','lid'):
            assert api.verify_saved_part_render_data_dxf(baseline_by_key[key],str(out / (key+'.dxf'))).ok
        pair_receipt=api.inspect_wire_pull_saved_export(save_path,expected_snapshot=pair)
        assert pair_receipt.manufacturing_blocker is None
        _,renders=api.restore_wire_pull_project_snapshot(pair)
        import ezdxf
        by_key=dict(renders)
        for key,target in ((p.stem,str(p)) for p in out.glob('*.dxf')):
            doc=ezdxf.readfile(target)
            assert doc.header['$INSUNITS']==4 and not doc.audit().errors
            assert api.verify_saved_part_render_data_dxf(by_key[key],target).ok
        assert ('已確認左蓋配對孔' in confirmed_status and '未授權' not in confirmed_status
                and '已還原左蓋配對孔' in reopened_status and not reopened_banner
                and 'CHECK' not in confirmed_status and 'CHECK' not in reopened_status
                and '僅供檢查' not in reopened_status), (confirmed_status,reopened_status,reopened_banner)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_open_saved_v9_slot_uses_official_formal_export_button(tmp_path,monkeypatch):
    from gui import Phase6PrimaryApplication

    spec=WirePullBoxSpec(637,411,223,3)
    anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE
    base=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    base=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
    v4_path=write_project(tmp_path/'before-pair.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    v4_receipt=api.inspect_wire_pull_saved_export(v4_path,expected_snapshot=base)
    pair=api.confirm_wire_pull_left_fixed_pair_source(v4_path,
        expected_source_sha256=v4_receipt.source_sha256,identity=('box_body','left'),
        group_id='main:slot',axis=(-1,0,0),
        host_feature=CircleFeature(5.3,anchor,Vec2(142.5,145.5)),
        cover_feature=api.build_wire_pull_left_pair_cover_slot_feature(
            u=98.5,v=144.5,width_mm=9,length_mm=13,rotation_deg=90))
    project=write_project(tmp_path/'saved-v9-slot.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':pair})
    out=tmp_path/'main-formal-dxf';out.mkdir()
    errors=[];messages=[];pickers=[];callbacks=[]
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:messages.append(a))
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**k:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **k:pickers.append(True) or str(out))
    root=tk.Tk();root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    try:
        host=Phase6PrimaryApplication(root);root.update();d=host.fold_designer_app;c=host.project_controller
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(project))
        d.project_file_menu.invoke(0);root.update()
        assert c.committed_snapshot()==pair
        assert not getattr(d._wire_pull_source_controls,'_dirty',False)
        expected=api.inspect_wire_pull_saved_export(project,expected_snapshot=pair)
        assert expected.manufacturing_blocker is None
        warnings=d._phase6_committed_source_result.diagnostics.warnings
        assert 'WIRE_PULL_LEFT_PAIR_CHECK_ONLY' not in warnings
        assert 'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED' not in warnings
        d.output_export_button.invoke();root.update()
        assert len(pickers)==1 and not errors and not callbacks
        outputs={p.stem:p for p in out.glob('*.dxf')}
        assert set(outputs)==set(expected.part_keys)
        _,renders=api.restore_wire_pull_project_snapshot(pair)
        by_key=dict(renders)
        import ezdxf
        for key,path in outputs.items():
            doc=ezdxf.readfile(path)
            assert doc.header['$INSUNITS']==4 and not doc.audit().errors
            assert api.verify_saved_part_render_data_dxf(by_key[key],path).ok
        assert messages and '正式 DXF 出圖完成' in messages[-1][0]
        control=d._wire_pull_source_controls
        assert '已還原左蓋配對孔' in control.status.get() and not control._check_banner.winfo_manager(), (control.status.get(),control._check_banner.cget('text'))
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_left_pair_default_edit_keeps_slot_formal_and_circle_check(tmp_path,monkeypatch):
    import ezdxf
    from gui import Phase6PrimaryApplication
    from tests.test_issue3508_left_fixed_pair_check import _left_pair_default_sources
    _, slot, circle = _left_pair_default_sources(tmp_path)
    active, saved = [None], [None]
    output=tmp_path/'new-formal'; output.mkdir()
    errors, choices = [], []
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **_:str(active[0]))
    monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **_:str(saved[0]))
    monkeypatch.setattr(filedialog,'askdirectory',lambda **_:choices.append(output) or str(output))
    monkeypatch.setattr(messagebox,'showerror',lambda _,msg,**kw:errors.append(msg))
    monkeypatch.setattr(messagebox,'showinfo',lambda *_,**kw:None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *_,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *_,**kw:True)
    root=tk.Tk()
    root.geometry('1600x1000+0+0')
    root.report_callback_exception=lambda *a:errors.append(str(a[-1]))
    try:
        app=Phase6PrimaryApplication(root); root.update()
        designer=app.fold_designer_app
        for index,source in enumerate((circle,slot)):
            path=write_project(tmp_path/f'original-{index}.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
            raw=path.read_bytes()
            active[0]=path; saved[0]=tmp_path/f'edited-{index}.p6fold'
            designer.project_file_menu.invoke(0);root.update()
            if not designer.parameter_settings_window.winfo_viewable():
                designer.parameter_lock_button.invoke();root.update()
            ctl=designer._wire_pull_source_controls._hole_defaults_controls
            assert ctl.preview_button.instate(('!disabled',))
            ctl.fields['anchor_near'].set('110')
            for key,value in ctl.anchor_face_vars.items():value.set(key=='lid')
            assert ctl.preview(),ctl.status.get()
            assert app.project_controller.committed_snapshot()==source
            if index==0:
                assert ctl.cancel(),ctl.status.get()
                ctl.fields['anchor_near'].set('110')
                for key,value in ctl.anchor_face_vars.items():value.set(key=='lid')
                assert ctl.preview(),ctl.status.get()
            assert ctl.confirm(),ctl.status.get()
            candidate=app.project_controller.committed_snapshot()
            assert candidate['wire_pull_standard']['version']==9
            assert candidate['wire_pull_standard']['options']['defaults']['anchor_near']==110.
            designer.project_file_menu.invoke(2);root.update()
            assert read_project(saved[0])['snapshot']==candidate
            active[0]=saved[0]
            designer.project_file_menu.invoke(0);root.update()
            assert app.project_controller.committed_snapshot()==candidate
            designer.output_export_button.invoke();root.update()
            if index==0:
                assert errors and not choices and not list(output.glob('*.dxf'))
                errors.clear()
            else:
                assert len(choices)==1 and len(list(output.glob('*.dxf')))==5
                for file in output.glob('*.dxf'):
                    doc=ezdxf.readfile(file)
                    assert doc.units==4 and not doc.audit().errors
            assert not errors,errors
            assert path.read_bytes()==raw
    finally:
        root.destroy()
