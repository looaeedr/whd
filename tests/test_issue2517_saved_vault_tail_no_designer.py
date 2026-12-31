"""The same saved ordinary Vault Tail must export from either Main entry."""

from copy import deepcopy
import hashlib
from tkinter import filedialog, messagebox
import tkinter as tk
import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from gui import BoxCalculatorGUI, Phase6PrimaryApplication
from phase6_project_file import read_project
from tests.test_issue3414_root_owner_native_modal import _actual_editor_confirm
from tests.test_issue3414_scoped_marking_proto import _raw_write
from tests.test_issue2517_direct_door_partspec_original_source_engine_gate import _row

def test_saved_ordinary_vault_tail_button_matches_designer(tmp_path, monkeypatch, caplog):
    row = _row()
    row.update(multi_door_enabled=False, existing_parts=['box_body','base_plate','tail'])
    ini = _raw_write(tmp_path/'original.p6fold',row)
    saved=tmp_path/'tail-saved.p6fold'
    errors=[]
    monkeypatch.setattr(messagebox,'showerror',lambda title, body, **kw: errors.append((title,body)))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k: None)
    monkeypatch.setattr(messagebox,'showwarning',lambda *a,**k: errors.append(a))
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**k: True)
    root=tk.Tk()
    root.geometry('1400x900+0+0')
    def select_only_tail(host):
        for key in ('z','head','tail','door','base_plate','ib','ib_door'):
            getattr(host,f'export_{key}_var').set(key=='tail')
    def read_dxf(path):
        doc=ezdxf.readfile(path)
        assert doc.units==4 and not doc.audit().errors
        def row(e):
            pts=tuple(map(tuple,e.get_points('xyseb'))) if e.dxftype()=='LWPOLYLINE' else ()
            return repr((e.dxftype(), sorted((k,repr(v)) for k,v in e.dxf.all_existing_dxf_attribs().items()
                                if k not in ('handle','owner')),pts))
        return {l:sorted(row(e) for e in doc.modelspace() if e.dxf.layer==l) for l in
                ('CUTTING','BEND','MARKING','BLIND_HOLE')}
    try:
        host=Phase6PrimaryApplication(root)
        host.load_phase6_project(ini,open_designer=True);root.update()
        host.fold_designer_app.activate_part('tail');root.update()
        editor=host.open_part_hole_editor('tail');root.update()
        callback=editor._manual_marking_place
        state=dict(zip(callback.__code__.co_freevars,(cell.cell_contents for cell in callback.__closure__)))['s']
        assert state.manual_marking_draft.output_capability=='verified_normal'
        src=state.manual_marking_draft.context.render_data.material.representative_point()
        state.manual_mark_length.set('8')
        state.manual_mark_angle.set('0')
        editor._manual_marking_controls[0].invoke()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(src.x-60,src.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y));root.update()
        _actual_editor_confirm(editor);root.update()
        assert not errors and not editor.winfo_exists(),errors
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **k:str(saved))
        assert host.save_phase6_project_as() and saved.is_file()
        host.load_phase6_project(saved,open_designer=True);root.update()
        ss=read_project(saved)['snapshot']
        owner=api.resolve_workspace_physical_root_owner(ss,'tail')
        mark,=api.read_workspace_marking_owner_record(ss,owner)['features']
        assert api.is_manual_straight_mark(mark)
        select_only_tail(host)
        normal=tmp_path/'designer-control';normal.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **k:str(normal))
        from fold_designer_bridge import _phase6_composition
        _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
        root.update()
        assert not errors,errors
        official,=normal.glob('*.dxf'); control=read_dxf(official)
        assert len(control['MARKING'])>=1 and len(control['CUTTING'])>=1 and len(control['BEND'])>=1
        safe_hash=(hashlib.sha256(official.read_bytes()).hexdigest(),official.stat().st_mtime_ns)
        standalone_win=tk.Toplevel(root);standalone_win.withdraw()
        legacy=BoxCalculatorGUI(standalone_win)
        legacy.load_phase6_project(saved,open_designer=False);root.update()
        assert getattr(legacy,'fold_designer_app',None) is None and not errors,errors
        select_only_tail(legacy)
        legit=tmp_path/'without-designer';legit.mkdir()
        chosen=[]
        monkeypatch.setattr(filedialog,'askdirectory',lambda **k:chosen.append(1) or str(legit))
        legacy.export_selected_dxf();root.update()
        if (hashlib.sha256(official.read_bytes()).hexdigest(),official.stat().st_mtime_ns)!=safe_hash:
            raise AssertionError('control output mutated')
        found=list(legit.glob('*.dxf'))
        print('TAIL_NO_DESIGNER',{'chooser':len(chosen),'files':len(found),'errors':errors,
            'designer_layers':{k:len(v) for k,v in control.items()},'sha':safe_hash[0]},flush=True)
        assert not errors and len(found)==1,('ORDINARY_VAULT_SAVED_TAIL_EXPORT_FAILED',errors,found)
        assert read_dxf(found[0])==control

        target = found[0]
        before = hashlib.sha256(target.read_bytes()).hexdigest(), target.stat().st_mtime_ns
        original = saved.read_bytes()
        def change_source_during_overwrite(*a, **kw):
            saved.write_bytes(original + b"\n")
            return True
        monkeypatch.setattr(messagebox,'askyesno',change_source_during_overwrite)
        try:
            legacy.export_selected_dxf()
            root.update()
            assert any("\u5b58\u6a94\u4f86\u6e90\u5df2\u8b8a\u66f4" in text for _, text in errors)
            assert "VAULT_SAVED_TAIL_EXPORT_SOURCE_CHANGED" not in str(errors)
            assert "VAULT_SAVED_TAIL_EXPORT_SOURCE_CHANGED" in caplog.text
            assert (hashlib.sha256(target.read_bytes()).hexdigest(), target.stat().st_mtime_ns) == before
            assert list(legit.iterdir()) == [target]
        finally:
            saved.write_bytes(original)

        # Request-boundary negative: this intentionally changes only the input
        # mode and must not reach the saved-source reader or the normal writer.
        from gui_modules.project.export_actions import (
            _live_vault_saved_endcap_controls, _selected_dxf_live_operator_sources,
        )

        trial = deepcopy(ss)
        trial[api.TAIL_LOWER_V_SNAPSHOT_KEY] = "v90"
        operator = _selected_dxf_live_operator_sources(legacy)
        with pytest.raises(ValueError, match="ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED: tail"):
            api.resolve_saved_vault_marked_endcap_export(
                saved, trial, operator["flags"], operator,
                live_endcap_controls=_live_vault_saved_endcap_controls(legacy),
            )
    finally:
        root.destroy()


