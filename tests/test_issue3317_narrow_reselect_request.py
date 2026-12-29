"""Engine request and transaction seam regression; not a Main UI test."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.manufacturing_contracts import ManufacturingPartInput, ManufacturingResolveRequest
from tests.test_issue3317_tail_gui_lower_v import _real_source
import phase6_manufacturing_adapter as adapter

def test_source_change_and_detached_reselection_seam(monkeypatch):
    s48,r48=_real_source(w=400.,d=250.,t=2.,bottom=48.)
    s52,r52=_real_source(w=400.,d=250.,t=2.,bottom=52.)
    snapshot={"model":"金庫型","w":400.,"h":600.,"d":250.,"t":2.,"fw":25.,"yl1":15.,"yr1":15.,"ytop1":16.,"ybottom1":48.}
    snapshot=api.commit_operator_tail_lower_v_choice(snapshot,"v90",tail_scene_values=snapshot)
    saved=api.commit_operator_tail_lower_v_first_bends(snapshot,{"bottom_left":"x","bottom_right":"x"},spec=s48,render_data=r48)
    key=api.TAIL_LOWER_V_FIRST_BENDS_KEY
    record=deepcopy(saved[key])
    part=ManufacturingPartInput(part_key="tail",part_spec=s52,render_data=r52,committed_render_data=r52)
    base={k:v for k,v in saved.items() if k not in (key,api.TAIL_LOWER_V_SNAPSHOT_KEY)}
    base["ybottom1"]=52.
    req=ManufacturingResolveRequest(input_snapshot=base,settings={"t":2.},cabinet_model="金庫型",canonical_part_keys=("tail",),parts=(part,),operator_finished_dimensions=(400.,600.,250.))
    with pytest.raises(ValueError,match="SOURCE_CHANGED_RESELECT_REQUIRED"):
        api.resolve_manufacturing_request(replace(req,input_snapshot={**base,api.TAIL_LOWER_V_SNAPSHOT_KEY:"v90",key:record}))
    current=[True]
    def guard():
        if not current[0]: raise ValueError("SOURCE_CHANGED_REOPEN_PREVIEW")
    # Only this capture boundary is substituted; the request and all Engine solves are real.
    from gui_modules.application.fold_designer_adapter import Phase6FoldDesignerComposition
    owner=Phase6FoldDesignerComposition.__new__(Phase6FoldDesignerComposition)
    owner.app=SimpleNamespace()
    monkeypatch.setattr(owner,"_capture_selected_tail_original_request",lambda:(req,part,"v90",record,None,guard))
    options,confirm=owner.project_selected_tail_first_bend_reselection_for_app()
    assert options["bottom_left"]["x"]["bend"]==[[15.,53.],[15.,294.]]
    # The original finite BEND starts at Y=53, not at the stock edge.
    # Natural material carry during the same X fold is not a new BEND.
    source_options=api.project_operator_tail_lower_v_first_bend_options(s52,r52)
    assert options["source_bends"]==source_options["source_bends"]
    for corner in ("bottom_left","bottom_right"):
        for axis in ("x","y"):
            row=options[corner][axis]
            original=source_options[corner][axis]
            assert row["bend"]==row["display_bend"]==original["bend"]
            assert row["label"]==original["label"]
    assert options["bottom_left"]["x"]["label"]=="側折線 X (15,53)－(15,294) mm"
    with pytest.raises(ValueError,match="PHYSICAL_LINE_REQUIRED"):
        confirm({"bottom_left":"x","bottom_right":"z"})
    current[0]=False
    with pytest.raises(ValueError,match="SOURCE_CHANGED_REOPEN_PREVIEW"):
        confirm({"bottom_left":"x","bottom_right":"x"})
    current[0]=True
    new=confirm({"bottom_left":"x","bottom_right":"y"})
    assert saved[key]==record and new["bottom_left"]["x"]==[[15.,53.],[15.,294.]]
    result=api.resolve_manufacturing_request(replace(req,input_snapshot={**base,api.TAIL_LOWER_V_SNAPSHOT_KEY:"v90",key:new}))
    active=result.geometry.part("tail").render_data
    assert active.metadata["tail_lower_v_first_fold_basis"]=="OPERATOR_SELECTED_PHYSICAL_BEND"
    assert active.metadata["tail_lower_v_operator_first_axis"]=="xy"
    assert api.tail_lower_v_middle_stage_mesh(active)
    assert active.fold_guides==r52.fold_guides
    from ae_engine.manufacturing_render_data import fold_guides_from_final_scene
    assert fold_guides_from_final_scene(active.scene)==fold_guides_from_final_scene(r52.scene)
    with pytest.raises(ValueError,match="禁止加工|尚未核准"):
        api.reject_tail_lower_v_preview_for_dxf(active)
