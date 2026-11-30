# WHD 尺寸硬契約（CURRENT：個人AI檔案庫/第二層_專案與SOP/07_Phase6尺寸語意與標準截角母規則.md）：
# 3D 操作輸入為唯一資料來源，輸入的是折後包外尺寸及折彎方向；不可用下游組合體回寫輸入。
# 同一拓樸／板厚 T：料長 = 包外 − 實際相鄰 BEND 數(0/1/2)*T；包外 = 料長 + 同一折彎數*T。
# 展開 BEND = 料長前綴和；由展開邊界與 BEND 差分得料長，再按拓樸/T 可反算包外，正反算須一致。
# 單板3D、組合3D、2D及製造/DXF都由這份輸入推導；角度正負只定折彎方向，WRAP/OVERLAY 是裝配語意.

"""Tk/app-aware Phase 2 manufacturing request adapter.

Task #356 builds immutable manufacturing inputs only.  It intentionally does
not own solver/orchestration logic and does not switch the canonical resolver.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any
from collections.abc import Callable, Mapping, MutableMapping
import re

from ae_engine import manufacturing_api
from phase6_manufacturing_contracts import (
    ManufacturingPartInput,
    ManufacturingResolveRequest,
    ManufacturingResolveResult,
    manufacturing_request_fingerprint,
    thaw_manufacturing_value,
)
from phase6_part_navigation import is_box_body_physical_piece_key
from phase6_endcap_semantics import (
    ENDCAP_FW_PARTS,
    normalize_endcap_bottom_wrap_state,
    normalize_endcap_fw_state,
    resolve_endcap_fw,
    selection_from_raw,
)
from phase6_fold_profiles import (
    clone_profile,
    read_box_body_profile,
    read_endcap_xy_profiles,
)
from phase6_manufacturing_cache import (
    ManufacturingCacheKey,
    ManufacturingCacheService,
)



def read_standard_part_profiles(part_key, profiles, original_snapshot):
    """Phase6 compatibility: Engine owns material Fold reverse projection."""
    return manufacturing_api.read_standard_part_fold_profiles(
        part_key, profiles, original_snapshot,
    )


def _corner_policy_for_app(app: Any, part_key: str):
    """Collect operator CornerType inputs; Engine owns manufacturing policy."""
    return manufacturing_api.resolve_operator_snapshot_corner_policy(
        part_key,
        corner_state=getattr(app, "_phase6_corner_state", None),
        input_snapshot=getattr(app, "_phase6_input_snapshot", None),
        settings_values=getattr(app, "_settings_values", None),
        endcap_fw_state=getattr(app, "_phase6_endcap_fw_state", None),
    )


def operator_finished_dimensions_for_app(
    app: Any,
    part_key=None,
    *,
    triangles=None,
):
    """Gather live operator state; Engine owns finished-size precedence."""
    key = str(part_key or getattr(app, "active_part_key", "") or "")
    source = getattr(app, "_phase6_committed_source_result", None)
    if source is not None:
        if key == "box_body":
            return app._phase6_committed_source_dimensions[:3]
        # The part view reports its existing resolved finished dimensions,
        # never the preceding Family's live fold inputs.
        return source.geometry.part(key).formed_world_dimensions
    head_policy = tail_policy = None
    if key == "box_body":
        head_policy = _corner_policy_for_app(app, "head")
        tail_policy = _corner_policy_for_app(app, "tail")
    return manufacturing_api.resolve_live_operator_finished_dimensions(
        key,
        input_snapshot=dict(getattr(app, "_phase6_input_snapshot", {}) or {}),
        settings_values=dict(getattr(app, "_settings_values", {}) or {}),
        working_box=dict(getattr(app, "_phase6_box_whd", {}) or {}),
        triangles=triangles,
        head_corner_policy=head_policy,
        tail_corner_policy=tail_policy,
    )


def build_scene_payload_for_app(app: Any, part_key: str) -> dict:
    """Build immutable-request scene values without importing the bridge."""
    key = str(part_key or "")
    if not key:
        return {}

    values = dict(getattr(app, "_phase6_input_snapshot", {}) or {})
    settings_overlay = dict(getattr(app, "_settings_values", {}) or {})
    # Engine protects current Receiving Set/Bay authority from stale globals.
    settings_overlay = manufacturing_api.project_manufacturing_scene_settings_overlay(
        values, settings_overlay,
    )
    values.update(settings_overlay)
    values.update(dict(getattr(app, "_phase6_box_whd", {}) or {}))
    workspace = getattr(app, "designer_workspace", None)
    state = getattr(app, "state", None)

    try:
        if key == "box_body":
            profile = list(
                (getattr(state, "profiles_vault", {}) or {}).get("箱身", ()) or ()
            )
            values.update(read_box_body_profile(profile, values))
            values["fold_profile"] = clone_profile(profile)
        else:
            active = str(getattr(workspace, "active_part", "") or "")
            if key == active:
                profiles = getattr(state, "profiles", {}) or {}
            else:
                profiles_for = getattr(workspace, "profiles_for", None)
                profiles = (
                    profiles_for(key, {}) or {}
                    if callable(profiles_for)
                    else {}
                )
            if key in {"head", "tail"}:
                values.update(read_endcap_xy_profiles(profiles, values))
                values["box_body_profile"] = clone_profile(
                    (getattr(state, "profiles_vault", {}) or {}).get("箱身", ()) or ()
                )
                values["fold_profiles"] = {
                    "X": clone_profile(dict(profiles).get("X", ())),
                    "Y": clone_profile(dict(profiles).get("Y", ())),
                }
            else:
                values.update(read_standard_part_profiles(key, profiles, values))
    except Exception:
        # Draft/preview payloads may contain incomplete Fold profiles. Keep the
        # previous partial display usable, but mark it as NOT manufacturing-ready.
        # The immutable manufacturing request boundary rejects this evidence.
        values["_manufacturing_profile_readback_error"] = (
            f"MANUFACTURING_SCENE_PROFILE_INVALID:{key}"
        )

    # Resolve the same live operator Family source for preview and the
    # immutable manufacturing request. A broken live Tk control must not
    # silently replace the selected Family with a stale initial default.
    values["model"] = _cabinet_model(
        app, getattr(app, "_phase6_input_snapshot", {}) or {},
    )
    values["endcap_fw"] = deepcopy(
        getattr(app, "_phase6_endcap_fw_state", normalize_endcap_fw_state(values))
    )
    values["endcap_bottom_wrap"] = deepcopy(
        getattr(
            app,
            "_phase6_endcap_bottom_wrap_state",
            normalize_endcap_bottom_wrap_state(values),
        )
    )
    if key in ENDCAP_FW_PARTS:
        values["fw"] = resolve_endcap_fw(
            values,
            key,
            state=values["endcap_fw"],
        )
    values["corner_state"] = deepcopy(
        getattr(app, "_phase6_corner_state", {}) or {}
    )
    values["_use_committed_relief"] = True

    features_for = getattr(workspace, "features_for", None)
    face_features_for = getattr(workspace, "face_features_for", None)
    structure_state = getattr(workspace, "box_body_structure_state", None)
    values["features"] = features_for(key) if callable(features_for) else ()
    values["face_features"] = (
        face_features_for(key) if callable(face_features_for) else {}
    )
    if key == 'box_body' and workspace is not None:
        # Detached Bay previews and minimal manufacturing facades may only
        # provide the active part. Do not pretend missing physical-piece
        # feature ownership exists, or crash on absent workspace methods.
        available_parts = tuple(getattr(workspace, "available_parts", ()) or ())
        values['physical_piece_features'] = {
            child: features_for(child)
            for child in available_parts
            if is_box_body_physical_piece_key(child) and callable(features_for)
        }
    values["box_body_structure"] = (
        structure_state() if callable(structure_state) else {}
    )

    values.update(manufacturing_api.project_manufacturing_scene_joint_source(
        getattr(app, "_phase6_input_snapshot", {}) or {},
    ))

    # Engine alone owns physical Family BOTTOM reserve projection.
    values["box_body_structure"] = (
        manufacturing_api.project_manufacturing_bottom_relief_structure(
            values, key, values["box_body_structure"],
            bottom_wrap_state=values["endcap_bottom_wrap"],
        )
    )

    if key == "box_body":
        profiles_for = getattr(workspace, "profiles_for", None)
        endcap_sources = {
            part: (profiles_for(part, {}) or {}) if callable(profiles_for) else {}
            for part in ("head", "tail")
        }
        values.update(
            manufacturing_api.project_manufacturing_endcap_bottom_fold_inputs(
                endcap_sources,
            )
        )

    from phase6_custom_parts import is_custom_part
    if is_custom_part(key):
        values["custom_parts"] = workspace.snapshot()["custom_parts"]
        from phase6_custom_fold_profiles import build_custom_part_profiles
        values["fold_profiles"] = deepcopy(profiles or build_custom_part_profiles(values,key))
    source = getattr(app, "_phase6_input_snapshot", {}) or {}
    for name in (
        "indicator_layer_groups",
        "door_indicator_groups",
        "door_indicator_offset",
        "door_indicator_box_enabled",
    ):
        if name not in values and name in source:
            values[name] = deepcopy(source[name])
    return values


def _capture_selected_raw_factory_endcap_inputs(app: Any):
    """Capture the current selection once for either raw Factory projection.

    No event-loop reentry, cached result or separate spec/render callbacks.
    Existing committed and normal manufacturing adapters are unchanged.
    """
    workspace = getattr(app, "designer_workspace", None)
    key = getattr(workspace, "active_part", None)
    # Read actual current inventory, not an old saved active_part field.
    available = tuple(getattr(workspace, "available_parts", ()) or ())
    values = deepcopy(build_scene_payload_for_app(app, key))
    if (getattr(app, "designer_workspace", None) is not workspace
            or getattr(workspace, "active_part", None) != key
            or tuple(getattr(workspace, "available_parts", ()) or ()) != available):
        raise ValueError("RAW_FACTORY_SELECTION_CHANGED")
    values["active_part"] = key
    values["existing_parts"] = available
    return values


def project_selected_raw_factory_endcap_for_app(app: Any):
    """Build one selected raw Factory source from the guarded capture."""
    return manufacturing_api.project_operator_raw_factory_endcap_source(
        _capture_selected_raw_factory_endcap_inputs(app),
    )


def _capture_selected_tail_original_request(app: Any):
    """Detached pre-V source transaction for stale first-bend options.

    Reuse the original payload, PartSpec, committed replay and request owners.
    The temporary facade contains no live editor callbacks or geometry cache.
    The final guard compares actual source values/identity, not a DTO hash.
    """
    from types import SimpleNamespace, MethodType
    from gui_modules.application import manufacturing_adapter as spec_adapter
    from gui_modules.application.fold_designer_manufacturing_projection import (
        _fold_designer_part_spec_from_payload, _query_fold_designer_render_data,
    )
    from ae_engine.contracts import ManufacturingContext

    workspace = getattr(app, "designer_workspace", None)
    state = getattr(app, "state", None)
    available = tuple(getattr(workspace, "available_parts", ()) or ())
    if getattr(workspace, "active_part", None) != "tail" or "box_body" not in available:
        raise ValueError("TAIL_D4_CHECK_GUI_BODY_AND_TAIL_REQUIRED")
    if getattr(app, "_phase6_committed_source_result", None) is not None:
        raise ValueError("TAIL_D4_CHECK_GUI_NATIVE_SOURCE_UNAVAILABLE")
    fields = ("_phase6_input_snapshot", "_settings_values", "_phase6_box_whd",
              "_phase6_corner_state", "_phase6_endcap_fw_state",
              "_phase6_endcap_bottom_wrap_state")
    controls = (("baseline_model_var", ""), ("assembly_relief_clearance_var", "0"),
                ("assembly_ignore_fixed_corner_var", False))
    scalars = ("_phase6_assembly_type", "_phase6_sync_revision",
               "_phase6_baseline_initial_model", "active_part_key")
    refs = {name: getattr(app, name, None) for name in fields}
    values = deepcopy(refs)
    control_refs = {name: getattr(app, name, None) for name, _ in controls}
    control_values = {name: _manufacturing_operator_var_get(control_refs[name], name, default)
                      for name, default in controls}
    scalar_values = {name: deepcopy(getattr(app, name, None)) for name in scalars}
    workspace_values = deepcopy(workspace.snapshot())
    profile_ref, vault_ref = state.profiles, state.profiles_vault
    profiles = deepcopy(profile_ref)
    vault = deepcopy(vault_ref)

    def require_current():
        if (getattr(app, "designer_workspace", None) is not workspace
                or getattr(app, "state", None) is not state
                or getattr(workspace, "active_part", None) != "tail"
                or tuple(getattr(workspace, "available_parts", ()) or ()) != available
                or getattr(app, "_phase6_committed_source_result", None) is not None
                or any(getattr(app, name, None) is not refs[name]
                       or getattr(app, name, None) != values[name] for name in fields)
                or any(getattr(app, name, None) != scalar_values[name] for name in scalars)
                or any(getattr(app, name, None) is not control_refs[name]
                       or _manufacturing_operator_var_get(getattr(app, name, None), name, default)
                       != control_values[name] for name, default in controls)
                or workspace.snapshot() != workspace_values
                or state.profiles is not profile_ref or state.profiles_vault is not vault_ref
                or state.profiles != profiles or state.profiles_vault != vault):
            raise ValueError("TAIL_D4_CHECK_GUI_SOURCE_CHANGED_REOPEN_PREVIEW")

    detached_workspace = deepcopy(workspace)
    detached = SimpleNamespace(**deepcopy(values), **control_values, **scalar_values,
        designer_workspace=detached_workspace,
        state=SimpleNamespace(profiles=deepcopy(profiles), profiles_vault=deepcopy(vault)))
    require_current()
    snapshot = detached._phase6_input_snapshot
    recorded = deepcopy(snapshot.get(manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY))
    choice = manufacturing_api.normalize_operator_tail_lower_v_choice(
        snapshot.get(manufacturing_api.TAIL_LOWER_V_SNAPSHOT_KEY))
    # Original/overlay request is intentionally pre-V, as in existing O4.
    snapshot.pop(manufacturing_api.TAIL_LOWER_V_SNAPSHOT_KEY, None)
    snapshot.pop(manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY, None)
    # Reuse existing PartSpec adapters for the rest of the full assembly.
    # These ports resolve only against the detached operator source; no Main
    # cache, controller, relief state or live provider is consulted.
    controller = SimpleNamespace(
        profile_for=lambda key: detached_workspace.profiles_for(key, {}),
        box_body_profile=lambda: deepcopy(vault.get("箱身", ())),
        box_body_structure_state=detached_workspace.box_body_structure_state,
        part_features_snapshot=detached_workspace.part_features_snapshot,
    )
    host = SimpleNamespace(workspace_controller=controller, fold_designer_app=detached,
        door_nameplate_center_datum_top=snapshot.get("door_nameplate_center_datum_top"),
        door_layout_indicator_states=deepcopy(snapshot.get("door_layout_indicator_states", {})))
    for name in ("_box_body_part_spec_from_values", "_base_plate_part_spec_from_values",
                 "_door_part_spec_from_values", "_indicator_box_part_spec_from_values",
                 "_indicator_door_part_spec_from_values"):
        setattr(host, name, MethodType(getattr(spec_adapter, name), host))
    raw_sources = {}
    specs = {}

    def detached_spec(key, payload):
        if key not in specs:
            specs[key] = _fold_designer_part_spec_from_payload(host, key, payload)
        return specs[key]

    host._fold_designer_part_spec_from_payload = detached_spec
    host._authoritative_render_data = manufacturing_api.build_operator_part_render_data

    def read_scene(key):
        payload = (_capture_selected_raw_factory_endcap_inputs(detached) if key == "tail"
                   else build_scene_payload_for_app(detached, key))
        require_current()
        return payload

    def source_for(key, payload):
        if key not in raw_sources:
            if key in ("head", "tail"):
                raw = manufacturing_api.project_operator_raw_factory_endcap_source(
                    dict(payload, active_part=key, existing_parts=available))
                spec, render = raw.part_spec, raw.render_data
                context = ManufacturingContext(draw_stock=False)
            else:
                render = _query_fold_designer_render_data(host, key, payload)
                spec, context = specs.get(key, (None, None))
            raw_sources[key] = spec, context, render
        return raw_sources[key]

    def spec_provider(key, payload):
        spec, context, _render = source_for(key, payload)
        return detached_spec(key, payload) if spec is None and key not in ("head", "tail") else (spec, context)

    def render_provider(key, payload):
        spec, context, raw = source_for(key, payload)
        if key not in ("head", "tail") or not payload.get("_use_committed_relief"):
            return raw
        # Replay persisted cuts from the very same frozen source. This is the
        # existing committed-cut owner, not a raw shell or a second raw spec.
        cuts = manufacturing_api.resolve_operator_committed_relief_cuts(
            key, {**payload, **manufacturing_api.resolve_fold_designer_legacy_numeric_settings(payload, part_name=key)},
            relief_state=snapshot.get("assembly_relief", {}),
            joint_state=snapshot,
            structure_state=detached_workspace.box_body_structure_state(),
            cabinet_family=_cabinet_model(detached, snapshot),
            box_body_profile=vault.get("箱身", ()), part_profiles=payload["fold_profiles"],
        )
        return manufacturing_api.build_operator_part_render_data(
            replace(spec, resolved_assembly_relief_cuts=cuts), context)

    request = build_manufacturing_request(detached,
        scene_payload_builder=read_scene, render_data_provider=render_provider,
        part_spec_provider=spec_provider,
        finished_dimensions_provider=lambda key=None: operator_finished_dimensions_for_app(detached, key))
    require_current()
    raw_input = next((part for part in request.parts if part.part_key == "tail"), None)
    if (raw_input is None or raw_input.part_spec is not raw_sources["tail"][0]
            or raw_input.render_data is not raw_sources["tail"][2]):
        raise ValueError("TAIL_D4_CHECK_GUI_SOURCE_CHANGED_REOPEN_PREVIEW")
    return request, raw_input, choice, recorded, detached, require_current


_TAIL_FIRST_BEND_STALE = "V_MITER_FIRST_BEND_SOURCE_CHANGED_RESELECT_REQUIRED"


def selected_tail_first_bend_source_is_stale(app: Any):
    """Read-only invalidation check for a cached settings page, not a solve."""
    snapshot = getattr(app, "_phase6_input_snapshot", {}) or {}
    record = snapshot.get(manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY)
    if (record is None or snapshot.get(manufacturing_api.TAIL_LOWER_V_SNAPSHOT_KEY) != "v90"
            or getattr(getattr(app, "designer_workspace", None), "active_part", None) != "tail"):
        return False
    # The Factory builder accepts original-mode operator inputs only. The
    # detached payload is a read-only identity check; the live V is unchanged.
    values = _capture_selected_raw_factory_endcap_inputs(app)
    values.pop(manufacturing_api.TAIL_LOWER_V_SNAPSHOT_KEY, None)
    raw = manufacturing_api.project_operator_raw_factory_endcap_source(values)
    try:
        manufacturing_api.validate_operator_tail_lower_v_first_bends(
            record, spec=raw.part_spec, render_data=raw.render_data,
        )
    except ValueError as exc:
        if str(exc) == _TAIL_FIRST_BEND_STALE:
            return True
        raise
    return False


def project_selected_tail_first_bend_reselection_for_app(app: Any):
    """Only the exact stale identity can open a detached V option projection.

    No nominal preview is published. The returned confirmation closure binds
    both fresh choices to this very request, checking the live source before
    and after the existing Engine candidate validation.
    """
    request, raw_input, choice, recorded, _detached, require_current = (
        _capture_selected_tail_original_request(app)
    )
    spec, raw = raw_input.part_spec, raw_input.render_data
    if choice != "v90" or recorded is None:
        raise ValueError("V_MITER_FIRST_BEND_RESELECT_SOURCE_REQUIRED")
    try:
        manufacturing_api.validate_operator_tail_lower_v_first_bends(
            recorded, spec=spec, render_data=raw,
        )
    except ValueError as exc:
        if str(exc) != _TAIL_FIRST_BEND_STALE:
            raise
    else:
        raise ValueError("V_MITER_FIRST_BEND_RESELECT_SOURCE_REQUIRED")
    snapshot = thaw_manufacturing_value(request.input_snapshot)
    snapshot[manufacturing_api.TAIL_LOWER_V_SNAPSHOT_KEY] = choice
    first_key = manufacturing_api.TAIL_LOWER_V_FIRST_BENDS_KEY
    snapshot.pop(first_key, None)

    def resolve_candidate(candidate_snapshot):
        candidate = replace(request, input_snapshot=candidate_snapshot)
        candidate = replace(candidate, source_fingerprint=manufacturing_request_fingerprint(candidate))
        require_current()
        tail = manufacturing_api.resolve_manufacturing_request(candidate).geometry.part("tail")
        require_current()
        if tail is None or tail.render_data is None:
            raise ValueError("V_MITER_FIRST_BEND_RESOLVED_TAIL_REQUIRED")
        return tail.render_data

    # No stored first-bend record ONLY for the detached option projection.
    # Existing Engine resolver replays the committed relief and creates the
    # active V FinalScene; neither the response nor its effects are published.
    options_render = resolve_candidate(snapshot)
    options = manufacturing_api.project_operator_tail_lower_v_first_bend_options(
        spec, raw, active_v_render_data=options_render,
    )
    require_current()

    def confirm(selections):
        require_current()
        next_source = manufacturing_api.commit_operator_tail_lower_v_first_bends(
            {**snapshot, first_key: recorded}, selections, spec=spec, render_data=raw,
        )
        render = resolve_candidate(next_source)
        if render.metadata.get("tail_lower_v_first_fold_basis") != "OPERATOR_SELECTED_PHYSICAL_BEND":
            raise ValueError("V_MITER_FIRST_BEND_CANDIDATE_NOT_PROJECTED")
        require_current()
        return next_source[first_key]

    return options, confirm

def _safe_var_get(value: Any, default: Any = None) -> Any:
    getter = getattr(value, "get", None)
    if callable(getter):
        try:
            return getter()
        except Exception:
            return default
    return default if value is None else value


def _manufacturing_operator_var_get(control: Any, attr: str, default: Any) -> Any:
    """Read one operator control only, never a full application owner.

    Missing controls retain the established headless/facade default. A control
    that exists but fails to read is different: never manufacture from a
    guessed default or stale model when the live source has become unreadable.
    """
    var = control
    if var is None:
        return default
    getter = getattr(var, "get", None)
    if not callable(getter):
        return var
    try:
        return getter()
    except Exception as exc:
        raise ValueError(f"MANUFACTURING_OPERATOR_SOURCE_READ_FAILED:{attr}") from exc

def _mapping(value: Any) -> dict:
    """Detach client mappings; malformed manufacturing inputs fail closed."""
    if value is None:
        return {}
    try:
        return dict(value)
    except Exception as exc:
        raise ValueError("MANUFACTURING_INPUT_MAPPING_INVALID") from exc


def _profile_inputs_for_part(app: Any, part_key: str) -> tuple[tuple, tuple]:
    """Read raw authoritative profile inputs without rendering or solving."""
    key = str(part_key or "")
    workspace = getattr(app, "designer_workspace", None)

    if key == "box_body":
        state = getattr(app, "state", None)
        vault = _mapping(getattr(state, "profiles_vault", {}) if state is not None else {})
        return tuple(vault.get("箱身", ()) or ()), ()

    state = getattr(app, "state", None)
    active = str(getattr(workspace, "active_part", "") or "")
    if key == active and state is not None:
        profiles = _mapping(getattr(state, "profiles", {}) or {})
    else:
        profiles_for = getattr(workspace, "profiles_for", None)
        profiles = _mapping(profiles_for(key, {}) if callable(profiles_for) else {})
    source_plan = manufacturing_api.plan_operator_manufacturing_part_source(
        key, has_saved_profiles=bool(profiles),
    )
    if source_plan.requires_custom_default_profile:
        snapshot = {
            **getattr(app, "_phase6_input_snapshot", {}),
            **getattr(app, "_settings_values", {}),
            **workspace.snapshot(),
        }
        profiles = manufacturing_api.build_operator_default_part_fold_profiles(
            snapshot, key,
        )
    return tuple(profiles.get("X", ()) or ()), tuple(profiles.get("Y", ()) or ())


def _workspace_value(workspace: Any, method_name: str, part_key: str, default: Any) -> Any:
    method = getattr(workspace, method_name, None)
    if not callable(method):
        return default
    try:
        return method(part_key)
    except Exception as exc:
        raise ValueError(
            f"MANUFACTURING_WORKSPACE_INPUT_FAILED:{method_name}:{part_key}"
        ) from exc


def _box_body_structure(workspace: Any) -> Any:
    method = getattr(workspace, "box_body_structure_state", None)
    if not callable(method):
        return {}
    try:
        return method() or {}
    except Exception as exc:
        raise ValueError("MANUFACTURING_BOX_BODY_STRUCTURE_UNAVAILABLE") from exc


def _scene_values_for_part(app: Any, part_key: str, builder=None) -> Any:
    builder = builder if callable(builder) else getattr(app, "_phase6_scene_query_payload_for_part", None)
    if not callable(builder):
        raise RuntimeError("manufacturing scene-input adapter is not connected")
    payload = builder(part_key)
    if payload is None:
        raise ValueError(f"manufacturing scene input unavailable: {part_key}")
    if isinstance(payload, Mapping) and payload.get("_manufacturing_profile_readback_error"):
        # A partial editor preview is never a certified manufacturing input.
        raise ValueError(str(payload["_manufacturing_profile_readback_error"]))
    return payload


def _domain_inputs_for_part(
    app: Any,
    part_key: str,
    scene_values: Any,
    *,
    render_data_provider=None,
    part_spec_provider=None,
):
    """Materialize the raw domain input for one part before pure service entry.

    Committed Head/Tail render data is intentionally materialized in a second
    pass after every raw part. This preserves the accepted Phase 1 provider
    ordering: all raw parts first, then committed Head/Tail fallbacks.
    """
    key = str(part_key or "")
    render_data = None
    committed_render_data = None
    part_spec = manufacturing_context = None

    source_plan = manufacturing_api.plan_operator_manufacturing_part_source(key)
    if callable(render_data_provider):
        base_payload = dict(scene_values or {})
        base_payload["_use_committed_relief"] = False
        render_data = render_data_provider(key, base_payload)
        if not source_plan.needs_committed_relief:
            committed_render_data = render_data

    if callable(part_spec_provider) and source_plan.requires_direct_part_spec:
        spec_payload = dict(scene_values or {})
        spec_payload["_use_committed_relief"] = False
        resolved = part_spec_provider(key, spec_payload)
        if isinstance(resolved, tuple) and len(resolved) == 2:
            part_spec, manufacturing_context = resolved
        elif resolved is not None:
            raise TypeError("part_spec_provider must return (spec, context)")

    return render_data, committed_render_data, part_spec, manufacturing_context


def _materialize_committed_endcap_inputs(
    parts: list[ManufacturingPartInput],
    *,
    scene_values_by_part,
    render_data_provider=None,
) -> list[ManufacturingPartInput]:
    """Attach committed Head/Tail fallbacks after all raw providers have run."""
    if not callable(render_data_provider):
        return parts
    result: list[ManufacturingPartInput] = []
    for part in parts:
        if not manufacturing_api.plan_operator_manufacturing_part_source(
            part.part_key,
        ).needs_committed_relief:
            result.append(part)
            continue
        # JSON thawing intentionally produces mappings for dataclasses. The
        # legacy provider needs the original semantic Feature values, including
        # anchors; retain detached adapter inputs until both passes finish.
        committed_payload = deepcopy(scene_values_by_part[part.part_key])
        committed_payload["_use_committed_relief"] = True
        committed = render_data_provider(part.part_key, committed_payload)
        result.append(replace(part, committed_render_data=committed))
    return result


def _finished_dimensions_for_part(app: Any, part_key: str, provider=None) -> Any:
    provider = provider if callable(provider) else getattr(app, "_phase6_operator_finished_dimensions", None)
    if not callable(provider):
        return {}
    try:
        return provider(part_key) if str(part_key or "") else provider()
    except TypeError:
        # Preserve compatibility with older lightweight facade providers that
        # expose the no-argument form only.
        return provider()


def _canonical_part_keys(app: Any) -> tuple[str, ...]:
    """Only adapt operator selection to canonical Engine RAW PartSpec IDs."""
    workspace = getattr(app, "designer_workspace", None)
    return manufacturing_api.canonical_manufacturing_request_part_keys(
        getattr(app, "_phase6_input_snapshot", None),
        tuple(getattr(workspace, "available_parts", ()) or ()),
    )


def _assembly_graph_inputs(snapshot: dict) -> dict:
    return {
        "assembly_joint_schema_version": snapshot.get("assembly_joint_schema_version"),
        "assembly_joints": snapshot.get("assembly_joints", ()),
    }


def _assembly_intent(app: Any) -> str:
    value = getattr(app, "_phase6_assembly_type", "")
    return str(getattr(value, "value", value) or "")


def _relief_clearance(app: Any) -> float:
    """Read the operator entry; Engine owns numeric clearance validation."""
    raw = _manufacturing_operator_var_get(getattr(app, "assembly_relief_clearance_var", None), "assembly_relief_clearance_var", "0")
    return manufacturing_api.normalize_operator_relief_clearance(raw)


def _cabinet_model(app: Any, snapshot: dict) -> str:
    """One source priority for GUI FinalScene and Engine manufacturing request.

    A readable live Family selection wins. A blank/missing selection retains
    the actual saved project Family, then the old new-project initial model.
    A broken present control is rejected rather than treated as missing.
    """
    live = _manufacturing_operator_var_get(
        getattr(app, "baseline_model_var", None), "baseline_model_var", "",
    )
    return manufacturing_api.resolve_operator_manufacturing_family_source(
        snapshot,
        live_model=live,
        initial_model=getattr(app, "_phase6_baseline_initial_model", ""),
    )


@dataclass(frozen=True)
class SelectedEndcapMarkingSceneSource:
    """A narrow scene reader for one selected EndCap marking receipt."""

    part_key: str
    read_scene: Callable[[str], Mapping]

    def __call__(self, part_key: str) -> Mapping:
        return self.read_scene(part_key)


def build_manufacturing_request(
    app: Any,
    *,
    scene_payload_builder=None,
    render_data_provider=None,
    part_spec_provider=None,
    finished_dimensions_provider=None,
    cache_key_fingerprint="",
) -> ManufacturingResolveRequest:
    """Build one immutable manufacturing request from current app/workspace state.

    This function is intentionally an adapter boundary: it may read app/workspace
    state but performs no manufacturing solve, collision, relief, or cache
    decision.
    """
    snapshot = _mapping(getattr(app, "_phase6_input_snapshot", {}) or {})
    settings = _mapping(getattr(app, "_settings_values", {}) or {})
    box_dimensions = _mapping(getattr(app, "_phase6_box_whd", {}) or {})
    # Engine Family registry owns physical source routing for every alias.
    # GUI only forwards the detached operator Settings and live box values.
    settings = manufacturing_api.project_receiving_manufacturing_request_settings(
        snapshot, settings, box_dimensions,
    )
    # GUI forwards detached sources; Engine owns committed/live/Settings
    # dimensional provenance and strict physical T before request construction.
    snapshot = manufacturing_api.project_operator_manufacturing_request_snapshot(
        snapshot, settings, box_dimensions,
    )
    corner_state = _mapping(getattr(app, "_phase6_corner_state", {}) or {})
    endcap_fw = _mapping(getattr(app, "_phase6_endcap_fw_state", {}) or {})
    endcap_bottom_wrap = _mapping(getattr(app, "_phase6_endcap_bottom_wrap_state", {}) or {})
    workspace = getattr(app, "designer_workspace", None)

    live = (
        workspace.snapshot() if workspace is not None
        and snapshot.get("active_mode") == "quantity" else {}
    )
    manufacturing_api.validate_operator_manufacturing_quantity_context(
        snapshot, live,
    )

    # Resolve operator physical-part inventory once via the Engine. Re-reading
    # live Workspace after building the part DTOs could publish a self-
    # contradictory immutable Request if selection changes during callbacks.
    canonical_part_keys = _canonical_part_keys(app)
    if isinstance(scene_payload_builder, SelectedEndcapMarkingSceneSource):
        canonical_part_keys = manufacturing_api.selected_endcap_marking_request_part_keys(
            snapshot, canonical_part_keys, scene_payload_builder.part_key,
        )
    part_inputs: list[ManufacturingPartInput] = []
    scene_values_by_part = {}
    for key in canonical_part_keys:
        x_profile, y_profile = _profile_inputs_for_part(app, key)
        scene_values = _scene_values_for_part(app, key, scene_payload_builder)
        scene_values_by_part[key] = deepcopy(dict(scene_values))
        render_data, committed_render_data, part_spec, manufacturing_context = (
            _domain_inputs_for_part(
                app,
                key,
                scene_values,
                render_data_provider=render_data_provider,
                part_spec_provider=part_spec_provider,
            )
        )
        part_inputs.append(
            ManufacturingPartInput(
                part_key=key,
                scene_values=scene_values,
                render_data=render_data,
                committed_render_data=committed_render_data,
                part_spec=part_spec,
                manufacturing_context=manufacturing_context,
                x_profile=x_profile,
                y_profile=y_profile,
                finished_dimensions=_finished_dimensions_for_part(app, key, finished_dimensions_provider),
                features=_workspace_value(workspace, "features_for", key, ()),
                face_features=_workspace_value(workspace, "face_features_for", key, {}),
                box_body_structure=_box_body_structure(workspace),
            )
        )

    part_inputs = _materialize_committed_endcap_inputs(
        part_inputs,
        scene_values_by_part=scene_values_by_part,
        render_data_provider=render_data_provider,
    )

    request = ManufacturingResolveRequest(
        source_revision=str(getattr(app, "_phase6_sync_revision", "") or ""),
        source_fingerprint="",
        cache_key_fingerprint=str(cache_key_fingerprint or ""),
        input_snapshot=snapshot,
        settings=settings,
        box_dimensions=box_dimensions,
        corner_state=corner_state,
        endcap_fw=endcap_fw,
        endcap_bottom_wrap=endcap_bottom_wrap,
        assembly_graph=_assembly_graph_inputs(snapshot),
        canonical_part_keys=canonical_part_keys,
        parts=tuple(part_inputs),
        operator_finished_dimensions=_finished_dimensions_for_part(
            app, "box_body", finished_dimensions_provider
        ),
        assembly_intent=_assembly_intent(app),
        allow_3d_fallback=manufacturing_api.normalize_operator_3d_fallback_flag(
            _manufacturing_operator_var_get(getattr(app, "assembly_ignore_fixed_corner_var", None), "assembly_ignore_fixed_corner_var", False)
        ),
        relief_clearance=_relief_clearance(app),
        cabinet_model=_cabinet_model(app, snapshot),
    )
    # Transport/source metadata must not affect semantic request identity.
    return replace(
        request,
        source_fingerprint=manufacturing_request_fingerprint(request),
    )


def _legacy_manufacturing_signature(app: Any) -> str:
    """Phase 1 Engine semantic fingerprint with the same live Family as the request."""
    from phase6_manufacturing_geometry import _phase6_manufacturing_state_signature
    snapshot = _mapping(getattr(app, "_phase6_input_snapshot", {}) or {})
    live_family = _cabinet_model(app, snapshot)
    if live_family:
        snapshot["model"] = live_family
    return _phase6_manufacturing_state_signature(
        app, input_snapshot_override=snapshot,
    )


def build_manufacturing_cache_key(app: Any) -> ManufacturingCacheKey:
    """Build the lightweight semantic cache key before full DTO construction."""
    return ManufacturingCacheKey(_legacy_manufacturing_signature(app))


def _receiving_baseline_source_stamp(
    model: str, *, context=None, include_physical_panels=False,
):
    """Forward source-witness intent to the public Engine API; no GUI authority."""
    from ae_engine import manufacturing_api
    return manufacturing_api.receiving_baseline_source_stamp(
        model, context=context, include_physical_panels=include_physical_panels,
    )


def _cache_service_for_app(app: Any) -> ManufacturingCacheService:
    # The Engine decides history eligibility and which physical DXF source
    # classes must be witnessed. GUI only manages the bounded cache object.
    snapshot = _mapping(getattr(app, "_phase6_input_snapshot", {}) or {})
    live_family = _cabinet_model(app, snapshot)
    if live_family:
        snapshot["model"] = live_family
    workspace = getattr(app, "designer_workspace", None)
    plan = manufacturing_api.plan_manufacturing_cache_source(
        snapshot, _box_body_structure(workspace),
    )
    service = getattr(app, "_phase6_manufacturing_cache_service", None)
    if not isinstance(service, ManufacturingCacheService):
        service = ManufacturingCacheService(max_entries=plan.history_capacity)
        setattr(app, "_phase6_manufacturing_cache_service", service)
    else:
        service.set_capacity(plan.history_capacity)
    if plan.history_capacity == 2:
        # Fail closed when the current BoxBody topology cannot identify all
        # exact-source sheet files. Never reuse historical geometry on an
        # ambiguous or unavailable raw material source.
        stamp = None
        if plan.witness_required:
            make_context = getattr(app, "_manufacturing_context", None)
            try:
                ctx = make_context(draw_stock=False) if callable(make_context) else None
                stamp = _receiving_baseline_source_stamp(
                    str(snapshot.get("model")), context=ctx,
                    include_physical_panels=plan.include_physical_panels,
                )
            except (TypeError, ValueError, OSError):
                stamp = None
        if stamp is None or getattr(service, "_receiving_baseline_stamp", None) != stamp:
            service.clear()
        service._receiving_baseline_stamp = stamp
    return service


def resolve_for_app(app: Any) -> Any:
    """Single compatibility entry from app/Tk world into manufacturing."""
    source = getattr(app, "_phase6_committed_source_result", None)
    if source is not None:
        return source.geometry
    render_provider = getattr(app, "_scene_query_callback", None)
    part_spec_provider = getattr(app, "_part_spec_query_callback", None)
    publish_live_state = getattr(app, "_phase6_publish_live_state", None)
    return resolve_manufacturing_for_app(
        app,
        scene_payload_builder=lambda key: build_scene_payload_for_app(app, key),
        render_data_provider=render_provider,
        part_spec_provider=part_spec_provider,
        finished_dimensions_provider=lambda key=None: operator_finished_dimensions_for_app(
            app,
            key,
        ),
        publish_live_state=publish_live_state,
        require_render_provider=True,
    )


def resolve_manufacturing_for_app(
    app: Any,
    *,
    scene_payload_builder=None,
    render_data_provider=None,
    part_spec_provider=None,
    finished_dimensions_provider=None,
    publish_live_state=None,
    cache_service=None,
    require_render_provider=False,
) -> Any:
    """Resolve through explicit cache ownership with signature-first hit parity."""
    service = (
        cache_service
        if isinstance(cache_service, ManufacturingCacheService)
        else _cache_service_for_app(app)
    )
    source = _mapping(getattr(app, "_phase6_input_snapshot", {}) or {})
    workspace = getattr(app, "designer_workspace", None)
    live = (
        workspace.snapshot() if workspace is not None
        and source.get("active_mode") == "quantity" else {}
    )
    manufacturing_api.validate_operator_manufacturing_quantity_context(
        source, live,
    )
    key = build_manufacturing_cache_key(app)
    lookup = service.lookup(key)
    if lookup.result is not None:
        # Undo history can restore a result from *before* the last GUI update.
        # Restore its diagnostics as well as geometry; retaining the previous
        # topology's collision/relief diagnostics would be stale, even though
        # the full exact-state fingerprint matches the restored geometry.
        diagnostics = lookup.result.diagnostics
        app._phase6_last_interference_probe_parts = tuple(
            diagnostics.interference_probe_parts)
        app._phase6_last_relief_errors = dict(
            diagnostics.relief_errors.items())
        app._phase6_last_relief_solutions = dict(
            diagnostics.relief_solutions.items())
        app._phase6_last_resolved_manufacturing_geometry = lookup.result.geometry
        app._phase6_last_resolved_manufacturing_signature = key.fingerprint
        return lookup.result.geometry

    if require_render_provider and not callable(render_data_provider):
        # Preserve the accepted Phase 1 GUI fail-closed boundary after the
        # signature-first cache short-circuit, while keeping this lower-level
        # adapter seam injectable for focused service/cache tests.
        raise RuntimeError("3D final-scene provider is not connected")

    request = build_manufacturing_request(
        app,
        scene_payload_builder=scene_payload_builder,
        render_data_provider=render_data_provider,
        part_spec_provider=part_spec_provider,
        finished_dimensions_provider=finished_dimensions_provider,
        cache_key_fingerprint=key.fingerprint,
    )
    import phase6_manufacturing_service as manufacturing_service

    result = manufacturing_service.resolve(request)
    geometry = apply_manufacturing_result(app, result)

    if result.effects.publish_live_state and callable(publish_live_state):
        publish_live_state(force=result.effects.force_live_publish)

    # Publication or snapshot mutation may change the semantic signature.
    post_key = build_manufacturing_cache_key(app)
    stored_receipt = service.store(post_key, result)
    app._phase6_last_resolved_manufacturing_signature = stored_receipt.signature
    return geometry


def apply_manufacturing_result(app: Any, result: ManufacturingResolveResult) -> Any:
    """Apply explicit Phase 2 result state to the legacy app facade.

    T3 deliberately applies state only.  `ManufacturingEffects` remains an
    explicit intent and no live publication/callback is executed here.
    """
    if not isinstance(result, ManufacturingResolveResult):
        raise TypeError("result must be ManufacturingResolveResult")

    diagnostics = result.diagnostics
    app._phase6_last_interference_probe_parts = tuple(
        diagnostics.interference_probe_parts
    )
    app._phase6_last_relief_errors = dict(diagnostics.relief_errors.items())
    app._phase6_last_relief_solutions = dict(diagnostics.relief_solutions.items())
    app._phase6_last_resolved_manufacturing_geometry = result.geometry
    app._phase6_last_resolved_manufacturing_signature = result.cache.signature

    current_snapshot = _mapping(getattr(app, "_phase6_input_snapshot", {}) or {})
    patch = thaw_manufacturing_value(result.mutations.snapshot_patch)
    if not isinstance(patch, dict):
        raise TypeError("snapshot patch must thaw to dict")
    current = getattr(app, "_phase6_input_snapshot", None)
    if isinstance(current, MutableMapping):
        # Settings transaction/orchestration owners hold this root mapping.
        # Applying manufacturing effects must preserve their live reference.
        current.update(patch)
    else:
        current_snapshot.update(patch)
        app._phase6_input_snapshot = current_snapshot
    return result.geometry


__all__ = [
    "build_manufacturing_request",
    "apply_manufacturing_result",
    "resolve_manufacturing_for_app",
    "resolve_for_app",
    "build_scene_payload_for_app",
    "operator_finished_dimensions_for_app",
    "read_standard_part_profiles",
    "build_manufacturing_cache_key",
]
