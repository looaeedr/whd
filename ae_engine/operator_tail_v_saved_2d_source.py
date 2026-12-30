"""#3317 saved Tail 2D review only. No 3D or manufacturing authorization."""
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .project_feature_codec import _decode, _encode
from .operator_project_persistence import project_operator_project_for_read
from .sheetmetal_drawing import DrawingScene, PolylinePrimitive, LinePrimitive, CirclePrimitive
from .sheetmetal_features import VAULT_TAIL_FACTORY_SQUARE_ID
from .manufacturing_render_data import material_polygon_from_final_scene, fold_guides_from_final_scene

MARKING_RECORD_KEY = "tail_lower_v_factory_square_marking"
_REVIEW_SUFFIX = "_REVIEW_ONLY_NOT_FOR_NC"
_LAYERS = frozenset(("CUTTING", "BEND", "MARKING"))


def _typed_snapshot(snapshot):
    if not isinstance(snapshot, Mapping):
        raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
    return json.dumps(_encode(dict(snapshot)), sort_keys=True, allow_nan=False)


def require_tail_v_review_source_unchanged(expected, actual):
    if _typed_snapshot(expected) != _typed_snapshot(actual):
        raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")


def validate_tail_v_review_marking_record(record):
    if (not isinstance(record, Mapping) or set(record) != {"version", "source_sha256"}
            or type(record["version"]) is not int or record["version"] != 1
            or type(record["source_sha256"]) is not str or len(record["source_sha256"]) != 64
            or any(c not in "0123456789abcdef" for c in record["source_sha256"])):
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_RECORD_INVALID")
    return dict(record)


def _saved_snapshot(raw, digest, committed):
    if sha256(raw).hexdigest() != digest:
        raise ValueError("TAIL_V_SAVED_PROJECT_BYTES_CHANGED")
    saved = project_operator_project_for_read(_decode(json.loads(raw)))["snapshot"]
    if _typed_snapshot(committed) != _typed_snapshot(saved):
        raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
    return saved


def project_operator_tail_v_review_source(snapshot):
    """Detach saved source only; no preview or approval on Main hydration."""
    from copy import deepcopy
    from .operator_tail_lower_v import (
        normalize_operator_tail_lower_v_choice, TAIL_LOWER_V_FIRST_BENDS_KEY,
    )
    from .operator_tail_lower_v_first_bends import project_operator_tail_lower_v_first_bend_status
    choice = normalize_operator_tail_lower_v_choice(snapshot.get("tail_lower_v_choice"))
    if choice != "v90":
        if MARKING_RECORD_KEY in snapshot:
            raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_RECORD_INVALID")
        return {}
    result = {"tail_lower_v_choice": choice}
    if TAIL_LOWER_V_FIRST_BENDS_KEY in snapshot:
        project_operator_tail_lower_v_first_bend_status(snapshot)
        result[TAIL_LOWER_V_FIRST_BENDS_KEY] = deepcopy(snapshot[TAIL_LOWER_V_FIRST_BENDS_KEY])
    if MARKING_RECORD_KEY in snapshot:
        result[MARKING_RECORD_KEY] = validate_tail_v_review_marking_record(snapshot[MARKING_RECORD_KEY])
    return result


def requires_saved_tail_v_2d_review(snapshot, flags, *, draw_stock, group_mode):
    """Only the marked saved-source lane, never switch the W400 trial route."""
    from .operator_tail_v_first_article import requires_tail_v_first_article_confirmation
    if MARKING_RECORD_KEY not in snapshot:
        return False
    if not requires_tail_v_first_article_confirmation(snapshot, flags, draw_stock=draw_stock, group_mode=group_mode):
        return False
    dimensions = tuple(snapshot.get(key) for key in ("w","h","d","t","fw","yl1","yr1","ytop1","ybottom1"))
    if dimensions == (400.,600.,250.,2.,25.,15.,15.,16.,48.):
        return False
    validate_tail_v_review_marking_record(snapshot[MARKING_RECORD_KEY])
    return True


def resolve_saved_tail_v_review_snapshot(project_path, committed, runtime, *, expected_source_sha256, for_trial=False):
    """Allow only concrete legacy defaults added by Main, never edits."""
    from .operator_factory_settings_defaults import project_operator_factory_default_settings
    raw = Path(project_path).read_bytes()
    if sha256(raw).hexdigest() != expected_source_sha256:
        raise ValueError("TAIL_V_SAVED_PROJECT_BYTES_CHANGED")
    saved = project_operator_project_for_read(_decode(json.loads(raw)))["snapshot"]
    defaults = project_operator_factory_default_settings()
    legacy_settings = frozenset((
        "bottom_hole_r", "bottom_hole_y", "hang_hole_r", "hang_hole_x", "hang_hole_y_up",
        "notch_bottom_gap", "notch_sub_x_half", "notch_sub_y_factor",
        "relief_bottom_x_factor", "relief_bottom_y_factor", "relief_top_secondary_depth_factor",
        "relief_top_secondary_x_factor", "sq_height", "sq_width", "sq_x_left", "sq_y_bottom",
        "z_comp", "draw_stock",
    ))
    def same(a, b):
        return json.dumps(_encode(a), sort_keys=True, allow_nan=False) == json.dumps(_encode(b), sort_keys=True, allow_nan=False)
    for live, is_runtime in ((committed, False), (runtime, True)):
        if not isinstance(live, Mapping):
            raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
        for key in saved.keys() | live.keys():
            if key in saved and key in live and same(saved[key], live[key]):
                continue
            if key == "panel_name" and saved.get(key, "") == live.get(key, "") == "":
                continue
            if key not in saved and key in legacy_settings and key in defaults and same(live[key], defaults[key]):
                continue
            if is_runtime and key not in saved and key == "_runtime_family_presets":
                continue
            if key not in saved and key == "ui_text_size" and live[key] in ("small","medium","large"):
                continue
            raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
    # Prove the snapshot before any GUI chooser, not after the user picks a destination.
    if type(for_trial) is not bool:
        raise ValueError("TAIL_V_SAVED_TRIAL_MODE_INVALID")
    if for_trial:
        _resolve_saved_marked_tail_inputs(saved, require_marking=False)
    else:
        _resolve_2d(saved)
    return saved


