# -*- coding: utf-8 -*-
"""Door-layout grid/state adapter for Phase6ApplicationHost.

Receiving inner-door controls intentionally remain outside this module.
"""
from __future__ import annotations

import tkinter as tk
from copy import deepcopy

from ae_engine import manufacturing_api
from gui_modules.application.door_layout_controller import (
    DoorLayoutColumnState as _DoorLayoutColumnState,
    door_layout_cells as _door_layout_cells_impl,
    recompute_door_layout as _recompute_door_layout_impl,
    remap_owned_data as _remap_door_layout_owned_data_impl,
    validate_height_commit as _validate_door_layout_height_commit_impl,
    validate_width_commit as _validate_door_layout_width_commit_impl,
)
from gui_modules.parts.panels.door import (
    _parse_layout_value as _parse_layout_value_impl,
    _reject_door_layout_dimension as _reject_door_layout_dimension_impl,
)

def _door_layout_number_text(value):
    value = float(value)
    return str(int(value)) if value.is_integer() else str(value)

def _new_door_layout_column(self, width, heights, *, width_auto=False, height_auto=None):
    height_values = list(heights)
    if height_auto is None:
        height_auto = [False] * len(height_values)
    # Booleans affecting physical Door partition ownership belong to Engine.
    # Decode before allocating any Tk widgets so invalid source is atomic.
    width_auto = manufacturing_api.normalize_operator_settings_boolean(width_auto)
    height_auto = [
        manufacturing_api.normalize_operator_settings_boolean(v) for v in height_auto
    ]
    return {
        "width_var": tk.StringVar(value=self._door_layout_number_text(width)),
        "width_auto": width_auto,
        "width_committed": float(width),
        "height_vars": [tk.StringVar(value=self._door_layout_number_text(v)) for v in height_values],
        "height_auto": height_auto,
        "height_committed": [float(v) for v in height_values],
        "height_completion": None,
    }

def set_door_layout_columns(self, columns):
    """Replace Door layout with explicit user values, then append any W/H remainders."""
    # Validate every authored physical cell *before* creating Tk rows or
    # modifying the saved Door layout; bool/NaN must not become 1mm holes.
    validated = []
    for width, heights in columns:
        height_values = list(heights)
        if not height_values:
            raise ValueError("每一欄至少需要一層高度")
        validated.append((
            manufacturing_api.normalize_operator_source_dimension(
                width, field="w",
            ),
            [
                manufacturing_api.normalize_operator_source_dimension(
                    height, field="h",
                )
                for height in height_values
            ],
        ))
    if not validated:
        raise ValueError("門配置至少需要一欄")
    # A project restore uses both physical totals during recompute. Refuse an
    # invalid live axis before replacing its prior cell model or selection.
    manufacturing_api.normalize_operator_source_dimension(self.w_var.get(), field="w")
    manufacturing_api.normalize_operator_source_dimension(self.h_var.get(), field="h")
    model = [
        self._new_door_layout_column(width, heights)
        for width, heights in validated
    ]
    self.door_layout_columns = model
    self.door_layout_selected_var.set("0:0")
    self._recompute_door_layout_remainders(rebuild=False)
    if hasattr(self, "door_layout_columns_frame"):
        self.rebuild_door_layout_ui()

def _ensure_door_layout_default(self):
    if self.door_layout_columns:
        return
    # An invalid source must never turn into AE's factory W/H defaults.
    # The exact positive, finite physical dimensions belong to Engine.
    width = manufacturing_api.normalize_operator_source_dimension(
        self.w_var.get(), field="w",
    )
    height = manufacturing_api.normalize_operator_source_dimension(
        self.h_var.get(), field="h",
    )
    self.door_layout_columns = [self._new_door_layout_column(width, [height])]
    self._recompute_door_layout_remainders(rebuild=False)

def _parse_layout_value(var, label):
    return _parse_layout_value_impl(var, label)

def _door_layout_controller_columns(self):
    columns = []
    for index, column in enumerate(self.door_layout_columns, start=1):
        columns.append(_DoorLayoutColumnState(
            width=self._parse_layout_value(column["width_var"], f"欄 {index} 寬度"),
            width_auto=column.get("width_auto", False),
            heights=tuple(
                self._parse_layout_value(var, f"欄 {index} 第 {row} 層高度")
                for row, var in enumerate(column["height_vars"], start=1)
            ),
            height_auto=tuple(column["height_auto"]),
        ))
    return tuple(columns)

