"""Individual right-cover CHECK inputs, using a generated v24 parent."""
from copy import deepcopy
from hashlib import sha256
import pytest
from pathlib import Path
from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def _v24():
    spec = WirePullBoxSpec(637, 411, 223, 3, left_return_material_mm=25, right_return_material_mm=25)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_right_opening(proposal, flat_bounds=(929,125,1029,265))
    proposal = api.set_wire_pull_head_opening(proposal, flat_bounds=(90,70,150,110))
    proposal = api.set_wire_pull_tail_opening(proposal, flat_bounds=(95,65,150,105))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    identities = (('head','outer'), ('tail','outer'))
    for identity in identities:
        source = api.edit_wire_pull_head_tail_flat_cover_source(
            source, expected_snapshot=source, identity=identity, enabled=True)
    _, view = api.project_wire_pull_head_tail_flat_cover_source(source)
    bands = {cover.identity: dict(
        band_id=cover.identity[0], overlay_joint=cover.geometry.joints[-1].to_dict(),
        band_polygon_uv=((90,115),(365,115),(365,145),(90,145)),
        centerline_uv=((100,130),(355,130))) for cover in view.cover_checks}
    checked = api.confirm_wire_pull_dual_endcap_fastener_check_source(
        source, expected_snapshot=source, bands=bands)
    formal = api.confirm_wire_pull_dual_endcap_fastener_manufacturing_source(
        checked, expected_snapshot=checked, identities=identities, manufacturing_confirmed=True)
    return formal

A='right_shared_opening_cover_a'; B='right_shared_opening_cover_b'
ROWS=tuple(dict(group_id=f'right-{i+1}',cover_index=i,host_u=u,host_v=180.,cover_slot_width_mm=9.,cover_slot_length_mm=13.,cover_slot_rotation_deg=angle,strip_diameter_mm=5.3) for i,(u,angle) in enumerate(((966.,0),(992.,90))))

def test_explicit_cover_thickness_by_identity_saved_replay_and_old_compatibility(tmp_path):
    base_path=write_project(tmp_path/'v24.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':_v24()})
    raw=base_path.read_bytes(); base=read_project(base_path)['snapshot']
    common=dict(expected_snapshot=base,identity=('box_body','right'),seam_u=979.,strip_thickness_mm=3.,screw_rows=ROWS)
    cases=({A:2.,B:4.},{A:4.,B:2.})
    original_parts = None
    for i,thicknesses in enumerate(cases):
        candidate,(_,view,_)=api.confirm_wire_pull_right_shared_strip_check_source(base,cover_thickness_by_id_mm=thicknesses,**common)
        parts = tuple(view.geometry.part(key) for key in ('box_body', 'right_shared_opening_u_strip'))
        if original_parts is None:
            original_parts = parts
        else:
            assert parts == original_parts
        assert len(parts[1].render_data.material.interiors) == 2
        assert all(len(view.geometry.part(key).render_data.material.interiors) == 1 for key in (A,B))
        row=candidate['wire_pull_standard']['right_shared_strip_check']
        assert row['cover_thickness_by_id_mm']==thicknesses and 'cover_thickness_mm' not in row
        for key,t in thicknesses.items():
            bounds=triangle_bounds(view.geometry.part(key).formed_world_triangles)
            assert bounds[0][0]==pytest.approx(318.5) and bounds[0][1]==pytest.approx(318.5+t)
        path=write_project(tmp_path/f'check-{i}.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
        saved=read_project(path)['snapshot']; assert saved==candidate
        _,replayed,_=api.project_wire_pull_right_shared_strip_check_source(saved)
        assert replayed.geometry == view.geometry
        assert replayed.diagnostics.warnings==('WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY',)
        with pytest.raises(ValueError,match='CHECK_ONLY'):
            api.save_wire_pull_saved_project_composed_dxf(path,tmp_path/f'blocked-{i}.dxf',expected_source_sha256=sha256(path.read_bytes()).hexdigest())
        assert not (tmp_path/f'blocked-{i}.dxf').exists()
        assert api.withdraw_wire_pull_right_shared_strip_check_source(saved,expected_snapshot=saved)==base
    assert base_path.read_bytes()==raw
    for invalid in ({A:2.},{A:2.,'wrong':4.},{A:float('nan'),B:4.}):
        with pytest.raises(ValueError):
            api.confirm_wire_pull_right_shared_strip_check_source(base,cover_thickness_by_id_mm=invalid,**common)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.confirm_wire_pull_right_shared_strip_check_source(base,cover_thickness_by_id_mm=cases[0],**dict(common,expected_snapshot={}))
    old,_=api.confirm_wire_pull_right_shared_strip_check_source(base,cover_thickness_mm=3.,**common)
    old_path=write_project(tmp_path/'legacy.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':old})
    _,old_view,_=api.project_wire_pull_right_shared_strip_check_source(read_project(old_path)['snapshot'])
    assert old_view.diagnostics.warnings==('WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY',)


def test_individual_source_tamper_does_not_overwrite_formal_dxf(tmp_path):
    base_path=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':_v24()})
    base=read_project(base_path)['snapshot']
    out=tmp_path/'original.dxf'
    receipt=api.inspect_wire_pull_saved_export(base_path,expected_snapshot=base)
    api.save_wire_pull_saved_project_composed_dxf(base_path,out,expected_source_sha256=receipt.source_sha256)
    old=(out.read_bytes(),out.stat().st_mtime_ns)
    candidate,_=api.confirm_wire_pull_right_shared_strip_check_source(base,expected_snapshot=base,
        identity=('box_body','right'),seam_u=979.,strip_thickness_mm=3.,
        cover_thickness_by_id_mm={A:2.,B:4.},screw_rows=ROWS)
    check=write_project(tmp_path/'individual.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(check,out,overwrite=True,expected_source_sha256=sha256(check.read_bytes()).hexdigest())
    assert (out.read_bytes(),out.stat().st_mtime_ns)==old
    bad=deepcopy(read_project(check)['snapshot'])
    bad['wire_pull_standard']['right_shared_strip_check']['cover_thickness_by_id_mm'][A]=2.1
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        write_project(tmp_path/'bad.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':bad})
    assert (out.read_bytes(),out.stat().st_mtime_ns)==old
