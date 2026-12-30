# -*- coding: utf-8 -*-
"""Phase6 主 GUI 專案交易與持久化協調模組。"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping

from ae_engine import manufacturing_api

# Taiwan uses UTC+08:00 with no DST; avoid requiring IANA tzdata on Windows EXE.
TAIPEI_TZ = timezone(timedelta(hours=8))

from phase6_project_session import ProjectSession


SnapshotProvider = Callable[[], Mapping[str, object]]


class Phase6ProjectController:
    """隱藏 ProjectSession ordering 與 .p6fold 持久化規則的深模組。"""

    def __init__(
        self,
        *,
        read_project,
        write_project,
        schema: str,
        clock=None,
        route_wire_pull=False,
    ) -> None:
        self._session = ProjectSession()
        self._read_project = read_project
        self._write_project = write_project
        self._schema = str(schema)
        self._clock = clock or self._default_clock
        self._route_wire_pull = route_wire_pull

    @staticmethod
    def _default_clock() -> str:
        return datetime.now(TAIPEI_TZ).isoformat(timespec="seconds")

    @property
    def project_load_epoch(self) -> int:
        return self._session.load_epoch

    @property
    def project_path(self) -> str | None:
        return self._session.project_path

    @property
    def has_draft(self) -> bool:
        return self._session.has_draft

    def committed_snapshot(self) -> dict | None:
        return self._session.committed_snapshot()

    def loaded_baseline_snapshot(self) -> dict | None:
        return self._session.loaded_baseline_snapshot()

    def draft_snapshot(self) -> dict | None:
        return self._session.draft_snapshot()

    def set_project_path(self, path) -> str | None:
        return self._session.set_project_path(path)

    def capture_committed(self, snapshot: Mapping[str, object]) -> dict:
        return self._session.capture_committed(snapshot)

    def begin_designer(self, snapshot_provider: SnapshotProvider) -> dict:
        if self._session.has_draft:
            raise RuntimeError("Phase6ProjectController 已有 active draft，不能重複開始 3D 交易")
        self._session.capture_committed(snapshot_provider())
        return self._session.begin_draft()

    def cancel_designer(self) -> dict | None:
        return self._session.cancel_draft()

    def confirm_designer(self, committed_snapshot: Mapping[str, object]) -> dict:
        if self._session.has_draft:
            return self._session.commit_draft(committed_snapshot)
        return self._session.capture_committed(committed_snapshot)

    def confirm_wire_pull_rear_fixed_holes(self, *, identity, selected_group_ids) -> dict:
        """Commit the Engine-validated rear pair source through this session."""
        if not self._route_wire_pull:
            raise ValueError("WIRE_PULL_PROJECT_CONTROLLER_ROUTE_REQUIRED")
        if not self._session.has_draft:
            raise RuntimeError("Phase6ProjectController 尚無 active draft，不能確認後蓋配對孔")
        snapshot = self._session.draft_snapshot()
        if not manufacturing_api.is_wire_pull_project_snapshot(snapshot):
            raise ValueError("WIRE_PULL_PROJECT_SOURCE_REQUIRED")
        confirmed = manufacturing_api.confirm_wire_pull_rear_flat_cover_fixed_holes(
            snapshot, identity=identity, selected_group_ids=selected_group_ids,
        )
        return self._session.commit_draft(confirmed)

    @staticmethod
    def _with_active_part_hint(snapshot: Mapping[str, object], active_part_hint=None) -> dict:
        result = deepcopy(dict(snapshot))
        workspace = deepcopy(dict(result.get("workspace") or {}))
        existing = set(result.get("existing_parts") or workspace.get("existing_parts") or ())
        if active_part_hint in existing:
            result["active_part"] = active_part_hint
            workspace["active_part"] = active_part_hint
            result["workspace"] = workspace
        return result

    def build_payload(self, snapshot_provider: SnapshotProvider, *, active_part_hint=None) -> dict:
        if self._session.has_draft:
            snapshot = self._session.snapshot_for_save()
        else:
            snapshot = self._session.capture_committed(snapshot_provider())
        snapshot = self._with_active_part_hint(snapshot, active_part_hint)
        return {
            "schema": self._schema,
            "saved_at": self._clock(),
            "snapshot": snapshot,
            "final_geometry": {},
        }

    def save(self, path, snapshot_provider: SnapshotProvider, *, active_part_hint=None) -> str:
        payload = self.build_payload(snapshot_provider, active_part_hint=active_part_hint)
        target = self._write_project(path, payload)
        self._session.set_project_path(target)
        return str(target)

    def load(self, path) -> tuple[dict, dict]:
        payload = self._read_project(path)
        # Main workbench dispatches this separate preview workspace without
        # replacing its existing legacy Family session or project path.
        if self._route_wire_pull and manufacturing_api.is_wire_pull_project_snapshot(payload["snapshot"]):
            return payload, deepcopy(payload["snapshot"])
        committed = self._session.load_project(path, payload["snapshot"])
        return payload, committed


    def load_wire_pull_preview(self, path, *, snapshot=None):
        """Adopt a validated standard project into its own existing session.

        Main-file routing may supply the already-read snapshot. The standalone
        window uses the same file reader; neither path mutates before replay.
        """
        if snapshot is None:
            snapshot = self._read_project(path)["snapshot"]
        if snapshot.get('wire_pull_standard', {}).get('version') == 38:
            proposal, view, _ = manufacturing_api.project_wire_pull_right_shared_corners_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 37:
            proposal, view, _ = manufacturing_api.project_wire_pull_right_shared_strip_check_source(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 35:
            proposal, view, _, _ = manufacturing_api.project_wire_pull_left_folded_cover_manufacturing_workspace(snapshot)
            renders = tuple((part.part_key,part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') in (8, 34):
            proposal, view, _ = manufacturing_api.project_wire_pull_folded_cover_check_view(snapshot)
            renders = tuple((part.part_key,part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 10:
            proposal, view, _, _ = manufacturing_api.project_wire_pull_head_rear_corner_check_view(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 36:
            proposal, view, _, _ = manufacturing_api.project_wire_pull_tail_rear_corner_check_view(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') in (11, 40):
            proposal, view, _ = manufacturing_api.project_wire_pull_left_shared_opening_strip_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 29:
            proposal, view, _, _ = manufacturing_api.project_wire_pull_opposed_right_seal_manufacturing_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 28:
            proposal, view, _, _ = manufacturing_api.project_wire_pull_opposed_right_seal_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 30:
            proposal, view, _, _, _ = manufacturing_api.project_wire_pull_left_mixed_l_primary_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 31:
            proposal, view, _, _, _ = manufacturing_api.project_wire_pull_left_mixed_l_manufacturing_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') in (32, 33):
            project = (manufacturing_api.project_wire_pull_left_mixed_flat_primary_workspace
                       if snapshot['wire_pull_standard']['version'] == 32
                       else manufacturing_api.project_wire_pull_left_mixed_flat_manufacturing_workspace)
            proposal, view, _, _, _ = project(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 26:
            proposal, view, _, _ = manufacturing_api.project_wire_pull_left_mixed_u_strip_manufacturing_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 25:
            proposal, view, _, _ = manufacturing_api.project_wire_pull_left_mixed_u_strip_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') in (23, 24):
            proposal, view, _, _ = manufacturing_api.project_wire_pull_dual_endcap_fastener_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 14:
            proposal, view, _ = manufacturing_api.project_wire_pull_left_independent_covers_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        elif snapshot.get('wire_pull_standard', {}).get('version') in (19, 21, 22, 27):
            proposal, view, _ = manufacturing_api.project_wire_pull_three_independent_covers_workspace(snapshot)
            renders = tuple((part.part_key, part.render_data) for part in view.geometry.parts)
        else:
            proposal, renders = manufacturing_api.restore_wire_pull_project_snapshot(snapshot)
        committed = self._session.load_project(path, snapshot)
        return committed, proposal, renders

    def resolve_committed_source_geometry(self):
        """Resolve a source-complete committed project through the common API.

        No draft or UI fields participate in this read-only projection.
        Legacy workspaces still supply their established part-input request.
        """
        snapshot = self.committed_snapshot()
        if snapshot is None:
            raise ValueError("MANUFACTURING_COMMITTED_SOURCE_REQUIRED")
        return manufacturing_api.resolve_manufacturing_request(
            manufacturing_api.ManufacturingResolveRequest(input_snapshot=snapshot),
        )

    @staticmethod
    def build_designer_payload(
        *,
        schema: str,
        model: str,
        base_snapshot: Mapping[str, object],
        settings: Mapping[str, object],
        box_whd: Mapping[str, object],
        assembly_type,
        endcap_fw,
        corner_state,
        corner_pair_same,
        owner_workspace: Mapping[str, object],
        workspace: Mapping[str, object],
        box_body_profile,
        assembly_relief,
        final_geometry,
        saved_at: str | None = None,
    ) -> dict:
        snapshot = deepcopy(dict(base_snapshot or {}))
        snapshot.update(dict(settings or {}))
        snapshot.update(dict(box_whd or {}))
        owner = dict(owner_workspace or {})
        shared_workspace = deepcopy(dict(workspace or {}))
        snapshot.update({
            "model": str(model or ""),
            "assembly_type": deepcopy(assembly_type),
            "endcap_fw": deepcopy(endcap_fw),
            "settings": deepcopy(dict(settings or {})),
            "corner_state": deepcopy(corner_state or {}),
            "corner_pair_same": deepcopy(corner_pair_same or {}),
            "existing_parts": list(owner.get("existing_parts") or ()),
            "active_part": owner.get("active_part"),
            "workspace": shared_workspace,
            "box_body_profile": deepcopy(box_body_profile or []),
            "part_profiles": deepcopy(shared_workspace.get("part_profiles") or {}),
            "part_features": deepcopy(owner.get("part_features") or {}),
            "part_face_features": deepcopy(owner.get("part_face_features") or {}),
            "assembly_placements": deepcopy(owner.get("assembly_placements") or {}),
            "assembly_relief": deepcopy(assembly_relief or {}),
        })
        for root_key in (manufacturing_api.ROOT_PHYSICAL_OCCUPANCY_KEY, manufacturing_api.ROOT_MARKING_STORE_KEY):
            if owner.get(root_key):
                snapshot[root_key] = deepcopy(owner[root_key])
            else:
                snapshot.pop(root_key, None)
        if "custom_parts" in owner:
            snapshot["custom_parts"] = deepcopy(owner["custom_parts"])
        else:
            snapshot.pop("custom_parts", None)
        if "active_mode" in owner:
            snapshot["active_mode"] = owner["active_mode"]
        if snapshot.get("active_mode") == "quantity":
            snapshot.pop("receiving_layout", None)
            # The workspace payload is serialized independently of the root
            # snapshot. Strip retired Set/Bay state there as well, otherwise
            # reload can resurrect the previous Receiving layout.
            shared_workspace.pop("receiving_layout", None)
        elif owner.get("receiving_layout") is not None:
            snapshot["receiving_layout"] = deepcopy(owner["receiving_layout"])
        if owner.get("receiving_quantity_box") is not None:
            snapshot["receiving_quantity_box"] = deepcopy(owner["receiving_quantity_box"])
        else:
            snapshot.pop("receiving_quantity_box", None)
        if owner.get("quantity") is not None:
            snapshot["quantity"] = deepcopy(owner["quantity"])
        else:
            snapshot.pop("quantity", None)
        return {
            "schema": str(schema),
            "saved_at": saved_at or Phase6ProjectController._default_clock(),
            "model": str(model or ""),
            "snapshot": snapshot,
            "final_geometry": deepcopy(final_geometry or {}),
        }

    @staticmethod
    def validate_project_load(path, read_project):
        return read_project(path)

    @staticmethod
    def write_designer_project(path, payload, write_project) -> str:
        return str(write_project(path, payload))

    @staticmethod
    def build_diagnostic_payload(
        *,
        model: str,
        active_part,
        settings: Mapping[str, object],
        corner_state,
        corner_pair_same,
        workspace,
        active_part_payload,
        final_geometry_provider,
        context_factory,
        builder,
    ):
        context = context_factory(
            model=str(model or ""),
            active_part=active_part,
            settings=deepcopy(dict(settings or {})),
            corner_state=deepcopy(corner_state or {}),
            corner_pair_same=deepcopy(corner_pair_same or {}),
            workspace=deepcopy(workspace or {}),
            active_part_payload=deepcopy(active_part_payload or {}),
        )
        return builder(context, final_geometry_provider)

    @staticmethod
    def write_diagnostic(path, payload, writer) -> str:
        return str(writer(path, payload))

    @staticmethod
    def build_workspace_export(
        *,
        owner_workspace: Mapping[str, object],
        box_body_profile,
        structure_state,
    ) -> dict:
        owner = dict(owner_workspace or {})
        result = {
            "box_body_profile": deepcopy(box_body_profile or []),
            "existing_parts": list(owner.get("existing_parts") or ()),
            "active_part": owner.get("active_part"),
            "part_profiles": deepcopy(owner.get("part_profiles") or {}),
            "box_body_structure": deepcopy(
                owner.get("box_body_structure") or structure_state or {}
            ),
        }

        for root_key in (manufacturing_api.ROOT_PHYSICAL_OCCUPANCY_KEY, manufacturing_api.ROOT_MARKING_STORE_KEY):
            result[root_key] = deepcopy(owner.get(root_key))
        if "custom_parts" in owner:
            result["custom_parts"] = deepcopy(owner["custom_parts"])
        for optional_key in (
            "part_features",
            "part_face_features",
            "assembly_placements",
            "active_mode",
            "quantity",
            "receiving_quantity_box",
            "receiving_layout",
        ):
            if (
                optional_key == "receiving_layout"
                and owner.get("active_mode") == "quantity"
            ):
                continue
            if optional_key in owner and owner[optional_key] is not None:
                result[optional_key] = deepcopy(owner[optional_key])
        return result

    @staticmethod
    def project_status_projection(*, family: str, mode: str, part_text: str) -> str:
        if mode == "assembly":
            return f"箱型：{family or '-'}  ｜  板件：-  ｜  視圖：組合體"
        if mode == "corner_data":
            return f"箱型：{family or '-'}  ｜  板件：{part_text or '-'}  ｜  視圖：截角資料"
        return f"箱型：{family or '-'}  ｜  板件：{part_text or '-'}  ｜  視圖：單件 3D"

    @staticmethod
    def route_settings_defaults(callback, payload) -> bool:
        if callback is None:
            return False
        callback(*payload)
        return True

    @staticmethod
    def commit_output_stock(value, stage_setting) -> bool:
        # STOCK is an Engine manufacturing-output switch; serialized 'false'
        # must not become True before the public Settings validation.
        committed = manufacturing_api.normalize_operator_settings_boolean(value)
        stage_setting("draw_stock", committed)
        return committed

    @staticmethod
    def route_selected_dxf_export(callback, flush_pending):
        flush_pending()
        if callback is None:
            return None
        return callback()