def _recompute_door_layout_remainders(self, *, rebuild=True):
    """Apply the bounded application Door Layout transition to Tk presentation state."""
    if not self.door_layout_columns:
        return
    try:
        total_width = manufacturing_api.normalize_operator_source_dimension(
            self.w_var.get(), field="w",
        )
        total_height = manufacturing_api.normalize_operator_source_dimension(
            self.h_var.get(), field="h",
        )
    except ValueError as exc:
        raise ValueError("W / H 必須先填入有效數字") from exc
    result = _recompute_door_layout_impl(
        self._door_layout_controller_columns(),
        total_width=total_width,
        total_height=total_height,
        selected_key=self.door_layout_selected_var.get(),
        owner_sources=_door_layout_owner_sources(self),
    )
    model = _door_layout_projection_rows(self, result)
    _apply_door_layout_projection(self, result, model, rebuild=rebuild)


def _door_layout_projection_rows(self, result):
    model = []
    for column in result.columns:
        item = self._new_door_layout_column(
            column.width,
            column.heights,
            width_auto=column.width_auto,
            height_auto=column.height_auto,
        )
        item["height_completion"] = column.height_completion
        model.append(item)
    return model


def _apply_door_layout_projection(self, result, model, *, rebuild):
    self.door_layout_columns = model
    self._door_layout_width_completion = result.width_completion
    self.door_layout_selected_var.set(result.selected_key)
    if rebuild and hasattr(self, "door_layout_columns_frame"):
        self.rebuild_door_layout_ui()

def get_door_layout_columns(self):
    """Read current fixed + generated remainder cells as numeric layout values."""
    if not self.door_layout_columns:
        self._ensure_door_layout_default()
    columns = []
    for column_index, column in enumerate(self.door_layout_columns, start=1):
        if isinstance(column, (list, tuple)):
            columns.append((
                manufacturing_api.normalize_operator_source_dimension(
                    column[0], field="w",
                ),
                [
                    manufacturing_api.normalize_operator_source_dimension(
                        value, field="h",
                    )
                    for value in list(column[1])
                ],
            ))
            continue
        width = self._parse_layout_value(column["width_var"], f"欄 {column_index} 寬度")
        heights = [
            self._parse_layout_value(var, f"欄 {column_index} 第 {row_index} 層高度")
            for row_index, var in enumerate(column["height_vars"], start=1)
        ]
        columns.append((width, heights))
    return columns

def _receiving_live_door_layout_source(self):
    """Read active Receiving operator dimensions/doors; NEVER edit defaults.

    The main GUI may still display its saved global W/H/D while an opened
    Designer is working on a different Receiving Quantity/Set/Bay. Door hole
    entry must consume the same project-local geometry as manufacturing.
    """
    designer = getattr(self, "fold_designer_app", None)
    source = getattr(designer, "_phase6_input_snapshot", None)
    if (not isinstance(source, dict)
            or not manufacturing_api.receiving_family_supports_back_panel_mode(source)):
        return None
    whd = getattr(designer, "_phase6_box_whd", None)
    if not isinstance(whd, dict) or any(axis not in whd for axis in ("w", "h", "d")):
        # A selected Receiving Family has an authoritative live Bay: falling
        # back to the unrelated legacy GUI header would edit the wrong panel.
        raise ValueError("目前受電箱缺少已確認的 Bay W/H/D 來源")
    columns = source.get("door_layout_columns")
    if not columns:
        raise ValueError("目前受電箱缺少已配置門分割資料")
    # This existing Engine port validates all W/H/D (including depth, which
    # the 2D Door layout alone cannot check) and preserves the original
    # numeric source types rather than converting bool/NaN in the GUI.
    validated = manufacturing_api.project_operator_receiving_settings_live_dimensions(
        source, whd, applying_settings=True,
    )
    if validated is None:
        raise ValueError("受電箱門格 Bay 實體尺寸來源未通過 Engine 驗證")
    return source, validated


def get_door_layout_cells(self):
    live = _receiving_live_door_layout_source(self)
    if live is not None:
        source, whd = live
        # Preserve the committed Bay's *raw* physical values until the
        # canonical geometry validator checks types. float(True) == 1.0
        # would otherwise mint a valid-looking 1-mm door from bad saved data.
        columns = [(row[0], tuple(row[1]))
                   for row in source["door_layout_columns"]]
        total_width, total_height = whd["w"], whd["h"]
    else:
        columns = self.get_door_layout_columns()
        try:
            total_width = self._parse_layout_value(self.w_var, "W")
            total_height = self._parse_layout_value(self.h_var, "H")
        except ValueError as exc:
            raise ValueError("W / H 必須先填入有效數字") from exc
    return _door_layout_cells_impl(
        columns, total_width=total_width, total_height=total_height
    )

