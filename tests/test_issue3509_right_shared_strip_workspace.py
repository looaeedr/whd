"""Right CHECK workspace uses the original assembly and never changes its source."""
from copy import deepcopy
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_right_shared_strip_detached import source


def test_workspace_uses_same_engine_parts_and_preserves_saved_source(tmp_path):
    original = source()
    path = write_project(tmp_path / 'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': original})
    before = path.read_bytes()
    snapshot = read_project(path)['snapshot']
    untouched = deepcopy(snapshot)
    screws = (StripScrewPlacement('a', 0, 966, 180, 9, 13, 0, 5.3),
              StripScrewPlacement('b', 1, 992, 180, 9, 13, 90, 5.3))
    args = dict(identity=('box_body', 'right'), seam_u=979, strip_thickness_mm=3,
                cover_thickness_mm=3, screws=screws)
    check = api.resolve_wire_pull_right_shared_opening_strip_check(snapshot, **args)
    proposal, result, bounds = api.project_wire_pull_right_shared_opening_strip_workspace(
        snapshot, expected_snapshot=deepcopy(snapshot), **args)
    base = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot)).geometry
    assert result.diagnostics.warnings == (check.warning_code,)
    assert len(result.geometry.parts) == 7
    for part in base.parts:
        actual = result.geometry.part(part.part_key)
        assert actual.formed_world_triangles == part.formed_world_triangles
        assert actual.render_data.material.equals(part.render_data.material)
        assert actual.render_data.scene == part.render_data.scene
    for part in (*check.covers, check.strip):
        actual = result.geometry.part(part.part_key)
        assert actual.formed_world_triangles == part.world_triangles
        assert actual.render_data == part.render_data
    assert tuple(result.geometry.joints[:len(base.joints)]) == tuple(base.joints)
    assert all(j.direction == '+X' for j in result.geometry.joints[len(base.joints):])
    assert len(bounds) == 5 and proposal.spec == api.restore_wire_pull_project_snapshot(snapshot)[0].spec
    assert snapshot == untouched and path.read_bytes() == before
    assert set(api.inspect_wire_pull_saved_export(path).part_keys) == {p.part_key for p in base.parts}


def test_workspace_rejects_wrong_face_missing_opening_and_stale_source():
    snap = source()
    args = dict(identity=('box_body', 'right'), seam_u=979, strip_thickness_mm=3, cover_thickness_mm=3)
    stale = deepcopy(snap)
    stale['wire_pull_standard']['spec']['width'] = 638
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.project_wire_pull_right_shared_opening_strip_workspace(snap, expected_snapshot=stale, **args)
    with pytest.raises(ValueError, match='SOURCE_REQUIRED'):
        api.project_wire_pull_right_shared_opening_strip_workspace(snap, expected_snapshot=snap,
            **dict(args, identity=('box_body', 'left')))
    missing = source(False)
    with pytest.raises(ValueError, match='COMMON_CUT_REQUIRED'):
        api.project_wire_pull_right_shared_opening_strip_workspace(missing, expected_snapshot=missing, **args)


def test_operator_screw_rows_match_typed_engine_ingress():
    snapshot = source()
    rows = (dict(group_id='a', cover_index=0, host_u=966, host_v=180, cover_slot_width_mm=9,
                 cover_slot_length_mm=13, cover_slot_rotation_deg=0, strip_diameter_mm=5.3),
            dict(group_id='b', cover_index=1, host_u=992, host_v=180, cover_slot_width_mm=9,
                 cover_slot_length_mm=13, cover_slot_rotation_deg=90, strip_diameter_mm=5.3))
    args = dict(expected_snapshot=deepcopy(snapshot), identity=('box_body','right'), seam_u=979,
                strip_thickness_mm=3, cover_thickness_mm=3)
    a = api.project_wire_pull_right_shared_opening_strip_workspace(snapshot, screw_rows=rows, **args)
    b = api.project_wire_pull_right_shared_opening_strip_workspace(
        snapshot, screws=tuple(StripScrewPlacement(**row) for row in rows), **args)
    assert a == b
    with pytest.raises(ValueError, match='SCREWS_REQUIRED'):
        api.project_wire_pull_right_shared_opening_strip_workspace(
            snapshot, screws=(StripScrewPlacement(**rows[0]),), screw_rows=rows, **args)
