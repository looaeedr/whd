"""Source-only Project transactions for head/tail flat-overlay CHECKs.

The Project stores only the selected physical face, host thickness and the
canonical overlay Joint intent. Every Save/Open replays the source through the
existing endcap MountFace/contact solver; no mesh or FinalScene is authority.
This source remains CHECK-only and does not grant DXF qualification.
"""
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
import json

from ..assembly_geometry_primitives import triangle_bounds
from ..assembly_joint import AssemblyJoint
from ..project_feature_codec import _decode, _encode
from .wire_pull_head_tail_flat_cover_check import (
    HeadTailFlatCoverCheck, _IDENTITIES, _require_joint, _solve,
)
from .wire_pull_project import KEY, _strict_record, normalize_wire_pull_project_snapshot

VERSION = 16
RECORD = "head_tail_flat_cover"
CHECK_ONLY = "WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY"
_FIELDS = (
    "base_sha256", "identity", "host_identity", "cover_identity", "form",
    "thickness_mm", "joint", "record_sha256",
)


def _digest(value):
    def numeric(item):
        if isinstance(item, dict):
            return {key: numeric(row) for key, row in item.items()}
        if isinstance(item, list):
            return [numeric(row) for row in item]
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            return float(item)
        return item

    encoded = json.dumps(
        numeric(_encode(value)), sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _require_current(snapshot, expected_snapshot):
    if expected_snapshot is None or _encode(_decode(snapshot)) != _encode(_decode(expected_snapshot)):
        raise ValueError("WIRE_PULL_PROJECT_SOURCE_CHANGED")


def _base(snapshot):
    decoded = deepcopy(_decode(snapshot))
    _strict_record(decoded, ("model", KEY))
    raw = decoded[KEY]
    if not isinstance(raw, dict) or raw.get("version") != VERSION:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_PROJECT_REQUIRED")
    row = _strict_record(raw.pop(RECORD, None), _FIELDS)
    if row["record_sha256"] != _digest({key: value for key, value in row.items()
                                        if key != "record_sha256"}):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_RECORD_CHANGED")
    raw["version"] = 1
    base = {"model": decoded["model"], KEY: raw}
    normalized = normalize_wire_pull_project_snapshot(base)
    if _encode(normalized) != _encode(base) or row["base_sha256"] != _digest(normalized):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED")
    if normalized[KEY]["version"] != 1:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_BASE_REQUIRED")
    return normalized, row


def _replay(base, row):
    raw_identity = row["identity"]
    if (not isinstance(raw_identity, list) or len(raw_identity) != 2
            or any(type(value) is not str for value in raw_identity)):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED")
    identity = tuple(raw_identity)
    if identity not in _IDENTITIES:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED")
    side, face_id = identity
    cover_key = _IDENTITIES[identity][1]
    if (row["host_identity"] != [side, face_id]
            or row["cover_identity"] != [cover_key, "inner"]
            or row["form"] != "flat_overlay"):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_IDENTITY_CHANGED")

    from .wire_pull_project import _restore_project
    proposal, _, physical = _restore_project(base)
    if physical is not None:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_BASE_REQUIRED")
    thickness = row["thickness_mm"]
    if (isinstance(thickness, bool) or not isinstance(thickness, (int, float))
            or thickness != proposal.spec.thickness):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_THICKNESS_CHANGED")
    try:
        joint = AssemblyJoint.from_dict(row["joint"])
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_JOINT_SOURCE_REQUIRED") from exc
    if joint.to_dict() != row["joint"]:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_JOINT_SOURCE_REQUIRED")
    check = _solve(proposal, identity, _digest(base), joint=joint)
    if check.thickness_mm != thickness:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_THICKNESS_CHANGED")
    return proposal, check


def validate(snapshot):
    """Reconstruct the committed display geometry from the original source."""
    _strict_record(snapshot, ("model", KEY))
    base, row = _base(snapshot)
    proposal, check = _replay(base, row)
    return base, proposal, check



DUAL_VERSION = 20
DUAL_RECORD = "head_tail_flat_covers"


@dataclass(frozen=True)
class DualHeadTailFlatCoverCheck:
    """Combined display geometry and the independent contact proof for each end."""

    source_sha256: str
    geometry: object
    cover_checks: tuple[HeadTailFlatCoverCheck, HeadTailFlatCoverCheck]
    outside_bounds: tuple
    preview_envelope_dimensions: tuple
    warning_code: str = CHECK_ONLY


def _dual_validate(snapshot):
    decoded = deepcopy(_decode(snapshot))
    _strict_record(decoded, ("model", KEY))
    raw = decoded[KEY]
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != DUAL_VERSION:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_PROJECT_REQUIRED")
    record = _strict_record(raw.pop(DUAL_RECORD, None), ("base_sha256", "covers", "record_sha256"))
    if record["record_sha256"] != _digest({k: v for k, v in record.items() if k != "record_sha256"}):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_RECORD_CHANGED")
    raw["version"] = 1
    base = {"model": decoded["model"], KEY: raw}
    normalized = normalize_wire_pull_project_snapshot(base)
    if _encode(normalized) != _encode(base) or record["base_sha256"] != _digest(base):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED")
    rows = record["covers"]
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_IDENTITY_CHANGED")
    checks = []
    for row in rows:
        _strict_record(row, _FIELDS)
        if row["record_sha256"] != _digest({k: v for k, v in row.items() if k != "record_sha256"}) or row["base_sha256"] != _digest(base):
            raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_RECORD_CHANGED")
        proposal, check = _replay(base, row)
        checks.append(check)
    if {check.identity for check in checks} != set(_IDENTITIES):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_IDENTITY_CHANGED")
    head, tail = sorted(checks, key=lambda check: check.identity[0])
    if head.geometry.parts[:-1] != tail.geometry.parts[:-1] or head.geometry.joints[:-1] != tail.geometry.joints[:-1]:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED")
    head_part, tail_part = head.geometry.parts[-1], tail.geometry.parts[-1]
    head_y = [p[1] for tri in head_part.formed_world_triangles for p in tri]
    tail_y = [p[1] for tri in tail_part.formed_world_triangles for p in tri]
    if not head_y or not tail_y or min(head_y) <= max(tail_y):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOLID_PENETRATION")
    geometry = replace(head.geometry, parts=(*head.geometry.parts, tail_part),
                       joints=(*head.geometry.joints, tail.geometry.joints[-1]))
    outside = triangle_bounds(tuple(
        triangle for part in geometry.parts for triangle in part.formed_world_triangles
    ))
    return base, proposal, DualHeadTailFlatCoverCheck(
        record["base_sha256"], geometry, (head, tail), outside,
        tuple(float(high - low) for low, high in outside),
    )


def _dual_pack(base, rows):
    result = deepcopy(base)
    record = {"base_sha256": _digest(base), "covers": deepcopy(rows)}
    record["record_sha256"] = _digest(record)
    result[KEY]["version"] = DUAL_VERSION
    result[KEY][DUAL_RECORD] = record
    _dual_validate(result)
    return result

def confirm(snapshot, *, expected_snapshot, identity):
    """Confirm one source-backed face; the selected overlay inherits host T."""
    _require_current(snapshot, expected_snapshot)
    decoded = _decode(snapshot)
    if isinstance(decoded.get(KEY), dict) and decoded[KEY].get("version") == VERSION:
        base, row = _base(decoded)
        _replay(base, row)
        if tuple(row["identity"]) == identity:
            raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_IDENTITY_CHANGED")
        second = confirm(base, expected_snapshot=base, identity=identity)
        return _dual_pack(base, [row, second[KEY][RECORD]])
    base = normalize_wire_pull_project_snapshot(decoded)
    if (base != decoded or base.get(KEY, {}).get("version") != 1):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_BASE_REQUIRED")
    if (not isinstance(identity, tuple) or len(identity) != 2
            or any(type(value) is not str for value in identity)
            or identity not in _IDENTITIES):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED")
    from .wire_pull_project import _restore_project
    proposal, _, physical = _restore_project(base)
    if physical is not None:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_BASE_REQUIRED")
    check = _solve(proposal, identity, _digest(base))
    joint = check.geometry.joints[-1]
    result = deepcopy(base)
    row = {
        "base_sha256": _digest(base),
        "identity": list(identity),
        "host_identity": list(identity),
        "cover_identity": [_IDENTITIES[identity][1], "inner"],
        "form": "flat_overlay",
        "thickness_mm": float(proposal.spec.thickness),
        "joint": joint.to_dict(),
    }
    row["record_sha256"] = _digest(row)
    result[KEY]["version"] = VERSION
    result[KEY][RECORD] = row
    validate(result)
    return result


def edit_fold_source(snapshot, part_key, axis, operator_rows, *, opening_bounds=None):
    """Resize validated single/dual flat-cover CHECKs through their existing owner.

    The original opening/feature sources are not part of this Fold operation.
    The new base must pass the existing P1 and cover contact solvers; no old
    Joint witness is transplanted, and no manufacturing consent is issued.
    """
    from .wire_pull_project import edit_part_fold_source, project_wire_pull_opening_controls

    if snapshot.get(KEY, {}).get("version") == DUAL_VERSION:
        base, original, dual = _dual_validate(snapshot)
        checks = dual.cover_checks
        # The geometry has canonical head/tail order; preserve the saved
        # authoring order separately (tail-first is a valid source).
        identities = tuple(tuple(row["identity"]) for row in
                           _decode(snapshot)[KEY][DUAL_RECORD]["covers"])
    else:
        base, original, check = validate(snapshot)
        checks = (check,)
        identities = (check.identity,)
    updated = edit_part_fold_source(base, part_key, axis, operator_rows,
                                   opening_bounds=opening_bounds)
    if updated == base:
        return deepcopy(snapshot)
    _, original_bounds = project_wire_pull_opening_controls(base)
    proposal, updated_bounds = project_wire_pull_opening_controls(updated)
    if updated_bounds != original_bounds:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_FOLD_OPENINGS_CHANGED")
    if (any(proposal.spec.thickness != check.thickness_mm for check in checks)
            or any(getattr(proposal, field) != getattr(original, field)
                   for field in ("manual", "options", "overrides", "additions", "removed", "sizes"))):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED")
    result = updated
    for identity in identities:
        # The existing second confirmation resolves both independent covers
        # against the same new base and checks their separation.
        result = confirm(result, expected_snapshot=result, identity=identity)
    return result


def _single_source_from_validated_dual(base, rows, identity):
    """Extract one already revalidated v16 record from a canonical v20 replay."""
    remaining = [row for row in rows if tuple(row["identity"]) == identity]
    if len(remaining) != 1:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED")
    result = deepcopy(base)
    result[KEY]["version"] = VERSION
    result[KEY][RECORD] = deepcopy(remaining[0])
    return result


def withdraw(snapshot, *, expected_snapshot, identity):
    """Withdraw only the committed overlay and return the exact base source."""
    _require_current(snapshot, expected_snapshot)
    if snapshot.get(KEY, {}).get("version") == DUAL_VERSION:
        base, _, _ = _dual_validate(snapshot)
        rows = _decode(snapshot)[KEY][DUAL_RECORD]["covers"]
        remaining = [row for row in rows if tuple(row["identity"]) != identity]
        if len(remaining) != 1:
            raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED")
        result = deepcopy(base)
        result[KEY]["version"] = VERSION
        result[KEY][RECORD] = deepcopy(remaining[0])
        validate(result)
        return result
    base, row = _base(snapshot)
    saved_identity = tuple(row["identity"]) if isinstance(row["identity"], list) else ()
    if identity != saved_identity:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED")
    _replay(base, row)
    return base


def edit(snapshot, *, expected_snapshot, identity, enabled):
    if type(enabled) is not bool:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_EDIT_INVALID")
    if enabled:
        return confirm(snapshot, expected_snapshot=expected_snapshot, identity=identity)
    return withdraw(snapshot, expected_snapshot=expected_snapshot, identity=identity)

def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Rebuild the authenticated single overlay without granting manufacturing."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, _, prior = validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    result = confirm(edited, expected_snapshot=edited, identity=prior.identity)
    old_row, row = snapshot[KEY][RECORD], result[KEY][RECORD]
    if any(_encode(row[key]) != _encode(old_row[key]) for key in _FIELDS
           if key not in ("base_sha256", "record_sha256")):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED")
    return proposal, result


def replay_dual_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Replay both existing overlay owners, retaining their exact saved intent."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, _, _ = _dual_validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    rows = []
    for old_row in snapshot[KEY][DUAL_RECORD]["covers"]:
        single = confirm(edited, expected_snapshot=edited, identity=tuple(old_row["identity"]))
        row = single[KEY][RECORD]
        if any(_encode(row[key]) != _encode(old_row[key]) for key in _FIELDS
               if key not in ("base_sha256", "record_sha256")):
            raise ValueError("WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED")
        rows.append(row)
    return proposal, _dual_pack(edited, rows)
