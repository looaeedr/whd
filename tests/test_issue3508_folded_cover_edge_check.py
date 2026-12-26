from copy import deepcopy
from dataclasses import replace
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.contracts import FoldProfileSegment
from ae_engine.assembly_joint import AssemblyJoint,AssemblyJointRelation,AssemblyJointSource
from ae_engine.assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from tests.test_issue3508_wire_pull_part_fold_inputs import _source


def test_detached_left_real_edge_contact_and_wrong_edges():
    source=_source();before=deepcopy(source)
    joint=AssemblyJoint('check-cover-left','check-cover','box_body','inner','left',
        AssemblyJointRelation.OVERLAY,source=AssemblyJointSource.USER_ADDED,direction='-X')
    profile=(FoldProfileSegment(20,-90,phase6_key='fold'),FoldProfileSegment(180,None,core='core',phase6_key='core'))
    args=dict(host_identity=('box_body','left'),host_edge='u_min',fold_axis='X',profile=profile,span=100,thickness=4,joint=joint)
    result=api.resolve_wire_pull_left_u_min_folded_cover_check(source,**args)
    assert not result.manufacturing_verified
    assert result.edge_world==((-318.5,-205.5,105.5),(-318.5,-105.5,105.5))
    assert result.fold_tangent_world==(0,1,0)
    assert result.contact_area_mm2==pytest.approx(18000)
    for actual,expected in zip(result.cover_bounds,((-338.5,-318.5),(-205.5,-105.5),(-74.5,105.5))):
        assert actual==pytest.approx(expected)
    assert diagnose_world_mesh_triangle_edge_incidence(result.cover_triangles).edges_manifold_closed
    for patch,code in [({'host_edge':'v_max'},'EDGE_UNSUPPORTED'),({'fold_axis':'Y'},'AXIS_UNSUPPORTED'),
        ({'host_identity':('box_body','right')},'HOST_UNSUPPORTED'),
        ({'joint':replace(joint,target_region='right')},'JOINT_INVALID'),
        ({'span':500},'EDGE_SUPPORT_INSUFFICIENT'),
        ({'profile':(replace(profile[0],angle=90),profile[1])},'PROFILE_UNSUPPORTED')]:
        with pytest.raises(ValueError,match=code):
            api.resolve_wire_pull_left_u_min_folded_cover_check(source,**(args|patch))
    assert source==before


def test_edge_incidence_batches_cross_without_changing_duplicate_key_rejection(monkeypatch):
    import numpy as np

    source = _source()
    joint = AssemblyJoint('check-cover-left', 'check-cover', 'box_body', 'inner', 'left',
        AssemblyJointRelation.OVERLAY, source=AssemblyJointSource.USER_ADDED, direction='-X')
    profile = (FoldProfileSegment(20, -90, phase6_key='fold'),
               FoldProfileSegment(180, None, core='core', phase6_key='core'))
    result = api.resolve_wire_pull_left_u_min_folded_cover_check(
        source, host_identity=('box_body', 'left'), host_edge='u_min',
        fold_axis='X', profile=profile, span=100, thickness=4, joint=joint)
    closed = tuple(result.cover_triangles)
    assert diagnose_world_mesh_triangle_edge_incidence(closed).edges_manifold_closed
    first = closed[0]
    duplicate_key = (first[0], first[0], first[2])
    real_cross = np.cross
    call_shapes = []

    def measured_cross(a, b, *args, **kwargs):
        call_shapes.append((np.shape(a), np.shape(b)))
        return real_cross(a, b, *args, **kwargs)

    monkeypatch.setattr(np, "cross", measured_cross)
    diagnostic = diagnose_world_mesh_triangle_edge_incidence(closed + (duplicate_key,))
    assert diagnostic.triangle_count == len(closed) + 1
    assert diagnostic.degenerate_triangle_count == 1
    assert diagnostic.boundary_edge_count == 0
    assert diagnostic.nonmanifold_edge_count == 0
    assert diagnostic.nonmanifold_vertex_count == 0
    assert not diagnostic.edges_manifold_closed
    assert call_shapes == [((len(closed), 3), (len(closed), 3))]
