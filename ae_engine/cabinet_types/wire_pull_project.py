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
from .wire_pull_holes import (
    FIXED_LAYOUT_LEGACY, FIXED_LAYOUT_SPAN_TIERS,
    HoleDefaults, HoleOptions, HoleAddition, HoleSizeOverride, propose, confirm,
    addition_owner, UV_ANCHOR_NORMALS,
)

KEY = 'wire_pull_standard'
FAMILY = '拉線箱'
_UNSET_ANCHOR_FACES = object()
_UNPAIRED_OVERLAY_VERSIONS = frozenset((2, 4, 5, 6))
_DERIVED_HOLE_DEFAULT_EDIT_VERSIONS = frozenset((7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40))
_HOLE_DEFAULT_EDIT_VERSIONS = (frozenset((1, 3, 15)) | _UNPAIRED_OVERLAY_VERSIONS
                               | _DERIVED_HOLE_DEFAULT_EDIT_VERSIONS)


def is_wire_pull_project_snapshot(snapshot):
    return KEY in snapshot or canonical_family_name(snapshot) == FAMILY


def _hole_addition_record(addition):
    # Keep the original four-field record exactly for legacy groups. Explicit
    # UV is a new, discriminated source, never inferred from two XY numbers.
    common = dict(group_id=addition.group_id, kind=addition.kind, face_id=addition.face_id)
    owner, _ = addition_owner(addition)
    if addition.part_key is not None:
        common['part_key'] = owner
    if addition.face_uv is None:
        return dict(common, xy=list(addition.xy))
    return dict(common, xy=None, face_uv=list(addition.face_uv))


def _hole_addition_from_record(record):
    keys = ('group_id', 'kind', 'face_id', 'xy')
    side = isinstance(record, dict) and 'face_uv' in record
    owned = isinstance(record, dict) and 'part_key' in record
    fields = (*keys, 'face_uv', 'part_key') if owned else ((*keys, 'face_uv') if side else keys)
    values = dict(_strict_record(record, fields))
    point_key = 'face_uv' if side else 'xy'
    if (side and values['xy'] is not None or not isinstance(values[point_key], (tuple, list))
            or owned and values['part_key'] not in ('head', 'tail', 'lid')):
        raise ValueError('WIRE_PULL_PROJECT_SOURCE_INVALID')
    values[point_key] = tuple(values[point_key])
    addition = HoleAddition(**values)
    try:
        addition_owner(addition)
    except ValueError as exc:
        raise ValueError('WIRE_PULL_PROJECT_SOURCE_INVALID') from exc
    return addition


def _strict_record(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError('WIRE_PULL_PROJECT_SOURCE_INVALID')
    return value


def _typed(cls, value):
    return cls(**_strict_record(value, (f.name for f in fields(cls))))


def _identity(spec, proposal, *, physical=None, extra_members=()):
    topology = physical if physical is not None else resolve_standard_cabinet_topology(spec)
    identity = {
        'parts': [[p.part_key, [f.face_id for f in p.mounting_faces]] for p in topology.parts],
        'holes': [[m.group_id, m.kind, m.part_key, m.face_id]
                  for m in (*proposal.members, *extra_members)],
    }
    # Historical flat identity stays byte-compatible. New folded sources bind
    # the exact rule revision and role; never silently promote an old preview.
    rules = [[p.part_key,list(p.render_data.metadata['wire_pull_corner_rules'])]
             for p in topology.parts if 'wire_pull_corner_rules' in p.render_data.metadata]
    if rules:
        identity['corner_rules'] = rules
    return identity


_COVER_FIELD = 'rear_flat_cover_thickness_mm'
_COVER_KEY = 'rear_flat_cover'
_LEFT_COVER_FIELD = 'left_flat_cover_thickness_mm'
_LEFT_COVER_KEY = 'left_flat_cover'
_RIGHT_COVER_FIELD = 'right_flat_cover_thickness_mm'
_RIGHT_COVER_KEY = 'right_flat_cover'
_FIXED_HOLES_KEY = 'rear_fixed_holes'
_FIXED_HOLES_JOINT = 'rear_flat_cover:rear'
_RECORD_FIELDS = ('version', 'spec', 'options', 'manual', 'overrides',
                  'additions', 'removed', 'sizes', 'identity')


def _cover_record(thickness):
    from .wire_pull_holes import REAR_OPENING
    from .wire_pull_topology import REAR_FLAT_COVER_KEY, _number
    return {'part_key': REAR_FLAT_COVER_KEY, 'host_part': 'box_body',
            'host_face': 'rear', 'opening_source': REAR_OPENING,
            'form': 'flat_overlay', 'thickness_mm': _number(thickness, 'rear_cover_thickness')}


def _left_cover_record(thickness):
    from .wire_pull_topology import LEFT_FLAT_COVER_KEY, _number
    return {'part_key':LEFT_FLAT_COVER_KEY,'host_part':'box_body','host_face':'left',
            'form':'flat_overlay','thickness_mm':_number(thickness,'left_cover_thickness')}


def _right_cover_record(thickness):
    from .wire_pull_topology import _number
    return {'part_key':'right_flat_cover', 'host_part':'box_body', 'host_face':'right',
            'form':'flat_overlay', 'thickness_mm':_number(thickness,'right_cover_thickness')}


def _bare_proposal(proposal):
    # The original opening is authored in the original four-part source UV.
    # The installed physical scene is re-derived by the same CHECK solver,
    # never by reinterpreting that UV against a shortened side material.
    if (proposal.spec.rear_flat_cover_thickness_mm is None
            and proposal.spec.left_flat_cover_thickness_mm is None
            and proposal.spec.right_flat_cover_thickness_mm is None):
        return proposal
    return replace(proposal, spec=replace(proposal.spec,
        rear_flat_cover_thickness_mm=None,left_flat_cover_thickness_mm=None,
        right_flat_cover_thickness_mm=None))


def _rear_fixed_holes_record(check):
    groups = tuple(dict.fromkeys(member.group_id for member in check.members))
    return {'joint_id': check.joint_id, 'group_ids': list(groups)}


def _source_snapshot(spec, proposal, *, physical=None, rear_fixed_holes=None):
    if canonical_family_name(spec.model_name) != FAMILY or spec.model_name != FAMILY:
        raise ValueError('WIRE_PULL_PROJECT_FAMILY_INVALID')
    if spec.head_clearance_mm != 0 or spec.tail_clearance_mm != 0:
        raise ValueError('WIRE_PULL_STANDARD_INSERT_ZERO_REQUIRED')
    if spec != proposal.spec:
        raise ValueError('WIRE_PULL_PROJECT_SOURCE_INVALID')
    spec_data = asdict(spec)
    cover_t = spec_data.pop(_COVER_FIELD)
    left_cover_t = spec_data.pop(_LEFT_COVER_FIELD)
    right_cover_t = spec_data.pop(_RIGHT_COVER_FIELD)
    cover = None if cover_t is None else _cover_record(cover_t)
    left_cover = None if left_cover_t is None else _left_cover_record(left_cover_t)
    right_cover = None if right_cover_t is None else _right_cover_record(right_cover_t)
    if cover is not None and (right_cover is not None or (left_cover is not None and rear_fixed_holes is None)):
        raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
    if cover is not None and left_cover is not None and physical is None:
        raise ValueError('WIRE_PULL_REAR_LEFT_PHYSICAL_SOURCE_REQUIRED')
    if cover is not None and physical is None:
        physical = _resolve_rear_flat_cover_physical(_bare_proposal(proposal), cover['thickness_mm'])
    if left_cover is not None and right_cover is not None and physical is None:
        physical = _resolve_both_side_covers(_bare_proposal(proposal),left_cover['thickness_mm'],right_cover['thickness_mm'])
    if left_cover is not None and physical is None:
        physical = _resolve_left_flat_cover_physical(_bare_proposal(proposal), left_cover['thickness_mm'])
    if right_cover is not None and physical is None:
        physical = _resolve_right_flat_cover_physical(_bare_proposal(proposal), right_cover['thickness_mm'])
    if rear_fixed_holes is not None and cover is None:
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_COVER_SOURCE_REQUIRED')
    hole_options = asdict(proposal.options)
    if proposal.options.anchor_faces is None:
        # Legacy v1 source remains byte-for-byte stable and means rear only.
        hole_options.pop('anchor_faces')
    else:
        hole_options['anchor_faces'] = [list(identity) for identity in proposal.options.anchor_faces]
    if proposal.options.fixed_layout == FIXED_LAYOUT_LEGACY:
        # Keep legacy archives canonical, including exact identity/source hashes.
        del hole_options["fixed_layout"]
    raw = {
        'version': (7 if cover is not None and left_cover is not None and rear_fixed_holes is not None else 6 if left_cover is not None and right_cover is not None else 5 if right_cover is not None else 4 if left_cover is not None else
                    3 if rear_fixed_holes is not None else
                    1 if cover is None else 2),
        'spec': spec_data, 'options': hole_options,
        'manual': [[key, list(features)] for key, features in proposal.manual],
        'overrides': [[key, list(point)] for key, point in proposal.overrides],
        'additions': [_hole_addition_record(a) for a in proposal.additions],
        'removed': list(proposal.removed), 'sizes': [asdict(s) for s in proposal.sizes],
        'identity': _identity(
            spec, proposal, physical=physical,
            extra_members=() if rear_fixed_holes is None else rear_fixed_holes.members,
        ),
    }
    if cover is not None:
        raw[_COVER_KEY] = cover
    if left_cover is not None:
        raw[_LEFT_COVER_KEY] = left_cover
    if right_cover is not None:
        raw[_RIGHT_COVER_KEY] = right_cover
    if rear_fixed_holes is not None:
        if rear_fixed_holes.joint_id != _FIXED_HOLES_JOINT:
            raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_SOURCE_INVALID')
        raw[_FIXED_HOLES_KEY] = _rear_fixed_holes_record(rear_fixed_holes)
    return {'model': FAMILY, KEY: raw}


def build_wire_pull_project_snapshot(spec, proposal):
    # A legacy four-part edit is not allowed to silently discard a confirmed
    # cover. Only the dedicated project transaction may edit/remove it.
    if spec.rear_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')
    if spec.left_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_LEFT_COVER_PROJECT_SOURCE_REQUIRED')
    if spec.right_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_RIGHT_COVER_PROJECT_SOURCE_REQUIRED')
    confirm(spec, proposal, manual=proposal.manual)
    return _source_snapshot(spec, proposal)


def supports_wire_pull_hole_defaults_source(snapshot):
    """Read-only control availability; not a source or manufacturing receipt."""
    row = snapshot.get(KEY) if isinstance(snapshot, Mapping) else None
    return (isinstance(row, Mapping) and type(row.get("version")) is int
            and row["version"] in _HOLE_DEFAULT_EDIT_VERSIONS)


def propose_wire_pull_hole_defaults(snapshot, *, expected_snapshot, defaults,
                                    anchor_faces=_UNSET_ANCHOR_FACES):
    """Return an immutable six-default edit for an existing standard project.

    The original project remains the source until its caller confirms the
    candidate. Existing manual features and all other hole-source records are
    replayed through the same canonical proposal owner.
    """
    from ..project_feature_codec import _decode

    decoded = _decode(snapshot)
    expected = _decode(expected_snapshot)
    if decoded != expected:
        raise ValueError('WIRE_PULL_PROJECT_SOURCE_CHANGED')
    row = decoded.get(KEY) if isinstance(decoded, dict) else None
    if (not isinstance(row, dict) or type(row.get('version')) is not int
            or row['version'] not in _HOLE_DEFAULT_EDIT_VERSIONS):
        raise ValueError('WIRE_PULL_HOLE_DEFAULTS_PROJECT_VERSION_UNSUPPORTED')
    if row['version'] in (30, 32):
        from .wire_pull_l_primary_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] in (31, 33):
        from .wire_pull_l_formal_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 25:
        from .wire_pull_mixed_strip_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 26:
        from .wire_pull_mixed_strip_manufacturing_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 37:
        from .wire_pull_right_shared_strip_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 38:
        from .wire_pull_right_shared_corners_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 39:
        from .wire_pull_right_full_pairs_formal import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] in (11, 40):
        from .wire_pull_shared_opening_strip_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] in (10, 36):
        # Both corners are committed CHECKs over the same v1 authority.
        # Validate the existing CHECK before editing its base, then reconfirm
        # the original amount using the same physical corner owner.
        if row['version'] == 10:
            from . import wire_pull_head_corner_project as corner
        else:
            from . import wire_pull_tail_corner_project as corner
        base = corner.withdraw(decoded)
        _, edited = propose_wire_pull_hole_defaults(
            base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
        )
        candidate, proposal, _ = corner.confirm(
            edited, amount_t=row[corner._RECORD]['amount_t'],
        )
        return proposal, candidate
    if row['version'] == 7:
        return _replay_rear_left_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 9:
        from .wire_pull_left_pair_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 8:
        from .wire_pull_folded_cover_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 34:
        from .wire_pull_folded_cover_pair_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 35:
        from .wire_pull_folded_cover_manufacturing_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] in (12, 13):
        from .wire_pull_left_seal_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 14:
        from .wire_pull_independent_cover_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 19:
        from .wire_pull_three_cover_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 21:
        from .wire_pull_three_cover_fixed_pair_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] in (22, 27):
        from .wire_pull_three_cover_manufacturing_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 28:
        from .wire_pull_opposed_right_seal_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 29:
        from .wire_pull_opposed_right_seal_manufacturing_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 20:
        from .wire_pull_head_tail_flat_cover_project import replay_dual_hole_defaults
        return replay_dual_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 23:
        from .wire_pull_dual_endcap_fastener_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 24:
        from .wire_pull_dual_endcap_fastener_manufacturing_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 16:
        from .wire_pull_head_tail_flat_cover_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 17:
        from .wire_pull_head_tail_fastener_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 18:
        from .wire_pull_head_tail_fastener_manufacturing_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    if row['version'] == 15:
        from .wire_pull_rear_seal_project import replay_hole_defaults
        return replay_hole_defaults(decoded, defaults=defaults, anchor_faces=anchor_faces)
    original, _renders, physical, saved_fixed = _restore_project(
        decoded, return_fixed_holes=True,
    )
    has_rear_pairs = row['version'] == 3
    if has_rear_pairs != (physical is not None and saved_fixed is not None):
        raise ValueError('WIRE_PULL_HOLE_DEFAULTS_PROJECT_VERSION_UNSUPPORTED')
    has_unpaired_overlay = row['version'] in _UNPAIRED_OVERLAY_VERSIONS
    if not has_rear_pairs and (physical is not None) != has_unpaired_overlay:
        raise ValueError('WIRE_PULL_HOLE_DEFAULTS_PROJECT_VERSION_UNSUPPORTED')
    if isinstance(defaults, HoleDefaults):
        checked_defaults = defaults
    elif isinstance(defaults, Mapping):
        checked_defaults = _typed(HoleDefaults, dict(defaults))
    else:
        raise ValueError('WIRE_PULL_HOLE_DEFAULTS_REQUIRED')
    option_changes = {'defaults': checked_defaults}
    if anchor_faces is not _UNSET_ANCHOR_FACES:
        if not isinstance(anchor_faces, (tuple, list)):
            raise ValueError('WIRE_PULL_ANCHOR_FACE_SELECTION_INVALID')
        try:
            option_changes['anchor_faces'] = tuple(tuple(identity) for identity in anchor_faces)
        except TypeError as exc:
            raise ValueError('WIRE_PULL_ANCHOR_FACE_SELECTION_INVALID') from exc
    proposal = propose(
        _bare_proposal(original).spec,
        replace(original.options, **option_changes),
        manual=original.manual,
        overrides=original.overrides,
        additions=original.additions,
        removed=original.removed,
        sizes=original.sizes,
    )
    if proposal.conflicts:
        raise ValueError('WIRE_PULL_HOLE_DEFAULTS_CONFLICT:' + '|'.join(proposal.conflicts))
    if has_unpaired_overlay:
        # Replay the original installed-overlay stock; the unchanged writer
        # still refuses a rear cover without confirmed paired fastener holes.
        proposal = replace(proposal, spec=original.spec)
        return proposal, _source_snapshot(original.spec, proposal)
    if not has_rear_pairs:
        candidate = build_wire_pull_project_snapshot(proposal.spec, proposal)
        return proposal, candidate

    # The incoming v3 fixed-pair record has already been revalidated. Reuse
    # the original bare plate proposal, installed-cover owner and paired-hole
    # solver; never transplant stale positions or infer a different cover.
    from .wire_pull_holes import _propose_rear_flat_cover_fixed_holes_check_from_source
    physical = _resolve_rear_flat_cover_physical(
        proposal, original.spec.rear_flat_cover_thickness_mm,
    )
    proposal = replace(proposal, spec=original.spec)
    check = _propose_rear_flat_cover_fixed_holes_check_from_source(
        proposal, physical, ('box_body', 'rear'),
    )
    candidate = _source_snapshot(
        original.spec, proposal, physical=check.geometry, rear_fixed_holes=check,
    )
    return proposal, candidate


