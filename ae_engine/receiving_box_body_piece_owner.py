"""Owner and saved marking authority for explicit Receiving Bay body pieces.

A structural root occupant is only the lifetime anchor, never the identity
of an individual Bay. Output still needs the original certified stock route.
"""
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from re import fullmatch
from uuid import uuid4

from .box_body_structure_state import (
    _SIDE_BACK_PIECES, normalize_box_body_structure_state,
    propose_box_body_piece_marking_occupancy, read_box_body_piece_marking_owner,
)

OCCUPANCY = "box_body_piece_occupancy"
_BACK = "box_body:back"
_PATTERN = r"root-owner:[a-f0-9]{32}"


def normalize_body_piece_occupancy(raw_bay, bay, seen):
    raw = raw_bay.get(OCCUPANCY)
    if raw is None and OCCUPANCY not in raw_bay:
        return
    if not isinstance(raw, Mapping):
        raise ValueError("RECEIVING_BODY_PIECE_OCCUPANCY_INVALID")
    accepted = {}
    for key, row in raw.items():
        if (key not in _SIDE_BACK_PIECES or not isinstance(row, Mapping)
                or set(row) != {"owner_id", "structure_owner_id", "back_panel_mode"}):
            raise ValueError("RECEIVING_BODY_PIECE_OCCUPANCY_INVALID")
        owner, anchor, mode = row["owner_id"], row["structure_owner_id"], row["back_panel_mode"]
        if (not isinstance(owner, str) or not fullmatch(_PATTERN, owner)
                or not isinstance(anchor, str) or not fullmatch(_PATTERN, anchor)
                or owner == anchor or owner in seen
                or (key == _BACK and mode not in ("FULL", "HALF", "BACK_OPENING"))
                or (key != _BACK and mode is not None)):
            raise ValueError("RECEIVING_BODY_PIECE_OCCUPANCY_INVALID")
        seen.add(owner)
        # A real persisted per-Bay setting/linked group changes the rear
        # occupant. Do not mint a replacement during canonicalization.
        if key == _BACK and mode != bay["back_panel_mode"]:
            continue
        accepted[key] = dict(row)
    if accepted:
        bay[OCCUPANCY] = accepted


@dataclass(frozen=True)
class ReceivingBodyPieceOwner:
    set_id: str
    bay_id: str
    part_key: str
    owner_id: str
    structure_owner_id: str
    source_sha256: str


def _source(snapshot, key, set_index, bay_index):
    from . import manufacturing_api as api
    from .cabinet_types.policy import canonical_family_name
    from .receiving_layout import normalize_receiving_layout, project_receiving_bay_legacy_aliases
    from .operator_selected_marking_receipt import _source_sha256
    from .physical_sheet_editor_context import resolve_box_body_piece_manufacturing_witness

    if (not isinstance(snapshot, Mapping) or canonical_family_name(snapshot) != "受電箱"
            or snapshot.get("active_mode", "set_bay") != "set_bay"
            or snapshot.get("receiving_quantity_box") or key not in _SIDE_BACK_PIECES):
        raise ValueError("RECEIVING_BODY_PIECE_SCOPE_UNSUPPORTED")
    layout = normalize_receiving_layout(snapshot["receiving_layout"])
    if (type(set_index) is not int or not 0 <= set_index < len(layout["sets"])
            or type(bay_index) is not int or not 0 <= bay_index < len(layout["sets"][set_index]["bays"])):
        raise ValueError("RECEIVING_BODY_PIECE_SCOPE_UNSUPPORTED")
    group = layout["sets"][set_index]
    bay = group["bays"][bay_index]
    structure = normalize_box_body_structure_state(snapshot.get("box_body_structure",
        (snapshot.get("workspace") or {}).get("box_body_structure")))
    if sum(len(s["bays"]) for s in layout["sets"]) <= 1:
        row=bay.get(OCCUPANCY,{}).get(key)
        if row is None or row["structure_owner_id"] != read_box_body_piece_marking_owner(structure,key):
            raise ValueError("RECEIVING_BODY_PIECE_SCOPE_UNSUPPORTED")
    # Use original canonical saved-part replay for the EXPLICIT Bay, not
    # an externally supplied render or a Bay guessed from its part label.
    projected = project_receiving_bay_legacy_aliases(snapshot, set_index=set_index, bay_index=bay_index)
    geometry = api.resolve_saved_ordinary_copy_geometry(projected, key)
    physical, render = resolve_box_body_piece_manufacturing_witness(geometry, key)
    selected = api.open_selected_physical_marking_preview(geometry, physical)
    if selected._render is not render:
        raise ValueError("RECEIVING_BODY_PIECE_PHYSICAL_WITNESS_INVALID")
    # Persist only the original shared structure, not a transient selected
    # Bay mode projection. Physical source proof above still uses that Bay.
    return layout, group, bay, structure, geometry, _source_sha256(projected, selected)


