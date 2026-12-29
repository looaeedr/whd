"""Only an explicitly selected, byte/owner-bound saved upper panel can donate ordinary ink."""
from copy import deepcopy
from hashlib import sha256
from collections import Counter
import tkinter as tk
from tkinter import filedialog, simpledialog, messagebox

import ezdxf
import pytest
from ae_engine import manufacturing_api as api
from ae_engine.sheetmetal_geometry import Vec2
from ae_engine.operator_root_marking_store import apply_workspace_owner_marking_commit
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_saved_c_divider_marking import actual_sources, _raw
from tests.test_issue3414_upper_panel_owner import KEY, bay, replace_door, receipt as upper_receipt
from pathlib import Path
from tests.test_issue3415_primary_marking_menu_roundtrip import _actual_editor_confirm
from gui_modules.project.export_actions import export_selected_dxf


def saved(path, snapshot):
    write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot})
    return read_project(path)['snapshot']


def bind(path, snapshot=None):
    return dict(source_project_path=path, source_project_sha256=sha256(path.read_bytes()).hexdigest(),
                source_snapshot=read_project(path)['snapshot'] if snapshot is None else snapshot,
                source_part_key=KEY, resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)


def confirm_source(snapshot, marks, g):
    receipt = api.open_selected_ordinary_marking_modal_source(snapshot, g, KEY)
    draft = api.open_workspace_owner_marking_draft(snapshot, receipt)
    update = api.prepare_workspace_owner_marking_commit(snapshot, draft, receipt, marks)
    return {**snapshot, api.ROOT_MARKING_STORE_KEY: apply_workspace_owner_marking_commit(snapshot, update, receipt)}


@pytest.fixture(scope='module')
def donor(actual_sources, tmp_path_factory):
    s, _, g = actual_sources[0]
    receipt = api.open_selected_ordinary_marking_modal_source(s, g, KEY)
    p = receipt.context.render_data.material.representative_point()
    line = api.create_physical_sheet_mark(receipt, (), tool='line', midpoint=Vec2(p.x,p.y),length=5,angle_deg=0)
    group = api.create_physical_sheet_mark(receipt, (line,), tool='l', center=Vec2(p.x+15,p.y),arm_x=4,arm_y=6)
    path = tmp_path_factory.mktemp('upper_donor')/'donor.p6fold'
    source = saved(path, confirm_source(s, (line,group), g))
    return path, source, (line,group)


def test_public_upper_source_lists_only_manual_marks(donor):
    path, source, marks = donor
    candidates = api.list_saved_endcap_marking_copy_candidates(bind(path))
    assert len(candidates)==2
    assert {r[1] for r in candidates}=={'line','l'}
    owner, g = api.resolve_saved_receiving_upper_panel_source(source,KEY)
    receipt = api.open_selected_ordinary_marking_modal_source(source,g,KEY)
    assert receipt.owner_id == owner.owner_id
    assert Counter(p.layer for p in receipt.context.render_data.scene.primitives)=={'CUTTING':1,'BEND':4}
    assert api.open_workspace_owner_marking_draft(source,receipt).saved_marks==marks
    print('saved upper donor exact blank AB/DC and only two authored choices',candidates)


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


