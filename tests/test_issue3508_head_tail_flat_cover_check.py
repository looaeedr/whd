"""Head/tail flat-overlay CHECK geometry and source-only Project transaction."""
from dataclasses import replace
from copy import deepcopy
from hashlib import sha256
import json

import pytest
from shapely.affinity import translate
from shapely.geometry import box

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry_primitives import (
    thicken_orthogonal_inside_surface, triangle_bounds,
)
from ae_engine.cabinet_types import wire_pull_head_tail_flat_cover_check as owner
from ae_engine.cabinet_types.wire_pull_saved_export import _volume
from ae_engine.cabinet_types.wire_pull_topology import TOL, _require_closed
from ae_engine.cabinet_types.wire_pull_holes import _world
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, write_project
from phase6_project_file import read_project


@pytest.fixture
def source_factory(tmp_path):
    def build(side, *, opening=False):
        spec = WirePullBoxSpec(637, 411, 223, 3)
        proposal = api.propose_wire_pull_holes(spec)
        if opening:
            edit = api.set_wire_pull_head_opening if side == "head" else api.set_wire_pull_tail_opening
            proposal = edit(proposal, flat_bounds=(90., 70., 150., 110.))
        snapshot = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
        path = write_project(tmp_path / f"{side}-{'open' if opening else 'plain'}.p6fold", {
            "schema": PROJECT_SCHEMA,
            "snapshot": snapshot,
        })
        digest = sha256(path.read_bytes()).hexdigest()
        return spec, proposal, snapshot, path, digest
    return build


@pytest.mark.parametrize(
    ("side", "identity", "normal", "open_area"),
    (
        ("head", ("head", "outer"), (0, 1, 0), 0.),
        ("head", ("head", "outer"), (0, 1, 0), 2400.),
        ("tail", ("tail", "outer"), (0, -1, 0), 0.),
        ("tail", ("tail", "outer"), (0, -1, 0), 2400.),
    ),
)
def test_head_tail_flat_cover_check_replays_actual_mount_face(source_factory, side, identity,
                                                               normal, open_area):
    opened = open_area > 0
    spec, proposal, _, path, digest = source_factory(side, opening=opened)
    original_bytes = path.read_bytes()
    original = api.confirm_wire_pull_hole_topology(spec, proposal, manual=proposal.manual)

    check = api.preview_wire_pull_head_tail_flat_cover_check(
        path, expected_source_sha256=digest, identity=identity,
    )

    cover_key = f"{side}_flat_cover"
    assert check.warning_code == "WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY"
    assert check.source_sha256 == digest
    assert check.identity == identity
    assert check.thickness_mm == spec.thickness
    assert check.footprint_area_mm2 >= check.contact_area_mm2 > 0
    assert check.uncovered_opening_area_mm2 == pytest.approx(open_area)
    assert check.contact_area_mm2 == pytest.approx(
        check.footprint_area_mm2 - check.uncovered_opening_area_mm2,
    )
    assert len(check.contact_witnesses) > 0
    assert path.read_bytes() == original_bytes

    assert tuple(part.part_key for part in check.geometry.parts) == (
        "box_body", "head", "tail", "lid", cover_key,
    )
    assert check.geometry.joints[:-1] == original.joints
    overlay = check.geometry.joints[-1]
    assert (overlay.subject_part, overlay.target_part, overlay.subject_region,
            overlay.target_region, overlay.relation, overlay.direction) == (
                cover_key, side, "inner", "outer", "OVERLAY",
                "+Y" if side == "head" else "-Y",
            )
    assert overlay.source == "USER_ADDED"

    for original_part in original.parts:
        replayed = check.geometry.part(original_part.part_key)
        assert replayed.formed_world_triangles == original_part.world_triangles
        assert replayed.render_data == original_part.render_data

    cover = check.geometry.part(cover_key)
    _require_closed(cover.formed_world_triangles)
    assert _volume(cover.formed_world_triangles) == pytest.approx(
        check.footprint_area_mm2 * spec.thickness, abs=TOL,
    )
    assert cover.render_data.material.area == pytest.approx(check.footprint_area_mm2)
    assert {primitive.layer for primitive in cover.render_data.scene.primitives} == {"CHECK"}

    original_bounds = triangle_bounds(tuple(
        triangle for part in original.parts for triangle in part.world_triangles
    ))
    result_bounds = triangle_bounds(tuple(
        triangle for part in check.geometry.parts for triangle in part.formed_world_triangles
    ))
    assert result_bounds == check.outside_bounds
    assert check.preview_envelope_dimensions == pytest.approx(
        tuple(high - low for low, high in result_bounds),
    )
    assert check.preview_envelope_dimensions == pytest.approx(
        (spec.width, spec.height + spec.thickness, spec.depth),
    )
    for axis in (0, 2):
        assert result_bounds[axis] == pytest.approx(original_bounds[axis])
    axis = 1
    if side == "head":
        assert result_bounds[axis][0] == pytest.approx(original_bounds[axis][0])
        assert result_bounds[axis][1] == pytest.approx(original_bounds[axis][1] + spec.thickness)
    else:
        assert result_bounds[axis][0] == pytest.approx(original_bounds[axis][0] - spec.thickness)
        assert result_bounds[axis][1] == pytest.approx(original_bounds[axis][1])


