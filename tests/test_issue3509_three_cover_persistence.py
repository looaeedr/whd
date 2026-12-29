from copy import deepcopy
from hashlib import sha256
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_wire_pull_split_openings import _source, THREE_OPENINGS, THREE_COVERS


def test_three_cover_saved_withdraw_and_block(tmp_path):
    spec, proposal, hole, mark = _source()
    proposal = api.set_wire_pull_left_split_openings(proposal, openings=THREE_OPENINGS)
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    original = deepcopy(base)
    current = api.confirm_wire_pull_three_independent_covers_check_source(base, expected_snapshot=base, identity=('box_body','left'), placements=THREE_COVERS)
    assert base == original
    for ids, remove in ((('slice-a','slice-b','slice-c'),'slice-c'), (('slice-a','slice-b'),'slice-b'), (('slice-a',),'slice-a')):
        path = write_project(tmp_path / ('state'+str(len(ids))+'.p6fold'), {'schema':PROJECT_SCHEMA, 'snapshot':current})
        raw = path.read_bytes()
        opened = read_project(path)['snapshot']
        assert opened == current
        assert api.project_wire_pull_three_independent_covers_check(opened).opening_ids == ids
        assert api.project_wire_pull_left_split_openings(base) == THREE_OPENINGS
        assert hole in dict(proposal.manual)['box_body'] and mark in dict(proposal.manual)['box_body']
        with pytest.raises(ValueError, match='THREE_INDEPENDENT_COVERS_CHECK_ONLY'):
            api.save_wire_pull_saved_project_dxf(path, tmp_path / 'out', expected_source_sha256=sha256(raw).hexdigest())
        assert path.read_bytes() == raw and not (tmp_path/'out').exists()
        tampered = deepcopy(opened)
        tampered['wire_pull_standard']['left_three_independent_cover_check']['opening_ids'][0] = 'wrong'
        with pytest.raises(ValueError):
            api.project_wire_pull_three_independent_covers_check(tampered)
        with pytest.raises(ValueError, match='PROJECT_SOURCE_CHANGED'):
            api.withdraw_wire_pull_three_independent_cover_check_source(opened, expected_snapshot=base, opening_id=remove)
        current = api.withdraw_wire_pull_three_independent_cover_check_source(opened, expected_snapshot=opened, opening_id=remove)
    assert current == base


def test_three_cover_float_version_is_rejected(tmp_path):
    import json
    spec, proposal, _, _ = _source()
    proposal = api.set_wire_pull_left_split_openings(proposal, openings=THREE_OPENINGS)
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    current = api.confirm_wire_pull_three_independent_covers_check_source(base, expected_snapshot=base, identity=('box_body','left'), placements=THREE_COVERS)
    path = write_project(tmp_path/'valid.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': current})
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload['snapshot']['wire_pull_standard']['version'] = 19.0
    invalid = tmp_path/'float.p6fold'
    invalid.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match='THREE_COVER_PROJECT_REQUIRED'):
        read_project(invalid)
    with pytest.raises(ValueError, match='THREE_COVER_PROJECT_REQUIRED'):
        api.inspect_wire_pull_saved_export(invalid)
    bad = deepcopy(current)
    bad['wire_pull_standard']['version'] = 19.0
    with pytest.raises(ValueError, match='THREE_COVER_PROJECT_REQUIRED'):
        write_project(tmp_path/'invalid-write.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': bad})


def test_removed_cover_opening_still_blocks_crossing(tmp_path):
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    spec, proposal, _, _ = _source()
    proposal = api.set_wire_pull_left_split_openings(proposal, openings=THREE_OPENINGS)
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    current = api.confirm_wire_pull_three_independent_covers_check_source(base, expected_snapshot=base, identity=('box_body','left'), placements=THREE_COVERS)
    current = api.withdraw_wire_pull_three_independent_cover_check_source(current, expected_snapshot=current, opening_id='slice-c')
    record = current['wire_pull_standard']['left_three_independent_cover_check']
    record['placements'][0][1] = [37,258,79.5,396]
    record['record_sha256'] = _digest({k:v for k,v in record.items() if k != 'record_sha256'})
    with pytest.raises(ValueError, match='OTHER_OPENING_INTERSECTION'):
        api.project_wire_pull_three_independent_covers_check(current)
