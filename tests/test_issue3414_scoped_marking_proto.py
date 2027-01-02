"""Scratch native fixture: Owner-scoped straight marks, not scoped manufacturing."""
from copy import deepcopy

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_drawing import LinePrimitive
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from ae_engine.sheetmetal_geometry import Vec2
from tests.test_issue1502_current_csv_multi_bay_once import _multi

OWNER = "base_plate_owner_id"


def _resize(source, count):
    layout, _ = api.resize_receiving_operator_topology_with_removed_ids(
        source["receiving_layout"], set_index=0, bay_count=count,
    )
    return {**source, "receiving_layout": layout}


def _real_source():
    source = _multi()
    original_bays = source["receiving_layout"]["sets"][0]["bays"]
    source.update(active_mode="set_bay", existing_parts=["box_body", "base_plate"])
    source["receiving_layout"] = api.operator_new_receiving_layout(
        width=source["w"], height=source["h"], depth=source["d"], new_physical_board=True,
    )
    result = _resize(source, 2)
    for src, dst in zip(original_bays, result["receiving_layout"]["sets"][0]["bays"]):
        dst.update(nfb_config_submitted=True, nfb_config=deepcopy(src["nfb_config"]))
    return result


def _ids(source):
    return [b[OWNER] for b in source["receiving_layout"]["sets"][0]["bays"]]


def _raw_write(path, source):
    return write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": source})


def _state(editor):
    callback = editor._manual_marking_place
    return dict(zip(callback.__code__.co_freevars, (cell.cell_contents for cell in callback.__closure__)))["s"]


def _draw(editor, dx):
    state = _state(editor)
    bend = next(p for p in state.manual_marking_draft.context.render_data.scene.primitives
                if isinstance(p, LinePrimitive) and p.layer == "BEND")
    x = (bend.p1.x + bend.p2.x) / 2 + dx
    y = (bend.p1.y + bend.p2.y) / 2
    tx = state.canvas_view.transform.world_to_canvas
    px, py = tx(Vec2(x, y))
    state.manual_mark_length.set("12")
    state.manual_mark_angle.set("90")
    state.manual_mark_draw_button.invoke()
    state.canvas.event_generate("<ButtonPress-1>", x=round(px), y=round(py))
    state.canvas.event_generate("<ButtonRelease-1>", x=round(px), y=round(py))
    editor.update()
    return tuple(state.live_context.feature_list)


def test_actual_left_boards_distinct_native_marks_save_reopen_and_stale_refusal(tmp_path, monkeypatch, caplog):
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import gui
    import fold_designer_bridge as bridge
    from tests.test_issue3413_primary_group_real_tk import _actual_editor_confirm

    source = _real_source()
    a, b = _ids(source)
    original = _raw_write(tmp_path / "original.p6fold", source)
    saved = tmp_path / "saved.p6fold"
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = gui.Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        menu = app.project_file_menu
        errors = []
        monkeypatch.setattr(messagebox, "showerror", lambda title, message, **kw: errors.append(message))
        monkeypatch.setattr(messagebox, "showwarning", lambda title, message, **kw: errors.append(message))
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(original))
        menu.invoke(0)
        root.update()
        assert host.project_controller.project_path == str(original), errors
        def native_button(parent, text):
            matches = []
            def visit(widget):
                for child in widget.winfo_children():
                    if child.winfo_class() in ("TButton", "Button") and child.cget("text") == text:
                        matches.append(child)
                    visit(child)
            visit(parent)
            assert len(matches) == 1, (text, matches)
            return matches[0]

        def open_multi():
            win = bridge._phase6_open_receiving_multi_settings(app)
            root.update()
            apply = native_button(win._receiving_multi_rows_host, "套用")
            apply.invoke()
            root.update()
            return win

        def click_bay(win, index):
            canvas = win._receiving_multi_canvas
            x0, y0, x1, y1 = canvas._receiving_bay_hitboxes[index]
            canvas.event_generate("<ButtonPress-1>", x=round((x0 + x1) / 2), y=round((y0 + y1) / 2))
            canvas.event_generate("<ButtonRelease-1>", x=round((x0 + x1) / 2), y=round((y0 + y1) / 2))
            root.update()

        def open_highlighted(win, index):
            if index == 1:
                click_bay(win, 0)
                assert "disabled" in native_button(win, "底板打標").state()
                click_bay(win, 1)
            assert win._receiving_multi_applied["selected_bays"] == (index,)
            button = native_button(win, "底板打標")
            assert button.winfo_ismapped() and "disabled" not in button.state()
            button.invoke()
            root.update()
            editor = host.last_unified_hole_editor
            assert editor.winfo_exists() and f"Bay{index + 1}" in editor.title(), errors
            assert _state(editor).manual_mark_draw_button.winfo_ismapped()
            assert all(not control.winfo_ismapped() for control in editor._manual_group_controls)
            assert not hasattr(editor, "_manual_group_copy_from_saved")
            return editor

        settings = open_multi()
        marks = []
        for i, offset in ((0, -24), (1, 24)):
            editor = open_highlighted(settings, i)
            root.update()
            assert not _state(editor).live_context.feature_list
            drawn = _draw(editor, offset)
            assert len(drawn) == 1
            _actual_editor_confirm(editor)
            root.update()
            assert not editor.winfo_exists(), errors
            marks.append(drawn[0])
        assert marks[0].points != marks[1].points
        ledger = app._phase6_input_snapshot[api.SCOPED_BASE_PLATE_MARKS]
        assert {owner: row["features"] for owner, row in ledger.items()} == {a: [marks[0]], b: [marks[1]]}
        settings._receiving_multi_close()
        root.update()
        from tests.test_issue2517_baseplate_alias_snapshot_finalscene_dxf_parity import _part_spec
        actual_spec = _part_spec(api.project_receiving_bay_legacy_aliases(source, set_index=0, bay_index=0))[1]
        direct = tmp_path / "direct-base.dxf"
        with pytest.raises(ValueError, match="SCOPED_MARK_BASE_PLATE_EXPORT_NOT_RELEASED"):
            host._export_authoritative_part(actual_spec, str(direct))
        assert not direct.exists()
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(saved))
        menu.invoke(2)
        root.update()
        assert saved.is_file(), errors
        reopened = read_project(saved)["snapshot"]
        assert reopened[api.SCOPED_BASE_PLATE_MARKS] == ledger
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(saved))
        menu.invoke(0)
        root.update()
        assert host.project_controller.project_path == str(saved), errors
        from gui_modules.project.export_actions import export_selected_dxf
        actual_out = tmp_path / "full-gui-output"
        actual_out.mkdir()
        for name in ("z", "head", "tail", "door", "base_plate", "ib", "ib_door"):
            getattr(host, f"export_{name}_var").set(name == "base_plate")
        assert getattr(host, "receiving_dxf_group_mode_var", None) is None
        monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(actual_out))
        monkeypatch.setattr(messagebox, "showinfo", lambda *a, **kw: None)
        export_selected_dxf(host)
        actual_files = sorted(actual_out.glob("*.dxf"))
        assert len(actual_files) == 2, errors
        _assert_two_distinct_marks({
            f"visible_bay_{i}:base_plate": path for i, path in enumerate(actual_files, start=1)
        }, [[marks[0]], [marks[1]]])

        settings = open_multi()
        for i in (0, 1):
            editor = open_highlighted(settings, i)
            root.update()
            restored, = _state(editor).live_context.feature_list
            assert restored.source_type == marks[i].source_type
            assert [(p.x, p.y) for p in restored.points] == [
                pytest.approx((p.x, p.y), abs=1e-10) for p in marks[i].points
            ]
            if i == 0:
                _state(editor).cancel_all()
                root.update()
        ledger_before_delete = api.normalize_scoped_base_plate_mark_ledger(
            app._phase6_input_snapshot[api.SCOPED_BASE_PLATE_MARKS],
        )
        monkeypatch.setattr(messagebox, "askyesno", lambda *a, **kw: True)
        native_button(settings, "－連").invoke()
        root.update()
        native_button(settings, "＋連").invoke()
        root.update()
        new_owner = _ids(app._phase6_input_snapshot)[1]
        assert new_owner != b
        _actual_editor_confirm(editor)
        root.update()
        assert editor.winfo_exists()
        assert errors and "所選連的底板實體已變更" in errors[-1] and "重新選擇" in errors[-1]
        assert "SCOPED_MARK_EDITOR_OWNER_STALE" not in errors[-1]
        assert "SCOPED_MARK_EDITOR_OWNER_STALE" in caplog.text
        current = app._phase6_input_snapshot
        assert api.normalize_scoped_base_plate_mark_ledger(
            current[api.SCOPED_BASE_PLATE_MARKS],
        ) == ledger_before_delete
        assert api.scoped_base_plate_mark_status(current) == {a: "present", b: "orphaned"}
        status_parent = native_button(settings, "底板打標").master
        assert any("舊打標保留且無效" in child.cget("text") for child in status_parent.winfo_children())
        _state(editor).cancel_all()
        root.update()
        settings._receiving_multi_close()
        root.update()
        orphan_project = tmp_path / "orphan.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(orphan_project))
        menu.invoke(2)
        root.update()
        persisted_orphan = read_project(orphan_project)["snapshot"]
        assert api.scoped_base_plate_mark_status(persisted_orphan) == {a: "present", b: "orphaned"}
    finally:
        if root.winfo_exists():
            root.destroy()