def test_head_tail_flat_cover_check_rejects_wrong_face_and_source(source_factory):
    _, _, _, path, digest = source_factory("head")
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED"):
        api.preview_wire_pull_head_tail_flat_cover_check(
            path, expected_source_sha256=digest, identity=("box_body", "head"),
        )
    with pytest.raises(ValueError, match="WIRE_PULL_SAVED_SOURCE_CHANGED"):
        api.preview_wire_pull_head_tail_flat_cover_check(
            path, expected_source_sha256="0" * 64, identity=("head", "outer"),
        )


def test_head_tail_flat_cover_check_rejects_malformed_joint(source_factory, monkeypatch):
    _, _, _, path, digest = source_factory("tail")
    joint_for = owner._joint_for
    monkeypatch.setattr(
        owner, "_joint_for",
        lambda identity, cover_key, face: replace(
            joint_for(identity, cover_key, face), target_region="wrong_face",
        ),
    )
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_JOINT_SOURCE_REQUIRED"):
        api.preview_wire_pull_head_tail_flat_cover_check(
            path, expected_source_sha256=digest, identity=("tail", "outer"),
        )


@pytest.mark.parametrize(("side", "sign"), (("head", 1.0), ("tail", -1.0)))
def test_saved_head_tail_cover_outer_mesh_maps_to_host_face_and_rejects_wrong_joint(
        source_factory, side, sign):
    _, _, base, _path, _digest = source_factory(side)
    identity = (side, "outer")
    candidate = api.edit_wire_pull_head_tail_flat_cover_source(
        base, expected_snapshot=base, identity=identity, enabled=True,
    )
    _proposal, check = api.project_wire_pull_head_tail_flat_cover_source(candidate)
    geometry = check.geometry
    cover_key = side + "_flat_cover"
    assert identity in api.wire_pull_selectable_face_ids(geometry)
    assert api.wire_pull_selectable_face_render_part(geometry, identity) == cover_key

    cover = geometry.part(cover_key)
    points = tuple(point for triangle in cover.formed_world_triangles for point in triangle)
    outer_plane = max(sign * point[1] for point in points)
    triangle = next(row for row in cover.formed_world_triangles
                    if all(abs(sign * point[1] - outer_plane) <= TOL for point in row))
    point = tuple(sum(vertex[index] for vertex in triangle) / 3 for index in range(3))
    ray_origin = (point[0], point[1] + sign * 100., point[2])
    ray_direction = (0., -sign, 0.)
    assert api.pick_wire_pull_selectable_face(geometry, ray_origin, ray_direction) == identity

    wrong = replace(geometry.joints[-1], direction="-Y" if sign > 0 else "+Y")
    invalid = replace(geometry, joints=(*geometry.joints[:-1], wrong))
    assert identity not in api.wire_pull_selectable_face_ids(invalid)
    assert api.wire_pull_selectable_face_render_part(invalid, identity) is None
    assert api.pick_wire_pull_selectable_face(invalid, ray_origin, ray_direction) is None


