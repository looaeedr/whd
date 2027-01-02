"""Engine-owned tail rear-pair CHECK; it must never become export authority."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from dataclasses import replace

import pytest
from shapely.geometry import box

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _source(spec=None):
    spec = spec or WirePullBoxSpec(637, 411, 223, 3)
    mark = CircleFeature(2, FeatureAnchor.ABSOLUTE_FINISHED_FACE,
                        Vec2(85, 75), layer="MARKING")
    proposal = api.propose_wire_pull_holes(spec, manual=(("tail", (mark,)),))
    return api.build_wire_pull_project_snapshot(spec, proposal)


def _marks(part):
    return tuple(p for p in part.render_data.scene.primitives if p.layer == "MARKING")


def test_tail_version_requires_exact_integer_and_preserves_file(tmp_path):
    source = _source()
    committed, _, _ = api.confirm_wire_pull_tail_rear_corner_check(source, amount_t=.75)
    broken = deepcopy(committed)
    broken['wire_pull_standard']['version'] = 36.0
    path = tmp_path / 'source.p6fold'
    write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': committed})
    original = (path.read_bytes(), path.stat().st_mtime_ns)
    with pytest.raises(ValueError):
        api.project_wire_pull_tail_rear_corner_check_view(broken)
    with pytest.raises(ValueError):
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': broken})
    assert (path.read_bytes(), path.stat().st_mtime_ns) == original
    raw = path.read_text(encoding="utf-8").replace('"version": 36', '"version": 36.0')
    assert raw != path.read_text(encoding="utf-8")
    bad_path = tmp_path / 'bad.p6fold'
    bad_path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        read_project(bad_path)


def test_tail_corner_check_is_tail_owned_detached_and_save_open_roundtrips(tmp_path):
    source = _source()
    original = deepcopy(source)
    base_proposal, _ = api.restore_wire_pull_project_snapshot(source)
    baseline = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=source),
    )

    preview_proposal, preview = api.preview_wire_pull_tail_rear_corner_check(
        source, amount_t=.75,
    )
    assert preview_proposal == base_proposal
    assert preview.diagnostics.warnings == ("WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY",)
    assert preview.geometry.parts
    assert source == original
    assert preview.geometry.part("head").render_data.material.equals(
        baseline.geometry.part("head").render_data.material)
    assert preview.geometry.part("box_body").formed_world_triangles == baseline.geometry.part("box_body").formed_world_triangles
    assert preview.geometry.part("lid").formed_world_triangles == baseline.geometry.part("lid").formed_world_triangles

    tail_before = baseline.geometry.part("tail")
    tail_after = preview.geometry.part("tail")
    removed = tail_before.render_data.material.difference(tail_after.render_data.material)
    assert removed.area == pytest.approx(50.625)
    assert removed.bounds[1] == pytest.approx(0)
    assert removed.bounds[3] == pytest.approx(17.25)
    assert len(removed.geoms) == 2
    assert tuple(g.bounds[0] for g in removed.geoms) == pytest.approx((0, 637.75))
    baseline_tail_vertices = set(tail_before.render_data.material.exterior.coords)
    assert {(16.5, 0.0), (16.5, 16.5), (0.0, 16.5)} <= baseline_tail_vertices
    assert removed.intersection(box(0, 223, 655, 251)).area == 0
    assert tail_before.render_data.material.covers(tail_after.render_data.material)
    assert tail_after.formed_world_triangles != tail_before.formed_world_triangles
    assert tail_after.mounting_faces == tail_before.mounting_faces
    assert (tail_after.render_data.metadata["wire_pull_corner_rules"][0]
            == tail_before.render_data.metadata["wire_pull_corner_rules"][0]
            == "ENDCAP_TOP_INSERT_STRUCTURAL_CONTACT_V1@1")
    assert tail_after.render_data.metadata["wire_pull_corner_rules"][1] == "WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY"
    assert (preview.geometry.part("head").render_data.metadata["wire_pull_corner_rules"]
            == baseline.geometry.part("head").render_data.metadata["wire_pull_corner_rules"])
    assert _marks(tail_after) == _marks(tail_before)
    assert preview.geometry.part("head").formed_world_triangles == baseline.geometry.part("head").formed_world_triangles

    with pytest.raises(ValueError, match="WIRE_PULL_TAIL_REAR_CORNER_CHECK_ADDS_MATERIAL"):
        api.preview_wire_pull_tail_rear_corner_check(source, amount_t=.25)
    with pytest.raises(ValueError, match="corner reliefs consume blank height"):
        api.preview_wire_pull_tail_rear_corner_check(source, amount_t=100)
    flat = _source(replace(WirePullBoxSpec(637, 411, 223, 3), tail_form="flat"))
    with pytest.raises(ValueError, match="WIRE_PULL_TAIL_REAR_CORNER_CHECK_PART_REQUIRED"):
        api.preview_wire_pull_tail_rear_corner_check(flat, amount_t=.75)

    # This source CUTTING feature is inside the established 0.5T material but
    # occupies stock removed by the larger CHECK. Replay must reject it.
    near_corner_hole = CircleFeature(
        .2, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(17.2, .5), layer="CUTTING",
    )
    hole_proposal = api.propose_wire_pull_holes(
        WirePullBoxSpec(637, 411, 223, 3), manual=(("tail", (near_corner_hole,)),),
    )
    hole_source = api.build_wire_pull_project_snapshot(hole_proposal.spec, hole_proposal)
    api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=hole_source))
    with pytest.raises(ValueError, match="feature outside feature surface: tail"):
        api.preview_wire_pull_tail_rear_corner_check(hole_source, amount_t=.75)

    committed, confirmed_proposal, confirmed = api.confirm_wire_pull_tail_rear_corner_check(
        source, amount_t=.75,
    )
    assert committed["wire_pull_standard"]["version"] == 36
    assert confirmed_proposal == base_proposal
    assert confirmed.geometry.part("tail").render_data.material.equals(tail_after.render_data.material)
    with pytest.raises(ValueError, match="WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY"):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=committed))

    original_path = Path(write_project(tmp_path / "original.p6fold",
                                       {"schema": PROJECT_SCHEMA, "snapshot": source}))
    check_path = Path(write_project(tmp_path / "check.p6fold",
                                    {"schema": PROJECT_SCHEMA, "snapshot": committed}))
    reopened = read_project(check_path)["snapshot"]
    reopened_proposal, reopened_result, _, reopened_amount = api.project_wire_pull_tail_rear_corner_check_view(reopened)
    assert reopened == committed
    assert reopened_proposal == base_proposal
    assert reopened_amount == .75
    assert reopened_result.geometry.part("tail").render_data.material.equals(tail_after.render_data.material)
    assert api.withdraw_wire_pull_tail_rear_corner_check(reopened) == source

    drifted = deepcopy(committed)
    drifted["wire_pull_standard"]["spec"]["width"] += 10
    with pytest.raises(ValueError, match="WIRE_PULL_TAIL_REAR_CORNER_CHECK_SOURCE_CHANGED"):
        api.project_wire_pull_tail_rear_corner_check_view(drifted)

    output = tmp_path / "dxf"
    output.mkdir()
    api.save_wire_pull_saved_project_dxf(
        original_path, output,
        expected_source_sha256=api.inspect_wire_pull_saved_export(original_path).source_sha256,
    )
    original_outputs = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in output.glob("*.dxf")}
    assert original_outputs
    with pytest.raises(ValueError, match="WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY"):
        api.save_wire_pull_saved_project_dxf(
            check_path, output, overwrite=True,
            expected_source_sha256=sha256(check_path.read_bytes()).hexdigest(),
        )
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in output.glob("*.dxf")} == original_outputs


def test_v36_reconfirm_refuses_invalid_existing_source(tmp_path):
    source = _source()
    first, _, _ = api.confirm_wire_pull_tail_rear_corner_check(source, amount_t=.75)
    path = write_project(tmp_path/"valid", {"schema": PROJECT_SCHEMA, "snapshot": first})
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    reopened = read_project(path)["snapshot"]
    for amount, message in (
        (True, "rear_corner_amount_t"),
        (.25, "WIRE_PULL_TAIL_REAR_CORNER_CHECK_ADDS_MATERIAL"),
    ):
        invalid = deepcopy(reopened)
        invalid["wire_pull_standard"]["tail_rear_corner_check"]["amount_t"] = amount
        with pytest.raises(ValueError, match=message):
            api.confirm_wire_pull_tail_rear_corner_check(invalid, amount_t=.80)
        assert invalid["wire_pull_standard"]["tail_rear_corner_check"]["amount_t"] is amount
    second, _, offered = api.confirm_wire_pull_tail_rear_corner_check(reopened, amount_t=.80)
    changed = write_project(tmp_path/"changed", {"schema": PROJECT_SCHEMA, "snapshot": second})
    result = read_project(changed)["snapshot"]
    _, replayed, _, amount = api.project_wire_pull_tail_rear_corner_check_view(result)
    assert amount == .80
    assert replayed.geometry.part("tail").render_data.scene.primitives == offered.geometry.part("tail").render_data.scene.primitives
    with pytest.raises(ValueError, match="WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY"):
        api.inspect_wire_pull_saved_export(changed)
    assert api.withdraw_wire_pull_tail_rear_corner_check(result) == source
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_fresh_controller_opens_only_verified_head_tail_corner_checks(tmp_path):
    from phase6_project_controller import Phase6ProjectController
    methods=(
        ("head",api.confirm_wire_pull_head_rear_corner_check,
         api.project_wire_pull_head_rear_corner_check_view,"WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY","head_rear_corner_check"),
        ("tail",api.confirm_wire_pull_tail_rear_corner_check,
         api.project_wire_pull_tail_rear_corner_check_view,"WIRE_PULL_TAIL_REAR_CORNER_CHECK_ONLY","tail_rear_corner_check"),
    )
    for name,confirm,view,blocker,record in methods:
        source,_,_=confirm(_source(),amount_t=.75)
        path=Path(write_project(tmp_path/(name+".p6fold"),{"schema":PROJECT_SCHEMA,"snapshot":source}))
        old=path.read_bytes(),path.stat().st_mtime_ns
        expected=view(source)[1].geometry
        controller=Phase6ProjectController(read_project=read_project,write_project=write_project,
                                          schema=PROJECT_SCHEMA,route_wire_pull=True)
        saved,_,renders=controller.load_wire_pull_preview(path)
        assert saved==source and controller.project_path==str(path)
        assert tuple(renders)==tuple((part.part_key,part.render_data) for part in expected.parts)
        invalid=deepcopy(source)
        invalid["wire_pull_standard"][record]["base_sha256"]="0"*64
        with pytest.raises(ValueError,match="SOURCE_CHANGED"):
            controller.load_wire_pull_preview(path,snapshot=invalid)
        assert controller.committed_snapshot()==source
        with pytest.raises(ValueError,match=blocker):
            api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source))
        with pytest.raises(ValueError,match=blocker):
            api.inspect_wire_pull_saved_export(path)
        assert (path.read_bytes(),path.stat().st_mtime_ns)==old


def test_shared_rear_corner_controller_refusals_use_chinese_and_keep_physical_source(tmp_path, monkeypatch, caplog):
    """Same UI translation rule for the two existing physical Engine owners."""
    import tkinter as tk
    from types import SimpleNamespace
    import ezdxf
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project_actions import _source_view_result
    from phase6_project_controller import Phase6ProjectController

    spec=WirePullBoxSpec(637,411,223,3)
    mark=CircleFeature(2,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(85,75),layer='MARKING')
    source=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(
        spec,manual=(('head',(mark,)),('tail',(mark,)))))
    path=Path(write_project(tmp_path/'base.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source}))
    original=path.read_bytes(),path.stat().st_mtime_ns
    folder=tmp_path/'formal';folder.mkdir()
    api.save_wire_pull_saved_project_dxf(path,folder,
        expected_source_sha256=api.inspect_wire_pull_saved_export(path).source_sha256)
    old={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.iterdir()}
    observed=[]

    for part,label,version in (('head','封頭',10),('tail','封尾',36)):
        controller=Phase6ProjectController(read_project=read_project,write_project=write_project,
                                          schema=PROJECT_SCHEMA,route_wire_pull=True)
        designer=SimpleNamespace(designer_workspace=SimpleNamespace(active_part=part))
        host=SimpleNamespace(fold_designer_app=designer,project_controller=controller)
        ctl=WirePullSourceControls.__new__(WirePullSourceControls)
        ctl.host=host;ctl.designer=designer;ctl.controller=controller
        designer._wire_pull_source_controls=ctl
        _,routed=controller.load(path)
        baseline,_=_source_view_result(host,routed)
        committed,_,_=controller.load_wire_pull_preview(path,snapshot=routed)
        designer._phase6_input_snapshot=deepcopy(committed)
        designer._phase6_committed_source_result=baseline
        ctl._source_snapshot=deepcopy(committed);ctl._source_epoch=controller.project_load_epoch
        ctl._dirty=False;ctl._preview=None;ctl._corner_preview_active=False
        ctl._head_corner_pending=None;ctl._tail_corner_pending=None
        tcl=tk.Tcl();ctl.status=tk.StringVar(tcl)
        amount=tk.StringVar(tcl)
        setattr(ctl,part+'_corner_amount',amount)
        ctl._check_banner=SimpleNamespace(configure=lambda **kw:None,grid=lambda **kw:None)
        render=[]
        ctl._display=lambda proposal,result,**kw:render.append(result)
        ctl._bind_active_part_profiles=lambda part,result:None
        ctl.restore=lambda snapshot:None
        preview=getattr(ctl,'preview_'+part+'_corner')
        confirm=getattr(ctl,'confirm_'+part+'_corner')
        public=getattr(api,'confirm_wire_pull_'+part+'_rear_corner_check')
        rawcode='WIRE_PULL_'+part.upper()+'_REAR_CORNER_CHECK_ADDS_MATERIAL'
        for value,needle,phrase in (('.25',rawcode,'不能小於目前截角'),
                                   ('100','corner reliefs consume blank height','超出'),
                                   ('nan','WIRE_PULL_'+part.upper()+'_REAR_CORNER_AMOUNT_REQUIRED','有效')):
            with pytest.raises(ValueError,match=needle) as actual:
                public(source,amount_t=float(value))
            amount.set(value);caplog.clear()
            assert not preview()
            observed.append((ctl.status.get(),label,phrase,str(actual.value) in caplog.text))
            assert ctl._preview is None and not render
            assert controller.committed_snapshot()==source
        amount.set('.75')
        assert preview()
        expected,_,result=public(source,amount_t=.75)
        assert ctl._preview[1]==expected
        assert render[-1].geometry==result.geometry
        assert result.geometry.part(part).render_data.material.area < baseline.geometry.part(part).render_data.material.area
        assert _marks(result.geometry.part(part))==_marks(baseline.geometry.part(part))
        for other in ('head','tail','box_body','lid'):
            if other!=part:
                assert result.geometry.part(other).formed_world_triangles==baseline.geometry.part(other).formed_world_triangles
        assert controller.committed_snapshot()==source
        # A real stale controller epoch, even reloading identical saved bytes,
        # may not be used to confirm the preview from the previous session.
        _,same=controller.load(path);controller.load_wire_pull_preview(path,snapshot=same)
        caplog.clear()
        assert not confirm()
        observed.append((ctl.status.get(),label,'重新', 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE' in caplog.text))
        assert controller.committed_snapshot()==source
        assert (path.read_bytes(),path.stat().st_mtime_ns)==original
        assert {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.iterdir()}==old

    for p in folder.glob('*.dxf'):
        doc=ezdxf.readfile(p);assert doc.units==4 and not doc.audit().errors
    assert all(label in msg and phrase in msg and 'WIRE_PULL_' not in msg and logged
               for msg,label,phrase,logged in observed), observed


@pytest.mark.parametrize("part,version", [("head",10), ("tail",36)])
def test_saved_corner_hole_defaults_preserve_validated_check(tmp_path, part, version):
    confirm = getattr(api, f"confirm_wire_pull_{part}_rear_corner_check")
    withdraw = getattr(api, f"withdraw_wire_pull_{part}_rear_corner_check")
    view = getattr(api, f"project_wire_pull_{part}_rear_corner_check_view")
    base = _source()
    saved, _, old_view = confirm(base, amount_t=.75)
    path = write_project(tmp_path / "old.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": saved})
    original = path.read_bytes(), path.stat().st_mtime_ns
    source = read_project(path)["snapshot"]
    defaults = dict(source["wire_pull_standard"]["options"]["defaults"], anchor_near=110.)
    faces = (("lid","outer"),)
    proposal, edited = api.propose_wire_pull_hole_defaults(source, expected_snapshot=source,
        defaults=defaults, anchor_faces=faces)
    independent, new_base = api.propose_wire_pull_hole_defaults(base, expected_snapshot=base,
        defaults=defaults, anchor_faces=faces)
    expected, _, expected_view = confirm(new_base, amount_t=.75)
    assert edited == expected and proposal == independent
    assert edited["wire_pull_standard"]["version"] == version
    assert withdraw(edited) == new_base
    target = write_project(tmp_path / "new.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": edited})
    reopened = read_project(target)["snapshot"]
    replay, new_view, _, amount = view(reopened)
    assert replay == proposal and amount == .75
    assert new_view.diagnostics.warnings == old_view.diagnostics.warnings
    assert new_view.geometry == expected_view.geometry
    assert new_view.geometry.part(part).render_data.material.equals(old_view.geometry.part(part).render_data.material)
    assert _marks(new_view.geometry.part("tail")) == _marks(old_view.geometry.part("tail"))
    assert len([m for m in proposal.members if m.kind=="anchor" and m.part_key=="lid"]) == 4
    blocker = f"WIRE_PULL_{part.upper()}_REAR_CORNER_CHECK_ONLY"
    with pytest.raises(ValueError, match=blocker):
        api.inspect_wire_pull_saved_export(target)
    with pytest.raises(ValueError, match=blocker):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=reopened))
    broken = deepcopy(source)
    broken["wire_pull_standard"][f"{part}_rear_corner_check"]["base_sha256"] = "0"*64
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        api.propose_wire_pull_hole_defaults(broken, expected_snapshot=broken, defaults=defaults)
    bad_amount = deepcopy(source)
    bad_amount["wire_pull_standard"][f"{part}_rear_corner_check"]["amount_t"] = .25
    with pytest.raises(ValueError, match="ADDS_MATERIAL"):
        api.propose_wire_pull_hole_defaults(bad_amount, expected_snapshot=bad_amount, defaults=defaults)
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        api.propose_wire_pull_hole_defaults(source, expected_snapshot=edited, defaults=defaults)
    assert (path.read_bytes(),path.stat().st_mtime_ns) == original
