"""Detached fixed-band CHECK on the real saved v16 head/tail cover source."""
from dataclasses import replace
from hashlib import sha256

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_drawing import CirclePrimitive
from phase6_project_file import PROJECT_SCHEMA, write_project


def _saved_v16_cover(tmp_path, side, *, opening=False):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    if opening:
        edit = api.set_wire_pull_head_opening if side == "head" else api.set_wire_pull_tail_opening
        proposal = edit(proposal, flat_bounds=(90., 70., 150., 110.))
    base = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
    installed = api.edit_wire_pull_head_tail_flat_cover_source(
        base, expected_snapshot=base, identity=(side, "outer"), enabled=True,
    )
    path = write_project(tmp_path / f"{side}-v16.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": installed,
    })
    digest = sha256(path.read_bytes()).hexdigest()
    _, cover_check = api.project_wire_pull_head_tail_flat_cover_source(installed)
    joint = cover_check.geometry.joints[-1]
    return installed, path, digest, joint


def _request(path, digest, side, joint, *, band=None, line=None):
    return api.preview_wire_pull_head_tail_fastener_band_check(
        path, expected_source_sha256=digest, identity=(side, "outer"),
        band_id=f"operator-{side}-band-A",
        band_polygon_uv=band or ((90., 115.), (365., 115.), (365., 145.), (90., 145.)),
        centerline_uv=line or ((100., 130.), (355., 130.)),
        overlay_joint=joint.to_dict() if hasattr(joint, "to_dict") else joint,
    )


def _assert_read_only_check(path, before_bytes):
    assert path.read_bytes() == before_bytes
    assert tuple(path.parent.iterdir()) == (path,)


@pytest.mark.parametrize("side", ("head", "tail"))
def test_head_tail_fastener_band_check_uses_saved_v16_overlay_and_real_skins(
        tmp_path, side):
    installed, path, digest, joint = _saved_v16_cover(tmp_path, side, opening=True)
    before = path.read_bytes()

    result = _request(path, digest, side, joint)

    assert result.warning_code == "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
    assert result.source_sha256 == digest
    assert result.identity == (side, "outer")
    assert result.joint.to_dict() == joint.to_dict()
    assert result.band_id == f"operator-{side}-band-A"
    assert result.pitch_mm == pytest.approx(255.)
    assert result.host_centers_uv == ((100., 130.), (355., 130.))
    host_check_centers = tuple(
        primitive.center for primitive in result.host_scene.primitives
        if isinstance(primitive, CirclePrimitive)
    )
    cover_check_centers = tuple(
        primitive.center for primitive in result.cover_scene.primitives
        if isinstance(primitive, CirclePrimitive)
    )
    assert result.host_centers_uv == tuple((point.x, point.y)
                                           for point in host_check_centers)
    assert result.cover_centers_uv == tuple((point.x, point.y)
                                            for point in cover_check_centers)
    assert len(result.host_centers_world) == len(result.cover_centers_world) == 2
    for host_center, cover_center in zip(result.host_centers_world,
                                         result.cover_centers_world):
        assert host_center[0] == pytest.approx(cover_center[0])
        assert host_center[2] == pytest.approx(cover_center[2])
        assert abs(cover_center[1] - host_center[1]) == pytest.approx(3.)
    assert {primitive.layer for primitive in result.host_scene.primitives} == {"CHECK"}
    assert {primitive.layer for primitive in result.cover_scene.primitives} == {"CHECK"}
    assert installed["wire_pull_standard"]["version"] == 16
    _assert_read_only_check(path, before)


def test_head_tail_fastener_band_rejects_opening_material_gap(tmp_path):
    _, path, digest, joint = _saved_v16_cover(tmp_path, "head", opening=True)
    # The same saved opening is present in the Engine CUTTING scene and
    # removes the opening boundary from the actual material skin; either
    # fail-closed witness may be the first applicable one.
    with pytest.raises(ValueError, match="EXISTING_CUTTING_CONFLICT:head"):
        _request(path, digest, "head", joint,
                 band=((80., 80.), (170., 80.), (170., 105.), (80., 105.)),
                 line=((100., 90.), (155., 90.)))


