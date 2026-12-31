# -*- coding: utf-8 -*-
"""#3317 GUI's one selector, shared actual-CUTTING V rule and project reload."""
from dataclasses import replace
from math import isclose
from pathlib import Path

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.contracts import EndCapPartSpec
from ae_engine.ae_endcap import _build_end_cap_scene
from ae_engine.manufacturing_render_data import (
    PartRenderData, material_polygon_from_final_scene, fold_guides_from_final_scene,
)
from ae_engine.operator_tail_lower_v import TAIL_LOWER_V_SNAPSHOT_KEY
from ae_engine.v_miter_tail_user_image_source import project_tail_illustrated_side_v90_flat
from ae_engine.sheetmetal_geometry_core import GeometryError
import phase6_project_file as project


def _real_source(w=500., d=150., t=2., left=15., right=15., bottom=48., fw=25.):
    spec=EndCapPartSpec(
        width=w,depth=d,thickness=t,frame_width=fw,height=600.,
        model_name="金庫型",is_tail=True,
        fold_left=left,fold_right=right,fold_top=16.,fold_bottom=bottom,
        box_fold_left=15.,box_fold_right=15.,
    )
    scene=_build_end_cap_scene(
        w=w,d=d,t=t,fw=fw,yl1=left,yr1=right,
        ytop1=16.,ybottom1=bottom,is_tail=True,model_name="金庫型",
    )
    render=PartRenderData(
        scene=scene,material=material_polygon_from_final_scene(scene),
        fold_guides=fold_guides_from_final_scene(scene),
    )
    return spec,render


def test_legacy_original_no_new_saved_key_and_reversible_real_source(tmp_path):
    source={"model":"金庫型","w":500.,"d":150.,"t":2.,"fw":25.,
            "yl1":15.,"yr1":15.,"ytop1":16.,"ybottom1":48.}
    original=api.commit_operator_tail_lower_v_choice(source,"original",tail_scene_values=source)
    assert TAIL_LOWER_V_SNAPSHOT_KEY not in original
    selected=api.commit_operator_tail_lower_v_choice(source,"v90",tail_scene_values=source)
    assert selected[TAIL_LOWER_V_SNAPSHOT_KEY]=="v90"
    path=project.write_project(tmp_path/"vault-tail-v90.p6fold",{
        "schema":project.PROJECT_SCHEMA,"snapshot":selected,
    })
    loaded=project.read_project(path)["snapshot"]
    assert loaded[TAIL_LOWER_V_SNAPSHOT_KEY]=="v90"
    restored=api.commit_operator_tail_lower_v_choice(loaded,"original",tail_scene_values=loaded)
    assert TAIL_LOWER_V_SNAPSHOT_KEY not in restored
    old=project.read_project(project.write_project(
        tmp_path/"legacy-unchanged.p6fold",{
            "schema":project.PROJECT_SCHEMA,"snapshot":source
        }
    ))["snapshot"]
    assert TAIL_LOWER_V_SNAPSHOT_KEY not in old


@pytest.mark.parametrize("w,d,t,left,right,bottom,fw",(
    (500.,150.,2.,15.,15.,48.,25.),  # User's original regression
    (620.,185.,2.,15.,15.,48.,25.),  # Different W and D; same V topology
))
def test_actual_source_generates_two_v_and_one_same_source_2d_3d(
    w,d,t,left,right,bottom,fw,
):
    spec,render=_real_source(w,d,t,left,right,bottom,fw)
    original_scene=tuple(render.scene.primitives)
    flat=project_tail_illustrated_side_v90_flat(spec,render,preserve_finite_bends=True)
    assert tuple(render.scene.primitives)==original_scene
    assert len(flat.opening_source_points_xy)==2
    x0,y0,x1,y1=flat.result_material.bounds
    for corner,lo,tip,hi in flat.opening_source_points_xy:
        outer_x=x0 if corner=="bottom_left" else x1
        assert isclose(tip[1],bottom,abs_tol=1e-7)
        assert isclose(lo[0],outer_x,abs_tol=1e-7)
        assert isclose(hi[0],outer_x,abs_tol=1e-7)
        assert isclose(tip[1]-lo[1],hi[1]-tip[1],abs_tol=1e-7)
    preview=api.project_operator_tail_lower_v_preview_render(spec,render,choice="v90")
    assert preview.metadata["tail_lower_v_preview_only"] is True
    assert preview.metadata["tail_lower_v_physical_t"]==t
    assert preview.scene == flat.result_scene
    assert preview.material.geom_type == "Polygon"
    triangles=api.tail_lower_v_preview_mesh(preview)
    mesh=api.project_independent_part_view_mesh(
        "tail",preview,x_profile=(),y_profile=(),thickness=t
    )
    assert tuple(mesh.triangles)==triangles
    with pytest.raises(ValueError,match="禁止加工|尚未核准"):
        api.reject_tail_lower_v_preview_for_dxf(preview)




