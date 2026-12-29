"""Custom catalog creation owns identity; ordinary output permission is unchanged."""
from copy import deepcopy

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from phase6_designer_workspace import Phase6DesignerWorkspace
import phase6_project_file as project


def _create():
    workspace = Phase6DesignerWorkspace.from_snapshot({"model": "金庫型"})
    key = workspace.add_custom_part(display_name="加強板", fold_axis="X", transverse_length=300)
    return workspace, key


def _snapshot(workspace):
    return {"model": "金庫型", "t": 2, "workspace": workspace.snapshot()}


def _stock(snapshot, key):
    render = api.build_part_render_data(api.custom_part_spec(snapshot, key))
    return render, api.selected_normal_marking_inventory(key, render)


def _receipt(snapshot, key):
    _, geometry = _stock(snapshot, key)
    return api.open_physical_sheet_marking(key, snapshot=snapshot, geometry=geometry)


def _save(tmp_path, name, snapshot):
    return project.read_project(project.write_project(tmp_path / name, {
        "schema": project.PROJECT_SCHEMA, "snapshot": snapshot,
    }))["snapshot"]


def test_identical_independent_custom_stock_has_distinct_owners(tmp_path):
    a, key = _create()
    b, other = _create()
    assert key == other == "custom:1"
    sa, sb = _snapshot(a), _snapshot(b)
    ra, rb = _receipt(sa, key), _receipt(sb, key)
    assert ra.source_sha256 == rb.source_sha256
    assert ra.owner_id != rb.owner_id
    assert ra.output_capability == rb.output_capability == "check_only"
    with pytest.raises(ValueError, match="ROOT_MARKING_OWNER_STALE"):
        api.open_workspace_owner_marking_draft(sb, ra)
    for snap, receipt in ((sa, ra), (sb, rb)):
        assert api.open_workspace_owner_marking_draft(snap, receipt).saved_marks == ()
        _, inventory = _stock(snap, key)
        with pytest.raises(ValueError, match="PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED"):
            api.open_selected_ordinary_marking_modal_source(snap, inventory, key)


def test_custom_owner_reopen_save_as_and_retirement(tmp_path):
    workspace, key = _create()
    original = _snapshot(workspace)
    receipt = _receipt(original, key)
    reopened = _save(tmp_path, "original.p6fold", original)
    saved_as = _save(tmp_path, "copy.p6fold", reopened)
    restored = Phase6DesignerWorkspace.from_snapshot(saved_as)
    for snap in (reopened, saved_as, _snapshot(restored)):
        current = _receipt(snap, key)
        assert current.owner_id == receipt.owner_id
        assert current.source_sha256 == receipt.source_sha256
        api.open_workspace_owner_marking_draft(snap, receipt)
    assert restored.remove_part(key)
    new = restored.add_custom_part(display_name="加強板", fold_axis="X", transverse_length=300)
    assert new == "custom:2"
    replaced = _snapshot(restored)
    assert api.resolve_workspace_physical_root_owner(replaced, key) is None
    assert _receipt(replaced, new).owner_id != receipt.owner_id
    with pytest.raises(ValueError, match="ROOT_MARKING_OWNER_STALE"):
        api.open_workspace_owner_marking_draft(replaced, receipt)


def test_legacy_custom_no_owner_migration_or_dxf_change(tmp_path):
    workspace, key = _create()
    current = _snapshot(workspace)
    legacy = deepcopy(current)
    legacy["workspace"]["custom_parts"]["items"][key].pop("physical_owner_id")
    legacy = _save(tmp_path, "legacy.p6fold", legacy)
    restored = Phase6DesignerWorkspace.from_snapshot(legacy)
    assert api.resolve_workspace_physical_root_owner(_snapshot(restored), key) is None
    with pytest.raises(ValueError, match="PHYSICAL_MARKING_DURABLE_OWNER_REQUIRED"):
        _receipt(_snapshot(restored), key)
    before, _ = _stock(legacy, key)
    after, _ = _stock(current, key)
    assert before.material.equals(after.material)
    assert before.fold_guides == after.fold_guides
    assert before.scene.primitives == after.scene.primitives
    for name, stock in (("legacy", before), ("current", after)):
        path = tmp_path / (name + ".dxf")
        api.save_part_render_data_dxf(stock, path, verify_reopen=True)
        doc = ezdxf.readfile(path)
        assert not doc.audit().errors
        assert doc.modelspace().query('*[layer=="CUTTING"]')
        assert doc.modelspace().query('*[layer=="BEND"]')
        assert api.verify_saved_part_render_data_dxf(before, path).ok


