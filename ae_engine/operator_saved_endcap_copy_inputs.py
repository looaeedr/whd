"""Prepare explicit saved EndCap inputs for the existing Engine renderer.

No dimensions or folds are derived here. This is not a rendering authorization:
owner records and exact rendered stock remain separately checked by the copy path.
"""
from collections.abc import Mapping
from copy import deepcopy


def select_saved_endcap_copy_inputs(snapshot, selected_part):
    """Project one saved EndCap, never the active tab or neighboring EndCap."""
    if selected_part not in ("head", "tail"):
        raise ValueError("MANUAL_COPY_EXPLICIT_ORDINARY_SOURCE_REQUIRED")
    if not isinstance(snapshot, Mapping):
        raise ValueError("MANUAL_COPY_SAVED_SNAPSHOT_REQUIRED")
    workspace = snapshot.get("workspace", {})
    if not isinstance(workspace, Mapping):
        raise ValueError("MANUAL_COPY_SAVED_WORKSPACE_INVALID")

    def authored(field, *, child=None, default=None):
        data = tuple(doc[field] for doc in (snapshot, workspace) if field in doc)
        if child is not None:
            if any(not isinstance(item, Mapping) for item in data):
                raise ValueError(f"MANUAL_COPY_SAVED_{field.upper()}_INVALID")
            data = tuple(item[child] for item in data if child in item)
        if len(data) == 2 and data[0] != data[1]:
            raise ValueError(f"MANUAL_COPY_SAVED_{field.upper()}_CONFLICT")
        return data[0] if data else default

    presence = authored("existing_parts")
    if not isinstance(presence, (tuple, list)) or presence.count(selected_part) != 1:
        raise ValueError("MANUAL_COPY_SAVED_ENDCAP_NOT_PRESENT")
    profiles = authored("part_profiles", child=selected_part)
    if not isinstance(profiles, Mapping) or any(
        not isinstance(profiles.get(axis), (list, tuple)) or not profiles[axis]
        for axis in ("X", "Y")
    ):
        raise ValueError("MANUAL_COPY_SAVED_ENDCAP_FOLD_REQUIRED")
    body_profile = authored("box_body_profile")
    if not isinstance(body_profile, (list, tuple)) or not body_profile:
        raise ValueError("MANUAL_COPY_SAVED_BOX_FOLD_REQUIRED")
    # Do not let a display artifact stand in for a committed physical source.
    # The canonical renderer is responsible for decoding the authored
    # structure, corner, FW, joint, and relief data; this step supplies them.
    return deepcopy({
        "part_key": selected_part,
        "fold_profiles": {axis: profiles[axis] for axis in ("X", "Y")},
        "box_body_profile": body_profile,
        "saved_inputs": {
            key: value for key, value in snapshot.items() if key != "final_geometry"
        },
    })


