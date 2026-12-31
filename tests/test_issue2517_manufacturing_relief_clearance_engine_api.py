# -*- coding: utf-8 -*-
"""#2517: GUI and headless manufacturing share Engine clearance validation."""
import inspect
from math import isfinite
from types import SimpleNamespace

import pytest

from ae_engine import manufacturing_api as api
import phase6_manufacturing_adapter as gui


@pytest.mark.parametrize("raw,expected", [
    (None, 0.0), ("", 0.0), ("  ", 0.0), ("0", 0.0),
    ("2.5", 2.5), (3.125, 3.125), (-2, 0.0), (" -3.5 ", 0.0),
])
def test_operator_and_direct_engine_requests_share_clearance_source(raw, expected):
    app = SimpleNamespace(assembly_relief_clearance_var=SimpleNamespace(get=lambda: raw))
    assert api.normalize_operator_relief_clearance(raw) == expected
    assert gui._relief_clearance(app) == expected
    request = api.ManufacturingResolveRequest(relief_clearance=raw)
    assert request.relief_clearance == expected
    assert isfinite(request.relief_clearance)


@pytest.mark.parametrize("bad", [
    True, False, "invalid", "NaN", "Infinity", float("nan"),
    float("inf"), -float("inf"), 10 ** 400,
])
def test_invalid_clearance_cannot_enter_manufacturing_semantic_fingerprint(bad):
    with pytest.raises(ValueError, match="MANUFACTURING_RELIEF_CLEARANCE_INVALID"):
        api.normalize_operator_relief_clearance(bad)
    with pytest.raises(ValueError, match="MANUFACTURING_RELIEF_CLEARANCE_INVALID"):
        api.ManufacturingResolveRequest(relief_clearance=bad)


def test_request_default_and_precision_remain_backward_compatible():
    assert api.ManufacturingResolveRequest().relief_clearance == 0.0
    val = 0.12345678901235
    assert api.ManufacturingResolveRequest(relief_clearance=val).relief_clearance == round(val, 12)


def test_gui_only_reads_tk_and_delegates_to_public_engine():
    src = inspect.getsource(gui._relief_clearance)
    assert "manufacturing_api.normalize_operator_relief_clearance(raw)" in src
    assert "max(" not in src
    assert "float(" not in src


@pytest.mark.requires_tk_display
def test_native_main_clearance_save_transaction(tmp_path, monkeypatch, caplog):
    """Invalid live A cannot be published or saved; legal A survives fresh Open."""
    from hashlib import sha256
    import tkinter as tk
    from tkinter import filedialog, messagebox

    import fold_designer_bridge as bridge
    from gui import Phase6PrimaryApplication
    from phase6_project_file import read_project
    from tests.test_issue2517_saved_multiset_original_gui_grouped_dxf import (
        _saved_with_real_inner_door_state,
    )

    source, source_bytes, _ = _saved_with_real_inner_door_state(tmp_path)
    good = tmp_path / "clearance-good.p6fold"
    zero = tmp_path / "clearance-zero.p6fold"
    errors, callback_errors = [], []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **kw: errors.append(a))
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **kw: None)

    def fingerprint(path):
        return sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns

    def saved_clearance(path):
        return read_project(path)["snapshot"]["assembly_relief"]["clearance"]

    def setup(root, path):
        root.geometry("1400x900+0+0")
        root.report_callback_exception = lambda *a: callback_errors.append(a)
        host = Phase6PrimaryApplication(root)
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(path))
        assert host.open_phase6_project()
        root.update()
        designer = host.fold_designer_app
        bridge._phase6_show_assembly(designer)
        root.update()
        designer._phase6_update_scheduler.flush_now()
        root.update()
        if not designer._phase6_parameters_unlocked:
            designer.parameter_lock_button.invoke()
        root.update()
        assert designer.assembly_relief_clearance_entry.winfo_ismapped()
        assert not errors, errors
        return host, designer

    def edit(root, designer, raw):
        entry = designer.assembly_relief_clearance_entry
        entry.delete(0, "end")
        entry.insert(0, raw)
        entry.event_generate("<FocusOut>")
        root.update()
        designer._phase6_update_scheduler.flush_now()
        root.update()
        assert designer.assembly_relief_clearance_var.get() == raw

    def save_as(host, path):
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
        return host.save_phase6_project_as()

    root = tk.Tk()
    try:
        host, designer = setup(root, source)
        edit(root, designer, "0.75")
        assert save_as(host, good) and saved_clearance(good) == 0.75
        before = fingerprint(good)
        current = host.project_controller.project_path
        for i, raw in enumerate(("bad", "NaN", "Infinity", "-Infinity")):
            edit(root, designer, raw)
            with pytest.raises(ValueError, match="MANUFACTURING_RELIEF_CLEARANCE_INVALID"):
                api.normalize_operator_relief_clearance(raw)
            new = tmp_path / f"invalid-{i}.p6fold"
            for target in (None, new, good):
                errors.clear()
                caplog.clear()
                result = (host.save_phase6_project() if target is None
                          else save_as(host, target))
                assert result is None, (raw, target, result)
                assert fingerprint(good) == before
                assert not new.exists()
                assert host.project_controller.project_path == current
                assert any("淨空" in str(e) and "有效數值" in str(e) for e in errors)
                assert all("MANUFACTURING_RELIEF_CLEARANCE_INVALID" not in str(e) for e in errors)
                assert "MANUFACTURING_RELIEF_CLEARANCE_INVALID" in caplog.text
            assert host.assembly_relief_state["clearance"] == 0.75
            assert designer._phase6_input_snapshot["assembly_relief"]["clearance"] == 0.75
        errors.clear()
        edit(root, designer, "0.75")
        assert host.save_phase6_project() and saved_clearance(good) == 0.75
        assert not errors, errors
    finally:
        root.destroy()

    # Separate Tk/Main lifetime: do not mistake retained widgets for persistence.
    root = tk.Tk()
    try:
        host, designer = setup(root, good)
        assert float(designer.assembly_relief_clearance_var.get()) == 0.75
        assert host.assembly_relief_state["clearance"] == 0.75
        edit(root, designer, "0")
        assert save_as(host, zero) and saved_clearance(zero) == 0.0
    finally:
        root.destroy()
    root = tk.Tk()
    try:
        host, designer = setup(root, zero)
        assert float(designer.assembly_relief_clearance_var.get()) == 0.0
        assert host.assembly_relief_state["clearance"] == 0.0
        assert host.save_phase6_project() and saved_clearance(zero) == 0.0
        assert not errors, errors
        assert not callback_errors, callback_errors
        assert source.read_bytes() == source_bytes
    finally:
        root.destroy()


