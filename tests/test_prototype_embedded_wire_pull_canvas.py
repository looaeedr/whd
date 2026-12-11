import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace as NS

import pytest

from gui_modules.application import embedded_wire_pull_canvas as ui

from gui_modules.application import embedded_wire_pull_canvas as ui

from gui_modules.application.embedded_wire_pull_canvas import (
    _payload, install_embedded_canvas,
)


def _part():
    outline = NS(points=(NS(x=0, y=0), NS(x=20, y=0), NS(x=20, y=8)),
                 closed=True, layer="CUTTING")
    bend = NS(p1=NS(x=0, y=2), p2=NS(x=20, y=2), layer="BEND")
    hole = NS(center=NS(x=5, y=4), radius=1.25, layer="CUTTING")
    scene = NS(primitives=(outline, bend, hole))
    triangles = (((1, 2, 3), (3, 2, 3), (3, 2, 8)),)
    return NS(part_key="head", render_data=NS(scene=scene), formed_world_triangles=triangles)


def test_preview_disabled_builds_no_widget(monkeypatch, tmp_path):
    from gui_modules.application import embedded_wire_pull_canvas as canvas

    monkeypatch.setattr(canvas, "sys", NS(platform="win32"))
    monkeypatch.setenv("WHD_EMBEDDED_CANVAS_ROOT", str(tmp_path))
    assert install_embedded_canvas(None, None) is None


def test_windows_resolves_packaged_runtime_with_no_override(monkeypatch, tmp_path):
    from gui_modules.application import embedded_wire_pull_canvas as canvas

    monkeypatch.setattr(canvas, "sys", NS(platform="win32"))
    monkeypatch.setattr(canvas, "__file__", str(
        tmp_path / "gui_modules" / "application" / "embedded_wire_pull_canvas.py"
    ))
    monkeypatch.delenv("WHD_EMBEDDED_CANVAS_ROOT", raising=False)
    dist = tmp_path / "integrations" / "embedded_canvas" / "dist"
    for rel in (
        "WhdCanvasHost.exe", "Microsoft.Web.WebView2.Core.dll", "WebView2Loader.dll",
        "site/index.html", "site/viewer.js",
    ):
        file = dist / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    assert canvas.embedded_canvas_root() == dist
    (dist / "WebView2Loader.dll").unlink()
    assert canvas.embedded_canvas_root() is None


def test_preview_serializes_only_scene_without_resolving_again():
    part = _part()
    rows = json.loads(_payload(NS(parts=(part,))))["parts"]
    assert rows == [{
        "id": "head", "triangles": [[[1, 2, 3], [3, 2, 3], [3, 2, 8]]],
        "flat": [
            {"layer": "CUTTING", "kind": "path", "points": [[0, 0], [20, 0], [20, 8]], "closed": True},
            {"layer": "BEND", "kind": "path", "points": [[0, 2], [20, 2]]},
            {"layer": "CUTTING", "kind": "circle", "center": [5, 4], "radius": 1.25},
        ],
    }]


@pytest.mark.parametrize("scenario", ["empty", "no-mesh", "duplicate", "unknown"])
def test_preview_rejects_incomplete_or_unknown_display_data(scenario):
    p = _part()
    if scenario == "no-mesh":
        p.formed_world_triangles = ()
    elif scenario == "unknown":
        p.render_data.scene.primitives = (NS(layer="CUTTING"),)
    rows = () if scenario == "empty" else (p, p) if scenario == "duplicate" else (p,)
    with pytest.raises(ValueError):
        _payload(NS(parts=rows))


def test_live_unsaved_native_assembly_still_requires_current_source():
    from gui_modules.application.embedded_assembly_host import NativeAssemblyCanvas

    session = NS(project_path=None, project_load_epoch=2)
    class Host:
        project_controller = session

        def query(self):
            raise AssertionError("The canvas must not recompute the scene")

    app = NS(
        _scene_query_callback=Host().query,
        _phase6_last_resolved_manufacturing_signature="resolved",
        baseline_model_var=NS(get=lambda: "金庫型"),
    )
    owner = NS(app=app)
    assert NativeAssemblyCanvas._session_context(owner) == (2, None, "resolved")
    session.project_load_epoch = 3
    assert NativeAssemblyCanvas._session_context(owner) == (3, None, "resolved")
    app._phase6_last_resolved_manufacturing_signature = None
    assert NativeAssemblyCanvas._session_context(owner) is None


