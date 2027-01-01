"""Global Phase6 project-file action wrappers.

These functions remain methods of Phase6ApplicationHost through explicit aliasing in
``gui.py``. ProjectController/ProjectSession retain all persistence and transaction
authority; this module owns only the existing GUI action wrappers.
"""
from pathlib import Path
import logging
import json
from tkinter import filedialog, messagebox

from phase6_project_file import PROJECT_EXTENSION as PHASE6_PROJECT_EXTENSION
from phase6_manufacturing_adapter import _relief_clearance


def _validate_live_relief_for_save(host):
    """Reject an invalid live edit even if the Main mirror is still legal."""
    designer = getattr(host, "fold_designer_app", None)
    if (designer is not None
            and getattr(designer, "_phase6_committed_source_result", None) is None):
        _relief_clearance(designer)


def _block_head_corner_preview_save(host):
    designer = getattr(host, "fold_designer_app", None)
    controls = getattr(designer, "_wire_pull_source_controls", None)
    defaults_controls = getattr(controls, "_hole_defaults_controls", None)
    if defaults_controls is not None and defaults_controls._pending is not None:
        messagebox.showerror("存檔失敗", "孔位距離仍在預覽，請先取消或確認後再存檔。", parent=host.root)
        return True
    if getattr(controls, "_right_strip_pending", None) is not None:
        messagebox.showerror("存檔失敗", "右側雙蓋與固定條僅供預覽；請先取消預覽。", parent=host.root)
        return True
    if not getattr(controls, "_corner_preview_active", False):
        return False
    messagebox.showerror("存檔失敗", "截角 CHECK 只供預覽；請先取消預覽。", parent=host.root)
    return True


def project_save_error_text(error: Exception, *, pending_settings=False) -> str:
    """Report actionable save refusals; preserve the diagnostic only in logs."""
    detail = str(error)
    logging.getLogger(__name__).warning("Project save rejected: %s", detail, exc_info=True)
    if detail == "MANUFACTURING_RELIEF_CLEARANCE_INVALID":
        return "淨空距離必須輸入有效數值，請修正淨空設定後再儲存；原存檔不變。"
    if detail == "CURRENT_PART_FOLD_SOURCE_INVALID":
        return "目前板件折彎來源無效，請核對尺寸及折彎設定後再儲存；原存檔不變。"
    if detail == "CURRENT_PART_HOLE_SOURCE_INVALID":
        return "目前板件孔位來源無效，請核對孔位及板件來源後再儲存；原存檔不變。"
    if isinstance(error, (IsADirectoryError, NotADirectoryError, FileExistsError)):
        return "儲存路徑與現有資料夾或檔案衝突，請重新選擇儲存位置或檔名。"
    if isinstance(error, PermissionError):
        return "儲存位置沒有寫入權限，請選擇可寫入的資料夾。"
    if isinstance(error, OSError):
        return "無法完成專案儲存，請核對儲存位置、可用空間及裝置連線後再試。"
    if pending_settings:
        return "尚有設定未能完成同步，請核對目前參數並確認後再儲存；原存檔不變。"
    return "無法完成專案儲存，請核對目前板件、設定及目標檔案，必要時查看診斷紀錄。"


def save_phase6_project_as(self, *, _active_part_hint=None):
        """把 committed 全專案另存到使用者選擇的 .p6fold 路徑。"""
        if _block_head_corner_preview_save(self):
            return None
        model = self.baseline_var.get().strip() or "自訂"
        safe_model = "".join(ch if ch not in '\\/:*?"<>|' else "_" for ch in model)
        current = self.project_controller.project_path
        initial = Path(current).name if current else f"{safe_model}{PHASE6_PROJECT_EXTENSION}"
        path = filedialog.asksaveasfilename(
            parent=self.root, title="另存新檔：Phase6 專案",
            defaultextension=PHASE6_PROJECT_EXTENSION,
            filetypes=[("Phase6 折彎專案", f"*{PHASE6_PROJECT_EXTENSION}"), ("所有檔案", "*.*")],
            initialfile=initial,
        )
        if not path:
            return None
        try:
            _validate_live_relief_for_save(self)
            self._flush_phase6_authoritative_state()
            _validate_live_relief_for_save(self)
            return self.project_controller.save(
                path,
                self._compose_phase6_project_snapshot_from_main_gui,
                active_part_hint=_active_part_hint,
            )
        except Exception as exc:
            messagebox.showerror("存檔失敗", project_save_error_text(exc), parent=self.root)
            return None

