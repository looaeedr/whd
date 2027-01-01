"""Regression tests for Round 3 deep audit bugfixes (R3-1 through R3-14)."""

from types import SimpleNamespace
import pytest


def test_r3_1_receiving_mode_session_preserves_inner_door_candidates():
    """R3-1: Switching Receiving mode (set_bay <-> quantity) must carry project-global receiving_inner_door_candidates."""
    from phase6_receiving_modes import ReceivingModeSession
    from ae_engine.receiving_inner_door_candidates import (
        create_inner_candidate,
        inner_versions,
    )

    candidates, version_id = create_inner_candidate(
        None,
        {"layers": 1, "models": ("BH-3P.dxf", "")},
    )
    initial = {
        "model": "受電箱",
        "w": 700.0,
        "h": 2300.0,
        "d": 500.0,
        "t": 2.0,
        "receiving_inner_door_candidates": candidates,
    }
    session = ReceivingModeSession(initial)
    switched = session.switch(
        "quantity",
        dimensions={"w": 700.0, "h": 2300.0, "d": 500.0},
        current_snapshot=session.snapshot(),
    )
    assert switched is True
    active = session.snapshot()
    assert "receiving_inner_door_candidates" in active
    versions = inner_versions(active["receiving_inner_door_candidates"])
    assert len(versions) == 1
    assert versions[0]["id"] == version_id
    assert versions[0]["config"]["models"] == ["BH-3P.dxf", ""]
    # Clearing project-global candidates must also clear inactive cached modes.
    cleared=session.snapshot()
    cleared.pop("receiving_inner_door_candidates", None)
    assert session.switch("set_bay", current_snapshot=cleared)
    assert "receiving_inner_door_candidates" not in session.snapshot()
    assert session.switch("quantity", current_snapshot=session.snapshot())
    assert "receiving_inner_door_candidates" not in session.snapshot()


def test_r3_2_materialize_project_snapshot_does_not_leak_bay1_door_state_to_bay2():
    """R3-2: _materialize_project_snapshot must not leak Set 1 / Bay 1 inner_doors or nameplate datum into sibling Bays."""
    from phase6_project_file import _materialize_project_snapshot
    from ae_engine.receiving_layout import new_receiving_layout, resize_receiving_bays, update_receiving_bay

    layout = new_receiving_layout(width=600.0, height=800.0, depth=250.0)
    layout = resize_receiving_bays(layout, set_index=0, bay_count=2)
    bay1_door_state = {
        "multi_door_enabled": True,
        "door_layout_columns": [(600.0, (400.0, 400.0))],
        "door_layout_scope": "receiving-main",
        "door_handle_edges": {"1:1": "RIGHT", "1:2": "RIGHT"},
        "door_nameplate_center_datum_top": 85.0,
        "inner_doors": [{"cell_id": "1:1", "enabled": True}],
    }
    bay2_door_state = {
        "multi_door_enabled": True,
        "door_layout_columns": [(600.0, (800.0,))],
        "door_layout_scope": "receiving-main",
        "door_handle_edges": {"1:1": "LEFT"},
        # Intentionally omit inner_doors and door_nameplate_center_datum_top
    }
    layout = update_receiving_bay(layout, set_index=0, bay_index=0, door_state=bay1_door_state)
    layout = update_receiving_bay(layout, set_index=0, bay_index=1, door_state=bay2_door_state)

    snap = {
        "model": "受電箱",
        "t": 2.0,
        "fw": 29.0,
        "receiving_layout": layout,
    }
    materialized = _materialize_project_snapshot(snap)
    bays = materialized["receiving_layout"]["sets"][0]["bays"]
    assert bays[0]["door_state"]["inner_doors"] == [{"cell_id": "1:1", "enabled": True}]
    assert bays[0]["door_state"]["door_nameplate_center_datum_top"] == 85.0
    assert bays[1]["door_state"].get("inner_doors", []) == []
    assert bays[1]["door_state"].get("door_nameplate_center_datum_top") != 85.0


