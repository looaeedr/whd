"""Replay a single substituted L primary without qualifying any output."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_l_primary import _profile, source

KEY = 'wire_pull_standard'
RECORD = 'left_mixed_l_primary_check'
FACE = ('box_body', 'left')


def _confirm(base, side):
    return api.confirm_wire_pull_left_mixed_l_primary_check(
        base, expected_snapshot=deepcopy(base), identity=FACE, profile=_profile(side))


@pytest.mark.parametrize('side', ['left', 'right'])
def test_roundtrip(source, tmp_path, side):
    base, _ = source
    original = deepcopy(base)
    draft, preview = _confirm(base, side)
    assert base == original and draft[KEY]['version'] == 30
    path = write_project(tmp_path / 'l.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': draft})
    before = path.read_bytes()
    assert b'world_triangles' not in before and b'render_data' not in before
    loaded = read_project(path)['snapshot']
    assert loaded == draft
    view = api.project_wire_pull_left_mixed_l_primary_check_view(loaded)
    assert view.strips[0].x_profile == _profile(side)
    assert [s.world_triangles for s in view.strips] == [s.world_triangles for s in preview.strips]
    assert view.screw_pairs == preview.screw_pairs
    areas = [c.evidence['overlap_area'] for c in view.junction_contacts]
    assert areas == pytest.approx([148., 100.] if side == 'left' else [100., 148.])
    print(side, areas, sha256(before).hexdigest())
    restored = api.withdraw_wire_pull_left_mixed_l_primary_check(loaded, expected_snapshot=draft)
    assert restored == original == base and draft == loaded
    if side == 'left':
        u = write_project(tmp_path / 'restored.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': restored})
        assert read_project(u)['snapshot'] == original
        dest = tmp_path / 'never-created'
        for writer, target in [(api.save_wire_pull_saved_project_dxf, dest),
                               (api.save_wire_pull_saved_project_composed_dxf, dest / 'one.dxf')]:
            with pytest.raises(ValueError, match='MIXED_L_PRIMARY_CHECK_ONLY') as err:
                writer(path, target, expected_source_sha256=sha256(before).hexdigest())
            print(writer.__name__, err.value)
            assert not dest.exists()
        with pytest.raises(ValueError, match='MIXED_L_PRIMARY_CHECK_ONLY'):
            api.inspect_wire_pull_saved_export(path)
    assert path.read_bytes() == before


def test_tamper(source, tmp_path):
    base, _ = source
    draft, _ = _confirm(base, 'right')
    path = write_project(tmp_path / 'original.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': draft})
    before = path.read_bytes()
    for kind in ('version', 'parent', 'branch', 'face', 'fold', 'angle', 'field'):
        data = json.loads(before)
        raw = data['snapshot'][KEY]
        row = raw[RECORD]
        if kind == 'version':
            raw['version'] = 30.0
        elif kind == 'parent':
            raw['left_mixed_u_strip_check']['seam_u'] += 1
        elif kind == 'branch':
            row['part_keys'][1] = row['part_keys'][2]
        elif kind == 'face':
            row['identity'][1] = 'rear'
        elif kind == 'fold':
            row['profile'][1]['length'] += 1
        elif kind == 'angle':
            row['profile'][0]['angle'] = 90.
        else:
            del row['profile'][0]['core']
        row['record_sha256'] = _digest({k:v for k,v in row.items() if k != 'record_sha256'})
        bad = tmp_path / 'bad.p6fold'
        bad.write_text(json.dumps(data), encoding='utf8')
        with pytest.raises(ValueError, match='WIRE_PULL_') as err:
            read_project(bad)
        print(kind, err.value)
        with pytest.raises(ValueError, match='WIRE_PULL_'):
            write_project(path, data)
        assert path.read_bytes() == before
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_left_mixed_l_primary_check(draft, expected_snapshot=base)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.confirm_wire_pull_left_mixed_l_primary_check(
            base, expected_snapshot=draft, identity=FACE, profile=_profile('left'))
