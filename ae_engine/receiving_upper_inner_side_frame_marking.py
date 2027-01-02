"""Marking admission for the already verified upper Receiving side-frame stock.

Identity, frame geometry and manufacture remain with the existing owners.
"""
from collections.abc import Mapping
from dataclasses import dataclass

from .receiving_upper_inner_side_frame_owner import (
    KEYS, OCCUPANCY, resolve_saved_upper_side_frame_occupant,
    ReceivingUpperSideFrameOwnerReceipt,
    open_receiving_upper_side_frame_owner_receipt,
    open_saved_upper_side_frame_owner_receipt_by_identity,
    find_saved_upper_side_frame_owner_receipt,
    locate_saved_upper_side_frame_owner,
    resolve_saved_upper_side_frame_stock,
    selected_receiving_side_frame_scope,
)


def is_upper_side_frame_marking_key(part_key):
    return part_key in KEYS.values()


def upper_side_frame_marking_side_label(part_key):
    for side, key in KEYS.items():
        if part_key == key:
            return '左' if side == 'left' else '右'
    raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')


def _saved_side_occupants(snapshot):
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if not isinstance(snapshot, Mapping) or not is_receiving_snapshot(snapshot) or not snapshot.get('receiving_layout'):
        return ()
    layout = normalize_receiving_layout(snapshot['receiving_layout'])
    return tuple((KEYS[side], occupant['owner_id'])
                 for group in layout['sets'] for bay in group['bays']
                 for side, field in OCCUPANCY.items()
                 if (occupant := bay.get(field)) is not None)


def saved_upper_side_frame_marking_occupants(snapshot):
    return tuple(owner for _, owner in _saved_side_occupants(snapshot))


def has_saved_upper_side_frame_marking_owner(snapshot):
    return bool(_saved_side_occupants(snapshot))


def require_current_saved_upper_side_frame_occupant(snapshot, current_workspace, *, part_key, expected_owner):
    """Reject a stale Designer receipt, including Main edits before idle sync."""
    current = {**snapshot, 'receiving_layout': current_workspace.get('receiving_layout'),
               'active_mode': current_workspace.get('active_mode', snapshot.get('active_mode'))}
    if (expected_owner is None
            or resolve_saved_upper_side_frame_occupant(snapshot, part_key) != expected_owner
            or resolve_saved_upper_side_frame_occupant(current, part_key) != expected_owner):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    from .receiving_layout import normalize_receiving_layout
    def stock_inputs(data):
        bay = normalize_receiving_layout(data['receiving_layout'])['sets'][0]['bays'][0]
        return tuple(bay.get(key) for key in ('width', 'height', 'depth', 'door_state', 'back_panel_mode',
                                              'nfb_config', 'nfb_config_submitted'))
    if stock_inputs(snapshot) != stock_inputs(current):
        raise ValueError('ROOT_MARKING_SOURCE_STALE')


def selected_saved_upper_side_frame_marking_keys(
    snapshot, flags, *, selected_left_side_frame_marking_owner=None,
    selected_side_frame_marking_owner=None,
):
    """Only active, selected occupants. Detached ink never moves to a new frame."""
    from .manufacturing_export_selection import receiving_export_part_selected
    from .operator_root_marking_store import _saved_root_marking_owner_ids
    recorded = _saved_root_marking_owner_ids(snapshot, owner_prefix='inner-side-frame-owner:')
    if not recorded:
        return ()
    selected = []
    occupants = _saved_side_occupants(snapshot)
    if (selected_left_side_frame_marking_owner is not None
            and selected_side_frame_marking_owner is not None):
        raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
    explicit_owner = (
        selected_side_frame_marking_owner
        if selected_side_frame_marking_owner is not None
        else selected_left_side_frame_marking_owner
    )
    if isinstance(explicit_owner, SelectedSideFrameMarkingBatchWitness):
        if (selected_left_side_frame_marking_owner is not None
                or plan_selected_side_frame_marking_export(snapshot, flags) != explicit_owner):
            raise ValueError('SIDE_FRAME_MARKING_EXPORT_WITNESS_STALE')
        return (KEYS['right'],)
    if explicit_owner is not None:
        if not isinstance(explicit_owner, ReceivingUpperSideFrameOwnerReceipt):
            raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
        if (selected_left_side_frame_marking_owner is not None
                and explicit_owner.part_key != KEYS['left']):
            raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
        current = _open_selected_side_frame_receipt(
            snapshot, explicit_owner,
        )
        if (explicit_owner.part_key not in KEYS.values()
                or explicit_owner.owner_id not in recorded):
            raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
    for key in KEYS.values():
        if not receiving_export_part_selected(key, flags):
            continue
        active = tuple(owner for part, owner in occupants if part == key and owner in recorded)
        if not active:
            continue
        if explicit_owner is not None and key == explicit_owner.part_key:
            if active != (current.owner_id,):
                raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
            selected.append(key)
            continue
        if active != (resolve_saved_upper_side_frame_occupant(snapshot, key),):
            raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
        selected.append(key)
    return tuple(selected)


