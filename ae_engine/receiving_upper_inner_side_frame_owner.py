"""Durable occupants of the existing upper Receiving left/right frames.

The derived frame key is a locator, never a physical occupant.  This module
does not enable marking, copying, or any new manufacturing route.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from re import fullmatch
from uuid import uuid4

from .door_layout_numeric_transitions import door_layout_cells
from .inner_door_frames import inner_door_frame_stable_id
from .operator_settings_transactions import normalize_operator_settings_boolean


SIDES = ("left", "right")
OCCUPANCY = {side: f"upper_inner_{side}_frame_occupancy" for side in SIDES}
KEYS = {side: inner_door_frame_stable_id("upper", side) for side in SIDES}


def _side_for_key(part_key):
    return next((side for side in SIDES if KEYS[side] == part_key), None)


def _locator(bay, side):
    door = bay.get("door_state")
    if not isinstance(door, Mapping):
        return None
    if not normalize_operator_settings_boolean(door.get("multi_door_enabled", False)):
        return None
    rows = door.get("inner_doors")
    if (not isinstance(rows, (tuple, list)) or len(rows) != 1
            or not isinstance(rows[0], Mapping)
            or rows[0].get("stable_id") != "upper" or rows[0].get("cell_key") != "0:0"):
        return None
    included = rows[0].get("included_frame_sides", ("top", "left", "right"))
    if (not isinstance(included, (tuple, list))
            or any(type(item) is not str for item in included)):
        return None
    included = {item.strip().lower() for item in included}
    if side not in included or not included <= {"top", "bottom", "left", "right"}:
        return None
    columns = door.get("door_layout_columns") or ()
    if not columns:
        return None
    cells = door_layout_cells(columns, total_width=bay["width"], total_height=bay["height"])
    if tuple((cell.column_index, cell.row_index) for cell in cells) != ((0, 0), (0, 1)):
        return None
    scope = door.get("door_layout_scope")
    if not isinstance(scope, str) or not scope.strip():
        return None
    return (KEYS[side], scope.strip(), rows[0]["cell_key"])


def _new_occupant(bay, side):
    locator = _locator(bay, side)
    return None if locator is None else {
        "part_key": locator[0],
        "owner_id": f"inner-side-frame-owner:{uuid4().hex}",
    }


def initialize_upper_side_frame_occupancies(bay, *, sides=SIDES):
    """Allocate only on actual new physical Bay creation or cloning."""
    for side in sides:
        bay[OCCUPANCY[side]] = _new_occupant(bay, side)


def transition_upper_side_frame_occupancies(before, after, *, allocate=True):
    """A committed disappearance/reappearance retires just that side."""
    for side in SIDES:
        field = OCCUPANCY[side]
        if field in before and _locator(before, side) != _locator(after, side):
            after[field] = _new_occupant(after, side) if allocate else None


def normalize_upper_side_frame_occupancies(raw_bay, bay, seen):
    """Validate saved occupants; legacy missing fields are never backfilled."""
    for side in SIDES:
        field = OCCUPANCY[side]
        if field not in raw_bay:
            continue
        value = raw_bay[field]
        if value is None:
            bay[field] = None
            continue
        locator = _locator(bay, side)
        if (not isinstance(value, Mapping) or set(value) != {"owner_id", "part_key"}
                or type(value["owner_id"]) is not str
                or not fullmatch(r"inner-side-frame-owner:[a-f0-9]{12}4[a-f0-9]{3}[89ab][a-f0-9]{15}", value["owner_id"])
                or locator is None or value["part_key"] != locator[0]):
            raise ValueError("RECEIVING_SIDE_FRAME_OWNER_INVALID")
        if value["owner_id"] in seen:
            raise ValueError("RECEIVING_SIDE_FRAME_OWNER_DUPLICATE")
        seen.add(value["owner_id"])
        bay[field] = dict(value)


@dataclass(frozen=True)
class ReceivingUpperSideFrameOwnerReceipt:
    set_id: str
    bay_id: str
    part_key: str
    owner_id: str


def open_receiving_upper_side_frame_owner_receipt(snapshot, part_key, *, set_index, bay_index, expected=None):
    """Read one explicit Bay occupant, without granting any edit/export right."""
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout

    side = _side_for_key(part_key)
    if (not isinstance(snapshot, Mapping) or not is_receiving_snapshot(snapshot)
            or snapshot.get("active_mode", "set_bay") != "set_bay"
            or "receiving_quantity_box" in snapshot or side is None):
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_SCOPE_UNSUPPORTED")
    layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
    if type(set_index) is not int or not 0 <= set_index < len(layout["sets"]):
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_SCOPE_INVALID")
    group = layout["sets"][set_index]
    if type(bay_index) is not int or not 0 <= bay_index < len(group["bays"]):
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_SCOPE_INVALID")
    bay = group["bays"][bay_index]
    occupant = bay.get(OCCUPANCY[side])
    if occupant is None:
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_STALE" if expected is not None
                         else "RECEIVING_SIDE_FRAME_OWNER_REQUIRED")
    result = ReceivingUpperSideFrameOwnerReceipt(
        group["stable_id"], bay["stable_id"], part_key, occupant["owner_id"],
    )
    if expected is not None and result != expected:
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_STALE")
    return result


def selected_receiving_side_frame_scope(snapshot):
    """Resolve the actual Main Set/Bay selection by stable IDs.

    The transient indices are checked against the selected IDs so a stale
    selection cannot silently move to the occupant now at the old index.
    The IDs are the identity; indices are only the current layout address.
    """
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import RECEIVING_RUNTIME_SELECTION_KEY, normalize_receiving_layout

    if (not isinstance(snapshot, Mapping) or not is_receiving_snapshot(snapshot)
            or snapshot.get("active_mode", "set_bay") != "set_bay"
            or "receiving_quantity_box" in snapshot):
        raise ValueError("RECEIVING_SIDE_FRAME_SELECTION_SCOPE_UNSUPPORTED")
    selection = snapshot.get(RECEIVING_RUNTIME_SELECTION_KEY)
    if not isinstance(selection, Mapping) or set(selection) != {
        "set_index", "bay_index", "set_id", "bay_id",
    }:
        return None
    set_index, bay_index = selection["set_index"], selection["bay_index"]
    set_id, bay_id = selection["set_id"], selection["bay_id"]
    if (type(set_index) is not int or type(bay_index) is not int
            or type(set_id) is not str or not set_id
            or type(bay_id) is not str or not bay_id):
        raise ValueError("RECEIVING_SIDE_FRAME_SELECTION_STALE")
    layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
    if not 0 <= set_index < len(layout["sets"]):
        raise ValueError("RECEIVING_SIDE_FRAME_SELECTION_STALE")
    group = layout["sets"][set_index]
    if (group["stable_id"] != set_id or not 0 <= bay_index < len(group["bays"])
            or group["bays"][bay_index]["stable_id"] != bay_id):
        raise ValueError("RECEIVING_SIDE_FRAME_SELECTION_STALE")
    if (sum(1 for row in layout["sets"] if row["stable_id"] == set_id) != 1
            or sum(1 for row in group["bays"] if row["stable_id"] == bay_id) != 1):
        raise ValueError("RECEIVING_SIDE_FRAME_SELECTION_STALE")
    return set_index, bay_index, set_id, bay_id


def locate_saved_upper_side_frame_owner(snapshot, expected):
    """Return the current address of one persisted owner by stable IDs."""
    from .receiving_layout import normalize_receiving_layout

    if not isinstance(expected, ReceivingUpperSideFrameOwnerReceipt):
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_RECEIPT_REQUIRED")
    layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
    matches = [
        (set_index, bay_index)
        for set_index, group in enumerate(layout["sets"])
        if group["stable_id"] == expected.set_id
        for bay_index, bay in enumerate(group["bays"])
        if bay["stable_id"] == expected.bay_id
    ]
    if len(matches) != 1:
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_STALE")
    return matches[0]


def open_saved_upper_side_frame_owner_receipt_by_identity(snapshot, expected):
    """Re-find one persisted physical occupant without relying on its old index."""
    set_index, bay_index = locate_saved_upper_side_frame_owner(snapshot, expected)
    return open_receiving_upper_side_frame_owner_receipt(
        snapshot, expected.part_key, set_index=set_index,
        bay_index=bay_index, expected=expected,
    )


def find_saved_upper_side_frame_owner_receipt(snapshot, part_key, owner_id):
    """Find one current owner ID; duplicate, missing, or moved identity fails closed."""
    from .receiving_layout import normalize_receiving_layout

    layout = normalize_receiving_layout(snapshot.get("receiving_layout"))
    matches = []
    for set_index, group in enumerate(layout["sets"]):
        for bay_index, bay in enumerate(group["bays"]):
            side = _side_for_key(part_key)
            occupant = bay.get(OCCUPANCY[side]) if side is not None else None
            if occupant is not None and occupant.get("owner_id") == owner_id:
                matches.append((set_index, bay_index))
    if len(matches) != 1:
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_STALE")
    return open_receiving_upper_side_frame_owner_receipt(
        snapshot, part_key, set_index=matches[0][0], bay_index=matches[0][1],
    )


def resolve_saved_upper_side_frame_occupant(snapshot, part_key):
    """Return the one-Bay owner or None; never infer from the topology key."""
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout

    side = _side_for_key(part_key)
    if (side is None or not isinstance(snapshot, Mapping)
            or snapshot.get("active_mode", "set_bay") != "set_bay"
            or "receiving_quantity_box" in snapshot or not is_receiving_snapshot(snapshot)
            or not snapshot.get("receiving_layout")):
        return None
    layout = normalize_receiving_layout(snapshot["receiving_layout"])
    if len(layout["sets"]) != 1 or len(layout["sets"][0]["bays"]) != 1:
        return None
    if layout["sets"][0]["bays"][0].get(OCCUPANCY[side]) is None:
        return None
    return open_receiving_upper_side_frame_owner_receipt(
        snapshot, part_key, set_index=0, bay_index=0,
    ).owner_id


def resolve_saved_upper_side_frame_stock(snapshot, part_key, *, expected_owner):
    """Rebuild canonical saved Family stock; no marking/copy/output admission."""
    if not isinstance(expected_owner, ReceivingUpperSideFrameOwnerReceipt):
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_RECEIPT_REQUIRED")
    if resolve_saved_upper_side_frame_occupant(snapshot, part_key) != expected_owner.owner_id:
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_SCOPE_UNSUPPORTED")
    return resolve_saved_upper_side_frame_stock_for_bay(
        snapshot, part_key, expected_owner=expected_owner,
        set_index=0, bay_index=0,
    )


def resolve_saved_upper_side_frame_stock_for_bay(
    snapshot, part_key, *, expected_owner, set_index, bay_index,
):
    """Rebuild one explicit Bay's canonical frame stock; grant no editor/export right."""
    from . import manufacturing_api as api

    if not isinstance(expected_owner, ReceivingUpperSideFrameOwnerReceipt):
        raise ValueError("RECEIVING_SIDE_FRAME_OWNER_RECEIPT_REQUIRED")
    open_receiving_upper_side_frame_owner_receipt(
        snapshot, part_key, set_index=set_index, bay_index=bay_index,
        expected=expected_owner,
    )
    settings, workspace = snapshot.get("settings"), snapshot.get("workspace")
    if (not isinstance(settings, Mapping) or not isinstance(workspace, Mapping)
            or "t" not in snapshot or "t" not in settings
            or snapshot["t"] != settings["t"]):
        raise ValueError("RECEIVING_SIDE_FRAME_SAVED_SOURCE_REQUIRED")
    source = api.project_receiving_bay_legacy_aliases(
        snapshot, set_index=set_index, bay_index=bay_index,
    )
    if any(row.get("nfb_config") or row.get("nfb_config_submitted") for row in (snapshot, source)):
        raise ValueError("RECEIVING_SIDE_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED")
    for container in (snapshot, workspace, source, source.get("workspace", {})):
        for field in ("part_features", "part_face_features"):
            features = container.get(field, {})
            if not isinstance(features, Mapping) or features.get(part_key):
                raise ValueError("RECEIVING_SIDE_FRAME_SAVED_FEATURE_SCOPE_UNSUPPORTED")
    joints = snapshot.get("assembly_joints") or ()
    if not joints and int(snapshot.get("assembly_joint_schema_version", 0) or 0) <= 1:
        joints = snapshot.get("joints") or ()
    if (any(not isinstance(row, Mapping) or row.get("source") != "LEGACY_MIGRATED"
            or part_key in (row.get("subject_part"), row.get("target_part")) for row in joints)
            or snapshot.get("joint_relief_state")):
        raise ValueError("RECEIVING_SIDE_FRAME_SAVED_DEPENDENCY_SCOPE_UNSUPPORTED")
    dimensions = {axis: source[axis] for axis in ("w", "h", "d")}
    settings = api.project_receiving_manufacturing_request_settings(source, settings, dimensions)
    source = api.project_operator_manufacturing_request_snapshot(source, settings, dimensions)
    values = {**source, **api.project_manufacturing_scene_settings_overlay(source, settings), **dimensions}
    values.update(api.project_manufacturing_scene_joint_source(source))
    frame = api.resolve_fold_designer_frame_part(part_key, values, default_thickness=values["t"])
    return api.build_inner_door_frame_render_data(frame)
