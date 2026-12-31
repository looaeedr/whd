"""R5 #93: existing Hole Editor controls and public Engine reject NaN/Inf.

GUI forwards original input, whereas the canonical Engine validates physical
pitch before it can return any finished-face hole preview. No DXF claim.
"""
from types import SimpleNamespace

import pytest

from gui_modules.editors.hole_editor import HoleEditorReferenceActions
from gui_modules.editors.hole_editor_round_settings import _RoundHoleSettingsDialog
from ae_engine import manufacturing_api
from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor, feature_surface_from_rect
from ae_engine.sheetmetal_geometry import Vec2


class _Variable:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def _reference_actions(raw):
    """Create real controller without a Tk window or a live file."""
    calls = []
    old = object()
    control = object.__new__(HoleEditorReferenceActions)
    control.suppress_entry_events = [False]
    control.context_provider = lambda: {
        "feature_list": [old], "surface": "test",
        "width": 800., "height": 1100.,
    }
    control.hole_session = SimpleNamespace(selected_index=0)
    control.reference_variables = {("x", "edge"): _Variable(raw)}
    control.show_format_error = lambda: calls.append("error")
    control.refresh_reference_fields = lambda: calls.append("refresh")
    control.feature_reference_anchor = lambda _feature: "center"
    control.active_reference_guide = lambda: None

    def unchanged_move(*args, **kwargs):
        calls.append(("move", kwargs["value"]))
        return old

    control.move_feature_by_reference_distance = unchanged_move
    return control, calls


@pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "Infinity", "1e999"])
@pytest.mark.parametrize("show_errors", [False, True])
def test_r5_93_reference_edit_rejects_nonfinite_before_geometry_mutation(raw, show_errors):
    actions, calls = _reference_actions(raw)
    actions.apply_reference_value("x", "edge", show_errors=show_errors)
    assert calls == (["error", "refresh"] if show_errors else [])


def test_r5_93_reference_finite_distance_keeps_existing_movement_path():
    actions, calls = _reference_actions("12.5")
    actions.apply_reference_value("x", "edge", show_errors=True)
    assert calls == [("move", 12.5), "refresh"]


def _round_dialog(*, center="25", gap="15", driver="center"):
    dialog = object.__new__(_RoundHoleSettingsDialog)
    dialog.sync_guard = False
    dialog.round_center = _Variable(center)
    dialog.round_gap = _Variable(gap)
    dialog.round_driver = _Variable(driver)
    dialog.selected_feature = SimpleNamespace(diameter=10.)
    return dialog


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "1e999"])
def test_r5_93_center_sync_keeps_previous_gap_on_nonfinite_input(raw):
    dialog = _round_dialog(center=raw, gap="unchanged", driver="gap")
    dialog._sync_from_center()
    assert dialog.round_gap.get() == "unchanged"
    assert dialog.round_driver.get() == "gap"
    assert dialog.sync_guard is False


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "1e999"])
def test_r5_93_gap_sync_keeps_previous_center_on_nonfinite_input(raw):
    dialog = _round_dialog(center="unchanged", gap=raw, driver="center")
    dialog._sync_from_gap()
    assert dialog.round_center.get() == "unchanged"
    assert dialog.round_driver.get() == "center"
    assert dialog.sync_guard is False


@pytest.mark.parametrize("driver", ["center", "gap"])
@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "1e999"])
def test_r5_93_round_commit_rejects_nonfinite_without_preview(driver, raw):
    dialog = _round_dialog(center=raw if driver == "center" else "25",
                           gap=raw if driver == "gap" else "15",
                           driver=driver)
    # The UI no longer hides raw invalid source behind a separate float rule.
    assert dialog._driver_value() == raw
    seed = CircleFeature(
        diameter=10.0, anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,
        offset=Vec2(20.0, 40.0),
    )
    features = [seed]
    surface = feature_surface_from_rect("door", Vec2(0, 0), Vec2(120, 80))
    with pytest.raises(ValueError, match="finite"):
        manufacturing_api.plan_operator_round_hole_preview(
            features, 0, surface, width=120.0, height=80.0,
            direction="right", driver=driver, value=dialog._driver_value(),
        )
    assert features == [seed]


def test_r5_93_round_valid_center_and_zero_gap_remain_allowed():
    dialog = _round_dialog(center="25", gap="15", driver="center")
    assert dialog._driver_value() == "25"
    dialog._sync_from_center()
    assert float(dialog.round_gap.get()) == pytest.approx(15.)
    dialog.round_gap.set("0")
    dialog._sync_from_gap()
    assert dialog.round_driver.get() == "gap"
    assert float(dialog.round_center.get()) == pytest.approx(10.)
    assert dialog._driver_value() == "0"
    seed = CircleFeature(
        diameter=10.0, anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,
        offset=Vec2(20.0, 40.0),
    )
    surface = feature_surface_from_rect("door", Vec2(0, 0), Vec2(120, 80))
    assert manufacturing_api.plan_operator_round_hole_preview(
        [seed], 0, surface, width=120.0, height=80.0,
        direction="right", driver="gap", value=dialog._driver_value(),
    ).generated_count > 1


