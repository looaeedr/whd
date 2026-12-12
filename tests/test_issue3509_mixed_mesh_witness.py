"""Geometry witness ignores coplanar diagonals, retains real solid changes."""
from ae_engine.cabinet_types.wire_pull_mixed_strip_manufacturing_project import _mesh_witness
import pytest


def _cube(flip=False, lifted=False):
    v=[(0.,0.,0.),(1.,0.,0.),(1.,1.,0.),(0.,1.,0.),
       (0.,0.,1.),(1.,0.,1.),(1.,1.,1.01 if lifted else 1.),(0.,1.,1.)]
    faces=((0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7))
    triangles=[]
    for i,(a,b,c,d) in enumerate(faces):
        if i==1 and flip:
            triangles.extend(((v[a],v[b],v[d]),(v[b],v[c],v[d])))
        else:
            triangles.extend(((v[a],v[b],v[c]),(v[a],v[c],v[d])))
    return tuple(triangles)


def test_semantic_mesh_witness_distinguishes_formed_edges_and_vertices():
    assert _mesh_witness(_cube()) == _mesh_witness(_cube(flip=True))
    assert _mesh_witness(_cube(lifted=True)) != _mesh_witness(_cube())
    assert _mesh_witness(_cube(lifted=True)) != _mesh_witness(_cube(flip=True,lifted=True))
    with pytest.raises(ValueError, match='MESH_INVALID'):
        _mesh_witness(_cube()[:-1])

    with pytest.raises(ValueError, match='MESH_INVALID'):
        _mesh_witness(tuple((a,c,b) for a,b,c in _cube()))
    broken = list(_cube())
    a,b,c = broken[0]
    broken[0] = (a,c,b)
    with pytest.raises(ValueError, match='MESH_INVALID'):
        _mesh_witness(broken)
