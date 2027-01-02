"""Thin routing helpers for hole-editor entry points.

This module owns transient editor routing/context assembly only. Committed
project, part, geometry, manufacturing, session, and canvas authority stays in
existing controllers/AE/session seams.
"""

from __future__ import annotations

from dataclasses import replace
import logging
from tkinter import messagebox

from phase6_hole_editor_session import HoleEditorAction
from phase6_hole_editor_session import Phase6HoleEditorSession

from ae_engine import manufacturing_api


class HoleEditorSessionFactory:
    """Construct the existing editor session authority; owns no session state."""

    @staticmethod
    def create(context_key, features, *, max_undo_steps=50):
        return Phase6HoleEditorSession(
            context_key, features, max_undo_steps=max_undo_steps
        )


class HoleEditorLiveContext:
    """Transient live CAD context shared by editor handlers; never committed state."""

    @staticmethod
    def _validated_face_dimensions(width, height):
        # Physical finished-face sizes belong to the public Engine contract.
        # Do not turn bool(True), NaN or missing source into apparent mm.
        return (
            manufacturing_api.normalize_operator_source_dimension(width, field="w"),
            manufacturing_api.normalize_operator_source_dimension(height, field="h"),
        )

    def __init__(
        self, *, feature_list, surface, width, height, reference_guide,
        baseline_scene, part_key,
    ):
        qualified_width, qualified_height = self._validated_face_dimensions(
            width, height,
        )
        self.feature_list = feature_list
        self.surface = surface
        self.width = qualified_width
        self.height = qualified_height
        self.reference_guide = reference_guide
        self.baseline_scene = baseline_scene
        self.part_key = part_key

    def apply(self, context):
        # Stage and validate the complete physical source before changing the
        # live Feature/context references that feed Hole Editor and 2D preview.
        qualified_width, qualified_height = self._validated_face_dimensions(
            context["width"], context["height"],
        )
        self.feature_list = context["feature_list"]
        self.surface = context["surface"]
        self.width = qualified_width
        self.height = qualified_height
        self.reference_guide = context["reference_guide"]
        self.baseline_scene = context.get("baseline_scene")
        if context.get("part_key") is not None:
            self.part_key = context["part_key"]

    def as_dict(self):
        return {
            "feature_list": self.feature_list,
            "surface": self.surface,
            "width": self.width,
            "height": self.height,
            "reference_guide": self.reference_guide,
            "baseline_scene": self.baseline_scene,
            "part_key": self.part_key,
        }


class HoleEditorContextSwitcher:
    """Switch transient editor projection while reusing the existing session."""

    def __init__(
        self, *, live_context, hole_session, door_context, indicator_contexts,
        cancel_active_edit, insert_mode, insert_button, active_part_key,
        position_authority, baseline_status_var, baseline_status_label,
        baseline_status_color, refresh_created, refresh_reference_fields, redraw,
    ):
        self.live_context = live_context
        self.hole_session = hole_session
        self.door_context = door_context
        self.indicator_contexts = indicator_contexts
        self.cancel_active_edit = cancel_active_edit
        self.insert_mode = insert_mode
        self.insert_button = insert_button
        self.active_part_key = active_part_key
        self.position_authority = position_authority
        self.baseline_status_var = baseline_status_var
        self.baseline_status_label = baseline_status_label
        self.baseline_status_color = baseline_status_color
        self.refresh_created = refresh_created
        self.refresh_reference_fields = refresh_reference_fields
        self.redraw = redraw

    def switch(self, context_key):
        context = (
            self.door_context
            if context_key == "door"
            else self.indicator_contexts.get(context_key)
        )
        if not context:
            return False
        # Reject a corrupt target before canceling the active edit, insert
        # mode or Session selection. No partial switch on invalid physical mm.
        self.live_context._validated_face_dimensions(
            context["width"], context["height"],
        )
        if self.hole_session.has_active_edit:
            self.cancel_active_edit()
        if self.insert_mode[0]:
            self.insert_mode[0] = False
            self.insert_button.configure(text="插入", bg="#30d158")
        self.live_context.apply(context)
        part_key = context.get("part_key", context_key)
        self.live_context.part_key = part_key
        self.active_part_key[0] = part_key
        self.hole_session.activate_context(context_key, self.live_context.feature_list)
        self.live_context.feature_list = self.hole_session.active_features
        self.position_authority[0] = None
        status_text = str(context.get("baseline_status_text") or "")
        self.baseline_status_var.set(status_text)
        if self.baseline_status_label is not None:
            self.baseline_status_label.configure(
                fg=self.baseline_status_color(status_text)
            )
        self.refresh_created()
        self.refresh_reference_fields()
        self.redraw()
        return True


