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
def test_main_pair_rejects_file_change_during_engine_replay(tmp_path,monkeypatch,caplog):
    import gui
    base=api.edit_wire_pull_left_flat_cover_source(_source(),enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base});raw=path.read_bytes()
    root=tk.Tk();callbacks=[];root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:None)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();d=host.fold_designer_app;c=host.project_controller
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(path));d.project_file_menu.invoke(0);root.update()
        control=d._wire_pull_source_controls
        values=dict(group='race',host_type='圓孔',host_diameter='4',host_u='142.5',host_v='145.5',
                    cover_type='圓孔',cover_diameter='5',cover_u='98.5',cover_v='144.5')
        for k,v in values.items():control.left_pair_fields[k].set(v)
        control.left_pair_preview_button.invoke();root.update();assert control._left_pair_pending
        stale=control
        other=api.edit_wire_pull_left_flat_cover_source(_source(WirePullBoxSpec(647,411,223,3)),enabled=True,cover_thickness_mm=4)
        otherpath=write_project(tmp_path/'other.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':other})
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(otherpath));d.project_file_menu.invoke(0);root.update()
        stale.confirm_left_pair();root.update();assert c.committed_snapshot()==other
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(path));d.project_file_menu.invoke(0);root.update()
        control=d._wire_pull_source_controls
        for k,v in values.items():control.left_pair_fields[k].set(v)
        control.left_pair_preview_button.invoke();root.update();assert control._left_pair_pending
        real=api.confirm_wire_pull_left_fixed_pair_source
        def drift(*args,**kwargs):
            result=real(*args,**kwargs);path.write_bytes(raw+b' ');return result
        monkeypatch.setattr(api,'confirm_wire_pull_left_fixed_pair_source',drift)
        control.left_pair_confirm_button.invoke();root.update()
        assert '來源已變更' in control.status.get() and 'WIRE_PULL_' not in control.status.get(), control.status.get()
        assert 'WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED' in caplog.text
        assert c.committed_snapshot()==base and not callbacks
        path.write_bytes(raw);monkeypatch.setattr(api,'confirm_wire_pull_left_fixed_pair_source',real)
        control.left_pair_cancel_button.invoke();root.update()
        control.left_pair_preview_button.invoke();root.update();assert control._left_pair_pending
        control.left_pair_confirm_button.invoke();root.update()
        assert c.committed_snapshot()['wire_pull_standard']['version']==9 and not callbacks
    finally:root.destroy()

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_pair_explicit_inputs_use_public_engine_types(tmp_path,monkeypatch):
    import gui
    base=api.edit_wire_pull_left_flat_cover_source(_source(),enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    root=tk.Tk();callbacks=[];root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:None)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();d=host.fold_designer_app
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(path));d.project_file_menu.invoke(0);root.update()
        control=d._wire_pull_source_controls
        values=dict(group='types',host_type='圓孔',host_diameter='4',host_u='142.5',host_v='145.5',
                    cover_type='圓孔',cover_diameter='5',cover_u='98.5',cover_v='144.5')
        for k,v in values.items():control.left_pair_fields[k].set(v)
        result=control._left_pair_inputs()
        assert isinstance(result['host_feature'],api.CircleFeature)
        assert isinstance(result['cover_feature'],api.CircleFeature)
        assert result['host_feature'].offset==api.Vec2(142.5,145.5)
        assert result['cover_feature'].offset==api.Vec2(98.5,144.5)
        assert not callbacks
    finally:root.destroy()
