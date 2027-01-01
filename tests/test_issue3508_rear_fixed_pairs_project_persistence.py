"""Save/Open re-resolves the operator-confirmed rear fixed-pair source."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from ae_engine import ManufacturingResolveRequest, manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from ae_engine.cabinet_types.wire_pull_holes import LEFT_OPENING, REAR_OPENING, _uv, _world
from ae_engine.sheetmetal_drawing import PolylinePrimitive
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_controller import Phase6ProjectController
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_rear_fixed_pairs_main_gui import V3_FIXTURE
from tests.test_issue3508_right_side_opening_main import (
    REAR_BOUNDS,
    _left_face,
    _left_operator_bounds,
    _source,
)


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


def _opening_world_corners(face, bounds):
    u0, v0, u1, v1 = bounds
    return tuple(_world(face, u, v) for u, v in (
        (u0, v0), (u1, v0), (u1, v1), (u0, v1),
    ))


def _reprojected_bounds(face, world_corners):
    points = tuple(_uv(face, point) for point in world_corners)
    return (
        min(point[0] for point in points), min(point[1] for point in points),
        max(point[0] for point in points), max(point[1] for point in points),
    ), points


def _dxf_fingerprints(folder):
    return {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in Path(folder).glob("*.dxf")
    }


def _without_manual_sources(manual, source_types):
    return {
        key: tuple(feature for feature in features if feature.source_type not in source_types)
        for key, features in manual
    }


def test_left_opening_survives_rear_cover_save_open_and_stays_blocked_from_dxf(tmp_path):
    """Re-resolve the same confirmed left source through the existing v3 owner."""
    original_cover_bytes = FIXTURE.read_bytes()
    fixture_bytes = V3_FIXTURE.read_bytes()
    original_cover = read_project(FIXTURE)["snapshot"]
    fixture_snapshot = read_project(V3_FIXTURE)["snapshot"]
    original_proposal, original_openings = api.project_wire_pull_opening_controls(original_cover)
    rear_bounds = original_openings[0]
    assert rear_bounds is not None and original_cover["wire_pull_standard"]["version"] == 2
    assert fixture_snapshot["wire_pull_standard"]["version"] == 3
    baseline = api.inspect_wire_pull_saved_export(V3_FIXTURE)
    assert baseline.manufacturing_blocker is None

    # These are the five real outputs of the already-confirmed single-cover
    # source. Keep their bytes and mtimes as witnesses for the combined gate.
    old_dxfs = tmp_path / "existing-five-formal-dxfs"
    old_dxfs.mkdir()
    outputs = api.save_wire_pull_saved_project_dxf(
        V3_FIXTURE, old_dxfs,
        expected_source_sha256=baseline.source_sha256,
    )
    assert len(outputs) == 5
    old_fingerprints = _dxf_fingerprints(old_dxfs)
    assert set(old_fingerprints) == {Path(path).name for path in outputs.values()}
    print("BASELINE_FIVE_FORMAL_DXF_SHA_MTIME", old_fingerprints)

    # Start from the real saved 4 mm source. The existing project owner removes
    # its paired cover/opening together; then restore the same measured opening
    # and add the already-existing left-face source before reinstalling it.
    uncovered = api.edit_wire_pull_rear_flat_cover_source(original_cover, enabled=False)
    proposal, _ = api.restore_wire_pull_project_snapshot(uncovered)
    spec = proposal.spec
    proposal = api.set_wire_pull_rear_opening(proposal, flat_bounds=rear_bounds)
    assert _without_manual_sources(proposal.manual, {LEFT_OPENING}) == (
        _without_manual_sources(original_proposal.manual, {LEFT_OPENING})
    )
    left_base = api.build_wire_pull_project_snapshot(spec, proposal)
    base_geometry = api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=left_base),
    ).geometry
    old_face = _left_face(base_geometry)
    left_bounds = _left_operator_bounds(old_face)
    old_world_corners = _opening_world_corners(old_face, left_bounds)
    proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=left_bounds)
    source_manual = tuple(dict(proposal.manual)["box_body"])
    source_snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    left_source_path = write_project(tmp_path / "left-opening-source.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": source_snapshot,
    })
    left_source_bytes = left_source_path.read_bytes()

    controller = _controller()
    committed, _, _ = controller.load_wire_pull_preview(left_source_path)
    assert committed == source_snapshot
    assert api.wire_pull_left_opening_bounds(
        api.restore_wire_pull_project_snapshot(committed)[0],
    ) == pytest.approx(left_bounds)

    # Cancel has no source or file side effect; then confirm the same owner edit.
    controller.begin_designer(controller.committed_snapshot)
    cover_candidate = api.edit_wire_pull_rear_flat_cover_source(
        committed, enabled=True, cover_thickness_mm=4,
    )
    assert controller.cancel_designer() == committed
    assert controller.committed_snapshot() == committed
    assert left_source_path.read_bytes() == left_source_bytes

    controller.begin_designer(controller.committed_snapshot)
    cover_candidate = api.edit_wire_pull_rear_flat_cover_source(
        committed, enabled=True, cover_thickness_mm=4,
    )
    cover_v2 = controller.confirm_designer(cover_candidate)
    assert cover_v2["wire_pull_standard"]["version"] == 2
    assert cover_v2["wire_pull_standard"]["rear_flat_cover"]["thickness_mm"] == 4.0
    assert cover_v2["wire_pull_standard"]["identity"]["holes"] == (
        original_cover["wire_pull_standard"]["identity"]["holes"]
    )
    assert cover_v2["wire_pull_standard"]["manual"] == source_snapshot["wire_pull_standard"]["manual"]
    assert left_source_path.read_bytes() == left_source_bytes

    cover_geometry = api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=cover_v2),
    ).geometry
    new_face = _left_face(cover_geometry)
    mapped_bounds, mapped_points = _reprojected_bounds(new_face, old_world_corners)
    rebuilt_world_corners = tuple(_world(new_face, *point) for point in mapped_points)
    for rebuilt, original in zip(rebuilt_world_corners, old_world_corners):
        assert rebuilt == pytest.approx(original)
    assert mapped_bounds[2] - mapped_bounds[0] == pytest.approx(left_bounds[2] - left_bounds[0])
    assert mapped_bounds[3] - mapped_bounds[1] == pytest.approx(left_bounds[3] - left_bounds[1])
    print("LEFT_SOURCE_BOUNDS", left_bounds, "OLD_FACE", old_face.flat_bounds,
          "NEW_FACE", new_face.flat_bounds, "REPROJECTED", mapped_bounds,
          "WORLD_CORNERS", old_world_corners)

    check = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(cover_v2, IDENTITY)
    original_check = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(
        fixture_snapshot, IDENTITY,
    )
    assert check.members == original_check.members
    groups = _group_ids(check)
    assert len(check.members) == 8 and len(groups) == 4
    controller.begin_designer(controller.committed_snapshot)
    confirmed = controller.confirm_wire_pull_rear_fixed_holes(
        identity=IDENTITY, selected_group_ids=groups,
    )
    assert not controller.has_draft
    standard = confirmed["wire_pull_standard"]
    assert standard["version"] == 3
    assert standard["identity"]["holes"][:16] == cover_v2["wire_pull_standard"]["identity"]["holes"]
    assert standard["manual"] == cover_v2["wire_pull_standard"]["manual"]

    saved = tmp_path / "rear-cover-left-opening-v3.p6fold"
    controller.save(saved, controller.committed_snapshot)
    saved_bytes = saved.read_bytes()
    print("CONFIRMED_V3_SHA256", sha256(saved_bytes).hexdigest(),
          "PAIR_GROUPS", groups, "REAR_BOUNDS", rear_bounds,
          "LEFT_SOURCE_BOUNDS", left_bounds)
    reopened = _controller()
    reopened_snapshot, reopened_proposal, reopened_renders = reopened.load_wire_pull_preview(saved)
    assert reopened_snapshot == confirmed
    assert reopened_proposal.spec.depth == pytest.approx(223)
    assert reopened_proposal.spec.rear_flat_cover_thickness_mm == pytest.approx(4)
    assert tuple(key for key, _ in reopened_renders) == (
        "box_body", "head", "tail", "lid", "rear_flat_cover",
    )
    restored, opening_controls = api.project_wire_pull_opening_controls(reopened_snapshot)
    assert opening_controls[0] == pytest.approx(rear_bounds)
    assert opening_controls[2] == pytest.approx(left_bounds)
    assert tuple(dict(restored.manual)["box_body"]) == source_manual
    assert reopened_snapshot["wire_pull_standard"]["identity"]["holes"] == standard["identity"]["holes"]

    replayed_check = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(
        reopened_snapshot, IDENTITY,
    )
    assert replayed_check.members == check.members
    geometry = reopened.resolve_committed_source_geometry().geometry
    bounds = triangle_bounds(tuple(
        triangle for part in geometry.parts for triangle in part.formed_world_triangles
    ))
    assert tuple(high - low for low, high in bounds) == pytest.approx((637, 411, 223))
    body = geometry.part("box_body").render_data
    expected_points = {
        Vec2(mapped_bounds[0], mapped_bounds[1]),
        Vec2(mapped_bounds[2], mapped_bounds[1]),
        Vec2(mapped_bounds[2], mapped_bounds[3]),
        Vec2(mapped_bounds[0], mapped_bounds[3]),
    }
    left_cut = [
        primitive for primitive in body.scene.primitives
        if isinstance(primitive, PolylinePrimitive)
        and primitive.layer == "CUTTING" and primitive.closed
        and set(primitive.points) == expected_points
    ]
    assert len(left_cut) == 1

    receipt = api.inspect_wire_pull_saved_export(saved, expected_snapshot=reopened_snapshot)
    assert receipt.manufacturing_blocker == "WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED"
    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED") as writer_error:
        api.save_wire_pull_saved_project_dxf(
            saved, old_dxfs, expected_source_sha256=receipt.source_sha256,
            overwrite=True,
        )
    after_fingerprints = _dxf_fingerprints(old_dxfs)
    assert after_fingerprints == old_fingerprints
    print("COMBINED_INSPECT_BLOCKER", receipt.manufacturing_blocker,
          "SOURCE_SHA256", receipt.source_sha256)
    print("COMBINED_WRITER_BLOCKER", str(writer_error.value))
    print("AFTER_REJECTION_DXF_SHA_MTIME", after_fingerprints,
          "UNCHANGED", after_fingerprints == old_fingerprints)
    assert saved.read_bytes() == saved_bytes
    assert left_source_path.read_bytes() == left_source_bytes
    assert FIXTURE.read_bytes() == original_cover_bytes
    assert V3_FIXTURE.read_bytes() == fixture_bytes


def test_rear_cover_rejects_left_openings_outside_new_material_or_over_source_ink(tmp_path):
    spec, proposal, _, source_path, saved_manual = _source(tmp_path)
    source_before = source_path.read_bytes()
    proposal = api.set_wire_pull_rear_opening(proposal, flat_bounds=REAR_BOUNDS)
    source_snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    face = _left_face(api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=source_snapshot),
    ).geometry)
    u0, v0, u1, v1 = face.flat_bounds

    # Valid on the original left face, but outside its remaining material after T=4.
    edge_bounds = (u1 - 10, v0 + 150, u1 - 2, v0 + 158)
    edge_proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=edge_bounds)
    edge_snapshot = api.build_wire_pull_project_snapshot(spec, edge_proposal)
    edge_path = write_project(tmp_path / "left-opening-at-original-edge.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": edge_snapshot,
    })
    edge_before = edge_path.read_bytes()
    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_OPENING_MATERIAL_CONFLICT") as edge_error:
        api.edit_wire_pull_rear_flat_cover_source(
            edge_snapshot, enabled=True, cover_thickness_mm=4,
        )
    assert edge_path.read_bytes() == edge_before
    print("EDGE_OPENING_REJECTED", str(edge_error.value), "OLD_FACE", face.flat_bounds,
          "SOURCE_BOUNDS", edge_bounds, "SOURCE_SHA256", sha256(edge_before).hexdigest())

    # Existing manual hole and marking remain protected by the left-face validator.
    hole, mark = saved_manual
    for label, center in (("hole", hole.offset), ("mark", mark.offset)):
        bounds = (center.x - 8, center.y - 8, center.x + 8, center.y + 8)
        with pytest.raises(ValueError, match="WIRE_PULL_LEFT_OPENING_MATERIAL_CONFLICT") as ink_error:
            api.set_wire_pull_left_opening(proposal, flat_bounds=bounds)
        print("SOURCE_INK_OPENING_REJECTED", label, str(ink_error.value), bounds)
    assert source_path.read_bytes() == source_before
    assert api.build_wire_pull_project_snapshot(spec, proposal) == source_snapshot
    print("ORIGINAL_SOURCE_UNCHANGED", sha256(source_before).hexdigest())


def test_reverse_left_source_keeps_world_datum_and_rejects_existing_ink():
    from ae_engine.cabinet_types.wire_pull_project import _bare_proposal
    from ae_engine.cabinet_types.wire_pull_holes import confirm_topology
    original_bytes = V3_FIXTURE.read_bytes()
    original = read_project(V3_FIXTURE)['snapshot']
    source, _ = api.restore_wire_pull_project_snapshot(original)
    bare = _bare_proposal(source)
    old = confirm_topology(bare.spec, bare, manual=bare.manual)
    old_face = _left_face(old)
    bounds = (45, 270, 105, 320)
    expected = _opening_world_corners(old_face, bounds)
    updated = api.edit_wire_pull_rear_fixed_left_opening_source(original, identity=('box_body','left'), bounds=bounds)
    geometry = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=updated)).geometry
    installed_face = _left_face(geometry)
    actual = _opening_world_corners(installed_face, bounds)
    for actual_point, source_point in zip(actual, expected):
        assert actual_point == pytest.approx(source_point)
    for label, coords in (('hole',(87,92,103,108)), ('mark',(162,232,178,248))):
        with pytest.raises(ValueError, match='WIRE_PULL_LEFT_OPENING_MATERIAL_CONFLICT') as exc:
            api.edit_wire_pull_rear_fixed_left_opening_source(original, identity=('box_body','left'), bounds=coords)
        print('REJECTED', label, str(exc.value), coords)
    assert V3_FIXTURE.read_bytes() == original_bytes
    print('SOURCE_WORLD', expected, 'INSTALLED_WORLD', actual, 'SOURCE_UNCHANGED', sha256(original_bytes).hexdigest())


@pytest.mark.parametrize('with_left', [False, True])
def test_remove_confirmed_rear_cover_keeps_unrelated_source(tmp_path, with_left):
    from copy import deepcopy
    from ae_engine.cabinet_types.wire_pull_holes import REAR_OPENING, LEFT_OPENING
    original = read_project(V3_FIXTURE)['snapshot']
    if with_left:
        original = api.edit_wire_pull_rear_fixed_left_opening_source(
            original, identity=('box_body','left'), bounds=(45,270,105,320))
    saved = write_project(tmp_path / 'before.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': original})
    original_bytes = saved.read_bytes()
    standard = original['wire_pull_standard']
    assert standard['version'] == 3 and len(standard['identity']['holes']) == 24
    bad = deepcopy(original)
    bad['wire_pull_standard']['rear_fixed_holes']['group_ids'].pop()
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED'):
        api.edit_wire_pull_rear_flat_cover_source(bad, enabled=False)
    bad = deepcopy(original)
    bad['wire_pull_standard']['rear_flat_cover']['host_face'] = 'left'
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID'):
        api.edit_wire_pull_rear_flat_cover_source(bad, enabled=False)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_FIXED_HOLES_PROJECT_EDIT_REQUIRED'):
        api.edit_wire_pull_rear_flat_cover_source(original, enabled=True, cover_thickness_mm=5)
    result = api.edit_wire_pull_rear_flat_cover_source(original, enabled=False)
    row = result['wire_pull_standard']
    assert row['version'] == 1 and 'rear_flat_cover' not in row and 'rear_fixed_holes' not in row
    assert row['identity']['holes'] == standard['identity']['holes'][:16]
    assert all(REAR_OPENING != f.source_type for _, features in row['manual'] for f in features)
    assert _without_manual_sources(row['manual'], {REAR_OPENING}) == _without_manual_sources(standard['manual'], {REAR_OPENING})
    proposal, _ = api.restore_wire_pull_project_snapshot(result)
    assert api.wire_pull_rear_opening_bounds(proposal) is None
    assert api.wire_pull_left_opening_bounds(proposal) == ((45.,270.,105.,320.) if with_left else None)
    result_path = write_project(tmp_path / 'removed.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': result})
    assert read_project(result_path)['snapshot'] == result
    receipt = api.inspect_wire_pull_saved_export(result_path)
    print('REMOVAL', 'left', with_left, 'members', len(row['identity']['holes']), 'blocker', receipt.manufacturing_blocker)
    assert receipt.manufacturing_blocker is None
    outputs = api.save_wire_pull_saved_project_dxf(
        result_path, tmp_path / 'bare-four-dxfs', expected_source_sha256=receipt.source_sha256,
    )
    assert set(outputs) == {'box_body', 'head', 'tail', 'lid'}
    import ezdxf
    for output in outputs.values():
        document = ezdxf.readfile(output)
        assert document.units == 4 and not document.audit().errors
    assert saved.read_bytes() == original_bytes


def test_v3_hole_defaults_replays_rear_cover_pairs_and_owners(tmp_path):
    from copy import deepcopy
    import pytest
    source_bytes = V3_FIXTURE.read_bytes()
    source = read_project(V3_FIXTURE)["snapshot"]
    old, _ = api.restore_wire_pull_project_snapshot(source)
    defaults = dict(source["wire_pull_standard"]["options"]["defaults"])
    defaults["anchor_near"] = 110.
    proposal, candidate = api.propose_wire_pull_hole_defaults(
        source, expected_snapshot=source, defaults=defaults,
    )
    before, after = source["wire_pull_standard"], candidate["wire_pull_standard"]
    assert after["version"] == 3 and proposal.spec == old.spec
    for field in ("spec", "manual", "overrides", "additions", "removed", "sizes",
                  "rear_flat_cover", "rear_fixed_holes"):
        assert after[field] == before[field]
    assert proposal.options.defaults.anchor_near == 110.
    old_anchors = {m.group_id: m for m in old.members if m.kind == "anchor"}
    new_anchors = {m.group_id: m for m in proposal.members if m.kind == "anchor"}
    assert old_anchors.keys() == new_anchors.keys() and len(new_anchors) == 4
    assert all(abs(a.world[0]-new_anchors[k].world[0]) == 10.
               and abs(a.world[1]-new_anchors[k].world[1]) == 10.
               and a.world[2] == new_anchors[k].world[2] for k,a in old_anchors.items())
    assert tuple(m for m in old.members if m.kind != "anchor") == tuple(
        m for m in proposal.members if m.kind != "anchor"
    )
    saved = write_project(tmp_path / "v3-defaults.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": candidate,
    })
    reopened = read_project(saved)["snapshot"]
    assert reopened == candidate
    assert api.restore_wire_pull_project_snapshot(reopened)[0] == proposal
    assert api.inspect_wire_pull_saved_export(saved).manufacturing_blocker is None
    stale = deepcopy(source)
    stale["wire_pull_standard"]["options"]["defaults"]["anchor_near"] = 111.
    with pytest.raises(ValueError, match="WIRE_PULL_PROJECT_SOURCE_CHANGED"):
        api.propose_wire_pull_hole_defaults(source, expected_snapshot=stale, defaults=defaults)
    with pytest.raises(ValueError):
        api.propose_wire_pull_hole_defaults(source, expected_snapshot=source,
                                            defaults=dict(defaults, anchor_break=float("nan")))
    unconfirmed = read_project(FIXTURE)["snapshot"]
    # Unpaired rear stock now shares the original overlay defaults edit, but
    # its independent manufacturing guard still rejects the unconfirmed cover.
    assert api.supports_wire_pull_hole_defaults_source(unconfirmed)
    assert api.inspect_wire_pull_saved_export(FIXTURE).manufacturing_blocker == "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"
    assert V3_FIXTURE.read_bytes() == source_bytes


def test_saved_unpaired_rear_overlay_uses_common_hole_defaults_without_qualification(tmp_path):
    """Real v2 rear cover CHECK uses existing unpaired overlay replay, never formal release."""
    from dataclasses import replace
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector

    source_bytes = FIXTURE.read_bytes()
    path = tmp_path / 'rear-original.p6fold'
    path.write_bytes(source_bytes)
    source = read_project(path)['snapshot']
    row = source['wire_pull_standard']
    assert row['version'] == 2
    old, _ = api.restore_wire_pull_project_snapshot(source)
    defaults = dict(row['options']['defaults'], fixed_pitch=510., seal_offset=115.,
                    anchor_break=1050., anchor_near=110., anchor_far=155., anchor_extra=1850.)
    original_receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=source)
    blocker = 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
    assert original_receipt.manufacturing_blocker == blocker
    # Compare the real saved overlay with the original public bare proposal
    # and original installed-cover transaction, not a second geometry solver.
    bare_spec = replace(old.spec, rear_flat_cover_thickness_mm=None)
    bare_proposal = api.propose_wire_pull_holes(bare_spec, old.options, manual=old.manual,
        overrides=old.overrides, additions=old.additions, removed=old.removed, sizes=old.sizes)
    original_bare = api.build_wire_pull_project_snapshot(bare_spec,bare_proposal)
    _, changed_bare = api.propose_wire_pull_hole_defaults(
        original_bare,expected_snapshot=original_bare,defaults=defaults)
    expected = api.edit_wire_pull_rear_flat_cover_source(changed_bare, enabled=True,
        cover_thickness_mm=old.spec.rear_flat_cover_thickness_mm)
    assert api.supports_wire_pull_hole_defaults_source(source)
    proposal, candidate=api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,defaults=defaults)
    assert candidate==expected
    assert proposal == api.restore_wire_pull_project_snapshot(candidate)[0]
    updated=candidate['wire_pull_standard']
    for key in ('version','spec','manual','overrides','additions','removed','sizes','rear_flat_cover'):
        assert row[key]==updated[key]
    assert updated['options']['defaults']==defaults and 'rear_fixed_holes' not in updated
    original_geometry=api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=source)).geometry
    new_geometry=api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=candidate)).geometry
    assert original_geometry.joints==new_geometry.joints
    assert original_geometry.part('rear_flat_cover')==new_geometry.part('rear_flat_cover')
    assert all(original_geometry.part(k).formed_world_triangles==new_geometry.part(k).formed_world_triangles for k in ('head','tail','rear_flat_cover'))
    saved=write_project(tmp_path/'rear-edited.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    reopened=read_project(saved)['snapshot']
    assert reopened==candidate
    receipt=api.inspect_wire_pull_saved_export(saved,expected_snapshot=reopened)
    assert receipt.manufacturing_blocker==blocker
    # Preserve a genuine previously certified five-piece job against both CHECK versions.
    folder=tmp_path/'prior'
    v3=api.inspect_wire_pull_saved_export(V3_FIXTURE)
    assert v3.manufacturing_blocker is None
    old_paths=api.save_wire_pull_saved_project_dxf(V3_FIXTURE,folder,expected_source_sha256=v3.source_sha256)
    assert len(old_paths)==5
    fingerprints=lambda:{p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in folder.glob('*.dxf')}
    before=fingerprints()
    for p,r in ((path,original_receipt),(saved,receipt)):
        with pytest.raises(ValueError,match=blocker):
            api.save_wire_pull_saved_project_dxf(p,folder,expected_source_sha256=r.source_sha256,overwrite=True)
        assert fingerprints()==before
    for p in folder.glob('*.dxf'):
        d=ezdxf.readfile(p); assert d.units==4 and not d.audit().errors
    bad=deepcopy(source);bad['wire_pull_standard']['rear_flat_cover']['host_face']='left'
    with pytest.raises(ValueError,match='WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID'):
        api.propose_wire_pull_hole_defaults(bad,expected_snapshot=bad,defaults=defaults)
    with pytest.raises(ValueError,match='WIRE_PULL_PROJECT_SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(source,expected_snapshot=candidate,defaults=defaults)
    with pytest.raises(ValueError):
        api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,defaults=dict(defaults,anchor_break=float('nan')))
    # Withdrawal uses the original source owner, preserving original manual
    # marks; genuine four-board output remains eligible, and only edited holes
    # may differ. The CHECK overlay has not gained formal manufacturing status.
    def real_withdraw(s,name):
        bare=api.edit_wire_pull_rear_flat_cover_source(s,enabled=False)
        p=write_project(tmp_path/(name+'.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':bare})
        r=api.inspect_wire_pull_saved_export(p)
        assert r.manufacturing_blocker is None
        paths=api.save_wire_pull_saved_project_dxf(p,tmp_path/name,expected_source_sha256=r.source_sha256)
        tags={}
        for key,output in paths.items():
            d=ezdxf.readfile(output); a=d.audit()
            assert d.units==4 and not a.errors and not a.fixes
            tags[key]=[tuple((t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330))
                       for e in d.modelspace()]
        return bare,tags
    original_uncovered,original_tags=real_withdraw(source,'original-uncovered')
    changed_uncovered,changed_tags=real_withdraw(candidate,'edited-uncovered')
    assert original_uncovered['wire_pull_standard']['manual']==changed_uncovered['wire_pull_standard']['manual']
    assert set(original_tags)==set(changed_tags)=={'box_body','head','tail','lid'}
    assert original_tags['head']==changed_tags['head'] and original_tags['tail']==changed_tags['tail']
    assert path.read_bytes()==source_bytes and FIXTURE.read_bytes()==source_bytes