def _door_layout_cell_key(cell):
    return f"{cell.column_index}:{cell.row_index}"

def get_selected_door_layout_cell(self):
    cells = self.get_door_layout_cells()
    selected_key = self.door_layout_selected_var.get()
    for cell in cells:
        if self._door_layout_cell_key(cell) == selected_key:
            return cell
    first = cells[0]
    self.door_layout_selected_var.set(self._door_layout_cell_key(first))
    return first

def select_door_layout_cell(self, column_index, row_index):
    """Select one actual Engine Door cell without inventing a physical part ID."""
    cell = manufacturing_api.resolve_operator_door_layout_cell(
        self.get_door_layout_cells(), column_index, row_index,
    )
    stable_key = manufacturing_api.door_layout_part_key(cell)
    selected_key = self._door_layout_cell_key(cell)
    self.door_layout_selected_var.set(selected_key)

    canvas = getattr(self, "canvas_door", None)
    designer = getattr(self, "fold_designer_app", None)
    if (
        designer is not None
        and str(getattr(designer, "_phase6_3d_display_mode", "") or "") == "corner_data"
    ):
        corner_canvas = getattr(designer, "corner_data_canvas", None)
        if corner_canvas is not None:
            canvas = corner_canvas
        import fold_designer_bridge as phase6_bridge
        phase6_bridge._phase6_select_corner_data_part(
            designer, stable_key, refresh_view=False
        )
    if canvas is not None:
        for key, item_id in getattr(self, "door_layout_cell_items", {}).items():
            try:
                canvas.itemconfigure(
                    item_id,
                    outline=self.COLOR_ACCENT if key == selected_key else "#30d158",
                    width=3 if key == selected_key else 2,
                )
            except tk.TclError:
                pass

    if hasattr(self, "last_door_layout_overview"):
        self.last_door_layout_overview["selected"] = selected_key

def _sync_door_canvas_double_click_binding(self):
    """Multi-door counts two Button-1 presses itself; single Door keeps Tk double-click."""
    if not hasattr(self, "canvas_door"):
        return
    self.canvas_door.unbind("<Double-Button-1>")
    if not self.multi_door_enabled_var.get():
        self.canvas_door.bind("<Double-Button-1>", self.on_door_canvas_double_click)

def toggle_multi_door_layout(self):
    self._door_layout_last_click = None
    if self.multi_door_enabled_var.get():
        self._ensure_door_layout_default()
        self._recompute_door_layout_remainders(rebuild=False)
    self._sync_door_canvas_double_click_binding()
    # 舊的欄/層表單永久不佔 Door 分頁空間；尺寸直接在 Canvas 上編輯。
    if hasattr(self, "door_layout_body"):
        self.door_layout_body.pack_forget()
    self._on_door_layout_value_changed()

def _reject_door_layout_dimension(self, var, previous_value, message):
    return _reject_door_layout_dimension_impl(self, var, previous_value, message)

