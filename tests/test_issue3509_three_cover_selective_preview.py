"""Preview withdrawal of one saved formal cover, keeping the other screw pairs."""
from copy import deepcopy

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_three_cover_fixed_pair_project import HOST, IDS, PAIRS, source


def test_selective_preview_preserves_other_formal_cover_material(tmp_path, source):
    original, _ = source
    checked = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
        original, expected_snapshot=original, identity=HOST, pair_rows=PAIRS)
    formal = api.confirm_wire_pull_three_independent_cover_manufacturing_source(
        checked, expected_snapshot=checked, identity=HOST, manufacturing_confirmed=True)
    path = write_project(tmp_path / 'formal.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':formal})
    raw = path.read_bytes(), path.stat().st_mtime_ns
    saved = read_project(path)['snapshot']
    before = api.project_wire_pull_three_independent_cover_fixed_pairs_check(checked)
    without = api.project_wire_pull_three_independent_cover_manufacturing_withdrawal
    result, envelope = without(saved, expected_snapshot=formal, opening_id=IDS[1], include_envelope=True)
    assert envelope == (640., 411., 223., 3.)
    removed_part = 'left_independent_cover:' + IDS[1]
    assert result.opening_ids == (IDS[0], IDS[2])
    assert result.fixed_pairs == tuple(p for p in before.fixed_pairs if p.opening_id != IDS[1])
    assert len(result.fixed_pairs) == 8
    assert result.geometry.joints == tuple(j for j in before.geometry.joints if j.subject_part != removed_part)
    for part in result.geometry.parts:
        if part.part_key != 'box_body':
            assert part == before.geometry.part(part.part_key)
    body = result.geometry.part('box_body').render_data.material
    old = before.geometry.part('box_body').render_data.material
    assert body.covers(old) and len(body.interiors) == len(old.interiors) - 4
    assert not any(part.part_key == removed_part for part in result.geometry.parts)
    stale = deepcopy(saved)
    stale['wire_pull_standard']['version'] = 21
    with pytest.raises(ValueError, match='PROJECT_SOURCE_CHANGED'):
        without(saved, expected_snapshot=stale, opening_id=IDS[1])
    with pytest.raises(ValueError, match='OPENING_IDS_CHANGED'):
        without(saved, expected_snapshot=saved, opening_id='unknown')
    assert (path.read_bytes(), path.stat().st_mtime_ns) == raw
    assert api.inspect_wire_pull_saved_export(path, expected_snapshot=saved).composed_output


def test_selective_confirmation_can_save_and_export_one_dxf(tmp_path, source):
    import ezdxf
    original, _ = source
    checked = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
        original, expected_snapshot=original, identity=HOST, pair_rows=PAIRS)
    formal = api.confirm_wire_pull_three_independent_cover_manufacturing_source(
        checked, expected_snapshot=checked, identity=HOST, manufacturing_confirmed=True)
    original_path = write_project(tmp_path / 'original.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':formal})
    original_receipt = api.inspect_wire_pull_saved_export(original_path)
    original_dxf = tmp_path / 'original.dxf'
    api.save_wire_pull_saved_project_composed_dxf(
        original_path, original_dxf, expected_source_sha256=original_receipt.source_sha256)
    old = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (original_path, original_dxf)}
    confirm = api.confirm_wire_pull_three_independent_cover_manufacturing_withdrawal
    for acknowledged in (False, 1):
        with pytest.raises(ValueError, match='WITHDRAWAL_CONFIRMATION_REQUIRED'):
            confirm(formal, expected_snapshot=formal, opening_id=IDS[1], withdrawal_confirmed=acknowledged)
    selected = confirm(formal, expected_snapshot=formal, opening_id=IDS[1], withdrawal_confirmed=True)
    saved = write_project(tmp_path / 'two-remaining.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':selected})
    reopened = read_project(saved)['snapshot']
    assert reopened == selected
    from phase6_project_controller import Phase6ProjectController
    controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                         schema=PROJECT_SCHEMA, route_wire_pull=True)
    old_epoch = controller.project_load_epoch
    _, routed = controller.load(saved)
    assert controller.committed_snapshot() is None
    adopted, _, renders = controller.load_wire_pull_preview(saved, snapshot=routed)
    assert controller.project_load_epoch > old_epoch and controller.project_path == str(saved)
    assert controller.committed_snapshot() == adopted == reopened
    receipt = api.inspect_wire_pull_saved_export(saved, expected_snapshot=reopened)
    assert tuple(key for key, _ in renders) == receipt.part_keys
    assert receipt.composed_output
    assert receipt.part_keys == ('box_body', 'head', 'tail', 'lid', *('left_independent_cover:'+i for i in (IDS[0],IDS[2])))
    _, dedicated, _ = api.project_wire_pull_three_independent_covers_workspace(reopened)
    common = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=reopened),
    )
    assert common.geometry == dedicated.geometry
    assert common.diagnostics == dedicated.diagnostics
    assert api.wire_pull_three_independent_cover_selection_part(
        reopened, common.geometry, ('left_independent_cover', IDS[2]),
    ) == 'left_independent_cover:' + IDS[2]
    output = tmp_path / 'two-remaining.dxf'
    result = api.save_wire_pull_saved_project_composed_dxf(saved, output, expected_source_sha256=receipt.source_sha256)
    dxf = ezdxf.readfile(output)
    assert len(result.sheets) == 6 and dxf.units == 4 and not dxf.audit().errors
    assert {e.dxf.layer for e in dxf.modelspace()} >= {'CUTTING','BEND','MARKING'}
    with pytest.raises(ValueError, match='COMPOSED_DXF_REQUIRED'):
        api.save_wire_pull_saved_project_dxf(saved, tmp_path / 'split',
                                             expected_source_sha256=receipt.source_sha256)
    assert not (tmp_path / 'split').exists()
    from ae_engine.cabinet_types import wire_pull_three_cover_manufacturing_project as owner
    bad = deepcopy(reopened)
    bad['wire_pull_standard'][owner.WITHDRAWAL_RECORD]['opening_id'] = IDS[0]
    saved_before = saved.read_bytes(), saved.stat().st_mtime_ns
    with pytest.raises(ValueError, match='WITHDRAWAL_SOURCE_CHANGED'):
        write_project(saved, {'schema':PROJECT_SCHEMA, 'snapshot':bad})
    with pytest.raises(ValueError, match='WITHDRAWAL_SOURCE_CHANGED'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=bad),
        )
    assert saved_before == (saved.read_bytes(), saved.stat().st_mtime_ns)
    assert all(prev == (p.read_bytes(), p.stat().st_mtime_ns) for p, prev in old.items())
