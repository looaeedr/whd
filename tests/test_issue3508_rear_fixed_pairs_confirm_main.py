"""True Main rear fixed-pair confirm and cancel acceptance."""
import os
from hashlib import sha256
import tkinter as tk

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import read_project
from tests.test_issue3508_rear_fixed_pairs_main_gui import (
    FIXTURE, IDENTITY, EXPECTED_GROUPS, FACE_LABEL, WRONG_FACE_LABEL,
    _select_face, _select_groups, _open_main_project, _save_as_main_project,
)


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
