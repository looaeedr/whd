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

@dataclass(frozen=True)
class VaultEndcapHoleSourceWitness:
    """Actual CUTTING circle bound to the SAME physical EndCap's WorldSkin."""
    part_key: str
    source_id: str
    flat_center: tuple[float, float]
    radius: float
    world_center: VaultPivotHoleCenter


@dataclass(frozen=True)
class VaultEndcapPivotSourcePair:
    head: VaultEndcapHoleSourceWitness
    tail: VaultEndcapHoleSourceWitness
    status: str = "VERIFIED_ENDCAP_SOURCE_ONLY"
    manufacturing_authorized: bool = False


def _world_on_skin(flat_point, skin, *, eps=1e-7):
    """Interpolate real flat-UV triangle to its own world skin, not by bbox."""
    u, v = flat_point
    for triangle in skin:
        a, b, c = triangle.flat
        det = (b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1])
        if abs(det) <= 1e-12:
            continue
        w0 = ((b[1]-c[1])*(u-c[0])+(c[0]-b[0])*(v-c[1]))/det
        w1 = ((c[1]-a[1])*(u-c[0])+(a[0]-c[0])*(v-c[1]))/det
        w2 = 1.0-w0-w1
        if min(w0,w1,w2) >= -eps and max(w0,w1,w2) <= 1.0+eps:
            return tuple(sum(w*float(pt[k]) for w,pt in zip(
                (w0,w1,w2),triangle.world)) for k in range(3))
    raise ValueError("VAULT_PIVOT_ENDCAP_CUTTING_RIM_WORLD_SKIN_MISSING")


def _source_world_hole(part, world_skins, saved_circle, side):
    from shapely.geometry import Point, Polygon
    from .sheetmetal_drawing import CirclePrimitive

    role = str(part.part_key)
    render = part.render_data
    circles = tuple(c for c in getattr(render.scene, "primitives", ())
        if isinstance(c, CirclePrimitive) and c.layer == "CUTTING"
        and c.source_type == "baseline_endcap_hole"
        and str(c.source_id or "").startswith("endcap:baseline_hole:")
        and abs(float(c.radius)-3.2) < 1e-7)
    material = render.material
    if not circles or material is None or material.is_empty:
        raise ValueError("VAULT_PIVOT_ENDCAP_SAVED_CUTTING_SOURCE_MISSING")
    mid_x = (float(material.bounds[0])+float(material.bounds[2]))/2
    possible = [c for c in circles if
        (float(c.center.x)>mid_x if side == "right" else float(c.center.x)<mid_x)]
    if len(possible) != 1:
        raise ValueError("VAULT_PIVOT_ENDCAP_SIDE_HOLE_AMBIGUOUS")
    circle = possible[0]
    if not isinstance(saved_circle, CirclePrimitive):
        raise ValueError("VAULT_PIVOT_SAVED_CUTTING_WITNESS_REQUIRED")
    if (saved_circle.layer != "CUTTING"
        or saved_circle.source_type != "baseline_endcap_hole"
        or saved_circle.source_id != circle.source_id
        or any(abs(a-b)>1e-7 for a,b in (
            (float(saved_circle.center.x),float(circle.center.x)),
            (float(saved_circle.center.y),float(circle.center.y)),
            (float(saved_circle.radius),float(circle.radius))))):
        raise ValueError("VAULT_PIVOT_SAVED_ENDCAP_CUTTING_CHANGED")
    u,v,r = float(circle.center.x),float(circle.center.y),float(circle.radius)
    origin = Point(u,v)
    # A decorative CUTTING circle is not an actual cut: demand a matching
    # missing-material inner ring from the SAME part's Final Material.
    actual_holes = [
        Polygon(ring) for polygon in (
            (material,) if material.geom_type == "Polygon"
            else tuple(getattr(material, "geoms", ())))
        for ring in getattr(polygon, "interiors", ())
    ]
    matched = [h for h in actual_holes if h.covers(origin)
        and h.centroid.distance(origin)<0.05
        and abs(h.area-math.pi*r*r)/(math.pi*r*r)<0.03]
    if len(matched)!=1:
        raise ValueError("VAULT_PIVOT_ENDCAP_CUTTING_MATERIAL_HOLE_MISMATCH")
    # Area and centroid cannot certify a Ø6.4 CUTTING hole: a rotated
    # equal-area ellipse can admit the center yet overlap the Ø6 pin disk.
    # Inspect every true material rim vertex and each edge midpoint.
    ring=list(matched[0].exterior.coords)
    if len(ring)<12:
        raise ValueError("VAULT_PIVOT_ENDCAP_CUTTING_CONTOUR_NOT_CIRCLE")
    for a,b in zip(ring,ring[1:]):
        for px,py in (a,b,((a[0]+b[0])/2,(a[1]+b[1])/2)):
            if not all(math.isfinite(v) for v in (px,py)) or abs(
                math.hypot(px-u,py-v)-r)>0.05:
                raise ValueError("VAULT_PIVOT_ENDCAP_CUTTING_CONTOUR_NOT_CIRCLE")
    # The circular hole center itself is VOID, so its 3D position must be
    # interpolated from real nearby *material* on both physical skins.
    # Four opposite rim witnesses cancel local planar gradient exactly.
    skins = tuple(world_skins)
    if not skins or {int(x.side) for x in skins} != {-1,1}:
        raise ValueError("VAULT_PIVOT_ENDCAP_SAME_PART_WORLD_SKIN_REQUIRED")
    witness_points=[]
    for du,dv in ((1,0),(-1,0),(0,1),(0,-1)):
        sample=(u+du*(r+0.35), v+dv*(r+0.35))
        if not material.covers(Point(*sample)):
            raise ValueError("VAULT_PIVOT_ENDCAP_CUTTING_RIM_NOT_IN_MATERIAL")
        mapped=[]
        for skin_side in (-1,1):
            p=_world_on_skin(sample,(x for x in skins if int(x.side)==skin_side))
            mapped.append(p)
        witness_points.append(tuple((a+b)/2 for a,b in zip(*mapped)))
    if any(math.dist(tuple((a+b)/2 for a,b in zip(
        witness_points[0],witness_points[1])),
        tuple((a+b)/2 for a,b in zip(witness_points[2],witness_points[3])))>0.02
        for _ in (0,)):
        raise ValueError("VAULT_PIVOT_ENDCAP_HOLE_FOLD_PLANE_INCONSISTENT")
    center=tuple(sum(pt[i] for pt in witness_points)/4 for i in range(3))
    return VaultEndcapHoleSourceWitness(
        role,str(circle.source_id),(u,v),r,VaultPivotHoleCenter(*center))


