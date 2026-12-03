"""Headless physical export selection and Receiving Bay coordinate authority.

GUI/CADSplit submit intents and source-resolved assembly pieces. Physical owner
mapping and world-to-local de-translation belong to WHD Engine alone.
"""
from dataclasses import replace
from collections.abc import Mapping

from .live_cabinet_family import resolve_live_cabinet_family
from .operator_settings_transactions import normalize_operator_settings_boolean


def normalize_operator_selected_export_flags(flags):
    """Decode exact operator DXF checkbox source before physical selection."""
    if not isinstance(flags, Mapping):
        raise TypeError("SELECTED_EXPORT_OPERATOR_FLAGS_REQUIRED")
    return {
        str(key): normalize_operator_settings_boolean(value)
        for key, value in flags.items()
    }




def logical_part_present(existing_parts, logical_key):
    """Engine-owned physical stable-ID projection for old logical GUI panels.

    A fixing plate does not imply an actual BasePlate; physical NFB tier 0/1
    and inner-door panel identities retain the original compatibility rules.
    This is presence evidence, never manufacturing/export certification.
    """
    existing = set(str(key) for key in (existing_parts or ()))
    key = str(logical_key or "")
    if key == "door":
        return ("door" in existing
                or any(item.startswith("door_c") for item in existing)
                or any(item.startswith("inner_door:") for item in existing))
    if key == "base_plate":
        return ("base_plate" in existing
                or any(item.startswith("base_plate_c") for item in existing)
                or any(item in {
                    "base_plate:nfb_layer:0", "base_plate:nfb_layer:1"
                } for item in existing))
    if key == "box_body":
        return "box_body" in existing or any(
            item.startswith("box_body:") for item in existing
        )
    return key in existing


def _saved_multi_door_indicator_component_kinds(snapshot):
    """Return component kinds owned by saved physical Door-cell sources.

    The Main GUI's legacy presence list has only logical ``door`` rows. A
    saved multi-door IndicatorBox is a per-cell component source and is not a
    Workspace root part. Resolve its cells and states here so checkboxes are
    enabled by the same saved identity the Engine component planner consumes,
    never by a stale GUI presence mirror.
    """
    if not isinstance(snapshot, Mapping):
        return frozenset()
    if not normalize_operator_settings_boolean(
        snapshot.get("multi_door_enabled", False)
    ):
        return frozenset()

    from .door_operator_part_spec import _saved_multi_door_indicator_export_inputs
    cells, _door_features, states, _box_features, _small_door_features = (
        _saved_multi_door_indicator_export_inputs(snapshot)
    )
    from .sheetmetal_part_adapters import door_layout_source_key
    for cell in cells:
        state = states.get(door_layout_source_key(cell))
        if state is not None and state["mode"] == "indicator_box":
            # Both exported physical components are children of this exact
            # saved IndicatorBox cell; direct Door indicators do not create
            # either independent component.
            return frozenset(("indicator_box", "indicator_door"))
    return frozenset()


def selected_project_export_flags(
    input_snapshot, existing_parts, workspace_parts, requested_flags,
    *, has_indicator_box=False,
):
    """Reconcile operator checkboxes with real available physical part IDs.

    Only a committed Receiving NFB source may augment the *old GUI presence
    mirror* with actual live tier bases or inner-door physical owners.
    This is a selection projection: each exporter must verify its current
    Family, source, actual FinalScene and certified DXF output independently.
    """
    if not isinstance(requested_flags, Mapping):
        raise TypeError("PROJECT_EXPORT_OPERATOR_FLAGS_REQUIRED")
    flags = normalize_operator_selected_export_flags(requested_flags)
    indicator_present = normalize_operator_settings_boolean(has_indicator_box)
    existing = set(existing_parts or ())
    real_parts = set(existing)
    if (isinstance(input_snapshot, Mapping)
            and resolve_live_cabinet_family(input_snapshot) == "受電箱"
            and input_snapshot.get("nfb_config_submitted") is True):
        real_parts.update(
            part for part in tuple(workspace_parts or ())
            if str(part).startswith(("base_plate:nfb_layer:", "inner_door:"))
        )
    result = {}
    for key in ("box_body", "head", "tail"):
        # Preserve the original main-screen physical-root checkbox contract.
        result[key] = bool(flags.get(key) and key in existing)
    for key in ("door", "base_plate"):
        result[key] = bool(
            flags.get(key) and logical_part_present(real_parts, key)
        )
    saved_multi_door = (
        isinstance(input_snapshot, Mapping)
        and normalize_operator_settings_boolean(
            input_snapshot.get("multi_door_enabled", False)
        )
    )
    if saved_multi_door:
        indicator_components = _saved_multi_door_indicator_component_kinds(
            input_snapshot,
        )
        for key in ("indicator_box", "indicator_door"):
            result[key] = bool(flags.get(key) and key in indicator_components)
    else:
        # Preserve the legacy single-Door checkbox/presence contract.
        for key in ("indicator_box", "indicator_door"):
            result[key] = bool(
                flags.get(key) and key in existing and indicator_present
            )
    return result