def save_phase6_project(self, *, _active_part_hint=None):
        """儲存到目前專案路徑；尚無路徑時改走另存新檔。"""
        if _block_head_corner_preview_save(self):
            return None
        current = self.project_controller.project_path
        if not current:
            return self.save_phase6_project_as(_active_part_hint=_active_part_hint)
        try:
            _validate_live_relief_for_save(self)
            self._flush_phase6_authoritative_state()
            _validate_live_relief_for_save(self)
            return self.project_controller.save(
                current,
                self._compose_phase6_project_snapshot_from_main_gui,
                active_part_hint=_active_part_hint,
            )
        except Exception as exc:
            messagebox.showerror("存檔失敗", project_save_error_text(exc), parent=self.root)
            return None

def project_load_error_text(error: Exception) -> str:
    """Keep project read reasons actionable in the UI, exact details in logs."""
    detail = str(error)
    logging.getLogger(__name__).warning("Project load rejected: %s", detail, exc_info=True)
    if detail == "WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID":
        return "後蓋的板件來源與原專案不一致，請重新選擇有效的原始存檔。"
    if detail == "WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED":
        return "共開口固定條的板件來源與原專案不一致，請重新選擇有效的原始存檔。"
    if detail == "WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED":
        return "折蓋的來源已變更，請重新開啟原始存檔並核對板件。"
    if isinstance(error, FileNotFoundError):
        return "找不到專案檔案，請重新選擇存在的存檔。"
    if isinstance(error, (json.JSONDecodeError, UnicodeError)):
        return "專案檔案內容不完整或格式損毀，請重新選擇有效的存檔或備份。"
    if isinstance(error, OSError):
        return "無法讀取專案檔案，請確認檔案權限及儲存裝置後重新開啟。"
    if detail.startswith("不支援的 Phase6 專案格式"):
        return "目前不支援此專案格式，請重新選擇相容的 Phase6 專案。"
    return "專案資料未通過驗證，請核對來源並重新選擇有效的原始存檔；必要時查看診斷紀錄。"


def open_phase6_project(self):
        """把完整專案載入 committed 主 GUI，不強制開啟 3D。"""
        path = filedialog.askopenfilename(
            parent=self.root, title="開啟專案：Phase6",
            filetypes=[("Phase6 折彎專案", f"*{PHASE6_PROJECT_EXTENSION}"), ("所有檔案", "*.*")],
        )
        if not path:
            return None
        try:
            self.load_phase6_project(path, open_designer=False)
            return str(Path(path))
        except Exception as exc:
            messagebox.showerror("讀檔失敗", project_load_error_text(exc), parent=self.root)
            return None

def _discard_previous_project_designer_caches(designer):
        """Retire prior .p6fold scenes, not the immutable DXF source cache."""
        if designer is None:
            return
        composition = getattr(designer, "_phase6_composition_owner", None)
        if composition is not None:
            for name in (
                "_receiving_bay_preview_cache",
                "_receiving_bay_virtual_preview_cache",
                "_receiving_raw_divider_history",
                "_receiving_raw_inner_door_frame_history",
                "_receiving_raw_inner_door_panel_history",
            ):
                cache = getattr(composition, name, None)
                clear = getattr(cache, "clear", None)
                if callable(clear):
                    clear()
        owner = getattr(designer, "_derived_cache_owner", None)
        if owner is not None:
            owner.invalidate("family-structure")
        manufacturing = getattr(designer, "_phase6_manufacturing_cache_service", None)
        if manufacturing is not None:
            manufacturing.clear()


