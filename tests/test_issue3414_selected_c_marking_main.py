"""A selected multi-Bay C mark uses an existing physical owner in native Main."""
from copy import deepcopy
from collections import Counter
import tkinter as tk
from tkinter import filedialog

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, write_project
from tests.test_issue3414_saved_c_divider_marking import KEY, actual_sources, _bytes, _raw
from tests.test_issue3414_selected_side_frame_marking import (
    _draw_line, _main_export, _open_marking, _save_as, _select_main_bay,
)
from tests.test_issue3414_top_frame_marking import _button, _dialogs
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm


def test_selected_c_marking_editor_commits_only_current_bay_and_reopens(actual_sources, tmp_path, monkeypatch, caplog):
    from gui import Phase6PrimaryApplication

    errors = _dialogs(monkeypatch)
    seed = deepcopy(actual_sources[0][0])
    seed["receiving_layout"], _ = api.resize_receiving_operator_topology_with_removed_ids(
        seed["receiving_layout"], set_index=0, bay_count=2,
    )
    initial = write_project(tmp_path / "c-two-bay.p6fold", {"schema": PROJECT_SCHEMA, "snapshot": seed})
    root = tk.Tk()
    root.geometry("1300x800+0+0")
    try:
        host = Phase6PrimaryApplication(root)

        def load(path):
            host.load_phase6_project(path, open_designer=True)
            root.update()
            assert not errors, errors

        load(initial)
        plain, saved = _save_as(host, monkeypatch, tmp_path, "two-bay-c-unmarked")
        load(plain)
        owners = tuple(api.open_receiving_horizontal_divider_owner_receipt(
            saved, KEY, set_index=0, bay_index=i,
        ) for i in (0, 1))
        _select_main_bay(host, root, 1)
        baseline = _main_export(host, root, monkeypatch, tmp_path / "baseline-c")
        assert baseline and not errors, errors
        editor, state = _open_marking(host, root, KEY, errors)
        assert state.manual_marking_draft.owner_id == owners[1].owner_id
        _draw_line(host, root, editor, state)
        _button(editor, "取消全部").invoke()
        root.update()
        _, cancelled = _save_as(host, monkeypatch, tmp_path, "two-bay-c-cancelled")
        assert all(api.read_workspace_marking_owner_record(cancelled, row.owner_id) is None for row in owners)

        editor, state = _open_marking(host, root, KEY, errors)
        mark = _draw_line(host, root, editor, state)
        _actual_editor_confirm(editor)
        root.update()
        assert not errors, errors
        marked, result = _save_as(host, monkeypatch, tmp_path, "two-bay-c-marked")
        assert api.read_workspace_marking_owner_record(result, owners[0].owner_id) is None
        assert api.read_workspace_marking_owner_record(result, owners[1].owner_id)["features"] == (mark,)
        load(marked)
        _select_main_bay(host, root, 1)
        editor, state = _open_marking(host, root, KEY, errors)
        assert state.manual_marking_draft.owner_id == owners[1].owner_id
        assert tuple(m for m in state.live_context.feature_list if api.is_manual_mark(m)) == (mark,)
        _button(editor, "取消全部").invoke()
        root.update()
        _select_main_bay(host, root, 0)
        editor, state = _open_marking(host, root, KEY, errors)
        assert state.manual_marking_draft.owner_id == owners[0].owner_id
        assert not any(api.is_manual_mark(m) for m in state.live_context.feature_list)
        _button(editor, "取消全部").invoke()
        root.update()
        _select_main_bay(host, root, 1)
        output = _main_export(host, root, monkeypatch, tmp_path / "marked-c")
        assert output and not errors, errors
        import ezdxf
        assert output.keys() == baseline.keys()
        changed = []
        for name, path in output.items():
            doc = ezdxf.readfile(path)
            assert doc.header["$INSUNITS"] == 4 and not doc.audit().errors
            assert _raw(path, {"CUTTING", "BEND", "BLIND_HOLE"}) == _raw(
                baseline[name], {"CUTTING", "BEND", "BLIND_HOLE"},
            )
            old_ink, new_ink = _raw(baseline[name], {"MARKING"}), _raw(path, {"MARKING"})
            if old_ink != new_ink:
                assert new_ink[:len(old_ink)] == old_ink and len(new_ink) == len(old_ink) + 1
                assert Counter(ent.dxf.layer for ent in doc.modelspace()) == {
                    "CUTTING": 7, "BEND": 3, "MARKING": 3,
                }
                changed.append(name)
        assert changed == [
            "receiving_set_1__receiving_set_1_bay_2__box_body_divider_receiving-main_HORIZONTAL_C0_R0_R1.dxf",
        ]
        protected = _bytes(tmp_path / "marked-c")
        source_before = marked.read_bytes(), marked.stat().st_mtime_ns

        # Selecting the other Bay must never silently omit the confirmed mark.
        _select_main_bay(host, root, 0)
        _main_export(host, root, monkeypatch, tmp_path / "marked-c")
        assert errors and errors.pop()[1] == "所選實體板件身分已變更。請重新選擇原打標板件及欄位後再出圖。"
        assert "ROOT_MARKING_OWNER_STALE" in caplog.text
        caplog.clear()
        assert not errors and _bytes(tmp_path / "marked-c") == protected
        assert (marked.read_bytes(), marked.stat().st_mtime_ns) == source_before

        _select_main_bay(host, root, 1)
        # An already-replaced on-disk project is not a valid starting witness.
        from os import utime
        before_replace = marked.stat()
        marked.write_bytes(plain.read_bytes())
        _main_export(host, root, monkeypatch, tmp_path / "marked-c")
        assert errors and errors.pop()[1] == "中隔板的已保存打標來源已變更。請重新開啟原專案並確認板件後再出圖；本次不覆寫既有圖檔。"
        assert "C_DIVIDER_MARKING_SOURCE_CHANGED" in caplog.text
        caplog.clear()
        assert not errors and _bytes(tmp_path / "marked-c") == protected
        marked.write_bytes(source_before[0])
        utime(marked, ns=(before_replace.st_atime_ns, before_replace.st_mtime_ns))

        from fold_designer_bridge import _phase6_composition
        def pick_then_drift(**_kwargs):
            marked.write_bytes(source_before[0] + b"\n")
            return str(tmp_path / "marked-c")
        monkeypatch.setattr(filedialog, "askdirectory", pick_then_drift)
        _phase6_composition(host.fold_designer_app).export_selected_dxf_from_3d()
        root.update()
        assert errors and errors.pop()[1] == "中隔板的已保存打標來源已變更。請重新開啟原專案並確認板件後再出圖；本次不覆寫既有圖檔。"
        assert "C_DIVIDER_MARKING_SOURCE_CHANGED" in caplog.text
        caplog.clear()
        assert not errors and _bytes(tmp_path / "marked-c") == protected
        assert not tuple((tmp_path / "marked-c").glob(".whd-export-*"))

        # Simulate a concurrent file replacement at the actual final
        # publication boundary, after real Engine stages have been produced.
        from pathlib import Path
        from gui_modules.project import export_actions
        marked.write_bytes(source_before[0])
        utime(marked, ns=(before_replace.st_atime_ns, before_replace.st_mtime_ns))
        confirmed = []
        real_commit = export_actions._commit_staged_project_export
        def commit_then_drift(stage_folder, output_folder, **kwargs):
            assert len(tuple(Path(stage_folder).glob("*.dxf"))) == len(output)
            confirmed.append(stage_folder)
            marked.write_bytes(source_before[0] + b"\n")
            return real_commit(stage_folder, output_folder, **kwargs)
        monkeypatch.setattr(export_actions, "_commit_staged_project_export", commit_then_drift)
        _main_export(host, root, monkeypatch, tmp_path / "marked-c")
        assert confirmed
        assert errors and errors.pop()[1] == "中隔板的已保存打標來源已變更。請重新開啟原專案並確認板件後再出圖；本次不覆寫既有圖檔。"
        assert "C_DIVIDER_MARKING_SOURCE_CHANGED" in caplog.text
        assert not errors and _bytes(tmp_path / "marked-c") == protected
        assert not tuple((tmp_path / "marked-c").glob(".whd-export-*"))

    finally:
        root.destroy()


