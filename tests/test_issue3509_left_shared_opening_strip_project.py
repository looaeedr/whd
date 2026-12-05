"""Real SaveAs/Read and old-DXF protection for the CHECK strip lifecycle."""
from copy import deepcopy
from hashlib import sha256
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_shared_opening_folded_strip_check import make


def test_saved_shared_opening_strip_replays_exact_parts_and_withdraws(tmp_path):
    original = make(25., 3.)
    inputs = dict(identity=('box_body','left'),seam_u=130.,
                  strip_thickness_mm=3.,cover_thickness_mm=3.,
                  screws=(StripScrewPlacement('left-a',0,117.,180.,9.,13.,0,5.3),
                          StripScrewPlacement('left-b',1,143.,180.,9.,13.,90,5.3)))
    source = tmp_path / 'before.p6fold'
    write_project(source, {'schema':PROJECT_SCHEMA, 'snapshot':original})
    original_bytes = source.read_bytes()
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.confirm_wire_pull_left_shared_opening_strip_check(original, expected_snapshot={}, **inputs)
    with pytest.raises(ValueError, match='TWO_COVER_SCREWS_REQUIRED'):
        api.confirm_wire_pull_left_shared_opening_strip_check(
            original, expected_snapshot=original, **{**inputs, 'screws': inputs['screws'][:1]})
    updated, before = api.confirm_wire_pull_left_shared_opening_strip_check(
        original, expected_snapshot=original, **inputs)
    assert updated['wire_pull_standard']['version'] == 11
    assert set(updated['wire_pull_standard']['left_shared_opening_strip_check']) == {
        'base_sha256','seam_u','strip_thickness_mm','cover_thickness_mm','screws'}
    target = tmp_path / 'strip-check.p6fold'
    write_project(target, {'schema':PROJECT_SCHEMA, 'snapshot':updated})
    reopened = read_project(target)['snapshot']
    after = api.project_wire_pull_left_shared_opening_strip_check_view(reopened)
    assert tuple(p.world_triangles for p in (before.strip,*before.covers)) == tuple(
        p.world_triangles for p in (after.strip,*after.covers))
    assert before.screw_pairs == after.screw_pairs
    assert before.strip.render_data.material.equals(after.strip.render_data.material)
    assert source.read_bytes() == original_bytes

    revoked = api.withdraw_wire_pull_left_shared_opening_strip_check(reopened)
    assert revoked == original
    output = tmp_path / 'real-existing'
    output.mkdir()
    api.save_wire_pull_saved_project_dxf(source,output,
        expected_source_sha256=api.inspect_wire_pull_saved_export(source).source_sha256)
    old = {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in output.glob('*.dxf')}
    assert old
    with pytest.raises(ValueError,match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(target)
    with pytest.raises(ValueError,match='WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(target,output,overwrite=True,
            expected_source_sha256=sha256(target.read_bytes()).hexdigest())
    assert old == {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in output.glob('*.dxf')}

    drift = deepcopy(reopened)
    drift['wire_pull_standard']['left_shared_opening_strip_check']['base_sha256'] = '0'*64
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.project_wire_pull_left_shared_opening_strip_check_view(drift)
    bad = deepcopy(reopened)
    bad['wire_pull_standard']['left_shared_opening_strip_check']['screws'][0]['host_u'] = 130.
    with pytest.raises(ValueError,match='MATERIAL_OR_OVERLAP|CONTACT_REQUIRED'):
        write_project(target,{'schema':PROJECT_SCHEMA,'snapshot':bad})
    assert read_project(target)['snapshot'] == reopened
