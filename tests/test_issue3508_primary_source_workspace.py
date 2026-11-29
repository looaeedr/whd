"""Real Primary menu/load navigation for confirmed common source (read-only)."""
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import read_project


def _menu_choice(menu, label):
    for i in range(menu.index('end') + 1):
        if menu.type(i) != 'separator' and menu.entrycget(i, 'label') == label:
            menu.invoke(i)
            return
    raise AssertionError(f'missing menu choice {label}')


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_primary_native_open_source_workspace(tmp_path, monkeypatch):
    import gui
    from phase6_project_file import write_project, PROJECT_SCHEMA
    from ae_engine import WirePullBoxSpec
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from dataclasses import replace
    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400,260))
    mark = replace(hole, layer='MARKING', diameter=2, offset=Vec2(460,280))
    proposal = api.propose_wire_pull_holes_with_rear_opening(spec, flat_bounds=(400,150,500,210), manual=(("box_body", (hole, mark)),))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    source_file = Path(write_project(tmp_path/'confirmed.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source}))
    old_bytes = source_file.read_bytes()
    # Genuine qualified DXFs before the rear opening is introduced.
    from hashlib import sha256
    before = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec, manual=(("box_body", (hole, mark)),)))
    before_file = write_project(tmp_path/'before.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': before})
    receipt = api.inspect_wire_pull_saved_export(before_file)
    assert receipt.manufacturing_blocker is None
    folder = tmp_path/'dxf'; folder.mkdir()
    assert len(api.save_wire_pull_saved_project_dxf(before_file, folder, expected_source_sha256=receipt.source_sha256)) == 4
    def fingerprints():
        return {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in folder.glob('*.dxf')}
    old_dxf = fingerprints()
    assert len(old_dxf) == 4
    root = tk.Tk()
    errors = []
    def report(*args):
        import traceback
        traceback.print_exception(*args)
        errors.append(args[1])
    root.report_callback_exception = report
    messages = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: messages.append(a))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        workspace = designer.designer_workspace
        menu = designer.baseline_model_combo._phase6_menu
        initial_toplevels = tuple(c for c in root.winfo_children() if isinstance(c,tk.Toplevel))
        print("INITIAL TOPLEVELS", [(str(c), c.title(), c.state()) for c in initial_toplevels])
        print('MODEL OPTIONS', [menu.entrycget(i,'label') for i in range(menu.index('end')+1)])
        # Real primary File > Open.
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(source_file))
        designer.project_file_menu.invoke(0)
        root.update()
        assert not messages and not errors, (messages,errors)
        assert host.fold_designer_app is designer and host.project_controller is controller
        assert designer.designer_workspace is workspace
        assert designer.baseline_model_var.get() == '拉線箱'
        assert controller.committed_snapshot() == source
        assert Path(controller.project_path) == source_file
        assert tuple(workspace.available_parts) == ('box_body','head','tail','lid')
        assert tuple(c for c in root.winfo_children() if isinstance(c,tk.Toplevel)) == initial_toplevels
        geometry = designer._phase6_committed_source_result.geometry
        assert geometry == controller.resolve_committed_source_geometry().geometry
        print('OPEN SAME', controller.project_path, workspace.available_parts)
        assert designer._phase6_3d_display_mode == 'assembly'
        assert tuple(designer.final_scene_view.last_cutting_mesh) == tuple(t for p in geometry.parts for t in p.formed_world_triangles)
        assert tuple(key for _, key in designer.final_scene_view._hole_pick_artists) == tuple(p.part_key for p in geometry.parts)
        print('ASSEMBLY', len(designer.final_scene_view.last_cutting_mesh), 'triangles', len(geometry.joints), 'joints')
        # Select each sheet using the original shared Fold inputs and the same
        # Engine-resolved physical part in the live 3D view.
        for key,label in [('box_body','箱身'),('head','封頭'),('tail','封尾'),('lid','前蓋')]:
            _menu_choice(designer.part_choice_menu,label)
            root.update()
            assert not errors, errors
            assert workspace.active_part == key
            import fold_designer_bridge as bridge
            assert designer._phase6_3d_display_mode == 'single'
            assert bridge._phase6_final_scene_view_request(designer).render_data.visible_part_keys == (key,)
            for axis in ('X', 'Y'):
                expected_rows = tuple(
                    (row['phase6_key'], row['len'], row.get('angle'))
                    for row in getattr(geometry.part(key), axis.lower() + '_profile')
                )
                actual_rows = tuple(
                    (row['phase6_key'], row['len'], row.get('angle'))
                    for row in designer.bend_ui.get_active_dict().get(axis, ())
                )
                assert actual_rows == expected_rows
            print('PART',key,'Fold rows bound to Engine profile')
        _menu_choice(designer.part_choice_menu,'組合體')
        root.update()
        assert not errors, errors
        # Same native File > SaveAs and Open, no separate session.
        target = tmp_path/'saved.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(target))
        designer.project_file_menu.invoke(2)
        root.update()
        assert not messages and not errors,(messages,errors)
        assert read_project(target)['snapshot'] == source
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(target))
        designer.project_file_menu.invoke(0)
        root.update()
        assert not messages and not errors,(messages,errors)
        assert host.project_controller is controller and host.fold_designer_app is designer
        assert designer.designer_workspace is workspace
        assert controller.committed_snapshot() == source and source_file.read_bytes() == old_bytes
        assert api.inspect_wire_pull_saved_export(target).manufacturing_blocker == 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED'
        print('SAVE/OPEN SAME',target)
        dialogs = []
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: dialogs.append(kw) or str(folder))
        designer.output_export_button.invoke()
        root.update()
        assert messages and messages[-1][1] == 'WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED', messages
        assert not dialogs and fingerprints() == old_dxf
        print('NATIVE EXPORT REFUSED', messages[-1], 'four old DXF fingerprints unchanged', old_dxf)
        messages.clear()
        assert not designer.remove_part('lid') and not designer.add_part('door')
        assert controller.committed_snapshot() == source
        # Actual three-way native model choice, no second project controller.
        for model in ('金庫型','受電箱','拉線箱','金庫型'):
            _menu_choice(menu,model)
            root.update()
            assert not errors and not messages,(model,errors,messages)
            assert designer.baseline_model_var.get() == model
            assert host.fold_designer_app is designer and host.project_controller is controller
            assert designer.designer_workspace is workspace
            assert tuple(c for c in root.winfo_children() if isinstance(c,tk.Toplevel)) == initial_toplevels
            print('SWITCH',model,'parts',workspace.available_parts,'path',controller.project_path)
    finally:
        root.destroy()
