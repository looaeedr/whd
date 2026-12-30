"""Canonical physical DXF export and Receiving EAR / NFB manufacturing proof.

No GUI imports or UI state. The caller supplies authoritative resolved source
geometry and operator part-selection intent; WHD Engine owns actual sheets,
manufacturing eligibility, atomic export, and physical DXF re-open checks.
"""
from collections.abc import Mapping
from dataclasses import dataclass

from .manufacturing_export_selection import (
    select_resolved_export_geometry, normalize_operator_selected_export_flags,
)
from .cabinet_types.policy import canonical_family_name


def selected_export_manufacturing_policy(receiving_snapshot, flags):
    """Engine-owned classification of Receiving NFB and side manufacturing."""
    flags = normalize_operator_selected_export_flags(flags)
    # The existing Family Registry decides the physical export route; aliases
    # must never suppress current committed NFB/EAR verification.
    receiving = canonical_family_name(receiving_snapshot) == "受電箱"
    committed = receiving_snapshot.get("nfb_config_submitted") is True
    auto_side = bool(flags.get("box_body")) and receiving and committed
    committed_csv = ()
    if receiving and committed:
        from .receiving_nfb_committed_final_scene import _submitted_csv_holes
        committed_csv = _submitted_csv_holes(receiving_snapshot)
    return auto_side, committed_csv


@dataclass(frozen=True)
class SelectedResolvedExportRoute:
    """Read-only Engine route; never manufacturing eligibility or DXF approval."""

    vault_composed: bool
    legacy_guard_flags: tuple[tuple[str, bool], ...] | None


def plan_selected_resolved_export_route(
    snapshot: Mapping, flags: Mapping, group_mode: str | None = None,
) -> SelectedResolvedExportRoute:
    """Re-use existing Vault/Receiving exporters without GUI-owned NFB policy.

    The actual export paths still verify the canonical FinalScene, current
    NFB CSV, side EAR contacts, PAD source and staged output independently.
    """
    if not isinstance(snapshot, Mapping) or not isinstance(flags, Mapping):
        raise TypeError("SELECTED_EXPORT_ROUTE_SNAPSHOT_REQUIRED")
    flags = normalize_operator_selected_export_flags(flags)
    from .operator_scoped_base_plate_marks import require_scoped_base_plate_export_held
    require_scoped_base_plate_export_held(snapshot, flags)
    guard_flags = tuple((str(key), bool(value)) for key, value in flags.items())
    if canonical_family_name(snapshot) == "金庫型" and group_mode is not None:
        return SelectedResolvedExportRoute(True, guard_flags)

    auto_side, committed_csv = selected_export_manufacturing_policy(snapshot, flags)
    if auto_side:
        if snapshot.get("active_mode") == "quantity":
            raise ValueError("EAR_SIDE_NORMAL_EXPORT_QUANTITY_NOT_VERIFIED")
        if committed_csv:
            return SelectedResolvedExportRoute(False, None)
        # Without current CSV, HEAD/TAIL-independent legacy source check
        # can proceed, but cannot claim an old full BoxBody as certified.
        legacy = tuple(
            (key, False if key == "box_body" else selected)
            for key, selected in guard_flags
        )
        return SelectedResolvedExportRoute(False, legacy)
    if committed_csv and (bool(flags.get("door")) or bool(flags.get("base_plate"))):
        return SelectedResolvedExportRoute(False, None)
    return SelectedResolvedExportRoute(False, guard_flags)


_UNCONFIGURED_RECEIVING_BASE_ERROR = (
    "canonical resolved export: "
    "RECEIVING_BASE_PLATE_PATTERN_REQUIRED_FOR_MANUFACTURING: base_plate"
)


def plan_unconfigured_receiving_base_export_retry(
    errors, flags: Mapping,
) -> tuple[tuple[str, bool], ...] | None:
    """Allow operator-confirmed retry only for the precise unconfigured Base.

    Returning a filtered operator intention does *not* authorize manufacture.
    A caller MUST obtain explicit operator consent and rerun the original
    Engine exporter for every remaining selected physical sheet.
    """
    if not isinstance(flags, Mapping):
        raise TypeError("RECEIVING_BASE_EXPORT_RETRY_FLAGS_REQUIRED")
    flags = normalize_operator_selected_export_flags(flags)
    if not bool(flags.get("base_plate")):
        return None
    if tuple(str(error) for error in errors) != (_UNCONFIGURED_RECEIVING_BASE_ERROR,):
        return None
    return tuple(
        (str(key), False if key == "base_plate" else bool(value))
        for key, value in flags.items()
    )