def require_saved_receiving_upper_side_frame_source(
    snapshot, geometry, part_key, *, expected_owner, set_index=0, bay_index=0,
):
    """Replay the verified saved stock and compare the full selected FinalScene."""
    from . import manufacturing_api as api
    canonical = api.resolve_saved_upper_side_frame_stock_for_bay(
        snapshot, part_key, expected_owner=expected_owner,
        set_index=set_index, bay_index=bay_index,
    )
    selected = api.open_selected_physical_marking_preview(geometry, part_key)
    actual = selected._render
    if (actual.scene != canonical.scene or not actual.material.equals(canonical.material)
            or actual.fold_guides != canonical.fold_guides
            or actual.unfolded_topology != canonical.unfolded_topology):
        raise ValueError('SIDE_FRAME_SAVED_SOURCE_MISMATCH')
    # This slice is restricted to the unpierced stock, not new hole authority.
    if canonical.material.geom_type != 'Polygon' or canonical.material.interiors:
        raise ValueError('SIDE_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED')
    api.require_verified_operator_baseline_sources(snapshot['model'])
    api._require_single_part_dxf_source(actual)
    return selected


@dataclass(frozen=True)
class SelectedSideFrameMarkingExportWitness:
    owner: object
    source_sha256: str
    features: tuple


@dataclass(frozen=True)
class SelectedSideFrameMarkingBatchWitness:
    rows: tuple[SelectedSideFrameMarkingExportWitness, ...]


def selected_side_frame_marking_export_rows(witness):
    if witness is None:
        return ()
    if isinstance(witness, SelectedSideFrameMarkingBatchWitness):
        return witness.rows
    if isinstance(witness, SelectedSideFrameMarkingExportWitness):
        return (witness,)
    raise ValueError('SIDE_FRAME_MARKING_EXPORT_WITNESS_REQUIRED')


# Retain the old public type name for existing left-side integrations.
SelectedLeftSideFrameMarkingExportWitness = SelectedSideFrameMarkingExportWitness


def _require_selected_side_frame_scope(snapshot, owner, *, require_selected=False):
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if (not isinstance(owner, ReceivingUpperSideFrameOwnerReceipt)
            or owner.part_key not in KEYS.values()
            or not isinstance(snapshot, Mapping)
            or not is_receiving_snapshot(snapshot)
            or snapshot.get('active_mode', 'set_bay') != 'set_bay'
            or 'receiving_quantity_box' in snapshot):
        raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
    layout = normalize_receiving_layout(snapshot.get('receiving_layout'))
    if len(layout['sets']) != 1:
        raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
    current = open_saved_upper_side_frame_owner_receipt_by_identity(snapshot, owner)
    if require_selected:
        selected = selected_receiving_side_frame_scope(snapshot)
        if selected is None or selected[2:] != (owner.set_id, owner.bay_id):
            raise ValueError('ROOT_MARKING_OWNER_STALE')
    return current


