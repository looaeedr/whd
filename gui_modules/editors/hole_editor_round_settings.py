"""Presentation-only helpers for the hole editor.

This module owns transient Tk view/modal wiring only. Transaction state remains
owned by :mod:`phase6_hole_editor_session`; geometry/manufacturing authorities
remain in their existing AE modules.
"""

from __future__ import annotations

import logging
from math import isfinite
import tkinter as tk
from tkinter import messagebox, ttk

from ae_engine import manufacturing_api
from ae_engine.sheetmetal_features import CircleFeature, RectFeature
from phase6_hole_editor_session import HoleEditorAction
from phase6_hole_editor_canvas_view import Phase6HoleEditorCanvasView

def _round_pattern_error_text(error: ValueError, driver: str) -> str:
    """Keep the Engine reason in logs, not the operator-facing modal."""
    logging.getLogger(__name__).warning("Round-hole preview rejected: %s", error, exc_info=True)
    detail = str(error)
    if detail.startswith("round-hole pitch must be"):
        if driver == "center":
            return "孔心距必須為正有限數值，請重新輸入大於 0 的孔心距。"
        if driver == "gap":
            return "孔間距必須為有限數值且不得小於 0，請重新輸入孔間距。"
    if detail == "間距不可小於 0":
        return "孔間距不得小於 0，請重新輸入合法孔間距。"
    if detail in ("選取的圓孔索引無效", "選取的板件特徵不是圓孔", "鄰近圓孔索引無效"):
        return "圓孔來源或鄰孔選取無效，請重新選取原圓孔後再預覽。"
    if detail == "目前設定無法在合法板面內產生圓孔排列":
        return "目前設定無法在合法板面內排列圓孔，請調整方向、孔心距或孔間距。"
    return "圓孔排列設定未通過驗證，請核對原孔、方向、孔心距、孔間距及對齊設定後重試。"


class HoleEditorRoundSettingsLauncher:
    """Launch round-hole settings against the current live editor context."""

    def __init__(
        self, *, editor, theme, hole_session, context_provider,
        round_window, position_authority, refresh_created,
        refresh_reference_fields, redraw, sync_all,
        open_round_hole_settings,
    ):
        self.editor = editor
        self.theme = theme
        self.hole_session = hole_session
        self.context_provider = context_provider
        self.round_window = round_window
        self.position_authority = position_authority
        self.refresh_created = refresh_created
        self.refresh_reference_fields = refresh_reference_fields
        self.redraw = redraw
        self.sync_all = sync_all
        self.open_round_hole_settings = open_round_hole_settings

    def open(self):
        context = self.context_provider()
        return self.open_round_hole_settings(
            editor=self.editor,
            theme=self.theme,
            hole_session=self.hole_session,
            feature_list=context["feature_list"],
            surface=context["surface"],
            width=context["width"],
            height=context["height"],
            round_window=self.round_window,
            position_authority=self.position_authority,
            refresh_created=self.refresh_created,
            refresh_reference_fields=self.refresh_reference_fields,
            redraw=self.redraw,
            sync_all=self.sync_all,
        )

def open_round_hole_settings(
    *, editor, theme, hole_session, feature_list, surface, width, height,
    round_window, position_authority, refresh_created, refresh_reference_fields,
    redraw, sync_all,
):
    """Open the round-hole fill/refill modal without owning committed state."""
    idx = hole_session.selected_index
    if not (0 <= idx < len(feature_list)) or not isinstance(feature_list[idx], CircleFeature):
        return
    if round_window[0] is not None and round_window[0].winfo_exists():
        round_window[0].lift()
        return

    hole_session.execute(HoleEditorAction.commit_active(keep_selected=True))
    controller = _RoundHoleSettingsDialog(
        editor=editor,
        theme=theme,
        hole_session=hole_session,
        feature_list=feature_list,
        surface=surface,
        width=width,
        height=height,
        round_window=round_window,
        position_authority=position_authority,
        refresh_created=refresh_created,
        refresh_reference_fields=refresh_reference_fields,
        redraw=redraw,
        sync_all=sync_all,
        selected_index=idx,
    )
    controller.open()


