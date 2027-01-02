"""Selected EndCap replay keeps only actual source-backed NFB dependencies."""
from copy import deepcopy

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.receiving_nfb_committed_final_scene import apply_committed_csv_v5_to_canonical_parts
from tests.test_issue1502_csv_is_only_normal_finalscene_source import _current


def test_selected_endcap_retains_only_actual_committed_nfb_base():
    snapshot = _current()
    assert snapshot['nfb_config_submitted'] is True
    parts = ('box_body', 'base_plate', 'head')
    assert api.selected_endcap_marking_request_part_keys(snapshot, parts, 'head') == parts
    without_base = ('box_body', 'head')
    assert api.selected_endcap_marking_request_part_keys(snapshot, without_base, 'head') == without_base
    with pytest.raises(ValueError, match='NFB_COMMITTED_CSV_REAL_BASE_PART_MISSING'):
        apply_committed_csv_v5_to_canonical_parts(snapshot, ())
    ordinary = deepcopy(snapshot)
    ordinary['nfb_config_submitted'] = False
    assert api.selected_endcap_marking_request_part_keys(ordinary, parts, 'head') == ('box_body', 'head')


def test_native_head_missing_real_base_stays_blocked(tmp_path, monkeypatch, caplog):
    import tkinter as tk
    from tkinter import messagebox
    from gui import Phase6PrimaryApplication
    from tests.test_issue3414_scoped_marking_proto import _raw_write, _real_source, _resize

    source = _resize(_real_source(), 1)
    source['existing_parts'] = ['box_body', 'head']
    if isinstance(source.get('workspace'), dict):
        source['workspace']['existing_parts'] = ['box_body', 'head']
    path = _raw_write(tmp_path / 'missing-base.p6fold', source)
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda title, text, **kw: errors.append((title, text)))
    try:
        host = Phase6PrimaryApplication(root)
        assert host.load_phase6_project(path, open_designer=True)
        root.update()
        designer = host.fold_designer_app
        designer.remove_part('base_plate')
        root.update()
        assert 'base_plate' not in designer.designer_workspace.available_parts
        designer.activate_part('head')
        root.update()
        assert host.open_part_hole_editor('head') is None
        assert errors[-1] == ("開孔失敗", "已確認 NFB 設定缺少對應的實體底板，請恢復原底板並核對欄位後再開孔。")
        assert "NFB_COMMITTED_CSV_REAL_BASE_PART_MISSING" in caplog.text
    finally:
        root.destroy()
