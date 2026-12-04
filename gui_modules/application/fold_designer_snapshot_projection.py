"""Fold Designer project-snapshot projection seam.

Projection only: authoritative state remains owned by the existing controllers/services.
"""
from collections.abc import Mapping
from copy import deepcopy
import tkinter as tk

from ae_engine import manufacturing_api
from phase6_endcap_semantics import assembly_intent_value, normalize_endcap_bottom_wrap_state
from phase6_settings_center import project_fold_designer_factory_snapshot

def _read_snapshot_numeric_control(
    var, fallback=0.0, *, physical_field=None, fold_field=None,
):
    """Read UI input; physical and Fold sources use only Engine validation."""
    try:
        raw = var.get()
    except (TypeError, ValueError, tk.TclError) as exc:
        if physical_field is not None:
            raise ValueError(
                f"{physical_field.upper()} 實體尺寸來源無法讀取，禁止使用預設值"
            ) from exc
        if fold_field is not None:
            raise ValueError(
                f"{fold_field} 製造來源無法讀取，禁止使用預設值"
            ) from exc
        return float(fallback)
    if physical_field is not None:
        return manufacturing_api.normalize_operator_source_dimension(
            raw, field=physical_field,
        )
    if fold_field is not None:
        accepted = manufacturing_api.normalize_operator_settings_updates(
            {fold_field: fallback}, {fold_field: raw},
        )
        if fold_field not in accepted:
            raise ValueError(f"{fold_field} 製造來源必須是有限數值")
        return accepted[fold_field]
    try:
        return float(raw)
    except (TypeError, ValueError, OverflowError):
        return float(fallback)


def corner_source_scope(host):
    """Runtime custody only: a project load or native family switch retires old sources."""
    return (
        getattr(getattr(host, "project_controller", None), "project_load_epoch", 0),
        getattr(host, "_phase6_corner_family_generation", 0),
    )


def committed_operator_corner_snapshot(host, scope):
    if getattr(host, "_phase6_committed_corner_scope", None) != scope:
        return None
    read = getattr(getattr(host, "project_controller", None), "committed_snapshot", None)
    return read() if callable(read) else None


def current_operator_corner_source(host, model):
    """Use the current Designer or committed Project, never its loaded baseline.

    Main's typed Family draft remains the input when there is no live source
    in the current scope.  Only the public Engine resolves missing saved rows.
    """
    scope = corner_source_scope(host)
    designer = getattr(host, "fold_designer_app", None)
    window = getattr(host, "fold_designer_window", None)
    live = False
    if designer is not None and window is not None:
        try:
            live = (window.winfo_exists()
                    and getattr(designer, "_phase6_corner_source_scope", None) == scope
                    and (getattr(designer, "_phase6_input_snapshot", {}) or {}).get("model") == model)
        except tk.TclError:
            pass
    state = getattr(designer, "_phase6_corner_state", None) if live else None
    receiving = manufacturing_api.receiving_family_supports_back_panel_mode({"model": model})
    preserve_saved_absence = False
    if isinstance(state, Mapping) and (state or receiving):
        pairs = getattr(designer, "_phase6_corner_pair_same", None) or {}
        preserve_saved_absence = receiving
    else:
        designer = None
        committed = committed_operator_corner_snapshot(host, scope)
        if (isinstance(committed, Mapping) and committed.get("model") == model
                and (isinstance(committed.get("corner_state"), Mapping) or receiving)):
            state = committed.get("corner_state") or {}
            pairs = committed.get("corner_pair_same") or {}
            preserve_saved_absence = receiving
        else:
            state = host._serialize_manual_corner_state()
            pairs = host.manual_corner_pair_same
    # A legacy Receiving file without an explicit part must stay that way:
    # Registry defaults can render it, not become a saved-source receipt.
    return (
        deepcopy(dict(state)) if preserve_saved_absence else
        manufacturing_api.project_operator_saved_project_corner_source(
            {"model": model, "corner_state": state},
            tuple((getattr(host, "manual_corner_state", {}) or {}).keys()),
        ),
        deepcopy(dict(pairs or {})),
        designer,
    )


