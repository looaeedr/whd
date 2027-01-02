from pathlib import Path
from hashlib import sha256
import pytest
import ezdxf
from phase6_project_file import read_project, write_project, PROJECT_SCHEMA
from ae_engine import manufacturing_api as api


def test_saved_rear_left_public_writer_reopen_and_drift(tmp_path):
    fixture=Path(__file__).parent/'fixtures'/'issue3508_wire_pull_rear_fixed_pairs_v3.p6fold'
    v3=read_project(fixture)['snapshot']
    v7=api.edit_wire_pull_left_flat_cover_source(v3,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':v7})
    assert read_project(path)['snapshot']==v7
    receipt=api.inspect_wire_pull_saved_export(path,expected_snapshot=v7)
    assert receipt.manufacturing_blocker is None
    out=tmp_path/'out';out.mkdir()
    written=api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    assert set(written)==set(receipt.part_keys)
    docs={}
    for key,name in written.items():
        doc=ezdxf.readfile(name)
        docs[key]=doc
        assert doc.header['$INSUNITS']==4
        assert not doc.audit().errors
        assert list(doc.modelspace())
    rear=[e for e in docs['rear_flat_cover'].modelspace() if e.dxf.layer=='CUTTING']
    assert all(e.dxftype()=='LWPOLYLINE' and e.closed for e in rear)
    sizes=[]
    for e in rear:
        xs,ys=zip(*e.get_points('xy'))
        sizes.append(tuple(sorted((max(xs)-min(xs),max(ys)-min(ys)))))
    for actual,expected in zip(sorted(sizes),[(9,13)]*4+[(409,635)]):
        assert actual==pytest.approx(expected)
    assert len(sizes)==5
    holes=[e for e in docs['box_body'].modelspace() if e.dxftype()=='CIRCLE'
           and e.dxf.layer=='CUTTING' and abs(e.dxf.radius-2.65)<1e-6]
    assert len(holes)>=4
    old={p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256='0'*64)
    assert {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}==old
    import json
    from copy import deepcopy
    original=json.loads(path.read_text(encoding='utf-8'))
    for corruption in ('wrong_joint','foreign_part'):
        payload=deepcopy(original)
        standard=payload['snapshot']['wire_pull_standard']
        if corruption=='wrong_joint':
            standard['rear_fixed_holes']['joint_id']='wrong'
        else:
            foreign=deepcopy(standard['identity']['parts'][-1]);foreign[0]='foreign_attachment'
            standard['identity']['parts'].append(foreign)
        path.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        digest=sha256(path.read_bytes()).hexdigest()
        with pytest.raises(ValueError): api.inspect_wire_pull_saved_export(path)
        with pytest.raises(ValueError):
            api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=digest,overwrite=True)
        assert {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}==old


def test_wrong_runtime_left_joint_refused_before_publication(tmp_path, monkeypatch):
    from dataclasses import replace
    from ae_engine.cabinet_types import wire_pull_saved_export as export
    fixture=Path(__file__).parent/'fixtures'/'issue3508_wire_pull_rear_fixed_pairs_v3.p6fold'
    v3=read_project(fixture)['snapshot']
    v7=api.edit_wire_pull_left_flat_cover_source(v3,enabled=True,cover_thickness_mm=4)
    path=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':v7})
    receipt=api.inspect_wire_pull_saved_export(path,expected_snapshot=v7)
    assert receipt.manufacturing_blocker is None
    out=tmp_path/'out';out.mkdir()
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    def fingerprint():
        return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in out.iterdir()}
    before=fingerprint()
    restore=export._restore_project
    def bad_restore(*args,**kwargs):
        proposal,renders,geometry,fixed=restore(*args,**kwargs)
        joint=geometry.joints[-1]
        assert joint.subject_part=='left_flat_cover' and joint.target_region=='left'
        return proposal,renders,replace(geometry,joints=(*geometry.joints[:-1],replace(joint,target_region='right'))),fixed
    monkeypatch.setattr(export,'_restore_project',bad_restore)
    assert api.inspect_wire_pull_saved_export(path,expected_snapshot=v7).manufacturing_blocker=='WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED'
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_PHYSICAL_IDENTITY_CHANGED'):
        api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256,overwrite=True)
    assert fingerprint()==before


