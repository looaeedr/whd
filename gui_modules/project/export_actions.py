# WHD 尺寸硬契約（CURRENT：個人AI檔案庫/第二層_專案與SOP/07_Phase6尺寸語意與標準截角母規則.md）：
# 3D 操作輸入為唯一資料來源，輸入的是折後包外尺寸及折彎方向；不可用下游組合體回寫輸入。
# 同一拓樸／板厚 T：料長 = 包外 − 實際相鄰 BEND 數(0/1/2)*T；包外 = 料長 + 同一折彎數*T。
# 展開 BEND = 料長前綴和；由展開邊界與 BEND 差分得料長，再按拓樸/T 可反算包外，正反算須一致。
# 單板3D、組合3D、2D及製造/DXF都由這份輸入推導；角度正負只定折彎方向，WRAP/OVERLAY 是裝配語意.

"""Project/export GUI actions for #295/T7.

This module owns only operator-facing export orchestration and indicator editor
state projection. Project persistence remains Phase6ProjectController authority;
manufacturing geometry/DXF generation remains manufacturing_api authority.
"""
import hashlib
import logging
import os
import tempfile
from copy import deepcopy
from collections.abc import Mapping
from tkinter import filedialog, messagebox

from ae_engine import manufacturing_api
from gui_modules.application.wire_pull_operator_copy import (
    dual_fastener_check_export_text, opposed_seal_error_text, strip_error_text, withdrawal_error_text,
    saved_export_error_text,
)
from gui_modules.application.render_snapshots import (
    _collect_live_indicator_groups, _collect_single_door_indicator_inputs,
)


def export_multi_door_layout_dxfs(self, folder, val, *, draw_stock=False):
    """Preflight every Engine Door identity and PartSpec before writing any DXF."""
    manufacturing_api.require_no_operator_v_miter_gui_check_for_export({
        "v_miter_gui_check_corners": getattr(self, "v_miter_gui_check_corners", {}),
    })
    context = self._manufacturing_context(draw_stock=draw_stock)
    cells = self.get_door_layout_cells()
    if not cells:
        return []
    planned = manufacturing_api.plan_operator_multi_door_layout_export(
        cells, val,
        model_name=self._baseline_source_model(),
        door_layout_features=self.door_layout_features,
        door_layout_indicator_states=self.door_layout_indicator_states,
        corner_policy=self._manual_corner_policy(
            "door", self._door_material_frame_width(val["fw"], val["t"]),
        ),
        nameplate_center_datum_top=getattr(self, "door_nameplate_center_datum_top", None),
    )

    output_names = tuple(filename for filename, _spec in planned)
    output_folder = os.fspath(folder)
    os.makedirs(output_folder, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".whd-multi-door-stage-", dir=output_folder,
    ) as created_stage_folder:
        stage_folder = created_stage_folder
        for filename, spec in planned:
            self._export_authoritative_part(
                spec, os.path.join(stage_folder, filename), context,
            )
        sealed = dict(_seal_staged_export_manifest(stage_folder, output_names))
        published = manufacturing_api.publish_staged_project_dxf_files(
            stage_folder,
            output_folder,
            output_names,
            overwrite=context.overwrite,
            verified_byte_seals=sealed,
            verify_moved_bytes=True,
        )
    return list(published)


def export_multi_door_indicator_box_parts(
    self, folder, val, *, draw_stock=False, export_box=True, export_door=True,
    verified_seals_sink=None,
):
    """Preflight all per-cell Engine source/geometry before emitting any sheet.

    The GUI is a transport for original Engine PartSpecs; a malformed *later*
    saved cell must not leave earlier DXFs behind on a directly invoked route.
    The authoritative batch exporter still handles staged atomic publication.
    """
    context = self._manufacturing_context(draw_stock=draw_stock)
    designer = getattr(self, "fold_designer_app", None)
    saved = getattr(designer, "_phase6_input_snapshot", None)
    saved_multi_door = (
        isinstance(saved, Mapping)
        and manufacturing_api.normalize_operator_settings_boolean(
            saved.get("multi_door_enabled", False)
        )
    )
    if saved_multi_door:
        # The attached Designer's Save→Reload snapshot is the manufacturing
        # source. Do not borrow live Main cells, repaired display rows, or
        # feature maps when exporting saved per-cell components.
        planned = manufacturing_api.plan_operator_multi_door_indicator_export(
            saved, val,
            model_name=saved.get("model"),
            export_box=export_box, export_door=export_door,
        )
    else:
        cells = tuple(self.get_door_layout_cells())
        if not cells:
            return []
        states = getattr(self, "door_layout_indicator_states", None)
        if not isinstance(states, Mapping):
            # Historical hosts that do not expose a committed source container.
            states = {
                self._door_layout_cell_key(cell): self._door_layout_indicator_state_for_key(
                    self._door_layout_cell_key(cell),
                )
                for cell in cells
            }
        planned = manufacturing_api.plan_operator_multi_door_indicator_export(
            cells, val,
            model_name=self._baseline_source_model(),
            door_layout_features=self.door_layout_features,
            door_layout_indicator_states=states,
            indicator_box_features=self.door_layout_indicator_box_features,
            indicator_door_features=self.door_layout_indicator_door_features,
            corner_policy=self._manual_corner_policy(
                "door", self._door_material_frame_width(val["fw"], val["t"]),
            ),
            nameplate_center_datum_top=getattr(self, "door_nameplate_center_datum_top", None),
            export_box=export_box, export_door=export_door,
        )

    if not planned:
        return []
    output_names = tuple(filename for filename, _spec in planned)
    output_folder = os.fspath(folder)
    os.makedirs(output_folder, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".whd-multi-door-indicator-stage-", dir=output_folder,
    ) as stage_folder:
        for filename, spec in planned:
            self._export_authoritative_part(spec, os.path.join(stage_folder, filename), context)
        sealed = dict(_seal_staged_export_manifest(stage_folder, output_names))
        published = manufacturing_api.publish_staged_project_dxf_files(
            stage_folder, output_folder, output_names,
            overwrite=context.overwrite, verified_byte_seals=sealed,
            verify_moved_bytes=True,
        )
        if verified_seals_sink is not None:
            verified_seals_sink(tuple(sorted(sealed.items())))
    return list(published)


def _selected_export_flags(self, existing_parts, has_indicator_box):
    """Read GUI checkbox intent; Engine owns the physical inventory grouping."""
    designer = getattr(self, "fold_designer_app", None)
    snapshot = getattr(designer, "_phase6_input_snapshot", None)
    workspace = getattr(designer, "designer_workspace", None)
    available = getattr(workspace, "available_parts", ()) if workspace is not None else ()
    return manufacturing_api.selected_project_export_flags(
        snapshot, existing_parts, available, {
            "box_body": self.export_z_var.get(),
            "head": self.export_head_var.get(),
            "tail": self.export_tail_var.get(),
            "door": self.export_door_var.get(),
            "base_plate": self.export_base_plate_var.get(),
            "indicator_box": self.export_ib_var.get(),
            "indicator_door": self.export_ib_door_var.get(),
        },
        has_indicator_box=has_indicator_box,
    )


def _selected_export_indicator_presence(self):
    """Avoid reading a GUI mirror when saved multi-door source owns presence."""
    designer = getattr(self, "fold_designer_app", None)
    snapshot = getattr(designer, "_phase6_input_snapshot", None)
    if (isinstance(snapshot, Mapping)
            and manufacturing_api.normalize_operator_settings_boolean(
                snapshot.get("multi_door_enabled", False)
            )):
        return False
    return self._has_any_indicator_box()


def _validate_selected_indicator_exports(self, flags, val):
    if not (flags["door"] or flags["indicator_box"] or flags["indicator_door"]):
        return
    designer = getattr(self, "fold_designer_app", None)
    saved = getattr(designer, "_phase6_input_snapshot", None)
    saved_multi_door = (
        isinstance(saved, Mapping)
        and manufacturing_api.normalize_operator_settings_boolean(
            saved.get("multi_door_enabled", False)
        )
    )
    if isinstance(saved, Mapping):
        multi_door = saved_multi_door
    else:
        multi_door = manufacturing_api.normalize_operator_settings_boolean(
            self.multi_door_enabled_var.get()
        )
    if multi_door:
        if not saved_multi_door:
            cells = tuple(self.get_door_layout_cells())
            if not cells:
                return
            states = getattr(self, "door_layout_indicator_states", None)
            if not isinstance(states, Mapping):
                states = {
                    self._door_layout_cell_key(cell): self._door_layout_indicator_state_for_key(
                        self._door_layout_cell_key(cell),
                    )
                    for cell in cells
                }
            source = cells
            source_kwargs = {
                "door_layout_features": self.door_layout_features,
                "door_layout_indicator_states": states,
                "corner_policy": self._manual_corner_policy(
                    "door", self._door_material_frame_width(val["fw"], val["t"]),
                ),
                "nameplate_center_datum_top": getattr(self, "door_nameplate_center_datum_top", None),
            }
            model_name = self._baseline_source_model()
        else:
            source = saved
            source_kwargs = {}
            model_name = saved.get("model")
        manufacturing_api.validate_operator_multi_door_indicator_export_fit(
            source, val, model_name=model_name,
            **source_kwargs,
        )
    else:
        self._validate_single_door_indicator_fit(val)


def _resolved_export_intention_key(part_key):
    """Compatibility for operator checkboxes; Engine owns part identity."""
    return manufacturing_api.resolved_export_intention_key(part_key)


def _has_submitted_nfb_in_current_snapshot(payload):
    """Compatibility call: Engine owns the saved NFB submission contract."""
    return manufacturing_api.has_submitted_nfb_in_current_snapshot(payload)


def _assert_legacy_nfb_export_scope_safe(self, flags):
    """Collect GUI project sources, then ask the Engine whether export is safe."""
    designer = getattr(self, "fold_designer_app", None)
    sources = (
        getattr(self, "_phase6_input_snapshot", None),
        getattr(designer, "_phase6_input_snapshot", None),
    )
    workspace = getattr(designer, "designer_workspace", None)
    other = ()
    if workspace is not None:
        snapshot = getattr(workspace, "snapshot", None)
        if callable(snapshot):
            other = (snapshot(),)
    return manufacturing_api.assert_legacy_nfb_export_scope_safe(
        flags, (*sources, *other),
    )


def _selected_resolved_geometry(resolved_geometry, flags):
    """Forward GUI selection intent to the engine physical inventory."""
    return manufacturing_api.select_resolved_export_geometry(
        resolved_geometry, flags,
    )


def _current_authoritative_export_guard(
    designer, snapshot, *, operator_source=None, operator_source_reader=None, host=None,
):
    """Witness saved, workspace and optional live operator export sources.

    A project snapshot can remain unchanged while an operator edits dimension,
    STOCK or selected-part controls in the folder/overwrite dialog. Compare
    only authored inputs here; manufacturing interpretation stays in Engine.
    """
    if (operator_source is None) != (operator_source_reader is None):
        raise ValueError("DXF_OPERATOR_SOURCE_WITNESS_INCOMPLETE")
    if operator_source_reader is not None and not callable(operator_source_reader):
        raise TypeError("DXF_OPERATOR_SOURCE_READER_INVALID")
    manufacturing_api.require_selected_export_matching_operator_family(
        snapshot, operator_source,
    )
    witness = deepcopy(snapshot)
    operator_witness = deepcopy(operator_source)
    workspace = getattr(designer, "designer_workspace", None)
    controller = getattr(host, "project_controller", None)
    project_epoch = getattr(controller, "project_load_epoch", None)
    project_path = getattr(controller, "project_path", None)
    workspace_reader = getattr(workspace, "snapshot", None)
    # A missing reader and an actual snapshot() returning None are different
    # source states. Recheck both identity and readability even if no physical
    # Workspace existed when the operator entered the export dialog.
    workspace_reader_present = callable(workspace_reader)
    workspace_witness = (
        deepcopy(workspace_reader()) if workspace_reader_present else None
    )

    def verify():
        # A real Open may reuse the same Designer and equal Workspace data.
        # Never carry an export across the previous project's load epoch.
        if (host is not None
                and (getattr(host, "fold_designer_app", None) is not designer
                     or getattr(host, "project_controller", None) is not controller
                     or getattr(controller, "project_load_epoch", None) != project_epoch
                     or getattr(controller, "project_path", None) != project_path)):
            raise ValueError("DXF 出圖專案已切換，請重新確認出圖")
        if operator_source_reader is not None:
            manufacturing_api.require_current_selected_export_operator_source(
                operator_witness, operator_source_reader(),
            )
        if getattr(designer, "_phase6_input_snapshot", None) != witness:
            raise ValueError("DXF 出圖來源已變更，請重新確認盤名與板件")
        current_workspace = getattr(designer, "designer_workspace", None)
        current_reader = getattr(current_workspace, "snapshot", None)
        if (current_workspace is not workspace
                or callable(current_reader) != workspace_reader_present
                or (workspace_reader_present
                    and current_reader() != workspace_witness)):
            raise ValueError("DXF 工作區來源已變更，請重新確認孔位與板件")
    return verify


