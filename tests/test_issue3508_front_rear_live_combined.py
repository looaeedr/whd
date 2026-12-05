import os
import tkinter as tk
from dataclasses import replace
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_wire_pull_front_face_selection import _choose, _click_face, _fingerprints


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires Tk display")
def test_front_and_rear_share_true_main_window_without_crossing_sources(tmp_path, monkeypatch):
    import gui

    spec = WirePullBoxSpec(843, 411, 223, 3)
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    mark = replace(hole, layer="MARKING", diameter=2, offset=Vec2(460, 280))
    manual = (("box_body", (hole, mark)),)
    proposal = api.propose_wire_pull_holes(spec, manual=manual)
    assert not proposal.conflicts
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    source = write_project(tmp_path / "before.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": snapshot})
    witness = api.inspect_wire_pull_saved_export(source, expected_snapshot=snapshot)
    assert witness.manufacturing_blocker is None
    out = tmp_path / "old-dxf"
    dxf = api.save_wire_pull_saved_project_dxf(source, out, expected_source_sha256=witness.source_sha256)
    assert len(dxf) == 4
    for p in dxf.values():
        doc = ezdxf.readfile(p)
        assert doc.units == 4 and not doc.audit().errors
    original_fingerprints = _fingerprints(out)

    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args[1])
    def rear_edit(win, bounds):
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            win.rear_opening_fields[key].set(str(value))

    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        toplevels = tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel))
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(source))
        host.fold_designer_app.project_file_menu.invoke(0)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        workspace = designer.designer_workspace
        win = designer._wire_pull_source_controls
        if not designer.parameter_settings_window.winfo_viewable():
            designer.parameter_lock_button.invoke()
            root.update()
        assert win.frame.winfo_viewable()
        assert win.controller is controller
        assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == toplevels
        assert win.controller.committed_snapshot() == snapshot
        front = designer._phase6_committed_source_result.geometry.part("lid").mounting_faces[0]
        win.axis.view_init(elev=20, azim=35, vertical_axis='y')
        win.axis.figure.canvas.draw()
        _choose(root, win, 1)
        assert win._mesh_selected_face == ("lid", "outer")
        win._mesh_cancel_face_button.invoke()
        _click_face(root, win, front)
        assert win._mesh_face_selector.current() == 1
        win._mesh_confirm_face_button.invoke()
        assert win.controller.committed_snapshot() == snapshot

        win.rear_button.invoke()
        assert win.rear_opening_enabled.get()
        rear_edit(win, (970, 150, 1030, 210))
        win.confirm_button.invoke()
        root.update()
        assert win._confirmed_face == ('box_body', 'rear')
        assert win._mesh_face_selector.current() == 2
        assert designer._phase6_committed_source_result.geometry == controller.resolve_committed_source_geometry().geometry
        assert api.wire_pull_rear_opening_bounds(win.proposal) == pytest.approx((970, 150, 1030, 210))

        win.fields["width"].set("637")
        replacement = (400, 150, 500, 210)
        rear_edit(win, replacement)
        win.preview_button.invoke()
        assert win._preview is not None, win.status.get()
        assert not win.proposal.conflicts
        assert controller.committed_snapshot() != win._preview[1]
        assert designer._phase6_committed_source_result == win._preview[2]
        win.confirm_button.invoke()
        root.update()
        assert win.proposal.spec.width == 637
        assert api.wire_pull_rear_opening_bounds(win.proposal) == pytest.approx(replacement)
        assert dict(win.proposal.manual)["box_body"][:2] == (hole, mark)
        geometry = controller.resolve_committed_source_geometry().geometry
        assert designer._phase6_committed_source_result.geometry == geometry
        assert tuple(designer.final_scene_view.last_cutting_mesh) == tuple(t for p in geometry.parts for t in p.formed_world_triangles)
        from tests.test_issue3508_primary_source_workspace import _menu_choice
        import fold_designer_bridge as bridge
        _menu_choice(designer.part_choice_menu, '箱身')
        root.update()
        assert bridge._phase6_corner_data_unfold_projection(designer).render_data == geometry.part('box_body').render_data
        _menu_choice(designer.part_choice_menu, '組合體')
        root.update()
        confirmed = win.controller.committed_snapshot()
        win.fields["width"].set("700")
        rear_edit(win, (415, 150, 515, 210))
        win.preview_button.invoke()
        assert win._preview is not None, win.status.get()
        win.cancel_button.invoke()
        root.update()
        assert win.controller.committed_snapshot() == confirmed
        assert designer._phase6_committed_source_result.geometry == controller.resolve_committed_source_geometry().geometry
        assert api.wire_pull_rear_opening_bounds(win.proposal) == pytest.approx(replacement)

        target = tmp_path / "after.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(target))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(target)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(target))
        host.fold_designer_app.project_file_menu.invoke(0)
        root.update()
        loaded = designer._wire_pull_source_controls
        if not designer.parameter_settings_window.winfo_viewable():
            designer.parameter_lock_button.invoke()
            root.update()
        assert loaded is win and loaded.frame.winfo_viewable()
        assert host.project_controller is controller and host.fold_designer_app is designer
        assert designer.designer_workspace is workspace
        assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == toplevels
        assert loaded.controller.committed_snapshot() == confirmed
        assert api.wire_pull_rear_opening_bounds(loaded.proposal) == pytest.approx(replacement)
        assert dict(loaded.proposal.manual)["box_body"][:2] == (hole, mark)
        assert api.wire_pull_selectable_face_ids(loaded._geometry) == (
            ('lid', 'outer'), ('box_body', 'rear'),
            ('box_body', 'left'), ('box_body', 'right'),
            ('head', 'outer'), ('tail', 'outer'),
        )
        assert tuple(loaded._mesh_face_selector['values']) == (
            '未選取', '前面（lid/outer）', '後面（box_body/rear）',
            '左側（box_body/left）', '右側（box_body/right）',
            '封頭上面（head/outer）', '封尾下面（tail/outer）',
        )
        assert loaded._mesh_selected_face == ('box_body', 'rear')
        assert loaded._mesh_face_selector.current() == 2
        _choose(root, loaded, 1)
        assert loaded._mesh_selected_face == ("lid", "outer")
        assert loaded.controller.committed_snapshot() == confirmed

        from tests.test_issue3508_rear_opening_gui import _assert_main_formal_four_dxfs
        _assert_main_formal_four_dxfs(root, designer, monkeypatch, tmp_path / "formal-dxf")
        assert _fingerprints(out) == original_fingerprints
        assert read_project(target)["snapshot"] == confirmed
        assert not errors, errors
        print("NATIVE EDIT/CONFIRM/CANCEL/SAVE/OPEN: SAME CONTROLLER AND WORKSPACE; DXF SHA/mtime", original_fingerprints)
    finally:
        root.destroy()
