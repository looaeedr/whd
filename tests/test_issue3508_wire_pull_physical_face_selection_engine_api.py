"""The common Engine scene owns selectable wire-pull physical-face identity."""

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.manufacturing_contracts import ManufacturingResolveRequest


def _cross(left, right):
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _face_point(face, *, u_fraction=0.5, v_fraction=0.5):
    u0, v0, u1, v1 = face.flat_bounds
    return tuple(
        origin + ((u1 - u0) * u_fraction) * u + ((v1 - v0) * v_fraction) * v
        for origin, u, v in zip(face.world_origin, face.u_direction, face.v_direction)
    )


def test_wire_pull_selection_returns_only_visible_physical_face_ids():
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    geometry = api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=snapshot)
    ).geometry
    identities = api.wire_pull_selectable_face_ids(geometry)
    assert identities == (
        ('lid', 'outer'), ('box_body', 'rear'),
        ('box_body', 'left'), ('box_body', 'right'),
        ('head', 'outer'), ('tail', 'outer'),
    )

    topology = api.confirm_wire_pull_hole_topology(spec, proposal, manual=proposal.manual)
    assert geometry.part('box_body').mounting_faces == topology.part('box_body').mounting_faces
    assert geometry.part('box_body').formed_world_triangles == topology.part('box_body').world_triangles
    faces = {
        (face.part_key, face.face_id): face
        for part in topology.parts
        for face in part.mounting_faces
    }
    for identity in identities:
        face = faces[identity]
        point = _face_point(face)
        normal = face.outward_normal
        origin = tuple(value + 100 * direction for value, direction in zip(point, normal))
        direction = tuple(-value for value in normal)
        assert api.pick_wire_pull_selectable_face(geometry, origin, direction) == identity

    # The head and tail IDs are the already-resolved outer skins at the top
    # and bottom. The opposite skin and empty space do not become aliases.
    head, tail = faces[('head', 'outer')], faces[('tail', 'outer')]
    assert head.outward_normal == (0, 1, 0)
    assert tail.outward_normal == (0, -1, 0)
    assert head.world_origin[1] > 0 > tail.world_origin[1]
    for face in (head, tail):
        point = _face_point(face)
        inward = tuple(value - 100 * normal for value, normal in zip(point, face.outward_normal))
        assert api.pick_wire_pull_selectable_face(
            geometry, inward, face.outward_normal,
        ) is None
    assert api.pick_wire_pull_selectable_face(
        geometry, (10000., 10000., 10000.), (1., 0., 0.),
    ) is None

    # A real folded flange from each endcap is material but is not its
    # canonical outer MountFace; it must not become an approximate alias.
    for key, face in (('head', head), ('tail', tail)):
        part = geometry.part(key)
        triangle = next(
            triangle for triangle in part.formed_world_triangles
            if abs(sum(
                (sum(vertex[i] for vertex in triangle) / 3 - face.world_origin[i])
                * face.outward_normal[i]
                for i in range(3)
            )) > 1e-5
        )
        point = tuple(sum(vertex[i] for vertex in triangle) / 3 for i in range(3))
        edge_a = tuple(triangle[1][i] - triangle[0][i] for i in range(3))
        edge_b = tuple(triangle[2][i] - triangle[0][i] for i in range(3))
        normal = _cross(edge_a, edge_b)
        length = sum(value * value for value in normal) ** 0.5
        normal = tuple(value / length for value in normal)
        for sign in (1., -1.):
            view = tuple(sign * value for value in normal)
            origin = tuple(value + 100 * direction for value, direction in zip(point, view))
            result = api.pick_wire_pull_selectable_face(
                geometry, origin, tuple(-value for value in view),
            )
            if result is None:
                break
        assert result is None

    # The existing MountFace UV mapping remains authoritative right up to both
    # fold boundaries; the adjacent front returns do not become side aliases.
    for face_id in ('left', 'right'):
        face = faces[('box_body', face_id)]
        for u_fraction in (0.01, 0.99):
            point = _face_point(face, u_fraction=u_fraction)
            origin = tuple(value + 100 * normal for value, normal in zip(point, face.outward_normal))
            direction = tuple(-value for value in face.outward_normal)
            assert api.pick_wire_pull_selectable_face(geometry, origin, direction) == ('box_body', face_id)

        # From the front oblique view, the existing lid is nearer than the
        # side point. Occlusion must preserve the visible front identity.
        front_normal = faces[('lid', 'outer')].outward_normal
        point = _face_point(face)
        origin = tuple(point[i] + 400 * front_normal[i] - 400 * face.outward_normal[i]
                       for i in range(3))
        direction = tuple(point[i] - origin[i] for i in range(3))
        assert api.pick_wire_pull_selectable_face(geometry, origin, direction) == ('lid', 'outer')

    # The back panel is physically behind the existing front cover. A ray from
    # the front through its projected centre must identify the cover first.
    rear = faces[('box_body', 'rear')]
    front = faces[('lid', 'outer')]
    rear_point = _face_point(rear)
    front_side = tuple(value + 500 * normal for value, normal in zip(rear_point, front.outward_normal))
    toward_rear = tuple(value - origin for value, origin in zip(rear_point, front_side))
    assert api.pick_wire_pull_selectable_face(geometry, front_side, toward_rear) == ('lid', 'outer')

    # A visible box-body side resolves to its exact physical face ID.
    side = faces[('box_body', 'left')]
    side_point = _face_point(side)
    side_origin = tuple(value + 100 * normal for value, normal in zip(side_point, side.outward_normal))
    side_direction = tuple(-value for value in side.outward_normal)
    assert api.pick_wire_pull_selectable_face(geometry, side_origin, side_direction) == ('box_body', 'left')