def _require_selected_upper_panel_main_owner(
    host, snapshot, flags, *, selected_side_frame_marking_witness=None,
):
    # Existing selection semantics and owner resolution stay in Engine.
    for key in manufacturing_api.selected_saved_upper_panel_marking_keys(snapshot, flags):
        manufacturing_api.require_current_saved_upper_panel_occupant(
            snapshot, host.workspace_controller.workspace_snapshot(),
            expected_owner=manufacturing_api.resolve_saved_upper_panel_marking_owner(snapshot, key),
        )
    for key in manufacturing_api.selected_saved_upper_top_frame_marking_keys(snapshot, flags):
        manufacturing_api.require_current_saved_upper_top_frame_occupant(
            snapshot, host.workspace_controller.workspace_snapshot(),
            expected_owner=manufacturing_api.resolve_saved_upper_top_frame_marking_owner(snapshot, key),
        )
    owners = manufacturing_api.selected_side_frame_marking_export_owners(selected_side_frame_marking_witness)
    explicit_owner = owners[0] if len(owners) == 1 else selected_side_frame_marking_witness
    for key in manufacturing_api.selected_saved_upper_side_frame_marking_keys(
        snapshot, flags,
        selected_side_frame_marking_owner=explicit_owner,
    ):
        matched = tuple(owner for owner in owners if owner.part_key == key)
        if matched:
            for owner in matched:
                manufacturing_api.require_current_selected_side_frame_marking_owner(
                    snapshot, host.workspace_controller.workspace_snapshot(), owner,
                )
            continue
        manufacturing_api.require_current_saved_upper_side_frame_occupant(
            snapshot, host.workspace_controller.workspace_snapshot(), part_key=key,
            expected_owner=manufacturing_api.resolve_saved_upper_side_frame_occupant(snapshot, key),
        )


def _selected_receiving_c_main_export(host, snapshot, flags, group_mode):
    controller = getattr(host, 'workspace_controller', None)
    reader = getattr(controller, 'workspace_snapshot', None)
    return manufacturing_api.plan_selected_receiving_c_main_export(
        snapshot, flags, current_workspace=reader() if callable(reader) else None,
        group_mode=group_mode,
    )


def _export_selected_resolved_parts(self, folder, flags, *, owner_guard_sink=None, owner_session_guard=None):
    manufacturing_api.require_no_operator_v_miter_gui_check_for_export({
        "v_miter_gui_check_corners": getattr(self, "v_miter_gui_check_corners", {}),
    })
    """Export the primary GUI's canonical resolved physical inventory when available."""
    designer = getattr(self, "fold_designer_app", None)
    resolver = getattr(designer, "_phase6_resolve_manufacturing_geometry", None)
    if not callable(resolver):
        _assert_legacy_nfb_export_scope_safe(self, flags)
        return None

    workspace = getattr(designer, "designer_workspace", None)
    from phase6_quantity_model import normalize_quantity_snapshot
    # Family switches may retain a workspace quantity seed. The canonical
    # input's existing migration rule owns legacy Receiving mode selection.
    mode_source = dict(getattr(designer, "_phase6_input_snapshot", {}) or {})
    active_mode = normalize_quantity_snapshot(mode_source)["active_mode"]
    chosen = getattr(self, "receiving_dxf_group_mode_var", None)
    group_mode = chosen.get() if chosen is not None else None
    source_guard = _current_authoritative_export_guard(designer, mode_source, host=self)
    marking_source = mode_source
    if workspace is not None:
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        marking_source = current_workspace_marking_source(designer, host=self, include_custom_workspace=True) or mode_source
    group_mode = manufacturing_api.normalize_saved_c_selected_export_mode(marking_source, flags, group_mode)
    group_mode = manufacturing_api.normalize_scoped_body_piece_export_mode(marking_source,flags,group_mode)
    scoped_body_witnesses = manufacturing_api.plan_scoped_body_piece_export(
        marking_source,flags,group_mode=group_mode,require_bay_identity=True,guard=source_guard,
    )
    selected_side_frame_marking_witness = manufacturing_api.plan_selected_side_frame_marking_export(
        marking_source, flags, group_mode=group_mode,
    )
    _require_selected_upper_panel_main_owner(
        self, marking_source, flags,
        selected_side_frame_marking_witness=selected_side_frame_marking_witness,
    )
    manufacturing_api.plan_scoped_base_plate_normal_output(mode_source, flags, group_mode)
    if workspace is not None and active_mode == "quantity":
        owner_keys = manufacturing_api.require_existing_normal_owner_marking_route(
            marking_source, flags, ordinary=True,
            selected_side_frame_marking_witness=selected_side_frame_marking_witness,
        )

        def read_current_quantity_owner():
            if owner_session_guard is not None:
                owner_session_guard()
            source_guard()
            geometry = resolver()
            source_guard()
            if owner_session_guard is not None:
                owner_session_guard()
            return current_workspace_marking_source(designer, host=self, include_custom_workspace=True), geometry
        from phase6_manufacturing_adapter import (
            build_manufacturing_request, build_scene_payload_for_app,
            operator_finished_dimensions_for_app,
        )
        request = build_manufacturing_request(
            designer,
            scene_payload_builder=lambda key: build_scene_payload_for_app(designer, key),
            render_data_provider=designer._scene_query_callback,
            part_spec_provider=designer._part_spec_query_callback,
            finished_dimensions_provider=lambda key=None: operator_finished_dimensions_for_app(designer, key),
        )
        workspace_snapshot = workspace.snapshot()
        # Engine owns the live source decision, physical output and receipt.
        staged = manufacturing_api.stage_quantity_operator_export(
            request, workspace_snapshot, flags, folder, operator_snapshot=mode_source,
            **({"owner_snapshot": marking_source, "read_current_owner": read_current_quantity_owner,
                "owner_guard_sink": owner_guard_sink} if owner_keys else {}),
        )
        report = staged.partial_report
        self._phase6_nfb_partial_export_report = report
        if staged.output_names:
            return (list(staged.output_names), [])
        if report is None:
            return ([], ["canonical quantity export: no selected physical parts"])
        diagnostics = [
            f"{row['version_id']} / {row['part_id']}：受阻 {row['actual_count']} 片；"
            + ", ".join(
                f"{source['physical_hole_id']} / {source['source_brand']} / "
                f"{source['model_filename']} / datum {source['datum_revision']}"
                for source in row["source_dependencies"])
            + "；" + row["reason"]
            for row in report["rows"]
        ]
        return ([], [
            f"NFB 選中板件全數受阻（共 {report['held_actual_count']} 片），未輸出檔案。",
            *diagnostics,
        ])

    # Engine plans physical topology and independent-source preview eligibility.
    receiving_live = dict(getattr(designer, "_phase6_input_snapshot", {}) or {})
    # The original writer also validates the root ledger for unselected
    # owners, even before a selected split-piece witness exists. Transport
    # the decoded workspace record without changing any other saved input,
    # selection, qualification or source guard.
    if workspace is not None and manufacturing_api.ROOT_MARKING_STORE_KEY in marking_source:
        receiving_live[manufacturing_api.ROOT_MARKING_STORE_KEY] = marking_source[manufacturing_api.ROOT_MARKING_STORE_KEY]
    # The Main project file may retain serialized ProfileFeature dictionaries
    # in its convenience snapshot while the shared Workspace owns the
    # canonical decoded root-marking ledger. When the narrow selected-Bay witness is
    # active, the Engine must revalidate and write against that same canonical
    # snapshot instead of dropping or misreading the persisted owner record.
    selected_c_owner = _selected_receiving_c_main_export(self, marking_source, flags, group_mode)
    receiving_export_source = (
        marking_source if selected_side_frame_marking_witness is not None or selected_c_owner is not None or scoped_body_witnesses
        else receiving_live
    )
    # The eligibility planner now inspects the scoped physical marking ledger.
    # Give it the existing decoded Workspace authority, even while the legacy
    # writer still receives its original source when no scoped witness is active.
    source_plan = manufacturing_api.plan_receiving_multibay_export_source(
        marking_source, flags, group_mode,
    )
    if source_plan.use_multibay:
        if selected_side_frame_marking_witness is None and selected_c_owner is None and not scoped_body_witnesses:
            manufacturing_api.require_existing_normal_owner_marking_route(
                marking_source, flags, ordinary=False,
            )
        import fold_designer_bridge as receiving_bridge
        composition = receiving_bridge._phase6_composition(designer)

        def actual_bay_geometry(set_index, bay_index):
            preview_layout = source_plan.preview_layout_for_bay(set_index, bay_index)
            if preview_layout is not None:
                current = composition.receiving_bay_preview_request(
                    vars(receiving_bridge), set_index, bay_index,
                    preview_layout=preview_layout, selected_export_flags=flags,
                )
            else:
                current = composition.receiving_bay_preview_request(
                    vars(receiving_bridge), set_index, bay_index,
                    selected_export_flags=flags,
                )
            return manufacturing_api.resolve_receiving_bound_bay_export_geometry(
                current, source_plan.layout,
                set_index=set_index, bay_index=bay_index,
            )

        if group_mode is not None:
            outputs = manufacturing_api.export_grouped_receiving_multibay_dxf(
                receiving_live,
                physical_bay_geometry_provider=actual_bay_geometry,
                require_bay_identity=True, flags=flags, output_dir=folder, group_mode=group_mode,
                pre_commit_guard=source_guard, overwrite=True,
                # Engine builds approved per-Bay NFB pair Requests from the
                # saved source; GUI supplies neither hole X nor PartSpecs.
                include_saved_nfb_pairs=True,
            )
        else:
            c_ports = {}
            if scoped_body_witnesses:
                if owner_guard_sink is None or owner_session_guard is None:
                    raise ValueError("PHYSICAL_MARKING_OWNER_GUARD_WITNESS_REQUIRED")
                def verify_scoped_body_source():
                    owner_session_guard()
                    source_guard()
            if selected_c_owner is not None:
                if owner_guard_sink is None or owner_session_guard is None:
                    raise ValueError("PHYSICAL_MARKING_OWNER_GUARD_WITNESS_REQUIRED")
                def verify_c_source():
                    owner_session_guard()
                    source_guard()
                c_ports["selected_c_marking_owner"] = selected_c_owner
            outputs = manufacturing_api.export_current_receiving_multibay_dxf(
                receiving_export_source,
                physical_bay_geometry_provider=actual_bay_geometry,
                require_bay_identity=True, flags=flags, output_dir=folder, overwrite=True,
                pre_commit_guard=(verify_c_source if selected_c_owner is not None else
                    verify_scoped_body_source if scoped_body_witnesses else source_guard),
                selected_side_frame_marking_witness=selected_side_frame_marking_witness,
                owner_guard_sink=(
                    owner_guard_sink
                    if selected_side_frame_marking_witness is not None or selected_c_owner is not None or scoped_body_witnesses else None
                ),
                **c_ports,
            )
        return ([os.path.basename(path) for path in outputs.values()], [])

    # Engine owns Vault grouping and Receiving NFB/EAR route policy.
    # GUI only follows the selected route and collects operator consent.
    export_route = manufacturing_api.plan_selected_resolved_export_route(
        mode_source, flags, group_mode,
    )
    if export_route.legacy_guard_flags is not None:
        _assert_legacy_nfb_export_scope_safe(
            self, dict(export_route.legacy_guard_flags),
        )
    if export_route.vault_composed:
        manufacturing_api.require_existing_normal_owner_marking_route(marking_source, flags, ordinary=False)
        # GUI never projects/serializes manufacturing geometry.
        resolved = resolver()
        selected = manufacturing_api.select_resolved_export_geometry(
            resolved, flags,
        )
        filename = manufacturing_api.vault_panel_dxf_filename(
            mode_source.get("panel_name", ""),
        )
        manufacturing_api.save_composed_panel_dxf(
            ((filename[:-4], selected),),
            os.path.join(folder, filename),
            pre_commit_guard=source_guard, overwrite=False,
        )
        return ([filename], [])

    # All Receiving EAR/NFB source-route guards are decided by Engine.
    resolved = resolver()
    def read_current_owner_source():
        if owner_session_guard is not None:
            owner_session_guard()
        source_guard()
        geometry = resolver()
        source_guard()
        if owner_session_guard is not None:
            owner_session_guard()
        snapshot = current_workspace_marking_source(designer, host=self)
        if not snapshot:
            raise ValueError("ROOT_MARKING_PROJECT_SOURCE_REQUIRED")
        _require_selected_upper_panel_main_owner(self, snapshot, flags)
        return snapshot, geometry

    outputs = manufacturing_api.save_selected_resolved_manufacturing_dxf(
        marking_source, resolved, flags, folder,
        read_current_owner_source=read_current_owner_source if workspace is not None else None,
        owner_guard_sink=owner_guard_sink,
    )
    if not outputs:
        return ([], ["canonical resolved export: no selected physical parts"])
    return ([os.path.basename(path) for path in outputs.values()], [])