@pytest.mark.parametrize('target_key,kind', [('door','l'),('base_plate','line')])
def test_upper_saved_source_native_ordinary_copy_and_reopen(donor, target_key, kind, tmp_path, monkeypatch, caplog):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from phase6_manufacturing_adapter import build_scene_payload_for_app

    donor_path, donor_snapshot, marks = donor
    source_path = tmp_path/'saved_donor.p6fold'
    source_path.write_bytes(donor_path.read_bytes())
    original_source = source_path.read_bytes()
    source = bind(source_path)
    choices = api.list_saved_endcap_marking_copy_candidates(source)
    choice = next(row for row in choices if row[1]==kind)
    source_mark = marks[0 if kind=='line' else 1]
    target_input = tmp_path/'initial.p6fold'
    target_input.write_bytes((Path(__file__).parent/'fixtures'/'vault_overlay_w400_t2_fw25.p6fold').read_bytes())
    failures=[]
    monkeypatch.setattr(messagebox,'showerror',lambda title,text,**kw:failures.append((title,text)))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    root=tk.Tk(); root.geometry('1400x900+0+0')
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app;menu=app.project_file_menu
        def load(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            menu.invoke(0);root.update()
            assert host.project_controller.project_path==str(path) and not failures,failures
        def save(name):
            path=tmp_path/(name+'.p6fold')
            monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(path))
            menu.invoke(2);root.update()
            assert path.is_file() and not failures,failures
            return path,read_project(path)['snapshot']
        stock_layers={'CUTTING','BEND','BLIND_HOLE'}
        def export(name, *, only_target=False, signature=None):
            folder=tmp_path/name;folder.mkdir()
            for role in ('z','head','tail','door','base_plate','ib','ib_door'):
                getattr(host,f'export_{role}_var').set(role==target_key if only_target else role in ('head','tail','door','base_plate'))
            monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(folder))
            export_selected_dxf(host);root.update()
            assert not failures,failures
            files=tuple(folder.glob('*.dxf'))
            assert len(files)==(1 if only_target else 4),files
            for path in files:
                doc=ezdxf.readfile(path)
                assert doc.header['$INSUNITS']==4 and not doc.audit().errors
            if only_target:
                return files[0]
            matches=[p for p in files if _raw(p,stock_layers)==signature]
            assert len(matches)==1,matches
            return matches[0]
        def live():
            return current_workspace_marking_source(app)
        load(target_input)
        target_path,target_snapshot=save('target')
        load(target_path)
        single=export('single-original',only_target=True)
        signature=_raw(single,stock_layers)
        before=export('before',signature=signature)
        old_file=fingerprint(target_path); old_dxf=fingerprint(before)
        old_batch={p.name:fingerprint(p) for p in before.parent.glob("*.dxf")}
        app.activate_part(target_key);root.update()
        modal=host.open_part_hole_editor(target_key);root.update()
        callback=modal._manual_marking_place
        state=dict(zip(callback.__code__.co_freevars,(c.cell_contents for c in callback.__closure__)))['s']
        opened=state.manual_marking_draft
        assert opened.output_capability=='verified_normal'
        geometry=api.selected_normal_marking_inventory(target_key,host._query_fold_designer_render_data(target_key,build_scene_payload_for_app(app,target_key)))
        target=dict(target_snapshot=target_snapshot,target_project_path=target_path,
                    target_project_sha256=old_file[0],target_part_key=target_key,
                    resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,
                    target_live_snapshot=live(),target_live_geometry=geometry)
        def verify(source=source,key=choice[0],destination=target):
            return api.verify_saved_endcap_marking_copy(source_group_id=key,source=source,target=destination)
        chosen, current=verify()
        assert chosen==source_mark and current.source_sha256==opened.source_sha256
        # Normal source never consumes an arbitrary render callback for upper.
        def forbidden(*args):
            raise AssertionError('caller render must not be used for saved upper')
        assert verify(source={**source,'resolve_saved_geometry':forbidden})[0]==source_mark
        before_live=deepcopy(live())
        with pytest.raises(api.ManualCopyPlacementRejected):
            api.place_saved_endcap_marking_copy(source_group_id=choice[0],source=source,target=target,
                target_features=tuple(state.live_context.feature_list),target_position=Vec2(-100000,-100000))
        assert live()==before_live
        # Do not admit a different destination kind or quantity-version path.
        for forbidden_target in ({**target,'target_part_key':KEY}, {**target,'target_part_key':'head'},
                                 {**target,'target_version_id':'quantity-v1'}):
            with pytest.raises(ValueError,match='MANUAL_COPY_UPPER_ORDINARY_TARGET_REQUIRED'):
                verify(destination=forbidden_target)
        if kind=='l':
            # Delete/recreate through the actual Bay owner transaction, not by
            # inventing a UUID. Explicitly confirm identical literal ink on the
            # new occupant, so rejection cannot be explained by missing ink.
            original_door=deepcopy(bay(donor_snapshot)['door_state'])
            removed=replace_door(donor_snapshot,{**original_door,'inner_doors':[]})
            removed=api.project_receiving_bay_legacy_aliases(removed,set_index=0,bay_index=0)
            deleted_path=tmp_path/'deleted.p6fold';saved(deleted_path,removed)
            with pytest.raises(ValueError):
                api.list_saved_endcap_marking_copy_candidates(bind(deleted_path))
            recreated=replace_door(removed,original_door)
            recreated=api.project_receiving_bay_legacy_aliases(recreated,set_index=0,bay_index=0)
            rebuilt_path=tmp_path/'rebuilt.p6fold'; rebuilt=saved(rebuilt_path,recreated)
            assert api.resolve_saved_upper_panel_marking_owner(rebuilt,KEY)!=api.resolve_saved_upper_panel_marking_owner(donor_snapshot,KEY)
            with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_MISSING'):
                api.list_saved_endcap_marking_copy_candidates(bind(rebuilt_path))
            rebuilt=saved(rebuilt_path,confirm_source(rebuilt,marks,api.resolve_saved_receiving_upper_panel_source(rebuilt,KEY)[1]))
            original_receipt=api.open_selected_ordinary_marking_modal_source(donor_snapshot,api.resolve_saved_receiving_upper_panel_source(donor_snapshot,KEY)[1],KEY)
            fresh_receipt=api.open_selected_ordinary_marking_modal_source(rebuilt,api.resolve_saved_receiving_upper_panel_source(rebuilt,KEY)[1],KEY)
            assert original_receipt.source_sha256==fresh_receipt.source_sha256
            # Even when caller refreshes digest and snapshot for a different
            # owner, the previous picker selection cannot be replayed.
            new_binding=bind(rebuilt_path)
            with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS'):
                verify(source=new_binding)
            assert {r[0] for r in choices}.isdisjoint(r[0] for r in api.list_saved_endcap_marking_copy_candidates(new_binding))
            source_path.write_bytes(rebuilt_path.read_bytes())
            rebound=bind(source_path)
            with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS'):
                verify(source=rebound)
            new_key=next(r[0] for r in api.list_saved_endcap_marking_copy_candidates(rebound) if r[1]==kind)
            assert verify(source=rebound,key=new_key)[0]==source_mark
            source_path.write_bytes(original_source)
            # File selection itself is bound too, including an unchanged Save As.
            alias=tmp_path/'alias.p6fold';alias.write_bytes(original_source)
            assert api.resolve_saved_upper_panel_marking_owner(read_project(alias)['snapshot'],KEY)==original_receipt.owner_id
            with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS'):
                verify(source=bind(alias))
            # Wrong saved snapshot claim against the genuine file bytes.
            with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_SAVED_SNAPSHOT_MISMATCH'):
                verify(source={**source,'source_snapshot':rebuilt})
            assert live()==before_live and fingerprint(target_path)==old_file and fingerprint(before)==old_dxf
            print('deleted upper rejected; identical stock/ink on replacement owner at same path rejects old selection; new selection works; Save As requires new selection; target bytes and mtime unchanged')
        # Existing GUI source picker, canvas placement and Confirm transaction.
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(source_path))
        monkeypatch.setattr(simpledialog,'askstring',lambda *a,**kw:'上層內門面板')
        monkeypatch.setattr(simpledialog,'askinteger',lambda *a,**kw:choices.index(choice)+1)
        state.manual_mark_copy_button.invoke();root.update()
        assert '點選目標' in state.manual_mark_status.cget('text'),state.manual_mark_status.cget('text')
        point=opened.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(point.x+25,point.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y));root.update()
        copied,=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert copied!=source_mark
        if kind=='l':
            assert api.group_parameters(copied)['group_id']!=api.group_parameters(source_mark)['group_id']
            assert {k:v for k,v in api.group_parameters(copied).items() if k!='group_id'}=={k:v for k,v in api.group_parameters(source_mark).items() if k!='group_id'}
        else:
            assert copied.source_params==source_mark.source_params
        # A file change after placement must stop real Confirm, not only pick.
        source_path.write_bytes(original_source+b'\n')
        _actual_editor_confirm(modal);root.update()
        assert modal.winfo_exists() and ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in failures,failures
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(failures)
        assert fingerprint(target_path)==old_file and fingerprint(before)==old_dxf
        assert {p.name:fingerprint(p) for p in before.parent.glob("*.dxf")}==old_batch
        assert api.resolve_workspace_physical_root_owner(live(),target_key)==opened.owner_id
        assert live()==before_live
        print('native Confirm rejects file drift after placement; target ledger/project/DXF unchanged',target_key)
        failures.clear();source_path.write_bytes(original_source)
        _actual_editor_confirm(modal);root.update()
        assert not modal.winfo_exists() and not failures,failures
        final_path,final=save('copied')
        load(final_path)
        owner=api.resolve_workspace_physical_root_owner(final,target_key)
        assert owner and owner!=api.resolve_saved_upper_panel_marking_owner(donor_snapshot,KEY)
        assert api.read_workspace_marking_owner_record(final,owner)['features']==(copied,)
        assert set(final[api.ROOT_MARKING_STORE_KEY]['records'])=={owner}
        after=export('after',signature=signature)
        assert _raw(before,{'CUTTING','BEND','BLIND_HOLE'})==_raw(after,{'CUTTING','BEND','BLIND_HOLE'})
        original_ink=_raw(before,{'MARKING'}); copied_ink=_raw(after,{'MARKING'})
        assert copied_ink[:len(original_ink)]==original_ink
        assert len(copied_ink)-len(original_ink)==len(copied.layered_profiles)
        assert source_path.read_bytes()==original_source and donor_path.read_bytes()==original_source
        assert fingerprint(before)==old_dxf and fingerprint(target_path)==old_file
        assert {p.name:fingerprint(p) for p in before.parent.glob("*.dxf")}==old_batch
        def other_signatures(folder, chosen):
            return Counter(repr(_raw(p,stock_layers|{'MARKING'})) for p in folder.glob('*.dxf') if p!=chosen)
        assert other_signatures(before.parent,before)==other_signatures(after.parent,after)
        # The original donor itself still exports with exactly its saved two
        # manual objects; compare directly using the existing selected writer.
        _, donor_g=api.resolve_saved_receiving_upper_panel_source(donor_snapshot,KEY)
        donor_dxf=tmp_path/'upper-donor.dxf'
        api.save_confirmed_workspace_owner_marking_dxf(KEY,donor_dxf,read_current=lambda:(donor_snapshot,donor_g))
        assert Counter(e.dxf.layer for e in ezdxf.readfile(donor_dxf).modelspace())=={'CUTTING':1,'BEND':4,'MARKING':3}
        if kind=='l':
            marked_batch={p.name:fingerprint(p) for p in after.parent.glob('*.dxf')}
            marked_file=fingerprint(final_path)
            app.activate_part(target_key);root.update()
            stale_modal=host.open_part_hole_editor(target_key);root.update()
            cb=stale_modal._manual_marking_place
            stale_state=dict(zip(cb.__code__.co_freevars,(c.cell_contents for c in cb.__closure__)))['s']
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(source_path))
            stale_state.manual_mark_copy_button.invoke();root.update()
            assert '點選目標' in stale_state.manual_mark_status.cget('text')
            px,py=stale_state.canvas_view.transform.world_to_canvas(Vec2(point.x-25,point.y))
            host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(px),y=round(py));root.update()
            assert len(tuple(f for f in stale_state.live_context.feature_list if api.is_manual_mark(f)))==2
            old_epoch=host.project_controller.project_load_epoch
            load(source_path)
            assert host.project_controller.project_load_epoch!=old_epoch
            live_donor=deepcopy(current_workspace_marking_source(app,host=host))
            if stale_modal.winfo_exists():
                _actual_editor_confirm(stale_modal);root.update()
                assert ("跨板打標無法確認", "目標板件或編輯狀態已變更。請重新開啟目標板件的繪圖區。") in failures, failures
                assert "MANUAL_COPY_TARGET_EDITOR_SESSION_STALE" in caplog.text
                assert "MANUAL_COPY_TARGET_EDITOR_SESSION_STALE" not in str(failures)
                assert stale_modal.winfo_exists()
                print('actual stale modal Confirm rejected', failures)
                stale_modal.destroy();root.update();failures.clear()
            else:
                print('Main Open retired the old modal; no stale Confirm remains')
            assert current_workspace_marking_source(app,host=host)==live_donor
            assert fingerprint(final_path)==marked_file and source_path.read_bytes()==original_source
            assert {p.name:fingerprint(p) for p in after.parent.glob('*.dxf')}==marked_batch
            load(final_path)
            assert api.read_workspace_marking_owner_record(live(),owner)['features']==(copied,)
            print('native modal retained copy cannot commit after Main Open to Receiving; both saved projects and four marked DXF hashes/mtime unchanged')
        print('four baseline DXFs SHA/mtime unchanged',old_batch)
        print('native upper ->',target_key,kind,'confirmed Save/Open, formal DXF stock unchanged, added manual entities',len(copied_ink)-len(original_ink))
    finally:
        root.destroy()


