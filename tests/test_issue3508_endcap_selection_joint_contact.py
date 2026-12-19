"""Paired cover selection must remain bound to the real overlay contact."""
from dataclasses import replace

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def test_saved_endcap_overlay_cannot_select_after_its_shell_leaves_the_host(tmp_path):
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_head_opening(proposal, flat_bounds=(90, 70, 150, 110))
    proposal = api.set_wire_pull_tail_opening(proposal, flat_bounds=(95, 65, 150, 105))
    snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
    for side in ("head", "tail"):
        snapshot = api.edit_wire_pull_head_tail_flat_cover_source(
            snapshot, expected_snapshot=snapshot, identity=(side, "outer"), enabled=True,
        )
    path = tmp_path / "dual.p6fold"
    write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": snapshot})
    before = path.read_bytes(), path.stat().st_mtime_ns
    _, checked = api.project_wire_pull_head_tail_flat_cover_source(read_project(path)["snapshot"])
    geometry = checked.geometry
    assert len(api.wire_pull_selectable_face_ids(geometry)) == 6

    host = geometry.part("head")
    cover = geometry.part("head_flat_cover")
    triangles = tuple(tuple((x, y + 1.0, z) for x, y, z in tri)
                      for tri in cover.formed_world_triangles)
    host_max_y = max(p[1] for tri in host.formed_world_triangles for p in tri)
    assert min(p[1] for tri in triangles for p in tri) - host_max_y == 1.0
    detached = replace(cover, formed_world_triangles=triangles)
    stale = replace(geometry, parts=tuple(detached if p is cover else p for p in geometry.parts))
    assert stale.joints == geometry.joints
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert api.wire_pull_selectable_face_render_part(stale, ("head", "outer")) is None
