"""Application orchestration for authoritative 2D render snapshots.

This module does not define manufacturing/part-spec authority.  It coordinates
host-owned state and host-owned T7 authority into immutable presentation payloads
consumed by gui_modules.rendering.
"""

from ae_engine import manufacturing_api


def _collect_live_indicator_groups(layer_var, group_vars, *, label):
    """Collect operator controls; Engine alone validates physical group counts.

    The live 2D preview must obey the same positive-integral source contract
    as Fold Designer Save→Reload. Do not coerce bool, fraction or zero into a
    plausible 1-layer manufacturing source.
    """
    try:
        count = manufacturing_api.normalize_fold_designer_indicator_groups(
            (layer_var.get(),)
        )[0]
        raw_groups = [group_vars[i].get() for i in range(count)]
        return manufacturing_api.normalize_fold_designer_indicator_groups(
            raw_groups
        )
    except Exception as exc:
        raise ValueError(
            f"{label}層數／組數無效，不可省略或捏造實體孔位"
        ) from exc


def _collect_single_door_indicator_inputs(host, mode, *, thickness):
    # Only active Tk controls are inputs. The Engine chooses the physical rows
    # and the opening size for both callers, not this capture adapter.
    box_groups = (_collect_live_indicator_groups(
        host.indicator_l_var, host.indicator_layer_g_vars, label="指示燈盒",
    ) if mode in ("indicator_box", "both") else ())
    direct_groups = (_collect_live_indicator_groups(
        host.door_indicator_l_var, host.door_indicator_layer_g_vars, label="門上指示燈",
    ) if mode in ("indicator", "both") else ())
    return manufacturing_api.project_operator_single_door_indicator_inputs(
        mode, thickness=thickness, box_groups=box_groups, direct_groups=direct_groups,
    )


def indicator_box_render_snapshot(host, val):
    layer_groups = _collect_live_indicator_groups(
        host.indicator_l_var, host.indicator_layer_g_vars, label="指示燈盒"
    )
    spec = host._indicator_box_part_spec(
        val, layer_groups, features=host.surface_features["indicator_box"]
    )
    context = host._manufacturing_context(draw_stock=False)
    render_data = host._authoritative_render_data(spec, context)
    bounds = tuple(float(v) for v in render_data.material.bounds)
    return {
        "render_data": render_data,
        "bounds": bounds,
        "layer_groups": layer_groups,
        "baseline_label": manufacturing_api.operator_indicator_shared_baseline_source_label("盒子.dxf"),
    }


def indicator_door_render_snapshot(host, val):
    layer_groups = _collect_live_indicator_groups(
        host.indicator_l_var, host.indicator_layer_g_vars, label="指示燈盒"
    )
    spec, context = host._indicator_door_part_spec_from_values(
        val, layer_groups, features=host.surface_features["indicator_door"]
    )
    render_data = host._authoritative_render_data(spec, context)
    bounds = tuple(float(v) for v in render_data.material.bounds)
    finished_size = manufacturing_api.door_finished_face_size(spec, context)
    return {
        "render_data": render_data,
        "bounds": bounds,
        "finished_size": tuple(float(v) for v in finished_size),
    }


def door_layout_overview_snapshot(host, render_data_by_part_key=None):
    try:
        total_w = manufacturing_api.normalize_operator_source_dimension(
            host.w_var.get(), field="w",
        )
        total_h = manufacturing_api.normalize_operator_source_dimension(
            host.h_var.get(), field="h",
        )
        columns = host.get_door_layout_columns()
        cells = host.get_door_layout_cells()
        val = host.get_float_values()
    except Exception as exc:
        return {"error": exc}

    cell_payloads = {}
    if render_data_by_part_key is not None:
        # Engine alone owns stable physical Door key, peer source validity
        # and bounds. GUI only selects how the read-only rows are painted.
        for peer in manufacturing_api.project_operator_door_layout_peer_cells(
            cells, render_data_by_part_key,
        ):
            key = (peer.column_index, peer.row_index)
            cell_payloads[key] = (
                {"mode": "peer", "scene": peer.scene,
                 "width": peer.width, "height": peer.height}
                if peer.present else {"mode": "none"}
            )
    else:
        for cell in cells:
            column_index = int(cell.column_index)
            row_index = int(cell.row_index)
            key = f"{column_index}:{row_index}"
            result = host._door_layout_cell_result(cell, val)
            baseline_scene, _baseline_status = host._door_layout_baseline_scene(cell, val)
            resolved = host._door_layout_cell_resolved_features(cell, result, key)
            cell_payloads[(column_index, row_index)] = {
                "mode": "local",
                "scene": baseline_scene,
                "resolved": resolved,
                "width": float(result.width),
                "height": float(result.height),
            }

    baseline_model = host._baseline_source_model() or ""
    return {
        "error": None,
        "total_w": total_w,
        "total_h": total_h,
        "columns": columns,
        "cells": cells,
        "val": val,
        "selected_key": host.door_layout_selected_var.get(),
        "cell_payloads": cell_payloads,
        "baseline_status": manufacturing_api.operator_baseline_source_label(baseline_model, "門.dxf"),
    }


