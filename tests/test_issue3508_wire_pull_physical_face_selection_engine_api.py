"""The common Engine scene owns selectable wire-pull physical-face identity."""

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.manufacturing_contracts import ManufacturingResolveRequest


def _face_point(face):
    u0, v0, u1, v1 = face.flat_bounds
    return tuple(
        origin + ((u1 - u0) / 2) * u + ((v1 - v0) / 2) * v
        for origin, u, v in zip(face.world_origin, face.u_direction, face.v_direction)
    )


def test_wire_pull_selection_returns_only_visible_front_and_rear_face_ids():
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    geometry = api.resolve_manufacturing_request(
        ManufacturingResolveRequest(input_snapshot=snapshot)
    ).geometry
    identities = api.wire_pull_selectable_face_ids(geometry)
    assert identities == (('lid', 'outer'), ('box_body', 'rear'))

    topology = api.confirm_wire_pull_hole_topology(spec, proposal, manual=proposal.manual)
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

    # The back panel is physically behind the existing front cover. A ray from
    # the front through its projected centre must identify the cover first.
    rear = faces[('box_body', 'rear')]
    front = faces[('lid', 'outer')]
    rear_point = _face_point(rear)
    front_side = tuple(value + 500 * normal for value, normal in zip(rear_point, front.outward_normal))
    toward_rear = tuple(value - origin for value, origin in zip(rear_point, front_side))
    assert api.pick_wire_pull_selectable_face(geometry, front_side, toward_rear) == ('lid', 'outer')

    # A visible box-body side is not aliased to the rear face.
    side = faces[('box_body', 'left')]
    side_point = _face_point(side)
    side_origin = tuple(value + 100 * normal for value, normal in zip(side_point, side.outward_normal))
    side_direction = tuple(-value for value in side.outward_normal)
    assert api.pick_wire_pull_selectable_face(geometry, side_origin, side_direction) is None
