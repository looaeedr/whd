# -*- coding: utf-8 -*-
# WHD 尺寸硬契約（CURRENT：個人AI檔案庫/第二層_專案與SOP/07_Phase6尺寸語意與標準截角母規則.md）：
# 3D 操作輸入為唯一資料來源，輸入的是折後包外尺寸及折彎方向；不可用下游組合體回寫輸入。
# 同一拓樸／板厚 T：料長 = 包外 − 實際相鄰 BEND 數(0/1/2)*T；包外 = 料長 + 同一折彎數*T。
# 展開 BEND = 料長前綴和；由展開邊界與 BEND 差分得料長，再按拓樸/T 可反算包外，正反算須一致。
# 單板3D、組合3D、2D及製造/DXF都由這份輸入推導；角度正負只定折彎方向，WRAP/OVERLAY 是裝配語意.

"""Headless manufacturing boundary for the existing AE engine.

This module is the stable public boundary inside the ``ae_engine`` package.
External callers use finished-face Features; compatibility with legacy
unfolded exporter coordinates is contained here.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Literal, Mapping

from . import ae
from .receiving_quantity_allocation import (
    AllocationDraft, validate_quantity_allocation, validate_receiving_candidate_quantity_preview,
    adjust_receiving_candidate_draft_quantity,
)
from .receiving_hole_candidates import (
    role_key as validate_receiving_candidate_role,
    version_label as receiving_candidate_version_label,
)
from .receiving_inner_door_candidates import validate_receiving_inner_door_source_models
from .receiving_inner_door_pairing import (
    validate_inner_door_allocation as validate_receiving_inner_door_allocation,
)
from .door_layout_numeric_transitions import (
    normalize_operator_door_grid_dimension, resolve_operator_door_layout_cell,
    validate_operator_door_grid_edit_index,
    DoorLayoutColumnState, DoorLayoutResolvedColumn,
    DoorLayoutRecomputeResult, DoorLayoutCommitValidation,
)
from .dxf_serialization import save_scene_dxf
from .sheetmetal_geometry_core import GeometryError as PhysicalSheetGeometryError
from .ae_door_indicator import (
    feature_surface_from_drawing_scene as project_operator_feature_surface_from_drawing_scene,
)
from .ae_endcap import (
    baseline_hole_catalog_root_path as operator_hole_catalog_root_path,
)
# Public hole-catalog operations: GUI must never synthesize a physical hole
# by coercing raw operator sizes before the canonical owner validates them.
from .operator_hole_feature_rotation import (
    operator_hole_rotation_from_control,
    operator_hole_feature_with_rotation,
)

from .hole_catalog import (
    load_hole_catalog as operator_load_hole_catalog,
    load_pipe_catalog as operator_load_pipe_catalog,
    feature_from_definition as operator_hole_feature_from_definition,
    custom_circle_definition as operator_custom_circle_definition,
    custom_rectangle_definition as operator_custom_rectangle_definition,
)
from .engineering_drawing import (
    build_engineering_drawing_projection as project_operator_engineering_drawing_annotations,
)
# Operator panel naming: public input boundary, independent of geometry.
from .panel_naming import (
    normalize_panel_name, set_cabinet_panel_name,
    operator_vault_panel_name_editor_allowed,
)
from .panel_dxf_naming import vault_panel_dxf_filename
from .receiving_layout import (
    rename_receiving_panel, normalize_receiving_operator_connection_counts,
    normalize_receiving_operator_topology_integer,
    project_receiving_operator_set_preview_target,
    project_receiving_operator_set_bay_selection,
)

from .integration_api import (
    ManufacturingIntegrationRequest, ManufacturingIntegrationResponse,
    ManufacturingSourceIdentity, dispatch_manufacturing_integration,
)
from .cabinet_types.policy import (
    resolve_box_body_back_panel_contract, base_plate_requires_explicit_bend_pattern,
    corner_data_back_panel_mode_applicable as operator_corner_data_back_panel_mode_applicable,
    require_implemented_manufacturing_family,
    apply_fresh_family_defaults as operator_apply_fresh_family_defaults,
    resolve_box_body_structure_state as operator_resolve_box_body_structure_state,
    endcap_bottom_selection as operator_endcap_bottom_selection,
)
from .cabinet_types.receiving import resolve_box_body_structure_state as resolve_receiving_box_body_structure_state
from .box_body_structure_state import (
    BoxBodyStructureType, BackPanelMode, DEFAULT_STRUCTURE_TYPE,
    _default_join_settings, default_box_body_structure_state, _structure_type,
    legacy_box_body_structure_locked, _structure_locked_bool, normalize_box_body_structure_state,
    set_active_structure, activate_structure_with_defaults, set_structure_locked,
    _back_panel_mode, back_panel_mode, set_side_back_back_panel_mode,
    update_structure_config, _finite_dimension, _manual_integer,
    resolve_two_piece_widths, set_two_piece_width, reconcile_box_body_structure_for_total_w_change,
    set_join_seam_bend, resolve_three_piece_widths, set_three_piece_width,
    set_side_back_piece_profile, side_rear_bend_dimension_space, side_rear_bend_material_length,
    side_rear_bend_outside_length, set_side_back_geometry,
    apply_box_body_structure_numeric,
)

# Public compatibility aliases: old Phase6 helper names keep identical Engine
# callables without importing any private Engine module or private API member.
box_body_structure_default_join_settings = _default_join_settings
box_body_structure_type_from_value = _structure_type
box_body_structure_locked_bool = _structure_locked_bool
box_body_structure_back_panel_mode_from_value = _back_panel_mode
box_body_structure_finite_dimension = _finite_dimension
box_body_structure_manual_integer = _manual_integer

from .linked_endcap_fold import (
    is_canonical_box_body_mating_profile, box_body_front_mating_fold_chain,
    build_linked_endcap_xy_fold_profiles, LinkedEndcapInsertSource,
)
from .endcap_factory_fold import (
    selection_from_raw as endcap_corner_selection_from_raw,
    selection_to_raw as endcap_corner_selection_to_raw,
    legacy_corner_projection_for_intent as legacy_endcap_corner_projection_for_intent,
    apply_box_assembly_type_to_raw_state as apply_endcap_box_assembly_type_to_raw_state,
    normalize_endcap_fw_state,
    resolve_endcap_fw, resolve_endcap_assembly_type, build_endcap_xy_fold_profiles,
    project_operator_endcap_fw_controls,
    endcap_profiles_for_assembly,
    ENDCAP_FW_PARTS, FW_FOLLOW_BODY, FW_FOLLOW_HEAD, FW_FOLLOW_TAIL,
    FW_INDEPENDENT, ENDCAP_FW_MODES, commit_box_fw, commit_endcap_fw,
    commit_operator_box_fw_takeover,
    commit_operator_endcap_fw_value,
    set_endcap_fw_follow, set_endcap_fw_override,
    endcap_editor_fold_tabs, normalize_endcap_profile_order,
)
from .cabinet_family_model_transition import (
    FamilyModelTransition, FamilyModelPlan, plan_cabinet_family_model_transition,
    project_operator_family_exit_mode_source,
    OperatorExternalModelPlan, plan_operator_external_model_change,
)
from .cabinet_model_choices import (
    list_cabinet_model_choices, OperatorCornerSelectionCatalog,
    project_operator_corner_selection_catalog,
    OperatorCornerPartEditability, project_operator_corner_part_editability,
)
from .operator_quantity_manufacturing import (
    build_operator_quantity_manufacturing_requests,
    resolve_operator_quantity_manufacturing_batch,
)
from .project_feature_codec import (
    _encode as encode_project_value,
    _as_vec2 as project_vec2_from_raw,
    _decode_feature as decode_project_feature,
    _decode as decode_project_value,
)
from .workspace_state import (
    MANDATORY_PART, PART_ORDER, ACTIVE_REPAIR_POLICIES,
    normalize_existing_parts, _repair_active as repair_workspace_active_part,
    SharedWorkspaceState, ROOT_PHYSICAL_OCCUPANCY_KEY,
    normalize_workspace_root_occupancy, resolve_workspace_physical_root_owner,
    OperatorWorkspaceSnapshotPresence,
    project_operator_fold_designer_workspace_presence,
)
from .receiving_mode_session import (
    DEFAULT_OPERATOR_EXISTING_PARTS, fresh_receiving_mode, ReceivingModeSession,
    project_operator_receiving_candidate_libraries,
)
from .receiving_operator_projection import (
    receiving_default_box_dimensions,
    receiving_default_preview_dimensions,
    project_receiving_operator_bay_door_split_ratio,
    project_receiving_operator_bay_sketch_dimensions,
    receiving_family_supports_back_panel_mode,
    receiving_back_panel_mode_control_applicable,
    project_receiving_original_door_marks,
    project_receiving_operator_door_cell_sources,
    project_receiving_initial_door_source_scenes,
    project_receiving_nfb_work_area_height_mm,
    validate_receiving_nfb_layer_heights_for_work_area,
    operator_base_plate_edge_shrink_editable,
    project_operator_receiving_base_plate_settings,
    project_operator_receiving_base_plate_reload,
    project_operator_receiving_base_plate_snapshot_source,
)
from .assembly_intent_transactions import (
    AssemblyIntentTransition, normalize_assembly_type, commit_assembly_intent_state,
)
from .corner_type_ui import (
    corner_policy_from_payload, resolve_live_corner_policy,
    apply_manual_corner_selection as operator_apply_manual_corner_selection,
    set_manual_corner_pair_same as operator_set_manual_corner_pair_same,
    new_manual_corner_state as operator_new_manual_corner_state,
    new_manual_corner_pair_same_state as operator_new_manual_corner_pair_same_state,
    assembly_type_from_corner_state as operator_assembly_type_from_corner_state,
    apply_box_assembly_type as operator_apply_box_assembly_type,
    propose_operator_known_model_corner_draft,
    propose_operator_saved_manual_corner_snapshot,
    project_operator_saved_project_corner_source,
    build_corner_type_preview_geometry as project_operator_corner_type_preview_geometry,
)
from .corner_state_transactions import (
    CornerStateTransition, MANUAL_CORNER_KEYS, MANUAL_CORNER_PAIR_KEYS,
    ensure_corner_part, corner_selection, corner_targets, commit_corner_pair,
    project_operator_corner_pair_members, project_operator_corner_selection_target,
    commit_corner_type, commit_corner_mode, commit_corner_parameters, apply_corner_preset,
    replace_corner_state, project_operator_corner_ini_rotation,
    project_operator_corner_ini_load_section, project_operator_corner_ini_save_options,
)
from .operator_endcap_settings_transactions import (
    OperatorBottomWrapTransition, project_operator_box_fw_live_state, operator_endcap_fw_follow,
    commit_operator_baseline_endcap_fw,
    operator_endcap_fw_override, operator_endcap_bottom_wrap,
    operator_endcap_edge_relation,
    commit_operator_endcap_fw_profile_save,
)

# BoxBody structural Settings physical rows and persisted lock ownership.
from .operator_box_body_settings_projection import (
    operator_toggle_box_body_structure_lock,
    project_operator_box_body_structure_settings,
)

# Engine-owned operator Settings dimensions and external-sync coercion.
# #2517: one Engine settings catalog and factory-default source for every GUI.
from .operator_settings_catalog import (
    GLOBAL_CONTEXT as OPERATOR_GLOBAL_SETTINGS_CONTEXT,
    SettingSpec as OperatorSettingSpec,
    SETTING_SPECS as OPERATOR_SETTING_SPECS,
    settings_for_context as operator_settings_for_context,
)
from .operator_factory_settings_defaults import project_operator_factory_default_settings

from .operator_settings_transactions import (
    OperatorSettingsCommitTransition, OperatorExternalSyncPlan,
    OperatorFoldDesignerLiveRevisionPlan, plan_operator_fold_designer_live_revision,
    OperatorFoldDesignerPublicationRevisions, project_operator_fold_designer_publication_revisions,
    plan_operator_external_sync, normalize_operator_settings_boolean,
    normalize_operator_settings_updates, commit_operator_settings_state,
    normalize_operator_source_dimension, normalize_operator_source_dimensions,
    normalize_operator_live_box_dimensions,
    normalize_operator_base_plate_edge_shrink,
    normalize_operator_receiving_base_plate_number,
    PHYSICAL_SNAPSHOT_SOURCE_KEYS,
    project_receiving_manufacturing_request_settings,
    project_operator_manufacturing_request_snapshot,
    project_operator_linked_endcap_source_snapshot,
    project_operator_part_dimension_settings_overlay,
    operator_legacy_shared_base_plate_shrink,
    apply_operator_legacy_runtime_manufacturing_policies,
    apply_operator_runtime_settings_to_ae,
)
from .endcap_bottom_wrap_state import (
    WRAP_LINKED, WRAP_FOLLOW_HEAD, WRAP_FOLLOW_TAIL, WRAP_INDEPENDENT,
    ENDCAP_BOTTOM_WRAP_MODES, normalize_endcap_bottom_wrap_state,
    resolve_endcap_bottom_wrap, commit_endcap_bottom_wrap_joint,
    commit_endcap_bottom_wrap,
)
from .endcap_xy_readback import (
    fold_material_segment_outside_length, resolve_endcap_xy_outside_dimensions,
    project_manufacturing_endcap_bottom_fold_inputs,
    endcap_derived_core_lengths, reconcile_endcap_live_outside_dimensions,
)
from .endcap_editor_fold import (
    build_endcap_editor_simple_profile, read_endcap_editor_simple_profile,
)
from .box_body_editor_readback import (
    reverse_box_body_fold_traversal, box_body_piece_editor_profiles,
)
from .operator_box_body_piece_fold_transaction import (
    OperatorBoxBodyPieceFoldPlan, plan_operator_box_body_piece_fold_commit,
)
from .operator_box_body_dwd_sync import (
    OperatorBoxBodyDwdSyncPlan, plan_operator_box_body_dwd_sync,
)
from .operator_fold_editor import (
    OperatorFoldMirrorPlan, commit_operator_fold_editor_rows,
    require_operator_fold_editor_profile_target,
    normalize_operator_fold_editor_control,
    project_operator_fold_editor_angle,
    plan_operator_fold_mirror_target,
    operator_fold_editor_add_segment, operator_fold_editor_remove_segment,
    project_operator_fold_editor_display_rows,
)
from .box_body_editor_readback import (
    formed_box_body_fw_widths,
    box_body_ui_segment_length_to_material,
    read_box_body_outside_dimensions,
    can_remove_box_body_fold_segment,
)
from .box_body_fold_profile import (
    BOX_BODY_TURNS,
    apply_outside_dimension_compensation,
    outside_profile_to_material,
    build_box_body_profile as build_box_body_fold_profile,
    merge_box_body_fold_profile,
    profile_to_fold_segments as box_body_profile_to_fold_segments,
)
from .receiving_quantity_versions import (
    SCHEMA, SCHEMA_V2, SCHEMA_V3, QUANTITY_MODE, SET_BAY_MODE,
    QuantityModel, positive_piece_count, quantity_inherited_nfb_brand_conflicts,
    project_operator_quantity_version_controls, project_operator_quantity_live_selected_version,
    normalize_quantity_snapshot, quantity_only_change,
)
from .assembly_geometry import (
    restore_unrelieved_endcap_material, restored_endcap_relief_delta,
    thicken_triangle_surface, MeshInterferenceDiagnostic,
    inspect_native_d4_assembly_world as inspect_operator_tail_d4_assembly_world,
    folded_mesh_from_polygon as folded_material_mid_mesh,
    place_box_body_structure_points as project_box_body_structure_world_points,
    triangle_bounds as physical_mesh_world_bounds,
    place_assembly_triangles as project_assembly_world_triangles,
)
from .manufacturing_scene_payload import (
    project_manufacturing_scene_settings_overlay,
    project_manufacturing_scene_joint_source,
    project_manufacturing_bottom_relief_structure,
)
from .manufacturing_cache_source_plan import (
    ManufacturingCacheSourcePlan, plan_manufacturing_cache_source,
    OperatorRawMaterialReusePlan, plan_operator_raw_material_reuse,
)
from .operator_quantity_validation import validate_operator_manufacturing_quantity_context
from .manufacturing_request_parts import (
    canonical_manufacturing_request_part_keys,
    selected_endcap_marking_request_part_keys,
    OperatorManufacturingPartSourcePlan, plan_operator_manufacturing_part_source,
)
from .assembly_collision_display_api import project_assembly_collision_display_audit
from .receiving_cross_bay_collision_display import (
    ReceivingSetCrossBayCollisionAudit,
    project_receiving_set_cross_bay_collision_display_audit,
    project_receiving_set_cross_bay_collision_from_preview_requests,
)
from .assembly_all_parts_collision import collision_part_display_name
from .receiving_base_display_source import (
    ReceivingBasePlateDisplaySource, inspect_receiving_base_plate_display_source,
)
from .receiving_pad_display_sources import (
    receiving_pad_assembly_display_active,
    receiving_pad_assembly_display_source_key,
    resolve_receiving_pad_assembly_display_skins,
)
from .receiving_ear_display_sources import (
    receiving_ear_assembly_display_active,
    receiving_ear_assembly_display_source_key, resolve_receiving_ear_assembly_display_skins,
)
from .project_snapshot_state import (
    normalize_authoritative_door_state, normalize_project_snapshot_authority,
    project_operator_assembly_joint_snapshot,
)
from .corner_dimension_projection import (
    RenderCornerDimensionGroup, project_render_corner_relief_measurements,
)
from .physical_sheet_editor_context import (
    PhysicalSheetEditorContext, resolve_physical_sheet_editor_context,
    resolve_selected_physical_sheet_editor_context,
    propose_operator_physical_sheet_hole_features,
)
from .operator_manual_marking import (
    MANUAL_MARK_SOURCE, is_manual_mark, is_manual_round_mark,
    create_physical_manual_round_marking,
    create_physical_manual_marking, validate_physical_manual_markings,
    first_sheet_manual_marking_supported,
)
from .operator_manual_marking_groups import (
    MANUAL_GROUP_SOURCE, is_manual_group, group_parameters,
    group_member_world_points, nearest_group_member,
    create_physical_manual_marking_group, edit_physical_manual_group,
)
from .operator_manual_marking_copy import (
    list_saved_manual_marking_copy_groups,
    project_live_manual_marking_copy_target_state,
    ManualCopyPlacementRejected,
    copy_saved_manual_marking_group_to_selected_sheet,
    verify_saved_manual_marking_copy_sources,
)
from .indicator_editor_geometry import (
    resolve_operator_indicator_editor_components,
    resolve_indicator_editor_components,
    resolve_indicator_box_editor_geometry,
    resolve_indicator_door_editor_geometry,
)
from .receiving_endcap_feature_preview import receiving_endcap_feature_preview_shapes
from .receiving_ear_side_preview import project_receiving_ear_side_piece_2d_preview
from .receiving_base_fixing_plate_geometry import (
    FixingPlateSourcePreview2D, project_receiving_fixing_plate_source_2d,
)
from .receiving_single_bay_door_snapshot import (
    project_receiving_single_bay_door_controls, commit_receiving_single_bay_door_controls,
)
from .receiving_nfb_verified_scope import (
    NfbCsvVerifiedPhysicalSite, NfbCsvVerifiedExportScope,
    NfbCsvVerifiedSelectorProof, resolve_verified_csv_v5_export_scope,
    capture_verified_csv_v5_pair_display_proof, verified_csv_v5_operator_label,
)
from .receiving_nfb_v5_source_preview import (
    ReceivingNfbV5SourcePreview, ReceivingNfbV5SourcePreviewCache,
    ReceivingNfbV5ModelCatalogSnapshot,
    project_receiving_nfb_v5_model_catalog_snapshot,
)
# Indexed legacy DXF source is read-only. This API does not authorize CUTTING.
from .receiving_nfb_2d_preview import NfbDxfPreviewCache, Nfb2DViewport
from .receiving_inner_door_inventory import (
    ReceivingInnerDoorInventoryLayer, resolve_receiving_inner_door_preview_inventory,
)
from .receiving_inner_door_editor import (
    InnerDoorHoleEditorContext, resolve_inner_door_hole_editor_context,
    resolve_receiving_upper_inner_door_editor_part_key,
)
from .manufacturing_legacy_export_guard import (
    has_submitted_nfb_in_current_snapshot,
    assert_legacy_nfb_export_scope_safe,
)
from .manufacturing_selected_export import (
    save_selected_resolved_manufacturing_dxf,
    selected_export_manufacturing_policy,
    SelectedResolvedExportRoute,
    plan_selected_resolved_export_route,
    plan_unconfigured_receiving_base_export_retry,
    resolve_saved_vault_marked_head_export,
    resolve_saved_vault_marked_endcap_export,
    require_current_selected_export_operator_source,
)
from .manufacturing_export_selection import (
    normalize_operator_selected_export_flags,
    resolved_export_intention_key,
    select_resolved_export_geometry,
    resolve_receiving_bay_local_export_geometry,
    resolve_receiving_bound_bay_export_geometry,
    logical_part_present,
    selected_project_export_flags,
)
from . import manufacturing_verification as _manufacturing_verification
from . import manufacturing_export as _manufacturing_export
from . import manufacturing_requests as _manufacturing_requests
from . import manufacturing_render as _manufacturing_render
from .contracts import (
    FinalMaterialCollisionPart,
    BasePlatePartSpec,
    BoxBodyPartSpec,
    DoorPartSpec,
    EndCapPartSpec,
    FeatureLike,
    FoldProfileSegment,
    IndicatorBoxPartSpec,
    ManufacturingContext,
    ManufacturingPolicy,
    PartExportResult,
    PartSpec,
    WirePullBoxSpec,
)
# Hole Editor physical draft transformations use the original canonical owners.
# The GUI stages returned immutable Features through its existing Session.
from .sheetmetal_feature_reference import (
    feature_with_reference_anchor as operator_hole_feature_with_reference_anchor,
    feature_with_process as operator_hole_feature_with_process,
    move_feature_by_reference_distance as operator_hole_move_feature_by_reference_distance,
    normalize_operator_hole_reference_distance,
    reference_distances as project_operator_hole_reference_distances,
)
from .sheetmetal_feature_surface import (
    feature_is_within_surface as operator_hole_feature_is_within_surface,
    move_feature_within_surface as operator_hole_move_feature_within_surface,
)
from .sheetmetal_features import (
    BoxBodyFaceContext,
    CircleFeature,
    DoorIndicatorContext,
    FeatureAnchor,
    ProfileFeature,
    RectFeature,
    box_body_face_contexts_from_strip,
    feature_finished_point,
    feature_to_legacy_hole,
    legacy_hole_to_feature,
    resolve_door_indicator_layout,
    door_enclosure_reference_guide as project_operator_door_enclosure_reference_guide,
    door_enclosure_reference_offsets as project_operator_door_enclosure_reference_offsets,
    CanvasTransform,
    ResolvedCircle,
    ResolvedRect,
    feature_reference_anchor as _hole_editor_feature_reference_anchor,
    feature_reference_point as _hole_editor_feature_reference_point,
    hit_test_resolved_features as _hole_editor_hit_test_resolved_features,
    resolve_surface_features as _hole_editor_resolve_surface_features,
)
from .door_indicator_position_transactions import (
    project_operator_door_indicator_position,
    propose_operator_door_indicator_offset_candidate,
)
from .sheetmetal_corner_policy import (
    box_body_height_from_corner_policies as project_operator_box_body_finished_height,
    normalize_corner_selection as operator_normalize_corner_selection,
)
from .sheetmetal_drawing import (
    resolved_features_to_primitives as project_operator_resolved_feature_drawing_primitives,
)
from .sheetmetal_geometry import (
    EndCapAssemblySemantics,
    FourCornerTypePolicy,
    Vec2,
    resolve_endcap_policy_assembly_semantics,
)
from .sheetmetal_part_adapters import (
    base_plate_blank_dimensions,
    build_box_body_result_from_fold_profile,
    build_door_result,
    build_unknown_door_result,
    build_finished_reference_guide,
    door_layout_part_key,
    project_operator_receiving_base_plate_pattern_choices,
)
from .cabinet_types import policy as cabinet_family_policy
from .cabinet_types.policy import door_material_frame_width, box_body_symmetry_allowed
from .cabinet_types.registry import resolve_cabinet_type
from .certified_relief_registry import (
    build_relief_promotion_candidate,
    operator_relief_promotion_candidate_eligible,
    load_external_relief_rule_records as operator_load_certified_relief_rule_records,
    _validate_editable_rule_record as validate_operator_relief_registry_rule_record,
    normalize_operator_relief_topology_levels,
    normalize_operator_relief_formula_sample,
    evaluate_relief_formula_record as evaluate_operator_relief_registry_formula_record,
    save_relief_rule_candidate as save_operator_relief_registry_candidate,
    promote_relief_rule_candidate as promote_operator_relief_registry_candidate,
)
# Fold Designer's certified CornerType seed is the original Registry-backed owner.
from .corner_type_ui import (
    known_model_corner_state as operator_known_model_corner_state,
    normalize_custom_model_name as operator_normalize_custom_model_name,
)

# Public, identity-preserving Engine operator Family policy projections.
# GUI adapters must not import the private Family policy owner directly.
operator_canonical_family_name = cabinet_family_policy.canonical_family_name

operator_family_fixes_box_body_structure = cabinet_family_policy.family_fixes_box_body_structure
operator_box_body_profile_uses_outside_dimensions = cabinet_family_policy.box_body_profile_uses_outside_dimensions
operator_supports_bottom_wrap_controls = cabinet_family_policy.supports_bottom_wrap_controls
operator_endcap_fw_profile_uses_material_dimensions = cabinet_family_policy.endcap_fw_profile_uses_material_dimensions




from .operator_door_blank_projection import project_operator_door_blank_dimensions
from .operator_round_hole_projection import (
    OperatorRoundHolePreview, nearest_operator_round_hole_neighbor_index,
    plan_operator_round_hole_preview, operator_round_hole_default_center_distance,
)
# GUI round-hole spacing fields use the same Engine geometric conversions
# as the canonical physical-feature reference owner.
from .sheetmetal_feature_reference import (
    circle_center_distance_from_gap as operator_round_hole_center_distance_from_gap,
    circle_gap_from_center_distance as operator_round_hole_gap_from_center_distance,
)
from .operator_hole_editor_projection import (
    OperatorHoleEditorGeometry,
    project_operator_hole_editor_door,
    select_legacy_quantity_door_hole_source,
    project_operator_hole_editor_door_cell,
    project_operator_hole_editor_box_body_face,
    project_operator_hole_editor_endcap,
    project_operator_quantity_endcap_hole_editor_geometry,
    project_operator_hole_editor_base_plate,
)
from .operator_door_cell_projection import (
    project_operator_door_cell_result,
    project_operator_door_cell_features,
    project_operator_door_cell_baseline,
)
from .operator_endcap_blank_projection import (
    project_operator_endcap_blank_dimensions,
    read_operator_baseline_fold_defaults,
)
from .display_dimensions import (
    resolve_live_operator_finished_dimensions,
    folded_outside_envelope as project_operator_folded_outside_envelope,
    OperatorDimensionGuidePlan, project_operator_dimension_guides,
)
from .live_cabinet_family import (
    require_selected_export_matching_operator_family,
    resolve_live_cabinet_family, resolve_operator_manufacturing_family_source,
    operator_resolve_legacy_baseline_manufacturing_family,
)
from .assembly_mesh_profiles import (
    resolve_material_mesh_profiles, project_operator_3d_mesh_profiles,
)
from .operator_settings_fold_plan import (
    plan_operator_settings_fold_profiles, build_operator_default_part_fold_profiles,
)
from .standard_part_fold_profiles import build_standard_part_fold_profiles
from .standard_part_fold_readback import read_standard_part_fold_profiles
from .custom_part_catalog import (
    PREFIX as CUSTOM_PART_PREFIX, PRESET as CUSTOM_PART_PRESET,
    CustomPartCatalog, is_custom_part, custom_part_only_change, resolve_custom_part_catalog,
)
from .custom_fold_api import (
    descriptor_from_snapshot, build_custom_part_profiles, custom_part_spec, custom_saved_part_inputs,
    project_operator_custom_fold_save_profiles,
)
# The custom Hole Editor must consume exactly the manufactured feature plane.
from .custom_fold_manufacturing import custom_fold_feature_context
from .keyed_fold_reconciliation import merge_keyed_fold_profiles
from .relief_commit_policy import (
    endcap_relief_solution_committable, endcap_relief_transaction_committable,
)
from .endcap_assembly_resolution import (
    solve_endcap_assembly_relief, endcap_relief_solution_diagnostic,
)
from .manufacturing_cache_signature import (
    canonical_manufacturing_signature_value, manufacturing_state_fingerprint,
)
from .physical_part_navigation import project_physical_part_navigation_rows
from .physical_part_identity import (
    is_box_body_physical_piece_key, is_derived_physical_part_key,
    door_display_part_role, OperatorHoleEditorRoute,
    project_operator_hole_editor_route,
)
from .independent_part_view_mesh import (
    IndependentPartViewMesh, project_independent_part_view_mesh,
)
from .operator_tail_lower_v_first_bends import (
    TAIL_LOWER_V_FIRST_BENDS_KEY,
    project_operator_tail_lower_v_first_bend_options,
    commit_operator_tail_lower_v_first_bends,
    validate_operator_tail_lower_v_first_bends,
    project_operator_tail_lower_v_first_bend_status,
)
from .operator_tail_lower_v import (
    TAIL_LOWER_V_SNAPSHOT_KEY, normalize_operator_tail_lower_v_choice,
    project_operator_tail_lower_v_settings, commit_operator_tail_lower_v_choice,
    project_operator_tail_lower_v_2d_render,
    project_operator_tail_lower_v_preview_render, tail_lower_v_preview_mesh,
    tail_lower_v_first_stage_mesh, tail_lower_v_middle_stage_mesh,
    reject_tail_lower_v_preview_for_dxf,
)

from .part_dimension_projection import (
    DoorPartProjection, door_part_projections, project_part_dimensions,
)

from .fold_designer_baseline_api import (
    fold_designer_secondary_scene_rows, query_fold_designer_baseline_rows,
    project_finished_features_to_legacy_renderer_holes,
)

from .manufacturing_baseline_policy import (
    resolve_policy,
    _resource_root,
    _expected_baseline_path,
    _indicator_shared_expected_path,
    expected_shared_indicator_baselines,
    _indicator_shared_existing_path,
    expected_baseline_path_for,
    expected_endcap_feature_baseline,
    receiving_baseline_source_stamp,
    require_verified_operator_baseline_sources,
    _baseline_path,
    _extract_endcap_shared_6p4_mother_rule,
    _divider_post_relief_center_frame,
    apply_divider_endcap_shared_6p4_datum,
    _door_baseline_model_name,
    _endcap_baseline_feature_model_name,
    _door_nameplate_datum_top,
    _scoped_ae_resource_root,
    _supported_kwargs,
    _call,
    _has_named_parameter,
)

from .indicator_box_marking_layout import (
    IndicatorBoxMarkingLayout, project_indicator_box_marking_layout,
)

from .manufacturing_door_indicator import (
    _resolved_door_params,
    _resolved_door_corner_policy,
    door_finished_face_size,
    door_indicator_offset_for_finished_center,
    indicator_box_unfolded_size,
    indicator_box_finished_face_size,
    indicator_box_opening_size,
    indicator_small_door_finished_size,
    indicator_box_opening_feature,
    validate_door_indicator_fit,
    validate_operator_indicator_state_fit,
    _validate_door_part_indicator_fit,
    indicator_small_door_spec,
    indicator_small_door_operator_spec,
    indicator_small_door_unfolded_size,
)

from .manufacturing_endcap_compat import (
    _as_feature,
    _door_features_for_legacy_engine,
    _endcap_feature_kwargs,
    _legacy_endcap_holes,
    _endcap_scalar,
    resolve_endcap_request,
    _baseline_endcap_holes_for_request,
    _merge_baseline_endcap_holes,
    _scene_with_authoritative_fold_profiles,
)

def apply_cabinet_family_endcap_policy(
    policy, part_key, *, family_source=None, thickness=None, structure_state=None,
):
    """Engine-only EndCap family geometry; preserve operator Corner selections.

    Receiving computes its effective lower material FW from the authoritative
    family/topology state.  Non-EndCap and other cabinet families are unchanged.
    """
    if policy is None or str(part_key) not in {"head", "tail"}:
        return policy
    if not cabinet_family_policy.supports_bottom_wrap_controls(family_source):
        return policy
    # T is a physical manufacturing source: GUI must forward the original
    # operator value, not pre-coerce bool/NaN into a plausible factory T.
    # Keep the historical default only for callers explicitly omitting T.
    t = normalize_operator_source_dimension(
        ae.T if thickness is None else thickness, field="t",
    )
    default_fw = float(policy.bottom_fw if policy.bottom_fw is not None else policy.fw)
    return replace(
        policy,
        bottom_fw=cabinet_family_policy.effective_endcap_bottom_fw(
            family_source, structure_state,
            thickness=t, default_fw=default_fw,
        ),
    )


def resolve_operator_fold_designer_payload_corner_policy(
    corner_state, part_key, fw, *, known_family=None, unknown=False,
    family_source=None, structure_state=None, thickness=None,
):
    """Resolve Fold Designer manufacturing corners in one Engine-owned call.

    Complete operator selections win. Only known models with missing corners
    may use Certified Registry family defaults. After selection, Receiving
    EndCap lower FW follows the original Family/BoxBody structure authority.
    Neither the source nor a second preview/export policy is mutated.
    """
    if type(unknown) is not bool:
        raise ValueError("Fold Designer corner model identity must be boolean")
    policy = corner_policy_from_payload(corner_state, part_key, fw)
    if policy is None and not unknown:
        # Derive the fallback Family only when the manual source is incomplete.
        # Fold Designer must never read a host-only Family helper before this
        # authoritative Engine decision. Explicit API callers remain supported.
        resolved_family = (
            known_family if known_family is not None
            else cabinet_family_policy.canonical_family_name(family_source)
        )
        policy = corner_policy_from_payload(
            corner_state, part_key, fw, known_family=resolved_family,
        )
    return apply_cabinet_family_endcap_policy(
        policy, part_key, family_source=family_source,
        structure_state=structure_state, thickness=thickness,
    )

def resolve_operator_snapshot_corner_policy(
    part_key, *, corner_state=None, input_snapshot=None,
    settings_values=None, endcap_fw_state=None,
):
    """Resolve saved Phase6 operator corners using the canonical Engine policy.

    GUI provides the raw operator state only.  No preview-derived dimensions,
    new Relief formula, or manufacturing certification is introduced.
    Incomplete saved corner state remains absent rather than invented.
    """
    from .corner_type_ui import policy_from_corner_state

    part_key = str(part_key)
    raw = dict((corner_state or {}).get(part_key, {}) or {})
    corner_keys = ("bottom_left", "bottom_right", "top_left", "top_right")
    if not all(key in raw for key in corner_keys):
        return None
    selections = {
        key: endcap_corner_selection_from_raw(raw[key])
        for key in corner_keys
    }

    snapshot = dict(input_snapshot or {})
    snapshot.update(dict(settings_values or {}))
    snapshot["endcap_fw"] = (
        normalize_endcap_fw_state(snapshot)
        if endcap_fw_state is None else endcap_fw_state
    )

    def legacy_number(value, default):
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    fw = (
        resolve_endcap_fw(snapshot, part_key)
        if part_key in ENDCAP_FW_PARTS
        else legacy_number(snapshot.get("fw", 25), 25)
    )
    try:
        if (
            part_key in ENDCAP_FW_PARTS
            and cabinet_family_policy.supports_bottom_wrap_controls(snapshot)
        ):
            thickness = legacy_number(snapshot.get("t", 2.0), 2.0)
            return FourCornerTypePolicy(
                bottom_left=selections["bottom_left"],
                bottom_right=selections["bottom_right"],
                top_left=selections["top_left"],
                top_right=selections["top_right"],
                fw=float(fw),
                bottom_fw=cabinet_family_policy.effective_endcap_bottom_fw(
                    snapshot,
                    snapshot.get("box_body_structure"),
                    thickness=thickness,
                    default_fw=float(fw),
                ),
            )
    except Exception:
        # Preserve the existing optional Family projection fallback. This
        # does not convert a preview policy into production authorization.
        pass
    return policy_from_corner_state(selections, fw=fw)

def map_door_features_to_unfolded_material(
    spec: DoorPartSpec, context: ManufacturingContext | None = None,
):
    """Canonical Engine-owned finished-face → unfolded-material feature map.

    The FinalScene builder consumes this exact manufacturing geometry.  A
    trusted export verifier may compare source-attested features with it,
    but must not independently derive feature offsets or bend compensation.
    """
    return tuple(_door_features_for_legacy_engine(spec, context))


from .divider_manufacturing import resolve_family_divider_reliefs
from .assembly_collision import (
    apply_verified_joint_cut_to_part, apply_verified_joint_cut_to_owner,
)
from .assembly_collision import (
    serialize_joint_relief_polygons, restore_joint_relief_cut_geometry,
)
from .endcap_verified_replay import replay_resolved_endcap_render
from .assembly_geometry import (build_joint_world_geometry, _has_integral_dwd_fold_owner as project_integral_box_body_formed_skin_eligible)
from .assembly_geometry_folded_mesh import (
    expand_box_body_fw_world_mid, shift_multistage_terminal_fold_world_mid,
    fit_receiving_left_zl1_world_mid,
)
from .assembly_joint import (
    side_wrap_target_corners, resolve_box_body_piece_solver_key,
    joint_relief_state_item_matches, resolve_manufacturing_joint_graph,
    migrate_legacy_snapshot_joints as migrate_operator_assembly_joint_snapshot,
    project_operator_user_assembly_joint_parts,
    project_operator_endcap_joint_edge_policies,
)
from .assembly_joint import joint_registry_diagnostic_info
# Main-window AssemblyJoint workspace commit is an Engine transaction.
from .assembly_intent_transactions import (
    commit_box_assembly_joint_state as commit_operator_box_assembly_joint_state,
)

# Operator-added AssemblyJoint creation/removal commits are copy-on-write
# transactions from the canonical Joint owner.  GUI cannot construct joints.
from .assembly_joint import (
    add_user_assembly_joint as commit_operator_user_assembly_joint,
    delete_user_assembly_joint as remove_operator_user_assembly_joint,
)

from .manufacturing_relief_evidence import resolve_manufacturing_relief_evidence
from .receiving_nfb_assembly import resolve_receiving_nfb_assembly_parts
from .resolved_manufacturing_parts import materialize_resolved_manufacturing_parts
from .explicit_joint_pipeline import (
    EXPLICIT_JOINT_PIPELINE_STAGES,
    ExplicitJointPipelineOps,
    ExplicitJointPipelineRequest,
    ExplicitJointCandidateInventory,
    ExplicitJointOwnerDecision,
    normalize_candidate_inventory,
    decide_owner_registry,
    query_world_geometry,
    solve_explicit_joint_candidate,
    apply_resolved_cut,
    assemble_diagnostics_evidence,
    assemble_mutation_result,
    resolve_explicit_joint_reliefs,
    resolve_manufacturing_explicit_joint_reliefs,
)
from .assembly_placement import (
    SCENE_ASSEMBLY_PLACEMENTS, resolve_legacy_door_cell_scene_placement,
    resolve_scene_assembly_placement,
)
from .manufacturing_render_data import (
    FoldGuide,
    fold_guides_from_final_scene,
    MaterialSegment,
    UnfoldedBlankTopology,
    _profile_material_segments,
    PartRenderData,
    collision_part_from_render_data,
    UnfoldedBlankInfo,
    _measure_one_unfolded_blank,
    measure_unfolded_blanks,
    project_operator_main_blank_summary_dimensions,
    BoxBodyPieceRenderData,
    BoxBodyStructureRenderData,
    material_polygon_from_final_scene,
    _translated_scene,
    _exploded_box_body_preview,
)

from .manufacturing_scene_orchestration import (
    build_part_scene,
    build_inner_door_panel_render_data,
    build_inner_door_frame_render_data,
    build_box_body_divider_render_data,
    build_box_body_structure_render_data,
    generate_box_body_structure_parts,
    _resolved_endcap_bottom_joint_relation,
    _replace_receiving_bottom_relief_from_registry,
    _unfolded_topology_for_spec,
    build_part_render_data,
)

def resolve_standard_cabinet_topology(spec):
    """Engine-owned standard assembly projection from explicit Family source."""
    return cabinet_family_policy.resolve_standard_cabinet_topology(spec)


def wire_pull_selectable_face_ids(geometry):
    """Return supported physical face IDs from the shared resolved scene."""
    from .cabinet_types.wire_pull_face_selection import selectable_face_ids
    return selectable_face_ids(geometry)


def wire_pull_selectable_face_render_part(geometry, identity):
    """Physical presentation owner of a logical selectable face."""
    from .cabinet_types.wire_pull_face_selection import selectable_face_render_part
    return selectable_face_render_part(geometry, identity)


def wire_pull_body_outer_face_triangle_indices(geometry, identity):
    """Project a selected body exterior as indices of existing Engine triangles."""
    from .cabinet_types.wire_pull_face_selection import body_outer_face_triangle_indices
    return body_outer_face_triangle_indices(geometry, identity)


def project_wire_pull_rear_flat_cover_nominal_dimensions(geometry, identity):
    """Read-only nominal rear flat-cover planar size from the resolved skin."""
    from .cabinet_types.wire_pull_face_selection import project_rear_flat_cover_nominal_dimensions
    return project_rear_flat_cover_nominal_dimensions(geometry, identity)


def project_wire_pull_left_flat_cover_nominal_dimensions(geometry, identity):
    """Read-only left flat-cover size from the existing physical MountFace."""
    from .cabinet_types.wire_pull_face_selection import project_left_flat_cover_nominal_dimensions
    return project_left_flat_cover_nominal_dimensions(geometry, identity)


def project_wire_pull_right_flat_cover_nominal_dimensions(geometry, identity):
    """Measure the right box-body outer skin for an overlay proposal."""
    from .cabinet_types.wire_pull_face_selection import project_right_flat_cover_nominal_dimensions
    return project_right_flat_cover_nominal_dimensions(geometry, identity)


def resolve_wire_pull_right_flat_cover_check(snapshot, *, cover_thickness_mm=None):
    """Resolve a detached right overlay CHECK from the project source."""
    from .cabinet_types.wire_pull_project import resolve_right_flat_cover_check
    return resolve_right_flat_cover_check(snapshot, cover_thickness_mm=cover_thickness_mm)


def resolve_wire_pull_left_flat_cover_check(snapshot, *, cover_thickness_mm=None):
    """Source-owned left overlay geometry CHECK, never manufacturing admission."""
    from .cabinet_types.wire_pull_project import resolve_left_flat_cover_check
    return resolve_left_flat_cover_check(snapshot, cover_thickness_mm=cover_thickness_mm)


def resolve_wire_pull_rear_flat_cover_check(snapshot, *, cover_thickness_mm=None):
    """Source-owned five-part rear overlay geometry CHECK, no save or DXF admission."""
    from .cabinet_types.wire_pull_project import resolve_rear_flat_cover_check
    return resolve_rear_flat_cover_check(snapshot, cover_thickness_mm=cover_thickness_mm)


def propose_wire_pull_left_flat_cover_fixed_pair_check(project_path, *, expected_source_sha256,
        identity, group_id, axis, host_feature, cover_feature):
    """Detached source-bound left fixed pair CHECK; no save or export authority."""
    from .cabinet_types.wire_pull_left_pair_check import propose
    return propose(project_path,expected_source_sha256=expected_source_sha256,identity=identity,
        group_id=group_id,axis=axis,host_feature=host_feature,cover_feature=cover_feature)


def propose_wire_pull_rear_flat_cover_fixed_holes_check(snapshot, identity):
    """Detached single-rear fixed pair CHECK, no save or DXF authorization."""
    from .cabinet_types.wire_pull_holes import propose_rear_flat_cover_fixed_holes_check
    return propose_rear_flat_cover_fixed_holes_check(snapshot, identity)


def propose_wire_pull_rear_flat_cover_seal_check(snapshot, *, expected_snapshot, identity,
        rail_direction, rail_offset_mm, opposite_diagonal):
    """Detached single confirmed rear cover seal proof; no persistence or export authority."""
    from .cabinet_types.wire_pull_rear_seal_check import preview
    return preview(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                   rail_direction=rail_direction, rail_offset_mm=rail_offset_mm,
                   opposite_diagonal=opposite_diagonal)


def confirm_wire_pull_rear_flat_cover_fixed_holes(snapshot, *, identity, selected_group_ids):
    """Persist only the confirmed stable IDs; geometry re-resolves on project Open."""
    from .cabinet_types.wire_pull_project import confirm_rear_flat_cover_fixed_holes
    return confirm_rear_flat_cover_fixed_holes(
        snapshot, identity=identity, selected_group_ids=selected_group_ids,
    )


def pick_wire_pull_selectable_face(geometry, ray_origin, ray_direction):
    """Pick the nearest supported physical face in the shared Engine scene."""
    from .cabinet_types.wire_pull_face_selection import pick_selectable_face
    return pick_selectable_face(geometry, ray_origin, ray_direction)


def set_wire_pull_rear_opening(proposal, *, flat_bounds):
    """Explicit canonical flat (left, bottom, right, top) in mm; None cancels."""
    from .cabinet_types.wire_pull_holes import set_rear_opening
    return set_rear_opening(proposal, flat_bounds)


def wire_pull_rear_opening_bounds(proposal):
    """Return the Engine-owned canonical rear opening bounds, or None."""
    from .cabinet_types.wire_pull_holes import rear_opening_bounds
    return rear_opening_bounds(proposal)


def set_wire_pull_right_opening(proposal, *, flat_bounds):
    """Replace the operator-entered CUTTING rectangle on the actual right MountFace."""
    from .cabinet_types.wire_pull_holes import set_right_opening
    return set_right_opening(proposal, flat_bounds)


def wire_pull_right_opening_bounds(proposal):
    """Return the Engine-owned canonical right-side opening bounds, or None."""
    from .cabinet_types.wire_pull_holes import right_opening_bounds
    return right_opening_bounds(proposal)


def set_wire_pull_left_opening(proposal, *, flat_bounds):
    """Replace the operator-entered CUTTING rectangle on the actual left MountFace."""
    from .cabinet_types.wire_pull_holes import set_left_opening
    return set_left_opening(proposal, flat_bounds)


def wire_pull_left_opening_bounds(proposal):
    """Return the Engine-owned canonical left-side opening bounds, or None."""
    from .cabinet_types.wire_pull_holes import left_opening_bounds
    return left_opening_bounds(proposal)


def set_wire_pull_left_split_openings(proposal, *, openings):
    """Replace explicit stable-ID rectangles on the actual left MountFace."""
    from .cabinet_types.wire_pull_holes import set_left_split_openings
    return set_left_split_openings(proposal, openings)


def wire_pull_left_split_openings(proposal):
    """Return Engine-owned left split-opening IDs and canonical UV bounds."""
    from .cabinet_types.wire_pull_holes import left_split_openings
    return left_split_openings(proposal)


def remove_wire_pull_left_split_opening(proposal, *, opening_id):
    """Remove one named split opening without changing other source features."""
    from .cabinet_types.wire_pull_holes import remove_left_split_opening
    return remove_left_split_opening(proposal, opening_id)


def set_wire_pull_head_opening(proposal, *, flat_bounds):
    """Replace the operator-entered CUTTING rectangle on canonical head/outer."""
    from .cabinet_types.wire_pull_holes import set_head_opening
    return set_head_opening(proposal, flat_bounds)


def wire_pull_head_opening_bounds(proposal):
    """Return the Engine-owned canonical head/outer opening bounds, or None."""
    from .cabinet_types.wire_pull_holes import head_opening_bounds
    return head_opening_bounds(proposal)


def set_wire_pull_tail_opening(proposal, *, flat_bounds):
    """Replace the operator-entered CUTTING rectangle on canonical tail/outer."""
    from .cabinet_types.wire_pull_holes import set_tail_opening
    return set_tail_opening(proposal, flat_bounds)


def wire_pull_tail_opening_bounds(proposal):
    """Return the Engine-owned canonical tail/outer opening bounds, or None."""
    from .cabinet_types.wire_pull_holes import tail_opening_bounds
    return tail_opening_bounds(proposal)


def propose_wire_pull_holes_with_rear_opening(
    spec, options=None, *, flat_bounds, manual=(), overrides=(), additions=(), removed=(), sizes=()
):
    """Replace/clear the opening in Engine-owned source before proposal validation."""
    from .cabinet_types.wire_pull_holes import HoleOptions, propose_with_rear_opening
    return propose_with_rear_opening(
        spec, HoleOptions() if options is None else options, flat_bounds=flat_bounds,
        manual=manual, overrides=overrides, additions=additions, removed=removed, sizes=sizes,
    )


_UNSET_LEFT_OPENING_BOUNDS = object()
_UNSET_HEAD_OPENING_BOUNDS = object()
_UNSET_TAIL_OPENING_BOUNDS = object()


def propose_wire_pull_holes_with_openings(
    spec, options=None, *, rear_bounds, right_bounds,
    left_bounds=_UNSET_LEFT_OPENING_BOUNDS,
    head_bounds=_UNSET_HEAD_OPENING_BOUNDS,
    tail_bounds=_UNSET_TAIL_OPENING_BOUNDS,
    manual=(), overrides=(), additions=(), removed=(), sizes=(),
):
    """Build one candidate from supported body and endcap opening sources.

    Omitting ``left_bounds``, ``head_bounds`` or ``tail_bounds`` keeps that source for
    validation; pass None to clear the corresponding source explicitly.
    """
    from .cabinet_types.wire_pull_holes import HoleOptions, propose_with_openings
    kwargs = {
        "rear_bounds": rear_bounds,
        "right_bounds": right_bounds,
        "manual": manual,
        "overrides": overrides,
        "additions": additions,
        "removed": removed,
        "sizes": sizes,
    }
    if left_bounds is not _UNSET_LEFT_OPENING_BOUNDS:
        kwargs["left_bounds"] = left_bounds
    if head_bounds is not _UNSET_HEAD_OPENING_BOUNDS:
        kwargs["head_bounds"] = head_bounds
    if tail_bounds is not _UNSET_TAIL_OPENING_BOUNDS:
        kwargs["tail_bounds"] = tail_bounds
    return propose_with_openings(
        spec, HoleOptions() if options is None else options, **kwargs,
    )


def wire_pull_default_hole_options():
    """Return the Engine-owned standard hole configuration for operator forms."""
    from .cabinet_types.wire_pull_holes import HoleOptions
    return HoleOptions()



def wire_pull_new_project_hole_options():
    """Engine defaults for new standard projects; legacy readers remain unchanged."""
    from .cabinet_types.wire_pull_holes import FIXED_LAYOUT_SPAN_TIERS, HoleOptions
    return HoleOptions(fixed_layout=FIXED_LAYOUT_SPAN_TIERS)


def is_wire_pull_project_snapshot(snapshot):
    from .cabinet_types.wire_pull_project import is_wire_pull_project_snapshot as identify
    return identify(snapshot)


def build_wire_pull_project_snapshot(spec, proposal):
    from .cabinet_types.wire_pull_project import build_wire_pull_project_snapshot as build
    return build(spec, proposal)


_WIRE_PULL_ANCHOR_FACES_UNSET = object()


def supports_wire_pull_hole_defaults_source(snapshot):
    """Read-only operation availability; the edit still validates the source."""
    from .cabinet_types.wire_pull_project import supports_wire_pull_hole_defaults_source as supports
    return supports(snapshot)


def propose_wire_pull_hole_defaults(snapshot, *, expected_snapshot, defaults,
                                    anchor_faces=_WIRE_PULL_ANCHOR_FACES_UNSET):
    """Return a detached, stale-source-guarded standard hole-default edit."""
    from .cabinet_types.wire_pull_project import propose_wire_pull_hole_defaults as propose_defaults
    kwargs = {}
    if anchor_faces is not _WIRE_PULL_ANCHOR_FACES_UNSET:
        kwargs['anchor_faces'] = anchor_faces
    return propose_defaults(snapshot, expected_snapshot=expected_snapshot, defaults=defaults, **kwargs)


def edit_wire_pull_rear_fixed_left_opening_source(snapshot, *, identity, bounds):
    """Return a validated left opening edit for a confirmed rear-pair source."""
    from .cabinet_types.wire_pull_project import edit_rear_fixed_left_opening_source
    return edit_rear_fixed_left_opening_source(snapshot, identity=identity, bounds=bounds)


def edit_wire_pull_rear_flat_cover_source(snapshot, *, enabled, cover_thickness_mm=None):
    """Build a detached, validated project-source candidate; never a DXF receipt."""
    from .cabinet_types.wire_pull_project import edit_rear_flat_cover_source
    return edit_rear_flat_cover_source(snapshot, enabled=enabled, cover_thickness_mm=cover_thickness_mm)


def edit_wire_pull_right_flat_cover_source(snapshot, *, enabled, cover_thickness_mm=None):
    from .cabinet_types.wire_pull_project import edit_right_flat_cover_source
    return edit_right_flat_cover_source(snapshot, enabled=enabled, cover_thickness_mm=cover_thickness_mm)


def edit_wire_pull_left_flat_cover_source(snapshot, *, enabled, cover_thickness_mm=None):
    """Build a detached left-cover project source candidate; no DXF receipt."""
    from .cabinet_types.wire_pull_project import edit_left_flat_cover_source
    return edit_left_flat_cover_source(snapshot, enabled=enabled,
                                       cover_thickness_mm=cover_thickness_mm)


def edit_wire_pull_head_tail_flat_cover_source(snapshot, *, expected_snapshot, identity, enabled):
    """Confirm or withdraw one source-bound head/tail flat overlay CHECK."""
    if (not enabled
            and snapshot.get("wire_pull_standard", {}).get("version") == 17):
        from .cabinet_types.wire_pull_head_tail_fastener_project import withdraw_cover
        return withdraw_cover(
            snapshot, expected_snapshot=expected_snapshot, identity=identity,
        )
    from .cabinet_types.wire_pull_head_tail_flat_cover_project import edit
    return edit(snapshot, expected_snapshot=expected_snapshot, identity=identity, enabled=enabled)


def project_wire_pull_head_tail_flat_cover_source(snapshot):
    """Replay saved endcap overlays for display, with per-cover proof for v20."""
    if snapshot.get("wire_pull_standard", {}).get("version") == 20:
        from .cabinet_types.wire_pull_head_tail_flat_cover_project import _dual_validate
        _base, proposal, check = _dual_validate(snapshot)
        return proposal, check
    if snapshot.get("wire_pull_standard", {}).get("version") == 17:
        from .cabinet_types.wire_pull_head_tail_fastener_project import validate
        _base, proposal, cover_check, _band_check = validate(snapshot)
        return proposal, cover_check
    from .cabinet_types.wire_pull_head_tail_flat_cover_project import validate
    _base, proposal, check = validate(snapshot)
    return proposal, check


def confirm_wire_pull_head_tail_fastener_band_check_source(
        snapshot, *, expected_snapshot, identity, band_id, band_polygon_uv,
        centerline_uv, overlay_joint):
    """Persist operator fixed-band inputs as a source-only CHECK record."""
    from .cabinet_types.wire_pull_head_tail_fastener_project import confirm
    return confirm(
        snapshot, expected_snapshot=expected_snapshot, identity=identity,
        band_id=band_id, band_polygon_uv=band_polygon_uv,
        centerline_uv=centerline_uv, overlay_joint=overlay_joint,
    )


def project_wire_pull_head_tail_fastener_band_check(snapshot):
    """Replay a persisted fixed-band CHECK from its v16 source and inputs."""
    from .cabinet_types.wire_pull_head_tail_fastener_project import validate
    _base, proposal, cover_check, band_check = validate(snapshot)
    return proposal, cover_check, band_check


def confirm_wire_pull_head_fastener_manufacturing_source(
        snapshot, *, expected_snapshot, identity, overlay_joint, confirmed):
    """Explicitly confirm the source-bound head v17 pair CUTTING as v18."""
    from .cabinet_types.wire_pull_head_tail_fastener_manufacturing_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                   overlay_joint=overlay_joint, confirmed=confirmed)


def confirm_wire_pull_tail_fastener_manufacturing_source(
        snapshot, *, expected_snapshot, identity, overlay_joint, confirmed):
    """Explicitly confirm the source-bound tail v17 pair CUTTING as v18."""
    from .cabinet_types.wire_pull_head_tail_fastener_manufacturing_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                   overlay_joint=overlay_joint, confirmed=confirmed, side="tail")


def project_wire_pull_default_opening_bounds(snapshot, *, identity):
    """Return existing UV or a source-validated default candidate for P1."""
    from .cabinet_types.wire_pull_project import project_default_opening_bounds
    return project_default_opening_bounds(snapshot, identity=identity)


def preview_wire_pull_head_rear_corner_check(snapshot, *, amount_t):
    """Show the same head rear corner relief in the Engine's 2D and 3D."""
    from .cabinet_types.wire_pull_project import preview_head_rear_corner_check
    return preview_head_rear_corner_check(snapshot, amount_t=amount_t)