def _verify_detached_vault_endcap_pivot_world_sources(
    parts, *, finished_dimensions, sheet_thickness, saved_cutting_circles,
    side="right", requested_head_world=None, requested_tail_world=None,
) -> VaultEndcapPivotSourcePair:
    """Recompute actual Head/Tail WorldSkin and bind their saved CUTTING holes.

    The input is one resolved Engine assembly (body, head, tail). No world
    coordinates supplied by a caller can replace the source-projected holes.
    saved_cutting_circles are the independently retained CUTTING primitives
    from a saved/opened source, keyed by physical role. This remains a
    source-only CHECK: pin travel, door mounting, plate and machining blocked.
    """
    from collections.abc import Mapping
    from .assembly_geometry import build_joint_world_geometry
    from .assembly_scene_part import AssemblyScenePart

    if side not in ("right","left"):
        raise ValueError("VAULT_PIVOT_ENDCAP_SIDE_INVALID")
    by_key={}
    for p in tuple(parts or ()):
        if not isinstance(p,AssemblyScenePart) or p.part_key in by_key:
            raise ValueError("VAULT_PIVOT_ENDCAP_ASSEMBLY_IDENTITY_INVALID")
        by_key[p.part_key]=p
    if set(by_key)!={"box_body","head","tail"}:
        raise ValueError("VAULT_PIVOT_ENDCAP_TRUE_ASSEMBLY_REQUIRED")
    if str(by_key["head"].placement).lower() not in ("top","head") or (
        str(by_key["tail"].placement).lower() not in ("bottom","tail")):
        raise ValueError("VAULT_PIVOT_ENDCAP_PART_PLACEMENT_MISMATCH")
    if not isinstance(saved_cutting_circles,Mapping) or set(saved_cutting_circles)!={"head","tail"}:
        raise ValueError("VAULT_PIVOT_SAVED_CUTTING_WITNESS_REQUIRED")
    dims=tuple(_positive(x,"finished_dimension") for x in finished_dimensions)
    if len(dims)!=3:
        raise ValueError("VAULT_PIVOT_FINISHED_DIMENSIONS_REQUIRED")
    thickness=_positive(sheet_thickness,"sheet_thickness")
    world=build_joint_world_geometry(tuple(by_key[k] for k in
        ("box_body","head","tail")),dims,thickness)
    out={}
    for role in ("head","tail"):
        skins=world["mapped_skin_triangles_by_part"].get(role,())
        out[role]=_source_world_hole(by_key[role],skins,
            saved_cutting_circles[role],side)
        requested=requested_head_world if role=="head" else requested_tail_world
        if requested is not None:
            actual=_world_hole(requested,role)
            expected=out[role].world_center
            if math.dist((actual.x,actual.y,actual.z),
                (expected.x,expected.y,expected.z))>0.02:
                raise ValueError("VAULT_PIVOT_ENDCAP_FAKE_WORLD_AXIS")
    return VaultEndcapPivotSourcePair(out["head"],out["tail"])



