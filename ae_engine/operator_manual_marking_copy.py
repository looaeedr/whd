"""#3414 explicit copy of one saved manual-marking group into another real sheet.

The legacy Receiving LEFT BasePlate path remains cross-project only.
The ordinary EndCap path uses explicit, independently verified physical
owners. A same-named Bay/version must never be inferred from the part name.
The caller selects the destination editor and one saved source file.
No auto-sync and no import of another project's manufacturing permission.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from .operator_manual_marking import is_manual_round_mark
from .sheetmetal_feature_core import ProfileFeature


# Only the three existing, independently verified side/back physical pieces.
_BOX_BODY_COPY_PIECES = ("box_body:left_side", "box_body:back", "box_body:right_side")


def _file_identity(path, digest, role):
    if not isinstance(path, (str, Path)):
        raise ValueError("MANUAL_COPY_" + role + "_PROJECT_REQUIRED")
    target = Path(path).resolve(strict=True)
    if target.suffix.lower() != ".p6fold" or not target.is_file():
        raise ValueError("MANUAL_COPY_" + role + "_PROJECT_REQUIRED")
    raw = target.read_bytes()
    if not isinstance(digest, str) or digest != sha256(raw).hexdigest():
        raise ValueError("MANUAL_COPY_" + role + "_SAVED_SOURCE_CHANGED")
    return str(target), raw


def _bound_project_snapshot(raw, claimed, role):
    """Decode the same hash-verified bytes using the existing project API."""
    from . import manufacturing_api as api

    try:
        decoded = api.decode_project_value(json.loads(raw.decode("utf-8")))
        saved = api.project_operator_project_for_read(decoded)["snapshot"]
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise ValueError("MANUAL_COPY_" + role + "_SAVED_PROJECT_INVALID") from error
    # Keep mapping equality and bind the typed canonical saved encoding too.
    # Python equality alone accepts True == 1 and False == 0, even inside
    # saved owner records. Neither a source nor target claim may use aliases.
    try:
        same = (isinstance(claimed, Mapping) and saved == claimed
                and json.dumps(api.encode_project_value(saved), sort_keys=True, allow_nan=False)
                == json.dumps(api.encode_project_value(dict(claimed)), sort_keys=True, allow_nan=False))
    except (TypeError, ValueError, OverflowError):
        same = False
    if not same:
        raise ValueError("MANUAL_COPY_" + role + "_SAVED_SNAPSHOT_MISMATCH")
    return saved


def _resolve_bound_saved_marking_geometry(
    saved, key, resolve_saved_geometry, version_id=None, *, source_owner_receipt=None,
):
    """Ask the trusted adapter only after the same bytes have been decoded.

    A saved FinalScene is not a project authority. This private port takes
    actual decoded project inputs and an explicit part; the GUI must not
    implement this port by substituting its current live target or cached DXF.
    """
    from copy import deepcopy
    from .custom_part_catalog import is_custom_part
    if is_custom_part(key):
        from . import manufacturing_api as api
        from .custom_fold_api import custom_saved_part_inputs
        profiles, features = custom_saved_part_inputs(saved, key)
        render = api.build_part_render_data(api.custom_part_spec(
            saved, key, profiles=profiles, features=features,
        ))
        return api.selected_normal_marking_inventory(key, render)
    from .receiving_saved_c_divider_source import (
        is_c_divider_source_guard_key, resolve_saved_receiving_c_divider_source,
    )

    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    if key == UPPER_PANEL_KEY:
        if version_id is not None:
            raise ValueError("MANUAL_COPY_QUANTITY_VERSION_UNAVAILABLE")
        from .receiving_inner_door_editor import (
            resolve_saved_receiving_upper_panel_source,
            resolve_saved_receiving_upper_panel_source_for_owner,
        )
        if source_owner_receipt is None:
            _, geometry = resolve_saved_receiving_upper_panel_source(saved, key)
        else:
            _, geometry = resolve_saved_receiving_upper_panel_source_for_owner(
                saved, key, expected_owner=source_owner_receipt)
        return geometry
    if is_c_divider_source_guard_key(key):
        if version_id is not None:
            raise ValueError("MANUAL_COPY_QUANTITY_VERSION_UNAVAILABLE")
        # Saved C stock is replayed by its own canonical four-input owner.
        # A caller-supplied render callback cannot substitute another Bay.
        _, geometry = resolve_saved_receiving_c_divider_source(saved, key)
        return geometry
    from .receiving_upper_inner_top_frame_owner import (
        TOP_FRAME_KEY, ReceivingUpperTopFrameOwnerReceipt,
        open_receiving_upper_top_frame_owner_receipt,
        resolve_saved_upper_top_frame_stock, resolve_saved_upper_top_frame_stock_for_owner,
    )
    if key == TOP_FRAME_KEY:
        if version_id is not None:
            raise ValueError("MANUAL_COPY_QUANTITY_VERSION_UNAVAILABLE")
        from . import manufacturing_api as api
        if source_owner_receipt is None:
            owner = open_receiving_upper_top_frame_owner_receipt(saved, key, set_index=0, bay_index=0)
            canonical = resolve_saved_upper_top_frame_stock(saved, key, expected_owner=owner)
        else:
            if not isinstance(source_owner_receipt, ReceivingUpperTopFrameOwnerReceipt):
                raise ValueError("MANUAL_COPY_TOP_FRAME_SOURCE_OWNER_UNRESOLVED")
            canonical = resolve_saved_upper_top_frame_stock_for_owner(
                saved, key, expected_owner=source_owner_receipt,
            )
        return api.selected_normal_marking_inventory(key, canonical)
    from .receiving_upper_inner_side_frame_marking import is_upper_side_frame_marking_key
    if is_upper_side_frame_marking_key(key):
        if version_id is not None:
            raise ValueError("MANUAL_COPY_QUANTITY_VERSION_UNAVAILABLE")
        from . import manufacturing_api as api
        from .receiving_upper_inner_side_frame_owner import (
            open_receiving_upper_side_frame_owner_receipt,
            open_saved_upper_side_frame_owner_receipt_by_identity,
            locate_saved_upper_side_frame_owner,
            resolve_saved_upper_side_frame_stock,
            resolve_saved_upper_side_frame_stock_for_bay,
        )
        if source_owner_receipt is None:
            # Keep the original one-Bay route intact for existing callers.
            set_index, bay_index = 0, 0
            owner = open_receiving_upper_side_frame_owner_receipt(
                saved, key, set_index=set_index, bay_index=bay_index,
            )
            canonical = resolve_saved_upper_side_frame_stock(
                saved, key, expected_owner=owner,
            )
        else:
            from .receiving_upper_inner_side_frame_owner import ReceivingUpperSideFrameOwnerReceipt
            if (not isinstance(source_owner_receipt, ReceivingUpperSideFrameOwnerReceipt)
                    or source_owner_receipt.part_key != key):
                raise ValueError("MANUAL_COPY_SIDE_FRAME_SOURCE_OWNER_UNRESOLVED")
            set_index, bay_index = locate_saved_upper_side_frame_owner(
                saved, source_owner_receipt,
            )
            owner = open_saved_upper_side_frame_owner_receipt_by_identity(
                saved, source_owner_receipt,
            )
            canonical = resolve_saved_upper_side_frame_stock_for_bay(
                saved, key, expected_owner=owner,
                set_index=set_index, bay_index=bay_index,
            )
        geometry = api.selected_normal_marking_inventory(key, canonical)
        api.require_saved_receiving_upper_side_frame_source(
            saved, geometry, key, expected_owner=owner,
            set_index=set_index, bay_index=bay_index,
        )
        return geometry
    if not callable(resolve_saved_geometry):
        raise TypeError("MANUAL_COPY_CANONICAL_SAVED_RENDER_REQUIRED")
    if version_id is not None and key in ("head", "tail"):
        from .receiving_quantity_versions import QuantityModel, normalize_quantity_snapshot

        if version_id not in {vid for vid, _ in list_ordinary_marking_copy_versions(saved, key)}:
            raise ValueError("MANUAL_COPY_EXPLICIT_QUANTITY_VERSION_REQUIRED")
        model = QuantityModel.from_payload(saved["quantity"])
        model.select(version_id)
        saved = normalize_quantity_snapshot({**saved, "quantity": model.snapshot()})
    return resolve_saved_geometry(deepcopy(saved), key)


def list_ordinary_marking_copy_versions(snapshot, part_key):
    """Return the existing project version choices; never guess a donor."""
    from .operator_quantity_marking_owner import uses_quantity_physical_marking_editor
    from .receiving_quantity_versions import QuantityModel

    if part_key not in {"head", "tail", "door", "base_plate"} or not uses_quantity_physical_marking_editor(snapshot, part_key):
        return ()
    model = QuantityModel.from_payload(snapshot["quantity"])
    return tuple((row["version_id"], row["piece_count"])
                 for row in model.snapshot()["versions"])


def _read_ordinary_copy_owner(snapshot, geometry, key, version_id, *, require_selected=False, allow_unowned=False):
    from .operator_quantity_marking_owner import open_quantity_physical_marking
    from .operator_root_marking_store import open_workspace_owner_marking_draft
    from .operator_selected_marking_receipt import open_selected_ordinary_marking_modal_source
    from .receiving_quantity_versions import QuantityModel

    versions = list_ordinary_marking_copy_versions(snapshot, key)
    if versions:
        if version_id not in {identity for identity, _ in versions}:
            raise ValueError("MANUAL_COPY_EXPLICIT_QUANTITY_VERSION_REQUIRED")
        model = QuantityModel.from_payload(snapshot["quantity"])
        if require_selected and model.selected_version_id != version_id:
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
        model.select(version_id)
        scoped = {**snapshot, "quantity": model.snapshot()}
        opening = open_quantity_physical_marking(scoped, geometry, key)
        marks = () if opening.saved_record is None else opening.saved_record["features"]
        receipt = opening.stock
    else:
        if version_id is not None:
            raise ValueError("MANUAL_COPY_QUANTITY_VERSION_UNAVAILABLE")
        receipt = open_selected_ordinary_marking_modal_source(snapshot, geometry, key)
        marks = (() if receipt.owner_id is None else
                 open_workspace_owner_marking_draft(snapshot, receipt).saved_marks)
    if receipt.output_capability != "verified_normal" or (receipt.owner_id is None and not allow_unowned):
        raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
    return receipt, tuple(marks)


def _read_selected_side_frame_copy_target(
    snapshot, key, *, expected_owner, require_selected,
):
    """Read one explicit side-frame owner for the existing ordinary copy lane."""
    from . import manufacturing_api as api
    from .receiving_upper_inner_side_frame_marking import (
        _open_saved_side_frame_marking_draft,
        select_saved_selected_side_frame_marking_owner,
    )
    from .receiving_upper_inner_side_frame_owner import (
        open_saved_upper_side_frame_owner_receipt_by_identity,
    )

    if require_selected:
        owner = select_saved_selected_side_frame_marking_owner(snapshot, part_key=key)
        if owner is None or owner != expected_owner:
            raise ValueError("MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED")
        receipt, draft = api.open_selected_side_frame_marking_draft(snapshot, owner)
    else:
        owner = open_saved_upper_side_frame_owner_receipt_by_identity(snapshot, expected_owner)
        receipt, draft = _open_saved_side_frame_marking_draft(snapshot, owner)
    if (receipt.part_key != key or receipt.owner_id != owner.owner_id
            or receipt.output_capability != "verified_normal" or not receipt.marking_only):
        raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
    return owner, receipt, tuple(draft.saved_marks)


def _read_copy_source_owner(snapshot, geometry, key, version_id, *, source_owner_receipt=None):
    """A custom donor can prove saved ink without becoming a normal marked sink."""
    from .custom_part_catalog import is_custom_part, resolve_custom_part_catalog

    from .receiving_upper_inner_side_frame_marking import is_upper_side_frame_marking_key
    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY
    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    from .physical_part_identity import is_box_body_physical_piece_key
    if is_box_body_physical_piece_key(key):
        if version_id is not None or source_owner_receipt is not None:
            raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
        from .operator_box_body_piece_marking import open_box_body_piece_marking_modal_source
        from .physical_sheet_editor_context import resolve_box_body_piece_manufacturing_witness

        if "box_body_structure" not in snapshot:
            nested = snapshot.get("workspace") or {}
            if isinstance(nested, Mapping) and isinstance(nested.get("box_body_structure"), Mapping):
                snapshot = {**snapshot, "box_body_structure": nested["box_body_structure"]}
        draft, receipt = open_box_body_piece_marking_modal_source(snapshot, geometry, key)
        physical_key, _render = resolve_box_body_piece_manufacturing_witness(geometry, key)
        if (draft.physical_key != physical_key or receipt.part_key != key
                or receipt.owner_id != draft.owner_id
                or receipt.source_sha256 != draft.source_sha256
                or receipt.output_capability != "verified_normal"):
            raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
        return receipt, tuple(draft.saved_marks)
    if source_owner_receipt is not None and key in (TOP_FRAME_KEY, UPPER_PANEL_KEY):
        if version_id is not None:
            raise ValueError("MANUAL_COPY_QUANTITY_VERSION_UNAVAILABLE")
        # This is only the saved donor reader. The root editor and selected
        # manufacturing export continue to enforce their original scope.
        from . import manufacturing_api as api
        from .receiving_upper_inner_top_frame_owner import (
            ReceivingUpperTopFrameOwnerReceipt, resolve_saved_upper_top_frame_stock_for_owner,
        )
        from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt, _source_sha256
        from .operator_persisted_marking_candidate import _verify_original
        from .operator_root_marking_store import read_workspace_marking_owner_record

        if key == TOP_FRAME_KEY:
            if not isinstance(source_owner_receipt, ReceivingUpperTopFrameOwnerReceipt):
                raise ValueError("MANUAL_COPY_TOP_FRAME_SOURCE_OWNER_UNRESOLVED")
            canonical = resolve_saved_upper_top_frame_stock_for_owner(
                snapshot, key, expected_owner=source_owner_receipt)
            mismatch = "TOP_FRAME_SAVED_SOURCE_MISMATCH"
        else:
            from .receiving_inner_door_editor import resolve_saved_receiving_upper_panel_source_for_owner
            _, canonical_geometry = resolve_saved_receiving_upper_panel_source_for_owner(
                snapshot, key, expected_owner=source_owner_receipt)
            canonical = api.open_selected_physical_marking_preview(canonical_geometry, key)._render
            mismatch = "RECEIVING_UPPER_PANEL_SAVED_SOURCE_MISMATCH"
        selected = api.open_selected_physical_marking_preview(geometry, key)
        if selected._render != canonical:
            raise ValueError(mismatch)
        _verify_original(selected._render)
        receipt = SelectedPhysicalMarkingReceipt(
            key, source_owner_receipt.owner_id, selected, "verified_normal",
            _source_sha256(snapshot, selected, include_original_ink=True), marking_only=True,
        )
        record = read_workspace_marking_owner_record(snapshot, receipt.owner_id)
        if record is not None and record["source_sha256"] != receipt.source_sha256:
            raise ValueError("ROOT_MARKING_SOURCE_STALE")
        return receipt, () if record is None else tuple(receipt.validate(record["features"]))

    if source_owner_receipt is not None:
        if not is_upper_side_frame_marking_key(key):
            raise ValueError("MANUAL_COPY_SIDE_FRAME_SOURCE_OWNER_UNRESOLVED")
        from .receiving_upper_inner_side_frame_owner import (
            ReceivingUpperSideFrameOwnerReceipt,
            open_saved_upper_side_frame_owner_receipt_by_identity,
        )
        from .receiving_upper_inner_side_frame_marking import _open_saved_side_frame_marking_draft

        if (not isinstance(source_owner_receipt, ReceivingUpperSideFrameOwnerReceipt)
                or source_owner_receipt.part_key != key):
            raise ValueError("MANUAL_COPY_SIDE_FRAME_SOURCE_OWNER_UNRESOLVED")
        owner = open_saved_upper_side_frame_owner_receipt_by_identity(
            snapshot, source_owner_receipt,
        )
        receipt, draft = _open_saved_side_frame_marking_draft(snapshot, owner)
        if (receipt.part_key != key or receipt.owner_id != owner.owner_id
                or receipt.output_capability != "verified_normal" or not receipt.marking_only):
            raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
        return receipt, tuple(draft.saved_marks)

    if not is_custom_part(key):
        return _read_ordinary_copy_owner(snapshot, geometry, key, version_id)

    from . import manufacturing_api as api
    from .cabinet_types.policy import canonical_family_name
    from .operator_persisted_marking_candidate import require_ordinary_selected_marking_stock, _verify_original
    from .operator_root_marking_store import open_workspace_owner_marking_draft
    from .receiving_quantity_versions import QuantityModel

    item = resolve_custom_part_catalog(snapshot).get(key)
    if (item is None or item["per_box_count"] != 1 or version_id is not None
            or canonical_family_name(snapshot) != "金庫型"):
        raise ValueError("MANUAL_COPY_CUSTOM_SINGLE_SOURCE_REQUIRED")
    if snapshot.get("quantity") is not None:
        rows = QuantityModel.from_payload(snapshot["quantity"]).snapshot()["versions"]
        if len(rows) != 1 or rows[0]["piece_count"] != 1:
            raise ValueError("MANUAL_COPY_CUSTOM_SINGLE_SOURCE_REQUIRED")
    # Standalone only: do not replay an unplaced custom blank as stock of
    # an asserted assembly. Use the existing graph owner's rejection.
    workspace = snapshot.get("workspace") or {}
    if any(key in (row.get("assembly_placements") or {}) for row in (snapshot, workspace)):
        raise ValueError("MANUAL_COPY_CUSTOM_SINGLE_SOURCE_REQUIRED")
    api.resolve_manufacturing_joint_graph(
        snapshot, snapshot.get("existing_parts", workspace.get("existing_parts", ())),
    )
    selected = require_ordinary_selected_marking_stock(snapshot, geometry, key)
    receipt = api.open_physical_sheet_marking(key, snapshot=snapshot, geometry=geometry)
    if receipt.output_capability != "check_only" or receipt.owner_id != item.get("physical_owner_id"):
        raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
    draft = open_workspace_owner_marking_draft(snapshot, receipt)
    _verify_original(selected._render)
    return receipt, tuple(draft.saved_marks)


def _open_ordinary_saved_copy_source(
    *, source_snapshot, source_project_path, source_project_sha256,
    source_part_key, resolve_saved_geometry, source_version_id=None,
    source_owner_receipt=None,
):
    """Read one explicitly selected ordinary sheet, bound to saved bytes and ink.

    Geometry must come from the existing canonical selected-part resolver.
    Its source seal then has to equal the persisted physical owner's mark
    record. This helper grants no publication or placement capability.
    """
    from .receiving_saved_c_divider_source import is_c_divider_source_guard_key
    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY
    from .receiving_upper_inner_side_frame_marking import is_upper_side_frame_marking_key
    from .custom_part_catalog import is_custom_part
    from .physical_part_identity import is_box_body_physical_piece_key
    if (not is_custom_part(source_part_key)
            and not is_c_divider_source_guard_key(source_part_key)
            and not is_upper_side_frame_marking_key(source_part_key)
            and not is_box_body_physical_piece_key(source_part_key)
            and source_part_key not in ("head", "tail", "door", "base_plate", UPPER_PANEL_KEY, TOP_FRAME_KEY)):
        raise ValueError("MANUAL_COPY_EXPLICIT_ORDINARY_SOURCE_REQUIRED")
    path, raw = _file_identity(source_project_path, source_project_sha256, "SOURCE")
    saved = _bound_project_snapshot(raw, source_snapshot, "SOURCE")
    source_geometry = _resolve_bound_saved_marking_geometry(
        saved, source_part_key, resolve_saved_geometry, source_version_id,
        source_owner_receipt=source_owner_receipt,
    )
    receipt, marks = _read_copy_source_owner(
        saved, source_geometry, source_part_key, source_version_id,
        source_owner_receipt=source_owner_receipt,
    )
    if not marks:
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_MISSING")
    return path, receipt, marks


def _unique_single_sheet(snapshot, role):
    if not isinstance(snapshot, Mapping):
        raise ValueError("MANUAL_COPY_" + role + "_SNAPSHOT_REQUIRED")
    # Project readback legitimately projects the persisted Set1/Bay1
    # as a *transient* runtime selection, even for one legacy BasePlate.
    # Prove that selection matches its only true saved physical owner.
    # Multiple bays/sets are unsupported, never mapped by shared part name.
    if snapshot.get("active_mode") == "quantity":
        raise ValueError("MANUAL_COPY_VERSION_OWNER_UNRESOLVED")
    layout = snapshot.get("receiving_layout") or {}
    if not isinstance(layout, Mapping):
        raise ValueError("MANUAL_COPY_SET_BAY_OWNER_UNRESOLVED")
    sets = tuple(layout.get("sets") or ())
    if len(sets) != 1 or not isinstance(sets[0], Mapping):
        raise ValueError("MANUAL_COPY_SET_BAY_OWNER_UNRESOLVED")
    bays = tuple(sets[0].get("bays") or ())
    if len(bays) != 1 or not isinstance(bays[0], Mapping):
        raise ValueError("MANUAL_COPY_SET_BAY_OWNER_UNRESOLVED")
    active = snapshot.get("_receiving_runtime_selection")
    if active is not None and (
        not isinstance(active, Mapping)
        or active.get("set_index") != 0 or active.get("bay_index") != 0
        or active.get("set_id") != sets[0].get("stable_id")
        or active.get("bay_id") != bays[0].get("stable_id")
        or set(active) != {"set_index", "bay_index", "set_id", "bay_id"}
    ):
        raise ValueError("MANUAL_COPY_SET_BAY_OWNER_UNRESOLVED")
    quantity = snapshot.get("quantity") or {}
    if isinstance(quantity, Mapping) and len(tuple(quantity.get("versions") or ())) > 1:
        raise ValueError("MANUAL_COPY_VERSION_OWNER_UNRESOLVED")
    for key in ("model", "w", "h", "t", "fw", "receiving_base_plate"):
        if key not in snapshot:
            raise ValueError("MANUAL_COPY_" + role + "_ORIGINAL_SOURCE_MISSING")
    if not isinstance(snapshot["receiving_base_plate"], Mapping):
        raise ValueError("MANUAL_COPY_" + role + "_ORIGINAL_SOURCE_MISSING")
    return snapshot


def _saved_source_features(snapshot):
    all_features = snapshot.get("part_features") or {}
    if not isinstance(all_features, Mapping):
        raise ValueError("MANUAL_COPY_SOURCE_SAVED_MARKING_MISSING")
    features = tuple(all_features.get("base_plate", ()))
    workspace = snapshot.get("workspace") or {}
    if isinstance(workspace, Mapping):
        other = workspace.get("part_features")
        if isinstance(other, Mapping) and "base_plate" in other and (
            tuple(other["base_plate"]) != features
        ):
            raise ValueError("MANUAL_COPY_SOURCE_WORKSPACE_MARKING_DRIFT")
    from . import manufacturing_api as api
    owner = api.resolve_workspace_physical_root_owner(snapshot, "base_plate")
    record = api.read_workspace_marking_owner_record(snapshot, owner) if owner is not None else None
    if record is None:
        if "base_plate" not in all_features:
            raise ValueError("MANUAL_COPY_SOURCE_SAVED_MARKING_MISSING")
        return features  # untouched legacy role transport
    if any(api.is_manual_mark(f) for f in features):
        raise ValueError("PHYSICAL_MARKING_LEGACY_ROLE_MARKS_UNBOUND")
    from .contracts import ManufacturingContext
    source = api.build_part_render_data(
        _base_part_spec(snapshot, features),
        ManufacturingContext(resource_root=Path(__file__).resolve().parents[1]),
    )
    geometry = api.selected_normal_marking_inventory("base_plate", source)
    receipt = api.open_physical_sheet_marking("base_plate", snapshot=snapshot, geometry=geometry)
    if receipt.output_capability != "existing_normal":
        raise ValueError("PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED")
    saved = api.open_workspace_owner_marking_draft(snapshot, receipt)
    return (*features, *saved.saved_marks)


def list_saved_manual_marking_copy_groups(*, source_snapshot, source_project_path,
                                          source_project_sha256):
    """List IDs from the same byte-bound physical source that Copy will recheck."""
    from .operator_manual_marking_groups import group_parameters, is_manual_group

    _unique_single_sheet(source_snapshot, "SOURCE")
    _file, raw = _file_identity(source_project_path, source_project_sha256, "SOURCE")
    saved = _bound_project_snapshot(raw, source_snapshot, "SOURCE")
    rows = _saved_source_features(saved)
    return tuple(group_parameters(row)["group_id"] for row in rows if is_manual_group(row))


def project_live_manual_marking_copy_target_state(snapshot, part_key, *, editor_features=None):
    """Compare role holes and saved owner marks independently for the open target."""
    from .operator_manual_marking import is_manual_mark
    from .operator_root_marking_store import read_workspace_marking_owner_record
    from .workspace_state import resolve_workspace_physical_root_owner

    error = "MANUAL_COPY_TARGET_EDITOR_SESSION_STALE"
    if not isinstance(snapshot, Mapping) or part_key != "base_plate":
        raise ValueError(error)
    role = snapshot.get("part_features") or {}
    if not isinstance(role, Mapping):
        raise ValueError(error)
    role_features = tuple(role.get(part_key, ()))
    owner = resolve_workspace_physical_root_owner(snapshot, part_key)
    saved = read_workspace_marking_owner_record(snapshot, owner) if owner else None
    if saved is not None and any(is_manual_mark(row) for row in role_features):
        raise ValueError(error)
    marks = () if saved is None else saved["features"]
    if editor_features is not None and tuple(editor_features) != (*role_features, *marks):
        raise ValueError(error)
    return owner, role_features, saved


def _base_part_spec(snapshot, features):
    from . import manufacturing_api as api
    values, policy = api.resolve_fold_designer_base_plate_source(
        "base_plate", snapshot,
        width=snapshot["w"], height=snapshot["h"],
        thickness=snapshot["t"], frame_width=snapshot["fw"],
        model_name=snapshot["model"], corner_policy=None,
    )
    if policy is not None:
        raise ValueError("MANUAL_COPY_PHYSICAL_CORNER_POLICY_UNSUPPORTED")
    spec = api.build_base_plate_operator_part_spec(
        values, features=tuple(features), corner_policy=policy,
    )
    from .operator_manual_marking import require_first_sheet_manual_marking_spec
    require_first_sheet_manual_marking_spec(spec)
    return spec


def _live_owner_scope(snapshot):
    """Read actual canonical single-Bay ownership, never a GUI label."""
    from .cabinet_types.policy import canonical_family_name
    from .receiving_layout import normalize_receiving_layout
    if (not isinstance(snapshot, Mapping)
            or canonical_family_name(snapshot) != "受電箱"
            or snapshot.get("active_mode") == "quantity"):
        raise ValueError("MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED")
    layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
    sets = layout["sets"]
    if len(sets) != 1 or len(sets[0]["bays"]) != 1:
        raise ValueError("MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED")
    bay = sets[0]["bays"][0]
    return (sets[0]["stable_id"], bay["stable_id"],
            layout.get("base_plate_owner_namespace"), bay.get("base_plate_owner_id"),
            layout.get("next_panel_number"), layout.get("next_base_plate_owner_generation"))


def verify_saved_manual_marking_copy_sources(
    *, source_snapshot, source_project_path, source_project_sha256,
    target_snapshot, target_project_path, target_project_sha256,
    target_context, source_group_id, target_live_snapshot=None,
):
    """Revalidate the two saved byte-bound sources and the selected live sheet.

    No feature is inserted, and the source's old position is not tested
    against the destination. Reuse at selection, placement and confirmation.
    """
    from . import manufacturing_api as api
    from .contracts import ManufacturingContext
    from .operator_manual_marking import require_first_sheet_manual_marking_render

    source_file, source_bytes = _file_identity(
        source_project_path, source_project_sha256, "SOURCE",
    )
    target_file, target_bytes = _file_identity(
        target_project_path, target_project_sha256, "TARGET",
    )
    if source_file == target_file:
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_PROJECT")
    # Preserve the scoped error for existing callers supplying an invalid
    # claim; no geometry is resolved from that claim before byte binding.
    _unique_single_sheet(source_snapshot, "SOURCE")
    _unique_single_sheet(target_snapshot, "TARGET")
    _saved_source_features(source_snapshot)
    source = _bound_project_snapshot(source_bytes, source_snapshot, "SOURCE")
    target = _bound_project_snapshot(target_bytes, target_snapshot, "TARGET")
    if target_live_snapshot is not None and (
        _live_owner_scope(target_live_snapshot) != _live_owner_scope(target)
    ):
        raise ValueError("MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED")
    original = _saved_source_features(source)
    from .workspace_state import resolve_workspace_physical_root_owner
    source_owner = resolve_workspace_physical_root_owner(source, "base_plate")
    if source_owner is not None and (
        source_owner == resolve_workspace_physical_root_owner(target, "base_plate")
        or source_owner == resolve_workspace_physical_root_owner(target_live_snapshot, "base_plate")
    ):
        # Save As does not create a different physical occupant. Older
        # ownerless files continue through their existing scoped witnesses.
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
    if not isinstance(source_group_id, str) or not source_group_id:
        raise ValueError("MANUAL_COPY_EXPLICIT_GROUP_ID_REQUIRED")
    source_rows = [f for f in original if api.is_manual_group(f)
                   and api.group_parameters(f)["group_id"] == source_group_id]
    if len(source_rows) != 1:
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    if (target_context is None
            or target_context.part_key != "base_plate"):
        raise ValueError("MANUAL_COPY_TARGET_PHYSICAL_OWNER_UNRESOLVED")
    require_first_sheet_manual_marking_render(
        "base_plate", target_context.render_data,
    )

    resource = ManufacturingContext(resource_root=Path(__file__).resolve().parents[1])
    source_render = api.build_part_render_data(
        _base_part_spec(source, original), resource,
    )
    from .operator_manual_marking import verify_manual_marking_output
    verify_manual_marking_output(source_render)
    source_context = api.resolve_physical_sheet_editor_context(
        "base_plate", source_render,
    )
    api.propose_operator_physical_sheet_hole_features(
        "base_plate", source_context, original,
    )

    # Re-resolve the saved TARGET source, not a reused "base_plate" label
    # from another file or Bay. Uncommitted dimensions cannot be silently
    # mistaken for the saved physical sheet.
    target_render = api.build_part_render_data(
        _base_part_spec(target, ()), resource,
    )
    require_first_sheet_manual_marking_render("base_plate", target_render)
    if (target_render.unfolded_topology != target_context.render_data.unfolded_topology
            or not target_render.material.equals(target_context.render_data.material)
            or tuple(row for row in target_render.scene.primitives
                     if row.layer in ("CUTTING", "BEND", "BLIND_HOLE"))
            != tuple(row for row in target_context.render_data.scene.primitives
                     if row.layer in ("CUTTING", "BEND", "BLIND_HOLE"))):
        raise ValueError("MANUAL_COPY_TARGET_SAVED_PHYSICAL_SOURCE_CHANGED")

    return source_rows[0]


class ManualCopyPlacementRejected(ValueError):
    """Only a rejected candidate on an already verified physical target.

    Source/owner/session failures and invalid pre-existing target features
    are intentionally not classified as retryable placement errors.
    """


def _clone_copy_group(group, source_group_id, target_position):
    from . import manufacturing_api as api
    from .operator_manual_marking_groups import _rebuild
    from .sheetmetal_geometry import Vec2

    if not isinstance(target_position, Vec2):
        raise ValueError("MANUAL_COPY_TARGET_POSITION_REQUIRED")
    params = dict(api.group_parameters(group))
    # Single L uses its real turn point, cross its real intersection.
    # Pair/four-corner L use the nominal group center. Preserve all local
    # member offsets, rotation, mirror and dash phase.
    anchor = group.offset
    if params["kind"] in ("l", "cross"):
        anchor = api.group_member_world_points(group)[0][1]
    offset = Vec2(target_position.x + group.offset.x - anchor.x,
                  target_position.y + group.offset.y - anchor.y)
    params["group_id"] = uuid4().hex
    clone = _rebuild(replace(group, offset=offset, source_params=()), params)
    if (api.group_parameters(clone)["group_id"] == source_group_id
            or clone is group or not isinstance(clone, ProfileFeature)):
        raise ValueError("MANUAL_COPY_NEW_GROUP_ID_REQUIRED")
    return clone


def _is_upper_side_frame_copy_target(part_key):
    from .receiving_upper_inner_side_frame_owner import KEYS
    return part_key in (KEYS["left"], KEYS["right"])


def supports_saved_upper_side_frame_copy_target(receipt):
    """Present Copy only for the already verified single upper-side-frame editor.

    Placement and confirmation independently reopen the saved and live stock.
    A presentation capability is not a new manufacturing admission.
    """
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
    return (isinstance(receipt, SelectedPhysicalMarkingReceipt)
            and _is_upper_side_frame_copy_target(receipt.part_key)
            and bool(receipt.owner_id) and receipt.marking_only
            and receipt.output_capability == "verified_normal")


def supports_saved_upper_top_frame_copy_target(receipt):
    """Expose Copy only on the existing verified, marking-only top-frame editor."""
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY
    return (isinstance(receipt, SelectedPhysicalMarkingReceipt)
            and receipt.part_key == TOP_FRAME_KEY and bool(receipt.owner_id)
            and receipt.marking_only and receipt.output_capability == "verified_normal")


def supports_saved_left_side_frame_copy_target(receipt):
    """Retain the existing side-specific capability for callers."""
    from .receiving_upper_inner_side_frame_owner import KEYS
    return supports_saved_upper_side_frame_copy_target(receipt) and receipt.part_key == KEYS["left"]


def supports_saved_box_body_piece_copy_target(receipt):
    """Only the current ordinary split-body editor can receive copied ink."""
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
    return (isinstance(receipt, SelectedPhysicalMarkingReceipt)
            and receipt.part_key in _BOX_BODY_COPY_PIECES
            and not receipt.marking_only
            and receipt.output_capability == "verified_normal")


def _open_saved_box_body_copy_target(saved, live, geometry, key, opened, version):
    from .operator_box_body_piece_marking import open_box_body_piece_marking_modal_source
    from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
    if (version is not None or not supports_saved_box_body_piece_copy_target(opened)
            or opened.part_key != key):
        raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    # The persisted project carries the structure inside the workspace. Live
    # editor state is authoritative for the current occupancy and its marks.
    def normalized(snapshot):
        nested = snapshot.get("workspace") or {}
        return {**snapshot, "box_body_structure":
                snapshot.get("box_body_structure", nested.get("box_body_structure"))}
    saved, live = normalized(saved), normalized(live)
    if saved["box_body_structure"] != live["box_body_structure"]:
        raise ValueError("MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED")
    saved_geometry = resolve_saved_ordinary_copy_geometry(saved, key)
    saved_draft, saved_receipt = open_box_body_piece_marking_modal_source(saved, saved_geometry, key)
    live_draft, current = open_box_body_piece_marking_modal_source(live, geometry, key)
    if (saved_draft != live_draft or opened.owner_id != current.owner_id
            or opened.source_sha256 != current.source_sha256
            or opened.context.part_key != key
            or opened.context.render_data != current.context.render_data):
        raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    return current


def _open_ordinary_saved_copy_target(
    *, target_snapshot, target_project_path, target_project_sha256,
    target_part_key, resolve_saved_geometry, target_live_snapshot, target_live_geometry,
    target_version_id=None, target_opened_receipt=None,
):
    """Match an explicitly selected live ordinary sheet to its saved stock."""
    from .receiving_saved_c_divider_source import is_c_divider_source_guard_key
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt

    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY

    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY

    from .custom_part_catalog import is_custom_part
    custom_target = is_custom_part(target_part_key)
    derived_target = (is_c_divider_source_guard_key(target_part_key) or target_part_key in (UPPER_PANEL_KEY, TOP_FRAME_KEY)
                      or _is_upper_side_frame_copy_target(target_part_key))
    if not custom_target and not derived_target and target_part_key not in ("head", "tail", "door", "base_plate", *_BOX_BODY_COPY_PIECES):
        raise ValueError("MANUAL_COPY_EXPLICIT_ORDINARY_TARGET_REQUIRED")
    path, raw = _file_identity(target_project_path, target_project_sha256, "TARGET")
    saved = _bound_project_snapshot(raw, target_snapshot, "TARGET")
    if target_part_key in _BOX_BODY_COPY_PIECES:
        return path, _open_saved_box_body_copy_target(
            saved, target_live_snapshot, target_live_geometry, target_part_key,
            target_opened_receipt, target_version_id,
        )
    if _is_upper_side_frame_copy_target(target_part_key):
        from . import manufacturing_api as api
        from .receiving_upper_inner_side_frame_marking import (
            select_saved_selected_side_frame_marking_owner,
        )
        if target_version_id is not None:
            raise ValueError("MANUAL_COPY_QUANTITY_VERSION_UNAVAILABLE")
        opened = target_opened_receipt
        if (not isinstance(opened, SelectedPhysicalMarkingReceipt)
                or opened.part_key != target_part_key
                or opened.output_capability != "verified_normal"
                or not opened.marking_only or not opened.owner_id):
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
        live_owner = select_saved_selected_side_frame_marking_owner(
            target_live_snapshot, part_key=target_part_key,
        )
        if live_owner is None:
            raise ValueError("MANUAL_COPY_TARGET_EXPLICIT_SIDE_FRAME_REQUIRED")
        if live_owner.owner_id != opened.owner_id:
            raise ValueError("MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED")
        live_owner, live_receipt, live_marks = _read_selected_side_frame_copy_target(
            target_live_snapshot, target_part_key, expected_owner=live_owner,
            require_selected=True,
        )
        saved_owner, saved_receipt, saved_marks = _read_selected_side_frame_copy_target(
            saved, target_part_key, expected_owner=live_owner,
            require_selected=False,
        )
        if (saved_owner != live_owner or saved_receipt.owner_id != live_receipt.owner_id):
            raise ValueError("MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED")
        if saved_receipt.source_sha256 != live_receipt.source_sha256:
            raise ValueError("MANUAL_COPY_TARGET_SAVED_PHYSICAL_SOURCE_CHANGED")
        if (opened.owner_id != live_receipt.owner_id
                or opened.source_sha256 != live_receipt.source_sha256):
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
        if saved_marks != live_marks:
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
        return path, live_receipt
    target_saved_geometry = _resolve_bound_saved_marking_geometry(
        saved, target_part_key, resolve_saved_geometry, target_version_id,
    )
    if custom_target:
        from .operator_custom_marking_stock import CustomMarkingStockWitness, open_custom_placement_draft
        from .operator_root_marking_store import read_workspace_marking_owner_record
        if target_version_id is not None or not isinstance(target_opened_receipt, CustomMarkingStockWitness):
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
        saved_draft = open_custom_placement_draft(saved, target_part_key, target_saved_geometry)
        live_draft = open_custom_placement_draft(target_live_snapshot, target_part_key, target_live_geometry)
        if (target_opened_receipt != saved_draft.witness or target_opened_receipt != live_draft.witness
                or read_workspace_marking_owner_record(saved, saved_draft.owner_id)
                != read_workspace_marking_owner_record(target_live_snapshot, live_draft.owner_id)):
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
        return path, live_draft
    saved_receipt, saved_marks = _read_ordinary_copy_owner(
        saved, target_saved_geometry, target_part_key, target_version_id, allow_unowned=not derived_target,
    )
    live_receipt, live_marks = _read_ordinary_copy_owner(
        target_live_snapshot, target_live_geometry, target_part_key, target_version_id,
        require_selected=True, allow_unowned=not derived_target,
    )
    if saved_receipt.owner_id != live_receipt.owner_id:
        raise ValueError("MANUAL_COPY_TARGET_LIVE_OWNER_CHANGED")
    if saved_receipt.source_sha256 != live_receipt.source_sha256:
        raise ValueError("MANUAL_COPY_TARGET_SAVED_PHYSICAL_SOURCE_CHANGED")
    if saved_marks != live_marks:
        raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    if derived_target:
        # A rebound file/snapshot must not revive a retired physical occupant,
        # even if its replacement has exactly the same stock seal.
        opened = target_opened_receipt
        if (not isinstance(opened, SelectedPhysicalMarkingReceipt)
                or opened.part_key != target_part_key or not opened.owner_id
                or opened.output_capability != "verified_normal"
                or not opened.marking_only
                or opened.owner_id != live_receipt.owner_id
                or opened.source_sha256 != live_receipt.source_sha256):
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    return path, live_receipt


def _saved_copy_part_accepts_mark(part_key, mark):
    """Keep the existing upper top-frame line/group-only copy rule shared."""
    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY
    return part_key != TOP_FRAME_KEY or not is_manual_round_mark(mark)


def _ordinary_saved_copy_key(mark):
    """Selection key in the sealed saved owner; not a persisted mark identity."""
    from .operator_manual_marking import is_manual_round_mark
    from .operator_manual_marking_groups import group_parameters, is_manual_group
    from .operator_physical_sheet_marking import is_manual_straight_mark

    if is_manual_group(mark):
        return group_parameters(mark)["group_id"]
    kind = "line" if is_manual_straight_mark(mark) else "circle" if is_manual_round_mark(mark) else None
    return f"{kind}:{sha256(repr(mark).encode('utf-8')).hexdigest()}" if kind else None


def select_saved_c_marking_copy_part(snapshot):
    """Resolve the explicitly selected C donor from its current saved occupant.

    This is a picker projection only. The ordinary copy API still verifies
    file bytes, canonical stock and the owner's saved manual ledger.
    """
    from .receiving_saved_c_divider_source import (
        resolve_saved_c_marking_owner, saved_c_marking_occupants,
    )
    from .operator_root_marking_store import read_workspace_marking_owner_record

    matches = [key for key, owner in saved_c_marking_occupants(snapshot)
               if resolve_saved_c_marking_owner(snapshot, key) == owner
               and read_workspace_marking_owner_record(snapshot, owner) is not None]
    if len(matches) != 1:
        raise ValueError("MANUAL_COPY_C_SOURCE_OWNER_UNRESOLVED")
    return matches[0]


def select_saved_upper_panel_marking_copy_part(snapshot):
    """Resolve the explicit upper donor; never infer it from a shared role."""
    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY, resolve_saved_upper_panel_marking_owner
    from .operator_root_marking_store import read_workspace_marking_owner_record

    owner = resolve_saved_upper_panel_marking_owner(snapshot, UPPER_PANEL_KEY)
    if owner is None or read_workspace_marking_owner_record(snapshot, owner) is None:
        raise ValueError("MANUAL_COPY_UPPER_SOURCE_OWNER_UNRESOLVED")
    return UPPER_PANEL_KEY


def select_saved_upper_side_frame_marking_copy_part(snapshot, *, side):
    """Resolve only the explicitly chosen saved left or right frame occupant."""
    from .receiving_upper_inner_side_frame_owner import (
        KEYS, open_receiving_upper_side_frame_owner_receipt,
        resolve_saved_upper_side_frame_occupant,
    )
    from .operator_root_marking_store import read_workspace_marking_owner_record

    if side not in KEYS:
        raise ValueError("MANUAL_COPY_SIDE_FRAME_SIDE_REQUIRED")
    part_key = KEYS[side]
    owner = resolve_saved_upper_side_frame_occupant(snapshot, part_key)
    if owner is None or read_workspace_marking_owner_record(snapshot, owner) is None:
        raise ValueError("MANUAL_COPY_SIDE_FRAME_SOURCE_OWNER_UNRESOLVED")
    receipt = open_receiving_upper_side_frame_owner_receipt(
        snapshot, part_key, set_index=0, bay_index=0,
    )
    if receipt.owner_id != owner:
        raise ValueError("MANUAL_COPY_SIDE_FRAME_SOURCE_OWNER_UNRESOLVED")
    return part_key


def list_saved_upper_side_frame_marking_copy_owners(
    *, source_snapshot, source_project_path, source_project_sha256, side,
):
    """List owner-bound, canonical saved side-frame stocks for explicit selection.

    This is a read-only physical-source inventory. It grants no copy permission:
    the selected stable receipt is reopened against the same hash-bound project
    before any saved mark is offered or placed.
    """
    from .receiving_layout import normalize_receiving_layout
    from .receiving_upper_inner_side_frame_owner import (
        KEYS, OCCUPANCY, open_receiving_upper_side_frame_owner_receipt,
        open_saved_upper_side_frame_owner_receipt_by_identity,
    )
    from .receiving_upper_inner_side_frame_marking import _open_saved_side_frame_marking_draft

    if side not in KEYS:
        raise ValueError("MANUAL_COPY_SIDE_FRAME_SIDE_REQUIRED")
    _, raw = _file_identity(source_project_path, source_project_sha256, "SOURCE")
    saved = _bound_project_snapshot(raw, source_snapshot, "SOURCE")
    layout = normalize_receiving_layout(saved.get("receiving_layout"))
    result = []
    for set_index, group in enumerate(layout["sets"]):
        for bay_index, bay in enumerate(group["bays"]):
            if bay.get(OCCUPANCY[side]) is None:
                continue
            owner = open_receiving_upper_side_frame_owner_receipt(
                saved, KEYS[side], set_index=set_index, bay_index=bay_index,
            )
            current_owner = open_saved_upper_side_frame_owner_receipt_by_identity(
                saved, owner,
            )
            receipt, _draft = _open_saved_side_frame_marking_draft(saved, current_owner)
            if (receipt.part_key != KEYS[side] or receipt.owner_id != owner.owner_id
                    or receipt.output_capability != "verified_normal" or not receipt.marking_only):
                raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
            result.append(owner)
    _file_identity(source_project_path, source_project_sha256, "SOURCE")
    return tuple(result)


def list_saved_upper_panel_marking_copy_owners(
    *, source_snapshot, source_project_path, source_project_sha256,
):
    """List only verified persisted upper-panel donors, not implicit role aliases."""
    from .receiving_layout import normalize_receiving_layout
    from .receiving_upper_inner_panel_owner import (
        UPPER_PANEL_KEY, UPPER_PANEL_OCCUPANCY, open_receiving_upper_inner_panel_owner_receipt,
    )
    from .operator_root_marking_store import read_workspace_marking_owner_record

    path, raw = _file_identity(source_project_path, source_project_sha256, "SOURCE")
    saved = _bound_project_snapshot(raw, source_snapshot, "SOURCE")
    layout = normalize_receiving_layout(saved.get("receiving_layout"))
    result = []
    for si, group in enumerate(layout["sets"]):
        for bi, bay in enumerate(group["bays"]):
            if bay.get(UPPER_PANEL_OCCUPANCY) is None:
                continue
            owner = open_receiving_upper_inner_panel_owner_receipt(
                saved, UPPER_PANEL_KEY, set_index=si, bay_index=bi)
            if read_workspace_marking_owner_record(saved, owner.owner_id) is None:
                continue
            geometry = _resolve_bound_saved_marking_geometry(
                saved, UPPER_PANEL_KEY, None, source_owner_receipt=owner)
            _, marks = _read_copy_source_owner(
                saved, geometry, UPPER_PANEL_KEY, None, source_owner_receipt=owner)
            if marks:
                result.append(owner)
    _file_identity(path, source_project_sha256, "SOURCE")
    return tuple(result)


def list_saved_upper_top_frame_marking_copy_owners(
    *, source_snapshot, source_project_path, source_project_sha256,
):
    """Offer only marked, hash-bound top-frame donors with the actual stable owner."""
    from .receiving_layout import normalize_receiving_layout
    from .receiving_upper_inner_top_frame_owner import (
        TOP_FRAME_KEY, TOP_FRAME_OCCUPANCY, open_receiving_upper_top_frame_owner_receipt,
    )
    from .operator_root_marking_store import read_workspace_marking_owner_record

    path, raw = _file_identity(source_project_path, source_project_sha256, "SOURCE")
    saved = _bound_project_snapshot(raw, source_snapshot, "SOURCE")
    layout = normalize_receiving_layout(saved.get("receiving_layout"))
    result = []
    for si, group in enumerate(layout["sets"]):
        for bi, bay in enumerate(group["bays"]):
            if bay.get(TOP_FRAME_OCCUPANCY) is None:
                continue
            owner = open_receiving_upper_top_frame_owner_receipt(
                saved, TOP_FRAME_KEY, set_index=si, bay_index=bi,
            )
            if read_workspace_marking_owner_record(saved, owner.owner_id) is None:
                continue
            geometry = _resolve_bound_saved_marking_geometry(
                saved, TOP_FRAME_KEY, None, source_owner_receipt=owner,
            )
            _, marks = _read_copy_source_owner(
                saved, geometry, TOP_FRAME_KEY, None, source_owner_receipt=owner,
            )
            if any(not is_manual_round_mark(mark) for mark in marks):
                result.append(owner)
    _file_identity(path, source_project_sha256, "SOURCE")
    return tuple(result)


def select_saved_upper_top_frame_marking_copy_part(snapshot):
    """Choose only the existing saved single-Bay top-frame occupant with authored ink."""
    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY, resolve_saved_upper_top_frame_marking_owner
    from .operator_root_marking_store import read_workspace_marking_owner_record

    owner = resolve_saved_upper_top_frame_marking_owner(snapshot, TOP_FRAME_KEY)
    if owner is None or read_workspace_marking_owner_record(snapshot, owner) is None:
        raise ValueError("MANUAL_COPY_TOP_FRAME_SOURCE_OWNER_UNRESOLVED")
    return TOP_FRAME_KEY


def _saved_copy_selection_key(mark, source_file, receipt, digest, *, source_version_id=None):
    """Bind catalog/derived-sheet selections to the exact file revision, occupant and stock.

    Equal geometry or re-authored identical ink on a replacement occupant
    must never make the old selection valid. Explicit quantity versions
    also require their own identity even when stock and ink are identical.
    Unversioned ordinary donors retain their existing selection contract.
    """
    key = _ordinary_saved_copy_key(mark)
    if source_version_id is not None and key is not None:
        payload = json.dumps((source_file, digest, receipt.part_key, receipt.owner_id,
                              receipt.source_sha256, source_version_id, key),
                             separators=(",", ":"))
        return "quantity-copy:" + sha256(payload.encode("utf-8")).hexdigest()
    from .receiving_saved_c_divider_source import is_c_divider_source_guard_key
    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    from .receiving_upper_inner_side_frame_marking import is_upper_side_frame_marking_key
    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY
    top_frame = receipt.part_key == TOP_FRAME_KEY
    upper = receipt.part_key == UPPER_PANEL_KEY
    side_frame = is_upper_side_frame_marking_key(receipt.part_key)
    from .custom_part_catalog import is_custom_part
    custom = is_custom_part(receipt.part_key)
    if key is None or not (custom or upper or side_frame or top_frame or is_c_divider_source_guard_key(receipt.part_key)):
        return key
    payload = json.dumps((source_file, digest, receipt.part_key, receipt.owner_id,
                          receipt.source_sha256, key), separators=(",", ":"))
    prefix = ("custom-copy:" if custom else "upper-panel-copy:" if upper
              else "upper-side-frame-copy:" if side_frame
              else "upper-top-frame-copy:" if top_frame else "c-copy:")
    return prefix + sha256(payload.encode("utf-8")).hexdigest()


def _require_c_copy_ordinary_part(key, version_id, snapshots, error):
    """Only one existing ordinary door/baseplate, not a quantity projection."""
    from .receiving_layout import normalize_receiving_layout
    from .receiving_quantity_versions import QuantityModel

    if key not in ("door", "base_plate") or version_id is not None:
        raise ValueError(error)
    for snapshot in snapshots:
        if not isinstance(snapshot, Mapping) or snapshot.get("receiving_quantity_box"):
            raise ValueError(error)
        if snapshot.get("receiving_layout") is not None:
            layout = normalize_receiving_layout(snapshot["receiving_layout"])
            if (len(layout["sets"]) != 1 or len(layout["sets"][0]["bays"]) != 1):
                raise ValueError(error)
        if snapshot.get("quantity") is not None:
            rows = QuantityModel.from_payload(snapshot["quantity"]).snapshot()["versions"]
            if len(rows) != 1 or rows[0]["piece_count"] != 1:
                raise ValueError(error)
        if list_ordinary_marking_copy_versions(snapshot, key):
            raise ValueError(error)


def _require_box_body_copy_ordinary_vault_target(target):
    """Keep split BoxBody donors on the verified single-sheet Vault lane."""
    key = target["target_part_key"]
    if key not in ("door", "base_plate"):
        return
    snapshots = (target["target_snapshot"], target["target_live_snapshot"])
    _require_c_copy_ordinary_part(
        key, target.get("target_version_id"), snapshots,
        "MANUAL_COPY_BOX_BODY_ORDINARY_TARGET_REQUIRED",
    )
    from .cabinet_types.policy import canonical_family_name
    if any(canonical_family_name(snapshot) != "金庫型" for snapshot in snapshots):
        raise ValueError("MANUAL_COPY_BOX_BODY_VAULT_TARGET_REQUIRED")


def _supports_saved_receipted_copy_to_vault_endcap(snapshot, receipt, part_key, *, version_id=None):
    """Bounded picker capability for a verified ordinary Vault endcap."""
    from .cabinet_types.policy import canonical_family_name
    from .manufacturing_legacy_export_guard import has_submitted_nfb_in_current_snapshot
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
    from .receiving_layout import normalize_receiving_layout
    from .receiving_quantity_versions import QuantityModel

    if (not isinstance(receipt, SelectedPhysicalMarkingReceipt)
            or receipt.part_key != part_key or receipt.output_capability != "verified_normal"
            or version_id is not None or not isinstance(snapshot, Mapping)):
        return False
    try:
        if (canonical_family_name(snapshot) != "金庫型"
                or snapshot.get("receiving_quantity_box")
                or has_submitted_nfb_in_current_snapshot(snapshot)
                or list_ordinary_marking_copy_versions(snapshot, part_key)):
            return False
        if snapshot.get("receiving_layout") is not None:
            sets = normalize_receiving_layout(snapshot["receiving_layout"])["sets"]
            if len(sets) != 1 or len(sets[0]["bays"]) != 1:
                return False
        if snapshot.get("quantity") is not None:
            rows = QuantityModel.from_payload(snapshot["quantity"]).snapshot()["versions"]
            if len(rows) != 1 or rows[0]["piece_count"] != 1:
                return False
    except (KeyError, TypeError, ValueError):
        return False
    return True


def supports_saved_top_frame_copy_to_vault_head(snapshot, receipt, *, version_id=None):
    return _supports_saved_receipted_copy_to_vault_endcap(snapshot, receipt, "head", version_id=version_id)


def supports_saved_top_frame_copy_to_vault_tail(snapshot, receipt, *, version_id=None):
    return _supports_saved_receipted_copy_to_vault_endcap(snapshot, receipt, "tail", version_id=version_id)


def _require_receipted_copy_ordinary_target(target, error):
    """All previously verified saved donors share the ordinary target contract.

    Head/Tail require the selected normal Vault receipt; the legacy
    Door/BasePlate route keeps its exact existing scope restrictions.
    """
    key = target["target_part_key"]
    snapshots = (target["target_snapshot"], target["target_live_snapshot"])
    version_id = target.get("target_version_id")
    if key in ("head", "tail"):
        if not all(_supports_saved_receipted_copy_to_vault_endcap(
            snapshot, target.get("target_opened_receipt"), key, version_id=version_id,
        ) for snapshot in snapshots):
            raise ValueError(error)
    else:
        _require_c_copy_ordinary_part(key, version_id, snapshots, error)


def _open_receipted_ordinary_copy_source(source, error, *, custom_target=False):
    """Reuse the same normal Vault EndCap receipt contract in the donor direction.

    The exact byte-bound source decoder and existing physical owner reader
    establish the receipt, including persisted ink. Existing door/base routes
    retain their original restrictions, including custom target's door-only
    legacy path. No selected target or caller render confers source authority.
    """
    key = source["source_part_key"]
    version_id = source.get("source_version_id")
    if key in ("head", "tail"):
        if version_id is not None:
            raise ValueError(error)
        # The saved donor is selected by the explicit key, not a live tab.
        # A wrong ordinary role with no persisted ink is still out of scope.
        from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
        try:
            result = _open_ordinary_saved_copy_source(**{
                **source, "resolve_saved_geometry": resolve_saved_ordinary_copy_geometry,
            })
        except ValueError as exc:
            if str(exc) in ("MANUAL_COPY_SOURCE_GROUP_MISSING", "MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED"):
                raise ValueError(error) from exc
            raise
        if not _supports_saved_receipted_copy_to_vault_endcap(
            source["source_snapshot"], result[1], key, version_id=version_id,
        ):
            raise ValueError(error)
        return result
    if custom_target and key != "door":
        raise ValueError(error)
    _require_c_copy_ordinary_part(key, version_id, (source["source_snapshot"],), error)
    return _open_ordinary_saved_copy_source(**source)


def _is_box_body_copy_receipted_target(key):
    """Existing proven destination stock owners, not an additional writer."""
    from .custom_part_catalog import is_custom_part
    from .receiving_saved_c_divider_source import is_c_divider_source_guard_key
    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY
    return (is_custom_part(key) or is_c_divider_source_guard_key(key)
            or key in (UPPER_PANEL_KEY, TOP_FRAME_KEY)
            or _is_upper_side_frame_copy_target(key))


def _require_distinct_current_copy_owner(
    source, target, source_file, source_receipt, source_marks, target_file, target_receipt,
):
    """Use the same physical-owner and live-donor guard before listing or copying."""
    same_file = Path(source_file).samefile(target_file)
    same_root = source_receipt.owner_id == target_receipt.owner_id
    if same_file and source["source_part_key"] == target["target_part_key"]:
        # Stock carries the root ID. The validated quantity version distinguishes
        # independently saved ink on two physical variants of that root.
        donor = source.get("source_version_id")
        destination = target.get("target_version_id")
        if not same_root or donor is None or destination is None or donor == destination:
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
    elif same_root:
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
    if same_file:
        # Two explicit physical owners may share one project file. Bind both
        # to one saved revision and independently recheck the live donor.
        if source["source_project_sha256"] != target["target_project_sha256"]:
            raise ValueError("MANUAL_COPY_SAME_PROJECT_REVISION_CHANGED")
        live = target["target_live_snapshot"]
        key = source["source_part_key"]
        geometry = _resolve_bound_saved_marking_geometry(
            live, key, source["resolve_saved_geometry"], source.get("source_version_id"),
            source_owner_receipt=source.get("source_owner_receipt"),
        )
        current, current_marks = _read_copy_source_owner(
            live, geometry, key, source.get("source_version_id"),
            source_owner_receipt=source.get("source_owner_receipt"),
        )
        if (current.owner_id != source_receipt.owner_id
                or current.source_sha256 != source_receipt.source_sha256):
            raise ValueError("MANUAL_COPY_LIVE_DONOR_SOURCE_CHANGED")
        if current_marks != source_marks:
            raise ValueError("MANUAL_COPY_LIVE_DONOR_MARKS_CHANGED")


def _verify_ordinary_saved_copy_sources(*, source_group_id, source, target):
    if "source_scoped_owner_id" in source:
        return _verify_scoped_donor_to_ordinary_copy(source_group_id=source_group_id, source=source, target=target)

    from .receiving_saved_c_divider_source import is_c_divider_source_guard_key
    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    from .receiving_upper_inner_side_frame_marking import is_upper_side_frame_marking_key
    from .custom_part_catalog import is_custom_part
    from .physical_part_identity import is_box_body_physical_piece_key
    box_body_source = is_box_body_physical_piece_key(source["source_part_key"])
    split_target = target["target_part_key"] in _BOX_BODY_COPY_PIECES
    split_pair = (box_body_source and split_target
                  and supports_saved_box_body_piece_copy_target(target.get("target_opened_receipt")))
    receipted_box_target = box_body_source and (
        split_pair or _is_box_body_copy_receipted_target(target["target_part_key"]))
    if box_body_source and not receipted_box_target and target["target_part_key"] not in ("head", "tail", "door", "base_plate"):
        raise ValueError("MANUAL_COPY_BOX_BODY_ENDCAP_TARGET_REQUIRED")
    if receipted_box_target:
        # A caller's cached render cannot confer split-body physical identity.
        from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
        if source["source_part_key"] not in _BOX_BODY_COPY_PIECES:
            raise ValueError("MANUAL_COPY_EXPLICIT_BOX_BODY_PHYSICAL_SOURCE_REQUIRED")
        source = {**source, "resolve_saved_geometry": resolve_saved_ordinary_copy_geometry}
    if box_body_source and target["target_part_key"] in ("door", "base_plate"):
        _require_box_body_copy_ordinary_vault_target(target)
    custom_target = is_custom_part(target["target_part_key"])
    if custom_target:
        from .manufacturing_legacy_export_guard import has_submitted_nfb_in_current_snapshot
        if any(has_submitted_nfb_in_current_snapshot(snapshot) for snapshot in
               (source["source_snapshot"], target["target_snapshot"], target["target_live_snapshot"])):
            raise ValueError("MANUAL_COPY_CUSTOM_NFB_UNSUPPORTED")
    from .receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY
    key = source["source_part_key"]
    receipted_error = (
        "MANUAL_COPY_CUSTOM_ORDINARY_TARGET_REQUIRED" if is_custom_part(key) else
        "MANUAL_COPY_UPPER_ORDINARY_TARGET_REQUIRED" if key == UPPER_PANEL_KEY else
        "MANUAL_COPY_C_ORDINARY_TARGET_REQUIRED" if is_c_divider_source_guard_key(key) else
        "MANUAL_COPY_SIDE_FRAME_ORDINARY_TARGET_REQUIRED" if is_upper_side_frame_marking_key(key) else
        "MANUAL_COPY_TOP_FRAME_ORDINARY_DOOR_TARGET_REQUIRED" if key == TOP_FRAME_KEY else None
    )
    target_key = target["target_part_key"]
    # Both ends can use their already-supported, independently reopened
    # physical receipts. A role label alone does not activate this route;
    # the target reader below rechecks stock, owner, revision and live ink.
    receipted_pair = (
        receipted_error is not None and _is_box_body_copy_receipted_target(target_key)
        and target.get("target_version_id") is None
        and getattr(target.get("target_opened_receipt"), "part_key", None) == target_key
    )
    if receipted_error is not None and not split_target and not receipted_pair:
        _require_receipted_copy_ordinary_target(target, receipted_error)
    source_error = (
        "MANUAL_COPY_CUSTOM_DOOR_SOURCE_REQUIRED" if custom_target else
        "MANUAL_COPY_C_ORDINARY_SOURCE_REQUIRED" if is_c_divider_source_guard_key(target_key) else
        "MANUAL_COPY_UPPER_ORDINARY_SOURCE_REQUIRED" if target_key == UPPER_PANEL_KEY else
        "MANUAL_COPY_SIDE_FRAME_ORDINARY_SOURCE_REQUIRED" if _is_upper_side_frame_copy_target(target_key) else
        "MANUAL_COPY_TOP_FRAME_ORDINARY_SOURCE_REQUIRED" if target_key == TOP_FRAME_KEY else None
    )
    if receipted_pair or split_pair or (split_target and receipted_error is not None):
        # Existing derived/custom donors must still replay their exact saved
        # physical owner; the target is opened by its own stock witness.
        # Their prior source qualification grants no new manufacturing output.
        source_file, source_receipt, source_marks = _open_ordinary_saved_copy_source(**source)
    elif split_target:
        # Other accepted sources remain the original ordinary Vault stock.
        from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
        if key not in ("head", "tail", "door", "base_plate"):
            raise ValueError("MANUAL_COPY_BOX_BODY_ORDINARY_SOURCE_REQUIRED")
        source_file, source_receipt, source_marks = _open_receipted_ordinary_copy_source(
            {**source, "resolve_saved_geometry": resolve_saved_ordinary_copy_geometry},
            "MANUAL_COPY_BOX_BODY_ORDINARY_SOURCE_REQUIRED",
        )
        if not _supports_saved_receipted_copy_to_vault_endcap(
                source["source_snapshot"], source_receipt, key,
                version_id=source.get("source_version_id")):
            raise ValueError("MANUAL_COPY_BOX_BODY_ORDINARY_SOURCE_REQUIRED")
    elif (source_error is not None and not custom_target and not receipted_box_target
          and key in _EXTERNAL_SCOPED_ORDINARY_VAULT_KEYS
          and source.get("source_version_id") is not None):
        # Existing derived targets may use an explicitly selected Vault quantity
        # donor. Reuse the same saved stock/version authority as other physical
        # targets; the independently reopened derived receipt below is unchanged.
        if source.get("source_owner_receipt") is not None:
            raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
        try:
            source_file, source_receipt, source_marks = _open_external_scoped_box_piece(
                source_snapshot=source["source_snapshot"],
                source_project_path=source["source_project_path"],
                source_project_sha256=source["source_project_sha256"],
                source_part_key=key, source_version_id=source["source_version_id"],
            )
        except ValueError as exc:
            # Preserve the existing destination-specific qualification refusal
            # for ineligible version donors, but propagate source integrity errors.
            if str(exc) in (
                "MANUAL_COPY_EXPLICIT_QUANTITY_VERSION_REQUIRED",
                "MANUAL_COPY_SCOPED_VAULT_PHYSICAL_SOURCE_REQUIRED",
            ):
                raise ValueError(source_error) from exc
            raise
    else:
        source_file, source_receipt, source_marks = (
            _open_receipted_ordinary_copy_source(source, source_error, custom_target=custom_target)
            if source_error is not None and not receipted_box_target else _open_ordinary_saved_copy_source(**source)
        )
    target_file, target_receipt = _open_ordinary_saved_copy_target(**target)
    if box_body_source and not receipted_box_target:
        from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
        opened = target.get("target_opened_receipt")
        if (not isinstance(opened, SelectedPhysicalMarkingReceipt)
                or opened.part_key != target["target_part_key"]
                or opened.output_capability != "verified_normal"
                or opened.owner_id != target_receipt.owner_id
                or opened.source_sha256 != target_receipt.source_sha256):
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    if receipted_error is not None and target["target_part_key"] in ("head", "tail"):
        opened = target["target_opened_receipt"]
        if (opened.owner_id != target_receipt.owner_id
                or opened.source_sha256 != target_receipt.source_sha256):
            raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    _require_distinct_current_copy_owner(
        source, target, source_file, source_receipt, source_marks, target_file, target_receipt,
    )
    if not isinstance(source_group_id, str) or not source_group_id:
        raise ValueError("MANUAL_COPY_EXPLICIT_GROUP_ID_REQUIRED")
    matches = [mark for mark in source_marks
               if _saved_copy_selection_key(mark, source_file, source_receipt,
                                            source["source_project_sha256"],
                                            source_version_id=source.get("source_version_id")) == source_group_id]
    if len(matches) != 1:
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    if is_custom_part(target["target_part_key"]) and is_manual_round_mark(matches[0]):
        raise ValueError("MANUAL_COPY_CUSTOM_LINE_OR_GROUP_REQUIRED")
    if target["target_part_key"] == UPPER_PANEL_KEY and is_manual_round_mark(matches[0]):
        raise ValueError("MANUAL_COPY_UPPER_LINE_OR_GROUP_REQUIRED")
    if _is_upper_side_frame_copy_target(target["target_part_key"]) and is_manual_round_mark(matches[0]):
        raise ValueError("MANUAL_COPY_SIDE_FRAME_LINE_OR_GROUP_REQUIRED")
    if not all(_saved_copy_part_accepts_mark(part, matches[0]) for part in (source["source_part_key"], target["target_part_key"])):
        raise ValueError("MANUAL_COPY_TOP_FRAME_LINE_OR_GROUP_REQUIRED")
    return matches[0], target_receipt


def _copy_ordinary_saved_group(
    *, source_group_id, source, target, target_features, target_position,
):
    """Place with the ordinary editor's full-stroke and material validation."""
    from .operator_manual_marking import _build_manual_round_feature, is_manual_round_mark
    from .operator_physical_sheet_marking import (
        is_manual_straight_mark, move_physical_sheet_straight_mark, validate_physical_sheet_marking_draft,
    )
    from .sheetmetal_geometry import Vec2

    group, receipt = _verify_ordinary_saved_copy_sources(
        source_group_id=source_group_id, source=source, target=target,
    )
    if target_features is None:
        raise ValueError("MANUAL_COPY_TARGET_POSITION_REQUIRED")
    existing = tuple(target_features)
    validate_physical_sheet_marking_draft(receipt, existing)
    if not isinstance(target_position, Vec2):
        raise ValueError("MANUAL_COPY_TARGET_POSITION_REQUIRED")
    try:
        if is_manual_straight_mark(group):
            start, end = group.points
            return move_physical_sheet_straight_mark(
                receipt, (*existing, group), selected_index=len(existing),
                displacement=Vec2(target_position.x - (start.x + end.x) / 2,
                                  target_position.y - (start.y + end.y) / 2),
            )
        if is_manual_round_mark(group):
            if "circle" not in receipt.allowed_tools:
                raise ValueError("PHYSICAL_SHEET_MARKING_TOOL_UNSUPPORTED")
            clone = _build_manual_round_feature(target_position, group.diameter)
        else:
            from .operator_manual_marking_groups import group_parameters
            clone = _clone_copy_group(group, group_parameters(group)["group_id"], target_position)
        validate_physical_sheet_marking_draft(receipt, (*existing, clone))
    except ValueError as exc:
        raise ManualCopyPlacementRejected(str(exc)) from exc
    return clone