def test_r3_3_endcap_world_relief_solver_passes_preserve_core_origin():
    """R3-3: All _project_probe_material and _project_probe_mid_surface calls pass preserve_core_origin."""
    import ast
    from pathlib import Path

    source = Path("ae_engine/endcap_world_relief_solver.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in {"_project_probe_material", "_project_probe_mid_surface"}:
                kw_names = {kw.arg for kw in node.keywords}
                calls.append((node.func.id, node.lineno, "preserve_core_origin" in kw_names))
    assert len(calls) == 6
    assert all(has_kw for _, _, has_kw in calls), f"Missing preserve_core_origin in calls: {calls}"


@pytest.mark.parametrize(
    "placement,body_face_y,folded_y",
    (("top", 800.0, 789.0), ("bottom", -800.0, -789.0)),
)
def test_r3_3_asymmetric_endcap_real_t2_core_stays_on_head_tail_mating_face(
    placement, body_face_y, folded_y,
):
    """Physical R3-3 witness: the asymmetric flange must not re-center the core.

    R3-3's six solver probe calls pass preserve_core_origin=True for Receiving.
    Unlike the separate AST wiring check, here the shared production 3D
    transform and true-thickness solid are exercised for BOTH Head and Tail.
    """
    from ae_engine.assembly_geometry import (
        place_endcap_against_box_body, thicken_triangle_surface, triangle_bounds,
    )

    # World cabinet W800/H1600, core surface Y=-800..800.  The EndCap's
    # authoritative core occupies local V=-100..100 while its flange reaches
    # +130.  Whole-envelope centering would falsely move the core by 15 mm.
    body = (
        ((-400., -800., 0.), (400., -800., 0.), (400., 800., 0.)),
        ((-400., -800., 0.), (400., 800., 0.), (-400., 800., 0.)),
    )
    core = (
        ((-100., -100., 0.), (100., -100., 0.), (100., 100., 0.)),
        ((-100., -100., 0.), (100., 100., 0.), (-100., 100., 0.)),
    )
    flange = ((-100., 100., 0.), (100., 100., 0.), (100., 130., 12.))
    full_reference = core + (flange,)

    placed_core = place_endcap_against_box_body(
        core, placement, body, sheet_thickness=2.,
        reference_triangles=full_reference, preserve_core_origin=True,
    )
    core_bounds = triangle_bounds(placed_core)
    assert core_bounds[2] == pytest.approx((-100., 100.))
    mid_surface_y = body_face_y + (1. if placement == "top" else -1.)
    assert core_bounds[1] == pytest.approx((mid_surface_y, mid_surface_y))

    real_sheet = thicken_triangle_surface(placed_core, 2.)
    solid_bounds = triangle_bounds(real_sheet)
    assert solid_bounds[1] == pytest.approx(
        (body_face_y, body_face_y + 2.) if placement == "top"
        else (body_face_y - 2., body_face_y)
    )

    folded = place_endcap_against_box_body(
        (flange,), placement, body, sheet_thickness=2.,
        reference_triangles=full_reference, preserve_core_origin=True,
    )
    assert folded[0][2][1] == pytest.approx(folded_y)
    assert (folded[0][2][1] < mid_surface_y) if placement == "top" else (
        folded[0][2][1] > mid_surface_y
    )

    # Negative witness: prior whole-envelope recentering WOULD shift the
    # exact same physical core V origin because the flange is asymmetric.
    legacy = place_endcap_against_box_body(
        core, placement, body, sheet_thickness=2.,
        reference_triangles=full_reference, preserve_core_origin=False,
    )
    assert abs(triangle_bounds(legacy)[2][0] - core_bounds[2][0]) == pytest.approx(15.)


def test_r3_4_certified_relief_family_key_normalizes_receiving_alias():
    """R3-4: certified_relief_models and certified_relief_corner_policy normalize 'RECEIVING' to '受電箱'."""
    from ae_engine.certified_relief_models import _family_key as models_family_key
    from ae_engine.certified_relief_corner_policy import (
        _family_key as policy_family_key,
        certified_corner_policy_for_part,
    )

    assert models_family_key("RECEIVING") == "受電箱"
    assert models_family_key("receiving") == "受電箱"
    assert policy_family_key("RECEIVING") == "受電箱"
    assert certified_corner_policy_for_part("RECEIVING", "door") == certified_corner_policy_for_part("受電箱", "door")


def test_r3_5_is_receiving_snapshot_recognizes_receiving_alias():
    """R3-5: is_receiving_snapshot accepts 'RECEIVING' in model or cabinet_type."""
    from ae_engine.cabinet_types.receiving import is_receiving_snapshot

    assert is_receiving_snapshot({"model": "受電箱"}) is True
    assert is_receiving_snapshot({"model": "RECEIVING"}) is True
    assert is_receiving_snapshot({"cabinet_type": "RECEIVING"}) is True
    assert is_receiving_snapshot({"model": "金庫型"}) is False


def test_r3_6_family_model_transition_canonical_receiving_and_none_structure():
    """R3-6: family_model_transition resolves Receiving box_body_structure even when current_structure is None or new_model is 'RECEIVING'."""
    from phase6_settings_transitions import family_model_transition
    from ae_engine.cabinet_types import policy as cabinet_family_policy

    result = family_model_transition(
        "RECEIVING",
        "金庫型",
        new_editable=False,
        old_editable=False,
        input_snapshot={"model": "金庫型", "w": 500.0, "h": 700.0, "d": 200.0, "t": 2.0, "fw": 29.0, "fh": 25.0},
        settings_values={"w": 500.0, "h": 700.0, "d": 200.0, "t": 2.0, "fw": 29.0, "fh": 25.0},
        corner_state={},
        corner_pair_same={},
        endcap_bottom_wrap_state=None,
        assembly_type=cabinet_family_policy.fresh_assembly_intent("金庫型"),
        available_parts=("box_body", "head", "tail", "door", "base_plate"),
        current_structure=None,
    )
    assert result.desired_structure is not None
    assert result.desired_structure["active_type"] == "three_piece_side_back_split"
    assert result.input_snapshot.get("active_mode") == "set_bay"


def test_r3_7_receiving_alias_accepted_across_navigation_and_projection():
    """R3-7: operator_part_label, fixed_corner_summary, and _inner_door_y_basis accept 'RECEIVING' alias."""
    from phase6_part_navigation import operator_part_label
    from gui_modules.parts.panels.assembly_corner import fixed_corner_summary

    snap = {
        "model": "RECEIVING",
        "door_layout_columns": [(600.0, (400.0, 400.0))],
    }
    assert operator_part_label("door_c1_r1", snapshot=snap) == "上門"
    assert operator_part_label("base_plate_c1_r2", snapshot=snap) == "下門底板"

    host = SimpleNamespace(assembly_joint_state={})
    summary = fixed_corner_summary(host, "head", "RECEIVING")
    assert summary is not None and "上方：嵌入貼外型" in summary



def test_r3_7_receiving_alias_preserves_real_upper_inner_door_y_projection():
    """R3-7: validate the physical Y owner, not only GUI labels/corner text.

    This is the same W800/H1600, 1100-mm upper Door, T2 real-piece topology
    used by #1495.  Both family names must lead to identical panel IDs,
    assembly Y, unfolded material UV and inverse box-top datums.
    """
    from copy import deepcopy
    from ae_engine.cabinet_types.receiving import apply_family_defaults
    from ae_engine.receiving_nfb_y_projection import (
        project_nfb_inner_door_nominal_y, invert_nfb_inner_door_unfolded_y,
    )

    canonical = apply_family_defaults({
        "model": "受電箱", "w": 800.0, "h": 1600.0,
        "d": 350.0, "t": 2.0, "fw": 29.0,
        "door_gap_w": 3.5, "door_gap_h": 3.5,
    })
    canonical.update({
        "multi_door_enabled": True,
        "door_layout_scope": "receiving-main",
        "door_layout_columns": [[800.0, [1100.0, 500.0]]],
        "inner_doors": [{
            "stable_id": "upper", "cell_key": "0:0",
            "included_frame_sides": ["top", "left", "right"],
        }],
    })

    for count, slot, nominal in ((1, 0, 550.0), (2, 0, 290.0), (2, 1, 790.0)):
        original = deepcopy(canonical)
        alias = deepcopy(canonical)
        alias["model"] = "RECEIVING"
        before = deepcopy(alias)
        truth = project_nfb_inner_door_nominal_y(
            original, "upper", layer_count=count, slot_index=slot,
        )
        actual = project_nfb_inner_door_nominal_y(
            alias, "upper", layer_count=count, slot_index=slot,
        )
        assert alias == before, "projection mutated the saved authoritative source"
        assert actual == truth, (count, slot, actual, truth)
        assert actual.part_id == "inner_door:upper:panel"
        assert actual.cell_key == "0:0"
        assert actual.nominal_y_from_box_top_mm == pytest.approx(nominal)
        assert invert_nfb_inner_door_unfolded_y(
            alias, "upper", unfolded_uv_y_mm=actual.unfolded_uv_y_mm,
        ) == pytest.approx(nominal)

    wrong_family = deepcopy(canonical)
    wrong_family["model"] = "金庫型"
    with pytest.raises(ValueError, match="requires Receiving family"):
        project_nfb_inner_door_nominal_y(
            wrong_family, "upper", layer_count=1, slot_index=0,
        )


def test_r3_8_readback_marking_lines_rejects_extra_marking_lines(tmp_path):
    """R3-8: _readback_marking_lines raises EAR_SIDE_CHECK_SAVED_MARKING_UV_LINE_EXTRA when extra MARKING lines exist."""
    import ezdxf
    from ae_engine.receiving_fixed_plate_side_check_dxf import _readback_marking_lines

    dxf_path = tmp_path / "extra_marking.dxf"
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0.0, 0.0), (10.0, 0.0), dxfattribs={"layer": "MARKING"})
    msp.add_line((0.0, 5.0), (10.0, 5.0), dxfattribs={"layer": "MARKING"})
    doc.saveas(dxf_path)

    with pytest.raises(ValueError, match="EAR_SIDE_CHECK_SAVED_MARKING_UV_LINE_EXTRA"):
        _readback_marking_lines(dxf_path, [((0.0, 0.0), (10.0, 0.0))])



