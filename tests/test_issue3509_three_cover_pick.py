from copy import deepcopy
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_holes import _world
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_wire_pull_split_openings import _source, THREE_OPENINGS, THREE_COVERS


def test_saved_three_cover_pick_and_stale_scene(tmp_path):
    spec, proposal, _, _ = _source()
    proposal = api.set_wire_pull_left_split_openings(proposal, openings=THREE_OPENINGS)
    base = api.build_wire_pull_project_snapshot(spec, proposal)
    saved = api.confirm_wire_pull_three_independent_covers_check_source(base, expected_snapshot=base, identity=('box_body','left'), placements=THREE_COVERS)
    path = write_project(tmp_path/'three.p6fold', {'schema':PROJECT_SCHEMA, 'snapshot':saved})
    opened = read_project(path)['snapshot']
    geometry = api.project_wire_pull_three_independent_covers_check(opened).geometry
    pick = api.pick_wire_pull_three_independent_cover_face
    def ray(u,v):
        face = next(f for f in geometry.part('box_body').mounting_faces if f.face_id == 'left')
        p = _world(face,u,v)
        return (-1000.,p[1],p[2])
    direction = (1.,0.,0.)
    for key,bounds,_ in THREE_COVERS:
        u0,v0,u1,v1 = bounds
        assert pick(opened, geometry, ray((u0+u1)/2,(v0+v1)/2), direction) == ('left_independent_cover',key)
    assert pick(opened, geometry, ray(125,250), direction) == ('box_body','left')
    remaining = api.withdraw_wire_pull_three_independent_cover_check_source(opened,expected_snapshot=opened,opening_id='slice-c')
    path = write_project(tmp_path/'two.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':remaining})
    remaining = read_project(path)['snapshot']
    new_geometry = api.project_wire_pull_three_independent_covers_check(remaining).geometry
    assert pick(remaining,new_geometry,ray(60,365),direction) is None
    with pytest.raises(ValueError,match='VIEW_SOURCE_CHANGED'):
        pick(remaining,geometry,ray(60,365),direction)
    changed = deepcopy(remaining)
    changed['wire_pull_standard']['left_three_independent_cover_check']['opening_ids'][0]='wrong'
    with pytest.raises(ValueError):
        pick(changed,new_geometry,ray(60,295),direction)
