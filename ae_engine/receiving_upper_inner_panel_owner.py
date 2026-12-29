"""Persistent occupant of the existing upper Receiving inner-door panel.

The canonical panel key is a locator, not an occupant ID. This small contract
covers the single upper panel of the existing one-column/two-row Bay source,
independent of the optional lower panel; the lower panel gains no receipt.
It grants no marking or manufacturing capability. Legacy reads never mint.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from re import fullmatch
from uuid import uuid4

from .inner_door_panels import inner_door_panel_stable_id
from .operator_settings_transactions import normalize_operator_settings_boolean
from .door_layout_numeric_transitions import door_layout_cells

UPPER_PANEL_OCCUPANCY = 'upper_inner_panel_occupancy'
UPPER_PANEL_KEY = inner_door_panel_stable_id('upper')


def _locator(bay):
    door = bay.get('door_state')
    if not isinstance(door, Mapping):
        return None
    if not normalize_operator_settings_boolean(door.get('multi_door_enabled', False)):
        return None
    rows = door.get('inner_doors')
    # The upper sheet's physical slot does not disappear when the known
    # independent lower cell gains or loses its panel. Keep the original
    # one-column/two-row scope and reject ambiguous/unknown sibling locators.
    if not isinstance(rows, (tuple, list)) or not 1 <= len(rows) <= 2:
        return None
    if any(not isinstance(row, Mapping) for row in rows):
        return None
    locators = [(row.get('stable_id'), row.get('cell_key')) for row in rows]
    if (locators.count(('upper', '0:0')) != 1
            or any(item not in (('upper', '0:0'), ('lower', '0:1')) for item in locators)):
        return None
    columns = door.get('door_layout_columns') or ()
    if not columns:
        return None
    cells = door_layout_cells(columns, total_width=bay['width'], total_height=bay['height'])
    if tuple((c.column_index, c.row_index) for c in cells) != ((0, 0), (0, 1)):
        return None
    scope = door.get('door_layout_scope')
    if not isinstance(scope, str) or not scope.strip():
        return None
    return (UPPER_PANEL_KEY, scope.strip(), '0:0')


def _new_occupant(bay):
    locator = _locator(bay)
    return None if locator is None else {
        'part_key': locator[0], 'owner_id': f'inner-panel-owner:{uuid4().hex}',
    }


def initialize_upper_inner_panel_occupancy(bay):
    """Only actual new physical Bay creation or cloning may initialize."""
    bay[UPPER_PANEL_OCCUPANCY] = _new_occupant(bay)


def transition_upper_inner_panel_occupancy(before, after, *, allocate=True):
    """Retire on disappearance/remap, mint only in an accepted Bay edit."""
    if UPPER_PANEL_OCCUPANCY not in before:
        return
    if _locator(before) != _locator(after):
        after[UPPER_PANEL_OCCUPANCY] = _new_occupant(after) if allocate else None


def normalize_upper_inner_panel_occupancy(raw_bay, bay, seen):
    """Validate detached persisted owner; never create one on read."""
    if UPPER_PANEL_OCCUPANCY not in raw_bay:
        return
    value = raw_bay[UPPER_PANEL_OCCUPANCY]
    if value is None:
        bay[UPPER_PANEL_OCCUPANCY] = None
        return
    locator = _locator(bay)
    if (not isinstance(value, Mapping) or set(value) != {'owner_id', 'part_key'}
            or type(value['owner_id']) is not str
            or not fullmatch(r'inner-panel-owner:[a-f0-9]{12}4[a-f0-9]{3}[89ab][a-f0-9]{15}', value['owner_id'])
            or locator is None or value['part_key'] != locator[0]):
        raise ValueError('RECEIVING_UPPER_PANEL_OWNER_INVALID')
    if value['owner_id'] in seen:
        raise ValueError('RECEIVING_UPPER_PANEL_OWNER_DUPLICATE')
    seen.add(value['owner_id'])
    bay[UPPER_PANEL_OCCUPANCY] = dict(value)


@dataclass(frozen=True)
class ReceivingUpperInnerPanelOwnerReceipt:
    """Identity only. Does not approve geometry, MARKING or output."""
    set_id: str
    bay_id: str
    part_key: str
    owner_id: str


def open_receiving_upper_inner_panel_owner_receipt(snapshot, part_key, *, set_index, bay_index, expected=None):
    """Read the actual explicit Bay, never a runtime Quantity or role alias."""
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if (not isinstance(snapshot, Mapping) or not is_receiving_snapshot(snapshot)
            or snapshot.get('active_mode', 'set_bay') != 'set_bay'
            or 'receiving_quantity_box' in snapshot or part_key != UPPER_PANEL_KEY):
        raise ValueError('RECEIVING_UPPER_PANEL_OWNER_SCOPE_UNSUPPORTED')
    layout = normalize_receiving_layout(snapshot.get('receiving_layout'))
    if type(set_index) is not int or not 0 <= set_index < len(layout['sets']):
        raise ValueError('RECEIVING_UPPER_PANEL_OWNER_SCOPE_INVALID')
    group = layout['sets'][set_index]
    if type(bay_index) is not int or not 0 <= bay_index < len(group['bays']):
        raise ValueError('RECEIVING_UPPER_PANEL_OWNER_SCOPE_INVALID')
    bay = group['bays'][bay_index]
    occupant = bay.get(UPPER_PANEL_OCCUPANCY)
    if occupant is None:
        raise ValueError('RECEIVING_UPPER_PANEL_OWNER_STALE' if expected is not None
                         else 'RECEIVING_UPPER_PANEL_OWNER_REQUIRED')
    receipt = ReceivingUpperInnerPanelOwnerReceipt(group['stable_id'], bay['stable_id'],
                                                    part_key, occupant['owner_id'])
    if expected is not None and receipt != expected:
        raise ValueError('RECEIVING_UPPER_PANEL_OWNER_STALE')
    return receipt


def saved_upper_panel_marking_occupants(snapshot):
    """Read physical occupants even before selected output scope filtering."""
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if not isinstance(snapshot, Mapping) or not is_receiving_snapshot(snapshot) or not snapshot.get('receiving_layout'):
        return ()
    layout = normalize_receiving_layout(snapshot['receiving_layout'])
    return tuple(o['owner_id'] for group in layout['sets'] for bay in group['bays']
                 if (o := bay.get(UPPER_PANEL_OCCUPANCY)) is not None)


def resolve_saved_upper_panel_marking_owner(snapshot, part_key):
    """Single physical Bay only; identity is not source/stock permission."""
    if part_key != UPPER_PANEL_KEY or not isinstance(snapshot, Mapping):
        return None
    if snapshot.get('active_mode', 'set_bay') != 'set_bay' or 'receiving_quantity_box' in snapshot:
        return None
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if not is_receiving_snapshot(snapshot) or not snapshot.get('receiving_layout'):
        return None
    layout = normalize_receiving_layout(snapshot['receiving_layout'])
    if len(layout['sets']) != 1 or len(layout['sets'][0]['bays']) != 1:
        return None
    if layout['sets'][0]['bays'][0].get(UPPER_PANEL_OCCUPANCY) is None:
        return None
    return open_receiving_upper_inner_panel_owner_receipt(snapshot, part_key, set_index=0, bay_index=0).owner_id


def require_current_saved_upper_panel_occupant(snapshot, current_workspace, *, expected_owner):
    """Reject stale Designer after a real Main checkbox commit, before Tk idle."""
    current = {**snapshot, 'receiving_layout': current_workspace.get('receiving_layout'),
               'active_mode': current_workspace.get('active_mode', snapshot.get('active_mode'))}
    if (resolve_saved_upper_panel_marking_owner(snapshot, UPPER_PANEL_KEY) != expected_owner
            or resolve_saved_upper_panel_marking_owner(current, UPPER_PANEL_KEY) != expected_owner):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    # A committed hole edit can keep the occupant while changing its stock.
    # Main may already own that edit before the Designer's idle live-sync.
    from .receiving_layout import normalize_receiving_layout
    from .receiving_shared_settings import setting_value

    def stock_inputs(data):
        group = normalize_receiving_layout(data['receiving_layout'])['sets'][0]
        holes = tuple(setting_value(group, 0, 'inner_door_features').get(UPPER_PANEL_KEY, ()))
        bay = group['bays'][0]
        return holes, (setting_value(group, 0, 'inner_door_version_id'),
                       *(bay.get(key) for key in ('width', 'height', 'depth', 'door_state',
                                                   'nfb_config', 'nfb_config_submitted')))

    opened, live = stock_inputs(snapshot), stock_inputs(current)
    if (opened[0] or live[0]) and opened != live:
        raise ValueError('ROOT_MARKING_SOURCE_STALE')


def selected_saved_upper_panel_marking_keys(snapshot, flags):
    """Preserve detached marks, reject unsupported active scope only if selected."""
    from .manufacturing_export_selection import receiving_export_part_selected
    from .operator_root_marking_store import _saved_root_marking_owner_ids
    if not receiving_export_part_selected(UPPER_PANEL_KEY, flags):
        return ()
    recorded = _saved_root_marking_owner_ids(snapshot, owner_prefix='inner-panel-owner:')
    if not recorded:
        return ()
    active = tuple(owner for owner in saved_upper_panel_marking_occupants(snapshot)
                   if owner in recorded)
    if not active:
        return ()
    if active != (resolve_saved_upper_panel_marking_owner(snapshot, UPPER_PANEL_KEY),):
        raise ValueError('UPPER_PANEL_MARKING_SCOPE_UNSUPPORTED')
    return (UPPER_PANEL_KEY,)
