"""Marking admission for the already verified upper Receiving side-frame stock.

Identity, frame geometry and manufacture remain with the existing owners.
"""
from collections.abc import Mapping

from .receiving_upper_inner_side_frame_owner import (
    KEYS, OCCUPANCY, resolve_saved_upper_side_frame_occupant,
    open_receiving_upper_side_frame_owner_receipt, resolve_saved_upper_side_frame_stock,
)


def is_upper_side_frame_marking_key(part_key):
    return part_key in KEYS.values()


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
    return any(resolve_saved_upper_side_frame_occupant(snapshot, key) is not None for key in KEYS.values())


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


def selected_saved_upper_side_frame_marking_keys(snapshot, flags):
    """Only active, selected occupants. Detached ink never moves to a new frame."""
    from .manufacturing_export_selection import receiving_export_part_selected
    from .operator_root_marking_store import _saved_root_marking_owner_ids
    recorded = _saved_root_marking_owner_ids(snapshot, owner_prefix='inner-side-frame-owner:')
    if not recorded:
        return ()
    selected = []
    occupants = _saved_side_occupants(snapshot)
    for key in KEYS.values():
        if not receiving_export_part_selected(key, flags):
            continue
        active = tuple(owner for part, owner in occupants if part == key and owner in recorded)
        if not active:
            continue
        if active != (resolve_saved_upper_side_frame_occupant(snapshot, key),):
            raise ValueError('SIDE_FRAME_MARKING_SCOPE_UNSUPPORTED')
        selected.append(key)
    return tuple(selected)


def require_saved_receiving_upper_side_frame_source(snapshot, geometry, part_key, *, expected_owner):
    """Replay the verified saved stock and compare the full selected FinalScene."""
    from . import manufacturing_api as api
    canonical = resolve_saved_upper_side_frame_stock(snapshot, part_key, expected_owner=expected_owner)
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
