from copy import deepcopy

import pytest
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, write_project, read_project


@pytest.mark.parametrize('first,second', [('head','tail'), ('tail','head')])
def test_dual_cover_save_open_and_withdraw(tmp_path, first, second):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    initial = api.confirm_wire_pull_hole_topology(spec, proposal, manual=proposal.manual)
    one = api.edit_wire_pull_head_tail_flat_cover_source(base, expected_snapshot=base, identity=(first,'outer'), enabled=True)
    dual = api.edit_wire_pull_head_tail_flat_cover_source(one, expected_snapshot=one, identity=(second,'outer'), enabled=True)
    path = write_project(tmp_path / 'dual.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': dual})
    loaded = read_project(path)['snapshot']
    _, check = api.project_wire_pull_head_tail_flat_cover_source(loaded)
    assert {p.part_key for p in check.geometry.parts} == {'box_body','head','tail','lid','head_flat_cover','tail_flat_cover'}
    points = [point for part in check.geometry.parts
              for triangle in part.formed_world_triangles for point in triangle]
    bounds = tuple((min(p[i] for p in points), max(p[i] for p in points)) for i in range(3))
    assert check.outside_bounds == bounds
    assert check.preview_envelope_dimensions == tuple(hi - lo for lo, hi in bounds) == (637, 417, 223)

    # Main must display the Engine envelope, not the nominal box dimensions.
    from gui_modules.project_actions import _source_view_result

    displayed, dimensions = _source_view_result(None, loaded)
    assert dimensions == (*check.preview_envelope_dimensions, spec.thickness)
    assert displayed.geometry == check.geometry
    assert check.geometry.joints[:-2] == initial.joints
    for part in initial.parts:
        actual = check.geometry.part(part.part_key)
        assert actual.formed_world_triangles == part.world_triangles
        assert actual.render_data == part.render_data
    assert api.edit_wire_pull_head_tail_flat_cover_source(loaded, expected_snapshot=loaded, identity=(second,'outer'), enabled=False) == one
    other = api.edit_wire_pull_head_tail_flat_cover_source(loaded, expected_snapshot=loaded, identity=(first,'outer'), enabled=False)
    assert api.edit_wire_pull_head_tail_flat_cover_source(other, expected_snapshot=other, identity=(second,'outer'), enabled=False) == base
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.edit_wire_pull_head_tail_flat_cover_source(loaded, expected_snapshot=base, identity=(second,'outer'), enabled=False)
    inspected = api.inspect_wire_pull_saved_export(path, expected_snapshot=loaded)
    assert inspected.manufacturing_blocker == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY'


