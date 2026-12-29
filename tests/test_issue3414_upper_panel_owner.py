"""Upper panel identity must survive persistence but not physical replacement."""
from copy import deepcopy
from pathlib import Path
from collections import Counter

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.contracts import ResolvedManufacturingGeometry, ResolvedManufacturingPart
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project

KEY = 'inner_door:upper:panel'
DIMS = {'w': 800., 'h': 1600., 'd': 350.}


def saved(tmp_path, name, source):
    path = write_project(tmp_path / (name + '.p6fold'), {'schema': PROJECT_SCHEMA, 'snapshot': source})
    return read_project(path)['snapshot']


def bay(s, i=0):
    return s['receiving_layout']['sets'][0]['bays'][i]


def physical(s, i=0):
    source = api.project_receiving_bay_legacy_aliases(s, set_index=0, bay_index=i)
    return api.resolve_inner_door_hole_editor_context(source, KEY).render


def test_distinct_real_panels_require_independent_persisted_identity(tmp_path):
    first = saved(tmp_path, 'first', api.fresh_receiving_mode('set_bay', DIMS, thickness=2.))
    other = saved(tmp_path, 'other', api.fresh_receiving_mode('set_bay', DIMS, thickness=2.))
    a, b = physical(first), physical(other)
    assert a.scene == b.scene and a.material.equals(b.material)
    g = ResolvedManufacturingGeometry((ResolvedManufacturingPart(KEY, a),))
    path = api.save_selected_resolved_manufacturing_dxf(first, g, {'door': True}, tmp_path / 'ordinary')[KEY]
    doc = ezdxf.readfile(path)
    assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    assert api.verify_saved_part_render_data_dxf(a, path).ok
    print('same upper key/geometry across projects; ordinary DXF', Counter(e.dxf.layer for e in doc.modelspace()))
    assert bay(first).get('upper_inner_panel_occupancy'), 'actual upper panel lacks persistent occupant'
    assert bay(first)['upper_inner_panel_occupancy'] != bay(other)['upper_inner_panel_occupancy']


def receipt(s, i=0, expected=None):
    return api.open_receiving_upper_inner_panel_owner_receipt(
        s, KEY, set_index=0, bay_index=i, expected=expected)


def fresh():
    return api.fresh_receiving_mode('set_bay', DIMS, thickness=2.)


def replace_door(s, door, i=0):
    return {**s, 'receiving_layout': api.update_receiving_bay(
        s['receiving_layout'], set_index=0, bay_index=i, door_state=door)}


def test_save_as_and_committed_remove_recreate(tmp_path):
    source = saved(tmp_path, 'original', fresh())
    opened = receipt(source)
    original = deepcopy(bay(source)['door_state'])
    assert receipt(saved(tmp_path, 'alias', source), expected=opened) == opened
    removed = replace_door(source, {**original, 'inner_doors': []})
    removed = saved(tmp_path, 'removed', removed)
    with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_STALE'):
        receipt(removed, expected=opened)
    recreated = saved(tmp_path, 'recreated', replace_door(removed, original))
    new = receipt(recreated)
    assert new.bay_id == opened.bay_id and new.part_key == opened.part_key
    assert new.owner_id != opened.owner_id
    assert physical(source).scene == physical(recreated).scene
    with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_STALE'):
        receipt(recreated, expected=opened)
    assert receipt(saved(tmp_path, 'recreated_alias', recreated), expected=new) == new
    print('same physical scene, old/new occupant:', opened.owner_id, new.owner_id)


def test_other_bay_never_borrows_owner(tmp_path):
    source = fresh()
    a = receipt(source)
    source['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(
        source['receiving_layout'], set_index=0, bay_count=2)[0]
    source = saved(tmp_path, 'two_bays', source)
    b = receipt(source, 1)
    assert a.owner_id != b.owner_id and a.bay_id != b.bay_id
    assert a.part_key == b.part_key and physical(source).scene == physical(source, 1).scene
    with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_STALE'):
        receipt(source, 1, expected=a)
    original = deepcopy(bay(source, 1)['door_state'])
    recreated = replace_door(replace_door(source, {**original, 'inner_doors': []}, 1), original, 1)
    assert receipt(recreated, expected=a) == a
    assert receipt(recreated, 1).owner_id != b.owner_id
    duplicate = deepcopy(source)
    bay(duplicate, 1)['upper_inner_panel_occupancy'] = deepcopy(bay(duplicate)['upper_inner_panel_occupancy'])
    with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_DUPLICATE'):
        receipt(duplicate, 1)
    print('identical panel key and scene in different Bays:', a.bay_id, b.bay_id)