def _restore_project(snapshot, *, include_rear_fixed_holes=True, return_fixed_holes=False,
                     allow_rear_seal_check=False):
    _strict_record(snapshot, ('model', KEY))
    if snapshot['model'] != FAMILY:
        raise ValueError('WIRE_PULL_PROJECT_FAMILY_INVALID')
    raw = snapshot[KEY]
    if isinstance(raw, dict) and raw.get('version') == 40:
        from .wire_pull_shared_opening_strip_profile_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 32:
        from .wire_pull_flat_primary_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 30:
        from .wire_pull_l_primary_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 29:
        from .wire_pull_opposed_right_seal_manufacturing_project import saved_export_rows
        proposal, renders, physical, _ = saved_export_rows(snapshot)
        result = (proposal, renders, physical)
        return (*result, None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 28:
        from .wire_pull_opposed_right_seal_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 26:
        from .wire_pull_mixed_strip_manufacturing_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 25:
        from .wire_pull_mixed_strip_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw,dict) and raw.get('version')==7:
        return _restore_rear_left_project(snapshot, return_fixed_holes=return_fixed_holes)
    if isinstance(raw, dict) and raw.get('version') == 35:
        from .wire_pull_folded_cover_manufacturing_project import saved_export_rows
        proposal, renders, physical, _ = saved_export_rows(snapshot)
        result = (proposal, renders, physical)
        return (*result, None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 34:
        from .wire_pull_folded_cover_pair_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 8:
        raise ValueError('WIRE_PULL_FOLDED_COVER_CHECK_ONLY')
    if isinstance(raw, dict) and raw.get('version') == 10:
        raise ValueError('WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY')
    if isinstance(raw, dict) and raw.get('version') == 36:
        raise ValueError('WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY')
    if isinstance(raw, dict) and raw.get('version') == 39:
        from .wire_pull_right_full_pairs_formal import saved_export_rows
        proposal, renders, physical, _ = saved_export_rows(snapshot)
        result = (proposal, renders, physical)
        return (*result, None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 38:
        from .wire_pull_right_shared_corners_project import CHECK_ONLY
        raise ValueError(CHECK_ONLY)
    if isinstance(raw, dict) and raw.get('version') == 37:
        from .wire_pull_right_shared_strip_project import CHECK_ONLY
        raise ValueError(CHECK_ONLY)
    if isinstance(raw, dict) and raw.get('version') in (22, 27):
        # Saved composed export uses its dedicated validated owner until the
        # workspace learns to display this source; never project the bare box.
        raise ValueError('WIRE_PULL_THREE_INDEPENDENT_COVER_MANUFACTURING_WORKSPACE_UNSUPPORTED')
    if isinstance(raw, dict) and raw.get('version') == 21:
        from .wire_pull_three_cover_fixed_pair_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 19:
        from .wire_pull_three_cover_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 14:
        from .wire_pull_independent_cover_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 11:
        raise ValueError('WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY')
    if isinstance(raw, dict) and raw.get('version') == 15:
        from .wire_pull_rear_seal_project import validate
        if not allow_rear_seal_check:
            raise ValueError('WIRE_PULL_REAR_SEAL_PROJECT_EDIT_REQUIRED')
        _, (proposal, original_renders, original_physical, fixed), check, enabled = validate(snapshot)
        physical=check.geometry if enabled else original_physical
        renders=tuple((part.part_key, part.render_data) for part in check.geometry.parts) if enabled else original_renders
        result=(proposal, renders, physical)
        return (*result, fixed) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 24:
        from .wire_pull_dual_endcap_fastener_manufacturing_project import saved_export_rows
        proposal, renders, physical, _ = saved_export_rows(snapshot)
        result = (proposal, renders, physical)
        return (*result, None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 23:
        from .wire_pull_dual_endcap_fastener_project import BLOCKER
        raise ValueError(BLOCKER)
    if isinstance(raw, dict) and raw.get('version') == 20:
        from .wire_pull_head_tail_flat_cover_project import _dual_validate
        _, proposal, check = _dual_validate(snapshot)
        physical = check.geometry
        renders = tuple((part.part_key, part.render_data) for part in physical.parts)
        result = (proposal, renders, physical)
        return (*result, None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 16:
        from .wire_pull_head_tail_flat_cover_project import validate
        _, proposal, check = validate(snapshot)
        physical = check.geometry
        renders = tuple((part.part_key, part.render_data) for part in physical.parts)
        result = (proposal, renders, physical)
        return (*result, None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 17:
        from .wire_pull_head_tail_fastener_project import validate
        _, proposal, cover_check, _band_check = validate(snapshot)
        physical = cover_check.geometry
        renders = tuple((part.part_key, part.render_data) for part in physical.parts)
        result = (proposal, renders, physical)
        return (*result, None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 18:
        from .wire_pull_head_tail_fastener_manufacturing_project import validate
        _, proposal, _cover_check, cut = validate(snapshot)
        physical = cut.geometry
        renders = tuple((part.part_key, part.render_data) for part in physical.parts)
        result = (proposal, renders, physical)
        return (*result, None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') in (12,13):
        from .wire_pull_left_seal_project import validate
        _,proposal,physical,_=validate(snapshot)
        renders=tuple((part.part_key,part.render_data) for part in physical.parts)
        result=(proposal,renders,physical)
        return (*result,None) if return_fixed_holes else result
    if isinstance(raw, dict) and raw.get('version') == 9:
        from .wire_pull_left_pair_project import validate
        _,proposal,_,physical=validate(snapshot)
        renders=tuple((part.part_key,part.render_data) for part in physical.parts)
        result=(proposal,renders,physical)
        return (*result,None) if return_fixed_holes else result
    if not isinstance(raw, dict) or type(raw.get('version')) is not int or raw['version'] not in (1, 2, 3, 4, 5, 6):
        raise ValueError('WIRE_PULL_PROJECT_VERSION_UNSUPPORTED')
    installed = raw['version'] in (2, 3, 4, 5, 6)
    has_fixed_holes = raw['version'] == 3
    has_left_cover = raw['version'] in (4,6)
    has_right_cover = raw['version'] in (5,6)
    expected_keys = (
        (*_RECORD_FIELDS, _LEFT_COVER_KEY, _RIGHT_COVER_KEY) if has_left_cover and has_right_cover else
        (*_RECORD_FIELDS, _RIGHT_COVER_KEY) if has_right_cover else
        (*_RECORD_FIELDS, _LEFT_COVER_KEY) if has_left_cover else
        (*_RECORD_FIELDS, _COVER_KEY, _FIXED_HOLES_KEY) if has_fixed_holes else
        (*_RECORD_FIELDS, _COVER_KEY) if installed else _RECORD_FIELDS
    )
    _strict_record(raw, expected_keys)
    cover = None
    left_cover = None
    right_cover = None
    if installed and not has_left_cover and not has_right_cover:
        row = _strict_record(raw[_COVER_KEY], ('part_key', 'host_part', 'host_face',
                                                'opening_source', 'form', 'thickness_mm'))
        cover = _cover_record(row['thickness_mm'])
        if row != cover:
            raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_OWNER_INVALID')
    if has_left_cover:
        row=_strict_record(raw[_LEFT_COVER_KEY],('part_key','host_part','host_face','form','thickness_mm'))
        left_cover=_left_cover_record(row['thickness_mm'])
        if row!=left_cover:
            raise ValueError('WIRE_PULL_LEFT_COVER_PROJECT_OWNER_INVALID')
    if has_right_cover:
        row=_strict_record(raw[_RIGHT_COVER_KEY],('part_key','host_part','host_face','form','thickness_mm'))
        right_cover=_right_cover_record(row['thickness_mm'])
        if row != right_cover:
            raise ValueError('WIRE_PULL_RIGHT_COVER_PROJECT_OWNER_INVALID')
    source = raw['spec']
    # Keep v1/v2 records exact. V3 adds only stable rear pair IDs; geometry
    # and all hole locations are re-resolved from the saved source.
    new_fields = {f.name for f in fields(WirePullBoxSpec) if f.name.startswith(('head_', 'tail_')) and f.name.endswith('_material_mm')}
    all_fields = {f.name for f in fields(WirePullBoxSpec)} - {_COVER_FIELD} - {_LEFT_COVER_FIELD} - {_RIGHT_COVER_FIELD}
    if (not installed and isinstance(source, dict) and set(source) == all_fields-new_fields
            and source.get('head_form') == source.get('tail_form') == 'flat'):
        spec = WirePullBoxSpec(**source)
    else:
        spec = WirePullBoxSpec(**_strict_record(source, all_fields))
    option_keys = {f.name for f in fields(HoleOptions)}
    raw_options = raw['options']
    if isinstance(raw_options, dict) and 'fixed_layout' in raw_options:
        allowed_options = option_keys - {'anchor_faces'}
        if set(raw_options) == option_keys:
            allowed_options = option_keys
        options = dict(_strict_record(raw_options, allowed_options))
        if options['fixed_layout'] != FIXED_LAYOUT_SPAN_TIERS:
            raise ValueError('WIRE_PULL_FIXED_LAYOUT_INVALID')
    else:
        allowed_options = option_keys - {'fixed_layout', 'anchor_faces'}
        if isinstance(raw_options, dict) and 'anchor_faces' in raw_options:
            allowed_options = option_keys - {'fixed_layout'}
        options = dict(_strict_record(raw_options, allowed_options))
    options['defaults'] = _typed(HoleDefaults, options['defaults'])
    if 'anchor_faces' in options:
        if not isinstance(options['anchor_faces'], (tuple, list)):
            raise ValueError('WIRE_PULL_PROJECT_SOURCE_INVALID')
        try:
            options['anchor_faces'] = tuple(tuple(identity) for identity in options['anchor_faces'])
        except TypeError as exc:
            raise ValueError('WIRE_PULL_PROJECT_SOURCE_INVALID') from exc
    additions = [_hole_addition_from_record(record) for record in raw['additions']]
    proposal = propose(spec, HoleOptions(**options), manual=raw['manual'],
                       overrides=raw['overrides'], additions=additions,
                       removed=raw['removed'], sizes=tuple(_typed(HoleSizeOverride, r) for r in raw['sizes']))
    physical = None
    fixed_holes = None
    if installed:
        if has_left_cover and has_right_cover:
            physical=_resolve_both_side_covers(proposal,left_cover['thickness_mm'],right_cover['thickness_mm'])
            spec=replace(spec,left_flat_cover_thickness_mm=left_cover['thickness_mm'],
                         right_flat_cover_thickness_mm=right_cover['thickness_mm'])
        elif has_right_cover:
            physical=_resolve_right_flat_cover_physical(proposal,right_cover['thickness_mm'])
            spec=replace(spec,right_flat_cover_thickness_mm=right_cover['thickness_mm'])
        elif has_left_cover:
            physical=_resolve_left_flat_cover_physical(proposal,left_cover['thickness_mm'])
            spec=replace(spec,left_flat_cover_thickness_mm=left_cover['thickness_mm'])
        else:
            physical = _resolve_rear_flat_cover_physical(proposal, cover['thickness_mm'])
            spec = replace(spec, rear_flat_cover_thickness_mm=cover['thickness_mm'])
        proposal = replace(proposal, spec=spec)
    base_physical = physical
    if has_fixed_holes:
        fixed_raw = _strict_record(raw[_FIXED_HOLES_KEY], ('joint_id', 'group_ids'))
        if fixed_raw['joint_id'] != _FIXED_HOLES_JOINT:
            raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_SOURCE_INVALID')
        groups = fixed_raw['group_ids']
        if (not isinstance(groups, list) or not groups
                or any(type(group) is not str or not group for group in groups)
                or len(set(groups)) != len(groups)):
            raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_GROUPS_INVALID')
        from .wire_pull_holes import _propose_rear_flat_cover_fixed_holes_check_from_source
        fixed_holes = _propose_rear_flat_cover_fixed_holes_check_from_source(
            proposal, base_physical, ('box_body', 'rear'),
        )
        canonical_record = _rear_fixed_holes_record(fixed_holes)
        if fixed_raw != canonical_record:
            raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED')
        canonical = _source_snapshot(
            spec, proposal, physical=fixed_holes.geometry,
            rear_fixed_holes=fixed_holes,
        )
        if raw['identity'] != canonical[KEY]['identity']:
            raise ValueError('WIRE_PULL_PROJECT_PHYSICAL_IDENTITY_CHANGED')
        if include_rear_fixed_holes:
            physical = fixed_holes.geometry
    elif not installed:
        renders = confirm(spec, proposal, manual=proposal.manual)
    if not has_fixed_holes:
        canonical = _source_snapshot(spec, proposal, physical=physical)
        if raw['identity'] != canonical[KEY]['identity']:
            raise ValueError('WIRE_PULL_PROJECT_PHYSICAL_IDENTITY_CHANGED')
    if installed:
        renders = tuple((part.part_key, part.render_data) for part in physical.parts)
    result = (proposal, renders, physical)
    return (*result, fixed_holes) if return_fixed_holes else result


def restore_wire_pull_project_snapshot(snapshot):
    proposal, renders, _ = _restore_project(snapshot, allow_rear_seal_check=True)
    return proposal, renders


def read_wire_pull_ordinary_edit_proposal(snapshot):
    """Qualify the actual ordinary saved source for the generic edit writer.

    A composed source may expose an underlying proposal for read-only views.
    It cannot be used as authority to rebuild a new plain four-part project.
    Its own source transaction must preserve all authored receipts.
    """
    from ..project_feature_codec import _decode

    decoded = _decode(snapshot)
    row = decoded.get(KEY) if isinstance(decoded, Mapping) else None
    if (not isinstance(row, Mapping) or type(row.get("version")) is not int
            or row["version"] != 1):
        raise ValueError("WIRE_PULL_ORDINARY_EDIT_SOURCE_REQUIRED")
    proposal, _, physical = _restore_project(decoded)
    if physical is not None:
        raise ValueError("WIRE_PULL_ORDINARY_EDIT_SOURCE_REQUIRED")
    return proposal


def project_wire_pull_opening_controls(snapshot):
    """Read the confirmed opening UV in its original project source frame."""
    from ..project_feature_codec import _decode
    from .wire_pull_holes import (rear_opening_bounds, right_opening_bounds,
                                  left_opening_bounds, head_opening_bounds, tail_opening_bounds)
    proposal, _, _ = _restore_project(_decode(snapshot), allow_rear_seal_check=True)
    bare = _bare_proposal(proposal)
    return proposal, tuple(read(bare) for read in (rear_opening_bounds, right_opening_bounds,
                                                   left_opening_bounds, head_opening_bounds, tail_opening_bounds))


def project_plain_overlay_view_dimensions(geometry):
    """Measure a resolved ordinary external-cover assembly, not source W/H/D.

    Only the original four physical parts plus planar outside covers belong
    to this display contract. More complex CHECK/composed scopes retain their
    own existing Engine projections. Never rebuild or reposition a solid.
    """
    from ..contracts import ResolvedManufacturingGeometry
    from ..assembly_geometry_primitives import triangle_bounds

    if not isinstance(geometry, ResolvedManufacturingGeometry):
        raise ValueError("WIRE_PULL_PLAIN_OVERLAY_VIEW_SOURCE_REQUIRED")
    base = {"box_body", "lid", "head", "tail"}
    overlays = {"rear_flat_cover", "left_flat_cover", "right_flat_cover"}
    parts = tuple(geometry.parts)
    keys = {part.part_key for part in parts}
    if not keys & overlays or keys - (base | overlays):
        return None
    if len(keys) != len(parts) or not base <= keys or any(not part.formed_world_triangles for part in parts):
        raise ValueError("WIRE_PULL_PLAIN_OVERLAY_VIEW_SOURCE_REQUIRED")
    bounds = triangle_bounds(tuple(t for part in parts for t in part.formed_world_triangles))
    if not bounds or len(bounds) != 3:
        raise ValueError("WIRE_PULL_PLAIN_OVERLAY_VIEW_SOURCE_REQUIRED")
    values = tuple(high-low for low, high in bounds)
    if any(not isfinite(v) or v <= 0 for v in values):
        raise ValueError("WIRE_PULL_PLAIN_OVERLAY_VIEW_SOURCE_REQUIRED")
    return values


def project_wire_pull_left_split_openings(snapshot):
    """Read explicit left split-opening IDs and UV bounds from a saved source."""
    from ..project_feature_codec import _decode
    from .wire_pull_holes import left_split_openings
    proposal, _, _ = _restore_project(_decode(snapshot))
    return left_split_openings(_bare_proposal(proposal))


def _edit_wall_anchor_source(snapshot, *, expected_snapshot, operation, identity,
                             group_id, coordinate, coordinate_space, allowed_faces, face_error):
    """Single immutable source transaction using the existing physical proposal.

    Rear XY preserves the legacy world-coordinate source, including factory
    groups; UV edits are restricted to explicit selected-face additions.
    """
    from ..project_feature_codec import _decode
    from .wire_pull_holes import _side_source
    if expected_snapshot is None or _decode(snapshot) != _decode(expected_snapshot):
        raise ValueError('WIRE_PULL_PROJECT_SOURCE_CHANGED')
    decoded = _decode(snapshot)
    row = decoded.get(KEY)
    if not isinstance(row, dict) or type(row.get('version')) is not int or row['version'] != 1:
        raise ValueError('WIRE_PULL_SIDE_ANCHOR_PROJECT_VERSION_UNSUPPORTED')
    if not isinstance(identity, tuple) or identity not in allowed_faces:
        raise ValueError(face_error)
    proposal, _, physical = _restore_project(decoded)
    if physical is not None or not proposal.options.anchor:
        raise ValueError('WIRE_PULL_SIDE_ANCHOR_SOURCE_UNSUPPORTED')
    is_uv = coordinate_space == 'UV'
    if not isinstance(group_id, str) or not group_id:
        raise ValueError('WIRE_PULL_HOLE_ADDITION_INVALID')
    auto_face_names = {('box_body', 'rear'): 'rear', ('box_body', 'left'): 'left',
                       ('box_body', 'right'): 'right', ('head', 'outer'): 'head',
                       ('tail', 'outer'): 'tail', ('lid', 'outer'): 'lid'}
    auto_name = auto_face_names.get(identity)
    is_auto_group = (auto_name is not None and group_id.startswith(f'anchor:auto:{auto_name}:'))
    if operation == 'add' and (not group_id.startswith('added:') or not group_id[6:]):
        raise ValueError('WIRE_PULL_HOLE_ADDITION_INVALID')
    if is_uv and not group_id.startswith('added:') and not group_id.startswith('anchor:auto:'):
        raise ValueError('WIRE_PULL_HOLE_ADDITION_INVALID')
    if operation in ('add','move') and (not isinstance(coordinate, tuple) or len(coordinate) != 2
            or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not isfinite(v) for v in coordinate)):
        raise ValueError('WIRE_PULL_HOLE_ADDITION_POSITION_INVALID')
    additions = proposal.additions
    moves = dict(proposal.overrides)
    removed = proposal.removed
    if is_uv:
        active = {a.group_id for a in additions if _side_source(a)
                  and a.group_id not in removed and addition_owner(a) == identity}
        if is_auto_group:
            active.update(m.group_id for m in proposal.members
                          if m.kind == 'anchor' and (m.part_key, m.face_id) == identity
                          and m.group_id == group_id)
    else:
        active = {m.group_id for m in proposal.members
                  if m.kind == 'anchor' and (m.part_key, m.face_id) == identity}
    if operation == 'add':
        if group_id in {a.group_id for a in additions}:
            raise ValueError('WIRE_PULL_HOLE_ADDITION_DUPLICATE')
        owner, face_id = identity
        additions += (HoleAddition(group_id, 'anchor', face_id,
                                   None if is_uv else coordinate,
                                   coordinate if is_uv else None,
                                   part_key=None if owner == 'box_body' else owner),)
    elif operation in ('move','remove'):
        if group_id not in active:
            raise ValueError('WIRE_PULL_SIDE_ANCHOR_SOURCE_CHANGED')
        if operation == 'move':
            moves[group_id] = coordinate
        else:
            if coordinate is not None:
                raise ValueError('WIRE_PULL_SIDE_ANCHOR_SOURCE_INVALID')
            removed += (group_id,)
    else:
        raise ValueError('WIRE_PULL_SIDE_ANCHOR_OPERATION_INVALID')
    updated = propose(proposal.spec, proposal.options, manual=proposal.manual,
                      additions=additions, overrides=tuple(moves.items()), removed=removed, sizes=proposal.sizes)
    result = build_wire_pull_project_snapshot(proposal.spec, updated)
    _restore_project(result)
    return result


def edit_side_wall_anchor_source(snapshot, *, expected_snapshot, operation, identity, group_id, face_uv=None):
    return _edit_wall_anchor_source(snapshot, expected_snapshot=expected_snapshot, operation=operation,
        identity=identity, group_id=group_id, coordinate=face_uv, coordinate_space='UV',
        allowed_faces=(('box_body','left'), ('box_body','right')),
        face_error='WIRE_PULL_SIDE_ANCHOR_FACE_REQUIRED')


def edit_anchor_face_source(snapshot, *, expected_snapshot, operation, identity, group_id, face_uv=None):
    return _edit_wall_anchor_source(snapshot, expected_snapshot=expected_snapshot, operation=operation,
        identity=identity, group_id=group_id, coordinate=face_uv, coordinate_space='UV',
        allowed_faces=tuple(UV_ANCHOR_NORMALS), face_error='WIRE_PULL_ANCHOR_FACE_REQUIRED')


def edit_rear_wall_anchor_source(snapshot, *, expected_snapshot, operation, identity, group_id, world_xy=None):
    """Preserve original rear world XY records and actual factory/manual groups."""
    return _edit_wall_anchor_source(snapshot, expected_snapshot=expected_snapshot, operation=operation,
        identity=identity, group_id=group_id, coordinate=world_xy, coordinate_space='XY',
        allowed_faces=(('box_body','rear'),), face_error='WIRE_PULL_REAR_ANCHOR_FACE_REQUIRED')


def edit_wire_pull_left_split_openings_source(
        snapshot, *, identity, openings, expected_snapshot):
    """Return a validated left-face split-opening Project transaction.

    The expected source snapshot is mandatory: a stale Project view cannot
    replace newer committed input. This first slice edits only source version
    1; installed cover and pair-check Project owners remain unchanged.
    """
    from ..project_feature_codec import _decode
    from .wire_pull_holes import set_left_split_openings
    if identity != ("box_body", "left"):
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_FACE_REQUIRED")
    if expected_snapshot is None:
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_EXPECTED_SOURCE_REQUIRED")
    decoded = _decode(snapshot)
    expected = _decode(expected_snapshot)
    if decoded != expected:
        raise ValueError("WIRE_PULL_PROJECT_SOURCE_CHANGED")
    record = decoded.get(KEY)
    if not isinstance(record, dict) or record.get("version") != 1:
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_PROJECT_VERSION_UNSUPPORTED")
    proposal, _, physical = _restore_project(decoded)
    if physical is not None:
        raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_PROJECT_VERSION_UNSUPPORTED")
    updated = set_left_split_openings(_bare_proposal(proposal), openings)
    result = _source_snapshot(updated.spec, updated)
    _restore_project(result)
    return result


def edit_rear_fixed_left_opening_source(snapshot, *, identity, bounds):
    """Edit only the left source of an already confirmed rear-pair project."""
    from ..project_feature_codec import _decode
    from .wire_pull_holes import set_left_opening, _propose_rear_flat_cover_fixed_holes_check_from_source
    if identity != ('box_body', 'left'):
        raise ValueError('WIRE_PULL_LEFT_OPENING_FACE_REQUIRED')
    decoded = _decode(snapshot)
    if decoded.get(KEY,{}).get('version')==7:
        _restore_project(decoded)
        raise ValueError('WIRE_PULL_REAR_LEFT_PROJECT_EDIT_REQUIRED')
    proposal, _, _, old_check = _restore_project(
        decoded, include_rear_fixed_holes=False, return_fixed_holes=True)
    if old_check is None:
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_PROJECT_EDIT_REQUIRED')
    bare = set_left_opening(_bare_proposal(proposal), bounds)
    physical = _resolve_rear_flat_cover_physical(bare, proposal.spec.rear_flat_cover_thickness_mm)
    updated = replace(bare, spec=proposal.spec)
    check = _propose_rear_flat_cover_fixed_holes_check_from_source(
        updated, physical, ('box_body', 'rear'))
    if check.members != old_check.members or _rear_fixed_holes_record(check) != _rear_fixed_holes_record(old_check):
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED')
    result = _source_snapshot(updated.spec, updated, physical=check.geometry, rear_fixed_holes=check)
    _restore_project(result)
    return result


def edit_rear_flat_cover_source(snapshot, *, enabled, cover_thickness_mm=None):
    """Return a validated detached source candidate for existing Project Confirm/Cancel.

    The user must already own one confirmed rear opening. Only withdrawing an
    installed cover removes its REAR_OPENING source; a bare opening is not a
    cover. Do not persist a CHECK object, mesh, Joint result or manufacturing
    receipt. Other faces and unsupported legacy editing stay outside this slice.
    """
    from ..project_feature_codec import _decode
    from .wire_pull_holes import set_rear_opening
    if type(enabled) is not bool or (not enabled and cover_thickness_mm is not None):
        raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_EDIT_INVALID')
    decoded = _decode(snapshot)
    project_record = decoded.get(KEY)
    if isinstance(project_record, dict) and project_record.get('version') == 7:
        _restore_project(decoded)
        raise ValueError('WIRE_PULL_REAR_LEFT_PROJECT_EDIT_REQUIRED')
    if isinstance(project_record, dict) and project_record.get('version') == 3 and enabled:
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_PROJECT_EDIT_REQUIRED')
    # Restore the complete v3 record, including pair owner and identity, before
    # withdrawing the cover. Never strip its record to bypass validation.
    current, _, _ = _restore_project(decoded)
    if current.spec.right_flat_cover_thickness_mm is not None or current.spec.left_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
    prior_thickness = current.spec.rear_flat_cover_thickness_mm
    bare = _bare_proposal(current)
    if not enabled:
        if prior_thickness is None:
            raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')
        restored = set_rear_opening(bare, None)
        return build_wire_pull_project_snapshot(restored.spec, restored)
    thickness = _cover_record(cover_thickness_mm if cover_thickness_mm is not None else
                              prior_thickness if prior_thickness is not None else bare.spec.thickness)['thickness_mm']
    physical = _resolve_rear_flat_cover_physical(bare, thickness)
    spec = replace(bare.spec, rear_flat_cover_thickness_mm=thickness)
    return _source_snapshot(spec, replace(bare, spec=spec), physical=physical)


def _edit_side_cover_source(snapshot, *, side, enabled, cover_thickness_mm=None):
    from ..project_feature_codec import _decode
    if side not in ('left','right') or type(enabled) is not bool or (not enabled and cover_thickness_mm is not None):
        raise ValueError('WIRE_PULL_'+side.upper()+'_COVER_PROJECT_EDIT_INVALID')
    decoded=_decode(snapshot)
    raw=decoded.get(KEY,{})
    if isinstance(raw,dict) and raw.get('version')==13:
        raise ValueError('WIRE_PULL_RIGHT_SEAL_PROJECT_EDIT_REQUIRED')
    if isinstance(raw,dict) and raw.get('version')==9:
        if side!='left' or enabled:
            raise ValueError('WIRE_PULL_LEFT_PAIR_PROJECT_EDIT_REQUIRED')
        from .wire_pull_left_pair_project import withdraw
        return _edit_side_cover_source(withdraw(decoded),side='left',enabled=False)
    if side=='left' and isinstance(raw,dict) and raw.get('version') in (3,7):
        return _edit_rear_left_source(decoded,enabled=enabled,cover_thickness_mm=cover_thickness_mm)
    current,_,_=_restore_project(decoded)
    if current.spec.rear_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
    field=side+'_flat_cover_thickness_mm'
    prior=getattr(current.spec,field)
    bare=_bare_proposal(current)
    if not enabled:
        if prior is None:
            raise ValueError('WIRE_PULL_'+side.upper()+'_COVER_PROJECT_SOURCE_REQUIRED')
        value=None
    else:
        record=_left_cover_record if side=='left' else _right_cover_record
        value=record(cover_thickness_mm if cover_thickness_mm is not None else
                     prior if prior is not None else bare.spec.thickness)['thickness_mm']
    spec=replace(current.spec,**{field:value})
    return _source_snapshot(spec,replace(bare,spec=spec))


def edit_left_flat_cover_source(snapshot, *, enabled, cover_thickness_mm=None):
    return _edit_side_cover_source(snapshot,side='left',enabled=enabled,cover_thickness_mm=cover_thickness_mm)


def edit_right_flat_cover_source(snapshot, *, enabled, cover_thickness_mm=None):
    return _edit_side_cover_source(snapshot,side='right',enabled=enabled,cover_thickness_mm=cover_thickness_mm)


def _edit_verified_parent_fold_source(base, part_key, axis, operator_rows, *, opening_bounds, error_prefix):
    """Shared original-panel Fold transaction for an already-validated saved owner.

    The owning caller alone validates the persisted receipt, reconstructs its
    additions, checks physical witness and retains the original admission.
    """
    original, original_bounds = project_wire_pull_opening_controls(base)
    if opening_bounds is not None and (
            not isinstance(opening_bounds, (tuple, list))
            or tuple(opening_bounds) != original_bounds):
        raise ValueError(error_prefix + 'FOLD_OPENINGS_CHANGED')
    updated = edit_part_fold_source(base, part_key, axis, operator_rows,
                                   opening_bounds=original_bounds)
    if updated == base:
        return updated
    proposal, bounds = project_wire_pull_opening_controls(updated)
    if bounds != original_bounds:
        raise ValueError(error_prefix + 'FOLD_OPENINGS_CHANGED')
    if (proposal.spec.thickness != original.spec.thickness
            or any(getattr(proposal, field) != getattr(original, field)
                   for field in ('manual', 'options', 'overrides', 'additions', 'removed', 'sizes'))):
        raise ValueError(error_prefix + 'SOURCE_CHANGED')
    return updated


def _edit_rear_cover_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    """Replay the saved rear cover and, only for v3, the exact confirmed pair set."""
    from ..project_feature_codec import _decode

    source = _decode(snapshot)
    original, _, _, old_pairs = _restore_project(
        source, include_rear_fixed_holes=False, return_fixed_holes=True,
    )
    cover_t = original.spec.rear_flat_cover_thickness_mm
    if cover_t is None:
        raise ValueError("WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED")
    bare = _bare_proposal(original)
    base = build_wire_pull_project_snapshot(bare.spec, bare)
    updated = _edit_verified_parent_fold_source(
        base, part_key, axis, operator_rows, opening_bounds=opening_bounds,
        error_prefix="WIRE_PULL_REAR_COVER_",
    )
    if updated == base:
        return deepcopy(snapshot)
    # The original physical resolver rechecks rear contact, opening
    # reprojection, surrounding stock, all holes and the cover identity.
    candidate = edit_rear_flat_cover_source(updated, enabled=True, cover_thickness_mm=cover_t)
    if old_pairs is None:
        return candidate  # v2 CHECK has no previously confirmed pair set.
    # An already-confirmed v3 may survive only if every previously verified
    # physical pair is identical. Use the same replay as the existing v3
    # left-opening edit; do not call Confirm or promote a CHECK.
    proposal, _, physical = _restore_project(candidate)
    from .wire_pull_holes import _propose_rear_flat_cover_fixed_holes_check_from_source
    pairs = _propose_rear_flat_cover_fixed_holes_check_from_source(
        proposal, physical, ('box_body', 'rear'),
    )
    if (pairs.members != old_pairs.members
            or _rear_fixed_holes_record(pairs) != _rear_fixed_holes_record(old_pairs)
            or pairs.pitch_mm != old_pairs.pitch_mm
            or pairs.opening_bounds_xy != old_pairs.opening_bounds_xy
            or pairs.support_bounds_xy != old_pairs.support_bounds_xy
            or pairs.existing_member_ids != old_pairs.existing_member_ids):
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED')
    result = _source_snapshot(proposal.spec, proposal, physical=pairs.geometry, rear_fixed_holes=pairs)
    _restore_project(result)
    return result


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

    if snapshot.get(KEY,{}).get('version')==8:
        from .wire_pull_folded_cover_project import edit_width_source
        return edit_width_source(snapshot,part_key,axis,operator_rows,opening_bounds=opening_bounds)

    if snapshot.get(KEY,{}).get('version')==9:
        _restore_project(snapshot)
        raise ValueError('WIRE_PULL_LEFT_PAIR_PROJECT_EDIT_REQUIRED')

    version = snapshot.get(KEY, {}).get("version")
    if type(version) is int and version in (2, 3):
        return _edit_rear_cover_fold_source(snapshot, part_key, axis, operator_rows,
                                            opening_bounds=opening_bounds)
    if type(version) is int and version in (16, 20):
        from .wire_pull_head_tail_flat_cover_project import edit_fold_source
        return edit_fold_source(snapshot, part_key, axis, operator_rows,
                                opening_bounds=opening_bounds)
    if type(version) is int and version in (11, 40):
        if version == 11:
            from .wire_pull_shared_opening_strip_project import edit_fold_source
        else:
            from .wire_pull_shared_opening_strip_profile_project import edit_fold_source
        return edit_fold_source(snapshot, part_key, axis, operator_rows,
                                opening_bounds=opening_bounds)
    if type(version) is int and version in (25, 30, 32):
        if version == 25:
            from .wire_pull_mixed_strip_project import edit_fold_source
        elif version == 30:
            from .wire_pull_l_primary_project import edit_fold_source
        else:
            from .wire_pull_flat_primary_project import edit_fold_source
        return edit_fold_source(snapshot, part_key, axis, operator_rows,
                                opening_bounds=opening_bounds)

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
    if spec.rear_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')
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

    # The plain source writer below has no authority to rebuild a composed
    # cover/pair/CHECK receipt. A read-only restore can legitimately return
    # its underlying box proposal, but that is not an editable source: using
    # it here silently deletes authored physical parts and can remove the
    # original manufacturing blocker. Only ordinary records are within
    # this writer's source schema; ordinary planar side overlays still
    # require their existing topology checks (this is not an edit permit).
    # v8 is handled above by its dedicated editor; other existing rejection
    # paths and validated no-op returns are intentionally unchanged.
    if snapshot[KEY]["version"] not in (1, 4, 5, 6):
        raise ValueError("WIRE_PULL_PART_FOLD_COMPOSED_SOURCE_REQUIRED")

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
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 39:
        from .wire_pull_right_full_pairs_formal import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 38:
        from .wire_pull_right_shared_corners_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 37:
        from .wire_pull_right_shared_strip_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 35:
        from .wire_pull_folded_cover_manufacturing_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 34:
        from .wire_pull_folded_cover_pair_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 33:
        from .wire_pull_l_formal_project import validate_flat
        validate_flat(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 32:
        from .wire_pull_flat_primary_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 31:
        from .wire_pull_l_formal_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 30:
        from .wire_pull_l_primary_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 27:
        from .wire_pull_three_cover_manufacturing_project import validate_withdrawal
        validate_withdrawal(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 29:
        from .wire_pull_opposed_right_seal_manufacturing_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 28:
        from .wire_pull_opposed_right_seal_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 26:
        from .wire_pull_mixed_strip_manufacturing_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 25:
        from .wire_pull_mixed_strip_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 24:
        from .wire_pull_dual_endcap_fastener_manufacturing_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 23:
        from .wire_pull_dual_endcap_fastener_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 22:
        from .wire_pull_three_cover_manufacturing_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 21:
        from .wire_pull_three_cover_fixed_pair_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 20:
        from .wire_pull_head_tail_flat_cover_project import _dual_validate
        _dual_validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 19:
        from .wire_pull_three_cover_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 18:
        from .wire_pull_head_tail_fastener_manufacturing_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 17:
        from .wire_pull_head_tail_fastener_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 16:
        from .wire_pull_head_tail_flat_cover_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 14:
        from .wire_pull_independent_cover_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 15:
        from .wire_pull_rear_seal_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') in (12,13):
        from .wire_pull_left_seal_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 11:
        from .wire_pull_shared_opening_strip_project import project_view
        project_view(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 40:
        from .wire_pull_shared_opening_strip_profile_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 10:
        from .wire_pull_head_corner_project import project_view
        project_view(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY), dict) and snapshot[KEY].get('version') == 36:
        from .wire_pull_tail_corner_project import project_view
        project_view(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY),dict) and snapshot[KEY].get('version') == 9:
        from .wire_pull_left_pair_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    if isinstance(snapshot.get(KEY),dict) and snapshot[KEY].get('version') == 8:
        from .wire_pull_folded_cover_project import validate
        validate(snapshot)
        return deepcopy(snapshot)
    restored = _restore_project(
        snapshot, include_rear_fixed_holes=False, return_fixed_holes=True,
    )
    return _normalized_snapshot_from_restored_project(snapshot, restored)


def _normalized_snapshot_from_restored_project(snapshot, restored):
    # Callers reuse only the result of restoring this exact input snapshot.
    proposal, _, physical, fixed_holes = restored
    return deepcopy(_source_snapshot(
        proposal.spec, proposal,
        physical=physical if fixed_holes is None or snapshot[KEY]['version']==7 else fixed_holes.geometry,
        rear_fixed_holes=fixed_holes,
    ))


def confirm_rear_flat_cover_fixed_holes(snapshot, *, identity, selected_group_ids):
    """Confirm the exact current rear pair set as source-only project input."""
    from ..project_feature_codec import _decode
    from .wire_pull_holes import _propose_rear_flat_cover_fixed_holes_check_from_source

    if identity != ("box_body", "rear"):
        raise ValueError("WIRE_PULL_REAR_FIXED_FACE_REQUIRED")
    decoded=_decode(snapshot)
    if decoded.get(KEY,{}).get('version')==7:
        _restore_project(decoded)
        raise ValueError('WIRE_PULL_REAR_LEFT_PROJECT_EDIT_REQUIRED')
    proposal, _, physical, saved_check = _restore_project(
        decoded, include_rear_fixed_holes=False, return_fixed_holes=True,
    )
    check = saved_check or _propose_rear_flat_cover_fixed_holes_check_from_source(
        proposal, physical, identity,
    )
    expected = tuple(dict.fromkeys(member.group_id for member in check.members))
    if isinstance(selected_group_ids, (str, bytes)):
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_GROUPS_INVALID')
    try:
        selected = tuple(selected_group_ids)
    except TypeError as exc:
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_GROUPS_INVALID') from exc
    if (not selected or any(type(group) is not str or not group for group in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_GROUPS_INVALID')
    if set(selected) != set(expected):
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_GROUP_SELECTION_CHANGED')
    return _source_snapshot(
        proposal.spec, proposal, physical=check.geometry, rear_fixed_holes=check,
    )


def _resolved_geometry(physical):
    """Materialize the same canonical parts for the saved and CHECK paths."""
    from ..contracts import ResolvedManufacturingGeometry
    if isinstance(physical, ResolvedManufacturingGeometry):
        return physical
    from ..assembly_scene_part import AssemblyScenePart
    from ..resolved_manufacturing_parts import materialize_resolved_manufacturing_parts
    from ..final_scene_box_body_bend_lines import contract_fold_profile_rows
    parts = materialize_resolved_manufacturing_parts(tuple(
        AssemblyScenePart(
            part_key=p.part_key, render_data=p.render_data,
            x_profile=tuple(contract_fold_profile_rows(p.x_profile)),
            y_profile=tuple(contract_fold_profile_rows(p.y_profile)),
            formed_world_triangles=p.world_triangles,
            mounting_faces=p.mounting_faces,
        ) for p in physical.parts
    ))
    return ResolvedManufacturingGeometry(parts=parts, joints=physical.joints)


def preview_head_rear_corner_check(snapshot, *, amount_t):
    """Replay exact saved v1 features on a detached, non-exportable head CHECK."""
    from ..manufacturing_contracts import (
        ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt,
    )
    from .wire_pull_holes import confirm_topology

    if not isinstance(snapshot, dict) or not isinstance(snapshot.get(KEY), dict) or snapshot[KEY].get("version") != 1:
        raise ValueError("WIRE_PULL_HEAD_REAR_CORNER_CHECK_SOURCE_REQUIRED")
    if amount_t is None:
        raise ValueError("WIRE_PULL_HEAD_REAR_CORNER_AMOUNT_REQUIRED")
    proposal, _, _ = _restore_project(snapshot)
    physical = confirm_topology(proposal.spec, proposal, manual=proposal.manual,
                                _head_rear_amount_check=amount_t)
    return proposal, ManufacturingResolveResult(
        _resolved_geometry(physical),
        ManufacturingDiagnosticsResult(warnings=("WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY",)),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
    )


def preview_tail_rear_corner_check(snapshot, *, amount_t):
    """Replay exact saved v1 features on the detached tail rear pair CHECK."""
    from ..manufacturing_contracts import (
        ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt,
    )
    from .wire_pull_holes import confirm_topology

    if not isinstance(snapshot, dict) or not isinstance(snapshot.get(KEY), dict) or snapshot[KEY].get("version") != 1:
        raise ValueError("WIRE_PULL_TAIL_REAR_CORNER_CHECK_SOURCE_REQUIRED")
    if amount_t is None:
        raise ValueError("WIRE_PULL_TAIL_REAR_CORNER_AMOUNT_REQUIRED")
    proposal, _, _ = _restore_project(snapshot)
    if proposal.spec.tail_form != "folded":
        raise ValueError("WIRE_PULL_TAIL_REAR_CORNER_CHECK_PART_REQUIRED")
    physical = confirm_topology(proposal.spec, proposal, manual=proposal.manual,
                                _tail_rear_amount_check=amount_t)
    return proposal, ManufacturingResolveResult(
        _resolved_geometry(physical),
        ManufacturingDiagnosticsResult(warnings=("WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY",)),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
    )


def resolve_committed_manufacturing(request, snapshot):
    """Normalize the confirmed P1 source into the existing common result.

    No legacy PartSpec fallback, dimension defaults, placement or relief replay.
    The saved-source export admission remains the existing P1 authority.
    """
    from ..project_feature_codec import _decode
    from ..manufacturing_contracts import (
        ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt,
    )
    from .wire_pull_holes import (
        confirm_topology, REAR_OPENING, RIGHT_OPENING, LEFT_OPENING,
        LEFT_SPLIT_OPENING, HEAD_OPENING, TAIL_OPENING,
    )
    from .wire_pull_topology import PART_KEYS

    if (request.cabinet_model and canonical_family_name(request.cabinet_model) != FAMILY
            or request.parts or request.settings or request.box_dimensions
            or request.corner_state or request.endcap_fw or request.endcap_bottom_wrap
            or request.assembly_graph or request.operator_finished_dimensions is not None
            or request.assembly_intent or request.allow_3d_fallback or request.relief_clearance
            or (request.canonical_part_keys and request.canonical_part_keys != PART_KEYS)):
        raise ValueError("WIRE_PULL_COMMON_REQUEST_SOURCE_CONFLICT")
    source = _decode(snapshot)
    if type(source[KEY]['version']) is int and source[KEY]['version'] == 40:
        from .wire_pull_shared_opening_strip_profile_project import workspace_view
        return workspace_view(source)[1]
    if type(source[KEY]['version']) is int and source[KEY]['version'] == 11:
        # A same-version strip CHECK can have the same workspace warning.
        # Qualify its exact source before exposing the existing workspace.
        from .wire_pull_shared_opening_strip_project import _saved_export_rows, workspace_view
        _saved_export_rows(source)
        return workspace_view(source)[1]
    if type(source[KEY]['version']) is int and source[KEY]['version'] == 14:
        # Keep CHECK-only sources blocked and keep the actual selection source.
        from .wire_pull_saved_export import _saved_independent_cover_rows
        from .wire_pull_independent_cover_project import workspace_view
        _saved_independent_cover_rows(source)
        return workspace_view(source)[1]
    if type(source[KEY]['version']) is int and source[KEY]['version'] in (22, 27):
        # The formal three-cover workspace already owns source replay,
        # selection receipts and the saved-export validation warning.
        from .wire_pull_three_cover_project import workspace_view
        return workspace_view(source)[1]
    if type(source[KEY]['version']) is int and source[KEY]['version'] in (26, 31):
        # The saved-row owner also enforces pitch/material qualification.
        # A v26 workspace preview alone does not grant that qualification.
        if source[KEY]['version'] == 26:
            from .wire_pull_mixed_strip_manufacturing_project import saved_export_rows
        else:
            from .wire_pull_l_formal_project import saved_export_rows
        _, _, physical, _ = saved_export_rows(source)
        return ManufacturingResolveResult(
            _resolved_geometry(physical), ManufacturingDiagnosticsResult(),
            ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
        )
    # The saved v33 flat-primary source already has a canonical workspace
    # owner; common resolution must not independently restore it as P1.
    # This delegates validation and visibility only, not DXF admission.
    if type(source[KEY]['version']) is int and source[KEY]['version'] == 33:
        from .wire_pull_l_formal_project import flat_workspace_view
        return flat_workspace_view(source)[1]
    if source[KEY]['version'] == 15:
        from .wire_pull_saved_export import _saved_rows_blocker
        proposal, renders, physical, fixed = _restore_project(
            source, return_fixed_holes=True, allow_rear_seal_check=True)
        blocker = _saved_rows_blocker(proposal, renders, physical, fixed, snapshot=source)
        return ManufacturingResolveResult(_resolved_geometry(physical),
            ManufacturingDiagnosticsResult(warnings=(blocker,) if blocker else ()),
            ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt())
    proposal, renders, physical = _restore_project(source)
    if source[KEY]['version'] in (24, 29, 35, 39):
        # These saved formal owners have already validated their physical rows.
        # Return the qualified workspace geometry, not legacy P1/CHECK warnings.
        return ManufacturingResolveResult(
            _resolved_geometry(physical), ManufacturingDiagnosticsResult(),
            ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
        )
    if source[KEY]['version'] == 18:
        from .wire_pull_saved_export import _saved_rows_blocker
        blocker = _saved_rows_blocker(proposal, renders, physical, None, snapshot=source)
        return ManufacturingResolveResult(
            _resolved_geometry(physical),
            ManufacturingDiagnosticsResult(warnings=(blocker,) if blocker else ()),
            ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
        )
    installed = physical is not None
    if not installed:
        physical = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    warnings = tuple(
        blocker for source_type, blocker in (
            (REAR_OPENING, "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"),
            (RIGHT_OPENING, "WIRE_PULL_RIGHT_SIDE_OPENING_UNVERIFIED"),
            (LEFT_OPENING, "WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED"),
            (HEAD_OPENING, "WIRE_PULL_HEAD_COVER_JOINT_UNVERIFIED"),
            (TAIL_OPENING, "WIRE_PULL_TAIL_COVER_JOINT_UNVERIFIED"),
        ) if (source_type != REAR_OPENING or installed)
        and any(f.source_type == source_type for _, features in proposal.manual for f in features)
    )
    if any(feature.source_type == LEFT_SPLIT_OPENING
           for _, features in proposal.manual for feature in features):
        warnings += ("WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY",)
    if installed:
        warnings += (('WIRE_PULL_RIGHT_SEAL_CHECK_ONLY',) if source[KEY]['version']==13
                     else ('WIRE_PULL_LEFT_SEAL_CHECK_ONLY',) if source[KEY]['version']==12
                     else ('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY',
                           'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY') if source[KEY]['version']==17
                     else ('WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY',) if source[KEY]['version'] in (16,20)
                     else ('WIRE_PULL_LEFT_PAIR_CHECK_ONLY',) if source[KEY]['version']==9
                     else ('WIRE_PULL_OPPOSED_SIDE_COVERS_CHECK_ONLY',) if source[KEY]['version']==6
                     else ('WIRE_PULL_RIGHT_FLAT_COVER_CHECK_ONLY',) if source[KEY]['version']==5
                     else ('WIRE_PULL_LEFT_FLAT_COVER_CHECK_ONLY',) if source[KEY]['version']==4
                     else ('WIRE_PULL_REAR_FLAT_COVER_CHECK_ONLY',))
    if source[KEY]['version']==6:
        from .wire_pull_saved_export import _saved_rows_blocker
        blocker=_saved_rows_blocker(proposal,renders,physical,None)
        if blocker is None:
            verified={'WIRE_PULL_RIGHT_SIDE_OPENING_UNVERIFIED','WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED',
                      'WIRE_PULL_OPPOSED_SIDE_COVERS_CHECK_ONLY'}
            warnings=tuple(warning for warning in warnings if warning not in verified)
        elif blocker not in warnings:
            warnings+=(blocker,)
    if source[KEY]['version']==5:
        warnings += ('WIRE_PULL_RIGHT_COVER_JOINT_UNVERIFIED',)
        from .wire_pull_saved_export import _saved_rows_blocker
        blocker=_saved_rows_blocker(proposal,renders,physical,None)
        if blocker is None:
            qualified={'WIRE_PULL_RIGHT_FLAT_COVER_CHECK_ONLY','WIRE_PULL_RIGHT_COVER_JOINT_UNVERIFIED',
                       'WIRE_PULL_RIGHT_SIDE_OPENING_UNVERIFIED','WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED'}
            warnings=tuple(warning for warning in warnings if warning not in qualified)
        elif blocker not in warnings:
            warnings+=(blocker,)
    if source[KEY]['version']==4:
        warnings += ('WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED',)
        from .wire_pull_saved_export import _saved_rows_blocker
        blocker = _saved_rows_blocker(proposal, renders, physical, None)
        if blocker is None:
            qualified = {'WIRE_PULL_LEFT_FLAT_COVER_CHECK_ONLY',
                         'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED',
                         'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED','WIRE_PULL_RIGHT_SIDE_OPENING_UNVERIFIED'}
            warnings = tuple(warning for warning in warnings if warning not in qualified)
        elif blocker not in warnings:
            warnings += (blocker,)
    if source[KEY]['version'] == 9:
        # The saved writer alone qualifies the exact restored host/cover pair.
        # A supported slot is not a round-hole CHECK; unsupported rows keep
        # their original warning and the writer's precise blocker.
        from .wire_pull_saved_export import _saved_rows_blocker
        blocker = _saved_rows_blocker(proposal, renders, physical, None, snapshot=source)
        if blocker is None:
            qualified = {'WIRE_PULL_LEFT_PAIR_CHECK_ONLY',
                         'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED'}
            warnings = tuple(warning for warning in warnings if warning not in qualified)
        elif blocker not in warnings:
            warnings += (blocker,)
    if source[KEY]['version'] in (12,13):
        side='left' if source[KEY]['version']==12 else 'right'
        seal_warning='WIRE_PULL_'+side.upper()+'_SEAL_CHECK_ONLY'
        from .wire_pull_saved_export import _saved_rows_blocker
        blocker=_saved_rows_blocker(proposal,renders,physical,None,snapshot=source)
        if blocker is None:
            qualified={seal_warning,'WIRE_PULL_'+side.upper()+'_SIDE_OPENING_UNVERIFIED'}
            warnings=tuple(warning for warning in warnings if warning not in qualified)
        elif blocker!=seal_warning:
            warnings=tuple(warning for warning in warnings if warning!=seal_warning)
            if blocker not in warnings:
                warnings+=(blocker,)
    if source[KEY]['version'] == 3:
        warnings += ('WIRE_PULL_REAR_FIXED_HOLES_CHECK_ONLY',)
    return ManufacturingResolveResult(
        _resolved_geometry(physical),
        ManufacturingDiagnosticsResult(warnings=warnings),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
    )


def _rear_flat_cover_contact_skins(physical, plane):
    """Actual opposed contact skins at the already solved overlay plane."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    body = physical.part("box_body")
    cover = physical.part("rear_flat_cover")
    from .wire_pull_topology import TOL

    def skin(part, sign):
        polys = []
        for tri in part.world_triangles:
            if all(abs(p[2]-plane) <= TOL for p in tri):
                a, b, c = tri
                cross = (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
                if cross*sign > 0:
                    polys.append(Polygon([(p[0],p[1]) for p in tri]))
        return unary_union(polys)

    return skin(body, -1), skin(cover, 1)


def _verify_rear_flat_cover_check(physical, body_thickness, opening_xy):
    """Prove actual opposed skins and the four retained opening edges.

    This is geometry CHECK only, never a saved manufacturing admission.
    Reuse the existing four-part contact/no-penetration witness and verify
    that the fifth solid lies completely outside those four solids.
    """
    from ..assembly_geometry_primitives import triangle_bounds
    from ..assembly_joint import ResolvedAssemblyGraph
    from .wire_pull_saved_export import _verify_standard_solid_contact
    from .wire_pull_topology import PART_KEYS, REAR_FLAT_COVER_KEY, TOL
    body, head, tail, lid, cover = physical.parts
    b = triangle_bounds(body.world_triangles)
    c = triangle_bounds(cover.world_triangles)
    plane = b[2][0]
    if abs(c[2][1]-plane) > TOL:
        raise ValueError("WIRE_PULL_REAR_COVER_CONTACT_MISMATCH")
    for part in (body, head, tail, lid):
        if triangle_bounds(part.world_triangles)[2][0] < c[2][1]-TOL:
            raise ValueError("WIRE_PULL_REAR_COVER_SOLID_PENETRATION")
    base_parts = (body, head, tail, lid)
    _verify_standard_solid_contact(replace(physical, parts=base_parts,
        joint_graph=ResolvedAssemblyGraph(PART_KEYS, physical.joints[:4]),
        outside_bounds=triangle_bounds(tuple(tri for part in base_parts for tri in part.world_triangles))), body_thickness)

    host, inner = _rear_flat_cover_contact_skins(physical, plane)
    contact = host.intersection(inner)
    if (not host.is_valid or not inner.is_valid or contact.area <= TOL
            or not inner.contains_properly(opening_xy)
            or host.intersection(opening_xy).area > TOL
            or opening_xy.boundary.difference(contact.boundary.buffer(TOL)).length > TOL):
        raise ValueError("WIRE_PULL_REAR_COVER_RETAINED_RIM_CONTACT_REQUIRED")
    if physical.joints[-1].subject_part != REAR_FLAT_COVER_KEY:
        raise ValueError("WIRE_PULL_REAR_COVER_JOINT_SOURCE_REQUIRED")


def _side_flat_cover_contact_skins(body, cover, plane, host_normal_x):
    """Read the opposed physical skins of an exterior side attachment."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from .wire_pull_topology import TOL
    def skin(part, sign):
        polygons=[]
        for tri in part.world_triangles:
            if all(abs(p[0]-plane)<=TOL for p in tri):
                a,b,c=tri
                cross=(b[1]-a[1])*(c[2]-a[2])-(b[2]-a[2])*(c[1]-a[1])
                if cross*sign>0:
                    polygons.append(Polygon([(p[1],p[2]) for p in tri]))
        return unary_union(polygons)
    return skin(body,host_normal_x),skin(cover,-host_normal_x)


def _verified_manual_side_circle_gaps(proposal, host, face, inner_skin, *, allow_untyped=False):
    """Map only source-matched manual CUTTING rings from the restored host."""
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    from ..sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ..sheetmetal_drawing import CirclePrimitive
    from .wire_pull_holes import _world
    from .wire_pull_topology import TOL
    manual=tuple(feature for key,features in proposal.manual if key==host.part_key for feature in features)
    scene=tuple(host.render_data.scene.primitives)
    rings=tuple(Polygon(ring) for ring in host.render_data.material.interiors)
    accepted=[]
    u0,v0,u1,v1=face.flat_bounds
    for feature in manual:
        if not (isinstance(feature,CircleFeature) and feature.anchor==FeatureAnchor.ABSOLUTE_FINISHED_FACE
                and feature.layer=='CUTTING' and (feature.source_type=='MANUAL_body'
                     or (allow_untyped and feature.source_type is None))):
            continue
        x,y,r=feature.offset.x,feature.offset.y,feature.diameter/2
        if not (u0+ r < x < u1-r and v0+r < y < v1-r):
            continue
        matches=[p for p in scene if isinstance(p,CirclePrimitive) and p.layer=='CUTTING'
                 and p.source_type==feature.source_type and p.center==feature.offset and abs(p.radius-r)<=TOL]
        if len(matches)!=1:
            raise ValueError('WIRE_PULL_SIDE_COVER_MANUAL_SOURCE_CHANGED')
        expected=Point(x,y).buffer(r,quad_segs=32)
        matching=[ring for ring in rings if ring.equals(expected)]
        if len(matching)!=1:
            raise ValueError('WIRE_PULL_SIDE_COVER_MANUAL_CONTOUR_CHANGED')
        projected=Polygon([(_world(face,u,v)[1],_world(face,u,v)[2])
                           for u,v in matching[0].exterior.coords])
        accepted.append(projected.intersection(inner_skin))
    return unary_union(accepted)


def _verify_manual_side_contact_gaps(proposal, host, face, host_skin, inner_skin):
    from .wire_pull_topology import TOL
    legal=_verified_manual_side_circle_gaps(proposal,host,face,inner_skin)
    uncovered=inner_skin.difference(host_skin)
    if (not host_skin.is_valid or not inner_skin.is_valid or inner_skin.is_empty
            or host_skin.intersection(inner_skin).area<=TOL
            or uncovered.difference(legal).area>TOL or legal.difference(uncovered).area>TOL):
        raise ValueError('WIRE_PULL_SIDE_COVER_CONTACT_AREA_REQUIRED')


def _rear_left_base_snapshot(snapshot):
    raw=deepcopy(snapshot[KEY])
    _strict_record(raw,(*_RECORD_FIELDS,_COVER_KEY,_LEFT_COVER_KEY,_FIXED_HOLES_KEY))
    _strict_record(raw[_LEFT_COVER_KEY],('part_key','host_part','host_face','form','thickness_mm'))
    if raw[_LEFT_COVER_KEY] != _left_cover_record(raw[_LEFT_COVER_KEY]['thickness_mm']):
        raise ValueError('WIRE_PULL_LEFT_COVER_PROJECT_OWNER_INVALID')
    identity=raw.get('identity')
    if not isinstance(identity,dict) or not isinstance(identity.get('parts'),list):
        raise ValueError('WIRE_PULL_PROJECT_PHYSICAL_IDENTITY_CHANGED')
    left=[row for row in identity['parts'] if row and row[0]=='left_flat_cover']
    if len(left)!=1:
        raise ValueError('WIRE_PULL_PROJECT_PHYSICAL_IDENTITY_CHANGED')
    identity['parts']=[row for row in identity['parts'] if row and row[0]!='left_flat_cover']
    raw.pop(_LEFT_COVER_KEY)
    raw['version']=3
    return {'model':FAMILY,KEY:raw}


def _left_flat_cover_joint():
    """Canonical family-owned attachment for the left flat overlay."""
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource
    return AssemblyJoint('left_flat_cover:left', 'left_flat_cover', 'box_body', 'inner', 'left',
                         AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.FAMILY_GEOMETRY,
                         direction='-X')


def _rear_left_physical(proposal, base, thickness):
    from types import SimpleNamespace
    from ..contracts import ResolvedManufacturingGeometry
    from ..assembly_geometry_primitives import triangle_bounds
    from .wire_pull_face_selection import project_left_flat_cover_nominal_dimensions
    from .wire_pull_topology import _flat_overlay_on_mount_face, _number, StandardTopology
    from ..assembly_joint import ResolvedAssemblyGraph
    from .wire_pull_holes import left_opening_bounds
    thickness=_number(thickness,'left_cover_thickness')
    if left_opening_bounds(_bare_proposal(proposal)) is not None:
        raise ValueError('WIRE_PULL_REAR_LEFT_OPENING_UNSUPPORTED')
    body=base.part('box_body')
    face=next((f for f in body.mounting_faces if f.face_id=='left'),None)
    if face is None:
        raise ValueError('WIRE_PULL_LEFT_COVER_HOST_FACE_REQUIRED')
    subset=ResolvedManufacturingGeometry(parts=tuple(base.part(k) for k in ('box_body','head','tail','lid')),
                                         joints=tuple(base.joints[:4]))
    witness=project_left_flat_cover_nominal_dimensions(subset,('box_body','left'))
    spec=proposal.spec
    cover=_flat_overlay_on_mount_face('left_flat_cover',*witness.nominal_size_uv_mm,thickness,
        (spec.width,spec.height,spec.depth),face,witness.source_outer_bounds_uv_mm)
    host=SimpleNamespace(world_triangles=body.formed_world_triangles)
    host_skin,inner=_side_flat_cover_contact_skins(host,cover,face.world_origin[0],-1)
    _verify_manual_side_contact_gaps(proposal,body,face,host_skin,inner)
    rear=base.part('rear_flat_cover')
    left_x=triangle_bounds(cover.world_triangles)[0]
    from .wire_pull_topology import TOL
    if any(triangle_bounds(part.formed_world_triangles)[0][0] < left_x[1]-TOL for part in base.parts):
        raise ValueError('WIRE_PULL_REAR_LEFT_COVERS_INTERSECT')
    rear_x=triangle_bounds(rear.formed_world_triangles)[0]
    if left_x[1] >= rear_x[0]:
        raise ValueError('WIRE_PULL_REAR_LEFT_COVERS_INTERSECT')
    key='left_flat_cover'
    isolated=StandardTopology((cover,),ResolvedAssemblyGraph((key,),()),triangle_bounds(cover.world_triangles))
    resolved_cover=_resolved_geometry(isolated).part(key)
    joint=_left_flat_cover_joint()
    return replace(base,parts=(*base.parts,resolved_cover),joints=(*base.joints,joint))


def _restore_rear_left_project(snapshot, *, return_fixed_holes=False):
    base_snapshot=_rear_left_base_snapshot(snapshot)
    proposal,_,base,fixed=_restore_project(base_snapshot,return_fixed_holes=True)
    thickness=snapshot[KEY][_LEFT_COVER_KEY]['thickness_mm']
    physical=_rear_left_physical(proposal,base,thickness)
    spec=replace(proposal.spec,left_flat_cover_thickness_mm=thickness)
    proposal=replace(proposal,spec=spec)
    canonical=_source_snapshot(spec,proposal,physical=physical,rear_fixed_holes=fixed)
    if snapshot != canonical:
        raise ValueError('WIRE_PULL_PROJECT_PHYSICAL_IDENTITY_CHANGED')
    renders=tuple((part.part_key,part.render_data) for part in physical.parts)
    result=(proposal,renders,physical)
    return (*result,fixed) if return_fixed_holes else result


def _edit_rear_left_source(snapshot, *, enabled, cover_thickness_mm):
    raw=snapshot[KEY]
    if raw['version']==7:
        _restore_rear_left_project(snapshot,return_fixed_holes=True)
        base_snapshot=_rear_left_base_snapshot(snapshot)
        if not enabled:
            return base_snapshot
    else:
        if not enabled:
            raise ValueError('WIRE_PULL_LEFT_COVER_PROJECT_SOURCE_REQUIRED')
        base_snapshot=snapshot
    proposal,_,base,fixed=_restore_project(base_snapshot,return_fixed_holes=True)
    if fixed is None:
        raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_PROJECT_EDIT_REQUIRED')
    prior=raw[_LEFT_COVER_KEY]['thickness_mm'] if raw['version']==7 else proposal.spec.thickness
    thickness=_left_cover_record(cover_thickness_mm if cover_thickness_mm is not None else prior)['thickness_mm']
    physical=_rear_left_physical(proposal,base,thickness)
    spec=replace(proposal.spec,left_flat_cover_thickness_mm=thickness)
    return _source_snapshot(spec,replace(proposal,spec=spec),physical=physical,rear_fixed_holes=fixed)


def _replay_rear_left_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Edit the authenticated rear-pair owner then reinstall the same left overlay."""
    _restore_rear_left_project(snapshot, return_fixed_holes=True)
    base = _rear_left_base_snapshot(snapshot)
    _, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces)
    candidate = _edit_rear_left_source(
        edited, enabled=True, cover_thickness_mm=snapshot[KEY][_LEFT_COVER_KEY]['thickness_mm'])
    proposal, _, _ = _restore_rear_left_project(candidate)
    return proposal, candidate


def _left_flat_cover_contact_skins(physical, plane):
    return _side_flat_cover_contact_skins(physical.part('box_body'),
                                          physical.part('left_flat_cover'), plane, -1)


def _verify_side_flat_cover(physical, body_thickness, cover_thickness, side, *, opening_bounds=None, proposal=None):
    """Validate the same physical side-overlay contract for either host face."""
    from shapely.geometry import Polygon
    from ..assembly_geometry_primitives import triangle_bounds
    from ..assembly_joint import ResolvedAssemblyGraph, AssemblyJointRelation, AssemblyJointSource
    from .wire_pull_saved_export import _verify_standard_solid_contact
    from .wire_pull_topology import PART_KEYS, TOL
    from .wire_pull_holes import _world
    key=side+'_flat_cover'
    error='WIRE_PULL_'+side.upper()+'_COVER_'
    try:
        body,head,tail,lid=(physical.part(name) for name in PART_KEYS)
        cover=physical.part(key)
    except KeyError:
        raise ValueError(error+'PHYSICAL_IDENTITY_CHANGED') from None
    face=next((f for f in body.mounting_faces if f.face_id==side),None)
    if face is None or face.outward_normal[0] not in (-1,1):
        raise ValueError(error+'HOST_FACE_REQUIRED')
    normal=face.outward_normal[0]
    plane=face.world_origin[0]
    cover_bounds=triangle_bounds(cover.world_triangles)[0]
    inner=cover_bounds[1] if normal<0 else cover_bounds[0]
    outer=cover_bounds[0] if normal<0 else cover_bounds[1]
    if abs(inner-plane)>TOL or abs((outer-plane)*normal-cover_thickness)>TOL:
        raise ValueError(error+'CONTACT_MISMATCH')
    for part in (body,head,tail,lid):
        low,high=triangle_bounds(part.world_triangles)[0]
        if (low-plane)*normal>TOL or (high-plane)*normal>TOL:
            raise ValueError(error+'SOLID_PENETRATION')
    base=(body,head,tail,lid)
    _verify_standard_solid_contact(replace(physical,parts=base,
        joint_graph=ResolvedAssemblyGraph(PART_KEYS,physical.joints[:4]),
        outside_bounds=triangle_bounds(tuple(t for part in base for t in part.world_triangles))),body_thickness)
    host_skin,inner_skin=_side_flat_cover_contact_skins(body,cover,plane,normal)
    gap=Polygon()
    if opening_bounds is not None:
        u0,v0,u1,v1=opening_bounds
        points=tuple(_world(face,u,v) for u,v in ((u0,v0),(u1,v0),(u1,v1),(u0,v1)))
        if any(abs(point[0]-plane)>TOL for point in points):
            raise ValueError(error+'OPENING_SOURCE_REQUIRED')
        opening=Polygon([(point[1],point[2]) for point in points])
        if not opening.is_valid or opening.is_empty or opening.area<=TOL or not inner_skin.buffer(TOL).covers(opening):
            raise ValueError(error+'OPENING_NOT_COVERED')
        gap=inner_skin.intersection(opening)
    if side == 'left' and proposal is not None:
        gap=gap.union(_verified_manual_side_circle_gaps(proposal,body,face,inner_skin,allow_untyped=True))
    uncovered=inner_skin.difference(host_skin.buffer(TOL))
    if (not host_skin.is_valid or not inner_skin.is_valid or inner_skin.is_empty
            or host_skin.intersection(inner_skin).area<=TOL
            or uncovered.difference(gap.buffer(TOL)).area>TOL
            or gap.difference(uncovered.buffer(TOL)).area>TOL):
        raise ValueError(error+'CONTACT_AREA_REQUIRED')
    joint=physical.joints[-1]
    if (joint.joint_id,joint.subject_part,joint.target_part,joint.subject_region,
            joint.target_region,joint.relation,joint.source,joint.direction)!=(
            key+':'+side,key,'box_body','inner',side,AssemblyJointRelation.OVERLAY,
            AssemblyJointSource.FAMILY_GEOMETRY, '+X' if normal>0 else '-X'):
        raise ValueError(error+'JOINT_SOURCE_REQUIRED')


def _left_flat_cover_source(proposal, cover_thickness_mm):
    from .wire_pull_face_selection import project_left_flat_cover_nominal_dimensions
    from .wire_pull_holes import confirm_topology
    from .wire_pull_topology import _number
    original=confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    nominal=project_left_flat_cover_nominal_dimensions(_resolved_geometry(original), ('box_body', 'left'))
    thickness=_number(cover_thickness_mm, 'left_cover_thickness')
    return (*nominal.nominal_size_uv_mm, thickness, nominal.source_outer_bounds_uv_mm)


def _left_flat_cover_baseline(proposal, cover_thickness_mm):
    from .wire_pull_topology import resolve as resolve_physical
    return resolve_physical(proposal.spec, left_flat_cover=_left_flat_cover_source(proposal, cover_thickness_mm))


def _attach_right_flat_cover(base, spec, thickness, *, render_transform=None):
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph
    from ..assembly_geometry_primitives import triangle_bounds
    from .wire_pull_face_selection import project_right_flat_cover_nominal_dimensions
    from .wire_pull_topology import _flat_overlay_on_mount_face
    witness=project_right_flat_cover_nominal_dimensions(_resolved_geometry(base),('box_body','right'))
    host=base.part('box_body')
    face=next(f for f in host.mounting_faces if f.face_id=='right')
    cover=_flat_overlay_on_mount_face('right_flat_cover',*witness.nominal_size_uv_mm,thickness,
        (spec.width,spec.height,spec.depth),face,witness.source_outer_bounds_uv_mm,
        render_transform=render_transform)
    joint=AssemblyJoint('right_flat_cover:right','right_flat_cover','box_body','inner','right',
        AssemblyJointRelation.OVERLAY,source=AssemblyJointSource.FAMILY_GEOMETRY,direction='+X')
    parts=(*base.parts,cover)
    return replace(base,parts=parts,
        joint_graph=ResolvedAssemblyGraph(tuple(p.part_key for p in parts),(*base.joints,joint)),
        outside_bounds=triangle_bounds(tuple(t for p in parts for t in p.world_triangles)))


def _right_flat_cover_baseline(proposal, cover_thickness_mm):
    from .wire_pull_topology import resolve
    return _attach_right_flat_cover(resolve(proposal.spec), proposal.spec, cover_thickness_mm)


def _resolve_side_flat_cover_physical(proposal, cover_thickness_mm, side):
    from ..assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource, ResolvedAssemblyGraph
    from ..assembly_geometry_primitives import triangle_bounds
    from .wire_pull_holes import (confirm_topology, left_opening_bounds, right_opening_bounds, _build,
        REAR_OPENING, LEFT_OPENING, HEAD_OPENING, TAIL_OPENING)
    from .wire_pull_face_selection import project_right_flat_cover_nominal_dimensions
    from .wire_pull_topology import resolve as resolve_physical, _flat_overlay_on_mount_face, _number
    from .wire_pull_saved_export import _endcap_blocker
    spec=proposal.spec
    if spec.rear_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
    blocker=_endcap_blocker(spec) if side=='right' else None
    if blocker is not None:
        raise ValueError(blocker)
    if side=='right' and any(feature.source_type in (REAR_OPENING,HEAD_OPENING,TAIL_OPENING)
           for _,features in proposal.manual for feature in features):
        raise ValueError('WIRE_PULL_RIGHT_COVER_OTHER_OPENINGS_UNSUPPORTED')
    thickness=_number(spec.thickness if cover_thickness_mm is None else cover_thickness_mm,
                      side+'_cover_thickness')
    opening=(left_opening_bounds if side=='left' else right_opening_bounds)(proposal)
    if side=='left':
        cover_source=_left_flat_cover_source(proposal,thickness)
        bare=resolve_physical(spec,left_flat_cover=cover_source)
        candidate=_build(spec,proposal.options,manual=proposal.manual,overrides=proposal.overrides,
            additions=proposal.additions,removed=proposal.removed,sizes=proposal.sizes,topology=bare)
        physical=confirm_topology(spec,candidate,manual=candidate.manual,left_flat_cover=cover_source)
    else:
        base=confirm_topology(spec,proposal,manual=proposal.manual)
        physical=_attach_right_flat_cover(base,spec,thickness)
    _verify_side_flat_cover(physical,spec.thickness,thickness,side,opening_bounds=opening,proposal=proposal)
    return physical


def _merge_opposed_side_covers(left, right):
    from ..assembly_joint import ResolvedAssemblyGraph
    from ..assembly_geometry_primitives import triangle_bounds
    from .wire_pull_topology import PART_KEYS, TOL
    if any(left.part(key) != right.part(key) for key in PART_KEYS):
        raise ValueError('WIRE_PULL_SIDE_COVER_HOST_SOURCE_CHANGED')
    if left.joints[:4] != right.joints[:4]:
        raise ValueError('WIRE_PULL_SIDE_COVER_HOST_JOINT_CHANGED')
    a,b=left.part('left_flat_cover'),right.part('right_flat_cover')
    if triangle_bounds(a.world_triangles)[0][1] >= triangle_bounds(b.world_triangles)[0][0]-TOL:
        raise ValueError('WIRE_PULL_SIDE_COVERS_INTERSECT')
    parts=(*left.parts,b)
    return replace(left,parts=parts,
        joint_graph=ResolvedAssemblyGraph(tuple(part.part_key for part in parts),(*left.joints,right.joints[-1])),
        outside_bounds=triangle_bounds(tuple(t for part in parts for t in part.world_triangles)))


def _resolve_both_side_covers(proposal, left_thickness, right_thickness):
    left=_resolve_left_flat_cover_physical(proposal,left_thickness)
    right=_resolve_right_flat_cover_physical(proposal,right_thickness)
    return _merge_opposed_side_covers(left,right)


def _resolve_left_flat_cover_physical(proposal, cover_thickness_mm):
    return _resolve_side_flat_cover_physical(proposal,cover_thickness_mm,'left')


def _resolve_right_flat_cover_physical(proposal, cover_thickness_mm):
    return _resolve_side_flat_cover_physical(proposal,cover_thickness_mm,'right')


def resolve_left_flat_cover_check(snapshot, *, cover_thickness_mm=None):
    from ..project_feature_codec import _decode
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    proposal,_,physical=_restore_project(_decode(snapshot))
    if proposal.spec.right_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
    if physical is None or cover_thickness_mm is not None:
        physical=_resolve_left_flat_cover_physical(_bare_proposal(proposal),cover_thickness_mm)
    return ManufacturingResolveResult(_resolved_geometry(physical),
        ManufacturingDiagnosticsResult(warnings=('WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED',
            'WIRE_PULL_LEFT_FLAT_COVER_CHECK_ONLY')),
        ManufacturingMutationResult(),ManufacturingEffects(),ManufacturingCacheReceipt())


def resolve_right_flat_cover_check(snapshot, *, cover_thickness_mm=None):
    from ..project_feature_codec import _decode
    from .wire_pull_holes import left_opening_bounds
    from ..manufacturing_contracts import (ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt)
    proposal,_,installed=_restore_project(_decode(snapshot))
    if installed is not None:
        raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
    if left_opening_bounds(proposal) is not None:
        raise ValueError('WIRE_PULL_RIGHT_COVER_OTHER_OPENINGS_UNSUPPORTED')
    physical=_resolve_right_flat_cover_physical(proposal,cover_thickness_mm)
    return ManufacturingResolveResult(_resolved_geometry(physical),
        ManufacturingDiagnosticsResult(warnings=('WIRE_PULL_RIGHT_COVER_JOINT_UNVERIFIED',
            'WIRE_PULL_RIGHT_FLAT_COVER_CHECK_ONLY')),
        ManufacturingMutationResult(),ManufacturingEffects(),ManufacturingCacheReceipt())


def _resolve_rear_flat_cover_physical(proposal, cover_thickness_mm):
    """One installed-geometry solver shared by detached CHECK and project replay."""
    from shapely.geometry import Polygon
    from .wire_pull_face_selection import project_rear_flat_cover_nominal_dimensions
    from .wire_pull_holes import (
        confirm_topology, rear_opening_bounds, _rear_profile, _build, _face, _world, _uv,
        left_opening_bounds, _left_profile,
        REAR_OPENING, RIGHT_OPENING, LEFT_OPENING, HEAD_OPENING, TAIL_OPENING,
    )
    from .wire_pull_topology import resolve as resolve_physical, _number, TOL
    spec = proposal.spec
    bounds = rear_opening_bounds(proposal)
    if bounds is None:
        raise ValueError("WIRE_PULL_REAR_COVER_OPENING_SOURCE_REQUIRED")
    if any(f.source_type in (RIGHT_OPENING, HEAD_OPENING, TAIL_OPENING)
           for _, features in proposal.manual for f in features):
        raise ValueError("WIRE_PULL_REAR_COVER_CHECK_OTHER_OPENINGS_UNSUPPORTED")
    original = confirm_topology(spec, proposal, manual=proposal.manual)
    nominal = project_rear_flat_cover_nominal_dimensions(_resolved_geometry(original), ("box_body", "rear"))
    t = _number(spec.thickness if cover_thickness_mm is None else cover_thickness_mm, "rear_cover_thickness")
    cover_source = (*nominal.nominal_size_uv_mm, t)
    bare = resolve_physical(spec, rear_flat_cover=cover_source)

    # Retain the original physical rear opening, not the old global flat-U
    # offset (the shortened side material changes that offset). Reproject
    # through the two canonical rear faces; no guessed thickness correction.
    old_face = _face(original.part("box_body"), "rear")
    new_face = _face(bare.part("box_body"), "rear")
    u0, v0, u1, v1 = bounds
    world = tuple(_world(old_face, u, v) for u,v in ((u0,v0),(u1,v0),(u1,v1),(u0,v1)))
    new_uv = tuple(_uv(new_face, point) for point in world)
    rebased = _rear_profile((*new_uv[0], *new_uv[2]))

    # The left opening remains a source on the original box-body face. Map its
    # corners through the old and installed Engine MountFace so a shortened
    # rear edge cannot move it or silently carry it with the new material.
    left_bounds = left_opening_bounds(proposal)
    left_rebased = None
    if left_bounds is not None:
        old_left = _face(original.part("box_body"), "left")
        new_left = _face(bare.part("box_body"), "left")
        lu0, lv0, lu1, lv1 = left_bounds
        left_world = tuple(_world(old_left, u, v) for u, v in (
            (lu0, lv0), (lu1, lv0), (lu1, lv1), (lu0, lv1),
        ))
        left_uv = tuple(_uv(new_left, point) for point in left_world)
        roundtrip = tuple(_world(new_left, u, v) for u, v in left_uv)
        if any(any(abs(a-b) > TOL for a, b in zip(source, mapped))
               for source, mapped in zip(left_world, roundtrip)):
            raise ValueError("WIRE_PULL_REAR_COVER_LEFT_OPENING_DATUM_CHANGED")
        projected = (
            min(point[0] for point in left_uv), min(point[1] for point in left_uv),
            max(point[0] for point in left_uv), max(point[1] for point in left_uv),
        )
        canonical_world = tuple(_world(new_left, u, v) for u, v in (
            (projected[0], projected[1]), (projected[2], projected[1]),
            (projected[2], projected[3]), (projected[0], projected[3]),
        ))
        if any(not any(all(abs(a-b) <= TOL for a, b in zip(source, candidate))
                       for candidate in canonical_world) for source in left_world):
            raise ValueError("WIRE_PULL_REAR_COVER_LEFT_OPENING_DATUM_CHANGED")
        left_rebased = _left_profile(projected)
    manual = tuple((key, tuple(rebased if f.source_type == REAR_OPENING else f for f in features))
                   for key, features in proposal.manual)
    if left_rebased is not None:
        manual = tuple((key, tuple(left_rebased if f.source_type == LEFT_OPENING else f
                                   for f in features))
                       for key, features in manual)
    candidate = _build(spec, proposal.options, manual=manual, overrides=proposal.overrides,
        additions=proposal.additions, removed=proposal.removed, sizes=proposal.sizes, topology=bare)
    physical = confirm_topology(spec, candidate, manual=candidate.manual, rear_flat_cover=cover_source)
    _verify_rear_flat_cover_check(physical, spec.thickness, Polygon([(p[0],p[1]) for p in world]))
    return physical


def resolve_rear_flat_cover_check(snapshot, *, cover_thickness_mm=None):
    """Detached CHECK, not a saved source or manufacturing admission."""
    from ..project_feature_codec import _decode
    from ..manufacturing_contracts import (
        ManufacturingResolveResult, ManufacturingDiagnosticsResult,
        ManufacturingMutationResult, ManufacturingEffects, ManufacturingCacheReceipt,
    )
    source = _decode(snapshot)
    proposal, _, physical = _restore_project(source)
    if proposal.spec.right_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
    if physical is None or cover_thickness_mm is not None:
        physical = _resolve_rear_flat_cover_physical(_bare_proposal(proposal), cover_thickness_mm)
    warnings = (
        "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED",
        "WIRE_PULL_REAR_FLAT_COVER_CHECK_ONLY",
    )
    if source[KEY]["version"] == 3:
        warnings += ("WIRE_PULL_REAR_FIXED_HOLES_CHECK_ONLY",)
    return ManufacturingResolveResult(
        _resolved_geometry(physical),
        ManufacturingDiagnosticsResult(warnings=warnings),
        ManufacturingMutationResult(), ManufacturingEffects(), ManufacturingCacheReceipt(),
    )


def project_default_opening_bounds(snapshot, *, identity):
    """Project a new P1 opening from its sole source-backed formed FW.

    Existing openings keep their saved UV. Only the current uninstalled P1
    topology with the two equal, directly linked front returns has one FW.
    This produces a candidate only; the original opening owner validates it.
    """
    from math import isclose
    from ..box_body_fold_profile import apply_outside_dimension_compensation
    from ..project_feature_codec import _decode
    from .wire_pull_holes import (confirm_topology, _face, left_opening_bounds,
        right_opening_bounds, rear_opening_bounds, head_opening_bounds,
        tail_opening_bounds, set_left_opening, set_right_opening,
        set_rear_opening, set_head_opening, set_tail_opening)
    targets = {
        ('box_body','left'): (left_opening_bounds, set_left_opening),
        ('box_body','right'): (right_opening_bounds, set_right_opening),
        ('box_body','rear'): (rear_opening_bounds, set_rear_opening),
        ('head','outer'): (head_opening_bounds, set_head_opening),
        ('tail','outer'): (tail_opening_bounds, set_tail_opening),
    }
    if not isinstance(identity, tuple) or identity not in targets:
        raise ValueError('WIRE_PULL_DEFAULT_OPENING_FACE_UNSUPPORTED')
    decoded = _decode(snapshot)
    proposal, _, physical = _restore_project(decoded)
    read, edit = targets[identity]
    existing = read(_bare_proposal(proposal))
    if existing is not None:
        return existing
    if (not isinstance(decoded.get(KEY), dict) or decoded[KEY].get('version') != 1
            or physical is not None):
        raise ValueError('WIRE_PULL_DEFAULT_OPENING_SOURCE_UNSUPPORTED')
    topology = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    body = topology.part('box_body')
    profile = body.x_profile
    keys = tuple(row.phase6_key for row in profile)
    if keys != ('front_left_return','left','rear','right','front_right_return'):
        raise ValueError('WIRE_PULL_DEFAULT_OPENING_FW_SOURCE_UNSUPPORTED')
    rows = [dict(len=row.length, phase6_key=row.phase6_key,
                 **({'angle': row.angle} if row.angle is not None else {})) for row in profile]
    rows = apply_outside_dimension_compensation(rows, proposal.spec.thickness)
    widths = tuple(rows[i]['len'] + rows[i].get('ui_len_add',0.0) for i in (0,-1))
    if not isclose(widths[0], widths[1], rel_tol=0.0, abs_tol=1e-6):
        raise ValueError('WIRE_PULL_DEFAULT_OPENING_FW_SOURCE_AMBIGUOUS')
    fw = widths[0]
    face = _face(topology.part(identity[0]), identity[1])
    u0,v0,u1,v1 = face.flat_bounds
    bounds = (u0+fw,v0+fw,u1-fw,v1-fw)
    edit(proposal, bounds)  # Existing owner rejects insufficient material/conflicts.
    return bounds
