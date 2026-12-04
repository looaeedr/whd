"""Standard front seal uses the already confirmed Engine hole source."""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _export(path, output):
    check = api.inspect_wire_pull_saved_export(path)
    assert check.manufacturing_blocker is None
    paths = api.save_wire_pull_saved_project_dxf(
        path, output, expected_source_sha256=check.source_sha256)
    circles = {}
    for key, file in paths.items():
        doc = ezdxf.readfile(file)
        assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
        circles[key] = {(round(e.dxf.radius, 5),
                         tuple(round(v, 8) for v in e.dxf.center))
                        for e in doc.modelspace().query('CIRCLE')
                        if e.dxf.layer == 'CUTTING'}
    return {key: Path(path) for key, path in paths.items()}, circles


def _members(proposal, *, seal):
    return tuple(m for m in proposal.members if (m.kind == 'seal') is seal)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_main_standard_front_seal_cancel_confirm_save_and_reopen(tmp_path, monkeypatch):
    import gui
    spec = WirePullBoxSpec(637, 411, 223, 3)
    circle = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE,
                           Vec2(400., 200.), source_type='MANUAL_TEST')
    mark = replace(circle, layer='MARKING', diameter=2., offset=Vec2(420., 220.))
    manual = (('box_body', (circle, mark)),)
    original = api.propose_wire_pull_holes(
        spec, api.wire_pull_new_project_hole_options(), manual=manual)
    snapshot = api.build_wire_pull_project_snapshot(spec, original)
    project = write_project(tmp_path / 'front.p6fold',
                            {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
    before = project.read_bytes()
    old_paths, old_circles = _export(project, tmp_path / 'original-dxf')
    fingerprints = {key: (sha256(path.read_bytes()).digest(), path.stat().st_mtime_ns)
                    for key, path in old_paths.items()}
    root = tk.Tk()
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(project))
        designer.project_file_menu.invoke(0)
        root.update()
        win = designer._wire_pull_source_controls
        if not designer.parameter_settings_window.winfo_viewable():
            designer.parameter_lock_button.invoke()
            root.update()
        assert win.frame.winfo_viewable()
        assert win.front_seal_button.winfo_viewable(), 'standard front seal choice is unavailable'
        assert win.front_seal_enabled.get() is True
        win.front_seal_button.invoke()
        win.preview_button.invoke()
        assert win.proposal.options.seal is False
        assert _members(win.proposal, seal=False) == _members(original, seal=False)
        assert not _members(win.proposal, seal=True)
        assert win.controller.committed_snapshot() == snapshot
        win.cancel_button.invoke()
        assert win.front_seal_enabled.get() is True
        assert win.controller.committed_snapshot() == snapshot
        assert project.read_bytes() == before

        win.front_seal_button.invoke()
        win.confirm_button.invoke()
        committed = win.controller.committed_snapshot()
        assert committed['wire_pull_standard']['options']['seal'] is False
        target = tmp_path / 'front-seal-off.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(target))
        designer.project_file_menu.invoke(2)
        root.update()
        saved = read_project(target)['snapshot']
        assert saved == committed
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(target))
        designer.project_file_menu.invoke(0)
        root.update()
        win = designer._wire_pull_source_controls
        assert win.front_seal_enabled.get() is False
        assert win.proposal.manual == manual
        assert _members(win.proposal, seal=False) == _members(original, seal=False)
        _, off_circles = _export(target, tmp_path / 'confirmed-dxf')
        assert off_circles.keys() == old_circles.keys()
        lost = {key: sorted(r for r, _ in (values - off_circles[key]))
                for key, values in old_circles.items()}
        assert {key: radii for key, radii in lost.items() if radii} == {
            'box_body': [6.5, 6.5], 'lid': [8., 8.]}
        assert all(off_circles[key] <= old_circles[key] for key in old_circles)

        win.front_seal_button.invoke()
        win.confirm_button.invoke()
        assert win.proposal.options.seal is True
        assert _members(win.proposal, seal=True) == _members(original, seal=True)
        assert project.read_bytes() == before
        assert {key: (sha256(path.read_bytes()).digest(), path.stat().st_mtime_ns)
                for key, path in old_paths.items()} == fingerprints
    finally:
        root.destroy()
