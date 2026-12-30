"""Connect physical preview identities to their existing hole owners."""


def open_workspace_sheet_editor(host, key, *, verified_only=False):
    from phase6_manufacturing_adapter import build_scene_payload_for_app
    from phase6_part_navigation import operator_part_label
    from ae_engine import manufacturing_api

    app = host.fold_designer_app
    workspace = app.designer_workspace
    if key not in workspace.available_parts:
        raise ValueError(f'板件已不存在：{key}')

    def current_context(payload=None):
        piece = manufacturing_api.is_box_body_physical_piece_key(key)
        query_key = 'box_body' if piece else key
        if payload is None:
            payload = build_scene_payload_for_app(app, query_key)
        payload['features'] = ()  # baseline must not duplicate editable holes
        if piece:
            payload['physical_piece_features'] = {}
        render = host._query_fold_designer_render_data(query_key, payload)
        custom_spec = None
        if manufacturing_api.is_custom_part(key):
            custom_spec, _ = host._fold_designer_part_spec_from_payload(key, payload)
        return payload, manufacturing_api.resolve_physical_sheet_editor_context(
            key, render, custom_spec=custom_spec,
        )

    features = workspace.features_for(key)
    snapshot = current_workspace_marking_source(app, include_saved_c=False)
    top_owner = manufacturing_api.resolve_saved_upper_top_frame_marking_owner(snapshot, key)
    saved_c_owner = manufacturing_api.resolve_saved_c_marking_owner(snapshot, key)
    selected_c_scope = manufacturing_api.selected_receiving_c_marking_scope(
        snapshot, key, current_workspace=host.workspace_controller.workspace_snapshot(),
    ) if saved_c_owner is None and getattr(host, "workspace_controller", None) is not None else None
    if selected_c_scope is not None:
        from tkinter import messagebox
        if not messagebox.askyesno(
            '選擇中隔板', '只對目前選取的格位中隔板打標？', parent=host,
        ):
            return None
        return _open_selected_c_divider_marking_editor(host, key, selected_c_scope[2])
    side_owner = manufacturing_api.resolve_saved_upper_side_frame_occupant(snapshot, key)
    if side_owner is None:
        selected_owner = manufacturing_api.select_saved_selected_side_frame_marking_owner(
            snapshot, part_key=key,
        )
        if selected_owner is not None:
            from tkinter import messagebox
            if not messagebox.askyesno(
                '選擇實體板件',
                f'只對目前組合體選取的上層內門{manufacturing_api.upper_side_frame_marking_side_label(key)}側框打標？\n'
                f'Set ID：{selected_owner.set_id}\nBay ID：{selected_owner.bay_id}',
                parent=host,
            ):
                return None
            return _open_selected_side_frame_marking_editor(
                host, key, selected_owner,
            )
    marking_entry = None
    if top_owner is not None:
        epoch = host.project_controller.project_load_epoch

        def marking_entry(close_hole_editor):
            _require_current_project(host, app, workspace, epoch)
            return _open_saved_derived_marking_editor(
                host, key, before_present=close_hole_editor, expected_owner=top_owner,
                resolve_owner=manufacturing_api.resolve_saved_upper_top_frame_marking_owner,
                commit_name="commit_saved_upper_top_frame_marking",
                require_main_owner=manufacturing_api.require_current_saved_upper_top_frame_occupant,
            )
    elif side_owner is not None:
        epoch = host.project_controller.project_load_epoch

        def marking_entry(close_hole_editor):
            _require_current_project(host, app, workspace, epoch)
            return _open_saved_derived_marking_editor(
                host, key, before_present=close_hole_editor, expected_owner=side_owner,
                resolve_owner=manufacturing_api.resolve_saved_upper_side_frame_occupant,
                commit_name="commit_saved_upper_side_frame_marking",
                require_main_owner=lambda snapshot, current, *, expected_owner:
                    manufacturing_api.require_current_saved_upper_side_frame_occupant(
                        snapshot, current, part_key=key, expected_owner=expected_owner),
            )
    elif saved_c_owner is not None:
        epoch = host.project_controller.project_load_epoch

        def marking_entry(close_hole_editor):
            _require_current_project(host, app, workspace, epoch)
            return _open_saved_c_divider_marking_editor(
                host, key, before_present=close_hole_editor, expected_owner=saved_c_owner,
            )
    owner = manufacturing_api.resolve_workspace_physical_root_owner(snapshot, key)
    claim = owner is not None and manufacturing_api.read_workspace_marking_owner_record(snapshot, owner)
    if owner is not None and manufacturing_api.is_custom_part(key):
        epoch = host.project_controller.project_load_epoch
        def marking_entry(close_hole_editor):
            _require_current_project(host, app, workspace, epoch)
            return _open_custom_saved_marking_editor(host, key, owner, close_hole_editor)
    legacy_marks = any(manufacturing_api.is_manual_mark(row) for row in features)
    if claim and legacy_marks:
        raise ValueError("ROOT_MARKING_SOURCE_STALE")
    body_piece_marking = (snapshot and not legacy_marks and not verified_only
                          and manufacturing_api.supports_box_body_piece_marking_editor(snapshot, key))
    if body_piece_marking:
        # Resolve the explicitly selected Bay before asking the legacy role-only
        # render path for a stock surface. The latter cannot witness two Bays.
        reader = getattr(getattr(host,"workspace_controller",None),"workspace_snapshot",None)
        scope = manufacturing_api.selected_receiving_body_piece_marking_scope(
            snapshot,key,current_workspace=reader() if callable(reader) else None,
        )
        if scope is not None:
            from tkinter import messagebox
            if not messagebox.askyesno(
                "選擇實體板件", f"只對目前選取的箱身分片打標？\nSet ID：{scope[2]}\nBay ID：{scope[3]}",
                parent=host,
            ):
                return None
            return _open_selected_receiving_body_piece_marking_editor(host,key,scope)
    selected_payload = None
    if verified_only and key == "door":
        selected_payload = build_scene_payload_for_app(app, key)
        if manufacturing_api.select_legacy_quantity_door_hole_source(
            snapshot, selected_payload, key, features=features,
        ):
            # The ordinary Door editor reads its actual live Indicator controls.
            # This route never supplies a saved marking or manufacturing receipt.
            return None
    try:
        payload, context = current_context(selected_payload)
    except manufacturing_api.PhysicalSheetGeometryError:
        # An old ordinary BasePlate may still have a hole-only editor without
        # a resolvable stock scene. Preserve access, never mask a saved mark.
        if key == "base_plate" and verified_only and not claim and not legacy_marks:
            return None
        raise
    if body_piece_marking:
        return _open_structural_sheet_marking_editor(host, key, payload, context, features)
    opened = (
        manufacturing_api.open_physical_sheet_marking(key, context=context, features=features)
        if manufacturing_api.first_sheet_manual_marking_supported(key, context.render_data)
        else None
    )
    project_epoch = host.project_controller.project_load_epoch if opened is not None else None

    if snapshot and (opened is not None or verified_only) and not legacy_marks:
        if claim and manufacturing_api.quantity_marking_can_offer_legacy_transfer(snapshot, key):
            if not _offer_legacy_quantity_marking_transfer(host, key):
                return None
            snapshot = current_workspace_marking_source(app)
        if manufacturing_api.uses_quantity_physical_marking_editor(snapshot, key):
            return _open_version_bound_workspace_marking_editor(host, key, context, features)
        try:
            return _open_owner_bound_workspace_marking_editor(
                host, key, editing_context=context, role_features=features,
            )
        except ValueError as exc:
            # Only explicit ordinary capability absence selects legacy. A
            # stale/corrupt bound source must not silently fall through.
            if claim:
                raise
            if not (str(exc) == "PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED"
                    or (verified_only and str(exc).startswith((
                        "OWNER_MARKING_", "MARKING_PREVIEW_",
                    )))):
                raise
    if verified_only:
        return None
    if claim and not manufacturing_api.is_custom_part(key):
        raise ValueError("ROOT_MARKING_SOURCE_STALE")

    def commit(pending):
        if claim and manufacturing_api.is_custom_part(key):
            raise ValueError("ROOT_MARKING_SOURCE_STALE")
        if key not in workspace.available_parts:
            raise ValueError(f'板件已不存在：{key}')
        if opened is not None:
            _require_current_project(host, app, workspace, project_epoch)
            _, fresh_context = current_context()
            fresh = manufacturing_api.open_physical_sheet_marking(
                key, context=fresh_context, features=workspace.features_for(key),
            )
            accepted = manufacturing_api.commit_physical_sheet_marking(fresh, opened, pending).features
        else:
            accepted = manufacturing_api.propose_operator_physical_sheet_hole_features(
                key, context, pending,
            )
        workspace.stash_features(key, accepted)
        if workspace.active_part == key:
            app._load_part_holes(key)
        app.submit_update_intent('geometry', commit=True)

    # Physical edits remain transient until confirmed.  Cancel restores
    # the session's original Features without re-submitting a stale mark.
    def validate_before_confirm(pending):
        commit(pending)

    return _present_physical_sheet_editor(
        host, key, operator_part_label(key, snapshot=payload), context, features,
        opened, validate_before_confirm, sync_callback=commit,
        open_marking_editor=marking_entry,
    )


def current_workspace_marking_source(app, *, host=None, include_saved_c=True, custom_part_key=None, include_custom_workspace=False, include_scoped_body=False):
    """Transport selected workspace authority; GUI does not classify records."""
    from collections.abc import Mapping
    from ae_engine import manufacturing_api as api

    source = getattr(app, "_phase6_input_snapshot", None)
    reader = getattr(getattr(app, "designer_workspace", None), "snapshot", None)
    # The legacy independent sheet editor owns only surface + Features. It
    # has no project-owned marking capability and must retain its hole path.
    state = reader() if callable(reader) else None
    if not isinstance(source, Mapping) or not isinstance(state, Mapping):
        for readable in (source, state):
            if not isinstance(readable, Mapping):
                continue
            nested = readable.get("workspace")
            nested = nested if isinstance(nested, Mapping) else {}
            raw = readable.get(api.ROOT_MARKING_STORE_KEY, nested.get(api.ROOT_MARKING_STORE_KEY))
            if api.normalize_workspace_root_marking_store(raw)["records"]:
                raise ValueError("ROOT_MARKING_PROJECT_SOURCE_REQUIRED")
        return {}
    snapshot = dict(source)
    if custom_part_key is not None or include_custom_workspace:
        if custom_part_key is not None and not api.is_custom_part(custom_part_key):
            raise ValueError("PHYSICAL_MARKING_CUSTOM_SOURCE_REQUIRED")
        nested = dict(snapshot.get("workspace") or {})
        for field in ("part_profiles", "custom_parts", "part_features"):
            if field in state:
                snapshot[field] = state[field]
                nested[field] = state[field]
        snapshot["workspace"] = nested
    for field in ("existing_parts", "part_features", "box_body_structure", "active_mode", "quantity", api.ROOT_PHYSICAL_OCCUPANCY_KEY, api.ROOT_MARKING_STORE_KEY):
        if field in state:
            snapshot[field] = state[field]
        elif field in (api.ROOT_PHYSICAL_OCCUPANCY_KEY, api.ROOT_MARKING_STORE_KEY):
            snapshot.pop(field, None)
    workspace = snapshot.get("workspace")
    if isinstance(workspace, dict):
        snapshot["workspace"] = {k: v for k, v in workspace.items()
                                 if k not in (api.ROOT_PHYSICAL_OCCUPANCY_KEY, api.ROOT_MARKING_STORE_KEY)}
    scoped_body = include_scoped_body or api.supports_scoped_body_piece_physical_export_mode(snapshot)
    if scoped_body or (include_saved_c and (api.needs_current_saved_c_marking_source(snapshot)
                            or api.resolve_saved_upper_panel_marking_owner(snapshot, api.UPPER_PANEL_KEY) is not None
                            or api.resolve_saved_upper_top_frame_marking_owner(snapshot, api.TOP_FRAME_KEY) is not None
                            or api.has_saved_upper_side_frame_marking_owner(snapshot))):
        # Existing complete live-sync transport, not a fabricated saved cache.
        # The Engine C source proof still compares both representations.
        from fold_designer_bridge import _phase6_corner_transaction_payload
        payload = _phase6_corner_transaction_payload(app)
        snapshot = {**snapshot, **payload["settings"], **app._phase6_box_whd, **payload}
        reader = getattr(getattr(host, "workspace_controller", None), "workspace_snapshot", None)
        if callable(reader) and include_saved_c:
            api.require_current_saved_c_marking_occupant(snapshot, reader())
    return snapshot


