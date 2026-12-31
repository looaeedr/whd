"""GUI contract: item gating, 2D source geometry and overlay-only selection."""
from copy import deepcopy
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk
import pytest

from ae_engine.receiving_layout import new_receiving_layout, resize_receiving_bays
from ae_engine.manufacturing_render_data import PartRenderData
from ae_engine.sheetmetal_drawing import DrawingScene
from shapely.geometry import box
from phase6_final_scene_contracts import AssemblyScenePart, AssemblySceneRenderData, FinalSceneViewRequest
from gui_modules.application.receiving_set_bay_controls import open_receiving_layer_preview

def test_front_elevation_uses_assembled_world_offsets_and_hole_outline():
    from shapely.geometry import Point
    from gui_modules.application.receiving_settings_preview_2d import projected_assembly_parts
    hole_material = box(0, 0, 100, 70).difference(Point(45, 35).buffer(7, resolution=12))
    scene = DrawingScene()
    data = PartRenderData(scene=scene, material=hole_material)
    # Real formed mesh uses profile lengths; absent profiles are only a 1x1
    # compatibility fallback and cannot represent this 100x70 holed sheet.
    xp = ({"len": 100, "core": "W"},)
    yp = ({"len": 70, "core": "H"},)
    left = AssemblyScenePart("door:left", data, xp, yp, offset=(0, 0, 0))
    right = AssemblyScenePart("door:right", data, xp, yp, offset=(180, 0, 0))
    request = FinalSceneViewRequest(
        AssemblySceneRenderData((left, right)), (), (), "assembly",
        finished_dimensions=(300, 200, 80))
    parts = projected_assembly_parts(request)
    assert len(parts) == 2
    assert [role for role, _, _ in parts] == ["door", "door"]
    assert all(len(edges) > 4 for _, _, edges in parts), "holes need to remain in the projection"
    first_min = min(p[0] for edge in parts[0][2] for p in edge)
    second_min = min(p[0] for edge in parts[1][2] for p in edge)
    assert second_min - first_min == pytest.approx(180)
    assert hole_material.area < 100*70


def test_two_dimensional_preview_gates_selection_and_reuses_canonical_artists(monkeypatch):
    from phase6_final_scene_renderer import Phase6FinalSceneRenderer
    renders = []
    original = Phase6FinalSceneRenderer.render
    def observed(self, request):
        renders.append(request)
        return original(self, request)
    monkeypatch.setattr(Phase6FinalSceneRenderer, "render", observed)
    scene = DrawingScene()
    scene.add_polyline([(0,0),(800,0),(800,350),(0,350)], layer="CUTTING", closed=True)
    scene.add_circle((100,100), 4, layer="CUTTING")
    data = PartRenderData(scene=scene, material=box(0,0,800,350))
    xp = ({"len": 800, "core": "W"},)
    yp = ({"len": 350, "core": "D"},)
    part = AssemblyScenePart("head", data, xp, yp)
    next_part = AssemblyScenePart("head", data, xp, yp, offset=(800, 0, 0))
    request = FinalSceneViewRequest(AssemblySceneRenderData((part,)), (), (), "assembly", finished_dimensions=(800,1600,350))
    next_request = FinalSceneViewRequest(AssemblySceneRenderData((next_part,)), (), (), "assembly", finished_dimensions=(800,1600,350))
    row = resize_receiving_bays(new_receiving_layout(width=800,height=1600,depth=350),set_index=0,bay_count=2)["sets"][0]
    selected, providers, commits = [], [], []
    ports = {"row":lambda:deepcopy(row), "select":selected.append,
             "change":lambda *args:commits.append(args), "share":lambda *args:None,
             "unlink":lambda *args:None, "dimensions":lambda *args,**kw:None,
             "alignment":lambda *args:commits.append(args), "brand":lambda *args:commits.append(args),
             "holes":lambda *args:None}
    root=tk.Tk()
    root.withdraw()
    try:
        assert open_receiving_layer_preview(root,tk=tk,ttk=ttk,layer_index=0,connection_count=2,
            brand="士林",render_request=request,bay_requests=(request,next_request),
            settings_ports=ports,bay_request_provider=lambda:providers.append(1) or (request,next_request))
        root.update()
        win=next(c for c in root.winfo_children() if hasattr(c,"_phase6_receiving_preview_canvas"))
        assert win._phase6_receiving_preview_canvas.figure.axes[0].name == "rectilinear"
        assert not renders
        panel=win._phase6_receiving_settings_panel
        def widget_labels(widget):
            result = [widget.cget("text")] if isinstance(widget, ttk.Label) else []
            for child in widget.winfo_children():
                result.extend(widget_labels(child))
            return result
        labels = " ".join(widget_labels(panel))
        assert "門第" not in labels and "由上到下高度" not in labels
        assert "門分割" not in labels, "Do not add a second Door Layout editor"
        before=deepcopy(row)
        view = win._phase6_receiving_preview_2d
        # World-positioned adjacent bays must touch exactly: no tile gap.
        first, second = view._bay_overlays[0], view._bay_overlays[1]
        assert first.get_x() + first.get_width() == pytest.approx(second.get_x(), abs=1e-4)
        assert len(view.ax.collections) <= len(view.visibility), "Line artists are batched by role"
        # Select the newly added bay before any edit kind is chosen.
        panel._receiving_select_bay(1)
        assert selected == [1] and panel._receiving_active == 1
        assert not panel._receiving_pending and row == before
        from matplotlib.colors import to_rgba
        assert second.get_edgecolor() == pytest.approx(to_rgba("#facc15"))
        assert view._hit(SimpleNamespace(inaxes=view.ax,
            xdata=second.get_x()+second.get_width()/2,
            ydata=second.get_y()+second.get_height()/2)) == 1
        panel._receiving_kind_var.set("封頭孔")
        panel._receiving_refresh()
        artists=tuple(win._phase6_receiving_preview_canvas.figure.axes[0].get_children())
        for _ in range(20):
            panel._receiving_select_bay(1)
            root.update_idletasks()
        assert providers == [] and commits == [] and not renders
        assert tuple(win._phase6_receiving_preview_canvas.figure.axes[0].get_children()) == artists
        assert scene.primitives[1].radius == 4
        rect = view.tiles[0][3]
        event = SimpleNamespace(inaxes=view.ax, xdata=rect.get_x()+30,
                                ydata=rect.get_y()+30)
        for _ in range(20):
            view._motion(event)
            event.xdata += 1
        view.zoom(.8)
        view.reset_view()
        view.visibility["head"].set(False)
        view.update_visibility()
        assert view.geometry_draw_count == 1 and providers == []
        assert not renders and row == before
        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)
        brand = next(c for c in widgets(panel) if isinstance(c, ttk.Combobox)
                     and "士林" in c.cget("values"))
        brand.set("東元")
        brand.event_generate("<<ComboboxSelected>>")
        root.update_idletasks()
        assert commits == [], "未按套用品牌不得提交"
        # Closing discards pending dimensions/brand selections.
        win.destroy()
        assert row == before and commits == []
    finally:
        root.destroy()

