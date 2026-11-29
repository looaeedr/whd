"""Real Main single-part input must use the selected committed Engine part."""
from __future__ import annotations

import os
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _menu_choice(menu, label):
    for index in range(menu.index("end") + 1):
        if menu.type(index) != "separator" and menu.entrycget(index, "label") == label:
            menu.invoke(index)
            return
    raise AssertionError(f"missing part menu entry: {label}")


def _settle(root, milliseconds=125):
    root.after(milliseconds, root.quit)
    root.mainloop()
    root.update_idletasks()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a real Tk display")
def test_primary_opened_source_binds_existing_single_part_fold_inputs_to_engine_profile(
    tmp_path, monkeypatch,
):
    """Main Open → part navigation must not leave the previous part's Fold rows active."""
    import gui

    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    mark = replace(hole, layer="MARKING", diameter=2, offset=Vec2(460, 280))
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400, 150, 500, 210), manual=(("box_body", (hole, mark)),),
    )
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    project = Path(write_project(
        tmp_path / "part-inputs.p6fold",
        {"schema": PROJECT_SCHEMA, "snapshot": snapshot},
    ))

    root = tk.Tk()
    app = None
    try:
        app = gui.Phase6PrimaryApplication(root)
        root.update_idletasks()
        root.update()
        designer = app.fold_designer_app
        controller = app.project_controller
        workspace = designer.designer_workspace
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kwargs: str(project))
        designer.project_file_menu.invoke(0)  # The real Main File > Open route.
        root.update_idletasks()
        root.update()

        assert app.project_controller is controller
        assert app.fold_designer_app is designer
        assert designer.designer_workspace is workspace
        assert controller.committed_snapshot() == snapshot
        result = api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=snapshot)
        )
        _menu_choice(designer.part_choice_menu, "封頭")
        root.update_idletasks()
        root.update()

        expected = tuple(
            (row["phase6_key"], row["len"], row.get("angle"))
            for row in result.geometry.part("head").x_profile
        )
        actual = tuple(
            (row["phase6_key"], row["len"], row.get("angle"))
            for row in designer.bend_ui.get_active_dict()["X"]
        )
        print("MAIN_OPEN_PART", workspace.active_part)
        print("ENGINE_HEAD_X", expected)
        print("MAIN_FOLD_X", actual)
        assert workspace.active_part == "head"
        assert actual == expected
        assert len(designer.bend_ui.controls) == len(expected)
        assert designer._phase6_3d_display_mode == "single"
        request = __import__("fold_designer_bridge")._phase6_final_scene_view_request(designer)
        assert request.render_data.visible_part_keys == ("head",)
        active_length = designer.bend_ui.controls[0]["len"]
        active_angle = designer.bend_ui.controls[0]["angle"]
        active_widget = next(
            widget for widget in designer.bend_ui.container.winfo_children()
            if isinstance(widget, tk.Entry)
            and widget.cget("textvariable") == str(active_length)
        )
        assert active_widget.instate(("!disabled",))

        source_controls = designer._wire_pull_source_controls
        before_triangles = tuple(result.geometry.part("head").formed_world_triangles)
        left_material = api.restore_wire_pull_project_snapshot(snapshot)[0].spec.head_left_material_mm
        original_length = int(active_length.get())
        active_length.set(str(original_length + 5))
        _settle(root)
        assert source_controls._preview is not None
        draft = source_controls._preview[1]
        draft_spec = api.restore_wire_pull_project_snapshot(draft)[0].spec
        draft_result = source_controls._preview[2]
        assert draft_spec.head_left_material_mm == left_material + 5
        assert tuple(draft_result.geometry.part("head").formed_world_triangles) != before_triangles
        assert controller.committed_snapshot() == snapshot
        assert source_controls.status.get() == "Engine 預覽；未確認，不寫入專案。"

        active_angle = designer.bend_ui.controls[0]["angle"]
        supported_angle = active_angle.get()
        active_angle.set("-60")
        _settle(root)
        assert "WIRE_PULL_PART_FOLD_ANGLE_UNSUPPORTED" in source_controls.status.get()
        assert controller.committed_snapshot() == snapshot
        assert source_controls._preview[1] == draft
        active_angle.set(supported_angle)
        _settle(root)
        assert source_controls._pending_part_fold_edit is None
        assert source_controls._preview[1] == draft

        source_controls.confirm_button.invoke()
        root.update_idletasks()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed != snapshot
        confirmed_proposal, _ = api.restore_wire_pull_project_snapshot(confirmed)
        assert confirmed_proposal.spec.head_left_material_mm == left_material + 5
        assert api.wire_pull_rear_opening_bounds(confirmed_proposal) == (400, 150, 500, 210)
        assert confirmed_proposal.manual == proposal.manual
        assert api.inspect_wire_pull_saved_export(project).manufacturing_blocker == "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"

        designer.project_file_menu.invoke(1)  # The real Main File > Save route.
        root.update_idletasks()
        root.update()
        assert read_project(project)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kwargs: str(project))
        designer.project_file_menu.invoke(0)
        root.update_idletasks()
        root.update()
        assert controller.committed_snapshot() == confirmed
        _menu_choice(designer.part_choice_menu, "封頭")
        root.update_idletasks()
        root.update()
        reopened = api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=confirmed)
        )
        reopened_profile = tuple(
            (row["phase6_key"], row["len"], row.get("angle"))
            for row in designer.bend_ui.get_active_dict()["X"]
        )
        assert reopened_profile == tuple(
            (row["phase6_key"], row["len"], row.get("angle"))
            for row in reopened.geometry.part("head").x_profile
        )

        # A second staged edit is canceled through the existing shared control.
        cancel_core = designer.bend_ui.controls[1]["len"]
        saved_core = int(cancel_core.get())
        cancel_core.set(str(saved_core + 4))
        _settle(root)
        assert source_controls._preview is not None
        cancelled_spec = api.restore_wire_pull_project_snapshot(source_controls._preview[1])[0].spec
        assert cancelled_spec.width == confirmed_proposal.spec.width + 4
        cancelled_result = source_controls._preview[2]
        assert cancelled_result.geometry.part("head").x_profile[1]["len"] == reopened.geometry.part("head").x_profile[1]["len"] + 4
        assert tuple(cancelled_result.geometry.part("head").formed_world_triangles) != tuple(reopened.geometry.part("head").formed_world_triangles)
        assert source_controls.fields["width"].get() == str(float(cancelled_spec.width))
        assert designer._phase6_3d_display_mode == "single"
        assert __import__("fold_designer_bridge")._phase6_final_scene_view_request(designer).render_data.visible_part_keys == ("head",)
        assert controller.committed_snapshot() == confirmed
        source_controls.cancel_button.invoke()
        root.update_idletasks()
        root.update()
        assert controller.committed_snapshot() == confirmed
        assert source_controls._preview is None
        assert source_controls.fields["width"].get() == str(float(confirmed_proposal.spec.width))
        assert designer.bend_ui.get_active_dict()["X"][0]["len"] == reopened.geometry.part("head").x_profile[0]["len"]
    finally:
        if app is not None:
            try:
                if app.fold_designer_window is not None:
                    app.fold_designer_window.destroy()
            except Exception:
                pass
        try:
            if root.winfo_exists():
                root.destroy()
        except tk.TclError:
            pass
