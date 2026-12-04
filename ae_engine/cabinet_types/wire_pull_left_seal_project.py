"""Saved source for independently configured left flat-cover seals."""
from copy import deepcopy

from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_left_seal_check import _default_layout, _solve
from .wire_pull_project import KEY, _strict_record

_VERSION=12
_RECORD='left_flat_cover_seal_check'
_IDENTITY=('box_body','left')
_FIELDS=('base_version','base_sha256','cover_id','enabled','positions','record_sha256')
_DEFAULT_PLACEMENT='default_placement'
_PLACEMENT_FIELDS=('rail_offset_mm','opposite_diagonal')


def _base(snapshot):
    _strict_record(snapshot,('model',KEY))
    raw=deepcopy(snapshot[KEY])
    if not isinstance(raw,dict) or raw.get('version')!=_VERSION:
        raise ValueError('WIRE_PULL_LEFT_SEAL_PROJECT_REQUIRED')
    row=raw.pop(_RECORD,None)
    automatic=isinstance(row,dict) and _DEFAULT_PLACEMENT in row
    row=_strict_record(row,(*_FIELDS,_DEFAULT_PLACEMENT) if automatic else _FIELDS)
    if automatic:
        placement=_strict_record(row[_DEFAULT_PLACEMENT],_PLACEMENT_FIELDS)
        if type(placement['rail_offset_mm']) not in (int,float) or type(placement['opposite_diagonal']) is not bool:
            raise ValueError('WIRE_PULL_LEFT_SEAL_DEFAULT_SOURCE_CHANGED')
    if (type(row['base_version']) is not int or row['base_version'] not in (4,9)
            or row['cover_id']!='left_flat_cover' or type(row['enabled']) is not bool
            or row['record_sha256']!=_digest({k:v for k,v in row.items() if k!='record_sha256'})):
        raise ValueError('WIRE_PULL_LEFT_SEAL_PROJECT_RECORD_CHANGED')
    raw['version']=row['base_version']
    base={'model':snapshot['model'],KEY:raw}
    if row['base_sha256']!=_digest(base):
        raise ValueError('WIRE_PULL_LEFT_SEAL_SOURCE_CHANGED')
    return base,row


def saved_manufacturing_base(snapshot):
    # The writer keeps the original wrapper SHA and transaction guard.
    base,row=_base(_decode(snapshot))
    return base,row['enabled']


def validate(snapshot):
    base,row=_base(_decode(snapshot))
    if _DEFAULT_PLACEMENT in row:
        positions,_,_,_,_=_default_layout(base,expected_snapshot=base,identity=_IDENTITY,
                                          **row[_DEFAULT_PLACEMENT])
        if row['positions'] != [list(item) for item in positions]:
            raise ValueError('WIRE_PULL_LEFT_SEAL_DEFAULT_SOURCE_CHANGED')
    proposal,physical,check=_solve(base,expected_snapshot=base,identity=_IDENTITY,
        positions=row['positions'],enabled=row['enabled'])
    return base,proposal,physical,check


def _configure_base(snapshot, expected_snapshot, identity, enabled):
    if expected_snapshot is None or _encode(snapshot)!=_encode(expected_snapshot):
        raise ValueError('WIRE_PULL_LEFT_SEAL_SOURCE_CHANGED')
    if identity!=_IDENTITY or type(enabled) is not bool:
        raise ValueError('WIRE_PULL_LEFT_SEAL_PROJECT_INPUT_INVALID')
    source=_decode(snapshot)
    record=source.get(KEY,{})
    if record.get('version')==_VERSION:
        base,_,_,_=validate(source)
        return base,record[_RECORD]
    return source,{}


def _configure_row(base, identity, enabled, positions, placement):
    # Disabled records retain validated dormant settings and never create cuts.
    _,_,view=_solve(base,expected_snapshot=base,identity=identity,
                   positions=positions,enabled=enabled)
    row={'base_version':base[KEY]['version'],'base_sha256':_digest(base),
         'cover_id':'left_flat_cover','enabled':enabled,
         'positions':[list(item) for item in positions]}
    if placement is not None:
        row[_DEFAULT_PLACEMENT]=deepcopy(placement)
    row['record_sha256']=_digest(row)
    result=deepcopy(base)
    result[KEY].update(version=_VERSION,**{_RECORD:row})
    return result,view


def configure(snapshot, *, expected_snapshot, identity, enabled, positions=None):
    base,old=_configure_base(snapshot,expected_snapshot,identity,enabled)
    placement=old.get(_DEFAULT_PLACEMENT) if positions is None else None
    if positions is None:
        positions=old.get('positions')
    return _configure_row(base,identity,enabled,positions,placement)


def configure_default(snapshot, *, expected_snapshot, identity, enabled,
                      rail_offset_mm=None, opposite_diagonal=None):
    base,_=_configure_base(snapshot,expected_snapshot,identity,enabled)
    positions,_,_,offset,opposite=_default_layout(base,expected_snapshot=base,identity=identity,
        rail_offset_mm=rail_offset_mm,opposite_diagonal=opposite_diagonal)
    placement={'rail_offset_mm':offset,'opposite_diagonal':opposite}
    return _configure_row(base,identity,enabled,positions,placement)


def withdraw(snapshot, *, expected_snapshot):
    if expected_snapshot is None or _encode(snapshot)!=_encode(expected_snapshot):
        raise ValueError('WIRE_PULL_LEFT_SEAL_SOURCE_CHANGED')
    return validate(snapshot)[0]