def confirm_wire_pull_head_rear_corner_check(snapshot, *, amount_t):
    from .cabinet_types.wire_pull_head_corner_project import confirm
    return confirm(snapshot, amount_t=amount_t)


def project_wire_pull_head_rear_corner_check_view(snapshot):
    from .cabinet_types.wire_pull_head_corner_project import project_view
    return project_view(snapshot)


def withdraw_wire_pull_head_rear_corner_check(snapshot):
    from .cabinet_types.wire_pull_head_corner_project import withdraw
    return withdraw(snapshot)


def preview_wire_pull_tail_rear_corner_check(snapshot, *, amount_t):
    """Show the tail's own rear pair through canonical 2D and 3D Engine output."""
    from .cabinet_types.wire_pull_project import preview_tail_rear_corner_check
    return preview_tail_rear_corner_check(snapshot, amount_t=amount_t)


def confirm_wire_pull_tail_rear_corner_check(snapshot, *, amount_t):
    from .cabinet_types.wire_pull_tail_corner_project import confirm
    return confirm(snapshot, amount_t=amount_t)


def project_wire_pull_tail_rear_corner_check_view(snapshot):
    from .cabinet_types.wire_pull_tail_corner_project import project_view
    return project_view(snapshot)


def withdraw_wire_pull_tail_rear_corner_check(snapshot):
    from .cabinet_types.wire_pull_tail_corner_project import withdraw
    return withdraw(snapshot)