@pytest.mark.parametrize("raw", ["0", "-1", "-50"])
def test_r5_93_nonpositive_center_edit_does_not_reselect_or_change_gap(raw):
    dialog = _round_dialog(center=raw, gap="unchanged", driver="gap")
    dialog._sync_from_center()
    assert dialog.round_gap.get() == "unchanged"
    assert dialog.round_driver.get() == "gap"
    assert dialog.sync_guard is False


@pytest.mark.parametrize("raw", ["-1", "-50"])
def test_r5_93_negative_gap_edit_does_not_reselect_or_change_center(raw):
    dialog = _round_dialog(center="unchanged", gap=raw, driver="center")
    dialog._sync_from_gap()
    assert dialog.round_center.get() == "unchanged"
    assert dialog.round_driver.get() == "center"
    assert dialog.sync_guard is False


@pytest.mark.parametrize("driver,raw,expected", (
    ("center", "nan", "孔心距必須為正有限數值"),
    ("center", "0", "孔心距必須為正有限數值"),
    ("gap", "invalid", "孔間距必須為有限數值且不得小於 0"),
    ("gap", "-1", "孔間距不得小於 0"),
))
def test_round_pattern_real_tcl_refusal_is_chinese_and_preserves_original_dxf(
    driver, raw, expected, tmp_path, monkeypatch, caplog,
):
    import tkinter as tk
    from pathlib import Path
    import ezdxf
    from ae_engine.contracts import DoorPartSpec, ManufacturingContext
    from gui_modules.editors import hole_editor_round_settings as view
    from phase6_hole_editor_session import Phase6HoleEditorSession, HoleEditorAction
    from tests.test_issue2517_hole_editor_operator_surfaces_engine_api import values
    v = values()
    surface = manufacturing_api.project_operator_hole_editor_door(
        v, material_frame_width=25.0, baseline_model="",
    )
    seed = CircleFeature(diameter=10., anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,
                         offset=Vec2(100.,100.))
    features = [seed]
    session = Phase6HoleEditorSession("door", features)
    session.execute(HoleEditorAction.select(0))
    previous = session.snapshot()
    spec = DoorPartSpec(width=v['w'], height=v['h'], thickness=v['t'], frame_width=v['fw'],
                        model_name="金庫型", gap_w=v['door_gap_w'], gap_h=v['door_gap_h'],
                        fold_left=v['door_fold_l'], fold_right=v['door_fold_r'],
                        fold_top=v['door_fold_t'], fold_bottom=v['door_fold_b'],
                        features=tuple(features), feature_space="finished_face")
    ctx = ManufacturingContext(resource_root=Path(__file__).resolve().parents[1], draw_stock=False)
    render = manufacturing_api.build_operator_part_render_data(spec, ctx)
    target = tmp_path / "original-door.dxf"
    manufacturing_api.save_part_render_data_dxf(render, target, verify_reopen=True)
    doc = ezdxf.readfile(target)
    assert doc.units == 4 and not doc.audit().errors
    assert manufacturing_api.verify_saved_part_render_data_dxf(render, target).ok
    original = target.read_bytes(), target.stat().st_mtime_ns
    tcl = tk.Tcl()
    dialog = view._RoundHoleSettingsDialog.__new__(view._RoundHoleSettingsDialog)
    dialog.seed_snapshot = list(features)
    dialog.idx, dialog.surface = 0, surface.surface
    dialog.width, dialog.height = surface.width, surface.height
    dialog.hole_session = session
    dialog.round_direction = tk.StringVar(tcl, value="向右")
    dialog.direction_map = {"向右":"right"}
    dialog.round_driver = tk.StringVar(tcl, value=driver)
    dialog.round_center = tk.StringVar(tcl, value=raw if driver=="center" else "25")
    dialog.round_gap = tk.StringVar(tcl, value=raw if driver=="gap" else "15")
    dialog.round_alignment = tk.StringVar(tcl, value="center")
    dialog.neighbor_index = None
    dialog.status_var = tk.StringVar(tcl, value="未預覽")
    dialog.dialog = None
    dialog._refresh_all = lambda: pytest.fail("拒絕前不得刷新或預覽")
    shown = []
    monkeypatch.setattr(view.messagebox, "showerror", lambda title, msg, **kw: shown.append((title,msg)))
    with pytest.raises(ValueError) as physical:
        manufacturing_api.plan_operator_round_hole_preview(
            features, 0, surface.surface, width=surface.width, height=surface.height,
            direction="right", driver=driver, value=raw,
        )
    dialog._apply_pattern()
    assert session.snapshot() == previous and features == [seed]
    assert dialog.status_var.get() == "未預覽"
    assert len(shown) == 1 and expected in shown[0][1]
    assert "請" in shown[0][1]
    assert "round-hole pitch" not in shown[0][1]
    assert str(physical.value) in caplog.text
    assert (target.read_bytes(),target.stat().st_mtime_ns)==original
    assert not ezdxf.readfile(target).audit().errors


