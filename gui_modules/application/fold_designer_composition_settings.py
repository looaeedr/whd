"""Phase6 Fold Designer composition settings implementation.

Extracted mechanically from fold_designer_adapter; public composition methods remain thin routes.
"""
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
import tkinter as tk
from ae_engine import manufacturing_api
from ae_engine.sheetmetal_geometry import CornerTypeId
from phase6_fold_profiles import formed_box_body_fw_widths
from phase6_endcap_semantics import (
    normalize_endcap_fw_state,
    ASSEMBLY_TYPE_LABELS,
    assembly_intent_value,
    normalize_endcap_bottom_wrap_state,
)
from phase6_settings_center import UI_TEXT_SIZE_LABELS
from phase6_settings_service import Phase6SettingsTransactionService
from phase6_sync_envelope import (
    materialize_sync_value,
    plan_live_sync_envelope,
)
from phase6_settings_contracts import SettingsStateSnapshot
from phase6_settings_transaction_controller import Phase6SettingsTransactionController
from phase6_project_controller import Phase6ProjectController
from phase6_workspace_navigation_controller import Phase6WorkspaceNavigationController
from phase6_registry_diagnostics_controller import Phase6RegistryDiagnosticsController
from phase6_registry_diagnostics_panel import (
    Phase6RegistryDiagnosticsPanel,
    registry_present_token,
    registry_formula_display,
    registry_formula_raw,
    registry_preconditions_display,
    registry_preconditions_raw,
    registry_source_display,
    registry_source_raw,
)
from phase6_settings_panel import Phase6SettingsPanel
from phase6_workspace_shell import (
    WorkspaceShellActions,
    WorkspaceShellOwner,
    WorkspaceShellState,
    toggle_fullscreen as workspace_shell_toggle_fullscreen,
)
from phase6_box_body_structure import BoxBodyStructureType
from whd_theme import WHD_THEME
from phase6_final_scene_contracts import (
    AssemblyScenePart,
    AssemblySceneRenderData,
    FinalSceneDependencies,
    FinalSceneViewRequest,
)
from phase6_final_scene_renderer import Phase6FinalSceneRenderer
from phase6_corner_data_view_adapter import Phase6CornerDataViewAdapter
from phase6_assembly_panel import Phase6AssemblyPanel
from phase6_manufacturing_adapter import operator_finished_dimensions_for_app
from phase6_final_scene_view import Phase6FinalSceneViewAdapter
from gui_modules.application.state_sync import Phase6DerivedCacheOwner
from phase6_derived_part_projection import (
    DerivedPartRequestAssemblyInput,
    build_derived_part_projection_request,
    build_derived_part_sync_plan,
)
from gui_modules.runtime_error_log import write_runtime_exception
from gui_modules.application.fold_designer_settings_coordinator import (
    Phase6FoldDesignerSettingsCoordinator,
    Phase6SettingsApplicationPorts,
)
from gui_modules.parts.panels.divider import collect_divider_input
from gui_modules.parts.panels.door import collect_door_input
from gui_modules.parts.panels.indicator_box import collect_indicator_box_input
from gui_modules.parts.panels.multipart import collect_multipart_input
from gui_modules.application.fold_designer_manufacturing_projection import (
    _fold_designer_secondary_scene_rows,
    _query_fold_designer_baseline_data,
    _apply_cabinet_family_endcap_policy,
    _fold_designer_corner_policy_from_payload,
    _authoritative_render_data,
    _require_verified_baseline_sources_for_manufacturing,
    _export_authoritative_part,
    _query_fold_designer_render_data,
    _payload_topology_context,
    _payload_policy,
    _fold_designer_part_spec_from_payload,
)
from gui_modules.application.fold_designer_snapshot_projection import (
    _snapshot_base_state,
    _snapshot_workspace_state,
    _snapshot_part_dimensions,
    _make_original_fold_designer_snapshot,
)

