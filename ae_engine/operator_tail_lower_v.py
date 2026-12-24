# -*- coding: utf-8 -*-
"""#3317 single-source, preview-only lower bilateral V for verified Vault Tail.

The physical source is the current PartSpec and actual CUTTING/BEND; the
former 522 x 233 mm / T2 example is a regression case, NEVER a whitelist. Existing
upper folds and holes are regenerated from the same original EndCap Factory
scene and remain unchanged. No BA/R is ever synthesized.

This GUI choice is *not* CornerType, a new manufacturing capability, or a
machine-ready DXF. In all other families/sizes, the Engine rejects V.
"""
from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
from typing import Mapping

from .sheetmetal_geometry_core import GeometryError
from .operator_tail_lower_v_first_bends import (
    TAIL_LOWER_V_FIRST_BENDS_KEY,
    validate_operator_tail_lower_v_first_bends,
)
from .manufacturing_render_data import (
    PartRenderData, fold_guides_from_final_scene,
    material_polygon_from_final_scene,
)

TAIL_LOWER_V_SNAPSHOT_KEY = "tail_lower_v_choice"
TAIL_LOWER_V_SQUARE_MARKING_KEY = "tail_lower_v_factory_square_marking"
TAIL_LOWER_V_ORIGINAL = "original"
TAIL_LOWER_V_V90 = "v90"
TAIL_LOWER_V_UNSUPPORTED = "此板件的實際 CUTTING、有限 BEND、折邊歸屬或原孔不符合雙 V 求解；請核對幾何原因，不以尺寸／板件名稱限制"


def project_operator_tail_v_marking_snapshot_source(stored):
    """Carry only a valid committed marking record alongside an active V."""
    if TAIL_LOWER_V_SQUARE_MARKING_KEY not in stored:
        return {}
    if normalize_operator_tail_lower_v_choice(stored.get(TAIL_LOWER_V_SNAPSHOT_KEY)) != TAIL_LOWER_V_V90:
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_ACTIVE_V_REQUIRED")
    return {TAIL_LOWER_V_SQUARE_MARKING_KEY: validate_tail_v_square_marking_record(
        stored[TAIL_LOWER_V_SQUARE_MARKING_KEY]
    )}


def normalize_operator_tail_lower_v_choice(raw) -> str:
    """Strict Engine project/GUI decoder; old projects stay unchanged."""
    if raw is None or raw == TAIL_LOWER_V_ORIGINAL:
        return TAIL_LOWER_V_ORIGINAL
    if type(raw) is str and raw == TAIL_LOWER_V_V90:
        return TAIL_LOWER_V_V90
    raise ValueError("下方左右截角只接受原樣／V 型；未知專案值不可默默套用")


def project_operator_tail_lower_v_snapshot_source(stored):
    """Detach exactly the persisted operator V inputs, never computed geometry.

    Both Main's new-Designer hydration and its Save projection use this owner.
    Real first-fold geometry and marking digest remain checked during replay.
    """
    source = {}
    choice = normalize_operator_tail_lower_v_choice(stored.get(TAIL_LOWER_V_SNAPSHOT_KEY))
    if choice == TAIL_LOWER_V_V90:
        source[TAIL_LOWER_V_SNAPSHOT_KEY] = choice
    if TAIL_LOWER_V_FIRST_BENDS_KEY in stored:
        if choice != TAIL_LOWER_V_V90:
            raise ValueError("V_MITER_FIRST_BEND_REQUIRES_SAVED_V_CHOICE")
        from .operator_tail_lower_v_first_bends import project_operator_tail_lower_v_first_bend_status
        project_operator_tail_lower_v_first_bend_status(stored)
        source[TAIL_LOWER_V_FIRST_BENDS_KEY] = deepcopy(stored[TAIL_LOWER_V_FIRST_BENDS_KEY])
    source.update(project_operator_tail_v_marking_snapshot_source(stored))
    return source


def _validated_spec(spec):
    from .contracts import EndCapPartSpec
    if not isinstance(spec, EndCapPartSpec):
        raise ValueError("V_MITER_LOWER_REQUIRES_PHYSICAL_ENDCAP_SOURCE")
    values=("width","depth","thickness","frame_width",
            "fold_left","fold_right","fold_top","fold_bottom")
    import math
    if any(
        type(getattr(spec,key,None)) not in (int,float)
        or not math.isfinite(getattr(spec,key))
        or getattr(spec,key)<=0 for key in values
    ):
        raise ValueError("V_MITER_LOWER_PHYSICAL_DIMENSIONS_INVALID")
    return spec


