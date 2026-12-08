"""Detached fixed-band physical cut checks for #3508 head/tail sources."""
from copy import deepcopy
from hashlib import sha256

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from tests._issue3508_head_tail_fastener_test_support import (
    _resign_v17_record, _saved_v17_band,
)


@pytest.mark.parametrize("side", ("head", "tail"))
def test_head_tail_fastener_band_cut_builds_real_paired_cutting_and_closed_solids(
        tmp_path, side):
    from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from ae_engine.cabinet_types.wire_pull_saved_export import _volume
    from ae_engine.sheetmetal_feature_surface import _feature_footprint

    snapshot, saved_path = _saved_v17_band(tmp_path, side, opening=True)
    before_bytes = saved_path.read_bytes()
    before_hash = sha256(before_bytes).hexdigest()
    before_snapshot = deepcopy(snapshot)
    proposal, cover_check, band_check = api.project_wire_pull_head_tail_fastener_band_check(
        snapshot,
    )

    result = api.resolve_wire_pull_head_tail_fastener_band_cut_check(snapshot)

    source_geometry = cover_check.geometry
    geometry = result.geometry
    host_key = side
    cover_key = f"{side}_flat_cover"
    original_host = source_geometry.part(host_key)
    cut_host = geometry.part(host_key)
    original_cover = source_geometry.part(cover_key)
    cut_cover = geometry.part(cover_key)
    host_face = original_host.mounting_faces[0]
    normal_y = 1. if side == "head" else -1.
    assert result.warning_code == "WIRE_PULL_HEAD_TAIL_FASTENER_CUT_CHECK_ONLY"
    assert result.source_sha256 == band_check.source_sha256
    assert result.check_record_sha256 == snapshot["wire_pull_standard"][
        "head_tail_fastener_band_check"]["record_sha256"]
    assert result.identity == (side, "outer")
    assert result.band_id == band_check.band_id
    assert result.overlay_joint == band_check.joint
    assert tuple(part.part_key for part in geometry.parts) == tuple(
        part.part_key for part in source_geometry.parts
    )
    assert geometry.joints == source_geometry.joints
    assert result.outside_bounds == cover_check.outside_bounds
    assert snapshot == before_snapshot
    assert sha256(saved_path.read_bytes()).hexdigest() == before_hash
    receipt = api.inspect_wire_pull_saved_export(
        saved_path, expected_snapshot=snapshot,
    )
    assert receipt.manufacturing_blocker == (
        "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
    )

    assert len(result.pairs) == len(band_check.host_centers_uv) == 2
    assert tuple(pair.slot_rotation_deg for pair in result.pairs) == (0, 90)
    assert tuple(pair.host_center_world for pair in result.pairs) == band_check.host_centers_world
    assert tuple(pair.cover_center_world for pair in result.pairs) == band_check.cover_centers_world
    normal_y = 1. if side == "head" else -1.
    for index, pair in enumerate(result.pairs):
        assert pair.group_id == f"fixed:{side}_flat_cover:{band_check.band_id}:{index}"
        assert pair.host_feature.layer == pair.cover_feature.layer == "CUTTING"
        assert pair.host_feature.source_type == pair.cover_feature.source_type == "WIRE_PULL_FIXED"
        assert pair.host_feature.diameter == pytest.approx(5.3)
        assert pair.host_feature.offset.x == pytest.approx(band_check.host_centers_uv[index][0])
        assert pair.host_feature.offset.y == pytest.approx(band_check.host_centers_uv[index][1])
        assert pair.cover_feature.offset.x == pytest.approx(band_check.cover_centers_uv[index][0])
        assert pair.cover_feature.offset.y == pytest.approx(band_check.cover_centers_uv[index][1])
        assert pair.cover_feature.rotation_deg in (0, 90)
        slot = _feature_footprint(pair.cover_feature, 0., 0.)
        assert tuple(sorted((slot.bounds[2]-slot.bounds[0],
                             slot.bounds[3]-slot.bounds[1]))) == pytest.approx((9., 13.))
        assert pair.cover_center_world[0] == pytest.approx(pair.host_center_world[0])
        assert pair.cover_center_world[2] == pytest.approx(pair.host_center_world[2])
        assert pair.cover_center_world[1] - pair.host_center_world[1] == pytest.approx(
            normal_y * proposal.spec.thickness,
        )
        assert pair.world_axis == (0., normal_y, 0.)

    host_shapes = tuple(_feature_footprint(pair.host_feature, 0., 0.)
                        for pair in result.pairs)
    cover_shapes = tuple(_feature_footprint(pair.cover_feature, 0., 0.)
                         for pair in result.pairs)
    from shapely.ops import unary_union
    for old, new, shapes in (
            (original_host, cut_host, host_shapes),
            (original_cover, cut_cover, cover_shapes)):
        removed = old.render_data.material.difference(new.render_data.material)
        assert removed.symmetric_difference(unary_union(shapes)).area == pytest.approx(0., abs=1e-6)
        assert old.render_data.material.covers(new.render_data.material)
        assert old.render_data.material.exterior.equals(new.render_data.material.exterior)
        assert old.mounting_faces == new.mounting_faces
        assert diagnose_world_mesh_triangle_edge_incidence(
            new.formed_world_triangles,
        ).edges_manifold_closed
        delta = _volume(old.formed_world_triangles) - _volume(new.formed_world_triangles)
        expected = (old.render_data.material.area - new.render_data.material.area) * proposal.spec.thickness
        assert delta == pytest.approx(expected, rel=1e-10, abs=1e-6)
        assert delta > 0.

    # Head/tail are folded parts and their formed returns extend farther than
    # one sheet thickness.  Measure the host sheet locally around each true
    # hole center rather than treating the whole assembly envelope as a flat
    # panel.
    for pair in result.pairs:
        local_host_signed_depths = tuple(
            normal_y * (point[1] - host_face.world_origin[1])
            for triangle in cut_host.formed_world_triangles for point in triangle
            if (abs(point[0] - pair.host_center_world[0]) <= 8.
                and abs(point[2] - pair.host_center_world[2]) <= 8.)
        )
        assert local_host_signed_depths
        assert min(local_host_signed_depths) == pytest.approx(-proposal.spec.thickness)
        assert max(local_host_signed_depths) == pytest.approx(0.)
    cover_signed_depths = tuple(
        normal_y * (point[1] - host_face.world_origin[1])
        for triangle in cut_cover.formed_world_triangles for point in triangle
    )
    assert min(cover_signed_depths) == pytest.approx(0.)
    assert max(cover_signed_depths) == pytest.approx(proposal.spec.thickness)

    # Existing opening, BEND, manual CUTTING and MARKING sources remain byte-for-byte
    # in the host scene; only the new paired features are appended.
    assert tuple(cut_host.render_data.scene.primitives[:len(original_host.render_data.scene.primitives)]) == tuple(
        original_host.render_data.scene.primitives
    )
    assert tuple(p for p in cut_host.render_data.scene.primitives
                 if p.layer == "BEND") == tuple(p for p in original_host.render_data.scene.primitives
                                                  if p.layer == "BEND")
    assert any(p.layer == "CUTTING" and getattr(p, "source_type", None) == "MANUAL_body"
               for p in source_geometry.part("box_body").render_data.scene.primitives)
    assert any(p.layer == "MARKING" and getattr(p, "source_type", None) == "MANUAL_body"
               for p in source_geometry.part("box_body").render_data.scene.primitives)
    assert any(p.layer == "BEND" for p in source_geometry.part("box_body").render_data.scene.primitives)
    assert tuple(p.layer for p in cut_cover.render_data.scene.primitives) == (
        "CUTTING", "CUTTING", "CUTTING",
    )
    assert len(tuple(p for p in cut_host.render_data.scene.primitives
                     if getattr(p, "source_type", None) == "WIRE_PULL_FIXED")) == 2
    assert proposal.spec.thickness == 3.
    assert geometry.part("box_body").render_data.scene.primitives == source_geometry.part(
        "box_body",
    ).render_data.scene.primitives