def test_head_tail_fastener_band_rejects_fold_line_and_unmaterialed_band(tmp_path):
    _, path, digest, joint = _saved_v16_cover(tmp_path, "tail")
    with pytest.raises(ValueError, match="BEND_CONFLICT:tail"):
        _request(path, digest, "tail", joint,
                 band=((90., 15.), (365., 15.), (365., 35.), (90., 35.)),
                 line=((100., 17.5), (355., 17.5)))
    with pytest.raises(ValueError, match="BAND_MATERIAL_OR_OPENING_CONFLICT"):
        _request(path, digest, "tail", joint,
                 band=((700., 115.), (780., 115.), (780., 145.), (700., 145.)),
                 line=((710., 130.), (765., 130.)))


def test_head_tail_fastener_band_rejects_wrong_joint_identity_and_expired_sha(tmp_path):
    _, path, digest, joint = _saved_v16_cover(tmp_path, "head")
    wrong_joint = replace(joint, target_region="tail:outer")
    with pytest.raises(ValueError, match="OVERLAY_JOINT_CHANGED"):
        _request(path, digest, "head", wrong_joint)
    with pytest.raises(ValueError, match="WIRE_PULL_SAVED_SOURCE_CHANGED"):
        _request(path, "0" * 64, "head", joint)
    with pytest.raises(ValueError, match="FACE_REQUIRED"):
        api.preview_wire_pull_head_tail_fastener_band_check(
            path, expected_source_sha256=digest, identity=("box_body", "rear"),
            band_id="operator-band", band_polygon_uv=((1, 1), (5, 1), (5, 5)),
            centerline_uv=((2, 2), (4, 2)), overlay_joint=joint.to_dict(),
        )


@pytest.mark.parametrize("side", ("head", "tail"))
def test_head_tail_fastener_band_requires_saved_cover_overlay_not_other_joint(
        tmp_path, side):
    installed, path, digest, _ = _saved_v16_cover(tmp_path, side)
    _, cover_check = api.project_wire_pull_head_tail_flat_cover_source(installed)
    unrelated = next(row for row in cover_check.geometry.joints
                     if row.joint_id == f"{side}:insert")
    before = path.read_bytes()

    with pytest.raises(ValueError, match="OVERLAY_JOINT_CHANGED"):
        _request(path, digest, side, unrelated)

    _assert_read_only_check(path, before)


def test_head_tail_fastener_band_rejects_overlapping_holes_and_slots(tmp_path):
    _, path, digest, joint = _saved_v16_cover(tmp_path, "head")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="HOST_HOLE_OVERLAP:head"):
        _request(path, digest, "head", joint, line=((100., 130.), (101., 130.)))
    _assert_read_only_check(path, before)


def test_head_tail_fastener_band_rejects_overlapping_cover_slots(tmp_path):
    _, path, digest, joint = _saved_v16_cover(tmp_path, "tail")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="COVER_SLOT_OVERLAP:tail_flat_cover"):
        _request(path, digest, "tail", joint, line=((100., 130.), (110., 130.)))

    _assert_read_only_check(path, before)


def test_head_tail_fastener_band_rejects_touching_cover_slots(tmp_path):
    _, path, digest, joint = _saved_v16_cover(tmp_path, "tail")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="COVER_SLOT_OVERLAP:tail_flat_cover"):
        _request(path, digest, "tail", joint, line=((100., 130.), (111., 130.)))
    _assert_read_only_check(path, before)


def test_head_tail_fastener_band_accepts_nonoverlapping_nearby_pair(tmp_path):
    _, path, digest, joint = _saved_v16_cover(tmp_path, "tail")
    before = path.read_bytes()

    result = _request(path, digest, "tail", joint,
                      line=((100., 130.), (111.1, 130.)))

    assert result.pitch_mm == pytest.approx(11.1)
    assert result.warning_code == "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
    _assert_read_only_check(path, before)