def test_fractional_t_original_bend_precision_is_not_rounded_and_v_works(tmp_path):
    # Factory source carries a 175.5 mm material segment, even when the
    # unchanged legacy UI Fold Profile happens to display it as 176.
    from ae_engine.v_miter_tail_no_ba_sequential import (
        stations_from_real_flat,exact_tail_y_fold_profile_from_original_bends,
    )
    spec,render=_real_source(545.,180.,1.5,14.,17.,48.,25.)
    flat=project_tail_illustrated_side_v90_flat(spec,render,preserve_finite_bends=True)
    before_scene=tuple(render.scene.primitives)
    assert len(flat.opening_source_points_xy)==2
    st=stations_from_real_flat(flat)
    assert (st.bottom_y,st.upper_start,st.upper_crease,st.ymax)==pytest.approx(
        (48.,223.5,248.5,264.5)
    )
    exact=exact_tail_y_fold_profile_from_original_bends(flat,st)
    assert [row["len"] for row in exact]==pytest.approx((48.,175.5,25.,16.))
    assert [row.get("angle") for row in exact]==[-90,-90,-90,None]
    preview=api.project_operator_tail_lower_v_preview_render(spec,render,choice="v90")
    assert tuple(render.scene.primitives)==before_scene
    assert preview.metadata["tail_lower_v_physical_t"]==pytest.approx(1.5)
    assert preview.scene==flat.result_scene
    assert preview.material.bounds[3]==pytest.approx(264.5)
    mesh=api.project_independent_part_view_mesh(
        "tail",preview,x_profile=(),y_profile=(),thickness=1.5,
    )
    assert tuple(mesh.triangles)==api.tail_lower_v_preview_mesh(preview)
    assert len(mesh.triangles)>500
    # Same W545/D180/T1.5 physical source survives the real project codec,
    # then operator returns to the EXACT pre-V original selection.
    source={"model":"金庫型","w":545.,"d":180.,"t":1.5,"fw":25.,
            "yl1":14.,"yr1":17.,"ytop1":16.,"ybottom1":48.}
    before=api.commit_operator_tail_lower_v_choice(
        source,"original",tail_scene_values=source,
    )
    assert TAIL_LOWER_V_SNAPSHOT_KEY not in before
    selected=api.commit_operator_tail_lower_v_choice(
        source,"v90",tail_scene_values=source,
    )
    saved=project.write_project(tmp_path/"fractional-bend-v.p6fold",{
        "schema":project.PROJECT_SCHEMA,"snapshot":selected,
    })
    loaded=project.read_project(saved)["snapshot"]
    assert loaded[TAIL_LOWER_V_SNAPSHOT_KEY]=="v90"
    reopened=api.project_operator_tail_lower_v_preview_render(
        spec,render,choice=loaded[TAIL_LOWER_V_SNAPSHOT_KEY],
    )
    assert reopened.material.symmetric_difference(preview.material).area<1e-7
    assert tuple(api.tail_lower_v_preview_mesh(reopened))==tuple(mesh.triangles)
    restored=api.commit_operator_tail_lower_v_choice(
        loaded,"original",tail_scene_values=loaded,
    )
    assert TAIL_LOWER_V_SNAPSHOT_KEY not in restored
    assert api.tail_lower_v_preview_mesh(render) is None


def test_fractional_t_real_upper_bend_shift_rejected_not_masked_by_precision_fix():
    from ae_engine.sheetmetal_drawing import LinePrimitive, DrawingScene
    from ae_engine.sheetmetal_geometry_core import Vec2
    spec,render=_real_source(545.,180.,1.5,14.,17.,48.,25.)
    # Change the physical source BEND only, not the matching stepped CUTTING.
    moved=[]
    for primitive in render.scene.primitives:
        if (isinstance(primitive,LinePrimitive)
                and primitive.layer=="BEND"
                and abs(primitive.p1.y-223.5)<1e-7
                and abs(primitive.p2.y-223.5)<1e-7):
            primitive=LinePrimitive(
                Vec2(primitive.p1.x,224.),Vec2(primitive.p2.x,224.),
                layer=primitive.layer,color=primitive.color,
            )
        moved.append(primitive)
    changed=PartRenderData(
        scene=DrawingScene(moved),material=material_polygon_from_final_scene(DrawingScene(moved)),
        fold_guides=fold_guides_from_final_scene(DrawingScene(moved)),
    )
    bad_flat=project_tail_illustrated_side_v90_flat(spec,changed)
    with pytest.raises(GeometryError,match="UNCHANGED_UPPER_FOLD_TOPOLOGY_INVALID"):
        api.project_operator_tail_lower_v_preview_render(
            spec,changed,choice="v90",
        )

