"""Source-only formal admission for one confirmed head-end paired cut.

Version 18 is deliberately separate from the v17 CHECK record.  It preserves
the v17 source verbatim, stores only source fingerprints, the canonical
OVERLAY witness, and the replayable CUTTING features, then reconstructs the
physical result through the established detached cut owner on every read.
No meshes or drawings are persisted.
"""
from copy import deepcopy
from math import isfinite

from ..assembly_joint import AssemblyJoint
from ..project_feature_codec import _decode, _encode
from .wire_pull_head_tail_fastener_cut import _resolve_replayed_cut
from .wire_pull_head_tail_fastener_project import validate as validate_v17
from .wire_pull_head_tail_flat_cover_project import _digest, _require_current
from .wire_pull_project import KEY, _strict_record

VERSION = 18
RECORD = "head_fastener_manufacturing"
FORM = "confirmed_head_overlay_pair_cut_v1"
TAIL_RECORD = "tail_fastener_manufacturing"
TAIL_FORM = "confirmed_tail_overlay_pair_cut_v1"
_FIELDS = (
    "base_sha256", "check_record_sha256", "identity", "host_identity",
    "cover_identity", "overlay_identity", "overlay_joint", "form",
    "cutting_sources", "record_sha256",
)
_CUT_SOURCE_FIELDS = (
    "group_id", "host_identity", "cover_identity", "world_axis",
    "host_center_world", "cover_center_world", "slot_rotation_deg",
    "host_feature", "cover_feature",
)


def _hash(value, code):
    if (type(value) is not str or len(value) != 64
            or any(character not in "0123456789abcdef" for character in value)):
        raise ValueError(code)
    return value


def _identity(value, side="head"):
    if value != (side, "outer") or not isinstance(value, tuple):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_FACE_REQUIRED")
    return value


def _cut_sources(cut, side="head"):
    """Encode only the exact, replayable pair features returned by the Engine."""
    return [
        {
            "group_id": pair.group_id,
            "host_identity": [side, "outer"],
            "cover_identity": [f"{side}_flat_cover", "outer"],
            "world_axis": list(pair.world_axis),
            "host_center_world": list(pair.host_center_world),
            "cover_center_world": list(pair.cover_center_world),
            "slot_rotation_deg": pair.slot_rotation_deg,
            "host_feature": pair.host_feature,
            "cover_feature": pair.cover_feature,
        }
        for pair in cut.pairs
    ]


def _base(snapshot, side="head"):
    decoded = deepcopy(_decode(snapshot))
    _strict_record(decoded, ("model", KEY))
    if decoded["model"] != "拉線箱":
        raise ValueError("WIRE_PULL_PROJECT_FAMILY_INVALID")
    raw = decoded[KEY]
    if (not isinstance(raw, dict) or type(raw.get("version")) is not int
            or raw["version"] != VERSION):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_PROJECT_REQUIRED")
    _strict_record(raw, (
        "version", "spec", "options", "manual", "overrides", "additions",
        "removed", "sizes", "identity", "head_tail_flat_cover",
        "head_tail_fastener_band_check", RECORD if side == "head" else TAIL_RECORD,
    ))
    row = raw.pop(RECORD if side == "head" else TAIL_RECORD)
    try:
        _strict_record(row, _FIELDS)
    except ValueError as exc:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_RECORD_CHANGED") from exc
    supplied_record_hash = _hash(
        row["record_sha256"],
        "WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_RECORD_CHANGED",
    )
    if supplied_record_hash != _digest({
            key: value for key, value in row.items() if key != "record_sha256"}):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_RECORD_CHANGED")
    base_hash = _hash(
        row["base_sha256"],
        "WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED",
    )
    raw["version"] = 17
    if _digest(decoded) != base_hash:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED")
    check_record_hash = _hash(
        row["check_record_sha256"],
        "WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED",
    )
    saved_check = decoded[KEY].get("head_tail_fastener_band_check")
    if (not isinstance(saved_check, dict)
            or saved_check.get("record_sha256") != check_record_hash):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED")
    return decoded, row


def _replay(base, row, side="head", *, validated_v17=None, resolved_cut=None):
    _identity(tuple(row["identity"]) if isinstance(row["identity"], list)
              else row["identity"], side)
    if (row["identity"] != [side, "outer"]
            or row["host_identity"] != [side, "outer"]
            or row["cover_identity"] != [f"{side}_flat_cover", "outer"]
            or row["overlay_identity"] != [f"{side}_flat_cover", "inner"]
            or row["form"] != (FORM if side == "head" else TAIL_FORM)):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_IDENTITY_CHANGED")
    _hash(row["base_sha256"], "WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED")
    _hash(row["check_record_sha256"], "WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED")

    # validate_v17 returns the verified v16 substrate as its first item;
    # `base` here is the exact preserved v17 source authenticated above.
    if validated_v17 is None:
        validated_v17 = validate_v17(base)
    _v16_base, proposal, cover_check, band_check = validated_v17
    if band_check.identity != (side, "outer") or cover_check.identity != (side, "outer"):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_FACE_REQUIRED")
    try:
        joint = AssemblyJoint.from_dict(row["overlay_joint"])
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_JOINT_CHANGED") from exc
    if joint.to_dict() != row["overlay_joint"] or joint != band_check.joint:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_JOINT_CHANGED")

    cut = resolved_cut
    if cut is None:
        cut = _resolve_replayed_cut(base, proposal, cover_check, band_check)
    if (cut.identity != (side, "outer") or cut.overlay_joint != joint
            or cut.check_record_sha256 != row["check_record_sha256"]):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_JOINT_CHANGED")
    sources = row["cutting_sources"]
    if not isinstance(sources, list) or any(
            not isinstance(item, dict) or set(item) != set(_CUT_SOURCE_FIELDS)
            for item in sources):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED")
    if _encode(sources) != _encode(_cut_sources(cut, side)):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED")
    if not all(isfinite(float(value)) for item in sources
               for field in ("world_axis", "host_center_world", "cover_center_world")
               for value in item[field]):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED")
    return proposal, cover_check, cut


