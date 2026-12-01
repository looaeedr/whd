"""True Main rear-pair followed by left-opening source acceptance."""
import os
import tkinter as tk
from tkinter import messagebox

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import read_project
from tests.test_issue3508_rear_fixed_pairs_main_gui import (
    FIXTURE, V3_FIXTURE, IDENTITY, _open_main_project,
    _save_as_main_project, _read_verified_v3_dxfs,
)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires a live Tk display")
def test_main_add_left_after_confirmed_rear_cover(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    from ae_engine.cabinet_types.wire_pull_holes import _world
    print('STAGE start', flush=True)
    original = V3_FIXTURE.read_bytes()
    source = tmp_path / 'source.p6fold'
    source.write_bytes(original)
    before = read_project(source)['snapshot']
    check_before = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(before, IDENTITY)
    receipt = api.inspect_wire_pull_saved_export(source)
    output = tmp_path / 'formal'
    api.save_wire_pull_saved_project_dxf(source, output, expected_source_sha256=receipt.source_sha256)
    fingerprints = _read_verified_v3_dxfs(output)
    with pytest.raises(ValueError, match='WIRE_PULL_LEFT_OPENING_FACE_REQUIRED'):
        api.edit_wire_pull_rear_fixed_left_opening_source(before, identity=('box_body','right'), bounds=(45,270,105,320))
    with pytest.raises(ValueError, match='WIRE_PULL_LEFT_OPENING_MATERIAL_CONFLICT'):
        api.edit_wire_pull_rear_fixed_left_opening_source(before, identity=('box_body','left'), bounds=(229,150,237,158))
    errors = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kwargs: errors.append(args))
    print('STAGE api negatives done', flush=True)
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    root.report_callback_exception = lambda *args: errors.append(args)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        _open_main_project(designer, root, monkeypatch, source)
        controls = designer._wire_pull_source_controls
        assert not controls.left_button.instate(('disabled',))
        assert controls.right_button.instate(('disabled',))
        expected_label = '左側開口依原專案面 U/V 編輯；實際可用位置由 Engine 檢核。'
        locked_label = '單後蓋來源：原板編輯鎖定'
        assert controls.left_face_bounds.get() == expected_label
        assert all(var.get() == locked_label for var in (controls.right_face_bounds, controls.head_face_bounds, controls.tail_face_bounds))
        print('INITIAL_LEFT_LABEL', controls.left_face_bounds.get(), flush=True)
        print('STAGE before no-op preview', flush=True)
        assert controls.preview_button.invoke()
        root.update()
        assert controls._preview[1] == before
        controls.cancel_button.invoke()
        root.update()
        def select_left():
            values = tuple(controls._mesh_face_selector['values'])
            controls._mesh_face_selector.current(values.index('左側（box_body/left）'))
            controls._mesh_face_selector.event_generate('<<ComboboxSelected>>')
            root.update()
            if not controls.left_opening_enabled.get():
                controls.left_button.invoke()
            for key, value in zip(('left','bottom','right','top'), (45,270,105,320)):
                controls.left_opening_fields[key].set(str(value))
        select_left()
        print('STAGE before left preview', flush=True)
        assert controls.preview_button.invoke(), controls.status.get()
        root.update()
        assert controller.committed_snapshot() == before
        controls.cancel_button.invoke()
        root.update()
        assert controller.committed_snapshot() == before and source.read_bytes() == original
        select_left()
        print('STAGE before confirm', flush=True)
        assert controls.confirm_button.invoke(), controls.status.get()
        root.update()
        print('STAGE confirmed', flush=True)
        assert controls.left_face_bounds.get() == expected_label
        print('CONFIRMED_LEFT_LABEL', controls.left_face_bounds.get(), flush=True)
        after = controller.committed_snapshot()
        prior = before['wire_pull_standard']
        result = after['wire_pull_standard']
        assert result['rear_fixed_holes'] == prior['rear_fixed_holes']
        assert result['identity']['holes'] == prior['identity']['holes']
        assert result['rear_flat_cover'] == prior['rear_flat_cover']
        assert all(x in result['manual'][0][1] for x in prior['manual'][0][1])
        check_after = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(after, IDENTITY)
        assert check_after.members == check_before.members
        left = next(f for f in check_after.geometry.part('box_body').mounting_faces if f.face_id == 'left')
        corners = tuple(_world(left,u,v) for u,v in ((45,270),(105,270),(105,320),(45,320)))
        print('LEFT_WORLD_CORNERS', corners)
        saved = tmp_path / 'confirmed.p6fold'
        print('STAGE before save', flush=True)
        _save_as_main_project(designer, root, monkeypatch, saved)
        _open_main_project(designer, root, monkeypatch, saved)
        assert controller.committed_snapshot() == after
        controls = designer._wire_pull_source_controls
        assert controls.left_face_bounds.get() == expected_label
        assert all(var.get() == locked_label for var in (controls.right_face_bounds, controls.head_face_bounds, controls.tail_face_bounds))
        print('REOPEN_LEFT_LABEL', controls.left_face_bounds.get(), flush=True)
        new_receipt = api.inspect_wire_pull_saved_export(saved)
        assert new_receipt.manufacturing_blocker == 'WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED'
        with pytest.raises(ValueError, match='WIRE_PULL_LEFT_SIDE_OPENING_UNVERIFIED'):
            api.save_wire_pull_saved_project_dxf(saved, output, expected_source_sha256=new_receipt.source_sha256, overwrite=True)
        assert _read_verified_v3_dxfs(output) == fingerprints
        print('EXPORT_BLOCKER',new_receipt.manufacturing_blocker,'FIVE_DXF_UNCHANGED', fingerprints)
        assert not errors, errors
        _open_main_project(designer, root, monkeypatch, FIXTURE)
        controls = designer._wire_pull_source_controls
        assert controls.left_button.instate(('disabled',))
        assert all(var.get() == locked_label for var in (controls.left_face_bounds, controls.right_face_bounds, controls.head_face_bounds, controls.tail_face_bounds))
        print('V2_LEFT_LOCKED', controls.left_button.instate(('disabled',)), controls.left_face_bounds.get(), flush=True)
    finally:
        root.destroy()
