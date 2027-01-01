"""Source-only single left overlay pair; every load replays Engine evidence."""
from copy import deepcopy
from pathlib import Path
from ..project_feature_codec import _encode, _decode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import (
    KEY, _normalized_snapshot_from_restored_project, _restore_project, _strict_record,
)
from .wire_pull_left_pair_check import _from_source
from .wire_pull_saved_export import _read

_VERSION=9
_KEY='left_fixed_pair_check'
_FIELDS=('base_sha256','group_id','axis','host_identity','cover_identity','host_feature','cover_feature','joint_id','members','world','record_sha256')


def _base(snapshot):
    _strict_record(snapshot,('model',KEY))
    raw=deepcopy(snapshot[KEY])
    if raw.get('version') != _VERSION:
        raise ValueError('WIRE_PULL_LEFT_PAIR_PROJECT_REQUIRED')
    row=_strict_record(raw.pop(_KEY),_FIELDS)
    if row['record_sha256'] != _digest({k:v for k,v in row.items() if k!='record_sha256'}):
        raise ValueError('WIRE_PULL_LEFT_PAIR_RECORD_CHANGED')
    raw['version']=4
    base={'model':snapshot['model'],KEY:raw}
    restored=_restore_project(base,include_rear_fixed_holes=False,return_fixed_holes=True)
    normalized=_normalized_snapshot_from_restored_project(base,restored)
    if _encode(normalized)!=_encode(base) or row['base_sha256']!=_digest(normalized):
        raise ValueError('WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED')
    return normalized,row,restored


def _replay(base,row,restored):
    if row['host_identity'] != ['box_body','left'] or row['cover_identity'] != ['left_flat_cover','outer']:
        raise ValueError('WIRE_PULL_LEFT_PAIR_IDENTITY_INVALID')
    if row['joint_id'] != 'left_flat_cover:left':
        raise ValueError('WIRE_PULL_LEFT_PAIR_JOINT_SOURCE_REQUIRED')
    group=row['group_id']
    if not isinstance(group,str) or not group.strip() or row['members'] != [group+':host',group+':cover']:
        raise ValueError('WIRE_PULL_LEFT_PAIR_MEMBERS_INVALID')
    proposal,_,physical,fixed=restored
    check,cut=_from_source(row['base_sha256'],proposal,base,physical,fixed,
        identity=('box_body','left'),group_id=group,axis=tuple(row['axis']),
        host_feature=_decode(row['host_feature']),cover_feature=_decode(row['cover_feature']))
    if row['world'] != [list(check.host_world),list(check.cover_world)]:
        raise ValueError('WIRE_PULL_LEFT_PAIR_WORLD_CHANGED')
    return proposal,check,cut


def validate(snapshot):
    base,row,restored=_base(snapshot)
    proposal,check,cut=_replay(base,row,restored)
    return base,proposal,check,cut


def confirm(path, *, expected_source_sha256, identity,group_id,axis,host_feature,cover_feature):
    digest,proposal,_,base,physical,fixed=_read(Path(path).absolute(),expected_source_sha256)
    if not isinstance(expected_source_sha256,str) or len(expected_source_sha256)!=64 or digest!=expected_source_sha256:
        raise ValueError('WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED')
    check,_=_from_source(digest,proposal,base,physical,fixed,identity=identity,group_id=group_id,
                         axis=axis,host_feature=host_feature,cover_feature=cover_feature)
    row={'base_sha256':_digest(base),'group_id':group_id,'axis':list(axis),
         'host_identity':['box_body','left'],'cover_identity':['left_flat_cover','outer'],
         'host_feature':host_feature,'cover_feature':cover_feature,
         'joint_id':'left_flat_cover:left','members':[group_id+':host',group_id+':cover'],
         'world':[list(check.host_world),list(check.cover_world)]}
    row['record_sha256']=_digest(row)
    result=deepcopy(base);result[KEY]['version']=_VERSION;result[KEY][_KEY]=row
    validate(result)
    return result


def withdraw(snapshot):
    return validate(_decode(snapshot))[0]


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Keep the authored left pair and its existing manufacturing scope."""
    from .wire_pull_project import propose_wire_pull_hole_defaults
    from .wire_pull_saved_export import _left_pair_is_formal_slot, _validate_saved_rows

    base, original, before, physical = validate(snapshot)
    is_formal = _left_pair_is_formal_slot(snapshot)
    if is_formal:
        _validate_saved_rows(original, tuple((p.part_key, p.render_data) for p in physical.parts),
                             physical, None, snapshot=snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    row = deepcopy(snapshot[KEY][_KEY])
    row['base_sha256'] = _digest(edited)
    row['record_sha256'] = _digest({k: v for k, v in row.items() if k != 'record_sha256'})
    result = deepcopy(edited)
    result[KEY].update(version=_VERSION, **{_KEY: row})
    _, restored, after, cut = validate(result)
    if (after.group_id != before.group_id or after.host_world != before.host_world
            or after.cover_world != before.cover_world or after.host_feature != before.host_feature
            or after.cover_feature != before.cover_feature or cut.joints != physical.joints
            or _left_pair_is_formal_slot(result) != is_formal):
        raise ValueError('WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED')
    if is_formal:
        _validate_saved_rows(restored, tuple((p.part_key, p.render_data) for p in cut.parts),
                             cut, None, snapshot=result)
    return proposal, result
