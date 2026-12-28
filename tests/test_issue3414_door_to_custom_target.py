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


def make_saved_vault_endcap_donor(tmp_path, key, *, fixture="vault_overlay_w400_t2_fw25.p6fold"):
    path = tmp_path / f"{key}-unmarked.p6fold"
    path.write_bytes((Path(__file__).parent / "fixtures" / fixture).read_bytes())
    snapshot = read_project(path)["snapshot"]
    geometry = api.resolve_saved_ordinary_copy_geometry(snapshot, key)
    receipt = api.open_selected_ordinary_marking_modal_source(snapshot, geometry, key)
    assert receipt.output_capability == "verified_normal"
    center = receipt.context.render_data.material.representative_point()
    mark = receipt.create((), midpoint=Vec2(center.x, center.y), length=5, angle_deg=0)
    workspace = Phase6DesignerWorkspace.from_snapshot(snapshot)
    update = api.prepare_workspace_initial_owner_marking_commit(snapshot,receipt,receipt,(mark,))
    assert workspace.commit_owner_marking_update(update,model=snapshot["model"],read_current_receipt=lambda:receipt)
    donor = write_project(tmp_path/f"{key}-marked.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":{**snapshot,"workspace":workspace.snapshot()}})
    saved = read_project(donor)["snapshot"]
    return dict(source_snapshot=saved,source_project_path=donor,source_project_sha256=sha256(donor.read_bytes()).hexdigest(),
                source_part_key=key,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry),mark


