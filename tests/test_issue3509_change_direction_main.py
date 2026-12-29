import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_mixed_strip_junction import _source, _row

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'), reason='requires native Tk display')
def test_saved_mixed_direction_main(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    base = _source()
    args = dict(identity=('box_body','left'), seam_u=130., seam_v=195., strip_thickness_mm=3., priority='u')
    make = api.confirm_wire_pull_left_mixed_u_strip_project_check
    plain,_ = make(base, expected_snapshot=base, **args)
    paired,_ = make(base, expected_snapshot=base, screw_rows=[_row('p','primary',1,100.,185.)], **args)
    paths = [write_project(tmp_path/name, {'schema':PROJECT_SCHEMA,'snapshot':snap}) for name,snap in [('plain.p6fold',plain),('paired.p6fold',paired)]]
    old = [p.read_bytes() for p in paths]
    errors=[]; callbacks=[]
    root=tk.Tk(); root.geometry('1400x900+0+0'); root.report_callback_exception=lambda *a: callbacks.append(a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k: errors.append(a))
    try:
        host=Phase6PrimaryApplication(root); root.update(); app=host.fold_designer_app
        def open_path(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw: str(path))
            app.project_file_menu.invoke(0); root.update()
            assert not errors and not callbacks
            return app._wire_pull_source_controls
        c=open_path(paths[1]); app.parameter_lock_button.invoke(); root.update()
        c.mixed_strip_priority.set('V'); c.strip_direction_button.invoke()
        assert c._strip_pending is None and host.project_controller.committed_snapshot()==paired
        assert '已有配對孔' in c.status.get()
        c=open_path(paths[0]); c.mixed_strip_priority.set('V'); c.strip_direction_button.invoke()
        assert c._strip_pending and host.project_controller.committed_snapshot()==plain, c.status.get()
        c.strip_cancel_button.invoke(); assert host.project_controller.committed_snapshot()==plain
        c.mixed_strip_priority.set('V'); c.strip_direction_button.invoke(); assert c._strip_pending, c.status.get()
        c.strip_confirm_button.invoke(); root.update(); result=host.project_controller.committed_snapshot()
        assert result['wire_pull_standard']['left_mixed_u_strip_check']['priority']=='v', c.status.get()
        assert api.withdraw_wire_pull_left_mixed_u_strip_project_check(result, expected_snapshot=result)==base
        view=api.project_wire_pull_left_mixed_u_strip_project_check_view(result)
        assert len(view.junction_contacts)==2 and all(x.evidence['overlap_area']>0 for x in view.junction_contacts)
        target=tmp_path/'changed.p6fold'; monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(target))
        app.project_file_menu.invoke(2); root.update(); assert read_project(target)['snapshot']==result
        open_path(target); assert host.project_controller.committed_snapshot()==result
        assert [p.read_bytes() for p in paths]==old and not errors and not callbacks
        with pytest.raises(ValueError,match='CHECK_ONLY'): api.inspect_wire_pull_saved_export(target)
        print('paired refused; cancel, confirmation, save/open and CHECK gate passed',flush=True)
    finally: root.destroy()
