"""Real saved L source, atomic composed export and compatibility boundaries."""
from copy import deepcopy
from hashlib import sha256
import json
import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types import wire_pull_l_formal_project as owner
from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
from ae_engine.manufacturing_render_data import material_polygon_from_final_scene
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_l_primary_main import _base
from tests.test_issue3509_mixed_formal_source import _rows


def test_right_saved_export_and_fail_closed(tmp_path):
    u=_base(); strips,body=_rows()
    l,view=api.confirm_wire_pull_operator_l_primary_check(u,expected_snapshot=u,side='right',seat_mm=48.,leg_mm=12.)
    lp=write_project(tmp_path/'l.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':l}); raw=lp.read_bytes()
    l=read_project(lp)['snapshot']
    with pytest.raises(ValueError,match='CONFIRMATION_REQUIRED'):
        api.confirm_wire_pull_left_mixed_l_manufacturing_source(l,expected_snapshot=l,body_screw_rows=body,manufacturing_confirmed=False)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.confirm_wire_pull_left_mixed_l_manufacturing_source(l,expected_snapshot=u,body_screw_rows=body,manufacturing_confirmed=True)
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(lp)
    v=api.confirm_wire_pull_left_mixed_l_manufacturing_source(l,expected_snapshot=l,body_screw_rows=body,manufacturing_confirmed=True)
    path=write_project(tmp_path/'formal.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':v}); assert read_project(path)['snapshot']==v
    dedicated = api.project_wire_pull_left_mixed_l_manufacturing_workspace(v)[1]
    common = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=read_project(path)['snapshot']))
    assert common == dedicated and not common.diagnostics.warnings
    with pytest.raises(ValueError, match='WIRE_PULL_MIXED_L_PRIMARY_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=l))
    float_alias = deepcopy(v); float_alias['wire_pull_standard']['version'] = 31.0
    with pytest.raises(ValueError, match='WIRE_PULL_PROJECT_VERSION_UNSUPPORTED'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=float_alias))
    bad=deepcopy(v); rec=bad['wire_pull_standard'][owner.RECORD]; rec['body_screw_rows'][0]['strip_id']='wrong'; rec['record_sha256']=_digest({k:x for k,x in rec.items() if k!='record_sha256'})
    with pytest.raises(ValueError): write_project(tmp_path/'bad.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':bad})
    bad=deepcopy(v); rec=bad['wire_pull_standard'][owner.RECORD]; rec['physical_sha256']='0'*64; rec['record_sha256']=_digest({k:x for k,x in rec.items() if k!='record_sha256'})
    with pytest.raises(ValueError,match='PHYSICAL_CHANGED'): write_project(tmp_path/'bad2.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':bad})
    with pytest.raises(ValueError, match='WIRE_PULL_MIXED_L_FORMAL_PHYSICAL_CHANGED'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=bad))
    _, renders, physical, rows=owner.saved_export_rows(v)
    assert len(renders)==11 and [k for k,_ in renders]==[p.part_key for p in physical.parts]
    for (key,render), part, row in zip(renders,physical.parts,rows,strict=True):
        assert row[0]==key and row[2] is render is part.render_data
        assert render.material.equals(material_polygon_from_final_scene(render.scene)) and part.world_triangles
    digest=sha256(path.read_bytes()).hexdigest(); target=tmp_path/'right.dxf'
    receipt=api.save_wire_pull_saved_project_composed_dxf(path,target,expected_source_sha256=digest)
    doc=ezdxf.readfile(target); assert doc.units==4 and not doc.audit().errors
    assert {s.physical_id for s in receipt.sheets}=={p.part_key for p in physical.parts}
    old=target.read_bytes(),target.stat().st_mtime_ns
    calls=[]
    def drift():
        calls.append(1)
        if len(calls)==2: path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_composed_dxf(path,target,expected_source_sha256=digest,overwrite=True,pre_commit_guard=drift)
    assert len(calls)>=2 and (target.read_bytes(),target.stat().st_mtime_ns)==old and lp.read_bytes()==raw
    print('right 11 panels, audit 0, guard calls',len(calls),'old output preserved')


