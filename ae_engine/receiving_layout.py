# -*- coding: utf-8 -*-
"""Receiving Set/Bay/Joint project authority.

This module owns only the persisted multi-cabinet topology/input state.  Lock
geometry, effective dimensions, UI selection and other derived data are not
project truth and therefore never belong in ``receiving_layout``.
"""
from __future__ import annotations

from copy import deepcopy
from .panel_naming import normalize_panel_name, PANEL_NUMBER_RE
from ae_engine.receiving_shared_settings import normalize_set_settings, setting_value
from typing import Mapping
import re
from uuid import uuid4
from .receiving_horizontal_divider_owner import (
    OCCUPANCY as HORIZONTAL_DIVIDER_OCCUPANCY, initialize_horizontal_divider_occupancy,
    normalize_horizontal_divider_occupancy, transition_horizontal_divider_occupancy,
)

from .receiving_upper_inner_panel_owner import (
    UPPER_PANEL_OCCUPANCY, initialize_upper_inner_panel_occupancy,
    normalize_upper_inner_panel_occupancy, transition_upper_inner_panel_occupancy,
)

from .receiving_upper_inner_top_frame_owner import (
    TOP_FRAME_OCCUPANCY, initialize_upper_top_frame_occupancy,
    normalize_upper_top_frame_occupancy, transition_upper_top_frame_occupancy,
)
from .receiving_upper_inner_side_frame_owner import (
    OCCUPANCY as SIDE_FRAME_OCCUPANCY, initialize_upper_side_frame_occupancies,
    normalize_upper_side_frame_occupancies, transition_upper_side_frame_occupancies,
)

RECEIVING_LAYOUT_SCHEMA = "receiving-layout-v1"
RECEIVING_RUNTIME_SELECTION_KEY = "_receiving_runtime_selection"
_BASE_PLATE_OWNER = "base_plate_owner_id"
_BASE_PLATE_NAMESPACE = "base_plate_owner_namespace"
_NEXT_BASE_PLATE_GENERATION = "next_base_plate_owner_generation"
_BASE_PLATE_NAMESPACE_RE = re.compile(r"[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}")
_BASE_PLATE_OWNER_RE = re.compile(r"receiving:base_plate:([0-9a-f]{32}):([1-9][0-9]{0,17})")
_MAX_BASE_PLATE_GENERATION = 10 ** 18


def _base_plate_owner(namespace, generation):
    return f"receiving:base_plate:{namespace}:{generation}"


def _assign_new_base_plate_owner(layout, bay):
    namespace = layout.get(_BASE_PLATE_NAMESPACE)
    if namespace is None:
        return  # Unprovisioned legacy lineage must never acquire an implicit owner.
    generation = layout[_NEXT_BASE_PLATE_GENERATION]
    if generation >= _MAX_BASE_PLATE_GENERATION:
        raise ValueError("RECEIVING_BASE_PLATE_OWNER_GENERATION_EXHAUSTED")
    bay[_BASE_PLATE_OWNER] = _base_plate_owner(namespace, generation)
    layout[_NEXT_BASE_PLATE_GENERATION] = generation + 1


_ALLOWED_BACK_PANEL_MODES = {"FULL", "HALF", "BACK_OPENING"}
_DERIVED_LAYOUT_KEYS = {
    "left_locked",
    "right_locked",
    "effective_d",
    "effective_h",
    "effective_D",
    "effective_H",
    "lock_features",
    "pairing_mark",
}


def _number(value: object, *, label: str) -> float:
    # A Bay is persisted physical WHD authority, never a display/string truth.
    # float(True) == 1 and NaN <= 0 is false, both unsafe for real sheets.
    from math import isfinite
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a positive finite number")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be numeric") from exc
    if not isfinite(result) or result <= 0.0:
        raise ValueError(f"{label} must be a positive finite number")
    return result


def _stable_id(value: object, *, label: str) -> str:
    # Persisted identifiers are text (legacy finite numeric IDs are accepted
    # unchanged); never stringify dicts/lists or NaN into manufactured keys.
    from math import isfinite
    if (isinstance(value, bool) or not isinstance(value, (str, int, float))
            or (isinstance(value, float) and not isfinite(value))):
        raise ValueError(f"{label} stable_id must be text or a finite numeric legacy ID")
    result = str(value or "").strip()
    if not result:
        raise ValueError(f"{label} stable_id must not be empty")
    return result


def _back_panel_mode(value: object) -> str:
    # A missing source uses the historical FULL default; an explicitly saved
    # False/0/blank cannot silently create a physical full back panel.
    if value is None:
        return "FULL"
    if not isinstance(value, str):
        raise ValueError(f"unsupported Receiving back_panel_mode: {value!r}")
    mode = value.strip().upper()
    if mode not in _ALLOWED_BACK_PANEL_MODES:
        raise ValueError(f"unsupported Receiving back_panel_mode: {value!r}")
    return mode


def new_receiving_layout(*, width: object, height: object, depth: object,
                         back_panel_mode: object = "FULL",
                         new_physical_board: bool = False,
                         door_state: Mapping[str, object] | None = None) -> dict[str, object]:
    """Build a one-Bay layout; only explicit cabinet creation allocates an owner."""
    namespace = uuid4().hex if new_physical_board else None
    result = {
        "schema": RECEIVING_LAYOUT_SCHEMA,
        "next_panel_number": 2,
        **({_BASE_PLATE_NAMESPACE: namespace, _NEXT_BASE_PLATE_GENERATION: 2}
           if namespace is not None else {}),
        "sets": [
            {
                "stable_id": "receiving:set:1",
                "bays": [
                    {
                        "stable_id": "receiving:set:1:bay:1",
                        **({_BASE_PLATE_OWNER: _base_plate_owner(namespace, 1)}
                           if namespace is not None else {}),
                        "panel_name": "P1",
                        "width": _number(width, label="Receiving Bay width"),
                        "height": _number(height, label="Receiving Bay height"),
                        "depth": _number(depth, label="Receiving Bay depth"),
                        "back_panel_mode": _back_panel_mode(back_panel_mode),
                    }
                ],
                "joints": [],
            }
        ],
    }

    bay = result["sets"][0]["bays"][0]
    if door_state is not None:
        if not isinstance(door_state, Mapping):
            raise ValueError("每連門分割必須為物件")
        bay["door_state"] = {key: deepcopy(door_state[key]) for key in RECEIVING_DOOR_STATE_KEYS if key in door_state}
    if new_physical_board:
        initialize_horizontal_divider_occupancy(bay)
        initialize_upper_inner_panel_occupancy(bay)
        initialize_upper_top_frame_occupancy(bay)
        initialize_upper_side_frame_occupancies(bay)
    return result


def normalize_receiving_operator_topology_integer(value: object, *, name: str) -> int:
    """Validate original operator Set/Bay/Joint integer text without ID aliases.

    Selection state remains a GUI concern; this Engine boundary only validates
    the physical topology index/count source, preserving legacy decimal Tk text.
    Python int("1_0") is 10, but that is not a real operator-authored Bay ID.
    Range/physical existence are still enforced by the owning transactions.
    """
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+", value):
        try:
            return int(value)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Receiving {name} must be an integer") from exc
    raise ValueError(f"Receiving {name} must be an integer")


def project_receiving_operator_set_preview_target(
    layout: Mapping[str, object], layer_index: object,
) -> dict[str, object]:
    """Read-only physical Receiving Set/Bay target for the 2D settings preview.

    Legacy GUI calls these Sets "layers", but they use receiving-layout-v1,
    not the separate receiving-switch-layout-v1 opening-tier topology.
    """
    index = normalize_receiving_operator_topology_integer(
        layer_index, name="Set preview index",
    )
    normalized = normalize_receiving_layout(layout)
    sets = normalized["sets"]
    if not 0 <= index < len(sets):
        raise ValueError("Receiving Set preview layer_index out of range")
    selected = sets[index]
    from .receiving_switch_layout import RECEIVING_SWITCH_BRANDS
    return {
        "set_index": index,
        "set_id": selected["stable_id"],
        "connection_count": len(selected["bays"]),
        "brand": selected.get("switch_brand", RECEIVING_SWITCH_BRANDS[0]),
    }


def project_receiving_operator_set_bay_selection(
    layout: Mapping[str, object], *, set_index: object, bay_index: object,
) -> dict[str, object]:
    """Qualify a complete existing physical Set/Bay before GUI navigation.

    This is a read-only query, not a selection mutation or geometry
    entitlement. Reject both raw indices and stale Bay targets atomically:
    the GUI must not select a different Set before discovering an invalid Bay.
    """
    selected_set = project_receiving_operator_set_preview_target(
        layout, set_index,
    )
    selected_bay = normalize_receiving_operator_topology_integer(
        bay_index, name="Bay selection index",
    )
    if not 0 <= selected_bay < selected_set["connection_count"]:
        raise ValueError("Receiving Bay selection index out of range")
    return {
        "set_index": selected_set["set_index"],
        "set_id": selected_set["set_id"],
        "bay_index": selected_bay,
    }