def test_head_tail_fastener_band_cut_rejects_wrong_face_joint_and_material(
        tmp_path):
    snapshot, _path = _saved_v17_band(tmp_path, "head", opening=True)
    wrong_face = _resign_v17_record(snapshot, identity=["box_body", "rear"])
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_BAND_FACE_REQUIRED"):
        api.resolve_wire_pull_head_tail_fastener_band_cut_check(wrong_face)

    wrong_joint = _resign_v17_record(snapshot, overlay_joint_sha256="0" * 64)
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_BAND_OVERLAY_JOINT_CHANGED"):
        api.resolve_wire_pull_head_tail_fastener_band_cut_check(wrong_joint)

    opening_conflict = _resign_v17_record(
        snapshot,
        band_polygon_uv=[[80., 80.], [170., 80.], [170., 105.], [80., 105.]],
        centerline_uv=[[100., 90.], [155., 90.]],
    )
    with pytest.raises(ValueError, match="EXISTING_CUTTING_CONFLICT:head"):
        api.resolve_wire_pull_head_tail_fastener_band_cut_check(opening_conflict)

    unmaterialed = _resign_v17_record(
        snapshot,
        band_polygon_uv=[[700., 115.], [780., 115.], [780., 145.], [700., 145.]],
        centerline_uv=[[710., 130.], [765., 130.]],
    )
    with pytest.raises(ValueError, match="BAND_MATERIAL_OR_OPENING_CONFLICT"):
        api.resolve_wire_pull_head_tail_fastener_band_cut_check(unmaterialed)