def _identity(group, bay, key, row, seal):
    return ReceivingBodyPieceOwner(group["stable_id"], bay["stable_id"], key,
        row["owner_id"], row["structure_owner_id"], seal)


def _require_independent_owner(snapshot, structure, owner_id, anchor_id):
    from .workspace_state import resolve_workspace_physical_root_owner
    roots = {read_box_body_piece_marking_owner(structure, key) for key in _SIDE_BACK_PIECES}
    roots.update(resolve_workspace_physical_root_owner(snapshot, key)
                 for key in snapshot.get("existing_parts", ()))
    if owner_id in roots:
        raise ValueError("RECEIVING_BODY_PIECE_OCCUPANCY_INVALID")
    # Do not reinterpret any existing singleton marks as scoped marks.
    from .operator_root_marking_store import _root_store
    records = _root_store(snapshot)["records"]
    if anchor_id in records:
        raise ValueError("ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED")


def read_receiving_body_piece_owner(snapshot, key, *, set_index, bay_index):
    layout, group, bay, structure, _geometry, seal = _source(snapshot, key, set_index, bay_index)
    row = bay.get(OCCUPANCY, {}).get(key)
    if row is None or row["structure_owner_id"] != read_box_body_piece_marking_owner(structure, key):
        return None
    _require_independent_owner(snapshot, structure, row["owner_id"], row["structure_owner_id"])
    return _identity(group, bay, key, row, seal)


def require_receiving_body_piece_owner(snapshot, expected, *, set_index, bay_index):
    """A stale stock or retired physical identity cannot be re-bound."""
    if not isinstance(expected, ReceivingBodyPieceOwner):
        raise ValueError("RECEIVING_BODY_PIECE_SCOPE_UNSUPPORTED")
    current = read_receiving_body_piece_owner(snapshot, expected.part_key,
        set_index=set_index, bay_index=bay_index)
    if (current is None or (current.set_id, current.bay_id, current.owner_id, current.structure_owner_id)
            != (expected.set_id, expected.bay_id, expected.owner_id, expected.structure_owner_id)):
        raise ValueError("ROOT_MARKING_OWNER_STALE")
    if current.source_sha256 != expected.source_sha256:
        raise ValueError("ROOT_MARKING_SOURCE_STALE")
    return current


def propose_receiving_body_piece_owner(snapshot, key, *, set_index, bay_index):
    """Return detached physical identity state; no mark authoring or writer capability."""
    from .operator_root_marking_store import _root_store
    layout, group, bay, structure, geometry, seal = _source(snapshot, key, set_index, bay_index)
    anchor = read_box_body_piece_marking_owner(structure, key)
    if anchor is None:
        structure = propose_box_body_piece_marking_occupancy(structure, key, geometry)
        anchor = read_box_body_piece_marking_owner(structure, key)
    if anchor in _root_store(snapshot)["records"]:
        raise ValueError("ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED")
    row = bay.setdefault(OCCUPANCY, {}).get(key)
    if row is None or row["structure_owner_id"] != anchor:
        row = {"owner_id": f"root-owner:{uuid4().hex}", "structure_owner_id": anchor,
               "back_panel_mode": bay["back_panel_mode"] if key == _BACK else None}
        if row["owner_id"] in _root_store(snapshot)["records"]:
            raise ValueError("RECEIVING_BODY_PIECE_OCCUPANCY_INVALID")
        bay[OCCUPANCY][key] = row
    _require_independent_owner(snapshot, structure, row["owner_id"], anchor)
    from .receiving_layout import normalize_receiving_layout
    return normalize_receiving_layout(layout), structure, _identity(group, bay, key, row, seal)