def normalize_receiving_operator_connection_counts(raw_counts) -> tuple[int, ...]:
    """Project only real positive Set/Bay topology counts to GUI controls.

    The saved Receiving Layout always has Set1 and at least one physical Bay
    per Set.  Never let UI bool/int coercion fabricate a Bay for invalid data.
    """
    if isinstance(raw_counts, (str, bytes, Mapping)):
        raise ValueError("Receiving connection counts must be a sequence")
    try:
        counts = tuple(raw_counts)
    except (TypeError, ValueError) as exc:
        raise ValueError("Receiving connection counts must be a sequence") from exc
    if not counts:
        raise ValueError("Receiving requires at least one Set")
    for index, count in enumerate(counts):
        if type(count) is not int or count < 1:
            raise ValueError(
                f"Receiving Set{index + 1} connection_count must be a positive integer"
            )
    return counts


def normalize_receiving_layout(layout: Mapping[str, object] | None) -> dict[str, object]:
    """Validate and canonicalize persisted Receiving layout authority.

    The Set ``bays[]`` order is topology authority.  Every ``joints[i]`` must
    connect exactly ``bays[i]`` to ``bays[i+1]``.  Derived state is omitted from
    the canonical result even if a caller supplied it transiently.
    """
    if not isinstance(layout, Mapping):
        raise ValueError("Receiving layout must be a mapping")
    if str(layout.get("schema") or "") != RECEIVING_LAYOUT_SCHEMA:
        raise ValueError(f"unsupported Receiving layout schema: {layout.get('schema')!r}")
    raw_sets = layout.get("sets")
    if not isinstance(raw_sets, (list, tuple)) or not raw_sets:
        raise ValueError("Receiving layout must contain at least Set1")

    # Old v1 projects had no names/counter; migrate them in physical Set/Bay
    # order. Once materialized, the counter is project authority and survives
    # tail deletion even when a legacy stable_id is reused.
    has_counter = "next_panel_number" in layout
    raw_next = layout.get("next_panel_number")
    if has_counter and (type(raw_next) is not int or raw_next < 1):
        raise ValueError("next_panel_number 必須是正整數")
    named: set[str] = set()
    highest_p = 0
    for raw_set in raw_sets:
        if not isinstance(raw_set, Mapping):
            raise ValueError("Receiving Set 必須是物件")
        for raw_bay in raw_set.get("bays", ()):
            if not isinstance(raw_bay, Mapping):
                raise ValueError("Receiving Bay 必須是物件")
            if "panel_name" not in raw_bay:
                continue
            name = normalize_panel_name(raw_bay["panel_name"])
            key = name.casefold()
            if key in named:
                raise ValueError("受電箱盤名不得重複")
            named.add(key)
            match = PANEL_NUMBER_RE.fullmatch(name)
            if match:
                highest_p = max(highest_p, int(match.group(1)))
    if has_counter and raw_next <= highest_p:
        raise ValueError("next_panel_number 不能重用已使用 P 編號")
    next_number = raw_next if has_counter else highest_p + 1

    namespace = None
    next_owner = None
    if _BASE_PLATE_NAMESPACE in layout or _NEXT_BASE_PLATE_GENERATION in layout:
        namespace = layout.get(_BASE_PLATE_NAMESPACE)
        if not isinstance(namespace, str) or not _BASE_PLATE_NAMESPACE_RE.fullmatch(namespace):
            raise ValueError("RECEIVING_BASE_PLATE_OWNER_NAMESPACE_INVALID")
        next_owner = layout.get(_NEXT_BASE_PLATE_GENERATION)
        if type(next_owner) is not int or not 2 <= next_owner <= _MAX_BASE_PLATE_GENERATION:
            raise ValueError("RECEIVING_BASE_PLATE_OWNER_GENERATION_INVALID")

    seen_ids: set[str] = set()
    seen_base_plate_owners: set[str] = set()
    seen_divider_owners: set[str] = set()
    seen_upper_panel_owners: set[str] = set()
    seen_top_frame_owners: set[str] = set()
    seen_side_frame_owners: set[str] = set()
    seen_body_piece_owners: set[str] = set()
    sets: list[dict[str, object]] = []
    for set_index, raw_set in enumerate(raw_sets, start=1):
        if not isinstance(raw_set, Mapping):
            raise ValueError(f"Receiving Set{set_index} must be a mapping")
        set_id = _stable_id(raw_set.get("stable_id"), label=f"Receiving Set{set_index}")
        if set_id in seen_ids:
            raise ValueError(f"duplicate Receiving stable_id: {set_id}")
        seen_ids.add(set_id)

        raw_bays = raw_set.get("bays")
        if not isinstance(raw_bays, (list, tuple)) or not raw_bays:
            raise ValueError(f"Receiving Set{set_index} must contain at least one Bay")
        bays: list[dict[str, object]] = []
        for bay_index, raw_bay in enumerate(raw_bays, start=1):
            if not isinstance(raw_bay, Mapping):
                raise ValueError(f"Receiving Set{set_index} Bay{bay_index} must be a mapping")
            bay_id = _stable_id(raw_bay.get("stable_id"), label=f"Receiving Set{set_index} Bay{bay_index}")
            if bay_id in seen_ids:
                raise ValueError(f"duplicate Receiving stable_id: {bay_id}")
            seen_ids.add(bay_id)
            if "panel_name" in raw_bay:
                panel_name = normalize_panel_name(raw_bay["panel_name"])
            else:
                # Migration/new Bay only: never duplicate the cloned Bay label.
                panel_name = f"P{next_number}"
                while panel_name.casefold() in named:
                    next_number += 1
                    panel_name = f"P{next_number}"
                named.add(panel_name.casefold())
                next_number += 1
            bay = {
                "stable_id": bay_id,
                "panel_name": panel_name,
                "width": _number(raw_bay.get("width"), label=f"Receiving Set{set_index} Bay{bay_index} width"),
                "height": _number(raw_bay.get("height"), label=f"Receiving Set{set_index} Bay{bay_index} height"),
                "depth": _number(raw_bay.get("depth"), label=f"Receiving Set{set_index} Bay{bay_index} depth"),
                "back_panel_mode": _back_panel_mode(raw_bay.get("back_panel_mode")),
            }
            if namespace is not None or _BASE_PLATE_OWNER in raw_bay:
                owner = raw_bay.get(_BASE_PLATE_OWNER)
                token = _BASE_PLATE_OWNER_RE.fullmatch(owner) if isinstance(owner, str) else None
                if token is None or namespace is None or token[1] != namespace:
                    raise ValueError("RECEIVING_BASE_PLATE_OWNER_INVALID")
                if int(token[2]) >= next_owner:
                    raise ValueError("RECEIVING_BASE_PLATE_OWNER_GENERATION_INVALID")
                if owner in seen_base_plate_owners:
                    raise ValueError("RECEIVING_BASE_PLATE_OWNER_DUPLICATE")
                seen_base_plate_owners.add(owner)
                bay[_BASE_PLATE_OWNER] = owner
            if "door_state" in raw_bay:
                if not isinstance(raw_bay["door_state"], Mapping):
                    raise ValueError("每連門分割必須為物件")
                bay["door_state"] = {key: deepcopy(raw_bay["door_state"][key]) for key in RECEIVING_DOOR_STATE_KEYS if key in raw_bay["door_state"]}
            normalize_horizontal_divider_occupancy(raw_bay, bay, seen_divider_owners)
            normalize_upper_inner_panel_occupancy(raw_bay, bay, seen_upper_panel_owners)
            normalize_upper_top_frame_occupancy(raw_bay, bay, seen_top_frame_owners)
            normalize_upper_side_frame_occupancies(raw_bay, bay, seen_side_frame_owners)
            from .receiving_nfb_persistence import normalize_nfb_saved_fields
            bay.update(normalize_nfb_saved_fields(raw_bay))
            bays.append(bay)

        raw_joints = raw_set.get("joints")
        if raw_joints is None:
            raw_joints = []
        if not isinstance(raw_joints, (list, tuple)):
            raise ValueError(f"Receiving Set{set_index} joints must be a list")
        expected_count = max(len(bays) - 1, 0)
        if len(raw_joints) != expected_count:
            raise ValueError(
                f"Receiving Set{set_index} joint_count must equal bay_count-1: "
                f"expected {expected_count}, got {len(raw_joints)}"
            )
        joints: list[dict[str, object]] = []
        for joint_index, raw_joint in enumerate(raw_joints):
            if not isinstance(raw_joint, Mapping):
                raise ValueError(f"Receiving Set{set_index} Joint{joint_index + 1} must be a mapping")
            joint_id = _stable_id(raw_joint.get("stable_id"), label=f"Receiving Set{set_index} Joint{joint_index + 1}")
            if joint_id in seen_ids:
                raise ValueError(f"duplicate Receiving stable_id: {joint_id}")
            seen_ids.add(joint_id)
            left_id = str(raw_joint.get("left_bay_id") or "").strip()
            right_id = str(raw_joint.get("right_bay_id") or "").strip()
            expected_left = str(bays[joint_index]["stable_id"])
            expected_right = str(bays[joint_index + 1]["stable_id"])
            if left_id != expected_left or right_id != expected_right:
                raise ValueError(
                    f"Receiving Set{set_index} Joint{joint_index + 1} endpoints must match adjacent bays "
                    f"{expected_left!r}->{expected_right!r}; got {left_id!r}->{right_id!r}"
                )
            # Defaults are valid only for missing archived Joint datums.
            # Explicit falsy values must not silently move a real Bay origin.
            raw_depth = raw_joint.get("depth_alignment")
            raw_height = raw_joint.get("height_alignment")
            if raw_depth is not None and not isinstance(raw_depth, str):
                raise ValueError(f"unsupported Receiving depth_alignment: {raw_depth!r}")
            if raw_height is not None and not isinstance(raw_height, str):
                raise ValueError(f"unsupported Receiving height_alignment: {raw_height!r}")
            depth_alignment = "FRONT" if raw_depth is None else raw_depth.strip().upper()
            height_alignment = "BOTTOM" if raw_height is None else raw_height.strip().upper()
            if depth_alignment not in {"FRONT", "REAR"}:
                raise ValueError(f"unsupported Receiving depth_alignment: {depth_alignment!r}")
            if height_alignment not in {"TOP", "BOTTOM"}:
                raise ValueError(f"unsupported Receiving height_alignment: {height_alignment!r}")
            joints.append(
                {
                    "stable_id": joint_id,
                    "left_bay_id": left_id,
                    "right_bay_id": right_id,
                    "depth_alignment": depth_alignment,
                    "height_alignment": height_alignment,
                }
            )
        selected = {"stable_id": set_id, "bays": bays, "joints": joints}
        if "switch_brand" in raw_set:
            from ae_engine.receiving_switch_layout import RECEIVING_SWITCH_BRANDS
            brand = str(raw_set["switch_brand"])
            if brand not in RECEIVING_SWITCH_BRANDS:
                raise ValueError("不支援的開關品牌")
            selected["switch_brand"] = brand
        if "settings" in raw_set:
            selected["settings"] = normalize_set_settings(raw_set["settings"], bays)
            for index, bay in enumerate(bays):
                bay["back_panel_mode"] = setting_value(selected, index, "back_panel_mode")
        from .receiving_box_body_piece_owner import normalize_body_piece_occupancy
        for raw_bay, bay in zip(raw_bays, bays):
            normalize_body_piece_occupancy(raw_bay, bay, seen_body_piece_owners)
        sets.append(selected)

    return {
        "schema": RECEIVING_LAYOUT_SCHEMA,
        "next_panel_number": next_number,
        "sets": sets,
        **({_BASE_PLATE_NAMESPACE: namespace, _NEXT_BASE_PLATE_GENERATION: next_owner}
           if namespace is not None else {}),
    }


