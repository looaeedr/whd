from pathlib import Path
from hashlib import sha256
from collections import Counter
from dataclasses import replace
import tkinter as tk
from tkinter import filedialog,simpledialog,messagebox
import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import read_project
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
from gui_modules.project.export_actions import export_selected_dxf
from gui import Phase6PrimaryApplication
from ezdxf.lldxf.tagwriter import TagCollector
SOURCE=Path(__file__).parent/'fixtures'/'issue3414_saved_box_body_piece_marking_donor.p6fold'
assert sha256(SOURCE.read_bytes()).hexdigest()=='6d04c7eb4459bf8b297b3860c6d156679b35e990b7078762acad56435d3b3fd3'
FIXTURE=Path.cwd()/'tests'/'fixtures'/'vault_overlay_w400_t2_fw25.p6fold'
def fp(p):return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
def layers(path):
    doc=ezdxf.readfile(path)
    assert doc.units==4 and not doc.audit().errors
    return Counter((e.dxf.layer,tuple((t.code,str(t.value)) for t in TagCollector.dxftags(e) if t.code not in (5,330))) for e in doc.modelspace() if e.dxf.layer not in ('MARKING','CHECK')),sum(e.dxf.layer=='MARKING' for e in doc.modelspace())

def assert_receiving_target_remains_ineligible(tmp_path,target_key):
    receiving=Path(__file__).parent/'fixtures'/'issue1503_legacy_receiving_without_nfb_base.p6fold'
    target_path=tmp_path/f'receiving-{target_key}.p6fold'
    target_path.write_bytes(receiving.read_bytes())
    target=read_project(target_path)['snapshot']
    geometry=object()
    opened=object()
    target_sha=fp(target_path)[0]
    source=read_project(SOURCE)['snapshot'];source_sha=fp(SOURCE)[0]
    assert api.list_saved_box_body_piece_marking_copy_parts(
        source_snapshot=source,source_project_path=SOURCE,source_project_sha256=source_sha,
        target_part_key=target_key,target_snapshot=target,target_project_path=target_path,
        target_project_sha256=target_sha,target_live_snapshot=target,target_live_geometry=geometry,
        target_opened_receipt=opened,
    )==()
    source_args=dict(source_snapshot=source,source_project_path=SOURCE,
                     source_project_sha256=source_sha,source_part_key='box_body:left_side',
                     resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    target_args=dict(target_snapshot=target,target_project_path=target_path,
                     target_project_sha256=target_sha,target_part_key=target_key,
                     target_live_snapshot=target,target_live_geometry=geometry,
                     target_opened_receipt=opened,
                     resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    with pytest.raises(ValueError,match='MANUAL_COPY_BOX_BODY_VAULT_TARGET_REQUIRED'):
        api.verify_saved_endcap_marking_copy(
            source_group_id='line:verified-real-donor',source=source_args,target=target_args,
        )
@pytest.mark.parametrize(('piece','target_key','label'),[('box_body:left_side','door','箱身左側片'),('box_body:back','base_plate','箱身後片')])
def test_true_main_actual_piece_donor(piece,target_key,label,tmp_path,monkeypatch):
    original=fp(SOURCE);src=tmp_path/'source.p6fold';raw=SOURCE.read_bytes();src.write_bytes(raw)
    target_input=tmp_path/'target-input.p6fold';target_input.write_bytes(FIXTURE.read_bytes())
    errors=[];prompts=[]
    monkeypatch.setattr(messagebox,'showerror',lambda title,text,**kw:errors.append((title,text)))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    root=tk.Tk();root.geometry('1400x900+0+0')
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app;menu=app.project_file_menu
        def load(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path));menu.invoke(0);root.update()
            assert host.project_controller.project_path==str(path) and not errors,errors
        def save(name):
            p=tmp_path/(name+'.p6fold');monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(p));menu.invoke(2);root.update()
            assert p.is_file() and not errors,errors
            return p,read_project(p)['snapshot']
        def export(name,selected):
            folder=tmp_path/name;folder.mkdir()
            for role in ('z','head','tail','door','base_plate','ib','ib_door'):
                getattr(host,f'export_{role}_var').set(role in selected)
            monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(folder));export_selected_dxf(host);root.update()
            assert not errors,errors
            files=tuple(folder.glob('*.dxf'));assert len(files)==len(selected),files
            for f in files:layers(f)
            return files
        load(target_input);target_path,target=save('target');load(target_path)
        before,=export('before',(target_key,));otherkeys=tuple(k for k in ('head','tail','door','base_plate') if k!=target_key)
        other_before=export('other-before',otherkeys)
        protected={f:fp(f) for f in (target_path,before,*other_before)}
        app.activate_part(target_key);root.update();modal=host.open_part_hole_editor(target_key);root.update()
        cb=modal._manual_marking_place;state=dict(zip(cb.__code__.co_freevars,(c.cell_contents for c in cb.__closure__)))['s']
        opened=state.manual_marking_draft;assert opened.output_capability=='verified_normal' and state.manual_mark_copy_button.winfo_ismapped()
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        target_live=current_workspace_marking_source(app)
        target_geometry=api.resolve_saved_ordinary_copy_geometry(target_live,target_key)
        source_snapshot=read_project(src)['snapshot'];source_sha=fp(src)[0];target_sha=fp(target_path)[0]
        candidates=api.list_saved_box_body_piece_marking_copy_parts(
            source_snapshot=source_snapshot,source_project_path=src,source_project_sha256=source_sha,
            target_part_key=target_key,target_snapshot=target,target_project_path=target_path,
            target_project_sha256=target_sha,target_live_snapshot=target_live,
            target_live_geometry=target_geometry,target_opened_receipt=opened,
        )
        assert piece in candidates
        for stale in (None,replace(opened,part_key='head'),replace(opened,source_sha256='0'*64)):
            assert api.list_saved_box_body_piece_marking_copy_parts(
                source_snapshot=source_snapshot,source_project_path=src,source_project_sha256=source_sha,
                target_part_key=target_key,target_snapshot=target,target_project_path=target_path,
                target_project_sha256=target_sha,target_live_snapshot=target_live,
                target_live_geometry=target_geometry,target_opened_receipt=stale,
            )==()
        def pick_string(title,prompt,**kw):
            prompts.append((title,prompt))
            return label
        def pick_integer(title,prompt,**kw):
            prompts.append((title,prompt))
            matching=[line for line in prompt.splitlines() if label in line]
            if matching:
                return int(matching[0].split('.')[0].strip())
            return 1
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(src))
        monkeypatch.setattr(simpledialog,'askstring',pick_string)
        monkeypatch.setattr(simpledialog,'askinteger',pick_integer)
        state.manual_mark_copy_button.invoke();root.update()
        assert any(label in prompt for title,prompt in prompts), ('actual source chooser missing '+label,prompts)
        assert prompts and '點選目標' in state.manual_mark_status.cget('text'),(prompts,state.manual_mark_status.cget('text'),errors)
        point=opened.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(point.x,point.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y));root.update()
        copied,=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert api.is_manual_straight_mark(copied)
        src.write_bytes(raw+b'\n');_actual_editor_confirm(modal);root.update()
        assert modal.winfo_exists() and errors,errors
        assert all(fp(f)==v for f,v in protected.items())
        errors.clear();src.write_bytes(raw);_actual_editor_confirm(modal);root.update()
        assert not modal.winfo_exists() and not errors,errors
        new_path,new=save('copied');load(new_path)
        real_owner=api.resolve_workspace_physical_root_owner(new,target_key)
        assert real_owner and api.read_workspace_marking_owner_record(new,real_owner)['features']==(copied,)
        after,=export('after',(target_key,));other_after=export('other-after',otherkeys)
        a,n=layers(before);b,m=layers(after)
        assert a==b and m==n+1
        assert Counter(repr(layers(f)) for f in other_before)==Counter(repr(layers(f)) for f in other_after)
        assert fp(SOURCE)==original and src.read_bytes()==raw and all(fp(f)==v for f,v in protected.items())
        print(piece,target_key,'actual source picker, placement stale refusal, confirm/reload, eight true DXFs',flush=True)
    finally:root.destroy()
