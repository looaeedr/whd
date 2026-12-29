"""Open an existing certified C-divider marking draft for an explicit Bay."""
from .operator_persisted_marking_candidate import _verify_original
from .operator_root_marking_store import WorkspaceOwnerMarkingDraft, read_workspace_marking_owner_record
from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt, _source_sha256
from .receiving_horizontal_divider_owner import ReceivingHorizontalDividerOwnerReceipt
from .receiving_saved_c_divider_source import resolve_saved_receiving_c_divider_stock_for_bay
from .receiving_upper_inner_side_frame_owner import selected_receiving_side_frame_scope
from .operator_physical_sheet_marking_preview import open_selected_physical_marking_preview


def selected_receiving_c_marking_scope(snapshot, part_key, *, current_workspace):
    """Identify one explicitly selected C in the proved single-Set, multi-Bay route."""
    from collections.abc import Mapping
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_horizontal_divider_owner import open_receiving_horizontal_divider_owner_receipt
    from .receiving_layout import normalize_receiving_layout
    from .receiving_saved_c_divider_source import is_c_divider_source_guard_key

    if not is_c_divider_source_guard_key(part_key) or not is_receiving_snapshot(snapshot):
        return None
    if snapshot.get("active_mode", "set_bay") != "set_bay" or "receiving_quantity_box" in snapshot:
        return None
    layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
    if len(layout["sets"]) != 1 or len(layout["sets"][0]["bays"]) < 2:
        return None
    scope = selected_receiving_side_frame_scope(snapshot)
    if scope is None:
        return None
    if (not isinstance(current_workspace, Mapping)
            or current_workspace.get("active_mode", "set_bay") != "set_bay"
            or normalize_receiving_layout(current_workspace.get("receiving_layout")) != layout):
        raise ValueError("ROOT_MARKING_OWNER_STALE")
    i, j, _, _ = scope
    owner = open_receiving_horizontal_divider_owner_receipt(
        snapshot, part_key, set_index=i, bay_index=j,
    )
    return i, j, owner


def open_selected_receiving_c_marking_draft(snapshot, expected_owner, *, bound_geometry):
    """Read and validate one current marking draft without admitting publication.

    The runtime Set/Bay choice must match the persisted occupant receipt.
    Both saved stock and the same-operation bound geometry must verify.
    """
    if not isinstance(expected_owner, ReceivingHorizontalDividerOwnerReceipt):
        raise ValueError('C_DIVIDER_SAVED_BOUND_OWNER_REQUIRED')
    try:
        scope = selected_receiving_side_frame_scope(snapshot)
    except ValueError as exc:
        raise ValueError('ROOT_MARKING_OWNER_STALE') from exc
    if scope is None or scope[2:] != (expected_owner.set_id, expected_owner.bay_id):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    owner, replay = resolve_saved_receiving_c_divider_stock_for_bay(
        snapshot, expected_owner.part_key, set_index=scope[0], bay_index=scope[1],
        expected_owner=expected_owner, bound_geometry=bound_geometry,
    )
    selected = open_selected_physical_marking_preview(replay, owner.part_key)
    _verify_original(selected._render)
    seal = _source_sha256(snapshot, selected, include_original_ink=True)
    receipt = SelectedPhysicalMarkingReceipt(
        owner.part_key, owner.owner_id, selected, 'verified_normal', seal, marking_only=True,
    )
    record = read_workspace_marking_owner_record(snapshot, owner.owner_id)
    if record is not None and record['source_sha256'] != seal:
        raise ValueError('ROOT_MARKING_SOURCE_STALE')
    marks = () if record is None else tuple(receipt.validate(record['features']))
    return receipt, WorkspaceOwnerMarkingDraft(owner.part_key, owner.owner_id, seal, marks, record)


def commit_selected_receiving_c_marking_draft(snapshot, expected_owner, opened, marks, *, bound_geometry):
    """Return a validated replacement ledger; never persist or stage a DXF here."""
    from collections.abc import Mapping
    from .operator_root_marking_store import (
        ROOT_MARKING_STORE_KEY, _root_store, normalize_workspace_root_marking_store,
    )

    if not isinstance(opened, WorkspaceOwnerMarkingDraft):
        raise ValueError('ROOT_MARKING_DRAFT_REQUIRED')
    if (not isinstance(expected_owner, ReceivingHorizontalDividerOwnerReceipt)
            or (opened.part_key, opened.owner_id) != (expected_owner.part_key, expected_owner.owner_id)):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    receipt, current = open_selected_receiving_c_marking_draft(
        snapshot, expected_owner, bound_geometry=bound_geometry,
    )
    if opened.source_sha256 != current.source_sha256:
        raise ValueError('ROOT_MARKING_SOURCE_STALE')
    if opened._saved_record != current._saved_record:
        raise ValueError('ROOT_MARKING_DRAFT_STALE')
    nested = snapshot.get('workspace')
    if (isinstance(nested, Mapping) and ROOT_MARKING_STORE_KEY in nested and ROOT_MARKING_STORE_KEY in snapshot
            and normalize_workspace_root_marking_store(nested[ROOT_MARKING_STORE_KEY]) != _root_store(snapshot)):
        raise ValueError('ROOT_MARKING_WORKSPACE_STALE')
    accepted = tuple(receipt.validate(marks))
    store = _root_store(snapshot)
    if accepted:
        store['records'][receipt.owner_id] = {'source_sha256': receipt.source_sha256, 'features': accepted}
    else:
        store['records'].pop(receipt.owner_id, None)
    return normalize_workspace_root_marking_store(store)


