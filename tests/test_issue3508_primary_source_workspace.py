"""Real Primary menu/load navigation for confirmed common source (read-only)."""
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import read_project


def _menu_choice(menu, label):
    for i in range(menu.index('end') + 1):
        if menu.type(i) != 'separator' and menu.entrycget(i, 'label') == label:
            menu.invoke(i)
            return
    raise AssertionError(f'missing menu choice {label}')


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_primary_native_open_source_workspace(tmp_path, monkeypatch):
    import gui
    from phase6_project_file import write_project, PROJECT_SCHEMA
    from ae_engine import WirePullBoxSpec
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from dataclasses import replace
    spec = WirePullBoxSpec(637, 411, 223, 3)
    hole = CircleFeature(4, FeatureAnchor.ABSOLUTE_FINISHED_FACE, Vec2(400,260))
    mark = replace(hole, layer='MARKING', diameter=2, offset=Vec2(460,280))
    proposal = api.propose_wire_pull_holes_with_rear_opening(spec, flat_bounds=(400,150,500,210), manual=(("box_body", (hole, mark)),))
    source = api.build_wire_pull_project_snapshot(spec, proposal)
    source_file = Path(write_project(tmp_path/'confirmed.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': source}))
    old_bytes = source_file.read_bytes()
    # Genuine qualified DXFs before the rear opening is introduced.
    from hashlib import sha256
    before = api.build_wire_pull_project_snapshot(spec, api.propose_wire_pull_holes(spec, manual=(("box_body", (hole, mark)),)))
    before_file = write_project(tmp_path/'before.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': before})
    receipt = api.inspect_wire_pull_saved_export(before_file)
    assert receipt.manufacturing_blocker is None
    folder = tmp_path/'dxf'; folder.mkdir()
    assert len(api.save_wire_pull_saved_project_dxf(before_file, folder, expected_source_sha256=receipt.source_sha256)) == 4
    def fingerprints():
        return {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in folder.glob('*.dxf')}
    old_dxf = fingerprints()
    assert len(old_dxf) == 4
    root = tk.Tk()
    errors = []
    def report(*args):
        import traceback
        traceback.print_exception(*args)
        errors.append(args[1])
    root.report_callback_exception = report
    messages = []
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: messages.append(a))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app
        controller = host.project_controller
        workspace = designer.designer_workspace
        menu = designer.baseline_model_combo._phase6_menu
        initial_toplevels = tuple(c for c in root.winfo_children() if isinstance(c,tk.Toplevel))
        print("INITIAL TOPLEVELS", [(str(c), c.title(), c.state()) for c in initial_toplevels])
        print('MODEL OPTIONS', [menu.entrycget(i,'label') for i in range(menu.index('end')+1)])
        # Real primary File > Open.
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(source_file))
        designer.project_file_menu.invoke(0)
        root.update()
        assert not messages and not errors, (messages,errors)
        assert host.fold_designer_app is designer and host.project_controller is controller
        assert designer.designer_workspace is workspace
        assert designer.baseline_model_var.get() == '拉線箱'
        assert controller.committed_snapshot() == source
        assert Path(controller.project_path) == source_file
        assert tuple(workspace.available_parts) == ('box_body','head','tail','lid')
        assert tuple(c for c in root.winfo_children() if isinstance(c,tk.Toplevel)) == initial_toplevels
        geometry = designer._phase6_committed_source_result.geometry
        assert geometry == controller.resolve_committed_source_geometry().geometry
        print('OPEN SAME', controller.project_path, workspace.available_parts)
        assert designer._phase6_3d_display_mode == 'assembly'
        assert tuple(designer.final_scene_view.last_cutting_mesh) == tuple(t for p in geometry.parts for t in p.formed_world_triangles)
        assert tuple(key for _, key in designer.final_scene_view._hole_pick_artists) == tuple(p.part_key for p in geometry.parts)
        print('ASSEMBLY', len(designer.final_scene_view.last_cutting_mesh), 'triangles', len(geometry.joints), 'joints')
        # Select each sheet using the original shared Fold inputs and the same
        # Engine-resolved physical part in the live 3D view.
        for key,label in [('box_body','箱身'),('head','封頭'),('tail','封尾'),('lid','前蓋')]:
            _menu_choice(designer.part_choice_menu,label)
            root.update()
            assert not errors, errors
            assert workspace.active_part == key
            import fold_designer_bridge as bridge
            assert designer._phase6_3d_display_mode == 'single'
            assert bridge._phase6_final_scene_view_request(designer).render_data.visible_part_keys == (key,)
            for axis in ('X', 'Y'):
                expected_rows = tuple(
                    (row['phase6_key'], row['len'], row.get('angle'))
                    for row in getattr(geometry.part(key), axis.lower() + '_profile')
                )
                actual_rows = tuple(
                    (row['phase6_key'], row['len'], row.get('angle'))
                    for row in designer.bend_ui.get_active_dict().get(axis, ())
                )
                assert actual_rows == expected_rows
            print('PART',key,'Fold rows bound to Engine profile')
        _menu_choice(designer.part_choice_menu,'組合體')
        root.update()
        assert not errors, errors
        # Same native File > SaveAs and Open, no separate session.
        target = tmp_path/'saved.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(target))
        designer.project_file_menu.invoke(2)
        root.update()
        assert not messages and not errors,(messages,errors)
        assert read_project(target)['snapshot'] == source
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(target))
        designer.project_file_menu.invoke(0)
        root.update()
        assert not messages and not errors,(messages,errors)
        assert host.project_controller is controller and host.fold_designer_app is designer
        assert designer.designer_workspace is workspace
        assert controller.committed_snapshot() == source and source_file.read_bytes() == old_bytes
        assert api.inspect_wire_pull_saved_export(target).manufacturing_blocker is None
        print('SAVE/OPEN SAME',target)
        from tests.test_issue3508_rear_opening_gui import _assert_main_formal_four_dxfs
        _assert_main_formal_four_dxfs(root, designer, monkeypatch, tmp_path / "formal-dxf")
        assert fingerprints() == old_dxf
        print('NATIVE EXPORT', 'four new DXFs; existing DXF fingerprints unchanged', old_dxf)
        messages.clear()
        assert not designer.remove_part('lid') and not designer.add_part('door')
        assert controller.committed_snapshot() == source
        # Actual three-way native model choice, no second project controller.
        for model in ('金庫型','受電箱','拉線箱','金庫型'):
            _menu_choice(menu,model)
            root.update()
            assert not errors and not messages,(model,errors,messages)
            assert designer.baseline_model_var.get() == model
            assert host.fold_designer_app is designer and host.project_controller is controller
            assert designer.designer_workspace is workspace
            assert tuple(c for c in root.winfo_children() if isinstance(c,tk.Toplevel)) == initial_toplevels
            print('SWITCH',model,'parts',workspace.available_parts,'path',controller.project_path)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires Tk display")