def _hole_creation_error_text(error):
    """Translate only the operator presentation; keep the original diagnosis."""
    logging.getLogger(__name__).warning("Hole creation rejected: %s", error, exc_info=True)
    detail = str(error)
    messages = {
        "diameter must be a finite positive dimension": "孔徑必須為正有限數值，請重新輸入大於 0 的孔徑。",
        "width must be a finite positive dimension": "方孔寬度必須為正有限數值，請重新輸入大於 0 的寬度。",
        "height must be a finite positive dimension": "方孔高度必須為正有限數值，請重新輸入大於 0 的高度。",
        "rotation must be 0/90/180/270/360 degrees": "旋轉角度無效，請重新選取 0°、90°、180°、270° 或 360°。",
        "設定的布林值只接受 true/false、on/off 或 1/0": "盲孔設定無效，請重新勾選或取消盲孔。",
        "請先從左側選擇孔型": "請先從左側選擇孔型",
    }
    if isinstance(error, FileNotFoundError):
        return "找不到孔型來源檔案，請確認孔型檔案仍存在後重新選取。"
    return messages.get(detail, "孔型資料或尺寸無效，請重新選取孔型並核對尺寸、旋轉角度及盲孔設定。")


class HoleEditorFeatureFactory:
    """Create editor features while delegating catalog and geometry authority."""

    def __init__(
        self, *, selected_catalog_text, rotation_var, diameter_var, width_var,
        height_var, blind_var, context_provider, catalog_by_label,
        custom_circle_definition, custom_rectangle_definition,
        feature_from_definition, feature_with_reference_anchor,
        center_anchor, show_error,
    ):
        self.selected_catalog_text = selected_catalog_text
        self.rotation_var = rotation_var
        self.diameter_var = diameter_var
        self.width_var = width_var
        self.height_var = height_var
        self.blind_var = blind_var
        self.context_provider = context_provider
        self.catalog_by_label = catalog_by_label
        self.custom_circle_definition = custom_circle_definition
        self.custom_rectangle_definition = custom_rectangle_definition
        self.feature_from_definition = feature_from_definition
        self.feature_with_reference_anchor = feature_with_reference_anchor
        self.center_anchor = center_anchor
        self.show_error = show_error

    def make_feature(self, point):
        label = self.selected_catalog_text.get()
        try:
            rotation = manufacturing_api.operator_hole_rotation_from_control(
                self.rotation_var.get()
            )
            if label == "＋ 自訂圓孔":
                definition = self.custom_circle_definition(
                    self.diameter_var.get(), blind=self.blind_var.get()
                )
            elif label == "＋ 自訂方孔":
                definition = self.custom_rectangle_definition(
                    self.width_var.get(), self.height_var.get(),
                    blind=self.blind_var.get(),
                )
            else:
                definition = self.catalog_by_label.get(label)
                if definition is None:
                    raise ValueError("請先從左側選擇孔型")
            context = self.context_provider()
            feature = self.feature_from_definition(
                definition, point, context["width"], context["height"],
                rotation_deg=rotation,
            )
            return self.feature_with_reference_anchor(feature, self.center_anchor)
        except (ValueError, TypeError, AttributeError, OverflowError,
                FileNotFoundError) as exc:
            self.show_error("開孔錯誤", _hole_creation_error_text(exc))
            return None


class HoleEditorIndicatorFitValidation:
    """Own indicator fit validation orchestration, not manufacturing geometry."""

    def __init__(
        self, *, door_indicator_state_provider, door_indicator_context_provider,
        door_thickness_provider, fit_error, confirm_button, collect_state,
        validate_fit, show_error, normal_state, disabled_state,
    ):
        self.door_indicator_state_provider = door_indicator_state_provider
        self.door_indicator_context_provider = door_indicator_context_provider
        self.door_thickness_provider = door_thickness_provider
        self.fit_error = fit_error
        self.confirm_button = confirm_button
        self.collect_state = collect_state
        self.validate_fit = validate_fit
        self.show_error = show_error
        self.normal_state = normal_state
        self.disabled_state = disabled_state

    def validate(self, show_error=False):
        if self.door_indicator_state_provider() is None:
            self.fit_error[0] = None
            self.confirm_button.configure(state=self.normal_state)
            return True
        try:
            # Live source validation must be inside the same fail-closed gate
            # as geometric fit. Previously a bad read could raise before
            # disabling Confirm and keep an old, plausible geometry.
            state_now = self.collect_state()
            if state_now is None:
                raise ValueError("指示燈即時操作資料缺失")
            if state_now.get("mode") != "none":
                context = self.door_indicator_context_provider()
                if context is None:
                    raise ValueError("指示燈成品面幾何來源缺失")
                self.validate_fit(
                    mode=state_now["mode"],
                    groups=tuple(state_now["groups"][:state_now["layers"]]),
                    finished_width=context.finished_width,
                    finished_height=context.finished_height,
                    thickness=self.door_thickness_provider(),
                    offset=(state_now["offset_x"], state_now["offset_y"]),
                )
        except (ValueError, TypeError) as exc:
            self.fit_error[0] = str(exc)
            self.confirm_button.configure(state=self.disabled_state)
            if show_error:
                self.show_error("指示燈配置無法套用", str(exc))
            return False
        self.fit_error[0] = None
        self.confirm_button.configure(state=self.normal_state)
        return True

