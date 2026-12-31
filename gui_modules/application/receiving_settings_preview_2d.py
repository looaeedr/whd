"""2D orthographic *assembly* view of committed Receiving FinalScene geometry.

The shared formed FinalScene geometry and world placements remain authoritative:
nothing is flattened into individual manufacturing sheet drawings.
"""
from __future__ import annotations

import logging
import re

from ae_engine import manufacturing_api
from whd_theme import apply_mpl_dark_theme

_LABELS = {"head": "封頭", "tail": "封尾", "box_body": "箱身", "door": "門",
           "base_plate": "底板", "inner_door": "內門", "indicator_box": "指示燈盒",
           "left_side": "左側板", "right_side": "右側板", "back": "背板",
           "divider": "中隔"}
_COLORS = {"head": "#7db6e8", "tail": "#7db6e8", "box_body": "#b6c9d9",
           "door": "#f7c66f", "inner_door": "#c7a2df", "back": "#88b6b3",
           "left_side": "#b6c9d9", "right_side": "#b6c9d9",
           "divider": "#b7d99a"}


def _role_group(key):
    key = str(key)
    if key.startswith("box_body:"):
        key = key.split(":", 1)[1]
    for role in ("inner_door", "indicator_box", "indicator_door",
                 "base_plate", "door", "left_side", "right_side",
                 "back", "divider"):
        if key.startswith(role):
            return role
    return key


def physical_drawings(request):
    """Compatibility iterator over Engine-owned physical source drawings.

    This is NOT a flattened or certified manufacturing batch. The actual 2D
    settings view paints world-positioned meshes returned by Engine separately.
    """
    sources = manufacturing_api.project_receiving_settings_physical_drawings(
        tuple(getattr(request.render_data, "assembly_parts", ()) or ()),
    )
    for role, key, render_data in sources:
        yield _role_group(role), key, render_data


def _assembly_world_meshes(request):
    """Render adapter only: Engine owns physical world mesh and placement."""
    for role, key, mesh in manufacturing_api.resolve_receiving_settings_assembly_world_meshes(
        tuple(getattr(request.render_data, "assembly_parts", ()) or ()),
        finished_dimensions=request.finished_dimensions,
        thickness=request.thickness,
        preserve_endcap_core_origin=getattr(
            request.render_data, "preserve_endcap_core_origin", False
        ),
    ):
        yield (_role_group(role), key, mesh)


def _projected_outline(triangles):
    """Display adapter: world XY physical outline is resolved by Engine."""
    return manufacturing_api.project_solid_mesh_xy_outline(triangles)


def projected_assembly_parts(request):
    """World-positioned part outlines, including real holes and join edges."""
    return tuple(
        (role, key, _projected_outline(triangles))
        for role, key, triangles in _assembly_world_meshes(request)
    )


def receiving_settings_error_text(error, *, committed=False):
    """Keep engine diagnostics in the log, and present actionable operator text."""
    detail = str(error)
    logging.getLogger(__name__).warning("Receiving settings rejected (committed=%s): %s", committed, detail)
    if detail.startswith("NFB_QUANTITY_INHERITED_MODEL_NEEDS_RESELECTION:"):
        return "繼承的開關型號與目前品牌不符，請在孔型版本的開關設定重新選擇開關型號。"
    if detail.startswith("不能輸出 DXF："):
        rows = detail.removeprefix("不能輸出 DXF：").split("；")
        matches = [re.fullmatch(r"quantity-v[1-9][0-9]*／(封頭|封尾)／特徵 [1-9][0-9]* 越界或失效", row) for row in rows]
        if all(matches):
            roles = "、".join(dict.fromkeys(match.group(1) for match in matches))
            return f"有孔型版本的{roles}孔位越界或失效，請核對各版本孔位與共用箱體尺寸。"
    if detail == "目前未連接既有 Hole Editor":
        return "目前無法開啟孔位編輯器，請重新開啟折彎設計畫面後再試。"
    if detail in ("BOX_BODY_PIECE_OUTSIDE_DATUM_INVALID", "BOX_BODY_PIECE_OUTSIDE_DATUM_INCOMPLETE"):
        return "箱身分片的包外尺寸來源無效或不完整，請重新開啟專案並核對箱身結構。"
    if detail == "資料來源不可製造":
        return "資料來源不可製造，請核對目前板件及尺寸設定。"
    if detail in ("寬必須輸入正整數毫米", "高必須輸入正整數毫米", "深必須輸入正整數毫米"):
        return detail + "，請重新輸入。"
    if detail in ("新 W 不符合門分割", "新 H 不符合門分割", "新尺寸無法套用：門分割資料不完整"):
        return "新尺寸與門分割不相容，請核對門格與箱體寬高。"
    if detail == "不支援的開關品牌":
        return "不支援的開關品牌，請重新選取。"
    if "內門層數" in detail:
        return "內門層數不合法，請選擇一層或兩層。"
    if detail in ("Receiving set_index out of range", "Receiving bay_index out of range",
                  "Receiving Bay selection index out of range", "Receiving Set preview layer_index out of range"):
        return "所選套或連已不存在，請重新選取。"
    if committed:
        return "已保留提交的設定，但無法重建預覽；請核對板件、尺寸與來源後重新開啟預覽。"
    return "受電箱設定來源或輸入不符，請重新選取套／連並核對本次設定。"


