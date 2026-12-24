"""Saved-source witness for a selected sharp-V 2D preview, never export permission."""
from hashlib import sha256
import json
from collections.abc import Mapping

from .project_feature_codec import _decode, _encode
from .operator_project_persistence import project_operator_project_for_read


def _committed_source_receipt(snapshot):
    """Preserve typed saved JSON identity, including bool versus number."""
    if not isinstance(snapshot, Mapping):
        raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
    try:
        return json.dumps(_encode(dict(snapshot)), sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED") from exc


def resolve_saved_tail_v_review_snapshot(project_bytes, *, expected_sha256, committed, runtime):
    """Verify true saved source against legacy Main materialization.

    The saved project owns the drawing. Only absent, factory-default legacy
    settings and explicitly presentation-only fields may differ; all authored
    values and unknown fields remain exact. No manufacturing defaults are
    copied into the saved source or trusted from GUI.
    """
    if type(project_bytes) is not bytes or sha256(project_bytes).hexdigest() != expected_sha256:
        raise ValueError("TAIL_V_SAVED_PROJECT_BYTES_CHANGED")
    from .operator_factory_settings_defaults import project_operator_factory_default_settings
    saved = project_operator_project_for_read(_decode(json.loads(project_bytes)))["snapshot"]
    defaults = project_operator_factory_default_settings()
    # Only the legacy settings concretely materialized by Main on this route.
    legacy = frozenset((
        "bottom_hole_r", "bottom_hole_y", "hang_hole_r", "hang_hole_x", "hang_hole_y_up",
        "notch_bottom_gap", "notch_sub_x_half", "notch_sub_y_factor",
        "relief_bottom_x_factor", "relief_bottom_y_factor", "relief_top_secondary_depth_factor",
        "relief_top_secondary_x_factor", "sq_height", "sq_width", "sq_x_left", "sq_y_bottom",
        "z_comp", "draw_stock",
    ))
    def same(left, right):
        return json.dumps(_encode(left), sort_keys=True, allow_nan=False) == json.dumps(
            _encode(right), sort_keys=True, allow_nan=False)
    for current in (committed, runtime):
        if not isinstance(current, Mapping):
            raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
        for key in saved.keys() | current.keys():
            if key in saved and key in current and same(saved[key], current[key]):
                continue
            if key == "panel_name" and saved.get(key, "") == current.get(key, "") == "":
                continue
            if key not in saved and key in legacy and key in defaults and same(current[key], defaults[key]):
                continue
            if key not in saved and key == "ui_text_size" and current[key] in ("small", "medium", "large"):
                continue
            if key not in saved and key == "_runtime_family_presets" and current is runtime:
                continue
            raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
    return saved


def project_saved_tail_v_marking_preview_bytes(project_bytes, *, expected_sha256, expected_committed_snapshot):
    """Rebuild V from exact saved owners; no caller PartSpec/render is trusted."""
    if type(project_bytes) is not bytes or sha256(project_bytes).hexdigest() != expected_sha256:
        raise ValueError("TAIL_V_SAVED_PROJECT_BYTES_CHANGED")
    loaded = project_operator_project_for_read(_decode(json.loads(project_bytes)))
    if (not isinstance(expected_committed_snapshot, Mapping)
            or loaded["snapshot"] != expected_committed_snapshot
            or _committed_source_receipt(loaded["snapshot"])
               != _committed_source_receipt(expected_committed_snapshot)):
        raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
    snapshot = loaded["snapshot"]
    from .operator_tail_lower_v import (
        TAIL_LOWER_V_SNAPSHOT_KEY, TAIL_LOWER_V_SQUARE_MARKING_KEY,
        project_operator_tail_v_marking_snapshot_source,
    )
    saved_source = project_operator_tail_v_marking_snapshot_source(snapshot)
    if (not saved_source
            or snapshot.get(TAIL_LOWER_V_SNAPSHOT_KEY) != "v90"
            or TAIL_LOWER_V_SQUARE_MARKING_KEY not in snapshot
            or tuple(snapshot.get("existing_parts", ())).count("tail") != 1):
        raise ValueError("TAIL_V_SAVED_MARKED_TAIL_SOURCE_REQUIRED")

    # Resolve the physical Tail source only from the reopened project owner.
    owner_snapshot = snapshot
    if snapshot.get("active_mode") == "quantity":
        from .receiving_quantity_versions import QuantityModel
        from .receiving_quantity_box import require_valid_quantity_features
        quantity = QuantityModel.from_payload(snapshot.get("quantity"))
        if quantity.version_count != 1 or quantity.selected_piece_count != 1:
            raise ValueError("TAIL_V_SAVED_SINGLE_QUANTITY_VERSION_REQUIRED")
        owner_snapshot = dict(snapshot)
        owner_snapshot["part_features"] = dict(owner_snapshot.get("part_features") or {})
        for key in ("head", "tail"):
            owner_snapshot["part_features"][key] = tuple(quantity.features_for(key))
        require_valid_quantity_features(owner_snapshot)
    from dataclasses import replace
    from .operator_saved_endcap_copy_inputs import _build_saved_endcap_copy_part_spec
    from .contracts import ManufacturingContext
    from . import manufacturing_api as api
    from .manufacturing_contracts import manufacturing_fingerprint
    from .operator_tail_lower_v import project_operator_tail_lower_v_2d_render
    saved_spec = _build_saved_endcap_copy_part_spec(owner_snapshot, "tail")
    raw_spec = replace(saved_spec, resolved_assembly_relief_cuts=())
    context = ManufacturingContext(draw_stock=False)
    raw_render = api.build_operator_part_render_data(raw_spec, context)
    resolved_render = api.build_operator_part_render_data(saved_spec, context)
    preview = project_operator_tail_lower_v_2d_render(
        raw_spec, raw_render, choice="v90", resolved_render_data=resolved_render,
        confirmed_factory_square_marking=True,
    )
    record = snapshot[TAIL_LOWER_V_SQUARE_MARKING_KEY]
    observed = manufacturing_fingerprint((
        raw_spec, raw_render.scene.primitives,
        resolved_render.scene.primitives, preview.scene.primitives,
    ))
    if observed != record["source_sha256"]:
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_SOURCE_CHANGED")
    return preview


def save_tail_v_2d_review_dxf(
    project_path, expected_committed_snapshot, output_path, *,
    expected_source_sha256, pre_commit_guard,
):
    """Write a source-bound 2D review drawing through a non-production sink."""
    import tempfile
    from pathlib import Path
    from collections import Counter
    import ezdxf
    from .dxf_serialization import save_scene_dxf
    from .manufacturing_export import (
        publish_staged_project_dxf_files, verified_dxf_content_digest,
    )
    from .sheetmetal_drawing import (
        CirclePrimitive, DrawingScene, LinePrimitive, PolylinePrimitive,
    )

    destination = Path(output_path)
    if (destination.suffix.lower() != ".dxf"
            or not destination.stem.endswith("_REVIEW_ONLY_NOT_FOR_NC")):
        raise ValueError("TAIL_V_REVIEW_ONLY_FILENAME_REQUIRED")
    if destination.exists():
        raise FileExistsError(str(destination))
    if not callable(pre_commit_guard):
        raise ValueError("TAIL_V_REVIEW_SOURCE_GUARD_REQUIRED")
    source_path = Path(project_path)
    source_bytes = source_path.read_bytes()
    digest = sha256(source_bytes).hexdigest()
    if digest != expected_source_sha256:
        raise ValueError("TAIL_V_SAVED_PROJECT_BYTES_CHANGED")
    committed_receipt = _committed_source_receipt(expected_committed_snapshot)
    preview = project_saved_tail_v_marking_preview_bytes(
        source_bytes, expected_sha256=digest,
        expected_committed_snapshot=expected_committed_snapshot,
    )
    scene = DrawingScene([
        primitive for primitive in preview.scene.primitives
        if primitive.layer in {"CUTTING", "BEND", "MARKING"}
    ])
    if (not any(item.layer == "CUTTING" for item in scene.primitives)
            or not any(item.layer == "BEND" for item in scene.primitives)
            or not any(item.layer == "MARKING" for item in scene.primitives)):
        raise ValueError("TAIL_V_REVIEW_REQUIRED_LAYERS_MISSING")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".whd-tail-review-", dir=destination.parent) as stage:
        temporary = Path(stage) / destination.name
        save_scene_dxf(temporary, scene)
        seal = verified_dxf_content_digest(temporary)
        document = ezdxf.readfile(temporary)
        if document.header["$INSUNITS"] != 4 or document.audit().errors:
            raise ValueError("TAIL_V_REVIEW_DXF_AUDIT_FAILED")
        from .dxf_acceptance import verify_reopened_flat_strokes
        if verify_reopened_flat_strokes(
            document, layers={"CUTTING", "BEND", "MARKING"},
        ):
            raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
        entities = tuple(document.modelspace())
        if (not entities or any(entity.dxf.layer not in {"CUTTING", "BEND", "MARKING"}
                                for entity in entities)):
            raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
        if (not any(entity.dxf.layer == "CUTTING" for entity in entities)
                or not any(entity.dxf.layer == "BEND" for entity in entities)
                or not any(entity.dxf.layer == "MARKING" for entity in entities)):
            raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
        def round_xy(point):
            return (round(float(point[0]), 9), round(float(point[1]), 9))

        def source_key(item):
            if isinstance(item, PolylinePrimitive):
                return ("LWPOLYLINE", item.layer, bool(item.closed),
                        tuple(round_xy((point.x, point.y)) for point in item.points))
            if isinstance(item, LinePrimitive):
                return ("LINE", item.layer, round_xy((item.p1.x, item.p1.y)),
                        round_xy((item.p2.x, item.p2.y)))
            if isinstance(item, CirclePrimitive):
                return ("CIRCLE", item.layer, round_xy((item.center.x, item.center.y)),
                        round(float(item.radius), 9))
            raise ValueError("TAIL_V_REVIEW_SOURCE_ENTITY_UNSUPPORTED")

        def dxf_key(entity):
            if entity.dxftype() == "LWPOLYLINE":
                return ("LWPOLYLINE", entity.dxf.layer, bool(entity.closed),
                        tuple(round_xy((x, y)) for x, y, *_ in entity.get_points("xyb")))
            if entity.dxftype() == "LINE":
                return ("LINE", entity.dxf.layer,
                        round_xy((entity.dxf.start.x, entity.dxf.start.y)),
                        round_xy((entity.dxf.end.x, entity.dxf.end.y)))
            if entity.dxftype() == "CIRCLE":
                return ("CIRCLE", entity.dxf.layer,
                        round_xy((entity.dxf.center.x, entity.dxf.center.y)),
                        round(float(entity.dxf.radius), 9))
            raise ValueError("TAIL_V_REVIEW_DXF_UNEXPECTED_ENTITY")

        expected = Counter(source_key(item) for item in scene.primitives)
        observed = Counter(dxf_key(entity) for entity in entities)
        if observed != expected:
            raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
        def verify_current_source():
            pre_commit_guard()
            if _committed_source_receipt(expected_committed_snapshot) != committed_receipt:
                raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
            if sha256(source_path.read_bytes()).hexdigest() != digest:
                raise ValueError("TAIL_V_SAVED_PROJECT_BYTES_CHANGED")

        publish_staged_project_dxf_files(
            stage, destination.parent, (destination.name,),
            pre_commit_guard=verify_current_source,
            verified_byte_seals={destination.name: seal},
            overwrite=False,
        )
        return str(destination)
