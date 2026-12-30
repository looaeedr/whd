"""Source-bound ordinary CUTTING editor for a confirmed standard wire-pull sheet."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
import json

from ..physical_sheet_editor_context import (
    PhysicalSheetEditorContext,
    propose_operator_physical_sheet_hole_features,
    resolve_physical_sheet_editor_context,
)
from ..physical_sheet_features import with_physical_sheet_features
from ..project_feature_codec import _encode
from ..sheetmetal_feature_core import CircleFeature, RectFeature
from ..sheetmetal_feature_surface import _feature_footprint, feature_is_strictly_within_surface
from .wire_pull_holes import _protected_ink, propose
from .wire_pull_project import (
    KEY, _bare_proposal, _rear_fixed_holes_record,
    _resolve_rear_flat_cover_physical, _restore_project, _source_snapshot,
    build_wire_pull_project_snapshot, restore_wire_pull_project_snapshot,
)
from .wire_pull_topology import PART_KEYS, resolve


@dataclass(frozen=True)
class WirePullManualHoleEditorSource:
    part_key: str
    source_sha256: str
    context: PhysicalSheetEditorContext
    holes: tuple


def _editable(feature):
    return (
        isinstance(feature, (CircleFeature, RectFeature))
        and feature.layer == "CUTTING"
        and feature.source_type in (None, "圓形", "方形")
    )


def _fingerprint(snapshot):
    source = _encode(snapshot)
    encoded = json.dumps(source, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return sha256(encoded).hexdigest()


def _context(proposal, part_key):
    if proposal.spec.rear_flat_cover_thickness_mm is not None:
        raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')
    render = resolve(proposal.spec).part(part_key).render_data
    manual = tuple(dict(proposal.manual).get(part_key, ()))
    editable = tuple(f for f in manual if _editable(f))
    locked = tuple(f for f in manual if not _editable(f))
    linked = tuple(m.feature for m in proposal.members if m.part_key == part_key)
    protected_render = with_physical_sheet_features(part_key, render, (*locked, *linked))
    return resolve_physical_sheet_editor_context(part_key, protected_render), editable, locked


def _source_version(snapshot):
    version = snapshot.get(KEY, {}).get("version")
    if type(version) is int and version in (1, 3):
        return version
    # Retain specific legacy refusal codes, but never replay another saved
    # cover/assembly as a bare ordinary sheet or return a v1 no-op.
    proposal, _ = restore_wire_pull_project_snapshot(snapshot)
    if version == 9:
        raise ValueError("WIRE_PULL_LEFT_PAIR_PROJECT_EDIT_REQUIRED")
    if proposal.spec.rear_flat_cover_thickness_mm is not None:
        raise ValueError("WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED")
    raise ValueError("WIRE_PULL_MANUAL_HOLE_PROJECT_EDIT_REQUIRED")


def selected_rear_paired_editor_part(snapshot, geometry, identity):
    """Presentation target only; open/apply still validate the actual source."""
    from .wire_pull_face_selection import selectable_face_render_part

    if type(snapshot.get(KEY, {}).get("version")) is not int or snapshot[KEY]["version"] != 3:
        return None
    key = selectable_face_render_part(geometry, identity) if geometry is not None else None
    return key if key in PART_KEYS else None


def _replay_rear_paired(original, old_check, manual):
    """Keep the original v3 physical pair owner; no new manufacturing approval."""
    from .wire_pull_holes import _propose_rear_flat_cover_fixed_holes_check_from_source

    bare = propose(
        _bare_proposal(original).spec, original.options, manual=tuple(manual.items()),
        overrides=original.overrides, additions=original.additions,
        removed=original.removed, sizes=original.sizes,
    )
    if bare.members != original.members:
        raise ValueError("WIRE_PULL_MANUAL_HOLE_LINKED_SOURCE_CHANGED")
    physical = _resolve_rear_flat_cover_physical(
        bare, original.spec.rear_flat_cover_thickness_mm,
    )
    proposal = replace(bare, spec=original.spec)
    check = _propose_rear_flat_cover_fixed_holes_check_from_source(
        proposal, physical, ("box_body", "rear"),
    )
    if (check.members != old_check.members
            or check.existing_member_ids != old_check.existing_member_ids
            or check.support_bounds_xy != old_check.support_bounds_xy
            or check.opening_bounds_xy != old_check.opening_bounds_xy
            or check.pitch_mm != old_check.pitch_mm
            or _rear_fixed_holes_record(check) != _rear_fixed_holes_record(old_check)
            or check.geometry.joints != old_check.geometry.joints
            or tuple((part.part_key, part.mounting_faces) for part in check.geometry.parts)
            != tuple((part.part_key, part.mounting_faces) for part in old_check.geometry.parts)):
        raise ValueError("WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED")
    return proposal, check


def _editor_state(snapshot, part_key):
    version = _source_version(snapshot)
    if version == 1:
        proposal, _ = restore_wire_pull_project_snapshot(snapshot)
        context, holes, locked = _context(proposal, part_key)
        return proposal, context, holes, locked, None, _source_snapshot(proposal.spec, proposal)
    proposal, _, _, old_check = _restore_project(snapshot, return_fixed_holes=True)
    if old_check is None:
        raise ValueError("WIRE_PULL_REAR_FIXED_HOLES_PROJECT_EDIT_REQUIRED")
    manual = dict(proposal.manual)
    prior = manual.get(part_key, ())
    holes = tuple(f for f in prior if _editable(f))
    locked = tuple(f for f in prior if not _editable(f))
    protected = old_check
    if holes:
        manual[part_key] = locked
        _, protected = _replay_rear_paired(proposal, old_check, manual)
    # Use the installed physical stock, not the four-sheet bare UV context.
    render = protected.geometry.part(part_key).render_data
    context = resolve_physical_sheet_editor_context(part_key, render)
    return proposal, context, holes, locked, old_check, snapshot


def open_editor(snapshot, part_key):
    if part_key not in PART_KEYS:
        raise ValueError("WIRE_PULL_MANUAL_HOLE_PART_UNKNOWN")
    _, context, holes, _, _, fingerprint_source = _editor_state(snapshot, part_key)
    return WirePullManualHoleEditorSource(part_key, _fingerprint(fingerprint_source), context, holes)


def apply_editor(snapshot, part_key, opened, features):
    if (not isinstance(opened, WirePullManualHoleEditorSource)
            or part_key not in PART_KEYS or opened.part_key != part_key):
        raise ValueError("WIRE_PULL_MANUAL_HOLE_PART_STALE")
    proposal, context, prior_holes, locked, old_check, fingerprint_source = _editor_state(snapshot, part_key)
    if opened.source_sha256 != _fingerprint(fingerprint_source):
        raise ValueError("WIRE_PULL_MANUAL_HOLE_SOURCE_STALE")
    accepted = propose_operator_physical_sheet_hole_features(part_key, context, features)
    if any(not _editable(feature) for feature in accepted):
        raise ValueError("WIRE_PULL_MANUAL_HOLE_UNSUPPORTED_FEATURE")
    _encode(accepted)  # Use the existing persistence validator for numeric feature fields.
    protected = tuple(_protected_ink(context.render_data))
    footprints = []
    for feature in accepted:
        surface = context.feature_surface
        footprint = _feature_footprint(feature, context.width, context.height)
        if (not feature_is_strictly_within_surface(surface, feature, context.width, context.height)
                or any(footprint.intersects(prior) for prior in (*protected, *footprints))):
            raise ValueError("WIRE_PULL_MANUAL_HOLE_MATERIAL_CONFLICT")
        footprints.append(footprint)
    manual = dict(proposal.manual)
    if prior_holes == accepted:
        return deepcopy(fingerprint_source)
    manual[part_key] = (*locked, *accepted)
    if old_check is not None:
        updated, check = _replay_rear_paired(proposal, old_check, manual)
        expected = with_physical_sheet_features(part_key, context.render_data, accepted)
        actual = check.geometry.part(part_key).render_data
        if (not actual.material.equals(expected.material)
                or Counter(actual.scene.primitives) != Counter(expected.scene.primitives)
                or any(new != old for old, new in zip(old_check.geometry.parts, check.geometry.parts)
                       if old.part_key != part_key)):
            raise ValueError("WIRE_PULL_MANUAL_HOLE_PHYSICAL_SOURCE_CHANGED")
        return _source_snapshot(updated.spec, updated, physical=check.geometry,
                                rear_fixed_holes=check)
    candidate = propose(
        proposal.spec, proposal.options, manual=tuple(manual.items()),
        overrides=proposal.overrides, additions=proposal.additions, removed=proposal.removed, sizes=proposal.sizes,
    )
    return build_wire_pull_project_snapshot(candidate.spec, candidate)