def test_native_side_wall_anchor_uv_add_move_and_reopen(tmp_path, monkeypatch, caplog):
    from collections import Counter
    from hashlib import sha256
    from ezdxf.lldxf.tagwriter import TagCollector
    import ezdxf
    import gui
    from ae_engine import WirePullBoxSpec
    from phase6_project_file import write_project, PROJECT_SCHEMA
    from tkinter import messagebox
    spec=WirePullBoxSpec(637.,1200.,223.,3.)
    original=api.propose_wire_pull_holes(spec)
    initial=api.build_wire_pull_project_snapshot(spec,original)
    source=write_project(tmp_path/'side-anchor.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':initial})
    before=source.read_bytes();root=tk.Tk();root.geometry('1400x900+0+0')
    errors=[];root.report_callback_exception=lambda *a:errors.append(a[-1]);monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a[1]));monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update();app=host.fold_designer_app;controller=host.project_controller
        def open_main(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path));app.project_file_menu.invoke(0);root.update()
            assert not errors,errors
            return app._wire_pull_source_controls
        controls=open_main(source)
        assert controller.committed_snapshot()==initial
        faces={f.face_id:f for f in api.resolve_standard_cabinet_topology(spec).part('box_body').mounting_faces}
        points={k:((faces[k].flat_bounds[0]+faces[k].flat_bounds[2])/2,(faces[k].flat_bounds[1]+faces[k].flat_bounds[3])/2) for k in ('left','right')}
        controls.side_anchor_face.set('左側');controls.side_anchor_face_picker.event_generate('<<ComboboxSelected>>');root.update()
        controls.side_anchor_fields['U'].set(str(faces['left'].flat_bounds[0]));controls.side_anchor_fields['V'].set(str(points['left'][1]))
        controls.side_anchor_add_button.invoke();root.update()
        assert controls._preview is None and '超出所選板面可用材料' in controls.status.get() and source.read_bytes()==before
        made=[]
        for label,k in (('左側','left'),('右側','right')):
            controls.side_anchor_face.set(label);controls.side_anchor_face_picker.event_generate('<<ComboboxSelected>>');root.update()
            for var,value in zip(controls.side_anchor_fields.values(),points[k]):var.set(str(value))
            controls.side_anchor_add_button.invoke();root.update();assert controls._preview is not None,controls.status.get();p=controls._preview[0];assert not p.conflicts
            a=p.additions[-1];assert a.face_id==k and a.face_uv==points[k] and a.xy is None;made.append(a)
            assert controller.committed_snapshot()==initial and source.read_bytes()==before
        direct=api.propose_wire_pull_holes(spec,original.options,additions=tuple(made));assert controls._preview[0]==direct
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('未確認壁虎孔不可到選檔'))
        caplog.clear()
        app.output_export_button.invoke();root.update()
        assert errors and "確認或取消" in str(errors[-1]) and "儲存專案後再出圖" in str(errors[-1])
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" not in str(errors[-1])
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" in caplog.text
        errors.clear();assert source.read_bytes()==before
        controls.side_anchor_group.set(made[0].group_id);controls.side_anchor_group_picker.event_generate('<<ComboboxSelected>>');root.update()
        controls.side_anchor_fields['V'].set(str(points['left'][1]+20.));controls.side_anchor_move_button.invoke();root.update()
        direct=api.propose_wire_pull_holes(spec,original.options,additions=tuple(made),overrides=((made[0].group_id,(points['left'][0],points['left'][1]+20.)),))
        assert controls._preview[0]==direct and controller.committed_snapshot()==initial
        controls.confirm_button.invoke();root.update();snapshot=controller.committed_snapshot();assert snapshot==api.build_wire_pull_project_snapshot(spec,direct),controls.status.get()
        saved_path=tmp_path/'side-anchor-saved.p6fold';monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(saved_path));app.project_file_menu.invoke(2);root.update();assert read_project(saved_path)['snapshot']==snapshot
        saved=saved_path.read_bytes();controls=open_main(saved_path);assert controls._committed_proposal==direct
        assert not controls.side_anchor_group.get() and not controls.side_anchor_face.get() and all(not v.get() for v in controls.side_anchor_fields.values())
        common=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot));assert app._phase6_committed_source_result.geometry==common.geometry
        gui_out=tmp_path/'gui-dxf';gui_out.mkdir();monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(gui_out));app.output_export_button.invoke();root.update();assert len(list(gui_out.glob('*.dxf')))==4,errors
        direct_out=tmp_path/'api-dxf';api.save_wire_pull_saved_project_dxf(saved_path,direct_out,expected_source_sha256=sha256(saved).hexdigest())
        def tags(p):
            d=ezdxf.readfile(p);assert d.units==4 and not d.audit().errors
            return Counter((e.dxftype(),tuple((t.code,t.value) for t in TagCollector.dxftags(e,dxfversion=d.dxfversion) if t.code not in (5,330))) for e in d.modelspace())
        for f in gui_out.glob('*.dxf'):assert tags(f)==tags(direct_out/f.name)
        controls.side_anchor_group.set(made[0].group_id);controls.side_anchor_group_picker.event_generate('<<ComboboxSelected>>');controls.side_anchor_remove_button.invoke();root.update();assert not any(m.group_id==made[0].group_id for m in controls._preview[0].members)
        controls.cancel_button.invoke();root.update();assert controls._committed_proposal==direct and saved_path.read_bytes()==saved and not errors
    finally:root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires Tk display")
