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


_TRIAL_LABEL = "TRIAL - UNCERTIFIED - ONE PIECE ONLY - NOT PRODUCTION"
_TRIAL_SUFFIX = "_TRIAL_UNCERTIFIED_1PC"


def _saved_d4_trial_render(saved, *, live_trial=False, live_dimensions=None):
    """Rebuild the actual marked Tail and retain its authenticated ink.

    D4 is the existing no-R/BA sharp CHECK candidate, not the older sharp
    review shape. The factory square's signed marking receipt binds the
    prior sharp source; verify it there before carrying that very owner
    onto the D4 scene. Never reinterpret its square as a cut-through hole.
    """
    from .operator_tail_v_saved_2d_source import (
        _resolve_saved_marked_tail_inputs,
    )
    from .sheetmetal_features import VAULT_TAIL_FACTORY_SQUARE_ID
    from .v_miter_tail_d4_check import project_tail_d4_source_keyed_t_check
    from .v_miter_source_marking_check import _real_bend_survival_segments
    from .v_miter_bend_marking import project_v_miter_bend_markings
    from .sheetmetal_geometry_core import Vec2
    from shapely.geometry import LineString, Polygon

    if live_trial:
        from copy import deepcopy
        from .operator_tail_v_saved_2d_source import MARKING_RECORD_KEY
        from .operator_tail_lower_v_first_bends import (
            project_operator_tail_lower_v_first_bend_status,
            commit_operator_tail_lower_v_first_bends,
        )
        from .operator_settings_transactions import normalize_operator_live_box_dimensions
        from . import manufacturing_api as api

        # The live trial owns its own detached reconstruction. The existing
        # saved marking receipt is not a trial prerequisite or a new receipt.
        saved = deepcopy(saved)
        status = project_operator_tail_lower_v_first_bend_status(saved)
        if not status["selected"] or status["bottom_left"] != status["bottom_right"]:
            raise ValueError("V_D4_TRIAL_EXPLICIT_SAME_AXIS_FIRST_BENDS_REQUIRED")
        saved.pop(MARKING_RECORD_KEY, None)
        spec, raw, resolved, _record = _resolve_saved_marked_tail_inputs(saved, require_marking=False)
        current = normalize_operator_live_box_dimensions(live_dimensions)
        if ((spec.width, spec.height, spec.depth) != (current["w"], current["h"], current["d"])
                or spec.thickness != api.normalize_operator_source_dimension(live_dimensions.get("t"), field="t")):
            raise ValueError("V_D4_TRIAL_LIVE_DIMENSIONS_CHANGED")
        # Only carry the explicit axis selections; the canonical owner
        # captures new ACTUAL finite BEND identities for the current sheet.
        saved = commit_operator_tail_lower_v_first_bends(
            saved, {key: status[key] for key in ("bottom_left", "bottom_right")},
            spec=spec, render_data=raw,
        )
    else:
        spec, raw, resolved, _record = _resolve_saved_marked_tail_inputs(saved, require_marking=False)
    if (spec.model_name != "金庫型" or not spec.is_tail or
        (spec.thickness, spec.frame_width, spec.fold_left,
         spec.fold_right, spec.fold_top) != (2., 25., 15., 15., 16.)):
        raise ValueError("V_D4_TRIAL_UNSUPPORTED_SOURCE_PROFILE")
    first = validate_operator_tail_lower_v_first_bends(
        saved.get(TAIL_LOWER_V_FIRST_BENDS_KEY), spec=spec, render_data=raw,
    )
    if first not in ("x", "y"):
        raise ValueError("V_D4_TRIAL_EXPLICIT_SAME_AXIS_FIRST_BENDS_REQUIRED")
    flat, _ = build_tail_d4_check_from_original(
        spec, original_render_data=raw, resolved_render_data=resolved,
        factory_square_marking=_record,
    )
    if live_trial:
        from .operator_tail_v_saved_2d_source import _project_current_factory_square_ink
        # Scope this to the trial scene. The actual tagged Factory square is
        # ink, or is absent; never silently cut the old marking as a hole.
        flat = _project_current_factory_square_ink(flat, required=False)
    marks = tuple(p for p in flat.result_scene.primitives
                  if getattr(p, "semantic_id", None) == VAULT_TAIL_FACTORY_SQUARE_ID)
    stock = material_polygon_from_final_scene(flat.result_scene)
    if _record is not None or (live_trial and marks):
        if len(marks) != 1 or marks[0].layer != "MARKING":
            raise ValueError("V_D4_TRIAL_SQUARE_MARKING_SOURCE_REQUIRED")
        ink = marks[0]
        if not stock.covers(Polygon([(p.x, p.y) for p in ink.points])):
            raise ValueError("V_D4_TRIAL_MARKING_NOT_ON_MATERIAL")
    elif any(p.layer != "CUTTING" for p in marks):
        raise ValueError("V_D4_TRIAL_UNCONFIRMED_FACTORY_SQUARE_MARKING")
    proof = project_tail_d4_source_keyed_t_check(flat, first_axis=first)
    if proof.manufacturing_approved or proof.bad_incidence_edges or proof.bad_winding_edges:
        raise ValueError("V_D4_TRIAL_SOURCE_SHELL_REJECTED")

    # The CHECK display may paint reference lines through the Ø4 void.
    # Manufacture only surviving portions of the ORIGINAL finite BEND,
    # not a line extended by the preview. Re-use the existing source
    # clipping and 20/50 marking owner; no new bending formula.
    cut_and_ink = tuple(p for p in flat.result_scene.primitives
                        if p.layer in ("CUTTING", "MARKING"))
    if any(p.layer not in ("CUTTING", "MARKING", "BEND", "CHECK")
           for p in flat.result_scene.primitives):
        raise ValueError("V_D4_TRIAL_UNSUPPORTED_SOURCE_ENTITY")
    bends = []
    marks = []
    options = saved[TAIL_LOWER_V_FIRST_BENDS_KEY]
    lower = {tuple(tuple(q) for q in options[c][a])
             for c in ("bottom_left", "bottom_right") for a in ("x", "y")}
    found = set()
    for p in raw.scene.primitives:
        if p.layer != "BEND":
            continue
        if not isinstance(p, LinePrimitive):
            raise ValueError("V_D4_TRIAL_NONLINE_BEND")
        key = tuple(sorted(((p.p1.x, p.p1.y), (p.p2.x, p.p2.y))))
        spans = _real_bend_survival_segments(p, stock)
        if not spans:
            raise ValueError("V_D4_TRIAL_BEND_NO_MATERIAL")
        for segment in spans:
            a, b = segment.coords[0], segment.coords[-1]
            line = LinePrimitive(Vec2(*a), Vec2(*b), "BEND")
            bends.append(line)
            if key in lower:
                for mark in project_v_miter_bend_markings(line):
                    witness = LineString(((mark.p1.x, mark.p1.y), (mark.p2.x, mark.p2.y)))
                    if witness.difference(stock.buffer(1e-7)).length > 1e-7:
                        raise ValueError("V_D4_TRIAL_MARKING_OUTSIDE_STOCK")
                    marks.append(mark)
                found.add(key)
    if found != lower or not marks:
        raise ValueError("V_D4_TRIAL_LOWER_BEND_SOURCE_MISSING")
    trial = DrawingScene(cut_and_ink + tuple(bends) + tuple(marks))
    if len(set(trial.primitives)) != len(trial.primitives):
        raise ValueError("V_D4_TRIAL_DUPLICATE_ENTITIES")
    return spec, first, PartRenderData(
        scene=trial, material=stock, fold_guides=fold_guides_from_final_scene(trial),
        metadata={"tail_lower_v_preview_only": True, "direct_dxf_eligible": False},
    )


