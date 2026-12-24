# -*- coding: utf-8 -*-
"""Canonical Receiving settings 2D inspection's source physical world meshes.

Only already-resolved Manufacturing/Assembly DTOs enter this API. World
placement, true multi-piece skins, EndCap mating and surface thickening belong
to Engine; GUI decides only role labels, visibility and canvas painting.
These triangles are read-only inspection data, not CUTTING/DXF certification.
"""
from __future__ import annotations

from dataclasses import dataclass

from .assembly_geometry import (
    build_joint_world_geometry,
    folded_mesh_from_polygon,
    place_assembly_triangles,
    place_box_body_structure_points,
    place_endcap_against_box_body,
    thicken_triangle_surface,
)
from .box_body_world_datum import resolve_box_body_formed_width_datum
from .operator_settings_transactions import normalize_operator_settings_boolean


def _contract_profile_rows(profile):
    """Use the original resolved physical fold segments without recomputation."""
    rows = []
    for seg in profile or ():
        row = {"len": float(getattr(seg, "length", 0.0))}
        angle = getattr(seg, "angle", None)
        if angle is not None:
            row["angle"] = float(angle)
        core = getattr(seg, "core", None)
        if core:
            row["core"] = str(core)
        key = getattr(seg, "phase6_key", None)
        if key:
            row["phase6_key"] = str(key)
        rows.append(row)
    return rows


def _structure_meshes(render_data, *, thickness):
    """Resolve original Box Body piece-local mid-surfaces in assembly position."""
    pieces = tuple(getattr(render_data, "pieces", ()) or ())
    if not pieces:
        return ()
    total_w = resolve_box_body_formed_width_datum(pieces)
    if total_w is None:
        return ()
    out = []
    for piece in pieces:
        data = piece.render_data
        x_profile = _contract_profile_rows(piece.fold_profile)
        minx, miny, maxx, maxy = map(float, data.material.bounds)
        y_profile = [{"len": maxy - miny}]
        local = folded_mesh_from_polygon(
            data.material, x_profile, y_profile,
            fold_guides=tuple(getattr(data, "fold_guides", ()) or ()),
        )
        transformed = [
            tuple(
                place_box_body_structure_points(
                    (point,), piece, total_w=total_w,
                    thickness=thickness, x_profile=x_profile,
                )[0]
                for point in tri
            )
            for tri in local
        ]
        out.append((piece, tuple(transformed)))
    return tuple(out)


def resolve_box_body_structure_mid_meshes(render_data, *, thickness):
    """Public Engine read-only physical Box Body mid-surface projection."""
    return _structure_meshes(render_data, thickness=thickness)


def _true_world_piece_meshes(part, *, dimensions, thickness):
    """Use canonical real-T world skins, never a reprojected preview substitute."""
    pieces = tuple(getattr(getattr(part, "render_data", None), "pieces", ()) or ())
    if not pieces:
        return ()
    if resolve_box_body_formed_width_datum(pieces) is None:
        return ()
    if str(getattr(part, "part_key", "")) != "box_body":
        raise ValueError("multi-piece world skins must originate in box_body")
    if dimensions is None or len(dimensions) != 3:
        raise ValueError("box_body true-world mesh requires assembled W/H/D")
    world = build_joint_world_geometry(
        (part,), tuple(float(value) for value in dimensions), float(thickness),
    )["world_triangles_by_part"]
    rows = []
    for piece in pieces:
        key = "box_body:" + str(getattr(piece, "role", "") or "")
        actual = tuple(world.get(key, ()) or ())
        if not actual:
            raise ValueError(f"missing physical mesh for {key}")
        rows.append((piece, actual))
    return tuple(rows)


def resolve_box_body_true_world_piece_meshes(part, *, dimensions, thickness):
    """Public Engine true-T world skins for an already-resolved Box Body.

    Uses the canonical joint world geometry and source piece identities.
    For preview stubs returns empty; for incomplete physical provenance
    fails closed. Does not create manufacturing authorization.
    """
    return _true_world_piece_meshes(
        part, dimensions=dimensions, thickness=thickness,
    )