def _snapshot_base_state(self):
    """Project current GUI adapters into the existing Fold Designer snapshot schema."""
    number = _read_snapshot_numeric_control
    defaults = manufacturing_api.project_operator_fold_designer_snapshot_numeric_defaults()

    workspace_active = str(self.workspace_controller.active_part or "").strip()
    # Physical child-sheet identity is Engine policy, never a GUI prefix rule.
    box_body_active_piece = (
        workspace_active
        if manufacturing_api.is_box_body_physical_piece_key(workspace_active)
        else None
    )
    snapshot = {
        "model": self.baseline_var.get().strip(),
        "_runtime_project_path": self.project_controller.project_path,
        "w": number(self.w_var, physical_field="w"),
        "h": number(self.h_var, physical_field="h"),
        "d": number(self.d_var, physical_field="d"),
        "t": number(self.t_var, physical_field="t"),
        "fw": number(self.fw_z_var, physical_field="fw"),
        "zl1": number(self.zl1_var, defaults["zl1"], fold_field="zl1"),
        "zl2": number(self.zl2_var, defaults["zl2"], fold_field="zl2"),
        "zr2": number(self.zr2_var, defaults["zr2"], fold_field="zr2"),
        "zr1": number(self.zr1_var, defaults["zr1"], fold_field="zr1"),
        "yl1": number(self.yl1_var, defaults["yl1"], fold_field="yl1"),
        "yr1": number(self.yr1_var, defaults["yr1"], fold_field="yr1"),
        "ytop1": number(self.ytop1_var, defaults["ytop1"], fold_field="ytop1"),
        "ybottom1": number(self.ybottom1_var, defaults["ybottom1"], fold_field="ybottom1"),
        "door_gap_w": number(self.door_gap_w_var, defaults["door_gap_w"], fold_field="door_gap_w"),
        "door_gap_h": number(self.door_gap_h_var, defaults["door_gap_h"], fold_field="door_gap_h"),
        "door_fold_l": number(self.door_fold_l_var, defaults["door_fold_l"], fold_field="door_fold_l"),
        "door_fold_r": number(self.door_fold_r_var, defaults["door_fold_r"], fold_field="door_fold_r"),
        "door_fold_t": number(self.door_fold_t_var, defaults["door_fold_t"], fold_field="door_fold_t"),
        "door_fold_b": number(self.door_fold_b_var, defaults["door_fold_b"], fold_field="door_fold_b"),
        "base_plate_shrink_top": number(self.base_plate_shrink_top_var, defaults["base_plate_shrink_top"], fold_field="base_plate_shrink_top"),
        "base_plate_shrink_bottom": number(self.base_plate_shrink_bottom_var, defaults["base_plate_shrink_bottom"], fold_field="base_plate_shrink_bottom"),
        "base_plate_shrink_left": number(self.base_plate_shrink_left_var, defaults["base_plate_shrink_left"], fold_field="base_plate_shrink_left"),
        "base_plate_shrink_right": number(self.base_plate_shrink_right_var, defaults["base_plate_shrink_right"], fold_field="base_plate_shrink_right"),
        "base_plate_bend": number(self.base_plate_bend_var, defaults["base_plate_bend"], fold_field="base_plate_bend"),
        "indicator_box_fold": defaults["indicator_box_fold"],
        "indicator_door_fold": defaults["indicator_door_fold"],
        "use_box_distance": manufacturing_api.normalize_operator_settings_boolean(
            self.is_box_dist_var.get()
        ),
        "assembly_type": assembly_intent_value(self._current_box_assembly_type()),
        "endcap_fw": deepcopy(self.endcap_fw_state),
        "endcap_bottom_wrap": deepcopy(getattr(
            self,
            "endcap_bottom_wrap_state",
            normalize_endcap_bottom_wrap_state({"model": self.baseline_var.get()}),
        )),
        "assembly_relief": deepcopy(getattr(self, "assembly_relief_state", {}) or {}),
        "multi_door_enabled": (
            manufacturing_api.normalize_operator_settings_boolean(
                self.multi_door_enabled_var.get()
            ) if hasattr(self, "multi_door_enabled_var") else False
        ),
        "door_layout_scope": str(getattr(self, "door_layout_scope", "main") or "main"),
        "door_handle_edges": deepcopy(getattr(self, "door_layout_handle_edges", {}) or {}),
        "inner_doors": deepcopy(getattr(self, "receiving_inner_doors", []) or []),
        "door_nameplate_center_datum_top": getattr(self, "door_nameplate_center_datum_top", None),
        "door_layout_indicator_states": (
            manufacturing_api.project_operator_door_layout_indicator_snapshot_states(
                getattr(self, "door_layout_indicator_states", {})
            )
        ),
        "door_layout_indicator_box_features": deepcopy(
            getattr(self, "door_layout_indicator_box_features", {}) or {}
        ),
        "door_layout_indicator_door_features": deepcopy(
            getattr(self, "door_layout_indicator_door_features", {}) or {}
        ),
        "box_body_active_piece": box_body_active_piece,
    }
    # Physical Door-grid W/H and topology are normalized by Engine, not by
    # GUI float coercion (which could turn invalid bool into 1 mm).
    door_columns = (
        self.get_door_layout_columns()
        if getattr(self, "door_layout_columns", None) else ()
    )
    snapshot["door_layout_columns"] = (
        manufacturing_api.project_operator_saved_door_layout_columns(door_columns)
    )

    settings = dict(self._collect_main_setting_values())
    snapshot.update({key: value for key, value in settings.items() if key in snapshot})
    # Settings overlays cannot bypass the input validator. Preserve the
    # identical fractional physical source in Snapshot and Settings payload.
    physical_source = manufacturing_api.normalize_operator_source_dimensions(
        snapshot
    )
    # The Settings overlay is a separate input channel. Recheck every Fold,
    # gap and base-plate source with the same public Engine transaction:
    # a later malformed override must not re-enter Save→Reload after the
    # individual Tk control passed validation.
    fold_source = manufacturing_api.normalize_operator_settings_updates(
        defaults, {key: snapshot.get(key) for key in defaults},
    )
    if len(fold_source) != len(defaults):
        missing = next(key for key in defaults if key not in fold_source)
        raise ValueError(f"{missing} 製造來源必須是有限數值")
    for flag in ("use_box_distance", "multi_door_enabled"):
        snapshot[flag] = manufacturing_api.normalize_operator_settings_boolean(
            snapshot[flag]
        )
    snapshot.update(physical_source)
    snapshot.update(fold_source)
    settings.update({
        key: snapshot[key] for key in (*physical_source, *fold_source,
                                     "use_box_distance", "multi_door_enabled")
        if key in settings
    })
    snapshot["settings"] = dict(settings)
    snapshot["v_miter_gui_check_corners"] = (
        manufacturing_api.normalize_operator_v_miter_gui_choices(
            getattr(self, "v_miter_gui_check_corners", {})
        )
    )
    # Uncertified per-corner operator input only, not computed CUTTING.
    # Old projects without this optional map keep the ROUND_R default.
    snapshot["v_miter_gui_relief_modes"] = (
        manufacturing_api.normalize_operator_v_miter_gui_relief_modes(
            getattr(self, "v_miter_gui_relief_modes", {}),
            snapshot["v_miter_gui_check_corners"],
        )
    )
    snapshot["v_miter_gui_first_bend_axes"] = (
        manufacturing_api.normalize_operator_v_miter_gui_first_bend_axes(
            getattr(self, "v_miter_gui_first_bend_axes", {}),
            snapshot["v_miter_gui_check_corners"],
        )
    )
    designer = getattr(self, "fold_designer_app", None)
    baseline_models = self._baseline_model_choices()
    corner_catalog = manufacturing_api.project_operator_corner_selection_catalog(
        snapshot["model"], baseline_models,
    )
    corners, pairs, _ = current_operator_corner_source(self, snapshot["model"])
    snapshot["corner_state"] = corners
    snapshot["corner_pair_same"] = pairs
    snapshot["corner_editable"] = corner_catalog.editable
    snapshot["corner_type_labels"] = dict(corner_catalog.labels)
    snapshot["baseline_models"] = baseline_models
    snapshot["baseline_unknown_value"] = corner_catalog.custom_model_name
    snapshot["factory_defaults"] = project_fold_designer_factory_snapshot()
    stored = (
        getattr(designer, "_phase6_input_snapshot", None)
        or getattr(self, "_phase6_input_snapshot", None)
        or {}
    )
    # Optional #3317 selection survives the host GUI Save -> Reload route.
    # Legacy projects contain no key; never add an "original" default.
    TAIL_LOWER_V_SNAPSHOT_KEY = manufacturing_api.TAIL_LOWER_V_SNAPSHOT_KEY
    if TAIL_LOWER_V_SNAPSHOT_KEY in stored:
        choice=manufacturing_api.normalize_operator_tail_lower_v_choice(
            stored[TAIL_LOWER_V_SNAPSHOT_KEY]
        )
        if choice=="v90":
            snapshot[TAIL_LOWER_V_SNAPSHOT_KEY]=choice
            # #3317 real physical first-fold BENDs are owned by the SAME
            # Designer snapshot as the V choice. Main GUI Save As must
            # preserve both corner identities; the old CHECK-only axis map
            # is unrelated and is never used to reconstruct them.
            first_key=manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY
            if first_key in stored:
                manufacturing_api.project_operator_tail_lower_v_first_bend_status(
                    stored,
                )
                snapshot[first_key]=deepcopy(stored[first_key])
    # Engine alone decides whether this Family owns a physical BasePlate.
    # Only carry a detached *committed* source; never derive a pattern here.
    snapshot.update(manufacturing_api.project_operator_receiving_base_plate_snapshot_source(
        snapshot, stored,
    ))
    return snapshot

