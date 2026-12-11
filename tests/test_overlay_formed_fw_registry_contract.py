# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
import tkinter as tk

import pytest
from shapely.geometry import box

FIXTURE = Path(__file__).with_name("fixtures") / "vault_overlay_w400_t2_fw25.p6fold"


def _edge_span(material, *, high: bool):
    minx, miny, maxx, maxy = map(float, material.bounds)
    eps = 0.5
    band = (
        box(minx - 1.0, maxy - eps, maxx + 1.0, maxy)
        if high
        else box(minx - 1.0, miny, maxx + 1.0, miny + eps)
    )
    section = material.intersection(band)
    sx0, _sy0, sx1, _sy1 = map(float, section.bounds)
    return sx0 - minx, maxx - sx1, sx1 - sx0


def _destroy(app, root):
    try:
        win = getattr(app, "fold_designer_window", None)
        if win is not None and win.winfo_exists():
            win.destroy()
    except Exception:
        pass
    try:
        root.destroy()
    except tk.TclError:
        pass


def test_overlay_registry_declares_standard_material_geometry_inputs():
    from ae_engine.certified_relief_registry import load_external_relief_rule_records

    records = load_external_relief_rule_records()
    overlay = next(row for row in records if row["rule_id"] == "ENDCAP_TOP_OVERLAY_STANDARD_V1")
    assert overlay["revision"] == 4
    assert "x_flat" in overlay["preconditions"]
    assert overlay["geometry_inputs"] == [
        "BOX_BODY_FORMED_FW",
        "ENDCAP_SIDE_FOLD", "ENDCAP_FW", "ENDCAP_YTOP1", "SHEET_THICKNESS",
    ]
    assert overlay["standard_ref"] == "ENDCAP_TOP_STANDARD_V1"
    assert overlay["dimension_space"] == "MATERIAL"
    assert overlay["formula"]["primary_u"] == "mating_width"
    assert overlay["formula"]["primary_v"] == "ytop1 + FW - T"
    assert overlay["formula"]["secondary_u"] == "side_fold"
    assert overlay["formula"]["secondary_depth"] == "T"


def test_real_overlay_project_rejects_stale_committed_cache_and_rebuilds_standard_material_relief():
    import gui

    root = tk.Tk(); root.withdraw()
    app = gui.BoxCalculatorGUI(root)
    try:
        app.load_phase6_project(FIXTURE, open_designer=False)
        val = app.get_float_values()
        # The historical fixture contains an old committed relief signature.
        # Graph/rule revision mismatch must reject committed replay. Before
        # the certified solve, the draft has flat stock but retains the legacy
        # provisional 40 mm trim on each side; it is not manufacturing relief.
        for part_key, is_tail in (("head", False), ("tail", True)):
            spec = app._end_cap_part_spec(val, is_tail=is_tail)
            assert spec.resolved_assembly_relief_cuts == ()
            render = app._authoritative_render_data(
                spec, app._manufacturing_context(draw_stock=False)
            )
            top = _edge_span(render.material, high=(part_key == "tail"))
            x0, _, x1, _ = render.material.bounds
            assert x1 - x0 == pytest.approx(400.0)
            assert not any(guide.axis == "x" for guide in render.fold_guides)
            assert top == pytest.approx((40.0, 40.0, 320.0))
    finally:
        _destroy(app, root)


def test_overlay_3d_solver_uses_certified_standard_material_rule_and_zero_illegal_penetration():
    import gui
    import fold_designer_bridge as bridge

    root = tk.Tk(); root.withdraw()
    app = gui.BoxCalculatorGUI(root)
    try:
        app.load_phase6_project(FIXTURE, open_designer=False)
        designer = app.open_original_fold_designer()
        designer.preview_3d_enabled = False
        designer._phase6_3d_display_mode = "assembly"
        bundle = bridge._phase6_final_scene_adapter(designer).query_assembly_render_data()
        assert dict(getattr(designer, "_phase6_last_relief_errors", {}) or {}) == {}
        assert bundle.assembly_parts
        rendered_by_part = {part.part_key: part.render_data for part in bundle.assembly_parts}
        for part_key in ("head", "tail"):
            # Once certified, verify the actual CUTTING edge, not only the
            # registry's rule/measurement or the raw legacy draft.
            render = rendered_by_part[part_key]
            assert not any(guide.axis == "x" for guide in render.fold_guides)
            assert _edge_span(render.material, high=(part_key == "tail")) == pytest.approx(
                (29.0, 29.0, 342.0)
            )
            solution = designer._phase6_last_relief_solutions[part_key]
            assert solution.verified is True
            assert solution.trust_level == "CERTIFIED"
            assert solution.rule_id == "ENDCAP_TOP_OVERLAY_STANDARD_V1"
            assert solution.rule_revision == 4
            # This exact saved T2 case has no remaining non-coplanar crossings.
            assert solution.shadow_validation["verified"] is True
            assert solution.shadow_validation["residual_pair_count"] == 0
            assert solution.shadow_validation["geometry_inputs"] == [
                "BOX_BODY_FORMED_FW", "ENDCAP_SIDE_FOLD", "ENDCAP_FW", "ENDCAP_YTOP1", "SHEET_THICKNESS",
            ]
            assert solution.shadow_validation["geometry_evidence"]["owner"] == "RESOLVED_ASSEMBLY_GRAPH"
            assert [r.measurement.primary_u for r in solution.corner_reliefs] == pytest.approx([29.0, 29.0])
            assert [r.measurement.primary_v for r in solution.corner_reliefs] == pytest.approx([39.0, 39.0])
            assert [r.measurement.secondary_u for r in solution.corner_reliefs] == pytest.approx([0.0, 0.0])
            assert [r.measurement.secondary_depth for r in solution.corner_reliefs] == pytest.approx([2.0, 2.0])
            traces = designer._phase6_last_resolved_manufacturing_geometry.relief_rules_for(part_key)
            assert traces
            assert all(trace.revision == 4 for trace in traces)
            assert all(trace.geometry_inputs == (
                "BOX_BODY_FORMED_FW", "ENDCAP_SIDE_FOLD", "ENDCAP_FW", "ENDCAP_YTOP1", "SHEET_THICKNESS",
            ) for trace in traces)
            assert all(trace.geometry_evidence["owner"] == "RESOLVED_ASSEMBLY_GRAPH" for trace in traces)
    finally:
        _destroy(app, root)
