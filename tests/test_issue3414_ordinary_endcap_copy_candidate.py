"""Exercise the real ordinary Head/Tail editor for saved group copying."""
import tkinter as tk
from tkinter import filedialog, simpledialog

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from gui import Phase6PrimaryApplication
from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
from gui_modules.editors.hole_editor import messagebox
from gui_modules.project.export_actions import export_selected_dxf
from phase6_project_file import read_project
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
from tests.test_issue3412_manual_marking_first_sheet import actual_sheet
from tests.test_issue3414_scoped_marking_proto import _raw_write, _real_source, _resize, _ids
from tests.test_issue3414_manual_copy_engine import (
    test_box_body_piece_donor_rejects_unsupported_targets as _assert_box_body_piece_donor_target_scope,
)


def test_saved_box_body_legacy_circle_receipt_keeps_exact_file_and_owner(tmp_path):
    """A genuine R5 saved donor must survive cross-platform circle serialization."""
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures" / "issue3414_saved_box_body_piece_marking_donor.p6fold"
    path = tmp_path / "original.p6fold"
    raw = fixture.read_bytes()
    path.write_bytes(raw)
    digest = sha256(raw).hexdigest()
    assert digest == "6d04c7eb4459bf8b297b3860c6d156679b35e990b7078762acad56435d3b3fd3"
    snapshot = read_project(path)["snapshot"]
    args = dict(source_snapshot=snapshot, source_project_path=path,
                source_project_sha256=digest, target_part_key="head")
    assert api.list_saved_box_body_piece_marking_copy_parts(**args) == (
        "box_body:left_side", "box_body:back",
    )
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.list_saved_box_body_piece_marking_copy_parts(**{**args, "source_project_sha256": "0" * 64})

    stock = {**snapshot, "box_body_structure": snapshot["workspace"]["box_body_structure"]}
    key = "box_body:left_side"
    geometry = api.resolve_saved_ordinary_copy_geometry(stock, key)
    draft, receipt = api.open_box_body_piece_marking_modal_source(stock, geometry, key)
    saved = api.read_workspace_marking_owner_record(stock, draft.owner_id)
    assert receipt.output_capability == "verified_normal"
    assert draft.source_sha256 == receipt.source_sha256 == saved["source_sha256"]
    assert len(draft.saved_marks) == 1
    forged = deepcopy(stock)
    forged[api.ROOT_MARKING_STORE_KEY]["records"][draft.owner_id]["source_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="ROOT_MARKING_SOURCE_STALE"):
        api.open_box_body_piece_marking_modal_source(forged, geometry, key)

    changed = deepcopy(stock)
    changed["h"] += 1.0
    changed["receiving_layout"]["sets"][0]["bays"][0]["height"] += 1.0
    if "h" in changed["workspace"]:
        changed["workspace"]["h"] += 1.0
    with pytest.raises(ValueError, match="RECEIVING_SIDE_LOCK_BAY_DIMENSIONS_MISMATCH|ROOT_MARKING_SOURCE_STALE"):
        changed_geometry = api.resolve_saved_ordinary_copy_geometry(changed, key)
        api.open_box_body_piece_marking_modal_source(changed, changed_geometry, key)
    assert path.read_bytes() == raw


@pytest.mark.parametrize("target_part_key", ("door", "base_plate", "box_body:back", "ib_door"))
def test_saved_box_body_piece_copy_rejects_non_endcap_targets(target_part_key, tmp_path):
    """Canonical owner keeps incomplete and unsupported body-piece destinations fail-closed."""
    _assert_box_body_piece_donor_target_scope(target_part_key, tmp_path)


@pytest.mark.parametrize(("same_project", "shape"), [
    pytest.param(False, "group", id="other-project"),
    pytest.param(True, "group", id="same-project"),
    pytest.param(False, "line", id="standalone-line"),
    pytest.param(False, "line_discard_delete", id="standalone-discard-delete"),
    pytest.param(False, "line_discard_undo", id="standalone-discard-undo"),
    pytest.param(False, "line_keep", id="standalone-retained-source-changed"),
    pytest.param(False, "line_keep_undo", id="standalone-delete-undo-source-changed"),
    pytest.param(False, "line_keep_moved", id="standalone-moved-source-changed"),
    pytest.param(False, "line_keep_edited", id="standalone-session-edited-source-changed"),
    pytest.param(False, "line_choice", id="two-source-lines"),
    pytest.param(True, "circle", id="standalone-circle"),
])
def test_existing_editor_copies_saved_head_group_into_distinct_tail(tmp_path, monkeypatch, same_project, shape):
    multiple = shape == "line_choice"
    copy_lifecycle = shape.removeprefix("line_") if shape.startswith(("line_discard_", "line_keep")) else ""
    if multiple or copy_lifecycle:
        shape = "line"
    def initial(key):
        snapshot = _resize(_real_source(), 1)
        snapshot["existing_parts"] = ["box_body", "base_plate", "head", "tail"] if same_project else ["box_body", "base_plate", key]
        return _raw_write(tmp_path / f"original-{key}.p6fold", snapshot)

    head_input, tail_input = initial("head"), initial("tail")
    head_saved = tmp_path / "marked-head.p6fold"
    tail_saved = tmp_path / "marked-tail.p6fold"
    tail_final = tmp_path / "copied-tail.p6fold"
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        menu = app.project_file_menu
        failures = []
        monkeypatch.setattr(messagebox, "showerror", lambda title, text, **_: failures.append((title, text)))
        monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: None)

        def open_project(path):
            monkeypatch.setattr(filedialog, "askopenfilename", lambda **_: str(path))
            menu.invoke(0)
            root.update()
            assert host.project_controller.project_path == str(path)

        def save_project(path):
            monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_: str(path))
            menu.invoke(2)
            root.update()
            assert path.is_file() and not failures, failures
            return read_project(path)["snapshot"]

        def open_editor(key):
            app.activate_part(key)
            root.update()
            editor = host.open_part_hole_editor(key)
            root.update()
            callback = editor._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars,
                             (cell.cell_contents for cell in callback.__closure__)))["s"]
            assert state.manual_marking_draft.output_capability == "verified_normal"
            return editor, state

        def click(state, point):
            x, y = state.canvas_view.transform.world_to_canvas(point)
            host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
            root.update()

        def center(state):
            p = state.manual_marking_draft.context.render_data.material.representative_point()
            return Vec2(p.x, p.y)

        def finish(editor):
            _actual_editor_confirm(editor)
            root.update()
            assert not editor.winfo_exists() and not failures, failures

        def stock_and_ink(key, name):
            out = tmp_path / name
            out.mkdir()
            for role in ("z", "head", "tail", "door", "base_plate", "ib", "ib_door"):
                getattr(host, f"export_{role}_var").set(role == key)
            monkeypatch.setattr(filedialog, "askdirectory", lambda **_: str(out))
            export_selected_dxf(host)
            assert not failures, failures
            path, = out.glob("*.dxf")
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
            stock = []
            ink = []
            for entity in doc.modelspace():
                if entity.dxf.layer not in {"CUTTING", "BEND", "MARKING"}:
                    continue
                fields = {k: v for k, v in entity.dxfattribs().items() if k not in {"owner", "handle"}}
                if entity.dxftype() == "LWPOLYLINE":
                    fields["xyseb"] = tuple(map(tuple, entity.get_points("xyseb")))
                (ink if entity.dxf.layer == "MARKING" else stock).append((entity.dxftype(), fields))
            return stock, ink

        open_project(head_input)
        editor, state = open_editor("head")
        p = center(state)
        state.manual_mark_pattern.set("dashed")
        state.manual_mark_dash.set("4")
        state.manual_mark_gap.set("17")
        state.manual_group_arm_x.set("28")
        state.manual_group_arm_y.set("8")
        predicate = {"group": api.is_manual_group, "line": api.is_manual_straight_mark,
                     "circle": api.is_manual_round_mark}[shape]
        if shape == "line":
            state.manual_mark_length.set("28")
            editor._manual_marking_controls[0].invoke()
        elif shape == "circle":
            button, diameter = editor._manual_round_marking_controls
            diameter.set("8")
            button.invoke()
        else:
            state.manual_group_tools["l"].invoke()
        click(state, Vec2(p.x + 44, p.y + 15))
        if multiple:
            state.manual_mark_length.set("12")
            editor._manual_marking_controls[0].invoke()
            click(state, Vec2(p.x - 34, p.y + 15))
            not_chosen, source_group = [f for f in state.live_context.feature_list if predicate(f)]
        else:
            source_group, = [f for f in state.live_context.feature_list if predicate(f)]
        finish(editor)
        head = save_project(head_saved)
        source_owner = api.resolve_workspace_physical_root_owner(head, "head")
        assert source_owner
        original_bytes = head_saved.read_bytes()
        from phase6_manufacturing_adapter import build_scene_payload_for_app
        live = current_workspace_marking_source(app)
        live_render = host._query_fold_designer_render_data("head", build_scene_payload_for_app(app, "head"))
        live_receipt = api.open_selected_ordinary_marking_modal_source(
            live, api.selected_normal_marking_inventory("head", live_render), "head",
        )
        actual = api.open_selected_ordinary_marking_modal_source(
            head, api.resolve_saved_endcap_copy_geometry(head, "head"), "head",
        )
        def brief(receipt):
            render = receipt.context.render_data
            return {
                "bounds": render.material.bounds, "area": render.material.area,
                "guides": [repr(row) for row in render.fold_guides],
                "topology": repr(render.unfolded_topology),
                "cut": [
                    repr(row)[:350] for row in render.scene.primitives if row.layer == "CUTTING"
                ][:8],
            }
        assert live_receipt.source_sha256 == api.read_workspace_marking_owner_record(live, source_owner)["source_sha256"]
        if live_receipt.source_sha256 != actual.source_sha256:
            from dataclasses import fields
            from ae_engine.operator_saved_endcap_copy_inputs import _build_saved_endcap_copy_part_spec
            live_spec, _ = host._fold_designer_part_spec_from_payload("head", build_scene_payload_for_app(app, "head"))
            detached_spec = _build_saved_endcap_copy_part_spec(head, "head")
            for field in fields(live_spec):
                first, second = getattr(live_spec, field.name), getattr(detached_spec, field.name)
                if first != second:
                    print("ENDCAP_DIFF", field.name, "LIVE", repr(first))
                    print("ENDCAP_DIFF", field.name, "SAVED", repr(second))
            for key, value in brief(live_receipt).items():
                compare = brief(actual)[key]
                if value != compare:
                    print("RENDER_DIFF", key, "LIVE", repr(value))
                    print("RENDER_DIFF", key, "SAVED", repr(compare))
        assert live_receipt.source_sha256 == actual.source_sha256, "saved EndCap stock differs from native stock"

        if same_project:
            editor, state = open_editor("head")
            monkeypatch.setattr(filedialog, "askopenfilename", lambda **_: str(head_saved))
            monkeypatch.setattr(simpledialog, "askstring", lambda *a, **k: "封頭")
            state.manual_mark_copy_button.invoke()
            root.update()
            assert "來源與目標是同一實體板件" in state.manual_mark_status.cget("text")
            assert "MANUAL_COPY_SAME_PHYSICAL_OWNER" not in state.manual_mark_status.cget("text")
            finish(editor)
        open_project(head_saved if same_project else tail_input)
        editor, state = open_editor("tail")
        p = center(state)
        state.manual_mark_length.set("8")
        editor._manual_marking_controls[0].invoke()
        click(state, p)
        finish(editor)
        tail = save_project(tail_saved)
        target_owner = api.resolve_workspace_physical_root_owner(tail, "tail")
        assert target_owner and target_owner != source_owner
        original_marks = api.read_workspace_marking_owner_record(tail, target_owner)["features"]
        original_stock, original_ink = stock_and_ink("tail", "original-dxf")

        editor, state = open_editor("tail")
        p = center(state)
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_: str(tail_saved if same_project else head_saved))
        # Source role selected explicitly even when only one physical sheet is marked.
        monkeypatch.setattr(simpledialog, "askstring", lambda *args, **kwargs: "封頭")
        if multiple:
            shown = []
            def cancel_picker(title, body, **kwargs):
                assert kwargs["minvalue"] == 1 and kwargs["maxvalue"] == 2
                shown.append(body)
                return None
            with monkeypatch.context() as cancelled:
                cancelled.setattr(simpledialog, "askinteger", cancel_picker)
                state.manual_mark_copy_button.invoke()
                root.update()
            assert len(shown) == 1
            assert "28.00 mm" in shown[0] and "12.00 mm" in shown[0]
            assert shown[0].count("X=") == 2 and "line:" not in shown[0]
            assert tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f)) == original_marks
            monkeypatch.setattr(simpledialog, "askinteger", lambda *args, **kwargs: 2)
        state.manual_mark_copy_button.invoke()
        root.update()
        status = state.manual_mark_status.cget("text")
        assert ("點選目標轉角" if shape == "group" else "點選目標中點" if shape == "line" else "點選目標圓心") in status, status
        click(state, Vec2(p.x + 44, p.y + 15))
        copies = [f for f in state.live_context.feature_list if predicate(f) and f not in original_marks]
        assert len(copies) == 1, state.manual_mark_status.cget("text")
        copied, = copies
        assert copied is not source_group
        if shape == "group":
            before = api.group_parameters(source_group)
            after = api.group_parameters(copied)
            assert before["group_id"] != after["group_id"]
            assert before["kind"] == after["kind"] == "l"
        elif shape == "line":
            assert copied.source_params == source_group.source_params
            assert len(copied.layered_profiles) == len(source_group.layered_profiles)
            if multiple:
                from math import hypot
                def length(mark):
                    a, b = mark.points
                    return hypot(b.x-a.x, b.y-a.y)
                assert length(copied) == pytest.approx(length(source_group))
                assert length(copied) != pytest.approx(length(not_chosen))
        else:
            assert copied.diameter == source_group.diameter
        if copy_lifecycle:
            if copy_lifecycle in {"discard_delete", "keep_undo"}:
                index = next(i for i, f in enumerate(state.live_context.feature_list) if f is copied)
                from phase6_hole_editor_session import HoleEditorAction
                state.hole_session.execute(HoleEditorAction.select(index))
                state.delete_btn.invoke()
                root.update()
                assert all(f is not copied for f in state.live_context.feature_list)
            if copy_lifecycle in {"discard_undo", "keep_undo"}:
                state.undo_btn.invoke()
                root.update()
            keep = copy_lifecycle.startswith("keep")
            assert any(f is copied for f in state.live_context.feature_list) == keep
            if copy_lifecycle == "keep_moved":
                p1, p2 = copied.points
                midpoint = Vec2((p1.x + p2.x) / 2, (p1.y + p2.y) / 2)
                canvas = host.last_hole_editor_canvas
                for event, delta, timestamp in (("<ButtonPress-1>", 0, 1500),
                                                ("<B1-Motion>", 14, 1530),
                                                ("<ButtonRelease-1>", 14, 1580)):
                    x, y = state.canvas_view.transform.world_to_canvas(Vec2(midpoint.x + delta, midpoint.y))
                    canvas.event_generate(event, x=round(x), y=round(y), time=timestamp)
                    root.update()
                edited, = [f for f in state.live_context.feature_list if predicate(f) and f not in original_marks]
                assert edited is not copied and edited.points != copied.points
            if copy_lifecycle == "keep_edited":
                from phase6_hole_editor_session import HoleEditorAction
                index = next(i for i, f in enumerate(state.live_context.feature_list) if f is copied)
                state.hole_session.execute(HoleEditorAction.select(index))
                edited = api.move_physical_sheet_straight_mark(
                    state.manual_marking_draft, tuple(state.live_context.feature_list),
                    selected_index=index, displacement=Vec2(3, 0),
                )
                state.hole_session.execute(HoleEditorAction.replace_selected_committed(edited))
                assert edited is not copied and edited.points != copied.points
            head_saved.write_bytes(original_bytes + b"\n")
            assert read_project(head_saved)["snapshot"] == head
            target_file_before = tail_saved.read_bytes()
            if keep:
                original_dxf, = (tmp_path / "original-dxf").glob("*.dxf")
                dxf_fingerprint = (original_dxf.read_bytes(), original_dxf.stat().st_mtime_ns)
                _actual_editor_confirm(editor)
                root.update()
                assert editor.winfo_exists()
                assert ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in failures
                assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(failures)
                assert tail_saved.read_bytes() == target_file_before
                failures.clear()
                state.cancel_all_btn.invoke()
                root.update()
                assert not editor.winfo_exists() and not failures, failures
                assert tail_saved.read_bytes() == target_file_before
                assert (original_dxf.read_bytes(), original_dxf.stat().st_mtime_ns) == dxf_fingerprint
                reopened, reopened_state = open_editor("tail")
                assert tuple(f for f in reopened_state.live_context.feature_list
                             if api.is_manual_mark(f)) == original_marks
                reopened_state.cancel_all_btn.invoke()
                root.update()
                assert not reopened.winfo_exists() and not failures, failures
                return
            state.manual_mark_length.set("11")
            editor._manual_marking_controls[0].invoke()
            click(state, Vec2(p.x - 44, p.y + 15))
            surviving = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
            assert surviving[:len(original_marks)] == original_marks
            assert len(surviving) == len(original_marks) + 1
            assert all(f is not copied for f in surviving)
            finish(editor)
            assert tail_saved.read_bytes() == target_file_before
            final = save_project(tail_final)
            open_project(tail_final)
            assert api.read_workspace_marking_owner_record(final, target_owner)["features"] == surviving
            stock, ink = stock_and_ink("tail", "discarded-copy-dxf")
            assert stock == original_stock and len(ink) == len(original_ink) + 1
            return
        finish(editor)
        live = current_workspace_marking_source(app)
        assert api.resolve_workspace_physical_root_owner(live, "tail") == target_owner
        expected = api.read_workspace_marking_owner_record(live, target_owner)["features"]
        assert copied in expected
        if shape == "group":
            assert source_group not in expected
        final = save_project(tail_final)
        open_project(tail_final)
        assert api.read_workspace_marking_owner_record(final, target_owner)["features"] == expected
        if same_project:
            assert api.read_workspace_marking_owner_record(final, source_owner)["features"] == (source_group,)
        stock, ink = stock_and_ink("tail", "copied-dxf")
        assert stock == original_stock and len(ink) > len(original_ink)
        if multiple:
            from math import hypot
            emitted = [row for row in ink if row not in original_ink]
            assert all(kind == "LWPOLYLINE" for kind, _ in emitted)
            total = sum(hypot(b[0]-a[0], b[1]-a[1]) for _, row in emitted
                        for a, b in zip(row["xyseb"], row["xyseb"][1:]))
            expected_length = sum(hypot(b.x-a.x, b.y-a.y) for _, points, _ in copied.layered_profiles
                                  for a, b in zip(points, points[1:]))
            assert total == pytest.approx(expected_length)
        assert head_saved.read_bytes() == original_bytes
    finally:
        root.destroy()


@pytest.mark.parametrize("donor,target,label", [
    ("door", "base_plate", "\u9580\u677f"),
    ("base_plate", "door", "\u5e95\u677f"),
])
@pytest.mark.parametrize("target_previously_marked", [True, False])
def test_existing_vault_editor_copies_saved_mark_between_door_and_base(tmp_path, monkeypatch, donor, target, label, target_previously_marked):
    from tests.test_issue2517_direct_door_partspec_original_source_engine_gate import _row
    from phase6_manufacturing_adapter import build_scene_payload_for_app

    source = _row()
    source["multi_door_enabled"] = False
    source["existing_parts"] = ["box_body", "door", "base_plate"]
    initial = _raw_write(tmp_path / "vault.p6fold", source)
    saved = tmp_path / "saved.p6fold"
    copied = tmp_path / "copied.p6fold"
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        menu = app.project_file_menu
        failures = []
        monkeypatch.setattr(messagebox, "showerror", lambda title, text, **_: failures.append((title, text)))
        monkeypatch.setattr(messagebox, "showinfo", lambda *args, **kwargs: None)

        def open_saved(path):
            monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(path))
            menu.invoke(0)
            root.update()

        def editor(key):
            app.activate_part(key)
            root.update()
            modal = host.open_part_hole_editor(key)
            root.update()
            callback = modal._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars, (c.cell_contents for c in callback.__closure__)))["s"]
            return modal, state

        def click(state, offset):
            point = state.manual_marking_draft.context.render_data.material.representative_point()
            x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x + offset, point.y))
            host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
            root.update()

        def confirm(modal):
            _actual_editor_confirm(modal)
            root.update()
            assert not modal.winfo_exists() and not failures, failures

        open_saved(initial)
        for part, length in ((donor, "12"), (target, "6")):
            if part == target and not target_previously_marked:
                continue
            modal, state = editor(part)
            state.manual_mark_length.set(length)
            modal._manual_marking_controls[0].invoke()
            click(state, 0)
            confirm(modal)
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(saved))
        menu.invoke(2)
        root.update()
        snapshot = read_project(saved)["snapshot"]
        old = {}
        for key in (donor, target):
            live = current_workspace_marking_source(app)
            geometry = api.selected_normal_marking_inventory(
                key, host._query_fold_designer_render_data(key, build_scene_payload_for_app(app, key)),
            )
            receipt = api.open_selected_ordinary_marking_modal_source(live, geometry, key)
            replay = api.open_selected_ordinary_marking_modal_source(
                snapshot, api.resolve_saved_ordinary_copy_geometry(snapshot, key), key,
            )
            assert replay.source_sha256 == receipt.source_sha256, key
            record = (None if receipt.owner_id is None else
                      api.read_workspace_marking_owner_record(snapshot, receipt.owner_id))
            old[key] = () if record is None else record["features"]
        modal, state = editor(target)
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(saved))
        monkeypatch.setattr(simpledialog, "askstring", lambda *args, **kwargs: label)
        state.manual_mark_copy_button.invoke()
        root.update()
        click(state, 35)
        marks = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert len(marks) == len(old[target]) + 1 and marks[:-1] == old[target], state.manual_mark_status.cget("text")
        copied_mark = marks[-1]
        assert copied_mark != old[donor][0]
        confirm(modal)
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(copied))
        menu.invoke(2)
        root.update()
        open_saved(copied)
        final = read_project(copied)["snapshot"]
        for key in (donor, target):
            owner = api.resolve_workspace_physical_root_owner(final, key)
            wanted = old[key] if key == donor else (*old[key], copied_mark)
            assert api.read_workspace_marking_owner_record(final, owner)["features"] == wanted
            for role in ("z", "head", "tail", "door", "base_plate", "ib", "ib_door"):
                getattr(host, f"export_{role}_var").set(role == key)
            out = tmp_path / f"verified-{key}"
            out.mkdir()
            monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(out))
            export_selected_dxf(host)
            assert not failures, failures
            file, = out.glob("*.dxf")
            drawing = ezdxf.readfile(file)
            assert drawing.header["$INSUNITS"] == 4 and not drawing.audit().errors
            ink = drawing.modelspace().query('LWPOLYLINE[layer=="MARKING"]')
            assert {tuple(map(tuple, row.get_points("xy"))) for row in ink} == {
                tuple((point.x, point.y) for point in feature.points) for feature in wanted
            }
    finally:
        root.destroy()


@pytest.mark.parametrize(("target_previously_marked", "target", "source_tool", "donor"), [
    (True, "base_plate", "line", "door"), (False, "base_plate", "line", "door"),
    pytest.param(True, "door", "line", "door", id="distinct-door-versions"),
    pytest.param(True, "door", "circle", "door", id="distinct-door-versions-circle"),
    pytest.param(True, "base_plate", "circle", "head", id="quantity-head-circle-to-base"),
    pytest.param(True, "base_plate", "line", "tail", id="quantity-tail-line-to-base"),
])
def test_vault_version_copy_gui(tmp_path, monkeypatch, target_previously_marked, target, source_tool, donor):
    from tests.test_issue2517_direct_door_partspec_original_source_engine_gate import _row
    from hashlib import sha256
    from phase6_manufacturing_adapter import build_scene_payload_for_app
    label = {"door": "門板", "head": "封頭", "tail": "封尾"}[donor]

    source = _row()
    source["multi_door_enabled"] = False
    source["existing_parts"] = ["box_body", "door", "base_plate"]
    if donor in ("head", "tail"):
        source.update(zl1=15.0, zl2=20.0, zr1=15.0, zr2=20.0, z_comp=-10.0)
        source["existing_parts"].append(donor)
    initial = _raw_write(tmp_path / "vault.p6fold", source)
    saved = tmp_path / "saved.p6fold"
    copied = tmp_path / "copied.p6fold"
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        menu = app.project_file_menu
        failures = []
        monkeypatch.setattr(messagebox, "showerror", lambda title, text, **_: failures.append((title, text)))
        monkeypatch.setattr(messagebox, "showinfo", lambda *args, **kwargs: None)

        def open_saved(path):
            monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(path))
            menu.invoke(0)
            root.update()

        def editor(key):
            app.activate_part(key)
            root.update()
            modal = host.open_part_hole_editor(key)
            root.update()
            callback = modal._manual_marking_place
            state = dict(zip(callback.__code__.co_freevars, (c.cell_contents for c in callback.__closure__)))["s"]
            return modal, state

        def click(state, offset):
            point = state.manual_marking_draft.context.render_data.material.representative_point()
            x, y = state.canvas_view.transform.world_to_canvas(Vec2(point.x + offset, point.y))
            host.last_hole_editor_canvas.event_generate("<Button-1>", x=round(x), y=round(y))
            root.update()

        def confirm(modal):
            _actual_editor_confirm(modal)
            root.update()
            assert not modal.winfo_exists() and not failures, failures

        open_saved(initial)
        app.activate_part(donor)
        root.update()
        controls = app.receiving_mode_controls.quantity_editor
        controls.count_var.set("2")
        controls.commit_count()
        root.update()
        model = app.designer_workspace.quantity_model
        first_version = model.selected_version_id
        assert model.selected_piece_count == 2
        controls.ports["add"]()
        root.update()
        second_version = model.selected_version_id
        assert first_version != second_version
        controls.count_var.set("3")
        controls.commit_count()
        root.update()
        assert app.designer_workspace.quantity_model.selected_piece_count == 3
        def mark(key, length, offset=0, tool="line"):
            modal, state = editor(key)
            if tool == "circle":
                button, diameter = modal._manual_round_marking_controls
                diameter.set(length)
                button.invoke()
            else:
                state.manual_mark_length.set(length)
                state.manual_mark_angle.set("0")
                modal._manual_marking_controls[0].invoke()
            click(state, offset)
            confirm(modal)

        mark(donor, "29")
        if target_previously_marked and target != donor:
            mark(target, "6")
        app.designer_workspace.quantity_model.select(first_version)
        root.update()
        if donor in ("head", "tail"):
            from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
            hole = CircleFeature(6, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(100, 100))
            app.designer_workspace.stash_features(donor, (hole,))
        mark(donor, "12", tool=source_tool)
        if target_previously_marked and target != donor:
            mark(target, "8")
        app.designer_workspace.quantity_model.select(second_version)
        root.update()
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(saved))
        menu.invoke(2)
        root.update()
        snapshot = read_project(saved)["snapshot"]
        assert api.list_ordinary_marking_copy_versions(snapshot, donor) == ((first_version, 2), (second_version, 3))
        digest = sha256(saved.read_bytes()).hexdigest()
        args = dict(source_snapshot=snapshot, source_project_path=saved, source_project_sha256=digest,
                    source_part_key=donor, resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
        with pytest.raises(ValueError, match="EXPLICIT_QUANTITY_VERSION"):
            api.list_saved_endcap_marking_copy_candidates(args)
        first, = api.list_saved_endcap_marking_copy_candidates(dict(args, source_version_id=first_version))
        second, = api.list_saved_endcap_marking_copy_candidates(dict(args, source_version_id=second_version))
        assert first[4] == pytest.approx(12) and second[4] == pytest.approx(29)
        if donor in ("head", "tail"):
            versions = snapshot["quantity"]["versions"]
            assert versions[0][donor + "_features"] == [hole] and not versions[1][donor + "_features"]
        live = current_workspace_marking_source(app)
        geometry = api.selected_normal_marking_inventory(
            target, host._query_fold_designer_render_data(target, build_scene_payload_for_app(app, target)),
        )
        target_args = dict(target_snapshot=snapshot, target_project_path=saved, target_project_sha256=digest,
                           target_part_key=target, target_version_id=first_version,
                           target_live_snapshot=live, target_live_geometry=geometry,
                           resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
        with pytest.raises(ValueError, match="TARGET_EDITOR_SESSION_STALE"):
            api.verify_saved_endcap_marking_copy(
                source_group_id=first[0], source=dict(args, source_version_id=first_version), target=target_args,
            )
        def export_versions(folder):
            from collections import Counter
            for key in ("z", "head", "tail", "door", "base_plate", "ib", "ib_door"):
                getattr(host, f"export_{key}_var").set(key == target)
            folder.mkdir()
            monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(folder))
            export_selected_dxf(host)
            assert not failures, failures
            versions = {}
            for file in folder.glob("*.dxf"):
                drawing = ezdxf.readfile(file)
                assert drawing.header["$INSUNITS"] == 4 and not drawing.audit().errors
                modelspace = drawing.modelspace()
                quantity, = (e.plain_text() for e in modelspace.query('MTEXT[layer=="CHECK"]')
                             if e.plain_text().startswith("Q"))
                assert quantity not in versions
                ink = Counter()
                for entity in modelspace.query('*[layer=="MARKING"]'):
                    if entity.dxftype() == "CIRCLE":
                        key = ("circle", tuple(entity.dxf.center), entity.dxf.radius * 2)
                    else:
                        assert entity.dxftype() == "LWPOLYLINE"
                        key = ("line", tuple(map(tuple, entity.get_points("xy"))))
                    ink[key] += 1
                versions[quantity] = ink
            return versions

        before_export = export_versions(tmp_path / "before-copy-dxf")
        if target_previously_marked:
            assert set(before_export) == {"Q2", "Q3"}
        else:
            # Before either variant has ink the identical blanks are one Q5 output.
            assert set(before_export) == {"Q5"}
            blank = before_export["Q5"]
            before_export = {"Q2": blank.copy(), "Q3": blank.copy()}
        if target == donor:
            selected_target = dict(target_args, target_version_id=second_version)
            with pytest.raises(ValueError, match="MANUAL_COPY_SAME_PHYSICAL_OWNER"):
                api.verify_saved_endcap_marking_copy(
                    source_group_id=second[0], source=dict(args, source_version_id=second_version),
                    target=selected_target,
                )
            duplicate = tmp_path / "saved-as.p6fold"
            duplicate.write_bytes(saved.read_bytes())
            with pytest.raises(ValueError, match="MANUAL_COPY_SAME_PHYSICAL_OWNER"):
                api.verify_saved_endcap_marking_copy(
                    source_group_id=first[0], source=dict(args, source_version_id=first_version,
                                                          source_project_path=duplicate),
                    target=selected_target,
                )
        modal, state = editor(target)
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(saved))
        monkeypatch.setattr(simpledialog, "askstring", lambda *args, **kwargs: label)
        monkeypatch.setattr(simpledialog, "askinteger", lambda *args, **kwargs: 1)
        state.manual_mark_copy_button.invoke()
        root.update()
        click(state, 35)
        marks = tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert len(marks) == (2 if target_previously_marked else 1), state.manual_mark_status.cget("text")
        if source_tool == "circle":
            assert api.is_manual_round_mark(marks[-1]) and marks[-1].diameter == 12
        else:
            assert abs(marks[-1].points[1].x - marks[-1].points[0].x) == pytest.approx(12)
        confirm(modal)
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(copied))
        menu.invoke(2)
        root.update()
        open_saved(copied)
        final = read_project(copied)["snapshot"]
        for key in (donor, target):
            for version in (first_version, second_version):
                before = (api.read_quantity_physical_marking(snapshot, key, version_id=version) or {}).get("features", ())
                after = (api.read_quantity_physical_marking(final, key, version_id=version) or {}).get("features", ())
                assert after == marks if (key, version) == (target, second_version) else after == before
        after_export = export_versions(tmp_path / "version-copy-dxf")
        assert set(after_export) == {"Q2", "Q3"}
        assert after_export["Q2"] == before_export["Q2"]
        clone = marks[-1]
        expected = (("circle", (clone.offset.x, clone.offset.y, 0), clone.diameter)
                    if source_tool == "circle" else
                    ("line", tuple((p.x, p.y) for p in clone.points)))
        before_export["Q3"][expected] += 1
        assert after_export["Q3"] == before_export["Q3"]
        assert sha256(saved.read_bytes()).hexdigest() == digest
    finally:
        root.destroy()


