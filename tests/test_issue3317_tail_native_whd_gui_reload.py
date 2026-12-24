# -*- coding: utf-8 -*-
"""#3317 native WHD main GUI: existing non-V CUTTING survives V -> save/open -> original.

No mocked Engine, resolver, viewport, project reader/writer or selector:
only Tk file-chooser destinations are supplied for unattended GitHub Xvfb.
This is a GUI preview/persistence regression, not CNC authorization.
"""
from __future__ import annotations

import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest
from shapely.geometry import Polygon

import gui
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_feature_core import RectFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_hole_editor_session import Phase6HoleEditorSession, HoleEditorAction
from phase6_project_file import read_project


def _material_holes(render):
    assert render.material.geom_type == "Polygon"
    return tuple(Polygon(ring) for ring in render.material.interiors)


def _real_tail_selector(designer):
    designer.activate_part("tail")
    page = designer.settings_panel.render_context("tail")
    extension = page["extension_state"]
    chooser = extension["tail_lower_v_choice_widget"]
    var = extension["tail_lower_v_choice_var"]
    assert chooser is not None and var is not None
    assert chooser.winfo_exists()
    return chooser, var


def _real_resolved_tail(designer):
    geometry = designer._phase6_resolve_manufacturing_geometry()
    tail = geometry.part("tail")
    assert tail is not None and tail.render_data is not None
    return tail.render_data


def _assert_same_holes(before, after):
    originals = _material_holes(before)
    updates = _material_holes(after)
    assert len(originals) >= 1
    # The original Factory square can sit inside the old cutaway corner,
    # then become a real through-hole when the selected V restores that stock.
    # Existing operator holes must survive; new legitimate fixed holes may
    # appear, but losing an old hole is never allowed.
    assert len(updates) >= len(originals)
    assert all(any(a.symmetric_difference(b).area < 1e-5 for b in updates)
               for a in originals)
    return originals


