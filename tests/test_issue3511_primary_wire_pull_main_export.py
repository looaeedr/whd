"""Main's native DXF button uses the saved P1 Engine export authority."""
from hashlib import sha256
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


pytestmark = [
    pytest.mark.requires_tk_display,
    pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires Tk display"),
]


def _make_project(path, width=637):
    spec = WirePullBoxSpec(width, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    assert not proposal.conflicts
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    return Path(write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": snapshot})), snapshot


def _main_open_save_reopen(root, monkeypatch, source_path, saved_path):
    import gui

    host = gui.Phase6PrimaryApplication(root)
    root.update()
    designer = host.fold_designer_app
    controller = host.project_controller
    workspace = designer.designer_workspace

    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(source_path))
    designer.project_file_menu.invoke(0)
    root.update()
    assert host.project_controller is controller
    assert host.fold_designer_app is designer
    assert designer.designer_workspace is workspace

    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kw: str(saved_path))
    designer.project_file_menu.invoke(2)
    root.update()
    assert saved_path.exists()

    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(saved_path))
    designer.project_file_menu.invoke(0)
    root.update()
    assert host.project_controller is controller
    assert host.fold_designer_app is designer
    assert designer.designer_workspace is workspace
    assert Path(controller.project_path) == saved_path
    return host, designer, controller, workspace


def _seed_real_dxf_files(project, out):
    source = api.inspect_wire_pull_saved_export(project)
    assert source.manufacturing_blocker is None
    outputs = api.save_wire_pull_saved_project_dxf(
        project, out, expected_source_sha256=source.source_sha256,
    )
    assert tuple(outputs) == ("box_body", "head", "tail", "lid")
    return _fingerprints(out)


def _fingerprints(folder):
    return {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in Path(folder).glob("*.dxf")
    }


def _open_other_project(root, designer, path, monkeypatch):
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kw: str(path))
    designer.project_file_menu.invoke(0)
    root.update()


def test_primary_button_opens_saves_reopens_and_exports_four_p1_dxfs(tmp_path, monkeypatch):
    source_path, snapshot = _make_project(tmp_path / "source.p6fold")
    saved_path = tmp_path / "main-saved.p6fold"
    out = tmp_path / "main-dxf"
    out.mkdir()
    root = tk.Tk()
    callback_errors = []
    root.report_callback_exception = lambda *args: callback_errors.append(args[1])
    errors, infos = [], []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **_kw: infos.append(args))
    try:
        host, designer, controller, workspace = _main_open_save_reopen(
            root, monkeypatch, source_path, saved_path,
        )
        print("INPUT", "W637/H411/D223/T3", "standard P1", "no rear opening")
        assert read_project(saved_path)["snapshot"] == snapshot
        assert api.inspect_wire_pull_saved_export(
            saved_path, expected_snapshot=controller.committed_snapshot(),
        ).manufacturing_blocker is None
        toplevels = tuple(
            child for child in root.winfo_children() if isinstance(child, tk.Toplevel)
        )
        monkeypatch.setattr(filedialog, "askdirectory", lambda **_kw: str(out))
        designer.output_export_button.invoke()
        root.update()

        assert not callback_errors and not errors, (callback_errors, errors)
        assert host.fold_designer_app is designer
        assert host.project_controller is controller
        assert designer.designer_workspace is workspace
        assert tuple(
            child for child in root.winfo_children() if isinstance(child, tk.Toplevel)
        ) == toplevels, "Main export must not open a second wire-pull window"
        actual = {path.name for path in out.glob("*.dxf")}
        assert actual == {"box_body.dxf", "head.dxf", "tail.dxf", "lid.dxf"}
        proposal, renders = api.restore_wire_pull_project_snapshot(
            read_project(saved_path)["snapshot"],
        )
        assert tuple(key for key, _ in renders) == ("box_body", "head", "tail", "lid")
        for key, render in renders:
            dxf_path = out / f"{key}.dxf"
            doc = ezdxf.readfile(dxf_path)
            assert doc.header["$INSUNITS"] == 4
            assert not doc.audit().errors
            assert api.verify_saved_part_render_data_dxf(render, dxf_path).ok
        assert len(infos) == 1 and "box_body, head, tail, lid" in infos[-1][1]
        print("MAIN OPEN/SAVE/OPEN", saved_path)
        print("MAIN P1 EXPORT", sorted(actual), "mm; ezdxf audit clean; Engine reopen verified")
        print("MAIN CONTROLLER/WORKSPACE", controller.project_load_epoch, workspace.available_parts)
    finally:
        root.destroy()


