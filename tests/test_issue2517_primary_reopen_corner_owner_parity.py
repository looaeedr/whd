"""Primary Save As/Open must preserve the validated Engine corner owner."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.composed_panel_dxf import _actual_signature
from gui import Phase6PrimaryApplication
from gui_modules.project import export_actions
from gui_modules.project.export_actions import export_selected_dxf
from phase6_manufacturing_adapter import (
    build_manufacturing_request,
    build_scene_payload_for_app,
    operator_finished_dimensions_for_app,
)
from phase6_project_file import read_project


FIXTURE = Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold"
PARTS = ("head", "tail")
EXPORT_FLAGS = (
    ("z", "export_z_var"),
    ("head", "export_head_var"),
    ("tail", "export_tail_var"),
    ("door", "export_door_var"),
    ("base_plate", "export_base_plate_var"),
    ("ib", "export_ib_var"),
    ("ib_door", "export_ib_door_var"),
)


def _corner_type(corners, part_key):
    return corners[part_key]["top_left"]["type_id"]


def _request_result(app):
    request = build_manufacturing_request(
        app,
        scene_payload_builder=lambda key: build_scene_payload_for_app(app, key),
        render_data_provider=app._scene_query_callback,
        part_spec_provider=app._part_spec_query_callback,
        finished_dimensions_provider=lambda key=None: operator_finished_dimensions_for_app(app, key),
    )
    return request, api.resolve_manufacturing_request(request)


def _geometry_evidence(geometry):
    parts = {}
    for key in PARTS:
        resolved = geometry.part(key)
        render = resolved.render_data
        traces = geometry.relief_rules_for(key)
        assert traces, (key, geometry.relief_rules)
        bounds = tuple(float(value) for value in render.material.bounds)
        parts[key] = {
            "bounds": bounds,
            "material_area": float(render.material.area),
            "material_wkb_sha256": hashlib.sha256(render.material.wkb).hexdigest(),
            "fold_guides": tuple(render.fold_guides),
            "relief": tuple((trace.corner_name, trace.rule_id, trace.revision,
                             trace.trust_level,
                             dict(trace.geometry_evidence).get("owner"),
                             repr(trace.signature)) for trace in traces),
        }
    return parts


def _dxf_evidence(path):
    document = ezdxf.readfile(path)
    assert document.units == 4
    audit = document.audit()
    assert not audit.errors
    modelspace = tuple(document.modelspace())
    layer_signatures = {}
    layer_counts = {}
    for layer in ("CUTTING", "BEND", "MARKING"):
        entities = tuple(entity for entity in modelspace if entity.dxf.layer == layer)
        layer_counts[layer] = len(entities)
        layer_signatures[layer] = tuple(sorted(repr(_actual_signature(entity)) for entity in entities))
    return {
        "units": document.units,
        "audit_errors": len(audit.errors),
        "entity_count": len(modelspace),
        "layers": layer_counts,
        "signatures": layer_signatures,
    }


def _export_live_endcaps(host, folder, monkeypatch, errors):
    folder.mkdir()
    for key, attr in EXPORT_FLAGS:
        getattr(host, attr).set(key in PARTS)
    monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(folder))
    export_selected_dxf(host)
    assert not errors, errors
    outputs = tuple(folder.glob("*.dxf"))
    assert outputs, tuple(folder.iterdir())
    return outputs


def _export_public_engine_parts(result, folder):
    folder.mkdir()
    flags = {
        "box_body": False,
        "head": True,
        "tail": True,
        "door": False,
        "base_plate": False,
        "indicator_box": False,
        "indicator_door": False,
    }
    selected = api.select_resolved_export_geometry(result.geometry, flags)
    outputs = api.save_resolved_manufacturing_geometry_dxf(
        selected, folder, overwrite=False,
    )
    receipt = api.verify_saved_resolved_manufacturing_geometry_dxf(selected, folder)
    assert receipt.ok, receipt
    return selected, outputs


def _dxf_rows(evidence):
    # The Main writer adds one auxiliary modelspace entity. Compare the
    # reopened manufacturing layers required by this contract directly.
    return tuple(sorted(json.dumps({
        key: row[key]
        for key in ("units", "audit_errors", "layers", "signatures")
    }, ensure_ascii=False, sort_keys=True) for row in evidence))


def test_primary_save_as_open_keeps_validated_corner_owner_and_real_dxf_parity(
    tmp_path, monkeypatch,
):
    original_bytes = FIXTURE.read_bytes()
    original_sha = hashlib.sha256(original_bytes).hexdigest()
    original = read_project(FIXTURE)["snapshot"]
    raw_overlay = _corner_type(original["corner_state"], "head")
    assert raw_overlay == "OVERLAY"
    assert _corner_type(original["corner_state"], "tail") == "OVERLAY"

    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, text, **kw: errors.append((title, text)))
    monkeypatch.setattr(messagebox, "showwarning", lambda title, text, **kw: errors.append((title, text)))
    monkeypatch.setattr(export_actions.messagebox, "showinfo", lambda *a, **kw: None)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    try:
        host = Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        workspace_owner = app.designer_workspace

        def open_project(path):
            monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(path))
            app.project_file_menu.invoke(0)
            root.update()
            assert not errors, errors
            assert Path(host.project_controller.project_path) == path
            assert host.fold_designer_app is app
            assert app.designer_workspace is workspace_owner

        open_project(FIXTURE)
        loaded = deepcopy(app._phase6_input_snapshot)
        main_corners = host._serialize_manual_corner_state()
        designer_corners = deepcopy(app._phase6_corner_state)
        assert _corner_type(loaded["corner_state"], "head") == "OVERLAY"

        saved = tmp_path / "vault-overlay-first-save.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(saved))
        app.project_file_menu.invoke(2)
        root.update()
        assert not errors and saved.is_file(), errors
        saved_sha = hashlib.sha256(saved.read_bytes()).hexdigest()
        saved_snapshot = read_project(saved)["snapshot"]

        first_request, first_result = _request_result(app)
        first_geometry = _geometry_evidence(first_result.geometry)
        first_main_paths = _export_live_endcaps(host, tmp_path / "first-live-dxf", monkeypatch, errors)
        first_main_dxf = {path.name: _dxf_evidence(path) for path in first_main_paths}
        first_selected, first_engine_paths = _export_public_engine_parts(
            first_result, tmp_path / "first-engine-dxf",
        )
        first_engine_dxf = {
            key: _dxf_evidence(Path(first_engine_paths[key]))
            for key in PARTS
        }
        first_main_cached = app._phase6_resolve_manufacturing_geometry()
        assert first_main_cached is not None
        first_main_cached_geometry = _geometry_evidence(first_main_cached)

        open_project(saved)
        assert hashlib.sha256(saved.read_bytes()).hexdigest() == saved_sha
        second_request, second_result = _request_result(app)
        second_geometry = _geometry_evidence(second_result.geometry)
        second_main_paths = _export_live_endcaps(host, tmp_path / "reopened-dxf", monkeypatch, errors)
        second_main_dxf = {path.name: _dxf_evidence(path) for path in second_main_paths}
        second_selected, second_engine_paths = _export_public_engine_parts(
            second_result, tmp_path / "reopened-engine-dxf",
        )
        second_engine_dxf = {
            key: _dxf_evidence(Path(second_engine_paths[key]))
            for key in PARTS
        }
        second_main_cached = app._phase6_resolve_manufacturing_geometry()
        assert second_main_cached is not None
        second_main_cached_geometry = _geometry_evidence(second_main_cached)
        reopened_snapshot = read_project(saved)["snapshot"]

        first_material_widths = {
            key: first_geometry[key]["bounds"][2] - first_geometry[key]["bounds"][0]
            for key in PARTS
        }
        second_material_widths = {
            key: second_geometry[key]["bounds"][2] - second_geometry[key]["bounds"][0]
            for key in PARTS
        }
        print(json.dumps({
            "fixture": str(FIXTURE),
            "fixture_sha256_before_after": (original_sha, hashlib.sha256(FIXTURE.read_bytes()).hexdigest()),
            "family": original.get("model"),
            "selection": original.get("existing_parts"),
            "settings": original.get("settings"),
            "relief_source": original.get("assembly_relief"),
            "source_transition": {
                "fixture_raw": (_corner_type(original["corner_state"], "head"), _corner_type(original["corner_state"], "tail")),
                "saved_raw": (_corner_type(saved_snapshot["corner_state"], "head"), _corner_type(saved_snapshot["corner_state"], "tail")),
                "designer_owner_after_first_open": (_corner_type(designer_corners, "head"), _corner_type(designer_corners, "tail")),
                "designer_owner_after_reopen": (_corner_type(app._phase6_corner_state, "head"), _corner_type(app._phase6_corner_state, "tail")),
                "main_validated_after_first_open": (_corner_type(main_corners, "head"), _corner_type(main_corners, "tail")),
                "main_validated_after_reopen": (_corner_type(host._serialize_manual_corner_state(), "head"), _corner_type(host._serialize_manual_corner_state(), "tail")),
                "reopened_saved_source": (_corner_type(reopened_snapshot["corner_state"], "head"), _corner_type(reopened_snapshot["corner_state"], "tail")),
            },
            "first_request_fingerprint": first_request.source_fingerprint,
            "second_request_fingerprint": second_request.source_fingerprint,
            "first_material_widths": first_material_widths,
            "second_material_widths": second_material_widths,
            "first_geometry": first_geometry,
            "second_geometry": second_geometry,
            "first_main_cached_geometry": first_main_cached_geometry,
            "second_main_cached_geometry": second_main_cached_geometry,
            "first_main_dxf": first_main_dxf,
            "second_main_dxf": second_main_dxf,
            "first_engine_dxf": first_engine_dxf,
            "second_engine_dxf": second_engine_dxf,
            "first_direct_relief": {
                key: (first_result.diagnostics.relief_solutions[key].verified,
                      first_result.diagnostics.relief_solutions[key].rule_id,
                      first_result.diagnostics.relief_solutions[key].rule_revision,
                      first_result.diagnostics.relief_solutions[key].trust_level)
                for key in PARTS
            },
            "second_direct_relief": {
                key: (second_result.diagnostics.relief_solutions[key].verified,
                      second_result.diagnostics.relief_solutions[key].rule_id,
                      second_result.diagnostics.relief_solutions[key].rule_revision,
                      second_result.diagnostics.relief_solutions[key].trust_level)
                for key in PARTS
            },
        }, ensure_ascii=False, sort_keys=True, default=repr))

        # Keep the GUI's legacy typed draft separate from the persisted
        # manufacturing source owner. Relief is proven by current Engine traces.
        assert _corner_type(main_corners, "head") == "INSERT_OVERLAY"
        assert _corner_type(main_corners, "tail") == "INSERT_OVERLAY"
        assert _corner_type(designer_corners, "head") == "OVERLAY"
        assert _corner_type(saved_snapshot["corner_state"], "head") == "OVERLAY"
        assert _corner_type(saved_snapshot["corner_state"], "tail") == "OVERLAY"
        assert saved_snapshot["corner_state"]["head"] == original["corner_state"]["head"]
        assert saved_snapshot["corner_state"]["tail"] == original["corner_state"]["tail"]
        assert _corner_type(reopened_snapshot["corner_state"], "head") == "OVERLAY"
        assert _corner_type(reopened_snapshot["corner_state"], "tail") == "OVERLAY"
        assert _corner_type(app._phase6_corner_state, "head") == "OVERLAY"
        assert _corner_type(host._serialize_manual_corner_state(), "head") == "INSERT_OVERLAY"
        assert first_geometry == second_geometry
        assert first_main_cached_geometry == first_geometry
        assert second_main_cached_geometry == second_geometry
        assert _dxf_rows(first_main_dxf.values()) == _dxf_rows(first_engine_dxf.values())
        assert _dxf_rows(second_main_dxf.values()) == _dxf_rows(second_engine_dxf.values())
        assert first_main_dxf == second_main_dxf
        assert first_engine_dxf == second_engine_dxf
        for key in PARTS:
            solution = first_result.diagnostics.relief_solutions[key]
            assert solution.verified is True
            assert solution.trust_level == "CERTIFIED"
            assert solution.rule_id == "ENDCAP_TOP_OVERLAY_STANDARD_V1"
            assert solution.rule_revision == 4
            for result in (first_result, second_result):
                assert all(trace.revision == 4 for trace in result.geometry.relief_rules_for(key))
                render = result.geometry.part(key).render_data
                # Saved W400 / T2 / stock FW25. Keep the actual finite front
                # BEND between the formed FW29 edges after both opens.
                front_y = 16.0 if key == "head" else 284.0
                spans = [
                    (guide.span_start, guide.span_end)
                    for guide in render.fold_guides
                    if guide.axis == "y" and abs(guide.position - front_y) <= 1e-7
                ]
                assert len(spans) == 1
                assert spans[0] == pytest.approx((29.0, 371.0), abs=1e-7)
        assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == original_sha
        assert hashlib.sha256(saved.read_bytes()).hexdigest() == saved_sha
        assert reopened_snapshot == saved_snapshot
        assert second_material_widths == pytest.approx(first_material_widths, abs=1e-7)
    finally:
        root.destroy()


def test_saved_corner_draft_projection_preserves_cross_slot_geometry():
    current = api.operator_new_manual_corner_state(("divider",))
    pairs = api.operator_new_manual_corner_pair_same_state(("divider",))
    saved = {
        "divider": {
            key: {
                "type_id": "CROSS",
                "rotation_quadrants": 0,
                **({
                    "slot_width": 12.0,
                    "slot_straight_depth": 16.0,
                    "slot_radius": 4.0,
                } if key == "top_left" else {}),
            }
            for key in ("top_left", "top_right", "bottom_left", "bottom_right")
        },
    }
    state, _ = api.propose_operator_saved_manual_corner_snapshot(
        current, pairs, saved_corner_state=saved,
        baseline_model="自訂", cabinet_family="金庫型",
    )
    selection = state["divider"]["top_left"]
    assert (selection.slot_width, selection.slot_straight_depth, selection.slot_radius) == (
        12.0, 16.0, 4.0,
    )
