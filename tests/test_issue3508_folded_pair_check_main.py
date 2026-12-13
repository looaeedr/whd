"""Native Main confirms and replays a CHECK, never manufacturing."""
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_confirms_reopens_and_withdraws_folded_pair(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication

    spec = WirePullBoxSpec(637, 411, 223, 3)
    plan = api.set_wire_pull_left_opening(api.propose_wire_pull_holes(spec),
                                          flat_bounds=(65, 20, 125, 70))
    base = api.build_wire_pull_project_snapshot(spec, plan)
    v8 = api.confirm_wire_pull_operator_folded_cover_check(
        base, face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
        fold_length=20, core_length=180, span=100, thickness=4)
    source = write_project(tmp_path / 'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': v8})
    source_raw = source.read_bytes()
    saved = tmp_path / 'paired.p6fold'
    withdrawn = tmp_path / 'withdrawn.p6fold'
    errors, callbacks, choosers = [], [], []
    monkeypatch.setattr(messagebox, 'showerror', lambda _title, msg, **_k: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_a, **_k: None)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_k: choosers.append(True))
    root = tk.Tk()
    root.report_callback_exception = lambda *_a: callbacks.append(_a[-1])
    try:
        host = Phase6PrimaryApplication(root)
        d = host.fold_designer_app
        c = host.project_controller

        def open_(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_k: str(path))
            d.project_file_menu.invoke(0)
            root.update()
            return d._wire_pull_source_controls

        def saveas(path):
            monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_k: str(path))
            d.project_file_menu.invoke(2)
            root.update()

        pair = open_(source)

        def enter_pair():
            for name, value in dict(
                    host_type='圓孔', host_diameter='5.3', host_u='145', host_v='80',
                    cover_type='長條孔', cover_u='140', cover_v='80', group='saved-main',
                    cover_slot_width='9', cover_slot_length='13', cover_slot_direction='沿 U').items():
                pair.left_pair_fields[name].set(value)

        enter_pair()
        assert pair.preview_left_pair(), pair.status.get()
        source.write_bytes(source_raw + b'\n')
        assert not pair.confirm_left_pair()
        assert '來源已變更' in pair.status.get() and c.committed_snapshot() == v8
        assert not saved.exists()
        source.write_bytes(source_raw)
        pair = open_(source)
        enter_pair()
        assert pair.preview_left_pair(), pair.status.get()
        pair.left_pair_confirm_button.invoke()
        root.update()
        snapshot = c.committed_snapshot()
        assert snapshot['wire_pull_standard']['version'] == 34, (pair.status.get(), callbacks)
        saveas(saved)
        before = saved.read_bytes(), saved.stat().st_mtime_ns
        assert read_project(saved)['snapshot'] == snapshot
        pair = open_(saved)
        assert c.committed_snapshot() == snapshot
        replay = api.replay_wire_pull_left_folded_cover_fixed_pair_check_source(snapshot)
        assert d._phase6_committed_source_result.geometry == replay.geometry
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_k: choosers.append(True))
        d.output_export_button.invoke()
        assert errors and '不可正式出圖' in errors[-1] and not choosers
        pair.left_pair_remove_button.invoke()
        root.update()
        assert c.committed_snapshot() == snapshot
        pair.left_pair_cancel_button.invoke()
        root.update()
        assert c.committed_snapshot() == snapshot
        pair.left_pair_remove_button.invoke()
        pair.left_pair_confirm_button.invoke()
        root.update()
        assert c.committed_snapshot() == v8, (pair.status.get(), callbacks)
        saveas(withdrawn)
        open_(withdrawn)
        assert c.committed_snapshot() == v8
        assert (saved.read_bytes(), saved.stat().st_mtime_ns) == before
        assert source.read_bytes() == source_raw and not callbacks
    finally:
        root.destroy()