def require_current_selected_export_operator_source(expected, actual):
    """Compare original operator inputs, including typed physical Door Features."""
    import json
    from .project_feature_codec import _encode
    error = "DXF 即時操作來源已變更，請重新確認尺寸、孔位與出圖選片"
    if expected != actual or not isinstance(expected, Mapping) or not isinstance(actual, Mapping):
        raise ValueError(error)
    # Ordinary mapping/dataclass equality aliases bool with int and may accept
    # a different physical feature type. Reuse the existing saved Feature codec.
    try:
        before = json.dumps(_encode(expected.get("door_layout_features")), sort_keys=True, allow_nan=False)
        after = json.dumps(_encode(actual.get("door_layout_features")), sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(error) from exc
    if before != after:
        raise ValueError(error)


def resolve_saved_vault_marked_endcap_export(
    project_path, snapshot, flags, operator_source, *, live_endcap_controls, expected_sha256=None,
):
    """Authenticate one saved ordinary Vault head or tail through the existing normal output."""
    from hashlib import sha256
    import json
    from pathlib import Path
    from . import manufacturing_api as api
    from .operator_root_marking_store import require_existing_normal_owner_marking_route

    selected = normalize_operator_selected_export_flags(flags)
    owner_keys = require_existing_normal_owner_marking_route(snapshot, flags, ordinary=True)
    if not owner_keys:
        return None
    parts = tuple(key for key, on in selected.items() if on)
    if len(parts) == 2 and set(parts) == {"head", "tail"}:
        parts = ("head", "tail")
    if (parts not in (("head",), ("tail",), ("head", "tail"))
            or (len(parts) == 2 and set(owner_keys) != set(parts))
            or canonical_family_name(snapshot) != "金庫型"
            or api.normalize_quantity_snapshot(snapshot)["quantity"] != api.QuantityModel().snapshot()):
        require_existing_normal_owner_marking_route(snapshot, flags, ordinary=False)
    part_key = parts[0]
    scope = f"VAULT_SAVED_{part_key.upper()}_EXPORT" if len(parts) == 1 else "VAULT_SAVED_ENDCAPS_EXPORT"
    if "tail" in parts:
        from .operator_tail_lower_v import (
            TAIL_LOWER_V_FIRST_BENDS_KEY, TAIL_LOWER_V_ORIGINAL, TAIL_LOWER_V_SNAPSHOT_KEY,
            normalize_operator_tail_lower_v_choice,
        )
        if (normalize_operator_tail_lower_v_choice(snapshot.get(TAIL_LOWER_V_SNAPSHOT_KEY))
                != TAIL_LOWER_V_ORIGINAL or TAIL_LOWER_V_FIRST_BENDS_KEY in snapshot):
            require_existing_normal_owner_marking_route(snapshot, flags, ordinary=False)

    live_family = operator_source["model_selection"]
    if (live_family["reader_present"] is not True
            or canonical_family_name(live_family["value"]) != "金庫型"
            or api.normalize_operator_settings_boolean(operator_source["controls"]["stock"])):
        raise ValueError("ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED: " + ", ".join(owner_keys))
    dimensions = operator_source["dimensions"]
    if (any(key not in snapshot or dimensions.get(key) != snapshot[key]
            for key in ("w", "h", "d", "t", "fw"))
            or any(api.resolve_fold_designer_legacy_numeric_settings(
                       dimensions, part_name=part,
                   ) != api.resolve_fold_designer_legacy_numeric_settings(
                       snapshot, part_name=part,
                   ) for part in (*parts, "box_body"))):
        raise ValueError(f"{scope}_DIMENSIONS_CHANGED")
    if (not isinstance(live_endcap_controls, Mapping)
            or live_endcap_controls.get("assembly_relief") != (snapshot.get("assembly_relief") or {})
            or api.normalize_endcap_fw_state(live_endcap_controls) != api.normalize_endcap_fw_state(snapshot)
            or api.normalize_endcap_bottom_wrap_state({**live_endcap_controls, "model": live_family["value"]})
               != api.normalize_endcap_bottom_wrap_state(snapshot)
            or api.project_manufacturing_scene_joint_source(live_endcap_controls)
               != api.project_manufacturing_scene_joint_source(snapshot)):
        raise ValueError(f"{scope}_CONTROLS_CHANGED")
    if not project_path:
        raise ValueError(f"{scope}_SOURCE_REQUIRED")
    payload = Path(project_path).read_bytes()
    digest = sha256(payload).hexdigest()
    if expected_sha256 is not None and expected_sha256 != digest:
        raise ValueError(f"{scope}_SOURCE_CHANGED")
    saved = api.project_operator_project_for_read(
        api.decode_project_value(json.loads(payload)),
    )["snapshot"]
    # This is the exact saved Project receipt, not a numeric geometry input.
    # Python mapping equality aliases bools with integers (and ints with
    # floats); require the existing typed persisted encoding as well.
    try:
        same_source = (isinstance(snapshot, Mapping) and saved == snapshot
                       and json.dumps(api.encode_project_value(saved), sort_keys=True, allow_nan=False)
                       == json.dumps(api.encode_project_value(dict(snapshot)), sort_keys=True, allow_nan=False))
    except (TypeError, ValueError, OverflowError):
        same_source = False
    if not same_source:
        raise ValueError(f"{scope}_SOURCE_CHANGED")
    geometries = tuple(api.resolve_saved_endcap_copy_geometry(saved, part) for part in parts)
    from dataclasses import replace
    geometry = replace(geometries[0], parts=tuple(part for item in geometries for part in item.parts))
    return digest, saved, geometry


def resolve_saved_vault_marked_head_export(
    project_path, snapshot, flags, operator_source, *, live_head_controls, expected_sha256=None,
):
    """Compatibility entry for the original head-only operation."""
    parts = tuple(key for key, on in normalize_operator_selected_export_flags(flags).items() if on)
    if parts != ("head",):
        from .operator_root_marking_store import require_existing_normal_owner_marking_route
        require_existing_normal_owner_marking_route(snapshot, flags, ordinary=False)
        return None
    return resolve_saved_vault_marked_endcap_export(
        project_path, snapshot, flags, operator_source,
        live_endcap_controls=live_head_controls, expected_sha256=expected_sha256,
    )


def _single_bay_ear_body_owner_scope(snapshot, resolved, flags, auto_side, committed_csv, keys):
    """Narrow composition of two existing physical proofs, not ordinary admission."""
    from .receiving_layout import normalize_receiving_layout
    from .box_body_structure_state import _SIDE_BACK_PIECES
    from .cabinet_types.policy import canonical_family_name

    if (not auto_side or not committed_csv or not keys
            or set(keys) - set(_SIDE_BACK_PIECES)
            or {key for key, on in flags.items() if on} != {"box_body"}
            or snapshot.get("active_mode") != "set_bay"
            or canonical_family_name(snapshot) != "受電箱"):
        return False
    layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
    if sum(len(group["bays"]) for group in layout["sets"]) != 1:
        return False
    return any(part.part_key == "base_plate" or str(part.part_key).startswith("base_plate:nfb_layer:")
               for part in tuple(getattr(resolved, "parts", ()) or ()))


class _SelectedEarOwnerMarkingWitness:
    """Bind original split-piece literal ink to the existing verified EAR bundle."""

    def __init__(self, snapshot, geometry, flags, owner_keys, read_current, *, dimensions, sheet_thickness):
        from copy import deepcopy
        from collections import Counter
        from .operator_persisted_marking_candidate import (
            _prepare_selected_ordinary_marking_batch, _selected_render_signature,
        )
        from .manufacturing_scene_access import replace_owner_render_data
        from .manufacturing_export import resolved_physical_render_parts
        from .manufacturing_export_selection import select_resolved_export_geometry
        from .receiving_ear_side_manufacturing_marking import with_verified_receiving_ear_side_markings

        self._snapshot, self._original, self._read = deepcopy(snapshot), deepcopy(geometry), read_current
        rows, self._ordinary = _prepare_selected_ordinary_marking_batch(
            snapshot, geometry, flags, owner_keys, read_current,
        )
        with_ink = geometry
        for key, _render in rows:
            owner = self._ordinary.owner_row(key)
            if owner is not None:
                owner.assert_render(owner.render)
                with_ink = replace_owner_render_data(with_ink, owner._evidence.part_key, owner.render)
        options = dict(dimensions=dimensions, sheet_thickness=sheet_thickness)
        baseline = select_resolved_export_geometry(
            with_verified_receiving_ear_side_markings(snapshot, geometry, **options), flags,
        )
        self.geometry = with_verified_receiving_ear_side_markings(snapshot, with_ink, **options)
        selected = select_resolved_export_geometry(self.geometry, flags)
        original = dict(resolved_physical_render_parts(baseline))
        final = dict(resolved_physical_render_parts(selected))
        if tuple(original) != tuple(final):
            raise ValueError("EAR_OWNER_MARKING_PHYSICAL_INVENTORY_CHANGED")
        self._marked = {}
        for key, render in final.items():
            before = original[key]
            old, new = Counter(before.scene.primitives), Counter(render.scene.primitives)
            owner = self._ordinary.owner_row(key)
            expected = Counter(owner._evidence.ink) if owner is not None else Counter()
            if (before.material.wkb != render.material.wkb
                    or tuple(before.fold_guides) != tuple(render.fold_guides)
                    or before.unfolded_topology != render.unfolded_topology
                    or old - new or new - old != expected):
                raise ValueError("EAR_OWNER_MARKING_ORIGINAL_PHYSICAL_SOURCE_CHANGED")
            if owner is not None:
                self._marked[key] = render
        self._rows = tuple((key, _selected_render_signature(render)) for key, render in final.items())
        self.assert_current()

    def owns(self, key):
        return key in self._marked

    def assert_render(self, render):
        from .operator_persisted_marking_candidate import _selected_render_signature
        keys = [key for key, item in self._marked.items() if item is render]
        if len(keys) != 1 or dict(self._rows)[keys[0]] != _selected_render_signature(render):
            raise ValueError("EAR_OWNER_MARKING_SELECTED_INK_CHANGED")

    def assert_verified_rows(self, rows):
        from .operator_persisted_marking_candidate import _selected_render_signature
        if tuple((key, _selected_render_signature(render)) for key, _, render in rows) != self._rows:
            raise ValueError("EAR_OWNER_MARKING_BATCH_SOURCE_CHANGED")
        for key, _, render in rows:
            if self.owns(key):
                self.assert_render(render)

    def assert_current(self):
        snapshot, geometry = self._read()
        require_current_selected_export_operator_source(self._snapshot, snapshot)
        if geometry != self._original:
            raise ValueError("EAR_OWNER_MARKING_CURRENT_GEOMETRY_CHANGED")
        self._ordinary.assert_current((snapshot, geometry))


def save_selected_resolved_manufacturing_dxf(
    receiving_snapshot, resolved, flags, folder, *, read_current_owner_source=None,
    owner_guard_sink=None,
):
    """Return verified physical output paths; derive all decisions from source."""
    from . import manufacturing_api
    flags = normalize_operator_selected_export_flags(flags)
    auto_side, committed_csv = selected_export_manufacturing_policy(
        receiving_snapshot, flags,
    )

    from .operator_root_marking_store import (
        require_existing_normal_owner_marking_route, selected_workspace_owner_marking_keys,
    )
    selected_owner_keys = selected_workspace_owner_marking_keys(receiving_snapshot, flags)
    ear_owner_scope = _single_bay_ear_body_owner_scope(
        receiving_snapshot, resolved, flags, auto_side, committed_csv, selected_owner_keys,
    )
    owner_marking_keys = () if ear_owner_scope else require_existing_normal_owner_marking_route(
        receiving_snapshot, flags,
        ordinary=not auto_side and not (committed_csv and bool(flags.get("door") or flags.get("base_plate"))),
    )
    if owner_marking_keys:
        from . import manufacturing_export
        from .operator_persisted_marking_candidate import _prepare_selected_ordinary_marking_batch

        rows, witness = _prepare_selected_ordinary_marking_batch(
            receiving_snapshot, resolved, flags, owner_marking_keys, read_current_owner_source,
        )
        encoded = []
        owned_by_render_id = {}
        for key, render in rows:
            owner_row = witness.owner_row(key)
            if owner_row is not None:
                render = owner_row.render
                owned_by_render_id[id(render)] = owner_row
            name = manufacturing_export.resolved_physical_dxf_filename(
                key, box_body_physical_piece_roles=manufacturing_api._BOX_BODY_PHYSICAL_PIECE_ROLES,
            )
            encoded.append((key, name, render))

        def serialize(render, filename, *, overwrite):
            owner_row = owned_by_render_id.get(id(render))
            if owner_row is None:
                return manufacturing_api.save_part_render_data_dxf(render, filename, overwrite=overwrite)
            manufacturing_api._require_single_part_dxf_source(render, selected_owner_witness=owner_row)
            return manufacturing_export.save_part_render_data_dxf(
                render.scene, filename, serializer=manufacturing_api.save_scene_dxf, overwrite=overwrite,
            )

        if owner_guard_sink is not None and not callable(owner_guard_sink):
            raise ValueError("PHYSICAL_MARKING_OWNER_GUARD_SINK_INVALID")
        byte_seals = []
        outputs = manufacturing_export._save_resolved_rows_atomic(
            encoded, folder, save_part_render_data_dxf=serialize, overwrite=True,
            verify_all_staged=True, _selected_owner_witness=witness,
            _verified_byte_seals_sink=byte_seals.extend if owner_guard_sink is not None else None,
        )
        if owner_guard_sink is not None:
            owner_guard_sink(witness.assert_current, tuple(byte_seals))
        return outputs

    ear_owner_witness = None
    if auto_side:
        from ae_engine.receiving_ear_side_manufacturing_marking import (
            with_verified_receiving_ear_side_markings,
        )
        dimensions = tuple(
            float(receiving_snapshot[key]) for key in ("w", "h", "d")
        )
        sheet_thickness = float(receiving_snapshot["t"])
        unmarked = resolved
        if ear_owner_scope:
            if owner_guard_sink is not None and not callable(owner_guard_sink):
                raise ValueError("PHYSICAL_MARKING_OWNER_GUARD_SINK_INVALID")
            ear_owner_witness = _SelectedEarOwnerMarkingWitness(
                receiving_snapshot, unmarked, flags, selected_owner_keys, read_current_owner_source,
                dimensions=dimensions, sheet_thickness=sheet_thickness,
            )
            resolved = ear_owner_witness.geometry
        else:
            resolved = with_verified_receiving_ear_side_markings(
                receiving_snapshot, unmarked,
                dimensions=dimensions, sheet_thickness=sheet_thickness,
            )
    selected = select_resolved_export_geometry(resolved, flags)
    if not tuple(getattr(selected, "parts", ()) or ()):
        return {}

    # Current submitted Receiving Base Plates own physical fixing sheets.
    # Validate real signed folds / side weld contact before committing those
    # source CUTTING/BEND sheets WITH the ordinary SIDE MARKING in one batch.
    # Historical side-only scenes without an installed base stay compatible.
    physical_base_present = auto_side and any(
        str(getattr(part, "part_key", "")) == "base_plate"
        or str(getattr(part, "part_key", "")).startswith("base_plate:nfb_layer:")
        for part in tuple(getattr(unmarked, "parts", ()) or ())
    )
    if physical_base_present:
        from ae_engine.receiving_fixed_plate_formed_manufacturing import (
            save_verified_receiving_formed_fixing_plate_bundle,
        )
        # Exactly the installed original physical inventory, not merely
        # BODY + CSV DOOR + BASE, may earn a whole-cabinet software MFG-2
        # receipt. Partial selected DXF is still a valid independent export.
        from ae_engine.manufacturing_export import resolved_physical_render_parts
        original_sheets = {
            key for key, _ in resolved_physical_render_parts(unmarked)
        }
        selected_sheets = {
            key for key, _ in resolved_physical_render_parts(selected)
        }
        certify_whole_software = (
            bool(committed_csv)
            and original_sheets == selected_sheets
            and bool(original_sheets)
            # First-family-switch scenes legitimately retain standalone
            # preview pieces. Their selected DXF must still work, but they
            # are NOT a certified whole assembled cabinet.
            and all(
                getattr(p, "placement", None) != "standalone"
                for p in tuple(getattr(unmarked, "parts", ()) or ())
            )
            and bool(flags.get("box_body"))
            and bool(flags.get("door"))
            and bool(flags.get("base_plate"))
        )
        bundle = save_verified_receiving_formed_fixing_plate_bundle(
            receiving_snapshot, unmarked, selected, folder,
            dimensions=dimensions, sheet_thickness=sheet_thickness,
            overwrite=True,
            # #1490: source-complete selected BODY/DOOR/BASE brings its
            # physical PAD into the same atomic DXF set. Other selected
            # sheet combinations remain independently legal.
            require_complete_cabinet_inventory=(
                bool(flags.get("box_body")) and bool(flags.get("door"))
                and bool(flags.get("base_plate")) and bool(committed_csv)
            ),
            certify_software_mfg2=certify_whole_software,
            **({"_selected_owner_witness": ear_owner_witness, "_owner_guard_sink": owner_guard_sink}
               if ear_owner_witness is not None else {}),
        )
        outputs = dict(bundle.output_paths)
        if bundle.software_mfg2_receipt_path:
            outputs["__whd_1490_software_mfg2__"] = (
                bundle.software_mfg2_receipt_path
            )
    elif committed_csv and bool(flags.get("door") or flags.get("base_plate")):
        from ae_engine.receiving_fixed_plate_formed_manufacturing import (
            save_verified_receiving_csv_selected_sheets,
        )
        outputs = save_verified_receiving_csv_selected_sheets(
            receiving_snapshot, resolved, selected, folder,
            overwrite=True,
        )
    else:
        outputs = manufacturing_api.save_resolved_manufacturing_geometry_dxf(
            selected, folder, overwrite=True,
        )
    if auto_side:
        # Independently reopen the actual serialized SIDE drawings and compare
        # every source-world-derived MARKING coordinate before the outer
        # selected-DXF batch can be committed to the operator's folder.
        from ae_engine.receiving_fixed_plate_side_check_dxf import (
            _verified_pair, _readback_marking_lines,
        )
        from ae_engine.manufacturing_scene_access import owner_render_data
        from ae_engine.manufacturing_api import verify_saved_part_render_data_dxf
        receipts, _, _, _ = _verified_pair(
            receiving_snapshot, unmarked,
            dimensions=dimensions, sheet_thickness=sheet_thickness,
            permit_independent_source_marking_crossing=True,
        )
        for side in ("box_body:left_side", "box_body:right_side"):
            physical = owner_render_data(resolved, side)
            # Resolve the actual canonical physical row by its immutable
            # render-data identity, not by a fabricated part_id/filename:
            # BoxBody composite role keys are e.g. box_body:box_body_left_side.
            from ae_engine.manufacturing_export import (
                resolved_physical_render_parts,
            )
            matching_keys = tuple(
                part_id for part_id, render_data
                in resolved_physical_render_parts(selected)
                if render_data is physical and part_id.startswith("box_body:")
            )
            if physical is None or len(matching_keys) != 1:
                raise ValueError("EAR_SIDE_NORMAL_EXPORT_SIDE_OWNER_AMBIGUOUS")
            target = outputs.get(matching_keys[0])
            if not target:
                raise ValueError("EAR_SIDE_NORMAL_EXPORT_SIDE_OUTPUT_MISSING")
            if not verify_saved_part_render_data_dxf(physical, target).ok:
                raise ValueError("EAR_SIDE_NORMAL_EXPORT_SAVED_DXF_INVALID")
            _readback_marking_lines(
                target, (
                    segment
                    for row in receipts if row.side_piece_id == side
                    for segment in row.marking_segments
                ),
                # The NORMAL manufacturing SIDE scene contains both the
                # certified EAR lines and its pre-existing source MARKING.
                # Compare the entire current resolved physical source to the
                # independently reopened DXF, not EAR rows alone. The reader
                # still rejects every unowned or duplicate MARKING LINE.
                check_scene=physical.scene,
            )
    return outputs