def _rear_nominal_source(width, height, depth, thickness):
    spec = WirePullBoxSpec(width, height, depth, thickness)
    proposal = api.propose_wire_pull_holes(spec)
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    geometry = api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=snapshot)
    ).geometry
    return spec, proposal, snapshot, geometry


def test_rear_flat_cover_nominal_dimensions_use_outer_skin_not_flat_bounds(tmp_path):
    from copy import deepcopy
    from phase6_project_file import PROJECT_SCHEMA, write_project
    import pytest

    for width, height, depth, thickness in ((637, 411, 223, 3),
                                            (637, 411, 223, 2),
                                            (843, 517, 301, 1.5)):
        spec, proposal, snapshot, geometry = _rear_nominal_source(width, height, depth, thickness)
        original_snapshot = deepcopy(snapshot)
        before = tuple((part.part_key, part.formed_world_triangles, part.render_data.material.wkb)
                       for part in geometry.parts)
        joints = geometry.joints
        face = next(face for face in geometry.part('box_body').mounting_faces if face.face_id == 'rear')
        result = api.project_wire_pull_rear_flat_cover_nominal_dimensions(geometry, ('box_body', 'rear'))
        assert result.source_face == ('box_body', 'rear')
        u0, v0, u1, v1 = result.source_outer_bounds_uv_mm
        assert (u1-u0, v1-v0) == pytest.approx((width, height))
        assert result.nominal_size_uv_mm == pytest.approx((width-2, height-2))
        assert result.edge_inset_mm == 1
        assert face.flat_bounds[2]-face.flat_bounds[0] == pytest.approx(width-2*thickness)
        assert geometry.joints == joints
        assert tuple((part.part_key, part.formed_world_triangles, part.render_data.material.wkb)
                     for part in geometry.parts) == before
        assert snapshot == original_snapshot
        print('REAR NOMINAL', width, height, depth, thickness, 'flat width', face.flat_bounds[2]-face.flat_bounds[0],
              'outer bounds', result.source_outer_bounds_uv_mm, 'nominal', result.nominal_size_uv_mm)
        # Existing P1 saved-source admission remains intact. No DXF is written.
        path = write_project(tmp_path / f'plain-{thickness}.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
        assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker is None
        if thickness == 3:
            opened = api.set_wire_pull_rear_opening(proposal, flat_bounds=(400,150,500,210))
            opened_snapshot = api.build_wire_pull_project_snapshot(spec, opened)
            resolved = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=opened_snapshot))
            blocker = 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
            assert blocker in resolved.diagnostics.warnings
            assert api.project_wire_pull_rear_flat_cover_nominal_dimensions(resolved.geometry, ('box_body','rear')) == result
            assert tuple(p.part_key for p in resolved.geometry.parts) == ('box_body','head','tail','lid')
            opened_path = write_project(tmp_path / 'rear-opened.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': opened_snapshot})
            assert api.inspect_wire_pull_saved_export(opened_path).manufacturing_blocker == blocker
            print('REAR OPENING', 'nominal unchanged;', blocker, 'no DXF write')


