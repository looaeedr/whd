from dataclasses import replace
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.contracts import BoxBodyPartSpec,EndCapPartSpec,ManufacturingContext
from ae_engine.assembly_collision import solve_world_backprojected_endcap_relief,serialize_joint_relief_polygons
from phase6_fold_profiles import build_box_body_profile,build_endcap_xy_profiles,profile_to_fold_segments
from ae_engine.sheetmetal_geometry import CornerTypeId,CornerTypeSelection,FourCornerTypePolicy,CrossCornerMode,CornerDirection
@pytest.mark.parametrize("fw,t,expected_u,expected_v", [(25,2,29,39), (30,3,36,43)])
@pytest.mark.parametrize("nominal_left,nominal_right", [(0, 0), (15, 23)])
def test_new_flat_overlay_uses_formed_fw_without_nominal_side_fold(fw,t,expected_u,expected_v,nominal_left,nominal_right):
    src=dict(w=400,h=600,d=250,t=t,fw=fw,zl1=15,zl2=20,zr1=15,zr2=20,yl1=0,yr1=0,ytop1=16,ybottom1=15,assembly_type="OVERLAY")
    bx=profile_to_fold_segments(build_box_body_profile(src))
    body=api.build_part_render_data(BoxBodyPartSpec(width=400,height=600,depth=250,thickness=t,frame_width=fw,zl1=15,zl2=20,zr1=15,zr2=20,z_comp=0,fold_profile=bx))
    top=CornerTypeSelection(CornerTypeId.OVERLAY,amount_t=1.0)
    bottom=CornerTypeSelection(CornerTypeId.CROSS,cross_mode=CrossCornerMode.EXTRA_CUT,direction=CornerDirection.WIDTH,amount_t=1.5)
    pol=FourCornerTypePolicy(bottom,bottom,top,top,fw)
    for k in ("head","tail"):
        xy=build_endcap_xy_profiles(src,part_key=k)
        xx,yy=profile_to_fold_segments(xy["X"]),profile_to_fold_segments(xy["Y"])
        assert [s.phase6_key for s in xx] == ["endcap_w_flat"]
        spec=EndCapPartSpec(width=400,height=600,depth=250,thickness=t,frame_width=fw,fold_left=nominal_left,fold_right=nominal_right,fold_top=16,fold_bottom=15,fold_profile_x=xx,fold_profile_y=yy,is_tail=k=="tail",corner_policy=pol)
        rd=api.build_part_render_data(spec,ManufacturingContext(draw_stock=False))
        q=solve_world_backprojected_endcap_relief(box_body_render_data=body,endcap_render_data=rd,box_body_x_profile=bx,endcap_x_profile=xx,endcap_y_profile=yy,finished_dimensions=(400,600,250),endcap_placement="top" if k=="head" else "bottom",sheet_thickness=t,assembly_intent="OVERLAY")
        assert q.verified and q.rule_revision == 4 and q.residual_projection.pair_count == 0
        assert len(q.corner_reliefs) == 2
        assert all((m.measurement.primary_u, m.measurement.primary_v, m.measurement.secondary_u) == (expected_u, expected_v, 0) for m in q.corner_reliefs)
        cuts=tuple(tuple((float(x),float(y)) for x,y in p) for p in serialize_joint_relief_polygons(q.cut_polygon_2d))
        assert cuts
        if cuts:
            m=api.build_part_render_data(replace(spec,resolved_assembly_relief_cuts=cuts),ManufacturingContext(draw_stock=False)).material
            assert m.symmetric_difference(q.solved_render_data.material).area < 1e-8


@pytest.mark.parametrize("is_tail", [False, True])
def test_flat_overlay_graph_prevents_stale_corner_policy_restoring_side_bends(
    is_tail, tmp_path,
):
    import ezdxf

    # Exact new-project sizes and X source from the true GUI regression.
    # A stale INSERT_OVERLAY corner mirror must not bring back 15 mm folds
    # after the physical Joint transaction and Fold source have both switched.
    old_top = CornerTypeSelection(CornerTypeId.INSERT_OVERLAY)
    bottom = CornerTypeSelection(CornerTypeId.CROSS)
    policy = FourCornerTypePolicy(bottom, bottom, old_top, old_top, 25.0)
    parts = ("box_body", "head", "tail")
    source = api.commit_operator_box_assembly_joint_state(
        {"assembly_type": "INSERT_OVERLAY", "existing_parts": parts},
        "OVERLAY", available_parts=parts,
    )
    def _seg(length, angle=None, core=None, key=None):
        from ae_engine.contracts import FoldProfileSegment
        return FoldProfileSegment(length=length, angle=angle, core=core, phase6_key=key)

    y_head = (
        _seg(16, -90, key="ytop1"), _seg(25, -90, key="fw"),
        _seg(244, -90, core="D-T", key="endcap_d_core"), _seg(15, key="ybottom1"),
    )
    y_tail = (
        _seg(15, -90, key="ybottom1"), _seg(244, -90, core="D-T", key="endcap_d_core"),
        _seg(25, -90, key="fw"), _seg(16, key="ytop1"),
    )
    spec = EndCapPartSpec(
        width=400, depth=250, height=600, thickness=2, frame_width=25,
        fold_left=15, fold_right=15, fold_top=16, fold_bottom=15,
        is_tail=is_tail, corner_policy=policy,
        assembly_joints=tuple(source["assembly_joints"]),
        fold_profile_x=(_seg(400, core="W-FLAT", key="endcap_w_flat"),),
        fold_profile_y=y_tail if is_tail else y_head,
    )
    render = api.build_part_render_data(spec, ManufacturingContext(draw_stock=False))
    assert render.material.bounds[2] - render.material.bounds[0] == pytest.approx(400)
    assert not any(guide.axis == "x" for guide in render.fold_guides)
    resolved = api.resolve_endcap_request(spec)
    assert resolved.x_topology == "flat"
    assert (resolved.fold_left, resolved.fold_right) == (0.0, 0.0)
    assert resolved.corner_policy.bottom_left == bottom
    assert resolved.corner_policy.bottom_right == bottom
    assert spec.corner_policy == policy

    out = tmp_path / ("tail.dxf" if is_tail else "head.dxf")
    api.save_part_render_data_dxf(render, out)
    doc = ezdxf.readfile(out)
    assert doc.units == 4 and not doc.audit().errors
    assert not any(
        abs(line.dxf.start.x - line.dxf.end.x) <= 1e-9
        for line in doc.modelspace().query('LINE[layer=="BEND"]')
    )

    # The abutting preset includes side INSERT joints. A stale flat profile
    # from the previous pure-overlay mode must not silently flatten them.
    adjacent = api.commit_operator_box_assembly_joint_state(
        source, "INSERT_OVERLAY", available_parts=parts,
    )
    adjacent_spec = replace(spec, assembly_joints=tuple(adjacent["assembly_joints"]))
    adjacent_resolved = api.resolve_endcap_request(adjacent_spec)
    assert adjacent_resolved.x_topology == "folded"
    assert (adjacent_resolved.fold_left, adjacent_resolved.fold_right) == (15.0, 15.0)
