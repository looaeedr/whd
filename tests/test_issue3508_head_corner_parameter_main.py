"""The existing unlock opens a preview of the exact Engine head, not a type editor."""
import os
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_primary_part_dimensions_and_angles import _menu_choice


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != 'nt' and not os.environ.get('DISPLAY'), reason='requires a real Tk display')
def test_head_corner_parameter_unlock_previews_engine_2d_3d_without_committing(tmp_path, monkeypatch, caplog):
    import gui
    import fold_designer_bridge as bridge

    spec = WirePullBoxSpec(637, 411, 223, 3)
    mark = CircleFeature(2, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(85, 75), layer='MARKING')
    proposal = api.propose_wire_pull_holes(spec, manual=(('head', (mark,)),))
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    saved = tmp_path / 'head-corner.p6fold'
    write_project(saved, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
    original = saved.read_bytes()
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: errors.append(args))
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(saved))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: pytest.fail('CHECK opened DXF chooser'))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: pytest.fail('CHECK opened Save As'))
    root = tk.Tk()
    try:
        app = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = app.fold_designer_app
        designer.project_file_menu.invoke(0)
        root.update()
        controls = designer._wire_pull_source_controls
        _menu_choice(designer.part_choice_menu, '封頭')
        root.update()
        baseline = designer._phase6_committed_source_result.geometry
        before = baseline.part('head')
        designer.parameter_lock_button.invoke()
        root.update()
        assert controls._head_corner_frame.winfo_ismapped()
        controls.head_corner_amount.set('.25')
        caplog.clear()
        controls.head_corner_preview_button.invoke()
        assert '封頭尺寸不能小於目前截角' in controls.status.get()
        assert '重新預覽' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_HEAD_REAR_CORNER_CHECK_ADDS_MATERIAL' in caplog.text
        assert designer._phase6_committed_source_result.geometry is baseline

        controls.head_corner_amount.set('.75')
        controls.head_corner_preview_button.invoke()
        root.update()
        assert '截角預覽已更新' in controls.status.get(), controls.status.get()
        result = designer._phase6_committed_source_result
        after = result.geometry.part('head')
        assert 'WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY' in result.diagnostics.warnings
        assert before.render_data.material.difference(after.render_data.material).area == pytest.approx(50.625)
        assert after.formed_world_triangles != before.formed_world_triangles
        assert after.mounting_faces == before.mounting_faces
        assert result.geometry.part('box_body').formed_world_triangles == baseline.part('box_body').formed_world_triangles
        request = bridge._phase6_final_scene_view_request(designer)
        assert request.render_data.visible_part_keys == ('head',)
        artist = next(artist for artist, key in designer.final_scene_view._hole_pick_artists if key == 'head')
        assert designer.final_scene_view._formed_pick_meshes[artist] == after.formed_world_triangles
        assert designer.final_scene_view.last_cutting_material[0].equals(after.render_data.material)
        marks = lambda part: tuple(p for p in part.render_data.scene.primitives if p.layer == 'MARKING')
        assert marks(after) and marks(after) == marks(before)
        assert app.project_controller.committed_snapshot() == snapshot
        designer.project_file_menu.invoke(1)
        designer.project_file_menu.invoke(2)
        designer.output_export_button.invoke()
        assert sum('請先取消預覽' in str(error) for error in errors) == 2
        assert any('確認或取消' in str(error) and '儲存' in str(error) for error in errors)
        assert all('WIRE_PULL_PRIMARY_UNSAVED_EDIT' not in str(error) for error in errors)
        assert 'WIRE_PULL_PRIMARY_UNSAVED_EDIT' in caplog.text
        assert saved.read_bytes() == original
        controls.cancel_head_corner()
        root.update()
        restored = designer._phase6_committed_source_result.geometry.part('head')
        assert restored.render_data.material.equals(before.render_data.material)
        assert restored.formed_world_triangles == before.formed_world_triangles
        assert saved.read_bytes() == original
        controls.head_corner_amount.set('.75')
        controls.head_corner_preview_button.invoke()
        controls.head_corner_amount.set('.80')
        controls.head_corner_confirm_button.invoke()
        assert '重新預覽' in controls.status.get()
        assert app.project_controller.committed_snapshot() == snapshot
        controls.head_corner_amount.set('.75')
        controls.head_corner_confirm_button.invoke()
        assert '已確認' in controls.status.get(), controls.status.get()
        confirmed = app.project_controller.committed_snapshot()
        assert confirmed['wire_pull_standard']['version'] == 10
        target = tmp_path / 'corner-check.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(target))
        designer.project_file_menu.invoke(2)
        assert read_project(target)['snapshot'] == confirmed
        assert saved.read_bytes() == original
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(target))
        designer.project_file_menu.invoke(0)
        root.update()
        _menu_choice(designer.part_choice_menu, '封頭')
        root.update()
        controls = designer._wire_pull_source_controls
        assert controls.head_corner_amount.get() == '0.75'
        reopened = designer._phase6_committed_source_result.geometry.part('head')
        assert reopened.render_data.material.equals(after.render_data.material)
        assert reopened.formed_world_triangles == after.formed_world_triangles
        designer.output_export_button.invoke()
        assert '封頭截角' in str(errors[-1]) and '不可正式出圖' in str(errors[-1])
        assert 'WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY' not in str(errors[-1])
        assert 'WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY' in caplog.text
        with pytest.raises(ValueError, match='WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY'):
            api.inspect_wire_pull_saved_export(target)
        assert controls.preview_head_corner(withdraw=True)
        controls.head_corner_confirm_button.invoke()
        assert app.project_controller.committed_snapshot() == snapshot
        assert saved.read_bytes() == original
        assert read_project(target)['snapshot'] == confirmed
        print('真 Main：封頭解鎖、0.25T 拒絕、0.75T 同源 2D/3D、取消、拒漂移、確認、SaveAs/Open、出圖保護、還原')
    finally:
        root.destroy()