def copy_saved_manual_marking_group_to_selected_sheet(
    *, source_snapshot, source_project_path, source_project_sha256,
    target_snapshot, target_project_path, target_project_sha256,
    target_context, target_features, source_group_id, target_position,
    target_live_snapshot=None,
):
    """Place a new independent group at the operator's destination anchor."""
    from . import manufacturing_api as api
    group = verify_saved_manual_marking_copy_sources(
        source_snapshot=source_snapshot, source_project_path=source_project_path,
        source_project_sha256=source_project_sha256, target_snapshot=target_snapshot,
        target_project_path=target_project_path, target_project_sha256=target_project_sha256,
        target_context=target_context, source_group_id=source_group_id,
        target_live_snapshot=target_live_snapshot,
    )
    clone = _clone_copy_group(group, source_group_id, target_position)
    if target_features is None:
        raise ValueError("MANUAL_COPY_TARGET_POSITION_REQUIRED")
    # Validate the unmodified draft first: a bad existing source is not
    # something the operator can repair by clicking another copy position.
    existing = tuple(target_features)
    api.propose_operator_physical_sheet_hole_features(
        "base_plate", target_context, existing,
    )
    # The same authoritative validator checks all full strokes and holes.
    # Only the candidate-specific ValueError permits another click.
    try:
        api.propose_operator_physical_sheet_hole_features(
            "base_plate", target_context, existing + (clone,),
        )
    except ValueError as exc:
        raise ManualCopyPlacementRejected(str(exc)) from exc
    return clone


