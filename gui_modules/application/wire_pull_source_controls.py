"""Wire-pull source inputs mounted in the existing Primary global settings.

Only operator input and view selection live here. The Primary controller owns
committed state; the common resolver owns material, faces, joints and mesh.
"""
from copy import deepcopy
from dataclasses import replace
import tkinter as tk
from tkinter import ttk

from ae_engine import manufacturing_api as api
from ae_engine.manufacturing_contracts import ManufacturingResolveRequest


_REAR_FACE = ('box_body', 'rear')
_FACE_LABELS = {
    ('lid', 'outer'): '前面（lid/outer）',
    _REAR_FACE: '後面（box_body/rear）',
}


class WirePullSourceControls:
    def __init__(self, host):
        self.host = host
        self.designer = designer = host.fold_designer_app
        self.controller = host.project_controller
        self.frame = ttk.Frame(designer.left_global_controls)
        self.frame.grid(row=2, column=0, columnspan=5, sticky='ew')
        self.fields = {name: designer.left_global_vars[key] for name, key in
                       zip(('width', 'height', 'depth', 'thickness'), ('w', 'h', 'd', 't'))}
        self._parked_dimensions = tuple(var.get() for var in self.fields.values())
        # Reuse the ordinary W/H/D/T entries. The legacy settings callback is
        # already gated by the source-result mode, not a second geometry owner.
        for cell in designer.left_global_cells.values():
            for widget in cell.winfo_children():
                if isinstance(widget, ttk.Entry):
                    widget.state(('!disabled',))
        self.rear_opening_enabled = tk.BooleanVar(self.frame)
        self.rear_face_bounds = tk.StringVar(self.frame)
        self.status = tk.StringVar(self.frame)
        self.rear_opening_fields = {}
        rear = ttk.Frame(self.frame)
        rear.pack(fill='x')
        self.rear_button = ttk.Checkbutton(rear, text='後側開口', variable=self.rear_opening_enabled)
        self.rear_button.pack(side='left')
        for key, label in zip(('left', 'bottom', 'right', 'top'), ('U左','V下','U右','V上')):
            ttk.Label(rear, text=label).pack(side='left')
            var = self.rear_opening_fields[key] = tk.StringVar(self.frame)
            ttk.Entry(rear, textvariable=var, width=6).pack(side='left')
        ttk.Label(self.frame, textvariable=self.rear_face_bounds).pack(anchor='w')
        bar = ttk.Frame(self.frame)
        bar.pack(fill='x')
        self.preview_button = ttk.Button(bar, text='預覽開口／尺寸', command=self.preview)
        self.confirm_button = ttk.Button(bar, text='確認', command=self.confirm)
        self.cancel_button = ttk.Button(bar, text='取消', command=self.cancel)
        self.manual_holes_button = ttk.Button(bar, text='編輯所選板件人工孔', command=self.open_manual_holes)
        for button in (self.preview_button, self.confirm_button, self.cancel_button,
                       self.manual_holes_button):
            button.pack(side='left')
        fixed_groups = ttk.LabelFrame(
            self.frame, text='固定成對孔組（多選；箱身與外蓋同步）', padding=(4, 3),
        )
        fixed_groups.pack(fill='x', pady=(4, 0))
        self.fixed_group_list = tk.Listbox(
            fixed_groups, height=4, width=46, selectmode=tk.EXTENDED,
            exportselection=False,
        )
        self.fixed_group_list.pack(side='left', fill='both', expand=True)
        fixed_group_actions = ttk.Frame(fixed_groups)
        fixed_group_actions.pack(side='left', fill='y', padx=(4, 0))
        self.remove_fixed_groups_button = ttk.Button(
            fixed_group_actions, text='批次刪除', command=self.remove_fixed_groups,
        )
        self.remove_fixed_groups_button.pack(fill='x', pady=(0, 2))
        self.restore_fixed_groups_button = ttk.Button(
            fixed_group_actions, text='復原所選', command=self.restore_fixed_groups,
        )
        self.restore_fixed_groups_button.pack(fill='x')
        self._fixed_group_rows = ()
        ttk.Label(self.frame, textvariable=self.status, wraplength=480).pack(anchor='w')
        selection = ttk.Frame(self.frame)
        selection.pack(fill='x')
        ttk.Label(selection, text='3D 實體面').pack(side='left')
        self._mesh_face_selector = ttk.Combobox(selection, state='readonly', width=18)
        self._mesh_face_selector.configure(values=('未選取',))
        self._mesh_face_selector.current(0)
        self._mesh_face_selector.pack(side='left')
        self._mesh_face_selector.bind('<<ComboboxSelected>>', self._from_list)
        self._mesh_confirm_face_button = ttk.Button(selection, text='確認選取', command=self._confirm_face)
        self._mesh_cancel_face_button = ttk.Button(selection, text='取消選取', command=self._cancel_face)
        self._mesh_confirm_face_button.pack(side='left')
        self._mesh_cancel_face_button.pack(side='left')
        self._mesh_selected_face = self._confirmed_face = None
        self._geometry = None
        self._identities = ()
        self._artist_colors = {}
        self._press = None
        self._loading = False
        self._preview = None
        self._dirty = False
        self._draft_removed = ()
        self._source_snapshot = None
        self._source_epoch = None
        canvas = self.axis.figure.canvas
        self._connections = [canvas.mpl_connect('button_press_event', self._on_press),
                             canvas.mpl_connect('button_release_event', self._on_release)]
        self._traces = [(var, var.trace_add('write', self._changed)) for var in
                        (*self.fields.values(), self.rear_opening_enabled, *self.rear_opening_fields.values())]

    @property
    def axis(self):
        return self.designer.final_scene_view.renderer.ax3d

    def close(self):
        self._select(None)
        for var, trace in self._traces:
            var.trace_remove('write', trace)
        for cid in self._connections:
            self.axis.figure.canvas.mpl_disconnect(cid)
        for var, value in zip(self.fields.values(), self._parked_dimensions):
            var.set(value)
        self.frame.destroy()

    def _changed(self, *_):
        if self._loading:
            return
        self._dirty = True
        had_preview = self._preview is not None
        self._preview = None
        if had_preview:
            # Do not leave a stale preview on screen after input changes.
            self._display(self._committed_proposal, self._committed_result)
        self._confirmed_face = None
        self._select(None)
        self.status.set('設定已變更，請重新預覽／確認。')

    def _show_bounds(self, spec):
        try:
            rear = next(face for face in api.resolve_standard_cabinet_topology(spec).part('box_body').mounting_faces
                        if face.face_id == 'rear')
            left, bottom, right, top = rear.flat_bounds
            self.rear_face_bounds.set('Engine rear 範圍：U %.3f…%.3f；V %.3f…%.3f' %
                                      (left, right, bottom, top))
        except (ValueError, TypeError, StopIteration):
            self.rear_face_bounds.set('尺寸有效後顯示 Engine 後側面範圍')

    def restore(self, snapshot):
        self.proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
        self._source_snapshot = deepcopy(snapshot)
        self._source_epoch = self.controller.project_load_epoch
        self._draft_removed = tuple(self.proposal.removed)
        self._committed_proposal = self.proposal
        self._committed_result = self.designer._phase6_committed_source_result
        self._loading = True
        try:
            for name, var in self.fields.items():
                var.set(str(float(getattr(self.proposal.spec, name))))
            bounds = api.wire_pull_rear_opening_bounds(self.proposal)
            self.rear_opening_enabled.set(bounds is not None)
            for var, value in zip(self.rear_opening_fields.values(), bounds or ('',)*4):
                var.set(str(value))
        finally:
            self._loading = False
        self._show_bounds(self.proposal.spec)
        self._preview = None
        self._dirty = False
        self._mesh_selected_face = self._confirmed_face = _REAR_FACE if bounds is not None else None
        self._select(self._mesh_selected_face)
        self._refresh_fixed_group_list(self.proposal)
        self.status.set('已還原確認的專案來源。')

    def _require_current_source(self):
        snapshot = self.controller.committed_snapshot()
        if (self._source_snapshot is None
                or self._source_epoch != self.controller.project_load_epoch
                or snapshot != self._source_snapshot
                or getattr(self.designer, '_phase6_input_snapshot', None) != self._source_snapshot
                or self.host.fold_designer_app is not self.designer
                or getattr(self.designer, '_wire_pull_source_controls', None) is not self):
            raise ValueError('WIRE_PULL_FIXED_GROUP_SOURCE_STALE')

    def _refresh_fixed_group_list(self, proposal):
        active = tuple(dict.fromkeys(
            member.group_id for member in proposal.members if member.kind == 'fixed'
        ))
        added = tuple(addition.group_id for addition in proposal.additions
                      if addition.kind == 'fixed')
        removed = tuple(group for group in proposal.removed
                        if group.startswith('fixed:') or group in added)
        groups = tuple(dict.fromkeys((*active, *added, *removed)))
        removed_set = set(proposal.removed)
        self._fixed_group_rows = tuple((group, 'removed' if group in removed_set else 'active')
                                       for group in groups)
        self.fixed_group_list.delete(0, 'end')
        for group, state in self._fixed_group_rows:
            label = '已移除' if state == 'removed' else '現存'
            self.fixed_group_list.insert('end', f'{label}  {group}')

    def _selected_fixed_group_rows(self):
        return tuple(self._fixed_group_rows[index]
                     for index in self.fixed_group_list.curselection())

    def _stage_fixed_group_removals(self, removed):
        self._require_current_source()
        previous = self._draft_removed
        self._draft_removed = tuple(removed)
        try:
            candidate = self._candidate()
        except (ValueError, TypeError, OverflowError) as exc:
            self._draft_removed = previous
            self.status.set(str(exc))
            return False
        self._preview = candidate
        self._dirty = True
        self._display(candidate[0], candidate[2])
        self._refresh_fixed_group_list(candidate[0])
        self.status.set('Engine 預覽；固定孔組批次變更尚未確認。')
        return True

    def remove_fixed_groups(self):
        try:
            self._require_current_source()
        except ValueError as exc:
            self.status.set(str(exc))
            return False
        selected = self._selected_fixed_group_rows()
        if not selected:
            self.status.set('WIRE_PULL_FIXED_GROUP_SELECTION_REQUIRED')
            return False
        if len(selected) < 2:
            self.status.set('WIRE_PULL_FIXED_GROUP_BATCH_REQUIRED')
            return False
        if any(state != 'active' for _, state in selected):
            self.status.set('WIRE_PULL_FIXED_GROUP_STATE_CHANGED')
            return False
        return self._stage_fixed_group_removals(
            (*self._draft_removed, *(group for group, _ in selected)),
        )

    def restore_fixed_groups(self):
        try:
            self._require_current_source()
        except ValueError as exc:
            self.status.set(str(exc))
            return False
        selected = self._selected_fixed_group_rows()
        if not selected:
            self.status.set('WIRE_PULL_FIXED_GROUP_SELECTION_REQUIRED')
            return False
        if len(selected) < 2:
            self.status.set('WIRE_PULL_FIXED_GROUP_BATCH_REQUIRED')
            return False
        if any(state != 'removed' for _, state in selected):
            self.status.set('WIRE_PULL_FIXED_GROUP_STATE_CHANGED')
            return False
        restored = {group for group, _ in selected}
        return self._stage_fixed_group_removals(
            tuple(group for group in self._draft_removed if group not in restored),
        )

    def _candidate(self):
        self._require_current_source()
        base, _ = api.restore_wire_pull_project_snapshot(self.controller.committed_snapshot())
        spec = replace(base.spec, **{name: float(var.get()) for name, var in self.fields.items()})
        self._show_bounds(spec)
        bounds = None
        if self.rear_opening_enabled.get():
            values = tuple(var.get().strip() for var in self.rear_opening_fields.values())
            if not all(values):
                raise ValueError('WIRE_PULL_REAR_OPENING_BOUNDS_REQUIRED')
            bounds = tuple(float(value) for value in values)
        proposal = api.propose_wire_pull_holes_with_rear_opening(
            spec, base.options, flat_bounds=bounds,
            **{key: getattr(base, key) for key in ('manual', 'overrides', 'additions', 'sizes')},
            removed=self._draft_removed,
        )
        if proposal.conflicts:
            raise ValueError('WIRE_PULL_HOLE_CONFLICT: ' + '; '.join(proposal.conflicts))
        snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
        result = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=snapshot))
        return proposal, snapshot, result

    def _display(self, proposal, result, *, confirmed=False):
        import fold_designer_bridge as bridge
        self.proposal = proposal
        spec = proposal.spec
        self.designer._phase6_committed_source_result = result
        self.designer._phase6_committed_source_dimensions = (spec.width, spec.height, spec.depth, spec.thickness)
        selected = _REAR_FACE if api.wire_pull_rear_opening_bounds(proposal) is not None else None
        self._mesh_selected_face = selected
        self._confirmed_face = selected if confirmed else None
        self._select(selected)
        bridge._phase6_show_assembly(self.designer)

    def preview(self):
        try:
            candidate = self._candidate()
            self._preview = candidate
            self._display(candidate[0], candidate[2])
            self._refresh_fixed_group_list(candidate[0])
            self.status.set('Engine 預覽；未確認，不寫入專案。')
            return True
        except (ValueError, TypeError, OverflowError) as exc:
            self._preview = None
            self.status.set(str(exc))
            return False

    def confirm(self):
        if not self.preview():
            return False
        proposal, snapshot, result = self._preview
        self.controller.confirm_designer(snapshot)
        self._source_snapshot = deepcopy(snapshot)
        self._source_epoch = self.controller.project_load_epoch
        self._draft_removed = tuple(proposal.removed)
        self.designer._phase6_input_snapshot.clear()
        self.designer._phase6_input_snapshot.update(deepcopy(snapshot))
        self._committed_proposal, self._committed_result = proposal, result
        self._preview = None
        self._dirty = False
        self._confirmed_face = self._mesh_selected_face
        self.status.set('已確認設定。')
        return True

    def open_manual_holes(self):
        """Open the ordinary detached editor on the current navigator selection."""
        from gui_modules.application.physical_part_hole_editor import _present_physical_sheet_editor
        from phase6_part_navigation import operator_part_label

        workspace = self.designer.designer_workspace
        key = workspace.active_part
        epoch = self.controller.project_load_epoch

        def require_current():
            if (self.host.fold_designer_app is not self.designer
                    or getattr(self.designer, "_wire_pull_source_controls", None) is not self
                    or self.designer.designer_workspace is not workspace
                    or self.controller.project_load_epoch != epoch
                    or workspace.active_part != key or self._dirty or self._preview is not None):
                raise ValueError("WIRE_PULL_MANUAL_HOLE_EDITOR_SOURCE_CHANGED")

        try:
            require_current()
            opened = api.open_wire_pull_manual_hole_editor(self.controller.committed_snapshot(), key)
        except (TypeError, ValueError) as exc:
            self.status.set(str(exc))
            return None

        def confirm(pending):
            require_current()
            snapshot = api.apply_wire_pull_manual_hole_editor(
                self.controller.committed_snapshot(), key, opened, pending,
            )
            result = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=snapshot))
            self.controller.confirm_designer(snapshot)
            self._source_snapshot = deepcopy(snapshot)
            self._source_epoch = self.controller.project_load_epoch
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(snapshot))
            proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
            self._draft_removed = tuple(proposal.removed)
            self._committed_proposal, self._committed_result = proposal, result
            self._display(proposal, result, confirmed=True)
            self._refresh_fixed_group_list(proposal)
            self.status.set('已確認人工孔。')

        return _present_physical_sheet_editor(
            self.host, key, f'{operator_part_label(key)}人工孔',
            opened.context, opened.holes, None, confirm,
        )

    def cancel(self):
        snapshot = self.controller.committed_snapshot()
        result = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=snapshot))
        self.designer._phase6_committed_source_result = result
        self.restore(snapshot)
        self._display(self.proposal, result, confirmed=True)

    def sync_selection(self):
        result = self.designer._phase6_committed_source_result
        geometry = getattr(result, 'geometry', None)
        self._geometry = geometry
        self._identities = api.wire_pull_selectable_face_ids(geometry) if geometry is not None else ()
        labels = tuple(_FACE_LABELS[identity] for identity in self._identities
                       if identity in _FACE_LABELS)
        self._mesh_face_selector.configure(values=('未選取', *labels))
        if self._mesh_selected_face not in self._identities:
            self._mesh_selected_face = None
        if self._confirmed_face not in self._identities:
            self._confirmed_face = None
        self._select(self._mesh_selected_face)

    def _select(self, value, *, activate_rear=False):
        if value is not None and value not in self._identities:
            return
        if activate_rear and value == _REAR_FACE and not self.rear_opening_enabled.get():
            # A physical rear selection enters the existing opening transaction;
            # its bounds and all manufacturing validation still come from the
            # operator inputs and the existing public Engine proposal API.
            self.rear_opening_enabled.set(True)
        self._mesh_selected_face = value
        current = 0 if value is None else self._identities.index(value) + 1
        if self._mesh_face_selector['values']:
            self._mesh_face_selector.current(current)
        selected_part = value[0] if value is not None else None
        artists = {
            artist: key for artist, key in self.designer.final_scene_view._hole_pick_artists
            if key in {'lid', 'box_body'}
        }
        self._artist_colors = {
            artist: self._artist_colors.get(artist, artist.get_facecolor()[0].copy())
            for artist in artists
        }
        for artist, key in artists.items():
            artist.set_facecolor('#e8ad42' if key == selected_part else self._artist_colors[artist])
        self.axis.figure.canvas.draw_idle()

    def _from_list(self, _event):
        index = self._mesh_face_selector.current()
        value = self._identities[index - 1] if 0 < index <= len(self._identities) else None
        self._select(value, activate_rear=True)

    def _confirm_face(self):
        self._confirmed_face = self._mesh_selected_face

    def _cancel_face(self):
        self._select(self._confirmed_face)

    def _on_press(self, event):
        self._press = ((event.x, event.y) if event.inaxes is self.axis and event.button == 1 else None)

    def _on_release(self, event):
        start, self._press = self._press, None
        if (start is None or event.inaxes is not self.axis or event.button != 1
                or abs(event.x-start[0]) > 4 or abs(event.y-start[1]) > 4):
            return
        from mpl_toolkits.mplot3d import proj3d
        import numpy as np

        projected_x, projected_y = self.axis.transData.inverted().transform((event.x, event.y))
        inverse_projection = np.linalg.inv(self.axis.get_proj())
        clip_near = tuple(float(np.asarray(value).reshape(-1)[0]) for value in
                          proj3d.inv_transform(projected_x, projected_y, -1.0, inverse_projection))
        clip_far = tuple(float(np.asarray(value).reshape(-1)[0]) for value in
                         proj3d.inv_transform(projected_x, projected_y, 1.0, inverse_projection))
        direction = tuple(start - end for start, end in zip(clip_near, clip_far))
        geometry = self._geometry
        try:
            identity = api.pick_wire_pull_selectable_face(geometry, clip_far, direction)
        except (TypeError, ValueError):
            identity = None
        self._select(identity, activate_rear=True)
        if identity == _REAR_FACE:
            self.status.set('已選取箱身後面；輸入開口 U/V 範圍後可預覽。')
