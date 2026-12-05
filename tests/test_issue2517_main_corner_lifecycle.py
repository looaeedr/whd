"""Native Main/Designer lifetime tests, without re-running DXF certification."""
from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

import pytest
from gui import BoxCalculatorGUI


@pytest.fixture
def native_main(monkeypatch):
    root = tk.Tk()
    root.withdraw()
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
    monkeypatch.setattr(root, 'report_callback_exception', lambda *a: errors.append(a))
    host = BoxCalculatorGUI(root)
    def pump():
        root.update_idletasks()
        root.update()
        assert not errors, errors
    pump()
    host.load_phase6_project(Path(__file__).parent / 'fixtures/vault_overlay_w400_t2_fw25.p6fold', open_designer=False)
    pump()
    try:
        yield host, pump
        assert not errors, errors
    finally:
        root.destroy()


def _open(h, pump):
    d = h.open_original_fold_designer()
    pump()
    assert h.fold_designer_app is d
    return d


def _close(h, pump):
    w = h.fold_designer_window
    w.tk.call(w.protocol('WM_DELETE_WINDOW'))
    pump()
    assert h.fold_designer_app is None


def _compose(h):
    return h._compose_phase6_project_snapshot_from_main_gui()['corner_state']


def _edit(h, pump, amount, *, split=False):
    existing = h.workspace_controller.workspace_snapshot()['existing_parts']
    chosen = next((p for p in existing if p == 'door' or p.startswith('door_c')), None)
    if chosen is None:
        chosen = next(p for p in existing if p == 'base_plate' or p.startswith('base_plate_c'))
    h.workspace_controller.set_active_part(chosen)
    h.refresh_corner_type_panel()
    part = h._current_manual_corner_part_key()
    assert part in ('door', 'base_plate'), (chosen, existing, part)
    h.select_manual_corner('top_left')
    if not h._manual_corner_parameters_editable(part):
        h.toggle_manual_corner_parameter_lock()
    assert h._manual_corner_parameters_editable(part)
    if split:
        h.manual_top_same_var.set(False)
        h.on_manual_corner_pair_same_changed('top')
        h.select_manual_corner('top_left')
    label = next(k for k, v in h._CORNER_MODE_BY_LABEL.items() if v.value == 'extra_cut')
    h.manual_corner_cross_mode_var.set(label)
    h.on_manual_corner_mode_changed()
    h.manual_corner_amount_var.set(str(amount))
    h.on_manual_corner_parameter_changed()
    pump()
    _assert_edit(h._serialize_manual_corner_state(), part, amount)
    return part


def _assert_edit(state, part, amount):
    row = state[part]['top_left']
    assert (row['type_id'], row['cross_mode'], row['direction'], row['amount_t']) == ('CROSS', 'extra_cut', 'both', amount), row


def test_main_edit_after_close_uses_latest_source_and_rejects_old_designer(native_main):
    h, pump = native_main
    baseline = deepcopy(h.project_controller.loaded_baseline_snapshot())
    old = _open(h, pump)
    head = deepcopy(old._phase6_corner_state['head'])
    _close(h, pump)
    payload = deepcopy(old._phase6_last_live_payload)
    assert payload is not None
    part = _edit(h, pump, 0.75)
    _assert_edit(_compose(h), part, .75)
    _assert_edit(h.project_controller.committed_snapshot()['corner_state'], part, .75)
    assert h.project_controller.loaded_baseline_snapshot() == baseline
    new = _open(h, pump)
    _assert_edit(new._phase6_corner_state, part, .75)
    assert new._phase6_corner_state['head'] == head
    assert old._live_sync_callback(payload) is False
    _assert_edit(_compose(h), part, .75)
    right = deepcopy(new._phase6_corner_state[part]['top_right'])
    assert _edit(h, pump, 1.25, split=True) == part
    _assert_edit(new._phase6_corner_state, part, 1.25)
    assert new._phase6_corner_state[part]['top_right'] == right
    _close(h, pump)
    again = _open(h, pump)
    _assert_edit(again._phase6_corner_state, part, 1.25)
    assert again._phase6_corner_state[part]['top_right'] == right
    assert again._phase6_corner_state['head'] == head
    _close(h, pump)


def test_native_family_switches_retire_old_controller_and_designer_sources(native_main):
    h, pump = native_main
    original = _open(h, pump)
    assert original._phase6_corner_state['head']['top_left']['type_id'] == 'OVERLAY'
    _close(h, pump)
    for model, amount in [('受電箱', .75), ('自訂', 1.25), ('金庫型', 1.5)]:
        h.baseline_var.set(model)
        pump()
        assert h.baseline_var.get() == model
        if model == '金庫型':
            assert _compose(h)['head']['top_left'] == h._serialize_manual_corner_state()['head']['top_left']
            assert _compose(h)['head']['top_left']['type_id'] != 'OVERLAY'
        part = _edit(h, pump, amount)
        _assert_edit(_compose(h), part, amount)
        d = _open(h, pump)
        assert d._phase6_input_snapshot['model'] == model
        _assert_edit(d._phase6_corner_state, part, amount)
        _close(h, pump)
        _assert_edit(_compose(h), part, amount)
        d = _open(h, pump)
        _assert_edit(d._phase6_corner_state, part, amount)
        _close(h, pump)