def primary_bay(layout: Mapping[str, object]) -> dict[str, object]:
    normalized = normalize_receiving_layout(layout)
    return dict(normalized["sets"][0]["bays"][0])


def derive_bay_lock_state(layout: Mapping[str, object], *, set_index: int = 0, bay_index: int = 0) -> tuple[bool, bool]:
    normalized = normalize_receiving_layout(layout)
    sets = normalized["sets"]
    if type(set_index) is not int or set_index < 0 or set_index >= len(sets):
        raise IndexError("Receiving set_index out of range")
    bays = sets[set_index]["bays"]
    if type(bay_index) is not int or bay_index < 0 or bay_index >= len(bays):
        raise IndexError("Receiving bay_index out of range")
    return bay_index > 0, bay_index < len(bays) - 1


def _legacy_structure_state(snapshot: Mapping[str, object]) -> Mapping[str, object] | None:
    workspace = snapshot.get("workspace")
    if isinstance(workspace, Mapping) and isinstance(workspace.get("box_body_structure"), Mapping):
        return workspace.get("box_body_structure")
    state = snapshot.get("box_body_structure")
    return state if isinstance(state, Mapping) else None


def _legacy_back_panel_mode(snapshot: Mapping[str, object]) -> str:
    from ae_engine.cabinet_types import receiving
    from .box_body_structure_state import back_panel_mode

    state = _legacy_structure_state(snapshot)
    resolved = receiving.resolve_box_body_structure_state(dict(state) if isinstance(state, Mapping) else None)
    return back_panel_mode(resolved).value


def ensure_receiving_layout(snapshot: Mapping[str, object] | None) -> dict[str, object]:
    """Return snapshot with canonical ReceivingLayout, migrating legacy 1x1 state."""
    result = deepcopy(dict(snapshot or {}))
    from ae_engine.cabinet_types.receiving import is_receiving_snapshot

    if not is_receiving_snapshot(result):
        return result
    if result.get("active_mode") == "quantity":
        from ae_engine.receiving_quantity_box import project_common_box
        return project_common_box(result)
    if result.get("receiving_layout") is None:
        from ae_engine.cabinet_types.receiving import BOX_BODY_DEFAULTS

        settings = result.get("settings")
        settings = settings if isinstance(settings, Mapping) else {}

        def legacy_dimension(key: str) -> object:
            if result.get(key) is not None:
                return result[key]
            if settings.get(key) is not None:
                return settings[key]
            # A small number of old/minimal project payloads only identified
            # the Receiving family and relied on family defaults. Preserve that
            # deterministic legacy behavior rather than inventing geometry.
            return BOX_BODY_DEFAULTS[key]

        result["receiving_layout"] = new_receiving_layout(
            width=legacy_dimension("w"),
            height=legacy_dimension("h"),
            depth=legacy_dimension("d"),
            back_panel_mode=_legacy_back_panel_mode(result),
        )
    else:
        result["receiving_layout"] = normalize_receiving_layout(result["receiving_layout"])
    layout = result["receiving_layout"]
    legacy_switch = result.pop("receiving_switch_layout", None)
    if legacy_switch and not any("switch_brand" in row for row in layout["sets"]):
        from ae_engine.receiving_switch_layout import normalize_receiving_switch_layout
        switch = normalize_receiving_switch_layout(legacy_switch)
        layout = resize_receiving_sets(layout, set_count=max(len(layout["sets"]), len(switch["layers"])))
        for index, layer in enumerate(switch["layers"]):
            layout = resize_receiving_bays(layout, set_index=index, bay_count=max(len(layout["sets"][index]["bays"]), layer["connection_count"]))
            layout["sets"][index]["switch_brand"] = switch["switch_brand"]
    source_features = {**dict(result.get("surface_features") or {}), **dict(result.get("part_features") or {})}
    from ae_engine.sheetmetal_features import legacy_hole_to_feature
    for role in ("head", "tail"):
        if role not in source_features and result.get(f"{role}_holes"):
            source_features[role] = [legacy_hole_to_feature(hole) for hole in result[f"{role}_holes"]]
    if any(source_features.get(role) for role in ("head", "tail")):
        for selected in layout["sets"]:
            if "settings" not in selected:
                template_bays = deepcopy(selected["bays"])
                for bay in template_bays:
                    for role in ("head", "tail"):
                        bay[f"{role}_features"] = deepcopy(source_features.get(role, []))
                selected["settings"] = normalize_set_settings(None, template_bays)
    if "door_layout_columns" in result:
        # Legacy root door controls belong to the primary Bay only. They must
        # neither overwrite an explicitly configured primary Bay nor broadcast
        # to other Bays (including Bays without any door_state).
        primary_bay = layout["sets"][0]["bays"][0]
        if "door_state" not in primary_bay:
            primary_bay["door_state"] = {
                key: deepcopy(result[key])
                for key in RECEIVING_DOOR_STATE_KEYS if key in result
            }
    result["receiving_layout"] = layout
    return result


def _set_transient_back_panel_mode(snapshot: dict[str, object], mode: str, *, multi_bay=False) -> None:
    from ae_engine.cabinet_types import receiving
    from .box_body_structure_state import (
        set_side_back_back_panel_mode, _project_multi_bay_back_panel_mode,
    )

    def projected(state: object) -> dict[str, object]:
        resolved = receiving.resolve_box_body_structure_state(state if isinstance(state, Mapping) else None)
        if multi_bay:
            return _project_multi_bay_back_panel_mode(resolved, mode)
        return set_side_back_back_panel_mode(resolved, mode)

    workspace = snapshot.get("workspace")
    if isinstance(workspace, Mapping):
        workspace_copy = deepcopy(dict(workspace))
        workspace_copy["box_body_structure"] = projected(workspace_copy.get("box_body_structure"))
        snapshot["workspace"] = workspace_copy
    if "box_body_structure" in snapshot:
        snapshot["box_body_structure"] = projected(snapshot.get("box_body_structure"))


