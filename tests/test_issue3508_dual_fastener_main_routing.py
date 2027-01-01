"""Source-only save/reopen on the same v20 assembly; formal output stays closed."""
from copy import deepcopy
from pathlib import Path

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


@pytest.fixture
def saved_dual_check(tmp_path):
    spec=WirePullBoxSpec(637,411,223,3)
    p=api.propose_wire_pull_holes(spec)
    p=api.set_wire_pull_head_opening(p, flat_bounds=(90,70,150,110))
    p=api.set_wire_pull_tail_opening(p, flat_bounds=(95,65,150,105))
    base=api.build_wire_pull_project_snapshot(spec,p)
    for side in ('head','tail'):
        base=api.edit_wire_pull_head_tail_flat_cover_source(
            base,expected_snapshot=base,identity=(side,'outer'),enabled=True)

    def save(name, snapshot):
        return Path(write_project(tmp_path/name,{'schema':PROJECT_SCHEMA,'snapshot':snapshot}))

    old_path=save('dual.p6fold',base)
    old=old_path.read_bytes()
    source=read_project(old_path)['snapshot']
    _, view=api.project_wire_pull_head_tail_flat_cover_source(source)
    bands={c.identity:dict(band_id=c.identity[0],overlay_joint=c.geometry.joints[-1].to_dict(),
           band_polygon_uv=((90,115),(365,115),(365,145),(90,145)),centerline_uv=((100,130),(355,130)))
           for c in view.cover_checks}
    confirm=api.confirm_wire_pull_dual_endcap_fastener_check_source
    saved_path = save('paired.p6fold',confirm(source,expected_snapshot=source,bands=bands))
    opened = read_project(saved_path)['snapshot']
    return old_path, old, saved_path, opened


def test_dual_fastener_check_main_controller_reopen_and_writer_block(tmp_path, monkeypatch, saved_dual_check):
    old_path, old, saved_path, opened = saved_dual_check
    from gui_modules.project_actions import _source_view_result
    from gui_modules.project.export_actions import _export_primary_wire_pull_saved_dxf
    from gui_modules.project import export_actions
    from phase6_project_controller import Phase6ProjectController
    from types import SimpleNamespace

    result, dimensions = _source_view_result(None, opened)
    assert dimensions == (637,417,223,3)
    assert result.diagnostics.warnings == ('WIRE_PULL_DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY',)
    assert len(result.geometry.parts)==6
    ctl=Phase6ProjectController(read_project=read_project,write_project=write_project,schema=PROJECT_SCHEMA,route_wire_pull=True)
    _, routed=ctl.load(saved_path)
    opened_again, _, renders=ctl.load_wire_pull_preview(saved_path,snapshot=routed)
    assert opened_again==opened and len(renders)==6
    assert all(a==(b.part_key,b.render_data) for a,b in zip(renders,result.geometry.parts))
    controls=SimpleNamespace(_require_current_source=lambda:None)
    designer=SimpleNamespace(_wire_pull_source_controls=controls,_phase6_input_snapshot=opened,
                              _phase6_committed_source_result=result)
    host=SimpleNamespace(project_controller=ctl,root=None,fold_designer_app=designer)
    messages=[]
    monkeypatch.setattr(export_actions.messagebox,'showerror',lambda _title, msg, **_: messages.append(msg))
    monkeypatch.setattr(export_actions.filedialog,'askdirectory',lambda **_: pytest.fail('CHECK opened directory chooser'))
    monkeypatch.setattr(export_actions.filedialog,'asksaveasfilename',lambda **_: pytest.fail('CHECK opened save chooser'))
    _export_primary_wire_pull_saved_dxf(host,designer,result)
    assert len(messages) == 1
    assert '確認雙蓋正式配對孔' in messages[0]
    assert '另存' in messages[0]
    assert 'WIRE_PULL_' not in messages[0]
    assert old_path.read_bytes()==old
    assert not list(tmp_path.glob('*.dxf'))


