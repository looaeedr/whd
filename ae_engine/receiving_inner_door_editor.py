# -*- coding: utf-8 -*-
"""Engine-owned, headless Receiving inner-door Hole Editor context.

The large cell guide is only a measurement/display frame; the real physical
panel, feature surface, certified CUTTING and BEND stay separate.
"""
from __future__ import annotations
from dataclasses import dataclass

from .cabinet_types import policy as cabinet_family_policy
from .cabinet_types.receiving import DOOR_DEFAULTS, inner_door_panel_vertical_contract
from .inner_door_panels import is_inner_door_panel_part_key
from .sheetmetal_features import RectGuide, Vec2, feature_surface_from_structural_result
from .sheetmetal_part_adapters import (
    DoorFrameEdges, build_door_result, build_finished_reference_guide,
    derive_door_layout_cells,
)


@dataclass(frozen=True)
class InnerDoorHoleEditorContext:
    """Resolved physical sheet and read-only reference frames for a GUI client."""

    panel: object
    structural: object
    feature_surface: object
    local_reference_guide: RectGuide
    work_area_guide: RectGuide
    render: object
    frame_edges: DoorFrameEdges


def resolve_receiving_upper_inner_door_editor_part_key(snapshot) -> str:
    """Select unique actual upper-cell panel from canonical Receiving Family."""
    ids = tuple(
        p.stable_id
        for p in cabinet_family_policy.derive_inner_door_panels(snapshot)
        if str(p.cell_key).endswith(":0")
    )
    if len(ids) != 1:
        raise ValueError("原開孔編輯器必須對應一片明確的上層實體內門")
    return ids[0]


def resolve_inner_door_hole_editor_context(input_snapshot, part_key: str) -> InnerDoorHoleEditorContext:
    """Reuse Family/Topology/Certified Door authority; never compute in GUI."""
    if not is_inner_door_panel_part_key(part_key):
        raise ValueError("不是可開孔編輯的內門門板")
    snapshot = dict(input_snapshot or {})
    panel = next((
        row for row in cabinet_family_policy.derive_inner_door_panels(snapshot)
        if row.stable_id == part_key
    ), None)
    if panel is None:
        raise ValueError("目前專案沒有這片內門門板")
    cells = derive_door_layout_cells(tuple(snapshot.get("door_layout_columns") or ()))
    cell = next((
        item for item in cells
        if f"{item.column_index}:{item.row_index}" == panel.cell_key
    ), None)
    if cell is None:
        raise ValueError(f"內門 {panel.inner_door_id} 找不到所屬作業區 {panel.cell_key}")

    # Same physical Vault Door engine, with no OUTER Door feature inheritance.
    frame_edges = DoorFrameEdges(left=False, right=False, top=False, bottom=False)
    structural = build_door_result(
        w=panel.width, h=panel.height, t=panel.thickness,
        fw=25.0, gap_w=0.0, gap_h=0.0,
        fold_left=panel.fold_left, fold_right=panel.fold_right,
        fold_top=panel.fold_top, fold_bottom=panel.fold_bottom,
        frame_edges=frame_edges,
    )
    surface = feature_surface_from_structural_result("door", structural)
    local_guide = build_finished_reference_guide(
        "door", structural, finished_width=panel.width,
        finished_height=panel.height,
    )
    vertical = inner_door_panel_vertical_contract(
        cell_height=cell.start_height, thickness=panel.thickness,
        gap_h=snapshot.get("door_gap_h", DOOR_DEFAULTS["door_gap_h"]),
    )
    # The top-frame occupation offsets the CELL center from the panel center.
    # This guide is NEVER used for CUTTING or FeatureSurface containment.
    cx = float(structural.width) / 2.0
    cy = float(structural.height) / 2.0 - vertical["center_offset_y"]
    half_w, half_h = float(cell.start_width) / 2.0, float(cell.start_height) / 2.0
    work_guide = RectGuide(
        Vec2(cx - half_w, cy - half_h), Vec2(cx + half_w, cy + half_h),
        "receiving_inner_door_work_area",
    )
    from .manufacturing_scene_orchestration import build_inner_door_panel_render_data
    render = build_inner_door_panel_render_data(panel)
    return InnerDoorHoleEditorContext(
        panel=panel, structural=structural, feature_surface=surface,
        local_reference_guide=local_guide, work_area_guide=work_guide,
        render=render, frame_edges=frame_edges,
    )