def test_rear_flat_cover_nominal_dimensions_reject_wrong_or_unproven_outer_source():
    from dataclasses import replace
    import pytest

    _, _, _, geometry = _rear_nominal_source(637, 411, 223, 3)
    project = api.project_wire_pull_rear_flat_cover_nominal_dimensions
    for wrong in (('lid','outer'), ('box_body','right'), ('head','outer'), ('box_body','front_left_return')):
        with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_FACE_REQUIRED'):
            project(geometry, wrong)
    body = geometry.part('box_body')
    def with_body(new_body):
        return replace(geometry, parts=tuple(new_body if p.part_key == 'box_body' else p for p in geometry.parts))
    rear = next(face for face in body.mounting_faces if face.face_id == "rear")
    displaced = replace(rear, world_origin=(rear.world_origin[0], rear.world_origin[1], rear.world_origin[2] - 1))
    for bad in (None, with_body(replace(body, mounting_faces=())),
                with_body(replace(body, render_data=None)),
                with_body(replace(body, mounting_faces=(displaced,))),
                with_body(replace(body, formed_world_triangles=())),
                with_body(replace(body, formed_world_triangles=body.formed_world_triangles[1:]))):
        with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_OUTER_SOURCE_REQUIRED'):
            project(bad, ('box_body','rear'))
    # Deliberately malformed NEGATIVE fixture: shear the entire true mesh
    # within its plane, preserving connectivity and rear normal, but not its
    # rectangular outer contour. No actual product source is changed.
    skewed = tuple(tuple((x+y/10, y, z) for x,y,z in triangle) for triangle in body.formed_world_triangles)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_OUTER_NOT_RECTANGULAR'):
        project(with_body(replace(body, formed_world_triangles=skewed)), ('box_body','rear'))
    print('REAR NOMINAL NEGATIVES: wrong face, absent scene/face/mesh/render, displaced plane, incomplete shell, nonrectangular outer ring rejected')


def test_rear_flat_cover_check_keeps_installed_depth_and_actual_rim(tmp_path):
    """Exterior OVERLAY uses real rear material; not a manufacturing receipt."""
    from copy import deepcopy
    import pytest
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from ae_engine.assembly_geometry_primitives import triangle_bounds
    from phase6_project_file import PROJECT_SCHEMA, write_project, read_project

    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    original_snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    original = api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=original_snapshot)).geometry
    opened = api.set_wire_pull_rear_opening(proposal, flat_bounds=(400, 150, 500, 210))
    snapshot = api.build_wire_pull_project_snapshot(spec, opened)
    path = write_project(tmp_path / 'rear.p6fold', {'schema': PROJECT_SCHEMA,
        'snapshot': snapshot})
    saved_bytes = path.read_bytes()
    snapshot = read_project(path)['snapshot']
    before = deepcopy(snapshot)
    opened_geometry = api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=snapshot)).geometry
    rear = next(f for f in opened_geometry.part('box_body').mounting_faces if f.face_id == 'rear')
    u0, v0, _, _ = rear.flat_bounds
    x, y, _ = rear.world_origin
    opening = box(x+400-u0, y+150-v0, x+500-u0, y+210-v0)

    def skin(part, z, sign):
        polygons = []
        for tri in part.formed_world_triangles:
            if not all(abs(v[2]-z)<1e-6 for v in tri):
                continue
            a,b,c = tri
            if sign*((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])) > 0:
                polygons.append(Polygon([(v[0],v[1]) for v in tri]))
        return unary_union(polygons)

    for chosen_t, actual_t in ((None,3),(2,2),(4,4)):
        result = api.resolve_wire_pull_rear_flat_cover_check(snapshot, cover_thickness_mm=chosen_t)
        g = result.geometry
        assert tuple(p.part_key for p in g.parts) == ('box_body','head','tail','lid','rear_flat_cover')
        assert 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED' in result.diagnostics.warnings
        assert 'WIRE_PULL_REAR_FLAT_COVER_CHECK_ONLY' in result.diagnostics.warnings
        assert g.joints[:4] == original.joints
        j = g.joints[-1]
        assert (j.joint_id,j.subject_part,j.target_part,j.subject_region,j.target_region,
                j.relation.value,j.direction) == ('rear_flat_cover:rear','rear_flat_cover','box_body',
                                                 'inner','rear','OVERLAY','-Z')
        body, cover = g.part('box_body'), g.part('rear_flat_cover')
        b, c = (triangle_bounds(p.formed_world_triangles) for p in (body, cover))
        assert c[2] == pytest.approx((-111.5,-111.5+actual_t))
        assert b[2] == pytest.approx((c[2][1],108.5))
        assert (c[0][1]-c[0][0],c[1][1]-c[1][0]) == pytest.approx((635,409))
        assert cover.render_data.material.area == pytest.approx(635*409)
        assert not cover.render_data.fold_guides
        assert len(cover.render_data.scene.primitives) == 1
        assert cover.render_data.metadata['formed_geometry_verified'] is False
        bounds = triangle_bounds(tuple(tri for p in g.parts for tri in p.formed_world_triangles))
        assert tuple(hi-lo for lo,hi in bounds) == pytest.approx((637,411,223))
        for part in g.parts:
            assert diagnose_world_mesh_triangle_edge_incidence(part.formed_world_triangles).edges_manifold_closed
            if part.part_key != 'rear_flat_cover':
                assert triangle_bounds(part.formed_world_triangles)[2][0] >= c[2][1]-1e-6
        host, inner = skin(body,c[2][1],-1), skin(cover,c[2][1],1)
        assert inner.contains_properly(opening)
        assert host.intersection(opening).area < 1e-6
        contact = host.intersection(inner)
        assert contact.area > 0
        assert opening.boundary.difference(contact.boundary.buffer(1e-6)).length < 1e-6
        assert g.part('lid').formed_world_triangles == original.part('lid').formed_world_triangles
        assert g.part('lid').render_data.material.equals(original.part('lid').render_data.material)
        print('CHECK rear_t',actual_t,'contact_area_mm2',contact.area,'body_Z',b[2],'cover_Z',c[2], 'D',bounds[2][1]-bounds[2][0])
    assert snapshot == before and path.read_bytes() == saved_bytes
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker == 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
    final = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=original_snapshot)).geometry
    assert final.joints == original.joints
    assert tuple((p.part_key,p.formed_world_triangles,p.x_profile,p.y_profile,p.render_data.material.wkb)
                 for p in final.parts) == tuple((p.part_key,p.formed_world_triangles,p.x_profile,p.y_profile,p.render_data.material.wkb)
                 for p in original.parts)