def list_saved_endcap_marking_copy_candidates(source):
    """Project readable geometry from the same sealed saved marks as their copy keys."""
    from math import hypot
    from .operator_manual_marking import is_manual_round_mark
    from .operator_manual_marking_groups import group_member_world_points, group_parameters, is_manual_group
    from .operator_physical_sheet_marking import is_manual_straight_mark
    path, receipt, marks = _open_ordinary_saved_copy_source(**source)
    candidates = []
    for mark in marks:
        if not _saved_copy_part_accepts_mark(receipt.part_key, mark):
            continue
        key = _saved_copy_selection_key(mark, path, receipt, source["source_project_sha256"],
                                        source_version_id=source.get("source_version_id"))
        if key is None:
            continue
        if is_manual_straight_mark(mark):
            a, b = mark.points
            x, y = (a.x + b.x) / 2, (a.y + b.y) / 2
            kind, size = "line", hypot(b.x - a.x, b.y - a.y)
        elif is_manual_round_mark(mark):
            x, y = mark.offset.x, mark.offset.y
            kind, size = "circle", mark.diameter
        elif is_manual_group(mark):
            kind = group_parameters(mark)["kind"]
            point = group_member_world_points(mark)[0][1] if kind in ("l", "cross") else mark.offset
            x, y, size = point.x, point.y, None
        else:
            raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
        candidates.append((key, kind, x, y, size))
    keys = tuple(row[0] for row in candidates)
    if not keys or len(keys) != len(set(keys)):
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    return tuple(candidates)


