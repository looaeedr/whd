"""Head opening is an Engine-owned source admitted by saved-export physics."""
from hashlib import sha256
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, write_project


HEAD_OPENING = "WIRE_PULL:head:outer:cover_opening"
HEAD_EXPORT_BLOCKER = "WIRE_PULL_HEAD_COVER_JOINT_UNVERIFIED"


def _fingerprints(folder):
    return {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in folder.glob("*.dxf")
    }


def _interior_operator_bounds(part, face):
    """Make a small test operator input inside this source's actual material."""
    material = part.render_data.material
    point = material.representative_point()
    half = point.distance(material.boundary) / 4
    bounds = (point.x - half, point.y - half, point.x + half, point.y + half)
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


def test_head_opening_uses_canonical_outer_material_persists_and_exports(tmp_path):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    assert not proposal.conflicts
    base_snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    topology = api.resolve_standard_cabinet_topology(spec)
    head = topology.part("head")
    face = next(face for face in head.mounting_faces if face.face_id == "outer")
    bounds = _interior_operator_bounds(head, face)

    candidate = api.set_wire_pull_head_opening(proposal, flat_bounds=bounds)
    assert not candidate.conflicts
    manual = dict(candidate.manual)
    openings = tuple(feature for feature in manual["head"]
                     if feature.source_type == HEAD_OPENING)
    assert len(openings) == 1
    assert openings[0].layer == "CUTTING"
    assert api.wire_pull_head_opening_bounds(candidate) == pytest.approx(bounds)

    candidate_snapshot = api.build_wire_pull_project_snapshot(candidate.spec, candidate)
    restored, restored_renders = api.restore_wire_pull_project_snapshot(candidate_snapshot)
    assert api.wire_pull_head_opening_bounds(restored) == pytest.approx(bounds)
    resolved = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=candidate_snapshot),
    )
    assert HEAD_EXPORT_BLOCKER in resolved.diagnostics.warnings
    base_renders = dict(api.restore_wire_pull_project_snapshot(base_snapshot)[1])
    candidate_renders = dict(restored_renders)
    assert tuple(base_renders) == tuple(candidate_renders) == (
        "box_body", "head", "tail", "lid",
    )
    for key in ("box_body", "tail", "lid"):
        assert candidate_renders[key] == base_renders[key]
    assert candidate_renders["head"].material.area == pytest.approx(
        base_renders["head"].material.area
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

    with pytest.raises(ValueError, match="WIRE_PULL_HEAD_OPENING_MATERIAL_CONFLICT"):
        api.set_wire_pull_head_opening(
            proposal,
            flat_bounds=(face.flat_bounds[0] - 1, bounds[1], bounds[2], bounds[3]),
        )

    source_path = write_project(tmp_path / "standard.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": base_snapshot,
    })
    old_dxfs = tmp_path / "existing-four-piece-dxfs"
    old_dxfs.mkdir()
    previous = _seed_four_dxfs(source_path, old_dxfs)
    candidate_path = write_project(tmp_path / "head-opening.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": candidate_snapshot,
    })
    receipt = api.inspect_wire_pull_saved_export(candidate_path)
    assert receipt.manufacturing_blocker is None
    outputs = api.save_wire_pull_saved_project_dxf(
        candidate_path, tmp_path / "formal-head-opening-dxfs",
        expected_source_sha256=receipt.source_sha256,
    )
    assert set(outputs) == {"box_body", "head", "tail", "lid"}
    for path in outputs.values():
        doc = ezdxf.readfile(path)
        assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
    p1_head = ezdxf.readfile(old_dxfs / "head.dxf")
    opened_head = ezdxf.readfile(outputs["head"])
    p1_cuts = tuple(e for e in p1_head.modelspace() if e.dxf.layer == "CUTTING")
    opened_cuts = tuple(e for e in opened_head.modelspace() if e.dxf.layer == "CUTTING")
    assert len(opened_cuts) == len(p1_cuts) + 1
    assert all(e.dxftype() == "LWPOLYLINE" and e.closed for e in opened_cuts)
    assert _fingerprints(old_dxfs) == previous


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_main_head_opening_cancel_confirm_save_open_and_formal_export(tmp_path, monkeypatch, caplog):
    import gui
    from phase6_project_file import read_project

    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    source_path = write_project(tmp_path / "standard.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": snapshot,
    })
    old_dxfs = tmp_path / "existing-four-piece-dxfs"
    old_dxfs.mkdir()
    previous = _seed_four_dxfs(source_path, old_dxfs)
    formal_dxfs = tmp_path / "main-head-formal-dxfs"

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
        assert controller.committed_snapshot() == snapshot
        assert controls.head_face_bounds.get().startswith("封頭上面範圍：")

        labels = tuple(controls._mesh_face_selector["values"])
        head_index = labels.index("封頭上面")
        controls._mesh_face_selector.current(head_index)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        assert controls._mesh_selected_face == ("head", "outer")
        assert controls.head_opening_enabled.get()
        assert tuple(var.get() for var in controls.head_opening_fields.values()) == ("",) * 4
        # All blanks now use FW; a partial manual override still fails closed.
        controls._opening_manual_override.set(True)
        controls._sync_opening_override_visibility()
        controls.head_opening_fields["left"].set("40")
        controls.preview_button.invoke()
        root.update()
        assert '封頭上面' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_HEAD_OPENING_BOUNDS_REQUIRED' in caplog.text
        assert controller.committed_snapshot() == snapshot

        geometry = designer._phase6_committed_source_result.geometry
        head = geometry.part("head")
        face = next(face for face in head.mounting_faces if face.face_id == "outer")
        bounds = _interior_operator_bounds(head, face)
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.head_opening_fields[key].set(str(value))
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None
        preview_snapshot = controls._preview[1]
        assert controller.committed_snapshot() == snapshot
        assert api.wire_pull_head_opening_bounds(
            api.restore_wire_pull_project_snapshot(preview_snapshot)[0],
        ) == pytest.approx(bounds)

        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == snapshot
        assert api.wire_pull_head_opening_bounds(controls.proposal) is None
        assert _fingerprints(old_dxfs) == previous

        controls._mesh_face_selector.current(head_index)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.head_opening_fields[key].set(str(value))
        controls.confirm_button.invoke()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed != snapshot
        assert api.wire_pull_head_opening_bounds(controls.proposal) == pytest.approx(bounds)

        saved_path = tmp_path / "main-head-opening.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_path)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller is controller
        assert controller.committed_snapshot() == confirmed
        assert api.wire_pull_head_opening_bounds(controls.proposal) == pytest.approx(bounds)
        assert tuple(float(var.get()) for var in controls.head_opening_fields.values()) == pytest.approx(bounds)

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
        print("MAIN HEAD FORMAL EXPORT", sorted(outputs), "mm/audit=0; P1 files unchanged")
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_preview_and_confirm_hold_operator_head_selection(tmp_path, monkeypatch):
    import gui
    import numpy as np
    from matplotlib.colors import to_rgba
    from phase6_project_file import read_project

    HEAD = ("head", "outer")
    spec = WirePullBoxSpec(637, 411, 223, 3)
    right = (900, 35, 950, 135)
    proposal = api.set_wire_pull_right_opening(api.propose_wire_pull_holes(spec), flat_bounds=right)
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    src = write_project(tmp_path / "right-only.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": snapshot})
    dest = tmp_path / "both.p6fold"
    root = tk.Tk()
    callback_errors = []
    root.report_callback_exception = lambda *args: callback_errors.append(args[1])
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer, controller = host.fold_designer_app, host.project_controller
        def open_path(path):
            monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(path))
            designer.project_file_menu.invoke(0)
            root.update()
        def select(controls, face):
            controls._mesh_face_selector.current(controls._identities.index(face) + 1)
            controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
            root.update()
        def read_selection(controls):
            idx = controls._mesh_face_selector.current()
            highlighted = sorted(key for artist, key in designer.final_scene_view._hole_pick_artists
                                 if key in {"box_body", "head"} and any(
                                     np.allclose(x, to_rgba("#e8ad42")) for x in artist._facecolor3d))
            return (controls._mesh_selected_face, controls._identities[idx - 1] if idx > 0 else None, highlighted)
        open_path(src)
        controls = designer._wire_pull_source_controls
        head = designer._phase6_committed_source_result.geometry.part("head")
        face = next(f for f in head.mounting_faces if f.face_id == "outer")
        bounds = _interior_operator_bounds(head, face)
        select(controls, HEAD)
        initial = read_selection(controls)
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.head_opening_fields[key].set(str(value))
        controls.preview_button.invoke()
        root.update()
        preview = read_selection(controls)
        assert controller.committed_snapshot() == snapshot
        controls.confirm_button.invoke()
        root.update()
        confirmed = read_selection(controls)
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(dest))
        designer.project_file_menu.invoke(2)
        root.update()
        saved = api.restore_wire_pull_project_snapshot(read_project(dest)["snapshot"])[0]
        assert api.wire_pull_head_opening_bounds(saved) == pytest.approx(bounds)
        assert api.wire_pull_right_opening_bounds(saved) == right
        open_path(dest)
        controls = designer._wire_pull_source_controls
        assert api.wire_pull_head_opening_bounds(controls.proposal) == pytest.approx(bounds)
        select(controls, HEAD)
        controls.head_opening_enabled.set(False)
        controls.confirm_button.invoke()
        root.update()
        cleared = api.restore_wire_pull_project_snapshot(controller.committed_snapshot())[0]
        assert api.wire_pull_head_opening_bounds(cleared) is None
        assert api.wire_pull_right_opening_bounds(cleared) == right
        assert not callback_errors, callback_errors
        print("SELECTION", initial, preview, confirmed, "SAVE_REOPEN_AND_CLEAR_PASS", flush=True)
        assert initial == preview == confirmed == (HEAD, HEAD, ["head"])
    finally:
        root.destroy()
