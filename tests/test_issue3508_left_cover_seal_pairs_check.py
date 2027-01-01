from copy import deepcopy

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def test_seal_pairs_keep_confirmed_left_fixed_slot_and_fail_closed(tmp_path):
    spec=WirePullBoxSpec(637,411,223,3)
    pr=api.propose_wire_pull_holes(spec,options=api.wire_pull_new_project_hole_options())
    bare=api.build_wire_pull_project_snapshot(spec,pr)
    base=api.edit_wire_pull_left_flat_cover_source(bare,enabled=True,cover_thickness_mm=3)
    path=write_project(tmp_path/'left.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':base})
    receipt=api.inspect_wire_pull_saved_export(path)
    host=CircleFeature(5.3,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(142.5,145.5))
    slot=api.build_wire_pull_left_pair_cover_slot_feature(u=98.5,v=144.5,width_mm=9,
                                                        length_mm=13,rotation_deg=0)
    fixed=api.confirm_wire_pull_left_fixed_pair_source(path,expected_source_sha256=receipt.source_sha256,
        identity=('box_body','left'),group_id='existing-fixed',axis=(-1,0,0),
        host_feature=host,cover_feature=slot)
    fixed_path=write_project(tmp_path/'fixed.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':fixed})
    data=fixed_path.read_bytes()
    fixed=read_project(fixed_path)['snapshot']
    positions=(('A',45,105),('B',193,311))
    args={'expected_snapshot':deepcopy(fixed),'identity':('box_body','left'),'positions':positions}
    result=api.preview_wire_pull_left_cover_seal_pairs(fixed,**args)
    assert result.warnings==('WIRE_PULL_LEFT_SEAL_CHECK_ONLY',)
    assert [(p.host_feature.diameter,p.cover_feature.diameter) for p in result.pairs]==[(13,16),(13,16)]
    assert [p.host_world[1:] for p in result.pairs]==[(-100.5,85.5),(105.5,-62.5)]
    assert all(p.host_world[1:]==p.cover_world[1:] for p in result.pairs)
    assert all(f.source_type=='WIRE_PULL_SEAL'
               for p in result.pairs for f in (p.host_feature,p.cover_feature))
    prior=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=fixed)).geometry
    for key in ('box_body','left_flat_cover'):
        part=result.geometry.part(key)
        assert part.render_data.material.area<prior.part(key).render_data.material.area
        assert diagnose_world_mesh_triangle_edge_incidence(part.formed_world_triangles).edges_manifold_closed
    assert all(result.geometry.part(k)==prior.part(k) for k in ('head','tail','lid'))
    assert fixed_path.read_bytes()==data
    assert api.inspect_wire_pull_saved_export(fixed_path).manufacturing_blocker is None
    assert fixed['wire_pull_standard']['left_fixed_pair_check']['group_id']=='existing-fixed'
    for changes,code in [
        ({'expected_snapshot':base},'SOURCE_CHANGED'),
        ({'identity':('box_body','right')},'FACE_REQUIRED'),
        ({'positions':(('A',45,105),('A',193,311))},'GROUP_DUPLICATE'),
        ({'positions':(('A',45,105),('B',45,105))},'GROUPS_OVERLAP'),
        ({'positions':(('A',142.5,145.5),)},'MATERIAL_OR_MARKING_CONFLICT'),
    ]:
        with pytest.raises(ValueError,match=code):
            api.preview_wire_pull_left_cover_seal_pairs(fixed,**(args|changes))
    assert fixed_path.read_bytes()==data