def test_saved_external_box_piece_copy_to_scoped_receiving_bay(tmp_path):
    from tests.test_issue3414_scoped_marking_proto import test_external_box_piece_donor_to_explicit_receiving_bay
    test_external_box_piece_donor_to_explicit_receiving_bay(tmp_path)


@pytest.mark.parametrize(("donor_key", "shape"), [("head", "line"), ("door", "line"), ("head", "circle")])
def test_saved_ordinary_vault_literal_copy_to_scoped_receiving_bay(tmp_path, donor_key, shape):
    from tests.test_issue3414_scoped_marking_proto import test_external_verified_ordinary_vault_literal_to_selected_receiving_bay
    test_external_verified_ordinary_vault_literal_to_selected_receiving_bay(tmp_path, donor_key, shape)


def test_saved_all_three_external_box_pieces_to_scoped_receiving_bay(tmp_path):
    from tests.test_issue3414_scoped_marking_proto import test_external_all_three_box_piece_donors_to_selected_receiving_bay
    test_external_all_three_box_piece_donors_to_selected_receiving_bay(tmp_path)

@pytest.mark.parametrize(("source_key", "key"), [
    ("head", "box_body:right_side"), ("tail", "box_body:back"),
    ("door", "box_body:left_side"), ("base_plate", "box_body:right_side"),
])
def test_saved_vault_stock_copies_into_exact_split_body_piece(tmp_path, source_key, key):
    from copy import deepcopy
    from dataclasses import replace
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_door_to_custom_target import make_saved_vault_endcap_donor
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    source, mark = make_saved_vault_endcap_donor(tmp_path, source_key)
    choice, = api.list_saved_endcap_marking_copy_groups(source)
    path = tmp_path / "box.p6fold"
    fixture = Path(__file__).parent / "fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold"
    path.write_bytes(fixture.read_bytes())
    saved = read_project(path)["snapshot"]
    live = {**saved, "box_body_structure": saved["workspace"]["box_body_structure"]}
    geometry = api.resolve_saved_ordinary_copy_geometry(saved, key)
    draft, opened = api.open_box_body_piece_marking_modal_source(live, geometry, key)
    assert api.supports_saved_box_body_piece_copy_target(opened)
    def fp(p): return sha256(Path(p).read_bytes()).hexdigest(), Path(p).stat().st_mtime_ns
    target = dict(target_snapshot=saved, target_project_path=path, target_project_sha256=fp(path)[0],
                  target_part_key=key, target_live_snapshot=live, target_live_geometry=geometry,
                  target_opened_receipt=opened, resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    before = api.save_selected_resolved_manufacturing_dxf(live, geometry, {"box_body": True},
                tmp_path/"before", read_current_owner_source=lambda:(live, geometry))
    protected = {p:fp(p) for p in (path, source["source_project_path"], *before.values())}
    def verify(**changes):
        return api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source, target={**target, **changes})
    selected, receipt = verify()
    assert selected == mark and receipt.owner_id == opened.owner_id
    unmarked=tmp_path/f"{source_key}-unmarked.p6fold"
    unmarked_source={**source,"source_project_path":unmarked,"source_project_sha256":fp(unmarked)[0],
                     "source_snapshot":read_project(unmarked)["snapshot"]}
    with pytest.raises(ValueError,match="MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED"):
        api.list_saved_endcap_marking_copy_groups(unmarked_source)
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(source_group_id=choice,source=unmarked_source,target=target)
    if source_key=="head":
        other=tmp_path/"wrong-family";other.mkdir()
        receiving,_=make_saved_vault_endcap_donor(other,"head",fixture="issue3414_r5_single_bay_top_frame.p6fold")
        receiving_choice,=api.list_saved_endcap_marking_copy_groups(receiving)
        with pytest.raises(ValueError,match="MANUAL_COPY_BOX_BODY_ORDINARY_SOURCE_REQUIRED"):
            api.verify_saved_endcap_marking_copy(source_group_id=receiving_choice,source=receiving,target=target)
    for wrong in (None, replace(opened, part_key="box_body:front"),
                  replace(opened, source_sha256="0"*64), replace(opened, owner_id="wrong")):
        with pytest.raises(ValueError, match="MANUAL_COPY_TARGET_EDITOR_SESSION_STALE"):
            verify(target_opened_receipt=wrong)
    with pytest.raises(ValueError, match="MANUAL_COPY_TARGET_SAVED_SOURCE_CHANGED"):
        verify(target_project_sha256="0"*64)
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source={**source,"source_project_sha256":"0"*64}, target=target)
    wrong_structure = deepcopy(live)
    wrong_structure["box_body_structure"] = api.activate_structure_with_defaults(live["box_body_structure"], "integral", 800)
    with pytest.raises(ValueError, match="MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED"):
        verify(target_live_snapshot=wrong_structure)
    with pytest.raises(ValueError):
        api.place_saved_endcap_marking_copy(source_group_id=choice, source=source,target=target,
            target_features=draft.saved_marks,target_position=Vec2(-1000,-1000))
    centre = opened.context.render_data.material.representative_point()
    clone = api.place_saved_endcap_marking_copy(source_group_id=choice, source=source,target=target,
        target_features=draft.saved_marks,target_position=Vec2(centre.x,centre.y+30))
    workspace = Phase6DesignerWorkspace.from_snapshot(saved)
    assert workspace.commit_box_body_piece_marking(draft, (*draft.saved_marks,clone), read_current=lambda:(live,geometry))
    updated = workspace.snapshot()
    final_path=write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":{**saved,"workspace":updated,api.ROOT_MARKING_STORE_KEY:updated[api.ROOT_MARKING_STORE_KEY]}})
    final = read_project(final_path)["snapshot"]
    final = {**final, "box_body_structure":final["workspace"]["box_body_structure"]}
    final_g=api.resolve_saved_ordinary_copy_geometry(final,key)
    final_draft,_=api.open_box_body_piece_marking_modal_source(final,final_g,key)
    assert final_draft.saved_marks==(*draft.saved_marks,clone)
    assert final_draft.owner_id and (draft.owner_id is None or final_draft.owner_id==draft.owner_id)
    after=api.save_selected_resolved_manufacturing_dxf(final, final_g, {"box_body":True},
                tmp_path/"after",read_current_owner_source=lambda:(final,final_g))
    assert len(after)==len(before)==3
    for part in before:
        p,q=before[part],after[part]
        for f in p,q:
            doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
        assert _raw(p,{"CUTTING","BEND","BLIND_HOLE"})==_raw(q,{"CUTTING","BEND","BLIND_HOLE"})
        orig,new=_raw(p,{"MARKING"}),_raw(q,{"MARKING"})
        assert new[:len(orig)]==orig
        assert len(new)==len(orig)+(part==draft.physical_key)
    assert all(fp(p)==v for p,v in protected.items())


@pytest.mark.parametrize(("same_project","source_key","key"),[
    (True,"box_body:left_side","box_body:right_side"),
    (True,"box_body:back","box_body:left_side"),
    (False,"box_body:right_side","box_body:back"),
])
def test_verified_split_body_copy_between_distinct_physical_pieces(tmp_path,same_project,source_key,key):
    from copy import deepcopy
    from dataclasses import replace
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_scoped_marking_proto import _three_marked_box_donor
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    def fp(p):return sha256(Path(p).read_bytes()).hexdigest(),Path(p).stat().st_mtime_ns
    fixture=Path(__file__).parent/"fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold"
    path=tmp_path/"target.p6fold";path.write_bytes(fixture.read_bytes())
    source_path=path if same_project else _three_marked_box_donor(tmp_path)
    saved=read_project(path)["snapshot"];source_saved=read_project(source_path)["snapshot"]
    live={**saved,"box_body_structure":saved["workspace"]["box_body_structure"]}
    geometry=api.resolve_saved_ordinary_copy_geometry(saved,key)
    draft,opened=api.open_box_body_piece_marking_modal_source(live,geometry,key)
    source=dict(source_snapshot=source_saved,source_project_path=source_path,source_project_sha256=fp(source_path)[0],
                source_part_key=source_key,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    target=dict(target_snapshot=saved,target_project_path=path,target_project_sha256=fp(path)[0],
                target_part_key=key,target_live_snapshot=live,target_live_geometry=geometry,
                target_opened_receipt=opened,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    choice,=api.list_saved_endcap_marking_copy_groups(source)
    def picker(**mods):
        return api.list_saved_box_body_piece_marking_copy_parts(
            **{k:v for k,v in source.items() if k not in ("source_part_key","resolve_saved_geometry")},
            **{k:v for k,v in {**target,**mods}.items() if k!="resolve_saved_geometry"})
    assert source_key in picker() and key not in picker()
    assert picker(target_live_geometry=None)==picker()
    assert picker(target_opened_receipt=None)==()
    assert picker(target_opened_receipt=replace(opened,source_sha256="0"*64))==()
    def verify(**mods):
        return api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,target={**target,**mods})
    mark,receipt=verify()
    assert receipt.owner_id==opened.owner_id
    if same_project:
        # A caller need not duplicate the saved workspace structure at root.
        assert verify(target_live_snapshot=saved)[0]==mark
        donor_live=deepcopy(live)
        donor_draft,donor_receipt=api.open_box_body_piece_marking_modal_source(donor_live,geometry,source_key)
        centre=donor_receipt.context.render_data.material.representative_point()
        changed=api.create_physical_sheet_mark(donor_receipt,(),tool="line",
                    midpoint=Vec2(centre.x,centre.y+45),length=5,angle_deg=0)
        from ae_engine.operator_box_body_piece_marking import prepare_box_body_piece_marking_commit
        structure,ledger=prepare_box_body_piece_marking_commit(donor_live,geometry,donor_draft,(changed,))
        donor_live={**donor_live,"box_body_structure":structure,api.ROOT_MARKING_STORE_KEY:ledger}
        assert source_key not in picker(target_live_snapshot=donor_live)
        with pytest.raises(ValueError,match="MANUAL_COPY_LIVE_DONOR_MARKS_CHANGED"):
            verify(target_live_snapshot=donor_live)
    if draft.owner_id is not None:
        # Saved-as copies with the same durable owner may not masquerade as
        # distinct physical stock, even if their filesystem identity differs.
        bad_source={**source,"source_part_key":key}
        bad_choice,=api.list_saved_endcap_marking_copy_groups(bad_source)
        with pytest.raises(ValueError,match="MANUAL_COPY_SAME_PHYSICAL_OWNER"):
            api.verify_saved_endcap_marking_copy(source_group_id=bad_choice,source=bad_source,target=target)
    with pytest.raises(ValueError,match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice,source={**source,"source_project_sha256":"0"*64},target=target)
    before=api.save_selected_resolved_manufacturing_dxf(live,geometry,{"box_body":True},tmp_path/"before",
                  read_current_owner_source=lambda:(live,geometry))
    protected={p:fp(p) for p in (path,source_path,*before.values())}
    centre=opened.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target,
                  target_features=draft.saved_marks,target_position=Vec2(centre.x,centre.y+30))
    ws=Phase6DesignerWorkspace.from_snapshot(saved)
    assert ws.commit_box_body_piece_marking(draft,(*draft.saved_marks,clone),read_current=lambda:(live,geometry))
    updated=ws.snapshot()
    final_path=write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":{
                **saved,"workspace":updated,api.ROOT_MARKING_STORE_KEY:updated[api.ROOT_MARKING_STORE_KEY]}})
    final=read_project(final_path)["snapshot"];final={**final,"box_body_structure":final["workspace"]["box_body_structure"]}
    final_geometry=api.resolve_saved_ordinary_copy_geometry(final,key)
    final_draft,_=api.open_box_body_piece_marking_modal_source(final,final_geometry,key)
    assert final_draft.saved_marks==(*draft.saved_marks,clone)
    assert final_draft.owner_id and (draft.owner_id is None or final_draft.owner_id==draft.owner_id)
    after=api.save_selected_resolved_manufacturing_dxf(final,final_geometry,{"box_body":True},tmp_path/"after",
                  read_current_owner_source=lambda:(final,final_geometry))
    assert len(before)==len(after)==3
    for part in before:
        p,q=before[part],after[part]
        for f in p,q:
            doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
        assert _raw(p,{"CUTTING","BEND","BLIND_HOLE"})==_raw(q,{"CUTTING","BEND","BLIND_HOLE"})
        old,new=_raw(p,{"MARKING"}),_raw(q,{"MARKING"})
        assert new[:len(old)]==old and len(new)==len(old)+(part==draft.physical_key)
    assert all(fp(p)==v for p,v in protected.items())


@pytest.mark.parametrize(("kind","key"),[
    ("custom","box_body:right_side"),("divider","box_body:back"),("side","box_body:left_side"),
    ("upper","box_body:right_side"),("top","box_body:back"),
])
def test_saved_receipted_derived_donor_to_verified_box_body_piece(tmp_path,kind,key):
    from dataclasses import replace
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA,write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    def fp(p): return sha256(Path(p).read_bytes()).hexdigest(),Path(p).stat().st_mtime_ns
    source,mark=make_saved_receipted_copy_donor(tmp_path,kind)
    # The GUI's explicit owner-selection path is used for stock with
    # Set/Bay identity, including the original upper/top/side special readers.
    owner_args={k:v for k,v in source.items() if k in ("source_snapshot","source_project_path","source_project_sha256")}
    if kind in ("side","upper","top"):
        owners=(api.list_saved_upper_side_frame_marking_copy_owners(side="left",**owner_args) if kind=="side" else
                api.list_saved_upper_panel_marking_copy_owners(**owner_args) if kind=="upper" else
                api.list_saved_upper_top_frame_marking_copy_owners(**owner_args))
        owner,=owners
        source["source_owner_receipt"]=owner
    choice,=api.list_saved_endcap_marking_copy_groups(source)
    path=tmp_path/"target.p6fold"
    path.write_bytes((Path(__file__).parent/"fixtures"/"issue3414_saved_box_body_piece_marking_donor.p6fold").read_bytes())
    saved=read_project(path)["snapshot"]
    live={**saved,"box_body_structure":saved["workspace"]["box_body_structure"]}
    geometry=api.resolve_saved_ordinary_copy_geometry(saved,key)
    draft,opened=api.open_box_body_piece_marking_modal_source(live,geometry,key)
    target=dict(target_snapshot=saved,target_project_path=path,target_project_sha256=fp(path)[0],
                target_part_key=key,target_live_snapshot=live,target_live_geometry=geometry,
                target_opened_receipt=opened,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    before=api.save_selected_resolved_manufacturing_dxf(live,geometry,{"box_body":True},tmp_path/"before",
                read_current_owner_source=lambda:(live,geometry))
    protected={p:fp(p) for p in (path,source["source_project_path"],*before.values())}
    donor,receipt=api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target)
    assert donor==mark and receipt.owner_id==opened.owner_id
    if kind=="custom":
        picker={**owner_args,"target_snapshot":saved,"target_opening_snapshot":live,"target_part_key":key,
                "target_opened_receipt":opened,"target_project_path":path,"target_project_sha256":fp(path)[0]}
        assert api.list_saved_custom_marking_copy_parts(**picker)==((source["source_part_key"],"加強板"),)
        assert api.list_saved_custom_marking_copy_parts(**{**picker,"target_opened_receipt":None})==()
        assert api.list_saved_custom_marking_copy_parts(**{**picker,"target_opened_receipt":replace(opened,source_sha256="0"*64)})==()
    if kind in ("side","upper","top"):
        # A selected donor cannot substitute a forged owner or another part.
        wrong_owner=replace(source["source_owner_receipt"],owner_id="not-the-saved-physical-owner")
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=choice,source={**source,"source_owner_receipt":wrong_owner},target=target)
    for wrong in (None,replace(opened,source_sha256="0"*64),replace(opened,part_key="box_body:front")):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,target={**target,"target_opened_receipt":wrong})
    with pytest.raises(ValueError,match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice,source={**source,"source_project_sha256":"0"*64},target=target)
    with pytest.raises(ValueError):
        api.place_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target,
                  target_features=draft.saved_marks,target_position=Vec2(-1000,-1000))
    c=opened.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target,
                  target_features=draft.saved_marks,target_position=Vec2(c.x,c.y+30))
    ws=Phase6DesignerWorkspace.from_snapshot(saved)
    assert ws.commit_box_body_piece_marking(draft,(*draft.saved_marks,clone),read_current=lambda:(live,geometry))
    updated=ws.snapshot()
    final_path=write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":{
                **saved,"workspace":updated,api.ROOT_MARKING_STORE_KEY:updated[api.ROOT_MARKING_STORE_KEY]}})
    final=read_project(final_path)["snapshot"]
    final={**final,"box_body_structure":final["workspace"]["box_body_structure"]}
    final_g=api.resolve_saved_ordinary_copy_geometry(final,key)
    final_draft,_=api.open_box_body_piece_marking_modal_source(final,final_g,key)
    assert final_draft.saved_marks==(*draft.saved_marks,clone)
    after=api.save_selected_resolved_manufacturing_dxf(final,final_g,{"box_body":True},tmp_path/"after",
                read_current_owner_source=lambda:(final,final_g))
    assert len(before)==len(after)==3
    for part in before:
        p,q=before[part],after[part]
        for f in p,q:
            doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
        assert _raw(p,{"CUTTING","BEND","BLIND_HOLE"})==_raw(q,{"CUTTING","BEND","BLIND_HOLE"})
        old,new=_raw(p,{"MARKING"}),_raw(q,{"MARKING"})
        assert new[:len(old)]==old and len(new)==len(old)+(part==draft.physical_key)
    assert all(fp(p)==v for p,v in protected.items())

@pytest.mark.parametrize("shape", ("line", "circle"))
def test_saved_external_scoped_base_plate_copy_to_explicit_bay(tmp_path, shape):
    from tests.test_issue3414_scoped_marking_proto import test_saved_scoped_external_literal_to_explicit_bay
    test_saved_scoped_external_literal_to_explicit_bay(tmp_path, shape)

@pytest.mark.parametrize(("target_key","shape"), (("head","line"),("door","circle")))
def test_saved_scoped_receiving_literal_to_vault_target(tmp_path, target_key, shape):
    from tests.test_issue3414_scoped_marking_proto import test_scoped_receiving_donor_to_normal_vault_target
    test_scoped_receiving_donor_to_normal_vault_target(tmp_path,target_key,shape)