def _export_selected_parts(self, folder, val, flags, draw_stock, *, owner_guard_sink=None, owner_session_guard=None, component_seals_sink=None):
    manufacturing_api.require_no_operator_v_miter_gui_check_for_export({
        "v_miter_gui_check_corners": getattr(self, "v_miter_gui_check_corners", {}),
    })
    # Primary Phase6 UI already owns one canonical ResolvedManufacturingGeometry.
    # Export its physical inventory directly; logical checkboxes only filter
    # operator intention and never become a second physical-part authority.
    self._phase6_nfb_partial_export_report = None
    designer = getattr(self, "fold_designer_app", None)
    saved = getattr(designer, "_phase6_input_snapshot", None)
    if isinstance(saved, Mapping):
        multi_door = manufacturing_api.normalize_operator_settings_boolean(
            saved.get("multi_door_enabled", False)
        )
    else:
        multi_door = None
    component_flags = bool(
        multi_door and (flags.get("indicator_box", False) or flags.get("indicator_door", False))
    )
    canonical_flags = dict(flags)
    if component_flags:
        # IndicatorBox/SmallDoor are per-cell PartSpecs, not members of the
        # quantity Door inventory. Keep them on the existing Engine component
        # planner route while the canonical request handles any other checks.
        canonical_flags["indicator_box"] = False
        canonical_flags["indicator_door"] = False
    if not component_flags or any(
        value for key, value in canonical_flags.items()
        if key not in ("indicator_box", "indicator_door")
    ):
        try:
            canonical = _export_selected_resolved_parts(
                self, folder, canonical_flags,
                **({"owner_guard_sink": owner_guard_sink, "owner_session_guard": owner_session_guard}
                   if owner_guard_sink is not None else {}),
            )
        except Exception as ex:
            return [], [f"canonical resolved export: {ex}"]
        if canonical is not None:
            outputs, errors = canonical
            if errors or not component_flags:
                return outputs, errors
            try:
                component_outputs = self.export_multi_door_indicator_box_parts(
                    folder, val, draw_stock=draw_stock,
                    export_box=flags.get("indicator_box", False),
                    export_door=flags.get("indicator_door", False),
                    **({"verified_seals_sink": component_seals_sink}
                       if component_seals_sink is not None else {}),
                )
            except Exception as ex:
                return outputs, [f"multi-door indicator box parts: {ex}"]
            return outputs + component_outputs, []

    # Preserve raw operator mode until the public Engine has validated it.
    if flags["door"] or flags["indicator_box"] or flags["indicator_door"]:
        if multi_door is None:
            try:
                multi_door = manufacturing_api.normalize_operator_settings_boolean(
                    self.multi_door_enabled_var.get()
                )
            except ValueError as exc:
                return [], [f"多門格來源無效：{exc}"]
    else:
        multi_door = False

    # Legacy compatibility callers without an attached Phase6 designer retain
    # the historical PartSpec export path.
    context = self._manufacturing_context(draw_stock=draw_stock)
    exported = []
    errors = []

    def legacy_name(part_kind):
        # Physical DXF names come from the same public Engine as per-cell Door.
        return manufacturing_api.legacy_single_part_dxf_filename(part_kind)

    def run_part(filename, spec):
        fp = os.path.join(folder, filename)
        result = self._export_authoritative_part(spec, fp, context)
        if isinstance(result, tuple):
            exported.extend(os.path.basename(item.output_path) for item in result)
        else:
            exported.append(filename)

    if flags["box_body"]:
        try:
            run_part(legacy_name("box_body"), self._box_body_part_spec(val))
        except Exception as ex:
            errors.append(f"{legacy_name('box_body')}: {ex}")

    if flags["head"]:
        try:
            run_part(legacy_name("head"), self._end_cap_part_spec(val, is_tail=False))
        except Exception as ex:
            errors.append(f"{legacy_name('head')}: {ex}")

    if flags["tail"]:
        try:
            run_part(legacy_name("tail"), self._end_cap_part_spec(val, is_tail=True))
        except Exception as ex:
            errors.append(f"{legacy_name('tail')}: {ex}")

    if flags["door"]:
        try:
            if multi_door:
                exported.extend(
                    self.export_multi_door_layout_dxfs(folder, val, draw_stock=draw_stock)
                )
            else:
                # The live Door preview and manufacturing DXF must accept the
                # same physical indicator inputs. Never turn a failed enabled
                # opening/group source into an apparently valid blank Door.
                mode = manufacturing_api.project_operator_single_door_indicator_mode(
                    self.is_indicator_box_var.get(), self.is_door_indicator_var.get(),
                )
                indicator_hole, door_indicator = _collect_single_door_indicator_inputs(
                    self, mode, thickness=val["t"],
                )
                run_part(
                    legacy_name("door"),
                    self._single_door_part_spec(
                        val,
                        indicator_hole=indicator_hole,
                        door_indicator=door_indicator,
                    ),
                )
        except Exception as ex:
            target = (
                "multi-door layout"
                if multi_door
                else legacy_name("door")
            )
            errors.append(f"{target}: {ex}")

    if flags["base_plate"]:
        try:
            run_part(legacy_name("base_plate"), self._base_plate_part_spec(val))
        except Exception as ex:
            errors.append(f"{legacy_name('base_plate')}: {ex}")

    if multi_door and (
        flags["indicator_box"] or flags["indicator_door"]
    ):
        try:
            exported.extend(
                self.export_multi_door_indicator_box_parts(
                    folder,
                    val,
                    draw_stock=draw_stock,
                    export_box=flags["indicator_box"],
                    export_door=flags["indicator_door"],
                )
            )
        except Exception as ex:
            errors.append(f"multi-door indicator box parts: {ex}")

    if flags["indicator_box"] and not multi_door:
        try:
            groups = _collect_live_indicator_groups(
                self.indicator_l_var, self.indicator_layer_g_vars,
                label="指示燈盒",
            )
            run_part(
                legacy_name("indicator_box"),
                self._indicator_box_part_spec(
                    val,
                    groups,
                    features=self.surface_features["indicator_box"],
                ),
            )
        except Exception as ex:
            errors.append(f"{legacy_name('indicator_box')}: {ex}")

    if flags["indicator_door"] and not multi_door:
        try:
            groups = _collect_live_indicator_groups(
                self.indicator_l_var, self.indicator_layer_g_vars,
                label="指示燈盒",
            )
            run_part(
                legacy_name("indicator_door"),
                self._indicator_door_part_spec(
                    val,
                    groups,
                    features=self.surface_features["indicator_door"],
                ),
            )
        except Exception as ex:
            errors.append(f"{legacy_name('indicator_door')}: {ex}")

    return exported, errors





_STAGED_DXF_MANIFEST_MISMATCH = (
    "DXF 暫存檔案與引擎回報不一致，已取消整批發布。"
)


def _selected_export_integrity_guidance(error):
    """Present existing staging integrity refusals without changing the guard."""
    detail = str(error)
    prefix = "canonical resolved export: "
    diagnostic = detail[len(prefix):] if detail.startswith(prefix) else detail
    code = diagnostic.partition(":")[0]
    if code not in (
        "WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED",
        "WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED",
        "WHD_STAGED_DXF_MANIFEST_MISMATCH",
    ) and diagnostic != _STAGED_DXF_MANIFEST_MISMATCH:
        return None
    logging.getLogger(__name__).warning(
        "Selected DXF staging rejected: %s", detail,
        exc_info=isinstance(error, BaseException),
    )
    return _STAGED_DXF_MANIFEST_MISMATCH + "請重新執行出圖。"


def _seal_staged_export_manifest(stage_folder, exported):
    """Capture exact Engine-reported file names and bytes for GUI publication.

    Only transport integrity belongs here: the Engine has already
    manufactured and reopened DXFs and may report companion JSON manifests.
    """
    if isinstance(exported, (str, bytes)):
        raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH)
    try:
        reported = tuple(exported)
    except TypeError as exc:
        raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH) from exc
    if any(
        not isinstance(name, str) or not name.strip()
        or name in (".", "..") or "/" in name or "\\" in name
        for name in reported
    ):
        raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH)
    entries = tuple(os.listdir(stage_folder))
    if (
        len(set(reported)) != len(reported)
        or sorted(reported) != sorted(entries)
        or any(
            os.path.islink(os.path.join(stage_folder, name))
            or not os.path.isfile(os.path.join(stage_folder, name))
            for name in entries
        )
    ):
        raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH)
    return tuple(
        (name, _staged_export_file_digest(os.path.join(stage_folder, name)))
        for name in sorted(reported)
    )


def _staged_export_file_digest(path):
    """Hash transport bytes without inspecting or deriving physical geometry."""
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assert_staged_export_seal(stage_folder, sealed):
    reported = tuple(name for name, _digest in sealed)
    if _seal_staged_export_manifest(stage_folder, reported) != sealed:
        raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH)

def _commit_staged_project_export(
    stage_folder, output_folder, *, pre_commit_guard=None, expected_manifest=None,
    verify_moved_bytes=False, allow_nfb_partial_manifest=False, approved_destinations=None,
):
    """Publish staged files only while their original physical source is current.

    Engine export has already manufactured/reopened each DXF. This GUI
    transport must not publish that result after an operator edits the source
    during an overwrite/partial-export confirmation. A failed witness rolls
    back all destination moves, including a post-move source change.
    """
    if pre_commit_guard is not None and not callable(pre_commit_guard):
        raise TypeError("DXF_PRECOMMIT_SOURCE_GUARD_INVALID")
    stage_root = os.path.abspath(stage_folder)
    output_root = os.path.abspath(output_folder)
    entries = [
        name for name in sorted(os.listdir(stage_root))
        if os.path.isfile(os.path.join(stage_root, name))
    ]
    def check_publication():
        if pre_commit_guard is not None:
            pre_commit_guard()
        if expected_manifest is not None:
            # The final check runs after moving the staged files. At this
            # point the Engine validates the published bytes instead.
            if any(os.path.lexists(os.path.join(stage_root, name)) for name in entries):
                _assert_staged_export_seal(stage_root, expected_manifest)

    if expected_manifest is not None:
        _assert_staged_export_seal(stage_root, expected_manifest)
    try:
        return manufacturing_api.publish_staged_project_dxf_files(
            stage_root, output_root, entries,
            pre_commit_guard=check_publication,
            verified_byte_seals=dict(expected_manifest) if expected_manifest is not None else None,
            verify_moved_bytes=verify_moved_bytes,
            allow_nfb_partial_manifest=allow_nfb_partial_manifest,
            approved_destination_seals=approved_destinations,
        )
    except ValueError as exc:
        if str(exc).startswith(("WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED",
                                "WHD_STAGED_DXF_VERIFIED_ROWS_CHANGED")):
            raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH) from exc
        raise