def settings_context_extension_projection(self, namespace, context):
    """Project Settings context extensions at the existing composition boundary."""
    app = self.app
    required = lambda name: self._required(namespace, name)
    endcap_fw_parts = required("ENDCAP_FW_PARTS")
    global_context = required("GLOBAL_CONTEXT")
    cross_corner_mode = required("CrossCornerMode")

    def endcap_fw_projection(part_key):
        snapshot = dict(getattr(app, "_phase6_input_snapshot", {}) or {})
        snapshot.update(dict(getattr(app, "_settings_values", {}) or {}))
        row = manufacturing_api.project_operator_endcap_fw_controls(
            app._phase6_endcap_fw_state, snapshot.get("fw", 25),
        )[str(part_key)]
        return {
            "follow": row["follow_box"],
            "effective": row["display_fw"],
        }

    def box_structure_projection():
        # Engine owns real split dimensions and Family physical datums;
        # GUI only paints the Settings readback supplied by the API.
        structural = manufacturing_api.project_operator_box_body_structure_settings(
            required("_phase6_box_structure_state")(app),
            required("_phase6_box_structure_w")(app),
            snapshot=getattr(app, "_phase6_input_snapshot", {}) or {},
        )
        active = structural["active_type"]
        mode = structural["mode"]
        piece_values = structural["piece_values"]

        projections = ()
        projection_error = None
        if active is not BoxBodyStructureType.INTEGRAL:
            try:
                render_data = required(
                    "_phase6_box_body_structure_render_data"
                )(app)
                projections = required(
                    "_phase6_box_body_piece_dimension_projections"
                )(render_data)
                active_piece_key = str(
                    getattr(app.designer_workspace, "active_part", "")
                    or ""
                )
                if required(
                    "_phase6_is_box_body_physical_piece_key"
                )(active_piece_key):
                    projections = tuple(
                        row
                        for row in projections
                        if row.part_key == active_piece_key
                    )
            except Exception as exc:
                projection_error = str(exc)

        pieces = []
        for projection in projections:
            part_key = str(projection.part_key)
            spec = piece_values.get(part_key)
            input_spec = None
            if spec is not None:
                field_key, label, value, suffix, state_field = spec
                input_spec = {
                    "field_key": field_key,
                    "label": label,
                    "value": value,
                    "suffix": suffix,
                    "state_field": state_field,
                }
            detail = None
            if active is BoxBodyStructureType.THREE_PIECE_SIDE_BACK_SPLIT:
                if part_key in {
                    "box_body:left_side",
                    "box_body:right_side",
                }:
                    detail = (
                        "成型深度 D："
                        f"{required('_setting_number_text')(required('_phase6_box_structure_d')(app))} mm"
                    )
                elif part_key == "box_body:back":
                    detail = (
                        "成型寬："
                        f"{required('_setting_number_text')(projection.formed_width)} mm"
                    )
            pieces.append(
                {
                    "part_key": part_key,
                    "label": projection.label,
                    "formed_width": projection.formed_width,
                    "formed_height": projection.formed_height,
                    "blank_width": projection.blank_width,
                    "blank_height": projection.blank_height,
                    "input": input_spec,
                    "back_panel_selector": None,
                    "detail": detail,
                }
            )

        advanced_flags = dict(
            getattr(app, "_phase6_box_structure_advanced_open", {}) or {}
        )
        return {
            "active_type": active,
            "mode": mode,
            "pieces": tuple(pieces),
            "projection_error": projection_error,
            "seam_bend": structural["seam_bend"],
            "advanced_open": bool(
                advanced_flags.get(active.value, False)
            ),
            "advanced_fields": structural["advanced_fields"],
        }

    def bottom_wrap_projection(part_key):
        snapshot = dict(
            getattr(app, "_phase6_input_snapshot", {}) or {}
        )
        if (
            str(part_key) not in endcap_fw_parts
            or not manufacturing_api.operator_supports_bottom_wrap_controls(
                snapshot
            )
        ):
            return None
        item = required("resolve_endcap_bottom_wrap")(
            snapshot,
            str(part_key),
            state=getattr(
                app,
                "_phase6_endcap_bottom_wrap_state",
                required("normalize_endcap_bottom_wrap_state")(snapshot),
            ),
        )
        if not bool(item.get("enabled", False)):
            return None
        return {
            "reserve_u": item["reserve_u"],
            "reserve_v": item["reserve_v"],
        }

    def corner_projection(part_key):
        part_key = str(part_key)
        if part_key == global_context or part_key == "box_body":
            return {"mode": "none"}

        fixed_summaries = required("_FIXED_CORNER_SUMMARIES")
        if part_key in {"indicator_box", "indicator_door"}:
            summary = fixed_summaries.get(part_key, "")
            if summary:
                return {"mode": "fixed", "summary": summary}

        type_editable = required("_phase6_corner_type_editable")(
            app, part_key
        )
        params_unlocked = required(
            "_phase6_corner_parameters_unlocked"
        )(app, part_key)
        params_editable = required(
            "_phase6_corner_parameters_editable"
        )(app, part_key)
        if not type_editable and not params_unlocked:
            summary = fixed_summaries.get(part_key, "")
            if summary:
                return {"mode": "fixed", "summary": summary}

        state, pairs = required("_phase6_ensure_corner_part")(
            app, part_key
        )
        type_labels = required("_CORNER_TYPE_LABEL_BY_ID")
        direction_labels = required("_CORNER_DIRECTION_LABEL")
        mode_labels = required("_CORNER_MODE_LABEL")
        pair_rows = []
        for pair_key in ("top", "bottom"):
            if pair_key == "bottom" and bottom_wrap_projection(part_key) is not None:
                # WRAP's own Engine-backed U/V controls are shown separately.
                continue
            targets = (
                (pair_key,)
                if pairs[pair_key]
                else manufacturing_api.project_operator_corner_pair_members(
                    pair_key
                )
            )
            target_rows = []
            for target_key in targets:
                physical = manufacturing_api.project_operator_corner_selection_target(
                    target_key
                )
                selection = required("_phase6_selection_from_raw")(
                    state[physical]
                )
                if (
                    selection.type_id is CornerTypeId.CROSS
                    and selection.cross_mode is cross_corner_mode.RETAIN
                ):
                    direction_options = ("寬", "高")
                elif (
                    selection.type_id is CornerTypeId.CROSS
                    and selection.cross_mode
                    is not cross_corner_mode.STANDARD
                ):
                    direction_options = ("寬＋高", "寬", "高")
                else:
                    direction_options = ()
                direction_label = (
                    direction_labels[selection.direction]
                    if selection.type_id is CornerTypeId.CROSS
                    and selection.cross_mode
                    is not cross_corner_mode.STANDARD
                    else ""
                )
                target_rows.append(
                    {
                        "target_key": target_key,
                        "side_label": (
                            ""
                            if len(targets) <= 1
                            else (
                                "左"
                                if target_key.endswith("left")
                                else "右"
                            )
                        ),
                        "type_label": type_labels[
                            selection.type_id.value
                        ],
                        "type_options": tuple(type_labels.values()),
                        "type_kind": selection.type_id.name,
                        "top_assembly_owned": (
                            part_key in {"head", "tail"}
                            and pair_key == "top"
                        ),
                        "parameter_summary": required(
                            "_phase6_corner_parameter_summary"
                        )(selection),
                        "amount_t": (
                            selection.amount_t
                            if selection.amount_t is not None
                            else 1.0
                        ),
                        "mode_label": (
                            mode_labels[selection.cross_mode]
                            if selection.type_id is CornerTypeId.CROSS
                            and selection.cross_mode is not None
                            else ""
                        ),
                        "mode_kind": (
                            selection.cross_mode.name
                            if selection.type_id is CornerTypeId.CROSS
                            and selection.cross_mode is not None
                            else ""
                        ),
                        "direction_label": direction_label,
                        "direction_options": direction_options,
                        "secondary_retain_t": (
                            selection.secondary_retain_t
                        ),
                        "secondary_depth_t": (
                            selection.secondary_depth_t
                        ),
                    }
                )
            pair_rows.append(
                {
                    "pair_key": pair_key,
                    "label": "上方" if pair_key == "top" else "下方",
                    "same": bool(pairs[pair_key]),
                    "targets": tuple(target_rows),
                }
            )
        return {
            "mode": "editable",
            "type_editable": bool(type_editable),
            "params_unlocked": bool(params_unlocked),
            "params_editable": bool(params_editable),
            "pairs": tuple(pair_rows),
        }

    base_snapshot = dict(getattr(app, "_phase6_input_snapshot", {}) or {})
    # Engine reads the current Family selection, not stale saved baseline.
    model_var=getattr(app,"baseline_model_var",None)
    if model_var is not None:
        base_snapshot["model"]=str(model_var.get() or "").strip()
    receiving_base = manufacturing_api.project_operator_receiving_base_plate_settings(
        base_snapshot, context=context,
    )
    lower_v=manufacturing_api.project_operator_tail_lower_v_settings(
        base_snapshot,context=context,
    )
    if lower_v is not None:
        # Presentation receives *actual finite BEND* choices from Engine.
        # Never derive a line identity from a Tk label or CHECK field.
        lower_v["first_bend_status"]=(
            manufacturing_api.project_operator_tail_lower_v_first_bend_status(
                base_snapshot,
            )
        )
        try:
            from phase6_manufacturing_adapter import build_scene_payload_for_app
            source=dict(build_scene_payload_for_app(app,"tail"))
            source["_use_committed_relief"]=False
            spec_callback=getattr(app,"_part_spec_query_callback",None)
            scene_callback=getattr(app,"_scene_query_callback",None)
            if not callable(spec_callback) or not callable(scene_callback):
                raise ValueError("V_MITER_FIRST_BEND_ENGINE_SOURCE_UNAVAILABLE")
            ctx=spec_callback("tail",dict(source))
            if not isinstance(ctx,tuple) or ctx[0] is None:
                raise ValueError("V_MITER_FIRST_BEND_PART_SPEC_MISSING")
            render=scene_callback("tail",dict(source))
            active_v=None
            if lower_v.get("choice")=="v90":
                resolver=getattr(
                    app,"_phase6_resolve_manufacturing_geometry",None,
                )
                if not callable(resolver):
                    raise ValueError("V_MITER_FIRST_BEND_ACTIVE_V_FINAL_SCENE_REQUIRED")
                geometry=resolver()
                tail=geometry.part("tail") if geometry is not None else None
                if tail is None or tail.render_data is None:
                    raise ValueError("V_MITER_FIRST_BEND_ACTIVE_V_FINAL_SCENE_REQUIRED")
                active_v=tail.render_data
            lower_v["first_bend_options"]=(
                manufacturing_api.project_operator_tail_lower_v_first_bend_options(
                    ctx[0],render,active_v_render_data=active_v,
                )
            )
        except (ValueError,TypeError) as exc:
            lower_v["first_bend_source_error"]=str(exc)
            if str(exc)==_TAIL_FIRST_BEND_STALE and lower_v.get("choice")=="v90":
                try:
                    options,confirm=self.project_selected_tail_first_bend_reselection_for_app()
                    lower_v["first_bend_options"]=options
                    lower_v["first_bend_reselection"]=confirm
                    lower_v["first_bend_status"]={"bottom_left":None,"bottom_right":None,"selected":False}
                except (ValueError,TypeError) as recovery_error:
                    lower_v["first_bend_source_error"]=str(recovery_error)
    return {
        "receiving_base_plate": receiving_base,
        "box_structure": (
            box_structure_projection()
            if context == "box_body"
            else None
        ),
        "endcap_fw": (
            endcap_fw_projection(context)
            if context in endcap_fw_parts
            else None
        ),
        "bottom_wrap": (
            bottom_wrap_projection(context)
            if context in endcap_fw_parts
            else None
        ),
        "corner": {
            **corner_projection(context),
            "tail_lower_v": lower_v,
        },
    }