def list_saved_box_body_piece_marking_copy_parts(
    *, source_snapshot, source_project_path, source_project_sha256, target_part_key,
    target_snapshot=None, target_project_path=None, target_project_sha256=None,
    target_live_snapshot=None, target_live_geometry=None, target_opened_receipt=None,
    target_version_id=None,
):
    """List saved physical BoxBody ink for existing verified destinations.

    Head/Tail keep their original picker contract. Split-body destinations
    also exclude the same physical owner and current same-project donor drift.
    """
    from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry

    # Validate the claimed Project once before treating any per-piece refusal
    # as an ordinary absence of a copyable source.
    path, raw = _file_identity(source_project_path, source_project_sha256, "SOURCE")
    _bound_project_snapshot(raw, source_snapshot, "SOURCE")
    split_target = target_part_key in _BOX_BODY_COPY_PIECES
    receipted_target = split_target or _is_box_body_copy_receipted_target(target_part_key)
    if not receipted_target and target_part_key not in ("head", "tail", "door", "base_plate"):
        return ()
    current_receipt = None
    if receipted_target:
        try:
            from .custom_part_catalog import is_custom_part
            from .manufacturing_legacy_export_guard import has_submitted_nfb_in_current_snapshot
            if (is_custom_part(target_part_key) and any(has_submitted_nfb_in_current_snapshot(s) for s in
                    (source_snapshot, target_snapshot, target_live_snapshot))):
                return ()
            if any(v is None for v in (target_snapshot, target_project_path, target_project_sha256,
                                       target_live_snapshot, target_opened_receipt)):
                return ()
            if target_live_geometry is None and not _is_upper_side_frame_copy_target(target_part_key):
                target_live_geometry = _resolve_bound_saved_marking_geometry(
                    target_live_snapshot, target_part_key, resolve_saved_ordinary_copy_geometry, target_version_id)
            target_file, current_receipt = _open_ordinary_saved_copy_target(
                target_snapshot=target_snapshot, target_project_path=target_project_path,
                target_project_sha256=target_project_sha256, target_part_key=target_part_key,
                resolve_saved_geometry=resolve_saved_ordinary_copy_geometry,
                target_live_snapshot=target_live_snapshot, target_live_geometry=target_live_geometry,
                target_version_id=target_version_id, target_opened_receipt=target_opened_receipt,
            )
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            return ()
    if target_part_key in ("door", "base_plate"):
        target_inputs = (
            target_snapshot, target_project_path, target_project_sha256,
            target_live_snapshot, target_opened_receipt,
        )
        if any(value is None for value in target_inputs):
            return ()
        try:
            if target_live_geometry is None:
                target_live_geometry = resolve_saved_ordinary_copy_geometry(
                    target_live_snapshot, target_part_key,
                )
            _require_box_body_copy_ordinary_vault_target({
                "target_part_key": target_part_key,
                "target_version_id": target_version_id,
                "target_snapshot": target_snapshot,
                "target_live_snapshot": target_live_snapshot,
                "target_opened_receipt": target_opened_receipt,
                "target_project_path": target_project_path,
                "target_project_sha256": target_project_sha256,
            })
            _, current_receipt = _open_ordinary_saved_copy_target(
                target_snapshot=target_snapshot,
                target_project_path=target_project_path,
                target_project_sha256=target_project_sha256,
                target_part_key=target_part_key,
                resolve_saved_geometry=resolve_saved_ordinary_copy_geometry,
                target_live_snapshot=target_live_snapshot,
                target_live_geometry=target_live_geometry,
                target_version_id=target_version_id,
                target_opened_receipt=target_opened_receipt,
            )
            from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
            opened = target_opened_receipt
            if (not isinstance(opened, SelectedPhysicalMarkingReceipt)
                    or opened.part_key != target_part_key
                    or opened.output_capability != "verified_normal"
                    or opened.owner_id != current_receipt.owner_id
                    or opened.source_sha256 != current_receipt.source_sha256):
                return ()
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            return ()
    result = []
    for key in _BOX_BODY_COPY_PIECES:
        try:
            source = dict(source_snapshot=source_snapshot, source_project_path=path,
                          source_project_sha256=source_project_sha256, source_part_key=key,
                          resolve_saved_geometry=resolve_saved_ordinary_copy_geometry)
            source_file, receipt, marks = _open_ordinary_saved_copy_source(**source)
            if split_target:
                _require_distinct_current_copy_owner(
                    source, dict(target_part_key=target_part_key, target_project_sha256=target_project_sha256,
                                 target_live_snapshot=target_live_snapshot, target_version_id=target_version_id),
                    source_file, receipt, marks, target_file, current_receipt,
                )
            if receipted_target and "circle" not in current_receipt.allowed_tools:
                from .operator_manual_marking import is_manual_round_mark
                if all(is_manual_round_mark(mark) for mark in marks):
                    continue
        except ValueError:
            continue
        result.append(key)
    return tuple(result)


