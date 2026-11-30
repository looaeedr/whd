"""Engine ownership for Primary's existing single-sheet Fold inputs."""
from copy import deepcopy

import pytest

from ae_engine import WirePullBoxSpec
from ae_engine import manufacturing_api as api


def _source(spec=None):
    spec = spec or WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    return api.build_wire_pull_project_snapshot(spec, proposal)


def _operator_rows(profile, thickness):
    material = tuple({
        "len": row.length,
        **({"angle": row.angle} if row.angle is not None else {}),
        **({"core": row.core} if row.core is not None else {}),
        **({"phase6_key": row.phase6_key} if row.phase6_key is not None else {}),
    } for row in profile)
    display = api.project_operator_fold_editor_display_rows(material, thickness)
    return tuple({
        "len": str(round(float(row["len"]))),
        **({"angle": str(round(float(row["angle"])))} if "angle" in row else {}),
    } for row in display)


def _rows(topology, key, axis):
    part = topology.part(key)
    return tuple(getattr(part, axis.lower() + "_profile"))


def test_endcap_material_dimension_edit_uses_public_source_and_rebuilds_engine_mesh():
    snapshot = _source()
    proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
    before = api.resolve_standard_cabinet_topology(proposal.spec)
    original_left = proposal.spec.head_left_material_mm
    rows = list(_operator_rows(_rows(before, "head", "X"), proposal.spec.thickness))
    rows[0]["len"] = str(int(rows[0]["len"]) + 5)

    candidate = api.edit_wire_pull_part_fold_source(snapshot, "head", "X", rows)
    updated, _ = api.restore_wire_pull_project_snapshot(candidate)
    after = api.resolve_standard_cabinet_topology(updated.spec)

    assert updated.spec.head_left_material_mm == original_left + 5
    assert after.part("head").x_profile[0].length == before.part("head").x_profile[0].length + 5
    assert after.part("head").world_triangles != before.part("head").world_triangles
    assert candidate != snapshot


def test_shared_panel_core_dimension_is_resolved_by_engine_and_keeps_joint_source():
    snapshot = _source()
    proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
    before = api.resolve_standard_cabinet_topology(proposal.spec)
    rows = list(_operator_rows(_rows(before, "head", "X"), proposal.spec.thickness))
    core_index = next(i for i, row in enumerate(_rows(before, "head", "X"))
                      if row.phase6_key == "endcap_w_core")
    rows[core_index]["len"] = str(int(rows[core_index]["len"]) + 6)

    candidate = api.edit_wire_pull_part_fold_source(snapshot, "head", "X", rows)
    updated, _ = api.restore_wire_pull_project_snapshot(candidate)
    after = api.resolve_standard_cabinet_topology(updated.spec)

    assert updated.spec.width == proposal.spec.width + 6
    assert after.part("head").x_profile[1].length == before.part("head").x_profile[1].length + 6
    assert tuple(j.joint_id for j in after.joints) == tuple(j.joint_id for j in before.joints)


def test_nonorthogonal_angle_and_unpaired_body_depth_edit_are_rejected_without_mutation():
    snapshot = _source()
    proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
    topology = api.resolve_standard_cabinet_topology(proposal.spec)

    angle_rows = list(_operator_rows(_rows(topology, "head", "X"), proposal.spec.thickness))
    angle_rows[0]["angle"] = "-60"
    with pytest.raises(ValueError, match="WIRE_PULL_PART_FOLD_ANGLE_UNSUPPORTED"):
        api.edit_wire_pull_part_fold_source(snapshot, "head", "X", angle_rows)

    body_rows = list(_operator_rows(_rows(topology, "box_body", "X"), proposal.spec.thickness))
    depth_index = next(i for i, row in enumerate(_rows(topology, "box_body", "X"))
                       if row.phase6_key == "left")
    body_rows[depth_index]["len"] = str(int(body_rows[depth_index]["len"]) + 4)
    with pytest.raises(ValueError, match="WIRE_PULL_PART_DIMENSION_SOURCE_UNSUPPORTED"):
        api.edit_wire_pull_part_fold_source(snapshot, "box_body", "X", body_rows)

    assert api.restore_wire_pull_project_snapshot(snapshot)[0].spec == proposal.spec
    assert api.resolve_standard_cabinet_topology(proposal.spec) == topology