@pytest.mark.parametrize("w,d,t",((470.,148.,2.),(840.,230.,1.5)))
def test_different_dimensions_do_not_fail_the_operator_selection_gate(w,d,t):
    source={"model":"金庫型","w":w,"d":d,"t":t,"fw":25.,
            "yl1":15.,"yr1":15.,"ytop1":16.,"ybottom1":48.}
    got=api.commit_operator_tail_lower_v_choice(source,"v90",tail_scene_values=source)
    assert got[TAIL_LOWER_V_SNAPSHOT_KEY]=="v90"


def test_unsupported_short_side_reach_reports_geometric_reason():
    spec,render=_real_source(left=55.,bottom=30.)
    with pytest.raises(GeometryError,match="FLANGE_REACH|BEND|CUTTING|TOPOLOGY"):
        project_tail_illustrated_side_v90_flat(spec,render)


@pytest.mark.parametrize("invalid",(True,False,"guess",{},2,1,"V 型"))
def test_saved_choice_strictly_refuses_unknown_mode(invalid):
    with pytest.raises(ValueError):
        api.normalize_operator_tail_lower_v_choice(invalid)


def test_settings_row_projection_is_tail_only_in_vault_family():
    v={TAIL_LOWER_V_SNAPSHOT_KEY:"v90","model":"金庫型"}
    assert api.project_operator_tail_lower_v_settings(v,context="tail")["choice"]=="v90"
    assert api.project_operator_tail_lower_v_settings(v,context="head") is None
    assert api.project_operator_tail_lower_v_settings(
        {**v,"model":"受電箱"},context="tail"
    ) is None


def test_factory_equivalent_one_ulp_right_boundary_does_not_join_corner_voids():
    """The actual raw CUTTING keeps its vertices; Factory only classifies old cuts."""
    import math
    from shapely.geometry import Polygon, box
    from ae_engine.v_miter_factory_mother_check import (
        _factory_original_shape, _selected_original_corner_component,
    )
    from ae_engine.sheetmetal_drawing import (
        DrawingScene, PolylinePrimitive, CirclePrimitive,
    )
    from ae_engine.sheetmetal_geometry_core import Vec2

    spec, render = _real_source(w=620., d=185., t=2., bottom=48.)
    factory, width, height, _ = _factory_original_shape(spec)
    outer = next(
        p for p in render.scene.primitives
        if isinstance(p, PolylinePrimitive) and p.layer == "CUTTING"
        and p.closed and len(p.points) > 10
    )
    # Model the original native right boundary (641.9999999999999 vs 642).
    drifted = replace(
        outer, points=tuple(
            Vec2(math.nextafter(p.x, -math.inf), p.y)
            if abs(p.x - width) < 1e-8 else p for p in outer.points
        ),
    )
    scene = DrawingScene([
        drifted if p is outer else p for p in render.scene.primitives
    ])
    raw = PartRenderData(
        scene=scene, material=material_polygon_from_final_scene(scene),
        fold_guides=fold_guides_from_final_scene(scene),
    )
    raw_outline = Polygon([(p.x, p.y) for p in drifted.points])
    assert 0 < factory.symmetric_difference(raw_outline).area < 1e-6
    mother = box(0., 0., width, height)
    # This old computation wrongly bridges the upper and lower right cuts.
    with pytest.raises(GeometryError, match="FACTORY_RELIEF_SPANS_MULTIPLE_CORNERS"):
        _selected_original_corner_component(raw_outline, mother, "bottom_right")
    assert _selected_original_corner_component(
        factory, mother, "bottom_right"
    ).area > 0

    flat = project_tail_illustrated_side_v90_flat(spec, raw)
    assert flat.original_scene is scene
    assert flat.original_factory_material.equals(raw_outline)
    assert len(flat.opening_source_points_xy) == 2
    # Source holes and all horizontal BENDs are still the original objects.
    untouched = [
        p for p in scene.primitives
        if (isinstance(p, CirclePrimitive) and p.layer == "CUTTING")
        or (isinstance(p, PolylinePrimitive)
            and p.layer == "CUTTING" and p is not drifted)
        or (getattr(p, "layer", None) == "BEND"
            and hasattr(p, "p1") and p.p1.y == p.p2.y)
    ]
    assert untouched
    assert all(any(result is p for result in flat.result_scene.primitives)
               for p in untouched)


def test_true_one_mm_right_edge_cross_corner_still_rejected():
    from shapely.geometry import box
    from ae_engine.v_miter_factory_mother_check import (
        _factory_original_shape, _selected_original_corner_component,
    )

    spec, _render = _real_source(w=620., d=185., t=2., bottom=48.)
    factory, width, height, _ = _factory_original_shape(spec)
    mother = box(0., 0., width, height)
    actually_missing_one_mm = factory.intersection(
        box(0., 0., width - 1., height)
    )
    assert actually_missing_one_mm.symmetric_difference(factory).area > 1e-6
    with pytest.raises(GeometryError, match="FACTORY_RELIEF_SPANS_MULTIPLE_CORNERS"):
        _selected_original_corner_component(
            actually_missing_one_mm, mother, "bottom_right",
        )