def test_custom_bound_check_record_cannot_replace_ordinary_dxf(tmp_path):
    from hashlib import sha256
    from ae_engine.sheetmetal_geometry import Vec2

    workspace, key = _create()
    snap = _snapshot(workspace)
    render, inventory = _stock(snap, key)
    destination = tmp_path / "ordinary.dxf"
    api.save_part_render_data_dxf(render, destination, verify_reopen=True)
    before = sha256(destination.read_bytes()).hexdigest()
    receipt = _receipt(snap, key)
    point = render.material.representative_point()
    mark = receipt.create((), midpoint=Vec2(point.x, point.y), length=8, angle_deg=37)
    draft = api.open_workspace_owner_marking_draft(snap, receipt)
    update = api.prepare_workspace_owner_marking_commit(snap, draft, receipt, (mark,))
    with pytest.raises(ValueError, match="PHYSICAL_MARKING_CUSTOM_SOURCE_REQUIRED"):
        workspace.commit_owner_marking_update(
            update, model=snap["model"], read_current_receipt=lambda: _receipt(_snapshot(workspace), key),
        )
    assert workspace.commit_owner_marking_update(
        update, model=snap["model"], read_current_receipt=lambda: _receipt(_snapshot(workspace), key),
        read_current_source=lambda: _snapshot(workspace),
    )
    live = _snapshot(workspace)
    assert api.open_workspace_owner_marking_draft(live, receipt).saved_marks == (mark,)
    with pytest.raises(ValueError, match="PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED"):
        api.save_confirmed_workspace_owner_marking_dxf(
            key, destination, read_current=lambda: (live, inventory), overwrite=True,
        )
    assert sha256(destination.read_bytes()).hexdigest() == before
    assert not ezdxf.readfile(destination).audit().errors


def test_catalog_owner_is_not_caller_assigned_or_duplicate():
    catalog = api.CustomPartCatalog()
    values = dict(display_name="板", fold_axis="X", transverse_length=300)
    key = catalog.add(**values)
    owner = catalog.get(key)["physical_owner_id"]
    with pytest.raises(ValueError, match="CUSTOM_PHYSICAL_OWNER_CREATION_ONLY"):
        catalog.add(**values, physical_owner_id=owner)
    other = catalog.add(**values)
    bad = catalog.snapshot()
    bad["items"][other]["physical_owner_id"] = owner
    with pytest.raises(ValueError, match="CUSTOM_PHYSICAL_OWNER_DUPLICATE"):
        api.CustomPartCatalog(bad)
    assert catalog.update(key, display_name="新名稱")
    assert catalog.get(key)["physical_owner_id"] == owner


def _two_different_custom_sources():
    a, key = _create()
    b, _ = _create()
    a.update_custom_part(key, transverse_length=240)
    return _snapshot(a), _snapshot(b), key


