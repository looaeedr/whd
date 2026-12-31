"""Main-workspace controls for explicit Engine-owned left split openings.

The widget accepts only operator-entered stable IDs and UV rectangles. The
Engine validates and persists the source; this module only displays the
Engine's existing flat scene and forwards transactions through the shared
Project Controller.
"""
from copy import deepcopy
import tkinter as tk
from tkinter import ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.patches import Circle, Polygon, Rectangle

from ae_engine import manufacturing_api as api
from gui_modules.application.wire_pull_operator_copy import split_opening_error_text


_LEFT_FACE = ("box_body", "left")
_FIELDS = ("u0", "v0", "u1", "v1")


class WirePullSplitControls:
    """A small editor and same-source 2D view inside Primary's existing panel."""

    def __init__(self, host, source_controls):
        self.host = host
        self.designer = host.fold_designer_app
        self.controller = host.project_controller
        self.source_controls = source_controls
        self.frame = ttk.LabelFrame(
            source_controls.frame,
            text="同一左側面分割開口（切割輪廓，僅供檢查）",
            padding=(4, 3),
        )
        self.frame.pack(fill="x", expand=False, pady=(5, 0))
        ttk.Label(
            self.frame,
            text="只輸入開口識別碼與板面 U/V 邊界；留白不補尺寸，也不新增固定條。",
            wraplength=490,
        ).grid(row=0, column=0, columnspan=6, sticky="w")
        self.rows = []
        ttk.Label(self.frame, text="開口識別碼").grid(row=1, column=0, sticky="w")
        for column, title in enumerate(("U 起", "V 起", "U 止", "V 止"), 1):
            ttk.Label(self.frame, text=title).grid(row=1, column=column, sticky="w")
        for index in range(2):
            variables = {key: tk.StringVar(self.frame) for key in ("id", *_FIELDS)}
            ttk.Entry(self.frame, textvariable=variables["id"], width=16).grid(
                row=2 + index, column=0, sticky="ew", padx=(0, 2), pady=1,
            )
            for column, key in enumerate(_FIELDS, 1):
                ttk.Entry(self.frame, textvariable=variables[key], width=9).grid(
                    row=2 + index, column=column, sticky="ew", padx=1, pady=1,
                )
            self.rows.append(variables)

        actions = ttk.Frame(self.frame)
        actions.grid(row=4, column=0, columnspan=6, sticky="ew", pady=(2, 1))
        self.preview_button = ttk.Button(actions, text="預覽", command=self.preview)
        self.confirm_button = ttk.Button(actions, text="確認", command=self.confirm)
        self.cancel_button = ttk.Button(actions, text="取消預覽", command=self.cancel)
        self.remove_button = ttk.Button(actions, text="預覽撤除所選開口", command=self.remove_selected)
        for button in (self.preview_button, self.confirm_button,
                       self.cancel_button, self.remove_button):
            button.pack(side="left", padx=(0, 3))

        self.opening_list = tk.Listbox(
            self.frame, height=3, width=58, exportselection=False,
        )
        self.opening_list.grid(row=5, column=0, columnspan=6, sticky="ew", pady=(2, 2))
        self.status = tk.StringVar(self.frame, value="請先開啟標準拉線箱專案。")
        ttk.Label(self.frame, textvariable=self.status, wraplength=490).grid(
            row=6, column=0, columnspan=6, sticky="w",
        )

        self.figure = Figure(figsize=(4.5, 3.3), dpi=90)
        self.axis = self.figure.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.figure, master=self.frame)
        self.canvas.get_tk_widget().grid(row=7, column=0, columnspan=6, sticky="ew")
        for column in range(6):
            self.frame.columnconfigure(column, weight=1 if column == 0 else 0)

        self._source_snapshot = None
        self._source_epoch = None
        self._proposal = None
        self._face_bounds = None
        self._render_data = None
        self._opening_rows = ()
        self._preview = None
        self._applicable = False
        self._source_controls_locked = False
        self._scene_primitives = ()
        self.opening_artists = {}

    @property
    def applicable(self):
        return self._applicable

    @property
    def preview_pending(self):
        return self._preview is not None

    def close(self):
        self._clear_source_preview()
        self._source_controls_locked = False
        if self.frame.winfo_exists():
            self.frame.destroy()

    def restore(self, snapshot):
        """Reset stale preview state and render the currently committed source."""
        self._clear_source_preview()
        self._preview = None
        # The existing Main Open hook calls source_controls.restore() before
        # this method, so its states already reflect the new project.
        self._source_controls_locked = False
        self._source_snapshot = deepcopy(snapshot)
        self._source_epoch = self.controller.project_load_epoch
        self._proposal = None
        self._opening_rows = ()
        self._applicable = False
        result = getattr(self.designer, "_phase6_committed_source_result", None)
        try:
            standard = snapshot.get("wire_pull_standard", {})
            if standard.get("version") != 1:
                raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_PROJECT_VERSION_UNSUPPORTED")
            proposal, renders = api.restore_wire_pull_project_snapshot(snapshot)
            opening_rows = api.project_wire_pull_left_split_openings(snapshot)
            result = result or api.resolve_manufacturing_request(
                api.ManufacturingResolveRequest(input_snapshot=snapshot),
            )
            render_data = result.geometry.part("box_body").render_data
            face_bounds = self._left_mount_face_bounds(proposal.spec)
            self._proposal = proposal
            self._opening_rows = tuple(opening_rows)
            self._applicable = len(opening_rows) <= 2
            self._fill_opening_rows(opening_rows)
            self._set_action_states(self._applicable)
            self._draw_engine_scene(render_data, face_bounds, opening_rows)
            if self._applicable:
                self.status.set(
                    "箱身左側實體板面；來源來自目前專案，可預覽、確認或撤除單一開口。"
                )
            else:
                self.status.set(
                    "此專案包含兩個以上開口；目前僅顯示原圖面，停用編輯。"
                )
        except (ValueError, TypeError, KeyError, AttributeError, StopIteration) as exc:
            self._applicable = False
            self._set_action_states(False)
            self._fill_opening_rows(())
            proposal = getattr(self.source_controls, "proposal", None)
            try:
                render_data = result.geometry.part("box_body").render_data
                face_bounds = self._left_mount_face_bounds(proposal.spec)
                self._draw_engine_scene(render_data, face_bounds, ())
            except (ValueError, TypeError, KeyError, AttributeError, StopIteration):
                self._clear_scene()
            self.status.set(split_opening_error_text(exc) + "目前圖面僅供檢視。")

    @staticmethod
    def _left_mount_face_bounds(spec):
        faces = tuple(
            face for face in api.resolve_standard_cabinet_topology(spec)
            .part("box_body").mounting_faces
            if face.face_id == "left"
        )
        if len(faces) != 1:
            raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_FACE_REQUIRED")
        return tuple(float(value) for value in faces[0].flat_bounds)

    def _set_action_states(self, enabled):
        state = ("!disabled",) if enabled else ("disabled",)
        for widget in (self.preview_button, self.confirm_button,
                       self.cancel_button, self.remove_button):
            widget.state(state)
        self._set_draft_editable(enabled)
        self.opening_list.configure(state=tk.NORMAL if enabled else tk.DISABLED)

    def _set_draft_editable(self, enabled):
        state = ("!disabled",) if enabled else ("disabled",)
        for index in range(len(self.rows)):
            for column in range(5):
                for entry in self.frame.grid_slaves(row=2 + index, column=column):
                    entry.state(state)

    def _draft_fields(self):
        return tuple(
            tuple(variables[key].get() for key in ("id", *_FIELDS))
            for variables in self.rows
        )

    def _fill_opening_rows(self, rows):
        self.opening_list.configure(state=tk.NORMAL)
        self.opening_list.delete(0, tk.END)
        values = tuple(rows or ())
        for index, row in enumerate(self.rows):
            opening_id, bounds = (
                values[index] if index < len(values)
                else ("", ("",) * 4)
            )
            row["id"].set(str(opening_id))
            for key, value in zip(_FIELDS, bounds):
                row[key].set("" if value == "" else f"{float(value):g}")
        for opening_id, bounds in values:
            self.opening_list.insert(
                tk.END,
                f"{opening_id}  U {bounds[0]:g}…{bounds[2]:g}；V {bounds[1]:g}…{bounds[3]:g}",
            )
        if not self._applicable:
            self.opening_list.configure(state=tk.DISABLED)

    def _read_openings(self):
        rows = []
        for index, variables in enumerate(self.rows):
            opening_id = variables["id"].get().strip()
            raw_bounds = tuple(variables[key].get().strip() for key in _FIELDS)
            if not opening_id and not any(raw_bounds):
                continue
            if not opening_id or not all(raw_bounds):
                raise ValueError(f"WIRE_PULL_LEFT_SPLIT_OPENING_ROW_{index + 1}_INCOMPLETE")
            try:
                bounds = tuple(float(value) for value in raw_bounds)
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"WIRE_PULL_LEFT_SPLIT_OPENING_ROW_{index + 1}_NUMBER_INVALID") from exc
            rows.append((opening_id, bounds))
        if not rows:
            raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENINGS_REQUIRED")
        return tuple(rows)

    def _require_current_source(self, *, allow_own_preview=False):
        snapshot = self.controller.committed_snapshot()
        if (self._source_snapshot is None
                or snapshot != self._source_snapshot
                or self._source_epoch != self.controller.project_load_epoch
                or getattr(self.host, "fold_designer_app", None) is not self.designer
                or getattr(self.host, "project_controller", None) is not self.controller
                or getattr(self.designer, "_wire_pull_split_controls", None) is not self
                or getattr(self.designer, "_wire_pull_source_controls", None) is not self.source_controls
                or getattr(self.designer, "_phase6_input_snapshot", None) != self._source_snapshot):
            raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_SOURCE_CHANGED")
        staged = getattr(self.source_controls, "_preview", None)
        owner = getattr(self.source_controls, "_split_preview_owner", None)
        if self._preview is None:
            if (getattr(self.source_controls, "_dirty", False)
                    or staged is not None or owner is not None):
                raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_OTHER_EDIT_ACTIVE")
        else:
            own = self._preview
            if not (
                allow_own_preview
                and owner is self
                and isinstance(staged, tuple)
                and len(staged) == 3
                and staged[0] is own["proposal"]
                and staged[1] == own["snapshot"]
                and staged[2] is own["result"]
            ):
                raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_OTHER_EDIT_ACTIVE")
        return deepcopy(snapshot)

    def preview(self):
        try:
            source = self._require_current_source()
            if self._preview is not None:
                raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_PREVIEW_ALREADY_ACTIVE")
            rows = self._read_openings()
            return self._stage(source, rows, "分割開口預覽；尚未確認，不寫入專案。")
        except (ValueError, TypeError, KeyError, OverflowError, RuntimeError) as exc:
            self.status.set(split_opening_error_text(exc))
            return False

    def remove_selected(self):
        try:
            source = self._require_current_source()
            if self._preview is not None:
                raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_PREVIEW_ALREADY_ACTIVE")
            selected = self.opening_list.curselection()
            if len(selected) != 1:
                raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_SELECT_ONE_ID")
            rows = api.project_wire_pull_left_split_openings(source)
            opening_id = rows[selected[0]][0]
            remaining = tuple(row for row in rows if row[0] != opening_id)
            return self._stage(
                source, remaining,
                f"預覽撤除 {opening_id}；尚未確認，不寫入專案。",
            )
        except (ValueError, TypeError, KeyError, OverflowError, IndexError, RuntimeError) as exc:
            self.status.set(split_opening_error_text(exc))
            return False

    def _stage(self, source, openings, message):
        candidate = api.edit_wire_pull_left_split_openings_source(
            source, identity=_LEFT_FACE, openings=tuple(openings),
            expected_snapshot=source,
        )
        proposal, _renders = api.restore_wire_pull_project_snapshot(candidate)
        result = api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=candidate),
        )
        pending = {
            "source": source,
            "snapshot": candidate,
            "proposal": proposal,
            "result": result,
            "openings": tuple(openings),
            "epoch": self.controller.project_load_epoch,
        }
        render_data = result.geometry.part("box_body").render_data
        face_bounds = self._left_mount_face_bounds(proposal.spec)
        old_result = getattr(self.designer, "_phase6_committed_source_result", None)
        old_dimensions = getattr(
            self.designer, "_phase6_committed_source_dimensions", None,
        )
        old_render_data = self._render_data
        old_face_bounds = self._face_bounds
        old_openings = tuple(self._opening_rows)
        old_draft_rows = self._draft_fields()
        try:
            self._present_result(proposal, result)
            self._draw_engine_scene(render_data, face_bounds, openings)
            self._fill_opening_rows(openings)
            pending["draft_fields"] = self._draft_fields()
            self._set_draft_editable(False)
            self._lock_source_controls()
            # Keep the legacy source-control preview tuple contract intact.
            # The owner marker and dirty bit express transaction ownership
            # separately from the tuple's data shape.
            self._preview = pending
            self.source_controls._preview = (proposal, candidate, result)
            self.source_controls._split_preview_owner = self
            self.source_controls._dirty = True
            self.status.set(message)
        except Exception as exc:
            self._preview = None
            self._rollback_failed_stage(
                old_result, old_dimensions, old_render_data,
                old_face_bounds, old_openings, old_draft_rows,
            )
            raise RuntimeError(
                f"WIRE_PULL_LEFT_SPLIT_OPENING_PREVIEW_FAILED: {exc}"
            ) from exc
        return True

    def _clear_source_preview(self):
        controls = self.source_controls
        if controls is None:
            return
        if getattr(controls, "_split_preview_owner", None) is not self:
            return
        staged = getattr(controls, "_preview", None)
        own = self._preview
        if (
            own is not None
            and isinstance(staged, tuple)
            and len(staged) == 3
            and staged[0] is own["proposal"]
            and staged[1] == own["snapshot"]
            and staged[2] is own["result"]
        ):
            controls._preview = None
            controls._dirty = False
        controls._split_preview_owner = None

    def _rollback_failed_stage(
        self, old_result, old_dimensions, old_render_data,
        old_face_bounds, old_openings, old_draft_rows,
    ):
        controls = self.source_controls
        if getattr(controls, "_split_preview_owner", None) is self:
            self._clear_source_preview()
        # A source-panel tuple is only installed after the Engine view is
        # rendered. If a later Tk/Matplotlib operation fails, restore the old
        # committed Main scene and leave no dirty transaction behind.
        controls._preview = None
        controls._dirty = False
        controls._split_preview_owner = None
        try:
            self.designer._phase6_committed_source_result = old_result
            self.designer._phase6_committed_source_dimensions = old_dimensions
            import fold_designer_bridge as bridge
            bridge._phase6_show_assembly(self.designer)
        except Exception:
            pass
        try:
            if old_render_data is not None and old_face_bounds is not None:
                self._draw_engine_scene(
                    old_render_data, old_face_bounds, old_openings,
                )
            else:
                self._clear_scene()
            self._fill_opening_rows(old_openings)
            for variables, values in zip(self.rows, old_draft_rows):
                for key, value in zip(("id", *_FIELDS), values):
                    variables[key].set(value)
        except Exception:
            self._clear_scene()
        try:
            self._unlock_source_controls()
        except Exception:
            self._source_controls_locked = False
        self._set_draft_editable(self._applicable)
        self.status.set("預覽失敗；已還原確認來源，沒有提交變更。")

    def confirm(self):
        preview = self._preview
        if preview is None:
            self.status.set(split_opening_error_text(ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_PREVIEW_REQUIRED")))
            return False
        try:
            current = self._require_current_source(allow_own_preview=True)
            if (current != preview["source"]
                    or preview["epoch"] != self.controller.project_load_epoch):
                raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_SOURCE_CHANGED")
            if self._draft_fields() != preview["draft_fields"]:
                raise ValueError("WIRE_PULL_LEFT_SPLIT_OPENING_DRAFT_CHANGED")
            committed = self.controller.confirm_designer(preview["snapshot"])
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(committed))
            self._present_result(preview["proposal"], preview["result"])
            self.source_controls.restore(committed)
            self._clear_source_preview()
            self._unlock_source_controls()
            self._preview = None
            self._source_snapshot = deepcopy(committed)
            self._source_epoch = self.controller.project_load_epoch
            self._refresh_committed(committed, preview["proposal"], preview["result"])
            if self._opening_rows:
                self.status.set("已確認左側分割開口；僅供檢查，不可正式出圖，請另存專案。")
            else:
                self.status.set("已撤除全部左側分割開口；請儲存專案，再依正式出圖檢查確認。")
            return True
        except (ValueError, TypeError, KeyError, OverflowError, RuntimeError) as exc:
            self.status.set(split_opening_error_text(exc))
            return False

    def cancel(self):
        if self._preview is None:
            self.status.set("目前沒有待確認的分割開口預覽。")
            return False
        snapshot = self.controller.committed_snapshot()
        try:
            proposal, _renders = api.restore_wire_pull_project_snapshot(snapshot)
            result = api.resolve_manufacturing_request(
                api.ManufacturingResolveRequest(input_snapshot=snapshot),
            )
            self._present_result(proposal, result)
            self.source_controls.restore(snapshot)
            self._clear_source_preview()
            self._unlock_source_controls()
            self._preview = None
            self._source_snapshot = deepcopy(snapshot)
            self._source_epoch = self.controller.project_load_epoch
            self._refresh_committed(snapshot, proposal, result)
            self.status.set("已取消預覽；已確認專案來源未變。")
            return True
        except (ValueError, TypeError, KeyError, OverflowError, RuntimeError) as exc:
            self.status.set(split_opening_error_text(exc))
            return False

    def _present_result(self, proposal, result):
        self.designer._phase6_committed_source_result = result
        self.designer._phase6_committed_source_dimensions = (
            proposal.spec.width, proposal.spec.height,
            proposal.spec.depth, proposal.spec.thickness,
        )
        import fold_designer_bridge as bridge
        bridge._phase6_show_assembly(self.designer)

    def _lock_source_controls(self):
        if self._source_controls_locked:
            return
        controls = self.source_controls
        locked = []
        for widget in (
            *tuple(getattr(controls, "_raw_widgets", ())),
            controls.preview_button, controls.confirm_button,
            controls.cancel_button,
        ):
            if callable(getattr(widget, "state", None)):
                try:
                    widget.state(("disabled",))
                    locked.append(widget)
                except Exception:
                    for previous in locked:
                        try:
                            previous.state(("!disabled",))
                        except Exception:
                            pass
                    raise
        self._source_controls_locked = True

    def _unlock_source_controls(self):
        """Restore only in the supported editable V1 source context."""
        if not self._source_controls_locked:
            return
        self._source_controls_locked = False
        if not self._applicable:
            return
        controls = self.source_controls
        for widget in (
            *tuple(getattr(controls, "_raw_widgets", ())),
            controls.preview_button, controls.confirm_button,
            controls.cancel_button,
        ):
            if callable(getattr(widget, "state", None)):
                widget.state(("!disabled",))

    def _refresh_committed(self, snapshot, proposal, result):
        self._proposal = proposal
        self._opening_rows = tuple(api.project_wire_pull_left_split_openings(snapshot))
        self._applicable = len(self._opening_rows) <= 2
        self._fill_opening_rows(self._opening_rows)
        self._set_action_states(self._applicable)
        self._source_snapshot = deepcopy(snapshot)
        self._source_epoch = self.controller.project_load_epoch
        self._draw_engine_scene(
            result.geometry.part("box_body").render_data,
            self._left_mount_face_bounds(proposal.spec), self._opening_rows,
        )

    @staticmethod
    def _polygons(geometry):
        if getattr(geometry, "geom_type", "") == "Polygon":
            return (geometry,)
        geoms = tuple(getattr(geometry, "geoms", ()) or ())
        return tuple(
            polygon for child in geoms
            for polygon in WirePullSplitControls._polygons(child)
        )

    def _draw_engine_scene(self, render_data, face_bounds, opening_rows):
        axis = self.axis
        axis.clear()
        axis.set_facecolor("white")
        material = render_data.material
        for polygon in self._polygons(material):
            axis.fill(*polygon.exterior.xy, color="#eaf1f8", zorder=1)
            for ring in polygon.interiors:
                axis.fill(*ring.xy, color="white", zorder=2)

        self._scene_primitives = tuple(render_data.scene.primitives)
        for primitive in self._scene_primitives:
            layer = str(getattr(primitive, "layer", ""))
            color = {"CUTTING": "#c43c39", "BEND": "#b57b00",
                     "MARKING": "#7051a3"}.get(layer, "#334155")
            if hasattr(primitive, "points"):
                points = tuple(primitive.points)
                if not points:
                    continue
                xs = [float(point.x) for point in points]
                ys = [float(point.y) for point in points]
                if (layer == "CUTTING" and getattr(primitive, "closed", False)
                        and getattr(primitive, "semantic_id", None) != "OUTER_BOUNDARY"):
                    axis.fill(xs, ys, color="white", zorder=3)
                if getattr(primitive, "closed", False):
                    xs.append(xs[0]); ys.append(ys[0])
                axis.plot(xs, ys, color=color, linewidth=0.9,
                          linestyle="--" if layer == "BEND" else "-", zorder=4)
            elif hasattr(primitive, "p1") and hasattr(primitive, "p2"):
                axis.plot(
                    [float(primitive.p1.x), float(primitive.p2.x)],
                    [float(primitive.p1.y), float(primitive.p2.y)],
                    color=color, linewidth=0.9,
                    linestyle="--" if layer == "BEND" else "-", zorder=4,
                )
            elif hasattr(primitive, "center") and hasattr(primitive, "radius"):
                axis.add_patch(Circle(
                    (float(primitive.center.x), float(primitive.center.y)),
                    float(primitive.radius),
                    facecolor="white" if layer == "CUTTING" else "none",
                    edgecolor=color, linewidth=0.9, zorder=5,
                ))

        left, bottom, right, top = (float(value) for value in face_bounds)
        axis.add_patch(Rectangle(
            (left, bottom), right - left, top - bottom,
            fill=False, edgecolor="#2563eb", linestyle=":", linewidth=1.2,
            zorder=6,
        ))
        self.opening_artists = {}
        label_step = max((top - bottom) * 0.06, 8.0)
        for index, (opening_id, raw_bounds) in enumerate(opening_rows):
            u0, v0, u1, v1 = (float(value) for value in raw_bounds)
            line, = axis.plot(
                [u0, u1, u1, u0, u0], [v0, v0, v1, v1, v0],
                color="#d11f45", linewidth=1.8, zorder=7,
            )
            line.set_gid(f"wire-pull-split-opening:{opening_id}")
            self.opening_artists[str(opening_id)] = line
            center = ((u0 + u1) / 2, (v0 + v1) / 2)
            label_y = v1 + label_step if index % 2 == 0 else v0 - label_step
            if label_y > top:
                label_y = v0 - label_step
            if label_y < bottom:
                label_y = v1 + label_step
            axis.annotate(
                str(opening_id), xy=center, xytext=(center[0], label_y),
                ha="center", va="center", fontsize=6, color="#7a1028",
                bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.9, "pad": 1},
                arrowprops={"arrowstyle": "-", "color": "#7a1028", "linewidth": 0.5},
                zorder=8,
            )

        # Zoom to the exact Engine MountFace bounds so distinct openings and
        # the material retained between them remain legible in the Main panel.
        xpad = max((right - left) * 0.04, 1.0)
        ypad = max((top - bottom) * 0.04, 1.0)
        axis.set_xlim(left - xpad, right + xpad)
        axis.set_ylim(bottom - ypad, top + ypad)
        axis.set_aspect("equal", adjustable="box")
        axis.set_xlabel("板面 U（mm）", fontsize=7)
        axis.set_ylabel("板面 V（mm）", fontsize=7)
        axis.set_title(
            "箱身左側展開圖｜僅供檢查，不可正式出圖",
            fontsize=8,
        )
        axis.tick_params(labelsize=6)
        self._render_data = render_data
        self._face_bounds = tuple(face_bounds)
        self.canvas.draw_idle()

    def _clear_scene(self):
        self.axis.clear()
        self.axis.set_title("目前無法顯示原板件展開圖", fontsize=8)
        self.opening_artists = {}
        self._scene_primitives = ()
        self._render_data = None
        self.canvas.draw_idle()