def _open_selected_receiving_body_piece_marking_editor(host,key,expected_scope):
    from ae_engine import manufacturing_api as api
    import fold_designer_bridge as bridge
    from phase6_part_navigation import operator_part_label

    app = host.fold_designer_app
    workspace = app.designer_workspace
    epoch = host.project_controller.project_load_epoch
    composition = bridge._phase6_composition(app)
    adapter = composition.receiving_adapter(vars(bridge))

    def read_current():
        _require_current_project(host,app,workspace,epoch)
        snapshot = current_workspace_marking_source(app,host=host,include_scoped_body=True)
        current = host.workspace_controller.workspace_snapshot()
        scope = api.selected_receiving_body_piece_marking_scope(snapshot,key,current_workspace=current)
        if (scope != expected_scope or adapter.layout != snapshot["receiving_layout"]
                or (adapter.selection.set_index,adapter.selection.bay_index) != scope[:2]):
            raise ValueError("ROOT_MARKING_OWNER_STALE")
        request = composition.receiving_bay_preview_request(
            vars(bridge),scope[0],scope[1],selected_export_flags={"box_body":True},
        )
        bound = api.resolve_receiving_bound_bay_export_geometry(request,snapshot["receiving_layout"],
            set_index=scope[0],bay_index=scope[1])
        return snapshot,current,scope,bound

    snapshot,current,scope,bound = read_current()
    opened = api.open_selected_receiving_body_piece_marking_draft(
        snapshot,key,scope,bound_geometry=bound,current_workspace=current,
    )

    def commit_layout(expected,candidate,scope, *, box_body_structure,root_marking_store):
        # The shared Engine transaction assigns its structure and ledger
        # synchronously immediately after this validated layout port.
        # Keep both existing serialized source transports in sync.
        layout = adapter.commit_scoped_body_piece_layout(expected,candidate,scope)
        fields={"receiving_layout":layout,"box_body_structure":box_body_structure,
                api.ROOT_MARKING_STORE_KEY:root_marking_store}
        nested={**(app._phase6_input_snapshot.get("workspace") or {}),**fields}
        app._phase6_input_snapshot.update({**fields,"workspace":nested})

    def confirm(pending):
        if workspace.commit_selected_receiving_body_piece_marking(
            opened,pending,read_current=read_current,commit_layout=commit_layout,
        ):
            app._phase6_publish_live_state(force=True)
            refresh_groups = getattr(host,"_refresh_receiving_dxf_group_preview",None)
            if callable(refresh_groups):
                refresh_groups()
            refresh = getattr(app,"_phase6_refresh_corner_data_unfold_view",None)
            if callable(refresh) and getattr(app,"_phase6_3d_display_mode",None) == "corner_data":
                app.root.after_idle(refresh)

    return _present_physical_sheet_editor(
        host,key,f"{operator_part_label(key,snapshot=snapshot)} — {scope[2]} / {scope[3]}",
        opened.receipt.context,opened.saved_marks,opened.receipt,confirm,
    )


