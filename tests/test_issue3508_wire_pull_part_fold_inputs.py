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
    assert result.diagnostics.warnings == ()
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


def test_base_fold_edit_cannot_reinterpret_saved_cover_check_or_confirmed_source(tmp_path):
    """The ordinary Fold writer may not silently replace a composed owner."""
    from pathlib import Path
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    import ezdxf
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    from tests._issue3508_head_tail_fastener_test_support import _saved_v16_cover

    check, path, _, joint = _saved_v16_cover(
        tmp_path, "head", opening=True, manual_features=True,
    )
    check = read_project(path)["snapshot"]
    originals = (path.read_bytes(), path.stat().st_mtime_ns)
    receipt = api.inspect_wire_pull_saved_export(path)
    assert receipt.manufacturing_blocker == "WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY"

    def attempt(current):
        proposal, renders = api.restore_wire_pull_project_snapshot(current)
        assert "head_flat_cover" in dict(renders)
        topology = api.resolve_standard_cabinet_topology(proposal.spec)
        rows = list(_operator_rows(_rows(topology, "tail", "X"), proposal.spec.thickness))
        # No-op source validation must retain the entire saved composed record.
        assert api.edit_wire_pull_part_fold_source(current, "tail", "X", rows) == current
        rows[0]["len"] = str(int(rows[0]["len"]) + 3)
        prior = deepcopy(current)
        with pytest.raises(ValueError, match="WIRE_PULL_PART_FOLD_COMPOSED_SOURCE_REQUIRED"):
            api.edit_wire_pull_part_fold_source(current, "tail", "X", rows)
        assert current == prior

    # The single saved CHECK now has its own replay path. It must retain
    # the cover and all original source authority, not fall through to v1.
    from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import validate
    base, old_proposal, old_cover = validate(check)
    bounds = api.project_wire_pull_opening_controls(base)[1]
    rows = list(_operator_rows(_rows(
        api.resolve_standard_cabinet_topology(old_proposal.spec), "tail", "X"
    ), old_proposal.spec.thickness))
    assert api.edit_wire_pull_part_fold_source(check, "tail", "X", rows) == check
    rows[0]["len"] = str(int(rows[0]["len"]) + 3)
    original_snapshot = deepcopy(check)
    candidate = api.edit_wire_pull_part_fold_source(check, "tail", "X", rows,
                                                   opening_bounds=bounds)
    assert candidate["wire_pull_standard"]["version"] == 16
    assert check == original_snapshot
    revised_path = Path(write_project(tmp_path/"revised-cover.p6fold",
        {"schema":PROJECT_SCHEMA, "snapshot":candidate}))
    revised = read_project(revised_path)["snapshot"]
    assert revised == candidate
    new_base, new_proposal, new_cover = validate(revised)
    assert new_proposal.spec.tail_left_material_mm == old_proposal.spec.tail_left_material_mm + 3
    assert new_proposal.manual == old_proposal.manual
    assert api.project_wire_pull_opening_controls(new_base)[1] == bounds
    assert new_cover.identity == old_cover.identity and new_cover.thickness_mm == old_cover.thickness_mm
    assert new_cover.contact_area_mm2 == old_cover.contact_area_mm2 > 0
    assert new_cover.geometry.joints == old_cover.geometry.joints
    assert tuple(p.part_key for p in new_cover.geometry.parts) == tuple(p.part_key for p in old_cover.geometry.parts)
    for key in ("box_body", "head", "lid", "head_flat_cover"):
        assert new_cover.geometry.part(key) == old_cover.geometry.part(key)
    assert new_cover.geometry.part("tail").formed_world_triangles != old_cover.geometry.part("tail").formed_world_triangles
    assert new_cover.geometry.part("tail").render_data.scene != old_cover.geometry.part("tail").render_data.scene
    resolved = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=revised))
    assert resolved.geometry == new_cover.geometry
    assert receipt.manufacturing_blocker in resolved.diagnostics.warnings
    revised_receipt = api.inspect_wire_pull_saved_export(revised_path, expected_snapshot=revised)
    assert revised_receipt.manufacturing_blocker == receipt.manufacturing_blocker
    wrong_bounds = (*bounds[:3], None, bounds[4])
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_FOLD_OPENINGS_CHANGED"):
        api.edit_wire_pull_part_fold_source(check, "tail", "X", rows, opening_bounds=wrong_bounds)
    corrupted = deepcopy(check)
    corrupted["wire_pull_standard"]["head_tail_flat_cover"]["record_sha256"] = "0"*64
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_RECORD_CHANGED"):
        api.edit_wire_pull_part_fold_source(corrupted, "tail", "X", rows)
    assert check == original_snapshot
    assert (path.read_bytes(), path.stat().st_mtime_ns) == originals
    v17 = api.confirm_wire_pull_head_tail_fastener_band_check_source(
        check, expected_snapshot=check, identity=("head", "outer"),
        band_id="operator-head-band-A",
        band_polygon_uv=((90.,115.),(365.,115.),(365.,145.),(90.,145.)),
        centerline_uv=((100.,130.),(355.,130.)), overlay_joint=joint.to_dict(),
    )
    confirmed = api.confirm_wire_pull_head_fastener_manufacturing_source(
        v17, expected_snapshot=v17, identity=("head", "outer"),
        overlay_joint=joint.to_dict(), confirmed=True,
    )
    saved_path = Path(write_project(tmp_path/"confirmed.p6fold",
        {"schema":PROJECT_SCHEMA, "snapshot":confirmed}))
    reopened = read_project(saved_path)["snapshot"]
    assert reopened == confirmed
    saved_original = (saved_path.read_bytes(),saved_path.stat().st_mtime_ns)
    formal = api.inspect_wire_pull_saved_export(saved_path, expected_snapshot=reopened)
    assert formal.manufacturing_blocker is None and formal.composed_output
    def export(name):
        target = tmp_path/name
        result = api.save_wire_pull_saved_project_composed_dxf(
            saved_path, target, expected_source_sha256=formal.source_sha256)
        assert len(result.sheets)==5
        doc=ezdxf.readfile(target)
        assert doc.units==4 and not doc.audit().errors
        return target,Counter((e.dxftype(),e.dxf.layer,tuple(
            (t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)
        )) for e in doc.modelspace())
    previous, tags = export("before.dxf")
    preserved=(previous.read_bytes(),previous.stat().st_mtime_ns)
    attempt(reopened)
    # The independent saved-source writer still sees all five original sheets
    # and identical physical tags; the earlier output is not rewritten.
    _, after=export("after.dxf")
    assert after==tags
    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY"):
        api.save_wire_pull_saved_project_composed_dxf(
            revised_path, previous, expected_source_sha256=revised_receipt.source_sha256, overwrite=True,
        )
    assert (previous.read_bytes(),previous.stat().st_mtime_ns)==preserved
    assert (saved_path.read_bytes(),saved_path.stat().st_mtime_ns)==saved_original
    assert (path.read_bytes(),path.stat().st_mtime_ns)==originals