def test_rear_flat_cover_check_requires_explicit_opening_and_valid_thickness():
    import pytest
    spec = WirePullBoxSpec(637,411,223,3)
    proposal = api.propose_wire_pull_holes(spec)
    source = api.build_wire_pull_project_snapshot(spec,proposal)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_OPENING_SOURCE_REQUIRED'):
        api.resolve_wire_pull_rear_flat_cover_check(source)
    opened = api.set_wire_pull_rear_opening(proposal,flat_bounds=(400,150,500,210))
    source = api.build_wire_pull_project_snapshot(spec,opened)
    for t in (0,-1,True,float('nan')):
        with pytest.raises(ValueError,match='rear_cover_thickness'):
            api.resolve_wire_pull_rear_flat_cover_check(source,cover_thickness_mm=t)
    # Impossible body depth must fail at the original physical solver, not be clamped.
    with pytest.raises(ValueError,match='body_outside_depth'):
        api.resolve_wire_pull_rear_flat_cover_check(source,cover_thickness_mm=223)
    both = api.set_wire_pull_head_opening(opened,flat_bounds=(250,100,300,140))
    both_source = api.build_wire_pull_project_snapshot(spec,both)
    with pytest.raises(ValueError,match='WIRE_PULL_REAR_COVER_CHECK_OTHER_OPENINGS_UNSUPPORTED'):
        api.resolve_wire_pull_rear_flat_cover_check(both_source)


def _rear_project_source():
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2

    spec = WirePullBoxSpec(637, 411, 223, 3)
    manual = tuple((key, (
        CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(*hole),
                      source_type='MANUAL_'+key),
        CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(*mark),
                      layer='MARKING', source_type='MANUAL_'+key),
    )) for key, hole, mark in (
        ('box_body', (95.,100.), (170.,240.)),
        ('head', (300.,150.), (360.,180.)),
        ('tail', (310.,150.), (370.,180.)),
    ))
    proposal = api.propose_wire_pull_holes(spec, manual=manual)
    original = api.build_wire_pull_project_snapshot(spec, proposal)
    opened = api.set_wire_pull_rear_opening(proposal, flat_bounds=(400,150,500,210))
    return original, api.build_wire_pull_project_snapshot(spec, opened)


def _rear_project_geometry_signature(result):
    return (tuple((p.part_key, p.formed_world_triangles, p.render_data.material.wkb,
                   tuple(p.render_data.scene.primitives), p.x_profile, p.y_profile, p.mounting_faces)
                  for p in result.geometry.parts), result.geometry.joints, result.diagnostics.warnings)