@pytest.mark.parametrize(
    "operator_first_axis,family_switch",
    (
        pytest.param(None, False, id="original-no-first-bend"),
        pytest.param("x", False, id="original-first-x"),
        pytest.param("y", False, id="original-first-y"),
        pytest.param("x", True, id="vault-receiving-return-source-rejected"),
    ),
)
def test_actual_whd_main_gui_lower_v_preserves_existing_rect_clearance_roundtrip(
    tmp_path, monkeypatch, operator_first_axis, family_switch,
):
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        pytest.skip("native WHD GUI requires a real Tk/Xvfb display")
    root = tk.Tk()
    root.withdraw()
    destination = tmp_path / "vault-tail-620x185-existing-clearance.p6fold"
    try:
        def fail_dialog(title, description, **_kwargs):
            raise AssertionError(f"unexpected native GUI error {title}: {description}")

        monkeypatch.setattr(messagebox, "showerror", fail_dialog)
        monkeypatch.setattr(filedialog, "asksaveasfilename",
                            lambda **_kw: str(destination))
        monkeypatch.setattr(filedialog, "askopenfilename",
                            lambda **_kw: str(destination))
        main = gui.BoxCalculatorGUI(root)
        main.baseline_var.set("金庫型")
        main.w_var.set("620")
        main.h_var.set("600")
        main.d_var.set("185")
        if hasattr(main, "t_var"):
            main.t_var.set("2")
        main._apply_existing_parts_from_fold_workspace(
            ["box_body", "head", "tail"],
        )

        # Commit a genuine operator CUTTING cutout through the existing
        # WHD HoleEditor transaction, before choosing the V. This is an
        # independent rectangular clearance, not a fixture seam or V leg.
        feature = RectFeature(
            8.0, 10.0, FeatureAnchor.ABSOLUTE_FINISHED_FACE,
            Vec2(200.0, 115.0),
        )
        owned = main.surface_features.setdefault("tail", [])
        baseline_features = tuple(owned)
        session = Phase6HoleEditorSession("tail", owned)
        session.execute(HoleEditorAction.preview_all((*baseline_features, feature)))
        session.execute(HoleEditorAction.commit_active())
        session.finish(commit=True)
        assert feature in owned

        designer = main.open_original_fold_designer()
        root.update_idletasks()
        root.update()
        # The WHD fresh-start Tail has a 15-mm material lower fold, whereas
        # this operator's actual lower V scenario has a 48-mm material fold.
        # Edit the REAL Tk Fold Editor row (formed/outside display), using
        # Engine's own display projection for the corresponding material.
        # A generic Settings-only ybottom1 update would leave the existing
        # physical Y Fold Profile at 15 mm and create a false source mismatch.
        designer.activate_part("tail")
        editor = designer.bend_ui
        editor.nb.select(editor.tabs.index("Y"))
        root.update_idletasks()
        root.update()
        # Use the native tab-changed/render path so the controls belong to
        # the Tail Y profile rather than the previous page's X/head rows.
        editor.on_tab(None)
        editor.render()
        assert editor.state.active_bend == "Y"
        rows = editor.get_active_dict()["Y"]
        bottom_idx = next(i for i, seg in enumerate(rows)
                          if seg.get("phase6_key") == "ybottom1")
        candidate_rows = [dict(seg) for seg in rows]
        candidate_rows[bottom_idx]["len"] = 48.0
        displayed = api.project_operator_fold_editor_display_rows(
            candidate_rows, getattr(designer.state, "phase6_thickness", 2.0),
        )
        editor.controls[bottom_idx]["len"].set(
            str(displayed[bottom_idx]["len"])
        )
        editor.save()
        saved_y = editor.get_active_dict()["Y"]
        assert saved_y[bottom_idx]["len"] == pytest.approx(48.0)
        assert next(seg["len"] for seg in saved_y
                    if seg.get("phase6_key") == "ytop1") == pytest.approx(16.0)
        designer._save_current_part(notify=False)
        root.update_idletasks()
        root.update()
        chooser, selected = _real_tail_selector(designer)
        assert selected.get() == "原樣"
        # Physical spec and CUTTING must BOTH reflect this operator edit.
        from phase6_manufacturing_adapter import build_scene_payload_for_app
        from ae_engine.manufacturing_render_data import material_polygon_from_final_scene
        source_payload = dict(build_scene_payload_for_app(designer, "tail"))
        source_payload["_use_committed_relief"] = False
        live_spec, _ = designer._part_spec_query_callback("tail", source_payload)
        assert live_spec.fold_bottom == pytest.approx(48.)
        assert live_spec.fold_top == pytest.approx(16.)
        live_raw = designer._scene_query_callback("tail", source_payload)
        assert live_raw.material.bounds[3] == pytest.approx(268.)
        assert live_raw.material.symmetric_difference(
            material_polygon_from_final_scene(live_raw.scene)
        ).area < 1e-6
        original = _real_resolved_tail(designer)
        original_holes = _material_holes(original)
        assert len(original_holes) >= 1
        source_lines = api.project_operator_tail_lower_v_first_bend_options(
            live_spec, live_raw,
        )
        # Fold Editor may keep its pre-edit Settings page cached while the
        # physical Y profile changes from 15 to 48. Before changing V mode,
        # verify the CURRENT original Engine source; the actual GUI labels
        # are asserted after native V and original-mode transitions below.
        for corner, x in (("bottom_left", 15.), ("bottom_right", 627.)):
            row = source_lines[corner]["x"]
            assert row["bend"] == [[x, 49.], [x, 225.]]
            assert row["display_bend"] == row["bend"]

        # Actual Tk dropdown command -> Engine preflight -> live 2D & T3D.
        chooser._phase6_menu.invoke(1)
        root.update_idletasks()
        root.update()
        if selected.get() != "V 型":
            from phase6_manufacturing_adapter import build_scene_payload_for_app
            from ae_engine.v_miter_factory_mother_check import _factory_original_shape
            from shapely.geometry import box
            payload = dict(build_scene_payload_for_app(designer, "tail"))
            payload["_use_committed_relief"] = False
            spec, _ctx = designer._part_spec_query_callback("tail", dict(payload))
            render = designer._scene_query_callback("tail", dict(payload))
            factory, width, height, _bends = _factory_original_shape(spec)
            removed = box(0., 0., width, height).difference(factory)
            components = ((removed,) if removed.geom_type == "Polygon"
                          else tuple(getattr(removed, "geoms", ())))
            from ae_engine.sheetmetal_drawing import LinePrimitive
            def bend_rows(scene):
                return tuple(sorted((
                    tuple(round(float(v), 7) for v in (
                        p.p1.x, p.p1.y, p.p2.x, p.p2.y
                    )) for p in scene.primitives
                    if isinstance(p, LinePrimitive) and p.layer == "BEND"
                )))
            solved = _real_resolved_tail(designer)
            raw_bends, solved_bends = bend_rows(render.scene), bend_rows(solved.scene)
            pytest.fail(
                f"Native V refused: {designer.settings_status_var.get()}"
                f"; raw_bounds={render.material.bounds};"
                f" source_bends={raw_bends}; resolved_bends={solved_bends};"
                f" exact_source_bends={tuple(repr(row) for row in render.scene.primitives if isinstance(row, LinePrimitive) and row.layer == 'BEND')};"
                f" exact_resolved_bends={tuple(repr(row) for row in solved.scene.primitives if isinstance(row, LinePrimitive) and row.layer == 'BEND')};"
                f" removed_components={tuple((v.bounds,round(v.area,5)) for v in components)}"
            )
        assert selected.get() == "V 型"
        assert designer._phase6_input_snapshot[api.TAIL_LOWER_V_SNAPSHOT_KEY] == "v90"
        with_v = _real_resolved_tail(designer)
        flat_source = api.project_operator_tail_lower_v_2d_render(
            live_spec, live_raw, choice="v90", resolved_render_data=original,
        )
        assert with_v.scene.primitives == flat_source.scene.primitives
        assert with_v.fold_guides == flat_source.fold_guides
        assert flat_source.fold_guides == live_raw.fold_guides
        assert with_v.material.symmetric_difference(flat_source.material).area < 1e-7
        assert flat_source.metadata["tail_lower_v_2d_only"] is True
        _assert_same_holes(original, with_v)
        from ae_engine import v_miter_tail_full_t_no_ba as solid
        with monkeypatch.context() as patch:
            def unavailable(*args, **kwargs):
                raise AssertionError("CORNER_DATA_MUST_NOT_COMPUTE_FOLDED_MESH")

            patch.setattr(solid, "project_tail_v90_full_t_no_ba", unavailable)
            patch.setattr(designer, "_phase6_resolve_manufacturing_geometry", unavailable)
            from fold_designer_bridge import _phase6_corner_data_unfold_projection_for_key
            projection = _phase6_corner_data_unfold_projection_for_key(designer, "tail")
            assert projection.render_data.metadata["tail_lower_v_2d_only"] is True
            assert projection.render_data.scene.primitives == flat_source.scene.primitives
            _assert_same_holes(original, projection.render_data)
        # The Vault fixed 4x4 square uses the original sheet left/bottom
        # datum from Advanced Settings, not the stretched 48mm fold station.
        from ae_engine import ae
        from ae_engine.sheetmetal_drawing import PolylinePrimitive
        fixed = ae.VAULT_ENDCAP_FEATURE_POLICY
        expected_square = (
            fixed.square_hole_origin.x,
            fixed.square_hole_origin.y,
            fixed.square_hole_origin.x + fixed.square_hole_size.x,
            fixed.square_hole_origin.y + fixed.square_hole_size.y,
        )
        matching_square = [
            item for item in with_v.scene.primitives
            if isinstance(item, PolylinePrimitive)
            and item.layer == "CUTTING" and item.closed
            and len(item.points) == 4
            and all(abs(a-b) < 1e-7 for a,b in zip((
                min(pt.x for pt in item.points),
                min(pt.y for pt in item.points),
                max(pt.x for pt in item.points),
                max(pt.y for pt in item.points),
            ), expected_square))
        ]
        assert len(matching_square) == 1, (
            "VAULT_NATIVE_V48_FIXED_SQUARE_NOT_AT_SHEET_DATUM",
            expected_square,
        )
        assert with_v.metadata["tail_lower_v_preview_only"] is True
        visible_lines = api.project_operator_tail_lower_v_first_bend_options(
            live_spec, live_raw, active_v_render_data=with_v,
        )
        assert visible_lines["source_bends"] == source_lines["source_bends"]
        v_page = designer.settings_panel.render_context("tail")
        v_controls = v_page["extension_state"]
        for corner, x in (("bottom_left", 15.), ("bottom_right", 627.)):
            row = visible_lines[corner]["x"]
            assert row["bend"] == source_lines[corner]["x"]["bend"]
            assert row["display_bend"] == row["bend"]
            assert v_controls[
                "tail_lower_v_first_" + corner + "_widget"
            ]._phase6_menu.entrycget(1, "label") == row["label"]
            assert visible_lines[corner]["y"] == {
                **source_lines[corner]["y"],
                "display_bend": source_lines[corner]["y"]["bend"],
            }
        mesh = api.project_independent_part_view_mesh(
            "tail", with_v, x_profile=(), y_profile=(), thickness=2.,
        )
        assert mesh.triangles == api.tail_lower_v_preview_mesh(with_v)
        assert len(mesh.triangles) > 500
        if operator_first_axis is not None:
            # Real Tk Settings: each corner has a separate source-bound
            # finite BEND dropdown and an explicit commit control.
            page = designer.settings_panel.render_context("tail")
            extension = page["extension_state"]
            from phase6_manufacturing_adapter import build_scene_payload_for_app
            source = dict(build_scene_payload_for_app(designer, "tail"))
            source["_use_committed_relief"] = False
            spec, _ = designer._part_spec_query_callback("tail", source)
            raw = designer._scene_query_callback("tail", source)
            options = api.project_operator_tail_lower_v_first_bend_options(
                spec, raw, active_v_render_data=with_v,
            )
            for corner in ("bottom_left", "bottom_right"):
                var = extension["tail_lower_v_first_"+corner+"_var"]
                chooser_axis = extension["tail_lower_v_first_"+corner+"_widget"]
                assert chooser_axis.winfo_exists()
                assert var.get() == "未指定"
                # Invoke the REAL Tk dropdown, never bypass the button.
                chooser_axis._phase6_menu.invoke(
                    1 if operator_first_axis == "x" else 2
                )
                assert var.get() == options[corner][operator_first_axis]["label"]
            confirm = extension["tail_lower_v_first_confirm_widget"]
            assert confirm.winfo_exists()
            confirm.invoke()
            root.update_idletasks()
            root.update()
            saved_first = designer._phase6_input_snapshot[
                api.TAIL_LOWER_V_FIRST_BENDS_KEY
            ]
            assert saved_first["bottom_left"]["first"] == operator_first_axis
            assert saved_first["bottom_right"]["first"] == operator_first_axis
            with_v = _real_resolved_tail(designer)
            assert (with_v.metadata["tail_lower_v_operator_first_axis"]
                    == operator_first_axis)
            assert api.tail_lower_v_first_stage_mesh(with_v)
            assert api.tail_lower_v_preview_mesh(with_v)
        else:
            assert with_v.metadata["tail_lower_v_operator_first_axis"] is None
            assert api.tail_lower_v_first_stage_mesh(with_v) is None

        # Invoke WHD's actual main toolbar Save As and Open buttons.
        main.project_save_as_button.invoke()
        assert destination.is_file()
        saved = read_project(destination)["snapshot"]
        assert saved[api.TAIL_LOWER_V_SNAPSHOT_KEY] == "v90"
        assert feature in saved["part_features"]["tail"]
        if operator_first_axis is None:
            assert api.TAIL_LOWER_V_FIRST_BENDS_KEY not in saved
        else:
            assert saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY][
                "bottom_left"
            ]["first"] == operator_first_axis
            assert saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY][
                "bottom_right"
            ]["first"] == operator_first_axis

        # A completely new Main / Designer, with no pre-existing input
        # snapshot, must preserve the committed V source on ordinary Open.
        if not family_switch:
            old_bytes = destination.read_bytes()
            fresh_root = tk.Toplevel(root)
            fresh_root.withdraw()
            try:
                fresh = gui.BoxCalculatorGUI(fresh_root)
                fresh.load_phase6_project(destination, open_designer=False)
                fresh_d = fresh.open_original_fold_designer()
                root.update_idletasks()
                root.update()
                _, fresh_selected = _real_tail_selector(fresh_d)
                assert fresh_selected.get() == "V 型"
                assert fresh_d._phase6_input_snapshot[api.TAIL_LOWER_V_SNAPSHOT_KEY] == "v90"
                assert fresh_d._phase6_input_snapshot.get(api.TAIL_LOWER_V_FIRST_BENDS_KEY) == saved.get(api.TAIL_LOWER_V_FIRST_BENDS_KEY)
                assert _real_resolved_tail(fresh_d).material.symmetric_difference(with_v.material).area < 1e-7
                assert destination.read_bytes() == old_bytes
                if operator_first_axis is None:
                    # Operator explicitly marks the Factory square, then opens
                    # the saved file in a *second* completely fresh Main.
                    from phase6_manufacturing_adapter import (
                        build_manufacturing_request, build_scene_payload_for_app,
                        operator_finished_dimensions_for_app,
                    )
                    marking_key = api.TAIL_LOWER_V_SQUARE_MARKING_KEY
                    marker_id = "WHD_VAULT_ENDCAP_FACTORY_SQUARE_V1"
                    mark_button = fresh_d.settings_panel.render_context("tail")["extension_state"]["tail_v_square_marking_widget"]
                    mark_button.invoke()
                    root.update_idletasks()
                    root.update()
                    marked = tmp_path / "marked-fresh-open.p6fold"
                    with monkeypatch.context() as files:
                        files.setattr(filedialog, "asksaveasfilename", lambda **kw: str(marked))
                        fresh.project_save_as_button.invoke()
                    saved_marked = read_project(marked)["snapshot"]
                    assert saved_marked[marking_key] == fresh_d._phase6_input_snapshot[marking_key]
                    marked_bytes = marked.read_bytes()
                    cold_root = tk.Toplevel(root)
                    cold_root.withdraw()
                    try:
                        cold = gui.BoxCalculatorGUI(cold_root)
                        cold.load_phase6_project(marked, open_designer=False)
                        cold_d = cold.open_original_fold_designer()
                        root.update_idletasks()
                        root.update()
                        _, cold_selected = _real_tail_selector(cold_d)
                        assert cold_selected.get() == "V 型"
                        assert cold_d._phase6_input_snapshot[marking_key] == saved_marked[marking_key]
                        request = build_manufacturing_request(
                            cold_d, scene_payload_builder=lambda k: build_scene_payload_for_app(cold_d, k),
                            render_data_provider=cold_d._scene_query_callback,
                            part_spec_provider=cold_d._part_spec_query_callback,
                            finished_dimensions_provider=lambda k=None: operator_finished_dimensions_for_app(cold_d, k),
                        )
                        flat = api.resolve_saved_operator_tail_v_2d_preview(request)
                        mark, = tuple(q for q in flat.scene.primitives if getattr(q, "semantic_id", None) == marker_id)
                        region = Polygon([(v.x, v.y) for v in mark.points])
                        assert mark.layer == "MARKING" and region.area == 16.
                        assert flat.material.intersection(region).area == 16.
                        folded = _real_resolved_tail(cold_d)
                        assert folded.material.intersection(region).area == 16.
                        assert folded.scene.primitives == flat.scene.primitives
                        assert folded.fold_guides == flat.fold_guides == flat_source.fold_guides
                        assert marked.read_bytes() == marked_bytes
                        # Loading the actual older unmarked saved file must
                        # clear the previous project's square receipt.
                        cold.load_phase6_project(destination, open_designer=False)
                        root.update_idletasks()
                        root.update()
                        assert marking_key not in cold._phase6_input_snapshot
                        assert marking_key not in cold.fold_designer_app._phase6_input_snapshot
                        assert destination.read_bytes() == old_bytes
                    finally:
                        cold_root.destroy()
            finally:
                fresh_root.destroy()

        main.project_open_button.invoke()
        root.update_idletasks()
        root.update()
        reopened = main.fold_designer_app or main.open_original_fold_designer()
        chooser2, selected2 = _real_tail_selector(reopened)
        assert selected2.get() == "V 型"
        reloaded_v = _real_resolved_tail(reopened)
        assert reloaded_v.metadata["tail_lower_v_operator_first_axis"] == operator_first_axis
        assert reloaded_v.scene.primitives == flat_source.scene.primitives
        assert reloaded_v.fold_guides == flat_source.fold_guides
        meta = reloaded_v.metadata
        assert meta["tail_lower_v_nominal_inside_edge_max_error_mm"] < 1e-8
        off_axis = meta["tail_lower_v_nominal_second_off_axis_segments_uv"]
        if operator_first_axis == "y":
            assert sum(row[2] for row in off_axis) == pytest.approx(96.)
            assert all(row[3] == pytest.approx(90.) for row in off_axis)
        else:
            assert not off_axis
        if operator_first_axis is None:
            assert api.tail_lower_v_first_stage_mesh(reloaded_v) is None
        else:
            assert api.tail_lower_v_first_stage_mesh(reloaded_v) == (
                api.tail_lower_v_first_stage_mesh(with_v)
            )
        _assert_same_holes(with_v, reloaded_v)
        from ae_engine.sheetmetal_drawing import PolylinePrimitive
        def exact_cut_points(scene):
            return [
                tuple((round(p.x, 7), round(p.y, 7)) for p in primitive.points)
                for primitive in scene.primitives
                if isinstance(primitive, PolylinePrimitive)
                and primitive.semantic_id == "OUTER_BOUNDARY"
                and primitive.layer == "CUTTING"
            ]
        before_cut = exact_cut_points(flat_source.scene)
        after_cut = exact_cut_points(reloaded_v.scene)
        assert len(before_cut) == len(after_cut) == 1
        assert set(before_cut[0]) == set(after_cut[0])
        assert reloaded_v.material.symmetric_difference(flat_source.material).area < 1e-7
        pts = set(after_cut[0])
        x1 = round(flat_source.material.bounds[2], 7)
        assert {(0., 33.), (15., 48.), (0., 63.),
                (x1, 33.), (x1-15., 48.), (x1, 63.)} <= pts
        print("WHD_NATIVE_V_REOPEN_2D",len(after_cut[0]),len(_material_holes(reloaded_v)),
              flat_source.material.bounds,root.tk.call("info","patchlevel"),flush=True)
        reopened_page = reopened.settings_panel.render_context("tail")
        reopened_controls = reopened_page["extension_state"]
        assert reopened_controls[
            "tail_lower_v_first_bottom_left_widget"
        ]._phase6_menu.entrycget(1, "label") == visible_lines[
            "bottom_left"
        ]["x"]["label"]
        assert reloaded_v.material.symmetric_difference(with_v.material).area < 1e-5
        assert api.project_independent_part_view_mesh(
            "tail", reloaded_v, x_profile=(), y_profile=(), thickness=2.,
        ).triangles == api.tail_lower_v_preview_mesh(reloaded_v)

        if operator_first_axis == "x":
            # Reproduce the real GUI Workspace selection: retained project
            # Tail V/X-X is dormant while only Body/Head are canonical.
            before_exclusion = reopened._phase6_resolve_manufacturing_geometry()
            unchanged = {
                key: before_exclusion.part(key).render_data.material
                for key in ("box_body", "head")
            }
            assert reopened.remove_part("tail")
            root.update_idletasks()
            root.update()
            assert set(reopened.designer_workspace.available_parts) == {
                "box_body", "head"
            }
            assert api.TAIL_LOWER_V_SNAPSHOT_KEY in dict(
                reopened._phase6_input_snapshot
            )
            dormant = reopened._phase6_resolve_manufacturing_geometry()
            assert {part.part_key for part in dormant.parts} == {
                "box_body", "head"
            }
            with pytest.raises(KeyError, match="tail"):
                dormant.part("tail")
            for key in ("box_body", "head"):
                assert dormant.part(key).render_data.material.symmetric_difference(
                    unchanged[key]
                ).area < 1e-5
            main.project_save_as_button.invoke()
            dormant_saved = read_project(destination)["snapshot"]
            assert set(dormant_saved["existing_parts"]) == {
                "box_body", "head"
            }
            assert dormant_saved[api.TAIL_LOWER_V_SNAPSHOT_KEY] == "v90"
            assert dormant_saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY] == saved_first
            assert feature in dormant_saved["part_features"]["tail"]
            main.project_open_button.invoke()
            root.update_idletasks()
            root.update()
            reopened = main.fold_designer_app or main.open_original_fold_designer()
            assert set(reopened.designer_workspace.available_parts) == {
                "box_body", "head"
            }
            # The canonical workspace (not a potentially stale input mirror)
            # must survive a second native Save As without resurrecting Tail.
            main.project_save_as_button.invoke()
            reopened_saved = read_project(destination)["snapshot"]
            assert set(reopened_saved["existing_parts"]) == {
                "box_body", "head"
            }
            assert reopened_saved[api.TAIL_LOWER_V_SNAPSHOT_KEY] == "v90"
            assert reopened_saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY] == saved_first
            assert reopened._phase6_input_snapshot[
                api.TAIL_LOWER_V_SNAPSHOT_KEY
            ] == "v90"
            assert reopened._phase6_input_snapshot[
                api.TAIL_LOWER_V_FIRST_BENDS_KEY
            ] == saved_first
            reopened.add_part("tail")
            root.update_idletasks()
            root.update()
            assert "tail" in reopened.designer_workspace.available_parts
            chooser2, selected2 = _real_tail_selector(reopened)
            restored_v = _real_resolved_tail(reopened)
            assert selected2.get() == "V 型"
            assert restored_v.metadata["tail_lower_v_operator_first_axis"] == "x"
            assert restored_v.material.symmetric_difference(
                reloaded_v.material
            ).area < 1e-5
            _assert_same_holes(reloaded_v, restored_v)
            assert api.tail_lower_v_first_stage_mesh(restored_v) == (
                api.tail_lower_v_first_stage_mesh(reloaded_v)
            )
            with pytest.raises(ValueError, match="禁止加工|尚未核准"):
                api.reject_tail_lower_v_preview_for_dxf(restored_v)
            with pytest.raises(ValueError, match="禁止加工|尚未核准"):
                api.save_part_render_data_dxf(
                    restored_v, tmp_path / "active-v-forbidden.dxf",
                )
            assert not (tmp_path / "active-v-forbidden.dxf").exists()

        if family_switch:
            # Independent fourth case: do NOT skip the original X-case
            # V -> original assertions when Vault reentry rejects a stale source.
            assert operator_first_axis == "x"
            # Exercise the REAL baseline-model Tk menu, not a rewritten
            # snapshot or a mocked provider. The old Vault V/X-X is dormant
            # in the Receiving family even though canonical Tail stays active.
            family_menu = reopened.baseline_model_combo._phase6_menu
            def choose_family(name):
                index = next(
                    i for i in range(family_menu.index("end") + 1)
                    if name in str(family_menu.entrycget(i, "label"))
                )
                family_menu.invoke(index)
                root.update_idletasks()
                root.update()

            choose_family("受電箱")
            assert reopened.baseline_model_var.get() == "受電箱"
            assert "tail" in reopened.designer_workspace.available_parts
            receiving = reopened._phase6_resolve_manufacturing_geometry()
            assert {"box_body", "head", "tail"}.issubset(
                {part.part_key for part in receiving.parts}
            )
            receiving_tail = receiving.part("tail").render_data
            assert not (receiving_tail.metadata or {}).get(
                "tail_lower_v_preview_only", False
            )
            assert api.tail_lower_v_preview_mesh(receiving_tail) is None
            assert reopened._phase6_input_snapshot[
                api.TAIL_LOWER_V_SNAPSHOT_KEY
            ] == "v90"
            assert reopened._phase6_input_snapshot[
                api.TAIL_LOWER_V_FIRST_BENDS_KEY
            ] == saved_first
            receiving_dxf = tmp_path / "receiving-tail-with-dormant-v.dxf"
            api.save_part_render_data_dxf(
                receiving_tail, receiving_dxf, verify_reopen=True,
            )
            assert receiving_dxf.is_file()
            main.project_save_as_button.invoke()
            receiving_saved = read_project(destination)["snapshot"]
            assert receiving_saved[api.TAIL_LOWER_V_SNAPSHOT_KEY] == "v90"
            assert receiving_saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY] == saved_first
            main.project_open_button.invoke()
            root.update_idletasks()
            root.update()
            reopened = main.fold_designer_app or main.open_original_fold_designer()
            assert reopened.baseline_model_var.get() == "受電箱"
            reloaded_receiving = reopened._phase6_resolve_manufacturing_geometry()
            assert reloaded_receiving.part("tail").render_data.metadata.get(
                "tail_lower_v_preview_only"
            ) is not True
            assert reopened._phase6_input_snapshot[
                api.TAIL_LOWER_V_FIRST_BENDS_KEY
            ] == saved_first

            # Reenter Vault through the same native selector. Original
            # source/first-bend guards must still run; no synthetic fallback.
            family_menu = reopened.baseline_model_combo._phase6_menu
            choose_family("金庫型")
            assert reopened.baseline_model_var.get() == "金庫型"
            from ae_engine.sheetmetal_geometry_core import GeometryError
            with pytest.raises(GeometryError) as rejected:
                _real_resolved_tail(reopened)
            assert str(rejected.value) == (
                "V_MITER_LOWER_CUTTING_CONFLICTS_WITH_ORIGINAL_HOLE"
            )
            # The exact source conflict leaves the operator's V/X-X
            # identity untouched; do not fabricate an approved Tail.
            assert reopened._phase6_input_snapshot[
                api.TAIL_LOWER_V_SNAPSHOT_KEY
            ] == "v90"
            assert reopened._phase6_input_snapshot[
                api.TAIL_LOWER_V_FIRST_BENDS_KEY
            ] == saved_first

        if not family_switch:
            chooser2._phase6_menu.invoke(0)
            root.update_idletasks()
            root.update()
            assert selected2.get() == "原樣"
            assert api.TAIL_LOWER_V_SNAPSHOT_KEY not in reopened._phase6_input_snapshot
            assert api.TAIL_LOWER_V_FIRST_BENDS_KEY not in reopened._phase6_input_snapshot
            restored = _real_resolved_tail(reopened)
            _assert_same_holes(original, restored)
            assert restored.material.symmetric_difference(original.material).area < 1e-5
            assert api.tail_lower_v_preview_mesh(restored) is None
            original_again = reopened.settings_panel.render_context("tail")
            for corner in ("bottom_left", "bottom_right"):
                assert original_again["extension_state"][
                    "tail_lower_v_first_" + corner + "_widget"
                ]._phase6_menu.entrycget(1, "label") == source_lines[
                    corner
                ]["x"]["label"]
    finally:
        root.destroy()


