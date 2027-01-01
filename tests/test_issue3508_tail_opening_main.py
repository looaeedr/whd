"""Tail opening is an Engine-owned source admitted by saved-export physics."""
from dataclasses import replace
from hashlib import sha256
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, write_project


TAIL_OPENING = "WIRE_PULL:tail:outer:cover_opening"
TAIL_EXPORT_BLOCKER = "WIRE_PULL_TAIL_COVER_JOINT_UNVERIFIED"


def _fingerprints(folder):
    return {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in folder.glob("*.dxf")
    }


def _interior_operator_bounds(part, face):
    """Explicit operator fixture, not a product default or inferred margin."""
    bounds = (90., 70., 150., 110.)
    u0, v0, u1, v1 = face.flat_bounds
    assert u0 <= bounds[0] < bounds[2] <= u1
    assert v0 <= bounds[1] < bounds[3] <= v1
    return bounds


def _seed_four_dxfs(project, folder):
    receipt = api.inspect_wire_pull_saved_export(project)
    assert receipt.manufacturing_blocker is None
    outputs = api.save_wire_pull_saved_project_dxf(
        project, folder, expected_source_sha256=receipt.source_sha256,
    )
    assert set(outputs) == {"box_body", "head", "tail", "lid"}
    return _fingerprints(folder)


