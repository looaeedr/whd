"""Explicit manufacturing source for the verified right shared-cover pair set."""
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import asdict, replace
from types import SimpleNamespace
from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import KEY, _strict_record, _resolved_geometry
from .wire_pull_right_shared_corners_project import _canonical
from . import wire_pull_right_shared_strip_project as check
from .wire_pull_right_shared_full_pairs_check import resolve

VERSION=39
RECORD='right_full_pairs_formal'
CHANGED='WIRE_PULL_RIGHT_FULL_PAIRS_SOURCE_CHANGED'
REQUIRED='WIRE_PULL_RIGHT_FULL_PAIRS_CONFIRMATION_REQUIRED'
FIELDS=('base_sha256','bounds_by_cover','max_pitch_mm','extra_screw_rows','record_sha256')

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
    view,derived=resolve(source,expected_snapshot=source,bounds_by_cover=bounds,max_pitch_mm=pitch,extra_screw_rows=row['extra_screw_rows'],_return_derived=True)
    base,_=check.validate(derived)
    cfg=derived[KEY][check.RECORD]
    opts=({'cover_thickness_by_id_mm':cfg['cover_thickness_by_id_mm']} if 'cover_thickness_by_id_mm' in cfg else {'cover_thickness_mm':cfg['cover_thickness_mm']})
    from .wire_pull_shared_opening_strip_check import _right_strip_on_confirmed_dual_endcaps
    proposal,result,_,base_rows=_right_strip_on_confirmed_dual_endcaps(base,_return_base_rows=True,identity=check.HOST,seam_u=cfg['seam_u'],strip_thickness_mm=cfg['strip_thickness_mm'],cover_thickness_mm=(opts.get('cover_thickness_by_id_mm') if 'cover_thickness_by_id_mm' in opts else opts['cover_thickness_mm']),screws=check._screw_rows(cfg['screws']))
    geometry=result.geometry;keys=('box_body','head','tail','lid','head_flat_cover','tail_flat_cover','right_shared_opening_cover_a','right_shared_opening_cover_b','right_shared_opening_u_strip')
    if tuple(p.part_key for p in geometry.parts)!=keys or tuple(k for k,_,_ in base_rows)!=keys[:6]: raise ValueError(CHANGED)
    old=geometry.part('box_body').render_data;new=view.body.render_data
    if not old.material.covers(new.material) or any(p not in new.scene.primitives for p in old.scene.primitives): raise ValueError(CHANGED)
    if tuple(p.part_key for p in (*view.covers,view.strip))!=keys[6:]: raise ValueError(CHANGED)
    replacement=_resolved_geometry(SimpleNamespace(parts=(view.body,*view.covers,view.strip),joints=geometry.joints))
    bykey={p.part_key:p for p in replacement.parts};parts=tuple(bykey.get(p.part_key,p) for p in geometry.parts)
    geometry=replace(geometry,parts=parts)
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