def test_scoped_editor_uses_exact_confirmed_current_cutting_and_batch_refuses_early(tmp_path):
    from ae_engine.operator_scoped_base_plate_marks import resolve_scoped_base_plate_render
    from ae_engine.receiving_csv_multibay_manufacturing import export_current_receiving_multibay_dxf
    from tests.test_issue1502_current_csv_multi_bay_once import _provider

    original = _real_source()
    clean_provider, _ = _provider(original)
    for i in (0, 1):
        actual = next(row.render_data for row in clean_provider(0, i).parts if row.part_key == "base_plate")
        projected = resolve_scoped_base_plate_render(original, 0, i)
        assert projected.scene == actual.scene and projected.material.equals(actual.material)
    opened = api.open_scoped_base_plate_editor(original, 0, 1)
    bend = next(p for p in opened.context.render_data.scene.primitives
                if isinstance(p, LinePrimitive) and p.layer == "BEND")
    midpoint = Vec2((bend.p1.x + bend.p2.x) / 2, (bend.p1.y + bend.p2.y) / 2)
    mark = api.create_physical_manual_marking(
        "base_plate", opened.context, (), midpoint=midpoint, length=12, angle_deg=90,
    )
    candidate = {**original, api.SCOPED_BASE_PLATE_MARKS: api.commit_scoped_base_plate_marks(original, opened, [mark])}
    destination = tmp_path / "out"
    destination.mkdir()
    sentinel = destination / "previous.dxf"
    sentinel.write_bytes(b"previous")
    provider, calls = _provider(original)
    with pytest.raises(ValueError, match="SCOPED_MARK_BASE_PLATE_EXPORT_NOT_RELEASED"):
        export_current_receiving_multibay_dxf(
            candidate, physical_bay_geometry_provider=provider, flags={"base_plate": True},
            output_dir=destination, group_mode="ALL", pre_commit_guard=lambda: None,
            overwrite=True,
        )
    assert calls == [] and sentinel.read_bytes() == b"previous"
    assert tuple(destination.iterdir()) == (sentinel,)
    live = api.project_receiving_bay_legacy_aliases(candidate, set_index=0, bay_index=0)
    assert api.plan_selected_resolved_export_route(live, {"head": True})
    head_provider, head_calls = _provider(original)
    head_only = export_current_receiving_multibay_dxf(
        candidate, physical_bay_geometry_provider=head_provider, flags={"head": True},
        output_dir=tmp_path / "head", group_mode="ALL", pre_commit_guard=lambda: None,
    )
    assert head_calls == [(0, 0), (0, 1)] and len(head_only) == 2
    with pytest.raises(ValueError, match="SCOPED_MARK_BASE_PLATE_EXPORT_NOT_RELEASED"):
        api.plan_selected_resolved_export_route(candidate, {"base_plate": True})


def test_scoped_mark_hold_reaches_all_snapshot_aware_base_plate_special_writers(tmp_path):
    from ae_engine.receiving_nfb_base_partial_export import export_verified_receiving_nfb_base_plate
    from ae_engine.receiving_nfb_pair_export import (
        export_current_csv_nfb_door_base_pair, export_verified_receiving_nfb_door_base_pair,
    )
    from ae_engine.receiving_nfb_pad_pair_manufacturing import export_verified_pad_base_part_only
    from ae_engine.receiving_nfb_v5_part_only_manufacturing import export_verified_csv_v5_single_base_part_only

    source = _real_source()
    owner = _ids(source)[0]
    opened = api.open_scoped_base_plate_editor(source, 0, 0)
    bend = next(p for p in opened.context.render_data.scene.primitives
                if isinstance(p, LinePrimitive) and p.layer == "BEND")
    mark = api.create_physical_manual_marking(
        "base_plate", opened.context, (),
        midpoint=Vec2((bend.p1.x + bend.p2.x) / 2, (bend.p1.y + bend.p2.y) / 2),
        length=12, angle_deg=90,
    )
    source[api.SCOPED_BASE_PLATE_MARKS] = {owner: [mark]}
    target = tmp_path / "previous"
    target.mkdir()
    sentinel = target / "prior.dxf"
    sentinel.write_bytes(b"known")
    for write in (
        lambda: export_verified_receiving_nfb_base_plate(
            None, layout=source["receiving_layout"], current_snapshot=source,
            base_spec=None, output_directory=target,
        ),
        lambda: export_verified_receiving_nfb_door_base_pair(
            None, layout=source["receiving_layout"], current_snapshot=source,
            base_spec=None, output_directory=target,
        ),
        lambda: export_current_csv_nfb_door_base_pair(
            source, assembly_parts=None, base_spec=None, output_directory=target,
        ),
        lambda: export_verified_pad_base_part_only(
            source, None, target, version_id="v1", box_count=1, parameters=None,
            pre_commit_guard=lambda: pytest.fail("early ledger guard ran too late"),
        ),
        lambda: export_verified_csv_v5_single_base_part_only(
            source, "inner", base_spec=None, existing_base_render_data=None,
            output_directory=target, version_id="v1", quantity=1, parameters=None,
        ),
    ):
        with pytest.raises(ValueError, match="SCOPED_MARK_BASE_PLATE_EXPORT_NOT_RELEASED"):
            write()
        assert list(target.iterdir()) == [sentinel] and sentinel.read_bytes() == b"known"


def _assert_two_distinct_marks(outputs, features_by_bay):
    import ezdxf
    assert len(outputs) == len(features_by_bay) == 2
    both = []
    for i, features in enumerate(features_by_bay, start=1):
        key, path = next((k, p) for k, p in outputs.items() if f"_bay_{i}:base_plate" in k)
        assert key.endswith(":base_plate")
        doc = ezdxf.readfile(path)
        assert doc.header["$INSUNITS"] == 4
        assert doc.layers.get("MARKING").dxf.linetype == "CONTINUOUS"
        expected = []
        for feature in features:
            if api.is_manual_round_mark(feature):
                expected.append(("CIRCLE", (feature.offset.x, feature.offset.y, feature.diameter / 2)))
            else:
                expected.extend(("LWPOLYLINE", [(p.x, p.y) for p in points]) for _, points, _ in feature.layered_profiles)
        actual = []
        for entity in doc.modelspace():
            if entity.dxf.layer != "MARKING":
                continue
            if entity.dxftype() == "CIRCLE":
                actual.append(("CIRCLE", (entity.dxf.center.x, entity.dxf.center.y, entity.dxf.radius)))
            else:
                assert entity.dxftype() == "LWPOLYLINE"
                actual.append(("LWPOLYLINE", list(entity.get_points("xy"))))
        assert len(actual) == len(expected)
        for (kind, row), (wanted_kind, want) in zip(actual, expected):
            assert kind == wanted_kind
            if kind == "CIRCLE":
                assert row == pytest.approx(want, abs=1e-8)
            else:
                assert row == [pytest.approx(point, abs=1e-8) for point in want]
        both.append(actual)
    assert both[0] != both[1]


def test_scoped_export_reopens_exact_per_bay_marks_and_rolls_back_changed_source(tmp_path, monkeypatch):
    from ae_engine import manufacturing_export
    from tests.test_issue1502_current_csv_multi_bay_once import _provider

    clean = _real_source()
    pristine_provider, _ = _provider(clean)
    expected = []
    for i in (0, 1):
        editor = api.open_scoped_base_plate_editor(clean, 0, i)
        guide = next(p for p in editor.context.render_data.scene.primitives
                    if isinstance(p, LinePrimitive) and p.layer == "BEND")
        midpoint = Vec2((guide.p1.x + guide.p2.x) / 2 + i * 35, (guide.p1.y + guide.p2.y) / 2)
        feature = api.create_physical_manual_marking(
            "base_plate", editor.context, (),
            midpoint=midpoint, length=12, angle_deg=90, pattern=("solid", "dashed")[i], dash=2, gap=2,
        )
        clean[api.SCOPED_BASE_PLATE_MARKS] = api.commit_scoped_base_plate_marks(clean, editor, [feature])
        expected.append([feature])
    source = read_project(_raw_write(tmp_path / "scope.p6fold", clean))["snapshot"]
    provider, _ = _provider(source)
    destination = tmp_path / "real-flats"
    outputs = api.export_current_receiving_multibay_dxf(
        source, physical_bay_geometry_provider=provider, flags={"base_plate": True},
        output_dir=destination, pre_commit_guard=lambda: None,
    )
    _assert_two_distinct_marks(outputs, expected)
    for i, path in enumerate(outputs.values()):
        owner = next(row.render_data for row in pristine_provider(0, i).parts if row.part_key == "base_plate")
        check = api.verify_saved_part_render_data_dxf(owner, path)
        assert not check.ok and {issue.category for issue in check.issues} == {"ENTITY_COUNT_MISMATCH"}
    prior = {p.name: p.read_bytes() for p in destination.iterdir()}
    from ae_engine import dxf_serialization
    import ezdxf
    original_writer = dxf_serialization.save_scene_dxf
    def corrupt_mark(path, scene):
        result = original_writer(path, scene)
        doc = ezdxf.readfile(path)
        mark = next(entity for entity in doc.modelspace() if entity.dxf.layer == "MARKING")
        mark.translate(0.5, 0.0, 0.0)
        doc.saveas(path)
        return result
    with monkeypatch.context() as corruption:
        corruption.setattr(dxf_serialization, "save_scene_dxf", corrupt_mark)
        with pytest.raises(ValueError, match="SCOPED_MARK_DXF_POINTS_CHANGED"):
            api.export_current_receiving_multibay_dxf(
                source, physical_bay_geometry_provider=provider, flags={"base_plate": True},
                output_dir=destination, overwrite=True, pre_commit_guard=lambda: None,
            )
    assert {p.name: p.read_bytes() for p in destination.iterdir()} == prior
    original = manufacturing_export.os.replace
    fired = []
    def move(src, dest):
        result = original(src, dest)
        if ".whd-multibay-csv-" in str(src) and not fired:
            fired.append(True)
            source[api.SCOPED_BASE_PLATE_MARKS].pop(_ids(source)[1])
        return result
    monkeypatch.setattr(manufacturing_export.os, "replace", move)
    with pytest.raises(ValueError, match="SCOPED_MARK_SAVED_SOURCE_CHANGED_DURING_OUTPUT"):
        api.export_current_receiving_multibay_dxf(
            source, physical_bay_geometry_provider=provider, flags={"base_plate": True},
            output_dir=destination, overwrite=True, pre_commit_guard=lambda: None,
        )
    assert fired and {p.name: p.read_bytes() for p in destination.iterdir()} == prior