_TAIL_FIRST_BEND_STALE = "V_MITER_FIRST_BEND_SOURCE_CHANGED_RESELECT_REQUIRED"


def show_tail_d4_check(self, namespace):
    """Source-qualified Ø4 inspection from CURRENT native project/Factory.

    Independent read-only CHECK window, not the standard V90 input nor any
    formal manufacturing/DXF/BA/R route. All source reconciliation is Engine.
    """
    app=self.app
    try:
        # A CHECK view is a read-only projection of committed native sources.
        # Flushing the live scheduler here applies manufacturing snapshot
        # patches (including assembly_relief) merely by opening a window.
        from phase6_manufacturing_adapter import (
            build_scene_payload_for_app,
            build_manufacturing_request,
            operator_finished_dimensions_for_app,
        )
        from phase6_manufacturing_contracts import manufacturing_request_fingerprint
        from phase6_final_scene_view import AssemblyScenePart
        from gui_modules.application.tail_d4_check_view import (
            show_tail_d4_check_window,
        )

        def source():
            spec_query=getattr(app,"_part_spec_query_callback",None)
            render_query=getattr(app,"_scene_query_callback",None)
            if not callable(spec_query) or not callable(render_query):
                raise ValueError("TAIL_D4_CHECK_GUI_NATIVE_SOURCE_UNAVAILABLE")
            values=dict(build_scene_payload_for_app(app,"tail"))
            values["_use_committed_relief"]=False
            spec_ctx=spec_query("tail",dict(values))
            if not isinstance(spec_ctx,tuple) or not spec_ctx or spec_ctx[0] is None:
                raise ValueError("TAIL_D4_CHECK_GUI_TAIL_SPEC_REQUIRED")
            spec=spec_ctx[0]
            raw=render_query("tail",dict(values))
            # Detached EXACT source request without the V preview override.
            # Otherwise the resolver would return the already-V FinalScene
            # as if it were independent original/overlay CUTTING.
            request=build_manufacturing_request(
                app,
                scene_payload_builder=lambda key: build_scene_payload_for_app(app,key),
                render_data_provider=render_query,
                part_spec_provider=spec_query,
                finished_dimensions_provider=lambda key=None:
                    operator_finished_dimensions_for_app(app,key),
            )
            snapshot=dict(request.input_snapshot)
            snapshot.pop(manufacturing_api.TAIL_LOWER_V_SNAPSHOT_KEY,None)
            snapshot.pop(manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY,None)
            plain=replace(request,input_snapshot=snapshot)
            plain=replace(
                plain,source_fingerprint=manufacturing_request_fingerprint(plain),
            )
            original=manufacturing_api.resolve_manufacturing_request(plain).geometry
            raw_tail=original.part("tail")
            body=original.part("box_body")
            if (raw_tail is None or raw_tail.render_data is None
                    or body is None or body.render_data is None):
                raise ValueError("TAIL_D4_CHECK_GUI_BODY_AND_TAIL_REQUIRED")
            flat,checks=manufacturing_api.build_operator_tail_d4_check_from_original(
                spec,original_render_data=raw,
                resolved_render_data=raw_tail.render_data,
            )
            current=dict(getattr(app,"_phase6_input_snapshot",{}) or {})
            # Source identity, not an X/Y display label, is authoritative.
            # A recorded finite BEND can become stale without changing the
            # operator's selected axis. Validate against the SAME detached
            # original spec/raw used for this CHECK, before painting or DXF.
            # No record is the legacy display-only X/X default; it is never
            # committed or interpreted as a manufacturing selection.
            recorded=current.get(
                manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY,
            )
            axis=manufacturing_api.validate_operator_tail_lower_v_first_bends(
                recorded,spec=spec,render_data=raw,
            )
            if axis is None:
                axis="x"
            dimensions=tuple(
                float(v) for v in operator_finished_dimensions_for_app(app)
            )
            part=AssemblyScenePart(
                part_key="box_body",render_data=body.render_data,
                x_profile=body.x_profile,y_profile=body.y_profile,
                placement="box_body",
            )
            physical=manufacturing_api.build_joint_world_geometry(
                (part,),dimensions,float(spec.thickness),
            )["world_triangles_by_part"]
            body_world=tuple(physical.get("box_body",()) or ())
            if not body_world:
                raise ValueError("TAIL_D4_CHECK_GUI_REAL_BODY_WORLD_REQUIRED")
            return flat,checks,axis,body_world

        flat,checks,axis,body_world=source()
        check=checks[axis]
        # CHECK-only Engine already-placed T shell is the sole candidate
        # world geometry. Never apply the local-shell placement a second
        # time, nor feed these world triangles into production metadata.
        candidate=manufacturing_api.project_operator_tail_d4_check_native_world(
            flat,first_axis=axis,box_body_world=body_world,
        )
        if candidate is None:
            # Existing behavior for every unverified product/dimension.
            vertices=check.inner_xyz+check.outer_xyz
            local=tuple(tuple(vertices[i] for i in face)
                        for face in check.shell_faces)
            placed=manufacturing_api.place_prethickened_endcap_world_skins(
                local,placement="bottom",box_body_world=body_world,
            )
            source_face_ids=check.shell_faces
            source_uv=check.source_uv
        else:
            placed=candidate["v_solid"]
            source_face_ids=candidate["v_solid_source_ids"]
            source_uv=candidate["v_source_uv"]
        assembly_check=manufacturing_api.inspect_operator_tail_d4_assembly_world(
            body_world,placed,tail_faces=source_face_ids,
            source_uv=source_uv,openings=flat.opening_source_points_xy,
            original_tail_world=(candidate["original_solid"] if candidate else None),
        )
        def save_view_dxf(path):
            # Rebuild from current source without committing GUI update intents.
            latest,_checks,now_axis,_body=source()
            if (latest.result_scene.primitives!=flat.result_scene.primitives
                    or now_axis!=axis):
                raise ValueError(
                    "TAIL_D4_CHECK_GUI_SOURCE_CHANGED_REOPEN_PREVIEW"
                )
            return manufacturing_api.save_operator_tail_d4_check_dxf(
                latest,path,first_axis=axis,overwrite=False,
            )
        return show_tail_d4_check_window(
            app.root,flat=flat,check=check,body_world=body_world,
            placed_world=placed,first_axis=axis,save_dxf=save_view_dxf,
            assembly_check=assembly_check,
            world_source_faces=(
                source_face_ids if candidate is not None else None
            ),
            world_source_uv=source_uv if candidate is not None else None,
            world_candidate=candidate,
        )
    except (ValueError,TypeError,OSError) as exc:
        status=getattr(app,"settings_status_var",None)
        if status is not None:
            error=str(exc)
            if ("V_MITER_FIRST_BEND_SOURCE_CHANGED_RESELECT_REQUIRED" in error
                    or "V_MITER_FIRST_BEND_STORED_SOURCE_INVALID" in error
                    or "V_MITER_FIRST_BEND_PARTIAL_SELECTION_FORBIDDEN" in error):
                status.set(
                    "Ø4 CHECK 來源折線身分已變更或無效，請重新選擇第一道折線："
                    +error
                )
                if error==_TAIL_FIRST_BEND_STALE:
                    app.root.after_idle(lambda: self.refresh_tail_first_bend_settings())
            else:
                status.set("Ø4 CHECK 無法安全產生："+error)
        return None


