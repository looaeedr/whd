"""Non-collected shared source fixtures for #3508 head/tail tests."""
from copy import deepcopy
from hashlib import sha256

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _saved_v16_cover(tmp_path, side, *, opening=False, manual_features=False):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    if manual_features:
        from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
        from ae_engine.sheetmetal_geometry import Vec2

        manual = (
            CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(300., 200.),
                          source_type="MANUAL_body"),
            CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(330., 200.),
                          layer="MARKING", source_type="MANUAL_body"),
        )
        proposal = api.propose_wire_pull_holes(spec, manual=(("box_body", manual),))
    else:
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


def _saved_v17_band(
        tmp_path, side, *, opening=True,
        band_polygon_uv=((90., 115.), (365., 115.), (365., 145.), (90., 145.)),
        centerline_uv=((100., 130.), (355., 130.))):
    installed, _v16_path, _digest, joint = _saved_v16_cover(
        tmp_path, side, opening=opening, manual_features=True,
    )
    confirmed = api.confirm_wire_pull_head_tail_fastener_band_check_source(
        installed, expected_snapshot=installed, identity=(side, "outer"),
        band_id=f"operator-{side}-band-A",
        band_polygon_uv=band_polygon_uv,
        centerline_uv=centerline_uv,
        overlay_joint=joint.to_dict(),
    )
    path = tmp_path / f"{side}-v17-cut-source.p6fold"
    write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": confirmed})
    return read_project(path)["snapshot"], path


def _resign_v17_record(snapshot, **changes):
    from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest

    candidate = deepcopy(snapshot)
    record = candidate["wire_pull_standard"]["head_tail_fastener_band_check"]
    record.update(changes)
    record["record_sha256"] = _digest({
        key: value for key, value in record.items() if key != "record_sha256"
    })
    return candidate


def _saved_v17_head_with_opening_and_original_features(tmp_path):
    v16, _path, _digest_value, joint = _saved_v16_cover(
        tmp_path, "head", opening=True, manual_features=True,
    )
    v17 = api.confirm_wire_pull_head_tail_fastener_band_check_source(
        v16, expected_snapshot=v16, identity=("head", "outer"),
        band_id="operator-head-band-A",
        band_polygon_uv=((90., 115.), (365., 115.), (365., 145.), (90., 145.)),
        centerline_uv=((100., 130.), (355., 130.)), overlay_joint=joint.to_dict(),
    )
    path = tmp_path / "head-v17-source.p6fold"
    write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": v17})
    return read_project(path)["snapshot"], path, joint


def _trace_v18_same_call_replay(monkeypatch):
    """Count real source/cut owners without substituting their answers."""
    from collections import Counter
    from ae_engine.cabinet_types import wire_pull_head_tail_fastener_cut as cut
    from ae_engine.cabinet_types import wire_pull_head_tail_fastener_project as source
    from ae_engine.cabinet_types import (
        wire_pull_head_tail_fastener_manufacturing_project as manufacturing,
    )

    calls = Counter()

    def trace(original, key):
        def observed(*args, **kwargs):
            calls[key] += 1
            return original(*args, **kwargs)
        return observed

    validated = trace(source.validate, "v17_validate")
    replayed = trace(cut._resolve_replayed_cut, "physical_cut")
    monkeypatch.setattr(source, "validate", validated)
    monkeypatch.setattr(manufacturing, "validate_v17", validated)
    monkeypatch.setattr(cut, "_resolve_replayed_cut", replayed)
    if hasattr(manufacturing, "_resolve_replayed_cut"):
        monkeypatch.setattr(manufacturing, "_resolve_replayed_cut", replayed)
    return calls
