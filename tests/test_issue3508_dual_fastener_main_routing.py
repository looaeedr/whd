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