def select_tail_lower_v_choice(self, namespace, choice_var):
    """UI wires one Engine-validated optional source into live Save/3D."""
    app=self.app
    key=manufacturing_api.TAIL_LOWER_V_SNAPSHOT_KEY
    current=manufacturing_api.normalize_operator_tail_lower_v_choice(
        (getattr(app,"_phase6_input_snapshot",{}) or {}).get(key)
    )
    requested={"原樣":"original","V 型":"v90"}.get(str(choice_var.get()))
    if requested is None:
        choice_var.set("V 型" if current=="v90" else "原樣")
        raise ValueError("下方左右截角只可選原樣／V 型")
    try:
        from phase6_manufacturing_adapter import build_scene_payload_for_app
        values=build_scene_payload_for_app(app,"tail")
        next_snapshot=manufacturing_api.commit_operator_tail_lower_v_choice(
            app._phase6_input_snapshot,requested,tail_scene_values=values,
        )
        if requested=="v90" and current!="v90":
            # Validate the *same already-resolved* Tail that the normal
            # manufacturing/2D/3D path uses. Checking only the raw Factory
            # render accepts a V even when a saved EndCap/USER_ADDED clearance
            # overlaps it, and leaves a broken selection in project state.
            # All geometry reconciliation stays in the public Engine API.
            part_source=getattr(app,"_part_spec_query_callback",None)
            render_source=getattr(app,"_scene_query_callback",None)
            resolver=getattr(app,"_phase6_resolve_manufacturing_geometry",None)
            if (not callable(part_source) or not callable(render_source)
                    or not callable(resolver)):
                raise ValueError("V 型缺少同一板件的 Engine 原始及已解析避空來源")
            original_values=dict(values)
            original_values["_use_committed_relief"]=False
            spec_context=part_source("tail",dict(original_values))
            if not isinstance(spec_context,tuple) or len(spec_context)!=2:
                raise ValueError("V 型封尾 PartSpec 來源不完整")
            preview_input=render_source("tail",dict(original_values))
            resolved=resolver()
            resolved_tail=resolved.part("tail") if resolved is not None else None
            if resolved_tail is None or getattr(resolved_tail,"render_data",None) is None:
                raise ValueError("V 型封尾原有避空未能由 Engine 解算；不更新選擇")
            manufacturing_api.project_operator_tail_lower_v_preview_render(
                spec_context[0],preview_input,choice=requested,
                resolved_render_data=resolved_tail.render_data,
            )
    except (ValueError,TypeError) as exc:
        choice_var.set("V 型" if current=="v90" else "原樣")
        status=getattr(app,"settings_status_var",None)
        if status is not None:
            status.set(str(exc))
        return False
    if requested==current:
        return True
    app._phase6_input_snapshot.pop(key,None)
    if requested=="original":
        app._phase6_input_snapshot.pop(manufacturing_api.TAIL_LOWER_V_SQUARE_MARKING_KEY, None)
        app._phase6_input_snapshot.pop(
            manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY,None,
        )
    if key in next_snapshot:
        app._phase6_input_snapshot[key]=next_snapshot[key]
    app.submit_update_intent("geometry",commit=True)
    panel=getattr(app,"settings_panel",None)
    if panel is not None:
        app.root.after_idle(
            lambda p=panel: (
                p.invalidate_context("tail"),
                p.render_context("tail"),
            )
        )
    status=getattr(app,"settings_status_var",None)
    if status is not None:
        status.set("下方左右截角："+(
            "V 型（僅 2D／3D 預覽，禁止加工 DXF）"
            if requested=="v90" else "原樣（已還原）"
        ))
    return True




