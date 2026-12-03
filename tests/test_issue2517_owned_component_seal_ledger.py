"""Real DXF writer partitions must remain exact through atomic publication."""
from hashlib import sha256

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.contracts import ManufacturingContext
from ae_engine.manufacturing_export import verified_dxf_content_digest
from gui_modules.project.export_actions import _commit_staged_project_export
from tests.test_issue2517_multi_door_indicator_plan import _case, _plan


def _real_stage(tmp_path):
    stage = tmp_path / "stage"
    stage.mkdir()
    cells, values, states = _case()
    plan = _plan(cells, values, states)
    partitions = [[], []]
    for index, (name, spec) in enumerate(plan):
        render = api.build_part_render_data(spec, ManufacturingContext())
        path = api.save_part_render_data_dxf(render, stage / name, verify_reopen=True)
        assert api.verify_saved_part_render_data_dxf(render, path).ok
        partitions[index != 0].append((name, verified_dxf_content_digest(path)))
    return stage, tuple(tuple(part) for part in partitions)


def test_disjoint_verified_dxf_partitions_publish_with_owner_guard(tmp_path):
    stage, partitions = _real_stage(tmp_path)
    seals = api.reconcile_verified_project_dxf_seals(stage, partitions)
    output = tmp_path / "out"
    output.mkdir()
    calls = []
    _commit_staged_project_export(stage, output, pre_commit_guard=lambda: calls.append(1),
                                  expected_manifest=seals, verify_moved_bytes=True)
    assert len(calls) >= 2
    assert {p.name for p in output.iterdir()} == {name for name, _ in seals}
    assert all(verified_dxf_content_digest(output / name) == digest for name, digest in seals)


@pytest.mark.parametrize("fault", ["owner", "component", "extra", "duplicate"])
def test_changed_ledger_never_replaces_existing_dxfs(tmp_path, fault):
    stage, partitions = _real_stage(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    original = {}
    for partition in partitions:
        for name, _ in partition:
            path = out / name
            path.write_bytes(b"old DXF " + name.encode())
            original[name] = (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
    if fault in ("owner", "component"):
        name = partitions[0 if fault == "owner" else 1][0][0]
        (stage / name).write_bytes(b"changed")
    elif fault == "extra":
        (stage / "extra.dxf").write_bytes(b"unexpected")
    else:
        partitions = (partitions[0], partitions[1] + partitions[0])
    with pytest.raises(ValueError):
        api.reconcile_verified_project_dxf_seals(stage, partitions)
    assert {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in out.iterdir()} == original


def test_owner_guard_failure_during_publish_restores_old_files(tmp_path):
    stage, partitions = _real_stage(tmp_path)
    seals = api.reconcile_verified_project_dxf_seals(stage, partitions)
    out = tmp_path / "out"
    out.mkdir()
    for name, _ in seals:
        (out / name).write_bytes(b"previous " + name.encode())
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in out.iterdir()}
    calls = []
    def guard():
        calls.append(1)
        if len(calls) == 3:
            raise ValueError("owner changed")
    with pytest.raises(ValueError, match="owner changed"):
        _commit_staged_project_export(stage, out, pre_commit_guard=guard,
                                      expected_manifest=seals, verify_moved_bytes=True)
    assert len(calls) == 3
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in out.iterdir()} == before
