"""Canonical root/CI product regression slice for WHD.

This runner owns the reusable product acceptance coverage that previously lived
in branch/issue-specific GitHub Actions workflows.  The canonical root and PR
CI call this same command; workflow YAML must not duplicate the pytest list.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
COMMAND = "python tools/product_ci_regression.py"

PYTEST_PATHS = (
    # #2376: WHD-owned CADSplit Worker protocol/Frame wire schema rejection gates.
    "tests/test_issue2376_cadsplit_worker_contract.py",
    # #2377: no-Tk Worker CLI, batch dispatch and safe failure receipts.
    "tests/test_issue2377_cadsplit_headless_cli.py",
    # #2378: W-03 resource-byte/Policy/dimensions stale fail-closed preflight.
    "tests/test_issue2378_prepare_evidence_preflight.py",
    # #2378: authoritative Door-local Frame and HMAC preparation token binding.
    "tests/test_issue2378_prepare_frame_token.py",
    # #2378: RFC8785 request identity, unchanged on transport retry.
    "tests/test_issue2378_request_canonical.py",
    # #2378: WHD-owned Door prepare orchestration and stale signed receipt.
    "tests/test_issue2378_prepare_batch.py",
    # #2378: W-03 v1.1.0 is additive; original W-01/W-02 v1.0.0 must remain stable.
    "tests/test_issue2378_wire_minor_version.py",
    # #2379: real FinalScene DXF Save→Reload entire batch and rollback.
    "tests/test_issue2379_verified_finalscene_batch.py",
    # #1795: live Tk Main GUI / 3D revision, initialization, runtime-only sync.
    "tests/test_phase6_sync_envelope.py",
    # #1792: canonical full-file GUI/3D runtime performance acceptance.
    "tests/test_phase6_gui_performance_contract.py",
    # #1794: immutable DXF reload/source-fail gate + derived invalidation.
    "tests/test_phase6_derived_cache_owner.py",
    "tests/test_phase6_part_switch_performance.py",
    # CADCraft experimental DXF viewer must not modify the existing Hole Editor.
    "tests/test_cadcraft_hole_editor_preview.py",
    "tests/test_cadcraft_hole_editor_tk_opt_in.py",
    # #1817: cached per-Bay Receiving preview must track adjacent Joint and
    # preceding world placements, but not unrelated trailing W/H/D.
    "tests/test_issue1817_preview_dependency_cache.py",
    # #1819: loaded .p6fold projects must retire old Bay scene/material caches.
    "tests/test_phase6_project_controller.py::test_issue1819_loading_project_releases_prior_designer_derived_scenes",
    "tests/test_phase6_project_controller.py::test_issue1819_failed_project_load_preserves_current_valid_cache",
    "tests/test_issue1819_manufacturing_cache_bounds.py",
    "tests/test_issue1819_real_manufacturing_dxf_parity.py",
    # Original 116-item audit: once-per-PR integrated 2D→3D→2D, persisted
    # annotations, real Receiving door DXF, and original Tk GUI routing.
    # Keep these six existing suites in ONE canonical Product CI and retain
    # distinct Windows visual UAT as a separate manual acceptance gate.
    "tests/test_phase6_2d_3d_round_trip.py",
    "tests/test_dm6_save_reload_semantic_determinism.py",
    "tests/test_receiving_door_dxf_roundtrip.py",
    "tests/test_original_fold_designer_gui_integration.py",
    "tests/test_gui_manufacturing_adapter.py",
    "tests/test_gui_fold_designer_transaction_contract.py",
    "tests/test_issue1819_manufacturing_cache_rss_plateau.py",
    "tests/test_issue1819_settings_scroll_callback_lifecycle.py",
    "tests/test_manufacturing_mesh_reuse.py",
    "tests/test_fold_mapping_preparation_performance.py",
    "tests/process/test_product_ci_sharding.py",
    "tests/test_ci_bounded_install.py",
    "tests/test_issue1464_custom_manufacturing.py",
    "tests/test_issue1465_quantity_ui.py",
    "tests/test_issue1466_quantity_bom.py",
    "tests/test_issue1467_quantity_dxf_groups.py",
    "tests/test_issue1468_quantity_check.py",
    "tests/test_issue1501_nfb_check_quantity_gate.py",
    # #1504 AC39: assert old full-cabinet NFB paths never bypass real partial guards.
    "tests/test_issue1501_nfb_legacy_export_guard.py",
    "tests/test_issue1501_nfb_manifest_ui.py",
    "tests/test_issue1501_receiving_nfb_partial_ui_export.py",
    "tests/test_issue1501_highlighted_partial_dxf_dispatcher.py",
    "tests/test_issue1501_live_partial_writer.py",
    "tests/test_issue1502_nfb_base_batch_export_gate.py",
    # #1490: source-required physical PAD cannot vanish in a complete DXF selection.
    "tests/test_issue1490_full_cabinet_pad_completeness.py",
    # #1490: certify ALL installed sheets and atomic physical DXF SHA/Q receipt.
    "tests/test_issue1490_software_mfg2_whole_cabinet_receipt.py",
    # #1490: the ORIGINAL Quantity GUI route must also include per-version PAD Q.
    "tests/test_issue1490_quantity_complete_pad_export.py",
    "tests/test_issue1503_deferred_pad_ear_manufacturing.py",
    # #1503/#1504: PAD+real Base full-T mating, per-tier CHECK/Q DXF/BOM,
    # normal Tk 2D and source guards must run BEFORE a localX PR merges.
    # The PAD push-only workflow is supplementary, not the PR merge gate.
    "tests/test_receiving_nfb_pad_pair_manufacturing.py",
    "tests/test_receiving_pad_native_tk_operator_selector.py",
    "tests/test_receiving_flat_pad_source_routing.py",
    "tests/test_receiving_nfb_pad_generator.py",
    "tests/test_receiving_nfb_pad_depth_policy_tiers.py",
    "tests/test_receiving_nfb_pad_part.py",
    "tests/test_receiving_nfb_pad_operator_parts.py",
    "tests/test_receiving_nfb_pad_delivery.py",
    "tests/test_receiving_nfb_pad_assembly_preview.py",
    "tests/test_receiving_nfb_pad_preview_cache.py",
    "tests/test_receiving_nfb_pad_real_renderer.py",
    "tests/test_receiving_nfb_pad_base_mating.py",
    "tests/test_receiving_flat_base_single_nfb_true_z.py",
    "tests/test_receiving_nfb_depth_surface_policy.py",
    # #1503: per-tier physical Base Plate skin + EAR target Z unified regression.
    "tests/test_receiving_tier_ear_assembly_xy.py",
    "tests/test_receiving_tier_ear_z_targets.py",
    "tests/test_receiving_center_brand_anchor_125sn.py",
    # #1503: every source-defined layer ear must be its own real geometry and XY/Z owner.
    "tests/test_receiving_tier_fixing_plate_owner_ids.py",
    # #1503: actual folded 3D Base Plate skin must match EACH source EAR target.
    "tests/test_issue1503_actual_assembly_ear_contact_receipt.py",
    "tests/test_issue1503_revised_bend_formed_skins.py",
    # #1503: formed T2 BEND23 actual assembly 3D overlay / no false MFG.
    "tests/test_issue1503_formed_fixing_plate_3d_assembly_view.py",
    # #1503: only real bent flange skin may define side-panel weld contact.
    "tests/test_issue1503_formed_ear_side_contact.py",
    # #1503: side-owned physical UV contact and CUTTING/BEND conflict proof.
    "tests/test_issue1503_real_side_uv_backprojection.py",
    "tests/test_issue1503_side_marking_preview_collision.py",
    # #1503: selected GUI side 2D-only EAR marks, never manufacturing part.
    "tests/test_issue1503_real_side_piece_2d_preview.py",
    # #1503: actual opposed EAR+SIDE skin fit, never weld release.
    "tests/test_issue1503_real_ear_side_weld_skin_mating.py",
    # #1503 source EAR/SIDE CHECK-only DXF must roundtrip as an atomic pair.
    "tests/test_issue1503_ear_side_check_only_dxf.py",
    # #1503 real operator GUI CHECK-only entry is separate from manufacturing.
    "tests/test_issue1503_ear_side_check_gui_entry.py",
    # #1503: real GUI invocation and side CHECK UV parity after project reload.
    "tests/test_issue1503_ear_side_check_gui_e2e_save_reload.py",
    # #1503: actual Primary 3D Tk startup must SHOW the operator button.
    "tests/test_issue1503_primary_real_tk_check_button.py",
    # #1503 real physical SIDE sheet-only manufacturing marking (not full box/PAD).
    "tests/test_issue1503_side_only_production_marking.py",
    "tests/test_issue1503_side_only_mfg_gui.py",
    # #1503: normal selected-DXF auto side weld MARKING, no extra UI buttons.
    "tests/test_issue1503_auto_side_marks_in_normal_export.py",
    # #1503 Windows real project-open UAT: current per-hole CSV V5 identity survives .p6fold v3.
    "tests/test_issue1503_nfb_v5_p6fold_roundtrip.py",
    # #1500/#1503/#1504: old .p6fold native Tk source→Confirm All→
    # real Base/EAR 2D/3D/SIDE marks→Save/Reload, and original saved
    # BasePlate source retention. These must run on *PR* exact HEAD.
    "tests/test_issue1503_reopen_base_presence.py",
    "tests/test_issue1503_saved_project_gui_red.py",
    "tests/test_receiving_two_tier_physical_base_parts.py",
    # #1503 actual native Tk Confirm All -> physical CSV NFB -> 2D/3D
    # Base Plates and true four EAR-side 3D MARKING, including multi candidate
    # storage-before-Apply and per-Bay physical isolation. Exact CI required:
    # source DTO-only GREEN is NOT a substitute for these real GUI tests.
    "tests/test_issue1503_csv_committed_config.py",
    "tests/test_issue1503_quantity_nfb_source_owner.py",
    "tests/test_issue1503_nfb_manufacturing_transport.py",
    "tests/test_issue1503_single_gui_real_tier_2d3d.py",
    # EAR mesh and Base Plate controls remain independent in all four states.
    "tests/test_issue1503_fixing_plate_3d_visibility.py",
    "tests/test_issue1503_primary_2d_ear_source_authority.py",
    "tests/test_receiving_fold_designer_ear_side_marks.py",
    "tests/test_receiving_base_source_owned_part_session.py",
    "tests/test_receiving_fresh_family_autosource.py",
    "tests/test_issue1503_primary_receiving_base_plate_source.py",
    "tests/test_issue1503_multi_candidate_nfb_apply_gui.py",
    "tests/test_issue1503_multi_nfb_bay_isolation.py",
    # #1901 GUI must consume actual #1502 source-owned multi-tier PartSpecs.
    "tests/test_issue1901_csv_v5_gui_real_tier_sources.py",
    "tests/test_issue1494_nfb_x_shadow_projection.py",
    # Current owner-confirmed W800/2=360 must exercise real editor, Base+DXF.
    "tests/test_receiving_w800_two_nfb_360.py",
    "tests/test_issue1496_index_color_evidence.py",
    "tests/test_issue1496_nfb_dxf_source.py",
    # Native originals require explicit WHD_NFB_SWITCH_INDEX_CSV /
    # WHD_NFB_400_SOURCE_DXF and are not present on PR CI. Mandatory
    # canonical JUnit forbids skipped cases: select only deterministic tests.
    "tests/test_issue1496_nfb_index_unique_sources.py::test_csv_filenames_are_unique_per_brand_not_per_model_or_dimensions",
    "tests/test_issue1496_nfb_index_unique_sources.py::test_case_insensitive_dedupe_only_within_same_brand",
    "tests/test_issue1496_nfb_index_unique_sources.py::test_no_directory_traversal_and_unrecognized_cells_are_diagnostic",
    "tests/test_issue1496_nfb_index_unique_sources.py::test_batch_actual_source_is_read_once_and_missing_is_unknown",
    "tests/test_issue1496_nfb_index_unique_sources.py::test_brand_columns_required_and_no_metadata_column_interpreted_as_dxf",
    "tests/test_issue1496_nfb_index_unique_sources.py::test_real_uploaded_42_row_index_golden_manifest_is_consistent",
    "tests/test_issue1496_nfb_index_unique_sources.py::test_no_matching_file_is_sentinel_not_corrupt_dxf_filename",
    "tests/test_issue1496_real_nfb_source_observation.py::test_source_witness_has_traceable_region_partition_and_no_false_certs",
    "tests/test_issue1496_nfb_source_inventory_report.py",
    # Real legacy DXF Color150 profile and invalid mm source must be exercised
    # by canonical full product CI, not just a dormant file in the tree.
    "tests/test_issue1497_shihlin400_cutting_trial.py",
    "tests/test_issue1497_w800_three_canonical_cutting.py",
    "tests/test_issue1497_w800_three_ui_worldx.py",
    "tests/test_issue1498_nfb_part_readiness.py",
    # #1500 persisted NFB UI-1B submit/copy/Undo used to be absent from the
    # canonical run despite full PR GREEN. Keep exact, no-skip transaction,
    # world-X/source, and genuine 723-mm DXF lifecycle checks here.
    "tests/test_issue1500_nfb_transactions.py",
    "tests/test_issue1500_nfb_ui1b_bridge.py",
    "tests/test_issue1500_nfb_worldx_runtime.py",
    "tests/test_issue1500_real_nfb_dxf_lifecycle.py",
    "tests/test_issue1500_nfb_operator_gui_transactions.py",
    # Multi-Bay one canonical INNER editor; left Set/Bay sidebar is -10%
    # initially and the sash remains operator-draggable across tab changes.
    "tests/test_receiving_multi_clean_nfb_draggable_sidebar_20261028.py",
    # True PRIMARY Phase6 sidebar -10% draggable sash; preserve right 3D
    # viewport; no duplicate NFB parts list in multi-Bay inner-door view.
    "tests/test_phase6_main_sidebar_sash_and_no_multi_nfb_list_20261028.py",
    # #1500: live Receiving candidate Save As -> reopen -> independent Bay2.
    "tests/test_issue1500_receiving_candidate_main_save.py",
    "tests/test_issue1504_v14_ac_traceability.py",
    # One reconciliation of 79 original unsigned ACs to actual CI source tests;
    # 4 source-scoped signed only; real GUI/MFG and old-reader gates remain.
    "tests/test_issue1504_79ac_batch_acceptance_gate.py",
    # #1504 seven exact multi-witness source signoffs; no GUI/MFG overclaims.
    "tests/test_issue1504_seven_ac_source_signoff_batch.py",
    "tests/test_issue1504_ac04_ac19_source_transactions.py",
    "tests/test_issue1504_ac05_v5_physical_rotation_dxf.py",
    "tests/test_issue1504_ac27_swt06_v5_physical_q16_transactions.py",
    "tests/test_issue1504_ac32_nfb_x_impact_operator.py",
    "tests/test_issue1504_ac32_original_inner_tk_x_undo.py",
    "tests/test_issue1504_ac54_swt31_current_v5_project_schema.py",
    "tests/test_issue1504_ac29_swt19_v5_reload_source_rederive.py",
    "tests/test_issue1504_ac21_swt14_quantity_brand_scoping.py",
    "tests/test_issue1504_ac20_swt13_brand_confirm.py",
    "tests/test_issue1504_ac20_swt13_native_inner_brand_gui.py",
    "tests/test_issue1504_one_nfb_brand_rule_mode_projection.py",
    "tests/test_issue1504_ac01_receiving_only_actual_tk_entry.py",
    "tests/test_issue1504_unified_inner_nfb_layer_count.py",
    "tests/test_issue1504_ac18_original_tk_datum.py",
    "tests/test_issue1504_ac47_operator_discard_confirm.py",
    "tests/test_issue1504_ac09_ac24_current_csv_live_diagnostics.py",
    "tests/test_issue1504_ac09_ac24_actual_csv_manufacturing_gates.py",
    "tests/test_issue1504_ac09_ac24_original_multibay_independent_export.py",
    "tests/test_issue1504_ac30_current_nominal_no_fake_cutting.py",
    "tests/test_issue1504_brand_inheritance_current_csv.py",
    "tests/test_issue1504_current_nfb_y_ac10_swt02.py",
    "tests/test_issue1502_current_csv_pad_check_q_provenance.py",
    "tests/test_issue1504_ac25_reselection_nominal_x.py",
    # #1504 AC-22/SWT-15: current CSV V5 UI unknown-X and actual Bay/Quantity
    # .p6fold persistent identity, explicit zero/NONE, no fake approval.
    "tests/test_issue1504_ac22_swt15_current_x_persistence.py",
    # #1504 batched current CSV V5 editor Undo/cancel → independent quantity
    # versions → real project Save/Reload/rotation, source fail-closed.
    "tests/test_issue1504_batched_current_nfb_transactions.py",
    # #1504: real Single/Quantity Confirm All validates detached NFB+Family
    # before any live version mutation; rejects bad source/geometry atomically.
    "tests/test_issue1504_quantity_nfb_confirm_atomic.py",
    # #1504 source-owned V5 NFB independent slot identities, ordering and
    # X, quarter-turn inheritance, no mirrors or nominal-to-MFG promotion.
    "tests/test_issue1504_swt03_nfb05_current_unit_rotation.py",
    "tests/test_issue1504_legacy_fixture_real_gui_gate_cycle.py",
    "tests/test_issue1504_quantity_ear_z_set_identity.py",
    # #1504 exact function audit uncovered these five previously unselected
    # UI-1A / native-source preview / MFG-1 preflight owner suites.
    "tests/test_issue1491_nfb_ui1a.py",
    # #1503 depth-only PAD predicate: exact 1 layer / 2 units / unequal CSV depths.
    "tests/test_receiving_switch_model_catalog_20261011.py",
    "tests/test_issue1492_nfb_real_dxf_preview.py",
    "tests/test_issue1504_ac03_ac15_native_source_panel.py",
    "tests/test_issue1504_swt12_cross_owner_baseline.py",
    "tests/test_issue1504_swt23_current_csv_legacy_exclusion.py",
    "tests/test_issue1493_nfb_draft_transactions.py",
    "tests/test_issue1497_nfb_cutting_preflight.py",
    "tests/test_issue1497_configured_nfb_manufacturing_release.py",
    "tests/process/test_issue1504_required_nfb_regression_selectors.py",
    # #1504 discovered these three owner regressions were absent from canonical
    # even though test cases existed: actual 1100 Y, saved NFB schema,
    # source-scoped per-piece partial export. No duplicate selectors.
    "tests/test_issue1495_receiving_nfb_y_projection.py",
    # Actual highlighted Set/Bay dimension adapter: NFB X invalidation must
    # preserve the one-normalization batch performance contract.
    "tests/test_issue1112_receiving_set_bay_editor.py",
    "tests/test_issue1499_nfb_persistence.py",
    "tests/test_issue1501_nfb_export_manifest.py",
    # #1502 actual BasePlatePartSpec -> EAR slots -> verified NFB -> FinalScene -> DXF.
    # These were missing from the canonical product run: a GREEN alone did not
    # exercise the new production geometry. Optional customer DXF replays are
    # deliberately excluded until those original files are available.
    "tests/test_issue1502_existing_base_nfb_assembly.py",
    "tests/test_issue1502_receiving_existing_base_plate_patterns.py",
    "tests/test_issue1502_receiving_base_family_routing.py",
    "tests/test_issue1502_receiving_gui_base_bridge.py",
    "tests/test_issue1502_live_nfb_base_partial_export.py",
    "tests/test_issue1502_nfb_door_base_pair_receipt.py",
    "tests/test_issue1502_atomic_door_base_pair_dxf.py",
    "tests/test_issue1502_paired_real_dxf_check_q.py",
    "tests/test_issue1502_editable_nfb_source_format.py",
    "tests/test_issue1502_receiving_single_base_workspace.py",
    "tests/test_issue1502_nfb_base_source_projection.py",
    # V5 CSV is the current source of NFB openings and screw pitches.
    # #1502's source-derived plate selection and actual standalone V5 DXF
    # were previously OMITTED from mandatory Product Regression despite
    # source/GUI changes. Run both in every CI shard manifest, fail closed.
    "tests/test_issue1502_source_derived_center_base.py",
    "tests/test_issue1502_csv_v5_part_only_manufacturing.py",
    # The normal 2D/3D selection and source-owned installed AssemblyScene
    # must be checked as well as manufacturing DXF: visible part != release.
    "tests/test_issue1502_primary_2d_committed_base_visibility.py",
    "tests/test_issue1502_csv_finalscene_installed_assembly.py",
    "tests/test_issue1502_v5_csv_base_x_stable.py",
    # Same V5 CSV source geometry on separate, truly owned NFB-tier plates.
    "tests/test_issue1502_v5_csv_tier_bases.py",
    "tests/test_issue1502_v5_csv_check_q_preview.py",
    "tests/test_issue1502_nfb_ear_base_assembly_contract.py",
    "tests/test_issue1502_nfb_finalscene_composite.py",
    # Mandatory actual 2D/3D/DXF acceptance for current numeric CSV source:
    # The earlier CI list omitted these new production tests, so GREEN did
    # not establish saved-DXF reopen, EAR, quantity or multi-Bay coverage.
    "tests/test_issue1502_csv_is_only_normal_finalscene_source.py",
    "tests/test_issue1502_current_csv_original_pair_dxf.py",
    "tests/test_issue1502_current_csv_original_two_tier_dxf.py",
    "tests/test_issue1503_signed_formed_fixed_plate_normal_dxf.py",
    "tests/test_issue1502_single_button_full_csv_receiving_export.py",
    "tests/test_issue1502_quantity_current_csv_full_batch.py",
    "tests/test_issue1502_current_csv_multi_bay_once.py",
    # #1702 multi-Set/Bay independent DXF MARKING and project Save→Reload acceptance.
    "tests/test_issue1702_multibay_final_acceptance_20261029.py",
    "tests/test_issue1502_multibay_original_gui_export_integration.py",
    "tests/test_issue1502_two_tier_csv_left_without_manual_base.py",
    "tests/test_issue1502_gui_tier_source_export_checkbox.py",
    "tests/test_issue1502_source_side_crossing_mark_dxf.py",
    "tests/test_issue1502_lower_four_nfb_mount_source.py::test_only_original_lower_four_circles_are_mounting_screws",
    "tests/test_issue1502_lower_four_nfb_mount_source.py::test_source_lower_circle_mismatch_cannot_guess_a_quartet",
    "tests/test_issue1502_lower_four_nfb_mount_source.py::test_native_lower_screw_needs_matching_upper_NFB_source_identity",
    "tests/test_issue1502_nfb_upper_base_native_process.py::test_shihlin_upper_native_color30_cutting_lines_are_closed_without_new_edges",
    "tests/test_issue1502_nfb_upper_base_native_process.py::test_bad_color30_graph_and_ambiguous_process_color_fail_closed",
    "tests/test_issue1502_nfb_upper_base_native_process.py::test_marking_can_remain_open_without_becoming_cutting",
    "tests/test_issue1502_nfb_upper_base_native_process.py::test_exact_source_sha_and_upper_anchor_must_match",
    "tests/test_issue1502_nfb_source_regions.py::test_native_groups_keep_aci212_upper_and_lower_separately",
    "tests/test_issue1502_nfb_source_regions.py::test_cross_boundary_source_entity_is_ambiguous_not_auto_assigned",
    "tests/test_issue1502_nfb_source_regions.py::test_hash_handle_size_and_upper_lower_owner_fail_closed",
    "tests/test_issue1502_nfb_source_regions.py::test_insert_complex_group_is_not_silently_flattened_into_a_plate",
    "tests/test_issue1469_v15_acceptance.py",
    "tests/test_issue390_settings_contracts.py",
    "tests/test_issue500_settings_profile_projection.py::test_issue500_requires_frozen_request_and_plan_contracts",
    "tests/test_issue500_settings_profile_projection.py::test_issue500_pure_projection_is_deterministic_and_carries_required_plan_fields",
    "tests/test_issue1463_receiving_modes.py",
    # Audit116: rejected Receiving mode cannot leave a frozen/orphan modal.
    "tests/test_audit116_receiving_modal_failed_switch_cleanup.py",
    "tests/test_issue357_manufacturing_result_contracts.py",
    "tests/test_issue356_manufacturing_adapter.py",
    "tests/test_issue371_t7_update_runtime_behavior.py",
    "tests/test_issue1462_custom_parts.py",
    "tests/test_issue1461_receiving_2d_settings.py",
    "tests/test_issue1331_receiving_shared_settings.py::test_real_settings_preview_exports_every_piece_and_reload_keeps_each_bay",
    "tests/test_issue1460_quantity_model.py",
    "tests/process/test_issue533_c1_anti_regrowth.py",
    "tests/test_dm1_divider_physical_contract.py",
    "tests/test_dm3_divider_canonical_relief_contract.py",
    "tests/test_dm4_divider_resolved_sinks.py",
    "tests/test_issue39_divider_relief.py",
    "tests/test_issue63_regression_red.py",
    "tests/test_issue71_divider_relief_components.py",
    "tests/test_issue74_divider_side_front_penetration.py",
    # Retired mirrored-LEFT +T relief must never silently re-enter CUTTING.
    "tests/test_issue83_divider_cross_registry.py",
    # /debug: 7mm C slot / real first-22 Z witness must be truly selected.
    "tests/test_receiving_C_slot_22mm_real_world_debug.py",
    "tests/test_issue517_receiving_live_switch_ui_export_marking.py",
    # Tk/Xvfb contract: real mapped modal windows, highlights and multi-Bay apply.
    "tests/test_receiving_multi_settings_stage_20261010.py::test_issue1791_main_sketch_configure_burst_coalesces_one_idle_paint",
    "tests/test_receiving_multi_settings_stage_20261010.py::test_issue1791_cancelled_idle_redraw_never_paints_destroyed_canvas",
    "tests/test_receiving_multi_settings_stage_20261010.py::test_modal_fullscreen_strict_controls_apply_and_highlight",
    "tests/test_receiving_multi_settings_stage_20261010.py::test_compact_candidates_and_set_controls_use_original_combobox",
    "tests/test_receiving_multi_settings_stage_20261010.py::test_sketch_multi_highlights_drive_existing_endcap_edits_without_link_buttons",
    "tests/test_receiving_multi_settings_stage_20261010.py::test_last_highlight_can_be_cleared_without_implicit_reselection",
    "tests/test_receiving_multi_settings_stage_20261010.py::test_inner_door_version_applies_to_both_highlighted_bays",
    # #1818: real Tk reentrant preview requests must never render stale
    # geometry or write stale errors after candidate switch / window close.
    "tests/test_receiving_multi_settings_stage_20261010.py::test_issue1818_real_cut_preview_latest_selection_wins_during_reentrant_provider",
    # #2517 R5 GUI/Engine 3D acceptance: full operator view suite guards
    # cached display selection, nested Tk, and public presentation owners.
    "tests/test_phase6_3d_operator_view.py",
    # Real live designer viewport/camera interaction, not a mocked canvas.
    "tests/test_phase6_3d_view_regressions.py::test_real_tk_3d_only_layout_scroll_zoom_and_unfolded_size_label",
    # True rendered 3D geometry hit, not currently highlighted sidebar part.
    "tests/test_phase6_3d_mesh_hole_entry.py",
    "tests/test_issue1640_mode_navigation.py::test_mode_toggle_and_manager_stay_operable_without_forced_window_exit",
    "tests/test_issue1640_floating_scroll.py::test_real_popup_reuses_one_nonmodal_toplevel_without_applying_candidate",
    "tests/test_receiving_weld_ear_mounting.py",
    # Revised uploaded 固定片.dxf T2 actual BEND23 and moved CUTTING slots.
    "tests/test_issue1503_revised_fixed_plate_source_bend.py",
    "tests/test_issue1050_receiving_mother_plate_marking.py",
    # #1702 exact single-cabinet source-to-physical-DXF self-acceptance.
    "tests/test_issue1702_single_cabinet_final_acceptance_20261029.py",
    # #1702 Windows-discovered legacy multipart Save→Reload, Joint and physical-piece parity.
    "tests/test_phase6_receiving_multipart_integration.py::test_receiving_multipart_project_round_trip_preserves_joints_shrinks_features_and_piece_identity",
    "tests/test_receiving_inner_frame_last_flange_contact.py",
    "tests/test_phase6_t15_inner_door_panels.py",
    "tests/test_issue1901_inner_door_feature_candidates.py",
    "tests/test_issue1901_receiving_editor_commit_boundary.py",
    # NFB subtab is draft-only; main Confirm routes by the actual entry, not project mode.
    "tests/test_receiving_nfb_entry_scoped_transactions.py",
    "tests/test_issue1901_receiving_settings_editor_buttons.py",
    "tests/test_issue1901_verified_nfb_editor_import.py",
    "tests/test_issue1901_single_quantity_source_proof.py",
    "tests/test_issue1901_csv_native_editor.py",
    # CSV recheck invalidates old physical GUI scenes and source label.
    "tests/test_issue1901_csv_preview_invalidation.py",
    "tests/test_issue1901_inner_editor_atomic_confirm.py",
    # User: Receiving inner door holes belong to original Hole Editor; no duplicate CSV opening popups.
    "tests/test_receiving_inner_editor_no_csv_opening_popup.py",
    "tests/test_receiving_native_nfb_tab_flow.py",
    "tests/test_receiving_nfb_main_canvas_visual.py",
    # #1504 native NFB full-preview invalid index cannot alter live HoleEditor
    # draft, existing operator holes, Undo or Cancel All transactions.
    "tests/test_issue1504_native_nfb_preview_transaction.py",
    "tests/test_phase6_t16_receiving_placement.py",
    "tests/test_phase6_t17_receiving_inner_door_80.py",
    "tests/test_issue1113_receiving_joint_lock_geometry.py",
    "tests/test_issue1114_receiving_pairing_marking.py",
    "tests/test_corner_parameter_lock.py",
    "tests/test_issue509_receiving_horizontal_marking.py",
    "tests/test_issue510_receiving_back_panel_modes.py",
    "tests/test_dxf_acceptance.py::test_saved_dxf_acceptance_passes_exact_roundtrip",
    "tests/test_multipart_dxf_acceptance.py::test_resolved_saved_dxf_acceptance_reopens_every_physical_part",
    "tests/test_resolved_manufacturing_export.py::test_resolved_dxf_export_uses_exact_canonical_render_data_without_rebuilding",
    # Mandatory 3D operator OUTSIDE -> material BEND -> OUTSIDE round-trip gate.
    "tests/test_outside_bend_bidirectional_hard_gate.py",
    "tests/test_final_scene_input_to_assembly_direction.py::test_physical_3d_input_preview_never_reads_back_from_assembly",
    "tests/test_final_scene_input_to_assembly_direction.py::test_manufacturing_adapter_reads_active_3d_input_not_assembly_result",
    "tests/test_phase6_3d_single_source_renderer.py::test_2d_and_3d_equal_door_state_share_exact_render_data_object",
    # Real W800, single & assembled doors, and all FinalScene skins must be grid-free.
    "tests/test_receiving_smooth_3d_no_mesh_triangulation.py::test_real_receiving_all_panels_shaded_without_triangle_edges",
    # Real raster check: translucent sheet facets render without seams.
    "tests/test_phase6_gridless_surface_opacity.py",
    "tests/test_receiving_smooth_3d_no_mesh_triangulation.py::test_flat_part_keeps_authoritative_bend_and_marking_with_no_mesh_lines",
    "tests/test_receiving_smooth_3d_no_mesh_triangulation.py::test_single_door_cutting_rims_and_bends_without_mesh_edge_overlay",
    "tests/test_receiving_smooth_3d_no_mesh_triangulation.py::test_outer_door_assembly_renders_real_cutting_rim_and_source_bend",
    "tests/test_phase6_3d_single_source_renderer.py::test_all_final_scene_parts_do_not_restore_triangle_grid_overlays",
    # #2517 R5 repaired full assembly suite: public Engine world placement,
    # restored delta/unsolved probes, display-only canonical material and
    # explicit missing-T rejection; prevents untested old private fallbacks.
    "tests/test_phase6_assembly_3d_view.py",
    # All certified assembly intents: real Tk/Xvfb 2D/3D, collision-probe opt-in and reload parity.
    "tests/test_phase6_assembly_registry_gui_matrix.py",
    # Corner-policy rule duplicates must fail closed, using the real policy owner.
    "tests/test_certified_relief_registry_completion.py",
    # #1796: real Tk Main GUI and connected Designer persistence boundaries.
    "tests/test_phase6_project_file.py::test_global_save_save_as_and_open_round_trip_project_without_forcing_3d",
    "tests/test_phase6_project_file.py::test_main_connected_designer_project_save_as_persists_current_live_canonical_state",
    "tests/test_phase6_project_file.py::test_project_round_trip_preserves_verified_joint_relief_state",
    "tests/test_phase6_project_file.py::test_p6fold_round_trip_preserves_receiving_bottom_wrap_linkage_and_reserves",
    # D1-01..D1-12 production geometry/manufacturing regressions.
    "tests/test_d1_geometry_manufacturing_fixes.py",
    # D2-01..D2-05 GUI save/reload, per-cell door indicator and Taiwan clock.
    "tests/test_phase6_project_file.py::test_d2_01_reset_door_indicator_offset_y_does_not_raise_name_error",
    "tests/test_phase6_project_file.py::test_d2_02_snapshot_and_live_sync_preserve_door_distance_datum_and_per_cell_indicator_states",
    "tests/test_phase6_project_file.py::test_d2_03_fold_designer_part_spec_uses_per_cell_indicator_state_for_multi_door",
    "tests/test_phase6_project_file.py::test_d2_04_and_d2_05_timestamps_use_taipei_timezone",
    # Bridge registry-choice NameError and Taipei diagnostics output must stay
    # in the exact-head, no-skip product PR gate (not manual-only verification).
    "tests/test_phase6_diagnostics_ownership.py",
    "tests/test_issue446_registry_diagnostics_presentation_owner.py",
    "tests/test_issue624_phase7_a7_bridge_residual_reduction.py::test_issue1221_registry_presentation_translation_is_panel_owned",
    # Original 14-bug audit plus independent boundary guards must run on PR
    # exact HEAD; a manual 27-pass smoke run is not a manufacturing receipt.
    "tests/test_deep_audit_14_bugs_regression.py",
    "tests/test_deep_audit_14_bugs_boundary_guards.py",
    # Original R4–R6 audit source suites: 48 direct test functions for 66
    # reported fixes, in addition to (not instead of) later manual guards.
    "tests/test_deep_audit_round4_bugfixes.py",
    "tests/test_deep_audit_round5_bugfixes.py",
    "tests/test_deep_audit_round6_bugfixes.py",
    # Source-review gate: never silently drop original 116/87 functional
    # regression witnesses while claiming historic audit coverage.
    "tests/process/test_audit116_original_six_round_witnesses.py",
    # Port only source-valid R9 guards; old 3D folding signs are obsolete.
    "tests/test_audit116_round9_current_source_guards.py",
    # Manual R4–R6 source repairs: marking, DXF, assembly placement, cache.
    "tests/test_manual_audit_source_guards_20261023.py",
    # Directly audited R4 source gaps missing from merged localX.
    "tests/test_manual_r4_verified_source_gaps_20261024.py",
    # R5 saved Quantity/Bay, NFB and physical base plate source guarantees.
    "tests/test_manual_r5_persistence_and_base_guards_20261024.py",
    # R6 manually traced V5 brand, source EAR-Z and physical corner/DTO guards.
    "tests/test_manual_r6_source_z_and_corner_guards_20261024.py",
    # Source-reviewed R4 #61/#62/#65 and explicit readback signoff of #64.
    "tests/test_manual_audit_r4_61_62_65_20261024.py",
    # R7 manual source verification, custom-only diff and part adapter finite values.
    "tests/test_manual_r7_custom_and_finite_guard_20261024.py",
    # R5 #72/#74/#75/#78/#79 source-verified regressions.
    "tests/test_manual_r5_source_numeric_holes_20261024.py",
    # R5 #80/#85/#86/#88/#89 Set/Bay, source frame, and editor contracts.
    "tests/test_manual_r5_second_source_guards_20261024.py",
    # R5 #92/#94/#95 CADCraft and Door/Divider numeric source contract.
    "tests/test_manual_r5_panels_cadcraft_guards_20261024.py",
    # R6 persisted lock, three-piece explicit dimensions and EndCap bounds.
    "tests/test_manual_r6_structure_reconciliation_20261024.py",
    # Source verified R5 #91 persisted Door layout numeric authority.
    "tests/test_manual_r5_91_saved_door_topology_20261024.py",
    # R5 #87 malformed Door/Divider topology must not generate unverified marking.
    "tests/test_manual_r5_87_joint_marking_invalid_layout_20261024.py",
    # R5 #93 direct Hole Editor reference and round spacing source controls.
    "tests/test_manual_r5_93_hole_editor_finite_inputs_20261024.py",
    # R5 #71: primary CUTTING and auxiliary layered process contours remain distinct.
    "tests/test_manual_r5_71_mixed_profile_primitives_20261024.py",
    # R6 damaged DXF: last-known-good remains preview-only on parser errors.
    "tests/test_manual_r6_baseline_dxf_parser_lkg_20261024.py",
    # R6 actual physical contact polygon must have finite, typed XYZ points.
    "tests/test_manual_r6_contact_boundary_xyz_20261024.py",
    # R6 source: complete fold profiles never depend on incidental material bounds.
    "tests/test_manual_r6_lazy_mesh_profile_material_bounds_20261024.py",
    # R6 raw Box Body W / join / side Fold ingresses reject nonfinite and boolean sizes.
    "tests/test_manual_r6_box_body_split_finite_ingress_20261024.py",
    # R6 direct corner residuals may never bypass cross-slot or secondary-cut validity.
    "tests/test_manual_r6_corner_composition_validity_20261024.py",
    # R6 restored side/back panel contract and physical widths are finite.
    "tests/test_manual_r6_side_back_panel_source_finite_20261024.py",
    # R6 assembly/collision UI clearance never permits unlimited nonfinite gap.
    "tests/test_manual_r6_assembly_clearance_finite_20261024.py",
    "tests/test_deep_audit_round2_bugfixes.py",
    # The R3 code-only audit and its closure boundary cases are product gates.
    "tests/test_deep_audit_round3_bugfixes.py",
    # Original 116 #45/R3-13: physical upper Door hole pick after Y mirror + viewport resize.
    "tests/test_manual_audit116_r3_13_mirrored_hole_pick.py",
    # #2083 native-Tk acceptance: exercise current numeric CSV V5 candidate
    # identity, stale-model rejection, real highlighted Bay selection and
    # quantity manager; do not silently rely on legacy DXF-only test fixtures.
    "tests/test_receiving_inner_door_multi_switch_editor_gui_20261011.py",
    "tests/test_receiving_inner_door_version_gui_20261011.py",
    # #2379: append without shifting existing deterministic 3-shard assignments.
    "tests/test_issue2379_wire_feature_preflight.py",
    # #2379: verify original CADSplit DXF source circles before staging.
    "tests/test_issue2379_trusted_source_circle.py",
    # #2379: W-03 source-authenticated WHD Door FinalScene/atomic-batch handoff.
    "tests/test_issue2379_trusted_door_finalscene_batch.py",
)


# #2517 total acceptance: automatically collect every existing issue2517 real
# product test alongside native Hole Editor routing. All 297 current issue
# files were outside the 2026-10-29 measured 304-file baseline.
# The original duration manifest remains historical evidence and is not faked.
_ISSUE2517_ACCEPTANCE_PATHS = (
    tuple("tests/" + path.name
          for path in sorted((ROOT / "tests").glob("test_issue2517_*.py")))
    + ("tests/test_issue293_t5_hole_editor_routing.py",)
)
# Fixed, measured-manifest-independent acceptance lanes; no fabricated times.
# Keep original 304 historical files in their existing measured 18 lanes.
_ISSUE2517_EXPLICIT_FOLLOWUP_OWNERS = {
    "tests/test_issue2517_vault_pivot_saved_cutting_world_skin.py": 3,
    "tests/test_issue2517_multi_door_indicator_plan.py": 16,
    "tests/test_issue2517_primary_endcap_marking_relief_source.py": 3,
    "tests/test_issue2517_saved_vault_tail_no_designer.py": 3,
    "tests/test_issue2517_native_pair_fix_probe.py": 3,
    "tests/test_issue2517_primary_quantity_project_reopen.py": 15,
    "tests/test_issue2517_primary_saved_corner_source.py": 6,
    "tests/test_issue2517_vault_receiving_endcap_corner_native.py": 6,
    # #2517: keep existing lanes stable when adding verified lifecycle/owner tests.
    "tests/test_issue2517_main_corner_lifecycle.py": 6,
    "tests/test_issue2517_primary_reopen_corner_owner_parity.py": 5,
    "tests/test_issue2517_multi_door_dxf_atomicity.py": 16,
    "tests/test_issue2517_no_designer_cell_guard_native.py": 7,
    "tests/test_issue2517_gui_dxf_stage_modal_byte_seal.py": 16,
    "tests/test_issue2517_formal_multidoor_indicator_source_identity.py": 4,
    "tests/test_issue2517_main_selected_export_door_cell_sources.py": 12,
    "tests/test_issue2517_primary_saved_door_indicator_selected_export_tk.py": 5,
    "tests/test_issue2517_owned_custom_component_main.py": 5,
    "tests/test_issue2517_owned_component_seal_ledger.py": 16,
}
# Assign explicit follow-up files without rotating existing issue2517 selectors.
_ISSUE2517_ACCEPTANCE_OWNERS = {
    path: 2 + (index % 16)
    for index, path in enumerate(
        item for item in _ISSUE2517_ACCEPTANCE_PATHS
        if item not in _ISSUE2517_EXPLICIT_FOLLOWUP_OWNERS
    )
} | _ISSUE2517_EXPLICIT_FOLLOWUP_OWNERS
# New acceptance files do not have timings in the historical manifest.
# Keep its measured lanes intact and assign these whole files explicitly.
_ADDITIONAL_ACCEPTANCE_OWNERS = {
    "tests/test_vault_door_pivot_fit.py": 3,
    # Flat-X overlay geometry and folded/flat center-span invariance.
    "tests/test_flat_overlay_formed_fw_candidate.py": 14,
    "tests/test_overlay_center_span_invariant.py": 15,
    "tests/test_issue3508_assembly_cover_interaction.py": 3,
    # #3508: end-cap detached overlay Engine and Main CHECK preview.
    "tests/test_issue3508_head_tail_flat_cover_check.py": 12,
    "tests/test_issue3508_head_tail_dual_project.py": 0,
    # Run 52818190962: lane 13 exit 124 at 2100s, 99%; whole suite 477.28s; lane 8 789.59s.
    "tests/test_issue3508_head_tail_flat_cover_check_main.py": 8,
    "tests/test_issue3508_head_tail_dual_main_transaction.py": 4,
    # #3508: persisted head/tail fixed-band CHECK Engine replay.
    "tests/test_issue3508_head_tail_fastener_band_project.py": 6,
    "tests/test_issue3509_wire_pull_split_openings.py": 5,
    "tests/test_issue3509_independent_cover_fixed_pairs.py": 11,
    "tests/test_issue3509_wire_pull_split_main.py": 11,
    # Run 53158014621: lane 0 passed at 35.07m, whole file 306.0s; lane 3 passed 26.78m.
    "tests/test_issue3509_wire_pull_fixed_pairs_main.py": 3,
    # Run 52963208512: lane 13 at 99% hit 2100s; this whole suite ~102s, lane 12 853.71s.
    "tests/test_issue3509_three_cover_check_main.py": 12,
    # Run 52641956877: lane 12 timeout, whole module 261.72s, lane 7 871.59s.
    "tests/test_issue3509_wire_pull_saved_diagnostics_main.py": 7,
    "tests/test_issue3509_independent_cover_saved_export.py": 17,
    "tests/test_issue3509_wire_pull_split_view.py": 14,
    "tests/test_issue3509_left_shared_opening_folded_strip_check.py": 17,
    "tests/test_issue3509_right_shared_strip_detached.py": 6,
    "tests/test_issue3509_right_shared_strip_workspace.py": 2,
    "tests/test_issue3509_right_shared_strip_main.py": 17,
    # Save/Open and withdrawal extend the native Main case; place the
    # whole selector separately from the new Engine-only persistence test.
    "tests/test_issue3509_right_strip_dual_endcaps_main.py": 0,
    # Run 53168433877: measured whole-file 94.1s; rebalance lane 9 to 7.
    "tests/test_issue3509_right_strip_saved_source.py": 7,
    "tests/test_issue3509_right_individual_thickness.py": 17,
    # Successful run 52653612600 measured complete suite 249.58s; lane 11 1342.22s, lane 16 950.65s.
    "tests/test_issue3509_right_full_pairs_formal.py": 16,
    # v39 withdrawal: native Main and persisted Engine replay remain separate.
    # New base 6f5bad72: lane 5 = 831.07s, lane 13 = 967.35s; v39 actual passes observed ~408s / ~211s.
    # Run 52764249321: lane 2 timed out; whole suite 513.91s, lane 1 892.77s.
    # Run 52830717541: lane 1 exit124 at 84%, whole suite 536.19s; lane 4 902.54s (1281.67s on 52821778387).
    "tests/test_issue3509_right_full_pairs_withdrawal_main.py": 4,
    # Successful run 52653612600 measured complete suite 119.55s; lane 13 1355.52s, projected lane 4 1073.40s.
    "tests/test_issue3509_saved_v39_withdraw_preview.py": 4,
    "tests/test_issue3509_right_individual_thickness_main.py": 8,
    "tests/test_issue3509_left_mixed_strip_junction.py": 9,
    # Run 52739255573: lane 9 1979.23s; this whole suite ~571s; lane 3 1011.05s.
    "tests/test_issue3509_left_mixed_strip_project.py": 3,
    # Same run: whole suite ~95s; lane 2 918.67s.
    "tests/test_issue3509_change_direction_main.py": 2,
    # Same run: lane 8 timed out at 2100s, 99%; this whole Main suite ~808s; lane 2 836.48s.
    # Run 53168433877: measured whole-file 513.4s; rebalance lane 2 to 8.
    "tests/test_issue3509_left_mixed_strip_main.py": 8,
    # Same run: lane 6 timed out; whole suite 601.90s, lane 10 799.71s.
    "tests/test_issue3509_left_shared_opening_strip_project.py": 10,
    # Run 52641956877: lane 6 timeout, module 318.77s; balance lane 5 after its 252.31s module moves to 17.
    # Run 52932852178: lane 5 exit124 at 99%; complete six-node suite ~685.93s.
    # Lane 1 1137.51s / prior 1580.76s; move its measured rear_left_main to lane 8 below.
    # Run 53101906568: lanes 1 and 14 timed out at 2100s, without
    # failed cases. Whole suites measured ~645s (6 nodes) and ~523s
    # (7 nodes); receiving lanes 9/3 passed in 908.83s/1000.73s.
    # Move complete suites only; leave all canonical selectors/gates intact.
    "tests/test_issue3509_left_shared_opening_strip_main.py": 9,
    "tests/test_issue3508_left_fixed_pair_check.py": 3,
    # Run 52830717541: whole suite 519.20s; lane 15 773.80s (1152.22s on 52821778387).
    # Run 53158014621: lane 15 timeout, whole file 656.0s; lane 14 passed 19.02m.
    "tests/test_issue3508_left_cover_seal_pairs_check.py": 14,
    "tests/test_issue3508_left_cover_seal_main.py": 3,
    "tests/test_issue3508_left_cover_auto_seal_main.py": 11,
    "tests/test_issue3508_right_cover_seal_pairs.py": 17,
    # Run 53168433877: measured whole-file 70.1s; rebalance lane 9 to 5.
    "tests/test_issue3508_opposed_right_seal_check.py": 5,
    "tests/test_issue3508_opposed_right_seal_saved_check.py": 11,
    "tests/test_issue3508_opposed_right_seal_main.py": 6,
    # Run 52818190962: lane 13 exit 124 at 2100s, 99%; whole suite 145.73s; lane 15 997.26s.
    "tests/test_issue3508_opposed_right_seal_composed.py": 15,
    "tests/test_issue3508_opposed_right_seal_composed_main.py": 15,
    "tests/test_issue3508_right_cover_seal_main.py": 0,
    "tests/test_issue3508_rear_cover_seal_project.py": 5,
    # Run 53168433877: measured whole-file 779.0s; rebalance lane 16 to 2.
    "tests/test_issue3508_rear_cover_seal_main.py": 2,
    # Run 52821778387: lane 3 1869.31s, whole suite 338.41s; lane 2 already 1605.92s.
    # Lane 5 max 1408.80s across both runs +338.41s; lane 11 already receives 422.78s.
    "tests/test_issue3508_left_fixed_pair_main.py": 5,
    # Run 53059999891: lane 17 timeout; this suite took 310.82s.
    # Lane 7 passed in 1045.18s after the prior whole-file move.
    # Run 53158014621: lane 7 timeout, whole file 500.1s; lane 17 passed 22.62m.
    "tests/test_issue3508_left_fixed_pair_formal_main.py": 17,
    "tests/test_issue3508_fw_opening_defaults.py": 11,
    "tests/test_issue3508_fixed_screw_thresholds.py": 6,
    # Successful run 52653612600 measured complete suite 186.07s; lane 1 1342.26s, lane 14 915.47s.
    "tests/test_issue3508_left_fixed_pair_drift_main.py": 14,
    "tests/test_issue3508_folded_cover_edge_check.py": 2,
    "tests/test_issue3508_folded_cover_project.py": 2,
    "tests/test_issue3508_folded_cover_check_main.py": 3,
    "tests/test_issue3508_folded_cover_transaction_main.py": 9,
    # Run 53168433877: measured whole-file 107.8s; rebalance lane 9 to 7.
    "tests/test_issue3508_folded_preview_drift_main.py": 7,
    "tests/test_issue3414_custom_project_open_native.py": 4,
    "tests/test_issue3414_custom_source_owner.py": 6,
    "tests/test_issue3414_custom_source_owner_transaction.py": 8,
    "tests/test_issue3414_custom_formal_stock_witness.py": 4,
    "tests/test_issue3414_custom_target_main.py": 1,
    "tests/test_issue3414_door_to_custom_target.py": 2,
    "tests/test_issue3414_r4_c_project_switch_probe.py": 12,
    "tests/test_issue3414_receiving_horizontal_divider_owner.py": 3,
    "tests/test_issue3414_saved_c_copy_source.py": 17,
    "tests/test_issue3414_saved_c_copy_target.py": 7,
    "tests/test_issue3414_added_head_saved_marking.py": 7,
    "tests/test_issue3414_saved_c_divider_marking.py": 9,
    "tests/test_issue3414_saved_c_divider_source.py": 11,
    "tests/test_issue3414_ordinary_endcap_copy_candidate.py": 14,
    "tests/test_issue3414_nfb_endcap_dependencies.py": 14,
    # Same run: full suite ~76s; together with change-direction ~171s to lane 2.
    "tests/test_issue3414_receiving_bay_export_identity.py": 2,
    "tests/test_endcap_insert_world_height_native.py": 12,
    "tests/test_issue3508_front_rear_live_combined.py": 2,
    "tests/test_issue3508_front_seal_option_main.py": 2,
    # #3508: left flat-cover Main/Engine acceptance and malformed-joint guards.
    "tests/test_issue3508_left_flat_cover_main.py": 14,
    # Successful run 52653612600 measured complete suite 105.87s; lane 17 1294.70s, projected lane 10 1034.80s.
    "tests/test_issue3508_right_cover_projection.py": 10,
    "tests/test_issue3508_opposed_side_covers.py": 10,
    "tests/test_issue3508_opposed_side_covers_openings.py": 1,
    # Run 52980616392: lane 7 timed out at 99% (2100s); complete
    # opposed-side Main suite ~766.6s, lane 17 1019.00s (prior 928.32s).
    # Move the entire file; all original canonical selectors remain.
    "tests/test_issue3508_opposed_side_covers_main.py": 17,
    "tests/test_issue3508_rear_left_project.py": 2,
    # Run 53059999891: lane 17 timeout; this suite took 109.00s.
    # Lane 4 passed in 1006.45s (prior 1198.36s).
    "tests/test_issue3508_rear_left_export.py": 4,
    # Run 52859566892: lane 4 hit 2100s at 99%; complete suite 267.34s, lane 1 898.78s.
    # Run 52932852178: complete suite 193.84s (269.65s on 52917604003);
    # lane 8 1491.19s / prior 1080.16s. Free lane 1 for the whole shared-opening suite.
    "tests/test_issue3508_rear_left_main.py": 8,
    "tests/test_issue3508_right_flat_cover_main.py": 1,
    "tests/test_issue3508_rear_marking_corner.py": 4,
    "tests/test_issue3508_rear_opening.py": 6,
    "tests/test_issue3508_rear_opening_gui.py": 14,
    "tests/test_issue3508_wire_pull_front_face_selection.py": 10,
    "tests/test_issue3508_common_resolved_source.py": 1,
    # Run 52818190962: lane 13 exit 124 at 2100s, 99%; whole suite 422.67s; lane 11 844.76s.
    # Run 53158014621: lane 11 timeout, whole file 556.5s; lane 5 passed 20.18m.
    "tests/test_issue3508_manual_hole_editor_source.py": 5,
    "tests/test_issue3508_primary_fixed_group_batch.py": 4,
    # Run 53120258894: lane 9 exit 124 at 96%, complete workspace suite
    # 251.85s; lane 13 passed in 1067.90s. Keep the whole suite intact.
    # Run 53168433877: measured whole-file 250.4s; rebalance lane 13 to 12.
    "tests/test_issue3508_primary_source_workspace.py": 12,
    "tests/test_issue3508_wire_pull_physical_face_selection_engine_api.py": 11,
    # Run 52873026050: lane 10 timed out at 99%; whole suite ~325s, lane 6 920.44s.
    # Run 53168433877: measured whole-file 473.8s; rebalance lane 6 to 2.
    "tests/test_issue3508_rear_fixed_pairs_project_persistence.py": 2,
    "tests/test_issue3508_remove_confirmed_rear_cover_main.py": 11,
    "tests/test_issue3511_primary_wire_pull_main_export.py": 11,
    # Same run: lane 12 timed out; whole suite 622.96s, lane 13 988.84s.
    "tests/test_issue3508_primary_part_dimensions_and_angles.py": 13,
    "tests/test_issue3508_head_corner_parameter_main.py": 2,
    "tests/test_issue3508_tail_corner_check_engine_api.py": 3,
    "tests/test_issue3508_tail_corner_parameter_main.py": 7,
    # Run 52939578555: lane 2 used 2024.76s; this whole 13-node file took ~281s.
    # Lane 15 used 1000.74s, preserving measured headroom without splitting.
    "tests/test_issue3508_wire_pull_part_fold_inputs.py": 15,
    "tests/test_issue3508_right_side_opening_main.py": 8,
    "tests/test_issue3414_upper_panel_owner.py": 2,
    "tests/test_issue3414_upper_panel_marking.py": 4,
    "tests/test_issue3414_upper_panel_copy_source.py": 10,
    "tests/test_issue3414_top_frame_owner.py": 8,
    "tests/test_issue3414_top_frame_marking.py": 6,
    # #2517: modified legacy corner regression and native OVERLAY comparison.
    "tests/test_corner_ui_integration.py": 4,
    "tests/test_overlay_fw_width_invariant.py": 8,
    "tests/test_issue3508_head_opening_main.py": 17,
    "tests/test_issue3508_tail_opening_main.py": 17,
    "tests/test_issue3508_rear_flat_cover_main.py": 1,
    # Successful run 52653612600 measured complete suite 257.61s; lane 0 1396.34s, lane 4 815.79s.
    # Run 53158014621: lane 4 passed at 35.07m, whole file 385.0s; lane 13 passed 23.45m.
    # Run 53168433877: measured whole-file 385.0s; rebalance lane 13 to 1.
    "tests/test_issue3508_rear_fixed_pairs_main_gui.py": 1,
    "tests/test_issue3508_rear_fixed_pairs_confirm_main.py": 3,
    "tests/test_issue3508_rear_fixed_pairs_left_after_main.py": 15,
    "tests/test_issue3414_upper_side_frame_owner.py": 9,
    "tests/test_issue3414_upper_side_frame_marking.py": 11,
    "tests/test_issue3414_upper_side_frame_copy_source.py": 10,
    # Same failed shard: selected side frame suite took 107.88s.
    "tests/test_issue3414_selected_side_frame_marking.py": 4,
    "tests/test_issue3414_selected_c_marking_main.py": 7,
    # Same failed shard: six detached cut nodes took 111.23s.
    # Three whole-file moves add about 328s to lane 4.
    "tests/test_issue3508_head_tail_fastener_detached_cut.py": 4,
    # two formal Engine nodes (127.56+96.48s) -> lane 7; measured lane 7
    # pytest baselines were 666.61s and 457.29s, both below the 1200s limit.
    "tests/test_issue3508_head_fastener_v18_engine.py": 7,
    # #3653: lane 6 reached 1500s twice. Lane 15 observed max 1010s; node ~247–267s in hosted CI.
    # Same run: complete v18 suite 265.41s; lane 8 passed in 982.40s.
    "tests/test_issue3508_head_fastener_v18_main.py": 8,
    # #3508 tail v18: #3603 measured lanes 10=561s and 11=501s.
    "tests/test_issue3508_tail_fastener_v18_engine.py": 1,
    "tests/test_issue3508_tail_fastener_v18_main.py": 15,
    # #3509 three-cover: run 48125903186 job wall times were 515s,
    # 522s and 593s for lanes 16, 3 and 2. Main measured 84s locally;
    # the source replay and physical selection files measured about 19s together.
    # #3662 run 50509541667: existing Main exhausted lane 16 twice; retain the whole file.
    # Run 52954115703: complete suite ~116s; move with three-cover CHECK (~102s) to lane 12.
    "tests/test_issue3509_three_cover_main_transaction.py": 12,
    "tests/test_issue3509_three_cover_pick.py": 3,
    "tests/test_issue3509_three_cover_persistence.py": 2,
    "tests/test_issue3509_three_cover_reattach.py": 10,
    # #3508 detached two-band CHECK only; no saved schema or GUI wiring.
    "tests/test_issue3508_dual_fastener_detached.py": 3,
    # #3508 v23 saved CHECK and read-only Main reopen, no authoring.
    "tests/test_issue3508_dual_fastener_project.py": 17,
    "tests/test_issue3508_dual_fastener_composed.py": 14,
    "tests/test_issue3508_dual_fastener_composed_main_native.py": 11,
    # Run 53168433877: measured whole-file 223.2s; rebalance lane 2 to 5.
    "tests/test_issue3508_dual_fastener_main_routing.py": 5,
    # Run 53168433877: measured whole-file 180.7s; rebalance lane 10 to 4.
    "tests/test_issue3508_dual_fastener_main_native.py": 4,
    # #3508/#3509: narrow endcap overlay selection regressions.
    "tests/test_issue3508_dual_fastener_face_reopen_native.py": 12,
    "tests/test_issue3508_endcap_selection_joint_contact.py": 10,
    "tests/test_issue3508_v23_selectable_face_contract.py": 4,
    # #3509 v21/v22: keep the two native Tk paths on separate lanes.
    "tests/test_issue3509_three_cover_fixed_pair_native.py": 11,
    "tests/test_issue3509_three_cover_saved_main_native.py": 3,
    "tests/test_issue3509_three_cover_fixed_pair_project.py": 14,
    # Run 53168433877: measured whole-file 283.2s; rebalance lane 9 to 11.
    "tests/test_issue3509_three_cover_formal_composed.py": 11,
    "tests/test_issue3509_three_cover_selective_preview.py": 7,
    # Run 53168433877: measured whole-file 134.9s; rebalance lane 9 to 12.
    "tests/test_issue3509_three_cover_selective_main.py": 12,
    "tests/test_issue3509_three_cover_main_reopen_routing.py": 7,
    "tests/test_issue3509_three_cover_fixed_pair_controls.py": 6,
    "tests/test_issue3509_three_cover_formal_controls.py": 8,
    # #3509 four-cover source: run 48903476982 measured lanes 7/17/15/16/10
    # at 590/514/556/673/708 seconds. Separate the native Main paths;
    # local saved-source Main was 372s, input Main 115s before switch coverage.
    # Run 53158014621: lane 12 timeout, whole file 666.3s; lane 9 passed 21.88m.
    "tests/test_issue3509_mixed_saved_v26_main.py": 9,
    # #3654: run 50494499465 timed out in lane 1; lane 5 took 806.54s.
    "tests/test_issue3509_mixed_body_pairs_main.py": 17,
    "tests/test_issue3509_mixed_composed.py": 6,
    "tests/test_issue3509_mixed_formal_source.py": 9,
    "tests/test_issue3509_mixed_mesh_witness.py": 10,
    # #3509 L primary: run 49037541875 measured 603.19/614.18/736.60 s
    # on lanes 13/15/9. Keep Main, saved replay and detached checks separate.
    "tests/test_issue3509_l_primary_main.py": 2,
    "tests/test_issue3509_l_primary_project.py": 6,
    "tests/test_issue3509_l_primary.py": 9,
    # #3509 L formal: run 49057565144 timed out on lane 15; lane 1 took 609s.
    "tests/test_issue3509_l_formal_main.py": 0,
    # Ready run 52688702089: lane 4 1924.73s, this module 361.85s; lane 12 736.63s.
    "tests/test_issue3509_l_formal_candidate.py": 12,
    # #3508 folded-cover pair CHECK: keep saved-source and live Main on separate lanes.
    "tests/test_issue3508_folded_pair_check_project.py": 12,
    # Ready run 52688702089: lane 9 timed out at 99% (2100s);
    # both Main tests passed in ~445.55s, lane 0 took 882s. Keep Engine replay in 12.
    "tests/test_issue3508_folded_pair_check_main.py": 0,
    # #3509 flat primary: keep the real Main flow separate from Engine replay.
    # Ready run 52917604003 lane 15 hit 2100s at 99%; prior run
    # 52910782837 measured 2056.28s, this complete module 429.87s.
    # Lane 7 measured 1166.44s; keep withdrawal in 8 and Engine replay in 12.
    "tests/test_issue3509_flat_formal_main.py": 7,
    # Keep withdrawal independent of formal Main (7) and Engine replay (12).
    # Run 51968332713 lane 14 timed out at 99% in this last test. Prior
    # completed runs 51961727559 / 51901745012 measured 355.81 / 429.91s
    # for this test; lane 8 took 1027.20 / 982.89 / 827.72s in these
    # three runs (latest first). Move the complete module, not its cases.
    # Run 52939578555: lane 8 timed out at 99% in this final whole suite.
    # Prior complete 359.15s, latest unfinished >=414s; lane 5 used 951.24s.
    "tests/test_issue3509_flat_withdraw_main.py": 5,
    "tests/test_issue3509_flat_primary.py": 12,
    "tests/test_issue3317_tail_native_whd_gui_reload.py": 14,
    "tests/test_issue3317_main_open_presence_sync.py": 7,
    # #3509 seam edit: successful run 49324164515 lanes 11/3 took
    # 844/909 seconds; local Main/Engine cases took 97/38 seconds.
    # #3670: v33 common resolver adds an actual comparison to lane 12.
    # Mixed seam Main measured 61.60/88.44s on runs 50748809362/50951673466; lane 15 has room in the exact-PR planning model.
    "tests/test_issue3509_mixed_seam_edit_main.py": 15,
    "tests/test_issue3509_mixed_seam_edit_engine.py": 3,
    "tests/test_issue3414_primary_copy_real_tk.py": 1,
    # #3317 integral box-body return folds: short Engine-only case.
    "tests/test_issue3317_integral_source_side.py": 1,
    # Saved sharp-V 2D preview and finite BEND regression; no native Tk.
    "tests/test_issue3317_tail_gui_lower_v.py": 1,
    # Saved V15 review/true Main and actual finite BEND negative coverage;
    # run 51943746358 lanes 9/2 completed in 706/807 seconds.
    "tests/test_issue3317_saved_tail_review_independent.py": 9,
    "tests/test_issue3317_tail_operator_first_bends.py": 2,
}
_ACCEPTANCE_OWNERS = _ISSUE2517_ACCEPTANCE_OWNERS | _ADDITIONAL_ACCEPTANCE_OWNERS
PYTEST_PATHS += _ISSUE2517_ACCEPTANCE_PATHS + tuple(_ADDITIONAL_ACCEPTANCE_OWNERS)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _tracked_invariants() -> dict[str, str]:
    paths = [ROOT / "config.ini"]
    baseline = ROOT / "基準檔"
    if baseline.exists():
        paths.extend(sorted(p for p in baseline.rglob("*.dxf") if p.is_file()))
    return {p.relative_to(ROOT).as_posix(): _sha256(p) for p in paths if p.exists()}


def _source_authority_scan() -> None:
    # Hard gate also guards canonical selector removal: every product PR run
    # MUST exercise the inverse dimensional contract and 3D-input precedence.
    required = (
        "tests/test_outside_bend_bidirectional_hard_gate.py",
        "tests/test_final_scene_input_to_assembly_direction.py::test_physical_3d_input_preview_never_reads_back_from_assembly",
        "tests/test_final_scene_input_to_assembly_direction.py::test_manufacturing_adapter_reads_active_3d_input_not_assembly_result",
    )
    missing = sorted(set(required).difference(PYTEST_PATHS))
    if missing:
        raise RuntimeError(f"OUTSIDE_BEND_BIDIRECTIONAL_HARD_GATE_MISSING: {missing}")

    text = (ROOT / "ae_engine/assembly_collision.py").read_text(encoding="utf-8")
    stale = (
        "PHYSICAL_COLLISION_PLUS_TARGET_T_OVER_2",
        '"target_half_thickness"',
        '"solid_depth"',
        "PHYSICAL_PRIMARY_BOUNDARY_PLUS_SOURCE_COLLISION_SPAN",
    )
    found = [token for token in stale if token in text]
    if found:
        raise RuntimeError(f"stale divider authority remains: {found}")
    if "from tests" in text or "import tests" in text:
        raise RuntimeError("production assembly_collision.py imports tests")


def _run_bridge_guard() -> None:
    # This guard compares against an immutable historical Git baseline using
    # ``git show``.  A non-Git external-storage root may intentionally have no .git
    # metadata, so root verification runs the same behavioral regression test
    # but defers this Git-history-only proof to clean PR CI.
    if not (ROOT / ".git").exists():
        print("PHASE6_BRIDGE_HISTORY_GUARD=DEFERRED_TO_PR_CI_NO_GIT_METADATA")
        return
    with tempfile.TemporaryDirectory(prefix="whd-product-ci-") as tmp:
        out = Path(tmp) / "phase6-bridge-anti-regrowth.json"
        proc = subprocess.run(
            [
                sys.executable,
                "tools/phase6_bridge_anti_regrowth_guard.py",
                "--root", ".",
                "--baseline", "docs/architecture/phase6_bridge_anti_regrowth_baseline.json",
                "--c0-record", "docs/superpowers/checkpoints/issue532-c0-final-classification.json",
                "--json-out", str(out),
            ],
            cwd=ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if proc.stdout:
            print(proc.stdout, end="")
        if proc.returncode != 0 or "PHASE6_BRIDGE_ANTI_REGROWTH_GREEN" not in proc.stdout:
            raise RuntimeError("phase6 bridge anti-regrowth guard failed")



# Deterministic, whole-file three-shard balancing backed by CI observations:
# - #1817 run 39015604209 introduced the three original heavy-suite pins.
# - 2026-10-29 successful exact-head run 40872352796 recorded pytest
#   462.38s / 338.37s / 478.23s for shards 0 / 1 / 2.
# - Shift the complete quantity BOM suite from 0 -> 1 (six ~13-15s
#   Receiving parameterized cases) and the complete inner-door suite from
#   2 -> 0 (a 37.65s real-DXF case plus related acceptance cases).
# This is scheduling ONLY: selectors, test semantics, test collection and
# three-runner budget stay unchanged. Every required JUnit case is still
# verified by the unchanged Canonical Product Regression final gate.
# Other shard counts preserve the original deterministic interleave.
_THREE_SHARD_SUITES = {
    "tests/test_issue517_receiving_live_switch_ui_export_marking.py": 2,
    "tests/test_issue1463_receiving_modes.py": 1,
    "tests/test_issue1469_v15_acceptance.py": 0,
    "tests/test_issue1466_quantity_bom.py": 1,
    "tests/test_phase6_t15_inner_door_panels.py": 0,
}


# Whole-file slow-suite isolation in the ten-runner experiment.
# Exact, measured examples (2026-10-29, run 40872352796):
#   issue517 GUI live switching: repeated 7-17s native Tk/DXF cases;
#   issue1469 v15 acceptance: 28.43s + 20.90s cases;
#   issue1463 receiving modes: 36.74s + 26.59s cases;
#   issue1466 quantity BOM: six 13-15s receiving variants;
#   t15 inner-door panels: 37.65s actual Save->Reload/DXF case.
# Do NOT put two of these suites into the same shard. Remaining selectors
# are assigned only to shards 5..9 in their canonical relative order.
# No selectors/expectations are altered; every shard retains its own Xvfb.
_TEN_SHARD_DEDICATED_SUITES = (
    "tests/test_issue517_receiving_live_switch_ui_export_marking.py",
    "tests/test_issue1469_v15_acceptance.py",
    "tests/test_issue1463_receiving_modes.py",
    "tests/test_issue1466_quantity_bom.py",
    "tests/test_phase6_t15_inner_door_panels.py",
)


# Additional complete suites identified from exact successful run
# 40897114178, by slow call/aggregate duration (not test count). Keep the
# accepted ten-shard distribution unchanged for a comparable fallback.
#   issue1112: multiple Tk source/edit/Save paths (12s, 10s, 8s, 7s...);
#   issue1503 real tier: 37.61s physical parts/side markings acceptance;
#   issue63: 13.50s + 11.18s + 10.99s native fold/save regressions;
#   issue1465 quantity UI: 21.89s + 5.27s GUI cases;
#   issue1500 main Save: 22.78s real native GUI Save/Reload.
# Each of the ten expensive whole-file suites owns exactly one isolated
# runner; remaining selectors are evenly interleaved across runners 10..19.
_TWENTY_SHARD_DEDICATED_SUITES = _TEN_SHARD_DEDICATED_SUITES + (
    "tests/test_issue1112_receiving_set_bay_editor.py",
    "tests/test_issue1503_single_gui_real_tier_2d3d.py",
    "tests/test_issue63_regression_red.py",
    "tests/test_issue1465_quantity_ui.py",
    "tests/test_issue1500_receiving_candidate_main_save.py",
)


# Source: 304 exact files / 339 canonical selectors measured independently
# by GitHub Actions run 40903796624; follow-up exact-head run 40909061327
# revealed a 181s GUI shard and 12-21s quick lanes. The committed manifest,
# NOT runner-local timing or Python hash(), owns deterministic assignments.
# The GUI suite is split by observed non-parametrized cases; the measured
# six heavy Receiving BOM parameters are distributed to short lanes, while
# the original 339 canonical selectors remain unchanged for other counts.
# Every exact pytest case must still reconcile at final full acceptance.
_EIGHTEEN_SHARD_MANIFEST = ROOT / "tools/product_ci_file_duration_manifest_20261029.json"


def _duration_profiled_paths(index: int) -> tuple[str, ...]:
    manifest = json.loads(_EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    selectors_by_file = {}
    for selector in PYTEST_PATHS:
        selectors_by_file.setdefault(selector.split("::", 1)[0], []).append(selector)
    canonical_files = set(selectors_by_file)
    measured_files = canonical_files - set(_ACCEPTANCE_OWNERS)
    if (len(_ISSUE2517_ACCEPTANCE_PATHS) != len(set(_ISSUE2517_ACCEPTANCE_PATHS))
            or len(_ISSUE2517_ACCEPTANCE_OWNERS) != len(_ISSUE2517_ACCEPTANCE_PATHS)
            or any(not (ROOT / path).is_file() for path in _ISSUE2517_ACCEPTANCE_PATHS)):
        raise ValueError("issue2517 acceptance selectors missing or duplicated")
    if (len(_ACCEPTANCE_OWNERS) != len(_ISSUE2517_ACCEPTANCE_OWNERS)
            + len(_ADDITIONAL_ACCEPTANCE_OWNERS)
            or any(not (ROOT / path).is_file() or type(owner) is not int
                   or not 0 <= owner < 18
                   for path, owner in _ADDITIONAL_ACCEPTANCE_OWNERS.items())):
        raise ValueError("additional acceptance selectors or lanes invalid")
    owners = manifest.get("file_owners", {})
    durations = manifest.get("file_seconds", {})
    split_file = manifest.get("split_file")
    case_owners = manifest.get("split_case_owners")
    case_seconds = manifest.get("split_case_seconds")
    bom_file = manifest.get("bom_split_file")
    bom_func = manifest.get("bom_split_function")
    bom_owners = manifest.get("bom_split_case_owners")
    bom_seconds = manifest.get("bom_split_case_seconds")
    t15_file = manifest.get("t15_split_file")
    t15_critical = manifest.get("t15_critical_function")
    t15_functions = manifest.get("t15_source_functions")
    if (manifest.get("schema") != "WHD_PRODUCT_CI_FILE_DURATION_ASSIGNMENT_V2"
            or manifest.get("canonical_selector_count") != (
                len(PYTEST_PATHS) - len(_ACCEPTANCE_OWNERS))
            or manifest.get("canonical_file_count") != len(measured_files)
            or len(PYTEST_PATHS) != len(set(PYTEST_PATHS))
            or set(owners) != measured_files
            or set(durations) != measured_files
            or manifest.get("slow_shard_indices") != list(range(14))
            or manifest.get("short_shard_indices") != list(range(14, 18))
            or manifest.get("threshold_short_seconds") != 4
            or split_file != "tests/test_issue517_receiving_live_switch_ui_export_marking.py"
            or PYTEST_PATHS.count(split_file) != 1
            or owners.get(split_file) != 0
            or manifest.get("split_case_count") != 20
            or bom_file != "tests/test_issue1466_quantity_bom.py"
            or bom_func != "test_real_quantity_bom_30_plus_20_custom_100_and_read_only"
            or manifest.get("bom_split_source_run_id") != 41195715050
            or PYTEST_PATHS.count(bom_file) != 1
            or owners.get(bom_file) != 1
            or t15_file != "tests/test_phase6_t15_inner_door_panels.py"
            or t15_critical != "test_derived_sheet_holes_confirm_cancel_reload_and_real_dxf"
            or PYTEST_PATHS.count(t15_file) != 1
            or owners.get(t15_file) != 6
            or manifest.get("t15_split_source_run_id") != 41197885699
            or manifest.get("t15_critical_owner") != 1
            or manifest.get("t15_remainder_owner") != 6):
        raise ValueError("18-shard duration manifest incomplete or stale")
    for filename in measured_files:
        seconds, owner = durations[filename], owners[filename]
        if (isinstance(seconds, bool) or not isinstance(seconds, (int, float))
                or seconds <= 0 or isinstance(owner, bool)
                or not isinstance(owner, int) or owner < 0 or owner >= 18
                or (owner >= 14) != (seconds <= 4)):
            raise ValueError("18-shard duration/quick-lane authority invalid")
    if set(owners.values()) != set(range(18)):
        raise ValueError("18-shard manifest has an empty lane")

    # The only allowed split is the observed 20-case GUI file. Validate actual
    # source declarations to fail closed if a test is added, renamed, decorated
    # (e.g. parametrized), or moved into a class without a reviewed schedule.
    module = ast.parse((ROOT / split_file).read_text(encoding="utf-8"))
    functions = [node for node in module.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and node.name.startswith("test_")]
    if (not isinstance(case_owners, dict)
            or not isinstance(case_seconds, dict)
            or len(functions) != 20
            or len({node.name for node in functions}) != 20
            or any(node.decorator_list for node in functions)
            or any(isinstance(node, ast.ClassDef) and node.name.startswith("Test")
                   for node in module.body)
            or set(case_owners) != {node.name for node in functions}
            or set(case_seconds) != set(case_owners)
            or set(case_owners.values()) != {0, 14, 15, 16, 17}):
        raise ValueError("18-shard observed GUI cases missing or changed")
    for case_name, owner in case_owners.items():
        seconds = case_seconds[case_name]
        if (isinstance(owner, bool) or not isinstance(owner, int)
                or owner not in (0, 14, 15, 16, 17)
                or isinstance(seconds, bool)
                or not isinstance(seconds, (int, float)) or seconds <= 0):
            raise ValueError("18-shard observed GUI case timing/owner invalid")

    # Every Receiving BOM parameter executes exactly once, never a subset of
    # its own test body. Guard the actual source decorator to catch added,
    # removed, or renamed parametrizations before any shard runs.
    expected_bom_cases = {
        "金庫型-FULL-1",
        *(f"受電箱-{mode}-{layers}"
          for mode in ("FULL", "HALF", "BACK_OPENING") for layers in (1, 2)),
    }
    expected_bom_functions = {
        "test_physical_sheets_multiply_without_name_or_topology_grouping",
        "test_invalid_multiplicity_fails_before_any_demand",
        "test_duplicate_physical_or_version_identity_fails_closed",
        bom_func,
        "test_formal_family_parts_feed_same_physical_demand_boundary",
    }
    bom_module = ast.parse((ROOT / bom_file).read_text(encoding="utf-8"))
    bom_functions = {
        node.name: node for node in bom_module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }
    expected_decorator = (
        "pytest.mark.parametrize('family,back_mode,layers', "
        "[('金庫型', 'FULL', 1)] + [('受電箱', mode, layers) for mode in "
        "('FULL', 'HALF', 'BACK_OPENING') for layers in (1, 2)])"
    )
    if (not isinstance(bom_owners, dict)
            or not isinstance(bom_seconds, dict)
            or set(bom_owners) != expected_bom_cases
            or set(bom_seconds) != expected_bom_cases
            or set(bom_functions) != expected_bom_functions
            or any(isinstance(n, ast.ClassDef) and n.name.startswith("Test")
                   for n in bom_module.body)
            or len(bom_functions[bom_func].decorator_list) != 1
            or ast.unparse(bom_functions[bom_func].decorator_list[0]) != expected_decorator):
        raise ValueError("18-shard observed BOM parameter source changed")
    for key, owner in bom_owners.items():
        seconds = bom_seconds[key]
        if (isinstance(owner, bool) or not isinstance(owner, int)
                or owner not in (1, 14, 15, 16, 17)
                or isinstance(seconds, bool)
                or not isinstance(seconds, (int, float)) or seconds <= 0):
            raise ValueError("18-shard observed BOM timing/owner invalid")
    if (bom_owners["金庫型-FULL-1"] != 1
            or sorted(bom_owners.values()) != [1, 14, 14, 15, 16, 16, 17]):
        raise ValueError("18-shard BOM case allocation changed")

    # T15 has 22 real top-level test functions. Isolate the measured 36s
    # Save->Reload/DXF case on freed shard 1 while keeping all other tests
    # (including any parameterized variants) on shard 6.
    t15_module = ast.parse((ROOT / t15_file).read_text(encoding="utf-8"))
    t15_actual = {
        node.name: node for node in t15_module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }
    if (not isinstance(t15_functions, list)
            or len(t15_functions) != 22
            or len(set(t15_functions)) != 22
            or t15_functions != sorted(t15_functions)
            or set(t15_actual) != set(t15_functions)
            or t15_critical not in t15_actual
            or [ast.unparse(d) for d in t15_actual[t15_critical].decorator_list]
               != ["pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='requires Tk display')"]
            or any(isinstance(n, ast.ClassDef) and n.name.startswith("Test")
                   for n in t15_module.body)):
        raise ValueError("18-shard observed T15 test source changed")

    assigned = []
    for selector in PYTEST_PATHS:
        if selector == split_file:
            assigned.extend(f"{split_file}::{case_name}"
                            for case_name in case_owners
                            if case_owners[case_name] == index)
        elif selector == bom_file:
            # For other unparametrized functions, selecting the function
            # includes its complete parameter set and preserves every case.
            if index == 1:
                assigned.extend(f"{bom_file}::{name}" for name in
                                sorted(expected_bom_functions - {bom_func}))
            for key, owner in bom_owners.items():
                if owner == index:
                    family, mode, layers = key.rsplit("-", 2)
                    # pytest's default unicode-escaped parameter IDs.
                    escaped_family = family.encode("unicode_escape").decode("ascii")
                    assigned.append(
                        f"{bom_file}::{bom_func}[{escaped_family}-{mode}-{layers}]"
                    )
        elif selector == t15_file:
            if index in (1, 6):
                assigned.extend(f"{t15_file}::{name}" for name in t15_functions
                                if (name == t15_critical) == (index == 1))
        elif selector in _ACCEPTANCE_OWNERS:
            if _ACCEPTANCE_OWNERS[selector] == index:
                assigned.append(selector)
        elif owners[selector.split("::", 1)[0]] == index:
            assigned.append(selector)
    if not assigned:
        raise ValueError("18-shard observed scheduling has empty lane")
    return tuple(assigned)

# Product run 53179449745 exhausted 2100s in nine distinct lanes; three
# more completed above 32 minutes. Repeated moves inside 18 lanes merely
# moved the bottleneck. Keep the complete observed 18-lane selector authority
# (including its three reviewed splits) and give measured whole-file suites
# twelve additional runners. No selector or acceptance case is removed.
_THIRTY_SHARD_DEDICATED_SUITES = (
    (1, ("tests/test_issue3414_primary_copy_real_tk.py",)),  # 700.6s partial
    (2, ("tests/test_issue3508_rear_cover_seal_main.py",)),  # 927.7s
    (3, ("tests/test_issue3509_left_mixed_strip_project.py",
         "tests/test_issue3508_left_fixed_pair_check.py")),  # 544.9+497.5s
    (4, ("tests/test_issue3509_right_full_pairs_withdrawal_main.py",)),  # 1506.6s
    (5, ("tests/test_issue3508_rear_cover_seal_project.py",)),  # 785.8s
    # Product 53211972495: lane 7 completed at 2090.11s; transfer
    # three intact suites with measured calls totaling at least 348s.
    (7, ("tests/test_issue3509_wire_pull_saved_diagnostics_main.py",
         "tests/test_issue3508_folded_preview_drift_main.py",
         "tests/test_issue3509_right_strip_saved_source.py",
         "tests/test_issue3509_three_cover_selective_preview.py")),
    # Lane 8 timed out twice; the successful prior exact suite measured
    # 185.50s + 153.80s for just two cases of this complete head file.
    (8, ("tests/test_issue3509_left_mixed_strip_main.py",
         "tests/test_issue3508_head_fastener_v18_main.py")),
    (9, ("tests/test_issue3509_mixed_saved_v26_main.py",)),  # 849.8s
    (12, ("tests/test_issue3509_l_formal_candidate.py",)),  # 817.1s partial
    (14, ("tests/test_issue3508_left_cover_seal_pairs_check.py",)),  # 562.1s
    (15, ("tests/test_issue3508_opposed_right_seal_composed_main.py",)),  # 913.0s
    (17, ("tests/test_issue3508_opposed_side_covers_main.py",)),  # 699.5s
)

# Product 53265730510 and 53276423938: lane 11 reached the unchanged
# 2100s limit. This complete two-test file measured 492s and 524s;
# lane 25 completed in 517s and 560s. Reuse that measured spare capacity
# without touching the authoritative 18-lane map or splitting the file.
_THIRTY_SHARD_CAPACITY_TRANSFERS = (
    (11, 25, ("tests/test_issue3508_dual_fastener_composed_main_native.py",)),
    # Product 53265730510 and 53283192527: lane 0 reached 2100s.
    # The whole L-formal Main file measured 579s and 591s; lane 29
    # completed in 734s, 751s and 515s. Preserve both whole-file suites.
    (0, 29, ("tests/test_issue3509_l_formal_main.py",)),
)


def _expanded_duration_profiled_paths(index: int) -> tuple[str, ...]:
    suites = _THIRTY_SHARD_DEDICATED_SUITES
    relocated = {path: old for old, paths in suites for path in paths}
    if (len(suites) != 12 or len(relocated) != sum(len(paths) for _, paths in suites)
            or len({old for old, _ in suites}) != len(suites)
            or any(not paths or not 0 <= old < 18 for old, paths in suites)
            or any("::" in path or PYTEST_PATHS.count(path) != 1
                   or _ACCEPTANCE_OWNERS.get(path) != old
                   for path, old in relocated.items())):
        raise ValueError("30-shard whole-file capacity assignment invalid")
    transfers = _THIRTY_SHARD_CAPACITY_TRANSFERS
    extra = {path: (old, destination)
             for old, destination, paths in transfers for path in paths}
    if (len(extra) != sum(len(paths) for _, _, paths in transfers)
            or set(extra) & set(relocated)
            or any(not paths or not 0 <= old < 18 or not 18 <= destination < 30
                   for old, destination, paths in transfers)
            or any("::" in path or PYTEST_PATHS.count(path) != 1
                   or _ACCEPTANCE_OWNERS.get(path) != old
                   for path, (old, _) in extra.items())):
        raise ValueError("30-shard measured whole-file transfer invalid")
    if index < 18:
        original = _duration_profiled_paths(index)
        assigned = tuple(path for path in original if path not in relocated and path not in extra)
    else:
        old, moved = suites[index - 18]
        sources = ((old, moved),) + tuple((source, paths) for source, destination, paths in transfers
                                          if destination == index)
        selected = set()
        for source, paths in sources:
            original = _duration_profiled_paths(source)
            if any(original.count(path) != 1 for path in paths):
                raise ValueError("30-shard source selector ownership changed")
            selected.update(paths)
        assigned = tuple(path for path in PYTEST_PATHS if path in selected)
    if not assigned:
        raise ValueError("30-shard capacity assignment has empty lane")
    return assigned


def shard_paths(index: int, count: int) -> tuple[str, ...]:
    """Partition exact canonical selectors; isolate measured slow suites."""
    if count < 1 or count > len(PYTEST_PATHS) or not 0 <= index < count:
        raise ValueError(f"invalid regression shard {index}/{count}")
    if count == 18:
        return _duration_profiled_paths(index)
    if count == 30:
        return _expanded_duration_profiled_paths(index)
    if count in (10, 20):
        dedicated = (_TEN_SHARD_DEDICATED_SUITES if count == 10
                     else _TWENTY_SHARD_DEDICATED_SUITES)
        if len(set(dedicated)) != len(dedicated) or any(
            PYTEST_PATHS.count(path) != 1
            or any(item.startswith(path + "::") for item in PYTEST_PATHS)
            for path in dedicated
        ):
            raise ValueError(f"{count}-shard dedicated suite ownership is invalid")
        if index < len(dedicated):
            return (dedicated[index],)
        remaining = tuple(path for path in PYTEST_PATHS if path not in dedicated)
        return remaining[(index - len(dedicated))::(count - len(dedicated))]
    if count != 3:
        return PYTEST_PATHS[index::count]
    return tuple(
        path for position, path in enumerate(PYTEST_PATHS)
        if _THREE_SHARD_SUITES.get(path, position % count) == index
    )


def _pytest_command(junit_path=None, paths=None) -> list[str]:
    selected = tuple(PYTEST_PATHS if paths is None else paths)
    if not selected:
        raise ValueError("product regression shard cannot be empty")
    command = [sys.executable, "-m", "pytest", "-vv", "--disable-warnings",
               "--durations=15", *selected]
    if junit_path is not None:
        command.extend(("--junitxml", str(junit_path), "-o", "junit_logging=system-out"))
    # Each shard has its own isolated GitHub runner, filesystem and display.
    # A stale DISPLAY value alone does not prove Tk is usable.
    xvfb = shutil.which("xvfb-run")
    return [xvfb, "-a", *command] if xvfb else command


def _merge_shard_junit(paths: list[Path], count: int, output: Path) -> None:
    """Join all disjoint shard artifacts before FULL canonical CPR/AC verification."""
    if count < 2 or len(paths) != count:
        raise ValueError("all expected shard reports are mandatory")
    expected = {f"shard-{i}.xml" for i in range(count)}
    if {path.name for path in paths} != expected:
        raise ValueError("duplicate, missing or unexpected shard report")
    combined = ET.Element("testsuites")
    for path in sorted(paths, key=lambda p: int(p.stem.split("-")[-1])):
        root = ET.parse(path).getroot()
        cases = root.findall(".//testcase")
        if not cases:
            raise ValueError(f"empty shard JUnit: {path}")
        for case in cases:
            if any(case.find(status) is not None
                   for status in ("failure", "error", "skipped")):
                raise ValueError(f"non-green shard JUnit: {path}")
        suite = ET.SubElement(combined, "testsuite", {
            "name": path.stem,
            "tests": str(len(cases)),
        })
        for case in cases:
            suite.append(case)
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(combined).write(output, encoding="utf-8", xml_declaration=True)


def _verify_full_receipt(report: Path, collection_path: Path | None = None) -> None:
    try:
        from tools.whd_v15_acceptance_evidence import verify
    except ModuleNotFoundError:
        from whd_v15_acceptance_evidence import verify
    receipt = (verify(report) if collection_path is None
               else verify(report, collection_path=collection_path))
    print(f"WHD_V15_ACCEPTANCE_GREEN requirements={len(receipt['requirements'])} "
          f"passed_cases={receipt['passed_cases']}", flush=True)


def run(index: int = 0, count: int = 1, junit_out: Path | None = None) -> int:
    selected = shard_paths(index, count)
    before = _tracked_invariants()
    _source_authority_scan()
    _run_bridge_guard()
    with tempfile.TemporaryDirectory(prefix="whd-v15-acceptance-") as tmp:
        report = junit_out or (Path(tmp) / "product-regression.xml")
        report.parent.mkdir(parents=True, exist_ok=True)
        # Canonical GUI shards include real save/reopen and geometry replay.
        # Hosted runs 52665798558 (lane 6 twice) and 52669721820 (lanes 6,
        # 9, 17) reached the 25-minute limit without assertion failures;
        # lane 6 in the latter completed all 1167 tests at 1503.20 seconds.
        # Allow 35 minutes within the 45-minute shard job, retaining bounded
        # failure, all selectors, and mandatory complete canonical JUnit.
        # Both full duration-profiled schedules use the same approved budget.
        budget_seconds = 2100 if count in (18, 30) else 900
        try:
            rc = subprocess.call(_pytest_command(report, selected), cwd=ROOT,
                                 timeout=budget_seconds)
        except subprocess.TimeoutExpired:
            print(f"WHD_SHARD_TIMEOUT shard={index}/{count} limit={budget_seconds}s", flush=True)
            rc = 124
        if rc == 0:
            if count == 1:
                _verify_full_receipt(report)
            else:
                print(f"WHD_SHARD_GREEN shard={index}/{count} "
                      f"selectors={len(selected)}", flush=True)
    after = _tracked_invariants()
    if before != after:
        changed = sorted(set(before) | set(after))
        changed = [path for path in changed if before.get(path) != after.get(path)]
        raise RuntimeError(f"product regression mutated tracked invariants: {changed}")
    return rc


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--shard-count", type=int, default=1)
    parser.add_argument("--junit-out", type=Path)
    parser.add_argument("--merge-junit", action="append", type=Path, default=[])
    parser.add_argument("--collection-file", type=Path)
    args = parser.parse_args()
    if args.collection_file is not None and not args.merge_junit:
        parser.error("--collection-file requires --merge-junit")
    if args.merge_junit:
        if args.junit_out is None:
            parser.error("--merge-junit requires --junit-out")
        if args.shard_index != 0:
            parser.error("--merge-junit cannot select a shard")
        _merge_shard_junit(args.merge_junit, args.shard_count, args.junit_out)
        _verify_full_receipt(args.junit_out, args.collection_file)
        return 0
    return run(index=args.shard_index, count=args.shard_count,
               junit_out=args.junit_out)


if __name__ == "__main__":
    raise SystemExit(main())