def _open_structural_sheet_marking_editor(host, key, payload, context, features):
    from ae_engine import manufacturing_api as api
    from phase6_part_navigation import operator_part_label

    app = host.fold_designer_app
    workspace = app.designer_workspace
    epoch = host.project_controller.project_load_epoch
    role_features = tuple(features)

    def read_current():
        _require_current_project(host, app, workspace, epoch)
        if key not in workspace.available_parts or tuple(workspace.features_for(key)) != role_features:
            raise ValueError("ROOT_MARKING_SELECTION_STALE")
        geometry = app._phase6_resolve_manufacturing_geometry()
        return current_workspace_marking_source(app), geometry

    opened, receipt = api.open_box_body_piece_marking_modal_source(*read_current(), key)

    def confirm(pending):
        holes = tuple(row for row in pending if not api.is_manual_mark(row))
        marks = tuple(row for row in pending if api.is_manual_mark(row))
        if holes != role_features:
            # The structural mark seal references actual stock, including its
            # holes. Do not partially apply a combined edit or silently drop ink.
            if marks or opened.saved_marks:
                raise ValueError("請先單獨完成板件開孔，再另行編輯打標。")
            current, geometry = read_current()
            fresh, _ = api.open_box_body_piece_marking_modal_source(current, geometry, key)
            if fresh != opened:
                raise ValueError("ROOT_MARKING_DRAFT_STALE")
            accepted = api.propose_operator_physical_sheet_hole_features(key, context, holes)
            workspace.stash_features(key, accepted)
            if workspace.active_part == key:
                app._load_part_holes(key)
            app.submit_update_intent("geometry", commit=True)
        elif workspace.commit_box_body_piece_marking(opened, marks, read_current=read_current):
            app._phase6_publish_live_state(force=True)
            refresh = getattr(app, "_phase6_refresh_corner_data_unfold_view", None)
            if callable(refresh) and getattr(app, "_phase6_3d_display_mode", None) == "corner_data":
                app.root.after_idle(refresh)

    return _present_physical_sheet_editor(
        host, key, operator_part_label(key, snapshot=payload), context,
        (*role_features, *opened.saved_marks), receipt, confirm,
    )



def _open_custom_saved_marking_editor(host, key, expected_owner, before_present):
    from ae_engine import manufacturing_api as api
    from phase6_part_navigation import operator_part_label
    app = host.fold_designer_app
    workspace = app.designer_workspace
    epoch = host.project_controller.project_load_epoch
    def read_current():
        _require_current_project(host, app, workspace, epoch)
        if key not in workspace.available_parts:
            raise ValueError("ROOT_MARKING_SELECTION_STALE")
        snapshot = current_workspace_marking_source(app, custom_part_key=key)
        if api.resolve_workspace_physical_root_owner(snapshot, key) != expected_owner:
            raise ValueError("ROOT_MARKING_OWNER_STALE")
        return snapshot, api.open_custom_placement_draft(snapshot, key, _workspace_marking_geometry(host, key))
    snapshot, opened = read_current()
    draft = api.open_workspace_owner_marking_draft(snapshot, opened)
    def confirm(pending):
        current, fresh = read_current()
        accepted = api.validate_physical_sheet_marking_draft(opened, pending)
        update = api.prepare_workspace_owner_marking_commit(current, draft, fresh, accepted)
        if workspace.commit_owner_marking_update(update, model=current["model"],
                read_current_receipt=lambda: read_current()[1],
                read_current_source=lambda: read_current()[0]):
            app._phase6_publish_live_state(force=True)
    before_present()
    return _present_physical_sheet_editor(host, key, operator_part_label(key, snapshot=snapshot),
                                          opened.context, draft.saved_marks, opened, confirm)


