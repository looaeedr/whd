"""Source-only persistence and replay of head/tail fastener-band CHECK."""
from copy import deepcopy
import json
from hashlib import sha256

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_head_tail_fastener_band_check import _saved_v16_cover, _request
from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest


@pytest.mark.parametrize("side", ("head", "tail"))
def test_confirmed_head_tail_band_saves_and_replays_only_source_inputs(tmp_path, side):
    installed, source_path, source_digest, joint = _saved_v16_cover(
        tmp_path, side, opening=True,
    )
    before = source_path.read_bytes()
    expected = _request(source_path, source_digest, side, joint)
    old_v16_receipt = api.inspect_wire_pull_saved_export(
        source_path, expected_snapshot=installed,
    )
    assert old_v16_receipt.manufacturing_blocker == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY'

    confirmed = api.confirm_wire_pull_head_tail_fastener_band_check_source(
        installed, expected_snapshot=installed, identity=(side, "outer"),
        band_id=f"operator-{side}-band-A",
        band_polygon_uv=((90., 115.), (365., 115.), (365., 145.), (90., 145.)),
        centerline_uv=((100., 130.), (355., 130.)), overlay_joint=joint.to_dict(),
    )
    assert confirmed["wire_pull_standard"]["version"] == 17
    record = confirmed["wire_pull_standard"]["head_tail_fastener_band_check"]
    assert record["form"] == "explicit_fastener_band_check"
    assert record["base_sha256"] == _digest(installed)
    assert record["identity"] == [side, "outer"]
    assert record["overlay_joint_sha256"] == _digest(joint.to_dict())
    assert record["band_id"] == f"operator-{side}-band-A"
    assert record["band_polygon_uv"] == [[90., 115.], [365., 115.],
                                           [365., 145.], [90., 145.]]
    assert record["centerline_uv"] == [[100., 130.], [355., 130.]]
    assert set(record) == {
        "base_sha256", "identity", "overlay_joint_sha256", "form", "band_id",
        "band_polygon_uv", "centerline_uv", "record_sha256",
    }
    assert not any("mesh" in key.lower() or "scene" in key.lower()
                   for key in record)
    assert source_path.read_bytes() == before

    saved_path = tmp_path / f"{side}-v17.p6fold"
    write_project(saved_path, {"schema": PROJECT_SCHEMA, "snapshot": confirmed})
    reopened = read_project(saved_path)["snapshot"]
    assert reopened == confirmed
    proposal, cover_check, replayed = api.project_wire_pull_head_tail_fastener_band_check(
        reopened,
    )
    assert replayed.warning_code == "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
    assert replayed.source_sha256 == record["base_sha256"]
    assert replayed.identity == expected.identity
    assert replayed.joint.to_dict() == expected.joint.to_dict()
    assert replayed.band_id == expected.band_id
    assert replayed.band_polygon_uv == expected.band_polygon_uv
    assert replayed.centerline_uv == expected.centerline_uv
    assert replayed.host_centers_uv == expected.host_centers_uv
    assert replayed.cover_centers_uv == expected.cover_centers_uv
    assert replayed.host_centers_world == expected.host_centers_world
    assert replayed.cover_centers_world == expected.cover_centers_world
    assert replayed.host_scene == expected.host_scene
    assert replayed.cover_scene == expected.cover_scene
    assert proposal.spec.thickness == 3.
    assert tuple(part.part_key for part in cover_check.geometry.parts) == (
        "box_body", "head", "tail", "lid", f"{side}_flat_cover",
    )
    assert api.restore_wire_pull_project_snapshot(reopened)[0] == proposal

    resolved = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=reopened),
    )
    assert "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY" in resolved.diagnostics.warnings
    receipt = api.inspect_wire_pull_saved_export(saved_path, expected_snapshot=reopened)
    assert receipt.manufacturing_blocker == "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
    assert receipt.part_keys == tuple(part.part_key for part in cover_check.geometry.parts)

    # Save/Open revalidates the CHECK, but it never admits this source to DXF.
    old_output = tmp_path / f"{side}-old-dxf"
    old_output.mkdir()
    sentinel = old_output / "unchanged.dxf"
    sentinel.write_bytes(b"old production output")
    old_state = (sentinel.read_bytes(), sentinel.stat().st_mtime_ns)
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"):
        api.save_wire_pull_saved_project_dxf(
            saved_path, old_output, expected_source_sha256=receipt.source_sha256,
        )
    assert (sentinel.read_bytes(), sentinel.stat().st_mtime_ns) == old_state
    assert source_path.read_bytes() == before