def _commit_main_door_grid_edit(self, *, publish_receiving_designer=False):
    """Publish an accepted edit before a later grid edit can hide a removal."""
    controller = getattr(self, "workspace_controller", None)
    if controller is None:
        return
    current = controller.workspace_snapshot()
    if not current.get("receiving_layout"):
        return
    layout = manufacturing_api.commit_receiving_single_bay_door_controls({
        **current,
        "model": self.baseline_var.get(),
        "multi_door_enabled": self.multi_door_enabled_var.get(),
        "door_layout_columns": self.get_door_layout_columns(),
        "door_layout_scope": getattr(self, "door_layout_scope", "main") or "main",
        "door_handle_edges": getattr(self, "door_layout_handle_edges", {}) or {},
        "door_nameplate_center_datum_top": getattr(self, "door_nameplate_center_datum_top", None),
        "inner_doors": getattr(self, "receiving_inner_doors", []) or [],
    })
    if layout is not None and layout != current["receiving_layout"]:
        designer = getattr(self, "fold_designer_app", None) if publish_receiving_designer else None
        source = getattr(designer, "_phase6_input_snapshot", None)
        if designer is not None:
            # The existing singleton Bay operator transaction is the only
            # source. Do not overwrite a separately edited designer layout.
            if not isinstance(source, dict) or source.get("receiving_layout") != current["receiving_layout"]:
                raise ValueError("受電箱內門來源已變更，請重新整理後再操作")
            from fold_designer_bridge import (
                _phase6_receiving_adapter,
                _phase6_sync_receiving_current_bay,
                _phase6_sync_authoritative_derived_parts,
            )
            adapter = _phase6_receiving_adapter(designer)
            if adapter is None or adapter.layout != current["receiving_layout"]:
                raise ValueError("受電箱內門來源已變更，請重新整理後再操作")
        if designer is None:
            controller.commit_workspace({**current, "receiving_layout": layout})
            return
        # Preserve the full live workspace, not just the saved Bay: derived
        # sync can change Feature stashes even before it finishes publishing.
        original_source = deepcopy(source)
        original_workspace = deepcopy(designer.designer_workspace.snapshot())
        original_dirty = designer.designer_workspace.dirty
        try:
            controller.commit_workspace({**current, "receiving_layout": layout})
            source["receiving_layout"] = deepcopy(layout)
            _phase6_receiving_adapter(designer, reset=True)
            if not _phase6_sync_receiving_current_bay(designer):
                raise ValueError("受電箱內門來源同步失敗")
            _phase6_sync_authoritative_derived_parts(designer)
            designer.submit_update_intent("geometry", commit=True)
        except Exception:
            # Same existing state-owner restoration pattern as mode switching.
            # Do not republish a partial owner or discard unsaved Features.
            controller.commit_workspace(current)
            designer._phase6_input_snapshot.clear()
            designer._phase6_input_snapshot.update(original_source)
            _phase6_receiving_adapter(designer, reset=True)
            restored = {**original_source, **original_workspace}
            designer.designer_workspace.replace_receiving_snapshot(restored)
            if not original_dirty:
                designer.designer_workspace.mark_clean()
            raise



def commit_door_layout_width(self, column_index):
    # A stale or aliased callback must not even read another physical Door.
    column_index = manufacturing_api.validate_operator_door_grid_edit_index(
        column_index, count=len(self.door_layout_columns), axis="column",
    )
    column = self.door_layout_columns[column_index]
    # Committed geometry is the rollback authority. dict.get's default
    # argument is evaluated eagerly; parsing the dirty Entry there used to
    # raise before the input-error handler could restore the last good width.
    previous = manufacturing_api.normalize_operator_door_grid_dimension(
        column["width_committed"], field="column_width",
    )
    try:
        current = self._parse_layout_value(column["width_var"], f"欄 {column_index+1} 寬度")
        total_width = self._parse_layout_value(self.w_var, "W")
        # Recompute resolves both physical axes. Qualify the other axis
        # before promoting an automatic column or replacing committed mm.
        total_height = manufacturing_api.normalize_operator_source_dimension(self.h_var.get(), field="h")
        validation = _validate_door_layout_width_commit_impl(
            self._door_layout_controller_columns(), column_index, total_width, current,
            total_height=total_height, owner_sources=_door_layout_owner_sources(self),
        )
    except ValueError as exc:
        return self._reject_door_layout_dimension(column["width_var"], previous, str(exc))
    if not validation.valid:
        return self._reject_door_layout_dimension(
            column["width_var"], previous,
            f"欄 {column_index+1} 寬度不可超過盤體 W。\n"
            f"W = {total_width:g} mm，其餘固定欄合計 {validation.other_fixed:g} mm，"
            f"此欄最大只能輸入 {max(0.0, validation.maximum):g} mm。"
        )
    column["width_auto"] = validation.keep_auto
    column["width_committed"] = current
    self._recompute_door_layout_remainders(rebuild=True)
    _commit_main_door_grid_edit(self)
    self._on_door_layout_value_changed(recompute=False)
    return True

