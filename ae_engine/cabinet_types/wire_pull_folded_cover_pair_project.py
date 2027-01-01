"""Source-only confirmed folded-cover pair; never a manufacturing receipt."""
from copy import deepcopy
from pathlib import Path

from ..assembly_joint import AssemblyJoint, AssemblyJointRelation
from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_pair_check import _resolve_snapshot
from .wire_pull_folded_cover_project import _digest
from .wire_pull_head_tail_flat_cover_project import _require_current
from .wire_pull_project import KEY, _strict_record
from .wire_pull_saved_export import _read_project_file

VERSION = 34
RECORD = 'folded_cover_fixed_pair_check'
BLOCKER = 'WIRE_PULL_FOLDED_COVER_PAIR_CHECK_ONLY'
_PREFIX = 'WIRE_PULL_FOLDED_COVER_PAIR_'
_IDENTITY = ('box_body', 'left')
_FIELDS = ('base_sha256', 'identity', 'group_id', 'overlay_joint',
           'host_feature', 'cover_feature', 'record_sha256')


def _replay(snapshot, row):
    if row['identity'] != list(_IDENTITY):
        raise ValueError(_PREFIX + 'SOURCE_REQUIRED')
    joint = row['overlay_joint']
    if not isinstance(joint, dict) or joint.get('relation') != AssemblyJointRelation.OVERLAY.value:
        raise ValueError(_PREFIX + 'OVERLAY_JOINT_CHANGED')
    return _resolve_snapshot(
        snapshot, row['base_sha256'], identity=_IDENTITY, group_id=row['group_id'],
        host_feature=_decode(row['host_feature']), cover_feature=_decode(row['cover_feature']),
        authorized_joint=joint,
    )


def confirm(project_path, *, expected_source_sha256, identity, group_id,
            host_feature, cover_feature, overlay_joint):
    """Stage one explicitly authored pair against an exact, saved v8 source."""
    if (type(expected_source_sha256) is not str or len(expected_source_sha256) != 64
            or any(c not in '0123456789abcdef' for c in expected_source_sha256)):
        raise ValueError('WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED')
    if identity != _IDENTITY:
        raise ValueError(_PREFIX + 'SOURCE_REQUIRED')
    if not isinstance(overlay_joint, AssemblyJoint):
        raise ValueError(_PREFIX + 'OVERLAY_JOINT_CHANGED')
    path = Path(project_path)
    digest, base = _read_project_file(path, expected_source_sha256)
    row = {
        'base_sha256': _digest(base), 'identity': list(identity), 'group_id': group_id,
        'overlay_joint': overlay_joint.to_dict(),
        'host_feature': host_feature, 'cover_feature': cover_feature,
    }
    _replay(base, row)
    row['record_sha256'] = _digest(row)
    candidate = deepcopy(base)
    candidate[KEY].update(version=VERSION, **{RECORD: row})
    _read_project_file(path, digest)
    return candidate


def validate(snapshot):
    """Rebuild the validated CHECK from the same material, not a saved scene."""
    _strict_record(snapshot, ('model', KEY))
    raw = deepcopy(snapshot[KEY])
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError(_PREFIX + 'PROJECT_REQUIRED')
    row = _strict_record(raw.pop(RECORD, None), _FIELDS)
    if row['record_sha256'] != _digest({key: value for key, value in row.items()
                                       if key != 'record_sha256'}):
        raise ValueError(_PREFIX + 'RECORD_CHANGED')
    raw['version'] = 8
    base = {'model': snapshot['model'], KEY: raw}
    if _digest(base) != row['base_sha256']:
        raise ValueError(_PREFIX + 'SOURCE_CHANGED')
    return base, _replay(base, row)


def withdraw(snapshot, *, expected_snapshot):
    """Withdraw only the pair and return exactly the original v8 CHECK."""
    _require_current(snapshot, expected_snapshot)
    return validate(_decode(_encode(snapshot)))[0]


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Keep the original authored pair and replay its existing physical proof."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, before = validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    row = deepcopy(snapshot[KEY][RECORD])
    row['base_sha256'] = _digest(edited)
    row['record_sha256'] = _digest({k: v for k, v in row.items() if k != 'record_sha256'})
    result = deepcopy(edited)
    result[KEY].update(version=VERSION, **{RECORD: row})
    _, after = validate(result)
    if (after.group_id != before.group_id or after.centers_world != before.centers_world
            or after.cover_render != before.cover_render
            or after.cover_world_triangles != before.cover_world_triangles
            or after.geometry.joints != before.geometry.joints):
        raise ValueError(_PREFIX + 'SOURCE_CHANGED')
    return proposal, result