def test_actual_vault_tail_asymmetric_x_editor_owns_cutting_and_v_reload(tmp_path,monkeypatch):
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        pytest.skip("native WHD GUI requires a real Tk/Xvfb display")
    from ae_engine.v_miter_factory_mother_check import _factory_original_shape
    from ae_engine.sheetmetal_drawing import PolylinePrimitive
    from phase6_manufacturing_adapter import build_scene_payload_for_app
    root=tk.Tk();root.withdraw();path=tmp_path/"asymmetric-tail.p6fold"
    try:
        monkeypatch.setattr(messagebox,"showerror",lambda title,message,**kw:pytest.fail(f"{title}: {message}"))
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(path))
        main=gui.BoxCalculatorGUI(root);main.baseline_var.set("\u91d1\u5eab\u578b")
        main.w_var.set("545");main.h_var.set("600");main.d_var.set("180");main.t_var.set("1.5")
        main._apply_existing_parts_from_fold_workspace(["box_body","head","tail"])
        d=main.open_original_fold_designer();d.activate_part("tail");root.update()
        editor=d.bend_ui
        for axis,edits in [("X",{"yl1":14.,"yr1":17.}),("Y",{"ybottom1":48.})]:
            editor.nb.select(editor.tabs.index(axis));root.update();editor.on_tab(None);editor.render()
            candidate=[dict(row) for row in editor.get_active_dict()[axis]]
            for row in candidate:
                if row.get("phase6_key") in edits:row["len"]=edits[row["phase6_key"]]
            display=api.project_operator_fold_editor_display_rows(candidate,d.state.phase6_thickness)
            for i,row in enumerate(candidate):
                if row.get("phase6_key") in edits:editor.controls[i]["len"].set(str(display[i]["len"]))
            editor.save();d._save_current_part(notify=False);root.update()
        def source(designer):
            payload=dict(build_scene_payload_for_app(designer,"tail"));payload["_use_committed_relief"]=False
            spec,_=designer._part_spec_query_callback("tail",payload)
            raw=designer._scene_query_callback("tail",payload)
            mother,_,_,_=_factory_original_shape(spec)
            stock,=tuple(p for p in raw.scene.primitives if isinstance(p,PolylinePrimitive)
                         and p.layer=="CUTTING" and p.semantic_id=="OUTER_BOUNDARY")
            assert Polygon([(q.x,q.y) for q in stock.points]).symmetric_difference(mother).area < 1e-7
            return spec,raw
        spec,raw=source(d)
        assert spec.fold_left != spec.fold_right
        assert spec.fold_left != 15. and spec.fold_right != 15.
        assert spec.fold_bottom==pytest.approx(48.)
        chooser,_=_real_tail_selector(d);chooser._phase6_menu.invoke(1);root.update()
        assert d._phase6_input_snapshot[api.TAIL_LOWER_V_SNAPSHOT_KEY]=="v90"
        first=_real_resolved_tail(d)
        assert first.fold_guides==raw.fold_guides
        main.project_save_as_button.invoke();original_bytes=path.read_bytes()
        main.load_phase6_project(path,open_designer=True);root.update()
        d=main.fold_designer_app;d.activate_part("tail");root.update()
        reopened_spec,reopened_raw=source(d)
        assert (reopened_spec.fold_left,reopened_spec.fold_right)==(spec.fold_left,spec.fold_right)
        assert reopened_raw.scene.primitives==raw.scene.primitives
        reopened=_real_resolved_tail(d)
        assert reopened.scene.primitives==first.scene.primitives
        assert reopened.fold_guides==first.fold_guides
        assert path.read_bytes()==original_bytes
        with pytest.raises(ValueError):api.reject_tail_lower_v_preview_for_dxf(reopened)
    finally:root.destroy()