@pytest.mark.parametrize(("source_key","kind"),[("head","custom"),("tail","divider"),("head","upper"),("tail","side"),("head","top"), ("box_body:left_side","custom"), ("box_body:back","divider"), ("box_body:left_side","upper"), ("box_body:back","side"), ("box_body:left_side","top")])
def test_verified_saved_endcap_reverse_copy_into_existing_physical_owner(tmp_path,source_key,kind):
    from dataclasses import replace
    import ezdxf
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from ae_engine.operator_custom_marking_stock import open_custom_placement_draft
    from ae_engine.receiving_upper_inner_side_frame_owner import KEYS
    from ae_engine.receiving_upper_inner_side_frame_marking import select_saved_selected_side_frame_marking_owner
    from ae_engine.receiving_upper_inner_panel_owner import UPPER_PANEL_KEY
    from ae_engine.receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY,resolve_saved_upper_top_frame_stock
    from tests.test_issue3414_saved_c_divider_source import KEY
    from tests.test_issue3414_saved_c_divider_marking import _raw

    def save(name,snapshot):
        path=write_project(tmp_path/name,{"schema":PROJECT_SCHEMA,"snapshot":snapshot})
        return path,read_project(path)["snapshot"]
    def fp(p):return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns

    body_donor=source_key.startswith("box_body:")
    if body_donor:
        donor_path=tmp_path/"body-donor.p6fold"
        donor_path.write_bytes((Path(__file__).parent/"fixtures"/"issue3414_saved_box_body_piece_marking_donor.p6fold").read_bytes())
        donor=read_project(donor_path)["snapshot"]
        geometry=api.resolve_saved_ordinary_copy_geometry(donor,source_key)
        normalized={**donor,"box_body_structure":donor["workspace"]["box_body_structure"]}
        draft,_=api.open_box_body_piece_marking_modal_source(normalized,geometry,source_key)
        mark,=draft.saved_marks
        source=dict(source_snapshot=donor,source_project_path=donor_path,source_project_sha256=fp(donor_path)[0],source_part_key=source_key,resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    else:
        source,mark=make_saved_vault_endcap_donor(tmp_path,source_key)
    choice,=api.list_saved_endcap_marking_copy_groups(source)
    if kind=="custom":
        workspace,key=_create()
        target_path,snapshot=save("target.p6fold",_snapshot(workspace))
    else:
        key={"divider":KEY,"upper":UPPER_PANEL_KEY,"side":KEYS["left"],"top":TOP_FRAME_KEY}[kind]
        target_path=tmp_path/"target.p6fold"
        target_path.write_bytes((Path(__file__).parent/"fixtures"/"issue3414_r5_single_bay_top_frame.p6fold").read_bytes())
        snapshot=read_project(target_path)["snapshot"]

    def resolve(s):
        if kind=="custom":
            _,g=_stock(s,key)
            receipt=open_custom_placement_draft(s,key,g)
            return g,receipt,receipt.witness
        if kind=="upper":
            _,g=api.resolve_saved_receiving_upper_panel_source(s,key)
        elif kind=="top":
            own=api.open_receiving_upper_top_frame_owner_receipt(s,key,set_index=0,bay_index=0)
            g=api.selected_normal_marking_inventory(key,resolve_saved_upper_top_frame_stock(s,key,expected_owner=own))
        else:
            _,g=api.resolve_saved_receiving_c_divider_source(s,KEY)
        if kind=="side":
            own=select_saved_selected_side_frame_marking_owner(s,part_key=key)
            g=api.selected_normal_marking_inventory(key,api.resolve_saved_upper_side_frame_stock(s,key,expected_owner=own))
            receipt,_=api.open_selected_side_frame_marking_draft(s,own)
        else:
            receipt=api.open_selected_ordinary_marking_modal_source(s,g,key)
        return g,receipt,receipt

    g,opened,binding=resolve(snapshot)
    target=dict(target_snapshot=snapshot,target_project_path=target_path,target_project_sha256=fp(target_path)[0],
                target_part_key=key,target_live_snapshot=snapshot,target_live_geometry=g,target_opened_receipt=binding,
                resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    before=tmp_path/"before.dxf"
    api.save_part_render_data_dxf(opened.context.render_data,before,verify_reopen=True)
    protected={p:fp(p) for p in (source["source_project_path"],target_path,before)}
    if body_donor:
        picker=dict(source_snapshot=source["source_snapshot"],source_project_path=source["source_project_path"],source_project_sha256=source["source_project_sha256"], **{k:v for k,v in target.items() if k!="resolve_saved_geometry"})
        assert api.list_saved_box_body_piece_marking_copy_parts(**picker)==("box_body:left_side","box_body:back")
        # Actual Main does not pass a cached target render to its picker.
        assert api.list_saved_box_body_piece_marking_copy_parts(**{**picker,"target_live_geometry":None})==("box_body:left_side","box_body:back")
        assert api.list_saved_box_body_piece_marking_copy_parts(**{**picker,"target_opened_receipt":None})==()
        assert api.list_saved_box_body_piece_marking_copy_parts(**{**picker,"target_opened_receipt":replace(binding,source_sha256="0"*64)})==()
        if kind=="custom":
            from tests.test_issue3414_scoped_marking_proto import _three_marked_box_donor
            circle_path=_three_marked_box_donor(tmp_path)
            circle_source={**source,"source_project_path":circle_path,"source_snapshot":read_project(circle_path)["snapshot"],"source_project_sha256":fp(circle_path)[0],"source_part_key":"box_body:right_side"}
            circle_id,=api.list_saved_endcap_marking_copy_groups(circle_source)
            circle_picker={**picker,**{k:v for k,v in circle_source.items() if k in ("source_snapshot","source_project_path","source_project_sha256")}}
            assert api.list_saved_box_body_piece_marking_copy_parts(**circle_picker)==("box_body:left_side","box_body:back")
            with pytest.raises(ValueError,match="MANUAL_COPY_CUSTOM_LINE_OR_GROUP_REQUIRED"):
                api.verify_saved_endcap_marking_copy(source_group_id=circle_id,source=circle_source,target=target)
    chosen,current=api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target)
    assert chosen==mark and current.owner_id==opened.owner_id and current.source_sha256==opened.source_sha256
    if kind=="custom" and not body_donor:
        def reject_foreign_renderer(*args):
            pytest.fail("saved endcap donor must replay its own canonical Engine stock")
        assert api.verify_saved_endcap_marking_copy(source_group_id=choice,source={**source,"resolve_saved_geometry":reject_foreign_renderer},target=target)[0]==mark
        other=tmp_path/"receiving-source"
        other.mkdir()
        receiving,receiving_mark=make_saved_vault_endcap_donor(other,"head",fixture="issue3414_r5_single_bay_top_frame.p6fold")
        receiving_choice,=api.list_saved_endcap_marking_copy_groups(receiving)
        with pytest.raises(ValueError, match="MANUAL_COPY_CUSTOM_DOOR_SOURCE_REQUIRED"):
            api.verify_saved_endcap_marking_copy(source_group_id=receiving_choice,source=receiving,target=target)
        raw=source["source_project_path"].read_bytes()
        source["source_project_path"].write_bytes(raw+b"\n")
        with pytest.raises(ValueError,match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
            api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target)
        source["source_project_path"].write_bytes(raw)
        # Restore only the test-owned donor after demonstrating file drift.
        protected[source["source_project_path"]]=fp(source["source_project_path"])
    if body_donor:
        def reject_foreign_renderer(*args):
            pytest.fail("saved split donor must replay its own canonical Engine stock")
        assert api.verify_saved_endcap_marking_copy(source_group_id=choice,source={**source,"resolve_saved_geometry":reject_foreign_renderer},target=target)[0]==mark
        for wrong in ("box_body:right_side", "box_body:back" if source_key.endswith("left_side") else "box_body:left_side"):
            with pytest.raises(ValueError):
                api.verify_saved_endcap_marking_copy(source_group_id=choice,source={**source,"source_part_key":wrong},target=target)
    for bad_target in ({**target,"target_opened_receipt":None},{**target,"target_opened_receipt":replace(binding,source_sha256="0"*64)}):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,target=bad_target)
    for bad_source in ({**source,"source_project_sha256":"0"*64},{**source,"source_version_id":"invalid"}):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=choice,source=bad_source,target=target)
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target,target_features=(),target_position=Vec2(-10000,-10000))
    point=opened.context.render_data.material.representative_point()
    copied=api.place_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target,target_features=(),target_position=Vec2(point.x,point.y))
    assert all(fp(p)==v for p,v in protected.items())
    if kind=="side":
        owner=select_saved_selected_side_frame_marking_owner(snapshot,part_key=key)
        receipt,draft=api.open_selected_side_frame_marking_draft(snapshot,owner)
        update=api.prepare_selected_side_frame_marking_commit(snapshot,draft,receipt,(copied,),owner)
    else:
        draft=api.open_workspace_owner_marking_draft(snapshot,opened)
        update=api.prepare_workspace_owner_marking_commit(snapshot,draft,opened,(copied,))
    if kind=="custom":
        assert workspace.commit_owner_marking_update(update,model=snapshot["model"],read_current_receipt=lambda:opened,read_current_source=lambda:snapshot)
        marked=_snapshot(workspace)
    else:
        marked={**snapshot,api.ROOT_MARKING_STORE_KEY:apply_workspace_owner_marking_commit(snapshot,update,opened)}
    _,final=save("copied.p6fold",marked)
    final_g,final_r,_=resolve(final)
    if kind=="side":
        _,draft=api.open_selected_side_frame_marking_draft(final,select_saved_selected_side_frame_marking_owner(final,part_key=key))
    else:
        draft=api.open_workspace_owner_marking_draft(final,final_r)
    assert draft.saved_marks==(copied,)
    after=tmp_path/"after.dxf"
    if kind=="custom":
        api.save_verified_custom_owner_marking_dxf(key,after,read_current=lambda:(final,final_g))
    else:
        api.save_confirmed_workspace_owner_marking_dxf(key,after,read_current=lambda:(final,final_g))
    assert _raw(before,{"CUTTING","BEND","BLIND_HOLE"})==_raw(after,{"CUTTING","BEND","BLIND_HOLE"})
    assert len(_raw(after,{"MARKING"}))==len(_raw(before,{"MARKING"}))+1
    for p in (before,after):
        doc=ezdxf.readfile(p);assert doc.units==4 and not doc.audit().errors
    assert all(fp(p)==v for p,v in protected.items())
    print(source_key,"->",kind,final_r.owner_id,"two real DXFs, only MARKING +1",flush=True)


