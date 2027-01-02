"""#2517 Door-layout Indicator component editor uses Engine-owned physical scenes."""
from __future__ import annotations

import inspect
from copy import deepcopy
from types import SimpleNamespace

import pytest

from ae_engine import manufacturing_api
import gui


@pytest.mark.parametrize("component", ("indicator_box", "indicator_door"))
def test_door_indicator_editor_delegates_to_engine_and_retains_feature_store(monkeypatch, component):
    seen = {}
    box_scene, door_scene = object(), object()
    box_guide, door_guide = object(), object()
    box_surface, door_surface = object(), object()
    box = SimpleNamespace(surface=box_surface, width=210.0, height=180.0,
                          reference_guide=box_guide, baseline_scene=box_scene,
                          baseline_status="盒子來源")
    door = SimpleNamespace(surface=door_surface, width=120.0, height=90.0,
                           reference_guide=door_guide, baseline_scene=door_scene,
                           baseline_status="小門來源")
    monkeypatch.setattr(
        manufacturing_api, "resolve_operator_indicator_editor_components",
        lambda raw, val, *, door_features:
            seen.update({"raw": raw, "values": val, "spec_features": door_features})
            or SimpleNamespace(groups=(2, 3), components={
                "indicator_box": box, "indicator_door": door,
            }),
    )
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *args:
                        pytest.fail("unexpected GUI error: " + str(args)))
    stored_box = ["box-feature"]
    stored_door = ["door-feature"]
    class Cache:
        def invalidate(self, key):
            seen["invalidate"] = key
    host = SimpleNamespace(
        door_layout_indicator_states={"0:0": {
            "mode": "indicator_box", "layers": 2, "groups": [2, 3, 4],
            "offset_x": 0.0, "offset_y": 0.0, "is_box_dist": False,
        }},
        _door_layout_indicator_state_for_key=lambda key:
            pytest.fail("display accessor cannot repair physical manufacturing source"),
        get_float_values=lambda: {"t": 2.0},
         door_layout_indicator_box_features={"0:0": stored_box},
        door_layout_indicator_door_features={"0:0": stored_door},
        _derived_cache_owner=Cache(),
        _request_phase6_update=lambda name: seen.update({"update": name}),
        _open_unified_hole_editor=lambda *args, **kwargs:
            seen.update({"args": args, "kwargs": kwargs}),
        draw_door_layout_overview=lambda: None,
    )
    gui.Phase6ApplicationHost.open_door_indicator_component_editor(host, "0:0", component)
    part = {"indicator_box": box, "indicator_door": door}[component]
    assert seen["raw"] is host.door_layout_indicator_states["0:0"]
    assert seen["values"] == {"t": 2.0}
    assert seen["spec_features"] is stored_door
    assert seen["args"][:5] == (
        component,
        ("指示燈盒子" if component == "indicator_box" else "指示燈小門") + " [0:0]",
        part.surface, part.width, part.height,
    )
    assert seen["kwargs"]["reference_guide"] is part.reference_guide
    assert seen["kwargs"]["baseline_scene"] is part.baseline_scene
    assert seen["kwargs"]["baseline_status_text"] == part.baseline_status
    expected_store = stored_box if component == "indicator_box" else stored_door
    # Editor edits are staged, never allowed to mutate persisted feature lists
    # until sync_callback actually commits them.
    assert seen["kwargs"]["feature_list_override"] == expected_store
    assert seen["kwargs"]["feature_list_override"] is not expected_store
    seen["kwargs"]["sync_callback"]()
    assert seen["invalidate"] == "geometry" and seen["update"] == "geometry"


def test_component_editor_refuses_inactive_mode_or_unknown_component():
    calls = []
    host = SimpleNamespace(
        _door_layout_indicator_state_for_key=lambda key: {"mode": "none"},
        get_float_values=lambda: calls.append("read"),
    )
    gui.Phase6ApplicationHost.open_door_indicator_component_editor(host, "0:0", "indicator_box")
    assert not calls
    host._door_layout_indicator_state_for_key = lambda key: {"mode": "indicator_box"}
    gui.Phase6ApplicationHost.open_door_indicator_component_editor(host, "0:0", "other")
    assert not calls


def test_global_indicator_box_model_name_is_not_an_additional_manufacturing_selector():
    from ae_engine import baseline_scene_adapters
    source = inspect.getsource(baseline_scene_adapters.get_stretched_indicator_box_data)
    assert "model_name" in source
    assert "ignored" in source
    assert 'indicator_shared_baseline_part_path("盒子.dxf")' in source


def test_gui_indicator_component_geometry_has_no_low_level_manufacturing_owner():
    source = inspect.getsource(gui.Phase6ApplicationHost.open_door_indicator_component_editor)
    assert "manufacturing_api.resolve_operator_indicator_editor_components(" in source
    for token in (
        "ae.get_stretched_indicator_box_data(",
        "ae.get_stretched_door_data(",
        "build_indicator_box_result(",
        "build_door_result(",
        "build_finished_reference_guide(",
        "- 2.0 *",
    ):
        assert token not in source


@pytest.mark.parametrize("invalid", (
    {"layers": True},
    {"layers": 0},
    {"layers": 1.5},
    {"layers": 7},
    {"groups": [False, 2]},
    {"groups": [0, 2]},
    {"groups": [9, 2]},
    {"offset_x": float("nan")},
    {"offset_y": "not-a-number"},
))
def test_component_editor_rejects_unrepaired_physical_input_without_side_effects(
    monkeypatch, invalid,
):
    raw = {
        "mode": "indicator_box", "layers": 2,
        "groups": [3, 2, 2, 2, 2, 2],
        "offset_x": 0.0, "offset_y": 0.0, "is_box_dist": False,
    }
    raw.update(invalid)
    before = deepcopy(raw)
    calls = []
    def repairing_display(key):
        calls.append("display-repaired")
        raw.clear()
        raw.update({
            "mode": "indicator_box", "layers": 1, "groups": [2] * 6,
            "offset_x": 0.0, "offset_y": 0.0, "is_box_dist": False,
        })
        return raw
    monkeypatch.setattr(gui.messagebox, "showerror", lambda title, msg:
                        calls.append(("refused", title, msg)))
    host = SimpleNamespace(
        door_layout_indicator_states={"0:0": raw},
        _door_layout_indicator_state_for_key=repairing_display,
        get_float_values=lambda: calls.append("read-after-bad-source"),
        _indicator_door_part_spec=lambda *args, **kw: calls.append("part-built"),
        _open_unified_hole_editor=lambda *args, **kw: calls.append("editor-open"),
    )
    gui.Phase6ApplicationHost.open_door_indicator_component_editor(
        host, "0:0", "indicator_box",
    )
    assert raw == before
    assert len(calls) == 1 and calls[0][0] == "refused"
    assert calls[0][1] == "開孔失敗"


def test_missing_saved_cell_does_not_fabricate_an_indicator_editor(monkeypatch):
    calls = []
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *args:
                        calls.append(("error", args)))
    host = SimpleNamespace(
        door_layout_indicator_states={},
        _door_layout_indicator_state_for_key=lambda key:
            calls.append("fabricated-display-state"),
        get_float_values=lambda: calls.append("read"),
    )
    gui.Phase6ApplicationHost.open_door_indicator_component_editor(
        host, "0:0", "indicator_box",
    )
    assert calls == []
    assert host.door_layout_indicator_states == {}


def test_component_editor_source_has_no_gui_physical_group_cast():
    source = inspect.getsource(
        gui.Phase6ApplicationHost.open_door_indicator_component_editor
    )
    assert "project_operator_door_cell_indicator_manufacturing_source(" in source
    assert "_door_layout_indicator_state_for_key(key)" in source  # legacy only
    assert "max(1, min(6, int(" not in source
    assert "groups = [int(v)" not in source


@pytest.mark.parametrize("family", ("金庫型", "受電箱"))
def test_headless_operator_editor_uses_same_physical_groups_and_geometry(family):
    source = {
        "mode": "indicator_box", "layers": 2,
        "groups": [3, 2, 999], "offset_x": 1.25, "offset_y": -2.5,
        "is_box_dist": False,
    }
    values = {
        "model": family, "t": 2.0, "fw": 25.0,
        "door_gap_w": 3.5, "door_gap_h": 3.5,
    }
    before = deepcopy(source)
    result = manufacturing_api.resolve_operator_indicator_editor_components(
        source, values, door_features=(),
    )
    spec, _context = manufacturing_api.indicator_small_door_operator_spec(
        (3, 2), thickness=2.0, frame_width=25.0,
        door_gap_w=3.5, door_gap_h=3.5,
    )
    old = manufacturing_api.resolve_indicator_editor_components(
        (3, 2), thickness=2.0, door_spec=spec,
    )
    assert result.groups == (3, 2)
    for key in ("indicator_box", "indicator_door"):
        assert result.components[key].width == pytest.approx(old[key].width)
        assert result.components[key].height == pytest.approx(old[key].height)
        assert result.components[key].baseline_status == old[key].baseline_status
    assert source == before