class HoleEditorTransientActions:
    """Own transient editor transaction commands while reusing session authority."""

    def __init__(
        self, *, hole_session, feature_list=None, feature_list_provider=None, var_rotation,
        refresh_created, refresh_reference_fields, redraw, sync_all,
    ):
        self.hole_session = hole_session
        self.feature_list_provider = feature_list_provider or (lambda: feature_list)
        self.var_rotation = var_rotation
        self.refresh_created = refresh_created
        self.refresh_reference_fields = refresh_reference_fields
        self.redraw = redraw
        self.sync_all = sync_all

    def commit_active_edit(self, keep_selected=True):
        self.hole_session.execute(
            HoleEditorAction.commit_active(keep_selected=keep_selected)
        )
        self.refresh_created()
        self.refresh_reference_fields()
        self.redraw()

    def undo_last_action(self, event=None):
        self.hole_session.execute(HoleEditorAction.undo())
        self.refresh_created()
        self.refresh_reference_fields()
        self.redraw()
        self.sync_all()
        return "break"

    def cancel_active_edit(self):
        had_active = self.hole_session.has_active_edit
        self.hole_session.execute(HoleEditorAction.cancel_active())
        if not had_active:
            return False
        self.refresh_created()
        self.refresh_reference_fields()
        self.sync_all()
        self.redraw()
        return True

    def begin_edit(self, idx, old_feature_marker="existing"):
        if old_feature_marker == "new":
            if self.hole_session.selected_index != idx:
                self.hole_session.execute(HoleEditorAction.select(idx))
        else:
            self.hole_session.execute(HoleEditorAction.select(idx))
        feature_list = self.feature_list_provider()
        if 0 <= idx < len(feature_list):
            rotation = manufacturing_api.operator_hole_rotation_from_control(
                getattr(feature_list[idx], "rotation_deg", 0)
            )
            self.var_rotation.set(f"{360 if rotation == 0 else rotation}°")
        self.refresh_created()
        self.refresh_reference_fields()
        self.redraw()

    def select_feature(self, idx):
        self.begin_edit(idx, "existing")


class HoleEditorCreatedListActions:
    """Own created-list selection/process/delete commands via session authority."""

    def __init__(
        self, *, hole_session, feature_list=None, feature_list_provider=None, created_list, select_feature,
        feature_with_process, refresh_created, refresh_reference_fields,
        redraw, sync_all,
    ):
        self.hole_session = hole_session
        self.feature_list_provider = feature_list_provider or (lambda: feature_list)
        self.created_list = created_list
        self.select_feature = select_feature
        self.feature_with_process = feature_with_process
        self.refresh_created = refresh_created
        self.refresh_reference_fields = refresh_reference_fields
        self.redraw = redraw
        self.sync_all = sync_all

    def on_created_select(self, event=None):
        selected = self.created_list.curselection()
        if selected:
            self.select_feature(selected[0])

    def toggle_created_process(self, event=None):
        selected = self.created_list.curselection()
        if not selected:
            return
        idx = selected[0]
        self.hole_session.execute(HoleEditorAction.select(idx))
        feature_list = self.feature_list_provider()
        old = feature_list[idx]
        process = (
            "CUTTING"
            if getattr(old, "layer", "CUTTING") == "BLIND_HOLE"
            else "BLIND_HOLE"
        )
        replacement = self.feature_with_process(old, process)
        self.hole_session.execute(
            HoleEditorAction.replace_selected_committed(replacement)
        )
        self._refresh_all()

    def delete_selected(self):
        idx = self.hole_session.selected_index
        feature_list = self.feature_list_provider()
        if not (0 <= idx < len(feature_list)):
            return
        self.hole_session.execute(HoleEditorAction.delete_selected())
        self._refresh_all()

    def _refresh_all(self):
        self.refresh_created()
        self.refresh_reference_fields()
        self.redraw()
        self.sync_all()


