"""Engine-owned Receiving fresh mode and atomic in-memory mode transactions.

The GUI passes confirmed operator source and receives detached state. The Engine
owns physical layout, Door topology, Quantity source, NFB seed and custom IDs.
"""
from copy import deepcopy
from collections.abc import Mapping

from .receiving_quantity_versions import QuantityModel, QUANTITY_MODE, SET_BAY_MODE
from .cabinet_types import receiving
from .receiving_quantity_box import BOX_KEY, positive_dimension, project_common_box
from .custom_part_catalog import resolve_custom_part_catalog


# Existing top-level physical presence is shared by Vault/Receiving operator
# workspaces. This tuple is the canonical Engine source, not a GUI fallback.
DEFAULT_OPERATOR_EXISTING_PARTS = ("box_body", "head", "tail", "door", "base_plate")


def fresh_receiving_mode(mode, dimensions, *, thickness=2.0, auto_nfb=False):
    """Start from Family defaults and confirmed dimensions, never another Bay."""
    from .sheetmetal_part_adapters import complete_partition
    from .receiving_layout import (
        new_receiving_layout, ensure_receiving_layout, _validate_common_receiving_state,
        RECEIVING_DOOR_STATE_KEYS,
    )
    if not isinstance(mode, str) or mode not in {QUANTITY_MODE, SET_BAY_MODE}:
        raise ValueError("不合法的受電箱操作模式")
    if not isinstance(dimensions, Mapping):
        raise ValueError("請明確確認 W/H/D")
    dims = {axis: positive_dimension(dimensions.get(axis), axis) for axis in ("w", "h", "d")}
    result = receiving.apply_family_defaults({"t": positive_dimension(thickness, "t")})
    result["existing_parts"] = list(DEFAULT_OPERATOR_EXISTING_PARTS)
    result.update(dims)
    # Complete the Family's user-owned partitions through the canonical helper.
    defaults = receiving.default_door_layout_columns()
    widths = complete_partition([row[0] for row in defaults[:-1]], dims["w"])
    if not widths.valid or len(widths.values) != len(defaults):
        raise ValueError("W 不符合 Family 門分割")
    columns = []
    for width, (_, heights) in zip(widths.values, defaults):
        partition = complete_partition(heights[:-1], dims["h"])
        if not partition.valid or len(partition.values) != len(heights):
            raise ValueError("H 不符合 Family 門分割")
        columns.append([width, list(partition.values)])
    result["door_layout_columns"] = columns
    result["receiving_layout"] = new_receiving_layout(
        width=dims["w"], height=dims["h"], depth=dims["d"],
        new_physical_board=(mode == SET_BAY_MODE),
        door_state={key: deepcopy(result[key]) for key in RECEIVING_DOOR_STATE_KEYS if key in result}
        if mode == SET_BAY_MODE else None,
    )
    result = ensure_receiving_layout(result)
    result["active_mode"] = mode
    _validate_common_receiving_state(result)
    if mode == QUANTITY_MODE:
        result["quantity"] = QuantityModel().snapshot()
        result[BOX_KEY] = {
            **dims, "back_panel_mode": "FULL", "inner_door_layers": 1,
            "switch_brand": "士林",
            "door_state": {key: deepcopy(result[key]) for key in RECEIVING_DOOR_STATE_KEYS if key in result},
        }
        result = project_common_box(result)
    if auto_nfb:
        from .receiving_fresh_nfb_defaults import (
            seed_fresh_receiving_nfb_source,
            seed_fresh_receiving_quantity_nfb_source,
        )
        if mode == QUANTITY_MODE:
            result = seed_fresh_receiving_quantity_nfb_source(result)
        else:
            result = seed_fresh_receiving_nfb_source(result)
    return result


def _project_receiving_global_libraries(target, source, *, replace_missing):
    """Project only the three project-global ledgers, not physical Bay data."""
    from .receiving_hole_candidates import normalize_candidates
    from .receiving_inner_door_candidates import normalize_inner_candidates
    from .operator_scoped_base_plate_marks import (
        SCOPED_BASE_PLATE_MARKS, normalize_scoped_base_plate_mark_ledger,
    )
    libraries = (
        ("receiving_hole_candidates", normalize_candidates),
        ("receiving_inner_door_candidates", normalize_inner_candidates),
        (SCOPED_BASE_PLATE_MARKS, normalize_scoped_base_plate_mark_ledger),
    )
    # Normalize the entire transaction before publishing any one ledger.
    updates = {
        key: deepcopy(normalize(source[key]))
        for key, normalize in libraries if key in source
    }
    result = dict(target)
    if replace_missing:
        for key, _ in libraries:
            if key not in source:
                result.pop(key, None)
    result.update(updates)
    return result