def project_wire_pull_opening_controls(snapshot):
    """Project confirmed opening controls from the original project source."""
    from .cabinet_types.wire_pull_project import project_wire_pull_opening_controls as project
    return project(snapshot)


def project_wire_pull_plain_overlay_view_dimensions(geometry):
    """Read the actual formed assembly envelope for ordinary outside covers."""
    from .cabinet_types.wire_pull_project import project_plain_overlay_view_dimensions
    return project_plain_overlay_view_dimensions(geometry)


def resolve_wire_pull_left_mixed_l_primary_check(snapshot, *, expected_snapshot, identity, profile):
    """Detached v25 fit check. Supply ordered FoldProfileSegment material lengths.

    Use left_leg then seat (core W), or seat then right_leg. The first segment
    owns the inward -90 degree bend. The existing terminal planes must still fit.
    """
    from .cabinet_types.wire_pull_mixed_strip_junction_check import resolve_l_primary
    return resolve_l_primary(snapshot, expected_snapshot=expected_snapshot,
                             identity=identity, profile=profile)


def resolve_wire_pull_left_mixed_flat_primary_check(
        snapshot, *, expected_snapshot, identity, seat_mm, body_screw_rows=()):
    """Check an explicit single flat seat against saved mixed-strip terminals.

    Returns detached physical geometry only; does not confirm or export a project.
    """
    from .cabinet_types.wire_pull_mixed_strip_junction_check import resolve_flat_primary
    return resolve_flat_primary(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                                seat_mm=seat_mm, body_screw_rows=body_screw_rows)


def confirm_wire_pull_left_mixed_flat_primary_check(snapshot, *, expected_snapshot, identity, seat_mm):
    """Save flat CHECK inputs and identity, not manufactured geometry."""
    from .cabinet_types.wire_pull_flat_primary_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity, seat_mm=seat_mm)


def project_wire_pull_left_mixed_flat_primary_check_view(snapshot):
    """Rebuild the flat primary from its saved aperture and terminal source."""
    from .cabinet_types.wire_pull_flat_primary_project import validate
    return validate(snapshot)[1]


def project_wire_pull_left_mixed_flat_primary_workspace(snapshot):
    """Project the same revalidated CHECK geometry into the ordinary workspace."""
    from .cabinet_types.wire_pull_flat_primary_project import workspace_view
    return workspace_view(snapshot)


def withdraw_wire_pull_left_mixed_flat_primary_check(snapshot, *, expected_snapshot):
    """Restore the exact validated parent, keeping its U configuration intact."""
    from .cabinet_types.wire_pull_flat_primary_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def confirm_wire_pull_operator_l_primary_check(snapshot, *, expected_snapshot, side, seat_mm, leg_mm):
    """Check authored material lengths on the saved left mixed primary."""
    from .cabinet_types.wire_pull_l_primary_project import confirm_operator
    return confirm_operator(snapshot, expected_snapshot=expected_snapshot, side=side,
                            seat_mm=seat_mm, leg_mm=leg_mm)


def project_wire_pull_left_mixed_l_primary_workspace(snapshot):
    """Rebuild the L CHECK assembly, dimensions and operator inputs for display."""
    from .cabinet_types.wire_pull_l_primary_project import workspace_view
    return workspace_view(snapshot)


def confirm_wire_pull_left_mixed_l_primary_check(snapshot, *, expected_snapshot, identity, profile):
    """Return a new CHECK snapshot and its verified view without modifying v25."""
    from .cabinet_types.wire_pull_l_primary_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity, profile=profile)


def project_wire_pull_left_mixed_l_primary_check_view(snapshot):
    """Replay the confirmed single-bend substitution against its original layout."""
    from .cabinet_types.wire_pull_l_primary_project import validate
    return validate(snapshot)[1]


def withdraw_wire_pull_left_mixed_l_primary_check(snapshot, *, expected_snapshot):
    """Discard only the substitution, restoring the validated v25 configuration."""
    from .cabinet_types.wire_pull_l_primary_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def resolve_wire_pull_left_mixed_u_strip_junction_check(
        snapshot, *, identity, seam_u, seam_v, strip_thickness_mm, priority=None, screw_rows=(), body_screw_rows=()):
    """Resolve four cover seats over three physical U strips (CHECK only)."""
    from .cabinet_types.wire_pull_mixed_strip_junction_check import resolve
    return resolve(snapshot, identity=identity, seam_u=seam_u, seam_v=seam_v,
                   strip_thickness_mm=strip_thickness_mm, priority=priority, screw_rows=screw_rows, body_screw_rows=body_screw_rows)


def confirm_wire_pull_left_mixed_u_strip_project_check(
        snapshot, *, expected_snapshot, identity, seam_u, seam_v, strip_thickness_mm,
        priority=None, screw_rows=()):
    """Confirm the source of the mixed layout without granting DXF admission."""
    from .cabinet_types.wire_pull_mixed_strip_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                   seam_u=seam_u, seam_v=seam_v, strip_thickness_mm=strip_thickness_mm,
                   priority=priority, screw_rows=screw_rows)


def change_wire_pull_left_mixed_u_strip_project_check_priority(
        snapshot, *, expected_snapshot, priority):
    """Rebuild a saved unpaired mixed CHECK with a new continuous direction."""
    from .cabinet_types.wire_pull_mixed_strip_project import change_priority
    return change_priority(snapshot, expected_snapshot=expected_snapshot, priority=priority)


def change_wire_pull_left_mixed_u_strip_project_check_seam(snapshot, *, expected_snapshot, axis, position):
    """Rebuild one explicit seam on a saved, unpaired mixed CHECK source."""
    from .cabinet_types.wire_pull_mixed_strip_project import change_seam
    return change_seam(snapshot, expected_snapshot=expected_snapshot, axis=axis, position=position)


def project_wire_pull_left_mixed_u_strip_project_check_view(snapshot):
    """Replay the confirmed mixed layout from its operator and aperture sources."""
    from .cabinet_types.wire_pull_mixed_strip_project import project_view
    return project_view(snapshot)


def project_wire_pull_left_mixed_u_strip_workspace(snapshot):
    """Display a saved mixed CHECK in the ordinary assembly using one Engine result."""
    from .cabinet_types.wire_pull_mixed_strip_project import workspace_view
    return workspace_view(snapshot)


def withdraw_wire_pull_left_mixed_u_strip_project_check(snapshot, *, expected_snapshot):
    """Restore the original validated aperture without modifying the stored file."""
    from .cabinet_types.wire_pull_mixed_strip_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def resolve_wire_pull_right_shared_opening_strip_check(snapshot, *, identity, seam_u, strip_thickness_mm, cover_thickness_mm, screws=()):
    """Detached right-side vertical-seam CHECK; no persistence or DXF authority."""
    from .cabinet_types.wire_pull_shared_opening_strip_check import resolve_right_shared_opening_strip_check
    return resolve_right_shared_opening_strip_check(snapshot, identity=identity, seam_u=seam_u,
        strip_thickness_mm=strip_thickness_mm, cover_thickness_mm=cover_thickness_mm, screws=screws)


def resolve_wire_pull_left_shared_opening_strip_check(
        snapshot, *, expected_snapshot, identity, strip_thickness_mm, cover_thickness_mm,
        seam_u=None, seam_v=None, profile=None, screws=()):
    """Return a detached left shared-opening strip CHECK without persistence or DXF authority."""
    if snapshot != expected_snapshot:
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
    from .cabinet_types.wire_pull_shared_opening_strip_check import resolve_left_shared_opening_strip_check
    return resolve_left_shared_opening_strip_check(
        snapshot, identity=identity, seam_u=seam_u, seam_v=seam_v,
        strip_thickness_mm=strip_thickness_mm, cover_thickness_mm=cover_thickness_mm,
        profile=profile, screws=screws)


def project_wire_pull_right_shared_opening_strip_workspace(snapshot, *, expected_snapshot, identity, seam_u,
                                                    strip_thickness_mm, cover_thickness_mm=None, cover_thickness_by_id_mm=None, screws=(), screw_rows=None):
    """Read-only right-side CHECK assembly projection; never a saved/export source."""
    if screw_rows is not None:
        if screws:
            raise ValueError("WIRE_PULL_SHARED_STRIP_SCREWS_REQUIRED")
        from .cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
        screws = tuple(StripScrewPlacement(**row) for row in screw_rows)
    from .cabinet_types.wire_pull_right_shared_strip_project import _individual_thicknesses
    if (cover_thickness_mm is None) == (cover_thickness_by_id_mm is None):
        raise ValueError("WIRE_PULL_RIGHT_STRIP_CHECK_SOURCE_REQUIRED")
    cover_thickness = (_individual_thicknesses(cover_thickness_by_id_mm)
                       if cover_thickness_by_id_mm is not None else cover_thickness_mm)
    from .cabinet_types.wire_pull_shared_opening_strip_check import right_shared_opening_strip_workspace
    return right_shared_opening_strip_workspace(snapshot, expected_snapshot=expected_snapshot,
        identity=identity, seam_u=seam_u, strip_thickness_mm=strip_thickness_mm,
        cover_thickness_mm=cover_thickness, screws=screws)


def confirm_wire_pull_right_shared_corners_check_source(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm):
    """Confirm explicit replayable CHECK inputs; this is not manufacturing authority."""
    from .cabinet_types.wire_pull_right_shared_corners_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, bounds_by_cover=bounds_by_cover, max_pitch_mm=max_pitch_mm)


def project_wire_pull_right_shared_corners_check_source(snapshot):
    """Revalidate and project a saved right-cover CHECK source."""
    from .cabinet_types.wire_pull_right_shared_corners_project import validate
    return validate(snapshot)[1]


def project_wire_pull_right_shared_corners_workspace(snapshot):
    """Read the complete saved v38 CHECK workspace, without granting output."""
    from .cabinet_types.wire_pull_right_shared_corners_project import project_workspace
    return project_workspace(snapshot)


def withdraw_wire_pull_right_shared_corners_check_source(snapshot, *, expected_snapshot):
    from .cabinet_types.wire_pull_right_shared_corners_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def preview_wire_pull_right_full_pairs_workspace(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm, extra_screw_rows):
    from .cabinet_types.wire_pull_right_full_pairs_formal import preview_workspace
    return preview_workspace(snapshot, expected_snapshot=expected_snapshot, bounds_by_cover=bounds_by_cover, max_pitch_mm=max_pitch_mm, extra_screw_rows=extra_screw_rows)


def project_wire_pull_right_full_pairs_workspace(snapshot):
    from .cabinet_types.wire_pull_right_full_pairs_formal import project_workspace
    return project_workspace(snapshot)


def confirm_wire_pull_right_full_pairs_manufacturing_source(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm, extra_screw_rows, manufacturing_confirmed):
    from .cabinet_types.wire_pull_right_full_pairs_formal import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, bounds_by_cover=bounds_by_cover, max_pitch_mm=max_pitch_mm, extra_screw_rows=extra_screw_rows, manufacturing_confirmed=manufacturing_confirmed)


def withdraw_wire_pull_right_full_pairs_manufacturing_source(
    snapshot, *, expected_snapshot, include_workspace=False, expected_withdrawn_snapshot=None,
):
    """Return the exact formerly confirmed v37 CHECK, not a manufacturing grant."""
    from .cabinet_types.wire_pull_right_full_pairs_formal import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot,
                    include_workspace=include_workspace,
                    expected_withdrawn_snapshot=expected_withdrawn_snapshot)


def preview_wire_pull_saved_right_full_pairs_withdrawal(
    project_path, *, snapshot, expected_snapshot, expected_source_sha256=None,
):
    """Revalidate saved v39 before showing the original v37 CHECK candidate."""
    from .cabinet_types.wire_pull_right_full_pairs_formal import preview_saved_withdrawal
    return preview_saved_withdrawal(
        project_path, snapshot=snapshot, expected_snapshot=expected_snapshot,
        expected_source_sha256=expected_source_sha256,
    )


def resolve_wire_pull_right_shared_full_pairs_check(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm, extra_screw_rows):
    """Check explicitly supplied supplemental pairs and the full cover pattern."""
    from .cabinet_types.wire_pull_right_shared_full_pairs_check import resolve
    return resolve(snapshot, expected_snapshot=expected_snapshot, bounds_by_cover=bounds_by_cover,
                   max_pitch_mm=max_pitch_mm, extra_screw_rows=extra_screw_rows)


def resolve_wire_pull_right_shared_corners_check(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm):
    """Check explicit right-cover corner sources against real material; no export authority."""
    from .cabinet_types.wire_pull_right_shared_corners_check import resolve
    return resolve(snapshot, expected_snapshot=expected_snapshot, bounds_by_cover=bounds_by_cover, max_pitch_mm=max_pitch_mm)


def confirm_wire_pull_right_shared_strip_check_source(
        snapshot, *, expected_snapshot, identity, seam_u, strip_thickness_mm, cover_thickness_mm=None, cover_thickness_by_id_mm=None, screw_rows):
    """Persist explicitly confirmed right-side CHECK inputs, not manufacturing authority."""
    from .cabinet_types.wire_pull_right_shared_strip_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity, seam_u=seam_u,
                   strip_thickness_mm=strip_thickness_mm, cover_thickness_mm=cover_thickness_mm,
                   cover_thickness_by_id_mm=cover_thickness_by_id_mm, screw_rows=screw_rows)


def project_wire_pull_right_shared_strip_check_source(snapshot):
    """Rebuild the saved CHECK display from the original source without storing meshes."""
    from .cabinet_types.wire_pull_right_shared_strip_project import validate
    return validate(snapshot)[1]


def withdraw_wire_pull_right_shared_strip_check_source(snapshot, *, expected_snapshot):
    """Restore the exact confirmed dual-endcap snapshot."""
    from .cabinet_types.wire_pull_right_shared_strip_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def confirm_wire_pull_left_shared_opening_strip_check(
        snapshot, *, expected_snapshot, identity, strip_thickness_mm, cover_thickness_mm, screws,
        seam_u=None, seam_v=None, profile=None):
    """Confirm a detached strip layout without granting manufacturing admission."""
    if profile is not None:
        from .cabinet_types.wire_pull_shared_opening_strip_profile_project import confirm
        return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                       seam_u=seam_u, seam_v=seam_v,
                       strip_thickness_mm=strip_thickness_mm,
                       cover_thickness_mm=cover_thickness_mm, screws=screws, profile=profile)
    from .cabinet_types.wire_pull_shared_opening_strip_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity, seam_u=seam_u, seam_v=seam_v,
                   strip_thickness_mm=strip_thickness_mm, cover_thickness_mm=cover_thickness_mm, screws=screws)


def confirm_wire_pull_operator_left_shared_opening_strip_check(
        snapshot, *, expected_snapshot, identity, strip_thickness_mm, screw_rows, seam_u=None, seam_v=None):
    """Build the explicit operator CHECK using the confirmed box TH for flat covers."""
    from .cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
    if snapshot != expected_snapshot:
        raise ValueError("WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED")
    proposal, _ = project_wire_pull_opening_controls(snapshot)
    return confirm_wire_pull_left_shared_opening_strip_check(
        snapshot, expected_snapshot=expected_snapshot, identity=identity,
        seam_u=seam_u, seam_v=seam_v, strip_thickness_mm=strip_thickness_mm,
        cover_thickness_mm=proposal.spec.thickness,
        screws=tuple(StripScrewPlacement(**row) for row in screw_rows),
    )


def confirm_wire_pull_operator_left_shared_opening_strip_profile_check(
        snapshot, *, expected_snapshot, identity, strip_thickness_mm, screw_rows,
        profile_form, seat_mm, leg_mm=None, seam_u=None, seam_v=None):
    """Confirm an explicit flat or L material profile as a source-only CHECK."""
    from .contracts import FoldProfileSegment
    from .cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement

    if profile_form == 'flat':
        profile = (FoldProfileSegment(seat_mm, core='W', phase6_key='seat'),)
    elif profile_form == 'left_l':
        if leg_mm is None:
            raise ValueError('WIRE_PULL_SHARED_STRIP_PROFILE_REQUIRED')
        profile = (FoldProfileSegment(leg_mm, -90., phase6_key='left_leg'),
                   FoldProfileSegment(seat_mm, core='W', phase6_key='seat'))
    elif profile_form == 'right_l':
        if leg_mm is None:
            raise ValueError('WIRE_PULL_SHARED_STRIP_PROFILE_REQUIRED')
        profile = (FoldProfileSegment(seat_mm, -90., core='W', phase6_key='seat'),
                   FoldProfileSegment(leg_mm, phase6_key='right_leg'))
    else:
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROFILE_REQUIRED')
    if snapshot != expected_snapshot:
        raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
    proposal, _ = project_wire_pull_opening_controls(snapshot)
    screws = tuple(StripScrewPlacement(**row) for row in screw_rows)
    return confirm_wire_pull_left_shared_opening_strip_check(
        snapshot, expected_snapshot=expected_snapshot, identity=identity,
        seam_u=seam_u, seam_v=seam_v, strip_thickness_mm=strip_thickness_mm,
        cover_thickness_mm=proposal.spec.thickness, screws=screws, profile=profile)


def project_wire_pull_left_shared_opening_strip_check_view(snapshot):
    """Replay the confirmed source through the same Engine geometry owner."""
    if snapshot.get('wire_pull_standard', {}).get('version') == 40:
        from .cabinet_types.wire_pull_shared_opening_strip_profile_project import project_view
        return project_view(snapshot)
    from .cabinet_types.wire_pull_shared_opening_strip_project import project_view
    return project_view(snapshot)


def withdraw_wire_pull_left_shared_opening_strip_check(snapshot, *, expected_snapshot=None):
    """Return the exact original pre-strip box source."""
    if snapshot.get('wire_pull_standard', {}).get('version') == 40:
        from .cabinet_types.wire_pull_shared_opening_strip_profile_project import withdraw
        return withdraw(snapshot, expected_snapshot=expected_snapshot)
    from .cabinet_types.wire_pull_shared_opening_strip_project import withdraw
    return withdraw(snapshot)


def project_wire_pull_left_shared_opening_strip_workspace(snapshot):
    """Use confirmed CHECK data in the regular workbench view."""
    if snapshot.get('wire_pull_standard', {}).get('version') == 40:
        from .cabinet_types.wire_pull_shared_opening_strip_profile_project import workspace_view
        return workspace_view(snapshot)
    from .cabinet_types.wire_pull_shared_opening_strip_project import workspace_view
    return workspace_view(snapshot)


def project_wire_pull_left_split_openings(snapshot):
    """Read stable-ID left split-opening sources from a saved Project."""
    from .cabinet_types.wire_pull_project import project_wire_pull_left_split_openings as project
    return project(snapshot)


def resolve_wire_pull_left_independent_flat_covers_check(project_path, *,
        expected_source_sha256, identity, placements):
    """Detached CHECK of two or three flat covers on named saved left openings."""
    from .cabinet_types.wire_pull_independent_cover_check import preview
    return preview(project_path, expected_source_sha256=expected_source_sha256,
                   identity=identity, placements=placements)


def preview_wire_pull_head_tail_flat_cover_check(project_path, *,
        expected_source_sha256, identity):
    """Resolve one detached, source-bound head/tail flat-cover CHECK only."""
    from .cabinet_types.wire_pull_head_tail_flat_cover_check import preview
    return preview(project_path, expected_source_sha256=expected_source_sha256,
                   identity=identity)


def preview_wire_pull_head_tail_fastener_band_check(
        project_path, *, expected_source_sha256, identity, band_id,
        band_polygon_uv, centerline_uv, overlay_joint):
    """CHECK explicit paired fasteners on the saved v16 head/tail overlay.

    The band and centerline are caller-owned MountFace UV input. The Engine
    replays the saved source and matching OVERLAY Joint and returns CHECK-only
    drawings; it does not write a Project or create manufacturing features.
    """
    from .cabinet_types.wire_pull_head_tail_fastener_check import preview
    return preview(
        project_path, expected_source_sha256=expected_source_sha256,
        identity=identity, band_id=band_id, band_polygon_uv=band_polygon_uv,
        centerline_uv=centerline_uv, overlay_joint=overlay_joint,
    )


def resolve_wire_pull_head_tail_fastener_band_cut_check(snapshot):
    """Build detached paired CUTTING geometry from a validated v17 source.

    This is an Engine physical-geometry result only. It does not save the new
    features or change the CHECK-only formal-export gate.
    """
    from .cabinet_types.wire_pull_head_tail_fastener_cut import resolve
    return resolve(snapshot)


def resolve_wire_pull_dual_endcap_fastener_band_cut_check(
        project_path, *, expected_source_sha256, bands):
    """Preview physical pairs for two explicit bands on a saved v20 assembly.

    Address each band by its real (part, face) identity with its exact OVERLAY
    Joint. The detached result never confirms manufacture or saves a Project.
    """
    from .cabinet_types.wire_pull_dual_endcap_fastener_cut import resolve_saved
    return resolve_saved(project_path, expected_source_sha256=expected_source_sha256,
                         bands=bands)


def confirm_wire_pull_dual_endcap_fastener_check_source(snapshot, *, expected_snapshot, bands):
    """Confirm only the two explicit bands for a saved/replayable v23 CHECK."""
    from .cabinet_types.wire_pull_dual_endcap_fastener_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, bands=bands)


def project_wire_pull_dual_endcap_fastener_check(snapshot):
    """Recompute the checked dual CUTTING result, never a formal export permit."""
    from .cabinet_types.wire_pull_dual_endcap_fastener_project import validate
    return validate(snapshot)[1]


def project_wire_pull_dual_endcap_fastener_workspace(snapshot):
    """Show the replayed v23 CHECK or validated v24 physical parts in Main."""
    from .assembly_geometry_primitives import triangle_bounds
    from .cabinet_types.wire_pull_dual_endcap_fastener_project import validate
    from .cabinet_types.wire_pull_project import project_wire_pull_opening_controls, _bare_proposal
    from .manufacturing_contracts import (
        ManufacturingResolveResult, ManufacturingDiagnosticsResult, ManufacturingMutationResult,
        ManufacturingEffects, ManufacturingCacheReceipt,
    )
    standard = snapshot.get('wire_pull_standard', {})
    if standard.get('version') == 24:
        from .cabinet_types.wire_pull_dual_endcap_fastener_manufacturing_project import saved_export_rows
        from .cabinet_types.wire_pull_holes import (
            rear_opening_bounds, right_opening_bounds, left_opening_bounds,
            head_opening_bounds, tail_opening_bounds,
        )

        proposal, _, geometry, _ = saved_export_rows(snapshot)
        bare = _bare_proposal(proposal)
        opening_bounds = tuple(read(bare) for read in (
            rear_opening_bounds, right_opening_bounds, left_opening_bounds,
            head_opening_bounds, tail_opening_bounds,
        ))
        outside = triangle_bounds(tuple(
            triangle for part in geometry.parts for triangle in part.formed_world_triangles
        ))
        warnings = ()
    else:
        base, checked = validate(snapshot)
        proposal, opening_bounds = project_wire_pull_opening_controls(base)
        geometry, outside, warnings = checked.geometry, checked.outside_bounds, (checked.warning_code,)
    result = ManufacturingResolveResult(
        geometry, ManufacturingDiagnosticsResult(warnings=warnings),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
    )
    dimensions = (*tuple(high - low for low, high in outside), proposal.spec.thickness)
    return proposal, result, opening_bounds, dimensions


def confirm_wire_pull_dual_endcap_fastener_manufacturing_source(
        snapshot, *, expected_snapshot, identities, manufacturing_confirmed):
    """Confirm both persisted endcap pair sources for one composed DXF."""
    from .cabinet_types.wire_pull_dual_endcap_fastener_manufacturing_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identities=identities,
                   manufacturing_confirmed=manufacturing_confirmed)


def withdraw_wire_pull_dual_endcap_fastener_manufacturing_source(snapshot, *, expected_snapshot):
    """Withdraw manufacturing confirmation without losing either checked band."""
    from .cabinet_types.wire_pull_dual_endcap_fastener_manufacturing_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def withdraw_wire_pull_dual_endcap_fastener_check(snapshot, *, expected_snapshot):
    """Restore the exact v20 double-cover CHECK without either fastener band."""
    from .cabinet_types.wire_pull_dual_endcap_fastener_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def confirm_wire_pull_left_independent_covers_check_source(
        snapshot, *, expected_snapshot, identity, placements):
    """Confirm source-only independently seated covers, for CHECK only."""
    from .cabinet_types.wire_pull_independent_cover_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity, placements=placements)


def confirm_wire_pull_left_independent_cover_fixed_pairs_check_source(snapshot, *,
        expected_snapshot, identity, opening_id, corner_centers_uv, first_rotation_deg):
    """Confirm explicit corner centres on one independent cover, CHECK only."""
    from .cabinet_types.wire_pull_independent_cover_project import confirm_fixed_pairs
    return confirm_fixed_pairs(snapshot,expected_snapshot=expected_snapshot,identity=identity,
        opening_id=opening_id,corner_centers_uv=corner_centers_uv,first_rotation_deg=first_rotation_deg)


def project_wire_pull_left_independent_covers_check(snapshot):
    """Replay independently seated CHECK geometry."""
    from .cabinet_types.wire_pull_independent_cover_project import project_view
    return project_view(snapshot)


def project_wire_pull_left_independent_covers_workspace(snapshot):
    """Render both independent overlays in the normal workbench."""
    from .cabinet_types.wire_pull_independent_cover_project import workspace_view
    return workspace_view(snapshot)


def withdraw_wire_pull_left_independent_cover_check_source(snapshot, *, expected_snapshot, opening_id):
    """Withdraw one validated overlay without removing its opening or the other overlay."""
    from .cabinet_types.wire_pull_independent_cover_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot, opening_id=opening_id)


def edit_wire_pull_left_split_openings_source(
        snapshot, *, identity, openings, expected_snapshot):
    """Return a source-only, stale-snapshot-guarded left split transaction."""
    from .cabinet_types.wire_pull_project import edit_wire_pull_left_split_openings_source as edit
    return edit(snapshot, identity=identity, openings=openings,
                expected_snapshot=expected_snapshot)


def restore_wire_pull_project_snapshot(snapshot):
    from .cabinet_types.wire_pull_project import restore_wire_pull_project_snapshot as restore
    return restore(snapshot)


def read_wire_pull_ordinary_edit_proposal(snapshot):
    """Read only a validated ordinary source for generic dimensions/openings."""
    from .cabinet_types.wire_pull_project import read_wire_pull_ordinary_edit_proposal as read
    return read(snapshot)


def resolve_wire_pull_left_u_min_folded_cover_check(snapshot, *, host_identity, host_edge,
        fold_axis, profile, span, thickness, joint):
    """Return a detached CHECK only; not a saved or manufacturing source."""
    from .cabinet_types.wire_pull_folded_cover_check import resolve_left_u_min_fold_check
    return resolve_left_u_min_fold_check(snapshot, host_identity=host_identity, host_edge=host_edge,
        fold_axis=fold_axis, profile=profile, span=span, thickness=thickness, joint=joint)


def confirm_wire_pull_folded_cover_check_source(snapshot, *, host_identity, host_edge, fold_axis,
                                                  profile, span, thickness, joint):
    from .cabinet_types.wire_pull_folded_cover_project import confirm
    return confirm(snapshot,host_identity=host_identity,host_edge=host_edge,fold_axis=fold_axis,
                   profile=profile,span=span,thickness=thickness,joint=joint)


def confirm_wire_pull_operator_folded_cover_check(snapshot, *, face, edge, axis, angle,
                                                     relation, fold_length, core_length, span, thickness):
    """Build a source CHECK from explicit operator choices; no defaults."""
    from .assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource
    if (face,edge,axis,angle,relation) != ('left','u_min','X',-90,'OVERLAY'):
        raise ValueError('WIRE_PULL_FOLD_CHECK_EXPLICIT_SELECTION_UNSUPPORTED')
    profile=(FoldProfileSegment(fold_length,angle,phase6_key='fold'),
             FoldProfileSegment(core_length,None,core='core',phase6_key='core'))
    joint=AssemblyJoint('left-folded-cover:left','left-folded-cover','box_body','inner','left',
                        AssemblyJointRelation.OVERLAY,source=AssemblyJointSource.USER_ADDED,direction='-X')
    return confirm_wire_pull_folded_cover_check_source(snapshot,host_identity=('box_body',face),
        host_edge=edge,fold_axis=axis,profile=profile,span=span,thickness=thickness,joint=joint)