@pytest.mark.parametrize("entry", ["save", "save_as", "main_directory", "designer_directory"])
def test_actual_project_save_refusal_keeps_original_and_localizes(
    tmp_path, monkeypatch, caplog, entry,
):
    from hashlib import sha256
    from pathlib import Path
    from copy import deepcopy
    import tkinter as tk
    import ezdxf
    import phase6_project_file as file_owner
    from phase6_project_controller import Phase6ProjectController
    from gui_modules import project_actions
    from gui_modules.application import fold_designer_composition_state as composition

    original = tmp_path / "original.p6fold"
    original.write_bytes((Path(__file__).parent / "fixtures/vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    controller = Phase6ProjectController(read_project=file_owner.read_project,
                                         write_project=file_owner.write_project,
                                         schema=file_owner.PROJECT_SCHEMA)
    payload, snapshot = controller.load(original)
    normal_path = tmp_path / "original-head.dxf"
    render = api.resolve_saved_ordinary_copy_geometry(snapshot, "head").part("head").render_data
    api.save_part_render_data_dxf(render, normal_path, verify_reopen=True)
    assert ezdxf.readfile(normal_path).units == 4 and not ezdxf.readfile(normal_path).audit().errors
    def fingerprint(path):
        return sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns

    before = {p: fingerprint(p) for p in (original, normal_path)}
    committed = controller.committed_snapshot()
    root = tk.Tcl()
    raw = tk.StringVar(root, value="NaN" if entry in ("save", "save_as") else "0.75")
    target = tmp_path / "not-a-file.p6fold"
    if entry.endswith("directory"):
        target.mkdir()
    messages, flush = [], []
    host = SimpleNamespace(
        root=root, baseline_var=tk.StringVar(root, value="金庫型"),
        project_controller=controller,
        fold_designer_app=SimpleNamespace(assembly_relief_clearance_var=raw),
        _flush_phase6_authoritative_state=lambda: flush.append(True),
        _compose_phase6_project_snapshot_from_main_gui=lambda: deepcopy(snapshot),
    )
    monkeypatch.setattr(project_actions.filedialog, "asksaveasfilename", lambda **kw: str(target))
    monkeypatch.setattr(project_actions.messagebox, "showerror", lambda title, msg, **kw: messages.append((title,msg)))
    if entry == "save":
        assert project_actions.save_phase6_project(host) is None
    elif entry == "designer_directory":
        app=SimpleNamespace(root=root, _phase6_current_project_path=str(original),
                            _phase6_pending_settings={})
        holder=SimpleNamespace(app=app, _required=lambda ns,key:ns[key],
                               build_project_snapshot=lambda _:deepcopy(payload))
        assert composition.save_project_file(holder, {"_phase6_project_file":file_owner},save_as=True) is None
        assert app._phase6_current_project_path==str(original)
    else:
        assert project_actions.save_phase6_project_as(host) is None

    assert len(messages)==1 and messages[0][0]=="存檔失敗"
    guidance=messages[0][1]
    if entry in ("save", "save_as"):
        assert "淨空" in guidance and "有效數值" in guidance and "MANUFACTURING_RELIEF_CLEARANCE_INVALID" not in guidance
        assert "MANUFACTURING_RELIEF_CLEARANCE_INVALID" in caplog.text
        assert not target.exists() and not flush
    else:
        assert "資料夾" in guidance and "請重新選擇" in guidance
        assert "Is a directory" not in guidance and str(target) not in guidance
        assert str(target) in caplog.text
        assert target.is_dir() and not tuple(target.iterdir())
    assert controller.committed_snapshot()==committed and controller.project_path==str(original)
    assert {p:fingerprint(p) for p in before}==before
    assert not tuple(tmp_path.glob(".*.tmp"))
    assert api.verify_saved_part_render_data_dxf(render, normal_path).ok
    # The same real controller/writer must still save successfully after correcting the input.
    raw.set("0.75")
    good=tmp_path/"corrected.p6fold"
    monkeypatch.setattr(project_actions.filedialog, "asksaveasfilename", lambda **kw: str(good))
    assert project_actions.save_phase6_project_as(host)==str(good)
    assert file_owner.read_project(good)["snapshot"]==committed