@pytest.mark.parametrize(("side", "normal"), (("head", 1), ("tail", -1)))
def test_head_tail_flat_cover_check_rejects_through_thickness_solid_penetration(
        source_factory, monkeypatch, side, normal):
    _, _, _, path, digest = source_factory(side)
    confirm = owner.confirm_topology
    identity = (side, "outer")
    baseline = api.preview_wire_pull_head_tail_flat_cover_check(
        path, expected_source_sha256=digest, identity=identity,
    )
    original_bytes = path.read_bytes()

    def overlapping_source(spec, proposal, *, manual):
        physical = confirm(spec, proposal, manual=manual)
        assert tuple(part.part_key for part in physical.parts) == (
            "box_body", "head", "tail", "lid",
        )
        assert physical.joints == baseline.geometry.joints[:-1]
        host = physical.part(side)
        face = next(face for face in host.mounting_faces if face.face_id == "outer")
        center = _world(
            face,
            (face.flat_bounds[0] + face.flat_bounds[2]) / 2,
            (face.flat_bounds[1] + face.flat_bounds[3]) / 2,
        )
        surface = (
            ((-5., -5., 0.), (5., -5., 0.), (5., 5., 0.)),
            ((-5., -5., 0.), (5., 5., 0.), (-5., 5., 0.)),
        )
        # A closed 10x10x5 prism spans signed depths -1..4, so it
        # intersects the detached T=3 cover slab by exactly 10x10x3=300 mm^3.
        local = thicken_orthogonal_inside_surface(surface, ((0, 0, 1),) * 2, 5.)
        intruder_mesh = tuple(tuple(
            (center[0] + x, center[1] + normal * (z - 1.), center[2] + y)
            for x, y, z in tri
        ) for tri in local)
        _require_closed(intruder_mesh)
        depths = tuple(normal * (point[1] - face.world_origin[1])
                       for triangle in intruder_mesh for point in triangle)
        assert min(depths) == pytest.approx(-1.)
        assert max(depths) == pytest.approx(4.)
        assert abs(_volume(intruder_mesh)) == pytest.approx(500.)
        projected_corners = tuple((center[0] + x, face.world_origin[1], center[2] + z)
                                  for x, z in ((-5., -5.), (5., -5.),
                                               (5., 5.), (-5., 5.)))
        projected_uv = tuple(owner._uv(face, point) for point in projected_corners)
        prism_footprint = box(
            min(point[0] for point in projected_uv),
            min(point[1] for point in projected_uv),
            max(point[0] for point in projected_uv),
            max(point[1] for point in projected_uv),
        )
        cover = baseline.geometry.part(side + "_flat_cover")
        cover_uv = tuple(owner._uv(face, point)
                         for triangle in cover.formed_world_triangles for point in triangle)
        cover_source_footprint = translate(
            cover.render_data.material,
            xoff=min(point[0] for point in cover_uv),
            yoff=min(point[1] for point in cover_uv),
        )
        assert prism_footprint.area == pytest.approx(100.)
        assert cover_source_footprint.covers(prism_footprint)
        assert prism_footprint.area * (min(3., 4.) - max(0., -1.)) == pytest.approx(300.)
        # Preserve the four canonical source identities and joints; the solid
        # is injected into the original lid's test geometry only.
        lid = physical.part("lid")
        modified_lid = replace(lid, world_triangles=(*lid.world_triangles, *intruder_mesh))
        injected = replace(physical, parts=tuple(
            modified_lid if part.part_key == "lid" else part for part in physical.parts
        ))
        assert tuple(part.part_key for part in injected.parts) == (
            "box_body", "head", "tail", "lid",
        )
        assert injected.joints == physical.joints
        return injected

    monkeypatch.setattr(owner, "confirm_topology", overlapping_source)
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOLID_PENETRATION"):
        api.preview_wire_pull_head_tail_flat_cover_check(
            path, expected_source_sha256=digest, identity=identity,
        )
    assert path.read_bytes() == original_bytes


@pytest.mark.parametrize("invalid_points", ("empty", "nonfinite"))
def test_head_tail_flat_cover_check_rejects_unverifiable_source_solid_points(
        source_factory, monkeypatch, invalid_points):
    _, _, _, path, digest = source_factory("head")
    original_bytes = path.read_bytes()
    confirm = owner.confirm_topology

    def malformed_source(spec, proposal, *, manual):
        physical = confirm(spec, proposal, manual=manual)
        lid = physical.part("lid")
        triangles = () if invalid_points == "empty" else (
            ((float("nan"), 0., 0.), (0., 1., 0.), (0., 0., 1.)),
        )
        malformed_lid = replace(lid, world_triangles=triangles)
        return replace(physical, parts=tuple(
            malformed_lid if part.part_key == "lid" else part for part in physical.parts
        ))

    monkeypatch.setattr(owner, "confirm_topology", malformed_source)
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOLID_PENETRATION"):
        api.preview_wire_pull_head_tail_flat_cover_check(
            path, expected_source_sha256=digest, identity=("head", "outer"),
        )
    assert path.read_bytes() == original_bytes