def project_operator_tail_lower_v_settings(snapshot: Mapping, *, context: str):
    """Return data ONLY for the existing Vault Tail corner group."""
    source=dict(snapshot or {})
    if str(context)!="tail" or source.get("model") not in ("金庫型","VAULT"):
        return None
    return {
        "square_marking_recorded": TAIL_LOWER_V_SQUARE_MARKING_KEY in source,
        "choice": normalize_operator_tail_lower_v_choice(
            source.get(TAIL_LOWER_V_SNAPSHOT_KEY)
        ),
        "labels": ("原樣","V 型"),
        "label": "下方左右截角",
    }


def commit_operator_tail_lower_v_choice(
    source: Mapping, choice, *, tail_scene_values: Mapping,
) -> dict:
    """Validate *live* physical source before accepting a V UI selection.

    GUI forwards values; all production identity/number rules stay in Engine.
    Failure is atomic: return no modified source and tell operator unsupported.
    """
    value=normalize_operator_tail_lower_v_choice(choice)
    result=dict(source or {})
    if value==TAIL_LOWER_V_V90:
        raw=dict(tail_scene_values or {})
        import math
        req=("w","d","t","fw","yl1","yr1","ytop1","ybottom1")
        try:
            acceptable=all(
                type(raw[key]) in (int,float) and
                math.isfinite(raw[key]) and raw[key]>0
                for key in req
            )
        except (KeyError,ValueError,TypeError,OverflowError):
            acceptable=False
        if not acceptable:
            raise ValueError("V_MITER_LOWER_MISSING_OR_INVALID_PHYSICAL_FOLD_SOURCE")
        result[TAIL_LOWER_V_SNAPSHOT_KEY]=value
    else:
        # Removing the OPTIONAL key exactly restores pre-feature project
        # semantics (and keeps legacy projects byte-identical where possible).
        result.pop(TAIL_LOWER_V_SNAPSHOT_KEY,None)
        result.pop(TAIL_LOWER_V_FIRST_BENDS_KEY,None)
        result.pop(TAIL_LOWER_V_SQUARE_MARKING_KEY,None)
    return result


def validate_tail_v_square_marking_record(record):
    from string import hexdigits
    if (not isinstance(record, Mapping)
            or set(record) != {"version", "source_sha256"}
            or type(record["version"]) is not int or record["version"] != 1
            or type(record["source_sha256"]) is not str
            or len(record["source_sha256"]) != 64
            or any(c not in hexdigits.lower() for c in record["source_sha256"])):
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_RECORD_INVALID")
    return dict(record)


def _project_operator_tail_lower_v_flat(
    spec, render_data, *, choice, resolved_render_data, preserve_finite_bends=False,
):
    """Resolve the 2D cuts once, including independent authored features."""
    if normalize_operator_tail_lower_v_choice(choice)!=TAIL_LOWER_V_V90:
        raise ValueError("原樣模式不得建立額外 V 預覽")
    spec=_validated_spec(spec)
    from .ae_endcap import _build_end_cap_scene
    from .v_miter_tail_user_image_source import (
        project_tail_illustrated_side_v90_flat,
    )

    if render_data is None:
        # Headless compatibility only. The GUI MUST forward its exact
        # canonical physical FinalScene, including original authored holes.
        scene=_build_end_cap_scene(
            w=spec.width,d=spec.depth,t=spec.thickness,
            fw=spec.frame_width,yl1=spec.fold_left,yr1=spec.fold_right,
            ytop1=spec.fold_top,ybottom1=spec.fold_bottom,
            is_tail=bool(spec.is_tail),model_name=spec.model_name,
        )
        base=PartRenderData(
            scene=scene,material=material_polygon_from_final_scene(scene),
            fold_guides=fold_guides_from_final_scene(scene),
            metadata={"source":"WHD_ACTUAL_FACTORY_SOURCE"},
        )
    elif not isinstance(render_data,PartRenderData):
        raise ValueError("V_MITER_LOWER_ACTUAL_RENDER_SOURCE_REQUIRED")
    else:
        base=render_data
    flat=project_tail_illustrated_side_v90_flat(
        spec, base, preserve_finite_bends=preserve_finite_bends,
    )
    unmodified_v_source=flat
    preserved_relief=()
    if resolved_render_data is not None:
        from .v_miter_tail_relief_replay import (
            replay_independent_lower_v_relief,
        )
        flat,preserved_relief=replay_independent_lower_v_relief(
            flat,original_render=base,resolved_render=resolved_render_data,
        )
    inherited = resolved_render_data if resolved_render_data is not None else base
    metadata = {
        **dict(inherited.metadata or {}),
        "tail_lower_v_independent_relief_replayed": flat is not unmodified_v_source,
        "tail_lower_v_independent_relief_source_count": (
            len(preserved_relief) + (1 if flat is not unmodified_v_source else 0)
        ),
        "source": "WHD_ACTUAL_FACTORY_CUTTING_AND_FINITE_BEND",
        "tail_lower_v_choice": "v90",
        "tail_lower_v_preview_only": True,
        "tail_lower_v_physical_t": float(spec.thickness),
    }
    return base, flat, metadata


