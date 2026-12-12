from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import pytest
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_mixed_strip_junction import _row, _source


def _rows():
    stations = (((52,31,'body'),(117,31,'body'),(117,182,'primary'),(52,182,'body')),
                ((52,207,'body'),(117,207,'primary'),(117,380,'body'),(52,380,'body')),
                ((143,31,'body'),(216,31,'body'),(216,182,'body'),(143,182,'primary')),
                ((143,207,'primary'),(216,207,'body'),(216,380,'body'),(143,380,'body')))
    strip, body = [], []
    for n, layout in enumerate(stations, 1):
        for i, (u, v, owner) in enumerate(layout):
            row = dict(_row(f'c{n}-p{i+1}', 'primary', n, float(u), float(v)), cover_slot_rotation_deg=90*(i%2))
            if owner == 'body':
                row['strip_id'] = 'box_body'
                body.append(row)
            else:
                strip.append(row)
    return strip, body


def test_confirm_and_replay_real_paired_source(tmp_path, monkeypatch):
    strip, body = _rows()
    base = _source()
    check, _ = api.confirm_wire_pull_left_mixed_u_strip_project_check(
        base, expected_snapshot=base, identity=('box_body','left'), seam_u=130., seam_v=195.,
        strip_thickness_mm=2., screw_rows=strip)
    before = deepcopy(check)
    old_project = write_project(tmp_path/'old-check.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':check})
    old_bytes, old_mtime = old_project.read_bytes(), old_project.stat().st_mtime_ns
    result = api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
        check, expected_snapshot=check, identity=('box_body','left'), body_screw_rows=body,
        manufacturing_confirmed=True)
    assert check == before
    path = write_project(tmp_path/'paired.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':result})
    loaded = read_project(path)['snapshot']
    assert loaded == result
    replay = api.project_wire_pull_left_mixed_u_strip_manufacturing_source(loaded)
    assert len(replay.screw_pairs) == 16
    assert {p.group_id for p in replay.screw_pairs} == {r['group_id'] for r in strip+body}
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
            check, expected_snapshot=base, identity=('box_body','left'), body_screw_rows=body,
            manufacturing_confirmed=True)
    bad = deepcopy(result)
    bad['wire_pull_standard']['left_mixed_u_strip_manufacturing']['body_screw_rows'][0]['host_u'] += 1
    with pytest.raises(ValueError):
        write_project(tmp_path/'bad.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':bad})
    with pytest.raises(ValueError):
        api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
            check, expected_snapshot=check, identity=('box_body','left'), body_screw_rows=body[:-1],
            manufacturing_confirmed=True)
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(old_project, expected_snapshot=check)

    assert (old_project.read_bytes(), old_project.stat().st_mtime_ns) == (old_bytes, old_mtime)
    old_dxf = tmp_path/'old.dxf'
    old_dxf.write_bytes(b'existing output sentinel')
    old_state = old_dxf.read_bytes(), old_dxf.stat().st_mtime_ns
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            old_project, old_dxf, expected_source_sha256=sha256(old_project.read_bytes()).hexdigest(), overwrite=True)
    assert (old_dxf.read_bytes(), old_dxf.stat().st_mtime_ns) == old_state

    wrong = deepcopy(body)
    wrong[0]['strip_id'] = 'left_mixed_u_strip_branch_max'
    with pytest.raises(ValueError):
        api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
            check, expected_snapshot=check, identity=('box_body','left'), body_screw_rows=wrong,
            manufacturing_confirmed=True)
    for identity, confirmed in [(('box_body','rear'), True), (('box_body','left'), False)]:
        with pytest.raises(ValueError):
            api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
                check, expected_snapshot=check, identity=identity, body_screw_rows=body,
                manufacturing_confirmed=confirmed)

    # Isolate the fingerprint boundary: independently simulate changed hole,
    # material and legal-contact output from the same replay owner.
    from ae_engine.cabinet_types import wire_pull_mixed_strip_manufacturing_project as owner
    altered_pair = replace(replay.screw_pairs[0], cover_world=(0.,0.,0.))
    material = replay.body.render_data.material.buffer(-0.1)
    altered_body = replace(replay.body, render_data=replace(replay.body.render_data, material=material))
    joint = replay.host_contacts[0]
    altered_joint = replace(joint, locator_part_id='wrong-host')
    variants = (replace(replay, screw_pairs=(altered_pair,*replay.screw_pairs[1:])),
                replace(replay, body=altered_body),
                replace(replay, host_contacts=(altered_joint,*replay.host_contacts[1:])))
    for drifted in variants:
        monkeypatch.setattr(owner, '_solve', lambda source, rows, view=drifted: view)
        with pytest.raises(ValueError, match='PHYSICAL_SOURCE_CHANGED'):
            owner.validate(loaded)


def test_withdraw_saved_formal_configuration_restores_original_opening(tmp_path):
    from ae_engine.cabinet_types import wire_pull_mixed_strip_manufacturing_project as owner

    strip, body = _rows()
    base = _source()
    checked, _ = api.confirm_wire_pull_left_mixed_u_strip_project_check(
        base, expected_snapshot=base, identity=('box_body', 'left'),
        seam_u=130., seam_v=195., strip_thickness_mm=2., screw_rows=strip,
    )
    saved = api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
        checked, expected_snapshot=checked, identity=('box_body', 'left'),
        body_screw_rows=body, manufacturing_confirmed=True,
    )
    src = write_project(tmp_path / 'formal.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': saved})
    before = src.read_bytes(), src.stat().st_mtime_ns
    live = read_project(src)['snapshot']
    withdraw = api.withdraw_wire_pull_left_mixed_u_strip_manufacturing_configuration
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        withdraw(live, expected_snapshot=checked)
    bad = deepcopy(live)
    bad['wire_pull_standard'][owner.RECORD]['confirmed_check_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='FORMAL_SOURCE_CHANGED'):
        withdraw(bad, expected_snapshot=bad)
    restored = withdraw(live, expected_snapshot=live)
    assert restored == base
    raw = write_project(tmp_path / 'restored.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': restored})
    assert read_project(raw)['snapshot'] == base
    assert (src.read_bytes(), src.stat().st_mtime_ns) == before
    assert api.inspect_wire_pull_saved_export(src, expected_snapshot=saved).composed_output