@pytest.mark.parametrize(("side", "opening"), (
    ("head", False), ("head", True), ("tail", False), ("tail", True),
))
def test_head_tail_flat_cover_project_confirm_save_open_and_withdraw(tmp_path, side, opening):
    from ae_engine.assembly_geometry_primitives import triangle_bounds
    from ae_engine.cabinet_types import wire_pull_head_tail_flat_cover_project as project_owner
    from ae_engine.project_feature_codec import _decode

    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    marking = replace(hole, layer="MARKING", diameter=2, offset=Vec2(460, 280))
    proposal = api.propose_wire_pull_holes(spec, manual=(("box_body", (hole, marking)),))
    if opening:
        setter = api.set_wire_pull_head_opening if side == "head" else api.set_wire_pull_tail_opening
        proposal = setter(proposal, flat_bounds=(90., 70., 150., 110.))
    base = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
    base_path = write_project(tmp_path / f"{side}-{opening}-base.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": base,
    })
    original_base_bytes = base_path.read_bytes()
    identity = (side, "outer")

    # The Project transaction returns only source; it does not alter the
    # original file or persist detached geometry and FinalScene data.
    installed = api.edit_wire_pull_head_tail_flat_cover_source(
        base, expected_snapshot=base, identity=identity, enabled=True,
    )
    assert base_path.read_bytes() == original_base_bytes
    assert installed["wire_pull_standard"]["version"] == 16
    row = installed["wire_pull_standard"][project_owner.RECORD]
    assert set(row) == {
        "base_sha256", "identity", "host_identity", "cover_identity", "form",
        "thickness_mm", "joint", "record_sha256",
    }
    assert row["identity"] == list(identity)
    assert row["host_identity"] == list(identity)
    assert row["cover_identity"] == [f"{side}_flat_cover", "inner"]
    assert row["form"] == "flat_overlay"
    assert row["thickness_mm"] == spec.thickness
    assert row["base_sha256"] == project_owner._digest(base)
    assert not ({"geometry", "mesh", "triangles", "final_scene", "contact_witnesses"}
                & set(row))

    base_result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(
        input_snapshot=base,
    ))
    base_geometry = base_result.geometry
    saved_path = write_project(tmp_path / f"{side}-{opening}-cover.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": installed,
    })
    payload = _decode(json.loads(saved_path.read_text(encoding="utf-8")))
    assert payload["final_geometry"] == {}
    opened = read_project(saved_path)["snapshot"]
    assert opened == installed
    result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(
        input_snapshot=opened,
    ))
    geometry = result.geometry
    assert project_owner.CHECK_ONLY in result.diagnostics.warnings
    assert tuple(part.part_key for part in geometry.parts) == (
        "box_body", "head", "tail", "lid", f"{side}_flat_cover",
    )
    assert geometry == api.resolve_manufacturing_request(api.ManufacturingResolveRequest(
        input_snapshot=installed,
    )).geometry
    for key in ("box_body", "head", "tail", "lid"):
        assert geometry.part(key) == base_geometry.part(key)
    assert any(p.layer == "CUTTING" for p in geometry.part("box_body").render_data.scene.primitives)
    assert any(p.layer == "MARKING" for p in geometry.part("box_body").render_data.scene.primitives)
    restored_proposal, _ = api.restore_wire_pull_project_snapshot(opened)
    assert restored_proposal.manual == proposal.manual
    from ae_engine.cabinet_types.wire_pull_holes import head_opening_bounds, tail_opening_bounds
    assert (head_opening_bounds(restored_proposal) if side == "head" else
            tail_opening_bounds(restored_proposal)) == ((90., 70., 150., 110.) if opening else None)

    _, replay_proposal, replayed = project_owner.validate(opened)
    assert replay_proposal.manual == proposal.manual
    assert replayed.identity == identity
    assert replayed.thickness_mm == spec.thickness
    assert replayed.contact_area_mm2 > 0
    assert replayed.uncovered_opening_area_mm2 == pytest.approx(2400. if opening else 0.)
    cover = geometry.part(f"{side}_flat_cover")
    assert cover.render_data.metadata["check_only"] is True
    assert {primitive.layer for primitive in cover.render_data.scene.primitives} == {"CHECK"}
    _require_closed(cover.formed_world_triangles)
    assert _volume(cover.formed_world_triangles) == pytest.approx(
        replayed.footprint_area_mm2 * spec.thickness, abs=TOL,
    )
    joint = geometry.joints[-1]
    assert (joint.joint_id, joint.subject_part, joint.target_part, joint.subject_region,
            joint.target_region, joint.relation.value, joint.direction) == (
        f"{side}_flat_cover:{side}", f"{side}_flat_cover", side, "inner", "outer",
        "OVERLAY", "+Y" if side == "head" else "-Y",
    )
    assert joint.to_dict() == row["joint"]
    bounds = triangle_bounds(tuple(
        triangle for part in geometry.parts for triangle in part.formed_world_triangles
    ))
    assert tuple(high - low for low, high in bounds) == pytest.approx(
        (spec.width, spec.height + spec.thickness, spec.depth),
    )

    # Stale operations, changed base sources and forged Joint owners are
    # rejected before changing the last saved Project.
    changed_base = deepcopy(base)
    changed_base["wire_pull_standard"]["spec"]["width"] += 1
    with pytest.raises(ValueError, match="WIRE_PULL_PROJECT_SOURCE_CHANGED"):
        api.edit_wire_pull_head_tail_flat_cover_source(
            changed_base, expected_snapshot=base, identity=identity, enabled=True,
        )
    changed_cover = deepcopy(installed)
    changed_cover["wire_pull_standard"]["spec"]["width"] += 1
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED"):
        api.restore_wire_pull_project_snapshot(changed_cover)
    original_saved_bytes = saved_path.read_bytes()
    wrong_joint = deepcopy(installed)
    wrong_row = wrong_joint["wire_pull_standard"][project_owner.RECORD]
    wrong_row["joint"]["target_region"] = "wrong_face"
    wrong_row["record_sha256"] = project_owner._digest({
        key: value for key, value in wrong_row.items() if key != "record_sha256"
    })
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_JOINT_SOURCE_REQUIRED"):
        write_project(saved_path, {"schema": PROJECT_SCHEMA, "snapshot": wrong_joint})
    assert saved_path.read_bytes() == original_saved_bytes

    # Use the already qualified four-part writer as the protected destination.
    plain_proposal = api.propose_wire_pull_holes(spec, manual=(("box_body", (hole, marking)),))
    plain = api.build_wire_pull_project_snapshot(spec, plain_proposal)
    plain_path = write_project(tmp_path / "plain-original.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": plain,
    })
    output = tmp_path / "existing-output"
    output.mkdir(exist_ok=True)
    plain_receipt = api.inspect_wire_pull_saved_export(plain_path)
    assert plain_receipt.manufacturing_blocker is None
    if not any(output.iterdir()):
        api.save_wire_pull_saved_project_dxf(
            plain_path, output, expected_source_sha256=plain_receipt.source_sha256,
        )
    old_files = {path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
                 for path in output.iterdir() if path.is_file()}
    cover_receipt = api.inspect_wire_pull_saved_export(saved_path)
    assert cover_receipt.manufacturing_blocker is not None
    assert cover_receipt.part_keys == ("box_body", "head", "tail", "lid", f"{side}_flat_cover")
    assert cover_receipt.manufacturing_blocker == "WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY"
    assert len(cover_receipt.part_keys) == 5
    # An installed CHECK source adds its own warning without removing the
    # original opening's independent Joint warning. Both must stay visible.
    original_warnings = (f"WIRE_PULL_{side.upper()}_COVER_JOINT_UNVERIFIED",) if opening else ()
    assert base_result.diagnostics.warnings == original_warnings
    assert api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=opened),
    ).diagnostics.warnings == (*original_warnings, project_owner.CHECK_ONLY)
    assert api.inspect_wire_pull_saved_export(
        saved_path, expected_snapshot=opened,
    ) == cover_receipt
    with pytest.raises(ValueError):
        api.save_wire_pull_saved_project_dxf(
            saved_path, output, expected_source_sha256=cover_receipt.source_sha256,
            overwrite=True,
        )
    assert old_files == {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in output.iterdir() if path.is_file()
    }

    withdrawn = api.edit_wire_pull_head_tail_flat_cover_source(
        opened, expected_snapshot=opened, identity=identity, enabled=False,
    )
    assert withdrawn == base
    write_project(saved_path, {"schema": PROJECT_SCHEMA, "snapshot": withdrawn})
    reopened_base = read_project(saved_path)["snapshot"]
    assert reopened_base == base
    restored = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(
        input_snapshot=reopened_base,
    )).geometry
    assert tuple(part.part_key for part in restored.parts) == ("box_body", "head", "tail", "lid")
    for key in ("box_body", "head", "tail", "lid"):
        assert restored.part(key) == base_geometry.part(key)
    assert saved_path.read_bytes() != original_saved_bytes
