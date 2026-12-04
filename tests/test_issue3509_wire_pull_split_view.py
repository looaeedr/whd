"""Headless smoke for the same Engine Scene consumed by the Main 2D panel."""
from dataclasses import replace
import os
from pathlib import Path

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from gui_modules.application.wire_pull_split_controls import WirePullSplitControls


OPENINGS = (
    ("view-slice-a", (45.0, 270.0, 75.0, 320.0)),
    ("view-slice-b", (85.0, 270.0, 105.0, 320.0)),
)


def _source():
    spec = WirePullBoxSpec(637.0, 411.0, 223.0, 3.0)
    options = replace(
        api.wire_pull_default_hole_options(), fixed=False, seal=False, anchor=False,
    )
    anchor = FeatureAnchor.ABSOLUTE_FINISHED_FACE
    hole = CircleFeature(8.0, anchor, Vec2(132.5, 125.5))
    mark = CircleFeature(2.0, anchor, Vec2(175.0, 200.0), layer="MARKING")
    base = api.propose_wire_pull_holes(
        spec, options, manual=(("box_body", (hole, mark)),),
    )
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400.0, 150.0, 500.0, 210.0),
        manual=base.manual, overrides=base.overrides,
        additions=base.additions, removed=base.removed, sizes=base.sizes,
    )
    return spec, api.build_wire_pull_project_snapshot(spec, proposal)


def _panel_for(render_data, spec):
    controls = object.__new__(WirePullSplitControls)
    controls.figure = Figure(figsize=(4.5, 3.3), dpi=90)
    controls.canvas = FigureCanvasAgg(controls.figure)
    controls.axis = controls.figure.add_subplot(111)
    controls.opening_artists = {}
    face = next(
        face for face in api.resolve_standard_cabinet_topology(spec)
        .part("box_body").mounting_faces if face.face_id == "left"
    )
    return controls, face.flat_bounds


def test_main_2d_panel_plots_exact_engine_scene_and_split_ids(tmp_path):
    spec, base = _source()
    candidate = api.edit_wire_pull_left_split_openings_source(
        base, identity=("box_body", "left"), openings=OPENINGS,
        expected_snapshot=base,
    )
    proposal, _renders = api.restore_wire_pull_project_snapshot(candidate)
    result = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=candidate),
    )
    render = result.geometry.part("box_body").render_data
    controls, face_bounds = _panel_for(render, spec)
    controls._draw_engine_scene(
        render, face_bounds, api.project_wire_pull_left_split_openings(candidate),
    )
    controls.canvas.draw()

    assert controls._render_data is render
    assert controls._scene_primitives == tuple(render.scene.primitives)
    assert set(controls.opening_artists) == {"view-slice-a", "view-slice-b"}
    assert tuple(controls.opening_artists["view-slice-a"].get_xdata()) == (
        45.0, 75.0, 75.0, 45.0, 45.0,
    )
    assert tuple(controls.opening_artists["view-slice-b"].get_ydata()) == (
        270.0, 270.0, 320.0, 320.0, 270.0,
    )
    assert any(item.layer == "BEND" for item in controls._scene_primitives)
    assert any(item.layer == "MARKING" for item in controls._scene_primitives)
    assert any(item.layer == "CUTTING" and getattr(item, "closed", False)
               for item in controls._scene_primitives)

    evidence_dir = Path(os.environ.get("WHD3509_MAIN_EVIDENCE_DIR", tmp_path))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    before_path = evidence_dir / "whd3509-engine-scene-before-withdrawal-2d.png"
    controls.figure.savefig(before_path, dpi=120)
    assert before_path.stat().st_size > 0
    assert api.wire_pull_rear_opening_bounds(proposal) == (400.0, 150.0, 500.0, 210.0)

    after = api.edit_wire_pull_left_split_openings_source(
        candidate, identity=("box_body", "left"), openings=(OPENINGS[1],),
        expected_snapshot=candidate,
    )
    after_proposal, _ = api.restore_wire_pull_project_snapshot(after)
    after_result = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=after),
    )
    after_render = after_result.geometry.part("box_body").render_data
    after_controls, after_face_bounds = _panel_for(after_render, after_proposal.spec)
    after_controls._draw_engine_scene(
        after_render, after_face_bounds,
        api.project_wire_pull_left_split_openings(after),
    )
    after_controls.canvas.draw()
    assert set(after_controls.opening_artists) == {"view-slice-b"}
    assert tuple(p for p in after_render.scene.primitives if p.layer == "BEND") == tuple(
        p for p in render.scene.primitives if p.layer == "BEND"
    )
    assert any(p.layer == "MARKING" for p in after_render.scene.primitives)
    assert api.wire_pull_rear_opening_bounds(after_proposal) == (400.0, 150.0, 500.0, 210.0)
    after_path = evidence_dir / "whd3509-engine-scene-after-withdrawal-2d.png"
    after_controls.figure.savefig(after_path, dpi=120)
    assert after_path.stat().st_size > 0
