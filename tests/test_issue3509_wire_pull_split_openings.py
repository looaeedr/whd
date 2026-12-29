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


THREE_OPENINGS = (*OPENINGS, ('slice-c', (45, 340, 75, 390)))
THREE_COVERS = (
    ('slice-a', (37, 258, 79.5, 332), 1),
    ('slice-b', (80.5, 258, 114, 332), 4),
    ('slice-c', (37, 334, 79.5, 398), 3),
)


@pytest.fixture
def three_saved(tmp_path):
    """Use the operator's saved source verbatim when replaying the handoff."""
    import os
    from hashlib import sha256
    from pathlib import Path

    path = tmp_path / 'three-openings.p6fold'
    supplied = os.environ.get('WHD3509_THREE_SAVED')
    if supplied:
        raw = Path(supplied).read_bytes()
        assert sha256(raw).hexdigest() == 'e897857b0fec1c820d8010e732f3d58b89afc828a6cc092cb0b2cfb7a3d03f3c'
        path.write_bytes(raw)
    else:
        spec, proposal, _, _ = _source()
        saved = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(
            proposal, openings=THREE_OPENINGS))
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': saved})
    assert api.project_wire_pull_left_split_openings(read_project(path)['snapshot']) == THREE_OPENINGS
    return path


def _resolve_three(path, placements=THREE_COVERS, *, identity=('box_body','left'), digest=None):
    from hashlib import sha256
    return api.resolve_wire_pull_left_independent_flat_covers_check(
        path, expected_source_sha256=sha256(path.read_bytes()).hexdigest() if digest is None else digest,
        identity=identity, placements=placements)