def _rear_project_roundtrip(original, opened, tmp_path):
    from copy import deepcopy
    from hashlib import sha256
    import json
    import pytest
    from phase6_project_controller import Phase6ProjectController
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    from ae_engine.assembly_geometry_primitives import triangle_bounds
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union

    def controller():
        return Phase6ProjectController(read_project=read_project, write_project=write_project,
                                      schema=PROJECT_SCHEMA)
    edit = api.edit_wire_pull_rear_flat_cover_source
    original_before, opened_before = deepcopy(original), deepcopy(opened)
    original_path = write_project(tmp_path/'no-cover.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':original})
    old_bytes = original_path.read_bytes()
    assert read_project(original_path)['snapshot'] == original
    assert original['wire_pull_standard']['version'] == opened['wire_pull_standard']['version'] == 1
    assert 'rear_flat_cover' not in original['wire_pull_standard']
    assert 'rear_flat_cover_thickness_mm' not in original['wire_pull_standard']['spec']
    old_result = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=original))
    opening_result = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=opened))
    rear = next(f for f in opening_result.geometry.part('box_body').mounting_faces if f.face_id=='rear')
    u0,v0,_,_ = rear.flat_bounds
    x,y,_ = rear.world_origin
    aperture = box(x+400-u0,y+150-v0,x+500-u0,y+210-v0)
    path = write_project(tmp_path/'opening.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':opened})
    ctl = controller()
    ctl.load_wire_pull_preview(path)
    # Preview is detached; an actual save while draft is open keeps the committed v1 source.
    draft = ctl.begin_designer(ctl.committed_snapshot)
    default = edit(draft, enabled=True)
    assert default['wire_pull_standard']['rear_flat_cover']['thickness_mm'] == 3
    ctl.save(tmp_path/'cancel-draft.p6fold', ctl.committed_snapshot)
    assert read_project(tmp_path/'cancel-draft.p6fold')['snapshot'] == opened
    assert ctl.cancel_designer() == opened
    assert ctl.committed_snapshot() == opened
    # Confirm independently specified thickness, then save/load through the actual file codec.
    ctl.begin_designer(ctl.committed_snapshot)
    two = edit(ctl.draft_snapshot(), enabled=True, cover_thickness_mm=2)
    ctl.confirm_designer(two)
    first_result = ctl.resolve_committed_source_geometry()
    saved = ctl.save(tmp_path/'installed-2.p6fold', ctl.committed_snapshot)
    reopened = controller()
    committed, proposal, renders = reopened.load_wire_pull_preview(saved)
    assert committed == two and proposal.spec.rear_flat_cover_thickness_mm == 2
    assert tuple(k for k,_ in renders) == ('box_body','head','tail','lid','rear_flat_cover')
    assert _rear_project_geometry_signature(reopened.resolve_committed_source_geometry()) == _rear_project_geometry_signature(first_result)
    raw = json.loads(open(saved, encoding='utf-8').read())
    assert raw['schema'] == PROJECT_SCHEMA and raw['final_geometry'] == {}
    cover = raw['snapshot']['wire_pull_standard']['rear_flat_cover']
    assert cover == {'part_key':'rear_flat_cover', 'host_part':'box_body', 'host_face':'rear',
                     'opening_source':'WIRE_PULL:box_body:rear:cover_opening', 'form':'flat_overlay','thickness_mm':2}
    assert raw['snapshot']['wire_pull_standard']['version'] == 2
    assert 'rear_flat_cover_thickness_mm' not in raw['snapshot']['wire_pull_standard']['spec']
    assert two['wire_pull_standard']['manual'] == opened['wire_pull_standard']['manual']
    assert two['wire_pull_standard']['identity']['holes'] == original['wire_pull_standard']['identity']['holes']
    # Cancel a change to already-committed cover thickness.
    reopened.begin_designer(reopened.committed_snapshot)
    four = edit(reopened.draft_snapshot(), enabled=True, cover_thickness_mm=4)
    assert reopened.cancel_designer() == two
    assert reopened.committed_snapshot() == two
    reopened.begin_designer(reopened.committed_snapshot)
    reopened.confirm_designer(four)
    second_result = reopened.resolve_committed_source_geometry()
    saved4 = reopened.save(tmp_path/'installed-4.p6fold', reopened.committed_snapshot)
    ctl4 = controller(); s4,p4,r4 = ctl4.load_wire_pull_preview(saved4)
    assert s4 == four and p4.spec.rear_flat_cover_thickness_mm == 4
    assert _rear_project_geometry_signature(ctl4.resolve_committed_source_geometry()) == _rear_project_geometry_signature(second_result)
    assert four['wire_pull_standard']['manual'] == opened['wire_pull_standard']['manual']
    for thickness, result in ((2,first_result),(4,second_result)):
        g = result.geometry
        cb = triangle_bounds(g.part('rear_flat_cover').formed_world_triangles)
        bb = triangle_bounds(g.part('box_body').formed_world_triangles)
        bounds = triangle_bounds(tuple(t for p in g.parts for t in p.formed_world_triangles))
        assert cb[2] == (-111.5,-111.5+thickness) and cb[2][1] == bb[2][0]
        assert tuple(hi-lo for lo,hi in bounds) == (637,411,223)
        assert g.part('lid').formed_world_triangles == old_result.geometry.part('lid').formed_world_triangles
        assert g.joints[:4] == old_result.geometry.joints
        host = []
        for tri in g.part('box_body').formed_world_triangles:
            if all(abs(p[2]-bb[2][0])<1e-6 for p in tri):
                a,b,c=tri
                if (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])<0:
                    host.append(Polygon([(p[0],p[1]) for p in tri]))
        skin = unary_union(host)
        assert skin.intersection(aperture).area < 1e-6
        assert aperture.boundary.difference(skin.boundary.buffer(1e-6)).length < 1e-6
        for key in ('box_body','head','tail','lid'):
            def manual_ink(part):
                return tuple(x for x in part.render_data.scene.primitives if str(getattr(x,'source_type','')).startswith('MANUAL'))
            assert manual_ink(g.part(key)) == manual_ink(old_result.geometry.part(key))
        assert 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED' in result.diagnostics.warnings
        print('REOPEN SOURCE', thickness, 'body Z', bb[2], 'cover Z', cb[2], 'total', bounds, 'opening XY', aperture.bounds, flush=True)
    # Use real existing P1 DXF writer once, then verify the installed source cannot overwrite.
    out = tmp_path/'existing-dxf'; out.mkdir()
    info = api.inspect_wire_pull_saved_export(original_path)
    assert info.manufacturing_blocker is None
    api.save_wire_pull_saved_project_dxf(original_path, out, expected_source_sha256=info.source_sha256)
    def dxfs():
        return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.glob('*.dxf')}
    before = dxfs(); assert set(before) == {'box_body.dxf','head.dxf','tail.dxf','lid.dxf'}
    blocked = api.inspect_wire_pull_saved_export(saved4, expected_snapshot=four)
    assert blocked.manufacturing_blocker == 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'):
        api.save_wire_pull_saved_project_dxf(saved4, out, expected_source_sha256=blocked.source_sha256, overwrite=True)
    assert dxfs() == before
    # Withdrawing the cover removes only the cover-owned original rear opening.
    ctl4.begin_designer(ctl4.committed_snapshot)
    removed = edit(ctl4.draft_snapshot(), enabled=False)
    assert removed == original
    assert ctl4.cancel_designer() == four
    ctl4.begin_designer(ctl4.committed_snapshot)
    ctl4.confirm_designer(removed)
    withdrawn = ctl4.save(tmp_path/'withdrawn.p6fold', ctl4.committed_snapshot)
    final = controller(); final.load_wire_pull_preview(withdrawn)
    assert final.committed_snapshot() == original
    assert _rear_project_geometry_signature(final.resolve_committed_source_geometry()) == _rear_project_geometry_signature(old_result)
    assert original_path.read_bytes() == old_bytes and dxfs() == before
    assert original == original_before and opened == opened_before
    print('PROJECT ROUNDTRIP: detached cancel/confirm/save/open 2→4, same rear opening, three manual CUTTING/MARKING pairs, original 16 member owners, selective withdrawal restores exact v1, old 4 DXF SHA/mtime unchanged', flush=True)