def active_scoped_body_piece_occupants(snapshot):
    """Only persisted, still-current structural generations, no stock grant."""
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if (not is_receiving_snapshot(snapshot)
            or snapshot.get("active_mode","set_bay")!="set_bay" or not snapshot.get("receiving_layout")):
        return ()
    layout=normalize_receiving_layout(snapshot["receiving_layout"])
    structure=normalize_box_body_structure_state(snapshot.get("box_body_structure",
        (snapshot.get("workspace") or {}).get("box_body_structure")))
    return tuple((key,row["owner_id"]) for group in layout["sets"] for bay in group["bays"]
        for key,row in bay.get(OCCUPANCY,{}).items()
        if row["structure_owner_id"]==read_box_body_piece_marking_owner(structure,key))


def selected_scoped_body_piece_marking_keys(snapshot):
    from .operator_root_marking_store import _root_store
    records = _root_store(snapshot)["records"]
    if not records:
        return ()
    return tuple(sorted({key for key,owner in active_scoped_body_piece_occupants(snapshot) if owner in records}))


@dataclass(frozen=True)
class ReceivingBodyPieceMarkingDraft:
    set_id: str
    bay_id: str
    part_key: str
    owner_id: str | None
    source_sha256: str
    saved_marks: tuple
    layout: object = field(repr=False)
    structure: object = field(repr=False)
    receipt: object = field(repr=False, compare=False)


def open_receiving_body_piece_marking_draft(snapshot, key, *, set_index, bay_index):
    """Prototype direct scope; real stock replay, not an output permission."""
    from . import manufacturing_api as api
    from .operator_root_marking_store import _root_store
    from .operator_selected_marking_receipt import SelectedPhysicalMarkingReceipt
    from .operator_persisted_marking_candidate import _verify_original
    from .operator_manual_marking_batch import _has_saved_manual_intent
    from .physical_sheet_editor_context import (
        resolve_box_body_piece_manufacturing_witness, resolve_physical_sheet_editor_context,
    )
    layout, group, bay, structure, geometry, seal = _source(snapshot, key, set_index, bay_index)
    identity = read_receiving_body_piece_owner(snapshot, key, set_index=set_index, bay_index=bay_index)
    anchor = read_box_body_piece_marking_owner(structure,key)
    records = _root_store(snapshot)["records"]
    if anchor in records:
        raise ValueError("ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED")
    physical, render = resolve_box_body_piece_manufacturing_witness(geometry, key)
    if _has_saved_manual_intent(render):
        raise ValueError("OWNER_MARKING_UNMARKED_BASELINE_REQUIRED")
    api.require_verified_operator_baseline_sources(snapshot["model"])
    api._require_single_part_dxf_source(render)
    _verify_original(render)
    selected = api.open_selected_physical_marking_preview(geometry, physical)
    body, = (p.render_data for p in geometry.parts if p.part_key == "box_body")
    context = resolve_physical_sheet_editor_context(key, body)
    if selected._render is not render or context.render_data is not render:
        raise ValueError("RECEIVING_BODY_PIECE_PHYSICAL_WITNESS_INVALID")
    owner = None if identity is None else identity.owner_id
    receipt = SelectedPhysicalMarkingReceipt(key, owner, selected, "verified_normal", seal,
        _editor_context=context, marking_only=True,
        receiving_body_piece_scope=(set_index,bay_index,group["stable_id"],bay["stable_id"]))
    record = records.get(owner)
    if record is not None and record["source_sha256"] != seal:
        raise ValueError("ROOT_MARKING_SOURCE_STALE")
    marks = () if record is None else tuple(receipt.validate(record["features"]))
    return ReceivingBodyPieceMarkingDraft(group["stable_id"], bay["stable_id"], key, owner,
        seal, marks, layout, structure, receipt)