def test_head_tail_band_confirm_rejects_source_identity_and_joint_drift(tmp_path):
    installed, _path, _digest_value, joint = _saved_v16_cover(tmp_path, "head")
    inputs = {
        "expected_snapshot": installed,
        "identity": ("head", "outer"),
        "band_id": "operator-head-band-A",
        "band_polygon_uv": ((90., 115.), (365., 115.), (365., 145.), (90., 145.)),
        "centerline_uv": ((100., 130.), (355., 130.)),
        "overlay_joint": joint.to_dict(),
    }
    drifted = deepcopy(installed)
    drifted["wire_pull_standard"]["head_tail_flat_cover"]["identity"] = ["tail", "outer"]
    with pytest.raises(ValueError):
        api.confirm_wire_pull_head_tail_fastener_band_check_source(
            drifted, **inputs,
        )

    changed_expected = deepcopy(installed)
    changed_expected["wire_pull_standard"]["head_tail_flat_cover"]["form"] = "not-flat"
    with pytest.raises(ValueError, match="WIRE_PULL_PROJECT_SOURCE_CHANGED"):
        api.confirm_wire_pull_head_tail_fastener_band_check_source(
            installed, **{**inputs, "expected_snapshot": changed_expected},
        )

    wrong_joint = deepcopy(joint.to_dict())
    wrong_joint["target_region"] = "tail:outer"
    with pytest.raises(ValueError, match="OVERLAY_JOINT_CHANGED"):
        api.confirm_wire_pull_head_tail_fastener_band_check_source(
            installed, **{**inputs, "overlay_joint": wrong_joint},
        )


def test_head_tail_band_open_rejects_resigned_unknown_form(tmp_path):
    installed, _path, _digest_value, joint = _saved_v16_cover(tmp_path, "tail")
    confirmed = api.confirm_wire_pull_head_tail_fastener_band_check_source(
        installed, expected_snapshot=installed, identity=("tail", "outer"),
        band_id="operator-tail-band-A",
        band_polygon_uv=((90., 115.), (365., 115.), (365., 145.), (90., 145.)),
        centerline_uv=((100., 130.), (355., 130.)), overlay_joint=joint.to_dict(),
    )
    corrupted = deepcopy(confirmed)
    row = corrupted["wire_pull_standard"]["head_tail_fastener_band_check"]
    row["form"] = "unrecognized_operator_record"
    row["record_sha256"] = _digest({key: value for key, value in row.items()
                                     if key != "record_sha256"})
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_BAND_FORM_UNSUPPORTED"):
        api.project_wire_pull_head_tail_fastener_band_check(corrupted)


def test_head_tail_band_rejects_float_version_on_read_write_and_inspect(tmp_path):
    side = "tail"
    installed, _source_path, _source_digest, joint = _saved_v16_cover(
        tmp_path, side, opening=True,
    )
    confirmed = api.confirm_wire_pull_head_tail_fastener_band_check_source(
        installed, expected_snapshot=installed, identity=(side, "outer"),
        band_id="operator-tail-band-A",
        band_polygon_uv=((90., 115.), (365., 115.), (365., 145.), (90., 145.)),
        centerline_uv=((100., 130.), (355., 130.)), overlay_joint=joint.to_dict(),
    )
    valid_path = tmp_path / "valid-v17.p6fold"
    write_project(valid_path, {"schema": PROJECT_SCHEMA, "snapshot": confirmed})
    valid_bytes = valid_path.read_bytes()
    valid_mtime = valid_path.stat().st_mtime_ns
    assert type(read_project(valid_path)["snapshot"]["wire_pull_standard"]["version"]) is int

    raw_payload = json.loads(valid_bytes.decode("utf-8"))
    raw_payload["snapshot"]["wire_pull_standard"]["version"] = 17.0
    malformed_bytes = json.dumps(
        raw_payload, ensure_ascii=False, indent=2,
    ).encode("utf-8")
    malformed_path = tmp_path / "fractional-v17.p6fold"
    malformed_path.write_bytes(malformed_bytes)
    malformed_mtime = malformed_path.stat().st_mtime_ns

    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_BAND_PROJECT_REQUIRED"):
        read_project(malformed_path)
    assert malformed_path.read_bytes() == malformed_bytes
    assert malformed_path.stat().st_mtime_ns == malformed_mtime

    malformed_snapshot = deepcopy(confirmed)
    malformed_snapshot["wire_pull_standard"]["version"] = 17.0
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_BAND_PROJECT_REQUIRED"):
        write_project(valid_path, {
            "schema": PROJECT_SCHEMA, "snapshot": malformed_snapshot,
        })
    assert valid_path.read_bytes() == valid_bytes
    assert valid_path.stat().st_mtime_ns == valid_mtime

    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_BAND_PROJECT_REQUIRED"):
        api.inspect_wire_pull_saved_export(malformed_path)
    assert malformed_path.read_bytes() == malformed_bytes
    assert malformed_path.stat().st_mtime_ns == malformed_mtime
