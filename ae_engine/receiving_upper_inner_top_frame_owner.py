"""Persistent identity of the single upper Receiving inner-door top frame.

The frame role locates a slot, not its occupant. This identity-only contract
never approves material, MARKING or manufacture. Legacy reads do not mint.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from re import fullmatch
from uuid import uuid4

from .door_layout_numeric_transitions import door_layout_cells
from .inner_door_frames import inner_door_frame_stable_id
from .operator_settings_transactions import normalize_operator_settings_boolean

TOP_FRAME_OCCUPANCY = "upper_inner_top_frame_occupancy"
TOP_FRAME_KEY = inner_door_frame_stable_id("upper", "top")


def _locator(bay):
    door = bay.get("door_state")
    if not isinstance(door, Mapping):
        return None
    if not normalize_operator_settings_boolean(door.get("multi_door_enabled", False)):
        return None
    rows = door.get("inner_doors")
    if (not isinstance(rows, (list, tuple)) or len(rows) != 1
            or not isinstance(rows[0], Mapping)
            or rows[0].get("stable_id") != "upper" or rows[0].get("cell_key") != "0:0"):
        return None
    # Frame presence is independent of the panel: removing only the top side
    # retires this occupant while leaving the panel and side frames alone.
    sides = rows[0].get("included_frame_sides", ("top", "left", "right"))
    if not isinstance(sides, (list, tuple)) or any(type(side) is not str for side in sides):
        return None
    sides = {side.strip().lower() for side in sides}
    if "top" not in sides or not sides <= {"top", "bottom", "left", "right"}:
        return None
    columns = door.get("door_layout_columns") or ()
    if not columns:
        return None
    cells = door_layout_cells(columns, total_width=bay["width"], total_height=bay["height"])
    if tuple((c.column_index, c.row_index) for c in cells) != ((0, 0), (0, 1)):
        return None
    scope = door.get("door_layout_scope")
    if not isinstance(scope, str) or not scope.strip():
        return None
    return (TOP_FRAME_KEY, scope.strip(), rows[0]["cell_key"])


def _new_occupant(bay):
    locator = _locator(bay)
    return None if locator is None else {
        "part_key": locator[0], "owner_id": f"inner-top-frame-owner:{uuid4().hex}",
    }


def initialize_upper_top_frame_occupancy(bay):
    """Called only by explicit new physical Bay creation or cloning."""
    bay[TOP_FRAME_OCCUPANCY] = _new_occupant(bay)


def transition_upper_top_frame_occupancy(before, after, *, allocate=True):
    """Retire on a real disappearance/remap, never mint on passive projection."""
    if TOP_FRAME_OCCUPANCY not in before:
        return
    if _locator(before) != _locator(after):
        after[TOP_FRAME_OCCUPANCY] = _new_occupant(after) if allocate else None


def normalize_upper_top_frame_occupancy(raw_bay, bay, seen):
    """Validate detached persistence; keep old unprovisioned projects intact."""
    if TOP_FRAME_OCCUPANCY not in raw_bay:
        return
    value = raw_bay[TOP_FRAME_OCCUPANCY]
    if value is None:
        bay[TOP_FRAME_OCCUPANCY] = None
        return
    locator = _locator(bay)
    if (not isinstance(value, Mapping) or set(value) != {"owner_id", "part_key"}
            or type(value["owner_id"]) is not str
            or not fullmatch(r"inner-top-frame-owner:[a-f0-9]{12}4[a-f0-9]{3}[89ab][a-f0-9]{15}", value["owner_id"])
            or locator is None or value["part_key"] != locator[0]):
        raise ValueError("RECEIVING_TOP_FRAME_OWNER_INVALID")
    if value["owner_id"] in seen:
        raise ValueError("RECEIVING_TOP_FRAME_OWNER_DUPLICATE")
    seen.add(value["owner_id"])
    bay[TOP_FRAME_OCCUPANCY] = dict(value)


@dataclass(frozen=True)
class ReceivingUpperTopFrameOwnerReceipt:
    """Identity only; the full request must independently prove actual stock."""
    set_id: str
    bay_id: str
    part_key: str
    owner_id: str


def open_receiving_upper_top_frame_owner_receipt(snapshot, part_key, *, set_index, bay_index, expected=None):
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if (not isinstance(snapshot, Mapping) or not is_receiving_snapshot(snapshot)
            or snapshot.get("active_mode", "set_bay") != "set_bay"
            or "receiving_quantity_box" in snapshot or part_key != TOP_FRAME_KEY):
        raise ValueError("RECEIVING_TOP_FRAME_OWNER_SCOPE_UNSUPPORTED")
    layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
    if type(set_index) is not int or not 0 <= set_index < len(layout["sets"]):
        raise ValueError("RECEIVING_TOP_FRAME_OWNER_SCOPE_INVALID")
    group = layout["sets"][set_index]
    if type(bay_index) is not int or not 0 <= bay_index < len(group["bays"]):
        raise ValueError("RECEIVING_TOP_FRAME_OWNER_SCOPE_INVALID")
    bay = group["bays"][bay_index]
    occupant = bay.get(TOP_FRAME_OCCUPANCY)
    if occupant is None:
        raise ValueError("RECEIVING_TOP_FRAME_OWNER_STALE" if expected is not None
                         else "RECEIVING_TOP_FRAME_OWNER_REQUIRED")
    receipt = ReceivingUpperTopFrameOwnerReceipt(group["stable_id"], bay["stable_id"],
                                                  part_key, occupant["owner_id"])
    if expected is not None and receipt != expected:
        raise ValueError("RECEIVING_TOP_FRAME_OWNER_STALE")
    return receipt


def saved_upper_top_frame_marking_occupants(snapshot):
    """Read physical occupants even before selected output scope filtering."""
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if not isinstance(snapshot, Mapping) or not is_receiving_snapshot(snapshot) or not snapshot.get('receiving_layout'):
        return ()
    layout = normalize_receiving_layout(snapshot['receiving_layout'])
    return tuple(o['owner_id'] for group in layout['sets'] for bay in group['bays']
                 if (o := bay.get(TOP_FRAME_OCCUPANCY)) is not None)


def resolve_saved_upper_top_frame_marking_owner(snapshot, part_key):
    """Single physical Bay only; identity is not source/stock permission."""
    if part_key != TOP_FRAME_KEY or not isinstance(snapshot, Mapping):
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
    if layout['sets'][0]['bays'][0].get(TOP_FRAME_OCCUPANCY) is None:
        return None
    return open_receiving_upper_top_frame_owner_receipt(snapshot, part_key, set_index=0, bay_index=0).owner_id


def require_current_saved_upper_top_frame_occupant(snapshot, current_workspace, *, expected_owner):
    """Reject stale Designer after a real Main checkbox commit, before Tk idle."""
    current = {**snapshot, 'receiving_layout': current_workspace.get('receiving_layout'),
               'active_mode': current_workspace.get('active_mode', snapshot.get('active_mode'))}
    if (resolve_saved_upper_top_frame_marking_owner(snapshot, TOP_FRAME_KEY) != expected_owner
            or resolve_saved_upper_top_frame_marking_owner(current, TOP_FRAME_KEY) != expected_owner):
        raise ValueError('ROOT_MARKING_OWNER_STALE')
    from .receiving_layout import normalize_receiving_layout
    def stock_inputs(data):
        bay = normalize_receiving_layout(data['receiving_layout'])['sets'][0]['bays'][0]
        return tuple(bay.get(key) for key in (
            'width', 'height', 'depth', 'door_state', 'back_panel_mode',
            'nfb_config', 'nfb_config_submitted',
        ))
    if stock_inputs(snapshot) != stock_inputs(current):
        raise ValueError('ROOT_MARKING_SOURCE_STALE')


def selected_saved_upper_top_frame_marking_keys(snapshot, flags):
    """Preserve detached marks, reject unsupported active scope only if selected."""
    from .manufacturing_export_selection import receiving_export_part_selected
    from .operator_root_marking_store import _saved_root_marking_owner_ids
    if not receiving_export_part_selected(TOP_FRAME_KEY, flags):
        return ()
    recorded = _saved_root_marking_owner_ids(snapshot, owner_prefix='inner-top-frame-owner:')
    if not recorded:
        return ()
    active = tuple(owner for owner in saved_upper_top_frame_marking_occupants(snapshot)
                   if owner in recorded)
    if not active:
        return ()
    if active != (resolve_saved_upper_top_frame_marking_owner(snapshot, TOP_FRAME_KEY),):
        raise ValueError('TOP_FRAME_MARKING_SCOPE_UNSUPPORTED')
    return (TOP_FRAME_KEY,)


def resolve_saved_upper_top_frame_stock(snapshot, part_key, *, expected_owner):
    """Replay the existing saved Bay Family top-frame stock.

    The factory D-frame holes are part of this stock, not editable Features.
    No custom attachment, NFB or additional feature authority is granted here.
    """
    if not isinstance(expected_owner, ReceivingUpperTopFrameOwnerReceipt):
        raise ValueError('RECEIVING_TOP_FRAME_OWNER_RECEIPT_REQUIRED')
    owner = open_receiving_upper_top_frame_owner_receipt(
        snapshot, part_key, set_index=0, bay_index=0, expected=expected_owner)
    if resolve_saved_upper_top_frame_marking_owner(snapshot, part_key) != owner.owner_id:
        raise ValueError('TOP_FRAME_MARKING_SCOPE_UNSUPPORTED')
    return resolve_saved_upper_top_frame_stock_for_owner(snapshot, part_key, expected_owner=owner)


def resolve_saved_upper_top_frame_stock_for_owner(snapshot, part_key, *, expected_owner):
    """Replay an explicitly identified saved Bay's stock, without editor/output admission.

    The persisted Set/Bay/occupant receipt, not a selected tab or index, identifies
    the source. All original stock and dependency guards below remain in force.
    The legacy single-Bay marking/export route still rejects multi-Bay scope.
    """
    from . import manufacturing_api as api
    from .receiving_layout import normalize_receiving_layout
    if (not isinstance(expected_owner, ReceivingUpperTopFrameOwnerReceipt)
            or expected_owner.part_key != part_key or not isinstance(snapshot, Mapping)):
        raise ValueError('RECEIVING_TOP_FRAME_OWNER_RECEIPT_REQUIRED')
    layout = normalize_receiving_layout(snapshot.get('receiving_layout'))
    addresses = [(si, bi)
                 for si, group in enumerate(layout['sets'])
                 if group['stable_id'] == expected_owner.set_id
                 for bi, bay in enumerate(group['bays'])
                 if bay['stable_id'] == expected_owner.bay_id]
    if len(addresses) != 1:
        raise ValueError('RECEIVING_TOP_FRAME_OWNER_STALE')
    set_index, bay_index = addresses[0]
    open_receiving_upper_top_frame_owner_receipt(
        snapshot, part_key, set_index=set_index, bay_index=bay_index, expected=expected_owner)
    workspace, settings = snapshot.get('workspace'), snapshot.get('settings')
    if not isinstance(workspace, Mapping) or not isinstance(settings, Mapping):
        raise ValueError('TOP_FRAME_SAVED_SOURCE_REQUIRED')
    source = api.project_receiving_bay_legacy_aliases(snapshot, set_index=set_index, bay_index=bay_index)
    if any(row.get('nfb_config') or row.get('nfb_config_submitted') for row in (snapshot, source)):
        raise ValueError('TOP_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED')
    for container in (snapshot, workspace, source, source.get('workspace', {})):
        for field in ('part_features', 'part_face_features'):
            rows = container.get(field, {})
            if not isinstance(rows, Mapping) or rows.get(part_key):
                raise ValueError('TOP_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED')
    joints = snapshot.get('assembly_joints') or ()
    if not joints and int(snapshot.get('assembly_joint_schema_version', 0) or 0) <= 1:
        joints = snapshot.get('joints') or ()
    if (any(not isinstance(row, Mapping) or row.get('source') != 'LEGACY_MIGRATED'
            or part_key in (row.get('subject_part'), row.get('target_part')) for row in joints)
            or snapshot.get('joint_relief_state')):
        raise ValueError('TOP_FRAME_SAVED_DEPENDENCY_SCOPE_UNSUPPORTED')
    if 't' not in snapshot or 't' not in settings or snapshot['t'] != settings['t']:
        raise ValueError('TOP_FRAME_SAVED_SOURCE_REQUIRED:t')
    whd = {k: source[k] for k in ('w', 'h', 'd')}
    settings = api.project_receiving_manufacturing_request_settings(source, settings, whd)
    source = api.project_operator_manufacturing_request_snapshot(source, settings, whd)
    values = {**source, **api.project_manufacturing_scene_settings_overlay(source, settings), **whd}
    values.update(api.project_manufacturing_scene_joint_source(source))
    frame = api.resolve_fold_designer_frame_part(part_key, values, default_thickness=values['t'])
    canonical = api.build_inner_door_frame_render_data(frame)
    api.require_verified_operator_baseline_sources(source['model'])
    api._require_single_part_dxf_source(canonical)
    return canonical


def require_saved_receiving_upper_top_frame_source(snapshot, geometry, part_key, *, expected_owner):
    """Compare the selected full FinalScene with the existing saved stock authority."""
    from . import manufacturing_api as api
    canonical = resolve_saved_upper_top_frame_stock(snapshot, part_key, expected_owner=expected_owner)
    selected = api.open_selected_physical_marking_preview(geometry, part_key)
    actual = selected._render
    if (actual.scene != canonical.scene or not actual.material.equals(canonical.material)
            or actual.fold_guides != canonical.fold_guides
            or actual.unfolded_topology != canonical.unfolded_topology):
        raise ValueError('TOP_FRAME_SAVED_SOURCE_MISMATCH')
    api._require_single_part_dxf_source(actual)
    return expected_owner, selected
