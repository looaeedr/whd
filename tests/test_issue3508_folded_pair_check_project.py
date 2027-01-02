"""Independent roundtrip of an authored folded-cover pair, not export eligibility."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from shapely.geometry import Point


def reject(func, error):
    try:
        func()
    except ValueError as exc:
        assert error in str(exc), exc
    else:
        raise AssertionError(f'Expected {error}')


def stamp(path):
    return Path(path).read_bytes(), Path(path).stat().st_mtime_ns


def test_authored_folded_cover_pair_survives_reopen_but_not_manufacturing(tmp_path):
    d = tmp_path
    spec = WirePullBoxSpec(710, 411, 223, 4)
    mark = CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(165, 62), layer='MARKING')
    opening = api.set_wire_pull_left_opening(api.propose_wire_pull_holes(
        spec, manual=(('box_body', (mark,)),)), flat_bounds=(65, 20, 125, 70))
    src = api.build_wire_pull_project_snapshot(spec, opening)
    v8 = api.confirm_wire_pull_operator_folded_cover_check(
        src, face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
        fold_length=27, core_length=180, span=100, thickness=5)
    path = write_project(d/'source.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': v8})
    initial = stamp(path)
    digest = sha256(initial[0]).hexdigest()
    host = CircleFeature(5.3, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(150, 80))
    slot = api.build_wire_pull_left_pair_cover_slot_feature(
        u=152, v=80, width_mm=9, length_mm=13, rotation_deg=90)
    # Use the confirmed physical left Fold and overlay, not a display bbox.
    _, view, _ = api.project_wire_pull_folded_cover_check_view(v8)
    joint = next(j for j in view.geometry.joints if j.subject_part == 'left-folded-cover')
    actual = api.propose_wire_pull_left_folded_cover_fixed_pair_check(
        path, expected_source_sha256=digest, identity=('box_body','left'),
        group_id='independent-authored', host_feature=host, cover_feature=slot)
    assert stamp(path) == initial
    assert read_project(path)['snapshot'] == v8
    assert 'folded_cover_fixed_pair_check' not in v8['wire_pull_standard']
    confirm = api.confirm_wire_pull_left_folded_cover_fixed_pair_check_source
    args = dict(identity=('box_body','left'), group_id='independent-authored',
                host_feature=host, cover_feature=slot, overlay_joint=joint)
    candidate = confirm(path, expected_source_sha256=digest, **args)
    check = write_project(d/'paired.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': candidate})
    reopened = read_project(check)['snapshot']
    assert reopened == candidate
    replay = api.replay_wire_pull_left_folded_cover_fixed_pair_check_source(reopened)
    assert actual.centers_world == replay.centers_world and actual.geometry == replay.geometry
    assert not replay.body.render_data.material.covers(Point(150,80))
    assert not replay.cover_render.material.covers(Point(152,80))
    assert api.withdraw_wire_pull_left_folded_cover_fixed_pair_check_source(
        reopened, expected_snapshot=reopened) == v8
    reject(lambda: confirm(path, expected_source_sha256='0'*64, **args), 'SAVED_SOURCE_CHANGED')
    reject(lambda: confirm(path, expected_source_sha256=digest, **(args|{'identity':('box_body','right')})), 'SOURCE_REQUIRED')
    from dataclasses import replace
    reject(lambda: confirm(path, expected_source_sha256=digest, **(args|{'overlay_joint':replace(joint,joint_id='wrong')})), 'OVERLAY_JOINT_CHANGED')
    good = write_project(d/'original.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec))})
    out = d/'original-dxfs'
    paths = api.save_wire_pull_saved_project_dxf(good, out, expected_source_sha256=sha256(Path(good).read_bytes()).hexdigest())
    import ezdxf
    files = tuple(map(Path, paths.values()))
    assert len(files) == 4
    for name in files:
        doc = ezdxf.readfile(name)
        assert doc.units == 4 and not doc.audit().errors
    dx = files[0]
    original_dxf = {name: stamp(name) for name in files}
    paired_stamp = stamp(check)
    from ae_engine.cabinet_types.wire_pull_folded_cover_pair_project import RECORD
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    for mode, error in (('joint', 'OVERLAY_JOINT_CHANGED'), ('face', 'SOURCE_REQUIRED'),
                        ('version', 'PROJECT_REQUIRED')):
        forged = deepcopy(reopened)
        standard = forged['wire_pull_standard']
        record = standard[RECORD]
        if mode == 'joint':
            record['overlay_joint']['joint_id'] = 'forged'
        elif mode == 'face':
            record['identity'][1] = 'right'
        else:
            standard['version'] = 34.0
        record['record_sha256'] = _digest({k: v for k, v in record.items() if k != 'record_sha256'})
        reject(lambda: write_project(check, {'schema': PROJECT_SCHEMA, 'snapshot': forged}), error)
        assert stamp(check) == paired_stamp

    reject(lambda: api.inspect_wire_pull_saved_export(check), 'WIRE_PULL_FOLDED_COVER_PAIR_CHECK_ONLY')
    reject(lambda: api.save_wire_pull_saved_project_composed_dxf(
        check, dx, expected_source_sha256=sha256(paired_stamp[0]).hexdigest(), overwrite=True), 'WIRE_PULL_FOLDED_COVER_PAIR_CHECK_ONLY')
    assert stamp(check) == paired_stamp and stamp(path) == initial and {name: stamp(name) for name in files} == original_dxf
    print('GREEN: confirmed roundtrip, same geometry, withdrawal, wrong joint/face/stale reject, original DXF untouched', flush=True)


def test_folded_pair_formal_confirmation_reopens_one_dxf_without_unlocking_check(tmp_path):
    """A deliberate v35 source uses the same physical pair and canonical writer."""
    from collections import Counter
    from dataclasses import replace
    import ezdxf
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest

    spec = WirePullBoxSpec(710, 411, 223, 4)
    mark = CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(165, 62), layer='MARKING')
    opened = api.set_wire_pull_left_opening(api.propose_wire_pull_holes(
        spec, manual=(('box_body', (mark,)),)), flat_bounds=(65, 20, 125, 70))
    bare = api.build_wire_pull_project_snapshot(spec, opened)
    fold = api.confirm_wire_pull_operator_folded_cover_check(
        bare, face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
        fold_length=27, core_length=180, span=100, thickness=5)
    fold_path = write_project(tmp_path/'original.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': fold})
    _, view, _ = api.project_wire_pull_folded_cover_check_view(fold)
    joint = next(j for j in view.geometry.joints if j.subject_part == 'left-folded-cover')
    identity, group = ('box_body', 'left'), 'explicit-formal-test'
    check = api.confirm_wire_pull_left_folded_cover_fixed_pair_check_source(
        fold_path, expected_source_sha256=sha256(fold_path.read_bytes()).hexdigest(),
        identity=identity, group_id=group, overlay_joint=joint,
        host_feature=CircleFeature(5.3, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(150, 80)),
        cover_feature=api.build_wire_pull_left_pair_cover_slot_feature(
            u=152, v=80, width_mm=9, length_mm=13, rotation_deg=90))
    check_path = write_project(tmp_path/'pair-check.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': check})
    check_stamp = stamp(check_path)
    digest = sha256(check_stamp[0]).hexdigest()
    confirm = api.confirm_wire_pull_left_folded_cover_manufacturing_source
    args = dict(expected_source_sha256=digest, identity=identity, group_id=group,
                overlay_joint=joint, manufacturing_confirmed=True)
    reject(lambda: confirm(check_path, **(args | {'manufacturing_confirmed': False})),
           'MANUFACTURING_CONFIRMATION_REQUIRED')
    reject(lambda: confirm(check_path, **(args | {'expected_source_sha256': '0'*64})),
           'SAVED_SOURCE_CHANGED')
    reject(lambda: confirm(check_path, **(args | {'overlay_joint': replace(joint, joint_id='forged')})),
           'MANUFACTURING_OVERLAY_CHANGED')
    formal = confirm(check_path, **args)
    formal_path = write_project(tmp_path/'manufacture.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': formal})
    reopened = read_project(formal_path)['snapshot']
    assert reopened == formal
    from ae_engine.manufacturing_contracts import thaw_manufacturing_value
    from ae_engine.project_feature_codec import _encode
    from ae_engine.manufacturing_export import resolved_physical_render_parts
    request = api.ManufacturingResolveRequest(input_snapshot=reopened)
    assert thaw_manufacturing_value(request.input_snapshot) == _encode(reopened)
    common = api.resolve_manufacturing_request(request)
    direct = api.project_wire_pull_left_folded_cover_manufacturing_workspace(reopened)[1]
    assert common.geometry == direct.geometry and len(common.geometry.parts) == 5
    assert common.diagnostics.warnings == direct.diagnostics.warnings == ()
    reject(lambda: api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=check)), 'FOLDED_COVER_PAIR_CHECK_ONLY')
    reject(lambda: resolved_physical_render_parts(common.geometry), 'CABINET_FAMILY_NOT_IMPLEMENTED')
    saved = api.inspect_wire_pull_saved_export(formal_path, expected_snapshot=reopened)
    assert saved.manufacturing_blocker is None and saved.composed_output
    assert saved.part_keys == ('box_body','head','tail','lid','left-folded-cover')
    result = tmp_path/'formed-cover.dxf'
    api.save_wire_pull_saved_project_composed_dxf(formal_path, result,
        expected_source_sha256=saved.source_sha256)
    assert tuple(tmp_path.glob('*.dxf')) == (result,)
    doc = ezdxf.readfile(result)
    stats = Counter((entity.dxf.layer, entity.dxftype()) for entity in doc.modelspace())
    assert doc.units == 4 and not doc.audit().errors
    assert stats['BEND', 'LINE'] == 13 and stats['MARKING', 'CIRCLE'] == 1
    assert all(kind == 'MTEXT' for layer, kind in stats if layer == 'CHECK')
    result_stamp = stamp(result)
    reject(lambda: api.save_wire_pull_saved_project_composed_dxf(
        check_path, result, expected_source_sha256=digest, overwrite=True),
        'FOLDED_COVER_PAIR_CHECK_ONLY')
    reject(lambda: api.save_wire_pull_saved_project_dxf(
        formal_path, tmp_path/'split', expected_source_sha256=saved.source_sha256),
        'FOLDED_PAIR_COMPOSED_DXF_REQUIRED')
    forged = deepcopy(reopened)
    row = forged['wire_pull_standard']['left_folded_cover_manufacturing']
    row['overlay_joint']['joint_id'] = 'rehashed-wrong-joint'
    row['record_sha256'] = _digest({k: v for k, v in row.items() if k != 'record_sha256'})
    reject(lambda: api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=forged)), 'MANUFACTURING_CHECK_SOURCE_CHANGED')
    reject(lambda: write_project(tmp_path/'forged.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': forged}),
           'MANUFACTURING_CHECK_SOURCE_CHANGED')
    assert api.withdraw_wire_pull_left_folded_cover_manufacturing_source(
        reopened, expected_snapshot=reopened) == check
    assert stamp(check_path) == check_stamp and stamp(result) == result_stamp
    assert not (tmp_path/'forged.p6fold').exists() and not (tmp_path/'split').exists()


def _anchored_folded_sources(folder):
    from dataclasses import replace

    spec = WirePullBoxSpec(710, 411, 223, 4)
    mark = CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(165,62), layer='MARKING')
    proposal = api.propose_wire_pull_holes(
        spec, replace(api.wire_pull_default_hole_options(), anchor=True), manual=(('box_body',(mark,)),))
    base = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_opening(proposal, flat_bounds=(65,20,125,70)))
    fold = api.confirm_wire_pull_operator_folded_cover_check(
        base, face='left', edge='u_min', axis='X', angle=-90, relation='OVERLAY',
        fold_length=27, core_length=180, span=100, thickness=5)
    fold_path = write_project(folder/'fold-input.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': fold})
    _, view, _ = api.project_wire_pull_folded_cover_check_view(fold)
    joint = next(j for j in view.geometry.joints if j.subject_part == 'left-folded-cover')
    args = dict(identity=('box_body','left'), group_id='explicit-formal-test', overlay_joint=joint)
    check = api.confirm_wire_pull_left_folded_cover_fixed_pair_check_source(
        fold_path, expected_source_sha256=sha256(fold_path.read_bytes()).hexdigest(),
        host_feature=CircleFeature(5.3,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(150,80)),
        cover_feature=api.build_wire_pull_left_pair_cover_slot_feature(u=152,v=80,width_mm=9,length_mm=13,rotation_deg=90), **args)
    check_path = write_project(folder/'pair-input.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': check})
    formal = api.confirm_wire_pull_left_folded_cover_manufacturing_source(
        check_path, expected_source_sha256=sha256(check_path.read_bytes()).hexdigest(),
        manufacturing_confirmed=True, **args)
    return fold, check, formal


def test_folded_cover_default_edit_keeps_existing_pair_and_formal_scope(tmp_path):
    import ezdxf
    import pytest
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from gui_modules.project_actions import _source_view_result

    sources = _anchored_folded_sources(tmp_path)
    for v, old in zip((8,34,35),sources):
        before = write_project(tmp_path/f'before-{v}.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':old})
        raw = before.read_bytes()
        old = read_project(before)['snapshot']
        defaults = dict(old['wire_pull_standard']['options']['defaults'], anchor_near=110.)
        assert api.supports_wire_pull_hole_defaults_source(old)
        proposal, new = api.propose_wire_pull_hole_defaults(
            old, expected_snapshot=old, defaults=defaults, anchor_faces=(('lid','outer'),))
        row = new['wire_pull_standard']
        assert row['version'] == v and row['options']['defaults']['anchor_near'] == 110.
        assert [(m.part_key,m.face_id) for m in proposal.members if m.kind=='anchor'] == [('lid','outer')]*4
        for key in ('spec','manual','overrides','additions','removed','sizes'):
            assert row[key] == old['wire_pull_standard'][key]
        for record, hash_keys in (
            ('folded_cover_check', {'base_sha256'}),
            ('folded_cover_fixed_pair_check', {'base_sha256','record_sha256'}),
            ('left_folded_cover_manufacturing', {'check_source_sha256','pair_record_sha256','record_sha256'}),
        ):
            if record in row:
                assert {k:t for k,t in row[record].items() if k not in hash_keys} == {k:t for k,t in old['wire_pull_standard'][record].items() if k not in hash_keys}
        after = write_project(tmp_path/f'after-{v}.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':new})
        assert read_project(after)['snapshot'] == new
        view0,b0 = _source_view_result(None,old)
        view1,b1 = _source_view_result(None,new)
        assert b0 == b1 and view0.geometry.joints == view1.geometry.joints
        assert view0.diagnostics.warnings == view1.diagnostics.warnings
        assert {p.part_key for p in view0.geometry.parts if p.render_data.scene.primitives != view1.geometry.part(p.part_key).render_data.scene.primitives} == {'box_body','lid'}
        if v == 35:
            for path in (before,after):
                receipt=api.inspect_wire_pull_saved_export(path)
                assert receipt.composed_output and receipt.manufacturing_blocker is None
                output=tmp_path/(path.stem+'.dxf')
                result=api.save_wire_pull_saved_project_composed_dxf(path,output,expected_source_sha256=receipt.source_sha256)
                assert len(result.sheets)==5
                doc=ezdxf.readfile(output)
                assert doc.units==4 and not doc.audit().errors
        else:
            output=tmp_path/f'blocked-{v}.dxf'
            with pytest.raises(ValueError,match='CHECK_ONLY'):
                api.save_wire_pull_saved_project_composed_dxf(after,output,expected_source_sha256=sha256(after.read_bytes()).hexdigest())
            assert not output.exists()
        assert before.read_bytes()==raw
    with pytest.raises(ValueError,match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(sources[-1],expected_snapshot={},defaults=defaults)
    forged=deepcopy(sources[-1])
    record=forged['wire_pull_standard']['left_folded_cover_manufacturing']
    record['pair_record_sha256']='0'*64
    record['record_sha256']=_digest({k:v for k,v in record.items() if k!='record_sha256'})
    with pytest.raises(ValueError,match='CHECK_SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(forged,expected_snapshot=forged,defaults=defaults)
