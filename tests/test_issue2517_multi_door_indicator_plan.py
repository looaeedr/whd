"""Indicator child rows are tied to the actual saved source cell."""
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.contracts import ManufacturingContext
from ae_engine.sheetmetal_part_adapters import DoorFrameEdges, DoorLayoutCell

def _case():
    cells = (DoorLayoutCell(0, 0, 440., 530., DoorFrameEdges()),
             DoorLayoutCell(1, 0, 480., 580., DoorFrameEdges()))
    values = dict(model="金庫型", w=920., h=580., d=350., t=2., fw=25.,
                  door_gap_w=3., door_gap_h=3., door_fold_l=15.,
                  door_fold_r=15., door_fold_t=15., door_fold_b=15.)
    row = dict(mode="indicator_box", layers=1, groups=[2],
               offset_x=0., offset_y=0., is_box_dist=False)
    states = {"0:0": row, "1:0": dict(row, groups=[3])}
    return cells, values, states

def _plan(cells, values, states, **selection):
    return api.plan_operator_multi_door_indicator_export(
        cells, values, model_name="金庫型", door_layout_features={},
        door_layout_indicator_states=states, indicator_box_features={},
        indicator_door_features={}, **selection,
    )

def test_saved_groups_stay_bound_to_their_component_dxf(tmp_path):
    import ezdxf
    cells, values, states = _case()
    plan = _plan(cells, values, states, export_door=False)
    assert tuple(name for name, _ in plan) == (
        "indicator_box_c1_r1.dxf", "indicator_box_c2_r1.dxf",
    )
    assert [spec.layer_groups for _, spec in plan] == [(2,), (3,)]
    context = ManufacturingContext()
    materials = []
    for name, spec in plan:
        render = api.build_part_render_data(spec, context)
        saved = api.save_part_render_data_dxf(render, tmp_path / name,
                                              verify_reopen=True)
        dxf = ezdxf.readfile(saved)
        assert dxf.units == 4 and not dxf.audit().errors
        assert api.verify_saved_part_render_data_dxf(render, saved).ok
        materials.append(render.material)
    assert not materials[0].equals(materials[1])

def test_later_invalid_source_is_not_repaired_or_returned_as_partial_plan():
    cells, values, states = _case()
    states["1:0"] = dict(states["1:0"], groups=[True])
    with pytest.raises(ValueError):
        _plan(cells, values, states, export_door=False)

def test_duplicate_physical_cell_rejected():
    cells, values, states = _case()
    with pytest.raises(ValueError, match="DOOR_LAYOUT_EXPORT_DUPLICATE_CELL"):
        _plan((cells[0], cells[0]), values, states)
