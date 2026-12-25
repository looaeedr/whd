"""Formal v18 head fastener source Engine acceptance nodes for #3508."""
from copy import deepcopy

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests._issue3508_head_tail_fastener_test_support import (
    _saved_v17_band,
    _trace_v18_same_call_replay,
)


def test_tail_fastener_manufacturing_confirmation_saves_and_exports_one_composed_dxf(tmp_path, monkeypatch):
    from hashlib import sha256
    import ezdxf
    from ae_engine.cabinet_types.wire_pull_head_tail_fastener_manufacturing_project import TAIL_RECORD as RECORD
    from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest

    v17, _source_path = _saved_v17_band(tmp_path, "tail")
    joint = api.project_wire_pull_head_tail_fastener_band_check(v17)[2].joint
    old_v17_record = deepcopy(v17["wire_pull_standard"]["head_tail_fastener_band_check"])
    calls = _trace_v18_same_call_replay(monkeypatch)
    confirmed = api.confirm_wire_pull_tail_fastener_manufacturing_source(
        v17, expected_snapshot=v17, identity=("tail", "outer"),
        overlay_joint=joint.to_dict(), confirmed=True,
    )
    assert calls == {"v17_validate": 1, "physical_cut": 1}
    assert confirmed["wire_pull_standard"]["version"] == 18
    assert confirmed["wire_pull_standard"]["head_tail_fastener_band_check"] == old_v17_record
    row = confirmed["wire_pull_standard"][RECORD]
    assert row["base_sha256"] == _digest(v17)
    assert row["check_record_sha256"] == old_v17_record["record_sha256"]
    assert row["identity"] == row["host_identity"] == ["tail", "outer"]
    assert row["cover_identity"] == ["tail_flat_cover", "outer"]
    assert row["overlay_identity"] == ["tail_flat_cover", "inner"]
    assert row["overlay_joint"] == joint.to_dict()
    assert row["form"] == "confirmed_tail_overlay_pair_cut_v1"
    assert row["record_sha256"] == _digest({key: value for key, value in row.items()
                                             if key != "record_sha256"})
    assert len(row["cutting_sources"]) == 2
    assert not any("mesh" in key.lower() or "scene" in key.lower() for key in row)

    project = tmp_path / "head-v18-formal-source.p6fold"
    write_project(project, {"schema": PROJECT_SCHEMA, "snapshot": confirmed})
    saved_bytes = project.read_bytes()
    saved_digest = sha256(saved_bytes).hexdigest()
    reopened = read_project(project)["snapshot"]
    assert reopened == confirmed
    calls.clear()
    proposal, renders = api.restore_wire_pull_project_snapshot(reopened)
    assert calls == {"v17_validate": 1, "physical_cut": 1}
    assert proposal.spec.thickness == 3.
    assert tuple(key for key, _render in renders) == (
        "box_body", "head", "tail", "lid", "tail_flat_cover",
    )
    assert all(render.scene.primitives for _key, render in renders)
    _base_proposal, base_renders = api.restore_wire_pull_project_snapshot(v17)
    base_by_key = dict(base_renders)
    restored_by_key = dict(renders)
    for key in ("box_body", "head", "tail", "lid"):
        original_process = tuple(
            primitive for primitive in base_by_key[key].scene.primitives
            if primitive.layer in ("CUTTING", "BEND", "MARKING", "BLIND_HOLE")
        )
        assert all(primitive in restored_by_key[key].scene.primitives
                   for primitive in original_process)
    resolved = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=reopened),
    )
    assert not resolved.diagnostics.warnings
    receipt = api.inspect_wire_pull_saved_export(project, expected_snapshot=reopened)
    assert receipt.manufacturing_blocker is None
    assert receipt.composed_output is True
    assert receipt.part_keys == tuple(key for key, _render in renders)

    output = tmp_path / "head-v18-composed.dxf"
    split_output = tmp_path / "head-v18-split-output"
    split_output.mkdir()
    split_sentinel = split_output / "preserve.dxf"
    split_sentinel.write_bytes(b"composed-only source")
    split_old_state = (split_sentinel.read_bytes(), split_sentinel.stat().st_mtime_ns)
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_COMPOSED_DXF_REQUIRED"):
        api.save_wire_pull_saved_project_dxf(
            project, split_output, overwrite=True,
            expected_source_sha256=receipt.source_sha256,
        )
    assert (split_sentinel.read_bytes(), split_sentinel.stat().st_mtime_ns) == split_old_state
    result = api.save_wire_pull_saved_project_composed_dxf(
        project, output, expected_source_sha256=receipt.source_sha256,
    )
    assert result.path == str(output)
    assert len(result.sheets) == len(renders)
    doc = ezdxf.readfile(output)
    assert doc.header["$INSUNITS"] == 4
    audit = doc.audit()
    assert not audit.errors
    entities = tuple(doc.modelspace())
    assert {entity.dxf.layer.upper() for entity in entities} >= {
        "CUTTING", "BEND", "MARKING",
    }
    assert sum(entity.dxftype() == "CIRCLE" and entity.dxf.layer.upper() == "CUTTING"
               for entity in entities) >= 2
    assert sha256(project.read_bytes()).hexdigest() == saved_digest
    print("v18 head Save/Open and atomic composed DXF: 5 source rows, mm, audit 0", flush=True)


