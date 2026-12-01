"""True Main Tk confirmation/cancel flow for saved rear fixed-pair IDs."""
import os
from hashlib import sha256
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import read_project


IDENTITY = ("box_body", "rear")
FACE_LABEL = "後面（box_body/rear）"
WRONG_FACE_LABEL = "前面（lid/outer）"
FIXTURE = Path(__file__).parent / "fixtures" / "issue3508_wire_pull_rear_4mm.p6fold"
V3_FIXTURE = Path(__file__).parent / "fixtures" / "issue3508_wire_pull_rear_fixed_pairs_v3.p6fold"
EXPECTED_GROUPS = (
    "fixed:rear_flat_cover:bl",
    "fixed:rear_flat_cover:br",
    "fixed:rear_flat_cover:tr",
    "fixed:rear_flat_cover:tl",
)


def _select_face(controls, root, label):
    values = tuple(controls._mesh_face_selector["values"])
    controls._mesh_face_selector.current(values.index(label))
    controls._mesh_face_selector.event_generate("<<ComboboxSelected>>")
    root.update()
    controls._mesh_confirm_face_button.invoke()
    root.update()


def _select_groups(controls, groups):
    rows = controls.fixed_group_list.get(0, "end")
    indices = [i for i, row in enumerate(rows) if any(group in row for group in groups)]
    assert len(indices) == len(groups), (groups, rows)
    controls.fixed_group_list.selection_clear(0, "end")
    for index in indices:
        controls.fixed_group_list.selection_set(index)


def _open_main_project(designer, root, monkeypatch, path):
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kwargs: str(path))
    designer.project_file_menu.invoke(0)
    root.update()


def _save_as_main_project(designer, root, monkeypatch, path):
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kwargs: str(path))
    designer.project_file_menu.invoke(2)
    root.update()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a live Tk display")
