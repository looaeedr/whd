from collections import Counter
from copy import deepcopy
from hashlib import sha256
import pytest
import ezdxf
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA,read_project,write_project
from tests.test_issue3508_opposed_right_seal_check import _both, _checked_both


def test_confirmed_opposed_right_seal_composed(tmp_path):
    base=_both()
    check=_checked_both()
    old=write_project(tmp_path/'check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':check})
    check=read_project(old)['snapshot']; old_sha=sha256(old.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(old,tmp_path/'out.dxf',expected_source_sha256=old_sha)
    confirm = api.confirm_wire_pull_opposed_right_seal_manufacturing_source
    for face, consent, code in (
        (('box_body', 'left'), True, 'FACE_REQUIRED'),
        (('box_body', 'right'), 1, 'CONFIRMATION_REQUIRED'),
    ):
        with pytest.raises(ValueError, match=code):
            confirm(check, expected_snapshot=check, identity=face, manufacturing_confirmed=consent)
    approved = dict(expected_snapshot=check, identity=('box_body','right'), manufacturing_confirmed=True)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        confirm(check, **(approved | {'expected_snapshot': base}))
    confirmed = confirm(check, **approved)
    path=write_project(tmp_path/'confirmed.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':confirmed})
    saved=read_project(path)['snapshot']; assert saved==confirmed
    receipt=api.inspect_wire_pull_saved_export(path,expected_snapshot=saved)
    assert receipt.composed_output and receipt.manufacturing_blocker is None and len(receipt.part_keys)==6
    _, dedicated, _, _ = api.project_wire_pull_opposed_right_seal_manufacturing_workspace(saved)
    common = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=saved),
    )
    assert common.geometry == dedicated.geometry
    assert common.diagnostics.warnings == dedicated.diagnostics.warnings == ()
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=check),
        )
    output = tmp_path/'out.dxf'
    api.save_wire_pull_saved_project_composed_dxf(path, output, expected_source_sha256=receipt.source_sha256)
    doc = ezdxf.readfile(output)
    assert doc.units == 4 and not doc.audit().has_errors
    assert list(tmp_path.glob('*.dxf')) == [output]
    assert {'left_flat_cover', 'right_flat_cover'} <= {item.plain_text() for item in doc.modelspace().query('MTEXT')}
    seal_diameters = Counter(round(circle.dxf.radius * 2., 4)
                             for circle in doc.modelspace().query('CIRCLE')
                             if circle.dxf.layer == 'CUTTING')
    assert seal_diameters[13.] >= 2 and seal_diameters[16.] >= 2
    path_state = (path.read_bytes(), path.stat().st_mtime_ns)
    output_state = (output.read_bytes(), output.stat().st_mtime_ns)
    with pytest.raises(ValueError, match='SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_composed_dxf(path, output, expected_source_sha256=old_sha, overwrite=True)
    forged = deepcopy(saved)
    forged['wire_pull_standard']['version'] = 29.0
    with pytest.raises(ValueError, match='PROJECT_REQUIRED'):
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': forged})
    with pytest.raises(ValueError, match='PROJECT_REQUIRED'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=forged),
        )
    assert (path.read_bytes(), path.stat().st_mtime_ns) == path_state
    assert (output.read_bytes(), output.stat().st_mtime_ns) == output_state
    assert sha256(old.read_bytes()).hexdigest() == old_sha
    assert api.withdraw_wire_pull_opposed_right_seal_manufacturing_source(
        saved, expected_snapshot=saved) == check