def _validate(snapshot, *, same_call_replay=None):
    """Verify the authenticated record, optionally reusing only this call's work."""
    _strict_record(snapshot, ("model", KEY))
    raw = snapshot.get(KEY)
    if not isinstance(raw, dict):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_PROJECT_REQUIRED")
    sides = [side for side, key in (("head", RECORD), ("tail", TAIL_RECORD)) if key in raw]
    if len(sides) != 1:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_RECORD_CHANGED")
    side = sides[0]
    base, row = _base(snapshot, side)
    if same_call_replay is None:
        proposal, cover_check, cut = _replay(base, row, side)
    else:
        source_sha, validated_v17, resolved_cut = same_call_replay
        if _digest(base) != source_sha:
            raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED")
        proposal, cover_check, cut = _replay(
            base, row, side, validated_v17=validated_v17, resolved_cut=resolved_cut,
        )
    return base, proposal, cover_check, cut


def validate(snapshot):
    """Restore a confirmed head/tail v18 source with a fresh source replay."""
    return _validate(snapshot)


def confirm(snapshot, *, expected_snapshot, identity, overlay_joint, confirmed, side="head"):
    if side not in ("head", "tail"):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_FACE_REQUIRED")
    """Return v18 only after explicit confirmation of the current saved v17."""
    _require_current(snapshot, expected_snapshot)
    if type(confirmed) is not bool or not confirmed:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_CONFIRMATION_REQUIRED")
    decoded = _decode(snapshot)
    raw = decoded.get(KEY) if isinstance(decoded, dict) else None
    if (not isinstance(raw, dict) or type(raw.get("version")) is not int
            or raw["version"] != 17):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_V17_SOURCE_REQUIRED")
    if identity != (side, "outer"):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_V17_SOURCE_REQUIRED")
    _identity(identity, side)
    validated_v17 = validate_v17(decoded)
    _base17, proposal, cover_check, band_check = validated_v17
    if (cover_check.identity != identity or band_check.identity != identity
            or cover_check.geometry.part(f"{side}_flat_cover") is None):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_FACE_REQUIRED")
    try:
        supplied_joint = (overlay_joint if isinstance(overlay_joint, AssemblyJoint)
                          else AssemblyJoint.from_dict(overlay_joint))
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_JOINT_CHANGED") from exc
    if isinstance(overlay_joint, dict) and supplied_joint.to_dict() != overlay_joint:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_JOINT_CHANGED")
    if supplied_joint != band_check.joint:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_JOINT_CHANGED")
    cut = _resolve_replayed_cut(decoded, proposal, cover_check, band_check)
    old_check = decoded[KEY]["head_tail_fastener_band_check"]
    row = {
        "base_sha256": _digest(decoded),
        "check_record_sha256": old_check["record_sha256"],
        "identity": [side, "outer"],
        "host_identity": [side, "outer"],
        "cover_identity": [f"{side}_flat_cover", "outer"],
        "overlay_identity": [f"{side}_flat_cover", "inner"],
        "overlay_joint": band_check.joint.to_dict(),
        "form": FORM if side == "head" else TAIL_FORM,
        "cutting_sources": _cut_sources(cut, side),
    }
    row["record_sha256"] = _digest(row)
    result = deepcopy(decoded)
    result[KEY]["version"] = VERSION
    result[KEY][RECORD if side == "head" else TAIL_RECORD] = row
    # Authenticate the newly constructed record and compare every saved field
    # against this call's already verified source/cut. Independent readers
    # always enter validate() without a witness and revalidate from scratch.
    _validate(result, same_call_replay=(row["base_sha256"], validated_v17, cut))
    return result


def saved_export_rows(snapshot):
    """Return source-replayed, physically validated rows for the shared writer."""
    _base_source, proposal, cover_check, cut = validate(snapshot)
    physical = cut.geometry
    renders = tuple((part.part_key, part.render_data) for part in physical.parts)
    expected_keys = ("box_body", "head", "tail", "lid", f"{cut.identity[0]}_flat_cover")
    if tuple(key for key, _render in renders) != expected_keys:
        raise ValueError("WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED")
    from .wire_pull_saved_export import _validate_attached_cover_rows
    rows = _validate_attached_cover_rows(
        physical, renders, cover_check.geometry,
        cover_joint=cut.overlay_joint,
        cover_thickness=proposal.spec.thickness,
        body_thickness=proposal.spec.thickness,
    )
    return proposal, renders, physical, rows

def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Preserve an existing admitted cut only if the new replay is identical.

    No new confirmation or changed physical CUTTING source is admitted here.
    Both the original saved source and the proposed edited source are verified
    by the normal v18 owner; only the two enclosing source hashes may change.
    """
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, _, _, _ = validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    raw = snapshot[KEY]
    key = RECORD if RECORD in raw else TAIL_RECORD
    row = deepcopy(raw[key])
    row["base_sha256"] = _digest(edited)
    row["check_record_sha256"] = edited[KEY]["head_tail_fastener_band_check"]["record_sha256"]
    row["record_sha256"] = _digest({name: value for name, value in row.items()
                                    if name != "record_sha256"})
    result = deepcopy(edited)
    result[KEY]["version"] = VERSION
    result[KEY][key] = row
    # Fresh physical replay checks exact joint and all original paired CUTTING
    # sources, not just the new self-consistent enclosing hashes.
    validate(result)
    return proposal, result
