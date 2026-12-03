import pytest
import ezdxf
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


@pytest.mark.parametrize('first',('left','right'))
def test_existing_left_opening_survives_both_and_independent_withdrawal(tmp_path,first):
    spec=WirePullBoxSpec(637,411,223,4,model_name='拉線箱')
    p=api.propose_wire_pull_holes(spec)
    p=api.set_wire_pull_left_opening(p,flat_bounds=(45,270,105,320))
    p=api.set_wire_pull_right_opening(p,flat_bounds=(900,100,960,150))
    source=api.build_wire_pull_project_snapshot(spec,p)
    edits={'left':api.edit_wire_pull_left_flat_cover_source,'right':api.edit_wire_pull_right_flat_cover_source}
    t={'left':4,'right':3};other='right' if first=='left' else 'left'
    one=edits[first](source,enabled=True,cover_thickness_mm=t[first])
    both=edits[other](one,enabled=True,cover_thickness_mm=t[other])
    path=write_project(tmp_path/'both-openings.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':both})
    saved=read_project(path)['snapshot']; assert saved==both
    bounds=api.project_wire_pull_opening_controls(saved)[1]
    assert bounds[1]==(900,100,960,150) and bounds[2]==(45,270,105,320)
    for removed,kept in (('left','right'),('right','left')):
        remaining=edits[removed](saved,enabled=False)
        assert remaining==edits[kept](source,enabled=True,cover_thickness_mm=t[kept])
        assert edits[kept](remaining,enabled=False)==source
        single_path=write_project(tmp_path/(kept+'.p6fold'),{'schema':PROJECT_SCHEMA,'snapshot':remaining})
        assert api.inspect_wire_pull_saved_export(single_path).manufacturing_blocker is None
        warnings=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=remaining)).diagnostics.warnings
        assert 'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED' not in warnings
        assert 'WIRE_PULL_RIGHT_SIDE_OPENING_UNVERIFIED' not in warnings
    warnings=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=saved)).diagnostics.warnings
    assert 'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED' not in warnings
    assert 'WIRE_PULL_RIGHT_SIDE_OPENING_UNVERIFIED' not in warnings
    receipt=api.inspect_wire_pull_saved_export(path)
    assert receipt.manufacturing_blocker is None
    out=tmp_path/'out';out.mkdir()
    api.save_wire_pull_saved_project_dxf(path,out,expected_source_sha256=receipt.source_sha256)
    files={p.stem:p for p in out.glob('*.dxf')}
    assert set(files)==set(receipt.part_keys)
    for f in files.values():
        doc=ezdxf.readfile(f);assert doc.header['$INSUNITS']==4 and not doc.audit().errors