def test_scoped_export_provider_cutting_drift_and_orphan_fail_without_output(tmp_path):
    from tests.test_issue1502_current_csv_multi_bay_once import _provider

    source = _real_source()
    editor = api.open_scoped_base_plate_editor(source, 0, 1)
    guide = next(p for p in editor.context.render_data.scene.primitives
                if isinstance(p, LinePrimitive) and p.layer == "BEND")
    feature = api.create_physical_manual_marking(
        "base_plate", editor.context, (), midpoint=Vec2((guide.p1.x+guide.p2.x)/2, (guide.p1.y+guide.p2.y)/2),
        length=12, angle_deg=90,
    )
    source[api.SCOPED_BASE_PLATE_MARKS] = api.commit_scoped_base_plate_marks(source, editor, [feature])
    changed = deepcopy(source)
    changed["receiving_layout"]["sets"][0]["bays"][1]["nfb_config"]["holes"][0]["manual_x_mm"] += 1
    provider, _ = _provider(changed)
    with pytest.raises(ValueError, match="SCOPED_MARK_SAVED_PHYSICAL_SOURCE_CHANGED"):
        api.export_current_receiving_multibay_dxf(
            changed, physical_bay_geometry_provider=provider, flags={"base_plate": True},
            output_dir=tmp_path / "drift", pre_commit_guard=lambda: None,
        )
    assert not (tmp_path / "drift").exists()
    # Swapping the exact same physical shape and raw saved feature into a
    # different owner must fail even where its machining geometry is equal.
    same_shape = _real_source()
    rows = same_shape["receiving_layout"]["sets"][0]["bays"]
    rows[0]["nfb_config"] = deepcopy(rows[1]["nfb_config"])
    opened = api.open_scoped_base_plate_editor(same_shape, 0, 1)
    b_record = api.commit_scoped_base_plate_marks(same_shape, opened, [feature])[_ids(same_shape)[1]]
    same_shape[api.SCOPED_BASE_PLATE_MARKS] = {_ids(same_shape)[0]: b_record}
    provider, _ = _provider(same_shape)
    with pytest.raises(ValueError, match="SCOPED_MARK_SAVED_PHYSICAL_SOURCE_CHANGED"):
        api.export_current_receiving_multibay_dxf(
            same_shape, physical_bay_geometry_provider=provider, flags={"base_plate": True},
            output_dir=tmp_path / "owner-swap", pre_commit_guard=lambda: None,
        )
    assert not (tmp_path / "owner-swap").exists()

    orphan = _resize(_resize(source, 1), 2)
    provider, calls = _provider(orphan)
    with pytest.raises(ValueError, match="SCOPED_MARK_SAVED_OWNER_ORPHANED"):
        api.export_current_receiving_multibay_dxf(
            orphan, physical_bay_geometry_provider=provider, flags={"base_plate": True},
            output_dir=tmp_path / "orphan-out", pre_commit_guard=lambda: None,
        )
    assert not calls and not (tmp_path / "orphan-out").exists()


def test_saved_receiving_left_copy_rechecks_bay_owners_and_exports_literal_stroke(tmp_path):
    from hashlib import sha256
    from tests.test_issue1502_current_csv_multi_bay_once import _provider

    source = _real_source()
    a, b = _ids(source)
    scopes = [api.open_physical_sheet_marking("base_plate", snapshot=source, selection=(0, i))
              for i in (0, 1)]
    centres = []
    for offset, scope in zip((0, 35), scopes):
        guide = next(p for p in scope.context.render_data.scene.primitives
                     if isinstance(p, LinePrimitive) and p.layer == "BEND")
        centres.append(Vec2((guide.p1.x + guide.p2.x) / 2 + offset, (guide.p1.y + guide.p2.y) / 2))
    donor = api.create_physical_sheet_mark(scopes[0], (), tool="line", midpoint=centres[0],
                                          length=12, angle_deg=90, pattern="dashed", dash=2, gap=2)
    ledger_key = api.SCOPED_BASE_PLATE_MARKS
    source[ledger_key] = api.commit_physical_sheet_marking(scopes[0], scopes[0], (donor,)).scoped_store
    path = _raw_write(tmp_path / "two-bay.p6fold", source)
    saved = read_project(path)["snapshot"]
    live = deepcopy(saved)
    target = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 1))
    inputs = dict(project_path=path, project_sha256=sha256(path.read_bytes()).hexdigest(),
                  saved_snapshot=saved)
    choice, = api.list_saved_scoped_marking_copy_candidates(**inputs, target_owner_id=b)
    assert choice[:3] == (a, 0, 0)
    assert choice[4:] == pytest.approx((centres[0].x, centres[0].y, 12))
    ports = dict(**inputs, live_snapshot=live, source_owner_id=a, source_group_id=choice[3],
                 opened_target=target)
    with pytest.raises(ValueError, match="SAME_PHYSICAL_OWNER"):
        api.verify_saved_scoped_marking_copy(**dict(ports, source_owner_id=b))
    with pytest.raises(ValueError, match="SCOPED_COPY_OWNER_STALE"):
        api.verify_saved_scoped_marking_copy(**dict(ports, live_snapshot=_resize(live, 1)))
    tampered = deepcopy(live)
    tampered[ledger_key][a]["source_sha256"] = "0"*64
    with pytest.raises(ValueError, match="SCOPED_COPY_SAVED_SOURCE_CHANGED"):
        api.verify_saved_scoped_marking_copy(**dict(ports, live_snapshot=tampered))
    with pytest.raises(ValueError, match="SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_scoped_marking_copy(**dict(ports, project_sha256="0"*64))
    clone = api.place_saved_scoped_marking_copy(**ports, target_features=(), target_position=centres[1])
    assert clone != donor
    assert live == saved and b not in live[ledger_key] and read_project(path)["snapshot"] == saved
    result = api.commit_physical_sheet_marking(target, target, (clone,))
    final = read_project(_raw_write(tmp_path / "copied.p6fold", {**live, ledger_key: result.scoped_store}))["snapshot"]
    assert final[ledger_key][a] == saved[ledger_key][a]
    assert final[ledger_key][b]["features"] == [clone]
    provider, _ = _provider(final)
    outputs = api.export_current_receiving_multibay_dxf(
        final, physical_bay_geometry_provider=provider, flags={"base_plate": True},
        output_dir=tmp_path / "export", pre_commit_guard=lambda: None,
    )
    _assert_two_distinct_marks(outputs, ((donor,), (clone,)))


def test_real_scoped_copy_button_cancel_and_confirm(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog
    import gui
    from gui_modules.application.physical_part_hole_editor import open_scoped_receiving_base_plate_editor
    from tests.test_issue3413_primary_group_real_tk import _actual_editor_confirm

    source = _real_source()
    a, b = _ids(source)
    ledger_key = api.SCOPED_BASE_PLATE_MARKS
    receipt = api.open_scoped_base_plate_editor(source, 0, 0)
    guide = next(p for p in receipt.context.render_data.scene.primitives
                 if isinstance(p, LinePrimitive) and p.layer == "BEND")
    centre = Vec2((guide.p1.x + guide.p2.x) / 2, (guide.p1.y + guide.p2.y) / 2)
    donor = api.create_physical_manual_marking("base_plate", receipt.context, (),
                                               midpoint=centre, length=12, angle_deg=90)
    source[ledger_key] = api.commit_scoped_base_plate_marks(source, receipt, (donor,))
    saved = _raw_write(tmp_path / "same-project.p6fold", source)
    initial = saved.read_bytes()
    expected = read_project(saved)["snapshot"][ledger_key]
    final_path = tmp_path / "confirmed.p6fold"
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = gui.Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        errors = []
        monkeypatch.setattr(messagebox, "showerror", lambda title, message, **kw: errors.append(message))
        monkeypatch.setattr(messagebox, "showwarning", lambda title, message, **kw: errors.append(message))
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(saved))
        app.project_file_menu.invoke(0)
        root.update()
        assert str(host.project_controller.project_path) == str(saved), errors
        opening_live_ledger = deepcopy(app._phase6_input_snapshot[ledger_key])
        choices = []
        def choose(title, prompt, **kwargs):
            choices.append(prompt)
            return 1
        monkeypatch.setattr(simpledialog, "askinteger", choose)

        def place_from_bay_one():
            editor = open_scoped_receiving_base_plate_editor(host, 0, 1, expected_owner=b)
            root.update()
            state = _state(editor)
            assert state.manual_mark_copy_button.winfo_ismapped()
            state.manual_mark_copy_button.invoke()
            root.update()
            x, y = state.canvas_view.transform.world_to_canvas(Vec2(centre.x + 35, centre.y))
            state.canvas.event_generate("<ButtonPress-1>", x=round(x), y=round(y))
            state.canvas.event_generate("<ButtonRelease-1>", x=round(x), y=round(y))
            root.update()
            candidate, = state.live_context.feature_list
            assert candidate != donor
            assert app._phase6_input_snapshot[ledger_key] == opening_live_ledger
            return editor, state, candidate

        editor, state, _ = place_from_bay_one()
        state.cancel_all_btn.invoke()
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        assert app._phase6_input_snapshot[ledger_key] == opening_live_ledger and saved.read_bytes() == initial
        editor, _, candidate = place_from_bay_one()
        _actual_editor_confirm(editor)
        root.update()
        assert not editor.winfo_exists() and not errors, errors
        assert len(choices) == 2 and all("\u7b2c1\u9023" in choice for choice in choices)
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(final_path))
        app.project_file_menu.invoke(2)
        root.update()
        ledger = read_project(final_path)["snapshot"][ledger_key]
        assert ledger[a] == expected[a] and ledger[b]["features"] == [candidate]
        assert saved.read_bytes() == initial
    finally:
        root.destroy()