def load_phase6_project(self, path, *, open_designer=True):
        """載入 .p6fold 專案，並可選擇進入其保存的 3D 板件。"""
        previous_designer = getattr(self, "fold_designer_app", None)
        payload, committed = self.project_controller.load(path)
        from ae_engine import manufacturing_api
        if manufacturing_api.is_wire_pull_project_snapshot(committed):
            if not getattr(self, "_phase6_primary_workspace", False):
                raise ValueError("WIRE_PULL_PRIMARY_WORKSPACE_REQUIRED")
            _adopt_primary_source(self, committed, path)
            return self.fold_designer_app if open_designer else payload
        _leave_primary_source(self, capture=False)
        from gui_modules.application.fold_designer_snapshot_projection import corner_source_scope
        self._phase6_committed_corner_scope = corner_source_scope(self)
        snapshot = self._apply_phase6_project_snapshot(committed)
        # A reused Designer's geometry cache is scoped to the *previous*
        # project. Only clear after the new canonical load succeeds.
        _discard_previous_project_designer_caches(previous_designer)
        if not open_designer:
            # Any still-open Designer must follow the newly loaded project.
            # Otherwise it retains the old load epoch and its next presence
            # publication is rejected by the host's stale-source guard.
            window = getattr(self, "fold_designer_window", None)
            if previous_designer is None or window is None or not window.winfo_exists():
                return payload
            designer = previous_designer
        else:
            designer = self.open_original_fold_designer()
        from ae_engine import manufacturing_api
        workspace = getattr(designer, "designer_workspace", None)
        if (designer is previous_designer
                and callable(getattr(workspace, "replace_receiving_snapshot", None))):
            # Reuse the existing workspace owner for every saved project, not
            # just Receiving or Quantity with physical markings. The host has
            # already restored the validated project Settings, so seed that
            # same state before the Designer can publish its old settings.
            import fold_designer_bridge as bridge
            from gui_modules.application.fold_designer_composition_receiving import _apply_mode_snapshot
            previous_guard = designer._phase6_baseline_guard
            designer._phase6_baseline_guard = True
            try:
                designer.baseline_model_var.set(snapshot["model"])
                designer._phase6_baseline_last_model = snapshot["model"]
            finally:
                designer._phase6_baseline_guard = previous_guard
            project_settings = self.settings_service.snapshot().as_dict()
            # Transport the same legacy Settings fallbacks used by the host
            # load. Explicit saved root values still take precedence.
            snapshot = {**project_settings, **snapshot}
            # The host's existing legacy migration has already resolved the
            # Box Fold. Reuse that canonical profile rather than rebuilding a
            # partial legacy payload with missing scalar Fold inputs.
            if snapshot.get("box_body_profile") is None:
                snapshot = {**snapshot, "box_body_profile": self.workspace_controller.box_body_profile()}
            # The hydration call publishes its validated live state before
            # returning. Rebind this same Designer to the new load epoch
            # before that publication, not after it has already been rejected.
            previous_scope = getattr(designer, "_phase6_corner_source_scope", None)
            designer._phase6_corner_source_scope = corner_source_scope(self)
            try:
                _apply_mode_snapshot(
                    bridge._phase6_composition(designer), vars(bridge), snapshot,
                    project_settings=project_settings,
                )
            except Exception:
                designer._phase6_corner_source_scope = previous_scope
                raise
            designer._refresh_part_buttons()
            designer._phase6_current_project_path = str(Path(path))

        # #1503 real Windows saved v3: the authoritative project's original
        # Receiving BasePlate mapping is persisted in .p6fold but the newly
        # created designer initially projects only visible UI knobs and loses
        # this source. Restore its original mapping into the effective
        # designer snapshot BEFORE any assembly geometry is consumed.
        # No new data or missing BasePlate is invented; source CSV and
        # manufacturing checks still have to prove the part independently.
        effective = getattr(designer, "_phase6_input_snapshot", None)
        reload_plan = manufacturing_api.project_operator_receiving_base_plate_reload(
            snapshot, effective if isinstance(effective, dict) else {},
        )
        if reload_plan["restore"] and isinstance(effective, dict):
            from copy import deepcopy
            effective["receiving_base_plate"] = deepcopy(
                reload_plan["saved_base_plate"]
            )
        # The Engine verified physical source only controls whether the GUI
        # refreshes its part selector, not manufacturing certification.
        if (isinstance(effective, dict)
                and reload_plan["refresh_derived_navigation"]):
            import fold_designer_bridge as bridge
            bridge._phase6_sync_authoritative_derived_parts(designer)
            designer._refresh_part_buttons()
        active = snapshot.get("active_part") or (snapshot.get("workspace") or {}).get("active_part")
        if active in getattr(designer, "available_parts", ()):
            designer.activate_part(active)
        return designer if open_designer else payload


