"""Real Primary Main workflow for Engine-owned left split openings."""
from dataclasses import replace
from hashlib import sha256
import os
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


pytestmark = [
    pytest.mark.requires_tk_display,
    pytest.mark.skipif(
        sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
        reason="requires native Tk display",
    ),
]


def _source():
    spec = WirePullBoxSpec(637.0, 411.0, 223.0, 3.0)
    options = replace(
        api.wire_pull_default_hole_options(), fixed=False, seal=False, anchor=False,
    )
    anchor = FeatureAnchor.ABSOLUTE_FINISHED_FACE
    hole = CircleFeature(8.0, anchor, Vec2(132.5, 125.5))
    marking = CircleFeature(2.0, anchor, Vec2(175.0, 200.0), layer="MARKING")
    plain = api.propose_wire_pull_holes(
        spec, options, manual=(("box_body", (hole, marking)),),
    )
    assert not plain.conflicts
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400.0, 150.0, 500.0, 210.0),
        manual=plain.manual, overrides=plain.overrides,
        additions=plain.additions, removed=plain.removed, sizes=plain.sizes,
    )
    assert not proposal.conflicts
    return api.build_wire_pull_project_snapshot(spec, proposal), proposal


def _enter_two_openings(controls):
    rows = (
        ("main-slice-a", (45, 270, 75, 320)),
        ("main-slice-b", (85, 270, 105, 320)),
    )
    for variables, (opening_id, bounds) in zip(controls.rows, rows):
        variables["id"].set(opening_id)
        for key, value in zip(("u0", "v0", "u1", "v1"), bounds):
            variables[key].set(str(value))
    return rows


def _opening_path(line):
    return tuple(line.get_xdata()), tuple(line.get_ydata())


def _dxf_files(folder):
    return {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in Path(folder).glob("*.dxf")
    }


