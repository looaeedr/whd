# -*- coding: utf-8 -*-
"""Canonical GUI/worker independent Door operator → physical PartSpec (#2517).

This module does not infer door size, CornerType policy, or manufacturing
approval. The immutable DoorPartSpec retains each operator input and the
historical explicitly authored material Feature coordinate space.
"""
from __future__ import annotations

from collections.abc import Mapping
from math import isfinite

from .contracts import DoorPartSpec
from .fold_designer_snapshot_dimensions import (
    normalize_fold_designer_indicator_groups,
    normalize_fold_designer_indicator_offsets,
    project_operator_door_layout_indicator_snapshot_states,
)
from .operator_settings_transactions import (
    normalize_operator_settings_boolean,
    normalize_operator_source_dimension,
)
from .sheetmetal_part_adapters import (
    DoorFrameEdges,
    door_layout_cell_source_features,
    door_layout_export_filename,
    door_layout_source_key,
)


def _finite_operator_number(raw: object, field: str) -> float:
    """Preserve legacy signed Gap/Fold numbers; reject nonphysical coercions."""
    if isinstance(raw, bool):
        raise ValueError(f"DOOR_OPERATOR_SOURCE_INVALID: {field}")
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"DOOR_OPERATOR_SOURCE_INVALID: {field}") from exc
    if not isfinite(value):
        raise ValueError(f"DOOR_OPERATOR_SOURCE_INVALID: {field}")
    return value


def project_operator_single_door_indicator_mode(
    indicator_box_enabled: object, door_indicator_enabled: object,
) -> str:
    """Resolve the original single-Door indicator control flags in Engine.

    Preserve the legacy physical combination: both the box cutout and direct
    Door indicators can be present, as verified by the existing single-Door
    PartSpec and 2D preview tests. A serialized "false" must not select
    either physical feature; reject malformed original flags.
    """
    box = normalize_operator_settings_boolean(indicator_box_enabled)
    direct = normalize_operator_settings_boolean(door_indicator_enabled)
    if box and direct:
        return "both"
    return "indicator_box" if box else "indicator" if direct else "none"


def normalize_operator_door_nameplate_center_datum_top(raw: object) -> float | None:
    """Validate optional top datum with the same rule as canonical DoorPartSpec.

    No override (None) retains the Family-certified fallback. Explicit values
    remain signed finite mm; bool, NaN and Inf never become physical holes.
    """
    return (
        None if raw is None
        else _finite_operator_number(raw, "nameplate_center_datum_top")
    )


