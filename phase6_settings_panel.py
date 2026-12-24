# -*- coding: utf-8 -*-
"""Phase6 schema 驅動設定面板。

本模組只擁有 Tk/UI 顯示狀態；3D settings draft、機械語意與 transaction
仍由外部 owner 透過 callback 提供。
"""
from __future__ import annotations

from dataclasses import dataclass
from weakref import WeakSet
from typing import Iterable, Sequence

from ae_engine import manufacturing_api
from phase6_settings_center import SettingSpec

ADVANCED_SETTING_GROUPS = frozenset({"補償", "門縫", "收縮"})
CORNER_COMPAT_SETTING_GROUPS = frozenset({"Relief", "NOTCH 相容"})
BASELINE_SETTING_GROUPS = frozenset({"固定孔", "封尾固定孔"})
DEFAULT_HIDDEN_KEYS_BY_CONTEXT = {
    "box_body": frozenset({"zl1", "zl2", "zr1", "zr2"}),
    "head": frozenset({"yl1", "yr1", "ytop1", "ybottom1"}),
    "tail": frozenset({"yl1", "yr1", "ytop1", "ybottom1"}),
    "door": frozenset({"door_fold_l", "door_fold_r", "door_fold_t", "door_fold_b"}),
    "base_plate": frozenset({
        "base_plate_shrink_top", "base_plate_shrink_bottom",
        "base_plate_shrink_left", "base_plate_shrink_right",
    }),
    "indicator_box": frozenset({"indicator_box_fold"}),
    "indicator_door": frozenset({"indicator_door_fold"}),
}


@dataclass(frozen=True)
class SettingSpecGroups:
    normal: tuple[SettingSpec, ...]
    advanced: tuple[SettingSpec, ...]
    baseline: tuple[SettingSpec, ...]
    compatibility_hidden: tuple[SettingSpec, ...]




def partition_setting_specs(
    context: str,
    specs: Sequence[SettingSpec] | Iterable[SettingSpec],
    *,
    hidden_keys: set[str] | frozenset[str] = frozenset(),
) -> SettingSpecGroups:
    visible = tuple(spec for spec in specs if spec.key not in hidden_keys)
    compatibility = tuple(spec for spec in visible if spec.group in CORNER_COMPAT_SETTING_GROUPS)
    baseline = tuple(spec for spec in visible if spec.group in BASELINE_SETTING_GROUPS)
    advanced = tuple(spec for spec in visible if spec.group in ADVANCED_SETTING_GROUPS)
    normal = tuple(
        spec for spec in visible
        if spec not in compatibility and spec not in baseline and spec not in advanced
    )
    return SettingSpecGroups(
        normal=normal,
        advanced=advanced,
        baseline=baseline,
        compatibility_hidden=compatibility,
    )


def inspector_setting_groups(
    specs: Sequence[SettingSpec] | Iterable[SettingSpec],
) -> tuple[tuple[str, tuple[SettingSpec, ...]], ...]:
    """Project existing SettingSpec groups in first-seen engineering order."""
    grouped: dict[str, list[SettingSpec]] = {}
    order: list[str] = []
    for spec in tuple(specs):
        name = str(spec.group or "一般")
        if name not in grouped:
            grouped[name] = []
            order.append(name)
        grouped[name].append(spec)
    return tuple((name, tuple(grouped[name])) for name in order)


def baseline_row_text(row) -> str:
    kind = str(row.get("kind") or "特徵")
    layer = str(row.get("layer") or "")
    x = setting_number_text(row.get("x", 0))
    y = setting_number_text(row.get("y", 0))
    d1 = setting_number_text(row.get("d1", 0))
    d2 = setting_number_text(row.get("d2", 0))
    if kind == "圓孔":
        size = f"Ø{d1}"
    elif kind == "方孔":
        size = f"{d1}×{d2}"
    else:
        size = d1 if float(row.get("d1", 0) or 0) else ""
    suffix = f" [{layer}]" if layer else ""
    return f"{kind}  X={x}  Y={y}  {size}{suffix}".strip()

import tkinter as tk
from tkinter import ttk
from typing import Callable, Mapping
from whd_theme import WHD_THEME, WHD_SEMANTIC_COLORS, configure_tk_menu

from phase6_settings_center import (
    GLOBAL_CONTEXT,
    UI_TEXT_SIZE_LABELS,
    normalize_ui_text_size,
    settings_for_context,
    ui_text_size_label,
)




from phase6_settings_panel_primitives import (
    SettingsPanelExtensionResult,
    setting_number_text,
    build_choice_menubutton,
)
from phase6_settings_panel_owned_render import Phase6SettingsPanelOwnedRenderMixin