def test_assembly_frame_does_not_require_an_active_single_panel():
    from phase6_final_scene_view import Phase6FinalSceneViewAdapter

    data = object()
    view = NS(dependencies=NS(
        active_part=lambda: "",
        display_mode=lambda: "assembly",
        input_snapshot=lambda: {"t": 2.0},
        settings_values=lambda: {},
        alpha_bend=lambda: 0.0,
        operator_dimensions=lambda part: (400, 600, 250) if part == "box_body" else (),
        assembly_render_provider=lambda: data,
        assembly_blank_text=lambda _: "",
    ))
    frame = Phase6FinalSceneViewAdapter.build_request(view)
    assert frame.part_key == "assembly"
    assert frame.render_data is data
    assert frame.finished_dimensions == (400, 600, 250)
    view.dependencies.display_mode = lambda: "single"
    assert Phase6FinalSceneViewAdapter.build_request(view) is None


class DefaultProbe(unittest.TestCase):
    def test_default_is_deferred_and_does_not_override_native_choice(self):
        with tempfile.TemporaryDirectory() as d:
            config = Path(d)
            (config/"site").mkdir()
            for f in ("WhdCanvasHost.exe", "site/index.html", "site/viewer.js"):
                (config/f).touch()
            queued, checks, stack, starts = [], [], [], []
            class Button:
                def __init__(self, *args, **kw): pass
                def pack(self, **kw): pass
                def bind(self, *a, **kw): pass
                def after_idle(self, fn): queued.append(fn)
                def winfo_viewable(self): return True
                def configure(self, **kw): pass
            class Frame:
                def __init__(self, parent, **kw): assert parent is native.master
                def place(self, **kw): assert kw.get("in_") is native
                def lower(self, widget): assert widget is native; stack.append("native")
                def lift(self, widget): assert widget is native; stack.append("web")
                def update_idletasks(self): pass
                def winfo_id(self): return 23
                def after(self, ms, fn): checks.append(fn)
                def destroy(self): stack.append("cleanup")
            native = NS(master=object(), winfo_viewable=lambda: True)
            owner = NS(axis=NS(figure=NS(canvas=NS(get_tk_widget=lambda: native))),
                       status=NS(set=lambda _: None))
            def popen(*a, **kw):
                starts.append(a)
                return NS(poll=lambda: None, wait=lambda timeout: 0)
            with (patch.object(ui.ttk,"Button",Button), patch.object(ui.tk,"Frame",Frame),
                  patch.object(ui.subprocess,"Popen",popen),
                  patch.object(ui.subprocess,"CREATE_NO_WINDOW",0,create=True)):
                control=ui.EmbeddedCanvas(owner, object(), config)
                source=[object(), "one"]
                control._candidate=lambda: source[0]
                control._session_context=lambda: source[1]
                control._encode_candidate=lambda _: "{}"
                try:
                    control.sync_after_native_draw()
                    control.sync_after_native_draw()
                    self.assertEqual(len(queued), 1)
                    self.assertEqual(starts, [])
                    queued.pop(0)()
                    self.assertEqual(len(starts), 1)
                    self.assertEqual(stack, ["native"])
                    session = control.session
                    (session[0]/"ready").touch()
                    checks.pop(0)()
                    self.assertEqual(stack, ["native","web"])

                    # A stale host is removed before the next candidate opens;
                    # a late callback cannot lift a superseded host.
                    source[:]=[object(), "two"]
                    control.sync_after_native_draw()
                    queued.pop(0)()
                    self.assertEqual(len(starts), 2)
                    self.assertIsNot(control.session, session)
                    checks.pop(0)()
                    self.assertEqual(stack, ["native", "web", "cleanup", "native"])

                    # A failed host does not retry on every redraw.
                    (control.session[0]/"error").touch()
                    checks.pop(0)()
                    self.assertIsNone(control.session)
                    control.sync_after_native_draw()
                    self.assertEqual(queued, [])
                    self.assertEqual(len(starts), 2)

                    control.toggle() # explicit retry is available
                    self.assertEqual(len(starts), 3)
                    control.toggle() # explicit native preference
                    control.sync_after_native_draw()
                    self.assertEqual(queued, [])
                    self.assertIsNone(control.session)
                    control.toggle()
                    self.assertEqual(len(starts), 4)
                finally:
                    control.close()