def test_scoped_receiving_base_plate_literal_to_verified_split_body_piece(tmp_path):
    from copy import deepcopy
    from pathlib import Path
    from hashlib import sha256
    from dataclasses import replace
    import ezdxf
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_scoped_marking_proto import _marked_external_scoped_donor, _ids
    from tests.test_issue3414_box_body_piece_marking_export import _raw
    from ae_engine.operator_manual_marking_copy import _verified_scoped_donor_rows

    def fp(path):
        path=Path(path)
        return sha256(path.read_bytes()).hexdigest(),path.stat().st_mtime_ns

    donor_path=_marked_external_scoped_donor(tmp_path,"line")
    donor_saved=read_project(donor_path)["snapshot"]
    source_owner,_=_ids(donor_saved)
    mark,=donor_saved[api.SCOPED_BASE_PLATE_MARKS][source_owner]["features"]
    source=dict(source_snapshot=donor_saved,source_project_path=donor_path,
        source_project_sha256=fp(donor_path)[0],source_part_key="base_plate",
        resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    key="box_body:right_side"
    target_path=tmp_path/"body-destination.p6fold"
    target_path.write_bytes((Path(__file__).parent/"fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold").read_bytes())
    saved=read_project(target_path)["snapshot"]
    live={**saved,"box_body_structure":saved["workspace"]["box_body_structure"]}
    geometry=api.resolve_saved_ordinary_copy_geometry(saved,key)
    draft,opened=api.open_box_body_piece_marking_modal_source(live,geometry,key)
    assert api.supports_saved_box_body_piece_copy_target(opened)
    target=dict(target_snapshot=saved,target_project_path=target_path,target_project_sha256=fp(target_path)[0],
        target_part_key=key,target_live_snapshot=live,target_live_geometry=geometry,
        target_opened_receipt=opened,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    # Build the existing receipt-bound literal selection from the actual
    # source and target. Before the new receiving route, Verify rejects it
    # as though only Vault root stock could be a destination.
    binding=(str(target_path.resolve()),target["target_project_sha256"],opened.part_key,opened.owner_id,opened.source_sha256)
    row,=_verified_scoped_donor_rows(str(donor_path.resolve()),donor_saved,source["source_project_sha256"],opened,binding)
    assert row[0]==source_owner and row[4]=="line"
    source_id=row[3]
    scoped=dict(source,source_scoped_owner_id=source_owner)
    actual,current=api.verify_saved_endcap_marking_copy(source_group_id=source_id,source=scoped,target=target)
    assert actual==mark and current.owner_id==opened.owner_id
    assert not api.list_saved_scoped_donor_to_vault_copy_candidates(source=source,target=target)
    assert api.list_saved_scoped_donor_to_ordinary_copy_candidates(source=source,target=target)==(row,)
    with pytest.raises(ValueError,match="MANUAL_COPY_SAME_PHYSICAL_PROJECT"):
        api.verify_saved_endcap_marking_copy(source_group_id=source_id,source={
            **scoped,"source_project_path":target_path,"source_snapshot":saved,
            "source_project_sha256":fp(target_path)[0]},target=target)
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(source_group_id=source_id,
            source={**scoped,"source_scoped_owner_id":_ids(donor_saved)[1]},target=target)
    with pytest.raises(ValueError,match="MANUAL_COPY_SCOPED_ORDINARY_TARGET_REQUIRED"):
        api.verify_saved_endcap_marking_copy(source_group_id=source_id,source=scoped,
            target={**target,"target_live_snapshot":{**live,"model":"金庫型"}})

    for wrong in (None,replace(opened,part_key="box_body:back"),replace(opened,source_sha256="0"*64)):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=source_id,source=scoped,
                target={**target,"target_opened_receipt":wrong})
    with pytest.raises(ValueError,match="SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=source_id,source={**scoped,"source_project_sha256":"0"*64},target=target)
    with pytest.raises(ValueError,match="TARGET_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=source_id,source=scoped,target={**target,"target_project_sha256":"0"*64})
    wrong=deepcopy(live)
    wrong["box_body_structure"]=api.activate_structure_with_defaults(live["box_body_structure"],"integral",800)
    with pytest.raises(ValueError,match="TARGET_LIVE_OWNER_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=source_id,source=scoped,target={**target,"target_live_snapshot":wrong})
    before=api.save_selected_resolved_manufacturing_dxf(live,geometry,{"box_body":True},tmp_path/"before",
            read_current_owner_source=lambda:(live,geometry))
    protected={p:fp(p) for p in (donor_path,target_path,*before.values())}
    with pytest.raises(ValueError):
        api.place_saved_endcap_marking_copy(source_group_id=source_id,source=scoped,target=target,
            target_features=draft.saved_marks,target_position=Vec2(-1000,-1000))
    centre=opened.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(source_group_id=source_id,source=scoped,target=target,
        target_features=draft.saved_marks,target_position=Vec2(centre.x,centre.y+30))
    workspace=Phase6DesignerWorkspace.from_snapshot(saved)
    assert workspace.commit_box_body_piece_marking(draft,(*draft.saved_marks,clone),read_current=lambda:(live,geometry))
    ws=workspace.snapshot()
    final=read_project(write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,
          "snapshot":{**saved,"workspace":ws,api.ROOT_MARKING_STORE_KEY:ws[api.ROOT_MARKING_STORE_KEY]}}))["snapshot"]
    final={**final,"box_body_structure":final["workspace"]["box_body_structure"]}
    final_g=api.resolve_saved_ordinary_copy_geometry(final,key)
    final_draft,_=api.open_box_body_piece_marking_modal_source(final,final_g,key)
    assert final_draft.saved_marks==(*draft.saved_marks,clone)
    after=api.save_selected_resolved_manufacturing_dxf(final,final_g,{"box_body":True},tmp_path/"after",
          read_current_owner_source=lambda:(final,final_g))
    assert len(before)==len(after)==3
    for part in before:
        old,new=before[part],after[part]
        for f in old,new:
            doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
        assert _raw(old,{"CUTTING","BEND","BLIND_HOLE"})==_raw(new,{"CUTTING","BEND","BLIND_HOLE"})
        prior,current=_raw(old,{"MARKING"}),_raw(new,{"MARKING"})
        assert current[:len(prior)]==prior and len(current)==len(prior)+(part==draft.physical_key)
    assert all(fp(p)==value for p,value in protected.items())


def test_same_project_scoped_receiving_donor_to_split_piece_keeps_nfb_export_gate(tmp_path):
    from copy import deepcopy
    from pathlib import Path
    from hashlib import sha256
    from dataclasses import replace
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ae_engine.sheetmetal_drawing import LinePrimitive
    from tests.test_issue3414_scoped_marking_proto import _real_source, _resize, _ids

    def fp(path):
        path = Path(path)
        return sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns

    fixture = Path(__file__).parent / "fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold"
    original = read_project(fixture)["snapshot"]
    key = "box_body:right_side"
    original_live = {**original, "box_body_structure": original["workspace"]["box_body_structure"]}
    original_geometry = api.resolve_saved_ordinary_copy_geometry(original, key)
    old_dxf = api.save_selected_resolved_manufacturing_dxf(
        original_live, original_geometry, {"box_body": True}, tmp_path / "old-dxf",
        read_current_owner_source=lambda: (original_live, original_geometry),
    )
    assert len(old_dxf) == 3
    protected = {path: fp(path) for path in old_dxf.values()}

    s = deepcopy(original)
    real = _resize(_real_source(), 1)
    for field in ("receiving_layout", "active_mode", "multi_door_enabled", "door_layout_scope",
                  "door_layout_columns", "inner_doors", "door_fold_l", "door_fold_r", "door_fold_t",
                  "door_fold_b", "door_handle_edges", "door_nameplate_center_datum_top",
                  "nfb_config_submitted", "nfb_config", "_receiving_runtime_selection"):
        s[field] = deepcopy(real[field])
    s["existing_parts"].append("base_plate")
    s["workspace"]["existing_parts"].append("base_plate")
    owner, = _ids(s)
    donor = api.open_physical_sheet_marking("base_plate", snapshot=s, selection=(0, 0), expected_owner=owner)
    guide = next(p for p in donor.context.render_data.scene.primitives
                 if isinstance(p, LinePrimitive) and p.layer == "BEND")
    centre = Vec2((guide.p1.x + guide.p2.x) / 2 + 15, (guide.p1.y + guide.p2.y) / 2)
    mark = api.create_physical_sheet_mark(donor, (), tool="line", midpoint=centre, length=8., angle_deg=90)
    s[api.SCOPED_BASE_PLATE_MARKS] = api.commit_physical_sheet_marking(donor, donor, (mark,)).scoped_store
    path = write_project(tmp_path / "same.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": s})
    saved = read_project(path)["snapshot"]
    live = {**saved, "box_body_structure": saved["workspace"]["box_body_structure"]}
    geometry = api.resolve_saved_ordinary_copy_geometry(saved, key)
    draft, opened = api.open_box_body_piece_marking_modal_source(live, geometry, key)
    assert api.supports_saved_box_body_piece_copy_target(opened)
    source = dict(source_snapshot=saved, source_project_path=path, source_project_sha256=fp(path)[0],
                  source_part_key="base_plate", resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    target = dict(target_snapshot=saved, target_project_path=path, target_project_sha256=fp(path)[0],
                  target_part_key=key, target_live_snapshot=live, target_live_geometry=geometry,
                  target_opened_receipt=opened, resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    # NFB auto-side export is still not eligible. Copying ink must not alter
    # that manufacturing decision or old existing DXFs.
    with pytest.raises(ValueError, match="ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED"):
        api.save_selected_resolved_manufacturing_dxf(live, geometry, {"box_body": True}, tmp_path / "old-dxf",
            read_current_owner_source=lambda: (live, geometry))
    row, = api.list_saved_scoped_donor_to_ordinary_copy_candidates(source=source, target=target)
    assert row[0] == owner and row[4] == "line"
    source = {**source, "source_scoped_owner_id": owner}
    token = row[3]
    copied, current = api.verify_saved_endcap_marking_copy(source_group_id=token, source=source, target=target)
    assert copied == mark and current.part_key == key
    source_fp = fp(path)
    changed = deepcopy(live); changed[api.SCOPED_BASE_PLATE_MARKS] = {}
    with pytest.raises(ValueError, match="SCOPED_COPY_LIVE_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=token, source=source,
            target={**target, "target_live_snapshot": changed})
    assert not api.list_saved_scoped_donor_to_ordinary_copy_candidates(source=source,
            target={**target, "target_live_snapshot": changed})
    for bad in ({**source, "source_project_sha256": "0" * 64},
                {**source, "source_scoped_owner_id": "bogus"}):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=token, source=bad, target=target)
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(source_group_id=token, source=source,
            target={**target, "target_opened_receipt": replace(opened, source_sha256="0" * 64)})
    wrong = _resize(deepcopy(live), 2)
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(source_group_id=token, source=source,
            target={**target, "target_live_snapshot": wrong})
    pt = opened.context.render_data.material.representative_point()
    clone = api.place_saved_endcap_marking_copy(source_group_id=token, source=source, target=target,
        target_features=draft.saved_marks, target_position=Vec2(pt.x, pt.y + 30))
    workspace = Phase6DesignerWorkspace.from_snapshot(saved)
    assert workspace.commit_box_body_piece_marking(draft, (*draft.saved_marks, clone), read_current=lambda: (live, geometry))
    ws = workspace.snapshot()
    final = read_project(write_project(tmp_path / "copied.p6fold", {"schema": PROJECT_SCHEMA,
        "snapshot": {**saved, "existing_parts": ws["existing_parts"], "workspace": ws, api.ROOT_MARKING_STORE_KEY: ws[api.ROOT_MARKING_STORE_KEY]}}))["snapshot"]
    final = {**final, "box_body_structure": final["workspace"]["box_body_structure"]}
    final_g = api.resolve_saved_ordinary_copy_geometry(final, key)
    final_draft, final_receipt = api.open_box_body_piece_marking_modal_source(final, final_g, key)
    assert final_draft.saved_marks == (*draft.saved_marks, clone)
    assert final_receipt.owner_id != owner
    assert final[api.SCOPED_BASE_PLATE_MARKS] == saved[api.SCOPED_BASE_PLATE_MARKS]
    assert set(saved[api.ROOT_MARKING_STORE_KEY]["records"]) <= set(final[api.ROOT_MARKING_STORE_KEY]["records"])
    for previous, record in saved[api.ROOT_MARKING_STORE_KEY]["records"].items():
        assert final[api.ROOT_MARKING_STORE_KEY]["records"][previous] == record
    with pytest.raises(ValueError, match="ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED"):
        api.save_selected_resolved_manufacturing_dxf(final, final_g, {"box_body": True}, tmp_path / "old-dxf",
            read_current_owner_source=lambda: (final, final_g))
    assert fp(path) == source_fp and all(fp(p) == v for p, v in protected.items())


def make_same_project_scoped_split_donor(path):
    """Real accepted single-Bay snapshot, original NFB and original scoped owner."""
    from copy import deepcopy
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from ae_engine.sheetmetal_drawing import LinePrimitive
    from tests.test_issue3414_scoped_marking_proto import _real_source, _resize, _ids

    fixture=Path(__file__).parent/"fixtures/issue3414_r5_single_bay_top_frame.p6fold"
    source=read_project(fixture)["snapshot"]
    real=_resize(_real_source(),1)
    config=real["receiving_layout"]["sets"][0]["bays"][0]["nfb_config"]
    source["receiving_layout"]=api.update_receiving_bay(
        source["receiving_layout"],set_index=0,bay_index=0,
        nfb_config_submitted=True,nfb_config=deepcopy(config),
    )
    source=api.project_receiving_bay_legacy_aliases(source,set_index=0,bay_index=0)
    owner,=_ids(source)
    donor=api.open_physical_sheet_marking("base_plate",snapshot=source,selection=(0,0),expected_owner=owner)
    guide=next(p for p in donor.context.render_data.scene.primitives
               if isinstance(p,LinePrimitive) and p.layer=="BEND")
    centre=Vec2((guide.p1.x+guide.p2.x)/2+15,(guide.p1.y+guide.p2.y)/2)
    mark=api.create_physical_sheet_mark(donor,(),tool="line",midpoint=centre,length=8.,angle_deg=90)
    source[api.SCOPED_BASE_PLATE_MARKS]=api.commit_physical_sheet_marking(donor,donor,(mark,)).scoped_store
    return write_project(path,{"schema":PROJECT_SCHEMA,"snapshot":source})


@pytest.mark.parametrize("key,second_back_mode", [
    ("box_body:right_side", "FULL"), ("box_body:back", "HALF"),
])
def test_expanded_receiving_root_piece_marks_cannot_disappear_in_multibay_writer(tmp_path, key, second_back_mode):
    """The single-Bay root occupant is not a per-Bay export witness."""
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path
    import ezdxf
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_box_body_piece_marking_confirm import marks
    from tests.test_issue3414_scoped_marking_proto import _real_source, _resize
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from ae_engine.operator_box_body_piece_marking import box_body_piece_marking_owner

    single = read_project(make_same_project_scoped_split_donor(tmp_path / "one.p6fold"))["snapshot"]
    live = {**single, "box_body_structure": single["workspace"]["box_body_structure"]}
    geometry = api.resolve_saved_ordinary_copy_geometry(single, key)
    draft, _ = api.open_box_body_piece_marking_modal_source(live, geometry, key)
    workspace = Phase6DesignerWorkspace.from_snapshot(single)
    assert workspace.commit_box_body_piece_marking(draft, (*draft.saved_marks, *marks(geometry, key)),
        read_current=lambda: (live, geometry))
    state = workspace.snapshot()
    marked = read_project(write_project(tmp_path / "one-marked.p6fold", {"schema": PROJECT_SCHEMA,
        "snapshot": {**single, "workspace": state, api.ROOT_MARKING_STORE_KEY: state[api.ROOT_MARKING_STORE_KEY]}}))["snapshot"]
    marked = {**marked, "box_body_structure": marked["workspace"]["box_body_structure"]}
    confirmed, _ = api.open_box_body_piece_marking_modal_source(marked,
        api.resolve_saved_ordinary_copy_geometry(marked, key), key)
    assert confirmed.owner_id and len(confirmed.saved_marks) == 2
    # Real Main may retain serialized feature dictionaries in its input cache.
    # Its selected export planner must receive the decoded Workspace ledger.
    from types import SimpleNamespace
    import json
    from gui_modules.project.export_actions import _export_selected_resolved_parts
    encoded = json.loads((tmp_path / "one-marked.p6fold").read_text(encoding="utf-8"))["snapshot"]
    raw = deepcopy(marked)
    raw[api.ROOT_MARKING_STORE_KEY]=encoded[api.ROOT_MARKING_STORE_KEY]
    actual_geometry=_provider(marked)[0](0,0)
    designer = SimpleNamespace(_phase6_input_snapshot=raw,
        designer_workspace=Phase6DesignerWorkspace.from_snapshot(marked),
        state=SimpleNamespace(profiles={},profiles_vault={"箱身":marked["workspace"].get("box_body_profile",[])}),
        baseline_model_var=SimpleNamespace(get=lambda:marked["model"]),
        _phase6_box_whd={k:marked[k] for k in ("w","h","d")},
        _phase6_resolve_manufacturing_geometry=lambda: actual_geometry)
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    current_workspace_marking_source(designer)
    flags = {"box_body": True}
    names, errors = _export_selected_resolved_parts(SimpleNamespace(fold_designer_app=designer),
        tmp_path/"original-main-dxf",flags)
    assert not errors and len(names)==6
    for name in names:
        doc=ezdxf.readfile(tmp_path/"original-main-dxf"/name)
        assert doc.units==4 and not doc.audit().errors

    expanded = _resize(deepcopy(marked), 2)
    real = _real_source()
    for i in range(2):
        config = real["receiving_layout"]["sets"][0]["bays"][i]["nfb_config"]
        expanded["receiving_layout"] = api.update_receiving_bay(
            expanded["receiving_layout"], set_index=0, bay_index=i,
            nfb_config_submitted=True, nfb_config=deepcopy(config))
    expanded["receiving_layout"] = api.update_receiving_bay(
        expanded["receiving_layout"], set_index=0, bay_index=1, back_panel_mode=second_back_mode)
    expanded = api.project_receiving_bay_legacy_aliases(expanded, set_index=0, bay_index=0)
    path = write_project(tmp_path / "two-marked-root.p6fold", {"schema": PROJECT_SCHEMA,
        "snapshot": expanded})
    saved = read_project(path)["snapshot"]
    assert box_body_piece_marking_owner(saved, key) == confirmed.owner_id
    assert saved[api.ROOT_MARKING_STORE_KEY]["records"][confirmed.owner_id]["features"] == confirmed.saved_marks
    with pytest.raises(ValueError, match="ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED"):
        api.require_existing_normal_owner_marking_route(saved, {"box_body": True}, ordinary=False)

    # Produce a true prior unmarked batch; a renderer may not silently discard
    # the saved occupant's ink just because it supplies ordinary fresh stock.
    clean = deepcopy(saved)
    clean[api.ROOT_MARKING_STORE_KEY] = {"schema_version": 1, "records": {}}
    clean["workspace"][api.ROOT_MARKING_STORE_KEY] = clean[api.ROOT_MARKING_STORE_KEY]
    flags = {"box_body": True}
    folder = tmp_path / "existing"
    provider, _ = _provider(clean)
    prior = api.export_current_receiving_multibay_dxf(clean, physical_bay_geometry_provider=provider,
        flags=flags, output_dir=folder, pre_commit_guard=lambda: None)
    assert len(prior) == 12
    for value in prior.values():
        d = ezdxf.readfile(value)
        assert d.units == 4 and not d.audit().errors
    def fingerprint(p):
        p = Path(p)
        return sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns
    protected = {p: fingerprint(p) for p in (*prior.values(), path)}
    # A runtime-only alias for another Bay is not retirement of the saved
    # singleton root owner, even if that Bay has a different rear panel mode.
    for current in (saved, api.project_receiving_bay_legacy_aliases(saved, set_index=0, bay_index=1)):
        provider, calls = _provider(current)
        for export, extra in ((api.export_current_receiving_multibay_dxf, {}),
                              (api.export_grouped_receiving_multibay_dxf, {"group_mode": "ALL"})):
            with pytest.raises(ValueError, match=f"ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED.*{key}"):
                export(current, physical_bay_geometry_provider=provider, flags=flags, output_dir=folder,
                    pre_commit_guard=lambda: None, overwrite=True, **extra)
        assert not calls
    assert all(fingerprint(p) == value for p, value in protected.items())
    # Unselected body ink must not block independently verified head export.
    outputs = api.export_current_receiving_multibay_dxf(saved, physical_bay_geometry_provider=provider,
        flags={"head": True}, output_dir=tmp_path / "head", pre_commit_guard=lambda: None)
    assert len(outputs) == 2
    for value in outputs.values():
        d = ezdxf.readfile(value)
        assert d.units == 4 and not d.audit().errors


def test_prototype_receiving_body_piece_per_bay_identity_lifecycle(tmp_path):
    from copy import deepcopy
    from phase6_project_file import write_project, PROJECT_SCHEMA
    from tests.test_issue3414_scoped_marking_proto import _real_source, _resize
    from ae_engine.receiving_box_body_piece_owner import (
        read_receiving_body_piece_owner, propose_receiving_body_piece_owner,
        require_receiving_body_piece_owner, OCCUPANCY,
    )
    from ae_engine.receiving_shared_settings import edit_setting
    from ae_engine.operator_root_marking_store import _root_store

    src = read_project(make_same_project_scoped_split_donor(tmp_path/"source.p6fold"))["snapshot"]
    src = _resize(src, 2)
    original = _real_source()
    for i in range(2):
        config = original["receiving_layout"]["sets"][0]["bays"][i]["nfb_config"]
        src["receiving_layout"] = api.update_receiving_bay(src["receiving_layout"],
            set_index=0, bay_index=i, nfb_config_submitted=True, nfb_config=deepcopy(config))
    original_store = _root_store(src)
    clean_path=write_project(tmp_path/"two-clean.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":src})
    clean=read_project(clean_path)["snapshot"]
    key = "box_body:right_side"
    def install(snapshot, plan):
        layout, structure, receipt = plan
        return {**snapshot, "receiving_layout": layout, "box_body_structure": structure,
                "workspace": {**snapshot["workspace"], "box_body_structure": structure}}, receipt
    def read(snapshot, key, index):
        return read_receiving_body_piece_owner(snapshot, key, set_index=0, bay_index=index)
    def assign(snapshot, key, index):
        before = deepcopy(snapshot)
        candidate = propose_receiving_body_piece_owner(snapshot, key, set_index=0, bay_index=index)
        assert snapshot == before
        return install(snapshot, candidate)
    assert read(src,key,0) is None and read(src,key,1) is None
    src, a = assign(src,key,0)
    src, b = assign(src,key,1)
    assert a.owner_id != b.owner_id and a.structure_owner_id == b.structure_owner_id
    assert a.source_sha256 != b.source_sha256
    assert a.owner_id not in (a.structure_owner_id,b.structure_owner_id)
    assert read(src,key,0) == a and read(src,key,1) == b
    src, back_a = assign(src,"box_body:back",0)
    src, back = assign(src,"box_body:back",1)
    assert back.owner_id not in (a.owner_id,b.owner_id,back_a.owner_id)
    # Even a genuinely equal saved material seal is not a physical Bay identity.
    assert back_a.source_sha256 == back.source_sha256
    with pytest.raises(ValueError,match="ROOT_MARKING_OWNER_STALE"):
        require_receiving_body_piece_owner(src,back_a,set_index=0,bay_index=1)
    assert _root_store(src) == original_store  # identity alone never grants a mark
    saved = read_project(write_project(tmp_path/"owners.p6fold", {"schema": PROJECT_SCHEMA,"snapshot":src}))["snapshot"]
    assert read(saved,key,0) == a and read(saved,key,1) == b
    assert read(saved,"box_body:back",1) == back
    assert read(saved,"box_body:back",0) == back_a
    # The identity-only source update must not change actual manufacturing.
    import ezdxf
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_box_body_piece_marking_export import _raw
    flags={"box_body":True}
    prior=api.export_current_receiving_multibay_dxf(clean,physical_bay_geometry_provider=_provider(clean)[0],
        flags=flags,output_dir=tmp_path/"prior",pre_commit_guard=lambda:None)
    after=api.export_current_receiving_multibay_dxf(saved,physical_bay_geometry_provider=_provider(saved)[0],
        flags=flags,output_dir=tmp_path/"after",pre_commit_guard=lambda:None)
    assert len(prior)==len(after)==12 and set(prior)==set(after)
    for part in prior:
        old,new=prior[part],after[part]
        a_doc,b_doc=ezdxf.readfile(old),ezdxf.readfile(new)
        assert a_doc.units==b_doc.units==4 and not a_doc.audit().errors and not b_doc.audit().errors
        layers={e.dxf.layer for e in a_doc.modelspace()}|{e.dxf.layer for e in b_doc.modelspace()}
        assert _raw(old,layers)==_raw(new,layers)
    assert require_receiving_body_piece_owner(saved,a,set_index=0,bay_index=0)==a
    with pytest.raises(ValueError,match="ROOT_MARKING_OWNER_STALE"):
        require_receiving_body_piece_owner(saved,a,set_index=0,bay_index=1)
    changed_depth=api.update_receiving_bay(saved["receiving_layout"],set_index=0,bay_index=0,depth=360)
    modified={**saved,"receiving_layout":changed_depth}
    # The original source replay may reject a stale saved fold/dimension
    # alias earlier; retain that authoritative refusal, do not re-sign it.
    with pytest.raises(ValueError,match="RECEIVING_SIDE_LOCK_BAY_DIMENSIONS_MISMATCH"):
        require_receiving_body_piece_owner(modified,a,set_index=0,bay_index=0)
    expanded = _resize(saved,3)
    assert read(expanded,key,1).owner_id==b.owner_id
    with pytest.raises(ValueError,match="ROOT_MARKING_SOURCE_STALE"):
        require_receiving_body_piece_owner(expanded,b,set_index=0,bay_index=1)
    again, same = assign(saved,key,1)
    assert same == b and again["receiving_layout"] == saved["receiving_layout"]
    # Actual shared setting transition must retire only the affected rear piece.
    changed = edit_setting(saved["receiving_layout"],set_index=0,bay_index=1,kind="back_panel_mode",value="HALF")
    from ae_engine.box_body_structure_state import back_panel_mode
    half = {**saved,"receiving_layout":changed}
    half_plan = propose_receiving_body_piece_owner(half,"box_body:back",set_index=0,bay_index=1)
    assert back_panel_mode(half_plan[1]) == back_panel_mode(saved["workspace"]["box_body_structure"])
    assert half_plan[2].owner_id != back.owner_id
    restored = edit_setting(changed,set_index=0,bay_index=1,kind="back_panel_mode",value="FULL")
    assert "box_body:back" not in restored["sets"][0]["bays"][1].get(OCCUPANCY,{})
    restored_saved = {**saved,"receiving_layout":restored}
    assert read(restored_saved,key,0) == a and read(restored_saved,key,1) == b
    assert read(restored_saved,"box_body:back",1) is None
    assert read(restored_saved,"box_body:back",0) == back_a
    _, replacement_back = assign(restored_saved,"box_body:back",1)
    assert replacement_back.owner_id != back.owner_id
    # Topology deletion/re-add reuses the stable locator, NOT the occupant.
    removed = _resize(saved,1)
    readded = _resize(removed,2)
    assert readded["receiving_layout"]["sets"][0]["bays"][1]["stable_id"] == b.bay_id
    assert read(readded,key,1) is None
    with pytest.raises(ValueError,match="ROOT_MARKING_OWNER_STALE"):
        require_receiving_body_piece_owner(readded,b,set_index=0,bay_index=1)
    _, replacement = assign(readded,key,1)
    assert replacement.owner_id != b.owner_id
    # Physical split structure replacement retires the structural generation,
    # so the old Bay occupants cannot be reattached just by reusing the role.
    structure = saved.get("box_body_structure",saved["workspace"]["box_body_structure"])
    retired = api.activate_structure_with_defaults(structure,"integral",800)
    retired = api.activate_structure_with_defaults(retired,"three_piece_side_back_split",800)
    replacement_src={**saved,"box_body_structure":retired,
        "workspace":{**saved["workspace"],"box_body_structure":retired}}
    assert read(replacement_src,key,0) is None and read(replacement_src,key,1) is None
    with pytest.raises(ValueError,match="ROOT_MARKING_OWNER_STALE"):
        require_receiving_body_piece_owner(replacement_src,a,set_index=0,bay_index=0)
    _, new_a=assign(replacement_src,key,0)
    assert new_a.owner_id != a.owner_id and new_a.structure_owner_id != a.structure_owner_id
    forged=deepcopy(saved)
    forged["receiving_layout"]["sets"][0]["bays"][1][OCCUPANCY][key]["owner_id"]=a.owner_id
    with pytest.raises(ValueError,match="RECEIVING_BODY_PIECE_OCCUPANCY_INVALID"):
        read(forged,key,1)
    # Actual pre-existing singleton ink is NOT the generation authority for
    # a new Bay piece and must not be re-bound or cleared by this proposal.
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_box_body_piece_marking_confirm import marks
    old=read_project(tmp_path/"source.p6fold")["snapshot"]
    live={**old,"box_body_structure":old["workspace"]["box_body_structure"]}
    stock=api.resolve_saved_ordinary_copy_geometry(old,key)
    draft,_=api.open_box_body_piece_marking_modal_source(live,stock,key)
    ws=Phase6DesignerWorkspace.from_snapshot(old)
    assert ws.commit_box_body_piece_marking(draft,marks(stock,key),read_current=lambda:(live,stock))
    state=ws.snapshot()
    marked=read_project(write_project(tmp_path/"legacy-marked.p6fold",{"schema":PROJECT_SCHEMA,
        "snapshot":{**old,"workspace":state,api.ROOT_MARKING_STORE_KEY:state[api.ROOT_MARKING_STORE_KEY]}}))["snapshot"]
    marked=_resize(marked,2)
    before=deepcopy(marked)
    with pytest.raises(ValueError,match="ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED"):
        propose_receiving_body_piece_owner(marked,key,set_index=0,bay_index=0)
    assert marked==before


def test_receiving_two_bay_direct_mark_commit_and_bound_writer(tmp_path, monkeypatch):
    from copy import deepcopy
    from hashlib import sha256
    from phase6_project_file import write_project, PROJECT_SCHEMA
    from tests.test_issue3414_scoped_marking_proto import _real_source, _resize
    from ae_engine.receiving_box_body_piece_owner import (
        open_receiving_body_piece_marking_draft as open_draft,
        prepare_receiving_body_piece_marking_commit as prepare,
    )
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    import ezdxf
    src=read_project(make_same_project_scoped_split_donor(tmp_path/"source.p6fold"))["snapshot"]
    src=_resize(src,2)
    real=_real_source()
    for i in range(2):
        cfg=real["receiving_layout"]["sets"][0]["bays"][i]["nfb_config"]
        src["receiving_layout"]=api.update_receiving_bay(src["receiving_layout"],set_index=0,bay_index=i,
            nfb_config_submitted=True,nfb_config=deepcopy(cfg))
    key="box_body:right_side"
    before=deepcopy(src)
    a=open_draft(src,key,set_index=0,bay_index=0)
    assert not a.saved_marks and a.owner_id is None and src==before
    def line(op,length):
        pt=op.receipt.context.render_data.material.representative_point()
        return api.create_physical_sheet_mark(op.receipt,(),tool="line",midpoint=Vec2(pt.x,pt.y),length=length,angle_deg=0.)
    first=line(a,5.)
    with pytest.raises(ValueError,match="ROOT_MARKING_DRAFT_STALE"):
        prepare(src,a,(first,),set_index=0,bay_index=1)
    assert src==before
    initial=prepare(src,a,(first,),set_index=0,bay_index=0)
    assert src==before
    path=write_project(tmp_path/"first.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":initial})
    initial=read_project(path)["snapshot"]
    first_current=open_draft(initial,key,set_index=0,bay_index=0)
    assert first_current.owner_id and first_current.saved_marks==(first,)
    b=open_draft(initial,key,set_index=0,bay_index=1)
    second=line(b,7.)
    final=prepare(initial,b,(second,),set_index=0,bay_index=1)
    final=read_project(write_project(tmp_path/"both.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":final}))["snapshot"]
    a2=open_draft(final,key,set_index=0,bay_index=0);b2=open_draft(final,key,set_index=0,bay_index=1)
    assert a2.owner_id==first_current.owner_id and b2.owner_id!=a2.owner_id
    assert a2.saved_marks==(first,) and b2.saved_marks==(second,)
    assert final[api.ROOT_MARKING_STORE_KEY]["records"][a2.owner_id]["features"]==(first,)
    assert final[api.ROOT_MARKING_STORE_KEY]["records"][b2.owner_id]["features"]==(second,)
    with pytest.raises(ValueError,match="ROOT_MARKING_DRAFT_STALE"):
        prepare(final,b,(second,),set_index=0,bay_index=1)
    prior=api.export_current_receiving_multibay_dxf(src,physical_bay_geometry_provider=_provider(src)[0],
        flags={"box_body":True},output_dir=tmp_path/"prior",pre_commit_guard=lambda:None)
    assert len(prior)==12
    for f in prior.values():
        doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
    from pathlib import Path
    protected={f:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in map(Path,prior.values())}
    provider,calls=_provider(final)
    with pytest.raises(ValueError,match="ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED"):
        api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=provider,
            flags={"box_body":True},output_dir=tmp_path/"prior",overwrite=True,pre_commit_guard=lambda:None)
    assert not calls and all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==fp for f,fp in protected.items())
    # Use the original bound Bay handoff with actual resolved Engine geometry.
    # This is direct Engine coverage, not a native GUI or a fabricated owner.
    from phase6_final_scene_contracts import AssemblyScenePart, AssemblySceneRenderData, FinalSceneViewRequest
    after=api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=_bound_body_mark_test_provider(final),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"marked",pre_commit_guard=lambda:None)
    from tests.test_issue3414_box_body_piece_marking_export import _raw
    assert set(after)==set(prior) and len(after)==12
    targets=0
    for part in prior:
        old,new=prior[part],after[part]
        old_doc,new_doc=ezdxf.readfile(old),ezdxf.readfile(new)
        assert new_doc.units==4 and not new_doc.audit().errors
        layers={e.dxf.layer for e in old_doc.modelspace()}|{e.dxf.layer for e in new_doc.modelspace()}
        assert _raw(old,layers-{"MARKING"})==_raw(new,layers-{"MARKING"})
        orig_marks,after_marks=_raw(old,{"MARKING"}),_raw(new,{"MARKING"})
        if part.endswith("box_body_right_side"):
            assert after_marks[:-1]==orig_marks and len(after_marks)==len(orig_marks)+1
            kind,_,coords=after_marks[-1]
            assert kind=="LWPOLYLINE"
            length=((coords[0][0]-coords[1][0])**2+(coords[0][1]-coords[1][1])**2)**0.5
            assert length==pytest.approx(5 if "bay_1" in part else 7)
            targets+=1
        else:
            assert after_marks==orig_marks
    assert targets==2
    # Real manufacturing resolver adds receiver-owned Joint/Pairing MARKING
    # before the EAR writer. Prove exact original automatic marks independently
    # and reject even one fabricated extra line, not a layer-only whitelist.
    from ae_engine.receiving_box_body_piece_owner import _require_actual_scope_stock
    from ae_engine.manufacturing_scene_access import owner_render_data, replace_owner_render_data
    from ae_engine.manufacturing_export_selection import require_receiving_bound_bay_export_geometry
    from ae_engine.sheetmetal_drawing import DrawingScene, LinePrimitive
    from dataclasses import replace
    auto_provider=_bound_body_mark_test_provider(final,automatic=True)
    handoff=auto_provider(0,0)
    live_geometry=require_receiving_bound_bay_export_geometry(handoff,final["receiving_layout"],set_index=0,bay_index=0)
    for selected_key in ("box_body:right_side","box_body:left_side"):
        opened=open_draft(final,selected_key,set_index=0,bay_index=0)
        actual=owner_render_data(live_geometry,selected_key)
        assert actual.scene!=opened.receipt.context.render_data.scene
        assert actual.metadata["joint_markings"]
        _require_actual_scope_stock(final,opened,live_geometry,set_index=0,bay_index=0)
        invented=LinePrimitive(Vec2(17,20),Vec2(19,20),"MARKING",211)
        corrupt=replace_owner_render_data(live_geometry,selected_key,
            replace(actual,scene=DrawingScene([*actual.scene.primitives,invented])))
        with pytest.raises(ValueError,match="RECEIVING_BODY_PIECE_SAVED_SOURCE_MISMATCH"):
            _require_actual_scope_stock(final,opened,corrupt,set_index=0,bay_index=0)
        if selected_key=="box_body:right_side":
            # Main can display the already verified EAR overlay. Check the
            # complete original overlay through the same public preview seam.
            active=api.project_receiving_bay_legacy_aliases(final,set_index=0,bay_index=0)
            piece,=tuple(p for p in live_geometry.part("box_body").render_data.pieces if p.render_data is actual)
            ear=api.project_receiving_ear_side_piece_2d_preview(active,piece,piece_key=selected_key,
                geometry=live_geometry,dimensions=tuple(active[k] for k in ("w","h","d")),
                sheet_thickness=active["t"],display_only_marking_overlap=True).render_data
            shown=api.project_workspace_owner_marking_display(active,selected_key,ear,resolve_geometry=lambda:live_geometry)
            assert api.OWNER_MARKING_VIEW_DIAGNOSTIC not in shown.metadata
            assert shown.scene.primitives[:-1]==ear.scene.primitives
            assert len(shown.scene.primitives)==len(ear.scene.primitives)+1
            forged=replace(ear,scene=DrawingScene([*ear.scene.primitives,invented]))
            rejected=api.project_workspace_owner_marking_display(active,selected_key,forged,resolve_geometry=lambda:live_geometry)
            assert rejected.scene==forged.scene and api.OWNER_MARKING_VIEW_DIAGNOSTIC in rejected.metadata
    auto_prior=api.export_current_receiving_multibay_dxf(src,physical_bay_geometry_provider=_bound_body_mark_test_provider(src,automatic=True),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"auto-prior",pre_commit_guard=lambda:None)
    auto_after=api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=auto_provider,
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"auto-after",pre_commit_guard=lambda:None)
    assert set(auto_prior)==set(auto_after)==set(prior)
    for part in auto_prior:
        old_doc,new_doc=(ezdxf.readfile(f) for f in (auto_prior[part],auto_after[part]))
        assert old_doc.units==new_doc.units==4 and not old_doc.audit().errors and not new_doc.audit().errors
        layers={e.dxf.layer for e in old_doc.modelspace()}|{e.dxf.layer for e in new_doc.modelspace()}
        assert _raw(auto_prior[part],layers-{"MARKING"})==_raw(auto_after[part],layers-{"MARKING"})
        orig_ink,new_ink=_raw(auto_prior[part],{"MARKING"}),_raw(auto_after[part],{"MARKING"})
        assert new_ink[:len(orig_ink)]==orig_ink
        assert len(new_ink)==len(orig_ink)+(part.endswith("box_body_right_side"))
    with pytest.raises(ValueError,match="RECEIVING_BAY_EXPORT_IDENTITY_MISMATCH"):
        api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=_bound_body_mark_test_provider(final,swap=True),
            require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"prior",overwrite=True,pre_commit_guard=lambda:None)
    assert all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==fp for f,fp in protected.items())

    # Source-SHA drift must be rejected before resolving any selected Bay.
    stale=deepcopy(final)
    stale[api.ROOT_MARKING_STORE_KEY]["records"][a2.owner_id]["source_sha256"]="0"*64
    stale["workspace"][api.ROOT_MARKING_STORE_KEY]=stale[api.ROOT_MARKING_STORE_KEY]
    called=[]
    def stale_provider(si,bi):
        called.append((si,bi))
        return _bound_body_mark_test_provider(stale)(si,bi)
    with pytest.raises(ValueError,match="ROOT_MARKING_SOURCE_STALE"):
        api.export_current_receiving_multibay_dxf(stale,physical_bay_geometry_provider=stale_provider,
            require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"prior",overwrite=True,pre_commit_guard=lambda:None)
    assert not called
    # An unselected stale body receipt does not block the original independent HEAD writer.
    independent=api.export_current_receiving_multibay_dxf(stale,physical_bay_geometry_provider=_bound_body_mark_test_provider(stale),
        require_bay_identity=True,flags={"head":True},output_dir=tmp_path/"head",pre_commit_guard=lambda:None)
    assert len(independent)==2
    for f in independent.values():
        doc=ezdxf.readfile(f)
        assert doc.units==4 and not doc.audit().errors
    assert all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==fp for f,fp in protected.items())
    # Legitimate early source changes or a late live guard refusal may never
    # leave a partially replaced previously qualified batch behind.
    saw_publication=[]
    def late_guard():
        for f,(digest,mtime) in protected.items():
            if f.exists() and sha256(f.read_bytes()).hexdigest()!=digest:
                saw_publication.append(f.name)
                raise ValueError("TEST_LIVE_SOURCE_CHANGED_AFTER_STAGE")
    with pytest.raises(ValueError,match="TEST_LIVE_SOURCE_CHANGED_AFTER_STAGE"):
        api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=_bound_body_mark_test_provider(final),
            require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"prior",overwrite=True,pre_commit_guard=late_guard)
    assert saw_publication
    assert all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==fp for f,fp in protected.items())
    # Direct phase6 transaction seam: the actual workspace and Set/Bay
    # adapter commit the prepared state synchronously, not an alternate mark store.
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from phase6_workspace_controller import Phase6WorkspaceController
    from gui_modules.application.receiving_set_bay_adapter import ReceivingSetBayAdapter
    source=api.project_receiving_bay_legacy_aliases(src,set_index=0,bay_index=0)
    workspace=Phase6DesignerWorkspace.from_snapshot(source)
    main=Phase6WorkspaceController(default_existing_parts=source["existing_parts"])
    adapter=ReceivingSetBayAdapter(source["receiving_layout"])
    def publish():
        main.commit_workspace({**workspace.snapshot(),"receiving_layout":source["receiving_layout"]})
    publish()
    def read_current():
        snap={**source,**workspace.snapshot(),
            "workspace":{**source["workspace"],**workspace.snapshot()}}
        current=main.workspace_snapshot()
        scope=api.selected_receiving_body_piece_marking_scope(snap,key,current_workspace=current)
        return snap,current,scope,_bound_body_mark_test_provider(snap)(scope[0],scope[1])
    snapshot,main_snapshot,scope,bound=read_current()
    # Real selected route must reach the explicit Bay port without touching
    # the legacy role-only render. This verifies GUI routing, not native Tk.
    from types import SimpleNamespace
    from tkinter import messagebox
    from gui_modules.application import physical_part_hole_editor as editor_route
    route_workspace=Phase6DesignerWorkspace.from_snapshot(snapshot)
    # This is the navigation projection already present in a live Main.
    route_workspace.replace_available_parts((*route_workspace.available_parts,key))
    app=SimpleNamespace(designer_workspace=route_workspace,_phase6_input_snapshot=source)
    def legacy_role_render(*args,**kwargs):
        raise AssertionError("Selected physical Bay must not resolve the legacy role surface")
    host=SimpleNamespace(fold_designer_app=app,workspace_controller=main,
        _query_fold_designer_render_data=legacy_role_render)
    presented=[]
    with monkeypatch.context() as patch:
        patch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
        patch.setattr(editor_route,"_open_selected_receiving_body_piece_marking_editor",
            lambda h,k,s:presented.append((h,k,s)))
        editor_route.open_workspace_sheet_editor(host,key)
    assert presented==[(host,key,scope)]
    opened=api.open_selected_receiving_body_piece_marking_draft(
        snapshot,key,scope,bound_geometry=bound,current_workspace=main_snapshot)
    mark=line(opened,8.)
    def commit_layout(expected,candidate,scope, *, box_body_structure,root_marking_store):
        layout=adapter.commit_scoped_body_piece_layout(expected,candidate,scope)
        fields={"receiving_layout":layout,"box_body_structure":box_body_structure,
                api.ROOT_MARKING_STORE_KEY:root_marking_store}
        source.update({**fields,"workspace":{**source["workspace"],**fields}})
    assert workspace.commit_selected_receiving_body_piece_marking(
        opened,(mark,),read_current=read_current,commit_layout=commit_layout)
    publish()
    snapshot,main_snapshot,scope,bound=read_current()
    confirmed=api.open_selected_receiving_body_piece_marking_draft(snapshot,key,scope,
        bound_geometry=bound,current_workspace=main_snapshot)
    assert confirmed.owner_id and confirmed.saved_marks==(mark,)
    assert adapter.layout==main.workspace_snapshot()["receiving_layout"]==source["receiving_layout"]
    # Display uses only the chosen physical Bay, never the other same-role mark.
    from ae_engine.physical_sheet_editor_context import resolve_box_body_piece_manufacturing_witness
    from ae_engine.manufacturing_export_selection import require_receiving_bound_bay_export_geometry
    actual=require_receiving_bound_bay_export_geometry(bound,snapshot["receiving_layout"],set_index=0,bay_index=0)
    _,right=resolve_box_body_piece_manufacturing_witness(actual,key)
    view=api.project_workspace_owner_marking_display(snapshot,key,right,resolve_geometry=lambda:actual)
    assert len(view.scene.primitives)==len(right.scene.primitives)+1
    adapter.select_bay(2)
    source=api.project_receiving_bay_legacy_aliases(source,set_index=0,bay_index=1)
    publish()
    new_snapshot,new_main,new_scope,new_bound=read_current()
    empty=api.open_selected_receiving_body_piece_marking_draft(new_snapshot,key,new_scope,
        bound_geometry=new_bound,current_workspace=new_main)
    assert empty.owner_id is None and not empty.saved_marks
    actual=require_receiving_bound_bay_export_geometry(new_bound,new_snapshot["receiving_layout"],set_index=0,bay_index=1)
    _,right=resolve_box_body_piece_manufacturing_witness(actual,key)
    assert api.project_workspace_owner_marking_display(new_snapshot,key,right,resolve_geometry=lambda:actual) is right
    with pytest.raises(ValueError,match="ROOT_MARKING_DRAFT_STALE"):
        workspace.commit_selected_receiving_body_piece_marking(confirmed,(mark,),read_current=read_current,commit_layout=commit_layout)
    # The literal-copy picker now uses the saved project revision and explicit
    # donor physical owner, not a Bay address or the body root role.
    copy_path=tmp_path/"both.p6fold"
    digest=sha256(copy_path.read_bytes()).hexdigest()
    live=api.project_receiving_bay_legacy_aliases(final,set_index=0,bay_index=1)
    scope=api.selected_receiving_body_piece_marking_scope(live,key,current_workspace=live)
    bound=_bound_body_mark_test_provider(live)(0,1)
    target_draft=api.open_selected_receiving_body_piece_marking_draft(
        live,key,scope,bound_geometry=bound,current_workspace=live)
    ports=dict(project_path=copy_path,project_sha256=digest,saved_snapshot=final,live_snapshot=live,
        opened_target=target_draft.receipt,bound_geometry=bound,current_workspace=live)
    rows=api.list_saved_scoped_body_piece_copy_candidates(**ports)
    assert not any(row[3]==target_draft.owner_id for row in rows)
    source_row,=tuple(row for row in rows if row[:3]==(0,0,key))
    assert source_row[3]==a2.owner_id and source_row[5]=="line" and source_row[8]==pytest.approx(5.)
    assert any(row[2]=="base_plate" for row in rows)
    donor,receipt=api.verify_saved_scoped_body_piece_copy(source_group_id=source_row[4],**ports)
    assert donor==first and receipt.owner_id==b2.owner_id
    centre=target_draft.receipt.context.render_data.material.representative_point()
    clone=api.place_saved_scoped_body_piece_copy(source_group_id=source_row[4],**ports,
        target_features=target_draft.saved_marks,target_position=Vec2(centre.x,centre.y+30))
    base_row=next(row for row in rows if row[2]=="base_plate")
    base_mark,_=api.verify_saved_scoped_body_piece_copy(source_group_id=base_row[4],**ports)
    base_clone=api.place_saved_scoped_body_piece_copy(source_group_id=base_row[4],**ports,
        target_features=(*target_draft.saved_marks,clone),target_position=Vec2(centre.x,centre.y+60))
    assert api.is_manual_mark(base_mark) and api.is_manual_mark(base_clone)
    result=api.prepare_receiving_body_piece_marking_commit(live,target_draft,
        (*target_draft.saved_marks,clone,base_clone),set_index=0,bay_index=1)
    new_source=read_project(write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":result}))["snapshot"]
    assert api.open_receiving_body_piece_marking_draft(new_source,key,set_index=0,bay_index=0).saved_marks==(first,)
    assert api.open_receiving_body_piece_marking_draft(new_source,key,set_index=0,bay_index=1).saved_marks==(second,clone,base_clone)
    assert new_source[api.SCOPED_BASE_PLATE_MARKS]==final[api.SCOPED_BASE_PLATE_MARKS]
    assert sha256(copy_path.read_bytes()).hexdigest()==digest
    # A real donor change invalidates the old selection without accepting a
    # matching part label or reusing the former stock owner.
    changed=api.prepare_receiving_body_piece_marking_commit(live,
        api.open_receiving_body_piece_marking_draft(live,key,set_index=0,bay_index=0),
        (),set_index=0,bay_index=0)
    changed_ports={**ports,"live_snapshot":changed,"current_workspace":changed,
                   "bound_geometry":_bound_body_mark_test_provider(changed)(0,1)}
    with pytest.raises(ValueError,match="SCOPED_COPY_LIVE_SOURCE_CHANGED"):
        api.verify_saved_scoped_body_piece_copy(source_group_id=source_row[4],**changed_ports)

    # Copy one real compound group as well; keep the original local offsets
    # but allocate a fresh group identity, using the common group placer.
    origin=api.open_receiving_body_piece_marking_draft(new_source,key,set_index=0,bay_index=0)
    pt=origin.receipt.context.render_data.material.representative_point()
    group=api.create_physical_sheet_mark(origin.receipt,origin.saved_marks,tool="l",center=Vec2(pt.x,pt.y+60),arm_x=4,arm_y=6)
    grouped=api.prepare_receiving_body_piece_marking_commit(new_source,origin,(*origin.saved_marks,group),
        set_index=0,bay_index=0)
    group_path=write_project(tmp_path/"grouped.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":grouped})
    grouped=read_project(group_path)["snapshot"]
    group_live=api.project_receiving_bay_legacy_aliases(grouped,set_index=0,bay_index=1)
    scope=api.selected_receiving_body_piece_marking_scope(group_live,key,current_workspace=group_live)
    bound=_bound_body_mark_test_provider(group_live)(0,1)
    target=api.open_selected_receiving_body_piece_marking_draft(group_live,key,scope,bound_geometry=bound,current_workspace=group_live)
    ports=dict(project_path=group_path,project_sha256=sha256(group_path.read_bytes()).hexdigest(),
        saved_snapshot=grouped,live_snapshot=group_live,opened_target=target.receipt,
        bound_geometry=bound,current_workspace=group_live)
    group_row,=tuple(row for row in api.list_saved_scoped_body_piece_copy_candidates(**ports) if row[:3]==(0,0,key) and row[5]=="l")
    clone_group=api.place_saved_scoped_body_piece_copy(source_group_id=group_row[4],**ports,
        target_features=target.saved_marks,target_position=Vec2(centre.x,centre.y+90))
    assert api.group_parameters(clone_group)["group_id"]!=api.group_parameters(group)["group_id"]
    assert api.group_parameters(clone_group)["members"]==api.group_parameters(group)["members"]
    assert api.group_parameters(group)["kind"]==api.group_parameters(clone_group)["kind"]
    completed=api.prepare_receiving_body_piece_marking_commit(group_live,target,
        (*target.saved_marks,clone_group),set_index=0,bay_index=1)
    completed=read_project(write_project(tmp_path/"copied_group.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":completed}))["snapshot"]
    source_marks=api.open_receiving_body_piece_marking_draft(completed,key,set_index=0,bay_index=0).saved_marks
    target_marks=api.open_receiving_body_piece_marking_draft(completed,key,set_index=0,bay_index=1).saved_marks
    assert source_marks==(first,group) and target_marks==(second,clone,base_clone,clone_group)
    final_out=api.export_current_receiving_multibay_dxf(completed,physical_bay_geometry_provider=_bound_body_mark_test_provider(completed),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"copied-dxf",pre_commit_guard=lambda:None)
    from ae_engine.operator_physical_sheet_marking_preview import project_selected_physical_marking_features
    assert len(final_out)==12 and set(final_out)==set(prior)
    for part,f in final_out.items():
        doc=ezdxf.readfile(f); assert doc.units==4 and not doc.audit().errors
        old=ezdxf.readfile(prior[part])
        layers={e.dxf.layer for e in doc.modelspace()}|{e.dxf.layer for e in old.modelspace()}
        assert _raw(f,layers-{"MARKING"})==_raw(prior[part],layers-{"MARKING"})
        before_marks=_raw(prior[part],{"MARKING"})
        copied_marks=_raw(f,{"MARKING"})
        expected=0
        if part.endswith("box_body_right_side"):
            op=api.open_receiving_body_piece_marking_draft(completed,key,set_index=0,bay_index=0 if "bay_1" in part else 1)
            expected=len(project_selected_physical_marking_features(op.receipt.source,op.saved_marks,_allow_shapes=True))
        assert copied_marks[:len(before_marks)]==before_marks
        assert len(copied_marks)==len(before_marks)+expected
    old_bytes=group_path.read_bytes()
    group_path.write_bytes(old_bytes+b"\n")
    try:
        with pytest.raises(ValueError,match="MANUAL_COPY_TARGET_SAVED_SOURCE_CHANGED"):
            api.verify_saved_scoped_body_piece_copy(source_group_id=group_row[4],**ports)
    finally:
        group_path.write_bytes(old_bytes)