@pytest.mark.parametrize(("change", "reason"), [
    ("seal", "SCOPED_COPY_SAVED_SOURCE_CHANGED"),
    ("unconfirmed", "SCOPED_MARK_BAY_ORIGINAL_SOURCE_REQUIRED"),
])
def test_copy_picker_excludes_stale_donor_without_blocking_healthy_bay(tmp_path, change, reason):
    from hashlib import sha256

    source = _resize(_real_source(), 3)
    bays = source["receiving_layout"]["sets"][0]["bays"]
    bays[2].update(nfb_config_submitted=True, nfb_config=deepcopy(bays[1]["nfb_config"]))
    a, b, c = _ids(source)
    ledger_key = api.SCOPED_BASE_PLATE_MARKS
    for index in (0, 1):
        draft = api.open_physical_sheet_marking("base_plate", snapshot=source, selection=(0, index))
        guide = next(p for p in draft.context.render_data.scene.primitives
                     if isinstance(p, LinePrimitive) and p.layer == "BEND")
        midpoint = Vec2((guide.p1.x + guide.p2.x) / 2, (guide.p1.y + guide.p2.y) / 2)
        mark = api.create_physical_sheet_mark(draft, (), tool="line", midpoint=midpoint,
                                              length=12, angle_deg=90)
        source[ledger_key] = api.commit_physical_sheet_marking(draft, draft, (mark,)).scoped_store

    path = _raw_write(tmp_path / "three-bay.p6fold", source)
    persisted = read_project(path)["snapshot"]
    original_bytes = path.read_bytes()
    choices = api.list_saved_scoped_marking_copy_candidates(
        project_path=path, project_sha256=sha256(original_bytes).hexdigest(),
        saved_snapshot=persisted, target_owner_id=c,
    )
    first, second = choices
    assert (first[0], second[0]) == (a, b)

    if change == "seal":
        source[ledger_key][a]["source_sha256"] = "0" * 64
    else:
        bays[0]["nfb_config_submitted"] = False
    _raw_write(path, source)
    stale_bytes = path.read_bytes()
    saved = read_project(path)["snapshot"]
    inputs = dict(project_path=path, project_sha256=sha256(stale_bytes).hexdigest(),
                  saved_snapshot=saved)
    target = api.open_physical_sheet_marking("base_plate", snapshot=saved, selection=(0, 2))
    assert api.list_saved_scoped_marking_copy_candidates(**inputs, target_owner_id=c) == (second,)
    with pytest.raises(ValueError, match=reason):
        api.list_saved_scoped_marking_copy_candidates(**inputs, target_owner_id=a)
    with pytest.raises(ValueError, match=reason):
        api.verify_saved_scoped_marking_copy(
            **inputs, live_snapshot=saved, source_owner_id=a, source_group_id=first[3],
            opened_target=target,
        )
    clone = api.place_saved_scoped_marking_copy(
        **inputs, live_snapshot=saved, source_owner_id=b, source_group_id=second[3],
        opened_target=target, target_features=(), target_position=Vec2(*second[4:6]),
    )
    result = api.commit_physical_sheet_marking(target, target, (clone,))
    assert result.scoped_store[a] == saved[ledger_key][a]
    assert result.scoped_store[b] == saved[ledger_key][b]
    assert result.scoped_store[c]["features"] == [clone]
    assert path.read_bytes() == stale_bytes

    if change == "seal":
        from tests.test_issue1502_current_csv_multi_bay_once import _provider

        provider, _ = _provider(saved)
        output_dir = tmp_path / "blocked-dxf"
        with pytest.raises(ValueError, match="SCOPED_MARK_SAVED_PHYSICAL_SOURCE_CHANGED"):
            api.export_current_receiving_multibay_dxf(
                saved, physical_bay_geometry_provider=provider, flags={"base_plate": True},
                output_dir=output_dir, pre_commit_guard=lambda: None,
            )
        assert not output_dir.exists() or not list(output_dir.rglob("*.dxf"))
        assert path.read_bytes() == stale_bytes


def test_external_box_piece_donor_to_explicit_receiving_bay(tmp_path):
    from pathlib import Path
    from hashlib import sha256
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    donor_path = Path(__file__).parent / "fixtures" / "issue3414_saved_box_body_piece_marking_donor.p6fold"
    donor_bytes = donor_path.read_bytes()
    donor = read_project(donor_path)["snapshot"]
    target_path = _raw_write(tmp_path / "receiving.p6fold", _real_source())
    target_bytes = target_path.read_bytes()
    saved = read_project(target_path)["snapshot"]
    live = deepcopy(saved)
    a, b = _ids(saved)
    opened = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 1), expected_owner=b)
    source = dict(source_snapshot=donor, source_project_path=donor_path,
                  source_project_sha256=sha256(donor_bytes).hexdigest())
    target = dict(target_project_path=target_path, target_project_sha256=sha256(target_bytes).hexdigest(),
                  target_snapshot=saved, target_live_snapshot=live, opened_target=opened)
    rows = api.list_external_box_piece_scoped_copy_candidates(source=source, target=target)
    pieces = {r[0] for r in rows}
    assert pieces == {"box_body:left_side", "box_body:back"}
    key, group, *_ = next(r for r in rows if r[0] == "box_body:left_side")
    ports = dict(source=source, target=target, source_part_key=key, source_group_id=group)
    mark, current = api.verify_external_box_piece_scoped_copy(**ports)
    assert current.owner_id == b
    other = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 0), expected_owner=a)
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, opened_target=other)))
    with pytest.raises(ValueError, match="TARGET_SAVED_SOURCE_CHANGED"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, target_project_sha256="0"*64)))

    guide = next(p for p in current.context.render_data.scene.primitives if isinstance(p, LinePrimitive) and p.layer == "BEND")
    position = Vec2((guide.p1.x + guide.p2.x) / 2 + 35, (guide.p1.y + guide.p2.y) / 2)
    clone = api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=position)
    assert clone != mark
    assert live == saved and target_path.read_bytes() == target_bytes and donor_path.read_bytes() == donor_bytes
    key_store = api.SCOPED_BASE_PLATE_MARKS
    final = read_project(_raw_write(tmp_path / "copied.p6fold", {**live, key_store: api.commit_physical_sheet_marking(current, opened, (clone,)).scoped_store}))["snapshot"]
    assert a not in final[key_store] and final[key_store][b]["features"] == [clone]
    provider, _ = _provider(final)
    outputs = api.export_current_receiving_multibay_dxf(final, physical_bay_geometry_provider=provider, flags={"base_plate": True},
                        output_dir=tmp_path / "output", pre_commit_guard=lambda: None)
    _assert_two_distinct_marks(outputs, ((), (clone,)))
    for bad in (dict(source, source_project_sha256="0"*64),):
        with pytest.raises(ValueError, match="SOURCE_SAVED_SOURCE_CHANGED"):
            api.verify_external_box_piece_scoped_copy(**dict(ports, source=bad))
    with pytest.raises(ValueError, match="PHYSICAL|EXPLICIT|SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_part_key="door"))
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_part_key="box_body:back"))
    with pytest.raises(ValueError, match="SOURCE_GROUP_MISSING"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_part_key="box_body:right_side"))
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_group_id="wrong"))
    with pytest.raises(ValueError, match="OWNER_STALE"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, target_live_snapshot=_resize(live, 1))))
    assert target_path.read_bytes() == target_bytes and donor_path.read_bytes() == donor_bytes


def _three_marked_box_donor(tmp_path):
    from pathlib import Path
    from ae_engine.operator_box_body_piece_marking import prepare_box_body_piece_marking_commit
    from ae_engine.operator_root_marking_store import ROOT_MARKING_STORE_KEY

    original = Path(__file__).parent / "fixtures" / "issue3414_saved_box_body_piece_marking_donor.p6fold"
    snap = read_project(original)["snapshot"]
    normalized = {**snap, "box_body_structure": snap["workspace"]["box_body_structure"]}
    key = "box_body:right_side"
    geometry = api.resolve_saved_ordinary_copy_geometry(snap, key)
    opened, modal = api.open_box_body_piece_marking_modal_source(normalized, geometry, key)
    assert not opened.saved_marks
    centre = modal.context.render_data.material.representative_point()
    circle = api.create_physical_sheet_mark(modal, (), tool="circle", centre=Vec2(centre.x, centre.y), diameter=5.)
    structure, ledger = prepare_box_body_piece_marking_commit(normalized, geometry, opened, (circle,))
    extended = deepcopy(snap)
    extended["workspace"]["box_body_structure"] = structure
    extended[ROOT_MARKING_STORE_KEY] = ledger
    return _raw_write(tmp_path / "three-marked-donor.p6fold", extended)


