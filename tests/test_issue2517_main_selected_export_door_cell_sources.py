"""Main's selected Phase6 route uses the saved per-cell Engine projection."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import ezdxf

import gui
from ae_engine import manufacturing_api as api
from ae_engine.contracts import (
    ManufacturingContext, ResolvedManufacturingGeometry,
    ResolvedManufacturingPart,
)
from ae_engine.sheetmetal_part_adapters import DoorFrameEdges, DoorLayoutCell
from gui_modules.application.fold_designer_manufacturing_projection import (
    _door_part_spec_from_payload_context,
)
from gui_modules.project import export_actions


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


def _main_with_phase6_route():
    """Use the production Main method with a controlled Phase6 geometry callback."""
    values = {
        "w": 970.0, "h": 1110.0, "d": 350.0, "t": 2.0, "fw": 25.0,
        "door_gap_w": 3.5, "door_gap_h": 3.5,
        "door_fold_l": 12.0, "door_fold_r": 12.0,
        "door_fold_t": 12.0, "door_fold_b": 12.0,
    }
    cells = (
        DoorLayoutCell(0, 0, 480.0, 550.0, DoorFrameEdges()),
        DoorLayoutCell(1, 0, 490.0, 560.0, DoorFrameEdges()),
    )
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
    snapshot = {
        **values, "model": "金庫型", "active_mode": "quantity",
        "existing_parts": ["box_body", "door"],
        "multi_door_enabled": True,
        "door_layout_columns": [[480.0, [550.0]], [490.0, [560.0]]],
        "door_layout_indicator_states": deepcopy(states),
    }
    main = object.__new__(gui.BoxCalculatorGUI)
    main._door_part_spec_from_values = api.build_door_operator_part_spec
    main._phase6_input_snapshot = snapshot

    def resolve_phase6_geometry():
        parts = []
        context = ManufacturingContext(
            resource_root=Path(__file__).resolve().parents[1],
        )
        data = main.fold_designer_app._phase6_input_snapshot
        for cell in cells:
            spec = _door_part_spec_from_payload_context(
                main, data, cell.start_width, cell.start_height,
                values["t"], values["fw"], "金庫型", False, (), None, cell,
            )
            render = api.build_part_render_data(spec, context)
            key = api.door_layout_export_filename(cell)[:-4]
            parts.append(ResolvedManufacturingPart(key, render))
        return ResolvedManufacturingGeometry(tuple(parts))

    designer = SimpleNamespace(
        _phase6_input_snapshot=snapshot,
        _phase6_committed_source_result=None,
        designer_workspace=None,
        _phase6_resolve_manufacturing_geometry=resolve_phase6_geometry,
    )
    main.fold_designer_app = designer
    main._flush_phase6_authoritative_state = lambda: False
    main._phase6_current_existing_parts = lambda: {"box_body", "door"}
    main._has_any_indicator_box = lambda: True
    main._baseline_source_model = lambda: "金庫型"
    main._manual_corner_policy = lambda *_args: None
    main._door_material_frame_width = lambda fw, _t: fw
    main._door_layout_cell_key = lambda cell: f"{cell.column_index}:{cell.row_index}"
    main.get_door_layout_cells = lambda: cells
    main._door_layout_indicator_state_for_key = lambda key: states.get(
        key, {"mode": "none"},
    )
    main.door_layout_columns = [(480.0, [550.0]), (490.0, [560.0])]
    main.get_door_layout_columns = lambda: deepcopy(main.door_layout_columns)
    main.door_layout_features = {}
    main.door_layout_indicator_states = deepcopy(states)
    main.door_layout_indicator_box_features = {}
    main.door_layout_indicator_door_features = {}
    main.door_nameplate_center_datum_top = None
    main.surface_features = {}
    main._request_phase6_update = lambda *_args, **_kwargs: True
    main.multi_door_enabled_var = _Var(True)
    main.is_indicator_box_var = _Var(False)
    main.is_door_indicator_var = _Var(False)
    main.indicator_l_var = _Var(1)
    main.indicator_layer_g_vars = [_Var(2)]
    main.door_indicator_l_var = _Var(1)
    main.door_indicator_layer_g_vars = [_Var(3)]
    main.draw_stock_var = _Var(False)
    main.baseline_var = _Var("金庫型")
    main.export_z_var = _Var(False)
    main.export_head_var = _Var(False)
    main.export_tail_var = _Var(False)
    main.export_door_var = _Var(True)
    main.export_base_plate_var = _Var(False)
    main.export_ib_var = _Var(False)
    main.export_ib_door_var = _Var(False)
    main.get_float_values = lambda: dict(values)
    main.v_miter_gui_check_corners = {}
    return main, states


def _capture_dialogs(monkeypatch, folder):
    errors, infos = [], []
    monkeypatch.setattr(export_actions.filedialog, "askdirectory", lambda **_kw: str(folder))
    monkeypatch.setattr(
        export_actions.messagebox, "showerror",
        lambda title, message, **_kw: errors.append((title, message)),
    )
    monkeypatch.setattr(
        export_actions.messagebox, "showinfo",
        lambda title, message, **_kw: infos.append((title, message)),
    )
    monkeypatch.setattr(export_actions.messagebox, "showwarning", lambda *_a, **_kw: None)
    monkeypatch.setattr(export_actions.messagebox, "askyesno", lambda *_a, **_kw: True)
    return errors, infos


def test_real_main_method_routes_phase6_cells_to_distinct_cutting_dxfs(tmp_path, monkeypatch):
    main, _states = _main_with_phase6_route()
    errors, infos = _capture_dialogs(monkeypatch, tmp_path)

    # This is the same Main method wired to the selected-export button.
    assert gui.BoxCalculatorGUI.export_selected_dxf is export_actions.export_selected_dxf
    main.export_selected_dxf()

    paths = sorted(tmp_path.glob("*.dxf"))
    assert [path.name for path in paths] == ["door_c1_r1.dxf", "door_c2_r1.dxf"]
    assert not errors and infos
    for path in paths:
        drawing = ezdxf.readfile(path)
        assert drawing.units == 4 and not drawing.audit().errors
        assert any(entity.dxf.layer == "CUTTING" for entity in drawing.modelspace())
    assert sha256(paths[0].read_bytes()).digest() != sha256(paths[1].read_bytes()).digest()


def test_main_rejects_late_per_cell_source_change_and_preserves_old_dxfs(
    tmp_path, monkeypatch,
):
    main, _states = _main_with_phase6_route()
    errors, infos = _capture_dialogs(monkeypatch, tmp_path)
    main.export_selected_dxf()
    paths = sorted(tmp_path.glob("*.dxf"))
    before = {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in paths
    }
    assert [path.name for path in paths] == ["door_c1_r1.dxf", "door_c2_r1.dxf"]

    def mutate_during_folder_dialog(**_kw):
        export_actions._apply_multi_door_indicator_state(
            main, "0:0", {
                "mode": "indicator_box", "layers": 1, "groups": [3],
                "offset_x": 0.0, "offset_y": 0.0, "is_box_dist": False,
            },
        )
        return str(tmp_path)

    monkeypatch.setattr(export_actions.filedialog, "askdirectory", mutate_during_folder_dialog)
    main.export_selected_dxf()

    assert errors and any(
        "DXF 即時操作來源已變更" in message or "DXF 出圖來源已變更" in message
        for _title, message in errors
    )
    assert {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in paths
    } == before
    assert not list(tmp_path.glob(".whd-export-stage-*"))
