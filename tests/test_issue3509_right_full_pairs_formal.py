"""Right shared opening: a saved formal transaction, not a CHECK export bypass."""
from copy import deepcopy
from hashlib import sha256

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from test_issue3509_right_individual_thickness import A, B, ROWS, _v24


def test_individual_right_covers_confirm_save_reopen_and_export_one_dxf(tmp_path):
    original = write_project(
        tmp_path / 'original.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': _v24()})
    original_source = read_project(original)['snapshot']
    original_receipt = api.inspect_wire_pull_saved_export(original, expected_snapshot=original_source)
    prior_output = tmp_path / 'previous.dxf'
    api.save_wire_pull_saved_project_composed_dxf(
        original, prior_output, expected_source_sha256=original_receipt.source_sha256)
    previous = (prior_output.read_bytes(), prior_output.stat().st_mtime_ns)

    checked, _ = api.confirm_wire_pull_right_shared_strip_check_source(
        original_source, expected_snapshot=original_source, identity=('box_body', 'right'),
        seam_u=979., strip_thickness_mm=3., cover_thickness_by_id_mm={A: 2., B: 4.},
        screw_rows=ROWS)
    check_path = write_project(
        tmp_path / 'right-check.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': checked})
    check = read_project(check_path)['snapshot']
    assert check == checked
    check_bytes = check_path.read_bytes()
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            check_path, prior_output, overwrite=True,
            expected_source_sha256=sha256(check_bytes).hexdigest())

    # Explicit fixture values; these are not defaults for a user workpiece.
    bounds = {
        A: {'corner_centers_uv': (900., 30., 960., 380.), 'first_rotation_deg': 0},
        B: {'corner_centers_uv': (1000., 30., 1060., 380.), 'first_rotation_deg': 0},
    }
    additions = tuple(
        dict(row, group_id=f'test-extra-{i}', host_v=240., cover_slot_rotation_deg=angle)
        for i, (row, angle) in enumerate(zip(ROWS, (90, 0)))
    )
    options = dict(expected_snapshot=check, bounds_by_cover=bounds, max_pitch_mm=500.)
    confirm = api.confirm_wire_pull_right_full_pairs_manufacturing_source
    with pytest.raises(ValueError, match='CONFIRMATION_REQUIRED'):
        confirm(check, extra_screw_rows=additions, manufacturing_confirmed=False, **options)
    with pytest.raises(ValueError, match='ONE_EXPLICIT_PAIR_PER_COVER_REQUIRED'):
        confirm(check, extra_screw_rows=additions[:1], manufacturing_confirmed=True, **options)

    formal = confirm(check, extra_screw_rows=additions, manufacturing_confirmed=True, **options)
    assert formal['wire_pull_standard']['version'] == 39
    assert formal['wire_pull_standard']['right_shared_strip_check']['screws'] == list(ROWS)
    formal_path = write_project(
        tmp_path / 'right-formal.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': formal})
    reopened = read_project(formal_path)['snapshot']
    assert reopened == formal
    _, replayed, _ = api.project_wire_pull_right_full_pairs_workspace(reopened)
    common = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=reopened))
    assert common.geometry == replayed.geometry
    assert common.diagnostics.warnings == replayed.diagnostics.warnings == ()
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=check))
    from ae_engine.manufacturing_export import resolved_physical_render_parts
    with pytest.raises(ValueError, match='CABINET_FAMILY_NOT_IMPLEMENTED'):
        resolved_physical_render_parts(common.geometry)
    strip = 'right_shared_opening_u_strip'
    for key, thickness in ((A, 2.), (B, 4.)):
        part = replayed.geometry.part(key)
        assert triangle_bounds(part.formed_world_triangles)[0] == pytest.approx((318.5, 318.5+thickness))
        assert len(part.render_data.material.interiors) == 6
    assert len(replayed.geometry.part(strip).render_data.material.interiors) == 4

    receipt = api.inspect_wire_pull_saved_export(formal_path, expected_snapshot=reopened)
    assert tuple(receipt.part_keys) == (*original_receipt.part_keys, A, B, strip)
    output = tmp_path / 'right-formal.dxf'
    api.save_wire_pull_saved_project_composed_dxf(
        formal_path, output, expected_source_sha256=receipt.source_sha256)
    dxf = ezdxf.readfile(output)
    audit = dxf.audit()
    assert dxf.units == 4 and not audit.errors and not audit.fixes
    assert {entity.plain_text() for entity in dxf.modelspace().query('MTEXT')} >= set(receipt.part_keys)
    assert {path.name for path in tmp_path.glob('*.dxf')} == {output.name, prior_output.name}
    assert check_path.read_bytes() == check_bytes
    assert (prior_output.read_bytes(), prior_output.stat().st_mtime_ns) == previous

    tampered = deepcopy(reopened)
    tampered['wire_pull_standard']['right_full_pairs_formal']['max_pitch_mm'] = 501.
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=tampered))
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        write_project(tmp_path / 'invalid.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': tampered})
    assert not (tmp_path / 'invalid.p6fold').exists()


