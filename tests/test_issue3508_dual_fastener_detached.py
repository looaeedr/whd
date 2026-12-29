"""Public Engine detached CHECK from a saved v20 with two true openings."""
from hashlib import sha256

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def test_saved_dual_pair_check_keeps_version_twenty_and_export_gate(tmp_path):
    spec = WirePullBoxSpec(637,411,223,3)
    p = api.propose_wire_pull_holes(spec)
    p = api.set_wire_pull_head_opening(p, flat_bounds=(90.,70.,150.,110.))
    p = api.set_wire_pull_tail_opening(p, flat_bounds=(95.,65.,150.,105.))
    base = api.build_wire_pull_project_snapshot(spec,p)
    source = base
    for side in ('tail','head'):
        source = api.edit_wire_pull_head_tail_flat_cover_source(
            source,expected_snapshot=source,identity=(side,'outer'),enabled=True)
    path = write_project(tmp_path/'dual.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':source})
    from pathlib import Path
    path = Path(path)
    saved = read_project(path)['snapshot']
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    mtime = path.stat().st_mtime_ns
    _, old = api.project_wire_pull_head_tail_flat_cover_source(saved)
    rows = {c.identity:dict(band_id='via-'+c.identity[0],
              band_polygon_uv=((90,115),(365,115),(365,145),(90,145)),
              centerline_uv=((100,130),(355,130)),overlay_joint=c.geometry.joints[-1].to_dict())
            for c in old.cover_checks}
    preview = api.resolve_wire_pull_dual_endcap_fastener_band_cut_check
    for value, case, code in (
        ('0'*64, rows, 'SAVED_SOURCE_CHANGED'),
        (digest, {('head','outer'):rows['head','outer']}, 'TWO_BANDS_REQUIRED'),
        (digest, {**rows,('tail','outer'):dict(rows['tail','outer'],overlay_joint=rows['head','outer']['overlay_joint'])},
         'OVERLAY_JOINT_SOURCE_REQUIRED'),
    ):
        with pytest.raises(ValueError, match=code):
            preview(path,expected_source_sha256=value,bands=case)
    result = preview(path,expected_source_sha256=digest,bands=rows)
    assert result.source_sha256 == digest
    assert result.warning_code == 'WIRE_PULL_DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY'
    assert result.outside_bounds == old.outside_bounds
    assert result.geometry.joints == old.geometry.joints
    for c in result.cuts:
        side = c.identity[0]
        assert len(c.pairs)==2 and c.overlay_joint in old.geometry.joints
        for pair in c.pairs:
            assert pair.host_center_world[::2]==pair.cover_center_world[::2]
            assert pair.world_axis==(0.,1. if side=='head' else -1.,0.)
        for key in (side,side+'_flat_cover'):
            old_part=old.geometry.part(key)
            part=result.geometry.part(key)
            assert part == c.geometry.part(key)
            assert part.render_data.material.area < old_part.render_data.material.area
            assert diagnose_world_mesh_triangle_edge_incidence(part.formed_world_triangles).edges_manifold_closed
    for key in ('box_body','lid'):
        assert result.geometry.part(key)==old.geometry.part(key)
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker=='WIRE_PULL_HEAD_TAIL_FLAT_COVER_CHECK_ONLY'
    output = tmp_path / 'no-manufacturing' / 'combined.dxf'
    with pytest.raises(ValueError, match='HEAD_TAIL_FLAT_COVER_CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            path, output, expected_source_sha256=digest,
        )
    assert not output.parent.exists()
    assert path.read_bytes()==raw and path.stat().st_mtime_ns==mtime