def _bound_body_mark_test_provider(snapshot, *, swap=False, automatic=False):
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from phase6_final_scene_contracts import AssemblyScenePart, AssemblySceneRenderData, FinalSceneViewRequest
    real_provider,_ = _provider(snapshot)
    layout=snapshot["receiving_layout"]
    def provide(si,bi):
        if swap:
            bi=1-bi
        geometry=real_provider(si,bi)
        if automatic:
            from ae_engine.assembly_geometry import build_joint_world_geometry
            from ae_engine.receiving_joint_marking import resolve_receiving_joint_markings
            from ae_engine.receiving_pairing_marking import resolve_receiving_pairing_marking
            live=api.project_receiving_bay_legacy_aliases(snapshot,set_index=si,bay_index=bi)
            dims=tuple(live[k] for k in ("w","h","d")); t=live["t"]
            world=build_joint_world_geometry(geometry.parts,dims,t)
            joined=resolve_receiving_joint_markings(live,geometry,dimensions=dims,sheet_thickness=t,
                                                   cabinet_family="受電箱",world_geometry=world)
            geometry=resolve_receiving_pairing_marking(live,joined.geometry,world_geometry=world).geometry
        placed=api.project_receiving_bay_preview_assembly_members(layout,geometry.parts,set_index=si,bay_index=bi)
        group=layout["sets"][si]
        pieces=tuple(AssemblyScenePart(part_key=part.part_key,render_data=part.render_data,
            x_profile=part.x_profile,y_profile=part.y_profile,placement=part.placement,offset=offset)
            for part,offset in placed.part_placements)
        request=FinalSceneViewRequest(render_data=AssemblySceneRenderData(assembly_parts=pieces,preserve_endcap_core_origin=True),
            x_profile=(),y_profile=(),part_key="assembly",receiving_collision_geometry=geometry,
            receiving_collision_identity=(group["stable_id"],group["bays"][bi]["stable_id"]))
        return api.resolve_receiving_bound_bay_export_geometry(request,layout,set_index=si,bay_index=bi)
    return provide


def test_receiving_equal_stock_back_marks_survive_explicit_scope_and_unchanged_singleton(tmp_path):
    from copy import deepcopy
    import ezdxf
    from phase6_project_file import write_project, PROJECT_SCHEMA
    from tests.test_issue3414_scoped_marking_proto import _real_source, _resize
    from tests.test_issue3414_box_body_piece_marking_export import _raw
    src=read_project(make_same_project_scoped_split_donor(tmp_path/"source.p6fold"))["snapshot"]
    src=_resize(src,2)
    real=_real_source()
    for i in range(2):
        cfg=real["receiving_layout"]["sets"][0]["bays"][i]["nfb_config"]
        src["receiving_layout"]=api.update_receiving_bay(src["receiving_layout"],set_index=0,bay_index=i,
            nfb_config_submitted=True,nfb_config=deepcopy(cfg))
    key="box_body:back"
    clean=deepcopy(src)
    for i,length in enumerate((5.,9.)):
        draft=api.open_receiving_body_piece_marking_draft(src,key,set_index=0,bay_index=i)
        pt=draft.receipt.context.render_data.material.representative_point()
        mark=api.create_physical_sheet_mark(draft.receipt,(),tool="line",midpoint=Vec2(pt.x,pt.y),length=length,angle_deg=0.)
        src=api.prepare_receiving_body_piece_marking_commit(src,draft,(mark,),set_index=0,bay_index=i)
    src=read_project(write_project(tmp_path/"two-back.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":src}))["snapshot"]
    a,b=(api.open_receiving_body_piece_marking_draft(src,key,set_index=0,bay_index=i) for i in range(2))
    assert a.owner_id!=b.owner_id and a.source_sha256==b.source_sha256
    assert api.project_operator_detached_root_marking_count(src)==0
    def export(s,folder):
        return api.export_current_receiving_multibay_dxf(s,physical_bay_geometry_provider=_bound_body_mark_test_provider(s),
            flags={"box_body":True},require_bay_identity=True,output_dir=folder,pre_commit_guard=lambda:None)
    prior=export(clean,tmp_path/"before")
    after=export(src,tmp_path/"after")
    assert len(prior)==len(after)==12 and set(prior)==set(after)
    for part,f in after.items():
        old,new=ezdxf.readfile(prior[part]),ezdxf.readfile(f)
        assert new.units==4 and not new.audit().errors
        layers={e.dxf.layer for e in old.modelspace()}|{e.dxf.layer for e in new.modelspace()}
        assert _raw(prior[part],layers-{"MARKING"})==_raw(f,layers-{"MARKING"})
        orig,marked=_raw(prior[part],{"MARKING"}),_raw(f,{"MARKING"})
        if part.endswith("box_body_back"):
            assert marked[:-1]==orig
            coords=marked[-1][2]
            assert abs(coords[1][0]-coords[0][0])==pytest.approx(5 if "bay_1" in part else 9)
        else:
            assert marked==orig
    # Remove only the second Bay. Its owner retires; the first back stock did
    # not change and still has its independently witnessed scoped identity.
    one=_resize(src,1)
    one=read_project(write_project(tmp_path/"one-back.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":one}))["snapshot"]
    retained=api.open_receiving_body_piece_marking_draft(one,key,set_index=0,bay_index=0)
    assert retained.owner_id==a.owner_id and retained.source_sha256==a.source_sha256 and retained.saved_marks==a.saved_marks
    assert api.project_operator_detached_root_marking_count(one)==1
    assert api.plan_receiving_multibay_export_source(one,{"box_body":True},None).use_multibay
    out=export(one,tmp_path/"one")
    assert len(out)==6
    one_back,=tuple(f for part,f in out.items() if part.endswith("box_body_back"))
    prior_back,=tuple(f for part,f in after.items() if part.endswith("box_body_back") and "bay_1" in part)
    assert _raw(one_back,{"CUTTING","BEND","BLIND_HOLE","MARKING"})==_raw(prior_back,{"CUTTING","BEND","BLIND_HOLE","MARKING"})