def prepare_receiving_body_piece_marking_commit(snapshot, opened, marks, *, set_index, bay_index):
    """Return one detached layout/structure/mark-ledger state; caller saves atomically."""
    from .operator_root_marking_store import _root_store, ROOT_MARKING_STORE_KEY, normalize_workspace_root_marking_store
    if not isinstance(opened, ReceivingBodyPieceMarkingDraft):
        raise ValueError("ROOT_MARKING_DRAFT_REQUIRED")
    fresh = open_receiving_body_piece_marking_draft(snapshot, opened.part_key,
        set_index=set_index,bay_index=bay_index)
    if fresh != opened:
        raise ValueError("ROOT_MARKING_DRAFT_STALE")
    ink = tuple(fresh.receipt.validate(marks))
    if not ink and fresh.owner_id is None:
        return deepcopy(snapshot)
    layout, structure, identity = propose_receiving_body_piece_owner(snapshot, opened.part_key,
        set_index=set_index,bay_index=bay_index)
    if identity.source_sha256 != fresh.source_sha256 or (
            fresh.owner_id is not None and identity.owner_id != fresh.owner_id):
        raise ValueError("ROOT_MARKING_DRAFT_STALE")
    ledger = _root_store(snapshot)
    if ink:
        ledger["records"][identity.owner_id] = {"source_sha256": fresh.source_sha256,"features": ink}
    else:
        ledger["records"].pop(identity.owner_id, None)
    ledger = normalize_workspace_root_marking_store(ledger)
    return {**deepcopy(snapshot), "receiving_layout": layout, "box_body_structure": structure,
        ROOT_MARKING_STORE_KEY:ledger,
        "workspace":{**deepcopy(snapshot.get("workspace") or {}), "box_body_structure":structure,
                     ROOT_MARKING_STORE_KEY:ledger}}


@dataclass(frozen=True)
class ReceivingBodyPieceExportWitness:
    set_index: int
    bay_index: int
    owner: ReceivingBodyPieceOwner
    physical_key: str
    features: tuple


def plan_scoped_body_piece_export(snapshot, flags, *, group_mode=None,
                                 require_bay_identity=False, guard=None):
    """Admit only selected saved body ink with an independent physical Bay witness."""
    from .operator_root_marking_store import _root_store
    from .manufacturing_export_selection import normalize_operator_selected_export_flags
    from .receiving_layout import normalize_receiving_layout
    selected_flags = normalize_operator_selected_export_flags(flags)
    if not selected_flags.get("box_body") or not selected_scoped_body_piece_marking_keys(snapshot):
        return ()
    # This current normal-output slice is standalone box-body only. No new
    # grouped, pair, NFB, or unrelated selected part manufacturing permission.
    if (group_mode is not None or require_bay_identity is not True or not callable(guard)
            or any(v for k, v in selected_flags.items() if k != "box_body")):
        raise ValueError("ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED: scoped body piece")
    from .operator_root_marking_store import (
        selected_unscoped_box_body_piece_root_marking_keys, selected_workspace_owner_marking_keys,
    )
    if (selected_unscoped_box_body_piece_root_marking_keys(snapshot, flags)
            or set(selected_workspace_owner_marking_keys(snapshot,flags))
               != set(selected_scoped_body_piece_marking_keys(snapshot))):
        raise ValueError("ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED: scoped body piece")
    layout = normalize_receiving_layout(snapshot["receiving_layout"])
    records = _root_store(snapshot)["records"]
    structure = normalize_box_body_structure_state(snapshot.get("box_body_structure",
        (snapshot.get("workspace") or {}).get("box_body_structure")))
    witnesses = []
    for si, group in enumerate(layout["sets"]):
        for bi, bay in enumerate(group["bays"]):
            for key, row in sorted(bay.get(OCCUPANCY, {}).items()):
                if (row["owner_id"] not in records or row["structure_owner_id"] !=
                        read_box_body_piece_marking_owner(structure, key)):
                    continue
                draft = open_receiving_body_piece_marking_draft(snapshot, key, set_index=si, bay_index=bi)
                owner = read_receiving_body_piece_owner(snapshot, key, set_index=si, bay_index=bi)
                if owner is None or owner.owner_id != draft.owner_id or not draft.saved_marks:
                    raise ValueError("ROOT_MARKING_OWNER_STALE")
                witnesses.append(ReceivingBodyPieceExportWitness(si, bi, owner,
                    draft.receipt.source.selected_key, draft.saved_marks))
    return tuple(witnesses)