def test_conflicting_catalog_rejected_at_project_write_read_and_api(tmp_path):
    import json
    from hashlib import sha256
    a, b, key = _two_different_custom_sources()
    conflict = deepcopy(b)
    conflict['custom_parts'] = deepcopy(a['workspace']['custom_parts'])
    path = tmp_path / 'existing.p6fold'
    project.write_project(path, {'schema': project.PROJECT_SCHEMA, 'snapshot': a})
    before = sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='CUSTOM_PART_CATALOG_CONFLICT'):
        project.write_project(path, {'schema': project.PROJECT_SCHEMA, 'snapshot': conflict})
    assert sha256(path.read_bytes()).hexdigest() == before
    invalid = tmp_path / 'conflict.p6fold'
    invalid.write_text(json.dumps(project._encode({'schema': project.PROJECT_SCHEMA, 'snapshot': conflict})), encoding='utf-8')
    with pytest.raises(ValueError, match='CUSTOM_PART_CATALOG_CONFLICT'):
        project.read_project(invalid)
    with pytest.raises(ValueError, match='CUSTOM_PART_CATALOG_CONFLICT'):
        api.custom_part_spec(conflict, key)
    with pytest.raises(ValueError, match='CUSTOM_PART_CATALOG_CONFLICT'):
        api.resolve_workspace_physical_root_owner(conflict, key)
    with pytest.raises(ValueError, match='CUSTOM_PART_CATALOG_CONFLICT'):
        Phase6DesignerWorkspace.from_snapshot(conflict)
    matching = deepcopy(a)
    matching['custom_parts'] = deepcopy(a['workspace']['custom_parts'])
    assert _receipt(_save(tmp_path, 'matching.p6fold', matching), key).owner_id == _receipt(a, key).owner_id


def test_custom_receipt_rejects_foreign_canonical_geometry_at_issue_and_accept():
    from dataclasses import replace
    a, b, key = _two_different_custom_sources()
    ra, rb = _receipt(a, key), _receipt(b, key)
    assert ra.source_sha256 != rb.source_sha256
    _, foreign = _stock(b, key)
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_CUSTOM_SOURCE_MISMATCH'):
        api.open_physical_sheet_marking(key, snapshot=a, geometry=foreign)
    # Reproduce an already issued mixed receipt (as in the prior candidate).
    mixed = replace(rb, owner_id=ra.owner_id)
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_CUSTOM_SOURCE_MISMATCH'):
        api.open_workspace_owner_marking_draft(a, mixed)
    assert api.open_workspace_owner_marking_draft(a, ra).saved_marks == ()
    assert api.open_workspace_owner_marking_draft(b, rb).saved_marks == ()


def test_custom_equal_stock_foreign_owner_and_stale_same_owner_stock_rejected(tmp_path):
    from dataclasses import replace
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    a, key = _create()
    b, _ = _create()
    sa, sb = _snapshot(a), _snapshot(b)
    ra, rb = _receipt(sa, key), _receipt(sb, key)
    assert ra.source_sha256 == rb.source_sha256
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_CUSTOM_SOURCE_MISMATCH'):
        api.open_physical_sheet_marking(key, snapshot=sa, geometry=_stock(sb, key)[1])
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_CUSTOM_SOURCE_MISMATCH'):
        api.open_workspace_owner_marking_draft(sa, replace(rb, owner_id=ra.owner_id))
    profiles = api.build_custom_part_profiles(sa, key)
    profiles['X'][1]['len'] += 20
    a.stash_profiles(key, profiles)
    hole = CircleFeature(4, FeatureAnchor.TOP_RIGHT, Vec2(-10,-10))
    a.stash_features(key, (hole,))
    # Match the real project writer: it emits the current workspace and
    # its top-level feature/profile mirrors.
    edited = _save(tmp_path, 'edited.p6fold', {**_snapshot(a), **a.snapshot()})
    restored = Phase6DesignerWorkspace.from_snapshot(edited)
    render = api.build_part_render_data(api.custom_part_spec(
        edited, key, profiles=restored.profiles_for(key), features=restored.features_for(key)))
    new = api.open_physical_sheet_marking(key, snapshot=edited, geometry=api.selected_normal_marking_inventory(key, render))
    assert new.owner_id == ra.owner_id and new.source_sha256 != ra.source_sha256
    assert api.open_workspace_owner_marking_draft(edited, new).saved_marks == ()
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_CUSTOM_SOURCE_MISMATCH'):
        api.open_workspace_owner_marking_draft(edited, ra)
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_CUSTOM_SOURCE_MISMATCH'):
        api.open_workspace_owner_marking_draft({**edited, 't': 3}, new)
    with pytest.raises(ValueError, match='PHYSICAL_MARKING_CUSTOM_SOURCE_MISMATCH'):
        api.prepare_workspace_owner_marking_commit(
            edited, api.open_workspace_owner_marking_draft(edited, new), new, (), proposed_receipt=ra)