def project_operator_tail_lower_v_2d_render(
    spec, render_data, *, choice: str, resolved_render_data=None,
    confirmed_factory_square_marking: bool = False,
):
    """Exact 2D V cuts from the current sheet, without a fold-mesh dependency.

    Original holes and markings are preserved. This stage does not grant
    manufacturing approval or supply a substitute 3D mesh.
    """
    if not isinstance(render_data, PartRenderData):
        raise ValueError("V_MITER_LOWER_ACTUAL_RENDER_SOURCE_REQUIRED")
    _base, flat, metadata = _project_operator_tail_lower_v_flat(
        spec, render_data, choice=choice, resolved_render_data=resolved_render_data,
        preserve_finite_bends=True,
    )
    scene = flat.result_scene
    if type(confirmed_factory_square_marking) is not bool:
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_CONFIRMATION_REQUIRED")
    if confirmed_factory_square_marking:
        scene = _confirmed_factory_square_marking(scene)
    return PartRenderData(
        scene=scene,
        material=material_polygon_from_final_scene(scene),
        fold_guides=fold_guides_from_final_scene(scene),
        metadata={**metadata, "tail_lower_v_2d_only": True},
        unfolded_topology=None,
    )


def _confirmed_factory_square_marking(scene):
    from dataclasses import replace
    from shapely.geometry import Polygon
    from .sheetmetal_features import VAULT_TAIL_FACTORY_SQUARE_ID
    from .sheetmetal_drawing import DrawingScene, PolylinePrimitive

    matches = tuple(p for p in scene.primitives
                    if getattr(p, "semantic_id", None) == VAULT_TAIL_FACTORY_SQUARE_ID)
    if (len(matches) != 1 or not isinstance(matches[0], PolylinePrimitive)
            or not matches[0].closed or matches[0].layer != "CUTTING"):
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_SOURCE_REQUIRED")
    source = matches[0]
    mark = replace(source, layer="MARKING", color=211)
    result = DrawingScene(tuple(mark if p is source else p for p in scene.primitives))
    region = Polygon([(q.x, q.y) for q in mark.points])
    if not region.is_valid or not material_polygon_from_final_scene(result).covers(region):
        raise ValueError("V_MITER_FACTORY_SQUARE_MARKING_NOT_ON_INTACT_MATERIAL")
    return result