def _build_saved_endcap_copy_part_spec(snapshot, part_key):
    """Build selected saved stock from the same Engine owners as the live editor."""
    from . import manufacturing_api as api

    selected = select_saved_endcap_copy_inputs(snapshot, part_key)
    raw = selected["saved_inputs"]
    body = selected["box_body_profile"]
    folds = selected["fold_profiles"]
    vals = dict(raw)
    from .cabinet_types.policy import canonical_family_name
    if canonical_family_name(raw) == "受電箱":
        from .receiving_layout import project_primary_bay_legacy_aliases
        # The committed Bay owns W/H/D; saved Fold cache rows can still
        # describe previous dimensions until the ordinary Open rebuild.
        primary = project_primary_bay_legacy_aliases(raw)
        settings = api.project_manufacturing_scene_settings_overlay(primary, raw.get("settings", {}))
        dimensions = api.normalize_operator_live_box_dimensions(primary)
        vals = api.project_operator_linked_endcap_source_snapshot(primary, settings, dimensions)
        corner_state, _ = api.propose_operator_saved_manual_corner_snapshot(
            api.operator_new_manual_corner_state(("head", "tail", "door")),
            api.operator_new_manual_corner_pair_same_state(("head", "tail", "door")),
            raw.get("corner_state"), raw.get("corner_pair_same"),
            baseline_model=vals["model"], cabinet_family="受電箱",
        )
        # Keep certified restored Corner source and canonical linked Fold
        # projection together, exactly as the existing Open route does.
        vals["corner_state"] = corner_state
        body = api.merge_box_body_fold_profile(body, vals)
        folds = api.build_linked_endcap_xy_fold_profiles(vals, body)[part_key]
    for name in ("w", "h", "d", "t", "fw"):
        vals[name] = api.normalize_operator_source_dimension(vals[name], field=name)
    enclosure_whd = {key: vals[key] for key in ("w", "h", "d")}
    # Save materializes the project's effective settings and box controls at root.
    # Fold readback is authoritative for the selected part dimensions and folds.
    vals.update(api.resolve_endcap_xy_outside_dimensions(folds, vals))
    # Endcap FW follows the saved per-part settings, based on the evaluated
    # Fold readback, exactly as build_scene_payload_for_app selects its FW.
    vals["fw"] = api.resolve_endcap_fw(
        vals, part_key, state=api.normalize_endcap_fw_state(raw),
    )
    structure = raw.get("workspace", {}).get("box_body_structure", raw.get("box_body_structure"))
    if not isinstance(structure, Mapping):
        raise ValueError("MANUAL_COPY_SAVED_BOX_STRUCTURE_REQUIRED")
    authored_structure = structure
    joints = api.project_manufacturing_scene_joint_source(raw)
    vals.update(joints)
    wrap = api.normalize_endcap_bottom_wrap_state(raw)
    structure = api.project_manufacturing_bottom_relief_structure(
        vals, part_key, structure, bottom_wrap_state=wrap,
    )
    vals["box_body_structure"] = structure
    features = tuple((raw.get("part_features") or {}).get(part_key, ()))
    if any(api.is_manual_mark(f) for f in features):
        raise ValueError("PHYSICAL_MARKING_LEGACY_ROLE_MARKS_UNBOUND")
    topology = api.resolve_fold_designer_payload_topology(part_key, vals)
    model, unknown = topology[7:9]
    policy = api.resolve_operator_fold_designer_payload_corner_policy(
        vals.get("corner_state", {}), part_key, vals["fw"],
        unknown=unknown, family_source=vals, thickness=vals["t"],
        structure_state=structure,
    )
    values = {k: vals[k] for k in ("w", "h", "d", "t", "fw")}
    values.update(api.resolve_fold_designer_legacy_numeric_settings(vals, part_name=part_key))
    relief = raw.get("assembly_relief", {})
    cuts = ()
    if api.normalize_operator_settings_boolean(relief.get("enabled", False)):
        relief_values = values
        available = raw.get("existing_parts") or ()
        if (model == "金庫型" and part_key in ("head", "tail") and "box_body" in available
                and api.selected_endcap_marking_request_part_keys(raw, available, part_key)
                == ("box_body", part_key)):
            # The saved assembly witness is signed against the authored cabinet.
            # Keep the endcap's Fold readback dimensions in its actual PartSpec.
            relief_values = {**values, **enclosure_whd}
        cuts = api.resolve_operator_committed_relief_cuts(
            part_key, relief_values, relief_state=relief,
            joint_state=vals, structure_state=authored_structure, cabinet_family=model,
            box_body_profile=body, part_profiles=folds,
        )
    return api.build_endcap_operator_part_spec(
        values, model_name=None if unknown else model, is_tail=part_key == "tail",
        holes=features, corner_policy=policy, fold_profiles=folds,
        resolved_assembly_relief_cuts=cuts, box_body_fold_profile=body,
        box_body_structure_state=structure, endcap_bottom_wrap_state=wrap,
        assembly_joints=vals.get("assembly_joints"), assembly_joint_state=vals,
    )


def resolve_saved_endcap_copy_geometry(snapshot, part_key):
    from . import manufacturing_api as api
    from .contracts import ManufacturingContext

    spec = _build_saved_endcap_copy_part_spec(snapshot, part_key)
    render = api.build_operator_part_render_data(spec, ManufacturingContext(draw_stock=False))
    return api.selected_normal_marking_inventory(part_key, render)


