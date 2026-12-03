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


def test_saved_component_plan_uses_saved_dimensions_and_rejects_invalid_source():
    from copy import deepcopy
    _cells, values, states = _case()
    snapshot = dict(values, multi_door_enabled=True,
                    door_layout_columns=[[440., [580.]], [480., [580.]]],
                    door_layout_indicator_states=states, part_features={})
    live = dict(values, t=3., fw=35., door_gap_w=8.)
    before = deepcopy(snapshot)
    plan = api.plan_operator_multi_door_indicator_export(
        snapshot, live, model_name="金庫型",
    )
    assert len(plan) == 4
    assert all(spec.thickness == 2. for _, spec in plan)
    assert [spec.frame_width for name, spec in plan if name.startswith("indicator_door")] == [25., 25.]
    assert snapshot == before
    snapshot["t"] = True
    with pytest.raises(ValueError):
        api.plan_operator_multi_door_indicator_export(snapshot, live, model_name="金庫型")


def test_saved_component_fit_uses_saved_corner_not_live(monkeypatch):
    from ae_engine import door_operator_part_spec as owner
    _cells, values, states = _case()
    corners = ("top_left", "top_right", "bottom_left", "bottom_right")
    saved_state = {"door": {key: {"type_id": "CROSS"} for key in corners}}
    live_state = {"door": {key: {"type_id": "OVERLAY"} for key in corners}}
    snapshot = dict(values, multi_door_enabled=True,
                    door_layout_columns=[[440., [580.]], [480., [580.]]],
                    door_layout_indicator_states=states, part_features={},
                    corner_state=saved_state)
    saved_policy = api.resolve_operator_fold_designer_payload_corner_policy(
        saved_state, "door", values["fw"], family_source=snapshot, thickness=values["t"])
    live_policy = api.resolve_operator_fold_designer_payload_corner_policy(
        live_state, "door", values["fw"], family_source=snapshot, thickness=values["t"])
    assert saved_policy != live_policy
    seen = []
    original = owner._validate_door_cell_indicator_parent_fit
    def capture(*args, **kwargs):
        seen.append(kwargs["corner_policy"])
        return original(*args, **kwargs)
    monkeypatch.setattr(owner, "_validate_door_cell_indicator_parent_fit", capture)
    api.plan_operator_multi_door_indicator_export(
        snapshot, values, model_name="金庫型", corner_policy=live_policy)
    api.validate_operator_multi_door_indicator_export_fit(
        snapshot, values, model_name="金庫型", corner_policy=live_policy)
    assert seen == [saved_policy] * 4
    snapshot["corner_state"]["door"]["top_left"]["rotation_quadrants"] = True
    with pytest.raises(ValueError):
        api.plan_operator_multi_door_indicator_export(
            snapshot, values, model_name="金庫型", corner_policy=live_policy)


def test_main_engine_preflight_keeps_whole_layout_qualification():
    from copy import deepcopy

    cells, values, states = _case()
    states["1:0"] = dict(states["1:0"], mode="indicator", offset_x=1000.0)
    before = deepcopy(states)
    with pytest.raises(ValueError, match="指示燈排列超出門板範圍"):
        api.validate_operator_multi_door_indicator_export_fit(
            cells, values, model_name="金庫型", door_layout_features={},
            door_layout_indicator_states=states,
        )
    assert states == before
    assert [name for name, _ in _plan(cells, values, states, export_door=False)] == [
        "indicator_box_c1_r1.dxf",
    ]

    states["1:0"] = dict(states["1:0"], offset_x=0.0)
    api.validate_operator_multi_door_indicator_export_fit(
        cells, values, model_name="金庫型", door_layout_features={},
        door_layout_indicator_states=states,
    )


@pytest.mark.requires_tk_display
def test_main_component_export_retains_whole_layout_preflight(tmp_path, monkeypatch):
    import os

    if os.name != "nt" and not os.environ.get("DISPLAY"):
        pytest.skip("requires a live Tk display")

    import ezdxf
    from hashlib import sha256
    from tkinter import filedialog,messagebox
    from tests.test_multi_door_gui import make_app
    root,app=make_app()
    errors=[];choosers=[];callbacks=[]
    root.report_callback_exception=lambda *a:callbacks.append(a)
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **k: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **k: True)
    out=tmp_path / 'existing-output'; out.mkdir()
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **k: choosers.append(True) or str(out))
    def find_buttons(w):
      for child in w.winfo_children():
        try:
          if child.cget('text')=='輸出選取的 DXF 檔案' and hasattr(child,'invoke'): yield child
        except Exception: pass
        yield from find_buttons(child)
    try:
      app.multi_door_enabled_var.set(True)
      app.set_door_layout_columns([(440,[580]),(480,[580])])
      app.w_var.set('920');app.h_var.set('580')
      app.update_calculations(); root.update()
      assert getattr(app,'fold_designer_app',None) is None
      app.is_indicator_box_var.set(True);app.on_indicator_box_toggle();root.update()
      box=dict(mode='indicator_box',layers=1,groups=[2],offset_x=0.,offset_y=0.,is_box_dist=False)
      direct=dict(box,mode='indicator',offset_x=0.)
      app._apply_multi_door_indicator_state('0:0',box)
      app._apply_multi_door_indicator_state('1:0',direct)
      for key in ('export_z_var','export_head_var','export_tail_var','export_door_var','export_base_plate_var'):
        getattr(app,key).set(False)
      app.export_ib_var.set(True);app.export_ib_door_var.set(True)
      buttons=list(find_buttons(root)); assert len(buttons)==1,len(buttons)
      btn=buttons[0]
      btn.invoke();root.update()
      assert not errors
      expected={'indicator_box_c1_r1.dxf','indicator_door_c1_r1.dxf'}
      assert len(choosers)==1 and {f.name for f in out.iterdir()}==expected and not errors
      for f in out.iterdir():
        d=ezdxf.readfile(f)
        assert d.header['$INSUNITS']==4 and not d.audit().errors
      def fp():return {f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in out.iterdir()}
      before=fp()
      app._apply_multi_door_indicator_state('1:0',dict(direct,offset_x=1000.))
      for selected in (False,True):
        app.export_door_var.set(selected)
        btn.invoke();root.update()
        assert '指示燈排列超出門板範圍' in errors[-1][1] and len(choosers)==1 and fp()==before and not callbacks
        assert {f.name for f in out.iterdir()} == expected
    finally:root.destroy()
