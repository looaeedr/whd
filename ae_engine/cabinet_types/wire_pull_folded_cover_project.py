"""Source-only committed folded-cover CHECK; no manufacturing admission."""
from copy import deepcopy
from dataclasses import asdict, fields, replace
from hashlib import sha256
import json
from ..assembly_joint import AssemblyJoint
from ..contracts import FoldProfileSegment
from ..project_feature_codec import _encode
from .wire_pull_project import KEY, _strict_record, normalize_wire_pull_project_snapshot
from .wire_pull_folded_cover_check import resolve_left_u_min_fold_check

_VERSION=8
_KEY='folded_cover_check'
_FIELDS=('base_sha256','host_identity','host_edge','fold_axis','profile','span','thickness','joint','face_witness')


def _digest(value):
    def numeric(value):
        if isinstance(value,dict): return {k:numeric(v) for k,v in value.items()}
        if isinstance(value,list): return [numeric(v) for v in value]
        if isinstance(value,(int,float)) and not isinstance(value,bool): return float(value)
        return value
    return sha256(json.dumps(numeric(_encode(value)),sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()


def _base(snapshot):
    raw=deepcopy(snapshot[KEY])
    row=_strict_record(raw.pop(_KEY),_FIELDS)
    if raw.get('version')!=_VERSION:
        raise ValueError('WIRE_PULL_FOLD_CHECK_PROJECT_REQUIRED')
    raw['version']=1
    base={'model':snapshot['model'],KEY:raw}
    normalized=normalize_wire_pull_project_snapshot(base)
    if _encode(normalized)!=_encode(base) or row['base_sha256']!=_digest(normalized):
        raise ValueError('WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED')
    return normalized,row


def _recipe(row):
    profile=tuple(FoldProfileSegment(**_strict_record(p,(f.name for f in fields(FoldProfileSegment)))) for p in row['profile'])
    joint=AssemblyJoint.from_dict(row['joint'])
    if joint.to_dict()!=row['joint']:
        raise ValueError('WIRE_PULL_FOLD_CHECK_JOINT_INVALID')
    return dict(host_identity=row['host_identity'], host_edge=row['host_edge'],
                fold_axis=row['fold_axis'], profile=profile, span=row['span'],
                thickness=row['thickness'], joint=joint)


def _replay(base,row):
    try:
        check=resolve_left_u_min_fold_check(base,**_recipe(row))
    except (TypeError,KeyError,AttributeError) as exc:
        raise ValueError('WIRE_PULL_FOLD_CHECK_SOURCE_INVALID') from exc
    witness={'edge_world':[list(p) for p in check.edge_world], 'fold_tangent_world':list(check.fold_tangent_world)}
    if witness!=row['face_witness']:
        raise ValueError('WIRE_PULL_FOLD_CHECK_FACE_CHANGED')
    return check


def confirm(snapshot, *, host_identity, host_edge, fold_axis, profile, span, thickness, joint):
    base=normalize_wire_pull_project_snapshot(snapshot)
    if base!=snapshot or base[KEY]['version']!=1:
        raise ValueError('WIRE_PULL_FOLD_CHECK_BASE_REQUIRED')
    check=resolve_left_u_min_fold_check(base,host_identity=host_identity,host_edge=host_edge,
        fold_axis=fold_axis,profile=profile,span=span,thickness=thickness,joint=joint)
    row={'base_sha256':_digest(base),'host_identity':list(host_identity),'host_edge':host_edge,'fold_axis':fold_axis,
         'profile':[asdict(p) for p in profile],'span':span,'thickness':thickness,'joint':joint.to_dict(),
         'face_witness':{'edge_world':[list(p) for p in check.edge_world],
                         'fold_tangent_world':list(check.fold_tangent_world)}}
    result=deepcopy(base);result[KEY]['version']=_VERSION;result[KEY][_KEY]=row
    validate(result)
    return result


def validate(snapshot):
    _strict_record(snapshot,('model',KEY))
    base,row=_base(snapshot)
    return base,_replay(base,row)


def edit_width_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    """Re-confirm only a width edit of a saved v8 cover over its new host."""
    from .wire_pull_project import edit_part_fold_source, project_wire_pull_opening_controls

    base,_=validate(snapshot)
    original,bounds=project_wire_pull_opening_controls(base)
    candidate=edit_part_fold_source(
        base,part_key,axis,operator_rows,
        opening_bounds=bounds if opening_bounds is None else opening_bounds,
    )
    updated,updated_bounds=project_wire_pull_opening_controls(candidate)
    if updated_bounds != bounds:
        raise ValueError('WIRE_PULL_FOLD_CHECK_OPENING_EDIT_REQUIRED')
    if updated.spec != replace(original.spec,width=updated.spec.width):
        raise ValueError('WIRE_PULL_FOLD_CHECK_WIDTH_EDIT_REQUIRED')
    return confirm(candidate,**_recipe(snapshot[KEY][_KEY]))


def resize_width(snapshot, *, width):
    """Change absolute box width without moving any saved opening or promoting CHECK."""
    from math import isfinite
    from .wire_pull_holes import propose_with_openings
    from .wire_pull_project import build_wire_pull_project_snapshot, project_wire_pull_opening_controls

    base,_=validate(snapshot)
    original,bounds=project_wire_pull_opening_controls(base)
    if type(width) not in (int,float) or not isfinite(width) or width <= 0:
        raise ValueError('WIRE_PULL_FOLD_CHECK_DIMENSION_INVALID')
    if width == original.spec.width:
        return snapshot
    spec=replace(original.spec,width=width)
    rear,right,left,head,tail=bounds
    proposal=propose_with_openings(
        spec,original.options,rear_bounds=rear,right_bounds=right,left_bounds=left,
        head_bounds=head,tail_bounds=tail,manual=original.manual,overrides=original.overrides,
        additions=original.additions,removed=original.removed,sizes=original.sizes)
    if proposal.conflicts:
        raise ValueError('WIRE_PULL_HOLE_CONFLICT')
    candidate=build_wire_pull_project_snapshot(spec,proposal)
    _,updated_bounds=project_wire_pull_opening_controls(candidate)
    if updated_bounds != bounds:
        raise ValueError('WIRE_PULL_FOLD_CHECK_OPENING_EDIT_REQUIRED')
    return confirm(candidate,**_recipe(snapshot[KEY][_KEY]))


def withdraw(snapshot):
    base,_=validate(snapshot)
    return base


def _display_geometry(physical, check, row, render, mesh):
    """Build the same assembly display object for plain and paired CHECK."""
    from ..contracts import ResolvedManufacturingGeometry, ResolvedManufacturingPart
    from ..final_scene_box_body_bend_lines import contract_fold_profile_rows
    from .wire_pull_project import _resolved_geometry
    scene = _resolved_geometry(physical)
    profile = tuple(FoldProfileSegment(**p) for p in row['profile'])
    transverse = (FoldProfileSegment(row['span'], phase6_key='span'),)
    cover = ResolvedManufacturingPart(
        part_key=check.joint.subject_part, render_data=render,
        x_profile=tuple(contract_fold_profile_rows(profile)),
        y_profile=tuple(contract_fold_profile_rows(transverse)),
        formed_world_triangles=mesh)
    return ResolvedManufacturingGeometry(parts=(*scene.parts, cover), joints=(*scene.joints, check.joint))


def project_check_view(snapshot):
    """Engine-owned display projection of replayed CHECK, not manufacturing."""
    from ..manufacturing_contracts import (ManufacturingResolveResult,ManufacturingDiagnosticsResult,
        ManufacturingMutationResult,ManufacturingEffects,ManufacturingCacheReceipt)
    from .wire_pull_project import project_wire_pull_opening_controls
    from .wire_pull_holes import confirm_topology
    from .wire_pull_topology import _render
    base,check=validate(snapshot)
    proposal,bounds=project_wire_pull_opening_controls(base)
    physical=confirm_topology(proposal.spec,proposal,manual=proposal.manual)
    row=snapshot[KEY][_KEY]
    profile=tuple(FoldProfileSegment(**p) for p in row['profile'])
    render=_render(check.joint.subject_part,profile,row['span'])
    geometry=_display_geometry(physical,check,row,render,check.cover_triangles)
    result=ManufacturingResolveResult(geometry,
        ManufacturingDiagnosticsResult(warnings=('WIRE_PULL_FOLDED_COVER_CHECK_ONLY',)),
        ManufacturingMutationResult(),ManufacturingEffects(),ManufacturingCacheReceipt())
    return proposal,result,bounds


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Replay the same saved Fold on the edited standard-board source."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, before = validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    result = confirm(edited, **_recipe(snapshot[KEY][_KEY]))
    _, after = validate(result)
    if after != before:
        raise ValueError('WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED')
    return proposal, result
