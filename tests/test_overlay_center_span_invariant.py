from dataclasses import replace
from ae_engine import manufacturing_api as api
from ae_engine.contracts import BoxBodyPartSpec,EndCapPartSpec,ManufacturingContext
from ae_engine.assembly_collision import solve_world_backprojected_endcap_relief,serialize_joint_relief_polygons
from phase6_fold_profiles import build_box_body_profile,build_endcap_xy_profiles,profile_to_fold_segments
from ae_engine.sheetmetal_geometry import CornerTypeId,CornerTypeSelection,FourCornerTypePolicy,CrossCornerMode,CornerDirection
from shapely.geometry import LineString
import pytest


@pytest.mark.parametrize("fw,t", [(25,2),(30,3)])
def test_endcap_center_span_is_independent_of_side_folds(fw,t):
    spans = {mode: measure_center_spans(fw, t, mode) for mode in ("OVERLAY", "INSERT")}
    assert spans["OVERLAY"] == pytest.approx(spans["INSERT"])
    assert spans["OVERLAY"] == pytest.approx([400 - 2 * (fw + 2*t)] * 2)


def measure_center_spans(fw,t,mode):
    spans = []
    src=dict(w=400,h=600,d=250,t=t,fw=fw,zl1=15,zl2=20,zr1=15,zr2=20,yl1=0 if mode=='OVERLAY' else 15,yr1=0 if mode=='OVERLAY' else 15,ytop1=16,ybottom1=15,assembly_type=mode)
    bx=profile_to_fold_segments(build_box_body_profile(src))
    body=api.build_part_render_data(BoxBodyPartSpec(width=400,height=600,depth=250,thickness=t,frame_width=fw,zl1=15,zl2=20,zr1=15,zr2=20,z_comp=0,fold_profile=bx))
    top=CornerTypeSelection(CornerTypeId(mode),amount_t=1.0)
    bottom=CornerTypeSelection(CornerTypeId.CROSS,cross_mode=CrossCornerMode.EXTRA_CUT,direction=CornerDirection.WIDTH,amount_t=1.5)
    pol=FourCornerTypePolicy(bottom,bottom,top,top,fw)
    for k in ("head","tail"):
        xy=build_endcap_xy_profiles(src,part_key=k)
        xx,yy=profile_to_fold_segments(xy["X"]),profile_to_fold_segments(xy["Y"])
        assert (len(xx) == 1) == (mode == 'OVERLAY')
        spec=EndCapPartSpec(width=400,height=600,depth=250,thickness=t,frame_width=fw,fold_left=src['yl1'],fold_right=src['yr1'],fold_top=16,fold_bottom=15,fold_profile_x=xx,fold_profile_y=yy,is_tail=k=="tail",corner_policy=pol)
        rd=api.build_part_render_data(spec,ManufacturingContext(draw_stock=False))
        q=solve_world_backprojected_endcap_relief(box_body_render_data=body,endcap_render_data=rd,box_body_x_profile=bx,endcap_x_profile=xx,endcap_y_profile=yy,finished_dimensions=(400,600,250),endcap_placement="top" if k=="head" else "bottom",sheet_thickness=t,assembly_intent=mode)
        assert q.verified and q.residual_projection.pair_count == 0
        cuts=tuple(tuple((float(x),float(y)) for x,y in p) for p in serialize_joint_relief_polygons(q.cut_polygon_2d))
        assert cuts
        if cuts:
            m=api.build_part_render_data(replace(spec,resolved_assembly_relief_cuts=cuts),ManufacturingContext(draw_stock=False)).material
            assert m.symmetric_difference(q.solved_render_data.material).area < 1e-8
            span_y = 16 if k == 'head' else m.bounds[3] - 16
            center = m.intersection(LineString([(m.bounds[0]-1,span_y),(m.bounds[2]+1,span_y)]))
            assert center.geom_type == 'LineString'
            spans.append(center.length)
    return spans
