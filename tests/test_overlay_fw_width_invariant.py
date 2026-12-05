# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest
from shapely.geometry import box

from ae_engine import manufacturing_api as api
from ae_engine.assembly_joint import AssemblyJointRelation, edge_relation_for_part
from ae_engine.composed_panel_dxf import _actual_signature
from ae_engine.certified_relief_registry import registered_certified_relief_rules

FIXTURE = Path(__file__).with_name('fixtures') / 'vault_overlay_w400_t2_fw25.p6fold'


def _destroy(app, root):
    try:
        win = getattr(app, 'fold_designer_window', None)
        if win is not None and win.winfo_exists():
            win.destroy()
    except Exception:
        pass
    try:
        root.destroy()
    except tk.TclError:
        pass


def _edge_span(material, *, high: bool):
    minx, miny, maxx, maxy = map(float, material.bounds)
    eps = 0.5
    band = (
        box(minx - 1.0, maxy - eps, maxx + 1.0, maxy)
        if high else
        box(minx - 1.0, miny, maxx + 1.0, miny + eps)
    )
    section = material.intersection(band)
    sx0, _sy0, sx1, _sy1 = map(float, section.bounds)
    return sx0 - minx, maxx - sx1, sx1 - sx0


def _assert_overlay_material(part_key, material):
    # Native head/tail Y direction is opposite.  Semantic TOP is the lower flat
    # edge for Head and the upper flat edge for Tail.
    top = _edge_span(material, high=(part_key == 'tail'))
    bottom = _edge_span(material, high=(part_key == 'head'))

    # Certified OVERLAY revision 3 owns the final top relief.  The historical
    # formed-FW=29 measurement is shadow evidence only; it is not the runtime
    # formula.  For this fixture STANDARD + Semantic Delta resolves
    # primary_u = side_fold(15) + FW(25) = 40 mm on both sides.
    rule = next(
        row for row in registered_certified_relief_rules()
        if row.rule_id == "ENDCAP_TOP_OVERLAY_STANDARD_V1"
    )
    assert rule.revision == 3
    assert dict(rule.formula_record or {})["primary_u"] == "side_fold + FW"
    expected_top_u = 15.0 + 25.0
    assert top[0] == pytest.approx(expected_top_u)
    assert top[1] == pytest.approx(expected_top_u)
    assert top[2] == pytest.approx((material.bounds[2] - material.bounds[0]) - 2.0 * expected_top_u)

    # BOTTOM is not an OVERLAY-formula oracle in this intent.  Its geometry is
    # still compared byte-for-byte across 2D/single-3D/assembly/reload below.
    # Relation ownership itself is asserted from the resolved Joint Graph.
    assert all(value >= 0.0 for value in bottom)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
    reason='requires native Tk on Windows or an X display on Linux',
)
def test_vault_overlay_fw_width_invariant_2d_single3d_assembly_and_reload(
    tmp_path, monkeypatch,
):
    import hashlib
    import json

    import fold_designer_bridge as bridge
    from gui import Phase6PrimaryApplication
    from gui_modules.project import export_actions
    from gui_modules.project.export_actions import export_selected_dxf
    from phase6_manufacturing_adapter import (
        build_manufacturing_request,
        build_scene_payload_for_app,
        operator_finished_dimensions_for_app,
    )
    from phase6_project_file import read_project

    parts = ('head', 'tail')
    export_flags = (
        ('z', 'export_z_var'), ('head', 'export_head_var'),
        ('tail', 'export_tail_var'), ('door', 'export_door_var'),
        ('base_plate', 'export_base_plate_var'), ('ib', 'export_ib_var'),
        ('ib_door', 'export_ib_door_var'),
    )
    original_bytes = FIXTURE.read_bytes()
    original_sha = hashlib.sha256(original_bytes).hexdigest()
    original_snapshot = read_project(FIXTURE)['snapshot']
    errors = []
    monkeypatch.setattr(
        messagebox, 'showerror',
        lambda title, text, **kw: errors.append((title, text)),
    )
    monkeypatch.setattr(
        messagebox, 'showwarning',
        lambda title, text, **kw: errors.append((title, text)),
    )
    monkeypatch.setattr(export_actions.messagebox, 'showinfo', lambda *a, **kw: None)

    def request_result(designer):
        request = build_manufacturing_request(
            designer,
            scene_payload_builder=lambda key: build_scene_payload_for_app(designer, key),
            render_data_provider=designer._scene_query_callback,
            part_spec_provider=designer._part_spec_query_callback,
            finished_dimensions_provider=lambda key=None: (
                operator_finished_dimensions_for_app(designer, key)
            ),
        )
        return request, api.resolve_manufacturing_request(request)

    def material_evidence(geometry):
        return {
            key: {
                'bounds': tuple(float(value) for value in geometry.part(key).render_data.material.bounds),
                'area': float(geometry.part(key).render_data.material.area),
                'wkb_sha256': hashlib.sha256(
                    geometry.part(key).render_data.material.wkb
                ).hexdigest(),
            }
            for key in parts
        }

    def dxf_evidence(path):
        document = ezdxf.readfile(path)
        assert document.units == 4
        audit = document.audit()
        assert not audit.errors
        modelspace = tuple(document.modelspace())
        counts, signatures = {}, {}
        for layer in ('CUTTING', 'BEND', 'MARKING'):
            entities = tuple(entity for entity in modelspace if entity.dxf.layer == layer)
            counts[layer] = len(entities)
            signatures[layer] = tuple(sorted(
                repr(_actual_signature(entity)) for entity in entities
            ))
        return {
            'units': document.units,
            'audit_errors': len(audit.errors),
            'entity_count': len(modelspace),
            'layers': counts,
            'signatures': signatures,
        }

    def dxf_rows(rows):
        return tuple(sorted(json.dumps({
            key: row[key]
            for key in ('units', 'audit_errors', 'layers', 'signatures')
        }, sort_keys=True) for row in rows))

    def capture(host, designer, root, label):
        request, result = request_result(designer)
        designer.preview_3d_enabled = False
        designer._phase6_3d_display_mode = 'assembly'
        bundle = bridge._phase6_final_scene_adapter(designer).query_assembly_render_data()
        assembly = {part.part_key: part.render_data for part in bundle.assembly_parts}
        assert dict(getattr(designer, '_phase6_last_relief_errors', {}) or {}) == {}
        assert set(parts) <= set(assembly)

        singles = {}
        for key in parts:
            resolved_2d = result.geometry.part(key).render_data
            _assert_overlay_material(key, resolved_2d.material)
            _assert_overlay_material(key, assembly[key].material)
            assert resolved_2d.material.symmetric_difference(
                assembly[key].material
            ).area <= 1e-6

            designer.activate_part(key)
            root.update()
            singles[key] = bridge._phase6_query_final_render_data(designer)
            _assert_overlay_material(key, singles[key].material)
            assert resolved_2d.material.symmetric_difference(
                singles[key].material
            ).area <= 1e-6

            solution = result.diagnostics.relief_solutions[key]
            assert solution.verified is True
            assert solution.trust_level == 'CERTIFIED'
            assert solution.rule_id == 'ENDCAP_TOP_OVERLAY_STANDARD_V1'
            assert solution.rule_revision == 3
            assert all(
                trace.revision == 3
                for trace in result.geometry.relief_rules_for(key)
            )

        # A Primary output is compared to the public resolver, never to the
        # legacy BoxCalculatorGUI draft PartSpec used by the old test.
        main_dxf = {}
        for selected_key in parts:
            main_folder = tmp_path / f'{label}-main-{selected_key}-dxf'
            main_folder.mkdir()
            for key, attr in export_flags:
                getattr(host, attr).set(key == selected_key)
            monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: str(main_folder))
            export_selected_dxf(host)
            assert not errors, errors
            main_paths = tuple(main_folder.glob('*.dxf'))
            assert len(main_paths) == 1, (selected_key, main_paths)
            main_dxf[selected_key] = dxf_evidence(main_paths[0])

        engine_folder = tmp_path / f'{label}-engine-dxf'
        engine_folder.mkdir()
        selected = api.select_resolved_export_geometry(result.geometry, {
            'box_body': False, 'head': True, 'tail': True, 'door': False,
            'base_plate': False, 'indicator_box': False, 'indicator_door': False,
        })
        engine_paths = api.save_resolved_manufacturing_geometry_dxf(
            selected, engine_folder, overwrite=False,
        )
        receipt = api.verify_saved_resolved_manufacturing_geometry_dxf(
            selected, engine_folder,
        )
        assert receipt.ok, receipt
        engine_dxf = {
            key: dxf_evidence(Path(engine_paths[key])) for key in parts
        }
        for key in parts:
            assert dxf_rows((main_dxf[key],)) == dxf_rows((engine_dxf[key],))
        return {
            'fingerprint': request.source_fingerprint,
            'materials': material_evidence(result.geometry),
            'main_dxf': main_dxf,
            'engine_dxf': engine_dxf,
        }

    root = tk.Tk()
    root.geometry('1400x900+0+0')
    try:
        host = Phase6PrimaryApplication(root)
        designer = host.fold_designer_app

        def open_project(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
            designer.project_file_menu.invoke(0)
            root.update()
            assert not errors, errors
            assert Path(host.project_controller.project_path) == path
            assert host.fold_designer_app is designer

        open_project(FIXTURE)
        assert host._current_box_assembly_type().value == 'OVERLAY'
        for key in parts:
            assert edge_relation_for_part(
                host.assembly_joint_state, key, 'TOP'
            ) is AssemblyJointRelation.OVERLAY
            assert edge_relation_for_part(
                host.assembly_joint_state, key, 'BOTTOM'
            ) is AssemblyJointRelation.INSERT
        assert designer._phase6_corner_state['head']['top_left']['type_id'] == 'OVERLAY'
        assert designer._phase6_corner_state['tail']['top_left']['type_id'] == 'OVERLAY'
        # Preserve the legacy typed draft policy while making sure it is not
        # treated as the saved Engine source in this Primary acceptance path.
        assert host._serialize_manual_corner_state()['head']['top_left']['type_id'] == 'INSERT_OVERLAY'

        first = capture(host, designer, root, 'first')
        saved = tmp_path / 'vault-overlay-roundtrip.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(saved))
        designer.project_file_menu.invoke(2)
        root.update()
        assert not errors and saved.is_file(), errors
        saved_sha = hashlib.sha256(saved.read_bytes()).hexdigest()
        saved_snapshot = read_project(saved)['snapshot']
        assert saved_snapshot['corner_state']['head'] == original_snapshot['corner_state']['head']
        assert saved_snapshot['corner_state']['tail'] == original_snapshot['corner_state']['tail']
        open_project(saved)
        assert hashlib.sha256(saved.read_bytes()).hexdigest() == saved_sha

        second = capture(host, designer, root, 'reopened')
        reopened = read_project(saved)['snapshot']
        assert reopened == saved_snapshot
        assert first['materials'] == second['materials']
        for key in parts:
            assert dxf_rows((first['main_dxf'][key],)) == dxf_rows((second['main_dxf'][key],))
            assert dxf_rows((first['engine_dxf'][key],)) == dxf_rows((second['engine_dxf'][key],))
            assert dxf_rows((first['main_dxf'][key],)) == dxf_rows((first['engine_dxf'][key],))
        assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == original_sha
        print(json.dumps({
            'primary': 'Phase6PrimaryApplication',
            'fixture_sha256_unchanged': original_sha,
            'source': {
                'saved_head_top_left': saved_snapshot['corner_state']['head']['top_left']['type_id'],
                'saved_tail_top_left': saved_snapshot['corner_state']['tail']['top_left']['type_id'],
                'main_typed_draft': host._serialize_manual_corner_state()['head']['top_left']['type_id'],
            },
            'first_fingerprint': first['fingerprint'],
            'reopened_fingerprint': second['fingerprint'],
            'materials': second['materials'],
            'main_dxf_layers': {
                name: value['layers'] for name, value in second['main_dxf'].items()
            },
            'engine_dxf_layers': {
                key: value['layers'] for key, value in second['engine_dxf'].items()
            },
            'main_auxiliary_entity_count': sorted(
                row['entity_count'] for row in second['main_dxf'].values()
            ),
            'engine_entity_count': sorted(
                row['entity_count'] for row in second['engine_dxf'].values()
            ),
        }, ensure_ascii=False, sort_keys=True))
    finally:
        _destroy(host if 'host' in locals() else None, root)
