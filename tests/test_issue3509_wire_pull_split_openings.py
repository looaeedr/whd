"""Engine-owned same-face independent opening source, with fail-closed export."""
from dataclasses import replace
from math import fsum

import pytest
from shapely.geometry import Point

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


OPENINGS = (
    ("slice-a", (45, 270, 75, 320)),
    ("slice-b", (85, 270, 105, 320)),
)


def _source():
    spec = WirePullBoxSpec(637, 411, 223, 3)
    options = replace(api.wire_pull_default_hole_options(),
                      fixed=False, seal=False, anchor=False)
    anchor = FeatureAnchor.ABSOLUTE_FINISHED_FACE
    manual_hole = CircleFeature(8, anchor, Vec2(132.5, 125.5))
    marking = CircleFeature(2, anchor, Vec2(175, 200), layer="MARKING")
    proposal = api.propose_wire_pull_holes(
        spec, options, manual=(("box_body", (manual_hole, marking)),),
    )
    assert not proposal.conflicts
    return spec, proposal, manual_hole, marking


def _mesh_volume(triangles):
    return fsum(
        a[0] * (b[1] * c[2] - b[2] * c[1])
        + a[1] * (b[2] * c[0] - b[0] * c[2])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
        for a, b, c in triangles
    ) / 6.0


def test_engine_split_openings_keep_material_folds_manual_items_and_stable_ids():
    spec, original, manual_hole, marking = _source()
    original_renders = api.confirm_wire_pull_holes(
        spec, original, manual=original.manual,
    )
    candidate = api.set_wire_pull_left_split_openings(
        original, openings=OPENINGS,
    )

    assert api.wire_pull_left_split_openings(candidate) == (
        ("slice-a", (45.0, 270.0, 75.0, 320.0)),
        ("slice-b", (85.0, 270.0, 105.0, 320.0)),
    )
    assert api.wire_pull_left_opening_bounds(candidate) is None
    assert api.wire_pull_left_split_openings(original) == ()
    assert manual_hole in dict(candidate.manual)["box_body"]
    assert marking in dict(candidate.manual)["box_body"]

    before = dict(original_renders)["box_body"]
    after = dict(api.confirm_wire_pull_holes(
        spec, candidate, manual=candidate.manual,
    ))["box_body"]
    assert after.material.area == pytest.approx(before.material.area - 2500.0)
    assert after.material.contains(Point(80, 295))  # original plate between cuts remains
    assert not after.material.contains(Point(60, 295))
    assert not after.material.contains(Point(95, 295))
    assert after.fold_guides == before.fold_guides
    assert tuple(p for p in after.scene.primitives if p.layer == "BEND") == tuple(
        p for p in before.scene.primitives if p.layer == "BEND"
    )

    legacy = api.set_wire_pull_left_opening(
        original, flat_bounds=(45, 270, 105, 320),
    )
    assert api.wire_pull_left_opening_bounds(legacy) == (
        45.0, 270.0, 105.0, 320.0,
    )
    assert api.wire_pull_left_split_openings(legacy) == ()

    geometry = api.confirm_wire_pull_hole_topology(
        spec, candidate, manual=candidate.manual,
    )
    body = geometry.part("box_body")
    assert body.world_triangles
    assert diagnose_world_mesh_triangle_edge_incidence(
        body.world_triangles,
    ).edges_manifold_closed
    original_geometry = api.confirm_wire_pull_hole_topology(
        spec, original, manual=original.manual,
    )
    original_body = original_geometry.part("box_body")
    assert abs(_mesh_volume(original_body.world_triangles)) - abs(
        _mesh_volume(body.world_triangles)
    ) == pytest.approx(2500.0 * spec.thickness)

    one_removed = api.remove_wire_pull_left_split_opening(
        candidate, opening_id="slice-a",
    )
    assert api.wire_pull_left_split_openings(one_removed) == (
        ("slice-b", (85.0, 270.0, 105.0, 320.0)),
    )
    after_remove = dict(api.confirm_wire_pull_holes(
        spec, one_removed, manual=one_removed.manual,
    ))["box_body"]
    assert after_remove.material.contains(Point(60, 295))
    assert not after_remove.material.contains(Point(95, 295))
    assert marking in dict(one_removed.manual)["box_body"]