def test_three_outer_anchors_real_main(tmp_path, monkeypatch, caplog):
    from collections import Counter
    from dataclasses import replace
    from hashlib import sha256
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    import gui
    from ae_engine import WirePullBoxSpec
    from ae_engine.cabinet_types.wire_pull_holes import HoleDefaults, HoleOptions
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from phase6_project_file import PROJECT_SCHEMA, write_project
    spec=WirePullBoxSpec(637.,1200.,223.,3.)
    manual_hole=CircleFeature(4.,FeatureAnchor.ABSOLUTE_FINISHED_FACE,Vec2(400.,600.),source_type='MANUAL_TEST')
    manual_mark=replace(manual_hole,layer='MARKING',diameter=2.,offset=Vec2(420.,620.))
    options=HoleOptions(HoleDefaults(480.,110.,1000.,100.,150.,1800.))
    initial=api.propose_wire_pull_holes(spec,options,manual=(('box_body',(manual_hole,manual_mark)),))
    source=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':api.build_wire_pull_project_snapshot(spec,initial)})
    before=source.read_bytes()
    snapshot=read_project(source)['snapshot']
    original,_=api.restore_wire_pull_project_snapshot(snapshot)
    root=tk.Tk();root.geometry('1400x900+0+0')
    errors=[]
    root.report_callback_exception=lambda *a:errors.append(a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a[1]))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        app=host.fold_designer_app;controller=host.project_controller
        def open_main(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            app.project_file_menu.invoke(0);root.update()
            assert not errors,errors
            return app._wire_pull_source_controls
        controls=open_main(source)
        assert controller.committed_snapshot()==snapshot
        items=list(controls.side_anchor_face_picker.cget('values'))
        labels={owner:next((v for v in items if word in v),None)
                for owner,word in [('head','封頭'),('tail','封尾'),('lid','蓋')]}
        assert all(labels.values()) and len(set(labels.values()))==3,(items,labels)
        points={'head':(327.5,130.5),'tail':(327.5,120.5),'lid':(317.5,599.)}
        def select_owner(owner):
            controls.side_anchor_face.set(labels[owner])
            controls.side_anchor_face_picker.event_generate('<<ComboboxSelected>>');root.update()
        def point(uv):
            for field,v in zip(controls.side_anchor_fields.values(),uv):field.set(str(v))
        select_owner('head');point((15.,130.5));controls.side_anchor_add_button.invoke();root.update()
        assert controls._preview is None and source.read_bytes()==before and controller.committed_snapshot()==snapshot
        assert '板料' in controls.status.get() or '材' in controls.status.get(),controls.status.get()
        made=[]
        for owner,uv in points.items():
            select_owner(owner);point(uv);controls.side_anchor_add_button.invoke();root.update()
            assert controls._preview is not None,controls.status.get()
            p=controls._preview[0];assert not p.conflicts
            a=p.additions[-1]
            m=next(m for m in p.members if m.group_id==a.group_id)
            assert (a.part_key,a.face_id,a.face_uv,a.xy)==(owner,'outer',uv,None)
            assert (m.part_key,m.face_id,m.feature.diameter)==(owner,'outer',16.)
            made.append(a)
            assert controller.committed_snapshot()==snapshot and source.read_bytes()==before
        assert p.members[:len(original.members)]==original.members and p.manual==original.manual
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('unsaved preview opened DXF chooser'))
        caplog.clear()
        app.output_export_button.invoke();root.update()
        assert errors and "確認或取消" in str(errors[-1]) and "儲存專案後再出圖" in str(errors[-1])
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" not in str(errors[-1])
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" in caplog.text
        errors.clear()
        assert source.read_bytes()==before
        for owner,a in zip(points,made):
            controls.side_anchor_group.set(a.group_id)
            controls.side_anchor_group_picker.event_generate('<<ComboboxSelected>>');root.update()
            assert controls.side_anchor_face.get()==labels[owner]
            assert tuple(float(v.get()) for v in controls.side_anchor_fields.values())==points[owner]
        controls.side_anchor_group.set(made[1].group_id)
        controls.side_anchor_group_picker.event_generate('<<ComboboxSelected>>');root.update()
        point((347.5,120.5));controls.side_anchor_move_button.invoke();root.update()
        expected=api.propose_wire_pull_holes(original.spec,original.options,manual=original.manual,
            additions=tuple(made),overrides=((made[1].group_id,(347.5,120.5)),))
        assert controls._preview[0]==expected and controller.committed_snapshot()==snapshot
        controls.confirm_button.invoke();root.update()
        committed=controller.committed_snapshot();assert committed==api.build_wire_pull_project_snapshot(expected.spec,expected)
        p=tmp_path/'main-saved.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(p))
        app.project_file_menu.invoke(2);root.update();assert read_project(p)['snapshot']==committed
        saved=p.read_bytes()
        controls=open_main(p);assert controls._committed_proposal==expected
        assert not controls.side_anchor_group.get() and not controls.side_anchor_face.get()
        common=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=committed))
        assert app._phase6_committed_source_result.geometry==common.geometry
        gui_out=tmp_path/'main-true-dxf';gui_out.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(gui_out))
        app.output_export_button.invoke();root.update()
        assert set(f.name for f in gui_out.glob('*.dxf'))=={'box_body.dxf','head.dxf','tail.dxf','lid.dxf'},errors
        direct_out=tmp_path/'direct-true-dxf'
        api.save_wire_pull_saved_project_dxf(p,direct_out,expected_source_sha256=sha256(saved).hexdigest())
        def tags(f):
            doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
            return Counter((e.dxftype(),tuple((t.code,t.value) for t in TagCollector.dxftags(e,dxfversion=doc.dxfversion) if t.code not in (5,330))) for e in doc.modelspace())
        for f in gui_out.glob('*.dxf'):assert tags(f)==tags(direct_out/f.name)
        witnesses={f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in gui_out.glob('*.dxf')}
        controls.side_anchor_group.set(made[0].group_id);controls.side_anchor_group_picker.event_generate('<<ComboboxSelected>>');root.update()
        controls.side_anchor_remove_button.invoke();root.update()
        assert not any(m.group_id==made[0].group_id for m in controls._preview[0].members)
        controls.cancel_button.invoke();root.update()
        assert controls._committed_proposal==expected and p.read_bytes()==saved and not errors
        assert {f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in gui_out.glob('*.dxf')}==witnesses
        assert source.read_bytes()==before
    finally:root.destroy()