def _live_cabinet_model_selection(self):
    """Read the operator's raw Family/baseline selector, not Engine geometry.

    The Tk selector can change while the designer still holds an older saved
    model. Witness both its presence and raw value across every DXF dialog.
    Family interpretation and manufacturing eligibility remain Engine-owned.
    """
    control = getattr(self, "baseline_var", None)
    reader = getattr(control, "get", None)
    return {
        "reader_present": callable(reader),
        "value": deepcopy(reader()) if callable(reader) else None,
    }


def _independent_export_live_operator_source(self):
    """Witness independent DXF button's numeric and raw model intent."""
    getter = getattr(self, "get_float_values", None)
    return {
        "reader_present": callable(getter),
        "values": deepcopy(getter()) if callable(getter) else None,
        "model_selection": _live_cabinet_model_selection(self),
    }


def export_receiving_ear_side_manufacturing_dxf(self):
    """#1503: signed geometry-only production MARKING for TWO side sheets.

    Normal full cabinet manufacturing, unverified PAD/EAR parts and NC remain
    blocked by the existing export. Only physical LEFT/RIGHT side DXFs get
    the genuine 3D-contact-derived, backprojected MARKING coordinates.
    """
    try:
        self._flush_phase6_authoritative_state()
        designer = getattr(self, "fold_designer_app", None)
        resolver = getattr(designer, "_phase6_resolve_manufacturing_geometry", None)
        if not callable(resolver):
            raise ValueError("側板正式 MARKING 缺少現行製造幾何")
        snapshot = dict(getattr(designer, "_phase6_input_snapshot", {}) or {})
        # Shared Engine source preflight, not a CHECK-only manufacturing
        # authorization: the final MARKING exporter still verifies physical
        # source contact, FinalScene and DXF reopen before releasing sides.
        dimensions, thickness = manufacturing_api.receiving_ear_side_check_operator_inputs(
            snapshot,
        )
        # Witness the original Workspace before geometry resolution: that
        # callback itself may race with a confirmed Hole Editor source edit.
        source_guard = _current_authoritative_export_guard(
            designer, snapshot,
            operator_source=_independent_export_live_operator_source(self),
            operator_source_reader=lambda: _independent_export_live_operator_source(self),
        )
        geometry = resolver()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        messagebox.showerror("固定片側板 MARKING 不可輸出", str(exc))
        return None

    folder = filedialog.askdirectory(
        title="選擇左右側板正式 MARKING DXF 資料夾（僅側板，非整箱）",
    )
    if not folder:
        return None
    try:
        receipt = manufacturing_api.export_receiving_ear_side_manufacturing_marking_dxf(
            snapshot, geometry, folder, dimensions=dimensions,
            sheet_thickness=thickness, overwrite=False,
            pre_commit_guard=source_guard,
        )
    except (ValueError, FileExistsError, OSError, TypeError) as exc:
        messagebox.showerror(
            "側板製造 MARKING 驗證失敗",
            str(exc) + "\n任一側板驗證失敗，整組側板 DXF 不發布。",
        )
        return None
    messagebox.showinfo(
        "左右側板正式 MARKING DXF 已驗證（僅側板）",
        "已驗證來源物理貼合、展開 UV、MARKING 及 DXF 回讀。"
        "\n僅左右側板正式製造圖；整箱、EAR 獨立件、PAD 和焊接工藝不因此放行。"
        f"\nEAR 接觸片數：{len(receipt.physical_ear_ids)}"
        f"\nMARKING：{receipt.marking_lines_verified} 線"
        + "\n" + "\n".join(path for _side, path in receipt.output_paths),
    )
    return receipt


def export_receiving_ear_side_check_dxf(self):
    """Source-backed SIDE contact CHECK-only export, not production DXF."""
    try:
        self._flush_phase6_authoritative_state()
        designer = getattr(self, "fold_designer_app", None)
        resolver = getattr(designer, "_phase6_resolve_manufacturing_geometry", None)
        if not callable(resolver):
            raise ValueError("固定片側板 CHECK 缺少現行製造幾何")
        snapshot = dict(getattr(designer, "_phase6_input_snapshot", {}) or {})
        dimensions, thickness = manufacturing_api.receiving_ear_side_check_operator_inputs(
            snapshot,
        )
        source_guard = _current_authoritative_export_guard(
            designer, snapshot,
            operator_source=_independent_export_live_operator_source(self),
            operator_source_reader=lambda: _independent_export_live_operator_source(self),
        )
        geometry = resolver()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        messagebox.showerror("固定片 CHECK 不可用", str(exc))
        return None

    folder = filedialog.askdirectory(
        title="選擇固定片側板 CHECK 專用資料夾（非製造）",
    )
    if not folder:
        return None

    try:
        receipt = manufacturing_api.export_receiving_ear_side_check_only_dxf(
            snapshot, geometry, folder,
            dimensions=dimensions, sheet_thickness=thickness,
            overwrite=False, pre_commit_guard=source_guard,
        )
    except (ValueError, FileExistsError, OSError, TypeError) as exc:
        messagebox.showerror(
            "固定片側板 CHECK 未通過",
            str(exc) + "\n未放行正式製造 DXF。",
        )
        return None

    messagebox.showinfo(
        "固定片側板 CHECK 輸出成功（非製造）",
        "左右側板 CHECK 專用 DXF 已逐檔回讀驗證。"
        "\n此檔案不可作為焊道或正式製造放行。"
        f"\n接觸片數：{len(receipt.part_ids)}"
        f"\nMARKING 線段：{receipt.marking_lines_verified}"
        + "\n" + "\n".join(path for _owner, path in receipt.output_paths),
    )
    return receipt


def _selected_dxf_live_operator_sources(self):
    """Capture raw GUI inputs only; Engine still decides physical export flags.

    This witness is re-read at actual publication after modal folder, overwrite
    and partial-export dialogs. No GUI panel calculation or geometry is added.
    """
    controls = {
        "stock": getattr(self, "draw_stock_var", None),
        "multi_door": getattr(self, "multi_door_enabled_var", None),
        "indicator_box": getattr(self, "is_indicator_box_var", None),
        "door_indicator": getattr(self, "is_door_indicator_var", None),
        "indicator_layers": getattr(self, "indicator_l_var", None),
        "door_indicator_layers": getattr(self, "door_indicator_l_var", None),
        # This is GUI operation intent (ALL / by Set / end-vs-middle), not
        # a manufacturing dimension. It is part of what the operator agreed
        # to export and must stay fixed across folder/overwrite dialogs.
        "receiving_group_mode": getattr(self, "receiving_dxf_group_mode_var", None),
    }
    def raw(control):
        getter = getattr(control, "get", None)
        return getter() if callable(getter) else control

    # Main-GUI Door rows can change before Fold Designer's saved snapshot or
    # workspace revision catches up. Only read already-authored rows: calling
    # the getter on an absent layout would create an editable default.
    current_rows = getattr(self, "door_layout_columns", None)
    read_rows = getattr(self, "get_door_layout_columns", None)
    live_door_rows = (
        deepcopy(read_rows()) if current_rows and callable(read_rows) else None
    )
    return {
        "dimensions": self.get_float_values(),
        "model_selection": _live_cabinet_model_selection(self),
        "door_layout_columns": live_door_rows,
        "door_layout_features": deepcopy(getattr(self, "door_layout_features", None)),
        "surface_features": deepcopy(getattr(self, "surface_features", None)),
        "flags": _selected_export_flags(
            self, self._phase6_current_existing_parts(),
            _selected_export_indicator_presence(self),
        ),
        "controls": {name: raw(control) for name, control in controls.items()},
        "indicator_groups": tuple(raw(v) for v in
                                  tuple(getattr(self, "indicator_layer_g_vars", ()) or ())),
        "door_indicator_groups": tuple(raw(v) for v in
                                       tuple(getattr(self, "door_indicator_layer_g_vars", ()) or ())),
        "door_layout_indicator_states": deepcopy(
            getattr(self, "door_layout_indicator_states", None),
        ),
        "door_layout_indicator_box_features": deepcopy(
            getattr(self, "door_layout_indicator_box_features", None),
        ),
        "door_layout_indicator_door_features": deepcopy(
            getattr(self, "door_layout_indicator_door_features", None),
        ),
        "v_miter_gui_check_corners": deepcopy(
            getattr(self, "v_miter_gui_check_corners", {}),
        ),
    }


def _live_vault_saved_endcap_controls(self):
    """Carry authored fields without reconstructing a part or its geometry."""
    return {
        **deepcopy(getattr(self, "assembly_joint_state", None) or {}),
        "assembly_relief": deepcopy(getattr(self, "assembly_relief_state", None)),
        "endcap_fw": deepcopy(getattr(self, "endcap_fw_state", None)),
        "endcap_bottom_wrap": deepcopy(getattr(self, "endcap_bottom_wrap_state", None)),
    }