def door_layout_divider_frame_snapshot(host, columns, val):
    # Only collect operator/project input; Engine owns canonical divider,
    # inner-door-frame and assembled world placement identities.
    project_snapshot = host._compose_phase6_project_snapshot_from_main_gui()
    baseline_model = host._baseline_source_model() if hasattr(host, "_baseline_source_model") else ""
    return manufacturing_api.project_operator_door_divider_frame_preview(
        project_snapshot, columns, val,
        layout_scope=getattr(host, "door_layout_scope", "main"),
        handle_edges=getattr(host, "door_layout_handle_edges", {}),
        model_name=baseline_model,
    )


def single_door_render_snapshot(host):
    door_val = {
        "w": manufacturing_api.normalize_operator_source_dimension(
            host.w_var.get(), field="w",
        ),
        "h": manufacturing_api.normalize_operator_source_dimension(
            host.h_var.get(), field="h",
        ),
        "t": manufacturing_api.normalize_operator_source_dimension(
            host.t_var.get(), field="t",
        ),
        "fw": manufacturing_api.normalize_operator_source_dimension(
            host.fw_z_var.get(), field="fw",
        ),
        "door_gap_w": host.door_gap_w_var.get(),
        "door_gap_h": host.door_gap_h_var.get(),
        "door_fold_l": host.door_fold_l_var.get(),
        "door_fold_r": host.door_fold_r_var.get(),
        "door_fold_t": host.door_fold_t_var.get(),
        "door_fold_b": host.door_fold_b_var.get(),
    }

    mode = manufacturing_api.project_operator_single_door_indicator_mode(
        host.is_indicator_box_var.get(), host.is_door_indicator_var.get(),
    )
    indicator_hole, door_indicator = _collect_single_door_indicator_inputs(
        host, mode, thickness=door_val["t"],
    )

    spec = host._single_door_part_spec(
        door_val, indicator_hole=indicator_hole, door_indicator=door_indicator
    )
    render_context = host._manufacturing_context(draw_stock=False)
    render_data = host._authoritative_render_data(spec, render_context)
    bounds = tuple(float(v) for v in render_data.material.bounds)
    minx, miny, maxx, maxy = bounds
    if maxx - minx <= 0 or maxy - miny <= 0:
        raise ValueError("門板 Final Part Geometry 尺寸無效")

    finished_context = host._manufacturing_context(draw_stock=False)
    finished_size = tuple(
        float(v) for v in manufacturing_api.door_finished_face_size(spec, finished_context)
    )

    indicator_groups = tuple(door_indicator or ())
    (indicator_context, indicator_layout, x_guide, y_guide) = (
        manufacturing_api.project_operator_door_indicator_guides(
            finished_size, door_val, indicator_groups, spec,
            offset_x=host.door_indicator_offset_x,
            offset_y=host.door_indicator_offset_y,
        )
    )

    return {
        "render_data": render_data,
        "bounds": bounds,
        "finished_size": finished_size,
        "door_val": door_val,
        "model_name": spec.model_name,
        "frame_edges": spec.frame_edges,
        "indicator_context": indicator_context,
        "indicator_groups": indicator_groups,
        "indicator_layout": indicator_layout,
        "x_guide": x_guide,
        "y_guide": y_guide,
    }


def base_plate_render_snapshot(host, val):
    # The primary 2D BasePlate tab used to regenerate the generic cabinet
    # panel from legacy shrink variables even after receiving NFB Confirm All
    # had committed two different physical tier Base Plates in FoldDesigner.
    # The currently resolved real FinalScene owns both 2D/3D materials.
    designer = getattr(host, "fold_designer_app", None)
    current = getattr(designer, "_phase6_input_snapshot", None)
    if manufacturing_api.uses_operator_receiving_committed_2d_source(current):
        resolver = getattr(designer, "_phase6_resolve_manufacturing_geometry", None)
        if not callable(resolver):
            raise ValueError("受電箱底板缺少已提交的製造幾何來源")
        resolved = resolver()
        workspace = getattr(designer, "designer_workspace", None)
        return manufacturing_api.project_receiving_base_plate_2d_snapshot(
            current, resolved,
            active_part=getattr(workspace, "active_part", ""),
        )
    shrink_top = host.base_plate_shrink_top_var.get()
    shrink_bottom = host.base_plate_shrink_bottom_var.get()
    shrink_left = host.base_plate_shrink_left_var.get()
    shrink_right = host.base_plate_shrink_right_var.get()
    bend = host.base_plate_bend_var.get()
    spec_val = dict(val)
    spec_val.update({
        "base_plate_shrink_top": shrink_top,
        "base_plate_shrink_bottom": shrink_bottom,
        "base_plate_shrink_left": shrink_left,
        "base_plate_shrink_right": shrink_right,
        "base_plate_bend": bend,
    })
    spec = host._base_plate_part_spec(spec_val)
    context = host._manufacturing_context(draw_stock=False)
    render_data = host._authoritative_render_data(spec, context)
    bounds = tuple(float(v) for v in render_data.material.bounds)
    minx, miny, maxx, maxy = bounds
    world_bounds, box_rect = manufacturing_api.project_legacy_base_plate_2d_bounds(
        bounds, width=val["w"], height=val["h"],
        shrink_left=spec.shrink_left, shrink_bottom=spec.shrink_bottom,
        bend=spec.bend,
    )
    return {
        "render_data": render_data,
        "bounds": bounds,
        "world_bounds": tuple(float(v) for v in world_bounds),
        "box_rect": box_rect,
        "bend": spec.bend,
    }


