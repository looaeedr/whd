"""CHECK-only combined cuts for two explicit bands on a saved v20 assembly."""
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

from ..assembly_geometry_primitives import triangle_bounds
from ..contracts import ResolvedManufacturingGeometry
from ..project_feature_codec import _decode
from .wire_pull_head_tail_fastener_cut import HeadTailFastenerBandCutCheck, _resolve_replayed_cut
from .wire_pull_head_tail_fastener_project import _confirm_replayed_cover
from .wire_pull_head_tail_flat_cover_project import (
    DUAL_RECORD, KEY, _dual_validate, _single_source_from_validated_dual,
)
from .wire_pull_saved_export import _read_project_file

_PREFIX = 'WIRE_PULL_DUAL_ENDCAP_FASTENER_CUT_'
_IDENTITIES = (('head', 'outer'), ('tail', 'outer'))
_BAND_FIELDS = {'band_id', 'band_polygon_uv', 'centerline_uv', 'overlay_joint'}


@dataclass(frozen=True)
class DualEndcapFastenerBandCutCheck:
    """Verified detached CUTTING result, never manufacturing admission."""

    source_sha256: str
    cuts: tuple[HeadTailFastenerBandCutCheck, HeadTailFastenerBandCutCheck]
    geometry: ResolvedManufacturingGeometry
    outside_bounds: tuple
    warning_code: str = _PREFIX + 'CHECK_ONLY'


def _bounds(parts):
    return triangle_bounds(tuple(triangle for part in parts for triangle in part.formed_world_triangles))


def resolve_saved(project_path, *, expected_source_sha256, bands):
    if (type(expected_source_sha256) is not str or len(expected_source_sha256) != 64
            or any(c not in '0123456789abcdef' for c in expected_source_sha256)):
        raise ValueError('WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED')
    path = Path(project_path).absolute()
    digest, snapshot = _read_project_file(path, expected_source_sha256)
    result = resolve_snapshot(snapshot, source_sha256=digest, bands=bands)
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
    return result


def resolve_snapshot(snapshot, *, source_sha256, bands):
    _, _, result = _resolve_snapshot_with_baseline(snapshot, source_sha256=source_sha256, bands=bands)
    return result


def _resolve_snapshot_with_baseline(snapshot, *, source_sha256, bands):
    if (type(bands) is not dict or set(bands) != set(_IDENTITIES)
            or any(type(band) is not dict or set(band) != _BAND_FIELDS for band in bands.values())):
        raise ValueError(_PREFIX + 'TWO_BANDS_REQUIRED')
    source = _decode(snapshot)
    base, proposal, check = _dual_validate(source)
    covers = source[KEY][DUAL_RECORD]["covers"]

    canonical = {}
    for single in check.cover_checks:
        side, face = single.identity
        overlays = tuple(j for j in check.geometry.joints
                         if j.subject_part == side + '_flat_cover' and j.target_part == side
                         and j.subject_region == 'inner' and j.target_region == face
                         and j.relation.value == 'OVERLAY')
        if len(overlays) != 1 or bands[single.identity]['overlay_joint'] != overlays[0].to_dict():
            raise ValueError(_PREFIX + 'OVERLAY_JOINT_SOURCE_REQUIRED')
        canonical[single.identity] = single, overlays[0]

    baseline = {part.part_key: part for part in check.geometry.parts}
    replacements = {}
    cuts = []
    for identity in _IDENTITIES:
        side = identity[0]
        single, joint = canonical[identity]
        v16 = _single_source_from_validated_dual(base, covers, identity)
        # Reuse the v20 replay's validated physical cover in the existing
        # band validator and common physical CUTTING owner.
        v17, band_check = _confirm_replayed_cover(
            v16, proposal, single, identity=identity, **bands[identity],
        )
        cut = _resolve_replayed_cut(v17, proposal, single, band_check)
        allowed = {side, side + '_flat_cover'}
        if (cut.identity != identity or cut.overlay_joint != joint
                or cut.geometry.joints != single.geometry.joints
                or tuple(p.part_key for p in cut.geometry.parts) != tuple(p.part_key for p in single.geometry.parts)):
            raise ValueError(_PREFIX + 'PHYSICAL_SOURCE_CHANGED')
        for part in cut.geometry.parts:
            if part.part_key in allowed:
                if part.part_key in replacements or part.mounting_faces != baseline[part.part_key].mounting_faces:
                    raise ValueError(_PREFIX + 'PHYSICAL_SOURCE_CHANGED')
                replacements[part.part_key] = part
            elif part != baseline[part.part_key]:
                raise ValueError(_PREFIX + 'UNRELATED_PART_CHANGED')
        if not allowed.issubset(replacements):
            raise ValueError(_PREFIX + 'PHYSICAL_SOURCE_CHANGED')
        cuts.append(cut)

    parts = tuple(replacements.get(p.part_key, p) for p in check.geometry.parts)
    head_y = _bounds((replacements['head_flat_cover'],))[1]
    tail_y = _bounds((replacements['tail_flat_cover'],))[1]
    if tail_y[1] >= head_y[0] or _bounds(parts) != check.outside_bounds:
        raise ValueError(_PREFIX + 'ASSEMBLY_BOUNDS_CHANGED')
    return proposal, check, DualEndcapFastenerBandCutCheck(
        source_sha256, tuple(cuts), replace(check.geometry, parts=parts), check.outside_bounds,
    )
