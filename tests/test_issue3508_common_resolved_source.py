"""First common result contract slice; not main model-switch certification."""
import os
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.contracts import ResolvedManufacturingGeometry
from ae_engine.manufacturing_contracts import ManufacturingResolveRequest
from ae_engine.manufacturing_export import resolved_physical_render_parts
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from ae_engine.sheetmetal_features import CanvasTransform
from gui_modules.drawing import render_drawing_scene
from phase6_corner_dimension_display import render_data_corner_dimension_text
from phase6_final_scene_contracts import FinalSceneViewRequest
from phase6_final_scene_projection import make_assembly_scene_render_data
from phase6_final_scene_renderer import Phase6FinalSceneRenderer
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_saved_wire_pull_primary_controller_common_result_and_native_views(tmp_path):
    """Reproduce the previously confirmed W637 source, not the old file bytes."""
    import gui
    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    mark = replace(hole, layer='MARKING', diameter=2, offset=Vec2(460, 280))
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400, 150, 500, 210), manual=(("box_body", (hole, mark)),),
    )
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    path = Path(write_project(tmp_path / 'confirmed.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source}))
    original = path.read_bytes()
    restored, _ = api.restore_wire_pull_project_snapshot(read_project(path)['snapshot'])
    expected = api.confirm_wire_pull_hole_topology(spec, restored, manual=restored.manual)
    assert dict(restored.manual)['box_body'][:2] == (hole, mark)
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker == 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
    root = tk.Tk()
    try:
        host = gui.Phase6PrimaryApplication(root)
        primary = host.project_controller
        # Direct controller port: deliberately do not call the still-legacy Main Open routing.
        committed, _, _ = primary.load_wire_pull_preview(path)
        assert committed == source == primary.committed_snapshot()
        result = primary.resolve_committed_source_geometry()
        geometry = result.geometry
        assert isinstance(geometry, ResolvedManufacturingGeometry)
        assert geometry.joints == expected.joints
        assert tuple(p.part_key for p in geometry.parts) == ('box_body', 'head', 'tail', 'lid')
        assert result.diagnostics.warnings == ('WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED',)
        canvas = tk.Canvas(root, width=640, height=480)
        for p in geometry.parts:
            original_part = expected.part(p.part_key)
            assert p.render_data == original_part.render_data
            assert p.mounting_faces == original_part.mounting_faces
            assert p.formed_world_triangles == original_part.world_triangles
            assert api.project_render_corner_relief_measurements(p.render_data) == api.project_render_corner_relief_measurements(original_part.render_data)
            assert render_data_corner_dimension_text(p.render_data) == render_data_corner_dimension_text(original_part.render_data)
            canvas.delete('all')
            render_drawing_scene(canvas, p.render_data.scene, CanvasTransform(.5, 10, 300))
            assert canvas.find_all()
            print('PART', p.part_key, 'area', p.render_data.material.area, 'triangles', len(p.formed_world_triangles), 'canvas_items', len(canvas.find_all()), 'corner', render_data_corner_dimension_text(p.render_data))
        fig = Figure(figsize=(6, 4)); ax = fig.add_subplot(111, projection='3d')
        widget = FigureCanvasTkAgg(fig, master=root)
        renderer = Phase6FinalSceneRenderer(SimpleNamespace(ax3d=ax))
        render = make_assembly_scene_render_data(assembly_parts=geometry.parts, warnings=result.diagnostics.warnings)
        request = FinalSceneViewRequest(render, (), (), 'assembly', finished_dimensions=(637,411,223), thickness=3)
        actual = renderer.render(request)
        widget.draw()
        assert tuple(actual) == tuple(t for p in expected.parts for t in p.world_triangles)
        assert tuple(key for _, key in renderer._hole_pick_artists) == tuple(p.part_key for p in expected.parts)
        # The existing generic export gate must not admit a detached display result.
        with pytest.raises(ValueError, match='CABINET_FAMILY_NOT_IMPLEMENTED|STANDARD_CABINET_RENDER_UNVERIFIED'):
            resolved_physical_render_parts(geometry)
        with pytest.raises(ValueError, match='WIRE_PULL_COMMON_REQUEST_SOURCE_CONFLICT'):
            api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=source, cabinet_model='金庫型'))
        with pytest.raises(ValueError, match='RESOLVED_FORMED_WORLD_JOINT_UV_REQUIRED'):
            api.build_joint_world_geometry(geometry.parts, (637,411,223), 3)
        saved_again = primary.save(tmp_path / 'roundtrip.p6fold', primary.committed_snapshot)
        assert read_project(saved_again)['snapshot'] == source
        primary.load_wire_pull_preview(saved_again)
        replay = primary.resolve_committed_source_geometry().geometry
        assert replay == geometry
        assert primary.committed_snapshot() == source and path.read_bytes() == original
        print('COMMON_SOURCE_PARITY', len(actual), 'triangles', len(geometry.joints), 'joints; source and formal gate unchanged')
    finally:
        root.destroy()