def test_saved_rear_left_hole_defaults_replay_existing_pair_and_overlay(tmp_path):
    from copy import deepcopy
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    fixture=Path(__file__).parent/'fixtures'/'issue3508_wire_pull_rear_fixed_pairs_v3.p6fold'
    base=read_project(fixture)['snapshot']
    source=api.edit_wire_pull_left_flat_cover_source(base,enabled=True,cover_thickness_mm=4)
    def save(name,snapshot):
        p=write_project(tmp_path/(name+'.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':snapshot})
        assert read_project(p)['snapshot']==snapshot
        return p
    path=save('original',source)
    data=path.read_bytes()
    saved=read_project(path)['snapshot']
    defaults=dict(saved['wire_pull_standard']['options']['defaults'],anchor_near=110.)
    faces=(('lid','outer'),)
    proposal,candidate=api.propose_wire_pull_hole_defaults(saved,expected_snapshot=saved,
        defaults=defaults,anchor_faces=faces)
    _,edited_base=api.propose_wire_pull_hole_defaults(base,expected_snapshot=base,
        defaults=defaults,anchor_faces=faces)
    expected=api.edit_wire_pull_left_flat_cover_source(edited_base,enabled=True,cover_thickness_mm=4)
    assert candidate==expected and candidate['wire_pull_standard']['version']==7
    assert proposal==api.restore_wire_pull_project_snapshot(candidate)[0]
    assert api.edit_wire_pull_left_flat_cover_source(candidate,enabled=False)==edited_base
    row=candidate['wire_pull_standard']; prior=saved['wire_pull_standard']
    for key in ('rear_fixed_holes','left_flat_cover','rear_flat_cover','manual','spec'):
        assert row[key]==prior[key]
    assert len([m for m in proposal.members if m.kind=='anchor' and m.part_key=='lid'])==4
    target=save('edited',candidate)
    def output(p,snapshot,folder):
        r=api.inspect_wire_pull_saved_export(p,expected_snapshot=snapshot)
        assert r.manufacturing_blocker is None and len(r.part_keys)==6
        paths=api.save_wire_pull_saved_project_dxf(p,tmp_path/folder,expected_source_sha256=r.source_sha256)
        result={}
        for part,file in paths.items():
            doc=ezdxf.readfile(file);assert doc.units==4 and not doc.audit().errors
            result[part]=doc
        return result
    old,new=output(path,saved,'old'),output(target,candidate,'new')
    assert old.keys()==new.keys()
    def tags(doc,skip):
        return Counter(repr([(t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)])
            for e in doc.modelspace() if not (skip and e.dxftype()=='CIRCLE' and e.dxf.layer=='CUTTING' and e.dxf.radius==8.))
    for part in old:
        assert tags(old[part],part in ('box_body','lid'))==tags(new[part],part in ('box_body','lid'))
    def anchors(doc):
        return sum(e.dxf.layer=='CUTTING' and e.dxf.radius==8. for e in doc.modelspace().query('CIRCLE'))
    assert anchors(old['box_body'])-anchors(new['box_body'])==4
    assert anchors(new['lid'])-anchors(old['lid'])==4
    bad=deepcopy(saved);bad['wire_pull_standard']['rear_fixed_holes']['joint_id']='wrong'
    with pytest.raises(ValueError):
        api.propose_wire_pull_hole_defaults(bad,expected_snapshot=bad,defaults=defaults)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(saved,expected_snapshot=candidate,defaults=defaults)
    assert path.read_bytes()==data
