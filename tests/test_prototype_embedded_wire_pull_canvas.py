import json
from types import SimpleNamespace as NS

import pytest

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


def test_preview_disabled_builds_no_widget(monkeypatch):
    monkeypatch.delenv("WHD_EMBEDDED_CANVAS_ROOT", raising=False)
    assert install_embedded_canvas(None, None) is None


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
