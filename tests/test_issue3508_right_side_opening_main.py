"""Main's right-side opening remains a source edit, not DXF qualification."""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


RIGHT_OPENING = "WIRE_PULL:box_body:right:side_opening"
REAR_OPENING = "WIRE_PULL:box_body:rear:cover_opening"
LEFT_OPENING = "WIRE_PULL:box_body:left:side_opening"
REAR_EXPORT_BLOCKER = "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"
OLD_RIGHT_BOUNDS = (1000, 35, 1030, 135)
NEW_RIGHT_BOUNDS = (900, 35, 950, 135)
REAR_BOUNDS = (450, 80, 510, 180)


def _source(tmp_path):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    topology = api.resolve_standard_cabinet_topology(spec)
    left_face = next(face for face in topology.part("box_body").mounting_faces
                     if face.face_id == "left")
    u0, v0, u1, v1 = left_face.flat_bounds
    hole = CircleFeature(
        4, FeatureAnchor.ABSOLUTE_FINISHED_FACE,
        Vec2(u0 + 70, v0 + 100), source_type="MANUAL_TEST",
    )
    mark = replace(
        hole, layer="MARKING", diameter=2,
        offset=Vec2(u0 + 145, v0 + 240),
    )
    proposal = api.propose_wire_pull_holes(spec, manual=(("box_body", (hole, mark)),))
    assert not proposal.conflicts
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    project = write_project(tmp_path / "source.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": snapshot,
    })
    return spec, proposal, snapshot, project, (hole, mark)


def _right_face(geometry):
    return next(face for face in geometry.part("box_body").mounting_faces
                if face.part_key == "box_body" and face.face_id == "right")


def _left_face(geometry):
    return next(face for face in geometry.part("box_body").mounting_faces
                if face.part_key == "box_body" and face.face_id == "left")


def _operator_bounds(face):
    # Explicit witness input from this operator; no default edge reserve is implied.
    u0, v0, _u1, _v1 = face.flat_bounds
    return (u0 + 20, v0 + 35, u0 + 80, v0 + 135)


def _left_operator_bounds(face, *, u_offset=20):
    # Read this side's independent Engine MountFace; never mirror right U.
    u0, v0, _u1, _v1 = face.flat_bounds
    return (u0 + u_offset, v0 + 270, u0 + u_offset + 60, v0 + 320)


def _fingerprints(folder):
    return {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in Path(folder).glob("*.dxf")
    }


def _choose_main_part(menu, label):
    for index in range(menu.index("end") + 1):
        if menu.type(index) != "separator" and menu.entrycget(index, "label") == label:
            menu.invoke(index)
            return
    raise AssertionError(f"missing Main part menu entry: {label}")


def _settle_main(root, milliseconds=150):
    root.after(milliseconds, root.quit)
    root.mainloop()
    root.update_idletasks()


def _seed_existing_p1_dxfs(project, folder):
    receipt = api.inspect_wire_pull_saved_export(project)
    assert receipt.manufacturing_blocker is None
    outputs = api.save_wire_pull_saved_project_dxf(
        project, folder, expected_source_sha256=receipt.source_sha256,
    )
    assert set(outputs) == {"box_body", "head", "tail", "lid"}
    for path in outputs.values():
        doc = ezdxf.readfile(path)
        assert doc.header["$INSUNITS"] == 4
        assert not doc.audit().errors
    return _fingerprints(folder)


def _assert_only_right_cutting(base_snapshot, candidate_snapshot, expected_bounds, saved_manual):
    proposal, base_renders = api.restore_wire_pull_project_snapshot(base_snapshot)
    candidate, candidate_renders = api.restore_wire_pull_project_snapshot(candidate_snapshot)
    assert api.wire_pull_right_opening_bounds(candidate) == pytest.approx(expected_bounds)
    manual = dict(candidate.manual)
    assert manual["box_body"][:2] == saved_manual
    opening_sources = tuple(feature for feature in manual["box_body"]
                            if feature.source_type == RIGHT_OPENING)
    assert len(opening_sources) == 1
    assert opening_sources[0].layer == "CUTTING"
    base_map, candidate_map = dict(base_renders), dict(candidate_renders)
    assert tuple(base_map) == tuple(candidate_map) == ("box_body", "head", "tail", "lid")
    for key in ("head", "tail", "lid"):
        assert candidate_map[key] == base_map[key]
    old_body, new_body = base_map["box_body"], candidate_map["box_body"]
    added = tuple(p for p in new_body.scene.primitives if p not in old_body.scene.primitives)
    assert len(added) == 1
    opening_ink = added[0]
    assert opening_ink.layer == "CUTTING" and opening_ink.closed
    assert tuple(p for p in new_body.scene.primitives if p != opening_ink) == tuple(old_body.scene.primitives)
    x0, y0, x1, y1 = expected_bounds
    assert opening_ink.points == (
        Vec2(x0, y0), Vec2(x1, y0), Vec2(x1, y1), Vec2(x0, y1),
    )
    width, height = expected_bounds[2] - expected_bounds[0], expected_bounds[3] - expected_bounds[1]
    assert new_body.material.area == pytest.approx(old_body.material.area - width * height)
    base_topology = api.confirm_wire_pull_hole_topology(
        proposal.spec, proposal, manual=proposal.manual,
    )
    candidate_topology = api.confirm_wire_pull_hole_topology(
        candidate.spec, candidate, manual=candidate.manual,
    )
    assert candidate_topology.joints == base_topology.joints
    assert not candidate_topology.manufacturing_verified


def _assert_replaced_right_and_preserved_rear(
    base_snapshot, candidate_snapshot, rear_bounds, right_bounds, saved_manual,
):
    base, _ = api.restore_wire_pull_project_snapshot(base_snapshot)
    candidate, _ = api.restore_wire_pull_project_snapshot(candidate_snapshot)
    assert candidate.spec.depth == pytest.approx(173)
    assert api.wire_pull_rear_opening_bounds(candidate) == pytest.approx(rear_bounds)
    assert api.wire_pull_right_opening_bounds(candidate) == pytest.approx(right_bounds)
    base_manual = dict(base.manual)["box_body"]
    candidate_manual = dict(candidate.manual)["box_body"]
    assert tuple(f for f in candidate_manual
                 if f.source_type not in (REAR_OPENING, RIGHT_OPENING)) == saved_manual
    assert tuple(f for f in candidate_manual if f.source_type == REAR_OPENING) == tuple(
        f for f in base_manual if f.source_type == REAR_OPENING
    )
    right = tuple(f for f in candidate_manual if f.source_type == RIGHT_OPENING)
    if right_bounds is None:
        assert not right
        assert api.wire_pull_right_opening_bounds(candidate) is None
    else:
        assert len(right) == 1
        assert right[0].layer == "CUTTING"


