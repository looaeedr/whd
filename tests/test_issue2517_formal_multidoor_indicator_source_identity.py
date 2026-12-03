"""Formal Phase6 Door projection and Engine planning share cell identity."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.contracts import ManufacturingContext
from ae_engine.sheetmetal_part_adapters import DoorFrameEdges, DoorLayoutCell
from gui_modules.application.fold_designer_manufacturing_projection import (
    _door_part_spec_from_payload_context,
)


def _inputs():
    cells = (
        DoorLayoutCell(0, 0, 480.0, 550.0, DoorFrameEdges()),
        DoorLayoutCell(1, 0, 490.0, 560.0, DoorFrameEdges()),
    )
    values = {
        "w": 970.0, "h": 1110.0, "d": 350.0, "t": 2.0, "fw": 25.0,
        "door_gap_w": 3.5, "door_gap_h": 3.5,
        "door_fold_l": 12.0, "door_fold_r": 12.0,
        "door_fold_t": 12.0, "door_fold_b": 12.0,
    }
    states = {
        "0:0": {
            "mode": "indicator_box", "layers": 1, "groups": [2],
            "offset_x": 0.0, "offset_y": 0.0, "is_box_dist": False,
        },
        "1:0": {
            "mode": "indicator", "layers": 1, "groups": [3],
            "offset_x": 8.0, "offset_y": -6.0, "is_box_dist": False,
        },
    }
    return cells, values, states


def _phase6_specs(cells, values, states, *, host_states=None):
    host = SimpleNamespace(
        door_layout_indicator_states=(states if host_states is None else host_states),
        _door_part_spec_from_values=api.build_door_operator_part_spec,
    )
    data = {**values, "model": "金庫型", "door_layout_indicator_states": states}
    return tuple(
        _door_part_spec_from_payload_context(
            host, data, cell.start_width, cell.start_height, values["t"],
            values["fw"], "金庫型", False, (), None, cell,
        )
        for cell in cells
    )


def test_formal_phase6_projection_matches_engine_plan_and_cell_dxf_sources(tmp_path):
    cells, values, states = _inputs()
    before = deepcopy(states)
    planned = api.plan_operator_multi_door_layout_export(
        cells, values, model_name="金庫型", door_layout_features={},
        door_layout_indicator_states=states,
    )
    phase6_specs = _phase6_specs(cells, values, states)

    assert tuple(name for name, _spec in planned) == (
        "door_c1_r1.dxf", "door_c2_r1.dxf",
    )
    assert tuple(spec for _name, spec in planned) == phase6_specs
    assert phase6_specs[0].indicator_hole is not None
    assert phase6_specs[0].door_indicator is None
    assert phase6_specs[1].indicator_hole is None
    assert phase6_specs[1].door_indicator == (3,)
    assert phase6_specs[1].door_indicator_offset == (8.0, -6.0)
    assert states == before

    context = ManufacturingContext(resource_root=Path(__file__).resolve().parents[1])
    for filename, spec in planned:
        render = api.build_part_render_data(spec, context)
        saved = api.save_part_render_data_dxf(
            render, tmp_path / filename, verify_reopen=True,
        )
        drawing = ezdxf.readfile(saved)
        assert drawing.units == 4 and not drawing.audit().errors
        assert api.verify_saved_part_render_data_dxf(render, saved).ok
        assert any(entity.dxf.layer == "CUTTING" for entity in drawing.modelspace())

    first = (tmp_path / "door_c1_r1.dxf").read_bytes()
    second = (tmp_path / "door_c2_r1.dxf").read_bytes()
    assert first != second


def test_engine_plan_and_phase6_projection_resolve_legacy_tuple_cell_keys():
    cells, values, canonical = _inputs()
    legacy = {
        (0, 0): canonical["0:0"],
        (1, 0): canonical["1:0"],
    }
    before = deepcopy(legacy)
    planned = api.plan_operator_multi_door_layout_export(
        cells, values, model_name="金庫型", door_layout_features={},
        door_layout_indicator_states=legacy,
    )
    phase6_specs = _phase6_specs(cells, values, legacy)
    assert tuple(spec for _name, spec in planned) == phase6_specs
    assert phase6_specs[0].indicator_hole is not None
    assert phase6_specs[1].door_indicator == (3,)
    assert legacy == before


def test_missing_phase6_saved_inventory_does_not_borrow_main_editor_state():
    cells, values, states = _inputs()
    stale_main_editor = deepcopy(states)
    host = SimpleNamespace(
        door_layout_indicator_states=stale_main_editor,
        _door_part_spec_from_values=api.build_door_operator_part_spec,
    )
    data = {**values, "model": "金庫型"}
    cell = cells[0]

    spec = _door_part_spec_from_payload_context(
        host, data, cell.start_width, cell.start_height, values["t"],
        values["fw"], "金庫型", False, (), None, cell,
    )
    planned = api.plan_operator_multi_door_layout_export(
        cells[:1], values, model_name="金庫型", door_layout_features={},
        door_layout_indicator_states={},
    )[0][1]

    assert spec == planned
    assert spec.indicator_hole is None
    assert spec.door_indicator is None
    assert host.door_layout_indicator_states == stale_main_editor


def test_bad_saved_inventory_fails_before_phase6_part_spec_adapter():
    cells, values, _states = _inputs()
    calls = []

    def part_spec(values, **kwargs):
        calls.append((values, kwargs))
        return api.build_door_operator_part_spec(values, **kwargs)

    host = SimpleNamespace(door_layout_indicator_states={}, _door_part_spec_from_values=part_spec)
    data = {**values, "model": "金庫型", "door_layout_indicator_states": False}
    cell = cells[0]
    with pytest.raises(ValueError, match="門格指示燈來源必須是有效對照表"):
        _door_part_spec_from_payload_context(
            host, data, cell.start_width, cell.start_height, values["t"],
            values["fw"], "金庫型", False, (), None, cell,
        )
    assert calls == []
