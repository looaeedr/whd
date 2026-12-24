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


@pytest.mark.parametrize("axis", ("x", "y"))
def test_tail_v_nominal_integral_mating_keeps_upper_shelf_and_true_rear_datum(axis):
    """The W620 actual source retains the upper wings and the real rear skin."""
    from tests.test_issue3317_tail_gui_lower_v import _real_source
    from tests.test_issue3317_tail_operator_first_bends import _selected
    from ae_engine.sheetmetal_feature_core import RectFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from ae_engine.assembly_geometry_primitives import triangle_bounds
    from ae_engine.assembly_geometry import probe_native_world_mesh_axis_faces

    values = dict(model="金庫型", w=620., h=600., d=185., t=2., fw=25.,
                  zl1=15., zl2=20., zr1=15., zr2=20., yl1=15., yr1=15.,
                  ytop1=16., ybottom1=48.)
    w,h,d,t = (values[key] for key in ("w","h","d","t"))
    dims = (w,h,d)
    profile = build_box_body_profile(values)
    bspec = BoxBodyPartSpec(
        width=w,height=h,depth=d,thickness=t,frame_width=25.,
        model_name="金庫型",zl1=15.,zl2=20.,zr1=15.,zr2=20.,
        fold_profile=profile_to_fold_segments(profile),
        structure_state=default_box_body_structure_state(),
        head_ybottom1=48.,tail_ybottom1=48.,
    )
    bdata = api.build_part_render_data(bspec)
    bb = bdata.material.bounds
    body = AssemblyScenePart("box_body",bdata,tuple(profile),
                             ({"len":bb[3]-bb[1],"core":"H"},),"box_body")
    spec,_ = _real_source(w=w,d=d,t=t,bottom=48.)
    spec = replace(spec,holes=(RectFeature(
        8.,10.,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(200.,115.),
    ),))
    raw = api.build_operator_part_render_data(spec)
    _,saved = _selected(spec,raw,axis)
    args = dict(choice="v90",confirmed_factory_square_marking=True,
                first_bends=saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY])
    flat = api.project_operator_tail_lower_v_2d_render(
        spec,raw,choice="v90",confirmed_factory_square_marking=True,
    )
    preview = api.project_operator_tail_lower_v_preview_render(spec,raw,**args)
    assert preview.scene == flat.scene and preview.fold_guides == raw.fold_guides
    assert preview.material.equals(flat.material)
    assert preview.metadata["tail_lower_v_nominal_upper_retention_status"] == "SAME_SHEET_NOMINAL_SHARP_UNION_ONLY"
    assert preview.metadata["tail_lower_v_nominal_upper_retention_regions"] == (
        (16.,40.,227.,229.),(602.,626.,227.,229.),
    )
    body_world = api.build_joint_world_geometry((body,),dims,t)["world_triangles_by_part"]["box_body"]
    world = api.place_operator_tail_lower_v_world_skins(
        preview,placement="tail",box_body_world=body_world,box_body_part=body,
        dimensions=dims,thickness=t,
    )
    rows = api.resolve_receiving_settings_assembly_world_meshes(
        (body,AssemblyScenePart("tail",preview,(),(),"tail")),
        finished_dimensions=dims,thickness=t,
    )
    assert next(tris for _,key,tris in rows if key=="tail") == world
    for actual, expected in zip(triangle_bounds(world),
                                ((-308.,308.),(-300.,-250.),(-90.5,92.5))):
        assert actual == pytest.approx(expected)
    # Retained source strip occupies the bottom plane thickness. At the
    # same projected location there must not be a two-mm upright tab.
    for x in (-293.,293.):
        assert probe_native_world_mesh_axis_faces(
            world,axis=1,fixed_xyz=(x,0.,91.5),
        ) == pytest.approx((-300.,-298.))
    rear_hits=probe_native_world_mesh_axis_faces(world,axis=2,fixed_xyz=(20.,-275.,0.))
    assert tuple(z for z in rear_hits if z < -80.) == pytest.approx((-90.5,-88.5))
    offset=(0.,0.,3.)
    shifted=api.place_operator_tail_lower_v_world_skins(
        preview,placement="tail",box_body_world=body_world,box_body_part=body,
        dimensions=dims,thickness=t,offset=offset,
    )
    assert triangle_bounds(shifted)[2] == pytest.approx((-87.5,95.5))
    with pytest.raises(ValueError,match="禁止加工|尚未核准"):
        api.reject_tail_lower_v_preview_for_dxf(preview)
