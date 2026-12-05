"""New cover fastener spacing driven by the actual Engine support centers."""

from dataclasses import replace

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_holes import HoleOptions
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project

TIER = "span_tiers_600_1300_1900"


def _fixed_rows(proposal):
    rows = {}
    for member in proposal.members:
        if member.kind == "fixed" and member.part_key == "box_body":
            rows.setdefault(member.face_id, []).append(member)
    return [sorted(row, key=lambda item: item.world[1]) for row in rows.values()]


@pytest.mark.parametrize(("span", "extra"), [
    (599, 0), (600, 0), (601, 1),
    (1299, 1), (1300, 1), (1301, 2),
    (1899, 2), (1900, 2), (1901, 3), (2015, 3),
])
def test_tiered_front_rails_have_equal_centers_and_physical_pairs(span, extra):
    spec = WirePullBoxSpec(637, span + 25, 223, 3)
    proposal = api.propose_wire_pull_holes(spec, HoleOptions(fixed_layout=TIER))
    assert not proposal.conflicts
    rows = _fixed_rows(proposal)
    assert len(rows) == 2
    cover = {m.group_id: m for m in proposal.members if m.kind == "fixed" and m.part_key == "lid"}
    assert len(cover) == 2 * (extra + 2)
    for row in rows:
        assert len(row) == extra + 2
        assert row[-1].world[1] - row[0].world[1] == span
        assert [b.world[1] - a.world[1] for a, b in zip(row, row[1:])] == pytest.approx(
            [span / (extra + 1)] * (extra + 1)
        )
        assert len({m.group_id for m in row}) == extra + 2
        for m in row:
            matched = cover[m.group_id]
            assert (m.feature.diameter, m.feature.layer, matched.feature.layer) == (5.3, "CUTTING", "CUTTING")
            assert m.world[:2] == pytest.approx(matched.world[:2])
            assert m.world[2] != matched.world[2]
    if span == 601:
        confirmed = api.confirm_wire_pull_hole_topology(spec, proposal, manual=proposal.manual)
        for key in ("box_body", "lid"):
            assert confirmed.part(key).render_data.material.is_valid


def test_layout_source_replays_legacy_without_field_and_new_explicit(tmp_path):
    spec = WirePullBoxSpec(637, 610, 223, 3)
    old = api.propose_wire_pull_holes(spec)
    new = api.propose_wire_pull_holes(spec, HoleOptions(fixed_layout=TIER))
    assert tuple(map(len, _fixed_rows(old))) == (3, 3)
    assert tuple(map(len, _fixed_rows(new))) == (2, 2)
    assert tuple(m for m in old.members if m.kind != "fixed") == tuple(
        m for m in new.members if m.kind != "fixed"
    )
    for label, original in (("old", old), ("new", new)):
        snap = api.build_wire_pull_project_snapshot(spec, original)
        opts = snap["wire_pull_standard"]["options"]
        assert opts.get("fixed_layout") == (None if label == "old" else TIER)
        path = write_project(tmp_path / (label + ".p6fold"), {"schema": PROJECT_SCHEMA, "snapshot": snap})
        restored, _ = api.restore_wire_pull_project_snapshot(read_project(path)["snapshot"])
        assert restored == original
    with pytest.raises(ValueError, match="WIRE_PULL_FIXED_LAYOUT_INVALID"):
        api.propose_wire_pull_holes(spec, replace(new.options, fixed_layout="not-approved"))