def project_primary_bay_legacy_aliases(snapshot: Mapping[str, object] | None) -> dict[str, object]:
    """Return the legacy Set1/Bay1 runtime projection used by project-file readers."""
    return project_receiving_bay_legacy_aliases(
        snapshot, set_index=0, bay_index=0, validate_common=False
    )



RECEIVING_DOOR_STATE_KEYS = (
    "multi_door_enabled", "door_layout_columns", "door_handle_edges",
    "door_layout_scope", "door_nameplate_center_datum_top", "inner_doors",
)

RECEIVING_BAY_COMMON_STATE_INVALID = "RECEIVING_BAY_COMMON_STATE_INVALID"


class ReceivingBayProjectionError(ValueError):
    """Raised when one Bay cannot reuse the existing single-box consumers safely."""

    def __init__(self, *, set_index: int, bay_index: int, cause: Exception):
        self.set_index = int(set_index)
        self.bay_index = int(bay_index)
        self.cause = cause
        super().__init__(
            f"{RECEIVING_BAY_COMMON_STATE_INVALID}: "
            f"Set{self.set_index + 1}/Bay{self.bay_index + 1}: {cause}"
        )


def _layout_set(layout: Mapping[str, object], set_index: int) -> tuple[dict[str, object], dict[str, object]]:
    normalized = normalize_receiving_layout(layout)
    sets = normalized["sets"]
    if type(set_index) is not int or set_index < 0 or set_index >= len(sets):
        raise IndexError("Receiving set_index out of range")
    return normalized, sets[set_index]


def _copied_nfb_bay_fields(bay):
    from .receiving_nfb_persistence import (
        normalize_nfb_saved_fields, reconfirm_copied_nfb_config,
    )
    saved = normalize_nfb_saved_fields(bay)
    if not saved:
        return {}
    return {
        "nfb_config_submitted": True,
        "nfb_config": reconfirm_copied_nfb_config(saved["nfb_config"]),
    }


def _copy_bay_fields(bay: Mapping[str, object], *, stable_id: str) -> dict[str, object]:
    """Copy only persisted per-Bay input fields; never create a live link."""
    return {
        **({"door_state": deepcopy(bay["door_state"])} if "door_state" in bay else {}),
        **_copied_nfb_bay_fields(bay),
        "stable_id": str(stable_id),
        "width": float(bay["width"]),
        "height": float(bay["height"]),
        "depth": float(bay["depth"]),
        "back_panel_mode": _back_panel_mode(bay.get("back_panel_mode")),
    }


def _new_joint(*, set_number: int, joint_number: int, left_id: str, right_id: str, previous: Mapping[str, object] | None) -> dict[str, object]:
    if previous is None:
        depth_alignment = "FRONT"
        height_alignment = "BOTTOM"
    else:
        depth_alignment = str(previous.get("depth_alignment") or "FRONT").strip().upper()
        height_alignment = str(previous.get("height_alignment") or "BOTTOM").strip().upper()
    return {
        "stable_id": f"receiving:set:{set_number}:joint:{joint_number}",
        "left_bay_id": str(left_id),
        "right_bay_id": str(right_id),
        "depth_alignment": depth_alignment,
        "height_alignment": height_alignment,
    }


def resize_receiving_bays(layout: Mapping[str, object], *, set_index: int, bay_count: int) -> dict[str, object]:
    """Tail-only Bay resize.

    Append clones the previous Bay by value and appends exactly one adjacent
    Joint per new Bay. The first Joint defaults FRONT+BOTTOM; subsequent Joints
    inherit the previous Joint alignment. Truncation removes only the tail.
    """
    normalized, selected = _layout_set(layout, set_index)
    if isinstance(bay_count, (bool, float)):
        raise ValueError("Receiving bay_count must be an integer")
    try:
        wanted = int(bay_count)
    except (TypeError, ValueError) as exc:
        raise ValueError("Receiving bay_count must be an integer") from exc
    if wanted < 1:
        raise ValueError("Receiving Set must contain at least one Bay")

    bays = [deepcopy(dict(row)) for row in selected["bays"]]
    joints = [deepcopy(dict(row)) for row in selected["joints"]]
    set_number = int(set_index) + 1

    while len(bays) < wanted:
        bay_number = len(bays) + 1
        previous_bay = bays[-1]
        new_bay = _copy_bay_fields(
            previous_bay,
            stable_id=f"receiving:set:{set_number}:bay:{bay_number}",
        )
        _assign_new_base_plate_owner(normalized, new_bay)
        if HORIZONTAL_DIVIDER_OCCUPANCY in previous_bay:
            initialize_horizontal_divider_occupancy(new_bay)
        if UPPER_PANEL_OCCUPANCY in previous_bay:
            initialize_upper_inner_panel_occupancy(new_bay)
        if TOP_FRAME_OCCUPANCY in previous_bay:
            initialize_upper_top_frame_occupancy(new_bay)
        initialize_upper_side_frame_occupancies(
            new_bay, sides=tuple(side for side, field in SIDE_FRAME_OCCUPANCY.items()
                                 if field in previous_bay),
        )
        previous_joint = joints[-1] if joints else None
        joints.append(
            _new_joint(
                set_number=set_number,
                joint_number=len(joints) + 1,
                left_id=str(previous_bay["stable_id"]),
                right_id=str(new_bay["stable_id"]),
                previous=previous_joint,
            )
        )
        if "settings" in selected:
            for kind, row in selected["settings"].items():
                prior_ref = row["refs"][previous_bay["stable_id"]]
                ref = f"{new_bay['stable_id']}:{kind}"
                row["refs"][new_bay["stable_id"]] = ref
                row["values"][ref] = deepcopy(row["values"][prior_ref])
        bays.append(new_bay)

    if len(bays) > wanted:
        bays = bays[:wanted]
        joints = joints[: max(wanted - 1, 0)]

    normalized["sets"][set_index] = {
        **selected,
        "stable_id": str(selected["stable_id"]),
        "bays": bays,
        "joints": joints,
    }
    return normalize_receiving_layout(normalized)


def append_receiving_set(layout: Mapping[str, object]) -> dict[str, object]:
    """Append exactly one progressive Set using Set1/Bay1 as the template."""
    normalized = normalize_receiving_layout(layout)
    template = normalized["sets"][0]["bays"][0]
    set_number = len(normalized["sets"]) + 1
    new_bay = _copy_bay_fields(template, stable_id=f"receiving:set:{set_number}:bay:1")
    _assign_new_base_plate_owner(normalized, new_bay)
    if HORIZONTAL_DIVIDER_OCCUPANCY in template:
        initialize_horizontal_divider_occupancy(new_bay)
    if UPPER_PANEL_OCCUPANCY in template:
        initialize_upper_inner_panel_occupancy(new_bay)
    if TOP_FRAME_OCCUPANCY in template:
        initialize_upper_top_frame_occupancy(new_bay)
    initialize_upper_side_frame_occupancies(
        new_bay, sides=tuple(side for side, field in SIDE_FRAME_OCCUPANCY.items()
                             if field in template),
    )
    normalized["sets"].append({
        "stable_id": f"receiving:set:{set_number}", "bays": [new_bay], "joints": [],
    })
    return normalize_receiving_layout(normalized)


def resize_receiving_sets(layout: Mapping[str, object], *, set_count: int) -> dict[str, object]:
    """Progressive tail-only Set resize; Set1 is permanent."""
    normalized = normalize_receiving_layout(layout)
    if isinstance(set_count, (bool, float)):
        raise ValueError("Receiving set_count must be an integer")
    try:
        wanted = int(set_count)
    except (TypeError, ValueError) as exc:
        raise ValueError("Receiving set_count must be an integer") from exc
    if wanted < 1:
        raise ValueError("Receiving Set1 cannot be removed")
    while len(normalized["sets"]) < wanted:
        normalized = append_receiving_set(normalized)
    if len(normalized["sets"]) > wanted:
        normalized["sets"] = normalized["sets"][:wanted]
    return normalize_receiving_layout(normalized)


