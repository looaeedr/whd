"""Identity-only slice for the existing Receiving upper top frame (#3414)."""
from collections import Counter
from dataclasses import replace
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.contracts import ResolvedManufacturingGeometry, ResolvedManufacturingPart
from ae_engine.manufacturing_scene_access import owner_render_data
from ae_engine.receiving_upper_inner_top_frame_owner import resolve_saved_upper_top_frame_stock
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_saved_c_divider_source import actual_sources

KEY = 'inner_door:upper:top_frame'
FIELD = 'upper_inner_top_frame_occupancy'
DIMS = {'w': 800., 'h': 1600., 'd': 350.}


def fresh():
    return api.fresh_receiving_mode('set_bay', DIMS, thickness=2.)


def saved(tmp_path, name, source):
    path = write_project(tmp_path / (name + '.p6fold'), {'schema': PROJECT_SCHEMA, 'snapshot': source})
    return read_project(path)['snapshot']


def bay(source, index=0):
    return source['receiving_layout']['sets'][0]['bays'][index]


def receipt(source, index=0, expected=None):
    return api.open_receiving_upper_top_frame_owner_receipt(
        source, KEY, set_index=0, bay_index=index, expected=expected)


def edit(source, door, index=0):
    return {**source, 'receiving_layout': api.update_receiving_bay(
        source['receiving_layout'], set_index=0, bay_index=index, door_state=door)}


def test_top_frame_has_independent_persisted_identity(tmp_path):
    source = saved(tmp_path, 'first', fresh())
    assert bay(source).get(FIELD), 'upper top frame lacks independent persisted occupant'
    opened = receipt(source)
    assert opened.owner_id != bay(source)['upper_inner_panel_occupancy']['owner_id']
    assert receipt(saved(tmp_path, 'save_as', source), expected=opened) == opened
    assert receipt(saved(tmp_path, 'other', fresh())).owner_id != opened.owner_id
    door = deepcopy(bay(source)['door_state'])
    without_top = deepcopy(door)
    without_top['inner_doors'][0]['included_frame_sides'].remove('top')
    removed = saved(tmp_path, 'removed', edit(source, without_top))
    assert bay(removed)['upper_inner_panel_occupancy'] == bay(source)['upper_inner_panel_occupancy']
    with pytest.raises(ValueError, match='TOP_FRAME_OWNER_STALE'):
        receipt(removed, expected=opened)
    recreated = saved(tmp_path, 'recreated', edit(removed, door))
    new = receipt(recreated)
    assert (new.set_id, new.bay_id, new.part_key) == (opened.set_id, opened.bay_id, opened.part_key)
    assert new.owner_id != opened.owner_id
    with pytest.raises(ValueError, match='TOP_FRAME_OWNER_STALE'):
        receipt(recreated, expected=opened)
    assert receipt(saved(tmp_path, 'reopened', recreated), expected=new) == new
    print('same Bay and top-frame key, panel unaffected:', opened.owner_id, '->', new.owner_id)


def test_top_frame_bay_scope_and_legacy(tmp_path):
    source = fresh()
    first = receipt(source)
    source['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(
        source['receiving_layout'], set_index=0, bay_count=2)[0]
    source = saved(tmp_path, 'two_bays', source)
    second = receipt(source, 1)
    assert first.bay_id != second.bay_id and first.owner_id != second.owner_id
    with pytest.raises(ValueError, match='TOP_FRAME_OWNER_STALE'):
        receipt(source, 1, expected=first)
    duplicate = deepcopy(source)
    bay(duplicate, 1)[FIELD] = deepcopy(bay(duplicate)[FIELD])
    with pytest.raises(ValueError, match='TOP_FRAME_OWNER_DUPLICATE'):
        receipt(duplicate, 1)
    legacy = fresh()
    bay(legacy).pop(FIELD)
    legacy = saved(tmp_path, 'legacy', legacy)
    assert FIELD not in bay(legacy)
    with pytest.raises(ValueError, match='TOP_FRAME_OWNER_REQUIRED'):
        receipt(legacy)
    quantity = api.fresh_receiving_mode('quantity', DIMS, thickness=2.)
    with pytest.raises(ValueError, match='TOP_FRAME_OWNER_SCOPE_UNSUPPORTED'):
        receipt(quantity)
    print('independent Bay owners:', first.owner_id, second.owner_id)