def test_external_all_three_box_piece_donors_to_selected_receiving_bay(tmp_path):
    from hashlib import sha256
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_box_body_piece_marking_export import _raw
    import ezdxf

    donor_path = _three_marked_box_donor(tmp_path)
    donor_bytes = donor_path.read_bytes()
    source = dict(source_project_path=donor_path, source_project_sha256=sha256(donor_bytes).hexdigest(),
                  source_snapshot=read_project(donor_path)["snapshot"])
    target_path = _raw_write(tmp_path / "target.p6fold", _real_source())
    target_bytes = target_path.read_bytes()
    saved = read_project(target_path)["snapshot"]
    a, b = _ids(saved)
    opened = api.open_physical_sheet_marking("base_plate", snapshot=saved, selection=(0, 1), expected_owner=b)
    target = dict(target_project_path=target_path, target_project_sha256=sha256(target_bytes).hexdigest(),
                  target_snapshot=saved, target_live_snapshot=deepcopy(saved), opened_target=opened)
    pieces = ("box_body:left_side", "box_body:back", "box_body:right_side")
    assert api.list_saved_box_body_piece_marking_copy_parts(**source, target_part_key="head") == pieces
    rows = api.list_external_box_piece_scoped_copy_candidates(source=source, target=target)
    assert tuple(r[0] for r in rows) == pieces
    assert tuple(r[2] for r in rows) == ("line", "line", "circle")
    keys = {row[0]: row[1] for row in rows}
    assert len(set(keys.values())) == 3
    provider, _ = _provider(saved)
    before = api.export_current_receiving_multibay_dxf(saved, physical_bay_geometry_provider=provider,
                 flags={"base_plate": True}, output_dir=tmp_path / "before", pre_commit_guard=lambda: None)
    guide = next(p for p in opened.context.render_data.scene.primitives if isinstance(p, LinePrimitive) and p.layer == "BEND")
    position = Vec2((guide.p1.x + guide.p2.x)/2 + 35, (guide.p1.y + guide.p2.y)/2)
    for i, piece in enumerate(pieces):
        ports = dict(source=source, target=target, source_part_key=piece, source_group_id=keys[piece])
        mark, current = api.verify_external_box_piece_scoped_copy(**ports)
        assert current.owner_id == b
        for other in pieces:
            if other != piece:
                with pytest.raises(ValueError, match="SOURCE_GROUP"):
                    api.verify_external_box_piece_scoped_copy(**dict(ports, source_part_key=other))
        clone = api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=position)
        assert clone != mark
        store = api.SCOPED_BASE_PLATE_MARKS
        committed = api.commit_physical_sheet_marking(current, opened, (clone,)).scoped_store
        final = read_project(_raw_write(tmp_path / f"selected-{i}.p6fold", {**saved, store: committed}))["snapshot"]
        assert a not in final[store] and final[store][b]["features"] == [clone]
        provider, _ = _provider(final)
        after = api.export_current_receiving_multibay_dxf(final, physical_bay_geometry_provider=provider,
                    flags={"base_plate": True}, output_dir=tmp_path / f"after-{i}", pre_commit_guard=lambda: None)
        _assert_two_distinct_marks(after, ((), (clone,)))
        assert set(after) == set(before)
        for key in after:
            doc = ezdxf.readfile(after[key]); assert doc.units == 4 and not doc.audit().errors
            assert _raw(after[key], {"CUTTING", "BEND", "BLIND_HOLE"}) == _raw(before[key], {"CUTTING", "BEND", "BLIND_HOLE"})
    assert donor_path.read_bytes() == donor_bytes and target_path.read_bytes() == target_bytes


@pytest.mark.requires_tk_display
def _marked_external_scoped_donor(tmp_path, shape="line"):
    source = _real_source()
    owner, _ = _ids(source)
    opened = api.open_physical_sheet_marking("base_plate", snapshot=source, selection=(0, 0),
                                             expected_owner=owner)
    guide = next(p for p in opened.context.render_data.scene.primitives
                 if isinstance(p, LinePrimitive) and p.layer == "BEND")
    centre = Vec2((guide.p1.x + guide.p2.x) / 2 + 15, (guide.p1.y + guide.p2.y) / 2)
    if shape == "circle":
        mark = api.create_physical_sheet_mark(opened, (), tool="circle", centre=centre, diameter=5.)
    else:
        mark = api.create_physical_sheet_mark(opened, (), tool="line", midpoint=centre,
                                             length=8., angle_deg=90)
    source[api.SCOPED_BASE_PLATE_MARKS] = api.commit_physical_sheet_marking(opened, opened, (mark,)).scoped_store
    return _raw_write(tmp_path / ("external-scoped-" + shape + ".p6fold"), source)


