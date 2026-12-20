"""The same D-W-D sheet side must continue through both return folds."""
from dataclasses import replace

import pytest

from ae_engine import manufacturing_api as api
from ae_engine.assembly_scene_part import AssemblyScenePart
from ae_engine.box_body_structure_state import default_box_body_structure_state
from ae_engine.contracts import BoxBodyPartSpec
from phase6_fold_profiles import build_box_body_profile, profile_to_fold_segments


def test_integral_return_fold_material_side_and_translated_body():
    values=dict(model='金庫型',w=620.,h=600.,d=185.,t=2.,fw=25.,
                zl1=15.,zl2=20.,zr1=15.,zr2=20.,yl1=15.,yr1=15.,
                ytop1=16.,ybottom1=48.)
    profile=build_box_body_profile(values)
    spec=BoxBodyPartSpec(width=620,height=600,depth=185,thickness=2,
        frame_width=25,model_name='金庫型',zl1=15,zl2=20,zr1=15,zr2=20,
        fold_profile=profile_to_fold_segments(profile),
        structure_state=default_box_body_structure_state(),
        head_ybottom1=48,tail_ybottom1=48)
    data=api.build_part_render_data(spec)
    body=AssemblyScenePart('box_body',data,tuple(profile),(), 'box_body')
    assert api.project_integral_box_body_formed_skin_eligible(body)
    original=data.material.wkb,repr(data.scene.primitives)
    def skins(part):
        return api.build_joint_world_geometry((part,),(620.,600.,185.),2.)['mapped_skin_triangles_by_part']['box_body']
    at_origin=skins(body); moved=skins(replace(body,offset=(37.,11.,-23.)))
    assert original==(data.material.wkb,repr(data.scene.primitives))
    assert len(at_origin)==len(moved)
    assert all(tuple(q.world[j][k]-p.world[j][k] for k in range(3))==pytest.approx((37.,11.,-23.))
               for p,q in zip(at_origin,moved) for j in range(3))
    # Source UV fold intervals for zl2 and zr2; offset is the physical side,
    # not a convention inferred from the orientation of the triangle.
    limits=[0.]
    for row in profile: limits.append(limits[-1]+float(row['len']))
    offsets={}
    for inside,outside in zip(at_origin[::2],at_origin[1::2]):
        assert inside.side==-1 and outside.side==1 and inside.flat==outside.flat
        u=sum(p[0] for p in inside.flat)/3.
        for index in (1,7):
            if limits[index]<u<limits[index+1]:
                offsets.setdefault(profile[index]['phase6_key'],[]).append(
                    tuple(outside.world[0][k]-inside.world[0][k] for k in range(3)))
    assert set(offsets)=={'zl2','zr2'}
    for key,expected in (('zl2',(2,0,0)),('zr2',(-2,0,0))):
        assert offsets[key]
        assert all(row==pytest.approx(expected) for row in offsets[key])


def test_integral_body_and_tail_are_audited_as_distinct_physical_sheets():
    from ae_engine.contracts import EndCapPartSpec
    from phase6_fold_profiles import build_endcap_xy_profiles

    values = dict(model="金庫型", w=620., h=600., d=185., t=2., fw=25.,
                  zl1=15., zl2=20., zr1=15., zr2=20., yl1=15., yr1=15.,
                  ytop1=16., ybottom1=48., assembly_type="OVERLAY")
    dims = (values["w"], values["h"], values["d"])
    profile = build_box_body_profile(values)
    body_spec = BoxBodyPartSpec(
        width=dims[0], height=dims[1], depth=dims[2], thickness=2.,
        frame_width=25., model_name="金庫型", zl1=15., zl2=20., zr1=15., zr2=20.,
        fold_profile=profile_to_fold_segments(profile),
        structure_state=default_box_body_structure_state(),
        head_ybottom1=48., tail_ybottom1=48.,
    )
    xy = build_endcap_xy_profiles(values, part_key="tail")
    x, y = tuple(xy["X"]), tuple(xy["Y"])
    tail_spec = EndCapPartSpec(
        width=dims[0], depth=dims[2], thickness=2., frame_width=25.,
        model_name="金庫型", is_tail=True, fold_profile_x=profile_to_fold_segments(x),
        fold_profile_y=profile_to_fold_segments(y),
    )
    body = AssemblyScenePart("box_body", api.build_part_render_data(body_spec),
                             tuple(profile), (), "box_body")
    tail = AssemblyScenePart("tail", api.build_part_render_data(tail_spec),
                             x, y, "bottom")
    assert api.project_integral_box_body_formed_skin_eligible(body)
    parts = (body, tail)
    world = api.build_joint_world_geometry(parts, dims, 2.)["world_triangles_by_part"]
    assert set(world) == {"box_body", "tail"} and all(world.values())
    for visibility in (None, {"box_body", "tail"}):
        result = api.project_assembly_collision_display_audit(
            parts, dims, 2., visible_part_keys=visibility,
        )
        assert result.visible_keys == ("box_body", "tail")
        assert [(row.left, row.right) for row in result.pairs] == [("box_body", "tail")]
    hidden = api.project_assembly_collision_display_audit(
        parts, dims, 2., visible_part_keys={"tail"},
    )
    assert hidden.visible_keys == ("tail",) and not hidden.pairs
