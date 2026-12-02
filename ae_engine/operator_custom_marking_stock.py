"""Independently verify saved standalone CustomFold stock for later operations.

This source witness does not accept a marking receipt and grants neither a
marking editor nor DXF publication permission. Consumers must revalidate it.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class CustomMarkingStockWitness:
    part_key: str
    owner_id: str
    source_sha256: str

    def assert_current(self, snapshot, geometry):
        """Recompute all proof from current source; a constructed value grants nothing."""
        current = verify_custom_marking_stock(snapshot, self.part_key, geometry)
        if current != self:
            raise ValueError("CUSTOM_MARKING_STOCK_STALE")


def verify_custom_marking_stock(snapshot, part_key, geometry):
    """Rebuild and independently reopen the selected original custom sheet."""
    from collections.abc import Mapping
    from . import manufacturing_api as api
    from .cabinet_types.policy import canonical_family_name
    from .custom_part_catalog import is_custom_part, resolve_custom_part_catalog
    from .manufacturing_legacy_export_guard import has_submitted_nfb_in_current_snapshot
    from .operator_persisted_marking_candidate import require_ordinary_selected_marking_stock, _verify_original
    from .operator_selected_marking_receipt import _require_custom_selected_stock, _source_sha256
    from .receiving_quantity_versions import QuantityModel
    from .workspace_state import resolve_workspace_physical_root_owner

    if not isinstance(snapshot, Mapping) or not is_custom_part(part_key):
        raise ValueError("CUSTOM_MARKING_STOCK_SOURCE_REQUIRED")
    item = resolve_custom_part_catalog(snapshot).get(part_key)
    owner = resolve_workspace_physical_root_owner(snapshot, part_key)
    if (canonical_family_name(snapshot) != "金庫型" or item is None
            or item.get("per_box_count") != 1 or not owner
            or item.get("physical_owner_id") != owner
            or has_submitted_nfb_in_current_snapshot(snapshot)):
        raise ValueError("CUSTOM_MARKING_STOCK_SCOPE_UNSUPPORTED")
    if snapshot.get("quantity") is not None:
        versions = QuantityModel.from_payload(snapshot["quantity"]).snapshot()["versions"]
        if len(versions) != 1 or versions[0]["piece_count"] != 1:
            raise ValueError("CUSTOM_MARKING_STOCK_SCOPE_UNSUPPORTED")
    workspace = snapshot.get("workspace") or {}
    if any(part_key in (row.get("assembly_placements") or {}) for row in (snapshot, workspace)):
        raise ValueError("CUSTOM_MARKING_STOCK_SCOPE_UNSUPPORTED")
    api.resolve_manufacturing_joint_graph(snapshot, snapshot.get("existing_parts", workspace.get("existing_parts", ())))
    selected = require_ordinary_selected_marking_stock(snapshot, geometry, part_key)
    seal = _source_sha256(snapshot, selected)
    _require_custom_selected_stock(snapshot, part_key, owner, selected, seal)
    _verify_original(selected._render)
    return CustomMarkingStockWitness(part_key, owner, seal)


@dataclass(frozen=True)
class CustomPlacementDraft:
    """A placement context revalidated from independent stock, never a receipt."""
    witness: CustomMarkingStockWitness
    snapshot: object
    geometry: object

    @property
    def part_key(self):
        return self.witness.part_key

    @property
    def owner_id(self):
        return self.witness.owner_id

    @property
    def source_sha256(self):
        return self.witness.source_sha256

    @property
    def source(self):
        from .operator_physical_sheet_marking_preview import open_selected_physical_marking_preview
        self.witness.assert_current(self.snapshot, self.geometry)
        return open_selected_physical_marking_preview(self.geometry, self.part_key)

    @property
    def context(self):
        from .custom_fold_api import custom_part_spec, custom_saved_part_inputs
        from .physical_sheet_editor_context import resolve_physical_sheet_editor_context
        profiles, features = custom_saved_part_inputs(self.snapshot, self.part_key)
        spec = custom_part_spec(self.snapshot, self.part_key, profiles=profiles, features=features)
        return resolve_physical_sheet_editor_context(self.part_key, self.source._render, custom_spec=spec)

    @property
    def allowed_tools(self):
        return ("line", "l")

    def validate(self, features):
        from .operator_physical_sheet_marking_preview import open_selected_physical_marking_preview, _validate_selected_marks
        self.witness.assert_current(self.snapshot, self.geometry)
        from .operator_physical_sheet_marking import is_manual_straight_mark
        from .operator_manual_marking_groups import group_parameters, is_manual_group
        rows = tuple(features)
        if any(not is_manual_straight_mark(mark) and
               not (is_manual_group(mark) and group_parameters(mark)["kind"] == "l")
               for mark in rows):
            raise ValueError("CUSTOM_MARKING_LINE_OR_L_REQUIRED")
        selected = open_selected_physical_marking_preview(self.geometry, self.part_key)
        return _validate_selected_marks(selected, rows, allow_shapes=True)


def open_custom_placement_draft(snapshot, part_key, geometry):
    """Create a revalidating placement draft from stock proof alone."""
    witness = verify_custom_marking_stock(snapshot, part_key, geometry)
    return CustomPlacementDraft(witness, snapshot, geometry)


def supports_custom_placement_draft(value):
    """Recognize a draft only after revalidating its independent stock."""
    if not isinstance(value, CustomPlacementDraft):
        return False
    value.witness.assert_current(value.snapshot, value.geometry)
    return True
