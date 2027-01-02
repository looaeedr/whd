"""Saved, source-bound opposed-right seal CHECK; never manufacturing admission."""
from copy import deepcopy
from ..project_feature_codec import _decode, _encode
from .wire_pull_folded_cover_project import _digest
from .wire_pull_left_seal_check import preview_opposed_right_default
from .wire_pull_project import KEY, _strict_record

VERSION = 28
BLOCKER = 'WIRE_PULL_OPPOSED_RIGHT_SEAL_CHECK_ONLY'
RECORD = 'opposed_right_seal_check'
FIELDS = ('base_sha256', 'identity', 'enabled', 'rail_offset_mm', 'opposite_diagonal', 'positions', 'record_sha256')


def validate(snapshot):
    source = _decode(snapshot)
    _strict_record(source, ('model', KEY))
    raw = deepcopy(source[KEY])
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw.get('version') != VERSION:
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_PROJECT_REQUIRED')
    row = _strict_record(raw.pop(RECORD, None), FIELDS)
    if row['record_sha256'] != _digest({k:v for k,v in row.items() if k != 'record_sha256'}):
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_RECORD_CHANGED')
    if row['identity'] != ['box_body','right'] or type(row['enabled']) is not bool:
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_RECORD_CHANGED')
    raw['version'] = 6
    base = {'model': source['model'], KEY: raw}
    if row['base_sha256'] != _digest(base):
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_SOURCE_CHANGED')
    view = preview_opposed_right_default(base, expected_snapshot=base, identity=('box_body','right'),
        rail_offset_mm=row['rail_offset_mm'], opposite_diagonal=row['opposite_diagonal'])
    if row['positions'] != [list(p) for p in view.positions]:
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_POSITIONS_CHANGED')
    return base, row, view


def configure(snapshot, *, expected_snapshot, identity, enabled, rail_offset_mm=None, opposite_diagonal=None):
    if expected_snapshot is None or _encode(snapshot) != _encode(expected_snapshot):
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_SOURCE_CHANGED')
    if identity != ('box_body','right') or type(enabled) is not bool:
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_INPUT_INVALID')
    source = _decode(snapshot)
    if source.get(KEY, {}).get('version') == VERSION:
        base, old, _ = validate(source)
        if rail_offset_mm is None: rail_offset_mm = old['rail_offset_mm']
        if opposite_diagonal is None: opposite_diagonal = old['opposite_diagonal']
    else:
        base = source
    if rail_offset_mm is None or type(opposite_diagonal) is not bool:
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_SETTINGS_REQUIRED')
    view = preview_opposed_right_default(base, expected_snapshot=base, identity=identity,
        rail_offset_mm=rail_offset_mm, opposite_diagonal=opposite_diagonal)
    return _with_view(base, identity, enabled, view)


def _with_view(base, identity, enabled, view):
    row = {'base_sha256':_digest(base), 'identity':list(identity), 'enabled':enabled,
           'rail_offset_mm':view.rail_offset_mm, 'opposite_diagonal':view.opposite_diagonal,
           'positions':[list(p) for p in view.positions]}
    row['record_sha256'] = _digest(row)
    result = deepcopy(base); result[KEY].update(version=VERSION, **{RECORD:row})
    return result


def _geometry(base, row, view):
    if row['enabled']:
        return view.check.geometry
    from ..manufacturing_api import ManufacturingResolveRequest, resolve_manufacturing_request
    return resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=base)).geometry


def project(snapshot):
    return _geometry(*validate(snapshot))


def project_workspace(snapshot):
    base, row, view = validate(snapshot)
    from .wire_pull_project import project_wire_pull_opening_controls
    proposal, bounds = project_wire_pull_opening_controls(base)
    return _workspace(proposal, _geometry(base, row, view), bounds, warnings=(BLOCKER,))


def _workspace(proposal, geometry, bounds, *, warnings=()):
    from ..assembly_geometry_primitives import triangle_bounds
    from ..manufacturing_contracts import (ManufacturingCacheReceipt, ManufacturingDiagnosticsResult,
        ManufacturingEffects, ManufacturingMutationResult, ManufacturingResolveResult)

    envelope = triangle_bounds(tuple(t for p in geometry.parts for t in p.formed_world_triangles))
    dimensions = (*(hi-lo for lo,hi in envelope), proposal.spec.thickness)
    result = ManufacturingResolveResult(geometry, ManufacturingDiagnosticsResult(warnings=warnings),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt())
    return proposal, result, bounds, dimensions


def withdraw(snapshot, *, expected_snapshot):
    if expected_snapshot is None or _encode(snapshot) != _encode(expected_snapshot):
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_SOURCE_CHANGED')
    return validate(snapshot)[0]


def _replay_validated_hole_defaults(base, row, prior, *, defaults, anchor_faces):
    from .wire_pull_project import propose_wire_pull_hole_defaults

    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces)
    identity = tuple(row['identity'])
    view = preview_opposed_right_default(
        edited, expected_snapshot=edited, identity=identity,
        rail_offset_mm=row['rail_offset_mm'], opposite_diagonal=row['opposite_diagonal'])
    if (row['positions'] != [list(p) for p in view.positions]
            or prior.check.pairs != view.check.pairs
            or prior.check.geometry.joints != view.check.geometry.joints):
        raise ValueError('WIRE_PULL_OPPOSED_RIGHT_SEAL_SOURCE_CHANGED')
    candidate = _with_view(edited, identity, row['enabled'], view)
    return proposal, candidate, edited, view


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    base, row, prior = validate(snapshot)
    proposal, candidate, _, _ = _replay_validated_hole_defaults(
        base, row, prior, defaults=defaults, anchor_faces=anchor_faces)
    return proposal, candidate