class HoleEditorCanvasPointerActions:
    """Own canvas pointer orchestration while delegating geometry and session authority."""

    def __init__(
        self, *, hole_session, canvas_view, dragging, insert_mode, context_provider,
        select_feature, make_feature, feature_is_within_surface,
        move_feature_within_surface, begin_edit, refresh_reference_fields,
        redraw, sync_all, warn_out_of_bounds,
    ):
        self.hole_session = hole_session
        self.canvas_view = canvas_view
        self.dragging = dragging
        self.insert_mode = insert_mode
        self.context_provider = context_provider
        self.select_feature = select_feature
        self.make_feature = make_feature
        self.feature_is_within_surface = feature_is_within_surface
        self.move_feature_within_surface = move_feature_within_surface
        self.begin_edit = begin_edit
        self.refresh_reference_fields = refresh_reference_fields
        self.redraw = redraw
        self.sync_all = sync_all
        self.warn_out_of_bounds = warn_out_of_bounds

    def on_canvas_down(self, event):
        point = self.canvas_view.canvas_to_world(event.x, event.y)
        if point is None:
            return
        hit = self.canvas_view.hit_test(event.x, event.y)
        if hit is not None:
            self.dragging[0] = True
            self.select_feature(hit)
            return
        if not self.insert_mode[0]:
            return
        feature = self.make_feature(point)
        if feature is None:
            return
        context = self.context_provider()
        if not self.feature_is_within_surface(
            context["surface"], feature, context["width"], context["height"]
        ):
            self.warn_out_of_bounds()
            return
        self.hole_session.execute(HoleEditorAction.insert(feature))
        self.begin_edit(self.hole_session.selected_index, "new")
        self.sync_all()

    def on_canvas_drag(self, event):
        context = self.context_provider()
        feature_list = context["feature_list"]
        if not self.dragging[0] or not (
            0 <= self.hole_session.selected_index < len(feature_list)
        ):
            return
        point = self.canvas_view.canvas_to_world(event.x, event.y)
        if point is None:
            return
        idx = self.hole_session.selected_index
        moved = self.move_feature_within_surface(
            feature_list[idx], point,
            context["width"], context["height"], context["surface"],
        )
        self.hole_session.execute(HoleEditorAction.replace_selected(moved))
        self.refresh_reference_fields()
        self.redraw()

    def on_canvas_up(self, event):
        if self.dragging[0]:
            self.dragging[0] = False
            self.sync_all()

class HoleEditorReferenceActions:
    """Own reference-anchor/distance UI orchestration via explicit collaborators."""

    def __init__(
        self, *, hole_session, context_provider, suppress_entry_events,
        reference_variables, pending_after, editor,
        feature_with_reference_anchor, feature_reference_anchor,
        move_feature_by_reference_distance, active_reference_guide,
        refresh_reference_fields, redraw, sync_all, show_format_error,
    ):
        self.hole_session = hole_session
        self.context_provider = context_provider
        self.suppress_entry_events = suppress_entry_events
        self.reference_variables = reference_variables
        self.pending_after = pending_after
        self.editor = editor
        self.feature_with_reference_anchor = feature_with_reference_anchor
        self.feature_reference_anchor = feature_reference_anchor
        self.move_feature_by_reference_distance = move_feature_by_reference_distance
        self.active_reference_guide = active_reference_guide
        self.refresh_reference_fields = refresh_reference_fields
        self.redraw = redraw
        self.sync_all = sync_all
        self.show_format_error = show_format_error

    def set_reference_anchor(self, anchor):
        context = self.context_provider()
        feature_list = context["feature_list"]
        if not (0 <= self.hole_session.selected_index < len(feature_list)):
            return
        idx = self.hole_session.selected_index
        candidate = self.feature_with_reference_anchor(feature_list[idx], anchor)
        self.hole_session.execute(HoleEditorAction.replace_selected(candidate))
        self.refresh_reference_fields()
        self.redraw()
        self.sync_all()

    def apply_reference_value(self, axis, mode, show_errors=False):
        if self.suppress_entry_events[0]:
            return
        context = self.context_provider()
        feature_list = context["feature_list"]
        idx = self.hole_session.selected_index
        if not (0 <= idx < len(feature_list)):
            return
        raw = self.reference_variables[(axis, mode)].get()
        if isinstance(raw, str) and not raw.strip():
            return
        try:
            value = manufacturing_api.normalize_operator_hole_reference_distance(
                raw
            )
        except (TypeError, ValueError, OverflowError):
            if show_errors:
                self.show_format_error()
                self.refresh_reference_fields()
            return
        old = feature_list[idx]
        moved = self.move_feature_by_reference_distance(
            context["surface"], feature_list, idx,
            self.feature_reference_anchor(old), context["width"], context["height"],
            axis=axis, mode=mode, value=value,
            reference_guide=self.active_reference_guide(),
        )
        if moved == old:
            if show_errors:
                self.refresh_reference_fields()
            return
        self.hole_session.execute(HoleEditorAction.replace_selected(moved))
        self.refresh_reference_fields()
        self.redraw()
        self.sync_all()

    def schedule_reference_value(self, axis, mode):
        key = (axis, mode)
        if key in self.pending_after:
            try:
                self.editor.after_cancel(self.pending_after[key])
            except Exception:
                pass
        self.pending_after[key] = self.editor.after(
            350, lambda a=axis, m=mode: self.apply_reference_value(a, m, False)
        )