def update_receiving_bay(layout: Mapping[str, object], *, set_index: int, bay_index: int,
                         _allocate_divider_owner: bool = True, **changes: object) -> dict[str, object]:
    """Update persisted per-Bay fields without touching sibling Bay objects."""
    normalized, selected = _layout_set(layout, set_index)
    bays = selected["bays"]
    if type(bay_index) is not int or bay_index < 0 or bay_index >= len(bays):
        raise IndexError("Receiving bay_index out of range")
    bay = deepcopy(dict(bays[bay_index]))
    original_width = bay["width"]
    original_height = bay["height"]
    allowed = {"width", "height", "depth", "back_panel_mode", "door_state", "panel_name",
               "nfb_config_submitted", "nfb_config"}
    unknown = set(changes) - allowed
    if unknown:
        raise ValueError(f"unsupported Receiving Bay fields: {sorted(unknown)}")
    if "panel_name" in changes:
        name = normalize_panel_name(changes["panel_name"])
        siblings = {
            str(other["panel_name"]).casefold()
            for si, group in enumerate(normalized["sets"])
            for bi, other in enumerate(group["bays"])
            if (si, bi) != (set_index, bay_index)
        }
        if name.casefold() in siblings:
            raise ValueError("受電箱盤名不得重複")
        if name != bay["panel_name"]:
            match = PANEL_NUMBER_RE.fullmatch(name)
            if match:
                number = int(match.group(1))
                if number < normalized["next_panel_number"]:
                    raise ValueError("已分配或刪除的 P 編號不可重新使用")
                normalized["next_panel_number"] = number + 1
        bay["panel_name"] = name
    if "width" in changes:
        bay["width"] = _number(changes["width"], label="Receiving Bay width")
    if "height" in changes:
        bay["height"] = _number(changes["height"], label="Receiving Bay height")
    if "depth" in changes:
        bay["depth"] = _number(changes["depth"], label="Receiving Bay depth")
    if "back_panel_mode" in changes:
        mode = _back_panel_mode(changes["back_panel_mode"])
        bay["back_panel_mode"] = mode
        if "settings" in selected:
            row = selected["settings"]["back_panel_mode"]
            row["values"][row["refs"][bay["stable_id"]]] = mode
    if "door_state" in changes:
        # The edit boundary must enforce the same persisted Door authority
        # contract as normalize_receiving_layout. dict([]) silently clears it.
        if not isinstance(changes["door_state"], Mapping):
            raise ValueError("每連門分割必須為物件")
        bay["door_state"] = deepcopy(dict(changes["door_state"]))
    elif (
        "door_state" in bay
        and (bay["width"] != original_width or bay["height"] != original_height)
    ):
        # Match the existing multi-Bay dimension edit: preserve every authored
        # leading Door width/height and re-complete only the final remainder.
        # Otherwise typing W820 in the live native Receiving GUI leaves a
        # persisted W800 Door cell and breaks real FinalScene 3D projection.
        # Explicit caller-supplied door_state is *not* rewritten; the normal
        # authored-source validator must still reject invalid partitions.
        from .sheetmetal_part_adapters import complete_partition

        door = deepcopy(bay["door_state"])
        columns = tuple(door.get("door_layout_columns") or ())
        if door.get("multi_door_enabled") and not columns:
            raise ValueError("新尺寸無法套用：門分割資料不完整")
        if columns:
            widths = complete_partition(
                [column[0] for column in columns[:-1]], bay["width"]
            )
            if not widths.valid or len(widths.values) != len(columns):
                raise ValueError("新 W 不符合門分割")
            next_columns = []
            for column_width, (_old_width, heights) in zip(widths.values, columns):
                rows = complete_partition(heights[:-1], bay["height"])
                if not rows.valid or len(rows.values) != len(heights):
                    raise ValueError("新 H 不符合門分割")
                next_columns.append([column_width, list(rows.values)])
            door["door_layout_columns"] = next_columns
            bay["door_state"] = door
    if "nfb_config_submitted" in changes or "nfb_config" in changes:
        from .receiving_nfb_persistence import normalize_nfb_saved_fields
        updated = {**bay, **{key: changes[key] for key in ("nfb_config_submitted", "nfb_config") if key in changes}}
        fields = normalize_nfb_saved_fields(updated)
        bay.pop("nfb_config_submitted", None)
        bay.pop("nfb_config", None)
        bay.update(fields)
    if (bay["width"] != original_width
            and bay.get("nfb_config_submitted") is True):
        # A previously CONFIRMED unit X belongs to the old physical Bay width.
        # Preserve the operator's value, model, unit ID and old datum for an
        # explicit comparison; never promote an old X to the new W's authority.
        # Apply this AFTER optional same-call NFB changes, so an unrelated
        # pre-confirmed W800 source cannot be smuggled in while setting W750.
        # The derived manufacturing gate must still re-check each hole.
        from .receiving_nfb_persistence import reconfirm_copied_nfb_config
        bay["nfb_config"] = reconfirm_copied_nfb_config(bay["nfb_config"])
    transition_horizontal_divider_occupancy(
        bays[bay_index], bay, allocate=_allocate_divider_owner,
    )
    transition_upper_inner_panel_occupancy(
        bays[bay_index], bay, allocate=_allocate_divider_owner,
    )
    transition_upper_top_frame_occupancy(
        bays[bay_index], bay, allocate=_allocate_divider_owner,
    )
    transition_upper_side_frame_occupancies(
        bays[bay_index], bay, allocate=_allocate_divider_owner,
    )
    bays[bay_index] = bay
    normalized["sets"][set_index] = {
        **selected,
        "stable_id": str(selected["stable_id"]),
        "bays": [deepcopy(dict(row)) for row in bays],
        "joints": [deepcopy(dict(row)) for row in selected["joints"]],
    }
    return normalize_receiving_layout(normalized)


def rename_receiving_panel(
    layout: Mapping[str, object], *, set_index: int, bay_index: int, panel_name: str,
) -> dict[str, object]:
    """Public Engine operation for a single Bay label, not a physical part ID."""
    return update_receiving_bay(
        layout, set_index=set_index, bay_index=bay_index, panel_name=panel_name,
    )


def _validate_common_receiving_state(snapshot: Mapping[str, object]) -> None:
    """Reuse existing Door/Divider/Inner Door validators for one projected Bay."""
    data = dict(snapshot or {})
    # A serialized Bay "false" is disabled in the same Engine source
    # contract as saved .p6fold and confirmed Receiving Door PartSpecs.
    # Invalid operator modes may never quietly skip physical validation.
    from .operator_settings_transactions import normalize_operator_settings_boolean
    if not normalize_operator_settings_boolean(
        data.get("multi_door_enabled", False)
    ):
        return
    # Keep persisted Door width/height types until the single canonical
    # validator. float(True) would otherwise fabricate a physical 1-mm cell
    # and bypass the downstream Door and Divider boolean-dimension guards.
    columns = tuple(data.get("door_layout_columns") or ())
    if not columns:
        raise ValueError("enabled Door topology requires door_layout_columns")

    from ae_engine.sheetmetal_part_adapters import validate_door_layout_dimensions
    from ae_engine.door_dividers import derive_box_body_dividers

    validate_door_layout_dimensions(
        columns,
        total_width=float(data["w"]),
        total_height=float(data["h"]),
    )
    raw_handles = data.get("door_handle_edges")
    # Per-Bay Door authority must obey the same persisted shape rules as
    # project-file reopen. False/0/blank is not an empty Handle Editor choice.
    if raw_handles is not None and not isinstance(raw_handles, (Mapping, list, tuple)):
        raise ValueError("invalid Receiving Door handle edges source")
    try:
        handles = dict(raw_handles or {})
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid Receiving Door handle edges source") from exc
    derive_box_body_dividers(
        columns,
        # Preserve source T/FW identity for the existing Divider finite
        # geometry gate; float(True) would create a fake 1-mm fold.
        depth=data["d"],
        thickness=data.get("t", 2.0),
        frame_width=data.get("fw", 29.0),
        layout_scope=str(data.get("door_layout_scope") or "receiving-main"),
        handle_edges=handles,
        model_name="受電箱",
    )

    raw_inner_doors = data.get("inner_doors")
    if raw_inner_doors is not None and not isinstance(raw_inner_doors, (list, tuple)):
        raise ValueError("invalid Receiving inner doors source")
    inner_doors = list(raw_inner_doors or ())
    if any(not isinstance(item, Mapping) for item in inner_doors):
        raise ValueError("invalid Receiving inner doors entry")
    if inner_doors:
        from ae_engine.cabinet_types import receiving

        # These existing derivations validate authoritative Door cell identity,
        # Divider lower-frame role and positive Inner Door panel/frame geometry.
        receiving.derive_inner_door_panels(data)
        receiving.derive_inner_door_frame_sets(data)


