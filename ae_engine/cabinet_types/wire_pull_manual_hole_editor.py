"""Source-bound ordinary CUTTING editor for a confirmed standard wire-pull sheet."""
from dataclasses import dataclass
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
from .wire_pull_project import _source_snapshot, build_wire_pull_project_snapshot, restore_wire_pull_project_snapshot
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


def _fingerprint(proposal):
    source = _encode(_source_snapshot(proposal.spec, proposal))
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


def open_editor(snapshot, part_key):
    if snapshot.get('wire_pull_standard',{}).get('version')==9:
        restore_wire_pull_project_snapshot(snapshot)
        raise ValueError('WIRE_PULL_LEFT_PAIR_PROJECT_EDIT_REQUIRED')
    if part_key not in PART_KEYS:
        raise ValueError("WIRE_PULL_MANUAL_HOLE_PART_UNKNOWN")
    proposal, _ = restore_wire_pull_project_snapshot(snapshot)
    context, holes, _ = _context(proposal, part_key)
    return WirePullManualHoleEditorSource(part_key, _fingerprint(proposal), context, holes)


def apply_editor(snapshot, part_key, opened, features):
    if snapshot.get('wire_pull_standard',{}).get('version')==9:
        restore_wire_pull_project_snapshot(snapshot)
        raise ValueError('WIRE_PULL_LEFT_PAIR_PROJECT_EDIT_REQUIRED')
    if (not isinstance(opened, WirePullManualHoleEditorSource)
            or part_key not in PART_KEYS or opened.part_key != part_key):
        raise ValueError("WIRE_PULL_MANUAL_HOLE_PART_STALE")
    proposal, _ = restore_wire_pull_project_snapshot(snapshot)
    if opened.source_sha256 != _fingerprint(proposal):
        raise ValueError("WIRE_PULL_MANUAL_HOLE_SOURCE_STALE")
    context, _, locked = _context(proposal, part_key)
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
    previous = manual.get(part_key, ())
    if tuple(f for f in previous if _editable(f)) == accepted:
        return _source_snapshot(proposal.spec, proposal)
    manual[part_key] = (*locked, *accepted)
    candidate = propose(
        proposal.spec, proposal.options, manual=tuple(manual.items()),
        overrides=proposal.overrides, additions=proposal.additions, removed=proposal.removed, sizes=proposal.sizes,
    )
    return build_wire_pull_project_snapshot(candidate.spec, candidate)