class Phase6SettingsPanel(Phase6SettingsPanelOwnedRenderMixin):
    """Schema-driven Tk settings UI with callback-only state mutation."""

    def __init__(
        self,
        *,
        values_snapshot: Callable[[], Mapping[str, object]],
        stage_setting_update: Callable[[str, object], object],
        flush_settings: Callable[[], object],
        save_defaults: Callable[[str], object],
        query_baseline_rows: Callable[[str, str, Mapping[str, object]], Iterable[Mapping[str, object]]] | None = None,
        baseline_model_getter: Callable[[], str] | None = None,
        is_unknown_baseline: Callable[[str], bool] | None = None,
        should_show_baseline_data: Callable[[str, Sequence[SettingSpec]], bool] | None = None,
        specs_provider: Callable[[str], Sequence[SettingSpec]] = settings_for_context,
        part_labels: Mapping[str, str] | None = None,
        hidden_keys_by_context: Mapping[str, set[str] | frozenset[str]] | None = None,
        render_context_extensions: Callable[[object, str, int], SettingsPanelExtensionResult] | None = None,
        sync_context_extension: Callable[[object, str], object] | None = None,
        context_extension_projection: Callable[[str], Mapping[str, object]] | None = None,
        receiving_base_plate_commit: Callable[[Mapping[str, object] | None], object] | None = None,
        endcap_fw_value_selected: Callable[[str, object], object] | None = None,
        box_structure_numeric_changed: Callable[[object, str, object], object] | None = None,
        box_back_panel_mode_changed: Callable[[object], object] | None = None,
        box_structure_toggle_advanced: Callable[[object], object] | None = None,
        bottom_wrap_commit: Callable[[str, object, object], object] | None = None,
        corner_pair_changed: Callable[[str, str, object], object] | None = None,
        corner_type_selected: Callable[[str, str], object] | None = None,
        corner_mode_selected: Callable[[str, str], object] | None = None,
        corner_target_changed: Callable[[str, str], object] | None = None,
        tail_lower_v_selected: Callable[[str, object], object] | None = None,
        tail_lower_v_first_bends_selected: Callable[[object, object], object] | None = None,
        tail_v_square_marking_selected: Callable[[], object] | None = None,
        tail_d4_check_requested: Callable[[], object] | None = None,
        baseline_model_changed: Callable[[], object] | None = None,
        ui_text_size_changed: Callable[[str], object] | None = None,
        panel_name_getter: Callable[[], str] | None = None,
        panel_name_changed: Callable[[str], str] | None = None,
    ):
        self._values_snapshot = values_snapshot
        self._stage_setting_update = stage_setting_update
        self._flush_settings = flush_settings
        self._save_defaults = save_defaults
        self._query_baseline_rows = query_baseline_rows
        self._baseline_model_getter = baseline_model_getter or (lambda: "")
        self._is_unknown_baseline = is_unknown_baseline or (lambda _model: False)
        self._should_show_baseline_data = should_show_baseline_data or (lambda _context, specs: bool(specs))
        self._specs_provider = specs_provider
        self._part_labels = dict(part_labels or {})
        self._hidden_keys_by_context = {
            str(key): frozenset(values)
            for key, values in (hidden_keys_by_context or DEFAULT_HIDDEN_KEYS_BY_CONTEXT).items()
        }
        self._render_context_extensions = render_context_extensions
        self._sync_context_extension = sync_context_extension
        self._context_extension_projection = context_extension_projection
        self._receiving_base_plate_commit = receiving_base_plate_commit
        self._endcap_fw_value_selected = endcap_fw_value_selected
        self._box_structure_numeric_changed = box_structure_numeric_changed
        self._box_back_panel_mode_changed = box_back_panel_mode_changed
        self._box_structure_toggle_advanced = box_structure_toggle_advanced
        self._bottom_wrap_commit = bottom_wrap_commit
        self._corner_pair_changed = corner_pair_changed
        self._corner_type_selected = corner_type_selected
        self._corner_mode_selected = corner_mode_selected
        self._corner_target_changed = corner_target_changed
        self._tail_lower_v_selected = tail_lower_v_selected
        self._tail_lower_v_first_bends_selected = tail_lower_v_first_bends_selected
        self._tail_v_square_marking_selected = tail_v_square_marking_selected
        self._tail_d4_check_requested = tail_d4_check_requested
        self._baseline_model_changed = baseline_model_changed
        self._ui_text_size_changed = ui_text_size_changed
        self._panel_name_getter = panel_name_getter or (lambda: "")
        self._panel_name_changed = panel_name_changed

        # 3D 右側由單一「參數鎖定」控制整塊參數面板；解鎖後進階參數
        # 直接跟著顯示，不再需要第二層「顯示進階設定」操作。
        self.advanced_settings_visible = True
        self.page_cache: dict[str, dict[str, object]] = {}
        # #1819: bind scroll callbacks once per live widget, not on every
        # render_context() of an already-cached settings page. Weak refs do
        # not retain destroyed widgets or stale Tk Tcl command registrations.
        self._scroll_bound_widgets = WeakSet()
        self.current_page: str | None = None
        self.settings_context = GLOBAL_CONTEXT
        self.setting_vars: dict[str, tk.Variable] = {}
        self._guard = False
        self._rendering = False

        self.settings_center = None
        self.settings_fields = None
        self.settings_scroll_host = None
        self.settings_scroll_canvas = None
        self.settings_scrollbar = None
        self._settings_scroll_window = None
        self.settings_title_var = None
        self.settings_status_var = None
        self.unfolded_size_var = None
        self.save_settings_button = None
        self.advanced_settings_frame = None
        self.advanced_toggle_button = None
        self.baseline_data_frame = None
        self.baseline_data_toggle_button = None
        self.baseline_setting_cells = {}
        self.left_global_controls = None
        self.left_global_vars: dict[str, tk.Variable] = {}
        self.left_global_cells: dict[str, object] = {}
        self.baseline_model_var = None
        self.baseline_model_combo = None
        self.panel_name_frame = None
        self.panel_name_var = None
        self.panel_name_entry = None
        self.ui_text_size_var = None
        self.ui_text_size_combo = None
        self.save_global_settings_button = None

    def build_left_global_controls(self, parent, *, baseline_models=(), initial_model=""):
        self.left_global_controls = ttk.LabelFrame(parent, text="全域設定", padding=5)
        self.left_global_controls.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(self.left_global_controls, text="基準型號：").grid(row=0, column=0, sticky="w", padx=2, pady=2)
        self.baseline_model_var = tk.StringVar(master=self.left_global_controls, value=str(initial_model or ""))
        self.baseline_model_combo = build_choice_menubutton(
            self.left_global_controls,
            variable=self.baseline_model_var,
            values=tuple(baseline_models or ()),
            width=18,
        )
        self.baseline_model_combo.grid(row=0, column=1, columnspan=2, sticky="ew", padx=2, pady=2)
        self.baseline_model_var.trace_add("write", lambda *_a: self._emit_baseline_model_changed())

        # Vault is a single cabinet. Its label is read from the project,
        # not from Settings defaults and never from a second GUI authority.
        self.panel_name_frame = ttk.Frame(self.left_global_controls)
        ttk.Label(self.panel_name_frame, text="盤名：").pack(side=tk.LEFT)
        self.panel_name_var = tk.StringVar(master=self.left_global_controls)
        self.panel_name_entry = ttk.Entry(
            self.panel_name_frame, textvariable=self.panel_name_var,
            width=17, style="Editable.TEntry",
        )
        self.panel_name_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.panel_name_entry.bind("<Return>", self.commit_panel_name)
        self.panel_name_entry.bind("<Escape>", self.cancel_panel_name)
        self.panel_name_frame.grid(row=0, column=3, sticky="ew", padx=2, pady=2)
        self.refresh_panel_name(force=True)

        values = dict(self._values_snapshot())
        self.left_global_vars = {
            key: tk.StringVar(master=self.left_global_controls, value=setting_number_text(values.get(key, default)))
            for key, default in (("w", 500), ("h", 600), ("d", 200), ("t", 2))
        }
        self.left_global_cells = {}
        labels = (("W", "w"), ("H", "h"), ("D", "d"), ("T", "t"))
        for col, (label, key) in enumerate(labels):
            cell = ttk.Frame(self.left_global_controls)
            self.left_global_cells[key] = cell
            cell.grid(row=1, column=col, sticky="ew", padx=2, pady=2)
            cell.columnconfigure(1, weight=1)
            ttk.Label(cell, text=label).grid(row=0, column=0, sticky="w", padx=(0, 4))
            entry = ttk.Entry(cell, textvariable=self.left_global_vars[key], width=6, justify=tk.CENTER, style="Editable.TEntry")
            entry.grid(row=0, column=1, sticky="ew")
            ttk.Label(cell, text="mm").grid(row=0, column=2, sticky="w", padx=(4, 0))
            entry.bind("<Return>", lambda _e: self._flush_settings())
            entry.bind("<FocusOut>", lambda _e: self._flush_settings())
            self.left_global_vars[key].trace_add(
                "write", lambda *_a, k=key, v=self.left_global_vars[key]: self._on_left_numeric_changed(k, v)
            )
            self.left_global_controls.columnconfigure(col, weight=1)

        # 文字大小屬於最上列「3D 顯示」，變數仍由 settings panel 擁有，
        # 可視 widget 由 Phase6 top bar 建立，避免全域設定出現第三行。
        self.ui_text_size_var = tk.StringVar(
            master=self.left_global_controls,
            value=ui_text_size_label(values.get("ui_text_size", "small")),
        )
        self.left_global_vars["ui_text_size"] = self.ui_text_size_var
        self.ui_text_size_combo = None
        self.ui_text_size_var.trace_add("write", lambda *_a: self._emit_ui_text_size_changed())

        self.save_global_settings_button = ttk.Button(
            self.left_global_controls,
            text="儲存預設值",
            style="Primary.TButton",
            command=lambda: self._save_defaults(GLOBAL_CONTEXT),
        )
        self.save_global_settings_button.grid(row=0, column=4, sticky="ew", padx=2, pady=2)
        self.left_global_controls.columnconfigure(4, weight=0)
        return self.left_global_controls

    def _on_left_numeric_changed(self, key: str, var):
        if self._guard or self._rendering:
            return
        try:
            # W/H/D/T are physical manufacturing inputs. Validate the raw
            # authored text before the draft service can stage any value.
            value = manufacturing_api.normalize_operator_source_dimension(
                var.get(), field=key,
            )
        except (TypeError, ValueError, tk.TclError):
            return
        current = self._values_snapshot().get(key)
        if current is not None:
            try:
                # Compare exact canonical inputs, not a UI-invented mm epsilon
                # that could discard a valid fractional physical edit.
                if manufacturing_api.normalize_operator_source_dimension(
                    current, field=key,
                ) == value:
                    return
            except (TypeError, ValueError):
                pass
        self._stage_setting_update(key, value)

    def refresh_panel_name(self, *, force=False):
        frame, entry, var = self.panel_name_frame, self.panel_name_entry, self.panel_name_var
        if frame is None or var is None or self.baseline_model_var is None:
            return
        if (not manufacturing_api.operator_vault_panel_name_editor_allowed(
                self.baseline_model_var.get()
            ) or self._panel_name_changed is None):
            frame.grid_remove()
            return
        frame.grid()
        if force or entry is None or entry.focus_get() is not entry:
            name = str(self._panel_name_getter() or "")
            if var.get() != name:
                var.set(name)

    def commit_panel_name(self, _event=None):
        if (self.panel_name_var is None or self._panel_name_changed is None
                or not manufacturing_api.operator_vault_panel_name_editor_allowed(
                    self.baseline_model_var.get()
                )):
            return "break"
        try:
            # Validate/commit via public Engine API; UI never holds a name copy.
            self._panel_name_changed(self.panel_name_var.get())
        except (ValueError, RuntimeError) as exc:
            from tkinter import messagebox
            messagebox.showwarning("盤名", str(exc), parent=self.panel_name_frame.winfo_toplevel())
            self.panel_name_entry.focus_set()  # Keep the invalid draft editable.
            return "break"
        self.refresh_panel_name(force=True)
        return "break"

    def cancel_panel_name(self, _event=None):
        self.refresh_panel_name(force=True)
        return "break"

    def _emit_baseline_model_changed(self):
        if self._guard or self._rendering:
            return
        if self._baseline_model_changed is not None:
            self._baseline_model_changed()
        self.refresh_panel_name(force=True)

    def _emit_ui_text_size_changed(self):
        if self._guard or self._rendering or self.ui_text_size_var is None:
            return
        if self._ui_text_size_changed is not None:
            self._ui_text_size_changed(normalize_ui_text_size(self.ui_text_size_var.get()))

    def _refresh_settings_scrollregion(self, _event=None):
        canvas = self.settings_scroll_canvas
        if canvas is None:
            return
        try:
            bbox = canvas.bbox("all")
            canvas.configure(scrollregion=bbox or (0, 0, 1, 1))
            if bbox is not None and canvas.winfo_height() >= max(0, int(bbox[3] - bbox[1])):
                canvas.yview_moveto(0.0)
        except tk.TclError:
            pass

    def _resize_settings_scroll_window(self, event):
        canvas = self.settings_scroll_canvas
        if canvas is None or self._settings_scroll_window is None:
            return
        try:
            canvas.itemconfigure(self._settings_scroll_window, width=max(1, int(event.width)))
        except tk.TclError:
            return
        self._refresh_settings_scrollregion()

    def _scroll_settings_fields(self, event):
        canvas = self.settings_scroll_canvas
        if canvas is None:
            return "break"
        try:
            delta = int(getattr(event, "delta", 0) or 0)
        except (TypeError, ValueError):
            delta = 0
        try:
            number = int(getattr(event, "num", 0) or 0)
        except (TypeError, ValueError):
            number = 0
        if number == 4:
            steps = -1
        elif number == 5:
            steps = 1
        elif delta:
            steps = -1 if delta > 0 else 1
        else:
            return "break"
        try:
            canvas.yview_scroll(steps, "units")
        except tk.TclError:
            pass
        return "break"

    def _scroll_settings_keyboard(self, event):
        """Keyboard reachability for the existing settings scroll owner."""
        canvas = self.settings_scroll_canvas
        if canvas is None:
            return "break"
        key = str(getattr(event, "keysym", "") or "")
        try:
            if key == "Home":
                canvas.yview_moveto(0.0)
            elif key == "End":
                canvas.yview_moveto(1.0)
            elif key in {"Prior", "Page_Up"}:
                canvas.yview_scroll(-1, "pages")
            elif key in {"Next", "Page_Down"}:
                canvas.yview_scroll(1, "pages")
            else:
                return None
        except tk.TclError:
            pass
        return "break"

    def _bind_settings_scroll_tree(self, widget):
        # This walk runs for every panel render even when page_cache returns
        # the SAME Tk widget tree. Tkinter bind(add="+") creates a new Tcl
        # command/CallWrapper every time; repeating it retained thousands of
        # callbacks and bound methods in a real 8-cycle GUI session (#1819).
        # WeakSet preserves first-bind behavior without owning widget life.
        if widget not in self._scroll_bound_widgets:
            try:
                widget.bind("<MouseWheel>", self._scroll_settings_fields, add="+")
                widget.bind("<Button-4>", self._scroll_settings_fields, add="+")
                widget.bind("<Button-5>", self._scroll_settings_fields, add="+")
                widget.bind("<Home>", self._scroll_settings_keyboard, add="+")
                widget.bind("<End>", self._scroll_settings_keyboard, add="+")
                widget.bind("<Prior>", self._scroll_settings_keyboard, add="+")
                widget.bind("<Next>", self._scroll_settings_keyboard, add="+")
            except tk.TclError:
                pass
            else:
                self._scroll_bound_widgets.add(widget)
        for child in tuple(widget.winfo_children()):
            self._bind_settings_scroll_tree(child)

    def build_settings_center(self, parent):
        self.settings_center = ttk.LabelFrame(parent, text="板件設定", padding=6)
        self.settings_center.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(0, 6))
        header = ttk.Frame(self.settings_center)
        header.pack(fill=tk.X, pady=(0, 4))
        self.settings_title_var = tk.StringVar(master=self.settings_center, value="板件設定")
        ttk.Label(
            header,
            textvariable=self.settings_title_var,
            font=("Microsoft JhengHei", 10, "bold"),
        ).pack(side=tk.LEFT)
        self.unfolded_size_var = tk.StringVar(master=self.settings_center, value="展開料：-")
        ttk.Label(
            header,
            textvariable=self.unfolded_size_var,
            font=("Microsoft JhengHei", 10, "bold"),
        ).pack(side=tk.RIGHT)

        # Header/Footer stay fixed. Only the variable settings body owns scroll,
        # so Medium text + unlocked parameters cannot consume the 3D viewport.
        self.settings_scroll_host = ttk.Frame(self.settings_center)
        self.settings_scroll_host.pack(fill=tk.BOTH, expand=True)
        self.settings_scroll_canvas = tk.Canvas(
            self.settings_scroll_host,
            height=220,
            highlightthickness=0,
            borderwidth=0,
        )
        self.settings_scrollbar = ttk.Scrollbar(
            self.settings_scroll_host,
            orient=tk.VERTICAL,
            command=self.settings_scroll_canvas.yview,
        )
        self.settings_scroll_canvas.configure(yscrollcommand=self.settings_scrollbar.set)
        self.settings_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.settings_scroll_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.settings_fields = ttk.Frame(self.settings_scroll_canvas)
        self._settings_scroll_window = self.settings_scroll_canvas.create_window(
            (0, 0),
            window=self.settings_fields,
            anchor="nw",
        )
        self.settings_fields.bind("<Configure>", self._refresh_settings_scrollregion, add="+")
        self.settings_scroll_canvas.bind("<Configure>", self._resize_settings_scroll_window, add="+")
        self._bind_settings_scroll_tree(self.settings_scroll_canvas)
        self._bind_settings_scroll_tree(self.settings_fields)

        footer = ttk.Frame(self.settings_center)
        footer.pack(fill=tk.X, pady=(4, 0))
        self.settings_status_var = tk.StringVar(
            master=self.settings_center,
            value="3D 內暫存；按左側確定才帶回主畫面",
        )
        ttk.Label(footer, textvariable=self.settings_status_var).pack(side=tk.LEFT)
        self.save_settings_button = ttk.Button(
            footer,
            text="儲存此板件為預設值",
            style="Primary.TButton",
            command=self.save_current_settings_as_defaults,
        )
        self.save_settings_button.pack(side=tk.RIGHT)
        return self.settings_center

    def _add_setting_widget(self, parent, spec: SettingSpec, row: int, col: int):
        cell = ttk.Frame(parent)
        cell.grid(row=row, column=col, sticky="ew", padx=3, pady=2)
        ttk.Label(cell, text=spec.label).pack(anchor=tk.W)
        value = self._values_snapshot().get(spec.key, spec.default)
        if spec.kind == "bool":
            # A serialized "false" is not an enabled manufacturing setting.
            # Reuse the Engine source gate even for a display-only checkbox.
            var = tk.BooleanVar(
                master=cell,
                value=manufacturing_api.normalize_operator_settings_boolean(value),
            )
            widget = ttk.Checkbutton(cell, text="啟用", variable=var)
        elif spec.kind == "choice" and spec.key == "ui_text_size":
            var = tk.StringVar(master=cell, value=ui_text_size_label(value))
            widget = build_choice_menubutton(
                cell,
                variable=var,
                values=tuple(UI_TEXT_SIZE_LABELS.values()),
                command=lambda k=spec.key, v=var, sp=spec: self._on_setting_var_changed(k, v, sp),
                width=6,
            )
        else:
            var = tk.StringVar(master=cell, value=setting_number_text(value))
            widget = ttk.Entry(cell, textvariable=var, width=9, justify=tk.CENTER, style="Editable.TEntry")
            widget.bind("<Return>", lambda _e: self._flush_settings())
            widget.bind("<FocusOut>", lambda _e: self._flush_settings())
        widget.pack(fill=tk.X)
        self.setting_vars[spec.key] = var
        if not (spec.kind == "choice" and spec.key == "ui_text_size"):
            var.trace_add("write", lambda *_args, k=spec.key, v=var, sp=spec: self._on_setting_var_changed(k, v, sp))
        return cell

    def _add_inspector_property_row(self, parent, spec: SettingSpec, row: int):
        """Build one aligned label/value/unit row without changing edit ownership."""
        row_frame = ttk.Frame(parent)
        row_frame.grid(row=row, column=0, sticky="ew", padx=2, pady=1)
        row_frame.columnconfigure(1, weight=1)
        ttk.Label(row_frame, text=spec.label, anchor="w", width=16).grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        value = self._values_snapshot().get(spec.key, spec.default)
        if spec.kind == "bool":
            var = tk.BooleanVar(
                master=row_frame,
                value=manufacturing_api.normalize_operator_settings_boolean(value),
            )
            widget = ttk.Checkbutton(row_frame, text="啟用", variable=var)
            unit_text = ""
        elif spec.kind == "choice" and spec.key == "ui_text_size":
            var = tk.StringVar(master=row_frame, value=ui_text_size_label(value))
            widget = build_choice_menubutton(
                row_frame,
                variable=var,
                values=tuple(UI_TEXT_SIZE_LABELS.values()),
                command=lambda k=spec.key, v=var, sp=spec: self._on_setting_var_changed(k, v, sp),
                width=6,
            )
            unit_text = ""
        else:
            var = tk.StringVar(master=row_frame, value=setting_number_text(value))
            widget = ttk.Entry(row_frame, textvariable=var, width=9, justify=tk.CENTER, style="Editable.TEntry")
            widget.bind("<Return>", lambda _e: self._flush_settings())
            widget.bind("<FocusOut>", lambda _e: self._flush_settings())
            unit_text = "mm"
        widget.grid(row=0, column=1, sticky="ew")
        ttk.Label(row_frame, text=unit_text, width=4, anchor="w").grid(
            row=0, column=2, sticky="w", padx=(6, 0)
        )
        self.setting_vars[spec.key] = var
        if not (spec.kind == "choice" and spec.key == "ui_text_size"):
            var.trace_add(
                "write",
                lambda *_args, k=spec.key, v=var, sp=spec: self._on_setting_var_changed(k, v, sp),
            )
        return row_frame

    def _on_setting_var_changed(self, key: str, var, spec: SettingSpec):
        if self._guard or self._rendering:
            return
        try:
            raw = var.get()
        except (TypeError, ValueError, tk.TclError):
            return
        if spec.kind == "bool":
            try:
                value = manufacturing_api.normalize_operator_settings_boolean(raw)
            except (TypeError, ValueError):
                return
        elif spec.kind == "choice":
            value = normalize_ui_text_size(raw) if spec.key == "ui_text_size" else str(raw)
        else:
            try:
                if key in {"w", "h", "d", "t", "fw"}:
                    value = manufacturing_api.normalize_operator_source_dimension(
                        raw, field=key,
                    )
                else:
                    saved = dict(self._values_snapshot())
                    # A newly exposed inspector spec may be absent from an
                    # older project; keep its existing declared default.
                    saved.setdefault(key, spec.default)
                    accepted = manufacturing_api.normalize_operator_settings_updates(
                        saved, {key: raw},
                    )
                    if key not in accepted:
                        return
                    value = accepted[key]
            except (TypeError, ValueError, tk.TclError):
                return
        self._stage_setting_update(key, value)

    def _build_page(self, context: str):
        if self.settings_fields is None:
            raise RuntimeError("settings center 尚未建立")
        page_frame = ttk.Frame(self.settings_fields)
        old_vars = self.setting_vars
        self.setting_vars = {}
        try:
            groups = partition_setting_specs(
                context,
                self._specs_provider(context),
                hidden_keys=self._hidden_keys_by_context.get(context, frozenset()),
            )
            normal_groups = inspector_setting_groups(groups.normal)
            next_row = 0
            for group_name, group_specs in normal_groups:
                section = ttk.Frame(page_frame)
                section.grid(
                    row=next_row, column=0, columnspan=5, sticky="ew", padx=3, pady=(4, 2)
                )
                section.columnconfigure(0, weight=1)
                ttk.Label(
                    section, text=group_name, font=("Microsoft JhengHei", 9, "bold")
                ).grid(row=0, column=0, sticky="w")
                ttk.Separator(section, orient=tk.HORIZONTAL).grid(
                    row=1, column=0, sticky="ew", pady=(2, 3)
                )
                body = ttk.Frame(section)
                body.grid(row=2, column=0, sticky="ew")
                body.columnconfigure(0, weight=1)
                for index, spec in enumerate(group_specs):
                    self._add_inspector_property_row(body, spec, index)
                next_row += 1
            for col in range(5):
                page_frame.columnconfigure(col, weight=1)
            extension_state = None
            result = self.render_context_extensions(page_frame, context, next_row)
            if result is not None:
                if not isinstance(result, SettingsPanelExtensionResult):
                    raise TypeError("settings context extension 必須回傳 SettingsPanelExtensionResult")
                next_row = int(result.next_row)
                extension_state = result.state

            baseline_data_toggle = None
            baseline_data_frame = None
            baseline_rows_host = None
            baseline_setting_cells = {}
            if self._should_show_baseline_data(context, groups.baseline):
                baseline_data_toggle = ttk.Button(
                    page_frame,
                    text="▶ 基準檔開孔資料",
                    style="Secondary.TButton",
                    command=self.toggle_baseline_data,
                )
                baseline_data_toggle.grid(row=next_row, column=0, columnspan=5, sticky="w", padx=3, pady=(7, 2))
                baseline_data_frame = ttk.LabelFrame(page_frame, text="基準檔開孔資料（數值）", padding=4)
                baseline_data_frame.grid(row=next_row + 1, column=0, columnspan=5, sticky="ew", padx=3, pady=(0, 2))
                for index, spec in enumerate(groups.baseline):
                    cell = self._add_setting_widget(baseline_data_frame, spec, index // 4, index % 4)
                    baseline_setting_cells[spec.key] = cell
                for col in range(4):
                    baseline_data_frame.columnconfigure(col, weight=1)
                baseline_rows_host = ttk.Frame(baseline_data_frame)
                baseline_rows_host.grid(
                    row=((len(groups.baseline) + 3) // 4) + 1,
                    column=0,
                    columnspan=4,
                    sticky="ew",
                    padx=3,
                    pady=(3, 0),
                )
                baseline_data_frame.grid_remove()
                next_row += 2

            advanced_frame = ttk.LabelFrame(page_frame, text="進階參數", padding=4)
            advanced_toggle = None
            if groups.advanced:
                advanced_frame.grid(row=next_row + 1, column=0, columnspan=5, sticky="ew", padx=3, pady=(8, 2))
                ttk.Label(
                    advanced_frame,
                    text="實際值依欄位定義套用；RELIEF 係數為 × 板厚 T。",
                ).grid(row=0, column=0, columnspan=4, sticky="w", padx=3, pady=(0, 3))
                for index, spec in enumerate(groups.advanced):
                    self._add_setting_widget(advanced_frame, spec, 1 + index // 4, index % 4)
                for col in range(4):
                    advanced_frame.columnconfigure(col, weight=1)
            return {
                "frame": page_frame,
                "setting_vars": dict(self.setting_vars),
                "advanced_frame": advanced_frame,
                "advanced_toggle": advanced_toggle,
                "baseline_data_frame": baseline_data_frame,
                "baseline_data_toggle": baseline_data_toggle,
                "baseline_rows_host": baseline_rows_host,
                "baseline_data_visible": False,
                "baseline_setting_cells": baseline_setting_cells,
                "extension_state": extension_state,
            }
        finally:
            self.setting_vars = old_vars


    def invalidate_context(self, context: str):
        page = self.page_cache.pop(str(context), None)
        if page is not None:
            try:
                page["frame"].destroy()
            except Exception:
                pass
        if self.current_page == str(context):
            self.current_page = None

    def render_context(self, context: str):
        context = str(context or GLOBAL_CONTEXT)
        self.settings_context = context
        title = "全域設定" if context == GLOBAL_CONTEXT else f"{self._part_labels.get(context, context)}設定"
        if self.settings_title_var is not None:
            self.settings_title_var.set(title)
        self._rendering = True
        try:
            current = self.current_page
            if current is not None and current in self.page_cache:
                self.page_cache[current]["frame"].pack_forget()
            page = self.page_cache.get(context)
            if page is None:
                page = self._build_page(context)
                self.page_cache[context] = page
            page["frame"].pack(fill=tk.X)
            self._bind_settings_scroll_tree(page["frame"])
            self._refresh_settings_scrollregion()
            if self.settings_scroll_canvas is not None:
                try:
                    self.settings_scroll_canvas.yview_moveto(0.0)
                except tk.TclError:
                    pass
            self.current_page = context
            self.setting_vars = page["setting_vars"]
            self.advanced_settings_frame = page["advanced_frame"]
            self.advanced_toggle_button = page["advanced_toggle"]
            self.baseline_data_frame = page.get("baseline_data_frame")
            self.baseline_data_toggle_button = page.get("baseline_data_toggle")
            self.baseline_setting_cells = page.get("baseline_setting_cells", {})
            if self._sync_context_extension is not None:
                self._sync_context_extension(page.get("extension_state"), context)
            self.sync_values()
            if self.save_settings_button is not None:
                self.save_settings_button.configure(
                    text="儲存全域預設值" if context == GLOBAL_CONTEXT else "儲存此板件為預設值"
                )
            return page
        finally:
            self._rendering = False

    def sync_values(self, values: Mapping[str, object] | None = None):
        snapshot = dict(values if values is not None else self._values_snapshot())
        # Validate every visible physical boolean before writing ANY widget.
        # Without a preflight, a bad STOCK source could leave earlier fields
        # updated while the manufacturing toggle is falsely shown as enabled.
        boolean_keys = {
            key
            for page in self.page_cache.values()
            for key, var in page.get("setting_vars", {}).items()
            if isinstance(var, tk.BooleanVar)
        }
        boolean_keys.update(
            key for key, var in self.left_global_vars.items()
            if isinstance(var, tk.BooleanVar)
        )
        boolean_values = {
            key: manufacturing_api.normalize_operator_settings_boolean(snapshot[key])
            for key in boolean_keys if key in snapshot
        }
        self._guard = True
        try:
            for page in self.page_cache.values():
                for key, var in page.get("setting_vars", {}).items():
                    if key not in snapshot:
                        continue
                    value = snapshot[key]
                    if key == "ui_text_size":
                        text = ui_text_size_label(value)
                        if var.get() != text:
                            var.set(text)
                    elif isinstance(var, tk.BooleanVar):
                        validated = boolean_values[key]
                        if var.get() != validated:
                            var.set(validated)
                    else:
                        text = setting_number_text(value)
                        if var.get() != text:
                            var.set(text)
            for key, var in self.left_global_vars.items():
                if key not in snapshot:
                    continue
                value = snapshot[key]
                if key == "ui_text_size":
                    text = ui_text_size_label(value)
                    if var.get() != text:
                        var.set(text)
                elif isinstance(var, tk.BooleanVar):
                    validated = boolean_values[key]
                    if var.get() != validated:
                        var.set(validated)
                else:
                    text = setting_number_text(value)
                    if var.get() != text:
                        var.set(text)
        finally:
            self._guard = False
        self.refresh_panel_name()

    def toggle_advanced(self):
        # 相容舊 caller；新版 UI 由外層參數鎖統一控制，進階區固定隨面板顯示。
        self.advanced_settings_visible = True
        return self.page_cache.get(self.settings_context)

    def _fill_baseline_data_rows(self, page, context: str):
        host = page.get("baseline_rows_host")
        if host is None:
            return
        for child in host.winfo_children():
            child.destroy()
        if self.baseline_model_var is not None:
            model = str(self.baseline_model_var.get() or "").strip()
        else:
            model = str(self._baseline_model_getter() or "").strip()
        rows = []
        if self._query_baseline_rows is not None and not self._is_unknown_baseline(model):
            try:
                rows = list(self._query_baseline_rows(context, model, dict(self._values_snapshot())) or ())
            except Exception as exc:
                ttk.Label(host, text=f"讀取基準檔資料失敗：{exc}").pack(anchor=tk.W)
                return
        if not rows:
            ttk.Label(host, text="此板件沒有額外基準檔開孔資料").pack(anchor=tk.W)
            return
        for row in rows:
            ttk.Label(host, text=baseline_row_text(row)).pack(anchor=tk.W, pady=1)

    def refresh_baseline_data(self):
        page = self.page_cache.get(self.settings_context)
        if page and page.get("baseline_data_visible", False):
            self._fill_baseline_data_rows(page, self.settings_context)

    def toggle_baseline_data(self):
        page = self.page_cache.get(self.settings_context)
        if not page:
            return
        frame = page.get("baseline_data_frame")
        button = page.get("baseline_data_toggle")
        if frame is None or button is None:
            return
        if page.get("baseline_data_visible", False):
            frame.grid_remove()
            page["baseline_data_visible"] = False
            button.configure(text="▶ 基準檔開孔資料")
        else:
            self._fill_baseline_data_rows(page, self.settings_context)
            frame.grid()
            page["baseline_data_visible"] = True
            button.configure(text="▼ 基準檔開孔資料")
        self.baseline_data_frame = frame
        self.baseline_data_toggle_button = button
        self._refresh_settings_scrollregion()

    def save_current_settings_as_defaults(self):
        self._flush_settings()
        try:
            result = self._save_defaults(self.settings_context)
        except Exception as exc:
            if self.settings_status_var is not None:
                self.settings_status_var.set(f"儲存失敗：{exc}")
            return False
        if self.settings_status_var is not None:
            self.settings_status_var.set("已儲存到 config.ini" if result is not False else "儲存失敗")
        return result is not False
