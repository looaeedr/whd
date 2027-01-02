"""Saved source for independently configured single-side flat-cover seals."""
from copy import deepcopy

from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_left_seal_check import _solve, _solve_default
from .wire_pull_project import KEY, _strict_record

# Keep v12 and its left record exactly compatible. A new right-only wrapper
# names the original v5 owner; no cross-side or multiple-cover admission.
def _contract(side):
    if side not in ('left','right'):
        raise ValueError('WIRE_PULL_SIDE_SEAL_FACE_REQUIRED')
    return (12 if side=='left' else 13, side+'_flat_cover_seal_check',
            (4,9) if side=='left' else (5,))


def _saved_side(snapshot):
    version=snapshot.get(KEY,{}).get('version')
    if type(version) is not int or version not in (12,13):
        raise ValueError('WIRE_PULL_LEFT_SEAL_PROJECT_REQUIRED')
    return 'left' if version==12 else 'right'


_FIELDS=('base_version','base_sha256','cover_id','enabled','positions','record_sha256')
_DEFAULT_PLACEMENT='default_placement'
_PLACEMENT_FIELDS=('rail_offset_mm','opposite_diagonal')


def _base(snapshot, side):
    version,record,base_versions=_contract(side)
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    _strict_record(snapshot,('model',KEY))
    raw=deepcopy(snapshot[KEY])
    if not isinstance(raw,dict) or raw.get('version')!=version:
        raise ValueError(prefix+'PROJECT_REQUIRED')
    row=raw.pop(record,None)
    automatic=isinstance(row,dict) and _DEFAULT_PLACEMENT in row
    row=_strict_record(row,(*_FIELDS,_DEFAULT_PLACEMENT) if automatic else _FIELDS)
    if automatic:
        placement=_strict_record(row[_DEFAULT_PLACEMENT],_PLACEMENT_FIELDS)
        if type(placement['rail_offset_mm']) not in (int,float) or type(placement['opposite_diagonal']) is not bool:
            raise ValueError(prefix+'DEFAULT_SOURCE_CHANGED')
    if (type(row['base_version']) is not int or row['base_version'] not in base_versions
            or row['cover_id']!=side+'_flat_cover' or type(row['enabled']) is not bool
            or row['record_sha256']!=_digest({k:v for k,v in row.items() if k!='record_sha256'})):
        raise ValueError(prefix+'PROJECT_RECORD_CHANGED')
    raw['version']=row['base_version']
    base={'model':snapshot['model'],KEY:raw}
    if row['base_sha256']!=_digest(base):
        raise ValueError(prefix+'SOURCE_CHANGED')
    return base,row


def saved_manufacturing_base(snapshot):
    # The writer keeps the original wrapper SHA and transaction guard.
    source=_decode(snapshot)
    base,row=_base(source,_saved_side(source))
    return base,row['enabled']


def validate(snapshot):
    source=_decode(snapshot)
    side=_saved_side(source)
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    identity=('box_body',side)
    base,row=_base(source,side)
    if _DEFAULT_PLACEMENT in row:
        if not isinstance(row['positions'], list):
            raise ValueError(prefix+'DEFAULT_SOURCE_CHANGED')
        proposal, physical, automatic = _solve_default(
            base, expected_snapshot=base, identity=identity, enabled=row['enabled'],
            saved_positions=row['positions'], side=side, **row[_DEFAULT_PLACEMENT],
        )
        check = automatic.check
    else:
        proposal, physical, check = _solve(
            base, expected_snapshot=base, identity=identity,
            positions=row['positions'], enabled=row['enabled'], side=side,
        )
    return base,proposal,physical,check


def _configure_base(snapshot, expected_snapshot, identity, enabled, side):
    version,key,_=_contract(side)
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    if expected_snapshot is None or _encode(snapshot)!=_encode(expected_snapshot):
        raise ValueError(prefix+'SOURCE_CHANGED')
    if identity!=('box_body',side) or type(enabled) is not bool:
        raise ValueError(prefix+'PROJECT_INPUT_INVALID')
    source=_decode(snapshot)
    record=source.get(KEY,{})
    if record.get('version')==version:
        base,_,_,_=validate(source)
        return base,record[key]
    return source,{}


def _configure_row(base, enabled, positions, placement, view, side):
    version,key,_=_contract(side)
    # Disabled records retain validated dormant settings and never create cuts.
    row={'base_version':base[KEY]['version'],'base_sha256':_digest(base),
         'cover_id':side+'_flat_cover','enabled':enabled,
         'positions':[list(item) for item in positions]}
    if placement is not None:
        row[_DEFAULT_PLACEMENT]=deepcopy(placement)
    row['record_sha256']=_digest(row)
    result=deepcopy(base)
    result[KEY].update(version=version,**{key:row})
    return result,view


def configure(snapshot, *, expected_snapshot, identity, enabled, positions=None, side='left'):
    base,old=_configure_base(snapshot,expected_snapshot,identity,enabled,side)
    placement=old.get(_DEFAULT_PLACEMENT) if positions is None else None
    if positions is None:
        positions=old.get('positions')
    _, _, view = _solve(base, expected_snapshot=base, identity=identity,
                       positions=positions, enabled=enabled, side=side)
    return _configure_row(base, enabled, positions, placement, view, side)


def configure_default(snapshot, *, expected_snapshot, identity, enabled,
                      rail_offset_mm=None, opposite_diagonal=None, side='left'):
    base,_=_configure_base(snapshot,expected_snapshot,identity,enabled,side)
    _, _, automatic = _solve_default(
        base, expected_snapshot=base, identity=identity, enabled=enabled,
        rail_offset_mm=rail_offset_mm, opposite_diagonal=opposite_diagonal, side=side,
    )
    placement={'rail_offset_mm':automatic.rail_offset_mm,
               'opposite_diagonal':automatic.opposite_diagonal}
    return _configure_row(base, enabled, automatic.positions, placement, automatic.check, side)


def withdraw(snapshot, *, expected_snapshot, side='left'):
    prefix='WIRE_PULL_'+side.upper()+'_SEAL_'
    if expected_snapshot is None or _encode(snapshot)!=_encode(expected_snapshot):
        raise ValueError(prefix+'SOURCE_CHANGED')
    _base(_decode(snapshot),side)
    return validate(snapshot)[0]


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Retain the authenticated explicit/dormant or automatic seal placement."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    side = _saved_side(snapshot)
    _, key, _ = _contract(side)
    base, _, _, _ = validate(snapshot)
    row = snapshot[KEY][key]
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces)
    args = dict(expected_snapshot=edited, identity=('box_body', side),
                enabled=row['enabled'], side=side)
    placement = row.get(_DEFAULT_PLACEMENT)
    if placement is None:
        _, _, view = _solve(edited, positions=row['positions'], **args)
    else:
        _, _, automatic = _solve_default(
            edited, saved_positions=row['positions'], **placement, **args)
        view = automatic.check
    candidate, _ = _configure_row(
        edited, row['enabled'], row['positions'], placement, view, side)
    return proposal, candidate