def confirm_tail_v_square_marking(self):
    """Operator confirmation transport; the Engine binds the real 2D source."""
    from phase6_manufacturing_adapter import (
        build_manufacturing_request,
        build_scene_payload_for_app,
        operator_finished_dimensions_for_app,
    )

    app = self.app
    snapshot = getattr(app, "_phase6_input_snapshot", None)
    status = getattr(app, "settings_status_var", None)
    try:
        if (snapshot is None
                or getattr(app.designer_workspace, "active_part", None) != "tail"):
            raise ValueError("請先選擇封尾 V 型板件")
        request = build_manufacturing_request(
            app,
            scene_payload_builder=lambda key: build_scene_payload_for_app(app, key),
            render_data_provider=app._scene_query_callback,
            part_spec_provider=app._part_spec_query_callback,
            finished_dimensions_provider=lambda key=None: operator_finished_dimensions_for_app(app, key),
        )
        committed = manufacturing_api.commit_saved_tail_v_factory_square_marking(
            request, confirmed=True,
        )
        record = manufacturing_api.project_operator_tail_v_marking_snapshot_source(committed)
        if app._phase6_input_snapshot is not snapshot:
            raise ValueError("封尾來源已切換，請重新確認")
    except (ValueError, TypeError) as exc:
        if status is not None:
            status.set("方框打標未設定：請核對目前封尾與方框來源。")
        return False
    snapshot.update(record)
    panel = getattr(app, "settings_panel", None)
    if panel is not None:
        panel.invalidate_context("tail")
        app.root.after_idle(lambda: panel.render_context("tail"))
    if status is not None:
        status.set("方框只打標、不切穿。請儲存專案保留此設定。")
    return True


