"""True Main saved independent-cover export diagnostics."""
from hashlib import sha256
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from test_issue3509_wire_pull_split_main import _dxf_files, _source, pytestmark


def test_primary_main_independent_saved_export_diagnostics(tmp_path, monkeypatch, caplog):
    """Saved-source qualification and workspace messages must agree."""
    import json
    from copy import deepcopy
    import pytest
    from gui import Phase6PrimaryApplication
    from ae_engine.cabinet_types import wire_pull_independent_cover_project as owner
    from ae_engine.project_feature_codec import _encode
    from test_issue3509_independent_cover_fixed_pairs import WIDE_OPENINGS, WIDE, A, B

    required = 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_SAVED_EXPORT_REQUIRES_VALIDATION'
    supplied = os.environ.get('WHD3509_SAVED_PAIRS')
    if supplied:
        fixture = Path(supplied)
        original_bytes = fixture.read_bytes()
        assert sha256(original_bytes).hexdigest() == '85c4ec105f8713f102e6e255dd04003be53049fad992397421c77e4e651372ff'
        both = read_project(fixture)['snapshot']
        base, _ = owner.validate(both)
    else:
        source, _ = _source()
        base = api.edit_wire_pull_left_split_openings_source(source, identity=('box_body','left'), openings=WIDE_OPENINGS, expected_snapshot=source)
    old = owner.confirm(base, expected_snapshot=base, identity=('box_body','left'), placements=WIDE)
    one = owner.confirm_fixed_pairs(old, expected_snapshot=old, identity=('box_body','left'), opening_id='slice-a', corner_centers_uv=A, first_rotation_deg=0)
    if not supplied:
        both = owner.confirm_fixed_pairs(one, expected_snapshot=one, identity=('box_body','left'), opening_id='slice-b', corner_centers_uv=B, first_rotation_deg=90)
    remaining = owner.withdraw(both, expected_snapshot=both, opening_id='slice-a')
    paths = {}
    for name, snapshot in (('both', both), ('old', old), ('one', one), ('remaining', remaining)):
        path = tmp_path / (name + '.p6fold')
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
        paths[name] = path
    raw = {p:p.read_bytes() for p in paths.values()}
    witness_dir = os.environ.get('WHD3509_DXF_WITNESS')
    witness = _dxf_files(Path(witness_dir)) if witness_dir else None
    messages, errors, choosers = [], [], []
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    root.report_callback_exception = lambda *args: errors.append(args)
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'askyesnocancel', lambda *args, **kw: False)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *args, **kw: False)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pytest.fail('legacy folder chooser'))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: choosers.append(kw) or '')
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer, controller = host.fold_designer_app, host.project_controller
        menu = designer.project_file_menu

        def load(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
            menu.invoke(0)
            root.update()
            assert Path(controller.project_path) == path, messages
            return designer._wire_pull_source_controls

        controls = load(paths['both'])
        receipt = api.inspect_wire_pull_saved_export(paths['both'], expected_snapshot=both)
        warnings = api.project_wire_pull_left_independent_covers_workspace(both)[1].diagnostics.warnings
        banner = controls._check_banner.cget('text')
        print('saved blocker:', receipt.manufacturing_blocker, 'workspace:', warnings, 'Main:', banner, flush=True)
        assert receipt.manufacturing_blocker is None
        assert (warnings, banner) == ((required,), '獨立蓋板來源已確認；正式 DXF 需通過 Engine 來源驗證。')
        designer.output_export_button.invoke()
        assert len(choosers) == 1
        single = tmp_path / 'only.dxf'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(single))
        designer.output_export_button.invoke()
        import ezdxf
        doc = ezdxf.readfile(single)
        assert doc.units == 4 and not doc.audit().errors
        assert len(tuple(tmp_path.glob('*.dxf'))) == 1
        assert '已輸出一個合圖 DXF' in str(messages[-1])
        saved_as = tmp_path/'saved-as.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(saved_as))
        menu.invoke(2)
        root.update()
        controls = load(saved_as)
        assert controls._check_banner.cget('text') == banner
        assert read_project(saved_as)['snapshot'] == both
        controls.independent_cover_remove_id.set('slice-a')
        assert controls.preview_independent_covers(remove=True)
        assert '不可正式出圖' in controls._check_banner.cget('text')
        designer.output_export_button.invoke()
        assert '確認或取消' in str(messages[-1]) and '儲存' in str(messages[-1])
        assert 'WIRE_PULL_PRIMARY_UNSAVED_EDIT' not in str(messages[-1])
        assert 'WIRE_PULL_PRIMARY_UNSAVED_EDIT' in caplog.text
        assert len(choosers) == 1
        assert controls.cancel_independent_covers()
        assert controls._check_banner.cget('text') == banner
        assert controller.committed_snapshot() == both
        single_witness = single.read_bytes(), single.stat().st_mtime_ns
        for name in ('old', 'one', 'remaining'):
            controls = load(paths[name])
            assert owner.BLOCKER in designer._phase6_committed_source_result.diagnostics.warnings
            assert '不可正式出圖' in controls._check_banner.cget('text')
            before = paths[name].read_bytes(), paths[name].stat().st_mtime_ns
            caplog.clear()
            designer.output_export_button.invoke()
            assert '獨立蓋板' in str(messages[-1]) and '不可正式出圖' in str(messages[-1])
            assert '配對孔' in str(messages[-1]) and owner.BLOCKER not in str(messages[-1])
            assert owner.BLOCKER in caplog.text and len(choosers) == 1
            assert (paths[name].read_bytes(), paths[name].stat().st_mtime_ns) == before
            assert (single.read_bytes(), single.stat().st_mtime_ns) == single_witness
            print(name, 'blocked:', controls._check_banner.cget('text'), flush=True)
        controls = load(paths['both'])
        tampered = deepcopy(both)
        tampered['wire_pull_standard'][owner.RECORD]['base_sha256'] = '0'*64
        with pytest.raises(ValueError, match='SOURCE_CHANGED'):
            api.project_wire_pull_left_independent_covers_workspace(tampered)
        paths['both'].write_text(json.dumps(_encode({'schema':PROJECT_SCHEMA,'snapshot':tampered})), encoding='utf-8')
        caplog.clear()
        tampered_witness = paths['both'].read_bytes(), paths['both'].stat().st_mtime_ns
        designer.output_export_button.invoke()
        assert '來源已變更' in str(messages[-1]) and '重新開啟' in str(messages[-1])
        assert 'SOURCE_CHANGED' not in str(messages[-1]) and 'SOURCE_CHANGED' in caplog.text
        assert len(choosers) == 1 and (paths['both'].read_bytes(), paths['both'].stat().st_mtime_ns) == tampered_witness
        assert (single.read_bytes(), single.stat().st_mtime_ns) == single_witness
        paths['both'].write_bytes(raw[paths['both']])
        assert all(p.read_bytes() == data for p,data in raw.items())
        if supplied:
            assert fixture.read_bytes() == original_bytes
        if witness is not None:
            assert _dxf_files(Path(witness_dir)) == witness
        assert not errors, errors
    finally:
        root.destroy()