def _project_current_factory_square_ink(flat, *, required=True):
    """Move only the actual Factory square owner to ink; never move another cut."""
    from shapely.geometry import Polygon
    owners = [row for row in flat.result_scene.primitives
              if getattr(row, "semantic_id", None) == VAULT_TAIL_FACTORY_SQUARE_ID]
    original_owners = [row for row in flat.original_scene.primitives
                       if getattr(row, "semantic_id", None) == VAULT_TAIL_FACTORY_SQUARE_ID]
    if not required and not owners and not original_owners:
        return flat
    if (len(owners) != 1 or len(original_owners) != 1
            or owners[0] is not original_owners[0]
            or not isinstance(owners[0], PolylinePrimitive)
            or not owners[0].closed or owners[0].layer != "CUTTING"):
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_SOURCE_REQUIRED")
    owner = owners[0]
    region = Polygon([(p.x, p.y) for p in owner.points])
    ink = replace(owner, layer="MARKING", color=211)
    scene = DrawingScene(tuple(ink if row is owner else row for row in flat.result_scene.primitives))
    material = material_polygon_from_final_scene(scene)
    if not region.is_valid or region.is_empty or not material.covers(region):
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_NOT_ON_INTACT_MATERIAL")
    original = DrawingScene(tuple(ink if row is owner else row for row in flat.original_scene.primitives))
    return replace(flat, original_scene=original, result_scene=scene)


def apply_confirmed_factory_square_to_flat(flat, record, *, raw_spec, raw, resolved):
    """One signed marking source before either the 2D or folded projection."""
    from .manufacturing_contracts import manufacturing_fingerprint
    record = validate_tail_v_review_marking_record(record)
    marked = _project_current_factory_square_ink(flat)
    observed = manufacturing_fingerprint((
        raw_spec, raw.scene.primitives, resolved.scene.primitives, marked.result_scene.primitives,
    ))
    if observed != record["source_sha256"]:
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_SOURCE_CHANGED")
    return marked

def _resolve_saved_marked_tail_inputs(snapshot, *, require_marking=True):
    from .cabinet_types.policy import canonical_family_name
    from .operator_saved_endcap_copy_inputs import _build_saved_endcap_copy_part_spec
    from .contracts import ManufacturingContext
    from . import manufacturing_api as api

    if (canonical_family_name(snapshot) != "金庫型"
            or snapshot.get("tail_lower_v_choice") != "v90"
            or (require_marking and MARKING_RECORD_KEY not in snapshot)
            or tuple(snapshot.get("existing_parts", ())).count("tail") != 1):
        raise ValueError("TAIL_V_SAVED_MARKED_TAIL_SOURCE_REQUIRED")
    record = (validate_tail_v_review_marking_record(snapshot[MARKING_RECORD_KEY])
              if MARKING_RECORD_KEY in snapshot else None)
    owner = snapshot
    if snapshot.get("active_mode") == "quantity":
        from .receiving_quantity_versions import QuantityModel
        from .receiving_quantity_box import require_valid_quantity_features
        quantity = QuantityModel.from_payload(snapshot.get("quantity"))
        if quantity.version_count != 1 or quantity.selected_piece_count != 1:
            raise ValueError("TAIL_V_SAVED_SINGLE_QUANTITY_VERSION_REQUIRED")
        owner = dict(snapshot)
        owner["part_features"] = dict(owner.get("part_features") or {})
        for part_key in ("head", "tail"):
            owner["part_features"][part_key] = tuple(quantity.features_for(part_key))
        require_valid_quantity_features(owner)
    resolved_spec = _build_saved_endcap_copy_part_spec(owner, "tail")
    raw_spec = replace(resolved_spec, resolved_assembly_relief_cuts=())
    context = ManufacturingContext(draw_stock=False)
    raw = api.build_operator_part_render_data(raw_spec, context)
    resolved = api.build_operator_part_render_data(resolved_spec, context)
    return raw_spec, raw, resolved, record


