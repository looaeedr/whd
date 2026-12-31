from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.contracts import EndCapPartSpec, ManufacturingContext
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _files(path):
    return {item.name: (sha256(item.read_bytes()).hexdigest(), item.stat().st_mtime_ns)
            for item in path.iterdir() if item.is_file()}


def _seed_real_dxfs(path):
    path.mkdir()
    for index, key in enumerate(('box_body', 'head', 'tail', 'lid')):
        mark = CircleFeature(2, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(100, 100), layer='MARKING')
        spec = EndCapPartSpec(width=500 + index * 20, height=600, depth=200, thickness=2,
                              frame_width=25, model_name='金庫型', is_tail=key == 'tail', holes=(mark,))
        render = api.build_part_render_data(spec, ManufacturingContext(resource_root=Path.cwd()))
        output = path / f'{key}.dxf'
        api.save_part_render_data_dxf(render, output, verify_reopen=True)
        assert api.verify_saved_part_render_data_dxf(render, output).ok


def _assert_main_formal_four_dxfs(root, designer, monkeypatch, dest):
    dest.mkdir()
    pickers, errors = [], []
    with monkeypatch.context() as output_dialogs:
        output_dialogs.setattr(filedialog, 'askdirectory', lambda **kw: pickers.append(kw) or str(dest))
        output_dialogs.setattr(messagebox, 'showerror', lambda *a, **kw: errors.append(a))
        output_dialogs.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
        designer.output_export_button.invoke()
        root.update()
    assert not errors, errors
    assert len(pickers) == 1
    assert {p.stem for p in dest.glob("*.dxf")} == {"box_body", "head", "tail", "lid"}
    for path in dest.glob("*.dxf"):
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors


def _main_open(root, monkeypatch, source):
    import gui
    host = gui.Phase6PrimaryApplication(root)
    root.update()
    initial = tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel))
    designer = host.fold_designer_app
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kwargs: str(source))
    designer.project_file_menu.invoke(0)
    root.update()
    assert tuple(c for c in root.winfo_children() if isinstance(c, tk.Toplevel)) == initial
    window = designer._wire_pull_source_controls
    if not designer.parameter_settings_window.winfo_viewable():
        designer.parameter_lock_button.invoke()
        root.update()
    assert window.frame.winfo_viewable() and window.controller is host.project_controller
    return host, designer, window


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != 'nt' and not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_rear_opening_gui_confirm_cancel_reopen_preserves_four_dxf(tmp_path, monkeypatch):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    rear = next(face for face in api.resolve_standard_cabinet_topology(spec).part('box_body').mounting_faces
                if face.face_id == 'rear')
    left, bottom, right, top = rear.flat_bounds
    cx, cy = (left + right) / 2, (bottom + top) / 2
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(cx + 65, cy))
    marking = replace(hole, layer='MARKING', offset=Vec2(cx - 65, cy))
    original = api.propose_wire_pull_holes(spec, manual=(('box_body', (hole, marking)),))
    source = tmp_path / 'source.p6fold'
    write_project(source, {'schema': PROJECT_SCHEMA,
                           'snapshot': api.build_wire_pull_project_snapshot(spec, original)})
    dxf_dir = tmp_path / 'existing-dxf'
    _seed_real_dxfs(dxf_dir)
    before_dxf = _files(dxf_dir)

    root = tk.Tk()
    try:
        host, designer, window = _main_open(root, monkeypatch, source)
        assert window.rear_face_bounds.get().startswith('後面範圍：')
        assert not window.rear_opening_enabled.get()
        from tests.test_issue3508_wire_pull_front_face_selection import _click_face
        window.axis.view_init(elev=20, azim=215, vertical_axis='y')
        window.axis.figure.canvas.draw()
        rear_face = next(
            face for face in designer._phase6_committed_source_result.geometry.part('box_body').mounting_faces
            if face.face_id == 'rear'
        )
        _click_face(root, window, rear_face)
        assert window._mesh_selected_face == ('box_body', 'rear')
        assert window._mesh_face_selector.current() == 2
        assert window.rear_opening_enabled.get()
        for key, value in zip(('left', 'bottom', 'right', 'top'),
                              (cx - 50, cy - 40, cx + 50, cy + 40)):
            window.rear_opening_fields[key].set(str(value))
        window.confirm_button.invoke()
        confirmed = window.controller.committed_snapshot()
        assert dict(window.proposal.manual)['box_body'][:2] == (hole, marking)
        assert api.wire_pull_rear_opening_bounds(window.proposal) == pytest.approx(
            (cx - 50, cy - 40, cx + 50, cy + 40))

        window.rear_opening_fields['left'].set(str(cx - 45))
        window.preview_button.invoke()
        assert window._preview is not None, window.status.get()
        window.cancel_button.invoke()
        assert window.controller.committed_snapshot() == confirmed
        assert api.wire_pull_rear_opening_bounds(window.proposal) == pytest.approx(
            (cx - 50, cy - 40, cx + 50, cy + 40))

        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kwargs: str(source))
        designer.project_file_menu.invoke(2)
        root.update()
        designer.project_file_menu.invoke(0)
        root.update()
        assert designer._wire_pull_source_controls is window
        assert host.project_controller is window.controller
        assert window.rear_opening_enabled.get()
        assert window._mesh_selected_face == ('box_body', 'rear')
        assert window._mesh_face_selector.current() == 2
        assert api.wire_pull_rear_opening_bounds(window.proposal) == pytest.approx(
            (cx - 50, cy - 40, cx + 50, cy + 40))

        assert read_project(source)["snapshot"]["wire_pull_standard"]["version"] == 1
        _assert_main_formal_four_dxfs(root, designer, monkeypatch, tmp_path / "formal-rear-without-cover")
        assert _files(dxf_dir) == before_dxf
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != 'nt' and not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_rear_opening_gui_replaces_old_bounds_before_new_dimension_validation(tmp_path, monkeypatch):
    old_spec = WirePullBoxSpec(843, 411, 223, 3)
    old_bounds = (970, 150, 1030, 210)
    original = api.propose_wire_pull_holes_with_rear_opening(
        old_spec, flat_bounds=old_bounds)
    source = tmp_path / 'old-opening.p6fold'
    write_project(source, {'schema': PROJECT_SCHEMA,
                           'snapshot': api.build_wire_pull_project_snapshot(old_spec, original)})

    root = tk.Tk()
    try:
        host, designer, window = _main_open(root, monkeypatch, source)
        window.fields['width'].set('637')
        new_bounds = (400, 150, 500, 210)
        for key, value in zip(('left', 'bottom', 'right', 'top'), new_bounds):
            window.rear_opening_fields[key].set(str(value))
        window.preview_button.invoke()
        assert window._preview is not None, window.status.get()
        assert not window.proposal.conflicts
        assert window.proposal.spec.width == 637
        assert api.wire_pull_rear_opening_bounds(window.proposal) == pytest.approx(new_bounds)

        window.confirm_button.invoke()
        committed = window.controller.committed_snapshot()
        window.fields['width'].set('700')
        window.preview_button.invoke()
        assert window._preview is not None, window.status.get()
        window.cancel_button.invoke()
        assert window.controller.committed_snapshot() == committed
        assert window.proposal.spec.width == 637
        assert api.wire_pull_rear_opening_bounds(window.proposal) == pytest.approx(new_bounds)

        designer.project_file_menu.invoke(1)
        root.update()
        designer.project_file_menu.invoke(0)
        root.update()
        assert designer._wire_pull_source_controls is window
        assert window.proposal.spec.width == 637
        assert api.wire_pull_rear_opening_bounds(window.proposal) == pytest.approx(new_bounds)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != 'nt' and not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_rear_opening_gui_labels_u_and_v_bounds_in_coordinate_order(tmp_path, monkeypatch):
    spec = WirePullBoxSpec(637, 411, 223, 3, left_return_material_mm=25, right_return_material_mm=25)
    proposal = api.propose_wire_pull_holes(spec)
    source = write_project(tmp_path / 'bounds.p6fold', {'schema': PROJECT_SCHEMA,
                           'snapshot': api.build_wire_pull_project_snapshot(spec, proposal)})
    root = tk.Tk()
    try:
        host, designer, window = _main_open(root, monkeypatch, source)
        window.preview_button.invoke()
        assert window._preview is not None, window.status.get()
        assert 'U 239.000…870.000；V 0.000…411.000' in window.rear_face_bounds.get()
    finally:
        root.destroy()