def test_r3_8_readback_preserves_existing_side_marking_but_rejects_unowned_extra(tmp_path):
    """A real side sheet may contain original MARKING; it is NOT an extra EAR mark."""
    import ezdxf
    from ae_engine.receiving_fixed_plate_side_check_dxf import _readback_marking_lines
    from ae_engine.sheetmetal_drawing import DrawingScene

    source=DrawingScene()
    source.add_line((20., 5.), (30., 5.), layer="MARKING")
    document=ezdxf.new("R2010")
    space=document.modelspace()
    expected=((0., 0.), (10., 0.))
    space.add_line(*expected, dxfattribs={"layer": "MARKING"})
    space.add_line((20., 5.), (30., 5.), dxfattribs={"layer": "MARKING"})
    path=tmp_path / "baseline_and_weld_check_only.dxf"
    document.saveas(path)
    _readback_marking_lines(path, [expected], original_scene=source)
    space.add_line((40., 5.), (50., 5.), dxfattribs={"layer": "MARKING"})
    document.saveas(path)
    with pytest.raises(ValueError, match="EAR_SIDE_CHECK_SAVED_MARKING_UV_LINE_EXTRA"):
        _readback_marking_lines(path, [expected], original_scene=source)


def test_r3_8_saved_check_scene_requires_exact_one_to_one_marking_inventory(tmp_path):
    """The actual CHECK scene is the authority for *all* saved MARKING lines.

    Previous logic checked only the EAR rows plus one original subset; an
    unrelated, canonical scene-owned mark could be called an unexpected EAR.
    An extra inserted DXF entity must still fail independently.
    """
    import ezdxf
    from ae_engine.receiving_fixed_plate_side_check_dxf import _readback_marking_lines
    from ae_engine.sheetmetal_drawing import DrawingScene

    check=DrawingScene()
    weld=((0., 0.), (10., 0.))
    check.add_line(*weld, layer="MARKING")
    check.add_line((20., 5.), (30., 5.), layer="MARKING")
    check.add_line((40., 5.), (50., 5.), layer="MARKING")
    doc=ezdxf.new("R2010")
    space=doc.modelspace()
    for item in check.primitives:
        space.add_line(
            (item.p1.x, item.p1.y), (item.p2.x, item.p2.y),
            dxfattribs={"layer": "MARKING"},
        )
    path=tmp_path / "verified_check_only.dxf"
    doc.saveas(path)
    _readback_marking_lines(path, [weld], check_scene=check)
    space.add_line((90., 8.), (99., 8.), dxfattribs={"layer": "MARKING"})
    doc.saveas(path)
    with pytest.raises(ValueError, match="EAR_SIDE_CHECK_SAVED_MARKING_UV_LINE_EXTRA"):
        _readback_marking_lines(path, [weld], check_scene=check)


