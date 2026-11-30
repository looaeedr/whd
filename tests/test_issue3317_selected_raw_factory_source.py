"""Original selected EndCap source, not a manufacturing authorization."""
from copy import deepcopy
import os
import pytest
from ae_engine import manufacturing_api as api
from phase6_manufacturing_adapter import build_scene_payload_for_app


def _selected(app):
    from gui_modules.application.fold_designer_adapter import Phase6FoldDesignerComposition
    owner = Phase6FoldDesignerComposition.__new__(Phase6FoldDesignerComposition)
    owner.app = app
    return owner.project_selected_raw_factory_endcap_for_app()


def _signature(source):
    return (source.part_spec, source.render_data.material.wkb,
            source.render_data.scene, source.render_data.fold_guides)


def test_native_selected_raw_factory_edit_switch_save_open(tmp_path, monkeypatch):
    if os.name != 'nt' and not os.environ.get('DISPLAY'):
        pytest.skip('native Tk requires DISPLAY')
    import tkinter as tk
    from tkinter import filedialog, messagebox
    from gui import Phase6PrimaryApplication
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **k: None)
    path = tmp_path / 'raw-selected.p6fold'
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **k: str(path))
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **k: str(path))
    root = tk.Tk(); root.withdraw()
    fresh_root = None
    def flush(d):
        d.root.update_idletasks(); d.root.update()
        d._phase6_update_scheduler.flush_now()
        d.root.update_idletasks(); d.root.update()
    def choose(d, key):
        d.activate_part(key); flush(d)
        assert d.designer_workspace.active_part == key
    def edit_tail(d, length):
        choose(d, 'tail')
        ed = d.bend_ui; ed.nb.select(ed.tabs.index('Y'))
        d.root.update_idletasks(); d.root.update(); ed.on_tab(None); ed.render()
        rows = [dict(row) for row in ed.get_active_dict()['Y']]
        i = next(i for i,row in enumerate(rows) if row.get('phase6_key') == 'ybottom1')
        rows[i]['len'] = length
        displayed = api.project_operator_fold_editor_display_rows(rows, d.state.phase6_thickness)
        ed.controls[i]['len'].set(str(displayed[i]['len']))
        ed.save(); d._save_current_part(notify=False); flush(d)
    def compare(d, key):
        choose(d, key)
        payload = build_scene_payload_for_app(d, key)
        raw = dict(payload, _use_committed_relief=False)
        spec, _ = d._part_spec_query_callback(key, raw)
        render = d._scene_query_callback(key, raw)
        # Observe actual production builder calls, without replacing geometry.
        from phase6_manufacturing_adapter import build_scene_payload_for_app as capture
        original_builder = api.build_endcap_operator_part_spec
        original_renderer = api.build_operator_part_render_data
        counts = {"capture": 0, "spec": 0, "render": 0}
        built = []
        def observed_capture(app, selected):
            counts["capture"] += 1
            assert selected == key
            return capture(app, selected)
        def observed_builder(*args, **kwargs):
            counts["spec"] += 1
            built.append(original_builder(*args, **kwargs))
            return built[-1]
        def observed_renderer(spec, context):
            counts["render"] += 1
            assert spec is built[-1]
            return original_renderer(spec, context)
        def forbidden(*args, **kwargs):
            pytest.fail("separate source callback must not be used")
        with monkeypatch.context() as mp:
            mp.setattr("phase6_manufacturing_adapter.build_scene_payload_for_app", observed_capture)
            mp.setattr(api, "build_endcap_operator_part_spec", observed_builder)
            mp.setattr(api, "build_operator_part_render_data", observed_renderer)
            mp.setattr(d, "_part_spec_query_callback", forbidden)
            mp.setattr(d, "_scene_query_callback", forbidden)
            result = _selected(d)
        assert counts == {"capture": 1, "spec": 1, "render": 1}
        assert result.part_spec is built[0]
        assert result.part_key == key
        assert result.part_spec == spec
        assert result.render_data.material.wkb == render.material.wkb
        assert result.render_data.scene == render.scene
        assert result.render_data.fold_guides == render.fold_guides
        assert result.part_spec.resolved_assembly_relief_cuts == ()
        committed_spec, _ = d._part_spec_query_callback(key, dict(payload, _use_committed_relief=True))
        committed = d._scene_query_callback(key, dict(payload, _use_committed_relief=True))
        assert committed_spec.resolved_assembly_relief_cuts
        assert result.render_data.material.wkb != committed.material.wkb
        print('RAW', key, result.part_spec.fold_bottom, result.render_data.material.bounds,
              'physical bottom', api.resolve_endcap_request(result.part_spec).fold_bottom, 'profile', [(r.phase6_key,r.length) for r in result.part_spec.fold_profile_y], 'holes', len(result.render_data.material.interiors), 'committed cuts', len(committed_spec.resolved_assembly_relief_cuts),
              'raw/committed equal', result.render_data.material.wkb == committed.material.wkb, flush=True)
        return result
    try:
        main = Phase6PrimaryApplication(root); d = main.fold_designer_app
        menu = d.baseline_model_combo._phase6_menu
        labels = [menu.entrycget(i,'label') for i in range(menu.index('end')+1)]
        menu.invoke(labels.index('金庫型'))
        for v,n in ((main.w_var,400),(main.d_var,250),(main.h_var,600),(main.t_var,2)):
            v.set(str(n))
        edit_tail(d,48.)
        tail48 = compare(d,'tail'); head = compare(d,'head')
        assert tail48.part_spec.fold_bottom == 48.
        assert len(tail48.render_data.material.interiors) == 3
        assert len(head.render_data.material.interiors) == 4
        old = _signature(tail48)
        # Real selected operator payload, not a hand-built fake PartSpec.
        choose(d, 'tail')
        captured = deepcopy(build_scene_payload_for_app(d, 'tail'))
        captured['active_part'] = 'tail'
        captured['existing_parts'] = tuple(d.designer_workspace.available_parts)
        original = deepcopy(captured)
        source = api.project_operator_raw_factory_endcap_source(captured)
        assert _signature(source) == old
        assert captured == original
        for changes, message in (
            ({'part_spec': head.part_spec}, 'RAW_FACTORY_DERIVED_SOURCE_FORBIDDEN'),
            ({'render_data': head.render_data}, 'RAW_FACTORY_DERIVED_SOURCE_FORBIDDEN'),
            ({'sign': -1}, 'RAW_FACTORY_DERIVED_SOURCE_FORBIDDEN'),
            ({'source_uv': ()}, 'RAW_FACTORY_DERIVED_SOURCE_FORBIDDEN'),
            ({'resolved_assembly_relief_cuts': ()}, 'RAW_FACTORY_DERIVED_SOURCE_FORBIDDEN'),
            ({'model': '受電箱'}, 'RAW_FACTORY_VAULT_REQUIRED'),
            ({'tail_lower_v_choice': 'v90'}, 'RAW_FACTORY_ORIGINAL_MODE_REQUIRED'),
            ({'active_part': 'door'}, 'RAW_FACTORY_SELECTED_ENDCAP_REQUIRED'),
            ({'existing_parts': ('head',)}, 'RAW_FACTORY_SELECTED_ENDCAP_NOT_PRESENT'),
            ({'fold_profiles': {}}, 'RAW_FACTORY_OPERATOR_SOURCE_INCOMPLETE'),
            ({'t': None}, 'RAW_FACTORY_OPERATOR_INPUT_MISSING:t'),
        ):
            with monkeypatch.context() as mp:
                def forbidden(*args, **kwargs):
                    pytest.fail("rejected input must not reach Factory")
                mp.setattr(api, 'build_endcap_operator_part_spec', forbidden)
                with pytest.raises(ValueError, match=message):
                    api.project_operator_raw_factory_endcap_source({**captured, **changes})
        print('11 native-payload rejection cases: no Factory invocation', flush=True)
        edit_tail(d,52.)
        tail52 = compare(d,'tail')
        assert tail52.part_spec.fold_bottom == 52.
        assert tail52.render_data.material.bounds[3] == tail48.render_data.material.bounds[3]+4
        assert _signature(tail48) == old
        head_after = compare(d,'head')
        assert _signature(head_after)[1:] == _signature(head)[1:]
        # Existing linked Fold updates both lower rows; the original Factory
        # Head geometry remains its own 300 mm / four-hole scene. Compare the
        # current exact role and full selected Fold with the legacy raw path,
        # not a fabricated independent Head setting.
        assert api.resolve_endcap_request(head_after.part_spec).is_tail is False
        assert head_after.part_spec.fold_bottom == 52.
        choose(d,'tail')
        assert main.save_phase6_project_as() is not None
        assert path.exists()
        saved_bytes = path.read_bytes()
        root.destroy(); root = None
        fresh_root = tk.Tk(); fresh_root.withdraw()
        reopened = Phase6PrimaryApplication(fresh_root)
        assert reopened.open_phase6_project() is not None
        d2 = reopened.fold_designer_app; flush(d2)
        assert _signature(compare(d2,'tail')) == _signature(tail52)
        head_open = compare(d2,'head')
        assert _signature(head_open)[1:] == _signature(head)[1:]
        assert _signature(head_open) == _signature(head_after)
        assert path.read_bytes() == saved_bytes
        assert not errors, errors
    finally:
        if fresh_root is not None: fresh_root.destroy()
        if root is not None: root.destroy()


