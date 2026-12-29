"""Selection uses real replayed faces independently of the v23 DXF gate."""
from dataclasses import replace
from hashlib import sha256

from ae_engine import manufacturing_api as api
from tests.test_issue3508_dual_fastener_main_routing import saved_dual_check


def test_v23_keeps_real_opened_faces_but_rejects_an_unbound_overlay(saved_dual_check):
    original, original_bytes, path, snapshot = saved_dual_check
    before = sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns
    _, result, _, _ = api.project_wire_pull_dual_endcap_fastener_workspace(snapshot)
    geometry = result.geometry
    assert len(geometry.parts) == 6
    # Drop actual assembly joints without changing the visible panel meshes.
    unbound = replace(geometry, joints=())
    assert api.wire_pull_selectable_face_ids(unbound) == ()
    assert api.wire_pull_selectable_face_render_part(unbound, ("head", "outer")) is None
    assert original.read_bytes() == original_bytes
    assert (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) == before
    assert len(api.wire_pull_selectable_face_ids(geometry)) == 6
    assert api.wire_pull_selectable_face_render_part(geometry, ("head", "outer")) == "head_flat_cover"
    assert api.wire_pull_selectable_face_render_part(geometry, ("tail", "outer")) == "tail_flat_cover"
    assert api.pick_wire_pull_selectable_face(geometry, (500., -130.5, -1.5), (-1., 0., 0.)) == ("box_body", "right")
