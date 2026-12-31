import os,sys,tkinter as tk
from pathlib import Path
from tkinter import filedialog,messagebox,ttk
from hashlib import sha256
from dataclasses import replace
import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature,FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import read_project,write_project,PROJECT_SCHEMA

@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),reason='requires Tk display')
def test_main_explicit_fold_check_confirm_cancel_remove_and_export(tmp_path,monkeypatch, caplog):
    import gui
    spec=WirePullBoxSpec(637,411,223,3)
    hole=CircleFeature(4,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(400,260))
    mark=replace(hole,layer='MARKING',diameter=2,offset=Vec2(460,280))
    proposal=api.propose_wire_pull_holes(spec,manual=(('box_body',(hole,mark)),))
    base=api.build_wire_pull_project_snapshot(spec,proposal)
    path=write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base});before=path.read_bytes()
    out=tmp_path/'out';out.mkdir();receipt=api.inspect_wire_pull_saved_export(path)
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    def fp():return {f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in out.iterdir()}
    old=fp();errors=[];pickers=[];callbacks=[];root=tk.Tk()
    root.report_callback_exception=lambda *_a:callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**k:True)
    monkeypatch.setattr(filedialog,'askdirectory',lambda **k:pickers.append(True) or str(out))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();d=host.fold_designer_app;c=host.project_controller
        def open_(p):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **k:str(p));d.project_file_menu.invoke(0);root.update()
        open_(path);control=d._wire_pull_source_controls;f=control.fold_check_fields
        assert all(not v.get() for v in f.values())
        control.fold_add_preview_button.invoke();root.update()
        assert c.committed_snapshot()==base and path.read_bytes()==before
        values=dict(face='右面',edge='U 起點邊',axis='沿 X 軸',angle='-90',relation='貼外',fold_length='19',core_length='160',span='83',thickness='2.6')
        for k,v in values.items():f[k].set(v)
        control.fold_add_preview_button.invoke();root.update()
        def descendants(widget):
            yield widget
            for child in widget.winfo_children():
                yield from descendants(child)
        folded = next(w for w in descendants(control.frame) if isinstance(w, ttk.LabelFrame)
                      and w.cget('text') == '左面折邊蓋（僅檢視）')
        assert [tuple(w.cget('values')) for w in folded.winfo_children() if isinstance(w, ttk.Combobox)] == [
            ('左面','右面'), ('U 起點邊','V 終點邊'), ('沿 X 軸','沿 Y 軸'), ('-90','90'), ('貼外','嵌入'),
        ]
        assert '目前只支援左面' in control.status.get() and 'WIRE_PULL_' not in control.status.get()
        assert c.committed_snapshot()==base and control._fold_check_pending is None
        f['face'].set('左面');f['span'].set('nan')
        control.fold_add_preview_button.invoke();root.update()
        assert c.committed_snapshot()==base and control._fold_check_pending is None
        f['span'].set('83');control.fold_add_preview_button.invoke();root.update()
        assert control._fold_check_pending is not None and c.committed_snapshot()==base and path.read_bytes()==before
        assert 'left-folded-cover' in {p.part_key for p in d._phase6_committed_source_result.geometry.parts}
        control.fold_cancel_button.invoke();root.update();assert c.committed_snapshot()==base and path.read_bytes()==before
        control.fold_add_preview_button.invoke();root.update();control.fold_confirm_button.invoke();root.update()
        v8=c.committed_snapshot();assert v8['wire_pull_standard']['version']==8
        assert v8['wire_pull_standard']['manual']==base['wire_pull_standard']['manual']
        assert v8 == api.confirm_wire_pull_operator_folded_cover_check(
            base, face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
            fold_length=19, core_length=160, span=83, thickness=2.6,
        )
        saved=tmp_path/'fold.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **k:str(saved))
        d.project_file_menu.invoke(2);root.update();assert read_project(saved)['snapshot']==v8
        open_(saved);control=d._wire_pull_source_controls;assert c.committed_snapshot()==v8
        d.output_export_button.invoke();root.update()
        assert errors and '折邊蓋' in errors[-1][1] and '不可正式出圖' in errors[-1][1] and not pickers and fp()==old
        assert 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' not in errors[-1][1]
        assert 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY' in caplog.text
        v8bytes=saved.read_bytes();control.fold_remove_preview_button.invoke();root.update()
        assert c.committed_snapshot()==v8 and saved.read_bytes()==v8bytes
        control.fold_cancel_button.invoke();root.update();assert c.committed_snapshot()==v8
        control.fold_remove_preview_button.invoke();root.update();control.fold_confirm_button.invoke();root.update()
        assert c.committed_snapshot()==base and saved.read_bytes()==v8bytes
        withdrawn=tmp_path/'withdrawn.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **k:str(withdrawn))
        d.project_file_menu.invoke(2);root.update();assert read_project(withdrawn)['snapshot']==base
        d.output_export_button.invoke();root.update();assert pickers and len(fp())==4 and not callbacks
        import ezdxf
        for target in out.glob('*.dxf'):
            doc=ezdxf.readfile(target)
            assert doc.header['$INSUNITS']==4 and not doc.audit().errors
    finally:root.destroy()