def project_receiving_bay_legacy_aliases(
    snapshot: Mapping[str, object] | None,
    *,
    set_index: int = 0,
    bay_index: int = 0,
    validate_common: bool = True,
) -> dict[str, object]:
    """Runtime-only projection of one Bay into existing single-box consumers.

    ``receiving_layout`` itself is preserved byte-for-byte by value. Only the
    compatibility aliases W/H/D/back-panel mode are projected into this copy.
    """
    result = ensure_receiving_layout(snapshot)
    if "receiving_layout" not in result:
        return result
    is_quantity_mode = result.get("active_mode") == "quantity"
    if is_quantity_mode:
        set_index = 0
        bay_index = 0
    persisted_layout = deepcopy(result["receiving_layout"])
    normalized, selected = _layout_set(persisted_layout, set_index)
    bays = selected["bays"]
    if type(bay_index) is not int or bay_index < 0 or bay_index >= len(bays):
        raise IndexError("Receiving bay_index out of range")
    bay = bays[bay_index]
    result["receiving_layout"] = persisted_layout
    if is_quantity_mode:
        result.pop(RECEIVING_RUNTIME_SELECTION_KEY, None)
    else:
        result[RECEIVING_RUNTIME_SELECTION_KEY] = {
            "set_index": int(set_index),
            "bay_index": int(bay_index),
            "set_id": str(selected["stable_id"]),
            "bay_id": str(bay["stable_id"]),
        }
    if "door_state" in bay:
        for key in RECEIVING_DOOR_STATE_KEYS:
            result.pop(key, None)
        result.update(deepcopy(bay["door_state"]))
    else:
        # A legacy root door source may explicitly describe a manufactured
        # inner-door assembly even when Bay N has no saved door_state. Only in
        # that fully sourced case should Bay N receive its own *transient*
        # family-default geometry. A minimal/unconfigured old project must
        # remain unconfigured: manufacturing cannot invent saved d/t authority.
        # The original .p6fold codec deliberately keeps the source flag
        # untouched. bool("false") would fabricate a fresh inner-door frame
        # on an otherwise unconfigured Bay; use the same Engine boolean
        # authority as project Save/Reload and factory Door PartSpecs.
        from .operator_settings_transactions import normalize_operator_settings_boolean
        enabled_source = normalize_operator_settings_boolean(
            result.get("multi_door_enabled", False),
        )
        has_manufacturing_door_source = (
            enabled_source
            and bool(result.get("door_layout_columns"))
            and bool(result.get("inner_doors"))
            and all(result.get(key) is not None for key in ("w", "h", "d", "t"))
        )
        for key in RECEIVING_DOOR_STATE_KEYS:
            result.pop(key, None)
        if has_manufacturing_door_source:
            from ae_engine.cabinet_types import receiving
            from .operator_settings_transactions import normalize_operator_source_dimension
            # These values become actual inner-door/FRAME geometry before
            # normal per-Bay validation runs. float(True) and float("nan")
            # must never authorize invented 1-mm or nonfinite sheet metal.
            # Only an *absent* legacy FW may use the original Family default.
            physical_t = normalize_operator_source_dimension(
                result["t"], field="t",
            )
            physical_fw = normalize_operator_source_dimension(
                result.get("fw", receiving.BOX_BODY_DEFAULTS["fw"]), field="fw",
            )
            template = receiving.default_door_layout_columns()
            default_height = sum(float(v) for v in template[0][1])
            bay_height = float(bay["height"])
            factor = bay_height / default_height
            heights = [float(v) * factor for v in template[0][1]]
            heights[-1] = bay_height - sum(heights[:-1])
            result.update({
                "multi_door_enabled": True,
                "door_layout_scope": receiving.DEFAULT_DOOR_LAYOUT_SCOPE,
                "door_layout_columns": [[float(bay["width"]), heights]],
                "inner_doors": receiving.default_inner_doors(
                    thickness=physical_t,
                    depth=float(bay["depth"]),
                    frame_width=physical_fw,
                ),
            })
    for key in ("nfb_config_submitted", "nfb_config"):
        result.pop(key, None)
        if key in bay:
            result[key] = deepcopy(bay[key])
    result["w"] = float(bay["width"])
    result["h"] = float(bay["height"])
    result["d"] = float(bay["depth"])
    _set_transient_back_panel_mode(
        result, str(bay["back_panel_mode"]),
        multi_bay=not is_quantity_mode and sum(len(group["bays"]) for group in normalized["sets"]) > 1,
    )
    should_project_settings = "settings" in selected or (
        not is_quantity_mode
        and any("settings" in row for row in normalized["sets"])
    )
    if should_project_settings:
        effective_selected = (
            selected if "settings" in selected
            else {**selected, "settings": normalize_set_settings(None, bays)}
        )
        features = deepcopy(dict(result.get("surface_features") or {}))
        for role in ("head", "tail"):
            features[role] = setting_value(effective_selected, bay_index, f"{role}_features")
        result["surface_features"] = features
        part_features = deepcopy(dict(result.get("part_features") or {}))
        for role in ("head", "tail"):
            part_features[role] = deepcopy(features[role])
        # In set/bay mode an unassigned Bay must not inherit the root
        # workspace's currently active inner-door holes.  Override with empty
        # lists too: the preview proxy merges root feature maps by key.
        if result.get("active_mode", "set_bay") == "set_bay":
            for key in tuple(part_features):
                if str(key).startswith("inner_door:") and str(key).endswith(":panel"):
                    part_features[key] = []
            part_features.update(setting_value(effective_selected, bay_index, "inner_door_features"))
        result["part_features"] = part_features
        result["receiving_inner_door_layers"] = setting_value(effective_selected, bay_index, "inner_door_layers")
        result["receiving_inner_door_models"] = setting_value(
            selected, bay_index, "inner_door_models"
        )
        result["receiving_inner_door_layer_heights_mm"] = setting_value(
            selected, bay_index, "inner_door_layer_heights_mm"
        )
    if validate_common:
        try:
            _validate_common_receiving_state(result)
        except Exception as exc:
            raise ReceivingBayProjectionError(
                set_index=set_index,
                bay_index=bay_index,
                cause=exc,
            ) from exc
    # Validation/legacy projection must never mutate the persisted authority.
    result["receiving_layout"] = persisted_layout
    if result.get("active_mode") == "quantity":
        from .receiving_quantity_versions import normalize_quantity_snapshot
        result = normalize_quantity_snapshot(result)
        result["surface_features"] = {**dict(result.get("surface_features") or {}),
                                      **{role: deepcopy(result["part_features"][role]) for role in ("head", "tail")}}
    return result



def project_receiving_bay_dimension_groups(bays):
    """Project actual persisted Bay W/H/D groups in physical Bay order.

    This is a read-only operator summary, not a manufacturing certification.
    The same canonical Receiving source validation rejects invalid dimensions.
    """
    if not isinstance(bays, (list, tuple)):
        raise ValueError("Receiving dimension groups require physical Bays")
    groups = {}
    for index, bay in enumerate(bays):
        if not isinstance(bay, Mapping):
            raise ValueError("Receiving dimension-group Bay must be a mapping")
        dimensions = tuple(
            _number(bay.get(axis), label=f"Receiving Bay {axis}")
            for axis in ("width", "height", "depth")
        )
        groups.setdefault(dimensions, []).append(index)
    return tuple((dimensions, tuple(indices))
                 for dimensions, indices in groups.items())


def project_receiving_joint_alignment_editability(
    set_row: Mapping[str, object], joint_index: int
) -> dict[str, bool]:
    """Read-only editability of one saved physical Set's adjacent Bay Joint.

    Shared by the operator Tk presentation and the authoritative Layout
    transaction, without reconstructing a fake Layout in either client.
    """
    if not isinstance(set_row, Mapping):
        raise ValueError("Receiving Set source must be a mapping")
    bays, joints = set_row.get("bays"), set_row.get("joints")
    if (not isinstance(bays, (list, tuple))
            or not isinstance(joints, (list, tuple))
            or not bays or len(joints) != len(bays) - 1):
        raise ValueError("Receiving Set Joint source is invalid")
    if type(joint_index) is not int or joint_index < 0 or joint_index >= len(joints):
        raise IndexError("Receiving joint_index out of range")
    left, right = bays[joint_index], bays[joint_index + 1]
    if not isinstance(left, Mapping) or not isinstance(right, Mapping):
        raise ValueError("Receiving Bay Joint source must be a mapping")
    return {
        "depth_alignment": (
            _number(left.get("depth"), label="Receiving Bay depth")
            != _number(right.get("depth"), label="Receiving Bay depth")
        ),
        "height_alignment": (
            _number(left.get("height"), label="Receiving Bay height")
            != _number(right.get("height"), label="Receiving Bay height")
        ),
    }


def receiving_joint_alignment_editability(
    layout: Mapping[str, object], *, set_index: int, joint_index: int
) -> dict[str, bool]:
    """Return whether D/H alignment controls can affect this adjacent Bay pair."""
    _normalized, selected = _layout_set(layout, set_index)
    return project_receiving_joint_alignment_editability(selected, joint_index)