def test_rear_flat_cover_project_source_confirm_cancel_save_open(tmp_path):
    _rear_project_roundtrip(*_rear_project_source(), tmp_path)


def test_rear_flat_cover_project_source_rejects_tamper_and_legacy_downgrade(tmp_path):
    import pytest
    from copy import deepcopy
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    original, opened = _rear_project_source()
    edit = api.edit_wire_pull_rear_flat_cover_source
    installed = edit(opened, enabled=True, cover_thickness_mm=2)
    path = write_project(tmp_path/'protected.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':installed})
    before = path.read_bytes()
    for field, bad in [('host_part','lid'),('host_face','left'),('form','inset'),('opening_source','manual'),('part_key','other'),('thickness_mm',True),('thickness_mm',0)]:
        malformed = deepcopy(installed); malformed['wire_pull_standard']['rear_flat_cover'][field] = bad
        with pytest.raises(ValueError):
            write_project(path, {'schema':PROJECT_SCHEMA,'snapshot':malformed})
        assert path.read_bytes() == before
    malformed = deepcopy(installed); malformed['wire_pull_standard']['version'] = 1
    with pytest.raises(ValueError, match='WIRE_PULL_PROJECT_SOURCE_INVALID'):
        write_project(path, {'schema':PROJECT_SCHEMA,'snapshot':malformed})
    malformed = deepcopy(installed); malformed['wire_pull_standard']['manual'] = original['wire_pull_standard']['manual']
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_OPENING_SOURCE_REQUIRED'):
        write_project(path, {'schema':PROJECT_SCHEMA,'snapshot':malformed})
    malformed = deepcopy(installed); malformed['wire_pull_standard']['rear_flat_cover']['mesh'] = []
    with pytest.raises(ValueError, match='WIRE_PULL_PROJECT_SOURCE_INVALID'):
        write_project(path, {'schema':PROJECT_SCHEMA,'snapshot':malformed})
    proposal,_ = api.restore_wire_pull_project_snapshot(installed)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED'):
        api.build_wire_pull_project_snapshot(proposal.spec, proposal)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED'):
        api.open_wire_pull_manual_hole_editor(installed,'box_body')
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED'):
        api.resolve_standard_cabinet_topology(proposal.spec)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED'):
        edit(opened, enabled=False)
    assert path.read_bytes() == before and read_project(path)['snapshot'] == installed
    print('PROJECT NEGATIVE: wrong owner/form/thickness, missing opening, version downgrade, injected mesh and legacy source edits rejected; prior file byte-identical',flush=True)


