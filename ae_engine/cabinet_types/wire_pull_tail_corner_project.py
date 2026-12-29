"""Source-only committed tail rear-corner CHECK on the existing v1 authority."""
from copy import deepcopy
from math import isfinite

from .wire_pull_folded_cover_project import _digest
from .wire_pull_project import (
    KEY, _strict_record, normalize_wire_pull_project_snapshot,
    preview_tail_rear_corner_check, project_wire_pull_opening_controls,
)

VERSION = 36
_RECORD = "tail_rear_corner_check"
CHECK_ONLY = "WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY"


def _base(snapshot):
    _strict_record(snapshot, ("model", KEY))
    raw = deepcopy(snapshot[KEY])
    if (not isinstance(raw, dict) or type(raw.get("version")) is not int
            or raw.get("version") != VERSION):
        raise ValueError("WIRE_PULL_TAIL_REAR_CORNER_CHECK_SOURCE_REQUIRED")
    row = _strict_record(raw.pop(_RECORD, None), ("amount_t", "base_sha256"))
    raw["version"] = 1
    base = {"model": snapshot["model"], KEY: raw}
    canonical = normalize_wire_pull_project_snapshot(base)
    if canonical != base or row["base_sha256"] != _digest(canonical):
        raise ValueError("WIRE_PULL_TAIL_REAR_CORNER_CHECK_SOURCE_CHANGED")
    return canonical, row["amount_t"]


def confirm(snapshot, *, amount_t):
    if (isinstance(amount_t, bool) or not isinstance(amount_t, (int, float))
            or not isfinite(amount_t)):
        raise ValueError("WIRE_PULL_TAIL_REAR_CORNER_AMOUNT_REQUIRED")
    if snapshot.get(KEY, {}).get("version") == VERSION:
        base, saved_amount_t = _base(snapshot)
        # Reconfirm is an edit of an already valid CHECK, not a repair path
        # for an invalid persisted amount. Use the same replay as Open.
        preview_tail_rear_corner_check(base, amount_t=saved_amount_t)
    else:
        base = normalize_wire_pull_project_snapshot(snapshot)
        if base != snapshot or base[KEY]["version"] != 1:
            raise ValueError("WIRE_PULL_TAIL_REAR_CORNER_CHECK_SOURCE_REQUIRED")
    proposal, view = preview_tail_rear_corner_check(base, amount_t=float(amount_t))
    source = deepcopy(base)
    source[KEY].update(version=VERSION, **{_RECORD: {
        "amount_t": float(amount_t), "base_sha256": _digest(base),
    }})
    return source, proposal, view


def project_view(snapshot):
    base, amount_t = _base(snapshot)
    proposal, result = preview_tail_rear_corner_check(base, amount_t=amount_t)
    _, bounds = project_wire_pull_opening_controls(base)
    return proposal, result, bounds, amount_t


def withdraw(snapshot):
    base, amount_t = _base(snapshot)
    preview_tail_rear_corner_check(base, amount_t=amount_t)
    return base