def _saved_upper_panel_context(snapshot, part_key, *, expected_owner, explicit_owner=False):
    """Read the existing AB/DC authority from the explicitly saved occupant.

    This is a source proof only, not a marking receipt or an export route.
    A distinct occupant may have identical stock: the caller must supply the
    independently opened owner receipt. Only the saved Bay's ordinary hole
    features are eligible; NFB and ambiguous feature stores remain excluded.
    """
    from collections.abc import Mapping
    from . import manufacturing_api as api
    from .receiving_upper_inner_panel_owner import ReceivingUpperInnerPanelOwnerReceipt

    if not isinstance(expected_owner, ReceivingUpperInnerPanelOwnerReceipt):
        raise ValueError('RECEIVING_UPPER_PANEL_OWNER_RECEIPT_REQUIRED')
    set_index = bay_index = 0
    if explicit_owner:
        layout = api.normalize_receiving_layout(snapshot['receiving_layout'])
        addresses = [(si, bi) for si, group in enumerate(layout['sets'])
                     if group['stable_id'] == expected_owner.set_id
                     for bi, bay in enumerate(group['bays'])
                     if bay['stable_id'] == expected_owner.bay_id]
        if len(addresses) != 1:
            raise ValueError('RECEIVING_UPPER_PANEL_OWNER_STALE')
        set_index, bay_index = addresses[0]
    owner = api.open_receiving_upper_inner_panel_owner_receipt(
        snapshot, part_key, set_index=set_index, bay_index=bay_index, expected=expected_owner)
    layout = api.normalize_receiving_layout(snapshot['receiving_layout'])
    if not explicit_owner and (len(layout['sets']) != 1 or len(layout['sets'][0]['bays']) != 1):
        raise ValueError('RECEIVING_UPPER_PANEL_SAVED_SCOPE_UNSUPPORTED')
    workspace = snapshot.get('workspace', {})
    settings = snapshot.get('settings', {})
    if not isinstance(workspace, Mapping) or not isinstance(settings, Mapping):
        raise ValueError('RECEIVING_UPPER_PANEL_SAVED_SOURCE_REQUIRED')
    for field in ('t', 'door_gap_w', 'door_gap_h'):
        if field not in snapshot or (field in settings and settings[field] != snapshot[field]):
            raise ValueError('RECEIVING_UPPER_PANEL_SAVED_SOURCE_REQUIRED:' + field)
    source = api.project_receiving_bay_legacy_aliases(snapshot, set_index=set_index, bay_index=bay_index)
    if any(row.get('nfb_config') or row.get('nfb_config_submitted') for row in (snapshot, source)):
        raise ValueError('RECEIVING_UPPER_PANEL_SAVED_FEATURE_SCOPE_UNSUPPORTED')
    # The same per-Bay shared setting used by normal manufacturing owns the
    # holes. Root/workspace aliases are witnesses, never independent owners.
    from .receiving_shared_settings import setting_value
    from .sheetmetal_feature_core import CircleFeature, RectFeature, ProfileFeature
    features = tuple(setting_value(layout['sets'][set_index], bay_index, 'inner_door_features').get(part_key, ()))
    feature_error = 'RECEIVING_UPPER_PANEL_SAVED_FEATURE_SCOPE_UNSUPPORTED'
    for container in (snapshot, workspace, source):
        rows = container.get('part_features', {})
        if not isinstance(rows, Mapping):
            raise ValueError(feature_error)
        if part_key in rows and (not isinstance(rows[part_key], (tuple, list))
                                 or tuple(rows[part_key]) != features):
            raise ValueError(feature_error)
        for field in ('part_face_features', 'surface_features'):
            rows = container.get(field, {})
            if not isinstance(rows, Mapping) or rows.get(part_key):
                raise ValueError(feature_error)
    # This is ordinary hole stock only, not another source for authored ink,
    # NFB openings, face projections or a mixed-layer automatic feature. The
    # canonical pipe-catalog BLIND_HOLE circle carries its drawing centerline
    # as a DATUM primitive, so keep that existing single-layer hole semantic.
    for feature in features:
        if (not isinstance(feature, (CircleFeature, RectFeature, ProfileFeature))
                or feature.layer not in ('CUTTING', 'BLIND_HOLE')
                or api.is_manual_mark(feature)
                or str(feature.source_type or '').startswith(('NFB', 'PAD_SELECTED_NFB'))
                or (getattr(feature, 'add_centerline', False)
                    and not (isinstance(feature, CircleFeature) and feature.layer == 'BLIND_HOLE'))
                or any(layer not in ('CUTTING', 'BLIND_HOLE') or not closed
                       for layer, _, closed in getattr(feature, 'layered_profiles', ()))):
            raise ValueError(feature_error)
    # The initial proof only covers the original AB/DC dependencies, not
    # a custom joint or relief which might alter the panel's FinalScene.
    joints = snapshot.get('assembly_joints') or ()
    if not joints and int(snapshot.get('assembly_joint_schema_version', 0) or 0) <= 1:
        joints = snapshot.get('joints') or ()
    if (any(not isinstance(row, Mapping) or row.get('source') != 'LEGACY_MIGRATED'
            or part_key in (row.get('subject_part'), row.get('target_part')) for row in joints)
            or snapshot.get('joint_relief_state')):
        raise ValueError('RECEIVING_UPPER_PANEL_SAVED_DEPENDENCY_SCOPE_UNSUPPORTED')
    context = resolve_inner_door_hole_editor_context(source, part_key)
    if features:
        from dataclasses import replace
        from .manufacturing_scene_orchestration import build_inner_door_panel_render_data
        # Exactly the renderer used by the original inner-panel normal output.
        context = replace(context, render=build_inner_door_panel_render_data(
            context.panel, features=features))
    return owner, source, context