def commit_door_layout_height(self, column_index, row_index):
    # Validate both axes with original Engine physical identity rules before
    # touching any Tk Entry or the cached committed dimensions.
    column_index = manufacturing_api.validate_operator_door_grid_edit_index(
        column_index, count=len(self.door_layout_columns), axis="column",
    )
    column = self.door_layout_columns[column_index]
    row_index = manufacturing_api.validate_operator_door_grid_edit_index(
        row_index, count=len(column["height_vars"]), axis="row",
    )
    committed = column.get("height_committed") or []
    previous = (
        manufacturing_api.normalize_operator_door_grid_dimension(
            committed[row_index], field="row_height",
        ) if row_index < len(committed) else self._parse_layout_value(
            column["height_vars"][row_index], "高度",
        )
    )
    try:
        current = self._parse_layout_value(
            column["height_vars"][row_index], f"欄 {column_index+1} 第 {row_index+1} 層高度"
        )
        total_height = self._parse_layout_value(self.h_var, "H")
        # The same full-geometry precondition applies to a row promotion.
        total_width = manufacturing_api.normalize_operator_source_dimension(self.w_var.get(), field="w")
        validation = _validate_door_layout_height_commit_impl(
            self._door_layout_controller_columns(), column_index, row_index, total_height, current,
            total_width=total_width, owner_sources=_door_layout_owner_sources(self),
        )
    except ValueError as exc:
        return self._reject_door_layout_dimension(column["height_vars"][row_index], previous, str(exc))
    if not validation.valid:
        return self._reject_door_layout_dimension(
            column["height_vars"][row_index], previous,
            f"欄 {column_index+1} 第 {row_index+1} 層高度不可超過盤體 H。\n"
            f"H = {total_height:g} mm，同欄其他固定高度合計 {validation.other_fixed:g} mm，"
            f"此層最大只能輸入 {max(0.0, validation.maximum):g} mm。"
        )
    column["height_auto"][row_index] = validation.keep_auto
    if row_index >= len(committed):
        column["height_committed"] = [
            self._parse_layout_value(var, "高度") for var in column["height_vars"]
        ]
    else:
        column["height_committed"][row_index] = current
    self._recompute_door_layout_remainders(rebuild=True)
    _commit_main_door_grid_edit(self)
    self._on_door_layout_value_changed(recompute=False)
    return True

def add_door_layout_column(self):
    """Compatibility action: promote current auto width; remainder creates the next column."""
    self._ensure_door_layout_default()
    auto_index = next((i for i, c in enumerate(self.door_layout_columns) if c.get("width_auto")), None)
    if auto_index is not None:
        self.commit_door_layout_width(auto_index)

def _door_layout_owner_sources(self):
    """Transport the existing per-cell and physical source stores to Engine."""
    cell_names = (
        "door_layout_features", "door_layout_indicator_states",
        "door_layout_indicator_box_features",
        "door_layout_indicator_door_features", "door_layout_handle_edges",
    )
    controller = getattr(self, "workspace_controller", None)
    designer = getattr(self, "fold_designer_app", None)
    designer_workspace = getattr(designer, "designer_workspace", None)
    surface = getattr(self, "surface_features", None)

    physical = {}
    if isinstance(surface, dict):
        physical["surface"] = surface
    if controller is not None:
        physical["workspace"] = controller.part_features_snapshot()
        if hasattr(controller, "part_face_features_snapshot"):
            physical["workspace_face"] = controller.part_face_features_snapshot()
    if designer_workspace is not None:
        physical["designer"] = designer_workspace.part_features_snapshot()
        if hasattr(designer_workspace, "part_face_features_snapshot"):
            physical["designer_face"] = designer_workspace.part_face_features_snapshot()

    cell_sources = {name: getattr(self, name, {}) for name in cell_names}
    return {"cell_sources": cell_sources, "physical_sources": physical,
            "inner_doors": getattr(self, "receiving_inner_doors", None)}