def _open_selected_side_frame_receipt(snapshot, owner, *, require_selected=False):
    from . import manufacturing_api as api
    from .operator_selected_marking_receipt import (
        SelectedPhysicalMarkingReceipt, _source_sha256,
        selected_normal_marking_inventory,
    )
    from .operator_persisted_marking_candidate import _verify_original
    current_owner = _require_selected_side_frame_scope(
        snapshot, owner, require_selected=require_selected,
    )
    set_index, bay_index = locate_saved_upper_side_frame_owner(snapshot, current_owner)
    canonical = api.resolve_saved_upper_side_frame_stock_for_bay(
        snapshot, current_owner.part_key, expected_owner=current_owner,
        set_index=set_index, bay_index=bay_index,
    )
    selected = api.open_selected_physical_marking_preview(
        selected_normal_marking_inventory(current_owner.part_key, canonical), current_owner.part_key,
    )
    if selected._render != canonical:
        raise ValueError('SIDE_FRAME_SAVED_SOURCE_MISMATCH')
    api.require_verified_operator_baseline_sources(snapshot['model'])
    api._require_single_part_dxf_source(selected._render)
    _verify_original(selected._render)
    return SelectedPhysicalMarkingReceipt(
        current_owner.part_key, current_owner.owner_id, selected, 'verified_normal',
        _source_sha256(snapshot, selected, include_original_ink=True),
        marking_only=True,
    )


def select_saved_selected_side_frame_marking_owner(snapshot, *, part_key=None):
    """Resolve the explicitly selected side-frame occupant by stable Set/Bay IDs."""
    if type(part_key) is not str or part_key not in KEYS.values():
        return None
    from .cabinet_types.receiving import is_receiving_snapshot
    if (not isinstance(snapshot, Mapping) or not is_receiving_snapshot(snapshot)
            or snapshot.get('active_mode', 'set_bay') != 'set_bay'
            or 'receiving_quantity_box' in snapshot):
        return None
    from .receiving_layout import normalize_receiving_layout
    layout = normalize_receiving_layout(snapshot.get('receiving_layout'))
    scope = selected_receiving_side_frame_scope(snapshot)
    if scope is None or len(layout['sets']) != 1:
        return None
    set_index, bay_index, _set_id, _bay_id = scope
    owner = open_receiving_upper_side_frame_owner_receipt(
        snapshot, part_key, set_index=set_index, bay_index=bay_index,
    )
    _open_selected_side_frame_receipt(snapshot, owner, require_selected=True)
    return owner


def select_saved_selected_left_side_frame_marking_owner(snapshot, *, part_key=None):
    """Compatibility selector restricted to the original left-frame route."""
    if part_key is not None and (type(part_key) is not str or part_key != KEYS['left']):
        return None
    owner = select_saved_selected_side_frame_marking_owner(snapshot, part_key=KEYS['left'])
    return owner if owner is not None and owner.part_key == KEYS['left'] else None


def require_current_selected_side_frame_marking_owner(
    snapshot, current_workspace, expected_owner, *, require_selected=False,
):
    from collections.abc import Mapping
    if (not isinstance(current_workspace, Mapping)
            or not isinstance(current_workspace.get('receiving_layout'), Mapping)):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    current = {
        **snapshot,
        'receiving_layout': current_workspace['receiving_layout'],
        'active_mode': current_workspace.get('active_mode', snapshot.get('active_mode')),
    }
    saved_receipt = _open_selected_side_frame_receipt(
        snapshot, expected_owner, require_selected=require_selected,
    )
    live_receipt = _open_selected_side_frame_receipt(
        current, expected_owner, require_selected=require_selected,
    )
    if saved_receipt.source_sha256 != live_receipt.source_sha256:
        raise ValueError('ROOT_MARKING_SOURCE_STALE')


def require_current_selected_left_side_frame_marking_owner(
    snapshot, current_workspace, expected_owner, *, require_selected=False,
):
    if getattr(expected_owner, 'part_key', None) != KEYS['left']:
        raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
    return require_current_selected_side_frame_marking_owner(
        snapshot, current_workspace, expected_owner, require_selected=require_selected,
    )


def _open_side_frame_marking_draft(snapshot, owner, *, require_selected):
    from .operator_root_marking_store import (
        WorkspaceOwnerMarkingDraft, _root_store,
    )
    receipt = _open_selected_side_frame_receipt(
        snapshot, owner, require_selected=require_selected,
    )
    record = _root_store(snapshot)['records'].get(owner.owner_id)
    if record is not None and record['source_sha256'] != receipt.source_sha256:
        raise ValueError('ROOT_MARKING_SOURCE_STALE')
    marks = () if record is None else tuple(receipt.validate(record['features']))
    return receipt, WorkspaceOwnerMarkingDraft(
        owner.part_key, owner.owner_id, receipt.source_sha256, marks, record,
    )