@dataclass(frozen=True)
class AssembledEndcapWorldSkins:
    """Read-only actual world mid-surface and true-T sheet solid."""

    formed_surface: tuple
    solid_triangles: tuple


def resolve_assembled_endcap_world_skins(
    local_triangles, *, placement, box_body_world, thickness,
    offset=(0.0, 0.0, 0.0), preserve_core_origin=False,
    reference_triangles=None,
):
    """Canonical Head/Tail world mating, then true-thickness physical skins.

    Caller owns resolved material and operator intent; no UI state, fallback
    preview geometry, manufacturing certification, or policy is introduced.
    """
    # A saved operator flag must never be coerced with bool('false').
    preserve_core_origin = normalize_operator_settings_boolean(preserve_core_origin)
    mating_kwargs = {
        "sheet_thickness": thickness,
        "preserve_core_origin": preserve_core_origin,
    }
    # Keep the pre-existing callback invocation exactly unchanged when the
    # caller supplies no independent source reference. In particular, do
    # not forward an explicit None to legacy/Receiving mating adapters.
    if reference_triangles is not None:
        mating_kwargs["reference_triangles"] = reference_triangles
    surface = place_endcap_against_box_body(
        local_triangles, placement, box_body_world, offset,
        **mating_kwargs,
    )
    return AssembledEndcapWorldSkins(
        formed_surface=tuple(surface),
        solid_triangles=tuple(thicken_triangle_surface(surface, thickness)),
    )



def place_prethickened_endcap_world_skins(
    local_solid_triangles, *, placement, box_body_world,
    offset=(0.0, 0.0, 0.0), preserve_core_origin=False,
):
    """Place already-T-thick CHECK EndCap by the native Box Body mating plane.

    Unlike mid-surfaces, local z=0 is the INSIDE skin and local z=-T is
    its existing OUTSIDE skin. Never translate by T/2, thicken again,
    recenter thickness, reflect Tail Y, or move the independent offset.
    This fold-order CHECK is not manufacturing or mating certification.

    The native world map swaps local y/z (determinant -1). Reverse EACH
    triangle exactly once to preserve the original closed shell winding.
    """
    preserve_core_origin=normalize_operator_settings_boolean(preserve_core_origin)
    if str(placement).lower() not in ("top","head","bottom","tail"):
        raise ValueError("TAIL_V_PRETHICKENED_NATIVE_PLACEMENT_REQUIRED")
    if not box_body_world:
        raise ValueError("TAIL_V_PRETHICKENED_BOX_BODY_WORLD_REQUIRED")
    local=tuple(tuple(tri[:3]) for tri in (local_solid_triangles or ()))
    if not local:
        raise ValueError("TAIL_V_PRETHICKENED_SOURCE_MESH_REQUIRED")
    # Existing EndCap Engine owns XY datum, in-plane orientation and offset.
    # sheet_thickness=0 is deliberate: a T-solid is ALREADY an outside skin
    # at z=-T, not a zero-thickness mid-surface needing -T/2.
    placed=place_endcap_against_box_body(
        local,placement,box_body_world,offset,
        sheet_thickness=0.0,preserve_core_origin=preserve_core_origin,
    )
    return tuple((tri[0],tri[2],tri[1]) for tri in placed)


