"""The #3317 one-sheet trial exception; ordinary production remains blocked."""

from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from .cabinet_types.policy import canonical_family_name
from .contracts import EndCapPartSpec
from .dxf_serialization import save_scene_dxf
from .manufacturing_contracts import (
    ManufacturingResolveRequest, manufacturing_request_fingerprint, thaw_manufacturing_value,
)
from .manufacturing_export import (
    _save_resolved_rows_atomic, publish_staged_project_dxf_files,
    save_part_render_data_dxf, verified_dxf_content_digest,
)
from .manufacturing_export_selection import normalize_operator_selected_export_flags
from .manufacturing_render_data import (
    PartRenderData, fold_guides_from_final_scene, material_polygon_from_final_scene,
)
from .operator_tail_lower_v import TAIL_LOWER_V_SNAPSHOT_KEY, TAIL_LOWER_V_FIRST_BENDS_KEY
from .operator_tail_lower_v_first_bends import validate_operator_tail_lower_v_first_bends
from .sheetmetal_drawing import DrawingScene, LinePrimitive, TextPrimitive
from .v_miter_bend_marking import with_v_miter_bend_markings
from .v_miter_tail_d4_delivery import build_tail_d4_check_from_original

# Geometry the operator reviewed for the one-sheet trial; not a Family rule.
# Native Win32 and Linux differ at two vertices by <2e-15 mm.
# Normalize only the fingerprint, never the machining scene or material.
_STOCK_SHA = "74b9eec32377a8a79f656abccc72659499549d85fdfa8127e9456f9d52afba5d"
_STOCK_FINGERPRINT_GRID_MM = 1e-12
_EXACT_BENDS = frozenset((
    ((15., 0.), (15., 290.)), ((407., 0.), (407., 290.)),
    ((16., 48.), (406., 48.)), ((16., 292.), (406., 292.)),
    ((40., 317.), (382., 317.)),
))
_V_BENDS = _EXACT_BENDS - {((16., 292.), (406., 292.)), ((40., 317.), (382., 317.))}
_FILENAME = "tail_T2_V15_FIRST_ARTICLE_1PC.dxf"


def requires_tail_v_first_article_confirmation(snapshot, flags, *, draw_stock, group_mode):
    """Route the existing selected export only; this never grants eligibility."""
    selected = {key for key, yes in normalize_operator_selected_export_flags(flags).items() if yes}
    if (snapshot.get(TAIL_LOWER_V_SNAPSHOT_KEY) != "v90"
            or "tail" not in selected or canonical_family_name(snapshot) != "金庫型"):
        return False
    error = "V 首件試產只接受單獨選取一片封尾，不支援批次、組合圖或 STOCK。"
    if selected != {"tail"} or draw_stock is not False or group_mode is not None:
        raise ValueError(error)
    # Vault files reopen in Quantity mode, even when they contain exactly
    # one version of one sheet. Use the persisted count, not the mode label.
    if snapshot.get("active_mode") == "quantity":
        from .receiving_quantity_versions import QuantityModel
        owner = QuantityModel.from_payload(snapshot.get("quantity"))
        if owner.version_count != 1 or owner.selected_piece_count != 1:
            raise ValueError(error)
    return True


def is_tail_v_first_article_dimension_source(snapshot):
    """Identify the existing W400 trial lane without admitting new sources."""
    if not isinstance(snapshot, dict):
        return False
    return tuple(snapshot.get(key) for key in (
        "w", "h", "d", "t", "fw", "yl1", "yr1", "ytop1", "ybottom1",
    )) == (400., 600., 250., 2., 25., 15., 15., 16., 48.)


