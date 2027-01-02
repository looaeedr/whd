"""Explicit L and flat manufacturing sources, bound to their own CHECK parents."""
from copy import deepcopy
from ..contracts import FoldProfileSegment
from ..project_feature_codec import _decode
from .wire_pull_project import KEY
from .wire_pull_folded_cover_project import _digest
from . import wire_pull_l_primary_project as lcheck
from . import wire_pull_flat_primary_project as flatcheck
from . import wire_pull_mixed_strip_project as parent
from . import wire_pull_mixed_strip_manufacturing_project as common

VERSION = 31
RECORD = 'left_mixed_l_primary_formal'
_FIELDS = {'form', 'parent_sha256', 'body_screw_rows', 'physical_sha256', 'record_sha256'}
FORM = 'confirmed_left_mixed_l_primary_v1'


FLAT_VERSION = 33
FLAT_RECORD = 'left_mixed_flat_primary_formal'
FLAT_FORM = 'confirmed_left_mixed_flat_primary_v1'


def _view(source, rows, *, flat):
    if not flat:
        return lcheck.validate(source)[0], common.resolve_l_pairs(
            source, expected_snapshot=source, body_screw_rows=rows)
    from .wire_pull_mixed_strip_junction_check import resolve_flat_primary

    v25, _ = flatcheck.validate(source)
    primary_id = 'left_mixed_flat_strip_primary'
    strips = [dict(row, strip_id=primary_id) for row in v25[KEY][parent.RECORD]['screw_rows']]
    common._layout(strips, rows, primary_id=primary_id)
    return v25, resolve_flat_primary(
        v25, expected_snapshot=v25, identity=common.HOST,
        seat_mm=source[KEY][flatcheck.RECORD]['seat_mm'], body_screw_rows=rows)


def _confirm(snapshot, expected_snapshot, body_screw_rows, manufacturing_confirmed, *, flat):
    parent._same_source(snapshot, expected_snapshot)
    style = 'FLAT' if flat else 'L'
    if manufacturing_confirmed is not True:
        raise ValueError(f'WIRE_PULL_MIXED_{style}_CONFIRMATION_REQUIRED')
    source = deepcopy(_decode(snapshot))
    if type(body_screw_rows) not in (list, tuple):
        raise ValueError('WIRE_PULL_MIXED_PAIR_ROWS_REQUIRED')
    rows = deepcopy(list(body_screw_rows))
    v25, view = _view(source, rows, flat=flat)
    if flat:
        common._validated_export_rows(v25, view, rows, l_profile=view.strips[0].x_profile, primary_style='flat')
    row = dict(form=FLAT_FORM if flat else FORM, parent_sha256=_digest(source),
               body_screw_rows=rows, physical_sha256=common._physical_digest(view, v25))
    row['record_sha256'] = _digest(row)
    source[KEY].update(version=FLAT_VERSION if flat else VERSION, **{FLAT_RECORD if flat else RECORD: row})
    return source


def confirm(snapshot, *, expected_snapshot, body_screw_rows, manufacturing_confirmed):
    return _confirm(snapshot, expected_snapshot, body_screw_rows, manufacturing_confirmed, flat=False)


def confirm_flat(snapshot, *, expected_snapshot, body_screw_rows, manufacturing_confirmed):
    return _confirm(snapshot, expected_snapshot, body_screw_rows, manufacturing_confirmed, flat=True)


def _validate(snapshot, *, flat):
    source = deepcopy(_decode(snapshot))
    raw = source.get(KEY) if type(source) is dict else None
    style = 'FLAT' if flat else 'L'
    version, record, form = (FLAT_VERSION, FLAT_RECORD, FLAT_FORM) if flat else (VERSION, RECORD, FORM)
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != version:
        raise ValueError(f'WIRE_PULL_MIXED_{style}_FORMAL_PROJECT_REQUIRED')
    row = raw.pop(record, None)
    raw['version'] = flatcheck.VERSION if flat else lcheck.VERSION
    if type(row) is not dict or set(row) != _FIELDS or row['form'] != form:
        raise ValueError(f'WIRE_PULL_MIXED_{style}_FORMAL_SCHEMA_INVALID')
    if row['parent_sha256'] != _digest(source) or row['record_sha256'] != _digest({k:v for k,v in row.items() if k != 'record_sha256'}):
        raise ValueError(f'WIRE_PULL_MIXED_{style}_FORMAL_SOURCE_CHANGED')
    v25, view = _view(source, row['body_screw_rows'], flat=flat)
    if row['physical_sha256'] != common._physical_digest(view, v25):
        raise ValueError(f'WIRE_PULL_MIXED_{style}_FORMAL_PHYSICAL_CHANGED')
    return source, v25, view