def test_primary_source_family_engine_rejection_is_operator_chinese(tmp_path, monkeypatch, caplog):
    """Actual Tcl family trace and Engine topology refusals preserve prior input/files."""
    from copy import deepcopy
    from types import SimpleNamespace
    from gui_modules.project_actions import select_primary_source_family
    from gui_modules.application.fold_designer_composition_settings import on_baseline_model_changed

    existing = tmp_path / 'existing'
    _seed_real_dxfs(existing)
    before = _files(existing)
    root = tk.Tcl()
    for w, h, d, t, diagnostic, guidance in (
        (20, 411, 223, 3, 'WIRE_PULL_OPENING_BLOCKED_BY_RETURNS', '寬度'),
        (637, 20, 223, 3, 'WIRE_PULL_ENDCAPS_OVERLAP', '高度'),
        (637, 411, 223, 200, 'WIRE_PULL_INVALID_DIMENSION: left', '板厚'),
        (0, 411, 223, 3, 'W 包外尺寸必須是大於 0 的有限數值', '寬度'),
    ):
        model = tk.StringVar(master=root, value='金庫型')
        designer = SimpleNamespace(
            _phase6_baseline_guard=False, _phase6_baseline_last_model='金庫型',
            baseline_model_var=model, _phase6_box_whd={'w': w, 'h': h, 'd': d},
            _settings_values={'t': t}, _phase6_committed_source_result=None,
        )
        host = SimpleNamespace(fold_designer_app=designer, root=root)
        designer._phase6_source_family_callback = lambda value: select_primary_source_family(host, value)
        original = deepcopy((designer._phase6_box_whd, designer._settings_values))
        errors = []
        monkeypatch.setattr(messagebox, 'showerror', lambda title, text, **kw: errors.append((title, text)))
        callback = model.trace_add('write', lambda *_: on_baseline_model_changed(SimpleNamespace(app=designer), {}))
        try:
            model.set('拉線箱')
            assert model.get() == designer._phase6_baseline_last_model == '金庫型'
            assert designer._phase6_baseline_guard is False
            assert designer._phase6_committed_source_result is None
            assert (designer._phase6_box_whd, designer._settings_values) == original
            assert len(errors) == 1 and errors[0][0] == '拉線箱來源未確認'
            assert guidance in errors[0][1] and 'WIRE_PULL_' not in errors[0][1]
            assert diagnostic in caplog.text
            assert _files(existing) == before
        finally:
            model.trace_remove('write', callback)
    for path in existing.glob('*.dxf'):
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors
