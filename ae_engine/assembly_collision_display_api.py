# -*- coding: utf-8 -*-
"""Headless physical-assembly collision display audit, owned by the Engine.

This is fail-closed optional visual evidence, not relief/DXF/MFG approval.
"""
from __future__ import annotations

from .assembly_geometry import build_joint_world_geometry
from .assembly_all_parts_collision import audit_all_physical_part_pairs


def project_assembly_collision_display_audit(
    assembly_parts, finished_dimensions, sheet_thickness, *,
    visible_part_keys=None, visible_box_body_piece_keys=None,
    certified_relief_diagnostics=(),
):
    """Keep an integral body as one sheet; exclude multipart aggregate proxies."""
    assembly_parts = tuple(assembly_parts)
    geometry = build_joint_world_geometry(
        assembly_parts, finished_dimensions, sheet_thickness,
    )
    world_parts = geometry["world_triangles_by_part"]
    integral_body = any(
        part.part_key == "box_body" and not getattr(part.render_data, "pieces", None)
        for part in assembly_parts
    )
    selected = (
        {key for key in world_parts if integral_body or key != "box_body"}
        if visible_part_keys is None else
        {
            key for key in world_parts if (
                (key.startswith("box_body:") and "box_body" in visible_part_keys)
                or (key in visible_part_keys and (integral_body or key != "box_body"))
            )
        }
    )
    if visible_box_body_piece_keys is not None:
        selected = {
            key for key in selected
            if not key.startswith("box_body:")
            or key.startswith("box_body:divider:")
            or key in visible_box_body_piece_keys
        }
    return audit_all_physical_part_pairs(
        world_parts,
        visible_part_keys=selected,
        include_integral_box_body=integral_body,
        certified_relief_diagnostics=tuple(certified_relief_diagnostics or ()),
    )