def _resolve_2d(snapshot):
    from . import manufacturing_api as api
    raw_spec, raw, resolved, record = _resolve_saved_marked_tail_inputs(snapshot)
    return api.project_operator_tail_lower_v_2d_render(
        raw_spec, raw, choice="v90", resolved_render_data=resolved,
        factory_square_marking=record,
    )


def project_saved_tail_v_marking_preview(project_path, expected_committed_snapshot, *, expected_source_sha256):
    """Reopen and independently resolve only the saved confirmed 2D source."""
    raw = Path(project_path).read_bytes()
    return _resolve_2d(_saved_snapshot(raw, expected_source_sha256, expected_committed_snapshot))


def _strict_stroke_inventory(scene, document):
    # Compare the actual reopened analytical primitives, including stroke
    # attributes that changing only XY endpoints would not reveal.
    def xy(p):
        return (float(p.x), float(p.y))
    def source_row(p):
        if isinstance(p, PolylinePrimitive):
            return (p.layer, "LWPOLYLINE", bool(p.closed), tuple(map(xy, p.points)))
        if isinstance(p, LinePrimitive):
            return (p.layer, "LINE", xy(p.p1), xy(p.p2))
        if isinstance(p, CirclePrimitive):
            return (p.layer, "CIRCLE", xy(p.center), float(p.radius))
        raise ValueError("TAIL_V_REVIEW_SOURCE_ENTITY_UNSUPPORTED")
    def actual_row(e):
        d = e.dxf
        if (d.layer not in _LAYERS or float(d.get("thickness", 0)) != 0.0
                or tuple(d.get("extrusion", (0, 0, 1))) != (0, 0, 1)):
            raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
        if e.dxftype() == "LWPOLYLINE":
            vertices = tuple(e.get_points("xyseb"))
            if (float(d.get("elevation", 0)) != 0 or float(d.get("const_width", 0)) != 0
                    or any(any(value != 0 for value in v[2:]) for v in vertices)):
                raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
            return (d.layer, "LWPOLYLINE", bool(e.closed), tuple(tuple(v[:2]) for v in vertices))
        if e.dxftype() == "LINE":
            if d.start.z != 0 or d.end.z != 0:
                raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
            return (d.layer, "LINE", xy(d.start), xy(d.end))
        if e.dxftype() == "CIRCLE":
            if d.center.z != 0:
                raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
            return (d.layer, "CIRCLE", xy(d.center), float(d.radius))
        raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
    if Counter(map(source_row, scene.primitives)) != Counter(map(actual_row, document.modelspace())):
        raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")


def save_tail_v_2d_review_dxf(project_path, expected_committed_snapshot, output_path, *,
                               expected_source_sha256, pre_commit_guard):
    """Publish a source-bound review drawing, never through manufacturing approval."""
    import ezdxf
    from .dxf_serialization import save_scene_dxf
    from .dxf_acceptance import verify_saved_part_render_data_dxf
    from .manufacturing_export import publish_staged_project_dxf_files, verified_dxf_content_digest

    if not callable(pre_commit_guard):
        raise ValueError("TAIL_V_REVIEW_SOURCE_GUARD_REQUIRED")
    destination = Path(output_path)
    if destination.suffix.lower() != ".dxf" or not destination.stem.endswith(_REVIEW_SUFFIX):
        raise ValueError("TAIL_V_REVIEW_ONLY_FILENAME_REQUIRED")
    if destination.exists():
        raise FileExistsError(str(destination))
    source = Path(project_path)
    raw = source.read_bytes()
    saved = _saved_snapshot(raw, expected_source_sha256, expected_committed_snapshot)
    receipt = _typed_snapshot(saved)
    preview = _resolve_2d(saved)
    scene = DrawingScene(tuple(p for p in preview.scene.primitives if p.layer in _LAYERS))
    if {p.layer for p in scene.primitives} != _LAYERS:
        raise ValueError("TAIL_V_REVIEW_REQUIRED_LAYERS_MISSING")
    review = replace(preview, scene=scene)
    def verify_source():
        pre_commit_guard()
        if source.read_bytes() != raw:
            raise ValueError("TAIL_V_SAVED_PROJECT_BYTES_CHANGED")
        if _typed_snapshot(expected_committed_snapshot) != receipt:
            raise ValueError("TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED")
    verify_source()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".whd-tail-review-", dir=destination.parent) as stage:
        staged = Path(stage) / destination.name
        save_scene_dxf(staged, scene)
        seal = verified_dxf_content_digest(staged)
        doc = ezdxf.readfile(staged)
        if doc.header.get("$INSUNITS") != 4 or doc.audit().errors:
            raise ValueError("TAIL_V_REVIEW_DXF_AUDIT_FAILED")
        _strict_stroke_inventory(scene, doc)
        acceptance = verify_saved_part_render_data_dxf(review, staged, verify_all_marking_circles=True)
        if not acceptance.ok:
            raise ValueError("TAIL_V_REVIEW_DXF_READBACK_CHANGED")
        publish_staged_project_dxf_files(
            stage, destination.parent, (destination.name,), pre_commit_guard=verify_source,
            verified_byte_seals={destination.name: seal}, overwrite=False,
        )
    return str(destination)