def test_persisted_left_seals_confirm_toggle_and_withdraw_formal_export(tmp_path):
    spec=WirePullBoxSpec(637,411,223,3)
    base=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    left=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=3)
    def save(name,source):
        return write_project(tmp_path/name,{'schema':PROJECT_SCHEMA,'snapshot':source})
    original=save('old-left.p6fold',left)
    original_bytes=original.read_bytes()
    # One confirmed old left-cover output is kept in place during the CHECK.
    receipt=api.inspect_wire_pull_saved_export(original)
    assert receipt.manufacturing_blocker is None
    previous=api.save_wire_pull_saved_project_dxf(original,tmp_path/'output',
        expected_source_sha256=receipt.source_sha256)
    files_before={key:open(path,'rb').read() for key,path in previous.items()}
    args={'expected_snapshot':left,'identity':('box_body','left'),
          'positions':(('A',45,105),('B',193,311))}
    on, view=api.configure_wire_pull_left_cover_seal_pairs_check(left,enabled=True,**args)
    assert len(view.pairs)==2
    path=save('left-seals-on.p6fold',on)
    saved=read_project(path)['snapshot']
    assert saved==on
    witness=api.inspect_wire_pull_saved_export(path,expected_snapshot=saved)
    assert witness.manufacturing_blocker is None
    import ezdxf
    output=api.save_wire_pull_saved_project_dxf(path,tmp_path/'enabled-export',
        expected_source_sha256=witness.source_sha256)
    assert output.keys()==previous.keys()
    from collections import Counter
    for key in output:
        before=ezdxf.readfile(previous[key])
        after=ezdxf.readfile(output[key])
        assert after.header['$INSUNITS']==4 and not after.audit().errors
        def circles(doc,r):
            return Counter(tuple(e.dxf.center)[:2] for e in doc.modelspace().query('CIRCLE')
                           if e.dxf.layer=='CUTTING' and float(e.dxf.radius)==r)
        if key in ('box_body','left_flat_cover'):
            radius=6.5 if key=='box_body' else 8
            old,new=circles(before,radius),circles(after,radius)
            assert not old-new and sum((new-old).values())==2
        else:
            assert [e.dxftype() for e in before.modelspace()]==[e.dxftype() for e in after.modelspace()]
    assert {key:open(path,'rb').read() for key,path in previous.items()}==files_before
    assert original.read_bytes()==original_bytes
    off, inactive=api.configure_wire_pull_left_cover_seal_pairs_check(saved,
        expected_snapshot=saved,identity=('box_body','left'),enabled=False)
    assert not inactive.pairs
    off_path=save('left-seals-off.p6fold',off)
    off=read_project(off_path)['snapshot']
    off_receipt=api.inspect_wire_pull_saved_export(off_path,expected_snapshot=off)
    assert off_receipt.manufacturing_blocker is None
    restored=api.save_wire_pull_saved_project_dxf(off_path,tmp_path/'disabled-export',
        expected_source_sha256=off_receipt.source_sha256)
    assert restored.keys()==previous.keys()
    import ezdxf
    for key in restored:
        old_doc=ezdxf.readfile(previous[key])
        new_doc=ezdxf.readfile(restored[key])
        assert new_doc.header['$INSUNITS']==4 and not new_doc.audit().errors
        def geometry(doc):
            return [(e.dxftype(), e.dxf.layer, tuple(e.get_points()) if e.dxftype()=='LWPOLYLINE'
                     else (tuple(e.dxf.center),e.dxf.radius) if e.dxftype()=='CIRCLE'
                     else (tuple(e.dxf.start),tuple(e.dxf.end)) if e.dxftype()=='LINE'
                     else e.dxftype()) for e in doc.modelspace()]
        assert geometry(new_doc)==geometry(old_doc)
    assert {key:open(path,'rb').read() for key,path in previous.items()}==files_before
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_left_cover_seal_pairs_check(off,expected_snapshot=on)
    assert api.withdraw_wire_pull_left_cover_seal_pairs_check(off,expected_snapshot=off)==left
    on_again,active=api.configure_wire_pull_left_cover_seal_pairs_check(off,
        expected_snapshot=off,identity=('box_body','left'),enabled=True)
    assert on_again==on and active.pairs==view.pairs
    corrupt=deepcopy(saved)
    corrupt['wire_pull_standard']['left_flat_cover_seal_check']['positions'][0][1]+=1
    with pytest.raises(ValueError,match='RECORD_CHANGED'):
        save('corrupt.p6fold',corrupt)
    assert original.read_bytes()==original_bytes


