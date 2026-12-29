"""Source-only three-cover fixed-pair confirmation and exact replay."""
from copy import deepcopy
from hashlib import sha256

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_wire_pull_split_openings import _source

HOST = ('box_body', 'left')
IDS = ('slice-a', 'slice-b', 'slice-c')
OPENINGS = ((IDS[0], (48,226,80,276)), (IDS[1], (119,226,150,276)), (IDS[2], (48,321,80,371)))
PLACEMENTS = ((IDS[0],(30,204,99,298),1),(IDS[1],(100,204,169,298),4),(IDS[2],(30,299,99,393),3))
PAIRS = ((IDS[0],(40,214,89,288),0),(IDS[1],(110,214,159,288),0),(IDS[2],(40,309,89,383),0))
RECORD = 'left_three_independent_cover_fixed_pairs_check'
CHECK_BLOCKER = 'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVER_FIXED_PAIRS_CHECK_ONLY'


@pytest.fixture
def source(tmp_path):
    spec, proposal, _, _ = _source()
    base = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(proposal, openings=OPENINGS))
    s19 = api.confirm_wire_pull_three_independent_covers_check_source(base, expected_snapshot=base,
        identity=HOST, placements=PLACEMENTS)
    path = write_project(tmp_path/'original-v19.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':s19})
    return read_project(path)['snapshot'], path


def test_three_fixed_pair_project_replay_and_writer_remain_check_only(tmp_path, source):
    s19, source_path = source
    original = source_path.read_bytes()
    confirm = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source
    s21 = confirm(s19, expected_snapshot=deepcopy(s19), identity=HOST, pair_rows=tuple(reversed(PAIRS)))
    assert s21['wire_pull_standard']['version'] == 21
    assert s19 == read_project(source_path)['snapshot']
    p21 = write_project(tmp_path/'pairs-v21.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':s21})
    saved = p21.read_bytes()
    opened = read_project(p21)['snapshot']
    assert opened == s21
    before = api.project_wire_pull_three_independent_covers_check(s19)
    after = api.project_wire_pull_three_independent_cover_fixed_pairs_check(opened)
    assert after.opening_ids == IDS and after.clearance_mm == before.clearance_mm == 1.0
    assert after.geometry.joints == before.geometry.joints
    assert len(after.fixed_pairs) == 12
    for key in IDS:
        pairs = [pair for pair in after.fixed_pairs if pair.opening_id == key]
        assert len(pairs) == 4
        assert all(pair.host_world[1:] == pair.cover_world[1:] for pair in pairs)
        part = after.geometry.part('left_independent_cover:'+key)
        old = before.geometry.part(part.part_key)
        assert len(part.render_data.material.interiors) == len(old.render_data.material.interiors)+4
        assert diagnose_world_mesh_triangle_edge_incidence(part.formed_world_triangles).edges_manifold_closed
    for key in ('head','tail','lid'):
        assert after.geometry.part(key) == before.geometry.part(key)
    with pytest.raises(ValueError, match=CHECK_BLOCKER):
        api.inspect_wire_pull_saved_export(p21)
    with pytest.raises(ValueError, match=CHECK_BLOCKER):
        api.save_wire_pull_saved_project_dxf(p21,tmp_path/'should-not-exist',
            expected_source_sha256=sha256(saved).hexdigest())
    assert api.withdraw_wire_pull_three_independent_cover_fixed_pairs_check_source(opened,expected_snapshot=opened) == s19
    assert p21.read_bytes() == saved and source_path.read_bytes() == original
    assert not (tmp_path/'should-not-exist').exists()


def test_three_fixed_pair_project_rejects_material_and_source_drift(tmp_path, source):
    v19, p19 = source
    raw = p19.read_bytes()
    confirm = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source
    for expected, identity, rows, failure in (
        (dict(v19, model='other'), HOST, PAIRS, 'PROJECT_SOURCE_CHANGED'),
        (v19, ('box_body','right'), PAIRS, 'FACE_REQUIRED'),
        (v19, HOST, PAIRS[:2], 'ALL_COVERS_REQUIRED'),
        (v19, HOST, ((IDS[0],(60,250,89,288),0), *PAIRS[1:]), 'MATERIAL_OR_MARKING_CONFLICT'),
    ):
        with pytest.raises(ValueError, match=failure):
            confirm(v19, expected_snapshot=expected, identity=identity, pair_rows=rows)
    v21 = confirm(v19, expected_snapshot=v19, identity=HOST, pair_rows=PAIRS)
    forged = deepcopy(v21)
    row = forged['wire_pull_standard'][RECORD]
    row['host_identity'] = ['box_body','right']
    row['record_sha256'] = _digest({k:v for k,v in row.items() if k!='record_sha256'})
    with pytest.raises(ValueError, match='FACE_REQUIRED'):
        write_project(tmp_path/'forged-v21.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':forged})
    forged = deepcopy(v21)
    row = forged['wire_pull_standard'][RECORD]
    row['cover_source_sha256'] = '0'*64
    row['record_sha256'] = _digest({k:v for k,v in row.items() if k!='record_sha256'})
    with pytest.raises(ValueError, match='FIXED_PAIR_SOURCE_CHANGED'):
        write_project(p19,{'schema':PROJECT_SCHEMA,'snapshot':forged})
    wrong_version = deepcopy(v21)
    wrong_version['wire_pull_standard']['version'] = 21.0
    with pytest.raises(ValueError, match='FIXED_PAIR_PROJECT_REQUIRED'):
        write_project(p19,{'schema':PROJECT_SCHEMA,'snapshot':wrong_version})
    assert p19.read_bytes() == raw and not (tmp_path/'forged-v21.p6fold').exists()