def plan_selected_receiving_c_main_export(snapshot, flags, *, current_workspace, group_mode):
    """Admit only the selected, saved C record for the existing physical-sheet route."""
    from .operator_root_marking_store import _root_store
    from .receiving_saved_c_divider_source import saved_c_marking_occupants

    if not (flags.get('box_body') or flags.get('door')):
        return None
    records = _root_store(snapshot)['records']
    # Legacy selected exports do not carry canonical layout without C marks.
    if not any(owner.startswith('divider-owner:') for owner in records):
        return None
    owners = tuple((key, owner) for key, owner in saved_c_marking_occupants(snapshot) if owner in records)
    if not owners:
        return None
    if len(owners) != 1 or set(records) != {owners[0][1]} or group_mode is not None:
        # Other marking owners and grouped output have separate contracts.
        # Leave the older single-Bay route untouched.
        from .receiving_saved_c_divider_source import resolve_saved_c_marking_owner
        if len(owners) == 1 and resolve_saved_c_marking_owner(snapshot, owners[0][0]) == owners[0][1]:
            return None
        raise ValueError('C_DIVIDER_MARKING_SCOPE_UNSUPPORTED')
    key, owner_id = owners[0]
    selected = selected_receiving_c_marking_scope(snapshot, key, current_workspace=current_workspace)
    if selected is None:
        return None
    if selected[2].owner_id != owner_id:
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    return selected[2]


def require_saved_receiving_c_main_export_basis(saved, current, owner):
    """Compare the saved mark and topology; the runtime Bay selection is not persisted."""
    from collections.abc import Mapping
    from .receiving_layout import normalize_receiving_layout

    if not isinstance(saved, Mapping) or not isinstance(owner, ReceivingHorizontalDividerOwnerReceipt):
        raise ValueError('C_DIVIDER_MARKING_SOURCE_CHANGED')
    record = read_workspace_marking_owner_record(current, owner.owner_id)
    if (record is None or read_workspace_marking_owner_record(saved, owner.owner_id) != record
            or normalize_receiving_layout(saved.get('receiving_layout'))
            != normalize_receiving_layout(current.get('receiving_layout'))):
        raise ValueError('C_DIVIDER_MARKING_SOURCE_CHANGED')


def plan_selected_c_marking_output(snapshot, flags, expected_owner, *, group_mode, require_bay_identity, guard):
    """Authorize one explicitly named C record in existing per-Bay output."""
    from .operator_root_marking_store import _root_store
    from .receiving_saved_c_divider_source import saved_c_marking_occupants, require_no_selected_c_marking_in_multibay_output

    if expected_owner is None:
        require_no_selected_c_marking_in_multibay_output(snapshot, flags)
        return None
    if (not isinstance(expected_owner, ReceivingHorizontalDividerOwnerReceipt)
            or not (flags.get('box_body') or flags.get('door'))
            or group_mode is not None or require_bay_identity is not True or not callable(guard)):
        raise ValueError('C_DIVIDER_MARKING_SCOPE_UNSUPPORTED')
    scope = selected_receiving_side_frame_scope(snapshot)
    if scope is None or scope[2:] != (expected_owner.set_id, expected_owner.bay_id):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    from .receiving_horizontal_divider_owner import open_receiving_horizontal_divider_owner_receipt
    open_receiving_horizontal_divider_owner_receipt(
        snapshot, expected_owner.part_key, set_index=scope[0], bay_index=scope[1], expected=expected_owner,
    )
    records = _root_store(snapshot)['records']
    if tuple((k, o) for k, o in saved_c_marking_occupants(snapshot) if o in records) != (
        (expected_owner.part_key, expected_owner.owner_id),
    ):
        raise ValueError('C_DIVIDER_MARKING_SCOPE_UNSUPPORTED')
    return scope[:2] + (expected_owner.part_key,)


def apply_selected_c_marking_output(snapshot, owner, render, *, bound_geometry):
    """Append validated manual MARKING to the exact already-normal C sheet."""
    from dataclasses import replace
    from .operator_physical_sheet_marking_preview import project_selected_physical_marking_features
    from .sheetmetal_drawing import DrawingScene

    receipt, draft = open_selected_receiving_c_marking_draft(snapshot, owner, bound_geometry=bound_geometry)
    if not draft.saved_marks or render.scene != receipt.source._render.scene:
        raise ValueError('C_DIVIDER_MARKING_SOURCE_CHANGED')
    original = tuple(render.scene.primitives)
    ink = project_selected_physical_marking_features(receipt.source, draft.saved_marks, _allow_shapes=True)
    if not ink or any(primitive.layer != 'MARKING' for primitive in ink):
        raise ValueError('C_DIVIDER_MARKING_SOURCE_CHANGED')
    return replace(render, scene=DrawingScene([*original, *ink]))