@pytest.mark.parametrize('flat',[False,True],ids=['l','flat'])
def test_saved_mixed_primary_defaults_preserve_existing_confirmation(tmp_path, flat):
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    u=_base(); _,body=_rows()
    base=api.withdraw_wire_pull_left_mixed_u_strip_project_check(u,expected_snapshot=u)
    if flat:
        check=lambda src: api.confirm_wire_pull_left_mixed_flat_primary_check(
            src,expected_snapshot=src,identity=('box_body','left'),seat_mm=50.)[0]
        confirm=api.confirm_wire_pull_left_mixed_flat_manufacturing_source
        workspace=api.project_wire_pull_left_mixed_flat_manufacturing_workspace
        record='left_mixed_flat_primary_formal'
        check_record='left_mixed_flat_primary_check'
    else:
        check=lambda src: api.confirm_wire_pull_operator_l_primary_check(
            src,expected_snapshot=src,side='right',seat_mm=48.,leg_mm=12.)[0]
        confirm=api.confirm_wire_pull_left_mixed_l_manufacturing_source
        workspace=api.project_wire_pull_left_mixed_l_manufacturing_workspace
        record='left_mixed_l_primary_formal'
        check_record='left_mixed_l_primary_check'
    checked=check(u)
    formal=confirm(checked,expected_snapshot=checked,body_screw_rows=body,manufacturing_confirmed=True)
    path=write_project(tmp_path/'old.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':formal})
    frozen=path.read_bytes(),path.stat().st_mtime_ns
    source=read_project(path)['snapshot']
    defaults=dict(source['wire_pull_standard']['options']['defaults'],anchor_near=110.)
    faces=(('lid','outer'),)
    proposal,candidate=api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,defaults=defaults,anchor_faces=faces)
    _,edited_base=api.propose_wire_pull_hole_defaults(base,expected_snapshot=base,defaults=defaults,anchor_faces=faces)
    new_u,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(edited_base,expected_snapshot=edited_base,
        identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,screw_rows=_rows()[0])
    new_check=check(new_u)
    expected=confirm(new_check,expected_snapshot=new_check,body_screw_rows=body,manufacturing_confirmed=True)
    assert candidate==expected
    assert len([m for m in proposal.members if m.kind=='anchor' and m.part_key=='lid'])==4
    _,prev,_,prev_dims,prev_profile=workspace(source)
    _,current,_,dims,profile=workspace(candidate)
    assert dims==prev_dims and profile==prev_profile and current.geometry.joints==prev.geometry.joints
    assert current.geometry.parts[4:]==prev.geometry.parts[4:]
    target=write_project(tmp_path/'new.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    assert read_project(target)['snapshot']==candidate
    docs=[]
    for p,name in ((path,'old.dxf'),(target,'new.dxf')):
        receipt=api.inspect_wire_pull_saved_export(p)
        assert receipt.manufacturing_blocker is None and receipt.composed_output and len(receipt.part_keys)==11
        dest=tmp_path/name
        api.save_wire_pull_saved_project_composed_dxf(p,dest,expected_source_sha256=receipt.source_sha256)
        doc=ezdxf.readfile(dest);assert doc.units==4 and not doc.audit().errors
        docs.append(doc)
    def tags(doc):
        return Counter(repr([(t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)])
            for e in doc.modelspace() if not(e.dxftype()=='CIRCLE' and e.dxf.layer=='CUTTING' and e.dxf.radius==8.))
    assert tags(docs[0])==tags(docs[1])
    check_path=write_project(tmp_path/'check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':new_check})
    output=tmp_path/'new.dxf';out_stamp=output.read_bytes(),output.stat().st_mtime_ns
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(check_path,output,overwrite=True,expected_source_sha256=sha256(check_path.read_bytes()).hexdigest())
    assert (output.read_bytes(),output.stat().st_mtime_ns)==out_stamp
    for key in (record,check_record):
        bad=deepcopy(source);bad['wire_pull_standard'][key]['record_sha256']='0'*64
        with pytest.raises(ValueError,match='SOURCE_CHANGED'):
            api.propose_wire_pull_hole_defaults(bad,expected_snapshot=bad,defaults=defaults)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(source,expected_snapshot=candidate,defaults=defaults)
    assert (path.read_bytes(),path.stat().st_mtime_ns)==frozen