def _replayed_scope_marking_scene(snapshot, draft, actual_geometry, canonical):
    """Re-derive original receiver-owned Joint/Pairing marks, not user's ink.

    The bound FinalScene can already include the automatic inner-door datum
    lines and left pairing symbol, unlike the saved single-stock replay.
    Replace only the verified target stock in an isolated copy, then run the
    very same Engine owners used by the manufacturing resolver. Never accept
    additional MARKING by layer, color, metadata alone, or approximate length.
    """
    from .manufacturing_scene_access import owner_render_data, replace_owner_render_data
    from .assembly_geometry import build_joint_world_geometry
    from .receiving_joint_marking import resolve_receiving_joint_markings
    from .receiving_pairing_marking import resolve_receiving_pairing_marking

    clean = replace_owner_render_data(actual_geometry, draft.part_key, canonical)
    dims = tuple(float(snapshot[k]) for k in ("w", "h", "d"))
    thickness = float(snapshot["t"])
    world = build_joint_world_geometry(clean.parts, dims, thickness)
    joined = resolve_receiving_joint_markings(
        snapshot, clean, dimensions=dims, sheet_thickness=thickness,
        cabinet_family="受電箱", world_geometry=world,
    )
    paired = resolve_receiving_pairing_marking(snapshot, joined.geometry, world_geometry=world)
    expected = owner_render_data(paired.geometry, draft.part_key)
    if expected is None:
        raise ValueError("RECEIVING_BODY_PIECE_SAVED_SOURCE_MISMATCH")
    return expected.scene


def _require_actual_scope_stock(snapshot, draft, actual_geometry, *, set_index, bay_index):
    from . import manufacturing_api as api
    from .operator_selected_marking_receipt import _source_sha256
    from .physical_sheet_editor_context import resolve_box_body_piece_manufacturing_witness
    from .receiving_layout import project_receiving_bay_legacy_aliases

    physical, actual = resolve_box_body_piece_manufacturing_witness(actual_geometry, draft.part_key)
    selected = api.open_selected_physical_marking_preview(actual_geometry, physical)
    canonical = draft.receipt.context.render_data
    projected = project_receiving_bay_legacy_aliases(snapshot, set_index=set_index, bay_index=bay_index)
    # Diagnose the exact failed authority check without changing any one of
    # the conditions or substituting a saved stock render for the real Bay.
    comparisons = {
        "physical_key": physical == draft.receipt.source.selected_key,
        "render_identity": selected._render is actual,
        "scene": actual.scene == canonical.scene,
        "material": actual.material.equals(canonical.material),
        "fold_guides": actual.fold_guides == canonical.fold_guides,
        "topology": actual.unfolded_topology == canonical.unfolded_topology,
        "source_sha": _source_sha256(projected, selected) == draft.source_sha256,
    }
    failed = tuple(key for key, equal in comparisons.items() if not equal)
    if failed == ("scene",):
        # The original saved-stock seal deliberately covers CUTTING/BEND,
        # not automatic assembly ink. Prove every original mark by replay.
        # Any other mismatch remains an immediate hard rejection.
        if _replayed_scope_marking_scene(projected, draft, actual_geometry, canonical) == actual.scene:
            failed = ()
    if failed:
        from collections import Counter
        import logging
        a = Counter(map(repr, actual.scene.primitives))
        b = Counter(map(repr, canonical.scene.primitives))
        logging.getLogger(__name__).warning(
            "RECEIVING_BODY_PIECE_SAVED_SOURCE_MISMATCH: scope=%s/%s %s mismatches=%s "
            "actual_bounds=%s saved_bounds=%s actual_area=%s saved_area=%s "
            "actual_only=%s saved_only=%s",
            set_index, bay_index, draft.part_key, failed, actual.material.bounds, canonical.material.bounds,
            actual.material.area, canonical.material.area,
            tuple((a-b).items())[:8], tuple((b-a).items())[:8],
        )
        raise ValueError("RECEIVING_BODY_PIECE_SAVED_SOURCE_MISMATCH")
    return actual, selected