def replay_wire_pull_folded_cover_check_source(snapshot):
    from .cabinet_types.wire_pull_folded_cover_project import validate
    return validate(snapshot)[1]


def project_wire_pull_folded_cover_check_view(snapshot):
    """Replay the CHECK into a display-only Engine projection."""
    from .cabinet_types.wire_pull_folded_cover_project import project_check_view
    from .cabinet_types.wire_pull_folded_cover_pair_project import VERSION, validate
    if snapshot.get('wire_pull_standard', {}).get('version') == VERSION:
        base, pair = validate(snapshot)
        proposal, view, bounds = project_check_view(base)
        view = replace(view, geometry=pair.geometry,
                       diagnostics=replace(view.diagnostics, warnings=(pair.warning,)))
        return proposal, view, bounds
    return project_check_view(snapshot)


def propose_wire_pull_left_folded_cover_fixed_pair_check(
        project_path, *, expected_source_sha256, identity, group_id, host_feature, cover_feature):
    """Prove one explicit folded-cover pair, detached from save and export."""
    from .cabinet_types.wire_pull_folded_cover_pair_check import propose
    return propose(project_path, expected_source_sha256=expected_source_sha256, identity=identity,
                   group_id=group_id, host_feature=host_feature, cover_feature=cover_feature)


def confirm_wire_pull_left_folded_cover_fixed_pair_check_source(
        project_path, *, expected_source_sha256, identity, group_id, host_feature,
        cover_feature, overlay_joint):
    """Confirm explicit saved-v8 pairing input for CHECK replay only."""
    from .cabinet_types.wire_pull_folded_cover_pair_project import confirm
    return confirm(project_path, expected_source_sha256=expected_source_sha256,
                   identity=identity, group_id=group_id, host_feature=host_feature,
                   cover_feature=cover_feature, overlay_joint=overlay_joint)


def replay_wire_pull_left_folded_cover_fixed_pair_check_source(snapshot):
    """Recompute the saved pair in the existing CHECK geometry path."""
    from .cabinet_types.wire_pull_folded_cover_pair_project import validate
    return validate(snapshot)[1]


def withdraw_wire_pull_left_folded_cover_fixed_pair_check_source(snapshot, *, expected_snapshot):
    """Return the exact source CHECK without its paired holes."""
    from .cabinet_types.wire_pull_folded_cover_pair_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def confirm_wire_pull_left_folded_cover_manufacturing_source(
        project_path, *, expected_source_sha256, identity, group_id,
        overlay_joint, manufacturing_confirmed):
    """Authorize one explicitly selected, saved folded-cover pair for composed output."""
    from .cabinet_types.wire_pull_folded_cover_manufacturing_project import confirm
    return confirm(project_path, expected_source_sha256=expected_source_sha256, identity=identity,
                   group_id=group_id, overlay_joint=overlay_joint,
                   manufacturing_confirmed=manufacturing_confirmed)


def project_wire_pull_left_folded_cover_manufacturing_workspace(snapshot):
    """Display the same source-replayed assembly and bound opening coordinates."""
    from .cabinet_types.wire_pull_folded_cover_manufacturing_project import project_workspace
    return project_workspace(snapshot)


def withdraw_wire_pull_left_folded_cover_manufacturing_source(snapshot, *, expected_snapshot):
    """Return the exact v34 CHECK without manufacture confirmation."""
    from .cabinet_types.wire_pull_folded_cover_manufacturing_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def withdraw_wire_pull_folded_cover_check_source(snapshot):
    from .cabinet_types.wire_pull_folded_cover_project import withdraw
    return withdraw(snapshot)


def resize_wire_pull_folded_cover_check_width(snapshot, *, width):
    """Return a checked v8 candidate from a new absolute box width, without writing."""
    from .cabinet_types.wire_pull_folded_cover_project import resize_width
    return resize_width(snapshot,width=width)


def edit_wire_pull_part_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    """Build a P1 candidate from the existing single-part Fold inputs.

    The Engine maps only source-backed panel dimensions and keeps the current
    orthogonal Joint, hole, feature and qualification authorities unchanged.
    When provided, ``opening_bounds`` may include
    ``(rear_bounds, right_bounds, left_bounds, head_bounds, tail_bounds)``; each value may
    be None to clear that opening before the final proposal. Shorter existing
    tuples remain supported.
    """
    from .cabinet_types.wire_pull_project import edit_part_fold_source
    return edit_part_fold_source(
        snapshot, part_key, axis, operator_rows, opening_bounds=opening_bounds,
    )


def make_wire_pull_hole_addition(group_id, kind, face_id, xy=None, *, face_uv=None, part_key=None):
    """Construct a group from explicit legacy world XY or side-anchor face UV."""
    from .cabinet_types.wire_pull_holes import HoleAddition
    if (xy is None) == (face_uv is None):
        raise ValueError("WIRE_PULL_HOLE_ADDITION_POSITION_INVALID")
    return HoleAddition(group_id, kind, face_id, xy, face_uv, part_key=part_key)


def edit_wire_pull_side_wall_anchor_source(snapshot, *, expected_snapshot, operation, identity, group_id, face_uv=None):
    """Preview an immutable edit to a selected side's confirmed wall-anchor source."""
    from .cabinet_types.wire_pull_project import edit_side_wall_anchor_source
    return edit_side_wall_anchor_source(snapshot, expected_snapshot=expected_snapshot, operation=operation,
                                        identity=identity, group_id=group_id, face_uv=face_uv)


def edit_wire_pull_anchor_face_source(snapshot, *, expected_snapshot, operation, identity, group_id, face_uv=None):
    """Edit a manual UV anchor on one explicitly selected original physical plate."""
    from .cabinet_types.wire_pull_project import edit_anchor_face_source
    return edit_anchor_face_source(snapshot, expected_snapshot=expected_snapshot, operation=operation,
        identity=identity, group_id=group_id, face_uv=face_uv)


def edit_wire_pull_rear_wall_anchor_source(snapshot, *, expected_snapshot, operation, identity, group_id, world_xy=None):
    """Preview an original rear wall-anchor source edit, in existing world XY."""
    from .cabinet_types.wire_pull_project import edit_rear_wall_anchor_source
    return edit_rear_wall_anchor_source(snapshot, expected_snapshot=expected_snapshot, operation=operation,
        identity=identity, group_id=group_id, world_xy=world_xy)


def wire_pull_hole_addition_position_space(kind, face_id, part_key=None):
    """Coordinate label for an operator input; the proposal validates its source."""
    from .cabinet_types.wire_pull_holes import addition_position_space
    return addition_position_space(kind, face_id, part_key)


def wire_pull_hole_group_position(proposal, group_id):
    """Read the group's current position and explicit coordinate label."""
    from .cabinet_types.wire_pull_holes import group_position
    return group_position(proposal, group_id)


def make_wire_pull_hole_size_override(group_id, part_key, *, diameter=None,
                                      slot_width=None, slot_length=None):
    """Construct an explicit member-size source for the existing proposal."""
    from .cabinet_types.wire_pull_holes import HoleSizeOverride
    return HoleSizeOverride(group_id, part_key, diameter, slot_width, slot_length)


def wire_pull_hole_member_size(proposal, group_id, part_key):
    """Read the actual selected member size through the hole owner."""
    from .cabinet_types.wire_pull_holes import member_size
    return member_size(proposal, group_id, part_key)


def propose_wire_pull_holes(spec, options=None, *, manual=(), overrides=(), additions=(), removed=(), sizes=()):
    """Return a source-owned standard wire-pull hole candidate; no mutation."""
    from .cabinet_types.wire_pull_holes import HoleOptions, propose
    return propose(spec, HoleOptions() if options is None else options,
                   manual=manual, overrides=overrides, additions=additions, removed=removed, sizes=sizes)


def choose_wire_pull_hole_alternative(spec, proposal, alternative, *, manual=()):
    """Validate the selected alternative; no change is committed by selection."""
    from .cabinet_types.wire_pull_holes import choose_alternative
    return choose_alternative(spec, proposal, alternative, manual=manual)


def confirm_wire_pull_hole_topology(spec, proposal, *, manual=()):
    """Revalidate source and return matching canonical CUTTING and physical mesh."""
    from .cabinet_types.wire_pull_holes import confirm_topology
    return confirm_topology(spec, proposal, manual=manual)


def confirm_wire_pull_holes(spec, proposal, *, manual=()):
    """Compatibility projection of confirmed topology; no manufacturing admission."""
    from .cabinet_types.wire_pull_holes import confirm
    return confirm(spec, proposal, manual=manual)


def wire_pull_saved_rear_manual_editor_part(snapshot, geometry, identity):
    """Project a selected original physical sheet of a saved rear-pair source."""
    from .cabinet_types.wire_pull_manual_hole_editor import selected_rear_paired_editor_part
    return selected_rear_paired_editor_part(snapshot, geometry, identity)


def open_wire_pull_manual_hole_editor(snapshot, part_key):
    """Read one confirmed standard wire-pull CUTTING editor source."""
    from .cabinet_types.wire_pull_manual_hole_editor import open_editor
    return open_editor(snapshot, part_key)


def apply_wire_pull_manual_hole_editor(snapshot, part_key, opened, features):
    """Validate a detached edit; return source only and grant no DXF permission."""
    from .cabinet_types.wire_pull_manual_hole_editor import apply_editor
    return apply_editor(snapshot, part_key, opened, features)


def inspect_wire_pull_saved_export(project_path, *, expected_snapshot=None):
    """Read current saved operator source identity; does not admit manufacturing."""
    from .cabinet_types.wire_pull_saved_export import inspect
    return inspect(project_path, expected_snapshot=expected_snapshot)


def save_wire_pull_saved_project_dxf(project_path, output_dir, *, expected_source_sha256, overwrite=False, pre_commit_guard=None):
    """Re-resolve a confirmed saved standard project and export its validated physical rows."""
    from .cabinet_types.wire_pull_saved_export import save
    return save(project_path, output_dir, expected_source_sha256=expected_source_sha256,
                overwrite=overwrite, pre_commit_guard=pre_commit_guard)


def save_wire_pull_saved_project_composed_dxf(
    project_path, output_path, *, expected_source_sha256, overwrite=False, pre_commit_guard=None,
):
    """Export the already-qualified saved independent-cover assembly into one DXF."""
    from .cabinet_types.wire_pull_saved_export import save_composed
    return save_composed(project_path, output_path, expected_source_sha256=expected_source_sha256,
                         overwrite=overwrite, pre_commit_guard=pre_commit_guard)


def build_operator_part_render_data(
    spec: PartSpec, context: ManufacturingContext | None = None,
) -> PartRenderData | BoxBodyStructureRenderData:
    """Route one physical operator PartSpec to its authoritative Engine render.

    GUI must not decide whether the BoxBody is an integral sheet or a
    multi-sheet structure. Preserve the legacy canonical normalization and
    two existing factories; do not issue manufacturing/export authorization.
    """
    cabinet_family_policy.require_legacy_part_family_source(getattr(spec, "model_name", None))
    if isinstance(spec, BoxBodyPartSpec):
        structure = normalize_box_body_structure_state(spec.structure_state)
        if structure.get("active_type") != BoxBodyStructureType.INTEGRAL.value:
            return build_box_body_structure_render_data(spec, context)
    return build_part_render_data(spec, context)


def _require_single_part_dxf_source(render_data, *, selected_owner_witness=None):
    """Reuse existing source checks without creating an output file."""
    from .operator_manual_marking import verify_manual_marking_output
    if selected_owner_witness is None:
        verify_manual_marking_output(render_data)
    else:
        selected_owner_witness.assert_render(render_data)
    metadata = getattr(render_data, "metadata", None) or {}
    _manufacturing_export.require_standard_cabinet_render_manufacturing(render_data)
    # A CHECK-only V preview is never a production cutting plan.
    reject_tail_lower_v_preview_for_dxf(render_data)
    blocked = metadata.get("baseline_fit_error")
    if blocked:
        raise ValueError(str(blocked))
    # A preview-only Receiving base plate must fail equally in single-part
    # FinalScene saves and in the verified batch sink. Never serialize its
    # generic contour as an approved physical manufacturing DXF.
    if metadata.get("receiving_base_plate_unconfigured") is True:
        raise ValueError("RECEIVING_BASE_PLATE_PATTERN_REQUIRED_FOR_MANUFACTURING")
    # Numeric V5 CUTTING is a real 2D/3D trial, not an export authorization.
    # Only a separately certified manufacturing adapter can lift this gate.
    if (metadata.get("nfb_v5_trial_status")
            and metadata.get("nfb_trial_export_approved") is not True):
        raise ValueError("NFB V5 未驗證試作禁止使用正式製造 DXF 輸出")
    # Specific V5 trial guard takes priority, then the more general tier
    # physical-base gate handles unsourced/forged non-V5 scenes.
    _manufacturing_export.reject_unverified_receiving_nfb_tier_base(render_data)
    return metadata


def save_part_render_data_dxf(
    render_data: PartRenderData,
    output_path: str | os.PathLike[str],
    *,
    overwrite: bool = False,
    verify_reopen: bool = False,
    selected_owner_marking_source=None,
    verified_custom_owner_marking_source=None,
) -> str:
    """Serialize the authoritative FinalScene through the original verified sink.

    A selected owner source must be a trusted ordinary GUI/Engine callback
    returning the current project snapshot and its actual selected inventory.
    It cannot supply loose Features, a cutter approval flag or detached geometry.
    """
    _manufacturing_export.require_dxf_overwrite_boolean(overwrite)
    owner_witness = None
    if verified_custom_owner_marking_source is not None:
        if selected_owner_marking_source is not None or render_data is not None or verify_reopen is not True:
            raise ValueError("PHYSICAL_MARKING_SELECTED_VERIFIED_OUTPUT_REQUIRED")
        from .operator_persisted_marking_candidate import _prepare_single_verified_custom_owner_marking
        owner_witness = _prepare_single_verified_custom_owner_marking(*verified_custom_owner_marking_source)
        render_data = owner_witness.render
    if selected_owner_marking_source is not None:
        if render_data is not None or verify_reopen is not True:
            raise ValueError("PHYSICAL_MARKING_SELECTED_VERIFIED_OUTPUT_REQUIRED")
        from .operator_persisted_marking_candidate import _prepare_single_selected_owner_marking
        owner_witness = _prepare_single_selected_owner_marking(*selected_owner_marking_source)
        render_data = owner_witness.render
    metadata = _require_single_part_dxf_source(render_data, selected_owner_witness=owner_witness)
    if type(verify_reopen) is not bool:
        raise TypeError("verify_reopen must be bool")
    from .operator_manual_marking_batch import _has_saved_manual_intent
    operator_marked = _has_saved_manual_intent(render_data)
    if verify_reopen or operator_marked:
        # The same Engine-owned stage -> real DXF reopen -> canonical
        # geometry comparison -> atomic commit used by verified batch export.
        # Never verify after replacing a user's previously valid output.
        destination = Path(output_path)
        # The chosen DXF filename is an output label, NOT the physical
        # identity of a marked saved sheet. Keep its verified stable_id as
        # the selected source key while retaining the operator filename.
        selected_key = (owner_witness.selected[0] if owner_witness is not None else
                        metadata.get("stable_id") if operator_marked else destination.name)
        if operator_marked and (not isinstance(selected_key, str) or not selected_key):
            raise ValueError("MANUAL_BATCH_PHYSICAL_OWNER_MISSING")
        staged = _manufacturing_export._save_resolved_rows_atomic(
            ((selected_key, destination.name, render_data),),
            destination.parent,
            save_part_render_data_dxf=lambda part, target, *, overwrite:
                _manufacturing_export.save_part_render_data_dxf(
                    part.scene, target, serializer=save_scene_dxf,
                    overwrite=overwrite,
                ),
            overwrite=overwrite,
            verify_all_staged=True,
            _selected_owner_witness=owner_witness,
        )
        return staged[selected_key]
    return _manufacturing_export.save_part_render_data_dxf(
        render_data.scene,
        output_path,
        serializer=save_scene_dxf,
        overwrite=overwrite,
    )

def _door_export(spec: DoorPartSpec, filepath: str, context: ManufacturingContext):
    _validate_door_part_indicator_fit(spec, context)
    is_indicator_small_door = spec.indicator_window_groups is not None
    if is_indicator_small_door:
        expected = _indicator_shared_expected_path("小門.dxf", context)
        baseline = _indicator_shared_existing_path("小門.dxf", context)
    else:
        expected = _expected_baseline_path(spec.model_name, "門.dxf", context)
        baseline = expected if expected is not None and expected.is_file() else None
    p = _resolved_door_params(spec, context)
    corner_policy = _resolved_door_corner_policy(spec, p["fw"])
    common = dict(
        W_val=p["w"],
        H_val=p["h"],
        T_val=p["t"],
        FW_val=p["fw"],
        draw_stock=context.draw_stock,
        indicator_hole=spec.indicator_hole,
        door_indicator=spec.door_indicator,
        door_indicator_offset=spec.door_indicator_offset,
        is_box_dist=spec.use_box_distance,
        user_features=_door_features_for_legacy_engine(spec, context),
        frame_edges=spec.frame_edges,
    )
    if baseline is not None:
        _call(
            ae.export_stretched_door_dxf,
            filepath,
            None if is_indicator_small_door else str(spec.model_name),
            gap_w_val=p["gap_w"],
            gap_h_val=p["gap_h"],
            fl_val=p["fold_left"],
            fr_val=p["fold_right"],
            ft_val=p["fold_top"],
            fb_val=p["fold_bottom"],
            indicator_window_groups=spec.indicator_window_groups,
            corner_policy=corner_policy,
            **common,
        )
        return "export_stretched_door_dxf", baseline, expected
    if corner_policy is not None:
        _call(
            ae.export_unknown_door_dxf,
            filepath,
            corner_policy=corner_policy,
            gap_w=p["gap_w"], gap_h=p["gap_h"],
            fold_left=p["fold_left"], fold_right=p["fold_right"],
            fold_top=p["fold_top"], fold_bottom=p["fold_bottom"],
            **common,
        )
        return "export_unknown_door_dxf", None, None

    _call(
        ae.export_door_dxf,
        filepath,
        gap_w=p["gap_w"],
        gap_h=p["gap_h"],
        fold_left=p["fold_left"],
        fold_right=p["fold_right"],
        fold_top=p["fold_top"],
        fold_bottom=p["fold_bottom"],
        **common,
    )
    return "export_door_dxf", None, expected


def _box_body_export(spec: BoxBodyPartSpec, filepath: str, context: ManufacturingContext):
    expected = _expected_baseline_path(spec.model_name, "箱身.dxf", context)
    baseline = expected if expected is not None and expected.is_file() else None
    _call(
        ae.export_box_body_dxf,
        filepath,
        W_val=spec.width,
        H_val=spec.height,
        D_val=spec.depth,
        T_val=spec.thickness,
        FW_val=spec.frame_width,
        zl1=spec.zl1,
        zl2=spec.zl2,
        zr1=spec.zr1,
        zr2=spec.zr2,
        z_comp=spec.z_comp,
        draw_stock=context.draw_stock,
        model_name=spec.model_name,
        user_features=list(spec.features),
        face_features={key: list(value) for key, value in spec.face_features.items()},
        head_corner_policy=spec.head_corner_policy,
        tail_corner_policy=spec.tail_corner_policy,
        fold_profile=spec.fold_profile or None,
    )
    return "export_box_body_dxf", baseline, expected


def _end_cap_export(spec: EndCapPartSpec, filepath: str, context: ManufacturingContext):
    """Export EndCap through the legacy AE API unless caller supplied resolved geometry.

    The headless adapter contract requires all GUI dimensions and normalized holes to
    cross the public ``export_end_cap_dxf`` seam.  Fully resolved Phase6 geometry still
    serializes the shared Final Scene so 2D/3D/export stay identical.
    """
    # Export must share the same EndCap resolver validation as 2D/3D.
    # Legacy formula export may still consume scalar requests for compatibility,
    # but invalid CornerType assembly semantics must fail before any DXF is written.
    resolved = resolve_endcap_request(spec)
    # The same Engine Family feature-source policy drives DXF provenance and
    # FinalScene hole mapping. Receiving's shared Vault DXF supplies ONLY
    # certified fixed holes, never the Vault 3T material/Corner geometry.
    expected = expected_baseline_path_for(spec, context)
    baseline = expected if expected is not None and expected.is_file() else None
    has_resolved_geometry = bool(
        spec.corner_policy is not None
        or spec.fold_profile_x or spec.fold_profile_y
        or spec.resolved_assembly_relief_cuts
        or spec.assembly_relief is not None
    )
    if has_resolved_geometry:
        render_data = build_part_render_data(spec, context)
        save_part_render_data_dxf(render_data, filepath, overwrite=True)
        return "final_scene_end_cap_export", baseline, expected
    feature_source_model = cabinet_family_policy.baseline_feature_model_name(
        spec.model_name
    )
    if (baseline is not None
            and (feature_source_model is None or feature_source_model == spec.model_name)
            and abs(float(resolved.depth_comp_t) - 3.0) <= 1e-9):
        _call(
            ae.export_stretched_end_cap_dxf,
            filepath, spec.model_name,
            W_val=spec.width, H_val=spec.height, D_val=spec.depth,
            T_val=spec.thickness, FW_val=spec.frame_width,
            draw_stock=context.draw_stock, is_tail=spec.is_tail,
            holes=_legacy_endcap_holes(spec), corner_policy=spec.corner_policy,
        )
        return "export_stretched_end_cap_dxf", baseline, expected
    _call(
        ae.export_end_cap_dxf,
        filepath,
        W_val=spec.width, H_val=spec.height, D_val=spec.depth,
        T_val=spec.thickness, FW_val=spec.frame_width,
        yl1=spec.fold_left, yr1=spec.fold_right,
        ytop1=spec.fold_top, ybottom1=spec.fold_bottom,
        zl1=spec.box_fold_left, zr1=spec.box_fold_right,
        draw_stock=context.draw_stock, is_tail=spec.is_tail,
        holes=_legacy_endcap_holes(spec),
    )
    # Formula-only compatibility did not consume shared feature source bytes:
    # never report their mere presence as a manufacturing baseline used.
    return "export_end_cap_dxf", None, expected


def _base_plate_export(spec: BasePlatePartSpec, filepath: str, context: ManufacturingContext):
    requires_pattern = base_plate_requires_explicit_bend_pattern(spec.model_name)
    if requires_pattern and spec.receiving_bend_pattern is None:
        raise ValueError("RECEIVING_BASE_PLATE_PATTERN_REQUIRED_FOR_MANUFACTURING")
    # Receiving base plate uses final_scene path to preserve nominal blank
    # geometry and apply local seam reliefs consistently with 2D/render.
    if (spec.box_body_fold_profile and spec.box_body_structure_state) or spec.seam_positions or requires_pattern:
        render_data = build_part_render_data(spec, context)
        # The legacy generic BasePlate exporter bypassed the shared FinalScene
        # manufacturing guard. Use exactly the same guarded serializer as
        # resolved/batch DXF; generate_part already provides a temp file.
        save_part_render_data_dxf(render_data, filepath, overwrite=True)
        return "final_scene_base_plate_structure_export", None, None
    exporter = ae.export_unknown_base_plate_dxf if spec.corner_policy is not None else ae.export_base_plate_dxf
    kwargs = {"corner_policy": spec.corner_policy} if spec.corner_policy is not None else {}
    _call(
        exporter,
        filepath,
        **kwargs,
        W_val=spec.width,
        H_val=spec.height,
        T_val=spec.thickness,
        shrink_top=spec.shrink_top,
        shrink_bottom=spec.shrink_bottom,
        shrink_left=spec.shrink_left,
        shrink_right=spec.shrink_right,
        bend=spec.bend,
        draw_stock=context.draw_stock,
        user_features=list(spec.features),
    )
    return ("export_unknown_base_plate_dxf" if spec.corner_policy is not None else "export_base_plate_dxf"), None, None


def _indicator_box_export(spec: IndicatorBoxPartSpec, filepath: str, context: ManufacturingContext):
    # Indicator boxes are globally shared parts.  Manufacturing owns only the part role;
    # AE owns discovery of the actual shared baseline folder under the scoped resource root.
    expected = _indicator_shared_expected_path("盒子.dxf", context)
    baseline = _indicator_shared_existing_path("盒子.dxf", context)
    if baseline is None:
        raise FileNotFoundError(f"AE_BASELINE_MISSING: {expected}")
    _call(
        ae.export_stretched_indicator_box_dxf,
        filepath, None, list(spec.layer_groups),
        T_val=spec.thickness,
        draw_stock=context.draw_stock,
        user_features=list(spec.features),
        corner_policy=spec.corner_policy,
    )
    return "export_stretched_indicator_box_dxf", baseline, expected


def _part_kind(spec: PartSpec) -> str:
    from .contracts import CustomFoldPartSpec
    if isinstance(spec, CustomFoldPartSpec):
        return spec.physical_id
    if isinstance(spec, DoorPartSpec):
        return "door"
    if isinstance(spec, BoxBodyPartSpec):
        return "box_body"
    if isinstance(spec, EndCapPartSpec):
        return "end_cap_tail" if spec.is_tail else "end_cap_head"
    if isinstance(spec, BasePlatePartSpec):
        return "base_plate"
    if isinstance(spec, IndicatorBoxPartSpec):
        return "indicator_box"
    raise TypeError(f"Unsupported PartSpec: {type(spec)!r}")


def _export_to_temp(spec: PartSpec, temp_path: str, context: ManufacturingContext):
    from .contracts import CustomFoldPartSpec
    if isinstance(spec, CustomFoldPartSpec):
        data=build_part_render_data(spec,context)
        save_part_render_data_dxf(data,temp_path,overwrite=True)
        return "save_custom_fold_scene", None, None
    if isinstance(spec, DoorPartSpec):
        return _door_export(spec, temp_path, context)
    if isinstance(spec, BoxBodyPartSpec):
        return _box_body_export(spec, temp_path, context)
    if isinstance(spec, EndCapPartSpec):
        return _end_cap_export(spec, temp_path, context)
    if isinstance(spec, BasePlatePartSpec):
        return _base_plate_export(spec, temp_path, context)
    if isinstance(spec, IndicatorBoxPartSpec):
        return _indicator_box_export(spec, temp_path, context)
    raise TypeError(f"Unsupported PartSpec: {type(spec)!r}")


def generate_part(
    spec: PartSpec,
    output_path: str | os.PathLike[str],
    context: ManufacturingContext | None = None,
) -> PartExportResult:
    """Export one part without GUI dependency, replacing destination atomically."""
    # No registered-but-unimplemented Family may inherit the generic Vault
    # formula merely because its PartSpec has a familiar physical shape.
    require_implemented_manufacturing_family(getattr(spec, "model_name", None))
    from .operator_manual_marking import (
        is_manual_mark, require_first_sheet_manual_marking_spec,
    )
    if any(is_manual_mark(f) for f in tuple(getattr(spec, "features", ()) or ())):
        require_first_sheet_manual_marking_spec(spec)
    ctx = context or ManufacturingContext()
    _manufacturing_export.require_dxf_overwrite_boolean(ctx.overwrite)
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not ctx.overwrite:
        raise FileExistsError(str(destination))

    fd, temp_name = tempfile.mkstemp(
        prefix=f".{destination.stem}.tmp-",
        suffix=destination.suffix or ".dxf",
        dir=str(destination.parent),
    )
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        with _scoped_ae_resource_root(ctx):
            exporter_name, baseline, expected = _export_to_temp(spec, str(temp_path), ctx)
        os.replace(temp_path, destination)
    except Exception:
        try:
            temp_path.unlink(missing_ok=True)
        finally:
            raise

    return PartExportResult(
        part_kind=_part_kind(spec),
        output_path=str(destination),
        exporter_name=exporter_name,
        used_baseline=baseline is not None,
        baseline_path=str(baseline) if baseline is not None else None,
        expected_baseline_path=str(expected) if expected is not None else None,
    )


_BOX_BODY_PHYSICAL_PIECE_ROLES = frozenset({
    "left", "middle", "right",
    "left_side", "back", "right_side",
    "integral",
})


def _safe_dxf_part_stem(part_id: str) -> str:
    return _manufacturing_export.safe_dxf_part_stem(part_id)


def _resolved_physical_dxf_stem(part_id: str) -> str:
    return _manufacturing_export.resolved_physical_dxf_stem(
        part_id, box_body_physical_piece_roles=_BOX_BODY_PHYSICAL_PIECE_ROLES
    )


def _resolved_physical_render_parts(resolved_geometry):
    return _manufacturing_export.resolved_physical_render_parts(resolved_geometry)


