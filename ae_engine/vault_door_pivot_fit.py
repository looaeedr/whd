# -*- coding: utf-8 -*-
"""Vault Door pivot-fit candidate from explicit formed-outside assembly sources.

The result is a geometry candidate, never a certified manufacturing result.
It must not be substituted for PartSpec/FinalScene or permission to export DXF.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

from .sheetmetal_part_adapters import calculate_door_finished_size


@dataclass(frozen=True)
class VaultPivotHoleCenter:
    x: float
    y: float
    z: float


@dataclass(frozen=True)
class VaultDoorPivotCandidate:
    status: str
    manufacturing_authorized: bool
    finished_door_width: float
    finished_door_height: float
    door_front_world_z: float
    door_mid_world_z: float
    pin_axis_x: float
    pin_axis_z: float
    upper_door_hole_world: VaultPivotHoleCenter
    lower_door_hole_world: VaultPivotHoleCenter
    head_hole_world: VaultPivotHoleCenter
    tail_hole_world: VaultPivotHoleCenter
    upper_door_hole_flat: tuple[float, float]
    lower_door_hole_flat: tuple[float, float]
    upper_effective_diameter: float
    upper_pin_radial_clearance: float
    lower_pin_radial_clearance: float
    cap_pin_radial_clearance: float


def _positive(raw: object, label: str) -> float:
    if isinstance(raw, bool):
        raise ValueError(f"VAULT_PIVOT_INVALID_{label.upper()}")
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"VAULT_PIVOT_INVALID_{label.upper()}") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"VAULT_PIVOT_INVALID_{label.upper()}")
    return value


def _world_hole(raw: Sequence[float], label: str) -> VaultPivotHoleCenter:
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        raise ValueError(f"VAULT_PIVOT_{label.upper()}_WORLD_HOLE_REQUIRED")
    values = []
    for value in raw:
        if isinstance(value, bool):
            raise ValueError(f"VAULT_PIVOT_{label.upper()}_WORLD_HOLE_INVALID")
        try:
            number = float(value)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"VAULT_PIVOT_{label.upper()}_WORLD_HOLE_INVALID") from exc
        if not math.isfinite(number):
            raise ValueError(f"VAULT_PIVOT_{label.upper()}_WORLD_HOLE_INVALID")
        values.append(number)
    return VaultPivotHoleCenter(*values)


def project_vault_door_pivot_candidate(
    *,
    cabinet_width: float,
    cabinet_height: float,
    cabinet_depth: float,
    sheet_thickness: float,
    frame_width: float,
    gap_left: float,
    gap_right: float,
    gap_top: float,
    gap_bottom: float,
    door_fold_left: float,
    door_fold_right: float,
    door_fold_top: float,
    door_fold_bottom: float,
    head_hole_world: Sequence[float],
    tail_hole_world: Sequence[float],
    hinge_plate_thickness: float = 2.0,
    upper_hole_diameter: float = 8.5,
    lower_hole_diameter: float = 6.4,
    cap_hole_diameter: float = 6.4,
    pin_diameter: float = 6.0,
    hinge_plate_side: str = "inner",
    front_world_z: float | None = None,
    actual_upper_hole_world: Sequence[float] | None = None,
    actual_lower_hole_world: Sequence[float] | None = None,
) -> VaultDoorPivotCandidate:
    """Compute *candidate* hole positions with the real unequal-diameter joint.

    World axes: X right, Y up, Z front; cabinet center is (0, 0, 0).
    Door front is flush with box front (+D/2); inward folds go toward -Z.
    'inner' states the 2-mm plate occupies the -Z side of the upper
    circular hole cross-section. Thus the pin is shifted +Tplate/2 from
    upper Ø8.5 hole center; this is NOT a coaxial large-hole constraint.

    Head/Tail input holes must be independently resolved WORLD centers from
    the actual assembly; the old baseline holes alone are not certification.
    The resulting positions are diagnostic only until physical pin/plate
    engagement and collision plus true FinalScene/DXF reopen are verified.
    """
    w = _positive(cabinet_width, "cabinet_width")
    h = _positive(cabinet_height, "cabinet_height")
    d = _positive(cabinet_depth, "cabinet_depth")
    t = _positive(sheet_thickness, "sheet_thickness")
    fw = _positive(frame_width, "frame_width")
    gaps = tuple(_positive(v, f"gap_{i}") for i, v in enumerate((gap_left, gap_right, gap_top, gap_bottom)))
    folds = tuple(_positive(v, f"fold_{i}") for i, v in enumerate((door_fold_left, door_fold_right, door_fold_top, door_fold_bottom)))
    plate = _positive(hinge_plate_thickness, "hinge_plate_thickness")
    upper_d = _positive(upper_hole_diameter, "upper_hole_diameter")
    lower_d = _positive(lower_hole_diameter, "lower_hole_diameter")
    cap_d = _positive(cap_hole_diameter, "cap_hole_diameter")
    pin_d = _positive(pin_diameter, "pin_diameter")
    if any(abs(g - 3.5) > 1e-8 for g in gaps):
        raise ValueError("VAULT_PIVOT_FOUR_3P5_MM_GAPS_REQUIRED")
    if abs(plate - 2.0) > 1e-8 or upper_d not in (8.4, 8.5) or abs(lower_d - 6.4) > 1e-8 or abs(cap_d - 6.4) > 1e-8 or abs(pin_d - 6.0) > 1e-8:
        raise ValueError("VAULT_PIVOT_UNSUPPORTED_HARDWARE")
    if hinge_plate_side != "inner":
        raise ValueError("VAULT_PIVOT_INNER_PLATE_REQUIRED")
    # Use the established Engine owner for finished Door W/H; no second
    # vault-specific manufacturing size formula or GUI-side computation.
    finished_w, finished_h = calculate_door_finished_size(
        w=w, h=h, t=t, fw=fw, gap_w=gaps[0], gap_h=gaps[2],
    )
    core_w = finished_w - 2 * t
    core_h = finished_h - 2 * t
    if core_w <= 0 or core_h <= 0:
        raise ValueError("VAULT_PIVOT_DOOR_FINISHED_SIZE_INVALID")
    front_z = d / 2
    if front_world_z is not None:
        if isinstance(front_world_z, bool):
            raise ValueError("VAULT_PIVOT_FRONT_DATUM_INVALID")
        try:
            supplied_z = float(front_world_z)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("VAULT_PIVOT_FRONT_DATUM_INVALID") from exc
        if not math.isfinite(supplied_z):
            raise ValueError("VAULT_PIVOT_FRONT_DATUM_INVALID")
        if abs(front_z - supplied_z) > 1e-7:
            raise ValueError("VAULT_PIVOT_FRONT_NOT_FLUSH")
    door_mid_z = front_z - t / 2
    head = _world_hole(head_hole_world, "head")
    tail = _world_hole(tail_hole_world, "tail")
    if abs(head.x - tail.x) > 1e-7 or abs(head.z - tail.z) > 1e-7:
        raise ValueError("VAULT_PIVOT_ENDCAP_AXIS_NOT_COAXIAL")
    # Head/Tail candidate holes must remain within formed-outside W/H/D.
    # Envelope membership alone does NOT prove a true EndCap source identity.
    if abs(head.y) > h / 2 + 1e-7 or abs(tail.y) > h / 2 + 1e-7:
        raise ValueError("VAULT_PIVOT_ENDCAP_HOLE_OUTSIDE_CABINET")
    if abs(head.z) > d / 2 + 1e-7 or abs(tail.z) > d / 2 + 1e-7:
        raise ValueError("VAULT_PIVOT_ENDCAP_HOLE_OUTSIDE_CABINET")
    if not (head.y > core_h / 2 and tail.y < -core_h / 2):
        raise ValueError("VAULT_PIVOT_ENDCAP_Y_RELATION_INVALID")
    if not (-core_w / 2 < head.x < core_w / 2):
        raise ValueError("VAULT_PIVOT_AXIS_OUTSIDE_DOOR")
    if abs(head.x) + max(upper_d, lower_d) / 2 > core_w / 2 + 1e-7:
        raise ValueError("VAULT_PIVOT_SIDE_EDGE_HOLE_OUTSIDE_MATERIAL")
    effective = upper_d - plate
    if effective <= pin_d:
        raise ValueError("VAULT_PIVOT_UPPER_PIN_CLEARANCE_INVALID")
    if lower_d <= pin_d or cap_d <= pin_d:
        raise ValueError("VAULT_PIVOT_PIN_CLEARANCE_INVALID")

    # A plate occupying the inner (-Z) diameter of the upper hole moves the
    # pin toward +Z by exactly half the plate thickness if centred in the
    # remaining 6.5-mm width. The lower Ø6.4 remains on the pin axis.
    upper_z = head.z - plate / 2
    lower_z = tail.z
    upper_inset = door_mid_z - upper_z
    lower_inset = door_mid_z - lower_z
    if upper_inset <= upper_d / 2 or upper_inset + upper_d / 2 > folds[2] + 1e-7:
        raise ValueError("VAULT_PIVOT_UPPER_FLANGE_HOLE_OUTSIDE_MATERIAL")
    if lower_inset <= lower_d / 2 or lower_inset + lower_d / 2 > folds[3] + 1e-7:
        raise ValueError("VAULT_PIVOT_LOWER_FLANGE_HOLE_OUTSIDE_MATERIAL")

    upper_world = VaultPivotHoleCenter(head.x, core_h / 2, upper_z)
    lower_world = VaultPivotHoleCenter(head.x, -core_h / 2, lower_z)
    for label, actual, expected in (
        ("UPPER", actual_upper_hole_world, upper_world),
        ("LOWER", actual_lower_hole_world, lower_world),
    ):
        if actual is not None:
            received = _world_hole(actual, label)
            if any(abs(a - b) > 1e-7 for a, b in zip(
                (received.x, received.y, received.z),
                (expected.x, expected.y, expected.z),
            )):
                raise ValueError(f"VAULT_PIVOT_{label}_WORLD_HOLE_MISMATCH")

    xflat = folds[0] + core_w / 2 + head.x
    upper_y_flat = folds[3] + core_h + upper_inset
    lower_y_flat = folds[3] - lower_inset
    return VaultDoorPivotCandidate(
        status="UNVERIFIED_ASSEMBLY_CANDIDATE",
        manufacturing_authorized=False,
        finished_door_width=finished_w,
        finished_door_height=finished_h,
        door_front_world_z=front_z,
        door_mid_world_z=door_mid_z,
        pin_axis_x=head.x,
        pin_axis_z=head.z,
        upper_door_hole_world=upper_world,
        lower_door_hole_world=lower_world,
        head_hole_world=head,
        tail_hole_world=tail,
        upper_door_hole_flat=(xflat, upper_y_flat),
        lower_door_hole_flat=(xflat, lower_y_flat),
        upper_effective_diameter=effective,
        upper_pin_radial_clearance=(effective - pin_d) / 2,
        lower_pin_radial_clearance=(lower_d - pin_d) / 2,
        cap_pin_radial_clearance=(cap_d - pin_d) / 2,
    )


def require_vault_door_pivot_manufacturing_qualification(candidate: VaultDoorPivotCandidate) -> None:
    """Hard gate: geometry projection is not machining/kinematic certification."""
    if not isinstance(candidate, VaultDoorPivotCandidate) or not candidate.manufacturing_authorized:
        raise ValueError("VAULT_PIVOT_MANUFACTURING_QUALIFICATION_UNVERIFIED")
    # Candidate DTO is deliberately always manufacturing_authorized=False.
    # There is no client-side toggle to turn the candidate into authority.
    raise ValueError("VAULT_PIVOT_MANUFACTURING_QUALIFICATION_UNVERIFIED")