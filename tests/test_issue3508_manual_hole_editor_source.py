"""Existing standard P1/P2 source and shared editor; no new DXF admission."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from ae_engine.cabinet_types.wire_pull_holes import FIXED_LAYOUT_SPAN_TIERS, HoleDefaults
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _source():
    spec = WirePullBoxSpec(637, 411, 223, 3)
    old = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400, 260))
    mark = replace(old, layer="MARKING", diameter=2., offset=Vec2(460, 280))
    proposal = api.propose_wire_pull_holes_with_rear_opening(
        spec, flat_bounds=(400, 150, 500, 210), manual=(("box_body", (old, mark)),),
    )
    return api.build_wire_pull_project_snapshot(spec, proposal), old, mark


def test_six_hole_defaults_engine_transaction_preserves_all_manual_owners_and_factory_override():
    spec = WirePullBoxSpec(637, 411, 223, 3)
    options = api.wire_pull_new_project_hole_options()
    topology = api.resolve_standard_cabinet_topology(spec)
    manual = []
    for part in topology.parts:
        point = part.render_data.material.representative_point()
        feature = CircleFeature(
            4., FeatureAnchor.ABSOLUTE_FINISHED_FACE,
            Vec2(point.x, point.y), source_type="MANUAL_DEFAULTS_TEST",
        )
        manual.append((part.part_key, (feature,)))
    base = api.propose_wire_pull_holes(spec, options, manual=tuple(manual))
    anchor = next(m for m in base.members if m.kind == "anchor" and m.face_id == "rear")
    override = (anchor.group_id, (anchor.world[0] + 20., anchor.world[1]))
    original = api.propose_wire_pull_holes(
        spec, options, manual=tuple(manual), overrides=(override,),
    )
    assert not original.conflicts
    snapshot = api.build_wire_pull_project_snapshot(spec, original)
    changed = {
        "fixed_pitch": 350., "seal_offset": 120., "anchor_break": 900.,
        "anchor_near": 125., "anchor_far": 175., "anchor_extra": 900.,
    }

    proposal, candidate = api.propose_wire_pull_hole_defaults(
        snapshot, expected_snapshot=snapshot, defaults=changed,
    )

    assert snapshot == api.build_wire_pull_project_snapshot(spec, original)
    assert proposal.options.fixed_layout == FIXED_LAYOUT_SPAN_TIERS
    assert proposal.options.defaults == HoleDefaults(**changed)
    assert proposal.manual == original.manual == tuple(manual)
    assert proposal.overrides == original.overrides == (override,)
    assert proposal.additions == original.additions
    assert proposal.removed == original.removed
    assert proposal.sizes == original.sizes
    assert tuple(m for m in proposal.members if m.kind == "fixed") == tuple(
        m for m in original.members if m.kind == "fixed"
    ), "span-tier mode does not use fixed_pitch for its geometry"
    assert candidate["wire_pull_standard"]["options"]["fixed_layout"] == FIXED_LAYOUT_SPAN_TIERS
    restored, _ = api.restore_wire_pull_project_snapshot(candidate)
    assert restored == proposal

    factory, reset = api.propose_wire_pull_hole_defaults(
        candidate, expected_snapshot=candidate,
        defaults=api.wire_pull_default_hole_options().defaults,
    )
    assert factory.options.defaults == api.wire_pull_default_hole_options().defaults
    assert factory.options.fixed_layout == FIXED_LAYOUT_SPAN_TIERS
    assert factory.manual == proposal.manual and factory.overrides == proposal.overrides
    assert reset["wire_pull_standard"]["options"]["fixed_layout"] == FIXED_LAYOUT_SPAN_TIERS

    stale = deepcopy(snapshot)
    stale["unrelated"] = True
    with pytest.raises(ValueError, match="WIRE_PULL_PROJECT_SOURCE_CHANGED"):
        api.propose_wire_pull_hole_defaults(snapshot, expected_snapshot=stale, defaults=changed)
    bad = dict(changed, anchor_extra=float("nan"))
    with pytest.raises(ValueError):
        api.propose_wire_pull_hole_defaults(snapshot, expected_snapshot=snapshot, defaults=bad)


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


def test_side_wall_anchor_explicit_uv_source_roundtrip(tmp_path):
    """Explicit left/right UV owns typed anchors; old rear and paired XY stay authoritative."""
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    import ezdxf
    from ae_engine.cabinet_types.wire_pull_holes import HoleDefaults, HoleOptions
    def digest(path):return sha256(path.read_bytes()).hexdigest()
    def files(folder):return {p.name:(digest(p),p.stat().st_mtime_ns) for p in folder.glob('*.dxf')}

    spec = WirePullBoxSpec(637.,1200.,223.,3.)
    hole = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400.,600.), source_type='MANUAL_TEST')
    mark = replace(hole, layer='MARKING', diameter=2., offset=Vec2(420.,620.))
    options = HoleOptions(HoleDefaults(480.,110.,1000.,100.,150.,1800.))
    initial_proposal = api.propose_wire_pull_holes(spec,options,manual=(('box_body',(hole,mark)),))
    original = write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':api.build_wire_pull_project_snapshot(spec,initial_proposal)})
    source = read_project(original)['snapshot']
    before, _ = api.restore_wire_pull_project_snapshot(source)
    topology = api.confirm_wire_pull_hole_topology(before.spec,before,manual=before.manual)
    faces = {f.face_id:f for f in topology.part('box_body').mounting_faces}
    points = {key:((faces[key].flat_bounds[0]+faces[key].flat_bounds[2])/2,
                   (faces[key].flat_bounds[1]+faces[key].flat_bounds[3])/2) for key in ('left','right')}
    def add(key, point):
        return api.make_wire_pull_hole_addition('added:side-'+key,'anchor',key,face_uv=point)
    additions = tuple(add(k,v) for k,v in points.items())
    def propose(**kw):
        return api.propose_wire_pull_holes(before.spec,before.options,manual=before.manual,
                                          additions=additions,**kw)
    with pytest.raises(ValueError,match='HOLE_ADDITION_POSITION_INVALID'):
        api.propose_wire_pull_holes(before.spec,before.options,manual=before.manual,
            additions=(api.make_wire_pull_hole_addition('added:old-xy-side','anchor','left',(0.,0.)),))
    after = propose(); assert not after.conflicts
    assert after.manual == before.manual and after.members[:len(before.members)] == before.members
    assert len(after.members) == len(before.members)+2
    for key,point in points.items():
        m = next(m for m in after.members if m.group_id=='added:side-'+key)
        assert (m.part_key,m.face_id,m.kind,m.feature.source_type,m.feature.diameter)==('box_body',key,'anchor','WIRE_PULL_ANCHOR',16.)
        assert api.wire_pull_hole_group_position(after,m.group_id)==('UV',point)
        f=faces[key];u0,v0,_,_=f.flat_bounds
        assert m.world==tuple(o+(point[0]-u0)*u+(point[1]-v0)*v for o,u,v in zip(f.world_origin,f.u_direction,f.v_direction))
    left,right=additions
    moved=propose(overrides=((left.group_id,(points['left'][0],points['left'][1]+20.)),))
    assert not moved.conflicts and api.wire_pull_hole_group_position(moved,left.group_id)==('UV',(points['left'][0],points['left'][1]+20.))
    assert next(m for m in moved.members if m.group_id==right.group_id)==next(m for m in after.members if m.group_id==right.group_id)
    removed=propose(removed=(left.group_id,)); assert not removed.conflicts and removed.members==tuple(m for m in after.members if m.group_id!=left.group_id)
    invalid=propose(overrides=((left.group_id,(faces['left'].flat_bounds[0],points['left'][1])),))
    assert invalid.conflicts and any('FACE_MATERIAL_INSUFFICIENT' in c for c in invalid.conflicts)
    with pytest.raises(ValueError,match='HOLE_CONFLICT'):
        api.confirm_wire_pull_holes(before.spec,invalid,manual=before.manual)
    snapshot=api.build_wire_pull_project_snapshot(before.spec,after)
    with pytest.raises(ValueError,match='PROJECT_SOURCE_CHANGED'):
        api.edit_wire_pull_side_wall_anchor_source(snapshot,expected_snapshot=source,operation='move',
            identity=('box_body','left'),group_id=left.group_id,face_uv=points['left'])
    with pytest.raises(ValueError,match='SIDE_ANCHOR_SOURCE_CHANGED'):
        api.edit_wire_pull_side_wall_anchor_source(snapshot,expected_snapshot=snapshot,operation='move',
            identity=('box_body','right'),group_id=left.group_id,face_uv=points['right'])
    with pytest.raises(ValueError,match='SIDE_ANCHOR_FACE_REQUIRED'):
        api.edit_wire_pull_side_wall_anchor_source(snapshot,expected_snapshot=snapshot,operation='add',
            identity=('box_body','rear'),group_id='added:bad-face',face_uv=points['left'])
    assert [a['face_uv'] for a in snapshot['wire_pull_standard']['additions']]==[list(v) for v in points.values()]
    saved=write_project(tmp_path/'side.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':snapshot})
    restored,_=api.restore_wire_pull_project_snapshot(read_project(saved)['snapshot']);assert restored==after
    initial=tmp_path/'initial'; api.save_wire_pull_saved_project_dxf(original,initial,expected_source_sha256=digest(original));old=files(initial)
    output=tmp_path/'side';api.save_wire_pull_saved_project_dxf(saved,output,expected_source_sha256=digest(saved))
    def read_tags(path):
        doc=ezdxf.readfile(path);assert doc.units==4 and not doc.audit().errors
        return Counter((e.dxftype(),tuple((t.code,t.value) for t in TagCollector.dxftags(e,dxfversion=doc.dxfversion) if t.code not in (5,330))) for e in doc.modelspace())
    for name in ('head.dxf','tail.dxf','lid.dxf'):assert read_tags(initial/name)==read_tags(output/name)
    def circles(path):
        doc=ezdxf.readfile(path);assert not doc.audit().errors and doc.units==4
        return Counter((round(e.dxf.center.x,6),round(e.dxf.center.y,6),round(e.dxf.radius,6)) for e in doc.modelspace().query('CIRCLE') if e.dxf.layer=='CUTTING')
    assert circles(output/'box_body.dxf')-circles(initial/'box_body.dxf')==Counter((*v,8.) for v in points.values())
    assert not circles(initial/'box_body.dxf')-circles(output/'box_body.dxf')
    assert files(initial)==old
    old_source = api.make_wire_pull_hole_addition('added:legacy-rear','anchor','rear',(0.,0.))
    old_proposal=api.propose_wire_pull_holes(before.spec,before.options,manual=before.manual,additions=(old_source,))
    old_snapshot=api.build_wire_pull_project_snapshot(before.spec,old_proposal)
    assert set(old_snapshot['wire_pull_standard']['additions'][0])=={'group_id','kind','face_id','xy'}
    legacy,_=api.restore_wire_pull_project_snapshot(old_snapshot); assert legacy==old_proposal


def test_explicit_outer_anchor_source_three_real_parts(tmp_path):
    from collections import Counter
    import hashlib
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    from ae_engine.cabinet_types.wire_pull_holes import HoleDefaults, HoleOptions
    run=tmp_path
    spec=WirePullBoxSpec(637.,1200.,223.,3.)
    manual_hole=CircleFeature(4.,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(400.,600.),source_type='MANUAL_TEST')
    manual_mark=replace(manual_hole,layer='MARKING',diameter=2.,offset=Vec2(420.,620.))
    options=HoleOptions(HoleDefaults(480.,110.,1000.,100.,150.,1800.))
    initial=api.propose_wire_pull_holes(spec,options,manual=(('box_body',(manual_hole,manual_mark)),))
    source=write_project(run/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':api.build_wire_pull_project_snapshot(spec,initial)})
    original=source.read_bytes()
    sha=lambda data:hashlib.sha256(data).hexdigest()
    s0=read_project(source)['snapshot']
    p0,_=api.restore_wire_pull_project_snapshot(s0)
    physical=api.confirm_wire_pull_hole_topology(p0.spec,p0,manual=p0.manual)
    edit=api.edit_wire_pull_anchor_face_source
    expected={'head':((327.5,130.5),(0.,600.,0.)),
              'tail':((327.5,120.5),(0.,-600.,0.)),
              'lid':((317.5,599.),(0.,0.,111.5))}
    def tx(s,operation,owner,group,point=None,expect=None,face='outer'):
        return edit(s,expected_snapshot=s if expect is None else expect,operation=operation,
                    identity=(owner,face),group_id=group,face_uv=point)
    def refused(name,f):
        try:f()
        except ValueError as e:
            print(name,str(e),flush=True)
            return str(e)
        raise AssertionError('invalid source accepted: '+name)
    def persisted(snapshot,name):
        path=write_project(run/(name+'.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':snapshot})
        assert read_project(path)['snapshot']==snapshot
        return path
    def formal(path,name):
        res=api.inspect_wire_pull_saved_export(path)
        assert res.manufacturing_blocker is None
        folder=run/name
        api.save_wire_pull_saved_project_dxf(path,folder,expected_source_sha256=res.source_sha256)
        assert set(x.name for x in folder.glob('*.dxf'))=={'box_body.dxf','head.dxf','tail.dxf','lid.dxf'}
        return folder
    def read(path):
        d=ezdxf.readfile(path);assert d.units==4 and not d.audit().errors
        tags=Counter((e.dxftype(),tuple((t.code,t.value) for t in TagCollector.dxftags(e,dxfversion=d.dxfversion) if t.code not in(5,330))) for e in d.modelspace())
        circles=Counter((round(e.dxf.center.x,6),round(e.dxf.center.y,6),round(e.dxf.radius,6)) for e in d.modelspace().query('CIRCLE') if e.dxf.layer=='CUTTING')
        return tags,circles
    def witnesses(folder):
        return {f.name:(sha(f.read_bytes()),f.stat().st_mtime_ns) for f in folder.glob('*.dxf')}
    old=formal(source,'before');old_w=witnesses(old)
    s=s0
    for owner,(uv,world) in expected.items():
        s=tx(s,'add',owner,'added:root-'+owner,uv)
        p,_=api.restore_wire_pull_project_snapshot(s)
        m=next(m for m in p.members if m.group_id=='added:root-'+owner)
        assert (m.part_key,m.face_id,m.kind,m.world,m.feature.diameter)==(owner,'outer','anchor',world,16.)
        assert api.wire_pull_hole_group_position(p,m.group_id)==('UV',uv)
    assert p.members[:len(p0.members)]==p0.members
    assert p.manual==p0.manual
    assert len(p.members)==len(p0.members)+3
    refused('same outer wrong owner',lambda:tx(s,'move','tail','added:root-head',expected['tail'][0]))
    refused('same outer wrong owner remove',lambda:tx(s,'remove','lid','added:root-tail'))
    refused('stale source',lambda:tx(s,'move','head','added:root-head',expected['head'][0],expect=s0))
    refused('wrong face of valid owner',lambda:tx(s,'add','head','added:wrong-face',expected['head'][0],face='rear'))
    refused('unknown owner',lambda:tx(s,'add','box_body','added:wrong-owner',expected['head'][0]))
    refused('duplicate group across owners',lambda:tx(s,'add','lid','added:root-head',expected['lid'][0]))
    refused('cut edge',lambda:tx(s,'move','head','added:root-head',(15.,130.5)))
    refused('same owner overlap',lambda:tx(s,'add','head','added:overlap',expected['head'][0]))
    path=persisted(s,'three-owners')
    q,_=api.restore_wire_pull_project_snapshot(read_project(path)['snapshot']);assert q==p
    out=formal(path,'three-owners-formal')
    assert read(old/'box_body.dxf')==read(out/'box_body.dxf')
    for owner,(uv,_) in expected.items():
        old_tags,old_c=read(old/(owner+'.dxf'));new_tags,new_c=read(out/(owner+'.dxf'))
        assert new_c-old_c==Counter({(*uv,8.):1}) and not old_c-new_c
        assert sum(new_tags.values())==sum(old_tags.values())+1
        print('REAL_DXF',owner,sum(old_tags.values()),sum(new_tags.values()),uv,flush=True)
    moved=tx(s,'move','tail','added:root-tail',(347.5,120.5));mp,_=api.restore_wire_pull_project_snapshot(moved)
    assert api.wire_pull_hole_group_position(mp,'added:root-tail')==('UV',(347.5,120.5))
    for owner in ('head','lid'):
        gid='added:root-'+owner
        assert next(m for m in mp.members if m.group_id==gid)==next(m for m in p.members if m.group_id==gid)
    disabled=api.propose_wire_pull_holes(mp.spec,replace(mp.options,anchor=False),
        manual=mp.manual,additions=mp.additions,overrides=mp.overrides,removed=mp.removed,sizes=mp.sizes)
    assert not disabled.conflicts and not any(m.kind=='anchor' for m in disabled.members)
    ds=api.build_wire_pull_project_snapshot(disabled.spec,disabled)
    dp,_=api.restore_wire_pull_project_snapshot(read_project(persisted(ds,'disabled'))['snapshot'])
    assert dp==disabled and dp.additions==mp.additions
    enabled=api.propose_wire_pull_holes(dp.spec,mp.options,manual=dp.manual,additions=dp.additions,overrides=dp.overrides,removed=dp.removed,sizes=dp.sizes)
    assert enabled==mp
    removed=tx(moved,'remove','head','added:root-head')
    rp,_=api.restore_wire_pull_project_snapshot(removed)
    assert rp.members==tuple(m for m in mp.members if m.group_id!='added:root-head')
    p2=persisted(removed,'removed');dx=formal(p2,'removed-formal')
    assert read(dx/'head.dxf')==read(old/'head.dxf')
    assert read(dx/'box_body.dxf')==read(old/'box_body.dxf')
    assert source.read_bytes()==original and witnesses(old)==old_w
    before=witnesses(out)
    refused('wrong SHA leaves old files intact',lambda:api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256='0'*64))
    assert witnesses(out)==before


def test_outer_anchor_typed_owner_dormant_size_and_strict_record():
    spec=WirePullBoxSpec(637.,1200.,223.,3.)
    p=api.propose_wire_pull_holes(spec)
    additions=(
        api.make_wire_pull_hole_addition('added:legacy-rear','anchor','rear',(0.,0.)),
        api.make_wire_pull_hole_addition('added:legacy-side','anchor','left',face_uv=(132.,600.)),
        api.make_wire_pull_hole_addition('added:owner-head','anchor','outer',face_uv=(327.5,130.5),part_key='head'),
    )
    q=api.propose_wire_pull_holes(spec,p.options,additions=additions)
    assert not q.conflicts
    s=api.build_wire_pull_project_snapshot(spec,q)
    rows=s['wire_pull_standard']['additions']
    assert [set(r) for r in rows]==[{'group_id','kind','face_id','xy'},{'group_id','kind','face_id','xy','face_uv'},{'group_id','kind','face_id','xy','face_uv','part_key'}]
    for index,change in [(0,{'part_key':None}),(0,{'part_key':'box_body'}),
                         (1,{'part_key':'head'}),(1,{'part_key':'box_body'}),
                         (2,{'part_key':None}),(2,{'part_key':''}),(2,{'part_key':'box_body'}),
                         (2,{'face_id':'right'}),(2,{'kind':'seal'}),(2,{'xy':[1.,2.]}),
                         (2,{'part_key':[]})]:
        bad=deepcopy(s);bad['wire_pull_standard']['additions'][index].update(change)
        with pytest.raises(ValueError,match='PROJECT_SOURCE_INVALID'):
            api.restore_wire_pull_project_snapshot(bad)
    bad=deepcopy(s);del bad['wire_pull_standard']['additions'][2]['part_key']
    with pytest.raises(ValueError,match='PROJECT_SOURCE_INVALID'):
        api.restore_wire_pull_project_snapshot(bad)
    good=api.make_wire_pull_hole_size_override('added:owner-head','head',diameter=18.)
    wrong=api.make_wire_pull_hole_size_override('added:owner-head','tail',diameter=18.)
    legacywrong=api.make_wire_pull_hole_size_override('anchor:bl','head',diameter=18.)
    for options,removed in [(replace(p.options,anchor=False),()),(p.options,('added:owner-head',))]:
        valid=api.propose_wire_pull_holes(spec,options,additions=additions,removed=removed,sizes=(good,))
        assert not valid.conflicts
        invalid=api.propose_wire_pull_holes(spec,options,additions=additions,removed=removed,sizes=(wrong,))
        assert 'WIRE_PULL_HOLE_SIZE_OVERRIDE_SOURCE_CHANGED' in invalid.conflicts
        with pytest.raises(ValueError,match='HOLE_CONFLICT'):
            api.build_wire_pull_project_snapshot(spec,invalid)
    invalid=api.propose_wire_pull_holes(spec,replace(p.options,anchor=False),additions=additions,sizes=(legacywrong,))
    assert 'WIRE_PULL_HOLE_SIZE_OVERRIDE_SOURCE_CHANGED' in invalid.conflicts
    for bad in [api.make_wire_pull_hole_addition('added:no-owner','anchor','outer',face_uv=(327.5,130.5)),
                api.make_wire_pull_hole_addition('added:bad-owner','anchor','outer',face_uv=(327.5,130.5),part_key=[]),
                api.make_wire_pull_hole_addition('added:typed-side','anchor','left',face_uv=(132.,600.),part_key='box_body')]:
        with pytest.raises(ValueError,match='HOLE_ADDITION_OWNER_UNSUPPORTED'):
            api.propose_wire_pull_holes(spec,p.options,additions=(bad,))
    assert api.wire_pull_hole_addition_position_space('anchor','outer','head')=='UV'
    assert api.wire_pull_hole_addition_position_space('anchor','outer')=='XY'
    assert api.wire_pull_hole_addition_position_space('anchor','left')=='UV'
    with pytest.raises(ValueError,match='SIDE_ANCHOR_FACE_REQUIRED'):
        api.edit_wire_pull_side_wall_anchor_source(s,expected_snapshot=s,operation='add',identity=('head','outer'),group_id='added:legacy-wrapper',face_uv=(327.5,130.5))


def _rear_anchor_legacy_snapshot():
    from ae_engine.cabinet_types.wire_pull_holes import HoleDefaults,HoleOptions
    spec=WirePullBoxSpec(637.,1200.,223.,3.)
    hole=CircleFeature(4.,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(400.,600.),source_type='MANUAL_TEST')
    mark=replace(hole,layer='MARKING',diameter=2.,offset=Vec2(420.,620.))
    options=HoleOptions(HoleDefaults(480.,110.,1000.,100.,150.,1800.))
    additions=(
        api.make_wire_pull_hole_addition('added:mixed-rear','anchor','rear',(0.,0.)),
        api.make_wire_pull_hole_addition('added:mixed-seal','seal','front_left_return',(-303.,450.)),
        api.make_wire_pull_hole_addition('added:mixed-left','anchor','left',face_uv=(132.,600.)),
        api.make_wire_pull_hole_addition('added:mixed-right','anchor','right',face_uv=(977.,600.)),
    )
    plan=api.propose_wire_pull_holes(spec,options,manual=(('box_body',(hole,mark)),),additions=additions)
    assert not plan.conflicts
    return api.build_wire_pull_project_snapshot(spec,plan)


def test_rear_world_xy_source_transaction(tmp_path):
    from collections import Counter
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    src=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':_rear_anchor_legacy_snapshot()})
    raw=src.read_bytes();s0=read_project(src)['snapshot']
    old,_=api.restore_wire_pull_project_snapshot(s0)
    edit=api.edit_wire_pull_rear_wall_anchor_source
    def tx(s,op,gid,xy=None,identity=('box_body','rear'),expected=None):
        return edit(s,expected_snapshot=s if expected is None else expected,operation=op,identity=identity,group_id=gid,world_xy=xy)
    s=tx(s0,'move','anchor:bl',(-198.5,-430.))
    s=tx(s,'move','added:mixed-rear',(20.,30.))
    s=tx(s,'add','added:root-rear-new',(100.,0.))
    s=tx(s,'remove','anchor:tr')
    restored,_=api.restore_wire_pull_project_snapshot(s)
    direct=api.propose_wire_pull_holes(old.spec,old.options,manual=old.manual,additions=(*old.additions,
        api.make_wire_pull_hole_addition('added:root-rear-new','anchor','rear',(100.,0.))),
        overrides=(*old.overrides,('anchor:bl',(-198.5,-430.)),('added:mixed-rear',(20.,30.))),
        removed=(*old.removed,'anchor:tr'),sizes=old.sizes)
    assert restored==direct and not direct.conflicts
    assert s['wire_pull_standard']['additions'][:len(old.additions)]==s0['wire_pull_standard']['additions']
    assert set(s['wire_pull_standard']['additions'][-1])=={'group_id','kind','face_id','xy'}
    negatives=[
        lambda:tx(s,'move','added:mixed-left',(0.,0.)),
        lambda:tx(s,'move','fixed:front_left_return:bottom',(0.,0.)),
        lambda:tx(s,'move','added:mixed-seal',(0.,0.)),
        lambda:tx(s,'move','anchor:tr',(0.,0.)),
        lambda:tx(s,'move','anchor:bl',(0.,0.),identity=('head','outer')),
        lambda:tx(s,'move','anchor:bl',(0.,0.),expected=s0),
        lambda:tx(s,'add','added:root-rear-new',(150.,0.)),
        lambda:tx(s,'add','anchor:unknown',(150.,0.)),
        lambda:tx(s,'move','anchor:bl',(100.,0.)),
        lambda:tx(s,'move','anchor:bl',(1000.,0.)),
        lambda:tx(s,'move','anchor:bl',(True,0.)),
        lambda:tx(s,'remove','anchor:bl',(0.,0.)),
    ]
    for bad in negatives:
        with pytest.raises(ValueError):bad()
    disabled=api.propose_wire_pull_holes(direct.spec,replace(direct.options,anchor=False),manual=direct.manual,
        additions=direct.additions,overrides=direct.overrides,removed=direct.removed,sizes=direct.sizes)
    assert not disabled.conflicts and not any(m.kind=='anchor' for m in disabled.members)
    ds=api.build_wire_pull_project_snapshot(direct.spec,disabled)
    with pytest.raises(ValueError):tx(ds,'add','added:disabled',(120.,0.))
    dp,_=api.restore_wire_pull_project_snapshot(ds)
    enabled=api.propose_wire_pull_holes(dp.spec,direct.options,manual=dp.manual,additions=dp.additions,
        overrides=dp.overrides,removed=dp.removed,sizes=dp.sizes)
    assert enabled==direct
    path=write_project(tmp_path/'rear.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':s})
    assert read_project(path)['snapshot']==s
    p,_=api.restore_wire_pull_project_snapshot(read_project(path)['snapshot']);assert p==direct
    def formal(path,folder):
        rec=api.inspect_wire_pull_saved_export(path);assert rec.manufacturing_blocker is None
        api.save_wire_pull_saved_project_dxf(path,folder,expected_source_sha256=rec.source_sha256)
    b=tmp_path/'original';a=tmp_path/'new';formal(src,b);formal(path,a)
    def tags(f):
        d=ezdxf.readfile(f);assert d.units==4 and not d.audit().errors
        return Counter((e.dxftype(),tuple((v.code,v.value) for v in TagCollector.dxftags(e,dxfversion=d.dxfversion) if v.code not in (5,330))) for e in d.modelspace())
    assert all(tags(b/f)==tags(a/f) for f in ('head.dxf','tail.dxf','lid.dxf'))
    assert tags(b/'box_body.dxf')!=tags(a/'box_body.dxf')
    witness={f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in a.glob('*.dxf')}
    with pytest.raises(ValueError):
        api.save_wire_pull_saved_project_dxf(path,a,expected_source_sha256='0'*64)
    assert {f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in a.glob('*.dxf')}==witness and src.read_bytes()==raw