def select_tail_lower_v_first_bends(self, namespace, left_var, right_var):
    """Commit source-bound left/right first bends, not an axis label."""
    app=self.app
    status=getattr(app,"settings_status_var",None)
    try:
        recovery=getattr(left_var,"_phase6_first_bend_reselection",None)
        if recovery is not getattr(right_var,"_phase6_first_bend_reselection",None):
            raise ValueError("V_MITER_FIRST_BEND_RESELECT_SOURCE_REQUIRED")
        if recovery is not None:
            options,commit=recovery
            axis={corner:next((a for a in ("x","y")
                    if str(var.get())==options[corner][a]["label"]),None)
                  for corner,var in (("bottom_left",left_var),("bottom_right",right_var))}
            next_source={manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY:commit(axis)}
        else:
            from phase6_manufacturing_adapter import build_scene_payload_for_app
            values=dict(build_scene_payload_for_app(app,"tail"))
            values["_use_committed_relief"]=False
            source_spec=getattr(app,"_part_spec_query_callback",None)
            source_render=getattr(app,"_scene_query_callback",None)
            resolver=getattr(app,"_phase6_resolve_manufacturing_geometry",None)
            if (not callable(source_spec) or not callable(source_render)
                    or not callable(resolver)):
                raise ValueError("V_MITER_FIRST_BEND_ENGINE_SOURCE_UNAVAILABLE")
            spec_tuple=source_spec("tail",dict(values))
            if not isinstance(spec_tuple,tuple) or spec_tuple[0] is None:
                raise ValueError("V_MITER_FIRST_BEND_PART_SPEC_MISSING")
            spec=spec_tuple[0]
            raw=source_render("tail",dict(values))
            current=resolver()
            active_tail=current.part("tail") if current is not None else None
            if active_tail is None or active_tail.render_data is None:
                raise ValueError("V_MITER_FIRST_BEND_ACTIVE_V_FINAL_SCENE_REQUIRED")
            options=manufacturing_api.project_operator_tail_lower_v_first_bend_options(
                spec,raw,active_v_render_data=active_tail.render_data,
            )
            # Match the CURRENT V FinalScene display label, not the pre-V
            # guide's original starting point. Engine still commits and
            # stale-checks original `bend`/`source_bends` from `raw`.
            axis={}
            for corner,var in (("bottom_left",left_var),("bottom_right",right_var)):
                label=str(var.get())
                axis[corner]=next((
                    candidate for candidate in ("x","y")
                    if label==options[corner][candidate]["label"]
                ),None)
            next_source=manufacturing_api.commit_operator_tail_lower_v_first_bends(
                app._phase6_input_snapshot,axis,spec=spec,render_data=raw,
            )
            from phase6_manufacturing_adapter import (
                build_manufacturing_request,
                operator_finished_dimensions_for_app,
            )
            # One immutable native request recomputes non-V resolved relief
            # BEFORE V projection. Never reinterpret the current V preview as raw.
            # The adapter owns the source patch, Engine owns the actual solve.
            first_key=manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY
            from phase6_manufacturing_contracts import (
                manufacturing_request_fingerprint,
            )
            request=build_manufacturing_request(
                app,
                scene_payload_builder=lambda key: build_scene_payload_for_app(app,key),
                render_data_provider=source_render,
                part_spec_provider=source_spec,
                finished_dimensions_provider=lambda key=None:
                    operator_finished_dimensions_for_app(app,key),
            )
            candidate=replace(
                request,input_snapshot={
                    **dict(request.input_snapshot),
                    first_key:deepcopy(next_source[first_key]),
                },
            )
            candidate=replace(
                candidate,
                source_fingerprint=manufacturing_request_fingerprint(candidate),
            )
            response=manufacturing_api.resolve_manufacturing_request(candidate)
            tail=response.geometry.part("tail")
            if tail is None or tail.render_data is None:
                raise ValueError("V_MITER_FIRST_BEND_RESOLVED_TAIL_REQUIRED")
            if (tail.render_data.metadata.get("tail_lower_v_first_fold_basis")
                    != "OPERATOR_SELECTED_PHYSICAL_BEND"):
                raise ValueError("V_MITER_FIRST_BEND_CANDIDATE_NOT_PROJECTED")
    except (ValueError,TypeError) as exc:
        if status is not None:
            status.set(str(exc))
        if str(exc)==_TAIL_FIRST_BEND_STALE:
            app.root.after_idle(lambda: self.refresh_tail_first_bend_settings())
        return False
    app._phase6_input_snapshot[
        manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY
    ]=next_source[manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY]
    app.submit_update_intent("geometry",commit=True)
    panel=getattr(app,"settings_panel",None)
    if panel is not None:
        app.root.after_idle(
            lambda p=panel: (
                p.invalidate_context("tail"),
                p.render_context("tail"),
            )
        )
    if status is not None:
        status.set(
            "兩角首折："+axis["bottom_left"].upper()+"/"
            +axis["bottom_right"].upper()
            +"（已驗真實折線；非加工預覽）"
        )
    return True