def save_saved_tail_d4_trial_dxf(project_path, expected_committed_snapshot,
                                  output_path, *, expected_source_sha256,
                                  confirmed, pre_commit_guard):
    """Explicitly confirmed, source-bound ONE piece trial, never production.

    Unlike the existing exact W400 first article, this consumes an actual
    saved source and verifies the D4 variant; its confirmed ink is retained. Existing normal DXF,
    review, W400 first-article and CHECK guards are not relaxed.
    """
    from .operator_tail_v_saved_2d_source import (
        _saved_snapshot, _typed_snapshot,
    )
    if confirmed is not True or not callable(pre_commit_guard):
        raise ValueError("V_D4_TRIAL_CONFIRMATION_AND_SOURCE_GUARD_REQUIRED")
    target = _validate_d4_trial_target(output_path)
    source = Path(project_path)
    raw = source.read_bytes()
    saved = _saved_snapshot(raw, expected_source_sha256, expected_committed_snapshot)
    receipt = _typed_snapshot(saved)

    def verify_source():
        pre_commit_guard()
        if source.read_bytes() != raw or _typed_snapshot(expected_committed_snapshot) != receipt:
            raise ValueError("V_D4_TRIAL_SOURCE_CHANGED")

    verify_source()
    spec, first, part = _saved_d4_trial_render(saved)
    return _publish_d4_trial(spec, first, part, target, verify_source=verify_source,
                             source_label="project", source_sha256=expected_source_sha256)


def _validate_d4_trial_target(output_path):
    target = Path(output_path)
    if target.suffix.lower() != ".dxf" or not target.stem.endswith(_TRIAL_SUFFIX):
        raise ValueError("V_D4_TRIAL_FILENAME_REQUIRED")
    if target.exists():
        raise FileExistsError(str(target))
    return target


