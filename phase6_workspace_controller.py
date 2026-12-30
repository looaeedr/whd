# -*- coding: utf-8 -*-
"""Phase6 主 GUI committed workspace 的單一所有權模組。"""
from __future__ import annotations

from copy import deepcopy
from typing import Mapping

from phase6_workspace_state import PART_ORDER, SharedWorkspaceState, normalize_existing_parts
from phase6_quantity_model import QuantityModel
from ae_engine import manufacturing_api


# The same Engine-owned physical presence defaults seed both GUI workspaces.
DEFAULT_EXISTING_PARTS = set(manufacturing_api.DEFAULT_OPERATOR_EXISTING_PARTS)


class Phase6WorkspaceController:
    """保存 Main committed workspace lifecycle；共同 invariant 委派 shared core。"""

    def __init__(self, *, default_existing_parts=None) -> None:
        defaults = DEFAULT_EXISTING_PARTS if default_existing_parts is None else default_existing_parts
        self._fallback_existing_parts = set(normalize_existing_parts(defaults))
        self._authoritative = False
        self._active_mode = None
        self._quantity_model = None
        self._receiving_quantity_box = None
        self._receiving_layout = None
        self._receiving_mode_session = None
        self._shared_state = SharedWorkspaceState(existing_parts=self._fallback_existing_parts, active_repair="first")
        self._box_body_profile: list | None = None
        self._assembly_placements: dict[str, dict[str, object]] = {}
        self._part_features: dict[str, list] = {}
        self._part_face_features: dict[str, dict] = {}

    @staticmethod
    def _clone(value):
        return deepcopy(value)

    @staticmethod
    def _ordered(existing) -> list[str]:
        return list(normalize_existing_parts(existing))

    @classmethod
    def _normalize_existing(cls, existing) -> list[str]:
        return cls._ordered(existing)

    @property
    def has_authoritative_workspace(self) -> bool:
        return self._authoritative

    @property
    def active_part(self) -> str | None:
        return self._shared_state.active_part

    def raw_existing_parts(self) -> set[str]:
        if self._authoritative:
            return set(self._shared_state.existing_parts)
        return set(self._fallback_existing_parts)

    def current_existing_parts(self, *, indicator_box_enabled: bool = False) -> set[str]:
        if self._authoritative:
            existing = set(self._shared_state.existing_parts)
        else:
            existing = set(self._fallback_existing_parts)
            # Legacy callers may still project an enabled Indicator Box before
            # physical presence has been committed. A false UI hint must never
            # erase presence already owned by this controller.
            if indicator_box_enabled:
                existing.update({"indicator_box", "indicator_door"})
        existing.add("box_body")
        return existing

    def _sync_fallback_into_shared(self) -> None:
        self._shared_state.set_existing_parts(self._fallback_existing_parts, active_repair="first")

    def replace_legacy_existing_parts(self, existing_parts) -> set[str]:
        normalized = set(normalize_existing_parts(existing_parts))
        if self._authoritative:
            self._shared_state.set_existing_parts(normalized, active_repair="first")
        else:
            self._fallback_existing_parts = normalized
            self._sync_fallback_into_shared()
        return self.raw_existing_parts()

    def apply_authoritative_existing_parts(self, existing_parts) -> set[str]:
        """Replace exact physical presence without touching profile stash."""
        self._shared_state.set_existing_parts(existing_parts, active_repair="first")
        self._authoritative = True
        return set(self._shared_state.existing_parts)

    def set_part_presence(self, key: str, present: bool) -> set[str]:
        if self._authoritative:
            self._shared_state.set_part_presence(key, present, active_repair="first")
            return set(self._shared_state.existing_parts)
        candidate = str(key or "").strip()
        if not candidate:
            raise ValueError("板件名稱不得為空")
        if present:
            self._fallback_existing_parts.add(candidate)
        elif candidate != "box_body":
            self._fallback_existing_parts.discard(candidate)
        self._fallback_existing_parts.add("box_body")
        self._sync_fallback_into_shared()
        return set(self._fallback_existing_parts)

    def _repair_active_part(self) -> None:
        existing = self._shared_state.existing_parts if self._authoritative else tuple(normalize_existing_parts(self._fallback_existing_parts))
        self._shared_state.set_existing_parts(existing, active_repair="first")

    def set_active_part(self, key: str | None) -> str | None:
        # Existing committed-owner compatibility: invalid explicit hints do not
        # escape presence and repair to the first canonical part.
        return self._shared_state.set_active_part(key, invalid="first")

    def set_box_body_profile(self, profile) -> list | None:
        self._box_body_profile = None if profile is None else self._clone(list(profile))
        return self.box_body_profile()

    def box_body_profile(self) -> list | None:
        return self._clone(self._box_body_profile)

    def set_box_body_structure_state(self, state) -> dict:
        return self._shared_state.set_box_body_structure_state(state)

    def box_body_structure_state(self) -> dict:
        return self._shared_state.box_body_structure_state()

    def part_profiles_snapshot(self) -> dict:
        return self._shared_state.part_profiles_snapshot()

    def profile_for(self, key: str):
        return self._shared_state.profile_for(key)

    @property
    def quantity_model(self):
        return self._quantity_model

    def reset_receiving_mode_session(self):
        self._receiving_mode_session = None

    def adopt_receiving_mode_session(self, session):
        self._receiving_mode_session = session

    def receiving_mode_session(self, snapshot):
        from phase6_receiving_modes import ReceivingModeSession
        if self._receiving_mode_session is None:
            self._receiving_mode_session = ReceivingModeSession(snapshot)
        return self._receiving_mode_session

    def commit_workspace(self, workspace: Mapping[str, object]) -> dict:
        # Prepare every candidate through the existing Engine owners before
        # replacing the committed UI state. An invalid physical owner must not
        # clear the live quantity model or leave a half-changed mode.
        raw = dict(workspace or {})
        quantity = None
        if raw.get("quantity") is not None:
            quantity = QuantityModel.from_payload(raw["quantity"])
        active_mode = self._active_mode
        next_quantity = self._quantity_model
        if "active_mode" in raw:
            requested_mode = raw["active_mode"]
            if (requested_mode == "quantity" and quantity is None
                    and active_mode != "quantity"):
                raise ValueError("切換數量模式必須提供 quantity 權威資料")
            active_mode = requested_mode
            if requested_mode != "quantity":
                next_quantity = None
            elif quantity is not None:
                next_quantity = quantity
        elif quantity is not None:
            active_mode = "quantity"
            next_quantity = quantity
        receiving_layout = self._receiving_layout
        if "receiving_layout" in raw:
            receiving_layout = self._clone(raw.get("receiving_layout"))
        elif "active_mode" in raw and active_mode == "quantity":
            receiving_layout = None
        receiving_quantity_box = self._receiving_quantity_box
        if "receiving_quantity_box" in raw:
            receiving_quantity_box = self._clone(raw.get("receiving_quantity_box"))
        elif "active_mode" in raw and active_mode != "quantity":
            receiving_quantity_box = None
        existing = raw.get("existing_parts") if "existing_parts" in raw else (
            self._shared_state.existing_parts if self._authoritative else self._fallback_existing_parts
        )
        profiles = raw.get("part_profiles") if "part_profiles" in raw else self._shared_state.part_profiles_snapshot()
        structure = raw.get("box_body_structure") if "box_body_structure" in raw else self._shared_state.box_body_structure_state()
        prior_shared = self._shared_state.snapshot()
        shared = SharedWorkspaceState(
            existing_parts=existing, active_part=raw.get("active_part"),
            part_profiles=profiles, box_body_structure=structure,
            custom_parts=raw.get("custom_parts", prior_shared.get("custom_parts")),
            root_marking_store=raw.get(manufacturing_api.ROOT_MARKING_STORE_KEY,
                                       prior_shared.get(manufacturing_api.ROOT_MARKING_STORE_KEY)),
            root_occupancy=raw.get(manufacturing_api.ROOT_PHYSICAL_OCCUPANCY_KEY,
                                   prior_shared.get(manufacturing_api.ROOT_PHYSICAL_OCCUPANCY_KEY)),
            active_repair="first",
        )
        box_profile = self._box_body_profile
        if "box_body_profile" in raw:
            profile = raw.get("box_body_profile")
            box_profile = None if profile is None else self._clone(list(profile))
        placements = self._assembly_placements
        if "assembly_placements" in raw:
            placements = self._clone(dict(raw.get("assembly_placements") or {}))
        features = self._part_features
        if "part_features" in raw:
            features = self._clone(dict(raw.get("part_features") or {}))
        face_features = self._part_face_features
        if "part_face_features" in raw:
            face_features = self._clone(dict(raw.get("part_face_features") or {}))
        if "part_features" in raw and next_quantity is not None and "quantity" not in raw:
            # Preserve the actual live version owner for a partial publication.
            # Both role lists are validated by QuantityModel before it writes.
            next_quantity.replace_selected_features({
                part: features[part] for part in ("head", "tail") if part in features
            })
        self._active_mode = active_mode
        self._quantity_model = next_quantity
        self._receiving_layout = receiving_layout
        self._receiving_quantity_box = receiving_quantity_box
        self._shared_state = shared
        self._authoritative = True
        self._box_body_profile = box_profile
        self._assembly_placements = placements
        self._part_features = features
        self._part_face_features = face_features
        return self.workspace_snapshot()

    def clear_authoritative_workspace(self) -> None:
        self._authoritative = False
        self._active_mode = None
        self._quantity_model = None
        self._receiving_quantity_box = None
        self._receiving_layout = None
        self._receiving_mode_session = None
        self._shared_state = SharedWorkspaceState(existing_parts=self._fallback_existing_parts, active_repair="first")
        self._box_body_profile = None
        self._assembly_placements = {}
        self._part_features = {}
        self._part_face_features = {}

    def assembly_placements_snapshot(self) -> dict[str, dict[str, object]]:
        return self._clone(getattr(self, "_assembly_placements", {}))

    def replace_assembly_placements(self, value: Mapping[str, object] | None) -> dict[str, dict[str, object]]:
        self._assembly_placements = self._clone(dict(value or {}))
        return self.assembly_placements_snapshot()

    def update_custom_part_metadata(self, key: str, **changes) -> bool:
        """Commit Designer-edited custom metadata to the shared Workspace owner.

        Metadata-only edits must not replace QuantityModel versions, change
        the selected part, or invalidate cabinet manufacturing geometry.
        """
        changed = self._shared_state.update_custom_part(key, **changes)
        if changed:
            self._authoritative = True
        return changed

    def part_features_snapshot(self) -> dict[str, list]:
        result = self._clone(getattr(self, "_part_features", {}))
        if self._quantity_model is not None:
            for part in ("head", "tail"):
                result[part] = self._quantity_model.features_for(part)
        return result

    def replace_part_features(self, value: Mapping[str, object] | None) -> dict[str, list]:
        features = self._clone(dict(value or {}))
        if self._quantity_model is not None:
            self._quantity_model.replace_selected_features({
                part: features[part] for part in ("head", "tail") if part in features
            })
        self._part_features = features
        return self.part_features_snapshot()

    def part_face_features_snapshot(self) -> dict[str, dict]:
        return self._clone(getattr(self, "_part_face_features", {}))

    def replace_part_face_features(self, value: Mapping[str, object] | None) -> dict[str, dict]:
        self._part_face_features = self._clone(dict(value or {}))
        return self.part_face_features_snapshot()

    def workspace_snapshot(self) -> dict:
        if not self._authoritative:
            self._sync_fallback_into_shared()
        result = self._shared_state.snapshot()
        result["box_body_profile"] = self.box_body_profile() or []
        snapshot = {
            "box_body_profile": result["box_body_profile"],
            "box_body_structure": result["box_body_structure"],
            "existing_parts": result["existing_parts"],
            "active_part": result["active_part"],
            "part_profiles": result["part_profiles"],
        }
        if manufacturing_api.ROOT_MARKING_STORE_KEY in result:
            snapshot[manufacturing_api.ROOT_MARKING_STORE_KEY] = result[manufacturing_api.ROOT_MARKING_STORE_KEY]
        if manufacturing_api.ROOT_PHYSICAL_OCCUPANCY_KEY in result:
            snapshot[manufacturing_api.ROOT_PHYSICAL_OCCUPANCY_KEY] = result[manufacturing_api.ROOT_PHYSICAL_OCCUPANCY_KEY]
        if "custom_parts" in result:
            snapshot["custom_parts"] = result["custom_parts"]
        part_features = self.part_features_snapshot()
        if part_features:
            snapshot["part_features"] = part_features
        if getattr(self, "_part_face_features", None):
            snapshot["part_face_features"] = self._clone(self._part_face_features)
        if getattr(self, "_assembly_placements", None):
            snapshot["assembly_placements"] = self._clone(self._assembly_placements)
        if self._active_mode is not None:
            snapshot["active_mode"] = self._active_mode
        if self._quantity_model is not None:
            snapshot["quantity"] = self._quantity_model.snapshot()
        if self._receiving_layout is not None and self._active_mode != "quantity":
            snapshot["receiving_layout"] = self._clone(self._receiving_layout)
        if self._receiving_quantity_box is not None:
            snapshot["receiving_quantity_box"] = self._clone(self._receiving_quantity_box)
        return snapshot

    def legacy_bundle(self) -> dict | None:
        if not self._authoritative:
            return None
        snapshot = self.workspace_snapshot()
        return {
            "existing_parts": snapshot["existing_parts"],
            "active_part": snapshot["active_part"],
            "part_profiles": snapshot["part_profiles"],
        }

    def load_legacy_bundle(self, bundle) -> dict | None:
        if bundle is None:
            self.clear_authoritative_workspace()
            return None
        raw = dict(bundle or {})
        return self.commit_workspace({
            "existing_parts": raw.get("existing_parts", self.raw_existing_parts()),
            "active_part": raw.get("active_part"),
            "part_profiles": raw.get("part_profiles", {}),
            **({"box_body_profile": raw["box_body_profile"]} if "box_body_profile" in raw else {}),
        })
