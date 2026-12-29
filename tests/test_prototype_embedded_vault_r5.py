import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
from types import SimpleNamespace as NS

import pytest

from gui_modules.application.embedded_wire_pull_canvas import _drawing, rendered_assembly_payload


def test_render_only_rows_have_no_flat_drawing_and_duplicate_ids_refuse():
    mesh = (((1, 2, 3), (3, 2, 3), (3, 2, 8)),)
    scene = NS(primitives=(NS(center=NS(x=1, y=2), radius=1, layer="CUTTING"),))
    sheet = ("body", "Body", scene, mesh, True)
    pad = ("pad", "Pad", None, mesh, False)
    result = json.loads(rendered_assembly_payload((sheet, pad)))
    assert result["parts"][0]["id"] == "body"
    assert "flat" not in result["auxiliary"][0]
    with pytest.raises(ValueError):
        rendered_assembly_payload((sheet, ("body", "Pad", None, mesh, False)))
    with pytest.raises(ValueError):
        rendered_assembly_payload((sheet, ("pad", "Pad", scene, mesh, False)))
    with pytest.raises(ValueError):
        rendered_assembly_payload((("body", "Body", None, mesh, True),))


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform != "win32" or not os.getenv("WHD_EMBEDDED_CANVAS_ROOT"),
                    reason="requires explicitly provisioned Windows canvas host")
def test_saved_vault_embeds_original_scene_then_closes_on_same_path_reload(tmp_path):
    import tkinter as tk

    import fold_designer_bridge as bridge
    import gui

    source = tmp_path / "vault.p6fold"
    shutil.copyfile(Path(__file__).parent / "fixtures" / "vault_overlay_w400_t2_fw25.p6fold", source)
    original = hashlib.sha256(source.read_bytes()).hexdigest()

    root = tk.Tk()
    control = None

    def settle(seconds, predicate):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            root.update()
            if predicate():
                return True
            time.sleep(0.05)
        return False

    try:
        host = gui.Phase6PrimaryApplication(root)
        host.load_phase6_project(source, open_designer=True)
        root.update()
        designer = host.fold_designer_app
        bridge._phase6_show_assembly(designer)
        root.update()
        control = designer._phase6_vault_canvas_trial
        frame = control._candidate()
        assert control.button.winfo_viewable() and frame is not None
        expected = json.loads(control._encode_candidate(frame))
        assert [row["id"] for row in expected["parts"]] == ["box_body", "head", "tail", "door", "base_plate"]
        # The native Engine render is the authority, not a fixed tessellation
        # count from an earlier relief-rule revision. Check every physical row,
        # every triangle and the complete matching flat scene.
        request, native_rows, auxiliary = frame
        assert auxiliary == ()
        native_scenes = {
            part.part_key: part.render_data.scene
            for part in request.render_data.assembly_parts
        }
        for row, (key, scene, mesh) in zip(expected["parts"], native_rows, strict=True):
            assert row["id"] == key and scene is native_scenes[key]
            assert mesh and scene.primitives
            assert row["triangles"] == json.loads(json.dumps(mesh, allow_nan=False))
            assert row["flat"] == json.loads(json.dumps(
                [_drawing(primitive) for primitive in scene.primitives],
                allow_nan=False,
            ))
        assert expected["auxiliary"] == []
        # A verified assembly gets the accelerated view without a button press.
        assert settle(18, lambda: control.session is not None and (control.session[0] / "ready").is_file()), control.owner.status.get()
        scratch, child, process, _ = control.session
        assert child.winfo_viewable() and process.poll() is None
        assert json.loads((scratch / "site" / "scene.json").read_text(encoding="utf-8")) == expected
        control.button.invoke()
        assert control.session is None and settle(5, lambda: process.poll() is not None)

        bridge._phase6_show_assembly(designer)
        root.update()
        assert control.session is None, "Native choice must survive a redraw"
        control.button.invoke()
        assert settle(18, lambda: control.session is not None and (control.session[0] / "ready").is_file()), control.owner.status.get()
        process = control.session[2]
        epoch = host.project_controller.project_load_epoch
        host.load_phase6_project(source, open_designer=True)
        root.update()
        assert host.project_controller.project_load_epoch > epoch
        assert settle(5, lambda: process.poll() is not None
                      and (control.session is None or control.session[2] is not process))
        assert hashlib.sha256(source.read_bytes()).hexdigest() == original
    finally:
        if control is not None:
            control.close()
        root.destroy()
