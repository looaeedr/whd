"""Recovery page must bind after navigation publication, not before it."""
from types import SimpleNamespace
import pytest
from gui_modules.application.fold_designer_part_session import Phase6PartSessionOwner

def app_with_page(revision=7, active="tail", unlocked=True, shared=True):
    recovery=object()
    left=SimpleNamespace(_phase6_first_bend_reselection=recovery)
    right=SimpleNamespace(_phase6_first_bend_reselection=recovery if shared else object())
    page={"tail":{"extension_state":{"tail_lower_v_first_bottom_left_var":left,
                                     "tail_lower_v_first_bottom_right_var":right}}}
    record={"source_bends": "old"}
    app=SimpleNamespace(_phase6_sync_revision=revision,_phase6_parameters_unlocked=unlocked,
        designer_workspace=SimpleNamespace(active_part=active),
        settings_panel=SimpleNamespace(page_cache=page),
        _phase6_input_snapshot={"tail_lower_v_first_bends":record})
    return app,record

def test_publication_refreshes_recovery_at_new_revision_without_committing():
    app,record=app_with_page()
    seen=[]
    def render(key):
        seen.append((key,app._phase6_sync_revision,app._phase6_input_snapshot["tail_lower_v_first_bends"]))
    Phase6PartSessionOwner().bind_application(app).refresh_tail_reselection_after_publication(6,render)
    assert seen==[("tail",7,record)]
    assert app._phase6_input_snapshot["tail_lower_v_first_bends"] is record

@pytest.mark.parametrize("args,old",[
    ({},7), ({"active":"head"},6), ({"unlocked":False},6), ({"shared":False},6),
])
def test_no_refresh_for_non_recovery_or_unchanged_state(args,old):
    app,_=app_with_page(**args)
    seen=[]
    Phase6PartSessionOwner().bind_application(app).refresh_tail_reselection_after_publication(old,seen.append)
    assert seen==[]

def test_fresh_projection_preserves_guard_after_navigation_publication(monkeypatch):
    from copy import deepcopy
    from types import SimpleNamespace as NS
    from ae_engine import manufacturing_api as api
    from ae_engine.manufacturing_contracts import ManufacturingPartInput, ManufacturingResolveRequest
    from tests.test_issue3317_tail_gui_lower_v import _real_source
    import phase6_manufacturing_adapter as adapter

    s48,r48=_real_source(w=400.,d=250.,t=2.,bottom=48.)
    s52,r52=_real_source(w=400.,d=250.,t=2.,bottom=52.)
    snapshot={"model":"金庫型","w":400.,"h":600.,"d":250.,"t":2.,"fw":25.,"yl1":15.,"yr1":15.,"ytop1":16.,"ybottom1":48.}
    snapshot=api.commit_operator_tail_lower_v_choice(snapshot,"v90",tail_scene_values=snapshot)
    saved=api.commit_operator_tail_lower_v_first_bends(snapshot,{"bottom_left":"x","bottom_right":"x"},spec=s48,render_data=r48)
    record=deepcopy(saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY])
    base={k:v for k,v in saved.items() if k not in (api.TAIL_LOWER_V_FIRST_BENDS_KEY,api.TAIL_LOWER_V_SNAPSHOT_KEY)}
    base["ybottom1"]=52.
    part=ManufacturingPartInput(part_key="tail",part_spec=s52,render_data=r52,committed_render_data=r52)
    req=ManufacturingResolveRequest(input_snapshot=base,settings={"t":2.},cabinet_model="金庫型",canonical_part_keys=("tail",),parts=(part,),operator_finished_dimensions=(400.,600.,250.))
    app,_=app_with_page(revision=6)
    def capture(_):
        revision,workspace=app._phase6_sync_revision,app.designer_workspace
        def guard():
            if app._phase6_sync_revision!=revision or app.designer_workspace is not workspace:
                raise ValueError("SOURCE_CHANGED_REOPEN_PREVIEW")
        return req,part,"v90",record,None,guard
    from gui_modules.application.fold_designer_adapter import Phase6FoldDesignerComposition
    owner=Phase6FoldDesignerComposition.__new__(Phase6FoldDesignerComposition)
    owner.app=app
    monkeypatch.setattr(owner,"_capture_selected_tail_original_request",lambda:capture(app))
    old_options,old_confirm=owner.project_selected_tail_first_bend_reselection_for_app()
    app._phase6_sync_revision=7
    with pytest.raises(ValueError,match="SOURCE_CHANGED_REOPEN_PREVIEW"):
        old_confirm({"bottom_left":"x","bottom_right":"x"})
    fresh=[]
    def render(context):
        fresh.append(owner.project_selected_tail_first_bend_reselection_for_app())
    Phase6PartSessionOwner().bind_application(app).refresh_tail_reselection_after_publication(6,render)
    options,confirm=fresh[0]
    assert options["bottom_left"]["x"]["bend"]==old_options["bottom_left"]["x"]["bend"]==[[15.,53.],[15.,294.]]
    old_workspace=app.designer_workspace
    app.designer_workspace=NS(active_part="tail")
    with pytest.raises(ValueError,match="SOURCE_CHANGED_REOPEN_PREVIEW"):
        confirm({"bottom_left":"x","bottom_right":"x"})
    app.designer_workspace=old_workspace
    actual_resolve=api.resolve_manufacturing_request
    def publish_during_resolve(candidate):
        result=actual_resolve(candidate)
        app._phase6_sync_revision=8
        return result
    with monkeypatch.context() as mp:
        mp.setattr(api,"resolve_manufacturing_request",publish_during_resolve)
        with pytest.raises(ValueError,match="SOURCE_CHANGED_REOPEN_PREVIEW"):
            confirm({"bottom_left":"x","bottom_right":"x"})
    assert saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY]==record
    app._phase6_sync_revision=7
    new=confirm({"bottom_left":"x","bottom_right":"x"})
    assert new["bottom_left"]["x"]==[[15.,53.],[15.,294.]]
    assert saved[api.TAIL_LOWER_V_FIRST_BENDS_KEY]==record