def _resolved_physical_dxf_filename(part_id: str, *, instance_namespace: str | None = None) -> str:
    return _manufacturing_export.resolved_physical_dxf_filename(
        part_id,
        box_body_physical_piece_roles=_BOX_BODY_PHYSICAL_PIECE_ROLES,
        instance_namespace=instance_namespace,
    )


def receiving_manufacturing_instance_namespace(*, set_id: str, bay_id: str) -> str:
    return _manufacturing_export.receiving_instance_namespace(set_id=set_id, bay_id=bay_id)


def save_resolved_manufacturing_geometry_dxf(
    resolved_geometry,
    output_dir: str | os.PathLike[str],
    *,
    overwrite: bool = False,
    part_only: bool = False,
    instance_namespace: str | None = None,
) -> dict[str, str]:
    """Export physical DXF; part_only permits independently verified NFB base CUTTING, not full assembly."""
    return _manufacturing_export.save_resolved_manufacturing_geometry_dxf(
        resolved_geometry,
        output_dir,
        save_part_render_data_dxf=save_part_render_data_dxf,
        box_body_physical_piece_roles=_BOX_BODY_PHYSICAL_PIECE_ROLES,
        overwrite=overwrite,
        part_only=part_only,
        instance_namespace=instance_namespace,
    )


def save_resolved_manufacturing_geometry_batch_dxf(
    instances,
    output_dir: str | os.PathLike[str],
    *,
    overwrite: bool = False,
    part_only: bool = False,
    verify_reopen: bool = False,
) -> dict[str, str]:
    """Export canonical DXF; optional staged geometry-only Save→Reload.

    Does not certify original source revision or complete Set/Bay. Use
    guarded verified-integration for those independent requirements.
    """
    if type(verify_reopen) is not bool:
        raise TypeError("verify_reopen must be bool")
    return _manufacturing_export.save_resolved_manufacturing_geometry_batch_dxf(
        instances,
        output_dir,
        save_part_render_data_dxf=save_part_render_data_dxf,
        box_body_physical_piece_roles=_BOX_BODY_PHYSICAL_PIECE_ROLES,
        overwrite=overwrite,
        part_only=part_only,
        verify_all_staged=verify_reopen,
        geometry_only_verification=verify_reopen,
    )


def save_verified_resolved_manufacturing_geometry_batch_dxf(
    instances,
    output_dir: str | os.PathLike[str],
    *,
    pre_commit_guard,
    overwrite: bool = False,
) -> dict[str, str]:
    """Save namespaced Engine-resolved parts only after all staged DXFs reopen.

    This is an in-process Engine sink, NOT a source-only CADSplit CLI permission
    or an assertion that the input constitutes a complete cabinet assembly.
    The caller owns a trusted, revalidated immutable project/source guard.
    """
    return _manufacturing_export.save_resolved_manufacturing_geometry_batch_dxf(
        instances,
        output_dir,
        save_part_render_data_dxf=save_part_render_data_dxf,
        box_body_physical_piece_roles=_BOX_BODY_PHYSICAL_PIECE_ROLES,
        overwrite=overwrite,
        part_only=False,
        verify_all_staged=True,
        pre_commit_guard=pre_commit_guard,
    )


publish_staged_project_dxf_files = _manufacturing_export.publish_staged_project_dxf_files
reconcile_verified_project_dxf_seals = _manufacturing_export.reconcile_verified_project_dxf_seals
snapshot_existing_staged_project_dxf_destinations = (
    _manufacturing_export.snapshot_existing_staged_project_dxf_destinations
)

def save_verified_final_scene_batch_dxf(
    parts,
    output_dir: str | os.PathLike[str],
    *,
    pre_commit_guard,
    overwrite: bool = False,
    durable_stage_commit=None,
) -> dict[str, str]:
    """Stage and independently Save→Reload every WHD-owned FinalScene part."""
    return _manufacturing_export.save_verified_final_scene_batch_dxf(
        parts, output_dir,
        save_part_render_data_dxf=save_part_render_data_dxf,
        pre_commit_guard=pre_commit_guard, overwrite=overwrite,
        durable_stage_commit=durable_stage_commit,
    )


def save_composed_panel_dxf(
    panels,
    output_path: str | os.PathLike[str],
    *,
    pre_commit_guard,
    overwrite: bool = False,
    gap: float = 60.0,
    quantity_summary: bool = False,
    compact_quantity_total: bool = False,
):
    """Compose already resolved physical flats into one verified DXF.

    No GUI/Tk or new whole-cabinet manufacturing certification is implied.
    The caller supplies a trusted current-source check before/after staging.
    """
    _manufacturing_export.require_dxf_overwrite_boolean(overwrite)
    from .composed_panel_dxf import save_composed_panel_dxf as compose
    return compose(
        panels, output_path, pre_commit_guard=pre_commit_guard,
        overwrite=overwrite, gap=gap, quantity_summary=quantity_summary,
        compact_quantity_total=compact_quantity_total,
    )


def resolved_manufacturing_nc_capability() -> dict[str, object]:
    return _manufacturing_export.resolved_manufacturing_nc_capability()


def verify_saved_part_render_data_dxf(
    render_data: PartRenderData,
    output_path: str | os.PathLike[str],
    *,
    coordinate_tolerance: float = 1e-6,
    area_tolerance: float = 1e-6,
):
    """Public manufacturing boundary for independent saved-DXF acceptance."""
    return _manufacturing_verification.verify_saved_part_render_data_dxf(
        render_data,
        output_path,
        coordinate_tolerance=coordinate_tolerance,
        area_tolerance=area_tolerance,
    )


def verify_saved_resolved_manufacturing_geometry_dxf(
    resolved_geometry,
    output_dir: str | os.PathLike[str],
    *,
    coordinate_tolerance: float = 1e-6,
    area_tolerance: float = 1e-6,
    instance_namespace: str | None = None,
):
    """Reopen and verify every canonical physical-part DXF as one acceptance set."""
    return _manufacturing_verification.verify_saved_resolved_manufacturing_geometry_dxf(
        resolved_geometry,
        output_dir,
        resolved_physical_render_parts=_resolved_physical_render_parts,
        resolved_physical_dxf_filename=_resolved_physical_dxf_filename,
        verify_part_dxf=verify_saved_part_render_data_dxf,
        coordinate_tolerance=coordinate_tolerance,
        area_tolerance=area_tolerance,
        instance_namespace=instance_namespace,
    )

def verify_saved_resolved_manufacturing_geometry_batch_dxf(
    instances,
    output_dir: str | os.PathLike[str],
    *,
    coordinate_tolerance: float = 1e-6,
    area_tolerance: float = 1e-6,
):
    """Reopen and verify an exact namespaced multi-instance DXF inventory."""
    return _manufacturing_verification.verify_saved_resolved_manufacturing_geometry_batch_dxf(
        instances,
        output_dir,
        resolved_physical_render_parts=_resolved_physical_render_parts,
        resolved_physical_dxf_filename=_resolved_physical_dxf_filename,
        verify_part_dxf=verify_saved_part_render_data_dxf,
        coordinate_tolerance=coordinate_tolerance,
        area_tolerance=area_tolerance,
    )


def resolved_quantity_physical_demands(versions, *, per_box_counts=None):
    """Project quantity demand using the canonical physical inventory."""
    from .manufacturing_quantity import resolved_quantity_physical_demands as project
    return project(versions, per_box_counts=per_box_counts)



def group_quantity_physical_demands(demands, parameters_by_source):
    from .manufacturing_equivalence import group_quantity_physical_demands as group
    return group(demands, parameters_by_source)


def save_quantity_manufacturing_groups_dxf(
    groups, output_dir, *, overwrite=False, render_data_transform=None,
    part_only: bool = False,
):
    return _manufacturing_export.save_quantity_manufacturing_groups_dxf(
        groups, output_dir, save_part_render_data_dxf=save_part_render_data_dxf,
        verify_part_dxf=verify_saved_part_render_data_dxf,
        overwrite=overwrite, render_data_transform=render_data_transform,
        part_only=part_only,
    )


# Import the NFB source verifier only after manufacturing scene/render APIs are
# fully initialized: the existing source-profile reader consumes those exports.
from .receiving_nfb_quantity_partial import (
    QuantityNfbPartialSelection, QuantityOperatorExportSelection,
    QuantityOperatorStagedExport,
    stage_quantity_operator_export as _stage_quantity_operator_export,
    verify_quantity_nfb_inner_door, select_quantity_nfb_partial,
    quantity_partial_live_manifests, plan_quantity_operator_export_selection,
)

def stage_quantity_operator_export(
    request, workspace_snapshot, flags, staging_directory, *, operator_snapshot,
    owner_snapshot=None, read_current_owner=None, owner_guard_sink=None,
):
    """Resolve and stage Quantity DXFs from a single, current workspace.

    The caller owns operator consent and final publication. Unrelated files
    in an existing stage (such as a saved project) are left untouched.
    """
    require_scoped_base_plate_export_held(operator_snapshot, flags)
    source = plan_quantity_export_source(operator_snapshot, workspace_snapshot)
    if not isinstance(request, ManufacturingResolveRequest):
        raise TypeError("QUANTITY_OPERATOR_EXPORT_REQUIRES_RESOLVE_REQUEST")
    # Bind the raw authored inputs represented in the typed request to the
    # operator snapshot. The request may add validated settings-derived
    # dimensions that did not exist in legacy operator snapshots.
    authored = request.input_snapshot
    keys = ("quantity", "receiving_quantity_box", "active_mode", "model", "w", "h", "d")
    if any(
        key in operator_snapshot
        and freeze_manufacturing_value(authored.get(key))
        != freeze_manufacturing_value(operator_snapshot[key])
        for key in keys
    ):
        raise ValueError("QUANTITY_OPERATOR_EXPORT_REQUEST_SOURCE_MISMATCH")
    if ("t" in operator_snapshot
            and normalize_operator_source_dimension(authored.get("t"), field="t")
            != normalize_operator_source_dimension(operator_snapshot["t"], field="t")):
        raise ValueError("QUANTITY_OPERATOR_EXPORT_REQUEST_SOURCE_MISMATCH")
    stage = Path(staging_directory)
    if stage.is_symlink() or not stage.is_dir():
        raise ValueError("QUANTITY_OPERATOR_EXPORT_REQUIRES_STAGE_DIRECTORY")
    batch = resolve_operator_quantity_manufacturing_batch(
        request, workspace_snapshot, resolve_request=resolve_manufacturing_request,
    )

    def write_stage(target):
        if owner_snapshot is not None:
            from .operator_persisted_marking_candidate import _stage_vault_quantity_owner
            from .operator_root_marking_store import selected_workspace_owner_marking_keys
            owner_keys = selected_workspace_owner_marking_keys(owner_snapshot, flags)
            if source.use_current_csv_export or not owner_keys:
                raise ValueError("OWNER_MARKING_QUANTITY_ORDINARY_SCOPE_REQUIRED")
            return _stage_vault_quantity_owner(
                batch, workspace_snapshot, flags, target,
                owner_snapshot, owner_keys, read_current_owner, owner_guard_sink,
            )
        if source.use_current_csv_export:
            outputs = export_current_csv_quantity_manufacturing(
                batch, target, flags=flags, overwrite=False,
            )
            return QuantityOperatorStagedExport(
                tuple(Path(path).name for path in outputs.values())
            )
        return _stage_quantity_operator_export(
            batch, workspace_snapshot, flags, target,
            save_groups=save_quantity_manufacturing_groups_dxf,
        )

    # The normal GUI owns an empty TemporaryDirectory and continues to use
    # its current staging writer, including on Windows filesystems without
    # hard links. Legacy direct callers may share a directory with .p6fold.
    if not any(stage.iterdir()):
        return write_stage(stage)
    from .receiving_nfb_quantity_partial import stage_quantity_with_existing_files
    return stage_quantity_with_existing_files(stage, write_stage)


def rebase_receiving_set_parent_nfb_brand(set_row, proposed_brand):
    """Public Engine NFB brand proof transition; lazy owner import avoids a cycle."""
    from .receiving_nfb_brand_transition import (
        rebase_receiving_set_parent_nfb_brand as _engine_rebase,
    )
    return _engine_rebase(set_row, proposed_brand)

def validate_receiving_inner_door_config(config):
    """Public Engine validation of a detached Receiving inner-door candidate."""
    from .receiving_inner_door_candidates import validate_door_config
    return validate_door_config(config)


def prepare_receiving_inner_door_physical_confirm(staged_config, part_key, final_features):
    """Prepare one physical Set/Bay inner-door Confirm All without GUI-owned
    manufacturing identity, feature mapping or a partial Bay write.

    The returned detached config goes through the existing atomic Engine Bay
    Apply.  This is not NFB-source verification or export certification.
    """
    from copy import deepcopy

    if door_display_part_role(part_key) != "inner":
        raise ValueError("不是可提交 NFB 的實體內門門板")
    prepared = validate_receiving_inner_door_config(staged_config)
    prepared["features"][part_key] = deepcopy(list(final_features))
    return validate_receiving_inner_door_config(prepared)


def receiving_inner_door_nfb_confirm_required(staged_config, features):
    """Public Engine routing decision for an operator's physical inner Door."""
    from .receiving_nfb_csv_committed_config import (
        receiving_inner_door_nfb_confirm_required as resolve,
    )
    return resolve(staged_config, features)


def preview_quantity_inner_door_confirm(
    snapshot, quantity_model, part_key, features, staged_config, *,
    include_missing_heights=False,
):
    """Public Engine Quantity inner-door Confirm-All precommit projection."""
    from .receiving_nfb_csv_committed_config import (
        preview_quantity_inner_door_confirm as preview,
    )
    return preview(
        snapshot, quantity_model, part_key, features, staged_config,
        include_missing_heights=include_missing_heights,
    )


def commit_receiving_quantity_inner_door_confirm(
    snapshot, quantity_model, part_key, features, staged_config, *,
    include_missing_heights=False,
):
    """Public Engine atomic Quantity NFB inner-Door Confirm-All transaction."""
    from .receiving_nfb_csv_committed_config import (
        commit_receiving_quantity_inner_door_confirm as commit,
    )
    return commit(
        snapshot, quantity_model, part_key, features, staged_config,
        include_missing_heights=include_missing_heights,
    )


def apply_receiving_nfb_csv_candidate(layout, *, set_index, bay_indices, source):
    """Public Engine atomic CSV NFB source Apply; never manufacturing approval."""
    from .receiving_nfb_csv_committed_config import (
        apply_receiving_nfb_csv_candidate as _apply,
    )
    return _apply(
        layout, set_index=set_index, bay_indices=bay_indices, source=source,
    )


def candidate_committed_csv_nfb_config(source):
    """Public Engine NFB candidate provenance query (deferred owner import)."""
    from .receiving_nfb_csv_committed_config import candidate_committed_csv_nfb_config as resolve
    return resolve(source)


def validate_candidate_nfb_replacement(
    layout, selected_bays, source, csv_config, *, rejection_message=None,
):
    """Public Engine guard for submitted NFB source replacement."""
    from .receiving_nfb_csv_committed_config import validate_candidate_nfb_replacement as validate
    if rejection_message is None:
        return validate(layout, selected_bays, source, csv_config)
    return validate(
        layout, selected_bays, source, csv_config, rejection_message=rejection_message,
    )


def replace_candidate_bay_nfb(layout, set_index, bay_index, csv_config):
    """Public Engine physical Bay identity and NFB state transaction."""
    from .receiving_nfb_csv_committed_config import replace_candidate_bay_nfb as replace
    return replace(layout, set_index, bay_index, csv_config)

def apply_receiving_inner_door_quantity_configuration(
    layout, library, quantities, assigned, *, expected_counts=None,
):
    """Headless public Engine API for atomic cross-Set/Bay candidate Apply."""
    from .receiving_inner_door_pairing import (
        apply_receiving_inner_door_quantity_configuration as _apply,
    )
    return _apply(
        layout, library, quantities, assigned, expected_counts=expected_counts,
    )

def apply_receiving_endcap_quantity_configuration(
    layout, role, library, quantities, assigned, *, expected_counts=None,
):
    """Public Engine Head/Tail cross-Set quantity allocation transaction."""
    from .receiving_quantity_allocation import (
        apply_receiving_endcap_quantity_configuration as _apply,
    )
    return _apply(
        layout, role, library, quantities, assigned,
        expected_counts=expected_counts,
    )

def apply_receiving_endcap_candidate_to_bays(
    layout, role, set_index, bay_indices, features, *, version_id=None,
):
    """Public Engine Head/Tail candidate Apply to highlighted physical Bays."""
    from .receiving_quantity_allocation import (
        apply_receiving_endcap_candidate_to_bays as _apply,
    )
    return _apply(
        layout, role, set_index, bay_indices, features, version_id=version_id,
    )

def mark_receiving_bays_live_version(layout, role, set_index, bay_indices):
    """Public headless Engine transition for highlighted Live version provenance."""
    from .receiving_version_transactions import mark_receiving_bays_live_version as _mark
    return _mark(layout, role, set_index, bay_indices)

def apply_receiving_inner_door_candidate_to_bays(layout, config, set_index, bay_indices, *, version_id=None):
    """Public Engine API: one source-backed inner-door candidate Apply."""
    from .receiving_inner_door_pairing import (
        apply_receiving_inner_door_candidate_to_bays as _apply,
    )
    return _apply(layout, config, set_index, bay_indices, version_id=version_id)

def apply_receiving_bay_dimensions(
    layout, set_index, bay_indices, *, width, height, depth, expected_count,
):
    """Public Engine atomic Receiving Bay W/H/D and NFB X proof transition."""
    from .receiving_layout import apply_receiving_bay_dimensions as _apply
    return _apply(
        layout, set_index, bay_indices, width=width, height=height,
        depth=depth, expected_count=expected_count,
    )

def resize_receiving_bays_with_family_defaults(layout, *, set_index, bay_count):
    """Public Engine Receiving Family default projection on new Bay creation."""
    from .receiving_layout import resize_receiving_bays_with_family_defaults as resize
    return resize(layout, set_index=set_index, bay_count=bay_count)

# #2517: GUI supplies physical inner-door operator input, not policy/default math.
from .operator_receiving_inner_door_source import (
    normalize_operator_receiving_inner_door_inward_offset,
    resolve_operator_receiving_inner_door_inward_offset,
    project_operator_receiving_inner_door_enabled_source,
    apply_operator_receiving_inner_door_presence,
    apply_operator_receiving_inner_door_inward_offset,
    project_operator_receiving_inner_door_cell_source,
    operator_receiving_inner_door_commit_target,
)


def project_operator_endcap_depth_comp_t(source):
    """Public Family Policy projection for existing Head/Tail 2D/3D calls."""
    from .cabinet_types import policy as cabinet_family_policy
    return cabinet_family_policy.endcap_depth_comp_t(source)


def resolve_operator_finished_dimensions(*args, **kwargs):
    """Public read-only 2D/3D finished dimensions from established Engine."""
    from .display_dimensions import resolve_operator_finished_dimensions as project
    return project(*args, **kwargs)


def receiving_inner_door_stable_id_for_cell(cell_key):
    """Public physical inner-door stable identity for an authored Door cell."""
    from .door_layout_physical_remap import receiving_inner_door_stable_id_for_cell as resolve
    return resolve(cell_key)


def remap_receiving_door_layout_after_delete(
    *, operation, column_index, row_index=None, inner_doors=None,
    cell_sources=None, physical_sources=None, cell_transitions=None,
):
    """Public Engine atomic Door-grid deletion/physical-source remap."""
    from .door_layout_physical_remap import remap_receiving_door_layout_after_delete as remap
    return remap(
        operation=operation, column_index=column_index, row_index=row_index,
        inner_doors=inner_doors, cell_sources=cell_sources,
        physical_sources=physical_sources, cell_transitions=cell_transitions,
    )

def recompute_door_layout(columns, *, total_width, total_height, selected_key, owner_sources=None):
    """Public Engine operator Door W/H partition/remainder transaction."""
    from .door_layout_numeric_transitions import recompute_door_layout as compute
    return compute(
        columns, total_width=total_width, total_height=total_height,
        selected_key=selected_key, owner_sources=owner_sources,
    )


def plan_operator_door_grid_deletion(columns, *, total_width, total_height, operation, column_index, row_index=None):
    """Preflight a real Door-grid deletion before changing physical feature ownership."""
    from .door_layout_numeric_transitions import plan_operator_door_grid_deletion as plan
    return plan(columns, total_width=total_width, total_height=total_height, operation=operation,
                column_index=column_index, row_index=row_index)


def door_layout_cells(columns, *, total_width, total_height):
    """Public Engine projection of canonical Door W/H source cells."""
    from .door_layout_numeric_transitions import door_layout_cells as project
    return project(columns, total_width=total_width, total_height=total_height)


def validate_door_layout_width_commit(columns, column_index, total_width, current, *, total_height=None, owner_sources=None):
    """Public Engine guard for Door column W operator edits."""
    from .door_layout_numeric_transitions import validate_width_commit as validate
    return validate(columns, column_index, total_width, current, total_height=total_height, owner_sources=owner_sources)


def validate_door_layout_height_commit(
    columns, column_index, row_index, total_height, current, *, total_width=None, owner_sources=None,
):
    """Public Engine guard for Door row H operator edits."""
    from .door_layout_numeric_transitions import validate_height_commit as validate
    return validate(columns, column_index, row_index, total_height, current,
                    total_width=total_width, owner_sources=owner_sources)

def validate_receiving_base_plate_settings(
    *, input_snapshot, settings_values, config,
):
    """Public Engine physical Receiving Base Plate and weld-EAR preflight."""
    from .receiving_base_plate_settings_validation import (
        validate_receiving_base_plate_settings as validate,
    )
    return validate(
        input_snapshot=input_snapshot, settings_values=settings_values,
        config=config,
    )

def project_operator_receiving_quantity_base_plate_settings(snapshot, config):
    """Public detached Quantity Base Plate source/EAR projection."""
    from .receiving_base_plate_settings_validation import (
        project_operator_receiving_quantity_base_plate_settings as project,
    )
    return project(snapshot, config)


def commit_operator_receiving_base_plate_settings(
    *, input_snapshot, settings_values, config, submit_geometry_update=None,
):
    """Public Engine transaction for one validated physical Base Plate choice."""
    from .receiving_base_plate_settings_validation import (
        commit_receiving_base_plate_settings as commit,
    )
    return commit(
        input_snapshot=input_snapshot, settings_values=settings_values,
        config=config, submit_geometry_update=submit_geometry_update,
    )


from .receiving_switch_layout import validate_receiving_switch_opening_target


def normalize_receiving_switch_operator_layout(layout):
    """Public Engine port for Receiving Switch input topology state."""
    from .receiving_switch_layout import normalize_receiving_switch_layout
    return normalize_receiving_switch_layout(layout)


def apply_receiving_switch_operator_action(
    layout, *, operation, brand=None, layer_index=None, delta=None,
):
    """Public Engine transaction for physical Receiving Switch input edits."""
    from .receiving_switch_layout import apply_receiving_switch_operator_action as apply
    return apply(
        layout, operation=operation, brand=brand,
        layer_index=layer_index, delta=delta,
    )

def project_operator_fold_designer_divider_input(
    part_key, payload, *, default_depth, default_thickness,
):
    """Public Engine projection of raw GUI/CADSplit Divider source inputs."""
    from .fold_designer_physical_selection import (
        project_operator_fold_designer_divider_input as project,
    )
    return project(
        part_key, payload,
        default_depth=default_depth, default_thickness=default_thickness,
    )


def resolve_fold_designer_divider_part(part_key, divider_input):
    """Public Engine selection of one canonical Box Body Divider physical part."""
    from .fold_designer_physical_selection import resolve_fold_designer_divider_part as resolve
    return resolve(part_key, divider_input)


def resolve_fold_designer_frame_part(part_key, payload, *, default_thickness):
    """Public Engine Family/legacy inner-door frame physical-part selection."""
    from .fold_designer_physical_selection import resolve_fold_designer_frame_part as resolve
    return resolve(part_key, payload, default_thickness=default_thickness)


def resolve_fold_designer_panel_part(part_key, payload):
    """Public Engine inner-door panel identity from canonical Family topology."""
    from .fold_designer_physical_selection import resolve_fold_designer_panel_part as resolve
    return resolve(part_key, payload)



from .fold_designer_snapshot_dimensions import (
    FoldDesignerSnapshotDimensions, normalize_fold_designer_indicator_groups,
    normalize_fold_designer_indicator_offsets,
    normalize_operator_hole_editor_indicator_state,
    project_operator_door_indicator_display_state,
    project_operator_door_cell_indicator_manufacturing_source,
    project_operator_door_layout_indicator_snapshot_states,
)


def normalize_operator_indicator_layer_count(value: object) -> int:
    """Validate live 1..6 IndicatorBox or Door physical editor layers.

    This uses the existing canonical Engine group validator, never a GUI
    int() conversion or fallback to a different physical layer count.
    """
    from .fold_designer_snapshot_dimensions import normalize_fold_designer_indicator_groups
    layers = normalize_fold_designer_indicator_groups((value,))[0]
    if layers > 6:
        raise ValueError("指示燈層數／組數無效：最多六層")
    return layers


def project_fold_designer_snapshot_dimensions(snapshot, indicator_layer_groups):
    """Public Engine ownership for original Fold Designer snapshot part sizes."""
    from .fold_designer_snapshot_dimensions import project_fold_designer_snapshot_dimensions as project
    return project(snapshot, indicator_layer_groups)



def project_operator_box_body_face_dimensions(
    *, w: object, h: object, d: object,
) -> dict[str, tuple[float, float]]:
    """Existing canonical BoxBody face map after strict operator source checks."""
    from .sheetmetal_feature_core import box_body_face_dimensions
    values = {
        key: normalize_operator_source_dimension(raw, field=key)
        for key, raw in (("w", w), ("h", h), ("d", d))
    }
    return box_body_face_dimensions(**values)


# Main-GUI Door-grid readback uses the same physical part identity mapper as
# headless Engine clients.  No alternate GUI cell/part conversion is allowed.
from .sheetmetal_part_adapters import (
    door_part_features_to_layout_feature_map as project_operator_door_layout_cell_features_from_parts,
)

from .operator_legacy_endcap_hole_projection import (
    project_operator_endcap_legacy_hole_rows,
)

from .door_layout_feature_projection import project_operator_saved_door_layout_columns


def project_fold_designer_snapshot_part_features(
    snapshot, surface_features, door_layout_features,
):
    """Public headless Door-grid Feature source-to-physical identity projection."""
    from .door_layout_feature_projection import project_fold_designer_snapshot_part_features as project
    return project(snapshot, surface_features, door_layout_features)


# #2517: Hole Editor canvas receives only canonical Engine feature geometry.
# The Canvas owns pixels and widget hit targets, not surface validation,
# reference-anchor policy or resolved manufacturing feature positions.

def resolve_hole_editor_canvas_features(surface, features, width, height):
    """Resolve validated world-space holes through the canonical feature owner.

    A tuple prevents a GUI consumer from mutating the Engine result cache in
    place.  Invalid footprints still raise ValueError (no preview fallback).
    """
    return tuple(_hole_editor_resolve_surface_features(surface, features, width, height))


def hole_editor_canvas_reference_point(feature, width, height):
    """Resolve the saved reference anchor and its true feature-space point."""
    anchor = _hole_editor_feature_reference_anchor(feature)
    return _hole_editor_feature_reference_point(feature, anchor, width, height)


def hit_test_hole_editor_canvas_features(point, resolved_features, *, tolerance):
    """Use the canonical finite, nonboolean Hole Editor hit-test policy."""
    return _hole_editor_hit_test_resolved_features(
        point, resolved_features, tolerance=tolerance,
    )


# #2517: canonical Fold material/formed coordinate mapping exposed to GUI clients.

def fold_profile_base_index(profile):
    """Public Engine Fold mapping; canonical assembly_geometry_folded_mesh owns math."""
    from .assembly_geometry_folded_mesh import _profile_base_index as resolve
    return resolve(profile)


def fold_profile_geometry(profile, *, enabled_folds=None):
    """Public Engine Fold mapping; canonical assembly_geometry_folded_mesh owns math."""
    from .assembly_geometry_folded_mesh import _profile_geometry as resolve
    return resolve(profile, enabled_folds=enabled_folds)


def fold_profile_bend_mask(profile, axis, cross_position, fold_guides, *, tol=1e-6):
    """Public Engine Fold mapping; canonical assembly_geometry_folded_mesh owns math."""
    from .assembly_geometry_folded_mesh import _fold_mask_for_cross_coordinate as resolve
    return resolve(profile, axis, cross_position, fold_guides, tol=tol)


def fold_profile_map_with_guides(position, cross_position, profile, *, axis, fold_guides):
    """Public Engine Fold mapping; canonical assembly_geometry_folded_mesh owns math."""
    from .assembly_geometry_folded_mesh import _profile_map_with_guides as resolve
    return resolve(position, cross_position, profile, axis=axis, fold_guides=fold_guides)


