"""Six standard hole defaults inside the existing Main parameter workspace."""
from copy import deepcopy
from math import isfinite
import tkinter as tk
from tkinter import ttk

from ae_engine import manufacturing_api as api


_FIELDS = (
    ("fixed_pitch", "固定孔最大中心距"),
    ("seal_offset", "封印孔距角"),
    ("anchor_break", "壁虎距邊分界"),
    ("anchor_near", "壁虎第一級距邊"),
    ("anchor_far", "壁虎第二級距邊"),
    ("anchor_extra", "壁虎增孔門檻"),
)
_ANCHOR_FACES = (
    ("rear", "後壁", "box_body", "rear"),
    ("left", "左側", "box_body", "left"),
    ("right", "右側", "box_body", "right"),
    ("head", "封頭外面", "head", "outer"),
    ("tail", "封尾外面", "tail", "outer"),
    ("lid", "蓋板外面", "lid", "outer"),
)


class WirePullHoleDefaultsControls:
    """UI-only draft controls reusing the Main session and existing API."""

    def __init__(self, source_controls):
        self.source = source_controls
        self.controller = source_controls.controller
        self.designer = source_controls.designer
        self._source_snapshot = None
        self._pending = None
        self.entries = {}
        self.frame = ttk.LabelFrame(source_controls.frame, text="標準原板孔位距離預設（mm）", padding=(4, 3))
        self.frame.pack(fill="x", anchor="w", pady=(4, 2))
        self.fields = {}
        for index, (key, label) in enumerate(_FIELDS):
            row, column = divmod(index, 3)
            cell = ttk.Frame(self.frame)
            cell.grid(row=row, column=column, sticky="ew", padx=(0, 4))
            ttk.Label(cell, text=label).pack(anchor="w")
            value = tk.StringVar(self.frame)
            self.fields[key] = value
            entry = ttk.Entry(cell, textvariable=value, width=9)
            entry.pack(anchor="w")
            self.entries[key] = entry
            self.frame.columnconfigure(column, weight=1)
        self.anchor_face_vars = {key: tk.BooleanVar(self.frame) for key, _label, _owner, _face in _ANCHOR_FACES}
        face_row = ttk.Frame(self.frame)
        face_row.grid(row=2, column=0, columnspan=3, sticky="w", pady=(2, 1))
        ttk.Label(face_row, text="自動壁虎孔選面").pack(side="left", padx=(0, 4))
        self.anchor_face_controls = {}
        for key, label, _owner, _face in _ANCHOR_FACES:
            control = ttk.Checkbutton(face_row, text=label, variable=self.anchor_face_vars[key])
            control.pack(side="left", padx=(0, 3))
            self.anchor_face_controls[key] = control
        self.mode_text = tk.StringVar(self.frame, value="請先在主畫面開啟已存的標準拉線箱原板專案。")
        ttk.Label(self.frame, textvariable=self.mode_text, wraplength=580).grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(2, 1),
        )
        actions = ttk.Frame(self.frame)
        actions.grid(row=4, column=0, columnspan=3, sticky="w")
        self.preview_button = ttk.Button(actions, text="預覽距離設定", command=self.preview)
        self.confirm_button = ttk.Button(actions, text="確認設定", command=self.confirm, state="disabled")
        self.cancel_button = ttk.Button(actions, text="取消變更", command=self.cancel, state="disabled")
        self.reset_button = ttk.Button(actions, text="恢復出廠預設", command=self.reset_factory_defaults)
        for button in (self.preview_button, self.confirm_button, self.cancel_button, self.reset_button):
            button.pack(side="left", padx=(0, 3))
        self.status = tk.StringVar(self.frame, value="設定會先經 Engine 重算，確認後沿用主畫面的儲存與重開。")
        ttk.Label(self.frame, textvariable=self.status, wraplength=580).grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(2, 0),
        )
        self.restore(None, None)

    @staticmethod
    def _values(proposal):
        defaults = proposal.options.defaults
        return {key: getattr(defaults, key) for key, _label in _FIELDS}

    @staticmethod
    def _defaults_from_controls(fields):
        values = {}
        for key, _label in _FIELDS:
            raw = fields[key].get().strip()
            value = float(raw)
            if not isfinite(value) or value <= 0:
                raise ValueError("WIRE_PULL_HOLE_DEFAULTS_INVALID")
            values[key] = value
        return values

    def _render_committed(self):
        import fold_designer_bridge as bridge
        bridge._phase6_render_committed_view(self.designer)

    def _show_mode(self, proposal):
        if proposal.options.fixed_layout == "span_tiers_600_1300_1900":
            self.mode_text.set(
                "目前固定孔模式為 600／1300／1900 mm 級距。固定孔最大中心距只保存在設定中，"
                "此模式不以該值重算固定孔。"
            )
        else:
            self.mode_text.set("目前固定孔模式依固定孔最大中心距參數重算。")

    def restore(self, proposal, snapshot):
        self._pending = None
        self.designer._phase6_preview_source_result = None
        self._source_snapshot = deepcopy(snapshot) if snapshot is not None else None
        self.confirm_button.configure(state="disabled")
        self.cancel_button.configure(state="disabled")
        supported = (proposal is not None and snapshot is not None
                     and api.supports_wire_pull_hole_defaults_source(snapshot))
        for widget in (*self.entries.values(), *self.anchor_face_controls.values(),
                       self.preview_button, self.reset_button):
            widget.configure(state="normal" if supported else "disabled")
        if not supported:
            self.mode_text.set("目前此專案的孔位預設尚未支援編輯。")
            return
        for key, value in self._values(proposal).items():
            self.fields[key].set(str(value))
        selected = proposal.options.anchor_faces
        selected = (("box_body", "rear"),) if selected is None else selected
        for key, _label, owner, face in _ANCHOR_FACES:
            self.anchor_face_vars[key].set((owner, face) in selected)
        self._show_mode(proposal)
        self.status.set("已讀取專案孔位距離預設。")

    def _require_source(self):
        self.source._require_current_source(allow_hole_defaults_pending=True)
        current = self.controller.committed_snapshot()
        if (self.controller.has_draft or self.source._dirty or self.source._preview is not None
                or current != self._source_snapshot
                or self.source._source_snapshot != self._source_snapshot
                or not api.supports_wire_pull_hole_defaults_source(current)):
            raise ValueError("WIRE_PULL_HOLE_DEFAULTS_SOURCE_CHANGED")
        return current

    def preview(self):
        try:
            source = self._require_source()
            values = self._defaults_from_controls(self.fields)
            proposal, candidate = api.propose_wire_pull_hole_defaults(
                source, expected_snapshot=self._source_snapshot, defaults=values,
                anchor_faces=self._selected_anchor_faces(),
            )
            from gui_modules.project_actions import _source_view_result
            result, dimensions = _source_view_result(None, candidate)
            if self.controller.committed_snapshot() != source:
                raise ValueError("WIRE_PULL_HOLE_DEFAULTS_SOURCE_CHANGED")
            self._pending = (deepcopy(source), values, proposal, candidate, result, dimensions)
            self.designer._phase6_preview_source_result = result
            import fold_designer_bridge as bridge
            bridge._phase6_render_committed_view(self.designer)
            self._show_mode(proposal)
            self.confirm_button.configure(state="normal")
            self.cancel_button.configure(state="normal")
            self.status.set("預覽完成。專案尚未變更，請確認或取消。")
            return True
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            self._pending = None
            self.designer._phase6_preview_source_result = None
            try:
                self._render_committed()
            except Exception:
                pass
            self.confirm_button.configure(state="disabled")
            self.status.set(self._message(exc))
            return False

    def confirm(self):
        try:
            if self._pending is None:
                raise ValueError("WIRE_PULL_HOLE_DEFAULTS_PREVIEW_REQUIRED")
            expected, values, proposal, candidate, preview_result, preview_dimensions = self._pending
            source = self._require_source()
            if source != expected or self._defaults_from_controls(self.fields) != values:
                raise ValueError("WIRE_PULL_HOLE_DEFAULTS_SOURCE_CHANGED")
            replay, replayed_candidate = api.propose_wire_pull_hole_defaults(
                source, expected_snapshot=expected, defaults=values,
                anchor_faces=self._selected_anchor_faces(),
            )
            if replay != proposal or replayed_candidate != candidate:
                raise ValueError("WIRE_PULL_HOLE_DEFAULTS_SOURCE_CHANGED")
            from gui_modules.project_actions import _source_view_result
            result, dimensions = _source_view_result(None, candidate)
            if (result.geometry != preview_result.geometry
                    or result.diagnostics.warnings != preview_result.diagnostics.warnings
                    or dimensions != preview_dimensions):
                raise ValueError("WIRE_PULL_HOLE_DEFAULTS_SOURCE_CHANGED")
            if self.controller.committed_snapshot() != expected:
                raise ValueError("WIRE_PULL_HOLE_DEFAULTS_SOURCE_CHANGED")
            self.controller.confirm_designer(candidate)
            self.designer._phase6_preview_source_result = None
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            self.source.restore(candidate)
            display_dimensions = (dimensions if candidate["wire_pull_standard"]["version"] in (19, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 35)
                                  else None)
            self.source._display(replay, result, confirmed=True, display_dimensions=display_dimensions)
            self.restore(replay, candidate)
            self.status.set("已確認距離設定。使用主畫面的儲存專案保存變更。")
            return True
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            self._pending = None
            self.designer._phase6_preview_source_result = None
            try:
                self._render_committed()
            except Exception:
                pass
            self.confirm_button.configure(state="disabled")
            self.cancel_button.configure(state="disabled")
            self.status.set(self._message(exc))
            return False

    def cancel(self):
        snapshot = self.controller.committed_snapshot()
        try:
            from gui_modules.project_actions import _source_workspace_view
            proposal, _, _ = _source_workspace_view(snapshot)
        except (ValueError, TypeError, KeyError, OverflowError):
            self.restore(None, None)
            self.status.set("來源已變更，請重新開啟專案。")
            return False
        self.designer._phase6_preview_source_result = None
        self.restore(proposal, snapshot)
        self._render_committed()
        self.status.set("已取消，專案來源未變更。")
        return True

    def reset_factory_defaults(self):
        # Reset abandons this control's draft, not another source preview.
        owns_preview = (self._pending is not None
                        and self.designer._phase6_preview_source_result is self._pending[4])
        factory = api.wire_pull_default_hole_options().defaults
        for key, _label in _FIELDS:
            self.fields[key].set(str(getattr(factory, key)))
        self._pending = None
        if owns_preview:
            self.designer._phase6_preview_source_result = None
            self._render_committed()
        self.confirm_button.configure(state="disabled")
        self.cancel_button.configure(state="disabled")
        self.status.set("已填入六項原廠數值，固定孔模式不變。請預覽後再確認。")

    def _selected_anchor_faces(self):
        return tuple((owner, face) for key, _label, owner, face in _ANCHOR_FACES
                     if self.anchor_face_vars[key].get())

    @staticmethod
    def _message(exc):
        text = str(exc)
        if "VERSION_UNSUPPORTED" in text:
            return "目前此專案的孔位預設尚未支援編輯。"
        if "WIRE_PULL_RIGHT_COVER_CONTACT_AREA_REQUIRED" in text:
            return "右側蓋接觸面未通過孔位檢查，未套用設定。請取消右側壁虎選面或改選可用面。"
        if "WIRE_PULL_LEFT_COVER_CONTACT_AREA_REQUIRED" in text:
            return "左側蓋接觸面未通過孔位檢查，未套用設定。請取消左側壁虎選面或改選可用面。"
        if "UNAUTHORIZED_MATERIAL_GAP" in text:
            return "孔位會破壞既有外貼蓋板的接觸，未套用設定。請改選未被遮住的面。"
        if "MATERIAL_INSUFFICIENT" in text:
            return "所選面的板料不足，未套用設定。請核對孔位距離或改選其他面。"
        if "CONFLICT" in text or "INVALID" in text or "REQUIRED" in text:
            return "選面或距離設定不合法、板料不足或孔位衝突，未套用設定。"
        return "專案來源已變更或預覽失效。請重新讀取來源後再操作。"