def _open_selected_c_divider_marking_editor(host, key, expected_owner):
    from ae_engine import manufacturing_api as api
    import fold_designer_bridge as bridge

    app = host.fold_designer_app
    workspace = app.designer_workspace
    epoch = host.project_controller.project_load_epoch

    def read_current():
        _require_current_project(host, app, workspace, epoch)
        snapshot = current_workspace_marking_source(app, host=host)
        selected = api.selected_receiving_c_marking_scope(
            snapshot, key, current_workspace=host.workspace_controller.workspace_snapshot(),
        )
        if selected is None or selected[2] != expected_owner:
            raise ValueError("中隔板的格位或來源已改變，請重新選取。")
        i, j, _ = selected
        request = bridge._phase6_composition(app).receiving_bay_preview_request(vars(bridge), i, j)
        bound = api.resolve_receiving_bound_bay_export_geometry(
            request, snapshot["receiving_layout"], set_index=i, bay_index=j,
        )
        return snapshot, bound

    snapshot, bound = read_current()
    receipt, draft = api.open_selected_receiving_c_marking_draft(
        snapshot, expected_owner, bound_geometry=bound,
    )

    def confirm(pending):
        if workspace.commit_saved_selected_c_divider_marking(
            expected_owner, draft, pending, read_current=read_current,
        ):
            app._phase6_publish_live_state(force=True)
            app.root.after_idle(lambda: app.submit_update_intent("display", commit=True))

    return _present_physical_sheet_editor(
        host, key, "目前格位的中隔板打標", receipt.context,
        draft.saved_marks, receipt, confirm,
        solid_marking_only=("circle" not in receipt.allowed_tools),
    )


def _open_saved_c_divider_marking_editor(host, key, *, before_present, expected_owner):
    from ae_engine import manufacturing_api as api
    return _open_saved_derived_marking_editor(
        host, key, before_present=before_present, expected_owner=expected_owner,
        resolve_owner=api.resolve_saved_c_marking_owner,
        commit_name="commit_saved_c_divider_marking",
    )


def open_saved_upper_panel_marking_editor(host, key, *, before_present, expected_owner):
    from ae_engine import manufacturing_api as api
    return _open_saved_derived_marking_editor(
        host, key, before_present=before_present, expected_owner=expected_owner,
        resolve_owner=api.resolve_saved_upper_panel_marking_owner,
        commit_name="commit_saved_upper_panel_marking",
        require_main_owner=api.require_current_saved_upper_panel_occupant,
    )


def _open_saved_derived_marking_editor(host, key, *, before_present, expected_owner,
                                      resolve_owner, commit_name, require_main_owner=None):
    from ae_engine import manufacturing_api as api
    from phase6_part_navigation import operator_part_label

    app = host.fold_designer_app
    workspace = app.designer_workspace
    epoch = host.project_controller.project_load_epoch

    def read_current():
        _require_current_project(host, app, workspace, epoch)
        if key not in workspace.available_parts:
            raise ValueError("ROOT_MARKING_SELECTION_STALE")
        geometry = app._phase6_resolve_manufacturing_geometry()
        snapshot = current_workspace_marking_source(app, host=host)
        if resolve_owner(snapshot, key) != expected_owner:
            raise ValueError("ROOT_MARKING_OWNER_STALE")
        if require_main_owner:
            require_main_owner(
                snapshot, host.workspace_controller.workspace_snapshot(), expected_owner=expected_owner,
            )
        return snapshot, api.open_selected_ordinary_marking_modal_source(snapshot, geometry, key)

    snapshot, receipt = read_current()
    draft = api.open_workspace_owner_marking_draft(snapshot, receipt)

    def confirm(pending):
        current, fresh = read_current()
        accepted = api.validate_physical_sheet_marking_draft(receipt, pending)
        update = api.prepare_workspace_owner_marking_commit(current, draft, fresh, accepted)
        if getattr(workspace, commit_name)(update, read_current=read_current):
            app._phase6_publish_live_state(force=True)
            from fold_designer_bridge import _phase6_refresh_corner_data_unfold_view

            def refresh_visible_part():
                mode = getattr(app, "_phase6_3d_display_mode", None)
                if api.is_upper_side_frame_marking_key(key) and mode in {"single", "assembly"}:
                    app.submit_update_intent("display", commit=True)
                else:
                    _phase6_refresh_corner_data_unfold_view(app)

            app.root.after_idle(refresh_visible_part)

    before_present()
    return _present_physical_sheet_editor(
        host, key, operator_part_label(key, snapshot=snapshot), receipt.context,
        draft.saved_marks, receipt, confirm,
    )