def list_saved_custom_marking_copy_parts(
    *, source_snapshot, source_project_path, source_project_sha256,
    target_snapshot, target_opening_snapshot, target_part_key, target_version_id=None,
    target_opened_receipt=None, target_project_path=None, target_project_sha256=None,
    target_live_geometry=None,
):
    """Discover only proven saved CustomFold donors for the existing copy lane.

    Names are presentation metadata. The returned physical IDs are selected
    explicitly; placement and Confirm still verify the original sealed source.
    An invalid catalog row cannot confer copy or marked-DXF permission.
    """
    from .custom_part_catalog import resolve_custom_part_catalog
    from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry

    split_target = target_part_key in _BOX_BODY_COPY_PIECES
    receipted_target = split_target or _is_box_body_copy_receipted_target(target_part_key)
    try:
        if not receipted_target:
            _require_receipted_copy_ordinary_target(dict(
                target_part_key=target_part_key, target_version_id=target_version_id,
                target_snapshot=target_snapshot, target_live_snapshot=target_opening_snapshot,
                target_opened_receipt=target_opened_receipt,
            ), "MANUAL_COPY_CUSTOM_ORDINARY_TARGET_REQUIRED")
        if receipted_target or target_part_key in ("head", "tail"):
            from .custom_part_catalog import is_custom_part
            from .manufacturing_legacy_export_guard import has_submitted_nfb_in_current_snapshot
            if (is_custom_part(target_part_key) and any(has_submitted_nfb_in_current_snapshot(s) for s in
                    (source_snapshot, target_snapshot, target_opening_snapshot))):
                return ()
            if any(v is None for v in (target_snapshot, target_opening_snapshot, target_project_path,
                                       target_project_sha256, target_opened_receipt)):
                return ()
            geometry = target_live_geometry
            if geometry is None and not _is_upper_side_frame_copy_target(target_part_key):
                geometry = _resolve_bound_saved_marking_geometry(
                    target_opening_snapshot, target_part_key,
                    resolve_saved_ordinary_copy_geometry, target_version_id)
            target_file, current = _open_ordinary_saved_copy_target(
                target_snapshot=target_snapshot, target_project_path=target_project_path,
                target_project_sha256=target_project_sha256, target_part_key=target_part_key,
                resolve_saved_geometry=resolve_saved_ordinary_copy_geometry,
                target_live_snapshot=target_opening_snapshot, target_live_geometry=geometry,
                target_opened_receipt=target_opened_receipt, target_version_id=target_version_id,
            )
            if (current.owner_id != target_opened_receipt.owner_id
                    or current.source_sha256 != target_opened_receipt.source_sha256):
                return ()
    except (ValueError, TypeError, KeyError, OSError, RuntimeError):
        return ()
    path, raw = _file_identity(source_project_path, source_project_sha256, "SOURCE")
    saved = _bound_project_snapshot(raw, source_snapshot, "SOURCE")
    rows = resolve_custom_part_catalog(saved).snapshot()["items"]
    result = []
    for key, item in rows.items():
        try:
            source = dict(
                source_snapshot=saved, source_project_path=path,
                source_project_sha256=source_project_sha256, source_part_key=key,
                resolve_saved_geometry=resolve_saved_ordinary_copy_geometry,
            )
            list_saved_endcap_marking_copy_candidates(source)
            if receipted_target:
                source_file, source_receipt, marks = _open_ordinary_saved_copy_source(**source)
                _require_distinct_current_copy_owner(
                    source, dict(target_part_key=target_part_key, target_project_sha256=target_project_sha256,
                                 target_live_snapshot=target_opening_snapshot, target_version_id=target_version_id),
                    source_file, source_receipt, marks, target_file, current,
                )
        except (ValueError, TypeError, KeyError, OverflowError):
            # A missing/stale/unsupported donor is not an operator choice.
            continue
        result.append((key, item["display_name"]))
    _file_identity(path, source_project_sha256, "SOURCE")
    return tuple(result)


def list_saved_endcap_marking_copy_groups(source):
    """Compatibility projection of selection keys, not operator-facing text."""
    return tuple(row[0] for row in list_saved_endcap_marking_copy_candidates(source))


def verify_saved_endcap_marking_copy(*, source_group_id, source, target):
    """Recheck the read-only source and current destination; no writes here."""
    return _verify_ordinary_saved_copy_sources(source_group_id=source_group_id, source=source, target=target)


def place_saved_endcap_marking_copy(*, source_group_id, source, target, target_features, target_position):
    """Create a vetted group; the normal editor remains the transaction owner."""
    return _copy_ordinary_saved_group(source_group_id=source_group_id, source=source, target=target,
                                     target_features=target_features, target_position=target_position)


def supports_scoped_marking_copy(draft):
    """Only eligible Receiving LEFT drafts expose the same-project picker."""
    from .operator_physical_sheet_marking import PhysicalSheetMarkingDraft

    return isinstance(draft, PhysicalSheetMarkingDraft) and draft._selection is not None


class _ScopedCopySavedSourceChanged(ValueError):
    """A saved marking no longer matches its original physical board."""


def _open_scoped_copy_owner(snapshot, owner_id):
    """Resolve current durable owner, not an address remembered by a picker."""
    from .operator_physical_sheet_marking import open_physical_sheet_marking
    from .operator_scoped_base_plate_marks import _current_owners, _physical_seal

    matches = [location for location, owner in _current_owners(snapshot).items()
               if owner_id and owner == owner_id]
    if len(matches) != 1:
        raise ValueError("SCOPED_COPY_OWNER_STALE")
    draft = open_physical_sheet_marking(
        "base_plate", snapshot=snapshot, selection=matches[0], expected_owner=owner_id,
    )
    seal = _physical_seal(owner_id, draft.context.render_data, snapshot["t"])
    if draft.saved_marks and draft._selection.saved_seal != seal:
        raise _ScopedCopySavedSourceChanged("SCOPED_COPY_SAVED_SOURCE_CHANGED")
    return draft, seal


def _read_scoped_copy_file(project_path, project_sha256, saved_snapshot):
    _, raw = _file_identity(project_path, project_sha256, "SOURCE")
    return _bound_project_snapshot(raw, saved_snapshot, "SOURCE")


def list_saved_scoped_marking_copy_candidates(*, project_path, project_sha256,
                                              saved_snapshot, target_owner_id):
    """Return readable literal strokes, each bound to an explicit physical Bay."""
    from math import hypot
    from .operator_scoped_base_plate_marks import (
        ScopedBasePlateOriginalSourceRequired, _current_owners, normalize_scoped_base_plate_marks,
    )

    saved = _read_scoped_copy_file(project_path, project_sha256, saved_snapshot)
    _open_scoped_copy_owner(saved, target_owner_id)
    ledger = normalize_scoped_base_plate_marks(saved)
    owners = _current_owners(saved)
    rows = []
    for (si, bi), owner in owners.items():
        if owner is None or owner == target_owner_id or owner not in ledger:
            continue
        try:
            source, _ = _open_scoped_copy_owner(saved, owner)
        except (_ScopedCopySavedSourceChanged, ScopedBasePlateOriginalSourceRequired):
            # This donor is not selectable. The saved record is left intact and
            # an explicit selection of it still fails verification.
            continue
        for mark in source.saved_marks:
            if is_manual_round_mark(mark):
                x, y, size = mark.offset.x, mark.offset.y, mark.diameter
            else:
                a, b = mark.points
                x, y, size = (a.x + b.x) / 2, (a.y + b.y) / 2, hypot(b.x - a.x, b.y - a.y)
            rows.append((owner, si, bi, _ordinary_saved_copy_key(mark), x, y, size))
    if len({(row[0], row[3]) for row in rows}) != len(rows):
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    return tuple(rows)


def verify_saved_scoped_marking_copy(*, project_path, project_sha256, saved_snapshot,
                                     live_snapshot, source_owner_id, source_group_id, opened_target):
    """Recheck both stocks and ledgers and the actual target modal, with no writes."""
    from .manufacturing_contracts import freeze_manufacturing_value
    from .operator_physical_sheet_marking import PhysicalSheetMarkingDraft

    if (not isinstance(opened_target, PhysicalSheetMarkingDraft)
            or opened_target._selection is None):
        raise ValueError("SCOPED_COPY_TARGET_EDITOR_REQUIRED")
    target_owner = opened_target.owner_id
    if source_owner_id == target_owner:
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
    saved = _read_scoped_copy_file(project_path, project_sha256, saved_snapshot)
    stock = {}
    saved_donor = ()
    for owner in (source_owner_id, target_owner):
        original, original_seal = _open_scoped_copy_owner(saved, owner)
        current, current_seal = _open_scoped_copy_owner(live_snapshot, owner)
        # The project-open manufacturing transport freezes authored numbers.
        # Compare against that same transport representation, not an ad hoc
        # tolerance. The source file digest and both physical seals stay exact.
        if (original_seal != current_seal or
                freeze_manufacturing_value(original.saved_marks) !=
                freeze_manufacturing_value(current.saved_marks)):
            raise ValueError("SCOPED_COPY_LIVE_SOURCE_CHANGED")
        stock[owner] = current
        if owner == source_owner_id:
            saved_donor = original.saved_marks
    current = stock[target_owner]
    if (opened_target._selection.location != current._selection.location
            or opened_target._source != current._source
            or opened_target.saved_marks != current.saved_marks
            or opened_target._selection.saved_seal != current._selection.saved_seal):
        raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    matches = [row for row in saved_donor
               if source_group_id and _ordinary_saved_copy_key(row) == source_group_id]
    if len(matches) != 1:
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    return matches[0], current


def place_saved_scoped_marking_copy(*, target_features, target_position, **ports):
    """Stage one literal stroke via the same placement validator as other copies."""
    mark, target = verify_saved_scoped_marking_copy(**ports)
    return _place_verified_scoped_literal(mark, target, target_features, target_position)


def _place_verified_scoped_literal(mark, target, target_features, target_position):
    from .operator_physical_sheet_marking import (
        move_physical_sheet_round_mark, move_physical_sheet_straight_mark,
        validate_physical_sheet_marking_draft,
    )
    from .sheetmetal_geometry import Vec2
    if not isinstance(target_position, Vec2):
        raise ValueError("MANUAL_COPY_TARGET_POSITION_REQUIRED")
    existing = tuple(target_features)
    try:
        validate_physical_sheet_marking_draft(target, existing)
        if is_manual_round_mark(mark):
            return move_physical_sheet_round_mark(
                target, (*existing, mark), selected_index=len(existing), centre=target_position,
            )
        a, b = mark.points
        return move_physical_sheet_straight_mark(
            target, (*existing, mark), selected_index=len(existing),
            displacement=Vec2(target_position.x - (a.x + b.x) / 2,
                              target_position.y - (a.y + b.y) / 2),
        )
    except ValueError as error:
        raise ManualCopyPlacementRejected(str(error)) from error


def _open_external_box_piece_scoped_target(*, target_project_path, target_project_sha256,
                                            target_snapshot, target_live_snapshot, opened_target):
    """Bind the currently open physical Bay to saved bytes and independently replayed stock."""
    from .manufacturing_contracts import freeze_manufacturing_value
    from .operator_physical_sheet_marking import PhysicalSheetMarkingDraft

    if not isinstance(opened_target, PhysicalSheetMarkingDraft) or opened_target._selection is None:
        raise ValueError("SCOPED_COPY_TARGET_EDITOR_REQUIRED")
    path, raw = _file_identity(target_project_path, target_project_sha256, "TARGET")
    saved = _bound_project_snapshot(raw, target_snapshot, "TARGET")
    original, original_seal = _open_scoped_copy_owner(saved, opened_target.owner_id)
    current, current_seal = _open_scoped_copy_owner(target_live_snapshot, opened_target.owner_id)
    if (original_seal != current_seal or
            freeze_manufacturing_value(original.saved_marks) != freeze_manufacturing_value(current.saved_marks)):
        raise ValueError("SCOPED_COPY_LIVE_SOURCE_CHANGED")
    if (opened_target._selection.location != current._selection.location
            or opened_target._source != current._source
            or opened_target.saved_marks != current.saved_marks
            or opened_target.allowed_tools != current.allowed_tools
            or opened_target._selection.saved_seal != current._selection.saved_seal):
        raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    return path, current, current_seal