def test_legacy_and_passive_projection_do_not_mint(tmp_path):
    source = fresh()
    original = deepcopy(bay(source)['door_state'])
    legacy = deepcopy(source)
    bay(legacy).pop('upper_inner_panel_occupancy')
    legacy = saved(tmp_path, 'legacy', legacy)
    for state in (legacy, replace_door(replace_door(legacy, {**original, 'inner_doors': []}), original)):
        assert 'upper_inner_panel_occupancy' not in bay(state)
        with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_REQUIRED'):
            receipt(state)
    removed = replace_door(source, {**original, 'inner_doors': []})
    projected = api.project_receiving_single_bay_door_controls({**removed, **original})
    assert projected['sets'][0]['bays'][0]['upper_inner_panel_occupancy'] is None
    committed = api.commit_receiving_single_bay_door_controls({**removed, **original})
    assert receipt({**removed, 'receiving_layout': committed}).owner_id != receipt(source).owner_id
    quantity = api.fresh_receiving_mode('quantity', DIMS, thickness=2.)
    with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_SCOPE_UNSUPPORTED'):
        receipt(quantity)
    # Ordinary DXF eligibility is independent of this new identity.
    g = ResolvedManufacturingGeometry((ResolvedManufacturingPart(KEY, physical(legacy)),))
    out = api.save_selected_resolved_manufacturing_dxf(legacy, g, {'door': True}, tmp_path / 'legacy_out')[KEY]
    assert api.verify_saved_part_render_data_dxf(physical(legacy), out).ok
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_'):
        api.open_selected_ordinary_marking_modal_source(legacy, g, KEY)


def test_native_checkbox_commits_retirement_before_idle(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import messagebox
    from gui import BoxCalculatorGUI
    root = tk.Tk()
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **k: True)
    try:
        host = BoxCalculatorGUI(root)
        path = write_project(tmp_path / 'native.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': fresh()})
        host.load_phase6_project(path, open_designer=True)
        root.update()
        def current():
            return {**host.workspace_controller.workspace_snapshot(), 'model': '受電箱', 'active_mode': 'set_bay'}
        old = receipt(current())
        host.door_layout_inner_door_vars['0:0'].set(False)
        assert host._commit_receiving_inner_door_checkbox('0:0') is False
        with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_STALE'):
            receipt(current(), expected=old)
        host.door_layout_inner_door_vars['0:0'].set(True)
        assert host._commit_receiving_inner_door_checkbox('0:0') is True
        new = receipt(current())
        assert new.owner_id != old.owner_id
        assert not errors
        print('actual Main checkbox, before Tk idle:', old.owner_id, '->', new.owner_id)
    finally:
        root.destroy()


# Reuse the real Main Save As/Open fixture, not its C-specific tests.
from tests.test_issue3414_saved_c_divider_source import actual_sources


def test_actual_saved_upper_panel_matches_primary(actual_sources, tmp_path):
    from ae_engine.manufacturing_scene_access import owner_render_data
    from ae_engine.sheetmetal_geometry import Vec2
    for snap, _, geom in actual_sources:
        owner = receipt(snap)
        ctx = api.resolve_inner_door_hole_editor_context(api.project_receiving_bay_legacy_aliases(snap, set_index=0, bay_index=0), KEY)
        render = owner_render_data(geom, KEY)
        assert ctx.render.scene == render.scene
        assert ctx.render.material.equals(render.material)
        assert ctx.render.unfolded_topology == render.unfolded_topology
        assert ctx.render.fold_guides == render.fold_guides
        bound_owner, preview = api.require_saved_receiving_upper_panel_source(snap, geom, KEY, expected_owner=owner)
        assert bound_owner == owner and preview.selected_key == KEY
        # A real stroke is valid on the same certified face but the preview
        # API neither persists nor grants normal marking output.
        ink = api.project_selected_physical_marking_preview(preview, midpoint=Vec2(ctx.panel.unfolded_width / 2, ctx.panel.unfolded_height / 2), length=5., angle_deg=0.)
        assert len(ink) == 1
        path = tmp_path / f"upper_{snap['w']}.dxf"
        api.save_part_render_data_dxf(render, path, verify_reopen=True)
        doc = ezdxf.readfile(path)
        assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
        assert Counter(e.dxf.layer for e in doc.modelspace()) == {'CUTTING': 1, 'BEND': 4}
        assert api.verify_saved_part_render_data_dxf(ctx.render, path).ok
        print('true Main saved W', snap['w'], owner.owner_id, 'panel', ctx.panel.width, ctx.panel.height, 'mm; DXF 1/4')