def build_door_operator_part_spec(
    values: Mapping[str, object],
    *,
    model_name: str | None,
    features=(),
    indicator_hole=None,
    door_indicator=None,
    door_indicator_offset=(0.0, 0.0),
    use_box_distance=False,
    corner_policy=None,
    frame_edges=None,
    indicator_window_groups=None,
    nameplate_center_datum_top=None,
    indicator_source_state=None,
    fold_designer_indicator_source=None,
) -> DoorPartSpec:
    """Preserve the existing single/multi-Door Save→Export request contract.

    The incoming row is already the selected per-cell operator W/H for a
    multi-door layout, or the single-door W/H. Physical finished-face sizes,
    corner relief, holes and 2D/3D/DXF are downstream Engine-owned resolvers.
    Source validation must occur before a canonical PartSpec is returned:
    bool, NaN and infinity must never enter a physical request. When the
    original saved Door-cell Indicator source is supplied, Engine also owns
    its physical mode, hole opening, offset and count projection.
    """
    physical = {
        key: normalize_operator_source_dimension(values[key], field=key)
        for key in ("w", "h", "t", "fw")
    }
    if fold_designer_indicator_source is not None:
        # Fold Designer's single-door legacy payload is a raw operator input,
        # never a GUI-computed CUTTING aperture, lamp group or distance mode.
        # The cell route below remains the sole owner of persisted per-cell
        # indicator state. Caller-provided physical projections are forbidden.
        if (not isinstance(fold_designer_indicator_source, Mapping)
                or indicator_source_state is not None
                or indicator_hole is not None
                or door_indicator is not None
                or indicator_window_groups is not None
                or door_indicator_offset != (0.0, 0.0)
                or use_box_distance is not False):
            raise ValueError("DOOR_OPERATOR_INDICATOR_DUPLICATE_SOURCE")
        from .manufacturing_door_indicator import indicator_box_opening_size
        raw = fold_designer_indicator_source
        enabled = normalize_operator_settings_boolean(
            raw.get("door_indicator_box_enabled", False)
        )
        box_groups = (
            normalize_fold_designer_indicator_groups(
                raw.get("indicator_layer_groups") or ()
            ) if enabled else ()
        )
        direct_source = raw.get("door_indicator_groups") or ()
        door_indicator = (
            normalize_fold_designer_indicator_groups(direct_source)
            if direct_source else None
        )
        indicator_hole = (
            indicator_box_opening_size(box_groups, thickness=physical["t"])
            if enabled else None
        )
        door_indicator_offset = raw.get("door_indicator_offset") or (0.0, 0.0)
        use_box_distance = raw.get("use_box_distance", False)
    if indicator_source_state is not None:
        # Original committed cell input is the only physical lamp/box source.
        # Reject precomputed or conflicting geometry from caller-side adapters.
        if (indicator_hole is not None or door_indicator is not None
                or indicator_window_groups is not None
                or door_indicator_offset != (0.0, 0.0)
                or use_box_distance is not False):
            raise ValueError("DOOR_OPERATOR_INDICATOR_DUPLICATE_SOURCE")
        from .fold_designer_snapshot_dimensions import (
            project_operator_door_cell_indicator_manufacturing_source,
        )
        from .manufacturing_door_indicator import indicator_box_opening_size
        physical_source = project_operator_door_cell_indicator_manufacturing_source(
            indicator_source_state
        )
        mode = physical_source["mode"]
        layer_groups = (
            tuple(physical_source["groups"][:physical_source["layers"]])
            if mode != "none" else ()
        )
        indicator_hole = (
            indicator_box_opening_size(layer_groups, thickness=physical["t"])
            if mode == "indicator_box" else None
        )
        door_indicator = layer_groups if mode == "indicator" else None
        door_indicator_offset = (
            physical_source["offset_x"], physical_source["offset_y"],
        )
        use_box_distance = physical_source["is_box_dist"]
    details = {
        key: _finite_operator_number(values[key], key)
        for key in (
            "door_gap_w", "door_gap_h", "door_fold_l", "door_fold_r",
            "door_fold_t", "door_fold_b",
        )
    }
    # Disabled Indicator controls are not physical manufacturing sources.
    # Their stale Tk/project values must neither fabricate holes nor block a
    # plain Door. Enabled lamp/box opening inputs are always strict.
    if door_indicator is None and indicator_hole is None:
        # Keep valid legacy operator settings for later UI re-enablement,
        # but ignore stale invalid disabled controls. This is never a CUTTING
        # source while both indicator modes are off.
        try:
            offsets = normalize_fold_designer_indicator_offsets(
                door_indicator_offset[0], door_indicator_offset[1],
            )
        except (TypeError, ValueError, IndexError, KeyError):
            offsets = (0.0, 0.0)
        try:
            distance_mode = normalize_operator_settings_boolean(use_box_distance)
        except (TypeError, ValueError):
            distance_mode = False
    else:
        offsets = normalize_fold_designer_indicator_offsets(
            door_indicator_offset[0], door_indicator_offset[1],
        )
        distance_mode = normalize_operator_settings_boolean(use_box_distance)
    opening = (
        None if indicator_hole is None else (
            normalize_operator_source_dimension(
                indicator_hole[0], field="w",
            ),
            normalize_operator_source_dimension(
                indicator_hole[1], field="h",
            ),
        )
    )
    groups = (
        normalize_fold_designer_indicator_groups(indicator_window_groups)
        if indicator_window_groups else None
    )
    indicator = (
        normalize_fold_designer_indicator_groups(door_indicator)
        if door_indicator else None
    )
    nameplate = normalize_operator_door_nameplate_center_datum_top(
        nameplate_center_datum_top
    )
    return DoorPartSpec(
        width=physical["w"], height=physical["h"],
        thickness=physical["t"], frame_width=physical["fw"],
        model_name=model_name,
        gap_w=details["door_gap_w"],
        gap_h=details["door_gap_h"],
        fold_left=details["door_fold_l"],
        fold_right=details["door_fold_r"],
        fold_top=details["door_fold_t"],
        fold_bottom=details["door_fold_b"],
        frame_edges=frame_edges or DoorFrameEdges(),
        features=tuple(features or ()),
        feature_space="legacy_unfolded",
        indicator_hole=opening,
        door_indicator=indicator,
        door_indicator_offset=offsets,
        use_box_distance=distance_mode,
        corner_policy=corner_policy,
        indicator_window_groups=groups,
        nameplate_center_datum_top=nameplate,
    )


def project_operator_door_layout_cell_indicator_source(cell, states):
    """Resolve one physical cell's original indicator source by Engine ID.

    Validate the complete saved inventory and aliases through the canonical
    snapshot projection, then return the authored row unchanged. GUI callers
    must pass the saved payload; an editor mirror is not a manufacturing
    fallback.
    """
    projected = project_operator_door_layout_indicator_snapshot_states(states)
    key = door_layout_source_key(cell)
    if key not in projected:
        return None

    from .door_layout_physical_remap import _canonical_remap_cell_key
    for source_key, source in states.items():
        if _canonical_remap_cell_key(source_key) == key:
            return source
    raise ValueError("DOOR_LAYOUT_INDICATOR_SOURCE_IDENTITY_LOST")


