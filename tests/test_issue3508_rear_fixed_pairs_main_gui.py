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
        assert api.inspect_wire_pull_saved_export(confirmed_path).manufacturing_blocker == \
            "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"

        assert sha256(FIXTURE.read_bytes()).digest() == sha256(fixture_bytes).digest()
        assert tuple(widget for widget in root.winfo_children()
                     if isinstance(widget, tk.Toplevel)) == windows_before
        assert not errors, errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a live Tk display")
def test_main_saved_v3_fixed_pairs_export_rejects_before_picker_and_writer(tmp_path, monkeypatch):
    """A confirmed v3 Main source reaches the existing rear-joint export gate."""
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
    output_dir = tmp_path / "formal-dxf-must-not-exist"
    assert not output_dir.exists()

    errors = []
    picker_calls = []
    callback_errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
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
        assert errors and "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED" in errors[-1][1]
        assert not picker_calls, "blocked rear-cover source must stop before the folder picker"
        assert not output_dir.exists()
        print("MAIN OPEN V3 -> FORMAL DXF", errors[-1][1], "picker_calls=0", "output=absent")

        previous_errors = len(errors)
        project_path.write_bytes(v2_bytes)
        designer.output_export_button.invoke()
        root.update()
        assert not callback_errors, callback_errors
        assert len(errors) == previous_errors + 1
        assert "WIRE_PULL_SAVED_SOURCE_CHANGED" in errors[-1][1]
        assert not picker_calls
        assert not output_dir.exists()
        print("MAIN SOURCE TAMPER", errors[-1][1], "picker_calls=0", "output=absent")

        project_path.write_bytes(v3_bytes)
        receipt = api.inspect_wire_pull_saved_export(
            project_path, expected_snapshot=snapshot,
        )
        assert receipt.source_sha256 == sha256(v3_bytes).hexdigest()
        assert receipt.manufacturing_blocker == "WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"
        with pytest.raises(ValueError, match="WIRE_PULL_REAR_COVER_JOINT_UNVERIFIED"):
            api.save_wire_pull_saved_project_dxf(
                project_path, output_dir,
                expected_source_sha256=receipt.source_sha256,
            )
        assert not picker_calls
        assert not output_dir.exists(), "the direct writer must not create output on a blocked receipt"
        assert project_path.read_bytes() == v3_bytes
        print("DIRECT WRITER", receipt.manufacturing_blocker,
              "receipt_sha256=" + receipt.source_sha256, "output=absent")
    finally:
        root.destroy()
