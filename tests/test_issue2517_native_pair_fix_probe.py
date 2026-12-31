import hashlib
import tkinter as tk
from tkinter import filedialog, messagebox
import ezdxf
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from gui import BoxCalculatorGUI, Phase6PrimaryApplication
from phase6_project_file import read_project
from fold_designer_bridge import _phase6_composition
from tests.test_issue2517_direct_door_partspec_original_source_engine_gate import _row
from tests.test_issue3414_scoped_marking_proto import _raw_write
from tests.test_issue3414_root_owner_native_modal import _actual_editor_confirm

def test_real_vault_head_and_tail_selected_together(tmp_path, monkeypatch, caplog):
    row = _row()
    row.update(multi_door_enabled=False, existing_parts=['box_body','head','tail'])
    initial = _raw_write(tmp_path/'ordinary-vault.p6fold',row)
    saved=tmp_path/'marked-head-tail.p6fold'
    errors=[]
    for name in ('showerror','showwarning'):
        monkeypatch.setattr(messagebox,name,lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw:True)
    root=tk.Tk(); root.geometry('1400x900+0+0')
    def pick(host,*parts):
        for key in ('z','head','tail','door','base_plate','ib','ib_door'):
            getattr(host,f'export_{key}_var').set(key in parts)
    def check(path):
        doc=ezdxf.readfile(path)
        assert doc.units==4 and not doc.audit().errors
        def pack(e):
            attrs=tuple(sorted((k,repr(v)) for k,v in e.dxf.all_existing_dxf_attribs().items() if k not in ('handle','owner')))
            return repr((e.dxftype(),attrs,tuple(map(tuple,e.get_points('xyseb'))) if e.dxftype()=='LWPOLYLINE' else ()))
        layers={k:sorted(pack(e) for e in doc.modelspace() if e.dxf.layer==k) for k in ('CUTTING','BEND','MARKING','BLIND_HOLE')}
        assert all(layers[k] for k in ('CUTTING','BEND','MARKING'))
        return layers
    try:
        primary=Phase6PrimaryApplication(root)
        primary.load_phase6_project(initial,open_designer=True); root.update()
        for key,length in (('head','7'),('tail','9')):
            primary.fold_designer_app.activate_part(key); root.update()
            editor=primary.open_part_hole_editor(key); root.update()
            f=editor._manual_marking_place
            s=dict(zip(f.__code__.co_freevars,(q.cell_contents for q in f.__closure__)))['s']
            receipt=s.manual_marking_draft
            assert receipt.output_capability=='verified_normal'
            p=receipt.context.render_data.material.representative_point()
            s.manual_mark_length.set(length);s.manual_mark_angle.set('0')
            editor._manual_marking_controls[0].invoke()
            x,y=s.canvas_view.transform.world_to_canvas(Vec2(p.x-(60 if key=='tail' else 0),p.y))
            primary.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y)); root.update()
            _actual_editor_confirm(editor); root.update()
            assert not errors and not editor.winfo_exists(),errors
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(saved))
        assert primary.save_phase6_project_as() and saved.is_file()
        snap=read_project(saved)['snapshot']
        for key in ('head','tail'):
            owner=api.resolve_workspace_physical_root_owner(snap,key)
            mark,=api.read_workspace_marking_owner_record(snap,owner)['features']
            assert api.is_manual_straight_mark(mark)
        original=saved.read_bytes()
        primary.load_phase6_project(saved,open_designer=True);root.update()
        control_dir=tmp_path/'designer';control_dir.mkdir()
        pick(primary,'head','tail')
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(control_dir))
        _phase6_composition(primary.fold_designer_app).export_selected_dxf_from_3d();root.update()
        good=sorted(control_dir.glob('*.dxf'))
        print('DESIGNER_BATCH',len(good),errors,flush=True)
        assert not errors and len(good)==2,errors
        control=[check(f) for f in good]
        w=tk.Toplevel(root);w.withdraw()
        main=BoxCalculatorGUI(w)
        main.load_phase6_project(saved,open_designer=False);root.update()
        assert main.fold_designer_app is None and not errors,errors
        main_dir=tmp_path/'main';main_dir.mkdir()
        stamps={f.name:(hashlib.sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in good}
        # Actual old files are Designer's legitimate output, copied to the chosen destination.
        # Main uses its established head.dxf/tail.dxf names independently of Designer.
        chooser=[]
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:chooser.append(1) or str(main_dir))
        pick(main,'head','tail')
        main.export_selected_dxf();root.update()
        actual=sorted(main_dir.glob('*.dxf'))
        observed={f.name:(hashlib.sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in actual}
        print('MAIN_PAIR', {'chooser_calls':len(chooser),'errors':errors,'unchanged':observed==stamps,'prior_files':len(good),'current_files':len(actual)},flush=True)
        assert saved.read_bytes()==original
        assert not errors, errors
        assert len(chooser)==1 and {f.name for f in actual}=={"head.dxf","tail.dxf"}
        assert sorted(map(repr,(check(f) for f in actual)))==sorted(map(repr,control))
        assert {f.name:(hashlib.sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in good}==stamps
        print('NATIVE_MAIN_EXACT_DXF_GEOMETRY_PARITY', flush=True)
        protected={f.name:(hashlib.sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in actual}
        def on_overwrite(*a, **kw):
            saved.write_bytes(original+b"\n")
            return True
        monkeypatch.setattr(messagebox,'askyesno',on_overwrite)
        try:
            main.export_selected_dxf(); root.update()
            assert any("\u5b58\u6a94\u4f86\u6e90\u5df2\u8b8a\u66f4" in str(e) for e in errors),errors
            assert "VAULT_SAVED_ENDCAPS_EXPORT_SOURCE_CHANGED" not in str(errors)
            assert "VAULT_SAVED_ENDCAPS_EXPORT_SOURCE_CHANGED" in caplog.text
            assert {f.name:(hashlib.sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in main_dir.iterdir()}==protected
            print('NATIVE_MAIN_STALE_SOURCE_PROTECTS_BOTH_DXFS',flush=True)
        finally:
            saved.write_bytes(original)
    finally:
        root.destroy()