def test_main_saved_right_corner_check_fresh_open_save_as_reopen(tmp_path, monkeypatch):
    """A real persisted v38 projects nine parts but never admits formal DXF."""
    import shutil
    import pytest
    from gui import Phase6PrimaryApplication
    fixture = Path(__file__).parent / 'fixtures' / 'issue3509_right_shared_corners_v38.p6fold'
    source = tmp_path / 'right-corners-check.p6fold'
    shutil.copyfile(fixture, source)
    original = (source.read_bytes(), source.stat().st_mtime_ns)
    # Fixture identity is newline-stable across Git checkouts; writer guards use raw bytes.
    assert sha256(original[0].replace(b'\r\n', b'\n')).hexdigest() == 'b6450928fa3ad63d99063288bcdd997ad067cf3268c97bfb0cf514bff75b9fea'
    saved = tmp_path / 'right-corners-reopened.p6fold'
    active, errors, choices, callbacks = [source], [], [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(active[0]))
    monkeypatch.setattr(messagebox, 'showerror', lambda _, message, **kw: errors.append(message))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesnocancel', lambda *a, **kw: False)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pytest.fail('CHECK opened DXF folder chooser'))
    def picker(**kwargs):
        if 'DXF' in kwargs.get('title', ''):
            pytest.fail('CHECK opened DXF chooser')
        choices.append(saved)
        return str(saved)
    monkeypatch.setattr(filedialog, 'asksaveasfilename', picker)
    root = tk.Tk(); root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *a: callbacks.append(str(a[-1]))
    try:
        host = Phase6PrimaryApplication(root); root.update()
        app = host.fold_designer_app; controller = host.project_controller
        app.project_file_menu.invoke(0); root.update()
        assert controller.project_path == str(source) and not errors and not callbacks
        snapshot = controller.committed_snapshot()
        assert snapshot['wire_pull_standard']['version'] == 38
        geometry = app._phase6_committed_source_result.geometry
        assert len(geometry.parts) == 9
        assert app._phase6_committed_source_result.diagnostics.warnings == ('WIRE_PULL_RIGHT_SHARED_CORNERS_CHECK_ONLY',)
        controls = app._wire_pull_source_controls
        assert controls.preview_button.instate(('disabled',))
        assert controls.right_strip_preview_button.instate(('disabled',))
        assert controls.right_strip_withdraw_button.instate(('disabled',))
        app.output_export_button.invoke(); root.update()
        assert errors and '四角配對僅供檢查' in errors[-1] and not choices
        errors.clear()
        app.project_file_menu.invoke(2); root.update()
        assert choices == [saved] and saved.is_file() and not errors
        active[:] = [saved]
        app.project_file_menu.invoke(0); root.update()
        assert controller.project_path == str(saved) and controller.committed_snapshot() == snapshot
        assert app._phase6_committed_source_result.geometry == geometry
        assert not errors and not callbacks
        app.output_export_button.invoke(); root.update()
        assert errors and '四角配對僅供檢查' in errors[-1] and choices == [saved]
        assert (source.read_bytes(), source.stat().st_mtime_ns) == original
        assert fixture.read_bytes() == original[0]
    finally:
        root.destroy()