def _source_workspace_view(snapshot):
    """One existing saved-source view route, including the authenticated proposal."""
    from ae_engine import manufacturing_api as api
    if snapshot.get('wire_pull_standard', {}).get('version') == 29:
        proposal, result, _, dimensions = api.project_wire_pull_opposed_right_seal_manufacturing_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') == 28:
        proposal, result, _, dimensions = api.project_wire_pull_opposed_right_seal_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') == 30:
        proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_l_primary_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') == 32:
        proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_flat_primary_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') == 33:
        proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_flat_manufacturing_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') == 31:
        proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_l_manufacturing_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') == 26:
        proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_manufacturing_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') == 25:
        proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') in (23, 24):
        proposal, result, _, dimensions = api.project_wire_pull_dual_endcap_fastener_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') in (16, 20):
        proposal, check = api.project_wire_pull_head_tail_flat_cover_source(snapshot)
        result = api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=snapshot),
        )
        return proposal, result, (*check.preview_envelope_dimensions, proposal.spec.thickness)
    if snapshot.get('wire_pull_standard', {}).get('version') == 35:
        proposal, result, _, dimensions = api.project_wire_pull_left_folded_cover_manufacturing_workspace(snapshot)
        return proposal, result, dimensions
    if snapshot.get('wire_pull_standard', {}).get('version') in (8, 34):
        proposal, result, _ = api.project_wire_pull_folded_cover_check_view(snapshot)
    elif snapshot.get('wire_pull_standard', {}).get('version') == 10:
        proposal, result, _, _ = api.project_wire_pull_head_rear_corner_check_view(snapshot)
    elif snapshot.get('wire_pull_standard', {}).get('version') == 39:
        proposal, result, _ = api.project_wire_pull_right_full_pairs_workspace(snapshot)
    elif snapshot.get('wire_pull_standard', {}).get('version') == 38:
        proposal, result, _ = api.project_wire_pull_right_shared_corners_workspace(snapshot)
    elif snapshot.get('wire_pull_standard', {}).get('version') == 37:
        proposal, result, _ = api.project_wire_pull_right_shared_strip_check_source(snapshot)
    elif snapshot.get('wire_pull_standard', {}).get('version') == 36:
        proposal, result, _, _ = api.project_wire_pull_tail_rear_corner_check_view(snapshot)
    elif snapshot.get('wire_pull_standard', {}).get('version') in (11, 40):
        proposal, result, _ = api.project_wire_pull_left_shared_opening_strip_workspace(snapshot)
    elif snapshot.get('wire_pull_standard', {}).get('version') in (19, 21, 22, 27):
        proposal, result, _, dimensions = api.project_wire_pull_three_independent_covers_workspace(
            snapshot, include_envelope=True,
        )
        return proposal, result, dimensions
    elif snapshot.get('wire_pull_standard', {}).get('version') == 14:
        proposal, result, _ = api.project_wire_pull_left_independent_covers_workspace(snapshot)
    else:
        proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
        result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
    spec = proposal.spec
    return proposal, result, (spec.width, spec.height, spec.depth, spec.thickness)