def update_receiving_joint_alignment(
    layout: Mapping[str, object],
    *,
    set_index: int,
    joint_index: int,
    depth_alignment: object | None = None,
    height_alignment: object | None = None,
) -> dict[str, object]:
    """Update alignment only on axes where unequal dimensions make it meaningful."""
    normalized, selected = _layout_set(layout, set_index)
    joints = selected["joints"]
    if type(joint_index) is not int or joint_index < 0 or joint_index >= len(joints):
        raise IndexError("Receiving joint_index out of range")
    editable = receiving_joint_alignment_editability(
        normalized, set_index=set_index, joint_index=joint_index
    )
    row = deepcopy(dict(joints[joint_index]))
    if depth_alignment is not None and editable["depth_alignment"]:
        value = str(depth_alignment).strip().upper()
        if value not in {"FRONT", "REAR"}:
            raise ValueError(f"unsupported Receiving depth_alignment: {value!r}")
        row["depth_alignment"] = value
    if height_alignment is not None and editable["height_alignment"]:
        value = str(height_alignment).strip().upper()
        if value not in {"TOP", "BOTTOM"}:
            raise ValueError(f"unsupported Receiving height_alignment: {value!r}")
        row["height_alignment"] = value
    joints[joint_index] = row
    normalized["sets"][set_index] = {
        **selected,
        "stable_id": str(selected["stable_id"]),
        "bays": [deepcopy(dict(item)) for item in selected["bays"]],
        "joints": [deepcopy(dict(item)) for item in joints],
    }
    return normalize_receiving_layout(normalized)

def update_receiving_joint_alignment_with_affected_ids(
    layout, *, set_index, joint_index,
    depth_alignment=None, height_alignment=None,
):
    """Return Engine-validated Joint edit and exactly changed physical Joint ID.

    Both clients use the original alignment transaction. Identical alignment
    or a dimension-locked axis is a no-op, not a new dirty manufacturing source.
    Do not recompute 3D offsets or create synthetic Set/Bay/Joint identities.
    """
    before = normalize_receiving_layout(layout)
    candidate = update_receiving_joint_alignment(
        before, set_index=set_index, joint_index=joint_index,
        depth_alignment=depth_alignment, height_alignment=height_alignment,
    )
    original_joint = before["sets"][set_index]["joints"][joint_index]
    current_joint = candidate["sets"][set_index]["joints"][joint_index]
    affected = (
        (str(current_joint["stable_id"]),)
        if original_joint != current_joint else ()
    )
    return candidate, affected


def receiving_destructive_tail_ids(
    layout: Mapping[str, object],
    *,
    set_index: int | None = None,
    bay_count: int | None = None,
    set_count: int | None = None,
) -> tuple[str, ...]:
    """Return stable IDs that a tail-only edit would destroy, for UI confirmation."""
    normalized = normalize_receiving_layout(layout)
    removed: list[str] = []
    if set_count is not None:
        if isinstance(set_count, (bool, float)):
            raise ValueError("Receiving set_count must be an integer")
        try:
            wanted = int(set_count)
        except (TypeError, ValueError) as exc:
            raise ValueError("Receiving set_count must be an integer") from exc
        if wanted < 1:
            raise ValueError("Receiving Set1 cannot be removed")
        for row in normalized["sets"][wanted:]:
            removed.append(str(row["stable_id"]))
            removed.extend(str(bay["stable_id"]) for bay in row["bays"])
            removed.extend(str(joint["stable_id"]) for joint in row["joints"])
    if bay_count is not None:
        if set_index is None:
            raise ValueError("set_index is required for Bay truncation")
        _, selected = _layout_set(normalized, set_index)
        if isinstance(bay_count, (bool, float)):
            raise ValueError("Receiving bay_count must be an integer")
        try:
            wanted = int(bay_count)
        except (TypeError, ValueError) as exc:
            raise ValueError("Receiving bay_count must be an integer") from exc
        if wanted < 1:
            raise ValueError("Receiving Set must contain at least one Bay")
        removed.extend(str(bay["stable_id"]) for bay in selected["bays"][wanted:])
        removed.extend(str(joint["stable_id"]) for joint in selected["joints"][max(wanted - 1, 0):])
    return tuple(removed)

def _strip_back_panel_mode_from_structure(state: object) -> object:
    if not isinstance(state, Mapping):
        return deepcopy(state)
    result = deepcopy(dict(state))
    configs = result.get("configs")
    if isinstance(configs, Mapping):
        configs_copy = deepcopy(dict(configs))
        key = "three_piece_side_back_split"
        cfg = configs_copy.get(key)
        if isinstance(cfg, Mapping):
            cfg_copy = deepcopy(dict(cfg))
            cfg_copy.pop("back_panel_mode", None)
            configs_copy[key] = cfg_copy
        result["configs"] = configs_copy
    return result


def receiving_bay_assembly_offsets(layout, *, set_index=0):
    """由相鄰 Joint 與包外 W/H/D 解析各連中心；不從 renderer bbox 推算。

    Assembly 使用置中箱體座標，FRONT=+Z、TOP=+Y。每個相鄰
    Joint 對齊指定的外表面，故中心差為兩側包外尺寸差的一半。
    """
    normalized, selected = _layout_set(layout, set_index)
    bays = selected["bays"]
    offsets = [(0.0, 0.0, 0.0)]
    for index, joint in enumerate(selected["joints"]):
        left, right = bays[index:index + 2]
        x, y, z = offsets[-1]
        x += (float(left["width"]) + float(right["width"])) / 2
        height_delta = (float(right["height"]) - float(left["height"])) / 2
        depth_delta = (float(right["depth"]) - float(left["depth"])) / 2
        y += height_delta if joint["height_alignment"] == "BOTTOM" else -height_delta
        z += -depth_delta if joint["depth_alignment"] == "FRONT" else depth_delta
        offsets.append((x, y, z))
    return tuple(offsets)


def strip_legacy_receiving_aliases(snapshot: Mapping[str, object] | None) -> dict[str, object]:
    """Return v2 persisted Receiving snapshot with legacy single-box aliases removed."""
    result = ensure_receiving_layout(snapshot)
    if "receiving_layout" not in result:
        return result
    result["receiving_layout"] = normalize_receiving_layout(result["receiving_layout"])
    for key in ("w", "h", "d", "nfb_config_submitted", "nfb_config"):
        result.pop(key, None)
    workspace = result.get("workspace")
    if isinstance(workspace, Mapping):
        workspace_copy = deepcopy(dict(workspace))
        if "box_body_structure" in workspace_copy:
            workspace_copy["box_body_structure"] = _strip_back_panel_mode_from_structure(workspace_copy["box_body_structure"])
        result["workspace"] = workspace_copy
    if "box_body_structure" in result:
        result["box_body_structure"] = _strip_back_panel_mode_from_structure(result["box_body_structure"])
    for selected in result["receiving_layout"]["sets"]:
        if "settings" in selected:
            for bay in selected["bays"]:
                bay.pop("back_panel_mode", None)
    if all("door_state" in bay for selected in result["receiving_layout"]["sets"] for bay in selected["bays"]):
        for key in RECEIVING_DOOR_STATE_KEYS:
            result.pop(key, None)
    if any("settings" in selected for selected in result["receiving_layout"]["sets"]):
        result.pop("head_holes", None)
        result.pop("tail_holes", None)
        for key in ("surface_features", "part_features"):
            if isinstance(result.get(key), Mapping):
                result[key] = {role: value for role, value in result[key].items() if role not in ("head", "tail")}
    for key in _DERIVED_LAYOUT_KEYS:
        result.pop(key, None)
    return result


def receiving_bay_joint_face_features(layout, *, set_index, bay_index, thickness, frame_width, existing=None):
    """取得本連相鄰接合的 canonical lock feature；原有非接合特徵保留。"""
    from ae_engine.receiving_joint_locks import resolve_receiving_joint_lock_pattern
    normalized, selected = _layout_set(layout, set_index)
    if type(bay_index) is not int or bay_index < 0 or bay_index >= len(selected["bays"]):
        raise IndexError("連選取超出範圍")
    result = {face: [feature for feature in values if getattr(feature, "source_type", "") != "receiving_joint_side_lock"] for face, values in dict(existing or {}).items()}
    for joint_index in (bay_index - 1, bay_index):
        if type(joint_index) is not int or joint_index < 0 or joint_index >= len(selected["joints"]):
            continue
        resolved = resolve_receiving_joint_lock_pattern(normalized, set_index=set_index, joint_index=joint_index, thickness=thickness, frame_width=frame_width)
        participant = resolved.right_bay if joint_index == bay_index - 1 else resolved.left_bay
        result.setdefault(participant.face_key, []).extend(participant.features)
    return result