def fold_profile_map(position, boundaries, folded):
    """Public Engine Fold mapping; canonical assembly_geometry_folded_mesh owns math."""
    from .assembly_geometry_folded_mesh import _profile_map as resolve
    return resolve(position, boundaries, folded)


def fold_profile_flat_map(position, boundaries, *, profile=None):
    """Public Engine Fold mapping; canonical assembly_geometry_folded_mesh owns math."""
    from .assembly_geometry_folded_mesh import _profile_flat_map as resolve
    return resolve(position, boundaries, profile=profile)



def prepare_fold_profile_mapper(profile, *, axis, fold_guides=()):
    """Prepare one Engine-owned fold mapper per rendered source, not per vertex.

    Same bounded mask/chain memoization as actual canonical assembly mesh; the
    caller must replace it whenever any source profile or BEND guide changes.
    """
    from .assembly_geometry_folded_mesh import _profile_geometry, _prepare_profile_mapper
    rows = tuple(profile or ())
    guides = tuple(fold_guides or ())
    return _prepare_profile_mapper(
        rows, axis=axis, fold_guides=guides, geometry=_profile_geometry(rows),
    )

def physical_solid_mesh_feature_segments(triangles, *, tolerance=1e-6):
    """Public Engine physical solid mesh feature-boundary projection."""
    from .solid_mesh_feature_edges import physical_solid_mesh_feature_segments as resolve
    return resolve(triangles, tolerance=tolerance)



def project_physical_solid_mesh_display_segments(triangles, *, mode, tolerance=1e-6):
    """Public source-backed FinalScene mesh display edges, no GUI geometry."""
    from .solid_mesh_feature_edges import (
        project_physical_solid_mesh_display_segments as resolve,
    )
    return resolve(triangles, mode=mode, tolerance=tolerance)



from .door_operator_part_spec import (
    normalize_operator_door_nameplate_center_datum_top,
    plan_operator_multi_door_indicator_export,
    validate_operator_multi_door_indicator_export_fit,
    plan_operator_multi_door_layout_export,
    project_operator_door_layout_cell_indicator_source,
    project_operator_single_door_indicator_mode,
)


def project_operator_single_door_indicator_inputs(
    mode, *, thickness, box_groups=(), direct_groups=(),
):
    """Resolve enabled single-Door physical indicator inputs for preview and DXF.

    Mode comes from the public raw-flag projector. Inactive controls are not
    manufacturing source, so only the selected group rows are validated.
    """
    if mode not in ("none", "indicator_box", "indicator", "both"):
        raise ValueError("DOOR_OPERATOR_INDICATOR_MODE_INVALID")
    opening = (indicator_box_opening_size(
        normalize_fold_designer_indicator_groups(box_groups), thickness=thickness,
    ) if mode in ("indicator_box", "both") else None)
    direct = (normalize_fold_designer_indicator_groups(direct_groups)
              if mode in ("indicator", "both") else None)
    return opening, direct


def build_door_operator_part_spec(
    values, *, model_name, features=(), indicator_hole=None,
    door_indicator=None, door_indicator_offset=(0.0, 0.0),
    use_box_distance=False, corner_policy=None, frame_edges=None,
    indicator_window_groups=None, nameplate_center_datum_top=None,
    indicator_source_state=None,
    fold_designer_indicator_source=None,
) -> DoorPartSpec:
    """Public Engine-owned Door operator → canonical manufacturing PartSpec."""
    from .door_operator_part_spec import build_door_operator_part_spec as build
    return build(
        values, model_name=model_name, features=features,
        indicator_hole=indicator_hole, door_indicator=door_indicator,
        door_indicator_offset=door_indicator_offset,
        use_box_distance=use_box_distance, corner_policy=corner_policy,
        frame_edges=frame_edges,
        indicator_window_groups=indicator_window_groups,
        nameplate_center_datum_top=nameplate_center_datum_top,
        indicator_source_state=indicator_source_state,
        fold_designer_indicator_source=fold_designer_indicator_source,
    )

# #2517: Pre-solve EndCap fixed-relief delta and world collision diagnostics.
from .endcap_relief_interference_preview import (
    project_assembled_endcap_relief_interference,
)

# #2517: BoxBody collision diagnostics consume canonical physical solid skins.
from .box_body_collision_source_mesh import project_box_body_collision_source_mesh

# #2517 Engine owns Joint-local solver 3D display-source selection.
from .joint_diagnostic_display import (
    JointDiagnosticOverlaySource, project_joint_diagnostic_display_sources,
)

# #3317: replay true-T collision source from .p6fold original BEND/CUTTING.
from .v_miter_trial_snapshot import replay_v_miter_true_thickness_collision_snapshot

# #3317 measured inside R/BA/T formed-interface correction candidate; never CUTTING.
from .v_miter_factory_relief_check import (
    VMiterFactoryBottomReliefCheck,
    project_v_miter_factory_bottom_relief_default_check,
)
from .v_miter_factory_radius_ba_check import (
    VMiterFactoryRadiusBADefaultCheck,
    project_v_miter_factory_radius_ba_default_check,
)
from .v_miter_factory_measurements import (
    VMiterFactoryMeasuredInputs, require_v_miter_factory_measurement_source,
)
from .v_miter_trial_defaults import (
    VMiterTrialParameterDefaults, project_v_miter_trial_parameter_defaults,
)
from .v_miter_radius_ba_interface_trial import (
    VMiterRadiusCompensatedInterfaceTrial,
    solve_v_miter_radius_ba_interface_trial,
    VMiterRadiusBAFullSheetCheck,
    project_v_miter_radius_ba_full_sheet_check,
    build_v_miter_radius_ba_full_sheet_check_scene,
    VMiterReverseCreaseMeasuredCurvedTTrial,
    diagnose_v_miter_reverse_crease_measured_r_ba_trial,
)

# #3317: source V-miter folded true-T mesh collision shadow only.
from .v_miter_true_t_collision import (
    VMiterTrueThicknessCollisionShadow,
    diagnose_v_miter_true_thickness_collision,
    VMiterReverseCreaseTrueTTrial,
    diagnose_v_miter_reverse_crease_true_t_trial,
)

# #3317: source-bound V tip relief preview save/reload, never saved CUTTING.
from .v_miter_trial_snapshot import (
    capture_v_miter_relief_trial_snapshot,
    replay_v_miter_relief_trial_snapshot,
    build_saved_v_miter_relief_trial_check_scene,
    capture_v_miter_radius_ba_trial_snapshot,
    replay_v_miter_radius_ba_trial_snapshot,
    build_saved_v_miter_radius_ba_check_scene,
    project_operator_v_miter_relief_preview_source,
    project_operator_v_miter_radius_ba_preview_source,
)

# #3317: physical R-circle / hole-shaped V-tip trial, never a production CUTTING.
from .v_miter_relief_trial import (
    VMiterReliefTrial,
    project_v_miter_relief_trial,
    build_v_miter_relief_trial_check_scene,
    VMiterReliefMatingTrial,
    project_v_miter_relief_mating_trial,
    VMiterReverseCreaseAsymmetricCutTrial,
    project_v_miter_reverse_crease_asymmetric_cut_trial,
    build_v_miter_reverse_crease_asymmetric_check_scene,
)

# #3317: same-source CUTTING outline subtraction, trial only (CHECK preview).
from .v_miter_material_trial import (
    VMiterMaterialOutlineTrial, VMiterSourceBoundSharpCheck,
    project_v_miter_source_material_trial,
    project_v_miter_sharp_source_perimeter_check,
    build_v_miter_trial_check_scene,
)

# #3317: bounded BEND/material reach and finite-t sharp-fold witness only.
from .v_miter_bounded_contact import (
    VMiterBendReachWitness,
    VMiterOriginalStockCreaseExtensionWitness,
    VMiterPhysicalCreaseAfterReliefWitness,
    VMiterSharpThicknessWitness,
    diagnose_v_miter_bounded_bend_reach,
    diagnose_v_miter_original_stock_crease_extension,
    diagnose_v_miter_physical_crease_after_relief,
    project_v_miter_sharp_thickness_witness,
)

# #3317: ideal formed-3D V-miter plane intersection, shadow-only (not CUTTING).
from .v_miter_ideal_mating import (
    VMiterIdealMatingCandidate,
    project_ideal_v_miter_mating_candidate,
)

# #3317: inspected complete sheet V contour; diagnostic DXF never has
# manufacturing CUTTING/BEND/MARKING and is verified on disk before commit.
from .v_miter_full_sheet_check import (
    build_v_miter_whole_sheet_check_scene,
    save_v_miter_whole_sheet_check_dxf,
)

# #3317: factory-owned pre-corner mother replacement, CHECK-only.
from .v_miter_factory_mother_check import (
    VMiterFactoryMotherReplacementCheck,
    project_v_miter_replaced_factory_corner_check,
)

# #3317: full source-checked Factory V Fold → true-T zero-R formed mesh,
# physical collision and source-tagged sidewalls, CHECK-only (not CNC).
from .v_miter_factory_true_t_check import (
    VMiterFactoryPostVTrueTCheck,
    project_v_miter_factory_post_v_true_t_check,
)

# #3317: original typed Factory topology -> post-V prospective Fold,
# verified against the existing FinalScene BEND and only displayed as CHECK.
from .v_miter_factory_fold_check import (
    VMiterFactoryPrecutFoldCheck,
    project_v_miter_factory_precut_fold_check,
)

# #3317: actual FinalScene BEND + post-V stock survival -> CHECK strokes only.
from .v_miter_source_marking_check import (
    VMiterSourceBendMarkingCheck,
    project_v_miter_source_bend_marking_check,
)

# #3317: live GUI CHECK choice, source-backed Fold/FinalScene projection only.
from .v_miter_operator_gui_check import (
    V_MITER_GUI_CHECK, V_MITER_GUI_UNCERTIFIED,
    VMiterOperatorGUICheck,
    normalize_operator_v_miter_gui_choices,
    change_operator_v_miter_gui_choice,
    normalize_operator_v_miter_gui_relief_modes,
    project_operator_v_miter_gui_selected_relief_modes,
    change_operator_v_miter_gui_relief_mode,
    normalize_operator_v_miter_gui_first_bend_axes,
    project_operator_v_miter_gui_selected_first_bend_axes,
    change_operator_v_miter_gui_first_bend_axis,
    require_no_operator_v_miter_gui_check_for_export,
    project_operator_v_miter_live_corner_check,
)

# #3317: typed V-miter two-bend source facts; never a CUTTING certification.
from .v_miter_corner_source import (
    VMiterReliefMode,
    VMiterSourceQualification,
    qualify_v_miter_corner_source,
)

# V-miter trial: canonical BEND -> physical MARKING; never a CUTTING authorization.
from .v_miter_bend_marking import (
    project_v_miter_bend_markings,
    with_v_miter_bend_markings,
)

# #2517: Standalone FinalScene physical BEND, MARKING and BLIND_HOLE paths.
from .final_scene_independent_annotations import (
    project_independent_scene_bend_segments,
    project_independent_scene_annotation_paths,
    project_independent_cutting_hole_rim_segments,
    project_independent_fixed_plate_hinge_segment,
)

# #2517: BoxBody BEND overlay points consume canonical material/assembly world.
from .final_scene_box_body_bend_lines import (
    contract_fold_profile_rows,
    project_assembly_box_body_bend_segments,
    project_box_body_structure_bend_segments,
    marking_line_signature, joint_marking_flat_signatures,
    project_joint_marking_world_segments,
    project_assembly_scene_marking_segments,
)

# #2517: Real CUTTING inner-ring 3D world projection comes from Engine.
from .endcap_cutting_hole_rims import project_endcap_cutting_hole_rim_segments

# #2517: FinalScene Fold material/BEND/corner source authority, not GUI inference.
from .final_scene_fold_source import (
    scene_fold_boundaries, profile_to_scene_boundaries, fold_ownership_exemptions,
)

# #2517: Fold Designer physical Door/BasePlate cell selection is Engine-owned.
from .fold_designer_payload_topology import resolve_fold_designer_payload_topology

# #2517: BasePlate / IndicatorBox operator PartSpecs share public Engine owner.
from .operator_auxiliary_part_specs import (
    build_base_plate_operator_part_spec, build_indicator_box_operator_part_spec,
    resolve_fold_designer_base_plate_source,
)

# #2517: headless Head/Tail operator PartSpec material/Family/Joint authority.
from .endcap_operator_part_spec import build_endcap_operator_part_spec
from .operator_raw_factory_endcap import (
    project_operator_raw_factory_endcap_source, OperatorRawFactoryEndCapSource,
)

# #2517: Head/Tail persisted assembly-relief source and atomic replay authority.
# Expose one Engine-owned contract; Phase6/UI may only forward operator state.
from .operator_relief_replay import (
    resolve_operator_committed_relief_cuts,
    build_operator_current_relief_source_signature,
)

from .assembly_relief_state import (
    RELIEF_CONTRACT_VERSION,
    relief_profile_fingerprint,
    structure_fingerprint,
    build_current_source_signature,
    source_matches_current,
    committed_relief_cuts,
    build_persisted_relief_state,
)


# #2517: legacy Fold Designer numeric defaults are solely Engine owned.
# The GUI forwards raw operator values; present corrupt values fail closed.
from .operator_fold_designer_numeric_source import (
    fold_designer_legacy_source_default,
    resolve_fold_designer_legacy_numeric_settings,
    project_operator_fold_designer_snapshot_numeric_defaults,
)

# #2517: physical Receiving NFB highlighted partial DXF batch is Engine-owned.
# The GUI import path is a compatibility facade, never a second release gate.
from .receiving_nfb_partial_batch_dispatcher import (
    require_highlighted_nfb_inner_doors,
    export_highlighted_nfb_inner_doors,
)


# #2517: paired real NFB PART_ONLY CHECK/Q belongs exclusively to Engine.
from .receiving_nfb_pair_quantity_check import (
    NfbPairedPartOnlyDxf, NfbPairedQuantityInput, NfbPairedQuantityCheck,
    group_reopened_nfb_pair_check_q, save_checked_reopened_nfb_pair_q_dxf,
)


# #2517: Receiving fixed EndCap corner display follows real Engine Family
# aliases and resolved AssemblyJoint rather than a GUI-owned manufacturing
# description. Rendering only; no production PartSpec or DXF authorization.
from .operator_fixed_corner_summary import project_operator_fixed_corner_summary


# #2517: GUI baseline labeling and quantity-export source validation must
# pass through the existing public Engine entrypoint (not internal imports).
from .corner_type_ui import (
    CUSTOM_MODEL_NAME as operator_default_custom_model_name,
    is_unknown_model as _is_unknown_model,
)


def is_unknown_operator_model(model_name, *, explicit_unknown_value=None):
    """Read-only custom baseline identity, including a legacy saved alias.

    The normal custom names come from the original CornerType Engine owner.
    A saved project may additionally nominate one explicit custom display
    value. Comparing it here prevents GUI clients from independently deciding
    whether manual CornerType editing is permitted.
    """
    text = str(model_name or "").strip()
    explicit = str(explicit_unknown_value or "").strip()
    return bool(_is_unknown_model(text) or (explicit and text == explicit))


def require_valid_operator_quantity_features(snapshot):
    """Reject invalid Receiving quantity hole sources before any DXF write."""
    from .receiving_quantity_box import require_valid_quantity_features
    return require_valid_quantity_features(snapshot)


# #2517: Source-current Receiving NFB BasePlate physical PART_ONLY release.
from .receiving_nfb_base_partial_export import (
    nfb_verification_geometry_changed,
    prepare_verified_receiving_nfb_base_plate,
    export_verified_receiving_nfb_base_plate,
)


# #2517: Engine is the only Receiving NFB real partial inner-door exporter.
from .receiving_nfb_inner_door_partial_export import (
    export_verified_receiving_nfb_inner_door,
)


# #2517: Receiving original-source / CSV V5 pair PART_ONLY actual DXF ownership.
# Existing GUI entry re-exports these typed Engine operations without manufacture.
from .receiving_nfb_pair_export import (
    export_verified_receiving_nfb_door_base_pair,
    NfbCsvPairedPartOnlyDxf, NfbCsvTwoTierPartOnlyDxf,
    export_current_csv_nfb_door_base_pair,
    export_current_csv_nfb_pair_from_request,
)


# #2517: public atomic multi-Bay NFB canonical request -> real pair DXFs.
from .receiving_nfb_batch_pair_export import (
    NfbCsvMultiBayPartOnlyDxf,
    export_receiving_committed_nfb_csv_bays,
)


# #2517: read-only Receiving NFB physical-manifest safety before GUI disclosure.
from .receiving_nfb_manifest_validation import (
    validate_receiving_nfb_manifest_view,
    validate_receiving_nfb_highlighted_manifest,
)

# Canonical Engine owner for Door/BasePlate/Divider/InnerDoor physical namespaces,
# retired GUI-owned immutable request/sync intent builder (#2517).
from .derived_part_projection import (
    FrozenMappingValue,
    FrozenSequenceValue,
    DerivedPartProfileProjection,
    DerivedPartFeatureProjection,
    DerivedPartNamespaceProjection,
    DerivedPartProjectionRequest,
    DerivedPartRequestAssemblyInput,
    DerivedPartSyncPlan,
    build_derived_part_projection_request,
    build_derived_part_sync_plan,
    profile_projection,
    feature_projection,
    namespace_projection,
    materialize_profiles,
    materialize_features,
    materialize_namespace,
)



def build_box_body_operator_part_spec(
    values, *, model_name, features=(), face_features=None,
    head_corner_policy=None, tail_corner_policy=None, fold_profile=(),
    structure_state=None, source_part_features=None,
    endcap_y_profiles=None, head_ybottom1=None, tail_ybottom1=None,
    snapshot=None,
) -> BoxBodyPartSpec:
    """Public Engine physical BoxBodyPartSpec operator/family projection."""
    from .box_body_operator_part_spec import build_box_body_operator_part_spec as build
    return build(
        values, model_name=model_name, features=features,
        face_features=face_features,
        head_corner_policy=head_corner_policy,
        tail_corner_policy=tail_corner_policy,
        fold_profile=fold_profile, structure_state=structure_state,
        source_part_features=source_part_features,
        endcap_y_profiles=endcap_y_profiles,
        head_ybottom1=head_ybottom1, tail_ybottom1=tail_ybottom1,
        snapshot=snapshot,
    )


def bind_receiving_factory_box_body_to_bay(
    spec: BoxBodyPartSpec, layout, *, set_index: int, bay_index: int,
) -> BoxBodyPartSpec:
    """Bind a source-confirmed Factory Body to its actual adjacent Set/Bay.

    A fresh Factory Body has no physical adjacency and retains both template
    side-lock groups. This Engine-only operation reuses the same canonical
    Joint solver as GUI BoxBody and strictly verifies immutable Bay identity
    and dimensions before deriving any manufacturing CUTTING.
    """
    from .cabinet_types.policy import canonical_family_name
    from .receiving_layout import (
        normalize_receiving_layout, derive_bay_lock_state,
        receiving_bay_joint_face_features,
    )
    if type(spec) is not BoxBodyPartSpec or canonical_family_name(spec.model_name) != "受電箱":
        raise ValueError("RECEIVING_FACTORY_BAY_BODY_SPEC_REQUIRED")
    if type(set_index) is not int or type(bay_index) is not int:
        raise ValueError("RECEIVING_FACTORY_BAY_SELECTION_INVALID")
    state = normalize_receiving_layout(layout)
    try:
        if set_index < 0 or bay_index < 0:
            raise IndexError("negative Bay index")
        bay = state["sets"][set_index]["bays"][bay_index]
    except (IndexError, KeyError, TypeError) as exc:
        raise ValueError("RECEIVING_FACTORY_BAY_SELECTION_INVALID") from exc
    if any(
        abs(float(getattr(spec, attr)) - float(bay[key])) > 1e-6
        for attr, key in (("width", "width"), ("height", "height"), ("depth", "depth"))
    ):
        raise ValueError("RECEIVING_FACTORY_BAY_DIMENSIONS_MISMATCH")
    if (not spec.fold_profile or not spec.back_panel_contract
            or spec.structure_state.get("active_type") != "three_piece_side_back_split"):
        raise ValueError("RECEIVING_FACTORY_BAY_BODY_SOURCE_INVALID")
    expected = derive_bay_lock_state(
        state, set_index=set_index, bay_index=bay_index,
    )
    if spec.receiving_side_lock_participation not in (None, expected):
        raise ValueError("RECEIVING_FACTORY_BAY_LOCK_SOURCE_CONFLICT")
    faces = receiving_bay_joint_face_features(
        state, set_index=set_index, bay_index=bay_index,
        thickness=spec.thickness, frame_width=spec.frame_width,
        existing=spec.face_features,
    )
    return replace(
        spec,
        receiving_side_lock_participation=expected,
        face_features={key: tuple(rows) for key, rows in faces.items()},
    )


def build_receiving_factory_confirmed_parts(
    source_dimensions, *, confirmation=None, operator_snapshot=None,
    confirmed_endcap_features=None, confirmed_door_layout_columns=(),
    confirmed_door_features=None, include_confirmed_base_plate=False,
    confirmed_base_plate_features=None, confirmed_box_body_piece_features=None,
    confirmed_box_body_face_features=None,
):
    """Public WHD Engine source W/H/D/T -> confirmed Receiving PartSpec boundary.

    Family defaults, saved Fold/Corner state and physical request construction
    remain inside Engine. This reuses the existing manufacture/DXF exporter,
    and cannot authorize source-only CADSplit prepare/export.
    """
    from .receiving_factory_requests import build_receiving_factory_confirmed_parts as build
    return build(
        source_dimensions, confirmation=confirmation,
        operator_snapshot=operator_snapshot,
        confirmed_endcap_features=confirmed_endcap_features,
        confirmed_door_layout_columns=confirmed_door_layout_columns,
        confirmed_door_features=confirmed_door_features,
        include_confirmed_base_plate=include_confirmed_base_plate,
        confirmed_base_plate_features=confirmed_base_plate_features,
        confirmed_box_body_piece_features=confirmed_box_body_piece_features,
        confirmed_box_body_face_features=confirmed_box_body_face_features,
    )


from .receiving_factory_requests import (
    ReceivingFactoryConfirmedDoorHandoff,
    plan_receiving_factory_confirmed_door_handoff,
)
from .receiving_part_only_door_handoff import (
    ReceivingPartOnlyDoorIndicatorIntent,
    resolve_receiving_part_only_door_request,
)


def build_receiving_factory_confirmed_inner_door_frames(
    source_dimensions, *, confirmation=None, confirmed_door_layout_columns=(),
):
    """Public fresh-Receiving source -> canonical inner-door A/B/D frame parts.

    This is the same Family/Topology derivation consumed by the WHD GUI.
    Rendering and verified DXF output remain the existing Engine public APIs.
    """
    from .receiving_factory_requests import (
        build_receiving_factory_confirmed_inner_door_frames as build,
    )
    return build(
        source_dimensions, confirmation=confirmation,
        confirmed_door_layout_columns=confirmed_door_layout_columns,
    )


def build_receiving_factory_confirmed_inner_door_lower_support(
    source_dimensions, *, confirmation=None, confirmed_door_layout_columns=(),
):
    """Public confirmed source -> canonical shared lower Divider C physical part."""
    from .receiving_factory_requests import (
        build_receiving_factory_confirmed_inner_door_lower_support as build,
    )
    return build(
        source_dimensions, confirmation=confirmation,
        confirmed_door_layout_columns=confirmed_door_layout_columns,
    )


def build_receiving_factory_confirmed_inner_door_panels(
    source_dimensions, *, confirmation=None, confirmed_door_layout_columns=(),
):
    """Public Engine fresh Receiving physical panel topology, no NFB holes."""
    from .receiving_factory_requests import (
        build_receiving_factory_confirmed_inner_door_panels as build,
    )
    return build(
        source_dimensions, confirmation=confirmation,
        confirmed_door_layout_columns=confirmed_door_layout_columns,
    )


def resolve_receiving_factory_confirmed_lower_divider_final_scene(
    source_dimensions, *, box_body_render_data,
    confirmation=None, confirmed_door_layout_columns=(),
):
    """Public certified CROSS C support, never an unchecked raw blank."""
    from .receiving_factory_requests import (
        resolve_receiving_factory_confirmed_lower_divider_final_scene as build,
    )
    return build(
        source_dimensions, box_body_render_data=box_body_render_data,
        confirmation=confirmation,
        confirmed_door_layout_columns=confirmed_door_layout_columns,
    )


# #2517: GUI only requests the existing committed CSV physical pair source.
# The underlying NFB source/PartSpec identities stay inside Engine.
from .receiving_nfb_committed_final_scene import (
    project_receiving_committed_csv_nfb_pair_layer_count,
)

# #2517 Receiving CSV V5 physical BasePlate trial/source & display gate.
# Public, GUI-independent: never a manufacturing/DXF certification.
from .receiving_nfb_v5_operator_preview import (
    preview_receiving_nfb_v5_real_base_sources,
    require_receiving_nfb_v5_inner_door_trial_preview,
    require_receiving_nfb_v5_base_trial_preview,
)


# #2517 verified Receiving NFB DXF receipt manifest is an Engine-only display source.
from .receiving_nfb_export_manifest import (
    project_receiving_verified_nfb_partial_manifest,
)

# #2517 Receiving CSV NFB physical manifest/diagnostic preview source authority.
# Does not license manufacture; the normal FinalScene/export rechecks source.
from .receiving_nfb_v5_diagnostics import (
    project_receiving_nfb_unsubmitted_preview_layout,
    project_receiving_current_v5_nfb_physical_diagnostics,
)

# #2517: source-verified Receiving EAR 3D side marking is Engine-owned.
from .receiving_fixed_plate_side_contact import project_receiving_ear_side_marking_segments

# #2517 Receiving assembled EAR/PAD trial skins are source-gated by Engine.
from .receiving_assembly_trial_display_skins import (
    ReceivingAssemblyTrialSkinMesh,
    project_receiving_assembly_trial_world_skin_meshes,
)

# #2517: Receiving side EAR read-only 2D/3D source identity and cache stamp.
from .receiving_ear_side_display_context import (
    ReceivingEarSideDisplayContext,
    resolve_receiving_ear_side_display_context,
)

# #2517: read-only world XY physical-feature projection for Receiving settings.
from .receiving_settings_orthographic_projection import project_solid_mesh_xy_outline

def resolve_box_body_formed_width_datum(pieces):
    """Public Engine authority for physical multipart Box Body outside W datum."""
    from .box_body_world_datum import resolve_box_body_formed_width_datum as resolve
    return resolve(pieces)

# #2517: Receiving settings physical assembled world meshes are Engine-owned.
from .receiving_settings_assembly_mesh import (
    resolve_receiving_settings_assembly_world_meshes,
    project_receiving_settings_physical_drawings,
    resolve_box_body_structure_mid_meshes,
    resolve_box_body_true_world_piece_meshes,
    AssembledEndcapWorldSkins,
    resolve_assembled_endcap_world_skins,
    place_prethickened_endcap_world_skins,
)

# #2517: physical material/outside/BEND dimension evidence for FinalScene UI.
from .assembly_physical_dimensions import (
    AssemblyPhysicalDimensionEvidence,
    project_assembly_physical_dimension_evidence,
)

# #2517 GUI project export adapter: all certification and actual atomic DXF
# operations remain owned by their existing headless Engine modules.
from .sheetmetal_part_adapters import (
    door_layout_export_filename, door_layout_indicator_export_filename,
    legacy_single_part_dxf_filename,
)
from .receiving_nfb_model_identity import (
    parse_numeric_model_ref,
    display_model_ref as display_receiving_nfb_model_ref,
    can_stage_receiving_nfb_csv_preview_refs,
)
from .quantity_export_source_policy import (
    QuantityExportSourceDecision, plan_quantity_export_source,
)
from .receiving_layout import normalize_receiving_layout
from .receiving_multibay_export_selection import (
    ReceivingMultiBayExportPlan, plan_receiving_multibay_export_source,
)
from .receiving_quantity_box import (
    BOX_KEY as RECEIVING_QUANTITY_BOX_KEY,
    normalize_common_box, update_common_box, project_common_box,
    project_operator_receiving_quantity_size_count,
    apply_operator_receiving_quantity_size_count,
    commit_operator_quantity_version_holes,
    commit_operator_quantity_version_action,
)
from .manufacturing_equivalence import ManufacturingParameters
from .receiving_nfb_pad_operator_parts import committed_nfb_pad_draft_parts


def safe_dxf_part_stem(part_id: str) -> str:
    return _manufacturing_export.safe_dxf_part_stem(part_id)


def export_current_csv_quantity_manufacturing(
    batch, output_dir, *, flags, overwrite=False,
):
    """Preserve canonical source-verified quantity batch and atomic DXF checks."""
    from .receiving_csv_quantity_manufacturing import export_current_csv_quantity_manufacturing as execute
    return execute(batch, output_dir, flags=flags, overwrite=overwrite)


