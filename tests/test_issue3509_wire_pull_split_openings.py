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


def test_saved_independent_flat_covers_bind_openings_and_reject_pair_penetration(tmp_path):
    from hashlib import sha256
    from pathlib import Path

    spec, proposal, _, _ = _source()
    saved = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(
        proposal, openings=OPENINGS))
    path = Path(write_project(tmp_path/'two-saved-openings.p6fold',
                              {'schema':PROJECT_SCHEMA, 'snapshot':saved}))
    original = path.read_bytes()
    digest = sha256(original).hexdigest()
    resolve = api.resolve_wire_pull_left_independent_flat_covers_check
    host = ('box_body','left')
    good = (('slice-a',(37,258,79.5,332),1), ('slice-b',(80.5,258,114,332),4))
    result = resolve(path, expected_source_sha256=digest, identity=host, placements=good)
    assert result.opening_ids == ('slice-a','slice-b')
    assert result.contact_areas_mm2 == pytest.approx((1645.,1479.))
    assert result.clearance_mm == pytest.approx(1.)
    assert result.warning_code == 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'
    assert [j.target_region for j in result.geometry.joints[-2:]] == ['left','left']

    swapped = ((good[1][0],*good[0][1:]), (good[0][0],*good[1][1:]))
    with pytest.raises(ValueError, match='WIRE_PULL_INDEPENDENT_COVER_OPENING_MISMATCH'):
        resolve(path, expected_source_sha256=digest, identity=host, placements=swapped)
    for t1,t2,overlap_mm3 in ((1,4,148),(4,2,296),(3,3,444)):
        crossed = (('slice-a',(37,258,81,332),t1), ('slice-b',(79,258,114,332),t2))
        with pytest.raises(ValueError, match=f'WIRE_PULL_INDEPENDENT_COVER_PAIR_PENETRATION: {overlap_mm3}'):
            resolve(path, expected_source_sha256=digest, identity=host, placements=crossed)
    touch = (('slice-a',(37,258,80,332),3), ('slice-b',(80,258,114,332),3))
    with pytest.raises(ValueError, match='WIRE_PULL_INDEPENDENT_COVER_PAIR_CLEARANCE_UNVERIFIED'):
        resolve(path, expected_source_sha256=digest, identity=host, placements=touch)
    assert path.read_bytes() == original
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker == 'WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY'
    path.write_bytes(original+b'\n')
    with pytest.raises(ValueError, match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        resolve(path, expected_source_sha256=digest, identity=host, placements=good)


def test_independent_cover_project_roundtrip_and_withdraw_one(tmp_path):
    from copy import deepcopy
    from hashlib import sha256

    spec, proposal, _, _ = _source()
    base = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(
        proposal, openings=OPENINGS))
    good = (('slice-a', (37, 258, 79.5, 332), 1), ('slice-b', (80.5, 258, 114, 332), 4))
    confirm = api.confirm_wire_pull_left_independent_covers_check_source
    saved = confirm(base, expected_snapshot=deepcopy(base), identity=('box_body', 'left'), placements=good)
    path = tmp_path / 'independent-cover-check.p6fold'
    write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': saved})
    raw = path.read_bytes()
    reopened = read_project(path)['snapshot']
    assert reopened == saved
    both = api.project_wire_pull_left_independent_covers_check(reopened)
    assert both.opening_ids == ('slice-a', 'slice-b')
    assert both.contact_areas_mm2 == (1645., 1479.)
    assert both.clearance_mm == 1.
    _, result, _ = api.project_wire_pull_left_independent_covers_workspace(reopened)
    assert result.geometry == both.geometry
    withdraw = api.withdraw_wire_pull_left_independent_cover_check_source
    single = withdraw(reopened, expected_snapshot=deepcopy(reopened), opening_id='slice-a')
    one_path = tmp_path / 'one-independent-cover.p6fold'
    write_project(one_path, {'schema': PROJECT_SCHEMA, 'snapshot': single})
    single = read_project(one_path)['snapshot']
    one = api.project_wire_pull_left_independent_covers_check(single)
    assert one.opening_ids == ('slice-b',)
    assert one.geometry.parts[-1] == both.geometry.parts[-1]
    assert one.geometry.parts[:-1] == both.geometry.parts[:-2]
    assert withdraw(single, expected_snapshot=deepcopy(single), opening_id='slice-b') == base
    assert api.project_wire_pull_left_split_openings(base) == OPENINGS
    with pytest.raises(ValueError, match='WIRE_PULL_PROJECT_SOURCE_CHANGED'):
        withdraw(reopened, expected_snapshot=single, opening_id='slice-a')
    bad = deepcopy(reopened)
    bad['wire_pull_standard']['left_independent_cover_check']['placements'][0][2] = 2
    with pytest.raises(ValueError, match='WIRE_PULL_INDEPENDENT_COVER_SOURCE_CHANGED'):
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': bad})
    for spans, pattern in (((81., 79.), 'PAIR_PENETRATION: 444'), ((80., 80.), 'PAIR_CLEARANCE_UNVERIFIED')):
        bad_pair = (('slice-a', (37, 258, spans[0], 332), 3), ('slice-b', (spans[1], 258, 114, 332), 3))
        with pytest.raises(ValueError, match=pattern):
            confirm(base, expected_snapshot=deepcopy(base), identity=('box_body', 'left'), placements=bad_pair)
    output = tmp_path / 'formal'
    with pytest.raises(ValueError, match='WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(path, output, expected_source_sha256=sha256(raw).hexdigest())
    assert path.read_bytes() == raw and not output.exists()


def test_independent_cover_selection_requires_replayed_scene_and_real_host(tmp_path):
    import os
    from pathlib import Path
    from hashlib import sha256
    from ae_engine.cabinet_types.wire_pull_face_selection import _triangle_hit
    from test_issue3509_independent_cover_fixed_pairs import NARROW

    supplied = os.environ.get('WHD3509_SAVED_SPLIT')
    if supplied:
        base_path = Path(supplied)
        raw = base_path.read_bytes()
        assert sha256(raw).hexdigest() == 'd37330400cdc101d98d1aa1f94a61df5655a608459f8012e03307caf0c66def3'
        base = read_project(base_path)['snapshot']
    else:
        spec, proposal, _, _ = _source()
        base = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(
            proposal, openings=OPENINGS))
    host = ('box_body', 'left')
    ray, direction = (-1000., 0., -30.), (1., 0., 0.)
    bare = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=base)).geometry
    both = api.confirm_wire_pull_left_independent_covers_check_source(
        base, expected_snapshot=base, identity=host, placements=NARROW)
    one = api.withdraw_wire_pull_left_independent_cover_check_source(
        both, expected_snapshot=both, opening_id='slice-a')
    other = api.withdraw_wire_pull_left_independent_cover_check_source(
        both, expected_snapshot=both, opening_id='slice-b')
    for index, snapshot in enumerate((both, one, other)):
        path = tmp_path / f'installed-{index}.p6fold'
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
        original = path.read_bytes()
        check = api.project_wire_pull_left_independent_covers_check(read_project(path)['snapshot'])
        geometry = check.geometry
        _, workspace, _ = api.project_wire_pull_left_independent_covers_workspace(snapshot)
        assert geometry == workspace.geometry
        assert geometry.part('box_body') == bare.part('box_body')
        assert api.wire_pull_selectable_face_ids(geometry) == api.wire_pull_selectable_face_ids(bare)
        assert api.wire_pull_selectable_face_render_part(geometry, host) == 'box_body'
        assert api.wire_pull_body_outer_face_triangle_indices(geometry, host) == api.wire_pull_body_outer_face_triangle_indices(bare, host)
        def nearest(origin):
            return min((distance, part.part_key) for part in geometry.parts
                       for tri in part.formed_world_triangles
                       if (distance := _triangle_hit(origin, direction, tri)) is not None)
        assert nearest(ray) == (681.5, 'box_body')
        assert api.pick_wire_pull_selectable_face(geometry, ray, direction) == host
        for key in check.opening_ids:
            cover_key = 'left_independent_cover:' + key
            face, = geometry.part(cover_key).mounting_faces
            _, _, u1, v1 = face.flat_bounds
            center = tuple(o + u*u1/2 + v*v1/2 for o,u,v in zip(face.world_origin,face.u_direction,face.v_direction))
            blocked = (-1000., *center[1:])
            assert nearest(blocked)[1] == cover_key
            assert api.pick_wire_pull_selectable_face(geometry, blocked, direction) is None
            print('occlusion', key, nearest(blocked), 'pick None')
        cover = geometry.parts[-1]
        cover_joint = geometry.joints[-1]
        wrong_mount = replace(cover.mounting_faces[0], outward_normal=(1,0,0))
        wrong_key = cover.part_key + '-unconfirmed'
        extra = replace(cover, part_key=wrong_key)
        for altered in (
            replace(geometry, diagnostics=()),
            replace(geometry, joints=(*geometry.joints[:-1], replace(cover_joint,target_region='right'))),
            replace(geometry, joints=(*geometry.joints, cover_joint)),
            replace(geometry, parts=(*geometry.parts, extra)),
            replace(geometry, parts=(*geometry.parts[:-1], replace(cover,mounting_faces=(wrong_mount,)))),
            replace(geometry, parts=(*geometry.parts[:-1], replace(cover,formed_world_triangles=()))),
        ):
            assert api.wire_pull_selectable_face_ids(altered) == ()
            assert api.wire_pull_body_outer_face_triangle_indices(altered,host) == ()
            assert api.pick_wire_pull_selectable_face(altered,ray,direction) is None
        print('installed', check.opening_ids, 'nearest', nearest(ray), 'faces', len(api.wire_pull_selectable_face_ids(geometry)), 'highlight', len(api.wire_pull_body_outer_face_triangle_indices(geometry,host)))
        assert path.read_bytes() == original
    if supplied:
        assert base_path.read_bytes() == raw