def apply_receiving_bay_dimensions(layout, set_index, bay_indices, *, width, height, depth, expected_count):
    """Engine-owned atomic W/H/D operator transaction for selected real Bays."""
    from ae_engine.sheetmetal_part_adapters import complete_partition
    if type(set_index) is not int or not 0 <= set_index < len(layout["sets"]):
        raise ValueError("套不存在")
    index = set_index
    for label, value in (("W", width), ("H", height), ("D", depth), ("數量", expected_count)):
        if type(value) is not int or value <= 0:
            raise ValueError(f"{label} 必須為正整數")
        if label != "數量":
            # The canonical Receiving _number() rejects unrepresentable
            # physical dimensions. Reject before even staging a Bay edit.
            try:
                float(value)
            except (OverflowError, ValueError) as exc:
                raise ValueError(f"{label} 超出可表示尺寸") from exc
    try:
        selected = tuple(bay_indices)
    except TypeError as exc:
        raise ValueError(f"右側必須高亮剛好 {expected_count} 個箱體") from exc
    bay_count = len(layout["sets"][index]["bays"])
    # Verify every physical Bay ID before hashing; bool aliases int 1
    # and nested UI arrays otherwise cause unhandled TypeError.
    if (len(selected) != expected_count
            or any(type(i) is not int or not 0 <= i < bay_count for i in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError(f"右側必須高亮剛好 {expected_count} 個箱體")
    # One operator confirmation is one atomic topology transaction. The
    # old loop called update_receiving_bay() for every highlighted Bay;
    # that helper normalizes the *entire* Set/Bay/Joint layout twice on
    # each call, rebuilding even untouched Bays. Keep the same per-Bay
    # door-partition checks but validate the final candidate only once.
    candidate, dirty = layout, []
    for bay_index in selected:
        current = candidate["sets"][index]["bays"][bay_index]
        changes = {"width": width, "height": height, "depth": depth}
        if all(float(current[k]) == v for k, v in changes.items()):
            continue
        door = current.get("door_state")
        if door and (float(current["width"]) != width or float(current["height"]) != height):
            columns = door.get("door_layout_columns") or ()
            if door.get("multi_door_enabled") and not columns:
                raise ValueError(f"第{bay_index + 1}連門分割資料不完整")
            if columns:
                widths = complete_partition([item[0] for item in columns[:-1]], width)
                if not widths.valid or len(widths.values) != len(columns):
                    raise ValueError(f"第{bay_index + 1}連 W 不符合門分割")
                new_cols = []
                for new_w, (_, heights) in zip(widths.values, columns):
                    sizes = complete_partition(heights[:-1], height)
                    if not sizes.valid or len(sizes.values) != len(heights):
                        raise ValueError(f"第{bay_index + 1}連 H 不符合門分割")
                    new_cols.append([new_w, list(sizes.values)])
                changes["door_state"] = {**deepcopy(door), "door_layout_columns": new_cols}
        if not dirty:
            candidate = deepcopy(layout)
        # Existing update_receiving_bay() casts numeric inputs to float
        # before canonical normalization; preserve that data contract.
        updated_bay = {
            **current, **{axis: float(value) for axis, value in changes.items()
                          if axis in ("width", "height", "depth")},
            **({"door_state": changes["door_state"]} if "door_state" in changes else {}),
        }
        if (float(current["width"]) != width
                and updated_bay.get("nfb_config_submitted") is True):
            # This fast multi-selection operator intentionally bypasses
            # update_receiving_bay's repeated full-layout normalization.
            # It must still enforce that same per-Bay X datum invalidation
            # when the physical width changes; never keep old confirmed X.
            from ae_engine.receiving_nfb_persistence import reconfirm_copied_nfb_config
            updated_bay["nfb_config"] = reconfirm_copied_nfb_config(
                updated_bay["nfb_config"]
            )
        transition_horizontal_divider_occupancy(current, updated_bay)
        transition_upper_inner_panel_occupancy(current, updated_bay)
        transition_upper_top_frame_occupancy(current, updated_bay)
        transition_upper_side_frame_occupancies(current, updated_bay)
        candidate["sets"][index]["bays"][bay_index] = updated_bay
        dirty.append(str(current["stable_id"]))
    if not dirty:
        return layout, ()
    # Normalize and check *all* dependencies/Joints once. Any failure
    # leaves both the canonical layout and dirty bookkeeping unchanged.
    validated = normalize_receiving_layout(candidate)
    return validated, tuple(dirty)

def resize_receiving_bays_with_family_defaults(layout, *, set_index, bay_count):
    """Engine-owned real-Bay topology resize with Receiving Family new-Bay W/H/D.

    The low-level copy-by-value resize stays available to source migration and
    tests. This operator transaction resets *only newly appended* Bay sizes
    to current live Receiving Family defaults; existing physical Bays, shared
    sources and Joint identities retain their canonical authority.
    """
    from .cabinet_types.receiving import BOX_BODY_DEFAULTS

    before_count = len(layout["sets"][set_index]["bays"])
    candidate = resize_receiving_bays(
        layout, set_index=set_index, bay_count=bay_count,
    )
    new_count = len(candidate["sets"][set_index]["bays"])
    if new_count <= before_count:
        return candidate
    defaults = tuple(float(BOX_BODY_DEFAULTS[axis]) for axis in ("w", "h", "d"))
    if any(not value.is_integer() or value <= 0 for value in defaults):
        raise ValueError("受電箱預設 W/H/D 必須為正整數毫米")
    candidate, _changed = apply_receiving_bay_dimensions(
        candidate, set_index, tuple(range(before_count, new_count)),
        width=int(defaults[0]), height=int(defaults[1]), depth=int(defaults[2]),
        expected_count=new_count - before_count,
    )
    return candidate

def resize_receiving_operator_topology_with_removed_ids(
    layout, *, set_index=None, bay_count=None, set_count=None,
):
    """Stage one fully validated Set/Bay resize and its physical deletion IDs.

    The returned candidate is detached: callers confirm destructive removal
    before accepting it. Invalid layout, Family defaults or source ID drift
    cannot modify an existing saved project or GUI protection bookkeeping.
    """
    if (bay_count is None) == (set_count is None):
        raise ValueError("必須且只能指定一種 Receiving Set／Bay 數量")
    if bay_count is not None:
        if type(set_index) is not int or set_index < 0:
            raise ValueError("Receiving Set index must be a nonnegative integer")
        candidate = resize_receiving_bays_with_family_defaults(
            layout, set_index=set_index, bay_count=bay_count,
        )
        removed = receiving_destructive_tail_ids(
            layout, set_index=set_index, bay_count=bay_count,
        )
    else:
        if set_index is not None:
            raise ValueError("指定 Set 數量不得夾帶 Bay index")
        candidate = resize_receiving_sets(layout, set_count=set_count)
        removed = receiving_destructive_tail_ids(layout, set_count=set_count)
    before_ids = receiving_layout_stable_ids(layout)
    after_ids = set(receiving_layout_stable_ids(candidate))
    actual_removed = {sid for sid in before_ids if sid not in after_ids}
    if len(removed) != len(set(removed)) or set(removed) != actual_removed:
        raise ValueError("Receiving 刪除來源與實體 Set/Bay 結果不一致")
    return candidate, tuple(removed)


def adjust_receiving_operator_set_count_with_removed_ids(layout, *, delta):
    """Resolve +/- physical Sets and their true deleted IDs in one Engine call.

    The UI submits only the operator delta. The canonical Engine enforces the
    permanent Set1 rule and stages new Set/Bay identity from the existing
    absolute resize. Removal consent remains with the GUI before commit.
    """
    if type(delta) is not int:
        raise ValueError("Receiving Set delta must be an integer")
    source = normalize_receiving_layout(layout)
    count = len(source["sets"])
    wanted = max(1, count + delta)
    if wanted == count:
        return source, (), False
    candidate, removed = resize_receiving_operator_topology_with_removed_ids(
        source, set_count=wanted,
    )
    return candidate, removed, True


def resize_receiving_operator_connections_by_delta_with_removed_ids(
    layout, *, set_index, delta,
):
    """Stage a +/- Bay operator click and exact removed physical IDs atomically.

    The delta, minimum-one-Bay rule and effective change belong to the Engine
    topology owner. A rejected source/Family default leaves selection,
    protected IDs and the original saved Layout entirely to its caller.
    This reuses the existing absolute-size transaction and never substitutes
    GUI-derived manufacturing identities or copies of physical geometry.
    """
    if type(set_index) is not int:
        raise ValueError("Receiving Set index must be an integer")
    if type(delta) is not int:
        raise ValueError("Receiving Bay delta must be an integer")
    original = normalize_receiving_layout(layout)
    if set_index < 0 or set_index >= len(original["sets"]):
        raise IndexError("Receiving Set index out of range")
    current = len(original["sets"][set_index]["bays"])
    wanted = max(1, current + delta)
    candidate, removed = resize_receiving_operator_topology_with_removed_ids(
        original, set_index=set_index, bay_count=wanted,
    )
    return candidate, removed, wanted != current


def receiving_layout_stable_ids(layout: Mapping[str, object]) -> tuple[str, ...]:
    """Stable physical Set/Bay/Joint IDs in original canonical saved order."""
    normalized = normalize_receiving_layout(layout)
    result: list[str] = []
    for set_row in normalized["sets"]:
        result.append(str(set_row["stable_id"]))
        result.extend(str(row["stable_id"]) for row in set_row["bays"])
        result.extend(str(row["stable_id"]) for row in set_row["joints"])
    return tuple(result)