def save_live_tail_d4_trial_dxf(snapshot, flags, output_path, *,
                                live_dimensions, draw_stock, group_mode,
                                confirmed, pre_commit_guard):
    """Export one explicitly selected live trial, with no project-file requirement.

    Reconstruct only canonical Factory/D4 source and current physical marks.
    Neither the detached first-fold witnesses nor the snapshot hash is a
    manufacturing certificate, a new marking receipt, or a saved project.
    """
    from copy import deepcopy
    from .operator_tail_v_saved_2d_source import _typed_snapshot

    if confirmed is not True or not callable(pre_commit_guard):
        raise ValueError("V_D4_TRIAL_CONFIRMATION_AND_SOURCE_GUARD_REQUIRED")
    target = _validate_d4_trial_target(output_path)
    original = deepcopy(snapshot)
    receipt = _typed_snapshot(original)
    dimensions = deepcopy(live_dimensions)
    flag_witness = deepcopy(flags)
    if not requires_tail_v_first_article_confirmation(
            original, flag_witness, draw_stock=draw_stock, group_mode=group_mode):
        raise ValueError("V_D4_TRIAL_SCOPE_REQUIRED")
    source_sha256 = sha256(receipt.encode("utf-8")).hexdigest()

    def verify_source():
        pre_commit_guard()
        if (_typed_snapshot(snapshot) != receipt
                or _typed_snapshot(live_dimensions) != _typed_snapshot(dimensions)
                or _typed_snapshot(flags) != _typed_snapshot(flag_witness)):
            raise ValueError("V_D4_TRIAL_SOURCE_CHANGED")

    verify_source()
    spec, first, part = _saved_d4_trial_render(
        original, live_trial=True, live_dimensions=dimensions,
    )
    return _publish_d4_trial(spec, first, part, target, verify_source=verify_source,
                             source_label="live snapshot", source_sha256=source_sha256)


def _publish_d4_trial(spec, first, part, target, *, verify_source, source_label, source_sha256):
    from tempfile import TemporaryDirectory
    import ezdxf
    from .operator_tail_v_saved_2d_source import _strict_stroke_inventory
    from .dxf_acceptance import verify_saved_part_render_data_dxf
    from .manufacturing_contracts import manufacturing_fingerprint
    from .sheetmetal_geometry_core import Vec2
    physical = part.scene
    scene_hash = manufacturing_fingerprint(tuple(physical.primitives))
    minx, _, _, maxy = part.material.bounds
    caution = TextPrimitive(
        text=(_TRIAL_LABEL + "\\P"
              f"W{spec.width:g} H{spec.height:g} D{spec.depth:g} FW{spec.frame_width:g} T{spec.thickness:g} mm; "
              f"first {first.upper()}/{first.upper()}; D4 relief diameter 4 mm"
              "\\Psharp no R/BA model; T/R1/R2/BA1/BA2/relief and gap NOT MEASURED"
              f"\\P{source_label} SHA256 {source_sha256}"
              f"\\Pscene SHA256 {scene_hash}"),
        insert=Vec2(float(minx), float(maxy)+12.), layer="CHECK",
        char_height=5., attachment_point=1, color=1,
        semantic_id="TAIL_D4_TRIAL_UNCERTIFIED",
    )
    scene = DrawingScene(tuple(physical.primitives) + (caution,))
    trial = replace(part, scene=scene)
    verify_source()
    if not target.parent.is_dir():
        raise ValueError("V_D4_TRIAL_DIRECTORY_REQUIRED")
    with TemporaryDirectory(prefix=".whd-tail-trial-", dir=target.parent) as stage:
        staged = Path(stage) / target.name
        save_scene_dxf(staged, scene)
        seal = verified_dxf_content_digest(staged)
        doc = ezdxf.readfile(staged)
        if doc.header.get("$INSUNITS") != 4 or doc.audit().errors:
            raise ValueError("V_D4_TRIAL_DXF_AUDIT_FAILED")
        labels = list(doc.modelspace().query('MTEXT[layer=="CHECK"]'))
        if len(labels) != 1 or labels[0].text != caution.text:
            raise ValueError("V_D4_TRIAL_LABEL_CHANGED")
        label = labels[0]
        if (label.dxf.insert.x, label.dxf.insert.y) != (caution.insert.x, caution.insert.y):
            raise ValueError("V_D4_TRIAL_LABEL_CHANGED")
        # Strict shared original-review entity inventory, excluding only
        # the independently verified trial annotation in the in-memory doc.
        doc.modelspace().delete_entity(label)
        _strict_stroke_inventory(physical, doc)
        _verify_staged_trial_marks(scene, staged)
        acceptance = verify_saved_part_render_data_dxf(trial, staged, verify_all_marking_circles=True)
        if not acceptance.ok:
            raise ValueError("V_D4_TRIAL_DXF_READBACK_CHANGED:" +
                             ",".join(row.code for row in acceptance.issues))
        publish_staged_project_dxf_files(
            stage, target.parent, (target.name,), pre_commit_guard=verify_source,
            verified_byte_seals={target.name:seal}, overwrite=False,
        )
    return str(target)