def _open_selected_side_frame_marking_editor(host, key, expected_owner):
    from ae_engine import manufacturing_api as api
    app = host.fold_designer_app
    workspace = app.designer_workspace
    epoch = host.project_controller.project_load_epoch

    def read_current():
        _require_current_project(host, app, workspace, epoch)
        snapshot = current_workspace_marking_source(app, host=host)
        api.require_current_selected_side_frame_marking_owner(
            snapshot, host.workspace_controller.workspace_snapshot(), expected_owner,
            require_selected=True,
        )
        receipt, _draft = api.open_selected_side_frame_marking_draft(
            snapshot, expected_owner,
        )
        return snapshot, receipt

    snapshot, receipt = read_current()
    receipt, draft = api.open_selected_side_frame_marking_draft(
        snapshot, expected_owner,
    )

    def confirm(pending):
        current, fresh = read_current()
        accepted = api.validate_physical_sheet_marking_draft(receipt, pending)
        update = api.prepare_selected_side_frame_marking_commit(
            current, draft, fresh, accepted, expected_owner,
        )
        if workspace.commit_saved_selected_side_frame_marking(
            update, read_current=read_current, expected_owner=expected_owner,
        ):
            app._phase6_publish_live_state(force=True)
            mode = getattr(app, '_phase6_3d_display_mode', None)
            if mode in {'single', 'assembly'}:
                app.root.after_idle(lambda: app.submit_update_intent('display', commit=True))

    return _present_physical_sheet_editor(
        host, key,
        f'上層內門{api.upper_side_frame_marking_side_label(key)}側框 — {expected_owner.set_id} / {expected_owner.bay_id}',
        receipt.context, draft.saved_marks, receipt, confirm,
        solid_marking_only=('circle' not in receipt.allowed_tools),
    )


def _workspace_marking_geometry(host, key, *, features=None):
    """Read the selected stock through the normal manufacturing source.

    EndCap stock may be replayed by the verified assembly resolver even when
    the single-part payload carries no committed relief polygons. Read the
    same request/result as normal output, including prospective hole edits.
    Do not publish or mutate the workspace while obtaining this receipt.
    """
    from ae_engine import manufacturing_api as api
    from phase6_manufacturing_adapter import (
        SelectedEndcapMarkingSceneSource, build_manufacturing_request,
        build_scene_payload_for_app, operator_finished_dimensions_for_app,
    )

    app = host.fold_designer_app

    def scene(part):
        payload = build_scene_payload_for_app(app, part)
        if part == key and features is not None:
            payload["features"] = features
        return payload

    if api.plan_operator_manufacturing_part_source(key).needs_committed_relief:
        request = build_manufacturing_request(
            app, scene_payload_builder=SelectedEndcapMarkingSceneSource(key, scene),
            render_data_provider=app._scene_query_callback,
            part_spec_provider=app._part_spec_query_callback,
            finished_dimensions_provider=lambda part=None: operator_finished_dimensions_for_app(app, part),
        )
        return api.resolve_manufacturing_request(request).geometry
    render = host._query_fold_designer_render_data(key, scene(key))
    return api.selected_normal_marking_inventory(key, render)


def _workspace_marking_edit_context(host, key, context):
    from ae_engine import manufacturing_api as api

    if not api.plan_operator_manufacturing_part_source(key).needs_committed_relief:
        return context
    return api.resolve_selected_physical_sheet_editor_context(
        _workspace_marking_geometry(host, key, features=()), key,
    )