def require_saved_receiving_upper_panel_source(snapshot, geometry, part_key, *, expected_owner):
    """Bind the saved upper AB/DC sheet including ordinary holes to the selected FinalScene."""
    from . import manufacturing_api as api

    owner, source, context = _saved_upper_panel_context(snapshot, part_key, expected_owner=expected_owner)
    selected = api.open_selected_physical_marking_preview(geometry, part_key)
    actual, canonical = selected._render, context.render
    if (actual.scene != canonical.scene or not actual.material.equals(canonical.material)
            or actual.fold_guides != canonical.fold_guides
            or actual.unfolded_topology != canonical.unfolded_topology):
        raise ValueError('RECEIVING_UPPER_PANEL_SAVED_SOURCE_MISMATCH')
    api.require_verified_operator_baseline_sources(source['model'])
    api._require_single_part_dxf_source(actual)
    return owner, selected


def resolve_saved_receiving_upper_panel_source(snapshot, part_key):
    """Replay existing certified AB/DC stock, never a caller render.

    Only the same saved upper occupant accepted by the existing source proof
    is eligible. The common saved-copy path still independently opens the
    normal marking receipt, verifies its DXF and reads its confirmed ledger.
    """
    from . import manufacturing_api as api
    from .receiving_upper_inner_panel_owner import resolve_saved_upper_panel_marking_owner

    if resolve_saved_upper_panel_marking_owner(snapshot, part_key) is None:
        raise ValueError('PHYSICAL_MARKING_DURABLE_OWNER_REQUIRED')
    expected = api.open_receiving_upper_inner_panel_owner_receipt(
        snapshot, part_key, set_index=0, bay_index=0)
    owner, source, context = _saved_upper_panel_context(snapshot, part_key, expected_owner=expected)
    api.require_verified_operator_baseline_sources(source['model'])
    api._require_single_part_dxf_source(context.render)
    return owner, api.selected_normal_marking_inventory(part_key, context.render)


def resolve_saved_receiving_upper_panel_source_for_owner(snapshot, part_key, *, expected_owner):
    """Replay only a persisted explicit donor; normal editor/output admission is unchanged."""
    from . import manufacturing_api as api
    owner, source, context = _saved_upper_panel_context(
        snapshot, part_key, expected_owner=expected_owner, explicit_owner=True)
    api.require_verified_operator_baseline_sources(source['model'])
    api._require_single_part_dxf_source(context.render)
    return owner, api.selected_normal_marking_inventory(part_key, context.render)