def _assert_left_replacement(
    base_snapshot, candidate_snapshot, rear_bounds, right_bounds,
    left_bounds, saved_manual, *, expected_height,
):
    base, _ = api.restore_wire_pull_project_snapshot(base_snapshot)
    candidate, _ = api.restore_wire_pull_project_snapshot(candidate_snapshot)
    assert candidate.spec.height == pytest.approx(expected_height)
    assert api.wire_pull_rear_opening_bounds(candidate) == pytest.approx(rear_bounds)
    assert api.wire_pull_right_opening_bounds(candidate) == pytest.approx(right_bounds)
    assert api.wire_pull_left_opening_bounds(candidate) == pytest.approx(left_bounds)
    base_manual = dict(base.manual)["box_body"]
    candidate_manual = dict(candidate.manual)["box_body"]
    assert tuple(f for f in candidate_manual if f.source_type not in (
        REAR_OPENING, RIGHT_OPENING, LEFT_OPENING,
    )) == saved_manual
    for source_type in (REAR_OPENING, RIGHT_OPENING):
        assert tuple(f for f in candidate_manual if f.source_type == source_type) == tuple(
            f for f in base_manual if f.source_type == source_type
        )
    left = tuple(f for f in candidate_manual if f.source_type == LEFT_OPENING)
    assert len(left) == 1 and left[0].layer == "CUTTING"
    assert left[0].offset.x == pytest.approx(left_bounds[0])
    assert left[0].offset.y == pytest.approx(left_bounds[1])
    assert not api.confirm_wire_pull_hole_topology(
        candidate.spec, candidate, manual=candidate.manual,
    ).manufacturing_verified


def test_engine_right_opening_uses_real_mountface_and_exports_four_verified_pieces(tmp_path):
    _spec, proposal, snapshot, source, saved_manual = _source(tmp_path)
    face = _right_face(api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=snapshot),
    ).geometry)
    bounds = _operator_bounds(face)

    candidate = api.set_wire_pull_right_opening(proposal, flat_bounds=bounds)
    assert not candidate.conflicts
    candidate_snapshot = api.build_wire_pull_project_snapshot(candidate.spec, candidate)
    _assert_only_right_cutting(snapshot, candidate_snapshot, bounds, saved_manual)

    with pytest.raises(ValueError, match="WIRE_PULL_RIGHT_OPENING_MATERIAL_CONFLICT"):
        api.set_wire_pull_right_opening(
            proposal, flat_bounds=(face.flat_bounds[0] - 1, bounds[1], bounds[2], bounds[3]),
        )

    old_dxfs = tmp_path / "old-four-piece-dxfs"
    old_dxfs.mkdir()
    old_fingerprints = _seed_existing_p1_dxfs(source, old_dxfs)
    opened_path = write_project(tmp_path / "right-opening.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": candidate_snapshot,
    })
    receipt = api.inspect_wire_pull_saved_export(opened_path)
    assert receipt.manufacturing_blocker is None
    outputs = api.save_wire_pull_saved_project_dxf(
        opened_path, tmp_path / "formal-right-opening-dxfs",
        expected_source_sha256=receipt.source_sha256,
    )
    assert set(outputs) == {"box_body", "head", "tail", "lid"}
    for path in outputs.values():
        doc = ezdxf.readfile(path)
        assert doc.header["$INSUNITS"] == 4
        assert not doc.audit().errors
    p1_body = ezdxf.readfile(old_dxfs / "box_body.dxf")
    opened_body = ezdxf.readfile(outputs["box_body"])
    p1_cuts = tuple(e for e in p1_body.modelspace() if e.dxf.layer == "CUTTING")
    opened_cuts = tuple(e for e in opened_body.modelspace() if e.dxf.layer == "CUTTING")
    assert len(opened_cuts) == len(p1_cuts) + 1
    assert all(
        (e.dxftype() == "LWPOLYLINE" and e.closed) or e.dxftype() == "CIRCLE"
        for e in opened_cuts
    )
    assert _fingerprints(old_dxfs) == old_fingerprints
    print("ENGINE RIGHT MOUNTFACE", face.flat_bounds, "operator bounds", bounds)
    print("ENGINE CUTTING ONLY", RIGHT_OPENING, "all other render rows unchanged")
    print("ENGINE FORMAL DXF", outputs, "mm/audit=0; P1 source files unchanged",
          old_fingerprints)


def test_engine_left_opening_uses_its_mountface_and_exports_four_verified_pieces(tmp_path):
    _spec, proposal, snapshot, source, saved_manual = _source(tmp_path)
    resolved = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=snapshot),
    )
    face = _left_face(resolved.geometry)
    bounds = _left_operator_bounds(face)

    candidate = api.set_wire_pull_left_opening(proposal, flat_bounds=bounds)
    assert not candidate.conflicts
    candidate_snapshot = api.build_wire_pull_project_snapshot(candidate.spec, candidate)
    assert api.wire_pull_left_opening_bounds(candidate) == pytest.approx(bounds)
    manual = dict(candidate.manual)["box_body"]
    assert tuple(f for f in manual if f.source_type not in (LEFT_OPENING,)) == saved_manual
    opening = tuple(f for f in manual if f.source_type == LEFT_OPENING)
    assert len(opening) == 1 and opening[0].layer == "CUTTING"
    base_renders = dict(api.restore_wire_pull_project_snapshot(snapshot)[1])
    candidate_renders = dict(api.restore_wire_pull_project_snapshot(candidate_snapshot)[1])
    assert tuple(base_renders) == tuple(candidate_renders) == (
        "box_body", "head", "tail", "lid",
    )
    body = candidate_renders["box_body"]
    old_body = base_renders["box_body"]
    added = tuple(p for p in body.scene.primitives if p not in old_body.scene.primitives)
    assert len(added) == 1 and added[0].layer == "CUTTING" and added[0].closed
    x0, y0, x1, y1 = bounds
    assert added[0].points == (
        Vec2(x0, y0), Vec2(x1, y0), Vec2(x1, y1), Vec2(x0, y1),
    )
    assert tuple(p for p in body.scene.primitives if p != added[0]) == tuple(
        old_body.scene.primitives
    )

    with pytest.raises(ValueError, match="WIRE_PULL_LEFT_OPENING_MATERIAL_CONFLICT"):
        api.set_wire_pull_left_opening(
            proposal,
            flat_bounds=(face.flat_bounds[0] - 1, bounds[1], bounds[2], bounds[3]),
        )

    old_dxfs = tmp_path / "old-four-piece-dxfs"
    old_dxfs.mkdir()
    old_fingerprints = _seed_existing_p1_dxfs(source, old_dxfs)
    opened_path = write_project(tmp_path / "left-opening.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": candidate_snapshot,
    })
    receipt = api.inspect_wire_pull_saved_export(opened_path)
    assert receipt.manufacturing_blocker is None
    formal_dxfs = tmp_path / "formal-left-opening-dxfs"
    outputs = api.save_wire_pull_saved_project_dxf(
        opened_path, formal_dxfs, expected_source_sha256=receipt.source_sha256,
    )
    assert set(outputs) == {"box_body", "head", "tail", "lid"}
    for path in outputs.values():
        doc = ezdxf.readfile(path)
        assert doc.header["$INSUNITS"] == 4
        assert not doc.audit().errors
    p1_body = ezdxf.readfile(old_dxfs / "box_body.dxf")
    opened_body = ezdxf.readfile(outputs["box_body"])
    p1_cuts = tuple(e for e in p1_body.modelspace() if e.dxf.layer == "CUTTING")
    opened_cuts = tuple(e for e in opened_body.modelspace() if e.dxf.layer == "CUTTING")
    assert len(opened_cuts) == len(p1_cuts) + 1
    assert all(
        (e.dxftype() == "LWPOLYLINE" and e.closed) or e.dxftype() == "CIRCLE"
        for e in opened_cuts
    )
    p1_closed = tuple(e for e in p1_cuts if e.dxftype() == "LWPOLYLINE" and e.closed)
    opened_closed = tuple(e for e in opened_cuts if e.dxftype() == "LWPOLYLINE" and e.closed)
    assert len(opened_closed) == len(p1_closed) + 1
    assert _fingerprints(old_dxfs) == old_fingerprints
    print("ENGINE LEFT MOUNTFACE", face.flat_bounds, "operator bounds", bounds)
    print("ENGINE CUTTING ONLY", LEFT_OPENING, "other features preserved")
    print("ENGINE FORMAL DXF", outputs, "body CUTTING contours", len(opened_cuts),
          "mm/audit=0; P1 source files unchanged", old_fingerprints)