def test_external_saved_scoped_body_piece_copy_has_distinct_file_and_physical_owner(tmp_path):
    """Real saved donor/target Bay plates, exact file source and original writer."""
    from copy import deepcopy
    from hashlib import sha256
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    def new_stock(name):
        stock=read_project(make_same_project_scoped_split_donor(tmp_path/f"{name}-seed.p6fold"))["snapshot"]
        stock=_resize(stock,2)
        real=_real_source()
        for bi in range(2):
            cfg=real["receiving_layout"]["sets"][0]["bays"][bi]["nfb_config"]
            stock["receiving_layout"]=api.update_receiving_bay(stock["receiving_layout"],set_index=0,bay_index=bi,
                nfb_config_submitted=True,nfb_config=deepcopy(cfg))
        return stock

    key="box_body:right_side"
    source=new_stock("source")
    donor=api.open_receiving_body_piece_marking_draft(source,key,set_index=0,bay_index=0)
    pt=donor.receipt.context.render_data.material.representative_point()
    mark=api.create_physical_sheet_mark(donor.receipt,(),tool="line",midpoint=Vec2(pt.x,pt.y),length=5.,angle_deg=0.)
    group=api.create_physical_sheet_mark(donor.receipt,(mark,),tool="l",center=Vec2(pt.x,pt.y+35),arm_x=4,arm_y=6)
    source=api.prepare_receiving_body_piece_marking_commit(source,donor,(mark,group),set_index=0,bay_index=0)
    source_path=write_project(tmp_path/"donor.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":source})
    source=read_project(source_path)["snapshot"]
    donor=api.open_receiving_body_piece_marking_draft(source,key,set_index=0,bay_index=0)
    target=new_stock("target")
    target_path=write_project(tmp_path/"target.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":target})
    target=read_project(target_path)["snapshot"]
    live=api.project_receiving_bay_legacy_aliases(target,set_index=0,bay_index=1)
    scope=api.selected_receiving_body_piece_marking_scope(live,key,current_workspace=live)
    bound=_bound_body_mark_test_provider(live)(0,1)
    opened=api.open_selected_receiving_body_piece_marking_draft(live,key,scope,
        bound_geometry=bound,current_workspace=live)
    assert opened.owner_id is None and donor.owner_id is not None and not opened.saved_marks
    sd=sha256(source_path.read_bytes()).hexdigest()
    td=sha256(target_path.read_bytes()).hexdigest()
    external=dict(source_project_path=source_path,source_project_sha256=sd,source_snapshot=source)
    ports=dict(project_path=target_path,project_sha256=td,saved_snapshot=target,live_snapshot=live,
        opened_target=opened.receipt,bound_geometry=bound,current_workspace=live,external_source=external)
    rows=api.list_saved_scoped_body_piece_copy_candidates(**ports)
    line_row,=tuple(r for r in rows if r[:3]==(0,0,key) and r[5]=="line")
    group_row,=tuple(r for r in rows if r[:3]==(0,0,key) and r[5]=="l")
    assert line_row[3]==group_row[3]==donor.owner_id and line_row[8]==pytest.approx(5.)
    assert any(row[2]=="base_plate" for row in rows)
    # Same former scope on a pre-allocation Save As must not acquire ink
    # from its own later incarnation, even though no target owner exists yet.
    first_live=api.project_receiving_bay_legacy_aliases(target,set_index=0,bay_index=0)
    first_scope=api.selected_receiving_body_piece_marking_scope(first_live,key,current_workspace=first_live)
    first_bound=_bound_body_mark_test_provider(first_live)(0,0)
    first=api.open_selected_receiving_body_piece_marking_draft(first_live,key,first_scope,
        bound_geometry=first_bound,current_workspace=first_live)
    assert first.owner_id is None and (first.set_id,first.bay_id)==(donor.set_id,donor.bay_id)
    first_rows=api.list_saved_scoped_body_piece_copy_candidates(**{**ports,"live_snapshot":first_live,
        "current_workspace":first_live,"bound_geometry":first_bound,"opened_target":first.receipt})
    assert not any(row[3]==donor.owner_id for row in first_rows)
    centre=opened.receipt.context.render_data.material.representative_point()
    clone=api.place_saved_scoped_body_piece_copy(source_group_id=line_row[4],**ports,
        target_features=(),target_position=Vec2(centre.x,centre.y))
    clone_group=api.place_saved_scoped_body_piece_copy(source_group_id=group_row[4],**ports,
        target_features=(clone,),target_position=Vec2(centre.x,centre.y+35))
    assert api.group_parameters(clone_group)["group_id"]!=api.group_parameters(group)["group_id"]
    assert api.group_parameters(clone_group)["members"]==api.group_parameters(group)["members"]
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_scoped_body_piece_copy(source_group_id=group_row[4],**ports,
            target_features=(clone,),target_position=Vec2(-1e6,-1e6))
    with pytest.raises(ValueError,match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_scoped_body_piece_copy(source_group_id=line_row[4],**{**ports,
            "external_source":{**external,"source_project_sha256":"0"*64}})
    with pytest.raises(ValueError,match="MANUAL_COPY_SOURCE_SAVED_SNAPSHOT_MISMATCH"):
        api.verify_saved_scoped_body_piece_copy(source_group_id=line_row[4],**{**ports,
            "external_source":{**external,"source_snapshot":target}})
    prior=api.export_current_receiving_multibay_dxf(target,physical_bay_geometry_provider=_bound_body_mark_test_provider(target),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"prior",pre_commit_guard=lambda:None)
    result=api.prepare_receiving_body_piece_marking_commit(live,opened,(clone,clone_group),set_index=0,bay_index=1)
    saved=read_project(write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":result}))["snapshot"]
    result_draft=api.open_receiving_body_piece_marking_draft(saved,key,set_index=0,bay_index=1)
    assert result_draft.saved_marks==(clone,clone_group) and result_draft.owner_id!=donor.owner_id
    assert not api.open_receiving_body_piece_marking_draft(saved,key,set_index=0,bay_index=0).saved_marks
    assert sha256(source_path.read_bytes()).hexdigest()==sd and sha256(target_path.read_bytes()).hexdigest()==td
    out=api.export_current_receiving_multibay_dxf(saved,physical_bay_geometry_provider=_bound_body_mark_test_provider(saved),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"after",pre_commit_guard=lambda:None)
    assert len(prior)==len(out)==12 and set(prior)==set(out)
    for part,f in out.items():
        old,doc=ezdxf.readfile(prior[part]),ezdxf.readfile(f)
        assert old.units==doc.units==4 and not old.audit().errors and not doc.audit().errors
        layers={e.dxf.layer for e in doc.modelspace()}|{e.dxf.layer for e in old.modelspace()}
        assert _raw(f,layers-{"MARKING"})==_raw(prior[part],layers-{"MARKING"})
        before,after=_raw(prior[part],{"MARKING"}),_raw(f,{"MARKING"})
        assert after[:len(before)]==before
        assert len(after)==len(before)+(3 if "bay_2" in part and part.endswith("box_body_right_side") else 0)
    # A second path from Save As is not a different physical donor.
    alias=tmp_path/"donor-alias.p6fold"
    alias.write_bytes(source_path.read_bytes())
    source_live=api.project_receiving_bay_legacy_aliases(source,set_index=0,bay_index=0)
    same_scope=api.selected_receiving_body_piece_marking_scope(source_live,key,current_workspace=source_live)
    same_bound=_bound_body_mark_test_provider(source_live)(0,0)
    same=api.open_selected_receiving_body_piece_marking_draft(source_live,key,same_scope,
        bound_geometry=same_bound,current_workspace=source_live)
    alias_rows=api.list_saved_scoped_body_piece_copy_candidates(project_path=source_path,project_sha256=sd,
        saved_snapshot=source,live_snapshot=source_live,opened_target=same.receipt,
        current_workspace=source_live,bound_geometry=same_bound,external_source={**external,"source_project_path":alias})
    assert not any(r[3]==same.owner_id for r in alias_rows)
    # A new target file makes the prior chosen token stale, even with identical saved stock.
    other_path=tmp_path/"other-target.p6fold"
    other_path.write_bytes(target_path.read_bytes())
    with pytest.raises(ValueError,match="SCOPED_COPY_LIVE_SOURCE_CHANGED"):
        api.verify_saved_scoped_body_piece_copy(source_group_id=line_row[4],**{**ports,"project_path":other_path})
    with pytest.raises(ValueError,match="MANUAL_COPY_SAME_PHYSICAL_PROJECT"):
        api.list_saved_scoped_body_piece_copy_candidates(**{**ports,"external_source":dict(
            source_project_path=target_path,source_project_sha256=td,source_snapshot=target)})
    original_bytes=source_path.read_bytes()
    source_path.write_bytes(original_bytes+b"\n")
    try:
        with pytest.raises(ValueError,match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
            api.verify_saved_scoped_body_piece_copy(source_group_id=line_row[4],**ports)
    finally:
        source_path.write_bytes(original_bytes)
    assert sha256(source_path.read_bytes()).hexdigest()==sd and sha256(target_path.read_bytes()).hexdigest()==td


def _saved_scoped_body_donor_fixture(tmp_path, kind, key="box_body:right_side"):
    from copy import deepcopy
    from phase6_project_file import PROJECT_SCHEMA, write_project

    source=read_project(make_same_project_scoped_split_donor(tmp_path/"seed.p6fold"))["snapshot"]
    source=_resize(source,2)
    real=_real_source()
    for bi in range(2):
        cfg=real["receiving_layout"]["sets"][0]["bays"][bi]["nfb_config"]
        source["receiving_layout"]=api.update_receiving_bay(source["receiving_layout"],set_index=0,bay_index=bi,
            nfb_config_submitted=True,nfb_config=deepcopy(cfg))
    donor=api.open_receiving_body_piece_marking_draft(source,key,set_index=0,bay_index=0)
    center=donor.receipt.context.render_data.material.representative_point()
    mark=api.create_physical_sheet_mark(donor.receipt,(),tool=kind,**(
        dict(midpoint=Vec2(center.x,center.y),length=5.,angle_deg=0.) if kind=="line"
        else dict(centre=Vec2(center.x,center.y),diameter=5.) if kind=="circle"
        else dict(center=Vec2(center.x,center.y),arm_x=4.,arm_y=6.)))
    source=api.prepare_receiving_body_piece_marking_commit(source,donor,(mark,),set_index=0,bay_index=0)
    donor_path=write_project(tmp_path/"donor.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":source})
    source=read_project(donor_path)["snapshot"]
    donor=api.open_receiving_body_piece_marking_draft(source,key,set_index=0,bay_index=0)
    mark,=donor.saved_marks
    assert donor.owner_id and not api.open_receiving_body_piece_marking_draft(source,key,set_index=0,bay_index=1).saved_marks
    return donor_path,source,donor,mark


@pytest.mark.parametrize("target_key,kind,source_key", [
    ("head","line","box_body:right_side"), ("tail","l","box_body:left_side"),
    ("door","circle","box_body:back"), ("base_plate","line","box_body:right_side"),
])
def test_saved_scoped_body_donor_to_normal_vault_target(tmp_path,target_key,kind,source_key):
    """An explicit saved Bay piece, not its base plate or globally aliased root."""
    from copy import deepcopy
    from pathlib import Path
    from hashlib import sha256
    from dataclasses import replace
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace

    donor_path,source,donor,mark=_saved_scoped_body_donor_fixture(tmp_path,kind,source_key)
    key=donor.part_key
    target_path=tmp_path/"ordinary-target.p6fold"
    target_path.write_bytes((Path(__file__).parent/"fixtures/vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    saved=read_project(target_path)["snapshot"]; live=deepcopy(saved)
    geometry=api.resolve_saved_ordinary_copy_geometry(live,target_key)
    opened=api.open_selected_ordinary_marking_modal_source(live,geometry,target_key)
    assert opened.output_capability=="verified_normal"
    def fp(p):
        return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
    protected={p:fp(p) for p in (donor_path,target_path)}
    source_ports=dict(source_snapshot=source,source_project_path=donor_path,
        source_project_sha256=fp(donor_path)[0],source_part_key=key,
        source_scoped_owner_id=donor.owner_id,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    target=dict(target_snapshot=saved,target_project_path=target_path,target_project_sha256=fp(target_path)[0],
        target_part_key=target_key,target_live_snapshot=live,target_live_geometry=geometry,
        target_opened_receipt=opened,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    assert api.supports_saved_scoped_donor_to_vault_target(live,opened,target_key)
    # Existing selection routes only list base-plate owners (never substitute
    # them for the explicitly selected right body-piece physical owner).
    rows=api.list_saved_scoped_donor_to_ordinary_copy_candidates(source=source_ports,target=target)
    assert rows and all(r[0]!=donor.owner_id for r in rows)
    rows=api.list_saved_scoped_body_donor_to_vault_copy_candidates(source=source_ports,target=target)
    assert not api.list_saved_scoped_body_donor_to_vault_copy_candidates(
        source=source_ports,target={**target,"target_version_id":"wrong"})
    if target_key=="head":
        seed=tmp_path/"seed.p6fold"
        seed_source={**source_ports,"source_snapshot":read_project(seed)["snapshot"],
                     "source_project_path":seed,"source_project_sha256":fp(seed)[0]}
        assert api.list_saved_scoped_donor_to_ordinary_copy_candidates(source=seed_source,target=target)
        assert not api.list_saved_scoped_body_donor_to_vault_copy_candidates(source=seed_source,target=target)
    row,=rows
    assert row[:4]==(donor.owner_id,0,0,key) and row[5]==kind
    ports=dict(source_group_id=row[4],source=source_ports,target=target)
    actual,current=api.verify_saved_endcap_marking_copy(**ports)
    assert actual==mark and current.owner_id==opened.owner_id
    for bad in (dict(source_scoped_owner_id="wrong"),dict(source_part_key="box_body:left_side" if key=="box_body:back" else "box_body:back"),
                dict(source_project_sha256="0"*64),dict(source_snapshot=saved)):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**dict(ports,source={**source_ports,**bad}))
    for bad in (dict(target_opened_receipt=None),dict(target_opened_receipt=replace(opened,source_sha256="0"*64)),
                dict(target_project_sha256="0"*64),dict(target_version_id="wrong")):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**dict(ports,target={**target,**bad}))
    other_key="tail" if target_key=="head" else "head"
    other_g=api.resolve_saved_ordinary_copy_geometry(live,other_key)
    other=api.open_selected_ordinary_marking_modal_source(live,other_g,other_key)
    with pytest.raises(ValueError,match="SOURCE_GROUP"):
        api.verify_saved_endcap_marking_copy(**dict(ports,target={**target,"target_part_key":other_key,
            "target_opened_receipt":other,"target_live_geometry":other_g}))
    alias=tmp_path/"alias-donor.p6fold"
    alias.write_bytes(donor_path.read_bytes())
    with pytest.raises(ValueError,match="SOURCE_GROUP"):
        api.verify_saved_endcap_marking_copy(**dict(ports,source={**source_ports,"source_project_path":alias}))
    # Actual saved file revision changes after selection reject the old token.
    donor_bytes=donor_path.read_bytes()
    donor_path.write_bytes(donor_bytes+b"\n")
    try:
        with pytest.raises(ValueError,match="SOURCE_SAVED_SOURCE_CHANGED"):
            api.verify_saved_endcap_marking_copy(**ports)
    finally:
        donor_path.write_bytes(donor_bytes)
        import os
        os.utime(donor_path,ns=(donor_path.stat().st_atime_ns,protected[donor_path][1]))
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(-1e6,-1e6))
    pos=opened.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(pos.x,pos.y))
    if kind=="l":
        assert api.group_parameters(clone)["group_id"]!=api.group_parameters(mark)["group_id"]
        assert api.group_parameters(clone)["members"]==api.group_parameters(mark)["members"]
    before=api.save_selected_resolved_manufacturing_dxf(saved,geometry,{target_key:True},tmp_path/"prior",
        read_current_owner_source=lambda:(saved,geometry))
    workspace=Phase6DesignerWorkspace.from_snapshot(saved)
    update=api.prepare_workspace_initial_owner_marking_commit(saved,opened,opened,(clone,))
    assert workspace.commit_owner_marking_update(update,model=saved["model"],read_current_receipt=lambda:opened)
    final=read_project(_raw_write(tmp_path/"copied.p6fold",{**saved,"workspace":workspace.snapshot()}))["snapshot"]
    g=api.resolve_saved_ordinary_copy_geometry(final,target_key)
    after_receipt=api.open_selected_ordinary_marking_modal_source(final,g,target_key)
    assert api.open_workspace_owner_marking_draft(final,after_receipt).saved_marks==(clone,)
    after=api.save_selected_resolved_manufacturing_dxf(final,g,{target_key:True},tmp_path/"after",
        read_current_owner_source=lambda:(final,g))
    p,=before.values();q,=after.values()
    def tags(file):
        doc=ezdxf.readfile(file);assert doc.units==4 and not doc.audit().errors
        return Counter((e.dxftype(),e.dxf.layer,tuple((t.code,t.value) for t in TagCollector.dxftags(e)
            if t.code not in (5,330))) for e in doc.modelspace())
    old,new=tags(p),tags(q)
    assert not old-new
    extra=tuple((new-old).elements())
    assert len(extra)==(2 if kind=="l" else 1) and all(e[1]=="MARKING" for e in extra)
    assert all(fp(p)==value for p,value in protected.items())
    assert live==saved


def test_manual_marking_controller_rejections_use_operator_chinese(tmp_path, caplog, actual_sheet):
    """Real Tcl values, composition commands, session and physical Engine; widget ports only."""
    from types import SimpleNamespace
    from gui_modules.editors.hole_editor_composition import _install_manual_marking_actions
    from phase6_hole_editor_session import Phase6HoleEditorSession, HoleEditorAction

    _, render, context, _, _ = actual_sheet
    tcl = tk.Tcl()
    features = []
    session = Phase6HoleEditorSession("base_plate", features)
    draft = api.open_physical_sheet_marking("base_plate", context=context)

    class Port:
        def __init__(self):
            self.values = {}
        def configure(self, **values):
            self.values.update(values)
        def invoke(self):
            return self.values["command"]()
        def cget(self, key):
            return self.values.get(key, "")
        def bind(self, *_args):
            pass

    state = SimpleNamespace(
        host=None, part_key="base_plate", editor=SimpleNamespace(),
        manual_marking_draft=draft, feature_list=features,
        live_context=SimpleNamespace(feature_list=features), hole_session=session,
        d=SimpleNamespace(tk=tk, manufacturing_api=api), manual_mark_mode=[False],
        manual_group_tool=["select"], insert_mode=[False], indicator_redraw=[None],
        canvas_view=SimpleNamespace(canvas_to_world=lambda x,y: Vec2(x,y)),
        redraw=lambda: None, refresh_created=lambda: None,
        sync_all=lambda: api.validate_physical_sheet_marking_draft(draft, tuple(features)),
        on_confirm_features=None, manual_group_tools={k:Port() for k in ("cross","l","pair_l","quad_l")},
    )
    for name in ("manual_mark_status","confirm_all_btn","manual_mark_draw_button",
                 "manual_mark_select_button","manual_round_button","manual_group_apply_offset",
                 "manual_group_apply_size","manual_group_rotate","manual_group_mirror",
                 "manual_mark_copy_button","undo_btn","delete_btn","insert_btn","canvas"):
        setattr(state,name,Port())
    for name in ("on_canvas_down","on_canvas_drag","on_canvas_up","toggle_created_process",
                 "on_canvas_right","rotate_selected","delete_selected","on_created_select",
                 "undo_last_action","set_insert_mode","on_catalog_double_click"):
        setattr(state,name,lambda *_a,**_kw:None)
    for name, value in {
        "manual_group_member":"","manual_group_offset_x":"","manual_group_offset_y":"",
        "manual_group_spacing_x":"","manual_group_spacing_y":"30","manual_group_arm_x":"12",
        "manual_group_arm_y":"12","manual_group_angle":"0","manual_mark_pattern":"solid",
        "manual_mark_dash":"2","manual_mark_gap":"2","manual_mark_length":"12",
        "manual_mark_angle":"0","manual_round_diameter":"10",
    }.items():
        setattr(state,name,tk.StringVar(master=tcl,value=value))
    _install_manual_marking_actions(state)
    event = SimpleNamespace(x=100,y=100)
    state.manual_group_tools["quad_l"].invoke()
    state.on_canvas_down(event)
    assert not features
    assert state.confirm_all_btn.cget("state") == tk.DISABLED
    warning = state.manual_mark_status.cget("text")
    assert "請輸入大於零的 X 向群組間距" in warning and "MANUAL_GROUP_" not in warning
    assert "MANUAL_GROUP_SPACING_X_REQUIRED" in caplog.text
    state.manual_group_spacing_x.set("40")
    state.on_canvas_down(event)
    assert len(features) == 1 and api.is_manual_group(features[0])
    assert state.confirm_all_btn.cget("state") == tk.NORMAL
    state.manual_mark_select_button.invoke()
    session.execute(HoleEditorAction.select(0))
    original = features[0]
    before = api.with_physical_sheet_features("base_plate", render, tuple(features))
    old = api.save_part_render_data_dxf(before,tmp_path/"before.dxf",overwrite=False,verify_reopen=True)
    old_path = tmp_path / "before.dxf"
    old_bytes, old_mtime = old_path.read_bytes(), old_path.stat().st_mtime_ns
    state.manual_group_arm_x.set("abc")
    assert state.manual_group_apply_size.invoke() is False
    assert features[0] is original
    warning = state.manual_mark_status.cget("text")
    assert "橫向臂長必須是有效數字" in warning and "arm_x" not in warning
    assert "手動打標 arm_x 必須是有限數字" in caplog.text
    state.manual_round_button.invoke()
    state.on_canvas_down(SimpleNamespace(x=-1000,y=-1000))
    assert features == [original]
    warning = state.manual_mark_status.cget("text")
    assert "圓周超出實際板料" in warning and "ROUND_MARKING_" not in warning
    assert "ROUND_MARKING_CIRCUMFERENCE_OUTSIDE_RETAINED_MATERIAL" in caplog.text
    state.manual_mark_select_button.invoke()
    after = api.with_physical_sheet_features("base_plate", render, tuple(features))
    assert before.scene.primitives == after.scene.primitives
    new = api.save_part_render_data_dxf(after,tmp_path/"after.dxf",overwrite=False,verify_reopen=True)
    assert (old_path.read_bytes(), old_path.stat().st_mtime_ns) == (old_bytes, old_mtime)
    for file in (old,new):
        dx = ezdxf.readfile(file)
        assert dx.header["$INSUNITS"] == 4 and not dx.audit().errors


def test_saved_scoped_body_donor_to_independent_ordinary_receiving_piece(tmp_path):
    """External scoped donor to an existing independent ordinary receiving split receipt."""
    from pathlib import Path
    from hashlib import sha256
    from dataclasses import replace
    from copy import deepcopy
    import ezdxf
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_box_body_piece_marking_export import _raw
    from ae_engine.operator_manual_marking_copy import _scoped_body_copy_selection_key

    donor_path,donor_saved,donor,mark=_saved_scoped_body_donor_fixture(tmp_path,'line','box_body:left_side')
    target_path=tmp_path/'ordinary-target.p6fold'
    target_path.write_bytes((Path(__file__).parent/'fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold').read_bytes())
    target_saved=read_project(target_path)['snapshot']
    key='box_body:right_side'
    live={**target_saved,'box_body_structure':target_saved['workspace']['box_body_structure']}
    g=api.resolve_saved_ordinary_copy_geometry(target_saved,key)
    draft,opened=api.open_box_body_piece_marking_modal_source(live,g,key)
    assert api.supports_saved_box_body_piece_copy_target(opened)
    fp=lambda p:(sha256(Path(p).read_bytes()).hexdigest(),Path(p).stat().st_mtime_ns)
    source_ports=dict(source_snapshot=donor_saved,source_project_path=donor_path,
        source_project_sha256=fp(donor_path)[0],source_part_key=donor.part_key,
        source_scoped_owner_id=donor.owner_id,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    target=dict(target_snapshot=target_saved,target_project_path=target_path,target_project_sha256=fp(target_path)[0],
        target_part_key=key,target_live_snapshot=live,target_live_geometry=g,target_opened_receipt=opened,
        resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    assert api.supports_saved_scoped_donor_to_ordinary_target(live,opened,key)
    assert not api.list_saved_scoped_body_donor_to_vault_copy_candidates(source=source_ports,target=target)
    # Use the existing token binding (the product's new picker must emit this exact identity).
    binding=(str(target_path.resolve()),target['target_project_sha256'],opened.part_key,opened.owner_id,opened.source_sha256)
    token=_scoped_body_copy_selection_key(str(Path(donor_path).resolve()),source_ports['source_project_sha256'],
        0,0,donor.part_key,donor.owner_id,donor.source_sha256,mark,binding)
    ports=dict(source_group_id=token,source=source_ports,target=target)
    actual,current=api.verify_saved_endcap_marking_copy(**ports)
    assert actual==mark and current.owner_id==opened.owner_id
    rows=api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=source_ports,target=target)
    chosen,=tuple(row for row in rows if row[0]==donor.owner_id)
    assert chosen[:5]==(donor.owner_id,0,0,donor.part_key,token)
    # In the real Main chooser both the old ordinary same-project donor
    # picker and the new external scoped picker run. The latter must return
    # no candidates for samefile, not break the valid former path.
    same_source={**source_ports,'source_snapshot':target_saved,'source_project_path':target_path,
                 'source_project_sha256':fp(target_path)[0]}
    assert not api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=same_source,target=target)
    same_parts=api.list_saved_box_body_piece_marking_copy_parts(
        source_snapshot=target_saved,source_project_path=target_path,source_project_sha256=fp(target_path)[0],
        target_snapshot=target_saved,target_project_path=target_path,target_project_sha256=fp(target_path)[0],
        target_part_key=key,target_live_snapshot=live,target_live_geometry=g,target_opened_receipt=opened)
    assert 'box_body:left_side' in same_parts
    # Real Save As predecessor: single-Bay seed before the donor was scoped.
    # Same role/scope and unassigned ordinary root stock is not an independent donor.
    alias_path=tmp_path/'seed.p6fold'
    alias=read_project(alias_path)['snapshot']
    alias_live={**alias,'box_body_structure':alias['workspace']['box_body_structure']}
    alias_g=api.resolve_saved_ordinary_copy_geometry(alias,donor.part_key)
    _,alias_receipt=api.open_box_body_piece_marking_modal_source(alias_live,alias_g,donor.part_key)
    assert alias_receipt.owner_id is None and api.supports_saved_box_body_piece_copy_target(alias_receipt)
    alias_target={**target,'target_snapshot':alias,'target_project_path':alias_path,
        'target_project_sha256':fp(alias_path)[0],'target_part_key':donor.part_key,
        'target_live_snapshot':alias_live,'target_live_geometry':alias_g,'target_opened_receipt':alias_receipt}
    assert not api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=source_ports,target=alias_target)
    alias_binding=(str(alias_path.resolve()),fp(alias_path)[0],alias_receipt.part_key,
                   alias_receipt.owner_id,alias_receipt.source_sha256)
    alias_token=_scoped_body_copy_selection_key(str(Path(donor_path).resolve()),source_ports['source_project_sha256'],
        0,0,donor.part_key,donor.owner_id,donor.source_sha256,mark,alias_binding)
    with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS'):
        api.verify_saved_endcap_marking_copy(source_group_id=alias_token,source=source_ports,target=alias_target)

    # Reopen a root-only copy of the actual donor structure (the scoped ledger
    # is not copied). Its durable root stock anchor is the same physical
    # identity, not the separate scoped mark owner UUID.
    from ae_engine.box_body_structure_state import read_box_body_piece_marking_owner
    anchor_copy=deepcopy(alias)
    anchor_copy['workspace']['box_body_structure']=deepcopy(donor.structure)
    if 'box_body_structure' in anchor_copy:
        anchor_copy['box_body_structure']=deepcopy(donor.structure)
    anchor_path=write_project(tmp_path/'same-root-stock.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':anchor_copy})
    anchor_saved=read_project(anchor_path)['snapshot']
    anchor_live={**anchor_saved,'box_body_structure':anchor_saved['workspace']['box_body_structure']}
    anchor_g=api.resolve_saved_ordinary_copy_geometry(anchor_saved,donor.part_key)
    _,anchor_receipt=api.open_box_body_piece_marking_modal_source(anchor_live,anchor_g,donor.part_key)
    assert anchor_receipt.owner_id==read_box_body_piece_marking_owner(donor.structure,donor.part_key)
    assert anchor_receipt.owner_id!=donor.owner_id
    anchor_target={**alias_target,'target_snapshot':anchor_saved,'target_project_path':anchor_path,
        'target_project_sha256':fp(anchor_path)[0],'target_live_snapshot':anchor_live,
        'target_live_geometry':anchor_g,'target_opened_receipt':anchor_receipt}
    assert not api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=source_ports,target=anchor_target)
    anchor_binding=(str(anchor_path.resolve()),fp(anchor_path)[0],anchor_receipt.part_key,
                    anchor_receipt.owner_id,anchor_receipt.source_sha256)
    anchor_token=_scoped_body_copy_selection_key(str(Path(donor_path).resolve()),source_ports['source_project_sha256'],
        0,0,donor.part_key,donor.owner_id,donor.source_sha256,mark,anchor_binding)
    with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS'):
        api.verify_saved_endcap_marking_copy(source_group_id=anchor_token,source=source_ports,target=anchor_target)

    # A same-role root target with a different durable stock owner is not
    # ambiguous, even though default set/bay labels happen to match.
    left_g=api.resolve_saved_ordinary_copy_geometry(target_saved,donor.part_key)
    _,left_receipt=api.open_box_body_piece_marking_modal_source(live,left_g,donor.part_key)
    assert left_receipt.owner_id and left_receipt.owner_id!=donor.owner_id
    left_target={**target,'target_part_key':donor.part_key,'target_live_geometry':left_g,
                 'target_opened_receipt':left_receipt}
    left_row,=api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=source_ports,target=left_target)
    assert left_row[:4]==(donor.owner_id,0,0,donor.part_key)
    assert api.verify_saved_endcap_marking_copy(source_group_id=left_row[4],source=source_ports,target=left_target)[0]==mark
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(**{**ports,'target':left_target})
    for overrides in (dict(source_scoped_owner_id='wrong'),dict(source_part_key='box_body:back'),
                      dict(source_project_sha256='0'*64),
                      dict(source_project_path=target_path,source_snapshot=target_saved,source_project_sha256=fp(target_path)[0])):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**{**ports,'source':{**source_ports,**overrides}})
    for overrides in (dict(target_opened_receipt=None),dict(target_opened_receipt=replace(opened,source_sha256='0'*64)),
                      dict(target_version_id='wrong'),dict(target_live_snapshot={**live,'model':'金庫型'})):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**{**ports,'target':{**target,**overrides}})
    wrong=deepcopy(live)
    wrong['box_body_structure']=api.activate_structure_with_defaults(live['box_body_structure'],'integral',800)
    with pytest.raises(ValueError,match='TARGET_LIVE_OWNER_CHANGED'):
        api.verify_saved_endcap_marking_copy(**{**ports,'target':{**target,'target_live_snapshot':wrong}})
    before=api.save_selected_resolved_manufacturing_dxf(live,g,{'box_body':True},tmp_path/'before',
        read_current_owner_source=lambda:(live,g))
    protected={p:fp(p) for p in (donor_path,target_path,*before.values())}
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(**ports,target_features=draft.saved_marks,target_position=Vec2(-1000,-1000))
    center=opened.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(**ports,target_features=draft.saved_marks,
        target_position=Vec2(center.x,center.y+30))
    workspace=Phase6DesignerWorkspace.from_snapshot(target_saved)
    assert workspace.commit_box_body_piece_marking(draft,(*draft.saved_marks,clone),read_current=lambda:(live,g))
    ws=workspace.snapshot()
    final=read_project(write_project(tmp_path/'copied.p6fold',{'schema':PROJECT_SCHEMA,
        'snapshot':{**target_saved,'workspace':ws,api.ROOT_MARKING_STORE_KEY:ws[api.ROOT_MARKING_STORE_KEY]}}))['snapshot']
    final={**final,'box_body_structure':final['workspace']['box_body_structure']}
    finalg=api.resolve_saved_ordinary_copy_geometry(final,key)
    final_draft,_=api.open_box_body_piece_marking_modal_source(final,finalg,key)
    assert final_draft.saved_marks==(*draft.saved_marks,clone)
    after=api.save_selected_resolved_manufacturing_dxf(final,finalg,{'box_body':True},tmp_path/'after',
        read_current_owner_source=lambda:(final,finalg))
    assert len(before)==len(after)==3
    for part in before:
        old,new=before[part],after[part]
        for f in old,new:
            doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
        assert _raw(old,{'CUTTING','BEND','BLIND_HOLE'})==_raw(new,{'CUTTING','BEND','BLIND_HOLE'})
        base,marking=_raw(old,{'MARKING'}),_raw(new,{'MARKING'})
        assert marking[:len(base)]==base and len(marking)==len(base)+(part==draft.physical_key)
    assert all(fp(p)==value for p,value in protected.items())


def test_real_marking_confirm_rejects_stale_stock_with_chinese_modal_and_stays_open(tmp_path, monkeypatch, caplog):
    """Actual composition/lifecycle, saved physical stock and a real Engine stale owner."""
    from types import SimpleNamespace
    from pathlib import Path
    from copy import deepcopy
    from gui_modules.editors.hole_editor import HoleEditorContextSwitcher, HoleEditorModalLifecycle, messagebox
    from gui_modules.editors.hole_editor_controls import HoleEditorIndicatorContextRefresh, HoleEditorPageNavigation
    from gui_modules.editors.hole_editor_composition import _build_navigation_and_lifecycle
    from phase6_hole_editor_session import Phase6HoleEditorSession

    path=tmp_path/'marked.p6fold'
    path.write_bytes((Path(__file__).parent/'fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold').read_bytes())
    saved=read_project(path)['snapshot'];key='box_body:left_side'
    live={**saved,'box_body_structure':saved['workspace']['box_body_structure']}
    g=api.resolve_saved_ordinary_copy_geometry(saved,key)
    draft,receipt=api.open_box_body_piece_marking_modal_source(live,g,key)
    assert draft.owner_id and receipt.owner_id==draft.owner_id and draft.saved_marks
    old=path.read_bytes(),path.stat().st_mtime_ns
    folder=tmp_path/'original-dxf'
    outputs=api.save_selected_resolved_manufacturing_dxf(live,g,{'box_body':True},folder,
        read_current_owner_source=lambda:(live,g))
    protected={p:(Path(p).read_bytes(),Path(p).stat().st_mtime_ns) for p in outputs.values()}
    from phase6_designer_workspace import Phase6DesignerWorkspace
    workspace=Phase6DesignerWorkspace.from_snapshot(saved)
    workspace.set_box_body_structure_state(api.activate_structure_with_defaults(workspace.box_body_structure_state(),'integral',800))
    workspace.set_box_body_structure_state(api.activate_structure_with_defaults(workspace.box_body_structure_state(),'three_piece_side_back_split',800))
    changed=deepcopy(live)
    changed['box_body_structure']=workspace.box_body_structure_state()
    replacement=workspace.snapshot()
    with pytest.raises(ValueError,match='ROOT_MARKING_OWNER_STALE') as actual:
        workspace.commit_box_body_piece_marking(draft,draft.saved_marks,read_current=lambda:(changed,g))
    events=[];errors=[]
    features=list(draft.saved_marks)
    session=Phase6HoleEditorSession(key,features)

    class Port:
        def __init__(self):self.values={}
        def configure(self,**kw):self.values.update(kw)
        def invoke(self):return self.values['command']()
    class Window:
        def destroy(self):events.append('destroy')
    state=SimpleNamespace(
        d=SimpleNamespace(_HoleEditorContextSwitcher=HoleEditorContextSwitcher,
                          _HoleEditorIndicatorContextRefresh=HoleEditorIndicatorContextRefresh,
                          _HoleEditorPageNavigation=HoleEditorPageNavigation,_HoleEditorModalLifecycle=HoleEditorModalLifecycle),
        part_key=key,manual_marking_draft=receipt,hole_session=session,
        live_context=SimpleNamespace(feature_list=features),door_editor_context=None,indicator_component_contexts={},
        cancel_active_edit=lambda:None,insert_mode=[False],insert_btn=Port(),active_part_key=[key],
        position_authority=[None],baseline_status_var=None,baseline_status_label=None,
        refresh_created=lambda:None,refresh_reference_fields=lambda:None,redraw=lambda:None,
        indicator_component_context_provider=None,indicator_mode_var=None,collect_indicator_state=lambda:None,
        set_indicator_page_visible=lambda _:None,editor_tabs=None,indicator_page=None,component_tabs=None,
        toolbar=None,main_page=None,indicator_door_page=None,commit_active_edit=lambda **kw:None,
        sync_all=lambda:events.append('sync'),validate_current_indicator_fit=lambda **kw:True,
        door_indicator_state=None,door_indicator_commit=None,editor_closed=[False],editor=Window(),
        on_close=lambda:events.append('close'),on_confirm=None,set_insert_mode=lambda _:None,
        undo_last_action=lambda:None,
    )
    for name in ('confirm_ref_btn','cancel_ref_btn','undo_btn','confirm_all_btn','cancel_all_btn'):
        setattr(state,name,Port())
    def commit(rows):
        # No mocked exception: the original public Engine must reject this
        # actual replaced structural source before the modal can finish.
        workspace.commit_box_body_piece_marking(draft,tuple(rows),read_current=lambda:(changed,g))
        events.append('commit')
    state.on_confirm_features=commit
    monkeypatch.setattr(messagebox,'showerror',lambda title,msg,**kw:errors.append((title,msg)))
    _build_navigation_and_lifecycle(state)
    caplog.clear()
    state.confirm_all_btn.invoke()
    assert not state.editor_closed[0] and not events
    assert tuple(features)==draft.saved_marks and workspace.snapshot()==replacement
    assert (path.read_bytes(),path.stat().st_mtime_ns)==old
    assert all((Path(p).read_bytes(),Path(p).stat().st_mtime_ns)==v for p,v in protected.items())
    assert len(errors)==1 and '實體板件' in errors[0][1] and '重新選擇' in errors[0][1]
    assert 'ROOT_MARKING_' not in str(errors) and str(actual.value) in caplog.text


@pytest.mark.parametrize(("kind", "part"), (("line", "box_body:left_side"), ("circle", "box_body:back")))
def test_external_scoped_body_piece_literal_to_selected_receiving_base_plate(tmp_path, kind, part):
    """Normal selected Bay bottom plate; the donor is its own per-Bay body owner."""
    from copy import deepcopy
    from hashlib import sha256
    from tests.test_issue3414_scoped_marking_proto import _ids, _assert_two_distinct_marks
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    from ae_engine.sheetmetal_drawing import LinePrimitive

    donor_path, donor_saved, donor, original = _saved_scoped_body_donor_fixture(tmp_path, kind, part)
    target_path = _raw_write(tmp_path / "target.p6fold", _real_source())
    saved = read_project(target_path)["snapshot"]
    live = deepcopy(saved)
    a, b = _ids(saved)
    opened = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 1), expected_owner=b)
    def fp(p):
        return sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns
    protected = {p: fp(p) for p in (donor_path, target_path)}
    source = dict(source_project_path=donor_path, source_project_sha256=fp(donor_path)[0], source_snapshot=donor_saved)
    target = dict(target_project_path=target_path, target_project_sha256=fp(target_path)[0],
                  target_snapshot=saved, target_live_snapshot=live, opened_target=opened)
    assert not api.list_external_box_piece_scoped_copy_candidates(source=source, target=target)
    assert all(row[0] != donor.owner_id for row in api.list_external_scoped_marking_copy_candidates(source=source, target=target))
    row, = api.list_external_scoped_body_piece_copy_candidates(source=source, target=target)
    assert row[:4] == (donor.owner_id, 0, 0, part) and row[5] == kind
    assert donor.owner_id not in (a,b)
    ports = dict(source=source, target=target, source_owner_id=donor.owner_id,
                 source_scoped_part_key=part, source_group_id=row[4])
    mark, current = api.verify_external_box_piece_scoped_copy(**ports)
    assert mark == original and current.owner_id == b
    reject = (
        dict(source_owner_id="wrong-owner"),
        dict(source_scoped_part_key="box_body:right_side"),
        dict(source_scoped_part_key="base_plate"),
        dict(source_scoped_part_key=None),
        dict(source_part_key=part),
        dict(source_group_id="wrong-token"),
    )
    for bad in reject:
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports, **bad})
    for bad in (dict(source_project_sha256="0"*64), dict(source_snapshot=saved)):
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports, "source": {**source, **bad}})
    other = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0,0), expected_owner=a)
    for bad in (dict(target_project_sha256="0"*64), dict(opened_target=other),
                dict(target_live_snapshot=_resize(live,1))):
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports, "target": {**target, **bad}})
    alias = tmp_path / "alias.p6fold"
    alias.write_bytes(donor_path.read_bytes())
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**{**ports, "source": {**source, "source_project_path": alias}})
    same = {**source, "source_project_path": target_path, "source_project_sha256": fp(target_path)[0], "source_snapshot": saved}
    with pytest.raises(ValueError, match="SAME_PHYSICAL_PROJECT"):
        api.list_external_scoped_body_piece_copy_candidates(source=same, target=target)
    # Persisted stale stock seal cannot be offered, nor rebound using an unrelated plate owner.
    drift = deepcopy(donor_saved)
    drift[api.ROOT_MARKING_STORE_KEY]["records"][donor.owner_id]["source_sha256"] = "0"*64
    drift_path = _raw_write(tmp_path/"drift.p6fold", drift)
    drift_source = dict(source_project_path=drift_path, source_project_sha256=fp(drift_path)[0],
                        source_snapshot=read_project(drift_path)["snapshot"])
    assert not api.list_external_scoped_body_piece_copy_candidates(source=drift_source, target=target)
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**{**ports, "source": drift_source})
    if kind == "line":
        group_dir = tmp_path/"group-source"; group_dir.mkdir()
        group_path, group_saved, group_donor, group_mark = _saved_scoped_body_donor_fixture(group_dir, "l", part)
        assert api.is_manual_group(group_mark)
        group_source = dict(source_project_path=group_path, source_project_sha256=fp(group_path)[0], source_snapshot=group_saved)
        assert not api.list_external_scoped_body_piece_copy_candidates(source=group_source, target=target)
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=Vec2(-1e6,-1e6))
    guide = next(p for p in opened.context.render_data.scene.primitives if isinstance(p, LinePrimitive) and p.layer == "BEND")
    pos = Vec2((guide.p1.x+guide.p2.x)/2+35, (guide.p1.y+guide.p2.y)/2)
    clone = api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=pos)
    assert clone != original
    result = {**live, api.SCOPED_BASE_PLATE_MARKS: api.commit_physical_sheet_marking(current, opened, (clone,)).scoped_store}
    final = read_project(_raw_write(tmp_path/"confirmed.p6fold", result))["snapshot"]
    assert a not in final[api.SCOPED_BASE_PLATE_MARKS]
    assert final[api.SCOPED_BASE_PLATE_MARKS][b]["features"] == [clone]
    assert api.open_receiving_body_piece_marking_draft(donor_saved, part, set_index=0, bay_index=0).saved_marks == (original,)
    def export(s, name):
        return api.export_current_receiving_multibay_dxf(s, physical_bay_geometry_provider=_provider(s)[0],
            flags={"base_plate": True}, output_dir=tmp_path/name, pre_commit_guard=lambda: None)
    before, after = export(saved,"before"), export(final,"after")
    _assert_two_distinct_marks(after,((),(clone,)))
    assert set(before)==set(after)
    def tags(file):
        doc=ezdxf.readfile(file);audit=doc.audit();assert doc.units==4 and not audit.errors and not audit.fixes
        return Counter((e.dxftype(),e.dxf.layer,tuple((t.code,t.value) for t in TagCollector.dxftags(e)
                       if t.code not in (5,330))) for e in doc.modelspace())
    for key in before:
        prior,new=tags(before[key]),tags(after[key])
        assert not prior-new
        extra=tuple((new-prior).elements())
        assert len(extra)==int("_bay_2:" in key)
        assert all(x[1]=="MARKING" for x in extra)
    donor_output=api.export_current_receiving_multibay_dxf(donor_saved,
        physical_bay_geometry_provider=_bound_body_mark_test_provider(donor_saved),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"donor-formal",
        pre_commit_guard=lambda:None)
    assert len(donor_output)==12
    selected = []
    for key,path in donor_output.items():
        counts=tags(path)
        if "_bay_1:" in key and key.endswith(part.replace(":","_")):
            selected.append(key)
            assert any(x[1]=="MARKING" for x in counts)
    assert len(selected)==1
    assert all(fp(p)==value for p,value in protected.items()) and live==saved


def _saved_two_bay_scoped_body_copy_target(tmp_path):
    from copy import deepcopy
    from phase6_project_file import PROJECT_SCHEMA, write_project
    stock=read_project(make_same_project_scoped_split_donor(tmp_path/"target-seed.p6fold"))["snapshot"]
    stock=_resize(stock,2); real=_real_source()
    for bi in range(2):
        cfg=real["receiving_layout"]["sets"][0]["bays"][bi]["nfb_config"]
        stock["receiving_layout"]=api.update_receiving_bay(stock["receiving_layout"],set_index=0,bay_index=bi,
            nfb_config_submitted=True,nfb_config=deepcopy(cfg))
    target_path=write_project(tmp_path/"target.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":stock})
    return target_path,read_project(target_path)["snapshot"]


