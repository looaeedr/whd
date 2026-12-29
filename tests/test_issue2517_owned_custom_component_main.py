"""Native Main door -> single custom marking transaction."""
from hashlib import sha256
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from phase6_designer_workspace import Phase6DesignerWorkspace
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_top_frame_marking import _dialogs, _button
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
from tests.test_issue3414_saved_c_divider_marking import _raw


def _assert_marked_dxf(candidate, original, shape):
    doc = ezdxf.readfile(candidate)
    assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    assert _raw(original, {'CUTTING', 'BEND', 'BLIND_HOLE'}) == _raw(
        candidate, {'CUTTING', 'BEND', 'BLIND_HOLE'}
    )
    assert len(_raw(candidate, {'MARKING'})) - len(_raw(original, {'MARKING'})) == (
        1 if shape == 'line' else 2
    )


def _export_through_main(host, root, monkeypatch, output_dir, original):
    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    button, = [
        w for w in descendants(root)
        if isinstance(w, (tk.Button, ttk.Button))
        and str(w.cget('text')) == '輸出選取的 DXF 檔案' and w.winfo_ismapped()
    ]
    labels = [
        str(w.cget('text')) for w in descendants(button.master)
        if isinstance(w, (tk.Checkbutton, ttk.Checkbutton)) and w.winfo_ismapped()
    ]
    assert not any('自訂' in label for label in labels)
    for role in ('z', 'head', 'tail', 'door', 'base_plate', 'ib', 'ib_door'):
        getattr(host, f'export_{role}_var').set(True)
    output_dir.mkdir()
    warnings = []
    ledger_calls = []
    reconcile = api.reconcile_verified_project_dxf_seals
    def observe_ledger(stage, partitions):
        result = reconcile(stage, partitions)
        ledger_calls.append((tuple(tuple(p) for p in partitions), result))
        return result
    monkeypatch.setattr(api, 'reconcile_verified_project_dxf_seals', observe_ledger)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *args, **kw: warnings.append(args))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: str(output_dir))
    button.invoke()
    root.update()
    assert not warnings
    assert len(ledger_calls) == 1 and len(ledger_calls[0][0]) == 2, ledger_calls
    components = sorted(output_dir.glob('indicator_*.dxf'))
    assert len(components) == 4, list(output_dir.iterdir())
    for part in components:
        d = ezdxf.readfile(part)
        assert d.units == 4 and not d.audit().errors
        assert any(e.dxf.layer == 'CUTTING' for e in d.modelspace())
    layers = {'CUTTING', 'BEND', 'BLIND_HOLE'}
    matches = [
        p for p in output_dir.glob('*.dxf') if _raw(p, layers) == _raw(original, layers)
    ]
    assert len(matches) == 1, matches
    old = {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
           for p in output_dir.glob('*.dxf')}
    def change_source(**kw):
        host.t_var.set('3')
        return str(output_dir)
    monkeypatch.setattr(filedialog, 'askdirectory', change_source)
    button.invoke()
    root.update()
    assert {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in output_dir.glob('*.dxf')} == old
    return matches[0]


