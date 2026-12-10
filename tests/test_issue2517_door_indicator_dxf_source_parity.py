# -*- coding: utf-8 -*-
"""#2517: headless Door DXF and live preview use the same Engine indicator source."""
from types import SimpleNamespace

import pytest

from ae_engine import manufacturing_api
from gui_modules.application.render_snapshots import single_door_render_snapshot
from gui_modules.project import export_actions as export


class Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


def _host(*, box=False, door=False, box_layers="1", box_groups=("2",),
          door_layers="1", door_groups=("3",)):
    called = []
    def spec(values, **kwargs):
        called.append(("door_spec", kwargs))
        return "door-spec"
    def exported(spec, path, context):
        called.append(("export", spec))
    host = SimpleNamespace(
        is_indicator_box_var=Var(box),
        is_door_indicator_var=Var(door),
        multi_door_enabled_var=Var(False),
        indicator_l_var=Var(box_layers),
        indicator_layer_g_vars=tuple(Var(x) for x in box_groups),
        door_indicator_l_var=Var(door_layers),
        door_indicator_layer_g_vars=tuple(Var(x) for x in door_groups),
        _manufacturing_context=lambda *, draw_stock: "context",
        _single_door_part_spec=spec,
        _base_plate_part_spec=lambda values: "base-spec",
        _indicator_box_part_spec=lambda values, groups, *, features:
            called.append(("indicator_spec", groups)) or "indicator-box-spec",
        _indicator_door_part_spec=lambda values, groups, *, features:
            called.append(("small_door_spec", groups)) or "indicator-door-spec",
        _export_authoritative_part=exported,
        surface_features={"indicator_box": [], "indicator_door": []},
    )
    return host, called


def _flags(*selected):
    return {
        key: key in selected for key in (
            "box_body", "head", "tail", "door", "base_plate",
            "indicator_box", "indicator_door",
        )
    }


@pytest.mark.parametrize("which,kwargs", [
    ("box", dict(box=True, box_groups=("invalid",))),
    ("box", dict(box=True, box_layers="2", box_groups=("2",))),
    ("box", dict(box=True, box_groups=(0,))),
    ("door", dict(door=True, door_groups=("invalid",))),
    ("door", dict(door=True, door_layers="2", door_groups=("3",))),
    ("door", dict(door=True, door_groups=(True,))),
])
def test_bad_enabled_indicator_never_exports_door_without_holes(tmp_path, which, kwargs):
    host, called = _host(**kwargs)
    names, errors = export._export_selected_parts(
        host, str(tmp_path), {"t": 2.0}, _flags("door"), False,
    )
    assert names == []
    assert len(errors) == 1
    assert "door_unfold.dxf" in errors[0] and "層數／組數無效" in errors[0]
    assert called == []


def test_failed_engine_opening_is_not_substituted_with_no_opening(monkeypatch, tmp_path):
    host, called = _host(box=True)
    monkeypatch.setattr(manufacturing_api, "indicator_box_opening_size",
                        lambda *a, **kw: (_ for _ in ()).throw(ValueError("opening rejected")))
    names, errors = export._export_selected_parts(
        host, str(tmp_path), {"t": 2.0}, _flags("door"), False,
    )
    assert names == [] and "opening rejected" in errors[0]
    assert called == []


def test_valid_export_uses_exact_preview_normalized_groups(monkeypatch, tmp_path):
    host, called = _host(box=True, door=True, box_groups=("02",),
                         door_layers="2", door_groups=("3", "2"))
    opening_calls = []
    def opening(groups, *, thickness):
        opening_calls.append((groups, thickness))
        return (81.0, 42.0)
    monkeypatch.setattr(manufacturing_api, "indicator_box_opening_size", opening)
    names, errors = export._export_selected_parts(
        host, str(tmp_path), {"t": 2.0}, _flags("door"), False,
    )
    assert names == ["door_unfold.dxf"] and errors == []
    assert opening_calls == [((2,), 2.0)]
    assert called == [
        ("door_spec", {"indicator_hole": (81.0, 42.0),
                       "door_indicator": (3, 2)}),
        ("export", "door-spec"),
    ]


def test_disabled_invalid_controls_do_not_affect_plain_door(tmp_path):
    host, called = _host(box_layers="bad", door_layers="bad")
    names, errors = export._export_selected_parts(
        host, str(tmp_path), {"t": 2.0}, _flags("door"), False,
    )
    assert names == ["door_unfold.dxf"] and errors == []
    assert called[0] == ("door_spec", {
        "indicator_hole": None, "door_indicator": None,
    })