def test_topology_detached_feature_additions_are_limited_to_fixed_endcap_circles():
    from ae_engine.cabinet_types.wire_pull_holes import _confirmed_renders
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2

    spec = WirePullBoxSpec(637., 411., 223., 3.)
    proposal = api.propose_wire_pull_holes(spec)
    arbitrary = tuple(CircleFeature(
        5.3, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(100. + index, 130.),
        layer="CHECK",
    ) for index in range(2))

    with pytest.raises(ValueError, match="WIRE_PULL_ENDCAP_DETACHED_FEATURE_SOURCE_INVALID"):
        _confirmed_renders(spec, proposal, physical_feature_additions={"head": arbitrary})


@pytest.mark.parametrize("side", ("head", "tail"))
def test_head_tail_fastener_band_cut_uses_existing_span_rule_for_three_pairs(
        tmp_path, side):
    from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from ae_engine.cabinet_types.wire_pull_saved_export import _volume
    from ae_engine.sheetmetal_feature_surface import _feature_footprint

    band = ((15.1, 115.), (639.9, 115.), (639.9, 145.), (15.1, 145.))
    line = ((22., 130.), (633., 130.))
    snapshot, saved_path = _saved_v17_band(
        tmp_path, side, opening=True,
        band_polygon_uv=band, centerline_uv=line,
    )
    saved_before = saved_path.read_bytes()
    proposal, cover_check, band_check = api.project_wire_pull_head_tail_fastener_band_check(
        snapshot,
    )
    result = api.resolve_wire_pull_head_tail_fastener_band_cut_check(snapshot)

    # The existing source pitch rule yields two divisions and three centres
    # for this 611 mm explicit band; the detached physical owner follows it.
    assert band_check.pitch_mm == pytest.approx(305.5)
    assert band_check.host_centers_uv == ((22., 130.), (327.5, 130.), (633., 130.))
    assert len(result.pairs) == len(band_check.host_centers_uv) == 3
    assert tuple(pair.slot_rotation_deg for pair in result.pairs) == (0, 90, 0)
    assert len(tuple(p for p in result.geometry.part(side).render_data.scene.primitives
                     if getattr(p, "source_type", None) == "WIRE_PULL_FIXED")) == 3
    assert len(tuple(p for p in result.geometry.part(f"{side}_flat_cover").render_data.scene.primitives
                     if p.layer == "CUTTING")) == 4  # structural outline plus three slots

    for part_key in (side, f"{side}_flat_cover"):
        old = cover_check.geometry.part(part_key)
        new = result.geometry.part(part_key)
        delta = _volume(old.formed_world_triangles) - _volume(new.formed_world_triangles)
        removed_area = old.render_data.material.area - new.render_data.material.area
        assert delta == pytest.approx(removed_area * proposal.spec.thickness,
                                      rel=1e-10, abs=1e-6)
        assert diagnose_world_mesh_triangle_edge_incidence(
            new.formed_world_triangles,
        ).edges_manifold_closed
    assert api.inspect_wire_pull_saved_export(
        saved_path, expected_snapshot=snapshot,
    ).manufacturing_blocker == "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
    assert saved_path.read_bytes() == saved_before