def validate(snapshot):
    source, _, view = _validate(snapshot, flat=False)
    return source, view


def validate_flat(snapshot):
    return _validate(snapshot, flat=True)


def withdraw_flat(snapshot, *, expected_snapshot):
    parent._same_source(snapshot, expected_snapshot)
    return validate_flat(snapshot)[0]


def saved_export_rows(snapshot):
    source, v25, view = _validate(snapshot, flat=False)
    profile = tuple(FoldProfileSegment(**segment) for segment in source[KEY][lcheck.RECORD]['profile'])
    return common._validated_export_rows(v25, view, snapshot[KEY][RECORD]['body_screw_rows'], l_profile=profile)


def saved_flat_export_rows(snapshot):
    _, v25, view = validate_flat(snapshot)
    return _flat_export_rows(snapshot, v25, view)


def _flat_export_rows(snapshot, v25, view):
    return common._validated_export_rows(
        v25, view, snapshot[KEY][FLAT_RECORD]['body_screw_rows'],
        l_profile=view.strips[0].x_profile, primary_style='flat')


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


def flat_workspace_view(snapshot):
    """Project the validated flat manufacturing source into the existing workspace."""
    from ..manufacturing_contracts import (ManufacturingResolveResult,
        ManufacturingDiagnosticsResult, ManufacturingMutationResult,
        ManufacturingEffects, ManufacturingCacheReceipt)
    from ..assembly_geometry_primitives import triangle_bounds
    from .wire_pull_project import _resolved_geometry, project_wire_pull_opening_controls

    source, v25, view = validate_flat(snapshot)
    proposal, _renders, physical, _rows = _flat_export_rows(snapshot, v25, view)
    base, _ = common.check.validate(v25)
    _, bounds = project_wire_pull_opening_controls(base)
    envelope = triangle_bounds(tuple(t for part in physical.parts for t in part.world_triangles))
    dimensions = (*(high - low for low, high in envelope), proposal.spec.thickness)
    result = ManufacturingResolveResult(_resolved_geometry(physical), ManufacturingDiagnosticsResult(),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt())
    return proposal, result, bounds, dimensions, source[KEY][flatcheck.RECORD]['seat_mm']


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Replay a confirmed derived profile without issuing new pair consent."""
    flat = snapshot[KEY]['version'] == FLAT_VERSION
    record = FLAT_RECORD if flat else RECORD
    version = FLAT_VERSION if flat else VERSION
    source, v25, prior = _validate(snapshot, flat=flat)
    row = deepcopy(snapshot[KEY][record])
    body_rows = row['body_screw_rows']

    def qualification(checked, view):
        try:
            common._validated_export_rows(
                checked, view, body_rows, l_profile=view.strips[0].x_profile,
                primary_style='flat' if flat else 'l',
            )
        except ValueError as exc:
            return str(exc)
        return None

    previous_blocker = qualification(v25, prior)
    proposal, edited, old_check, new_check = lcheck._replay_hole_defaults_with_views(
        source, defaults=defaults, anchor_faces=anchor_faces,
    )
    edited_v25, current = _view(edited, body_rows, flat=flat)

    def body_ops(view, baseline):
        existing = baseline.body.render_data.scene.primitives
        return tuple(op for op in view.body.render_data.scene.primitives if op not in existing)

    if (not parent._same_detached_geometry(prior, current)
            or body_ops(prior, old_check) != body_ops(current, new_check)):
        raise ValueError('WIRE_PULL_MIXED_PRIMARY_FORMAL_PHYSICAL_SOURCE_CHANGED')
    if qualification(edited_v25, current) != previous_blocker:
        raise ValueError('WIRE_PULL_MIXED_PRIMARY_FORMAL_DEFAULTS_QUALIFICATION_CHANGED')
    row['parent_sha256'] = _digest(edited)
    row['physical_sha256'] = common._physical_digest(current, edited_v25)
    row['record_sha256'] = _digest({key: value for key, value in row.items() if key != 'record_sha256'})
    result = deepcopy(edited)
    result[KEY].update(version=version, **{record: row})
    return proposal, result
