# -*- coding: utf-8 -*-
"""End-to-end registry-driven acceptance matrix for cabinet Assembly Intents.

The parametrization comes directly from the active Certified Relief Registry.
Adding a new certified Assembly Intent therefore adds a required GUI/2D/3D/
save-reload acceptance case automatically.
"""
from __future__ import annotations

from dataclasses import asdict
import json
import time
import tkinter as tk

import pytest

from ae_engine.certified_relief_registry import (
    CertifiedReliefStatus,
    registered_certified_relief_rules,
)


def _registered_certified_intents():
    active = {CertifiedReliefStatus.CERTIFIED, CertifiedReliefStatus.CERTIFIED_FROM_3D}
    return tuple(sorted(
        {
            rule.assembly_intent
            for rule in registered_certified_relief_rules()
            if rule.status in active and rule.assembly_intent is not None
        },
        key=lambda item: item.value,
    ))


REGISTERED_CERTIFIED_INTENTS = _registered_certified_intents()


def _destroy(app, root):
    try:
        window = getattr(app, "fold_designer_window", None)
        if window is not None and window.winfo_exists():
            window.destroy()
    except Exception:
        pass
    try:
        root.destroy()
    except tk.TclError:
        pass


@pytest.fixture(scope="module")
def _live_tk_anchor_for_matrix():
    """Keep one real Windows Tcl/Tk interpreter throughout the GUI matrix.

    Each test creates two distinct Toplevel windows and two fresh application
    hosts. All windows are closed after their real 2D/3D/Save→Reload checks.
    The hidden anchor alone survives until every certified case completes.
    """
    anchor = tk.Tk()
    anchor.withdraw()
    try:
        yield anchor
    finally:
        anchor.destroy()