def test_primary_main_split_preview_cancel_confirm_save_open_2d_3d_and_export_gate(
    tmp_path, monkeypatch, caplog,
):
    from gui import Phase6PrimaryApplication

    source, original_proposal = _source()
    source_path = write_project(tmp_path / "ordinary.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": source,
    })
    errors = []
    messages = []
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    root.report_callback_exception = lambda *args: errors.append(args)
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **kwargs: messages.append(args))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **kwargs: messages.append(args))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        menu = designer.project_file_menu
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kwargs: str(source_path))
        menu.invoke(0)
        root.update()

        source_controls = designer._wire_pull_source_controls
        split_controls = designer._wire_pull_split_controls
        assert split_controls.applicable
        assert not split_controls.preview_pending
        assert controller.committed_snapshot() == source
        assert api.wire_pull_rear_opening_bounds(
            api.restore_wire_pull_project_snapshot(controller.committed_snapshot())[0],
        ) == (400.0, 150.0, 500.0, 210.0)

        opening_rows = _enter_two_openings(split_controls)
        committed_result = designer._phase6_committed_source_result
        prior_split_render = split_controls._render_data
        original_present_result = split_controls._present_result
        fail_once = [True]

        def fail_after_partial_assembly_update(proposal, result):
            original_present_result(proposal, result)
            if fail_once[0]:
                fail_once[0] = False
                raise RuntimeError("injected Main preview presentation failure")

        monkeypatch.setattr(
            split_controls, "_present_result", fail_after_partial_assembly_update,
        )
        assert not split_controls.preview()
        root.update()
        assert controller.committed_snapshot() == source
        assert not split_controls.preview_pending
        assert source_controls._preview is None
        assert not source_controls._dirty
        assert getattr(source_controls, "_split_preview_owner", None) is None
        assert designer._phase6_committed_source_result is committed_result
        assert split_controls._render_data is prior_split_render
        assert not errors, errors
        monkeypatch.setattr(split_controls, "_present_result", original_present_result)

        assert split_controls.preview()
        root.update()
        assert not errors, errors
        assert controller.committed_snapshot() == source
        assert split_controls.preview_pending
        assert source_controls._dirty
        assert source_controls._split_preview_owner is split_controls
        assert isinstance(source_controls._preview, tuple)
        assert len(source_controls._preview) == 3
        assert source_controls._preview[0] is split_controls._preview["proposal"]
        assert source_controls._preview[2] is split_controls._preview["result"]
        candidate = source_controls._preview[1]
        assert api.project_wire_pull_left_split_openings(candidate) == (
            ("main-slice-a", (45.0, 270.0, 75.0, 320.0)),
            ("main-slice-b", (85.0, 270.0, 105.0, 320.0)),
        )
        assert set(split_controls.opening_artists) == {row[0] for row in opening_rows}

        # A native entry must not diverge from the preview about to be confirmed.
        from tkinter import ttk
        u0_entry = next(widget for widget in split_controls.frame.grid_slaves(
            row=2, column=1,
        ) if isinstance(widget, ttk.Entry))
        assert u0_entry.instate(("disabled",))
        u0_entry.delete(0, tk.END)
        u0_entry.insert(0, "49")
        assert u0_entry.get() == "45"
        # A programmatic draft update may arrive despite the UI lock.
        split_controls.rows[0]["u0"].set("49")
        caplog.clear()
        split_controls.confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert split_controls.preview_pending
        assert "輸入已變更" in split_controls.status.get() and "重新預覽" in split_controls.status.get()
        assert "WIRE_PULL_" not in split_controls.status.get()
        assert "WIRE_PULL_LEFT_SPLIT_OPENING_DRAFT_CHANGED" in caplog.text
        split_controls.rows[0]["u0"].set("45")
        assert _opening_path(split_controls.opening_artists["main-slice-a"]) == (
            (45.0, 75.0, 75.0, 45.0, 45.0), (270.0, 270.0, 320.0, 320.0, 270.0),
        )

        output = tmp_path / "existing-output"
        output.mkdir()
        baseline_receipt = api.inspect_wire_pull_saved_export(source_path)
        assert baseline_receipt.manufacturing_blocker is None
        baseline_outputs = api.save_wire_pull_saved_project_dxf(
            source_path, output,
            expected_source_sha256=baseline_receipt.source_sha256,
        )
        assert tuple(baseline_outputs) == tuple(baseline_receipt.part_keys)
        for output_path in baseline_outputs.values():
            document = ezdxf.readfile(output_path)
            assert document.header["$INSUNITS"] == 4
            assert document.units == 4
            assert not document.audit().errors
        print("BASELINE REAL DXF", _dxf_files(output))
        old_files = _dxf_files(output)
        folder_dialogs = []
        monkeypatch.setattr(
            filedialog, "askdirectory",
            lambda **kwargs: folder_dialogs.append(kwargs) or str(output),
        )
        designer.output_export_button.invoke()
        root.update()
        assert folder_dialogs == []
        assert "確認或取消" in str(messages[-1]) and "儲存" in str(messages[-1])
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" not in str(messages[-1])
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" in caplog.text
        assert _dxf_files(output) == old_files

        assert split_controls.cancel()
        root.update()
        assert controller.committed_snapshot() == source
        assert not split_controls.preview_pending
        assert source_controls._preview is None
        assert not source_controls._dirty
        assert getattr(source_controls, "_split_preview_owner", None) is None
        assert designer._phase6_committed_source_result.geometry.part(
            "box_body",
        ).render_data.scene.primitives == dict(api.confirm_wire_pull_holes(
            original_proposal.spec, original_proposal, manual=original_proposal.manual,
        ))["box_body"].scene.primitives

        _enter_two_openings(split_controls)
        assert split_controls.preview()
        assert split_controls.confirm()
        root.update()
        assert not errors, errors
        committed = controller.committed_snapshot()
        assert committed != source
        assert api.project_wire_pull_left_split_openings(committed) == (
            ("main-slice-a", (45.0, 270.0, 75.0, 320.0)),
            ("main-slice-b", (85.0, 270.0, 105.0, 320.0)),
        )
        assert api.wire_pull_rear_opening_bounds(
            api.restore_wire_pull_project_snapshot(committed)[0],
        ) == (400.0, 150.0, 500.0, 210.0)

        body = designer._phase6_committed_source_result.geometry.part("box_body")
        scene = body.render_data.scene
        assert split_controls._render_data.scene is scene
        assert tuple(p for p in scene.primitives if p.layer == "BEND") == tuple(
            p for p in dict(api.confirm_wire_pull_holes(
                original_proposal.spec, original_proposal, manual=original_proposal.manual,
            ))["box_body"].scene.primitives if p.layer == "BEND"
        )
        assert any(p.layer == "MARKING" for p in scene.primitives)
        assert set(split_controls.opening_artists) == {"main-slice-a", "main-slice-b"}

        saved_path = tmp_path / "split-saved.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kwargs: str(saved_path))
        menu.invoke(2)
        root.update()
        assert saved_path.exists()
        assert read_project(saved_path)["snapshot"] == committed
        receipt = api.inspect_wire_pull_saved_export(saved_path)
        assert receipt.manufacturing_blocker == "WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY"

        old_controls = split_controls
        old_children = len(split_controls.frame.winfo_children())
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kwargs: str(saved_path))
        menu.invoke(0)
        root.update()
        assert not errors, errors
        assert controller.committed_snapshot() == committed
        assert designer._wire_pull_split_controls is old_controls
        assert len(old_controls.frame.winfo_children()) == old_children
        assert old_controls.applicable and not old_controls.preview_pending
        assert source_controls._preview is None
        assert not source_controls._dirty
        assert getattr(source_controls, "_split_preview_owner", None) is None
        assert tuple(old_controls.opening_list.get(0, tk.END)) == (
            "main-slice-a  U 45…75；V 270…320",
            "main-slice-b  U 85…105；V 270…320",
        )

        # Opening the saved source while a withdrawal preview is pending must
        # discard the candidate tuple and retain the saved two-opening source.
        old_controls.opening_list.selection_set(0)
        old_controls.remove_button.invoke()
        root.update()
        assert old_controls.preview_pending
        assert source_controls._split_preview_owner is old_controls
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kwargs: str(saved_path))
        menu.invoke(0)
        root.update()
        assert not old_controls.preview_pending
        assert source_controls._preview is None
        assert not source_controls._dirty
        assert getattr(source_controls, "_split_preview_owner", None) is None
        assert controller.committed_snapshot() == committed
        assert set(old_controls.opening_artists) == {"main-slice-a", "main-slice-b"}

        # The 2D artists consume the exact saved Main Engine RenderData scene.
        body = designer._phase6_committed_source_result.geometry.part("box_body")
        assert old_controls._render_data.scene is body.render_data.scene
        assert tuple(old_controls.opening_artists) == ("main-slice-a", "main-slice-b")
        for opening_id, bounds in api.project_wire_pull_left_split_openings(committed):
            u0, v0, u1, v1 = bounds
            assert _opening_path(old_controls.opening_artists[opening_id]) == (
                (u0, u1, u1, u0, u0), (v0, v0, v1, v1, v0),
            )

        # The existing Main assembly 3D renderer publishes the identical
        # Engine world triangles; no GUI mesh is built for these openings.
        import fold_designer_bridge as bridge
        adapter = bridge._phase6_final_scene_adapter(designer)
        request = adapter.build_request()
        assert request.part_key == "assembly"
        renderer = adapter.renderer
        renderer.renderer.ax3d.view_init(elev=20, azim=270, vertical_axis="y")
        body_artist_meshes = [
            triangles for artist, part_key in renderer._hole_pick_artists
            if part_key == "box_body"
            for triangles in (renderer._formed_pick_meshes[artist],)
        ]
        assert body_artist_meshes and tuple(body_artist_meshes[0]) == tuple(body.formed_world_triangles)
        renderer.renderer.ax3d.figure.canvas.draw()

        evidence_dir = Path(os.environ.get("WHD3509_MAIN_EVIDENCE_DIR", tmp_path))
        evidence_dir.mkdir(parents=True, exist_ok=True)
        before_2d_path = evidence_dir / "whd3509-main-left-split-before-withdrawal-2d.png"
        old_controls.figure.savefig(before_2d_path, dpi=150)
        before_3d_path = evidence_dir / "whd3509-main-left-split-before-withdrawal-3d.png"
        renderer.renderer.ax3d.figure.savefig(before_3d_path, dpi=130)
        assert before_2d_path.stat().st_size > 0
        assert before_3d_path.stat().st_size > 0

        # Selectively withdraw one ID through the same Main controls. The
        # preview is transactional and leaves the other Engine opening intact.
        old_controls.opening_list.selection_set(0)
        old_controls.remove_button.invoke()
        root.update()
        assert controller.committed_snapshot() == committed
        assert old_controls.preview_pending
        assert set(old_controls.opening_artists) == {"main-slice-b"}
        old_controls.confirm_button.invoke()
        root.update()
        after_withdrawal = controller.committed_snapshot()
        assert api.project_wire_pull_left_split_openings(after_withdrawal) == (
            ("main-slice-b", (85.0, 270.0, 105.0, 320.0)),
        )
        assert api.wire_pull_rear_opening_bounds(
            api.restore_wire_pull_project_snapshot(after_withdrawal)[0],
        ) == (400.0, 150.0, 500.0, 210.0)

        after_path = tmp_path / "split-after-withdrawal.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kwargs: str(after_path))
        menu.invoke(2)
        root.update()
        assert read_project(after_path)["snapshot"] == after_withdrawal
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kwargs: str(after_path))
        menu.invoke(0)
        root.update()
        assert not errors, errors
        assert controller.committed_snapshot() == after_withdrawal
        assert designer._wire_pull_split_controls is old_controls
        assert set(old_controls.opening_artists) == {"main-slice-b"}
        assert tuple(old_controls.opening_list.get(0, tk.END)) == (
            "main-slice-b  U 85…105；V 270…320",
        )

        after_body = designer._phase6_committed_source_result.geometry.part("box_body")
        after_render = after_body.render_data
        assert old_controls._render_data.scene is after_render.scene
        after_cutting = tuple(
            primitive for primitive in after_render.scene.primitives
            if primitive.layer == "CUTTING" and getattr(primitive, "closed", False)
            and getattr(primitive, "semantic_id", None) != "OUTER_BOUNDARY"
        )
        assert len(after_cutting) == 2  # original rear opening plus the surviving left opening
        assert any(p.layer == "MARKING" for p in after_render.scene.primitives)
        assert tuple(p for p in after_render.scene.primitives if p.layer == "BEND") == tuple(
            p for p in scene.primitives if p.layer == "BEND"
        )

        after_adapter = bridge._phase6_final_scene_adapter(designer)
        after_request = after_adapter.build_request()
        after_renderer = after_adapter.renderer
        after_renderer.renderer.ax3d.view_init(elev=20, azim=270, vertical_axis="y")
        after_body_meshes = [
            triangles for artist, part_key in after_renderer._hole_pick_artists
            if part_key == "box_body"
            for triangles in (after_renderer._formed_pick_meshes[artist],)
        ]
        assert after_request.part_key == "assembly"
        assert after_body_meshes and tuple(after_body_meshes[0]) == tuple(after_body.formed_world_triangles)
        after_renderer.renderer.ax3d.figure.canvas.draw()
        after_2d_path = evidence_dir / "whd3509-main-left-split-after-withdrawal-2d.png"
        old_controls.figure.savefig(after_2d_path, dpi=150)
        after_3d_path = evidence_dir / "whd3509-main-left-split-after-withdrawal-3d.png"
        after_renderer.renderer.ax3d.figure.savefig(after_3d_path, dpi=130)
        assert after_2d_path.stat().st_size > 0
        assert after_3d_path.stat().st_size > 0

        # Click the real Main DXF button after Save/Open; it must refuse before
        # the chooser and preserve an existing output byte-for-byte.
        monkeypatch.setattr(
            filedialog, "askdirectory",
            lambda **kwargs: folder_dialogs.append(kwargs) or str(output),
        )
        designer.output_export_button.invoke()
        root.update()
        assert folder_dialogs == []
        assert "獨立開口" in str(messages[-1]) and "不可正式出圖" in str(messages[-1])
        assert "WIRE_PULL_" not in str(messages[-1])
        assert "WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY" in caplog.text
        assert _dxf_files(output) == old_files
        old_controls.opening_list.selection_set(0)
        old_controls.remove_button.invoke()
        old_controls.confirm_button.invoke()
        root.update()
        assert not api.project_wire_pull_left_split_openings(controller.committed_snapshot())
        assert "已撤除全部" in old_controls.status.get() and "不可正式出圖" not in old_controls.status.get()
        assert _dxf_files(output) == old_files and not errors
    finally:
        root.destroy()