@pytest.mark.parametrize("selected", ["indicator_box", "indicator_door"])
def test_independent_indicator_dxf_refuses_invalid_groups(tmp_path, selected):
    host, called = _host(box_layers="1", box_groups=("0",))
    names, errors = export._export_selected_parts(
        host, str(tmp_path), {"t": 2.0}, _flags(selected), False,
    )
    assert names == [] and len(errors) == 1
    assert selected + ".dxf" in errors[0]
    assert "層數／組數無效" in errors[0]
    assert called == []


def test_other_selected_part_keeps_own_error_boundary(tmp_path):
    host, called = _host(door=True, door_groups=("bad",))
    names, errors = export._export_selected_parts(
        host, str(tmp_path), {"t": 2.0}, _flags("door", "base_plate"), False,
    )
    assert names == ["base_plate.dxf"]
    assert len(errors) == 1 and "door_unfold.dxf" in errors[0]
    assert called == [("export", "base-spec")]


def test_door_preview_and_export_reject_same_invalid_mode_before_reading_groups(tmp_path):
    host, called = _host(box=True, door="malformed", box_groups=("invalid",))
    for name, value in {
        "w": 600, "h": 800, "t": 2, "fw_z": 28,
        "door_gap_w": 0, "door_gap_h": 0,
        "door_fold_l": 14, "door_fold_r": 14, "door_fold_t": 14, "door_fold_b": 14,
    }.items():
        setattr(host, name + "_var", Var(value))
    with pytest.raises(ValueError) as no_preview:
        single_door_render_snapshot(host)
    names, errors = export._export_selected_parts(
        host, str(tmp_path), {"t": 2.0}, _flags("door"), False,
    )
    assert not names and not list(tmp_path.glob("*.dxf"))
    assert errors == [f"door_unfold.dxf: {no_preview.value}"]
    assert not called


@pytest.mark.parametrize("box,direct", [(True, False), (False, True), (True, True)])
def test_live_door_preview_and_legacy_export_share_real_cutting(tmp_path, monkeypatch, box, direct):
    import ezdxf
    from ae_engine.contracts import ManufacturingContext

    host, _ = _host(box=box, door=direct)
    for name, value in {
        "w": 900, "h": 1000, "t": 2, "fw_z": 25,
        "door_gap_w": 3.5, "door_gap_h": 3.5,
        "door_fold_l": 15, "door_fold_r": 15, "door_fold_t": 15, "door_fold_b": 15,
    }.items():
        setattr(host, name + "_var", Var(value))
    host.door_indicator_offset_x, host.door_indicator_offset_y = 40, -180
    host._manufacturing_context = lambda **_: ManufacturingContext()
    host._authoritative_render_data = manufacturing_api.build_operator_part_render_data
    host._single_door_part_spec = lambda values, **inputs: (
        manufacturing_api.build_door_operator_part_spec(
            values, model_name="金庫型", door_indicator_offset=(40, -180), **inputs,
        )
    )
    exports = []

    def save(spec, path, context):
        render = manufacturing_api.build_operator_part_render_data(spec, context)
        exports.append(render)
        return manufacturing_api.save_part_render_data_dxf(render, path, verify_reopen=True)

    authority_calls = []
    original_project = manufacturing_api.project_operator_single_door_indicator_inputs

    def observe_shared_engine(mode, **inputs):
        result = original_project(mode, **inputs)
        authority_calls.append((mode, inputs, result))
        return result

    monkeypatch.setattr(manufacturing_api, "project_operator_single_door_indicator_inputs", observe_shared_engine)
    host._export_authoritative_part = save
    preview = single_door_render_snapshot(host)
    names, errors = export._export_selected_parts(
        host, str(tmp_path), preview["door_val"], _flags("door"), False,
    )
    assert not errors and names == ["door_unfold.dxf"]
    assert len(exports) == 1
    assert len(authority_calls) == 2 and authority_calls[0] == authority_calls[1]
    rendered = preview["render_data"]
    assert rendered.material.equals(exports[0].material)
    assert rendered.scene.primitives == exports[0].scene.primitives
    doc = ezdxf.readfile(tmp_path / names[0])
    assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors


def test_shared_single_door_indicator_inputs_have_a_headless_engine_entry():
    project = manufacturing_api.project_operator_single_door_indicator_inputs
    wanted_hole = manufacturing_api.indicator_box_opening_size((2,), thickness=2.0)
    assert project('both', thickness=2.0, box_groups=('02',), direct_groups=('3', '2')) == (
        wanted_hole, (3, 2),
    )
    assert project('none', thickness=2.0, box_groups=(0,), direct_groups=('bad',)) == (None, None)
    with pytest.raises(ValueError):
        project('indicator', thickness=2.0, direct_groups=('bad',))
    with pytest.raises(ValueError):
        project('indicator_box', thickness=2.0, box_groups=())
    with pytest.raises(ValueError, match='DOOR_OPERATOR_INDICATOR_MODE_INVALID'):
        project('unknown', thickness=2.0, box_groups=(2,))