def test_upper_donor_rejects_unbound_and_other_scopes(donor, tmp_path):
    from ae_engine.receiving_upper_inner_panel_owner import UPPER_PANEL_OCCUPANCY as OCCUPANCY
    from ae_engine.receiving_quantity_versions import QuantityModel
    path, source, marks = donor
    binding=bind(path)
    choice=api.list_saved_endcap_marking_copy_candidates(binding)[0][0]
    # No implicit donor selection or owner backfill for legacy or multiple Bays.
    legacy=deepcopy(source);bay(legacy).pop(OCCUPANCY)
    multi=deepcopy(source)
    multi['receiving_layout']=api.resize_receiving_operator_topology_with_removed_ids(
        multi['receiving_layout'],set_index=0,bay_count=2)[0]
    for name, snapshot in (('legacy',legacy),('multi_bay',multi)):
        other=tmp_path/(name+'.p6fold');reopened=saved(other,snapshot)
        before=fingerprint(other)
        with pytest.raises(ValueError,match='MANUAL_COPY_UPPER_SOURCE_OWNER_UNRESOLVED'):
            api.select_saved_upper_panel_marking_copy_part(reopened)
        with pytest.raises(ValueError):
            api.list_saved_endcap_marking_copy_candidates(bind(other))
        assert fingerprint(other)==before
    assert upper_receipt(multi,1).owner_id!=upper_receipt(source).owner_id
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    feature=CircleFeature(10.,FeatureAnchor.PANEL_CENTER,Vec2(0,0))
    holed=deepcopy(source)
    holed['receiving_layout']=api.edit_receiving_shared_setting(holed['receiving_layout'],set_index=0,bay_index=0,kind='inner_door_features',value={KEY:[feature]})
    holed.setdefault('part_features',{})[KEY]=[feature]
    holed['workspace'].setdefault('part_features',{})[KEY]=[feature]
    holed_path=tmp_path/'holed.p6fold';saved(holed_path,holed)
    holed_before=fingerprint(holed_path)
    # The hole is legal, but the existing marks were confirmed on blank stock.
    with pytest.raises(ValueError,match='^ROOT_MARKING_SOURCE_STALE$'):
        api.list_saved_endcap_marking_copy_candidates(bind(holed_path))
    assert fingerprint(holed_path)==holed_before
    from tests.test_issue2517_receiving_nfb_csv_candidate_public_api import _source as nfb_source
    nfb=deepcopy(source)
    nfb['receiving_layout']=api.apply_receiving_nfb_csv_candidate(
        nfb['receiving_layout'],set_index=0,bay_indices=(0,),source=nfb_source())
    assert bay(nfb)['nfb_config_submitted'] and bay(nfb)['nfb_config']['holes']
    nfb_path=tmp_path/'nfb.p6fold';saved(nfb_path,nfb)
    nfb_before=fingerprint(nfb_path)
    with pytest.raises(ValueError,match='RECEIVING_UPPER_PANEL_SAVED_FEATURE_SCOPE_UNSUPPORTED'):
        api.list_saved_endcap_marking_copy_candidates(bind(nfb_path))
    assert fingerprint(nfb_path)==nfb_before
    print('actual committed CSV NFB donor rejected without changing file')
    with pytest.raises(ValueError,match='MANUAL_COPY_QUANTITY_VERSION_UNAVAILABLE'):
        api.list_saved_endcap_marking_copy_candidates({**binding,'source_version_id':'quantity-v1'})
    with pytest.raises(ValueError,match='MANUAL_COPY_EXPLICIT_ORDINARY_SOURCE_REQUIRED'):
        api.list_saved_endcap_marking_copy_candidates({**binding,'source_part_key':KEY.replace('upper','lower')})
    # Use real saved Vault stock; only an ordinary one-piece root is in scope.
    target_path=tmp_path/'ordinary.p6fold'
    target_path.write_bytes((Path(__file__).parent/'fixtures'/'vault_overlay_w400_t2_fw25.p6fold').read_bytes())
    target_snapshot=read_project(target_path)['snapshot']
    geometry=api.resolve_saved_ordinary_copy_geometry(target_snapshot,'door')
    model=QuantityModel.from_payload(target_snapshot['quantity']);model.add_version()
    versioned=saved(tmp_path/'versioned.p6fold',{**target_snapshot,'quantity':model.snapshot()})
    versioned_path=tmp_path/'versioned.p6fold'
    before=fingerprint(versioned_path)
    target=dict(target_snapshot=versioned,target_project_path=versioned_path,target_project_sha256=before[0],
                target_part_key='door',resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,
                target_live_snapshot=versioned,target_live_geometry=geometry)
    with pytest.raises(ValueError,match='MANUAL_COPY_UPPER_ORDINARY_TARGET_REQUIRED'):
        api.verify_saved_endcap_marking_copy(source_group_id=choice,source=binding,target=target)
    assert fingerprint(versioned_path)==before
    print('legacy unowned upper, actual multi-Bay, other panel, source version and actual two-version destination rejected')


from tests.test_issue3414_saved_c_copy_target import ordinary_donors, source_args