def test_saved_check_export_rejection_reasons_are_operator_chinese(tmp_path, monkeypatch, caplog):
    """Saved qualification classes use the real project/controller and Engine export guard."""
    from types import SimpleNamespace
    from hashlib import sha256
    import ezdxf
    from ae_engine.contracts import FoldProfileSegment as Segment
    from ae_engine.assembly_joint import AssemblyJoint, AssemblyJointRelation, AssemblyJointSource
    from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project_actions import _source_view_result
    from gui_modules.project import export_actions
    from phase6_project_controller import Phase6ProjectController
    from tests._issue3508_head_tail_fastener_test_support import _saved_v17_band
    from tests.test_issue3509_left_shared_opening_folded_strip_check import make

    def save(name, snapshot):
        return Path(write_project(tmp_path / name, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot}))

    spec = WirePullBoxSpec(637, 411, 223, 3)
    base = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
    original = save('base.p6fold', base)
    folder = tmp_path / 'existing'; folder.mkdir()
    api.save_wire_pull_saved_project_dxf(original, folder,
        expected_source_sha256=api.inspect_wire_pull_saved_export(original).source_sha256)
    fingerprint = lambda: {p.name:(sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                           for p in folder.iterdir()}
    prior = fingerprint()
    joint = AssemblyJoint('check-cover-left','check-cover','box_body','inner','left',
        AssemblyJointRelation.OVERLAY,source=AssemblyJointSource.USER_ADDED,direction='-X')
    folded = api.confirm_wire_pull_folded_cover_check_source(base,host_identity=('box_body','left'),
        host_edge='u_min',fold_axis='X',profile=(Segment(20,-90,phase6_key='fold'),
        Segment(180,None,core='core',phase6_key='core')),span=100,thickness=4,joint=joint)
    corner, _, _ = api.confirm_wire_pull_head_rear_corner_check(base, amount_t=.75)
    band, band_path = _saved_v17_band(tmp_path, 'head')
    strip_base = make(25.,3.)
    strip_args = dict(identity=('box_body','left'),seam_u=130.,strip_thickness_mm=3.,cover_thickness_mm=3.,
        screws=(StripScrewPlacement('a',0,117.,180.,9.,13.,0,5.1),
                StripScrewPlacement('b',1,143.,180.,9.,13.,90,5.1)))
    strip, _ = api.confirm_wire_pull_left_shared_opening_strip_check(strip_base,
        expected_snapshot=strip_base,**strip_args)
    profile_args = {**strip_args,'strip_thickness_mm':2.,'cover_thickness_mm':2.,
        'profile':(Segment(12.,-90.,phase6_key='left_leg'), Segment(48.,core='W',phase6_key='seat'))}
    profile, _ = api.confirm_wire_pull_left_shared_opening_strip_check(strip_base,
        expected_snapshot=strip_base,**profile_args)
    cases = (
        (save('folded.p6fold',folded), folded, 'WIRE_PULL_FOLDED_COVER_CHECK_ONLY','折邊蓋'),
        (save('corner.p6fold',corner), corner, 'WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY','封頭截角'),
        (Path(band_path), band, 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY','固定帶'),
        (save('strip.p6fold',strip), strip, 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY','固定條'),
        (save('profile.p6fold',profile), profile, 'WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY','固定條'),
    )
    controller = Phase6ProjectController(read_project=read_project,write_project=write_project,
                                         schema=PROJECT_SCHEMA,route_wire_pull=True)
    designer = SimpleNamespace()
    host = SimpleNamespace(project_controller=controller,fold_designer_app=designer,root=None)
    controls = WirePullSourceControls.__new__(WirePullSourceControls)
    controls.controller=controller; controls.designer=designer; controls.host=host
    designer._wire_pull_source_controls=controls
    messages=[]
    monkeypatch.setattr(export_actions.messagebox,'showerror',lambda _title,msg,**_: messages.append(msg))
    monkeypatch.setattr(export_actions.filedialog,'askdirectory',lambda **_: pytest.fail('CHECK opened chooser'))
    monkeypatch.setattr(export_actions.filedialog,'asksaveasfilename',lambda **_: pytest.fail('CHECK opened chooser'))
    observed=[]
    for path, snapshot, raw, guidance in cases:
        original_bytes=path.read_bytes(),path.stat().st_mtime_ns
        _, routed=controller.load(path)
        view, _ = _source_view_result(host,routed)
        committed, _, rows=controller.load_wire_pull_preview(path,snapshot=routed)
        assert committed==snapshot and len(rows)==len(view.geometry.parts)
        designer._phase6_input_snapshot=committed; designer._phase6_committed_source_result=view
        controls._source_snapshot=committed;controls._source_epoch=controller.project_load_epoch
        controls._require_current_source()
        caplog.clear(); messages.clear()
        assert export_actions._export_primary_wire_pull_saved_dxf(host,designer,view) is None
        assert len(messages)==1
        assert controller.committed_snapshot()==snapshot
        assert (path.read_bytes(),path.stat().st_mtime_ns)==original_bytes
        assert fingerprint()==prior
        observed.append((raw,guidance,messages[0],raw in caplog.text))
    for p in folder.glob('*.dxf'):
        doc=ezdxf.readfile(p); assert doc.units==4 and not doc.audit().errors
    assert all(guidance in message and '不可正式出圖' in message and 'WIRE_PULL_' not in message and logged
               for raw,guidance,message,logged in observed), observed


def test_saved_independent_and_endcap_check_export_uses_operator_chinese(tmp_path, monkeypatch, caplog):
    """Real saved independent-cover and dual endcap refusals at the same Main boundary."""
    from types import SimpleNamespace
    from hashlib import sha256
    import ezdxf
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project_actions import _source_view_result
    from gui_modules.project import export_actions
    from phase6_project_controller import Phase6ProjectController
    from tests.test_issue3509_wire_pull_split_openings import _source, OPENINGS
    from tests.test_issue3509_three_cover_fixed_pair_project import (
        OPENINGS as THREE_OPENINGS, PLACEMENTS, PAIRS, HOST,
    )

    def save(name, snapshot):
        return Path(write_project(tmp_path / name, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot}))

    spec, proposal, _, _ = _source()
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    original = save('base.p6fold', base)
    folder = tmp_path / 'existing'; folder.mkdir()
    api.save_wire_pull_saved_project_dxf(original, folder,
        expected_source_sha256=api.inspect_wire_pull_saved_export(original).source_sha256)
    fingerprint = lambda: {p.name:(sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                           for p in folder.iterdir()}
    prior = fingerprint()
    split = api.edit_wire_pull_left_split_openings_source(base, identity=HOST,
                                                         openings=OPENINGS, expected_snapshot=base)
    two = api.confirm_wire_pull_left_independent_covers_check_source(split,
        expected_snapshot=split, identity=HOST,
        placements=(('slice-a',(37,258,79.5,332),1), ('slice-b',(80.5,258,114,332),4)))
    split_three = api.edit_wire_pull_left_split_openings_source(base, identity=HOST,
        openings=THREE_OPENINGS, expected_snapshot=base)
    three = api.confirm_wire_pull_three_independent_covers_check_source(split_three,
        expected_snapshot=split_three, identity=HOST, placements=PLACEMENTS)
    pairs = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(three,
        expected_snapshot=three, identity=HOST, pair_rows=PAIRS)
    prop=api.set_wire_pull_head_opening(proposal, flat_bounds=(90,70,150,110))
    prop=api.set_wire_pull_tail_opening(prop, flat_bounds=(95,65,150,105))
    endcaps=api.build_wire_pull_project_snapshot(spec,prop)
    for side in ('head','tail'):
        endcaps=api.edit_wire_pull_head_tail_flat_cover_source(
            endcaps,expected_snapshot=endcaps,identity=(side,'outer'),enabled=True)
    cases = (
        (save('split.p6fold',split),split,'WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY','獨立開口'),
        (save('two.p6fold',two),two,'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY','獨立蓋板'),
        (save('three.p6fold',three),three,'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVERS_CHECK_ONLY','獨立蓋板'),
        (save('pairs.p6fold',pairs),pairs,'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVER_FIXED_PAIRS_CHECK_ONLY','配對孔'),
        (save('endcaps.p6fold',endcaps),endcaps,'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY','封頭／封尾'),
    )
    controller = Phase6ProjectController(read_project=read_project,write_project=write_project,
                                         schema=PROJECT_SCHEMA,route_wire_pull=True)
    designer = SimpleNamespace()
    host = SimpleNamespace(project_controller=controller,fold_designer_app=designer,root=None)
    controls = WirePullSourceControls.__new__(WirePullSourceControls)
    controls.controller=controller; controls.designer=designer; controls.host=host
    designer._wire_pull_source_controls=controls
    messages=[]
    monkeypatch.setattr(export_actions.messagebox,'showerror',lambda _title,msg,**_: messages.append(msg))
    monkeypatch.setattr(export_actions.filedialog,'askdirectory',lambda **_: pytest.fail('CHECK opened chooser'))
    monkeypatch.setattr(export_actions.filedialog,'asksaveasfilename',lambda **_: pytest.fail('CHECK opened chooser'))
    observed=[]
    for path,snapshot,raw,guide in cases:
        original_bytes=path.read_bytes(),path.stat().st_mtime_ns
        _,routed=controller.load(path)
        view,_=_source_view_result(host,routed)
        committed,_,rows=controller.load_wire_pull_preview(path,snapshot=routed)
        assert committed==snapshot and len(rows)==len(view.geometry.parts)
        designer._phase6_input_snapshot=committed;designer._phase6_committed_source_result=view
        controls._source_snapshot=committed;controls._source_epoch=controller.project_load_epoch
        controls._require_current_source()
        caplog.clear();messages.clear()
        assert export_actions._export_primary_wire_pull_saved_dxf(host,designer,view) is None
        assert len(messages)==1
        assert controller.committed_snapshot()==snapshot
        assert (path.read_bytes(),path.stat().st_mtime_ns)==original_bytes
        assert fingerprint()==prior
        observed.append((raw,guide,messages[0],raw in caplog.text))
    for p in folder.glob('*.dxf'):
        doc=ezdxf.readfile(p);assert doc.units==4 and not doc.audit().errors
    assert all(guide in message and '不可正式出圖' in message and 'WIRE_PULL_' not in message and logged
               for raw,guide,message,logged in observed),observed
    # Actual disk source drift, not a mocked error. The original v14 owner refuses
    # a damaged persisted receipt before any chooser or replacement DXF.
    import json
    from ae_engine.project_feature_codec import _encode
    from ae_engine.cabinet_types import wire_pull_independent_cover_project as owner
    path=cases[1][0]
    _,routed=controller.load(path)
    view,_=_source_view_result(host,routed)
    committed,_,_=controller.load_wire_pull_preview(path,snapshot=routed)
    designer._phase6_input_snapshot=committed;designer._phase6_committed_source_result=view
    controls._source_snapshot=committed;controls._source_epoch=controller.project_load_epoch
    tampered=deepcopy(committed)
    tampered['wire_pull_standard'][owner.RECORD]['base_sha256']='0'*64
    path.write_text(json.dumps(_encode({'schema':PROJECT_SCHEMA,'snapshot':tampered})),encoding='utf-8')
    changed=path.read_bytes(),path.stat().st_mtime_ns
    with pytest.raises(ValueError,match='SOURCE_CHANGED') as rejected:
        api.inspect_wire_pull_saved_export(path,expected_snapshot=committed)
    caplog.clear();messages.clear()
    assert export_actions._export_primary_wire_pull_saved_dxf(host,designer,view) is None
    assert controller.committed_snapshot()==committed and fingerprint()==prior
    assert (path.read_bytes(),path.stat().st_mtime_ns)==changed
    assert len(messages)==1 and '來源已變更' in messages[0] and '重新開啟' in messages[0]
    assert 'SOURCE_CHANGED' not in messages[0] and str(rejected.value) in caplog.text



def test_endcap_cover_preview_status_and_stale_confirmation_are_chinese(tmp_path, monkeypatch, caplog):
    """Real selected-cover callback, Tcl status and saved receipt; render capture only."""
    from types import SimpleNamespace
    import tkinter as tk
    import ezdxf
    import fold_designer_bridge as bridge
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project_actions import _source_view_result
    from phase6_project_controller import Phase6ProjectController

    spec=WirePullBoxSpec(637,411,223,3)
    proposal=api.propose_wire_pull_holes(spec)
    source=api.build_wire_pull_project_snapshot(spec,proposal)
    path=Path(write_project(tmp_path/'plain.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source}))
    receipt=api.inspect_wire_pull_saved_export(path)
    folder=tmp_path/'formal';folder.mkdir()
    api.save_wire_pull_saved_project_dxf(path,folder,expected_source_sha256=receipt.source_sha256)
    prior={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.iterdir()}
    raw=path.read_bytes()
    controller=Phase6ProjectController(read_project=read_project,write_project=write_project,
                                      schema=PROJECT_SCHEMA,route_wire_pull=True)
    designer=SimpleNamespace(_phase6_3d_display_mode='assembly')
    host=SimpleNamespace(project_controller=controller,fold_designer_app=designer,root=None)
    ctl=WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller=controller;ctl.designer=designer;ctl.host=host
    designer._wire_pull_source_controls=ctl
    _,routed=controller.load(path)
    view,_=_source_view_result(host,routed)
    committed,_,_=controller.load_wire_pull_preview(path,snapshot=routed)
    designer._phase6_input_snapshot=committed;designer._phase6_committed_source_result=view
    ctl._source_snapshot=committed;ctl._source_epoch=controller.project_load_epoch
    ctl._dirty=False;ctl._dirty_fields=set();ctl._preview=None
    ctl._pending_part_fold_edit=None;ctl._head_tail_check_pending=None
    tcl=tk.Tcl();ctl.status=tk.StringVar(tcl);ctl._assembly_face_mode=tk.StringVar(tcl,value='cover')
    ctl._mesh_selected_face=('head','outer')
    rendered=[];restored=[]
    ctl._sync_assembly_cover_actions=lambda:None
    ctl._render_head_tail_flat_cover_candidate=lambda result,dimensions,**kw:rendered.append((result,dimensions,kw))
    ctl._select=lambda selected:setattr(ctl,'_mesh_selected_face',selected)
    monkeypatch.setattr(bridge,'_phase6_render_committed_view',lambda obj: restored.append(obj))
    caplog.clear()
    assert ctl._preview_assembly_cover()
    pending=ctl._head_tail_check_pending
    assert pending['check'].warning_code=='WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY'
    assert pending['candidate']==api.edit_wire_pull_head_tail_flat_cover_source(
        source,expected_snapshot=source,identity=('head','outer'),enabled=True)
    assert rendered[0][0]==pending['result']
    assert rendered[0][1]==(637,414,223,3)
    assert pending['result'].geometry.part('head_flat_cover') is not None
    assert controller.committed_snapshot()==source and path.read_bytes()==raw
    first=ctl.status.get(), 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY' in caplog.text
    caplog.clear()
    path.write_bytes(raw+b' ')
    changed=path.read_bytes(),path.stat().st_mtime_ns
    assert not ctl._confirm_head_tail_flat_cover_project()
    assert ctl._head_tail_check_pending is None and restored==[designer]
    assert controller.committed_snapshot()==source
    assert (path.read_bytes(),path.stat().st_mtime_ns)==changed
    second=ctl.status.get(), 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED' in caplog.text
    assert {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.iterdir()}==prior
    for p in folder.glob('*.dxf'):
        doc=ezdxf.readfile(p);assert doc.units==4 and not doc.audit().errors
    assert '封頭／封尾' in first[0] and '未確認' in first[0] and '未授權正式出圖' in first[0]
    assert 'WIRE_PULL_' not in first[0] and first[1]
    assert '來源已變更' in second[0] and '重新' in second[0]
    assert 'WIRE_PULL_' not in second[0] and second[1]


def test_detached_three_cover_preview_status_and_real_collision_are_chinese(tmp_path, monkeypatch, caplog):
    """Three real independent cover meshes, actual Tcl entry and preview callback."""
    from types import SimpleNamespace
    from hashlib import sha256
    import tkinter as tk
    import ezdxf
    import fold_designer_bridge as bridge
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project_actions import _source_view_result
    from phase6_project_controller import Phase6ProjectController
    from tests.test_issue3509_three_cover_check_main import ROWS, OPENINGS, FACE, _text
    from tests.test_issue3509_wire_pull_split_main import _source

    base,_=_source()
    plain=Path(write_project(tmp_path/'plain.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base}))
    folder=tmp_path/'formal';folder.mkdir()
    api.save_wire_pull_saved_project_dxf(plain,folder,
        expected_source_sha256=api.inspect_wire_pull_saved_export(plain).source_sha256)
    prior={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.iterdir()}
    source=api.edit_wire_pull_left_split_openings_source(base,identity=FACE,openings=OPENINGS,expected_snapshot=base)
    path=Path(write_project(tmp_path/'three.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source}))
    raw=path.read_bytes(),path.stat().st_mtime_ns
    expected=api.resolve_wire_pull_left_independent_flat_covers_check(path,
        expected_source_sha256=sha256(raw[0]).hexdigest(),identity=FACE,placements=ROWS)
    controller=Phase6ProjectController(read_project=read_project,write_project=write_project,
        schema=PROJECT_SCHEMA,route_wire_pull=True)
    designer=SimpleNamespace(_phase6_3d_display_mode='assembly',
        final_scene_view=SimpleNamespace(cutting_mesh_error=None))
    host=SimpleNamespace(project_controller=controller,fold_designer_app=designer,root=None)
    ctl=WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller=controller;ctl.designer=designer;ctl.host=host
    designer._wire_pull_source_controls=ctl
    _,routed=controller.load(path)
    view,dimensions=_source_view_result(host,routed)
    committed,_,_=controller.load_wire_pull_preview(path,snapshot=routed)
    designer._phase6_input_snapshot=committed;designer._phase6_committed_source_result=view
    designer._phase6_committed_source_dimensions=dimensions
    ctl.proposal,_=api.restore_wire_pull_project_snapshot(source)
    ctl._source_snapshot=committed;ctl._source_epoch=controller.project_load_epoch
    ctl._dirty=False;ctl._dirty_fields=set();ctl._preview=None
    ctl._pending_part_fold_edit=None;ctl._independent_detached_pending=None
    ctl._independent_detached_timer=None
    tcl=tk.Tcl();ctl.status=tk.StringVar(tcl);ctl._assembly_face_mode=tk.StringVar(tcl,value='cover')
    ctl.independent_cover_placements=tk.StringVar(tcl,value=_text(ROWS))
    ctl._mesh_selected_face=FACE
    # Display adapters only: genuine Engine shapes and Tcl source inputs are not substituted.
    ctl.confirm_button=SimpleNamespace(instate=lambda states:False,state=lambda states:None)
    ctl.independent_cover_confirm_button=SimpleNamespace(state=lambda states:None)
    ctl.independent_cover_cancel_button=SimpleNamespace(state=lambda states:None)
    ctl._independent_detached_picker=SimpleNamespace(configure=lambda **kw:None)
    ctl._independent_detached_part=tk.StringVar(tcl)
    ctl._independent_detached_view=SimpleNamespace(pack=lambda **kw:None,pack_forget=lambda:None)
    ctl._independent_detached_canvas=SimpleNamespace(delete=lambda *a:None)
    ctl._independent_frame=SimpleNamespace(after=tcl.after,after_cancel=tcl.after_cancel)
    ctl._sync_assembly_cover_actions=lambda:None
    ctl._draw_independent_detached_part=lambda:None
    rendered=[];restored=[]
    ctl._render_head_tail_flat_cover_candidate=lambda result,dimensions,**kw:rendered.append((result,dimensions,kw))
    monkeypatch.setattr(bridge,'_phase6_render_committed_view',lambda obj:restored.append(obj))
    caplog.clear()
    assert ctl.preview_independent_covers()
    assert ctl._independent_detached_pending['check']==expected
    assert rendered[0][0].geometry==expected.geometry and len(expected.geometry.parts)==7
    assert controller.committed_snapshot()==source
    first=ctl.status.get(), 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY' in caplog.text
    assert ctl.cancel_independent_covers() and ctl._preview is None
    bad=(ROWS[0],('slice-b',(78,258,114,332),4),ROWS[2])
    ctl.independent_cover_placements.set(_text(bad))
    with pytest.raises(ValueError,match='PAIR_PENETRATION') as actual:
        api.resolve_wire_pull_left_independent_flat_covers_check(path,
            expected_source_sha256=sha256(raw[0]).hexdigest(),identity=FACE,placements=bad)
    caplog.clear()
    assert not ctl.preview_independent_covers()
    second=ctl.status.get(),str(actual.value) in caplog.text
    assert ctl._independent_detached_pending is None and ctl._preview is None
    assert controller.committed_snapshot()==source and restored==[designer]
    assert (path.read_bytes(),path.stat().st_mtime_ns)==raw
    assert {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.iterdir()}==prior
    for p in folder.glob('*.dxf'):
        doc=ezdxf.readfile(p);assert doc.units==4 and not doc.audit().errors
    assert '三片' in first[0] and '確認' in first[0] and '不可正式出圖' in first[0]
    assert 'WIRE_PULL_' not in first[0] and first[1]
    assert '重疊' in second[0] and '調整' in second[0] and 'mm³' in second[0]
    assert 'WIRE_PULL_' not in second[0] and second[1]


def test_two_independent_cover_preview_and_stale_cancel_are_chinese(tmp_path, monkeypatch, caplog):
    """Actual two-cover Engine refusals, Tcl controls, and persisted controller."""
    from types import SimpleNamespace
    import tkinter as tk
    import ezdxf
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project_actions import _source_view_result
    from phase6_project_controller import Phase6ProjectController
    from tests.test_issue3509_three_cover_check_main import ROWS, OPENINGS, FACE, _text
    from tests.test_issue3509_wire_pull_split_main import _source

    base, _ = _source()
    plain = Path(write_project(tmp_path/'plain.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':base}))
    folder = tmp_path/'formal'; folder.mkdir()
    api.save_wire_pull_saved_project_dxf(plain, folder,
        expected_source_sha256=api.inspect_wire_pull_saved_export(plain).source_sha256)
    prior = {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.iterdir()}
    source = api.edit_wire_pull_left_split_openings_source(
        base, identity=FACE, openings=OPENINGS[:2], expected_snapshot=base)
    path = Path(write_project(tmp_path/'two.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':source}))
    raw = path.read_bytes(),path.stat().st_mtime_ns
    controller = Phase6ProjectController(read_project=read_project,write_project=write_project,
        schema=PROJECT_SCHEMA,route_wire_pull=True)
    designer = SimpleNamespace(_phase6_3d_display_mode='assembly')
    host = SimpleNamespace(project_controller=controller,fold_designer_app=designer,root=None)
    ctl = WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller=controller; ctl.designer=designer; ctl.host=host
    designer._wire_pull_source_controls=ctl
    _,routed=controller.load(path)
    view,_=_source_view_result(host,routed)
    committed,_,_=controller.load_wire_pull_preview(path,snapshot=routed)
    designer._phase6_input_snapshot=committed; designer._phase6_committed_source_result=view
    ctl._source_snapshot=committed; ctl._source_epoch=controller.project_load_epoch
    ctl._dirty=False; ctl._preview=None; ctl._independent_detached_pending=None
    ctl._independent_pending=None
    tcl=tk.Tcl(); ctl.status=tk.StringVar(tcl); ctl._assembly_face_mode=tk.StringVar(tcl,value='cover')
    ctl.independent_cover_placements=tk.StringVar(tcl,value=_text(ROWS[:2]))
    ctl._mesh_selected_face=FACE
    rendered=[]
    ctl._display=lambda proposal,result,**kw:rendered.append(result)
    ctl.independent_cover_confirm_button=SimpleNamespace(state=lambda states:None)
    ctl.independent_cover_cancel_button=SimpleNamespace(state=lambda states:None)
    ctl._check_banner=SimpleNamespace(configure=lambda **kw:None,grid=lambda **kw:None)

    observed=[]
    for left,right,token,phrase in ((81,79,'PAIR_PENETRATION','重疊'),(80,80,'PAIR_CLEARANCE_UNVERIFIED','間隙')):
        bad=(('slice-a',(37,258,left,332),3),('slice-b',(right,258,114,332),3))
        with pytest.raises(ValueError,match=token) as actual:
            api.confirm_wire_pull_left_independent_covers_check_source(
                source,expected_snapshot=source,identity=FACE,placements=bad)
        ctl.independent_cover_placements.set(_text(bad))
        caplog.clear()
        assert not ctl.preview_independent_covers()
        observed.append((ctl.status.get(),phrase,str(actual.value) in caplog.text))
        assert ctl._preview is None and ctl._independent_pending is None and not rendered
        assert controller.committed_snapshot()==source
    caplog.clear()
    ctl.independent_cover_placements.set(_text(ROWS[:2]))
    assert ctl.preview_independent_covers()
    expected=api.confirm_wire_pull_left_independent_covers_check_source(
        source,expected_snapshot=source,identity=FACE,placements=ROWS[:2])
    assert ctl._independent_pending[1]==expected
    assert len(rendered[-1].geometry.parts)==6
    assert controller.committed_snapshot()==source
    # Actual project switch invalidates the old cancel callback before state mutation.
    _,other=controller.load(plain)
    controller.load_wire_pull_preview(plain,snapshot=other)
    assert other!=source and controller.committed_snapshot()==base
    stale=[]
    for callback in (ctl.confirm_independent_covers, ctl.cancel_independent_covers):
        caplog.clear()
        assert not callback()
        stale.append((ctl.status.get(), 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE' in caplog.text))
    assert controller.committed_snapshot()==base
    assert len(rendered)==1 and designer._phase6_committed_source_result is view
    assert (path.read_bytes(),path.stat().st_mtime_ns)==raw
    assert {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.iterdir()}==prior
    for p in folder.glob('*.dxf'):
        doc=ezdxf.readfile(p); assert doc.units==4 and not doc.audit().errors
    assert all(phrase in status and '重新' in status and 'WIRE_PULL_' not in status and logged
               for status,phrase,logged in observed),observed
    assert all('來源已變更' in status and '重新' in status and 'WIRE_PULL_' not in status and logged
               for status,logged in stale),stale


def test_multiple_cover_confirmation_source_and_input_refusals_are_chinese(
        tmp_path, saved_dual_check, monkeypatch, caplog):
    """Real persisted CHECK receipts, real controller/Tcl, no mocked guards."""
    import tkinter as tk
    import ezdxf
    from types import SimpleNamespace
    from gui_modules.application import wire_pull_source_controls as controls_module
    from gui_modules.project_actions import _source_view_result
    from phase6_project_controller import Phase6ProjectController
    from tests.test_issue3509_three_cover_fixed_pair_project import HOST, OPENINGS, PLACEMENTS, PAIRS
    from tests.test_issue3509_wire_pull_split_openings import _source

    old_path, _, dual_path, dual = saved_dual_check
    spec, proposal, _, _ = _source()
    plain = api.build_wire_pull_project_snapshot(spec, proposal)
    original = Path(write_project(tmp_path/'plain.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':plain}))
    folder = tmp_path/'formal'
    api.save_wire_pull_saved_project_dxf(original, folder,
        expected_source_sha256=api.inspect_wire_pull_saved_export(original).source_sha256)
    def fingerprints():
        return {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in folder.glob('*.dxf')}
    before = fingerprints()
    assert len(before) == 4
    assert all(ezdxf.readfile(p).units == 4 and not ezdxf.readfile(p).audit().errors
               for p in folder.glob('*.dxf'))
    split = api.edit_wire_pull_left_split_openings_source(plain, identity=HOST,
        openings=OPENINGS, expected_snapshot=plain)
    three = api.confirm_wire_pull_three_independent_covers_check_source(split,
        expected_snapshot=split, identity=HOST, placements=PLACEMENTS)
    paired = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(three,
        expected_snapshot=three, identity=HOST, pair_rows=PAIRS)
    three_path = Path(write_project(tmp_path/'three.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':three}))
    pairs_path = Path(write_project(tmp_path/'pairs.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':paired}))

    control = controls_module.WirePullSourceControls.__new__(controls_module.WirePullSourceControls)
    controller = Phase6ProjectController(read_project=read_project,write_project=write_project,
                                         schema=PROJECT_SCHEMA,route_wire_pull=True)
    designer = SimpleNamespace(_phase6_3d_display_mode='assembly')
    host = SimpleNamespace(project_controller=controller,fold_designer_app=designer,root=None)
    control.controller=controller;control.designer=designer;control.host=host
    designer._wire_pull_source_controls=control
    tcl=tk.Tcl();control.status=tk.StringVar(tcl)
    control._assembly_face_mode=tk.StringVar(tcl,value='cover')
    control._dirty=False;control._dirty_fields=set()
    control._preview=control._pending_part_fold_edit=None
    control._three_pair_rows={};control._three_pair_receipt=None
    observed=[]
    def load(path):
        _,routed=controller.load(path)
        result,_=_source_view_result(host,routed)
        snapshot,_,_=controller.load_wire_pull_preview(path,snapshot=routed)
        designer._phase6_input_snapshot=snapshot;designer._phase6_committed_source_result=result
        control._source_snapshot=snapshot;control._source_epoch=controller.project_load_epoch
        return snapshot
    def record(expected, guidance):
        observed.append((expected,guidance,control.status.get(),expected in caplog.text))
    def no_dialog(*a,**kw):
        pytest.fail('source refusal opened consent dialog')
    for path, snapshot, confirm in (
        (dual_path,dual,control.confirm_dual_fastener_manufacturing),
        (pairs_path,paired,control.confirm_three_independent_manufacturing),
    ):
        assert load(path)==snapshot
        raw=path.read_bytes()
        monkeypatch.setattr(controls_module.messagebox,'askyesno',no_dialog)
        caplog.clear();control._dirty=True
        assert not confirm()
        record('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_STALE','確認或取消')
        control._dirty=False;caplog.clear()
        controller.set_project_path(None)
        assert not confirm()
        record('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SAVED_PROJECT_REQUIRED','儲存專案')
        controller.set_project_path(path)
        caplog.clear()
        # Valid, different persisted snapshot, not a fake exception.
        path.write_bytes(original.read_bytes())
        changed=path.read_bytes(),path.stat().st_mtime_ns
        assert not confirm()
        assert (path.read_bytes(),path.stat().st_mtime_ns)==changed
        record('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED','來源已變更')
        path.write_bytes(raw)
        caplog.clear()
        def change_during_consent(*a,**kw):
            path.write_bytes(raw+b'\n')
            return True
        monkeypatch.setattr(controls_module.messagebox,'askyesno',change_during_consent)
        assert not confirm()
        record('WIRE_PULL_SAVED_SOURCE_CHANGED','來源已變更')
        assert path.read_bytes()==raw+b'\n' and controller.committed_snapshot()==snapshot
        assert fingerprints()==before
        path.write_bytes(raw)
    # Real selected saved v19 cover; only the text field has invalid syntax.
    assert load(three_path)==three
    key, bounds, rotation=PAIRS[0]
    control._three_selected_cover=key
    control.independent_fixed_id=tk.StringVar(tcl,value=key)
    control.independent_fixed_bounds=tk.StringVar(tcl,value='abc,214,89,288')
    control.independent_fixed_rotation=tk.StringVar(tcl,value=str(rotation))
    caplog.clear()
    assert not control.record_three_independent_pair_row()
    record("could not convert string to float",'數字')
    assert control._three_pair_rows=={} and control._three_pair_receipt is None
    assert controller.committed_snapshot()==three and fingerprints()==before
    assert all(guide in message and 'WIRE_PULL_' not in message and 'could not convert' not in message and logged
               for raw,guide,message,logged in observed),observed


@pytest.fixture
def saved_left_qualification_cases(tmp_path):
    """Two genuine independent qualification errors and a previously written formal set."""
    from hashlib import sha256
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from tests.test_issue3508_rear_fixed_pairs_main_gui import V3_FIXTURE

    def save(name, snapshot):
        return Path(write_project(tmp_path / name, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot}))

    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(8, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(132.5, 125.5))
    proposal = api.propose_wire_pull_holes(spec, manual=(('box_body', (hole,)),))
    bare = api.build_wire_pull_project_snapshot(spec, proposal)
    legal = save('original.p6fold', bare)
    left = api.edit_wire_pull_left_flat_cover_source(bare, enabled=True, cover_thickness_mm=4)
    rear = read_project(V3_FIXTURE)['snapshot']
    combined = api.edit_wire_pull_rear_fixed_left_opening_source(
        rear, identity=('box_body', 'left'), bounds=(45, 270, 105, 320))
    cases = (
        (save('left-contact.p6fold', left), left, 'WIRE_PULL_LEFT_COVER_JOINT_UNVERIFIED', '左蓋'),
        (save('rear-left.p6fold', combined), combined, 'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED', '左側開口'),
    )
    folder = tmp_path / 'formal'; folder.mkdir()
    api.save_wire_pull_saved_project_dxf(legal, folder,
        expected_source_sha256=api.inspect_wire_pull_saved_export(legal).source_sha256)
    fingerprint = lambda: {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                           for p in folder.glob('*.dxf')}
    return cases, folder, fingerprint, fingerprint()


def test_saved_left_material_and_independent_opening_rejection_is_chinese(monkeypatch, caplog, saved_left_qualification_cases):
    """Original material/contact and rear-pair qualification stay in Engine."""
    from types import SimpleNamespace
    import ezdxf
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project_actions import _source_view_result
    from gui_modules.project import export_actions
    from phase6_project_controller import Phase6ProjectController

    cases, folder, fingerprint, before = saved_left_qualification_cases
    ctl = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                 schema=PROJECT_SCHEMA, route_wire_pull=True)
    designer = SimpleNamespace()
    host = SimpleNamespace(project_controller=ctl, fold_designer_app=designer, root=None)
    controls = WirePullSourceControls.__new__(WirePullSourceControls)
    controls.controller = ctl; controls.designer = designer; controls.host = host
    designer._wire_pull_source_controls = controls
    messages = []
    monkeypatch.setattr(export_actions.messagebox, 'showerror', lambda _title, msg, **_: messages.append(msg))
    monkeypatch.setattr(export_actions.filedialog, 'askdirectory', lambda **_: pytest.fail('unqualified chooser'))
    monkeypatch.setattr(export_actions.filedialog, 'asksaveasfilename', lambda **_: pytest.fail('unqualified chooser'))
    observed = []
    for path, expected, raw, guide in cases:
        original = path.read_bytes(), path.stat().st_mtime_ns
        _, routed = ctl.load(path)
        view, _ = _source_view_result(host, routed)
        committed, _, _ = ctl.load_wire_pull_preview(path, snapshot=routed)
        assert committed == expected
        designer._phase6_input_snapshot = committed; designer._phase6_committed_source_result = view
        controls._source_snapshot = committed; controls._source_epoch = ctl.project_load_epoch
        receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=committed)
        assert receipt.manufacturing_blocker == raw
        with pytest.raises(ValueError, match=raw):
            api.save_wire_pull_saved_project_dxf(path, folder,
                expected_source_sha256=receipt.source_sha256, overwrite=True)
        caplog.clear(); messages.clear()
        assert export_actions._export_primary_wire_pull_saved_dxf(host, designer, view) is None
        assert len(messages) == 1
        observed.append((raw, guide, messages[0], raw in caplog.text))
        assert ctl.committed_snapshot() == expected
        assert (path.read_bytes(), path.stat().st_mtime_ns) == original
        assert fingerprint() == before
    for p in folder.glob('*.dxf'):
        doc = ezdxf.readfile(p); assert doc.units == 4 and not doc.audit().errors
    assert all(guide in msg and '不可正式出圖' in msg and 'WIRE_PULL_' not in msg and logged
               for raw, guide, msg, logged in observed), observed


def test_saved_source_removed_during_export_is_operator_chinese(tmp_path, monkeypatch, caplog):
    """Real file disappearance before/after folder selection must not alter prior DXFs."""
    from hashlib import sha256
    from types import SimpleNamespace
    import ezdxf
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from gui_modules.project_actions import _source_view_result
    from gui_modules.project import export_actions
    from phase6_project_controller import Phase6ProjectController

    spec = WirePullBoxSpec(637, 411, 223, 3)
    snapshot = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
    path = Path(write_project(tmp_path/'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': snapshot}))
    held = tmp_path/'held.p6fold'
    folder = tmp_path/'existing'; folder.mkdir()
    receipt = api.inspect_wire_pull_saved_export(path)
    assert receipt.manufacturing_blocker is None
    api.save_wire_pull_saved_project_dxf(path, folder, expected_source_sha256=receipt.source_sha256)
    fingerprints = lambda: {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                            for p in folder.glob('*.dxf')}
    before = fingerprints()
    assert len(before) == 4
    ctl = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                 schema=PROJECT_SCHEMA, route_wire_pull=True)
    designer = SimpleNamespace()
    host = SimpleNamespace(project_controller=ctl, fold_designer_app=designer, root=None)
    controls = WirePullSourceControls.__new__(WirePullSourceControls)
    controls.controller = ctl; controls.designer = designer; controls.host = host
    designer._wire_pull_source_controls = controls
    _, routed = ctl.load(path)
    view, _ = _source_view_result(host, routed)
    committed, _, _ = ctl.load_wire_pull_preview(path, snapshot=routed)
    designer._phase6_input_snapshot = committed; designer._phase6_committed_source_result = view
    controls._source_snapshot = committed; controls._source_epoch = ctl.project_load_epoch
    messages = []
    observed = []
    monkeypatch.setattr(export_actions.messagebox, 'showerror', lambda title, msg, **_: messages.append((title, msg)))
    monkeypatch.setattr(export_actions.messagebox, 'askyesno', lambda **_: pytest.fail('missing source attempted overwrite'))
    monkeypatch.setattr(export_actions.filedialog, 'asksaveasfilename', lambda **_: pytest.fail('wrong chooser'))
    for during_chooser in (False, True):
        caplog.clear(); messages.clear()
        def choose(**_):
            assert during_chooser
            path.rename(held)
            return str(folder)
        monkeypatch.setattr(export_actions.filedialog, 'askdirectory', choose)
        if not during_chooser:
            path.rename(held)
            with pytest.raises(FileNotFoundError):
                api.inspect_wire_pull_saved_export(path, expected_snapshot=committed)
        try:
            assert export_actions._export_primary_wire_pull_saved_dxf(host, designer, view) is None
            assert len(messages) == 1
            observed.append((messages[0], 'source.p6fold' in caplog.text))
            assert ctl.committed_snapshot() == snapshot and fingerprints() == before
        finally:
            held.rename(path)
    assert api.inspect_wire_pull_saved_export(path).source_sha256 == receipt.source_sha256
    for p in folder.glob('*.dxf'):
        doc = ezdxf.readfile(p); assert doc.units == 4 and not doc.audit().errors
    assert all('專案' in msg and '重新' in msg and 'No such file' not in msg
               and 'Errno' not in msg and logged for (_title, msg), logged in observed), observed