def _supported_saved_vault_intent(value):
    from .assembly_intent import normalize_assembly_intent_id

    if value is None:
        return None
    try:
        intent=normalize_assembly_intent_id(value)
    except (TypeError,ValueError) as exc:
        raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED") from exc
    if intent!="INSERT_OVERLAY":
        raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
    return intent


def _require_baseline_vault_corners(corners,intent):
    if corners is None or isinstance(corners,dict) and not corners:
        return
    if not isinstance(corners,dict) or intent!="INSERT_OVERLAY":
        raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
    from .assembly_intent_transactions import commit_assembly_intent_state

    expected=commit_assembly_intent_state(
        {},{},{},"INSERT_OVERLAY",
        available_parts=("box_body","head","tail"),
        project_legacy_corner=True,
    ).corner_state
    if corners!=expected:
        raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")


def _require_supported_raw_vault_sources(snapshot):
    """Reject unsupported authored sources before legacy normalization selects a copy."""
    from .endcap_factory_fold import normalize_endcap_fw_state
    from .receiving_quantity_versions import QuantityModel

    if not isinstance(snapshot,dict):
        raise ValueError("VAULT_PIVOT_SAVED_PROJECT_INVALID")
    workspace=snapshot.get("workspace")
    if workspace is None:
        workspace={}
    if not isinstance(workspace,dict):
        raise ValueError("VAULT_PIVOT_SAVED_WORKSPACE_UNSUPPORTED")
    # Each explicit layer is source evidence; neither can hide an unsupported
    # assembly or manual corner behind the other layer's valid preset.
    root_intent=_supported_saved_vault_intent(snapshot.get("assembly_type"))
    nested_intent=_supported_saved_vault_intent(workspace.get("assembly_type"))
    for layer in (snapshot,workspace):
        _require_baseline_vault_corners(layer.get("corner_state"),root_intent or nested_intent)
        if any(layer.get(key) for key in ("part_profiles","box_body_profile","part_face_features")):
            raise ValueError("VAULT_PIVOT_AUTHORED_SOURCE_UNSUPPORTED")
        features=layer.get("part_features")
        if features is not None and (
            not isinstance(features,dict) or any(features.get(role) for role in ("head","tail"))
        ):
            raise ValueError("VAULT_PIVOT_AUTHORED_SOURCE_UNSUPPORTED")

    outer_fw,inner_fw=snapshot.get("endcap_fw"),workspace.get("endcap_fw")
    if outer_fw is not None and inner_fw is not None:
        if not isinstance(outer_fw,dict) or not isinstance(inner_fw,dict):
            raise ValueError("VAULT_PIVOT_SAVED_ENDCAP_FW_SOURCE_INVALID")
        body_fw=_positive(snapshot["fw"],"fw")
        if normalize_endcap_fw_state({"fw":body_fw,"endcap_fw":outer_fw})!=normalize_endcap_fw_state(
            {"fw":body_fw,"endcap_fw":inner_fw}
        ):
            raise ValueError("VAULT_PIVOT_SAVED_ENDCAP_FW_SOURCE_CONFLICT")

    root,nested=snapshot.get("quantity"),workspace.get("quantity")
    if root is None or nested is None:
        return  # The canonical reader still validates the sole legacy source.
    try:
        root_state=QuantityModel.from_payload(root).snapshot()
        nested_state=QuantityModel.from_payload(nested).snapshot()
    except (TypeError,ValueError,KeyError,OverflowError) as exc:
        raise ValueError("VAULT_PIVOT_SAVED_QUANTITY_SOURCE_INVALID") from exc
    if root_state!=nested_state:
        raise ValueError("VAULT_PIVOT_SAVED_QUANTITY_SOURCE_CONFLICT")


