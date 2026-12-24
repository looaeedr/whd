"""Actual saved right-cover v39 withdrawal retains the exact v37 CHECK owner.

The two fixtures were produced by the real public Engine project writer and
composed DXF writer, with unequal 2/4 mm covers and two endcap covers.
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import json

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
from ae_engine.project_feature_codec import _decode
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def test_saved_v39_preview_confirm_and_exact_v37_readback(tmp_path, monkeypatch):
    fixtures = Path(__file__).parent / 'fixtures'
    path = tmp_path / 'formal.p6fold'
    prior = tmp_path / 'existing-formal.dxf'
    copyfile(fixtures / 'issue3509_right_full_pairs_v39.p6fold', path)
    copyfile(fixtures / 'issue3509_right_full_pairs_v39.dxf', prior)
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    stamp = path.stat().st_mtime_ns
    assert digest == 'aac600fb06d59d90fec8fb7d98931f3d038407ee53b784de17027abc7b7182a4'
    prior_state = prior.read_bytes(), prior.stat().st_mtime_ns
    doc = ezdxf.readfile(prior)
    assert doc.units == 4 and not doc.audit().errors and len(doc.modelspace()) == 84
    # The expected witness is decoded from the fixture; preview must independently
    # validate the actual persisted bytes through the canonical project reader.
    formal = _decode(json.loads(raw))['snapshot']
    original = deepcopy(formal)
    source = deepcopy(formal)
    record = source['wire_pull_standard'].pop('right_full_pairs_formal')
    source['wire_pull_standard']['version'] = 37
    assert _digest(source) == record['base_sha256']
    assert source['wire_pull_standard']['right_shared_strip_check']['cover_thickness_by_id_mm'] == {
        'right_shared_opening_cover_a': 2.0, 'right_shared_opening_cover_b': 4.0,
    }
    a = 'right_shared_opening_cover_a'
    bad = deepcopy(formal)
    bad['wire_pull_standard']['right_full_pairs_formal']['bounds_by_cover'][a]['first_rotation_deg'] = False
    assert bad == formal and _digest(bad) != _digest(formal)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.preview_wire_pull_saved_right_full_pairs_withdrawal(path, snapshot=formal, expected_snapshot=bad)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_right_full_pairs_manufacturing_source(formal, expected_snapshot=bad)
    with pytest.raises(ValueError, match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.preview_wire_pull_saved_right_full_pairs_withdrawal(
            path, snapshot=formal, expected_snapshot=formal, expected_source_sha256='0'*64)
    bad_row = deepcopy(formal)
    bad_row['wire_pull_standard']['right_full_pairs_formal']['record_sha256'] = '0'*64
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_right_full_pairs_manufacturing_source(bad_row, expected_snapshot=bad_row)
    bad_candidate = deepcopy(source)
    bad_candidate['wire_pull_standard']['version'] = '37'
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_right_full_pairs_manufacturing_source(
            formal, expected_snapshot=formal, expected_withdrawn_snapshot=bad_candidate)
    from ae_engine.cabinet_types import wire_pull_right_shared_strip_project as strip_owner
    real_resolve = strip_owner._resolve
    calls = []
    def counted_resolve(*args, **kwargs):
        calls.append(1)
        return real_resolve(*args, **kwargs)
    monkeypatch.setattr(strip_owner, '_resolve', counted_resolve)
    candidate, preview, observed_sha = api.preview_wire_pull_saved_right_full_pairs_withdrawal(
        path, snapshot=formal, expected_snapshot=original, expected_source_sha256=digest)
    assert len(calls) == 3
    assert candidate == source and observed_sha == digest
    assert tuple(p.part_key for p in preview[1].geometry.parts) == (
        'box_body','head','tail','lid','head_flat_cover','tail_flat_cover',a,
        'right_shared_opening_cover_b','right_shared_opening_u_strip')
    assert formal == original and path.read_bytes() == raw and path.stat().st_mtime_ns == stamp
    assert (prior.read_bytes(), prior.stat().st_mtime_ns) == prior_state
    calls.clear()
    restored, confirmed = api.withdraw_wire_pull_right_full_pairs_manufacturing_source(
        formal, expected_snapshot=original, include_workspace=True, expected_withdrawn_snapshot=candidate)
    # Confirm is not allowed to reuse a cached result from the earlier preview.
    assert len(calls) == 3
    assert restored == source and confirmed[1].geometry == preview[1].geometry
    saved = write_project(tmp_path/'withdrawn.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':restored})
    reopened = read_project(saved)['snapshot']
    assert reopened == source and _digest(reopened) == record['base_sha256']
    with pytest.raises(ValueError):
        api.save_wire_pull_saved_project_composed_dxf(
            saved, prior, expected_source_sha256=sha256(saved.read_bytes()).hexdigest(), overwrite=True)
    assert (prior.read_bytes(), prior.stat().st_mtime_ns) == prior_state
    assert path.read_bytes() == raw and path.stat().st_mtime_ns == stamp


def test_v39_withdraw_expected_candidate_bool_alias_rejected():
    fixture = Path(__file__).parent / 'fixtures' / 'issue3509_right_full_pairs_v39.p6fold'
    formal = _decode(json.loads(fixture.read_bytes()))['snapshot']
    expected = deepcopy(formal)
    expected['wire_pull_standard'].pop('right_full_pairs_formal')
    expected['wire_pull_standard']['version'] = 37
    bad = deepcopy(expected)
    bad['wire_pull_standard']['right_shared_strip_check']['screws'][0]['cover_slot_rotation_deg'] = False
    assert bad == expected and _digest(bad) != _digest(expected)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_right_full_pairs_manufacturing_source(
            formal, expected_snapshot=formal, expected_withdrawn_snapshot=bad)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_right_full_pairs_manufacturing_source(
            formal, expected_snapshot=formal, include_workspace=1)


def test_saved_v39_preview_refuses_late_real_source_drift(tmp_path, monkeypatch):
    from ae_engine.cabinet_types import wire_pull_saved_export as owner
    fixture = Path(__file__).parent / 'fixtures' / 'issue3509_right_full_pairs_v39.p6fold'
    path = tmp_path / 'actual-v39.p6fold'
    copyfile(fixture, path)
    raw = path.read_bytes()
    saved = _decode(json.loads(raw))['snapshot']
    original = deepcopy(saved)
    real_read = owner._read_project_file
    calls = []

    def drift_after_real_read(*args, **kwargs):
        value = real_read(*args, **kwargs)
        calls.append(value[0])
        path.write_bytes(raw + b'\n')
        return value

    monkeypatch.setattr(owner, '_read_project_file', drift_after_real_read)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.preview_wire_pull_saved_right_full_pairs_withdrawal(
            path, snapshot=saved, expected_snapshot=original,
            expected_source_sha256=sha256(raw).hexdigest())
    assert calls == [sha256(raw).hexdigest()] and saved == original
    assert path.read_bytes() == raw + b'\n'
