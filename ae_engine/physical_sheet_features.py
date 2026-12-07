"""User holes on derived sheets use their canonical material coordinates."""
from collections.abc import Mapping
from dataclasses import replace

from . import ae
from .manufacturing_render_data import material_polygon_from_final_scene
from .sheetmetal_drawing import DrawingScene, resolved_features_to_primitives
from .sheetmetal_features import RectGuide, Vec2, legacy_hole_to_feature


def physical_sheet_feature_context(key, render):
    surface = ae.feature_surface_from_drawing_scene(key, render.scene)
    minx, miny, maxx, maxy = surface.polygon.bounds
    # The origin belongs to the source sheet, including translated profiles.
    guide = RectGuide(Vec2(minx, miny), Vec2(maxx, maxy), 'material_boundary')
    return surface, maxx, maxy, guide


def resolved_physical_feature_ink(surface, width, height, features):
    from .operator_manual_marking import is_manual_round_mark, _round_mark_primitive
    resolved = ae.resolve_surface_features(
        surface, tuple(f for f in features if not is_manual_round_mark(f)), width, height,
    )
    return (*resolved_features_to_primitives(resolved),
            *(_round_mark_primitive(f) for f in features if is_manual_round_mark(f)))


def with_physical_sheet_features(
    key, render, features, *, selected_left_side_frame_marking_witness=None,
    selected_side_frame_marking_witness=None, verified_marking_receipt=None,
):
    if not features:
        return render
    surface, width, height, _ = physical_sheet_feature_context(key, render)
    normalized = tuple(legacy_hole_to_feature(dict(f)) if isinstance(f, Mapping) else f
                       for f in features)
    from .operator_manual_marking import is_manual_mark, validate_physical_manual_markings
    if (selected_left_side_frame_marking_witness is not None
            and selected_side_frame_marking_witness is not None):
        raise ValueError("PHYSICAL_SHEET_MARKING_SOURCE_RECEIPT_MISMATCH")
    witness = (
        selected_side_frame_marking_witness
        if selected_side_frame_marking_witness is not None
        else selected_left_side_frame_marking_witness
    )
    if witness is None:
        if verified_marking_receipt is not None:
            raise ValueError("PHYSICAL_SHEET_MARKING_SOURCE_RECEIPT_MISMATCH")
        validate_physical_manual_markings(
            key, render, normalized, surface=surface, width=width, height=height,
        )
    else:
        # Only an Engine-created witness for a persisted side-frame owner can use this
        # narrow path. Keep the original public V1 gate unchanged for every
        # other physical sheet and saved-manual-marking caller.
        from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
        from .operator_physical_sheet_marking import validate_physical_sheet_marking_draft
        from .receiving_upper_inner_side_frame_marking import (
            SelectedSideFrameMarkingExportWitness,
        )
        from .receiving_upper_inner_side_frame_owner import (
            KEYS, ReceivingUpperSideFrameOwnerReceipt,
        )
        owner = getattr(witness, "owner", None)
        context = getattr(verified_marking_receipt, "context", None)
        accepted_keys = {KEYS["left"], KEYS["right"]}
        if (not isinstance(witness, SelectedSideFrameMarkingExportWitness)
                or not isinstance(owner, ReceivingUpperSideFrameOwnerReceipt)
                or type(owner.set_id) is not str or not owner.set_id
                or type(owner.bay_id) is not str or not owner.bay_id
                or owner.part_key not in accepted_keys or key != owner.part_key
                or (selected_left_side_frame_marking_witness is not None
                    and owner.part_key != KEYS["left"])
                or not isinstance(verified_marking_receipt, SelectedPhysicalMarkingReceipt)
                or verified_marking_receipt.part_key != key
                or verified_marking_receipt.owner_id != owner.owner_id
                or verified_marking_receipt.output_capability != "verified_normal"
                or not verified_marking_receipt.marking_only
                or verified_marking_receipt.source_sha256 != witness.source_sha256
                or tuple(normalized) != witness.features
                or context is None or context.part_key != key
                or context.render_data.scene != render.scene
                or not context.render_data.material.equals(render.material)):
            raise ValueError("PHYSICAL_SHEET_MARKING_SOURCE_RECEIPT_MISMATCH")
        if tuple(validate_physical_sheet_marking_draft(
            verified_marking_receipt, normalized,
        )) != normalized:
            raise ValueError("PHYSICAL_SHEET_MARKING_SOURCE_RECEIPT_MISMATCH")
    scene = DrawingScene()
    scene.extend(render.scene.primitives)
    scene.extend(resolved_physical_feature_ink(surface, width, height, normalized))
    marked = tuple(feature for feature in normalized if is_manual_mark(feature))
    material = material_polygon_from_final_scene(scene)
    if not marked:
        # Existing readonly/legacy render types need no metadata field.
        # No manual intent => preserve their original replace contract.
        return replace(render, scene=scene, material=material)
    metadata = dict(getattr(render, "metadata", None) or {})
    metadata["manual_marking_v1_features"] = marked
    return replace(render, scene=scene, material=material, metadata=metadata)