def test_saved_head_corner_check_rejects_drift_and_atomic_writer_preserves_original(tmp_path):
    from copy import deepcopy
    from hashlib import sha256
    from pathlib import Path

    spec = WirePullBoxSpec(637, 411, 223, 3)
    snapshot = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
    confirmed, _, _ = api.confirm_wire_pull_head_rear_corner_check(snapshot, amount_t=.75)
    original = Path(write_project(tmp_path / 'original.p6fold',
                                  {'schema': PROJECT_SCHEMA, 'snapshot': snapshot}))
    check = Path(write_project(tmp_path / 'check.p6fold',
                               {'schema': PROJECT_SCHEMA, 'snapshot': confirmed}))
    changed = deepcopy(confirmed)
    changed['wire_pull_standard']['spec']['width'] += 10
    with pytest.raises(ValueError, match='WIRE_PULL_HEAD_REAR_CORNER_CHECK_SOURCE_CHANGED'):
        api.project_wire_pull_head_rear_corner_check_view(changed)
    assert api.withdraw_wire_pull_head_rear_corner_check(read_project(check)['snapshot']) == snapshot
    output = tmp_path / 'dxf'
    output.mkdir()
    api.save_wire_pull_saved_project_dxf(original, output,
        expected_source_sha256=api.inspect_wire_pull_saved_export(original).source_sha256)
    original_outputs = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in output.glob('*.dxf')}
    assert original_outputs
    with pytest.raises(ValueError, match='WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY'):
        api.save_wire_pull_saved_project_dxf(check, output, overwrite=True,
            expected_source_sha256=sha256(check.read_bytes()).hexdigest())
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in output.glob('*.dxf')} == original_outputs


def test_saved_head_corner_check_requires_exact_integer_version(tmp_path):
    from copy import deepcopy
    import json

    spec = WirePullBoxSpec(637, 411, 223, 3)
    base = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))
    confirmed, _, _ = api.confirm_wire_pull_head_rear_corner_check(base, amount_t=.75)
    path = tmp_path / "good.p6fold"
    write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": confirmed})
    original = path.read_bytes(), path.stat().st_mtime_ns
    assert read_project(path)["snapshot"] == confirmed

    malformed = deepcopy(confirmed)
    malformed["wire_pull_standard"]["version"] = 10.0
    payload = json.loads(original[0])
    payload["snapshot"]["wire_pull_standard"]["version"] = 10.0
    bad_path = tmp_path / "bad.p6fold"
    bad_path.write_text(json.dumps(payload), encoding="utf-8")
    bad_original = bad_path.read_bytes(), bad_path.stat().st_mtime_ns
    for operation in (
        lambda: api.project_wire_pull_head_rear_corner_check_view(malformed),
        lambda: api.confirm_wire_pull_head_rear_corner_check(malformed, amount_t=.75),
        lambda: api.withdraw_wire_pull_head_rear_corner_check(malformed),
        lambda: read_project(bad_path),
        lambda: write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": malformed}),
    ):
        with pytest.raises(ValueError, match="WIRE_PULL_HEAD_REAR_CORNER_CHECK_SOURCE_REQUIRED"):
            operation()
    assert (path.read_bytes(), path.stat().st_mtime_ns) == original
    assert (bad_path.read_bytes(), bad_path.stat().st_mtime_ns) == bad_original



@pytest.mark.parametrize("invalid",[True,.25])
def test_cannot_repair_invalid_previous_head_corner(invalid):
    from copy import deepcopy
    spec=WirePullBoxSpec(637,411,223,3)
    base=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    source,_,_=api.confirm_wire_pull_head_rear_corner_check(base,amount_t=.75)
    source['wire_pull_standard']['head_rear_corner_check']['amount_t']=invalid
    before=deepcopy(source)
    with pytest.raises(ValueError) as replay:
        api.project_wire_pull_head_rear_corner_check_view(source)
    with pytest.raises(ValueError) as reconfirm:
        api.confirm_wire_pull_head_rear_corner_check(source,amount_t=.80)
    assert str(reconfirm.value) == str(replay.value)
    assert source==before

def test_reconfirm_valid_reopened_head_corner(tmp_path):
    spec=WirePullBoxSpec(637,411,223,3)
    base=api.build_wire_pull_project_snapshot(spec,api.propose_wire_pull_holes(spec))
    first,_,_=api.confirm_wire_pull_head_rear_corner_check(base,amount_t=.75)
    path=tmp_path/'first.p6fold'
    write_project(path,{'schema':PROJECT_SCHEMA,'snapshot':first})
    original=path.read_bytes(),path.stat().st_mtime_ns
    second,_,view=api.confirm_wire_pull_head_rear_corner_check(read_project(path)['snapshot'],amount_t=.80)
    _,readback,_,amount=api.project_wire_pull_head_rear_corner_check_view(second)
    assert amount==.80
    assert view.geometry.part('head').render_data.material.equals(readback.geometry.part('head').render_data.material)
    assert api.withdraw_wire_pull_head_rear_corner_check(second)==base
    with pytest.raises(ValueError,match="WIRE_PULL_HEAD_REAR_CORNER_CHECK_ONLY"):
        api.inspect_wire_pull_saved_export(path)
    assert (path.read_bytes(),path.stat().st_mtime_ns)==original