class HoleEditorSelectedFeatureActions:
    """Own selected-feature context menu and rotation UI orchestration."""

    def __init__(
        self, *, hole_session, canvas_view, context_provider, select_feature,
        menu_factory, reference_anchor_labels, feature_reference_anchor,
        set_reference_anchor, var_rotation, rotate_feature,
        feature_is_within_surface, warn_rotation_out_of_bounds,
        refresh_reference_fields, redraw, sync_all,
    ):
        self.hole_session = hole_session
        self.canvas_view = canvas_view
        self.context_provider = context_provider
        self.select_feature = select_feature
        self.menu_factory = menu_factory
        self.reference_anchor_labels = reference_anchor_labels
        self.feature_reference_anchor = feature_reference_anchor
        self.set_reference_anchor = set_reference_anchor
        self.var_rotation = var_rotation
        self.rotate_feature = rotate_feature
        self.feature_is_within_surface = feature_is_within_surface
        self.warn_rotation_out_of_bounds = warn_rotation_out_of_bounds
        self.refresh_reference_fields = refresh_reference_fields
        self.redraw = redraw
        self.sync_all = sync_all

    def on_canvas_right(self, event):
        hit = self.canvas_view.hit_test(event.x, event.y)
        if hit is None:
            return
        self.select_feature(hit)
        feature_list = self.context_provider()["feature_list"]
        menu = self.menu_factory()
        menu.add_command(label="十字基準線", state="disabled")
        menu.add_separator()
        current_anchor = self.feature_reference_anchor(feature_list[hit])
        for anchor, label in self.reference_anchor_labels.items():
            mark = "✓ " if anchor == current_anchor else "   "
            menu.add_command(
                label=mark + label,
                command=lambda a=anchor: self.set_reference_anchor(a),
            )
        menu.tk_popup(event.x_root, event.y_root)

    def rotate_selected(self, angle):
        # The same Engine angle contract is used for inserting and editing
        # physical hole Features. An invalid control cannot mutate UI/session.
        validated = manufacturing_api.operator_hole_rotation_from_control(angle)
        context = self.context_provider()
        feature_list = context["feature_list"]
        idx = self.hole_session.selected_index
        if not (0 <= idx < len(feature_list)):
            # With no selected feature, toolbar rotation sets insert mode.
            self.var_rotation.set(f"{360 if validated == 0 else validated}°")
            return
        candidate = self.rotate_feature(feature_list[idx], angle)
        if not self.feature_is_within_surface(
            context["surface"], candidate, context["width"], context["height"]
        ):
            self.warn_rotation_out_of_bounds()
            return
        self.hole_session.execute(HoleEditorAction.replace_selected(candidate))
        self.var_rotation.set(f"{360 if validated == 0 else validated}°")
        self.refresh_reference_fields()
        self.redraw()
        self.sync_all()

class HoleEditorModalLifecycle:
    """Own modal confirm/cancel/Escape flow while delegating all authorities."""

    def __init__(
        self, *, hole_session, has_selected_feature, position_authority,
        commit_active_edit, sync_all, validate_current_indicator_fit,
        door_indicator_state, collect_indicator_state, door_indicator_commit,
        editor_closed, editor, on_close, insert_mode, set_insert_mode,
        cancel_active_edit, on_confirm=None, before_commit=None,
        sync_on_cancel=True, before_commit_error_message=None,
    ):
        self.hole_session = hole_session
        self.has_selected_feature = has_selected_feature
        self.position_authority = position_authority
        self.commit_active_edit = commit_active_edit
        self.sync_all = sync_all
        self.validate_current_indicator_fit = validate_current_indicator_fit
        self.door_indicator_state = door_indicator_state
        self.collect_indicator_state = collect_indicator_state
        self.door_indicator_commit = door_indicator_commit
        self.editor_closed = editor_closed
        self.editor = editor
        self.on_close = on_close
        self.on_confirm = on_confirm
        self.before_commit = before_commit
        self.before_commit_error_message = before_commit_error_message
        self.insert_mode = insert_mode
        self.set_insert_mode = set_insert_mode
        self.cancel_active_edit = cancel_active_edit
        self.sync_on_cancel = sync_on_cancel

    def confirm_reference_edit(self):
        if not self.has_selected_feature():
            return
        self.position_authority[0] = "reference"
        self.commit_active_edit(keep_selected=False)
        self.sync_all()

    def confirm_all(self):
        if not self.validate_current_indicator_fit(show_error=True):
            return
        # Settings-mode writes must be validated before the modal ends its
        # session or closes; an invalid physical NFB leaves the editor open.
        if self.before_commit is not None:
            try:
                self.before_commit()
            except (ValueError, TypeError, RuntimeError) as exc:
                message = (self.before_commit_error_message(exc)
                           if self.before_commit_error_message is not None else None)
                if message is None:
                    message = ("內門開孔驗證失敗", str(exc))
                messagebox.showerror(*message, parent=self.editor)
                return
        # Recheck the live source BEFORE closing the hole transaction: a
        # last invalid Tk read must not partially commit physical holes.
        committed = None
        if self.door_indicator_state is not None:
            try:
                committed = self.collect_indicator_state()
            except (ValueError, TypeError) as exc:
                messagebox.showerror("指示燈配置無法套用", str(exc), parent=self.editor)
                return
        self.hole_session.finish(commit=True)
        if self.door_indicator_state is not None:
            if committed is not None:
                self.door_indicator_state.clear()
                self.door_indicator_state.update(committed)
                if self.door_indicator_commit is not None:
                    self.door_indicator_commit(committed)
        self.editor_closed[0] = True
        self.sync_all()
        if self.on_confirm is not None:
            self.on_confirm()
        self.editor.destroy()
        if self.on_close is not None:
            self.on_close()

    def cancel_all(self):
        if self.editor_closed[0]:
            return
        self.hole_session.finish(commit=False)
        self.editor_closed[0] = True
        if self.sync_on_cancel:
            self.sync_all()
        self.editor.destroy()
        if self.on_close is not None:
            self.on_close()

    def on_escape(self, event=None):
        if self.insert_mode[0]:
            self.set_insert_mode(False)
            return "break"
        if self.hole_session.has_active_edit:
            self.cancel_active_edit()
            return "break"
        self.cancel_all()
        return "break"