@pytest.mark.parametrize("kind,destination", [("top","upper"),("custom","top"),("custom","custom")])
def test_verified_receipted_copy_between_distinct_derived_owners(tmp_path, kind, destination):
    """Existing saved physical owners, including same-file and identical-name distinct catalog rows."""
    from dataclasses import replace
    import ezdxf
    from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
    from ae_engine.operator_custom_marking_stock import open_custom_placement_draft
    from ae_engine.receiving_upper_inner_top_frame_owner import TOP_FRAME_KEY, resolve_saved_upper_top_frame_stock
    from tests.test_issue3414_custom_source_owner import make_saved_receipted_copy_donor
    from tests.test_issue3414_saved_c_divider_marking import _raw

    def fp(p): return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
    def save(name,snapshot):
        p=write_project(tmp_path/name,{"schema":PROJECT_SCHEMA,"snapshot":snapshot})
        return p,read_project(p)["snapshot"]
    source,mark=make_saved_receipted_copy_donor(tmp_path,kind)
    owner_args={k:v for k,v in source.items() if k in ("source_snapshot","source_project_path","source_project_sha256")}
    if kind=="top":
        source["source_owner_receipt"],=api.list_saved_upper_top_frame_marking_copy_owners(**owner_args)
        path,snapshot=source["source_project_path"],source["source_snapshot"]
        key=api.UPPER_PANEL_KEY
    elif destination=="top":
        path=tmp_path/"receiving.p6fold"
        path.write_bytes((Path(__file__).parent/"fixtures/issue3414_r5_single_bay_top_frame.p6fold").read_bytes())
        snapshot=read_project(path)["snapshot"];key=TOP_FRAME_KEY
    else:
        workspace,key=_create()
        path,snapshot=save("custom-target.p6fold",_snapshot(workspace))
        assert key==source["source_part_key"]

    def resolve(s):
        if destination=="custom":
            _,g=_stock(s,key)
            receipt=open_custom_placement_draft(s,key,g)
            return g,receipt,receipt.witness
        if destination=="top":
            own=api.open_receiving_upper_top_frame_owner_receipt(s,key,set_index=0,bay_index=0)
            g=api.selected_normal_marking_inventory(key,resolve_saved_upper_top_frame_stock(s,key,expected_owner=own))
        else:
            _,g=api.resolve_saved_receiving_upper_panel_source(s,key)
        receipt=api.open_selected_ordinary_marking_modal_source(s,g,key)
        return g,receipt,receipt
    g,opened,binding=resolve(snapshot)
    target=dict(target_snapshot=snapshot,target_project_path=path,target_project_sha256=fp(path)[0],
                target_part_key=key,target_live_snapshot=snapshot,target_live_geometry=g,target_opened_receipt=binding,
                resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    choice,=api.list_saved_endcap_marking_copy_groups(source)
    before=tmp_path/"before.dxf"
    api.save_part_render_data_dxf(opened.context.render_data,before,verify_reopen=True)
    protected={p:fp(p) for p in (source["source_project_path"],path,before)}
    chosen,current=api.verify_saved_endcap_marking_copy(source_group_id=choice, source=source,target=target)
    assert chosen==mark and current.owner_id==opened.owner_id
    if kind=="custom":
        picker={**owner_args,"target_snapshot":snapshot,"target_opening_snapshot":snapshot,
                "target_part_key":key,"target_opened_receipt":binding,"target_project_path":path,
                "target_project_sha256":fp(path)[0]}
        assert api.list_saved_custom_marking_copy_parts(**picker)==((source["source_part_key"],"加強板"),)
        assert not api.list_saved_custom_marking_copy_parts(**{**picker,"target_opened_receipt":None})
        assert not api.list_saved_custom_marking_copy_parts(**{**picker,"target_opened_receipt":replace(binding,source_sha256="0"*64)})
    if destination=="custom":
        # Identical stock and catalog name from Save As retains the same owner.
        same_path,same_snapshot=save("same-owner.p6fold",source["source_snapshot"])
        sg,sr,sb=resolve(same_snapshot)
        same={**target,"target_snapshot":same_snapshot,"target_live_snapshot":same_snapshot,
              "target_project_path":same_path,"target_project_sha256":fp(same_path)[0],
              "target_live_geometry":sg,"target_opened_receipt":sb}
        with pytest.raises(ValueError,match="MANUAL_COPY_SAME_PHYSICAL_OWNER"):
            api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,target=same)
        assert not api.list_saved_custom_marking_copy_parts(**{**picker,"target_snapshot":same_snapshot,
            "target_opening_snapshot":same_snapshot,"target_opened_receipt":sb,
            "target_project_path":same_path,"target_project_sha256":fp(same_path)[0]})
    else:
        if kind=="top":
            # Alter the actual live donor record while leaving the exact saved target unchanged.
            own=source["source_owner_receipt"]
            with pytest.raises(ValueError):
                api.verify_saved_endcap_marking_copy(source_group_id=choice,
                    source={**source,"source_owner_receipt":replace(own,owner_id="wrong")},target=target)
            donor_geom=api.selected_normal_marking_inventory(TOP_FRAME_KEY,resolve_saved_upper_top_frame_stock(snapshot,TOP_FRAME_KEY,expected_owner=own))
            donor_receipt=api.open_selected_ordinary_marking_modal_source(snapshot,donor_geom,TOP_FRAME_KEY)
            donor_before=tmp_path/"donor-before.dxf"
            api.save_confirmed_workspace_owner_marking_dxf(TOP_FRAME_KEY,donor_before,read_current=lambda:(snapshot,donor_geom))
            protected[donor_before]=fp(donor_before)
            donor_draft=api.open_workspace_owner_marking_draft(snapshot,donor_receipt)
            assert donor_draft.saved_marks==(mark,)
            remove=api.prepare_workspace_owner_marking_commit(snapshot,donor_draft,donor_receipt,())
            live={**snapshot,api.ROOT_MARKING_STORE_KEY:apply_workspace_owner_marking_commit(snapshot,remove,donor_receipt)}
            with pytest.raises(ValueError,match="MANUAL_COPY_LIVE_DONOR_MARKS_CHANGED"):
                api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,
                    target={**target,"target_live_snapshot":live})
    for bad in (None,replace(binding,source_sha256="0"*64),replace(binding,owner_id="wrong")):
        with pytest.raises(ValueError):
            api.verify_saved_endcap_marking_copy(source_group_id=choice,source=source,target={**target,"target_opened_receipt":bad})
    with pytest.raises(ValueError,match="MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED"):
        api.verify_saved_endcap_marking_copy(source_group_id=choice,source={**source,"source_project_sha256":"0"*64},target=target)
    with pytest.raises(api.ManualCopyPlacementRejected):
        api.place_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target,target_features=(),target_position=Vec2(-10000,-10000))
    point=opened.context.render_data.material.representative_point()
    copied=api.place_saved_endcap_marking_copy(source_group_id=choice,source=source,target=target,target_features=(),target_position=Vec2(point.x,point.y))
    draft=api.open_workspace_owner_marking_draft(snapshot,opened)
    update=api.prepare_workspace_owner_marking_commit(snapshot,draft,opened,(copied,))
    if destination=="custom":
        assert workspace.commit_owner_marking_update(update,model=snapshot["model"],read_current_receipt=lambda:opened,read_current_source=lambda:snapshot)
        marked=_snapshot(workspace)
    else:
        marked={**snapshot,api.ROOT_MARKING_STORE_KEY:apply_workspace_owner_marking_commit(snapshot,update,opened)}
    _,final=save("copied.p6fold",marked)
    final_g,final_r,_=resolve(final)
    assert api.open_workspace_owner_marking_draft(final,final_r).saved_marks==(copied,)
    if kind=="top":
        from ae_engine.operator_root_marking_store import read_workspace_marking_owner_record
        assert read_workspace_marking_owner_record(final,source["source_owner_receipt"].owner_id)["features"]==(mark,)
        donor_after=tmp_path/"donor-after.dxf"
        donor_g=api.selected_normal_marking_inventory(TOP_FRAME_KEY,resolve_saved_upper_top_frame_stock(final,TOP_FRAME_KEY,expected_owner=own))
        api.save_confirmed_workspace_owner_marking_dxf(TOP_FRAME_KEY,donor_after,read_current=lambda:(final,donor_g))
        for p in (donor_before,donor_after):
            doc=ezdxf.readfile(p);assert doc.units==4 and not doc.audit().errors
        assert _raw(donor_before,{"CUTTING","BEND","BLIND_HOLE","MARKING"})==_raw(donor_after,{"CUTTING","BEND","BLIND_HOLE","MARKING"})
    after=tmp_path/"after.dxf"
    if destination=="custom":
        with pytest.raises(ValueError,match="PHYSICAL_MARKING_NORMAL_OUTPUT_UNSUPPORTED"):
            api.save_confirmed_workspace_owner_marking_dxf(key,before,read_current=lambda:(final,final_g),overwrite=True)
        api.save_verified_custom_owner_marking_dxf(key,after,read_current=lambda:(final,final_g))
    else:
        api.save_confirmed_workspace_owner_marking_dxf(key,after,read_current=lambda:(final,final_g))
    assert _raw(before,{"CUTTING","BEND","BLIND_HOLE"})==_raw(after,{"CUTTING","BEND","BLIND_HOLE"})
    assert len(_raw(after,{"MARKING"}))==len(_raw(before,{"MARKING"}))+1
    for p in (before,after):
        doc=ezdxf.readfile(p);assert doc.units==4 and not doc.audit().errors
    assert all(fp(p)==v for p,v in protected.items())