def test_committed_scene_syncs_visibility_controls_and_preserves_hidden_parts():
    from gui_modules.application.receiving_settings_preview_2d import ReceivingSettingsPreview2D
    scene = DrawingScene()
    scene.add_polyline([(0,0),(100,0),(100,50),(0,50)],layer="CUTTING",closed=True)
    data = PartRenderData(scene=scene,material=box(0,0,100,50))
    def request(*keys):
        parts=tuple(AssemblyScenePart(key,data,(),()) for key in keys)
        return FinalSceneViewRequest(AssemblySceneRenderData(parts),(),(),"assembly")
    root=tk.Tk()
    try:
        view=ReceivingSettingsPreview2D(root,tk=tk,ttk=ttk,requests=(request("head"),))
        root.update()
        view.visibility["head"].set(False)
        view.update_visibility()
        view.draw_geometry((request("head","inner_door:layer1","inner_door:layer2"),))
        root.update()
        assert not view.visibility["head"].get()
        assert "inner_door" in view.visibility
        assert sum(role=="inner_door" for _,role,_,_,_ in view.tiles)==2
        assert all(not artist.get_visible() for _,role,_,_,artists in view.tiles
                   if role=="head" for artist in artists)
        assert view.geometry_draw_count==2
        from gui_modules.application.receiving_settings_preview_2d import refresh_committed_preview, CommittedPreviewError
        def failed_source():
            raise ValueError("資料來源不可製造")
        with pytest.raises(CommittedPreviewError, match="不可製造"):
            refresh_committed_preview(view, failed_source)
        root.update()
        assert not view.requests and not view.tiles
        assert "資料來源不可製造" in view.status.get()
        view.draw_geometry((request("head"),))
        root.update()
        assert view.status.get()=="" and len(view.tiles)==1
    finally:
        root.destroy()