def test_legacy_rear_v3_and_new_tiered_rear_overlap_replay(tmp_path):
    import ezdxf
    from pathlib import Path

    fixtures = Path(__file__).parent / "fixtures"
    old_v3_path = fixtures / "issue3508_wire_pull_rear_fixed_pairs_v3.p6fold"
    old_source = read_project(old_v3_path)["snapshot"]
    old_proposal, _ = api.restore_wire_pull_project_snapshot(old_source)
    assert old_proposal.options.fixed_layout == "legacy_pitch"
    assert len(old_source["wire_pull_standard"]["rear_fixed_holes"]["group_ids"]) == 4
    assert api.inspect_wire_pull_saved_export(old_v3_path).manufacturing_blocker is None

    base = read_project(fixtures / "issue3508_wire_pull_rear_4mm.p6fold")["snapshot"]
    old, (bounds, *_) = api.project_wire_pull_opening_controls(base)
    spec = replace(old.spec, height=1390., rear_flat_cover_thickness_mm=None)
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, replace(old.options, fixed_layout=TIER),
        flat_bounds=bounds, manual=old.manual,
    )
    original = api.build_wire_pull_project_snapshot(spec, proposal)
    v2 = api.edit_wire_pull_rear_flat_cover_source(original, enabled=True, cover_thickness_mm=4.)
    identity = ("box_body", "rear")
    receipt = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(v2, identity)
    groups = tuple(dict.fromkeys(m.group_id for m in receipt.members))
    assert receipt.pitch_mm is None
    assert groups == tuple("fixed:rear_flat_cover:" + label for label in (
        "bl", "br", "br:1", "tr", "tl", "tl:1",
    ))
    assert len(receipt.members) == len(groups) * 2
    for body, cover in zip(receipt.members[::2], receipt.members[1::2]):
        assert body.group_id == cover.group_id
        assert body.world[:2] == pytest.approx(cover.world[:2])
        assert body.feature.diameter == 5.3
        assert max(p.x for p in cover.feature.points) - min(p.x for p in cover.feature.points) == pytest.approx(13.)
        assert max(p.y for p in cover.feature.points) - min(p.y for p in cover.feature.points) == pytest.approx(9.)
        assert body.feature.layer == cover.feature.layer == "CUTTING"
    from ae_engine.cabinet_types.wire_pull_project import confirm_rear_flat_cover_fixed_holes
    new_v3 = confirm_rear_flat_cover_fixed_holes(v2, identity=identity, selected_group_ids=groups)
    path = write_project(tmp_path / "new_rear.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": new_v3})
    saved = read_project(path)["snapshot"]
    assert saved["wire_pull_standard"]["rear_fixed_holes"]["group_ids"] == list(groups)
    qualified = api.inspect_wire_pull_saved_export(path)
    assert qualified.manufacturing_blocker is None
    exported = api.save_wire_pull_saved_project_dxf(path, tmp_path / "out",
                                                   expected_source_sha256=qualified.source_sha256)
    _, renders = api.restore_wire_pull_project_snapshot(saved)
    for key in ("box_body", "rear_flat_cover"):
        doc = ezdxf.readfile(exported[key])
        assert doc.units == 4 and not doc.audit().errors
        assert api.verify_saved_part_render_data_dxf(dict(renders)[key], exported[key]).ok

@pytest.mark.requires_tk_display
def test_fresh_main_uses_tiers_and_open_preserves_legacy(tmp_path, monkeypatch):
    import os
    import tkinter as tk
    from tkinter import filedialog, messagebox

    if os.name != "nt" and not os.environ.get("DISPLAY"):
        pytest.skip("requires a live Tk display")
    from gui import Phase6PrimaryApplication

    spec = WirePullBoxSpec(637, 610, 223, 3)
    old = api.propose_wire_pull_holes(spec)
    legacy_snap = api.build_wire_pull_project_snapshot(spec, old)
    old_path = write_project(tmp_path / "legacy.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": legacy_snap})
    old_bytes = old_path.read_bytes()
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda *exc: errors.append(exc[1])
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: None)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        designer._phase6_box_whd.update(w=637, h=610, d=223)
        designer._settings_values["t"] = 3
        menu = designer.baseline_model_combo._phase6_menu
        choice = next(i for i in range(menu.index("end") + 1)
                      if menu.type(i) != "separator" and menu.entrycget(i, "label") == "拉線箱")
        menu.invoke(choice)
        root.update()
        fresh = host.project_controller.committed_snapshot()
        assert not errors, errors
        assert fresh["wire_pull_standard"]["options"]["fixed_layout"] == TIER
        replay, _ = api.restore_wire_pull_project_snapshot(fresh)
        assert tuple(map(len, _fixed_rows(replay))) == (2, 2)
        path = tmp_path / "fresh.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
        designer.project_file_menu.invoke(2)
        root.update()
        assert read_project(path)["snapshot"] == fresh
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kw: str(old_path))
        designer.project_file_menu.invoke(0)
        root.update()
        assert not errors, errors
        assert host.project_controller.committed_snapshot() == legacy_snap
        legacy, _ = api.restore_wire_pull_project_snapshot(legacy_snap)
        assert tuple(map(len, _fixed_rows(legacy))) == (3, 3)
        assert old_path.read_bytes() == old_bytes
    finally:
        root.destroy()
