"""Explicit formal confirmation for right-only seals on an opposed cover pair."""
from copy import deepcopy

from ..project_feature_codec import _decode, _encode
from ..sheetmetal_drawing import CirclePrimitive
from . import wire_pull_opposed_right_seal_project as check_owner
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY, _resolved_geometry, _restore_project, _strict_record

VERSION = 29
RECORD = 'opposed_right_seal_manufacturing'
IDENTITY = ('box_body', 'right')
_PREFIX = 'WIRE_PULL_OPPOSED_RIGHT_SEAL_MANUFACTURING_'
CHANGED = _PREFIX + 'SOURCE_CHANGED'
COMPOSED_REQUIRED = _PREFIX + 'COMPOSED_DXF_REQUIRED'


def _confirmed_check(snapshot):
    source = deepcopy(_decode(snapshot))
    _strict_record(source, ('model', KEY))
    record = source[KEY]
    if type(record) is not dict or type(record.get('version')) is not int or record['version'] != VERSION:
        raise ValueError(_PREFIX + 'PROJECT_REQUIRED')
    consent = _strict_record(record.pop(RECORD, None),
                             ('identity', 'confirmed_check_sha256', 'record_sha256'))
    record['version'] = check_owner.VERSION
    expected = {'identity': list(IDENTITY), 'confirmed_check_sha256': _digest(source)}
    if consent != {**expected, 'record_sha256': _digest(expected)}:
        raise ValueError(CHANGED)
    return source


def validate(snapshot):
    checked = _confirmed_check(snapshot)
    base, seal, preview = check_owner.validate(checked)
    if not seal['enabled']:
        raise ValueError(_PREFIX + 'ENABLED_SEAL_REQUIRED')
    return base, preview


def confirm(snapshot, *, expected_snapshot, identity, manufacturing_confirmed):
    if expected_snapshot is None or _encode(snapshot) != _encode(expected_snapshot):
        raise ValueError(CHANGED)
    if identity != IDENTITY:
        raise ValueError(_PREFIX + 'FACE_REQUIRED')
    if manufacturing_confirmed is not True:
        raise ValueError(_PREFIX + 'CONFIRMATION_REQUIRED')
    source = _decode(snapshot)
    raw = source.get(KEY) if type(source) is dict else None
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != check_owner.VERSION:
        raise ValueError(_PREFIX + 'CHECK_SOURCE_REQUIRED')
    consent = {'identity': list(identity), 'confirmed_check_sha256': _digest(source)}
    result = deepcopy(source)
    result[KEY].update(version=VERSION, **{RECORD: {**consent, 'record_sha256': _digest(consent)}})
    saved_export_rows(result)
    return result


def withdraw(snapshot, *, expected_snapshot):
    if expected_snapshot is None or _encode(snapshot) != _encode(expected_snapshot):
        raise ValueError(CHANGED)
    validate(snapshot)
    return _confirmed_check(snapshot)


def saved_export_rows(snapshot):
    return _qualify(*validate(snapshot))


def _qualify(base, preview):
    from ..assembly_geometry_primitives import triangle_bounds
    from .wire_pull_saved_export import _validate_attached_cover_rows, _validate_saved_rows

    proposal, stock_renders, stock, fixed = _restore_project(base, return_fixed_holes=True)
    _validate_saved_rows(proposal, stock_renders, stock, fixed, snapshot=base)
    before = _resolved_geometry(stock)
    after = preview.check.geometry
    def bounds(geometry):
        return triangle_bounds(tuple(t for part in geometry.parts for t in part.formed_world_triangles))
    expected_keys = ('box_body', 'head', 'tail', 'lid', 'left_flat_cover', 'right_flat_cover')
    if (tuple(p.part_key for p in after.parts) != expected_keys or before.joints != after.joints
            or bounds(before) != bounds(after)):
        raise ValueError(CHANGED)
    pairs = preview.check.pairs
    if (len(pairs) != 2 or any(
        pair.host_feature.diameter != 13. or pair.cover_feature.diameter != 16.
        or pair.host_world[1:] != pair.cover_world[1:] or pair.cover_world[0] <= pair.host_world[0]
        for pair in pairs
    )):
        raise ValueError(CHANGED)

    added_diameters = {'box_body': 13., 'right_flat_cover': 16.}
    for part in after.parts:
        original = before.part(part.part_key)
        if part.part_key not in added_diameters:
            if part != original:
                raise ValueError(CHANGED)
            continue
        old, new = original.render_data.scene.primitives, part.render_data.scene.primitives
        added = tuple(primitive for primitive in new if primitive not in old)
        if (len(new) != len(old) + 2 or any(p not in new for p in old) or len(added) != 2
                or any(not isinstance(p, CirclePrimitive) or p.layer != 'CUTTING'
                       or p.radius * 2. != added_diameters[part.part_key] for p in added)):
            raise ValueError(CHANGED)

    left = next(j for j in before.joints if j.subject_part == 'left_flat_cover')
    right = next(j for j in before.joints if j.subject_part == 'right_flat_cover')
    renders = tuple((part.part_key, part.render_data) for part in after.parts)
    spec = proposal.spec
    rows = _validate_attached_cover_rows(
        after, renders, before, cover_joint=right, cover_thickness=spec.right_flat_cover_thickness_mm,
        body_thickness=spec.thickness, additional_covers=((left, spec.left_flat_cover_thickness_mm),),
    )
    return proposal, renders, after, rows


def project_workspace(snapshot):
    from .wire_pull_project import project_wire_pull_opening_controls

    base, preview = validate(snapshot)
    _, bounds = project_wire_pull_opening_controls(base)
    proposal, _, geometry, _ = _qualify(base, preview)
    return check_owner._workspace(proposal, geometry, bounds)


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Rebind old consent only after proving the same physical seal pair."""
    checked = _confirmed_check(snapshot)
    base, row, prior = check_owner.validate(checked)
    if not row['enabled']:
        raise ValueError(_PREFIX + 'ENABLED_SEAL_REQUIRED')
    _qualify(base, prior)
    proposal, edited_check, edited_base, current = check_owner._replay_validated_hole_defaults(
        base, row, prior, defaults=defaults, anchor_faces=anchor_faces)
    _qualify(edited_base, current)
    consent = deepcopy(_decode(snapshot)[KEY][RECORD])
    consent['confirmed_check_sha256'] = _digest(edited_check)
    consent['record_sha256'] = _digest({k: v for k, v in consent.items() if k != 'record_sha256'})
    result = deepcopy(edited_check)
    result[KEY].update(version=VERSION, **{RECORD: consent})
    return proposal, result
