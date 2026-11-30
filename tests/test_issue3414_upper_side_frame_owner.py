"""#3414: upper Receiving side frames are independent physical occupants."""
from copy import deepcopy
from collections import Counter

import ezdxf

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.contracts import ResolvedManufacturingGeometry, ResolvedManufacturingPart
from ae_engine.manufacturing_scene_access import owner_render_data
from ae_engine.receiving_upper_inner_side_frame_owner import KEYS, OCCUPANCY
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_saved_c_divider_source import actual_sources


def _saved(tmp_path, name, snapshot):
    path = write_project(tmp_path / (name + ".p6fold"), {
        "schema": PROJECT_SCHEMA, "snapshot": snapshot,
    })
    return read_project(path)["snapshot"]


def _bay(snapshot, index=0):
    return snapshot["receiving_layout"]["sets"][0]["bays"][index]


def _receipt(snapshot, side, *, bay_index=0, expected=None):
    return api.open_receiving_upper_side_frame_owner_receipt(
        snapshot, KEYS[side], set_index=0, bay_index=bay_index, expected=expected,
    )


def test_side_occupants_are_independent_across_save_remove_and_readd(tmp_path):
    snapshot = _saved(tmp_path, "first", api.fresh_receiving_mode(
        "set_bay", {"w": 800., "h": 1600., "d": 350.}, thickness=2.,
    ))
    left, right = _receipt(snapshot, "left"), _receipt(snapshot, "right")
    assert left.owner_id != right.owner_id
    assert api.resolve_saved_upper_side_frame_occupant(snapshot, KEYS["left"]) == left.owner_id
    assert _receipt(_saved(tmp_path, "save_as", snapshot), "left", expected=left) == left
    original = _bay(snapshot)
    top, panel = original["upper_inner_top_frame_occupancy"], original["upper_inner_panel_occupancy"]
    door = deepcopy(original["door_state"])
    without_left = deepcopy(door)
    without_left["inner_doors"][0]["included_frame_sides"].remove("left")
    removed = {**snapshot, "receiving_layout": api.update_receiving_bay(
        snapshot["receiving_layout"], set_index=0, bay_index=0, door_state=without_left,
    )}
    removed = _saved(tmp_path, "removed", removed)
    assert _bay(removed)[OCCUPANCY["left"]] is None
    assert _receipt(removed, "right", expected=right) == right
    assert _bay(removed)["upper_inner_top_frame_occupancy"] == top
    assert _bay(removed)["upper_inner_panel_occupancy"] == panel
    with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_STALE"):
        _receipt(removed, "left", expected=left)
    recreated = {**removed, "receiving_layout": api.update_receiving_bay(
        removed["receiving_layout"], set_index=0, bay_index=0, door_state=door,
    )}
    recreated = _saved(tmp_path, "recreated", recreated)
    next_left = _receipt(recreated, "left")
    assert next_left.owner_id != left.owner_id
    assert (next_left.set_id, next_left.bay_id, next_left.part_key) == (
        left.set_id, left.bay_id, left.part_key,
    )
    assert _receipt(recreated, "right", expected=right) == right
    assert _bay(recreated)["upper_inner_top_frame_occupancy"] == top
    assert _bay(recreated)["upper_inner_panel_occupancy"] == panel
    with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_STALE"):
        _receipt(recreated, "left", expected=left)


def test_side_legacy_multi_bay_and_corrupt_owner_fail_closed(tmp_path):
    source = api.fresh_receiving_mode("set_bay", {"w": 800., "h": 1600., "d": 350.}, thickness=2.)
    first = _receipt(source, "left")
    source["receiving_layout"] = api.resize_receiving_operator_topology_with_removed_ids(
        source["receiving_layout"], set_index=0, bay_count=2,
    )[0]
    source = _saved(tmp_path, "two_bays", source)
    second = _receipt(source, "left", bay_index=1)
    assert first.owner_id != second.owner_id
    assert api.resolve_saved_upper_side_frame_occupant(source, KEYS["left"]) is None
    duplicate = deepcopy(source)
    _bay(duplicate, 1)[OCCUPANCY["left"]] = deepcopy(_bay(duplicate)[OCCUPANCY["left"]])
    with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_DUPLICATE"):
        _receipt(duplicate, "left", bay_index=1)
    legacy = deepcopy(source)
    _bay(legacy).pop(OCCUPANCY["left"])
    legacy = _saved(tmp_path, "legacy", legacy)
    assert OCCUPANCY["left"] not in _bay(legacy)
    with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_REQUIRED"):
        _receipt(legacy, "left")
    forged = deepcopy(source)
    _bay(forged)[OCCUPANCY["left"]]["part_key"] = KEYS["right"]
    with pytest.raises(ValueError, match="RECEIVING_SIDE_FRAME_OWNER_INVALID"):
        _receipt(forged, "left")


def test_saved_side_stock_replays_canonical_material_not_caller_render(actual_sources):
    by_width = {}
    for snapshot, _, geometry in actual_sources:
        for side in ("left", "right"):
            key = KEYS[side]
            receipt = _receipt(snapshot, side)
            canonical = api.resolve_saved_upper_side_frame_stock(snapshot, key, expected_owner=receipt)
            actual = owner_render_data(geometry, key)
            assert canonical.scene == actual.scene
            assert canonical.material.equals(actual.material)
            assert canonical.fold_guides == actual.fold_guides
            assert canonical.unfolded_topology == actual.unfolded_topology
            by_width[(snapshot["w"], side)] = canonical
    # Width changes elsewhere in the Bay need not alter side stock. The
    # persisted occupant, not material equality, distinguishes those sheets.
    first, second = actual_sources
    assert _receipt(first[0], "left").owner_id != _receipt(second[0], "left").owner_id
    assert by_width[(800, "left")].material.equals(by_width[(900, "left")].material)


def test_side_identity_does_not_admit_marking_or_change_original_dxf(actual_sources, tmp_path):
    for snapshot, _, geometry in actual_sources:
        for side in ("left", "right"):
            key = KEYS[side]
            render = owner_render_data(geometry, key)
            selected = ResolvedManufacturingGeometry((ResolvedManufacturingPart(key, render),))
            output = api.save_selected_resolved_manufacturing_dxf(
                snapshot, selected, {"door": True}, tmp_path / f"{snapshot['w']}_{side}",
            )[key]
            doc = ezdxf.readfile(output)
            assert doc.header["$INSUNITS"] == 4
            assert not doc.audit().errors
            layers = Counter(e.dxf.layer for e in doc.modelspace())
            assert layers == Counter({"CUTTING": 1, "BEND": 2 if side == "left" else 3})
            print("original normal side DXF", snapshot["w"], side, layers)
            assert api.verify_saved_part_render_data_dxf(render, output).ok