def test_saved_rear_cover_check_fold_replays_original_opening_and_keeps_writer_blocked(tmp_path):
    """The original rear cover owner, never a new v1 or confirmed v3 source."""
    from pathlib import Path
    import ezdxf
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    from ae_engine.cabinet_types.wire_pull_project import _bare_proposal

    fixtures = Path(__file__).parent / "fixtures"
    source = fixtures / "issue3508_wire_pull_rear_4mm.p6fold"
    paired_path = fixtures / "issue3508_wire_pull_rear_fixed_pairs_v3.p6fold"
    original = read_project(source)["snapshot"]
    prior = deepcopy(original)
    proposal, bounds = api.project_wire_pull_opening_controls(original)
    old = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=original))
    bare = _bare_proposal(proposal)
    topology = api.resolve_standard_cabinet_topology(bare.spec)
    rows = list(_operator_rows(_rows(topology, "head", "X"), proposal.spec.thickness))
    assert api.edit_wire_pull_part_fold_source(original, "head", "X", rows) == original
    rows[0]["len"] = str(int(rows[0]["len"]) + 5)
    candidate = api.edit_wire_pull_part_fold_source(original, "head", "X", rows, opening_bounds=bounds)
    assert original == prior
    assert candidate["wire_pull_standard"]["version"] == 2
    assert candidate["wire_pull_standard"]["rear_flat_cover"] == original["wire_pull_standard"]["rear_flat_cover"]
    path = write_project(tmp_path/"edited.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": candidate})
    reopened = read_project(path)["snapshot"]
    assert reopened == candidate
    changed, new_bounds = api.project_wire_pull_opening_controls(reopened)
    result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=reopened))
    assert new_bounds == bounds
    assert changed.spec.head_left_material_mm == proposal.spec.head_left_material_mm + 5
    for field in ("manual", "options", "overrides", "additions", "removed", "sizes"):
        assert getattr(changed, field) == getattr(proposal, field)
    assert old.geometry.joints == result.geometry.joints
    assert old.diagnostics.warnings == result.diagnostics.warnings
    assert "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED" in result.diagnostics.warnings
    assert tuple(p.part_key for p in old.geometry.parts) == tuple(p.part_key for p in result.geometry.parts)
    for key in ("box_body", "tail", "lid", "rear_flat_cover"):
        assert old.geometry.part(key) == result.geometry.part(key)
    assert old.geometry.part("head").formed_world_triangles != result.geometry.part("head").formed_world_triangles
    # Existing paired formal v3 remains untouched and v2 cannot promote.
    paired = read_project(paired_path)["snapshot"]
    paired_before = deepcopy(paired)
    assert candidate["wire_pull_standard"].get("rear_fixed_holes") is None
    receipt = api.inspect_wire_pull_saved_export(paired_path)
    api.save_wire_pull_saved_project_dxf(paired_path, tmp_path/"existing",
        expected_source_sha256=receipt.source_sha256)
    files = tuple((tmp_path/"existing").glob("*.dxf"))
    assert len(files) == 5
    protected = {f:(f.read_bytes(), f.stat().st_mtime_ns) for f in files}
    for f in files:
        doc=ezdxf.readfile(f)
        assert doc.units==4 and not doc.audit().errors
    blocked = api.inspect_wire_pull_saved_export(path, expected_snapshot=reopened)
    assert blocked.manufacturing_blocker == "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"):
        api.save_wire_pull_saved_project_dxf(path, tmp_path/"existing",
            expected_source_sha256=blocked.source_sha256, overwrite=True)
    assert {f:(f.read_bytes(), f.stat().st_mtime_ns) for f in files} == protected
    assert read_project(paired_path)["snapshot"] == paired_before
    # Same source owner still validates wrong identity and stale opening data.
    corrupt = deepcopy(original); corrupt["wire_pull_standard"]["rear_flat_cover"]["host_face"]="left"
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID"):
        api.edit_wire_pull_part_fold_source(corrupt, "head", "X", rows)
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_COVER_FOLD_OPENINGS_CHANGED"):
        api.edit_wire_pull_part_fold_source(original, "head", "X", rows, opening_bounds=(None,*bounds[1:]))
    assert original == prior