def project_operator_tail_lower_v_preview_render(
    spec, render_data=None, *, choice: str, resolved_render_data=None,
    first_bends=None, confirmed_factory_square_marking=False,
):
    """Fold the same verified 2D Factory source, including inherited features."""
    from .v_miter_tail_full_t_no_ba import project_tail_v90_full_t_no_ba

    base, flat, metadata = _project_operator_tail_lower_v_flat(
        spec, render_data, choice=choice, resolved_render_data=resolved_render_data,
        preserve_finite_bends=True,
    )
    selected_first_axis = validate_operator_tail_lower_v_first_bends(
        first_bends, spec=spec, render_data=base,
    )
    # The original x-first preview remains a NOMINAL visual until an
    # operator has selected the actual finite BEND for BOTH corners.
    # Neither a name nor a saved CHECK-only corner field is an order choice.
    solid=project_tail_v90_full_t_no_ba(
        flat,first_axis=selected_first_axis or "x",
        confirmed_factory_square_marking=confirmed_factory_square_marking,
    )
    stage=None
    if selected_first_axis is not None:
        from .v_miter_tail_no_ba_sequential import (
            project_tail_v90_no_ba_sequential_check,
        )
        stage=project_tail_v90_no_ba_sequential_check(
            flat,first_axis=selected_first_axis,
        )
        # Its legacy sequential CHECK triangulation is outer-only. The
        # physical first-stage preview must instead transform the SAME
        # hole-preserving source triangles used by the full-T final mesh.
        from .v_miter_tail_no_ba_sequential import _stages, stations_from_real_flat
        real_stations=stations_from_real_flat(flat)
        first_surface=tuple(
            tuple(_stages(uv,selected_first_axis,real_stations)[0] for uv in tri)
            for tri in solid.source_triangles
        )
    if solid.manufacturing_approved:
        raise GeometryError("V_MITER_LOWER_PREVIEW_UNEXPECTED_EXPORT_APPROVAL")
    # Same confirmed flat source, actual finite upper shelf and original
    # T-thick sharp miter: represent the retained wings in their original
    # plane. The lower UV/source diagnostics continue to refer to the
    # original indexed solver, not to remeshed nominal envelope triangles.
    from .v_miter_tail_upper_sharp_retention import nominal_upper_retention_shell
    try:
        formed, retention_regions = nominal_upper_retention_shell(flat, solid=solid)
    except GeometryError as exc:
        raise GeometryError("封尾上方留肉名義成形驗證失敗，未套用未驗證的3D結果；原2D來源不變") from exc
    # Canonical assembly Joint owner, not a local mesh bounding-box guess.
    from .assembly_joint import edge_relation_for_part
    joint_source = {"model": spec.model_name, "assembly_joints": spec.assembly_joints}
    relations = tuple(
        (edge, edge_relation_for_part(joint_source, "tail", edge))
        for edge in ("TOP", "BOTTOM", "LEFT", "RIGHT")
    )
    mating = tuple((edge, relation.value if relation is not None else None)
                   for edge, relation in relations)
    return PartRenderData(
        scene=solid.source_scene,
        material=solid.source_material_with_holes,
        fold_guides=fold_guides_from_final_scene(solid.source_scene),
        metadata={
            **metadata,
            "tail_lower_v_full_t_mesh": formed,
            "tail_lower_v_nominal_upper_retention_regions": retention_regions,
            "tail_lower_v_nominal_upper_retention_status": "SAME_SHEET_NOMINAL_SHARP_UNION_ONLY",
            "tail_lower_v_nominal_mating_edges": mating,
            "tail_lower_v_nominal_formed_outer_mm":solid.formed_outer_extents_xyz_mm,
            "tail_lower_v_no_ba":True,
            "tail_lower_v_nominal_first_stage_unmarked_crease_segments_uv":solid.nominal_first_stage_unmarked_crease_segments_uv,
            "tail_lower_v_nominal_final_unmarked_crease_segments_uv":solid.nominal_final_unmarked_crease_segments_uv,
            "tail_lower_v_nominal_second_off_axis_segments_uv":solid.nominal_second_off_axis_segments_uv,
            "tail_lower_v_nominal_first_edge_max_error_mm":solid.nominal_first_edge_max_error_mm,
            "tail_lower_v_nominal_inside_edge_max_error_mm":solid.nominal_inside_edge_max_error_mm,
            "tail_lower_v_first_fold_basis": (
                "OPERATOR_SELECTED_PHYSICAL_BEND" if stage is not None
                else "NOMINAL_UNSELECTED_PREVIEW"
            ),
            "tail_lower_v_operator_first_axis":selected_first_axis,
            "tail_lower_v_operator_first_stage_triangles":(
                first_surface if stage is not None else None
            ),
            "tail_lower_v_operator_midpoint_tracks":(
                stage.midpoint_tracks if stage is not None else None
            ),
            "tail_lower_v_operator_first_stage_kind":(
                "SAME_HOLE_PRESERVING_SOURCE_INSIDE_SURFACE"
                if stage is not None else None
            ),
            "tail_lower_v_operator_first_source_bends":(
                first_bends if stage is not None else None
            ),
        },
        unfolded_topology=None,
    )


def tail_lower_v_preview_mesh(render_data):
    meta=getattr(render_data,"metadata",{}) or {}
    if meta.get("tail_lower_v_choice")!="v90" or meta.get("tail_lower_v_preview_only") is not True:
        return None
    if meta.get("tail_lower_v_2d_only") is True:
        raise GeometryError("V_MITER_LOWER_2D_SOURCE_HAS_NO_FOLDED_MESH")
    rows=meta.get("tail_lower_v_full_t_mesh")
    if not isinstance(rows,tuple) or not rows:
        raise GeometryError("V_MITER_LOWER_GUI_PREVIEW_T_MESH_MISSING")
    return rows


def reject_tail_lower_v_preview_for_dxf(render_data):
    if (getattr(render_data,"metadata",{}) or {}).get("tail_lower_v_preview_only"):
        raise ValueError("V 型下方左右截角尚未核准加工 DXF；只能預覽 2D／3D")



def tail_lower_v_first_stage_mesh(render_data):
    """Only a verified operator first-fold stage, never the nominal preview."""
    meta=getattr(render_data,"metadata",{}) or {}
    if (meta.get("tail_lower_v_first_fold_basis")
            != "OPERATOR_SELECTED_PHYSICAL_BEND"):
        return None
    rows=meta.get("tail_lower_v_operator_first_stage_triangles")
    if not isinstance(rows,tuple) or not rows:
        raise GeometryError("V_MITER_OPERATOR_FIRST_STAGE_MESH_MISSING")
    return rows
