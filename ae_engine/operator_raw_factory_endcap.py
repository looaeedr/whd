"""Build the selected original Factory EndCap from one operator-input capture.

This projection is not a manufacturing authorization or a persisted physical
owner. It accepts operator inputs, never a prebuilt PartSpec/render or a cache
fingerprint. The live adapter is responsible for collecting the selected role
and its fields in one synchronous capture.
"""
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass

from .cabinet_types.policy import canonical_family_name
from .contracts import EndCapPartSpec, ManufacturingContext
from .manufacturing_render_data import PartRenderData


@dataclass(frozen=True)
class OperatorRawFactoryEndCapSource:
    part_key: str
    part_spec: EndCapPartSpec
    render_data: PartRenderData


def project_operator_raw_factory_endcap_source(operator_inputs):
    """Return the raw Factory spec and its render built together, never committed relief.

    The input is a detached selected-part operator payload, not proof that an
    arbitrary external caller captured a live UI. This operation rebuilds
    geometry from inputs; it neither issues an owner token nor accepts one.
    """
    from . import manufacturing_api as api

    if not isinstance(operator_inputs, Mapping):
        raise ValueError("RAW_FACTORY_OPERATOR_INPUT_REQUIRED")
    data = deepcopy(dict(operator_inputs))
    if any(key in data for key in (
        "part_spec", "render_data", "committed_render_data", "resolved_assembly_relief_cuts",
        "source_uv", "outward_normals", "sign",
    )):
        raise ValueError("RAW_FACTORY_DERIVED_SOURCE_FORBIDDEN")
    key = data.get("active_part")
    if key not in ("head", "tail"):
        raise ValueError("RAW_FACTORY_SELECTED_ENDCAP_REQUIRED")
    presence = data.get("existing_parts")
    if not isinstance(presence, (list, tuple)) or presence.count(key) != 1:
        raise ValueError("RAW_FACTORY_SELECTED_ENDCAP_NOT_PRESENT")
    if canonical_family_name(data) != "金庫型":
        raise ValueError("RAW_FACTORY_VAULT_REQUIRED")
    if (api.normalize_operator_tail_lower_v_choice(data.get("tail_lower_v_choice")) != "original"
            or api.normalize_operator_v_miter_gui_choices(data.get("v_miter_gui_check_corners"))):
        raise ValueError("RAW_FACTORY_ORIGINAL_MODE_REQUIRED")
    if data.get("_manufacturing_profile_readback_error"):
        raise ValueError("RAW_FACTORY_FOLD_SOURCE_INVALID")
    required = ("w", "h", "d", "t", "fw", "yl1", "yr1", "ytop1", "ybottom1", "zl1", "zr1",
                "fold_profiles", "box_body_profile", "box_body_structure", "corner_state", "features",
                "endcap_bottom_wrap", "assembly_joints")
    missing = [name for name in required if name not in data or data[name] is None]
    if missing:
        raise ValueError("RAW_FACTORY_OPERATOR_INPUT_MISSING:" + ",".join(missing))
    folds = data["fold_profiles"]
    body = data["box_body_profile"]
    structure = data["box_body_structure"]
    if (not isinstance(folds, Mapping)
            or any(not isinstance(folds.get(axis), (list, tuple)) or not folds[axis] for axis in ("X", "Y"))
            or not isinstance(body, (list, tuple)) or not body
            or not isinstance(structure, Mapping) or not structure
            or not isinstance(data["assembly_joints"], (list, tuple))
            or not isinstance(data["features"], (list, tuple))):
        raise ValueError("RAW_FACTORY_OPERATOR_SOURCE_INCOMPLETE")
    (data, selected, w, h, d, t, fw, model, unknown, corners,
     features, _face_features, _door_cell, _base_cell) = api.resolve_fold_designer_payload_topology(key, data)
    if unknown or selected != key:
        raise ValueError("RAW_FACTORY_VAULT_REQUIRED")
    policy = api.resolve_operator_fold_designer_payload_corner_policy(
        corners, key, fw, unknown=unknown, family_source=data,
        thickness=t, structure_state=structure,
    )
    if policy is None:
        raise ValueError("RAW_FACTORY_CORNER_SOURCE_REQUIRED")
    values = {"w": w, "h": h, "d": d, "t": t, "fw": fw,
              **api.resolve_fold_designer_legacy_numeric_settings(data, part_name=key)}
    # The original Factory builder owns Fold, Family, and formed Body FW.
    # Never resolve committed cuts, or strip them from a committed spec.
    spec = api.build_endcap_operator_part_spec(
        values, model_name=model, is_tail=key == "tail", holes=features,
        corner_policy=policy, fold_profiles=folds,
        box_body_fold_profile=body, box_body_structure_state=structure,
        endcap_bottom_wrap_state=data["endcap_bottom_wrap"],
        assembly_joints=data["assembly_joints"],
        resolved_assembly_relief_cuts=(),
    )
    render = api.build_operator_part_render_data(spec, ManufacturingContext(draw_stock=False))
    return OperatorRawFactoryEndCapSource(key, spec, render)