def test_saved_rear_paired_fold_preserves_exact_pairs_and_formal_dxf(tmp_path):
    """A harmless parent Fold edit retains only previously confirmed v3 pairs."""
    from collections import Counter
    from pathlib import Path
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    from ae_engine.cabinet_types.wire_pull_project import _bare_proposal

    fixture=Path(__file__).parent/"fixtures/issue3508_wire_pull_rear_fixed_pairs_v3.p6fold"
    original_bytes=fixture.read_bytes()
    original=read_project(fixture)["snapshot"]
    saved=deepcopy(original)
    proposal,bounds=api.project_wire_pull_opening_controls(original)
    old=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=original))
    pair_before=api.propose_wire_pull_rear_flat_cover_fixed_holes_check(original,("box_body","rear"))
    top=api.resolve_standard_cabinet_topology(_bare_proposal(proposal).spec)
    profile=_rows(top,"head","X")
    rows=list(_operator_rows(profile,proposal.spec.thickness))
    assert api.edit_wire_pull_part_fold_source(original,"head","X",rows,opening_bounds=bounds)==original
    rows[0]["len"]=str(int(rows[0]["len"])+5)
    updated=api.edit_wire_pull_part_fold_source(original,"head","X",rows,opening_bounds=bounds)
    assert updated["wire_pull_standard"]["version"]==3
    for field in ("rear_flat_cover","rear_fixed_holes","manual","options","overrides","sizes","removed","additions"):
        assert updated["wire_pull_standard"][field]==original["wire_pull_standard"][field]
    path=write_project(tmp_path/"paired-fold.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":updated})
    reopened=read_project(path)["snapshot"]
    assert reopened==updated
    after_proposal,after_bounds=api.project_wire_pull_opening_controls(reopened)
    assert after_bounds==bounds and after_proposal.spec.head_left_material_mm==proposal.spec.head_left_material_mm+5
    after=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=reopened))
    pair_after=api.propose_wire_pull_rear_flat_cover_fixed_holes_check(reopened,("box_body","rear"))
    for field in ("joint_id","pitch_mm","support_bounds_xy","opening_bounds_xy","members","existing_member_ids"):
        assert getattr(pair_after,field)==getattr(pair_before,field)
    assert len(pair_after.members)==8
    assert after.geometry.joints==old.geometry.joints
    assert after.diagnostics.warnings==old.diagnostics.warnings
    for key in ("box_body","tail","lid","rear_flat_cover"):
        assert after.geometry.part(key)==old.geometry.part(key)
    assert after.geometry.part("head").formed_world_triangles!=old.geometry.part("head").formed_world_triangles
    old_receipt=api.inspect_wire_pull_saved_export(fixture)
    new_receipt=api.inspect_wire_pull_saved_export(path)
    assert old_receipt.manufacturing_blocker is None and new_receipt.manufacturing_blocker is None
    api.save_wire_pull_saved_project_dxf(fixture,tmp_path/"prior",expected_source_sha256=old_receipt.source_sha256)
    api.save_wire_pull_saved_project_dxf(path,tmp_path/"after",expected_source_sha256=new_receipt.source_sha256)
    prior={p.name:p for p in (tmp_path/"prior").glob("*.dxf")}
    revised={p.name:p for p in (tmp_path/"after").glob("*.dxf")}
    assert len(prior)==len(revised)==5 and prior.keys()==revised.keys()
    tags=lambda doc: Counter(tuple((tag.code,tag.value) for tag in TagCollector.dxftags(e) if tag.code not in (5,330))
                             for e in doc.modelspace())
    changed_files=[]
    for name in prior:
        a,b=ezdxf.readfile(prior[name]),ezdxf.readfile(revised[name])
        assert a.units==b.units==4 and not a.audit().errors and not b.audit().errors
        if tags(a)!=tags(b):
            changed_files.append(name)
    assert changed_files==[name for name in prior if name.endswith("_head.dxf") or name=="head.dxf"]
    assert len(changed_files)==1
    protected={p:(p.read_bytes(),p.stat().st_mtime_ns) for p in prior.values()}
    bad=deepcopy(original);bad["wire_pull_standard"]["rear_fixed_holes"]["group_ids"][0]="invalid"
    with pytest.raises(ValueError,match="WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED"):
        api.edit_wire_pull_part_fold_source(bad,"head","X",rows)
    # A real supported base Fold width edit is NOT a license to move the saved pair.
    changed_width=list(_operator_rows(profile,proposal.spec.thickness))
    core=next(i for i,seg in enumerate(profile) if seg.phase6_key=="endcap_w_core")
    changed_width[core]["len"]=str(int(changed_width[core]["len"])+6)
    with pytest.raises(ValueError,match="WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED"):
        api.edit_wire_pull_part_fold_source(original,"head","X",changed_width)
    with pytest.raises(ValueError,match="WIRE_PULL_REAR_COVER_FOLD_OPENINGS_CHANGED"):
        api.edit_wire_pull_part_fold_source(original,"head","X",rows,opening_bounds=(None,*bounds[1:]))
    with pytest.raises(ValueError,match="WIRE_PULL_SAVED_SOURCE_CHANGED"):
        api.save_wire_pull_saved_project_dxf(path,tmp_path/"prior",expected_source_sha256=old_receipt.source_sha256,overwrite=True)
    assert protected=={p:(p.read_bytes(),p.stat().st_mtime_ns) for p in prior.values()}
    assert fixture.read_bytes()==original_bytes and original==saved