def _source_view_result(host, snapshot):
    _, result, dimensions = _source_workspace_view(snapshot)
    return result, dimensions


def _set_source_widgets(designer, disabled):
    """Suspend legacy editing controls for a resolved-source-only view.

    The ordinary model selector, part navigator, File and common renderer stay
    in place. Restore exact widget states on the next explicit family switch.
    """
    if not disabled:
        for widget, state in getattr(designer, "_phase6_source_disabled_widgets", ()):
            if widget.winfo_exists():
                widget.state(("disabled",) if state else ("!disabled",))
        designer._phase6_source_disabled_widgets = ()
        return
    if getattr(designer, "_phase6_source_disabled_widgets", ()):
        return
    saved = []
    def disable(widget):
        if widget is None or widget is designer.baseline_model_combo:
            return
        if callable(getattr(widget, "state", None)):
            saved.append((widget, widget.instate(("disabled",))))
            widget.state(("disabled",))
        for child in widget.winfo_children():
            disable(child)
    for name in ("left_global_controls", "part_action_row", "parameter_lock_button",
                 "reset_initial_button", "relief_registry_button", "input_content_host",
                 "settings_center", "assembly_diagnostics_frame"):
        disable(getattr(designer, name, None))
    designer._phase6_source_disabled_widgets = tuple(saved)


def _adopt_primary_source(host, snapshot, path):
    from copy import deepcopy
    from ae_engine import manufacturing_api as api
    import fold_designer_bridge as bridge
    designer = host.fold_designer_app
    # Resolve/validate BEFORE replacing the one project session or view.
    result, dimensions = _source_view_result(host, snapshot)
    if getattr(designer, "_phase6_committed_source_result", None) is None:
        # These are transient old editor buffers, not a second project/session.
        # They are restored only upon explicitly leaving this read-only view.
        designer._phase6_parked_editor = (
            deepcopy(designer._phase6_input_snapshot),
            designer.designer_workspace.snapshot(),
            designer._phase6_baseline_last_model,
        )
    pending = getattr(designer, "_job", None)
    if pending is not None:
        designer.root.after_cancel(pending)
        designer._job = None
    committed, _, _ = host.project_controller.load_wire_pull_preview(path, snapshot=snapshot)
    designer._phase6_committed_source_result = result
    designer._phase6_committed_source_dimensions = dimensions
    designer._phase6_current_project_path = host.project_controller.project_path
    designer._phase6_input_snapshot.clear()
    designer._phase6_input_snapshot.update(deepcopy(committed))
    keys = tuple(part.part_key for part in result.geometry.parts)
    # Same workspace/navigation object; only its view projection changes.
    designer.designer_workspace.replace_receiving_snapshot({
        "model": committed["model"], "existing_parts": keys, "active_part": keys[0],
    })
    designer._phase6_baseline_guard = True
    try:
        designer.baseline_model_var.set(committed["model"])
        designer._phase6_baseline_last_model = committed["model"]
    finally:
        designer._phase6_baseline_guard = False
    _discard_previous_project_designer_caches(designer)
    designer._phase6_3d_display_mode = "assembly"
    designer._refresh_part_buttons()
    _set_source_widgets(designer, True)
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    editor = getattr(designer, "_wire_pull_source_controls", None)
    if editor is None:
        editor = designer._wire_pull_source_controls = WirePullSourceControls(host)
    editor.restore(committed)
    from gui_modules.application.wire_pull_split_controls import WirePullSplitControls
    split_editor = getattr(designer, "_wire_pull_split_controls", None)
    if split_editor is None or split_editor.source_controls is not editor:
        if split_editor is not None:
            split_editor.close()
        split_editor = designer._wire_pull_split_controls = WirePullSplitControls(host, editor)
    split_editor.restore(committed)
    from gui_modules.application.wire_pull_mixed_body_pairs_controls import WirePullMixedBodyPairsControls
    pair_editor = getattr(designer, "_wire_pull_mixed_body_pairs_controls", None)
    if pair_editor is None or pair_editor.source_controls is not editor:
        if pair_editor is not None:
            pair_editor.close()
        pair_editor = designer._wire_pull_mixed_body_pairs_controls = WirePullMixedBodyPairsControls(host, editor)
    pair_editor.restore(committed)
    bridge._phase6_show_assembly(designer)
    return designer