def open_selected_side_frame_marking_draft(snapshot, owner):
    return _open_side_frame_marking_draft(snapshot, owner, require_selected=True)


def _open_saved_side_frame_marking_draft(snapshot, owner):
    """Read an exact persisted owner after identity lookup, without selecting by index."""
    return _open_side_frame_marking_draft(snapshot, owner, require_selected=False)


def open_selected_left_side_frame_marking_draft(snapshot, owner):
    if getattr(owner, 'part_key', None) != KEYS['left']:
        raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
    return open_selected_side_frame_marking_draft(snapshot, owner)


def prepare_selected_side_frame_marking_commit(snapshot, opened, receipt, marks, owner):
    from .operator_root_marking_store import (
        WorkspaceOwnerMarkingDraft, WorkspaceOwnerMarkingUpdate,
        _root_store,
    )
    if not isinstance(opened, WorkspaceOwnerMarkingDraft):
        raise ValueError('ROOT_MARKING_DRAFT_REQUIRED')
    _require_selected_side_frame_scope(snapshot, owner, require_selected=True)
    if (opened.part_key != owner.part_key or opened.owner_id != owner.owner_id
            or receipt.part_key != owner.part_key or receipt.owner_id != owner.owner_id
            or receipt.output_capability != 'verified_normal' or not receipt.marking_only):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    fresh, current = open_selected_side_frame_marking_draft(snapshot, owner)
    if fresh.source_sha256 != opened.source_sha256 or receipt.source_sha256 != opened.source_sha256:
        raise ValueError('ROOT_MARKING_SOURCE_STALE')
    if current._saved_record != opened._saved_record:
        raise ValueError('ROOT_MARKING_DRAFT_STALE')
    accepted = tuple(fresh.validate(marks))
    previous = _root_store(snapshot)
    return WorkspaceOwnerMarkingUpdate(
        owner.part_key, owner.owner_id, fresh.source_sha256,
        previous, accepted, fresh.source_sha256,
    )


def prepare_selected_left_side_frame_marking_commit(snapshot, opened, receipt, marks, owner):
    if getattr(owner, 'part_key', None) != KEYS['left']:
        raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
    return prepare_selected_side_frame_marking_commit(snapshot, opened, receipt, marks, owner)


def apply_selected_side_frame_marking_commit(snapshot, update, receipt, owner):
    from .operator_root_marking_store import (
        WorkspaceOwnerMarkingUpdate, _root_store,
        normalize_workspace_root_marking_store,
    )
    if not isinstance(update, WorkspaceOwnerMarkingUpdate):
        raise ValueError('ROOT_MARKING_UPDATE_REQUIRED')
    _require_selected_side_frame_scope(snapshot, owner, require_selected=True)
    if (update.part_key != owner.part_key or update.owner_id != owner.owner_id
            or receipt.part_key != owner.part_key or receipt.owner_id != owner.owner_id
            or receipt.output_capability != 'verified_normal' or not receipt.marking_only):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    _fresh, draft = open_selected_side_frame_marking_draft(snapshot, owner)
    if (draft.source_sha256 != update.source_sha256
            or receipt.source_sha256 != update._target_source_sha256):
        raise ValueError('ROOT_MARKING_SOURCE_STALE')
    previous = _root_store(snapshot)
    if previous != update._previous:
        raise ValueError('ROOT_MARKING_WORKSPACE_STALE')
    accepted = tuple(receipt.validate(update._accepted_marks))
    if accepted:
        previous['records'][owner.owner_id] = {
            'source_sha256': update._target_source_sha256,
            'features': accepted,
        }
    else:
        previous['records'].pop(owner.owner_id, None)
    return normalize_workspace_root_marking_store(previous)


def apply_selected_left_side_frame_marking_commit(snapshot, update, receipt, owner):
    if getattr(owner, 'part_key', None) != KEYS['left']:
        raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
    return apply_selected_side_frame_marking_commit(snapshot, update, receipt, owner)