def test_top_frame_passive_projection_never_mints(tmp_path):
    source = fresh()
    old = receipt(source)
    door = deepcopy(bay(source)['door_state'])
    removed = edit(source, {**door, 'inner_doors': []})
    projected = api.project_receiving_single_bay_door_controls({**removed, **door})
    assert projected['sets'][0]['bays'][0][FIELD] is None
    committed = api.commit_receiving_single_bay_door_controls({**removed, **door})
    new = receipt({**removed, 'receiving_layout': committed})
    assert old.owner_id != new.owner_id
    legacy = deepcopy(source)
    bay(legacy).pop(FIELD)
    recreated = edit(edit(legacy, {**door, 'inner_doors': []}), door)
    assert FIELD not in bay(saved(tmp_path, 'legacy_recreated', recreated))


def test_real_main_checkbox_retirement_and_same_stock_reopen(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import filedialog, messagebox
    from gui import BoxCalculatorGUI
    from tests.test_issue3414_saved_c_divider_source import full_request
    root = tk.Tk()
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    for name in ('showinfo', 'showwarning'):
        monkeypatch.setattr(messagebox, name, lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **k: True)
    try:
        host = BoxCalculatorGUI(root)
        input_path = write_project(tmp_path / 'native.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': fresh()})
        host.load_phase6_project(input_path, open_designer=True)
        root.update()
        first_path = tmp_path / 'first.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(first_path))
        assert host.save_phase6_project_as()
        host.load_phase6_project(first_path, open_designer=True)
        root.update()
        source = read_project(first_path)['snapshot']
        old = receipt(source)
        first = owner_render_data(api.resolve_manufacturing_request(full_request(host.fold_designer_app)).geometry, KEY)
        path = api.save_selected_resolved_manufacturing_dxf(source, ResolvedManufacturingGeometry((ResolvedManufacturingPart(KEY, first),)), {'door': True}, tmp_path / 'before')[KEY]
        path = Path(path)
        before = (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        def current():
            return {**host.workspace_controller.workspace_snapshot(), 'model': '受電箱', 'active_mode': 'set_bay'}
        host.door_layout_inner_door_vars['0:0'].set(False)
        assert host._commit_receiving_inner_door_checkbox('0:0') is False
        with pytest.raises(ValueError, match='TOP_FRAME_OWNER_STALE'):
            receipt(current(), expected=old)
        host.door_layout_inner_door_vars['0:0'].set(True)
        assert host._commit_receiving_inner_door_checkbox('0:0') is True
        new = receipt(current())
        assert new.owner_id != old.owner_id
        root.update()
        final_path = tmp_path / 'recreated.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(final_path))
        assert host.save_phase6_project_as()
        host.load_phase6_project(final_path, open_designer=True)
        root.update()
        reopened = read_project(final_path)['snapshot']
        assert receipt(reopened, expected=new) == new
        with pytest.raises(ValueError, match='TOP_FRAME_OWNER_STALE'):
            receipt(reopened, expected=old)
        last = owner_render_data(api.resolve_manufacturing_request(full_request(host.fold_designer_app)).geometry, KEY)
        assert first.scene == last.scene and first.material.equals(last.material)
        assert first.fold_guides == last.fold_guides and first.unfolded_topology == last.unfolded_topology
        assert (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) == before
        assert api.verify_saved_part_render_data_dxf(last, path).ok
        assert not errors
        print('real Main removed and recreated same stock:', old.owner_id, '->', new.owner_id, 'old DXF unchanged', before)
    finally:
        root.destroy()


def test_real_main_save_open_top_frame_original_dxf(actual_sources, tmp_path):
    for snapshot, _, geometry in actual_sources:
        opened = receipt(snapshot)
        render = owner_render_data(geometry, KEY)
        selected = ResolvedManufacturingGeometry((ResolvedManufacturingPart(KEY, render),))
        path = api.save_selected_resolved_manufacturing_dxf(
            snapshot, selected, {'door': True}, tmp_path / str(snapshot['w']))[KEY]
        doc = ezdxf.readfile(path)
        layers = Counter(e.dxf.layer for e in doc.modelspace())
        assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
        # This owner-only slice cannot alter the original certified stock.
        # Exact unmodified fourth-tree native probe independently exported
        # W800 and W900 with 3 CUTTING / 2 BEND and no local MARKING.
        assert layers == {'CUTTING': 3, 'BEND': 2}
        assert api.verify_saved_part_render_data_dxf(render, path).ok
        path = Path(path)
        before = (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        door = deepcopy(bay(snapshot)['door_state'])
        removed = edit(snapshot, {**door, 'inner_doors': []})
        recreated = saved(tmp_path, f'recreated{snapshot["w"]}', edit(removed, door))
        with pytest.raises(ValueError, match='TOP_FRAME_OWNER_STALE'):
            receipt(recreated, expected=opened)
        assert (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) == before
        assert receipt(recreated).owner_id != opened.owner_id
        print('real Main Save/Open', snapshot['w'], opened.owner_id, 'DXF', layers, 'SHA/mtime', before)


R5_TOP_FRAME_FIXTURE = Path(__file__).parent / 'fixtures' / 'issue3414_r5_two_bay_top_frame.p6fold'
R5_TOP_FRAME_SHA = '4746d57df636e62ac18bde5d06d4ddb242508ffe3e45dffaf92b7ea3e28e13b0'

def _owners(snapshot):
    return tuple(api.open_receiving_upper_top_frame_owner_receipt(
        snapshot, KEY, set_index=0, bay_index=i) for i in (0, 1))

def _state(path):
    return path.read_bytes(), path.stat().st_mtime_ns

def test_saved_explicit_owner_stock_replay_does_not_alias_sibling_bay(tmp_path):
    assert sha256(R5_TOP_FRAME_FIXTURE.read_bytes()).hexdigest() == R5_TOP_FRAME_SHA
    original = _state(R5_TOP_FRAME_FIXTURE)
    s = read_project(R5_TOP_FRAME_FIXTURE)['snapshot']
    a,b = _owners(s)
    assert a.part_key == b.part_key == KEY and a.bay_id != b.bay_id and a.owner_id != b.owner_id
    assert api.resolve_saved_upper_top_frame_marking_owner(s,KEY) is None
    baseline = [api.resolve_saved_upper_top_frame_stock_for_owner(s, KEY, expected_owner=r) for r in (a,b)]
    for i,render in enumerate(baseline):
        assert Counter(x.layer for x in render.scene.primitives)=={'CUTTING':3,'BEND':2}
        assert render.material.bounds==(0.0,0.0,90.0,696.0)
        p=tmp_path/f'bound-{i}.dxf'
        api.save_part_render_data_dxf(render,p,verify_reopen=True)
        doc=ezdxf.readfile(p)
        assert doc.units==4 and not doc.audit().errors
        assert Counter(e.dxf.layer for e in doc.modelspace())=={'CUTTING':3,'BEND':2}
    bad = replace(b,owner_id=a.owner_id)
    with pytest.raises(ValueError,match='TOP_FRAME_OWNER_STALE'):
        api.resolve_saved_upper_top_frame_stock_for_owner(s,KEY,expected_owner=bad)
    with pytest.raises(ValueError,match='TOP_FRAME_MARKING_SCOPE_UNSUPPORTED'):
        resolve_saved_upper_top_frame_stock(s,KEY,expected_owner=a)
    with pytest.raises(ValueError,match='TOP_FRAME_OWNER_STALE'):
        resolve_saved_upper_top_frame_stock(s,KEY,expected_owner=b)
    layout,dirty=api.apply_receiving_bay_dimensions(s['receiving_layout'],0,(1,),width=900,height=1600,depth=350,expected_count=1)
    assert dirty==(b.bay_id,)
    changed={**deepcopy(s),'receiving_layout':layout}
    path=write_project(tmp_path/'bay2-width-900.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':changed})
    reopened=read_project(path)['snapshot']
    after_a,after_b=_owners(reopened)
    assert after_a==a
    assert after_b.bay_id==b.bay_id
    stock_a=api.resolve_saved_upper_top_frame_stock_for_owner(reopened,KEY,expected_owner=after_a)
    stock_b=api.resolve_saved_upper_top_frame_stock_for_owner(reopened,KEY,expected_owner=after_b)
    assert stock_a.scene==baseline[0].scene and stock_a.material.equals(baseline[0].material)
    assert stock_b.material.bounds==(0.0,0.0,90.0,796.0) and not stock_b.material.equals(stock_a.material)
    assert _state(R5_TOP_FRAME_FIXTURE)==original

def test_explicit_stock_does_not_reuse_retired_same_shape_owner(tmp_path):
    s=read_project(R5_TOP_FRAME_FIXTURE)['snapshot'];a,b=_owners(s)
    original=deepcopy(s['receiving_layout']['sets'][0]['bays'][1]['door_state'])
    removed=deepcopy(original)
    removed['inner_doors'][0]['included_frame_sides'].remove('top')
    l=api.update_receiving_bay(s['receiving_layout'],set_index=0,bay_index=1,door_state=removed)
    no_top={**s,'receiving_layout':l}
    with pytest.raises(ValueError,match='TOP_FRAME_OWNER_STALE'):
        api.resolve_saved_upper_top_frame_stock_for_owner(no_top,KEY,expected_owner=b)
    l=api.update_receiving_bay(l,set_index=0,bay_index=1,door_state=original)
    restored=read_project(write_project(tmp_path/'recreated.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':{**s,'receiving_layout':l}}))['snapshot']
    newa,newb=_owners(restored)
    assert newa==a and newb.bay_id==b.bay_id and newb.owner_id!=b.owner_id
    with pytest.raises(ValueError,match='TOP_FRAME_OWNER_STALE'):
        api.resolve_saved_upper_top_frame_stock_for_owner(restored,KEY,expected_owner=b)
    assert api.resolve_saved_upper_top_frame_stock_for_owner(restored,KEY,expected_owner=newb).material.bounds==(0.0,0.0,90.0,696.0)