def test_dual_rejects_resigned_wrong_joint_and_writer_preserves_files(tmp_path):
    from hashlib import sha256
    from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    one = api.edit_wire_pull_head_tail_flat_cover_source(base, expected_snapshot=base, identity=('head','outer'), enabled=True)
    dual = api.edit_wire_pull_head_tail_flat_cover_source(one, expected_snapshot=one, identity=('tail','outer'), enabled=True)
    path = write_project(tmp_path / 'dual.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': dual})
    before = path.read_bytes()
    bad = deepcopy(dual)
    record = bad['wire_pull_standard']['head_tail_flat_covers']
    row = record['covers'][1]
    row['joint']['target_region'] = 'wrong_face'
    row['record_sha256'] = _digest({k:v for k,v in row.items() if k != 'record_sha256'})
    record['record_sha256'] = _digest({k:v for k,v in record.items() if k != 'record_sha256'})
    with pytest.raises(ValueError, match='JOINT_SOURCE_REQUIRED'):
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': bad})
    assert path.read_bytes() == before
    out = tmp_path / 'existing'
    out.mkdir()
    old = out / 'existing.dxf'
    old.write_bytes(b'existing output')
    stat = old.stat().st_mtime_ns
    with pytest.raises(ValueError, match='HEAD_TAIL_FLAT_COVER_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(path, out, expected_source_sha256=sha256(before).hexdigest(), overwrite=True)
    assert old.read_bytes() == b'existing output' and old.stat().st_mtime_ns == stat


def test_dual_saved_openings_report_separate_contacts_and_keep_actual_dxf(tmp_path):
    from hashlib import sha256

    import ezdxf

    spec = WirePullBoxSpec(637, 411, 223, 3)
    original = api.propose_wire_pull_holes(spec)
    plain = api.build_wire_pull_project_snapshot(original.spec, original)
    plain_path = write_project(tmp_path / 'plain.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': plain})
    reference = api.inspect_wire_pull_saved_export(plain_path)
    out = tmp_path / 'formal'
    files = api.save_wire_pull_saved_project_dxf(
        plain_path, out, expected_source_sha256=reference.source_sha256,
    )
    assert len(files) == 4
    for path in files.values():
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors

    def witnesses():
        return sorted((p.name, sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                      for p in out.iterdir())

    original_witnesses = witnesses()
    head_bounds, tail_bounds = (90, 70, 150, 110), (95, 65, 150, 105)
    proposal = api.set_wire_pull_head_opening(original, flat_bounds=head_bounds)
    proposal = api.set_wire_pull_tail_opening(proposal, flat_bounds=tail_bounds)
    opened = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
    head = api.edit_wire_pull_head_tail_flat_cover_source(
        opened, expected_snapshot=opened, identity=('head', 'outer'), enabled=True,
    )
    dual = api.edit_wire_pull_head_tail_flat_cover_source(
        head, expected_snapshot=head, identity=('tail', 'outer'), enabled=True,
    )
    path = write_project(tmp_path / 'two-openings.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': dual})
    saved = read_project(path)['snapshot']
    replay, check = api.project_wire_pull_head_tail_flat_cover_source(saved)
    assert api.wire_pull_head_opening_bounds(replay) == head_bounds
    assert api.wire_pull_tail_opening_bounds(replay) == tail_bounds
    assert check.preview_envelope_dimensions == (637, 417, 223)
    assert {j.target_part for j in check.geometry.joints[-2:]} == {'head', 'tail'}
    assert [(side.identity, side.uncovered_opening_area_mm2) for side in check.cover_checks] == [
        (('head', 'outer'), 2400), (('tail', 'outer'), 2200),
    ]
    for side in check.cover_checks:
        assert side.contact_area_mm2 + side.uncovered_opening_area_mm2 == pytest.approx(side.footprint_area_mm2)
        assert check.geometry.part(side.geometry.parts[-1].part_key) == side.geometry.parts[-1]

    receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=saved)
    assert receipt.manufacturing_blocker == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY'
    with pytest.raises(ValueError, match='HEAD_TAIL_FLAT_COVER_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(path, out, expected_source_sha256=receipt.source_sha256, overwrite=True)
    assert witnesses() == original_witnesses


def test_saved_dual_outer_skin_selection_and_invalid_joint_fail_closed(tmp_path):
    from dataclasses import replace

    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    head = api.edit_wire_pull_head_tail_flat_cover_source(
        base, expected_snapshot=base, identity=('head', 'outer'), enabled=True,
    )
    dual = api.edit_wire_pull_head_tail_flat_cover_source(
        head, expected_snapshot=head, identity=('tail', 'outer'), enabled=True,
    )
    path = write_project(tmp_path / 'dual-select.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': dual})
    loaded = read_project(path)['snapshot']
    _, view = api.project_wire_pull_head_tail_flat_cover_source(loaded)
    geometry = view.geometry
    rays = {}
    for side, sign in (('head', 1), ('tail', -1)):
        key = side + '_flat_cover'
        triangles = geometry.part(key).formed_world_triangles
        outer = max(sign * vertex[1] for triangle in triangles for vertex in triangle)
        triangle = next(row for row in triangles
                        if all(abs(sign * vertex[1] - outer) < 1e-8 for vertex in row))
        x, y, z = (sum(vertex[i] for vertex in triangle) / 3 for i in range(3))
        identity = (side, 'outer')
        rays[identity] = ((x, y + sign * 100, z), (0, -sign, 0))
        assert api.wire_pull_selectable_face_render_part(geometry, identity) == key
        assert api.pick_wire_pull_selectable_face(geometry, *rays[identity]) == identity

    for side, invalid_direction in (('head', '-Y'), ('tail', '+Y')):
        invalid = replace(geometry, joints=tuple(
            replace(joint, direction=invalid_direction) if joint.subject_part == side + '_flat_cover'
            else joint for joint in geometry.joints
        ))
        assert api.wire_pull_selectable_face_ids(invalid) == ()
        for identity, ray in rays.items():
            assert api.wire_pull_selectable_face_render_part(invalid, identity) is None
            assert api.pick_wire_pull_selectable_face(invalid, *ray) is None

    with pytest.raises(ValueError, match='duplicate canonical part'):
        replace(geometry, parts=(*geometry.parts, geometry.part('head_flat_cover')))
    unrelated = replace(geometry.part('head_flat_cover'), part_key='unsupported_extra_part')
    extra = replace(geometry, parts=(*geometry.parts, unrelated))
    assert api.wire_pull_selectable_face_ids(extra) == ()
    for ray in rays.values():
        assert api.pick_wire_pull_selectable_face(extra, *ray) is None