@pytest.mark.parametrize('shape', ['line'])
def test_owned_custom_and_saved_cell_components_main(tmp_path, monkeypatch, shape, caplog):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source, _workspace_marking_geometry
    donor = read_project(Path(__file__).parent / 'fixtures' / 'vault_overlay_w400_t2_fw25.p6fold')['snapshot']
    geom = api.resolve_saved_ordinary_copy_geometry(donor, 'door')
    opened = api.open_selected_ordinary_marking_modal_source(donor, geom, 'door')
    p = opened.context.render_data.material.representative_point()
    mark = (opened.create((), midpoint=Vec2(p.x,p.y), length=8, angle_deg=0) if shape == 'line'
            else api.create_physical_sheet_mark(opened, (), tool='l', center=Vec2(p.x,p.y), arm_x=4, arm_y=6))
    dw = Phase6DesignerWorkspace.from_snapshot(donor)
    update = api.prepare_workspace_initial_owner_marking_commit(donor, opened, opened, (mark,))
    assert dw.commit_owner_marking_update(update, model=donor['model'], read_current_receipt=lambda: opened)
    donor_path = write_project(tmp_path/'door.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':{**donor,'workspace':dw.snapshot()}})
    donor_bytes = donor_path.read_bytes()
    errors = _dialogs(monkeypatch)
    root = tk.Tk(); root.geometry('1400x900+0+0')
    try:
        host = Phase6PrimaryApplication(root)
        from tests.test_issue2517_primary_saved_door_indicator_selected_export_tk import _saved_two_cell_snapshot
        initial = _saved_two_cell_snapshot(host)
        initial['door_layout_indicator_states']['0:1']['mode'] = 'indicator_box'
        from phase6_fold_profiles import build_box_body_profile
        initial['box_body_profile'] = build_box_body_profile(initial)
        initial['workspace']['box_body_profile'] = initial['box_body_profile']
        ws = Phase6DesignerWorkspace.from_snapshot(initial)
        key = ws.add_custom_part(display_name='目標自訂板', fold_axis='X', transverse_length=300)
        state = ws.snapshot()
        for field in ('existing_parts','active_part','part_profiles','part_features','custom_parts'):
            if field in state:
                initial[field] = state[field]; initial['workspace'][field] = state[field]
        input_path = write_project(tmp_path/'custom-input.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':initial})
        def load(path):
            host.load_phase6_project(path, open_designer=True); root.update(); assert not errors, errors
        def save(name):
            path=tmp_path/(name+'.p6fold')
            monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(path))
            assert host.save_phase6_project_as() and path.is_file(); return path
        load(input_path); target_path=save('target'); load(target_path)
        target_before=(sha256(target_path.read_bytes()).hexdigest(), target_path.stat().st_mtime_ns)
        host.fold_designer_app.activate_part(key); root.update()
        old_snapshot=current_workspace_marking_source(host.fold_designer_app)
        old_geometry=_workspace_marking_geometry(host,key)
        selected=api.open_selected_physical_marking_preview(old_geometry,key)
        old_dxf=tmp_path/'old.dxf'; api.save_part_render_data_dxf(selected._render,old_dxf,verify_reopen=True)
        dxf_before=(sha256(old_dxf.read_bytes()).hexdigest(),old_dxf.stat().st_mtime_ns)
        editor=host.open_part_hole_editor(key); root.update()
        _button(editor,'打標／複製打標').invoke(); root.update(); editor=host.last_unified_hole_editor
        callback=editor._manual_marking_place
        state=dict(zip(callback.__code__.co_freevars,(cell.cell_contents for cell in callback.__closure__)))['s']
        assert state.manual_mark_copy_button.winfo_ismapped()
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(donor_path))
        monkeypatch.setattr(simpledialog,'askstring',lambda *a,**k:'門板')
        state.manual_mark_copy_button.invoke(); root.update()
        assert '點選目標' in state.manual_mark_status.cget('text'),state.manual_mark_status.cget('text')
        p=state.manual_marking_draft.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(p.x,p.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y)); root.update()
        donor_path.write_bytes(donor_bytes+b'\n')
        _actual_editor_confirm(editor); root.update()
        assert editor.winfo_exists()
        assert errors == [('跨板打標無法確認', '來源專案儲存後已變更。請重新選擇來源專案。')], errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' in caplog.text
        assert target_before==(sha256(target_path.read_bytes()).hexdigest(),target_path.stat().st_mtime_ns)
        assert dxf_before==(sha256(old_dxf.read_bytes()).hexdigest(),old_dxf.stat().st_mtime_ns)
        print('LATE_CAS_PROTECTED', shape, 'target', *target_before, 'dxf', *dxf_before, flush=True)
        errors.clear(); donor_path.write_bytes(donor_bytes)
        _actual_editor_confirm(editor); root.update(); assert not errors and not editor.winfo_exists(),errors
        final=save('copied'); load(final)
        host.fold_designer_app.activate_part(key); root.update()
        editor=host.open_part_hole_editor(key); root.update()
        _button(editor,'打標／複製打標').invoke(); root.update(); editor=host.last_unified_hole_editor
        callback=editor._manual_marking_place
        reopened=dict(zip(callback.__code__.co_freevars,(cell.cell_contents for cell in callback.__closure__)))['s']
        assert len([m for m in reopened.live_context.feature_list if api.is_manual_mark(m)]) == 1
        _button(editor,'取消').invoke(); root.update()
        snap=current_workspace_marking_source(host.fold_designer_app,custom_part_key=key); geometry=_workspace_marking_geometry(host,key)
        out=tmp_path/'marked.dxf'; api.save_verified_custom_owner_marking_dxf(key,out,read_current=lambda:(snap,geometry))
        _assert_marked_dxf(out, old_dxf, shape)
        exported = _export_through_main(host, root, monkeypatch, tmp_path / 'gui-output', old_dxf)
        _assert_marked_dxf(exported, old_dxf, shape)
        assert any('DXF' in str(error) and '來源' in str(error) for error in errors), errors
    finally:
        root.destroy()
