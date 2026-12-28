"""Complete native Open replaces a reused Vault Designer's catalog owner."""
from copy import deepcopy
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import manufacturing_api as api
from phase6_designer_workspace import Phase6DesignerWorkspace
from phase6_project_file import PROJECT_SCHEMA, write_project
from tests.test_issue3414_custom_source_owner import _receipt


def test_reused_vault_designer_full_open_replaces_custom_catalog(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    root = tk.Tk()
    root.geometry('1400x900+0+0')
    try:
        host = Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        initial = host._compose_phase6_project_snapshot_from_main_gui()
        assert initial['model'] == '金庫型'
        from phase6_fold_profiles import build_box_body_profile
        initial['box_body_profile'] = build_box_body_profile(initial)
        initial['workspace']['box_body_profile'] = deepcopy(initial['box_body_profile'])
        key = 'custom:1'

        def saved(name, span=None):
            snap = deepcopy(initial)
            ws = Phase6DesignerWorkspace.from_snapshot(snap)
            if span is not None:
                assert ws.add_custom_part(display_name='同名板', fold_axis='X',
                                          transverse_length=span) == key
            state = ws.snapshot()
            for field in ('existing_parts', 'active_part', 'part_profiles', 'part_features', 'custom_parts'):
                if field in state:
                    snap[field] = deepcopy(state[field])
                    snap['workspace'][field] = deepcopy(state[field])
                else:
                    snap.pop(field, None)
                    snap['workspace'].pop(field, None)
            return write_project(tmp_path / (name + '.p6fold'),
                                 {'schema': PROJECT_SCHEMA, 'snapshot': snap})

        paths = (saved('a', 240), saved('b', 300), saved('empty'))
        owner_workspace = app.designer_workspace

        def open_file(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
            errors = []
            monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: errors.append(args))
            app.project_file_menu.invoke(0)
            assert not errors, errors
            root.update()
            assert host.project_controller.project_path == str(path)
            assert host.fold_designer_app is app
            assert app.designer_workspace is owner_workspace
            return host._compose_phase6_project_snapshot_from_main_gui(), app.designer_workspace.snapshot()

        def check_current(path, span):
            main, state = open_file(path)
            main_catalog = api.resolve_custom_part_catalog(main)
            designer_catalog = api.resolve_custom_part_catalog(state)
            assert main_catalog.get(key)['transverse_length'] == span
            assert designer_catalog.get(key) is not None, 'reused Designer retained the previous catalog'
            assert designer_catalog.get(key)['transverse_length'] == span
            assert main_catalog.snapshot() == designer_catalog.snapshot()
            assert key in app.available_parts
            assert api.resolve_custom_part_catalog(app._phase6_input_snapshot).snapshot() == designer_catalog.snapshot()
            live = {**app._phase6_input_snapshot, **state, 'workspace': state}
            receipt = _receipt(live, key)
            assert receipt.owner_id == main_catalog.get(key)['physical_owner_id']
            assert receipt.output_capability == 'check_only'
            api.open_workspace_owner_marking_draft(live, receipt)
            return live, receipt

        _, a = check_current(paths[0], 240)
        live_b, b = check_current(paths[1], 300)
        assert a.owner_id != b.owner_id
        assert a.source_sha256 != b.source_sha256
        with pytest.raises(ValueError, match='ROOT_MARKING_OWNER_STALE'):
            api.open_workspace_owner_marking_draft(live_b, a)

        # Partial workspace updates must not behave like a full file Open.
        before = api.resolve_custom_part_catalog(host.workspace_controller.workspace_snapshot()).snapshot()
        committed = host.workspace_controller.commit_workspace({'active_part': 'box_body'})
        assert api.resolve_custom_part_catalog(committed).snapshot() == before
        assert before['items'][key]['physical_owner_id'] == b.owner_id
        assert app.designer_workspace.custom_part(key)['physical_owner_id'] == b.owner_id

        main, state = open_file(paths[2])
        for snap in (main, state, app._phase6_input_snapshot):
            assert api.resolve_custom_part_catalog(snap).snapshot()['items'] == {}
            assert api.resolve_workspace_physical_root_owner(snap, key) is None
        assert key not in app.available_parts
        assert app.designer_workspace.custom_part(key) is None
        live_empty = {**app._phase6_input_snapshot, **state, 'workspace': state}
        for receipt in (a, b):
            with pytest.raises(ValueError, match='ROOT_MARKING_OWNER_STALE'):
                api.open_workspace_owner_marking_draft(live_empty, receipt)
    finally:
        root.destroy()


def test_native_saved_custom_copy_picker_main_roundtrip(tmp_path, monkeypatch):
    _native_saved_custom_copy_picker_main_roundtrip(tmp_path, monkeypatch, "door")


@pytest.mark.requires_tk_display
def test_native_saved_custom_copy_picker_to_verified_head(tmp_path, monkeypatch):
    _native_saved_custom_copy_picker_main_roundtrip(tmp_path, monkeypatch, "head")


def _native_saved_custom_copy_picker_main_roundtrip(tmp_path, monkeypatch, target_key):
    """Actual Main Copy button, native source picker and original confirm/writer."""
    from hashlib import sha256
    from pathlib import Path
    from tkinter import simpledialog
    import math
    import ezdxf
    from ae_engine.sheetmetal_geometry import Vec2
    from phase6_project_file import read_project
    from tests.test_issue3414_custom_source_owner import _snapshot, _stock
    from tests.test_issue3414_saved_c_divider_marking import _bytes, _raw
    from tests.test_issue3414_top_frame_marking import _dialogs
    from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
    from gui import Phase6PrimaryApplication

    workspace = Phase6DesignerWorkspace.from_snapshot({"model": "金庫型"})
    for _ in range(16):
        key = workspace.add_custom_part(display_name="retired", fold_axis="X", transverse_length=300)
        assert workspace.remove_part(key)
    def add():
        return workspace.add_custom_part(display_name="同名加強板", fold_axis="X", transverse_length=300)
    def mark(key, length, angle):
        snapshot = _snapshot(workspace)
        receipt = _receipt(snapshot, key)
        draft = api.open_workspace_owner_marking_draft(snapshot, receipt)
        point = _stock(snapshot, key)[0].material.representative_point()
        feature = receipt.create((), midpoint=Vec2(point.x, point.y), length=length, angle_deg=angle)
        update = api.prepare_workspace_owner_marking_commit(snapshot, draft, receipt, (feature,))
        assert workspace.commit_owner_marking_update(
            update, model=snapshot["model"],
            read_current_receipt=lambda: _receipt(_snapshot(workspace), key),
            read_current_source=lambda: _snapshot(workspace),
        )
        return feature
    first, second, empty, multi, stale, legacy = (add() for _ in range(6))
    assert first == "custom:17" and second == "custom:18"
    intended = mark(first, 8, 37)
    other = mark(second, 11, 90)
    mark(multi, 5, 0)
    workspace.update_custom_part(multi, per_box_count=2)
    mark(stale, 6, 0)
    workspace.update_custom_part(stale, transverse_length=301)
    mark(legacy, 5, 90)
    def donor_snapshot():
        snapshot = _snapshot(workspace)
        # Historical catalog rows may be saved without an owner; their
        # detached ink must not be offered merely because the name exists.
        snapshot["workspace"]["custom_parts"]["items"][legacy].pop("physical_owner_id")
        return snapshot
    source_path = write_project(tmp_path / "donor.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": donor_snapshot(),
    })
    saved = read_project(source_path)["snapshot"]
    original_bytes = source_path.read_bytes()
    source_stock, source_geometry = _stock(saved, first)
    source_dxf = tmp_path / "custom-before.dxf"
    api.save_part_render_data_dxf(source_stock, source_dxf, verify_reopen=True)
    source_dxf_before = (sha256(source_dxf.read_bytes()).hexdigest(), source_dxf.stat().st_mtime_ns)
    assert _receipt(saved, first).output_capability == "check_only"
    with pytest.raises(ValueError, match="PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED"):
        api.save_confirmed_workspace_owner_marking_dxf(
            first, source_dxf, read_current=lambda: (saved, source_geometry), overwrite=True,
        )
    target_input = tmp_path / "target-input.p6fold"
    target_input.write_bytes((Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    errors = _dialogs(monkeypatch)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors
        def save(name):
            path = tmp_path / (name + ".p6fold")
            monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
            assert host.save_phase6_project_as() and path.is_file()
            return path
        def export(folder):
            folder.mkdir()
            for role in ("z", "head", "tail", "door", "base_plate", "ib", "ib_door"):
                getattr(host, f"export_{role}_var").set(role == target_key)
            monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(folder))
            from fold_designer_bridge import _phase6_composition
            _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
            root.update()
            assert not errors, errors
            return {p.name:p for p in folder.glob("*.dxf")}
        load(target_input)
        target_path = save("target")
        load(target_path)
        target_bytes = target_path.read_bytes()
        before = export(tmp_path / "before")
        old_path, = before.values()
        before_files = _bytes(tmp_path / "before")
        host.fold_designer_app.activate_part(target_key)
        root.update()
        editor = host.open_part_hole_editor(target_key)
        root.update()
        callback = editor._manual_marking_place
        state = dict(zip(callback.__code__.co_freevars,
                         (cell.cell_contents for cell in callback.__closure__)))['s']
        assert state.manual_mark_copy_button.winfo_ismapped()
        assert state.manual_marking_draft.output_capability == "verified_normal"
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(source_path))
        # No hand-entered physical IDs. Exercise the actual integer picker
        # including its native entry and OK control, observing its offered rows.
        prompts = []
        selected = []
        native_ask = simpledialog.askinteger
        monkeypatch.setattr(simpledialog, "askstring", lambda title, prompt, **kw: prompts.append(prompt))
        def pick(title, prompt, **kw):
            prompts.append(prompt)
            assert title == "選擇來源板件"
            assert f"（{first}）" in prompt and f"（{second}）" in prompt
            assert all(f"（{key}）" not in prompt for key in (empty, multi, stale, legacy))
            matching = [line for line in prompt.splitlines() if line.endswith(f"（{first}）")]
            assert len(matching) == 1
            index = int(matching[0].split('.', 1)[0])
            def drive():
                windows = [w for w in editor.winfo_children() if isinstance(w, tk.Toplevel)
                           and w.title() == title]
                if not windows:
                    root.after(20, drive)
                    return
                dialog, = windows
                def descendants(w):
                    for child in w.winfo_children():
                        yield child
                        yield from descendants(child)
                controls = list(descendants(dialog))
                entries = [w for w in controls if isinstance(w, tk.Entry)]
                buttons = [w for w in controls if isinstance(w, tk.Button) and w.cget('text') == 'OK']
                if len(entries) != 1 or len(buttons) != 1:
                    dialog.destroy()
                    return
                entries[0].delete(0, 'end')
                entries[0].insert(0, str(index))
                buttons[0].invoke()
            root.after(50, drive)
            choice = native_ask(title, prompt, **kw)
            selected.append(choice)
            return choice
        monkeypatch.setattr(simpledialog, "askinteger", pick)
        state.manual_mark_copy_button.invoke()
        root.update()
        assert selected and selected[0] is not None, (prompts, errors)
        # The same public selector is read-only and does not widen the target lane.
        target_saved = read_project(target_path)["snapshot"]
        binding = dict(source_snapshot=saved, source_project_path=source_path,
                       source_project_sha256=sha256(original_bytes).hexdigest(),
                       target_snapshot=target_saved, target_opening_snapshot=target_saved,
                       target_part_key=target_key, target_opened_receipt=state.manual_marking_draft,
                       target_project_path=target_path, target_project_sha256=sha256(target_path.read_bytes()).hexdigest())
        assert api.list_saved_custom_marking_copy_parts(**binding) == (
            (first, "同名加強板"), (second, "同名加強板"),
        )
        for delta in ({"target_part_key": "head" if target_key=="door" else "tail"}, {"target_version_id": "other"},
                      {"target_part_key": first}):
            assert not api.list_saved_custom_marking_copy_parts(**{**binding, **delta})
        with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
            api.list_saved_custom_marking_copy_parts(**{**binding, "source_project_sha256": "0"*64})
        assert source_path.read_bytes() == original_bytes and target_path.read_bytes() == target_bytes
        print("CUSTOM_PICKER", prompts[0], "chosen", selected[0], flush=True)
        assert not errors and "點選目標" in state.manual_mark_status.cget("text")
        point = state.manual_marking_draft.context.render_data.material.representative_point()
        x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x, point.y))
        host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
        root.update()
        copied, = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert api.is_manual_straight_mark(copied) and copied != intended
        vector = lambda f: (f.points[1].x-f.points[0].x, f.points[1].y-f.points[0].y)
        assert vector(copied) == pytest.approx(vector(intended))
        assert vector(copied) != pytest.approx(vector(other))
        # Late actual ink revision, not an invented cached render or a mock guard.
        mark(first, 9, 37)
        write_project(source_path, {"schema": PROJECT_SCHEMA, "snapshot": donor_snapshot()})
        changed = source_path.read_bytes()
        assert changed != original_bytes
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists()
        assert ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors, errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert source_path.read_bytes() == changed and target_path.read_bytes() == target_bytes
        assert _bytes(tmp_path / "before") == before_files
        errors.clear()
        source_path.write_bytes(original_bytes)
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        copied_path = save("copied")
        load(copied_path)
        copied_snapshot = read_project(copied_path)["snapshot"]
        owner = api.resolve_workspace_physical_root_owner(copied_snapshot, target_key)
        assert api.read_workspace_marking_owner_record(copied_snapshot, owner)["features"] == (copied,)
        after = export(tmp_path / "after")
        new_path, = after.values()
        old_doc, new_doc = (ezdxf.readfile(p) for p in (old_path, new_path))
        for doc in (old_doc, new_doc):
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
        layers = {e.dxf.layer for doc in (old_doc, new_doc) for e in doc.modelspace()} - {"MARKING"}
        if target_key == "head":
            assert _raw(old_path, layers - {"CHECK"}) == _raw(new_path, layers - {"CHECK"})
            # Quantity CHECK may relocate solely to avoid the new ink; all other
            # annotations and machining entities must remain exactly unchanged.
            from shapely.geometry import LineString, Polygon, box
            def check_rows(doc):
                q, other = [], []
                for e in doc.modelspace():
                    if e.dxf.layer != "CHECK":
                        continue
                    attrs = {k:v for k,v in e.dxfattribs().items() if k not in {"handle", "owner"}}
                    if e.dxftype()=="MTEXT" and e.text=="Q1":
                        q.append((e, attrs))
                    else:
                        other.append((e.dxftype(), attrs, e.text if e.dxftype()=="MTEXT" else None))
                assert len(q)==1
                return q[0], other
            (old_q, old_attrs), old_check = check_rows(old_doc)
            (new_q, new_attrs), new_check = check_rows(new_doc)
            assert old_check == new_check
            assert {k:v for k,v in old_attrs.items() if k!="insert"} == {k:v for k,v in new_attrs.items() if k!="insert"}
            assert old_q.dxf.attachment_point == new_q.dxf.attachment_point == 5
            def footprint(q):
                x,y,_ = q.dxf.insert; h=q.dxf.char_height; w=len(q.text)*h*.8
                return box(x-w/2,y-h/2,x+w/2,y+h/2)
            ink, = [e for e in new_doc.modelspace() if e.dxf.layer=="MARKING" and e.dxftype()=="LWPOLYLINE"]
            obstacle = LineString(list(ink.get_points("xy"))).buffer(1.)
            if old_q.dxf.insert != new_q.dxf.insert:
                assert footprint(old_q).intersects(obstacle)
            assert not footprint(new_q).intersects(obstacle)
            outlines = [Polygon(list(e.get_points("xy"))) for e in new_doc.modelspace() if e.dxf.layer=="CUTTING" and e.dxftype()=="LWPOLYLINE" and len(e)>=3]
            assert max(outlines, key=lambda p:p.area).covers(footprint(new_q).buffer(1.))
        else:
            assert _raw(old_path, layers) == _raw(new_path, layers)
        original_marks, added = _raw(old_path, {"MARKING"}), _raw(new_path, {"MARKING"})
        assert len(added) == len(original_marks) + 1
        for ink in original_marks:
            added.remove(ink)
        entity, = added
        assert entity[0] == "LWPOLYLINE" and len(entity[2]) == 2
        actual = [tuple(row[:2]) for row in entity[2]]
        assert math.dist(*actual) == pytest.approx(8)
        actual_points = sorted(actual)
        expected_points = sorted((p.x, p.y) for p in copied.points)
        assert len(actual_points) == len(expected_points)
        for actual_point, expected_point in zip(actual_points, expected_points):
            assert actual_point == pytest.approx(expected_point)
        assert _bytes(tmp_path / "before") == before_files
        assert (sha256(source_dxf.read_bytes()).hexdigest(), source_dxf.stat().st_mtime_ns) == source_dxf_before
        assert source_path.read_bytes() == original_bytes
        print("CUSTOM_DXF", len(original_marks), "->", len(original_marks)+1, "UV", actual,
              "unchanged layers", layers, "late revision refused", flush=True)
    finally:
        root.destroy()