class _RoundHoleSettingsDialog:
    def __init__(
        self, *, editor, theme, hole_session, feature_list, surface, width, height,
        round_window, position_authority, refresh_created, refresh_reference_fields,
        redraw, sync_all, selected_index,
    ):
        self.editor = editor
        self.theme = theme
        self.hole_session = hole_session
        self.feature_list = feature_list
        self.surface = surface
        self.width = width
        self.height = height
        self.round_window = round_window
        self.position_authority = position_authority
        self.refresh_created = refresh_created
        self.refresh_reference_fields = refresh_reference_fields
        self.redraw = redraw
        self.sync_all = sync_all
        self.idx = selected_index
        self.seed_snapshot = list(feature_list)
        self.selected_feature = self.seed_snapshot[selected_index]
        self.dialog = None
        self.neighbor_index = None
        self.direction_map = {
            "向左": "left", "向右": "right", "向上": "up", "向下": "down",
            "左右兩側": "both_horizontal", "上下兩側": "both_vertical",
        }

    def open(self):
        # Validate the physical source before creating/grabbing any Tk window.
        initial_pitch = manufacturing_api.operator_round_hole_default_center_distance(
            self.selected_feature.diameter,
        )
        self.dialog = tk.Toplevel(self.editor)
        self.round_window[0] = self.dialog
        self.dialog.title("圓孔排列設定")
        self.dialog.configure(bg=self.theme["bg"])
        self.dialog.transient(self.editor)
        self.dialog.grab_set()
        self.dialog.resizable(False, False)
        self.round_direction = tk.StringVar(value="向右")
        self.round_driver = tk.StringVar(value="center")
        self.round_center = tk.StringVar(value=f"{initial_pitch:.2f}")
        self.round_gap = tk.StringVar()
        self.round_alignment = tk.StringVar(value="center")
        self.sync_guard = False
        self._sync_from_center()
        self._find_neighbor()
        self._build_body()
        self._bind_close_contract()

    def _find_neighbor(self):
        self.neighbor_index = manufacturing_api.nearest_operator_round_hole_neighbor_index(
            self.seed_snapshot, self.idx, width=self.width, height=self.height,
        )

    def _build_body(self):
        outer = tk.Frame(self.dialog, bg=self.theme["bg"])
        outer.pack(fill=tk.BOTH, expand=True, padx=14, pady=12)
        tk.Label(
            outer, text=f"目前圓孔：Ø{self.selected_feature.diameter:g}",
            bg=self.theme["bg"], fg="#ffd60a",
            font=("Microsoft JhengHei", 13, "bold"),
        ).pack(anchor=tk.W, pady=(0, 8))
        self._build_direction_controls(outer)
        self._build_spacing_controls(outer)
        self._build_alignment_controls(outer)
        self.status_var = tk.StringVar(value="設定後可先預覽，再按確定。")
        tk.Label(
            outer, textvariable=self.status_var, bg=self.theme["bg"], fg="#64d2ff",
            font=("Microsoft JhengHei", 10),
        ).pack(fill=tk.X, pady=(4, 2))
        self._build_action_controls(outer)
        self._build_footer(outer)

    def _build_direction_controls(self, outer):
        frame = tk.LabelFrame(
            outer, text=" 填滿方向 ", bg=self.theme["panel"], fg=self.theme["text"],
            font=("Microsoft JhengHei", 11, "bold"),
        )
        frame.pack(fill=tk.X, pady=4)
        labels = ("向左", "向右", "向上", "向下", "左右兩側", "上下兩側")
        for col, label in enumerate(labels):
            tk.Radiobutton(
                frame, text=label, variable=self.round_direction, value=label,
                bg=self.theme["panel"], fg=self.theme["text"],
                selectcolor=self.theme["input_bg"], activebackground=self.theme["panel"],
                font=("Microsoft JhengHei", 10, "bold"),
            ).grid(row=col // 3, column=col % 3, sticky="w", padx=8, pady=4)

    def _build_spacing_controls(self, outer):
        spacing = tk.LabelFrame(
            outer, text=" 排列距離（兩欄同步） ", bg=self.theme["panel"], fg=self.theme["text"],
            font=("Microsoft JhengHei", 11, "bold"),
        )
        spacing.pack(fill=tk.X, pady=6)
        tk.Radiobutton(
            spacing, text="孔心距為主", variable=self.round_driver, value="center",
            bg=self.theme["panel"], fg=self.theme["text"], selectcolor=self.theme["input_bg"],
            activebackground=self.theme["panel"], font=("Microsoft JhengHei", 10, "bold"),
            command=self._sync_from_center,
        ).grid(row=0, column=0, sticky="w", padx=8, pady=4)
        center_entry = tk.Entry(
            spacing, textvariable=self.round_center, font=("Consolas", 13, "bold"),
            width=10, justify=tk.RIGHT,
        )
        center_entry.grid(row=0, column=1, padx=6, pady=4)
        tk.Label(spacing, text="mm", bg=self.theme["panel"], fg=self.theme["muted"]).grid(row=0, column=2, sticky="w")
        tk.Radiobutton(
            spacing, text="間距為主", variable=self.round_driver, value="gap",
            bg=self.theme["panel"], fg=self.theme["text"], selectcolor=self.theme["input_bg"],
            activebackground=self.theme["panel"], font=("Microsoft JhengHei", 10, "bold"),
            command=self._sync_from_gap,
        ).grid(row=1, column=0, sticky="w", padx=8, pady=4)
        gap_entry = tk.Entry(
            spacing, textvariable=self.round_gap, font=("Consolas", 13, "bold"),
            width=10, justify=tk.RIGHT,
        )
        gap_entry.grid(row=1, column=1, padx=6, pady=4)
        tk.Label(spacing, text="mm", bg=self.theme["panel"], fg=self.theme["muted"]).grid(row=1, column=2, sticky="w")
        center_entry.bind("<KeyRelease>", self._sync_from_center)
        center_entry.bind("<FocusIn>", lambda _e: self.round_driver.set("center"))
        gap_entry.bind("<KeyRelease>", self._sync_from_gap)
        gap_entry.bind("<FocusIn>", lambda _e: self.round_driver.set("gap"))

    def _build_alignment_controls(self, outer):
        frame = tk.LabelFrame(
            outer, text=" 鄰近圓孔對齊 ", bg=self.theme["panel"], fg=self.theme["text"],
            font=("Microsoft JhengHei", 11, "bold"),
        )
        if self.neighbor_index is None:
            return
        frame.pack(fill=tk.X, pady=6)
        for label, value in (("孔心齊", "center"), ("管頂齊", "top"), ("管底齊", "bottom")):
            tk.Radiobutton(
                frame, text=label, variable=self.round_alignment, value=value,
                bg=self.theme["panel"], fg=self.theme["text"], selectcolor=self.theme["input_bg"],
                activebackground=self.theme["panel"], font=("Microsoft JhengHei", 10, "bold"),
            ).pack(side=tk.LEFT, padx=10, pady=6)

    def _build_action_controls(self, outer):
        row = tk.Frame(outer, bg=self.theme["bg"])
        row.pack(fill=tk.X, pady=(7, 4))
        tk.Button(
            row, text="填滿", command=lambda: self._apply_pattern(False), bg="#0a84ff", fg="white", bd=0,
            font=("Microsoft JhengHei", 11, "bold"), padx=18, pady=6,
        ).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(
            row, text="重新填滿", command=lambda: self._apply_pattern(True), bg="#bf5af2", fg="white", bd=0,
            font=("Microsoft JhengHei", 11, "bold"), padx=18, pady=6,
        ).pack(side=tk.LEFT, padx=6)

    def _build_footer(self, outer):
        footer = tk.Frame(outer, bg=self.theme["bg"])
        footer.pack(fill=tk.X, pady=(8, 0))
        tk.Button(
            footer, text="確定", command=self._confirm, bg="#30d158", fg="white", bd=0,
            font=("Microsoft JhengHei", 12, "bold"), padx=28, pady=7,
        ).pack(side=tk.RIGHT, padx=(6, 0))
        tk.Button(
            footer, text="取消", command=self._cancel, bg="#ff453a", fg="white", bd=0,
            font=("Microsoft JhengHei", 12, "bold"), padx=28, pady=7,
        ).pack(side=tk.RIGHT, padx=6)

    def _sync_from_center(self, _event=None):
        if self.sync_guard:
            return
        try:
            value = float(self.round_center.get())
        except (TypeError, ValueError, OverflowError):
            return
        if not isfinite(value) or value <= 0:
            return
        self.round_driver.set("center")
        self.sync_guard = True
        try:
            gap = manufacturing_api.operator_round_hole_gap_from_center_distance(
                value, self.selected_feature.diameter, self.selected_feature.diameter,
            )
            self.round_gap.set(f"{gap:.2f}")
        finally:
            self.sync_guard = False

    def _sync_from_gap(self, _event=None):
        if self.sync_guard:
            return
        try:
            value = float(self.round_gap.get())
        except (TypeError, ValueError, OverflowError):
            return
        if not isfinite(value) or value < 0:
            return
        self.round_driver.set("gap")
        self.sync_guard = True
        try:
            center = manufacturing_api.operator_round_hole_center_distance_from_gap(
                value, self.selected_feature.diameter, self.selected_feature.diameter,
            )
            self.round_center.set(f"{center:.2f}")
        finally:
            self.sync_guard = False

    def _driver_value(self):
        """Forward the exact operator source; Engine alone decides valid pitch."""
        return (
            self.round_center.get()
            if self.round_driver.get() == "center"
            else self.round_gap.get()
        )

    def _apply_pattern(self, refill=False):
        try:
            value = self._driver_value()
            direction = self.direction_map[self.round_direction.get()]
            plan = manufacturing_api.plan_operator_round_hole_preview(
                self.seed_snapshot, self.idx, self.surface,
                width=self.width, height=self.height,
                direction=direction, driver=self.round_driver.get(),
                value=value, alignment=self.round_alignment.get(),
                neighbor_index=self.neighbor_index, refill=refill,
            )
        except ValueError as exc:
            messagebox.showerror("圓孔排列", _round_pattern_error_text(exc, self.round_driver.get()), parent=self.dialog)
            return
        self.hole_session.execute(HoleEditorAction.preview_all(
            plan.features, selected_index=plan.selected_index,
        ))
        self._refresh_all()
        self.status_var.set(
            f"預覽：{plan.generated_count} 孔；{'重新填滿' if refill else '填滿'}。"
        )

    def _refresh_all(self):
        self.refresh_created()
        self.refresh_reference_fields()
        self.redraw()
        self.sync_all()

    def _close(self):
        if self.round_window[0] is self.dialog:
            self.round_window[0] = None
        try:
            self.dialog.grab_release()
        except tk.TclError:
            pass
        self.dialog.destroy()

    def _cancel(self):
        self.hole_session.execute(HoleEditorAction.cancel_active())
        self._refresh_all()
        self._close()

    def _confirm(self):
        self.hole_session.execute(HoleEditorAction.commit_active(keep_selected=True))
        self.position_authority[0] = "round"
        self._refresh_all()
        self._close()

    def _bind_close_contract(self):
        self.dialog.protocol("WM_DELETE_WINDOW", self._cancel)
        self.dialog.bind("<Escape>", lambda _e: (self._cancel(), "break")[1])
        self.dialog.update_idletasks()
        width = min(560, max(480, self.dialog.winfo_reqwidth()))
        height = min(650, max(430, self.dialog.winfo_reqheight()))
        x = max(0, self.editor.winfo_rootx() + 60)
        y = max(0, self.editor.winfo_rooty() + 60)
        self.dialog.geometry(f"{width}x{height}+{x}+{y}")