@pytest.mark.parametrize("invalid", (
    {"layers": True}, {"layers": 7}, {"groups": [True, 2]},
    {"groups": [0, 2]}, {"offset_x": float("inf")},
    {"offset_y": "bad"}, {"is_box_dist": "bad"},
))
def test_headless_operator_editor_rejects_invalid_original_source_before_spec(invalid):
    source = {
        "mode": "indicator_box", "layers": 2,
        "groups": [3, 2, 2, 2], "offset_x": 0.0,
        "offset_y": 0.0, "is_box_dist": False,
    }
    source.update(invalid)
    before = deepcopy(source)
    with pytest.raises(ValueError):
        manufacturing_api.resolve_operator_indicator_editor_components(source, {})
    assert source == before


def test_headless_operator_editor_disabled_source_cannot_invent_a_component():
    with pytest.raises(ValueError, match="INDICATOR_COMPONENT_SOURCE_NOT_ACTIVE"):
        manufacturing_api.resolve_operator_indicator_editor_components(
            {"mode": "none", "layers": "broken", "groups": [True]},
            {},
        )


def test_both_gui_editor_entrances_have_no_group_slicing_or_secondary_spec():
    from gui_modules.application import manufacturing_adapter
    source = inspect.getsource(
        gui.Phase6ApplicationHost.open_door_indicator_component_editor
    )
    adapter = inspect.getsource(manufacturing_adapter._indicator_component_editor_contexts)
    for text in (source, adapter):
        assert "resolve_operator_indicator_editor_components(" in text
        assert '["groups"][:' not in text
        assert "_indicator_door_part_spec(" not in text


def test_main_indicator_editor_invalid_numeric_fields_use_operator_captions(monkeypatch, caplog):
    """Real Tcl input -> original Main callback -> public Engine number gate."""
    import tkinter as tk
    from tests.test_issue2517_main_gui_numeric_source_public_engine import FIELDS, _source

    interp = tk.Tcl()
    raw = _source()
    raw.update(w="800", h="1000", d="350", fw="25", t="2",
               door_gap_w="3.5", door_gap_h="3.5")
    host = object.__new__(gui.Phase6ApplicationHost)
    for field, attr in FIELDS.items():
        setattr(host, attr, tk.StringVar(master=interp, value=raw[field]))
    state = {"mode": "indicator_box", "layers": 1, "groups": [2],
             "offset_x": 0.0, "offset_y": 0.0, "is_box_dist": False}
    host.door_layout_indicator_states = {"0:0": deepcopy(state)}
    host.door_layout_indicator_box_features = {"0:0": []}
    host.door_layout_indicator_door_features = {"0:0": []}
    errors = []
    editors = []
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *args: errors.append(args))
    host._open_unified_hole_editor = lambda *a, **kw: editors.append((a, kw))
    captions = {
        "door_gap_w": "門間隙W", "door_gap_h": "門間隙H",
        "zl1": "箱身 zl1", "zl2": "箱身 zl2",
        "zr1": "箱身 zr1", "zr2": "箱身 zr2", "z_comp": "箱身補償",
        "yl1": "封頭尾 yl1", "yr1": "封頭尾 yr1",
        "ytop1": "封頭尾 y上1", "ybottom1": "封頭尾 y下1",
        "door_fold_l": "門左折", "door_fold_r": "門右折",
        "door_fold_t": "門上折", "door_fold_b": "門下折",
        "base_plate_shrink_top": "底板上縮",
        "base_plate_shrink_bottom": "底板下縮",
        "base_plate_shrink_left": "底板左縮",
        "base_plate_shrink_right": "底板右縮", "base_plate_bend": "底板折邊",
    }
    for field, caption in captions.items():
        var = getattr(host, FIELDS[field])
        var.set("not-a-number")
        host.open_door_indicator_component_editor("0:0", "indicator_box")
        assert errors[-1] == ("開孔失敗", f"請輸入有效的數字格式：{caption}")
        assert f"Invalid operator numeric field: {field}" in caplog.text
        assert var.get() == "not-a-number"
        assert not editors
        var.set(raw[field])
    assert len(errors) == len(captions)
    assert host.door_layout_indicator_states == {"0:0": state}
    assert host.door_layout_indicator_box_features == {"0:0": []}
    assert host.door_layout_indicator_door_features == {"0:0": []}
    # Valid physical geometry still uses the exact same Main/Engine path.
    host.open_door_indicator_component_editor("0:0", "indicator_box")
    assert len(editors) == 1 and len(errors) == len(captions)
    direct = manufacturing_api.resolve_operator_indicator_editor_components(
        state, host.get_float_values(), door_features=(),
    ).components["indicator_box"]
    assert editors[0][0][3:5] == (direct.width, direct.height)
