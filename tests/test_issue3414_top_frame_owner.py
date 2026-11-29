"""Identity-only slice for the existing Receiving upper top frame (#3414)."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.contracts import ResolvedManufacturingGeometry, ResolvedManufacturingPart
from ae_engine.manufacturing_scene_access import owner_render_data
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