def test_default_15_mm_lower_fold_v_rejects_real_factory_rect_hole():
    from ae_engine.sheetmetal_drawing import PolylinePrimitive

    spec, render = _real_source(w=620., d=185., t=2., bottom=15.)
    assert any(
        isinstance(p, PolylinePrimitive) and p.layer == "CUTTING"
        and p.closed and len(p.points) == 4
        and {round(v.x) for v in p.points} == {3, 7}
        and {round(v.y) for v in p.points} == {18, 22}
        for p in render.scene.primitives
    )
    with pytest.raises(
        GeometryError,
        match="V_MITER_LOWER_CUTTING_CONFLICTS_WITH_ORIGINAL_HOLE",
    ):
        project_tail_illustrated_side_v90_flat(spec, render)


def test_explicit_48_mm_lower_fold_factory_source_remains_separate_positive():
    spec, render = _real_source(w=620., d=185., t=2., bottom=48.)
    original = tuple(render.scene.primitives)
    flat = project_tail_illustrated_side_v90_flat(spec, render)
    assert flat.original_scene is render.scene
    assert tuple(render.scene.primitives) == original
    assert len(flat.opening_source_points_xy) == 2
    preview = api.project_operator_tail_lower_v_preview_render(
        spec, render, choice="v90",
    )
    assert preview.metadata["tail_lower_v_preview_only"] is True
    with pytest.raises(ValueError, match="禁止加工|尚未核准"):
        api.reject_tail_lower_v_preview_for_dxf(preview)


def test_saved_tail_v_2d_cutting_is_independent_of_fold_mesh(tmp_path, monkeypatch):
    """The verified flat scene is available before the optional 3D calculation."""
    spec, original = _real_source()
    full = api.project_operator_tail_lower_v_preview_render(spec, original, choice="v90")
    before = tuple(original.scene.primitives)
    from ae_engine import v_miter_tail_full_t_no_ba

    def unexpected_mesh(*args, **kwargs):
        raise AssertionError("2D cutting unexpectedly asked for a fold mesh")

    monkeypatch.setattr(v_miter_tail_full_t_no_ba, "project_tail_v90_full_t_no_ba", unexpected_mesh)
    flat = api.project_operator_tail_lower_v_2d_render(spec, original, choice="v90")
    assert tuple(original.scene.primitives) == before
    assert tuple(p for p in flat.scene.primitives if p.layer != "BEND") == tuple(
        p for p in full.scene.primitives if p.layer != "BEND"
    )
    assert flat.material.symmetric_difference(full.material).area < 1e-7
    assert len(flat.material.interiors) == len(full.material.interiors) > 0
    assert flat.fold_guides == original.fold_guides
    assert flat.fold_guides == full.fold_guides
    assert tuple(flat.scene.primitives) == tuple(full.scene.primitives)
    assert flat.metadata["tail_lower_v_preview_only"] is True
    assert not flat.metadata.get("tail_lower_v_full_t_mesh")
    outline = next(p for p in flat.scene.primitives if getattr(p, "semantic_id", "") == "OUTER_BOUNDARY")
    points = {(round(p.x, 6), round(p.y, 6)) for p in outline.points}
    right = flat.material.bounds[2]
    assert {(0., 33.), (15., 48.), (0., 63.),
            (right, 33.), (right - 15., 48.), (right, 63.)} <= points
    with pytest.raises(ValueError, match="2D_SOURCE_HAS_NO_FOLDED_MESH"):
        api.tail_lower_v_preview_mesh(flat)
    with pytest.raises(ValueError, match="尚未核准"):
        api.save_part_render_data_dxf(flat, tmp_path / "not-approved.dxf")
    assert not (tmp_path / "not-approved.dxf").exists()
    with pytest.raises(ValueError, match="原樣"):
        api.project_operator_tail_lower_v_2d_render(spec, original, choice="original")