def _make_saved_vault_scoped_body_copy_donor(tmp_path, source_key, tool):
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_door_to_custom_target import make_saved_vault_endcap_donor

    if tool == "line":
        donor, original = make_saved_vault_endcap_donor(tmp_path,source_key)
    else:
        raw = read_project(Path(__file__).parent/"fixtures"/"vault_overlay_w400_t2_fw25.p6fold")["snapshot"]
        g=api.resolve_saved_ordinary_copy_geometry(raw,source_key)
        receipt=api.open_selected_ordinary_marking_modal_source(raw,g,source_key)
        assert receipt.output_capability=="verified_normal" and tool in receipt.allowed_tools
        p=receipt.context.render_data.material.representative_point()
        if tool == "circle":
            original=api.create_physical_sheet_mark(receipt,(),tool="circle",centre=Vec2(p.x,p.y),diameter=5.)
        else:
            original=api.create_physical_sheet_mark(receipt,(),tool=tool,center=Vec2(p.x,p.y),
                arm_x=4.,arm_y=6.,spacing_x=20.,spacing_y=18.)
            original=api.edit_physical_manual_group(original,part_key=source_key,
                marking_draft=receipt,existing_features=(original,),member_id="top_right",offset_x=2.,offset_y=1.)
            assert api.is_manual_group(original)
        ws=Phase6DesignerWorkspace.from_snapshot(raw)
        update=api.prepare_workspace_initial_owner_marking_commit(raw,receipt,receipt,(original,))
        assert ws.commit_owner_marking_update(update,model=raw["model"],read_current_receipt=lambda:receipt)
        donor_path=write_project(tmp_path/f"{tool}-vault.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":{**raw,"workspace":ws.snapshot()}})
        donor=dict(source_snapshot=read_project(donor_path)["snapshot"],source_project_path=donor_path,
                   source_project_sha256=sha256(donor_path.read_bytes()).hexdigest(),source_part_key=source_key,
                   resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    return donor, original


@pytest.mark.parametrize(("source_key","tool","key"), [
    ("head","line","box_body:right_side"), ("door","circle","box_body:back"),
    ("head","quad_l","box_body:right_side"),
])
def test_saved_vault_literal_to_explicit_receiving_body_piece(tmp_path, source_key, tool, key):
    """Verified ordinary physical donor and explicit selected per-Bay stock."""
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    donor, original = _make_saved_vault_scoped_body_copy_donor(tmp_path, source_key, tool)
    donor_path=Path(donor["source_project_path"])
    donor_owner=api.resolve_workspace_physical_root_owner(donor["source_snapshot"],source_key)
    assert donor_owner
    external={k:donor[k] for k in ("source_project_path","source_project_sha256","source_snapshot")}
    target_path,saved=_saved_two_bay_scoped_body_copy_target(tmp_path)
    live=api.project_receiving_bay_legacy_aliases(saved,set_index=0,bay_index=1)
    scope=api.selected_receiving_body_piece_marking_scope(live,key,current_workspace=live)
    bound=_bound_body_mark_test_provider(live)(0,1)
    opened=api.open_selected_receiving_body_piece_marking_draft(live,key,scope,bound_geometry=bound,current_workspace=live)
    assert opened.owner_id is None and not opened.saved_marks
    def fp(p): return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
    protected={p:fp(p) for p in (target_path,donor_path)}
    ports=dict(project_path=target_path,project_sha256=fp(target_path)[0],saved_snapshot=saved,
        live_snapshot=live,opened_target=opened.receipt,bound_geometry=bound,current_workspace=live,external_source=external)
    row,=api.list_saved_scoped_body_piece_copy_candidates(**ports)
    assert row[:4]==(None,None,source_key,donor_owner) and row[5]==tool
    mark,current=api.verify_saved_scoped_body_piece_copy(source_group_id=row[4],**ports)
    assert mark==original and current.part_key==key
    for bad in ("0"*64,):
        with pytest.raises(ValueError):
            api.verify_saved_scoped_body_piece_copy(source_group_id=row[4],**{**ports,"external_source":{**external,"source_project_sha256":bad}})
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id="wrong-token",**ports)
    alias=tmp_path/"donor-alias.p6fold";alias.write_bytes(donor_path.read_bytes())
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id=row[4],**{**ports,
          "external_source":{**external,"source_project_path":alias}})
    with pytest.raises(ValueError):
        api.list_saved_scoped_body_piece_copy_candidates(**{**ports,"external_source":dict(
            source_project_path=target_path,source_project_sha256=fp(target_path)[0],source_snapshot=saved)})
    other_live=api.project_receiving_bay_legacy_aliases(saved,set_index=0,bay_index=0)
    other_scope=api.selected_receiving_body_piece_marking_scope(other_live,key,current_workspace=other_live)
    other_bound=_bound_body_mark_test_provider(other_live)(0,0)
    other=api.open_selected_receiving_body_piece_marking_draft(other_live,key,other_scope,
        bound_geometry=other_bound,current_workspace=other_live)
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id=row[4],**{**ports,
          "live_snapshot":other_live,"current_workspace":other_live,"bound_geometry":other_bound,"opened_target":other.receipt})
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_scoped_body_piece_copy(source_group_id=row[4],**ports,target_features=(),target_position=Vec2(-1e7,-1e7))
    centre=current.context.render_data.material.representative_point()
    clone=api.place_saved_scoped_body_piece_copy(source_group_id=row[4],**ports,target_features=(),target_position=Vec2(centre.x,centre.y))
    if tool == "quad_l":
        a=api.group_parameters(original); b=api.group_parameters(clone)
        assert a["group_id"]!=b["group_id"]
        assert {k:v for k,v in a.items() if k!="group_id"}=={k:v for k,v in b.items() if k!="group_id"}
        assert clone.offset==Vec2(centre.x,centre.y)
    prior=api.export_current_receiving_multibay_dxf(saved,physical_bay_geometry_provider=_bound_body_mark_test_provider(saved),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"prior",pre_commit_guard=lambda:None)
    candidate=api.prepare_receiving_body_piece_marking_commit(live,opened,(clone,),set_index=0,bay_index=1)
    final=read_project(write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":candidate}))["snapshot"]
    result=api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=1)
    assert result.saved_marks==(clone,) and result.owner_id!=donor_owner
    assert not api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=0).saved_marks
    out=api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=_bound_body_mark_test_provider(final),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"after",pre_commit_guard=lambda:None)
    assert len(prior)==len(out)==12 and set(prior)==set(out)
    for part,path in out.items():
        old,doc=ezdxf.readfile(prior[part]),ezdxf.readfile(path)
        assert old.units==doc.units==4 and not old.audit().errors and not doc.audit().errors
        layers={e.dxf.layer for e in doc.modelspace()}|{e.dxf.layer for e in old.modelspace()}
        assert _raw(path,layers-{"MARKING"})==_raw(prior[part],layers-{"MARKING"})
        before,after=_raw(prior[part],{"MARKING"}),_raw(path,{"MARKING"})
        assert after[:len(before)]==before
        added_count = len(clone.layered_profiles) if tool == "quad_l" else 1
        assert len(after)==len(before)+(added_count if "bay_2" in part and part.endswith(key.replace(":","_")) else 0)
    assert {p:fp(p) for p in protected}==protected


def test_saved_ordinary_receiving_root_donor_to_explicit_receiving_body_piece(tmp_path):
    """A verified ordinary single-Bay split donor is not a scoped occupant alias."""
    from pathlib import Path
    from hashlib import sha256
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    donor_path = tmp_path / "ordinary-source.p6fold"
    donor_path.write_bytes((Path(__file__).parent / "fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold").read_bytes())
    source = read_project(donor_path)["snapshot"]
    def fp(p): return sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns
    external = dict(source_project_path=donor_path, source_project_sha256=fp(donor_path)[0], source_snapshot=source)
    assert api.list_saved_box_body_piece_marking_copy_parts(**external, target_part_key="head") == ("box_body:left_side", "box_body:back")
    stock = {**source, "box_body_structure": source["workspace"]["box_body_structure"]}
    source_key, key = "box_body:left_side", "box_body:right_side"
    geometry = api.resolve_saved_ordinary_copy_geometry(stock, source_key)
    donor, receipt = api.open_box_body_piece_marking_modal_source(stock, geometry, source_key)
    original, = donor.saved_marks
    assert receipt.output_capability == "verified_normal" and receipt.owner_id == donor.owner_id
    target_path, saved = _saved_two_bay_scoped_body_copy_target(tmp_path)
    protected = {p:fp(p) for p in (donor_path, target_path)}
    def selected_ports(bi, part):
        live = api.project_receiving_bay_legacy_aliases(saved, set_index=0, bay_index=bi)
        scope = api.selected_receiving_body_piece_marking_scope(live, part, current_workspace=live)
        bound = _bound_body_mark_test_provider(live)(0, bi)
        opened = api.open_selected_receiving_body_piece_marking_draft(live, part, scope, bound_geometry=bound, current_workspace=live)
        return dict(project_path=target_path, project_sha256=fp(target_path)[0], saved_snapshot=saved,
                    live_snapshot=live, opened_target=opened.receipt, bound_geometry=bound,
                    current_workspace=live, external_source=external), opened
    ports, opened = selected_ports(1, key)
    rows = api.list_saved_scoped_body_piece_copy_candidates(**ports)
    assert {r[2] for r in rows} == {source_key, "box_body:back"}
    row, = (r for r in rows if r[2] == source_key)
    assert row[:4] == (0, 0, source_key, receipt.owner_id)
    mark, current = api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **ports)
    assert mark == original and current.part_key == key
    # Former same physical part+scope without an allocated target owner is not a donor.
    same_scope, _ = selected_ports(0, source_key)
    assert not any(r[3] == receipt.owner_id for r in api.list_saved_scoped_body_piece_copy_candidates(**same_scope))
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **same_scope)
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **{**ports, "external_source":{**external,"source_project_sha256":"0"*64}})
    alias = tmp_path / "alias.p6fold"; alias.write_bytes(donor_path.read_bytes())
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **{**ports, "external_source":{**external,"source_project_path":alias}})
    # Real multi-Bay Save/Open preserves the old root ledger but cannot
    # assign it to a new Bay. It must not become a selectable donor.
    ambiguous_path = write_project(tmp_path/"ambiguous-root.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":_resize(source,2)})
    ambiguous = read_project(ambiguous_path)["snapshot"]
    assert receipt.owner_id in ambiguous[api.ROOT_MARKING_STORE_KEY]["records"]
    ambiguous_ports = {**ports,"external_source":dict(source_project_path=ambiguous_path,
        source_project_sha256=fp(ambiguous_path)[0],source_snapshot=ambiguous)}
    assert not any(r[3]==receipt.owner_id for r in api.list_saved_scoped_body_piece_copy_candidates(**ambiguous_ports))
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **ambiguous_ports)
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_scoped_body_piece_copy(source_group_id=row[4], **ports, target_features=(), target_position=Vec2(-1e7,-1e7))
    centre = current.context.render_data.material.representative_point()
    clone = api.place_saved_scoped_body_piece_copy(source_group_id=row[4], **ports, target_features=(), target_position=Vec2(centre.x,centre.y))
    prior = api.export_current_receiving_multibay_dxf(saved,physical_bay_geometry_provider=_bound_body_mark_test_provider(saved),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"prior",pre_commit_guard=lambda:None)
    candidate = api.prepare_receiving_body_piece_marking_commit(ports["live_snapshot"],opened,(clone,),set_index=0,bay_index=1)
    final = read_project(write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":candidate}))["snapshot"]
    result = api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=1)
    assert result.saved_marks == (clone,) and result.owner_id != receipt.owner_id
    assert not api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=0).saved_marks
    out = api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=_bound_body_mark_test_provider(final),
        require_bay_identity=True,flags={"box_body":True},output_dir=tmp_path/"after",pre_commit_guard=lambda:None)
    assert len(prior)==len(out)==12 and set(prior)==set(out)
    for part,path in out.items():
        old,doc = ezdxf.readfile(prior[part]),ezdxf.readfile(path)
        assert old.units==doc.units==4 and not old.audit().errors and not doc.audit().errors
        layers={e.dxf.layer for e in doc.modelspace()}|{e.dxf.layer for e in old.modelspace()}
        assert _raw(path,layers-{"MARKING"})==_raw(prior[part],layers-{"MARKING"})
        before,after=_raw(prior[part],{"MARKING"}),_raw(path,{"MARKING"})
        assert after[:len(before)]==before
        assert len(after)==len(before)+(1 if "bay_2" in part and part.endswith(key.replace(":","_")) else 0)
    assert {p:fp(p) for p in protected}==protected


@pytest.mark.parametrize("kind", ("divider", "upper", "top", "side"))
def test_saved_receiving_derived_donor_to_explicit_body_piece(tmp_path, kind):
    _run_saved_receipted_donor_to_explicit_body_piece(tmp_path, kind)


def _make_saved_two_named_custom_copy_donor(tmp_path):
    """Two actual standalone catalog owners share a name, not identity."""
    from hashlib import sha256
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor

    source, original = make_saved_receipted_copy_donor(tmp_path, "custom")
    workspace = Phase6DesignerWorkspace.from_snapshot(source["source_snapshot"])
    second = workspace.add_custom_part(display_name="加強板", fold_axis="X", transverse_length=300)
    live = {"model":"金庫型","t":2,"workspace":workspace.snapshot()}
    stock = api.build_part_render_data(api.custom_part_spec(live,second))
    inventory = api.selected_normal_marking_inventory(second,stock)
    receipt = api.open_physical_sheet_marking(second,snapshot=live,geometry=inventory)
    point = stock.material.representative_point()
    other = receipt.create((),midpoint=Vec2(point.x,point.y),length=7,angle_deg=37)
    draft = api.open_workspace_owner_marking_draft(live,receipt)
    update = api.prepare_workspace_owner_marking_commit(live,draft,receipt,(other,))
    assert workspace.commit_owner_marking_update(update,model=live["model"],
        read_current_receipt=lambda:receipt,read_current_source=lambda:live)
    path = write_project(tmp_path/"two-named-custom.p6fold",{"schema":PROJECT_SCHEMA,
        "snapshot":{**live,"workspace":workspace.snapshot()}})
    saved = read_project(path)["snapshot"]
    catalog = api.resolve_custom_part_catalog(saved)
    assert catalog.get(source["source_part_key"])["display_name"] == catalog.get(second)["display_name"]
    assert catalog.get(source["source_part_key"])["physical_owner_id"] != receipt.owner_id
    return {**source,"source_snapshot":saved,"source_project_path":path,
            "source_project_sha256":sha256(path.read_bytes()).hexdigest()}, original, second, other


def test_saved_custom_donor_to_explicit_body_piece(tmp_path):
    _run_saved_receipted_donor_to_explicit_body_piece(tmp_path, "custom")


def _run_saved_receipted_donor_to_explicit_body_piece(tmp_path, kind):
    """Previously verified source owner, distinct explicitly selected Bay stock."""
    from hashlib import sha256
    from pathlib import Path
    from dataclasses import replace
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    if kind == "custom":
        source, original, second, other = _make_saved_two_named_custom_copy_donor(tmp_path)
    else:
        source, original = make_saved_receipted_copy_donor(tmp_path, kind)
    donor_path = Path(source["source_project_path"])
    ext = {k: source[k] for k in ("source_snapshot", "source_project_path", "source_project_sha256")}
    if kind not in ("divider", "custom"):
        owners = (api.list_saved_upper_panel_marking_copy_owners(**ext) if kind == "upper"
                  else api.list_saved_upper_top_frame_marking_copy_owners(**ext) if kind == "top"
                  else api.list_saved_upper_side_frame_marking_copy_owners(side="left", **ext))
        owner, = owners
        source["source_owner_receipt"] = owner
    choices = api.list_saved_endcap_marking_copy_candidates(source)
    assert len(choices) == 1
    def fp(p):
        return sha256(Path(p).read_bytes()).hexdigest(), Path(p).stat().st_mtime_ns
    key = "box_body:right_side"
    target_path, saved = _saved_two_bay_scoped_body_copy_target(tmp_path)
    live = api.project_receiving_bay_legacy_aliases(saved, set_index=0, bay_index=1)
    scope = api.selected_receiving_body_piece_marking_scope(live, key, current_workspace=live)
    bound = _bound_body_mark_test_provider(live)(0, 1)
    opened = api.open_selected_receiving_body_piece_marking_draft(live, key, scope, bound_geometry=bound, current_workspace=live)
    ports = dict(project_path=target_path, project_sha256=fp(target_path)[0], saved_snapshot=saved,
                 live_snapshot=live, opened_target=opened.receipt, bound_geometry=bound,
                 current_workspace=live, external_source=ext)
    rows = api.list_saved_scoped_body_piece_copy_candidates(**ports)
    row, = [r for r in rows if r[2] == source["source_part_key"]]
    assert row[:3] == ((None, None, source["source_part_key"]) if kind == "custom"
                       else (0, 0, source["source_part_key"]))
    if kind not in ("divider", "custom"):
        assert row[3] == owner.owner_id
    if kind == "custom":
        sibling, = [r for r in rows if r[2] == second]
        assert sibling[:3] == (None,None,second) and sibling[3] != row[3]
        assert sibling[4] != row[4]
        assert api.verify_saved_scoped_body_piece_copy(source_group_id=sibling[4], **ports)[0] == other != original
        stock = api.build_part_render_data(api.custom_part_spec(ext["source_snapshot"], row[2]))
        inventory = api.selected_normal_marking_inventory(row[2], stock)
        custom_receipt = api.open_physical_sheet_marking(row[2], snapshot=ext["source_snapshot"], geometry=inventory)
        assert custom_receipt.output_capability == "check_only" and custom_receipt.owner_id == row[3]
        original_dxf = tmp_path/"custom-original.dxf"
        api.save_part_render_data_dxf(stock, original_dxf, verify_reopen=True)
        before_custom = fp(original_dxf)
        with pytest.raises(ValueError, match="PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED"):
            api.save_confirmed_workspace_owner_marking_dxf(row[2], original_dxf,
                read_current=lambda:(ext["source_snapshot"],inventory),overwrite=True)
        assert fp(original_dxf) == before_custom
    if kind == "top":
        # Same part label in two real Bays: only the marked owner is offered.
        expanded_path = write_project(tmp_path/"two-bay-top-source.p6fold", {"schema":PROJECT_SCHEMA,
            "snapshot":_resize(ext["source_snapshot"],2)})
        expanded_ext = dict(source_snapshot=read_project(expanded_path)["snapshot"],
            source_project_path=expanded_path, source_project_sha256=fp(expanded_path)[0])
        sibling = api.open_receiving_upper_top_frame_owner_receipt(
            expanded_ext["source_snapshot"], row[2], set_index=0, bay_index=1)
        assert sibling.owner_id != row[3]
        expanded_ports = {**ports, "external_source":expanded_ext}
        expanded_row, = [r for r in api.list_saved_scoped_body_piece_copy_candidates(**expanded_ports) if r[2] == row[2]]
        assert expanded_row[:4] == row[:4]
        assert expanded_row[4] != row[4]
        assert api.verify_saved_scoped_body_piece_copy(source_group_id=expanded_row[4], **expanded_ports)[0] == original
        with pytest.raises(ValueError):
            api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **expanded_ports)
    mark, current = api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **ports)
    assert mark == original and current.part_key == key and current.receiving_body_piece_scope == scope
    protected = {p: fp(p) for p in (donor_path, target_path)}
    from copy import deepcopy
    stale = deepcopy(ext["source_snapshot"])
    stale[api.ROOT_MARKING_STORE_KEY]["records"][row[3]]["source_sha256"] = "0"*64
    stale_path = write_project(tmp_path/"stale-source.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":stale})
    stale_ext = dict(source_snapshot=read_project(stale_path)["snapshot"],
                   source_project_path=stale_path, source_project_sha256=fp(stale_path)[0])
    stale_ports = {**ports, "external_source":stale_ext}
    assert not any(r[3] == row[3] for r in api.list_saved_scoped_body_piece_copy_candidates(**stale_ports))
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **stale_ports)
    assert stale_ext["source_snapshot"][api.ROOT_MARKING_STORE_KEY]["records"][row[3]]["features"]
    if kind == "custom":
        remaining, = [r for r in api.list_saved_scoped_body_piece_copy_candidates(**stale_ports) if r[2] == second]
        assert remaining[3] == sibling[3] and remaining[4] != sibling[4]
        assert api.verify_saved_scoped_body_piece_copy(source_group_id=remaining[4], **stale_ports)[0] == other
    if kind == "divider":
        # Original C stock remains explicitly single-Bay. Do not treat an
        # old root mark as a certified donor after changing source scope.
        multi_path = write_project(tmp_path/"multi-c-source.p6fold", {"schema":PROJECT_SCHEMA,
            "snapshot":_resize(ext["source_snapshot"],2)})
        multi_ext = dict(source_snapshot=read_project(multi_path)["snapshot"],
            source_project_path=multi_path, source_project_sha256=fp(multi_path)[0])
        multi_ports = {**ports, "external_source":multi_ext}
        assert not any(r[2] == row[2] for r in api.list_saved_scoped_body_piece_copy_candidates(**multi_ports))
        with pytest.raises(ValueError):
            api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **multi_ports)
    for changed in ({"opened_target": replace(opened.receipt, source_sha256="0"*64)},
                    {"external_source": {**ext, "source_project_sha256": "0"*64}}):
        with pytest.raises(ValueError):
            api.verify_saved_scoped_body_piece_copy(source_group_id=row[4], **{**ports, **changed})
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_scoped_body_piece_copy(source_group_id=row[4], **ports, target_features=(), target_position=Vec2(-1e7,-1e7))
    centre = current.context.render_data.material.representative_point()
    clone = api.place_saved_scoped_body_piece_copy(source_group_id=row[4], **ports, target_features=(), target_position=Vec2(centre.x, centre.y))
    before = api.export_current_receiving_multibay_dxf(saved, physical_bay_geometry_provider=_bound_body_mark_test_provider(saved),
            require_bay_identity=True, flags={"box_body":True}, output_dir=tmp_path/"before", pre_commit_guard=lambda:None)
    protected.update({p:fp(p) for p in before.values()})
    candidate = api.prepare_receiving_body_piece_marking_commit(live, opened, (clone,), set_index=0,bay_index=1)
    final = read_project(write_project(tmp_path/"copied.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":candidate}))["snapshot"]
    result = api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=1)
    assert result.saved_marks == (clone,) and result.owner_id != row[3]
    assert not api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=0).saved_marks
    after = api.export_current_receiving_multibay_dxf(final, physical_bay_geometry_provider=_bound_body_mark_test_provider(final),
            require_bay_identity=True, flags={"box_body":True}, output_dir=tmp_path/"after", pre_commit_guard=lambda:None)
    assert set(before) == set(after) and len(after) == 12
    for part, path in after.items():
        old, doc = ezdxf.readfile(before[part]), ezdxf.readfile(path)
        assert old.units == doc.units == 4 and not old.audit().errors and not doc.audit().errors
        layers = {e.dxf.layer for e in doc.modelspace()} | {e.dxf.layer for e in old.modelspace()}
        assert _raw(path,layers-{"MARKING"}) == _raw(before[part],layers-{"MARKING"})
        a,b = _raw(before[part],{"MARKING"}),_raw(path,{"MARKING"})
        assert b[:len(a)] == a
        assert len(b) == len(a) + ("bay_2" in part and part.endswith("box_body_right_side"))
    assert {p:fp(p) for p in protected} == protected


def test_saved_top_frame_circle_remains_unavailable_to_scoped_body_copy(tmp_path):
    """A real legal circular top-frame mark must retain the old donor restriction."""
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    path = Path(__file__).parent/"fixtures"/"issue3414_r5_single_bay_top_frame.p6fold"
    snapshot = read_project(path)["snapshot"]
    part = api.TOP_FRAME_KEY
    owner = api.open_receiving_upper_top_frame_owner_receipt(snapshot,part,set_index=0,bay_index=0)
    stock = api.resolve_saved_upper_top_frame_stock_for_owner(snapshot,part,expected_owner=owner)
    inventory = api.selected_normal_marking_inventory(part,stock)
    receipt = api.open_selected_ordinary_marking_modal_source(snapshot,inventory,part)
    point = receipt.context.render_data.material.representative_point()
    circle = api.create_physical_sheet_mark(receipt,(),tool="circle",centre=Vec2(point.x,point.y),diameter=2)
    draft = api.open_workspace_owner_marking_draft(snapshot,receipt)
    commit = api.prepare_workspace_owner_marking_commit(snapshot,draft,receipt,(circle,))
    authored = deepcopy(snapshot)
    authored[api.ROOT_MARKING_STORE_KEY] = apply_workspace_owner_marking_commit(snapshot,commit,receipt)
    donor = write_project(tmp_path/"circle-top.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":authored})
    source = read_project(donor)["snapshot"]
    ext = dict(source_snapshot=source,source_project_path=donor,source_project_sha256=sha256(donor.read_bytes()).hexdigest())
    assert api.open_workspace_owner_marking_draft(source,receipt).saved_marks == (circle,)
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS"):
        api.list_saved_endcap_marking_copy_candidates(dict(**ext,source_part_key=part,
            source_owner_receipt=owner,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry))
    source_dxf = tmp_path/"circle-top.dxf"
    api.save_confirmed_workspace_owner_marking_dxf(part,source_dxf,read_current=lambda:(source,inventory))
    d = ezdxf.readfile(source_dxf)
    assert d.units == 4 and not d.audit().errors and len(d.modelspace().query('CIRCLE[layer=="MARKING"]')) == 1
    target_path,saved = _saved_two_bay_scoped_body_copy_target(tmp_path)
    live = api.project_receiving_bay_legacy_aliases(saved,set_index=0,bay_index=1)
    key = "box_body:right_side"
    scope = api.selected_receiving_body_piece_marking_scope(live,key,current_workspace=live)
    bound = _bound_body_mark_test_provider(live)(0,1)
    opened = api.open_selected_receiving_body_piece_marking_draft(live,key,scope,bound_geometry=bound,current_workspace=live)
    ports = dict(project_path=target_path,project_sha256=sha256(target_path.read_bytes()).hexdigest(),
        saved_snapshot=saved,live_snapshot=live,opened_target=opened.receipt,bound_geometry=bound,current_workspace=live,external_source=ext)
    rows = api.list_saved_scoped_body_piece_copy_candidates(**ports)
    assert not any(r[2] == part for r in rows)
    # Manufacture the forbidden token only inside the test, to prove the
    # Verify path also rejects a stale or forced chooser selection.
    from ae_engine.operator_manual_marking_copy import _scoped_body_copy_selection_key
    binding = (str(target_path.resolve()),ports["project_sha256"],opened.set_id,opened.bay_id,
               key,opened.owner_id,opened.source_sha256)
    forced = _scoped_body_copy_selection_key(str(donor.resolve()),ext["source_project_sha256"],
        0,0,part,receipt.owner_id,receipt.source_sha256,circle,binding)
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(source_group_id=forced,**ports)
    # The older scoped bottom plate remains literal-only and retains this
    # exact donor restriction too, even if a chooser token is forced.
    from ae_engine.operator_manual_marking_copy import _external_bound_literal_key, _open_external_box_piece_scoped_target
    base_path = _raw_write(tmp_path/"base-target.p6fold", _real_source())
    base_saved = read_project(base_path)["snapshot"]
    _, b = _ids(base_saved)
    base_open = api.open_physical_sheet_marking("base_plate", snapshot=base_saved, selection=(0,1), expected_owner=b)
    base = dict(target_project_path=base_path, target_project_sha256=sha256(base_path.read_bytes()).hexdigest(),
        target_snapshot=base_saved, target_live_snapshot=base_saved, opened_target=base_open)
    assert not api.list_external_receipted_marking_copy_candidates(source=ext,target=base)
    target_path, current, seal = _open_external_box_piece_scoped_target(**base)
    base_binding = (target_path, base["target_project_sha256"], current.owner_id, seal, tuple(current._selection.location))
    token = _external_bound_literal_key(circle,str(donor.resolve()),ext["source_project_sha256"],part,
        receipt.owner_id,receipt.source_sha256,base_binding,source_location=(0,0))
    with pytest.raises(ValueError,match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(source=ext,target=base,source_owner_id=receipt.owner_id,
            source_receipted_part_key=part,source_group_id=token)


@pytest.mark.parametrize("kind", ("divider", "upper", "top", "side", "custom"))
def test_saved_receipted_literal_to_explicit_receiving_base_plate(tmp_path, kind):
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path
    from ae_engine.sheetmetal_drawing import LinePrimitive
    from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor
    from tests.test_issue3414_scoped_marking_proto import _assert_two_distinct_marks
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    if kind == "custom":
        donor, original, second, sibling = _make_saved_two_named_custom_copy_donor(tmp_path)
    else:
        donor, original = make_saved_receipted_copy_donor(tmp_path, kind)
    part = donor["source_part_key"]
    source = {k: donor[k] for k in ("source_snapshot", "source_project_path", "source_project_sha256")}
    path = _raw_write(tmp_path/"explicit-bottom.p6fold", _real_source())
    saved = read_project(path)["snapshot"]
    live = deepcopy(saved)
    a, b = _ids(saved)
    opened = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 1), expected_owner=b)
    target = dict(target_project_path=path, target_project_sha256=sha256(path.read_bytes()).hexdigest(),
                  target_snapshot=saved, target_live_snapshot=live, opened_target=opened)
    choices = api.list_external_receipted_marking_copy_candidates(source=source, target=target)
    row, = (r for r in choices if r[3] == part)
    assert row[1:3] == ((None, None) if kind == "custom" else (0, 0))
    assert row[5] == "line" and row[8] == pytest.approx(5)
    ports = dict(source=source, target=target, source_owner_id=row[0],
                 source_receipted_part_key=part, source_group_id=row[4])
    resolved, current = api.verify_external_box_piece_scoped_copy(**ports)
    assert resolved == original and current.owner_id == b
    if kind == "custom":
        other, = (r for r in choices if r[3] == second)
        assert other[0] != row[0] and other[4] != row[4]
        assert api.verify_external_box_piece_scoped_copy(**{**ports, "source_owner_id": other[0],
            "source_receipted_part_key": second, "source_group_id": other[4]})[0] == sibling != original
    for changes in (
            {"source_owner_id": "wrong"}, {"source_receipted_part_key": "head"},
            {"source_group_id": "wrong"}, {"source_scoped_part_key": "box_body:back"},
            {"source": {**source, "source_project_sha256": "0"*64}},
            {"target": {**target, "target_project_sha256": "0"*64}},
            {"target": {**target, "opened_target": api.open_physical_sheet_marking(
                "base_plate", snapshot=live, selection=(0, 0), expected_owner=a)}},
            {"target": {**target, "target_live_snapshot": _resize(live, 1)}}):
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports, **changes})
    donor_path = source["source_project_path"]
    original_bytes = donor_path.read_bytes()
    donor_path.write_bytes(original_bytes+b"\n")
    try:
        with pytest.raises(ValueError, match="SOURCE_SAVED_SOURCE_CHANGED"):
            api.verify_external_box_piece_scoped_copy(**ports)
    finally:
        donor_path.write_bytes(original_bytes)
    provider, _ = _provider(saved)
    before = api.export_current_receiving_multibay_dxf(saved, physical_bay_geometry_provider=provider,
        flags={"base_plate": True}, output_dir=tmp_path/"before", pre_commit_guard=lambda: None)
    def fp(p):
        p = Path(p)
        return sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns
    protected = {p: fp(p) for p in (path, donor_path, *before.values())}
    guide = next(p for p in opened.context.render_data.scene.primitives if isinstance(p, LinePrimitive) and p.layer=="BEND")
    pos = Vec2((guide.p1.x+guide.p2.x)/2+35, (guide.p1.y+guide.p2.y)/2)
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=Vec2(-100000,-100000))
    clone = api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=pos)
    store = api.SCOPED_BASE_PLATE_MARKS
    final = read_project(_raw_write(tmp_path/"confirmed.p6fold", {**live,
        store: api.commit_physical_sheet_marking(current,opened,(clone,)).scoped_store}))["snapshot"]
    assert a not in final[store] and final[store][b]["features"] == [clone]
    provider, _ = _provider(final)
    after = api.export_current_receiving_multibay_dxf(final, physical_bay_geometry_provider=provider,
        flags={"base_plate": True}, output_dir=tmp_path/"after", pre_commit_guard=lambda: None)
    _assert_two_distinct_marks(after, ((), (clone,)))
    assert set(before)==set(after)
    for key in before:
        for p in (before[key],after[key]):
            d=ezdxf.readfile(p); audit=d.audit(); assert d.units==4 and not audit.errors and not audit.fixes
        assert _raw(before[key],{"CUTTING","BEND","BLIND_HOLE"}) == _raw(after[key],{"CUTTING","BEND","BLIND_HOLE"})
    assert all(fp(p)==value for p,value in protected.items()) and live==saved


def _same_project_derived_copy_fixture(tmp_path):
    from hashlib import sha256
    from copy import deepcopy
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor

    donor, mark = make_saved_receipted_copy_donor(tmp_path, "top")
    saved = _resize(donor["source_snapshot"], 2)
    real = _real_source()
    # The original upper frame reader is valid only on the non-NFB donor
    # Bay. The distinct second Bay has the real committed NFB geometry.
    cfg = real["receiving_layout"]["sets"][0]["bays"][1]["nfb_config"]
    saved["receiving_layout"] = api.update_receiving_bay(saved["receiving_layout"],
        set_index=0, bay_index=1, nfb_config_submitted=True, nfb_config=deepcopy(cfg))
    path = write_project(tmp_path/"same-project.p6fold", {"schema":PROJECT_SCHEMA,"snapshot":saved})
    saved = read_project(path)["snapshot"]
    digest = sha256(path.read_bytes()).hexdigest()
    owner, = api.list_saved_upper_top_frame_marking_copy_owners(source_snapshot=saved,
        source_project_path=path,source_project_sha256=digest)
    sibling = api.open_receiving_upper_top_frame_owner_receipt(saved,api.TOP_FRAME_KEY,set_index=0,bay_index=1)
    assert owner.owner_id != sibling.owner_id
    return path, saved, owner, mark


