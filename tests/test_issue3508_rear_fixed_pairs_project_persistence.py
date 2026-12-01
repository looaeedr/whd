"""Save/Open re-resolves the operator-confirmed rear fixed-pair source."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_controller import Phase6ProjectController
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


IDENTITY = ("box_body", "rear")
FIXTURE = Path(__file__).parent / "fixtures" / "issue3508_wire_pull_rear_4mm.p6fold"
FIXTURE_SHA256 = "12f45369f8b7956d2cbe950bd3bcd6477b496a163705b7e4b2810330c1c51e08"


def _controller():
    return Phase6ProjectController(
        read_project=read_project,
        write_project=write_project,
        schema=PROJECT_SCHEMA,
        route_wire_pull=True,
        clock=lambda: "2026-11-30T16:00:00+08:00",
    )


def _group_ids(check):
    return tuple(dict.fromkeys(member.group_id for member in check.members))


def _assert_rear_pair_axis(check):
    assert check.joint_id == "rear_flat_cover:rear"
    assert len(check.members) == 8
    assert len(_group_ids(check)) == 4
    for group in _group_ids(check):
        pair = [member for member in check.members if member.group_id == group]
        assert [(member.part_key, member.face_id) for member in pair] == [
            ("box_body", "rear"), ("rear_flat_cover", "outer"),
        ]
        assert pair[0].world[:2] == pytest.approx(pair[1].world[:2], abs=1e-7)
    cover_rotations = tuple(
        member.feature.rotation_deg for member in check.members
        if member.part_key == "rear_flat_cover"
    )
    assert cover_rotations == (0, 90, 0, 90)


def test_real_4mm_rear_cover_pair_confirmation_save_open_and_cancel(tmp_path):
    original_bytes = FIXTURE.read_bytes()
    assert sha256(original_bytes).hexdigest() == FIXTURE_SHA256
    controller = _controller()
    original, proposal, _ = controller.load_wire_pull_preview(FIXTURE)
    assert original["wire_pull_standard"]["version"] == 2
    raw = original["wire_pull_standard"]
    assert raw["rear_flat_cover"]["thickness_mm"] == 4.0
    assert len(raw["identity"]["holes"]) == 16
    assert proposal.spec.rear_flat_cover_thickness_mm == 4.0

    check = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(original, IDENTITY)
    _assert_rear_pair_axis(check)
    assert check.pitch_mm == 500.0
    groups = _group_ids(check)
    assert groups == (
        "fixed:rear_flat_cover:bl", "fixed:rear_flat_cover:br",
        "fixed:rear_flat_cover:tr", "fixed:rear_flat_cover:tl",
    )
    assert check.existing_member_ids == tuple(tuple(row) for row in raw["identity"]["holes"])

    # Cancelled drafts and rejected confirmations never change committed source.
    controller.begin_designer(controller.committed_snapshot)
    controller.cancel_designer()
    assert controller.committed_snapshot() == original
    assert FIXTURE.read_bytes() == original_bytes

    controller.begin_designer(controller.committed_snapshot)
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_FIXED_FACE_REQUIRED"):
        controller.confirm_wire_pull_rear_fixed_holes(
            identity=("lid", "outer"), selected_group_ids=groups,
        )
    assert controller.has_draft and controller.committed_snapshot() == original
    controller.cancel_designer()

    controller.begin_designer(controller.committed_snapshot)
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_FIXED_HOLES_GROUP_SELECTION_CHANGED"):
        controller.confirm_wire_pull_rear_fixed_holes(
            identity=IDENTITY, selected_group_ids=groups[:-1],
        )
    assert controller.has_draft and controller.committed_snapshot() == original
    controller.cancel_designer()

    controller.begin_designer(controller.committed_snapshot)
    confirmed = controller.confirm_wire_pull_rear_fixed_holes(
        identity=IDENTITY, selected_group_ids=groups,
    )
    confirmed_raw = confirmed["wire_pull_standard"]
    assert not controller.has_draft
    assert confirmed_raw["version"] == 3
    assert confirmed_raw["rear_fixed_holes"] == {
        "joint_id": "rear_flat_cover:rear", "group_ids": list(groups),
    }
    assert confirmed_raw["rear_flat_cover"] == raw["rear_flat_cover"]
    assert confirmed_raw["identity"]["holes"][:16] == raw["identity"]["holes"]
    assert len(confirmed_raw["identity"]["holes"]) == 24
    assert confirmed_raw["manual"] == raw["manual"]
    controller.begin_designer(controller.committed_snapshot)
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_FIXED_FACE_REQUIRED"):
        controller.confirm_wire_pull_rear_fixed_holes(
            identity=("lid", "outer"), selected_group_ids=groups,
        )
    assert controller.has_draft and controller.committed_snapshot() == confirmed
    controller.cancel_designer()
    detached = api.resolve_wire_pull_rear_flat_cover_check(confirmed)
    assert "WIRE_PULL_REAR_FIXED_HOLES_CHECK_ONLY" in detached.diagnostics.warnings

    saved = tmp_path / "rear-fixed-pairs.p6fold"
    controller.save(saved, controller.committed_snapshot)
    saved_bytes = saved.read_bytes()
    saved_payload = read_project(saved)
    assert saved_payload["snapshot"] == confirmed
    assert saved_payload["final_geometry"] == {}
    assert FIXTURE.read_bytes() == original_bytes

    reopened = _controller()
    committed, proposal, renders = reopened.load_wire_pull_preview(saved)
    assert committed == confirmed
    replayed = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(committed, IDENTITY)
    _assert_rear_pair_axis(replayed)
    assert replayed.members == check.members
    assert replayed.geometry == check.geometry
    assert proposal.spec.rear_flat_cover_thickness_mm == 4.0
    assert len(committed["wire_pull_standard"]["identity"]["holes"]) == 24
    assert committed["wire_pull_standard"]["identity"]["holes"][:16] == raw["identity"]["holes"]

    result = reopened.resolve_committed_source_geometry()
    assert {part.part_key for part in result.geometry.parts} == {
        "box_body", "head", "tail", "lid", "rear_flat_cover",
    }
    assert dict(renders) == {part.part_key: part.render_data for part in result.geometry.parts}
    assert "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED" in result.diagnostics.warnings
    assert "WIRE_PULL_REAR_FIXED_HOLES_CHECK_ONLY" in result.diagnostics.warnings
    assert api.inspect_wire_pull_saved_export(FIXTURE).manufacturing_blocker == (
        "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"
    )
    export_source = api.inspect_wire_pull_saved_export(saved, expected_snapshot=committed)
    assert export_source.manufacturing_blocker is None
    assert export_source.part_keys == tuple(part.part_key for part in result.geometry.parts)
    assert saved.read_bytes() == saved_bytes
    assert FIXTURE.read_bytes() == original_bytes


def test_rear_fixed_pair_conflict_rejects_without_replacing_source(tmp_path):
    original_bytes = FIXTURE.read_bytes()
    controller = _controller()
    original, _, _ = controller.load_wire_pull_preview(FIXTURE)
    candidate = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(original, IDENTITY)
    groups = _group_ids(candidate)
    body_member = next(member for member in candidate.members if member.part_key == "box_body")

    conflict_snapshot = deepcopy(original)
    body_row = next(row for row in conflict_snapshot["wire_pull_standard"]["manual"]
                    if row[0] == "box_body")
    body_row[1].append(body_member.feature)
    conflict_path = write_project(
        tmp_path / "rear-pair-conflict.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": conflict_snapshot},
    )
    before = conflict_path.read_bytes()
    conflict_source, _, _ = controller.load_wire_pull_preview(conflict_path)
    committed_before = controller.committed_snapshot()
    controller.begin_designer(controller.committed_snapshot)
    with pytest.raises(ValueError, match="EXISTING_CUTTING_OR_MATERIAL"):
        controller.confirm_wire_pull_rear_fixed_holes(
            identity=IDENTITY, selected_group_ids=groups,
        )
    assert controller.has_draft
    assert controller.committed_snapshot() == committed_before == conflict_source
    assert conflict_path.read_bytes() == before
    assert FIXTURE.read_bytes() == original_bytes
    controller.cancel_designer()
