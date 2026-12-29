"""#2517: actual saved Vault head/tail CUTTING circles map through their OWN WorldSkin."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from copy import deepcopy

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.assembly_scene_part import AssemblyScenePart
from ae_engine.contracts import BoxBodyPartSpec, ManufacturingContext
from ae_engine.sheetmetal_drawing import CirclePrimitive, DrawingScene
from ae_engine.manufacturing_render_data import PartRenderData
from phase6_project_file import write_project, read_project, PROJECT_SCHEMA


def _saved_true_parts(tmp_path):
    source=dict(model="金庫型",w=500.0,h=550.0,d=150.0,t=2.0,
        fw=25.0,yl1=15.0,yr1=15.0,ytop1=16.0,ybottom1=15.0,
        zl1=15.0,zl2=20.0,zr1=15.0,zr2=20.0)
    before=deepcopy(source)
    path=write_project(tmp_path/"vault-pivot-saved.p6fold",
        {"schema":PROJECT_SCHEMA,"snapshot":source})
    reopened=read_project(path)["snapshot"]
    # Project Save/Open legitimately hydrates additional authority fields
    # (Assembly Joint / Quantity). Only exact source fields are immutable.
    assert source == before
    assert all(reopened[key] == value for key, value in source.items())
    ctx=ManufacturingContext(resource_root=Path(__file__).resolve().parents[1])
    # BoxBody must retain its canonical D-W-D Fold. Creating a generic
    # panel with no Fold is rightly rejected by the manufacturing Engine.
    from ae_engine.box_body_fold_profile import (
        build_box_body_profile, profile_to_fold_segments,
    )
    body_fold=build_box_body_profile(reopened)
    # Operator W/H/D is *overall formed outside*. Engine subtracts the
    # actual Head/Tail occupation once; never pre-subtract T here.
    body_spec=BoxBodyPartSpec(width=500,height=550,depth=150,
        thickness=2,frame_width=25,model_name="金庫型",
        fold_profile=profile_to_fold_segments(body_fold))
    body_render=api.build_part_render_data(body_spec,ctx)
    bb=body_render.material.bounds
    body=AssemblyScenePart("box_body",body_render,
        tuple(body_fold),
        ({"len":bb[3]-bb[1],"core":"H"},),"box_body")
    parts=[body]
    saved={}
    for role in ("head","tail"):
        profiles=api.build_endcap_xy_fold_profiles(reopened,part_key=role)
        spec=api.build_endcap_operator_part_spec(reopened,
            model_name="金庫型",is_tail=(role=="tail"),holes=(),
            fold_profiles=profiles)
        render=api.build_part_render_data(spec,ctx)
        circles=[c for c in render.scene.primitives
            if isinstance(c,CirclePrimitive) and c.layer=="CUTTING"
            and c.source_type=="baseline_endcap_hole" and
            abs(c.radius-3.2)<1e-7]
        assert len(circles)>=2, (role, [(c.layer,c.source_type,c.radius) for c in circles])
        mid=(render.material.bounds[0]+render.material.bounds[2])/2
        right=[c for c in circles if c.center.x>mid]
        assert len(right)==1
        saved[role]=right[0]
        parts.append(AssemblyScenePart(role,render,tuple(profiles["X"]),
            tuple(profiles["Y"]),"top" if role=="head" else "bottom"))
    return tuple(parts),saved,source,path


def _source(parts,saved,path,**kwargs):
    from hashlib import sha256
    return api.verify_saved_vault_endcap_pivot_world_sources(parts,
        project_path=path, expected_source_sha256=sha256(path.read_bytes()).hexdigest(),
        finished_dimensions=(500,550,150),sheet_thickness=2,
        saved_cutting_circles=saved,**kwargs)


def test_true_saved_cutting_same_part_world_skin_hole_center(tmp_path):
    parts,saved,source,path=_saved_true_parts(tmp_path)
    # First inspect the true WorldSkin-derived centers rather than asserting
    # the old candidate before seeing the native assembly transform.
    result=_source(parts,saved,path)
    assert result.status=="VERIFIED_ENDCAP_SOURCE_ONLY"
    assert result.manufacturing_authorized is False
    for role,expected_y in (("head",249),("tail",-249)):
        witness=getattr(result,role)
        assert witness.part_key==role
        assert witness.flat_center[0]==pytest.approx(471.5,abs=0.05)
        assert witness.flat_center[1]==pytest.approx(10 if role=="head" else 190,abs=0.05)
        assert witness.world_center.x==pytest.approx(210.5,abs=0.02)
        assert witness.world_center.y==pytest.approx(expected_y,abs=0.02)
        assert witness.world_center.z==pytest.approx(66,abs=0.02)
    assert source["h"]==550


@pytest.mark.parametrize("fake",[
    dict(requested_head_world=(210.5,249,68),requested_tail_world=(210.5,-249,68)),
    dict(requested_head_world=(210.5,250,66)),
    dict(requested_tail_world=(-210.5,-249,66)),
    dict(requested_head_world=(210.5,400,66)),
])
def test_in_envelope_fake_axis_and_outside_false_axis_rejected(tmp_path,fake):
    parts,saved,_,path=_saved_true_parts(tmp_path)
    with pytest.raises(ValueError,match="VAULT_PIVOT_ENDCAP_FAKE_WORLD_AXIS"):
        _source(parts,saved,path,**fake)


def test_wrong_side_and_head_tail_swaps_fail_closed(tmp_path):
    parts,saved,_,path=_saved_true_parts(tmp_path)
    with pytest.raises(ValueError,match="VAULT_PIVOT_ENDCAP_FAKE_WORLD_AXIS|VAULT_PIVOT_SAVED_ENDCAP_CUTTING_CHANGED"):
        _source(parts,saved,path,side="left",requested_head_world=(210.5,249,66))
    rotated=(parts[0],replace(parts[2],part_key="head",placement="top"),
             replace(parts[1],part_key="tail",placement="bottom"))
    with pytest.raises(ValueError,match="VAULT_PIVOT_DETACHED_PART_SOURCE_CHANGED|VAULT_PIVOT_SAVED_ENDCAP_CUTTING_CHANGED|VAULT_PIVOT_ENDCAP_FAKE_WORLD_AXIS|VAULT_PIVOT_ENDCAP_CUTTING_MATERIAL_HOLE_MISMATCH"):
        _source(rotated,saved,path,requested_head_world=(210.5,249,66))


def test_source_mutation_after_saved_source_rejected(tmp_path):
    parts,saved,_,path=_saved_true_parts(tmp_path)
    original_head=parts[1]
    target=saved["head"]
    scene=DrawingScene()
    for item in original_head.render_data.scene.primitives:
        if item is target:
            scene.add(replace(item,center=replace(item.center,y=item.center.y+1)))
        else:
            scene.add(item)
    changed=replace(original_head.render_data,scene=scene)
    altered=(parts[0],replace(original_head,render_data=changed),parts[2])
    with pytest.raises(ValueError,match="VAULT_PIVOT_SAVED_ENDCAP_CUTTING_CHANGED"):
        _source(altered,saved,path)
    assert saved["head"].center.y==pytest.approx(10,abs=0.05)


def test_missing_actual_material_hole_and_mismatched_identity_fail(tmp_path):
    parts,saved,_,path=_saved_true_parts(tmp_path)
    head=parts[1]
    from shapely.geometry import box
    # A circle in ink without cut material is not a CUTTING hole.
    bb=head.render_data.material.bounds
    altered=(parts[0],replace(head,render_data=replace(
        head.render_data,material=box(*bb))),parts[2])
    with pytest.raises(ValueError,match="CUTTING_MATERIAL_HOLE_MISMATCH"):
        _source(altered,saved,path)
    wrong=dict(saved)
    wrong["head"]=saved["tail"]
    with pytest.raises(ValueError,match="SAVED_ENDCAP_CUTTING_CHANGED"):
        _source(parts,wrong,path)


# Dot RED reproductions against exact 587383cee before product remediation.
def test_saved_t2_cannot_be_reverified_with_detached_t1(tmp_path):
    parts,saved,_,path=_saved_true_parts(tmp_path)
    with pytest.raises(ValueError,match="VAULT_PIVOT_"):
        from hashlib import sha256
        api.verify_saved_vault_endcap_pivot_world_sources(
            parts,project_path=path,
            expected_source_sha256=sha256(path.read_bytes()).hexdigest(),
            finished_dimensions=(500,550,150),sheet_thickness=1,
            saved_cutting_circles=saved)


def test_saved_cutting_nan_witness_coordinate_must_fail(tmp_path):
    parts,saved,_,path=_saved_true_parts(tmp_path)
    corrupt=dict(saved)
    original=corrupt["head"]
    corrupt["head"]=replace(original,center=replace(original.center,x=float("nan")))
    with pytest.raises(ValueError,match="VAULT_PIVOT_"):
        _source(parts,corrupt,path)


def test_same_area_ellipse_is_not_actual_round_cutting_hole(tmp_path):
    from shapely.geometry import Polygon,Point
    from shapely.affinity import scale,rotate
    parts,saved,_,path=_saved_true_parts(tmp_path)
    head=parts[1]
    m=head.render_data.material
    cx,cy=saved["head"].center.x,saved["head"].center.y
    holes=[]
    replaced=0
    for ring in m.interiors:
        poly=Polygon(ring)
        if poly.covers(Point(cx,cy)):
            poly=rotate(scale(poly,xfact=1.165,yfact=1/1.165,origin=(cx,cy)),
                        45,origin=(cx,cy))
            replaced+=1
        holes.append(poly.exterior.coords[:])
    assert replaced==1
    altered=(parts[0],replace(head,render_data=replace(
        head.render_data,material=Polygon(m.exterior.coords,holes))),parts[2])
    with pytest.raises(ValueError,match="VAULT_PIVOT_"):
        _source(altered,saved,path)


def test_coordinated_render_cutting_and_witness_shift_cannot_impersonate_saved_project(tmp_path):
    from shapely.geometry import Polygon,Point
    from shapely.affinity import translate
    parts,saved,_,path=_saved_true_parts(tmp_path)
    head=parts[1]
    target=saved["head"]
    cx,cy=target.center.x,target.center.y
    scene=DrawingScene()
    for item in head.render_data.scene.primitives:
        scene.add(replace(item,center=replace(item.center,x=item.center.x-4))
                  if item is target else item)
    old=head.render_data.material
    holes=[]
    for ring in old.interiors:
        p=Polygon(ring)
        holes.append(translate(p,xoff=-4).exterior.coords[:]
                     if p.covers(Point(cx,cy)) else p.exterior.coords[:])
    spoofed=(parts[0],replace(head,render_data=replace(
        head.render_data,scene=scene,
        material=Polygon(old.exterior.coords,holes))),parts[2])
    spoofed_witness=dict(saved)
    spoofed_witness["head"]=replace(target,center=replace(target.center,x=cx-4))
    with pytest.raises(ValueError,match="VAULT_PIVOT_"):
        _source(spoofed,spoofed_witness,path)



@pytest.mark.parametrize("intent",("INSERT","WRAP_OVERLAY"))
def test_saved_real_assembly_intent_must_not_replay_legacy_endcap_skin(tmp_path,intent):
    from hashlib import sha256
    parts,saved,source,path=_saved_true_parts(tmp_path)
    committed=api.commit_assembly_intent_state(
        source,{}, {},intent, available_parts=("box_body","head","tail"),
        project_legacy_corner=True)
    changed=dict(committed.input_snapshot)
    changed["corner_state"]=committed.corner_state
    write_project(path,{"schema":PROJECT_SCHEMA,"snapshot":changed})
    with pytest.raises(ValueError,match="VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"):
        api.verify_saved_vault_endcap_pivot_world_sources(
            project_path=path,
            expected_source_sha256=sha256(path.read_bytes()).hexdigest(),
            finished_dimensions=(500,550,150),sheet_thickness=2)


def test_saved_unsupported_manual_corner_rejected(tmp_path):
    from hashlib import sha256
    parts,saved,source,path=_saved_true_parts(tmp_path)
    changed=dict(source)
    changed["corner_state"]={"head":{"top_left":{"type_id":"INSERT"}}}
    write_project(path,{"schema":PROJECT_SCHEMA,"snapshot":changed})
    with pytest.raises(ValueError,match="VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"):
        api.verify_saved_vault_endcap_pivot_world_sources(
            project_path=path,
            expected_source_sha256=sha256(path.read_bytes()).hexdigest())



def test_saved_insert_overlay_true_joint_control_remains_same_world_holes(tmp_path):
    from hashlib import sha256
    _,_,source,path=_saved_true_parts(tmp_path)
    intent=api.commit_assembly_intent_state(
        source,{},{},"INSERT_OVERLAY",
        available_parts=("box_body","head","tail"),
        project_legacy_corner=True)
    committed={**intent.input_snapshot,"corner_state":intent.corner_state}
    write_project(path,{"schema":PROJECT_SCHEMA,"snapshot":committed})
    result=api.verify_saved_vault_endcap_pivot_world_sources(
        project_path=path,
        expected_source_sha256=sha256(path.read_bytes()).hexdigest())
    assert result.status=="VERIFIED_ENDCAP_SOURCE_ONLY"
    assert result.manufacturing_authorized is False
    assert result.head.world_center.y==pytest.approx(249,abs=.02)
    assert result.tail.world_center.y==pytest.approx(-249,abs=.02)


def test_saved_unsupported_joint_override_cannot_be_silently_sanitized(tmp_path):
    from hashlib import sha256
    _,_,_,path=_saved_true_parts(tmp_path)
    persisted=read_project(path)["snapshot"]
    rows=deepcopy(persisted["assembly_joints"])
    changed=dict(rows[0])
    changed["source"]="USER_ADDED"
    changed["migration_origin"]="USER_EDGE_OVERRIDE"
    rows[0]=changed
    persisted["assembly_joints"]=rows
    write_project(path,{"schema":PROJECT_SCHEMA,"snapshot":persisted})
    with pytest.raises(ValueError,match="VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"):
        api.verify_saved_vault_endcap_pivot_world_sources(
            project_path=path,
            expected_source_sha256=sha256(path.read_bytes()).hexdigest())



def test_saved_relation_forgery_same_legacy_provenance_not_normalized_away(tmp_path):
    # Start with an actual persisted Engine project, then corrupt only the
    # saved Joint edge relation. A later Engine read can sanitize this row;
    # the pivot source verifier must reject the RAW persisted contradiction.
    import json
    from hashlib import sha256
    _,_,_,path=_saved_true_parts(tmp_path)
    payload=json.loads(path.read_text(encoding="utf-8"))
    rows=payload["snapshot"]["assembly_joints"]
    item=next(x for x in rows if x["subject_part"]=="head" and x["edge"]=="TOP")
    assert item["relation"]=="OVERLAY"
    assert item["source"]=="LEGACY_MIGRATED"
    item["relation"]="INSERT"
    path.write_text(json.dumps(payload,ensure_ascii=False),encoding="utf-8")
    with pytest.raises(ValueError,match="VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"):
        api.verify_saved_vault_endcap_pivot_world_sources(
            project_path=path,
            expected_source_sha256=sha256(path.read_bytes()).hexdigest())



@pytest.mark.parametrize("field,value", [
    ("target_part", "tail"),
    ("target_region", "rear"),
    ("subject_region", "bottom"),
    ("clearance_policy", "EXPLICIT"),
    ("clearance_intent", "EXPLICIT"),
    ("solver_constraints", {"clearance_mm": 4.0}),
    ("joint_id", "head:box_body:top:OVERLAY:forged"),
])
def test_saved_joint_full_identity_and_contact_semantics_not_only_relation(tmp_path,field,value):
    import json
    from hashlib import sha256
    _,_,_,path=_saved_true_parts(tmp_path)
    payload=json.loads(path.read_text(encoding="utf-8"))
    rows=payload["snapshot"]["assembly_joints"]
    target=next(row for row in rows
        if row["subject_part"]=="head" and row["edge"]=="TOP")
    assert target["relation"]=="OVERLAY"
    target[field]=value
    path.write_text(json.dumps(payload,ensure_ascii=False),encoding="utf-8")
    with pytest.raises(ValueError,match="VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"):
        api.verify_saved_vault_endcap_pivot_world_sources(
            project_path=path,
            expected_source_sha256=sha256(path.read_bytes()).hexdigest())


def test_saved_joint_duplicate_id_and_extra_conflicting_edge_fail(tmp_path):
    import json
    from hashlib import sha256
    for mutation in ("duplicate_id","duplicate_edge"):
        _,_,_,path=_saved_true_parts(tmp_path)
        payload=json.loads(path.read_text(encoding="utf-8"))
        rows=payload["snapshot"]["assembly_joints"]
        forged=dict(next(row for row in rows if row["subject_part"]=="head" and row["edge"]=="TOP"))
        if mutation=="duplicate_edge":
            forged["joint_id"]="head:box_body:top:other"
        rows.append(forged)
        path.write_text(json.dumps(payload,ensure_ascii=False),encoding="utf-8")
        with pytest.raises(ValueError,match="VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"):
            api.verify_saved_vault_endcap_pivot_world_sources(
                project_path=path,
                expected_source_sha256=sha256(path.read_bytes()).hexdigest())


def test_truly_legacy_no_persisted_joint_rows_may_use_engine_defaults(tmp_path):
    import json
    from hashlib import sha256
    _,_,_,path=_saved_true_parts(tmp_path)
    payload=json.loads(path.read_text(encoding="utf-8"))
    payload["snapshot"].pop("assembly_joints",None)
    payload["snapshot"].pop("assembly_joint_schema_version",None)
    path.write_text(json.dumps(payload,ensure_ascii=False),encoding="utf-8")
    check=api.verify_saved_vault_endcap_pivot_world_sources(
        project_path=path,
        expected_source_sha256=sha256(path.read_bytes()).hexdigest())
    assert check.status=="VERIFIED_ENDCAP_SOURCE_ONLY"
    assert check.manufacturing_authorized is False
    assert check.head.world_center.y==pytest.approx(249,abs=.02)


@pytest.mark.parametrize("mutation", ["missing_rows", "empty_rows", "bool_revision", "float_revision", "float_schema"])
def test_saved_joint_graph_preserves_raw_json_input_contract(tmp_path, mutation):
    import json
    from hashlib import sha256

    _, _, _, path = _saved_true_parts(tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw = payload["snapshot"]
    assert raw["assembly_joint_schema_version"] == 2
    if mutation == "missing_rows":
        del raw["assembly_joints"]
    elif mutation == "empty_rows":
        raw["assembly_joints"] = []
    elif mutation == "float_schema":
        raw["assembly_joint_schema_version"] = 2.0
    else:
        joint = next(row for row in raw["assembly_joints"] if row["subject_part"] == "head")
        assert joint["revision"] == 1
        joint["revision"] = True if mutation == "bool_revision" else 1.0
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    saved = path.read_bytes()
    with pytest.raises(ValueError, match="VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"):
        api.verify_saved_vault_endcap_pivot_world_sources(
            project_path=path, expected_source_sha256=sha256(saved).hexdigest())
    assert path.read_bytes() == saved


def test_saved_vault_pivot_rejects_conflicting_quantity_mirrors(tmp_path):
    """A valid legacy projection must not hide an explicit authored source."""
    import json
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2

    parts, circles, _, base = _saved_true_parts(tmp_path)
    baseline = json.loads(base.read_bytes())
    canonical = baseline["snapshot"]["quantity"]
    authored_snapshot = read_project(base)["snapshot"]
    authored_snapshot.pop("quantity")
    authored_snapshot["part_features"] = {"head": [
        CircleFeature(18.0, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(390.0, 150.0))
    ], "tail": []}
    authored_path = write_project(tmp_path / "authored-quantity.p6fold", {
        "schema": PROJECT_SCHEMA, "snapshot": authored_snapshot,
    })
    authored = json.loads(authored_path.read_bytes())["snapshot"]["quantity"]
    assert read_project(authored_path)["snapshot"]["part_features"]["head"][0].diameter == 18.0

    conflict = "VAULT_PIVOT_SAVED_QUANTITY_SOURCE_CONFLICT"
    cases = (
        ("root-clean-nested-authored", canonical, authored, conflict),
        ("root-authored-nested-clean", authored, canonical, conflict),
        ("equivalent-mirrors", canonical, canonical, None),
        ("nested-only-clean", None, canonical, None),
        ("nested-only-authored", None, authored, "VAULT_PIVOT_AUTHORED_SOURCE_UNSUPPORTED"),
        ("nest-invalid", canonical, {}, "VAULT_PIVOT_SAVED_QUANTITY_SOURCE_INVALID"),
    )
    for name, outer, nested, error in cases:
        doc = deepcopy(baseline)
        doc["snapshot"].update(quantity=outer, workspace={"quantity": nested})
        path = tmp_path / (name + ".p6fold")
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        before = path.read_bytes(), path.stat().st_mtime_ns
        if error is None:
            result = _source(parts, circles, path)
            assert result.status == "VERIFIED_ENDCAP_SOURCE_ONLY"
            assert result.manufacturing_authorized is False
        else:
            with pytest.raises(ValueError, match=f"^{error}$"):
                _source(parts, circles, path)
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_saved_vault_pivot_rejects_authored_holes_in_either_raw_layer(tmp_path):
    import json
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2

    parts, circles, _, base = _saved_true_parts(tmp_path)
    baseline = json.loads(base.read_bytes())
    holes = api.encode_project_value({"head": [
        CircleFeature(18.0, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(390.0, 150.0))
    ]})
    for name, root, nested in (
        ("root-authored", holes, {}),
        ("nested-authored", {}, holes),
        ("nested-null", holes, None),
    ):
        doc = deepcopy(baseline)
        doc["snapshot"].update(part_features=root, workspace={"part_features": nested})
        path = tmp_path / (name + ".p6fold")
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        before = path.read_bytes(), path.stat().st_mtime_ns
        with pytest.raises(ValueError, match="^VAULT_PIVOT_AUTHORED_SOURCE_UNSUPPORTED$"):
            _source(parts, circles, path)
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_saved_vault_pivot_rejects_conflicting_endcap_fw_mirrors(tmp_path):
    parts, circles, source, _ = _saved_true_parts(tmp_path)

    def state(fw):
        return {"mode": "INDEPENDENT", "head": {"follow_box": False, "value": fw},
                "tail": {"follow_box": True, "value": 25}}

    for name, root, nested, should_reject in (
        ("different-fw", state(25), state(31), True),
        ("empty-primary-hides-fw", {}, state(31), True),
        ("equivalent-fw", state(25), state(25), False),
        ("legacy-single-fw", None, state(25), False),
    ):
        snapshot = dict(source, endcap_fw=root, workspace={"endcap_fw": nested})
        path = write_project(tmp_path / (name + ".p6fold"),
                             {"schema": PROJECT_SCHEMA, "snapshot": snapshot})
        before = path.read_bytes(), path.stat().st_mtime_ns
        if should_reject:
            with pytest.raises(ValueError, match="^VAULT_PIVOT_SAVED_ENDCAP_FW_SOURCE_CONFLICT$"):
                _source(parts, circles, path)
        else:
            result = _source(parts, circles, path)
            assert result.status == "VERIFIED_ENDCAP_SOURCE_ONLY"
            assert result.manufacturing_authorized is False
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("nested,error", (
    ({"assembly_type": "INSERT"}, "VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"),
    ({"assembly_type": "WRAP_OVERLAY"}, "VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"),
    ({"corner_state": {"head": {"top_left": {"type_id": "INSERT"}}}},
     "VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED"),
    ({"assembly_type": "INSERT_OVERLAY"}, None),
))
def test_saved_vault_pivot_rechecks_raw_workspace_assembly_source(tmp_path, nested, error):
    import json

    parts, circles, source, _ = _saved_true_parts(tmp_path)
    intent = api.commit_assembly_intent_state(
        source, {}, {}, "INSERT_OVERLAY",
        available_parts=("box_body", "head", "tail"), project_legacy_corner=True,
    )
    original = write_project(tmp_path / "assembly-root.p6fold", {
        "schema": PROJECT_SCHEMA,
        "snapshot": {**intent.input_snapshot, "corner_state": intent.corner_state},
    })
    payload = json.loads(original.read_bytes())
    payload["snapshot"].setdefault("workspace", {}).update(nested)
    path = tmp_path / "assembly-workspace.p6fold"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    before = path.read_bytes(), path.stat().st_mtime_ns
    if error is None:
        checked = _source(parts, circles, path)
        assert checked.status == "VERIFIED_ENDCAP_SOURCE_ONLY"
        assert checked.manufacturing_authorized is False
    else:
        with pytest.raises(ValueError, match=f"^{error}$"):
            _source(parts, circles, path)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