@pytest.mark.parametrize('formal',[True,False],ids=['formal-slot','check-circle'])
def test_disabled_left_seals_preserve_original_v9_manufacturing_decision(tmp_path,formal):
    import ezdxf
    spec=WirePullBoxSpec(637,411,223,3)
    bare=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    left=api.edit_wire_pull_left_flat_cover_source(bare,enabled=True,cover_thickness_mm=3)

    def save(name,snapshot):
        return write_project(tmp_path/name,{'schema':PROJECT_SCHEMA,'snapshot':snapshot})

    cover_path=save('flat.p6fold',left)
    receipt=api.inspect_wire_pull_saved_export(cover_path)
    host=CircleFeature(5.3,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(142.5,145.5))
    cover=(api.build_wire_pull_left_pair_cover_slot_feature(
        u=98.5,v=144.5,width_mm=9,length_mm=13,rotation_deg=0) if formal
        else CircleFeature(5.3,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(98.5,144.5)))
    fixed=api.confirm_wire_pull_left_fixed_pair_source(cover_path,
        expected_source_sha256=receipt.source_sha256,identity=('box_body','left'),
        group_id='kept-fixed',axis=(-1,0,0),host_feature=host,cover_feature=cover)
    fixed_path=save('fixed.p6fold',fixed)
    fixed_source=read_project(fixed_path)['snapshot']
    fixed_bytes=fixed_path.read_bytes()
    fixed_receipt=api.inspect_wire_pull_saved_export(fixed_path,expected_snapshot=fixed_source)
    off,check=api.configure_wire_pull_left_cover_seal_pairs_check(fixed_source,
        expected_snapshot=fixed_source,identity=('box_body','left'),enabled=False,
        positions=(('A',45,105),('B',193,311)))
    assert not check.pairs
    off_path=save('off.p6fold',off)
    saved=read_project(off_path)['snapshot']
    actual=api.inspect_wire_pull_saved_export(off_path,expected_snapshot=saved)
    assert actual.part_keys==fixed_receipt.part_keys
    assert actual.manufacturing_blocker==fixed_receipt.manufacturing_blocker
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.inspect_wire_pull_saved_export(off_path,expected_snapshot=fixed_source)
    assert api.withdraw_wire_pull_left_cover_seal_pairs_check(saved,expected_snapshot=saved)==fixed_source
    if formal:
        assert actual.manufacturing_blocker is None
        new=api.save_wire_pull_saved_project_dxf(off_path,tmp_path/'new',
            expected_source_sha256=actual.source_sha256)
        old=api.save_wire_pull_saved_project_dxf(fixed_path,tmp_path/'old',
            expected_source_sha256=fixed_receipt.source_sha256)
        for key in ('box_body','left_flat_cover'):
            after,before=ezdxf.readfile(new[key]),ezdxf.readfile(old[key])
            assert after.header['$INSUNITS']==4 and not after.audit().errors
            # Compare all material shapes, including the established slot.
            assert [e.dxftype() for e in after.modelspace()]==[e.dxftype() for e in before.modelspace()]
            for left,right in zip(after.modelspace(),before.modelspace()):
                assert left.dxfattribs(drop={'handle','owner'})==right.dxfattribs(drop={'handle','owner'})
                if left.dxftype()=='LWPOLYLINE':
                    assert tuple(left.get_points())==tuple(right.get_points())
    else:
        assert actual.manufacturing_blocker=='WIRE_PULL_LEFT_PAIR_CHECK_ONLY'
        with pytest.raises(ValueError,match='WIRE_PULL_LEFT_PAIR_CHECK_ONLY'):
            api.save_wire_pull_saved_project_dxf(off_path,tmp_path/'invalid',
                expected_source_sha256=actual.source_sha256)
        assert not (tmp_path/'invalid').exists()
        on,_=api.configure_wire_pull_left_cover_seal_pairs_check(saved,
            expected_snapshot=saved,identity=('box_body','left'),enabled=True)
        on_path=save('on-never-qualified.p6fold',on)
        blocked=api.inspect_wire_pull_saved_export(on_path,expected_snapshot=on)
        assert blocked.manufacturing_blocker=='WIRE_PULL_LEFT_PAIR_CHECK_ONLY'
        with pytest.raises(ValueError,match='WIRE_PULL_LEFT_PAIR_CHECK_ONLY'):
            api.save_wire_pull_saved_project_dxf(on_path,tmp_path/'still-invalid',
                expected_source_sha256=blocked.source_sha256)
        assert not (tmp_path/'still-invalid').exists()
    assert fixed_path.read_bytes()==fixed_bytes