_EXTERNAL_SCOPED_ORDINARY_VAULT_KEYS = ("head", "tail", "door", "base_plate")


def _require_external_vault_donor_version(saved, version_id):
    from .cabinet_types.policy import canonical_family_name
    if (not isinstance(version_id, str) or canonical_family_name(saved) != "金庫型"
            or not any(version_id in {vid for vid, _ in list_ordinary_marking_copy_versions(saved, part)}
                       for part in _EXTERNAL_SCOPED_ORDINARY_VAULT_KEYS)):
        raise ValueError("MANUAL_COPY_EXPLICIT_QUANTITY_VERSION_REQUIRED")


def _bind_external_donor_version(binding, version_id):
    # Identical stock and authored ink can belong to different durable versions.
    return binding if version_id is None else (*binding, "quantity-source-version", version_id)


def _open_external_scoped_box_piece(*, source_snapshot, source_project_path, source_project_sha256,
                                    source_part_key, source_version_id=None):
    """Keep the original split-body route and admit only verified ordinary Vault stock."""
    from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
    from .cabinet_types.policy import canonical_family_name

    ordinary = source_part_key in _EXTERNAL_SCOPED_ORDINARY_VAULT_KEYS
    if not ordinary and source_part_key not in _BOX_BODY_COPY_PIECES:
        raise ValueError("MANUAL_COPY_EXPLICIT_BOX_BODY_PHYSICAL_SOURCE_REQUIRED")
    if ordinary and canonical_family_name(source_snapshot) != "金庫型":
        raise ValueError("MANUAL_COPY_SCOPED_VAULT_PHYSICAL_SOURCE_REQUIRED")
    if source_version_id is not None:
        _require_external_vault_donor_version(source_snapshot, source_version_id)
        if not ordinary:
            raise ValueError("MANUAL_COPY_SCOPED_VAULT_PHYSICAL_SOURCE_REQUIRED")
    result = _open_ordinary_saved_copy_source(
        source_snapshot=source_snapshot, source_project_path=source_project_path,
        source_project_sha256=source_project_sha256, source_part_key=source_part_key,
        resolve_saved_geometry=resolve_saved_ordinary_copy_geometry, source_version_id=source_version_id,
    )
    if ordinary:
        supported = (_supports_saved_receipted_copy_to_vault_endcap(source_snapshot, result[1], source_part_key)
                     if source_version_id is None else
                     _supports_scoped_donor_to_vault_version(source_snapshot, result[1], source_part_key, source_version_id))
        if not supported:
            raise ValueError("MANUAL_COPY_SCOPED_VAULT_PHYSICAL_SOURCE_REQUIRED")
    return result


def _external_bound_literal_key(mark, path, file_sha, part_key, owner_id,
                                source_seal, target_binding, *, source_location=None):
    from .operator_physical_sheet_marking import is_manual_straight_mark
    if not (is_manual_straight_mark(mark) or is_manual_round_mark(mark)):
        return None
    key = _ordinary_saved_copy_key(mark)
    if key is None:
        return None
    parts = (path, file_sha, part_key, owner_id, source_seal, key, target_binding)
    prefix = "box-scoped-copy:"
    if source_location is not None:
        parts += (tuple(source_location),)
        prefix = "receiving-scoped-copy:"
    payload = json.dumps(parts, separators=(",", ":"))
    return prefix + sha256(payload.encode("utf-8")).hexdigest()


def _external_scoped_literal_key(mark, path, receipt, file_sha, target_binding):
    return _external_bound_literal_key(mark, path, file_sha, receipt.part_key,
                                       receipt.owner_id, receipt.source_sha256, target_binding)


def _external_scoped_owner_literal_key(mark, path, donor, seal, file_sha, target_binding):
    return _external_bound_literal_key(
        mark, path, file_sha, donor.context.part_key, donor.owner_id, seal,
        target_binding, source_location=donor._selection.location,
    )


def _external_literal_option(mark, key, current):
    """Describe only an allowed already-verified literal; no geometry construction."""
    from math import hypot
    if key is None:
        return None
    if is_manual_round_mark(mark):
        if "circle" not in current.allowed_tools:
            return None
        return key, "circle", mark.offset.x, mark.offset.y, mark.diameter
    if "line" not in current.allowed_tools:
        return None
    a, b = mark.points
    return key, "line", (a.x + b.x) / 2, (a.y + b.y) / 2, hypot(b.x - a.x, b.y - a.y)


def _read_external_scoped_owner_source(source, target_path):
    path, raw = _file_identity(source["source_project_path"], source["source_project_sha256"], "SOURCE")
    saved = _bound_project_snapshot(raw, source["source_snapshot"], "SOURCE")
    if Path(path).samefile(target_path):
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_PROJECT")
    return path, saved


def _open_verified_external_scoped_donor(saved, owner):
    from .operator_physical_sheet_marking import validate_physical_sheet_marking_draft
    donor, seal = _open_scoped_copy_owner(saved, owner)
    validate_physical_sheet_marking_draft(donor, donor.saved_marks)
    return donor, seal


def _verified_scoped_donor_rows(path, saved, file_sha, current, target_binding):
    """One owner/seal and literal projection for all independently verified targets."""
    from .cabinet_types.policy import canonical_family_name
    from .operator_scoped_base_plate_marks import _current_owners, normalize_scoped_base_plate_marks
    rows = []
    if canonical_family_name(saved) == "受電箱":
        ledger = normalize_scoped_base_plate_marks(saved)
        for (si, bi), owner in _current_owners(saved).items():
            if not owner or owner == current.owner_id or owner not in ledger:
                continue
            try:
                donor, seal = _open_verified_external_scoped_donor(saved, owner)
            except ValueError:
                # A stale or invalid physical donor is never an available source.
                continue
            for mark in donor.saved_marks:
                if not _scoped_donor_target_accepts_mark(current, mark):
                    continue
                key = _external_scoped_owner_literal_key(
                    mark, path, donor, seal, file_sha, target_binding,
                )
                option = _external_literal_option(mark, key, current)
                if option is not None:
                    rows.append((owner, si, bi, *option))
    if len({(row[0], row[3]) for row in rows}) != len(rows):
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    return tuple(rows)


def list_external_scoped_marking_copy_candidates(*, source, target):
    """List saved Receiving Bay literal donors with explicit physical owner IDs."""
    target_path, current, target_seal = _open_external_box_piece_scoped_target(**target)
    target_binding = (target_path, target["target_project_sha256"], current.owner_id, target_seal,
                      tuple(current._selection.location))
    path, saved = _read_external_scoped_owner_source(source, target_path)
    rows = _verified_scoped_donor_rows(path, saved, source["source_project_sha256"], current, target_binding)
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return rows


def supports_saved_scoped_donor_to_vault_target(snapshot, receipt, part_key, *, version_id=None):
    return (part_key in ("head", "tail", "door", "base_plate")
            and _supports_saved_receipted_copy_to_vault_endcap(snapshot, receipt, part_key, version_id=version_id))


def _supports_scoped_donor_to_vault_version(snapshot, receipt, part_key, version_id):
    """Use the existing durable quantity owner, not an inferred root alias."""
    from .manufacturing_legacy_export_guard import has_submitted_nfb_in_current_snapshot
    from .operator_quantity_marking_owner import resolve_quantity_physical_marking_owner
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt

    if (version_id is None or part_key not in ("head", "tail", "door", "base_plate")
            or not isinstance(receipt, SelectedPhysicalMarkingReceipt)
            or receipt.part_key != part_key or receipt.output_capability != "verified_normal"
            or not receipt.owner_id):
        return False
    try:
        if (has_submitted_nfb_in_current_snapshot(snapshot)
                or version_id not in {key for key, _ in list_ordinary_marking_copy_versions(snapshot, part_key)}):
            return False
        owner = resolve_quantity_physical_marking_owner(
            snapshot, part_key, version_id=version_id,
        )
        return owner.root_owner_id == receipt.owner_id
    except (ValueError, TypeError, KeyError):
        return False


def supports_saved_scoped_donor_to_ordinary_target(snapshot, receipt, part_key, *, version_id=None):
    """Existing normal stock/version or independently owned Receiving target."""
    from .cabinet_types.policy import canonical_family_name
    from .custom_part_catalog import is_custom_part
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
    return (supports_saved_scoped_donor_to_vault_target(snapshot, receipt, part_key,
                                                      version_id=version_id)
            or _supports_scoped_donor_to_vault_version(snapshot, receipt, part_key, version_id)
            or (version_id is None and canonical_family_name(snapshot) == "受電箱"
                and isinstance(receipt, SelectedPhysicalMarkingReceipt)
                and receipt.part_key == part_key
                and (supports_saved_box_body_piece_copy_target(receipt)
                     or (_is_box_body_copy_receipted_target(part_key)
                         and not is_custom_part(part_key)
                         and receipt.marking_only and bool(receipt.owner_id)
                         and receipt.output_capability == "verified_normal"))))


def _scoped_donor_target_accepts_mark(receipt, mark):
    # Preserve ordinary copy target restrictions even if that editor can
    # author a circle itself. This is not new manufacturing admission.
    from .receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
    if not isinstance(receipt, SelectedPhysicalMarkingReceipt):
        return True  # existing scoped bottom-plate editor
    key = receipt.part_key
    return (_saved_copy_part_accepts_mark(key, mark)
            and not (is_manual_round_mark(mark)
                     and (key == UPPER_PANEL_KEY or _is_upper_side_frame_copy_target(key))))


def _open_scoped_donor_ordinary_target(target, *, vault_only=False):
    from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
    supports = (supports_saved_scoped_donor_to_vault_target if vault_only
                else supports_saved_scoped_donor_to_ordinary_target)
    key, opened = target["target_part_key"], target.get("target_opened_receipt")
    if not all(supports(snapshot, opened, key, version_id=target.get("target_version_id"))
               for snapshot in (target["target_snapshot"], target["target_live_snapshot"])):
        raise ValueError("MANUAL_COPY_SCOPED_VAULT_TARGET_REQUIRED"
                         if vault_only or key in ("head", "tail", "door", "base_plate")
                         else "MANUAL_COPY_SCOPED_ORDINARY_TARGET_REQUIRED")
    path, current = _open_ordinary_saved_copy_target(
        **{**target, "resolve_saved_geometry": resolve_saved_ordinary_copy_geometry})
    version_id = target.get("target_version_id")
    if (not supports(target["target_live_snapshot"], current, key, version_id=version_id)
            or opened.owner_id != current.owner_id or opened.source_sha256 != current.source_sha256
            or opened.allowed_tools != current.allowed_tools):
        raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    binding = (path, target["target_project_sha256"], current.part_key, current.owner_id, current.source_sha256)
    # Quantity versions intentionally share a root stock owner and may have
    # identical geometry. Bind the selected version to BOTH donor token kinds.
    if version_id is not None:
        binding += ("quantity-version", version_id)
    return path, current, binding


def _require_same_project_scoped_split_donor(saved, target, current, source_file_sha):
    """Bind the sole Receiving Bay donor to this different live split plate."""
    from .cabinet_types.policy import canonical_family_name
    from .manufacturing_contracts import freeze_manufacturing_value
    from .receiving_layout import normalize_receiving_layout

    live = target["target_live_snapshot"]
    if (target["target_project_sha256"] != source_file_sha
            or target.get("target_version_id") is not None
            or not supports_saved_box_body_piece_copy_target(current)
            or current.part_key != target["target_part_key"]):
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_PROJECT")

    def sole_board(snapshot):
        if (canonical_family_name(snapshot) != "受電箱"
                or snapshot.get("active_mode") != "set_bay"):
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_PROJECT")
        layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
        bays = [(selected["stable_id"], row["stable_id"], row.get("base_plate_owner_id"))
                for selected in layout["sets"] for row in selected["bays"]]
        if len(bays) != 1 or not bays[0][2]:
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_PROJECT")
        return bays[0]

    before, now = sole_board(saved), sole_board(live)
    if before != now:
        raise ValueError("SCOPED_COPY_LIVE_SOURCE_CHANGED")
    owner = before[2]
    if owner == current.owner_id:
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
    donor, seal = _open_scoped_copy_owner(saved, owner)
    live_donor, live_seal = _open_scoped_copy_owner(live, owner)
    if (seal != live_seal or donor._selection.location != live_donor._selection.location
            or freeze_manufacturing_value(donor.saved_marks) !=
               freeze_manufacturing_value(live_donor.saved_marks)):
        raise ValueError("SCOPED_COPY_LIVE_SOURCE_CHANGED")
    return owner


def _list_saved_scoped_donor_to_ordinary_copy_candidates(*, source, target, vault_only=False):
    from .cabinet_types.policy import canonical_family_name
    from .operator_scoped_base_plate_marks import normalize_scoped_base_plate_marks
    path, raw = _file_identity(source["source_project_path"], source["source_project_sha256"], "SOURCE")
    saved = _bound_project_snapshot(raw, source["source_snapshot"], "SOURCE")
    if canonical_family_name(saved) != "受電箱" or not normalize_scoped_base_plate_marks(saved):
        return ()
    supports = (supports_saved_scoped_donor_to_vault_target if vault_only
                else supports_saved_scoped_donor_to_ordinary_target)
    if not all(supports(snapshot, target.get("target_opened_receipt"), target["target_part_key"],
                        version_id=target.get("target_version_id"))
               for snapshot in (target["target_snapshot"], target["target_live_snapshot"])):
        return ()
    target_path, current, binding = _open_scoped_donor_ordinary_target(target, vault_only=vault_only)
    if Path(path).samefile(target_path):
        try:
            _require_same_project_scoped_split_donor(saved, target, current, source["source_project_sha256"])
        except ValueError:
            # Ineligible same-project scoped donors cannot be offered. Other
            # existing ordinary source choices remain available to the editor.
            return ()
    rows = _verified_scoped_donor_rows(path, saved, source["source_project_sha256"], current, binding)
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return rows


def list_saved_scoped_donor_to_vault_copy_candidates(*, source, target):
    """Retain the existing explicitly Vault-only public selector."""
    return _list_saved_scoped_donor_to_ordinary_copy_candidates(source=source, target=target,
                                                               vault_only=True)


def list_saved_scoped_donor_to_ordinary_copy_candidates(*, source, target):
    """Saved Receiving Bay marks to an independently verified ordinary target."""
    return _list_saved_scoped_donor_to_ordinary_copy_candidates(source=source, target=target)


def _scoped_body_copy_selection_key(path, file_sha, si, bi, part, owner, seal, mark, binding):
    """Bind a selected existing mark to both independently verified owners."""
    key = _ordinary_saved_copy_key(mark)
    if key is None:
        return None
    return "scoped-body-copy:" + sha256(json.dumps(
        (path, file_sha, si, bi, part, owner, seal, key, binding),
        separators=(",", ":"),
    ).encode("utf-8")).hexdigest()


def _scoped_body_mark_option(mark, token, receipt):
    from .operator_manual_marking_groups import group_parameters, group_member_world_points, is_manual_group
    if token is None:
        return None
    if is_manual_group(mark):
        kind = group_parameters(mark)["kind"]
        if kind not in receipt.allowed_tools:
            return None
        point = group_member_world_points(mark)[0][1] if kind in ("l", "cross") else mark.offset
        return token, kind, point.x, point.y, None
    return _external_literal_option(mark, token, receipt)


def _ordinary_split_scope(snapshot):
    """Read a sole existing scope for identity comparison, never create one."""
    from .receiving_layout import normalize_receiving_layout
    if not snapshot.get("receiving_layout"):
        return None
    layout = normalize_receiving_layout(snapshot["receiving_layout"])
    cells = tuple((group["stable_id"], bay["stable_id"])
                  for group in layout["sets"] for bay in group["bays"])
    return cells[0] if len(cells) == 1 else None


def _scoped_body_donor_may_alias_ordinary_target(target, current, part, occupancy, scope):
    """A scoped Save As must not turn the same ordinary piece into a donor."""
    if part != current.part_key or not supports_saved_box_body_piece_copy_target(current):
        return False
    saved_scope = _ordinary_split_scope(target["target_snapshot"])
    live_scope = _ordinary_split_scope(target["target_live_snapshot"])
    # The ordinary root receipt is not a per-Bay owner. A matching durable
    # structure anchor remains an alias even if a Save As changes Bay labels.
    if current.owner_id is not None and occupancy["structure_owner_id"] == current.owner_id:
        return True
    # A stable different scope is useful only when both saved/live sources agree.
    if saved_scope != live_scope:
        return True
    if saved_scope is not None and saved_scope != scope:
        return False
    # Same/unknown scope plus an absent root owner cannot prove two pieces.
    # Distinct durable root stock owners can.
    return current.owner_id is None


