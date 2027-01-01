# -*- coding: utf-8 -*-
"""Canonical Engine ownership of Door grid W/H partitions and operator edits.

This is a source-for-source migration of the verified Phase7 A2 application
algorithms. No different tolerance, Fold formula or physical manufacturing
capability is introduced. GUI never owns partition/remainder arithmetic.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite
from typing import Sequence

from .operator_settings_transactions import normalize_operator_settings_boolean
from .sheetmetal_part_adapters import (
    complete_partition,
    validate_door_layout_dimensions,
    door_layout_part_key, door_layout_source_key, derive_door_layout_cells,
)


@dataclass(frozen=True)
class DoorLayoutColumnState:
    width: float
    width_auto: bool
    heights: tuple[float, ...]
    height_auto: tuple[bool, ...]


@dataclass(frozen=True)
class DoorLayoutResolvedColumn:
    width: float
    width_auto: bool
    heights: tuple[float, ...]
    height_auto: tuple[bool, ...]
    height_completion: object


@dataclass(frozen=True)
class DoorLayoutRecomputeResult:
    columns: tuple[DoorLayoutResolvedColumn, ...]
    width_completion: object
    selected_key: str


@dataclass(frozen=True)
class DoorLayoutCommitValidation:
    valid: bool
    maximum: float
    other_fixed: float
    keep_auto: bool


def _positive_total(label: str, value: float) -> float:
    # Public controller mutations must not coerce corrupt saved Boolean/NaN
    # geometry into physical dimensions before the validation boundary.
    if isinstance(value, bool):
        raise ValueError(f"{label} 必須是有限正數")
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} 必須是有限正數") from exc
    if not isfinite(value) or value <= 0:
        raise ValueError(f"{label} 必須是有限正數")
    return value


def _physical_cell_index(label: str, value: int, count: int) -> int:
    # An index refers to a specific physical Door cell, never Python's
    # bool alias, negative-index wrapping or int(0.9) truncation.
    if type(value) is not int or value < 0 or value >= count:
        raise ValueError(f"{label} 必須是目前門片的有效整數索引")
    return value


def validate_operator_door_grid_edit_index(
    index: object, *, count: object, axis: str,
) -> int:
    """Qualify a live Door column/row edit target before any GUI list lookup.

    The existing Engine _physical_cell_index owns index identity. Callers
    supply only the number of currently present GUI controls, never fabricate
    a DoorLayoutCell from invalid or partially edited draft dimensions.
    """
    labels = {"column": "門片欄位", "row": "門片層數"}
    if axis not in labels:
        raise ValueError("DOOR_LAYOUT_EDIT_AXIS_INVALID")
    if type(count) is not int or count < 0:
        raise ValueError("DOOR_LAYOUT_EDIT_COUNT_INVALID")
    return _physical_cell_index(labels[axis], index, count)


def normalize_operator_door_grid_dimension(raw: object, *, field: str) -> float:
    """Public raw physical dimension validation for a Door cell/box-axis edit."""
    labels = {
        "w": "W", "h": "H",
        "column_width": "欄寬", "row_height": "高度",
    }
    if field not in labels:
        raise ValueError("不支援的門格尺寸來源")
    return _positive_total(labels[field], raw)


def resolve_operator_door_layout_cell(cells, column_index, row_index):
    """Select only an existing canonical physical Door cell; never invent ID."""
    if type(column_index) is not int or type(row_index) is not int or column_index < 0 or row_index < 0:
        raise ValueError("DOOR_LAYOUT_CELL_ID_INVALID")
    matches = []
    for cell in tuple(cells or ()):
        try:
            door_layout_part_key(cell)  # Existing physical identity owner.
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("DOOR_LAYOUT_CELL_SOURCE_INVALID") from exc
        if cell.column_index == column_index and cell.row_index == row_index:
            matches.append(cell)
    if len(matches) != 1:
        raise ValueError("DOOR_LAYOUT_CELL_ID_UNAVAILABLE")
    return matches[0]


def _normalized_auto_columns(columns: Sequence[DoorLayoutColumnState]) -> tuple[DoorLayoutColumnState, ...]:
    """Trust no raw auto/fixed flags before physical Door partitions are built.

    Reuse the original public Settings boolean source contract, so serialized
    "false" remains fixed rather than Python's bool("false") == True.
    Reject any invalid row flags or arity before using zip() or geometry.
    """
    normalized = []
    try:
        source = tuple(columns)
    except (TypeError, ValueError) as exc:
        raise ValueError("DOOR_LAYOUT_AUTO_SOURCE_INVALID") from exc
    for column in source:
        try:
            heights = tuple(column.heights)
            flags = tuple(column.height_auto)
            width_auto = normalize_operator_settings_boolean(column.width_auto)
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("DOOR_LAYOUT_AUTO_SOURCE_INVALID") from exc
        if not heights or len(heights) != len(flags):
            raise ValueError("DOOR_LAYOUT_AUTO_ROWS_MISMATCH")
        try:
            height_auto = tuple(normalize_operator_settings_boolean(flag) for flag in flags)
        except (TypeError, ValueError) as exc:
            raise ValueError("DOOR_LAYOUT_AUTO_SOURCE_INVALID") from exc
        # Raw fixed dimensions are physical sources in all three public
        # Door transactions. float(True) silently fabricated a 1-mm plate;
        # qualify them *before* any partition or other-fixed calculation.
        # Auto placeholders are not fixed materials: their actual W/H is
        # still computed by the original complete_partition solver.
        width = (
            _positive_total("欄寬", column.width)
            if not width_auto else column.width
        )
        verified_heights = tuple(
            _positive_total("高度", value) if not is_auto else value
            for value, is_auto in zip(heights, height_auto)
        )
        normalized.append(DoorLayoutColumnState(
            width=width, width_auto=width_auto,
            heights=verified_heights, height_auto=height_auto,
        ))
    return tuple(normalized)


def _resolved_column(width, width_auto, column, total_height):
    """Use one existing partition solver for authored H, regardless of W ownership."""
    fixed_heights = [] if column is None else [
        float(value) for value, is_auto in zip(column.heights, column.height_auto)
        if not is_auto
    ]
    completion = complete_partition(fixed_heights, total_height, tolerance=0.01)
    auto_flags = tuple(i == completion.auto_index for i in range(len(completion.values)))
    return DoorLayoutResolvedColumn(
        width=float(width), width_auto=width_auto,
        heights=tuple(float(value) for value in completion.values),
        height_auto=auto_flags, height_completion=completion,
    )


def _authored_auto_width_column(columns):
    """An automatic width may already own explicitly authored row heights."""
    auto_columns = tuple(c for c in columns if c.width_auto)
    authored = tuple(c for c in auto_columns if not all(c.height_auto))
    if authored and len(auto_columns) != 1:
        raise ValueError("自動欄的固定高度來源不明確")
    return authored[0] if authored else None


def _require_retained_owned_cells(columns, resolved, owner_sources):
    """Refuse an implicit dimension edit that removes an authored physical cell.

    Explicit row/column deletion still uses the existing detached remap API.
    A remainder is a real Door whenever it contains authored data; its
    positional key must not silently disappear and later attach to a new cell.
    """
    if owner_sources is None:
        return
    from collections.abc import Mapping
    from .door_layout_physical_remap import (
        _canonical_remap_cell_key, receiving_inner_door_stable_id_for_cell,
    )
    if not isinstance(owner_sources, Mapping):
        raise ValueError("門格來源無效，請重新開啟專案")
    cell_sources = owner_sources.get("cell_sources") or {}
    physical_sources = owner_sources.get("physical_sources") or {}
    inner_doors = owner_sources.get("inner_doors") or ()
    if not cell_sources and not physical_sources and not inner_doors:
        return
    if not any(cell_sources.values()) and not any(physical_sources.values()) and not inner_doors:
        return
    # Existing topology functions own cell identity; no index-based material
    # calculation or inference from a display selection.
    prior = derive_door_layout_cells(tuple((c.width, c.heights) for c in columns))
    remaining = {
        door_layout_source_key(c) for c in derive_door_layout_cells(
            tuple((c.width, c.heights) for c in resolved)
        )
    }
    disappeared = {door_layout_source_key(c): c for c in prior
                   if door_layout_source_key(c) not in remaining}
    if not disappeared:
        return

    owned = set()
    for store in cell_sources.values():
        for key, value in dict(store or {}).items():
            if value:
                owned.add(_canonical_remap_cell_key(key))
    for row in inner_doors:
        if isinstance(row, Mapping):
            owned.add(_canonical_remap_cell_key(row.get("cell_key")))
    for key, cell in disappeared.items():
        part = door_layout_part_key(cell)
        inner_prefix = "inner_door:" + receiving_inner_door_stable_id_for_cell(key) + ":"
        for store in physical_sources.values():
            for part_key, value in dict(store or {}).items():
                if isinstance(value, Mapping):
                    present = any(value.values())
                else:
                    present = bool(value)
                if present and (part_key == part or
                                (isinstance(part_key, str) and part_key.startswith(inner_prefix))):
                    owned.add(key)
        if key in owned:
            raise ValueError(
                f"第 {cell.column_index + 1} 欄第 {cell.row_index + 1} 層門片已有加工或設定資料，"
                "不可透過尺寸變更讓門片消失；請先處理原資料或使用明確刪除操作。"
            )


def recompute_door_layout(
    columns: Sequence[DoorLayoutColumnState],
    *,
    total_width: float,
    total_height: float,
    selected_key: str,
    owner_sources=None,
) -> DoorLayoutRecomputeResult:
    columns = _normalized_auto_columns(columns)
    total_width = _positive_total("W", total_width)
    total_height = _positive_total("H", total_height)
    fixed_columns = [column for column in columns if not column.width_auto]
    width_completion = complete_partition(
        [float(column.width) for column in fixed_columns],
        total_width,
        tolerance=0.01,
    )
    authored_auto = _authored_auto_width_column(columns)
    if authored_auto is not None and width_completion.auto_index is None:
        raise ValueError("自動欄已有固定高度，不能消除剩餘欄寬")
    resolved = [
        _resolved_column(column.width, False, column, total_height)
        for column in fixed_columns
    ]
    if width_completion.auto_index is not None:
        auto_width = width_completion.values[width_completion.auto_index]
        resolved.append(_resolved_column(auto_width, True, authored_auto, total_height))

    if not resolved:
        raise ValueError("門配置至少需要一欄")
    _require_retained_owned_cells(columns, resolved, owner_sources)

    try:
        c_text, r_text = str(selected_key or "").split(":", 1)
        column_index, row_index = int(c_text), int(r_text)
    except (TypeError, ValueError):
        column_index = row_index = 0
    column_index = min(max(column_index, 0), len(resolved) - 1)
    row_index = min(max(row_index, 0), len(resolved[column_index].heights) - 1)
    return DoorLayoutRecomputeResult(
        columns=tuple(resolved),
        width_completion=width_completion,
        selected_key=f"{column_index}:{row_index}",
    )


def plan_operator_door_grid_deletion(
    columns, *, total_width, total_height, operation, column_index, row_index=None,
):
    """Resolve the surviving partition before any physical source is remapped.

    A removed last fixed row becomes the normal full-height auto remainder;
    this is the same blank replacement rule used for the last fixed column.
    Invalid totals, sources or remaining partitions never authorize deletion.
    """
    from .operator_settings_transactions import normalize_operator_source_dimension
    total_width = normalize_operator_source_dimension(total_width, field="w")
    total_height = normalize_operator_source_dimension(total_height, field="h")
    columns = list(_normalized_auto_columns(columns))
    column_index = _physical_cell_index("門片欄位", column_index, len(columns))
    current = columns[column_index]
    if operation == "delete_column" and row_index is None:
        if current.width_auto:
            return None
        del columns[column_index]
        selected = "0:0"
    elif operation == "delete_row":
        row_index = _physical_cell_index("門片層數", row_index, len(current.heights))
        if current.height_auto[row_index]:
            return None
        heights = current.heights[:row_index] + current.heights[row_index + 1:]
        flags = current.height_auto[:row_index] + current.height_auto[row_index + 1:]
        if not heights:
            heights, flags = (total_height,), (True,)
        columns[column_index] = DoorLayoutColumnState(current.width, current.width_auto, heights, flags)
        selected = f"{column_index}:0"
    else:
        raise ValueError("門格刪除操作不正確")
    result = recompute_door_layout(columns, total_width=total_width, total_height=total_height,
                                   selected_key=selected)
    if not result.width_completion.valid or any(not c.height_completion.valid for c in result.columns):
        raise ValueError("刪除後的門配置仍超過盤體包外尺寸")
    return result


def door_layout_cells(columns, *, total_width: float, total_height: float):
    # Do not erase a malformed saved Boolean before the manufacturing
    # validator sees its original type (float(True) would become 1 mm).
    return validate_door_layout_dimensions(
        columns,
        total_width=total_width,
        total_height=total_height,
        tolerance=0.01,
    )


def validate_width_commit(
    columns: Sequence[DoorLayoutColumnState],
    column_index: int,
    total_width: float,
    current: float,
    *, total_height=None, owner_sources=None,
) -> DoorLayoutCommitValidation:
    columns = _normalized_auto_columns(columns)
    total_width = _positive_total("W", total_width)
    current = _positive_total("欄寬", current)
    column_index = _physical_cell_index("門片欄位", column_index, len(columns))
    other_fixed = sum(
        float(column.width)
        for index, column in enumerate(columns)
        if index != column_index and not column.width_auto
    )
    maximum = total_width - other_fixed
    column = columns[column_index]
    expected = total_width - other_fixed
    keep_auto = bool(column.width_auto and abs(current - expected) <= 0.01)
    # Refuse a width edit that consumes an independently authored automatic
    # column before the GUI commits flags or mm. A promoted auto column
    # itself retains its rows as a regular fixed column.
    authored_auto = _authored_auto_width_column(
        tuple(c for i, c in enumerate(columns) if i != column_index)
    )
    if authored_auto is not None and current <= maximum + 0.01:
        completion = complete_partition(
            [float(c.width) for i, c in enumerate(columns)
             if i != column_index and not c.width_auto] + [current],
            total_width, tolerance=0.01,
        )
        if completion.auto_index is None:
            raise ValueError("自動欄已有固定高度，不能消除剩餘欄寬")
    if owner_sources is not None and current <= maximum + 0.01:
        proposed = list(columns)
        proposed[column_index] = replace(column, width=current, width_auto=keep_auto)
        recompute_door_layout(proposed, total_width=total_width, total_height=total_height,
                              selected_key="0:0", owner_sources=owner_sources)
    return DoorLayoutCommitValidation(
        valid=current <= maximum + 0.01,
        maximum=maximum,
        other_fixed=other_fixed,
        keep_auto=keep_auto,
    )


def validate_height_commit(
    columns: Sequence[DoorLayoutColumnState],
    column_index: int,
    row_index: int,
    total_height: float,
    current: float,
    *, total_width=None, owner_sources=None,
) -> DoorLayoutCommitValidation:
    columns = _normalized_auto_columns(columns)
    total_height = _positive_total("H", total_height)
    current = _positive_total("高度", current)
    column_index = _physical_cell_index("門片欄位", column_index, len(columns))
    column = columns[column_index]
    row_index = _physical_cell_index("門片層數", row_index, len(column.heights))
    other_fixed = sum(
        float(value)
        for index, (value, is_auto) in enumerate(zip(column.heights, column.height_auto))
        if index != row_index and not is_auto
    )
    maximum = total_height - other_fixed
    expected = total_height - other_fixed
    keep_auto = bool(column.height_auto[row_index] and abs(current - expected) <= 0.01)
    if owner_sources is not None and current <= maximum + 0.01:
        proposed = list(columns)
        heights = list(column.heights)
        flags = list(column.height_auto)
        heights[row_index], flags[row_index] = current, keep_auto
        proposed[column_index] = replace(column, heights=tuple(heights), height_auto=tuple(flags))
        recompute_door_layout(proposed, total_width=total_width, total_height=total_height,
                              selected_key="0:0", owner_sources=owner_sources)
    return DoorLayoutCommitValidation(
        valid=current <= maximum + 0.01,
        maximum=maximum,
        other_fixed=other_fixed,
        keep_auto=keep_auto,
    )