class DefaultProbe(unittest.TestCase):
    def test_default_is_deferred_and_does_not_override_native_choice(self):
        with tempfile.TemporaryDirectory() as d:
            config = Path(d)
            (config/"site").mkdir()
            for f in ("WhdCanvasHost.exe", "site/index.html", "site/viewer.js"):
                (config/f).touch()
            queued, checks, stack, starts = [], [], [], []
            class Button:
                def __init__(self, *args, **kw): pass
                def pack(self, **kw): pass
                def bind(self, *a, **kw): pass
                def after_idle(self, fn): queued.append(fn)
                def winfo_viewable(self): return True
                def configure(self, **kw): pass
            class Frame:
                def __init__(self, parent, **kw): assert parent is native.master
                def place(self, **kw): assert kw.get("in_") is native
                def lower(self, widget): assert widget is native; stack.append("native")
                def lift(self, widget): assert widget is native; stack.append("web")
                def update_idletasks(self): pass
                def winfo_id(self): return 23
                def after(self, ms, fn): checks.append(fn)
                def destroy(self): stack.append("cleanup")
            native = NS(master=object(), winfo_viewable=lambda: True)
            owner = NS(axis=NS(figure=NS(canvas=NS(get_tk_widget=lambda: native))),
                       status=NS(set=lambda _: None))
            def popen(*a, **kw):
                starts.append(a)
                return NS(poll=lambda: None, wait=lambda timeout: 0)
            with (patch.object(ui.ttk,"Button",Button), patch.object(ui.tk,"Frame",Frame),
                  patch.object(ui.subprocess,"Popen",popen),
                  patch.object(ui.subprocess,"CREATE_NO_WINDOW",0,create=True)):
                control=ui.EmbeddedCanvas(owner, object(), config)
                source=[object(), "one"]
                control._candidate=lambda: source[0]
                control._session_context=lambda: source[1]
                control._encode_candidate=lambda _: "{}"
                try:
                    control.sync_after_native_draw()
                    control.sync_after_native_draw()
                    self.assertEqual(len(queued), 1)
                    self.assertEqual(starts, [])
                    queued.pop(0)()
                    self.assertEqual(len(starts), 1)
                    self.assertEqual(stack, ["native"])
                    session = control.session
                    (session[0]/"ready").touch()
                    checks.pop(0)()
                    self.assertEqual(stack, ["native","web"])

                    # A stale host is removed before the next candidate opens;
                    # a late callback cannot lift a superseded host.
                    source[:]=[object(), "two"]
                    control.sync_after_native_draw()
                    queued.pop(0)()
                    self.assertEqual(len(starts), 2)
                    self.assertIsNot(control.session, session)
                    checks.pop(0)()
                    self.assertEqual(stack, ["native", "web", "cleanup", "native"])

                    # A failed host does not retry on every redraw.
                    (control.session[0]/"error").touch()
                    checks.pop(0)()
                    self.assertIsNone(control.session)
                    control.sync_after_native_draw()
                    self.assertEqual(queued, [])
                    self.assertEqual(len(starts), 2)

                    control.toggle() # explicit retry is available
                    self.assertEqual(len(starts), 3)
                    control.toggle() # explicit native preference
                    control.sync_after_native_draw()
                    self.assertEqual(queued, [])
                    self.assertIsNone(control.session)
                    control.toggle()
                    self.assertEqual(len(starts), 4)

                    # A detached/failed render closes the host and cancels the
                    # queued priority instruction until a new committed draw.
                    control.sync_after_native_draw()
                    self.assertEqual(len(queued), 1)
                    control.sync_after_native_draw(committed=False)
                    self.assertIsNone(control.session)
                    queued.pop(0)()
                    self.assertEqual(len(starts), 4)
                    control.sync_after_native_draw()
                    queued.pop(0)()
                    self.assertEqual(len(starts), 5)
                finally:
                    control.close()