def _saved_vault_pivot_source(project_path, expected_source_sha256):
    """Reload the immutable SOURCE BYTES, then replay the existing Engine owners.

    A caller DTO/mesh/circle is never evidence of an authoritative saved hole.
    This diagnostic is intentionally scoped to the unchanged legacy Vault
    Head/Tail baseline. Unrecognized authored Fold/Feature sources fail shut.
    """
    import hashlib
    import json
    from pathlib import Path
    from .project_feature_codec import _decode
    from .operator_project_persistence import project_operator_project_for_read
    from .box_body_fold_profile import build_box_body_profile, profile_to_fold_segments
    from .assembly_scene_part import AssemblyScenePart
    from .contracts import BoxBodyPartSpec, ManufacturingContext
    from . import manufacturing_api as api

    if not isinstance(expected_source_sha256,str) or len(expected_source_sha256)!=64 or any(
        ch not in "0123456789abcdef" for ch in expected_source_sha256):
        raise ValueError("VAULT_PIVOT_EXPECTED_SAVED_SOURCE_SHA256_REQUIRED")
    path=Path(project_path)
    if path.suffix.lower()!=".p6fold" or not path.is_file():
        raise ValueError("VAULT_PIVOT_SAVED_PROJECT_REQUIRED")
    data=path.read_bytes()
    actual_hash=hashlib.sha256(data).hexdigest()
    if actual_hash!=expected_source_sha256:
        raise ValueError("VAULT_PIVOT_SAVED_SOURCE_CHANGED")
    try:
        saved_payload=_decode(json.loads(data.decode("utf-8")))
        raw_saved_snapshot=saved_payload["snapshot"]
    except (TypeError,ValueError,KeyError,UnicodeError) as exc:
        raise ValueError("VAULT_PIVOT_SAVED_PROJECT_INVALID") from exc
    _require_supported_raw_vault_sources(raw_saved_snapshot)
    try:
        payload=project_operator_project_for_read(saved_payload)
        snapshot=payload["snapshot"]
    except (TypeError,ValueError,KeyError,UnicodeError) as exc:
        raise ValueError("VAULT_PIVOT_SAVED_PROJECT_INVALID") from exc
    if snapshot.get("model")!="金庫型":
        raise ValueError("VAULT_PIVOT_SAVED_VAULT_FAMILY_REQUIRED")
    # The project read owner may normalize invalid legacy rows. For this
    # bounded proof, unsupported *persisted* explicit joints must be rejected
    # BEFORE that projection could erase the operator's actual override.
    if not isinstance(raw_saved_snapshot,dict):
        raise ValueError("VAULT_PIVOT_SAVED_PROJECT_INVALID")
    # Compare COMPLETE saved rows with the existing AssemblyJoint registry's
    # canonical default templates; checking relation alone is not sufficient.
    # For legacy projects with NO saved rows, allow the owner to materialize
    # defaults. Once ANY rows exist, the complete eight physical edges must
    # already be present: never silently fill missing/conflicting records.
    from .assembly_joint import (
        ASSEMBLY_JOINT_SCHEMA_VERSION, AssemblyJoint, apply_preset_defaults,
        migrate_legacy_snapshot_joints,
    )
    expected_intent=tuple(j.to_dict() for j in apply_preset_defaults(
        "INSERT_OVERLAY", parts=("box_body","head","tail"),
    ))
    expected_legacy=tuple(migrate_legacy_snapshot_joints(
        {"assembly_type":"INSERT_OVERLAY"},
    )["assembly_joints"])
    # Both owner templates intentionally share joint_id. Their source and
    # migration_origin distinguish a new intent from a migrated legacy file.
    expected_by_identity={
        (j["joint_id"],j["source"],j["migration_origin"]):j
        for j in (*expected_intent,*expected_legacy)
    }
    raw_rows=raw_saved_snapshot.get("assembly_joints",())
    if not isinstance(raw_rows,(list,tuple)):
        raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
    raw_schema_present = "assembly_joint_schema_version" in raw_saved_snapshot
    raw_schema = raw_saved_snapshot.get("assembly_joint_schema_version")
    raw_rows_present = "assembly_joints" in raw_saved_snapshot
    if raw_schema_present and (
        type(raw_schema) is not int or raw_schema != ASSEMBLY_JOINT_SCHEMA_VERSION
    ):
        raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
    if not raw_rows and (raw_schema_present or raw_rows_present):
        raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
    if raw_rows:
        if len(raw_rows)!=8:
            raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
        seen_ids=set()
        seen_edges=set()
        for row in raw_rows:
            if not isinstance(row,dict):
                raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
            try:
                parsed=AssemblyJoint.from_dict(row)
            except (TypeError,ValueError,KeyError,OverflowError) as exc:
                raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED") from exc
            identifier=parsed.joint_id
            identity=(identifier,parsed.source.value,parsed.migration_origin)
            expected=expected_by_identity.get(identity)
            edge=(parsed.subject_part,parsed.edge)
            if (identifier in seen_ids or edge in seen_edges
                or expected is None
                or row!=expected
                or type(row.get("revision")) is not type(expected["revision"])
                or parsed.to_dict()!=expected):
                raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
            seen_ids.add(identifier)
            seen_edges.add(edge)
        if seen_edges!={(part,edge) for part in ("head","tail")
                       for edge in ("TOP","BOTTOM","LEFT","RIGHT")}:
            raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
    # Independent second witness: no read-time migration may silently drop,
    # replace, or append a physically different Joint to a saved full graph.
    # A truly absent graph is the only legacy case that may receive defaults.
    normalized_rows=tuple(snapshot.get("assembly_joints",()) or ())
    if raw_rows:
        normalized_by_id={j["joint_id"]:j for j in normalized_rows}
        if (len(normalized_rows)!=len(raw_rows)
            or len(normalized_by_id)!=len(raw_rows)
            or normalized_by_id!={j["joint_id"]:j for j in raw_rows}):
            raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
    # Recheck normalized assembly state as well; use the same canonical rule
    # rather than trusting that a migration preserved the accepted preset.
    from .assembly_joint import edge_relation_for_part
    from .assembly_placement import resolve_endcap_occupied_height_offset
    from .sheetmetal_corner_policy import VAULT_ENDCAP_CORNER_POLICY
    raw_intent=snapshot.get("assembly_type")
    workspace=snapshot.get("workspace") or {}
    if not isinstance(workspace,dict):
        raise ValueError("VAULT_PIVOT_SAVED_WORKSPACE_UNSUPPORTED")
    if raw_intent is None:
        raw_intent=workspace.get("assembly_type")
    intent=_supported_saved_vault_intent(raw_intent)
    corners=snapshot.get("corner_state") or workspace.get("corner_state") or {}
    _require_baseline_vault_corners(corners,intent)
    for role in ("head","tail"):
        # Read the actual saved graph with the existing Engine relation owner.
        # Do not infer a physical setting from assembly_type alone.
        for edge,allowed in (("TOP","OVERLAY"),("BOTTOM","INSERT"),
                             ("LEFT","INSERT"),("RIGHT","INSERT")):
            relation=edge_relation_for_part(snapshot,role,edge)
            if getattr(relation,"value",relation)!=allowed:
                raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
        policy=VAULT_ENDCAP_CORNER_POLICY
        if corners:
            policy=api.corner_policy_from_payload(
                corners,role,float(snapshot["fw"]),known_family="金庫型")
            if policy is None:
                raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
        from .contracts import EndCapPartSpec
        # Native outside-occupation owner: supports a zero translation in this
        # bounded replay. Positive inward occupation needs a different actual
        # PartSpec/skin/assembly solve, never a hand-coded +/-2 or bbox patch.
        occupied=resolve_endcap_occupied_height_offset(
            "top" if role=="head" else "bottom",(0.,0.,0.),
            EndCapPartSpec(width=float(snapshot["w"]),
                depth=float(snapshot["d"]),thickness=float(snapshot["t"]),
                frame_width=float(snapshot["fw"]),model_name="金庫型",
                is_tail=(role=="tail"),corner_policy=policy))
        if any(abs(v)>1e-8 for v in occupied):
            raise ValueError("VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED")
    dimensions={key:_positive(snapshot[key],key) for key in ("w","h","d","t","fw")}
    for key in ("yl1","yr1","ytop1","ybottom1","zl1","zl2","zr1","zr2"):
        dimensions[key]=_positive(snapshot[key],key)
    # This proof covers the original legacy baseline holes, not a new authored
    # relief/Fold/Corner/Feature product. Never silently replace saved intent
    # with calculated defaults; the result is a source CHECK, not manufacturing.
    auth_keys=("part_profiles","box_body_profile","part_features","part_face_features")
    workspace=snapshot.get("workspace") or {}
    if not isinstance(workspace,dict):
        raise ValueError("VAULT_PIVOT_SAVED_WORKSPACE_UNSUPPORTED")
    for key in auth_keys:
        item=workspace.get(key,snapshot.get(key))
        if item and (key in ("part_profiles","box_body_profile","part_face_features")
                     or (key=="part_features" and any(item.get(role) for role in ("head","tail")))):
            raise ValueError("VAULT_PIVOT_AUTHORED_SOURCE_UNSUPPORTED")
    ctx=ManufacturingContext(resource_root=Path(__file__).resolve().parents[1])
    body_profile=build_box_body_profile(snapshot)
    body_spec=BoxBodyPartSpec(
        width=dimensions["w"],height=dimensions["h"],depth=dimensions["d"],
        thickness=dimensions["t"],frame_width=dimensions["fw"],model_name="金庫型",
        fold_profile=profile_to_fold_segments(body_profile),
    )
    body_render=api.build_part_render_data(body_spec,ctx)
    bb=body_render.material.bounds
    parts=[AssemblyScenePart("box_body",body_render,tuple(body_profile),
        ({"len":bb[3]-bb[1],"core":"H"},),"box_body")]
    for role in ("head","tail"):
        profiles=api.build_endcap_xy_fold_profiles(snapshot,part_key=role)
        spec=api.build_endcap_operator_part_spec(
            snapshot,model_name="金庫型",is_tail=(role=="tail"),
            holes=(),fold_profiles=profiles)
        render=api.build_part_render_data(spec,ctx)
        parts.append(AssemblyScenePart(
            role,render,tuple(profiles["X"]),tuple(profiles["Y"]),
            "top" if role=="head" else "bottom"))
    return tuple(parts),dimensions,actual_hash


