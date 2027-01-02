"""Source-only persistence for an operator-confirmed head/tail fastener CHECK.

The Project retains the existing v16 flat-cover source and adds only the
operator's explicit band inputs plus source/Joint fingerprints. Every Open
replays the v16 overlay and fixed-band CHECK; no mesh or CHECK drawing is
stored, and the source remains ineligible for formal DXF output.
"""
from copy import deepcopy
from ..assembly_joint import AssemblyJoint, AssemblyJointRelation
from ..project_feature_codec import _decode, _encode
from .wire_pull_head_tail_flat_cover_check import _IDENTITIES
from .wire_pull_head_tail_flat_cover_project import _digest, _require_current
from .wire_pull_head_tail_fastener_check import preview_snapshot
from .wire_pull_project import KEY, _strict_record

VERSION = 17
RECORD = "head_tail_fastener_band_check"
CHECK_ONLY = "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY"
_FIELDS = (
    "base_sha256", "identity", "overlay_joint_sha256", "form", "band_id",
    "band_polygon_uv", "centerline_uv", "record_sha256",
)


def _require_hash(value, code):
    if (type(value) is not str or len(value) != 64
            or any(character not in "0123456789abcdef" for character in value)):
        raise ValueError(code)
    return value


def _parse_identity(value):
    if (not isinstance(value, list) or len(value) != 2
            or any(type(item) is not str for item in value)):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_FACE_REQUIRED")
    identity = tuple(value)
    if identity not in _IDENTITIES:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_FACE_REQUIRED")
    return identity


def _base(snapshot):
    decoded = deepcopy(_decode(snapshot))
    _strict_record(decoded, ("model", KEY))
    raw = decoded[KEY]
    if (not isinstance(raw, dict)
            or type(raw.get("version")) is not int
            or raw["version"] != VERSION):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_PROJECT_REQUIRED")
    row = _strict_record(raw.pop(RECORD, None), _FIELDS)
    supplied_digest = _require_hash(
        row["record_sha256"], "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_RECORD_CHANGED",
    )
    if supplied_digest != _digest({key: value for key, value in row.items()
                                   if key != "record_sha256"}):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_RECORD_CHANGED")
    raw["version"] = 16
    base = {"model": decoded["model"], KEY: raw}
    from .wire_pull_head_tail_flat_cover_project import validate as validate_cover

    _normalized, proposal, cover_check = validate_cover(base)
    base_digest = _require_hash(
        row["base_sha256"], "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SOURCE_CHANGED",
    )
    if _digest(base) != base_digest:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SOURCE_CHANGED")
    return base, row, proposal, cover_check


def _validated_parameters(row, cover_check):
    identity = _parse_identity(row["identity"])
    if row["form"] != "explicit_fastener_band_check":
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_FORM_UNSUPPORTED")
    if type(row["band_id"]) is not str or not row["band_id"].strip():
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_ID_REQUIRED")
    from .wire_pull_head_tail_flat_cover_project import _digest as canonical_digest

    joints = tuple(
        joint for joint in cover_check.geometry.joints
        if (joint.subject_part == _IDENTITIES[identity][1]
            and joint.target_part == identity[0]
            and joint.subject_region == "inner"
            and joint.target_region == identity[1]
            and joint.relation == AssemblyJointRelation.OVERLAY)
    )
    if len(joints) != 1 or row["overlay_joint_sha256"] != canonical_digest(joints[0].to_dict()):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_OVERLAY_JOINT_CHANGED")
    _require_hash(
        row["overlay_joint_sha256"],
        "WIRE_PULL_HEAD_TAIL_FASTENER_BAND_OVERLAY_JOINT_CHANGED",
    )
    return identity, joints[0]


def validate(snapshot):
    """Return the v16 source and a freshly recomputed physical CHECK."""
    _strict_record(snapshot, ("model", KEY))
    base, row, proposal, cover_check = _base(snapshot)
    identity, joint = _validated_parameters(row, cover_check)
    check = preview_snapshot(
        base, identity=identity, band_id=row["band_id"],
        band_polygon_uv=row["band_polygon_uv"],
        centerline_uv=row["centerline_uv"], overlay_joint=joint,
    )
    if (check.source_sha256 != row["base_sha256"]
            or check.identity != identity
            or check.joint.to_dict() != joint.to_dict()
            or check.warning_code != CHECK_ONLY):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_REPLAY_CHANGED")
    return base, proposal, cover_check, check