def test_primary_main_independent_covers_select_preview_save_and_withdraw(tmp_path, monkeypatch, caplog):
    """Real Main ray selection followed by the source-only cover transaction."""
    from matplotlib.backend_bases import MouseEvent
    from mpl_toolkits.mplot3d import proj3d
    from gui import Phase6PrimaryApplication

    source, _ = _source()
    ordinary_path = tmp_path / 'original-no-covers.p6fold'
    write_project(ordinary_path, {'schema': PROJECT_SCHEMA, 'snapshot': source})
    receipt = api.inspect_wire_pull_saved_export(ordinary_path)
    output = tmp_path / 'existing-dxf'
    api.save_wire_pull_saved_project_dxf(ordinary_path, output,
                                          expected_source_sha256=receipt.source_sha256)
    existing_dxf = _dxf_files(output)
    assert existing_dxf
    openings = (('slice-a', (45, 270, 75, 320)), ('slice-b', (85, 270, 105, 320)))
    source = api.edit_wire_pull_left_split_openings_source(
        source, identity=('box_body', 'left'), openings=openings, expected_snapshot=source)
    source_path = tmp_path / 'split-base.p6fold'
    write_project(source_path, {'schema': PROJECT_SCHEMA, 'snapshot': source})
    raw = source_path.read_bytes()
    errors, messages = [], []
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    root.report_callback_exception = lambda *args: errors.append(args)
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kw: messages.append(args))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        menu = designer.project_file_menu

        def load(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kwargs: str(path))
            menu.invoke(0)
            root.update()
            assert Path(controller.project_path) == path, messages

        load(source_path)
        controls = designer._wire_pull_source_controls
        controls.assembly_cover_mode_button.invoke()
        axis = controls.axis
        canvas = axis.figure.canvas
        axis.view_init(elev=0, azim=180)
        canvas.draw()
        face = ('box_body', 'left')
        for y, z in ((-100, 0), (0, 0), (100, -30), (-20, 40)):
            u, v, _ = proj3d.proj_transform(-318.5, y, z, axis.get_proj())
            x, py = axis.transData.transform((u, v))
            for name in ('button_press_event', 'button_release_event'):
                canvas.callbacks.process(name, MouseEvent(name, canvas, x, py, button=1))
            if controls._mesh_selected_face == face:
                break
        assert controls._mesh_selected_face == face

        good = 'slice-a,37,258,79.5,332,1;slice-b,80.5,258,114,332,4'
        for left,right,token,phrase in ((81,79,'PAIR_PENETRATION','重疊'),(80,80,'PAIR_CLEARANCE_UNVERIFIED','間隙')):
            controls.independent_cover_placements.set(
                f'slice-a,37,258,{left},332,3;slice-b,{right},258,114,332,3')
            caplog.clear()
            controls.independent_cover_preview_button.invoke()
            root.update()
            assert controls._preview is None and controller.committed_snapshot() == source
            status=controls.status.get()
            assert phrase in status and '重新' in status and 'WIRE_PULL_' not in status
            assert 'WIRE_PULL_INDEPENDENT_COVER_'+token in caplog.text
            assert source_path.read_bytes()==raw and _dxf_files(output)==existing_dxf
        controls.independent_cover_placements.set(good)
        controls.assembly_cover_preview_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert controls._preview is not None
        assert set(designer.designer_workspace.available_parts) >= {
            'left_independent_cover:slice-a', 'left_independent_cover:slice-b'}
        controls.independent_cover_placements.set(good.replace('79.5', '79'))
        controls.independent_cover_confirm_button.invoke()
        assert controller.committed_snapshot() == source
        controls.independent_cover_cancel_button.invoke()
        assert controller.committed_snapshot() == source and controls._preview is None
        assert source_path.read_bytes() == raw

        axis.view_init(elev=0, azim=180)
        canvas.draw()
        for y, z in ((-100, 0), (0, 0), (100, -30), (-20, 40)):
            u, v, _ = proj3d.proj_transform(-318.5, y, z, axis.get_proj())
            x, py = axis.transData.transform((u, v))
            for name in ('button_press_event', 'button_release_event'):
                canvas.callbacks.process(name, MouseEvent(name, canvas, x, py, button=1))
            if controls._mesh_selected_face == face:
                break
        assert controls._mesh_selected_face == face
        controls.independent_cover_placements.set(good)
        controls.independent_cover_preview_button.invoke()
        controls.independent_cover_confirm_button.invoke()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed['wire_pull_standard']['version'] == 14, controls.status.get()
        saved_path = tmp_path / 'double-cover-saved.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kwargs: str(saved_path))
        menu.invoke(2)
        root.update()
        assert read_project(saved_path)['snapshot'] == confirmed
        load(saved_path)
        assert api.project_wire_pull_left_independent_covers_check(controller.committed_snapshot()).opening_ids == (
            'slice-a', 'slice-b')
        assert len(designer._phase6_committed_source_result.geometry.parts) == 6
        for part in designer._phase6_committed_source_result.geometry.parts[-2:]:
            assert any(p.layer == 'CUTTING' for p in part.render_data.scene.primitives)
            assert part.formed_world_triangles
        choosers = []
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kwargs: choosers.append(kwargs))
        designer.output_export_button.invoke()
        root.update()
        assert not choosers
        assert '獨立蓋板' in str(messages[-1]) and '不可正式出圖' in str(messages[-1])
        assert 'WIRE_PULL_' not in str(messages[-1])
        assert 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY' in caplog.text
        assert _dxf_files(output) == existing_dxf
        assert controls._check_banner.winfo_ismapped()
        controls.independent_cover_remove_id.set('slice-a')
        controls.independent_cover_remove_button.invoke()
        controls.independent_cover_confirm_button.invoke()
        root.update()
        one = api.project_wire_pull_left_independent_covers_check(controller.committed_snapshot())
        assert one.opening_ids == ('slice-b',)
        assert len(designer._phase6_committed_source_result.geometry.parts) == 5
        assert source_path.read_bytes() == raw and not errors, errors
    finally:
        root.destroy()