def _snapshot_workspace_state(self, snapshot, *, defer_joint_commit=False):
    """Project authoritative WorkspaceController identity/features into snapshot."""
    box_body_profile = self.workspace_controller.box_body_profile()
    if box_body_profile:
        snapshot["box_body_profile"] = [dict(seg) for seg in box_body_profile]

    committed_profiles = self.workspace_controller.part_profiles_snapshot()
    current_existing = self._phase6_current_existing_parts()
    workspace_state = self.workspace_controller.workspace_snapshot()
    presence = manufacturing_api.project_operator_fold_designer_workspace_presence(
        current_existing,
        workspace_state["existing_parts"],
        self.workspace_controller.active_part,
    )
    ordered = list(presence.existing_parts)
    snapshot["existing_parts"] = ordered
    for key in ("active_mode", "quantity", "receiving_quantity_box", "receiving_layout"):
        if key in workspace_state:
            snapshot[key] = deepcopy(workspace_state[key])
    # Engine alone decides whether root Door controls own the sole Receiving Bay.
    bay_layout = manufacturing_api.project_receiving_single_bay_door_controls(snapshot)
    if bay_layout is not None:
        snapshot["receiving_layout"] = bay_layout
    for root_key in (manufacturing_api.ROOT_PHYSICAL_OCCUPANCY_KEY, manufacturing_api.ROOT_MARKING_STORE_KEY):
        if workspace_state.get(root_key):
            snapshot[root_key] = deepcopy(workspace_state[root_key])
        else:
            snapshot.pop(root_key, None)
    custom = workspace_state.get("custom_parts")
    if custom is not None:
        snapshot["custom_parts"] = deepcopy(custom)

    joint_state = manufacturing_api.project_operator_assembly_joint_snapshot(
        getattr(self, "assembly_joint_state", None),
        existing_parts=ordered,
        assembly_type=snapshot["assembly_type"],
    )
    # A standalone workspace readback retains its historical commit behavior.
    # Full project composition defers this effect until every saved field passes.
    if not defer_joint_commit:
        self.assembly_joint_state = joint_state
    snapshot["assembly_joint_schema_version"] = joint_state["assembly_joint_schema_version"]
    snapshot["assembly_joints"] = deepcopy(joint_state["assembly_joints"])

    snapshot["active_part"] = presence.active_part
    _snapshot_part_features(self, snapshot)

    snapshot["part_face_features"] = {
        "box_body": {
            face: list(features)
            for face, features in self.box_body_face_features.items()
        }
    }
    if defer_joint_commit:
        return committed_profiles, joint_state
    return committed_profiles