from .contracts import ResolvedManufacturingGeometry, ResolvedManufacturingPart
from .receiving_layout import receiving_bay_assembly_offsets


def resolved_export_intention_key(part_key):
    """Map canonical physical source identity onto operator export intent."""
    key = str(part_key or "").strip()
    if key == "box_body" or key.startswith("box_body:"):
        return "box_body"
    if key in ("head", "tail"):
        return key
    if key == "door" or key.startswith("door_") or key.startswith("inner_door:"):
        return "door"
    if (key == "base_plate" or key.startswith("base_plate_")
            or key.startswith("base_plate:nfb_layer:")):
        return "base_plate"
    if key == "indicator_box" or key.startswith("indicator_box_"):
        return "indicator_box"
    if key == "indicator_door" or key.startswith("indicator_door_"):
        return "indicator_door"
    return None


def receiving_export_part_selected(part_key, flags):
    """A shared physical C divider belongs to the BoxBody AND inner-door frame.

    The canonical WHD Part/FinalScene remains unchanged. Selecting either the
    BoxBody or Door assembly must not silently drop this same verified blank.
    This selects existing physical inventory only, never fabricates a divider.
    """
    key = str(part_key or "").strip()
    validated_flags = normalize_operator_selected_export_flags(flags)
    if key.startswith("box_body:divider:"):
        return validated_flags.get("box_body", False) or validated_flags.get("door", False)
    return validated_flags.get(resolved_export_intention_key(key), False)


def select_resolved_export_geometry(resolved_geometry, flags, *, include_quantity_custom=False):
    """Filter actual physical inventory without manufacturing a missing part."""
    validated_flags = normalize_operator_selected_export_flags(flags)
    from .custom_part_catalog import is_custom_part
    if type(include_quantity_custom) is not bool:
        raise ValueError("QUANTITY_CUSTOM_SELECTION_INVALID")
    selected = tuple(
        part for part in tuple(getattr(resolved_geometry, "parts", ()) or ())
        if receiving_export_part_selected(part.part_key, validated_flags)
        or (include_quantity_custom and is_custom_part(part.part_key))
    )
    return replace(resolved_geometry, parts=selected)


def resolve_receiving_bay_local_export_geometry(
    assembly_parts, saved_layout, *, set_index: int, bay_index: int,
) -> ResolvedManufacturingGeometry:
    """Remove exactly one certified Set/Bay XYZ translation before DXF.

    An incomplete or nonfinite world offset must never be truncated by zip()
    or carried as a fake local manufacturing placement. The source scene's
    original physical parts and render data remain unchanged.
    """
    from math import isfinite

    anchors = receiving_bay_assembly_offsets(saved_layout, set_index=set_index)
    if type(bay_index) is not int or not 0 <= bay_index < len(anchors):
        raise IndexError("RECEIVING_BAY_EXPORT_INDEX_INVALID")
    anchor = tuple(float(value) for value in anchors[bay_index])
    if len(anchor) != 3 or not all(isfinite(value) for value in anchor):
        raise ValueError("RECEIVING_BAY_EXPORT_WORLD_ANCHOR_INVALID")

    physical = []
    for part in tuple(assembly_parts or ()):
        placement = getattr(part, "placement", None)
        if placement == "standalone":
            raise ValueError("多連出圖禁止以單件預覽取代組合體實體")
        if not isinstance(placement, str) or not placement:
            raise ValueError("RECEIVING_BAY_EXPORT_PLACEMENT_INVALID")
        raw = getattr(part, "offset", None)
        if not isinstance(raw, (tuple, list)) or len(raw) != 3:
            raise ValueError("RECEIVING_BAY_EXPORT_WORLD_OFFSET_INVALID")
        try:
            if any(isinstance(value, bool) for value in raw):
                raise ValueError("boolean physical world offset")
            world = tuple(float(value) for value in raw)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("RECEIVING_BAY_EXPORT_WORLD_OFFSET_INVALID") from exc
        local = tuple(world[i] - anchor[i] for i in range(3))
        if not all(isfinite(value) for value in world + local):
            raise ValueError("RECEIVING_BAY_EXPORT_WORLD_OFFSET_INVALID")
        physical.append(ResolvedManufacturingPart(
            part_key=part.part_key,
            render_data=part.render_data,
            x_profile=part.x_profile,
            y_profile=part.y_profile,
            placement=placement,
            offset=local,
        ))
    return ResolvedManufacturingGeometry(parts=tuple(physical))