def test_main_saved_right_corner_check_defaults_keep_review_only(tmp_path, monkeypatch):
    """Edit the common defaults through the actual saved v38 owner; never export CHECK."""
    import shutil
    import pytest
    from gui import Phase6PrimaryApplication

    fixture = Path(__file__).parent / 'fixtures' / 'issue3509_right_shared_corners_v38.p6fold'
    source = tmp_path / 'source.p6fold'
    shutil.copyfile(fixture, source)
    original = source.read_bytes(), source.stat().st_mtime_ns
    dest = tmp_path / 'edited.p6fold'
    active, errors, callbacks, choices = [source], [], [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(active[0]))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pytest.fail('CHECK opened folder chooser'))
    monkeypatch.setattr(messagebox, 'showerror', lambda _, msg, **kw: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'showwarning', lambda *a, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *a, **kw: True)
    monkeypatch.setattr(messagebox, 'askyesnocancel', lambda *a, **kw: False)
    def picker(**kw):
        assert 'DXF' not in kw.get('title', '')
        choices.append(dest)
        return str(dest)
    monkeypatch.setattr(filedialog, 'asksaveasfilename', picker)
    root = tk.Tk(); root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *a: callbacks.append(str(a[-1]))
    try:
        host = Phase6PrimaryApplication(root); root.update()
        app, controller = host.fold_designer_app, host.project_controller
        def opened():
            app.project_file_menu.invoke(0); root.update()
            assert controller.project_path == str(active[0])
            if not app.parameter_settings_window.winfo_viewable():
                app.parameter_lock_button.invoke(); root.update()
            c = app._wire_pull_source_controls._hole_defaults_controls
            assert c.entries['anchor_near'].instate(['!disabled'])
            assert not callbacks and not errors
            return c
        c = opened()
        src = controller.committed_snapshot()
        before = app._phase6_committed_source_result.geometry
        def preview():
            c.fields['anchor_near'].set('110')
            c.anchor_face_vars['rear'].set(False); c.anchor_face_vars['lid'].set(True)
            assert c.preview_button.invoke() == 1, c.status.get()
            root.update()
        preview()
        assert controller.committed_snapshot() == src
        assert c.cancel_button.invoke() == 1, c.status.get()
        root.update()
        assert app._phase6_committed_source_result.geometry == before
        preview()
        assert c.confirm_button.invoke() == 1, c.status.get()
        root.update()
        edited = controller.committed_snapshot()
        row = edited['wire_pull_standard']
        assert row['version'] == 38 and row['options']['defaults']['anchor_near'] == 110.
        for k in ('bounds_by_cover', 'max_pitch_mm'):
            assert row['right_shared_corners_check'][k] == src['wire_pull_standard']['right_shared_corners_check'][k]
        assert app._phase6_committed_source_result.diagnostics.warnings == ('WIRE_PULL_RIGHT_SHARED_CORNERS_CHECK_ONLY',)
        app.project_file_menu.invoke(2); root.update()
        assert choices == [dest] and read_project(dest)['snapshot'] == edited
        active[:] = [dest]
        opened()
        assert controller.committed_snapshot() == edited
        assert len(app._phase6_committed_source_result.geometry.parts) == 9
        app.output_export_button.invoke(); root.update()
        assert errors and '四角配對僅供檢查' in errors[-1] and choices == [dest]
        assert not callbacks
        assert (source.read_bytes(), source.stat().st_mtime_ns) == original
    finally:
        root.destroy()