def _verify_staged_trial_marks(scene, path):
    """Bind the two planar endpoints of each physical MARKING stroke."""
    import ezdxf

    def undirected(a, b):
        return tuple(sorted((tuple(a), tuple(b))))

    expected = Counter(
        undirected((item.p1.x, item.p1.y, 0.), (item.p2.x, item.p2.y, 0.))
        for item in scene.primitives
        if isinstance(item, LinePrimitive) and item.layer == "MARKING"
    )
    doc = ezdxf.readfile(path)
    lines = tuple(doc.modelspace().query('LINE[layer=="MARKING"]'))
    actual = Counter(undirected(line.dxf.start, line.dxf.end) for line in lines)
    if (not expected or actual != expected
            or any(line.dxf.thickness != 0. for line in lines)):
        raise ValueError("V_FIRST_ARTICLE_MARKING_ENDPOINTS_CHANGED")
    if doc.audit().errors:
        raise ValueError("V_FIRST_ARTICLE_DXF_AUDIT_FAILED")


def save_tail_v_first_article_dxf(
    request, flags, output_dir, *, draw_stock, group_mode, confirmed, pre_commit_guard,
):
    """Save one explicitly confirmed source through the shared verified DXF sink."""
    if confirmed is not True or not callable(pre_commit_guard):
        raise ValueError("V_FIRST_ARTICLE_CONFIRMATION_AND_SOURCE_GUARD_REQUIRED")
    if not isinstance(request, ManufacturingResolveRequest):
        raise TypeError("V_FIRST_ARTICLE_CANONICAL_REQUEST_REQUIRED")
    snap = thaw_manufacturing_value(request.input_snapshot)
    if not requires_tail_v_first_article_confirmation(
        snap, flags, draw_stock=draw_stock, group_mode=group_mode,
    ):
        raise ValueError("V_FIRST_ARTICLE_SCOPE_REQUIRED")
    if request.source_fingerprint != manufacturing_request_fingerprint(request):
        raise ValueError("V_FIRST_ARTICLE_REQUEST_CHANGED")

    from .manufacturing_resolver import _request_part, resolve as resolve_manufacturing_request

    if snap.get("active_mode") == "quantity":
        from .operator_quantity_manufacturing import build_operator_quantity_manufacturing_requests
        versions = build_operator_quantity_manufacturing_requests(request, snap)
        if len(versions) != 1 or versions[0][1] != 1:
            raise ValueError("V_FIRST_ARTICLE_SCOPE_REQUIRED")
        request = versions[0][2]
        snap = thaw_manufacturing_value(request.input_snapshot)

    if "tail" not in request.canonical_part_keys:
        raise ValueError("V_FIRST_ARTICLE_RESOLVED_TAIL_REQUIRED")
    source = _request_part(request, "tail")
    spec = source.part_spec
    if (
        not isinstance(spec, EndCapPartSpec) or not spec.is_tail
        or (spec.width, spec.depth, spec.height, spec.thickness, spec.frame_width,
            spec.fold_left, spec.fold_right, spec.fold_bottom, spec.fold_top)
        != (400., 250., 600., 2., 25., 15., 15., 48., 16.)
        or not isinstance(source.render_data, PartRenderData)
    ):
        raise ValueError("V_FIRST_ARTICLE_ONLY_APPROVED_TAIL_T2_V15")
    profiles = tuple(tuple(
        (row.phase6_key, row.length, row.angle) for row in profile
    ) for profile in (spec.fold_profile_x, spec.fold_profile_y))
    if profiles != (
        (("yl1", 15., -90.), ("endcap_w_core", 392., -90.), ("yr1", 15., None)),
        (("ybottom1", 48., -90.), ("endcap_d_core", 244., -90.),
         ("fw", 25., -90.), ("ytop1", 16., None)),
    ):
        raise ValueError("V_FIRST_ARTICLE_APPROVED_FOLD_CHANGED")
    pre_commit_guard()
    raw = source.render_data
    first_bends = snap.pop(TAIL_LOWER_V_FIRST_BENDS_KEY, None)
    if validate_operator_tail_lower_v_first_bends(first_bends, spec=spec, render_data=raw) != "x":
        raise ValueError("V_FIRST_ARTICLE_BOTH_X_FIRST_SOURCE_REQUIRED")
    snap.pop(TAIL_LOWER_V_SNAPSHOT_KEY)
    plain = replace(request, input_snapshot=snap)
    plain = replace(plain, source_fingerprint=manufacturing_request_fingerprint(plain))
    baseline = resolve_manufacturing_request(plain).geometry.part("tail")
    if baseline is None:
        raise ValueError("V_FIRST_ARTICLE_RESOLVED_TAIL_REQUIRED")
    render = baseline.render_data
    if (render.metadata or {}).get("baseline_fit_error"):
        raise ValueError(str(render.metadata["baseline_fit_error"]))
    flat, _ = build_tail_d4_check_from_original(
        spec, original_render_data=raw, resolved_render_data=render,
    )
    # Omit the Factory's display annotation, not any machining primitive.
    scene = DrawingScene(tuple(
        primitive for primitive in flat.result_scene.primitives
        if not (isinstance(primitive, TextPrimitive) and primitive.layer == "CHECK")
    ))
    stock = material_polygon_from_final_scene(scene)
    from shapely import set_precision
    # Pointwise preserves vertex and ring inventory rather than repairing
    # topology. Actual source validation, export and reread use raw stock.
    if (stock.geom_type != "Polygon" or not stock.is_valid
            or sha256(set_precision(stock, _STOCK_FINGERPRINT_GRID_MM,
                                   mode="pointwise").normalize().wkb).hexdigest() != _STOCK_SHA):
        raise ValueError("V_FIRST_ARTICLE_APPROVED_CUTTING_CHANGED")

    bends = {}
    for p in scene.primitives:
        if p.layer not in ("CUTTING", "BEND"):
            raise ValueError(f"V_FIRST_ARTICLE_UNAPPROVED_FEATURE: {p.layer}")
        if p.layer == "BEND":
            if not isinstance(p, LinePrimitive):
                raise ValueError("V_FIRST_ARTICLE_APPROVED_BEND_CHANGED")
            key = tuple(sorted(((p.p1.x, p.p1.y), (p.p2.x, p.p2.y))))
            if key in bends:
                raise ValueError("V_FIRST_ARTICLE_APPROVED_BEND_CHANGED")
            bends[key] = p
    if bends.keys() != _EXACT_BENDS:
        raise ValueError("V_FIRST_ARTICLE_APPROVED_BEND_CHANGED")
    for key in sorted(_V_BENDS):
        scene = with_v_miter_bend_markings(scene, bends[key])

    # Kept preview-only at every ordinary export boundary. The only writer
    # that consumes this exact scene is the explicit trial transaction here.
    part = PartRenderData(
        scene=scene, material=stock, fold_guides=fold_guides_from_final_scene(scene),
        metadata={"tail_lower_v_preview_only": True},
    )
    verified_byte_seals = {}

    def write_trial(value, path, *, overwrite):
        save_part_render_data_dxf(value.scene, path, serializer=save_scene_dxf,
                                  overwrite=overwrite)
        # Bind the bytes before both the scoped and shared staged readbacks.
        digest = verified_dxf_content_digest(path)
        _verify_staged_trial_marks(value.scene, path)
        if verified_dxf_content_digest(path) != digest:
            raise ValueError("WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED")
        verified_byte_seals[_FILENAME] = digest

    def publish(staged, root):
        candidate = staged["tail"]
        publish_staged_project_dxf_files(
            candidate.parent, root, (_FILENAME,), overwrite=False,
            pre_commit_guard=pre_commit_guard,
            verified_byte_seals=verified_byte_seals,
        )
        return {"tail": str(Path(root) / _FILENAME)}

    return _save_resolved_rows_atomic(
        (("tail", _FILENAME, part),), output_dir,
        save_part_render_data_dxf=write_trial,
        overwrite=False, verify_all_staged=True, pre_commit_guard=pre_commit_guard,
        durable_stage_commit=publish,
    )