def _export_primary_wire_pull_saved_dxf(self, designer, source):
    """Route Primary's saved wire-pull source to its existing Engine writer."""
    controller = getattr(self, "project_controller", None)
    controls = getattr(designer, "_wire_pull_source_controls", None)
    parent = getattr(self, "root", None)
    version = None
    project_path = None
    selective_source = False
    opposed_seal_source = False

    try:
        if controller is None or controls is None:
            raise ValueError("WIRE_PULL_PRIMARY_SAVED_SOURCE_REQUIRED")
        snapshot = controller.committed_snapshot()
        version = (snapshot or {}).get('wire_pull_standard', {}).get('version')
        selective_source = version in (22, 27)
        pending_seal = getattr(controls, '_left_seal_pending', None)
        opposed_seal_source = (version in (28, 29) or (version == 6 and pending_seal is not None
                                  and pending_seal[1].get('wire_pull_standard', {}).get('version') == 28))
        defaults_controls = getattr(controls, "_hole_defaults_controls", None)
        if (getattr(controls, "_dirty", False) or getattr(controls, "_preview", None) is not None
                or (defaults_controls is not None and defaults_controls._pending is not None)):
            raise ValueError("WIRE_PULL_PRIMARY_UNSAVED_EDIT")
        project_path = getattr(controller, "project_path", None)
        if not project_path or snapshot is None:
            raise ValueError("WIRE_PULL_PRIMARY_SAVED_PROJECT_REQUIRED")
        controls._require_current_source()
        if (self.fold_designer_app is not designer
                or getattr(designer, "_phase6_committed_source_result", None) is not source
                or getattr(designer, "_phase6_input_snapshot", None) != snapshot):
            raise ValueError("WIRE_PULL_PRIMARY_PROJECT_SWITCHED")
        project_path = os.path.abspath(os.fspath(project_path))
        committed_snapshot = deepcopy(snapshot)
        receipt = manufacturing_api.inspect_wire_pull_saved_export(
            project_path, expected_snapshot=committed_snapshot,
        )
        if receipt.manufacturing_blocker is not None:
            raise ValueError(receipt.manufacturing_blocker)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        dual_guidance = dual_fastener_check_export_text(exc)
        if (exc.args == ("WIRE_PULL_PRIMARY_UNSAVED_EDIT",)
                and getattr(controls, "_tail_corner_pending", None) is not None):
            messagebox.showerror(
                "正式 DXF 出圖來源不可用",
                "封尾截角仍在預覽，請先取消預覽。已確認的截角也只能存檔，不可正式出圖。",
                parent=parent,
            )
        elif dual_guidance is not None:
            messagebox.showerror("正式 DXF 出圖來源不可用", dual_guidance, parent=parent)
        elif getattr(getattr(controls, "_hole_defaults_controls", None), "_pending", None) is not None:
            messagebox.showerror("正式 DXF 出圖來源不可用", "孔位距離仍在預覽。請先取消或確認後再出圖。", parent=parent)
        elif opposed_seal_source:
            messagebox.showerror("正式 DXF 出圖來源不可用", opposed_seal_error_text(exc), parent=parent)
        elif version in (26, 30, 31, 32, 33) or exc.args == ("WIRE_PULL_MIXED_U_STRIP_CHECK_ONLY",):
            messagebox.showerror("正式 DXF 出圖來源不可用", strip_error_text(exc), parent=parent)
        elif version == 38 and exc.args == ("WIRE_PULL_RIGHT_SHARED_CORNERS_CHECK_ONLY",):
            messagebox.showerror("正式 DXF 出圖來源不可用", "右側雙蓋四角配對僅供檢查，不可正式出圖。", parent=parent)
        elif version == 37 and exc.args == ("WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY",):
            messagebox.showerror("正式 DXF 出圖來源不可用", "右側雙蓋與固定條僅供檢查，不可正式出圖。", parent=parent)
        elif (exc.args == ("WIRE_PULL_PRIMARY_UNSAVED_EDIT",)
              and getattr(controls, "_right_strip_pending", None) is not None):
            messagebox.showerror(
                "正式 DXF 出圖來源不可用",
                "右側雙蓋與固定條仍在預覽，只供檢查，不可正式出圖。請先取消預覽。",
                parent=parent,
            )
        elif selective_source:
            messagebox.showerror("正式 DXF 出圖來源不可用", withdrawal_error_text(exc), parent=parent)
        else:
            messagebox.showerror("正式 DXF 出圖來源不可用",
                                 saved_export_error_text(exc, project_path=project_path), parent=parent)
        return None

    epoch = controller.project_load_epoch
    workspace = getattr(designer, "designer_workspace", None)

    def assert_current_main_source():
        if (getattr(self, "project_controller", None) is not controller
                or getattr(self, "fold_designer_app", None) is not designer
                or getattr(designer, "designer_workspace", None) is not workspace
                or getattr(designer, "_wire_pull_source_controls", None) is not controls
                or controller.project_load_epoch != epoch
                or not controller.project_path
                or os.path.abspath(os.fspath(controller.project_path)) != project_path
                or controller.committed_snapshot() != committed_snapshot
                or getattr(designer, "_phase6_committed_source_result", None) is not source
                or getattr(designer, "_phase6_input_snapshot", None) != committed_snapshot):
            raise ValueError("WIRE_PULL_PRIMARY_PROJECT_SWITCHED")
        defaults_controls = getattr(controls, "_hole_defaults_controls", None)
        if (getattr(controls, "_dirty", False) or getattr(controls, "_preview", None) is not None
                or (defaults_controls is not None and defaults_controls._pending is not None)):
            raise ValueError("WIRE_PULL_PRIMARY_UNSAVED_EDIT")
        controls._require_current_source()

    target = None
    if receipt.composed_output:
        target = filedialog.asksaveasfilename(
            parent=parent, title="儲存正式合圖 DXF", defaultextension=".dxf",
            filetypes=[("DXF", "*.dxf")], confirmoverwrite=False,
        )
        folder = os.path.dirname(target) if target else None
    else:
        folder = filedialog.askdirectory(
            parent=parent, title="選擇正式 DXF 輸出資料夾（已確認板件整組）",
        )
    if not folder:
        return None

    def save(overwrite):
        assert_current_main_source()
        if target:
            result = manufacturing_api.save_wire_pull_saved_project_composed_dxf(
                project_path, target, expected_source_sha256=receipt.source_sha256,
                overwrite=overwrite, pre_commit_guard=assert_current_main_source,
            )
            return {'合圖': result.path}
        return manufacturing_api.save_wire_pull_saved_project_dxf(
            project_path, folder,
            expected_source_sha256=receipt.source_sha256,
            overwrite=overwrite,
            pre_commit_guard=assert_current_main_source,
        )

    try:
        try:
            outputs = save(False)
        except FileExistsError:
            if not messagebox.askyesno(
                "覆寫既有正式 DXF",
                ("同名正式合圖 DXF 已存在，是否覆寫？" if target else
                 "輸出資料夾已有同名 DXF，是否覆寫已確認的整組板件？"),
                default="no", parent=parent,
            ):
                return None
            outputs = save(True)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        detail = (opposed_seal_error_text(exc) if opposed_seal_source else
                  strip_error_text(exc) if version == 26 else
                  withdrawal_error_text(exc) if selective_source else
                  saved_export_error_text(exc, project_path=project_path))
        messagebox.showerror("正式 DXF 出圖失敗", detail, parent=parent)
        return None

    messagebox.showinfo(
        "正式 DXF 出圖完成",
        (f"已輸出一個合圖 DXF：{target}" if target else
         f"已輸出 {len(outputs)} 件：{', '.join(outputs)}\n資料夾：{folder}"),
        parent=parent,
    )
    return outputs


def _tail_first_article_error_text(exc):
    """Operator guidance only; preserve the actual rejection in diagnostics."""
    logging.getLogger(__name__).warning("Tail first article rejected: %s", exc, exc_info=True)
    detail = str(exc)
    if detail.startswith(("V 首件試產只接受單獨選取一片封尾",
                          "V_FIRST_ARTICLE_SCOPE_REQUIRED")):
        return "V 首件試產只接受單獨選取一片封尾，請取消組合圖、其他板件及 STOCK 後重新匯出。"
    if detail.startswith("NFB quantity v2 requires at least one submitted scope"):
        return "孔型版本的已提交資料不完整，請重新開啟原專案並核對孔型版本後，再單獨選取一片封尾。"
    if detail.startswith(("DXF 即時操作來源已變更", "DXF 出圖專案已切換",
                          "DXF 出圖來源已變更", "DXF 工作區來源已變更",
                          "V_FIRST_ARTICLE_REQUEST_CHANGED")):
        return "DXF 即時操作來源已變更，請重新核對原專案、尺寸、孔位及出圖選片後再匯出。"
    if detail == "V_FIRST_ARTICLE_ONLY_APPROVED_TAIL_T2_V15":
        return "此封尾的尺寸、板厚或折彎不符合已確認的單片首件條件，請核對原首件尺寸及折彎設定。"
    if detail == "V_FIRST_ARTICLE_BOTH_X_FIRST_SOURCE_REQUIRED":
        return "此首件只支援左右皆為 X 方向第一折，請重新確認兩側折序。"
    if detail in ("V_FIRST_ARTICLE_APPROVED_FOLD_CHANGED",
                  "V_FIRST_ARTICLE_APPROVED_BEND_CHANGED"):
        return "首件折彎或折線與原確認資料不符，請核對原折彎及折序後重新匯出。"
    if detail == "V_FIRST_ARTICLE_APPROVED_CUTTING_CHANGED":
        return "首件切割輪廓與原確認圖面不符，請重新核對原料外形及截角。"
    if detail == "V_FIRST_ARTICLE_MARKING_ENDPOINTS_CHANGED":
        return "首件打標位置與原確認資料不符，請重新核對打標後再匯出。"
    if detail.startswith("V_FIRST_ARTICLE_UNAPPROVED_FEATURE"):
        return "首件含未確認的加工特徵，請核對原孔位與打標，不要使用此圖加工。"
    if isinstance(exc, FileExistsError):
        return "已有同名首件圖檔，不會覆蓋。請選擇其他資料夾。"
    return "首件來源或 DXF 驗證未通過，請核對原專案、尺寸、孔型版本、第一折及單片選取後重新匯出。"


def _export_confirmed_tail_v_first_article(designer, flags, draw_stock, group_mode, guard):
    """Collect consent and forward the live source to Engine, not a CHECK DXF."""
    from phase6_manufacturing_adapter import (
        build_manufacturing_request, build_scene_payload_for_app,
        operator_finished_dimensions_for_app,
    )
    try:
        guard()
        request = build_manufacturing_request(
            designer,
            scene_payload_builder=lambda key: build_scene_payload_for_app(designer, key),
            render_data_provider=designer._scene_query_callback,
            part_spec_provider=designer._part_spec_query_callback,
            finished_dimensions_provider=lambda key=None: operator_finished_dimensions_for_app(designer, key),
        )
        guard()
        accepted = messagebox.askyesno(
            "封尾 V 型單件試產",
            "只輸出已確認的 T2／尖點 15 封尾一片，含切割、折線與打標。"
            "\n只供首件試折，不開放量產。是否繼續？",
            default="no",
        )
        if not accepted:
            return
        folder = filedialog.askdirectory(title="選擇首件 DXF 儲存資料夾")
        if not folder:
            return
        paths = manufacturing_api.save_tail_v_first_article_dxf(
            request, flags, folder, draw_stock=draw_stock, group_mode=group_mode,
            confirmed=True, pre_commit_guard=guard,
        )
    except Exception as exc:
        messagebox.showerror("V 首件無法輸出", _tail_first_article_error_text(exc))
        return
    messagebox.showinfo("封尾 V 型單件試產 DXF", "\n".join(paths.values()))


def _capture_live_tail_d4_trial_source(designer):
    """Use the existing complete in-memory Designer source projection."""
    if (getattr(designer, "designer_workspace", None) is None
            or not callable(getattr(designer, "_save_current_part", None))):
        raise ValueError("V_D4_TRIAL_LIVE_SOURCE_REQUIRED")
    from fold_designer_bridge import capture_live_tail_trial_source
    return capture_live_tail_trial_source(designer)


def _export_live_tail_d4_trial(designer, runtime, flags, live_dimensions, draw_stock, group_mode, guard):
    """Capture the current operator source; no project Save/Open prerequisite."""
    try:
        runtime = deepcopy(runtime)
        if not callable(guard):
            raise ValueError("V_D4_TRIAL_CONFIRMATION_AND_SOURCE_GUARD_REQUIRED")

        def verify():
            guard()
            manufacturing_api.require_tail_v_review_source_unchanged(
                runtime, _capture_live_tail_d4_trial_source(designer),
            )
            guard()

        verify()
        order = manufacturing_api.project_operator_tail_lower_v_first_bend_status(runtime)
        if not order["selected"] or order["bottom_left"] != order["bottom_right"]:
            raise ValueError("請明確選擇左右相同第一折；混合折序尚不支援 Ø4 試作。")
        if not messagebox.askyesno(
            "封尾 Ø4 首件試作匯出",
            "僅輸出一片未認證試作料，依當前尺寸及第一折重解 Ø4 無 R／BA 模型。"
            "\n不必先存檔或重開；實測板厚、折彎及間隙未確認。"
            "\n不得用於量產。是否繼續？", default="no",
        ):
            return None
        folder = filedialog.askdirectory(title="首件試作 DXF（未認證）")
        if not folder:
            return None
        result = manufacturing_api.save_live_tail_d4_trial_dxf(
            runtime, flags, os.path.join(folder, "tail_D4_TRIAL_UNCERTIFIED_1PC.dxf"),
            live_dimensions=live_dimensions, draw_stock=draw_stock, group_mode=group_mode,
            pre_commit_guard=verify, confirmed=True,
        )
    except FileExistsError:
        messagebox.showerror("首件試作未輸出", "已有同名圖檔，不會覆蓋。")
        return None
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        logging.getLogger(__name__).warning("Live D4 trial refused: %s", exc, exc_info=True)
        messagebox.showerror("首件試作未輸出",
            "首件來源或 DXF 回讀未通過。請核對當前尺寸、第一折與單片選取後重新匯出。")
        return None
    messagebox.showinfo("封尾 Ø4 首件試作已匯出",
                        f"{result}\n只供一片首件驗證，不具量產資格。")
    return result