def test_saved_resolver_2d_tail_returns_cutting_but_not_manufacturing(tmp_path, monkeypatch):
    from ae_engine.manufacturing_contracts import ManufacturingPartInput, ManufacturingResolveRequest
    import ae_engine.v_miter_tail_full_t_no_ba as solid

    spec, render = _real_source()
    source = {"model":"金庫型", "w":500., "h":600., "d":150., "t":2., "fw":25.,
              "yl1":15., "yr1":15., "ytop1":16., "ybottom1":48.}
    source = api.commit_operator_tail_lower_v_choice(source, "v90", tail_scene_values=source)
    path = project.write_project(tmp_path/"tail.p6fold", {"schema":project.PROJECT_SCHEMA,"snapshot":source})
    saved = project.read_project(path)["snapshot"]
    request = ManufacturingResolveRequest(
        input_snapshot=saved, settings={"t":2.}, cabinet_model="金庫型",
        canonical_part_keys=("tail",), operator_finished_dimensions=(500.,600.,150.),
        parts=(ManufacturingPartInput(part_key="tail", part_spec=spec, render_data=render,
                                     committed_render_data=render),),
    )
    expected = api.resolve_manufacturing_request(request).geometry.part("tail").render_data

    def unavailable(*args, **kwargs):
        raise GeometryError("INJECTED_FOLD_MESH_FAILURE")

    monkeypatch.setattr(solid, "project_tail_v90_full_t_no_ba", unavailable)
    with pytest.raises(GeometryError, match="INJECTED_FOLD_MESH_FAILURE"):
        api.resolve_manufacturing_request(request)
    flat = api.resolve_saved_operator_tail_v_2d_preview(request)
    assert tuple(p for p in flat.scene.primitives if p.layer != "BEND") == tuple(
        p for p in expected.scene.primitives if p.layer != "BEND"
    )
    assert flat.fold_guides == render.fold_guides
    assert flat.material.equals(expected.material)
    assert flat.metadata["tail_lower_v_2d_only"] is True
    with pytest.raises(GeometryError, match="V_MITER_LOWER_2D_SOURCE_HAS_NO_FOLDED_MESH"):
        api.tail_lower_v_preview_mesh(flat)
    with pytest.raises(ValueError, match="尚未核准"):
        api.reject_tail_lower_v_preview_for_dxf(flat)
    target = tmp_path/"existing.dxf"
    target.write_bytes(b"existing output")
    before = (target.read_bytes(), target.stat().st_mtime_ns)
    with pytest.raises(ValueError, match="尚未核准"):
        api.save_part_render_data_dxf(flat, target, overwrite=True)
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    with pytest.raises(ValueError, match="TAIL_V_2D_ACTIVE_SOURCE_REQUIRED"):
        api.resolve_saved_operator_tail_v_2d_preview(replace(request, input_snapshot={**saved, TAIL_LOWER_V_SNAPSHOT_KEY:"original"}))


def test_corner_data_routes_saved_v_to_2d_request_only(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    from ae_engine.manufacturing_contracts import ManufacturingPartInput, ManufacturingResolveRequest
    from ae_engine import v_miter_tail_full_t_no_ba as solid
    from gui_modules.application.fold_designer_composition_assembly_corner import (
        corner_data_unfold_projection_for_key,
    )
    from phase6_corner_data_view_adapter import Phase6CornerDataViewAdapter
    import phase6_manufacturing_adapter as adapter

    spec, stock = _real_source()
    source = {"model":"金庫型", "w":500., "h":600., "d":150., "t":2., "fw":25.,
              "yl1":15., "yr1":15., "ytop1":16., "ybottom1":48.}
    source = api.commit_operator_tail_lower_v_choice(source, "v90", tail_scene_values=source)
    saved_path = project.write_project(tmp_path/"corner-tail.p6fold",
        {"schema":project.PROJECT_SCHEMA, "snapshot":source})
    saved = project.read_project(saved_path)["snapshot"]
    req = ManufacturingResolveRequest(
        input_snapshot=saved, settings={"t":2.}, cabinet_model="金庫型",
        canonical_part_keys=("tail",), operator_finished_dimensions=(500.,600.,150.),
        parts=(ManufacturingPartInput(part_key="tail", part_spec=spec, render_data=stock,
                                     committed_render_data=stock),),
    )
    expected = api.resolve_manufacturing_request(req).geometry.part("tail").render_data
    def unavailable(*args, **kwargs):
        raise AssertionError("CORNER_DATA_MUST_NOT_COMPUTE_FOLDED_MESH")
    monkeypatch.setattr(solid, "project_tail_v90_full_t_no_ba", unavailable)
    monkeypatch.setattr(adapter, "build_manufacturing_request", lambda *a, **k: req)
    app = NS(_phase6_input_snapshot=saved, _scene_query_callback=lambda *a: stock,
             _part_spec_query_callback=lambda *a: (spec, None),
             _phase6_resolve_manufacturing_geometry=unavailable)
    ports = {"_phase6_is_box_body_physical_piece_key": lambda selected: False,
             "_phase6_render_data_for_blank": unavailable,
             "Phase6CornerDataUnfoldProjection": NS}
    composition = NS(app=app, _required=lambda ns,name: ns[name],
                     corner_data_view=lambda: Phase6CornerDataViewAdapter(),
                     corner_data_part_keys=lambda: ("head", "tail"))
    got = corner_data_unfold_projection_for_key(composition, ports, "tail")
    assert got.part_key == "tail"
    assert got.render_data.metadata["tail_lower_v_2d_only"] is True
    assert tuple(p for p in got.render_data.scene.primitives if p.layer != "BEND") == tuple(
        p for p in expected.scene.primitives if p.layer != "BEND"
    )
    assert got.render_data.fold_guides == stock.fold_guides
    assert got.render_data.material.equals(expected.material)
    with pytest.raises(AssertionError, match="CORNER_DATA_MUST_NOT_COMPUTE_FOLDED_MESH"):
        corner_data_unfold_projection_for_key(composition, ports, "head")


def test_v_export_rejection_displays_only_operator_guidance(monkeypatch, caplog):
    from types import SimpleNamespace
    from tkinter import messagebox, filedialog
    from gui_modules.project.export_actions import export_selected_dxf
    choices = api.change_operator_v_miter_gui_choice(
        {}, "head", "bottom", {"top": True, "bottom": True}, enabled=True,
    )
    visible = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, body, **kw: visible.append((title, body)))
    monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: pytest.fail("blocked export opened folder chooser"))
    host = SimpleNamespace(v_miter_gui_check_corners=choices)
    assert export_selected_dxf(host) is None
    assert host.v_miter_gui_check_corners == choices
    assert len(visible) == 1 and "尚未認證" in visible[0][1]
    assert "V_MITER_GUI" not in visible[0][1]
    assert "V_MITER_GUI_CHECK_ONLY_UNCERTIFIED" in caplog.text