def place_operator_tail_lower_v_world_skins(
    render_data, *, placement, box_body_world, box_body_part,
    dimensions, thickness, offset=(0., 0., 0.), preserve_core_origin=False,
):
    """Place the nominal V view by the actual integral D-W-D rear inside skin.

    Only the already-resolved INSERT/OVERLAY tail preview gets this datum
    correction. Other assembly sources retain their existing CHECK placement;
    nothing here grants physical or manufacturing qualification.
    """
    from .operator_tail_lower_v import tail_lower_v_preview_mesh
    from .assembly_geometry import _has_integral_dwd_fold_owner
    from .assembly_geometry_primitives import triangle_bounds
    from .assembly_geometry_folded_mesh import _segment_value
    from .sheetmetal_geometry_core import GeometryError

    local = tail_lower_v_preview_mesh(render_data)
    base = place_prethickened_endcap_world_skins(
        local, placement=placement, box_body_world=box_body_world,
        offset=offset, preserve_core_origin=preserve_core_origin,
    )
    meta = render_data.metadata or {}
    if (str(placement).lower() not in ("bottom", "tail")
            or normalize_operator_settings_boolean(preserve_core_origin)
            or meta.get("tail_lower_v_nominal_upper_retention_status") != "SAME_SHEET_NOMINAL_SHARP_UNION_ONLY"
            or meta.get("tail_lower_v_nominal_mating_edges") != (
                ("TOP", "OVERLAY"), ("BOTTOM", "INSERT"),
                ("LEFT", "INSERT"), ("RIGHT", "INSERT"),
            )
            or not _has_integral_dwd_fold_owner(box_body_part)):
        return base
    t = float(thickness)
    if t != float(meta.get("tail_lower_v_physical_t", 0.)):
        raise GeometryError("封尾 V 預覽板厚與箱身來源不一致")
    # Select the original *W core* UV interval, not an arbitrary extreme
    # surface on a folded return. The canonical owner supplies both skins.
    limits = [0.]
    profile = tuple(box_body_part.x_profile)
    core, = (i for i, seg in enumerate(profile) if _segment_value(seg, "core", "") == "W")
    for seg in profile:
        limits.append(limits[-1] + float(_segment_value(seg, "len", 0.)))
    world = build_joint_world_geometry((box_body_part,), dimensions, t)
    skins = tuple(world["mapped_skin_triangles_by_part"].get("box_body", ()))
    if not skins or len(skins) % 2:
        raise GeometryError("箱身背面缺少實體內外皮來源")
    tol = 1e-7
    rear_planes = []
    for inner, outer in zip(skins[::2], skins[1::2]):
        if inner.side != -1 or outer.side != 1 or inner.flat != outer.flat:
            raise GeometryError("箱身背面內外皮來源不一致")
        u = sum(float(q[0]) for q in inner.flat) / 3.
        if not limits[core] < u < limits[core + 1]:
            continue
        delta = tuple(tuple(float(b[k])-float(a[k]) for k in range(3))
                      for a,b in zip(inner.world, outer.world))
        if any(max(abs(x-y) for x,y in zip(p,(0.,0.,-t))) > tol for p in delta):
            raise GeometryError("箱身 W 主板背面方向與嵌入基準不符")
        rear_planes.extend(float(p[2]) for p in inner.world)
    if not rear_planes or max(rear_planes) - min(rear_planes) > tol:
        raise GeometryError("箱身 W 主板背面內皮基準不唯一")
    body = triangle_bounds(world["world_triangles_by_part"]["box_body"])
    prior = triangle_bounds(box_body_world)
    placed = triangle_bounds(base)
    if any(abs(a-b) > tol for a,b in zip(body[1], prior[1])):
        raise GeometryError("箱身目前裝配高度與背面來源不一致")
    dx, dy, dz = (float(v) for v in offset)
    # Preserve the existing operator offset. Only correct the un-offset
    # placement's true rear contact; front OVERLAY must also meet the true
    # outside face. No arbitrary shift or stretch to mask an overlap.
    shift = rear_planes[0] - (placed[2][0] - dz)
    if abs(placed[2][1] - dz + shift - body[2][1]) > tol:
        raise GeometryError("封尾嵌入背面與前框貼外基準不一致")
    return place_prethickened_endcap_world_skins(
        local, placement=placement, box_body_world=box_body_world,
        offset=(dx,dy,dz+shift), preserve_core_origin=preserve_core_origin,
    )