def plan_operator_multi_door_layout_export(
    cells, values, *, model_name, door_layout_features,
    door_layout_indicator_states, corner_policy=None,
    nameplate_center_datum_top=None,
) -> tuple[tuple[str, DoorPartSpec], ...]:
    """Bind live committed cell sources to canonical PartSpecs and filenames.

    This plan never reads or invents persisted part rows, nor stages files.
    The saved-project resolver remains responsible for saved-row reconciliation.
    """
    base = dict(values)
    features = dict(door_layout_features)
    indicators = door_layout_indicator_states
    plan = []
    names = set()
    for cell in cells:
        filename = door_layout_export_filename(cell)
        if filename in names:
            raise ValueError("DOOR_LAYOUT_EXPORT_DUPLICATE_CELL")
        names.add(filename)
        spec = build_door_operator_part_spec(
            dict(base, w=cell.start_width, h=cell.start_height),
            model_name=model_name,
            features=door_layout_cell_source_features(cell, features),
            frame_edges=cell.edges,
            indicator_source_state=project_operator_door_layout_cell_indicator_source(
                cell, indicators,
            ),
            corner_policy=corner_policy,
            nameplate_center_datum_top=nameplate_center_datum_top,
        )
        plan.append((filename, spec))
    return tuple(plan)


def _validate_door_cell_indicator_parent_fit(
    cell, values, state, *, model_name, features, corner_policy,
    nameplate_center_datum_top,
):
    """Validate fit against the same physical parent used for component output."""
    from .manufacturing_door_indicator import (
        door_finished_face_size,
        validate_operator_indicator_state_fit,
    )

    parent = build_door_operator_part_spec(
        dict(values, w=cell.start_width, h=cell.start_height),
        model_name=model_name, frame_edges=cell.edges, features=features,
        indicator_source_state=state, corner_policy=corner_policy,
        nameplate_center_datum_top=nameplate_center_datum_top,
    )
    width, height = door_finished_face_size(parent)
    validate_operator_indicator_state_fit(
        state, finished_width=width, finished_height=height, thickness=values["t"],
    )


def validate_operator_multi_door_indicator_export_fit(
    cells, values, *, model_name, door_layout_features,
    door_layout_indicator_states, corner_policy=None,
    nameplate_center_datum_top=None,
):
    """Preserve the whole-layout safety gate before Main opens a file picker.

    This is deliberately broader than the component export plan: Main also
    rejects an invalid direct indicator on an otherwise unselected parent door.
    """
    from .fold_designer_snapshot_dimensions import (
        project_operator_door_cell_indicator_manufacturing_source,
    )

    for cell in cells:
        key = door_layout_source_key(cell)
        state = project_operator_door_cell_indicator_manufacturing_source(
            door_layout_indicator_states.get(key),
        )
        if state["mode"] == "none":
            continue
        _validate_door_cell_indicator_parent_fit(
            cell, values, state, model_name=model_name,
            features=door_layout_features.get(key, ()), corner_policy=corner_policy,
            nameplate_center_datum_top=nameplate_center_datum_top,
        )


def plan_operator_multi_door_indicator_export(
    cells, values, *, model_name, door_layout_features,
    door_layout_indicator_states, indicator_box_features, indicator_door_features,
    corner_policy=None, nameplate_center_datum_top=None, export_box=True, export_door=True,
):
    """Resolve the complete component plan before any writer creates a sheet."""
    from .fold_designer_snapshot_dimensions import (
        project_operator_door_cell_indicator_manufacturing_source,
    )
    from .manufacturing_door_indicator import indicator_small_door_operator_spec
    from .operator_auxiliary_part_specs import build_indicator_box_operator_part_spec
    from .sheetmetal_part_adapters import door_layout_indicator_export_filename

    plan, names = [], set()
    for cell in cells:
        key = door_layout_source_key(cell)
        state = project_operator_door_cell_indicator_manufacturing_source(
            door_layout_indicator_states.get(key),
        )
        if state["mode"] != "indicator_box":
            continue
        filename = door_layout_export_filename(cell)
        if filename in names:
            raise ValueError("DOOR_LAYOUT_EXPORT_DUPLICATE_CELL")
        names.add(filename)
        _validate_door_cell_indicator_parent_fit(
            cell, values, state, model_name=model_name,
            features=door_layout_features.get(key, ()), corner_policy=corner_policy,
            nameplate_center_datum_top=nameplate_center_datum_top,
        )
        groups = tuple(state["groups"][:state["layers"]])
        if export_box:
            plan.append((
                door_layout_indicator_export_filename(cell, part_kind="indicator_box"),
                build_indicator_box_operator_part_spec(
                    values, groups, features=indicator_box_features.get(key, ()),
                ),
            ))
        if export_door:
            spec, _ = indicator_small_door_operator_spec(
                groups, thickness=values["t"], frame_width=values["fw"],
                door_gap_w=values["door_gap_w"], door_gap_h=values["door_gap_h"],
                indicator_door_fold=values.get("indicator_door_fold"),
                features=indicator_door_features.get(key, ()),
            )
            plan.append((door_layout_indicator_export_filename(cell, part_kind="indicator_door"), spec))
    return tuple(plan)
