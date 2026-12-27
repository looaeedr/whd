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