def _export_saved_tail_v_2d_review(host, designer, runtime, guard):
    """Explicit 2D review, using the original saved Main project and guard."""
    import hashlib
    controller = getattr(host, "project_controller", None)
    if controller is None or not controller.project_path or controller.has_draft:
        messagebox.showerror("V 尖角 2D 審閱圖未輸出", "請先儲存並重新開啟原專案。")
        return None
    try:
        path = os.path.abspath(os.fspath(controller.project_path))
        epoch = controller.project_load_epoch
        committed = deepcopy(controller.committed_snapshot())
        runtime = deepcopy(runtime)
        if not callable(guard):
            raise ValueError("TAIL_V_REVIEW_SOURCE_GUARD_REQUIRED")
        def verify():
            guard()
            if (getattr(host, "project_controller", None) is not controller
                    or getattr(host, "fold_designer_app", None) is not designer
                    or controller.project_load_epoch != epoch or controller.has_draft
                    or not controller.project_path
                    or os.path.abspath(os.fspath(controller.project_path)) != path):
                raise ValueError("TAIL_V_REVIEW_MAIN_SOURCE_CHANGED")
            manufacturing_api.require_tail_v_review_source_unchanged(committed, controller.committed_snapshot())
            manufacturing_api.require_tail_v_review_source_unchanged(runtime, getattr(designer, "_phase6_input_snapshot", None))
        verify()
        with open(path, "rb") as file:
            digest = hashlib.sha256(file.read()).hexdigest()
        saved = manufacturing_api.resolve_saved_tail_v_review_snapshot(
            path, committed, runtime, expected_source_sha256=digest,
        )
        folder = filedialog.askdirectory(title="選擇 V 尖角 2D 審閱圖資料夾（非加工）")
        if not folder:
            return None
        result = manufacturing_api.save_tail_v_2d_review_dxf(
            path, saved, os.path.join(folder, "tail_V_2D_REVIEW_ONLY_NOT_FOR_NC.dxf"),
            expected_source_sha256=digest, pre_commit_guard=verify,
        )
    except FileExistsError:
        messagebox.showerror("V 尖角 2D 審閱圖未輸出", "已有同名圖檔，不會覆蓋。")
        return None
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        messagebox.showerror("V 尖角 2D 審閱圖未輸出", "專案、板件或審閱圖驗證失敗，請核對原專案及選取。")
        return None
    messagebox.showinfo("V 尖角 2D 審閱圖已保存",
                        f"{result}\n此圖僅供審閱，不具首件、量產或 CNC 資格。")
    return result


def _receiving_export_geometry_guidance(error):
    """Translate the existing Bay resolve rejection without changing geometry."""
    detail = str(error)
    code = detail.removeprefix("canonical resolved export: ")
    if not code.startswith("RECEIVING_BAY_RESOLVE_SOURCE_DIAGNOSTIC:"):
        return None
    logging.getLogger(__name__).warning("Receiving Bay export rejected: %s", detail)
    if "inverse CROSS leaves real 3D collision unrelieved:" in code:
        return "受電箱板件折後仍有實體干涉，請核對該連的截角與折彎設定後再出圖；本次不覆寫既有圖檔。"
    return "受電箱所選連的實體幾何未通過驗證，請核對原專案、欄位及板件後再出圖；本次不覆寫既有圖檔。"


def _selected_marking_export_guidance(error):
    """Present known existing owner refusals without changing the Engine decision."""
    detail = str(error)
    code = detail.removeprefix("canonical resolved export: ")
    messages = {
        "ROOT_MARKING_OWNER_STALE": "所選實體板件身分已變更。請重新選擇原打標板件及欄位後再出圖。",
        "ROOT_MARKING_STORE_RECORD_INVALID": "已保存的實體打標資料無效，請重新開啟原專案並確認打標來源；本次不覆寫既有圖檔。",
        "ROOT_MARKING_STORE_SCHEMA_INVALID": "已保存的實體打標資料格式無效，請重新開啟原專案並確認打標來源；本次不覆寫既有圖檔。",
        "OWNER_MARKING_PERSISTED_RECORD_REQUIRED": "已保存的實體打標資料不完整，請重新開啟原專案並確認打標來源；本次不覆寫既有圖檔。",
        "C_DIVIDER_MARKING_SOURCE_CHANGED": "中隔板的已保存打標來源已變更。請重新開啟原專案並確認板件後再出圖；本次不覆寫既有圖檔。",
        "C_DIVIDER_MARKING_SCOPE_UNSUPPORTED": "目前選取的中隔板打標不支援此批次出圖方式。請重新核對欄位與出圖選取。",
    }
    text = messages.get(code)
    if text is not None:
        logging.getLogger(__name__).warning("Selected marking export rejected: %s", detail)
    return text


def _saved_vault_endcap_export_error_text(exc):
    """Translate the existing saved-endcap refusal, not the export decision."""
    detail = str(exc)
    logging.getLogger(__name__).warning("Saved Vault endcap export rejected: %s", detail, exc_info=True)
    code = detail.partition(":")[0]
    for scope, label in (("HEAD", "封頭"), ("TAIL", "封尾"), ("ENDCAPS", "封頭與封尾")):
        prefix = f"VAULT_SAVED_{scope}_EXPORT_"
        if not code.startswith(prefix):
            continue
        suffix = code[len(prefix):]
        if suffix == "SOURCE_CHANGED":
            return f"{label}的存檔來源已變更，請重新開啟原專案並確認選取板件。本次不覆寫既有圖檔。"
        if suffix == "SOURCE_REQUIRED":
            return f"{label}缺少有效的原始存檔，請先儲存並重新開啟原專案後再出圖。"
        if suffix == "DIMENSIONS_CHANGED":
            return f"{label}的出圖尺寸已變更，請確認尺寸、儲存並重新開啟原專案後再出圖。"
        if suffix == "CONTROLS_CHANGED":
            return f"{label}的出圖設定已變更，請核對折彎、淨空、接合設定及原存檔後再出圖。"
        break
    if code == "ROOT_MARKING_EXISTING_NORMAL_ROUTE_REQUIRED":
        return "所選板件不符合原板件的正式出圖條件。請重新確認已保存打標的封頭或封尾與出圖選取。"
    if code == "WHD_DXF_DESTINATION_CHANGED":
        return "目的檔案已變更，本次已停止覆寫；請重新確認目的檔案後再出圖。"
    if code in ("WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED", "WHD_STAGED_DXF_MANIFEST_MISMATCH"):
        return "暫存出圖內容未通過完整性核對，本批不發布；請重新執行出圖。"
    if isinstance(exc, FileNotFoundError):
        return "找不到原存檔或出圖位置，請核對檔案及資料夾後再出圖。"
    if isinstance(exc, PermissionError):
        return "出圖位置沒有存取權限，請核對路徑後再出圖。"
    return "封頭／封尾正式出圖未通過驗證，請核對原存檔、選取板件及出圖位置，必要時查看診斷紀錄。"