def sync_settings_panel_extension(
    self,
    namespace,
    state,
    context,
):
    """Mirror extension widgets without moving Settings state ownership."""
    app = self.app
    required = lambda name: self._required(namespace, name)
    state = dict(state or {})
    for name in (
        "corner_pair_vars",
        "corner_pair_checkbuttons",
        "corner_type_vars",
        "corner_mode_vars",
        "corner_direction_vars",
        "corner_amount_vars",
        "corner_secondary_retain_vars",
        "corner_secondary_depth_vars",
        "corner_detail_frames",
    ):
        setattr(app, name, dict(state.get(name, {}) or {}))
    original = required("original")
    app.tail_lower_v_choice_var=state.get("tail_lower_v_choice_var")
    app.tail_lower_v_first_left_var=state.get("tail_lower_v_first_bottom_left_var")
    app.tail_lower_v_first_right_var=state.get("tail_lower_v_first_bottom_right_var")
    app.fixed_corner_summary_var = (
        state.get("fixed_corner_summary_var")
        or original.tk.StringVar(value="")
    )
    app.corner_param_lock_button = state.get(
        "corner_param_lock_button"
    )
    app.bottom_wrap_enabled_var = state.get(
        "bottom_wrap_enabled_var"
    )
    app.bottom_wrap_reserve_u_var = state.get(
        "bottom_wrap_reserve_u_var"
    )
    app.bottom_wrap_reserve_v_var = state.get(
        "bottom_wrap_reserve_v_var"
    )
    app.bottom_wrap_widget = state.get("bottom_wrap_widget")
    app.box_body_piece_input_host = state.get(
        "box_body_piece_input_host"
    )
    app.box_body_piece_input_sections = dict(
        state.get("box_body_piece_input_sections", {}) or {}
    )
    app.box_body_piece_input_vars = dict(
        state.get("box_body_piece_input_vars", {}) or {}
    )
    app.box_body_piece_input_entries = dict(
        state.get("box_body_piece_input_entries", {}) or {}
    )
    if (
        context in required("ENDCAP_FW_PARTS")
        and state.get("endcap_fw_follow_var") is not None
    ):
        snapshot = dict(getattr(app, "_phase6_input_snapshot", {}) or {})
        snapshot.update(dict(getattr(app, "_settings_values", {}) or {}))
        row = manufacturing_api.project_operator_endcap_fw_controls(
            app._phase6_endcap_fw_state, snapshot.get("fw", 25),
        )[context]
        state["endcap_fw_follow_var"].set(row["follow_box"])
        state["endcap_fw_value_var"].set(
            required("_setting_number_text")(row["display_fw"])
        )
        try:
            state["endcap_fw_widget"].configure(state="normal")
        except Exception:
            pass

def sync_settings_panel_compat(self):
    app = self.app
    panel = app.settings_panel
    app.settings_center = panel.settings_center
    app.settings_fields = panel.settings_fields
    app.settings_title_var = panel.settings_title_var
    app.unfolded_size_var = panel.unfolded_size_var
    app.settings_status_var = panel.settings_status_var
    app.save_settings_button = panel.save_settings_button
    app.setting_vars = panel.setting_vars
    app._settings_page_cache = panel.page_cache
    app._settings_current_page = panel.current_page
    app.settings_context = panel.settings_context
    app.advanced_settings_visible = panel.advanced_settings_visible
    app.advanced_settings_frame = panel.advanced_settings_frame
    app.advanced_toggle_button = panel.advanced_toggle_button
    app.baseline_data_frame = panel.baseline_data_frame
    app.baseline_data_toggle_button = panel.baseline_data_toggle_button
    app.baseline_setting_cells = panel.baseline_setting_cells
    app.left_global_controls = panel.left_global_controls
    app.left_global_vars = panel.left_global_vars
    app.left_global_cells = panel.left_global_cells
    app.baseline_model_var = panel.baseline_model_var
    app.baseline_model_combo = panel.baseline_model_combo
    app.ui_text_size_var = panel.ui_text_size_var
    app.ui_text_size_combo = panel.ui_text_size_combo
    app.save_global_settings_button = panel.save_global_settings_button
    return panel

def settings_panel_toggle_baseline(self):
    self.app.settings_panel.toggle_baseline_data()
    self.sync_settings_panel_compat()

def invalidate_settings_page(self, context):
    self.app.settings_panel.invalidate_context(str(context))
    self.sync_settings_panel_compat()

def render_settings_context(self, namespace, context):
    app = self.app
    required = lambda name: self._required(namespace, name)
    app._phase6_settings_rendering = True
    try:
        if (context=="tail" and getattr(app,"_phase6_parameters_unlocked",False)
                and "tail" in app.settings_panel.page_cache):
            try:
                stale=self.selected_tail_first_bend_source_is_stale()
            except (ValueError,TypeError):
                # Any other source error still goes through the normal error
                # projection; never treat it as permission to reselect.
                stale=False
            if stale:
                app.settings_panel.invalidate_context("tail")
        page = app.settings_panel.render_context(
            str(context or required("GLOBAL_CONTEXT"))
        )
        self.sync_settings_panel_compat()
        return page
    finally:
        app._phase6_settings_rendering = False

def save_current_settings_as_defaults(self):
    return self.app.settings_panel.save_current_settings_as_defaults()

def on_baseline_model_changed(self, namespace, *_args):
    app = self.app
    required = lambda name: self._required(namespace, name)
    if getattr(app, "_phase6_baseline_guard", False):
        return None
    new_model = str(app.baseline_model_var.get() or "").strip()
    source_family = getattr(app, "_phase6_source_family_callback", None)
    if callable(source_family) and source_family(new_model):
        return None
    app._phase6_corner_param_unlocked = {}
    old_model = str(
        getattr(app, "_phase6_baseline_last_model", "") or ""
    ).strip()
    old_editable = required("_phase6_is_unknown_baseline")(
        app, old_model
    )
    if old_editable:
        app._corner_transaction_unknown_state = deepcopy(
            app._phase6_corner_state
        )
        app._corner_transaction_unknown_pairs = deepcopy(
            app._phase6_corner_pair_same
        )

    editable = required("_phase6_is_unknown_baseline")(
        app, new_model
    )
    needs_fixed_corner_preset = bool(
        (not editable and new_model and new_model != old_model)
        or (editable and old_model and not old_editable)
    )
    fixed_corner_state = (
        required("_phase6_known_model_corner_state")(app)
        if needs_fixed_corner_preset
        else {}
    )
    previous_non_receiving_structure = getattr(
        app,
        "_phase6_non_receiving_structure_state",
        None,
    )
    # Keep the user's pre-Receiving part-presence choice outside the two
    # independent Quantity/Set-Bay physical mode buffers. The first fresh
    # mode intentionally starts with Family physical defaults; returning to
    # the original family must not silently lose a real part such as Door.
    remembered_parts = tuple(app.designer_workspace.available_parts)
    coordinator = self.settings_coordinator(
        self.settings_application_ports(namespace)
    )
    # Family switches can reproject the 3D assembly before the selector
    # callback finishes. That automatic display navigation must not save
    # old Fold-editor rows back over already committed Settings (notably
    # box FW after a Receiving -> Custom switch).
    previous_transition = getattr(
        app, "_phase6_family_transition_in_progress", False
    )
    app._phase6_family_transition_in_progress = True
    try:
        result = coordinator.apply_baseline_transition(
            new_model=new_model,
            old_model=old_model,
            new_editable=editable,
            old_editable=old_editable,
            fixed_corner_state=fixed_corner_state,
            available_parts=remembered_parts,
            previous_non_receiving_structure=previous_non_receiving_structure,
        )
    finally:
        app._phase6_family_transition_in_progress = previous_transition
    if result is not None and old_model != "受電箱" and new_model == "受電箱":
        app._phase6_non_receiving_part_presence_state = {
            "model": old_model,
            "parts": remembered_parts,
        }
    return result

