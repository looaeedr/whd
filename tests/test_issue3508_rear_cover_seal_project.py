"""Saved single-rear seal source and the existing formal writer boundary."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest
from ae_engine import ManufacturingResolveRequest, manufacturing_api as api
from ae_engine.assembly_geometry_primitives import triangle_bounds
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_rear_fixed_pairs_project_persistence import (
    FIXTURE, IDENTITY, V3_FIXTURE, _controller,
)


def test_confirmed_rear_seal_check_preserves_exact_selected_diagonal():
    from ae_engine.cabinet_types.wire_pull_project import _restore_project

    path = Path(__file__).parent / 'fixtures' / 'issue3508_wire_pull_rear_fixed_pairs_v3.p6fold'
    original = path.read_bytes()
    assert sha256(original).hexdigest() == 'b276bd4803635e5a676fe221d2ea97aa4a98521668960abbbe8d4551723228c9'
    snapshot = read_project(path)['snapshot']
    _, _, before, fixed = _restore_project(snapshot, return_fixed_holes=True)
    check = api.propose_wire_pull_rear_flat_cover_seal_check
    args = dict(expected_snapshot=snapshot, identity=('box_body', 'rear'),
                rail_direction='horizontal', rail_offset_mm=16)
    result = check(snapshot, opposite_diagonal=True, **args)
    assert result.warnings == ('WIRE_PULL_REAR_SEAL_CHECK_ONLY',)
    assert result.fixed_member_ids == tuple((m.group_id, m.part_key, m.face_id) for m in fixed.members)
    assert len(result.fixed_member_ids) == 8
    assert len(result.members) == 4
    assert [m.world[:2] for m in result.members] == [(-219., -130.)]*2 + [(114.5, 104.5)]*2
    assert [m.feature.diameter for m in result.members] == [13.,16.,13.,16.]
    assert result.geometry.joints == before.joints
    assert triangle_bounds(tuple(t for p in result.geometry.parts for t in p.formed_world_triangles)) == (
        triangle_bounds(tuple(t for p in before.parts for t in p.formed_world_triangles))
    )
    for key in ('box_body', 'rear_flat_cover'):
        old = before.part(key).render_data
        new = result.geometry.part(key).render_data
        assert len(new.material.interiors) == len(old.material.interiors)+2
        assert all(primitive in new.scene.primitives for primitive in old.scene.primitives)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_MATERIAL_OR_MARKING_CONFLICT'):
        check(snapshot, opposite_diagonal=False, **args)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_SOURCE_CHANGED'):
        check(snapshot, opposite_diagonal=True, **dict(args, expected_snapshot={}))
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_FACE_REQUIRED'):
        check(snapshot, opposite_diagonal=True, **dict(args, identity=('box_body','left')))
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_RAIL_OFFSET_INVALID'):
        check(snapshot, opposite_diagonal=True, **dict(args, rail_offset_mm=0))
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_DIRECTION_OR_DIAGONAL_INVALID'):
        check(snapshot, opposite_diagonal=None, **args)
    v2 = read_project(FIXTURE)['snapshot']
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_SINGLE_CONFIRMED_REAR_REQUIRED'):
        check(v2, opposite_diagonal=True, **dict(args, expected_snapshot=v2))
    vertical = check(snapshot, opposite_diagonal=False,
                     **dict(args, rail_direction='vertical', rail_offset_mm=100))
    assert [m.world[:2] for m in vertical.members] == [(-235., 4.5)]*2 + [(130.5, -30.)]*2
    assert path.read_bytes() == original
    assert api.inspect_wire_pull_saved_export(path).manufacturing_blocker is None


def test_rear_seal_check_rejects_forged_saved_joint_and_contact_overlap(tmp_path, monkeypatch):
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    from ae_engine.cabinet_types import wire_pull_rear_seal_check as seal

    saved = tmp_path / 'confirmed.p6fold'
    original = V3_FIXTURE.read_bytes()
    saved.write_bytes(original)
    snapshot = read_project(saved)['snapshot']
    check = api.propose_wire_pull_rear_flat_cover_seal_check
    request = dict(expected_snapshot=snapshot, identity=IDENTITY,
                   rail_direction='horizontal', rail_offset_mm=16, opposite_diagonal=True)

    forged = deepcopy(snapshot)
    forged['wire_pull_standard']['rear_fixed_holes']['joint_id'] = 'left_flat_cover:left'
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_FIXED_HOLES_SOURCE_INVALID'):
        check(forged, **dict(request, expected_snapshot=forged))

    def write(destination):
        paths = api.save_wire_pull_saved_project_dxf(
            saved, destination, expected_source_sha256=sha256(original).hexdigest())
        return {key: Path(p) for key, p in paths.items()}

    def entity_signatures(paths):
        result = {}
        for key, p in paths.items():
            document = ezdxf.readfile(p)
            assert document.units == 4 and not document.audit().errors
            result[key] = sorted(
                repr([(tag.code, tag.value) for tag in TagCollector.dxftags(entity)
                      if tag.code not in (5, 330)])
                for entity in document.modelspace()
            )
        return result

    old = write(tmp_path / 'before')
    old_signatures = entity_signatures(old)
    old_state = {key:(sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for key,p in old.items()}
    # Inject only placement outputs: each center is legal on the true saved
    # material, but one millimetre apart. This exercises the actual common
    # footprints and final manifold guard, not a claim that the real rails
    # can put both options in the same place.
    with monkeypatch.context() as m:
        m.setattr(seal, '_rail_points', lambda *args: ((-219.,-130.),(-218.,-130.)))
        with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_GROUPS_OVERLAP'):
            check(snapshot, **request)
    result = check(snapshot, **request)
    assert len(result.members) == 4 and saved.read_bytes() == original
    assert entity_signatures(write(tmp_path / 'after')) == old_signatures
    assert old_state == {key:(sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for key,p in old.items()}


def test_confirmed_rear_optional_seal_persists_exports_and_withdraws(tmp_path):
    original_bytes = V3_FIXTURE.read_bytes()
    controller = _controller()
    original, _, original_renders = controller.load_wire_pull_preview(V3_FIXTURE)
    configure = api.configure_wire_pull_rear_flat_cover_seal_pairs
    recipe = dict(expected_snapshot=original, identity=IDENTITY, rail_direction='horizontal',
                  rail_offset_mm=16, opposite_diagonal=True)
    candidate = configure(original, **recipe)
    raw = candidate['wire_pull_standard']
    assert raw['version'] == 15
    assert raw['rear_fixed_holes'] == original['wire_pull_standard']['rear_fixed_holes']
    assert raw['identity']['holes'] == original['wire_pull_standard']['identity']['holes']
    assert len(raw['identity']['holes']) == 24
    assert controller.committed_snapshot() == original
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_SOURCE_CHANGED'):
        configure(original, **dict(recipe, expected_snapshot={}))
    with pytest.raises(ValueError):
        configure(original, **dict(recipe, opposite_diagonal=False))

    path = write_project(tmp_path / 'rear-sealed.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': candidate})
    restored, _, renders = _controller().load_wire_pull_preview(path)
    assert restored == candidate
    base = dict(original_renders)
    sealed = dict(renders)
    for key in ('box_body', 'rear_flat_cover'):
        assert sealed[key].material.area < base[key].material.area
        assert sealed[key].fold_guides == base[key].fold_guides
    for key in ('head', 'tail', 'lid'):
        assert sealed[key] == base[key]
    result = api.resolve_manufacturing_request(ManufacturingResolveRequest(input_snapshot=restored))
    assert not result.diagnostics.warnings
    assert sealed == {part.part_key: part.render_data for part in result.geometry.parts}
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_PROJECT_EDIT_REQUIRED'):
        api.edit_wire_pull_rear_flat_cover_source(restored, enabled=False)
    verified = api.inspect_wire_pull_saved_export(path, expected_snapshot=candidate)
    assert verified.manufacturing_blocker is None
    truth = api.inspect_wire_pull_saved_export(V3_FIXTURE)
    baseline = api.save_wire_pull_saved_project_dxf(V3_FIXTURE, tmp_path/'baseline',
        expected_source_sha256=truth.source_sha256)
    output = tmp_path/'sealed'
    paths = api.save_wire_pull_saved_project_dxf(path, output,
        expected_source_sha256=verified.source_sha256)
    _assert_only_rear_seals_added(paths, baseline)
    old = {k:(sha256(Path(p).read_bytes()).hexdigest(),Path(p).stat().st_mtime_ns) for k,p in paths.items()}
    saved_bytes = path.read_bytes()
    path.write_bytes(saved_bytes+b'\n')
    with pytest.raises(ValueError, match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_dxf(path, output, overwrite=True,
            expected_source_sha256=verified.source_sha256)
    path.write_bytes(saved_bytes)
    assert old == {k:(sha256(Path(p).read_bytes()).hexdigest(),Path(p).stat().st_mtime_ns) for k,p in paths.items()}
    disabled = configure(restored, expected_snapshot=restored, identity=IDENTITY, enabled=False)
    assert disabled['wire_pull_standard']['rear_flat_cover_seal_check']['enabled'] is False
    assert disabled['wire_pull_standard']['rear_flat_cover_seal_check']['rail_offset_mm'] == 16
    off = write_project(tmp_path/'disabled.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':disabled})
    snapshot, _, disabled_render = _controller().load_wire_pull_preview(off)
    assert snapshot == disabled and dict(disabled_render) == dict(original_renders)
    assert api.inspect_wire_pull_saved_export(off, expected_snapshot=disabled).manufacturing_blocker is None

    altered = deepcopy(candidate)
    altered['wire_pull_standard']['rear_flat_cover_seal_check']['rail_offset_mm'] = 17
    good_bytes = path.read_bytes()
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_SOURCE_CHANGED'):
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': altered})
    assert path.read_bytes() == good_bytes
    reverted = api.withdraw_wire_pull_rear_flat_cover_seal_pairs(restored, expected_snapshot=restored)
    assert reverted == original
    after = write_project(tmp_path / 'rear-unsealed.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': reverted})
    assert _controller().load_wire_pull_preview(after)[0] == original
    assert api.inspect_wire_pull_saved_export(after, expected_snapshot=original).manufacturing_blocker is None
    assert V3_FIXTURE.read_bytes() == original_bytes



def _assert_only_rear_seals_added(paths, baseline):
    from collections import Counter
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector

    assert tuple(paths) == tuple(baseline)
    for key, path in paths.items():
        old, new = (ezdxf.readfile(p) for p in (baseline[key],path))
        assert old.units == new.units == 4
        assert not old.audit().errors and not new.audit().errors

        def signatures(doc):
            return Counter((e.dxftype(), e.dxf.layer,
                tuple((t.code, repr(t.value)) for t in TagCollector.dxftags(e) if t.code not in (5,330)))
                for e in doc.modelspace())

        before, after = signatures(old), signatures(new)
        assert not before-after, key
        added = after-before
        radius = {'box_body':6.5, 'rear_flat_cover':8.}.get(key)
        assert sum(added.values()) == (2 if radius is not None else 0), (key,added)
        assert all(shape == 'CIRCLE' and layer == 'CUTTING' and (40,repr(radius)) in tags
                   for shape,layer,tags in added), (key,added)



def test_rear_seal_disable_reuses_same_call_validated_recipe(tmp_path, monkeypatch):
    from ae_engine.cabinet_types import wire_pull_rear_seal_project as owner
    from ae_engine.cabinet_types import wire_pull_rear_seal_check as check
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest

    original = read_project(V3_FIXTURE)['snapshot']
    configure = api.configure_wire_pull_rear_flat_cover_seal_pairs
    enabled = configure(original, expected_snapshot=original, identity=IDENTITY,
                        rail_direction='horizontal', rail_offset_mm=16,
                        opposite_diagonal=True)
    source = write_project(tmp_path / 'enabled.p6fold',
                           {'schema': PROJECT_SCHEMA, 'snapshot': enabled})
    current = read_project(source)['snapshot']
    assert current == enabled
    original_bytes = source.read_bytes()
    calls = {'solve': 0, 'restore_v3': 0, 'physical_cut': 0}

    def counted(label, function):
        def call(*args, **kwargs):
            calls[label] += 1
            return function(*args, **kwargs)
        return call

    with monkeypatch.context() as patch:
        patch.setattr(owner, '_solve', counted('solve', owner._solve))
        patch.setattr(check, '_restore_project', counted('restore_v3', check._restore_project))
        patch.setattr(check, 'resolve', counted('physical_cut', check.resolve))
        disabled = configure(current, expected_snapshot=current, identity=IDENTITY,
                             enabled=False)
    assert calls == {'solve': 1, 'restore_v3': 1, 'physical_cut': 1}
    saved = disabled['wire_pull_standard']['rear_flat_cover_seal_check']
    assert saved['enabled'] is False and saved['rail_offset_mm'] == 16
    assert saved['base_sha256'] == _digest(original)
    assert {key: value for key, value in saved.items() if key != 'record_sha256'} == {
        **{key: value for key, value in current['wire_pull_standard']['rear_flat_cover_seal_check'].items()
           if key != 'record_sha256'}, 'enabled': False,
    }
    off = write_project(tmp_path / 'disabled.p6fold',
                        {'schema': PROJECT_SCHEMA, 'snapshot': disabled})
    assert read_project(off)['snapshot'] == disabled
    assert source.read_bytes() == original_bytes
    # The retained recipe must still pass full source and physical replay.
    bad = deepcopy(current)
    row = bad['wire_pull_standard']['rear_flat_cover_seal_check']
    row['opposite_diagonal'] = False
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_SOURCE_CHANGED'):
        configure(bad, expected_snapshot=bad, identity=IDENTITY, enabled=False)
    row['record_sha256'] = _digest({key: value for key, value in row.items()
                                    if key != 'record_sha256'})
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_MATERIAL_OR_MARKING_CONFLICT'):
        configure(bad, expected_snapshot=bad, identity=IDENTITY, enabled=False)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_SOURCE_CHANGED'):
        configure(current, expected_snapshot={}, identity=IDENTITY, enabled=False)
    assert source.read_bytes() == original_bytes


def test_rear_seal_blank_uses_saved_hole_default_not_factory_value(tmp_path):
    """PR-38/39: blank rear rail offset uses the confirmed project default."""
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector

    source_bytes = V3_FIXTURE.read_bytes()
    source = read_project(V3_FIXTURE)['snapshot']
    defaults = dict(source['wire_pull_standard']['options']['defaults'], seal_offset=110.)
    _, edited = api.propose_wire_pull_hole_defaults(
        source, expected_snapshot=source, defaults=defaults)
    v3_path = write_project(tmp_path/'v3-default110.p6fold',
                           {'schema':PROJECT_SCHEMA, 'snapshot':edited})
    edited = read_project(v3_path)['snapshot']
    args = dict(expected_snapshot=edited, identity=IDENTITY,
                rail_direction='vertical', opposite_diagonal=False)
    configure = api.configure_wire_pull_rear_flat_cover_seal_pairs
    implicit = configure(edited, **args)
    explicit = configure(edited, rail_offset_mm=110., **args)
    different = configure(edited, rail_offset_mm=100., **args)
    assert implicit == explicit
    assert implicit != different
    assert implicit['wire_pull_standard']['rear_flat_cover_seal_check']['rail_offset_mm'] == 110.
    assert different['wire_pull_standard']['rear_flat_cover_seal_check']['rail_offset_mm'] == 100.
    assert implicit['wire_pull_standard']['rear_fixed_holes'] == edited['wire_pull_standard']['rear_fixed_holes']

    def export(label, snapshot):
        path = write_project(tmp_path/(label+'.p6fold'),
                             {'schema':PROJECT_SCHEMA, 'snapshot':snapshot})
        assert read_project(path)['snapshot'] == snapshot
        info = api.inspect_wire_pull_saved_export(path, expected_snapshot=snapshot)
        assert info.manufacturing_blocker is None
        result = {}
        for key, output in api.save_wire_pull_saved_project_dxf(
                path, tmp_path/label, expected_source_sha256=info.source_sha256).items():
            doc = ezdxf.readfile(output)
            assert doc.units == 4 and not doc.audit().errors
            result[key] = sorted(repr([(t.code,t.value) for t in TagCollector.dxftags(e)
                                      if t.code not in (5,330)]) for e in doc.modelspace())
        return result

    blank_dxf = export('blank', implicit)
    explicit_dxf = export('explicit', explicit)
    different_dxf = export('override', different)
    assert blank_dxf == explicit_dxf
    assert {k for k in blank_dxf if blank_dxf[k] != different_dxf[k]} == {'box_body','rear_flat_cover'}
    off = configure(implicit, expected_snapshot=implicit, identity=IDENTITY, enabled=False)
    assert off['wire_pull_standard']['rear_flat_cover_seal_check']['rail_offset_mm'] == 110.
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_SOURCE_CHANGED'):
        configure(edited, **dict(args, expected_snapshot=source))
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_RAIL_OFFSET_INVALID'):
        configure(edited, rail_offset_mm=0, **args)
    assert V3_FIXTURE.read_bytes() == source_bytes


def test_saved_v15_hole_defaults_replay_enabled_and_disabled_rear_seal(tmp_path):
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector

    original_bytes = V3_FIXTURE.read_bytes()
    v3 = read_project(V3_FIXTURE)['snapshot']
    configure = api.configure_wire_pull_rear_flat_cover_seal_pairs
    enabled = configure(v3, expected_snapshot=v3, identity=IDENTITY,
                        rail_direction='horizontal', rail_offset_mm=16, opposite_diagonal=True)
    disabled = configure(enabled, expected_snapshot=enabled, identity=IDENTITY, enabled=False)
    defaults = dict(v3['wire_pull_standard']['options']['defaults'], anchor_near=110.)
    faces = (('lid','outer'),)
    expected_proposal, expected_v3 = api.propose_wire_pull_hole_defaults(
        v3, expected_snapshot=v3, defaults=defaults, anchor_faces=faces)
    expected_on = configure(expected_v3, expected_snapshot=expected_v3, identity=IDENTITY,
                            rail_direction='horizontal', rail_offset_mm=16, opposite_diagonal=True)
    expected_off = configure(expected_on, expected_snapshot=expected_on, identity=IDENTITY, enabled=False)

    def export(label, snapshot):
        path = write_project(tmp_path/(label+'.p6fold'), {'schema':PROJECT_SCHEMA,'snapshot':snapshot})
        assert read_project(path)['snapshot'] == snapshot
        info = api.inspect_wire_pull_saved_export(path, expected_snapshot=snapshot)
        assert info.manufacturing_blocker is None
        result = {}
        for key, p in api.save_wire_pull_saved_project_dxf(
                path, tmp_path/label, expected_source_sha256=info.source_sha256).items():
            doc = ezdxf.readfile(p)
            assert doc.units == 4 and not doc.audit().errors
            result[key] = sorted(repr([(t.code,t.value) for t in TagCollector.dxftags(e)
                                      if t.code not in (5,330)]) for e in doc.modelspace())
        return result

    for flag, old, expected in ((True,enabled,expected_on),(False,disabled,expected_off)):
        proposal, candidate = api.propose_wire_pull_hole_defaults(
            old, expected_snapshot=old, defaults=defaults, anchor_faces=faces)
        assert candidate == expected and proposal == expected_proposal
        row = candidate['wire_pull_standard']
        assert row['version'] == 15
        assert row['rear_flat_cover_seal_check']['enabled'] is flag
        for field in ('rail_direction','rail_offset_mm','opposite_diagonal'):
            assert row['rear_flat_cover_seal_check'][field] == old['wire_pull_standard']['rear_flat_cover_seal_check'][field]
        for field in ('spec','manual','overrides','additions','removed','sizes','rear_flat_cover','rear_fixed_holes'):
            assert row[field] == old['wire_pull_standard'][field]
        anchors = tuple(m for m in proposal.members if m.kind=='anchor')
        assert len(anchors) == 4 and {(m.part_key,m.face_id) for m in anchors} == {('lid','outer')}
        assert api.restore_wire_pull_project_snapshot(candidate)[0] == proposal
        before, after = export(f'old-{flag}',old), export(f'new-{flag}',candidate)
        assert {k for k in before if before[k] != after[k]} == {'box_body','lid'}
    stale = deepcopy(enabled)
    stale['wire_pull_standard']['rear_flat_cover_seal_check']['rail_offset_mm'] = 17
    with pytest.raises(ValueError, match='WIRE_PULL_PROJECT_SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(enabled, expected_snapshot=stale, defaults=defaults)
    with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(stale, expected_snapshot=stale, defaults=defaults)
    # This otherwise legal v3 automatic anchor lands exactly on the retained
    # first seal center. A saved disabled recipe is not an excuse to discard it.
    conflicting = dict(defaults, anchor_break=500., anchor_near=75.5, anchor_far=99.5)
    valid_v3, _ = api.propose_wire_pull_hole_defaults(
        v3, expected_snapshot=v3, defaults=conflicting)
    assert any(m.kind == 'anchor' and m.world[:2] == (-219.,-130.) for m in valid_v3.members)
    for old in (enabled, disabled):
        with pytest.raises(ValueError, match='WIRE_PULL_REAR_SEAL_MATERIAL_OR_MARKING_CONFLICT'):
            api.propose_wire_pull_hole_defaults(old, expected_snapshot=old, defaults=conflicting)
    assert V3_FIXTURE.read_bytes() == original_bytes