def _source_circle_for_role(part,side):
    """Circle from the re-opened original CUTTING source, not caller ink."""
    from .sheetmetal_drawing import CirclePrimitive
    render=part.render_data
    mid=(render.material.bounds[0]+render.material.bounds[2])/2
    circles=[c for c in render.scene.primitives
        if isinstance(c,CirclePrimitive) and c.layer=="CUTTING"
        and c.source_type=="baseline_endcap_hole"
        and str(c.source_id or "").startswith("endcap:baseline_hole:")
        and abs(float(c.radius)-3.2)<1e-7
        and (float(c.center.x)>mid if side=="right" else float(c.center.x)<mid)]
    if len(circles)!=1:
        raise ValueError("VAULT_PIVOT_SAVED_CUTTING_SOURCE_MISSING")
    return circles[0]


def _compare_untrusted_vault_dto(parts,cutting,source_parts):
    """Strict one-way comparison; no caller value becomes source truth."""
    from .sheetmetal_drawing import CirclePrimitive
    if parts is not None:
        sent=tuple(parts)
        if len(sent)!=3 or any(not hasattr(p,"part_key") for p in sent):
            raise ValueError("VAULT_PIVOT_DETACHED_PART_SOURCE_CHANGED")
        for actual,original in zip(sent,source_parts):
            if (actual.part_key!=original.part_key
                or actual.placement!=original.placement
                or tuple(actual.x_profile)!=tuple(original.x_profile)
                or tuple(actual.y_profile)!=tuple(original.y_profile)
                or actual.offset!=original.offset):
                raise ValueError("VAULT_PIVOT_DETACHED_PART_SOURCE_CHANGED")
            a,b=actual.render_data,original.render_data
            if tuple(a.scene.primitives)!=tuple(b.scene.primitives):
                raise ValueError("VAULT_PIVOT_SAVED_ENDCAP_CUTTING_CHANGED")
            if not a.material.equals_exact(b.material,1e-8):
                raise ValueError("VAULT_PIVOT_ENDCAP_CUTTING_MATERIAL_HOLE_MISMATCH")
    if cutting is not None:
        if not isinstance(cutting,dict) or set(cutting)!={"head","tail"}:
            raise ValueError("VAULT_PIVOT_SAVED_CUTTING_WITNESS_REQUIRED")
        for part in source_parts[1:]:
            role=part.part_key
            w=cutting[role]
            if not isinstance(w,CirclePrimitive):
                raise ValueError("VAULT_PIVOT_SAVED_CUTTING_WITNESS_REQUIRED")
            nums=(w.center.x,w.center.y,w.radius)
            if any(isinstance(v,bool) or not math.isfinite(float(v)) for v in nums):
                raise ValueError("VAULT_PIVOT_SAVED_ENDCAP_CUTTING_NONFINITE")
            sources=tuple(c for c in part.render_data.scene.primitives
                if isinstance(c,CirclePrimitive) and c.source_id==w.source_id
                and c.source_type=="baseline_endcap_hole" and c.layer=="CUTTING")
            if len(sources)!=1 or sources[0]!=w:
                raise ValueError("VAULT_PIVOT_SAVED_ENDCAP_CUTTING_CHANGED")