def _open_owner_bound_workspace_marking_editor(host, key, *, editing_context, role_features):
    from ae_engine import manufacturing_api as api
    from phase6_part_navigation import operator_part_label

    app = host.fold_designer_app
    workspace = app.designer_workspace
    project_epoch = host.project_controller.project_load_epoch

    unset = object()

    def selected_snapshot(expected_owner):
        _require_current_project(host, app, workspace, project_epoch)
        if key not in workspace.available_parts:
            raise ValueError("ROOT_MARKING_SELECTION_STALE")
        snapshot = current_workspace_marking_source(app)
        if not snapshot:
            raise ValueError("ROOT_MARKING_PROJECT_SOURCE_REQUIRED")
        if (expected_owner is not unset
                and api.resolve_workspace_physical_root_owner(snapshot, key) != expected_owner):
            raise ValueError("ROOT_MARKING_OWNER_STALE")
        return snapshot

    def read_current(expected_owner=unset, next_holes=None):
        selected_snapshot(expected_owner)
        geometry = _workspace_marking_geometry(host, key, features=next_holes)
        snapshot = selected_snapshot(expected_owner)
        if next_holes is not None:
            snapshot["part_features"] = {**snapshot.get("part_features", {}), key: next_holes}
        return snapshot, api.open_selected_ordinary_marking_modal_source(snapshot, geometry, key)

    snapshot, opened = read_current()
    editing_context = _workspace_marking_edit_context(host, key, editing_context)
    draft = (api.open_workspace_owner_marking_draft(snapshot, opened)
             if opened.owner_id is not None else None)
    role_features = tuple(role_features)
    modal = (api.open_physical_sheet_marking(key, context=editing_context, features=role_features)
             if opened.output_capability == "existing_normal" else opened)

    def confirm(pending):
        def guarded_source(next_holes=None):
            state = read_current(opened.owner_id, next_holes)
            if tuple(workspace.features_for(key)) != role_features:
                raise ValueError("ROOT_MARKING_ROLE_FEATURES_STALE")
            return state

        current_snapshot, fresh = guarded_source()
        accepted = api.validate_physical_sheet_marking_draft(modal, pending)
        pending_holes = tuple(row for row in accepted if not api.is_manual_mark(row))
        pending = tuple(row for row in accepted if api.is_manual_mark(row))
        holes_changed = pending_holes != role_features
        if holes_changed and not pending and (draft is None or not draft.saved_marks):
            workspace.stash_features(key, pending_holes)
            if workspace.active_part == key:
                app._load_part_holes(key)
            app.submit_update_intent("geometry", commit=True)
            return
        prospective = guarded_source(pending_holes)[1] if holes_changed else None
        if draft is None:
            proposal = api.prepare_workspace_initial_owner_marking_commit(
                current_snapshot, opened, fresh, pending, proposed_receipt=prospective,
            )
        else:
            proposal = api.prepare_workspace_owner_marking_commit(
                current_snapshot, draft, fresh, pending, proposed_receipt=prospective,
            )
        if proposal is not None:
            workspace.commit_owner_marking_update(
                proposal, model=current_snapshot["model"],
                read_current_receipt=lambda: guarded_source()[1],
                read_proposed_receipt=(lambda: guarded_source(pending_holes)[1]) if holes_changed else None,
                pending_role_features=pending_holes if holes_changed else None,
            )
            if holes_changed:
                if workspace.active_part == key:
                    app._load_part_holes(key)
                app.submit_update_intent("geometry", commit=True)
            app._phase6_publish_live_state(force=True)
            if getattr(app, "_phase6_3d_display_mode", None) in {"corner_data", "single", "assembly"}:
                # Presentation errors cannot turn a successful committed edit
                # into a failed Confirm. Read current view after the modal exits.
                def refresh_visible_part():
                    mode = app._phase6_3d_display_mode
                    if mode == "corner_data":
                        refresh = getattr(app, "_phase6_refresh_corner_data_unfold_view", None)
                        if callable(refresh):
                            refresh()
                    elif mode in {"single", "assembly"}:
                        app.submit_update_intent("display", commit=True)

                app.root.after_idle(refresh_visible_part)

    saved_marks = draft.saved_marks if draft is not None else ()
    return _present_physical_sheet_editor(
        host, key, operator_part_label(key, snapshot=snapshot), editing_context,
        (*role_features, *saved_marks), modal, confirm,
        solid_marking_only=("circle" not in modal.allowed_tools),
    )


def _offer_legacy_quantity_marking_transfer(host, key):
    from tkinter import messagebox
    from ae_engine import manufacturing_api as api

    app = host.fold_designer_app
    workspace = app.designer_workspace
    epoch = host.project_controller.project_load_epoch

    def read():
        _require_current_project(host, app, workspace, epoch)
        return current_workspace_marking_source(app), _workspace_marking_geometry(host, key)

    snapshot, geometry = read()
    opened = api.open_unassigned_quantity_marking_transfer(snapshot, geometry, key)
    if opened is None:
        return False
    target = opened[0].owner.version_id
    # Ask before moving the saved record; opening the editor alone is not consent.
    if not messagebox.askyesno(
        "舊打標版本歸屬",
        f"這塊板的舊打標未指定版本。只移到目前選取的版本 {target}？",
        parent=app.root,
    ):
        return False
    snapshot, geometry = read()
    workspace.commit_transferred_quantity_marking(snapshot, geometry, key, opened, version_id=target)
    app._phase6_publish_live_state(force=True)
    return True