def test_main_switch_family_while_designer_open_then_edit_and_reopen(native_main):
    h, pump = native_main
    d = _open(h, pump)
    for model, amount in [('受電箱', .75), ('自訂', 1.25), ('金庫型', 1.5)]:
        h.baseline_var.set(model)
        pump()
        assert h.fold_designer_app is d
        assert d._phase6_input_snapshot['model'] == model
        part = _edit(h, pump, amount)
        _assert_edit(_compose(h), part, amount)
        _assert_edit(d._phase6_corner_state, part, amount)
        _close(h, pump)
        _assert_edit(_compose(h), part, amount)
        d = _open(h, pump)
        _assert_edit(d._phase6_corner_state, part, amount)
    _close(h, pump)


def _assert_custom_mode(snapshot):
    assert snapshot['model'] == '自訂'
    assert snapshot['active_mode'] == 'quantity'
    assert snapshot.get('quantity')
    assert not snapshot.get('receiving_layout')
    assert not snapshot.get('receiving_quantity_box')


def test_closed_receiving_to_custom_save_reopen_keeps_corner(native_main, tmp_path, monkeypatch):
    from tkinter import filedialog
    from phase6_project_file import read_project
    h, pump = native_main
    h.baseline_var.set('受電箱')
    pump()
    old = _open(h, pump)
    assert old.designer_workspace.active_mode == 'set_bay'
    _close(h, pump)
    h.baseline_var.set('自訂')
    pump()
    part = _edit(h, pump, .75)
    _assert_custom_mode(h._compose_phase6_project_snapshot_from_main_gui())
    new = _open(h, pump)
    assert new.designer_workspace.active_mode == 'quantity'
    _assert_edit(new._phase6_corner_state, part, .75)
    _close(h, pump)
    path = tmp_path / 'custom-closed.p6fold'
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(path))
    assert h.save_phase6_project_as()
    pump()
    saved = read_project(path)['snapshot']
    _assert_custom_mode(saved)
    _assert_edit(saved['corner_state'], part, .75)
    d = h.load_phase6_project(path, open_designer=True)
    pump()
    assert d.designer_workspace.active_mode == 'quantity'
    _assert_edit(d._phase6_corner_state, part, .75)
    _close(h, pump)


def test_primary_receiving_to_custom_save_as_fresh_primary(tmp_path, monkeypatch):
    import fold_designer_bridge as bridge
    from tkinter import filedialog
    from gui import Phase6PrimaryApplication
    from phase6_project_file import read_project
    from ae_engine import manufacturing_api as api
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **kw: errors.append(a))
    path = tmp_path / 'custom-primary.p6fold'
    root = tk.Tk()
    try:
        root.report_callback_exception = lambda *a: errors.append(a)
        h = Phase6PrimaryApplication(root)
        d = h.fold_designer_app
        def pump():
            root.update_idletasks(); root.update()
            assert not errors, errors
        h.load_phase6_project(Path(__file__).parent / 'fixtures/vault_overlay_w400_t2_fw25.p6fold', open_designer=True)
        pump()
        d.baseline_model_var.set('受電箱')
        pump()
        assert d.designer_workspace.active_mode == 'set_bay'
        d.baseline_model_var.set('自訂')
        pump()
        assert d.designer_workspace.active_mode == 'quantity'
        part = 'door'
        physical = next(p for p in d.designer_workspace.available_parts if p == 'door' or p.startswith('door_c'))
        d.activate_part(physical)
        pump()
        if not bridge._phase6_corner_parameters_unlocked(d, part):
            bridge._phase6_toggle_parameter_panel(d)
            pump()
        target = 'top' if 'top' in d.corner_amount_vars else 'top_left'
        d.corner_mode_vars[target].set('多切')
        bridge._phase6_corner_mode_selected(d, part, target)
        pump()
        d.corner_direction_vars[target].set('寬＋高')
        d.corner_amount_vars[target].set('0.75')
        bridge._phase6_corner_target_var_changed(d, part, target)
        pump()
        _assert_edit(d._phase6_corner_state, part, .75)
        d._phase6_publish_live_state(force=True)
        pump()
        _assert_custom_mode(h._compose_phase6_project_snapshot_from_main_gui())
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(path))
        d.project_file_menu.invoke(2)
        pump()
        saved = read_project(path)['snapshot']
        _assert_custom_mode(saved)
        _assert_edit(saved['corner_state'], part, .75)
        with pytest.raises(ValueError, match='不合法的箱體操作模式'):
            api.normalize_quantity_snapshot({**saved, 'active_mode': 'set_bay'})
    finally:
        root.destroy()
    root = tk.Tk()
    try:
        root.report_callback_exception = lambda *a: errors.append(a)
        h = Phase6PrimaryApplication(root)
        d = h.fold_designer_app
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
        d.project_file_menu.invoke(0)
        pump()
        assert d.designer_workspace.active_mode == 'quantity'
        _assert_custom_mode(h._compose_phase6_project_snapshot_from_main_gui())
        _assert_edit(d._phase6_corner_state, part, .75)
    finally:
        root.destroy()