def verify_saved_vault_endcap_pivot_world_sources(
    parts=None, *, project_path=None, expected_source_sha256=None,
    finished_dimensions=None, sheet_thickness=None, saved_cutting_circles=None,
    side="right", requested_head_world=None,requested_tail_world=None,
) -> VaultEndcapPivotSourcePair:
    """Saved SHA-bound Engine replay. Detached DTOs may only be cross-checked.

    Required trusted root: exact saved .p6fold bytes plus caller-pinned SHA256.
    Any direct DTO-only legacy call is rejected; there is no implicit fallback.
    """
    if project_path is None or expected_source_sha256 is None:
        raise ValueError("VAULT_PIVOT_SAVED_PROJECT_FINGERPRINT_REQUIRED")
    reloaded,dim,_=_saved_vault_pivot_source(project_path,expected_source_sha256)
    if sheet_thickness is not None:
        t=_positive(sheet_thickness,"sheet_thickness")
        if abs(t-dim["t"])>1e-8:
            raise ValueError("VAULT_PIVOT_SAVED_THICKNESS_MISMATCH")
    if finished_dimensions is not None:
        if not isinstance(finished_dimensions,(tuple,list)) or len(finished_dimensions)!=3:
            raise ValueError("VAULT_PIVOT_FINISHED_DIMENSIONS_REQUIRED")
        vals=tuple(_positive(x,"finished_dimension") for x in finished_dimensions)
        if any(abs(a-b)>1e-8 for a,b in zip(vals,(dim["w"],dim["h"],dim["d"]))):
            raise ValueError("VAULT_PIVOT_SAVED_OUTSIDE_DIMENSIONS_MISMATCH")
    _compare_untrusted_vault_dto(parts,saved_cutting_circles,reloaded)
    return _verify_detached_vault_endcap_pivot_world_sources(
        reloaded,finished_dimensions=(dim["w"],dim["h"],dim["d"]),
        sheet_thickness=dim["t"],
        saved_cutting_circles={p.part_key:_source_circle_for_role(p,side)
                              for p in reloaded[1:]},
        side=side,requested_head_world=requested_head_world,
        requested_tail_world=requested_tail_world,
    )