def test_r3_9_receiving_shared_settings_rejects_negative_and_bool_indices():
    """R3-9: setting_value, edit_setting, share_setting, and unlink_setting reject negative and bool indices."""
    from ae_engine.receiving_layout import new_receiving_layout, resize_receiving_bays
    from ae_engine.receiving_shared_settings import (
        setting_value,
        edit_setting,
        share_setting,
        unlink_setting,
    )

    layout = resize_receiving_bays(
        new_receiving_layout(width=600.0, height=800.0, depth=250.0),
        set_index=0,
        bay_count=2,
    )
    with pytest.raises(IndexError):
        setting_value(layout["sets"][0], -1, "back_panel_mode")
    with pytest.raises(IndexError):
        setting_value(layout["sets"][0], True, "back_panel_mode")
    with pytest.raises(IndexError):
        edit_setting(layout, set_index=-1, bay_index=0, kind="back_panel_mode", value="OUTSIDE")
    with pytest.raises(IndexError):
        share_setting(layout, set_index=0, bay_indices=[-1, 0], kind="back_panel_mode", source_bay_index=-1)
    with pytest.raises(IndexError):
        unlink_setting(layout, set_index=0, bay_index=-1, kind="back_panel_mode")


def test_r3_10_receiving_destructive_tail_ids_rejects_bool_and_float():
    """R3-10: receiving_destructive_tail_ids rejects bool and float counts, and layout index functions reject bool."""
    from ae_engine.receiving_layout import (
        new_receiving_layout,
        receiving_destructive_tail_ids,
        derive_bay_lock_state,
    )

    layout = new_receiving_layout(width=600.0, height=800.0, depth=250.0)
    with pytest.raises(ValueError, match="integer"):
        receiving_destructive_tail_ids(layout, set_count=True)
    with pytest.raises(ValueError, match="integer"):
        receiving_destructive_tail_ids(layout, set_count=1.5)
    with pytest.raises(ValueError, match="integer"):
        receiving_destructive_tail_ids(layout, set_index=0, bay_count=False)
    with pytest.raises(IndexError):
        derive_bay_lock_state(layout, set_index=False, bay_index=0)


def test_r3_11_box_body_piece_features_side_panel_clips_to_piece_bounds():
    """R3-11: Side-piece features in multi-piece box bodies are clipped via _clip_resolved_feature_to_piece."""
    from ae_engine.box_body_piece_features import resolve_box_body_piece_face_features
    from ae_engine.box_body_structure import resolve_box_body_structure
    from ae_engine.sheetmetal_features import CircleFeature, ProfileFeature, FeatureAnchor, Vec2

    profile = [
        {"len": 15.0, "angle": 90.0, "phase6_key": "zl1"},
        {"len": 15.0, "angle": 90.0, "phase6_key": "zl2"},
        {"len": 25.0, "angle": -90.0, "phase6_key": "fw_left"},
        {"len": 246.0, "angle": -90.0, "core": "D", "phase6_key": "d_left"},
        {"len": 596.0, "angle": -90.0, "core": "W", "phase6_key": "w_main"},
        {"len": 246.0, "angle": -90.0, "core": "D", "phase6_key": "d_right"},
        {"len": 25.0, "angle": 90.0, "phase6_key": "fw_right"},
        {"len": 15.0, "angle": 90.0, "phase6_key": "zr2"},
        {"len": 15.0, "phase6_key": "zr1"},
    ]
    structure = resolve_box_body_structure(
        profile,
        w=600.0,
        h=800.0,
        d=250.0,
        t=2.0,
        structure_state={"active_type": "three_piece_side_back_split"},
    )
    in_bounds = CircleFeature(
        diameter=20.0,
        anchor=FeatureAnchor.PANEL_CENTER,
        offset=Vec2(0.0, 0.0),
        source_type="side_ok",
    )
    out_of_bounds = CircleFeature(
        diameter=20.0,
        anchor=FeatureAnchor.PANEL_CENTER,
        offset=Vec2(9999.0, 0.0),
        source_type="side_out",
    )
    contour = (Vec2(-6, -6), Vec2(6, -6), Vec2(6, 6), Vec2(-6, 6))
    combined = ProfileFeature(
        points=contour, anchor=FeatureAnchor.PANEL_CENTER,
        offset=Vec2(0, 0), layer="CUTTING", source_type="main_plus_marking",
        layered_profiles=(("MARKING", (Vec2(-9, 0), Vec2(9, 0)), False),),
    )
    replicated = ProfileFeature(
        points=contour, anchor=FeatureAnchor.PANEL_CENTER,
        offset=Vec2(0, 25), layer="CUTTING", source_type="same_cut_once",
        layered_profiles=(("CUTTING", contour, True),),
    )
    stores = resolve_box_body_piece_face_features(
        structure,
        face_features={"left": [in_bounds, out_of_bounds, combined, replicated]},
        w=600.0,
        h=800.0,
        d=250.0,
        t=2.0,
    )
    left_key = next(k for k in stores if "left" in k)
    left_sources = [f.source_type for f in stores[left_key]]
    assert "side_ok" in left_sources
    assert "side_out" not in left_sources
    combined_layers = {
        feature.layer for feature in stores[left_key]
        if feature.source_type == "main_plus_marking"
    }
    assert combined_layers == {"CUTTING", "MARKING"}
    assert sum(1 for feature in stores[left_key]
               if feature.source_type == "same_cut_once") == 1