def test_custom_owner_survives_receiving_mode_roundtrip(tmp_path):
    dims = {'w': 800, 'h': 1600, 'd': 350}
    source = api.fresh_receiving_mode('set_bay', dims)
    workspace = Phase6DesignerWorkspace.from_snapshot(source)
    key = workspace.add_custom_part(display_name='板', fold_axis='X', transverse_length=240)
    a = {**source, **workspace.snapshot()}
    ra = _receipt(a, key)
    session = api.ReceivingModeSession(a)
    assert session.switch('quantity', dimensions=dims)
    quantity = session.snapshot()
    second = Phase6DesignerWorkspace.from_snapshot(quantity)
    other = second.add_custom_part(display_name='板', fold_axis='X', transverse_length=240)
    assert other == 'custom:2'
    b = {**quantity, **second.snapshot()}
    if 'workspace' in b:
        b['workspace'] = second.snapshot()
    saved = _save(tmp_path, 'quantity.p6fold', b)
    rb = _receipt(saved, other)
    assert ra.owner_id != rb.owner_id
    assert session.switch('set_bay', current_snapshot=saved)
    assert _receipt(session.snapshot(), key).owner_id == ra.owner_id
    assert session.switch('quantity')
    assert _receipt(session.snapshot(), other).owner_id == rb.owner_id


