from copy import deepcopy
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA,read_project,write_project
from tests.test_issue3509_left_mixed_strip_junction import _source, _row
from tests.test_issue3509_mixed_formal_source import _rows


def test_seam_change_checked_source_guards_and_exact_parent(tmp_path):
    base=_source(); args=dict(identity=('box_body','left'),seam_u=130.,seam_v=195.,strip_thickness_mm=2.,priority='u')
    source,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,**args)
    p=write_project(tmp_path/'source.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source});stamp=(p.read_bytes(),p.stat().st_mtime_ns)
    source=read_project(p)['snapshot']; original=deepcopy(source)
    edit=api.change_wire_pull_left_mixed_u_strip_project_check_seam
    for options in (dict(axis='x',position=135.),dict(axis='u',position=True),dict(axis='u',position=float('nan')),dict(axis='u',position=80.)):
        with pytest.raises(ValueError):edit(source,expected_snapshot=source,**options)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):edit(source,expected_snapshot=base,axis='u',position=135.)
    paired,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,screw_rows=[_row('p','primary',1,100.,185.)],**args)
    with pytest.raises(ValueError,match='PAIRS_REQUIRE_WITHDRAWAL'):edit(paired,expected_snapshot=paired,axis='u',position=135.)
    strip,body=_rows();checked,_=api.confirm_wire_pull_left_mixed_u_strip_project_check(base,expected_snapshot=base,screw_rows=strip,**args)
    formal=api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(checked,expected_snapshot=checked,identity=('box_body','left'),body_screw_rows=body,manufacturing_confirmed=True)
    with pytest.raises(ValueError):edit(formal,expected_snapshot=formal,axis='u',position=135.)
    previous=api.project_wire_pull_left_mixed_u_strip_project_check_view(source)
    changed,view=edit(source,expected_snapshot=source,axis='u',position=135.)
    assert source==original and api.withdraw_wire_pull_left_mixed_u_strip_project_check(changed,expected_snapshot=changed)==base
    assert changed['wire_pull_standard']['left_mixed_u_strip_check']['seam_v']==195.
    assert view.strips[0].part_key==previous.strips[0].part_key
    assert view.strips[0].world_triangles==previous.strips[0].world_triangles
    assert len(view.host_contacts)==4 and len(view.junction_contacts)==2 and len(view.cover_seats)==8
    assert (p.read_bytes(),p.stat().st_mtime_ns)==stamp