def confirm(snapshot, *, expected_snapshot, identity, band_id,
            band_polygon_uv, centerline_uv, overlay_joint):
    """Persist explicit CHECK inputs after revalidating the source receipt."""
    _require_current(snapshot, expected_snapshot)
    decoded = _decode(snapshot)
    if (decoded.get(KEY, {}).get("version") != 16
            or not isinstance(identity, tuple) or identity not in _IDENTITIES):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_V16_SOURCE_REQUIRED")
    from .wire_pull_head_tail_flat_cover_project import validate as validate_cover

    _normalized, proposal, cover_check = validate_cover(decoded)
    result, _ = _confirm_replayed_cover(
        decoded, proposal, cover_check, identity=identity, band_id=band_id,
        band_polygon_uv=band_polygon_uv, centerline_uv=centerline_uv,
        overlay_joint=overlay_joint,
    )
    validate(result)
    return result


def _confirm_replayed_cover(decoded, proposal, cover_check, *, identity, band_id,
                            band_polygon_uv, centerline_uv, overlay_joint):
    """Use a v16 cover freshly replayed by the calling source owner."""
    if cover_check is None:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SOURCE_CHANGED")
    try:
        supplied_joint = (overlay_joint if isinstance(overlay_joint, AssemblyJoint)
                          else AssemblyJoint.from_dict(overlay_joint))
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_OVERLAY_JOINT_REQUIRED") from exc
    from .wire_pull_head_tail_flat_cover_project import _digest as canonical_digest

    joints = tuple(
        joint for joint in cover_check.geometry.joints
        if (joint.subject_part == _IDENTITIES[identity][1]
            and joint.target_part == identity[0]
            and joint.subject_region == "inner"
            and joint.target_region == identity[1]
            and joint.relation == AssemblyJointRelation.OVERLAY)
    )
    if len(joints) != 1 or supplied_joint.to_dict() != joints[0].to_dict():
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_OVERLAY_JOINT_CHANGED")
    from .wire_pull_head_tail_fastener_check import _preview_resolved

    check = _preview_resolved(
        None, _digest(decoded), proposal, decoded, cover_check.geometry, None,
        identity=identity, band_id=band_id,
        band_polygon_uv=band_polygon_uv, centerline_uv=centerline_uv,
        overlay_joint=joints[0], _replayed_cover=(proposal, cover_check),
    )
    row = {
        "base_sha256": _digest(decoded),
        "identity": list(identity),
        "overlay_joint_sha256": canonical_digest(joints[0].to_dict()),
        "form": "explicit_fastener_band_check",
        "band_id": check.band_id,
        "band_polygon_uv": [list(point) for point in check.band_polygon_uv],
        "centerline_uv": [list(point) for point in check.centerline_uv],
    }
    row["record_sha256"] = _digest(row)
    result = deepcopy(decoded)
    result[KEY]["version"] = VERSION
    result[KEY][RECORD] = row
    expected_identity, expected_joint = _validated_parameters(row, cover_check)
    if (check.identity != expected_identity or check.joint != expected_joint
            or check.source_sha256 != row["base_sha256"] or check.warning_code != CHECK_ONLY):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_REPLAY_CHANGED")
    return result, check


def withdraw_cover(snapshot, *, expected_snapshot, identity):
    """Remove a v17 CHECK with its host cover through the existing owner."""
    _require_current(snapshot, expected_snapshot)
    base, row, _proposal_value, _cover_check = _base(snapshot)
    saved_identity = _parse_identity(row["identity"])
    if identity != saved_identity:
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_FACE_REQUIRED")
    validate(snapshot)
    from .wire_pull_head_tail_flat_cover_project import edit as edit_cover
    return edit_cover(
        base, expected_snapshot=base, identity=identity, enabled=False,
    )

def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Replay the existing CHECK inputs through the same overlay/band owners."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, _, _, old_check = validate(snapshot)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    row = snapshot[KEY][RECORD]
    result = confirm(
        edited, expected_snapshot=edited, identity=old_check.identity,
        band_id=row["band_id"], band_polygon_uv=row["band_polygon_uv"],
        centerline_uv=row["centerline_uv"], overlay_joint=old_check.joint,
    )
    new = result[KEY][RECORD]
    if any(_encode(new[key]) != _encode(row[key]) for key in _FIELDS
           if key not in ("base_sha256", "record_sha256")):
        raise ValueError("WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SOURCE_CHANGED")
    return proposal, result
