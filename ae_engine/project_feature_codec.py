# -*- coding: utf-8 -*-
"""Engine-owned persisted Phase6 Feature/Vec2 JSON compatibility codec.

This is a move-only transfer of the existing .p6fold wire representation.
The GUI remains the filesystem and file-dialog client; it never resolves
physical Hole/Feature types or manufacturing source from serialized JSON.
"""
from __future__ import annotations

from dataclasses import fields, is_dataclass
from enum import Enum
from math import isfinite

from .sheetmetal_features import (
    CircleFeature, RectFeature, ProfileFeature, FeatureAnchor,
)
from .sheetmetal_geometry import Vec2


def _encode(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Vec2):
        # A saved authored position must be readable as the same physical
        # position. The read path already rejects boolean, missing, nonfinite
        # and overflowing coordinates; reject them before writing as well.
        return {
            "__phase6_type__": "Vec2",
            "x": _finite_saved_coordinate(value.x),
            "y": _finite_saved_coordinate(value.y),
        }
    if isinstance(value, (CircleFeature, RectFeature, ProfileFeature)):
        _as_vec2(value.offset)
        if isinstance(value, CircleFeature):
            _finite_saved_feature_dimension(value.diameter, field="diameter")
        elif isinstance(value, RectFeature):
            _finite_saved_feature_dimension(value.width, field="width")
            _finite_saved_feature_dimension(value.height, field="height")
        else:
            for point in value.points:
                _as_vec2(point)
            for _layer, points, closed in value.layered_profiles:
                for point in points:
                    _as_vec2(point)
                _saved_profile_closed_flag(closed)
        row = {"__phase6_type__": type(value).__name__}
        for field in fields(value):
            row[field.name] = _encode(getattr(value, field.name))
        return row
    if is_dataclass(value):
        return {field.name: _encode(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {str(k): _encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_encode(v) for v in value]
    return repr(value)


def _finite_saved_coordinate(value):
    """A persisted physical coordinate cannot be boolean or nonfinite.

    Legacy numeric strings are supported, but missing coordinates are not
    invented. An absent Feature.offset has its own explicit (0, 0) default.
    """
    if isinstance(value, bool):
        raise ValueError("invalid Vec2 physical coordinate")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid Vec2 physical coordinate") from exc
    if not isfinite(number):
        raise ValueError("invalid Vec2 physical coordinate")
    return number


def _as_vec2(value):
    if isinstance(value, Vec2):
        _finite_saved_coordinate(value.x)
        _finite_saved_coordinate(value.y)
        return value
    if isinstance(value, dict):
        if "x" not in value or "y" not in value:
            raise ValueError("invalid Vec2 physical coordinate source")
        return Vec2(
            _finite_saved_coordinate(value["x"]),
            _finite_saved_coordinate(value["y"]),
        )
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return Vec2(
            _finite_saved_coordinate(value[0]),
            _finite_saved_coordinate(value[1]),
        )
    raise ValueError(f"invalid Vec2 value: {value!r}")


def _finite_saved_feature_dimension(value, *, field):
    """Physical saved-hole sizes must not use bool -> 1 mm or nonfinite T."""
    if isinstance(value, bool):
        raise ValueError(f"invalid saved Feature dimension: {field}")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"invalid saved Feature dimension: {field}") from exc
    if not isfinite(number):
        raise ValueError(f"invalid saved Feature dimension: {field}")
    return number


def _saved_profile_closed_flag(raw):
    """Respect a real persisted boolean; never interpret 'false' as True."""
    if type(raw) is bool:
        return raw
    # Older profile payloads may have serialized boolean as the JSON 0/1
    # numbers. Preserve these two exact values, never arbitrary truthiness.
    if type(raw) in (int, float) and raw in (0, 1):
        return bool(raw)
    raise ValueError("invalid saved Profile closed flag")


def _decode_feature(type_name, row):
    data = {k: _decode(v) for k, v in row.items() if k != "__phase6_type__"}
    data["anchor"] = FeatureAnchor(data.get("anchor", FeatureAnchor.PANEL_CENTER.value))
    data["offset"] = _as_vec2(data.get("offset", {"x": 0.0, "y": 0.0}))
    data["source_params"] = tuple(tuple(v) for v in data.get("source_params", ()) or ())
    # #3413: JSON lists must round-trip to one immutable group identity with
    # stable per-member local-mm offsets, not list-valued source fragments.
    # Legacy V1 line source_params remain bit-for-bit compatible.
    if data.get("source_type") == "WHD_MANUAL_MARKING_GROUP_V1":
        data["source_params"] = tuple(
            (key, tuple(tuple(item) for item in value) if key == "members" else value)
            for key, value in data["source_params"]
        )
    if type_name == "CircleFeature":
        if "diameter" in data:
            data["diameter"] = _finite_saved_feature_dimension(data["diameter"], field="diameter")
        return CircleFeature(**data)
    if type_name == "RectFeature":
        for field in ("width", "height"):
            if field in data:
                data[field] = _finite_saved_feature_dimension(data[field], field=field)
        return RectFeature(**data)
    if type_name == "ProfileFeature":
        data["points"] = tuple(_as_vec2(v) for v in data.get("points", ()) or ())
        layered = []
        for item in data.get("layered_profiles", ()) or ():
            layer, points, closed = item
            layered.append((
                str(layer), tuple(_as_vec2(v) for v in points),
                _saved_profile_closed_flag(closed),
            ))
        data["layered_profiles"] = tuple(layered)
        return ProfileFeature(**data)
    raise ValueError(f"unsupported feature type: {type_name}")


def _decode(value):
    if isinstance(value, list):
        return [_decode(v) for v in value]
    if not isinstance(value, dict):
        return value
    type_name = value.get("__phase6_type__")
    if type_name == "Vec2":
        return _as_vec2(value)
    if type_name in {"CircleFeature", "RectFeature", "ProfileFeature"}:
        return _decode_feature(type_name, value)
    return {str(k): _decode(v) for k, v in value.items()}



def restore_quantity_feature_from_manufacturing_transport(value):
    """Decode only allowlisted Hole Editor features frozen by Engine requests."""
    if isinstance(value, (CircleFeature, RectFeature, ProfileFeature)):
        return value
    if not isinstance(value, dict):
        return value
    names = {
        "ae_engine.sheetmetal_feature_core.CircleFeature": "CircleFeature",
        "ae_engine.sheetmetal_feature_core.RectFeature": "RectFeature",
        "ae_engine.sheetmetal_feature_core.ProfileFeature": "ProfileFeature",
    }
    kind = value.get("__dataclass_type__")
    if not isinstance(kind, str) or kind not in names:
        return value
    payload = {k: v for k, v in value.items() if k != "__dataclass_type__"}
    if "__phase6_type__" in payload:
        raise ValueError("QUANTITY_FEATURE_TRANSPORT_TYPE_CONFLICT")
    return _decode_feature(names[kind], payload)