def test_v38_actual_view_keeps_original_physical_owner_and_formal_writer(tmp_path):
    from pathlib import Path
    from phase6_project_controller import Phase6ProjectController
    path=Path(__file__).parent/'fixtures'/'issue3509_right_shared_corners_v38.p6fold'
    old=(path.read_bytes(),path.stat().st_mtime_ns)
    # Fixture identity is newline-stable across Git checkouts; writer guards use raw bytes.
    assert sha256(old[0].replace(b'\r\n', b'\n')).hexdigest() == 'b6450928fa3ad63d99063288bcdd997ad067cf3268c97bfb0cf514bff75b9fea'
    source=read_project(path)['snapshot']; assert source['wire_pull_standard']['version']==38
    proposal,result,bounds=api.project_wire_pull_right_shared_corners_workspace(source)
    check=api.project_wire_pull_right_shared_corners_check_source(source)
    base=api.withdraw_wire_pull_right_shared_corners_check_source(source,expected_snapshot=source)
    p0,base_view,b0=api.project_wire_pull_right_shared_strip_check_source(base)
    assert proposal==p0 and bounds==b0 and len(check.pairs)==8
    assert result.diagnostics.warnings==('WIRE_PULL_RIGHT_SHARED_CORNERS_CHECK_ONLY',)
    keys=tuple(x.part_key for x in base_view.geometry.parts)
    assert len(keys)==9 and tuple(x.part_key for x in result.geometry.parts)==keys
    assert result.geometry.joints==base_view.geometry.joints
    replacement={p.part_key:p for p in (check.body,*check.covers,check.strip)}
    for key in keys:
        actual=result.geometry.part(key); prior=base_view.geometry.part(key)
        if key in replacement:
            assert actual.render_data==replacement[key].render_data
            assert actual.formed_world_triangles==replacement[key].world_triangles
        else: assert actual==prior
    controller=Phase6ProjectController(read_project=read_project,write_project=write_project,schema=PROJECT_SCHEMA,route_wire_pull=True)
    restored,_,rows=controller.load_wire_pull_preview(path,snapshot=source)
    assert restored==source and tuple(rows)==tuple((p.part_key,p.render_data) for p in result.geometry.parts)
    invalid=deepcopy(source);invalid['wire_pull_standard']['right_shared_corners_check']['base_sha256']='0'*64
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        controller.load_wire_pull_preview(path,snapshot=invalid)
    assert controller.committed_snapshot()==source
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=source))
    formal_path=Path(__file__).parent/'fixtures'/'issue3509_right_full_pairs_v39.p6fold'; receipt=api.inspect_wire_pull_saved_export(formal_path); assert receipt.manufacturing_blocker is None
    prior_dxf=tmp_path/'old-formal.dxf';api.save_wire_pull_saved_project_composed_dxf(formal_path,prior_dxf,expected_source_sha256=receipt.source_sha256)
    doc=ezdxf.readfile(prior_dxf); audit=doc.audit();assert doc.units==4 and not audit.errors and not audit.fixes
    old_dxf=prior_dxf.read_bytes(),prior_dxf.stat().st_mtime_ns
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(path,prior_dxf,overwrite=True,expected_source_sha256=sha256(old[0]).hexdigest())
    assert (prior_dxf.read_bytes(),prior_dxf.stat().st_mtime_ns)==old_dxf
    assert (path.read_bytes(),path.stat().st_mtime_ns)==old