@pytest.mark.parametrize('source_key,label,kind', [('door','門板','l'), ('base_plate','底板','line')])
def test_native_ordinary_to_upper(actual_sources, ordinary_donors, source_key, label, kind, tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    from tests.test_issue3414_upper_panel_marking import _button, _dialogs, _check
    from tests.test_issue3414_saved_c_divider_marking import _bytes
    errors = _dialogs(monkeypatch)
    donor_path, donor_snapshot, source_mark = ordinary_donors[source_key]
    donor_file = tmp_path/'donor.p6fold'
    donor_file.write_bytes(donor_path.read_bytes())
    if kind == 'l':
        donor_snapshot = read_project(donor_file)['snapshot']
        g = api.resolve_saved_ordinary_copy_geometry(donor_snapshot,source_key)
        r = api.open_selected_ordinary_marking_modal_source(donor_snapshot,g,source_key)
        draft = api.open_workspace_owner_marking_draft(donor_snapshot,r)
        p = r.context.render_data.material.representative_point()
        source_mark = api.create_physical_sheet_mark(r,draft.saved_marks,tool='l',center=Vec2(p.x+15,p.y),arm_x=4,arm_y=6)
        update = api.prepare_workspace_owner_marking_commit(donor_snapshot,draft,r,(*draft.saved_marks,source_mark))
        donor_snapshot = saved(donor_file,{**donor_snapshot,api.ROOT_MARKING_STORE_KEY:apply_workspace_owner_marking_commit(donor_snapshot,update,r)})
    original = donor_file.read_bytes()
    choices = api.list_saved_endcap_marking_copy_candidates(source_args((donor_file,donor_snapshot,source_mark),source_key))
    choice = next(row for row in choices if row[1]==kind)
    mark_count = 2 if kind=='l' else 1
    initial = tmp_path/'input.p6fold'
    saved(initial, actual_sources[0][0])
    root = tk.Tk(); root.geometry('1400x900+0+0')
    try:
        host = Phase6PrimaryApplication(root)
        app = host.fold_designer_app
        def load(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            app.project_file_menu.invoke(0); root.update()
            assert not errors and host.project_controller.project_path == str(path), errors
        def save(name):
            path = tmp_path/(name+'.p6fold')
            monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(path))
            app.project_file_menu.invoke(2); root.update()
            assert path.is_file() and not errors, errors
            return path, read_project(path)['snapshot']
        def current():
            return current_workspace_marking_source(app,host=host), app._phase6_resolve_manufacturing_geometry()
        def export(folder):
            snapshot, geometry = current()
            return api.save_selected_resolved_manufacturing_dxf(snapshot,geometry,{'door':True},folder,read_current_owner_source=current)
        def open_editor():
            app.activate_part(KEY); root.update()
            host.open_part_hole_editor(KEY); root.update()
            old = host.last_unified_hole_editor
            _button(old,'打標').invoke(); root.update()
            w = host.last_unified_hole_editor
            assert not errors and not old.winfo_exists() and w.winfo_exists(),errors
            cb = w._manual_marking_place
            st = dict(zip(cb.__code__.co_freevars,(c.cell_contents for c in cb.__closure__)))['s']
            return w, st
        load(initial)
        target_path, target_snapshot = save('target')
        load(target_path)
        before = export(tmp_path/'before'); _check(before[KEY],0)
        before_files = _bytes(tmp_path/'before')
        old_target = fingerprint(target_path)
        w,state = open_editor()
        opened = state.manual_marking_draft
        assert opened.output_capability=='verified_normal' and opened.owner_id
        assert state.manual_mark_copy_button.winfo_ismapped(), 'verified upper panel copy control hidden'
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(donor_file))
        monkeypatch.setattr(simpledialog,'askstring',lambda *a,**kw:label)
        monkeypatch.setattr(simpledialog,'askinteger',lambda *a,**kw:choices.index(choice)+1)
        state.manual_mark_copy_button.invoke(); root.update()
        assert '點選目標' in state.manual_mark_status.cget('text'),state.manual_mark_status.cget('text')
        p=opened.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(p.x+25,p.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y)); root.update()
        copied,=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert copied != source_mark
        if kind=='l':
            assert api.group_parameters(copied)['group_id']!=api.group_parameters(source_mark)['group_id']
            assert {k:v for k,v in api.group_parameters(copied).items() if k!='group_id'}=={k:v for k,v in api.group_parameters(source_mark).items() if k!='group_id'}
        else:
            assert copied.source_params==source_mark.source_params
        donor_file.write_bytes(original+b'\n'); drift=fingerprint(donor_file)
        _actual_editor_confirm(w); root.update()
        assert w.winfo_exists() and ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors,errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert fingerprint(donor_file)==drift and fingerprint(target_path)==old_target
        assert _bytes(tmp_path/'before')==before_files
        assert api.read_workspace_marking_owner_record(current()[0],opened.owner_id) is None
        print('late donor change rejected at true Confirm:',errors,'old DXFs',before_files,flush=True)
        errors.clear(); donor_file.write_bytes(original)
        target_bytes=target_path.read_bytes(); target_path.write_bytes(target_bytes+b'\n'); drift=fingerprint(target_path)
        _actual_editor_confirm(w); root.update()
        assert w.winfo_exists() and ("跨板打標無法確認", "目標專案儲存後已變更。請重開目標專案。") in errors,errors
        assert 'MANUAL_COPY_TARGET_SAVED_SOURCE_CHANGED' not in str(errors)
        assert fingerprint(target_path)==drift and _bytes(tmp_path/'before')==before_files
        assert api.read_workspace_marking_owner_record(current()[0],opened.owner_id) is None
        print('late target bytes rejected:',errors,flush=True)
        errors.clear(); target_path.write_bytes(target_bytes)
        _actual_editor_confirm(w); root.update()
        assert not w.winfo_exists() and not errors,errors
        final_path, final=save('copied'); load(final_path)
        assert api.resolve_saved_upper_panel_marking_owner(final,KEY)==opened.owner_id
        assert api.read_workspace_marking_owner_record(final,opened.owner_id)['features']==(copied,)
        after=export(tmp_path/'after'); _check(after[KEY],mark_count)
        single=tmp_path/'single.dxf'
        api.save_confirmed_workspace_owner_marking_dxf(KEY,single,read_current=current)
        _check(single,mark_count)
        layers={'CUTTING','BEND','BLIND_HOLE'}
        assert _raw(before[KEY],layers)==_raw(after[KEY],layers)
        assert _raw(single,layers|{'MARKING'})==_raw(after[KEY],layers|{'MARKING'})
        assert set(before)==set(after)
        for key in before:
            if key!=KEY:
                assert _raw(before[key],layers|{'MARKING'})==_raw(after[key],layers|{'MARKING'}),key
        assert _bytes(tmp_path/'before')==before_files and donor_file.read_bytes()==original
        print('native',source_key,f'-> upper: Main picker/Confirm/Save/Open; 1 CUTTING 4 BEND {mark_count} MARKING; single DXF parity; other rows unchanged',flush=True)
    finally:
        root.destroy()


def test_ordinary_to_upper_engine_retired_owner(actual_sources,ordinary_donors,tmp_path):
    s,_,g=actual_sources[0]
    path=tmp_path/'target.p6fold'; s=saved(path,s)
    opened=api.open_selected_ordinary_marking_modal_source(s,g,KEY)
    source=source_args(ordinary_donors['door'],'door')
    choice,=api.list_saved_endcap_marking_copy_groups(source)
    def target(snapshot,geometry,receipt):
        return dict(target_snapshot=snapshot,target_project_path=path,target_project_sha256=fingerprint(path)[0],
                    target_part_key=KEY,target_live_snapshot=snapshot,target_live_geometry=geometry,
                    resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry,target_opened_receipt=receipt)
    def verify(t, donor=source):
        return api.verify_saved_endcap_marking_copy(source_group_id=choice,source=donor,target=t)
    t=target(s,g,opened)
    assert verify(t)[1].owner_id==opened.owner_id
    before=api.save_selected_resolved_manufacturing_dxf(s,g,{'door':True},tmp_path/'before')[KEY]
    old_dxf=fingerprint(Path(before)); old_project=fingerprint(path)
    for invalid in ({**source,'source_part_key':'head'},{**source,'source_version_id':'quantity-v1'}):
        with pytest.raises(ValueError,match='MANUAL_COPY_UPPER_ORDINARY_SOURCE_REQUIRED'):
            verify(t,invalid)
    with pytest.raises(ValueError,match='MANUAL_COPY_TARGET_EDITOR_SESSION_STALE'):
        verify({**t,'target_opened_receipt':None})
    assert fingerprint(path)==old_project and fingerprint(Path(before))==old_dxf
    door=deepcopy(bay(s)['door_state'])
    removed=replace_door(s,{**door,'inner_doors':[]})
    rebuilt=replace_door(removed,door)
    rebuilt=api.project_receiving_bay_legacy_aliases(rebuilt,set_index=0,bay_index=0)
    rebuilt=saved(path,rebuilt)
    _,rg=api.resolve_saved_receiving_upper_panel_source(rebuilt,KEY)
    fresh=api.open_selected_ordinary_marking_modal_source(rebuilt,rg,KEY)
    assert fresh.owner_id!=opened.owner_id and fresh.source_sha256==opened.source_sha256
    rebound=target(rebuilt,rg,opened); replacement=fingerprint(path)
    with pytest.raises(ValueError,match='MANUAL_COPY_TARGET_EDITOR_SESSION_STALE'):
        verify(rebound)
    assert verify({**rebound,'target_opened_receipt':fresh})[1].owner_id==fresh.owner_id
    assert fingerprint(path)==replacement and fingerprint(Path(before))==old_dxf
    print('same path and stock, retired upper owner rejected; fresh accepted; old DXF',old_dxf,flush=True)