def export_selected_dxf(self, *, tail_trial=False):
    """Batch export selected existing parts through authoritative manufacturing APIs."""
    designer = getattr(self, "fold_designer_app", None)
    source = getattr(designer, "_phase6_committed_source_result", None)
    if source is not None:
        if tail_trial:
            messagebox.showerror("首件試作未輸出", "僅支援金庫型封尾 V 型。")
            return None
        return _export_primary_wire_pull_saved_dxf(self, designer, source)
    # Run before file dialogs or staging; neither a CHECK preview nor an
    # old four-CornerType FinalScene may silently publish as V manufacture.
    try:
        manufacturing_api.require_no_operator_v_miter_gui_check_for_export({
            "v_miter_gui_check_corners": getattr(self, "v_miter_gui_check_corners", {}),
        })
    except (TypeError, ValueError) as exc:
        logging.getLogger(__name__).warning("V miter formal export rejected: %s", exc, exc_info=True)
        if str(exc).startswith("V_MITER_GUI_CHECK_ONLY_UNCERTIFIED"):
            guidance = "V 型斜接尚未認證，禁止當作正式加工圖輸出。請取消試算截角後再出圖；封尾首件請使用專用試作匯出。"
        else:
            guidance = "截角來源無效，請重新開啟專案並核對板件及截角設定後再出圖。"
        messagebox.showerror("V 型斜接尚未認證", guidance)
        return
    self._flush_phase6_authoritative_state()
    existing_parts = self._phase6_current_existing_parts()
    try:
        flags = _selected_export_flags(
            self, existing_parts, _selected_export_indicator_presence(self),
        )
    except ValueError as exc:
        messagebox.showerror("出圖來源無法套用", str(exc))
        return
    if not any(flags.values()):
        messagebox.showwarning("未選擇零件", "請至少勾選一個要輸出的零件。")
        return

    try:
        val = self.get_float_values()
    except ValueError as ex:
        messagebox.showerror("輸入錯誤", str(ex))
        return

    try:
        _validate_selected_indicator_exports(self, flags, val)
    except ValueError as ex:
        messagebox.showerror("指示燈配置無法套用", str(ex))
        return

    # STOCK changes manufacturing output and must not be coerced by the GUI.
    try:
        draw_stock = manufacturing_api.normalize_operator_settings_boolean(
            self.draw_stock_var.get()
        )
    except ValueError as exc:
        messagebox.showerror("STOCK 出圖來源無效", str(exc))
        return

    # Capture the original source *before* file and overwrite dialogs.
    # A live dimension/checkbox/indicator edit may not yet be reflected in
    # _phase6_input_snapshot. Do not publish the old DXF from stale UI intent.
    try:
        operator_source = _selected_dxf_live_operator_sources(self)
        if (operator_source["dimensions"] != val
                or operator_source["flags"] != flags
                or manufacturing_api.normalize_operator_settings_boolean(
                    operator_source["controls"]["stock"]
                ) != draw_stock):
            raise ValueError("DXF 即時操作來源已變更，請重新確認尺寸與出圖選片")
    except (ValueError, TypeError, KeyError) as exc:
        messagebox.showerror("DXF 出圖來源無效", str(exc))
        return
    designer = getattr(self, "fold_designer_app", None)
    source_snapshot = getattr(designer, "_phase6_input_snapshot", None)
    live_trial_source = None
    if tail_trial and isinstance(source_snapshot, Mapping):
        try:
            # Capture current authored settings/Fold/workspace, not the
            # previously opened runtime snapshot or its saved file.
            live_trial_source = _capture_live_tail_d4_trial_source(designer)
            source_snapshot = getattr(designer, "_phase6_input_snapshot", None)
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            logging.getLogger(__name__).warning("Live D4 source refused: %s", exc, exc_info=True)
            messagebox.showerror("首件試作未輸出", "無法取得當前板件來源，請核對尺寸與第一折。")
            return None
    scoped_mark_source = source_snapshot
    if not isinstance(scoped_mark_source, Mapping):
        reader = getattr(getattr(self, "project_controller", None), "committed_snapshot", None)
        scoped_mark_source = reader() if callable(reader) else None
    try:
        group = getattr(self, "receiving_dxf_group_mode_var", None)
        group_mode = group.get() if group is not None else None
        if group_mode in (manufacturing_api.SAVED_C_PHYSICAL_EXPORT_MODE,
                manufacturing_api.SCOPED_BODY_PIECE_PHYSICAL_EXPORT_MODE) and designer is not None:
            from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
            ready_source = current_workspace_marking_source(designer,host=self)
            group_mode = manufacturing_api.normalize_saved_c_selected_export_mode(ready_source,flags,group_mode)
            group_mode = manufacturing_api.normalize_scoped_body_piece_export_mode(ready_source,flags,group_mode)
        manufacturing_api.plan_scoped_base_plate_normal_output(
            scoped_mark_source or {}, flags, group_mode,
        )
    except ValueError as exc:
        logging.getLogger(__name__).warning("Scoped BasePlate export rejected: %s", exc, exc_info=True)
        detail = str(exc)
        if detail == "SCOPED_MARK_SAVED_OWNER_ORPHANED":
            guidance = "原打標所屬的連或底板已不存在，請核對原專案與分連板件；不要將打標套到其他底板。"
        elif detail.startswith("SCOPED_MARK_BASE_PLATE_EXPORT_NOT_RELEASED"):
            guidance = "此專案有分連底板打標。請取消合圖及其他板件選取，單獨勾選底板後再出圖；若仍不符合來源資格，請重新核對原專案。"
        elif detail in ("SCOPED_MARK_SAVED_SOURCE_UNVERIFIED", "SCOPED_MARK_SAVED_SOURCE_INVALID", "SCOPED_MARK_LEDGER_INVALID", "SCOPED_MARK_LEDGER_OWNER_INVALID", "SCOPED_MARK_LEDGER_LINE_OR_CIRCLE_REQUIRED"):
            guidance = "底板打標的保存來源無效或未驗證，請重新開啟原專案並核對分連底板與打標。"
        else:
            guidance = "底板出圖來源不符，請核對當前連、底板選取及已儲存的板件來源後再試。"
        messagebox.showerror("底板無法輸出", guidance)
        return
    saved_endcap = None
    if not callable(getattr(designer, "_phase6_resolve_manufacturing_geometry", None)):
        if isinstance(scoped_mark_source, Mapping):
            try:
                controller = getattr(self, "project_controller", None)
                project_path = getattr(controller, "project_path", None)
                saved_endcap = manufacturing_api.resolve_saved_vault_marked_endcap_export(
                    project_path, scoped_mark_source, flags, operator_source,
                    live_endcap_controls=_live_vault_saved_endcap_controls(self),
                )
            except (OSError, ValueError, TypeError, KeyError) as exc:
                messagebox.showerror("封頭／封尾無法輸出", _saved_vault_endcap_export_error_text(exc))
                return
    if saved_endcap is not None:
        epoch = controller.project_load_epoch
        path = os.path.abspath(os.fspath(project_path))
        digest, saved_snapshot, saved_geometry = saved_endcap
        saved_part_key = (saved_geometry.parts[0].part_key if len(saved_geometry.parts) == 1
                          else "endcaps")

        def read_current_vault_saved_endcap():
            active_path = controller.project_path
            if (getattr(self, "project_controller", None) is not controller
                    or getattr(self, "fold_designer_app", None) is not designer
                    or controller.project_load_epoch != epoch
                    or controller.has_draft
                    or not active_path or os.path.abspath(os.fspath(active_path)) != path
                    or controller.committed_snapshot() != saved_snapshot
                    or _selected_dxf_live_operator_sources(self) != operator_source):
                raise ValueError(f"VAULT_SAVED_{saved_part_key.upper()}_EXPORT_SOURCE_CHANGED")
            _, snapshot, geometry = manufacturing_api.resolve_saved_vault_marked_endcap_export(
                path, controller.committed_snapshot(), flags, operator_source,
                live_endcap_controls=_live_vault_saved_endcap_controls(self), expected_sha256=digest,
            )
            return snapshot, geometry
    if isinstance(source_snapshot, Mapping):
        try:
            # Complete the existing selected-workspace source projection
            # before sealing the export transaction. It synchronizes the
            # active Bay's canonical derived placement (e.g. NFB base depth);
            # the same projection after the seal must be a readback, not an
            # initial refresh. The actual guard still checks every field.
            if not tail_trial and getattr(designer, "designer_workspace", None) is not None:
                from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
                current_workspace_marking_source(designer, host=self)
            final_publish_guard = _current_authoritative_export_guard(
                designer, source_snapshot, host=self,
                operator_source=operator_source,
                operator_source_reader=lambda: _selected_dxf_live_operator_sources(self),
            )
        except Exception as exc:
            messagebox.showerror("DXF 出圖來源無效", str(exc))
            return
    elif callable(getattr(designer, "_phase6_resolve_manufacturing_geometry", None)):
        messagebox.showerror("DXF 出圖來源無效", "缺少現行製造來源快照")
        return
    else:
        # A legacy no-Designer multi-door route still has real authored cell
        # features and an operator's selection. Witness those raw inputs and
        # the same Main project epoch; never invent a manufacturing snapshot.
        final_publish_guard = None
        try:
            multi_door_request = (
                any(flags.get(key) for key in ("door", "indicator_box", "indicator_door"))
                and getattr(self, "multi_door_enabled_var", None) is not None
                and manufacturing_api.normalize_operator_settings_boolean(operator_source["controls"]["multi_door"])
            )
        except ValueError as exc:
            logging.getLogger(__name__).warning("Multi-door source selection rejected: %s", exc)
            messagebox.showerror("多門格來源無效", "請核對多門格設定後重新出圖。")
            return
        if multi_door_request:
            final_publish_guard = _current_authoritative_export_guard(
                designer, source_snapshot, host=self, operator_source=operator_source,
                operator_source_reader=lambda: _selected_dxf_live_operator_sources(self),
            )

    if isinstance(source_snapshot, Mapping):
        # The Main Receiving dropdown keeps its value even while disabled
        # for Vault. It is not an operator grouping request for a Vault trial.
        trial_group_mode = group_mode
        if (
            group_mode in ("PER_SET", "ALL", "END_VS_MIDDLE")
            and manufacturing_api.resolve_live_cabinet_family(source_snapshot) == "金庫型"
        ):
            trial_group_mode = None
        try:
            first_article = manufacturing_api.requires_tail_v_first_article_confirmation(
                live_trial_source if tail_trial else source_snapshot,
                flags, draw_stock=draw_stock, group_mode=trial_group_mode,
            )
        except ValueError as exc:
            messagebox.showerror("V 首件無法輸出", _tail_first_article_error_text(exc))
            return
        if first_article:
            if tail_trial:
                return _export_live_tail_d4_trial(
                    designer, live_trial_source, flags, val, draw_stock,
                    trial_group_mode, final_publish_guard,
                )
            try:
                review = manufacturing_api.requires_saved_tail_v_2d_review(
                    source_snapshot, flags, draw_stock=draw_stock, group_mode=trial_group_mode,
                )
            except ValueError:
                messagebox.showerror("V 尖角 2D 審閱圖未輸出", "請核對封尾保存打標來源。")
                return
            if review:
                return _export_saved_tail_v_2d_review(
                    self, designer, source_snapshot, final_publish_guard,
                )
            return _export_confirmed_tail_v_first_article(
                designer, flags, draw_stock, trial_group_mode, final_publish_guard,
            )

    if tail_trial:
        messagebox.showerror("首件試作未輸出", "請單獨選取金庫型 V 型封尾並確認第一折。")
        return None

    owner_transport = []
    component_transport = []
    owner_session_guard = read_current_vault_saved_endcap if saved_endcap is not None else None
    if designer is not None and getattr(designer, "designer_workspace", None) is not None:
        from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
        try:
            marking_source = current_workspace_marking_source(designer, host=self)
            selected_side_frame_marking_witness = manufacturing_api.plan_selected_side_frame_marking_export(
                marking_source, flags, group_mode=group_mode,
            )
            _require_selected_upper_panel_main_owner(
                self, marking_source, flags,
                selected_side_frame_marking_witness=selected_side_frame_marking_witness,
            )
            selected_c_owner = _selected_receiving_c_main_export(self, marking_source, flags, group_mode)
            if selected_c_owner is not None:
                from hashlib import sha256
                from pathlib import Path

                current_path = getattr(getattr(self, "project_controller", None), "project_path", None)
                if not current_path or not callable(final_publish_guard):
                    raise ValueError("C_DIVIDER_MARKING_SOURCE_CHANGED")
                from phase6_project_file import read_project

                path = Path(current_path)
                digest = sha256(path.read_bytes()).digest()
                saved_source = read_project(path)["snapshot"]
                manufacturing_api.require_saved_receiving_c_main_export_basis(
                    saved_source, marking_source, selected_c_owner,
                )
                if sha256(path.read_bytes()).digest() != digest:
                    raise ValueError("C_DIVIDER_MARKING_SOURCE_CHANGED")

                def verify_selected_c_owner():
                    final_publish_guard()
                    current = current_workspace_marking_source(designer, host=self)
                    if (_selected_receiving_c_main_export(self, current, flags, group_mode) != selected_c_owner
                            or sha256(path.read_bytes()).digest() != digest):
                        raise ValueError("C_DIVIDER_MARKING_SOURCE_CHANGED")

                owner_session_guard = verify_selected_c_owner
            elif manufacturing_api.require_existing_normal_owner_marking_route(
                marking_source, flags, ordinary=True,
                selected_side_frame_marking_witness=selected_side_frame_marking_witness,
            ):
                owner_session_guard = final_publish_guard
        except (OSError, ValueError) as exc:
            messagebox.showerror("DXF", _selected_marking_export_guidance(exc) or str(exc))
            return

    def remember_owner_transport(guard, verified_bytes):
        owner_transport.append((guard, verified_bytes))

    owner_ports = ({"owner_guard_sink": remember_owner_transport, "owner_session_guard": owner_session_guard,
                    "component_seals_sink": component_transport.append}
                   if owner_session_guard is not None else {})

    folder = filedialog.askdirectory(title="選擇 DXF 檔案儲存資料夾")
    if not folder:
        return

    # The operator can edit a live cell during the folder chooser. Recheck
    # before producing any stages and again at existing atomic publication.
    if final_publish_guard is not None and not isinstance(source_snapshot, Mapping):
        try:
            final_publish_guard()
        except (ValueError, TypeError, KeyError, OSError) as exc:
            logging.getLogger(__name__).warning("Legacy selected export source rejected: %s", exc)
            messagebox.showerror("DXF 出圖來源無效", "DXF 即時操作來源已變更，請重新確認尺寸、孔位與出圖選片。")
            return

    # T-012 project-batch atomicity: serialize every requested file into an
    # isolated staging directory first. Any validation/serialization failure
    # leaves the operator-selected destination untouched.
    skipped_unconfigured_base = False
    try:
        stage_context = tempfile.TemporaryDirectory(prefix=".whd-export-stage-", dir=folder)
    except OSError as exc:
        logging.getLogger(__name__).warning("Selected DXF stage directory unavailable: %s", exc, exc_info=True)
        messagebox.showerror(
            "輸出失敗",
            "無法在所選輸出資料夾建立暫存檔案。請確認資料夾仍存在且可寫入，再重新出圖；本次不覆寫既有圖檔。",
        )
        return
    with stage_context as stage_folder:
        if saved_endcap is not None:
            try:
                read_current_vault_saved_endcap()
                outputs = manufacturing_api.save_selected_resolved_manufacturing_dxf(
                    saved_snapshot, saved_geometry, flags, stage_folder,
                    read_current_owner_source=read_current_vault_saved_endcap,
                    owner_guard_sink=remember_owner_transport,
                )
                exported, errors = [os.path.basename(file) for file in outputs.values()], []
            except (OSError, ValueError, TypeError, KeyError) as exc:
                messagebox.showerror("封頭／封尾無法輸出", _saved_vault_endcap_export_error_text(exc))
                return
        else:
            exported, errors = _export_selected_parts(
                self, stage_folder, val, flags, draw_stock, **owner_ports
            )
        retry_intent = manufacturing_api.plan_unconfigured_receiving_base_export_retry(
            errors, flags,
        )
        if retry_intent is not None:
            other_flags = dict(retry_intent)
            if not any(other_flags.values()):
                errors = [
                    "受電箱底板尚未設定實體板型與尺寸。"
                    "請到「底板」設定選擇左／中／右板型、填妥尺寸並套用，再輸出。"
                ]
            elif not messagebox.askyesno(
                "受電箱底板尚未配置",
                "選取的受電箱底板尚未設定實體板型與尺寸，不能製造 DXF。\n\n"
                "是否只輸出其餘已選取、通過驗證的板件？\n"
                "底板不會輸出，這不是整箱製造完成。",
                default="no",
            ):
                return
            else:
                # Re-run through the same manufacturing authority with only
                # the explicitly excluded base plate removed from selection.
                # Other source/provenance failures must continue to block.
                owner_transport.clear()
                component_transport.clear()
                exported, errors = _export_selected_parts(
                    self, stage_folder, val, other_flags, draw_stock, **owner_ports
                )
                skipped_unconfigured_base = bool(exported) and not errors
        if errors:
            operator_errors = []
            for error in errors:
                if error == "canonical resolved export: RECEIVING_BAY_EXPORT_IDENTITY_MISMATCH":
                    logging.getLogger(__name__).warning("%s", error)
                    error = "受電箱選取的板件與欄位不符。請重新開啟專案，確認欄位與板件後再出圖。"
                operator_errors.append(
                    _receiving_export_geometry_guidance(error)
                    or _selected_marking_export_guidance(error)
                    or _selected_export_integrity_guidance(error) or error
                )
            messagebox.showerror("輸出失敗", "\n".join(operator_errors))
            return
        if not exported:
            messagebox.showerror("輸出失敗", "沒有產生任何 DXF 檔案。")
            return
        # Transport-only consistency: the GUI must publish exactly the files
        # the authoritative Engine exporter reported, not every stray file
        # that happens to be present in the stage directory. Conversely a
        # reported but missing physical DXF may not become a false success.
        # This does not classify parts or derive any manufacturing geometry.
        try:
            staged_manifest = _seal_staged_export_manifest(stage_folder, exported)
            if owner_session_guard is not None and not owner_transport:
                raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH)
            if owner_transport:
                if len(owner_transport) != 1 or len(component_transport) > 1:
                    raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH)
                partitions = [owner_transport[0][1], *component_transport]
                verified = manufacturing_api.reconcile_verified_project_dxf_seals(
                    stage_folder, partitions,
                )
                if verified != staged_manifest:
                    raise ValueError(_STAGED_DXF_MANIFEST_MISMATCH)
        except (ValueError, TypeError, OSError) as exc:
            messagebox.showerror(
                "輸出失敗",
                _saved_vault_endcap_export_error_text(exc) if saved_endcap is not None
                else (_selected_export_integrity_guidance(exc) or str(exc)),
            )
            return
        partial_report = getattr(self, "_phase6_nfb_partial_export_report", None)
        if partial_report is not None:
            details = "\n".join(
                f"{row['version_id']} / {row['part_id']}：{row['status']}，"
                f"{row['actual_count']} 片" + (f"（{row['reason']}）" if row['reason'] else "")
                for row in partial_report["rows"])
            if not messagebox.askyesno(
                    "NFB 僅部分匯出",
                    f"可出 {partial_report['actual_export_count']} 片；"
                    f"受阻 {partial_report['held_actual_count']} 片。\n"
                    "此批不是整套完成；PAD／耳朵裝配尚未驗收。\n\n"
                    + details + "\n\n是否匯出以上合法板件與清單？"):
                return
        # Named outputs must not silently overwrite a previous export.
        designer = getattr(self, "fold_designer_app", None)
        live = getattr(designer, "_phase6_input_snapshot", None) or {}
        mode_field = getattr(self, "receiving_dxf_group_mode_var", None)
        new_named_mode = saved_endcap is not None or (
            mode_field is not None and
            isinstance(live, Mapping) and
            manufacturing_api.resolve_live_cabinet_family(live) in {"受電箱", "金庫型"}
        )
        approved_destinations = None
        if new_named_mode:
            try:
                approved_destinations = manufacturing_api.snapshot_existing_staged_project_dxf_destinations(
                    folder, exported,
                )
            except (OSError, ValueError) as ex:
                messagebox.showerror(
                    "輸出失敗", _saved_vault_endcap_export_error_text(ex) if saved_endcap is not None
                    else f"無法確認既有 DXF：{ex}",
                )
                return
            if approved_destinations and not messagebox.askyesno(
                "DXF 檔名已存在",
                "以下 DXF 已存在，確定要覆寫嗎？\n" + "\n".join(approved_destinations),
                default="no",
            ):
                return
        def check_owned_outer_publish():
            owner_session_guard()
            owner_transport[0][0]()

        try:
            commit_guard = check_owned_outer_publish if owner_transport else final_publish_guard
            committed = _commit_staged_project_export(
                stage_folder, folder, pre_commit_guard=commit_guard,
                expected_manifest=staged_manifest, verify_moved_bytes=True,
                allow_nfb_partial_manifest=partial_report is not None,
                approved_destinations=approved_destinations,
            )
        except Exception as ex:
            messagebox.showerror(
                "輸出失敗", _saved_vault_endcap_export_error_text(ex) if saved_endcap is not None
                else (_selected_marking_export_guidance(ex)
                      or _selected_export_integrity_guidance(ex) or f"批次提交失敗：{ex}"),
            )
            return

    messagebox.showinfo(
        ("部分 DXF 輸出完成" if skipped_unconfigured_base
         else "NFB 部分匯出完成" if partial_report is not None else "輸出成功"),
        ("受電箱底板尚未配置，已排除底板；僅輸出其他已驗證板件，並非整箱完成。\n"
         if skipped_unconfigured_base else "")
        + ("僅完成已驗證板件，整套尚未完成。\n" if partial_report is not None else "")
        + f"已成功輸出 {len(committed)} 個檔案至：\n{folder}\n\n"
        + "\n".join(f"  • {name}" for name in committed),
    )