def test_tail_opening_uses_canonical_outer_material_persists_and_exports(tmp_path):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(300., 150.), source_type="MANUAL_TEST")
    mark = replace(hole, layer="MARKING", diameter=2., offset=Vec2(360., 180.))
    proposal = api.propose_wire_pull_holes(spec, manual=(("tail", (hole, mark)),))
    assert not proposal.conflicts
    base_snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    topology = api.resolve_standard_cabinet_topology(spec)
    tail = topology.part("tail")
    face = next(face for face in tail.mounting_faces if face.face_id == "outer")
    bounds = _interior_operator_bounds(tail, face)

    candidate = api.set_wire_pull_tail_opening(proposal, flat_bounds=bounds)
    assert not candidate.conflicts
    manual = dict(candidate.manual)
    openings = tuple(feature for feature in manual["tail"]
                     if feature.source_type == TAIL_OPENING)
    assert len(openings) == 1
    assert tuple(f for f in manual["tail"] if f.source_type != TAIL_OPENING) == (hole, mark)
    assert candidate.members == proposal.members
    assert face.outward_normal == (0, -1, 0)
    assert openings[0].layer == "CUTTING"
    assert api.wire_pull_tail_opening_bounds(candidate) == pytest.approx(bounds)

    candidate_snapshot = api.build_wire_pull_project_snapshot(candidate.spec, candidate)
    restored, restored_renders = api.restore_wire_pull_project_snapshot(candidate_snapshot)
    assert api.wire_pull_tail_opening_bounds(restored) == pytest.approx(bounds)
    resolved = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=candidate_snapshot),
    )
    assert TAIL_EXPORT_BLOCKER in resolved.diagnostics.warnings
    base_renders = dict(api.restore_wire_pull_project_snapshot(base_snapshot)[1])
    candidate_renders = dict(restored_renders)
    assert tuple(base_renders) == tuple(candidate_renders) == (
        "box_body", "head", "tail", "lid",
    )
    for key in ("box_body", "head", "lid"):
        assert candidate_renders[key] == base_renders[key]
    assert candidate_renders["tail"].material.area == pytest.approx(
        base_renders["tail"].material.area
        - (bounds[2] - bounds[0]) * (bounds[3] - bounds[1]),
    )
    base_topology = api.confirm_wire_pull_hole_topology(
        spec, proposal, manual=proposal.manual,
    )
    opened_topology = api.confirm_wire_pull_hole_topology(
        spec, restored, manual=restored.manual,
    )
    assert opened_topology.joint_graph == base_topology.joint_graph
    assert tuple(part.part_key for part in opened_topology.parts) == (
        "box_body", "head", "tail", "lid",
    )
    assert not opened_topology.manufacturing_verified
    assert opened_topology.part("tail").world_triangles != base_topology.part("tail").world_triangles
    assert opened_topology.part("tail").mounting_faces == base_topology.part("tail").mounting_faces
    print("TAIL", face, "AREA", base_renders["tail"].material.area, candidate_renders["tail"].material.area, "TRIANGLES", len(base_topology.part("tail").world_triangles), len(opened_topology.part("tail").world_triangles))
    for key in ("box_body", "head", "lid"):
        assert opened_topology.part(key) == base_topology.part(key)
    with pytest.raises(ValueError, match="TAIL_OPENING_OWNER_INVALID"):
        api.propose_wire_pull_holes(spec, manual=(("head", (openings[0],)),))
    for bad in ((290, 140, 310, 160), (350, 170, 370, 190)):
        with pytest.raises(ValueError, match="TAIL_OPENING_MATERIAL_CONFLICT"):
            api.set_wire_pull_tail_opening(proposal, flat_bounds=bad)
    assert api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_tail_opening(candidate, flat_bounds=None)) == base_snapshot
    both = api.set_wire_pull_head_opening(candidate, flat_bounds=(200.,70.,250.,110.))
    kwargs = dict(manual=both.manual, overrides=both.overrides, additions=both.additions, sizes=both.sizes, removed=both.removed)
    retained = api.propose_wire_pull_holes_with_openings(spec, both.options, rear_bounds=None, right_bounds=None, **kwargs)
    assert retained == both
    cleared = api.propose_wire_pull_holes_with_openings(spec, both.options, rear_bounds=None, right_bounds=None, tail_bounds=None, **kwargs)
    assert api.wire_pull_head_opening_bounds(cleared) == (200.,70.,250.,110.)
    assert api.wire_pull_tail_opening_bounds(cleared) is None
    assert dict(cleared.manual)["tail"] == (hole, mark)

    with pytest.raises(ValueError, match="WIRE_PULL_TAIL_OPENING_MATERIAL_CONFLICT"):
        api.set_wire_pull_tail_opening(
            proposal,
            flat_bounds=(face.flat_bounds[0] - 1, bounds[1], bounds[2], bounds[3]),
        )

    source_path = write_project(tmp_path / "standard.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": base_snapshot,
    })
    old_dxfs = tmp_path / "existing-four-piece-dxfs"
    old_dxfs.mkdir()
    previous = _seed_four_dxfs(source_path, old_dxfs)
    candidate_path = write_project(tmp_path / "tail-opening.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": candidate_snapshot,
    })
    receipt = api.inspect_wire_pull_saved_export(candidate_path)
    assert receipt.manufacturing_blocker is None
    outputs = api.save_wire_pull_saved_project_dxf(
        candidate_path, tmp_path / "formal-tail-opening-dxfs",
        expected_source_sha256=receipt.source_sha256,
    )
    assert set(outputs) == {"box_body", "head", "tail", "lid"}
    for path in outputs.values():
        doc = ezdxf.readfile(path)
        assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
    p1_tail = ezdxf.readfile(old_dxfs / "tail.dxf")
    opened_tail = ezdxf.readfile(outputs["tail"])
    p1_entities = tuple(p1_tail.modelspace())
    opened_entities = tuple(opened_tail.modelspace())
    p1_cuts = tuple(e for e in p1_entities if e.dxf.layer == "CUTTING")
    opened_cuts = tuple(e for e in opened_entities if e.dxf.layer == "CUTTING")
    assert len(opened_cuts) == len(p1_cuts) + 1
    assert sum(e.dxftype() == "CIRCLE" for e in opened_cuts) == sum(
        e.dxftype() == "CIRCLE" for e in p1_cuts
    )
    p1_marks = tuple(e for e in p1_entities if e.dxf.layer == "MARKING")
    opened_marks = tuple(e for e in opened_entities if e.dxf.layer == "MARKING")
    assert p1_marks and len(opened_marks) == len(p1_marks)
    assert _fingerprints(old_dxfs) == previous
    print("DIRECT_FORMAL_EXPORT", outputs, "TAIL hole/mark preserved; P1 files unchanged", previous)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_main_tail_opening_cancel_confirm_save_open_and_formal_export(tmp_path, monkeypatch, caplog):
    import gui
    from phase6_project_file import read_project

    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(300., 150.), source_type="MANUAL_TEST")
    mark = replace(hole, layer="MARKING", diameter=2., offset=Vec2(360., 180.))
    proposal = api.propose_wire_pull_holes(spec, manual=(("tail", (hole, mark)),))
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    source_path = write_project(tmp_path / "standard.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": snapshot,
    })
    old_dxfs = tmp_path / "existing-four-piece-dxfs"
    old_dxfs.mkdir()
    previous = _seed_four_dxfs(source_path, old_dxfs)
    formal_dxfs = tmp_path / "main-tail-formal-dxfs"

    root = tk.Tk()
    callback_errors, messages, infos, directory_dialogs = [], [], [], []
    root.report_callback_exception = lambda *_args: callback_errors.append(_args[1])
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: messages.append(args))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **_kw: infos.append(args))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(source_path))
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        if not designer.parameter_settings_window.winfo_viewable():
            designer.parameter_lock_button.invoke()
            root.update()
        assert controls.frame.winfo_viewable()
        assert controls.controller is controller
        assert controller.committed_snapshot() == snapshot
        assert controls.tail_face_bounds.get().startswith("封尾下面範圍：")

        labels = tuple(controls._mesh_face_selector["values"])
        tail_index = labels.index("封尾下面")
        controls._mesh_face_selector.current(tail_index)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        assert controls._mesh_selected_face == ("tail", "outer")
        assert controls.tail_opening_enabled.get()
        assert not controls.head_opening_enabled.get()
        assert tuple(var.get() for var in controls.tail_opening_fields.values()) == ("",) * 4
        # All blanks now use FW; a partial manual override still fails closed.
        controls._opening_manual_override.set(True)
        controls._sync_opening_override_visibility()
        controls.tail_opening_fields["left"].set("40")
        controls.preview_button.invoke()
        root.update()
        assert '封尾下面' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_TAIL_OPENING_BOUNDS_REQUIRED' in caplog.text
        assert controller.committed_snapshot() == snapshot

        geometry = designer._phase6_committed_source_result.geometry
        tail = geometry.part("tail")
        face = next(face for face in tail.mounting_faces if face.face_id == "outer")
        bounds = _interior_operator_bounds(tail, face)
        # Real Tk canvas click on the actual tail face.
        controls._mesh_cancel_face_button.invoke()
        root.update()
        from mpl_toolkits.mplot3d import proj3d
        axis = controls.axis
        axis.view_init(elev=-65, azim=35, vertical_axis="y")
        view = axis.figure.canvas
        view.draw()
        u0,v0,u1,v1 = face.flat_bounds
        point = tuple(a+(u1-u0)/2*b+(v1-v0)/2*c for a,b,c in zip(face.world_origin,face.u_direction,face.v_direction))
        x,y,_ = proj3d.proj_transform(*point,axis.get_proj())
        x,y = axis.transData.transform((x,y))
        widget = view.get_tk_widget()
        x,y = round(x), widget.winfo_height()-round(y)
        widget.event_generate("<ButtonPress-1>", x=x,y=y)
        widget.event_generate("<ButtonRelease-1>", x=x,y=y)
        root.update()
        assert controls._mesh_selected_face == ("tail", "outer")
        assert controls.tail_opening_enabled.get()
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.tail_opening_fields[key].set(str(value))
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None
        preview_snapshot = controls._preview[1]
        expected = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_tail_opening(proposal, flat_bounds=bounds))
        assert preview_snapshot == expected
        assert designer._phase6_committed_source_result.geometry == api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=expected)).geometry
        assert controller.committed_snapshot() == snapshot
        assert api.wire_pull_tail_opening_bounds(
            api.restore_wire_pull_project_snapshot(preview_snapshot)[0],
        ) == pytest.approx(bounds)

        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == snapshot
        assert api.wire_pull_tail_opening_bounds(controls.proposal) is None
        assert _fingerprints(old_dxfs) == previous

        controls._mesh_face_selector.current(tail_index)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.tail_opening_fields[key].set(str(value))
        controls.confirm_button.invoke()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed == expected
        assert controls._mesh_selected_face == ("tail", "outer")
        assert api.wire_pull_tail_opening_bounds(controls.proposal) == pytest.approx(bounds)

        saved_path = tmp_path / "main-tail-opening.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_path)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller is controller
        assert controller.committed_snapshot() == confirmed
        assert api.wire_pull_tail_opening_bounds(controls.proposal) == pytest.approx(bounds)
        assert tuple(float(var.get()) for var in controls.tail_opening_fields.values()) == pytest.approx(bounds)

        monkeypatch.setattr(
            filedialog, "askdirectory",
            lambda **kw: directory_dialogs.append(kw) or str(formal_dxfs),
        )
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert not messages, messages
        assert len(directory_dialogs) == 1
        assert infos and "已輸出 4 件" in infos[-1][1]
        outputs = {path.stem: path for path in formal_dxfs.glob("*.dxf")}
        assert set(outputs) == {"box_body", "head", "tail", "lid"}
        for path in outputs.values():
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
        assert _fingerprints(old_dxfs) == previous
        controls.tail_opening_enabled.set(False)
        controls.confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == snapshot
        assert dict(controls.proposal.manual)["tail"] == (hole, mark)
        print("MAIN_TAIL_CLICK_PREVIEW_CANCEL_CONFIRM_SAVE_OPEN_CLEAR_PASS",
              sorted(outputs), "mm/audit=0; P1 files unchanged", previous)
    finally:
        root.destroy()