def test_issue1818_2d_overlay_identical_state_does_not_blit_again():
    """Real Tk artists: equal highlight updates draw nothing; actual changes draw."""
    from gui_modules.application.receiving_settings_preview_2d import ReceivingSettingsPreview2D
    from matplotlib.colors import to_rgba

    scene = DrawingScene()
    scene.add_polyline(((0,0),(100,0),(100,60),(0,60)), layer="CUTTING", closed=True)
    data = PartRenderData(scene=scene, material=box(0, 0, 100, 60))
    def bay(x):
        part = AssemblyScenePart("head", data, (), (), offset=(x,0,0))
        return FinalSceneViewRequest(AssemblySceneRenderData((part,)), (), (), "assembly")
    panel = SimpleNamespace(_receiving_pending=frozenset(),
                            _receiving_matches=(), _receiving_active=0,
                            _receiving_kind=None)
    root = tk.Tk()
    try:
        view = ReceivingSettingsPreview2D(root, tk=tk, ttk=ttk,
            requests=(bay(0), bay(100)), panel=panel)
        root.update()
        view.update_overlay()
        base = view.overlay_blit_count
        baseline_geometry = view.geometry_draw_count
        for _ in range(25):
            view.update_overlay()
        assert view.overlay_blit_count == base, "unchanged selection repeatedly blitted"
        assert view.geometry_draw_count == baseline_geometry

        panel._receiving_active = 1
        view.update_overlay()
        assert view.overlay_blit_count == base + 1
        assert view._bay_overlays[1].get_edgecolor() == pytest.approx(to_rgba("#facc15"))
        base = view.overlay_blit_count
        panel._receiving_pending = frozenset({0})
        view.update_overlay()
        assert view.overlay_blit_count == base + 1
        base = view.overlay_blit_count
        panel._receiving_matches = (0,)
        view.update_overlay()
        assert view.overlay_blit_count == base + 1

        # Geometry/visibility invalidate the Matplotlib background even if
        # selection flags are identical. Never leave a hidden overlay stale.
        view.visibility["head"].set(False)
        view.update_visibility()
        root.update()
        assert not any(rect.get_visible() for rect in view._bay_overlays.values())
        assert view.geometry_draw_count == baseline_geometry
        view.visibility["head"].set(True)
        view.update_visibility()
        root.update()
        assert any(rect.get_visible() for rect in view._bay_overlays.values())
        assert view.geometry_draw_count == baseline_geometry
        view.draw_geometry()
        root.update()
        assert view.geometry_draw_count == baseline_geometry + 1
        assert view._bay_overlays[1].get_edgecolor() == pytest.approx(to_rgba("#facc15"))
    finally:
        root.destroy()


def _actual_receiving_warning_ports():
    from gui_modules.application.receiving_set_bay_adapter import ReceivingSetBayAdapter
    from gui_modules.application.fold_designer_composition_receiving import receiving_settings_ports
    from tests.test_issue2517_receiving_endcap_hole_context_api import _source
    snapshot, layout, _, _ = _source()
    adapter = ReceivingSetBayAdapter(layout)
    events = []
    snapshot["receiving_layout"] = deepcopy(layout)
    app = SimpleNamespace(_phase6_input_snapshot=snapshot, _scene_query_callback=None,
                          submit_update_intent=lambda *a, **kw: events.append("commit"))
    comp = SimpleNamespace(app=app, receiving_adapter=lambda ns: adapter,
                           sync_receiving_current_bay=lambda ns: events.append("sync"))
    return app, adapter, receiving_settings_ports(comp, None, 0), events

def _warning_widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _warning_widgets(child)

def test_actual_receiving_missing_editor_warning_stays_zh_tw(monkeypatch, caplog):
    from tkinter import messagebox
    from gui_modules.application.receiving_set_bay_controls import _build_receiving_settings_editor
    app, adapter, ports, events = _actual_receiving_warning_ports()
    original = deepcopy(adapter.layout)
    warnings = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **kw: warnings.append(a))
    root = tk.Tk(); root.withdraw()
    try:
        panel = _build_receiving_settings_editor(root, tk=tk, ttk=ttk, ports=ports)
        panel._receiving_kind_var.set("封頭孔"); panel._receiving_select_bay(0)
        apply = next(w for w in _warning_widgets(panel) if isinstance(w, ttk.Button) and w.cget("text") == "編輯／套用")
        apply.invoke()
        assert adapter.layout == original and app._phase6_input_snapshot["receiving_layout"] == original
        assert not events and len(warnings) == 1 and warnings[0][0] == "設定未套用"
        assert "孔位編輯器" in warnings[0][1] and "Hole Editor" not in warnings[0][1]
        assert "Hole Editor" in caplog.text
    finally:
        root.destroy()