def test_saved_upper_source_rejects_foreign_geometry_and_retired_owner(actual_sources):
    (a, _, ga), (b, _, gb) = actual_sources
    opened = receipt(a)
    with pytest.raises(ValueError, match='UPPER_PANEL_SAVED_SOURCE_MISMATCH'):
        api.require_saved_receiving_upper_panel_source(a, gb, KEY, expected_owner=opened)
    with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_STALE'):
        api.require_saved_receiving_upper_panel_source(b, gb, KEY, expected_owner=opened)
    original = deepcopy(bay(a)['door_state'])
    replaced = replace_door(replace_door(a, {**original, 'inner_doors': []}), original)
    with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_STALE'):
        api.require_saved_receiving_upper_panel_source(replaced, ga, KEY, expected_owner=opened)
    assert api.require_saved_receiving_upper_panel_source(replaced, ga, KEY, expected_owner=receipt(replaced))[0] == receipt(replaced)
    missing = deepcopy(a)
    missing.pop('door_gap_w')
    with pytest.raises(ValueError, match='UPPER_PANEL_SAVED_SOURCE_REQUIRED'):
        api.require_saved_receiving_upper_panel_source(missing, ga, KEY, expected_owner=opened)


def test_upper_panel_owner_and_ink_survive_independent_lower_panel(tmp_path):
    """An added sibling is not removal/replacement of the real upper panel."""
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from ae_engine.sheetmetal_geometry import Vec2
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    source = saved(tmp_path, 'original', fresh())
    upper = KEY
    lower = 'inner_door:lower:panel'

    def inventory(snapshot, keys):
        projected = api.project_receiving_bay_legacy_aliases(snapshot, set_index=0, bay_index=0)
        return ResolvedManufacturingGeometry(tuple(
            ResolvedManufacturingPart(key, api.resolve_inner_door_hole_editor_context(projected, key).render)
            for key in keys))

    initial = inventory(source, (upper,))
    opened = api.open_selected_ordinary_marking_modal_source(source, initial, upper)
    draft = api.open_workspace_owner_marking_draft(source, opened)
    p = opened.context.render_data.material.representative_point()
    ink = api.create_physical_sheet_mark(opened, (), tool='line',
                                        midpoint=Vec2(p.x, p.y), length=5, angle_deg=0)
    update = api.prepare_workspace_owner_marking_commit(source, draft, opened, (ink,))
    source[api.ROOT_MARKING_STORE_KEY] = apply_workspace_owner_marking_commit(source, update, opened)
    source = saved(tmp_path, 'marked', source)
    previous = api.save_selected_resolved_manufacturing_dxf(
        source, initial, {'door': True}, tmp_path / 'before',
        read_current_owner_source=lambda: (source, initial))
    original_door = deepcopy(bay(source)['door_state'])
    both_door = deepcopy(original_door)
    both_door['inner_doors'].append({
        'stable_id': 'lower', 'cell_key': '0:1',
        'included_frame_sides': ['top', 'left', 'right']})
    both = saved(tmp_path, 'both', replace_door(source, both_door))
    after = inventory(both, (upper, lower))
    current = api.open_selected_ordinary_marking_modal_source(both, after, upper)
    assert current.owner_id == opened.owner_id
    assert current.source_sha256 == opened.source_sha256
    assert api.open_workspace_owner_marking_draft(both, current).saved_marks == (ink,)
    assert api.project_operator_detached_root_marking_count(both) == 0
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED'):
        api.open_selected_ordinary_marking_modal_source(both, after, lower)
    outputs = api.save_selected_resolved_manufacturing_dxf(
        both, after, {'door': True}, tmp_path/'after',
        read_current_owner_source=lambda: (both, after))
    assert set(outputs) == {upper, lower}
    for path in (*previous.values(), *outputs.values()):
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors
    layers = {'CUTTING', 'BEND', 'BLIND_HOLE', 'MARKING'}
    assert _raw(previous[upper], layers) == _raw(outputs[upper], layers)
    assert not _raw(outputs[lower], {'MARKING'})
    old = {key: Path(path).read_bytes() for key, path in outputs.items()}
    legacy = deepcopy(both)
    bay(legacy).pop('upper_inner_panel_occupancy')
    legacy = saved(tmp_path, 'legacy_both', legacy)
    assert 'upper_inner_panel_occupancy' not in bay(legacy)
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_DURABLE_OWNER_REQUIRED'):
        api.open_selected_ordinary_marking_modal_source(legacy, after, upper)
    resized = deepcopy(both)
    resized['receiving_layout'] = api.update_receiving_bay(
        both['receiving_layout'], set_index=0, bay_index=0, width=900.)
    assert receipt(resized).owner_id == opened.owner_id
    with pytest.raises(ValueError, match='RECEIVING_UPPER_PANEL_SAVED_SOURCE_MISMATCH'):
        api.open_selected_ordinary_marking_modal_source(resized, after, upper)
    with pytest.raises(ValueError, match='RECEIVING_UPPER_PANEL_SAVED_SOURCE_MISMATCH|ROOT_MARKING_SOURCE_STALE'):
        api.save_selected_resolved_manufacturing_dxf(
            both, after, {'door': True}, tmp_path/'after',
            read_current_owner_source=lambda: (resized, after))
    assert {key: Path(path).read_bytes() for key, path in outputs.items()} == old

    reverted = saved(tmp_path, 'reverted', replace_door(both, original_door))
    assert receipt(reverted).owner_id == opened.owner_id
    only_lower = {**both_door, 'inner_doors': [both_door['inner_doors'][1]]}
    removed = saved(tmp_path, 'removed_upper', replace_door(both, only_lower))
    with pytest.raises(ValueError, match='UPPER_PANEL_OWNER_STALE'):
        receipt(removed, expected=receipt(both))
    restored = saved(tmp_path, 'restored_upper', replace_door(removed, both_door))
    new = api.open_selected_ordinary_marking_modal_source(restored, inventory(restored, (upper, lower)), upper)
    assert new.owner_id != opened.owner_id
    assert not api.open_workspace_owner_marking_draft(restored, new).saved_marks