def _exercise_rear_fixed_check(saved_path, old_dxfs):
    from copy import deepcopy
    from hashlib import sha256
    from math import dist
    from pathlib import Path
    import pytest
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from ae_engine.sheetmetal_feature_core import CircleFeature, ProfileFeature
    from ae_engine.cabinet_types.wire_pull_holes import _feature_footprint, _world
    from phase6_project_file import read_project

    s = read_project(saved_path)['snapshot']
    original = deepcopy(s)
    before = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=s)).geometry
    fingerprint = lambda p: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
    prior_files = {p: fingerprint(p) for p in (Path(saved_path), *Path(old_dxfs).glob('*.dxf'))}
    assert len(prior_files) == 5
    result = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(s, ('box_body','rear'))
    assert result.joint_id == 'rear_flat_cover:rear' and result.pitch_mm == 500
    assert result.support_bounds_xy == (-315.5,-204.5,315.5,204.5)
    assert result.opening_bounds_xy == pytest.approx((-154.5,-55.5,-54.5,4.5))
    assert len(result.existing_member_ids) == 16
    assert result.existing_member_ids == tuple(tuple(row) for row in original['wire_pull_standard']['identity']['holes'])
    assert len(result.members) == 8
    assert result.geometry.joints == before.joints
    assert 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED' in result.warnings
    for key in ('head','tail','lid'):
        assert result.geometry.part(key) == before.part(key)
    pairs = tuple(zip(result.members[::2],result.members[1::2]))
    assert len({a.group_id for a,b in pairs}) == 4
    assert [b.feature.rotation_deg for a,b in pairs] == [0,90,0,90]
    for a,b in pairs:
        assert a.group_id == b.group_id and a.kind == b.kind == 'fixed'
        assert (a.part_key,a.face_id,b.part_key,b.face_id) == ('box_body','rear','rear_flat_cover','outer')
        assert a.world[:2] == b.world[:2] and a.world[2] != b.world[2]
        assert isinstance(a.feature,CircleFeature) and a.feature.diameter == 5.3
        assert isinstance(b.feature,ProfileFeature)
        assert max(p.x for p in b.feature.points)-min(p.x for p in b.feature.points) == pytest.approx(13)
        assert max(p.y for p in b.feature.points)-min(p.y for p in b.feature.points) == pytest.approx(9)
        assert a.feature.layer == b.feature.layer == 'CUTTING'
        print('PAIR',a.group_id,'host',a.world,'UV',a.feature.offset,'slot',b.world,'UV',b.feature.offset,'angle',b.feature.rotation_deg)
    distances = [dist(a.world,b.world) for a,b in zip(result.members[::2],result.members[2::2]+result.members[:1])]
    assert max(distances) <= 500
    print('ACTUAL ADJACENT CENTERS',distances)
    for key in ('box_body','rear_flat_cover'):
        old,new = before.part(key),result.geometry.part(key)
        assert old.render_data.fold_guides == new.render_data.fold_guides
        old_scene = tuple(old.render_data.scene.primitives)
        assert tuple(new.render_data.scene.primitives[:len(old_scene)]) == old_scene
        rows = [m for m in result.members if m.part_key==key]
        cut = unary_union([_feature_footprint(m.feature,0.,0.) for m in rows])
        # The real canonical CUTTING scene and perforated 3D outer skin lose
        # precisely the proposed footprints; no original cutting/ink removed.
        assert old.render_data.material.difference(new.render_data.material).symmetric_difference(cut).area < 1e-6
        f = next(f for f in new.mounting_faces if f.face_id == rows[0].face_id)
        def skin(part):
            return unary_union([Polygon([q[:2] for q in tri]) for tri in part.formed_world_triangles
                                if all(abs(q[2]-f.world_origin[2])<1e-6 for q in tri)])
        projected = unary_union([Polygon([_world(f,u,v)[:2] for u,v in _feature_footprint(m.feature,0.,0.).exterior.coords]) for m in rows])
        assert skin(old).difference(skin(new)).symmetric_difference(projected).area < 1e-6
        print('CUTTING',key,'area',cut.area,'remaining min flat clearance',min(old.render_data.material.boundary.distance(_feature_footprint(m.feature,0.,0.)) for m in rows))
    receipt=api.inspect_wire_pull_saved_export(saved_path)
    assert receipt.manufacturing_blocker == 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
    with pytest.raises(ValueError,match=receipt.manufacturing_blocker):
        api.save_wire_pull_saved_project_dxf(saved_path,old_dxfs,expected_source_sha256=receipt.source_sha256,overwrite=True)
    assert s == original and read_project(saved_path)['snapshot'] == original
    assert {p:fingerprint(p) for p in prior_files} == prior_files
    print('ORIGINAL 16 MEMBERS, SOURCE, 4 DXF SHA/MTIME, DXF GATE PASS')
    return result