def test_explicit_saved_upper_panel_donor_after_bay_resize(tmp_path):
    """An unchanged, explicitly identified donor does not grant multi-Bay output."""
    from dataclasses import replace
    from ae_engine.operator_manual_marking_groups import group_parameters
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ezdxf.lldxf.tagwriter import TagCollector
    from tests.test_issue3414_upper_panel_owner import physical
    fixture = Path(__file__).parent/'fixtures/issue3414_r5_single_bay_top_frame.p6fold'
    assert sha256(fixture.read_bytes()).hexdigest() == '7efab714e67c71556d46fd499626b0cbd4881a7e9f181194126459bdafa86d06'
    source = read_project(fixture)['snapshot']
    owner, geom = api.resolve_saved_receiving_upper_panel_source(source, KEY)
    opened = api.open_selected_ordinary_marking_modal_source(source, geom, KEY)
    point = opened.context.render_data.material.representative_point()
    mark = api.create_physical_sheet_mark(opened, (), tool='l',
        center=Vec2(point.x,point.y),arm_x=4,arm_y=6)
    single_path=tmp_path/'single-marked.p6fold'
    single=saved(single_path,confirm_source(source,(mark,),geom))
    assert len(api.list_saved_endcap_marking_copy_candidates(bind(single_path)))==1
    resized=deepcopy(single)
    resized['receiving_layout']=api.resize_receiving_operator_topology_with_removed_ids(
        resized['receiving_layout'],set_index=0,bay_count=2)[0]
    donor_path=tmp_path/'two-bay-marked.p6fold'
    donor=saved(donor_path,resized)
    a,b=upper_receipt(donor),upper_receipt(donor,1)
    assert a==owner and a.owner_id!=b.owner_id
    original_stock,current_stock=physical(single),physical(donor)
    assert original_stock.material.equals(current_stock.material)
    assert original_stock.scene==current_stock.scene
    assert original_stock.fold_guides==current_stock.fold_guides
    assert original_stock.unfolded_topology==current_stock.unfolded_topology
    assert donor[api.ROOT_MARKING_STORE_KEY]==single[api.ROOT_MARKING_STORE_KEY]
    assert api.read_workspace_marking_owner_record(donor,a.owner_id)['features']==(mark,)
    assert api.read_workspace_marking_owner_record(donor,b.owner_id) is None
    src={**bind(donor_path),'source_owner_receipt':a}
    before_donor=fingerprint(donor_path)
    with pytest.raises(ValueError,match='PHYSICAL_MARKING_DURABLE_OWNER_REQUIRED'):
        api.list_saved_endcap_marking_copy_candidates(bind(donor_path))
    choice,kind,*_=api.list_saved_endcap_marking_copy_candidates(src)[0]
    assert kind=='l'
    assert api.list_saved_upper_panel_marking_copy_owners(
        source_snapshot=donor,source_project_path=donor_path,
        source_project_sha256=src['source_project_sha256'])==(a,)
    with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_MISSING'):
        api.list_saved_endcap_marking_copy_candidates({**src,'source_owner_receipt':b})
    with pytest.raises(ValueError,match='UPPER_PANEL_OWNER_STALE'):
        api.list_saved_endcap_marking_copy_candidates({**src,'source_owner_receipt':replace(b,owner_id=a.owner_id)})
    with pytest.raises(ValueError,match='UPPER_PANEL_MARKING_SCOPE_UNSUPPORTED'):
        api.require_existing_normal_owner_marking_route(donor,{'door':True},ordinary=True)
    # The ordinary public stock proof must also keep its original singleton gate.
    with pytest.raises(ValueError,match='RECEIVING_UPPER_PANEL_SAVED_SCOPE_UNSUPPORTED'):
        api.require_saved_receiving_upper_panel_source(
            donor,api.selected_normal_marking_inventory(KEY,current_stock),KEY,expected_owner=a)
    # A genuine edit of an unrelated sibling must not rebind the donor.
    sibling_layout,sibling_dirty=api.apply_receiving_bay_dimensions(
        donor['receiving_layout'],0,(1,),width=900,height=1600,depth=350,expected_count=1)
    sibling_path=tmp_path/'sibling-width-900.p6fold'
    sibling=saved(sibling_path,{**donor,'receiving_layout':sibling_layout})
    assert sibling_dirty==(b.bay_id,) and upper_receipt(sibling)==a
    assert physical(sibling).scene==current_stock.scene
    sibling_rows=api.list_saved_endcap_marking_copy_candidates({**bind(sibling_path),'source_owner_receipt':a})
    assert len(sibling_rows)==1 and sibling_rows[0][1]==kind
    changed_layout,dirty=api.apply_receiving_bay_dimensions(
        donor['receiving_layout'],0,(0,),width=900,height=1600,depth=350,expected_count=1)
    assert dirty==(a.bay_id,)
    changed_path=tmp_path/'changed-donor-stock.p6fold'
    changed=saved(changed_path,{**donor,'receiving_layout':changed_layout})
    assert upper_receipt(changed)==a
    with pytest.raises(ValueError,match='ROOT_MARKING_SOURCE_STALE'):
        api.list_saved_endcap_marking_copy_candidates({**bind(changed_path),'source_owner_receipt':a})
    # A legitimate ordinary hole edit preserves the occupant but changes stock.
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    feature=CircleFeature(10.,FeatureAnchor.PANEL_CENTER,Vec2(0,0))
    holed=deepcopy(donor)
    holed['receiving_layout']=api.edit_receiving_shared_setting(
        holed['receiving_layout'],set_index=0,bay_index=0,kind='inner_door_features',value={KEY:[feature]})
    holed.setdefault('part_features',{})[KEY]=[feature]
    holed['workspace'].setdefault('part_features',{})[KEY]=[feature]
    hole_path=tmp_path/'changed-hole.p6fold'; hole=saved(hole_path,holed)
    assert upper_receipt(hole)==a
    with pytest.raises(ValueError,match='ROOT_MARKING_SOURCE_STALE'):
        api.list_saved_endcap_marking_copy_candidates({**bind(hole_path),'source_owner_receipt':a})
    # Retire and reinstate the same physical slot through the public owner transaction.
    old_door=deepcopy(bay(donor)['door_state'])
    retired=replace_door(donor,{**old_door,'inner_doors':[]})
    readded=saved(tmp_path/'retired-recreated.p6fold',replace_door(retired,old_door))
    assert upper_receipt(readded).owner_id!=a.owner_id
    with pytest.raises(ValueError,match='UPPER_PANEL_OWNER_STALE'):
        api.list_saved_endcap_marking_copy_candidates({
            **bind(tmp_path/'retired-recreated.p6fold'),'source_owner_receipt':a})
    from tests.test_issue2517_receiving_nfb_csv_candidate_public_api import _source as nfb_source
    nfb=deepcopy(donor)
    nfb['receiving_layout']=api.apply_receiving_nfb_csv_candidate(
        nfb['receiving_layout'],set_index=0,bay_indices=(0,),source=nfb_source())
    nfb_path=tmp_path/'nfb.p6fold'; saved(nfb_path,nfb)
    nfb_before=fingerprint(nfb_path)
    with pytest.raises(ValueError,match='RECEIVING_UPPER_PANEL_SAVED_FEATURE_SCOPE_UNSUPPORTED'):
        api.list_saved_endcap_marking_copy_candidates({**bind(nfb_path),'source_owner_receipt':a})
    assert fingerprint(nfb_path)==nfb_before
    target_path=tmp_path/'target.p6fold'
    target=saved(target_path,read_project(Path(__file__).parent/'fixtures/vault_overlay_w400_t2_fw25.p6fold')['snapshot'])
    target_geom=api.resolve_saved_ordinary_copy_geometry(target,'door')
    target_open=api.open_selected_ordinary_marking_modal_source(target,target_geom,'door')
    request=dict(target_snapshot=target,target_project_path=target_path,
        target_project_sha256=sha256(target_path.read_bytes()).hexdigest(),target_part_key='door',
        target_live_snapshot=target,target_live_geometry=target_geom,target_opened_receipt=target_open,
        resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    old=Path(api.save_selected_resolved_manufacturing_dxf(target,target_geom,{'door':True},tmp_path/'plain')['door'])
    before_old=fingerprint(old)
    rewritten_path=tmp_path/'resigned-donor.p6fold'
    rewritten_path.write_bytes(donor_path.read_bytes()+b'\n')
    rewritten={**bind(rewritten_path),'source_owner_receipt':a}
    with pytest.raises(ValueError,match='MANUAL_COPY_SOURCE_GROUP_AMBIGUOUS'):
        api.verify_saved_endcap_marking_copy(source_group_id=choice,source=rewritten,target=request)
    assert fingerprint(old)==before_old
    point=target_open.context.render_data.material.representative_point()
    clone=api.place_saved_endcap_marking_copy(source_group_id=choice,source=src,target=request,
        target_features=(),target_position=Vec2(point.x,point.y))
    assert group_parameters(clone)['group_id']!=group_parameters(mark)['group_id']
    workspace=Phase6DesignerWorkspace.from_snapshot(target)
    update=api.prepare_workspace_initial_owner_marking_commit(target,target_open,target_open,(clone,))
    assert workspace.commit_owner_marking_update(update,model=target['model'],read_current_receipt=lambda:target_open)
    copied=saved(tmp_path/'copied.p6fold',{**target,'workspace':workspace.snapshot()})
    new_geom=api.resolve_saved_ordinary_copy_geometry(copied,'door')
    new_receipt=api.open_selected_ordinary_marking_modal_source(copied,new_geom,'door')
    assert api.open_workspace_owner_marking_draft(copied,new_receipt).saved_marks==(clone,)
    new=Path(api.save_selected_resolved_manufacturing_dxf(copied,new_geom,{'door':True},tmp_path/'marked',
        read_current_owner_source=lambda:(copied,new_geom))['door'])
    before,after=ezdxf.readfile(old),ezdxf.readfile(new)
    def tags(doc):
        return [tuple((tag.code,tag.value) for tag in TagCollector.dxftags(ent,dxfversion=doc.dxfversion)
            if tag.code not in (5,330)) for ent in doc.modelspace() if ent.dxf.layer!='MARKING']
    assert before.units==after.units==4 and not before.audit().errors and not after.audit().errors
    assert tags(before)==tags(after)
    assert len(after.modelspace().query('*[layer=="MARKING"]'))==len(before.modelspace().query('*[layer=="MARKING"]'))+2
    assert fingerprint(old)==before_old and fingerprint(donor_path)==before_donor



def test_native_explicit_saved_upper_panel_donor_dialog_to_ordinary_door(tmp_path, monkeypatch):
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source
    fixture=Path(__file__).parent/'fixtures/issue3414_r5_single_bay_top_frame.p6fold'
    source=read_project(fixture)['snapshot']
    source_owner,source_geom=api.resolve_saved_receiving_upper_panel_source(source,KEY)
    source_receipt=api.open_selected_ordinary_marking_modal_source(source,source_geom,KEY)
    pt=source_receipt.context.render_data.material.representative_point()
    mark=api.create_physical_sheet_mark(source_receipt,(),tool='l',center=Vec2(pt.x,pt.y),arm_x=4,arm_y=6)
    marked=saved(tmp_path/'single.p6fold',confirm_source(source,(mark,),source_geom))
    resized=deepcopy(marked)
    resized['receiving_layout']=api.resize_receiving_operator_topology_with_removed_ids(
        resized['receiving_layout'],set_index=0,bay_count=2)[0]
    donor_path=tmp_path/'multi-bay-donor.p6fold'; donor=saved(donor_path,resized)
    assert upper_receipt(donor)==source_owner
    assert upper_receipt(donor,1).owner_id!=source_owner.owner_id
    donor_bytes=donor_path.read_bytes()
    target_path=tmp_path/'ordinary.p6fold'
    target_path.write_bytes((Path(__file__).parent/'fixtures/vault_overlay_w400_t2_fw25.p6fold').read_bytes())
    failures=[];dialogs=[]
    monkeypatch.setattr(messagebox,'showerror',lambda title,text,**kw:failures.append((title,text)))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    root=tk.Tk();root.geometry('1400x900+0+0')
    try:
        host=Phase6PrimaryApplication(root);app=host.fold_designer_app;menu=app.project_file_menu
        def load(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            menu.invoke(0);root.update()
            assert host.project_controller.project_path==str(path) and not failures,failures
        def export(folder):
            folder.mkdir()
            for role in ('z','head','tail','door','base_plate','ib','ib_door'):
                getattr(host,f'export_{role}_var').set(role=='door')
            monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(folder))
            export_selected_dxf(host);root.update()
            assert not failures,failures
            out,=tuple(folder.glob('*.dxf'))
            doc=ezdxf.readfile(out);assert doc.units==4 and not doc.audit().errors
            return out
        load(target_path)
        old=export(tmp_path/'plain');old_fingerprint=fingerprint(old)
        old_project=fingerprint(target_path)
        app.activate_part('door');root.update()
        modal=host.open_part_hole_editor('door');root.update()
        cb=modal._manual_marking_place
        state=dict(zip(cb.__code__.co_freevars,(c.cell_contents for c in cb.__closure__)))['s']
        opened=state.manual_marking_draft
        before_live=deepcopy(current_workspace_marking_source(app))
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(donor_path))
        monkeypatch.setattr(simpledialog,'askstring',lambda *a,**kw:'上層內門面板')
        def pick(title,prompt,**kw):
            dialogs.append((title,prompt))
            return 1
        monkeypatch.setattr(simpledialog,'askinteger',pick)
        state.manual_mark_copy_button.invoke();root.update()
        owner_dialogs = [prompt for title,prompt in dialogs if title == '選擇來源套／連']
        assert owner_dialogs == ['明確選擇已存來源實體：\n1. 第1套／第1連：上層內門面板'], dialogs
        assert all(identity not in owner_dialogs[0] for identity in
                   (source_owner.set_id, source_owner.bay_id, source_owner.owner_id))
        assert '點選目標' in state.manual_mark_status.cget('text'),state.manual_mark_status.cget('text')
        pt=opened.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(pt.x,pt.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y));root.update()
        clone,=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        assert api.group_parameters(clone)['group_id']!=api.group_parameters(mark)['group_id']
        donor_path.write_bytes(donor_bytes+b'\n')
        _actual_editor_confirm(modal);root.update()
        assert modal.winfo_exists() and ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in failures,failures
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(failures)
        assert current_workspace_marking_source(app)==before_live
        assert fingerprint(old)==old_fingerprint and fingerprint(target_path)==old_project
        failures.clear();donor_path.write_bytes(donor_bytes)
        donor_fingerprint=fingerprint(donor_path)
        _actual_editor_confirm(modal);root.update()
        assert not modal.winfo_exists() and not failures,failures
        final_path=tmp_path/'copied.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(final_path))
        menu.invoke(2);root.update();assert final_path.is_file() and not failures,failures
        load(final_path)
        final=read_project(final_path)['snapshot']
        owner=api.resolve_workspace_physical_root_owner(final,'door')
        assert api.read_workspace_marking_owner_record(final,owner)['features']==(clone,)
        new=export(tmp_path/'marked')
        assert _raw(old,{'CUTTING','BEND','BLIND_HOLE'})==_raw(new,{'CUTTING','BEND','BLIND_HOLE'})
        before,after=_raw(old,{'MARKING'}),_raw(new,{'MARKING'})
        assert after[:len(before)]==before and len(after)-len(before)==2
        assert fingerprint(old)==old_fingerprint and fingerprint(target_path)==old_project
        assert fingerprint(donor_path)==donor_fingerprint
    finally:
        root.destroy()

