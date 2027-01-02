"""Real SaveAs/Read and old-DXF protection for the CHECK strip lifecycle."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.contracts import FoldProfileSegment as Segment
from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_shared_opening_folded_strip_check import make


@pytest.mark.parametrize('profile,part_key,folds', [
    ((Segment(12., -90., phase6_key='left_leg'), Segment(48., core='W', phase6_key='seat')),
     'left_shared_opening_l_strip', 1),
    ((Segment(48., -90., core='W', phase6_key='seat'), Segment(12., phase6_key='right_leg')),
     'left_shared_opening_l_strip', 1),
    ((Segment(50., core='W', phase6_key='seat'),), 'left_shared_opening_flat_strip', 0),
])
def test_profile_check_has_distinct_saved_owner_and_replays_without_export_admission(
        tmp_path, profile, part_key, folds):
    original = make(25., 3.)
    expected = deepcopy(original)
    inputs = dict(identity=('box_body', 'left'), seam_u=130., strip_thickness_mm=2.,
                  cover_thickness_mm=2., profile=profile,
                  screws=(StripScrewPlacement('left-a', 0, 117., 180., 9., 13., 0, 5.3),
                          StripScrewPlacement('left-b', 1, 143., 180., 9., 13., 90, 5.3)))

    saved, check = api.confirm_wire_pull_left_shared_opening_strip_check(
        original, expected_snapshot=expected, **inputs)

    assert saved['wire_pull_standard']['version'] == 40
    assert saved['wire_pull_standard']['left_shared_opening_strip_profile_check']['identity'] == [
        'box_body', 'left']
    path = write_project(tmp_path / 'profile-check.p6fold',
                         {'schema': PROJECT_SCHEMA, 'snapshot': saved})
    reopened = read_project(path)['snapshot']
    replay = api.project_wire_pull_left_shared_opening_strip_check_view(reopened)
    assert replay.strip.part_key == part_key
    assert len(replay.strip.render_data.fold_guides) == folds
    assert replay.strip.world_triangles == check.strip.world_triangles
    assert tuple(c.world_triangles for c in replay.covers) == tuple(
        c.world_triangles for c in check.covers)
    assert replay.end_contacts == check.end_contacts
    assert replay.screw_pairs == check.screw_pairs
    _, workspace, _ = api.project_wire_pull_left_shared_opening_strip_workspace(reopened)
    assert workspace.diagnostics.warnings == (
        'WIRE_PULL_SHARED_STRIP_SAVED_EXPORT_REQUIRES_VALIDATION',)
    common = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=reopened))
    assert common == workspace
    assert api.withdraw_wire_pull_left_shared_opening_strip_check(
        reopened, expected_snapshot=reopened) == original

    with pytest.raises(ValueError, match='WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(path, expected_snapshot=reopened)
    output = tmp_path / 'sentinel.dxf'
    output.write_bytes(b'old dxf bytes')
    old = output.read_bytes(), output.stat().st_mtime_ns
    with pytest.raises(ValueError, match='WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(
            path, output.parent / 'profile-export', expected_source_sha256=sha256(path.read_bytes()).hexdigest())
    assert (output.read_bytes(), output.stat().st_mtime_ns) == old


def test_profile_check_rejects_stale_and_tampered_owner_data():
    original = make(25., 3.)
    profile = (Segment(12., -90., phase6_key='left_leg'),
               Segment(48., core='W', phase6_key='seat'))
    inputs = dict(identity=('box_body', 'left'), seam_u=130., strip_thickness_mm=2.,
                  cover_thickness_mm=2., profile=profile,
                  screws=(StripScrewPlacement('left-a', 0, 117., 180., 9., 13., 0, 5.3),
                          StripScrewPlacement('left-b', 1, 143., 180., 9., 13., 90, 5.3)))
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.confirm_wire_pull_left_shared_opening_strip_check(
            original, expected_snapshot={}, **inputs)
    saved, _ = api.confirm_wire_pull_left_shared_opening_strip_check(
        original, expected_snapshot=original, **inputs)

    wrong_owner = deepcopy(saved)
    wrong_owner['wire_pull_standard']['left_shared_opening_strip_profile_check']['identity'] = [
        'box_body', 'right']
    with pytest.raises(ValueError, match='SOURCE_CHANGED|SCHEMA_INVALID|RECORD_CHANGED'):
        api.project_wire_pull_left_shared_opening_strip_check_view(wrong_owner)
    wrong_profile = deepcopy(saved)
    wrong_profile['wire_pull_standard']['left_shared_opening_strip_profile_check']['profile'][0]['length'] = 13.
    with pytest.raises(ValueError, match='SOURCE_CHANGED|PHYSICAL_SOURCE_CHANGED|RECORD_CHANGED'):
        api.project_wire_pull_left_shared_opening_strip_check_view(wrong_profile)
    changed_parent = deepcopy(saved)
    changed_parent['wire_pull_standard']['spec']['width'] += 1
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.project_wire_pull_left_shared_opening_strip_check_view(changed_parent)


def test_saved_shared_opening_strip_replays_exact_parts_and_withdraws(tmp_path):
    original = make(25., 3.)
    inputs = dict(identity=('box_body','left'),seam_u=130.,
                  strip_thickness_mm=3.,cover_thickness_mm=3.,
                  screws=(StripScrewPlacement('left-a',0,117.,180.,9.,13.,0,5.3),
                          StripScrewPlacement('left-b',1,143.,180.,9.,13.,90,5.3)))
    source = tmp_path / 'before.p6fold'
    write_project(source, {'schema':PROJECT_SCHEMA, 'snapshot':original})
    original_bytes = source.read_bytes()
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.confirm_wire_pull_left_shared_opening_strip_check(original, expected_snapshot={}, **inputs)
    with pytest.raises(ValueError, match='TWO_COVER_SCREWS_REQUIRED'):
        api.confirm_wire_pull_left_shared_opening_strip_check(
            original, expected_snapshot=original, **{**inputs, 'screws': inputs['screws'][:1]})
    updated, before = api.confirm_wire_pull_left_shared_opening_strip_check(
        original, expected_snapshot=original, **inputs)
    assert updated['wire_pull_standard']['version'] == 11
    assert set(updated['wire_pull_standard']['left_shared_opening_strip_check']) == {
        'base_sha256','seam_u','strip_thickness_mm','cover_thickness_mm','screws'}
    target = tmp_path / 'strip-check.p6fold'
    write_project(target, {'schema':PROJECT_SCHEMA, 'snapshot':updated})
    reopened = read_project(target)['snapshot']
    after = api.project_wire_pull_left_shared_opening_strip_check_view(reopened)
    assert tuple(p.world_triangles for p in (before.strip,*before.covers)) == tuple(
        p.world_triangles for p in (after.strip,*after.covers))
    assert before.screw_pairs == after.screw_pairs
    assert before.strip.render_data.material.equals(after.strip.render_data.material)
    assert source.read_bytes() == original_bytes

    revoked = api.withdraw_wire_pull_left_shared_opening_strip_check(reopened)
    assert revoked == original
    output = tmp_path / 'real-existing'
    output.mkdir()
    api.save_wire_pull_saved_project_dxf(source,output,
        expected_source_sha256=api.inspect_wire_pull_saved_export(source).source_sha256)
    old = {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in output.glob('*.dxf')}
    assert old
    diagnostic,_=api.confirm_wire_pull_left_shared_opening_strip_check(
        original,expected_snapshot=original,
        **{**inputs,'screws':tuple(replace(s,strip_diameter_mm=5.1) for s in inputs['screws'])})
    unqualified=write_project(tmp_path/'nonstandard.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':diagnostic})
    with pytest.raises(ValueError,match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(unqualified)
    with pytest.raises(ValueError,match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(unqualified,output,overwrite=True,
            expected_source_sha256=sha256(unqualified.read_bytes()).hexdigest())
    assert old == {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in output.glob('*.dxf')}

    drift = deepcopy(reopened)
    drift['wire_pull_standard']['left_shared_opening_strip_check']['base_sha256'] = '0'*64
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.project_wire_pull_left_shared_opening_strip_check_view(drift)
    bad = deepcopy(reopened)
    bad['wire_pull_standard']['left_shared_opening_strip_check']['screws'][0]['host_u'] = 130.
    with pytest.raises(ValueError,match='MATERIAL_OR_OVERLAP|CONTACT_REQUIRED'):
        write_project(target,{'schema':PROJECT_SCHEMA,'snapshot':bad})
    assert read_project(target)['snapshot'] == reopened


@pytest.mark.parametrize('strip_t',[2.,4.])
def test_standard_saved_strip_writer_rolls_back_real_outputs_after_late_source_drift(
        tmp_path,monkeypatch,strip_t):
    import os
    from pathlib import Path
    import ezdxf

    original=make(25.,3.)
    updated,view=api.confirm_wire_pull_left_shared_opening_strip_check(
        original,expected_snapshot=original,identity=('box_body','left'),seam_u=130.,
        strip_thickness_mm=strip_t,cover_thickness_mm=2.5,
        screws=(StripScrewPlacement('a',0,117.,180.,9.,13.,0,5.3),
                StripScrewPlacement('b',1,143.,180.,9.,13.,90,5.3)))
    project=write_project(tmp_path/'formal.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':updated})
    original_bytes=project.read_bytes()
    receipt=api.inspect_wire_pull_saved_export(project,expected_snapshot=updated)
    assert receipt.manufacturing_blocker is None
    out=tmp_path/'original-dxfs'
    rows=api.save_wire_pull_saved_project_dxf(project,out,expected_source_sha256=receipt.source_sha256)
    assert set(rows)==set(receipt.part_keys)
    for name,path in rows.items():
        drawing=ezdxf.readfile(path)
        assert drawing.units==4 and not drawing.audit().errors
        if name==view.strip.part_key:
            assert sum(e.dxf.layer=='CUTTING' and e.dxf.radius==2.65
                       for e in drawing.modelspace().query('CIRCLE'))==2
    before={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in out.iterdir()}
    # Preserve the old transaction checks and mutate only after one actual
    # staged file was atomically published; then all old files must return.
    replace_file=os.replace
    published=[]
    def replace_with_late_drift(source,destination):
        replace_file(source,destination)
        dst=Path(destination)
        if dst.parent==out and dst.suffix=='.dxf' and not published:
            published.append(dst)
            project.write_bytes(original_bytes+b'\n')
    monkeypatch.setattr(os,'replace',replace_with_late_drift)
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_dxf(project,out,overwrite=True,expected_source_sha256=receipt.source_sha256)
    assert published
    assert before=={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in out.iterdir()}
    assert read_project(project)['snapshot']==updated


def test_saved_top_bottom_strip_reopens_and_qualifies_through_existing_writer(tmp_path, monkeypatch):
    source = make(25., 3.)
    original = write_project(tmp_path/'base.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':source})
    before = original.read_bytes()
    raw_rows = [dict(group_id=key,cover_index=i,host_u=130.,host_v=v,cover_slot_width_mm=9.,
                     cover_slot_length_mm=13.,cover_slot_rotation_deg=i*90,strip_diameter_mm=5.3)
                for i,(key,v) in enumerate((('bottom',185.),('top',205.)))]
    saved, check = api.confirm_wire_pull_operator_left_shared_opening_strip_check(source,
        expected_snapshot=source,identity=('box_body','left'),seam_v=195.,strip_thickness_mm=3.,screw_rows=raw_rows)
    path = write_project(tmp_path/'top-bottom.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':saved})
    raw = path.read_bytes()
    reopened = read_project(path)['snapshot']
    assert reopened == saved and api.withdraw_wire_pull_left_shared_opening_strip_check(reopened) == source
    new = api.project_wire_pull_left_shared_opening_strip_check_view(reopened)
    assert new.seam_v == 195. and new.seam_u is None
    assert tuple(p.world_triangles for p in (new.strip,*new.covers)) == tuple(
        p.world_triangles for p in (check.strip,*check.covers))
    assert new.end_contacts == check.end_contacts and new.screw_pairs == check.screw_pairs
    from ae_engine.cabinet_types import wire_pull_shared_opening_strip_project as owner
    import ezdxf

    _, workspace, _ = api.project_wire_pull_left_shared_opening_strip_workspace(reopened)
    assert workspace.diagnostics.warnings == ('WIRE_PULL_SHARED_STRIP_SAVED_EXPORT_REQUIRES_VALIDATION',)
    common = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=reopened))
    assert common == workspace
    float_source = deepcopy(reopened)
    float_source['wire_pull_standard']['version'] = 11.0
    with pytest.raises(ValueError, match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=float_source))
    drifted = deepcopy(reopened)
    drifted['wire_pull_standard']['left_shared_opening_strip_check']['base_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=drifted))
    receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=reopened)
    assert receipt.composed_output and receipt.manufacturing_blocker is None and len(receipt.part_keys)==7
    output=tmp_path/'single-v.dxf'
    api.save_wire_pull_saved_project_composed_dxf(path,output,expected_source_sha256=receipt.source_sha256)
    assert list(tmp_path.glob('*.dxf')) == [output]
    doc=ezdxf.readfile(output)
    assert doc.units==4 and not doc.audit().errors
    labels=[e.text for e in doc.modelspace().query('MTEXT') if e.dxf.layer=='CHECK']
    assert sorted(labels)==sorted((*receipt.part_keys,'拉線箱'))
    old=(output.read_bytes(),output.stat().st_mtime_ns)
    invalid_rows=[{**r,'strip_diameter_mm':5.1} for r in raw_rows]
    unchecked,_=api.confirm_wire_pull_operator_left_shared_opening_strip_check(
        source,expected_snapshot=source,identity=('box_body','left'),seam_v=195.,
        strip_thickness_mm=3.,screw_rows=invalid_rows)
    refused=write_project(tmp_path/'nonstandard.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':unchecked})
    # The dedicated warning alone cannot distinguish this saved CHECK from a
    # qualified source of the same version.
    unchecked_workspace = api.project_wire_pull_left_shared_opening_strip_workspace(unchecked)[1]
    assert unchecked_workspace.diagnostics.warnings == workspace.diagnostics.warnings
    with pytest.raises(ValueError, match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=read_project(refused)['snapshot']))
    with pytest.raises(ValueError,match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(refused)
    with pytest.raises(ValueError,match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(refused,output,overwrite=True,
            expected_source_sha256=sha256(refused.read_bytes()).hexdigest())
    assert (output.read_bytes(),output.stat().st_mtime_ns)==old

    replay=owner._replay
    def wrong_terminal(base,row):
        result=replay(base,row)
        first,second=result.end_contacts
        bad=replace(first,locator_region=replace(first.locator_region,region_id='left_opening:v_min'))
        return replace(result,end_contacts=(bad,second))
    with monkeypatch.context() as m:
        m.setattr(owner,'_replay',wrong_terminal)
        with pytest.raises(ValueError,match='WIRE_PULL_SHARED_STRIP_TERMINAL_SOURCE_CHANGED'):
            api.save_wire_pull_saved_project_composed_dxf(path,output,overwrite=True,
                expected_source_sha256=receipt.source_sha256)
    assert (output.read_bytes(),output.stat().st_mtime_ns)==old
    bad = deepcopy(reopened)
    bad['wire_pull_standard']['left_shared_opening_strip_check']['seam_u']=130.
    with pytest.raises(ValueError):
        write_project(path,{'schema':PROJECT_SCHEMA,'snapshot':bad})
    assert path.read_bytes()==raw and original.read_bytes()==before


def _shared_fold_source(label):
    base = make(25.,3.)
    profiles = {
        'u_formal': (None, 3., 5.3),
        'u_check': (None, 3., 5.1),
        'l_check': ((Segment(12., -90., phase6_key='left_leg'),
                     Segment(48., core='W', phase6_key='seat')), 2., 5.3),
        'flat_check': ((Segment(50., core='W', phase6_key='seat'),), 2., 5.3),
    }
    profile, t, diam = profiles[label]
    screws = (StripScrewPlacement('left-a', 0, 117., 180., 9., 13., 0, diam),
              StripScrewPlacement('left-b', 1, 143., 180., 9., 13., 90, diam))
    return api.confirm_wire_pull_left_shared_opening_strip_check(
        base, expected_snapshot=base, identity=('box_body','left'), seam_u=130.,
        strip_thickness_mm=t, cover_thickness_mm=t, screws=screws, profile=profile)


def test_saved_shared_parent_fold_preserves_physical_source_and_original_admission(tmp_path):
    """One Fold rule, distinct existing qualification and authored-profile owners."""
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    from tests.test_issue3508_wire_pull_part_fold_inputs import _rows, _operator_rows

    edit = api.edit_wire_pull_part_fold_source
    view_api = api.project_wire_pull_left_shared_opening_strip_check_view
    workspace = api.project_wire_pull_left_shared_opening_strip_workspace
    ordinary = write_project(tmp_path/'ordinary.p6fold',
                             {'schema':PROJECT_SCHEMA,'snapshot':make(25.,3.)})
    ordinary_dir = tmp_path/'original-dxf'
    api.save_wire_pull_saved_project_dxf(ordinary,ordinary_dir,
        expected_source_sha256=sha256(ordinary.read_bytes()).hexdigest())
    original = {f.name:(f.read_bytes(),f.stat().st_mtime_ns) for f in ordinary_dir.glob('*.dxf')}
    assert len(original)==4
    for f in ordinary_dir.glob('*.dxf'):
        doc=ezdxf.readfile(f); assert doc.units==4 and not doc.audit().errors

    def tags(doc):
        return [tuple((tag.code,tag.value) for tag in TagCollector.dxftags(entity)
                      if tag.code not in (5,330)) for entity in doc.modelspace()]

    for label in ('u_formal','u_check','l_check','flat_check'):
        saved, before = _shared_fold_source(label)
        previous = write_project(tmp_path/(label+'-prior.p6fold'),
                                 {'schema':PROJECT_SCHEMA,'snapshot':saved})
        snapshot=read_project(previous)['snapshot']
        raw=previous.read_bytes(),previous.stat().st_mtime_ns
        proposal, old_result,bounds=workspace(snapshot)
        rows=list(_operator_rows(_rows(api.resolve_standard_cabinet_topology(proposal.spec),'head','X'),
                                 proposal.spec.thickness))
        assert edit(snapshot,'head','X',rows,opening_bounds=bounds)==snapshot
        wrong=list(bounds); wrong[2]=(bounds[2][0],bounds[2][1]+1,*bounds[2][2:])
        with pytest.raises(ValueError,match='OPENINGS_CHANGED'):
            edit(snapshot,'head','X',rows,opening_bounds=tuple(wrong))
        rows[0]['len']=str(int(rows[0]['len'])+3)
        candidate=edit(snapshot,'head','X',rows)
        assert candidate['wire_pull_standard']['version']==snapshot['wire_pull_standard']['version']
        p,result,new_bounds=workspace(candidate)
        assert p.spec.head_left_material_mm==proposal.spec.head_left_material_mm+3
        assert new_bounds==bounds and len(result.geometry.parts)==7
        assert result.geometry.part('head').formed_world_triangles != old_result.geometry.part('head').formed_world_triangles
        after=view_api(candidate)
        assert before.end_contacts==after.end_contacts and before.screw_pairs==after.screw_pairs
        assert before.seat_contact_areas==after.seat_contact_areas
        for a,b in zip((before.strip,*before.covers),(after.strip,*after.covers),strict=True):
            assert a.part_key==b.part_key and a.world_triangles==b.world_triangles
            assert a.render_data.material.equals_exact(b.render_data.material,0.)
        final=write_project(tmp_path/(label+'-edited.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':candidate})
        assert read_project(final)['snapshot']==candidate
        assert workspace(read_project(final)['snapshot'])[1].geometry==result.geometry
        assert (previous.read_bytes(),previous.stat().st_mtime_ns)==raw
        if label=='u_formal':
            pairs=[]
            for path,name,data in ((previous,'prior',snapshot),(final,'after',candidate)):
                api.inspect_wire_pull_saved_export(path,expected_snapshot=data)
                output=tmp_path/name
                api.save_wire_pull_saved_project_dxf(path,output,
                    expected_source_sha256=sha256(path.read_bytes()).hexdigest())
                docs={f.name:ezdxf.readfile(f) for f in output.glob('*.dxf')}
                assert len(docs)==7 and all(d.units==4 and not d.audit().errors for d in docs.values())
                pairs.append(docs)
            assert pairs[0].keys()==pairs[1].keys()
            for name in pairs[0]:
                if name=='head.dxf':
                    assert tags(pairs[0][name])!=tags(pairs[1][name])
                else:
                    assert tags(pairs[0][name])==tags(pairs[1][name])
        else:
            blocker=('WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY' if label=='u_check'
                     else 'WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY')
            for path, data in ((previous,snapshot),(final,candidate)):
                with pytest.raises(ValueError,match=blocker):
                    api.inspect_wire_pull_saved_export(path,expected_snapshot=data)
            with pytest.raises(ValueError,match=blocker):
                api.save_wire_pull_saved_project_dxf(final,ordinary_dir,
                    expected_source_sha256=sha256(final.read_bytes()).hexdigest(),overwrite=True)
        assert original=={f.name:(f.read_bytes(),f.stat().st_mtime_ns) for f in ordinary_dir.glob('*.dxf')}
        if label in ('u_check','l_check'):
            source=deepcopy(snapshot)
            record=('left_shared_opening_strip_check' if label=='u_check'
                    else 'left_shared_opening_strip_profile_check')
            def drift():
                yield from rows
                source['wire_pull_standard'][record]['base_sha256']='0'*64
            with pytest.raises(ValueError,match='SOURCE_CHANGED'):
                edit(source,'head','X',drift(),opening_bounds=bounds)


@pytest.mark.parametrize('version',(11,40))
def test_saved_single_seam_fold_callbacks_keep_original_owner(tmp_path,version):
    from tests.test_issue3509_left_mixed_strip_project import _assert_saved_mixed_fold_callbacks
    _assert_saved_mixed_fold_callbacks(tmp_path,version)


@pytest.mark.parametrize('kind', ['qualified-u','check-u','explicit-l'])
def test_saved_left_shared_strip_defaults_replay_same_profile_and_qualification(tmp_path, kind):
    import ezdxf
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    base = make(25.,3.)
    dia = 5.1 if kind == 'check-u' else 5.3
    screws = (StripScrewPlacement('a',0,117.,180.,9.,13.,0,dia),
              StripScrewPlacement('b',1,143.,180.,9.,13.,90,dia))
    inputs = dict(identity=('box_body','left'),seam_u=130.,strip_thickness_mm=2.,
                  cover_thickness_mm=2.,screws=screws)
    if kind == 'explicit-l':
        inputs['profile']=(Segment(12.,-90.,phase6_key='left_leg'),
                           Segment(48.,core='W',phase6_key='seat'))
    old, original_view = api.confirm_wire_pull_left_shared_opening_strip_check(
        base,expected_snapshot=base,**inputs)
    path = write_project(tmp_path/'old.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':old})
    data = path.read_bytes(), path.stat().st_mtime_ns
    source = read_project(path)['snapshot']
    defaults = dict(source['wire_pull_standard']['options']['defaults'],anchor_near=110.)
    faces = (('lid','outer'),)
    proposal,candidate = api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,
        defaults=defaults,anchor_faces=faces)
    _, edited_base = api.propose_wire_pull_hole_defaults(base,expected_snapshot=base,
        defaults=defaults,anchor_faces=faces)
    expected,_ = api.confirm_wire_pull_left_shared_opening_strip_check(
        edited_base,expected_snapshot=edited_base,**inputs)
    assert candidate==expected
    assert api.withdraw_wire_pull_left_shared_opening_strip_check(candidate)==edited_base
    target=write_project(tmp_path/'new.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    reopened=read_project(target)['snapshot']
    edited_view=api.project_wire_pull_left_shared_opening_strip_check_view(reopened)
    assert edited_view.strip.world_triangles==original_view.strip.world_triangles
    assert tuple(c.world_triangles for c in edited_view.covers)==tuple(c.world_triangles for c in original_view.covers)
    assert edited_view.screw_pairs==original_view.screw_pairs and edited_view.end_contacts==original_view.end_contacts
    assert len([m for m in proposal.members if m.kind=='anchor' and m.part_key=='lid'])==4
    if kind=='qualified-u':
        docs=[]
        for p,name in ((path,'old.dxf'),(target,'new.dxf')):
            receipt=api.inspect_wire_pull_saved_export(p)
            assert receipt.manufacturing_blocker is None and len(receipt.part_keys)==7 and receipt.composed_output
            dest=tmp_path/name
            api.save_wire_pull_saved_project_composed_dxf(p,dest,expected_source_sha256=receipt.source_sha256)
            doc=ezdxf.readfile(dest); assert doc.units==4 and not doc.audit().errors
            docs.append(doc)
        def non_anchor(doc):
            return Counter(repr([(t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)])
                for e in doc.modelspace() if not (e.dxftype()=='CIRCLE' and e.dxf.layer=='CUTTING' and e.dxf.radius==8.))
        assert non_anchor(docs[0])==non_anchor(docs[1])
    else:
        blocker = ('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY' if kind=='explicit-l'
                   else 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY')
        for p in (path,target):
            with pytest.raises(ValueError,match=blocker):
                api.inspect_wire_pull_saved_export(p)
    record = ('left_shared_opening_strip_profile_check' if kind=='explicit-l' else 'left_shared_opening_strip_check')
    wrong=deepcopy(source); wrong['wire_pull_standard'][record]['base_sha256']='0'*64
    with pytest.raises(ValueError,match='SOURCE_CHANGED|RECORD_CHANGED'):
        api.propose_wire_pull_hole_defaults(wrong,expected_snapshot=wrong,defaults=defaults)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(source,expected_snapshot=candidate,defaults=defaults)
    assert (path.read_bytes(),path.stat().st_mtime_ns)==data