def test_main_rear_fixed_pairs_confirmation_status_and_saved_export(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    source_path = tmp_path / "source.p6fold"
    source_path.write_bytes(FIXTURE.read_bytes())
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        _open_main_project(designer, root, monkeypatch, source_path)
        controls = designer._wire_pull_source_controls
        _select_face(controls, root, FACE_LABEL)
        _select_groups(controls, EXPECTED_GROUPS)
        assert controls.confirm_button.invoke()
        root.update()
        observed_status = controls.status.get()
        saved = tmp_path / "confirmed.p6fold"
        _save_as_main_project(designer, root, monkeypatch, saved)
        snapshot = read_project(saved)["snapshot"]
        receipt = api.inspect_wire_pull_saved_export(saved, expected_snapshot=snapshot)
        print("CONFIRM_STATUS", observed_status)
        print("SAVED_EXPORT_BLOCKER", receipt.manufacturing_blocker, "PART_KEYS", receipt.part_keys)
        assert receipt.manufacturing_blocker is None
        assert len(receipt.part_keys) == 5
        assert observed_status == "已確認後蓋配對孔；請存檔後使用正式 DXF 出圖。"
        assert not errors, errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a live Tk display")
def test_main_rear_fixed_pairs_confirm_cancel_save_open_and_stale_source(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    fixture_bytes = FIXTURE.read_bytes()
    source_path = tmp_path / "source.p6fold"
    source_path.write_bytes(fixture_bytes)
    source = read_project(source_path)["snapshot"]
    standard = source["wire_pull_standard"]
    assert standard["version"] == 2
    assert standard["rear_flat_cover"]["thickness_mm"] == 4.0
    assert len(standard["identity"]["holes"]) == 16
    candidate = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(source, IDENTITY)
    assert tuple(dict.fromkeys(member.group_id for member in candidate.members)) == EXPECTED_GROUPS

    errors = []
    monkeypatch.setattr("tkinter.messagebox.showerror", lambda *_args, **_kwargs: None)
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    root.report_callback_exception = lambda *args: errors.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        windows_before = tuple(widget for widget in root.winfo_children()
                               if isinstance(widget, tk.Toplevel))
        _open_main_project(designer, root, monkeypatch, source_path)
        controls = designer._wire_pull_source_controls
        assert controls.controller is controller
        assert controller.committed_snapshot() == source
        rows = controls.fixed_group_list.get(0, "end")
        assert len(rows) == 4 and all(group in " ".join(rows) for group in EXPECTED_GROUPS)

        # A late wrong-face confirmation and a stale group selection must fail
        # before the existing ProjectController committed source can change.
        _select_face(controls, root, WRONG_FACE_LABEL)
        _select_groups(controls, EXPECTED_GROUPS)
        assert not controls.confirm_button.invoke()
        assert "WIRE_PULL_REAR_FIXED_FACE_REQUIRED" in controls.status.get()
        assert controller.committed_snapshot() == source

        _select_face(controls, root, FACE_LABEL)
        _select_groups(controls, EXPECTED_GROUPS[:-1])
        assert not controls.confirm_button.invoke()
        assert "WIRE_PULL_REAR_FIXED_HOLES_GROUP_SELECTION_CHANGED" in controls.status.get()
        assert controller.committed_snapshot() == source

        # Simulate a valid, later Engine-owned source change after the CHECK
        # list was drawn. Main must reject the stale operator selection.
        changed_source = api.edit_wire_pull_rear_flat_cover_source(
            source, enabled=True, cover_thickness_mm=4.5,
        )
        controller.confirm_designer(changed_source)
        _select_groups(controls, EXPECTED_GROUPS)
        assert not controls.confirm_button.invoke()
        assert "WIRE_PULL_FIXED_GROUP_SOURCE_STALE" in controls.status.get()
        assert controller.committed_snapshot() == changed_source

        _open_main_project(designer, root, monkeypatch, source_path)
        assert controller.committed_snapshot() == source
        controls = designer._wire_pull_source_controls
        _select_face(controls, root, FACE_LABEL)
        _select_groups(controls, EXPECTED_GROUPS)
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert "rear_fixed_holes" not in controller.committed_snapshot()["wire_pull_standard"]
        assert controls.fixed_group_list.curselection() == ()

        cancelled_path = tmp_path / "cancelled.p6fold"
        _save_as_main_project(designer, root, monkeypatch, cancelled_path)
        assert read_project(cancelled_path)["snapshot"] == source
        _open_main_project(designer, root, monkeypatch, cancelled_path)
        assert controller.committed_snapshot() == source
        assert "rear_fixed_holes" not in controller.committed_snapshot()["wire_pull_standard"]

        # The existing Main Confirm button sends only stable Engine CHECK IDs
        # through ProjectController, then its regular SaveAs/Open path replays.
        controls = designer._wire_pull_source_controls
        _select_face(controls, root, FACE_LABEL)
        _select_groups(controls, EXPECTED_GROUPS)
        assert controls.confirm_button.invoke()
        root.update()
        confirmed = controller.committed_snapshot()
        confirmed_standard = confirmed["wire_pull_standard"]
        assert confirmed_standard["version"] == 3
        assert confirmed_standard["rear_fixed_holes"] == {
            "joint_id": "rear_flat_cover:rear", "group_ids": list(EXPECTED_GROUPS),
        }
        assert confirmed_standard["identity"]["holes"][:16] == standard["identity"]["holes"]
        assert len(confirmed_standard["identity"]["holes"]) == 24
        assert confirmed_standard["manual"] == standard["manual"]

        confirmed_path = tmp_path / "confirmed.p6fold"
        _save_as_main_project(designer, root, monkeypatch, confirmed_path)
        _open_main_project(designer, root, monkeypatch, confirmed_path)
        assert read_project(confirmed_path)["snapshot"] == confirmed
        assert controller.committed_snapshot() == confirmed
        replayed = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(confirmed, IDENTITY)
        assert replayed.members == candidate.members
        assert replayed.geometry == candidate.geometry
        assert tuple(dict.fromkeys(member.group_id for member in replayed.members)) == EXPECTED_GROUPS
        cancelled_receipt = api.inspect_wire_pull_saved_export(cancelled_path, expected_snapshot=source)
        assert cancelled_receipt.manufacturing_blocker == "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"
        confirmed_receipt = api.inspect_wire_pull_saved_export(confirmed_path, expected_snapshot=confirmed)
        assert confirmed_receipt.manufacturing_blocker is None
        assert confirmed_receipt.part_keys == tuple(part.part_key for part in replayed.geometry.parts)

        assert sha256(FIXTURE.read_bytes()).digest() == sha256(fixture_bytes).digest()
        assert tuple(widget for widget in root.winfo_children()
                     if isinstance(widget, tk.Toplevel)) == windows_before
        assert not errors, errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a live Tk display")
def test_main_saved_v3_fixed_pairs_export_and_rejects_stale_source(tmp_path, monkeypatch):
    """Main exports confirmed plates, then rejects a substituted project file."""
    from gui import Phase6PrimaryApplication

    v3_bytes = V3_FIXTURE.read_bytes()
    project_path = tmp_path / "rear-fixed-pairs-v3.p6fold"
    project_path.write_bytes(v3_bytes)
    snapshot = read_project(project_path)["snapshot"]
    standard = snapshot["wire_pull_standard"]
    assert standard["version"] == 3
    assert len(standard["identity"]["holes"]) == 24
    assert standard["rear_fixed_holes"] == {
        "joint_id": "rear_flat_cover:rear", "group_ids": list(EXPECTED_GROUPS),
    }

    # This is the already-saved, valid 4 mm source. Swapping it after Main Open
    # proves the stale-source check still wins over the manufacturing blocker.
    v2_bytes = FIXTURE.read_bytes()
    assert read_project(FIXTURE)["snapshot"]["wire_pull_standard"]["version"] == 2
    output_dir = tmp_path / "formal-dxf"
    assert not output_dir.exists()

    errors = []
    picker_calls = []
    callback_errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        filedialog, "askdirectory",
        lambda **kwargs: picker_calls.append(kwargs) or str(output_dir),
    )

    root = tk.Tk()
    root.geometry("1400x900+0+0")
    root.report_callback_exception = lambda *args: callback_errors.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        _open_main_project(designer, root, monkeypatch, project_path)
        assert Path(controller.project_path) == project_path
        assert controller.committed_snapshot() == snapshot

        # The user's existing Main control invokes the formal DXF route. Only
        # the native error display and folder picker are captured for proof.
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert not errors, errors
        assert len(picker_calls) == 1
        produced = _read_verified_v3_dxfs(output_dir)

        project_path.write_bytes(v2_bytes)
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert errors and "WIRE_PULL_SAVED_SOURCE_CHANGED" in errors[-1][1]
        assert len(picker_calls) == 1
        assert _read_verified_v3_dxfs(output_dir) == produced

        project_path.write_bytes(v3_bytes)
        assert project_path.read_bytes() == v3_bytes
    finally:
        root.destroy()

def _read_verified_v3_dxfs(folder):
    import ezdxf

    files = dict((p.stem,p) for p in folder.glob("*.dxf"))
    assert set(files) == {"box_body","head","tail","lid","rear_flat_cover"}
    docs = {k:ezdxf.readfile(v) for k,v in files.items()}
    for doc in docs.values():
        assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
    rear = tuple(e for e in docs["rear_flat_cover"].modelspace()
                 if e.dxf.layer == "CUTTING")
    assert len(rear) == 5
    assert all(e.dxftype() == "LWPOLYLINE" and e.closed for e in rear)
    dims = []
    for e in rear:
        x, y = zip(*e.get_points("xy"))
        dims.append(tuple(sorted((max(x)-min(x),max(y)-min(y)))))
    for actual, expected in zip(sorted(dims), [(9,13)]*4+[(409,635)]):
        assert actual == pytest.approx(expected)
    circles = [e for e in docs["box_body"].modelspace()
               if e.dxftype() == "CIRCLE" and e.dxf.layer == "CUTTING"
               and abs(e.dxf.radius-2.65) < 1e-6]
    assert len(circles) >= 4
    return {k:(sha256(v.read_bytes()).hexdigest(),v.stat().st_mtime_ns)
            for k,v in files.items()}


def test_confirmed_saved_rear_cover_uses_normal_atomic_export_and_old_files_survive(tmp_path):
    import json

    v3 = tmp_path / "installed.p6fold"
    v3.write_bytes(V3_FIXTURE.read_bytes())
    snapshot = read_project(v3)["snapshot"]
    receipt = api.inspect_wire_pull_saved_export(v3, expected_snapshot=snapshot)
    assert receipt.manufacturing_blocker is None
    out = tmp_path / "output"
    api.save_wire_pull_saved_project_dxf(v3, out, expected_source_sha256=receipt.source_sha256)
    previous = _read_verified_v3_dxfs(out)

    payload = json.loads(v3.read_text(encoding="utf-8"))
    payload["snapshot"]["wire_pull_standard"]["rear_fixed_holes"]["group_ids"].pop()
    v3.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="WIRE_PULL_SAVED_SOURCE_CHANGED"):
        api.save_wire_pull_saved_project_dxf(v3, out, expected_source_sha256=receipt.source_sha256, overwrite=True)
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED"):
        api.inspect_wire_pull_saved_export(v3)
    assert _read_verified_v3_dxfs(out) == previous

    unchecked = api.inspect_wire_pull_saved_export(FIXTURE)
    assert unchecked.manufacturing_blocker == "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"
    with pytest.raises(ValueError, match="WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"):
        api.save_wire_pull_saved_project_dxf(FIXTURE, out, expected_source_sha256=unchecked.source_sha256, overwrite=True)
    assert _read_verified_v3_dxfs(out) == previous
