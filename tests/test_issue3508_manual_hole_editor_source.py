"""Existing standard P1/P2 source and shared editor; no new DXF admission."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _source():
    spec = WirePullBoxSpec(637, 411, 223, 3)
    old = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    mark = replace(old, layer="MARKING", diameter=2., offset=Vec2(460, 280))
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400, 150, 500, 210), manual=(("box_body", (old, mark)),),
    )
    return api.build_wire_pull_project_snapshot(spec, proposal), old, mark


def test_four_scoped_contexts_and_edit_save_reload(tmp_path):
    snapshot, old, mark = _source()
    baseline = deepcopy(snapshot)
    for key in ("box_body", "head", "tail", "lid"):
        draft = api.open_wire_pull_manual_hole_editor(snapshot, key)
        assert draft.context.part_key == key
        assert draft.holes == ((old,) if key == "box_body" else ())
    opened = api.open_wire_pull_manual_hole_editor(snapshot, "box_body")
    assert api.apply_wire_pull_manual_hole_editor(snapshot, "box_body", opened, opened.holes) == baseline
    moved = replace(old, offset=Vec2(410, 260))
    added = replace(old, offset=Vec2(445, 250))
    candidate = api.apply_wire_pull_manual_hole_editor(snapshot, "box_body", opened, (moved, added))
    assert snapshot == baseline
    path = write_project(tmp_path / "edited.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": candidate})
    reloaded = read_project(path)["snapshot"]
    assert api.open_wire_pull_manual_hole_editor(reloaded, "box_body").holes == (moved, added)
    proposal, _ = api.restore_wire_pull_project_snapshot(reloaded)
    original, _ = api.restore_wire_pull_project_snapshot(snapshot)
    assert proposal.members == original.members
    assert mark in dict(proposal.manual)["box_body"]
    assert api.wire_pull_rear_opening_bounds(proposal) == (400, 150, 500, 210)
    current = api.inspect_wire_pull_saved_export(path)
    assert current.manufacturing_blocker is None
    eligible = api.set_wire_pull_rear_opening(original, flat_bounds=None)
    eligible_path = write_project(tmp_path / "eligible.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": api.build_wire_pull_project_snapshot(eligible.spec, eligible),
    })
    proof = api.inspect_wire_pull_saved_export(eligible_path)
    output = tmp_path / "dxf"
    output.mkdir()
    assert len(api.save_wire_pull_saved_project_dxf(
        eligible_path, output, expected_source_sha256=proof.source_sha256,
    )) == 4

    def originals():
        return {f.name: (sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns)
                for f in output.glob("*.dxf")}

    before = originals()
    assert len(api.save_wire_pull_saved_project_dxf(
        path, tmp_path / "edited-dxf", expected_source_sha256=current.source_sha256,
    )) == 4
    with pytest.raises(ValueError, match="WIRE_PULL_SAVED_SOURCE_CHANGED"):
        api.save_wire_pull_saved_project_dxf(
            path, output, expected_source_sha256=proof.source_sha256, overwrite=True,
        )
    assert len(before) == 4 and originals() == before


def test_cross_sheet_stale_owner_duplicate_and_mark_fail_closed():
    snapshot, old, mark = _source()
    before = deepcopy(snapshot)
    opened = api.open_wire_pull_manual_hole_editor(snapshot, "box_body")
    with pytest.raises(ValueError, match="PART_STALE"):
        api.apply_wire_pull_manual_hole_editor(snapshot, "head", opened, ())
    with pytest.raises(ValueError):
        api.open_wire_pull_manual_hole_editor({}, "box_body")
    with pytest.raises(ValueError, match="MATERIAL_CONFLICT"):
        api.apply_wire_pull_manual_hole_editor(snapshot, "box_body", opened, (old, old))
    with pytest.raises(ValueError, match="MATERIAL_CONFLICT"):
        api.apply_wire_pull_manual_hole_editor(snapshot, "box_body", opened, (replace(old, offset=mark.offset),))
    with pytest.raises(ValueError, match="UNSUPPORTED_FEATURE"):
        api.apply_wire_pull_manual_hole_editor(snapshot, "box_body", opened, (replace(mark, offset=Vec2(400, 285)),))
    assert snapshot == before
    changed = api.apply_wire_pull_manual_hole_editor(snapshot, "box_body", opened, ())
    with pytest.raises(ValueError, match="SOURCE_STALE"):
        api.apply_wire_pull_manual_hole_editor(changed, "box_body", opened, (old,))


@pytest.mark.requires_tk_display
def test_native_main_manual_cutting_cancel_confirm_and_reopen(tmp_path, monkeypatch):
    import os
    if not os.environ.get("DISPLAY"):
        pytest.skip("requires native Tk display")
    import tkinter as tk
    from tkinter import filedialog, messagebox
    from gui import Phase6PrimaryApplication

    original, old, mark = _source()
    original_path = write_project(tmp_path / "original.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": original,
    })
    choices = [str(original_path)]
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: choices[-1])
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **kw: errors.append(a))
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **kw: None)

    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    def action(window, label):
        return next(child for child in descendants(window)
                    if isinstance(child, tk.Button) and child.cget("text") == label)

    root = tk.Tk()
    root.geometry("1400x900+0+0")
    root.report_callback_exception = lambda *a: errors.append(a)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors, errors
        controls = app._wire_pull_source_controls
        for label, key in (("封頭", "head"), ("封尾", "tail"), ("前蓋", "lid"), ("箱身", "box_body")):
            menu = app.part_choice_menu
            index = next(i for i in range(menu.index("end") + 1)
                         if menu.type(i) != "separator" and menu.entrycget(i, "label") == label)
            menu.invoke(index)
            root.update()
            assert app.designer_workspace.active_part == key
            controls.manual_holes_button.invoke()
            root.update()
            assert not errors, errors
            window = host.last_unified_hole_editor
            assert window.winfo_exists()
            if key != "box_body":
                action(window, "取消全部").invoke()
                root.update()

        def delete_selected():
            created = next(w for w in descendants(window) if isinstance(w, tk.Listbox)
                           and w.size() == 1 and str(w.get(0)).startswith("01"))
            created.selection_set(0)
            created.event_generate("<<ListboxSelect>>")
            root.update()
            action(window, "刪除選中").invoke()
            root.update()
            assert created.size() == 0
            return created

        created = delete_selected()
        action(window, "↶ 回上一步").invoke()
        root.update()
        assert created.size() == 1
        action(window, "取消全部").invoke()
        root.update()
        assert host.project_controller.committed_snapshot() == original
        controls.manual_holes_button.invoke()
        root.update()
        window = host.last_unified_hole_editor
        delete_selected()
        action(window, "確定全部").invoke()
        root.update()
        assert not errors, errors
        new = host.project_controller.committed_snapshot()
        proposal, _ = api.restore_wire_pull_project_snapshot(new)
        assert old not in dict(proposal.manual)["box_body"] and mark in dict(proposal.manual)["box_body"]
        saved_path = tmp_path / "reopened.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(saved_path))
        app.project_file_menu.invoke(2)
        root.update()
        assert saved_path.is_file()
        choices.append(str(saved_path))
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors, errors
        assert host.project_controller.committed_snapshot() == new
        assert app._phase6_committed_source_result.geometry == host.project_controller.resolve_committed_source_geometry().geometry
    finally:
        root.destroy()
