# -*- coding: utf-8 -*-
"""Pure application adapter for Receiving Set/Bay editing.

The canonical project authority remains ``receiving_layout``.  This adapter owns
only UI selection plus destructive-confirmation bookkeeping; it never mirrors a
second persisted topology.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping

from ae_engine import manufacturing_api

def normalize_receiving_layout(layout):
    """Legacy monkeypatch-compatible function; Engine owns normalization."""
    return manufacturing_api.normalize_receiving_layout(layout)


class ReceivingDestructiveEditConfirmationRequired(RuntimeError):
    def __init__(self, stable_ids: Iterable[str]):
        self.stable_ids = tuple(str(value) for value in stable_ids)
        super().__init__(
            "Receiving destructive tail edit requires confirmation: "
            + ", ".join(self.stable_ids)
        )


def receiving_layout_stable_ids(layout: Mapping[str, object]) -> tuple[str, ...]:
    """GUI compatibility: request authoritative Set/Bay/Joint IDs from Engine."""
    return manufacturing_api.receiving_layout_stable_ids(layout)


def _operator_integer(value, name):
    """Forward raw Set/Bay/Joint source to the canonical Engine validator."""
    return manufacturing_api.normalize_receiving_operator_topology_integer(
        value, name=name,
    )


@dataclass(frozen=True)
class ReceivingSelection:
    set_index: int = 0
    bay_index: int = 0


class ReceivingSetBayAdapter:
    """Selection/edit facade over one canonical ReceivingLayout value."""

    def __init__(
        self,
        layout: Mapping[str, object],
        *,
        persisted_ids: Iterable[str] = (),
        confirm_destructive: Callable[[tuple[str, ...]], bool] | None = None,
    ) -> None:
        self._layout = normalize_receiving_layout(layout)
        self._selection = ReceivingSelection()
        self._persisted_ids = {str(value) for value in persisted_ids}
        self._session_dirty_ids: set[str] = set()
        self._confirm_destructive = confirm_destructive
        self._nfb_undo_receipts = []  # transient transaction history, not persisted

    @property
    def layout(self) -> dict[str, object]:
        return deepcopy(self._layout)

    @property
    def selection(self) -> ReceivingSelection:
        return self._selection

    def commit_scoped_body_piece_layout(self, expected, candidate, scope):
        """Transport the Engine-prepared identity-only layout in one assignment."""
        # Both layouts are complete, validated Engine results. This port
        # owns only the layout value and selection, not marking authority.
        if self._layout != expected or (self._selection.set_index, self._selection.bay_index) != scope[:2]:
            raise ValueError("ROOT_MARKING_WORKSPACE_STALE")
        normalized = normalize_receiving_layout(candidate)
        self._layout = normalized
        return self.layout

    def visible_set_numbers(self) -> tuple[int, ...]:
        """Existing Sets plus exactly one progressive next-Set affordance."""
        count = len(self._layout["sets"])
        return tuple(range(1, count + 2))

    def bay_count(self, set_index: int | None = None) -> int:
        index = (self._selection.set_index if set_index is None
                 else _operator_integer(set_index, "Set index"))
        if not 0 <= index < len(self._layout["sets"]):
            raise IndexError("Receiving Set index out of range")
        return len(self._layout["sets"][index]["bays"])

    def select_set(self, set_number: int) -> bool:
        wanted = _operator_integer(set_number, "Set number")
        existing = len(self._layout["sets"])
        if wanted < 1 or wanted > existing + 1:
            raise IndexError("Receiving Set selection is not progressively available")
        created = wanted == existing + 1
        if created:
            self._layout = manufacturing_api.append_receiving_set(self._layout)
        self._selection = ReceivingSelection(set_index=wanted - 1, bay_index=0)
        return created

    def select_bay(self, bay_number: int) -> None:
        wanted = _operator_integer(bay_number, "Bay number")
        count = self.bay_count()
        if wanted < 1 or wanted > count:
            raise IndexError("Receiving Bay selection out of range")
        self._selection = ReceivingSelection(
            set_index=self._selection.set_index,
            bay_index=wanted - 1,
        )

    def current_bay(self) -> dict[str, object]:
        return deepcopy(
            self._layout["sets"][self._selection.set_index]["bays"][self._selection.bay_index]
        )

    def mark_current_bay_dirty(self) -> None:
        self._session_dirty_ids.add(str(self.current_bay()["stable_id"]))

    def mark_clean(self) -> None:
        self._persisted_ids = set(receiving_layout_stable_ids(self._layout))
        self._session_dirty_ids.clear()

    def _confirm_if_required(self, removed: tuple[str, ...]) -> None:
        protected = tuple(
            stable_id
            for stable_id in removed
            if stable_id in self._persisted_ids or stable_id in self._session_dirty_ids
        )
        if not protected:
            return
        if self._confirm_destructive is None:
            raise ReceivingDestructiveEditConfirmationRequired(protected)
        # Deleting already saved or edited NFB/Receiving Bay data is
        # destructive. Non-boolean callback values (e.g. 1 or "yes") must
        # never be coerced into operator authorization.
        if self._confirm_destructive(protected) is not True:
            raise ReceivingDestructiveEditConfirmationRequired(protected)

    def apply_set_delta(self, delta: int) -> bool:
        """Commit an Engine Set +/- only after destructive removal consent.

        No physical Set/Bay/Joints or GUI selection/bookkeeping is changed
        when validation fails, the operator declines deletion, or the current
        Set count is already at its minimum.
        """
        candidate, removed, changed = (
            manufacturing_api.adjust_receiving_operator_set_count_with_removed_ids(
                self._layout, delta=delta,
            )
        )
        if not changed:
            return False
        self._confirm_if_required(removed)
        self._layout = candidate
        self._persisted_ids.difference_update(removed)
        self._session_dirty_ids.difference_update(removed)
        selected_set = min(self._selection.set_index, len(candidate["sets"]) - 1)
        selected_bay = min(
            self._selection.bay_index,
            len(candidate["sets"][selected_set]["bays"]) - 1,
        )
        self._selection = ReceivingSelection(
            set_index=selected_set, bay_index=selected_bay,
        )
        return True

    def set_bay_count(self, bay_count: int) -> None:
        wanted = _operator_integer(bay_count, "Bay count")
        candidate, removed = manufacturing_api.resize_receiving_operator_topology_with_removed_ids(
            self._layout, set_index=self._selection.set_index, bay_count=wanted,
        )
        # No saved-ID/dirty/selection change before Engine validation and consent.
        self._confirm_if_required(removed)
        self._layout = candidate
        self._persisted_ids.difference_update(removed)
        self._session_dirty_ids.difference_update(removed)
        new_count = len(candidate["sets"][self._selection.set_index]["bays"])
        self._selection = ReceivingSelection(
            set_index=self._selection.set_index,
            bay_index=min(self._selection.bay_index, new_count - 1),
        )

    def set_set_count(self, set_count: int) -> None:
        wanted = _operator_integer(set_count, "Set count")
        candidate, removed = manufacturing_api.resize_receiving_operator_topology_with_removed_ids(
            self._layout, set_count=wanted,
        )
        self._confirm_if_required(removed)
        self._layout = candidate
        self._persisted_ids.difference_update(removed)
        self._session_dirty_ids.difference_update(removed)
        set_index = min(self._selection.set_index, wanted - 1)
        bay_index = min(
            self._selection.bay_index,
            len(candidate["sets"][set_index]["bays"]) - 1,
        )
        self._selection = ReceivingSelection(set_index=set_index, bay_index=bay_index)

    def resize_connections(self, set_index: int, delta: int) -> bool:
        """Stage cross-Set +/- via Engine; commit selection only on approval."""
        index = _operator_integer(set_index, "Set index")
        step = _operator_integer(delta, "Bay delta")
        candidate, removed, changed = (
            manufacturing_api.resize_receiving_operator_connections_by_delta_with_removed_ids(
                self._layout, set_index=index, delta=step,
            )
        )
        if not changed:
            return False
        # A source failure or denied removal must preserve the *previous*
        # visible selection as well as the exact protected physical IDs.
        self._confirm_if_required(removed)
        self._layout = candidate
        self._persisted_ids.difference_update(removed)
        self._session_dirty_ids.difference_update(removed)
        self._selection = ReceivingSelection(set_index=index, bay_index=0)
        return True

    def apply_dimensions_to_bays(self, set_index, bay_indices, *, width, height, depth, expected_count):
        """Forward the operator's highlighted dimensions to canonical Engine."""
        candidate, changed_ids = manufacturing_api.apply_receiving_bay_dimensions(
            self._layout, set_index, bay_indices, width=width, height=height,
            depth=depth, expected_count=expected_count,
        )
        if changed_ids:
            self._layout = candidate
            self._session_dirty_ids.update(changed_ids)
        return len(changed_ids)

    def update_current_bay(self, **changes: object) -> bool:
        before = self.current_bay()
        updated = manufacturing_api.update_receiving_bay(
            self._layout,
            set_index=self._selection.set_index,
            bay_index=self._selection.bay_index,
            **changes,
        )
        after = updated["sets"][self._selection.set_index]["bays"][self._selection.bay_index]
        changed = dict(before) != dict(after)
        self._layout = updated
        if changed:
            self.mark_current_bay_dirty()
        return changed

    def rename_bay(self, set_index: int, bay_index: int, panel_name: str) -> bool:
        """Commit one named Bay via public Engine API; preserve current selection."""
        # Let Engine validate physical Set/Bay identity and the proposed name
        # before Python list indexing can alias bool or read a stale Bay.
        candidate = manufacturing_api.rename_receiving_panel(
            self._layout, set_index=set_index, bay_index=bay_index,
            panel_name=panel_name,
        )
        before = self._layout["sets"][set_index]["bays"][bay_index]["panel_name"]
        after = candidate["sets"][set_index]["bays"][bay_index]["panel_name"]
        self._layout = candidate
        if after != before:
            self._session_dirty_ids.add(
                str(candidate["sets"][set_index]["bays"][bay_index]["stable_id"])
            )
        return after != before

    def update_setting(self, kind, value):
        """Single-Bay editor can also change every sibling sharing its ref."""
        candidate, affected_ids = (
            manufacturing_api.edit_receiving_shared_setting_for_bays_with_affected_ids(
                self._layout, set_index=self.selection.set_index,
                bay_indices=(self.selection.bay_index,), kind=kind, value=value,
            )
        )
        self._layout = candidate
        self._session_dirty_ids.update(affected_ids)

    def apply_setting_to_bays(self, kind, value, bay_indices):
        """Submit operator selection; Engine owns linked physical Bay impact."""
        candidate, affected_ids = (
            manufacturing_api.edit_receiving_shared_setting_for_bays_with_affected_ids(
                self._layout, set_index=self.selection.set_index,
                bay_indices=bay_indices, kind=kind, value=value,
            )
        )
        self._layout = candidate
        self._session_dirty_ids.update(affected_ids)
        return bool(affected_ids)

    def share_setting(self, kind, bay_indices):
        """GUI never infers which physical Bay refs were linked by Engine."""
        candidate, affected_ids = (
            manufacturing_api.share_receiving_shared_setting_with_affected_ids(
                self._layout, set_index=self.selection.set_index,
                source_bay_index=self.selection.bay_index,
                bay_indices=bay_indices, kind=kind,
            )
        )
        self._layout = candidate
        self._session_dirty_ids.update(affected_ids)

    def share_and_update_setting(self, kind, value, bay_indices):
        """One Hole Editor save is one complete Engine source transaction."""
        indices = tuple(bay_indices)
        candidate, affected_ids = (
            manufacturing_api.share_and_edit_receiving_shared_setting_with_affected_ids(
                self._layout, set_index=self.selection.set_index,
                bay_indices=indices,
                source_bay_index=indices[0] if indices else self.selection.bay_index,
                kind=kind, value=value,
            )
        )
        self._layout = candidate
        self._session_dirty_ids.update(affected_ids)

    def unlink_setting(self, kind):
        """Consume the Engine's exact former physical link group on unlink."""
        candidate, affected_ids = (
            manufacturing_api.unlink_receiving_shared_setting_with_affected_ids(
                self._layout, set_index=self.selection.set_index,
                bay_index=self.selection.bay_index, kind=kind,
            )
        )
        if not affected_ids:
            return False
        self._layout = candidate
        self._session_dirty_ids.update(affected_ids)
        return True

    def set_brand(self, brand):
        """Consume Engine Set brand transaction and complete physical dirty scope."""
        candidate, changed, affected_ids = manufacturing_api.update_receiving_one_set_nfb_parent_brand_with_affected_ids(
            self._layout, self.selection.set_index, brand,
        )
        if changed:
            self._layout = candidate
            self._session_dirty_ids.update(affected_ids)
        return changed

    def apply_candidate_to_bays(self, role, set_index, bay_indices, features, *, version_id=None):
        """Forward highlighted Head/Tail Apply to Engine; track GUI dirtiness."""
        candidate, indices, changed_ids = manufacturing_api.apply_receiving_endcap_candidate_to_bays(
            self._layout, role, set_index, bay_indices, features,
            version_id=version_id,
        )
        self._layout = candidate
        self._session_dirty_ids.update(changed_ids)
        return indices

    def apply_quantity_configuration(self, role, library, quantities, assigned, *,
                                     expected_counts=None):
        """Commit the Engine Head/Tail Bay allocation; update GUI dirty IDs."""
        candidate, changed_ids = manufacturing_api.apply_receiving_endcap_quantity_configuration(
            self._layout, role, library, quantities, assigned,
            expected_counts=expected_counts,
        )
        self._layout = candidate
        self._session_dirty_ids.update(changed_ids)
        return len(changed_ids)

    def apply_inner_door_candidate_to_bays(self, config, set_index, bay_indices, *, version_id=None):
        """Forward operator Apply to the public Engine; track only GUI dirty IDs."""
        candidate, selected, ids = manufacturing_api.apply_receiving_inner_door_candidate_to_bays(
            self._layout, config, set_index, bay_indices, version_id=version_id,
        )
        self._layout = candidate
        self._session_dirty_ids.update(ids)
        return selected

    def mark_live_version_for_bays(self, role, set_index, bay_indices):
        """Forward Live Apply provenance transition; update GUI dirty marks."""
        candidate, indices, changed_ids = manufacturing_api.mark_receiving_bays_live_version(
            self._layout, role, set_index, bay_indices,
        )
        self._layout = candidate
        self._session_dirty_ids.update(changed_ids)
        return indices

    def apply_inner_door_quantity_configuration(
            self, library, quantities, assigned, *, expected_counts=None):
        """Submit operator allocation to Engine; retain only GUI dirty tracking."""
        candidate, changed_ids = manufacturing_api.apply_receiving_inner_door_quantity_configuration(
            self._layout, library, quantities, assigned,
            expected_counts=expected_counts,
        )
        self._layout = candidate
        self._session_dirty_ids.update(changed_ids)
        return len(changed_ids)


    def _nfb_apply_outcome(self, outcome):
        """Commit an already validated, atomically prepared NFB transaction."""
        if outcome.changed:
            self._layout = outcome.layout
            self._nfb_undo_receipts.append(outcome.receipt)
            self._session_dirty_ids.update(
                change.stable_id for change in outcome.receipt.changes
            )
        return outcome

    def submit_nfb_to_bays(
        self, *, set_index, bay_indices, version_id, configs, evidence, confirm,
    ):
        return self._nfb_apply_outcome(manufacturing_api.submit_receiving_nfb_bays(
            self._layout, set_index=set_index, bay_indices=bay_indices,
            version_id=version_id, configs=configs, evidence=evidence,
            confirm=confirm,
        ))

    def copy_submitted_nfb_to_bay(
        self, *, set_index, source_bay_index, target_bay_index,
        version_id, target_config, evidence, confirm,
    ):
        return self._nfb_apply_outcome(manufacturing_api.copy_receiving_submitted_nfb_bay(
            self._layout, set_index=set_index,
            source_bay_index=source_bay_index, target_bay_index=target_bay_index,
            version_id=version_id, target_config=target_config,
            evidence=evidence, confirm=confirm,
        ))

    def restore_nfb_unconfigured(self, *, set_index, bay_indices, confirm):
        return self._nfb_apply_outcome(manufacturing_api.restore_receiving_nfb_bays_unconfigured(
            self._layout, set_index=set_index, bay_indices=bay_indices,
            confirm=confirm,
        ))

    @property
    def nfb_can_undo(self):
        return bool(self._nfb_undo_receipts)

    def undo_last_nfb_transaction(self):
        if not self._nfb_undo_receipts:
            raise ValueError("沒有可復原的內門 NFB 操作")
        receipt = self._nfb_undo_receipts[-1]
        restored = manufacturing_api.undo_receiving_nfb_transaction(self._layout, receipt)
        self._layout = restored
        self._nfb_undo_receipts.pop()
        self._session_dirty_ids.update(change.stable_id for change in receipt.changes)
        return receipt

    def set_global_brand(self, brand):
        """Commit Engine all-Set brand and its exact dirty physical IDs."""
        candidate, changed, affected_ids = manufacturing_api.update_receiving_all_set_nfb_parent_brand_with_affected_ids(
            self._layout, brand,
        )
        if changed:
            self._layout = candidate
            self._session_dirty_ids.update(affected_ids)
        return changed

    def current_joint_editability(self, joint_index: int) -> dict[str, bool]:
        index = _operator_integer(joint_index, "Joint index")
        return manufacturing_api.receiving_joint_alignment_editability(
            self._layout,
            set_index=self._selection.set_index,
            joint_index=index,
        )

    def update_joint_alignment(
        self,
        joint_index: int,
        *,
        depth_alignment: object | None = None,
        height_alignment: object | None = None,
    ) -> None:
        index = _operator_integer(joint_index, "Joint index")
        candidate, affected_ids = (
            manufacturing_api.update_receiving_joint_alignment_with_affected_ids(
                self._layout,
                set_index=self._selection.set_index,
                joint_index=index,
                depth_alignment=depth_alignment,
                height_alignment=height_alignment,
            )
        )
        if affected_ids:
            self._layout = candidate
            self._session_dirty_ids.update(affected_ids)

    def project_current_bay(self, snapshot: Mapping[str, object]) -> dict[str, object]:
        payload = deepcopy(dict(snapshot or {}))
        payload["receiving_layout"] = self.layout
        return manufacturing_api.project_receiving_bay_legacy_aliases(
            payload,
            set_index=self._selection.set_index,
            bay_index=self._selection.bay_index,
            validate_common=True,
        )
    def project_manufacturing_readiness(
        self,
        failures: Iterable[manufacturing_api.ReceivingManufacturingFailure] = (),
    ) -> tuple[dict[str, object], ...]:
        """Project READY/BLOCKED diagnostics without becoming validity authority."""
        report = manufacturing_api.evaluate_receiving_manufacturing_readiness(self._layout, failures)
        return manufacturing_api.receiving_readiness_projection(report)



class ReceivingSwitchProjectionAdapter:
    """舊套／連 controls facade；唯一資料為 ReceivingSetBayAdapter。"""
    def __init__(self, adapter):
        self.adapter = adapter

    @property
    def layout(self):
        return self.adapter.layout

    @property
    def brand(self):
        selected = self.adapter.layout["sets"][self.adapter.selection.set_index]
        return selected.get("switch_brand", "士林")

    def connection_counts(self):
        return tuple(len(row["bays"]) for row in self.adapter.layout["sets"])

    def connection_count(self, index):
        index = _operator_integer(index, "Set index")
        counts = self.connection_counts()
        if not 0 <= index < len(counts):
            raise IndexError("Receiving Set index out of range")
        return counts[index]

    def set_brand(self, brand):
        brand = manufacturing_api.require_receiving_operator_brand(brand)
        return self.adapter.set_brand(brand)

    def add_layer(self):
        return self.adapter.apply_set_delta(1)

    def remove_layer(self):
        return self.adapter.apply_set_delta(-1)

    def resize_connections(self, index, delta):
        # The Engine determines the effective topology and removed physical IDs.
        # The GUI keeps its previous selection until validation and approval.
        return self.adapter.resize_connections(index, delta)
