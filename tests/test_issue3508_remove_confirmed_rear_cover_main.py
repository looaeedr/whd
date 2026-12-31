"""Real Main transaction removing an operator-confirmed rear cover."""
import os
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_rear_fixed_pairs_main_gui import (
    V3_FIXTURE, _open_main_project, _save_as_main_project,
)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != 'nt' and not os.environ.get('DISPLAY'), reason='requires native Tk on Windows or a live X display')
@pytest.mark.parametrize('with_left', [False, True])
def test_main_remove_confirmed_rear_cover_cancel_save_open(tmp_path, monkeypatch, with_left):
    from gui import Phase6PrimaryApplication

    source = read_project(V3_FIXTURE)['snapshot']
    if with_left:
        source = api.edit_wire_pull_rear_fixed_left_opening_source(
            source, identity=('box_body','left'), bounds=(45,270,105,320))
    path = write_project(tmp_path / 'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source})
    original_bytes = path.read_bytes()
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kwargs: errors.append(args))
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    root.report_callback_exception = lambda *args: errors.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        _open_main_project(designer, root, monkeypatch, path)
        controls = designer._wire_pull_source_controls
        assert controls.cover_enabled.get()
        assert all(widget.instate(('!disabled',)) for widget in
                   (controls.preview_button, controls.confirm_button, controls.cancel_button))
        controls.cover_button.invoke()
        assert not controls.cover_enabled.get()
        assert controls.preview_button.invoke(), controls.status.get()
        root.update()
        assert controller.committed_snapshot() == source
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == source
        assert path.read_bytes() == original_bytes
        assert controls.cover_enabled.get()
        controls.cover_button.invoke()
        assert controls.confirm_button.invoke(), controls.status.get()
        root.update()
        result = controller.committed_snapshot()
        row = result['wire_pull_standard']
        assert row['version'] == 1 and 'rear_flat_cover' not in row and 'rear_fixed_holes' not in row
        assert row['identity']['holes'] == source['wire_pull_standard']['identity']['holes'][:16]
        assert api.wire_pull_rear_opening_bounds(controls.proposal) is None
        assert api.wire_pull_left_opening_bounds(controls.proposal) == ((45.,270.,105.,320.) if with_left else None)
        out = tmp_path / 'saved.p6fold'
        _save_as_main_project(designer, root, monkeypatch, out)
        _open_main_project(designer, root, monkeypatch, out)
        assert controller.committed_snapshot() == result
        assert read_project(out)['snapshot'] == result
        receipt = api.inspect_wire_pull_saved_export(out)
        print('MAIN_REMOVED', 'left', with_left, 'blocker', receipt.manufacturing_blocker, 'holes', len(row['identity']['holes']), flush=True)
        assert receipt.manufacturing_blocker is None
        dest = tmp_path / 'bare-four-dxfs'
        dest.mkdir()
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kwargs: str(dest))
        monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kwargs: None)
        designer.output_export_button.invoke()
        root.update()
        assert {file.stem for file in dest.glob('*.dxf')} == {'box_body', 'head', 'tail', 'lid'}
        for path_dxf in dest.glob('*.dxf'):
            document = ezdxf.readfile(path_dxf)
            assert document.units == 4 and not document.audit().errors
        assert path.read_bytes() == original_bytes
        assert not errors, errors
    finally:
        root.destroy()
