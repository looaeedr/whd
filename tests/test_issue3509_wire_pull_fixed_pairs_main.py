"""Real Primary Main, paired screws for one installed independent cover."""
from hashlib import sha256
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from test_issue3509_wire_pull_split_main import _dxf_files, _source, pytestmark


def test_primary_main_independent_cover_fixed_pairs(tmp_path, monkeypatch, caplog):
    """The saved v14 assembly, explicit operator inputs, and original Main owner."""
    from matplotlib.backend_bases import MouseEvent
    from mpl_toolkits.mplot3d import proj3d
    from gui import Phase6PrimaryApplication
    from test_issue3509_independent_cover_fixed_pairs import WIDE_OPENINGS, WIDE, NARROW, A, B
    from test_issue3509_wire_pull_split_openings import OPENINGS

    supplied = os.environ.get('WHD3509_SAVED_SPLIT')
    if supplied:
        base_path = Path(supplied)
        original_bytes = base_path.read_bytes()
        assert sha256(original_bytes).hexdigest() == 'd37330400cdc101d98d1aa1f94a61df5655a608459f8012e03307caf0c66def3'
        split_source = read_project(base_path)['snapshot']
        source = api.edit_wire_pull_left_split_openings_source(split_source, identity=('box_body','left'), openings=(), expected_snapshot=split_source)
    else:
        source, _ = _source()
    original = tmp_path / 'ordinary.p6fold'
    write_project(original, {'schema': PROJECT_SCHEMA, 'snapshot': source})
    output = tmp_path / 'formal'
    api.save_wire_pull_saved_project_dxf(original, output,
        expected_source_sha256=sha256(original.read_bytes()).hexdigest())
    old_dxf = _dxf_files(output)
    assert len(old_dxf) == 4
    face = ('box_body', 'left')

    def saved(name, openings, placements):
        base = api.edit_wire_pull_left_split_openings_source(
            source, identity=face, openings=openings, expected_snapshot=source)
        cover = api.confirm_wire_pull_left_independent_covers_check_source(
            base, expected_snapshot=base, identity=face, placements=placements)
        path = tmp_path / name
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': cover})
        return path, cover

    wide_path, wide = saved('wide.p6fold', WIDE_OPENINGS, WIDE)
    if supplied:
        narrow = api.confirm_wire_pull_left_independent_covers_check_source(split_source, expected_snapshot=split_source, identity=face, placements=NARROW)
        narrow_path = tmp_path / 'narrow.p6fold'
        write_project(narrow_path, {'schema': PROJECT_SCHEMA, 'snapshot': narrow})
    else:
        narrow_path, narrow = saved('narrow.p6fold', OPENINGS, NARROW)
    raw = {p: p.read_bytes() for p in (original, wide_path, narrow_path)}
    errors, messages = [], []
    root = tk.Tk()
    root.geometry('1400x900+0+0')
    root.report_callback_exception = lambda *args: errors.append(args)
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kw: messages.append(args))
    monkeypatch.setattr(messagebox, 'askyesnocancel', lambda *args, **kw: False)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *args, **kw: False)
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        menu = designer.project_file_menu

        def load(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
            menu.invoke(0)
            root.update()
            assert Path(controller.project_path) == path, messages
            return designer._wire_pull_source_controls

        def pick_left(controls):
            controls.assembly_cover_mode_button.invoke()
            axis = controls.axis
            canvas = axis.figure.canvas
            axis.view_init(elev=0, azim=180)
            canvas.draw()
            for y, z in ((-100, 0), (0, 0), (100, -30), (-20, 40), (150, 0)):
                u, v, _ = proj3d.proj_transform(-318.5, y, z, axis.get_proj())
                x, py = axis.transData.transform((u, v))
                for name in ('button_press_event', 'button_release_event'):
                    canvas.callbacks.process(name, MouseEvent(name, canvas, x, py, button=1))
                if controls._mesh_selected_face == face:
                    break
            assert controls._mesh_selected_face == face

        def enter(controls, key, bounds, rotation='0'):
            controls.independent_fixed_id.set(key)
            controls.independent_fixed_bounds.set(','.join(map(str, bounds)))
            controls.independent_fixed_rotation.set(rotation)

        controls = load(wide_path)
        print('loaded wide and ready', flush=True)
        pick_left(controls)
        assert controls.independent_fixed_preview_button.winfo_ismapped()
        assert tuple(controls.independent_fixed_picker['values']) == ('slice-a', 'slice-b')
        enter(controls, 'slice-a', A)
        # Real single-part display and wrong selection must not enter the transaction.
        assert controls.activate_part('box_body')
        assert not controls.preview_independent_covers(fixed_pairs=True)
        assert controls._preview is None and controller.committed_snapshot() == wide
        import fold_designer_bridge as bridge
        bridge._phase6_show_assembly(designer)
        root.update()
        pick_left(controls)
        controls._mesh_face_selector.current(controls._identities.index(('box_body','right'))+1)
        controls._mesh_face_selector.event_generate('<<ComboboxSelected>>')
        root.update()
        assert controls._mesh_selected_face == ('box_body','right')
        assert not controls.preview_independent_covers(fixed_pairs=True)
        assert controls._preview is None and controller.committed_snapshot() == wide
        pick_left(controls)
        controls.independent_fixed_id.set('missing')
        caplog.clear()
        assert not controls.preview_independent_covers(fixed_pairs=True)
        assert controls._preview is None and controller.committed_snapshot() == wide
        assert '重新選取' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_INDEPENDENT_COVER_FIXED_OPENING_IDS_CHANGED' in caplog.text
        enter(controls, 'slice-b', A)
        caplog.clear()
        assert not controls.preview_independent_covers(fixed_pairs=True)
        assert controls._preview is None and controller.committed_snapshot() == wide
        assert '接觸面不足' in controls.status.get() and 'WIRE_PULL_' not in controls.status.get()
        assert 'WIRE_PULL_INDEPENDENT_COVER_FIXED_CONTACT_INSUFFICIENT' in caplog.text
        enter(controls, 'slice-a', A)
        controls.independent_fixed_preview_button.invoke()
        root.update()
        assert controls._preview is not None, controls.status.get()
        expected = api.confirm_wire_pull_left_independent_cover_fixed_pairs_check_source(
            wide, expected_snapshot=wide, identity=face, opening_id='slice-a',
            corner_centers_uv=A, first_rotation_deg=0)
        expected_view = api.project_wire_pull_left_independent_covers_check(expected)
        assert controls._preview[1] == expected
        assert controller.committed_snapshot() == wide
        assert designer._phase6_committed_source_result.geometry == expected_view.geometry
        assert controls._mesh_selected_face == face
        # Both a changed ID and a changed UV/rotation invalidate confirmation.
        controls.independent_fixed_id.set('slice-b')
        controls.independent_cover_confirm_button.invoke()
        assert controller.committed_snapshot() == wide
        enter(controls, 'slice-a', A, '90')
        controls.independent_cover_confirm_button.invoke()
        assert controller.committed_snapshot() == wide
        enter(controls, 'slice-a', A)
        controls.assembly_opening_mode_button.invoke()
        controls.independent_cover_confirm_button.invoke()
        assert controller.committed_snapshot() == wide
        controls.independent_cover_cancel_button.invoke()
        root.update()
        assert controls._preview is None and controller.committed_snapshot() == wide
        assert designer._phase6_committed_source_result.geometry == api.project_wire_pull_left_independent_covers_check(wide).geometry
        assert wide_path.read_bytes() == raw[wide_path]

        print('preview cancel and input/mode rejects passed', flush=True)
        # A source changed by the existing controller while a preview is staged must not commit.
        pick_left(controls)
        enter(controls, 'slice-a', A)
        assert controls.preview_independent_covers(fixed_pairs=True)
        drift = api.confirm_wire_pull_left_independent_cover_fixed_pairs_check_source(
            wide, expected_snapshot=wide, identity=face, opening_id='slice-b',
            corner_centers_uv=B, first_rotation_deg=90)
        controller.confirm_designer(drift)
        assert not controls.confirm_independent_covers()
        assert controller.committed_snapshot() == drift
        assert wide_path.read_bytes() == raw[wide_path]
        # Restore the unchanged file through the real Main loader, not a fake snapshot.
        print('source drift rejected, reopening', flush=True)
        controls = load(wide_path)
        assert controller.committed_snapshot() == wide

        # Commit through the same buttons, with both projections from the same Engine result.
        pick_left(controls)
        enter(controls, 'slice-a', A)
        controls.independent_fixed_preview_button.invoke()
        controls.independent_cover_confirm_button.invoke()
        root.update()
        assert controller.committed_snapshot() == expected, controls.status.get()
        before = api.project_wire_pull_left_independent_covers_check(wide)
        for key, added in (('box_body', 4), ('left_independent_cover:slice-a', 4),
                           ('left_independent_cover:slice-b', 0)):
            part = designer._phase6_committed_source_result.geometry.part(key)
            assert part == expected_view.geometry.part(key)
            assert len(part.render_data.material.interiors) == len(before.geometry.part(key).render_data.material.interiors) + added
        assert tuple(p for p in expected_view.geometry.part('box_body').render_data.scene.primitives if p.layer == 'MARKING') == tuple(p for p in before.geometry.part('box_body').render_data.scene.primitives if p.layer == 'MARKING')
        assert len(expected_view.fixed_pairs) == 4
        print('confirmed A, 4 pairs', flush=True)
        # Add B through the GUI, then save/open and remove A alone.
        pick_left(controls)
        enter(controls, 'slice-b', B, '90')
        controls.independent_fixed_preview_button.invoke()
        controls.independent_cover_confirm_button.invoke()
        root.update()
        both = api.confirm_wire_pull_left_independent_cover_fixed_pairs_check_source(
            expected, expected_snapshot=expected, identity=face, opening_id='slice-b',
            corner_centers_uv=B, first_rotation_deg=90)
        assert controller.committed_snapshot() == both, controls.status.get()
        path = tmp_path / 'pairs.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: str(path))
        menu.invoke(2)
        root.update()
        assert read_project(path)['snapshot'] == both
        print('SaveAs both', flush=True)
        controls = load(path)
        check = api.project_wire_pull_left_independent_covers_check(both)
        assert designer._phase6_committed_source_result.geometry == check.geometry
        assert len(check.fixed_pairs) == 8
        from collections import Counter
        import ezdxf
        from ae_engine.composed_panel_dxf import _actual_signature, _scene_bounds, _source_signature, _translated

        choosers = []
        formal_pairs = tmp_path / 'formal-pairs.dxf'
        monkeypatch.setattr(filedialog, 'asksaveasfilename',
                            lambda **kw: choosers.append(('file', kw)) or str(formal_pairs))
        monkeypatch.setattr(filedialog, 'askdirectory',
                            lambda **kw: choosers.append(('directory', kw)) or '')
        designer.output_export_button.invoke()
        root.update()
        assert [kind for kind, _ in choosers] == ['file'], messages
        assert list(tmp_path.glob('*.dxf')) == [formal_pairs], messages
        doc = ezdxf.readfile(formal_pairs)
        assert doc.units == 4 and not doc.audit().errors
        labels = [e for e in doc.modelspace().query('MTEXT') if e.dxf.layer == 'CHECK']
        parts = {part.part_key: part for part in check.geometry.parts}
        counts = Counter(e.text for e in labels)
        assert counts == Counter({**dict.fromkeys(parts, 1), '拉線箱': 1})
        actual = Counter(_actual_signature(e) for e in doc.modelspace()
                         if e.dxf.layer != 'CHECK')
        expected = Counter()
        for name, part in parts.items():
            label = next(e for e in labels if e.text == name)
            assert label.dxf.insert.y == -20
            scene = part.render_data.scene
            x0, y0, _, _ = _scene_bounds(scene)
            dx, dy = label.dxf.insert.x - x0, -y0
            expected.update(_source_signature(_translated(p, dx, dy)) for p in scene.primitives
                            if p.layer != 'CHECK')
        assert actual == expected
        assert '已輸出一個合圖 DXF' in str(messages[-1])
        assert _dxf_files(output) == old_dxf
        controls.independent_cover_remove_id.set('slice-a')
        controls.independent_cover_remove_button.invoke()
        controls.independent_cover_confirm_button.invoke()
        root.update()
        remaining = api.project_wire_pull_left_independent_covers_check(controller.committed_snapshot())
        assert remaining.opening_ids == ('slice-b',)
        assert len(remaining.fixed_pairs) == 4
        assert remaining.geometry.part('left_independent_cover:slice-b') == check.geometry.part('left_independent_cover:slice-b')

        print('reopen + writer + withdraw A passed', flush=True)
        controls = load(narrow_path)
        pick_left(controls)
        enter(controls, 'slice-a', (45,264,71,326))
        caplog.clear()
        controls.independent_fixed_preview_button.invoke()
        assert controls._preview is None and controller.committed_snapshot() == narrow
        status = controls.status.get()
        if 'WIRE_PULL_INDEPENDENT_COVER_FIXED_MATERIAL_OR_MARKING_CONFLICT' in caplog.text:
            assert '板料範圍或既有打標有衝突' in status
        else:
            assert 'WIRE_PULL_INDEPENDENT_COVER_FIXED_CONTACT_INSUFFICIENT' in caplog.text
            assert '接觸面不足' in status
        assert 'WIRE_PULL_' not in status and '重新預覽' in status
        assert all(p.read_bytes() == data for p, data in raw.items())
        if supplied:
            assert base_path.read_bytes() == original_bytes
        assert _dxf_files(output) == old_dxf and not errors, errors
    finally:
        root.destroy()


def test_main_two_cover_default_edit_keeps_partial_and_formal_scope(tmp_path, monkeypatch, caplog):
    import ezdxf
    import pytest
    from gui import Phase6PrimaryApplication
    from test_issue3509_independent_cover_fixed_pairs import _anchored_two_sources

    _, partial, formal, _ = _anchored_two_sources()
    active = [None]
    saved = [None]
    output = tmp_path / 'edited.dxf'
    choices, errors = [], []
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_: str(active[0]))
    def choose(**kw):
        path = output if 'DXF' in kw.get('title','') else saved[0]
        choices.append(path)
        return str(path)
    monkeypatch.setattr(filedialog, 'asksaveasfilename', choose)
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **_: pytest.fail('Unexpected directory chooser'))
    monkeypatch.setattr(messagebox, 'showerror', lambda _, msg, **kw: errors.append(msg))
    monkeypatch.setattr(messagebox, 'showwarning', lambda *_, **kw: None)
    monkeypatch.setattr(messagebox, 'showinfo', lambda *_, **kw: None)
    monkeypatch.setattr(messagebox, 'askyesno', lambda *_, **kw: pytest.fail('Unexpected new manufacturing consent'))
    root = tk.Tk()
    root.geometry('1600x1000+0+0')
    root.report_callback_exception = lambda *a: errors.append(str(a[-1]))
    try:
        app = Phase6PrimaryApplication(root)
        root.update()
        designer = app.fold_designer_app
        for index, source in enumerate((partial, formal)):
            path = write_project(tmp_path/f'original-{index}.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
            old_bytes = path.read_bytes()
            active[0] = path
            saved[0] = tmp_path/f'edited-{index}.p6fold'
            designer.project_file_menu.invoke(0)
            root.update()
            controls = designer._wire_pull_source_controls._hole_defaults_controls
            assert controls.preview_button.instate(('!disabled',))
            controls.fields['anchor_near'].set('110')
            for key,value in controls.anchor_face_vars.items():
                value.set(key=='lid')
            assert controls.preview(), controls.status.get()
            assert app.project_controller.committed_snapshot() == source
            if index == 0:
                assert controls.cancel(), controls.status.get()
                assert app.project_controller.committed_snapshot() == source
                controls.fields['anchor_near'].set('110')
                for key,value in controls.anchor_face_vars.items():
                    value.set(key=='lid')
                assert controls.preview(), controls.status.get()
            assert controls.confirm(), controls.status.get()
            candidate=app.project_controller.committed_snapshot()
            assert candidate['wire_pull_standard']['version']==14
            assert candidate['wire_pull_standard']['options']['defaults']['anchor_near']==110.
            designer.project_file_menu.invoke(2)
            root.update()
            assert read_project(saved[0])['snapshot']==candidate
            active[0]=saved[0]
            designer.project_file_menu.invoke(0)
            root.update()
            assert app.project_controller.committed_snapshot()==candidate
            designer.output_export_button.invoke()
            root.update()
            if index==0:
                assert len(errors)==1 and errors.pop()=="左側獨立蓋板目前只供檢查，不可正式出圖；請核對蓋板及其配對孔的正式出圖條件。"
                assert "WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY" in caplog.text
                assert not output.exists() and choices==[saved[0]]
            else:
                doc=ezdxf.readfile(output)
                assert doc.units==4 and not doc.audit().errors
                assert choices[-1]==output
            assert not errors,errors
            assert path.read_bytes()==old_bytes
    finally:
        root.destroy()
