"""Three-opening independent cover transaction, source-only CHECK."""
from copy import deepcopy
from dataclasses import dataclass, replace
from ..project_feature_codec import _decode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_holes import left_split_openings
from .wire_pull_independent_cover_check import _parse_placements, _solve
from .wire_pull_independent_cover_project import _proposal, _require_current, _rows
from .wire_pull_project import KEY, _strict_record

VERSION = 19
RECORD = 'left_three_independent_cover_check'
BLOCKER = 'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVERS_CHECK_ONLY'
CHANGED = 'WIRE_PULL_THREE_COVER_SOURCE_CHANGED'


def _pack(base, rows):
    result = deepcopy(base)
    ids = [key for key, _ in left_split_openings(_proposal(base))]
    body = {'base_sha256': _digest(base), 'opening_ids': ids, 'placements': rows}
    result[KEY]['version'] = VERSION
    result[KEY][RECORD] = {**body, 'record_sha256': _digest(body)}
    return result


def confirm(snapshot, *, expected_snapshot, identity, placements):
    _require_current(snapshot, expected_snapshot)
    if identity != ('box_body', 'left'):
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_FACE_REQUIRED')
    decoded = _decode(snapshot)
    if isinstance(decoded.get(KEY), dict) and decoded[KEY].get('version') == VERSION:
        base, previous = validate(decoded)
        incoming = _parse_placements(placements, three_replay=True)
        if len(incoming) != 1:
            raise ValueError('WIRE_PULL_THREE_COVER_REATTACH_ONE_REQUIRED')
        opening_id = next(iter(incoming))
        if opening_id in previous.opening_ids:
            raise ValueError('WIRE_PULL_THREE_COVER_ALREADY_INSTALLED')
        proposal = _proposal(base)
        if opening_id not in dict(left_split_openings(proposal)):
            raise ValueError('WIRE_PULL_INDEPENDENT_COVER_OPENING_IDS_CHANGED')
        existing = _parse_placements(decoded[KEY][RECORD]['placements'], three_replay=True)
        combined = {**existing, **incoming}
        check = _solve(proposal, combined, _digest(base), three_replay=True)
        old_geometry, new_geometry = previous.geometry, check.geometry
        for part in old_geometry.parts:
            if new_geometry.part(part.part_key) != part:
                raise ValueError('WIRE_PULL_THREE_COVER_EXISTING_GEOMETRY_CHANGED')
        if any(joint not in new_geometry.joints for joint in old_geometry.joints):
            raise ValueError('WIRE_PULL_THREE_COVER_EXISTING_GEOMETRY_CHANGED')
        result = _pack(base, _rows(combined, check))
        validate(result)
        return result
    base = decoded
    proposal = _proposal(base)
    inputs = _parse_placements(placements, detached=True)
    if len(inputs) != 3:
        raise ValueError('WIRE_PULL_THREE_COVER_PLACEMENTS_REQUIRED')
    check = _solve(proposal, inputs, _digest(base), detached=True)
    return _pack(base, _rows(inputs, check))