def test_anchor_owner_error_is_localized_and_specific(caplog):
    from gui_modules.application.wire_pull_operator_copy import side_anchor_error_text
    message=side_anchor_error_text(ValueError('WIRE_PULL_ANCHOR_FACE_REQUIRED'))
    assert '板面' in message and '選' in message and 'WIRE_PULL' not in message
    message=side_anchor_error_text(ValueError('WIRE_PULL_HOLE_ADDITION_OWNER_UNSUPPORTED'))
    assert '板件' in message and ('重新' in message or '核對' in message) and 'WIRE_PULL' not in message
    assert 'WIRE_PULL_HOLE_ADDITION_OWNER_UNSUPPORTED' in caplog.text
    assert '左側或右側' in side_anchor_error_text(ValueError('WIRE_PULL_SIDE_ANCHOR_FACE_REQUIRED'))
    assert '側面' not in side_anchor_error_text(ValueError('UNRECOGNIZED_ANCHOR_SOURCE'))
    assert '板面可用材料' in side_anchor_error_text(ValueError('WIRE_PULL_HOLE_CONFLICT:added:test:head:FACE_MATERIAL_INSUFFICIENT'))


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires Tk display")
def test_rear_world_xy_real_main(tmp_path, monkeypatch, caplog):
    from collections import Counter
    from hashlib import sha256
    import ezdxf,gui
    from ezdxf.lldxf.tagwriter import TagCollector
    from phase6_project_file import PROJECT_SCHEMA,write_project
    from tests.test_issue3508_manual_hole_editor_source import _rear_anchor_legacy_snapshot
    source=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':_rear_anchor_legacy_snapshot()})
    initial=read_project(source)['snapshot'];old_bytes=source.read_bytes()
    original,_=api.restore_wire_pull_project_snapshot(initial)
    root=tk.Tk();root.geometry('1400x900+0+0')
    errors=[]
    root.report_callback_exception=lambda *a:errors.append(a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a[1]))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        app=host.fold_designer_app;controller=host.project_controller
        def open_real(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            app.project_file_menu.invoke(0);root.update();assert not errors,errors
            return app._wire_pull_source_controls
        c=open_real(source);assert controller.committed_snapshot()==initial
        labels=list(c.side_anchor_face_picker.cget('values'))
        rear=next((v for v in labels if ('後' in v or '背' in v) and '封尾' not in v),None)
        assert rear is not None,labels
        def select_rear():
            c.side_anchor_face.set(rear)
            c.side_anchor_face_picker.event_generate('<<ComboboxSelected>>');root.update()
        def group(id):
            c.side_anchor_group.set(id)
            c.side_anchor_group_picker.event_generate('<<ComboboxSelected>>');root.update()
        def point(xy):
            for var,v in zip(c.side_anchor_fields.values(),xy):var.set(str(v))
        c.side_anchor_face.set('左側')
        c.side_anchor_face_picker.event_generate('<<ComboboxSelected>>');root.update()
        assert c.side_anchor_space.get()=='原板 U/V'
        assert tuple(v.get() for v in c.side_anchor_axis_labels.values())==('U','V')
        group('added:mixed-left')
        assert tuple(float(v.get()) for v in c.side_anchor_fields.values())==(132.,600.)
        select_rear()
        assert c.side_anchor_space.get()=='世界 X/Y'
        assert tuple(v.get() for v in c.side_anchor_axis_labels.values())==('X','Y')
        assert {'anchor:bl','anchor:br','anchor:tl','anchor:tr','added:mixed-rear'} <= set(c.side_anchor_group_picker.cget('values'))
        group('anchor:bl')
        assert tuple(float(v.get()) for v in c.side_anchor_fields.values())==(-218.5,-450.)
        point((-198.5,-430.));c.side_anchor_move_button.invoke();root.update()
        assert c._preview is not None and not c._preview[0].conflicts,c.status.get()
        assert api.wire_pull_hole_group_position(c._preview[0],'anchor:bl')==('XY',(-198.5,-430.))
        group('added:mixed-rear')
        assert tuple(float(v.get()) for v in c.side_anchor_fields.values())==(0.,0.)
        point((20.,30.));c.side_anchor_move_button.invoke();root.update()
        assert api.wire_pull_hole_group_position(c._preview[0],'added:mixed-rear')==('XY',(20.,30.))
        select_rear();point((100.,0.));c.side_anchor_add_button.invoke();root.update()
        p=c._preview[0];a=p.additions[-1]
        assert (a.kind,a.face_id,a.xy,a.face_uv,a.part_key)==('anchor','rear',(100.,0.),None,None)
        group('anchor:tr');c.side_anchor_remove_button.invoke();root.update()
        assert not any(m.group_id=='anchor:tr' for m in c._preview[0].members)
        direct=api.propose_wire_pull_holes(original.spec,original.options,manual=original.manual,
            additions=(*original.additions,a),overrides=(*original.overrides,('anchor:bl',(-198.5,-430.)),('added:mixed-rear',(20.,30.))),removed=(*original.removed,'anchor:tr'),sizes=original.sizes)
        assert c._preview[0]==direct and source.read_bytes()==old_bytes and controller.committed_snapshot()==initial
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('unconfirmed preview touched export chooser'))
        caplog.clear()
        app.output_export_button.invoke();root.update()
        assert errors and "確認或取消" in str(errors[-1]) and "儲存專案後再出圖" in str(errors[-1])
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" not in str(errors[-1])
        assert "WIRE_PULL_PRIMARY_UNSAVED_EDIT" in caplog.text
        errors.clear()
        c.confirm_button.invoke();root.update()
        s=controller.committed_snapshot();assert s==api.build_wire_pull_project_snapshot(direct.spec,direct)
        assert s['wire_pull_standard']['additions'][:len(original.additions)]==initial['wire_pull_standard']['additions']
        assert set(s['wire_pull_standard']['additions'][-1])=={'group_id','kind','face_id','xy'}
        saved=tmp_path/'rear-main.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(saved));app.project_file_menu.invoke(2);root.update()
        data=saved.read_bytes();c=open_real(saved);assert c._committed_proposal==direct
        assert read_project(saved)['snapshot']==s and source.read_bytes()==old_bytes
        # Rear source stays selected World XY after Save/Open and group lookup.
        select_rear();group('anchor:bl')
        assert tuple(float(v.get()) for v in c.side_anchor_fields.values())==(-198.5,-430.)
        gui_dir=tmp_path/'gui';gui_dir.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(gui_dir));app.output_export_button.invoke();root.update()
        assert set(p.name for p in gui_dir.glob('*.dxf'))=={'box_body.dxf','head.dxf','tail.dxf','lid.dxf'}
        api_dir=tmp_path/'api';api.save_wire_pull_saved_project_dxf(saved,api_dir,expected_source_sha256=sha256(data).hexdigest())
        def tags(path):
            d=ezdxf.readfile(path);assert d.units==4 and not d.audit().errors
            return Counter((e.dxftype(),tuple((v.code,v.value) for v in TagCollector.dxftags(e,dxfversion=d.dxfversion) if v.code not in (5,330))) for e in d.modelspace())
        for f in gui_dir.glob('*.dxf'):assert tags(f)==tags(api_dir/f.name)
        existing={f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in gui_dir.glob('*.dxf')}
        group('added:mixed-rear');c.side_anchor_remove_button.invoke();root.update()
        assert not any(m.group_id=='added:mixed-rear' for m in c._preview[0].members)
        c.cancel_button.invoke();root.update()
        assert c._committed_proposal==direct and saved.read_bytes()==data and not errors
        assert {f.name:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in gui_dir.glob('*.dxf')}==existing
    finally:root.destroy()