def test_rear_fixed_pair_check_uses_actual_saved_rim_and_canonical_cutting(tmp_path):
    from phase6_project_file import PROJECT_SCHEMA, write_project
    bare, opening = _rear_project_source()
    installed = api.edit_wire_pull_rear_flat_cover_source(opening, enabled=True, cover_thickness_mm=4)
    path=write_project(tmp_path/'installed.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':installed})
    base=write_project(tmp_path/'p1.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':bare})
    old=tmp_path/'old-dxf';old.mkdir()
    receipt=api.inspect_wire_pull_saved_export(base)
    api.save_wire_pull_saved_project_dxf(base,old,expected_source_sha256=receipt.source_sha256)
    _exercise_rear_fixed_check(path,old)


def test_rear_fixed_pair_check_rejects_wrong_owner_conflicts_and_narrow_rim():
    from copy import deepcopy
    from dataclasses import replace
    from math import dist
    import pytest
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from ae_engine.cabinet_types.wire_pull_holes import REAR_OPENING
    bare, opening = _rear_project_source()
    installed = api.edit_wire_pull_rear_flat_cover_source(opening,enabled=True,cover_thickness_mm=4)
    check=api.propose_wire_pull_rear_flat_cover_fixed_holes_check
    identity=('box_body','rear')
    for wrong in (('box_body','left'),('rear_flat_cover','outer'),('lid','outer')):
        with pytest.raises(ValueError,match='WIRE_PULL_REAR_FIXED_FACE_REQUIRED'):
            check(installed,wrong)
    with pytest.raises(ValueError,match='WIRE_PULL_REAR_FIXED_INSTALLED_SOURCE_REQUIRED'):
        check(opening,identity)
    bad=deepcopy(installed);bad['wire_pull_standard']['rear_flat_cover']['host_face']='right'
    with pytest.raises(ValueError,match='WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID'):
        check(bad,identity)
    p,_=api.restore_wire_pull_project_snapshot(opening)
    # Explicit operator-authored pre-existing features in the real source.
    # Existing four-part UV is preserved by the cover source transaction.
    for layer,error in (('CUTTING','EXISTING_CUTTING_OR_MATERIAL'),('MARKING','EXISTING_MARKING_OR_BLIND_HOLE')):
        feature=CircleFeature(2.,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(315.5,75.5),layer=layer,source_type='MANUAL_body')
        manual=tuple((key,(*rows,feature) if key=='box_body' else rows) for key,rows in p.manual)
        changed=api.propose_wire_pull_holes(p.spec,p.options,manual=manual)
        assert not changed.conflicts,changed.conflicts
        source=api.build_wire_pull_project_snapshot(p.spec,changed)
        source=api.edit_wire_pull_rear_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
        prior=deepcopy(source)
        with pytest.raises(ValueError,match=error) as exc:check(source,identity)
        assert source==prior
        print('PROTECTED',layer,str(exc.value))
    # 3 mm retained unbent strip: valid opening/overlay, insufficient full slot.
    narrow=api.set_wire_pull_rear_opening(p,flat_bounds=(242,150,342,210))
    source=api.build_wire_pull_project_snapshot(p.spec,narrow)
    source=api.edit_wire_pull_rear_flat_cover_source(source,enabled=True,cover_thickness_mm=4)
    with pytest.raises(ValueError,match='MATERIAL_INSUFFICIENT|EXISTING_CUTTING_OR_MATERIAL') as exc:
        check(source,identity)
    print('NARROW RIM',str(exc.value))
    # Exercise actual pitch subdivision (operator changes the existing default
    # setting before installing). Rear cycle counts are even and corner unique.
    options=replace(p.options,defaults=replace(p.options.defaults,fixed_pitch=200))
    changed=api.propose_wire_pull_holes(p.spec,options,manual=p.manual)
    assert not changed.conflicts,changed.conflicts
    source=api.edit_wire_pull_rear_flat_cover_source(api.build_wire_pull_project_snapshot(p.spec,changed),enabled=True,cover_thickness_mm=4)
    result=check(source,identity)
    rows=result.members[::2]
    assert len(rows)>4 and len({m.world for m in rows})==len(rows)
    assert max(dist(a.world,b.world) for a,b in zip(rows,rows[1:]+rows[:1]))<=200
    assert [m.feature.rotation_deg for m in result.members[1::2]]==[90*(i%2) for i in range(len(rows))]
    print('CONFIRMED PITCH 200',len(rows),'pairs')