def plan_selected_side_frame_marking_export(snapshot, flags, *, group_mode=None):
    from .manufacturing_export_selection import (
        normalize_operator_selected_export_flags, receiving_export_part_selected,
    )
    from .operator_root_marking_store import _root_store
    from .receiving_layout import normalize_receiving_layout
    records = _root_store(snapshot)['records']
    side_records = {owner: record for owner, record in records.items()
                    if owner.startswith('inner-side-frame-owner:')}
    if not side_records:
        return None
    normalized_flags = normalize_operator_selected_export_flags(flags)
    from .receiving_box_body_piece_owner import (
        active_scoped_body_piece_occupants, _require_independent_owner,
    )
    from .box_body_structure_state import (
        normalize_box_body_structure_state, read_box_body_piece_marking_owner,
    )
    # A separately identified, unselected scoped body owner is not part
    # of the existing door-only output. Keep its ledger intact; unknown,
    # aliased, detached or selected owners still fail the original guard.
    unselected_body_owners = set()
    for part, owner in active_scoped_body_piece_occupants(snapshot):
        if owner in records and not receiving_export_part_selected(part, normalized_flags):
            structure = normalize_box_body_structure_state(snapshot.get(
                "box_body_structure", (snapshot.get("workspace") or {}).get("box_body_structure")))
            _require_independent_owner(snapshot, structure, owner,
                read_box_body_piece_marking_owner(structure, part))
            unselected_body_owners.add(owner)
    if (group_mode is not None or set(records) - set(side_records) - unselected_body_owners
            or not normalized_flags.get('door')
            or any(enabled for key, enabled in normalized_flags.items() if key != 'door')):
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED')
    layout = normalize_receiving_layout(snapshot.get('receiving_layout'))
    if len(layout['sets']) != 1:
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED')
    active_by_owner = {}
    for part_key, active_owner in _saved_side_occupants(snapshot):
        active_by_owner.setdefault(active_owner, []).append(part_key)
    resolved_rows = []
    for owner_id in side_records:
        parts = active_by_owner.get(owner_id, ())
        if len(parts) != 1:
            raise ValueError('RECEIVING_SIDE_FRAME_OWNER_STALE')
        resolved_rows.append((
            owner_id,
            find_saved_upper_side_frame_owner_receipt(snapshot, parts[0], owner_id),
        ))
    resolved = tuple(resolved_rows)
    left = tuple(row for row in resolved if row[1].part_key == KEYS['left'])
    right = tuple(row for row in resolved if row[1].part_key == KEYS['right'])
    two_right_bays = (
        len(layout['sets'][0]['bays']) == 2 and len(right) == 2 and not left
        and len({(owner.set_id, owner.bay_id) for _, owner in right}) == 2
    )
    if len(left) > 1 or (len(right) > 1 and not two_right_bays):
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED')
    single_bay = len(layout['sets'][0]['bays']) == 1
    selected_rows = tuple(
        row for row in resolved
        if receiving_export_part_selected(row[1].part_key, flags)
    )
    if single_bay:
        # Preserve the original single-Bay writer contract: the legacy left
        # witness can coexist with the normal owner-bound route for the right
        # side. Right-only single-Bay records also use that existing route.
        if not left:
            return None
        selected_rows = left
    elif not selected_rows:
        return None
    elif not two_right_bays and (len(selected_rows) != 1 or len(side_records) != 1):
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED')
    witnesses = []
    for owner_id, owner in sorted(selected_rows, key=lambda row: row[0]):
        record = side_records[owner_id]
        receipt = _open_selected_side_frame_receipt(snapshot, owner)
        if record['source_sha256'] != receipt.source_sha256:
            raise ValueError('ROOT_MARKING_SOURCE_STALE')
        features = tuple(receipt.validate(record['features']))
        if not features:
            raise ValueError('ROOT_MARKING_CONFIRMED_MARKS_REQUIRED')
        witnesses.append(SelectedSideFrameMarkingExportWitness(owner, receipt.source_sha256, features))
    if two_right_bays:
        if len(witnesses) != 2:
            raise ValueError('SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED')
        return SelectedSideFrameMarkingBatchWitness(tuple(witnesses))
    return witnesses[0]


def plan_selected_left_side_frame_marking_export(snapshot, flags, *, group_mode=None):
    witness = plan_selected_side_frame_marking_export(snapshot, flags, group_mode=group_mode)
    if isinstance(witness, SelectedSideFrameMarkingExportWitness) and witness.owner.part_key == KEYS['left']:
        return witness
    return None


