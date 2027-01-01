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
def test_main_left_pair_check_transaction(tmp_path,monkeypatch,caplog):
    import gui
    spec=WirePullBoxSpec(637,411,223,3);anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE
    hole=CircleFeature(8,anchor,Vec2(132.5,125.5))
    mark=CircleFeature(2,anchor,Vec2(175,200),layer='MARKING')
    proposal=api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,mark)),))
    proposal=api.set_wire_pull_left_opening(proposal,flat_bounds=(45,270,105,320))
    bare=api.build_wire_pull_project_snapshot(spec,proposal)
    base=api.edit_wire_pull_left_flat_cover_source(bare,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base});raw=path.read_bytes()
    other=api.edit_wire_pull_left_flat_cover_source(_source(WirePullBoxSpec(647,411,223,3)),enabled=True,cover_thickness_mm=4)
    otherpath=write_project(tmp_path/'other.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':other})
    original=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':_source()})
    out=tmp_path/'old';out.mkdir();receipt=api.inspect_wire_pull_saved_export(original)
    api.save_wire_pull_saved_project_dxf(original,out,expected_source_sha256=receipt.source_sha256)
    def fp():return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}
    old=fp();errors=[];pickers=[];callbacks=[];observed={};root=tk.Tk()
    root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**k:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **k:pickers.append(True) or str(out))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();d=host.fold_designer_app;c=host.project_controller
        def open_(target):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(target));d.project_file_menu.invoke(0);root.update()
            return d._wire_pull_source_controls
        control=open_(path);assert all(not x.get() for x in control.left_pair_fields.values())
        values=dict(group='ui:pair',host_type='圓孔',host_diameter='4',host_u='142.5',host_v='145.5',
                    cover_type='圓孔',cover_diameter='5',cover_u='98.5',cover_v='144.5')
        def fill():
            for k,v in values.items():control.left_pair_fields[k].set(v)
        fill();control.left_pair_fields['host_u'].set('132.5');control.left_pair_fields['host_v'].set('125.5')
        control.left_pair_fields['cover_u'].set('108.5');control.left_pair_fields['cover_v'].set('124.5')
        control.left_pair_preview_button.invoke();root.update();observed['conflict']=control.status.get()
        assert c.committed_snapshot()==base and control._left_pair_pending is None
        fill();control.left_pair_preview_button.invoke();root.update();assert control._left_pair_pending and c.committed_snapshot()==base
        control.left_pair_fields['cover_u'].set('99.5');control.left_pair_confirm_button.invoke();root.update()
        assert '重新預覽' in control.status.get() and c.committed_snapshot()==base
        control.left_pair_cancel_button.invoke();root.update();fill()
        control.left_pair_preview_button.invoke();root.update();assert control._left_pair_pending
        path.write_bytes(raw+b' ');control.left_pair_confirm_button.invoke();root.update()
        observed['source']=control.status.get()
        assert c.committed_snapshot()==base
        path.write_bytes(raw);control.left_pair_cancel_button.invoke();root.update()
        control.left_pair_preview_button.invoke();root.update();assert control._left_pair_pending
        control=open_(otherpath);assert c.committed_snapshot()==other and control._left_pair_pending is None
        control.left_pair_confirm_button.invoke();root.update();assert c.committed_snapshot()==other
        control=open_(path);fill();control.left_pair_preview_button.invoke();root.update()
        assert control._left_pair_pending and c.committed_snapshot()==base and path.read_bytes()==raw
        control.left_pair_confirm_button.invoke();root.update();pair=c.committed_snapshot()
        assert pair['wire_pull_standard']['version']==9
        observed['confirm']=control.status.get()
        from shapely.geometry import Point
        geometry=d._phase6_committed_source_result.geometry
        assert not geometry.part('box_body').render_data.material.covers(Point(142.5,145.5))
        assert not geometry.part('left_flat_cover').render_data.material.covers(Point(98.5,144.5))
        assert geometry.part('box_body').formed_world_triangles and geometry.part('left_flat_cover').formed_world_triangles
        assert pair['wire_pull_standard']['manual']==base['wire_pull_standard']['manual']
        saved=tmp_path/'pair.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **k:str(saved))
        d.project_file_menu.invoke(2);root.update();assert read_project(saved)['snapshot']==pair
        control=open_(saved);assert c.committed_snapshot()==pair
        observed['reopen']=control.status.get()
        assert api.inspect_wire_pull_saved_export(saved,expected_snapshot=pair).manufacturing_blocker=='WIRE_PULL_LEFT_PAIR_CHECK_ONLY'
        d.output_export_button.invoke();root.update()
        assert errors and not pickers and fp()==old
        observed['export']=errors[-1][1]
        savedraw=saved.read_bytes();control.left_pair_remove_button.invoke();root.update()
        assert control._left_pair_pending and c.committed_snapshot()==pair
        control.left_pair_cancel_button.invoke();root.update();assert c.committed_snapshot()==pair
        control.left_pair_remove_button.invoke();root.update();control.left_pair_confirm_button.invoke();root.update()
        assert c.committed_snapshot()==base and saved.read_bytes()==savedraw
        control=open_(saved);control.left_cover_enabled.set(False)
        control.preview_button.invoke();root.update()
        assert control._preview and c.committed_snapshot()==pair
        control.cancel_button.invoke();root.update();assert c.committed_snapshot()==pair
        control.left_cover_enabled.set(False);control.confirm_button.invoke();root.update()
        assert c.committed_snapshot()==bare and saved.read_bytes()==savedraw
        assert fp()==old and path.read_bytes()==raw and not callbacks
        assert ('衝突' in observed['conflict'] and '來源已變更' in observed['source']
                and all('僅供檢查' in observed[k] for k in ('confirm','reopen','export'))
                and all('WIRE_PULL_' not in text and 'CHECK' not in text for text in observed.values())), observed
        assert 'WIRE_PULL_LEFT_PAIR_MATERIAL_OR_MARKING_CONFLICT' in caplog.text
        assert 'WIRE_PULL_SAVED_SOURCE_CHANGED' in caplog.text or 'WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED' in caplog.text
        assert 'WIRE_PULL_LEFT_PAIR_CHECK_ONLY' in caplog.text
    finally:root.destroy()