@pytest.mark.parametrize("failure,diagnostic,guidance", (
    ("unapproved_fold", "V_FIRST_ARTICLE_ONLY_APPROVED_TAIL_T2_V15", "尺寸、板厚或折彎"),
    ("invalid_quantity", "NFB quantity v2 requires at least one submitted scope", "孔型版本"),
    ("check_source", "V_MITER_GUI_BEND_NOT_LINKED_TO_FOLD", "折線未能對應"),
    ("choice_source", "V_MITER_GUI_BEND_NOT_LINKED_TO_FOLD", "折線未能對應"),
), ids=("unapproved_fold", "invalid_quantity", "check_source", "choice_source"))
def test_saved_tail_v_rejection_is_localized_and_preserves_dxf(
    tmp_path, monkeypatch, caplog, failure, diagnostic, guidance,
):
    # A saved controller, actual Tcl selection variables and the production
    # Main export callback with real PartSpec/render ports. No Tk window is
    # claimed here; the existing native button suite covers widget wiring.
    from copy import deepcopy
    from types import SimpleNamespace
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import ezdxf
    from gui import BoxCalculatorGUI
    from gui_modules.project.export_actions import export_selected_dxf
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from phase6_project_controller import Phase6ProjectController
    from phase6_workspace_controller import Phase6WorkspaceController
    from tests.test_issue3317_saved_tail_review_independent import _selected_d4_trial_source

    old_source, old_snapshot, old_digest = _selected_d4_trial_source(tmp_path)
    output = tmp_path / "out"
    output.mkdir()
    old_dxf = output / "old_TRIAL_UNCERTIFIED_1PC.dxf"
    api.save_saved_tail_d4_trial_dxf(
        old_source, old_snapshot, old_dxf, expected_source_sha256=old_digest,
        confirmed=True, pre_commit_guard=lambda: None,
    )
    doc = ezdxf.readfile(old_dxf)
    assert doc.units == 4 and not doc.audit().errors
    old_bytes = old_dxf.read_bytes(), old_dxf.stat().st_mtime_ns

    fixture = Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold"
    payload = project.read_project(fixture)
    raw = payload["snapshot"]
    payload["snapshot"] = api.commit_operator_tail_lower_v_choice(
        raw, "v90", tail_scene_values=raw,
    )
    source = project.write_project(tmp_path / "unapproved-v.p6fold", payload)
    controller = Phase6ProjectController(
        read_project=project.read_project, write_project=project.write_project,
        schema=project.PROJECT_SCHEMA,
    )
    controller.load(source)
    snapshot = controller.committed_snapshot()
    assert snapshot["ybottom1"] == 15.0  # not the old 48 mm approved trial
    source_bytes = Path(source).read_bytes(), Path(source).stat().st_mtime_ns
    assert api.requires_tail_v_first_article_confirmation(
        snapshot, {"tail": True}, draw_stock=False, group_mode=None,
    )
    assert not api.requires_saved_tail_v_2d_review(
        snapshot, {"tail": True}, draw_stock=False, group_mode=None,
    )

    tcl = tk.Tcl()
    host = BoxCalculatorGUI.__new__(BoxCalculatorGUI)
    host.project_controller = controller
    host.workspace_controller = Phase6WorkspaceController()
    host.workspace_controller.commit_workspace(snapshot["workspace"])
    host.workspace_controller.set_box_body_profile(snapshot["box_body_profile"])
    host.assembly_relief_state = snapshot["assembly_relief"]
    host.assembly_joint_state = {
        key: snapshot[key] for key in ("assembly_joint_schema_version", "assembly_joints")
    }
    workspace = Phase6DesignerWorkspace.from_snapshot(snapshot)
    designer = SimpleNamespace(
        _phase6_input_snapshot=deepcopy(snapshot), designer_workspace=workspace,
        _settings_values=deepcopy(snapshot["settings"]),
        _phase6_box_whd={key: snapshot[key] for key in ("w", "h", "d")},
        _phase6_corner_state=deepcopy(snapshot["corner_state"]),
        _phase6_endcap_fw_state=deepcopy(snapshot["endcap_fw"]),
        state=SimpleNamespace(
            profiles=snapshot["part_profiles"].get(workspace.active_part, {}),
            profiles_vault={"箱身": snapshot["box_body_profile"]},
        ),
        baseline_model_var=tk.StringVar(tcl, value=snapshot["model"]),
        _scene_query_callback=host._query_fold_designer_render_data,
        _part_spec_query_callback=host._fold_designer_part_spec_from_payload,
    )
    host.fold_designer_app = designer
    for key in ("z", "head", "tail", "door", "base_plate", "ib", "ib_door"):
        setattr(host, "export_" + key + "_var", tk.BooleanVar(tcl, value=key == "tail"))
    host.draw_stock_var = tk.BooleanVar(tcl, value=False)
    host.baseline_var = tk.StringVar(tcl, value=snapshot["model"])
    host.get_float_values = lambda: {
        key: snapshot[key] for key in ("w", "h", "d", "t", "fw")
    }
    host._phase6_current_existing_parts = lambda: tuple(
        host.workspace_controller.current_existing_parts()
    )
    host._has_any_indicator_box = lambda: False
    # There are no deferred UI edits in this already reopened test source.
    host._flush_phase6_authoritative_state = lambda: None
    host._baseline_source_model = lambda: snapshot["model"]

    if failure == "invalid_quantity":
        # A live quantity payload drift after actual Save/Open. Keep the saved
        # source and valid workspace unchanged. The real routing validator
        # rejects the malformed v2 payload before any folder dialog.
        quantity = deepcopy(snapshot["quantity"])
        quantity["schema"] = "phase6-quantity-v2"
        for row in quantity["versions"]:
            row.update(nfb_config=[], nfb_config_submitted=False)
        designer._phase6_input_snapshot["quantity"] = quantity
        with pytest.raises(ValueError, match=diagnostic):
            api.requires_tail_v_first_article_confirmation(
                designer._phase6_input_snapshot, {"tail": True},
                draw_stock=False, group_mode=None,
            )

    if failure == "choice_source":
        from phase6_manufacturing_adapter import (
            build_manufacturing_request, build_scene_payload_for_app,
            operator_finished_dimensions_for_app,
        )
        designer._phase6_input_snapshot.pop(TAIL_LOWER_V_SNAPSHOT_KEY)
        designer._phase6_resolve_manufacturing_geometry = lambda: api.resolve_manufacturing_request(
            build_manufacturing_request(
                designer, scene_payload_builder=lambda key: build_scene_payload_for_app(designer, key),
                render_data_provider=designer._scene_query_callback,
                part_spec_provider=designer._part_spec_query_callback,
                finished_dimensions_provider=lambda key=None: operator_finished_dimensions_for_app(designer, key),
            ),
        ).geometry

    visible, dialogs = [], []
    monkeypatch.setattr(messagebox, "showerror", lambda title, text, **kw:
                        visible.append((title, text)))
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **kw:
                        dialogs.append("consent") or True)
    monkeypatch.setattr(filedialog, "askdirectory", lambda **kw:
                        dialogs.append("folder") or str(output))
    before = deepcopy(designer._phase6_input_snapshot)
    before_workspace = workspace.snapshot()
    if failure == "check_source":
        from gui_modules.application.fold_designer_composition_settings import show_tail_d4_check
        designer.settings_status_var = tk.StringVar(tcl, value="")
        assert show_tail_d4_check(SimpleNamespace(app=designer), None) is None
        assert not visible and not dialogs
        display = designer.settings_status_var.get()
    elif failure == "choice_source":
        from gui_modules.application.fold_designer_composition_settings import select_tail_lower_v_choice
        designer.settings_status_var = tk.StringVar(tcl, value="")
        choice = tk.StringVar(tcl, value="V 型")
        assert not select_tail_lower_v_choice(SimpleNamespace(app=designer), None, choice)
        assert choice.get() == "原樣" and not visible and not dialogs
        display = designer.settings_status_var.get()
    else:
        assert export_selected_dxf(host) is None
        assert dialogs == ([] if failure == "invalid_quantity" else ["consent", "folder"])
        assert len(visible) == 1, visible
        display = visible[0][1]
    assert guidance in display, display
    assert diagnostic not in display and "V_FIRST_ARTICLE" not in display
    assert diagnostic in caplog.text
    assert designer._phase6_input_snapshot == before
    assert workspace.snapshot() == before_workspace
    assert host.export_tail_var.get() and not host.export_head_var.get()
    assert controller.committed_snapshot() == snapshot
    assert (Path(source).read_bytes(), Path(source).stat().st_mtime_ns) == source_bytes
    assert list(output.iterdir()) == [old_dxf]
    assert (old_dxf.read_bytes(), old_dxf.stat().st_mtime_ns) == old_bytes