def test_r3_12_13_14_gui_rendering_and_dialog_fixes():
    """R3-12, R3-13, R3-14: Windows path basename, YMirroredPreviewTransform.canvas_to_world, and dialog newline strings."""
    from pathlib import Path
    from ae_engine.sheetmetal_geometry_core import Vec2
    from ae_engine.sheetmetal_features import CanvasTransform
    from gui_modules.rendering.transforms import YMirroredPreviewTransform

    # R3-12: Windows backslash basename extraction
    win_path = r"Z:\localX\assets\baseline\receiving_side.dxf"
    basename = str(win_path).replace("\\", "/").rsplit("/", 1)[-1]
    assert basename == "receiving_side.dxf"

    # R3-13: YMirroredPreviewTransform roundtrip world -> canvas -> world
    base_tf = CanvasTransform(scale=2.0, origin_x=10.0, origin_y=20.0)
    mirrored_tf = YMirroredPreviewTransform(base_tf, height=500.0)
    pt = Vec2(120.0, 175.0)
    cx, cy = mirrored_tf.world_to_canvas(pt)
    recovered = mirrored_tf.canvas_to_world(cx, cy)
    assert recovered.x == pytest.approx(pt.x)
    assert recovered.y == pytest.approx(pt.y)

    # R3-14: No double-escaped \\n in export_selected_dxf_from_3d
    src = Path("gui_modules/application/fold_designer_composition_state.py").read_text(encoding="utf-8")
    segment = src[src.index("def export_selected_dxf_from_3d"):src.index("def collect_workspace_state")]
    assert "\\\\n" not in segment

    # R3-15: _phase6_assembly_physical_dimension_lines handles pieces without fold_profile attribute
    from phase6_final_scene_projection import _phase6_assembly_physical_dimension_lines
    stub_part = SimpleNamespace(
        part_key="box_body",
        render_data=SimpleNamespace(
            pieces=(SimpleNamespace(role="left_side"), SimpleNamespace(role="right_side")),
        ),
    )
    assert _phase6_assembly_physical_dimension_lines(stub_part, thickness=2.0) == ()


def test_r3_5_receiving_alias_gets_same_saved_nameplate_datum():
    from phase6_project_file import _normalize_authoritative_door_state
    from ae_engine.cabinet_types.receiving import DOOR_NAMEPLATE_CENTER_DATUM_TOP
    saved = _normalize_authoritative_door_state({"model": "RECEIVING"})
    assert saved["door_nameplate_center_datum_top"] == DOOR_NAMEPLATE_CENTER_DATUM_TOP


def test_r3_6_same_family_alias_does_not_reapply_fixed_corner_defaults():
    from phase6_settings_transitions import family_model_transition
    from ae_engine.cabinet_types import policy
    current = {
        "model": "受電箱", "w": 700., "h": 1300., "d": 350., "t": 2.,
        "fw": 29., "fh": 25.,
    }
    plan = family_model_transition(
        "RECEIVING", "受電箱",
        new_editable=False, old_editable=False,
        input_snapshot=current,
        settings_values={k: current[k] for k in ("w", "h", "d", "t", "fw", "fh")},
        corner_state={}, corner_pair_same={},
        fixed_corner_state={"head": {"top_left": "NONE"}},
        endcap_bottom_wrap_state=None,
        assembly_type=policy.fresh_assembly_intent("受電箱"),
        current_structure=None,
    )
    assert "head" not in plan.corner_state
    assert plan.desired_structure["active_type"] == "three_piece_side_back_split"


def test_r3_10_layout_index_rejects_noninteger_before_python_indexing():
    from ae_engine.receiving_layout import (
        new_receiving_layout, derive_bay_lock_state, update_receiving_bay,
        receiving_destructive_tail_ids,
    )
    layout=new_receiving_layout(width=700, height=1300, depth=350)
    for invalid in (True, 0.0, "0", -1):
        with pytest.raises(IndexError):
            derive_bay_lock_state(layout, set_index=invalid)
        with pytest.raises(IndexError):
            update_receiving_bay(layout, set_index=0, bay_index=invalid)
    for invalid in (True, 1.0):
        with pytest.raises(ValueError):
            receiving_destructive_tail_ids(layout, set_count=invalid)


def test_r3_8_all_current_side_dxf_sinks_check_full_marking_scene():
    """Every physical DXF export must explain its EAR and existing MARKING.

    The CHECK-only path was already strict, but normal BoxBody, Formed EAR,
    Quantity/Q and multi-Bay sinks previously passed just EAR segments and
    rejected legitimate original side MARKING. No sink may silently revert to
    an EAR-only readback or disable the extra-entity guard.
    """
    import ast
    from pathlib import Path

    paths = (
        "ae_engine/receiving_fixed_plate_side_check_dxf.py",
        "ae_engine/receiving_fixed_plate_formed_manufacturing.py",
        "ae_engine/receiving_csv_quantity_manufacturing.py",
        "ae_engine/receiving_csv_multibay_manufacturing.py",
        "ae_engine/manufacturing_selected_export.py",
    )
    for path in paths:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_readback_marking_lines"
        ]
        assert calls, f"No MARKING readback call: {path}"
        assert all(any(arg.arg == "check_scene" for arg in call.keywords)
                   for call in calls), f"EAR-only readback: {path}"

    # GUI only initiates the physical operation: Engine owns DXF readback.
    gui_tree = ast.parse(
        Path("gui_modules/project/export_actions.py").read_text(encoding="utf-8")
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "save_selected_resolved_manufacturing_dxf"
        for node in ast.walk(gui_tree)
    )


