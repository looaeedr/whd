"""Scoped detached preview for a selected right seal on two installed covers."""
from copy import deepcopy
from functools import cache

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
from ae_engine.sheetmetal_geometry import Vec2
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3508_right_cover_seal_pairs import _right_source


def _build_both(manual=()):
    return api.edit_wire_pull_left_flat_cover_source(
        _right_source(manual=manual), enabled=True, cover_thickness_mm=3,
    )


@cache
def _plain_opposed_source():
    return _build_both()


def _both(manual=()):
    # Reuse setup, not mutable per-test state. Marked specimens build afresh.
    return _build_both(manual) if manual else deepcopy(_plain_opposed_source())


@cache
def _default_opposed_check_source():
    base = _both()
    return api.configure_wire_pull_opposed_right_seal_check(
        base, expected_snapshot=base, identity=('box_body', 'right'),
        enabled=True, rail_offset_mm=105., opposite_diagonal=True,
    )


def _checked_both():
    return deepcopy(_default_opposed_check_source())


def test_opposed_right_seal_replays_stock_without_cutting_left(tmp_path):
    source = _both()
    path = write_project(tmp_path/'opposed.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':source})
    saved = read_project(path)['snapshot']
    raw = path.read_bytes(), path.stat().st_mtime_ns
    receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=saved)
    args = dict(expected_snapshot=saved, identity=('box_body','right'),
                rail_offset_mm=105., opposite_diagonal=True)
    with pytest.raises(ValueError, match='SINGLE_RIGHT_COVER_REQUIRED'):
        api.preview_wire_pull_right_cover_default_seal_pairs(saved, **args)
    before = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=saved)).geometry
    preview = api.preview_wire_pull_opposed_right_cover_default_seal_pairs(saved, **args)
    after = preview.check.geometry
    assert preview.check.warnings == ('WIRE_PULL_OPPOSED_RIGHT_SEAL_CHECK_ONLY',)
    assert len(preview.check.pairs) == 2
    assert tuple(part.part_key for part in after.parts) == receipt.part_keys
    assert after.joints == before.joints
    for part in ('head','tail','lid','left_flat_cover'):
        assert after.part(part) == before.part(part)
    for pair in preview.check.pairs:
        assert (pair.host_feature.diameter,pair.cover_feature.diameter) == (13.,16.)
        assert pair.host_world[1:] == pair.cover_world[1:]
        assert pair.cover_world[0]-pair.host_world[0] == 4.
    for key in ('box_body','right_flat_cover'):
        part = after.part(key)
        assert diagnose_world_mesh_triangle_edge_incidence(part.formed_world_triangles).edges_manifold_closed
        original = before.part(key).render_data
        assert len(part.render_data.material.interiors) == len(original.material.interiors)+2
        assert all(primitive in part.render_data.scene.primitives for primitive in original.scene.primitives)
    with pytest.raises(ValueError, match='FACE_REQUIRED'):
        api.preview_wire_pull_opposed_right_cover_default_seal_pairs(saved, **(args|{'identity':('box_body','left')}))
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.preview_wire_pull_opposed_right_cover_default_seal_pairs(saved, **(args|{'expected_snapshot':{}}))
    with pytest.raises(ValueError):
        api.preview_wire_pull_opposed_right_cover_default_seal_pairs(
            _right_source(), **(args|{'expected_snapshot':_right_source()}))
    attacked = deepcopy(saved)
    attacked['wire_pull_standard']['left_flat_cover']['host_face'] = 'right'
    with pytest.raises(ValueError, match='PROJECT_OWNER_INVALID'):
        api.preview_wire_pull_opposed_right_cover_default_seal_pairs(attacked, **(args|{'expected_snapshot':attacked}))
    assert (path.read_bytes(),path.stat().st_mtime_ns) == raw
    assert api.inspect_wire_pull_saved_export(path, expected_snapshot=saved) == receipt


def test_opposed_right_seal_rejects_existing_ink_and_opening():
    plain = _both()
    args = dict(expected_snapshot=plain, identity=('box_body','right'), rail_offset_mm=105., opposite_diagonal=True)
    row = api.preview_wire_pull_opposed_right_cover_default_seal_pairs(plain, **args).positions[0]
    mark = CircleFeature(4., FeatureAnchor.ABSOLUTE_FINISHED_FACE,
                         Vec2(*row[1:]), layer='MARKING')
    source = _both((('box_body',(mark,)),))
    with pytest.raises(ValueError, match='MATERIAL_OR_MARKING_CONFLICT'):
        api.preview_wire_pull_opposed_right_cover_default_seal_pairs(source, **(args|{'expected_snapshot':source}))
    with pytest.raises(ValueError, match='MATERIAL_OR_MARKING_CONFLICT'):
        api.preview_wire_pull_opposed_right_cover_seal_pairs(
            plain, expected_snapshot=plain, identity=('box_body','right'), positions=(('in-opening',930.,155.),))