def test_engine_left_right_head_tail_openings_share_saved_four_piece_export(tmp_path):
    _spec, proposal, snapshot, source, _saved_manual = _source(tmp_path)
    geometry = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=snapshot),
    ).geometry
    left_bounds = _left_operator_bounds(_left_face(geometry))
    right_bounds = _operator_bounds(_right_face(geometry))

    def interior_bounds(part, face):
        material = part.render_data.material
        point = material.representative_point()
        half = point.distance(material.boundary) / 4
        bounds = (point.x - half, point.y - half, point.x + half, point.y + half)
        u0, v0, u1, v1 = face.flat_bounds
        assert u0 <= bounds[0] < bounds[2] <= u1
        assert v0 <= bounds[1] < bounds[3] <= v1
        return bounds

    head = geometry.part("head")
    head_face = next(face for face in head.mounting_faces if face.face_id == "outer")
    head_bounds = interior_bounds(head, head_face)
    tail = geometry.part("tail")
    tail_face = next(face for face in tail.mounting_faces if face.face_id == "outer")
    tail_bounds = interior_bounds(tail, tail_face)

    proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=left_bounds)
    proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=right_bounds)
    proposal = api.set_wire_pull_head_opening(proposal, flat_bounds=head_bounds)
    proposal = api.set_wire_pull_tail_opening(proposal, flat_bounds=tail_bounds)
    opened_snapshot = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
    saved_path = write_project(tmp_path / "four-face-openings.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": opened_snapshot,
    })

    old_dxfs = tmp_path / "old-p1-dxfs"
    old_dxfs.mkdir()
    old_fingerprints = _seed_existing_p1_dxfs(source, old_dxfs)
    receipt = api.inspect_wire_pull_saved_export(saved_path)
    assert receipt.manufacturing_blocker is None
    formal_dxfs = tmp_path / "four-face-formal-dxfs"
    outputs = api.save_wire_pull_saved_project_dxf(
        saved_path, formal_dxfs, expected_source_sha256=receipt.source_sha256,
    )
    assert set(outputs) == {"box_body", "head", "tail", "lid"}
    for path in outputs.values():
        doc = ezdxf.readfile(path)
        assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors

    def cutting_entities(path):
        doc = ezdxf.readfile(path)
        return tuple(e for e in doc.modelspace() if e.dxf.layer == "CUTTING")

    for key, added in (("box_body", 2), ("head", 1), ("tail", 1), ("lid", 0)):
        old = cutting_entities(old_dxfs / (key + ".dxf"))
        new = cutting_entities(outputs[key])
        assert len(new) == len(old) + added
        assert all(
            (e.dxftype() == "LWPOLYLINE" and e.closed) or e.dxftype() == "CIRCLE"
            for e in new
        )
    old_body = ezdxf.readfile(old_dxfs / "box_body.dxf")
    new_body = ezdxf.readfile(outputs["box_body"])
    for layer in ("MARKING",):
        assert sum(e.dxf.layer == layer for e in old_body.modelspace()) == sum(
            e.dxf.layer == layer for e in new_body.modelspace()
        )
    assert _fingerprints(old_dxfs) == old_fingerprints
    print("ENGINE MULTI-FACE SAVED EXPORT", outputs,
          "left+right+head+tail CUTTING; original manual/mark preserved",
          "mm/audit=0; old P1 files unchanged")


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_main_left_opening_save_open_and_formal_export(tmp_path, monkeypatch):
    import gui

    _spec, _proposal, source_snapshot, source_path, _saved_manual = _source(tmp_path)
    old_dxfs = tmp_path / "existing-p1-dxfs"
    old_dxfs.mkdir()
    old_fingerprints = _seed_existing_p1_dxfs(source_path, old_dxfs)
    formal_dxfs = tmp_path / "main-formal-dxfs"
    saved_path = tmp_path / "main-left-opening.p6fold"

    errors, infos, callbacks, pickers = [], [], [], []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **_kw: infos.append(args))
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(source_path))
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(saved_path))
    monkeypatch.setattr(
        filedialog, "askdirectory",
        lambda **kw: pickers.append(kw) or str(formal_dxfs),
    )

    root = tk.Tk()
    callbacks_seen = []
    root.report_callback_exception = lambda *_args: callbacks_seen.append(_args[1])
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert controller.committed_snapshot() == source_snapshot
        assert api.wire_pull_left_opening_bounds(controls.proposal) is None

        geometry = designer._phase6_committed_source_result.geometry
        face = _left_face(geometry)
        bounds = _left_operator_bounds(face)
        controls._mesh_face_selector.current(3)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        assert controls._mesh_selected_face == ("box_body", "left")
        assert controls.left_opening_enabled.get()
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.left_opening_fields[key].set(str(value))

        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None
        preview_snapshot = controls._preview[1]
        expected = api.build_wire_pull_project_snapshot(
            controls.proposal.spec,
            api.set_wire_pull_left_opening(controls.proposal, flat_bounds=bounds),
        )
        assert preview_snapshot == expected
        assert controller.committed_snapshot() == source_snapshot
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source_snapshot
        assert api.wire_pull_left_opening_bounds(controls.proposal) is None
        assert _fingerprints(old_dxfs) == old_fingerprints

        controls._mesh_face_selector.current(3)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.left_opening_fields[key].set(str(value))
        assert controls.confirm_button.invoke() is not None
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed != source_snapshot
        assert api.wire_pull_left_opening_bounds(controls.proposal) == pytest.approx(bounds)
        assert api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=confirmed),
        ).geometry == api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=preview_snapshot),
        ).geometry

        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_path)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert controller.committed_snapshot() == confirmed
        assert api.wire_pull_left_opening_bounds(controls.proposal) == pytest.approx(bounds)

        designer.output_export_button.invoke()
        root.update()
        assert not errors, errors
        assert len(pickers) == 1
        assert infos and "已輸出 4 件" in infos[-1][1]
        outputs = {path.stem: path for path in formal_dxfs.glob("*.dxf")}
        assert set(outputs) == {"box_body", "head", "tail", "lid"}
        p1_body = ezdxf.readfile(old_dxfs / "box_body.dxf")
        exported_body = ezdxf.readfile(outputs["box_body"])
        p1_entities = tuple(p1_body.modelspace())
        exported_entities = tuple(exported_body.modelspace())
        p1_cuts = tuple(e for e in p1_entities if e.dxf.layer == "CUTTING")
        exported_cuts = tuple(e for e in exported_entities if e.dxf.layer == "CUTTING")
        assert len(exported_cuts) == len(p1_cuts) + 1
        assert sum(e.dxftype() == "CIRCLE" for e in exported_cuts) == sum(
            e.dxftype() == "CIRCLE" for e in p1_cuts
        )
        p1_marks = tuple(e for e in p1_entities if e.dxf.layer == "MARKING")
        exported_marks = tuple(e for e in exported_entities if e.dxf.layer == "MARKING")
        assert p1_marks and len(exported_marks) == len(p1_marks)
        for path in outputs.values():
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4
            assert not doc.audit().errors
        assert _fingerprints(old_dxfs) == old_fingerprints
        assert not callbacks_seen, callbacks_seen
        print("MAIN LEFT CONFIRM/CANCEL/SAVE/OPEN PASS", bounds)
        print("MAIN FORMAL EXPORT", sorted(outputs), "INSUNITS=4 audit=0",
              "manual hole/mark retained", "P1 files SHA/mtime unchanged")
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_main_left_face_cancel_same_round_replace_save_open_and_export_gate(
    tmp_path, monkeypatch,
):
    import gui
    from tests.test_issue3508_wire_pull_front_face_selection import _click_face

    _spec, proposal, _plain_snapshot, plain_source, saved_manual = _source(tmp_path)
    proposal = api.set_wire_pull_rear_opening(proposal, flat_bounds=REAR_BOUNDS)
    right_face = _right_face(api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=api.build_wire_pull_project_snapshot(
            proposal.spec, proposal,
        )),
    ).geometry)
    right_bounds = _operator_bounds(right_face)
    proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=right_bounds)
    initial = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
    initial_path = write_project(tmp_path / "main-left-source.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": initial,
    })
    old_dxfs = tmp_path / "old-four-piece-dxfs"
    old_dxfs.mkdir()
    old_fingerprints = _seed_existing_p1_dxfs(plain_source, old_dxfs)

    root = tk.Tk()
    callback_errors, messages, directory_dialogs = [], [], []
    root.report_callback_exception = lambda *_args: callback_errors.append(_args[1])
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: messages.append(args))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        original_toplevels = tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel))
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(initial_path))
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert controller.committed_snapshot() == initial
        assert api.wire_pull_rear_opening_bounds(controls.proposal) == pytest.approx(REAR_BOUNDS)
        assert api.wire_pull_right_opening_bounds(controls.proposal) == pytest.approx(right_bounds)
        assert api.wire_pull_left_opening_bounds(controls.proposal) is None
        assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == original_toplevels

        left_face = _left_face(designer._phase6_committed_source_result.geometry)
        old_left_bounds = _left_operator_bounds(left_face)
        new_left_bounds = _left_operator_bounds(left_face, u_offset=35)
        assert controls.left_face_bounds.get().startswith("Engine left 範圍：")
        controls.axis.view_init(elev=20, azim=270, vertical_axis="y")
        controls.axis.figure.canvas.draw()
        controls._mesh_face_selector.current(3)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        assert controls._mesh_selected_face == ("box_body", "left")
        assert controls.left_opening_enabled.get()
        _click_face(root, controls, left_face)
        assert controls._mesh_selected_face == ("box_body", "left")
        assert controls._mesh_face_selector.current() == 3
        assert controls.left_opening_enabled.get()
        print("MAIN LEFT SELECTION", controls._mesh_selected_face,
              "MountFace", left_face.flat_bounds)

        controls.preview_button.invoke()
        root.update()
        assert controls._preview is None
        assert "WIRE_PULL_LEFT_OPENING_BOUNDS_REQUIRED" in controls.status.get()
        assert controller.committed_snapshot() == initial

        # First commit attempt is previewed then canceled. Only this left draft
        # disappears; the previously committed right/rear and other features remain.
        for key, value in zip(("left", "bottom", "right", "top"), old_left_bounds):
            controls.left_opening_fields[key].set(str(value))
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        draft = controls._preview[1]
        assert api.wire_pull_left_opening_bounds(
            api.restore_wire_pull_project_snapshot(draft)[0],
        ) == pytest.approx(old_left_bounds)
        assert controller.committed_snapshot() == initial
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == initial
        restored = controls.proposal
        assert api.wire_pull_left_opening_bounds(restored) is None
        assert api.wire_pull_right_opening_bounds(restored) == pytest.approx(right_bounds)
        assert api.wire_pull_rear_opening_bounds(restored) == pytest.approx(REAR_BOUNDS)
        assert dict(restored.manual)["box_body"] == proposal.manual[0][1]
        assert _fingerprints(old_dxfs) == old_fingerprints
        print("MAIN CANCEL", "left draft removed; right/rear/manual/mark retained")

        # Commit the first left opening, then replace it together with H=411->421.
        controls._mesh_face_selector.current(3)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        root.update()
        for key, value in zip(("left", "bottom", "right", "top"), old_left_bounds):
            controls.left_opening_fields[key].set(str(value))
        assert controls.confirm_button.invoke() is not None
        root.update()
        left_committed = controller.committed_snapshot()
        assert api.wire_pull_left_opening_bounds(controls.proposal) == pytest.approx(old_left_bounds)

        controls.fields["height"].set("421")
        controls._mesh_face_selector.current(3)
        controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
        for key, value in zip(("left", "bottom", "right", "top"), new_left_bounds):
            controls.left_opening_fields[key].set(str(value))
        assert controls.confirm_button.invoke() is not None
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed != left_committed
        _assert_left_replacement(
            left_committed, confirmed, REAR_BOUNDS, right_bounds,
            new_left_bounds, saved_manual, expected_height=421,
        )

        saved_path = tmp_path / "main-left-opening-replaced.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_path)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller is controller
        assert controller.committed_snapshot() == confirmed
        _assert_left_replacement(
            left_committed, controller.committed_snapshot(), REAR_BOUNDS,
            right_bounds, new_left_bounds, saved_manual, expected_height=421,
        )

        monkeypatch.setattr(
            filedialog, "askdirectory",
            lambda **kw: directory_dialogs.append(kw) or str(old_dxfs),
        )
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert messages and messages[-1][1] == REAR_EXPORT_BLOCKER, messages
        assert not directory_dialogs, "unverified rear cover must block before the DXF picker"
        assert _fingerprints(old_dxfs) == old_fingerprints
        assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == original_toplevels
        print("MAIN SAVE/OPEN", saved_path, "H=421", "left", new_left_bounds,
              "right/rear and manual/mark preserved")
        print("MAIN OUTPUT BLOCKER", messages[-1][1], "picker not opened; four DXFs unchanged",
              old_fingerprints)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_main_right_3d_selection_cancel_confirm_save_open_and_formal_export(tmp_path, monkeypatch):
    import gui
    from tests.test_issue3508_wire_pull_front_face_selection import _click_face

    _spec, _proposal, snapshot, source, saved_manual = _source(tmp_path)
    old_dxfs = tmp_path / "old-four-piece-dxfs"
    old_dxfs.mkdir()
    old_fingerprints = _seed_existing_p1_dxfs(source, old_dxfs)
    formal_dxfs = tmp_path / "main-right-formal-dxfs"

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
        original_toplevels = tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel))
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(source))
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert host.project_controller is controller
        assert controller.committed_snapshot() == snapshot
        assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == original_toplevels

        face = _right_face(designer._phase6_committed_source_result.geometry)
        bounds = _operator_bounds(face)
        controls.axis.view_init(elev=20, azim=90, vertical_axis="y")
        controls.axis.figure.canvas.draw()
        _click_face(root, controls, face)
        assert controls._mesh_selected_face == ("box_body", "right")
        assert controls.right_opening_enabled.get()
        assert controls.right_face_bounds.get().startswith("Engine right 範圍：")
        print("MAIN REAL 3D RIGHT SELECTION", controls._mesh_selected_face,
              "MountFace", face.flat_bounds, "operator bounds", bounds)

        assert tuple(var.get() for var in controls.right_opening_fields.values()) == ("",) * 4
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is None
        assert "WIRE_PULL_RIGHT_OPENING_BOUNDS_REQUIRED" in controls.status.get()
        assert controller.committed_snapshot() == snapshot
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.right_opening_fields[key].set(str(value))
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        preview_snapshot = controls._preview[1]
        assert controller.committed_snapshot() == snapshot
        _assert_only_right_cutting(snapshot, preview_snapshot, bounds, saved_manual)
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == snapshot
        assert api.wire_pull_right_opening_bounds(controls.proposal) is None
        assert _fingerprints(old_dxfs) == old_fingerprints
        print("MAIN CANCEL", "source unchanged; no saved right opening")

        face = _right_face(designer._phase6_committed_source_result.geometry)
        controls.axis.view_init(elev=20, azim=90, vertical_axis="y")
        controls.axis.figure.canvas.draw()
        _click_face(root, controls, face)
        assert controls._mesh_selected_face == ("box_body", "right")
        assert controls.right_opening_enabled.get()
        for key, value in zip(("left", "bottom", "right", "top"), bounds):
            controls.right_opening_fields[key].set(str(value))
        controls.confirm_button.invoke()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed != snapshot
        _assert_only_right_cutting(snapshot, confirmed, bounds, saved_manual)

        saved_path = tmp_path / "main-right-opening.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_path)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller is controller
        assert controller.committed_snapshot() == confirmed
        assert api.wire_pull_right_opening_bounds(controls.proposal) == pytest.approx(bounds)
        _assert_only_right_cutting(snapshot, controller.committed_snapshot(), bounds, saved_manual)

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
        assert _fingerprints(old_dxfs) == old_fingerprints
        assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == original_toplevels
        print("MAIN SAVE/OPEN", saved_path, "right bounds restored", bounds)
        print("MAIN FORMAL EXPORT", sorted(outputs), "mm/audit=0; P1 files unchanged",
              old_fingerprints)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_main_same_round_depth_shrink_replaces_right_opening_and_cancel_restores_source(
    tmp_path, monkeypatch,
):
    _spec, proposal, _snapshot, plain_source, saved_manual = _source(tmp_path)
    old_dxfs = tmp_path / "old-four-piece-dxfs"
    old_dxfs.mkdir()
    old_fingerprints = _seed_existing_p1_dxfs(plain_source, old_dxfs)

    proposal = api.set_wire_pull_rear_opening(proposal, flat_bounds=REAR_BOUNDS)
    proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=OLD_RIGHT_BOUNDS)
    assert not proposal.conflicts
    initial = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
    initial_path = write_project(tmp_path / "initial-right-and-rear.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": initial,
    })

    import gui

    root = tk.Tk()
    callback_errors, messages, directory_dialogs = [], [], []
    root.report_callback_exception = lambda *_args: callback_errors.append(_args[1])
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: messages.append(args))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        original_toplevels = tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel))
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(initial_path))
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert host.project_controller is controller
        assert controller.committed_snapshot() == initial
        assert api.wire_pull_rear_opening_bounds(controls.proposal) == pytest.approx(REAR_BOUNDS)
        assert api.wire_pull_right_opening_bounds(controls.proposal) == pytest.approx(OLD_RIGHT_BOUNDS)
        assert tuple(float(controls.right_opening_fields[key].get())
                     for key in ("left", "bottom", "right", "top")) == pytest.approx(
                         OLD_RIGHT_BOUNDS,
                     )

        # First attempt: a saved right CUTTING source exists while the operator
        # shrinks D and replaces that opening in this same unsaved edit.
        controls.fields["depth"].set("173")
        for key, value in zip(("left", "bottom", "right", "top"), NEW_RIGHT_BOUNDS):
            controls.right_opening_fields[key].set(str(value))
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        preview_snapshot = controls._preview[1]
        assert preview_snapshot["wire_pull_standard"]["spec"]["depth"] == pytest.approx(173)
        assert controller.committed_snapshot() == initial
        _assert_replaced_right_and_preserved_rear(
            initial, preview_snapshot, REAR_BOUNDS, NEW_RIGHT_BOUNDS, saved_manual,
        )
        print("MAIN SAME-ROUND PREVIEW", "D=223->173", "right", OLD_RIGHT_BOUNDS,
              "->", NEW_RIGHT_BOUNDS, "rear preserved", REAR_BOUNDS,
              "manual holes/mark preserved")

        # Cancel discards both draft changes and restores the exact saved sources.
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == initial
        assert controls.proposal.spec.depth == pytest.approx(223)
        assert api.wire_pull_rear_opening_bounds(controls.proposal) == pytest.approx(REAR_BOUNDS)
        assert api.wire_pull_right_opening_bounds(controls.proposal) == pytest.approx(OLD_RIGHT_BOUNDS)
        assert _fingerprints(old_dxfs) == old_fingerprints
        print("MAIN CANCEL", "D=223 and original right/rear sources restored")

        # Repeat and confirm the same operation through Main, then Save/Open.
        controls.fields["depth"].set("173")
        for key, value in zip(("left", "bottom", "right", "top"), NEW_RIGHT_BOUNDS):
            controls.right_opening_fields[key].set(str(value))
        controls.confirm_button.invoke()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed != initial
        _assert_replaced_right_and_preserved_rear(
            initial, confirmed, REAR_BOUNDS, NEW_RIGHT_BOUNDS, saved_manual,
        )

        saved_path = tmp_path / "main-right-opening-replaced.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved_path)["snapshot"] == confirmed
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(saved_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller is controller
        assert controller.committed_snapshot() == confirmed
        _assert_replaced_right_and_preserved_rear(
            initial, controller.committed_snapshot(), REAR_BOUNDS,
            NEW_RIGHT_BOUNDS, saved_manual,
        )

        monkeypatch.setattr(
            filedialog, "askdirectory",
            lambda **kw: directory_dialogs.append(kw) or str(old_dxfs),
        )
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert messages and messages[-1][1] == REAR_EXPORT_BLOCKER, messages
        assert not directory_dialogs, "unverified rear cover must block before the DXF picker"
        assert _fingerprints(old_dxfs) == old_fingerprints
        assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == original_toplevels
        print("MAIN SAVE/OPEN", saved_path, "D=173", "right", NEW_RIGHT_BOUNDS,
              "rear preserved", REAR_BOUNDS)
        print("MAIN OUTPUT BLOCKER", messages[-1][1], "picker not opened; four DXFs unchanged",
              old_fingerprints)
    finally:
        root.destroy()


@pytest.mark.parametrize(
    "right_bounds",
    (NEW_RIGHT_BOUNDS, None),
    ids=("replace-right", "clear-right"),
)
@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_main_paired_body_fold_applies_right_opening_replace_or_clear_in_one_round(
    tmp_path, monkeypatch, right_bounds,
):
    _spec, proposal, _plain_snapshot, plain_source, saved_manual = _source(tmp_path)
    old_dxfs = tmp_path / "old-four-piece-dxfs"
    old_dxfs.mkdir()
    old_fingerprints = _seed_existing_p1_dxfs(plain_source, old_dxfs)

    proposal = api.set_wire_pull_rear_opening(proposal, flat_bounds=REAR_BOUNDS)
    proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=OLD_RIGHT_BOUNDS)
    initial = api.build_wire_pull_project_snapshot(proposal.spec, proposal)
    project_path = write_project(tmp_path / "main-paired-fold-right-opening.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": initial,
    })

    import gui

    root = tk.Tk()
    callback_errors, messages, directory_dialogs = [], [], []
    root.report_callback_exception = lambda *_args: callback_errors.append(_args[1])
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: messages.append(args))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(project_path))
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert controller.committed_snapshot() == initial
        _choose_main_part(designer.part_choice_menu, "箱身")
        root.update()
        assert designer.designer_workspace.active_part == "box_body"

        def stage_paired_depth_delta():
            active_rows = designer.bend_ui.get_active_dict()["X"]
            controls_by_key = {
                row.get("phase6_key"): control
                for row, control in zip(active_rows, designer.bend_ui.controls)
            }
            assert {"left", "right"} <= controls_by_key.keys()
            for key in ("left", "right"):
                entry = controls_by_key[key]["len"]
                entry.set(str(float(entry.get()) - 50.0))
            controls.stage_part_fold_inputs("X", designer.bend_ui.controls)
            assert controls._pending_part_fold_edit is not None

        def stage_opening_state():
            if right_bounds is None:
                controls.right_opening_enabled.set(False)
            else:
                controls.right_opening_enabled.set(True)
                for key, value in zip(("left", "bottom", "right", "top"), right_bounds):
                    controls.right_opening_fields[key].set(str(value))

        # The actual Main Fold editor changes both paired depth rows. The
        # right opening is replaced or cleared in this same unsaved operation.
        stage_opening_state()
        stage_paired_depth_delta()
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        draft = controls._preview[1]
        _assert_replaced_right_and_preserved_rear(
            initial, draft, REAR_BOUNDS, right_bounds, saved_manual,
        )
        assert controller.committed_snapshot() == initial
        print("MAIN PAIRED FOLD PREVIEW", "D=223->173", "right", OLD_RIGHT_BOUNDS,
              "->", right_bounds, "rear preserved", REAR_BOUNDS)

        # Cancel removes the complete Fold and opening draft without changing
        # the saved project or existing DXFs.
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == initial
        assert api.wire_pull_right_opening_bounds(controls.proposal) == pytest.approx(OLD_RIGHT_BOUNDS)
        assert api.wire_pull_rear_opening_bounds(controls.proposal) == pytest.approx(REAR_BOUNDS)
        assert _fingerprints(old_dxfs) == old_fingerprints

        stage_opening_state()
        stage_paired_depth_delta()
        controls.confirm_button.invoke()
        root.update()
        confirmed = controller.committed_snapshot()
        assert confirmed != initial
        _assert_replaced_right_and_preserved_rear(
            initial, confirmed, REAR_BOUNDS, right_bounds, saved_manual,
        )
        designer.project_file_menu.invoke(1)  # Save through the real Main menu.
        root.update()
        assert read_project(project_path)["snapshot"] == confirmed
        designer.project_file_menu.invoke(0)  # Reopen the same saved Main project.
        root.update()
        assert controller.committed_snapshot() == confirmed
        _assert_replaced_right_and_preserved_rear(
            initial, controller.committed_snapshot(), REAR_BOUNDS, right_bounds, saved_manual,
        )

        monkeypatch.setattr(
            filedialog, "askdirectory",
            lambda **kw: directory_dialogs.append(kw) or str(old_dxfs),
        )
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert messages and messages[-1][1] == REAR_EXPORT_BLOCKER, messages
        assert not directory_dialogs, "preserved rear gate must block before the DXF picker"
        assert _fingerprints(old_dxfs) == old_fingerprints
        print("MAIN PAIRED FOLD SAVE/OPEN", "D=173", "right", right_bounds,
              "rear preserved", REAR_BOUNDS)
        print("MAIN EXPORT BLOCKER", messages[-1][1], "four DXFs unchanged", old_fingerprints)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="requires native Tk on Windows or an X display on Linux",
)
def test_main_cancel_blank_right_face_draft_then_create_rear_only_opening(tmp_path, monkeypatch):
    from tests.test_issue3508_wire_pull_front_face_selection import _click_face

    _spec, _proposal, _snapshot, source, _saved_manual = _source(tmp_path)
    import gui

    root = tk.Tk()
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(source))
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        body = controls._geometry.part("box_body")
        right_face = next(face for face in body.mounting_faces if face.face_id == "right")
        controls.axis.view_init(elev=20, azim=90, vertical_axis="y")
        controls.axis.figure.canvas.draw()
        _click_face(root, controls, right_face)
        assert controls._mesh_selected_face == ("box_body", "right")
        assert controls.right_opening_enabled.get()
        assert tuple(var.get() for var in controls.right_opening_fields.values()) == ("",) * 4

        controls._mesh_cancel_face_button.invoke()
        root.update()
        assert controls._mesh_selected_face is None
        print("MAIN CANCEL RIGHT FACE", "right blank draft", controls.right_opening_enabled.get())
        assert not controls.right_opening_enabled.get()

        rear_face = next(face for face in body.mounting_faces if face.face_id == "rear")
        controls.axis.view_init(elev=20, azim=215, vertical_axis="y")
        controls.axis.figure.canvas.draw()
        _click_face(root, controls, rear_face)
        assert controls._mesh_selected_face == ("box_body", "rear")
        for key, value in zip(("left", "bottom", "right", "top"), REAR_BOUNDS):
            controls.rear_opening_fields[key].set(str(value))
        controls.preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        rear_only, _ = api.restore_wire_pull_project_snapshot(controls._preview[1])
        assert api.wire_pull_rear_opening_bounds(rear_only) == pytest.approx(REAR_BOUNDS)
        assert api.wire_pull_right_opening_bounds(rear_only) is None
        print("MAIN REAR-ONLY PREVIEW", "right canceled", "rear", REAR_BOUNDS)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(
    sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
    reason='requires native Tk on Windows or an X display on Linux',
)
def test_main_highlights_only_selected_body_outer_skin_with_right_opening(tmp_path, monkeypatch):
    """Color only the existing selected exterior triangles, not the entire sheet."""
    import gui
    import numpy as np
    from matplotlib.colors import to_rgba
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    from mpl_toolkits.mplot3d import proj3d
    from tests.test_issue3508_wire_pull_front_face_selection import _choose, _click_face

    spec, plain, plain_snapshot, plain_path, _manual = _source(tmp_path)
    plain_geo = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=plain_snapshot)).geometry
    opening = _operator_bounds(_right_face(plain_geo))
    proposal = api.set_wire_pull_right_opening(plain, flat_bounds=opening)
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    path = write_project(tmp_path / 'right-confirmed.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': snapshot,
    })
    out = tmp_path / 'four-existing-dxfs'
    out.mkdir()
    fingerprints = _seed_existing_p1_dxfs(plain_path, out)
    formal_out = tmp_path / 'right-highlight-formal-dxfs'
    geometry = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=snapshot)).geometry
    body = geometry.part('box_body')
    triangles = np.asarray(body.formed_world_triangles, dtype=float)
    faces = {f.face_id: f for f in body.mounting_faces}

    # Compare actual oriented outer triangles. Miters extend beyond nominal UV.
    def exterior_mask(mesh, face):
        normal = np.asarray(face.outward_normal)
        signed = (mesh - np.asarray(face.world_origin)) @ normal
        winding = np.cross(mesh[:, 1] - mesh[:, 0], mesh[:, 2] - mesh[:, 0]) @ normal
        return (np.abs(signed).max(axis=1) < 1e-5) & (winding > 0)

    masks = {name: exterior_mask(triangles, faces[name]) for name in ('rear', 'left', 'right')}
    assert all(mask.any() for mask in masks.values())
    assert np.max(sum(masks.values())) == 1
    right = faces['right']
    def right_material(mesh, face):
        selected = mesh[exterior_mask(mesh, face)]
        delta = selected - np.asarray(face.world_origin)
        uv = np.stack((delta @ np.asarray(face.u_direction) + face.flat_bounds[0],
                       delta @ np.asarray(face.v_direction) + face.flat_bounds[1]), axis=-1)
        return unary_union([Polygon(vertices) for vertices in uv])
    old_material = right_material(np.asarray(plain_geo.part('box_body').formed_world_triangles), _right_face(plain_geo))
    new_material = right_material(triangles, right)
    opening_region = box(*opening)
    assert new_material.intersection(opening_region).area == pytest.approx(0., abs=1e-6)
    assert old_material.difference(new_material).symmetric_difference(opening_region).area == pytest.approx(0., abs=1e-6)
    print('RIGHT SKIN OPENING AREA', opening_region.area, 'mm2; outer triangles',
          {name: int(mask.sum()) for name, mask in masks.items()}, 'total', len(triangles))

    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    vertices = {}
    original_set_verts = Poly3DCollection.set_verts

    def capture_verts(artist, verts, *args, **kwargs):
        if len(verts):
            vertices[artist] = np.asarray(verts).copy()
        return original_set_verts(artist, verts, *args, **kwargs)

    monkeypatch.setattr(Poly3DCollection, 'set_verts', capture_verts)

    root = tk.Tk()
    errors, messages, infos, pickers = [], [], [], []
    root.report_callback_exception = lambda *_args: errors.append(_args[1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **_kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **_kw: infos.append(args))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer, controller = host.fold_designer_app, host.project_controller
        windows = tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel))
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(path))
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        assert controller.committed_snapshot() == snapshot
        assert controls._mesh_selected_face == ('box_body', 'right')
        artists = {key: artist for artist, key in designer.final_scene_view._hole_pick_artists}
        body_artist = artists['box_body']
        collections = tuple(controls.axis.collections)
        assert set(artists) == {'box_body', 'head', 'tail', 'lid'}
        # get_facecolor() is depth-sorted; _facecolor3d retains mesh order.
        def colors(artist, count):
            raw = np.asarray(artist._facecolor3d)
            assert len(raw) in (1, count)
            return np.broadcast_to(raw, (count, 4)) if len(raw) == 1 else raw
        assert np.allclose(vertices[body_artist], triangles)
        yellow = np.asarray(to_rgba('#e8ad42'))
        _choose(root, controls, 0)
        base = colors(body_artist, len(triangles)).copy()
        assert not np.any(np.all(np.isclose(base, yellow), axis=1))
        other_base = {k: np.asarray(a._facecolor3d).copy() for k, a in artists.items() if k != 'box_body'}
        def assert_skin(name):
            actual = colors(body_artist, len(triangles))
            mask = np.all(np.isclose(actual, yellow), axis=1)
            expected = masks[name] if name else np.zeros(len(triangles), dtype=bool)
            print('MAIN HIGHLIGHT', name, 'actual', int(mask.sum()), 'expected', int(expected.sum()), flush=True)
            assert np.array_equal(mask, expected), 'selected body face painted unrelated triangles'
            assert np.allclose(actual[~expected], base[~expected])
            assert tuple(controls.axis.collections) == collections
            assert np.allclose(vertices[body_artist], triangles)
            assert all(np.allclose(artists[k]._facecolor3d, c) for k, c in other_base.items())
            assert controller.committed_snapshot() == snapshot

        # Direct list-to-list switching, without intermediate deselection.
        for name, index in [('left', 3), ('right', 4), ('rear', 2), ('left', 3)]:
            _choose(root, controls, index)
            assert controls._mesh_selected_face == ('box_body', name)
            assert_skin(name)
        _choose(root, controls, 0)
        assert_skin(None)

        for name, index, azim in [('left', 3, 270), ('right', 4, 90), ('rear', 2, 180)]:
            _choose(root, controls, index)
            assert controls._mesh_selected_face == ('box_body', name)
            assert_skin(name)
            controls.axis.view_init(elev=0, azim=azim, vertical_axis='y')
            controls.axis.figure.canvas.draw()
            _choose(root, controls, 0)
            _click_face(root, controls, faces[name])
            assert controls._mesh_selected_face == ('box_body', name)
            assert controls._mesh_face_selector.current() == index
            assert_skin(name)
            face = faces[name]
            u0, v0, u1, v1 = face.flat_bounds
            point = np.asarray(face.world_origin) + (u1-u0)/2*np.asarray(face.u_direction) + (v1-v0)/2*np.asarray(face.v_direction)
            normal = np.asarray(face.outward_normal)
            assert api.pick_wire_pull_selectable_face(geometry, point+100*normal, -normal) == ('box_body', name)
            assert api.pick_wire_pull_selectable_face(geometry, point-10*normal, normal) is None
            controls.axis.view_init(elev=0, azim=azim+180, vertical_axis='y')
            controls.axis.figure.canvas.draw()
            _click_face(root, controls, face)
            assert controls._mesh_selected_face != ('box_body', name)
            actual = colors(body_artist, len(triangles))
            assert not np.any(np.all(np.isclose(actual[masks[name]], yellow), axis=1))
            _choose(root, controls, 0)
            assert_skin(None)

        # Through the true right cut there must not be a right-skin hit.
        controls.axis.view_init(elev=0, azim=90, vertical_axis='y')
        controls.axis.figure.canvas.draw()
        u, v = (opening[0]+opening[2])/2, (opening[1]+opening[3])/2
        p = np.asarray(right.world_origin) + (u-right.flat_bounds[0])*np.asarray(right.u_direction) + (v-right.flat_bounds[1])*np.asarray(right.v_direction)
        x, y, _ = proj3d.proj_transform(*p, controls.axis.get_proj())
        x, y = controls.axis.transData.transform((x, y))
        widget = controls.axis.figure.canvas.get_tk_widget()
        x, y = round(x), widget.winfo_height()-round(y)
        widget.event_generate('<ButtonPress-1>', x=x, y=y)
        widget.event_generate('<ButtonRelease-1>', x=x, y=y)
        root.update()
        assert controls._mesh_selected_face != ('box_body', 'right')
        assert not np.any(np.all(np.isclose(colors(body_artist, len(triangles))[masks['right']], yellow), axis=1))
        _choose(root, controls, 0)
        controls._mesh_confirm_face_button.invoke()
        _choose(root, controls, 4)
        assert_skin('right')
        controls._mesh_cancel_face_button.invoke()
        root.update()
        assert_skin(None)
        _choose(root, controls, 4)
        controls._mesh_confirm_face_button.invoke()
        _choose(root, controls, 0)
        controls._mesh_cancel_face_button.invoke()
        root.update()
        assert_skin('right')
        _choose(root, controls, 0)
        for k, index in [('lid', 1), ('head', 5), ('tail', 6)]:
            _choose(root, controls, index)
            assert np.allclose(artists[k]._facecolor3d, yellow)
            assert np.allclose(colors(body_artist, len(triangles)), base)
            _choose(root, controls, 0)
            assert np.allclose(artists[k]._facecolor3d, other_base[k])
        controls.cancel_button.invoke()
        root.update()
        saved = tmp_path / 'selection-only.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_kw: str(saved))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(saved)['snapshot'] == snapshot
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kw: str(saved))
        designer.project_file_menu.invoke(0)
        root.update()
        assert host.project_controller is controller
        assert controller.committed_snapshot() == snapshot
        controls = designer._wire_pull_source_controls
        assert controls._mesh_selected_face == ('box_body', 'right')
        reopened_artist = next(a for a, k in designer.final_scene_view._hole_pick_artists if k == 'box_body')
        assert np.array_equal(np.all(np.isclose(colors(reopened_artist, len(triangles)), yellow), axis=1), masks['right'])
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pickers.append(kw) or str(formal_out))
        designer.output_export_button.invoke()
        root.update()
        assert not messages and not errors, messages + errors
        assert len(pickers) == 1
        assert infos and '已輸出 4 件' in infos[-1][1]
        outputs = {p.stem: p for p in formal_out.glob('*.dxf')}
        assert set(outputs) == {'box_body', 'head', 'tail', 'lid'}
        for path in outputs.values():
            doc = ezdxf.readfile(path)
            assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
        assert _fingerprints(out) == fingerprints
        assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == windows
        print('SAVED SNAPSHOT unchanged; formal DXFs', sorted(outputs),
              'mm/audit=0; prior four DXFs unchanged', fingerprints)
    finally:
        root.destroy()