def test_custom17_saved_copy_source_lifecycle_and_existing_dxf(tmp_path):
    """A CHECK-only saved ink donor is not a new manufacturing output route."""
    from hashlib import sha256
    from pathlib import Path
    from ae_engine.sheetmetal_geometry import Vec2

    def digest(path):
        return sha256(path.read_bytes()).hexdigest()

    def write(name, snapshot):
        path = project.write_project(tmp_path / name, {
            "schema": project.PROJECT_SCHEMA, "snapshot": snapshot,
        })
        return path, project.read_project(path)["snapshot"]

    def make_marked():
        w = Phase6DesignerWorkspace.from_snapshot({"model": "金庫型"})
        for i in range(1, 17):
            retired = w.add_custom_part(display_name="retired", fold_axis="X", transverse_length=300)
            assert retired == f"custom:{i}" and w.remove_part(retired)
        key = w.add_custom_part(display_name="加強板", fold_axis="X", transverse_length=300)
        assert key == "custom:17"
        return w, key

    def mark_sheet(w, key):
        snap = _snapshot(w)
        receipt = _receipt(snap, key)
        point = _stock(snap, key)[0].material.representative_point()
        mark = receipt.create((), midpoint=Vec2(point.x, point.y), length=8, angle_deg=37)
        opened = api.open_workspace_owner_marking_draft(snap, receipt)
        update = api.prepare_workspace_owner_marking_commit(snap, opened, receipt, (mark,))
        assert w.commit_owner_marking_update(
            update, model=snap["model"], read_current_receipt=lambda: _receipt(_snapshot(w), key),
            read_current_source=lambda: _snapshot(w),
        )
        return mark

    w, key = make_marked()
    original, _ = _stock(_snapshot(w), key)
    old_dxf = tmp_path / "custom17-ordinary.dxf"
    api.generate_part(api.custom_part_spec(_snapshot(w), key), old_dxf)
    assert api.verify_saved_part_render_data_dxf(original, old_dxf).ok
    assert not ezdxf.readfile(old_dxf).audit().errors
    old = (digest(old_dxf), old_dxf.stat().st_mtime_ns)
    mark = mark_sheet(w, key)
    path, snap = write("donor.p6fold", _snapshot(w))

    def no_substitute(*args):
        pytest.fail("custom donor must replay its own saved catalog, not caller geometry")

    def source(p, s, k=key):
        return dict(source_snapshot=s, source_project_path=p, source_project_sha256=digest(p),
                    source_part_key=k, resolve_saved_geometry=no_substitute)

    original_source = source(path, snap)
    choice, kind, _, _, length = api.list_saved_endcap_marking_copy_candidates(original_source)[0]
    assert kind == "line" and length == pytest.approx(8)
    assert _receipt(snap, key).output_capability == "check_only"
    with pytest.raises(ValueError, match="PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED"):
        api.save_confirmed_workspace_owner_marking_dxf(
            key, old_dxf, read_current=lambda: (snap, _stock(snap, key)[1]), overwrite=True,
        )

    target_path = tmp_path / "target.p6fold"
    target_path.write_bytes((Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    target_snap = project.read_project(target_path)["snapshot"]
    target_geom = api.resolve_saved_ordinary_copy_geometry(target_snap, "door")
    target = dict(target_snapshot=target_snap, target_project_path=target_path,
                  target_project_sha256=digest(target_path), target_part_key="door",
                  target_live_snapshot=target_snap, target_live_geometry=target_geom,
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    dest_receipt = api.open_selected_ordinary_marking_modal_source(target_snap, target_geom, "door")
    point = dest_receipt.context.render_data.material.representative_point()
    cloned = api.place_saved_endcap_marking_copy(
        source_group_id=choice, source=original_source, target=target,
        target_features=(), target_position=Vec2(point.x, point.y),
    )
    assert api.is_manual_straight_mark(cloned) and cloned.points != mark.points
    assert (cloned.points[1].x - cloned.points[0].x) == pytest.approx(mark.points[1].x - mark.points[0].x)
    assert (cloned.points[1].y - cloned.points[0].y) == pytest.approx(mark.points[1].y - mark.points[0].y)
    # Original destination stock has its own normal manufacturing authority.
    target_before = tmp_path / "door-before.dxf"
    api.save_part_render_data_dxf(dest_receipt.source._render, target_before, verify_reopen=True)
    before_target = (digest(target_before), target_before.stat().st_mtime_ns)
    target_bytes = target_path.read_bytes()
    # Confirm must re-read the source file, including a change after placement.
    donor_bytes = path.read_bytes()
    path.write_bytes(donor_bytes + b"\n")
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=original_source, target=target)
    assert target_path.read_bytes() == target_bytes
    assert (digest(target_before), target_before.stat().st_mtime_ns) == before_target
    path.write_bytes(donor_bytes)
    api.verify_saved_endcap_marking_copy(source_group_id=choice, source=original_source, target=target)
    target_ws = Phase6DesignerWorkspace.from_snapshot(target_snap)
    initial = api.prepare_workspace_initial_owner_marking_commit(
        target_snap, dest_receipt, dest_receipt, (cloned,),
    )
    assert target_ws.commit_owner_marking_update(
        initial, model=target_snap["model"], read_current_receipt=lambda: dest_receipt,
    )
    copied_path, copied_snap = write("copied-door.p6fold", {**target_snap, "workspace": target_ws.snapshot()})
    copied_geom = api.resolve_saved_ordinary_copy_geometry(copied_snap, "door")
    copied_receipt = api.open_selected_ordinary_marking_modal_source(copied_snap, copied_geom, "door")
    assert api.open_workspace_owner_marking_draft(copied_snap, copied_receipt).saved_marks == (cloned,)
    assert copied_receipt.source_sha256 == dest_receipt.source_sha256
    target_after = tmp_path / "door-after.dxf"
    api.save_confirmed_workspace_owner_marking_dxf(
        "door", target_after, read_current=lambda: (copied_snap, copied_geom),
    )
    from tests.test_issue3414_saved_c_divider_marking import _raw
    layers = {"CUTTING", "BEND", "BLIND_HOLE"}
    assert _raw(target_before, layers) == _raw(target_after, layers)
    before_ink, after_ink = _raw(target_before, {"MARKING"}), _raw(target_after, {"MARKING"})
    assert len(after_ink) == len(before_ink) + 1
    for dxf in (target_before, target_after):
        doc = ezdxf.readfile(dxf)
        assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
    assert (digest(target_before), target_before.stat().st_mtime_ns) == before_target
    print("TARGET_DXF_MARK_COUNT", len(before_ink), "->", len(after_ink), flush=True)
    # Same donor geometry in a larger scope is not a single-source receipt.
    for changes, error in (({"per_box_count": 2}, "MANUAL_COPY_CUSTOM_SINGLE_SOURCE_REQUIRED"),):
        multi = Phase6DesignerWorkspace.from_snapshot(snap)
        multi.update_custom_part(key, **changes)
        mp, ms = write("multi.p6fold", _snapshot(multi))
        with pytest.raises(ValueError, match=error):
            api.list_saved_endcap_marking_copy_candidates(source(mp, ms))
    with pytest.raises(ValueError, match="MANUAL_COPY_CUSTOM_SINGLE_SOURCE_REQUIRED"):
        api.list_saved_endcap_marking_copy_candidates({**original_source, "source_version_id": "other"})
    with pytest.raises(ValueError, match="MANUAL_COPY_CUSTOM_ORDINARY_TARGET_REQUIRED"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=original_source,
                                           target={**target, "target_part_key": "head"})
    legacy = deepcopy(snap)
    legacy["workspace"]["custom_parts"]["items"][key].pop("physical_owner_id")
    lp, ls = write("legacy-donor.p6fold", legacy)
    with pytest.raises(ValueError, match="PHYSICAL_MARKING_DURABLE_OWNER_REQUIRED"):
        api.list_saved_endcap_marking_copy_candidates(source(lp, ls))
    drift = Phase6DesignerWorkspace.from_snapshot(snap)
    drift.update_custom_part(key, transverse_length=301)
    dp, ds = write("changed-stock.p6fold", _snapshot(drift))
    with pytest.raises(ValueError, match="ROOT_MARKING_SOURCE_STALE"):
        api.list_saved_endcap_marking_copy_candidates(source(dp, ds))
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_SAVED_SNAPSHOT_MISMATCH"):
        api.list_saved_endcap_marking_copy_candidates({**original_source, "source_snapshot": ds})
    saved_as, same = write("saved-as.p6fold", snap)
    assert _receipt(same, key).owner_id == _receipt(snap, key).owner_id
    alias = source(saved_as, same)
    assert api.list_saved_endcap_marking_copy_groups(alias) != (choice,)
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=alias, target=target)
    other, other_key = make_marked()
    assert mark_sheet(other, other_key) == mark
    other_path, other_snap = write("other.p6fold", _snapshot(other))
    assert _receipt(other_snap, key).source_sha256 == _receipt(snap, key).source_sha256
    assert _receipt(other_snap, key).owner_id != _receipt(snap, key).owner_id
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source(other_path, other_snap), target=target)
    assert w.remove_part(key)
    new = w.add_custom_part(display_name="加強板", fold_axis="X", transverse_length=300)
    assert new == "custom:18" and mark_sheet(w, new) == mark
    _, replaced = write("donor.p6fold", _snapshot(w))
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.list_saved_endcap_marking_copy_candidates(original_source)
    with pytest.raises(ValueError, match="MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source(path, replaced, new), target=target)
    assert (digest(old_dxf), old_dxf.stat().st_mtime_ns) == old
    assert api.verify_saved_part_render_data_dxf(original, old_dxf).ok
    print("CUSTOM17_COPY", choice, "=>", cloned.points, "old DXF", old, flush=True)


def make_saved_receipted_copy_donor(tmp_path, kind):
    """Use real catalog / previously saved R5 Receiving stock, not a render substitute."""
    from pathlib import Path
    from hashlib import sha256
    from ae_engine.sheetmetal_geometry import Vec2
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from ae_engine.receiving_upper_inner_side_frame_owner import KEYS, open_receiving_upper_side_frame_owner_receipt
    from tests.test_issue3414_saved_c_divider_source import KEY

    if kind == "custom":
        workspace, key = _create()
        snapshot = _snapshot(workspace)
        render, geometry = _stock(snapshot, key)
        receipt = _receipt(snapshot, key)
    else:
        snapshot = project.read_project(Path(__file__).parent / "fixtures" / "issue3414_r5_single_bay_top_frame.p6fold")["snapshot"]
        if kind == "divider":
            key = KEY
            _, geometry = api.resolve_saved_receiving_c_divider_source(snapshot, key)
        elif kind == "upper":
            key = api.UPPER_PANEL_KEY
            _, geometry = api.resolve_saved_receiving_upper_panel_source(snapshot, key)
        elif kind == "top":
            from ae_engine.receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY, resolve_saved_upper_top_frame_stock
            key = TOP_FRAME_KEY
            owner = api.open_receiving_upper_top_frame_owner_receipt(snapshot, key, set_index=0,bay_index=0)
            geometry = api.selected_normal_marking_inventory(key, resolve_saved_upper_top_frame_stock(snapshot, key, expected_owner=owner))
        else:
            key = KEYS["left"]
            owner = open_receiving_upper_side_frame_owner_receipt(snapshot, key, set_index=0, bay_index=0)
            geometry = api.selected_normal_marking_inventory(key, api.resolve_saved_upper_side_frame_stock(snapshot, key, expected_owner=owner))
        receipt = api.open_selected_ordinary_marking_modal_source(snapshot, geometry, key)
        render = receipt.context.render_data
    draft = api.open_workspace_owner_marking_draft(snapshot, receipt)
    assert not draft.saved_marks
    point = render.material.representative_point()
    mark = receipt.create((), midpoint=Vec2(point.x, point.y), length=5, angle_deg=37)
    update = api.prepare_workspace_owner_marking_commit(snapshot, draft, receipt, (mark,))
    if kind == "custom":
        assert workspace.commit_owner_marking_update(update, model=snapshot["model"], read_current_receipt=lambda: receipt, read_current_source=lambda: snapshot)
        snapshot = _snapshot(workspace)
    else:
        snapshot = {**snapshot, api.ROOT_MARKING_STORE_KEY: apply_workspace_owner_marking_commit(snapshot, update, receipt)}
    path = project.write_project(tmp_path / f"{kind}-donor.p6fold", {"schema": project.PROJECT_SCHEMA, "snapshot": snapshot})
    saved = project.read_project(path)["snapshot"]
    return dict(source_snapshot=saved, source_project_path=path, source_project_sha256=sha256(path.read_bytes()).hexdigest(), source_part_key=key,
                resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry), mark


@pytest.mark.parametrize(("kind", "key"), [("custom", "head"), ("divider", "tail"), ("side", "head")])
def test_receipted_saved_donors_copy_into_verified_vault_endcap(tmp_path, kind, key):
    from pathlib import Path
    from hashlib import sha256
    from dataclasses import replace
    from ae_engine.sheetmetal_geometry import Vec2
    from tests.test_issue3414_saved_c_divider_marking import _raw

    source, mark = make_saved_receipted_copy_donor(tmp_path, kind)
    choice, *_ = api.list_saved_endcap_marking_copy_candidates(source)[0]
    path = tmp_path / "target.p6fold"
    path.write_bytes((Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold").read_bytes())
    snapshot = project.read_project(path)["snapshot"]
    geometry = api.resolve_saved_ordinary_copy_geometry(snapshot, key)
    opened = api.open_selected_ordinary_marking_modal_source(snapshot, geometry, key)
    assert opened.output_capability == "verified_normal"
    target = dict(target_snapshot=snapshot, target_project_path=path, target_project_sha256=sha256(path.read_bytes()).hexdigest(),
                  target_part_key=key, target_live_snapshot=snapshot, target_live_geometry=geometry, target_opened_receipt=opened,
                  resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    before = tmp_path / "before.dxf"
    api.save_part_render_data_dxf(opened.context.render_data, before, verify_reopen=True)
    def fingerprint(p):
        return sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns
    protected = {p: fingerprint(p) for p in (source["source_project_path"], path, before)}
    chosen, current = api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source, target=target)
    assert chosen == mark and current.source_sha256 == opened.source_sha256
    if kind == "custom":
        picker = dict(source_snapshot=source["source_snapshot"], source_project_path=source["source_project_path"],
                      source_project_sha256=source["source_project_sha256"], target_snapshot=snapshot,
                      target_opening_snapshot=snapshot, target_part_key=key, target_opened_receipt=opened,
                      target_project_path=path, target_project_sha256=target["target_project_sha256"])
        assert api.list_saved_custom_marking_copy_parts(**picker) == ((source["source_part_key"], "加強板"),)
        for bad in (None, replace(opened, source_sha256="0"*64), replace(opened, part_key="tail")):
            assert api.list_saved_custom_marking_copy_parts(**{**picker, "target_opened_receipt": bad}) == ()
    for bad in (None, replace(opened, source_sha256="0"*64), replace(opened, owner_id="foreign"), replace(opened, part_key="door")):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source, target={**target, "target_opened_receipt":bad})
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source, target={**target, "target_version_id":"unknown"})
    with pytest.raises(ValueError):
        api.verify_saved_endcap_marking_copy(source_group_id=choice, source={**source, "source_project_sha256":"0"*64}, target=target)
    if kind == "custom":
        receiving_path = tmp_path / "receiving.p6fold"
        receiving_path.write_bytes((Path(__file__).parent / "fixtures" / "issue3414_r5_single_bay_top_frame.p6fold").read_bytes())
        receiving = project.read_project(receiving_path)["snapshot"]
        receiving_geometry = api.resolve_saved_ordinary_copy_geometry(receiving, key)
        receiving_receipt = api.open_selected_ordinary_marking_modal_source(receiving, receiving_geometry, key)
        assert receiving_receipt.output_capability == "verified_normal"
        receiving_target = {**target, "target_snapshot":receiving, "target_live_snapshot":receiving,
                            "target_project_path":receiving_path, "target_project_sha256":fingerprint(receiving_path)[0],
                            "target_live_geometry":receiving_geometry, "target_opened_receipt":receiving_receipt}
        with pytest.raises(ValueError, match="MANUAL_COPY_CUSTOM_ORDINARY_TARGET_REQUIRED"):
            api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source, target=receiving_target)
        assert api.list_saved_custom_marking_copy_parts(**{**picker, "target_snapshot":receiving,
            "target_opening_snapshot":receiving,"target_project_path":receiving_path,
            "target_project_sha256":fingerprint(receiving_path)[0],"target_opened_receipt":receiving_receipt}) == ()
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(source_group_id=choice, source=source, target=target, target_features=(), target_position=Vec2(-10000,-10000))
    point = opened.context.render_data.material.representative_point()
    copied = api.place_saved_endcap_marking_copy(source_group_id=choice, source=source, target=target, target_features=(), target_position=Vec2(point.x,point.y))
    assert all(fingerprint(p)==v for p,v in protected.items())
    workspace = Phase6DesignerWorkspace.from_snapshot(snapshot)
    update = api.prepare_workspace_initial_owner_marking_commit(snapshot, opened, opened, (copied,))
    assert workspace.commit_owner_marking_update(update, model=snapshot["model"], read_current_receipt=lambda:opened)
    saved = _save(tmp_path, "copied.p6fold", {**snapshot, "workspace":workspace.snapshot()})
    geom = api.resolve_saved_ordinary_copy_geometry(saved,key)
    r = api.open_selected_ordinary_marking_modal_source(saved,geom,key)
    assert api.open_workspace_owner_marking_draft(saved,r).saved_marks==(copied,)
    after = tmp_path/"after.dxf"
    api.save_confirmed_workspace_owner_marking_dxf(key,after,read_current=lambda:(saved,geom))
    assert _raw(before,{"CUTTING","BEND","BLIND_HOLE"})==_raw(after,{"CUTTING","BEND","BLIND_HOLE"})
    assert len(_raw(after,{"MARKING"}))==len(_raw(before,{"MARKING"}))+1
    for p in (before,after):
        doc=ezdxf.readfile(p)
        assert doc.units==4 and not doc.audit().errors
    assert all(fingerprint(p)==v for p,v in protected.items())
    print(kind,key,r.owner_id,"true Save/Open, two DXFs, only MARKING +1")
