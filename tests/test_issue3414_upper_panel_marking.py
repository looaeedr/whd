"""Shared saved upper-panel marking uses real Primary stock and existing writers."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_upper_panel_owner import KEY, fresh, receipt, bay, replace_door
from tests.test_issue3414_saved_c_divider_marking import actual_sources, _raw, _bytes
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm


def test_upper_shared_modal(actual_sources):
    s, _, g = actual_sources[0]
    opened = api.open_selected_ordinary_marking_modal_source(s, g, KEY)
    assert opened.owner_id == receipt(s).owner_id
    assert opened.output_capability == 'verified_normal' and opened.marking_only
    assert not api.open_workspace_owner_marking_draft(s, opened).saved_marks


def _check(path, marks, cutting=1, blind_hole=0, datum=0):
    doc = ezdxf.readfile(path)
    assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    expected = {'CUTTING': cutting, 'BEND': 4}
    if marks:
        expected['MARKING'] = marks
    if blind_hole:
        expected['BLIND_HOLE'] = blind_hole
    if datum:
        expected['DATUM'] = datum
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


def test_upper_owner_ledger_selected_export_and_late_drift(actual_sources,tmp_path):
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
    with pytest.raises(ValueError,match='UPPER_PANEL_SAVED_SOURCE_MISMATCH'):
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
    with pytest.raises(ValueError,match='UPPER_PANEL_MARKING_SCOPE_UNSUPPORTED'):
        api.save_selected_resolved_manufacturing_dxf(multi,g,flags,folder,read_current_owner_source=lambda:(multi,g))
    assert _bytes(folder)==old
    assert api.require_existing_normal_owner_marking_route(multi,{'tail':True},ordinary=True)==()
    print('selected',len(after),'rows; upper 1/4/0 -> 1/4/1; single writer parity; W900 stage and multi-Bay rejected',old)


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


def test_upper_native_main_mark_cancel_save_open_and_dxf(actual_sources,tmp_path,monkeypatch,caplog):
    _native_upper_marking(actual_sources[0][0], tmp_path, monkeypatch, caplog=caplog, cutting=1)


def _holed_upper(source):
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    feature = CircleFeature(10., FeatureAnchor.PANEL_CENTER, Vec2(0,0))
    holed = deepcopy(source)
    holed['receiving_layout'] = api.edit_receiving_shared_setting(holed['receiving_layout'], set_index=0, bay_index=0, kind='inner_door_features', value={KEY:[feature]})
    holed.setdefault('part_features', {})[KEY] = [feature]
    holed['workspace'].setdefault('part_features', {})[KEY] = [feature]
    return holed


def test_upper_native_holed_panel_mark_cancel_save_open_and_dxf(actual_sources,tmp_path,monkeypatch,caplog):
    _native_upper_marking(_holed_upper(actual_sources[0][0]), tmp_path, monkeypatch, caplog=caplog, cutting=2,
                          foreign_geometry=actual_sources[0][2])


def test_upper_native_pipe_blind_hole_mark_cancel_save_open_and_dxf(actual_sources,tmp_path,monkeypatch,caplog):
    source, _, geometry = actual_sources[0]
    pipe = next(
        definition for definition in api.operator_load_pipe_catalog(api.operator_hole_catalog_root_path())
        if definition.shape == 'circle' and definition.process == 'BLIND_HOLE'
        and definition.diameter == 20.0
    )
    saved_source = api.project_receiving_bay_legacy_aliases(source, set_index=0, bay_index=0)
    context = api.resolve_inner_door_hole_editor_context(saved_source, KEY)
    owner = api.open_selected_ordinary_marking_modal_source(source, geometry, KEY)
    mark_point = owner.context.render_data.material.representative_point()
    feature = None
    for fx in (0.15, 0.25, 0.75, 0.85):
        for fy in (0.15, 0.25, 0.75, 0.85):
            point = Vec2(context.panel.width * fx, context.panel.height * fy)
            candidate = api.operator_hole_feature_from_definition(
                pipe, point, context.panel.width, context.panel.height)
            if (api.operator_hole_feature_is_within_surface(
                    context.feature_surface, candidate, context.panel.width, context.panel.height)
                    and (point - Vec2(mark_point.x, mark_point.y)).length() > 100.0):
                feature = candidate
                break
        if feature is not None:
            break
    assert feature is not None
    assert feature.layer == 'BLIND_HOLE' and feature.add_centerline
    assert feature.source_type == '管孔' and dict(feature.source_params)['code'] == pipe.source_code
    holed = deepcopy(source)
    holed['receiving_layout'] = api.edit_receiving_shared_setting(
        holed['receiving_layout'], set_index=0, bay_index=0,
        kind='inner_door_features', value={KEY: [feature]})
    holed.setdefault('part_features', {})[KEY] = [feature]
    holed['workspace'].setdefault('part_features', {})[KEY] = [feature]

    _native_upper_marking(holed, tmp_path, monkeypatch, caplog=caplog, cutting=1, blind_hole=1, datum=1,
                          foreign_geometry=geometry)

    marked = read_project(tmp_path / 'marked.p6fold')['snapshot']
    saved_map, _ = api.project_receiving_shared_setting_group(
        api.normalize_receiving_layout(marked['receiving_layout'])['sets'][0],
        0, 'inner_door_features')
    saved_features = saved_map[KEY]
    assert tuple(saved_features) == (feature,)
    before = next(p for p in (tmp_path / 'plain').glob('*.dxf') if 'inner_door_upper_panel' in p.name)
    after = tmp_path / 'upper.dxf'
    native = next(p for p in (tmp_path / 'button').glob('*.dxf') if 'inner_door_upper_panel' in p.name)
    layers = {'CUTTING', 'BEND', 'BLIND_HOLE', 'DATUM'}
    assert _raw(before, layers) == _raw(after, layers) == _raw(native, layers)
    for path in (before, after, native):
        doc = ezdxf.readfile(path)
        assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
        assert Counter(e.dxf.layer for e in doc.modelspace())['BLIND_HOLE'] == 1
        assert Counter(e.dxf.layer for e in doc.modelspace())['MARKING'] == int(path != before)
    print('official pipe *D10 BLIND_HOLE=1 + DATUM centerline preserved; ordinary CUTTING/BEND unchanged; Main cancel/confirm/Save/Open and DXF reopen passed')


def _native_upper_marking(source,tmp_path,monkeypatch,*,caplog,cutting,blind_hole=0,datum=0,foreign_geometry=None):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    errors=_dialogs(monkeypatch)
    path=write_project(tmp_path/'input.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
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
            assert not hasattr(old,'_manual_marking_place')
            _button(old,'打標').invoke();root.update()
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
        _check(before[KEY],0,cutting,blind_hole,datum)
        print('ordinary DXF before marking',cutting,'CUTTING, 4 BEND',flush=True)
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
        _check(single,1,cutting,blind_hole,datum);assert _raw(single,{'CUTTING','BEND','BLIND_HOLE','DATUM'})==_raw(before[KEY],{'CUTTING','BEND','BLIND_HOLE','DATUM'})
        if foreign_geometry is not None:
            old_single = _bytes(tmp_path)
            live, geom = current()
            changed = False
            def drift():
                nonlocal changed
                if any(tmp_path.glob('.whd-dxf-stage-*/*.dxf')):
                    changed = True
                    return live, foreign_geometry
                return live, geom
            with pytest.raises(ValueError, match='UPPER_PANEL_SAVED_SOURCE_MISMATCH'):
                api.save_confirmed_workspace_owner_marking_dxf(KEY, single, read_current=drift, overwrite=True)
            assert changed and _bytes(tmp_path) == old_single
            assert not tuple(tmp_path.glob('.whd-dxf-stage-*'))
            print('holed single writer late blank-stock drift rejected; SHA/mtime unchanged', old_single)
        for name in ('export_z_var','export_head_var','export_tail_var','export_door_var','export_base_plate_var','export_ib_var','export_ib_door_var'):
            getattr(host,name).set(name=='export_door_var')
        folder=tmp_path/'button';folder.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(folder))
        from fold_designer_bridge import _phase6_composition
        _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d();assert not errors,errors
        dxfs=tuple(folder.glob('*.dxf'));print('native button files',[p.name for p in dxfs],flush=True)
        panel_file=next(p for p in dxfs if 'inner_door_upper_panel' in p.name)
        _check(panel_file,1,cutting,blind_hole,datum);assert _raw(panel_file,{'CUTTING','BEND','MARKING','BLIND_HOLE','DATUM'})==_raw(single,{'CUTTING','BEND','MARKING','BLIND_HOLE','DATUM'})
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


def test_upper_legacy_and_feature_bearing_ordinary_holes_and_export(actual_sources,tmp_path,monkeypatch):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from ae_engine.manufacturing_scene_access import owner_render_data
    errors=_dialogs(monkeypatch)
    source=actual_sources[0][0]
    legacy=deepcopy(source);bay(legacy).pop('upper_inner_panel_occupancy')
    root=tk.Tk();root.geometry('1400x900+0+0')
    try:
        host=Phase6PrimaryApplication(root)
        for name,snapshot,count in [('legacy',legacy,1)]:
            path=write_project(tmp_path/(name+'.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':snapshot})
            raw=path.read_bytes()
            host.load_phase6_project(path,open_designer=True);root.update();assert not errors,errors
            app=host.fold_designer_app
            host.open_part_hole_editor(KEY);root.update();assert not errors,errors
            w=host.last_unified_hole_editor;assert w.winfo_exists()
            with pytest.raises(StopIteration): _button(w,'打標')
            _button(w,'取消全部').invoke();root.update();assert not errors,errors
            current=current_workspace_marking_source(app,host=host)
            geom=app._phase6_resolve_manufacturing_geometry()
            render=owner_render_data(geom,KEY)
            folder=tmp_path/name
            out=api.save_selected_resolved_manufacturing_dxf(current,geom,{'door':True},folder)[KEY]
            doc=ezdxf.readfile(out)
            assert doc.header['$INSUNITS']==4 and not doc.audit().errors
            assert Counter(e.dxf.layer for e in doc.modelspace())=={'CUTTING':count,'BEND':4}
            assert api.verify_saved_part_render_data_dxf(render,out).ok
            assert path.read_bytes()==raw
            print(name,'ordinary editor and normal DXF',Counter(e.dxf.layer for e in doc.modelspace()))
    finally:
        root.destroy()


def test_upper_holed_source_rejects_conflicting_or_unowned_features(actual_sources, tmp_path):
    from dataclasses import replace
    blank, _, blank_geometry = actual_sources[0]
    source = _holed_upper(blank)
    path = write_project(tmp_path/'holed.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':source})
    source = read_project(path)['snapshot']
    owner = receipt(source)
    saved_owner, geometry = api.resolve_saved_receiving_upper_panel_source(source, KEY)
    assert saved_owner == owner
    opened = api.open_selected_ordinary_marking_modal_source(source, geometry, KEY)
    assert opened.output_capability == 'verified_normal'
    with pytest.raises(ValueError, match='UPPER_PANEL_SAVED_SOURCE_MISMATCH'):
        api.require_saved_receiving_upper_panel_source(source, blank_geometry, KEY, expected_owner=owner)
    feature = source['part_features'][KEY][0]
    changed = deepcopy(source)
    changed['receiving_layout'] = api.edit_receiving_shared_setting(
        changed['receiving_layout'], set_index=0,bay_index=0,kind='inner_door_features',
        value={KEY:[replace(feature, diameter=12.)]})
    assert receipt(changed).owner_id == owner.owner_id
    with pytest.raises(ValueError, match='ROOT_MARKING_SOURCE_STALE'):
        api.require_current_saved_upper_panel_occupant(source, changed, expected_owner=owner.owner_id)
    for store in ('root', 'workspace', 'face', 'unowned', 'nfb'):
        bad = deepcopy(source)
        if store == 'root':
            bad['part_features'][KEY] = [replace(feature, diameter=12.)]
        elif store == 'workspace':
            bad['workspace']['part_features'][KEY] = []
        elif store == 'face':
            bad['part_face_features'] = {KEY:{'other':[feature]}}
        elif store == 'unowned':
            bad['receiving_layout'] = api.edit_receiving_shared_setting(
                bad['receiving_layout'], set_index=0,bay_index=0,kind='inner_door_features',value={})
        else:
            claimed = replace(feature, source_type='NFB_CSV_SOURCE')
            bad['receiving_layout'] = api.edit_receiving_shared_setting(
                bad['receiving_layout'],set_index=0,bay_index=0,kind='inner_door_features',value={KEY:[claimed]})
            bad['part_features'][KEY] = [claimed]
            bad['workspace']['part_features'][KEY] = [claimed]
        with pytest.raises(ValueError, match='RECEIVING_UPPER_PANEL_SAVED_FEATURE_SCOPE_UNSUPPORTED'):
            api.open_selected_ordinary_marking_modal_source(bad, geometry, KEY)
    centerline_cut = replace(feature, add_centerline=True)
    bad = deepcopy(source)
    bad['receiving_layout'] = api.edit_receiving_shared_setting(
        bad['receiving_layout'], set_index=0, bay_index=0, kind='inner_door_features',
        value={KEY: [centerline_cut]})
    bad['part_features'][KEY] = [centerline_cut]
    bad['workspace']['part_features'][KEY] = [centerline_cut]
    with pytest.raises(ValueError, match='RECEIVING_UPPER_PANEL_SAVED_FEATURE_SCOPE_UNSUPPORTED'):
        api.open_selected_ordinary_marking_modal_source(bad, geometry, KEY)
    print('conflicting root/workspace, face alias, missing Bay owner, NFB feature claims rejected')


@pytest.mark.parametrize("selector,prefix", (
    (api.selected_saved_upper_panel_marking_keys, "inner-panel-owner:"),
    (api.selected_saved_upper_top_frame_marking_keys, "inner-top-frame-owner:"),
))
def test_marking_selection_requires_relevant_ledger_before_parsing_historical_layout(
    actual_sources, tmp_path, selector, prefix,
):
    source, _, geometry = actual_sources[0]
    marked, receipt, _, _, _ = _persist(source, geometry, tmp_path / "marked.p6fold")
    key = api.ROOT_MARKING_STORE_KEY
    historical = {"model": "RECEIVING", "receiving_layout": {"sets": []}}
    flags = {"door": True}
    assert selector(historical, flags) == ()
    old_record = marked[key]["records"][receipt.owner_id]
    unrelated = "root-owner:" + "1" * 32
    matching = prefix + receipt.owner_id.split(":")[1]
    historical["workspace"] = {key: {"schema_version": 1, "records": {unrelated: old_record}}}
    assert selector(historical, flags) == ()
    historical["workspace"][key]["records"][matching] = old_record
    with pytest.raises(ValueError, match="unsupported Receiving layout schema"):
        selector(historical, flags)
    # Invalid saved claims are not bypassed just because no owner can be decoded.
    historical["workspace"][key]["records"] = {"unrecognized": old_record}
    with pytest.raises(ValueError, match="ROOT_MARKING_STORE_RECORD_INVALID"):
        selector(historical, flags)