@pytest.mark.parametrize('key', ['head', 'tail'])
def test_saved_vault_marked_endcap_export_rejects_typed_snapshot_alias(tmp_path, key):
    """A true saved owner and matching live controls cannot excuse a false receipt."""
    from pathlib import Path
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from phase6_project_file import PROJECT_SCHEMA, write_project

    source = read_project(Path(__file__).parent / 'fixtures/vault_overlay_w400_t2_fw25.p6fold')['snapshot']
    stock = api.resolve_saved_endcap_copy_geometry(source, key)
    opened = api.open_selected_ordinary_marking_modal_source(source, stock, key)
    point = opened.context.render_data.material.representative_point()
    mark = opened.create((), midpoint=Vec2(point.x, point.y), length=7 if key == 'head' else 9, angle_deg=0)
    workspace = Phase6DesignerWorkspace.from_snapshot(source)
    update = api.prepare_workspace_initial_owner_marking_commit(source, opened, opened, (mark,))
    assert workspace.commit_owner_marking_update(update, model=source['model'], read_current_receipt=lambda: opened)
    path = write_project(tmp_path/'marked.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': {**source, 'workspace': workspace.snapshot()}})
    saved = read_project(path)['snapshot']
    flags = {key: True}
    operator = {'model_selection': {'reader_present': True, 'value': saved['model']},
                'controls': {'stock': False}, 'dimensions': saved, 'flags': flags}
    live = {**api.project_manufacturing_scene_joint_source(saved),
            'existing_parts': saved['existing_parts'], 'assembly_type': saved['assembly_type'],
            'assembly_relief': saved.get('assembly_relief') or {}, 'endcap_fw': saved.get('endcap_fw'),
            'endcap_bottom_wrap': saved.get('endcap_bottom_wrap')}
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    def current(claim=saved):
        return api.resolve_saved_vault_marked_endcap_export(path, claim, flags, operator,
            live_endcap_controls=live, expected_sha256=digest)
    _, snapshot, geometry = current()
    outputs = api.save_selected_resolved_manufacturing_dxf(snapshot, geometry, flags, tmp_path/'official',
        read_current_owner_source=lambda: current()[1:])
    output = Path(outputs[key]); doc = ezdxf.readfile(output)
    assert doc.units == 4 and not doc.audit().errors
    assert len(doc.modelspace().query('*[layer=="MARKING"]')) == 1
    old = [(p.read_bytes(), p.stat().st_mtime_ns) for p in (path, output)]
    assert saved['use_box_distance'] is False
    false_claim = deepcopy(saved); false_claim['use_box_distance'] = 0
    assert false_claim == saved  # Python equality is not typed saved-source identity.
    with pytest.raises(ValueError, match=f'VAULT_SAVED_{key.upper()}_EXPORT_SOURCE_CHANGED'):
        current(false_claim)
    assert old == [(p.read_bytes(), p.stat().st_mtime_ns) for p in (path, output)]
    calls = 0
    def late_source():
        nonlocal calls
        calls += 1
        return current(false_claim if calls >= 3 else saved)[1:]
    with pytest.raises(ValueError, match=f'VAULT_SAVED_{key.upper()}_EXPORT_SOURCE_CHANGED'):
        api.save_selected_resolved_manufacturing_dxf(snapshot, geometry, flags, tmp_path/'official',
            read_current_owner_source=late_source)
    assert calls == 3
    assert old == [(p.read_bytes(), p.stat().st_mtime_ns) for p in (path, output)]
    assert list((tmp_path/'official').iterdir()) == [output]
