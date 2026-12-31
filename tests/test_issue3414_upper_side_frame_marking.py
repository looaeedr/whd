"""Real Main side-frame marks through existing owner ledger and selected writer."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import os
import tkinter as tk
from tkinter import filedialog

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.receiving_upper_inner_side_frame_owner import KEYS, OCCUPANCY
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_saved_c_divider_marking import actual_sources, _raw, _bytes
from tests.test_issue3414_top_frame_marking import _dialogs, _button
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm


def receipt(snapshot, key):
    return api.open_receiving_upper_side_frame_owner_receipt(snapshot, key, set_index=0, bay_index=0)


def bay(snapshot):
    return snapshot['receiving_layout']['sets'][0]['bays'][0]


def check(path, side, marks):
    doc = ezdxf.readfile(path)
    assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    expected = {'CUTTING': 1, 'BEND': 2 if side == 'left' else 3}
    if marks:
        expected['MARKING'] = marks
    assert Counter(e.dxf.layer for e in doc.modelspace()) == expected


def test_side_native_main_mark_save_open_and_atomic_guard(actual_sources, tmp_path, monkeypatch,caplog):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from gui_modules.application.door_layout_host_adapter import _commit_main_door_grid_edit
    from fold_designer_bridge import _phase6_composition
    errors = _dialogs(monkeypatch)
    path = write_project(tmp_path/'input.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': actual_sources[0][0]})
    root = tk.Tk(); root.geometry('1400x900+0+0')
    try:
        host = Phase6PrimaryApplication(root)
        def load(p):
            host.load_phase6_project(p, open_designer=True); root.update(); assert not errors, errors
        def save(name):
            p = tmp_path/(name+'.p6fold')
            monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(p))
            assert host.save_phase6_project_as() and p.is_file()
            return p, read_project(p)['snapshot']
        def current():
            app = host.fold_designer_app
            return current_workspace_marking_source(app, host=host), app._phase6_resolve_manufacturing_geometry()
        def marking(key):
            host.open_part_hole_editor(key); root.update(); assert not errors, errors
            old = host.last_unified_hole_editor
            assert old.winfo_exists() and not hasattr(old, '_manual_marking_place')
            buttons = [w for w in old._hole_header_fullscreen.master.winfo_children()
                       if isinstance(w, tk.Button) and w.cget('text') == '打標']
            assert len(buttons) == 1, f'{key}: shared marking entry absent'
            buttons[0].invoke(); root.update(); assert not errors, errors
            w = host.last_unified_hole_editor
            assert not old.winfo_exists() and w.winfo_exists() and w is not old
            place = w._manual_marking_place
            state = dict(zip(place.__code__.co_freevars, (c.cell_contents for c in place.__closure__)))['s']
            assert state.manual_marking_draft.part_key == key
            assert hasattr(w, '_manual_group_copy_from_saved')
            assert state.manual_mark_copy_button.winfo_ismapped()
            return w, state
        def marks(state):
            return tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        def draw(w, state, length):
            p = state.manual_marking_draft.context.render_data.material.representative_point()
            state.manual_mark_length.set(str(length)); state.manual_mark_angle.set('0')
            w._manual_marking_controls[0].invoke()
            x, y = state.canvas_view.transform.world_to_canvas(Vec2(p.x, p.y))
            host.last_hole_editor_canvas.event_generate('<Button-1>', x=round(x), y=round(y))
            root.update(); assert len(marks(state)) == 1
            return marks(state)
        load(path); s, g = current()
        before = api.save_selected_resolved_manufacturing_dxf(s, g, {'door':True}, tmp_path/'plain')
        original = path.read_bytes(); initial = host.fold_designer_app.designer_workspace.snapshot()
        w, state = marking(KEYS['left']); draw(w,state,5); _button(w,'取消全部').invoke(); root.update()
        assert not w.winfo_exists() and host.fold_designer_app.designer_workspace.snapshot() == initial
        assert path.read_bytes() == original and not errors, errors
        saved_marks, owners = {}, {}
        for side, length in (('left', 5), ('right', 7)):
            key = KEYS[side]
            w,state = marking(key); assert not marks(state)
            saved_marks[side] = draw(w,state,length); owners[side] = state.manual_marking_draft.owner_id
            caplog.clear()
        _actual_editor_confirm(w); root.update(); assert not errors and not w.winfo_exists(), errors
        assert owners['left'] != owners['right'] and saved_marks['left'] != saved_marks['right']
        marked_path,saved = save('marked')
        for side,key in KEYS.items():
            assert receipt(saved,key).owner_id == owners[side]
            assert api.read_workspace_marking_owner_record(saved,owners[side])['features'] == saved_marks[side]
        assert api.project_operator_detached_root_marking_count(saved) == 0
        load(marked_path)
        for side,key in KEYS.items():
            w,state = marking(key); assert state.manual_marking_draft.owner_id == owners[side]
            assert marks(state) == saved_marks[side]
            _button(w,'取消全部').invoke(); root.update(); assert not errors, errors
            single = tmp_path/(side+'.dxf')
            api.save_confirmed_workspace_owner_marking_dxf(key, single, read_current=current)
            check(single,side,1); assert _raw(single,{'CUTTING','BEND'}) == _raw(before[key],{'CUTTING','BEND'})
        for name in ('export_z_var','export_head_var','export_tail_var','export_door_var','export_base_plate_var','export_ib_var','export_ib_door_var'):
            getattr(host,name).set(name=='export_door_var')
        folder = tmp_path/'button'; folder.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(folder))
        def export():
            _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
        export(); assert not errors, errors
        by_name = {p.name:p for p in folder.glob('*.dxf')}
        assert set(by_name) == {Path(p).name for p in before.values()}
        for key,p in before.items():
            after = by_name[Path(p).name]
            assert _raw(p,{'CUTTING','BEND','BLIND_HOLE'}) == _raw(after,{'CUTTING','BEND','BLIND_HOLE'}),key
            side = next((side for side,k in KEYS.items() if k==key),None)
            if side:
                check(after,side,1); assert _raw(after,{'MARKING'}) == _raw(tmp_path/(side+'.dxf'),{'MARKING'})
            else:
                assert _raw(p,{'MARKING'}) == _raw(after,{'MARKING'}),key
        old = _bytes(folder)
        def replace_now():
            assert host._set_receiving_inner_door_enabled('0:0',False) is False
            _commit_main_door_grid_edit(host)
            assert host._set_receiving_inner_door_enabled('0:0',True) is True
            _commit_main_door_grid_edit(host)
        original_replace = os.replace; moved=[]
        def late_replace(src,dst,*args,**kwargs):
            result = original_replace(src,dst,*args,**kwargs)
            if Path(dst).parent == folder and Path(src).parent.name.startswith('.whd-export-stage-'):
                moved.append(Path(dst).name)
                if len(moved) == len(by_name): replace_now()
            return result
        with monkeypatch.context() as m:
            m.setattr(os,'replace',late_replace); export()
        assert len(moved)==len(by_name) and errors,errors
        assert any('STALE' in str(row) or 'CHANGED' in str(row) or '變更' in str(row) for row in errors),errors
        assert _bytes(folder)==old and not tuple(folder.glob('.whd-export-*'))
        print('native late after all destination moves:',len(moved),errors,old)
        errors.clear(); load(marked_path)
        w,state=marking(KEYS['left']); replace_now(); _actual_editor_confirm(w)
        assert errors and '已變更' in str(errors) and '重新選擇' in str(errors), errors
        assert 'ROOT_MARKING_' not in str(errors)
        assert 'ROOT_MARKING_OWNER_STALE' in caplog.text or 'ROOT_MARKING_SELECTION_STALE' in caplog.text
        assert w.winfo_exists() and _bytes(folder)==old
        errors.clear(); _button(w,'取消全部').invoke(); root.update()
        new_path,new = save('new_owner'); load(new_path)
        for side,key in KEYS.items():
            assert receipt(new,key).owner_id != owners[side]
            assert api.read_workspace_marking_owner_record(new,owners[side])['features'] == saved_marks[side]
            w,state=marking(key); assert not marks(state)
            _button(w,'取消全部').invoke();root.update();assert not errors,errors
        assert _bytes(folder)==old
        print('left/right independent mark records, cancel, Main Save/Open, real selected DXF, old-owner refusal and rollback',old)
    finally:
        root.destroy()


def test_side_engine_ledger_scope_and_one_side_replacement(actual_sources, tmp_path):
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from ae_engine.manufacturing_scene_access import owner_render_data, replace_owner_render_data
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    s, _, g = actual_sources[0]
    marked = deepcopy(s)
    opened, drafts, intents = {}, {}, {}
    for side, key in KEYS.items():
        r = api.open_selected_ordinary_marking_modal_source(marked, g, key)
        assert r.owner_id == receipt(marked,key).owner_id and r.marking_only and r.output_capability == 'verified_normal'
        d = api.open_workspace_owner_marking_draft(marked,r)
        p = r.context.render_data.material.representative_point()
        mark = api.create_physical_sheet_mark(r, (), tool='line', midpoint=Vec2(p.x,p.y), length=5 if side=='left' else 7, angle_deg=0)
        u = api.prepare_workspace_owner_marking_commit(marked,d,r,(mark,))
        marked[api.ROOT_MARKING_STORE_KEY] = apply_workspace_owner_marking_commit(marked,u,r)
        opened[side],drafts[side],intents[side] = r,d,(mark,)
        assert not api.supports_saved_ordinary_copy_part(marked,key)
    path = write_project(tmp_path/'both.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':marked})
    marked = read_project(path)['snapshot']
    assert api.require_existing_normal_owner_marking_route(marked,{'door':True},ordinary=True) == tuple(KEYS.values())
    assert api.require_existing_normal_owner_marking_route(marked,{'tail':True},ordinary=True) == ()
    with pytest.raises(ValueError, match='ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED'):
        api.require_existing_normal_owner_marking_route(marked,{'door':True},ordinary=False)
    for side,key in KEYS.items():
        r = api.open_selected_ordinary_marking_modal_source(marked,g,key)
        assert api.open_workspace_owner_marking_draft(marked,r).saved_marks == intents[side]
        stock = owner_render_data(g,key)
        view = api.project_workspace_owner_marking_display(marked,key,stock)
        assert view.scene.primitives[:-1] == stock.scene.primitives
        assert view.scene.primitives[-1].layer == 'MARKING' and view.material.equals(stock.material)
        other = KEYS['right' if side=='left' else 'left']
        with pytest.raises(ValueError):
            api.open_selected_ordinary_marking_modal_source(marked,replace_owner_render_data(g,key,owner_render_data(g,other)),key)
        legacy = deepcopy(marked); bay(legacy).pop(OCCUPANCY[side])
        with pytest.raises(ValueError,match='PHYSICAL_MARKING_DURABLE_OWNER_REQUIRED'):
            api.open_selected_ordinary_marking_modal_source(legacy,g,key)
        holed = deepcopy(marked); holed['part_features'][key] = [CircleFeature(5.,FeatureAnchor.PANEL_CENTER,Vec2(0,0))]
        with pytest.raises(ValueError,match='RECEIVING_SIDE_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED'):
            api.open_selected_ordinary_marking_modal_source(holed,g,key)
        nfb = deepcopy(marked); nfb['nfb_config_submitted'] = True
        with pytest.raises(ValueError,match='RECEIVING_SIDE_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED'):
            api.open_selected_ordinary_marking_modal_source(nfb,g,key)
    multi = deepcopy(marked)
    multi['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(multi['receiving_layout'],set_index=0,bay_count=2)[0]
    with pytest.raises(ValueError,match='SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED'):
        api.require_existing_normal_owner_marking_route(multi,{'door':True},ordinary=True)
    assert api.require_existing_normal_owner_marking_route(multi,{'tail':True},ordinary=True) == ()
    # A one-sided physical replacement leaves the other side's original mark bound.
    original = deepcopy(bay(marked)['door_state']); removed = deepcopy(original)
    removed['inner_doors'][0]['included_frame_sides'].remove('left')
    def edit(snapshot, door):
        return {**snapshot,'receiving_layout':api.update_receiving_bay(snapshot['receiving_layout'],set_index=0,bay_index=0,door_state=door)}
    replacement = edit(edit(marked,removed),original)
    left,right = KEYS['left'],KEYS['right']
    assert receipt(replacement,left).owner_id != opened['left'].owner_id
    assert receipt(replacement,right).owner_id == opened['right'].owner_id
    assert api.project_operator_detached_root_marking_count(replacement) == 1
    fresh = api.open_selected_ordinary_marking_modal_source(replacement,g,left)
    assert fresh.source_sha256 == opened['left'].source_sha256
    with pytest.raises(ValueError,match='ROOT_MARKING_OWNER_STALE'):
        api.open_workspace_owner_marking_draft(replacement,opened['left'])
    with pytest.raises(ValueError,match='ROOT_MARKING_OWNER_STALE'):
        api.prepare_workspace_owner_marking_commit(replacement,drafts['left'],fresh,intents['left'])
    assert not api.open_workspace_owner_marking_draft(replacement,fresh).saved_marks
    assert api.open_workspace_owner_marking_draft(replacement,opened['right']).saved_marks == intents['right']
    assert api.read_workspace_marking_owner_record(replacement,opened['left'].owner_id)['features'] == intents['left']
    assert api.require_existing_normal_owner_marking_route(replacement,{'door':True},ordinary=True) == (right,)
    folder = tmp_path/'replaced'
    after = api.save_selected_resolved_manufacturing_dxf(replacement,g,{'door':True},folder,read_current_owner_source=lambda:(replacement,g))
    check(after[left],'left',0); check(after[right],'right',1)
    old = _bytes(folder)
    # Same owner but changed saved Bay stock must be rejected before Designer catches up.
    resize = deepcopy(replacement)
    resize['receiving_layout'] = api.update_receiving_bay(resize['receiving_layout'],set_index=0,bay_index=0,height=1700.)
    assert receipt(resize,right) == receipt(replacement,right)
    with pytest.raises(ValueError,match='ROOT_MARKING_SOURCE_STALE'):
        api.require_current_saved_upper_side_frame_occupant(replacement,resize,part_key=right,expected_owner=opened['right'].owner_id)
    assert _bytes(folder)==old
    print('left-only replacement: old mark detached, right stays bound and exports; invalid stock/hole/NFB/legacy/multiBay rejected',old)


def test_side_native_main_display_refresh_and_owner_retirement(actual_sources, tmp_path, monkeypatch):
    """Native mesh pick, live ink refresh and active-owner 2D/3D/DXF parity.

    The independently verified b82ee779 probe is carried by this existing
    whole-file CI selector. Only the CLI setup is replaced by pytest fixtures.
    """
    import numpy as np
    from matplotlib.backend_bases import MouseEvent, MouseButton
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from gui_modules.application.door_layout_host_adapter import _commit_main_door_grid_edit
    from gui import Phase6PrimaryApplication
    import fold_designer_bridge as bridge

    out = tmp_path
    mp = monkeypatch; errors = _dialogs(mp); failures = []
    root=tk.Tk();root.geometry('1400x900+0+0');host=Phase6PrimaryApplication(root)
    def pump(): root.update_idletasks();root.update();root.update_idletasks();root.update()
    def check(name, cond, detail=None):
        print(name,'PASS' if cond else 'FAIL',detail,flush=True)
        if not cond: failures.append(name)
    def snap(): return current_workspace_marking_source(app,host=host)
    def geom(): return app._phase6_resolve_manufacturing_geometry()
    def amber(): return tuple(tuple(zip(*l.get_data_3d())) for l in app.renderer.ax3d.lines if l.get_color()=='#f59e0b')
    def pick(key):
        app.activate_part(key);pump();view=app.final_scene_view;ax=view.renderer.ax3d;canvas=view.renderer.canvas
        assert app._phase6_3d_display_mode=='single'
        ax.view_init(elev=80,azim=-90);canvas.draw()
        artists=[(a,k) for a,k in view._hole_pick_artists if a.get_visible() and a.axes is ax]
        assert len(artists)==1 and artists[0][1]==key,artists
        a=artists[0][0];bbox=ax.bbox;event=None
        for yy in np.linspace(bbox.y0+2,bbox.y1-2,53):
            for xx in np.linspace(bbox.x0+2,bbox.x1-2,53):
                e=MouseEvent('button_press_event',canvas,float(xx),float(yy),button=MouseButton.LEFT,dblclick=True)
                if e.inaxes is ax and a.contains(e)[0]:event=e;break
            if event is not None:break
        assert event is not None,f'no true mesh hit {key}'
        assert view.on_hole_mesh_double_click(event)==key
        pump();assert not errors,errors
        print('native mesh pick',key,event.x,event.y,flush=True)
        w=host.last_unified_hole_editor
        bs=[b for b in w._hole_header_fullscreen.master.winfo_children() if isinstance(b,tk.Button) and b.cget('text')=='打標']
        assert len(bs)==1;bs[0].invoke();pump();assert not errors,errors
        w=host.last_unified_hole_editor;f=w._manual_marking_place
        s=dict(zip(f.__code__.co_freevars,(c.cell_contents for c in f.__closure__)))['s']
        assert s.manual_marking_draft.part_key==key
        return w,s
    def draw(w,s,length,angle):
        p=s.manual_marking_draft.context.render_data.material.representative_point()
        s.manual_mark_length.set(str(length));s.manual_mark_angle.set(str(angle));w._manual_marking_controls[0].invoke()
        x,y=s.canvas_view.transform.world_to_canvas(Vec2(p.x,p.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y));pump()
        assert len(tuple(f for f in s.live_context.feature_list if api.is_manual_mark(f)))==1
        _actual_editor_confirm(w);pump();assert not errors and not w.winfo_exists(),errors
    def expected(key):
        g=geom();stock=g.part(key).render_data;ev=api.read_verified_owner_marking_candidate(snap(),g,key)
        r=bridge._phase6_final_scene_view_request(app);assert r.part_key==key,r.part_key
        check(key+' request ink',tuple(r.render_data.scene.primitives)==(*stock.scene.primitives,*ev.ink),r.render_data.metadata.get(api.OWNER_MARKING_VIEW_DIAGNOSTIC))
        mesh=api.project_independent_part_view_mesh(key,stock,x_profile=r.x_profile,y_profile=r.y_profile,thickness=r.thickness)
        paths,warn=api.project_checked_owner_marking_standalone_paths(r.render_data.scene,mesh);ps=tuple(path for layer,path in paths if layer=='MARKING')
        check(key+' surface paths',warn is None and len(ps)==1,(warn,ps))
        check(key+' actual refreshed mesh',tuple(app.final_scene_view.last_cutting_mesh)==tuple(mesh.triangles))
        check(key+' actual refreshed ink',amber()==ps,(amber(),ps))
        app.renderer.canvas.draw();app.renderer.canvas.figure.savefig(out/(key.split(':')[-1]+'.png'))
        return ev,ps
    def two_d(key):
        bridge._phase6_show_corner_data(app);bridge._phase6_select_corner_data_part(app,key);pump()
        return tuple(p for p in bridge._phase6_corner_data_unfold_projection_for_key(app,key).render_data.scene.primitives if p.layer=='MARKING')
    try:
        p = write_project(out / 'input.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': actual_sources[0][0]})
        app=host.load_phase6_project(p,open_designer=True);pump();assert not errors,errors
        owners={};ink={};paths={}
        for side,length,angle in [('left',5,0),('right',7,90)]:
            key=KEYS[side];w,s=pick(key);owners[side]=s.manual_marking_draft.owner_id;draw(w,s,length,angle)
            ev,paths[side]=expected(key);ink[side]=ev.ink;check(key+' 2D source',two_d(key)==ev.ink,ev.ink)
        assert owners['left']!=owners['right'] and ink['left']!=ink['right']
        save=out/'marked.p6fold';mp.setattr(filedialog,'asksaveasfilename',lambda **kw:str(save));assert host.save_phase6_project_as()
        app=host.load_phase6_project(save,open_designer=True);pump();assert not errors,errors
        for side,key in KEYS.items():
            app.activate_part(key);pump();ev,ps=expected(key);check(key+' reopen identity',ev.ink==ink[side] and ps==paths[side])
        folder=out/'selected';folder.mkdir(exist_ok=True);mp.setattr(filedialog,'askdirectory',lambda **kw:str(folder))
        for name in ('export_z_var','export_head_var','export_tail_var','export_door_var','export_base_plate_var','export_ib_var','export_ib_door_var'): getattr(host,name).set(name=='export_door_var')
        bridge._phase6_composition(app).export_selected_dxf_from_3d();pump();assert not errors,errors
        for side,key in KEYS.items():
            matches=[];wanted=tuple((v.x,v.y) for v in ink[side][0].points)
            for f in folder.glob('*.dxf'):
                d=ezdxf.readfile(f);assert d.header['$INSUNITS']==4 and not d.audit().errors
                for e in d.modelspace().query('LWPOLYLINE[layer=="MARKING"]'):
                    actual=tuple(tuple(float(v) for v in row) for row in e.get_points('xy'))
                    if actual==wanted:matches.append((f.name,actual))
            check(side+' DXF UV identity',len(matches)==1,matches)
        original=deepcopy(host.receiving_inner_doors);removed=deepcopy(original);removed[0]['included_frame_sides'].remove('left')
        for rows in (removed,original):
            host.receiving_inner_doors=rows
            _commit_main_door_grid_edit(host)
            host._derived_cache_owner.invalidate('geometry')
            host._phase6_update_scheduler.mark_dirty('inner_door')
        cur={**snap(), **host.workspace_controller.workspace_snapshot(), 'model':host.baseline_var.get()}
        print('Main owners before scheduler flush',[(k,api.resolve_saved_upper_side_frame_occupant(cur,k)) for k in KEYS.values()],flush=True)
        host._phase6_update_scheduler.flush_now();pump()
        for side,key in KEYS.items():
            app.activate_part(key);pump();cur={**snap(), **host.workspace_controller.workspace_snapshot(), 'model':host.baseline_var.get()};new=api.resolve_saved_upper_side_frame_occupant(cur,key)
            check(side+' Main replacement owner',(new!=owners[side]) if side=='left' else new==owners[side],(owners[side],new))
            check(side+' 3D after replacement',amber()==(() if side=='left' else paths[side]),amber())
            check(side+' 2D after replacement',two_d(key)==(() if side=='left' else ink[side]))
        print('FAILURES',failures,flush=True);assert not failures,failures
    finally: root.destroy()



@pytest.mark.parametrize("donor_part, donor_label", [("door", "門板"), ("base_plate", "底板")])
def test_native_ordinary_to_left_side_frame_copy(tmp_path, monkeypatch, donor_part, donor_label, caplog):
    _native_ordinary_to_side_frame_copy(tmp_path, monkeypatch, donor_part, donor_label, "left", "line", caplog)


@pytest.mark.parametrize("donor_part, donor_label, shape", [("door", "門板", "line"), ("base_plate", "底板", "group")])
def test_native_ordinary_to_right_side_frame_copy(tmp_path, monkeypatch, donor_part, donor_label, shape, caplog):
    _native_ordinary_to_side_frame_copy(tmp_path, monkeypatch, donor_part, donor_label, "right", shape, caplog)


def test_native_ordinary_copy_to_explicit_bay2_left_side_frame(
    tmp_path, monkeypatch,
):
    """A saved normal donor can target only the explicitly selected Bay2 owner."""
    from copy import deepcopy
    from hashlib import sha256
    from tkinter import simpledialog
    from ae_engine.receiving_upper_inner_side_frame_owner import (
        open_receiving_upper_side_frame_owner_receipt,
    )
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from gui import Phase6PrimaryApplication
    from phase6_receiving_modes import fresh_receiving_mode
    from tests.test_issue3414_selected_side_frame_marking import (
        _entity_signature, _main_export, _open_marking, _save_as, _select_main_bay,
    )

    key = KEYS["left"]
    errors = _dialogs(monkeypatch)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        def copy_to_target(editor, state, *, dy=0):
            monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(donor_path))
            monkeypatch.setattr(simpledialog, "askstring", lambda *a, **kw: "門板")
            state.manual_mark_copy_button.invoke()
            root.update()
            status = state.manual_mark_status.cget("text")
            assert "點選目標" in status, status
            point = state.manual_marking_draft.context.render_data.material.representative_point()
            x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y + dy))
            host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
            root.update()
            copies = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
            assert copies
            return copies[-1]

        # Save a real ordinary Door donor through Main, with exactly one verified line.
        donor_input = Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold"
        load(donor_input)
        donor_seed, _ = _save_as(host, monkeypatch, tmp_path, "donor-seed")
        load(donor_seed)
        host.fold_designer_app.activate_part("door")
        root.update()
        host.open_part_hole_editor("door")
        root.update()
        donor_editor = host.last_unified_hole_editor
        place = donor_editor._manual_marking_place
        closure = dict(zip(
            place.__code__.co_freevars,
            (cell.cell_contents for cell in place.__closure__),
        ))
        donor_state = closure["s"]
        assert donor_state.manual_marking_draft.output_capability == "verified_normal"
        donor_state.manual_mark_length.set("5")
        donor_state.manual_mark_angle.set("0")
        donor_editor._manual_marking_controls[0].invoke()
        point = donor_state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = donor_state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        donor_marks = tuple(f for f in donor_state.live_context.feature_list if api.is_manual_mark(f))
        assert len(donor_marks) == 1
        _actual_editor_confirm(donor_editor)
        root.update()
        assert not errors and not donor_editor.winfo_exists(), errors
        donor_path, donor_snapshot = _save_as(host, monkeypatch, tmp_path, "donor-marked")
        donor_bytes = donor_path.read_bytes()
        donor_source = dict(
            source_snapshot=donor_snapshot, source_project_path=donor_path,
            source_project_sha256=sha256(donor_bytes).hexdigest(), source_part_key="door",
            resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,
        )
        donor_groups = api.list_saved_endcap_marking_copy_candidates(donor_source)
        assert len(donor_groups) == 1 and donor_groups[0][1] == "line"
        donor_group_id = donor_groups[0][0]

        # Save/reopen a real two-Bay target, then explicitly select Bay2 in Main.
        single = fresh_receiving_mode(
            "set_bay", {"w": 800, "h": 1600, "d": 350}, thickness=2,
        )
        layout, _removed = api.resize_receiving_operator_topology_with_removed_ids(
            single["receiving_layout"], set_index=0, bay_count=2,
        )
        seed = write_project(tmp_path / "two-bay-seed.p6fold", {
            "schema": PROJECT_SCHEMA, "snapshot": {**single, "receiving_layout": layout},
        })
        load(seed)
        target_path, target_snapshot = _save_as(host, monkeypatch, tmp_path, "target-two-bay")
        load(target_path)
        owners = tuple(
            open_receiving_upper_side_frame_owner_receipt(
                target_snapshot, key, set_index=0, bay_index=i,
            ) for i in (0, 1)
        )
        assert owners[0].part_key == owners[1].part_key == key
        assert owners[0].set_id == owners[1].set_id and owners[0].bay_id != owners[1].bay_id
        assert owners[0].owner_id != owners[1].owner_id
        _select_main_bay(host, root, 1)
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        live = current_workspace_marking_source(host.fold_designer_app, host=host)
        assert api.select_saved_selected_left_side_frame_marking_owner(live) == owners[1]

        # Keep true Main DXFs and their mtimes for both cancel and failure checks.
        before = _main_export(host, root, monkeypatch, tmp_path / "baseline-dxfs")
        assert len(before) == 14
        protected_dir = tmp_path / "protected-dxfs"
        protected_dir.mkdir()
        for path in before.values():
            protected = protected_dir / path.name
            protected.write_bytes(path.read_bytes())
            os.utime(protected, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns))
        old_manifest = _bytes(protected_dir)
        target_bytes = target_path.read_bytes()
        target_workspace = deepcopy(host.fold_designer_app.designer_workspace.snapshot())

        # Cancel after a copy is placed: no saved project, workspace or DXF changes.
        editor, state = _open_marking(host, root, key, errors)
        assert state.manual_marking_draft.owner_id == owners[1].owner_id
        assert state.manual_mark_copy_button.winfo_ismapped()
        copy_to_target(editor, state)
        _button(editor, "取消全部").invoke()
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        assert target_path.read_bytes() == target_bytes
        assert host.fold_designer_app.designer_workspace.snapshot() == target_workspace
        assert _bytes(protected_dir) == old_manifest

        # A fresh editor can copy the same donor. Late donor drift is still atomic.
        editor, state = _open_marking(host, root, key, errors)
        assert state.manual_marking_draft.owner_id == owners[1].owner_id
        copied = copy_to_target(editor, state)
        donor_path.write_bytes(donor_bytes + b"\n")
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists()
        assert ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors, errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert target_path.read_bytes() == target_bytes and _bytes(protected_dir) == old_manifest
        errors.clear()
        donor_path.write_bytes(donor_bytes)
        _actual_editor_confirm(editor)
        root.update()
        assert not errors and not editor.winfo_exists(), errors

        marked_path, _ = _save_as(host, monkeypatch, tmp_path, "marked-bay2")
        marked_bytes = marked_path.read_bytes()
        load(marked_path)
        marked_snapshot = read_project(marked_path)["snapshot"]
        final_owners = tuple(
            open_receiving_upper_side_frame_owner_receipt(
                marked_snapshot, key, set_index=0, bay_index=i,
            ) for i in (0, 1)
        )
        assert final_owners == owners
        assert api.read_workspace_marking_owner_record(
            marked_snapshot, owners[1].owner_id,
        )["features"] == (copied,)
        assert api.read_workspace_marking_owner_record(marked_snapshot, owners[0].owner_id) is None

        # The actual Main DXF writer updates only the selected physical Bay2 target.
        after = _main_export(host, root, monkeypatch, protected_dir)
        assert not errors and set(after) == set(before)
        bay_name = owners[1].bay_id.replace(":", "_")
        target_name = next(
            name for name in after
            if f"__{bay_name}__inner_door_upper_left_frame.dxf" in name
        )
        for name in sorted(before):
            old_doc, new_doc = ezdxf.readfile(before[name]), ezdxf.readfile(after[name])
            assert old_doc.header["$INSUNITS"] == new_doc.header["$INSUNITS"] == 4
            assert not old_doc.audit().errors and not new_doc.audit().errors
            if name == target_name:
                assert _raw(before[name], {"CUTTING", "BEND", "BLIND_HOLE"}) == _raw(
                    after[name], {"CUTTING", "BEND", "BLIND_HOLE"},
                )
                additions = list(_raw(after[name], {"MARKING"}))
                for row in _raw(before[name], {"MARKING"}):
                    additions.remove(row)
                assert len(additions) == 1 and additions[0][0] == "LWPOLYLINE"
            else:
                assert _entity_signature(before[name]) == _entity_signature(after[name]), name
        dxf_manifest = _bytes(protected_dir)
        assert dxf_manifest != old_manifest and marked_path.read_bytes() == marked_bytes

        # The public Engine transaction stays bound to Bay2 after Save/Open.
        _select_main_bay(host, root, 1)
        live_bay2 = current_workspace_marking_source(host.fold_designer_app, host=host)
        target_opened, _draft = api.open_selected_side_frame_marking_draft(live_bay2, owners[1])
        target_binding = dict(
            target_snapshot=marked_snapshot, target_project_path=marked_path,
            target_project_sha256=sha256(marked_bytes).hexdigest(), target_part_key=key,
            target_live_snapshot=live_bay2,
            target_live_geometry=host.fold_designer_app._phase6_resolve_manufacturing_geometry(),
            target_opened_receipt=target_opened,
            resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,
        )
        assert api.verify_saved_endcap_marking_copy(
            source_group_id=donor_group_id, source=donor_source, target=target_binding,
        )[1].owner_id == owners[1].owner_id

        # A Main selection switch to the same-named Bay1 fails closed; no old file changes.
        _select_main_bay(host, root, 0)
        live_bay1 = current_workspace_marking_source(host.fold_designer_app, host=host)
        with pytest.raises(ValueError, match="MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED"):
            api.verify_saved_endcap_marking_copy(
                source_group_id=donor_group_id, source=donor_source,
                target={**target_binding, "target_live_snapshot": live_bay1},
            )
        assert marked_path.read_bytes() == marked_bytes and _bytes(protected_dir) == dxf_manifest

        # A hole introduced in the selected target's live source is also rejected.
        _select_main_bay(host, root, 1)
        live_bay2 = current_workspace_marking_source(host.fold_designer_app, host=host)
        holed = deepcopy(live_bay2)
        part_features = dict(holed.get("part_features") or {})
        part_features[key] = [CircleFeature(5., FeatureAnchor.PANEL_CENTER, Vec2(0, 0))]
        holed["part_features"] = part_features
        with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED"):
            api.verify_saved_endcap_marking_copy(
                source_group_id=donor_group_id, source=donor_source,
                target={**target_binding, "target_live_snapshot": holed},
            )
        assert marked_path.read_bytes() == marked_bytes and _bytes(protected_dir) == dxf_manifest
    finally:
        root.destroy()


def _native_ordinary_to_side_frame_copy(tmp_path, monkeypatch, donor_part, donor_label, side, shape, caplog):
    """Existing saved-copy editor, explicit destination and real selected DXFs."""
    from hashlib import sha256
    from tkinter import simpledialog
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from gui_modules.application.door_layout_host_adapter import _commit_main_door_grid_edit

    key = KEYS[side]
    other_side = 'right' if side == 'left' else 'left'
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
            if part in KEYS.values():
                _button(window, '打標').invoke()
                root.update()
                window = host.last_unified_hole_editor
            cb = window._manual_marking_place
            state = dict(zip(cb.__code__.co_freevars, (c.cell_contents for c in cb.__closure__)))['s']
            assert state.manual_marking_draft.output_capability == 'verified_normal'
            return window, state

        def click(state, dy=0):
            point = state.manual_marking_draft.context.render_data.material.representative_point()
            x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y + dy))
            host.last_hole_editor_canvas.event_generate('<Button-1>', x=round(x), y=round(y))
            root.update()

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
        check(before[key], side, 0)
        old = _bytes(tmp_path / 'before')
        window, state = editor(key)
        opened = state.manual_marking_draft
        assert state.manual_mark_copy_button.winfo_ismapped(), f'verified {side} side frame copy control hidden'
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(donor))
        monkeypatch.setattr(simpledialog, 'askstring', lambda *a, **kw: donor_label)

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
        assert api.resolve_saved_upper_side_frame_occupant(fs, key) == opened.owner_id
        assert api.read_workspace_marking_owner_record(fs, opened.owner_id)['features'] == (copied,)
        s, g = current()
        after = api.save_selected_resolved_manufacturing_dxf(
            s, g, {'door': True}, tmp_path / 'after', read_current_owner_source=current,
        )
        check(after[key], side, 1 if shape == 'line' else len(copied.layered_profiles))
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
        removed[0]['included_frame_sides'].remove(side)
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
            "RECEIVING_SIDE_FRAME_OWNER_STALE": "受電箱內門側框已變更。請重新選擇側框並開啟繪圖區。",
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
        assert api.resolve_saved_upper_side_frame_occupant(rs, KEYS[other_side]) == api.resolve_saved_upper_side_frame_occupant(fs, KEYS[other_side])
        assert not api.open_workspace_owner_marking_draft(s, fresh).saved_marks
        source = dict(source_snapshot=ds, source_project_path=donor,
                      source_project_sha256=sha256(donor_bytes).hexdigest(), source_part_key=donor_part,
                      resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
        choice = api.list_saved_endcap_marking_copy_candidates(source)[0][0]
        binding = dict(target_snapshot=rs, target_project_path=rebound,
                       target_project_sha256=sha256(rebound.read_bytes()).hexdigest(), target_part_key=key,
                       target_live_snapshot=s, target_live_geometry=g,
                       resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
        with pytest.raises(ValueError, match='MANUAL_COPY_TARGET_(?:EDITOR_SESSION_STALE|LIVE_OWNER_CHANGED)'):
            api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                                               target={**binding, 'target_opened_receipt': opened})
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                                           target={**binding, 'target_opened_receipt': fresh})
        # A receipt for this side cannot authorize the other side, another donor kind,
        # a versioned donor, or unverified destination stock.
        for bad_source in ({**source, 'source_part_key': 'head'},
                           {**source, 'source_part_key': 'custom:17'},
                           {**source, 'source_version_id': 'other'}):
            with pytest.raises(ValueError):
                api.verify_saved_endcap_marking_copy(source_group_id=choice, source=bad_source,
                                                     target={**binding, 'target_opened_receipt': fresh})
        with pytest.raises(ValueError, match='MANUAL_COPY_TARGET_EDITOR_SESSION_STALE'):
            api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                                               target={**binding, 'target_part_key': KEYS[other_side], 'target_opened_receipt': fresh})
        multi = deepcopy(s)
        multi['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(
            multi['receiving_layout'], set_index=0, bay_count=2)[0]
        # An explicit stable Set/Bay owner remains eligible when another Bay is
        # added; quantity mode and submitted NFB remain outside this route.
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                                             target={**binding, 'target_live_snapshot': multi,
                                                     'target_opened_receipt': fresh})
        for invalid in ({**s, 'active_mode': 'quantity'}, {**s, 'nfb_config_submitted': True}):
            with pytest.raises(ValueError):
                api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
                    target={**binding, 'target_live_snapshot': invalid, 'target_opened_receipt': fresh})
        assert final.read_bytes() == final_bytes and _bytes(tmp_path / 'before') == old
        assert _bytes(tmp_path / 'after') == after_files and donor.read_bytes() == donor_bytes
        print('same stock, distinct owner; stale opened receipt rejected', opened.owner_id, fresh.owner_id, flush=True)
    finally:
        root.destroy()
