from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import os
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_wire_pull_split_openings import _source, THREE_OPENINGS, THREE_COVERS


def test_reattach_single_cover_replays_saved_source_without_touching_other_parts(tmp_path):
    supplied = os.environ.get('WHD3509_REATTACH_SOURCE')
    if supplied:
        source = Path(supplied)
        raw = source.read_bytes()
        assert sha256(raw).hexdigest() == '75f0e31cc7b399dc6012a2092895e7b012c13a54562ea156228699a320e2956b'
        snapshot = read_project(source)['snapshot']
    else:
        spec, proposal, _, _ = _source()
        base = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(proposal, openings=THREE_OPENINGS))
        full = api.confirm_wire_pull_three_independent_covers_check_source(base, expected_snapshot=base, identity=('box_body','left'), placements=THREE_COVERS)
        snapshot = api.withdraw_wire_pull_three_independent_cover_check_source(full, expected_snapshot=full, opening_id='slice-c')
    original = deepcopy(snapshot)
    path = write_project(tmp_path/'two.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':snapshot})
    raw = path.read_bytes()
    opened = read_project(path)['snapshot']
    before = api.project_wire_pull_three_independent_covers_check(opened)
    assert before.opening_ids == ('slice-a','slice-b')
    confirm = api.confirm_wire_pull_three_independent_covers_check_source
    def attach(s, rows, **kw):
        return confirm(s, expected_snapshot=kw.get('expected',s), identity=kw.get('identity',('box_body','left')), placements=rows)
    after_snapshot = attach(opened, THREE_COVERS[2:])
    assert opened == original and path.read_bytes() == raw
    path2 = write_project(tmp_path/'three.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':after_snapshot})
    replay = read_project(path2)['snapshot']
    after = api.project_wire_pull_three_independent_covers_check(replay)
    assert after.opening_ids == ('slice-a','slice-b','slice-c')
    for part in before.geometry.parts:
        assert after.geometry.part(part.part_key) == part
    assert all(j in after.geometry.joints for j in before.geometry.joints)
    assert replay['wire_pull_standard']['manual'] == opened['wire_pull_standard']['manual']
    for rows, kwargs, error in (
        (THREE_COVERS[0:1], {}, 'ALREADY_INSTALLED'),
        (THREE_COVERS, {}, 'REATTACH_ONE_REQUIRED'),
        ((('unknown', (37,334,79.5,398), 3),), {}, 'OPENING_IDS_CHANGED'),
        (THREE_COVERS[2:], {'identity':('box_body','right')}, 'FACE_REQUIRED'),
        (THREE_COVERS[2:], {'expected':after_snapshot}, 'PROJECT_SOURCE_CHANGED'),
        ((('slice-c',(37,258,79.5,398),3),), {}, 'OTHER_OPENING_INTERSECTION'),
    ):
        with pytest.raises(ValueError, match=error): attach(opened, rows, **kwargs)
        assert opened == original and path.read_bytes() == raw
    changed = deepcopy(opened)
    changed['wire_pull_standard']['left_three_independent_cover_check']['placements'][0][2] += 1
    with pytest.raises(ValueError, match='SOURCE_CHANGED'): attach(changed, THREE_COVERS[2:])
    for invoke in (lambda: api.inspect_wire_pull_saved_export(path2),
                   lambda: api.save_wire_pull_saved_project_dxf(path2,tmp_path/'out',expected_source_sha256=sha256(path2.read_bytes()).hexdigest())):
        with pytest.raises(ValueError, match='THREE_INDEPENDENT_COVERS_CHECK_ONLY'): invoke()
    assert not (tmp_path/'out').exists()
    print('three-cover reattach: saved source unchanged, A/B identical, C restored, negatives and CHECK-only verified')