@pytest.mark.parametrize("malformed", [True, 42, "back_panel_mode", []])
def test_r3_9_corrupt_persisted_shared_setting_root_cannot_reset_bay_links(malformed):
    """An explicit wrong-shaped source is not an absent setting."""
    from ae_engine.receiving_layout import new_receiving_layout, normalize_receiving_layout
    source = new_receiving_layout(width=800., height=1600., depth=350.)
    source["sets"][0]["settings"] = malformed
    with pytest.raises(ValueError, match="共享設定"):
        normalize_receiving_layout(source)
    assert source["sets"][0]["settings"] == malformed


@pytest.mark.parametrize("field, malformed", [
    ("refs", None), ("refs", []), ("refs", 42),
    ("values", None), ("values", []), ("values", True),
])
def test_r3_9_corrupt_persisted_shared_refs_values_must_not_erase_owners(field, malformed):
    from ae_engine.receiving_layout import new_receiving_layout, normalize_receiving_layout
    source = new_receiving_layout(width=800., height=1600., depth=350.)
    source["sets"][0]["settings"] = {"back_panel_mode": {field: malformed}}
    with pytest.raises(ValueError, match="共享設定"):
        normalize_receiving_layout(source)
    assert source["sets"][0]["settings"]["back_panel_mode"][field] == malformed


def test_r3_9_absent_shared_settings_retains_default_and_valid_mapping_round_trip():
    from ae_engine.receiving_layout import new_receiving_layout, normalize_receiving_layout
    source = new_receiving_layout(width=800., height=1600., depth=350.)
    pristine = normalize_receiving_layout(source)
    assert pristine["sets"][0]["bays"][0]["back_panel_mode"] == "FULL"
    source["sets"][0]["settings"] = {
        "back_panel_mode": {
            "refs": {source["sets"][0]["bays"][0]["stable_id"]: "test:mode"},
            "values": {"test:mode": "HALF"},
        },
    }
    normalized = normalize_receiving_layout(source)
    assert normalized["sets"][0]["bays"][0]["back_panel_mode"] == "HALF"
    assert normalized["sets"][0]["settings"]["back_panel_mode"]["refs"] == source["sets"][0]["settings"]["back_panel_mode"]["refs"]


@pytest.mark.parametrize(
    ("saved_source", "expected_basename"),
    [
        (r"Z:\localX\基準檔\受電箱\左側板.dxf", "左側板.dxf"),
        ("/workspace/whd/baselines/receiving_side.dxf", "receiving_side.dxf"),
    ],
)
def test_r3_12_actual_box_body_piece_preview_displays_basename_not_full_source_path(
    saved_source, expected_basename,
):
    """R3 #12: exercise the real piece renderer, not a copied string formula.

    Only the presentation hint is in scope: physical sheet geometry and
    manufacturing DXF are supplied by the existing authoritative render data.
    """
    from ae_engine.sheetmetal_drawing import DrawingScene
    from gui_modules.rendering.box_body_view import draw_box_body_piece_preview

    captions = []
    canvas = SimpleNamespace(
        winfo_width=lambda: 800,
        winfo_height=lambda: 600,
        create_text=lambda *_args, **kwargs: captions.append(kwargs["text"]),
    )
    host = SimpleNamespace(
        canvas_z=canvas,
        draw_stock_var=SimpleNamespace(get=lambda: False),
        _box_body_piece_label=lambda part_key: "左側板",
        COLOR_TEXT_MUTED="#ffffff",
    )
    physical_render = SimpleNamespace(
        material=SimpleNamespace(bounds=(0., 0., 100., 80.)),
        scene=DrawingScene(),
        metadata={"baseline_source_path": saved_source},
        warnings=(),
    )
    part = SimpleNamespace(
        role="left_side",
        render_data=physical_render,
        formed_outer_dimensions=(100., 80.),
        material_dimensions=(110., 90.),
    )
    aggregate = SimpleNamespace(pieces=(part,))
    transform = SimpleNamespace(world_to_canvas=lambda point: (point.x, point.y))

    draw_box_body_piece_preview(
        host, aggregate, part, "box_body:left_side",
        viewport=lambda *_args: (transform, 0., 0., 1., 0.),
        scene_renderer=lambda *_args, **_kwargs: None,
        annotation_drawer=lambda *_args, **_kwargs: None,
    )

    assert len(captions) == 1
    assert "專用基準：" + expected_basename in captions[0]
    assert saved_source not in captions[0]
    assert "成形：100 × 80 mm" in captions[0]
    assert host.last_box_body_face_overview == {
        "mode": "physical_piece",
        "piece_key": "box_body:left_side",
        "role": "left_side",
        "material_bounds": (0., 0., 100., 80.),
        "aggregate_piece_count": 1,
    }