def _leave_primary_source(host, *, capture):
    designer = getattr(host, "fold_designer_app", None)
    if getattr(designer, "_phase6_committed_source_result", None) is None:
        return False
    from copy import deepcopy
    import fold_designer_bridge as bridge
    source, workspace, old_model = designer._phase6_parked_editor
    editor = getattr(designer, "_wire_pull_source_controls", None)
    split_editor = getattr(designer, "_wire_pull_split_controls", None)
    pair_editor = getattr(designer, "_wire_pull_mixed_body_pairs_controls", None)
    if pair_editor is not None:
        pair_editor.close()
        designer._wire_pull_mixed_body_pairs_controls = None
    if split_editor is not None:
        split_editor.close()
        designer._wire_pull_split_controls = None
    if editor is not None:
        editor.close()
        designer._wire_pull_source_controls = None
    designer._phase6_committed_source_result = None
    designer._phase6_committed_source_dimensions = None
    designer._phase6_parked_editor = None
    bend_ui = getattr(designer, "bend_ui", None)
    if callable(getattr(bend_ui, "set_wire_pull_part_mode", None)):
        bend_ui.set_wire_pull_part_mode(False)
    designer._phase6_input_snapshot.clear()
    designer._phase6_input_snapshot.update(deepcopy(source))
    designer.designer_workspace.replace_receiving_snapshot({**workspace, "model": old_model})
    designer._phase6_baseline_guard = True
    try:
        designer.baseline_model_var.set(old_model)
        designer._phase6_baseline_last_model = old_model
    finally:
        designer._phase6_baseline_guard = False
    _set_source_widgets(designer, False)
    _discard_previous_project_designer_caches(designer)
    designer._phase6_3d_display_mode = "assembly"
    if capture:
        host.project_controller.set_project_path(None)
        designer._phase6_current_project_path = None
        host.project_controller.capture_committed(host._compose_phase6_project_snapshot_from_main_gui())
    designer._refresh_part_buttons()
    return True


def select_primary_source_family(host, model):
    """Intercept only source-backed model entry/exit at the existing selector."""
    from ae_engine import manufacturing_api as api
    designer = host.fold_designer_app
    active = getattr(designer, "_phase6_committed_source_result", None) is not None
    if model != "拉線箱":
        if not active:
            return False
        _leave_primary_source(host, capture=True)
        # Let the existing legacy transition own the requested target family.
        if model != designer.baseline_model_var.get():
            # This is already inside the Tk variable trace. Do not rely on
            # recursive trace delivery; the original callback continues.
            designer.baseline_model_var.set(model)
            return False
        import fold_designer_bridge as bridge
        bridge._phase6_show_assembly(designer)
        return True
    if active:
        return True
    previous_model = designer._phase6_baseline_last_model
    try:
        box = api.normalize_operator_live_box_dimensions(designer._phase6_box_whd)
        t = api.normalize_operator_source_dimension(designer._settings_values["t"], field="t")
        spec = api.WirePullBoxSpec(box["w"], box["h"], box["d"], t)
        proposal = api.propose_wire_pull_holes(spec, api.wire_pull_new_project_hole_options())
        snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
        _adopt_primary_source(host, snapshot, None)
    except (ValueError, TypeError) as exc:
        designer._phase6_baseline_guard = True
        try:
            designer.baseline_model_var.set(previous_model)
        finally:
            designer._phase6_baseline_guard = False
        from gui_modules.application.wire_pull_operator_copy import source_family_error_text
        messagebox.showerror("拉線箱來源未確認", source_family_error_text(exc), parent=host.root)
    return True