def test_rear_anchor_operator_world_xy_errors(caplog):
    from gui_modules.application.wire_pull_operator_copy import side_anchor_error_text
    for error in ('WIRE_PULL_HOLE_ADDITION_POSITION_INVALID',
                  'WIRE_PULL_HOLE_CONFLICT:anchor:bl:box_body:FACE_MATERIAL_INSUFFICIENT',
                  'could not convert string to float: x', 'UNKNOWN_REAR_ANCHOR_ERROR'):
        assert '世界 X/Y' in side_anchor_error_text(ValueError(error),coordinate_space='XY')
        assert 'U/V' in side_anchor_error_text(ValueError(error))
    assert '後側' in side_anchor_error_text(ValueError('WIRE_PULL_REAR_ANCHOR_FACE_REQUIRED'),coordinate_space='XY')
    assert 'WIRE_PULL_REAR_ANCHOR_FACE_REQUIRED' in caplog.text


@pytest.mark.requires_tk_display
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires Tk display")
def test_six_anchor_faces_real_main_mixed(tmp_path,monkeypatch):
    from collections import Counter
    from hashlib import sha256
    import ezdxf,gui
    from ezdxf.lldxf.tagwriter import TagCollector
    from phase6_project_file import PROJECT_SCHEMA,write_project
    from tests.test_issue3508_manual_hole_editor_source import _rear_anchor_legacy_snapshot
    snapshot=_rear_anchor_legacy_snapshot()
    for owner,uv in [('head',(327.5,130.5)),('tail',(327.5,120.5)),('lid',(317.5,599.))]:
        snapshot=api.edit_wire_pull_anchor_face_source(snapshot,expected_snapshot=snapshot,operation='add',
                    identity=(owner,'outer'),group_id='added:mixed-'+owner,face_uv=uv)
    source=write_project(tmp_path/'original-six.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':snapshot})
    original_bytes=source.read_bytes();source_sha=sha256(original_bytes).hexdigest()
    snap=read_project(source)['snapshot'];proposal,_=api.restore_wire_pull_project_snapshot(snap)
    expected={('box_body','rear'),('box_body','left'),('box_body','right'),('head','outer'),('tail','outer'),('lid','outer')}
    actual={(m.part_key,m.face_id) for m in proposal.members if m.kind=='anchor'}
    assert actual==expected
    root=tk.Tk();root.geometry('1400x900+0+0')
    errors=[]
    root.report_callback_exception=lambda *a:errors.append(a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a[1]))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        app=host.fold_designer_app;controller=host.project_controller
        def open_real(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            app.project_file_menu.invoke(0);root.update()
            assert not errors,errors
            return app._wire_pull_source_controls
        controls=open_real(source);assert controller.committed_snapshot()==snap
        assert len(tuple(controls.side_anchor_face_picker.cget('values')))==6
        for member in (m for m in proposal.members if m.kind=='anchor'):
            controls.side_anchor_group.set(member.group_id)
            controls.side_anchor_group_picker.event_generate('<<ComboboxSelected>>');root.update()
            assert controls._wall_anchor_faces[controls.side_anchor_face.get()]==(member.part_key,member.face_id)
            space,point=api.wire_pull_hole_group_position(proposal,member.group_id)
            assert tuple(float(v.get()) for v in controls.side_anchor_fields.values())==point
            assert controls.side_anchor_space.get()==('世界 X/Y' if space=='XY' else '原板 U/V')
        def move(group,point):
            controls.side_anchor_group.set(group)
            controls.side_anchor_group_picker.event_generate('<<ComboboxSelected>>');root.update()
            for var,v in zip(controls.side_anchor_fields.values(),point):var.set(str(v))
            controls.side_anchor_move_button.invoke();root.update()
            assert controls._preview is not None and not controls._preview[0].conflicts,controls.status.get()
        move('anchor:bl',(-198.5,-430.))
        move('added:mixed-lid',(337.5,599.))
        direct=api.propose_wire_pull_holes(proposal.spec,proposal.options,manual=proposal.manual,
            additions=proposal.additions,overrides=(*proposal.overrides,('anchor:bl',(-198.5,-430.)),('added:mixed-lid',(337.5,599.))),removed=proposal.removed,sizes=proposal.sizes)
        assert controls._preview[0]==direct and controller.committed_snapshot()==snap and source.read_bytes()==original_bytes
        controls.confirm_button.invoke();root.update()
        saved=tmp_path/'six-moved.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(saved));app.project_file_menu.invoke(2);root.update()
        ss=read_project(saved)['snapshot'];assert ss==api.build_wire_pull_project_snapshot(direct.spec,direct)
        assert ss['wire_pull_standard']['additions']==snap['wire_pull_standard']['additions']
        controls=open_real(saved);assert controls._committed_proposal==direct
        out=tmp_path/'main';out.mkdir()
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:str(out));app.output_export_button.invoke();root.update()
        assert not errors and set(f.name for f in out.glob('*.dxf'))=={'box_body.dxf','head.dxf','tail.dxf','lid.dxf'}
        cross=tmp_path/'api';before=tmp_path/'before'
        api.save_wire_pull_saved_project_dxf(saved,cross,expected_source_sha256=sha256(saved.read_bytes()).hexdigest())
        api.save_wire_pull_saved_project_dxf(source,before,expected_source_sha256=source_sha)
        def tags(f):
            doc=ezdxf.readfile(f);assert doc.units==4 and not doc.audit().errors
            return Counter((e.dxftype(),tuple((v.code,v.value) for v in TagCollector.dxftags(e,dxfversion=doc.dxfversion) if v.code not in(5,330))) for e in doc.modelspace())
        assert all(tags(f)==tags(cross/f.name) for f in out.glob('*.dxf'))
        assert tags(out/'head.dxf')==tags(before/'head.dxf') and tags(out/'tail.dxf')==tags(before/'tail.dxf')
        assert tags(out/'box_body.dxf')!=tags(before/'box_body.dxf') and tags(out/'lid.dxf')!=tags(before/'lid.dxf')
        assert source.read_bytes()==original_bytes
    finally:root.destroy()

