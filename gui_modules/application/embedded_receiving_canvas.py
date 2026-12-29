"""Read-only adapter of the exact native Receiving assembly frame.

Do not solve geometry, infer a Bay, or use a saved file as proof of which
Receiving view the operator has selected. Unsupported views stay native.
"""
from __future__ import annotations

from math import isfinite
from numbers import Real
from typing import NamedTuple
import json


class ReceivingEmbeddedRow(NamedTuple):
    id: str
    label: str
    scene: object | None
    triangles: tuple
    selectable: bool


def _stable_key(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _scope(value):
    return (isinstance(value, tuple) and len(value) == 2
            and all(_stable_key(item) for item in value))


def _stable_id(identity, kind, key):
    # JSON array encoding retains delimiters and Unicode without collisions.
    # This is a browser view ID only, not an Engine or export part identity.
    return json.dumps((*identity, kind, key), ensure_ascii=True, separators=(",", ":"))


def _mesh(value):
    if (not isinstance(value, tuple) or not value
            or any(not isinstance(tri, (tuple, list)) or len(tri) != 3
                   or any(not isinstance(point, (tuple, list)) or len(point) != 3
                          or any(isinstance(coord, bool) or not isinstance(coord, Real)
                                 or not isfinite(coord) for coord in point)
                          for point in tri) for tri in value)):
        raise ValueError("RECEIVING_EMBEDDED_WORLD_MESH_REQUIRED")
    return value


def _visible_expected_parts(data):
    parts = getattr(data, "assembly_parts", ())
    visible = getattr(data, "visible_part_keys", None)
    pieces_visible = getattr(data, "visible_box_body_piece_keys", None)
    rows = {}
    for part in parts:
        key = getattr(part, "part_key", None)
        if not _stable_key(key):
            raise ValueError("RECEIVING_EMBEDDED_PART_ID_REQUIRED")
        if visible is not None and key not in visible:
            continue
        render = getattr(part, "render_data", None)
        pieces = tuple(getattr(render, "pieces", ()) or ())
        if pieces:
            if key != "box_body":
                raise ValueError("RECEIVING_EMBEDDED_MULTIPART_UNSUPPORTED")
            sources = []
            for piece in pieces:
                role = getattr(piece, "role", None)
                if not _stable_key(role):
                    raise ValueError("RECEIVING_EMBEDDED_PART_ID_REQUIRED")
                piece_key = f"box_body:{role}"
                if pieces_visible is None or piece_key in pieces_visible:
                    sources.append((piece_key, getattr(piece, "render_data", None)))
        else:
            sources = ((key, render),)
        for native_key, source in sources:
            scene = getattr(source, "scene", None)
            if (native_key in rows or not scene
                    or not getattr(scene, "primitives", ())):
                raise ValueError("RECEIVING_EMBEDDED_DRAWING_SOURCE_REQUIRED")
            rows[native_key] = scene
    if not rows:
        raise ValueError("RECEIVING_EMBEDDED_VISIBLE_PARTS_REQUIRED")
    return rows


def _visible_expected_aux(data):
    expected = {}
    ears = getattr(data, "formed_fixing_plate_skins", ())
    pads = getattr(data, "formed_nfb_pad_skins", ())
    visible_ears = ears if getattr(data, "show_fixing_plate_mesh", True) else ()
    for role, skins in (("EAR", visible_ears), ("PAD", pads)):
        for skin in skins:
            key = getattr(skin, "part_id", None)
            if not _stable_key(key) or (role, key) in expected:
                raise ValueError("RECEIVING_EMBEDDED_AUX_ID_REQUIRED")
            expected[(role, key)] = True
    return expected


def receiving_embedded_rows(
    frame, *, request, expected_identity, current_identity,
    expected_source_token, current_source_token, native_display_identity=None,
):
    """Return source refs for one currently rendered, committed Receiving Bay.

    The caller supplies captured/current committed source tokens, including
    load epoch, and its verified active Bay identity. It must discard any
    open browser view when they change. The returned DrawingScenes and mesh
    tuple objects are identical to the ones the native renderer published.
    """
    request_scope = getattr(request, "receiving_collision_identity", None)
    # Ordinary Main carries no collision/request scope. The renderer host
    # supplies the display-only runtime scope captured with this exact frame.
    if native_display_identity is not None and request_scope is not None:
        raise ValueError("RECEIVING_EMBEDDED_SCOPE_UNVERIFIED")
    scope = request_scope if native_display_identity is None else native_display_identity
    if (not _scope(expected_identity) or not _scope(current_identity)
            or expected_identity != current_identity
            or scope != current_identity
            or expected_source_token is None or current_source_token is None
            or expected_source_token != current_source_token):
        raise ValueError("RECEIVING_EMBEDDED_SCOPE_UNVERIFIED")
    if (getattr(request, "part_key", None) != "assembly"
            or not isinstance(frame, tuple) or len(frame) != 3 or frame[0] is not request):
        raise ValueError("RECEIVING_EMBEDDED_NATIVE_FRAME_STALE")
    data = getattr(request, "render_data", None)
    # The native renderer reads collision certification receipts only in
    # explicit interference mode, already blocked below. They are not a
    # visible overlay in a normal assembly view and stay with the native path.
    if (data is None or any(getattr(data, name, None) for name in (
            "show_interference", "ignore_fixed_corner_relief", "warnings",
            "joint_diagnostics",
            "selected_joint_id", "owner_marking_views",
    )) or not getattr(request, "show_operator_marking", True)):
        raise ValueError("RECEIVING_EMBEDDED_NATIVE_OVERLAY_REQUIRED")

    expected = _visible_expected_parts(data)
    auxiliaries = _visible_expected_aux(data)
    rows = []
    seen = set()
    for key, scene, mesh in frame[1]:
        if not _stable_key(key) or key in seen or expected.get(key) is not scene:
            raise ValueError("RECEIVING_EMBEDDED_DRAWING_SOURCE_REQUIRED")
        native_mesh = _mesh(mesh)
        seen.add(key)
        rows.append(ReceivingEmbeddedRow(
            _stable_id(current_identity, "part", key), key, scene, native_mesh, True,
        ))
    if seen != set(expected):
        raise ValueError("RECEIVING_EMBEDDED_VISIBLE_PARTS_INCOMPLETE")

    seen_aux = set()
    for key, role, mesh in frame[2]:
        if (not _stable_key(key) or role not in ("EAR", "PAD")
                or (role, key) in seen_aux or (role, key) not in auxiliaries):
            raise ValueError("RECEIVING_EMBEDDED_AUX_ID_REQUIRED")
        seen_aux.add((role, key))
        rows.append(ReceivingEmbeddedRow(
            _stable_id(current_identity, role, key),
            ("固定片 " if role == "EAR" else "墊高片 ") + key,
            None, _mesh(mesh), False,
        ))
    if seen_aux != set(auxiliaries):
        raise ValueError("RECEIVING_EMBEDDED_AUX_INCOMPLETE")
    return tuple(rows)