def test_external_box_piece_source_picker_scoped_receiving_save_reopen(tmp_path, monkeypatch, source_piece="box_body:left_side"):

    import tkinter as tk
    import gui
    from pathlib import Path
    from tkinter import filedialog, messagebox, simpledialog
    from hashlib import sha256
    from gui_modules.application.physical_part_hole_editor import open_scoped_receiving_base_plate_editor
    from tests.test_issue3413_primary_group_real_tk import _actual_editor_confirm
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    donor_path = Path(__file__).parent / "fixtures" / "issue3414_saved_box_body_piece_marking_donor.p6fold"
    if source_piece == "box_body:right_side":
        donor_path = _three_marked_box_donor(tmp_path)
    elif source_piece == "quantity-head":
        from tests.test_issue3414_ordinary_endcap_copy_candidate import _saved_vault_two_version_copy_target
        donor_path, donor_snapshot, version_first, version_second, original_mark = _saved_vault_two_version_copy_target(tmp_path,"head")
        assert api.read_quantity_physical_marking(donor_snapshot,"head",version_id=version_second) is None
    elif source_piece in ("head", "door"):
        from tests.test_issue3414_door_to_custom_target import make_saved_vault_endcap_donor
        donor, _ = make_saved_vault_endcap_donor(tmp_path, source_piece)
        donor_path = donor["source_project_path"]
    elif source_piece == "scoped-base-plate":
        donor_path = _marked_external_scoped_donor(tmp_path)
    elif source_piece == "scoped-body-piece":
        from tests.test_issue3414_ordinary_endcap_copy_candidate import _saved_scoped_body_donor_fixture
        donor_dir = tmp_path / "scoped-body-source"
        donor_dir.mkdir()
        donor_path, _, _, _ = _saved_scoped_body_donor_fixture(donor_dir, "line", "box_body:left_side")
    elif source_piece in ("receipted-top", "receipted-custom"):
        if source_piece == "receipted-custom":
            from tests.test_issue3414_ordinary_endcap_copy_candidate import _make_saved_two_named_custom_copy_donor
            donor, _, second, _ = _make_saved_two_named_custom_copy_donor(tmp_path)
        else:
            from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor
            donor, _ = make_saved_receipted_copy_donor(tmp_path, "top")
        donor_path = donor["source_project_path"]
    donor_bytes = donor_path.read_bytes()
    donor_copy = tmp_path / "donor.p6fold"; donor_copy.write_bytes(donor_bytes)
    target = _raw_write(tmp_path / "target.p6fold", _real_source())
    initial = target.read_bytes(); source = read_project(target)["snapshot"]
    a, b = _ids(source); store_key = api.SCOPED_BASE_PLATE_MARKS
    receipt = api.open_physical_sheet_marking("base_plate", snapshot=source, selection=(0, 1), expected_owner=b)
    guide = next(p for p in receipt.context.render_data.scene.primitives if isinstance(p, LinePrimitive) and p.layer == "BEND")
    centre = Vec2((guide.p1.x + guide.p2.x) / 2 + 35, (guide.p1.y + guide.p2.y) / 2)
    provider, _ = _provider(source)
    before_outputs = api.export_current_receiving_multibay_dxf(source, physical_bay_geometry_provider=provider, flags={"base_plate": True},
                  output_dir=tmp_path / "before", pre_commit_guard=lambda: None)
    originals = {p: sha256(p.read_bytes()).hexdigest() for p in (tmp_path/"before").glob("*.dxf")}
    assert len(originals) == 2
    root=tk.Tk(); root.geometry("1400x900+0+0")
    try:
        host=gui.Phase6PrimaryApplication(root); app=host.fold_designer_app; errors=[]; choices=[]; opened_files=[]
        monkeypatch.setattr(messagebox,"showerror",lambda title,message,**kw:errors.append(message))
        monkeypatch.setattr(messagebox,"showwarning",lambda title,message,**kw:errors.append(message))
        def load(path):
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
            app.project_file_menu.invoke(0); root.update()
            assert Path(host.project_controller.project_path)==path and not errors,errors
        load(target)
        opening_ledger=deepcopy(app._phase6_input_snapshot.get(store_key,{}))
        def choose(title,prompt,**kw):
            choices.append(prompt)
            if title == "選擇來源實體板件打標":
                if source_piece == "receipted-custom":
                    assert "custom:1" in prompt and second in prompt
                    row = next(row for row in prompt.splitlines() if second in row)
                    assert "7.00 mm" in row
                else:
                    row, = prompt.splitlines()
                    assert "第1套／第1連" in row and "5.00 mm" in row
                return int(row.split(".",1)[0])
            if title == "選擇來源孔型版本":
                assert source_piece=="quantity-head" and f"{version_first}（2 件）" in prompt and f"{version_second}（3 件）" in prompt
                row,=[line for line in prompt.splitlines() if f"{version_first}（2 件）" in line]
                return int(row.split(".",1)[0])
            if title == "選擇箱身實體打標／普通金庫型板件／受電箱底板":
                if source_piece=="quantity-head":
                    assert f"來源版本：{version_first}（2 件）" in prompt and version_second not in prompt
                label = {"box_body:left_side": "箱身左側片", "box_body:back": "箱身後片", "box_body:right_side": "箱身右側片",
                         "head": "金庫型封頭", "quantity-head": "金庫型封頭", "door": "金庫型門板", "scoped-base-plate": "第1套／第1連底板",
                         "scoped-body-piece": "第1套／第1連箱身左側片"}[source_piece]
                row = next(row for row in prompt.splitlines() if label in row)
                return int(row.split(".", 1)[0])
            return 1
        def donor_file(**kwargs):
            opened_files.append(True); return str(donor_copy)
        monkeypatch.setattr(simpledialog,"askinteger",choose)
        monkeypatch.setattr(filedialog,"askopenfilename",donor_file)
        def place():
            editor=open_scoped_receiving_base_plate_editor(host,0,1,expected_owner=b); root.update(); state=_state(editor)
            state.manual_mark_copy_button.invoke();root.update()
            x,y=state.canvas_view.transform.world_to_canvas(centre)
            state.canvas.event_generate("<ButtonPress-1>",x=round(x),y=round(y));state.canvas.event_generate("<ButtonRelease-1>",x=round(x),y=round(y));root.update()
            clone,=state.live_context.feature_list
            if source_piece in ("receipted-top", "receipted-custom"):
                from math import hypot
                p, q = clone.points
                assert hypot(q.x-p.x,q.y-p.y) == pytest.approx(7 if source_piece == "receipted-custom" else 5)
            assert app._phase6_input_snapshot.get(store_key,{})==opening_ledger
            return editor,state,clone
        editor,state,_=place();state.cancel_all_btn.invoke();root.update()
        assert not editor.winfo_exists() and not errors and target.read_bytes()==initial
        editor,state,clone=place()
        donor_copy.write_bytes(donor_bytes + b"\n")
        _actual_editor_confirm(editor); root.update()
        assert editor.winfo_exists() and errors, errors
        assert app._phase6_input_snapshot.get(store_key,{})==opening_ledger and target.read_bytes()==initial
        assert all(sha256(p.read_bytes()).hexdigest()==h for p,h in originals.items())
        donor_copy.write_bytes(donor_bytes); errors.clear()
        _actual_editor_confirm(editor);root.update()
        assert not editor.winfo_exists() and not errors,errors
        assert len(opened_files)==2 and len(choices)==(6 if source_piece=="quantity-head" else 4)
        final_path=tmp_path/"confirmed.p6fold";monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(final_path));app.project_file_menu.invoke(2);root.update()
        assert final_path.is_file() and not errors
        final=read_project(final_path)["snapshot"]
        assert a not in final[store_key] and final[store_key][b]["features"]==[clone]
        load(final_path)
        editor=open_scoped_receiving_base_plate_editor(host,0,1,expected_owner=b);root.update();state=_state(editor)
        from ae_engine.manufacturing_contracts import freeze_manufacturing_value
        assert freeze_manufacturing_value(tuple(state.live_context.feature_list))==freeze_manufacturing_value((clone,))
        reopened_clone,=state.live_context.feature_list
        state.cancel_all_btn.invoke();root.update()
        provider,_=_provider(final); outputs=api.export_current_receiving_multibay_dxf(final,physical_bay_geometry_provider=provider,flags={"base_plate":True},output_dir=tmp_path/"after",pre_commit_guard=lambda:None)
        _assert_two_distinct_marks(outputs,((),(reopened_clone,)))
        import ezdxf
        from ezdxf.lldxf.tagwriter import TagCollector
        def non_marking_tags(path):
            doc=ezdxf.readfile(path)
            assert doc.units==4 and not doc.audit().errors
            return tuple((e.dxftype(), tuple((tag.code, tag.value) for tag in TagCollector.dxftags(e) if tag.code not in (5,330)))
                         for e in doc.modelspace() if e.dxf.layer != "MARKING")
        assert set(before_outputs)==set(outputs)
        for key in outputs:
            assert non_marking_tags(before_outputs[key]) == non_marking_tags(outputs[key])
        from gui_modules.project.export_actions import export_selected_dxf
        main_dir=tmp_path/"main-export"; main_dir.mkdir()
        for role in ("z", "head", "tail", "door", "base_plate", "ib", "ib_door"):
            getattr(host,f"export_{role}_var").set(role=="base_plate")
        monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(main_dir))
        export_selected_dxf(host);root.update()
        main_files=tuple(sorted(main_dir.glob("*.dxf"))); assert len(main_files)==2 and not errors,errors
        main_outputs={f"visible_bay_{i}:base_plate":p for i,p in enumerate(main_files,1)}
        _assert_two_distinct_marks(main_outputs,((),(reopened_clone,)))
        def all_tags(path):
            doc=ezdxf.readfile(path); assert doc.units==4 and not doc.audit().errors
            return tuple((e.dxftype(), tuple((tag.code, tag.value) for tag in TagCollector.dxftags(e) if tag.code not in (5,330))) for e in doc.modelspace())
        for i, main_path in enumerate(main_files,1):
            direct_path=next(p for k,p in outputs.items() if f"_bay_{i}:base_plate" in k)
            assert all_tags(main_path)==all_tags(direct_path)

        assert target.read_bytes()==initial and donor_path.read_bytes()==donor_bytes and all(sha256(p.read_bytes()).hexdigest()==h for p,h in originals.items())
    finally:root.destroy()


@pytest.mark.parametrize(("donor_key", "shape"), [("head", "line"), ("door", "line"), ("head", "circle")])
def test_external_verified_ordinary_vault_literal_to_selected_receiving_bay(tmp_path, donor_key, shape):
    from hashlib import sha256
    import ezdxf
    from tests.test_issue3414_door_to_custom_target import make_saved_vault_endcap_donor
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    if shape == "circle":
        from pathlib import Path
        from phase6_designer_workspace import Phase6DesignerWorkspace

        donor_snapshot = read_project(Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold")["snapshot"]
        geometry = api.resolve_saved_ordinary_copy_geometry(donor_snapshot, donor_key)
        receipt = api.open_selected_ordinary_marking_modal_source(donor_snapshot, geometry, donor_key)
        assert receipt.output_capability == "verified_normal" and "circle" in receipt.allowed_tools
        centre = receipt.context.render_data.material.representative_point()
        original_mark = api.create_physical_sheet_mark(
            receipt, (), tool="circle", centre=Vec2(centre.x, centre.y), diameter=5.)
        workspace = Phase6DesignerWorkspace.from_snapshot(donor_snapshot)
        update = api.prepare_workspace_initial_owner_marking_commit(donor_snapshot, receipt, receipt, (original_mark,))
        assert workspace.commit_owner_marking_update(update, model=donor_snapshot["model"], read_current_receipt=lambda: receipt)
        saved_circle = _raw_write(tmp_path / "circle-donor.p6fold", {**donor_snapshot, "workspace": workspace.snapshot()})
        donor = dict(source_snapshot=read_project(saved_circle)["snapshot"], source_project_path=saved_circle,
                     source_project_sha256=sha256(saved_circle.read_bytes()).hexdigest(), source_part_key=donor_key,
                     resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    else:
        donor, original_mark = make_saved_vault_endcap_donor(tmp_path, donor_key)
    donor_path = donor["source_project_path"]
    donor_bytes = donor_path.read_bytes()
    source = {k: donor[k] for k in ("source_snapshot", "source_project_path", "source_project_sha256")}
    original_choice, = api.list_saved_endcap_marking_copy_candidates(donor)
    assert original_choice[1] == shape

    target_path = _raw_write(tmp_path / "selected-bay-source.p6fold", _real_source())
    target_bytes = target_path.read_bytes()
    saved = read_project(target_path)["snapshot"]
    live = deepcopy(saved)
    a, b = _ids(saved)
    opened = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 1), expected_owner=b)
    target = dict(target_project_path=target_path, target_project_sha256=sha256(target_bytes).hexdigest(),
                  target_snapshot=saved, target_live_snapshot=live, opened_target=opened)

    assert [(r[0], r[2]) for r in api.list_external_box_piece_scoped_copy_candidates(
        source=source, target=target)] == [(donor_key, shape)]
    row, = api.list_external_box_piece_scoped_copy_candidates(source=source, target=target)
    ports = dict(source=source, target=target, source_part_key=donor_key, source_group_id=row[1])
    mark, current = api.verify_external_box_piece_scoped_copy(**ports)
    assert mark == original_mark and current.owner_id == b
    other = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 0), expected_owner=a)
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, opened_target=other)))
    with pytest.raises(ValueError, match="SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source=dict(source, source_project_sha256="0"*64)))
    with pytest.raises(ValueError, match="TARGET_SAVED_SOURCE_CHANGED"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, target_project_sha256="0"*64)))
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_group_id="wrong"))
    with pytest.raises(ValueError, match="OWNER_STALE"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, target_live_snapshot=_resize(live, 1))))
    with pytest.raises(ValueError, match="^MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED$"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_part_key="tail" if donor_key=="head" else "head"))
    guide = next(p for p in opened.context.render_data.scene.primitives if isinstance(p, LinePrimitive) and p.layer == "BEND")
    position = Vec2((guide.p1.x + guide.p2.x)/2 + 35, (guide.p1.y + guide.p2.y)/2)
    clone = api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=position)
    assert clone != mark
    store = api.SCOPED_BASE_PLATE_MARKS
    final = read_project(_raw_write(tmp_path / "selected-copy.p6fold", {
        **live, store: api.commit_physical_sheet_marking(current, opened, (clone,)).scoped_store
    }))["snapshot"]
    assert a not in final[store] and final[store][b]["features"] == [clone]
    provider, _ = _provider(saved)
    before = api.export_current_receiving_multibay_dxf(saved, physical_bay_geometry_provider=provider,
        flags={"base_plate": True}, output_dir=tmp_path / "prior", pre_commit_guard=lambda: None)
    provider, _ = _provider(final)
    after = api.export_current_receiving_multibay_dxf(final, physical_bay_geometry_provider=provider,
        flags={"base_plate": True}, output_dir=tmp_path / "after", pre_commit_guard=lambda: None)
    _assert_two_distinct_marks(after, ((), (clone,)))
    assert set(before) == set(after)
    for key in after:
        doc = ezdxf.readfile(after[key]); assert doc.units == 4 and not doc.audit().errors
        assert _raw(after[key], {"CUTTING", "BEND", "BLIND_HOLE"}) == _raw(before[key], {"CUTTING", "BEND", "BLIND_HOLE"})
    assert source["source_project_path"].read_bytes() == donor_bytes
    assert target_path.read_bytes() == target_bytes and live == saved