def supports_saved_ordinary_copy_part(snapshot, part_key):
    """Only the existing ordinary exact-source routes admit explicit copying."""
    from .cabinet_types.policy import canonical_family_name
    return part_key in {"head", "tail"} or (
        isinstance(snapshot, Mapping) and part_key in {"door", "base_plate"}
        and canonical_family_name(snapshot) == "\u91d1\u5eab\u578b"
    )

def resolve_saved_ordinary_copy_geometry(snapshot, part_key):
    """Replay one explicit saved ordinary sheet using the canonical PartSpec APIs."""
    from . import manufacturing_api as api
    from .cabinet_types.policy import canonical_family_name
    from .contracts import (
        ManufacturingContext, ResolvedManufacturingGeometry,
        ResolvedManufacturingPart,
    )
    from .physical_part_identity import is_box_body_physical_piece_key

    if part_key in {"head", "tail"}:
        return resolve_saved_endcap_copy_geometry(snapshot, part_key)
    if is_box_body_physical_piece_key(part_key):
        return _resolve_saved_box_body_copy_geometry(snapshot, part_key)
    if not isinstance(snapshot, Mapping) or part_key not in {"door", "base_plate"}:
        raise ValueError("MANUAL_COPY_EXPLICIT_ORDINARY_SOURCE_REQUIRED")
    if canonical_family_name(snapshot) != "\u91d1\u5eab\u578b":
        raise ValueError("MANUAL_COPY_ORDINARY_VAULT_SOURCE_REQUIRED")
    workspace = snapshot.get("workspace", {})
    if not isinstance(workspace, Mapping):
        raise ValueError("MANUAL_COPY_SAVED_WORKSPACE_INVALID")

    def authored(field, default=None, *, child=None):
        vals = [doc[field] for doc in (snapshot, workspace) if field in doc]
        if child is not None:
            if any(not isinstance(row, Mapping) for row in vals):
                raise ValueError(f"MANUAL_COPY_SAVED_{field.upper()}_INVALID")
            vals = [tuple(row[child]) for row in vals if child in row]
        if len(vals) == 2 and vals[0] != vals[1]:
            raise ValueError(f"MANUAL_COPY_SAVED_{field.upper()}_CONFLICT")
        return vals[0] if vals else default

    existing = authored("existing_parts", ())
    if not isinstance(existing, (tuple, list)) or existing.count(part_key) != 1:
        raise ValueError("MANUAL_COPY_SAVED_PHYSICAL_PART_NOT_PRESENT")
    values = deepcopy(dict(snapshot))
    values.update(api.project_manufacturing_scene_settings_overlay(snapshot, snapshot.get("settings", {})))
    values["box_body_structure"] = authored("box_body_structure")
    values["features"] = authored("part_features", (), child=part_key)
    if any(api.is_manual_mark(f) for f in values["features"]):
        raise ValueError("PHYSICAL_MARKING_LEGACY_ROLE_MARKS_UNBOUND")
    data, key, w, h, _d, t, fw, model, unknown, corners, features, _, door_cell, base_cell = (
        api.resolve_fold_designer_payload_topology(part_key, values)
    )
    if door_cell is not None or base_cell is not None or unknown:
        raise ValueError("MANUAL_COPY_ORDINARY_VAULT_SOURCE_REQUIRED")
    policy = api.resolve_operator_fold_designer_payload_corner_policy(
        corners, key, fw, unknown=unknown, family_source=data, thickness=t,
        structure_state=values["box_body_structure"],
    )
    if key == "door":
        numerical = api.resolve_fold_designer_legacy_numeric_settings(data, part_name=key)
        spec = api.build_door_operator_part_spec(
            {"w": w, "h": h, "t": t, "fw": fw, **numerical},
            model_name=model, features=features, corner_policy=policy,
            fold_designer_indicator_source=data,
            nameplate_center_datum_top=data.get("door_nameplate_center_datum_top"),
        )
    else:
        source, policy = api.resolve_fold_designer_base_plate_source(
            key, data, width=w, height=h, thickness=t, frame_width=fw,
            model_name=model, corner_policy=policy,
        )
        spec = api.build_base_plate_operator_part_spec(
            source, features=features, corner_policy=policy,
            box_body_structure_state=values["box_body_structure"],
            box_body_fold_profile=authored("box_body_profile", ()),
        )
    render = api.build_operator_part_render_data(spec, ManufacturingContext(draw_stock=False))
    return api.selected_normal_marking_inventory(key, render)


