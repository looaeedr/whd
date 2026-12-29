# -*- coding: utf-8 -*-
"""Canonical input part inventory for GUI/headless ManufacturingResolveRequest.

Only the Engine can decide source-proven Receiving Base Plate or fixing-ear
part ownership. Returned IDs are RAW request inputs, never a manufacture
release or duplicate derived/tier/PAD manufacturing part.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .physical_part_identity import is_box_body_physical_piece_key
from .custom_part_catalog import is_custom_part
from .cabinet_types.policy import canonical_family_name
from .receiving_base_plate_config import receiving_base_plate_values
from .receiving_base_fixing_plate import receiving_base_fixing_plate_previews


@dataclass(frozen=True)
class OperatorManufacturingPartSourcePlan:
    """Canonical physical-part identity route, not manufacturing authorization.

    A GUI can acquire operator values, call selected public Engine factories,
    and retain display caches; it cannot infer physical identity from part IDs.
    """
    requires_custom_default_profile: bool
    requires_direct_part_spec: bool
    needs_committed_relief: bool
    input_adapter: str
    render_source: str


def plan_operator_manufacturing_part_source(part_key, *, has_saved_profiles=True):
    """Share one physical part source classifier across GUI and headless clients.

    Routing is intentionally compatible with the existing operator endpoints.
    Source validation (Family, baseline SHA, Spec/Part identity, 2D/3D/DXF)
    still belongs to each called Engine factory; a recognized ID is no permit.
    """
    key = str(part_key or "")
    is_custom = is_custom_part(key)
    endcap = key in ("head", "tail")
    if key.startswith("nfb_pad:"):
        render_source = "nfb_pad"
    elif key.startswith("base_plate:fixing_plate:"):
        render_source = "fixing_plate"
    elif key.startswith("box_body:divider:"):
        render_source = "divider"
    elif key.startswith("inner_door:") and key.endswith(":panel"):
        render_source = "inner_panel"
    elif key.startswith("inner_door:") and key.endswith("_frame"):
        render_source = "inner_frame"
    else:
        render_source = "part_spec"
    if key.startswith("indicator"):
        input_adapter = "indicator"
    elif key.startswith("box_body:part:"):
        input_adapter = "multipart"
    elif key.startswith("door:"):
        input_adapter = "door"
    else:
        input_adapter = "raw"
    return OperatorManufacturingPartSourcePlan(
        requires_custom_default_profile=bool(is_custom and not has_saved_profiles),
        requires_direct_part_spec=bool(endcap or is_custom),
        needs_committed_relief=endcap,
        input_adapter=input_adapter,
        render_source=render_source,
    )


def canonical_manufacturing_request_part_keys(
    snapshot, available_parts, *, selected_export_flags=None,
):
    """Resolve source-backed RAW inputs; optionally scope a Receiving export."""
    values = tuple(available_parts or ())
    # A selected logical Door may be represented by a saved multi-door grid.
    # Keep that physical source at the Engine request boundary so ordinary
    # FinalScene resolution and Quantity export use the same per-cell IDs as
    # the public multi-door PartSpec planner. The persisted grid is the only
    # authority here; never borrow the Primary editor's live cell mirror.
    if (isinstance(snapshot, Mapping) and "door" in values
            and canonical_family_name(snapshot) != "受電箱"):
        from .operator_settings_transactions import normalize_operator_settings_boolean
        if normalize_operator_settings_boolean(snapshot.get("multi_door_enabled", False)):
            from .sheetmetal_part_adapters import derive_door_layout_cells, door_layout_part_key

            from .door_layout_feature_projection import project_operator_saved_door_layout_columns

            columns = project_operator_saved_door_layout_columns(
                snapshot.get("door_layout_columns"),
            )
            if columns:
                door_keys = tuple(
                    door_layout_part_key(cell)
                    for cell in derive_door_layout_cells(columns)
                )
                expanded_values = []
                for key in values:
                    if key == "door":
                        expanded_values.extend(door_keys)
                    else:
                        expanded_values.append(key)
                values = tuple(expanded_values)

    receiving_submitted = (
        isinstance(snapshot, Mapping)
        and canonical_family_name(snapshot) == "受電箱"
        and snapshot.get("nfb_config_submitted") is True
    )
    if receiving_submitted and "base_plate" not in values:
        try:
            source = receiving_base_plate_values(snapshot)
        except (ValueError, TypeError, KeyError):
            source = None
        if source is not None:
            values = values + ("base_plate",)

    if (receiving_submitted
            and isinstance(snapshot.get("nfb_config"), Mapping)
            and snapshot["nfb_config"].get("layer_count") == 2):
        try:
            verified = tuple(receiving_base_fixing_plate_previews(
                snapshot, available_parts=("base_plate",),
            ))
        except ValueError as exc:
            if str(exc) != "EAR_Z_NFB_SOURCE_IDENTITY_DRIFT":
                raise
            verified = ()
        if len(verified) == 4 and len({item.part_id for item in verified}) == 4:
            values = tuple(
                item for item in values
                if not str(item).startswith("base_plate:fixing_plate:")
            ) + tuple(item.part_id for item in verified)

    canonical = tuple(
        str(key) for key in values
        if str(key or "")
        and not is_box_body_physical_piece_key(key)
        and not str(key).startswith("base_plate:nfb_layer:")
        and not str(key).startswith("nfb_pad:")
    )
    if selected_export_flags is None:
        return canonical

    # Only exclude a demonstrably independent, unselected root BasePlate.
    # Keep all other sources, including shared divider/frame Joint inputs.
    # Committed NFB, tier/base children and PAD retain full validation. The
    # independent fixing-plate source alone does not require root BasePlate
    # rendering in an unsubmitted Bay. This is not export admission.
    from .manufacturing_export_selection import (
        normalize_operator_selected_export_flags, resolved_export_intention_key,
    )
    flags = normalize_operator_selected_export_flags(selected_export_flags)
    submitted = snapshot.get("nfb_config_submitted") if isinstance(snapshot, Mapping) else None
    if (not isinstance(snapshot, Mapping)
            or canonical_family_name(snapshot) != "受電箱"
            or "base_plate" not in canonical
            or flags.get("base_plate", False)
            or (submitted is not None and submitted is not False)):
        return canonical
    if any(
        str(key) != "base_plate" and (
            resolved_export_intention_key(key) == "base_plate"
            or plan_operator_manufacturing_part_source(key).render_source == "nfb_pad"
        )
        for key in values
    ):
        return canonical

    # Resolve the same full graph as the manufacturing resolver *before*
    # omitting anything: an existing Joint to the base makes it necessary.
    from .assembly_joint import resolve_manufacturing_joint_graph
    graph = resolve_manufacturing_joint_graph(snapshot, canonical)
    if any("base_plate" in (joint.subject_part, joint.target_part)
           for joint in graph.joints):
        return canonical
    return tuple(key for key in canonical if key != "base_plate")


def selected_endcap_marking_request_part_keys(snapshot, available_parts, selected_part):
    """Select the body and committed endcaps needed for one marking stock."""
    if selected_part not in ("head", "tail"):
        raise ValueError("selected endcap source requires head or tail")
    canonical = canonical_manufacturing_request_part_keys(snapshot, available_parts)
    if selected_part not in canonical or "box_body" not in canonical:
        raise ValueError("selected endcap and box body sources are required")
    dependencies = {"box_body", "head", "tail"}
    if (canonical_family_name(snapshot) == "受電箱"
            and snapshot.get("nfb_config_submitted") is True
            and "base_plate" in tuple(available_parts or ())):
        # The committed CSV resolver must validate its actual saved material.
        # Only forward a base plate already present in the canonical inventory.
        dependencies.add("base_plate")
    return tuple(key for key in canonical if key in dependencies)