def open_hole_editor(host, key):
    """Route the legacy head/tail command into the host's unified editor."""
    label_map = {"head": "封頭", "tail": "封尾"}
    if key not in label_map:
        messagebox.showerror("開孔失敗", f"未知板面: {key}")
        return

    app = getattr(host, 'fold_designer_app', None)
    if app is not None and app.designer_workspace.quantity_model is not None:
        from gui_modules.application.quantity_version_ports import quantity_ports
        import fold_designer_bridge
        return quantity_ports(fold_designer_bridge._phase6_composition(app), vars(fold_designer_bridge))['holes'](key)

    try:
        values = host.get_float_values()
    except ValueError:
        messagebox.showerror("輸入錯誤", "請先確保主畫面所有數值輸入正確")
        return

    geometry = manufacturing_api.project_operator_hole_editor_endcap(
        key, width=values["w"], depth=values["d"], thickness=values["t"],
    )
    width, height = geometry.width, geometry.height

    legacy = host.tail_holes if key == "tail" else host.head_holes
    app = getattr(host, 'fold_designer_app', None)
    workspace = getattr(app, 'designer_workspace', None)
    host.surface_features[key] = (workspace.features_for(key) if workspace is not None
                                 else [manufacturing_api.legacy_hole_to_feature(hole) for hole in legacy])

    def sync_legacy():
        legacy[:] = [
            manufacturing_api.feature_to_legacy_hole(feature, width, height)
            for feature in host.surface_features[key]
        ]
        if workspace is not None:
            workspace.stash_features(key, host.surface_features[key])
            app.submit_update_intent('geometry', commit=True)

    host._open_unified_hole_editor(
        key,
        label_map[key],
        geometry.surface,
        width,
        height,
        sync_callback=sync_legacy,
        reference_guide=geometry.reference_guide,
    )


def _door_context(host, values):
    material_fw = host._door_material_frame_width(values["fw"], values["t"])
    custom = manufacturing_api.is_unknown_operator_model(host.baseline_var.get())
    projection = manufacturing_api.project_operator_hole_editor_door(
        values, material_frame_width=material_fw, is_custom=custom,
        corner_policy=(
            host._manual_corner_policy("door", material_fw) if custom else None
        ),
        baseline_model=host._baseline_source_model(),
    )
    return {
        "title": "門板", "surface": projection.surface,
        "width": projection.width, "height": projection.height,
        "reference_guide": projection.reference_guide,
        "door_indicator_state": host._single_door_indicator_state_snapshot(),
        "door_indicator_context": projection.door_indicator_context,
        "door_indicator_commit": host._apply_single_door_indicator_state,
        "door_frame_edges": projection.door_frame_edges,
        "door_gap_w": values["door_gap_w"], "door_gap_h": values["door_gap_h"],
        "door_frame_width": values["fw"], "door_thickness": values["t"],
        "baseline_scene": projection.baseline_scene,
        "baseline_status_text": projection.baseline_status,
        "indicator_component_context_provider": lambda state, val=values: host._indicator_component_editor_contexts(
            state, val,
            box_features=host.surface_features["indicator_box"],
            door_features=host.surface_features["indicator_door"],
        ),
    }


