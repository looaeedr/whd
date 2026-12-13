"""Explicit L primary manufacturing source bound to a validated v30 CHECK."""
from copy import deepcopy
from ..contracts import FoldProfileSegment
from ..project_feature_codec import _decode
from .wire_pull_project import KEY
from .wire_pull_folded_cover_project import _digest
from . import wire_pull_l_primary_project as lcheck
from . import wire_pull_mixed_strip_project as parent
from . import wire_pull_mixed_strip_manufacturing_project as common

VERSION = 31
RECORD = 'left_mixed_l_primary_formal'
_FIELDS = {'form', 'parent_sha256', 'body_screw_rows', 'physical_sha256', 'record_sha256'}
FORM = 'confirmed_left_mixed_l_primary_v1'


def _view(source, rows):
    return common.resolve_l_pairs(source, expected_snapshot=source, body_screw_rows=rows)


def _parent_v25(source):
    return lcheck.validate(source)[0]


def confirm(snapshot, *, expected_snapshot, body_screw_rows, manufacturing_confirmed):
    parent._same_source(snapshot, expected_snapshot)
    if manufacturing_confirmed is not True:
        raise ValueError('WIRE_PULL_MIXED_L_CONFIRMATION_REQUIRED')
    source = deepcopy(_decode(snapshot))
    if type(body_screw_rows) not in (list, tuple):
        raise ValueError('WIRE_PULL_MIXED_PAIR_ROWS_REQUIRED')
    rows = deepcopy(list(body_screw_rows))
    view = _view(source, rows)
    row = dict(form=FORM, parent_sha256=_digest(source), body_screw_rows=rows,
               physical_sha256=common._physical_digest(view, _parent_v25(source)))
    row['record_sha256'] = _digest(row)
    source[KEY].update(version=VERSION, **{RECORD: row})
    return source


def validate(snapshot):
    source = deepcopy(_decode(snapshot))
    raw = source.get(KEY) if type(source) is dict else None
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError('WIRE_PULL_MIXED_L_FORMAL_PROJECT_REQUIRED')
    row = raw.pop(RECORD, None)
    raw['version'] = lcheck.VERSION
    if type(row) is not dict or set(row) != _FIELDS or row['form'] != FORM:
        raise ValueError('WIRE_PULL_MIXED_L_FORMAL_SCHEMA_INVALID')
    if row['parent_sha256'] != _digest(source) or row['record_sha256'] != _digest({k:v for k,v in row.items() if k != 'record_sha256'}):
        raise ValueError('WIRE_PULL_MIXED_L_FORMAL_SOURCE_CHANGED')
    view = _view(source, row['body_screw_rows'])
    if row['physical_sha256'] != common._physical_digest(view, _parent_v25(source)):
        raise ValueError('WIRE_PULL_MIXED_L_FORMAL_PHYSICAL_CHANGED')
    return source, view


def saved_export_rows(snapshot):
    source, view = validate(snapshot)
    parent_source = _parent_v25(source)
    profile = tuple(FoldProfileSegment(**segment) for segment in source[KEY][lcheck.RECORD]['profile'])
    return common._validated_export_rows(parent_source, view, snapshot[KEY][RECORD]['body_screw_rows'], l_profile=profile)


def workspace_view(snapshot):
    """Replay the confirmed L source into the ordinary Main workspace."""
    from ..manufacturing_contracts import (ManufacturingResolveResult,
        ManufacturingDiagnosticsResult, ManufacturingMutationResult,
        ManufacturingEffects, ManufacturingCacheReceipt)
    from ..assembly_geometry_primitives import triangle_bounds
    from .wire_pull_project import _resolved_geometry, project_wire_pull_opening_controls

    proposal, _renders, physical, _rows = saved_export_rows(snapshot)
    source, _view = validate(snapshot)
    check_source, l_view = lcheck.validate(source)
    base_source, _ = common.check.validate(check_source)
    _opening_proposal, bounds = project_wire_pull_opening_controls(base_source)
    envelope = triangle_bounds(tuple(
        triangle for part in physical.parts for triangle in part.world_triangles
    ))
    dimensions = (*(high - low for low, high in envelope), proposal.spec.thickness)
    result = ManufacturingResolveResult(
        _resolved_geometry(physical), ManufacturingDiagnosticsResult(),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
    )
    first, second = l_view.strips[0].x_profile
    inputs = (('left', second.length, first.length) if first.phase6_key == 'left_leg'
              else ('right', first.length, second.length))
    return proposal, result, bounds, dimensions, inputs
