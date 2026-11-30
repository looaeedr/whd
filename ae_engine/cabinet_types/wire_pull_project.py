"""Source-only standard wire-pull project state, within the existing .p6fold schema.

Persist confirmed operator inputs and stable owner witnesses, never FinalScene
or mesh. All reconstruction uses the existing P1/P2 source owners.
"""
from dataclasses import asdict, fields, replace
from copy import deepcopy
from math import isclose, isfinite
from collections.abc import Mapping

from ..contracts import WirePullBoxSpec
from .policy import canonical_family_name, resolve_standard_cabinet_topology
from .wire_pull_holes import HoleDefaults, HoleOptions, HoleAddition, HoleSizeOverride, propose, confirm

KEY = 'wire_pull_standard'
FAMILY = '拉線箱'


def is_wire_pull_project_snapshot(snapshot):
    return KEY in snapshot or canonical_family_name(snapshot) == FAMILY


def _strict_record(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError('WIRE_PULL_PROJECT_SOURCE_INVALID')
    return value


def _typed(cls, value):
    return cls(**_strict_record(value, (f.name for f in fields(cls))))


def _identity(spec, proposal):
    topology = resolve_standard_cabinet_topology(spec)
    identity = {
        'parts': [[p.part_key, [f.face_id for f in p.mounting_faces]] for p in topology.parts],
        'holes': [[m.group_id, m.kind, m.part_key, m.face_id] for m in proposal.members],
    }
    # Historical flat identity stays byte-compatible. New folded sources bind
    # the exact rule revision and role; never silently promote an old preview.
    rules = [[p.part_key,list(p.render_data.metadata['wire_pull_corner_rules'])]
             for p in topology.parts if 'wire_pull_corner_rules' in p.render_data.metadata]
    if rules:
        identity['corner_rules'] = rules
    return identity


def _source_snapshot(spec, proposal):
    if canonical_family_name(spec.model_name) != FAMILY or spec.model_name != FAMILY:
        raise ValueError('WIRE_PULL_PROJECT_FAMILY_INVALID')
    # Standard project UI has no nonzero-clearance control. Do not silently
    # turn a legacy explicit preview into a standard job on reload.
    if spec.head_clearance_mm != 0 or spec.tail_clearance_mm != 0:
        raise ValueError('WIRE_PULL_STANDARD_INSERT_ZERO_REQUIRED')
    return {'model': FAMILY, KEY: {
        'version': 1,
        'spec': asdict(spec), 'options': asdict(proposal.options),
        'manual': [[key, list(features)] for key, features in proposal.manual],
        'overrides': [[key, list(point)] for key, point in proposal.overrides],
        'additions': [{**asdict(a), 'xy': list(a.xy)} for a in proposal.additions],
        'removed': list(proposal.removed), 'sizes': [asdict(s) for s in proposal.sizes],
        'identity': _identity(spec, proposal),
    }}


def build_wire_pull_project_snapshot(spec, proposal):
    # Reject stale/conflicting proposals through the original confirmation owner.
    confirm(spec, proposal, manual=proposal.manual)
    return _source_snapshot(spec, proposal)


def restore_wire_pull_project_snapshot(snapshot):
    _strict_record(snapshot, ('model', KEY))
    if snapshot['model'] != FAMILY:
        raise ValueError('WIRE_PULL_PROJECT_FAMILY_INVALID')
    raw = _strict_record(snapshot[KEY], ('version', 'spec', 'options', 'manual',
                                         'overrides', 'additions', 'removed', 'sizes', 'identity'))
    if type(raw['version']) is not int or raw['version'] != 1:
        raise ValueError('WIRE_PULL_PROJECT_VERSION_UNSUPPORTED')
    source = raw['spec']
    # Version 1 flat projects predate adjustable three-edge cap fields. Only
    # that exact historical shape may fill unused DTO defaults; do not migrate
    # its physical topology or accept incomplete new folded sources.
    new_fields = {f.name for f in fields(WirePullBoxSpec) if f.name.startswith(("head_", "tail_")) and f.name.endswith("_material_mm")}
    all_fields = {f.name for f in fields(WirePullBoxSpec)}
    if (isinstance(source, dict) and set(source) == all_fields-new_fields
            and source.get('head_form') == source.get('tail_form') == 'flat'):
        spec = WirePullBoxSpec(**source)
    else:
        spec = _typed(WirePullBoxSpec, source)
    options = dict(_strict_record(raw['options'], (f.name for f in fields(HoleOptions))))
    options['defaults'] = _typed(HoleDefaults, options['defaults'])
    additions = []
    for record in raw['additions']:
        row = dict(_strict_record(record, (f.name for f in fields(HoleAddition))))
        row['xy'] = tuple(row['xy'])
        additions.append(HoleAddition(**row))
    proposal = propose(spec, HoleOptions(**options), manual=raw['manual'],
                       overrides=raw['overrides'], additions=additions,
                       removed=raw['removed'], sizes=tuple(_typed(HoleSizeOverride, r) for r in raw['sizes']))
    renders = confirm(spec, proposal, manual=proposal.manual)
    canonical = _source_snapshot(spec, proposal)
    if raw['identity'] != canonical[KEY]['identity']:
        raise ValueError('WIRE_PULL_PROJECT_PHYSICAL_IDENTITY_CHANGED')
    return proposal, renders


def edit_part_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    """Build a P1 source candidate from the existing single-part Fold editor.

    The editor supplies outside dimensions in its established UI convention.
    This Engine owner maps only source-backed dimensions into WirePullBoxSpec,
    resolves the complete shared topology, and keeps the existing hole/joint
    authorities in force. Fold angles and profile topology are fixed by the
    current orthogonal P1 Joint source.
    """
    from ..operator_fold_editor import (
        commit_operator_fold_editor_rows,
        normalize_operator_fold_editor_control,
        project_operator_fold_editor_angle,
        project_operator_fold_editor_display_rows,
    )
    from .policy import resolve_standard_cabinet_topology
    from .wire_pull_holes import propose, propose_with_openings

    if opening_bounds is not None:
        if (not isinstance(opening_bounds, (tuple, list))
                or len(opening_bounds) not in (2, 3, 4, 5)):
            raise ValueError("WIRE_PULL_PART_FOLD_OPENING_SOURCE_INVALID")
        opening_bounds = tuple(opening_bounds)

    if type(part_key) is not str or part_key not in ("box_body", "head", "tail", "lid"):
        raise ValueError("WIRE_PULL_PART_FOLD_SOURCE_REQUIRED")
    if type(axis) is not str or axis not in ("X", "Y"):
        raise ValueError("WIRE_PULL_PART_FOLD_AXIS_INVALID")
    proposal, _ = restore_wire_pull_project_snapshot(snapshot)
    spec = proposal.spec
    topology = resolve_standard_cabinet_topology(spec)
    part = topology.part(part_key)
    source = tuple(getattr(part, axis.lower() + "_profile"))
    old_rows = tuple({
        "len": float(row.length),
        **({"angle": float(row.angle)} if row.angle is not None else {}),
        **({"core": row.core} if row.core is not None else {}),
        **({"phase6_key": row.phase6_key} if row.phase6_key is not None else {}),
    } for row in source)
    try:
        raw_rows = tuple(operator_rows)
    except TypeError as exc:
        raise ValueError("WIRE_PULL_PART_FOLD_ROWS_INVALID") from exc
    if len(raw_rows) != len(old_rows) or any(not isinstance(row, Mapping) for row in raw_rows):
        raise ValueError("WIRE_PULL_PART_FOLD_TOPOLOGY_UNSUPPORTED")

    normalized = []
    for old, raw in zip(old_rows, raw_rows):
        if set(raw) - {"len", "angle"} or "len" not in raw:
            raise ValueError("WIRE_PULL_PART_FOLD_ROWS_INVALID")
        if ("angle" in raw) != ("angle" in old):
            raise ValueError("WIRE_PULL_PART_FOLD_TOPOLOGY_UNSUPPORTED")
        row = {"len": normalize_operator_fold_editor_control(raw["len"], field="len")}
        if "angle" in raw:
            angle = normalize_operator_fold_editor_control(raw["angle"], field="angle")
            if project_operator_fold_editor_angle(angle) != old["angle"]:
                raise ValueError("WIRE_PULL_PART_FOLD_ANGLE_UNSUPPORTED")
            row["angle"] = angle
        normalized.append(row)

    display_rows = project_operator_fold_editor_display_rows(old_rows, spec.thickness)
    changed_indexes = tuple(
        index for index, (raw, display) in enumerate(zip(normalized, display_rows))
        if raw["len"] != normalize_operator_fold_editor_control(display["len"], field="len")
    )
    if not changed_indexes:
        return deepcopy(snapshot)

    converted = commit_operator_fold_editor_rows(old_rows, normalized, spec.thickness)
    requested_rows = [dict(row) for row in old_rows]
    for index in changed_indexes:
        requested_rows[index]["len"] = float(converted[index]["len"])
        value = requested_rows[index]["len"]
        if isinstance(value, bool) or not isfinite(value) or value <= 1e-6:
            raise ValueError("WIRE_PULL_INVALID_DIMENSION: " + str(old_rows[index].get("phase6_key")))

    # Each editable dimension has one existing source owner. Core spans that
    # coincide with a Cabinet W/H/D are solved as a source delta and then
    # checked against the rebuilt physical profile below. Returning/Frame
    # material uses only the already persisted WirePullBoxSpec fields.
    source_values = {}
    source_deltas = {}

    def assign_material(field, value):
        previous = source_values.get(field)
        if previous is not None and not isclose(previous, value, rel_tol=0.0, abs_tol=1e-6):
            raise ValueError("WIRE_PULL_PART_DIMENSION_SOURCE_UNSUPPORTED")
        source_values[field] = value

    def assign_dimension(field, old_length, new_length):
        delta = new_length - old_length
        previous = source_deltas.get(field)
        if previous is not None and not isclose(previous, delta, rel_tol=0.0, abs_tol=1e-6):
            raise ValueError("WIRE_PULL_PART_DIMENSION_SOURCE_UNSUPPORTED")
        source_deltas[field] = delta

    def source_owner(row):
        key = row.get("phase6_key")
        if part_key == "box_body":
            if axis == "X":
                return {
                    "front_left_return": ("material", "left_return_material_mm"),
                    "left": ("dimension", "depth"),
                    "rear": ("dimension", "width"),
                    "right": ("dimension", "depth"),
                    "front_right_return": ("material", "right_return_material_mm"),
                }.get(key)
            return {"height": ("dimension", "height")}.get(key)
        if part_key in ("head", "tail"):
            if axis == "X":
                return {
                    "yl1": ("material", part_key + "_left_material_mm"),
                    "endcap_w_core": ("dimension", "width"),
                    "yr1": ("material", part_key + "_right_material_mm"),
                }.get(key)
            if key == "endcap_d_core":
                return ("dimension", "depth")
            if key == "fw":
                return ("return_pair", "left_return_material_mm")
            if key == "ybottom1":
                return ("material", part_key + "_bottom_material_mm")
        if key in ("flat", "span"):
            if part_key == "lid":
                return ("dimension", "width" if axis == "X" else "height")
            if part_key in ("head", "tail"):
                return ("dimension", "width" if axis == "X" else "depth")
        return None

    for index in changed_indexes:
        old, desired = old_rows[index], requested_rows[index]
        owner = source_owner(old)
        if owner is None:
            raise ValueError("WIRE_PULL_PART_DIMENSION_SOURCE_UNSUPPORTED")
        kind, field = owner
        if kind == "material":
            assign_material(field, desired["len"])
        elif kind == "dimension":
            assign_dimension(field, old["len"], desired["len"])
        elif kind == "return_pair":
            assign_material("left_return_material_mm", desired["len"])
            assign_material("right_return_material_mm", desired["len"])

    updates = dict(source_values)
    for field, delta in source_deltas.items():
        updates[field] = float(getattr(spec, field)) + delta
    candidate_spec = replace(spec, **updates)
    candidate_topology = resolve_standard_cabinet_topology(candidate_spec)
    candidate_rows = tuple(getattr(candidate_topology.part(part_key), axis.lower() + "_profile"))
    if len(candidate_rows) != len(requested_rows) or any(
        candidate.phase6_key != desired.get("phase6_key")
        or candidate.core != desired.get("core")
        or candidate.angle != desired.get("angle")
        or not isclose(candidate.length, desired["len"], rel_tol=0.0, abs_tol=1e-6)
        for candidate, desired in zip(candidate_rows, requested_rows)
    ):
        raise ValueError("WIRE_PULL_PART_DIMENSION_SOURCE_UNSUPPORTED")

    if opening_bounds is None:
        updated = propose(
            candidate_spec, proposal.options, manual=proposal.manual,
            overrides=proposal.overrides, additions=proposal.additions,
            removed=proposal.removed, sizes=proposal.sizes,
        )
    else:
        rear_bounds, right_bounds = opening_bounds[:2]
        opening_sources = {
            "rear_bounds": rear_bounds,
            "right_bounds": right_bounds,
        }
        if len(opening_bounds) >= 3:
            opening_sources["left_bounds"] = opening_bounds[2]
        if len(opening_bounds) >= 4:
            opening_sources["head_bounds"] = opening_bounds[3]
        if len(opening_bounds) == 5:
            opening_sources["tail_bounds"] = opening_bounds[4]
        updated = propose_with_openings(
            candidate_spec, proposal.options,
            **opening_sources,
            manual=proposal.manual, overrides=proposal.overrides,
            additions=proposal.additions, removed=proposal.removed, sizes=proposal.sizes,
        )
    if updated.conflicts:
        raise ValueError("WIRE_PULL_HOLE_CONFLICT: " + "; ".join(updated.conflicts))
    candidate_snapshot = _source_snapshot(candidate_spec, updated)
    restore_wire_pull_project_snapshot(candidate_snapshot)
    return candidate_snapshot


def normalize_wire_pull_project_snapshot(snapshot):
    proposal, _ = restore_wire_pull_project_snapshot(snapshot)
    return deepcopy(_source_snapshot(proposal.spec, proposal))


def resolve_committed_manufacturing(request, snapshot):
    """Normalize the confirmed P1 source into the existing common result.

    No legacy PartSpec fallback, dimension defaults, placement or relief replay.
    The saved-source export admission remains the existing P1 authority.
    """
    from ..project_feature_codec import _decode
    from ..contracts import ResolvedManufacturingGeometry
    from ..assembly_scene_part import AssemblyScenePart
    from ..resolved_manufacturing_parts import materialize_resolved_manufacturing_parts
    from ..final_scene_box_body_bend_lines import contract_fold_profile_rows
    from ..manufacturing_contracts import (
        ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt,
    )
    from .wire_pull_holes import (
        confirm_topology, REAR_OPENING, RIGHT_OPENING, LEFT_OPENING, HEAD_OPENING, TAIL_OPENING,
    )
    from .wire_pull_topology import PART_KEYS

    if (request.cabinet_model and canonical_family_name(request.cabinet_model) != FAMILY
            or request.parts or request.settings or request.box_dimensions
            or request.corner_state or request.endcap_fw or request.endcap_bottom_wrap
            or request.assembly_graph or request.operator_finished_dimensions is not None
            or request.assembly_intent or request.allow_3d_fallback or request.relief_clearance
            or (request.canonical_part_keys and request.canonical_part_keys != PART_KEYS)):
        raise ValueError("WIRE_PULL_COMMON_REQUEST_SOURCE_CONFLICT")
    proposal, _ = restore_wire_pull_project_snapshot(_decode(snapshot))
    physical = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    parts = materialize_resolved_manufacturing_parts(tuple(
        AssemblyScenePart(
            part_key=p.part_key, render_data=p.render_data,
            x_profile=tuple(contract_fold_profile_rows(p.x_profile)),
            y_profile=tuple(contract_fold_profile_rows(p.y_profile)),
            formed_world_triangles=p.world_triangles,
            mounting_faces=p.mounting_faces,
        ) for p in physical.parts
    ))
    warnings = tuple(
        blocker for source_type, blocker in (
            (REAR_OPENING, "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"),
            (RIGHT_OPENING, "WIRE_PULL_RIGHT_SIDE_OPENING_UNVERIFIED"),
            (LEFT_OPENING, "WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED"),
            (HEAD_OPENING, "WIRE_PULL_HEAD_COVER_JOINT_UNVERIFIED"),
            (TAIL_OPENING, "WIRE_PULL_TAIL_COVER_JOINT_UNVERIFIED"),
        ) if any(f.source_type == source_type for _, features in proposal.manual for f in features)
    )
    return ManufacturingResolveResult(
        ResolvedManufacturingGeometry(parts=parts, joints=physical.joints),
        ManufacturingDiagnosticsResult(warnings=warnings),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
    )