def apply_selected_side_frame_marking_export(snapshot, render, witness, *, set_index, bay_index):
    from . import manufacturing_api as api
    from .operator_root_marking_store import _root_store
    from .operator_selected_marking_receipt import (
        _source_sha256, selected_normal_marking_inventory,
    )
    from .physical_sheet_features import with_physical_sheet_features
    if not isinstance(witness, SelectedSideFrameMarkingExportWitness):
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_WITNESS_REQUIRED')
    from .receiving_layout import normalize_receiving_layout
    layout = normalize_receiving_layout(snapshot.get('receiving_layout'))
    if (type(set_index) is not int or type(bay_index) is not int
            or not 0 <= set_index < len(layout['sets'])
            or not 0 <= bay_index < len(layout['sets'][set_index]['bays'])):
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_SCOPE_UNSUPPORTED')
    output_bay = layout['sets'][set_index]['bays'][bay_index]
    if (layout['sets'][set_index]['stable_id'], output_bay['stable_id']) != (
        witness.owner.set_id, witness.owner.bay_id,
    ):
        return render
    owner = _require_selected_side_frame_scope(snapshot, witness.owner)
    receipt = _open_selected_side_frame_receipt(snapshot, owner)
    geometry = selected_normal_marking_inventory(owner.part_key, render)
    selected = api.open_selected_physical_marking_preview(geometry, owner.part_key)
    actual = selected._render
    canonical = receipt.context.render_data
    if (actual.scene != canonical.scene
            or not actual.material.equals(canonical.material)
            or actual.fold_guides != canonical.fold_guides
            or actual.unfolded_topology != canonical.unfolded_topology):
        raise ValueError('SIDE_FRAME_SAVED_SOURCE_MISMATCH')
    record = _root_store(snapshot)['records'].get(owner.owner_id)
    if (record is None or record['source_sha256'] != witness.source_sha256
            or tuple(record['features']) != witness.features
            or _source_sha256(snapshot, selected, include_original_ink=True)
            != witness.source_sha256):
        raise ValueError('ROOT_MARKING_SOURCE_STALE')
    marked = with_physical_sheet_features(
        owner.part_key, render, witness.features,
        selected_side_frame_marking_witness=witness,
        verified_marking_receipt=receipt,
    )
    return marked


def apply_selected_left_side_frame_marking_export(snapshot, render, witness, *, set_index, bay_index):
    if not isinstance(witness, SelectedSideFrameMarkingExportWitness) or witness.owner.part_key != KEYS['left']:
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_WITNESS_REQUIRED')
    return apply_selected_side_frame_marking_export(
        snapshot, render, witness, set_index=set_index, bay_index=bay_index,
    )


def verify_selected_side_frame_marking_output(snapshot, render, witness):
    """Recheck the exact owner-bound source and ink before the scene writer."""
    from .operator_root_marking_store import _root_store
    from .physical_sheet_features import with_physical_sheet_features
    if not isinstance(witness, SelectedSideFrameMarkingExportWitness):
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_WITNESS_REQUIRED')
    owner = _require_selected_side_frame_scope(snapshot, witness.owner)
    receipt = _open_selected_side_frame_receipt(snapshot, owner)
    record = _root_store(snapshot)['records'].get(owner.owner_id)
    if (record is None or record['source_sha256'] != witness.source_sha256
            or tuple(record['features']) != witness.features
            or receipt.source_sha256 != witness.source_sha256):
        raise ValueError('ROOT_MARKING_SOURCE_STALE')
    expected = with_physical_sheet_features(
        owner.part_key, receipt.context.render_data, witness.features,
        selected_side_frame_marking_witness=witness,
        verified_marking_receipt=receipt,
    )
    if (render.scene != expected.scene
            or not render.material.equals(expected.material)
            or tuple((render.metadata or {}).get('manual_marking_v1_features', ()))
            != witness.features):
        raise ValueError('SIDE_FRAME_MARKING_OUTPUT_SOURCE_MISMATCH')
    return render


def verify_selected_left_side_frame_marking_output(snapshot, render, witness):
    if not isinstance(witness, SelectedSideFrameMarkingExportWitness) or witness.owner.part_key != KEYS['left']:
        raise ValueError('SIDE_FRAME_MARKING_EXPORT_WITNESS_REQUIRED')
    return verify_selected_side_frame_marking_output(snapshot, render, witness)
