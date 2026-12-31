"""Upper top-frame marking on real Primary stock and existing writers."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_top_frame_owner import KEY, receipt, bay, edit as replace_door
from tests.test_issue3414_saved_c_divider_marking import actual_sources, _raw, _bytes
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm


def test_top_frame_shared_modal(actual_sources):
    s, _, g = actual_sources[0]
    opened = api.open_selected_ordinary_marking_modal_source(s, g, KEY)
    assert opened.owner_id == receipt(s).owner_id
    assert opened.output_capability == 'verified_normal' and opened.marking_only
    assert not api.open_workspace_owner_marking_draft(s, opened).saved_marks


def _check(path, marks):
    doc = ezdxf.readfile(path)
    assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    expected = {'CUTTING': 3, 'BEND': 2}
    if marks:
        expected['MARKING'] = marks
    assert Counter(e.dxf.layer for e in doc.modelspace()) == expected


def _persist(s, g, path):
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    r = api.open_selected_ordinary_marking_modal_source(s, g, KEY)
    d = api.open_workspace_owner_marking_draft(s, r)
    p = r.context.render_data.material.representative_point()
    mark = api.create_physical_sheet_mark(r, (), tool='line', midpoint=Vec2(p.x,p.y), length=5, angle_deg=0)
    u = api.prepare_workspace_owner_marking_commit(s,d,r,(mark,))
    marked = deepcopy(s)
    marked[api.ROOT_MARKING_STORE_KEY] = apply_workspace_owner_marking_commit(s,u,r)
    write_project(path, {'schema':PROJECT_SCHEMA,'snapshot':marked})
    return read_project(path)['snapshot'],r,d,u,mark


def test_top_frame_owner_ledger_selected_export_and_late_drift(actual_sources,tmp_path):
    (s,_,g),(other,_,other_g)=actual_sources
    marked,r,d,u,mark=_persist(s,g,tmp_path/'marked.p6fold')
    assert api.open_workspace_owner_marking_draft(marked,r).saved_marks==(mark,)
    assert api.project_operator_detached_root_marking_count(marked)==0
    assert api.require_existing_normal_owner_marking_route(marked,{'door':True},ordinary=True)==(KEY,)
    assert api.require_existing_normal_owner_marking_route(marked,{'box_body':True},ordinary=True)==()
    with pytest.raises(ValueError,match='ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED'):
        api.require_existing_normal_owner_marking_route(marked,{'door':True},ordinary=False)
    flags={'door':True}
    before=api.save_selected_resolved_manufacturing_dxf(s,g,flags,tmp_path/'plain')
    folder=tmp_path/'ink'
    after=api.save_selected_resolved_manufacturing_dxf(marked,g,flags,folder,read_current_owner_source=lambda:(marked,g))
    assert set(before)==set(after) and KEY in after
    _check(before[KEY],0);_check(after[KEY],1)
    for key in before:
        assert _raw(before[key],{'CUTTING','BEND','BLIND_HOLE'})==_raw(after[key],{'CUTTING','BEND','BLIND_HOLE'})
        old_ink=_raw(before[key],{'MARKING'});new_ink=_raw(after[key],{'MARKING'})
        assert new_ink[:len(old_ink)]==old_ink and len(new_ink)==len(old_ink)+(key==KEY)
    single=tmp_path/'upper.dxf'
    api.save_confirmed_workspace_owner_marking_dxf(KEY,single,read_current=lambda:(marked,g))
    _check(single,1)
    assert _raw(single,{'CUTTING','BEND','MARKING'})==_raw(after[KEY],{'CUTTING','BEND','MARKING'})
    old=_bytes(folder);changed=False
    def drift():
        nonlocal changed
        if any(folder.glob('.whd-dxf-stage-*/*.dxf')):
            changed=True
            return marked,other_g
        return marked,g
    with pytest.raises(ValueError,match='TOP_FRAME_SAVED_SOURCE_MISMATCH'):
        api.save_selected_resolved_manufacturing_dxf(marked,g,flags,folder,read_current_owner_source=drift)
    assert changed and _bytes(folder)==old and not tuple(folder.glob('.whd-dxf-stage-*'))
    original=deepcopy(bay(marked)['door_state'])
    replacement=replace_door(replace_door(marked,{**original,'inner_doors':[]}),original)
    assert receipt(replacement).owner_id!=r.owner_id
    assert api.project_operator_detached_root_marking_count(replacement)==1
    new=api.open_selected_ordinary_marking_modal_source(replacement,g,KEY)
    assert new.source_sha256==r.source_sha256 and new.owner_id!=r.owner_id
    with pytest.raises(ValueError,match='ROOT_MARKING_OWNER_STALE'):
        api.open_workspace_owner_marking_draft(replacement,r)
    with pytest.raises(ValueError,match='ROOT_MARKING_OWNER_STALE'):
        api.prepare_workspace_owner_marking_commit(replacement,d,new,(mark,))
    assert not api.open_workspace_owner_marking_draft(replacement,new).saved_marks
    multi=deepcopy(marked)
    multi['receiving_layout']=api.resize_receiving_operator_topology_with_removed_ids(multi['receiving_layout'],set_index=0,bay_count=2)[0]
    assert receipt(multi,1).owner_id!=r.owner_id
    with pytest.raises(ValueError,match='ROOT_MARKING_OWNER_STALE'):
        api.open_workspace_owner_marking_draft(multi,r)
    with pytest.raises(ValueError,match='TOP_FRAME_MARKING_SCOPE_UNSUPPORTED'):
        api.save_selected_resolved_manufacturing_dxf(multi,g,flags,folder,read_current_owner_source=lambda:(multi,g))
    assert _bytes(folder)==old
    assert api.require_existing_normal_owner_marking_route(multi,{'tail':True},ordinary=True)==()
    print('selected',len(after),'rows; top frame 3/2/0 -> 3/2/1; single writer parity; W900 stage and multi-Bay rejected',old)


def _dialogs(monkeypatch):
    errors=[]
    for name in ('showinfo','showwarning'):
        monkeypatch.setattr(messagebox,name,lambda *a,**k:None)
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**k:True)
    return errors


def _button(window,text):
    def descendants(w):
        for child in w.winfo_children():
            yield child
            yield from descendants(child)
    return next(w for w in descendants(window) if isinstance(w,tk.Button) and w.cget('text')==text)


def test_top_frame_native_main_mark_cancel_save_open_and_dxf(actual_sources,tmp_path,monkeypatch,caplog):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    errors=_dialogs(monkeypatch)
    path=write_project(tmp_path/'input.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':actual_sources[0][0]})
    root=tk.Tk();root.geometry('1400x900+0+0')
    try:
        host=Phase6PrimaryApplication(root)
        def load(p):
            host.load_phase6_project(p,open_designer=True);root.update();assert not errors,errors
        def save(name):
            target=tmp_path/(name+'.p6fold')
            monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(target))
            assert host.save_phase6_project_as() and target.is_file()
            return target,read_project(target)['snapshot']
        def current():
            app=host.fold_designer_app
            return current_workspace_marking_source(app,host=host),app._phase6_resolve_manufacturing_geometry()
        def marking():
            host.open_part_hole_editor(KEY);root.update()
            assert not errors,errors
            old=host.last_unified_hole_editor
            assert old.winfo_exists() and not errors,errors
            assert not hasattr(old, '_manual_marking_place')
            _button(old, '打標').invoke();root.update()
            w=host.last_unified_hole_editor
            assert not errors,errors
            assert not old.winfo_exists() and w.winfo_exists() and w is not old
            place=w._manual_marking_place
            state=dict(zip(place.__code__.co_freevars,(c.cell_contents for c in place.__closure__)))['s']
            assert state.manual_marking_draft.part_key==KEY
            assert hasattr(w,'_manual_group_copy_from_saved') and state.manual_mark_copy_button.winfo_ismapped()
            return w,state
        def draw(w,state):
            p=state.manual_marking_draft.context.render_data.material.representative_point()
            state.manual_mark_length.set('5');state.manual_mark_angle.set('0')
            w._manual_marking_controls[0].invoke()
            x,y=state.canvas_view.transform.world_to_canvas(Vec2(p.x,p.y))
            host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y))
            root.update()
            marks=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
            assert len(marks)==1
            return marks
        load(path);s,g=current()
        before=api.save_selected_resolved_manufacturing_dxf(s,g,{'door':True},tmp_path/'plain')
        initial=host.fold_designer_app.designer_workspace.snapshot();original_bytes=path.read_bytes()
        w,state=marking();draw(w,state);_button(w,'取消全部').invoke();root.update()
        assert not w.winfo_exists() and not errors,errors
        assert host.fold_designer_app.designer_workspace.snapshot()==initial and path.read_bytes()==original_bytes
        w,state=marking();marks=draw(w,state);opened=state.manual_marking_draft
        _actual_editor_confirm(w);root.update();assert not errors,errors;assert not w.winfo_exists()
        marked_path,saved=save('marked')
        assert api.read_workspace_marking_owner_record(saved,opened.owner_id)['features']==marks
        load(marked_path)
        w,state=marking();assert state.manual_marking_draft.owner_id==opened.owner_id
        assert tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))==marks
        _button(w,'取消全部').invoke();root.update();assert not errors,errors
        single=tmp_path/'upper.dxf'
        api.save_confirmed_workspace_owner_marking_dxf(KEY,single,read_current=current)
        _check(single,1);assert _raw(single,{'CUTTING','BEND'})==_raw(before[KEY],{'CUTTING','BEND'})
        for name in ('export_z_var','export_head_var','export_tail_var','export_door_var','export_base_plate_var','export_ib_var','export_ib_door_var'):
            getattr(host,name).set(name=='export_door_var')
        folder=tmp_path/'button';folder.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(folder))
        from fold_designer_bridge import _phase6_composition
        _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d();assert not errors,errors
        dxfs=tuple(folder.glob('*.dxf'));print('native button files',[p.name for p in dxfs],flush=True)
        top_file=next(p for p in dxfs if 'inner_door_upper_top_frame' in p.name)
        _check(top_file,1);assert _raw(top_file,{'CUTTING','BEND','MARKING'})==_raw(single,{'CUTTING','BEND','MARKING'})
        from pathlib import Path
        by_name = {p.name: p for p in dxfs}
        assert set(by_name) == {Path(p).name for p in before.values()}
        for key, path in before.items():
            layers = {'CUTTING', 'BEND', 'BLIND_HOLE'} if key == KEY else {'CUTTING', 'BEND', 'BLIND_HOLE', 'MARKING'}
            assert _raw(path, layers) == _raw(by_name[Path(path).name], layers), key
        old=_bytes(folder)
        # Primary has no legacy 2D checkbox widgets. Use its same accepted
        # presence and Main commit callbacks before any idle processing.
        from gui_modules.application.door_layout_host_adapter import _commit_main_door_grid_edit
        def replace_now():
            assert host._set_receiving_inner_door_enabled('0:0',False) is False
            _commit_main_door_grid_edit(host)
            assert host._set_receiving_inner_door_enabled('0:0',True) is True
            _commit_main_door_grid_edit(host)
        # Inject real Main replacement AFTER all staged files actually moved.
        # The existing public export transaction must roll back those moves.
        import os
        from pathlib import Path
        original_replace=os.replace; moved=[]
        def late_replace(src,dst,*args,**kwargs):
            result=original_replace(src,dst,*args,**kwargs)
            if Path(dst).parent==folder and Path(src).parent.name.startswith('.whd-export-stage-'):
                moved.append(Path(dst).name)
                if len(moved)==len(dxfs):
                    replace_now()
            return result
        with monkeypatch.context() as m:
            m.setattr(os,'replace',late_replace)
            _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
        assert len(moved)==len(dxfs) and errors,errors
        assert any('STALE' in str(row) or 'CHANGED' in str(row) or '變更' in str(row) for row in errors),errors
        assert _bytes(folder)==old and not tuple(folder.glob('.whd-export-*'))
        print('native late Main replacement after all destination moves; rollback',len(moved),errors)
        errors.clear();load(marked_path)
        w,state=marking();replace_now()
        caplog.clear()
        _actual_editor_confirm(w)
        assert errors and '已變更' in str(errors) and '重新選擇' in str(errors), errors
        assert 'ROOT_MARKING_' not in str(errors)
        assert 'ROOT_MARKING_OWNER_STALE' in caplog.text or 'ROOT_MARKING_SELECTION_STALE' in caplog.text
        assert w.winfo_exists() and _bytes(folder)==old
        errors.clear();_button(w,'取消全部').invoke();root.update()
        new_path,new=save('new_owner')
        assert receipt(new).owner_id!=opened.owner_id
        assert api.read_workspace_marking_owner_record(new,opened.owner_id)['features']==marks
        load(new_path)
        w,state=marking();assert not tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert state.manual_marking_draft.owner_id!=opened.owner_id
        _button(w,'取消全部').invoke();root.update();assert _bytes(folder)==old
        print('native cancel, confirmed line, Main Save/Open, normal single and button DXF, rapid replacement rejects stale draft; old SHA/mtime',old)
    finally:
        root.destroy()



def test_top_frame_factory_holes_and_unproved_sources(actual_sources, tmp_path):
    from dataclasses import replace
    from ae_engine.manufacturing_scene_access import owner_render_data, replace_owner_render_data
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_drawing import DrawingScene
    source, _, geometry = actual_sources[0]
    render = owner_render_data(geometry, KEY)
    assert Counter(p.layer for p in render.scene.primitives) == {'CUTTING': 3, 'BEND': 2}
    opened = api.open_selected_ordinary_marking_modal_source(source, geometry, KEY)
    assert opened.owner_id == receipt(source).owner_id
    # Remove one actual factory hole: even an otherwise plausible stock render
    # cannot be used to grant an owner receipt or replace the official drawing.
    cuts = [p for p in render.scene.primitives if p.layer == 'CUTTING']
    stripped = replace(render, scene=DrawingScene([p for p in render.scene.primitives if p is not cuts[-1]]))
    with pytest.raises(ValueError):
        api.open_selected_ordinary_marking_modal_source(source, replace_owner_render_data(geometry, KEY, stripped), KEY)
    feature = CircleFeature(5., FeatureAnchor.PANEL_CENTER, Vec2(0, 0))
    holed = deepcopy(source)
    holed['part_features'][KEY] = [feature]
    with pytest.raises(ValueError, match='TOP_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED'):
        api.open_selected_ordinary_marking_modal_source(holed, geometry, KEY)
    nfb = deepcopy(source)
    nfb['nfb_config_submitted'] = True
    with pytest.raises(ValueError, match='TOP_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED'):
        api.open_selected_ordinary_marking_modal_source(nfb, geometry, KEY)
    legacy = deepcopy(source)
    bay(legacy).pop('upper_inner_top_frame_occupancy')
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_DURABLE_OWNER_REQUIRED'):
        api.open_selected_ordinary_marking_modal_source(legacy, geometry, KEY)
    for key in ('inner_door:lower:left_frame', 'inner_door:lower:right_frame'):
        with pytest.raises(ValueError, match='PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED'):
            api.open_selected_ordinary_marking_modal_source(source, geometry, key)
    resized = deepcopy(source)
    resized['receiving_layout'] = api.update_receiving_bay(
        source['receiving_layout'], set_index=0, bay_index=0, width=900.)
    assert receipt(resized) == receipt(source)
    with pytest.raises(ValueError, match='ROOT_MARKING_SOURCE_STALE'):
        api.require_current_saved_upper_top_frame_occupant(source, resized, expected_owner=opened.owner_id)
    print('factory CUTTING preserved; removed factory hole, unproved additional feature/NFB, legacy and unsupported lower frames rejected; same-owner Bay resize rejected before Designer sync')


@pytest.mark.parametrize("donor_part, donor_label, shape", [("door", "門板", "line"), ("base_plate", "底板", "group"), pytest.param("head", "封頭", "line", marks=pytest.mark.requires_tk_display), pytest.param("box_body:left_side", "箱身左側片", "line", marks=pytest.mark.requires_tk_display), pytest.param("custom:1", "自訂板件：加強板", "line", marks=pytest.mark.requires_tk_display), pytest.param("saved-top", "上層內門上框", "line", marks=pytest.mark.requires_tk_display)])
def test_native_ordinary_to_top_frame_copy(tmp_path, monkeypatch, donor_part, donor_label, shape, caplog):
    """Existing saved-copy editor, explicit destination and real selected DXFs."""
    from hashlib import sha256
    from tkinter import simpledialog
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from gui_modules.application.door_layout_host_adapter import _commit_main_door_grid_edit

    key = KEY
    errors = _dialogs(monkeypatch)
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        def save(name):
            path = tmp_path / (name + '.p6fold')
            monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path, read_project(path)['snapshot']

        def current():
            app = host.fold_designer_app
            return current_workspace_marking_source(app, host=host), app._phase6_resolve_manufacturing_geometry()

        def editor(part):
            host.fold_designer_app.activate_part(part)
            root.update()
            host.open_part_hole_editor(part)
            root.update()
            window = host.last_unified_hole_editor
            if part == KEY:
                _button(window, '打標').invoke()
                root.update()
                window = host.last_unified_hole_editor
            cb = window._manual_marking_place
            state = dict(zip(cb.__code__.co_freevars, (c.cell_contents for c in cb.__closure__)))['s']
            assert state.manual_marking_draft.output_capability == 'verified_normal'
            return window, state

        def click(state, dy=0):
            point = state.manual_marking_draft.context.render_data.material.representative_point()
            x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x + dy, point.y))
            host.last_hole_editor_canvas.event_generate('<Button-1>', x=round(x), y=round(y))
            root.update()

        if donor_part in ("custom:1", "saved-top"):
            from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor
            source,mark=make_saved_receipted_copy_donor(tmp_path,"custom" if donor_part=="custom:1" else "top")
            donor=source["source_project_path"]
            ds=source["source_snapshot"]
        elif donor_part.startswith("box_body:"):
            donor=tmp_path/"donor.p6fold"
            donor.write_bytes((Path(__file__).parent/"fixtures"/"issue3414_saved_box_body_piece_marking_donor.p6fold").read_bytes())
            ds=read_project(donor)["snapshot"]
            geometry=api.resolve_saved_ordinary_copy_geometry(ds,donor_part)
            normalized={**ds,"box_body_structure":ds["workspace"]["box_body_structure"]}
            draft,_=api.open_box_body_piece_marking_modal_source(normalized,geometry,donor_part)
            mark,=draft.saved_marks
        else:
            donor_input = tmp_path / 'donor-input.p6fold'
            donor_input.write_bytes((Path(__file__).parent / 'fixtures/vault_overlay_w400_t2_fw25.p6fold').read_bytes())
            load(donor_input)
            save('ordinary')
            window, state = editor(donor_part)
            state.manual_mark_angle.set('0')
            if shape == 'line':
                state.manual_mark_length.set('5')
                window._manual_marking_controls[0].invoke()
            else:
                state.manual_group_arm_x.set('5')
                state.manual_group_arm_y.set('4')
                state.manual_group_tools['l'].invoke()
            click(state)
            mark, = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
            _actual_editor_confirm(window)
            root.update()
            assert not errors and not window.winfo_exists(), errors
            donor, ds = save('donor')
        donor_bytes = donor.read_bytes()
        initial = write_project(tmp_path / 'receiving.p6fold', {
            'schema': PROJECT_SCHEMA, 'snapshot': api.fresh_receiving_mode(
                'set_bay', {'w': 800, 'h': 1600, 'd': 350}, thickness=2),
        })
        load(initial)
        target, ts = save('target')
        load(target)
        target_bytes = target.read_bytes()
        s, g = current()
        before = api.save_selected_resolved_manufacturing_dxf(
            s, g, {'door': True}, tmp_path / 'before', read_current_owner_source=current,
        )
        _check(before[key], 0)
        old = _bytes(tmp_path / 'before')
        window, state = editor(key)
        opened = state.manual_marking_draft
        assert state.manual_mark_copy_button.winfo_ismapped(), 'verified top frame copy control hidden'
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(donor))
        def source_label(title,prompt,**kw):
            if donor_part=="saved-top":
                assert donor_label in prompt
            return donor_label
        monkeypatch.setattr(simpledialog, 'askstring', source_label)
        if donor_part.startswith("box_body:") or donor_part=="custom:1":
            def choose_piece(title,prompt,**kw):
                row=next(line for line in prompt.splitlines() if donor_label in line)
                return int(row.split(".",1)[0])
            monkeypatch.setattr(simpledialog,"askinteger",choose_piece)

        def place(state, dy=0):
            state.manual_mark_copy_button.invoke()
            root.update()
            status = state.manual_mark_status.cget('text')
            assert '點選目標' in status, status
            click(state, dy)

        place(state)
        copied, = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert copied != mark
        if shape == 'line':
            assert (copied.points[1].x - copied.points[0].x, copied.points[1].y - copied.points[0].y) == pytest.approx(
                (mark.points[1].x - mark.points[0].x, mark.points[1].y - mark.points[0].y))
        else:
            assert api.is_manual_group(copied)
            original_params, copied_params = api.group_parameters(mark), api.group_parameters(copied)
            assert original_params.pop('group_id') != copied_params.pop('group_id')
            assert original_params == copied_params
            assert mark.layered_profiles == copied.layered_profiles
        donor.write_bytes(donor_bytes + b'\n')
        _actual_editor_confirm(window)
        root.update()
        assert window.winfo_exists() and ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors, errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert target.read_bytes() == target_bytes and _bytes(tmp_path / 'before') == old
        print('late donor change rejected; old DXFs unchanged', errors, flush=True)
        errors.clear()
        donor.write_bytes(donor_bytes)
        _actual_editor_confirm(window)
        root.update()
        assert not errors and not window.winfo_exists(), errors
        final, fs = save('final')
        load(final)
        assert api.resolve_saved_upper_top_frame_marking_owner(fs, key) == opened.owner_id
        assert api.read_workspace_marking_owner_record(fs, opened.owner_id)['features'] == (copied,)
        s, g = current()
        after = api.save_selected_resolved_manufacturing_dxf(
            s, g, {'door': True}, tmp_path / 'after', read_current_owner_source=current,
        )
        _check(after[key], 1 if shape == 'line' else len(copied.layered_profiles))
        assert set(before) == set(after)
        for part in before:
            assert _raw(before[part], {'CUTTING', 'BEND', 'BLIND_HOLE'}) == _raw(after[part], {'CUTTING', 'BEND', 'BLIND_HOLE'})
            if part != key:
                assert _raw(before[part], {'MARKING'}) == _raw(after[part], {'MARKING'})
        ink = _raw(after[key], {'MARKING'})
        actual = sorted(tuple(sorted(tuple(row[:2]) for row in entity[2])) for entity in ink)
        assert all(entity[0] == 'LWPOLYLINE' and len(entity[2]) == 2 for entity in ink)
        expected = ([tuple(sorted((p.x, p.y) for p in copied.points))] if shape == 'line' else
                    sorted(tuple(sorted((copied.offset.x + p.x, copied.offset.y + p.y) for p in points))
                           for layer, points, closed in copied.layered_profiles))
        assert len(actual) == len(expected) == (1 if shape == 'line' else 2)
        for actual_segment, expected_segment in zip(actual, expected):
            assert len(actual_segment) == len(expected_segment) == 2
            for a, b in zip(actual_segment, expected_segment):
                assert a == pytest.approx(b)
        assert _bytes(tmp_path / 'before') == old and donor.read_bytes() == donor_bytes
        print('selected DXF', key, actual, 'all other stock and ink unchanged', flush=True)

        # Stage another copy, then retire just the destination occupant in Main.
        final_bytes = final.read_bytes()
        after_files = _bytes(tmp_path / 'after')
        window, state = editor(key)
        place(state, dy=15)
        assert len(tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))) == 2
        original = deepcopy(host.receiving_inner_doors)
        removed = deepcopy(original)
        removed[0]['included_frame_sides'].remove('top')
        for rows in (removed, original):
            host.receiving_inner_doors = rows
            _commit_main_door_grid_edit(host)
            host._derived_cache_owner.invalidate('geometry')
            host._phase6_update_scheduler.mark_dirty('inner_door')
        _actual_editor_confirm(window)
        root.update()
        expected = {
            "ROOT_MARKING_OWNER_STALE": "實體板件身分已變更。請重新選擇板件並開啟繪圖區。",
            "ROOT_MARKING_SELECTION_STALE": "選取的板件已變更。請重新選擇板件並開啟繪圖區。",
        }
        assert any(("跨板打標無法確認", message) in errors
                   and f"manual marking copy rejected: {code}" in caplog.text
                   for code, message in expected.items()), errors
        assert not any(code in str(errors) for code in expected), errors
        assert window.winfo_exists()
        assert final.read_bytes() == final_bytes and _bytes(tmp_path / 'after') == after_files
        print('native pending copy rejected after same-shape retirement', errors, flush=True)
        errors.clear()
        if window.winfo_exists():
            _button(window, '取消全部').invoke()
        host._phase6_update_scheduler.flush_now()
        root.update()
        rebound, rs = save('replacement')
        load(rebound)
        s, g = current()
        fresh = api.open_selected_ordinary_marking_modal_source(s, g, key)
        assert fresh.owner_id != opened.owner_id and fresh.source_sha256 == opened.source_sha256
        assert api.resolve_saved_upper_side_frame_occupant(rs, 'inner_door:upper:left_frame') == api.resolve_saved_upper_side_frame_occupant(fs, 'inner_door:upper:left_frame')
        assert api.resolve_saved_upper_side_frame_occupant(rs, 'inner_door:upper:right_frame') == api.resolve_saved_upper_side_frame_occupant(fs, 'inner_door:upper:right_frame')
        assert not api.open_workspace_owner_marking_draft(s, fresh).saved_marks
        source = dict(source_snapshot=ds, source_project_path=donor,
                      source_project_sha256=sha256(donor_bytes).hexdigest(), source_part_key=KEY if donor_part == 'saved-top' else donor_part,
                      resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
        if donor_part == 'saved-top':
            owner, = api.list_saved_upper_top_frame_marking_copy_owners(
                source_snapshot=ds, source_project_path=donor, source_project_sha256=source['source_project_sha256'])
            source['source_owner_receipt'] = owner
        choice = api.list_saved_endcap_marking_copy_candidates(source)[0][0]
        binding = dict(target_snapshot=rs, target_project_path=rebound,
                       target_project_sha256=sha256(rebound.read_bytes()).hexdigest(), target_part_key=key,
                       target_live_snapshot=s, target_live_geometry=g,
                       resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
        with pytest.raises(ValueError, match='MANUAL_COPY_TARGET_EDITOR_SESSION_STALE'):
            api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                                               target={**binding, 'target_opened_receipt': opened})
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                                           target={**binding, 'target_opened_receipt': fresh})
        # A receipt for the top frame cannot authorize a side frame, another donor kind,
        # a versioned donor, or unverified destination stock.
        for bad_source in ({**source, 'source_part_key': 'tail' if donor_part == 'head' else 'head'},
                           {**source, 'source_part_key': 'custom:17'},
                           {**source, 'source_part_key': 'inner_door:lower:left_frame' if donor_part == 'saved-top' else KEY},
                           {**source, 'source_version_id': 'other'}):
            with pytest.raises(ValueError):
                api.verify_saved_endcap_marking_copy(source_group_id=choice, source=bad_source,
                                                     target={**binding, 'target_opened_receipt': fresh})
        # Derived donors first reject this mismatched target classification;
        # ordinary donors reach the editor receipt check. Both must fail closed.
        wrong_target_code = {
            'custom:1': 'MANUAL_COPY_CUSTOM_ORDINARY_TARGET_REQUIRED',
            'saved-top': 'MANUAL_COPY_TOP_FRAME_ORDINARY_DOOR_TARGET_REQUIRED',
        }.get(donor_part, 'MANUAL_COPY_TARGET_EDITOR_SESSION_STALE')
        with pytest.raises(ValueError, match=wrong_target_code):
            api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                                               target={**binding, 'target_part_key': 'inner_door:upper:left_frame', 'target_opened_receipt': fresh})
        multi = deepcopy(s)
        multi['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(
            multi['receiving_layout'], set_index=0, bay_count=2)[0]
        for invalid in (multi, {**s, 'active_mode': 'quantity'}, {**s, 'nfb_config_submitted': True}):
            with pytest.raises(ValueError):
                api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                    target={**binding, 'target_live_snapshot': invalid, 'target_opened_receipt': fresh})
        assert final.read_bytes() == final_bytes and _bytes(tmp_path / 'before') == old
        assert _bytes(tmp_path / 'after') == after_files and donor.read_bytes() == donor_bytes
        print('same stock, distinct owner; stale opened receipt rejected', opened.owner_id, fresh.owner_id, flush=True)
    finally:
        root.destroy()


@pytest.mark.parametrize("shape", ["line", "group"])
def test_native_saved_top_frame_copy_to_ordinary_door(
    actual_sources, tmp_path, monkeypatch, shape,
):
    from tkinter import simpledialog
    from ae_engine.receiving_upper_inner_top_frame_owner import resolve_saved_upper_top_frame_stock
    from tests.test_issue3414_upper_side_frame_copy_source import _main_export, _target_binding
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    errors = _dialogs(monkeypatch)
    baseline = actual_sources[0][0]
    donor_input = write_project(
        tmp_path / "donor-input.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": baseline},
    )
    target_input = tmp_path / "target-input.p6fold"
    target_input.write_bytes((Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        def save(name):
            path = tmp_path / f"{name}.p6fold"
            monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path, read_project(path)["snapshot"]

        def open_marking_editor(key):
            if key == "door":
                host.fold_designer_app.activate_part(key)
                root.update()
            editor = host.open_part_hole_editor(key)
            root.update()
            if key != "door":
                _button(editor, "打標").invoke()
                root.update()
                editor = host.last_unified_hole_editor
            callback = editor._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars,
                             (cell.cell_contents for cell in callback.__closure__)))['s']
            return editor, state

        load(donor_input)
        editor, state = open_marking_editor(KEY)
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped()
        point = state.manual_marking_draft.context.render_data.material.representative_point()
        state.manual_mark_angle.set("0")
        if shape == "line":
            state.manual_mark_length.set("5")
            editor._manual_marking_controls[0].invoke()
        else:
            state.manual_group_arm_x.set("5")
            state.manual_group_arm_y.set("4")
            state.manual_group_tools["l"].invoke()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        donor_marks = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        assert len(donor_marks) == 1
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors
        donor_path, donor_snapshot = save("donor-marked")
        donor_original = donor_path.read_bytes()
        donor_snapshot = read_project(donor_path)["snapshot"]
        donor_key = KEY
        donor_receipt = receipt(donor_snapshot)
        donor_geometry = api.selected_normal_marking_inventory(
            donor_key,
            resolve_saved_upper_top_frame_stock(
                donor_snapshot, donor_key, expected_owner=donor_receipt,
            ),
        )
        donor_opened = api.open_selected_ordinary_marking_modal_source(
            donor_snapshot, donor_geometry, donor_key,
        )
        assert api.open_workspace_owner_marking_draft(donor_snapshot, donor_opened).saved_marks == donor_marks
        assert donor_opened.output_capability == "verified_normal"
        assert donor_opened.owner_id == donor_receipt.owner_id
        load(donor_path)
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        def current():
            app = host.fold_designer_app
            return current_workspace_marking_source(app, host=host), app._phase6_resolve_manufacturing_geometry()
        live, full = current()
        donor_dxfs = api.save_selected_resolved_manufacturing_dxf(live, full, {"door": True},
            tmp_path / "donor-dxf", read_current_owner_source=current)
        _check(donor_dxfs[KEY], 1 if shape == "line" else 2)
        donor_files = _bytes(tmp_path / "donor-dxf")
        print("Verified saved donor", donor_opened.owner_id, donor_opened.source_sha256, "selected DXF reopened", flush=True)
        source = dict(source_snapshot=donor_snapshot, source_project_path=donor_path,
                      source_project_sha256=sha256(donor_original).hexdigest(), source_part_key=KEY,
                      resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
        # The list comes from the owner ledger's authored marks; automatic Joint
        # marks in rendered stock are not copy candidates.

        load(target_input)
        target_path, target_snapshot = save("target")
        load(target_path)
        before = _main_export(host, root, monkeypatch, tmp_path / "before")
        assert before, "Main selected-DXF action produced no files"
        before_files = _bytes(tmp_path / "before")
        target_original = target_path.read_bytes()

        editor, state = open_marking_editor("door")
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped(), "ordinary target copy control hidden"
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(donor_path))
        monkeypatch.setattr(simpledialog, "askstring", lambda *a, **kw: "上層內門上框")
        state.manual_mark_copy_button.invoke()
        root.update()
        assert not errors, errors
        assert "點選目標" in state.manual_mark_status.cget("text"), state.manual_mark_status.cget("text")
        choices = api.list_saved_endcap_marking_copy_candidates(source)
        assert len(choices) == 1 and choices[0][1] == ("line" if shape == "line" else "l")
        target_point = state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(target_point.x, target_point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        copied, = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        assert copied != donor_marks[0]
        if shape == "line":
            assert api.is_manual_straight_mark(copied)
            a, b = copied.points
            c, d = donor_marks[0].points
            assert (b.x-a.x,b.y-a.y) == pytest.approx((d.x-c.x,d.y-c.y))
        else:
            assert api.is_manual_group(copied)
            a, b = api.group_parameters(copied), api.group_parameters(donor_marks[0])
            assert a.pop("group_id") != b.pop("group_id") and a == b
            assert copied.layered_profiles == donor_marks[0].layered_profiles

        donor_path.write_bytes(donor_original + b"\n")
        changed_donor = sha256(donor_path.read_bytes()).hexdigest()
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists()
        assert ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors, errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert sha256(donor_path.read_bytes()).hexdigest() == changed_donor
        assert target_path.read_bytes() == target_original
        assert _bytes(tmp_path / "before") == before_files
        assert _bytes(tmp_path / "donor-dxf") == donor_files
        errors.clear()

        donor_path.write_bytes(donor_original)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        copied_path, copied_snapshot = save("copied")
        load(copied_path)
        copied_snapshot = read_project(copied_path)["snapshot"]
        owner = api.resolve_workspace_physical_root_owner(copied_snapshot, "door")
        record = api.read_workspace_marking_owner_record(copied_snapshot, owner)
        assert record is not None and record["features"] == (copied,)

        after = _main_export(host, root, monkeypatch, tmp_path / "after")
        # The single selected physical door keeps its stock; an authored
        # mark can change the geometry-derived DXF filename.
        old_path, = before.values()
        new_path, = after.values()
        assert _bytes(tmp_path / "before") == before_files
        stock_layers = {"CUTTING", "BEND", "BLIND_HOLE"}
        for path in (old_path, new_path):
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
        assert _raw(old_path, stock_layers) == _raw(new_path, stock_layers)
        before_marks = _raw(old_path, {"MARKING"})
        after_marks = _raw(new_path, {"MARKING"})
        assert len(after_marks) == len(before_marks) + (1 if shape == "line" else 2)
        added = list(after_marks)
        for original in before_marks:
            added.remove(original)
        assert len(added) == (1 if shape == "line" else 2)
        assert all(row[0] == "LWPOLYLINE" and len(row[2]) == 2 for row in added)
        actual = sorted(tuple(sorted(tuple(p[:2]) for p in row[2])) for row in added)
        expected = ([tuple(sorted((p.x,p.y) for p in copied.points))] if shape == "line" else
                    sorted(tuple(sorted((copied.offset.x+p.x,copied.offset.y+p.y) for p in points))
                           for _, points, _ in copied.layered_profiles))
        assert len(actual) == len(expected)
        for seg, wanted in zip(actual, expected):
            for point, target_point in zip(seg, wanted):
                assert point == pytest.approx(target_point)
        changed_mark_rows = [(new_path.name, len(before_marks), len(after_marks))]
        assert donor_path.read_bytes() == donor_original
        assert _bytes(tmp_path / "donor-dxf") == donor_files
        print("Main saved top-frame donor -> ordinary door: late source drift refused without replacing old DXFs; restored source accepted; Save/Open/DXF parity", changed_mark_rows, flush=True)
        # Use the actual previously saved donor, and existing committed door-state
        # transition. Even re-authored identical ink on a new occupant cannot
        # revive the old selection token when the file is rebound.
        binding = _target_binding(target_snapshot, target_path)
        key = choices[0][0]
        assert api.select_saved_upper_top_frame_marking_copy_part(donor_snapshot) == KEY
        api.verify_saved_endcap_marking_copy(source_group_id=key, source=source, target=binding)
        # A base role paired with door geometry must still fail its physical owner gate.
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=key, source=source,
                target={**binding, "target_part_key": "base_plate"})
        for invalid in ({**binding, "target_part_key": "head"},
                        {**binding, "target_version_id": "other"}):
            with pytest.raises(ValueError, match="MANUAL_COPY_TOP_FRAME_ORDINARY_DOOR_TARGET_REQUIRED"):
                api.verify_saved_endcap_marking_copy(source_group_id=key, source=source, target=invalid)
        for invalid in ({**source, "source_part_key": "inner_door:upper:left_frame"},
                        {**source, "source_version_id": "other"}):
            with pytest.raises(ValueError):
                api.verify_saved_endcap_marking_copy(source_group_id=key, source=invalid, target=binding)
        original_door = deepcopy(bay(donor_snapshot)["door_state"])
        without_top = deepcopy(original_door)
        without_top["inner_doors"][0]["included_frame_sides"].remove("top")
        retired = replace_door(donor_snapshot, without_top)
        with pytest.raises(ValueError, match="MANUAL_COPY_TOP_FRAME_SOURCE_OWNER_UNRESOLVED"):
            api.select_saved_upper_top_frame_marking_copy_part(retired)
        replacement = replace_door(retired, original_door)
        new_owner = receipt(replacement)
        canonical = resolve_saved_upper_top_frame_stock(replacement, KEY, expected_owner=new_owner)
        new_geometry = api.selected_normal_marking_inventory(KEY, canonical)
        new_receipt = api.open_selected_ordinary_marking_modal_source(replacement, new_geometry, KEY)
        assert new_receipt.owner_id != donor_opened.owner_id
        assert new_receipt.source_sha256 == donor_opened.source_sha256
        new_draft = api.open_workspace_owner_marking_draft(replacement, new_receipt)
        assert not new_draft.saved_marks
        update = api.prepare_workspace_owner_marking_commit(replacement, new_draft, new_receipt, donor_marks)
        replacement[api.ROOT_MARKING_STORE_KEY] = apply_workspace_owner_marking_commit(replacement, update, new_receipt)
        write_project(donor_path, {"schema": PROJECT_SCHEMA, "snapshot": replacement})
        replacement = read_project(donor_path)["snapshot"]
        rebound = {**source, "source_snapshot": replacement,
                   "source_project_sha256": sha256(donor_path.read_bytes()).hexdigest()}
        new_choice, = api.list_saved_endcap_marking_copy_candidates(rebound)
        assert new_choice[0] != key and new_choice[1:] == choices[0][1:]
        with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS"):
            api.verify_saved_endcap_marking_copy(source_group_id=key, source=rebound, target=binding)
        api.verify_saved_endcap_marking_copy(source_group_id=new_choice[0], source=rebound, target=binding)
        multi = deepcopy(replacement)
        multi["receiving_layout"] = api.resize_receiving_operator_topology_with_removed_ids(
            multi["receiving_layout"], set_index=0, bay_count=2)[0]
        nfb = api.operator_seed_fresh_receiving_nfb_source(replacement)
        assert bay(nfb)["nfb_config_submitted"] is True
        assert receipt(nfb).owner_id == new_receipt.owner_id
        for invalid, reason in ((multi, "TOP_FRAME_MARKING_SCOPE_UNSUPPORTED"),
                                (nfb, "TOP_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED")):
            write_project(donor_path, {"schema": PROJECT_SCHEMA, "snapshot": invalid})
            invalid = read_project(donor_path)["snapshot"]
            if reason == "TOP_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED":
                assert bay(invalid)["nfb_config_submitted"] is True
            with pytest.raises(ValueError, match=reason):
                api.list_saved_endcap_marking_copy_candidates({**source, "source_snapshot": invalid,
                    "source_project_sha256": sha256(donor_path.read_bytes()).hexdigest()})
        if shape == "line":
            # A genuinely legal saved circular mark remains legal on its own
            # donor, but cannot be selected or forced through this copy lane.
            from ae_engine.operator_manual_marking_copy import _saved_copy_selection_key
            point = new_receipt.context.render_data.material.representative_point()
            circle = api.create_physical_sheet_mark(new_receipt, (), tool="circle",
                centre=Vec2(point.x, point.y), diameter=2)
            draft = api.open_workspace_owner_marking_draft(replacement, new_receipt)
            update = api.prepare_workspace_owner_marking_commit(replacement, draft, new_receipt, (circle,))
            circular = deepcopy(replacement)
            circular[api.ROOT_MARKING_STORE_KEY] = apply_workspace_owner_marking_commit(replacement, update, new_receipt)
            write_project(donor_path, {"schema": PROJECT_SCHEMA, "snapshot": circular})
            circular = read_project(donor_path)["snapshot"]
            assert api.open_workspace_owner_marking_draft(circular, new_receipt).saved_marks == (circle,)
            circle_dxf = tmp_path / "circle-donor.dxf"
            api.save_confirmed_workspace_owner_marking_dxf(KEY, circle_dxf,
                read_current=lambda: (circular, new_geometry))
            _check(circle_dxf, 1)
            digest = sha256(donor_path.read_bytes()).hexdigest()
            circle_source = {**source, "source_snapshot": circular, "source_project_sha256": digest}
            with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS"):
                api.list_saved_endcap_marking_copy_candidates(circle_source)
            forced = _saved_copy_selection_key(circle, str(donor_path.resolve()), new_receipt, digest)
            with pytest.raises(ValueError, match="MANUAL_COPY_TOP_FRAME_LINE_OR_GROUP_REQUIRED"):
                api.verify_saved_endcap_marking_copy(source_group_id=forced, source=circle_source, target=binding)
        donor_path.write_bytes(donor_original)
        assert _bytes(tmp_path / "before") == before_files and _bytes(tmp_path / "donor-dxf") == donor_files
        print("Replacement", donor_opened.owner_id, "->", new_receipt.owner_id,
              "wrong role/version/scope rejected; original DXF SHA and mtime unchanged", flush=True)
    finally:
        root.destroy()


@pytest.mark.parametrize("shape", ["line", "group"])
def test_native_saved_top_frame_copy_to_ordinary_base(
    actual_sources, tmp_path, monkeypatch, shape,
):
    from tkinter import simpledialog
    from ae_engine.receiving_upper_inner_top_frame_owner import resolve_saved_upper_top_frame_stock
    from tests.test_issue3414_upper_side_frame_copy_source import _main_export, _target_binding
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    errors = _dialogs(monkeypatch)
    baseline = actual_sources[0][0]
    donor_input = write_project(
        tmp_path / "donor-input.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": baseline},
    )
    target_input = tmp_path / "target-input.p6fold"
    target_input.write_bytes((Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        def save(name):
            path = tmp_path / f"{name}.p6fold"
            monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path, read_project(path)["snapshot"]

        def open_marking_editor(key):
            if key in ("door", "base_plate"):
                host.fold_designer_app.activate_part(key)
                root.update()
            editor = host.open_part_hole_editor(key)
            root.update()
            if key not in ("door", "base_plate"):
                _button(editor, "打標").invoke()
                root.update()
                editor = host.last_unified_hole_editor
            callback = editor._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars,
                             (cell.cell_contents for cell in callback.__closure__)))['s']
            return editor, state

        load(donor_input)
        editor, state = open_marking_editor(KEY)
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped()
        point = state.manual_marking_draft.context.render_data.material.representative_point()
        state.manual_mark_angle.set("0")
        if shape == "line":
            state.manual_mark_length.set("5")
            editor._manual_marking_controls[0].invoke()
        else:
            state.manual_group_arm_x.set("5")
            state.manual_group_arm_y.set("4")
            state.manual_group_tools["l"].invoke()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        donor_marks = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        assert len(donor_marks) == 1
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors
        donor_path, donor_snapshot = save("donor-marked")
        donor_original = donor_path.read_bytes()
        donor_snapshot = read_project(donor_path)["snapshot"]
        donor_key = KEY
        donor_receipt = receipt(donor_snapshot)
        donor_geometry = api.selected_normal_marking_inventory(
            donor_key,
            resolve_saved_upper_top_frame_stock(
                donor_snapshot, donor_key, expected_owner=donor_receipt,
            ),
        )
        donor_opened = api.open_selected_ordinary_marking_modal_source(
            donor_snapshot, donor_geometry, donor_key,
        )
        assert api.open_workspace_owner_marking_draft(donor_snapshot, donor_opened).saved_marks == donor_marks
        assert donor_opened.output_capability == "verified_normal"
        assert donor_opened.owner_id == donor_receipt.owner_id
        load(donor_path)
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        def current():
            app = host.fold_designer_app
            return current_workspace_marking_source(app, host=host), app._phase6_resolve_manufacturing_geometry()
        live, full = current()
        donor_dxfs = api.save_selected_resolved_manufacturing_dxf(live, full, {"door": True},
            tmp_path / "donor-dxf", read_current_owner_source=current)
        _check(donor_dxfs[KEY], 1 if shape == "line" else 2)
        donor_files = _bytes(tmp_path / "donor-dxf")
        print("Verified saved donor", donor_opened.owner_id, donor_opened.source_sha256, "selected DXF reopened", flush=True)
        source = dict(source_snapshot=donor_snapshot, source_project_path=donor_path,
                      source_project_sha256=sha256(donor_original).hexdigest(), source_part_key=KEY,
                      resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
        # The list comes from the owner ledger's authored marks; automatic Joint
        # marks in rendered stock are not copy candidates.

        load(target_input)
        target_path, target_snapshot = save("target")
        load(target_path)
        def export_base(folder):
            folder.mkdir()
            for name in ("export_z_var", "export_head_var", "export_tail_var", "export_door_var", "export_base_plate_var", "export_ib_var", "export_ib_door_var"):
                getattr(host, name).set(name == "export_base_plate_var")
            monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(folder))
            from fold_designer_bridge import _phase6_composition
            _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
            root.update()
            return tuple(folder.glob("*.dxf"))
        before_paths = export_base(tmp_path / "before-base")
        assert len(before_paths) == 1
        before_files = _bytes(tmp_path / "before-base")
        target_original = target_path.read_bytes()

        editor, state = open_marking_editor("base_plate")
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped(), "ordinary target copy control hidden"
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(donor_path))
        monkeypatch.setattr(simpledialog, "askstring", lambda *a, **kw: "上層內門上框")
        state.manual_mark_copy_button.invoke()
        root.update()
        assert not errors, errors
        assert "點選目標" in state.manual_mark_status.cget("text"), state.manual_mark_status.cget("text")
        choices = api.list_saved_endcap_marking_copy_candidates(source)
        assert len(choices) == 1
        # Remove and re-add the same physical role while the original copy is armed.
        old_owner = state.manual_marking_draft.owner_id
        old_seal = state.manual_marking_draft.source_sha256
        app = host.fold_designer_app
        assert app.remove_part("base_plate")
        app.add_part("base_plate")
        root.update()
        live_source = current_workspace_marking_source(app)
        new_owner = api.resolve_workspace_physical_root_owner(live_source, "base_plate")
        assert new_owner and new_owner != old_owner
        from phase6_manufacturing_adapter import build_scene_payload_for_app
        payload = build_scene_payload_for_app(app, "base_plate")
        replacement_render = host._query_fold_designer_render_data("base_plate", payload)
        replacement_geometry = api.selected_normal_marking_inventory("base_plate", replacement_render)
        replacement_receipt = api.open_selected_ordinary_marking_modal_source(
            live_source, replacement_geometry, "base_plate")
        assert replacement_receipt.owner_id == new_owner
        assert replacement_receipt.source_sha256 == old_seal
        point = state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        assert "目標板件或編輯狀態已變更" in state.manual_mark_status.cget("text")
        assert "MANUAL_COPY_TARGET_EDITOR_SESSION_STALE" not in state.manual_mark_status.cget("text")
        assert not tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert target_path.read_bytes() == target_original
        assert _bytes(tmp_path / "before-base") == before_files
        state.cancel_all_btn.invoke()
        root.update()
        load(target_path)
        editor, state = open_marking_editor("base_plate")
        assert state.manual_marking_draft.owner_id == old_owner
        assert state.manual_marking_draft.source_sha256 == old_seal
        state.manual_mark_copy_button.invoke()
        root.update()
        assert "點選目標" in state.manual_mark_status.cget("text")
        target_point = state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(target_point.x, target_point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        copied, = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        donor_path.write_bytes(donor_original + b"\n")
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists()
        assert ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors, errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert target_path.read_bytes() == target_original
        assert _bytes(tmp_path / "before-base") == before_files
        assert _bytes(tmp_path / "donor-dxf") == donor_files
        errors.clear()
        donor_path.write_bytes(donor_original)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        copied_path, copied_snapshot = save("copied-base")
        load(copied_path)
        copied_snapshot = read_project(copied_path)["snapshot"]
        owner = api.resolve_workspace_physical_root_owner(copied_snapshot, "base_plate")
        record = api.read_workspace_marking_owner_record(copied_snapshot, owner)
        assert record is not None and record["features"] == (copied,)
        paths = export_base(tmp_path / "after-base")
        assert len(paths) == 1
        assert _bytes(tmp_path / "before-base") == before_files
        assert _raw(before_paths[0], {"CUTTING", "BEND", "BLIND_HOLE"}) == _raw(paths[0], {"CUTTING", "BEND", "BLIND_HOLE"})
        doc = ezdxf.readfile(paths[0])
        assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
        before_marks = _raw(before_paths[0], {"MARKING"})
        after_marks = _raw(paths[0], {"MARKING"})
        added = list(after_marks)
        for original in before_marks:
            added.remove(original)
        assert len(added) == (1 if shape == "line" else 2)
        assert all(row[0] == "LWPOLYLINE" and len(row[2]) == 2 for row in added)
        actual = sorted(tuple(sorted(tuple(p[:2]) for p in row[2])) for row in added)
        expected = ([tuple(sorted((p.x, p.y) for p in copied.points))] if shape == "line" else
                    sorted(tuple(sorted((copied.offset.x + p.x, copied.offset.y + p.y) for p in points))
                           for _, points, _ in copied.layered_profiles))
        assert len(actual) == len(expected)
        for segment, wanted in zip(actual, expected):
            for point, expected_point in zip(segment, wanted):
                assert point == pytest.approx(expected_point)
        print("base owner replacement refused", old_owner, "->", new_owner,
              "stock seal", old_seal, "DXF segments", actual, flush=True)
        assert _bytes(tmp_path / "donor-dxf") == donor_files
    finally:
        root.destroy()


@pytest.mark.parametrize("shape", ["line", "group"])
def test_native_top_frame_to_vault_head_copy_keeps_verified_relief(
    actual_sources, tmp_path, monkeypatch, shape,
):
    from tkinter import simpledialog
    from ae_engine.receiving_upper_inner_top_frame_owner import resolve_saved_upper_top_frame_stock
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    errors = _dialogs(monkeypatch)
    baseline = actual_sources[0][0]
    donor_input = write_project(
        tmp_path / "donor-input.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": baseline},
    )
    from tests.test_issue2517_direct_door_partspec_original_source_engine_gate import _row
    from tests.test_issue3414_scoped_marking_proto import _raw_write

    target_row = _row()
    target_row.update(zl1=15.0, zl2=20.0, zr1=15.0, zr2=20.0, z_comp=-10.0,
                      multi_door_enabled=False, existing_parts=["box_body", "head", "door"])
    target_input = _raw_write(tmp_path / "target-input.p6fold", target_row)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        def save(name):
            path = tmp_path / f"{name}.p6fold"
            monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path, read_project(path)["snapshot"]

        def open_marking_editor(key):
            if key in ("door","head"):
                host.fold_designer_app.activate_part(key)
                root.update()
            editor = host.open_part_hole_editor(key)
            root.update()
            if key not in ("door","head"):
                _button(editor, "打標").invoke()
                root.update()
                editor = host.last_unified_hole_editor
            callback = editor._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars,
                             (cell.cell_contents for cell in callback.__closure__)))['s']
            return editor, state

        load(donor_input)
        editor, state = open_marking_editor(KEY)
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped()
        point = state.manual_marking_draft.context.render_data.material.representative_point()
        state.manual_mark_angle.set("0")
        if shape == "line":
            state.manual_mark_length.set("5")
            editor._manual_marking_controls[0].invoke()
        else:
            state.manual_group_arm_x.set("5")
            state.manual_group_arm_y.set("4")
            state.manual_group_tools["l"].invoke()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        donor_marks = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        assert len(donor_marks) == 1
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors
        donor_path, donor_snapshot = save("donor-marked")
        donor_original = donor_path.read_bytes()
        donor_snapshot = read_project(donor_path)["snapshot"]
        donor_key = KEY
        donor_receipt = receipt(donor_snapshot)
        donor_geometry = api.selected_normal_marking_inventory(
            donor_key,
            resolve_saved_upper_top_frame_stock(
                donor_snapshot, donor_key, expected_owner=donor_receipt,
            ),
        )
        donor_opened = api.open_selected_ordinary_marking_modal_source(
            donor_snapshot, donor_geometry, donor_key,
        )
        assert api.open_workspace_owner_marking_draft(donor_snapshot, donor_opened).saved_marks == donor_marks
        assert donor_opened.output_capability == "verified_normal"
        assert donor_opened.owner_id == donor_receipt.owner_id
        load(donor_path)
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        def current():
            app = host.fold_designer_app
            return current_workspace_marking_source(app, host=host), app._phase6_resolve_manufacturing_geometry()
        live, full = current()
        donor_dxfs = api.save_selected_resolved_manufacturing_dxf(live, full, {"door": True},
            tmp_path / "donor-dxf", read_current_owner_source=current)
        _check(donor_dxfs[KEY], 1 if shape == "line" else 2)
        donor_files = _bytes(tmp_path / "donor-dxf")
        print("Verified saved donor", donor_opened.owner_id, donor_opened.source_sha256, "selected DXF reopened", flush=True)
        load(target_input)
        target_path, target_snapshot = save("target")
        load(target_path)
        target_original = target_path.read_bytes()

        def export_head(name):
            folder=tmp_path/name
            folder.mkdir()
            for flag in ("z","head","tail","door","base_plate","ib","ib_door"):
                getattr(host,f"export_{flag}_var").set(flag=="head")
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(folder))
            from fold_designer_bridge import _phase6_composition
            _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
            root.update()
            assert not errors,errors
            return next(folder.glob("*.dxf"))
        old_dxf=export_head("before")
        old_bytes=old_dxf.read_bytes()
        editor, state = open_marking_editor("head")
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped(), "verified normal Vault Head copy control hidden"
        assert state.manual_mark_copy_button.winfo_width() >= 70, "Vault Head copy button clipped"
        assert state.manual_mark_copy_button.winfo_width() > 1
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw:str(donor_path))
        eligible = api.supports_saved_top_frame_copy_to_vault_head
        assert eligible(target_snapshot, state.manual_marking_draft)
        assert not eligible(target_snapshot, state.manual_marking_draft, version_id="other")
        assert not eligible({**target_snapshot, "nfb_config_submitted": True}, state.manual_marking_draft)
        assert not eligible(target_snapshot, donor_opened)

        def pick_top_frame(_title, prompt, **_options):
            assert "上層內門上框" in prompt
            return "上層內門上框"

        monkeypatch.setattr(simpledialog, "askstring", pick_top_frame)
        state.manual_mark_copy_button.invoke()
        root.update()
        assert not errors, errors
        assert "點選目標" in state.manual_mark_status.cget("text"), state.manual_mark_status.cget("text")
        target_point = state.manual_marking_draft.context.render_data.material.representative_point()
        x,y = state.canvas_view.transform.world_to_canvas(Vec2(target_point.x,target_point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y))
        root.update()
        copied,=tuple(m for m in state.live_context.feature_list if api.is_manual_mark(m))
        if shape == "line":
            assert api.is_manual_straight_mark(copied)
            a, b = copied.points
            assert (b.x - a.x, b.y - a.y) == pytest.approx((5.0, 0.0))
        else:
            assert api.is_manual_group(copied)
            assert copied.layered_profiles == donor_marks[0].layered_profiles
        donor_path.write_bytes(donor_original+b"\n")
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists() and ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert target_path.read_bytes()==target_original and old_dxf.read_bytes()==old_bytes
        errors.clear()
        donor_path.write_bytes(donor_original)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors,errors
        copied_path,snapshot=save("head-copied")
        load(copied_path)
        owner=api.resolve_workspace_physical_root_owner(snapshot,"head")
        assert api.read_workspace_marking_owner_record(snapshot,owner)["features"]==(copied,)
        new_dxf=export_head("after")
        doc=ezdxf.readfile(new_dxf)
        assert doc.header["$INSUNITS"]==4 and not doc.audit().errors
        assert _raw(old_dxf,{"CUTTING","BEND","BLIND_HOLE"})==_raw(new_dxf,{"CUTTING","BEND","BLIND_HOLE"})
        added = list(_raw(new_dxf, {"MARKING"}))
        for old_mark in _raw(old_dxf, {"MARKING"}):
            added.remove(old_mark)
        assert len(added) == (1 if shape == "line" else 2)
        assert old_dxf.read_bytes()==old_bytes and _bytes(tmp_path/"donor-dxf")==donor_files
    finally:
        root.destroy()


@pytest.mark.parametrize("shape", ["line", "group"])
def test_native_top_frame_to_vault_tail_copy_keeps_verified_relief(
    actual_sources, tmp_path, monkeypatch, shape,
):
    from tkinter import simpledialog
    from ae_engine.receiving_upper_inner_top_frame_owner import resolve_saved_upper_top_frame_stock
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    errors = _dialogs(monkeypatch)
    baseline = actual_sources[0][0]
    donor_input = write_project(
        tmp_path / "donor-input.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": baseline},
    )
    from tests.test_issue2517_direct_door_partspec_original_source_engine_gate import _row
    from tests.test_issue3414_scoped_marking_proto import _raw_write
    target_row = _row()
    target_row.update(multi_door_enabled=False, existing_parts=["box_body", "base_plate", "tail"])
    target_input = _raw_write(tmp_path / "target-input.p6fold", target_row)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        def save(name):
            path = tmp_path / f"{name}.p6fold"
            monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path, read_project(path)["snapshot"]

        def open_marking_editor(key):
            if key in ("door","tail"):
                host.fold_designer_app.activate_part(key)
                root.update()
            editor = host.open_part_hole_editor(key)
            root.update()
            if key not in ("door","tail"):
                _button(editor, "打標").invoke()
                root.update()
                editor = host.last_unified_hole_editor
            callback = editor._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars,
                             (cell.cell_contents for cell in callback.__closure__)))['s']
            return editor, state

        load(donor_input)
        editor, state = open_marking_editor(KEY)
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped()
        point = state.manual_marking_draft.context.render_data.material.representative_point()
        state.manual_mark_angle.set("0")
        if shape == "line":
            state.manual_mark_length.set("5")
            editor._manual_marking_controls[0].invoke()
        else:
            state.manual_group_arm_x.set("5")
            state.manual_group_arm_y.set("4")
            state.manual_group_tools["l"].invoke()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        donor_marks = tuple(mark for mark in state.live_context.feature_list if api.is_manual_mark(mark))
        assert len(donor_marks) == 1
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors
        donor_path, donor_snapshot = save("donor-marked")
        donor_original = donor_path.read_bytes()
        donor_snapshot = read_project(donor_path)["snapshot"]
        donor_key = KEY
        donor_receipt = receipt(donor_snapshot)
        donor_geometry = api.selected_normal_marking_inventory(
            donor_key,
            resolve_saved_upper_top_frame_stock(
                donor_snapshot, donor_key, expected_owner=donor_receipt,
            ),
        )
        donor_opened = api.open_selected_ordinary_marking_modal_source(
            donor_snapshot, donor_geometry, donor_key,
        )
        assert api.open_workspace_owner_marking_draft(donor_snapshot, donor_opened).saved_marks == donor_marks
        assert donor_opened.output_capability == "verified_normal"
        assert donor_opened.owner_id == donor_receipt.owner_id
        load(donor_path)
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        def current():
            app = host.fold_designer_app
            return current_workspace_marking_source(app, host=host), app._phase6_resolve_manufacturing_geometry()
        live, full = current()
        donor_dxfs = api.save_selected_resolved_manufacturing_dxf(live, full, {"door": True},
            tmp_path / "donor-dxf", read_current_owner_source=current)
        _check(donor_dxfs[KEY], 1 if shape == "line" else 2)
        donor_files = _bytes(tmp_path / "donor-dxf")
        print("Verified saved donor", donor_opened.owner_id, donor_opened.source_sha256, "selected DXF reopened", flush=True)
        load(target_input)
        original_editor, original_state = open_marking_editor("tail")
        p = original_state.manual_marking_draft.context.render_data.material.representative_point()
        original_state.manual_mark_length.set("8")
        original_editor._manual_marking_controls[0].invoke()
        x, y = original_state.canvas_view.transform.world_to_canvas(Vec2(p.x - 60, p.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        _actual_editor_confirm(original_editor)
        root.update()
        assert not errors and not original_editor.winfo_exists(), errors
        target_path, target_snapshot = save("target")
        original_owner = api.resolve_workspace_physical_root_owner(target_snapshot, "tail")
        assert original_owner
        original_marks = api.read_workspace_marking_owner_record(target_snapshot, original_owner)["features"]
        print("TAIL_SAVED_OWNER", original_owner, flush=True)
        load(target_path)
        target_original = target_path.read_bytes()

        def export_tail(name):
            folder=tmp_path/name
            folder.mkdir()
            for flag in ("z","head","tail","door","base_plate","ib","ib_door"):
                getattr(host,f"export_{flag}_var").set(flag=="tail")
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(folder))
            from fold_designer_bridge import _phase6_composition
            _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
            root.update()
            assert not errors,errors
            return next(folder.glob("*.dxf"))
        old_dxf=export_tail("before")
        import hashlib
        old_bytes=old_dxf.read_bytes()
        old_sha = hashlib.sha256(old_bytes).hexdigest()
        old_mtime = old_dxf.stat().st_mtime_ns
        target_sha = hashlib.sha256(target_original).hexdigest()
        target_mtime = target_path.stat().st_mtime_ns
        editor, state = open_marking_editor("tail")
        assert state.manual_marking_draft.output_capability == "verified_normal"
        assert state.manual_mark_copy_button.winfo_ismapped(), "verified normal Vault Tail copy control hidden"
        from gui_modules.application.physical_part_hole_editor import _workspace_marking_geometry
        live = current_workspace_marking_source(host.fold_designer_app)
        saved_receipt = api.open_selected_ordinary_marking_modal_source(
            target_snapshot, api.resolve_saved_ordinary_copy_geometry(target_snapshot, "tail"), "tail")
        live_receipt = api.open_selected_ordinary_marking_modal_source(
            live, _workspace_marking_geometry(host, "tail"), "tail")
        assert saved_receipt.owner_id == live_receipt.owner_id == original_owner
        assert saved_receipt.source_sha256 == live_receipt.source_sha256 == state.manual_marking_draft.source_sha256
        print("TAIL_RECEIPT_MATCH", original_owner, saved_receipt.source_sha256, flush=True)
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw:str(donor_path))
        def pick_top_frame(_title, prompt, **_options):
            assert "上層內門上框" in prompt
            return "上層內門上框"

        monkeypatch.setattr(simpledialog, "askstring", pick_top_frame)
        state.manual_mark_copy_button.invoke()
        root.update()
        assert not errors, errors
        assert "點選目標" in state.manual_mark_status.cget("text"), state.manual_mark_status.cget("text")
        target_point = state.manual_marking_draft.context.render_data.material.representative_point()
        x,y = state.canvas_view.transform.world_to_canvas(Vec2(target_point.x,target_point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y))
        root.update()
        copied,=tuple(m for m in state.live_context.feature_list if api.is_manual_mark(m) and m not in original_marks)
        if shape == "line":
            assert api.is_manual_straight_mark(copied)
            a, b = copied.points
            assert (b.x - a.x, b.y - a.y) == pytest.approx((5.0, 0.0))
        else:
            assert api.is_manual_group(copied)
            assert copied.layered_profiles == donor_marks[0].layered_profiles
        donor_path.write_bytes(donor_original+b"\n")
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists() and ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert target_path.read_bytes()==target_original and old_dxf.read_bytes()==old_bytes
        assert hashlib.sha256(target_path.read_bytes()).hexdigest() == target_sha
        assert target_path.stat().st_mtime_ns == target_mtime
        assert hashlib.sha256(old_dxf.read_bytes()).hexdigest() == old_sha
        assert old_dxf.stat().st_mtime_ns == old_mtime
        print("LATE_DRIFT_PROTECTED", "target", target_sha, target_mtime, "dxf", old_sha, old_mtime, flush=True)
        errors.clear()
        donor_path.write_bytes(donor_original)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors,errors
        copied_path,snapshot=save("head-copied")
        load(copied_path)
        owner=api.resolve_workspace_physical_root_owner(snapshot,"tail")
        assert owner == original_owner
        assert api.read_workspace_marking_owner_record(snapshot,owner)["features"]==(*original_marks, copied)
        new_dxf=export_tail("after")
        doc=ezdxf.readfile(new_dxf)
        assert doc.header["$INSUNITS"]==4 and not doc.audit().errors
        assert _raw(old_dxf,{"CUTTING","BEND","BLIND_HOLE"})==_raw(new_dxf,{"CUTTING","BEND","BLIND_HOLE"})
        added = list(_raw(new_dxf, {"MARKING"}))
        for old_mark in _raw(old_dxf, {"MARKING"}):
            added.remove(old_mark)
        assert len(added) == (1 if shape == "line" else 2)
        assert old_dxf.read_bytes()==old_bytes and _bytes(tmp_path/"donor-dxf")==donor_files
    finally:
        root.destroy()


def test_native_two_bay_saved_top_frame_donor_to_ordinary_door(tmp_path, monkeypatch):
    """Real Tk picker consumes the one authored, stable owner in a two-Bay donor."""
    from tkinter import simpledialog
    from ae_engine.receiving_upper_inner_top_frame_owner import resolve_saved_upper_top_frame_stock
    from tests.test_issue3414_upper_side_frame_copy_source import _main_export
    from gui import Phase6PrimaryApplication

    source = read_project(Path(__file__).parent/'fixtures/issue3414_r5_single_bay_top_frame.p6fold')['snapshot']
    donor_owner = receipt(source)
    stock = resolve_saved_upper_top_frame_stock(source,KEY,expected_owner=donor_owner)
    geometry = api.selected_normal_marking_inventory(KEY,stock)
    marked,_,_,_,mark = _persist(source,geometry,tmp_path/'single-marked.p6fold')
    marked['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(
        marked['receiving_layout'],set_index=0,bay_count=2)[0]
    donor_path = write_project(tmp_path/'two-bay-donor.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':marked})
    donor = read_project(donor_path)['snapshot']
    donor_bytes=donor_path.read_bytes()
    assert api.list_saved_upper_top_frame_marking_copy_owners(
        source_snapshot=donor,source_project_path=donor_path,
        source_project_sha256=sha256(donor_bytes).hexdigest())==(donor_owner,)
    assert receipt(donor,1).owner_id != donor_owner.owner_id
    errors=_dialogs(monkeypatch)
    try:
        root=tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    root.geometry("1400x900+0+0")
    try:
        host=Phase6PrimaryApplication(root)
        target=tmp_path/'target-input.p6fold'
        target.write_bytes((Path(__file__).parent/'fixtures/vault_overlay_w400_t2_fw25.p6fold').read_bytes())
        host.load_phase6_project(target,open_designer=True)
        root.update()
        target_path=tmp_path/'target.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(target_path))
        assert host.save_phase6_project_as()
        host.load_phase6_project(target_path,open_designer=True)
        root.update()
        before=_main_export(host,root,monkeypatch,tmp_path/'before')
        old_files=_bytes(tmp_path/'before')
        host.fold_designer_app.activate_part('door')
        root.update()
        editor=host.open_part_hole_editor('door')
        root.update()
        callback=editor._manual_marking_place
        state=dict(zip(callback.__code__.co_freevars,(cell.cell_contents for cell in callback.__closure__)))['s']
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(donor_path))
        monkeypatch.setattr(simpledialog,'askstring',lambda *a,**kw:'上層內門上框')
        state.manual_mark_copy_button.invoke()
        root.update()
        assert not errors and '點選目標' in state.manual_mark_status.cget('text')
        p=state.manual_marking_draft.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(p.x,p.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y))
        root.update()
        copied,=tuple(m for m in state.live_context.feature_list if api.is_manual_mark(m))
        assert copied!=mark
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists()
        copied_path=tmp_path/'copied.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(copied_path))
        assert host.save_phase6_project_as()
        host.load_phase6_project(copied_path,open_designer=True)
        root.update()
        current=read_project(copied_path)['snapshot']
        owner=api.resolve_workspace_physical_root_owner(current,'door')
        assert api.read_workspace_marking_owner_record(current,owner)['features']==(copied,)
        after=_main_export(host,root,monkeypatch,tmp_path/'after')
        old,=before.values(); new,=after.values()
        assert _raw(old,{'CUTTING','BEND','BLIND_HOLE'})==_raw(new,{'CUTTING','BEND','BLIND_HOLE'})
        assert len(_raw(new,{'MARKING'}))==len(_raw(old,{'MARKING'}))+1
        assert _bytes(tmp_path/'before')==old_files and donor_path.read_bytes()==donor_bytes
    finally:
        root.destroy()
