"""Source-only two-band CHECK on an already saved v20 assembly."""
from copy import deepcopy

from ..project_feature_codec import _decode, _encode
from .wire_pull_dual_endcap_fastener_cut import _IDENTITIES, resolve_snapshot
from .wire_pull_head_tail_flat_cover_project import KEY, _digest, _require_current
from .wire_pull_project import _strict_record

VERSION = 23
RECORD = 'head_tail_dual_fastener_check'
BLOCKER = 'WIRE_PULL_DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY'
_PREFIX = 'WIRE_PULL_DUAL_ENDCAP_FASTENER_PROJECT_'
_FORM = 'dual_explicit_fastener_band_check'
_FIELDS = ('base_sha256', 'form', 'bands', 'record_sha256')
_BAND_ROW_FIELDS = ('identity', 'band_id', 'band_polygon_uv', 'centerline_uv', 'overlay_joint')


def _base_and_bands(snapshot):
    decoded = deepcopy(_decode(snapshot))
    _strict_record(decoded, ('model', KEY))
    raw = decoded[KEY]
    if type(raw) is not dict or type(raw.get('version')) is not int or raw['version'] != VERSION:
        raise ValueError(_PREFIX + 'PROJECT_REQUIRED')
    record = _strict_record(raw.pop(RECORD, None), _FIELDS)
    if (record['form'] != _FORM
            or record['record_sha256'] != _digest({k:v for k,v in record.items() if k != 'record_sha256'})):
        raise ValueError(_PREFIX + 'RECORD_CHANGED')
    raw['version'] = 20
    base = {'model':decoded['model'], KEY:raw}
    if record['base_sha256'] != _digest(base):
        raise ValueError(_PREFIX + 'SOURCE_CHANGED')
    rows = record['bands']
    if type(rows) is not list or len(rows) != len(_IDENTITIES):
        raise ValueError(_PREFIX + 'TWO_BANDS_REQUIRED')
    bands = {}
    for identity, row in zip(_IDENTITIES, rows):
        _strict_record(row, _BAND_ROW_FIELDS)
        if row['identity'] != list(identity):
            raise ValueError(_PREFIX + 'FACE_REQUIRED')
        bands[identity] = {k:v for k,v in row.items() if k != 'identity'}
    return base, bands, record['base_sha256']


def validate(snapshot):
    base, bands, digest = _base_and_bands(snapshot)
    return base, resolve_snapshot(base, source_sha256=digest, bands=bands)


def confirm(snapshot, *, expected_snapshot, bands):
    _require_current(snapshot, expected_snapshot)
    base = deepcopy(_decode(snapshot))
    digest = _digest(base)
    resolve_snapshot(base, source_sha256=digest, bands=bands)
    record = {'base_sha256': digest, 'form': _FORM, 'bands': [
        dict(_encode(deepcopy(bands[identity])),identity=list(identity))
        for identity in _IDENTITIES
    ]}
    record['record_sha256'] = _digest(record)
    base[KEY]['version'] = VERSION
    base[KEY][RECORD] = record
    return base


def withdraw(snapshot, *, expected_snapshot):
    _require_current(snapshot, expected_snapshot)
    base, _ = validate(snapshot)
    return base


def replay_hole_defaults(snapshot, *, defaults, anchor_faces):
    """Keep the original two band requests CHECK-only during default edits."""
    from .wire_pull_project import propose_wire_pull_hole_defaults

    base, bands, digest = _base_and_bands(snapshot)
    resolve_snapshot(base, source_sha256=digest, bands=bands)
    proposal, edited = propose_wire_pull_hole_defaults(
        base, expected_snapshot=base, defaults=defaults, anchor_faces=anchor_faces,
    )
    result = confirm(edited, expected_snapshot=edited, bands=bands)
    old_row, new_row = snapshot[KEY][RECORD], result[KEY][RECORD]
    if any(_encode(old_row[key]) != _encode(new_row[key]) for key in _FIELDS
           if key not in ("base_sha256", "record_sha256")):
        raise ValueError(_PREFIX + "SOURCE_CHANGED")
    return proposal, result