def validate(snapshot):
    base = deepcopy(_decode(snapshot))
    _strict_record(base, ('model', KEY))
    raw = base[KEY]
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw.get('version') != VERSION:
        raise ValueError('WIRE_PULL_THREE_COVER_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    _strict_record(row, ('base_sha256', 'opening_ids', 'placements', 'record_sha256'))
    raw['version'] = 1
    digest = _digest(base)
    if row['base_sha256'] != digest or row['record_sha256'] != _digest({k:v for k,v in row.items() if k != 'record_sha256'}):
        raise ValueError(CHANGED)
    proposal = _proposal(base)
    ids = [key for key, _ in left_split_openings(proposal)]
    if len(ids) != 3 or row['opening_ids'] != ids:
        raise ValueError(CHANGED)
    inputs = _parse_placements(row['placements'], three_replay=True)
    check = _solve(proposal, inputs, digest, three_replay=True)
    if row['placements'] != _rows(inputs, check):
        raise ValueError(CHANGED)
    return base, check


def withdraw(snapshot, *, expected_snapshot, opening_id):
    _require_current(snapshot, expected_snapshot)
    base, check = validate(snapshot)
    if opening_id not in check.opening_ids:
        raise ValueError('WIRE_PULL_INDEPENDENT_COVER_OPENING_IDS_CHANGED')
    rows = [deepcopy(row) for row in _decode(snapshot)[KEY][RECORD]['placements'] if row[0] != opening_id]
    result = _pack(base, rows) if rows else base
    if rows:
        validate(result)
    return result


@dataclass(frozen=True)
class _SelectionReceipt:
    source_sha256: str


def _workspace_source(snapshot):
    """Select the exact source owner; only the writer grants export qualification."""
    raw = snapshot.get(KEY, {})
    version = raw.get('version') if isinstance(raw, dict) else None
    if version == 27:
        from .wire_pull_three_cover_manufacturing_project import validate_withdrawal
        base, _, check = validate_withdrawal(snapshot)
        return base, check, 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_SAVED_EXPORT_REQUIRES_VALIDATION'
    if version == 22:
        from .wire_pull_three_cover_manufacturing_project import validate as formal
        _, original, check = formal(snapshot)
        base, _ = validate(original)
        return base, check, 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_SAVED_EXPORT_REQUIRES_VALIDATION'
    if version == 21:
        from .wire_pull_three_cover_fixed_pair_project import BLOCKER as pair_blocker, validate as paired
        original, check = paired(snapshot)
        base, _ = validate(original)
        return base, check, pair_blocker
    base, check = validate(snapshot)
    return base, check, BLOCKER


def _with_selection_receipt(snapshot, check):
    receipt = _SelectionReceipt(_digest(_decode(snapshot)))
    geometry = replace(check.geometry, diagnostics=(*check.geometry.diagnostics, receipt))
    return replace(check, geometry=geometry)


def project_selection(snapshot):
    _, check, _ = _workspace_source(snapshot)
    return _with_selection_receipt(snapshot, check)


def pick_face(snapshot, geometry, ray_origin, ray_direction):
    """Pick a replayed v19 cover outer face or the actual left host skin."""
    from math import sqrt
    from .wire_pull_face_selection import (_vector3, _dot, _triangle_hit,
        _validated_scene_triangles, _face_contains_point, _subtract, _cross)
    check = project_selection(snapshot)
    if geometry != check.geometry:
        raise ValueError('WIRE_PULL_THREE_COVER_VIEW_SOURCE_CHANGED')
    origin = _vector3(ray_origin, 'origin')
    direction = _vector3(ray_direction, 'direction')
    length = sqrt(_dot(direction, direction))
    if length <= 1e-9:
        raise ValueError('WIRE_PULL_FACE_SELECTION_RAY_INVALID: direction')
    direction = tuple(v / length for v in direction)
    triangles = _validated_scene_triangles(geometry)
    if triangles is None:
        return None
    hits = [(hit, key, tri) for key, tri in triangles
            if (hit := _triangle_hit(origin, direction, tri)) is not None]
    if not hits:
        return None
    distance, key, tri = min(hits, key=lambda item: item[0])
    point = tuple(origin[i] + distance*direction[i] for i in range(3))
    candidates = [(('left_independent_cover', opening_id),
                   geometry.part('left_independent_cover:' + opening_id))
                  for opening_id in check.opening_ids]
    candidates.append((('box_body', 'left'), geometry.part('box_body')))
    for identity, part in candidates:
        if key != part.part_key:
            continue
        face_id = 'left' if identity[0] == 'box_body' else 'outer'
        faces = [f for f in part.mounting_faces if f.face_id == face_id]
        if len(faces) != 1 or not _face_contains_point(faces[0], point):
            return None
        a,b,c = tri
        if _dot(_cross(_subtract(b,a), _subtract(c,a)), faces[0].outward_normal) <= 0:
            return None
        return identity
    return None


def workspace_view(snapshot, *, include_envelope=False):
    """Replay the saved three-cover source into the existing workspace."""
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    from .wire_pull_project import project_wire_pull_opening_controls
    base, check, warning = _workspace_source(snapshot)
    check = _with_selection_receipt(snapshot, check)
    proposal, bounds = project_wire_pull_opening_controls(base)
    view = ManufacturingResolveResult(check.geometry,
        ManufacturingDiagnosticsResult(warnings=(warning,)), ManufacturingMutationResult(),
        ManufacturingEffects(), ManufacturingCacheReceipt())
    if not include_envelope:
        return proposal, view, bounds
    return proposal, view, bounds, _envelope(check.geometry, proposal.spec.thickness)


def _envelope(geometry, thickness):
    from ..assembly_geometry_primitives import triangle_bounds
    bounds_3d = triangle_bounds(tuple(t for p in geometry.parts for t in p.formed_world_triangles))
    return (*(hi-lo for lo,hi in bounds_3d), thickness)


def selection_part(snapshot, geometry, identity):
    """Return a render part only for a current source-owned selection."""
    check = project_selection(snapshot)
    if geometry != check.geometry:
        raise ValueError('WIRE_PULL_THREE_COVER_VIEW_SOURCE_CHANGED')
    if identity == ('box_body', 'left'):
        return 'box_body'
    if (isinstance(identity, tuple) and len(identity) == 2
            and identity[0] == 'left_independent_cover' and identity[1] in check.opening_ids):
        return check.geometry.part('left_independent_cover:' + identity[1]).part_key
    return None


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Retain the exact installed opening identities and placement source."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, before = validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    old_row = snapshot[KEY][RECORD]
    result = _pack(edited, old_row["placements"])
    _, after = validate(result)
    if (result[KEY][RECORD]["opening_ids"] != old_row["opening_ids"]
            or after.opening_ids != before.opening_ids
            or after.geometry.joints != before.geometry.joints):
        raise ValueError(CHANGED)
    return proposal, result