def test_primary_button_rejects_unconfirmed_edit_before_picker_and_preserves_dxfs(
    tmp_path, monkeypatch, caplog,
):
    source_path, _ = _make_project(tmp_path / "source.p6fold")
    saved_path = tmp_path / "main-saved.p6fold"
    out = tmp_path / "existing-dxf"
    out.mkdir()
    root = tk.Tk()
    callback_errors = []
    root.report_callback_exception = lambda *args: callback_errors.append(args[1])
    errors, dialogs = [], []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    try:
        _, designer, _, _ = _main_open_save_reopen(root, monkeypatch, source_path, saved_path)
        before = _seed_real_dxf_files(saved_path, out)
        controls = designer._wire_pull_source_controls
        controls.fields["width"].set("700")
        assert controls._dirty
        monkeypatch.setattr(
            filedialog, "askdirectory", lambda **kw: dialogs.append(kw) or str(out),
        )
        designer.output_export_button.invoke()
        root.update()

        assert not callback_errors, callback_errors
        assert not dialogs, "unconfirmed Main edits must block before the folder picker"
        assert errors and "確認或取消" in errors[-1][1] and "儲存" in errors[-1][1]
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" not in errors[-1][1]
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" in caplog.text
        assert _fingerprints(out) == before
        print("UNCONFIRMED MAIN EDIT", errors[-1][1], "picker not opened; old four DXF SHA/mtime unchanged", before)
    finally:
        root.destroy()


def test_primary_button_rejects_project_switch_during_picker_before_staging(
    tmp_path, monkeypatch, caplog,
):
    source_path, _ = _make_project(tmp_path / "source.p6fold")
    other_path, _ = _make_project(tmp_path / "other.p6fold", width=700)
    saved_path = tmp_path / "main-saved.p6fold"
    out = tmp_path / "existing-dxf"
    out.mkdir()
    root = tk.Tk()
    callback_errors = []
    root.report_callback_exception = lambda *args: callback_errors.append(args[1])
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    try:
        _, designer, controller, _ = _main_open_save_reopen(root, monkeypatch, source_path, saved_path)
        before = _seed_real_dxf_files(saved_path, out)

        def choose_folder(**_kw):
            _open_other_project(root, designer, other_path, monkeypatch)
            return str(out)

        monkeypatch.setattr(filedialog, "askdirectory", choose_folder)
        designer.output_export_button.invoke()
        root.update()

        assert not callback_errors, callback_errors
        assert Path(controller.project_path) == other_path
        assert errors and "專案已切換" in errors[-1][1] and "重新確認" in errors[-1][1]
        assert "WIRE_PULL_PRIMARY_PROJECT_SWITCHED" not in errors[-1][1]
        assert "WIRE_PULL_PRIMARY_PROJECT_SWITCHED" in caplog.text
        assert _fingerprints(out) == before
        assert {path.name for path in out.iterdir()} == set(before)
        print("PICKER PROJECT SWITCH", errors[-1][1], "no staging/output change; old four DXF SHA/mtime unchanged", before)
    finally:
        root.destroy()


def test_primary_button_rolls_back_if_project_switches_during_atomic_commit(
    tmp_path, monkeypatch, caplog,
):
    source_path, _ = _make_project(tmp_path / "source.p6fold")
    other_path, _ = _make_project(tmp_path / "other.p6fold", width=700)
    saved_path = tmp_path / "main-saved.p6fold"
    out = tmp_path / "existing-dxf"
    out.mkdir()
    root = tk.Tk()
    callback_errors = []
    root.report_callback_exception = lambda *args: callback_errors.append(args[1])
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **_kw: errors.append(args))
    monkeypatch.setattr(messagebox, "askyesno", lambda *_args, **_kw: True)
    try:
        _, designer, controller, _ = _main_open_save_reopen(root, monkeypatch, source_path, saved_path)
        before = _seed_real_dxf_files(saved_path, out)
        real_save = api.save_wire_pull_saved_project_dxf
        commit_guard_calls = []

        def real_writer_with_commit_switch(
            project_path, output_dir, *, expected_source_sha256, overwrite=False,
            pre_commit_guard=None,
        ):
            attempt_guard_calls = 0

            def switch_on_final_guard():
                nonlocal attempt_guard_calls
                attempt_guard_calls += 1
                commit_guard_calls.append((bool(overwrite), attempt_guard_calls))
                # For this writer's P1 transaction, call 7 is after all
                # staged files have moved and existing targets are backed up.
                if overwrite and attempt_guard_calls == 7:
                    _open_other_project(root, designer, other_path, monkeypatch)
                pre_commit_guard()

            return real_save(
                project_path, output_dir,
                expected_source_sha256=expected_source_sha256,
                overwrite=overwrite,
                pre_commit_guard=switch_on_final_guard,
            )

        monkeypatch.setattr(api, "save_wire_pull_saved_project_dxf", real_writer_with_commit_switch)
        monkeypatch.setattr(filedialog, "askdirectory", lambda **_kw: str(out))
        designer.output_export_button.invoke()
        root.update()

        assert not callback_errors, callback_errors
        assert Path(controller.project_path) == other_path
        assert errors and "專案已切換" in errors[-1][1] and "重新確認" in errors[-1][1]
        assert "WIRE_PULL_PRIMARY_PROJECT_SWITCHED" not in errors[-1][1]
        assert "WIRE_PULL_PRIMARY_PROJECT_SWITCHED" in caplog.text
        assert commit_guard_calls == (
            [(False, i) for i in range(1, 5)]
            + [(True, i) for i in range(1, 8)]
        ), commit_guard_calls
        assert _fingerprints(out) == before
        assert {path.name for path in out.iterdir()} == set(before)
        print("ATOMIC COMMIT PROJECT SWITCH", errors[-1][1], "guard calls", len(commit_guard_calls))
        print("ROLLBACK", "four old DXF SHA256/mtime unchanged", before)
    finally:
        root.destroy()
