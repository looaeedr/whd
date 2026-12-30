"""Mixed strip CHECK persistence through a real project file and real DXF gate."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_mixed_strip_junction import _row, _source

KEY = 'wire_pull_standard'
RECORD = 'left_mixed_u_strip_check'


def _confirmed(base, **overrides):
    args = dict(expected_snapshot=base, identity=('box_body', 'left'),
                seam_u=130., seam_v=195., strip_thickness_mm=2., screw_rows=(
                    _row('p', 'primary', 1, 100., 185.),
                    _row('a', 'branch_min', 1, 118., 146.),
                    _row('b', 'branch_max', 4, 143., 244.),
                ))
    return api.confirm_wire_pull_left_mixed_u_strip_project_check(base, **{**args, **overrides})


def test_mixed_check_saved_source_replays_and_withdraws_without_exporting(tmp_path):
    base = _source()
    source = write_project(tmp_path/'before.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=base))
    original = source.read_bytes()
    production = tmp_path/'existing'
    api.save_wire_pull_saved_project_dxf(
        source, production, expected_source_sha256=sha256(original).hexdigest(),
    )
    old = {p.name:(p.read_bytes(), p.stat().st_mtime_ns) for p in production.glob('*.dxf')}
    assert len(old) == 4
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        _confirmed(base, expected_snapshot={})
    saved, before = _confirmed(base)
    assert read_project(source)['snapshot'] == base and source.read_bytes() == original
    assert saved[KEY]['version'] == 25
    assert set(saved[KEY][RECORD]) == {
        'form', 'base_sha256', 'record_sha256', 'identity', 'seam_u', 'seam_v',
        'strip_thickness_mm', 'priority', 'screw_rows', 'part_keys', 'seat_keys',
    }
    path = write_project(tmp_path/'mixed.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=saved))
    saved_bytes = path.read_bytes()
    reopened = read_project(path)['snapshot']
    after = api.project_wire_pull_left_mixed_u_strip_project_check_view(reopened)
    assert before.screw_pairs == after.screw_pairs and before.cover_seats == after.cover_seats
    for a,b in zip((*before.strips,*before.covers), (*after.strips,*after.covers), strict=True):
        assert a.part_key == b.part_key
        assert a.render_data.material.equals_exact(b.render_data.material, 0.)
        assert a.world_triangles == b.world_triangles
    with pytest.raises(ValueError, match='MIXED_U_STRIP_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(path, expected_snapshot=reopened)
    single = production / 'never.dxf'
    for writer, target in [(api.save_wire_pull_saved_project_dxf, production),
                           (api.save_wire_pull_saved_project_composed_dxf, single)]:
        with pytest.raises(ValueError, match='MIXED_U_STRIP_CHECK_ONLY'):
            writer(path, target, expected_source_sha256=sha256(saved_bytes).hexdigest(), overwrite=True)
    assert old == {p.name:(p.read_bytes(), p.stat().st_mtime_ns) for p in production.glob('*.dxf')}
    assert not single.exists() and path.read_bytes() == saved_bytes
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.withdraw_wire_pull_left_mixed_u_strip_project_check(reopened, expected_snapshot=saved[KEY])
    revoked = api.withdraw_wire_pull_left_mixed_u_strip_project_check(reopened, expected_snapshot=reopened)
    assert revoked == base
    out = write_project(tmp_path/'revoked.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=revoked))
    assert read_project(out)['snapshot'] == base


def test_mixed_check_rejects_drift_invalid_identity_and_changed_form(tmp_path):
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest

    saved, _ = _confirmed(_source())
    good = write_project(tmp_path/'mixed.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=saved))
    before = good.read_bytes(), good.stat().st_mtime_ns

    def resign(row):
        row['record_sha256'] = _digest({k:v for k,v in row.items() if k!='record_sha256'})

    for mutate, error, signed in [
        (lambda data,row: data.update(version=25.), 'PROJECT_REQUIRED', False),
        (lambda data,row: row.update(form='formal'), 'RECORD_CHANGED', True),
        (lambda data,row: row.update(base_sha256='0'*64), 'SOURCE_CHANGED', True),
        (lambda data,row: row['part_keys'].reverse(), 'PHYSICAL_IDENTITY_CHANGED', True),
        (lambda data,row: row.update(mesh=[]), 'SCHEMA', False),
        (lambda data,row: row['screw_rows'][0].update(strip_id='left_mixed_u_strip_branch_max'),
         'SCREW_SEAT_REQUIRED', True),
        (lambda data,row: row.update(seam_v=198.), 'RECORD_CHANGED', False),
    ]:
        bad = deepcopy(saved)
        data,row = bad[KEY],bad[KEY][RECORD]
        mutate(data,row)
        if signed:
            resign(row)
        with pytest.raises(ValueError, match=error):
            write_project(good, dict(schema=PROJECT_SCHEMA, snapshot=bad))
        assert (good.read_bytes(), good.stat().st_mtime_ns) == before
        forged = tmp_path/'forged.p6fold'
        payload = json.loads(before[0])
        payload['snapshot'] = api.encode_project_value(bad)
        forged.write_text(json.dumps(payload), encoding='utf-8')
        with pytest.raises(ValueError, match=error):
            read_project(forged)


def test_existing_source_controller_loads_eleven_real_sheets_in_source_order(tmp_path):
    from phase6_project_controller import Phase6ProjectController
    from gui_modules.project_actions import _source_view_result

    base = _source()
    saved, check = _confirmed(base)
    path = write_project(tmp_path/'mixed-view.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=saved))
    controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
                                         schema=PROJECT_SCHEMA, route_wire_pull=True)
    committed, proposal, renders = controller.load_wire_pull_preview(path)
    result, dims = _source_view_result(None, committed)
    assert committed == saved and proposal.spec.thickness == 3.
    keys = tuple(key for key, _ in renders)
    assert keys[:4] == ('box_body', 'head', 'tail', 'lid') and len(keys) == 11
    assert keys == tuple(part.part_key for part in result.geometry.parts)
    assert dims == pytest.approx((640., 411., 223., 3.))
    assert result.diagnostics.warnings == ('WIRE_PULL_MIXED_U_STRIP_CHECK_ONLY',)
    assert len([joint for joint in result.geometry.joints if ':mixed-seat:' in joint.joint_id]) == 8
    for part in (*check.strips, *check.covers):
        actual = result.geometry.part(part.part_key)
        assert actual.render_data.material.equals_exact(part.render_data.material, 0.)
        assert actual.formed_world_triangles == part.world_triangles


def test_saved_mixed_priority_change_rebuilds_only_this_aperture_check(tmp_path):
    from ae_engine import WirePullBoxSpec
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2

    spec = WirePullBoxSpec(637, 411, 223, 3., left_return_material_mm=25.)
    marking = CircleFeature(2., FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(65., 100.), layer='MARKING')
    opening = api.set_wire_pull_left_opening(
        api.propose_wire_pull_holes(spec, manual=(('box_body', (marking,)),)),
        flat_bounds=(80., 125., 180., 265.))
    base = api.build_wire_pull_project_snapshot(spec, opening)
    v25, prior = _confirmed(base, priority='u', screw_rows=())
    path = write_project(tmp_path / 'prior.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=v25))
    old = path.read_bytes(), path.stat().st_mtime_ns
    opened = read_project(path)['snapshot']
    change = api.change_wire_pull_left_mixed_u_strip_project_check_priority
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        change(opened, expected_snapshot=base, priority='v')
    updated, preview = change(opened, expected_snapshot=opened, priority='v')
    assert preview.primary_axis == 'v' and prior.primary_axis == 'u'
    assert preview.opening_uv == prior.opening_uv == (80., 125., 180., 265.)
    assert preview.span_intervals_uv == ((125., 265.), (80., 105.), (155., 180.))
    assert all(a.world_triangles != b.world_triangles for a, b in zip(prior.strips, preview.strips, strict=True))
    assert len(preview.cover_seats) == 8 and all(x.area_mm2 > 0 for x in preview.cover_seats)
    assert len(preview.host_contacts) == 4 and len(preview.junction_contacts) == 2
    copy = write_project(tmp_path / 'alternate.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=updated))
    reopened = read_project(copy)['snapshot']
    replay = api.project_wire_pull_left_mixed_u_strip_project_check_view(reopened)
    assert replay.cover_seats == preview.cover_seats
    assert tuple(p.world_triangles for p in replay.strips) == tuple(p.world_triangles for p in preview.strips)
    assert api.withdraw_wire_pull_left_mixed_u_strip_project_check(reopened, expected_snapshot=reopened) == base
    with pytest.raises(ValueError, match='MIXED_U_STRIP_CHECK_ONLY'):
        api.inspect_wire_pull_saved_export(copy)
    with pytest.raises(ValueError, match='PRIORITY_INVALID'):
        change(opened, expected_snapshot=opened, priority='unknown')
    assert (path.read_bytes(), path.stat().st_mtime_ns) == old

    paired, _ = _confirmed(base, priority='u')
    with pytest.raises(ValueError, match='PAIRS_REQUIRE_WITHDRAWAL'):
        change(paired, expected_snapshot=paired, priority='v')
    assert paired[KEY][RECORD]['screw_rows']
    assert change(paired, expected_snapshot=paired, priority='u')[0] == paired
    with pytest.raises(ValueError, match='PROJECT_REQUIRED'):
        change(base, expected_snapshot=base, priority='v')


def test_saved_mixed_check_parent_fold_replays_same_source_and_blocks_formal_writer(tmp_path):
    import ezdxf
    from tests.test_issue3508_wire_pull_part_fold_inputs import _rows, _operator_rows

    base = _source()
    from phase6_project_file import PROJECT_SCHEMA
    base_file = write_project(tmp_path/'base.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=base))
    production = tmp_path/'existing'
    api.save_wire_pull_saved_project_dxf(base_file, production,
        expected_source_sha256=sha256(base_file.read_bytes()).hexdigest())
    old_files = {p.name:(p.read_bytes(), p.stat().st_mtime_ns) for p in production.glob('*.dxf')}
    assert len(old_files) == 4
    for p in production.glob('*.dxf'):
        doc = ezdxf.readfile(p)
        assert doc.units == 4 and not doc.audit().errors

    saved, prior = _confirmed(base)
    source = write_project(tmp_path/'prior.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=saved))
    old_source = source.read_bytes(), source.stat().st_mtime_ns
    snapshot = read_project(source)['snapshot']
    proposal, origin, bounds, _ = api.project_wire_pull_left_mixed_u_strip_workspace(snapshot)
    topology = api.resolve_standard_cabinet_topology(proposal.spec)
    rows = list(_operator_rows(_rows(topology, 'head', 'X'), proposal.spec.thickness))
    edit = api.edit_wire_pull_part_fold_source
    # The true original CHECK must not be rejected even for a validated no-op;
    # it must not be converted into a four-sheet ordinary project either.
    assert edit(snapshot, 'head', 'X', rows, opening_bounds=bounds) == snapshot
    changed_openings = list(bounds)
    changed_openings[2] = (*bounds[2][:1], bounds[2][1] + 1, *bounds[2][2:])
    with pytest.raises(ValueError, match='OPENINGS_CHANGED'):
        edit(snapshot, 'head', 'X', rows, opening_bounds=tuple(changed_openings))
    rows[0]['len'] = str(int(rows[0]['len']) + 3)
    updated = edit(snapshot, 'head', 'X', rows, opening_bounds=bounds)
    assert updated[KEY]['version'] == 25 and updated != snapshot
    assert (source.read_bytes(), source.stat().st_mtime_ns) == old_source
    after_proposal, result, new_bounds, _ = api.project_wire_pull_left_mixed_u_strip_workspace(updated)
    assert after_proposal.spec.head_left_material_mm == proposal.spec.head_left_material_mm + 3
    assert new_bounds == bounds and result.diagnostics.warnings == origin.diagnostics.warnings
    assert tuple(p.part_key for p in origin.geometry.parts) == tuple(p.part_key for p in result.geometry.parts)
    assert len(result.geometry.parts) == 11
    # The common manufacturing resolver deliberately rejects this CHECK;
    # the same saved owner's public workspace remains the sole view route.
    with pytest.raises(ValueError, match='MIXED_U_STRIP_CHECK_ONLY'):
        api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=updated))
    new = api.project_wire_pull_left_mixed_u_strip_project_check_view(updated)
    assert new.screw_pairs == prior.screw_pairs and new.cover_seats == prior.cover_seats
    assert new.host_contacts == prior.host_contacts and new.junction_contacts == prior.junction_contacts
    for a,b in zip((*prior.strips,*prior.covers), (*new.strips,*new.covers), strict=True):
        assert a.part_key == b.part_key and a.world_triangles == b.world_triangles
        assert a.render_data.material.equals_exact(b.render_data.material, 0.)
    assert result.geometry.part('head').formed_world_triangles != origin.geometry.part('head').formed_world_triangles
    final = write_project(tmp_path/'edited.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=updated))
    reopened = read_project(final)['snapshot']
    assert reopened == updated
    assert api.project_wire_pull_left_mixed_u_strip_workspace(reopened)[1].geometry == result.geometry
    for writer, target in [(api.save_wire_pull_saved_project_dxf, production),
                           (api.save_wire_pull_saved_project_composed_dxf, production/'never.dxf')]:
        with pytest.raises(ValueError, match='MIXED_U_STRIP_CHECK_ONLY'):
            writer(final, target, expected_source_sha256=sha256(final.read_bytes()).hexdigest(), overwrite=True)
    assert old_files == {p.name:(p.read_bytes(), p.stat().st_mtime_ns) for p in production.glob('*.dxf')}
    stale = deepcopy(snapshot)
    stale[KEY][RECORD]['base_sha256'] = '0'*64
    with pytest.raises(ValueError, match='RECORD_CHANGED|SOURCE_CHANGED'):
        edit(stale, 'head', 'X', rows, opening_bounds=bounds)
    with pytest.raises(ValueError, match='OPENINGS_CHANGED'):
        edit(snapshot, 'head', 'X', rows, opening_bounds=(None,)*len(bounds))
    assert (source.read_bytes(), source.stat().st_mtime_ns) == old_source


def test_saved_mixed_check_fold_callbacks_keep_same_committed_owner(tmp_path):
    _assert_saved_mixed_fold_callbacks(tmp_path, 25)


@pytest.mark.parametrize('version', (30, 32))
def test_saved_replacement_fold_callbacks_keep_same_committed_owner(tmp_path, version):
    _assert_saved_mixed_fold_callbacks(tmp_path, version)


def _assert_saved_mixed_fold_callbacks(tmp_path, version):
    """Real Tcl input callbacks + saved controller; native drawing is a separate test."""
    import tkinter as tk
    from types import SimpleNamespace
    from gui_modules.application.wire_pull_source_controls import WirePullSourceControls
    from phase6_project_controller import Phase6ProjectController
    from tests.test_issue3508_wire_pull_part_fold_inputs import _rows, _operator_rows

    if version in (11, 40):
        from tests.test_issue3509_left_shared_opening_strip_project import _shared_fold_source
        saved, _ = _shared_fold_source('u_check' if version == 11 else 'l_check')
        def workspace(source):
            return (*api.project_wire_pull_left_shared_opening_strip_workspace(source), None)
    elif version == 25:
        saved, _ = _confirmed(_source())
        workspace = api.project_wire_pull_left_mixed_u_strip_workspace
    else:
        from tests.test_issue3509_l_primary_main import _base
        from tests.test_issue3509_l_primary import _profile
        parent = _base()
        if version == 30:
            saved, _ = api.confirm_wire_pull_left_mixed_l_primary_check(
                parent, expected_snapshot=parent, identity=('box_body','left'), profile=_profile('left'))
            workspace = api.project_wire_pull_left_mixed_l_primary_workspace
        else:
            saved, _ = api.confirm_wire_pull_left_mixed_flat_primary_check(
                parent, expected_snapshot=parent, identity=('box_body','left'), seat_mm=50.)
            workspace = api.project_wire_pull_left_mixed_flat_primary_workspace
    path = write_project(tmp_path/'source.p6fold', dict(schema=PROJECT_SCHEMA, snapshot=saved))
    saved = read_project(path)['snapshot']
    old_bytes = path.read_bytes()
    ctl = WirePullSourceControls.__new__(WirePullSourceControls)
    ctl.controller = Phase6ProjectController(read_project=read_project, write_project=write_project,
        schema=PROJECT_SCHEMA, route_wire_pull=True)
    ctl.controller.load_wire_pull_preview(path)
    proposal, result, bounds, dimensions, *authored = workspace(saved)
    ctl.designer = SimpleNamespace(_phase6_3d_display_mode='single',
        _phase6_input_snapshot=deepcopy(saved), _phase6_committed_source_result=result,
        designer_workspace=SimpleNamespace(active_part='head'))
    ctl.host = SimpleNamespace(fold_designer_app=ctl.designer)
    ctl.designer._wire_pull_source_controls = ctl
    ctl._source_snapshot, ctl._source_epoch = deepcopy(saved), ctl.controller.project_load_epoch
    ctl._committed_proposal, ctl._committed_result = proposal, result
    ctl._source_opening_bounds, ctl._draft_removed = bounds, tuple(proposal.removed)
    ctl._dirty_fields, ctl._dirty, ctl._loading = set(), False, False
    for name in ('_preview','_flat_cover_fold_edit','_pending_part_fold_edit','_independent_pending',
                 '_independent_detached_pending','_right_strip_pending','_strip_pending','_corner_preview_active',
                 '_head_tail_check_pending','_head_tail_fastener_band_pending','_folded_pair_pending',
                 '_left_pair_pending','_head_fastener_manufacturing_pending','_hole_defaults_controls',
                 '_left_seal_pending'):
        setattr(ctl, name, None)
    interp = tk.Tcl()
    var = lambda value='': tk.StringVar(interp,value=value)
    ctl.status, ctl._assembly_face_mode = var(), var('opening')
    ctl.cover_enabled = tk.BooleanVar(interp,value=False)
    ctl.left_cover_enabled = tk.BooleanVar(interp,value=False)
    ctl.right_cover_enabled = tk.BooleanVar(interp,value=False)
    ctl.front_seal_enabled = tk.BooleanVar(interp,value=proposal.options.seal)
    for name,b in zip(('rear','right','left','head','tail'),bounds):
        setattr(ctl,name+'_opening_enabled',tk.BooleanVar(interp,value=b is not None))
        setattr(ctl,name+'_opening_fields',{str(i):var(x) for i,x in enumerate(b or ('',)*4)})
    ctl.strip_axis,ctl.mixed_strip_priority = var('混合'),var('自動')
    ctl.strip_fields={'seam':var('130'),'thickness':var('2')}
    ctl.mixed_strip_seam_v,ctl.mixed_strip_rows=var('195'),var('原配對來源')
    ctl.seam_edit_axis,ctl.seam_edit_value=var(),var()
    ctl.l_side,ctl.l_seat,ctl.l_leg=var(),var(),var()
    if version == 30:
        side, seat, leg = authored[0]
        ctl.l_side.set({'left':'左折','right':'右折'}[side])
        ctl.l_seat.set(str(seat))
        ctl.l_leg.set(str(leg))
    elif version == 32:
        ctl.l_side.set('平板')
        ctl.l_seat.set(str(authored[0]))
    ctl.strip_profile=var('既有 U 型')
    ctl.strip_profile_fields={'seat':var(),'leg':var()}
    ctl.strip_screw_fields=[{'u':var('117'), 'diameter':var('5.1')}] if version in (11,40) else []
    ctl._sync_dimension_fields=lambda spec:None
    ctl._bind_active_part_profiles=lambda *a:True
    ctl._refresh_fixed_group_list=lambda *a,**kw:None
    ctl._sync_assembly_cover_actions=lambda:None
    def display(current, resolved, **kw):
        ctl.designer._phase6_committed_source_result=resolved
    def restore(snapshot):
        ctl._source_snapshot=deepcopy(snapshot)
        ctl._preview=ctl._flat_cover_fold_edit=ctl._pending_part_fold_edit=None
        ctl._dirty=False
        ctl._dirty_fields.clear()
        ctl._committed_proposal,_,ctl._source_opening_bounds,_,*_=workspace(snapshot)
        # Real restore binds the exact object already installed by the caller.
        ctl._committed_result=ctl.designer._phase6_committed_source_result
    ctl._display,ctl.restore=display,restore
    states={}
    for name in ('preview_button','confirm_button','cancel_button'):
        setattr(ctl,name,SimpleNamespace(state=lambda value,key=name:states.__setitem__(key,value)))
    ctl._sync_flat_cover_fold_buttons()
    assert len(states)==3 and all(x==('!disabled',) for x in states.values())
    ctl.designer._phase6_3d_display_mode='assembly'
    ctl._sync_flat_cover_fold_buttons()
    assert all(x==('disabled',) for x in states.values())
    ctl.designer._phase6_3d_display_mode='single'
    rows=list(_operator_rows(_rows(api.resolve_standard_cabinet_topology(proposal.spec),'head','X'), proposal.spec.thickness))
    fields=[{k:var(v) for k,v in row.items()} for row in rows]
    fields[0]['len'].set(str(int(rows[0]['len'])+3))
    def stage():
        ctl.stage_part_fold_inputs('X',fields)
        assert ctl._pending_part_fold_edit is not None, ctl.status.get()
        assert ctl.preview_part_fold_inputs(), ctl.status.get()
        assert ctl.controller.committed_snapshot()==saved
        assert ctl._preview[1][KEY]['version']==version and len(ctl._preview[2].geometry.parts)==(7 if version in (11,40) else 11)
    stage()
    changed = ctl.strip_screw_fields[0]['u'] if version in (11,40) else ctl.mixed_strip_priority
    prior = changed.get()
    changed.set('118' if version in (11,40) else 'V')
    assert not ctl.confirm() and ctl.controller.committed_snapshot()==saved
    changed.set(prior)
    assert ctl.cancel() and path.read_bytes()==old_bytes
    stage()
    path.write_bytes(old_bytes+b'\n')
    try:
        assert not ctl.confirm() and ctl.controller.committed_snapshot()==saved
    finally:
        path.write_bytes(old_bytes)
    assert ctl.cancel()
    stage()
    candidate=ctl._preview[1]
    assert ctl.confirm(),ctl.status.get()
    assert ctl.controller.committed_snapshot()==candidate
    final=write_project(tmp_path/'edited-source.p6fold',dict(schema=PROJECT_SCHEMA,snapshot=candidate))
    assert read_project(final)['snapshot']==candidate and path.read_bytes()==old_bytes