def test_three_independent_detached_cover_geometry_and_legacy_boundary(three_saved, tmp_path):
    from hashlib import sha256
    from itertools import combinations
    from math import sqrt
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    from ae_engine.assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource

    raw = three_saved.read_bytes()
    stamp = three_saved.stat().st_mtime_ns
    digest = sha256(raw).hexdigest()
    source = read_project(three_saved)['snapshot']
    baseline = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source)).geometry
    check = _resolve_three(three_saved)
    assert check.source_sha256 == digest
    assert check.opening_ids == tuple(key for key, _ in THREE_OPENINGS)
    assert check.warning_code == 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'
    assert check.fixed_pairs == ()
    assert check.clearance_mm == pytest.approx(1)
    assert check.contact_areas_mm2 == pytest.approx((1645,1479,1220))
    keys = tuple('left_independent_cover:'+key for key, _, _ in THREE_COVERS)
    assert check.geometry.parts[:-3] == baseline.parts
    assert tuple(p.part_key for p in check.geometry.parts[-3:]) == keys
    assert check.geometry.joints == (*baseline.joints, *(
        AssemblyJoint(key+':left', key, 'box_body', 'inner', 'left',
                      AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.USER_ADDED, direction='-X')
        for key in keys))
    host, = (f for f in baseline.part('box_body').mounting_faces if f.face_id == 'left')
    plane = host.world_origin[0]
    def skin(part):
        return unary_union([Polygon([(p[1], p[2]) for p in tri]) for tri in part.formed_world_triangles
                            if all(abs(p[0]-plane) < 1e-7 for p in tri)])
    def projected(bounds):
        u0, v0 = host.flat_bounds[:2]
        def world(u,v):
            return tuple(o+(u-u0)*a+(v-v0)*b for o,a,b in zip(host.world_origin,host.u_direction,host.v_direction))[1:]
        return Polygon([world(u,v) for u,v in box(*bounds).exterior.coords])
    apertures = {key:projected(bounds) for key,bounds in THREE_OPENINGS}
    body_skin = skin(baseline.part('box_body'))
    skins, spans = {}, {}
    for (key, footprint, t), volume, contact in zip(THREE_COVERS, (3145,9916,8160), (1645,1479,1220)):
        part = check.geometry.part('left_independent_cover:'+key)
        mesh = part.formed_world_triangles
        assert diagnose_world_mesh_triangle_edge_incidence(mesh).edges_manifold_closed
        lo, hi = min(p[0] for tri in mesh for p in tri), max(p[0] for tri in mesh for p in tri)
        assert (lo, hi) == pytest.approx((plane-t,plane))
        assert abs(_mesh_volume(mesh)) == pytest.approx(volume)
        s = skin(part)
        assert s.symmetric_difference(projected(footprint)).area < 1e-7
        assert s.contains_properly(apertures[key])
        assert all(not s.intersects(aperture) for other,aperture in apertures.items() if other != key)
        assert s.intersection(body_skin).area == pytest.approx(contact)
        assert s.difference(body_skin).symmetric_difference(apertures[key]).area < 1e-7
        skins[key], spans[key] = s, (lo,hi)
        print('seat',key,'T',t,'volume',volume,'contact',contact,'X',lo,hi)
    for (a,b), gap in zip(combinations(check.opening_ids,2),(1,2,sqrt(5))):
        assert skins[a].distance(skins[b]) == pytest.approx(gap)
        assert skins[a].intersection(skins[b]).area == 0
        print('pair',a,b,'gap',gap,'volume 0')
    # Drop the detached result (cancel); re-read and reverse caller order.
    del check
    assert _resolve_three(three_saved,tuple(reversed(THREE_COVERS))).opening_ids == tuple(apertures)
    assert read_project(three_saved)['snapshot'] == source
    assert (three_saved.read_bytes(),three_saved.stat().st_mtime_ns) == (raw,stamp)
    with pytest.raises(ValueError,match='TWO_PLACEMENTS_REQUIRED'):
        api.confirm_wire_pull_left_independent_covers_check_source(source, expected_snapshot=source,
            identity=('box_body','left'), placements=THREE_COVERS)
    with pytest.raises(ValueError,match='OPENING_IDS_CHANGED'):
        api.confirm_wire_pull_left_independent_covers_check_source(source, expected_snapshot=source,
            identity=('box_body','left'), placements=THREE_COVERS[:2])
    assert api.inspect_wire_pull_saved_export(three_saved).manufacturing_blocker == 'WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY'
    with pytest.raises(ValueError,match='WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(three_saved,tmp_path/'blocked',expected_source_sha256=digest)
    assert not (tmp_path/'blocked').exists()
    assert (three_saved.read_bytes(),three_saved.stat().st_mtime_ns) == (raw,stamp)


@pytest.mark.parametrize('label,edits,error',[
    ('AB-touch',{'slice-b':(79.5,258,114,332)},'PAIR_CLEARANCE_UNVERIFIED'),
    ('AB-overlap',{'slice-b':(77.5,258,114,332)},'PAIR_PENETRATION: 148 mm³'),
    ('AC-touch',{'slice-c':(37,332,79.5,398)},'PAIR_CLEARANCE_UNVERIFIED'),
    ('AC-overlap',{'slice-c':(37,330,79.5,398)},'PAIR_PENETRATION: 85 mm³'),
    # Extend B upwards, C rightwards, while A/C retain their 2 mm gap.
    ('BC-touch',{'slice-b':(80.5,258,114,334),'slice-c':(37,334,90,398)},'PAIR_CLEARANCE_UNVERIFIED'),
    ('BC-overlap',{'slice-b':(80.5,258,114,335),'slice-c':(37,334,90,398)},'PAIR_PENETRATION: 28.5 mm³'),
    ('A-covers-B',{'slice-a':(37,258,90,332)},'OTHER_OPENING_INTERSECTION'),
    ('A-covers-C',{'slice-a':(37,258,79.5,350)},'OTHER_OPENING_INTERSECTION'),
    ('B-covers-A',{'slice-b':(70,258,114,332)},'OTHER_OPENING_INTERSECTION'),
    ('B-covers-A-and-C',{'slice-b':(70,258,114,350)},'OTHER_OPENING_INTERSECTION'),
    ('C-covers-A',{'slice-c':(37,310,79.5,398)},'OTHER_OPENING_INTERSECTION'),
    ('C-covers-A-and-B',{'slice-c':(37,310,90,398)},'OTHER_OPENING_INTERSECTION'),
    ('C-misses-own',{'slice-c':(46,334,79.5,398)},'OPENING_MISMATCH'),
    ('C-outside-host',{'slice-c':(24,334,79.5,398)},'FOOTPRINT_INVALID'),
])
def test_three_independent_detached_rejects_each_pair_or_aperture(three_saved,label,edits,error):
    raw, stamp = three_saved.read_bytes(),three_saved.stat().st_mtime_ns
    placements = tuple((key,edits.get(key,bounds),t) for key,bounds,t in THREE_COVERS)
    with pytest.raises(ValueError,match='WIRE_PULL_INDEPENDENT_COVER_'+error) as exc:
        _resolve_three(three_saved,placements)
    print(label,str(exc.value))
    assert (three_saved.read_bytes(),three_saved.stat().st_mtime_ns) == (raw,stamp)


def test_three_independent_detached_identity_and_digest_guards(three_saved, tmp_path):
    from hashlib import sha256
    import json
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from ae_engine.cabinet_types.wire_pull_independent_cover_project import KEY, RECORD

    raw, stamp = three_saved.read_bytes(),three_saved.stat().st_mtime_ns
    digest = sha256(raw).hexdigest()
    a,b,c = THREE_COVERS
    for placements, error in (
        ((('slice-c',*a[1:]),b,('slice-a',*c[1:])), 'OPENING_MISMATCH'),
        ((a,b,('missing',*c[1:])), 'OPENING_IDS_CHANGED'),
        ((a,b,('slice-a',*c[1:])), 'PLACEMENT_INVALID'),
        ((a,b), 'OPENING_IDS_CHANGED'),
        ((a,b,('slice-c',c[1],0)), 'PLACEMENT_INVALID'),
    ):
        with pytest.raises(ValueError,match='WIRE_PULL_INDEPENDENT_COVER_'+error):
            _resolve_three(three_saved,placements)
    with pytest.raises(ValueError,match='FACE_REQUIRED'):
        _resolve_three(three_saved,identity=('box_body','right'))
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        _resolve_three(three_saved,digest='0'*64)
    # Rehashed, otherwise valid-looking v14 triple must remain rejected by the old owner.
    base = read_project(three_saved)['snapshot']
    payload = json.loads(raw)
    record = {'base_sha256':_digest(base),'placements':[[key,list(bounds),t] for key,bounds,t in THREE_COVERS]}
    payload['snapshot'][KEY]['version'] = 14
    payload['snapshot'][KEY][RECORD] = {**record,'record_sha256':_digest(record)}
    bad = tmp_path/'forged-v14.p6fold'
    bad.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
    with pytest.raises(ValueError,match='TWO_PLACEMENTS_REQUIRED'):
        read_project(bad)
    assert (three_saved.read_bytes(),three_saved.stat().st_mtime_ns) == (raw,stamp)
    drift = tmp_path/'drift.p6fold'
    drift.write_bytes(raw+b'\n')
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        _resolve_three(drift,digest=digest)
    assert drift.read_bytes() == raw+b'\n'


def test_three_independent_detached_checks_diagonal_apertures_and_missing_material(tmp_path):
    # In the original L layout B->C and C->B necessarily also cross A.
    # Move only A in a separate explicit test source, so neither diagonal
    # aperture conflict can be hidden behind the other opening's rejection.
    spec, proposal, _, _ = _source()
    shifted = (('slice-a',(45,150,75,200)),*THREE_OPENINGS[1:])
    saved = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(proposal, openings=shifted))
    path = tmp_path/'diagonal.p6fold'
    write_project(path,{'schema':PROJECT_SCHEMA,'snapshot':saved})
    good = (('slice-a',(37,138,79.5,212),1),*THREE_COVERS[1:])
    assert _resolve_three(path,good).opening_ids == ('slice-a','slice-b','slice-c')
    for key, bounds in (('slice-b',(70,258,114,350)),('slice-c',(37,310,90,398))):
        trial = tuple((k,bounds if k==key else uv,t) for k,uv,t in good)
        with pytest.raises(ValueError,match='OTHER_OPENING_INTERSECTION') as exc:
            _resolve_three(path,trial)
        print('isolated diagonal',key,str(exc.value))
    # Explicit extra hand hole in C's contact band, not part of its aperture.
    manual = dict(proposal.manual)
    hole = CircleFeature(2, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(40,365))
    manual['box_body'] = (*manual.get('box_body',()), hole)
    with_hole = api.propose_wire_pull_holes(spec, proposal.options, manual=tuple(manual.items()))
    with_hole = api.set_wire_pull_left_split_openings(with_hole, openings=THREE_OPENINGS)
    missing = tmp_path/'missing-contact.p6fold'
    write_project(missing,{'schema':PROJECT_SCHEMA,'snapshot':api.build_wire_pull_project_snapshot(spec,with_hole)})
    raw = missing.read_bytes()
    with pytest.raises(ValueError,match='SEAT_CONTACT_UNVERIFIED') as exc:
        _resolve_three(missing)
    print('extra physical hand hole in seat',str(exc.value))
    assert missing.read_bytes()==raw


def test_three_independent_detached_rechecks_disk_after_solving(three_saved, monkeypatch):
    from hashlib import sha256
    from pathlib import Path
    raw = three_saved.read_bytes()
    real_read = Path.read_bytes
    reads = []
    def drift_after_first_read(path):
        data = real_read(path)
        if path == three_saved:
            reads.append(data)
            if len(reads) == 1:
                path.write_bytes(raw+b'\n')
        return data
    with monkeypatch.context() as patch:
        patch.setattr(Path,'read_bytes',drift_after_first_read)
        with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
            _resolve_three(three_saved,digest=sha256(raw).hexdigest())
    assert reads == [raw,raw+b'\n']
    assert three_saved.read_bytes() == raw+b'\n'
    print('source drift between initial read and final fingerprint rejected')