@pytest.mark.parametrize("field,raw,label,expected", (
    ("diameter", "nan", "＋ 自訂圓孔", "孔徑"),
    ("width", "0", "＋ 自訂方孔", "方孔寬度"),
    ("height", "invalid", "＋ 自訂方孔", "方孔高度"),
    ("rotation", "45°", "＋ 自訂方孔", "旋轉角度"),
))
def test_hole_factory_real_tcl_refusal_keeps_existing_door_dxf(
    field, raw, label, expected, tmp_path, caplog,
):
    import tkinter as tk
    from pathlib import Path
    import ezdxf
    from ae_engine.contracts import DoorPartSpec, ManufacturingContext
    from gui_modules.editors.hole_editor import HoleEditorFeatureFactory
    from phase6_hole_editor_session import Phase6HoleEditorSession, HoleEditorAction
    from tests.test_issue2517_hole_editor_operator_surfaces_engine_api import values

    v = values()
    surface = manufacturing_api.project_operator_hole_editor_door(
        v, material_frame_width=25.0, baseline_model="",
    )
    seed = CircleFeature(diameter=10., anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,
                         offset=Vec2(100., 100.))
    rows = [seed]
    session = Phase6HoleEditorSession("door", rows)
    session.execute(HoleEditorAction.select(0))
    before = session.snapshot()
    spec = DoorPartSpec(width=v["w"], height=v["h"], thickness=v["t"], frame_width=v["fw"],
                        model_name="金庫型", gap_w=v["door_gap_w"], gap_h=v["door_gap_h"],
                        fold_left=v["door_fold_l"], fold_right=v["door_fold_r"],
                        fold_top=v["door_fold_t"], fold_bottom=v["door_fold_b"],
                        features=tuple(rows), feature_space="finished_face")
    ctx = ManufacturingContext(resource_root=Path(__file__).resolve().parents[1], draw_stock=False)
    render = manufacturing_api.build_operator_part_render_data(spec, ctx)
    target = tmp_path / "original-door.dxf"
    manufacturing_api.save_part_render_data_dxf(render, target, verify_reopen=True)
    original = target.read_bytes(), target.stat().st_mtime_ns
    assert ezdxf.readfile(target).units == 4
    assert manufacturing_api.verify_saved_part_render_data_dxf(render, target).ok
    tcl = tk.Tcl()
    normal = {"diameter": "12", "width": "20", "height": "15", "rotation": "90°"}
    controls = {k: tk.StringVar(tcl, value=raw if k == field else val)
                for k, val in normal.items()}
    shown = []
    factory = HoleEditorFeatureFactory(
        selected_catalog_text=tk.StringVar(tcl, value=label), rotation_var=controls["rotation"],
        diameter_var=controls["diameter"], width_var=controls["width"],
        height_var=controls["height"], blind_var=tk.BooleanVar(tcl, value=False),
        context_provider=lambda: {"width": surface.width, "height": surface.height},
        catalog_by_label={},
        custom_circle_definition=manufacturing_api.operator_custom_circle_definition,
        custom_rectangle_definition=manufacturing_api.operator_custom_rectangle_definition,
        feature_from_definition=manufacturing_api.operator_hole_feature_from_definition,
        feature_with_reference_anchor=manufacturing_api.operator_hole_feature_with_reference_anchor,
        center_anchor=FeatureAnchor.ABSOLUTE_FINISHED_FACE,
        show_error=lambda title, message: shown.append((title, message)),
    )
    with pytest.raises(ValueError) as rejected:
        if field == "rotation":
            manufacturing_api.operator_hole_rotation_from_control(raw)
        elif field == "diameter":
            manufacturing_api.operator_custom_circle_definition(raw)
        else:
            manufacturing_api.operator_custom_rectangle_definition(
                controls["width"].get(), controls["height"].get(),
            )
    assert factory.make_feature(Vec2(200., 200.)) is None
    assert len(shown) == 1 and shown[0][0] == "開孔錯誤"
    assert expected in shown[0][1] and "請" in shown[0][1]
    assert str(rejected.value) not in shown[0][1]
    assert str(rejected.value) in caplog.text
    assert session.snapshot() == before and rows == [seed]
    assert (target.read_bytes(), target.stat().st_mtime_ns) == original
    assert not ezdxf.readfile(target).audit().errors
    controls[field].set(normal[field])
    made = factory.make_feature(Vec2(200., 200.))
    definition = (manufacturing_api.operator_custom_circle_definition("12") if field == "diameter"
                  else manufacturing_api.operator_custom_rectangle_definition("20", "15"))
    expected_feature = manufacturing_api.operator_hole_feature_from_definition(
        definition, Vec2(200., 200.), surface.width, surface.height, rotation_deg=90,
    )
    assert made == manufacturing_api.operator_hole_feature_with_reference_anchor(
        expected_feature, FeatureAnchor.ABSOLUTE_FINISHED_FACE,
    )
    assert len(shown) == 1 and session.snapshot() == before