def project_operator_receiving_candidate_libraries(snapshot, *, live_source=None,
                                                   committed_source=None,
                                                   read_committed_source=None):
    """Project the Main Save source; live deletion and closed fallback differ.

    The already-active live project is authoritative for missing keys too.
    The committed fallback supplements an existing Main reconstruction but
    does not erase its absent fields. This is a project source operation:
    no Bay assignment, geometry, or manufacturing authorization is created.
    """
    result = dict(snapshot)
    model = result.get("model")
    if model not in ("受電箱", "RECEIVING"):
        return result
    if isinstance(live_source, dict) and live_source.get("model") == model:
        return _project_receiving_global_libraries(
            result, live_source, replace_missing=True,
        )
    if read_committed_source is not None:
        if committed_source is not None:
            raise ValueError("RECEIVING_CANDIDATE_COMMITTED_SOURCE_AMBIGUOUS")
        committed_source = read_committed_source()
    if isinstance(committed_source, dict) and committed_source.get("model") == model:
        return _project_receiving_global_libraries(
            result, committed_source, replace_missing=False,
        )
    return result


class ReceivingModeSession:
    """Only successful transitions mutate active state or session buffers."""

    def __init__(self, snapshot, *, validator=None):
        if not receiving.is_receiving_snapshot(snapshot):
            raise ValueError("雙向模式僅適用於受電箱")
        self._active = deepcopy(dict(snapshot))
        mode = self._active.get("active_mode", SET_BAY_MODE)
        self._check_mode(mode)
        self._mode = mode
        self._buffers = {}
        self._validator = validator

    @staticmethod
    def _check_mode(mode):
        if not isinstance(mode, str) or mode not in {QUANTITY_MODE, SET_BAY_MODE}:
            raise ValueError("不合法的受電箱操作模式")

    def snapshot(self):
        return deepcopy(self._active)

    def needs_initialization(self, target):
        self._check_mode(target)
        return target != self._mode and target not in self._buffers

    def switch(self, target, *, dimensions=None, current_snapshot=None):
        self._check_mode(target)
        if target == self._mode:
            return False
        current = deepcopy(dict(current_snapshot)) if current_snapshot is not None else self.snapshot()
        if current.get("active_mode", SET_BAY_MODE) != self._mode:
            raise ValueError("目前編輯狀態的模式不符")
        if target in self._buffers:
            candidate = deepcopy(self._buffers[target])
        else:
            if dimensions is None:
                return False
            candidate = fresh_receiving_mode(
                target, dimensions, thickness=current.get("t", 2.0),
                auto_nfb=True,
            )
            if self._validator is not None:
                self._validator(deepcopy(candidate))
        # One project allocator spans both memory-only mode buffers. Retain
        # history without copying any inactive physical sheet into a new mode.
        catalog = resolve_custom_part_catalog
        next_id = max(catalog(value).snapshot()["next_id"]
                      for value in (current, candidate, *self._buffers.values()))
        if next_id > 1:
            payload = catalog(candidate).snapshot()
            payload["next_id"] = next_id
            candidate["custom_parts"] = payload
            if "workspace" in candidate:
                candidate["workspace"]["custom_parts"] = deepcopy(payload)
        # The project-wide Family preset registry and factory seed are not
        # physical sheet data owned by Quantity or Set/Bay. A fresh Receiving
        # mode intentionally discards inactive sheets, but must retain these
        # read-only inputs so leaving Receiving can restore the prior Vault
        # dimensions/structure. Never copy W/H/D or sheet topology here.
        for global_key in ("_runtime_family_presets", "factory_defaults"):
            if global_key in current:
                candidate[global_key] = deepcopy(current[global_key])
        # Project-global deletion must also cross the inactive mode buffer.
        candidate = _project_receiving_global_libraries(
            candidate, current, replace_missing=True,
        )
        self._buffers[self._mode] = current
        self._active = candidate
        self._mode = target
        return True