def test_selected_c_export_checks_only_ledgers_with_divider_marks():
    import pytest
    from ae_engine.operator_manual_marking import MANUAL_MARK_SOURCE
    from ae_engine.sheetmetal_feature_core import FeatureAnchor, ProfileFeature
    from ae_engine.sheetmetal_geometry import Vec2

    # The ordinary legacy projection supplies bays/NFB data, not a C layout schema.
    snapshot = {
        'cabinet_type': 'receiving',
        'receiving_layout': {'sets': [{'stable_id': 'setA', 'bays': [{'stable_id': 'bayA'}]}]},
    }
    mark = ProfileFeature(
        (Vec2(0, 0), Vec2(5, 0)), FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(0, 0),
        layer='MARKING', source_type=MANUAL_MARK_SOURCE,
    )
    record = {'source_sha256': 'a' * 64, 'features': (mark,)}

    def route():
        return api.plan_selected_receiving_c_main_export(
            snapshot, {'box_body': True}, current_workspace=None, group_mode=None,
        )

    assert route() is None
    snapshot[api.ROOT_MARKING_STORE_KEY] = {
        'schema_version': 1, 'records': {'root-owner:' + 'b' * 32: record},
    }
    assert route() is None
    snapshot[api.ROOT_MARKING_STORE_KEY]['records']['divider-owner:123456789abc4def890123456789abcd'] = record
    with pytest.raises(ValueError, match='unsupported Receiving layout schema'):
        route()
    snapshot[api.ROOT_MARKING_STORE_KEY]['schema_version'] = 0
    with pytest.raises(ValueError, match='ROOT_MARKING_STORE_SCHEMA_INVALID'):
        route()