# This handoff is only a same-operation source identity, not marking or
# manufacturing qualification. Legacy headless calls keep their old contract.
from dataclasses import dataclass
from copy import deepcopy
from weakref import ref

# Process-local issued-object registry prevents ordinary dataclass replacement
# from pairing a foreign scene with a valid carrier. This is not cryptography.
_receiving_bay_handoffs = {}

@dataclass(frozen=True)
class ReceivingBayExportHandoff:
    set_id: str
    bay_id: str
    owner: object
    layout: object
    geometry: ResolvedManufacturingGeometry

def resolve_receiving_bound_bay_export_geometry(request, saved_layout, *, set_index, bay_index):
    from .receiving_layout import normalize_receiving_layout
    from .receiving_bay_preview_source import project_receiving_bay_preview_assembly_members
    layout = normalize_receiving_layout(saved_layout)
    group = layout['sets'][set_index]
    bay = group['bays'][bay_index]
    ids = (str(group['stable_id']), str(bay['stable_id']))
    if getattr(request, 'receiving_collision_identity', None) != ids:
        raise ValueError('RECEIVING_BAY_EXPORT_IDENTITY_MISMATCH')
    resolved = getattr(request, 'receiving_collision_geometry', None)
    if not isinstance(resolved, ResolvedManufacturingGeometry):
        raise ValueError('RECEIVING_BAY_EXPORT_SOURCE_REQUIRED')
    projected = project_receiving_bay_preview_assembly_members(layout, resolved.parts, set_index=set_index, bay_index=bay_index)
    world = tuple(request.render_data.assembly_parts)
    if len(world) != len(projected.part_placements):
        raise ValueError('RECEIVING_BAY_EXPORT_SCENE_MISMATCH')
    # Preserve the public localizer's physical XYZ diagnostics before
    # comparing the scene to its same-operation source.
    geometry = resolve_receiving_bay_local_export_geometry(world, layout, set_index=set_index, bay_index=bay_index)
    for observed, (part, offset) in zip(world, projected.part_placements):
        if (observed.part_key != part.part_key or observed.render_data is not part.render_data
                or observed.placement != part.placement or tuple(observed.offset) != tuple(offset)
                or observed.x_profile != part.x_profile or observed.y_profile != part.y_profile):
            raise ValueError('RECEIVING_BAY_EXPORT_SCENE_MISMATCH')
    handoff = ReceivingBayExportHandoff(*ids, deepcopy(bay.get('horizontal_divider_occupancy')), deepcopy(layout), geometry)
    key = id(handoff)
    _receiving_bay_handoffs[key] = (ref(handoff, lambda _, k=key: _receiving_bay_handoffs.pop(k, None)), geometry)
    return handoff

def require_receiving_bound_bay_export_geometry(handoff, saved_layout, *, set_index, bay_index):
    from .receiving_layout import normalize_receiving_layout
    layout = normalize_receiving_layout(saved_layout)
    group = layout['sets'][set_index]; bay = group['bays'][bay_index]
    issued = _receiving_bay_handoffs.get(id(handoff))
    if (not isinstance(handoff, ReceivingBayExportHandoff)
            or issued is None or issued[0]() is not handoff or issued[1] is not handoff.geometry
            or handoff.set_id != str(group['stable_id']) or handoff.bay_id != str(bay['stable_id'])
            or handoff.owner != bay.get('horizontal_divider_occupancy') or handoff.layout != layout):
        raise ValueError('RECEIVING_BAY_EXPORT_IDENTITY_MISMATCH')
    return handoff.geometry