def _snapshot_part_features(self, snapshot):
    """Save operator Feature stores from one canonical Engine identity projection."""
    snapshot["part_features"] = manufacturing_api.project_fold_designer_snapshot_part_features(
        snapshot,
        getattr(self, "surface_features", None),
        getattr(self, "door_layout_features", None),
    )
    return snapshot


def _snapshot_part_dimensions(self, snapshot):
    """Collect operator inputs; Engine validates Indicator and physical sizes.

    Disabled Indicator controls retain the legacy display-only seed, but an
    enabled malformed group may never be saved as a fabricated (1,) or ().
    No snapshot mutation occurs before both enabled sources are valid.
    """
    # Source flags control the presence of physical Indicator CUTTING.
    # The GUI transports raw operator values; the original Engine validates
    # both before any part-dimension or hole group gets saved.
    box_enabled = manufacturing_api.normalize_operator_settings_boolean(
        self.is_indicator_box_var.get()
    )
    door_enabled = manufacturing_api.normalize_operator_settings_boolean(
        self.is_door_indicator_var.get()
    )

    def read_groups(layer_var, group_vars, *, label):
        try:
            count = manufacturing_api.normalize_fold_designer_indicator_groups(
                (layer_var.get(),)
            )[0]
            raw_groups = [group_vars[i].get() for i in range(count)]
        except Exception as exc:
            raise ValueError(f"{label}層數／組數無效，拒絕保存快照") from exc
        return manufacturing_api.normalize_fold_designer_indicator_groups(
            raw_groups
        )

    groups = (
        read_groups(self.indicator_l_var, self.indicator_layer_g_vars, label="指示燈盒")
        if box_enabled else (1,)
    )
    direct_groups = (
        read_groups(self.door_indicator_l_var,
                    self.door_indicator_layer_g_vars, label="門板指示燈")
        if door_enabled else ()
    )
    dimensions = manufacturing_api.project_fold_designer_snapshot_dimensions(
        snapshot, groups,
    )
    offsets = manufacturing_api.normalize_fold_designer_indicator_offsets(
        self.door_indicator_offset_x, self.door_indicator_offset_y,
    )
    snapshot["indicator_layer_groups"] = list(dimensions.indicator_layer_groups)
    snapshot["door_indicator_groups"] = list(direct_groups)
    snapshot["door_indicator_offset"] = offsets
    snapshot["door_indicator_box_enabled"] = box_enabled
    snapshot["part_dimensions"] = {
        key: dict(size) for key, size in dimensions.part_dimensions.items()
    }
    return snapshot

def _make_original_fold_designer_snapshot(self):
    """Compose the existing canonical Fold Designer snapshot from focused projections."""
    snapshot = _snapshot_base_state(self)
    committed_profiles, joint_state = _snapshot_workspace_state(
        self, snapshot, defer_joint_commit=True,
    )
    _snapshot_part_dimensions(self, snapshot)
    if committed_profiles:
        snapshot["part_profiles"] = committed_profiles
    # A failed physical/indicator snapshot must not advance live Joint state.
    self.assembly_joint_state = joint_state
    return snapshot