@pytest.mark.parametrize("part_side", ("left", "right"))
def test_r3_14_actual_fixing_plate_source_export_warning_is_multiline_and_cancel_is_atomic(
    monkeypatch, part_side,
):
    """R3 #14: the real 3D-export entry must display a readable warning.

    Cancel cannot open a save chooser or call the source-DXF sink. This is
    presentation and routing acceptance only, not a claim of released DXF.
    """
    from tkinter import filedialog, messagebox
    from ae_engine import manufacturing_api as source_flat_api
    from gui_modules.application.fold_designer_composition_state import (
        export_selected_dxf_from_3d,
    )

    messages = []
    file_dialogs = []
    source_writes = []
    success_messages = []
    monkeypatch.setattr(
        messagebox, "askokcancel",
        lambda title, message: messages.append((title, message)) or False,
    )
    monkeypatch.setattr(
        filedialog, "asksaveasfilename",
        lambda **kw: file_dialogs.append(kw) or "should-not-write.dxf",
    )
    monkeypatch.setattr(
        source_flat_api, "save_operator_fixing_plate_source_flat_dxf",
        lambda *args: source_writes.append(args),
    )
    monkeypatch.setattr(
        messagebox, "showinfo",
        lambda *args: success_messages.append(args),
    )
    owner = SimpleNamespace(
        app=SimpleNamespace(
            designer_workspace=SimpleNamespace(
                active_part=f"base_plate:fixing_plate:{part_side}",
            )
        ),
    )

    assert export_selected_dxf_from_3d(owner) is None
    assert len(messages) == 1
    assert "來源平面圖" in messages[0][0]
    body = messages[0][1]
    assert body.count("\n") >= 3
    assert "\\n" not in body
    assert "不代表整箱正式製造放行" in body
    assert "焊接接觸及 Z" in body
    assert file_dialogs == []
    assert source_writes == []
    assert success_messages == []


@pytest.mark.parametrize(
    ("part_side", "file_label"),
    (("left", "底板固定片_左_來源平面.dxf"),
     ("right", "底板固定片_右_來源平面.dxf")),
)
def test_r3_14_actual_fixing_plate_source_export_confirm_keeps_source_only_label(
    monkeypatch, part_side, file_label,
):
    """Accepted source-flat export retains the dialog and original physical owner."""
    from tkinter import filedialog, messagebox
    from ae_engine import manufacturing_api as source_flat_api
    from gui_modules.application.fold_designer_composition_state import (
        export_selected_dxf_from_3d,
    )

    requested = []
    exported = []
    success = []
    monkeypatch.setattr(messagebox, "askokcancel", lambda *_args: True)
    monkeypatch.setattr(
        filedialog, "asksaveasfilename",
        lambda **kwargs: requested.append(kwargs) or "/tmp/source-only.dxf",
    )
    monkeypatch.setattr(
        source_flat_api, "save_operator_fixing_plate_source_flat_dxf",
        lambda key, path: exported.append((key, path)) or path,
    )
    monkeypatch.setattr(
        messagebox, "showinfo",
        lambda title, body: success.append((title, body)),
    )
    owner = SimpleNamespace(
        app=SimpleNamespace(
            designer_workspace=SimpleNamespace(
                active_part=f"base_plate:fixing_plate:{part_side}",
            )
        ),
    )

    assert export_selected_dxf_from_3d(owner) == "/tmp/source-only.dxf"
    assert requested[0]["initialfile"] == file_label
    assert exported == [(f"base_plate:fixing_plate:{part_side}", "/tmp/source-only.dxf")]
    assert len(success) == 1
    assert success[0][1].count("\n") >= 1
    assert "\\n" not in success[0][1]
    assert "不代表整箱正式製造放行" in success[0][1]


def test_r3_14_regular_part_export_still_delegates_to_existing_project_capability():
    """The fixing-plate special path must not intercept normal 3D DXF export."""
    from gui_modules.application.fold_designer_composition_state import (
        export_selected_dxf_from_3d,
    )
    calls = []
    owner = SimpleNamespace(
        app=SimpleNamespace(
            designer_workspace=SimpleNamespace(active_part="head"),
        ),
        _capabilities=SimpleNamespace(
            project=SimpleNamespace(
                export_selected_dxf=lambda: calls.append("ordinary") or "existing-export",
            ),
        ),
    )
    assert export_selected_dxf_from_3d(owner) == "existing-export"
    assert calls == ["ordinary"]


