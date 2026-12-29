import os,sys,tkinter as tk
from tkinter import filedialog,messagebox
from copy import deepcopy
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA,read_project,write_project

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires native Tk display')
def test_saved_mixed_one_seam_main(tmp_path,monkeypatch):
    from gui import Phase6PrimaryApplication
    spec=WirePullBoxSpec(637,411,223,3.,left_return_material_mm=25.)
    a=FeatureAnchor.ABSOLUTE_FINISHED_FACE
    hole=CircleFeature(6,a,Vec2(400,100));mark=CircleFeature(2,a,Vec2(420,100),layer='MARKING')
    p=api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,mark)),))
    p=api.set_wire_pull_left_opening(p,flat_bounds=(80.,125.,180.,265.))
    base=api.build_wire_pull_project_snapshot(spec,p)
    original,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,priority='u')
    path=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':original});raw=path.read_bytes()
    errors=[];callbacks=[];root=tk.Tk();root.geometry('1400x900+0+0');root.report_callback_exception=lambda *a:callbacks.append(a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a))
    try:
        host=Phase6PrimaryApplication(root);root.update();app=host.fold_designer_app
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path));app.project_file_menu.invoke(0);root.update()
        assert not errors and not callbacks
        c=app._wire_pull_source_controls;app.parameter_lock_button.invoke();root.update()
        assert c.strip_seam_button.instate(('!disabled',))
        c.seam_edit_axis.set('U');c.seam_edit_value.set('135');c.strip_seam_button.invoke()
        assert c._strip_pending and host.project_controller.committed_snapshot()==original,c.status.get()
        c.seam_edit_value.set('136');c.strip_confirm_button.invoke()
        assert host.project_controller.committed_snapshot()==original and '重新預覽' in c.status.get()
        c.strip_cancel_button.invoke();assert host.project_controller.committed_snapshot()==original
        c.seam_edit_axis.set('U');c.seam_edit_value.set('135');c.strip_seam_button.invoke();assert c._strip_pending,c.status.get()
        c.strip_confirm_button.invoke();root.update();changed=host.project_controller.committed_snapshot()
        row=changed['wire_pull_standard']['left_mixed_u_strip_check'];prior=original['wire_pull_standard']['left_mixed_u_strip_check']
        assert row['seam_u']==135. and row['seam_v']==prior['seam_v'] and row['priority']==prior['priority']
        restored=api.withdraw_wire_pull_left_mixed_u_strip_project_check(changed,expected_snapshot=changed)
        assert restored==base
        view=api.project_wire_pull_left_mixed_u_strip_project_check_view(changed)
        assert len(view.junction_contacts)==2 and len(view.host_contacts)==4 and len(view.cover_seats)==8
        assert all(j.evidence['overlap_area']>0 for j in (*view.junction_contacts,*view.host_contacts))
        assert all(s.area_mm2>0 for s in view.cover_seats)
        target=tmp_path/'changed.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(target));app.project_file_menu.invoke(2);root.update()
        assert read_project(target)['snapshot']==changed
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(target));app.project_file_menu.invoke(0);root.update()
        assert host.project_controller.committed_snapshot()==changed and path.read_bytes()==raw and not errors and not callbacks
        with pytest.raises(ValueError,match='CHECK_ONLY'): api.inspect_wire_pull_saved_export(target)
        print('v25 seam U moved; original manual hole/mark retained, real contacts and saved CHECK replayed',flush=True)
    finally:root.destroy()