def test_selection_change_during_capture_rejected_before_engine(monkeypatch):
    from types import SimpleNamespace
    import phase6_manufacturing_adapter as adapter
    workspace = SimpleNamespace(active_part="tail", available_parts=("head", "tail"))
    app = SimpleNamespace(designer_workspace=workspace)
    def changing_capture(app, key):
        assert key == "tail"
        workspace.active_part = "head"
        return {}
    def forbidden(*args, **kwargs):
        pytest.fail("selection drift must not reach Engine")
    monkeypatch.setattr(adapter, "build_scene_payload_for_app", changing_capture)
    monkeypatch.setattr(api, "project_operator_raw_factory_endcap_source", forbidden)
    with pytest.raises(ValueError, match="RAW_FACTORY_SELECTION_CHANGED"):
        _selected(app)


@pytest.mark.parametrize('replacement_key', ['head', 'tail'], ids=['different-selection', 'same-selection-and-inventory'])
def test_workspace_replacement_during_capture_rejected_before_engine(monkeypatch, replacement_key):
    from types import SimpleNamespace
    import phase6_manufacturing_adapter as adapter
    workspace = SimpleNamespace(active_part='tail', available_parts=('head', 'tail'))
    replacement = SimpleNamespace(active_part=replacement_key, available_parts=('head', 'tail'))
    app = SimpleNamespace(designer_workspace=workspace)
    captures, engine_calls = [], []

    def replacing_capture(current_app, key):
        captures.append(key)
        assert current_app.designer_workspace is workspace
        current_app.designer_workspace = replacement
        return {}

    def record_engine(values):
        engine_calls.append(values)
        pytest.fail('stale Workspace source reached Engine')

    monkeypatch.setattr(adapter, 'build_scene_payload_for_app', replacing_capture)
    monkeypatch.setattr(api, 'project_operator_raw_factory_endcap_source', record_engine)
    with pytest.raises(ValueError, match='^RAW_FACTORY_SELECTION_CHANGED$'):
        _selected(app)
    assert captures == ['tail']
    assert engine_calls == []
    assert app.designer_workspace is replacement
    assert workspace.active_part == 'tail'
    assert workspace.available_parts == replacement.available_parts