class CommittedPreviewError(ValueError):
    """A setting was committed, but its new preview could not resolve."""


def refresh_committed_preview(view, request_provider):
    try:
        view.draw_geometry(tuple(request_provider()))
    except Exception as exc:
        view.invalidate(str(exc))
        raise CommittedPreviewError(str(exc)) from exc


class ReceivingSettingsPreview2D:
    def __init__(self, parent, *, tk, ttk, requests, panel=None, common_box=False):
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure
        self.common_box = bool(common_box)
        self.figure = Figure(figsize=(10, 6.2), dpi=100)
        self.ax = self.figure.add_subplot(111)
        self.figure.subplots_adjust(left=.01, right=.99, bottom=.01, top=.99)
        apply_mpl_dark_theme(self.figure, (self.ax,))
        self.visibility = {}
        self._visibility_buttons = {}
        self._tk, self._ttk = tk, ttk
        self._filters = ttk.LabelFrame(parent, text="顯示零件", padding=4)
        self._filters.pack(fill=tk.X)
        self.status = tk.StringVar(master=parent, value="")
        ttk.Label(parent, textvariable=self.status).pack(anchor=tk.W)
        self.canvas = FigureCanvasTkAgg(self.figure, master=parent)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.panel = panel
        self.requests = tuple(requests)
        self.tiles = []
        self._bay_overlays = {}
        self.hover = None
        self.geometry_draw_count = 0
        self.canvas_draw_count = 0
        self.overlay_blit_count = 0
        self._background = None
        self.overlay_count = 0
        self._overlay_paint_state = None  # display-only last-painted state
        self._home = None
        self._drag = None
        self.canvas.mpl_connect("draw_event", self._on_draw)
        self.canvas.mpl_connect("button_press_event", self._press)
        self.canvas.mpl_connect("button_release_event", self._release)
        self.canvas.mpl_connect("motion_notify_event", self._motion)
        self.canvas.mpl_connect("scroll_event", self._scroll)
        self.draw_geometry()

    def draw_geometry(self, requests=None):
        """Render the already-connected bays in canonical assembly coordinates.

        Each bay request *already* contains the 3D assembly Joint offsets.
        Never apply a second render-only gap: adjacent bays must share edges.
        Combine line collections by visible role to reduce Tk/Matplotlib artists.
        Selection overlays are one rectangle per BAY, not one per sheet piece.
        """
        from collections import defaultdict
        from matplotlib.collections import LineCollection
        from matplotlib.patches import Rectangle
        self.status.set("")
        if requests is not None:
            self.requests = tuple(requests)
        self._background = None
        self.ax.clear()
        apply_mpl_dark_theme(self.figure, (self.ax,))
        self.tiles.clear()
        self._bay_overlays.clear()
        self._current_roles = []
        self._overlay_paint_state = None
        segments_by_role = defaultdict(list)
        all_bounds = []
        for bay_index, request in enumerate(self.requests):
            parts = projected_assembly_parts(request)
            bay_points = []
            for role, key, edges in parts:
                self._current_roles.append(role)
                if not edges:
                    continue
                # Preserve world X/Y verbatim: the old working 3D placement
                # already guarantees shared boundaries between successive bays.
                points = [point for edge in edges for point in edge]
                x0, x1 = min(p[0] for p in points), max(p[0] for p in points)
                y0, y1 = min(p[1] for p in points), max(p[1] for p in points)
                segments_by_role[role].extend(edges)
                # This lightweight, detached rectangle retains compatibility
                # for tile hit bounds without adding a patch for every part.
                rect = Rectangle((x0, y0), max(x1-x0, 1), max(y1-y0, 1))
                self.tiles.append((bay_index, role, key, rect, ()))
                bay_points.extend(points)
            if bay_points:
                x0, x1 = min(p[0] for p in bay_points), max(p[0] for p in bay_points)
                y0, y1 = min(p[1] for p in bay_points), max(p[1] for p in bay_points)
                # One animated overlay per bay, independent of the edit kind.
                overlay = Rectangle((x0, y0), max(x1-x0, 1), max(y1-y0, 1),
                    facecolor="none", edgecolor="#41464e", linewidth=2,
                    animated=True, zorder=10)
                self.ax.add_patch(overlay)
                self._bay_overlays[bay_index] = overlay
                all_bounds.extend(((x0, y0), (x1, y1)))
        artists_by_role = {}
        for role, segments in segments_by_role.items():
            artist = LineCollection(segments, colors=_COLORS.get(role, "#9eb6cd"),
                                    linewidths=.95)
            self.ax.add_collection(artist)
            artists_by_role[role] = artist
        self.tiles = [(bay, role, key, rect, (artists_by_role[role],))
                      for bay, role, key, rect, _ in self.tiles]
        self._sync_visibility_controls()
        self.ax.set_aspect("equal", adjustable="box")
        if all_bounds:
            x0, x1 = min(p[0] for p in all_bounds), max(p[0] for p in all_bounds)
            y0, y1 = min(p[1] for p in all_bounds), max(p[1] for p in all_bounds)
            mx, my = max(20, (x1-x0)*.04), max(20, (y1-y0)*.04)
            self.ax.set_xlim(x0-mx, x1+mx)
            self.ax.set_ylim(y0-my, y1+my)
        else:
            self.ax.set_xlim(0, 1)
            self.ax.set_ylim(0, 1)
        self.ax.set_axis_off()
        self._home = (self.ax.get_xlim(), self.ax.get_ylim())
        self.geometry_draw_count += 1
        self.update_visibility()

    def invalidate(self, message):
        """Discard stale visual data when the committed source fails to resolve."""
        self.requests = ()
        self.tiles.clear()
        self._bay_overlays.clear()
        self._current_roles = []
        self._overlay_paint_state = None
        self._background = None
        self.ax.clear()
        self.ax.set_axis_off()
        self._home = (self.ax.get_xlim(), self.ax.get_ylim())
        self._sync_visibility_controls()
        self.status.set("設定已提交；2D 預覽失敗：" + receiving_settings_error_text(message, committed=True))
        self.canvas.draw_idle()

    def _sync_visibility_controls(self):
        roles = tuple(dict.fromkeys(self._current_roles))
        for role in roles:
            if role not in self.visibility:
                var = self._tk.BooleanVar(master=self._filters, value=True)
                self.visibility[role] = var
                label = _LABELS.get(role, f"板件{len(self.visibility)}")
                button = self._ttk.Checkbutton(self._filters, text=label, variable=var,
                                              command=self.update_visibility)
                button.pack(side=self._tk.LEFT, padx=4)
                self._visibility_buttons[role] = button
        for role, button in self._visibility_buttons.items():
            button.configure(state="normal" if role in roles else "disabled")

    def update_visibility(self):
        self._background = None
        for _bay, role, _key, rect, artists in self.tiles:
            visible = self.visibility[role].get()
            rect.set_visible(visible)
            for artist in artists:
                artist.set_visible(visible)
        for bay, overlay in self._bay_overlays.items():
            overlay.set_visible(any(self.visibility[role].get()
                for i, role, _key, _rect, _artists in self.tiles if i == bay))
        self.update_overlay()

    def _enabled_role(self, role):
        kind = getattr(self.panel, "_receiving_kind", None)
        return ((kind=="head_features" and role=="head") or
                (kind=="tail_features" and role=="tail") or
                (kind=="back_panel_mode" and role=="back") or
                (kind=="inner_door_layers" and role.startswith("inner_door")))

    def update_overlay(self):
        pending = frozenset(getattr(self.panel, "_receiving_pending", ()) or ())
        matches = frozenset(getattr(self.panel, "_receiving_matches", ()) or ())
        active = getattr(self.panel, "_receiving_active", None)
        # Same-Bay selection/hover can run this callback repeatedly without
        # changing the visible highlight. Skip redundant blits *only* when
        # the Matplotlib background remains valid; zoom, pan, geometry and
        # visibility changes all invalidate it independently.
        state = (
            pending, matches, active,
            tuple((role, bool(self.visibility[role].get()))
                  for role in dict.fromkeys(self._current_roles)),
            tuple(sorted(self._bay_overlays)),
        )
        if self._background is not None and state == self._overlay_paint_state:
            return
        for bay, rect in self._bay_overlays.items():
            is_pending = bay in pending
            is_active = bay == active
            is_match = bay in matches
            rect.set_facecolor("#2563eb" if is_pending else
                               "#334155" if is_match else "none")
            rect.set_alpha(.25 if is_pending else .18 if is_match else 1)
            rect.set_edgecolor("#facc15" if is_active else
                               "#60a5fa" if is_pending else "#7c8fa6"
                               if is_match else "#41464e")
            rect.set_linewidth(2.8 if is_active else 1.4)
        self._overlay_paint_state = state
        self.overlay_count += 1
        self._paint_overlay()

    def _on_draw(self, _event):
        self.canvas_draw_count += 1
        self._background = self.canvas.copy_from_bbox(self.ax.bbox)
        self._paint_overlay()

    def _paint_overlay(self):
        if self._background is None:
            self.canvas.draw_idle()
            return
        self.canvas.restore_region(self._background)
        for rect in self._bay_overlays.values():
            if rect.get_visible():
                self.ax.draw_artist(rect)
        self.canvas.blit(self.ax.bbox)
        self.overlay_blit_count += 1

    def _hit(self, event):
        if event.inaxes is not self.ax or event.xdata is None or event.ydata is None:
            return None
        for bay, rect in self._bay_overlays.items():
            if rect.get_visible() and rect.get_bbox().contains(event.xdata, event.ydata):
                return bay
        return None

    def _press(self, event):
        if event.button == 1:
            bay = self._hit(event)
            if bay is not None and self.panel is not None:
                self.panel._receiving_select_bay(bay)
        elif event.button == 2 and event.inaxes is self.ax:
            self._drag = (event.x,event.y,self.ax.get_xlim(),self.ax.get_ylim())

    def _release(self, _event):
        self._drag = None

    def _motion(self, event):
        if self._drag and event.inaxes is self.ax and event.xdata is not None:
            x,y,xlim,ylim=self._drag
            dx = (x-event.x)*(xlim[1]-xlim[0])/self.ax.bbox.width
            dy = (y-event.y)*(ylim[1]-ylim[0])/self.ax.bbox.height
            self._background = None
            self.ax.set_xlim(xlim[0]+dx,xlim[1]+dx)
            self.ax.set_ylim(ylim[0]+dy,ylim[1]+dy)
            self.canvas.draw_idle()
            return
        hover=self._hit(event)
        if hover != self.hover:
            self.hover=hover
            self.update_overlay()

    def zoom(self, factor, center=None):
        self._background = None
        xlim,ylim=self.ax.get_xlim(),self.ax.get_ylim()
        cx,cy=center or ((xlim[0]+xlim[1])/2,(ylim[0]+ylim[1])/2)
        self.ax.set_xlim(*(cx+(x-cx)*factor for x in xlim))
        self.ax.set_ylim(*(cy+(y-cy)*factor for y in ylim))
        self.canvas.draw_idle()

    def _scroll(self, event):
        if event.inaxes is self.ax:
            self.zoom(.8 if event.button=="up" else 1.25,(event.xdata,event.ydata))

    def reset_view(self):
        self._background = None
        self.ax.set_xlim(self._home[0])
        self.ax.set_ylim(self._home[1])
        self.canvas.draw_idle()