@pytest.mark.parametrize('key', ('head', 'tail'))
@pytest.mark.parametrize('multi_bay', (False, True))
def test_saved_upper_panel_copy_to_verified_vault_endcap(key, multi_bay, tmp_path):
    """Only the already verified ordinary Vault target; no new manufacturing lane."""
    from dataclasses import replace
    from ae_engine.operator_manual_marking_groups import group_parameters
    from phase6_designer_workspace import Phase6DesignerWorkspace
    from ezdxf.lldxf.tagwriter import TagCollector

    root = Path(__file__).parent / 'fixtures'
    donor_input = root / 'issue3414_r5_single_bay_top_frame.p6fold'
    source = read_project(donor_input)['snapshot']
    owner, geometry = api.resolve_saved_receiving_upper_panel_source(source, KEY)
    opened = api.open_selected_ordinary_marking_modal_source(source, geometry, KEY)
    point = opened.context.render_data.material.representative_point()
    line = api.create_physical_sheet_mark(opened, (), tool='line', midpoint=Vec2(point.x, point.y), length=5, angle_deg=0)
    group = api.create_physical_sheet_mark(opened, (line,), tool='l', center=Vec2(point.x+15, point.y), arm_x=4, arm_y=6)
    single_path = tmp_path / 'single.p6fold'
    single = saved(single_path, confirm_source(source, (line, group), geometry))
    donor_path = single_path
    donor = single
    if multi_bay:
        changed = deepcopy(single)
        changed['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(
            changed['receiving_layout'], set_index=0, bay_count=2)[0]
        donor_path = tmp_path / 'two-bay.p6fold'
        donor = saved(donor_path, changed)
        assert upper_receipt(donor) == owner and upper_receipt(donor, 1).owner_id != owner.owner_id
        with pytest.raises(ValueError, match='PHYSICAL_MARKING_DURABLE_OWNER_REQUIRED'):
            api.list_saved_endcap_marking_copy_candidates(bind(donor_path))
    binding = {**bind(donor_path), 'source_owner_receipt': upper_receipt(donor)}
    choices = api.list_saved_endcap_marking_copy_candidates(binding)
    assert {row[1] for row in choices} == {'line', 'l'}
    donor_before = fingerprint(donor_path)

    target_path = tmp_path / f'{key}.p6fold'
    target = saved(target_path, read_project(root / 'vault_overlay_w400_t2_fw25.p6fold')['snapshot'])
    target_geom = api.resolve_saved_ordinary_copy_geometry(target, key)
    target_open = api.open_selected_ordinary_marking_modal_source(target, target_geom, key)
    assert target_open.output_capability == 'verified_normal'
    target_request = dict(target_snapshot=target, target_project_path=target_path,
        target_project_sha256=fingerprint(target_path)[0], target_part_key=key,
        target_live_snapshot=target, target_live_geometry=target_geom,
        target_opened_receipt=target_open, resolve_saved_geometry=api.resolve_saved_ordinary_copy_geometry)
    old = Path(api.save_selected_resolved_manufacturing_dxf(target, target_geom, {key: True}, tmp_path/'before')[key])
    before = fingerprint(target_path), fingerprint(old)
    group_id = choices[0][0]
    wrong_open = api.open_selected_ordinary_marking_modal_source(
        target, api.resolve_saved_ordinary_copy_geometry(target, 'door'), 'door')
    for change in ({'target_opened_receipt': None}, {'target_opened_receipt': wrong_open},
                   {'target_part_key': KEY}, {'target_part_key': 'tail' if key=='head' else 'head'},
                   {'target_version_id': 'other'}, {'target_live_snapshot': {**target, 'nfb_config_submitted': True}}):
        with pytest.raises(ValueError, match='MANUAL_COPY_UPPER_ORDINARY_TARGET_REQUIRED'):
            api.verify_saved_endcap_marking_copy(source_group_id=group_id, source=binding,
                                                target={**target_request, **change})
    with pytest.raises(ValueError, match='MANUAL_COPY_TARGET_EDITOR_SESSION_STALE'):
        api.verify_saved_endcap_marking_copy(source_group_id=group_id, source=binding,
            target={**target_request, 'target_opened_receipt': replace(target_open, source_sha256='0'*64)})
    assert (fingerprint(target_path), fingerprint(old)) == before
    p = target_open.context.render_data.material.representative_point()
    copies = []
    for i, (choice, kind, *_) in enumerate(choices):
        with pytest.raises(api.ManualCopyPlacementRejected):
            api.place_saved_endcap_marking_copy(source_group_id=choice, source=binding, target=target_request,
                target_features=tuple(copies), target_position=Vec2(-100000,-100000))
        copied = api.place_saved_endcap_marking_copy(source_group_id=choice, source=binding, target=target_request,
                target_features=tuple(copies), target_position=Vec2(p.x+i*15,p.y))
        if kind == 'l':
            assert group_parameters(copied)['group_id'] != group_parameters(group)['group_id']
        else:
            assert api.is_manual_straight_mark(copied)
        copies.append(copied)
    workspace = Phase6DesignerWorkspace.from_snapshot(target)
    update = api.prepare_workspace_initial_owner_marking_commit(target, target_open, target_open, tuple(copies))
    assert workspace.commit_owner_marking_update(update, model=target['model'], read_current_receipt=lambda:target_open)
    copied_snapshot = saved(tmp_path/'copied.p6fold', {**target, 'workspace':workspace.snapshot()})
    new_geom = api.resolve_saved_ordinary_copy_geometry(copied_snapshot, key)
    new_receipt = api.open_selected_ordinary_marking_modal_source(copied_snapshot, new_geom, key)
    assert new_receipt.owner_id and api.open_workspace_owner_marking_draft(copied_snapshot,new_receipt).saved_marks == tuple(copies)
    new = Path(api.save_selected_resolved_manufacturing_dxf(copied_snapshot,new_geom,{key:True},tmp_path/'after',
        read_current_owner_source=lambda:(copied_snapshot,new_geom))[key])
    old_doc,new_doc = ezdxf.readfile(old),ezdxf.readfile(new)
    for doc in (old_doc,new_doc):
        assert doc.header['$INSUNITS']==4 and not doc.audit().errors
    def nonmark(doc):
        return Counter(tuple((t.code,str(t.value)) for t in TagCollector.dxftags(e) if t.code not in (5,330))
                       for e in doc.modelspace() if e.dxf.layer != 'MARKING')
    assert nonmark(old_doc) == nonmark(new_doc)
    assert len([e for e in new_doc.modelspace() if e.dxf.layer=='MARKING'])==3
    assert fingerprint(donor_path)==donor_before and (fingerprint(target_path),fingerprint(old))==before
    print('verified upper donor to Vault',key,multi_bay,'owner',new_receipt.owner_id,'3 true MARKING, original stock unchanged',flush=True)