def box_body_render_snapshot(host, val, *, face_dimensions_fn=None):
    # Primary GUI is a presentation shell when a Receiving FoldDesigner
    # workspace is open. The side mother-sheet must be the SAME physical
    # source as its NFB/EAR world-contact solver. Rebuilding a different
    # legacy BoxBody from main GUI controls can make the 2D SIDE source
    # disagree with the committed FoldDesigner geometry, hiding MARKING.
    designer = getattr(host, "fold_designer_app", None)
    current = getattr(designer, "_phase6_input_snapshot", None)
    if manufacturing_api.uses_operator_receiving_committed_2d_source(current):
        resolve = getattr(designer, "_phase6_resolve_manufacturing_geometry", None)
        if not callable(resolve):
            raise ValueError("受電箱側板 2D 缺少 FoldDesigner 實體製造來源")
        render_data = manufacturing_api.project_receiving_box_body_2d_source(
            resolve()
        )
    else:
        spec = host._box_body_part_spec(val)
        render_data = host._authoritative_render_data(
            spec, host._manufacturing_context(draw_stock=False)
        )
    selected_piece_key = host._refresh_box_body_piece_tabs_2d(render_data)
    piece_keys, selected_piece = manufacturing_api.project_box_body_2d_piece_inventory(
        render_data, selected_piece_key,
    )
    if selected_piece is not None:
        # #1503: only the selected Receiving physical SIDE gets a
        # display-only source-world->UV EAR weld footprint. Production
        # BoxBody data and DXF inventory remain the original render_data.
        blocker = None
        if selected_piece_key in {"box_body:left_side", "box_body:right_side"}:
            from .receiving_ear_side_2d import present_receiving_ear_side_piece_2d
            selected_piece, blocker = present_receiving_ear_side_piece_2d(
                host, render_data, selected_piece, selected_piece_key,
            )
        return {
            "mode": "piece",
            "render_data": render_data,
            "piece": selected_piece,
            "piece_key": selected_piece_key,
            "ear_marking_preview_blocker": blocker,
        }

    bounds = tuple(float(v) for v in render_data.material.bounds)
    contexts = getattr(render_data, "box_body_face_contexts", None)
    if not contexts:
        raise ValueError("authoritative Box Body face contexts unavailable")
    baseline = host._baseline_source_model()
    return {
        "mode": "aggregate",
        "render_data": render_data,
        "bounds": bounds,
        "contexts": contexts,
        "selected_face": host.box_body_face_selected_var.get(),
        "baseline_status": manufacturing_api.operator_box_body_baseline_source_label(baseline),
        "dimensions": (
            face_dimensions_fn or manufacturing_api.project_operator_box_body_face_dimensions
        )(w=val["w"], h=val["h"], d=val["d"]),
        "piece_keys": piece_keys,
    }


def end_cap_render_snapshot(host, val, *, part_label="封頭/尾", is_tail=False):
    baseline = host._baseline_source_model()
    spec = host._end_cap_part_spec(val, is_tail=is_tail)
    context = host._manufacturing_context(draw_stock=False)
    render_data = host._authoritative_render_data(spec, context)
    bounds = tuple(float(v) for v in render_data.material.bounds)
    if manufacturing_api.is_unknown_operator_model(host.baseline_var.get()):
        baseline_hint = " (自訂 / Final Part Geometry)"
    elif baseline:
        baseline_hint = f" ({baseline} Final Part Geometry)"
    else:
        baseline_hint = " (Y-Cap Final Part Geometry)"
    return {
        "render_data": render_data,
        "bounds": bounds,
        "baseline_hint": baseline_hint,
        "part_label": part_label,
        # Display the same physical identity selected by the Engine PartSpec.
        "is_tail": spec.is_tail,
    }