def _base_plate_context(host, values):
    custom = manufacturing_api.is_unknown_operator_model(host.baseline_var.get())
    projection = manufacturing_api.project_operator_hole_editor_base_plate(
        values, is_custom=custom,
        corner_policy=(
            host._manual_corner_policy("base_plate", values["fw"]) if custom else None
        ),
    )
    return {
        "title": "底板", "surface": projection.surface,
        "width": projection.width, "height": projection.height,
        "reference_guide": projection.reference_guide,
        "baseline_status_text": projection.baseline_status,
    }


def _indicator_groups(host):
    """Collect raw independent Indicator component controls through public Engine.

    Do not int() a boolean or fractional lamp-group source before the
    manufacturing geometry validator can reject it.  A missing layer is
    invalid, never a shorter manufactured Box/Small Door.
    """
    layers = manufacturing_api.normalize_fold_designer_indicator_groups(
        (host.indicator_l_var.get(),)
    )[0]
    controls = tuple(host.indicator_layer_g_vars)
    if len(controls) < layers:
        raise ValueError("指示燈層數／組數無效：缺少實際組數")
    return list(manufacturing_api.normalize_fold_designer_indicator_groups(
        tuple(var.get() for var in controls[:layers])
    ))


def _indicator_box_context(host, values):
    try:
        groups = _indicator_groups(host)
    except ValueError:
        messagebox.showerror("輸入錯誤", "指示燈排列參數無效")
        return None
    try:
        part = manufacturing_api.resolve_indicator_box_editor_geometry(
            groups, thickness=values["t"],
        )
    except Exception as exc:
        messagebox.showerror("開孔失敗", f"指示燈盒基準載入失敗: {exc}")
        return None
    return {
        "title": "指示燈盒", "surface": part.surface,
        "width": part.width, "height": part.height,
        "reference_guide": part.reference_guide,
        "baseline_scene": part.baseline_scene,
        "baseline_status_text": part.baseline_status,
    }


def _indicator_door_context(host, values):
    try:
        groups = _indicator_groups(host)
    except ValueError:
        messagebox.showerror("輸入錯誤", "指示燈排列參數無效")
        return None
    try:
        spec, _context = manufacturing_api.indicator_small_door_operator_spec(
            groups, thickness=values["t"], frame_width=values["fw"],
            door_gap_w=values["door_gap_w"], door_gap_h=values["door_gap_h"],
        )
        part = manufacturing_api.resolve_indicator_door_editor_geometry(
            groups, thickness=values["t"], door_spec=spec,
        )
    except Exception as exc:
        messagebox.showerror("開孔失敗", f"指示燈小門基準載入失敗: {exc}")
        return None
    return {
        "title": "指示燈小門", "surface": part.surface,
        "width": part.width, "height": part.height,
        "reference_guide": part.reference_guide,
        "baseline_scene": part.baseline_scene,
        "baseline_status_text": part.baseline_status,
    }


def hole_editor_source_error_text(error):
    """Present known physical source refusals, retaining Engine diagnostics."""
    detail = str(error)
    messages = {
        "DOOR_LAYOUT_CELL_ID_INVALID": "所選門片已不存在或身分無效，請重新選取目前門格後再開孔。",
        "DOOR_LAYOUT_CELL_ID_UNAVAILABLE": "所選門片已不存在或身分無效，請重新選取目前門格後再開孔。",
        "DOOR_LAYOUT_CELL_SOURCE_INVALID": "所選門片已不存在或身分無效，請重新選取目前門格後再開孔。",
        "NFB_COMMITTED_CSV_REAL_BASE_PART_MISSING": "已確認 NFB 設定缺少對應的實體底板，請恢復原底板並核對欄位後再開孔。",
    }
    if detail in messages:
        logging.getLogger(__name__).warning("Physical Hole Editor source rejected: %s", detail)
        return messages[detail]
    return detail