def test_panel_edit_preserves_holes_marking_and_rear_opening_source():
    from dataclasses import replace
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2

    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    mark = replace(hole, layer="MARKING", diameter=2, offset=Vec2(460, 280))
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400, 150, 500, 210), manual=(("box_body", (hole, mark)),),
    )
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    topology = api.resolve_standard_cabinet_topology(spec)
    rows = list(_operator_rows(_rows(topology, "head", "X"), spec.thickness))
    rows[0]["len"] = str(int(rows[0]["len"]) + 3)

    candidate = api.edit_wire_pull_part_fold_source(snapshot, "head", "X", rows)
    updated, updated_renders = api.restore_wire_pull_project_snapshot(candidate)
    updated_proposal, _ = api.restore_wire_pull_project_snapshot(candidate)
    result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=candidate))

    assert api.wire_pull_rear_opening_bounds(updated_proposal) == (400, 150, 500, 210)
    assert updated.manual == proposal.manual
    assert {feature.layer for _, features in updated.manual for feature in features} >= {"CUTTING", "MARKING"}
    assert len(updated_renders) == 4
    assert result.diagnostics.warnings == ("WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED",)
    assert candidate != snapshot


def test_paired_body_depth_fold_replaces_or_clears_openings_before_validation():
    from ae_engine.cabinet_types.wire_pull_holes import RIGHT_OPENING

    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_rear_opening(
        proposal, flat_bounds=(450, 80, 510, 180),
    )
    proposal = api.set_wire_pull_right_opening(
        proposal, flat_bounds=(1000, 35, 1030, 135),
    )
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    topology = api.resolve_standard_cabinet_topology(spec)
    rows = list(_operator_rows(_rows(topology, "box_body", "X"), spec.thickness))
    indexes = {row.phase6_key: index for index, row in enumerate(
        _rows(topology, "box_body", "X"),
    )}
    for key in ("left", "right"):
        index = indexes[key]
        rows[index]["len"] = str(float(rows[index]["len"]) - 50.0)

    for right_bounds in ((900, 35, 950, 135), None):
        candidate = api.edit_wire_pull_part_fold_source(
            snapshot, "box_body", "X", rows,
            opening_bounds=((450, 80, 510, 180), right_bounds),
        )
        updated, _ = api.restore_wire_pull_project_snapshot(candidate)
        assert updated.spec.depth == 173
        assert api.wire_pull_rear_opening_bounds(updated) == (450, 80, 510, 180)
        assert api.wire_pull_right_opening_bounds(updated) == right_bounds
        body = dict(updated.manual).get("box_body", ())
        right_sources = tuple(feature for feature in body if feature.source_type == RIGHT_OPENING)
        if right_bounds is None:
            assert not right_sources
        else:
            assert len(right_sources) == 1 and right_sources[0].layer == "CUTTING"


def test_paired_body_depth_fold_keeps_explicit_left_opening_in_third_source_slot():
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_rear_opening(
        proposal, flat_bounds=(450, 80, 510, 180),
    )
    proposal = api.set_wire_pull_right_opening(
        proposal, flat_bounds=(1000, 35, 1030, 135),
    )
    left_bounds = (45, 270, 105, 320)
    proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=left_bounds)
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    topology = api.resolve_standard_cabinet_topology(spec)
    rows = list(_operator_rows(_rows(topology, "box_body", "X"), spec.thickness))
    indexes = {row.phase6_key: index for index, row in enumerate(
        _rows(topology, "box_body", "X"),
    )}
    for key in ("left", "right"):
        rows[indexes[key]]["len"] = str(float(rows[indexes[key]]["len"]) - 50.0)

    candidate = api.edit_wire_pull_part_fold_source(
        snapshot, "box_body", "X", rows,
        opening_bounds=((450, 80, 510, 180), (900, 35, 950, 135), left_bounds),
    )
    updated, _ = api.restore_wire_pull_project_snapshot(candidate)
    assert updated.spec.depth == 173
    assert api.wire_pull_rear_opening_bounds(updated) == (450, 80, 510, 180)
    assert api.wire_pull_right_opening_bounds(updated) == (900, 35, 950, 135)
    assert api.wire_pull_left_opening_bounds(updated) == left_bounds