def _remap_door_layout_owned_data(
    self, mapper=None, *, operation=None, column_index=None, row_index=None,
):
    """Commit prevalidated Engine physical sources; accept legacy UI cell mappings."""
    from ae_engine import manufacturing_api

    controller = getattr(self, "workspace_controller", None)
    designer = getattr(self, "fold_designer_app", None)
    designer_workspace = getattr(designer, "designer_workspace", None)
    surface = getattr(self, "surface_features", None)
    owner_sources = _door_layout_owner_sources(self)
    cell_sources = owner_sources["cell_sources"]
    physical = owner_sources["physical_sources"]
    transitions = None
    if mapper is not None:
        # Historical host callers supplied a UI positional callback. Translate
        # only old/new GRID COORDINATES; Engine still resolves physical IDs.
        if operation is not None or not callable(mapper):
            raise ValueError("Invalid Door cell mapping request")
        keys = {str(key) for rows in cell_sources.values()
                for key in dict(rows or {})}
        keys.update(str(row.get("cell_key", ""))
                    for row in (getattr(self, "receiving_inner_doors", None) or ())
                    if isinstance(row, dict))
        transitions = {}
        for key in keys:
            try:
                c_text, r_text = key.split(":", 1)
                column, row = int(c_text), int(r_text)
            except (TypeError, ValueError) as exc:
                raise ValueError("Invalid Door cell source key") from exc
            # Do not turn True into column 1 or truncate 1.5 to 1.
            # Engine accepts the raw target coordinates and validates them.
            transitions[key] = mapper(column, row)
        operation = "map_cells"
    result = manufacturing_api.remap_receiving_door_layout_after_delete(
        operation=operation, column_index=column_index, row_index=row_index,
        inner_doors=getattr(self, "receiving_inner_doors", None),
        cell_sources=cell_sources, physical_sources=physical,
        cell_transitions=transitions,
    )
    for name, value in result["cell_sources"].items():
        setattr(self, name, value)
    stores = result["physical_sources"]
    if "surface" in stores:
        surface.clear()
        surface.update(stores["surface"])
    if "workspace" in stores:
        controller.replace_part_features(stores["workspace"])
    if result["identity_changes"] and "workspace_face" in stores:
        controller.replace_part_face_features(stores["workspace_face"])
    if "designer" in stores:
        designer_workspace.replace_part_features(stores["designer"])
    if result["identity_changes"] and "designer_face" in stores:
        designer_workspace.replace_part_face_features(stores["designer_face"])
    if isinstance(getattr(self, "receiving_inner_doors", None), list):
        self.receiving_inner_doors = result["inner_doors"]

def _delete_door_grid_source(self, operation, column_index, row_index=None):
    # The Engine must establish an admissible surviving W/H partition before
    # touching persisted physical ownership or replacing any live Tk controls.
    total_width = manufacturing_api.normalize_operator_source_dimension(self.w_var.get(), field="w")
    total_height = manufacturing_api.normalize_operator_source_dimension(self.h_var.get(), field="h")
    result = manufacturing_api.plan_operator_door_grid_deletion(
        self._door_layout_controller_columns(),
        total_width=total_width, total_height=total_height,
        operation=operation, column_index=column_index, row_index=row_index,
    )
    if result is None:
        return
    model = _door_layout_projection_rows(self, result)
    kwargs = dict(operation=operation, column_index=column_index)
    if row_index is not None:
        kwargs["row_index"] = row_index
    self._remap_door_layout_owned_data(**kwargs)
    _apply_door_layout_projection(self, result, model, rebuild=True)
    _commit_main_door_grid_edit(self)
    self._on_door_layout_value_changed(recompute=False)


def remove_door_layout_column(self, column_index):
    if not self.door_layout_columns:
        return
    column_index = manufacturing_api.validate_operator_door_grid_edit_index(
        column_index, count=len(self.door_layout_columns), axis="column",
    )
    if manufacturing_api.normalize_operator_settings_boolean(self.door_layout_columns[column_index].get("width_auto", False)):
        return
    _delete_door_grid_source(self, "delete_column", column_index)


def add_door_layout_height(self, column_index):
    """Compatibility action: promote current auto height; remainder creates the next segment."""
    column_index = manufacturing_api.validate_operator_door_grid_edit_index(
        column_index, count=len(self.door_layout_columns), axis="column",
    )
    column = self.door_layout_columns[column_index]
    auto_index = next((i for i, value in enumerate(column["height_auto"]) if value), None)
    if auto_index is not None:
        self.commit_door_layout_height(column_index, auto_index)

def remove_door_layout_height(self, column_index, row_index):
    column_index = manufacturing_api.validate_operator_door_grid_edit_index(
        column_index, count=len(self.door_layout_columns), axis="column",
    )
    column = self.door_layout_columns[column_index]
    row_index = manufacturing_api.validate_operator_door_grid_edit_index(
        row_index, count=len(column["height_auto"]), axis="row",
    )
    if manufacturing_api.normalize_operator_settings_boolean(column["height_auto"][row_index]):
        return
    _delete_door_grid_source(self, "delete_row", column_index, row_index)


def _on_door_layout_value_changed(self, *, recompute=True):
    if recompute and self.multi_door_enabled_var.get():
        try:
            self._recompute_door_layout_remainders(rebuild=False)
        except Exception:
            pass
    self.refresh_door_layout_status()
    self._request_phase6_update("geometry")

def _on_total_door_dimension_changed(self):
    if self.multi_door_enabled_var.get() and self.door_layout_columns:
        try:
            self._recompute_door_layout_remainders(rebuild=True)
        except Exception:
            self.refresh_door_layout_status()