def export_receiving_pad_base_part_only_dxf(self):
    """One explicit operator action for source-verified PAD+Base paired Q DXF.

    Full cabinet batch manufacturing is independent and remains guarded.
    Material/process and quantity must be provided by the operator, not
    inferred from an NFB model name or baked in as a supplier default.
    """
    from pathlib import Path
    from tkinter import simpledialog
    try:
        self._flush_phase6_authoritative_state()
        designer = getattr(self, "fold_designer_app", None)
        snapshot = getattr(designer, "_phase6_input_snapshot", None)
        manufacturing_api.require_receiving_pad_base_export_preflight(snapshot)
        # Modal dialogs can change the saved Bay, Hole Editor or active
        # workspace without affecting the already resolved 3D sheets.
        # Witness only authored source; Engine still owns manufacture.
        source_guard = _current_authoritative_export_guard(
            designer, snapshot,
            operator_source=_independent_export_live_operator_source(self),
            operator_source_reader=lambda: _independent_export_live_operator_source(self),
        )
        from fold_designer_bridge import _phase6_final_scene_adapter
        scene = _phase6_final_scene_adapter(designer).query_assembly_render_data()
        parts=tuple(scene.assembly_parts)
        if not parts:
            raise ValueError("PAD＋底板沒有已核對的 3D 實體裝配")
        material=simpledialog.askstring(
            "PAD＋底板材質", "輸入本批材質／規格（例如專案既有的材質代號）：")
        if material is None:
            return
        material=material.strip()
        if not material:
            raise ValueError("PAD＋底板出圖需要明確材質，不可使用預設猜測")
        process=simpledialog.askstring(
            "PAD＋底板製程", "輸入本批製程或製造路線：")
        if process is None:
            return
        process=process.strip()
        if not process:
            raise ValueError("PAD＋底板出圖需要明確製程")
        qty=simpledialog.askinteger(
            "PAD＋底板版本件數", "這個箱體版本的數量：",
            initialvalue=1,minvalue=1)
        if qty is None:
            return
        # Only Engine may select a persisted Quantity version or Set/Bay
        # manufacturing identity. UI supplies material, process and Q only.
        source_guard()
        selected = manufacturing_api.resolve_receiving_pad_base_export_source(snapshot)
        snapshot, version_id = selected.snapshot, selected.version_id
        # A Quantity version may project a different committed source than
        # the root. Validate its raw physical T before choosing an output path
        # or creating ManufacturingParameters; float(True) is never 1 mm.
        sheet_t = manufacturing_api.normalize_operator_source_dimension(
            snapshot.get("t"), field="t",
        )
        root=filedialog.askdirectory(title="選擇 PAD＋底板 CHECK/Q 輸出資料夾")
        if not root:
            return
        output=Path(root)/(manufacturing_api.safe_dxf_part_stem(version_id)+"__PAD_BASE_PAIR_CHECK_Q")
        result=manufacturing_api.export_verified_pad_base_part_only(
            snapshot,parts,output,version_id=version_id,box_count=qty,
            parameters=manufacturing_api.ManufacturingParameters(material,sheet_t,process),
            pre_commit_guard=source_guard,
        )
    except (ValueError, TypeError, KeyError, FileExistsError, OSError) as exc:
        messagebox.showerror("PAD＋底板無法製造輸出", str(exc))
        return
    messagebox.showinfo(
        "PAD＋底板 CHECK/Q 部分出圖完成",
        f"已核對並輸出 PAD {result.pad_piece_count} 片、"
        f"底板 {result.base_piece_count} 片。\\n"
        f"資料夾：{result.output_directory}\\n"
        "此出圖只包含 PAD＋底板；不代表整箱製造已驗收。",
    )
    return result


def _single_door_indicator_state_snapshot(self):
    # Read operator flags through the same public Engine gate as the physical
    # presence transaction: bool("false") must never create saved holes.
    box_enabled = manufacturing_api.normalize_operator_settings_boolean(
        self.is_indicator_box_var.get()
    )
    if box_enabled:
        mode = "indicator_box"
        layer_var = self.indicator_l_var
        group_vars = self.indicator_layer_g_vars
    else:
        door_enabled = manufacturing_api.normalize_operator_settings_boolean(
            self.is_door_indicator_var.get()
        )
        mode = "indicator" if door_enabled else "none"
        layer_var = self.door_indicator_l_var
        group_vars = self.door_indicator_layer_g_vars
    if mode != "none":
        # Live physical holes are validated before display repair or export.
        # Preserve the raw operator values: int()/clamp/default and bool()
        # coercion here could turn corrupt input into manufactured holes.
        validated = manufacturing_api.normalize_operator_hole_editor_indicator_state({
            "mode": mode,
            "layers": layer_var.get(),
            "groups": [variable.get() for variable in group_vars[:6]],
            "offset_x": self.door_indicator_offset_x,
            "offset_y": self.door_indicator_offset_y,
            "is_box_dist": self.is_box_dist_var.get(),
        })
        return {
            **validated,
            "enabled": mode == "indicator",
            "box_enabled": mode == "indicator_box",
        }
    # A disabled mode has no physical holes. Preserve raw old controls:
    # the public Engine display projection, not GUI casts or clamping,
    # owns legacy repair. This projection never authorizes CUTTING/Save.
    return manufacturing_api.project_operator_door_indicator_display_state({
        "mode": mode,
        "layers": layer_var.get(),
        "groups": [variable.get() for variable in group_vars[:6]],
        "offset_x": self.door_indicator_offset_x,
        "offset_y": self.door_indicator_offset_y,
        "is_box_dist": self.is_box_dist_var.get(),
    }, legacy_inactive_single_door=True)


def _apply_single_door_indicator_state(self, state):
    # Commit is a physical source boundary, not a legacy display read.
    # Reject malformed active hole counts/offsets before mutating any Tk flag.
    state = manufacturing_api.project_operator_door_cell_indicator_manufacturing_source(
        state
    )
    mode = state["mode"]
    self.is_door_indicator_var.set(mode == "indicator")
    self.is_indicator_box_var.set(mode == "indicator_box")
    layers = state["layers"]
    groups = state["groups"]
    self.door_indicator_l_var.set(str(layers))
    self.indicator_l_var.set(str(layers))
    for index in range(6):
        self.door_indicator_layer_g_vars[index].set(str(groups[index]))
        self.indicator_layer_g_vars[index].set(str(groups[index]))
    self.door_indicator_offset_x = state["offset_x"]
    self.door_indicator_offset_y = state["offset_y"]
    self.is_box_dist_var.set(state["is_box_dist"])
    self._request_phase6_update("geometry")


def _apply_multi_door_indicator_state(self, key, state):
    # Validate the original cell input with the same public Engine gate
    # used for Save→Reload and manufacturing, not its forgiving UI display.
    # This must finish before touching live cell dictionaries or snapshots.
    normalized = manufacturing_api.project_operator_door_layout_indicator_snapshot_states(
        {str(key): state}
    )[str(key)]
    target = self.door_layout_indicator_states.get(key)
    if target is None:
        self.door_layout_indicator_states[key] = normalized
    else:
        target.clear()
        target.update(normalized)
    designer = getattr(self, "fold_designer_app", None)
    if designer is not None and isinstance(getattr(designer, "_phase6_input_snapshot", None), dict):
        designer._phase6_input_snapshot["door_layout_indicator_states"] = {
            k: dict(v) for k, v in self.door_layout_indicator_states.items()
        }
    self._request_phase6_update("geometry")
