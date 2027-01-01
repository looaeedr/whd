"""Explicit manufacturing source for the verified right shared-cover pair set."""
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import asdict
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY, _strict_record
from .wire_pull_right_shared_corners_project import _canonical, _compose_verified_right_pair_geometry
from . import wire_pull_right_shared_strip_project as check
from .wire_pull_right_shared_full_pairs_check import resolve

VERSION=39
RECORD='right_full_pairs_formal'
CHANGED='WIRE_PULL_RIGHT_FULL_PAIRS_SOURCE_CHANGED'
REQUIRED='WIRE_PULL_RIGHT_FULL_PAIRS_CONFIRMATION_REQUIRED'
FIELDS=('base_sha256','bounds_by_cover','max_pitch_mm','extra_screw_rows','record_sha256')


def _same_source(left, right):
    """Existing numeric source digest distinguishes bool from manufacturing numbers."""
    try:
        return left == right and _digest(left) == _digest(right)
    except (TypeError, ValueError, OverflowError):
        return False

def _source(snapshot):
    source=deepcopy(_strict_record(snapshot,('model',KEY)));raw=source[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version']!=VERSION:
        raise ValueError(CHANGED)
    row=_strict_record(raw.pop(RECORD,None),FIELDS);raw['version']=check.VERSION
    if row['base_sha256']!=_digest(source) or row['record_sha256']!=_digest({k:v for k,v in row.items() if k!='record_sha256'}):
        raise ValueError(CHANGED)
    return source,row

# Only the saved export read transaction may reuse a same-source replay.
# Standalone validate, public preview/restore, and the next writer call stay fresh.
_SAVED_EXPORT_REPLAY = ContextVar('wire_pull_v39_saved_export_replay', default=None)


def _read_with_v39_export_replay(read, path, expected):
    memo = []
    token = _SAVED_EXPORT_REPLAY.set(memo)
    try:
        digest, snapshot = read(path, expected)
        standard = snapshot.get(KEY) if isinstance(snapshot, dict) else None
        rows = (saved_export_rows(snapshot)
                if isinstance(standard, dict) and standard.get('version') == VERSION
                else None)
        return (digest, snapshot), rows
    finally:
        _SAVED_EXPORT_REPLAY.reset(token)


def _replay(source, row):
    memo = _SAVED_EXPORT_REPLAY.get()
    if memo:
        same_source, same_row, output = memo[0]
        if same_source == source and same_row == row:
            return output
    output = _replay_uncached(source, row)
    if memo is not None and not memo:
        memo.append((deepcopy(source), deepcopy(row), output))
    return output


def _replay_uncached(source, row):
    bounds,pitch=_canonical(row['bounds_by_cover'],row['max_pitch_mm'])
    view, derived, validated_strip = resolve(source, expected_snapshot=source,
        bounds_by_cover=bounds, max_pitch_mm=pitch, extra_screw_rows=row['extra_screw_rows'], _return_derived=True)
    # The corner owner already validated the exact derived v37 on the verified
    # dual-endcap source, including its physical assembly and export-row witness.
    # Reuse only that fresh internal result; independent calls still fully replay.
    proposal, _, geometry = _compose_verified_right_pair_geometry(view, validated_strip, source_changed=CHANGED)
    parts = geometry.parts
    from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
    from .wire_pull_saved_export import _validate_process_shapes,verify_manual_marking_output
    for p in parts:
        if not diagnose_world_mesh_triangle_edge_incidence(p.formed_world_triangles).edges_manifold_closed: raise ValueError('WIRE_PULL_RIGHT_FULL_PAIRS_SOLID_UNVERIFIED')
        _validate_process_shapes(p.render_data,p.part_key);verify_manual_marking_output(p.render_data)
    rows=tuple((p.part_key,p.part_key+'.dxf',p.render_data) for p in parts)
    return proposal,tuple((p.part_key,p.render_data) for p in parts),geometry,rows

def saved_export_rows(snapshot):
    source,row=_source(snapshot)
    return _replay(source,row)

def validate(snapshot):
    source,row=_source(snapshot);_replay(source,row);return source

def confirm(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm, extra_screw_rows, manufacturing_confirmed):
    if snapshot!=expected_snapshot: raise ValueError(CHANGED)
    if manufacturing_confirmed is not True: raise ValueError(REQUIRED)
    source=deepcopy(_strict_record(snapshot,('model',KEY)))
    if type(source[KEY]) is not dict or type(source[KEY].get('version')) is not int or source[KEY]['version']!=check.VERSION: raise ValueError(CHANGED)
    bounds,pitch=_canonical(bounds_by_cover,max_pitch_mm)
    row={'base_sha256':_digest(source),'bounds_by_cover':bounds,'max_pitch_mm':pitch,'extra_screw_rows':[asdict(x) for x in check._screw_rows(extra_screw_rows)]}
    _replay(source,row)
    if snapshot!=source or snapshot!=expected_snapshot: raise ValueError(CHANGED)
    result=deepcopy(source);result[KEY]['version']=VERSION;result[KEY][RECORD]={**row,'record_sha256':_digest(row)}
    return result

def _workspace_result(proposal, geometry):
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    return ManufacturingResolveResult(geometry, ManufacturingDiagnosticsResult(), ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt())

def preview_workspace(snapshot, *, expected_snapshot, bounds_by_cover, max_pitch_mm, extra_screw_rows):
    if snapshot != expected_snapshot: raise ValueError(CHANGED)
    source=deepcopy(snapshot); bounds,pitch=_canonical(bounds_by_cover,max_pitch_mm)
    row={'bounds_by_cover':bounds,'max_pitch_mm':pitch,'extra_screw_rows':[asdict(x) for x in check._screw_rows(extra_screw_rows)]}
    proposal,_,geometry,_=_replay(source,row)
    _,(_,_,opening_bounds)=check.validate(source)
    if snapshot!=source or snapshot!=expected_snapshot: raise ValueError(CHANGED)
    return proposal,_workspace_result(proposal,geometry),opening_bounds

def project_workspace(snapshot):
    source,row=_source(snapshot)
    proposal,_,geometry,_=_replay(source,row)
    _,(_,_,opening_bounds)=check.validate(source)
    return proposal,_workspace_result(proposal,geometry),opening_bounds

def withdraw(snapshot, *, expected_snapshot, include_workspace=False, expected_withdrawn_snapshot=None):
    """Validate the entire committed v39 before returning its exact v37 CHECK owner."""
    if type(include_workspace) is not bool or not _same_source(snapshot, expected_snapshot):
        raise ValueError(CHANGED)
    witness = deepcopy(snapshot)
    candidate, row = _source(witness)
    if expected_withdrawn_snapshot is not None and not _same_source(candidate, expected_withdrawn_snapshot):
        raise ValueError(CHANGED)
    frozen_candidate = deepcopy(candidate)
    _replay(candidate, row)
    view = check.validate(candidate)[1] if include_workspace else None
    if (not _same_source(candidate, frozen_candidate)
            or not _same_source(witness, snapshot) or not _same_source(witness, expected_snapshot)
            or (expected_withdrawn_snapshot is not None
                and not _same_source(candidate, expected_withdrawn_snapshot))):
        raise ValueError(CHANGED)
    return (candidate, view) if include_workspace else candidate


def preview_saved_withdrawal(project_path, *, snapshot, expected_snapshot,
                              expected_source_sha256=None):
    """Read the real saved v39 source and project only its v37 CHECK view."""
    from pathlib import Path
    from hashlib import sha256
    from .wire_pull_saved_export import _read_project_file

    if not _same_source(snapshot, expected_snapshot):
        raise ValueError(CHANGED)
    witness = deepcopy(snapshot)
    path = Path(project_path)
    # The existing project reader validates the complete v39 replay via the
    # canonical saved-project owner, not a caller-provided geometry receipt.
    digest, saved = _read_project_file(path, expected_source_sha256)
    if not _same_source(saved, witness):
        raise ValueError(CHANGED)
    candidate, _row = _source(saved)
    frozen_candidate = deepcopy(candidate)
    view = check.validate(candidate)[1]
    if (not _same_source(candidate, frozen_candidate)
            or sha256(path.read_bytes()).hexdigest() != digest
            or not _same_source(witness, snapshot)
            or not _same_source(witness, expected_snapshot)):
        raise ValueError(CHANGED)
    return candidate, view, digest


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Preserve the already-confirmed physical pair set, never confirm new cuts."""
    source, row = _source(snapshot)
    _, _, previous, _ = _replay(source, row)
    proposal, edited, old_check, new_check = check._replay_hole_defaults_with_views(
        source, defaults=defaults, anchor_faces=anchor_faces,
    )
    retained = deepcopy(row)
    retained['base_sha256'] = _digest(edited)
    retained['record_sha256'] = _digest({key: value for key, value in retained.items()
                                         if key != 'record_sha256'})
    result = deepcopy(edited)
    result[KEY].update(version=VERSION, **{RECORD: retained})
    _, _, current, _ = saved_export_rows(result)

    def added_body_ops(geometry, base_geometry):
        already = base_geometry.part('box_body').render_data.scene.primitives
        return tuple(op for op in geometry.part('box_body').render_data.scene.primitives if op not in already)

    if (current.joints != previous.joints or current.parts[-3:] != previous.parts[-3:]
            or added_body_ops(current, new_check) != added_body_ops(previous, old_check)):
        raise ValueError(CHANGED)
    return proposal, result