def test_saved_right_full_pairs_defaults_preserve_explicit_consent_and_geometry(tmp_path):
    from collections import Counter
    from ezdxf.lldxf.tagwriter import TagCollector
    base=_v24()
    inputs=dict(identity=('box_body','right'),seam_u=979.,strip_thickness_mm=3.,
                cover_thickness_by_id_mm={A:2.,B:4.},screw_rows=ROWS)
    check,_=api.confirm_wire_pull_right_shared_strip_check_source(base,expected_snapshot=base,**inputs)
    bounds={A:{'corner_centers_uv':(900.,30.,960.,380.),'first_rotation_deg':0},
            B:{'corner_centers_uv':(1000.,30.,1060.,380.),'first_rotation_deg':0}}
    additions=tuple(dict(row,group_id=f'test-extra-{i}',host_v=240.,cover_slot_rotation_deg=angle)
                    for i,(row,angle) in enumerate(zip(ROWS,(90,0))))
    options=dict(bounds_by_cover=bounds,max_pitch_mm=500.,extra_screw_rows=additions,manufacturing_confirmed=True)
    original=api.confirm_wire_pull_right_full_pairs_manufacturing_source(check,expected_snapshot=check,**options)
    path=write_project(tmp_path/'old.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':original})
    frozen=path.read_bytes(),path.stat().st_mtime_ns
    source=read_project(path)['snapshot']
    defaults=dict(source['wire_pull_standard']['options']['defaults'],anchor_near=110.)
    faces=(('lid','outer'),)
    proposal,candidate=api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,defaults=defaults,anchor_faces=faces)
    _,edited_base=api.propose_wire_pull_hole_defaults(base,expected_snapshot=base,defaults=defaults,anchor_faces=faces)
    expected_check,_=api.confirm_wire_pull_right_shared_strip_check_source(edited_base,expected_snapshot=edited_base,**inputs)
    expected=api.confirm_wire_pull_right_full_pairs_manufacturing_source(expected_check,expected_snapshot=expected_check,**options)
    assert candidate==expected
    new_check=api.withdraw_wire_pull_right_full_pairs_manufacturing_source(candidate,expected_snapshot=candidate)
    assert new_check==expected_check
    assert api.withdraw_wire_pull_right_shared_strip_check_source(new_check,expected_snapshot=new_check)==edited_base
    assert len([m for m in proposal.members if m.kind=='anchor' and m.part_key=='lid'])==4
    _,old_view,_=api.project_wire_pull_right_full_pairs_workspace(source)
    _,new_view,_=api.project_wire_pull_right_full_pairs_workspace(candidate)
    assert new_view.geometry.joints==old_view.geometry.joints
    for key in (A,B,'right_shared_opening_u_strip','head_flat_cover','tail_flat_cover'):
        assert new_view.geometry.part(key)==old_view.geometry.part(key)
    saved=write_project(tmp_path/'new.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    assert read_project(saved)['snapshot']==candidate
    docs=[]
    for p,name in ((path,'old.dxf'),(saved,'new.dxf')):
        receipt=api.inspect_wire_pull_saved_export(p)
        assert receipt.manufacturing_blocker is None and len(receipt.part_keys)==9 and receipt.composed_output
        dst=tmp_path/name
        api.save_wire_pull_saved_project_composed_dxf(p,dst,expected_source_sha256=receipt.source_sha256)
        doc=ezdxf.readfile(dst);assert doc.units==4 and not doc.audit().errors
        docs.append(doc)
    def tags(doc):
        return Counter(repr([(t.code,t.value) for t in TagCollector.dxftags(e) if t.code not in (5,330)])
            for e in doc.modelspace() if not(e.dxftype()=='CIRCLE' and e.dxf.layer=='CUTTING' and e.dxf.radius==8.))
    assert tags(docs[0])==tags(docs[1])
    target=tmp_path/'new.dxf';fingerprint=target.read_bytes(),target.stat().st_mtime_ns
    checked=write_project(tmp_path/'check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':new_check})
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(checked,target,overwrite=True,expected_source_sha256=sha256(checked.read_bytes()).hexdigest())
    assert (target.read_bytes(),target.stat().st_mtime_ns)==fingerprint
    for key in ('right_full_pairs_formal','right_shared_strip_check'):
        bad=deepcopy(source); bad['wire_pull_standard'][key]['record_sha256']='0'*64
        with pytest.raises(ValueError,match='SOURCE_CHANGED'):
            api.propose_wire_pull_hole_defaults(bad,expected_snapshot=bad,defaults=defaults)
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(source,expected_snapshot=candidate,defaults=defaults)
    assert (path.read_bytes(),path.stat().st_mtime_ns)==frozen