def test_r3_14_fixing_plate_source_export_real_failure_is_chinese_and_preserves_dxf(
    monkeypatch, tmp_path,
):
    """Real source-flat writer through the original 3D export callback."""
    import hashlib
    from pathlib import Path
    import ezdxf
    from tkinter import filedialog, messagebox
    from ae_engine import manufacturing_api as api
    from gui_modules.application.fold_designer_composition_state import (
        export_selected_dxf_from_3d,
    )
    from gui_modules import runtime_error_log

    root = tmp_path / "source-output"
    root.mkdir()
    errors, successes, confirms = [], [], []
    selection = SimpleNamespace(active_part="base_plate:fixing_plate:left")
    owner = SimpleNamespace(app=SimpleNamespace(designer_workspace=selection))
    target = root / "main.dxf"
    chosen = [target]
    log = tmp_path / "runtime.log"
    monkeypatch.setattr(runtime_error_log, "default_runtime_log_path", lambda: log)
    monkeypatch.setattr(messagebox, "askokcancel",
                        lambda title, body: confirms.append(body) or True)
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(chosen[0]))
    monkeypatch.setattr(messagebox, "showerror",
                        lambda title, body: errors.append((title, body)))
    monkeypatch.setattr(messagebox, "showinfo",
                        lambda title, body: successes.append((title, body)))

    def fingerprint(path):
        data = path.read_bytes()
        return hashlib.sha256(data).hexdigest(), path.stat().st_mtime_ns

    assert Path(export_selected_dxf_from_3d(owner)) == target
    original = fingerprint(target)
    direct = root / "direct.dxf"
    api.save_operator_fixing_plate_source_flat_dxf(selection.active_part, direct)
    def tags(path):
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors
        return [(e.dxftype(), e.dxf.layer, tuple(sorted(
            (k, str(v)) for k, v in e.dxfattribs().items()
            if k not in ("handle", "owner")
        )), tuple(e.get_points()) if e.dxftype() == "LWPOLYLINE" else ())
                for e in doc.modelspace()]
    assert tags(target) == tags(direct)

    # Re-selecting an actual existing DXF must not overwrite it.
    assert export_selected_dxf_from_3d(owner) is None
    assert fingerprint(target) == original
    # A real non-directory ancestor triggers an OS error, not a stubbed writer.
    chosen[0] = target / "cannot-write.dxf"
    assert export_selected_dxf_from_3d(owner) is None
    assert fingerprint(target) == original
    # Independently selectable tier preview is not a qualified source-flat sink.
    selection.active_part = "base_plate:fixing_plate:nfb_layer:0:left"
    chosen[0] = root / "tier.dxf"
    assert export_selected_dxf_from_3d(owner) is None
    assert not chosen[0].exists()
    assert len(successes) == 1
    assert len(confirms) == 4
    assert all("不代表整箱正式製造放行" in text for text in confirms)
    assert [p.name for p in sorted(root.iterdir())] == ["direct.dxf", "main.dxf"]
    assert fingerprint(target) == original
    assert len(errors) == 3
    assert "另選" in errors[0][1] and "覆寫" in errors[0][1]
    assert "資料夾" in errors[1][1]
    assert "來源" in errors[2][1] and "固定片" in errors[2][1]
    assert all("TIER_FIXING_PLATE_NEEDS_CURRENT_SOURCE_SNAPSHOT" not in body
               and "[Errno" not in body for _, body in errors)
    recorded = log.read_text(encoding="utf-8")
    assert "FileExistsError" in recorded
    assert "TIER_FIXING_PLATE_NEEDS_CURRENT_SOURCE_SNAPSHOT" in recorded


@pytest.mark.requires_tk_display
def test_r3_14_native_fixing_source_export_button(tmp_path, monkeypatch):
    """Actual saved Receiving part selected in Main, original export button and real source DXF."""
    import hashlib
    from pathlib import Path
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from ae_engine import manufacturing_api as api
    from gui_modules import runtime_error_log
    import ezdxf
    from gui import Phase6PrimaryApplication
    errors=[]; successes=[]; confirms=[]
    root=tk.Tk(); root.geometry("1400x900+0+0")
    source=Path(__file__).parent / "fixtures" / "issue3414_r5_two_bay_top_frame.p6fold"
    saved=tmp_path/"saved.p6fold"; saved.write_bytes(source.read_bytes())
    saved_before=saved.read_bytes()
    chosen=[tmp_path/"left.dxf"]
    monkeypatch.setattr(messagebox,"showerror",lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,"showwarning",lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:successes.append(a))
    monkeypatch.setattr(messagebox,"askokcancel",lambda *a,**kw:confirms.append(a) or True)
    monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
    monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(chosen[0]))
    log=tmp_path/"runtime.log"
    monkeypatch.setattr(runtime_error_log,"default_runtime_log_path",lambda:log)
    def walk(w):
        yield w
        for child in w.winfo_children():
            yield from walk(child)
    def fp(p):
        return hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
    try:
        host=Phase6PrimaryApplication(root)
        host.load_phase6_project(saved,open_designer=True);root.update()
        app=host.fold_designer_app
        keys=tuple(app.designer_workspace.available_parts)
        print("FIXING_KEYS",tuple(k for k in keys if k.startswith("base_plate:fixing_plate:")),flush=True)
        key="base_plate:fixing_plate:left"
        assert key in keys,keys
        app.activate_part(key);root.update()
        assert app.designer_workspace.active_part==key
        assert not errors, errors
        successes.clear(); confirms.clear()
        buttons=[w for w in walk(root) if isinstance(w,(ttk.Button,tk.Button)) and str(w.cget("text"))=="輸出選取的 DXF 檔案"]
        assert len(buttons)==1,[(str(w),str(w.cget("state"))) for w in buttons]
        button=buttons[0]
        assert str(button.cget("state"))!="disabled"
        button.invoke();root.update()
        print("FIRST_BUTTON",chosen[0].exists(),errors,successes,flush=True)
        assert chosen[0].is_file() and not errors and len(successes)==1
        first=chosen[0]; old=fp(first)
        direct=tmp_path/"direct.dxf";api.save_operator_fixing_plate_source_flat_dxf(key,direct)
        def tags(f):
            d=ezdxf.readfile(f); assert d.units==4 and not d.audit().errors
            return [(x.dxftype(),tuple(sorted((k,str(v)) for k,v in x.dxfattribs().items() if k not in ("handle","owner"))),tuple(x.get_points()) if x.dxftype()=="LWPOLYLINE" else ()) for x in d.modelspace()]
        assert tags(first)==tags(direct)
        button.invoke();root.update()
        chosen[0]=first/"bad.dxf";button.invoke();root.update()
        assert len(errors)==2 and "另選" in errors[0][1] and "覆寫" in errors[0][1] and "資料夾" in errors[1][1],errors
        assert fp(first)==old and saved.read_bytes()==saved_before
        assert "FileExistsError" in log.read_text(encoding="utf-8")
        assert len(confirms)==3 and all("不代表整箱正式製造放行" in v[1] for v in confirms)
        print("NATIVE_FIXING_SOURCE_REFUSALS",errors,flush=True)
    finally:
        root.destroy()