# The existing source fixture for a subsequent real Tk application closes its grab.
from tests.test_issue3414_saved_c_divider_marking import actual_sources as closed_actual_sources

@pytest.mark.requires_tk_display
def test_main_live_checkbox_add_lower_preserves_upper_marking(closed_actual_sources,tmp_path,monkeypatch):
    import tkinter as tk
    from gui import BoxCalculatorGUI
    from tkinter import filedialog
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from tests.test_issue3414_upper_panel_marking import _persist, _raw, _dialogs
    source,_,geom=closed_actual_sources[0]
    path=tmp_path/'marked.p6fold'
    marked,opened,_,_,mark=_persist(source,geom,path)
    errors=_dialogs(monkeypatch)
    root=tk.Tk();root.geometry('1400x900+0+0')
    try:
        host=BoxCalculatorGUI(root)
        def load(p):
            host.load_phase6_project(p,open_designer=True);root.update()
            assert not errors,errors
        def current():
            app=host.fold_designer_app
            return current_workspace_marking_source(app,host=host),app._phase6_resolve_manufacturing_geometry()
        def export(name):
            s,g=current()
            return api.save_selected_resolved_manufacturing_dxf(s,g,{'door':True},tmp_path/name,read_current_owner_source=current)
        def save(name):
            p=tmp_path/(name+'.p6fold')
            monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(p))
            assert host.save_phase6_project_as() and p.is_file()
            return p,read_project(p)['snapshot']
        load(path)
        old=export('before')
        assert '0:1' in host.door_layout_inner_door_vars
        host.door_layout_inner_door_vars['0:1'].set(True)
        assert host._commit_receiving_inner_door_checkbox('0:1') is True
        print('committed before idle',bay(host.workspace_controller.workspace_snapshot())['door_state']['inner_doors'])
        root.update()
        print('committed after idle',bay(host.workspace_controller.workspace_snapshot())['door_state']['inner_doors'])
        s,g=current()
        assert {row['cell_key'] for row in bay(s)['door_state']['inner_doors']}=={'0:0','0:1'}
        assert receipt(s).owner_id==opened.owner_id
        new=api.open_selected_ordinary_marking_modal_source(s,g,KEY)
        assert new.owner_id==opened.owner_id and new.source_sha256==opened.source_sha256
        assert api.open_workspace_owner_marking_draft(s,new).saved_marks==(mark,)
        live=export('live-before-save')
        p,both=save('with-lower')
        assert receipt(both).owner_id==opened.owner_id
        load(p)
        changed=export('after')
        lower='inner_door:lower:panel'
        assert lower in changed
        layers=set(['CUTTING','BEND','MARKING','BLIND_HOLE','DATUM'])
        assert _raw(old[KEY],layers)==_raw(changed[KEY],layers)
        assert not _raw(changed[lower],{'MARKING'})
        assert set(live)==set(changed)
        assert all(_raw(live[k],layers)==_raw(changed[k],layers) for k in live)
        for group in (old,live,changed):
            for key,path2 in group.items():
                doc=ezdxf.readfile(path2)
                assert doc.units==4 and not doc.audit().errors
                print(key,Counter(e.dxf.layer for e in doc.modelspace()))
        assert not errors, errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
