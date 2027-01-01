"""Source-only confirmation of the dual endcap paired cuts."""
from copy import deepcopy

from ..project_feature_codec import _decode
from . import wire_pull_dual_endcap_fastener_project as paired
from .wire_pull_dual_endcap_fastener_cut import _IDENTITIES, _resolve_snapshot_with_baseline
from .wire_pull_head_tail_flat_cover_project import KEY, _digest, _require_current
from .wire_pull_project import _strict_record

VERSION = 24
RECORD = 'head_tail_dual_fastener_manufacturing'
FORM = 'confirmed_dual_endcap_fastener_paired_cut_v1'
_PREFIX = 'WIRE_PULL_DUAL_ENDCAP_FASTENER_MANUFACTURING_'
CHANGED = _PREFIX + 'SOURCE_CHANGED'
COMPOSED_REQUIRED = _PREFIX + 'COMPOSED_DXF_REQUIRED'


def validate(snapshot):
    checked = deepcopy(_decode(snapshot))
    _strict_record(checked, ('model', KEY))
    raw = checked[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError(_PREFIX + 'PROJECT_REQUIRED')
    row = _strict_record(raw.pop(RECORD, None),
                         ('confirmed_check_sha256', 'identities', 'form', 'record_sha256'))
    raw['version'] = paired.VERSION
    if (row['identities'] != [list(i) for i in _IDENTITIES] or row['form'] != FORM
            or row['confirmed_check_sha256'] != _digest(checked)
            or row['record_sha256'] != _digest({k: v for k, v in row.items() if k != 'record_sha256'})):
        raise ValueError(CHANGED)
    dual, bands, digest = paired._base_and_bands(checked)
    proposal, before, cut = _resolve_snapshot_with_baseline(dual, source_sha256=digest, bands=bands)
    return checked, proposal, before, cut


def confirm(snapshot, *, expected_snapshot, identities, manufacturing_confirmed):
    _require_current(snapshot, expected_snapshot)
    if identities != _IDENTITIES:
        raise ValueError(_PREFIX + 'FACE_REQUIRED')
    if manufacturing_confirmed is not True:
        raise ValueError(_PREFIX + 'CONFIRMATION_REQUIRED')
    source = _decode(snapshot)
    raw = source.get(KEY) if type(source) is dict else None
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != paired.VERSION:
        raise ValueError(_PREFIX + 'CHECK_SOURCE_REQUIRED')
    row = {'confirmed_check_sha256': _digest(source),
           'identities': [list(i) for i in _IDENTITIES], 'form': FORM}
    result = deepcopy(source)
    result[KEY]['version'] = VERSION
    result[KEY][RECORD] = {**row, 'record_sha256': _digest(row)}
    saved_export_rows(result)
    return result


def withdraw(snapshot, *, expected_snapshot):
    _require_current(snapshot, expected_snapshot)
    return validate(snapshot)[0]


def saved_export_rows(snapshot):
    """Replay and qualify source-bound six physical rows through the common gate."""
    _, proposal, before, cut = validate(snapshot)
    return _validated_export_rows(proposal, before, cut)


def _validated_export_rows(proposal, before, cut):
    from .wire_pull_saved_export import _validate_attached_cover_rows

    physical = cut.geometry
    renders = tuple((p.part_key, p.render_data) for p in physical.parts)
    keys = ('box_body', 'head', 'tail', 'lid', 'head_flat_cover', 'tail_flat_cover')
    if (tuple(k for k, _ in renders) != keys
            or tuple(detail.identity for detail in cut.cuts) != _IDENTITIES
            or cut.outside_bounds != before.outside_bounds):
        raise ValueError(CHANGED)
    for part in physical.parts:
        original = before.geometry.part(part.part_key)
        old_ops = tuple(p for p in original.render_data.scene.primitives if p.layer != 'CHECK')
        new_ops = part.render_data.scene.primitives
        if (any(op not in new_ops for op in old_ops)
                or tuple(op for op in old_ops if op.layer != 'CUTTING')
                != tuple(op for op in new_ops if op.layer != 'CUTTING')
                or (part.part_key in ('box_body', 'lid') and part != original)):
            raise ValueError(CHANGED)
    thickness = proposal.spec.thickness
    head, tail = cut.cuts
    rows = _validate_attached_cover_rows(
        physical, renders, before.geometry,
        cover_joint=head.overlay_joint, cover_thickness=thickness, body_thickness=thickness,
        additional_covers=((tail.overlay_joint, thickness),),
    )
    return proposal, renders, physical, rows


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Keep an existing manufacturing receipt only for unchanged paired cuts."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    checked, prior_proposal, prior_baseline, prior_cut = validate(snapshot)
    _validated_export_rows(prior_proposal, prior_baseline, prior_cut)
    proposal, edited = propose_wire_pull_hole_defaults(
        checked, expected_snapshot=checked, defaults=defaults, anchor_faces=anchor_faces,
    )
    row = deepcopy(snapshot[KEY][RECORD])
    row["confirmed_check_sha256"] = _digest(edited)
    row["record_sha256"] = _digest({key: value for key, value in row.items()
                                    if key != "record_sha256"})
    result = deepcopy(edited)
    result[KEY]["version"] = VERSION
    result[KEY][RECORD] = row
    _, new_proposal, new_baseline, new_cut = validate(result)
    # Band identities, original joints and actual CUTTING pairs are authority,
    # not newly self-consistent enclosing hashes. Never confirm fresh cuts here.
    if (new_cut.outside_bounds != prior_cut.outside_bounds
            or new_cut.geometry.joints != prior_cut.geometry.joints
            or tuple((c.identity, c.band_id, c.overlay_joint, c.pairs,
                      c.host_removed_volume_mm3, c.cover_removed_volume_mm3)
                     for c in new_cut.cuts)
            != tuple((c.identity, c.band_id, c.overlay_joint, c.pairs,
                      c.host_removed_volume_mm3, c.cover_removed_volume_mm3)
                     for c in prior_cut.cuts)):
        raise ValueError(CHANGED)
    _validated_export_rows(new_proposal, new_baseline, new_cut)
    return proposal, result
