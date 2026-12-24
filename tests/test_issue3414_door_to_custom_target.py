"""Saved ordinary door ink must target a separately owned CustomFold sheet."""
from hashlib import sha256
from pathlib import Path
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from phase6_designer_workspace import Phase6DesignerWorkspace
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_custom_source_owner import _create, _snapshot, _stock


@pytest.mark.parametrize("shape", ["line", "group"])
def test_saved_door_line_to_saved_custom_target(tmp_path, shape):
    def save(name, snapshot):
        path = write_project(tmp_path / name, {"schema": PROJECT_SCHEMA, "snapshot": snapshot})
        return path, read_project(path)["snapshot"]

    def digest(path):
        return sha256(path.read_bytes()).hexdigest()

    donor = read_project(Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold")["snapshot"]
    geometry = api.resolve_saved_ordinary_copy_geometry(donor, "door")
    opened = api.open_selected_ordinary_marking_modal_source(donor, geometry, "door")
    point = opened.context.render_data.material.representative_point()
    if shape == "line":
        mark = opened.create((), midpoint=Vec2(point.x, point.y), length=8, angle_deg=0)
    else:
        mark = api.create_physical_sheet_mark(opened, (), tool="l", center=Vec2(point.x, point.y), arm_x=4, arm_y=6)
    workspace = Phase6DesignerWorkspace.from_snapshot(donor)
    update = api.prepare_workspace_initial_owner_marking_commit(donor, opened, opened, (mark,))
    assert workspace.commit_owner_marking_update(update, model=donor["model"], read_current_receipt=lambda: opened)
    donor_path, donor = save("door.p6fold", {**donor, "workspace": workspace.snapshot()})
    source = dict(source_snapshot=donor, source_project_path=donor_path,
                  source_project_sha256=digest(donor_path), source_part_key="door",
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    choice, kind, *_ = api.list_saved_endcap_marking_copy_candidates(source)[0]
    assert kind in ("line", "l")
    workspace, key = _create()
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    workspace.stash_features(key, (CircleFeature(4, FeatureAnchor.TOP_RIGHT, Vec2(-10, -10)),))
    def stock(snapshot, part_key):
        from ae_engine.custom_fold_api import custom_saved_part_inputs
        profiles, features = custom_saved_part_inputs(snapshot, part_key)
        render = api.build_part_render_data(api.custom_part_spec(snapshot, part_key, profiles=profiles, features=features))
        return render, api.selected_normal_marking_inventory(part_key, render)
    target_path, target_snapshot = save("custom.p6fold", _snapshot(workspace))
    _, target_geometry = stock(target_snapshot, key)
    target = dict(target_snapshot=target_snapshot, target_project_path=target_path,
                  target_project_sha256=digest(target_path), target_part_key=key,
                  target_live_snapshot=target_snapshot, target_live_geometry=target_geometry,
                  target_opened_receipt=api.verify_custom_marking_stock(target_snapshot, key, target_geometry),
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    assert api.resolve_workspace_physical_root_owner(target_snapshot, key)
    api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source, target=target)
    preserved_project = (digest(target_path), target_path.stat().st_mtime_ns)
    preserved_dxf = tmp_path / "existing.dxf"
    api.save_part_render_data_dxf(stock(target_snapshot, key)[0], preserved_dxf, verify_reopen=True)
    preserved_output = (digest(preserved_dxf), preserved_dxf.stat().st_mtime_ns)
    # Exact saved donor/target claims cannot alias different persisted types,
    # even if Python mapping equality and the real manufacturing inputs agree.
    from copy import deepcopy
    source_alias = deepcopy(donor)
    assert source_alias["use_box_distance"] is False
    source_alias["use_box_distance"] = 0
    target_alias = deepcopy(target_snapshot)
    assert type(target_alias["t"]) is int
    target_alias["t"] = float(target_alias["t"])
    assert source_alias == donor and target_alias == target_snapshot
    missed = []
    for role, operation in (
        ("SOURCE", lambda: api.list_saved_endcap_marking_copy_candidates(
            {**source, "source_snapshot": source_alias})),
        ("TARGET", lambda: api.verify_saved_endcap_marking_copy(
            source_group_id=choice, source=source,
            target={**target, "target_snapshot": target_alias})),
    ):
        try:
            operation()
        except ValueError as exc:
            assert str(exc) == "MANUAL_COPY_" + role + "_SAVED_SNAPSHOT_MISMATCH"
        else:
            missed.append(role)
    assert not missed, f"malformed saved claim accepted: {missed}"
    assert preserved_project == (digest(target_path), target_path.stat().st_mtime_ns)
    assert preserved_output == (digest(preserved_dxf), preserved_dxf.stat().st_mtime_ns)
    assert digest(donor_path) == source["source_project_sha256"]
    old_bytes = donor_path.read_bytes()
    donor_path.write_bytes(old_bytes + b"\n")
    import pytest
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source, target=target)
    assert preserved_project == (digest(target_path), target_path.stat().st_mtime_ns)
    assert preserved_output == (digest(preserved_dxf), preserved_dxf.stat().st_mtime_ns)
    donor_path.write_bytes(old_bytes)
    other, other_key = _create()
    assert other_key == key
    other_snapshot = _snapshot(other)
    _, other_geometry = _stock(other_snapshot, key)
    with pytest.raises(ValueError, match="MANUAL_COPY_TARGET_EDITOR_SESSION_STALE"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,
            target={**target, "target_live_snapshot": other_snapshot, "target_live_geometry": other_geometry})
    assert preserved_project == (digest(target_path), target_path.stat().st_mtime_ns)
    assert preserved_output == (digest(preserved_dxf), preserved_dxf.stat().st_mtime_ns)
    from ae_engine.operator_custom_marking_stock import open_custom_placement_draft
    target_opened = open_custom_placement_draft(target_snapshot, key, target_geometry)
    original_render = stock(target_snapshot, key)[0]
    point = original_render.material.representative_point()
    before_dxf = tmp_path / "custom-before.dxf"
    api.save_part_render_data_dxf(original_render, before_dxf, verify_reopen=True)
    old = (digest(before_dxf), before_dxf.stat().st_mtime_ns)
    with pytest.raises(ValueError):
        api.place_saved_endcap_marking_copy(source_group_id=choice, source=source,
            target=target, target_features=(), target_position=Vec2(-500, -500))
    assert old == (digest(before_dxf), before_dxf.stat().st_mtime_ns)
    from ae_engine.sheetmetal_drawing import CirclePrimitive
    hole = next(row for row in original_render.scene.primitives if isinstance(row, CirclePrimitive) and row.layer == "CUTTING")
    with pytest.raises(ValueError):
        api.place_saved_endcap_marking_copy(source_group_id=choice, source=source,
            target=target, target_features=(), target_position=hole.center)
    assert old == (digest(before_dxf), before_dxf.stat().st_mtime_ns)
    copied = api.place_saved_endcap_marking_copy(source_group_id=choice, source=source,
        target=target, target_features=(), target_position=Vec2(point.x, point.y))
    draft = api.open_workspace_owner_marking_draft(target_snapshot, target_opened)
    update = api.prepare_workspace_owner_marking_commit(target_snapshot, draft, target_opened, (copied,))
    assert workspace.commit_owner_marking_update(update, model=target_snapshot["model"],
        read_current_receipt=lambda: open_custom_placement_draft(_snapshot(workspace), key, stock(_snapshot(workspace), key)[1]),
        read_current_source=lambda: _snapshot(workspace))
    _, final = save("copied.p6fold", _snapshot(workspace))
    _, final_geometry = stock(final, key)
    out = tmp_path / "copied.dxf"
    api.save_verified_custom_owner_marking_dxf(key, out, read_current=lambda: (final, final_geometry))
    from tests.test_issue3414_saved_c_divider_marking import _raw
    import ezdxf
    doc = ezdxf.readfile(out)
    assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
    assert _raw(before_dxf, {"CUTTING", "BEND", "BLIND_HOLE"}) == _raw(out, {"CUTTING", "BEND", "BLIND_HOLE"})
    assert len(_raw(out, {"MARKING"})) - len(_raw(before_dxf, {"MARKING"})) == (1 if shape == "line" else 2)
    assert old == (digest(before_dxf), before_dxf.stat().st_mtime_ns)


def test_custom_check_receipt_and_verified_writer_are_separate(tmp_path):
    import ezdxf
    import pytest
    from tests.test_issue3414_custom_source_owner import _receipt
    from tests.test_issue3414_saved_c_divider_marking import _raw

    workspace, key = _create()
    initial = _snapshot(workspace)
    path = write_project(tmp_path / 'custom-input.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': initial})
    saved = read_project(path)['snapshot']
    workspace = Phase6DesignerWorkspace.from_snapshot(saved)
    original, geometry = _stock(saved, key)
    before = tmp_path / 'before.dxf'
    api.save_part_render_data_dxf(original, before, verify_reopen=True)
    receipt = _receipt(saved, key)
    point = original.material.representative_point()
    mark = receipt.create((), midpoint=Vec2(point.x, point.y), length=8, angle_deg=0)
    draft = api.open_workspace_owner_marking_draft(saved, receipt)
    update = api.prepare_workspace_owner_marking_commit(saved, draft, receipt, (mark,))
    assert workspace.commit_owner_marking_update(update, model=saved['model'],
        read_current_receipt=lambda: _receipt(_snapshot(workspace), key),
        read_current_source=lambda: _snapshot(workspace))
    path = write_project(tmp_path / 'marked.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': _snapshot(workspace)})
    saved = read_project(path)['snapshot']
    receipt = _receipt(saved, key)
    _, geometry = _stock(saved, key)
    assert receipt.output_capability == 'check_only'
    current = lambda: (saved, geometry)
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED'):
        api.save_confirmed_workspace_owner_marking_dxf(key, tmp_path / 'check.dxf', read_current=current)
    result = tmp_path / 'verified.dxf'
    api.save_verified_custom_owner_marking_dxf(key, result, read_current=current)
    doc = ezdxf.readfile(result)
    assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    assert _raw(before, {'CUTTING', 'BEND', 'BLIND_HOLE'}) == _raw(result, {'CUTTING', 'BEND', 'BLIND_HOLE'})
    assert len(_raw(result, {'MARKING'})) == len(_raw(before, {'MARKING'})) + 1
    original = (sha256(result.read_bytes()).hexdigest(), result.stat().st_mtime_ns)
    replacement_workspace, replacement_key = _create()
    replacement = _snapshot(replacement_workspace)
    _, replacement_geometry = _stock(replacement, replacement_key)
    calls = [0]
    def drift():
        calls[0] += 1
        return current() if calls[0] == 1 else (replacement, replacement_geometry)
    with pytest.raises(ValueError):
        api.save_verified_custom_owner_marking_dxf(key, result, read_current=drift, overwrite=True)
    assert (sha256(result.read_bytes()).hexdigest(), result.stat().st_mtime_ns) == original
