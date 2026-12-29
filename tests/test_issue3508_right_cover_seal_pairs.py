from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _right_source(manual=()):
    spec=WirePullBoxSpec(637,411,223,3)
    proposal=api.set_wire_pull_right_opening(api.propose_wire_pull_holes(spec,manual=manual),
                                            flat_bounds=(900.,100.,960.,290.))
    return api.edit_wire_pull_right_flat_cover_source(
        api.build_wire_pull_project_snapshot(spec,proposal),enabled=True,cover_thickness_mm=4)


def test_right_seal_shared_owner_saved_replay_and_atomic_source_guard(tmp_path):
    base=_right_source()
    args=dict(expected_snapshot=base,identity=('box_body','right'))
    auto=api.preview_wire_pull_right_cover_default_seal_pairs(base,**args)
    assert auto.rail_offset_mm==100.
    assert auto.positions==(('default-low-u',885.,250.),('default-high-u',1022.,150.5))
    assert auto.check.warnings==('WIRE_PULL_RIGHT_SEAL_CHECK_ONLY',)
    assert [(p.host_feature.diameter,p.cover_feature.diameter) for p in auto.check.pairs]==[(13.,16.)]*2
    assert all(p.host_world[1:]==p.cover_world[1:] and p.cover_world[0]-p.host_world[0]==4.
               for p in auto.check.pairs)
    prior=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=base)).geometry
    for key in ('box_body','right_flat_cover'):
        part=auto.check.geometry.part(key)
        assert part.render_data.material.area<prior.part(key).render_data.material.area
        assert diagnose_world_mesh_triangle_edge_incidence(part.formed_world_triangles).edges_manifold_closed
    assert all(auto.check.geometry.part(k)==prior.part(k) for k in ('head','tail','lid'))
    for changes,code in [({'identity':('box_body','left')},'FACE_REQUIRED'),
                         ({'expected_snapshot':{}},'SOURCE_CHANGED'),
                         ({'positions':(('edge',871.,150.),)},'MATERIAL_OR_MARKING_CONFLICT'),
                         ({'positions':(('opening',930.,150.),)},'MATERIAL_OR_MARKING_CONFLICT')]:
        with pytest.raises(ValueError,match=code):
            api.preview_wire_pull_right_cover_seal_pairs(base,**(args|{'positions':auto.positions}|changes))
    print('RIGHT_COAXIAL_MATERIAL_AND_FACE_GUARDS_PASS',flush=True)
    active,view=api.configure_wire_pull_right_cover_default_seal_pairs(base,**args,enabled=True,
                                                 rail_offset_mm=105.,opposite_diagonal=True)
    assert len(view.pairs)==2 and active['wire_pull_standard']['version']==13
    p=write_project(tmp_path/'right.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':active})
    assert read_project(p)['snapshot']==active
    r=api.inspect_wire_pull_saved_export(p,expected_snapshot=active)
    assert r.manufacturing_blocker is None
    outputs=api.save_wire_pull_saved_project_dxf(p,tmp_path/'out',expected_source_sha256=r.source_sha256)
    assert set(outputs)=={'box_body','head','tail','lid','right_flat_cover'}
    for f in outputs.values():
        doc=ezdxf.readfile(f)
        assert doc.units==4 and not doc.audit().errors
    before={k:(sha256(Path(f).read_bytes()).hexdigest(),Path(f).stat().st_mtime_ns) for k,f in outputs.items()}
    data=p.read_bytes()
    for changed,code in [('positions','DEFAULT_SOURCE_CHANGED'),('cover_id','PROJECT_RECORD_CHANGED')]:
        altered=deepcopy(active)
        row=altered['wire_pull_standard']['right_flat_cover_seal_check']
        if changed=='positions': row['positions'][0][2]+=1.
        else: row['cover_id']='left_flat_cover'
        row['record_sha256']=_digest({k:v for k,v in row.items() if k!='record_sha256'})
        with pytest.raises(ValueError,match=code):
            write_project(p,{'schema':PROJECT_SCHEMA,'snapshot':altered})
        assert p.read_bytes()==data
    p.write_bytes(data+b'\n')
    for directory in (tmp_path/'out',tmp_path/'must-not-exist'):
        with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
            api.save_wire_pull_saved_project_dxf(p,directory,expected_source_sha256=r.source_sha256,overwrite=True)
    assert not (tmp_path/'must-not-exist').exists()
    assert before=={k:(sha256(Path(f).read_bytes()).hexdigest(),Path(f).stat().st_mtime_ns) for k,f in outputs.items()}
    print('RIGHT_SAVED_REPLAY_FIVE_DXF_AND_ATOMIC_DRIFT_PASS',flush=True)


def test_right_seal_rejects_mark_and_unconfirmed_source():
    mark=CircleFeature(4.,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(885.,250.),layer='MARKING')
    base=_right_source(manual=(('box_body',(mark,)),))
    with pytest.raises(ValueError,match='MATERIAL_OR_MARKING_CONFLICT'):
        api.preview_wire_pull_right_cover_default_seal_pairs(base,expected_snapshot=base,identity=('box_body','right'))
    spec=WirePullBoxSpec(637,411,223,3)
    bare=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    with pytest.raises(ValueError,match='SINGLE_RIGHT_COVER_REQUIRED'):
        api.preview_wire_pull_right_cover_default_seal_pairs(bare,expected_snapshot=bare,identity=('box_body','right'))
