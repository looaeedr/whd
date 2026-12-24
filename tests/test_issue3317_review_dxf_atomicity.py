"""Atomic saved-owner W620 review DXF publication regressions."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import shutil

import ezdxf
import pytest

import phase6_project_file as project
from ae_engine import manufacturing_api as api


SOURCE = Path(__file__).parent / "fixtures" / "whd3317_w620_marked_fresh_open.p6fold"
SOURCE_SHA256 = "3322af70eba6b966b959b02d34a6af11af53dd0ded651261f5426b40bc649685"


def _copy_source(tmp_path):
    source = tmp_path / "marked-fresh-open.p6fold"
    shutil.copyfile(SOURCE, source)
    raw = source.read_bytes()
    assert sha256(raw).hexdigest() == SOURCE_SHA256
    return source, raw, project.read_project(source)["snapshot"]


def _export(source, snapshot, target, digest, guard):
    return api.save_tail_v_2d_review_dxf(
        source, snapshot, target, expected_source_sha256=digest,
        pre_commit_guard=guard,
    )


def test_saved_w620_review_dxf_roundtrips_exact_canonical_geometry(tmp_path):
    source, raw, snapshot = _copy_source(tmp_path)
    before_mtime = source.stat().st_mtime_ns
    target = tmp_path / "clean_REVIEW_ONLY_NOT_FOR_NC.dxf"
    _export(source, snapshot, target, sha256(raw).hexdigest(), lambda: None)

    document = ezdxf.readfile(target)
    assert document.header["$INSUNITS"] == 4
    assert not document.audit().errors
    assert Counter(entity.dxf.layer for entity in document.modelspace()) == {
        "CUTTING": 5, "BEND": 5, "MARKING": 1,
    }
    mark, = tuple(document.modelspace().query('LWPOLYLINE[layer=="MARKING"]'))
    points = tuple(mark.get_points("xy"))
    expected_points = ((7., 18.), (3., 18.), (3., 22.), (7., 22.))
    assert len(points) == len(expected_points)
    for actual, expected in zip(points, expected_points):
        assert actual == pytest.approx(expected, abs=1e-9)
    assert source.read_bytes() == raw and source.stat().st_mtime_ns == before_mtime
    assert target.name.endswith("REVIEW_ONLY_NOT_FOR_NC.dxf")


def test_guard_cannot_mutate_verified_staging_marking(tmp_path):
    source, raw, snapshot = _copy_source(tmp_path)
    target = tmp_path / "late_REVIEW_ONLY_NOT_FOR_NC.dxf"
    calls = []

    def mutate_staged_marking():
        calls.append("guard")
        staged = tuple(tmp_path.glob(".whd-tail-review-*/" + target.name))
        if staged:
            assert len(staged) == 1
            document = ezdxf.readfile(staged[0])
            mark, = tuple(document.modelspace().query('LWPOLYLINE[layer=="MARKING"]'))
            mark.translate(1., 0., 0.)
            document.saveas(staged[0])

    with pytest.raises(ValueError, match="WHD_STAGED_DXF_VERIFIED_BYTES_CHANGED"):
        _export(source, snapshot, target, sha256(raw).hexdigest(), mutate_staged_marking)
    assert len(calls) == 2
    assert not target.exists()
    assert source.read_bytes() == raw


def test_third_guard_source_drift_rolls_back_published_review(tmp_path):
    source, raw, snapshot = _copy_source(tmp_path)
    target = tmp_path / "drift_REVIEW_ONLY_NOT_FOR_NC.dxf"
    calls = []

    def mutate_source_on_publication_check():
        calls.append("guard")
        if len(calls) == 3:
            source.write_bytes(raw + b"\n")

    with pytest.raises(ValueError, match="TAIL_V_SAVED_PROJECT_BYTES_CHANGED"):
        _export(source, snapshot, target, sha256(raw).hexdigest(), mutate_source_on_publication_check)
    assert len(calls) == 3
    assert not target.exists()
    assert source.read_bytes() == raw + b"\n"
    assert SOURCE.read_bytes() == raw


def test_existing_review_target_is_never_overwritten(tmp_path):
    source, raw, snapshot = _copy_source(tmp_path)
    target = tmp_path / "existing_REVIEW_ONLY_NOT_FOR_NC.dxf"
    target.write_bytes(b"keep existing output")
    before = (target.read_bytes(), target.stat().st_mtime_ns)
    with pytest.raises(FileExistsError):
        _export(source, snapshot, target, sha256(raw).hexdigest(), lambda: None)
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before


def test_exact_committed_snapshot_mismatch_refuses_before_output(tmp_path):
    source, raw, snapshot = _copy_source(tmp_path)
    changed = dict(snapshot)
    changed["w"] = 630.
    target = tmp_path / "changed-snapshot_REVIEW_ONLY_NOT_FOR_NC.dxf"
    with pytest.raises(ValueError, match="TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED"):
        _export(source, changed, target, sha256(raw).hexdigest(), lambda: None)
    assert not target.exists()
    assert source.read_bytes() == raw



@pytest.mark.parametrize("field", ("use_box_distance", "marking_version"))
def test_review_committed_source_rejects_bool_numeric_alias(tmp_path, field):
    from copy import deepcopy
    source, raw, snapshot = _copy_source(tmp_path)
    stamp = source.stat().st_mtime_ns
    changed = deepcopy(snapshot)
    if field == "use_box_distance":
        assert changed[field] is False
        changed[field] = 0
    else:
        changed["tail_lower_v_factory_square_marking"]["version"] = True
    assert changed == snapshot  # ordinary Python equality is insufficient
    digest = sha256(raw).hexdigest()
    target = tmp_path / "alias_REVIEW_ONLY_NOT_FOR_NC.dxf"
    with pytest.raises(ValueError, match="TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED"):
        api.project_saved_tail_v_marking_preview(source, changed, expected_source_sha256=digest)
    with pytest.raises(ValueError, match="TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED"):
        _export(source, changed, target, digest, lambda: None)
    assert not target.exists()
    assert (source.read_bytes(), source.stat().st_mtime_ns) == (raw, stamp)


def test_review_late_committed_alias_drift_rolls_back(tmp_path):
    source, raw, snapshot = _copy_source(tmp_path)
    stamp = source.stat().st_mtime_ns
    target = tmp_path / "late-alias_REVIEW_ONLY_NOT_FOR_NC.dxf"
    calls = []
    def mutate_committed_source():
        calls.append("guard")
        if len(calls) == 3:
            snapshot["tail_lower_v_factory_square_marking"]["version"] = True
    with pytest.raises(ValueError, match="TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED"):
        _export(source, snapshot, target, sha256(raw).hexdigest(), mutate_committed_source)
    assert len(calls) == 3 and not target.exists()
    assert (source.read_bytes(), source.stat().st_mtime_ns) == (raw, stamp)


def test_real_project_controller_saveas_reload_keeps_tail_review_source(tmp_path):
    """The actual persisted W620 Main source survives the normal project port."""
    from phase6_project_controller import Phase6ProjectController

    source, raw, initial = _copy_source(tmp_path)
    controller = Phase6ProjectController(
        read_project=project.read_project, write_project=project.write_project,
        schema=project.PROJECT_SCHEMA,
    )
    _, committed = controller.load(source)
    assert committed == initial == controller.committed_snapshot()
    saved_path = tmp_path / "controller-saveas.p6fold"
    controller.save(saved_path, controller.committed_snapshot, active_part_hint="tail")
    _, reopened = controller.load(saved_path)
    assert reopened == initial == controller.committed_snapshot()
    assert api.requires_tail_v_first_article_confirmation(
        reopened, {"tail": True}, draw_stock=False, group_mode=None,
    )
    assert not api.is_tail_v_first_article_dimension_source(reopened)

    target = tmp_path / "controller_REVIEW_ONLY_NOT_FOR_NC.dxf"
    saved_bytes = saved_path.read_bytes()
    saved_stamp = saved_path.stat().st_mtime_ns
    epoch = controller.project_load_epoch

    def guard():
        assert controller.project_load_epoch == epoch
        assert controller.committed_snapshot() == reopened
        assert not controller.has_draft

    _export(saved_path, reopened, target, sha256(saved_bytes).hexdigest(), guard)
    drawing = ezdxf.readfile(target)
    assert drawing.header["$INSUNITS"] == 4 and not drawing.audit().errors
    assert Counter(e.dxf.layer for e in drawing.modelspace()) == {
        "CUTTING": 5, "BEND": 5, "MARKING": 1,
    }
    assert saved_path.read_bytes() == saved_bytes
    assert saved_path.stat().st_mtime_ns == saved_stamp
    assert source.read_bytes() == raw


def test_actual_primary_button_saved_w620_sharp_v_review_and_selection_drift(
    tmp_path, monkeypatch,
):
    """Native packaged Main: actual saved fixture, original button and writer."""
    import os
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        pytest.skip("native WHD GUI requires a real Tk/Xvfb display")
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import gui

    source, raw, _ = _copy_source(tmp_path)
    initial_stamp = source.stat().st_mtime_ns
    output = tmp_path / "review"
    output.mkdir()
    errors, callbacks, pickers = [], [], []
    root = tk.Tk()
    root.geometry("1600x1050+0+0")
    root.report_callback_exception = lambda *_args: callbacks.append(_args[-1])
    monkeypatch.setattr(messagebox, "showerror",
                        lambda title, detail, **kw: errors.append((title, detail)))
    monkeypatch.setattr(messagebox, "showinfo", lambda *args, **kw: None)

    def choose(**kw):
        pickers.append(kw)
        return str(output)

    monkeypatch.setattr(filedialog, "askdirectory", choose)
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        host.load_phase6_project(source, open_designer=True)
        root.update()
        designer = host.fold_designer_app
        designer.activate_part("tail")
        root.update()
        assert designer._phase6_input_snapshot[api.TAIL_LOWER_V_SNAPSHOT_KEY] == "v90"
        assert api.TAIL_LOWER_V_SQUARE_MARKING_KEY in designer._phase6_input_snapshot
        for name in ("export_z_var", "export_head_var", "export_tail_var",
                     "export_door_var", "export_base_plate_var", "export_ib_var",
                     "export_ib_door_var"):
            getattr(host, name).set(name == "export_tail_var")
        host.draw_stock_var.set(False)
        root.update()
        assert not errors and not callbacks, (errors, callbacks)
        assert designer.output_export_button.winfo_exists()
        designer.output_export_button.invoke()
        root.update()
        assert not errors and not callbacks, (
            errors, callbacks,
            sorted(set(designer._phase6_input_snapshot) ^
                   set(host.project_controller.committed_snapshot())),
        )
        assert len(pickers) == 1
        target = output / "tail_V_2D_REVIEW_ONLY_NOT_FOR_NC.dxf"
        assert tuple(output.glob("*.dxf")) == (target,)
        assert target.exists()
        drawing = ezdxf.readfile(target)
        assert drawing.header["$INSUNITS"] == 4 and not drawing.audit().errors
        assert Counter(e.dxf.layer for e in drawing.modelspace()) == {
            "CUTTING": 5, "BEND": 5, "MARKING": 1,
        }
        old_output = (target.read_bytes(), target.stat().st_mtime_ns)

        # The same real Main button may not publish after the operator changes
        # selected parts during the actual folder chooser.
        drift = tmp_path / "drift"
        drift.mkdir()

        def choose_after_selection_change(**kw):
            host.export_head_var.set(True)
            return str(drift)

        monkeypatch.setattr(filedialog, "askdirectory", choose_after_selection_change)
        designer.output_export_button.invoke()
        root.update()
        assert errors and not callbacks, (errors, callbacks)
        assert not tuple(drift.glob("*.dxf"))
        assert (target.read_bytes(), target.stat().st_mtime_ns) == old_output
        assert source.read_bytes() == raw
        assert source.stat().st_mtime_ns == initial_stamp
    finally:
        root.destroy()


def test_saved_w620_review_transport_accepts_only_unchanged_runtime_preset(tmp_path, monkeypatch):
    """Saved project + actual export callback, without claiming native Tk."""
    from copy import deepcopy
    from types import SimpleNamespace
    from gui_modules.project import export_actions as actions
    from phase6_project_controller import Phase6ProjectController

    source, raw, snapshot = _copy_source(tmp_path)
    controller = Phase6ProjectController(
        read_project=project.read_project, write_project=project.write_project,
        schema=project.PROJECT_SCHEMA,
    )
    _, committed = controller.load(source)
    assert committed == snapshot
    # open_original_fold_designer adds this exact runtime-only key after
    # capturing the committed project. Existing family-switch tests require
    # this key to remain in the Designer, not in the project snapshot.
    runtime = deepcopy(snapshot)
    runtime["_runtime_family_presets"] = {"金庫型": {}}
    designer = SimpleNamespace(_phase6_input_snapshot=runtime)
    host = SimpleNamespace(project_controller=controller, fold_designer_app=designer)
    errors = []
    monkeypatch.setattr(actions.messagebox, "showerror",
                        lambda title, detail: errors.append((title, detail)))
    monkeypatch.setattr(actions.messagebox, "showinfo", lambda *args: None)
    output = tmp_path / "out"
    output.mkdir()
    monkeypatch.setattr(actions.filedialog, "askdirectory", lambda **kw: str(output))
    guard = actions._current_authoritative_export_guard(designer, runtime, host=host)
    result = actions._export_saved_tail_v_2d_review(host, designer, runtime, guard)
    assert result is not None and not errors, errors
    target = output / "tail_V_2D_REVIEW_ONLY_NOT_FOR_NC.dxf"
    document = ezdxf.readfile(target)
    assert document.header["$INSUNITS"] == 4 and not document.audit().errors
    assert Counter(e.dxf.layer for e in document.modelspace()) == {
        "CUTTING": 5, "BEND": 5, "MARKING": 1,
    }
    before = target.read_bytes(), target.stat().st_mtime_ns
    new_output = tmp_path / "changed"
    new_output.mkdir()

    # The runtime-only preset is not persisted but still must be unchanged
    # during one export. The persisted geometry source must remain exact.
    def change_runtime(**kw):
        designer._phase6_input_snapshot["_runtime_family_presets"]["金庫型"]["w"] = 621
        return str(new_output)

    monkeypatch.setattr(actions.filedialog, "askdirectory", change_runtime)
    assert actions._export_saved_tail_v_2d_review(host, designer, runtime, guard) is None
    assert errors[-1][1] == "專案或出圖選取已變更，請重新確認、存檔後再輸出。"
    assert not list(new_output.glob("*.dxf"))
    designer._phase6_input_snapshot = deepcopy(snapshot)
    designer._phase6_input_snapshot["_runtime_family_presets"] = {"金庫型": {}}
    designer._phase6_input_snapshot["w"] = 621
    called = []
    monkeypatch.setattr(actions.filedialog, "askdirectory", lambda **kw: called.append(kw))
    assert actions._export_saved_tail_v_2d_review(
        host, designer, designer._phase6_input_snapshot, lambda: None,
    ) is None
    assert not called
    assert errors[-1][1] == "專案或出圖選取已變更，請重新確認、存檔後再輸出。"
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    assert source.read_bytes() == raw


def test_review_saved_source_materialized_legacy_defaults_are_not_edits(tmp_path):
    from copy import deepcopy
    source, raw, saved = _copy_source(tmp_path)
    digest = sha256(raw).hexdigest()
    committed = deepcopy(saved)
    committed.pop("panel_name", None)
    committed["door_indicator_offset"] = tuple(committed["door_indicator_offset"])
    runtime = deepcopy(saved)
    runtime.update(bottom_hole_r=api.project_operator_factory_default_settings()["bottom_hole_r"],
                   ui_text_size="medium", _runtime_family_presets={})
    assert api.resolve_saved_tail_v_review_snapshot(
        source, committed, runtime, expected_source_sha256=digest) == saved
    for key, value in (("bottom_hole_r", 30), ("w", 621), ("unknown", 0),
                       ("panel_name", "different")):
        bad = {**runtime, key: value}
        with pytest.raises(ValueError, match="TAIL_V_SAVED_COMMITTED_SNAPSHOT_CHANGED"):
            api.resolve_saved_tail_v_review_snapshot(
                source, committed, bad, expected_source_sha256=digest)
    assert source.read_bytes() == raw


@pytest.mark.parametrize("defect", ["cutting_bulge", "cutting_width", "cutting_height", "bend_height", "marking_bulge"])
def test_w620_review_rejects_corrupt_serializer_before_sealing(tmp_path, monkeypatch, defect):
    """Real saved W620: XY endpoint equality must not certify an arc or off-plane cut."""
    from ae_engine import dxf_serialization
    source, raw, snapshot = _copy_source(tmp_path)
    target = tmp_path / "bad_REVIEW_ONLY_NOT_FOR_NC.dxf"
    stamp = source.stat().st_mtime_ns
    original = dxf_serialization.save_scene_dxf

    def corrupt(path, scene):
        original(path, scene)
        doc = ezdxf.readfile(path)
        layer = defect.split("_", 1)[0].upper()
        item = next(e for e in doc.modelspace() if e.dxf.layer == layer
                    and e.dxftype() == ("LINE" if layer == "BEND" else "LWPOLYLINE"))
        if defect.endswith("bulge"):
            vertices = list(item.get_points("xyseb"))
            vertices[0] = (*vertices[0][:4], 0.25)
            item.set_points(vertices, format="xyseb")
        elif defect.endswith("width"):
            item.dxf.const_width = 1.0
        elif layer == "BEND":
            item.dxf.end = (item.dxf.end.x, item.dxf.end.y, 1.5)
        else:
            item.dxf.elevation = 1.5
        doc.saveas(path)
        assert not ezdxf.readfile(path).audit().errors

    monkeypatch.setattr(dxf_serialization, "save_scene_dxf", corrupt)
    with pytest.raises(ValueError, match="TAIL_V_REVIEW_DXF_READBACK_CHANGED"):
        _export(source, snapshot, target, sha256(raw).hexdigest(), lambda: None)
    assert not target.exists()
    assert source.read_bytes() == raw and source.stat().st_mtime_ns == stamp