def test_same_project_saved_derived_donor_rechecks_current_physical_source(tmp_path):
    from hashlib import sha256
    from copy import deepcopy
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from ae_engine.operator_manual_marking_copy import _resolve_bound_saved_marking_geometry, _read_copy_source_owner

    path,saved,owner,mark = _same_project_derived_copy_fixture(tmp_path)
    digest=sha256(path.read_bytes()).hexdigest()
    key="box_body:right_side"
    live=api.project_receiving_bay_legacy_aliases(saved,set_index=0,bay_index=1)
    scope=api.selected_receiving_body_piece_marking_scope(live,key,current_workspace=live)
    bound=_bound_body_mark_test_provider(live)(0,1)
    opened=api.open_selected_receiving_body_piece_marking_draft(live,key,scope,bound_geometry=bound,current_workspace=live)
    ports=dict(project_path=path,project_sha256=digest,saved_snapshot=saved,live_snapshot=live,
               opened_target=opened.receipt,bound_geometry=bound,current_workspace=live)
    row,=api.list_saved_scoped_body_piece_copy_candidates(**ports)
    assert row[:4]==(0,0,api.TOP_FRAME_KEY,owner.owner_id)
    selected,receipt=api.verify_saved_scoped_body_piece_copy(source_group_id=row[4],**ports)
    assert selected==mark and receipt.part_key==key
    # Replaying a different live source mark, not just a false target label.
    source_live=api.project_receiving_bay_legacy_aliases(live,set_index=0,bay_index=0)
    geometry=_resolve_bound_saved_marking_geometry(source_live,api.TOP_FRAME_KEY,api.resolve_saved_ordinary_copy_geometry,
        source_owner_receipt=owner)
    source_receipt,_=_read_copy_source_owner(source_live,geometry,api.TOP_FRAME_KEY,None,source_owner_receipt=owner)
    p=source_receipt.context.render_data.material.representative_point()
    different=source_receipt.create((),midpoint=Vec2(p.x,p.y),length=7,angle_deg=37)
    for change in ("deleted","changed","sha","retired"):
        altered=deepcopy(live)
        records=altered[api.ROOT_MARKING_STORE_KEY]["records"]
        if change=="deleted":
            records.pop(owner.owner_id)
        elif change=="changed":
            records[owner.owner_id]["features"]=(different,)
        elif change=="sha":
            records[owner.owner_id]["source_sha256"]="0"*64
        else:
            # Remove/re-add the source upper inner door, not the destination.
            layout=altered["receiving_layout"]
            state=deepcopy(layout["sets"][0]["bays"][0]["door_state"])
            layout=api.update_receiving_bay(layout,set_index=0,bay_index=0,door_state={**state,"inner_doors":[]})
            altered["receiving_layout"]=api.update_receiving_bay(layout,set_index=0,bay_index=0,door_state=state)
        stale={**ports,"live_snapshot":altered,"current_workspace":altered}
        if change=="retired":
            stale["bound_geometry"]=_bound_body_mark_test_provider(altered)(0,1)
        assert not api.list_saved_scoped_body_piece_copy_candidates(**stale)
        with pytest.raises(ValueError):
            api.verify_saved_scoped_body_piece_copy(source_group_id=row[4],**stale)
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_scoped_body_piece_copy(source_group_id=row[4],**ports,target_features=(),target_position=Vec2(-1e7,-1e7))
    p=receipt.context.render_data.material.representative_point()
    clone=api.place_saved_scoped_body_piece_copy(source_group_id=row[4],**ports,target_features=(),target_position=Vec2(p.x,p.y))
    committed=api.prepare_receiving_body_piece_marking_commit(live,opened,(clone,),set_index=0,bay_index=1)
    final=read_project(write_project(tmp_path/"same-project-copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":committed}))["snapshot"]
    assert api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=1).saved_marks==(clone,)
    assert not api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=0).saved_marks
    assert tuple(api.read_workspace_marking_owner_record(final,owner.owner_id)["features"])==(mark,)
    assert sha256(path.read_bytes()).hexdigest()==digest


def test_same_project_receipted_donor_to_selected_base_plate(tmp_path):
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project, read_project
    from ae_engine.sheetmetal_drawing import LinePrimitive
    from ae_engine.operator_manual_marking_copy import _resolve_bound_saved_marking_geometry, _read_copy_source_owner
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_scoped_marking_proto import _assert_two_distinct_marks
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    path, saved, owner, mark = _same_project_derived_copy_fixture(tmp_path)
    digest = sha256(path.read_bytes()).hexdigest()
    live = api.project_receiving_bay_legacy_aliases(saved, set_index=0, bay_index=1)
    a, b = _ids(saved)
    opened = api.open_physical_sheet_marking("base_plate", snapshot=live,
                                             selection=(0, 1), expected_owner=b)
    source = dict(source_project_path=path, source_project_sha256=digest, source_snapshot=saved)
    target = dict(target_project_path=path, target_project_sha256=digest, target_snapshot=saved,
                  target_live_snapshot=live, opened_target=opened)
    row, = api.list_same_project_receipted_marking_copy_candidates(source=source, target=target)
    assert row[:4] == (owner.owner_id, 0, 0, api.TOP_FRAME_KEY)
    assert row[5] == "line" and row[8] == pytest.approx(5)
    ports = dict(source=source, target=target, source_owner_id=row[0],
                 source_receipted_part_key=row[3], source_group_id=row[4], same_project_receipted=True)
    exact, current = api.verify_external_box_piece_scoped_copy(**ports)
    assert exact == mark and current.owner_id == b
    # The old external entry does not silently accept the same file.
    with pytest.raises(ValueError, match="SAME_PHYSICAL_PROJECT"):
        api.list_external_receipted_marking_copy_candidates(source=source, target=target)
    with pytest.raises(ValueError, match="SAME_PHYSICAL_PROJECT"):
        api.verify_external_box_piece_scoped_copy(**{**ports, "same_project_receipted": False})
    with pytest.raises(ValueError, match="SAME_PHYSICAL_OWNER"):
        api.verify_external_box_piece_scoped_copy(**{**ports, "source_owner_id": b})
    with pytest.raises(ValueError, match="EXPLICIT_PHYSICAL_SOURCE"):
        api.verify_external_box_piece_scoped_copy(**{**ports, "same_project_receipted": "true"})
    other = write_project(tmp_path/"same-content-other-file.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": saved})
    different_file = {**source, "source_project_path": other,
                      "source_project_sha256": sha256(other.read_bytes()).hexdigest()}
    with pytest.raises(ValueError, match="SAME_PHYSICAL_PROJECT"):
        api.verify_external_box_piece_scoped_copy(**{**ports, "source": different_file})
    foreign = _real_source()
    foreign_owner = _ids(foreign)[0]
    wrong_opened = api.open_physical_sheet_marking("base_plate", snapshot=foreign,
                                               selection=(0, 0), expected_owner=foreign_owner)
    for changes in (
        {"source_owner_id": "wrong"}, {"source_receipted_part_key": "head"},
        {"source_group_id": "wrong"}, {"source_scoped_part_key": "box_body:back"},
        {"source": {**source, "source_project_sha256": "0"*64}},
        {"target": {**target, "target_project_sha256": "0"*64}},
        {"target": {**target, "opened_target": wrong_opened}},
        {"target": {**target, "target_live_snapshot": _resize(live, 1)}}):
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports, **changes})
    # Replay the real saved source Bay's stock through the existing owner reader.
    source_live = api.project_receiving_bay_legacy_aliases(live, set_index=0, bay_index=0)
    geometry = _resolve_bound_saved_marking_geometry(source_live, api.TOP_FRAME_KEY,
        api.resolve_saved_ordinary_copy_geometry, source_owner_receipt=owner)
    source_receipt, _ = _read_copy_source_owner(source_live, geometry, api.TOP_FRAME_KEY,
        None, source_owner_receipt=owner)
    p = source_receipt.context.render_data.material.representative_point()
    changed = source_receipt.create((), midpoint=Vec2(p.x, p.y), length=7, angle_deg=37)
    for change in ("deleted", "changed", "sha", "retired"):
        altered = deepcopy(live)
        records = altered[api.ROOT_MARKING_STORE_KEY]["records"]
        if change == "deleted":
            records.pop(owner.owner_id)
        elif change == "changed":
            records[owner.owner_id]["features"] = (changed,)
        elif change == "sha":
            records[owner.owner_id]["source_sha256"] = "0"*64
        else:
            layout = altered["receiving_layout"]
            state = deepcopy(layout["sets"][0]["bays"][0]["door_state"])
            layout = api.update_receiving_bay(layout,set_index=0,bay_index=0,
                door_state={**state,"inner_doors":[]})
            altered["receiving_layout"] = api.update_receiving_bay(layout,set_index=0,bay_index=0,door_state=state)
        stale = {**target, "target_live_snapshot": altered}
        assert not api.list_same_project_receipted_marking_copy_candidates(source=source, target=stale)
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports, "target": stale})
    orig_bytes = path.read_bytes()
    path.write_bytes(orig_bytes+b"\n")
    try:
        with pytest.raises(ValueError, match="SAVED_SOURCE_CHANGED"):
            api.verify_external_box_piece_scoped_copy(**ports)
    finally:
        path.write_bytes(orig_bytes)
    guide = next(p for p in opened.context.render_data.scene.primitives
                 if isinstance(p, LinePrimitive) and p.layer=="BEND")
    pos = Vec2((guide.p1.x+guide.p2.x)/2+35, (guide.p1.y+guide.p2.y)/2)
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=Vec2(-100000,-100000))
    clone = api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=pos)
    store = api.SCOPED_BASE_PLATE_MARKS
    final = read_project(write_project(tmp_path/"confirmed.p6fold", {"schema": PROJECT_SCHEMA, "snapshot":
        {**live,store:api.commit_physical_sheet_marking(current,opened,(clone,)).scoped_store}}))["snapshot"]
    assert a not in final[store] and final[store][b]["features"] == [clone]
    assert tuple(api.read_workspace_marking_owner_record(final,owner.owner_id)["features"])==(mark,)
    reloaded = api.open_physical_sheet_marking("base_plate",snapshot=final,selection=(0,1),expected_owner=b)
    assert reloaded.saved_marks == (clone,)
    # The source Bay is deliberately non-NFB. Copy does not certify its
    # stock or bypass the existing V5 trial export guard.
    blocked = tmp_path/"unverified-target.dxf"
    with pytest.raises(ValueError,match="未驗證試作"):
        api.save_part_render_data_dxf(reloaded.context.render_data,blocked)
    assert not blocked.exists()

    # After independently configuring the other Bay with the existing real
    # approved CSV fixture, the unchanged target retains its original owner
    # and stroke. Only this separately qualified all-base scope may use the
    # original multibay batch writer. Do not transfer source qualification.
    real = _real_source()
    cfg = real["receiving_layout"]["sets"][0]["bays"][0]["nfb_config"]
    ready = deepcopy(final)
    ready["receiving_layout"] = api.update_receiving_bay(ready["receiving_layout"],
        set_index=0,bay_index=0,nfb_config_submitted=True,nfb_config=deepcopy(cfg))
    target_after = api.open_physical_sheet_marking("base_plate",snapshot=ready,
        selection=(0,1),expected_owner=b)
    assert target_after.saved_marks == (clone,)
    clean=deepcopy(ready)
    clean.pop(store)
    provider,_ = _provider(clean)
    before=api.export_current_receiving_multibay_dxf(clean,physical_bay_geometry_provider=provider,
        flags={"base_plate":True},output_dir=tmp_path/"before",pre_commit_guard=lambda:None)
    protected={Path(p):(sha256(Path(p).read_bytes()).hexdigest(),Path(p).stat().st_mtime_ns)
        for p in before.values()}
    provider,_ = _provider(ready)
    after=api.export_current_receiving_multibay_dxf(ready,physical_bay_geometry_provider=provider,
        flags={"base_plate":True},output_dir=tmp_path/"after",pre_commit_guard=lambda:None)
    _assert_two_distinct_marks(after,((),(clone,)))
    assert set(before)==set(after)
    for key in before:
        for p in (before[key],after[key]):
            d=ezdxf.readfile(p); audit=d.audit(); assert d.units==4 and not audit.errors and not audit.fixes
        assert _raw(before[key],{"CUTTING","BEND","BLIND_HOLE"}) == _raw(after[key],{"CUTTING","BEND","BLIND_HOLE"})
    assert all((sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)==fp for p,fp in protected.items())
    assert path.read_bytes()==orig_bytes


def test_same_project_scoped_body_donor_to_selected_base_plate(tmp_path):
    """Same saved Receiving project; separate Bay body source and selected bottom owner."""
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    from ae_engine.sheetmetal_drawing import LinePrimitive
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_scoped_marking_proto import _assert_two_distinct_marks

    part = "box_body:left_side"
    path, saved, donor, original = _saved_scoped_body_donor_fixture(tmp_path, "line", part)
    digest = sha256(path.read_bytes()).hexdigest()
    old = path.read_bytes(), path.stat().st_mtime_ns
    live = api.project_receiving_bay_legacy_aliases(saved,set_index=0,bay_index=1)
    a,b = _ids(saved)
    opened = api.open_physical_sheet_marking("base_plate",snapshot=live,selection=(0,1),expected_owner=b)
    source = dict(source_project_path=path,source_project_sha256=digest,source_snapshot=saved)
    target = dict(target_project_path=path,target_project_sha256=digest,target_snapshot=saved,
                  target_live_snapshot=live,opened_target=opened)
    rows = api.list_same_project_receipted_marking_copy_candidates(source=source,target=target)
    row, = [r for r in rows if r[0] == donor.owner_id and r[3] == part]
    assert row[:4] == (donor.owner_id,0,0,part) and row[5] == "line"
    ports = dict(source=source,target=target,source_owner_id=row[0],
                 source_receipted_part_key=part,source_group_id=row[4],same_project_receipted=True)
    selected,current = api.verify_external_box_piece_scoped_copy(**ports)
    assert selected == original and current.owner_id == b and donor.owner_id not in (a,b)
    with pytest.raises(ValueError,match="SAME_PHYSICAL_PROJECT"):
        api.list_external_scoped_body_piece_copy_candidates(source=source,target=target)
    with pytest.raises(ValueError,match="SAME_PHYSICAL_PROJECT"):
        api.verify_external_box_piece_scoped_copy(**{**ports,"same_project_receipted":False})
    for bad in ({"source_owner_id":a},{"source_receipted_part_key":"box_body:back"},
                {"source_group_id":"stale"},{"source_owner_id":b},
                {"source":{**source,"source_project_sha256":"0"*64}}):
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports,**bad})
    changed_donor=api.open_receiving_body_piece_marking_draft(live,part,set_index=0,bay_index=0)
    pos=changed_donor.receipt.context.render_data.material.representative_point()
    changed_mark=api.create_physical_sheet_mark(changed_donor.receipt,(),tool="line",
                    midpoint=Vec2(pos.x,pos.y),length=7.,angle_deg=37.)
    for change in ("deleted","changed","sha"):
        altered=deepcopy(live)
        records=altered[api.ROOT_MARKING_STORE_KEY]["records"]
        if change=="deleted":
            records.pop(donor.owner_id)
        elif change=="changed":
            records[donor.owner_id]["features"]=(changed_mark,)
        else:
            records[donor.owner_id]["source_sha256"]="0"*64
        stale={**target,"target_live_snapshot":altered}
        assert all(r[0]!=donor.owner_id for r in api.list_same_project_receipted_marking_copy_candidates(source=source,target=stale))
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports,"target":stale})
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_external_box_piece_scoped_copy(**ports,target_features=(),target_position=Vec2(-1e6,-1e6))
    guide=next(p for p in opened.context.render_data.scene.primitives if isinstance(p,LinePrimitive) and p.layer=="BEND")
    p=Vec2((guide.p1.x+guide.p2.x)/2+35,(guide.p1.y+guide.p2.y)/2)
    clone=api.place_external_box_piece_scoped_copy(**ports,target_features=(),target_position=p)
    store=api.SCOPED_BASE_PLATE_MARKS
    final=read_project(_raw_write(tmp_path/"confirmed.p6fold",
        {**live,store:api.commit_physical_sheet_marking(current,opened,(clone,)).scoped_store}))["snapshot"]
    assert final[store].get(a)==saved.get(store,{}).get(a) and final[store][b]["features"]==[clone]
    assert api.open_receiving_body_piece_marking_draft(final,part,set_index=0,bay_index=0).saved_marks==(original,)
    assert not api.open_receiving_body_piece_marking_draft(final,part,set_index=0,bay_index=1).saved_marks
    def export(s, name, flag):
        return api.export_current_receiving_multibay_dxf(s,
            physical_bay_geometry_provider=(_provider(s)[0] if flag=="base_plate" else _bound_body_mark_test_provider(s)),
            require_bay_identity=flag=="box_body",flags={flag:True},output_dir=tmp_path/name,pre_commit_guard=lambda:None)
    def tags(file):
        doc=ezdxf.readfile(file); audit=doc.audit()
        assert doc.units==4 and not audit.errors and not audit.fixes
        return Counter((e.dxftype(),e.dxf.layer,tuple((t.code,t.value) for t in TagCollector.dxftags(e)
                       if t.code not in (5,330))) for e in doc.modelspace())
    for flag in ("base_plate","box_body"):
        before,after=export(saved,"before-"+flag,flag),export(final,"after-"+flag,flag)
        assert set(before)==set(after)
        if flag=="base_plate":
            _assert_two_distinct_marks(after,(tuple(saved.get(store,{}).get(a,{}).get("features",())),(clone,)))
        for key in before:
            prior,new=tags(before[key]),tags(after[key])
            assert not prior-new
            extra=tuple((new-prior).elements())
            assert len(extra)==int(flag=="base_plate" and "_bay_2:" in key)
            assert all(x[1]=="MARKING" for x in extra)
    assert (path.read_bytes(),path.stat().st_mtime_ns)==old


def _same_project_ordinary_single_bay_body_fixture(tmp_path):
    from copy import deepcopy
    from pathlib import Path
    from ae_engine.sheetmetal_drawing import LinePrimitive
    from phase6_project_file import PROJECT_SCHEMA, write_project

    fixture = Path(__file__).parent / "fixtures/issue3414_saved_box_body_piece_marking_donor.p6fold"
    source = deepcopy(read_project(fixture)["snapshot"])
    real = _resize(_real_source(), 1)
    for field in ("receiving_layout", "active_mode", "multi_door_enabled", "door_layout_scope",
                  "door_layout_columns", "inner_doors", "door_fold_l", "door_fold_r", "door_fold_t",
                  "door_fold_b", "door_handle_edges", "door_nameplate_center_datum_top",
                  "nfb_config_submitted", "nfb_config", "_receiving_runtime_selection"):
        source[field] = deepcopy(real[field])
    for row in (source, source["workspace"]):
        if "base_plate" not in row["existing_parts"]:
            row["existing_parts"].append("base_plate")
    owner, = _ids(source)
    base = api.open_physical_sheet_marking("base_plate", snapshot=source, selection=(0, 0), expected_owner=owner)
    guide = next(p for p in base.context.render_data.scene.primitives if isinstance(p, LinePrimitive) and p.layer=="BEND")
    center = Vec2((guide.p1.x+guide.p2.x)/2+15, (guide.p1.y+guide.p2.y)/2)
    original_bottom = api.create_physical_sheet_mark(base, (), tool="line", midpoint=center, length=8., angle_deg=90)
    store = api.SCOPED_BASE_PLATE_MARKS
    source[store] = api.commit_physical_sheet_marking(base, base, (original_bottom,)).scoped_store
    path = write_project(tmp_path/"same.p6fold", {"schema":PROJECT_SCHEMA, "snapshot":source})
    saved = read_project(path)["snapshot"]
    return path, saved, owner, original_bottom, center


def test_same_project_ordinary_single_bay_body_donor_to_selected_bottom(tmp_path):
    """The existing sole-Bay root piece is not a per-Bay alias or external donor."""
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    path, saved, owner, original_bottom, center = _same_project_ordinary_single_bay_body_fixture(tmp_path)
    store = api.SCOPED_BASE_PLATE_MARKS
    digest = sha256(path.read_bytes()).hexdigest()
    live = {**saved, "box_body_structure":saved["workspace"]["box_body_structure"]}
    key = "box_body:back"
    stock = api.resolve_saved_ordinary_copy_geometry(live, key)
    draft, receipt = api.open_box_body_piece_marking_modal_source(live, stock, key)
    original, = draft.saved_marks
    assert receipt.output_capability=="verified_normal" and receipt.owner_id != owner
    opened = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0,0), expected_owner=owner)
    src = dict(source_project_path=path,source_project_sha256=digest,source_snapshot=saved)
    target = dict(target_project_path=path,target_project_sha256=digest,target_snapshot=saved,
                  target_live_snapshot=live,opened_target=opened)
    rows = api.list_same_project_receipted_marking_copy_candidates(source=src,target=target)
    assert {r[3] for r in rows} >= {"box_body:left_side", key}
    row, = [r for r in rows if r[0]==receipt.owner_id and r[3]==key]
    assert row[:4]==(receipt.owner_id,0,0,key) and row[5]=="line"
    ports = dict(source=src,target=target,source_owner_id=row[0],source_receipted_part_key=key,
                 source_group_id=row[4],same_project_receipted=True)
    selected,current=api.verify_external_box_piece_scoped_copy(**ports)
    assert selected==original and current.owner_id==owner
    with pytest.raises(ValueError,match="SAME_PHYSICAL_PROJECT"):
        api.verify_external_box_piece_scoped_copy(**{**ports,"same_project_receipted":False})
    for bad in ({"source_owner_id":owner},{"source_receipted_part_key":"box_body:left_side"},
                {"source_group_id":"wrong"},{"source":{**src,"source_project_sha256":"0"*64}}):
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports,**bad})
    expanded = _resize(deepcopy(live), 2)
    with pytest.raises(ValueError):
        api.verify_external_box_piece_scoped_copy(**{**ports,"target":{**target,"target_live_snapshot":expanded}})
    for change in ("deleted","modified","sha"):
        altered=deepcopy(live)
        rows=altered[api.ROOT_MARKING_STORE_KEY]["records"]
        if change=="deleted":
            rows.pop(receipt.owner_id)
        elif change=="modified":
            p=receipt.context.render_data.material.representative_point()
            rows[receipt.owner_id]["features"]=[receipt.create((),midpoint=Vec2(p.x,p.y),length=7,angle_deg=37)]
        else:
            rows[receipt.owner_id]["source_sha256"]="0"*64
        stale={**target,"target_live_snapshot":altered}
        assert not any(r[0]==receipt.owner_id for r in api.list_same_project_receipted_marking_copy_candidates(source=src,target=stale))
        with pytest.raises(ValueError):
            api.verify_external_box_piece_scoped_copy(**{**ports,"target":stale})
    provider,_=_provider(saved)
    before=api.export_current_receiving_multibay_dxf(saved,flags={"base_plate":True},
        output_dir=tmp_path/"before",physical_bay_geometry_provider=provider,pre_commit_guard=lambda:None)
    def fp(p):
        p=Path(p)
        return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
    protected={p:fp(p) for p in (path,*before.values())}
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_external_box_piece_scoped_copy(**ports,target_features=opened.saved_marks,target_position=Vec2(-100000,-100000))
    pos=Vec2(center.x+20,center.y)
    clone=api.place_external_box_piece_scoped_copy(**ports,target_features=opened.saved_marks,target_position=pos)
    final=read_project(write_project(tmp_path/"after.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":
        {**live,store:api.commit_physical_sheet_marking(current,opened,(*opened.saved_marks,clone)).scoped_store}}))["snapshot"]
    assert final[api.ROOT_MARKING_STORE_KEY]==saved[api.ROOT_MARKING_STORE_KEY]
    reloaded=api.open_physical_sheet_marking("base_plate",snapshot=final,selection=(0,0),expected_owner=owner)
    assert reloaded.saved_marks==(original_bottom,clone)
    provider,_=_provider(final)
    after=api.export_current_receiving_multibay_dxf(final,flags={"base_plate":True},
        output_dir=tmp_path/"after",physical_bay_geometry_provider=provider,pre_commit_guard=lambda:None)
    assert set(before)==set(after) and len(after)==1
    for k in before:
        for p in (before[k],after[k]):
            d=ezdxf.readfile(p);audit=d.audit();assert d.units==4 and not audit.errors and not audit.fixes
        assert _raw(before[k],{"CUTTING","BEND","BLIND_HOLE"})==_raw(after[k],{"CUTTING","BEND","BLIND_HOLE"})
        old,new=_raw(before[k],{"MARKING"}),_raw(after[k],{"MARKING"})
        assert new[:len(old)]==old and len(new)==len(old)+1
    assert all(fp(p)==value for p,value in protected.items())


def _saved_vault_two_version_copy_target(tmp_path, target_key="door"):
    """Two real, independently stored version owners of the same physical door."""
    from pathlib import Path
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ae_engine.receiving_quantity_versions import QuantityModel, normalize_quantity_snapshot
    snapshot = read_project(Path(__file__).parent / "fixtures/vault_overlay_w400_t2_fw25.p6fold")["snapshot"]
    model = QuantityModel.from_payload(snapshot["quantity"])
    first = model.selected_version_id
    model.set_piece_count(2)
    model.add_version()
    second = model.selected_version_id
    model.set_piece_count(3)
    model.select(first)
    if target_key == "head":
        from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
        model.replace_selected_features({"head": (CircleFeature(
            6., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(100., 100.),
        ),)})
    snapshot = normalize_quantity_snapshot({**snapshot, "quantity": model.snapshot()})
    workspace = Phase6DesignerWorkspace.from_snapshot(snapshot)
    geometry = api.resolve_saved_ordinary_copy_geometry(snapshot, target_key)
    opening = api.open_quantity_physical_marking(snapshot, geometry, target_key)
    center = opening.stock.context.render_data.material.representative_point()
    mark = api.create_physical_sheet_mark(
        opening.stock, (), tool="line", midpoint=Vec2(center.x, center.y),
        length=7., angle_deg=0.,
    )
    assert workspace.commit_quantity_owner_marking(
        snapshot, opening, (mark,), version_id=first, geometry=geometry,
    )
    workspace.quantity_model.select(second)
    state = workspace.snapshot()
    snapshot = normalize_quantity_snapshot({**snapshot, **state, "workspace": state})
    path = _raw_write(tmp_path / "version-target.p6fold", snapshot)
    saved = read_project(path)["snapshot"]
    assert api.read_quantity_physical_marking(saved, target_key, version_id=first)["features"] == (mark,)
    assert api.read_quantity_physical_marking(saved, target_key, version_id=second) is None
    return path, saved, first, second, mark


@pytest.mark.parametrize("target_key", ("door", "head"))
def test_saved_scoped_donors_copy_to_explicit_vault_quantity_version(tmp_path, target_key):
    from copy import deepcopy
    from hashlib import sha256
    from dataclasses import replace
    from pathlib import Path
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ae_engine.receiving_quantity_versions import QuantityModel, normalize_quantity_snapshot

    donor_path, donor_saved, donor, mark = _saved_scoped_body_donor_fixture(
        tmp_path, "line", "box_body:left_side",
    )
    path, saved, first, second, first_mark = _saved_vault_two_version_copy_target(tmp_path, target_key)
    def fp(p):
        p = Path(p)
        return sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns
    protected = {p: fp(p) for p in (path, donor_path)}
    live = deepcopy(saved)
    g = api.resolve_saved_ordinary_copy_geometry(live, target_key)
    opening = api.open_quantity_physical_marking(live, g, target_key)
    assert opening.stock.output_capability == "verified_normal"
    assert opening.owner.version_id == second
    target = dict(target_snapshot=saved, target_project_path=path,
                  target_project_sha256=fp(path)[0], target_part_key=target_key,
                  target_version_id=second, target_live_snapshot=live,
                  target_live_geometry=g, target_opened_receipt=opening.stock,
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    source = dict(source_snapshot=donor_saved, source_project_path=donor_path,
                  source_project_sha256=fp(donor_path)[0], source_part_key=donor.part_key,
                  source_scoped_owner_id=donor.owner_id,
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    rows = api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=source, target=target)
    row, = rows
    assert row[:4] == (donor.owner_id, 0, 0, donor.part_key)
    assert api.supports_saved_scoped_donor_to_ordinary_target(live, opening.stock, target_key, version_id=second)
    ports = dict(source_group_id=row[4], source=source, target=target)
    assert api.verify_saved_endcap_marking_copy(**ports)[0] == mark

    # The independent scoped base-plate donor is also selectable.
    base_source = {**source, "source_part_key": "base_plate"}
    options = api.list_saved_scoped_donor_to_ordinary_copy_candidates(source=base_source, target=target)
    assert options
    base_row = options[0]
    base_args = dict(source_group_id=base_row[3],
                     source={**base_source, "source_scoped_owner_id": base_row[0]}, target=target)
    assert api.verify_saved_endcap_marking_copy(**base_args)[1].source_sha256 == opening.stock.source_sha256

    # Identical stock SHA and root owner are NOT a version identity.
    model = QuantityModel.from_payload(saved["quantity"])
    model.select(first)
    other = normalize_quantity_snapshot({**deepcopy(saved), "quantity": model.snapshot()})
    other_geometry = api.resolve_saved_ordinary_copy_geometry(other, target_key)
    other_open = api.open_quantity_physical_marking(other, other_geometry, target_key)
    assert other_open.stock.owner_id == opening.stock.owner_id
    assert (other_open.stock.source_sha256 == opening.stock.source_sha256) == (target_key == "door")
    other_target = {**target, "target_version_id": first, "target_live_snapshot": other,
                    "target_live_geometry": other_geometry, "target_opened_receipt": other_open.stock}
    other_row, = api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(
        source=source, target=other_target,
    )
    assert other_row[4] != row[4]
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_saved_endcap_marking_copy(**{**ports, "target": other_target})
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_saved_endcap_marking_copy(**{**base_args, "target": other_target})
    for bad in (
        {"target_version_id": None}, {"target_version_id": "quantity-v999"},
        {"target_version_id": first}, {"target_live_snapshot": other},
        {"target_opened_receipt": replace(opening.stock, source_sha256="0" * 64)},
        {"target_project_sha256": "0" * 64},
    ):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**{**ports, "target": {**target, **bad}})
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(**ports, target_features=(), target_position=Vec2(-1e6, -1e6))
    center = opening.stock.context.render_data.material.representative_point()
    clone = api.place_saved_endcap_marking_copy(
        **ports, target_features=(), target_position=Vec2(center.x + 20., center.y),
    )
    workspace = Phase6DesignerWorkspace.from_snapshot(saved)
    assert workspace.commit_quantity_owner_marking(
        live, opening, (clone,), version_id=second, geometry=g,
    )
    state = workspace.snapshot()
    result = normalize_quantity_snapshot({**saved, **state, "workspace": state})
    final = read_project(_raw_write(tmp_path / "version-copied.p6fold", result))["snapshot"]
    assert api.read_quantity_physical_marking(final, target_key, version_id=first)["features"] == (first_mark,)
    assert api.read_quantity_physical_marking(final, target_key, version_id=second)["features"] == (clone,)
    assert live == saved
    assert all(fp(p) == value for p, value in protected.items())