def test_opposed_seal_hole_defaults_keep_existing_check_and_formal_scope(tmp_path):
    from ae_engine.cabinet_types import wire_pull_opposed_right_seal_project as owner
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from ezdxf.lldxf.tagwriter import TagCollector
    def save(name, source):
        p=write_project(tmp_path/(name+'.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':source})
        assert read_project(p)['snapshot']==source
        return p
    def fingerprint(p):
        return p.read_bytes(), p.stat().st_mtime_ns
    check=_checked_both()
    cp=save('check',check)
    cp_state=fingerprint(cp)
    defaults=dict(check['wire_pull_standard']['options']['defaults'],anchor_near=110.)
    faces=(('lid','outer'),)
    def edit(source):
        return api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,defaults=defaults,anchor_faces=faces)
    _, edited=edit(read_project(cp)['snapshot'])
    ec=save('edited-check',edited)
    _, oldrow, prior=owner.validate(check)
    _, newrow, after=owner.validate(edited)
    assert {k:v for k,v in oldrow.items() if k not in ('base_sha256','record_sha256')} == {
        k:v for k,v in newrow.items() if k not in ('base_sha256','record_sha256')}
    assert after.check.pairs==prior.check.pairs and after.check.geometry.joints==prior.check.geometry.joints
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(ec,tmp_path/'never.dxf',
            expected_source_sha256=sha256(ec.read_bytes()).hexdigest())
    assert not (tmp_path/'never.dxf').exists()
    off=api.configure_wire_pull_opposed_right_seal_check(check,expected_snapshot=check,
        identity=('box_body','right'),enabled=False)
    _, edited_off=edit(off)
    disabled=save('edited-disabled',edited_off)
    disabled_source=read_project(disabled)['snapshot']
    assert not disabled_source['wire_pull_standard'][owner.RECORD]['enabled']
    assert disabled_source['wire_pull_standard'][owner.RECORD]['positions']==oldrow['positions']
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(disabled,tmp_path/'never-disabled.dxf',
            expected_source_sha256=sha256(disabled.read_bytes()).hexdigest())
    assert not (tmp_path/'never-disabled.dxf').exists()
    original=api.confirm_wire_pull_opposed_right_seal_manufacturing_source(check,
        expected_snapshot=check,identity=('box_body','right'),manufacturing_confirmed=True)
    op=save('original-formal',original); op_state=fingerprint(op)
    proposal, candidate=edit(read_project(op)['snapshot'])
    assert candidate['wire_pull_standard']['version']==29
    assert api.withdraw_wire_pull_opposed_right_seal_manufacturing_source(candidate,
        expected_snapshot=candidate)==edited
    assert len([m for m in proposal.members if m.kind=='anchor' and m.part_key=='lid'])==4
    np=save('edited-formal',candidate)
    def output(p,snapshot,name):
        receipt=api.inspect_wire_pull_saved_export(p,expected_snapshot=snapshot)
        assert receipt.composed_output and receipt.manufacturing_blocker is None and len(receipt.part_keys)==6
        target=tmp_path/(name+'.dxf')
        api.save_wire_pull_saved_project_composed_dxf(p,target,expected_source_sha256=receipt.source_sha256)
        doc=ezdxf.readfile(target)
        assert doc.units==4 and not doc.audit().has_errors
        return target,doc
    old, olddoc=output(op,original,'before')
    new, newdoc=output(np,candidate,'after')
    old_state=fingerprint(old)
    def tags(doc):
        return Counter(repr([(t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)])
            for e in doc.modelspace() if not (e.dxftype()=='CIRCLE' and e.dxf.layer=='CUTTING' and e.dxf.radius==8.))
    assert tags(olddoc)==tags(newdoc)
    def circles(doc):
        return Counter(tuple(e.dxf.center) for e in doc.modelspace().query('CIRCLE')
            if e.dxf.layer=='CUTTING' and e.dxf.radius==8.)
    oc,nc=circles(olddoc),circles(newdoc)
    assert sum((oc-nc).values())==sum((nc-oc).values())==4
    corrupt=deepcopy(original)
    consent=corrupt['wire_pull_standard']['opposed_right_seal_manufacturing']
    consent['confirmed_check_sha256']='0'*64
    consent['record_sha256']=_digest({k:v for k,v in consent.items() if k!='record_sha256'})
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        edit(corrupt)
    assert fingerprint(cp)==cp_state and fingerprint(op)==op_state and fingerprint(old)==old_state
