"""Source-only save/reopen on the same v20 assembly; formal output stays closed."""
from copy import deepcopy
from pathlib import Path

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def test_dual_fastener_check_persists_both_bands_without_granting_export(tmp_path):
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
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        confirm(source,expected_snapshot=dict(source,model='stale'),bands=bands)
    pending=confirm(source,expected_snapshot=source,bands=bands)
    assert pending['wire_pull_standard']['version']==23
    new_path=save('both-paired.p6fold',pending)
    saved=read_project(new_path)['snapshot']
    assert saved==pending and old_path.read_bytes()==old
    replay=api.project_wire_pull_dual_endcap_fastener_check(saved)
    assert len(replay.cuts)==2 and all(len(c.pairs)==2 for c in replay.cuts)
    assert replay.geometry.joints==view.geometry.joints
    assert replay.outside_bounds==view.outside_bounds
    assert api.inspect_wire_pull_saved_export(old_path).manufacturing_blocker=='WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY'
    with pytest.raises(ValueError,match='DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(new_path)
    before=new_path.read_bytes()
    invalid=deepcopy(saved)
    invalid['wire_pull_standard']['version']=23.0
    with pytest.raises(ValueError,match='PROJECT_REQUIRED'):
        save(new_path.name,invalid)
    invalid=deepcopy(saved)
    record=invalid['wire_pull_standard']['head_tail_dual_fastener_check']
    record['base_sha256']='0'*64
    record['record_sha256']=_digest({k:v for k,v in record.items() if k!='record_sha256'})
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        save(new_path.name,invalid)
    assert new_path.read_bytes()==before