def test_default_left_seals_use_saved_retained_rail_and_common_explicit_owner(tmp_path):
    identity = ('box_body','left')
    spec = WirePullBoxSpec(637,411,223,3)
    def saved_source(name, bounds):
        proposal = api.propose_wire_pull_holes(spec)
        if bounds is not None:
            proposal = api.set_wire_pull_left_opening(proposal, flat_bounds=bounds)
        bare = api.build_wire_pull_project_snapshot(spec, proposal)
        left = api.edit_wire_pull_left_flat_cover_source(bare,enabled=True,cover_thickness_mm=spec.thickness)
        path = write_project(tmp_path/name, {'schema': PROJECT_SCHEMA,'snapshot':left})
        return path,read_project(path)['snapshot']

    path,source = saved_source('default-rim.p6fold',(80.,100.,185.,290.))
    original = path.read_bytes()
    preview = api.preview_wire_pull_left_cover_default_seal_pairs
    args = {'expected_snapshot': source,'identity':identity}
    normal = preview(source, **args)
    assert normal.rail_offset_mm == 100.
    assert normal.rail_centerlines_u == (52.5,212.)
    assert normal.rail_corner_ends_v == (50.5,350.)
    assert [row[1:] for row in normal.positions] == [(52.5,250.),(212.,150.5)]
    assert [(p.host_feature.diameter,p.cover_feature.diameter) for p in normal.check.pairs] == [(13.,16.),(13.,16.)]
    assert all(p.host_world[1:]==p.cover_world[1:] for p in normal.check.pairs)
    alternate = preview(source, **args, rail_offset_mm=105., opposite_diagonal=True)
    assert [row[1:] for row in alternate.positions] == [(52.5,155.5),(212.,245.)]
    assert [row[0] for row in normal.positions] == [row[0] for row in alternate.positions]
    manual, check = api.configure_wire_pull_left_cover_seal_pairs_check(source,
        **args, enabled=True, positions=alternate.positions)
    assert check == alternate.check
    saved = write_project(tmp_path/'explicit-receipt.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':manual})
    assert read_project(saved)['snapshot'] == manual
    assert path.read_bytes() == original

    for updates, code in (
        ({'expected_snapshot':{}},'SOURCE_CHANGED'),
        ({'identity':('box_body','right')},'FACE_REQUIRED'),
        ({'rail_offset_mm':True},'OFFSET_INVALID'),
        ({'rail_offset_mm':float('nan')},'OFFSET_INVALID'),
        ({'rail_offset_mm':300.},'OFFSET_EXCEEDS_SPAN'),
        ({'opposite_diagonal':'true'},'DIAGONAL_INVALID'),
    ):
        with pytest.raises(ValueError,match=code):
            preview(source,**(args|updates))
    for filename,bounds,code in (
        ('solid.p6fold',None,'RETAINED_RIM_REQUIRED'),
        ('narrow.p6fold',(34.,100.,185.,290.),'MATERIAL_OR_MARKING_CONFLICT'),
    ):
        failed_path,failed_source = saved_source(filename,bounds)
        failed_bytes = failed_path.read_bytes()
        with pytest.raises(ValueError,match=code):
            preview(failed_source,expected_snapshot=failed_source,identity=identity)
        assert failed_path.read_bytes() == failed_bytes


def test_saved_left_default_seals_replay_recipe_not_only_valid_explicit_centers(tmp_path):
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest

    spec=WirePullBoxSpec(637,411,223,3)
    p=api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec),
                                    flat_bounds=(80.,100.,185.,290.))
    base=api.edit_wire_pull_left_flat_cover_source(api.build_wire_pull_project_snapshot(spec,p),
                                                  enabled=True,cover_thickness_mm=3.)
    args=dict(expected_snapshot=base,identity=('box_body','left'))
    active,_=api.configure_wire_pull_left_cover_default_seal_pairs(base,**args,enabled=True,
        rail_offset_mm=105.,opposite_diagonal=True)
    f=write_project(tmp_path/'auto.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':active})
    original=f.read_bytes()
    assert read_project(f)['snapshot']==active
    malformed=deepcopy(active)
    row=malformed['wire_pull_standard']['left_flat_cover_seal_check']
    row['positions'][0][2]+=1.
    row['record_sha256']=_digest({k:v for k,v in row.items() if k!='record_sha256'})
    with pytest.raises(ValueError,match='WIRE_PULL_LEFT_SEAL_DEFAULT_SOURCE_CHANGED'):
        write_project(f,{'schema':PROJECT_SCHEMA,'snapshot':malformed})
    assert f.read_bytes()==original