@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != 'nt' and not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_primary_main_hole_defaults_preview_cancel_confirm_save_open_and_export(tmp_path, monkeypatch):
    from dataclasses import replace
    from hashlib import sha256
    import ezdxf
    import gui
    from ae_engine import WirePullBoxSpec
    from ae_engine.cabinet_types.wire_pull_holes import FIXED_LAYOUT_SPAN_TIERS, HoleDefaults
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from phase6_project_file import PROJECT_SCHEMA, write_project

    from tests.test_issue3508_manual_hole_editor_source import _rear_anchor_legacy_snapshot
    legacy_snapshot = _rear_anchor_legacy_snapshot()
    legacy, _ = api.restore_wire_pull_project_snapshot(legacy_snapshot)
    spec = legacy.spec
    manual = dict(legacy.manual)
    face_snapshot = legacy_snapshot
    for owner, uv in (('head', (327.5, 130.5)), ('tail', (327.5, 120.5)), ('lid', (317.5, 599.))):
        face_snapshot = api.edit_wire_pull_anchor_face_source(
            face_snapshot, expected_snapshot=face_snapshot, operation='add',
            identity=(owner, 'outer'), group_id='added:main-defaults-' + owner, face_uv=uv,
        )
    outer_legacy, _ = api.restore_wire_pull_project_snapshot(face_snapshot)
    rear_anchor = next(member for member in outer_legacy.members if member.kind == 'anchor' and member.face_id == 'rear')
    factory_override = (rear_anchor.group_id, (rear_anchor.world[0] + 20., rear_anchor.world[1]))
    proposal = api.propose_wire_pull_holes(
        spec, replace(outer_legacy.options, fixed_layout=FIXED_LAYOUT_SPAN_TIERS),
        manual=tuple(manual.items()), additions=outer_legacy.additions,
        overrides=(*outer_legacy.overrides, factory_override), removed=outer_legacy.removed, sizes=outer_legacy.sizes,
    )
    assert not proposal.conflicts
    assert proposal.options.defaults == HoleDefaults(480., 110., 1000., 100., 150., 1800.)
    assert {member.face_id for member in proposal.members if member.kind == 'anchor' and member.part_key == 'box_body'} == {'rear', 'left', 'right'}
    assert {(member.part_key, member.face_id) for member in proposal.members if member.kind == 'anchor'} >= {
        ('box_body', 'rear'), ('box_body', 'left'), ('box_body', 'right'),
        ('head', 'outer'), ('tail', 'outer'), ('lid', 'outer'),
    }
    initial = api.build_wire_pull_project_snapshot(spec, proposal)
    source_file = Path(write_project(tmp_path / 'source.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': initial,
    }))
    source_bytes = source_file.read_bytes()
    original_hash = sha256(source_bytes).hexdigest()
    existing_output = tmp_path / 'existing-formal-dxf'
    api.save_wire_pull_saved_project_dxf(
        source_file, existing_output, expected_source_sha256=original_hash,
    )
    original_dxf_fingerprints = {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in existing_output.glob('*.dxf')
    }

    root = tk.Tk()
    root.geometry('1400x900+0+0')
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kwargs: errors.append(args[1]))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kwargs: None)
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        controller = host.project_controller
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kwargs: str(source_file))
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors, errors
        assert controller.committed_snapshot() == initial
        initial_toplevels = tuple(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
        if not app.parameter_settings_window.winfo_viewable():
            app.parameter_lock_button.invoke()
            root.update()
        controls = app._wire_pull_source_controls._hole_defaults_controls
        original_result = app._phase6_committed_source_result
        original_triangles = tuple(t for part in original_result.geometry.parts for t in part.formed_world_triangles)
        assert tuple(child for child in root.winfo_children() if isinstance(child, tk.Toplevel)) == initial_toplevels
        assert controls.frame.winfo_exists() and controls.frame.winfo_viewable()
        assert set(controls.fields) == {
            'fixed_pitch', 'seal_offset', 'anchor_break', 'anchor_near', 'anchor_far', 'anchor_extra',
        }
        assert all(entry.winfo_exists() for entry in controls.entries.values())
        assert '600／1300／1900' in controls.mode_text.get()
        assert '不以該值重算' in controls.mode_text.get()
        assert controller.committed_snapshot()['wire_pull_standard']['options']['fixed_layout'] == FIXED_LAYOUT_SPAN_TIERS

        changed = {
            'fixed_pitch': 350., 'seal_offset': 120., 'anchor_break': 900.,
            'anchor_near': 125., 'anchor_far': 175., 'anchor_extra': 900.,
        }
        for key, value in changed.items():
            controls.fields[key].set(str(value))
        assert controls.preview_button.invoke() == 1
        root.update()
        assert controls._pending is not None
        candidate_result = controls._pending[4]
        assert app._phase6_preview_source_result is candidate_result
        assert candidate_result.geometry != original_result.geometry
        assert app._phase6_committed_source_result is original_result
        candidate_triangles = tuple(t for part in candidate_result.geometry.parts for t in part.formed_world_triangles)
        assert tuple(app.final_scene_view.last_cutting_mesh) == candidate_triangles
        assert controller.committed_snapshot() == initial and source_file.read_bytes() == source_bytes
        export_pickers = []
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kwargs: export_pickers.append(kwargs) or str(existing_output))
        app.output_export_button.invoke()
        root.update()
        assert not export_pickers and errors and '孔位距離仍在預覽' in str(errors[-1])
        assert {path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
                for path in existing_output.glob('*.dxf')} == original_dxf_fingerprints
        errors.clear()
        save_pickers = []
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kwargs: save_pickers.append(kwargs) or str(tmp_path / 'blocked-save.p6fold'))
        app.project_file_menu.invoke(2)
        root.update()
        assert not save_pickers and errors and '孔位距離仍在預覽' in str(errors[-1])
        assert not (tmp_path / 'blocked-save.p6fold').exists() and source_file.read_bytes() == source_bytes
        errors.clear()
        controls.cancel_button.invoke()
        root.update()
        assert controls._pending is None and controller.committed_snapshot() == initial
        assert app._phase6_preview_source_result is None
        assert app._phase6_committed_source_result is original_result
        assert tuple(app.final_scene_view.last_cutting_mesh) == original_triangles
        assert {key: float(value.get()) for key, value in controls.fields.items()} == {
            key: getattr(proposal.options.defaults, key) for key in changed
        }
        controls.fields['anchor_far'].set('nan')
        assert controls.preview_button.invoke() == 0
        root.update()
        assert controls._pending is None and controller.committed_snapshot() == initial
        assert app._phase6_preview_source_result is None and tuple(app.final_scene_view.last_cutting_mesh) == original_triangles
        assert source_file.read_bytes() == source_bytes

        controls.reset_button.invoke()
        root.update()
        factory = api.wire_pull_default_hole_options().defaults
        assert {key: float(value.get()) for key, value in controls.fields.items()} == {
            key: getattr(factory, key) for key in changed
        }
        assert controller.committed_snapshot() == initial
        for key, value in changed.items():
            controls.fields[key].set(str(value))
        controls.preview_button.invoke()
        root.update()
        assert controls._pending is not None and controller.committed_snapshot() == initial
        controls.confirm_button.invoke()
        root.update()
        assert not errors, errors
        committed = controller.committed_snapshot()
        updated, _ = api.restore_wire_pull_project_snapshot(committed)
        assert updated.options.defaults == HoleDefaults(**changed)
        assert updated.options.fixed_layout == FIXED_LAYOUT_SPAN_TIERS
        assert app._phase6_committed_source_result is not original_result
        assert updated.manual == proposal.manual
        assert updated.overrides == proposal.overrides
        assert updated.additions == proposal.additions
        assert updated.removed == proposal.removed and updated.sizes == proposal.sizes
        assert {(member.part_key, member.face_id) for member in updated.members if member.kind == 'anchor'} >= {
            ('box_body', 'rear'), ('box_body', 'left'), ('box_body', 'right'),
            ('head', 'outer'), ('tail', 'outer'), ('lid', 'outer'),
        }
        assert controller.resolve_committed_source_geometry().geometry == app._phase6_committed_source_result.geometry
        assert source_file.read_bytes() == source_bytes

        saved_file = tmp_path / 'saved.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kwargs: str(saved_file))
        app.project_file_menu.invoke(2)
        root.update()
        assert not errors and read_project(saved_file)['snapshot'] == committed
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kwargs: str(saved_file))
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors and controller.committed_snapshot() == committed
        controls = app._wire_pull_source_controls._hole_defaults_controls
        assert {key: float(value.get()) for key, value in controls.fields.items()} == changed
        assert source_file.read_bytes() == source_bytes
        assert sha256(source_file.read_bytes()).hexdigest() == original_hash

        output = tmp_path / 'formal-four-dxf'
        from tests.test_issue3508_rear_opening_gui import _assert_main_formal_four_dxfs
        _assert_main_formal_four_dxfs(root, app, monkeypatch, output)
        assert {path.name for path in output.glob('*.dxf')} == {
            'box_body.dxf', 'head.dxf', 'tail.dxf', 'lid.dxf',
        }
        for path in output.glob('*.dxf'):
            document = ezdxf.readfile(path)
            assert document.units == 4 and not document.audit().errors
        api_output = tmp_path / 'api-four-dxf'
        api.save_wire_pull_saved_project_dxf(
            saved_file, api_output,
            expected_source_sha256=sha256(saved_file.read_bytes()).hexdigest(),
        )
        from collections import Counter
        from ezdxf.lldxf.tagwriter import TagCollector
        def semantic_entities(path):
            document = ezdxf.readfile(path)
            assert document.units == 4 and not document.audit().errors
            return Counter((entity.dxftype(), tuple((tag.code, tag.value) for tag in TagCollector.dxftags(entity, dxfversion=document.dxfversion) if tag.code not in (5, 330))) for entity in document.modelspace())
        for path in output.glob('*.dxf'):
            assert semantic_entities(api_output / path.name) == semantic_entities(path)
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(os.name != 'nt' and not os.environ.get('DISPLAY'), reason='requires Tk display')
def test_primary_main_auto_anchor_faces_preview_cancel_confirm_save_open_and_export(tmp_path, monkeypatch):
    from dataclasses import replace
    from hashlib import sha256
    import ezdxf
    import gui
    from ae_engine import WirePullBoxSpec
    from ae_engine.cabinet_types.wire_pull_holes import FIXED_LAYOUT_SPAN_TIERS, HoleDefaults
    from ae_engine.sheetmetal_feature_core import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from phase6_project_file import PROJECT_SCHEMA, write_project

    from tests.test_issue3508_manual_hole_editor_source import _rear_anchor_legacy_snapshot
    legacy_snapshot = _rear_anchor_legacy_snapshot()
    legacy, _ = api.restore_wire_pull_project_snapshot(legacy_snapshot)
    spec = legacy.spec
    manual = dict(legacy.manual)
    face_snapshot = legacy_snapshot
    outer_legacy, _ = api.restore_wire_pull_project_snapshot(face_snapshot)
    rear_anchor = next(member for member in outer_legacy.members if member.kind == 'anchor' and member.face_id == 'rear')
    factory_override = (rear_anchor.group_id, (rear_anchor.world[0] + 20., rear_anchor.world[1]))
    proposal = api.propose_wire_pull_holes(
        spec, replace(outer_legacy.options, fixed_layout=FIXED_LAYOUT_SPAN_TIERS),
        manual=tuple(manual.items()), additions=outer_legacy.additions,
        overrides=(*outer_legacy.overrides, factory_override), removed=outer_legacy.removed, sizes=outer_legacy.sizes,
    )
    assert not proposal.conflicts
    assert proposal.options.defaults == HoleDefaults(480., 110., 1000., 100., 150., 1800.)
    assert {member.face_id for member in proposal.members if member.kind == 'anchor' and member.part_key == 'box_body'} == {'rear', 'left', 'right'}
    assert {(member.part_key, member.face_id) for member in proposal.members if member.kind == 'anchor'} >= {
        ('box_body', 'rear'), ('box_body', 'left'), ('box_body', 'right'),
    }
    initial = api.build_wire_pull_project_snapshot(spec, proposal)
    source_file = Path(write_project(tmp_path / 'source.p6fold', {
        'schema': PROJECT_SCHEMA, 'snapshot': initial,
    }))
    source_bytes = source_file.read_bytes()
    original_hash = sha256(source_bytes).hexdigest()
    existing_output = tmp_path / 'existing-formal-dxf'
    api.save_wire_pull_saved_project_dxf(
        source_file, existing_output, expected_source_sha256=original_hash,
    )
    original_dxf_fingerprints = {
        path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in existing_output.glob('*.dxf')
    }

    root = tk.Tk()
    root.geometry('1400x900+0+0')
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **kwargs: errors.append(args[1]))
    monkeypatch.setattr(messagebox, 'showinfo', lambda *args, **kwargs: None)
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app
        controller = host.project_controller
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kwargs: str(source_file))
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors, errors
        assert controller.committed_snapshot() == initial
        initial_toplevels = tuple(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
        if not app.parameter_settings_window.winfo_viewable():
            app.parameter_lock_button.invoke()
            root.update()
        controls = app._wire_pull_source_controls._hole_defaults_controls
        original_result = app._phase6_committed_source_result
        original_triangles = tuple(t for part in original_result.geometry.parts for t in part.formed_world_triangles)
        assert tuple(child for child in root.winfo_children() if isinstance(child, tk.Toplevel)) == initial_toplevels
        assert controls.frame.winfo_exists() and controls.frame.winfo_viewable()
        assert set(controls.fields) == {
            'fixed_pitch', 'seal_offset', 'anchor_break', 'anchor_near', 'anchor_far', 'anchor_extra',
        }
        assert set(controls.anchor_face_controls) == {'rear', 'left', 'right', 'head', 'tail', 'lid'}
        assert controls.anchor_face_vars['rear'].get()
        assert not any(controls.anchor_face_vars[key].get() for key in ('left', 'right', 'head', 'tail', 'lid'))
        assert all(entry.winfo_exists() for entry in controls.entries.values())
        assert '600／1300／1900' in controls.mode_text.get()
        assert '不以該值重算' in controls.mode_text.get()
        assert controller.committed_snapshot()['wire_pull_standard']['options']['fixed_layout'] == FIXED_LAYOUT_SPAN_TIERS

        changed = {
            'fixed_pitch': 350., 'seal_offset': 120., 'anchor_break': 900.,
            'anchor_near': 80., 'anchor_far': 100., 'anchor_extra': 900.,
        }
        for key, value in changed.items():
            controls.fields[key].set(str(value))
        for value in controls.anchor_face_vars.values():
            value.set(True)
        assert controls.preview_button.invoke() == 1, controls.status.get()
        root.update()
        assert controls._pending is not None
        candidate_result = controls._pending[4]
        assert app._phase6_preview_source_result is candidate_result
        assert candidate_result.geometry != original_result.geometry
        assert app._phase6_committed_source_result is original_result
        candidate_triangles = tuple(t for part in candidate_result.geometry.parts for t in part.formed_world_triangles)
        assert tuple(app.final_scene_view.last_cutting_mesh) == candidate_triangles
        assert controller.committed_snapshot() == initial and source_file.read_bytes() == source_bytes
        export_pickers = []
        monkeypatch.setattr(filedialog, 'askdirectory', lambda **kwargs: export_pickers.append(kwargs) or str(existing_output))
        app.output_export_button.invoke()
        root.update()
        assert not export_pickers and errors and '孔位距離仍在預覽' in str(errors[-1])
        assert {path.name: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
                for path in existing_output.glob('*.dxf')} == original_dxf_fingerprints
        errors.clear()
        save_pickers = []
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kwargs: save_pickers.append(kwargs) or str(tmp_path / 'blocked-save.p6fold'))
        app.project_file_menu.invoke(2)
        root.update()
        assert not save_pickers and errors and '孔位距離仍在預覽' in str(errors[-1])
        assert not (tmp_path / 'blocked-save.p6fold').exists() and source_file.read_bytes() == source_bytes
        errors.clear()
        controls.cancel_button.invoke()
        root.update()
        assert controls._pending is None and controller.committed_snapshot() == initial
        assert app._phase6_preview_source_result is None
        assert app._phase6_committed_source_result is original_result
        assert tuple(app.final_scene_view.last_cutting_mesh) == original_triangles
        assert {key: float(value.get()) for key, value in controls.fields.items()} == {
            key: getattr(proposal.options.defaults, key) for key in changed
        }
        assert controls.anchor_face_vars['rear'].get()
        assert not any(controls.anchor_face_vars[key].get() for key in ('left', 'right', 'head', 'tail', 'lid'))
        controls.fields['anchor_far'].set('nan')
        assert controls.preview_button.invoke() == 0
        root.update()
        assert controls._pending is None and controller.committed_snapshot() == initial
        assert app._phase6_preview_source_result is None and tuple(app.final_scene_view.last_cutting_mesh) == original_triangles
        assert source_file.read_bytes() == source_bytes

        controls.reset_button.invoke()
        root.update()
        factory = api.wire_pull_default_hole_options().defaults
        assert {key: float(value.get()) for key, value in controls.fields.items()} == {
            key: getattr(factory, key) for key in changed
        }
        assert controller.committed_snapshot() == initial
        for key, value in changed.items():
            controls.fields[key].set(str(value))
        for value in controls.anchor_face_vars.values():
            value.set(True)
        controls.preview_button.invoke()
        root.update()
        assert controls._pending is not None and controller.committed_snapshot() == initial
        controls.confirm_button.invoke()
        root.update()
        assert not errors, errors
        committed = controller.committed_snapshot()
        updated, _ = api.restore_wire_pull_project_snapshot(committed)
        assert updated.options.defaults == HoleDefaults(**changed)
        assert updated.options.fixed_layout == FIXED_LAYOUT_SPAN_TIERS
        expected_auto_faces = (('box_body', 'rear'), ('box_body', 'left'), ('box_body', 'right'),
                               ('head', 'outer'), ('tail', 'outer'), ('lid', 'outer'))
        assert updated.options.anchor_faces == expected_auto_faces
        assert app._phase6_committed_source_result is not original_result
        assert updated.manual == proposal.manual
        assert updated.overrides == proposal.overrides
        assert updated.additions == proposal.additions
        assert updated.removed == proposal.removed and updated.sizes == proposal.sizes
        assert {(member.part_key, member.face_id) for member in updated.members if member.kind == 'anchor'} >= {
            ('box_body', 'rear'), ('box_body', 'left'), ('box_body', 'right'),
            ('head', 'outer'), ('tail', 'outer'), ('lid', 'outer'),
        }
        assert controller.resolve_committed_source_geometry().geometry == app._phase6_committed_source_result.geometry
        assert source_file.read_bytes() == source_bytes

        saved_file = tmp_path / 'saved.p6fold'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kwargs: str(saved_file))
        app.project_file_menu.invoke(2)
        root.update()
        assert not errors and read_project(saved_file)['snapshot'] == committed
        monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kwargs: str(saved_file))
        app.project_file_menu.invoke(0)
        root.update()
        assert not errors and controller.committed_snapshot() == committed
        controls = app._wire_pull_source_controls._hole_defaults_controls
        assert {key: float(value.get()) for key, value in controls.fields.items()} == changed
        assert all(value.get() for value in controls.anchor_face_vars.values())
        assert source_file.read_bytes() == source_bytes
        assert sha256(source_file.read_bytes()).hexdigest() == original_hash

        output = tmp_path / 'formal-four-dxf'
        from tests.test_issue3508_rear_opening_gui import _assert_main_formal_four_dxfs
        _assert_main_formal_four_dxfs(root, app, monkeypatch, output)
        assert {path.name for path in output.glob('*.dxf')} == {
            'box_body.dxf', 'head.dxf', 'tail.dxf', 'lid.dxf',
        }
        for path in output.glob('*.dxf'):
            document = ezdxf.readfile(path)
            assert document.units == 4 and not document.audit().errors
        api_output = tmp_path / 'api-four-dxf'
        api.save_wire_pull_saved_project_dxf(
            saved_file, api_output,
            expected_source_sha256=sha256(saved_file.read_bytes()).hexdigest(),
        )
        from collections import Counter
        from ezdxf.lldxf.tagwriter import TagCollector
        def semantic_entities(path):
            document = ezdxf.readfile(path)
            assert document.units == 4 and not document.audit().errors
            return Counter((entity.dxftype(), tuple((tag.code, tag.value) for tag in TagCollector.dxftags(entity, dxfversion=document.dxfversion) if tag.code not in (5, 330))) for entity in document.modelspace())
        for path in output.glob('*.dxf'):
            assert semantic_entities(api_output / path.name) == semantic_entities(path)
    finally:
        root.destroy()