def _three_side_depth_fold_case(left_bounds):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_rear_opening(
        proposal, flat_bounds=(450, 80, 510, 180),
    )
    proposal = api.set_wire_pull_right_opening(
        proposal, flat_bounds=(1000, 35, 1030, 135),
    )
    proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=left_bounds)
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    topology = api.resolve_standard_cabinet_topology(spec)
    rows = list(_operator_rows(_rows(topology, "box_body", "X"), spec.thickness))
    indexes = {row.phase6_key: index for index, row in enumerate(
        _rows(topology, "box_body", "X"),
    )}
    for key in ("left", "right"):
        rows[indexes[key]]["len"] = str(float(rows[indexes[key]]["len"]) - 50.0)
    return spec, proposal, snapshot, rows


def test_legacy_two_opening_bounds_preserve_left_source_during_depth_fold():
    left_bounds = (45, 270, 105, 320)
    _spec, _proposal, snapshot, rows = _three_side_depth_fold_case(left_bounds)
    candidate = api.edit_wire_pull_part_fold_source(
        snapshot, "box_body", "X", rows,
        opening_bounds=((450, 80, 510, 180), (900, 35, 950, 135)),
    )
    updated, _ = api.restore_wire_pull_project_snapshot(candidate)
    assert updated.spec.depth == 173
    assert api.wire_pull_rear_opening_bounds(updated) == (450, 80, 510, 180)
    assert api.wire_pull_right_opening_bounds(updated) == (900, 35, 950, 135)
    actual_left_bounds = api.wire_pull_left_opening_bounds(updated)
    assert actual_left_bounds == left_bounds


def test_legacy_two_bounds_revalidate_preserved_left_source_after_depth_fold():
    # This rectangle is valid on D=223's left face but exceeds the D=173 face.
    stale_left_bounds = (160, 270, 220, 320)
    _spec, _proposal, snapshot, rows = _three_side_depth_fold_case(stale_left_bounds)
    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_OPENING_MATERIAL_CONFLICT"):
        api.edit_wire_pull_part_fold_source(
            snapshot, "box_body", "X", rows,
            opening_bounds=((450, 80, 510, 180), (900, 35, 950, 135)),
        )


def test_three_opening_bounds_explicit_none_clears_left_source():
    _spec, _proposal, snapshot, rows = _three_side_depth_fold_case(
        (45, 270, 105, 320),
    )
    candidate = api.edit_wire_pull_part_fold_source(
        snapshot, "box_body", "X", rows,
        opening_bounds=((450, 80, 510, 180), (900, 35, 950, 135), None),
    )
    updated, _ = api.restore_wire_pull_project_snapshot(candidate)
    assert updated.spec.depth == 173
    assert api.wire_pull_left_opening_bounds(updated) is None


def test_public_opening_proposal_distinguishes_omitted_left_from_explicit_none():
    left_bounds = (45, 270, 105, 320)
    _spec, proposal, _snapshot, _rows = _three_side_depth_fold_case(left_bounds)
    candidate_spec = WirePullBoxSpec(637, 411, 173, 3)
    common = dict(
        rear_bounds=(450, 80, 510, 180),
        right_bounds=(900, 35, 950, 135),
        manual=proposal.manual,
        overrides=proposal.overrides,
        additions=proposal.additions,
        removed=proposal.removed,
        sizes=proposal.sizes,
    )
    retained = api.propose_wire_pull_holes_with_openings(
        candidate_spec, proposal.options, **common,
    )
    actual_left_bounds = api.wire_pull_left_opening_bounds(retained)
    assert actual_left_bounds == left_bounds

    cleared = api.propose_wire_pull_holes_with_openings(
        candidate_spec, proposal.options, left_bounds=None, **common,
    )
    assert api.wire_pull_left_opening_bounds(cleared) is None

    stale_left_bounds = (160, 270, 220, 320)
    _old_spec, stale_proposal, _stale_snapshot, _stale_rows = _three_side_depth_fold_case(
        stale_left_bounds,
    )
    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_OPENING_MATERIAL_CONFLICT"):
        api.propose_wire_pull_holes_with_openings(
            candidate_spec, stale_proposal.options,
            rear_bounds=common["rear_bounds"], right_bounds=common["right_bounds"],
            manual=stale_proposal.manual,
            overrides=stale_proposal.overrides,
            additions=stale_proposal.additions,
            removed=stale_proposal.removed,
            sizes=stale_proposal.sizes,
        )