def test_project_split_openings_save_open_replay_and_reject_stale_or_invalid_sources(tmp_path):
    spec, proposal, _, _ = _source()
    baseline = api.build_wire_pull_project_snapshot(spec, proposal)
    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_SPLIT_OPENING_FACE_REQUIRED"):
        api.edit_wire_pull_left_split_openings_source(
            baseline, identity=("box_body", "right"), openings=OPENINGS,
            expected_snapshot=baseline,
        )

    committed = api.edit_wire_pull_left_split_openings_source(
        baseline, identity=("box_body", "left"), openings=OPENINGS,
        expected_snapshot=baseline,
    )
    path = write_project(
        tmp_path / "split.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": committed},
    )
    opened = read_project(path)["snapshot"]
    assert opened == committed
    assert api.project_wire_pull_left_split_openings(opened) == (
        ("slice-a", (45.0, 270.0, 75.0, 320.0)),
        ("slice-b", (85.0, 270.0, 105.0, 320.0)),
    )
    replayed, renders = api.restore_wire_pull_project_snapshot(opened)
    replayed_manual = dict(replayed.manual)["box_body"]
    original_manual = dict(proposal.manual)["box_body"]
    assert all(feature in replayed_manual for feature in original_manual)
    assert len(replayed_manual) == len(original_manual) + 2
    mesh = api.confirm_wire_pull_hole_topology(
        spec, replayed, manual=replayed.manual,
    ).part("box_body")
    assert mesh.world_triangles
    assert diagnose_world_mesh_triangle_edge_incidence(
        mesh.world_triangles,
    ).edges_manifold_closed
    assert len(dict(renders)["box_body"].fold_guides) == len(
        dict(api.confirm_wire_pull_holes(
            spec, proposal, manual=proposal.manual,
        ))["box_body"].fold_guides
    )

    with pytest.raises(ValueError, match="WIRE_PULL_PROJECT_SOURCE_CHANGED"):
        api.edit_wire_pull_left_split_openings_source(
            opened, identity=("box_body", "left"), openings=OPENINGS,
            expected_snapshot=baseline,
        )

    remaining = api.edit_wire_pull_left_split_openings_source(
        opened, identity=("box_body", "left"),
        openings=(OPENINGS[1],), expected_snapshot=opened,
    )
    remaining_path = write_project(
        tmp_path / "one-left.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": remaining},
    )
    assert api.project_wire_pull_left_split_openings(
        read_project(remaining_path)["snapshot"],
    ) == (("slice-b", (85.0, 270.0, 105.0, 320.0)),)

    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_SPLIT_OPENING_MATERIAL_CONFLICT"):
        api.set_wire_pull_left_split_openings(proposal, openings=(
            ("overlap-a", (45, 270, 75, 320)),
            ("overlap-b", (70, 270, 105, 320)),
        ))
    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_SPLIT_OPENING_MATERIAL_CONFLICT"):
        api.set_wire_pull_left_split_openings(proposal, openings=(
            ("out-of-bounds", (-5, 270, 5, 300)),
        ))
    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_SPLIT_OPENING_ID_DUPLICATE"):
        api.set_wire_pull_left_split_openings(proposal, openings=(
            ("same-id", (45, 270, 75, 320)),
            ("same-id", (85, 270, 105, 320)),
        ))


def test_split_source_fails_closed_before_saved_writer_touches_output(tmp_path):
    spec, proposal, _, _ = _source()
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    split = api.edit_wire_pull_left_split_openings_source(
        base, identity=("box_body", "left"), openings=OPENINGS,
        expected_snapshot=base,
    )
    project = write_project(
        tmp_path / "split.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": split},
    )
    receipt = api.inspect_wire_pull_saved_export(project)
    assert receipt.manufacturing_blocker == "WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY"

    output = tmp_path / "blocked-output"
    output.mkdir()
    existing = output / "box_body.dxf"
    existing.write_bytes(b"keep existing output")
    original = (existing.read_bytes(), existing.stat().st_mtime_ns)
    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY"):
        api.save_wire_pull_saved_project_dxf(
            project, output, expected_source_sha256=receipt.source_sha256,
        )
    assert (existing.read_bytes(), existing.stat().st_mtime_ns) == original
    assert tuple(path.name for path in output.iterdir()) == ("box_body.dxf",)

    legacy = write_project(
        tmp_path / "legacy.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": base},
    )
    legacy_receipt = api.inspect_wire_pull_saved_export(legacy)
    assert legacy_receipt.manufacturing_blocker is None
    legacy_output = tmp_path / "legacy-output"
    outputs = api.save_wire_pull_saved_project_dxf(
        legacy, legacy_output,
        expected_source_sha256=legacy_receipt.source_sha256,
    )
    assert tuple(outputs) == ("box_body", "head", "tail", "lid")
    assert len(tuple(legacy_output.glob("*.dxf"))) == 4