def test_main_live_checkbox_rejects_divergent_designer_before_commit(closed_actual_sources,tmp_path,monkeypatch):
    import tkinter as tk
    from gui import BoxCalculatorGUI
    from tests.test_issue3414_upper_panel_marking import _persist, _dialogs
    source,_,geom=closed_actual_sources[0]
    path=tmp_path/'marked.p6fold'
    _persist(source,geom,path)
    old_bytes=path.read_bytes()
    errors=_dialogs(monkeypatch)
    root=tk.Tk()
    try:
        host=BoxCalculatorGUI(root)
        host.load_phase6_project(path,open_designer=True);root.update()
        app=host.fold_designer_app
        original=deepcopy(host.workspace_controller.workspace_snapshot())
        old_rows=deepcopy(host.receiving_inner_doors)
        assert app._phase6_input_snapshot['receiving_layout']==original['receiving_layout']
        changed=api.update_receiving_bay(original['receiving_layout'],set_index=0,bay_index=0,width=900.)
        app._phase6_input_snapshot['receiving_layout']=changed
        from fold_designer_bridge import _phase6_receiving_adapter
        _phase6_receiving_adapter(app,reset=True)
        old_designer=deepcopy(app._phase6_input_snapshot)
        host.door_layout_inner_door_vars['0:1'].set(True)
        with pytest.raises(ValueError,match='來源已變更'):
            host._commit_receiving_inner_door_checkbox('0:1')
        assert host.workspace_controller.workspace_snapshot()==original
        assert host.receiving_inner_doors==old_rows
        assert host.door_layout_inner_door_vars['0:1'].get() is False
        assert app._phase6_input_snapshot==old_designer
        assert path.read_bytes()==old_bytes
        assert not errors,errors
    finally: root.destroy()


@pytest.mark.requires_tk_display
def test_main_live_checkbox_rolls_back_failed_derived_refresh(closed_actual_sources,tmp_path,monkeypatch):
    import tkinter as tk
    from gui import BoxCalculatorGUI
    from tests.test_issue3414_upper_panel_marking import _persist, _dialogs
    source,_,geom=closed_actual_sources[0];p=tmp_path/'marked.p6fold';_persist(source,geom,p)
    raw=p.read_bytes();errors=_dialogs(monkeypatch);root=tk.Tk()
    try:
        host=BoxCalculatorGUI(root);host.load_phase6_project(p,open_designer=True);root.update()
        app=host.fold_designer_app
        original=deepcopy(host.workspace_controller.workspace_snapshot())
        old_source=deepcopy(app._phase6_input_snapshot)
        old_workspace=deepcopy(app.designer_workspace.snapshot())
        old_rows=deepcopy(host.receiving_inner_doors)
        dirty=app.designer_workspace.dirty
        import fold_designer_bridge as bridge
        def fail(*a,**kw):
            assert {r['cell_key'] for r in bay(host.workspace_controller.workspace_snapshot())['door_state']['inner_doors']}=={'0:0','0:1'}
            assert {r['cell_key'] for r in bay(app._phase6_input_snapshot)['door_state']['inner_doors']}=={'0:0','0:1'}
            raise ValueError("ACTUAL_REFRESH_FAILURE")
        monkeypatch.setattr(bridge,'_phase6_sync_authoritative_derived_parts',fail)
        host.door_layout_inner_door_vars['0:1'].set(True)
        with pytest.raises(ValueError,match="ACTUAL_REFRESH_FAILURE"):
            host._commit_receiving_inner_door_checkbox('0:1')
        assert host.workspace_controller.workspace_snapshot()==original
        assert app._phase6_input_snapshot==old_source
        assert app.designer_workspace.snapshot()==old_workspace
        assert app.designer_workspace.dirty==dirty
        assert host.receiving_inner_doors==old_rows
        assert host.door_layout_inner_door_vars['0:1'].get() is False
        assert p.read_bytes()==raw
    finally:root.destroy()