@pytest.mark.parametrize('side', ['left', 'right'])
def test_saved_side_seal_defaults_keep_placement_and_export(tmp_path, side):
    from ezdxf.lldxf.tagwriter import TagCollector
    import ezdxf
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from test_issue3508_right_cover_seal_pairs import _right_source
    if side == 'left':
        spec = WirePullBoxSpec(637,411,223,3)
        bare = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
        base = api.edit_wire_pull_left_flat_cover_source(bare, enabled=True, cover_thickness_mm=3)
        active, _ = api.configure_wire_pull_left_cover_seal_pairs_check(
            base, expected_snapshot=base, identity=('box_body',side), enabled=True,
            positions=(('A',45,105),('B',193,311)))
        toggle = api.configure_wire_pull_left_cover_seal_pairs_check
    else:
        base = _right_source()
        active, _ = api.configure_wire_pull_right_cover_default_seal_pairs(
            base, expected_snapshot=base, identity=('box_body',side), enabled=True,
            rail_offset_mm=105., opposite_diagonal=True)
        toggle = api.configure_wire_pull_right_cover_seal_pairs_check
    key = side+'_flat_cover_seal_check'
    def save(name, source):
        path = write_project(tmp_path/(name+'.p6fold'), {'schema':PROJECT_SCHEMA,'snapshot':source})
        assert read_project(path)['snapshot'] == source
        return path
    def output(path, source, folder):
        receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=source)
        assert receipt.manufacturing_blocker is None
        paths = api.save_wire_pull_saved_project_dxf(path,tmp_path/folder,expected_source_sha256=receipt.source_sha256)
        out = {}
        for part,file in paths.items():
            doc=ezdxf.readfile(file)
            assert doc.units==4 and not doc.audit().errors
            out[part]=doc
        return out
    path = save('old',active)
    data = path.read_bytes()
    source = read_project(path)['snapshot']
    defaults = dict(source['wire_pull_standard']['options']['defaults'],anchor_near=110.)
    faces = (('lid','outer'),)
    proposal, candidate = api.propose_wire_pull_hole_defaults(
        source,expected_snapshot=source,defaults=defaults,anchor_faces=faces)
    oldrow,newrow=source['wire_pull_standard'][key],candidate['wire_pull_standard'][key]
    assert {k:v for k,v in oldrow.items() if k not in ('base_sha256','record_sha256')} == {
        k:v for k,v in newrow.items() if k not in ('base_sha256','record_sha256')}
    assert oldrow['base_sha256'] != newrow['base_sha256']
    assert len([m for m in proposal.members if m.kind=='anchor' and m.part_key=='lid'])==4
    target=save('new',candidate)
    old,new=output(path,source,'old'),output(target,candidate,'new')
    assert old.keys()==new.keys()
    def tags(doc, exclude_anchors):
        return sorted(repr([(t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)])
                      for e in doc.modelspace() if not (exclude_anchors and e.dxftype()=='CIRCLE'
                          and e.dxf.layer=='CUTTING' and e.dxf.radius==8.))
    for part in old:
        assert tags(old[part],part in ('box_body','lid'))==tags(new[part],part in ('box_body','lid'))
    # The cover seal circles and all non-anchor geometry remain unchanged;
    # the four Ø16 anchor holes move from body to lid by the same Engine rule.
    def anchors(doc):
        return sum(e.dxf.layer=='CUTTING' and e.dxf.radius==8. for e in doc.modelspace().query('CIRCLE'))
    assert anchors(old['box_body'])-anchors(new['box_body'])==4
    assert anchors(new['lid'])-anchors(old['lid'])==4
    off,_=toggle(source,expected_snapshot=source,identity=('box_body',side),enabled=False)
    _,edited_off=api.propose_wire_pull_hole_defaults(off,expected_snapshot=off,defaults=defaults,anchor_faces=faces)
    off_path=save('disabled',edited_off)
    offrow=edited_off['wire_pull_standard'][key]
    assert not offrow['enabled'] and offrow['positions']==oldrow['positions']
    assert offrow.get('default_placement')==oldrow.get('default_placement')
    assert api.inspect_wire_pull_saved_export(off_path,expected_snapshot=edited_off).manufacturing_blocker is None
    corrupted=deepcopy(source)
    row=corrupted['wire_pull_standard'][key]
    row['cover_id']='wrong'
    row['record_sha256']=_digest({k:v for k,v in row.items() if k!='record_sha256'})
    with pytest.raises(ValueError,match='PROJECT_RECORD_CHANGED'):
        api.propose_wire_pull_hole_defaults(corrupted,expected_snapshot=corrupted,defaults=defaults)
    assert path.read_bytes()==data