def test_existing_marked_top_frame_explicit_donor_after_real_bay_resize(tmp_path):
    from ae_engine.sheetmetal_geometry import Vec2
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from ae_engine.operator_manual_marking_groups import group_parameters
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ezdxf.lldxf.tagwriter import TagCollector

    single_path = Path(__file__).parent / 'fixtures' / 'issue3414_r5_single_bay_top_frame.p6fold'
    assert sha256(single_path.read_bytes()).hexdigest() == '7efab714e67c71556d46fd499626b0cbd4881a7e9f181194126459bdafa86d06'
    source = read_project(single_path)['snapshot']
    owner = api.open_receiving_upper_top_frame_owner_receipt(source, KEY, set_index=0, bay_index=0)
    stock = resolve_saved_upper_top_frame_stock(source, KEY, expected_owner=owner)
    geometry = api.selected_normal_marking_inventory(KEY, stock)
    opened = api.open_selected_ordinary_marking_modal_source(source, geometry, KEY)
    draft = api.open_workspace_owner_marking_draft(source, opened)
    point = opened.context.render_data.material.representative_point()
    mark = api.create_physical_sheet_mark(opened, (), tool='l', center=Vec2(point.x,point.y), arm_x=4, arm_y=6)
    update = api.prepare_workspace_owner_marking_commit(source, draft, opened, (mark,))
    marked = deepcopy(source)
    marked[api.ROOT_MARKING_STORE_KEY] = apply_workspace_owner_marking_commit(source, update, opened)
    path = write_project(tmp_path/'single-marked.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':marked})
    marked = read_project(path)['snapshot']
    marked['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(
        marked['receiving_layout'],set_index=0,bay_count=2)[0]
    donor_path = write_project(tmp_path/'two-bay-marked.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':marked})
    donor = read_project(donor_path)['snapshot']
    a,b = _owners(donor)
    assert a == owner and b.owner_id != a.owner_id
    assert api.read_workspace_marking_owner_record(donor,a.owner_id)['features']==(mark,)
    assert api.read_workspace_marking_owner_record(donor,b.owner_id) is None
    src = dict(source_snapshot=donor, source_project_path=donor_path,
               source_project_sha256=sha256(donor_path.read_bytes()).hexdigest(),source_part_key=KEY,
               resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,source_owner_receipt=a)
    picker=api.list_saved_upper_top_frame_marking_copy_owners(
        source_snapshot=donor,source_project_path=donor_path,source_project_sha256=src['source_project_sha256'])
    assert picker==(a,)
    from gui_modules.editors.hole_editor_composition import _saved_copy_owner_labels
    assert _saved_copy_owner_labels(api, donor, picker, "上層內門上框") == [
        "1. 第1套／第1連：上層內門上框"
    ]
    choice,kind,*_=api.list_saved_endcap_marking_copy_candidates(src)[0]
    assert kind == 'l'
    bare = {k:v for k,v in src.items() if k!='source_owner_receipt'}
    with pytest.raises(ValueError,match='TOP_FRAME_MARKING_SCOPE_UNSUPPORTED'):
        api.list_saved_endcap_marking_copy_candidates(bare)
    with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_MISSING'):
        api.list_saved_endcap_marking_copy_candidates({**src,'source_owner_receipt':b})
    with pytest.raises(ValueError,match='TOP_FRAME_OWNER_STALE'):
        api.list_saved_endcap_marking_copy_candidates({**src,'source_owner_receipt':replace(b,owner_id=a.owner_id)})
    # Existing unscoped marked top-frame output must still stay blocked.
    with pytest.raises(ValueError,match='TOP_FRAME_MARKING_SCOPE_UNSUPPORTED'):
        api.require_existing_normal_owner_marking_route(donor,{'door':True},ordinary=True)
    target_path=write_project(tmp_path/'target.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':read_project(
        Path(__file__).parent/'fixtures/vault_overlay_w400_t2_fw25.p6fold')['snapshot']})
    target=read_project(target_path)['snapshot']
    geom=api.resolve_saved_ordinary_copy_geometry(target,'door')
    target_open=api.open_selected_ordinary_marking_modal_source(target,geom,'door')
    request=dict(target_snapshot=target,target_project_path=target_path,target_project_sha256=sha256(target_path.read_bytes()).hexdigest(),
                 target_part_key='door',target_live_snapshot=target,target_live_geometry=geom,target_opened_receipt=target_open,
                 resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    original=api.save_selected_resolved_manufacturing_dxf(target,geom,{'door':True},tmp_path/'plain')
    old=Path(original['door']);saved_old=_state(old);saved_donor=_state(donor_path)
    # Same physical occupant can become geometrically stale without being
    # re-created. Do not move its saved group onto the changed stock.
    changed_layout, dirty = api.apply_receiving_bay_dimensions(
        donor['receiving_layout'],0,(0,),width=900,height=1600,depth=350,expected_count=1)
    assert dirty==(a.bay_id,)
    stale_path=write_project(tmp_path/'changed-donor-stock.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':{**donor,'receiving_layout':changed_layout}})
    stale=read_project(stale_path)['snapshot']
    assert _owners(stale)[0]==a
    with pytest.raises(ValueError,match='ROOT_MARKING_SOURCE_STALE'):
        api.list_saved_endcap_marking_copy_candidates({**src,'source_snapshot':stale,
            'source_project_path':stale_path,'source_project_sha256':sha256(stale_path.read_bytes()).hexdigest()})
    # Truly changed persisted bytes after picker selection must also fail.
    donor_path.write_bytes(saved_donor[0]+b'\n')
    with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED'):
        api.verify_saved_endcap_marking_copy(source_group_id=choice,source=src,target=request)
    assert _state(old)==saved_old
    donor_path.write_bytes(saved_donor[0])
    saved_donor=_state(donor_path)
    p=target_open.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(source_group_id=choice,source=src,target=request,
        target_features=(),target_position=Vec2(p.x,p.y))
    assert group_parameters(clone)['group_id']!=group_parameters(mark)['group_id']
    workspace=Phase6DesignerWorkspace.from_snapshot(target)
    update=api.prepare_workspace_initial_owner_marking_commit(target,target_open,target_open,(clone,))
    assert workspace.commit_owner_marking_update(update,model=target['model'],read_current_receipt=lambda:target_open)
    copied_path=write_project(tmp_path/'copied.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':{**target,'workspace':workspace.snapshot()}})
    copied=read_project(copied_path)['snapshot']
    new_geom=api.resolve_saved_ordinary_copy_geometry(copied,'door')
    new_receipt=api.open_selected_ordinary_marking_modal_source(copied,new_geom,'door')
    assert api.open_workspace_owner_marking_draft(copied,new_receipt).saved_marks==(clone,)
    out=api.save_selected_resolved_manufacturing_dxf(copied,new_geom,{'door':True},tmp_path/'marked',
          read_current_owner_source=lambda:(copied,new_geom))
    new=Path(out['door'])
    before,after=ezdxf.readfile(old),ezdxf.readfile(new)
    def tags(doc):
        return [tuple((tag.code,tag.value) for tag in TagCollector.dxftags(ent,dxfversion=doc.dxfversion) if tag.code not in (5,330))
                for ent in doc.modelspace() if ent.dxf.layer!='MARKING']
    assert before.units==after.units==4 and not before.audit().errors and not after.audit().errors
    assert tags(before)==tags(after)
    assert len(after.modelspace().query('*[layer=="MARKING"]'))==len(before.modelspace().query('*[layer=="MARKING"]'))+2
    assert _state(old)==saved_old and _state(donor_path)==saved_donor