def _iter_verified_saved_scoped_body_donors(saved, *, live_snapshot=None):
    """Enumerate only persisted Receiving physical occupants with replayed stock."""
    from .cabinet_types.policy import canonical_family_name
    from .receiving_layout import normalize_receiving_layout
    from .receiving_box_body_piece_owner import OCCUPANCY, open_receiving_body_piece_marking_draft
    from .manufacturing_contracts import freeze_manufacturing_value

    if (canonical_family_name(saved) != "受電箱"
            or saved.get("active_mode", "set_bay") != "set_bay"
            or saved.get("receiving_quantity_box")
            or not saved.get("receiving_layout")):
        return
    for si, group in enumerate(normalize_receiving_layout(saved["receiving_layout"])["sets"]):
        for bi, bay in enumerate(group["bays"]):
            for part, occupancy in bay.get(OCCUPANCY, {}).items():
                if part not in _BOX_BODY_COPY_PIECES:
                    continue
                try:
                    donor = open_receiving_body_piece_marking_draft(
                        saved, part, set_index=si, bay_index=bi)
                except (ValueError, TypeError, KeyError):
                    continue
                if (not donor.owner_id or donor.owner_id != occupancy["owner_id"]
                        or (donor.set_id, donor.bay_id) != (group["stable_id"], bay["stable_id"])):
                    continue
                if live_snapshot is not None:
                    try:
                        live = open_receiving_body_piece_marking_draft(
                            live_snapshot, part, set_index=si, bay_index=bi)
                    except (ValueError, TypeError, KeyError):
                        continue
                    if (live.owner_id != donor.owner_id
                            or (live.set_id, live.bay_id) != (donor.set_id, donor.bay_id)
                            or live.source_sha256 != donor.source_sha256
                            or freeze_manufacturing_value(live.saved_marks) !=
                               freeze_manufacturing_value(donor.saved_marks)):
                        continue
                yield si, bi, part, occupancy, donor


def _saved_scoped_body_donor_to_ordinary_rows(*, source, target, vault_only=False):
    """Existing verified scoped physical piece -> independent ordinary stock."""
    target_path, current, binding = _open_scoped_donor_ordinary_target(target, vault_only=vault_only)
    path, raw = _file_identity(source["source_project_path"], source["source_project_sha256"], "SOURCE")
    saved = _bound_project_snapshot(raw, source["source_snapshot"], "SOURCE")
    donor_live = None
    if Path(path).samefile(target_path):
        # Only the existing explicitly selected, independently owned normal
        # side-frame route is reachable here. Preserve the same-file refusal
        # for ordinary split/other targets and the external-only Vault route.
        if (vault_only or not supports_saved_upper_side_frame_copy_target(current)
                or target.get("target_version_id") is not None
                or source["source_project_sha256"] != target["target_project_sha256"]):
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_PROJECT")
        donor_live = target["target_live_snapshot"]
    rows = []
    for si, bi, part, occupancy, donor in _iter_verified_saved_scoped_body_donors(saved, live_snapshot=donor_live):
        if (donor.owner_id == current.owner_id or _scoped_body_donor_may_alias_ordinary_target(
                target, current, part, occupancy, (donor.set_id, donor.bay_id))):
            continue
        for mark in donor.saved_marks:
            if not _scoped_donor_target_accepts_mark(current, mark):
                continue
            token = _scoped_body_copy_selection_key(
                path, source["source_project_sha256"], si, bi, part, donor.owner_id,
                donor.source_sha256, mark, binding)
            option = _scoped_body_mark_option(mark, token, current)
            if option is not None:
                rows.append(((donor.owner_id, si, bi, part, *option), mark))
    if len({row[4] for row, _ in rows}) != len(rows):
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return tuple(rows), current


def list_saved_scoped_body_donor_to_vault_copy_candidates(*, source, target):
    """List explicit saved scoped body pieces without changing base-plate row shape."""
    from .cabinet_types.policy import canonical_family_name
    if (canonical_family_name(source["source_snapshot"]) != "受電箱"
            or not all(supports_saved_scoped_donor_to_vault_target(
                snapshot, target.get("target_opened_receipt"), target["target_part_key"],
                version_id=target.get("target_version_id"))
                for snapshot in (target["target_snapshot"], target["target_live_snapshot"]))):
        return ()
    rows, _ = _saved_scoped_body_donor_to_ordinary_rows(source=source, target=target, vault_only=True)
    return tuple(row for row, _ in rows)


def list_saved_scoped_body_donor_to_ordinary_copy_candidates(*, source, target):
    """Scoped Receiving physical pieces for independent ordinary Vault or split targets."""
    from .cabinet_types.policy import canonical_family_name
    if (canonical_family_name(source["source_snapshot"]) != "受電箱"
            or not all(supports_saved_scoped_donor_to_ordinary_target(
                snapshot, target.get("target_opened_receipt"), target["target_part_key"],
                version_id=target.get("target_version_id"))
                for snapshot in (target["target_snapshot"], target["target_live_snapshot"]))):
        return ()
    try:
        rows, _ = _saved_scoped_body_donor_to_ordinary_rows(source=source, target=target)
    except ValueError as error:
        # The ordinary chooser also lists its existing same-project donors.
        # An external-only scope must be absent, not abort that whole chooser.
        # Verify still rejects an explicit same-file scoped token.
        if error.args == ("MANUAL_COPY_SAME_PHYSICAL_PROJECT",):
            return ()
        raise
    return tuple(row for row, _ in rows)


def _verify_scoped_donor_to_ordinary_copy(*, source_group_id, source, target):
    from .cabinet_types.policy import canonical_family_name
    owner, part = source["source_scoped_owner_id"], source.get("source_part_key")
    if (not owner or part not in ("base_plate", *_BOX_BODY_COPY_PIECES)
            or source.get("source_owner_receipt") is not None or source.get("source_version_id") is not None):
        raise ValueError("MANUAL_COPY_EXPLICIT_PHYSICAL_SOURCE_REQUIRED")
    if part in _BOX_BODY_COPY_PIECES:
        rows, receipt = _saved_scoped_body_donor_to_ordinary_rows(source=source, target=target)
        matches = [mark for row, mark in rows
                   if row[0] == owner and row[3] == part and row[4] == source_group_id]
        if len(matches) != 1:
            raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
        return matches[0], receipt
    target_path, current, binding = _open_scoped_donor_ordinary_target(target)
    path, raw = _file_identity(source["source_project_path"], source["source_project_sha256"], "SOURCE")
    saved = _bound_project_snapshot(raw, source["source_snapshot"], "SOURCE")
    if Path(path).samefile(target_path):
        if owner != _require_same_project_scoped_split_donor(
                saved, target, current, source["source_project_sha256"]):
            raise ValueError("MANUAL_COPY_EXPLICIT_PHYSICAL_SOURCE_REQUIRED")
    if canonical_family_name(saved) != "受電箱":
        raise ValueError("MANUAL_COPY_SCOPED_RECEIVING_PHYSICAL_SOURCE_REQUIRED")
    if owner == current.owner_id:
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
    donor, seal = _open_verified_external_scoped_donor(saved, owner)
    matches = [mark for mark in donor.saved_marks if source_group_id and _external_scoped_owner_literal_key(
        mark, path, donor, seal, source["source_project_sha256"], binding,
    ) == source_group_id]
    if len(matches) != 1:
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    if (not _scoped_donor_target_accepts_mark(current, matches[0])
            or ("circle" if is_manual_round_mark(matches[0]) else "line") not in current.allowed_tools):
        raise ValueError("PHYSICAL_SHEET_MARKING_TOOL_UNSUPPORTED")
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return matches[0], current


def list_external_box_piece_scoped_copy_candidates(*, source, target, source_version_id=None):
    """Read verified external split-body or ordinary Vault literal strokes for the selected Bay."""
    target_path, current, target_seal = _open_external_box_piece_scoped_target(**target)
    target_binding = (target_path, target["target_project_sha256"], current.owner_id, target_seal,
                      tuple(current._selection.location))
    path, saved = _read_external_scoped_owner_source(source, target_path)
    if source_version_id is not None:
        _require_external_vault_donor_version(saved, source_version_id)
        target_binding = _bind_external_donor_version(target_binding, source_version_id)
    pieces = (_EXTERNAL_SCOPED_ORDINARY_VAULT_KEYS if source_version_id is not None else
              (*_BOX_BODY_COPY_PIECES, *_EXTERNAL_SCOPED_ORDINARY_VAULT_KEYS))
    rows = []
    for piece in pieces:
        try:
            _, receipt, marks = _open_external_scoped_box_piece(**source, source_part_key=piece,
                                                                source_version_id=source_version_id)
        except ValueError:
            continue
        if receipt.owner_id == current.owner_id:
            continue
        for mark in marks:
            key = _external_scoped_literal_key(mark, path, receipt, source["source_project_sha256"], target_binding)
            option = _external_literal_option(mark, key, current)
            if option is not None:
                rows.append((piece, *option))
    if len({(row[0], row[1]) for row in rows}) != len(rows):
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return tuple(rows)


def _external_scoped_body_literal_rows(path, saved, file_sha, current, binding, *, live_snapshot=None):
    """The scoped bottom-plate editor permits only its original literal tools."""
    rows = []
    for si, bi, part, _, donor in _iter_verified_saved_scoped_body_donors(saved, live_snapshot=live_snapshot):
        if donor.owner_id == current.owner_id:
            continue
        for mark in donor.saved_marks:
            token = _external_bound_literal_key(
                mark, path, file_sha, part, donor.owner_id, donor.source_sha256, binding,
                source_location=(si, bi, donor.set_id, donor.bay_id),
            )
            option = _external_literal_option(mark, token, current)
            if option is not None:
                rows.append(((donor.owner_id, si, bi, part, *option), mark))
    if len({row[4] for row, _ in rows}) != len(rows):
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    return tuple(rows)


def list_external_scoped_body_piece_copy_candidates(*, source, target):
    """Saved literal marks on explicit per-Bay body pieces, not base-plate aliases."""
    target_path, current, target_seal = _open_external_box_piece_scoped_target(**target)
    binding = (target_path, target["target_project_sha256"], current.owner_id, target_seal,
               tuple(current._selection.location))
    path, saved = _read_external_scoped_owner_source(source, target_path)
    rows = _external_scoped_body_literal_rows(
        path, saved, source["source_project_sha256"], current, binding,
    )
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return tuple(row for row, _ in rows)


def _same_project_ordinary_split_literal_rows(source, path, saved, current, binding, live_snapshot):
    """A sole-Bay ordinary root piece can donate to a different scoped bottom."""
    from .cabinet_types.policy import canonical_family_name
    from .manufacturing_contracts import freeze_manufacturing_value
    from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
    from .receiving_layout import normalize_receiving_layout
    from .receiving_box_body_piece_owner import OCCUPANCY

    scope = _ordinary_split_scope(saved)
    if (scope is None or scope != _ordinary_split_scope(live_snapshot)
            or tuple(current._selection.location) != (0, 0)
            or canonical_family_name(live_snapshot) != "受電箱"
            or live_snapshot.get("active_mode", "set_bay") != "set_bay"
            or live_snapshot.get("receiving_quantity_box")):
        return ()
    for snapshot in (saved, live_snapshot):
        bay = normalize_receiving_layout(snapshot["receiving_layout"])["sets"][0]["bays"][0]
        # An explicit scoped incarnation must use its own validated occupant.
        if bay.get(OCCUPANCY):
            return ()
    rows = []
    for part in _BOX_BODY_COPY_PIECES:
        try:
            _, receipt, marks = _open_external_scoped_box_piece(
                **source, source_part_key=part,
            )
            geometry = _resolve_bound_saved_marking_geometry(
                live_snapshot, part, resolve_saved_ordinary_copy_geometry,
            )
            live_receipt, live_marks = _read_copy_source_owner(
                live_snapshot, geometry, part, None,
            )
            if (not receipt.owner_id or receipt.owner_id == current.owner_id
                    or receipt.part_key != part or live_receipt.part_key != part
                    or receipt.output_capability != "verified_normal"
                    or live_receipt.output_capability != receipt.output_capability
                    or live_receipt.owner_id != receipt.owner_id
                    or live_receipt.source_sha256 != receipt.source_sha256
                    or freeze_manufacturing_value(live_marks) != freeze_manufacturing_value(marks)):
                continue
        except (ValueError, TypeError, KeyError):
            continue
        for mark in marks:
            token = _external_bound_literal_key(
                mark, path, source["source_project_sha256"], part, receipt.owner_id,
                receipt.source_sha256, binding, source_location=(0, 0, *scope),
            )
            option = _external_literal_option(mark, token, current)
            if option is not None:
                rows.append(((receipt.owner_id, 0, 0, part, *option), mark))
    return tuple(rows)


def _external_receipted_literal_rows(source, path, saved, current, binding, *, live_snapshot=None):
    """Use the same saved derived/custom stock reader for a scoped literal target."""
    from .cabinet_types.policy import canonical_family_name

    family = canonical_family_name(saved)
    if family == "金庫型" and live_snapshot is None:
        donors = _external_custom_marking_donors(source, saved)
    elif (family == "受電箱" and saved.get("active_mode", "set_bay") == "set_bay"
          and not saved.get("receiving_quantity_box")):
        donors = _external_receiving_derived_donors(source, saved, live_snapshot=live_snapshot)
    else:
        return ()
    rows = []
    for si, bi, part, receipt, marks in donors:
        if receipt.owner_id == current.owner_id:
            continue
        for mark in marks:
            if not _saved_copy_part_accepts_mark(part, mark):
                continue
            token = _external_bound_literal_key(
                mark, path, source["source_project_sha256"], part, receipt.owner_id,
                receipt.source_sha256, binding, source_location=(si, bi),
            )
            option = _external_literal_option(mark, token, current)
            if option is not None:
                rows.append(((receipt.owner_id, si, bi, part, *option), mark))
    if live_snapshot is not None:
        # The same saved project can also contain explicit scoped body owners.
        # Reuse their original literal selector and require their current stock.
        rows.extend(_external_scoped_body_literal_rows(
            path, saved, source["source_project_sha256"], current, binding,
            live_snapshot=live_snapshot,
        ))
        rows.extend(_same_project_ordinary_split_literal_rows(
            source, path, saved, current, binding, live_snapshot,
        ))
    if len({row[4] for row, _ in rows}) != len(rows):
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    return tuple(rows)


def list_external_receipted_marking_copy_candidates(*, source, target):
    """Saved derived Receiving or standalone Custom literals for an explicit Bay bottom plate."""
    target_path, current, target_seal = _open_external_box_piece_scoped_target(**target)
    binding = (target_path, target["target_project_sha256"], current.owner_id, target_seal,
               tuple(current._selection.location))
    path, saved = _read_external_scoped_owner_source(source, target_path)
    rows = _external_receipted_literal_rows(source, path, saved, current, binding)
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return tuple(row for row, _ in rows)


def _same_project_receipted_source(source, target, target_path):
    """A same-file copy is a different physical owner, not an external project."""
    from .cabinet_types.policy import canonical_family_name

    path, raw = _file_identity(source["source_project_path"], source["source_project_sha256"], "SOURCE")
    saved = _bound_project_snapshot(raw, source["source_snapshot"], "SOURCE")
    if (not Path(path).samefile(target_path)
            or source["source_project_sha256"] != target["target_project_sha256"]
            or canonical_family_name(saved) != "受電箱"
            or saved.get("active_mode", "set_bay") != "set_bay"
            or saved.get("receiving_quantity_box")):
        raise ValueError("MANUAL_COPY_SAME_PHYSICAL_PROJECT")
    return path, saved


def list_same_project_receipted_marking_copy_candidates(*, source, target):
    """Saved derived or scoped body ink in the same Receiving project to a selected bottom plate."""
    target_path, current, target_seal = _open_external_box_piece_scoped_target(**target)
    binding = (target_path, target["target_project_sha256"], current.owner_id, target_seal,
               tuple(current._selection.location))
    path, saved = _same_project_receipted_source(source, target, target_path)
    rows = _external_receipted_literal_rows(
        source, path, saved, current, binding, live_snapshot=target["target_live_snapshot"],
    )
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return tuple(row for row, _ in rows)


def verify_external_box_piece_scoped_copy(*, source, target, source_group_id,
                                          source_part_key=None, source_owner_id=None,
                                          source_scoped_part_key=None, source_receipted_part_key=None,
                                          same_project_receipted=False, source_version_id=None):
    """Recheck an exact donor, explicit selected Bay, and literal selection without writes."""
    target_path, current, target_seal = _open_external_box_piece_scoped_target(**target)
    target_binding = (target_path, target["target_project_sha256"], current.owner_id, target_seal,
                      tuple(current._selection.location))
    if (type(same_project_receipted) is not bool
            or (same_project_receipted and source_receipted_part_key is None)
            or (source_part_key is None) == (source_owner_id is None)
            or (source_scoped_part_key is not None
                and (source_owner_id is None or source_scoped_part_key not in _BOX_BODY_COPY_PIECES))
            or (source_receipted_part_key is not None
                and (source_owner_id is None or source_scoped_part_key is not None))):
        raise ValueError("MANUAL_COPY_EXPLICIT_PHYSICAL_SOURCE_REQUIRED")
    if source_version_id is not None:
        if source_part_key not in _EXTERNAL_SCOPED_ORDINARY_VAULT_KEYS or source_owner_id is not None:
            raise ValueError("MANUAL_COPY_EXPLICIT_QUANTITY_VERSION_REQUIRED")
        target_binding = _bind_external_donor_version(target_binding, source_version_id)
    if source_receipted_part_key is not None:
        if same_project_receipted:
            path, saved = _same_project_receipted_source(source, target, target_path)
            live_snapshot = target["target_live_snapshot"]
        else:
            path, saved = _read_external_scoped_owner_source(source, target_path)
            live_snapshot = None
        if source_owner_id == current.owner_id:
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
        rows = _external_receipted_literal_rows(
            source, path, saved, current, target_binding, live_snapshot=live_snapshot,
        )
        matches = [mark for row, mark in rows if row[0] == source_owner_id
                   and row[3] == source_receipted_part_key and row[4] == source_group_id]
    elif source_scoped_part_key is not None:
        path, saved = _read_external_scoped_owner_source(source, target_path)
        if source_owner_id == current.owner_id:
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
        rows = _external_scoped_body_literal_rows(
            path, saved, source["source_project_sha256"], current, target_binding,
        )
        matches = [mark for row, mark in rows if row[0] == source_owner_id
                   and row[3] == source_scoped_part_key and row[4] == source_group_id]
    elif source_owner_id is not None:
        from .cabinet_types.policy import canonical_family_name
        path, saved = _read_external_scoped_owner_source(source, target_path)
        if canonical_family_name(saved) != "受電箱":
            raise ValueError("MANUAL_COPY_SCOPED_RECEIVING_PHYSICAL_SOURCE_REQUIRED")
        if source_owner_id == current.owner_id:
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
        donor, seal = _open_verified_external_scoped_donor(saved, source_owner_id)
        matches = [mark for mark in donor.saved_marks if source_group_id and _external_scoped_owner_literal_key(
            mark, path, donor, seal, source["source_project_sha256"], target_binding,
        ) == source_group_id]
    else:
        path, receipt, marks = _open_external_scoped_box_piece(**source, source_part_key=source_part_key,
                                                               source_version_id=source_version_id)
        if Path(path).samefile(target_path):
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_PROJECT")
        if receipt.owner_id == current.owner_id:
            raise ValueError("MANUAL_COPY_SAME_PHYSICAL_OWNER")
        matches = [mark for mark in marks if source_group_id and _external_scoped_literal_key(
            mark, path, receipt, source["source_project_sha256"], target_binding,
        ) == source_group_id]
    if len(matches) != 1:
        raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
    if ("circle" if is_manual_round_mark(matches[0]) else "line") not in current.allowed_tools:
        raise ValueError("PHYSICAL_SHEET_MARKING_TOOL_UNSUPPORTED")
    _file_identity(path, source["source_project_sha256"], "SOURCE")
    _file_identity(target_path, target["target_project_sha256"], "TARGET")
    return matches[0], current