@pytest.mark.parametrize("shape", ("line", "circle"))
def test_saved_scoped_external_literal_to_explicit_bay(tmp_path, shape):
    from hashlib import sha256
    import ezdxf
    from tests.test_issue1502_current_csv_multi_bay_once import _provider
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    store = api.SCOPED_BASE_PLATE_MARKS
    donor_path = _marked_external_scoped_donor(tmp_path, shape)
    donor_bytes = donor_path.read_bytes()
    donor_saved = read_project(donor_path)["snapshot"]
    source_a, source_b = _ids(donor_saved)
    original, = donor_saved[store][source_a]["features"]
    source = dict(source_project_path=donor_path, source_project_sha256=sha256(donor_bytes).hexdigest(),
                  source_snapshot=donor_saved)
    same_project_row, = api.list_saved_scoped_marking_copy_candidates(
        project_path=donor_path, project_sha256=source["source_project_sha256"],
        saved_snapshot=donor_saved, target_owner_id=source_b)
    assert same_project_row[0] == source_a
    target_path = _raw_write(tmp_path / "explicit-scoped-target.p6fold", _real_source())
    target_bytes = target_path.read_bytes()
    saved = read_project(target_path)["snapshot"]
    live = deepcopy(saved)
    a, b = _ids(saved)
    assert len({source_a, source_b, a, b}) == 4
    opened = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 1), expected_owner=b)
    target = dict(target_project_path=target_path, target_project_sha256=sha256(target_bytes).hexdigest(),
                  target_snapshot=saved, target_live_snapshot=live, opened_target=opened)

    assert not api.list_external_box_piece_scoped_copy_candidates(source=source, target=target)
    row, = api.list_external_scoped_marking_copy_candidates(source=source, target=target)
    assert row[:3] == (source_a, 0, 0) and row[4] == shape
    assert row[5:] == same_project_row[4:]
    ports = dict(source=source, target=target, source_owner_id=source_a, source_group_id=row[3])
    mark, current = api.verify_external_box_piece_scoped_copy(**ports)
    assert mark == original and current.owner_id == b
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_group_id="wrong"))
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_owner_id=source_b))
    with pytest.raises(ValueError, match="OWNER_STALE"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source_owner_id=a))
    with pytest.raises(ValueError, match="EXPLICIT_PHYSICAL_SOURCE_REQUIRED"):
        api.verify_external_box_piece_scoped_copy(**ports, source_part_key="base_plate")
    with pytest.raises(ValueError, match="SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source=dict(source, source_project_sha256="0"*64)))
    with pytest.raises(ValueError, match="TARGET_SAVED_SOURCE_CHANGED"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, target_project_sha256="0"*64)))
    with pytest.raises(ValueError, match="OWNER_STALE"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, target_live_snapshot=_resize(live, 1))))
    other = api.open_physical_sheet_marking("base_plate", snapshot=live, selection=(0, 0), expected_owner=a)
    with pytest.raises(ValueError, match="SOURCE_GROUP"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=dict(target, opened_target=other)))

    # A Save As of the donor is still the identical physical owner.
    same_copy = tmp_path / "same-owner-saveas.p6fold"; same_copy.write_bytes(donor_bytes)
    donor_open = api.open_physical_sheet_marking("base_plate", snapshot=donor_saved, selection=(0, 0),
                                               expected_owner=source_a)
    same_target = dict(target_project_path=same_copy, target_project_sha256=source["source_project_sha256"],
                       target_snapshot=donor_saved, target_live_snapshot=donor_saved, opened_target=donor_open)
    assert not api.list_external_scoped_marking_copy_candidates(source=source, target=same_target)
    with pytest.raises(ValueError, match="SAME_PHYSICAL_OWNER"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, target=same_target))
    with pytest.raises(ValueError, match="SAME_PHYSICAL_PROJECT"):
        api.list_external_scoped_marking_copy_candidates(source=source, target=dict(same_target, target_project_path=donor_path))

    # Persisted source seal drift, not a caller-supplied changed dictionary.
    drift = deepcopy(donor_saved); drift[store][source_a]["source_sha256"] = "0"*64
    drift_path = _raw_write(tmp_path / "drift-donor.p6fold", drift)
    drift_source = dict(source_project_path=drift_path, source_project_sha256=sha256(drift_path.read_bytes()).hexdigest(),
                        source_snapshot=read_project(drift_path)["snapshot"])
    assert not api.list_external_scoped_marking_copy_candidates(source=drift_source, target=target)
    with pytest.raises(ValueError, match="SCOPED_COPY_SAVED_SOURCE_CHANGED"):
        api.verify_external_box_piece_scoped_copy(**dict(ports, source=drift_source))
    donor_path.write_bytes(donor_bytes+b"\n")
    try:
        with pytest.raises(ValueError, match="SOURCE_SAVED_SOURCE_CHANGED"):
            api.verify_external_box_piece_scoped_copy(**ports)
    finally:
        donor_path.write_bytes(donor_bytes)
    guide = next(p for p in opened.context.render_data.scene.primitives if isinstance(p, LinePrimitive) and p.layer=="BEND")
    position = Vec2((guide.p1.x+guide.p2.x)/2+35, (guide.p1.y+guide.p2.y)/2)
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=Vec2(-100000.,-100000.))
    clone = api.place_external_box_piece_scoped_copy(**ports, target_features=(), target_position=position)
    assert clone != original
    final = read_project(_raw_write(tmp_path/"committed-external.p6fold", {
        **live, store: api.commit_physical_sheet_marking(current, opened, (clone,)).scoped_store
    }))["snapshot"]
    assert a not in final[store] and final[store][b]["features"] == [clone]
    provider, _ = _provider(saved)
    before = api.export_current_receiving_multibay_dxf(saved, physical_bay_geometry_provider=provider,
        flags={"base_plate": True}, output_dir=tmp_path/"before", pre_commit_guard=lambda: None)
    provider, _ = _provider(final)
    after = api.export_current_receiving_multibay_dxf(final, physical_bay_geometry_provider=provider,
        flags={"base_plate": True}, output_dir=tmp_path/"after", pre_commit_guard=lambda: None)
    donor_provider, _ = _provider(donor_saved)
    from_donor = api.export_current_receiving_multibay_dxf(donor_saved, physical_bay_geometry_provider=donor_provider,
        flags={"base_plate": True}, output_dir=tmp_path/"donor", pre_commit_guard=lambda: None)
    _assert_two_distinct_marks(after, ((), (clone,)))
    _assert_two_distinct_marks(from_donor, ((original,), ()))
    for key in before:
        for path in (before[key], after[key]):
            doc=ezdxf.readfile(path); assert doc.units==4 and not doc.audit().errors
        assert _raw(before[key], {"CUTTING","BEND","BLIND_HOLE"}) == _raw(after[key], {"CUTTING","BEND","BLIND_HOLE"})
    for path in from_donor.values():
        doc=ezdxf.readfile(path); assert doc.units==4 and not doc.audit().errors
    assert donor_path.read_bytes()==donor_bytes and target_path.read_bytes()==target_bytes and live==saved

