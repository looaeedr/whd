"""Separate formal consent through the Main callback and real saved writer."""
from types import SimpleNamespace

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from gui_modules.application import wire_pull_source_controls as controls_module
from gui_modules.project import export_actions
from phase6_project_controller import Phase6ProjectController
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_three_cover_fixed_pair_controls import Text
from tests.test_issue3509_three_cover_fixed_pair_project import HOST, PAIRS, source


def test_main_formal_consent_cancel_drift_save_reopen_and_single_dxf(tmp_path, source, monkeypatch):
    v19, _ = source
    v21 = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
        v19, expected_snapshot=v19, identity=HOST, pair_rows=PAIRS)
    path = write_project(tmp_path/'committed-check.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':v21})
    raw = path.read_bytes()
    ctl = controls_module.WirePullSourceControls.__new__(controls_module.WirePullSourceControls)
    ctl.controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                           schema=PROJECT_SCHEMA, route_wire_pull=True)
    ctl.controller.load_wire_pull_preview(path)
    _, result, _ = api.project_wire_pull_three_independent_covers_workspace(v21)
    ctl.designer = SimpleNamespace(_phase6_3d_display_mode='assembly',
                                   _phase6_input_snapshot=dict(v21),
                                   _phase6_committed_source_result=result,
                                   _wire_pull_source_controls=ctl)
    ctl.host = SimpleNamespace(fold_designer_app=ctl.designer, project_controller=ctl.controller, root=None)
    ctl.status = Text()
    ctl._source_snapshot, ctl._source_epoch = v21, ctl.controller.project_load_epoch
    ctl._dirty, ctl._dirty_fields = False, set()
    ctl._preview = ctl._pending_part_fold_edit = None
    ctl.restore = lambda snapshot: setattr(ctl, '_source_snapshot', snapshot)
    ctl._display = lambda *_args, **_kwargs: None
    calls = []
    def no(*_a, **kw):
        calls.append(kw)
        return False

    monkeypatch.setattr(controls_module.messagebox, 'askyesno', no)
    assert not ctl.confirm_three_independent_manufacturing()
    assert calls[0]['default'] == 'no'
    assert path.read_bytes() == raw and ctl.controller.committed_snapshot() == v21

    def drift(*_a, **_kw):
        path.write_bytes(raw+b'\n')
        return True

    monkeypatch.setattr(controls_module.messagebox, 'askyesno', drift)
    assert not ctl.confirm_three_independent_manufacturing()
    assert 'WIRE_PULL_SAVED_SOURCE_CHANGED' in ctl.status.get()
    assert ctl.controller.committed_snapshot() == v21
    path.write_bytes(raw)

    monkeypatch.setattr(controls_module.messagebox, 'askyesno', lambda *_a, **_kw: True)
    errors, chooser = [], []
    target = tmp_path/'assembly.dxf'
    monkeypatch.setattr(export_actions.messagebox, 'showerror', lambda _title, value, **_: errors.append(value))
    monkeypatch.setattr(export_actions.messagebox, 'showinfo', lambda *_a, **_kw: None)
    monkeypatch.setattr(export_actions.filedialog, 'askdirectory', lambda **_: pytest.fail('split output chooser'))
    monkeypatch.setattr(export_actions.filedialog, 'asksaveasfilename', lambda **_: chooser.append(True) or str(target))

    assert ctl.confirm_three_independent_manufacturing(), ctl.status.get()
    formal = ctl.controller.committed_snapshot()
    assert formal['wire_pull_standard']['version'] == 22
    export_actions._export_primary_wire_pull_saved_dxf(ctl.host, ctl.designer, ctl.designer._phase6_committed_source_result)
    assert not chooser and errors and not target.exists()
    errors.clear()

    out = ctl.controller.save(tmp_path/'confirmed.p6fold', ctl.controller.committed_snapshot)
    ctl.controller.load_wire_pull_preview(out)
    ctl._source_epoch = ctl.controller.project_load_epoch
    assert read_project(out)['snapshot'] == formal
    assert api.inspect_wire_pull_saved_export(out, expected_snapshot=formal).composed_output
    export_actions._export_primary_wire_pull_saved_dxf(ctl.host, ctl.designer, ctl.designer._phase6_committed_source_result)
    assert not errors and chooser == [True]
    doc = ezdxf.readfile(target)
    assert doc.header['$INSUNITS'] == 4 and not doc.audit().errors
    assert list(tmp_path.glob('*.dxf')) == [target]
    assert path.read_bytes() == raw