def test_actual_receiving_bad_committed_preview_is_localized_and_cleared(monkeypatch, caplog):
    from dataclasses import replace
    from tkinter import messagebox
    from gui_modules.application.receiving_set_bay_controls import _build_receiving_settings_editor
    from gui_modules.application.receiving_settings_preview_2d import ReceivingSettingsPreview2D, refresh_committed_preview
    from tests.test_piece_level_joint_geometry import _receiving_body_part
    app, adapter, ports, events = _actual_receiving_warning_ports()
    body = _receiving_body_part()
    pieces = body.render_data.pieces
    damaged = replace(body, render_data=replace(body.render_data, pieces=(replace(pieces[0], formed_w_end=True), *pieces[1:])))
    def request(part):
        return FinalSceneViewRequest(AssemblySceneRenderData((part,)), (), (), "assembly", finished_dimensions=(800, 600, 350), thickness=2.0)
    warnings = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **kw: warnings.append(a))
    root = tk.Tk(); root.withdraw()
    try:
        panel = _build_receiving_settings_editor(root, tk=tk, ttk=ttk, ports=ports)
        view = ReceivingSettingsPreview2D(root, tk=tk, ttk=ttk, requests=(request(body),))
        assert view.tiles
        ports["subscribe"](lambda: refresh_committed_preview(view, lambda: (request(damaged),)))
        brand = next(w for w in _warning_widgets(panel) if isinstance(w, ttk.Combobox) and "士林" in w.cget("values"))
        target = next(x for x in brand.cget("values") if x != brand.get())
        brand.set(target)
        next(w for w in _warning_widgets(panel) if isinstance(w, ttk.Button) and w.cget("text") == "套用品牌").invoke()
        assert adapter.layout["sets"][0]["switch_brand"] == target
        assert app._phase6_input_snapshot["receiving_layout"] == adapter.layout and events == ["sync", "commit"]
        assert not view.requests and not view.tiles and len(warnings) == 1
        assert warnings[0][0] == "設定已提交；預覽失敗"
        for shown in (warnings[0][1], view.status.get()):
            assert "箱身" in shown and "BOX_BODY_PIECE" not in shown
        assert "BOX_BODY_PIECE_OUTSIDE_DATUM_INVALID" in caplog.text
        view.draw_geometry((request(body),))
        assert view.tiles and not view.status.get()
    finally:
        root.destroy()


def test_quantity_preview_real_brand_conflict_operator_guidance(caplog):
    from ae_engine import manufacturing_api as api
    from gui_modules.application.receiving_settings_preview_2d import receiving_settings_error_text
    from tests.test_issue1504_ac21_swt14_quantity_brand_scoping import _refs, _config
    model = api.QuantityModel()
    original = model.selected_version_id
    ref, _ = _refs()
    model.set_version_nfb_config(original, submitted=True, config=_config(ref, 0))
    model.set_version_nfb_parent_brand(original, "東元", legacy_default="士林")
    snapshot = {"model": "受電箱", "active_mode": "quantity",
                "receiving_quantity_box": {"w": 800, "h": 1600, "d": 350, "switch_brand": "士林"},
                "quantity": model.snapshot(), "nfb_config_submitted": True,
                "nfb_config": model.nfb_config_for_version(original)["nfb_config"]}
    before = deepcopy(snapshot)
    with pytest.raises(ValueError, match="NFB_QUANTITY_INHERITED_MODEL_NEEDS_RESELECTION") as caught:
        api.project_receiving_committed_csv_nfb_pair_layer_count(snapshot)
    for committed in (True, False):
        shown = receiving_settings_error_text(caught.value, committed=committed)
        assert "品牌" in shown and "重新選擇" in shown and "開關型號" in shown
        assert "NFB_QUANTITY" not in shown and "nfb:quantity" not in shown
    assert str(caught.value) in caplog.text
    assert snapshot == before


def test_quantity_preview_real_unselected_tail_hole_operator_guidance(caplog):
    from ae_engine import manufacturing_api as api
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor, Vec2
    from phase6_receiving_modes import fresh_receiving_mode
    from gui_modules.application.receiving_settings_preview_2d import receiving_settings_error_text
    source = fresh_receiving_mode("quantity", {"w": 800, "h": 1700, "d": 350})
    model = api.QuantityModel.from_payload(source["quantity"])
    first = model.selected_version_id
    second = model.add_version()
    model.set_features("tail", [CircleFeature(anchor=FeatureAnchor.PANEL_CENTER, offset=Vec2(430, 0), diameter=8)])
    model.select(first)
    source["quantity"] = model.snapshot()
    before = deepcopy(source)
    with pytest.raises(ValueError, match=second) as caught:
        api.require_valid_operator_quantity_features(source)
    for committed in (True, False):
        shown = receiving_settings_error_text(caught.value, committed=committed)
        assert "封尾" in shown and "孔型版本" in shown and "越界或失效" in shown
        assert second not in shown
    assert str(caught.value) in caplog.text
    assert source == before