def resolve_receiving_settings_assembly_world_meshes(
    assembly_parts, *, finished_dimensions, thickness,
    preserve_endcap_core_origin=False,
):
    """Physical (source role, part key, world triangles) for Receiving 2D view.

    All transforms use existing canonical Engine primitives. No Tk, Phase6,
    user-viewport state, manufacturing permission or fallback rules live here.
    """
    # Validate before any physical world geometry is constructed, even when
    # a saved source has no endcap or an empty assembly.
    preserve_endcap_core_origin = normalize_operator_settings_boolean(
        preserve_endcap_core_origin
    )
    box_body_world = None
    box_body_part = None
    rows = []
    for part in tuple(assembly_parts or ()):
        data = part.render_data
        pieces = tuple(getattr(data, "pieces", ()) or ())
        physical_world = ()
        pre_thick = None
        if pieces:
            meshes = resolve_box_body_structure_mid_meshes(data, thickness=thickness)
            physical_world = resolve_box_body_true_world_piece_meshes(
                part, dimensions=finished_dimensions, thickness=thickness,
            )
            local = [triangle for _piece, mesh in meshes for triangle in mesh]
        else:
            meshes = ()
            from .operator_tail_lower_v import tail_lower_v_preview_mesh
            pre_thick=(
                tail_lower_v_preview_mesh(data)
                if str(getattr(part,"part_key",""))=="tail" else None
            )
            local=(
                pre_thick if pre_thick is not None
                else folded_mesh_from_polygon(
                    data.material, tuple(dict(x) for x in part.x_profile),
                    tuple(dict(y) for y in part.y_profile),
                    fold_guides=tuple(getattr(data, "fold_guides", ()) or ()),
                )
            )
        placement = str(getattr(part, "placement", "offset") or "offset")
        offset = getattr(part, "offset", (0, 0, 0))
        if pre_thick is not None and placement in {"top", "head", "bottom", "tail"}:
            placed=place_operator_tail_lower_v_world_skins(
                data, placement=placement, box_body_world=box_body_world,
                box_body_part=box_body_part, dimensions=finished_dimensions,
                thickness=thickness, offset=offset,
                preserve_core_origin=preserve_endcap_core_origin,
            )
        elif placement in {"top", "head", "bottom", "tail"} and box_body_world:
            placed = resolve_assembled_endcap_world_skins(
                local, placement=placement, box_body_world=box_body_world,
                thickness=thickness, offset=offset,
                preserve_core_origin=preserve_endcap_core_origin,
            ).solid_triangles
        else:
            placed = place_assembly_triangles(
                local, placement, finished_dimensions, offset,
            )
        if str(part.part_key) == "box_body":
            box_body_world = tuple(placed)
            box_body_part = part
        if not placed:
            continue
        if not pieces:
            rows.append((str(part.part_key), str(part.part_key), tuple(placed)))
            continue
        cursor = 0
        actual_by_role = {
            str(piece.role): world_mesh for piece, world_mesh in physical_world
        }
        for piece, piece_mesh in meshes:
            count = len(piece_mesh)
            world_piece = tuple(
                actual_by_role.get(str(piece.role), ())
                or placed[cursor:cursor + count]
            )
            cursor += count
            if world_piece:
                rows.append((str(piece.role), str(piece.key), world_piece))
    return tuple(rows)


def project_receiving_settings_physical_drawings(assembly_parts):
    """Return source-owned (role, stable key, DrawingScene) without flattening.

    The Receiving settings inspection sink must not infer physical multipart
    identity from GUI roles. Preserve every source part's native render data:
    these are not world meshes or approved manufacturing export requests.
    """
    rows = []
    for part in tuple(assembly_parts or ()):
        pieces = tuple(getattr(part.render_data, "pieces", ()) or ())
        if pieces:
            for piece in pieces:
                rows.append((str(piece.role), str(piece.key), piece.render_data))
        else:
            key = str(part.part_key)
            rows.append((key, key, part.render_data))
    return tuple(rows)