def test_tail_fastener_manufacturing_confirmation_is_explicit_and_fail_closed(tmp_path):
    from copy import deepcopy
    from hashlib import sha256
    from ae_engine.cabinet_types.wire_pull_head_tail_fastener_manufacturing_project import TAIL_RECORD as RECORD
    from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest

    v17, path = _saved_v17_band(tmp_path, "tail")
    joint = api.project_wire_pull_head_tail_fastener_band_check(v17)[2].joint
    before = path.read_bytes()
    wrong_joint = next(
        row for row in api.project_wire_pull_head_tail_fastener_band_check(v17)[1].geometry.joints
        if row.joint_id == "tail:insert"
    )
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_JOINT_CHANGED"):
        api.confirm_wire_pull_tail_fastener_manufacturing_source(
            v17, expected_snapshot=v17, identity=("tail", "outer"),
            overlay_joint=wrong_joint, confirmed=True,
        )
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_CONFIRMATION_REQUIRED"):
        api.confirm_wire_pull_tail_fastener_manufacturing_source(
            v17, expected_snapshot=v17, identity=("tail", "outer"),
            overlay_joint=joint.to_dict(), confirmed=False,
        )
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_V17_SOURCE_REQUIRED"):
        api.confirm_wire_pull_tail_fastener_manufacturing_source(
            v17, expected_snapshot=v17, identity=("head", "outer"),
            overlay_joint=joint.to_dict(), confirmed=True,
        )
    assert path.read_bytes() == before

    confirmed = api.confirm_wire_pull_tail_fastener_manufacturing_source(
        v17, expected_snapshot=v17, identity=("tail", "outer"),
        overlay_joint=joint.to_dict(), confirmed=True,
    )
    wrong_saved_joint = deepcopy(confirmed)
    row = wrong_saved_joint["wire_pull_standard"][RECORD]
    row["overlay_joint"]["target_region"] = "head:outer"
    row["record_sha256"] = _digest({key: value for key, value in row.items()
                                     if key != "record_sha256"})
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_JOINT_CHANGED"):
        api.restore_wire_pull_project_snapshot(wrong_saved_joint)

    wrong_features = deepcopy(confirmed)
    row = wrong_features["wire_pull_standard"][RECORD]
    row["cutting_sources"][0]["group_id"] = "foreign-fastener-source"
    row["record_sha256"] = _digest({key: value for key, value in row.items()
                                     if key != "record_sha256"})
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED"):
        api.restore_wire_pull_project_snapshot(wrong_features)

    path18 = tmp_path / "head-v18-drift-test.p6fold"
    write_project(path18, {"schema": PROJECT_SCHEMA, "snapshot": confirmed})
    receipt = api.inspect_wire_pull_saved_export(path18)
    output_dir = tmp_path / "protected-output"
    output_dir.mkdir()
    sentinel = output_dir / "keep.dxf"
    sentinel.write_bytes(b"old formal DXF bytes")
    old_state = (sentinel.read_bytes(), sentinel.stat().st_mtime_ns)
    path18.write_bytes(path18.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="WIRE_PULL_SAVED_SOURCE_CHANGED"):
        api.save_wire_pull_saved_project_composed_dxf(
            path18, tmp_path / "drifted.dxf", expected_source_sha256=receipt.source_sha256,
        )
    with pytest.raises(ValueError, match="WIRE_PULL_SAVED_SOURCE_CHANGED"):
        api.save_wire_pull_saved_project_dxf(
            path18, output_dir, overwrite=True, expected_source_sha256=receipt.source_sha256,
        )
    assert (sentinel.read_bytes(), sentinel.stat().st_mtime_ns) == old_state

    v17_path = tmp_path / "still-check-only-v17.p6fold"
    write_project(v17_path, {"schema": PROJECT_SCHEMA, "snapshot": v17})
    v17_receipt = api.inspect_wire_pull_saved_export(v17_path)
    assert v17_receipt.manufacturing_blocker == "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"):
        api.save_wire_pull_saved_project_dxf(
            v17_path, output_dir, overwrite=True,
            expected_source_sha256=v17_receipt.source_sha256,
        )
    assert (sentinel.read_bytes(), sentinel.stat().st_mtime_ns) == old_state
    print("explicit-only, wrong Joint/CUTTING source, file drift and v17 CHECK-only: fail closed", flush=True)
