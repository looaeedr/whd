# -*- coding: utf-8 -*-
"""Application compatibility orchestration for the Phase6 Part Session.

Phase6PartSessionOwner owns activation/save sequencing and compatibility effect
ordering only. Navigation/workspace identity, project persistence, update
scheduling, rendering and Settings semantics remain with their existing
canonical owners. Manufacturing formula ownership remains in the existing
canonical modules; geometry and DXF truth stay outside this owner. The Bridge
keeps narrow compatibility delegates.
"""
from __future__ import annotations

from typing import Any
from collections.abc import Mapping
from .receiving_inner_door_hole_editor import sync_inner_door_hole_editor_button


def _activation_profiles_from_authoritative_source(key, snapshot, stored, defaults):
    """Compatibility facade; Engine owns physical BasePlate activation."""
    from ae_engine import manufacturing_api
    return manufacturing_api.project_operator_part_activation_profiles(
        key, snapshot, stored, defaults,
    )



class Phase6PartSessionOwner:
    """Own application-level part activation/save compatibility orchestration."""

    def __init__(self):
        self.app = None

    def bind_application(self, host: Any):
        self.app = host
        return self

    def refresh_tail_reselection_after_publication(self, revision_before, render):
        """Rebuild only an open recovery page captured before live publication."""
        app = self.app
        if (getattr(app, "_phase6_sync_revision", None) == revision_before
                or not getattr(app, "_phase6_parameters_unlocked", False)
                or getattr(getattr(app, "designer_workspace", None), "active_part", None) != "tail"):
            return
        panel = getattr(app, "settings_panel", None)
        page = getattr(panel, "page_cache", {}).get("tail", {})
        extension = page.get("extension_state", {})
        left = extension.get("tail_lower_v_first_bottom_left_var")
        right = extension.get("tail_lower_v_first_bottom_right_var")
        recovery = getattr(left, "_phase6_first_bend_reselection", None)
        if recovery is not None and recovery is getattr(right, "_phase6_first_bend_reselection", None):
            render("tail")


    def save_current_part(self, notify=True):
        app = self.app

        bridge = __import__('fold_designer_bridge')
        if getattr(app, "_phase6_committed_source_result", None) is not None:
            return
        if app.designer_workspace.switching:
            return
        key = app.designer_workspace.active_part
        if not key:
            return
        # A Receiving Set/Bay W/H/D edit is already committed by the current
        # live Box authority.  A later thickness/FW Settings flush refreshes
        # header controls from the *saved* defaults, which can still say
        # W800/D350 after the user committed W820/D360.  Never save those
        # stale header values or fold-profile dimensions over the live Bay.
        # Keep the ordinary Part save and physical CUTTING validation intact.
        receiving_settings_whd = (
            bridge.manufacturing_api.project_operator_receiving_settings_live_dimensions(
                app._phase6_input_snapshot,
                getattr(app, "_phase6_box_whd", None),
                applying_settings=bool(getattr(app, "_phase6_applying_settings", False)),
            )
        )
        if receiving_settings_whd is not None:
            previous_guard = getattr(app, "_phase6_settings_guard", False)
            app._phase6_settings_guard = True
            try:
                for axis, dimension in receiving_settings_whd.items():
                    variable = getattr(app, "v_" + axis)
                    if str(variable.get()) != str(dimension):
                        variable.set(str(dimension))
            finally:
                app._phase6_settings_guard = previous_guard
        try:
            app.bend_ui.save()
        except Exception:
            return
        custom_spec = app.designer_workspace.custom_part(key)
        if custom_spec is not None:
            snapshot = {**app._phase6_input_snapshot, **app.designer_workspace.snapshot()}
            snapshot["t"] = getattr(app, "_settings_values", {}).get(
                "t", snapshot.get("t", 2.0)
            )
            profiles = bridge.manufacturing_api.project_operator_custom_fold_save_profiles(
                snapshot, key, app.state.profiles,
            )
            app.designer_workspace.stash_profiles(key, profiles)
            return
        bridge._phase6_replace_mapping(
            app, '_phase6_box_whd',
            bridge.manufacturing_api.project_operator_part_session_source_dimensions(
                app._phase6_input_snapshot,
                {axis: getattr(app, 'v_' + axis).get() for axis in ('w', 'h', 'd')},
            ),
        )
        if bridge._phase6_is_box_body_physical_piece_key(key):
            profiles = {'X': bridge.clone_profile(app.state.profiles.get('X', [])), 'Y': bridge.clone_profile(app.state.profiles.get('Y', []))}
            if bridge._phase6_is_side_back_editable_piece_key(key):
                bridge._phase6_commit_box_body_physical_piece_profile(app, key, profiles, notify=notify)
            else:
                app.designer_workspace.stash_profiles(key, profiles)
            return
        if bridge._phase6_is_derived_physical_part_key(key):
            bridge._phase6_sync_authoritative_derived_parts(app)
            return
        if key == 'box_body':
            if getattr(app, '_phase6_sync_ready', False):
                app._sync_dwd_with_top_whd()
            values = bridge.read_box_body_profile(app.state.profiles_vault['箱身'], app._phase6_input_snapshot)
            values['h'] = app._phase6_box_whd['h']
            if receiving_settings_whd is not None:
                # The legacy fold editor can still report previous-box W/D.
                # Only the *already committed* live Receiving dimensions may
                # replace them during a Settings-only Part save.
                values.update(receiving_settings_whd)
            quantity_dimensions = (
                bridge.manufacturing_api.project_operator_quantity_box_dimensions(
                    app._phase6_input_snapshot,
                )
            )
            if quantity_dimensions is not None:
                values.update(quantity_dimensions)
            bridge._phase6_store_editor_values(app, values, notify=notify)
            app._phase6_input_snapshot['endcap_fw'] = bridge.deepcopy(app._phase6_endcap_fw_state)
            bridge._phase6_rebuild_linked_endcaps(app)
            return
        if key == 'base_plate':
            physical = bridge.manufacturing_api.project_operator_receiving_base_plate_save_profiles(
                app._phase6_input_snapshot, key,
            )
            if physical is not None:
                # Save exact source-owned physical folds; never reuse a stale
                # generic editor buffer as an NFB manufactured sheet.
                app.designer_workspace.stash_profiles(key, physical)
                return
        profiles = {'X': bridge.clone_profile(app.state.profiles.get('X', [])), 'Y': bridge.clone_profile(app.state.profiles.get('Y', []))}
        # Head/Tail profile state is staged only after Engine accepts its
        # physical FW source; no invalid Fold can persist as a saved sheet.
        if key not in bridge.ENDCAP_FW_PARTS:
            app.designer_workspace.stash_profiles(key, profiles)
        if key in bridge.ENDCAP_FW_PARTS:
            x = {str(seg.get('phase6_key')): seg for seg in profiles.get('X', ()) if seg.get('phase6_key')}
            y = {str(seg.get('phase6_key')): seg for seg in profiles.get('Y', ()) if seg.get('phase6_key')}
            required_x = {'yl1', 'endcap_w_core', 'yr1'}
            flat_x = len(profiles.get('X', ())) == 1 and profiles['X'][0].get('phase6_key') == 'endcap_w_flat'
            if not required_x.issubset(x) and (not flat_x):
                raise ValueError('封頭/封尾 X 折彎資料不完整')
            canonical_y_keys = {'ytop1', 'fw', 'endcap_d_core', 'ybottom1'}
            if canonical_y_keys.issubset(y):
                values = bridge.read_endcap_xy_profiles(profiles, app._phase6_input_snapshot)
                values.pop('fw', None)
            else:
                values = {} if flat_x else {'yl1': bridge._ui_len(x['yl1'].get('len')), 'yr1': bridge._ui_len(x['yr1'].get('len'))}
            quantity_dimensions = (
                bridge.manufacturing_api.project_operator_quantity_box_dimensions(
                    app._phase6_input_snapshot,
                )
            )
            if quantity_dimensions is not None:
                values.update(quantity_dimensions)
            # Verify every changed physical outside dimension before writing
            # project state. No rounding/abs or Quantity-string GUI branches.
            endcap_dimensions = {
                axis: bridge.manufacturing_api.normalize_operator_source_dimension(
                    values[axis], field=axis,
                )
                for axis in ('w', 'd') if axis in values
            }
            # Source and original Head/Tail four-state transition stay inside
            # the public Engine; malformed len/ui_len_add/box FW cannot cause
            # a partial FW-state or saved profile update.
            bridge.manufacturing_api.commit_operator_endcap_fw_profile_save(
                app._phase6_input_snapshot, app._phase6_endcap_fw_state,
                key, y.get('fw'),
            )
            app.designer_workspace.stash_profiles(key, profiles)
            app._phase6_input_snapshot['endcap_fw'] = bridge.deepcopy(
                app._phase6_endcap_fw_state
            )
            bridge._phase6_store_editor_values(app, values, notify=notify)
            app._phase6_box_whd.update(endcap_dimensions)
            w_text = str(app._phase6_box_whd['w'])
            d_text = str(app._phase6_box_whd['d'])
            if app.v_w.get() != w_text:
                app.v_w.set(w_text)
            if app.v_d.get() != d_text:
                app.v_d.set(d_text)
            bridge._phase6_rebuild_linked_endcaps(app)
            legacy = bridge.build_endcap_profile(app._phase6_input_snapshot)
            app.state.profiles_vault['封頭'] = bridge.clone_profile(legacy)
            app.state.profiles_vault['封尾'] = bridge.clone_profile(legacy)
        else:
            bridge._phase6_store_editor_values(app, bridge.read_standard_part_profiles(key, profiles, app._phase6_input_snapshot), notify=notify)

    def activate_part(self, key, initial=False):
        app = self.app

        bridge = __import__('fold_designer_bridge')
        navigation = bridge._phase6_workspace_navigation(app)
        if not navigation.has_part(key):
            return
        if getattr(app, "_phase6_committed_source_result", None) is not None:
            navigation.set_active_part(key)
            navigation.set_selected_part(key)
            # P1 source-backed sheets keep the existing shared Fold editor and
            # the same Engine-resolved physical part in 3D. Corner Data remains
            # available through its explicit view, not as a substitute for
            # the selected part's dimensions.
            source_controls = getattr(app, "_wire_pull_source_controls", None)
            if source_controls is not None:
                return source_controls.activate_part(key)
            bridge._phase6_show_corner_data(app)
            return bridge._phase6_select_corner_data_part(app, key)
        bend_ui = getattr(app, "bend_ui", None)
        if callable(getattr(bend_ui, "set_wire_pull_part_mode", None)):
            bend_ui.set_wire_pull_part_mode(False)
        from gui_modules.application.custom_part_controls import build_custom_part_editor
        custom = getattr(app.designer_workspace, "custom_part", lambda _: None)(key)
        custom_frame = getattr(app, "_custom_part_editor", None)
        if custom is not None:
            sync_inner_door_hole_editor_button(app, None)
            before_signature=bridge._phase6_manufacturing_state_signature(app)
            plan = navigation.plan_activation(key, initial=initial, leaving_non_single_view=True)
            if plan.save_outgoing:
                self.save_current_part()
            pending = getattr(app, "_job", None)
            if pending:
                app.root.after_cancel(pending)
                app._job = None
            bridge._phase6_clear_navigation_residue(app)
            bridge._phase6_hide_corner_data_canvas(app)
            navigation.begin_activation(plan)
            navigation.finish_activation()
            app._phase6_3d_display_mode = "single"
            if custom_frame is not None:
                custom_frame.destroy()
            for name in ("input_content_host", "assembly_parts_panel", "corner_data_panel", "settings_center"):
                widget = getattr(app, name, None)
                if widget is not None and widget.winfo_manager():
                    widget.pack_forget()
            def install_profiles(reset=False):
                snapshot={**app._phase6_input_snapshot,**app.designer_workspace.snapshot()}
                profiles=None if reset else app.designer_workspace.profiles_for(key)
                profiles=profiles or bridge.manufacturing_api.build_custom_part_profiles(snapshot,key)
                app.designer_workspace.stash_profiles(key,profiles)
                app.state.profiles.update({axis:bridge.clone_profile(profiles[axis]) for axis in ("X","Y")})
                app.state.struct_mode="standard"
                app.state.phase6_fold_ui_profiles=None
                app.state.phase6_fold_ui_tabs=[app.designer_workspace.custom_part(key)["fold_axis"]]
                app.state.active_bend=app.state.phase6_fold_ui_tabs[0]
                app.state.enable_y=True
                app._phase6_input_snapshot["custom_parts"]=app.designer_workspace.snapshot()["custom_parts"]
                app._load_part_holes(key)
                # Custom sheets return from this separate activation path;
                # reconcile here, before any Settings flush or bend save.
                app.bend_ui.activate_standard_part_controls(app.v_mode)
            install_profiles()
            canvas = app.renderer.canvas.get_tk_widget()
            canvas.pack(fill=bridge.original.tk.BOTH,expand=True)
            prior_metadata=dict(custom)
            def changed():
                nonlocal prior_metadata
                before=prior_metadata
                current=app.designer_workspace.custom_part(key)
                geometry_changed=any(current[name]!=before[name] for name in ("fold_axis","transverse_length"))
                app.part_var.set(current["display_name"])
                if geometry_changed:
                    install_profiles(reset=True)
                app._phase6_input_snapshot["custom_parts"]=app.designer_workspace.snapshot()["custom_parts"]
                # The custom catalog already lives in the shared Workspace.
                # Publish the operator's metadata edit directly to that owner
                # rather than relying on the scene/live-sync fast-path to
                # classify a display-name-only change as geometry.
                host = getattr(getattr(app, "_scene_query_callback", None), "__self__", None)
                workspace_owner = getattr(host, "workspace_controller", None)
                if workspace_owner is not None:
                    workspace_owner.update_custom_part_metadata(
                        key,
                        **{field: current[field] for field in (
                            "display_name", "fold_axis",
                            "transverse_length", "per_box_count",
                        )},
                    )
                prior_metadata=dict(current)
                app._refresh_part_buttons()
                if geometry_changed:
                    app.submit_update_intent("geometry",commit=True)
                else:
                    bridge._phase6_publish_live_state(app,force=True)
            def holes():
                host=getattr(app._scene_query_callback,"__self__",None)
                if host is None or not hasattr(host,"_open_unified_hole_editor"):
                    raise ValueError("目前未連接既有 Hole Editor")
                snapshot={**app._phase6_input_snapshot,**app.designer_workspace.snapshot()}
                features=app.designer_workspace.features_for(key)
                spec=bridge.manufacturing_api.custom_part_spec(snapshot,key,profiles=app.designer_workspace.profiles_for(key))
                surface,width,height,guide=bridge.manufacturing_api.custom_fold_feature_context(spec)
                def commit():
                    app.designer_workspace.stash_features(key,features)
                    app._load_part_holes(key)
                    app.submit_update_intent("geometry",commit=True)
                win=host._open_unified_hole_editor(key,app.designer_workspace.custom_part(key)["display_name"],
                    surface,width,height,reference_guide=guide,feature_list_override=features,
                    sync_callback=commit)
                return win or getattr(host,"last_unified_hole_editor",None)
            frame = build_custom_part_editor(canvas.master,descriptor=custom,
                update_part=lambda **values:navigation.update_custom_part(key,**values),
                on_changed=changed,open_holes=holes)
            frame.pack(fill=bridge.original.tk.X,before=canvas)
            app._custom_part_editor=frame
            app.part_var.set(custom["display_name"])
            app._refresh_part_buttons()
            app.remove_part_button.configure(state="normal")
            after_signature=bridge._phase6_manufacturing_state_signature(app)
            app.submit_update_intent("display" if before_signature==after_signature else "geometry",commit=True)
            return
        if custom_frame is not None:
            custom_frame.destroy()
            app._custom_part_editor = None
        bridge._phase6_clear_navigation_residue(app)
        bridge._phase6_hide_corner_data_canvas(app)
        if bridge._phase6_is_box_body_physical_piece_key(key):
            app._phase6_box_body_active_piece_key = str(key)
        before_signature = None
        if not initial:
            try:
                before_signature = bridge._phase6_manufacturing_state_signature(app)
            except Exception:
                before_signature = None
        was_non_single = str(getattr(app, '_phase6_3d_display_mode', 'single') or 'single') != 'single'
        plan = navigation.plan_activation(key, initial=initial, leaving_non_single_view=was_non_single)
        if not initial:
            app._phase6_3d_display_mode = 'single'
            diagnostics = getattr(app, 'assembly_diagnostics_frame', None)
            if diagnostics is not None and diagnostics.winfo_manager():
                diagnostics.pack_forget()
        if not initial and getattr(app, '_phase6_pending_settings', None):
            app.flush_pending_settings()
        if plan.noop:
            sync_inner_door_hole_editor_button(app, key)
            return
        pending = getattr(app, '_job', None)
        if pending:
            try:
                app.root.after_cancel(pending)
            except Exception:
                pass
            app._job = None
        # Leaving the 3D Assembly is a pure view navigation: its BoxBody
        # fold editor is not active. In Receiving Set/Bay mode the displayed
        # legacy BoxBody W/H/D can differ from the authoritative selected Bay.
        # Saving that hidden editor on a display-only switch rewrites the
        # working Bay dimensions, linked Head/Tail and base-plate profiles,
        # then invalidates the certified Divider CROSS. Any pending settings
        # above have already been committed through their own authority.
        # UI supplies raw operator data; Engine decides whether this navigation
        # can safely suppress an outgoing physical-state save.
        previous_part = str(getattr(plan, "previous_active", "") or "")
        endcap_outgoing = bool(plan.save_outgoing and previous_part in {"head", "tail"})
        operator_dimensions = None
        if endcap_outgoing:
            try:
                operator_dimensions = {
                    axis: getattr(app, "v_" + axis).get()
                    for axis in ("w", "h", "d")
                }
            except (TypeError, ValueError, KeyError, AttributeError):
                # Failed reads are not evidence that the editor is unchanged.
                pass
        skip_source_save = bridge.manufacturing_api.can_skip_operator_receiving_part_save(
            getattr(app, "_phase6_input_snapshot", {}) or {},
            previous_active=previous_part,
            save_outgoing=plan.save_outgoing,
            was_non_single=was_non_single,
            stored_profiles=(
                app.designer_workspace.profiles_for(previous_part, {}) or {}
            ) if endcap_outgoing else None,
            live_profiles=getattr(app.state, "profiles", None) if endcap_outgoing else None,
            live_dimensions=operator_dimensions,
            committed_dimensions=getattr(app, "_phase6_box_whd", None),
        )
        if plan.save_outgoing and not skip_source_save:
            self.save_current_part()
            pending = getattr(app, '_job', None)
            if pending:
                try:
                    app.root.after_cancel(pending)
                except Exception:
                    pass
                app._job = None
        bridge._phase6_mount_shared_content(app, 'single')
        canvas_widget = app.renderer.canvas.get_tk_widget()
        navigation.begin_activation(plan)
        try:
            bridge._navigation_view_project_active_part_selector(app, key=key, label=bridge._phase6_part_label('box_body') if bridge._phase6_is_box_body_physical_piece_key(key) else bridge._phase6_part_label(key), removable=key != 'box_body' and (not bridge._phase6_is_derived_physical_part_key(key)), refresh_part_button_states=getattr(app, '_refresh_part_button_states', None))
            if key == 'box_body':
                app.state.phase6_fold_ui_profiles = {'X': app.state.profiles_vault['箱身']}
                app.state.phase6_fold_ui_tabs = ['X']
                app.state.phase6_fold_ui_vault_key = '箱身'
                app.state.struct_mode = 'vault'
                app.state.active_bend = 'X'
                target_mode = 'vault'
            else:
                app.state.phase6_fold_ui_profiles = None
                app.state.phase6_fold_ui_vault_key = None
                if key in {'head', 'tail'}:
                    default_profiles = bridge.build_endcap_xy_profiles(app._phase6_input_snapshot, part_key=key)
                elif bridge._phase6_is_derived_physical_part_key(key):
                    default_profiles = app.designer_workspace.profiles_for(key, {}) or {}
                else:
                    default_profiles = bridge.build_standard_part_profiles(app._phase6_input_snapshot, key)
                profiles, source_refresh = _activation_profiles_from_authoritative_source(
                    key, app._phase6_input_snapshot,
                    app.designer_workspace.profiles_for(key), default_profiles,
                )
                if source_refresh:
                    navigation.stash_profiles(key, profiles)
                app.state.profiles['X'] = bridge.clone_profile(profiles.get('X', []))
                app.state.profiles['Y'] = bridge.clone_profile(profiles.get('Y', []))
                app.state.phase6_fold_ui_tabs = bridge._phase6_fold_tabs_for_part(app._phase6_input_snapshot, key)
                app.state.struct_mode = 'standard'
                app.state.active_bend = app.state.phase6_fold_ui_tabs[0] if app.state.phase6_fold_ui_tabs else 'X'
                app.state.enable_y = bool(app.state.profiles['Y'])
                if bool(app.v_ey.get()) != app.state.enable_y:
                    app.v_ey.set(app.state.enable_y)
                target_mode = 'standard'
            if app.v_mode.get() != target_mode:
                app.v_mode.set(target_mode)
            elif target_mode == 'standard' and app.state.phase6_fold_ui_tabs is None and (list(getattr(app.bend_ui, 'tabs', ())) == ['X', 'Y']):
                try:
                    if app.bend_ui.nb.index('current') != 0:
                        app.bend_ui.nb.select(0)
                except Exception:
                    pass
                app.bend_ui.refresh_active_profile()
            else:
                app.bend_ui.rebuild_tabs()
            for var, value in ((app.v_w, app._phase6_box_whd['w']), (app.v_h, app._phase6_box_whd['h']), (app.v_d, app._phase6_box_whd['d'])):
                text = str(value)
                if var.get() != text:
                    var.set(text)
            app._load_part_holes(key)
        finally:
            navigation.finish_activation()
        bridge._navigation_view_finalize_single_part_layout(app, settings_context='box_body' if bridge._phase6_is_box_body_physical_piece_key(key) else key, render_settings_context=lambda context: bridge._phase6_render_settings_context(app, context), pack_right_panel=lambda widget: bridge._phase6_pack_right_panel_above_canvas(app, widget), render_active_drawing_edge_controls=lambda: bridge._phase6_render_active_drawing_edge_controls(app), tk_both=bridge.original.tk.BOTH)
        sync_inner_door_hole_editor_button(app, key)
        try:
            after_signature = bridge._phase6_manufacturing_state_signature(app)
        except Exception:
            after_signature = None
        reason = 'display' if not initial and before_signature is not None and (before_signature == after_signature) else 'geometry'
        revision_before = getattr(app, "_phase6_sync_revision", None)
        submit = getattr(app, 'submit_update_intent', None)
        if callable(submit):
            submit(reason, commit=True)
        else:
            app.do_update()
        self.refresh_tail_reselection_after_publication(
            revision_before,
            lambda context: bridge._phase6_render_settings_context(app, context),
        )
        bridge._phase6_refresh_persistent_structure_controls(app)
        bridge._phase6_refresh_box_body_piece_selector(app)
        bridge._phase6_refresh_receiving_set_bay_control(app)
        bridge._phase6_refresh_back_panel_mode_control(app)
        bridge._phase6_refresh_content_switch(app)