def apply_scoped_body_piece_export(snapshot, actual_geometry, render, witness):
    """Replay saved stock, prove the bound live Bay stock, add ink after EAR."""
    from . import manufacturing_api as api
    from .operator_physical_sheet_marking_preview import project_selected_physical_marking_features
    from .sheetmetal_drawing import DrawingScene
    from .operator_manual_marking_batch import _has_saved_manual_intent
    from dataclasses import replace

    si, bi, owner = witness.set_index, witness.bay_index, witness.owner
    require_receiving_body_piece_owner(snapshot, owner, set_index=si, bay_index=bi)
    draft = open_receiving_body_piece_marking_draft(snapshot, owner.part_key, set_index=si, bay_index=bi)
    if (draft.owner_id != owner.owner_id or draft.source_sha256 != owner.source_sha256
            or draft.saved_marks != witness.features):
        raise ValueError("ROOT_MARKING_SOURCE_STALE")
    actual, selected = _require_actual_scope_stock(
        snapshot, draft, actual_geometry, set_index=si, bay_index=bi,
    )
    if selected.selected_key != witness.physical_key:
        raise ValueError("RECEIVING_BODY_PIECE_SAVED_SOURCE_MISMATCH")
    # All original ordinary DXF gates continue to apply to the exact stock
    # plus the original verified EAR scene, before introducing owner ink.
    if (_has_saved_manual_intent(render) or not render.material.equals(actual.material)
            or render.fold_guides != actual.fold_guides
            or render.unfolded_topology != actual.unfolded_topology
            or tuple(render.scene.primitives[:len(actual.scene.primitives)]) != tuple(actual.scene.primitives)):
        raise ValueError("RECEIVING_BODY_PIECE_EAR_SOURCE_MISMATCH")
    api._require_single_part_dxf_source(render)
    ink = project_selected_physical_marking_features(selected, witness.features, _allow_shapes=True)
    return replace(render, scene=DrawingScene([*render.scene.primitives, *ink]))


SCOPED_BODY_PIECE_PHYSICAL_EXPORT_MODE = "逐連逐片(箱身打標)"


def supports_scoped_body_piece_physical_export_mode(snapshot):
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    if not is_receiving_snapshot(snapshot) or snapshot.get("active_mode","set_bay") != "set_bay":
        return False
    if not snapshot.get("receiving_layout"):
        return False
    layout = normalize_receiving_layout(snapshot["receiving_layout"])
    return bool(selected_scoped_body_piece_marking_keys(snapshot))


def normalize_scoped_body_piece_export_mode(snapshot, flags, mode):
    """Explicit normal per-Bay selection; never silently change grouped intent."""
    if mode != SCOPED_BODY_PIECE_PHYSICAL_EXPORT_MODE:
        return mode
    from .manufacturing_export_selection import normalize_operator_selected_export_flags
    enabled = normalize_operator_selected_export_flags(flags)
    if (not supports_scoped_body_piece_physical_export_mode(snapshot)
            or not enabled.get("box_body") or any(v for k,v in enabled.items() if k!="box_body")):
        raise ValueError("請只選箱身，並確認多Bay實體打標來源。")
    return None


def selected_receiving_body_piece_marking_scope(snapshot, part_key, *, current_workspace):
    from .cabinet_types.receiving import is_receiving_snapshot
    from .receiving_layout import normalize_receiving_layout
    from .receiving_upper_inner_side_frame_owner import selected_receiving_side_frame_scope
    if part_key not in _SIDE_BACK_PIECES or not is_receiving_snapshot(snapshot):
        return None
    if snapshot.get("active_mode","set_bay") != "set_bay" or "receiving_quantity_box" in snapshot:
        return None
    if not snapshot.get("receiving_layout"):
        return None
    layout = normalize_receiving_layout(snapshot["receiving_layout"])
    if (sum(len(g["bays"]) for g in layout["sets"]) <= 1
            and not any(key==part_key for key,_ in active_scoped_body_piece_occupants(snapshot))):
        return None
    scope = selected_receiving_side_frame_scope(snapshot)
    if (scope is None or not isinstance(current_workspace, Mapping)
            or current_workspace.get("active_mode","set_bay") != "set_bay"
            or normalize_receiving_layout(current_workspace.get("receiving_layout")) != layout):
        raise ValueError("ROOT_MARKING_OWNER_STALE")
    return scope


def open_selected_receiving_body_piece_marking_draft(snapshot, part_key, scope, *, bound_geometry, current_workspace):
    from .manufacturing_export_selection import require_receiving_bound_bay_export_geometry
    if scope is None or selected_receiving_body_piece_marking_scope(
        snapshot,part_key,current_workspace=current_workspace) != scope:
        raise ValueError("ROOT_MARKING_OWNER_STALE")
    si, bi, _, _ = scope
    actual = require_receiving_bound_bay_export_geometry(bound_geometry,snapshot["receiving_layout"],
        set_index=si,bay_index=bi)
    draft = open_receiving_body_piece_marking_draft(snapshot,part_key,set_index=si,bay_index=bi)
    _require_actual_scope_stock(snapshot,draft,actual,set_index=si,bay_index=bi)
    return draft
