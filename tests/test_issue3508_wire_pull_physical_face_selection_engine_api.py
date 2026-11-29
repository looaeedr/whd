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
        ('lid', 'outer'), ('head', 'outer'), ('tail', 'outer'),
        ('box_body', 'rear'),
        ('box_body', 'left'), ('box_body', 'right'),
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