def open_part_hole_editor(host, part_key):
    """Route one physical-part editor while preserving existing authority seams."""
    app = getattr(host, 'fold_designer_app', None)
    model_var = getattr(host, "baseline_var", None)
    multi_var = getattr(host, "multi_door_enabled_var", None)
    try:
        route = manufacturing_api.project_operator_hole_editor_route(
            part_key,
            model=model_var.get() if model_var is not None else "",
            multi_door_enabled=multi_var.get() if multi_var is not None else False,
            has_fold_designer=app is not None,
        )
    except (ValueError, TypeError) as exc:
        messagebox.showerror("開孔失敗", hole_editor_source_error_text(exc))
        return None
    # Do not mutate active physical part until Engine has accepted its identity.
    host.workspace_controller.set_active_part(route.part_key)
    if (route.kind == "simple_part" and app is not None
            and (route.part_key == "door" or route.prefer_verified_marking)):
        from gui_modules.application.physical_part_hole_editor import open_workspace_sheet_editor
        if route.part_key in app.designer_workspace.available_parts:
            try:
                approved = open_workspace_sheet_editor(host, route.part_key, verified_only=True)
            except ValueError as exc:
                messagebox.showerror("開孔失敗", hole_editor_source_error_text(exc))
                return None
            if approved is not None:
                return approved
    if route.kind == "endcap":
        if app is not None:
            from gui_modules.application.physical_part_hole_editor import open_workspace_sheet_editor
            try:
                approved = open_workspace_sheet_editor(host, route.part_key, verified_only=True)
            except ValueError as exc:
                messagebox.showerror("開孔失敗", hole_editor_source_error_text(exc))
                return None
            if approved is not None:
                return approved
        return open_hole_editor(host, route.part_key)
    if route.kind == "door_cell":
        return host.open_door_layout_cell_editor(
            route.column_index, route.row_index,
        )
    if route.kind == "workspace_sheet":
        from gui_modules.application.physical_part_hole_editor import open_workspace_sheet_editor
        try:
            return open_workspace_sheet_editor(host, route.part_key)
        except ValueError as exc:
            messagebox.showerror("開孔失敗", hole_editor_source_error_text(exc))
            return None
    if route.kind == "box_body_face":
        face = host.box_body_face_selected_var.get() or 'back'
        for name in ('left', 'back', 'right'):
            host.box_body_face_features.setdefault(name, [])
        return host.open_box_body_face_editor(face)
    if route.kind == "inner_door_panel":
        from gui_modules.application.receiving_inner_door_hole_editor import open_inner_door_hole_editor

        try:
            app = getattr(host, "fold_designer_app", None)
            if app is None:
                raise ValueError("未連接內門門板編輯器")
            return open_inner_door_hole_editor(app, part_key, from_part_preview=True)
        except ValueError as exc:
            messagebox.showerror("開孔失敗", hole_editor_source_error_text(exc))
            return None
    if route.kind == "selected_door_cell":
        cell = host.get_selected_door_layout_cell()
        host.open_door_layout_cell_editor(cell.column_index, cell.row_index)
        return
    try:
        values = host.get_float_values()
    except ValueError as exc:
        messagebox.showerror("輸入錯誤", str(exc))
        return
    builders = {
        "door": _door_context,
        "base_plate": _base_plate_context,
        "indicator_box": _indicator_box_context,
        "indicator_door": _indicator_door_context,
    }
    builder = builders.get(part_key)
    if builder is None:
        messagebox.showerror("開孔失敗", f"未知板面: {part_key}")
        return
    editor_context = builder(host, values)
    if editor_context is None:
        return
    if app is not None and part_key in app.designer_workspace.available_parts:
        features = app.designer_workspace.features_for(part_key)

        def sync_features():
            app.designer_workspace.stash_features(part_key, features)
            host.surface_features[part_key] = list(features)
            if part_key == "door":
                for indicator_key in ("indicator_box", "indicator_door"):
                    if indicator_key in app.designer_workspace.available_parts:
                        app.designer_workspace.stash_features(
                            indicator_key,
                            host.surface_features.get(indicator_key, []),
                        )
            app.submit_update_intent('geometry', commit=True)

        editor_context['feature_list_override'] = features
        editor_context['sync_callback'] = sync_features
    else:
        features = host.surface_features.setdefault(part_key, [])

        def sync_features():
            host.surface_features[part_key] = list(features)
            # Phase6WorkspaceController.replace_part_features accepts ONE
            # complete mapping, not (part_key, features). Preserve unrelated
            # parts and include explicit clearing of edited holes.
            workspace_features = host.workspace_controller.part_features_snapshot()
            workspace_features[part_key] = list(features)
            if part_key == "door":
                for indicator_key in ("indicator_box", "indicator_door"):
                    workspace_features[indicator_key] = list(
                        host.surface_features.get(indicator_key, [])
                    )
            host.workspace_controller.replace_part_features(workspace_features)
            if hasattr(host, "_derived_cache_owner"):
                host._derived_cache_owner.invalidate("geometry")
            if hasattr(host, "_authoritative_part_render_cache"):
                for affected in (part_key, "indicator_box", "indicator_door"):
                    host._authoritative_part_render_cache.pop(affected, None)
            if hasattr(host, "_request_phase6_update"):
                host._request_phase6_update("geometry")

        editor_context['feature_list_override'] = features
        editor_context['sync_callback'] = sync_features
    host._open_unified_hole_editor(
        part_key,
        editor_context.pop("title"),
        editor_context.pop("surface"),
        editor_context.pop("width"),
        editor_context.pop("height"),
        **editor_context,
    )
