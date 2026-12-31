"""Native Main, detached three-cover CHECK on the saved source."""
from hashlib import sha256
from pathlib import Path
import os
import shutil
import time
import pytest
import tkinter as tk
from tkinter import filedialog, messagebox

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from test_issue3509_wire_pull_split_main import pytestmark, _source

FACE = ('box_body', 'left')
ROWS = (('slice-a', (37, 258, 79.5, 332), 1),
        ('slice-b', (80.5, 258, 114, 332), 4),
        ('slice-c', (37, 334, 79.5, 398), 3))
OPENINGS = (('slice-a', (45, 270, 75, 320)),
            ('slice-b', (85, 270, 105, 320)),
            ('slice-c', (45, 340, 75, 390)))


def _text(rows):
    return ';'.join(','.join(map(str, (key, *bounds, thickness)))
                    for key, bounds, thickness in rows)


@pytest.mark.parametrize("case", ("basic", "rows", "face", "sha", "epoch", "open", "sha_during_confirm"))
def test_three_detached_main(tmp_path, monkeypatch, case, caplog):
    from gui import Phase6PrimaryApplication
    from matplotlib.backend_bases import MouseEvent
    from mpl_toolkits.mplot3d import proj3d

    path = tmp_path / 'three.p6fold'
    supplied = os.environ.get('WHD3509_THREE_SAVED')
    if supplied:
        shutil.copy2(supplied, path)
        assert sha256(path.read_bytes()).hexdigest() == 'e897857b0fec1c820d8010e732f3d58b89afc828a6cc092cb0b2cfb7a3d03f3c'
        snapshot = read_project(path)['snapshot']
    else:
        original, _ = _source()
        snapshot = api.edit_wire_pull_left_split_openings_source(
            original, identity=FACE, openings=OPENINGS, expected_snapshot=original)
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
    raw = path.read_bytes()
    mtime = path.stat().st_mtime_ns
    expected = api.resolve_wire_pull_left_independent_flat_covers_check(
        path, expected_source_sha256=sha256(raw).hexdigest(), identity=FACE, placements=ROWS)
    old = tmp_path / 'old.dxf'
    pair = os.environ.get('WHD3509_LEGACY_PAIRS')
    if pair:
        receipt = api.inspect_wire_pull_saved_export(pair)
        api.save_wire_pull_saved_project_composed_dxf(pair, old, expected_source_sha256=receipt.source_sha256)
    else:
        ordinary, _ = _source()
        ordinary_path = tmp_path / 'ordinary.p6fold'
        write_project(ordinary_path, {'schema': PROJECT_SCHEMA, 'snapshot': ordinary})
        receipt = api.inspect_wire_pull_saved_export(ordinary_path)
        old = Path(next(iter(api.save_wire_pull_saved_project_dxf(ordinary_path, tmp_path / 'formal', expected_source_sha256=receipt.source_sha256).values())))
    witness = (old.read_bytes(), old.stat().st_mtime_ns)
    errors, messages, dialogs = [], [], []
    root = tk.Tk()
    root.geometry('1600x1050+0+0')
    root.report_callback_exception = lambda *args: errors.append(args)
    for name in ('showerror', 'showinfo', 'showwarning'):
        monkeypatch.setattr(messagebox, name, lambda *a, **kw: messages.append(a))
    for name in ('askyesno', 'askyesnocancel', 'askokcancel'):
        monkeypatch.setattr(messagebox, name, lambda *a, **kw: False)
    monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
    for name in ('asksaveasfilename', 'askdirectory'):
        monkeypatch.setattr(filedialog, name, lambda **kw: dialogs.append(kw) or str(old))
    try:
        host = Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        def load():
            designer.project_file_menu.invoke(0)
            root.update()
            return designer._wire_pull_source_controls
        def pick(controls, left=True):
            if controls._assembly_face_mode.get() != "cover":
                controls.assembly_cover_mode_button.invoke()
            axis = controls.axis
            canvas = axis.figure.canvas
            axis.view_init(elev=0, azim=180 if left else 0)
            canvas.draw()
            for y, z in ((-100, 0), (0, 0), (100, -30), (-20, 40), (150, 0)):
                u, v, _ = proj3d.proj_transform(-318.5 if left else 318.5, y, z, axis.get_proj())
                x, py = axis.transData.transform((u, v))
                for name in ('button_press_event', 'button_release_event'):
                    canvas.callbacks.process(name, MouseEvent(name, canvas, x, py, button=1))
                if controls._mesh_selected_face == (FACE if left else ('box_body', 'right')):
                    break
            assert controls._mesh_selected_face == (FACE if left else ('box_body', 'right'))
        controls = load()
        pick(controls)
        assert controls._independent_frame.winfo_manager(), 'three saved openings must expose CHECK controls'
        committed = designer._phase6_committed_source_result
        def unchanged():
            assert controller.committed_snapshot() == snapshot
            assert designer._phase6_committed_source_result is committed
            assert (old.read_bytes(), old.stat().st_mtime_ns) == witness
        def preview():
            controls.independent_cover_placements.set(_text(ROWS))
            caplog.clear()
            controls.independent_cover_preview_button.invoke()
            root.update()
            status=controls.status.get()
            assert '三片' in status and '不可正式出圖' in status and 'WIRE_PULL_' not in status
            assert 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY' in caplog.text
            pending = controls._independent_detached_pending
            assert pending is not None, controls.status.get()
            assert pending['check'] == expected
            assert controls.independent_cover_confirm_button.instate(('!disabled',))
            assert controls.assembly_cover_confirm_button.instate(('disabled',))
            assert {k for _, k in designer.final_scene_view._hole_pick_artists} == {p.part_key for p in expected.geometry.parts}
            unchanged()
        def clear():
            root.update()
            assert controls._independent_detached_pending is None
            assert controls._preview is None
            assert not controls._independent_detached_view.winfo_manager()
            assert {key for _, key in designer.final_scene_view._hole_pick_artists} == {p.part_key for p in committed.geometry.parts}
            unchanged()
        preview()
        print('three detached Main: seven rendered parts, three joints, explicit confirmation available', flush=True)
        if case == 'basic':
            evidence = os.environ.get('WHD3509_MAIN_EVIDENCE')
            if evidence:
                from PIL import ImageGrab
                evidence = Path(evidence)
                evidence.mkdir(parents=True, exist_ok=True)
            for key in controls._independent_detached_picker.cget('values'):
                controls._independent_detached_part.set(key)
                controls._draw_independent_detached_part()
                root.update()
                assert len(controls._independent_detached_canvas.find_all()) > 1
                if evidence:
                    ImageGrab.grab(xdisplay=os.environ.get('DISPLAY')).save(evidence / (key.replace(':', '_') + '.png'))
            designer.output_export_button.invoke()
            root.update()
            assert not dialogs and '確認或取消' in str(messages[-1]) and '儲存' in str(messages[-1])
            assert 'WIRE_PULL_PRIMARY_UNSAVED_EDIT' not in str(messages[-1])
            assert 'WIRE_PULL_PRIMARY_UNSAVED_EDIT' in caplog.text
            unchanged()
            controls.independent_cover_cancel_button.invoke()
            clear()
            designer.output_export_button.invoke()
            root.update()
            assert not dialogs and '獨立開口' in str(messages[-1]) and '不可正式出圖' in str(messages[-1])
            assert 'WIRE_PULL_' not in str(messages[-1])
            assert 'WIRE_PULL_LEFT_SPLIT_OPENINGS_CHECK_ONLY' in caplog.text
            print('cancel and export rejection, original saved and DXF unchanged', flush=True)
        elif case == 'sha_during_confirm':
            confirm = api.confirm_wire_pull_three_independent_covers_check_source
            def drift(*args, **kwargs):
                result = confirm(*args, **kwargs)
                path.write_bytes(raw + b'\n')
                return result
            monkeypatch.setattr(api, 'confirm_wire_pull_three_independent_covers_check_source', drift)
            assert not controls.confirm_independent_covers()
            assert controls.status.get() == '專案來源已變更，請重新開啟專案後再預覽三片蓋板。'
            assert controller.committed_snapshot() == snapshot
            path.write_bytes(raw)
            os.utime(path, ns=(path.stat().st_atime_ns, mtime))
            assert controls.cancel_independent_covers()
            clear()
        elif case == 'rows':
            controls.independent_cover_placements.set(_text(ROWS[:-1]))
            clear()
            assert not controls.preview_independent_covers()
            bad = (ROWS[0], ('slice-b', (78, 258, 114, 332), 4), ROWS[2])
            controls.independent_cover_placements.set(_text(bad))
            caplog.clear()
            assert not controls.preview_independent_covers()
            status=controls.status.get()
            assert '重疊' in status and '調整' in status and 'mm³' in status
            assert 'WIRE_PULL_' not in status
            assert 'WIRE_PULL_INDEPENDENT_COVER_PAIR_PENETRATION' in caplog.text
            clear()
        elif case == 'face':
            pick(controls, left=False)
            clear()
            assert not controls.preview_independent_covers()
        elif case in ('sha', 'epoch'):
            if case == 'sha':
                path.write_bytes(raw + b'\n')
            else:
                # Inject a changed epoch, without replacing the saved bytes,
                # to isolate the watcher from the separate real Open case.
                session = controller._session
                monkeypatch.setattr(session, '_load_epoch', controller.project_load_epoch + 1)
            until = time.monotonic() + 3
            while controls._independent_detached_pending is not None and time.monotonic() < until:
                root.update()
                time.sleep(.05)
            clear()
            assert controls.status.get() == '專案來源已變更，請重新開啟專案後再預覽三片蓋板。'
            if case == 'sha':
                assert path.read_bytes() == raw + b'\n'
                path.write_bytes(raw)
                os.utime(path, ns=(path.stat().st_atime_ns, mtime))
        else:
            controls = load()
            committed = designer._phase6_committed_source_result
            clear()
        assert path.read_bytes() == raw and path.stat().st_mtime_ns == mtime
        assert not errors, errors
        print(case, 'PASS; saved source and old DXF unchanged', flush=True)
    finally:
        root.destroy()