def export_current_receiving_multibay_dxf(
    saved_snapshot, *, physical_bay_geometry_provider,
    flags, output_dir, overwrite=False, pre_commit_guard=None, require_bay_identity=False,
    selected_left_side_frame_marking_witness=None,
    selected_side_frame_marking_witness=None, owner_guard_sink=None,
    selected_c_marking_owner=None,
):
    """Every physical Set/Bay uses the same staged source witness as grouped DXF.

    The optional guard remains backward compatible for existing headless
    callers, but a GUI export must pass the current operator/Workspace witness.
    """
    from .receiving_csv_multibay_manufacturing import export_current_receiving_multibay_dxf as execute
    options = (
        {"pre_commit_guard": pre_commit_guard}
        if pre_commit_guard is not None else {}
    )
    if selected_c_marking_owner is not None:
        options['selected_c_marking_owner'] = selected_c_marking_owner
    if require_bay_identity:
        options["require_bay_identity"] = True
    if selected_left_side_frame_marking_witness is not None and selected_side_frame_marking_witness is not None:
        raise ValueError("SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED")
    if selected_left_side_frame_marking_witness is not None:
        from .receiving_upper_inner_side_frame_owner import KEYS
        if getattr(getattr(selected_left_side_frame_marking_witness, "owner", None), "part_key", None) != KEYS["left"]:
            raise ValueError("SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED")
        options["selected_left_side_frame_marking_witness"] = selected_left_side_frame_marking_witness
    if selected_side_frame_marking_witness is not None:
        options["selected_side_frame_marking_witness"] = selected_side_frame_marking_witness
    if owner_guard_sink is not None:
        options["owner_guard_sink"] = owner_guard_sink
    return execute(saved_snapshot, physical_bay_geometry_provider=physical_bay_geometry_provider,
                   flags=flags, output_dir=output_dir, overwrite=overwrite,
                   **options)


def plan_selected_left_side_frame_marking_export(snapshot, flags, *, group_mode=None):
    from .receiving_upper_inner_side_frame_marking import (
        plan_selected_left_side_frame_marking_export as plan,
    )
    return plan(snapshot, flags, group_mode=group_mode)


def plan_selected_side_frame_marking_export(snapshot, flags, *, group_mode=None):
    from .receiving_upper_inner_side_frame_marking import (
        plan_selected_side_frame_marking_export as plan,
    )
    return plan(snapshot, flags, group_mode=group_mode)


def selected_side_frame_marking_export_owners(witness):
    from .receiving_upper_inner_side_frame_marking import selected_side_frame_marking_export_rows
    return tuple(row.owner for row in selected_side_frame_marking_export_rows(witness))


def plan_receiving_grouped_dxf(layout, mode, *, file_stamp=None):
    """Preview Set/Bay groups; optional Taiwan-minute stamp for output names."""
    from .receiving_dxf_groups import plan_receiving_grouped_dxf as plan
    return plan(layout, mode, file_stamp=file_stamp)


def export_grouped_receiving_multibay_dxf(
    saved_snapshot, *, physical_bay_geometry_provider,
    flags, output_dir, group_mode, pre_commit_guard, overwrite=False,
    nfb_pair_requests=None, include_saved_nfb_pairs=False, emit_debug=False,
    require_bay_identity=False,
):
    """Source-verified current Bay flats -> group DXFs (no MFG-2 release).

    The main GUI may request an Engine-owned projection from confirmed saved
    NFB Bays, rather than constructing X/PartSpecs or exporting a second folder.
    """
    from .receiving_csv_multibay_manufacturing import export_current_receiving_multibay_dxf
    return export_current_receiving_multibay_dxf(
        saved_snapshot,
        physical_bay_geometry_provider=physical_bay_geometry_provider,
        flags=flags, output_dir=output_dir, overwrite=overwrite,
        group_mode=group_mode, pre_commit_guard=pre_commit_guard,
        nfb_pair_requests=nfb_pair_requests,
        include_saved_nfb_pairs=include_saved_nfb_pairs,
        emit_debug=emit_debug, require_bay_identity=require_bay_identity,
    )


def export_receiving_ear_side_manufacturing_marking_dxf(
    snapshot, geometry, output_dir, *, dimensions, sheet_thickness,
    overwrite=False, pre_commit_guard=None,
):
    """Source-checked physical SIDE MARKING only; no expanded release scope."""
    from .receiving_ear_side_manufacturing_marking import export_receiving_ear_side_manufacturing_marking_dxf as execute
    # Preserve the old caller argument shape when no witness was supplied.
    # Explicit source witnesses flow unchanged to the same Engine owner.
    extra = ({"pre_commit_guard": pre_commit_guard}
             if pre_commit_guard is not None else {})
    return execute(snapshot, geometry, output_dir, dimensions=dimensions,
                   sheet_thickness=sheet_thickness, overwrite=overwrite,
                   **extra)


def receiving_ear_side_check_operator_inputs(snapshot):
    """Operator preflight for existing source-backed CHECK-only side DXFs."""
    from .receiving_fixed_plate_side_check_dxf import receiving_ear_side_check_operator_inputs as check
    return check(snapshot)


def export_receiving_ear_side_check_only_dxf(
    snapshot, geometry, output_dir, *, dimensions, sheet_thickness,
    overwrite=False, pre_commit_guard=None,
):
    """Source-checked CHECK-only receipt is not manufacturing authorization."""
    from .receiving_fixed_plate_side_check_dxf import export_receiving_ear_side_check_only_dxf as execute
    # Preserve the old caller argument shape when no witness was supplied.
    # Explicit source witnesses flow unchanged to the same Engine owner.
    extra = ({"pre_commit_guard": pre_commit_guard}
             if pre_commit_guard is not None else {})
    return execute(snapshot, geometry, output_dir, dimensions=dimensions,
                   sheet_thickness=sheet_thickness, overwrite=overwrite,
                   **extra)


def export_verified_pad_base_part_only(
    snapshot, assembly_parts, output_directory, *,
    version_id: str, box_count: int, parameters: ManufacturingParameters,
    pre_commit_guard=None,
):
    """Preserve strict PAD+Base paired PART_ONLY CHECK/Q production boundary."""
    from .receiving_nfb_pad_pair_manufacturing import export_verified_pad_base_part_only as execute
    # Keep original headless callers without a guard API-compatible.
    witness = ({"pre_commit_guard": pre_commit_guard}
               if pre_commit_guard is not None else {})
    return execute(snapshot, assembly_parts, output_directory, version_id=version_id,
                   box_count=box_count, parameters=parameters, **witness)

# #2517: Public physical quantity equivalence and live-manifest CHECK/Q.
# Not a second exporter or a release grant.
from .quantity_manufacturing_groups import (
    QuantityManufacturingBatch,
    quantity_manufacturing_groups,
    quantity_nfb_checked_manufacturing_groups,
)

# #2517 canonical immutable manufacturing request/result and fingerprint owner.
# Phase6 compatibility exports these identical API objects rather than formulas.
from .manufacturing_contracts import (
    FrozenMapping,
    FrozenObjectMapping,
    ManufacturingPartInput,
    ManufacturingResolveRequest,
    normalize_operator_relief_clearance,
    normalize_operator_3d_fallback_flag,
    ManufacturingDiagnosticsResult,
    ManufacturingMutationResult,
    ManufacturingEffects,
    ManufacturingCacheReceipt,
    ManufacturingResolveResult,
    canonical_manufacturing_json,
    freeze_manufacturing_value,
    manufacturing_fingerprint,
    manufacturing_request_fingerprint,
    thaw_manufacturing_value,
)

# #2517 single Engine manufacturer resolver for Phase6 + headless clients.
# Imported last to keep existing policy and Family functions initialized.
from .assembly_scene_part import AssemblyScenePart
from .manufacturing_resolver import resolve as resolve_manufacturing_request
from .manufacturing_resolver import resolve_saved_operator_tail_v_2d_preview

# #2517: only Engine selects current Receiving NFB physical BasePlate 2D source.
from .operator_base_plate_2d import (
    project_receiving_base_plate_2d_snapshot,
    project_legacy_base_plate_2d_bounds,
)

# #2517 canonical Door grid peer physical display-source readback.
from .operator_door_layout_peer_2d import (
    DoorLayoutPeerCell, project_operator_door_layout_peer_cells,
)

# #2517 operator Door 2D physical divider/frame + indicator guides projections.
from .operator_door_2d_preview import (
    project_operator_door_divider_frame_preview,
    project_operator_door_indicator_guides,
    project_operator_hole_editor_indicator_box_opening,
)

# #2517 canonical BoxBody physical 2D source and operator piece identity.
from .operator_box_body_2d import (
    uses_operator_receiving_committed_2d_source,
    project_receiving_box_body_2d_source,
    project_box_body_2d_piece_inventory,
    BoxBodyAssemblyPanelPiece, project_box_body_assembly_panel_piece_rows,
)

# #2517: CADCraft viewer CHECK geometry belongs to Engine, never GUI/DXF authority.
from .operator_cadcraft_preview import (
    CadcraftPreviewError, project_cadcraft_check_scene,
    save_cadcraft_check_scene_dxf,
)

# #2517 CADCraft manual return geometry: Engine-owned CHECK, never manufacturing.
from .cadcraft_exchange_proof import (
    CadcraftCommandProofError,
    DrawInstruction as CadcraftDrawInstruction,
    from_whd_resolved as cadcraft_exchange_from_whd_resolved,
    verify_dxf as verify_cadcraft_exchange_dxf,
    project_whd_cadcraft_command_instructions,
    save_blank_cadcraft_exchange_drawing,
)
from .cadcraft_manual_return import (
    cadcraft_feature_footprint_polygon,
    cadcraft_new_hole_from_entity,
    cadcraft_is_axis_aligned_rectangle,
    cadcraft_manual_feature_eligible,
    cadcraft_manual_finite_positive,
    verify_cadcraft_manual_ticket_seed,
    project_cadcraft_manual_return_changes,
)

# #2517 CADCraft verified-candidate stage geometry is Engine-only.
from .cadcraft_manual_return import (
    CADCRAFT_MAX_EXCHANGE_BYTES,
    verify_cadcraft_verified_candidate_stage,
)

# #2517 operator physical-part selector uses Engine-owned source eligibility.
from .operator_derived_navigation import (
    OperatorBaseNavigationIdentity, OperatorReceivingAuxiliaryNavigation,
    project_operator_base_navigation_identity,
    project_operator_multidoor_base_plate_dimensions,
    project_operator_receiving_auxiliary_navigation,
    OperatorDerivedDividerInnerProfiles,
    project_operator_derived_divider_inner_profiles,
)

# #2517: Receiving Set/Bay operator client uses public API only.
# The physical transactions remain exclusively owned by existing Engine modules.
from .receiving_layout import (
    normalize_receiving_layout, receiving_layout_stable_ids,
    append_receiving_set, receiving_destructive_tail_ids,
    resize_receiving_sets, resize_receiving_operator_topology_with_removed_ids,
    adjust_receiving_operator_set_count_with_removed_ids,
    resize_receiving_operator_connections_by_delta_with_removed_ids,
    update_receiving_bay,
    receiving_joint_alignment_editability, project_receiving_joint_alignment_editability,
    project_receiving_bay_dimension_groups,
    update_receiving_joint_alignment,
    update_receiving_joint_alignment_with_affected_ids,
    project_receiving_bay_legacy_aliases,
    new_receiving_layout as operator_new_receiving_layout,
)
from .receiving_horizontal_divider_owner import (
    ReceivingHorizontalDividerOwnerReceipt, open_receiving_horizontal_divider_owner_receipt,
)
# Public editor-source projections reuse the existing canonical Engine owners.
# These are detached draft readbacks, not NFB CUTTING or manufacturing approval.
from .receiving_legacy_nfb_editor_bootstrap import (
    recover_submitted_nfb_models_for_editor as recover_receiving_submitted_nfb_models_for_editor,
)
from .receiving_fresh_nfb_defaults import (
    initial_fresh_receiving_nfb_models as initial_receiving_nfb_draft_models,
    seed_fresh_receiving_nfb_source as operator_seed_fresh_receiving_nfb_source,
)
from .receiving_shared_settings import (
    transition_receiving_nfb_layer_heights,
    normalize_receiving_operator_nfb_layer_heights,
    switch_filenames_in_layer as receiving_nfb_switch_filenames_in_layer,
    pack_switch_layer as pack_receiving_nfb_switch_layer,
    project_receiving_shared_setting_group,
    normalize_receiving_operator_inner_door_layer_choice,
    edit_setting as edit_receiving_shared_setting,
    edit_setting_for_bays as edit_receiving_shared_setting_for_bays,
    edit_setting_for_bays_with_affected_ids as edit_receiving_shared_setting_for_bays_with_affected_ids,
    share_setting as share_receiving_shared_setting,
    share_setting_with_affected_ids as share_receiving_shared_setting_with_affected_ids,
    share_and_edit_setting_with_affected_ids as share_and_edit_receiving_shared_setting_with_affected_ids,
    unlink_setting as unlink_receiving_shared_setting,
    unlink_setting_with_affected_ids as unlink_receiving_shared_setting_with_affected_ids,
)
from .receiving_manufacturing_readiness import (
    ReceivingManufacturingFailure, evaluate_receiving_manufacturing_readiness,
    receiving_readiness_projection,
)


def receiving_inner_door_legacy_layer_height_defaults() -> list[float]:
    """Detach original legacy Quantity/editor fallback heights, no Y inference.

    Only the Engine owns the original [330, 830] two-slot compatibility
    default. This is source display fallback, not a new physical NFB datum.
    """
    from .receiving_shared_settings import SETTING_DEFAULTS
    return list(SETTING_DEFAULTS["inner_door_layer_heights_mm"])


def receiving_operator_switch_brand_choices() -> tuple[str, ...]:
    """Public read-only Receiving switch-brand choices from the Engine owner."""
    from .receiving_switch_layout import RECEIVING_SWITCH_BRANDS
    return tuple(RECEIVING_SWITCH_BRANDS)


def require_receiving_operator_brand(brand):
    """Validate one exact operator brand against existing switch policy."""
    from .receiving_switch_layout import RECEIVING_SWITCH_BRANDS
    if brand not in RECEIVING_SWITCH_BRANDS:
        raise ValueError("不支援的開關品牌")
    return brand



# The public entry is the identical Engine owner, not a GUI-specific duplicate.
from .receiving_nfb_ui1a_edits import plan_receiving_nfb_editor_confirm
from .receiving_nfb_brand_transition import (
    project_receiving_quantity_nfb_parent_brand,
    update_receiving_quantity_nfb_parent_brand,
    project_receiving_parent_brand_change_impact,
    update_receiving_one_set_nfb_parent_brand,
    update_receiving_all_set_nfb_parent_brand,
    update_receiving_one_set_nfb_parent_brand_with_affected_ids,
    update_receiving_all_set_nfb_parent_brand_with_affected_ids,
)


def list_receiving_nfb_model_refs(brand: str) -> tuple[str, ...]:
    """List currently selectable V5 NFB identities for one exact CSV brand.

    This is a read-only source catalog, not a certified hole or export route.
    Existing saved legacy DXF references are deliberately not listed here.
    """
    from .receiving_nfb_model_identity import numeric_model_refs
    return numeric_model_refs(brand)


def resolve_receiving_nfb_model_spec(brand: str, model_ref: str):
    """Look up the current brand-qualified V5 CSV dimensions without fallback.

    Unknown, legacy, or cross-brand references return None. Missing numeric
    fields remain None; returned numeric specs NEVER certify manufacture.
    """
    from .receiving_nfb_model_identity import selected_numeric_spec
    return selected_numeric_spec(brand, model_ref)


def submit_receiving_nfb_bays(
    layout, *, set_index, bay_indices, version_id, configs, evidence, confirm,
):
    from .receiving_nfb_transactions import submit_nfb_bays
    return submit_nfb_bays(
        layout, set_index=set_index, bay_indices=bay_indices,
        version_id=version_id, configs=configs, evidence=evidence, confirm=confirm,
    )


# #2517: expose the original source-verified UI-1A transaction owner unchanged.
from .receiving_nfb_ui1b_bridge import (
    NfbVerifiedDraftSubmission, assert_live_verified_nfb,
    submit_live_verified_nfb, copy_live_verified_nfb,
)


def select_operator_nfb_copy_bays(layout, set_index, selected_bays):
    """Public Engine selection check for exactly two highlighted physical Bays."""
    from .receiving_nfb_ui1b_bridge import select_operator_nfb_copy_bays as select
    return select(layout, set_index, selected_bays)


def plan_operator_nfb_copy_direction(
    layout, set_index, selected_bays, *, verified_target_indices,
):
    """Public Engine source/destination plan; atomic copy re-verifies both."""
    from .receiving_nfb_ui1b_bridge import plan_operator_nfb_copy_direction as plan
    return plan(
        layout, set_index, selected_bays,
        verified_target_indices=verified_target_indices,
    )


def copy_receiving_submitted_nfb_bay(
    layout, *, set_index, source_bay_index, target_bay_index,
    version_id, target_config, evidence, confirm,
):
    from .receiving_nfb_transactions import copy_submitted_nfb_bay
    return copy_submitted_nfb_bay(
        layout, set_index=set_index, source_bay_index=source_bay_index,
        target_bay_index=target_bay_index, version_id=version_id,
        target_config=target_config, evidence=evidence, confirm=confirm,
    )


def restore_receiving_nfb_bays_unconfigured(
    layout, *, set_index, bay_indices, confirm,
):
    from .receiving_nfb_transactions import restore_nfb_bays_unconfigured
    return restore_nfb_bays_unconfigured(
        layout, set_index=set_index, bay_indices=bay_indices, confirm=confirm,
    )


def undo_receiving_nfb_transaction(layout, receipt):
    from .receiving_nfb_transactions import undo_nfb_transaction
    return undo_nfb_transaction(layout, receipt)

# #2517 Receiving physical Bay preview source/reuse policy belongs to Engine.
from .receiving_bay_preview_source import (
    ReceivingBayPreviewCacheSourceWitness, project_receiving_bay_preview_cache_source_witness,
    ReceivingBayPreviewPhysicalSeed, project_receiving_bay_preview_physical_seed,
    ReceivingBayPreviewOperatorInputs, project_receiving_bay_preview_operator_inputs,
    ReceivingBayPreviewReusePolicy, plan_receiving_bay_preview_reuse_policy,
    ReceivingBayWorldAssemblyProjection, project_receiving_bay_preview_assembly_members,
    project_receiving_bay_preview_face_features_key,
    receiving_default_local_joints_only,
    project_receiving_bay_preview_fingerprint_snapshot,
    plan_receiving_bay_preview_offset_rebase,
)

# #2517 original physical Receiving BasePlate/PAD/EAR 2D source API.
from .operator_receiving_physical_2d import (
    resolve_operator_receiving_base_2d_source,
    resolve_operator_receiving_pad_2d_source,
    resolve_operator_receiving_fixing_2d_source,
)

# #2517 source-correct Receiving raw material preview cache; MFG remains canonical.
from .receiving_raw_source_cache import (
    ReceivingRawSourceCacheTicket,
    receiving_raw_source_cache_kind,
    project_receiving_raw_source_cache_ticket,
    receiving_raw_source_cache_entry_valid,
    project_operator_inner_door_panel_preview_cache_signature,
)

# #2517: the Receiving PAD+Base operator's selected Quantity/Set-Bay source
# belongs to Engine. This does not authorize partial or whole-cabinet MFG.
from .receiving_pad_base_export_selection import (
    ReceivingPadBaseExportSource, resolve_receiving_pad_base_export_source,
    require_receiving_pad_base_export_preflight,
)

# #2517 Receiving selected physical Bay Head/Tail Hole Editor geometry API.
from .operator_receiving_endcap_hole_context import (
    ReceivingEndcapHoleEditorContext,
    project_receiving_endcap_hole_editor_context,
)

# #2517 Physical-sheet finished-face Features have one Engine transform owner.
from .physical_sheet_features import with_physical_sheet_features

# #2517 Registry candidate shadow 3D belongs to the Engine, never Tk/GUI.
from .operator_relief_candidate_3d import (
    validate_operator_relief_registry_candidate_3d,
)

# #2517 project schema / Receiving NFB authority belongs to Engine, not file codec.
from .operator_project_persistence import (
    PROJECT_SCHEMA_V1, PROJECT_SCHEMA_V2, PROJECT_SCHEMA_V3,
    validate_operator_project_payload,
    project_operator_project_for_write,
    project_operator_project_for_read,
)

# #2517: original inner-door NFB editor physical-source stage is Engine-owned.
from .receiving_nfb_hole_stage import plan_operator_inner_door_nfb_hole_stage
# #2517: original Receiving NFB CSV editing geometry is a public Engine API.
from .receiving_nfb_csv_editor_features import (
    editor_nfb_features_from_csv,
    candidate_receiving_nfb_csv_for_fresh_bay,
)
from .receiving_nfb_default_x_approval import (
    approve_receiving_nfb_csv_default_x,
)
from .receiving_nfb_default_pair_request import (
    receiving_committed_nfb_pair_request_for_bay,
)

# #2517: physical Receiving BasePlate Part Session source is Engine-owned.
from .operator_part_session_profiles import (
    OperatorReceivingLiveBayFeaturePlan, project_operator_receiving_live_bay_features,
    project_operator_part_activation_profiles,
    project_operator_receiving_base_plate_save_profiles,
    can_skip_operator_receiving_part_save,
    operator_receiving_navigation_only_sync_change,
    project_operator_receiving_settings_live_dimensions,
    project_operator_quantity_box_dimensions,
    project_operator_part_session_source_dimensions,
)

# #2517: original fixing-plate source-flat DXF is source evidence only.
# Re-export the EXISTING source owner. Never redirect to MFG-2 or an
# unverified whole-cabinet export, and never instantiate a second writer.
from .receiving_base_fixing_plate_geometry import (
    save_independent_source_flat_dxf as save_operator_fixing_plate_source_flat_dxf,
)

# #2517: persisted physical placement uses the same canonical Engine resolver
# as 3D assembly and Save -> Reload; GUI may only supply the snapshot and IDs.
from .assembly_placement import (
    resolve_assembly_placement as resolve_operator_assembly_placement,
)

# #2517: box-body editable-face fixed-feature baseline uses the same Engine
# source mapping as the manufacturing strip; GUI does not read ae/DXF sources.
def project_operator_box_body_baseline_face_features(
    model_name, values: Mapping[str, object], *,
    head_corner_policy=None, tail_corner_policy=None, cache=None,
):
    """Project the existing source-backed face Features for the editor preview.

    This is a read-only source projection, not independent manufacturing
    certification. Engine alone selects the baseline, source fingerprint and
    mapping. A caller-supplied display cache only avoids repeated DXF reads.
    """
    empty = {"left": [], "back": [], "right": []}
    if not model_name or not ae.has_baseline_part(model_name, "箱身.dxf"):
        return empty

    source_fp = ae.baseline_source_fingerprint(
        ae.baseline_expected_path(model_name, "箱身.dxf")
    )
    cache_key = (
        source_fp, model_name,
        values["w"], values["h"], values["d"], values["t"], values["fw"],
        values["zl1"], values["zl2"], values["zr1"], values["zr2"],
        values["z_comp"], head_corner_policy, tail_corner_policy,
    )
    source_cache = cache if cache is not None else {}
    if cache_key not in source_cache:
        source_cache[cache_key] = ae.get_box_body_baseline_face_features(
            model_name,
            w=values["w"], h=values["h"], d=values["d"],
            t=values["t"], fw=values["fw"],
            zl1=values["zl1"], zl2=values["zl2"],
            zr1=values["zr1"], zr2=values["zr2"],
            z_comp=values["z_comp"],
            head_corner_policy=head_corner_policy,
            tail_corner_policy=tail_corner_policy,
        )
    return source_cache[cache_key]


# Textual source status is also an Engine projection, not a GUI ae call.
operator_box_body_baseline_source_label = ae.box_body_baseline_source_label
operator_indicator_shared_baseline_source_label = ae.indicator_shared_baseline_source_label
operator_baseline_source_label = ae.baseline_source_label


# #2517 public copy-on-write candidate and NFB draft edit facade.
# Exactly the existing canonical Engine operations: no GUI-owned algorithms,
# persisted Bay mutations, verified X basis, CUTTING, or DXF certification.
from .receiving_hole_candidates import (
    candidates_for as receiving_hole_candidates_for,
    candidate_features as receiving_hole_candidate_features,
    create_candidate as create_receiving_hole_candidate,
    update_candidate as update_receiving_hole_candidate,
    delete_candidate as delete_receiving_hole_candidate,
    duplicate_candidate as duplicate_receiving_hole_candidate,
    normalize_candidates as normalize_receiving_hole_candidates,
)

from .receiving_inner_door_candidates import (
    KEY as RECEIVING_INNER_DOOR_CANDIDATE_KEY,
    ROLE as RECEIVING_INNER_DOOR_CANDIDATE_ROLE,
    normalize_inner_candidates as normalize_receiving_inner_door_candidates,
    inner_versions as receiving_inner_door_versions,
    inner_config as receiving_inner_door_candidate_config,
    create_inner_candidate as create_receiving_inner_door_candidate,
    update_inner_candidate as update_receiving_inner_door_candidate,
    delete_inner_candidate as delete_receiving_inner_door_candidate,
    duplicate_inner_candidate as duplicate_receiving_inner_door_candidate,
)

from .receiving_nfb_ui1a_edits import (
    NfbUi1aEditSession as ReceivingNfbDraftEditSession,
    editable_nfb_draft as normalize_receiving_nfb_editable_draft,
    insert_nfb_slot as insert_receiving_nfb_draft_slot,
    delete_nfb_slot as delete_receiving_nfb_draft_slot,
    move_nfb_slot as move_receiving_nfb_draft_slot,
    replace_nfb_slot_model as replace_receiving_nfb_draft_slot_model,
    set_nfb_manual_x as set_receiving_nfb_draft_manual_x,
    set_nfb_layer_rotation as set_receiving_nfb_draft_layer_rotation,
    set_nfb_slot_rotation as set_receiving_nfb_draft_slot_rotation,
    effective_nfb_rotation as project_receiving_nfb_draft_rotation,
    nfb_x_reset_impact as project_receiving_nfb_draft_x_reset_impact,
)

from .receiving_nfb_brand_transition import (
    draft_new_reselections as project_receiving_nfb_draft_reselections,
)

from .receiving_nfb_ui1a import (
    INHERIT as RECEIVING_NFB_DRAFT_INHERIT,
    OVERRIDE as RECEIVING_NFB_DRAFT_OVERRIDE,
    NEEDS_RESELECTION as RECEIVING_NFB_DRAFT_NEEDS_RESELECTION,
    new_nfb_ui1a_draft as new_receiving_nfb_draft,
    reconcile_set_brand as reconcile_receiving_nfb_draft_set_brand,
    set_nfb_draft_layer_count as set_receiving_nfb_draft_layer_count,
    set_nfb_layer_brand as set_receiving_nfb_draft_layer_brand,
    set_nfb_slot_brand as set_receiving_nfb_draft_slot_brand,
    add_nfb_draft_slot as add_receiving_nfb_draft_slot,
    select_nfb_slot_model as select_receiving_nfb_draft_slot_model,
    remove_nfb_draft_slot as remove_receiving_nfb_draft_slot,
    effective_nfb_layer_brand as project_receiving_nfb_draft_layer_brand,
    effective_nfb_slot_brand as project_receiving_nfb_draft_slot_brand,
    nfb_ui1a_preview as preview_receiving_nfb_draft,
)


# #3317: public read-only native Tail Ø4 CHECK projection.  The Engine owns
# source verification, thickness, finite BEND and independent DXF reopen;
# GUI consumers may only paint typed primitives and inspect stations.
# No manufacturing export, CornerType promotion or CNC permission is implied.
from .sheetmetal_drawing import (
    CirclePrimitive as TailD4PreviewCirclePrimitive,
    LinePrimitive as TailD4PreviewLinePrimitive,
    PolylinePrimitive as TailD4PreviewPolylinePrimitive,
)
from .v_miter_tail_no_ba_sequential import (
    stations_from_real_flat as project_operator_tail_d4_source_stations,
)
from .v_miter_tail_d4_delivery import (
    build_tail_d4_check_from_original as build_operator_tail_d4_check_from_original,
)
from .v_miter_tail_d4_check_dxf import (
    save_tail_d4_check_dxf as save_operator_tail_d4_check_dxf,
)


def project_operator_tail_d4_check_native_world(
    flat, *, first_axis, box_body_world,
):
    """CHECK-only true-T lower V from authenticated live Factory dimensions.

    The W620/D185/H600/bottom48 specimen is regression evidence, not a
    manufacturing size restriction. Preserve the verified Vault Tail T2,
    FW25, left/right15, top16 source-profile scope. All four remaining
    physical dimensions come from the caller's actual finite input.
    Unsupported profiles retain their legacy CHECK; invalid physical sizes
    fail closed, never silently use an example/default.
    """
    from math import isfinite
    spec=flat.source_spec
    def exact(value,expected):
        return (type(value) in (int,float) and isfinite(value)
                and abs(float(value)-expected)<=1e-7)
    if (
        spec.model_name!="金庫型"
        or not spec.is_tail
        or not exact(spec.thickness,2.)
        or not exact(spec.frame_width,25.)
        or not exact(spec.fold_left,15.)
        or not exact(spec.fold_right,15.)
        or not exact(spec.fold_top,16.)
    ):
        return None
    for name in ("width","depth","height","fold_bottom"):
        value=getattr(spec,name,None)
        if (type(value) not in (int,float)
                or not isfinite(value) or value<=0):
            raise ValueError(
                "TAIL_D4_CHECK_NATIVE_PHYSICAL_DIMENSIONS_INVALID:"+name
            )

    if first_axis not in ("x","y") or not box_body_world:
        raise ValueError("TAIL_D4_CHECK_NATIVE_WORLD_SOURCE_REQUIRED")
    from .v_miter_tail_d4_delivery import (
        project_tail_d4_shared_original_fold_candidate,
    )
    candidate=project_tail_d4_shared_original_fold_candidate(
        flat,first_axis=first_axis,box_body_world=tuple(box_body_world),
        nominal_hinge=True,nominal_lower_v_taper=True,
    )
    solid=candidate["v_solid"]
    ids=candidate["v_solid_source_ids"]
    uv=candidate["v_source_uv"]
    if (candidate["manufacturing_approved"]
            or len(solid)!=len(ids) or not solid or not uv
            or any(len(face)!=3 or any(
                type(vertex_id) is not int or not 0<=vertex_id<len(uv)
                for vertex_id in face
            ) for face in ids)
            or any(len(point)!=2 or any(
                not isfinite(value) for value in point
            ) for point in uv)
            or candidate["v_world_four_edges"]!=8
            or candidate["v_world_open_seam_edges"]!=0
            or candidate["v_extra_world_open_edges"]!=0
            or candidate["v_world_open_edges"]!=candidate[
                "shared_original_world_open_edges"
            ]
            or len(candidate["straight_v_wall_sets"])!=2
            or not all(
                row["full_face_contact_proven"]
                for row in candidate["straight_v_wall_sets"]
            )):
        raise ValueError("TAIL_D4_CHECK_NATIVE_WORLD_EVIDENCE_REJECTED")
    return candidate

# Explicit EndCap live CHECK source; independent of raw trial/manufacture.
from .v_miter_endcap_live_snapshot import (
    capture_endcap_live_v_miter_check_snapshot,
    normalize_endcap_live_v_miter_check_snapshot,
    replay_endcap_live_v_miter_check_snapshot,
    capture_endcap_live_v_miter_bottom_pair_snapshots,
    replay_endcap_live_v_miter_bottom_pair_snapshots,
)

# Source-verified two-bottom-V Custom Tail one-piece FLAT CHECK (never DXF/3D).
from .v_miter_tail_pair_sheet_check import (
    VMiterTailPairOneSheet2DCheck,
    project_v_miter_custom_tail_bottom_pair_one_sheet_2d_check,
)

from .operator_scoped_base_plate_marks import (
    SCOPED_BASE_PLATE_MARKS, normalize_scoped_base_plate_mark_ledger, open_scoped_base_plate_editor,
    commit_scoped_base_plate_marks, scoped_base_plate_mark_status,
    require_scoped_base_plate_export_held, require_scoped_base_plate_spec_export_held,
    plan_scoped_base_plate_normal_output,
)

from .operator_physical_sheet_marking import (
    open_physical_sheet_marking,
    create_physical_sheet_mark,
    move_physical_sheet_round_mark,
    is_manual_straight_mark,
    move_physical_sheet_straight_mark,
    validate_physical_sheet_marking_draft,
    commit_physical_sheet_marking,
    propose_legacy_root_occupancy_for_mark_confirm,
)

from .operator_root_marking_store import (
    ROOT_MARKING_STORE_KEY, normalize_workspace_root_marking_store,
    project_operator_detached_root_marking_count, resolve_workspace_marking_owner,
    read_workspace_marking_owner_record, open_workspace_owner_marking_draft,
    require_existing_normal_owner_marking_route,
    prepare_workspace_owner_marking_commit, prepare_workspace_initial_owner_marking_commit,
)

from .operator_physical_sheet_marking_preview import (
    open_selected_physical_marking_preview, project_selected_physical_marking_preview,
)

from .operator_selected_marking_receipt import (
    open_selected_ordinary_marking_modal_source, selected_normal_marking_inventory,
)


from .operator_box_body_piece_marking import (
    open_box_body_piece_marking_modal_source, supports_box_body_piece_marking_editor,
)


def save_confirmed_workspace_owner_marking_dxf(part_key, output_path, *, read_current, overwrite=False):
    """Compatibility public name, same authoritative normal writer."""
    return save_part_render_data_dxf(
        None, output_path, overwrite=overwrite, verify_reopen=True,
        selected_owner_marking_source=(part_key, read_current),
    )


def save_verified_custom_owner_marking_dxf(part_key, output_path, *, read_current, overwrite=False):
    """Independently prove one standalone custom stock, then use the normal writer."""
    return save_part_render_data_dxf(
        None, output_path, overwrite=overwrite, verify_reopen=True,
        verified_custom_owner_marking_source=(part_key, read_current),
    )


from .operator_persisted_marking_candidate import read_verified_owner_marking_candidate

from .operator_manual_marking import OWNER_MARKING_VIEW_ONLY
from .operator_owner_marking_view import (
    OWNER_MARKING_VIEW_DIAGNOSTIC,
    project_scene_without_operator_marking,
    project_workspace_owner_marking_display,
)

from .operator_owner_marking_3d_view import (
    OWNER_MARKING_3D_PREVIEW_BUDGET,
    project_checked_owner_marking_standalone_paths,
)

from .operator_owner_marking_assembly_view import (
    project_checked_owner_marking_assembly_paths,
    project_workspace_owner_marking_assembly_views,
)


from .operator_saved_endcap_copy_inputs import (
    resolve_saved_endcap_copy_geometry, resolve_saved_ordinary_copy_geometry, supports_saved_ordinary_copy_part,
)
from .operator_manual_marking_copy import (
    list_ordinary_marking_copy_versions, list_saved_endcap_marking_copy_groups,
    list_saved_scoped_marking_copy_candidates, verify_saved_scoped_marking_copy,
    place_saved_scoped_marking_copy, supports_scoped_marking_copy,
    list_external_box_piece_scoped_copy_candidates, list_external_scoped_marking_copy_candidates,
    list_external_scoped_body_piece_copy_candidates, list_external_receipted_marking_copy_candidates,
    list_same_project_receipted_marking_copy_candidates,
    supports_saved_scoped_donor_to_vault_target, list_saved_scoped_donor_to_vault_copy_candidates,
    supports_saved_scoped_donor_to_ordinary_target, list_saved_scoped_donor_to_ordinary_copy_candidates,
    list_saved_scoped_body_donor_to_vault_copy_candidates,
    list_saved_scoped_body_donor_to_ordinary_copy_candidates,
    verify_external_box_piece_scoped_copy,
    place_external_box_piece_scoped_copy,
    list_saved_endcap_marking_copy_candidates, list_saved_custom_marking_copy_parts,
    list_saved_box_body_piece_marking_copy_parts,
    list_saved_upper_side_frame_marking_copy_owners, list_saved_upper_top_frame_marking_copy_owners,
    list_saved_upper_panel_marking_copy_owners,
    select_saved_c_marking_copy_part,
    select_saved_upper_panel_marking_copy_part, select_saved_upper_side_frame_marking_copy_part,
    select_saved_upper_top_frame_marking_copy_part,
    supports_saved_left_side_frame_copy_target, supports_saved_upper_side_frame_copy_target,
    supports_saved_upper_top_frame_copy_target, supports_saved_box_body_piece_copy_target,
    supports_saved_top_frame_copy_to_vault_head, supports_saved_top_frame_copy_to_vault_tail,
    verify_saved_endcap_marking_copy,
    place_saved_endcap_marking_copy,
)
from .operator_quantity_marking_owner import (
    open_quantity_physical_marking, read_quantity_physical_marking, resolve_quantity_physical_marking_owner,
    with_confirmed_quantity_physical_marking, workspace_contains_quantity_physical_markings,
    uses_quantity_physical_marking_editor, open_unassigned_quantity_marking_transfer,
    quantity_marking_can_offer_legacy_transfer, validate_unmarked_quantity_sheet_hole_edit,
)

from .receiving_selected_c_marking import (
    open_selected_receiving_c_marking_draft, commit_selected_receiving_c_marking_draft,
    selected_receiving_c_marking_scope, plan_selected_receiving_c_main_export,
    require_saved_receiving_c_main_export_basis,
)

# #3414: bounded saved C-divider source binding; no marking/export release.
from .receiving_saved_c_divider_source import (
    build_saved_receiving_c_divider_request,
    resolve_saved_receiving_c_divider_source,
    resolve_saved_receiving_c_divider_stock_for_bay,
    require_saved_receiving_c_divider_source,
    resolve_saved_c_marking_owner, needs_current_saved_c_marking_source,
    SAVED_C_PHYSICAL_EXPORT_MODE, supports_saved_c_physical_export_mode,
    normalize_saved_c_selected_export_mode, require_current_saved_c_marking_occupant,
)

from .receiving_upper_inner_panel_owner import (
    ReceivingUpperInnerPanelOwnerReceipt, open_receiving_upper_inner_panel_owner_receipt,
)
from .receiving_inner_door_editor import (
    require_saved_receiving_upper_panel_source, resolve_saved_receiving_upper_panel_source,
)

from .receiving_upper_inner_panel_owner import (
    UPPER_PANEL_KEY, resolve_saved_upper_panel_marking_owner,
    require_current_saved_upper_panel_occupant, selected_saved_upper_panel_marking_keys,
)

# #3414: independent upper top-frame identity and bounded stock proof.
from .receiving_upper_inner_top_frame_owner import (
    TOP_FRAME_KEY, ReceivingUpperTopFrameOwnerReceipt,
    open_receiving_upper_top_frame_owner_receipt,
    resolve_saved_upper_top_frame_marking_owner, require_current_saved_upper_top_frame_occupant,
    selected_saved_upper_top_frame_marking_keys, require_saved_receiving_upper_top_frame_source,
    resolve_saved_upper_top_frame_stock_for_owner,
)

# #3414: side-frame physical identity and canonical saved stock only.  These
# names do not admit MARKING, copying or another manufacturing/export route.
from .receiving_upper_inner_side_frame_owner import (
    ReceivingUpperSideFrameOwnerReceipt,
    open_receiving_upper_side_frame_owner_receipt,
    resolve_saved_upper_side_frame_occupant,
    resolve_saved_upper_side_frame_stock,
    resolve_saved_upper_side_frame_stock_for_bay,
)

from .receiving_upper_inner_side_frame_marking import (
    is_upper_side_frame_marking_key, has_saved_upper_side_frame_marking_owner,
    upper_side_frame_marking_side_label,
    require_current_saved_upper_side_frame_occupant, selected_saved_upper_side_frame_marking_keys,
    require_saved_receiving_upper_side_frame_source,
    select_saved_selected_left_side_frame_marking_owner,
    select_saved_selected_side_frame_marking_owner,
    require_current_selected_left_side_frame_marking_owner,
    require_current_selected_side_frame_marking_owner,
    open_selected_left_side_frame_marking_draft,
    open_selected_side_frame_marking_draft,
    prepare_selected_left_side_frame_marking_commit,
    prepare_selected_side_frame_marking_commit,
    apply_selected_left_side_frame_marking_commit,
    apply_selected_side_frame_marking_commit,
    apply_selected_left_side_frame_marking_export,
    apply_selected_side_frame_marking_export,
    plan_selected_side_frame_marking_export,
    verify_selected_side_frame_marking_output,
    SelectedLeftSideFrameMarkingExportWitness,
    SelectedSideFrameMarkingExportWitness,
)


from .operator_tail_v_saved_2d_source import (
    project_saved_tail_v_marking_preview, save_tail_v_2d_review_dxf,
    project_operator_tail_v_review_source, requires_saved_tail_v_2d_review,
    resolve_saved_tail_v_review_snapshot, require_tail_v_review_source_unchanged,
)

from .operator_tail_v_first_article import (
    requires_tail_v_first_article_confirmation,
    save_tail_v_first_article_dxf,
    save_saved_tail_d4_trial_dxf,
    save_live_tail_d4_trial_dxf,
)

# Independent source proof only; it is not an editor or export grant.
from .operator_custom_marking_stock import verify_custom_marking_stock, open_custom_placement_draft, supports_custom_placement_draft


def build_wire_pull_left_pair_cover_slot_feature(*, u, v, width_mm, length_mm, rotation_deg):
    from .cabinet_types.wire_pull_left_pair_check import build_cover_slot_feature
    return build_cover_slot_feature(
        u=u, v=v, width_mm=width_mm, length_mm=length_mm, rotation_deg=rotation_deg,
    )


def confirm_wire_pull_left_fixed_pair_source(project_path, *, expected_source_sha256, identity, group_id, axis, host_feature, cover_feature):
    from .cabinet_types.wire_pull_left_pair_project import confirm
    return confirm(project_path, expected_source_sha256=expected_source_sha256, identity=identity, group_id=group_id, axis=axis, host_feature=host_feature, cover_feature=cover_feature)


def withdraw_wire_pull_left_fixed_pair_source(snapshot):
    from .cabinet_types.wire_pull_left_pair_project import withdraw
    return withdraw(snapshot)


def preview_wire_pull_left_cover_seal_pairs(snapshot, *, expected_snapshot, identity, positions):
    """Validate explicit left flat-cover seal pairs, without changing saved source."""
    from .cabinet_types.wire_pull_left_seal_check import preview
    return preview(snapshot,expected_snapshot=expected_snapshot,identity=identity,positions=positions)


def preview_wire_pull_left_cover_default_seal_pairs(
    snapshot, *, expected_snapshot, identity, rail_offset_mm=None, opposite_diagonal=None,
):
    """Preview canonical left-rim centers and validate both existing seal cuts."""
    from .cabinet_types.wire_pull_left_seal_check import preview_default
    return preview_default(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                           rail_offset_mm=rail_offset_mm, opposite_diagonal=opposite_diagonal)


def configure_wire_pull_rear_flat_cover_seal_pairs(snapshot, *, expected_snapshot, identity,
        rail_direction=None, rail_offset_mm=None, opposite_diagonal=False, enabled=True):
    """Validate and store settings for the optional single rear-cover seal."""
    from .cabinet_types.wire_pull_rear_seal_project import configure
    return configure(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                     rail_direction=rail_direction, rail_offset_mm=rail_offset_mm,
                     opposite_diagonal=opposite_diagonal, enabled=enabled)


def withdraw_wire_pull_rear_flat_cover_seal_pairs(snapshot, *, expected_snapshot):
    from .cabinet_types.wire_pull_rear_seal_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def configure_wire_pull_left_cover_seal_pairs_check(snapshot, *, expected_snapshot, identity,
                                                   enabled, positions=None):
    """Return checked project source for explicit left-seal positions."""
    from .cabinet_types.wire_pull_left_seal_project import configure
    return configure(snapshot,expected_snapshot=expected_snapshot,identity=identity,
                     enabled=enabled,positions=positions)


def configure_wire_pull_left_cover_default_seal_pairs(
    snapshot, *, expected_snapshot, identity, enabled, rail_offset_mm=None, opposite_diagonal=None,
):
    """Return a source-bound project retaining automatic rail-placement settings."""
    from .cabinet_types.wire_pull_left_seal_project import configure_default
    return configure_default(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                             enabled=enabled, rail_offset_mm=rail_offset_mm,
                             opposite_diagonal=opposite_diagonal)


def withdraw_wire_pull_left_cover_seal_pairs_check(snapshot, *, expected_snapshot):
    """Restore the previously confirmed left-cover source without its seal CHECK."""
    from .cabinet_types.wire_pull_left_seal_project import withdraw
    return withdraw(snapshot,expected_snapshot=expected_snapshot)


def preview_wire_pull_right_cover_seal_pairs(snapshot, *, expected_snapshot, identity, positions):
    """Validate explicit right flat-cover seal pairs, without changing saved source."""
    from .cabinet_types.wire_pull_left_seal_check import preview
    return preview(snapshot,expected_snapshot=expected_snapshot,identity=identity,positions=positions,side='right')


def preview_wire_pull_right_cover_default_seal_pairs(
    snapshot, *, expected_snapshot, identity, rail_offset_mm=None, opposite_diagonal=None,
):
    """Preview canonical right-rim centers and validate both existing seal cuts."""
    from .cabinet_types.wire_pull_left_seal_check import preview_default
    return preview_default(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                           rail_offset_mm=rail_offset_mm, opposite_diagonal=opposite_diagonal,side='right')


def confirm_wire_pull_opposed_right_seal_manufacturing_source(
    snapshot, *, expected_snapshot, identity, manufacturing_confirmed,
):
    """Confirm a source-bound right seal without removing either saved cover."""
    from .cabinet_types.wire_pull_opposed_right_seal_manufacturing_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                   manufacturing_confirmed=manufacturing_confirmed)


def withdraw_wire_pull_opposed_right_seal_manufacturing_source(snapshot, *, expected_snapshot):
    """Return the verified check source before editing or withdrawing a seal."""
    from .cabinet_types.wire_pull_opposed_right_seal_manufacturing_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def project_wire_pull_opposed_right_seal_manufacturing_workspace(snapshot):
    """Replay a formally confirmed right seal for the existing assembly view."""
    from .cabinet_types.wire_pull_opposed_right_seal_manufacturing_project import project_workspace
    return project_workspace(snapshot)


def configure_wire_pull_opposed_right_seal_check(snapshot, *, expected_snapshot, identity, enabled, rail_offset_mm=None, opposite_diagonal=None):
    from .cabinet_types.wire_pull_opposed_right_seal_project import configure
    return configure(snapshot, expected_snapshot=expected_snapshot, identity=identity, enabled=enabled,
                     rail_offset_mm=rail_offset_mm, opposite_diagonal=opposite_diagonal)


def project_wire_pull_opposed_right_seal_check(snapshot):
    from .cabinet_types.wire_pull_opposed_right_seal_project import project
    return project(snapshot)


def project_wire_pull_opposed_right_seal_workspace(snapshot):
    """Replay a confirmed opposed-right seal CHECK for display, not formal export."""
    from .cabinet_types.wire_pull_opposed_right_seal_project import project_workspace
    return project_workspace(snapshot)


def withdraw_wire_pull_opposed_right_seal_check(snapshot, *, expected_snapshot):
    from .cabinet_types.wire_pull_opposed_right_seal_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def preview_wire_pull_opposed_right_cover_seal_pairs(snapshot, *, expected_snapshot, identity, positions):
    """Check right seal pairs with both opposed covers installed; no saved export admission."""
    from .cabinet_types.wire_pull_left_seal_check import preview_opposed_right
    return preview_opposed_right(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                                 positions=positions)


def preview_wire_pull_opposed_right_cover_default_seal_pairs(
    snapshot, *, expected_snapshot, identity, rail_offset_mm=None, opposite_diagonal=None,
):
    """Project canonical right-rim seal pairs without altering the opposite cover."""
    from .cabinet_types.wire_pull_left_seal_check import preview_opposed_right_default
    return preview_opposed_right_default(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                                         rail_offset_mm=rail_offset_mm, opposite_diagonal=opposite_diagonal)


def configure_wire_pull_right_cover_seal_pairs_check(snapshot, *, expected_snapshot, identity,
                                                   enabled, positions=None):
    """Return checked project source for explicit right-seal positions."""
    from .cabinet_types.wire_pull_left_seal_project import configure
    return configure(snapshot,expected_snapshot=expected_snapshot,identity=identity,
                     enabled=enabled,positions=positions,side='right')


def configure_wire_pull_right_cover_default_seal_pairs(
    snapshot, *, expected_snapshot, identity, enabled, rail_offset_mm=None, opposite_diagonal=None,
):
    """Return a source-bound project retaining automatic rail-placement settings."""
    from .cabinet_types.wire_pull_left_seal_project import configure_default
    return configure_default(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                             enabled=enabled, rail_offset_mm=rail_offset_mm,
                             opposite_diagonal=opposite_diagonal,side='right')


def withdraw_wire_pull_right_cover_seal_pairs_check(snapshot, *, expected_snapshot):
    """Restore the previously confirmed right-cover source without its seal CHECK."""
    from .cabinet_types.wire_pull_left_seal_project import withdraw
    return withdraw(snapshot,expected_snapshot=expected_snapshot,side='right')


def confirm_wire_pull_three_independent_covers_check_source(snapshot, *, expected_snapshot, identity, placements):
    from .cabinet_types.wire_pull_three_cover_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity, placements=placements)


def project_wire_pull_three_independent_covers_check(snapshot):
    from .cabinet_types.wire_pull_three_cover_project import project_selection
    return project_selection(snapshot)


def withdraw_wire_pull_three_independent_cover_check_source(snapshot, *, expected_snapshot, opening_id):
    from .cabinet_types.wire_pull_three_cover_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot, opening_id=opening_id)


def pick_wire_pull_three_independent_cover_face(snapshot, geometry, ray_origin, ray_direction):
    """Pick an actual v19 cover or left host from a current replayed scene."""
    from .cabinet_types.wire_pull_three_cover_project import pick_face
    return pick_face(snapshot, geometry, ray_origin, ray_direction)


def project_wire_pull_three_independent_covers_workspace(snapshot, *, include_envelope=False):
    from .cabinet_types.wire_pull_three_cover_project import workspace_view
    return workspace_view(snapshot, include_envelope=include_envelope)


def wire_pull_three_independent_cover_selection_part(snapshot, geometry, identity):
    from .cabinet_types.wire_pull_three_cover_project import selection_part
    return selection_part(snapshot, geometry, identity)


def confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(snapshot, *, expected_snapshot, identity, pair_rows):
    """Confirm explicit paired-hole CHECK inputs on all three v19 covers."""
    from .cabinet_types.wire_pull_three_cover_fixed_pair_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity, pair_rows=pair_rows)


def project_wire_pull_three_independent_cover_fixed_pairs_check(snapshot):
    """Replay actual paired cuts without granting saved manufacturing export."""
    from .cabinet_types.wire_pull_three_cover_fixed_pair_project import validate
    return validate(snapshot)[1]


def withdraw_wire_pull_three_independent_cover_fixed_pairs_check_source(snapshot, *, expected_snapshot):
    """Restore the exact three-cover CHECK source before the pair transaction."""
    from .cabinet_types.wire_pull_three_cover_fixed_pair_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)



def confirm_wire_pull_three_independent_cover_manufacturing_source(
        snapshot, *, expected_snapshot, identity, manufacturing_confirmed):
    """Admit the exact saved three-cover paired-cut CHECK to composed output."""
    from .cabinet_types.wire_pull_three_cover_manufacturing_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                   manufacturing_confirmed=manufacturing_confirmed)


def project_wire_pull_three_independent_cover_manufacturing_withdrawal(
        snapshot, *, expected_snapshot, opening_id, include_envelope=False):
    """Preview withdrawing one cover while retaining the other paired CUTTING."""
    from .cabinet_types.wire_pull_three_cover_manufacturing_project import project_withdrawal
    return project_withdrawal(snapshot, expected_snapshot=expected_snapshot, opening_id=opening_id,
                              include_envelope=include_envelope)


def confirm_wire_pull_three_independent_cover_manufacturing_withdrawal(
        snapshot, *, expected_snapshot, opening_id, withdrawal_confirmed):
    """Confirm one scoped withdrawal from a valid formal three-cover source."""
    from .cabinet_types.wire_pull_three_cover_manufacturing_project import confirm_withdrawal
    return confirm_withdrawal(snapshot, expected_snapshot=expected_snapshot,
                              opening_id=opening_id, withdrawal_confirmed=withdrawal_confirmed)


def withdraw_wire_pull_three_independent_cover_manufacturing_source(snapshot, *, expected_snapshot):
    """Remove formal confirmation while preserving the exact checked pair source."""
    from .cabinet_types.wire_pull_three_cover_manufacturing_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
        snapshot, *, expected_snapshot, identity, body_screw_rows, manufacturing_confirmed):
    """Confirm explicit pairs as a replayable source; DXF remains blocked."""
    from .cabinet_types.wire_pull_mixed_strip_manufacturing_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity,
                   body_screw_rows=body_screw_rows, manufacturing_confirmed=manufacturing_confirmed)


def withdraw_wire_pull_left_mixed_u_strip_manufacturing_configuration(snapshot, *, expected_snapshot):
    """Restore the validated original source without touching any project or DXF file."""
    from .cabinet_types.wire_pull_mixed_strip_manufacturing_project import withdraw
    return withdraw(snapshot, expected_snapshot=expected_snapshot)


def project_wire_pull_left_mixed_u_strip_manufacturing_source(snapshot):
    """Replay the confirmed source without granting manufacturing admission."""
    from .cabinet_types.wire_pull_mixed_strip_manufacturing_project import validate
    return validate(snapshot)[1]


def project_wire_pull_left_mixed_u_strip_manufacturing_workspace(snapshot):
    """Project the saved qualified mixed source into the ordinary workspace."""
    from .cabinet_types.wire_pull_mixed_strip_manufacturing_project import workspace_view
    return workspace_view(snapshot)


def resolve_wire_pull_left_mixed_l_body_pairs_check(snapshot, *, expected_snapshot, body_screw_rows):
    """Check explicit pairs on a replayed v30 L primary without granting export."""
    from .cabinet_types.wire_pull_mixed_strip_manufacturing_project import resolve_l_pairs
    return resolve_l_pairs(snapshot, expected_snapshot=expected_snapshot, body_screw_rows=body_screw_rows)


def confirm_wire_pull_left_mixed_l_manufacturing_source(snapshot, *, expected_snapshot, body_screw_rows, manufacturing_confirmed):
    """Confirm explicitly paired L manufacturing source; saved writer revalidates it."""
    from .cabinet_types.wire_pull_l_formal_project import confirm
    return confirm(snapshot, expected_snapshot=expected_snapshot, body_screw_rows=body_screw_rows,
                   manufacturing_confirmed=manufacturing_confirmed)


def project_wire_pull_left_mixed_l_manufacturing_workspace(snapshot):
    """Project a saved, explicitly confirmed L source into the ordinary workspace."""
    from .cabinet_types.wire_pull_l_formal_project import workspace_view
    return workspace_view(snapshot)


def confirm_wire_pull_left_mixed_flat_manufacturing_source(
        snapshot, *, expected_snapshot, body_screw_rows, manufacturing_confirmed):
    """Bind the saved flat CHECK and independently qualified authored pairs."""
    from .cabinet_types.wire_pull_l_formal_project import confirm_flat
    return confirm_flat(snapshot, expected_snapshot=expected_snapshot, body_screw_rows=body_screw_rows,
                        manufacturing_confirmed=manufacturing_confirmed)


def project_wire_pull_left_mixed_flat_manufacturing_workspace(snapshot):
    """Replay the confirmed flat source for the ordinary workspace."""
    from .cabinet_types.wire_pull_l_formal_project import flat_workspace_view
    return flat_workspace_view(snapshot)


def withdraw_wire_pull_left_mixed_flat_manufacturing_source(snapshot, *, expected_snapshot):
    """Restore the exact flat CHECK without changing its export qualification."""
    from .cabinet_types.wire_pull_l_formal_project import withdraw_flat
    return withdraw_flat(snapshot, expected_snapshot=expected_snapshot)

# Vault pivot-fit is candidate-only until physical assembly and DXF are qualified.
from .vault_door_pivot_fit import (
    VaultPivotHoleCenter, VaultDoorPivotCandidate,
    project_vault_door_pivot_candidate,
    require_vault_door_pivot_manufacturing_qualification,
)

# Vault source-bound EndCap pivot witness is CHECK-only and cannot grant DXF.
from .vault_door_pivot_fit import (
    VaultEndcapHoleSourceWitness, VaultEndcapPivotSourcePair,
    verify_saved_vault_endcap_pivot_world_sources,
)

# Explicit Receiving Set/Bay physical body-piece marking authority.
from .receiving_box_body_piece_owner import (
    SCOPED_BODY_PIECE_PHYSICAL_EXPORT_MODE,
    supports_scoped_body_piece_physical_export_mode,
    normalize_scoped_body_piece_export_mode,
    selected_receiving_body_piece_marking_scope,
    open_selected_receiving_body_piece_marking_draft,
    open_receiving_body_piece_marking_draft,
    prepare_receiving_body_piece_marking_commit,
    plan_scoped_body_piece_export,
)
from .operator_manual_marking_copy import (
    supports_scoped_body_piece_copy_target,
    list_saved_scoped_body_piece_copy_candidates,
    verify_saved_scoped_body_piece_copy,
    place_saved_scoped_body_piece_copy,
)