@pytest.mark.parametrize("intent", REGISTERED_CERTIFIED_INTENTS, ids=lambda item: item.value)
def test_registered_assembly_intent_gui_2d_3d_collision_and_reload_matrix(
    intent, tmp_path, record_property, _live_tk_anchor_for_matrix,
):
    import fold_designer_bridge as bridge
    import gui

    assert _live_tk_anchor_for_matrix.winfo_exists()
    root = tk.Toplevel(_live_tk_anchor_for_matrix); root.withdraw()
    # Tk variables and every Toplevel share the long-lived interpreter,
    # while the actual GUI hosts own independent state and window lifecycles.
    assert root is not _live_tk_anchor_for_matrix
    # Host two genuinely separate Tk windows in the SAME live interpreter.
    # Windows runners can lose init.tcl/menu.tcl on repeated Tk() creation,
    # even while another interpreter is alive. A new Toplevel + fresh GUI
    # owner still tests real independent editing and Save→Reload sessions.
    root2 = tk.Toplevel(_live_tk_anchor_for_matrix); root2.withdraw()
    app = gui.BoxCalculatorGUI(root)
    save_path = tmp_path / f"assembly-{intent.value}.p6fold"
    try:
        # #1796: measure the real Tk owner's authoritative Scheduler, not
        # just the 2D/3D result. No machine-specific wall-time SLA is imposed.
        scheduler = app._phase6_update_scheduler
        app._flush_phase6_authoritative_state()
        before = scheduler.metrics_snapshot()
        started = time.perf_counter()
        app._set_box_assembly_type(
            intent, recalculate=True, notify_designer=False, reset_bottom_defaults=False
        )
        app._flush_phase6_authoritative_state()
        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        after = scheduler.metrics_snapshot()
        deltas = {key: after[key] - before[key] for key in before}
        record_property("issue1796_assembly_intent_scheduler", repr({
            "intent": intent.value, "metrics": deltas, "wall_ms": elapsed_ms,
        }))
        assert deltas["calculation_flushes"] <= 1, (intent, deltas)
        assert scheduler.dirty == set(), (intent, scheduler.dirty)
        assert scheduler._after_job is None, intent
        assert app._current_box_assembly_type() is intent

        designer = app.open_original_fold_designer()
        designer.preview_3d_enabled = False
        designer._phase6_3d_display_mode = "assembly"
        bundle = bridge._phase6_final_scene_adapter(designer).query_assembly_render_data()

        relief_errors = dict(getattr(designer, "_phase6_last_relief_errors", {}) or {})
        solutions = dict(getattr(designer, "_phase6_last_relief_solutions", {}) or {})
        if relief_errors and intent.value == "OVERLAY":
            from phase6_manufacturing_adapter import operator_finished_dimensions_for_app

            def source_row(part):
                data = part.render_data
                return {
                    "part": part.part_key,
                    "placement": part.placement,
                    "offset": part.offset,
                    "x_profile": part.x_profile,
                    "y_profile": part.y_profile,
                    "material_wkb": data.material.wkb_hex,
                    "fold_guides": [asdict(guide) for guide in data.fold_guides],
                }

            # Print only this repository test's failed geometry. Capture the
            # original cap render and resolved body before making any change.
            print("WHD_RELIEF_GUI_FAILURE=", json.dumps({
                "intent": intent.value,
                "dimensions": operator_finished_dimensions_for_app(designer),
                "settings_t": designer._settings_values.get("t"),
                "snapshot_t": designer._phase6_input_snapshot.get("t"),
                "sources": [
                    source_row(part) for part in bundle.assembly_parts
                    if part.part_key == "box_body"
                ] + [source_row(part) for part in bundle.interference_probe_parts],
                "solutions": {
                    key: {
                        "shadow": solution.shadow_validation,
                        "residual": asdict(solution.residual_projection)
                        if solution.residual_projection is not None else None,
                        "material_wkb": solution.solved_render_data.material.wkb_hex,
                        "fold_guides": [
                            asdict(guide) for guide in solution.solved_render_data.fold_guides
                        ],
                    }
                    for key, solution in solutions.items()
                },
            }, ensure_ascii=False, default=repr, sort_keys=True))
        assert relief_errors == {}
        assert set(solutions) >= {"head", "tail"}
        for key in ("head", "tail"):
            solution = solutions[key]
            assert solution.rule_id
            assert int(solution.rule_revision) >= 1
            assert solution.trust_level in {
                CertifiedReliefStatus.CERTIFIED.value,
                CertifiedReliefStatus.CERTIFIED_FROM_3D.value,
                CertifiedReliefStatus.ENGINE_CONFLICT.value,
            }
        assert {part.part_key for part in bundle.interference_probe_parts} >= {"head", "tail"}

        assembly_by_key = {part.part_key: part.render_data for part in bundle.assembly_parts}
        # Resolving an assembly for display is intentionally read-only. The
        # primary GUI's persisted independent PartSpec is only the *pre-solve*
        # source until a normal editor transition publishes certified relief.
        # Compare only material from the SAME committed assembly state.
        expected_material = {}
        for key, is_tail in (("head", False), ("tail", True)):
            designer.activate_part(key)  # normal UI transition/publish
            val = app.get_float_values()
            spec = app._end_cap_part_spec(val, is_tail=is_tail)
            assert len(spec.resolved_assembly_relief_cuts) >= 2
            main_2d = app._authoritative_render_data(
                spec, app._manufacturing_context(draw_stock=False)
            )
            expected_material[key] = main_2d.material
            assert main_2d.material.symmetric_difference(assembly_by_key[key].material).area <= 1e-6
            single_3d = bridge._phase6_query_final_render_data(designer)
            assert single_3d.material.symmetric_difference(main_2d.material).area <= 1e-6

        # Pre-solve relief collision evidence is an OPT-IN diagnostic, not a
        # post-solve failure or a mandatory red overlay on the finished model.
        designer._phase6_3d_display_mode = "assembly"
        assert designer.assembly_show_interference_var.get() is False
        designer.assembly_show_interference_var.set(True)
        bridge._phase6_final_scene_adapter(designer).render_cutting_mesh()
        diagnostic = designer.final_scene_view.last_interference_diagnostic
        assert diagnostic.has_interference is True
        assert len(diagnostic.intersection_segments) > 0
        designer.assembly_show_interference_var.set(False)

        # Exercise the real GUI Save route (including its authoritative flush),
        # not just the lower-level persistence owner. Reload uses the GUI route.
        app.project_controller.set_project_path(save_path)
        assert app.save_phase6_project(_active_part_hint="box_body") == str(save_path)
        assert save_path.is_file()
        saved_relief = dict(getattr(app, "assembly_relief_state", {}) or {})
        saved_parts = dict(saved_relief.get("parts", {}) or {})
        for key in ("head", "tail"):
            assert saved_parts[key]["rule_id"] == solutions[key].rule_id
            assert int(saved_parts[key]["rule_revision"]) == int(solutions[key].rule_revision)
            assert saved_parts[key]["trust_level"] == solutions[key].trust_level
    finally:
        _destroy(app, root)

    # The original editor was destroyed, but this independently constructed
    # second host and its Tk window survived. The shared interpreter retains
    # its Tcl/Tk package resources across all certified-intent cases.
    assert root2.winfo_exists()
    assert _live_tk_anchor_for_matrix.winfo_exists()
    app2 = gui.BoxCalculatorGUI(root2)
    try:
        app2.load_phase6_project(save_path, open_designer=False)
        assert app2._current_box_assembly_type() is intent
        reloaded_parts = dict((app2.assembly_relief_state or {}).get("parts", {}) or {})
        for key in ("head", "tail"):
            assert reloaded_parts[key]["rule_id"] == solutions[key].rule_id
            assert int(reloaded_parts[key]["rule_revision"]) == int(solutions[key].rule_revision)
            assert reloaded_parts[key]["trust_level"] == solutions[key].trust_level
        val2 = app2.get_float_values()
        for key, is_tail in (("head", False), ("tail", True)):
            reloaded = app2._authoritative_render_data(
                app2._end_cap_part_spec(val2, is_tail=is_tail),
                app2._manufacturing_context(draw_stock=False),
            )
            assert reloaded.material.symmetric_difference(expected_material[key]).area <= 1e-6
    finally:
        _destroy(app2, root2)