def apply_external_settings(self, namespace, updates):
    app = self.app
    updates = dict(updates or {})
    # UI text scale is a presentation preference, not a manufacturing
    # SettingSpec. Preserve its existing UI owner instead of silently
    # dropping it in normalize_updates(). External changes are runtime-only.
    ui_text_size = updates.pop("ui_text_size", None)
    app._phase6_external_apply_guard = True
    try:
        ui_result = {}
        if ui_text_size is not None:
            required = lambda name: self._required(namespace, name)
            key = required("normalize_ui_text_size")(ui_text_size)
            if app._settings_values.get("ui_text_size") != key:
                applied = self.apply_ui_text_size(namespace, key)
                if applied is not None:
                    # Updating the selector must not publish an echo; traces
                    # are guarded while the external transaction is active.
                    ui_var = getattr(app, "ui_text_size_var", None)
                    label = required("ui_text_size_label")(key)
                    if ui_var is not None and ui_var.get() != label:
                        app._phase6_settings_guard = True
                        try:
                            ui_var.set(label)
                        finally:
                            app._phase6_settings_guard = False
                    ui_result["ui_text_size"] = applied
        if not updates:
            return ui_result
        coordinator = self.settings_coordinator(
            self.settings_application_ports(namespace)
        )
        result = coordinator.apply_updates(
            updates,
            notify=False,
            external_apply_guard=True,
        )
        return {**ui_result, **result}
    finally:
        app._phase6_external_apply_guard = False

def apply_external_model(self, namespace, model):
    app = self.app
    plan = self.settings_transactions().plan_external_model_change(
        model
    )
    if not plan.changed:
        return False

    app._phase6_external_apply_guard = True
    try:
        model_var = getattr(app, "baseline_model_var", None)
        if model_var is None:
            return False
        if str(model_var.get() or "").strip() != plan.target_model:
            model_var.set(plan.target_model)
        if (
            str(
                (
                    getattr(app, "_phase6_input_snapshot", {}) or {}
                ).get("model")
                or ""
            ).strip()
            != plan.target_model
        ):
            self.on_baseline_model_changed(namespace)
    finally:
        app._phase6_external_apply_guard = False
    return (
        str(
            (
                getattr(app, "_phase6_input_snapshot", {}) or {}
            ).get("model")
            or ""
        ).strip()
        == plan.target_model
    )

def apply_external_sync(self, namespace, envelope):
    app = self.app
    plan = self.settings_service().plan_external_sync(envelope)
    if not plan.accepted or not plan.settings:
        return {}
    result = self.apply_external_settings(namespace, plan.settings)
    if (
        str(getattr(app, "_phase6_3d_display_mode", "") or "")
        == "corner_data"
        and getattr(app, "corner_data_canvas", None) is not None
    ):
        self.refresh_corner_data_unfold_view(namespace)
    return result

def update_left_workspace_width(self, namespace, key=None):
    app = self.app
    required = lambda name: self._required(namespace, name)
    canvas = getattr(app, "left_scroll_canvas", None)
    if canvas is None:
        return None
    value = (
        key
        if key is not None
        else app._settings_values.get("ui_text_size", "small")
    )
    target = max(190, round(required("_phase6_left_workspace_width")(value) * 0.9))
    # A manually dragged primary sidebar belongs to the operator until the
    # window closes; selecting tabs or syncing model settings must not snap it.
    if getattr(canvas, "_phase6_manual_width", False):
        return int(canvas.winfo_width())
    canvas.configure(width=target)
    try:
        canvas.update_idletasks()
    except Exception:
        pass
    return target

def apply_ui_text_size(self, namespace, key):
    app = self.app
    required = lambda name: self._required(namespace, name)
    if getattr(app, "_phase6_settings_guard", False):
        return None
    key = required("normalize_ui_text_size")(key)
    app._settings_values["ui_text_size"] = key
    app._phase6_input_snapshot["ui_text_size"] = key
    app._ui_text_controller.apply(key)
    app.state.ui_text_scale = app._ui_text_controller.factor
    self.update_left_workspace_width(namespace, key)
    callback = getattr(app, "_ui_text_size_change_callback", None)
    if (
        callback is not None
        and not getattr(app, "_phase6_external_apply_guard", False)
    ):
        callback(key)
    try:
        app.bend_ui.render()
    except Exception:
        pass
    try:
        app.renderer.render()
    except Exception:
        pass
    return key

def on_ui_text_size_changed(self, namespace, *_args):
    app = self.app
    panel = getattr(app, "settings_panel", None)
    var = (
        getattr(panel, "ui_text_size_var", None)
        if panel is not None
        else getattr(app, "ui_text_size_var", None)
    )
    if var is None:
        return None
    return self.apply_ui_text_size(namespace, var.get())
