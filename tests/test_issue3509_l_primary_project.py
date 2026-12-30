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


def test_saved_replacement_parent_fold_uses_same_check_transaction(tmp_path):
    """One rule-level parent edit across the two distinct CHECK owners."""
    import ezdxf
    from tests.test_issue3509_l_primary_main import _base
    from tests.test_issue3508_wire_pull_part_fold_inputs import _operator_rows, _rows

    parent = _base()
    ordinary = api.withdraw_wire_pull_left_mixed_u_strip_project_check(
        parent, expected_snapshot=parent)
    base_path = write_project(tmp_path/'ordinary.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': ordinary})
    production = tmp_path/'existing'
    api.save_wire_pull_saved_project_dxf(base_path, production,
        expected_source_sha256=sha256(base_path.read_bytes()).hexdigest())
    old_files = {p.name:(p.read_bytes(), p.stat().st_mtime_ns) for p in production.glob('*.dxf')}
    assert len(old_files) == 4
    for path in production.glob('*.dxf'):
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors

    cases = (
        (30, 'L', api.confirm_wire_pull_left_mixed_l_primary_check,
         api.project_wire_pull_left_mixed_l_primary_workspace,
         api.project_wire_pull_left_mixed_l_primary_check_view,
         api.withdraw_wire_pull_left_mixed_l_primary_check,
         {'profile': _profile('left')}, 'left_mixed_l_primary_check'),
        (32, 'FLAT', api.confirm_wire_pull_left_mixed_flat_primary_check,
         api.project_wire_pull_left_mixed_flat_primary_workspace,
         api.project_wire_pull_left_mixed_flat_primary_check_view,
         api.withdraw_wire_pull_left_mixed_flat_primary_check,
         {'seat_mm': 50.}, 'left_mixed_flat_primary_check'),
    )
    for version, kind, confirm, workspace, view_api, withdraw, options, record in cases:
        snapshot, before = confirm(parent, expected_snapshot=parent, identity=FACE, **options)
        path = write_project(tmp_path/f'{kind}-prior.p6fold', {'schema': PROJECT_SCHEMA,'snapshot':snapshot})
        saved = read_project(path)['snapshot']
        stamp = path.read_bytes(), path.stat().st_mtime_ns
        proposal, prior, bounds, dims, controls = workspace(saved)
        rows = list(_operator_rows(_rows(api.resolve_standard_cabinet_topology(proposal.spec),
                                         'head','X'), proposal.spec.thickness))
        edit = api.edit_wire_pull_part_fold_source
        assert edit(saved, 'head','X',rows,opening_bounds=bounds) == saved
        changed_openings = list(bounds)
        changed_openings[2] = (*bounds[2][:1], bounds[2][1] + 1, *bounds[2][2:])
        with pytest.raises(ValueError, match='OPENINGS_CHANGED'):
            edit(saved, 'head','X',rows,opening_bounds=tuple(changed_openings))
        rows[0]['len'] = str(int(rows[0]['len'])+3)
        candidate = edit(saved,'head','X',rows)
        assert candidate[KEY]['version'] == version and candidate != saved
        p, result, updated_bounds, new_dims, new_controls = workspace(candidate)
        assert p.spec.head_left_material_mm == proposal.spec.head_left_material_mm + 3
        assert updated_bounds == bounds and new_dims == dims and new_controls == controls
        assert len(result.geometry.parts) == 11 and result.diagnostics == prior.diagnostics
        assert result.geometry.part('head').formed_world_triangles != prior.geometry.part('head').formed_world_triangles
        after = view_api(candidate)
        assert after.screw_pairs == before.screw_pairs and after.cover_seats == before.cover_seats
        assert after.host_contacts == before.host_contacts and after.junction_contacts == before.junction_contacts
        for a,b in zip((*before.strips,*before.covers),(*after.strips,*after.covers),strict=True):
            assert a.part_key == b.part_key and a.world_triangles == b.world_triangles
            assert a.render_data.material.equals_exact(b.render_data.material,0.)
        updated_parent = withdraw(candidate, expected_snapshot=candidate)
        assert updated_parent[KEY]['version'] == 25 and updated_parent != parent
        final = write_project(tmp_path/f'{kind}-edited.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
        reopened = read_project(final)['snapshot']
        assert reopened == candidate and workspace(reopened)[1].geometry == result.geometry
        blocker = f'MIXED_{kind}_PRIMARY_CHECK_ONLY'
        with pytest.raises(ValueError,match=blocker):
            api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=reopened))
        for writer,target in ((api.save_wire_pull_saved_project_dxf,production),
                              (api.save_wire_pull_saved_project_composed_dxf,production/'never.dxf')):
            with pytest.raises(ValueError,match=blocker):
                writer(final,target,expected_source_sha256=sha256(final.read_bytes()).hexdigest(),overwrite=True)
        stale=deepcopy(saved)
        stale[KEY][record]['parent_sha256']='0'*64
        with pytest.raises(ValueError,match='SOURCE_CHANGED'):
            edit(stale,'head','X',rows,opening_bounds=bounds)
        assert (path.read_bytes(),path.stat().st_mtime_ns)==stamp
        assert old_files == {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in production.glob('*.dxf')}


def test_saved_parent_fold_rejects_source_drift_during_operator_input(tmp_path):
    from tests.test_issue3509_l_primary_main import _base
    from tests.test_issue3508_wire_pull_part_fold_inputs import _operator_rows, _rows

    parent = _base()
    derived, _ = _confirm(parent, 'left')
    for snapshot, record, workspace in (
        (parent, 'left_mixed_u_strip_check', api.project_wire_pull_left_mixed_u_strip_workspace),
        (derived, 'left_mixed_l_primary_check', api.project_wire_pull_left_mixed_l_primary_workspace),
    ):
        path = write_project(tmp_path/(record+'.p6fold'), {'schema':PROJECT_SCHEMA,'snapshot':snapshot})
        stamp = path.read_bytes(), path.stat().st_mtime_ns
        source = read_project(path)['snapshot']
        proposal, _, bounds, *_ = workspace(source)
        rows = list(_operator_rows(_rows(api.resolve_standard_cabinet_topology(proposal.spec),
                                         'head','X'),proposal.spec.thickness))
        rows[0]['len'] = str(int(rows[0]['len'])+3)
        def drift():
            yield from rows
            source[KEY][record]['record_sha256'] = '0'*64
        with pytest.raises(ValueError,match='SOURCE_CHANGED'):
            api.edit_wire_pull_part_fold_source(source,'head','X',drift(),opening_bounds=bounds)
        assert (path.read_bytes(),path.stat().st_mtime_ns)==stamp