def test_primary_main_saved_independent_cover_left_face_selection(tmp_path, monkeypatch):
    """The real v14 assembled covers must not erase the exposed host face picker."""
    from matplotlib.backend_bases import MouseEvent
    from mpl_toolkits.mplot3d import proj3d
    from gui import Phase6PrimaryApplication
    from test_issue3509_wire_pull_split_openings import _source as split_source, OPENINGS
    from test_issue3509_independent_cover_fixed_pairs import NARROW

    supplied = os.environ.get('WHD3509_SAVED_SPLIT')
    if supplied:
        base_path = Path(supplied)
        base = read_project(base_path)['snapshot']
    else:
        spec, proposal, _, _ = split_source()
        base = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(
            proposal, openings=OPENINGS))
        base_path = tmp_path / 'split.p6fold'
        write_project(base_path, {'schema': PROJECT_SCHEMA, 'snapshot': base})
    face = ('box_body', 'left')
    installed = api.confirm_wire_pull_left_independent_covers_check_source(
        base, expected_snapshot=base, identity=face, placements=NARROW)
    path = tmp_path / 'installed.p6fold'
    write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': installed})
    raw = {p: p.read_bytes() for p in (base_path, path)}
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    errors, messages = [], []
    root.report_callback_exception = lambda *args: errors.append(args)
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kw: messages.append(args))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        print('base_source_sha256', sha256(raw[base_path]).hexdigest())
        print('installed_source_sha256', sha256(raw[path]).hexdigest())
        observations = []
        for saved_path, snapshot in ((base_path, base), (path, installed)):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(saved_path))
            designer.project_file_menu.invoke(0)
            root.update()
            assert Path(controller.project_path) == saved_path, messages
            assert controller.committed_snapshot() == snapshot
            controls = designer._wire_pull_source_controls
            controls.assembly_cover_mode_button.invoke()
            geometry = designer._phase6_committed_source_result.geometry
            mount, = (f for f in geometry.part('box_body').mounting_faces if f.face_id == 'left')
            print('version', snapshot['wire_pull_standard']['version'], 'parts', tuple(p.part_key for p in geometry.parts))
            print('left_mount', mount)
            print('api_faces', api.wire_pull_selectable_face_ids(geometry), 'gui_faces', controls._identities)
            print('left_render_owner', api.wire_pull_selectable_face_render_part(geometry, face),
                  'left_triangle_count', len(api.wire_pull_body_outer_face_triangle_indices(geometry, face)))
            ray = api.pick_wire_pull_selectable_face(geometry, (-1000., -100., 0.), (1., 0., 0.))
            print('same_world_ray', ray)
            axis = controls.axis
            canvas = axis.figure.canvas
            axis.view_init(elev=0, azim=180)
            canvas.draw()
            x, y, _ = proj3d.proj_transform(-318.5, -100., 0., axis.get_proj())
            px, py = axis.transData.transform((x, y))
            event = MouseEvent('button_release_event', canvas, px, py, button=1)
            hit = designer.final_scene_view.pick_visible_part(event)
            for name in ('button_press_event', 'button_release_event'):
                canvas.callbacks.process(name, MouseEvent(name, canvas, px, py, button=1))
            root.update()
            print('rendered_hit', hit, 'main_selected', controls._mesh_selected_face)
            assert hit == 'box_body'
            assert controller.committed_snapshot() == snapshot
            observations.append((ray, controls._mesh_selected_face))
        assert all(p.read_bytes() == data for p, data in raw.items())
        assert not errors, errors
        assert observations[0] == (face, face)
        assert observations[1] == (face, face), 'v14 excludes real exposed host from public face picker'
    finally:
        root.destroy()