@pytest.mark.parametrize('key,multi_bay,kind', [('head', False, 'line'), ('tail', True, 'l')])
def test_native_upper_panel_to_verified_vault_endcap(donor, key, multi_bay, kind, tmp_path, monkeypatch):
    """Real picker and click/Confirm; already-authorized stock and other sheets unchanged."""
    from gui import Phase6PrimaryApplication
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    donor_path, donor_snapshot, donor_marks = donor
    source_path = tmp_path/'source.p6fold'
    if multi_bay:
        source = deepcopy(donor_snapshot)
        source['receiving_layout'] = api.resize_receiving_operator_topology_with_removed_ids(
            source['receiving_layout'], set_index=0, bay_count=2)[0]
        source = saved(source_path, source)
        assert upper_receipt(source) == upper_receipt(donor_snapshot)
        binding = {**bind(source_path), 'source_owner_receipt':upper_receipt(source)}
    else:
        source_path.write_bytes(donor_path.read_bytes())
        binding = bind(source_path)
    choices = api.list_saved_endcap_marking_copy_candidates(binding)
    choice = next(row for row in choices if row[1]==kind)
    original_bytes=source_path.read_bytes()
    target_input = tmp_path/'target-input.p6fold'
    target_input.write_bytes((Path(__file__).parent/'fixtures/vault_overlay_w400_t2_fw25.p6fold').read_bytes())
    errors=[]
    monkeypatch.setattr(messagebox,'showerror',lambda title,text,**kw:errors.append((title,text)))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**k:None)
    root=tk.Tk(); root.geometry('1400x900+0+0')
    try:
        host=Phase6PrimaryApplication(root); app=host.fold_designer_app; menu=app.project_file_menu
        def load(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path)); menu.invoke(0);root.update()
            assert host.project_controller.project_path==str(path) and not errors,errors
        def save(name):
            path=tmp_path/(name+'.p6fold'); monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(path));menu.invoke(2);root.update()
            assert path.is_file() and not errors,errors;return path,read_project(path)['snapshot']
        def export(name, selected):
            folder=tmp_path/name;folder.mkdir()
            for role in ('z','head','tail','door','base_plate','ib','ib_door'):
                getattr(host,f'export_{role}_var').set(role in selected)
            monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(folder));export_selected_dxf(host);root.update()
            assert not errors,errors
            files=tuple(folder.glob('*.dxf'));assert len(files)==len(selected),files
            for f in files:
                doc=ezdxf.readfile(f);assert doc.header['$INSUNITS']==4 and not doc.audit().errors
            return files
        load(target_input);target_path,target=save('target');load(target_path)
        before,=export('before',(key,)); untouched=export('others-before',tuple(k for k in ('head','tail','door','base_plate') if k!=key))
        before_files={f:fingerprint(f) for f in (before,*untouched)};target_original=fingerprint(target_path)
        app.activate_part(key);root.update();modal=host.open_part_hole_editor(key);root.update()
        cb=modal._manual_marking_place;state=dict(zip(cb.__code__.co_freevars,(c.cell_contents for c in cb.__closure__)))['s']
        opened=state.manual_marking_draft; assert opened.output_capability=='verified_normal' and state.manual_mark_copy_button.winfo_ismapped()
        picked_owner=[]
        def pick_integer(title, prompt, **kw):
            if title=='選擇來源套／連':
                picked_owner.append(prompt);return 1
            return choices.index(choice)+1
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(source_path))
        monkeypatch.setattr(simpledialog,'askstring',lambda *a,**kw:'上層內門面板')
        monkeypatch.setattr(simpledialog,'askinteger',pick_integer)
        state.manual_mark_copy_button.invoke();root.update()
        assert bool(picked_owner)==multi_bay
        if multi_bay:
            assert picked_owner == ['明確選擇已存來源實體：\n1. 第1套／第1連：上層內門面板']
            owner = upper_receipt(source)
            assert all(identity not in picked_owner[0] for identity in
                       (owner.set_id, owner.bay_id, owner.owner_id))
        assert '點選目標' in state.manual_mark_status.cget('text'),(state.manual_mark_status.cget('text'),errors)
        point=opened.context.render_data.material.representative_point()
        x,y=state.canvas_view.transform.world_to_canvas(Vec2(point.x,point.y))
        host.last_hole_editor_canvas.event_generate('<Button-1>',x=round(x),y=round(y));root.update()
        copied,=tuple(f for f in state.live_context.feature_list if api.is_manual_mark(f))
        original=next(m for m in donor_marks if (api.is_manual_straight_mark(m) if kind=='line' else api.is_manual_group(m)))
        if kind=='l':
            assert api.group_parameters(copied)['group_id']!=api.group_parameters(original)['group_id']
            assert {k:v for k,v in api.group_parameters(copied).items() if k!='group_id'}=={k:v for k,v in api.group_parameters(original).items() if k!='group_id'}
        else: assert copied.source_params==original.source_params
        source_path.write_bytes(original_bytes+b'\n'); _actual_editor_confirm(modal);root.update()
        assert modal.winfo_exists() and ("跨板打標無法確認", "來源專案儲存後已變更。請重新選擇來源專案。") in errors,errors
        assert 'MANUAL_COPY_SOURCE_SAVED_SOURCE_CHANGED' not in str(errors)
        assert fingerprint(target_path)==target_original and all(fingerprint(f)==v for f,v in before_files.items())
        errors.clear();source_path.write_bytes(original_bytes); _actual_editor_confirm(modal);root.update()
        assert not modal.winfo_exists() and not errors,errors
        final_path,final=save('copied');load(final_path)
        real_owner=api.resolve_workspace_physical_root_owner(final,key)
        assert real_owner and api.read_workspace_marking_owner_record(final,real_owner)['features']==(copied,)
        after,=export('after',(key,)); others_after=export('others-after',tuple(k for k in ('head','tail','door','base_plate') if k!=key))
        stock_layers={'CUTTING','BEND','BLIND_HOLE'}
        assert _raw(before,stock_layers)==_raw(after,stock_layers)
        assert len(_raw(after,{'MARKING'}))-len(_raw(before,{'MARKING'}))==len(copied.layered_profiles)
        all_layers=stock_layers|{'MARKING','CHECK'}
        assert Counter(repr(_raw(f,all_layers)) for f in untouched)==Counter(repr(_raw(f,all_layers)) for f in others_after)
        # Quantity CHECK labels deliberately avoid the final MARKING obstacles
        # (#1468), so a newly placed mark may move Q1 without changing stock.
        # Prove the full annotated render against the actual normal export;
        # non-quantity CHECK annotations and the quantity value stay unchanged.
        from dataclasses import replace
        from ae_engine.drawing_annotation_layout import annotate_quantity_render_data
        from ae_engine.dxf_serialization import verify_quantity_check_dxf
        from ae_engine.receiving_quantity_versions import QuantityModel
        from ae_engine.sheetmetal_drawing import DrawingScene
        from ezdxf.lldxf.tagwriter import TagCollector
        import re
        def checks(path):
            doc=ezdxf.readfile(path)
            q=[]; other=[]
            for e in doc.modelspace():
                if e.dxf.layer!='CHECK': continue
                if e.dxftype()=='MTEXT' and re.fullmatch(r'[Qq][0-9]+',e.plain_text()):
                    q.append(e.plain_text())
                else:
                    other.append(tuple((t.code,str(t.value)) for t in TagCollector.dxftags(e) if t.code not in (5,330)))
            return q,Counter(other)
        assert checks(before)==checks(after)
        quantity=QuantityModel.from_payload(final['quantity']).selected_piece_count
        assert checks(after)[0]==[f'Q{quantity}']
        current=current_workspace_marking_source(app)
        final_geometry=app._phase6_resolve_manufacturing_geometry()
        evidence=api.read_verified_owner_marking_candidate(current,final_geometry,key)
        original=final_geometry.part(key).render_data
        expected=annotate_quantity_render_data(
            replace(original,scene=DrawingScene([*original.scene.primitives,*evidence.ink])),quantity)
        assert api.verify_saved_part_render_data_dxf(expected,after).ok
        verify_quantity_check_dxf(expected.scene,after)
        assert source_path.read_bytes()==original_bytes and fingerprint(target_path)==target_original
        assert all(fingerprint(f)==v for f,v in before_files.items())
        print('real Main upper panel to',key,'explicit multiBay',multi_bay,'saved owner',real_owner,flush=True)
    finally:
        root.destroy()