def _open_version_bound_workspace_marking_editor(host, key, editing_context, role_features):
    from ae_engine import manufacturing_api as api
    from phase6_part_navigation import operator_part_label
    from phase6_manufacturing_adapter import build_scene_payload_for_app

    app = host.fold_designer_app
    workspace = app.designer_workspace
    project_epoch = host.project_controller.project_load_epoch
    role_features = tuple(role_features)

    def read_current():
        _require_current_project(host, app, workspace, project_epoch)
        if tuple(workspace.features_for(key)) != role_features:
            raise ValueError("ROOT_MARKING_ROLE_FEATURES_STALE")
        return current_workspace_marking_source(app), _workspace_marking_geometry(host, key)

    snapshot, geometry = read_current()
    opened = api.open_quantity_physical_marking(snapshot, geometry, key)
    editing_context = _workspace_marking_edit_context(host, key, editing_context)
    saved = () if opened.saved_record is None else opened.saved_record["features"]

    def confirm(pending):
        state, live_geometry = read_current()
        holes = tuple(feature for feature in pending if not api.is_manual_mark(feature))
        pending_marks = tuple(feature for feature in pending if api.is_manual_mark(feature))
        if holes != role_features:
            if opened.owner.root_owner_id is not None and key in {"door", "base_plate"}:
                from phase6_manufacturing_adapter import build_manufacturing_request, operator_finished_dimensions_for_app
                from phase6_manufacturing_service import resolve

                def build_batch(source):
                    def scene(part):
                        values = build_scene_payload_for_app(app, part)
                        if part == key:
                            values["features"] = source["part_features"].get(key, ())
                        return values

                    request = build_manufacturing_request(
                        app, scene_payload_builder=scene, render_data_provider=app._scene_query_callback,
                        part_spec_provider=app._part_spec_query_callback,
                        finished_dimensions_provider=lambda part=None: operator_finished_dimensions_for_app(app, part),
                    )
                    return api.resolve_operator_quantity_manufacturing_batch(request, source, resolve_request=resolve)

                workspace.commit_quantity_marking_and_common_holes(
                    state, opened, editing_context, holes, pending_marks,
                    build_batch=build_batch, read_current=lambda: read_current()[0],
                )
            else:
                if pending_marks:
                    raise ValueError("OWNER_MARKING_QUANTITY_EDIT_HOLES_SEPARATELY")
                accepted = api.validate_unmarked_quantity_sheet_hole_edit(state, live_geometry, opened, editing_context, holes)
                workspace.stash_features(key, accepted)
            if workspace.active_part == key:
                app._load_part_holes(key)
            app.submit_update_intent("geometry", commit=True)
            return
        if workspace.commit_quantity_owner_marking(
            state, opened, pending_marks, version_id=opened.owner.version_id, geometry=live_geometry,
        ):
            app._phase6_publish_live_state(force=True)

    return _present_physical_sheet_editor(
        host, key, operator_part_label(key, snapshot=snapshot), editing_context,
        (*role_features, *saved), opened.stock, confirm,
        solid_marking_only=("circle" not in opened.stock.allowed_tools),
    )


def _present_physical_sheet_editor(
    host, key, title, context, features, draft, confirm, *, sync_callback=None, on_close=None,
    solid_marking_only=False, open_marking_editor=None,
):
    editor_features = list(features)

    def sync_editor_features(pending=None):
        # The legacy no-argument callback reads the same detached list that
        # the editor received, never the older committed workspace features.
        return sync_callback(editor_features if pending is None else pending)

    return host._open_unified_hole_editor(
        key, title, context.feature_surface, context.width, context.height,
        reference_guide=context.reference_guide, feature_list_override=editor_features,
        on_confirm_features=confirm, on_close=on_close,
        sync_callback=sync_editor_features if sync_callback is not None else None,
        baseline_scene=context.render_data.scene, manual_marking_draft=draft,
        defer_workspace_sync=True, skip_cancel_sync=True,
        **({"solid_marking_only": True} if solid_marking_only else {}),
        **({"open_marking_editor": open_marking_editor} if open_marking_editor is not None else {}),
    ) or getattr(host, "last_unified_hole_editor", None)


def _require_current_project(host, app, workspace, project_epoch):
    if (host.fold_designer_app is not app or app.designer_workspace is not workspace
            or host.project_controller.project_load_epoch != project_epoch):
        raise ValueError("PHYSICAL_MARK_PROJECT_SESSION_STALE")


def open_scoped_receiving_base_plate_editor(
    host, set_index, bay_index, *, expected_owner=None, on_close=None,
):
    """Explicit scoped port; never falls back to the workspace's role-only board."""
    from ae_engine import manufacturing_api as api

    app = host.fold_designer_app
    workspace = app.designer_workspace
    project_epoch = host.project_controller.project_load_epoch

    def read_current(owner_witness):
        snapshot = app._phase6_input_snapshot
        draft = api.open_physical_sheet_marking(
            "base_plate", snapshot=snapshot, selection=(set_index, bay_index),
            expected_owner=owner_witness,
        )
        return snapshot, draft

    _, opened = read_current(expected_owner)
    context = opened.context

    def confirm(pending):
        _require_current_project(host, app, workspace, project_epoch)
        snapshot, fresh = read_current(opened.owner_id)
        result = api.commit_physical_sheet_marking(fresh, opened, pending)
        snapshot[api.SCOPED_BASE_PLATE_MARKS] = result.scoped_store
        workspace.mark_dirty()

    return _present_physical_sheet_editor(
        host, "base_plate", f"底板打標 Set{set_index + 1}/Bay{bay_index + 1}",
        context, opened.saved_marks, opened, confirm, on_close=on_close,
    )
