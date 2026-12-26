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
        assert source_controls.status.get() == "此板件目前只支援既有直角折彎，請恢復原折彎角度後再預覽。"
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
        assert api.inspect_wire_pull_saved_export(project).manufacturing_blocker is None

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

        # Formal output remains the saved pre-edit source. Reopen actual DXFs
        # and compare their bytes/stamps after a rejected single-side edit.
        from hashlib import sha256
        import ezdxf
        receipt = api.inspect_wire_pull_saved_export(project)
        assert receipt.manufacturing_blocker is None
        output = tmp_path / "before-body-fold"
        api.save_wire_pull_saved_project_dxf(project, output, expected_source_sha256=receipt.source_sha256)
        old_dxf = {f: (sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns)
                   for f in output.glob("*.dxf")}
        assert len(old_dxf)==4
        assert all(ezdxf.readfile(f).units==4 and not ezdxf.readfile(f).audit().errors for f in old_dxf)
        saved_stamp=(sha256(project.read_bytes()).hexdigest(),project.stat().st_mtime_ns)
        _menu_choice(designer.part_choice_menu, "箱身")
        root.update_idletasks(); root.update()
        rows=designer.bend_ui.get_active_dict()["X"]
        left_index=next(i for i,row in enumerate(rows) if row.get("phase6_key")=="left")
        control=designer.bend_ui.controls[left_index]["len"]
        original=control.get()
        control.set(str(float(original)+4))
        _settle(root)
        assert source_controls.status.get()=="此尺寸無法獨立變更，請核對相連板件尺寸與原折彎資料後再預覽。"
        assert controller.committed_snapshot()==confirmed
        assert source_controls._preview is None
        assert (sha256(project.read_bytes()).hexdigest(),project.stat().st_mtime_ns)==saved_stamp
        assert all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==v for f,v in old_dxf.items())
        control.set(original)
        _settle(root)
        source_controls.cancel_button.invoke()
        root.update_idletasks(); root.update()
        assert controller.committed_snapshot()==confirmed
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


@pytest.mark.parametrize("raw,expected", [
    ("WIRE_PULL_PART_FOLD_ANGLE_UNSUPPORTED", "此板件目前只支援既有直角折彎，請恢復原折彎角度後再預覽。"),
    ("WIRE_PULL_PART_DIMENSION_SOURCE_UNSUPPORTED", "此尺寸無法獨立變更，請核對相連板件尺寸與原折彎資料後再預覽。"),
    ("WIRE_PULL_PART_FOLD_TOPOLOGY_UNSUPPORTED", "目前不能增加、刪除或改變原折彎分段，請恢復原板件折彎資料。"),
    ("WIRE_PULL_INVALID_DIMENSION: left", "折彎尺寸無效，請輸入有效的正數料長，並核對相連板件。"),
    ("UNRECOGNIZED_FOLD_CODE", "無法預覽板件折彎變更，請核對原板件、尺寸與角度後再試。"),
])
def test_fold_presenter_uses_precise_operator_text_and_keeps_engine_diagnostic(raw,expected,caplog):
    from gui_modules.application.wire_pull_operator_copy import part_fold_error_text
    observed=part_fold_error_text(ValueError(raw))
    assert observed==expected and raw not in observed
    assert raw in caplog.text
