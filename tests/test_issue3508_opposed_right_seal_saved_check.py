from copy import deepcopy
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_opposed_right_seal_check import _both


def test_saved_check_roundtrip_disable_withdraw_and_gate(tmp_path):
    base=_both(); before=deepcopy(base)
    on=api.configure_wire_pull_opposed_right_seal_check(base,expected_snapshot=base,identity=('box_body','right'),enabled=True,rail_offset_mm=105.,opposite_diagonal=True)
    assert base==before and on['wire_pull_standard']['version']==28
    path=write_project(tmp_path/'check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':on})
    saved=read_project(path)['snapshot']; raw=path.read_bytes()
    assert saved==on and 'triangles' not in str(saved) and 'mesh' not in str(saved)
    prior=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=base)).geometry
    from phase6_project_controller import Phase6ProjectController
    controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                         schema=PROJECT_SCHEMA, route_wire_pull=True)
    epoch = controller.project_load_epoch
    _, routed = controller.load(path)
    assert controller.committed_snapshot() is None
    adopted, proposal, renders = controller.load_wire_pull_preview(path, snapshot=routed)
    assert controller.committed_snapshot() == adopted == saved
    assert controller.project_path == str(path) and controller.project_load_epoch > epoch
    assert proposal.spec.right_flat_cover_thickness_mm == 4.
    active=api.project_wire_pull_opposed_right_seal_check(saved)
    assert tuple(key for key, _ in renders) == tuple(part.part_key for part in active.parts)
    assert len(active.parts)==6 and active.joints==prior.joints
    assert all(active.part(k)==prior.part(k) for k in ('left_flat_cover','head','tail','lid'))
    assert len(active.part('right_flat_cover').render_data.material.interiors)==len(prior.part('right_flat_cover').render_data.material.interiors)+2
    off=api.configure_wire_pull_opposed_right_seal_check(saved,expected_snapshot=saved,identity=('box_body','right'),enabled=False)
    path2=write_project(tmp_path/'off.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':off})
    reloaded=read_project(path2)['snapshot']
    assert api.project_wire_pull_opposed_right_seal_check(reloaded)==prior
    assert api.withdraw_wire_pull_opposed_right_seal_check(reloaded,expected_snapshot=reloaded)==base
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_opposed_right_seal_check(saved,expected_snapshot={})
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=saved))
    assert path.read_bytes()==raw


def test_malformed_saved_source_and_export_fail_closed(tmp_path):
    import json
    from hashlib import sha256
    base=_both()
    on=api.configure_wire_pull_opposed_right_seal_check(base,expected_snapshot=base,identity=('box_body','right'),enabled=True,rail_offset_mm=105.,opposite_diagonal=True)
    path=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':on})
    raw=path.read_bytes(); mtime=path.stat().st_mtime_ns
    digest=sha256(raw).hexdigest()
    with pytest.raises(ValueError): api.inspect_wire_pull_saved_export(path)
    with pytest.raises(ValueError): api.save_wire_pull_saved_project_dxf(path,tmp_path/'out',expected_source_sha256=digest)
    assert not (tmp_path/'out').exists()
    for change in ('float','missing','digest'):
        bad=deepcopy(on); record=bad['wire_pull_standard']
        if change=='float': record['version']=float(record['version'])
        elif change=='missing': del record['opposed_right_seal_check']
        else: record['opposed_right_seal_check']['base_sha256']='0'*64
        with pytest.raises(ValueError): write_project(path,{'schema':PROJECT_SCHEMA,'snapshot':bad})
        assert (path.read_bytes(),path.stat().st_mtime_ns)==(raw,mtime)
        badpath=tmp_path/(change+'.p6fold')
        badpayload={'schema':PROJECT_SCHEMA,'snapshot':bad}
        badpath.write_text(json.dumps(api.encode_project_value(badpayload)),encoding='utf8')
        with pytest.raises(ValueError): read_project(badpath)
        with pytest.raises(ValueError): api.inspect_wire_pull_saved_export(badpath)
        assert (path.read_bytes(),path.stat().st_mtime_ns)==(raw,mtime)