@pytest.mark.parametrize(("target_key","shape"), (("head","line"),("door","circle")))
def test_scoped_receiving_donor_to_normal_vault_target(tmp_path, target_key, shape):
    from pathlib import Path
    from hashlib import sha256
    from dataclasses import replace
    import ezdxf
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from tests.test_issue3414_box_body_piece_marking_export import _raw

    donor = _marked_external_scoped_donor(tmp_path, shape)
    src_bytes = donor.read_bytes(); saved_src = read_project(donor)["snapshot"]
    a, b = _ids(saved_src)
    mark, = saved_src[api.SCOPED_BASE_PLATE_MARKS][a]["features"]
    source = dict(source_snapshot=saved_src, source_project_path=donor, source_project_sha256=sha256(src_bytes).hexdigest(),
                  source_part_key="base_plate", resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    tp = tmp_path/"ordinary-target.p6fold"
    tp.write_bytes((Path(__file__).parent/"fixtures/vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    tp_bytes=tp.read_bytes(); saved=read_project(tp)["snapshot"]; live=deepcopy(saved)
    g=api.resolve_saved_ordinary_copy_geometry(live,target_key)
    opened=api.open_selected_ordinary_marking_modal_source(live,g,target_key)
    assert opened.output_capability=="verified_normal"
    target=dict(target_snapshot=saved,target_project_path=tp,target_project_sha256=sha256(tp_bytes).hexdigest(),
                target_part_key=target_key,target_live_snapshot=live,target_live_geometry=g,target_opened_receipt=opened,
                resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    assert api.supports_saved_scoped_donor_to_vault_target(live,opened,target_key)
    row,=api.list_saved_scoped_donor_to_vault_copy_candidates(source=source,target=target)
    assert row[:3]==(a,0,0) and row[4]==shape
    source["source_scoped_owner_id"]=a
    ports=dict(source_group_id=row[3],source=source,target=target)
    actual,current=api.verify_saved_endcap_marking_copy(**ports)
    assert actual==mark and current.owner_id==opened.owner_id
    for changed in (None, replace(opened,part_key="tail"),replace(opened,source_sha256="0"*64),
                    replace(opened,owner_id="wrong")):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(**dict(ports,target=dict(target,target_opened_receipt=changed)))
    with pytest.raises(ValueError,match="SOURCE_GROUP"):
        api.verify_saved_endcap_marking_copy(**dict(ports,source=dict(source,source_scoped_owner_id=b)))
    with pytest.raises(ValueError,match="OWNER_STALE"):
        api.verify_saved_endcap_marking_copy(**dict(ports,source=dict(source,source_scoped_owner_id="wrong")))
    with pytest.raises(ValueError,match="SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(**dict(ports,source=dict(source,source_project_sha256="0"*64)))
    with pytest.raises(ValueError,match="TARGET_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(**dict(ports,target=dict(target,target_project_sha256="0"*64)))
    wrong_key="tail" if target_key=="head" else "head"
    other_g=api.resolve_saved_ordinary_copy_geometry(live,wrong_key)
    other=api.open_selected_ordinary_marking_modal_source(live,other_g,wrong_key)
    with pytest.raises(ValueError,match="SOURCE_GROUP"):
        api.verify_saved_endcap_marking_copy(**dict(ports,target=dict(target,target_part_key=wrong_key,target_live_geometry=other_g,target_opened_receipt=other)))
    with pytest.raises(ValueError,match="SCOPED_VAULT_TARGET_REQUIRED"):
        api.verify_saved_endcap_marking_copy(**dict(ports,target=dict(target,target_version_id="wrong-version")))
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(-100000,-100000))
    material=opened.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(**ports,target_features=(),target_position=Vec2(material.x,material.y))
    assert clone!=mark
    before=api.save_selected_resolved_manufacturing_dxf(saved,g,{target_key:True},tmp_path/"prior",read_current_owner_source=lambda:(saved,g))
    workspace=Phase6DesignerWorkspace.from_snapshot(saved)
    update=api.prepare_workspace_initial_owner_marking_commit(saved,opened,opened,(clone,))
    assert workspace.commit_owner_marking_update(update,model=saved["model"],read_current_receipt=lambda:opened)
    final=read_project(_raw_write(tmp_path/"committed-target.p6fold",{**saved,"workspace":workspace.snapshot()}))["snapshot"]
    final_g=api.resolve_saved_ordinary_copy_geometry(final,target_key)
    final_receipt=api.open_selected_ordinary_marking_modal_source(final,final_g,target_key)
    assert api.open_workspace_owner_marking_draft(final,final_receipt).saved_marks==(clone,)
    after=api.save_selected_resolved_manufacturing_dxf(final,final_g,{target_key:True},tmp_path/"after",read_current_owner_source=lambda:(final,final_g))
    p,=before.values(); q,=after.values()
    from ezdxf.lldxf.tagwriter import TagCollector
    def tags(path):
        doc=ezdxf.readfile(path);assert doc.units==4 and not doc.audit().errors
        return tuple((e.dxftype(),e.dxf.layer,tuple((t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330))) for e in doc.modelspace())
    from collections import Counter
    old,new=Counter(tags(p)),Counter(tags(q))
    assert not old-new  # includes pre-existing factory marking on the original door
    extra,=tuple((new-old).elements())
    assert extra[1]=="MARKING"
    assert extra[0]==("CIRCLE" if shape=="circle" else "LWPOLYLINE")
    assert donor.read_bytes()==src_bytes and tp.read_bytes()==tp_bytes and live==saved

def test_true_main_scoped_donor_to_vault_head(tmp_path, monkeypatch, *, body_piece=False):
    from pathlib import Path
    from tkinter import filedialog,messagebox,simpledialog
    import tkinter as tk
    from gui import Phase6PrimaryApplication
    from gui_modules.project.export_actions import export_selected_dxf
    from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    import ezdxf

    if body_piece:
        from tests.test_issue3414_ordinary_endcap_copy_candidate import _saved_scoped_body_donor_fixture
        donor,_,_,_=_saved_scoped_body_donor_fixture(tmp_path,"line")
    else:
        donor=_marked_external_scoped_donor(tmp_path)
    donor_bytes=donor.read_bytes()
    target=tmp_path/"ordinary-target.p6fold"
    target.write_bytes((Path(__file__).parent/"fixtures/vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    target_bytes=target.read_bytes()
    root=tk.Tk(); root.geometry("1400x900+0+0")
    try:
        host=Phase6PrimaryApplication(root); app=host.fold_designer_app; errors=[]; choices=[]
        monkeypatch.setattr(messagebox,"showerror",lambda title,text,**kw:errors.append(text))
        monkeypatch.setattr(messagebox,"showwarning",lambda title,text,**kw:errors.append(text))
        monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
        def load(path):
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(path))
            app.project_file_menu.invoke(0);root.update()
            assert Path(host.project_controller.project_path)==path and not errors,errors
        def export(name):
            out=tmp_path/name;out.mkdir()
            for role in ("z","head","tail","door","base_plate","ib","ib_door"):
                getattr(host,f"export_{role}_var").set(role=="head")
            monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(out))
            export_selected_dxf(host);root.update()
            path,=out.glob("*.dxf")
            doc=ezdxf.readfile(path);assert doc.units==4 and not doc.audit().errors
            return Counter((e.dxftype(), e.dxf.layer,tuple((t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330))) for e in doc.modelspace())
        load(target)
        # Same established Main SaveAs/readback source normalization as the
        # previously verified box-piece-to-Vault native path.
        original_input=target; original_input_bytes=target_bytes
        target=tmp_path/"native-saved-target.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(target))
        app.project_file_menu.invoke(2);root.update()
        assert target.is_file() and not errors
        target_bytes=target.read_bytes()
        load(target)
        before=export("before")
        def choose(title,prompt,**kw):
            choices.append(prompt)
            assert title=="選擇來源板件"
            expected="受電箱第1套／第1連箱身右側片" if body_piece else "受電箱第1套／第1連底板"
            row=next(row for row in prompt.splitlines() if expected in row)
            return int(row.split(".",1)[0])
        def place():
            app.activate_part("head");root.update()
            editor=host.open_part_hole_editor("head");root.update()
            state=_state(editor)
            assert state.manual_marking_draft.output_capability=="verified_normal"
            monkeypatch.setattr(filedialog,"askopenfilename",lambda **kw:str(donor))
            monkeypatch.setattr(simpledialog,"askinteger",choose)
            state.manual_mark_copy_button.invoke();root.update()
            assert not errors,errors
            point=state.manual_marking_draft.context.render_data.material.representative_point()
            x,y=state.canvas_view.transform.world_to_canvas(Vec2(point.x,point.y))
            host.last_hole_editor_canvas.event_generate("<Button-1>",x=round(x),y=round(y));root.update()
            clone,=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
            return editor,state,clone
        editor,state,_=place()
        state.cancel_all_btn.invoke();root.update()
        assert not editor.winfo_exists() and not errors and target.read_bytes()==target_bytes
        editor,state,clone=place()
        donor.write_bytes(donor_bytes+b"\n")
        _actual_editor_confirm(editor);root.update()
        assert editor.winfo_exists() and errors and target.read_bytes()==target_bytes
        donor.write_bytes(donor_bytes);errors.clear()
        _actual_editor_confirm(editor);root.update()
        assert not editor.winfo_exists() and not errors,errors
        final_path=tmp_path/"confirmed.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(final_path));app.project_file_menu.invoke(2);root.update()
        assert final_path.is_file() and not errors
        load(final_path)
        editor=host.open_part_hole_editor("head");root.update();state=_state(editor)
        from ae_engine.manufacturing_contracts import freeze_manufacturing_value
        assert freeze_manufacturing_value(tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f)))==freeze_manufacturing_value((clone,))
        state.cancel_all_btn.invoke();root.update()
        after=export("after")
        # Native export can reposition the existing Q1 quantity CHECK text
        # to avoid the new literal. It is not manufacturing geometry.
        def machining(rows):
            return Counter({t:n for t,n in rows.items() if t[1]!="CHECK"})
        def check_identity(rows):
            return Counter((t[0], tuple((code,value) for code,value in t[2]
                            if code not in (10,20,30))) for t in rows.elements() if t[1]=="CHECK")
        assert check_identity(before)==check_identity(after)
        old_stock,new_stock=machining(before),machining(after)
        assert not old_stock-new_stock
        new,=tuple((new_stock-old_stock).elements())
        assert new[:2]==("LWPOLYLINE","MARKING")
        saved=read_project(final_path)["snapshot"]
        geometry=api.resolve_saved_ordinary_copy_geometry(saved,"head")
        paths=api.save_selected_resolved_manufacturing_dxf(saved,geometry,{"head":True},tmp_path/"direct",
                                        read_current_owner_source=lambda:(saved,geometry))
        direct,=paths.values();doc=ezdxf.readfile(direct)
        assert doc.units==4 and not doc.audit().errors
        direct_rows=Counter((e.dxftype(),e.dxf.layer,tuple((t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330))) for e in doc.modelspace())
        assert machining(direct_rows)==new_stock
        assert len(choices)==2 and donor.read_bytes()==donor_bytes and target.read_bytes()==target_bytes
        assert original_input.read_bytes()==original_input_bytes
    finally:root.destroy()