def place_external_box_piece_scoped_copy(*, target_features, target_position, **ports):
    """Stage the verified existing literal in the receiving editor's own material validator."""
    from .manufacturing_contracts import freeze_manufacturing_value, thaw_manufacturing_value
    from .project_feature_codec import restore_quantity_feature_from_manufacturing_transport
    from .operator_physical_sheet_marking import validate_physical_sheet_marking_draft

    mark, current = verify_external_box_piece_scoped_copy(**ports)
    existing = tuple(target_features)
    placed = _place_verified_scoped_literal(mark, current, existing, target_position)
    # Reuse the established Engine request feature transport used by Primary.
    # A newly authored mark is persisted in that representation, so the saved
    # direct writer and the reopened Main writer receive the same literal.
    # Recheck the canonical mark against the exact scoped target material.
    canonical = restore_quantity_feature_from_manufacturing_transport(
        thaw_manufacturing_value(freeze_manufacturing_value(placed)),
    )
    try:
        validate_physical_sheet_marking_draft(current, (*existing, canonical))
    except ValueError as error:
        raise ManualCopyPlacementRejected(str(error)) from error
    return canonical


def supports_scoped_body_piece_copy_target(receipt):
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
    return (isinstance(receipt,SelectedPhysicalMarkingReceipt)
        and receipt.part_key in _BOX_BODY_COPY_PIECES and receipt.marking_only
        and receipt.output_capability=="verified_normal"
        and isinstance(receipt.receiving_body_piece_scope,tuple)
        and len(receipt.receiving_body_piece_scope)==4)


def _scoped_body_piece_copy_target(*, project_path, project_sha256, saved_snapshot,
                                   live_snapshot, opened_target, bound_geometry, current_workspace):
    """Same saved project; compare the selected physical target, not the Bay label."""
    from .receiving_box_body_piece_owner import (
        open_receiving_body_piece_marking_draft, open_selected_receiving_body_piece_marking_draft,
    )
    from .manufacturing_contracts import freeze_manufacturing_value
    if not supports_scoped_body_piece_copy_target(opened_target):
        raise ValueError("SCOPED_COPY_TARGET_EDITOR_REQUIRED")
    path, raw = _file_identity(project_path,project_sha256,"TARGET")
    saved = _bound_project_snapshot(raw,saved_snapshot,"TARGET")
    scope = opened_target.receiving_body_piece_scope
    current = open_selected_receiving_body_piece_marking_draft(live_snapshot,opened_target.part_key,
        scope,bound_geometry=bound_geometry,current_workspace=current_workspace)
    original = open_receiving_body_piece_marking_draft(saved,opened_target.part_key,
        set_index=scope[0],bay_index=scope[1])
    if ((original.set_id,original.bay_id)!=scope[2:]
            or original.owner_id!=current.owner_id or current.owner_id!=opened_target.owner_id
            or original.source_sha256!=current.source_sha256 or current.source_sha256!=opened_target.source_sha256
            or freeze_manufacturing_value(original.saved_marks)!=freeze_manufacturing_value(current.saved_marks)):
        raise ValueError("MANUAL_COPY_TARGET_EDITOR_SESSION_STALE")
    return path,saved,current


def _external_receiving_derived_donors(source, saved, *, live_snapshot=None):
    """Read existing derived physical donors; same-project use also replays live ownership."""
    from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
    from .receiving_layout import normalize_receiving_layout
    from .operator_root_marking_store import read_workspace_marking_owner_record
    from .receiving_upper_inner_panel_owner import (
        UPPER_PANEL_KEY, open_receiving_upper_inner_panel_owner_receipt,
    )
    from .receiving_upper_inner_top_frame_owner import (
        TOP_FRAME_KEY, open_receiving_upper_top_frame_owner_receipt,
    )
    from .receiving_upper_inner_side_frame_owner import (
        KEYS, open_receiving_upper_side_frame_owner_receipt,
    )

    def read(part, owner=None, *, si=0, bi=0):
        _, receipt, marks = _open_ordinary_saved_copy_source(
            **source, source_part_key=part,
            resolve_saved_geometry=resolve_saved_ordinary_copy_geometry,
            source_owner_receipt=owner,
        )
        if (not receipt.owner_id or receipt.part_key != part
                or receipt.output_capability != "verified_normal"
                or (owner is not None and receipt.owner_id != owner.owner_id)):
            raise ValueError("MANUAL_COPY_PHYSICAL_OWNER_UNRESOLVED")
        if live_snapshot is not None:
            from .manufacturing_contracts import freeze_manufacturing_value
            from .receiving_layout import project_receiving_bay_legacy_aliases
            # Reproject the actual live source Bay, not the selected target's
            # transient legacy aliases. The original receipt/stock reader still
            # rejects an unsupported NFB or replaced source owner.
            live = project_receiving_bay_legacy_aliases(live_snapshot, set_index=si, bay_index=bi)
            geometry = _resolve_bound_saved_marking_geometry(live, part, resolve_saved_ordinary_copy_geometry,
                source_owner_receipt=owner)
            current, current_marks = _read_copy_source_owner(live, geometry, part, None,
                source_owner_receipt=owner)
            if (current.part_key != receipt.part_key or current.owner_id != receipt.owner_id
                    or current.source_sha256 != receipt.source_sha256
                    or current.output_capability != receipt.output_capability
                    or freeze_manufacturing_value(current_marks) != freeze_manufacturing_value(marks)):
                raise ValueError("MANUAL_COPY_LIVE_SOURCE_CHANGED")
        return receipt, marks

    # C stock still uses its existing single-Bay source contract. No multi-
    # Bay source or implicit version assignment is admitted here.
    try:
        c_part = select_saved_c_marking_copy_part(saved)
        receipt, marks = read(c_part)
    except (ValueError, TypeError, KeyError):
        pass
    else:
        yield 0, 0, c_part, receipt, marks

    # Use explicit current occupant receipts per existing saved Bay, including
    # their stable identity. Failure of one donor does not hide other owners.
    readers = (
        (UPPER_PANEL_KEY, open_receiving_upper_inner_panel_owner_receipt),
        (TOP_FRAME_KEY, open_receiving_upper_top_frame_owner_receipt),
        *((key, open_receiving_upper_side_frame_owner_receipt) for key in KEYS.values()),
    )
    layout = normalize_receiving_layout(saved["receiving_layout"])
    for si, group in enumerate(layout["sets"]):
        for bi, _ in enumerate(group["bays"]):
            for part, open_owner in readers:
                try:
                    owner = open_owner(saved, part, set_index=si, bay_index=bi)
                    if read_workspace_marking_owner_record(saved, owner.owner_id) is None:
                        continue
                    receipt, marks = read(part, owner, si=si, bi=bi)
                except (ValueError, TypeError, KeyError):
                    continue
                yield si, bi, part, receipt, marks


def _external_custom_marking_donors(source, saved):
    """Read CHECK-only Custom ink without granting the donor a new writer."""
    from .custom_part_catalog import resolve_custom_part_catalog
    from .operator_root_marking_store import read_workspace_marking_owner_record
    from .operator_saved_endcap_copy_inputs import resolve_saved_ordinary_copy_geometry
    for part, item in resolve_custom_part_catalog(saved).snapshot()["items"].items():
        owner = item.get("physical_owner_id")
        if not owner or read_workspace_marking_owner_record(saved, owner) is None:
            continue
        try:
            _, receipt, marks = _open_ordinary_saved_copy_source(
                **source, source_part_key=part,
                resolve_saved_geometry=resolve_saved_ordinary_copy_geometry,
            )
        except (ValueError, TypeError, KeyError):
            continue
        if (receipt.part_key == part and receipt.owner_id == owner
                and receipt.output_capability == "check_only"):
            yield None, None, part, receipt, marks


def _scoped_body_piece_copy_rows(*, project_path,project_sha256,saved_snapshot,
                                live_snapshot,opened_target,bound_geometry,current_workspace,external_source=None):
    from .manufacturing_contracts import freeze_manufacturing_value
    from .cabinet_types.policy import canonical_family_name
    from .box_body_structure_state import read_box_body_piece_marking_owner
    from .operator_scoped_base_plate_marks import _current_owners, normalize_scoped_base_plate_marks
    from .receiving_layout import normalize_receiving_layout
    from .receiving_box_body_piece_owner import OCCUPANCY, open_receiving_body_piece_marking_draft
    path,saved,current = _scoped_body_piece_copy_target(project_path=project_path,project_sha256=project_sha256,
        saved_snapshot=saved_snapshot,live_snapshot=live_snapshot,opened_target=opened_target,
        bound_geometry=bound_geometry,current_workspace=current_workspace)
    binding = (current.set_id,current.bay_id,current.part_key,current.owner_id,current.source_sha256)
    donor_path, donor_file_sha = path, project_sha256
    external = external_source is not None
    source_version_id = None
    if external:
        source_fields = {"source_project_path", "source_project_sha256", "source_snapshot"}
        if (not isinstance(external_source, Mapping)
                or set(external_source) not in (source_fields, source_fields | {"source_version_id"})):
            raise ValueError("MANUAL_COPY_SOURCE_PROJECT_REQUIRED")
        donor_path, saved = _read_external_scoped_owner_source(external_source, path)
        donor_file_sha = external_source["source_project_sha256"]
        binding = (path, project_sha256, *binding)
        if "source_version_id" in external_source:
            source_version_id = external_source["source_version_id"]
            _require_external_vault_donor_version(saved, source_version_id)
            binding = _bind_external_donor_version(binding, source_version_id)
    rows=[]
    def append(si,bi,part,owner,seal,marks):
        if owner==current.owner_id:
            return
        for mark in marks:
            if not _saved_copy_part_accepts_mark(part, mark):
                continue
            token = _scoped_body_copy_selection_key(
                donor_path, donor_file_sha, si, bi, part, owner, seal, mark, binding)
            option = _scoped_body_mark_option(mark, token, current.receipt)
            if option is not None:
                rows.append(((si,bi,part,owner,*option),mark))

    def finish():
        if len({row[4] for row, _ in rows}) != len(rows):
            raise ValueError("MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS")
        if external:
            _file_identity(donor_path, donor_file_sha, "SOURCE")
        _file_identity(path, project_sha256, "TARGET")
        return tuple(rows), current.receipt

    if external and canonical_family_name(saved) == "金庫型":
        # Reuse the original independently verified ordinary Vault donor.
        # A single ordinary plate has no scoped Bay address. Its persisted
        # physical owner and stock seal bind the literal to this selected target.
        from .operator_physical_sheet_marking import is_manual_straight_mark
        from .operator_manual_marking_groups import is_manual_group
        for part in _EXTERNAL_SCOPED_ORDINARY_VAULT_KEYS:
            try:
                _, receipt, marks = _open_external_scoped_box_piece(
                    **external_source, source_part_key=part,
                )
            except ValueError:
                continue
            for mark in marks:
                if receipt.owner_id and (is_manual_straight_mark(mark) or is_manual_round_mark(mark)
                                         or is_manual_group(mark)):
                    # The selected split-body receipt already owns group tools
                    # and the shared placement validator, including every member.
                    append(None, None, part, receipt.owner_id, receipt.source_sha256, (mark,))
        if source_version_id is None:
            for si, bi, part, receipt, marks in _external_custom_marking_donors(external_source, saved):
                append(si, bi, part, receipt.owner_id, receipt.source_sha256, marks)
        return finish()
    if external and (canonical_family_name(saved) != "受電箱"
                     or saved.get("active_mode", "set_bay") != "set_bay"
                     or saved.get("receiving_quantity_box")):
        return finish()
    if external:
        derived_source = external_source
    else:
        derived_source = dict(source_snapshot=saved, source_project_path=path,
                              source_project_sha256=project_sha256)
    for si, bi, part, receipt, marks in _external_receiving_derived_donors(
            derived_source, saved, live_snapshot=None if external else live_snapshot):
        append(si, bi, part, receipt.owner_id, receipt.source_sha256, marks)
    # A verified ordinary Receiving split plate in a separate single-Bay
    # project has its own root owner, not a scoped occupant. Read it through
    # the same source witness used by ordinary cross-board copy; never reuse
    # an unresolved root on a multi-Bay source or on a scoped incarnation.
    if external:
        source_scope = _ordinary_split_scope(saved)
        if source_scope is not None:
            source_bay = normalize_receiving_layout(saved["receiving_layout"])["sets"][0]["bays"][0]
            if not source_bay.get(OCCUPANCY):
                for part in _BOX_BODY_COPY_PIECES:
                    try:
                        _, receipt, marks = _open_external_scoped_box_piece(
                            **external_source, source_part_key=part,
                        )
                    except ValueError:
                        continue
                    if not receipt.owner_id:
                        continue
                    # Same source stock through Save As is not an external
                    # donor. Before owner allocation, the same scope+part
                    # also cannot prove a distinct physical board.
                    if part == current.part_key and (
                        receipt.owner_id == read_box_body_piece_marking_owner(current.structure, part)
                        or (source_scope == (current.set_id, current.bay_id) and current.owner_id is None)
                    ):
                        continue
                    append(0, 0, part, receipt.owner_id, receipt.source_sha256, marks)
    ledger=normalize_scoped_base_plate_marks(saved)
    for (si,bi),owner in _current_owners(saved).items():
        if owner is None or owner not in ledger:
            continue
        try:
            donor,seal=(_open_verified_external_scoped_donor(saved,owner) if external
                        else _open_scoped_copy_owner(saved,owner))
            if not external:
                live,live_seal=_open_scoped_copy_owner(live_snapshot,owner)
                if seal!=live_seal or freeze_manufacturing_value(donor.saved_marks)!=freeze_manufacturing_value(live.saved_marks):
                    continue
        except (ValueError,TypeError,KeyError):
            continue
        append(si,bi,"base_plate",owner,seal,donor.saved_marks)
    for si,group in enumerate(normalize_receiving_layout(saved["receiving_layout"])["sets"]):
        for bi,bay in enumerate(group["bays"]):
            for part,occ in bay.get(OCCUPANCY,{}).items():
                if occ["owner_id"]==current.owner_id or (not external and
                        (si,bi,part)==(*opened_target.receiving_body_piece_scope[:2],current.part_key)):
                    continue
                # Save As must not turn an earlier, unassigned incarnation of
                # this same scoped piece into its own external donor.
                if (external and part == current.part_key and
                        (group["stable_id"], bay["stable_id"]) == (current.set_id, current.bay_id)
                        and (current.owner_id is None or occ["structure_owner_id"] ==
                             read_box_body_piece_marking_owner(current.structure, part))):
                    continue
                try:
                    donor=open_receiving_body_piece_marking_draft(saved,part,set_index=si,bay_index=bi)
                    if donor.owner_id!=occ["owner_id"]:
                        continue
                    if not external:
                        live=open_receiving_body_piece_marking_draft(live_snapshot,part,set_index=si,bay_index=bi)
                        if (donor.owner_id!=live.owner_id or donor.source_sha256!=live.source_sha256
                                or freeze_manufacturing_value(donor.saved_marks)!=freeze_manufacturing_value(live.saved_marks)):
                            continue
                except (ValueError,TypeError,KeyError):
                    continue
                append(si,bi,part,donor.owner_id,donor.source_sha256,donor.saved_marks)
    return finish()


def list_saved_scoped_body_piece_copy_candidates(**ports):
    rows,_=_scoped_body_piece_copy_rows(**ports)
    return tuple(row for row,_ in rows)


def verify_saved_scoped_body_piece_copy(*,source_group_id,**ports):
    rows,receipt=_scoped_body_piece_copy_rows(**ports)
    matches=[mark for row,mark in rows if row[4]==source_group_id]
    if len(matches)!=1:
        raise ValueError("SCOPED_COPY_LIVE_SOURCE_CHANGED")
    return matches[0],receipt


def place_saved_scoped_body_piece_copy(*,target_features,target_position,**ports):
    from .operator_manual_marking_groups import is_manual_group, group_parameters
    from .operator_physical_sheet_marking import validate_physical_sheet_marking_draft
    mark,receipt=verify_saved_scoped_body_piece_copy(**ports)
    if not is_manual_group(mark):
        return _place_verified_scoped_literal(mark,receipt,target_features,target_position)
    try:
        existing=tuple(target_features)
        validate_physical_sheet_marking_draft(receipt,existing)
        clone=_clone_copy_group(mark,group_parameters(mark)["group_id"],target_position)
        validate_physical_sheet_marking_draft(receipt,(*existing,clone))
    except ValueError as exc:
        raise ManualCopyPlacementRejected(str(exc)) from exc
    return clone