def test_saved_right_corner_check_defaults_preserve_explicit_pairs_and_blocker(tmp_path):
    """The remaining shared-strip CHECK uses the same authenticated parent replay."""
    from pathlib import Path
    fixture=Path(__file__).parent/'fixtures'/'issue3509_right_shared_corners_v38.p6fold'
    raw=fixture.read_bytes()
    path=tmp_path/'original.p6fold'; path.write_bytes(raw)
    source=read_project(path)['snapshot']
    row=source['wire_pull_standard']['right_shared_corners_check']
    assert source['wire_pull_standard']['version']==38
    old=api.project_wire_pull_right_shared_corners_check_source(source)
    _,old_view,_=api.project_wire_pull_right_shared_corners_workspace(source)
    old_parent=api.withdraw_wire_pull_right_shared_corners_check_source(source,expected_snapshot=source)
    _,old_base,_=api.project_wire_pull_right_shared_strip_check_source(old_parent)
    defaults=dict(source['wire_pull_standard']['options']['defaults'],anchor_near=110.)
    faces=(('lid','outer'),)
    assert api.supports_wire_pull_hole_defaults_source(source)
    proposal,candidate=api.propose_wire_pull_hole_defaults(source,expected_snapshot=source,defaults=defaults,anchor_faces=faces)
    new_row=candidate['wire_pull_standard']['right_shared_corners_check']
    assert candidate['wire_pull_standard']['version']==38
    assert new_row['bounds_by_cover']==row['bounds_by_cover'] and new_row['max_pitch_mm']==row['max_pitch_mm']
    new_parent=api.withdraw_wire_pull_right_shared_corners_check_source(candidate,expected_snapshot=candidate)
    _,new_base,_=api.project_wire_pull_right_shared_strip_check_source(new_parent)
    new=api.project_wire_pull_right_shared_corners_check_source(candidate)
    restored,new_view,_=api.project_wire_pull_right_shared_corners_workspace(candidate)
    assert proposal==restored
    assert new.pairs==old.pairs and new.covers==old.covers and new.strip==old.strip
    assert old_view.geometry.joints==new_view.geometry.joints
    def body_cut(view,base):
        prior=base.geometry.part('box_body').render_data.scene.primitives
        return tuple(p for p in view.body.render_data.scene.primitives if p not in prior)
    assert body_cut(old,old_base)==body_cut(new,new_base)
    saved=write_project(tmp_path/'edited.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':candidate})
    assert read_project(saved)['snapshot']==candidate
    formal=Path(__file__).parent/'fixtures'/'issue3509_right_full_pairs_v39.p6fold'
    formal_receipt=api.inspect_wire_pull_saved_export(formal)
    assert formal_receipt.manufacturing_blocker is None
    output=tmp_path/'prior.dxf'
    api.save_wire_pull_saved_project_composed_dxf(formal,output,expected_source_sha256=formal_receipt.source_sha256)
    before=output.read_bytes(),output.stat().st_mtime_ns
    for p in (path,saved):
        with pytest.raises(ValueError,match='WIRE_PULL_RIGHT_SHARED_CORNERS_CHECK_ONLY'):
            api.inspect_wire_pull_saved_export(p)
        with pytest.raises(ValueError,match='WIRE_PULL_RIGHT_SHARED_CORNERS_CHECK_ONLY'):
            api.save_wire_pull_saved_project_composed_dxf(
                p,output,overwrite=True,expected_source_sha256=sha256(p.read_bytes()).hexdigest())
        assert (output.read_bytes(),output.stat().st_mtime_ns)==before
    d=ezdxf.readfile(output); audit=d.audit()
    assert d.units==4 and not audit.errors and not audit.fixes
    wrong=deepcopy(source);wrong['wire_pull_standard']['right_shared_corners_check']['base_sha256']='0'*64
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(wrong,expected_snapshot=wrong,defaults=defaults)
    with pytest.raises(ValueError,match='WIRE_PULL_PROJECT_SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(source,expected_snapshot=candidate,defaults=defaults)
    assert path.read_bytes()==raw and fixture.read_bytes()==raw