def _resolve_saved_box_body_copy_geometry(snapshot, part_key):
    """Replay the saved Receiving structural body through its ordinary PartSpec.

    The returned geometry only supports the existing piece owner/marking
    receipt. It does not use the C-divider source adapter or create an export
    capability.
    """
    from collections.abc import Mapping
    from copy import deepcopy
    from . import manufacturing_api as api
    from .cabinet_types.policy import canonical_family_name
    from .contracts import ManufacturingContext, ResolvedManufacturingGeometry, ResolvedManufacturingPart
    from .physical_part_identity import is_box_body_physical_piece_key

    error = "MANUAL_COPY_EXPLICIT_ORDINARY_SOURCE_REQUIRED"
    if (not isinstance(snapshot, Mapping) or not is_box_body_physical_piece_key(part_key)
            or canonical_family_name(snapshot) != "受電箱"):
        raise ValueError(error)
    workspace = snapshot.get("workspace") or {}
    if not isinstance(workspace, Mapping):
        raise ValueError("MANUAL_COPY_SAVED_WORKSPACE_INVALID")

    def authored(field, default=None, *, child=None):
        values = [doc[field] for doc in (snapshot, workspace) if field in doc]
        if child is not None:
            if any(not isinstance(value, Mapping) for value in values):
                raise ValueError(f"MANUAL_COPY_SAVED_{field.upper()}_INVALID")
            values = [
                tuple(value[child]) if isinstance(value.get(child), (tuple, list))
                else value[child]
                for value in values if child in value
            ]
        if len(values) == 2 and values[0] != values[1]:
            raise ValueError(f"MANUAL_COPY_SAVED_{field.upper()}_CONFLICT")
        return values[0] if values else default

    existing = authored("existing_parts", ())
    if not isinstance(existing, (tuple, list)) or existing.count("box_body") != 1:
        raise ValueError("MANUAL_COPY_SAVED_PHYSICAL_PART_NOT_PRESENT")
    structure = authored("box_body_structure")
    fold_profile = authored("box_body_profile")
    if not isinstance(structure, Mapping) or not structure or not isinstance(fold_profile, (tuple, list)) or not fold_profile:
        raise ValueError("MANUAL_COPY_SAVED_BOX_BODY_SOURCE_REQUIRED")
    values = deepcopy(dict(snapshot))
    values.update(api.project_manufacturing_scene_settings_overlay(snapshot, snapshot.get("settings", {})))
    values["box_body_structure"] = structure
    values["fold_profile"] = fold_profile
    values["features"] = authored("part_features", (), child="box_body")
    values["face_features"] = authored("part_face_features", {}, child="box_body")
    data, _key, w, h, depth, thickness, fw, model, unknown, corners, features, face_features, door_cell, base_cell = (
        api.resolve_fold_designer_payload_topology("box_body", values)
    )
    if door_cell is not None or base_cell is not None or unknown:
        raise ValueError("MANUAL_COPY_BOX_BODY_SAVED_SOURCE_UNSUPPORTED")
    numeric = api.resolve_fold_designer_legacy_numeric_settings(data, part_name="box_body")
    policies = {
        key: api.resolve_operator_fold_designer_payload_corner_policy(
            corners, key, fw, unknown=unknown, family_source=data,
            thickness=thickness, structure_state=structure,
        )
        for key in ("head", "tail")
    }
    spec = api.build_box_body_operator_part_spec(
        {"w": w, "h": h, "d": depth, "t": thickness, "fw": fw,
         **{key: numeric[key] for key in ("zl1", "zl2", "zr1", "zr2", "z_comp")}},
        model_name=model, features=features, face_features=face_features,
        head_corner_policy=policies["head"], tail_corner_policy=policies["tail"],
        fold_profile=fold_profile, structure_state=structure,
        source_part_features=authored("part_features", {}), snapshot=data,
        head_ybottom1=numeric["head_ybottom1"], tail_ybottom1=numeric["tail_ybottom1"],
    )
    render = api.build_operator_part_render_data(spec, ManufacturingContext(draw_stock=False))
    return ResolvedManufacturingGeometry((ResolvedManufacturingPart("box_body", render),))