@pytest.mark.requires_tk_display
def test_native_tail_first_article_warning_and_verified_dxf(tmp_path, monkeypatch, caplog):
    # Keep one canonical owner for the real legacy first-article button; the
    # native source module itself is not a Product Regression selector.
    from tests.test_issue3317_tail_d4_native_tk_check_view import (
        test_native_selected_dxf_exports_one_confirmed_tail_trial,
    )
    test_native_selected_dxf_exports_one_confirmed_tail_trial(tmp_path, monkeypatch, caplog)


@pytest.mark.parametrize("failure,diagnostic,guidance", (
    ("changed", "TAIL_D4_CHECK_GUI_SOURCE_CHANGED_REOPEN_PREVIEW", "首折來源已變更"),
    ("partial", "V_MITER_FIRST_BEND_PHYSICAL_LINE_REQUIRED", "左右兩側"),
), ids=("changed", "partial"))
def test_saved_tail_real_first_bend_reselection_refusal_status(
    tmp_path, caplog, failure, diagnostic, guidance,
):
    from copy import deepcopy
    import tkinter as tk
    from types import SimpleNamespace
    from hashlib import sha256
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from gui_modules.application.fold_designer_adapter import Phase6FoldDesignerComposition
    from gui_modules.application.fold_designer_composition_settings import select_tail_lower_v_first_bends
    from tests.test_issue3317_saved_tail_review_independent import _selected_d4_trial_source

    source, snapshot, digest = _selected_d4_trial_source(tmp_path)
    workspace = Phase6DesignerWorkspace.from_snapshot(snapshot)
    workspace.active_part = "tail"
    tcl = tk.Tcl()
    app = SimpleNamespace(
        _phase6_input_snapshot=deepcopy(snapshot), designer_workspace=workspace,
        _settings_values=deepcopy(snapshot["settings"]),
        _phase6_box_whd={name: snapshot[name] for name in ("w", "h", "d")},
        _phase6_corner_state=deepcopy(snapshot["corner_state"]),
        _phase6_endcap_fw_state=deepcopy(snapshot["endcap_fw"]),
        _phase6_endcap_bottom_wrap_state=deepcopy(snapshot.get("endcap_bottom_wrap", {})),
        state=SimpleNamespace(
            profiles=deepcopy(snapshot["part_profiles"]["tail"]),
            profiles_vault={"箱身": deepcopy(snapshot["box_body_profile"])},
        ),
        baseline_model_var=tk.StringVar(tcl, value=snapshot["model"]),
        settings_status_var=tk.StringVar(tcl, value=""),
        root=tcl,
        submit_update_intent=lambda *a, **kw: pytest.fail("拒絕後不能提交首折"),
    )
    key = api.TAIL_LOWER_V_FIRST_BENDS_KEY
    # A stale persisted identity (not a fabricated manufacturing result).
    app._phase6_input_snapshot[key]["bottom_left"]["x"][0][1] += 1.0
    owner = Phase6FoldDesignerComposition.__new__(Phase6FoldDesignerComposition)
    owner.app = app
    # This is the real detached request and real Engine first-bend recovery;
    # neither the guard nor any Engine method is replaced.
    options, confirm = owner.project_selected_tail_first_bend_reselection_for_app()
    left = tk.StringVar(tcl, value=options["bottom_left"]["x"]["label"])
    right = tk.StringVar(tcl, value=options["bottom_right"]["x"]["label"])
    left._phase6_first_bend_reselection = right._phase6_first_bend_reselection = (options, confirm)
    if failure == "changed":
        app.state.profiles = deepcopy(app.state.profiles)
    else:
        left.set("")
    before = deepcopy(app._phase6_input_snapshot)
    old_workspace = workspace.snapshot()
    old_source = source.read_bytes(), source.stat().st_mtime_ns
    assert not select_tail_lower_v_first_bends(owner, None, left, right)
    display = app.settings_status_var.get()
    assert guidance in display and diagnostic not in display, display
    assert diagnostic in caplog.text
    assert app._phase6_input_snapshot == before
    assert app._phase6_input_snapshot[key] != snapshot[key]
    assert workspace.snapshot() == old_workspace
    assert sha256(source.read_bytes()).hexdigest() == digest
    assert (source.read_bytes(), source.stat().st_mtime_ns) == old_source