@pytest.mark.parametrize('source_key', ('door', 'head'))
def test_saved_vault_quantity_version_donor_to_selected_receiving_body(tmp_path, source_key):
    """Explicit persisted version donor; never inherit the selected sibling's ink."""
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    donor_path, donor, first, second, original = _saved_vault_two_version_copy_target(tmp_path, source_key)
    target_path, saved = _saved_two_bay_scoped_body_copy_target(tmp_path)
    key = 'box_body:right_side'
    live = api.project_receiving_bay_legacy_aliases(saved, set_index=0, bay_index=1)
    scope = api.selected_receiving_body_piece_marking_scope(live, key, current_workspace=live)
    bound = _bound_body_mark_test_provider(live)(0, 1)
    opened = api.open_selected_receiving_body_piece_marking_draft(live, key, scope,
        bound_geometry=bound, current_workspace=live)
    def fp(p):
        p = Path(p)
        return sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns
    protected = {p:fp(p) for p in (target_path, donor_path)}
    external = dict(source_project_path=donor_path, source_project_sha256=fp(donor_path)[0],
                    source_snapshot=donor)
    ports = dict(project_path=target_path, project_sha256=fp(target_path)[0], saved_snapshot=saved,
        live_snapshot=live, opened_target=opened.receipt, bound_geometry=bound, current_workspace=live)
    assert api.list_saved_scoped_body_piece_copy_candidates(**ports, external_source=external) == ()
    selected = {**ports, 'external_source': {**external, 'source_version_id': first}}
    row, = api.list_saved_scoped_body_piece_copy_candidates(**selected)
    assert row[:4] == (None,None,source_key,api.resolve_workspace_physical_root_owner(donor, source_key))
    assert api.verify_saved_scoped_body_piece_copy(**selected, source_group_id=row[4])[0] == original
    for bad in (second, 'quantity-v999', None):
        altered = {**ports, 'external_source': {**external, 'source_version_id': bad}}
        with pytest.raises(ValueError):
            api.verify_saved_scoped_body_piece_copy(**altered, source_group_id=row[4])
    assert not api.list_saved_scoped_body_piece_copy_candidates(**ports,
        external_source={**external,'source_version_id':second})
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(**{**selected, 'external_source':{
            **selected['external_source'], 'source_project_sha256':'0'*64}}, source_group_id=row[4])
    other_live = api.project_receiving_bay_legacy_aliases(saved, set_index=0, bay_index=0)
    other_scope = api.selected_receiving_body_piece_marking_scope(other_live,key,current_workspace=other_live)
    other_bound = _bound_body_mark_test_provider(other_live)(0,0)
    other = api.open_selected_receiving_body_piece_marking_draft(other_live,key,other_scope,
        bound_geometry=other_bound,current_workspace=other_live)
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(**{**selected, 'live_snapshot':other_live,
            'current_workspace':other_live, 'bound_geometry':other_bound, 'opened_target':other.receipt},
            source_group_id=row[4])
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_scoped_body_piece_copy(**selected, source_group_id=row[4],
            target_features=(), target_position=Vec2(-1e6,-1e6))
    pos = opened.receipt.context.render_data.material.representative_point()
    clone = api.place_saved_scoped_body_piece_copy(**selected, source_group_id=row[4],
        target_features=(), target_position=Vec2(pos.x,pos.y))
    prior = api.export_current_receiving_multibay_dxf(saved, physical_bay_geometry_provider=_bound_body_mark_test_provider(saved),
        require_bay_identity=True, flags={'box_body':True}, output_dir=tmp_path/'prior',pre_commit_guard=lambda:None)
    result = api.prepare_receiving_body_piece_marking_commit(live, opened, (clone,), set_index=0,bay_index=1)
    final = read_project(write_project(tmp_path/'copied.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':result}))['snapshot']
    assert api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=1).saved_marks == (clone,)
    assert not api.open_receiving_body_piece_marking_draft(final,key,set_index=0,bay_index=0).saved_marks
    out = api.export_current_receiving_multibay_dxf(final, physical_bay_geometry_provider=_bound_body_mark_test_provider(final),
        require_bay_identity=True, flags={'box_body':True}, output_dir=tmp_path/'after',pre_commit_guard=lambda:None)
    assert set(prior)==set(out) and len(out)==12
    for part,f in out.items():
        old,doc=ezdxf.readfile(prior[part]),ezdxf.readfile(f)
        assert old.units==doc.units==4 and not old.audit().errors and not doc.audit().errors
        layers={e.dxf.layer for e in doc.modelspace()}|{e.dxf.layer for e in old.modelspace()}
        assert _raw(f,layers-{'MARKING'})==_raw(prior[part],layers-{'MARKING'})
        before,after=_raw(prior[part],{'MARKING'}),_raw(f,{'MARKING'})
        assert after[:len(before)]==before
        assert len(after)==len(before)+(1 if 'bay_2' in part and part.endswith('box_body_right_side') else 0)
    assert all(fp(p)==v for p,v in protected.items())
    assert api.read_quantity_physical_marking(donor,source_key,version_id=first)['features']==(original,)
    assert api.read_quantity_physical_marking(donor,source_key,version_id=second) is None
    # A second valid, independently committed version with the same ink must
    # not validate a token chosen from the first version of those same bytes.
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ae_engine.receiving_quantity_versions import normalize_quantity_snapshot
    geometry=api.resolve_saved_ordinary_copy_geometry(donor,source_key)
    opening=api.open_quantity_physical_marking(donor,geometry,source_key)
    assert opening.owner.version_id==second
    workspace=Phase6DesignerWorkspace.from_snapshot(donor)
    assert workspace.commit_quantity_owner_marking(donor,opening,(original,),version_id=second,geometry=geometry)
    projected=workspace.snapshot()
    both=normalize_quantity_snapshot({**donor,**projected,'workspace':projected})
    both_path=_raw_write(tmp_path/'both-versions.p6fold',both)
    both=read_project(both_path)['snapshot']
    assert api.read_quantity_physical_marking(both,source_key,version_id=first)['features']==(original,)
    assert api.read_quantity_physical_marking(both,source_key,version_id=second)['features']==(original,)
    bound_source=dict(source_project_path=both_path,source_project_sha256=fp(both_path)[0],source_snapshot=both)
    first_ports={**ports,'external_source':{**bound_source,'source_version_id':first}}
    second_ports={**ports,'external_source':{**bound_source,'source_version_id':second}}
    a,=api.list_saved_scoped_body_piece_copy_candidates(**first_ports)
    b,=api.list_saved_scoped_body_piece_copy_candidates(**second_ports)
    assert a[:4]==b[:4] and a[5:]==b[5:] and a[4]!=b[4]
    assert api.verify_saved_scoped_body_piece_copy(**first_ports,source_group_id=a[4])[0]==original
    assert api.verify_saved_scoped_body_piece_copy(**second_ports,source_group_id=b[4])[0]==original
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(**second_ports,source_group_id=a[4])
    with pytest.raises(ValueError):
        api.verify_saved_scoped_body_piece_copy(**first_ports,source_group_id=b[4])


def test_saved_vault_quantity_version_donor_to_selected_receiving_base_plate(tmp_path):
    from hashlib import sha256
    from pathlib import Path
    from tests.test_issue3414_scoped_marking_proto import _real_source, _ids, _assert_two_distinct_marks
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_box_body_piece_marking_export import _raw
    from ae_engine.sheetmetal_drawing import LinePrimitive
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ae_engine.receiving_quantity_versions import normalize_quantity_snapshot

    path, donor, first, second, original = _saved_vault_two_version_copy_target(tmp_path, 'head')
    target_path = _raw_write(tmp_path/'receiving-bottom.p6fold', _real_source())
    saved = read_project(target_path)['snapshot']
    a,b = _ids(saved)
    opened = api.open_physical_sheet_marking('base_plate', snapshot=saved, selection=(0,1),expected_owner=b)
    def fp(p):
        p=Path(p);return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
    protected={p:fp(p) for p in (path,target_path)}
    source=dict(source_snapshot=donor,source_project_path=path,source_project_sha256=fp(path)[0])
    target=dict(target_project_path=target_path,target_project_sha256=fp(target_path)[0],
                target_snapshot=saved,target_live_snapshot=saved,opened_target=opened)
    assert api.list_external_box_piece_scoped_copy_candidates(source=source,target=target)==()
    row,=api.list_external_box_piece_scoped_copy_candidates(source=source,target=target,source_version_id=first)
    assert row[0]=='head' and row[2]=='line'
    assert api.list_external_box_piece_scoped_copy_candidates(source=source,target=target,source_version_id=second)==()
    ports=dict(source=source,target=target,source_part_key='head',source_group_id=row[1],source_version_id=first)
    mark,current=api.verify_external_box_piece_scoped_copy(**ports)
    assert mark==original and current.owner_id==b
    for bad in ({'source_version_id':second},{'source_version_id':None},{'source_version_id':'quantity-v999'},
                {'source_part_key':'door'},{'source_part_key':None,'source_owner_id':a},
                {'source':{**source,'source_project_sha256':'0'*64}}):
        with pytest.raises(ValueError):api.verify_external_box_piece_scoped_copy(**{**ports,**bad})
    sibling=api.open_physical_sheet_marking('base_plate',snapshot=saved,selection=(0,0),expected_owner=a)
    with pytest.raises(ValueError):api.verify_external_box_piece_scoped_copy(**{**ports,'target':{**target,'opened_target':sibling}})
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_external_box_piece_scoped_copy(**ports,target_features=(),target_position=Vec2(-1e6,-1e6))
    guide=next(p for p in current.context.render_data.scene.primitives if isinstance(p,LinePrimitive) and p.layer=='BEND')
    pos=Vec2((guide.p1.x+guide.p2.x)/2+35,(guide.p1.y+guide.p2.y)/2)
    clone=api.place_external_box_piece_scoped_copy(**ports,target_features=(),target_position=pos)
    provider,_=_provider(saved)
    prior=api.export_current_receiving_multibay_dxf(saved,physical_bay_geometry_provider=provider,flags={'base_plate':True},
        output_dir=tmp_path/'prior',pre_commit_guard=lambda:None)
    store=api.SCOPED_BASE_PLATE_MARKS
    committed=api.commit_physical_sheet_marking(current,opened,(clone,)).scoped_store
    final=read_project(_raw_write(tmp_path/'copied.p6fold',{**saved,store:committed}))['snapshot']
    assert a not in final[store] and final[store][b]['features']==[clone]
    provider,_=_provider(final)
    out=api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=provider,flags={'base_plate':True},
        output_dir=tmp_path/'after',pre_commit_guard=lambda:None)
    _assert_two_distinct_marks(out,((),(clone,)))
    assert set(prior)==set(out) and len(out)==2
    for key,file in out.items():
        old,doc=ezdxf.readfile(prior[key]),ezdxf.readfile(file)
        assert old.units==doc.units==4 and not old.audit().errors and not doc.audit().errors
        layers={e.dxf.layer for e in old.modelspace()}|{e.dxf.layer for e in doc.modelspace()}
        assert _raw(file,layers-{'MARKING'})==_raw(prior[key],layers-{'MARKING'})
    assert all(fp(p)==v for p,v in protected.items())
    # Both versions may hold the identical persisted line on the same root.
    geometry=api.resolve_saved_ordinary_copy_geometry(donor,'head')
    current_donor=api.open_quantity_physical_marking(donor,geometry,'head')
    ws=Phase6DesignerWorkspace.from_snapshot(donor)
    assert ws.commit_quantity_owner_marking(donor,current_donor,(original,),version_id=second,geometry=geometry)
    state=ws.snapshot();both=normalize_quantity_snapshot({**donor,**state,'workspace':state})
    both_path=_raw_write(tmp_path/'both-versions-bottom.p6fold',both); both=read_project(both_path)['snapshot']
    both_source=dict(source_snapshot=both,source_project_path=both_path,source_project_sha256=fp(both_path)[0])
    aa,=api.list_external_box_piece_scoped_copy_candidates(source=both_source,target=target,source_version_id=first)
    bb,=api.list_external_box_piece_scoped_copy_candidates(source=both_source,target=target,source_version_id=second)
    assert aa[0]==bb[0] and aa[2:]==bb[2:] and aa[1]!=bb[1]
    assert api.verify_external_box_piece_scoped_copy(**{**ports,'source':both_source,'source_group_id':aa[1]})[0]==original
    assert api.verify_external_box_piece_scoped_copy(**{**ports,'source':both_source,'source_group_id':bb[1],'source_version_id':second})[0]==original
    with pytest.raises(ValueError):
        api.verify_external_box_piece_scoped_copy(**{**ports,'source':both_source,'source_group_id':aa[1],'source_version_id':second})


@pytest.mark.parametrize("kind", ("top", "upper", "side", "divider"))
def test_saved_scoped_donors_to_existing_receiving_derived_owner(tmp_path, kind):
    """Both saved Receiving donors use the existing derived target receipt."""
    from copy import deepcopy
    from dataclasses import replace
    from hashlib import sha256
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from ae_engine.receiving_upper_inner_side_frame_owner import KEYS
    from ae_engine.receiving_upper_inner_side_frame_marking import select_saved_selected_side_frame_marking_owner
    from ae_engine.receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    from ae_engine.receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY, resolve_saved_upper_top_frame_stock
    from tests.test_issue3414_saved_c_divider_source import KEY
    from tests.test_issue3414_saved_c_divider_marking import _raw
    import ezdxf

    p, saved, donor, mark = _saved_scoped_body_donor_fixture(tmp_path, "line", "box_body:left_side")
    key = {"divider": KEY, "upper": UPPER_PANEL_KEY, "side": KEYS["left"], "top": TOP_FRAME_KEY}[kind]
    q = tmp_path / "target.p6fold"
    q.write_bytes((Path(__file__).parent / "fixtures/issue3414_r5_single_bay_top_frame.p6fold").read_bytes())
    target_saved = read_project(q)["snapshot"]
    def resolve(snapshot):
        if kind == "upper":
            _, g = api.resolve_saved_receiving_upper_panel_source(snapshot, key)
        elif kind == "top":
            owner = api.open_receiving_upper_top_frame_owner_receipt(snapshot, key, set_index=0, bay_index=0)
            g = api.selected_normal_marking_inventory(key, resolve_saved_upper_top_frame_stock(snapshot, key, expected_owner=owner))
        elif kind == "side":
            owner = select_saved_selected_side_frame_marking_owner(snapshot, part_key=key)
            g = api.selected_normal_marking_inventory(key, api.resolve_saved_upper_side_frame_stock(snapshot, key, expected_owner=owner))
            return g, api.open_selected_side_frame_marking_draft(snapshot, owner)[0]
        else:
            _, g = api.resolve_saved_receiving_c_divider_source(snapshot, key)
        return g, api.open_selected_ordinary_marking_modal_source(snapshot, g, key)

    def fp(path):
        path = Path(path)
        return sha256(path.read_bytes()).hexdigest(),path.stat().st_mtime_ns
    live = deepcopy(target_saved)
    g, opened = resolve(live)
    assert opened.output_capability == "verified_normal" and opened.marking_only and opened.owner_id
    target = dict(target_snapshot=target_saved, target_project_path=q, target_project_sha256=fp(q)[0],
                  target_part_key=key, target_live_snapshot=live, target_live_geometry=g,
                  target_opened_receipt=opened, resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    source = dict(source_snapshot=saved, source_project_path=p, source_project_sha256=fp(p)[0],
                  source_part_key=donor.part_key, source_scoped_owner_id=donor.owner_id,
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    before = api.save_selected_resolved_manufacturing_dxf(target_saved,g,{"door":True,"box_body":True},tmp_path/"before")[key]
    protected = {path:fp(path) for path in (p,q,before)}
    rows = api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=source,target=target)
    row, = rows
    assert row[:4] == (donor.owner_id,0,0,donor.part_key)
    ports = dict(source_group_id=row[4],source=source,target=target)
    assert api.verify_saved_endcap_marking_copy(**ports)[0] == mark
    base_source = {**source,"source_part_key":"base_plate"}
    base_row, = api.list_saved_scoped_donor_to_ordinary_copy_candidates(source=base_source,target=target)
    base_ports = dict(source_group_id=base_row[3],source={**base_source,"source_scoped_owner_id":base_row[0]},target=target)
    assert api.verify_saved_endcap_marking_copy(**base_ports)[1].owner_id == opened.owner_id
    assert not api.list_saved_scoped_body_donor_to_vault_copy_candidates(source=source,target=target)
    assert not api.list_saved_scoped_donor_to_vault_copy_candidates(source=base_source,target=target)
    for args in (ports,base_ports):
        for changed in ({"target_opened_receipt":None},{"target_opened_receipt":replace(opened,source_sha256="0"*64)},
                        {"target_opened_receipt":replace(opened,owner_id="other-owner")},{"target_version_id":"wrong"}):
            with pytest.raises(ValueError):
                api.verify_saved_endcap_marking_copy(**{**args,"target":{**target,**changed}})
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**{**args,"source":{**args["source"],"source_project_sha256":"0"*64}})
        with pytest.raises(api.ManualCopyPlacementRejected):
            api.place_saved_endcap_marking_copy(**args,target_features=(),target_position=Vec2(-1e6,-1e6))
    if kind != "divider":
        circle_dir=tmp_path/"circle-source"
        circle_dir.mkdir()
        cp,cs,cd,cm=_saved_scoped_body_donor_fixture(circle_dir,"circle",donor.part_key)
        circle_source={**source,"source_snapshot":cs,"source_project_path":cp,"source_project_sha256":fp(cp)[0],"source_scoped_owner_id":cd.owner_id}
        assert not api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=circle_source,target=target)
        from ae_engine.operator_manual_marking_copy import _scoped_body_copy_selection_key
        binding=(str(q.resolve()),target["target_project_sha256"],key,opened.owner_id,opened.source_sha256)
        forced=_scoped_body_copy_selection_key(str(cp.resolve()),fp(cp)[0],0,0,cd.part_key,cd.owner_id,cd.source_sha256,cm,binding)
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=forced,source=circle_source,target=target)
    point=opened.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(point.x,point.y))
    if kind=="side":
        owner=select_saved_selected_side_frame_marking_owner(live,part_key=key)
        receipt,draft=api.open_selected_side_frame_marking_draft(live,owner)
        update=api.prepare_selected_side_frame_marking_commit(live,draft,receipt,(clone,),owner)
    else:
        draft=api.open_workspace_owner_marking_draft(live,opened)
        update=api.prepare_workspace_owner_marking_commit(live,draft,opened,(clone,))
    marked={**live,api.ROOT_MARKING_STORE_KEY:apply_workspace_owner_marking_commit(live,update,opened)}
    final=read_project(write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":marked}))["snapshot"]
    fg,fr=resolve(final)
    actual=tmp_path/"copied.dxf"
    api.save_confirmed_workspace_owner_marking_dxf(key,actual,read_current=lambda:(final,fg))
    old,new=ezdxf.readfile(before),ezdxf.readfile(actual)
    assert old.units==new.units==4 and not old.audit().errors and not new.audit().errors
    layers={e.dxf.layer for e in old.modelspace()}|{e.dxf.layer for e in new.modelspace()}
    assert _raw(before,layers-{"MARKING"})==_raw(actual,layers-{"MARKING"})
    assert len(_raw(actual,{"MARKING"}))==len(_raw(before,{"MARKING"}))+1
    assert live==target_saved and {path:fp(path) for path in protected}==protected


def _saved_normal_two_bay_body_donor_for_side_frame(path):
    """Use real saved split stock and independent normal Bay identities."""
    from pathlib import Path
    from phase6_project_file import PROJECT_SCHEMA, write_project
    base = read_project(Path(__file__).parent / "fixtures/issue3414_r5_single_bay_top_frame.p6fold")["snapshot"]
    saved = _resize(base, 2)
    key = "box_body:left_side"
    opening = api.open_receiving_body_piece_marking_draft(saved, key, set_index=0, bay_index=0)
    point = opening.receipt.context.render_data.material.representative_point()
    mark = api.create_physical_sheet_mark(opening.receipt, (), tool="line",
        midpoint=Vec2(point.x, point.y), length=5., angle_deg=0.)
    saved = api.prepare_receiving_body_piece_marking_commit(saved, opening, (mark,), set_index=0, bay_index=0)
    path = write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": saved})
    saved = read_project(path)["snapshot"]
    donor = api.open_receiving_body_piece_marking_draft(saved, key, set_index=0, bay_index=0)
    assert donor.owner_id and donor.saved_marks == (mark,)
    return path, saved, donor, mark


def test_same_project_scoped_body_copy_to_selected_side_frame_keeps_donor_unselected(tmp_path):
    """No NFB scope changes; saved/live donor and explicit other Bay target."""
    from copy import deepcopy
    from hashlib import sha256
    from phase6_project_file import PROJECT_SCHEMA,write_project
    from ae_engine.receiving_upper_inner_side_frame_owner import KEYS
    from ae_engine.receiving_upper_inner_side_frame_marking import select_saved_selected_side_frame_marking_owner
    from dataclasses import replace

    path, saved, donor, mark = _saved_normal_two_bay_body_donor_for_side_frame(tmp_path/"same.p6fold")
    original = path.read_bytes()
    digest = sha256(original).hexdigest()
    live = api.project_receiving_bay_legacy_aliases(saved,set_index=0,bay_index=1)
    key = KEYS["left"]
    owner = select_saved_selected_side_frame_marking_owner(live, part_key=key)
    opened,draft = api.open_selected_side_frame_marking_draft(live, owner)
    stock = api.resolve_saved_upper_side_frame_stock_for_bay(live,key,expected_owner=owner,set_index=0,bay_index=1)
    geometry = api.selected_normal_marking_inventory(key,stock)
    assert donor.receipt.output_capability == opened.output_capability == "verified_normal"
    assert donor.bay_id != owner.bay_id and donor.owner_id != opened.owner_id
    source = dict(source_snapshot=saved,source_project_path=path,source_project_sha256=digest,
        source_part_key=donor.part_key,source_scoped_owner_id=donor.owner_id,
        resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    target = dict(target_snapshot=saved,target_project_path=path,target_project_sha256=digest,
        target_part_key=key,target_live_snapshot=live,target_live_geometry=geometry,
        target_opened_receipt=opened,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    row, = api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=source,target=target)
    assert row[:4] == (donor.owner_id,0,0,donor.part_key)
    ports=dict(source_group_id=row[4],source=source,target=target)
    assert api.verify_saved_endcap_marking_copy(**ports)[0] == mark
    assert not api.list_saved_scoped_body_donor_to_vault_copy_candidates(source=source,target=target)
    # Retain the current target but actually remove the source stroke in the
    # live workspace. A saved file alone cannot authorize a same-file copy.
    live_donor=api.open_receiving_body_piece_marking_draft(live,donor.part_key,set_index=0,bay_index=0)
    drift=api.prepare_receiving_body_piece_marking_commit(live,live_donor,(),set_index=0,bay_index=0)
    changed={**target,"target_live_snapshot":drift}
    assert not api.list_saved_scoped_body_donor_to_ordinary_copy_candidates(source=source,target=changed)
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(**{**ports,"target":changed})
    for change in ({"target_live_snapshot":api.project_receiving_bay_legacy_aliases(saved,set_index=0,bay_index=0)},
                   {"target_opened_receipt":replace(opened,owner_id="wrong")},
                   {"target_opened_receipt":replace(opened,source_sha256="0"*64)}):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**{**ports,"target":{**target,**change}})
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(**{**ports,"source":{**source,"source_project_sha256":"0"*64}})
    point=opened.context.render_data.material.representative_point()
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(-1e6,-1e6))
    clone=api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(point.x,point.y))
    update=api.prepare_selected_side_frame_marking_commit(live,draft,opened,(clone,),owner)
    changed={**live,api.ROOT_MARKING_STORE_KEY:api.apply_selected_side_frame_marking_commit(live,update,opened,owner)}
    final=read_project(write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":changed}))["snapshot"]
    assert api.read_workspace_marking_owner_record(final,owner.owner_id)["features"]==(clone,)
    assert api.read_workspace_marking_owner_record(final,donor.owner_id)==api.read_workspace_marking_owner_record(saved,donor.owner_id)
    w=api.plan_selected_side_frame_marking_export(final,{"door":True})
    assert w.owner==owner and w.features==(clone,)
    with pytest.raises(ValueError,match="SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED"):
        api.plan_selected_side_frame_marking_export(final,{"door":True,"box_body":True})
    # Unknown owner is not a known unselected body piece. Preserve the old refusal.
    bad=deepcopy(final)
    bad[api.ROOT_MARKING_STORE_KEY]["records"]["root-owner:"+"f"*32]=deepcopy(
        bad[api.ROOT_MARKING_STORE_KEY]["records"][donor.owner_id])
    with pytest.raises(ValueError,match="SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED"):
        api.plan_selected_side_frame_marking_export(bad,{"door":True})
    assert path.read_bytes()==original


def test_saved_ordinary_identical_ink_is_bound_to_explicit_source_version(tmp_path):
    """Identical, independently persisted ink never authorizes another version."""
    from hashlib import sha256
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ae_engine.receiving_quantity_versions import normalize_quantity_snapshot

    _, snapshot, first, second, mark = _saved_vault_two_version_copy_target(tmp_path, "door")
    geometry = api.resolve_saved_ordinary_copy_geometry(snapshot, "door")
    opening = api.open_quantity_physical_marking(snapshot, geometry, "door")
    assert opening.owner.version_id == second
    workspace = Phase6DesignerWorkspace.from_snapshot(snapshot)
    assert workspace.commit_quantity_owner_marking(
        snapshot, opening, (mark,), version_id=second, geometry=geometry,
    )
    state = workspace.snapshot()
    both = normalize_quantity_snapshot({**snapshot, **state, "workspace": state})
    path = _raw_write(tmp_path / "two-version-identical-ink.p6fold", both)
    both = read_project(path)["snapshot"]
    original = path.read_bytes()
    digest = sha256(original).hexdigest()
    for version in (first, second):
        assert api.read_quantity_physical_marking(both, "door", version_id=version)["features"] == (mark,)
    source = dict(source_snapshot=both, source_project_path=path,
                  source_project_sha256=digest, source_part_key="door",
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    a, = api.list_saved_endcap_marking_copy_candidates({**source, "source_version_id": first})
    b, = api.list_saved_endcap_marking_copy_candidates({**source, "source_version_id": second})
    assert a[1:] == b[1:] and a[0] != b[0]

    target_geometry = api.resolve_saved_ordinary_copy_geometry(both, "head")
    target_opening = api.open_quantity_physical_marking(both, target_geometry, "head")
    assert target_opening.owner.version_id == second
    target = dict(target_snapshot=both, target_project_path=path,
                  target_project_sha256=digest, target_part_key="head",
                  target_version_id=second, target_live_snapshot=both,
                  target_live_geometry=target_geometry, target_opened_receipt=target_opening.stock,
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    for version, valid, stale in ((first, a[0], b[0]), (second, b[0], a[0])):
        ports = dict(source={**source, "source_version_id": version}, target=target)
        selected, receipt = api.verify_saved_endcap_marking_copy(**ports, source_group_id=valid)
        assert selected == mark and receipt.owner_id == target_opening.stock.owner_id
        with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP"):
            api.verify_saved_endcap_marking_copy(**ports, source_group_id=stale)
        point = receipt.context.render_data.material.representative_point()
        with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP"):
            api.place_saved_endcap_marking_copy(**ports, source_group_id=stale,
                target_features=(), target_position=Vec2(point.x, point.y))

    point = target_opening.stock.context.render_data.material.representative_point()
    clone = api.place_saved_endcap_marking_copy(
        source={**source, "source_version_id": first}, target=target, source_group_id=a[0],
        target_features=(), target_position=Vec2(point.x, point.y),
    )
    workspace = Phase6DesignerWorkspace.from_snapshot(both)
    assert workspace.commit_quantity_owner_marking(
        both, target_opening, (clone,), version_id=second, geometry=target_geometry,
    )
    state = workspace.snapshot()
    final = normalize_quantity_snapshot({**both, **state, "workspace": state})
    final = read_project(_raw_write(tmp_path / "copied.p6fold", final))["snapshot"]
    for version in (first, second):
        assert api.read_quantity_physical_marking(final, "door", version_id=version)["features"] == (mark,)
    assert api.read_quantity_physical_marking(final, "head", version_id=first) is None
    assert api.read_quantity_physical_marking(final, "head", version_id=second)["features"] == (clone,)
    assert path.read_bytes() == original


def test_saved_vault_quantity_version_to_verified_receiving_top_frame(tmp_path):
    """A verified saved explicit Vault quantity source uses the same existing derived owner."""
    from copy import deepcopy
    from dataclasses import replace
    from hashlib import sha256
    from pathlib import Path
    import ezdxf
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from ae_engine.receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY, resolve_saved_upper_top_frame_stock
    from phase6_project_file import PROJECT_SCHEMA, write_project
    from tests.test_issue3414_saved_c_divider_marking import _raw

    p, saved, first, second, mark = _saved_vault_two_version_copy_target(tmp_path, "door")
    q = tmp_path / "receiving-target.p6fold"
    q.write_bytes((Path(__file__).parent / "fixtures/issue3414_r5_single_bay_top_frame.p6fold").read_bytes())
    target_saved = read_project(q)["snapshot"]
    def fp(path):
        path = Path(path)
        return sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns
    def resolve(snapshot):
        owner = api.open_receiving_upper_top_frame_owner_receipt(snapshot, TOP_FRAME_KEY, set_index=0, bay_index=0)
        g = api.selected_normal_marking_inventory(TOP_FRAME_KEY, resolve_saved_upper_top_frame_stock(snapshot, TOP_FRAME_KEY, expected_owner=owner))
        return g, api.open_selected_ordinary_marking_modal_source(snapshot, g, TOP_FRAME_KEY)
    live = deepcopy(target_saved)
    g, opened = resolve(live)
    assert opened.output_capability == "verified_normal" and opened.marking_only and opened.owner_id
    source = dict(source_snapshot=saved, source_project_path=p, source_project_sha256=fp(p)[0],
                  source_part_key="door", source_version_id=first, resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    target = dict(target_snapshot=target_saved, target_project_path=q, target_project_sha256=fp(q)[0],
                  target_part_key=TOP_FRAME_KEY, target_live_snapshot=live, target_live_geometry=g,
                  target_opened_receipt=opened, resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    row, = api.list_saved_endcap_marking_copy_candidates(source)
    ports = dict(source=source, target=target, source_group_id=row[0])
    selected, receipt = api.verify_saved_endcap_marking_copy(**ports)
    assert selected == mark and receipt.owner_id == opened.owner_id
    before = api.save_selected_resolved_manufacturing_dxf(target_saved,g,{"door":True},tmp_path/"before")[TOP_FRAME_KEY]
    protected = {path:fp(path) for path in (p,q,before)}
    for changes in ({"source_version_id":second}, {"source_version_id":"missing"},
                    {"source_version_id":None}, {"source_project_sha256":"0"*64}):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**{**ports, "source":{**source,**changes}})
    for changes in ({"target_opened_receipt":None}, {"target_opened_receipt":replace(opened,owner_id="wrong")},
                    {"target_opened_receipt":replace(opened,source_sha256="0"*64)}, {"target_version_id":first}):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**{**ports,"target":{**target,**changes}})
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(-1e6,-1e6))
    point=opened.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(point.x,point.y))
    draft=api.open_workspace_owner_marking_draft(live,opened)
    update=api.prepare_workspace_owner_marking_commit(live,draft,opened,(clone,))
    marked={**live,api.ROOT_MARKING_STORE_KEY:apply_workspace_owner_marking_commit(live,update,opened)}
    final=read_project(write_project(tmp_path/"copied.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":marked}))["snapshot"]
    fg,fr=resolve(final)
    assert fr.owner_id==opened.owner_id
    assert api.read_workspace_marking_owner_record(final,opened.owner_id)["features"]==(clone,)
    actual=tmp_path/"copied.dxf"
    api.save_confirmed_workspace_owner_marking_dxf(TOP_FRAME_KEY,actual,read_current=lambda:(final,fg))
    old,new=ezdxf.readfile(before),ezdxf.readfile(actual)
    assert old.units==new.units==4 and not old.audit().errors and not new.audit().errors
    layers={e.dxf.layer for e in old.modelspace()}|{e.dxf.layer for e in new.modelspace()}
    assert _raw(before,layers-{"MARKING"})==_raw(actual,layers-{"MARKING"})
    assert len(_raw(actual,{"MARKING"}))==len(_raw(before,{"MARKING"}))+1
    assert live==target_saved and {path:fp(path) for path in protected}==protected
