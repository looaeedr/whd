"""Native Main verifies persisted shared-strip qualification and one-file export."""
import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from hashlib import sha256
import pytest

from ae_engine import manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_shared_opening_strip_check import StripScrewPlacement
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_left_shared_opening_folded_strip_check import make


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_opens_strip_two_covers_and_shared_screws_without_allowing_dxf(tmp_path, monkeypatch, caplog):
    import gui
    import fold_designer_bridge as bridge

    before=make(25.,3.)
    original=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':before})
    after,check=api.confirm_wire_pull_left_shared_opening_strip_check(before,expected_snapshot=before,
        identity=('box_body','left'),seam_u=130.,strip_thickness_mm=3.,cover_thickness_mm=3.,
        screws=(StripScrewPlacement('a',0,117.,180.,9.,13.,0,5.1),
                StripScrewPlacement('b',1,143.,180.,9.,13.,90,5.1)))
    confirmed=write_project(tmp_path/'strip-check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':after})
    before_bytes=confirmed.read_bytes()
    errors=[]; root=tk.Tk(); callbacks=[]
    root.report_callback_exception=lambda *_a: callbacks.append(_a[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a[1]))
    monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('CHECK reached DXF chooser'))
    try:
        host=gui.Phase6PrimaryApplication(root)
        root.update()
        d=host.fold_designer_app
        def open_(path):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
            d.project_file_menu.invoke(0);root.update()
        open_(original)
        assert host.project_controller.committed_snapshot()==before
        open_(confirmed)
        assert host.project_controller.committed_snapshot()==after and not errors
        result=d._phase6_committed_source_result
        keys=tuple(p.part_key for p in (check.strip,*check.covers))
        assert set(keys)<={key for _,key in d.final_scene_view._hole_pick_artists}
        for part in (check.strip,*check.covers):
            actual=result.geometry.part(part.part_key)
            assert actual.formed_world_triangles==part.world_triangles
            assert actual.render_data.material.equals(part.render_data.material)
        controls=d._wire_pull_source_controls
        assert 'Engine 來源驗證' in controls.status.get()
        assert controls.preview_button.instate(('disabled',))
        assert controls.activate_part(check.strip.part_key)
        root.update()
        assert bridge._phase6_final_scene_view_request(d).render_data.visible_part_keys==(check.strip.part_key,)
        assert d.final_scene_view.last_cutting_material[0].equals(check.strip.render_data.material)
        new=tmp_path/'strip-copy.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(new))
        d.project_file_menu.invoke(2)
        assert read_project(new)['snapshot']==after
        open_(new)
        assert host.project_controller.committed_snapshot()==after
        monkeypatch.setattr(filedialog, 'asksaveasfilename',
                            lambda **kw: pytest.fail('CHECK reached composed DXF chooser'))
        d.output_export_button.invoke();root.update()
        assert '固定條' in errors[-1] and '不可正式出圖' in errors[-1]
        assert 'WIRE_PULL_' not in errors[-1] and 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY' in caplog.text
        assert confirmed.read_bytes()==before_bytes

        bad_payload=json.loads(before_bytes)
        bad_payload['snapshot']['wire_pull_standard']['left_shared_opening_strip_check']['base_sha256']='0'*64
        bad=tmp_path/'bad.p6fold'
        bad.write_text(json.dumps(bad_payload,ensure_ascii=False),encoding='utf-8')
        current=d._phase6_committed_source_result
        open_(bad)
        assert '共開口固定條的板件來源與原專案不一致' in errors[-1]
        assert '重新選擇有效的原始存檔' in errors[-1]
        assert 'WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED' not in errors[-1]
        assert 'WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED' in caplog.text
        assert host.project_controller.committed_snapshot()==after and d._phase6_committed_source_result is current
        assert sha256(confirmed.read_bytes()).hexdigest()==sha256(before_bytes).hexdigest()
        assert not callbacks
        open_(original)
        assert host.project_controller.committed_snapshot()==before
        assert not set(keys)&{key for _,key in d.final_scene_view._hole_pick_artists}
        assert controls.preview_button.instate(('!disabled',))
        assert not callbacks
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_saves_reopens_and_withdraws_explicit_left_strip_profiles(tmp_path, monkeypatch, caplog):
    import gui

    original_snapshot = make(25., 3.)
    original = write_project(tmp_path / 'profile-source.p6fold',
                             {'schema': PROJECT_SCHEMA, 'snapshot': original_snapshot})
    errors = []
    callbacks = []
    root = tk.Tk()
    root.report_callback_exception = lambda *_args: callbacks.append(_args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *args, **_kwargs: errors.append(args[1]))
    try:
        host = gui.Phase6PrimaryApplication(root)
        root.update()
        designer = host.fold_designer_app

        def open_project(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **_kwargs: str(path))
            designer.project_file_menu.invoke(0)
            root.update()

        open_project(original)
        controls = designer._wire_pull_source_controls
        assert host.project_controller.committed_snapshot() == original_snapshot
        controls._select(('box_body', 'left'))
        controls._confirm_face()
        root.update()
        assert controls._mesh_selected_face == controls._confirmed_face == ('box_body', 'left')
        cases = (('L 左折', 48., 12., 'left_shared_opening_l_strip', 1),
                 ('L 右折', 48., 12., 'left_shared_opening_l_strip', 1),
                 ('平板', 50., None, 'left_shared_opening_flat_strip', 0))
        for index, (label, seat, leg, part_key, fold_count) in enumerate(cases):
            controls.strip_axis.set('左右')
            controls.strip_fields['seam'].set('130')
            controls.strip_fields['thickness'].set('2')
            controls.strip_profile.set(label)
            controls.strip_profile_fields['seat'].set(str(seat))
            controls.strip_profile_fields['leg'].set('' if leg is None else str(leg))
            for row, (u, angle) in zip(controls.strip_screw_fields, ((117, 0), (143, 90))):
                for key, value in (('u', u), ('v', 180), ('slot_width', 9),
                                   ('slot_length', 13), ('angle', angle), ('diameter', 5.3)):
                    row[key].set(str(value))

            controls.strip_preview_button.invoke()
            root.update()
            assert controls._strip_pending is not None, controls.status.get()
            controls.strip_confirm_button.invoke()
            root.update()
            candidate = host.project_controller.committed_snapshot()
            assert candidate['wire_pull_standard']['version'] == 40
            check = api.project_wire_pull_left_shared_opening_strip_check_view(candidate)
            assert check.strip.part_key == part_key
            assert len(check.strip.render_data.fold_guides) == fold_count

            saved_path = tmp_path / f'profile-{index}.p6fold'
            monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **_kwargs: str(saved_path))
            designer.project_file_menu.invoke(2)
            root.update()
            reopened = read_project(saved_path)['snapshot']
            assert reopened == candidate
            open_project(saved_path)
            assert host.project_controller.committed_snapshot() == candidate
            assert controls.strip_profile.get() == label

            sentinel_dir = tmp_path / f'protected-{index}'
            sentinel_dir.mkdir()
            sentinel = sentinel_dir / 'existing.dxf'
            sentinel.write_bytes(b'previous DXF bytes')
            old = sentinel.read_bytes(), sentinel.stat().st_mtime_ns
            monkeypatch.setattr(filedialog, 'asksaveasfilename',
                                lambda **_kwargs: pytest.fail('CHECK reached DXF file chooser'))
            monkeypatch.setattr(filedialog, 'askdirectory',
                                lambda **_kwargs: pytest.fail('CHECK reached DXF directory chooser'))
            designer.output_export_button.invoke()
            root.update()
            assert '固定條形狀' in errors[-1] and '不可正式出圖' in errors[-1]
            assert 'WIRE_PULL_' not in errors[-1] and 'WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY' in caplog.text
            assert (sentinel.read_bytes(), sentinel.stat().st_mtime_ns) == old

            controls.strip_remove_button.invoke()
            root.update()
            assert controls._strip_pending is not None, controls.status.get()
            controls.strip_confirm_button.invoke()
            root.update()
            assert host.project_controller.committed_snapshot() == original_snapshot
        assert len(errors) >= len(cases)
        assert all('固定條形狀' in error and '不可正式出圖' in error and 'WIRE_PULL_' not in error for error in errors)
        assert not callbacks
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_operator_creates_cancels_saves_and_withdraws_folded_strip(tmp_path, monkeypatch, caplog):
    _exercise_strip_main(tmp_path, monkeypatch, caplog, vertical=False)


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
def test_main_top_bottom_strip_reopens_and_composes_one_dxf(tmp_path, monkeypatch, caplog):
    _exercise_strip_main(tmp_path, monkeypatch, caplog, vertical=True)


def _exercise_strip_main(tmp_path, monkeypatch, caplog, *, vertical):
    before = make(25., 3.)
    src = write_project(tmp_path/'original.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': before})
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args[-1])
    monkeypatch.setattr(messagebox, 'showerror', lambda *a, **kw: errors.append(a[1]))
    before_bytes = src.read_bytes()
    try:
        host = __import__('gui').Phase6PrimaryApplication(root)
        root.update()
        app = host.fold_designer_app

        def open_project(path):
            monkeypatch.setattr(filedialog, 'askopenfilename', lambda **kw: str(path))
            app.project_file_menu.invoke(0)
            root.update()
            assert not errors

        open_project(src)
        controls = app._wire_pull_source_controls
        app.parameter_lock_button.invoke()
        root.update()
        assert controls._strip_frame.winfo_manager() == 'pack'
        controls.strip_preview_button.invoke()
        assert controls._strip_pending is None

        # Click the original left skin below the aperture in the true assembly.
        from mpl_toolkits.mplot3d import proj3d
        g = app._phase6_committed_source_result.geometry
        face = next(face for face in g.part('box_body').mounting_faces if face.face_id == 'left')
        u0, v0, u1, _ = face.flat_bounds
        point = tuple(o + (u1-u0)/2*u + (75-v0)*v for o,u,v in
                      zip(face.world_origin, face.u_direction, face.v_direction))
        normal = face.outward_normal
        assert api.pick_wire_pull_selectable_face(g, tuple(p+100*n for p,n in zip(point,normal)),
                                                 tuple(-n for n in normal)) == ('box_body','left')
        axis = controls.axis
        axis.view_init(elev=0, azim=270, vertical_axis='y')
        canvas = axis.figure.canvas
        canvas.draw()
        x,y,_ = proj3d.proj_transform(*point, axis.get_proj())
        x,y = axis.transData.transform((x,y))
        widget = canvas.get_tk_widget()
        event = dict(x=round(x), y=widget.winfo_height()-round(y))
        widget.event_generate('<ButtonPress-1>', **event)
        widget.event_generate('<ButtonRelease-1>', **event)
        root.update()
        assert controls._mesh_selected_face == ('box_body','left')
        controls._mesh_confirm_face_button.invoke()
        root.update()
        assert controls._confirmed_face == ('box_body', 'left')
        controls.strip_fields['seam'].set('195' if vertical else '130')
        controls.strip_fields['thickness'].set('3')
        if vertical:
            controls._strip_axis_picker.current(1)
            controls._strip_axis_picker.event_generate('<<ComboboxSelected>>')
            root.update()
        assert controls.strip_axis.get()==('上下' if vertical else '左右')
        rows = (((130,185,9,13,0,5.3),(130,205,9,13,90,5.3)) if vertical else
                ((117,180,9,13,0,5.3),(143,180,9,13,90,5.3)))
        for fields, data in zip(controls.strip_screw_fields, rows):
            for key, value in zip(('u','v','slot_width','slot_length','angle','diameter'), data):
                fields[key].set(str(value))
        controls.strip_preview_button.invoke()
        root.update()
        assert controls._strip_pending is not None, controls.status.get()
        _, candidate, _ = controls._preview
        assert host.project_controller.committed_snapshot()==before
        assert candidate['wire_pull_standard']['version']==11
        proof=api.project_wire_pull_left_shared_opening_strip_check_view(candidate)
        result=app._phase6_committed_source_result
        assert {p.part_key for p in (*proof.covers,proof.strip)} <= {key for _,key in app.final_scene_view._hole_pick_artists}
        assert result.geometry.part(proof.strip.part_key).formed_world_triangles==proof.strip.world_triangles
        if vertical:
            assert proof.seam_v == 195. and proof.seam_u is None
            controls._strip_axis_picker.current(0)
        else:
            controls.strip_fields['seam'].set('131')
        controls.strip_confirm_button.invoke()
        assert host.project_controller.committed_snapshot()==before
        assert '已變更' in controls.status.get()
        controls.strip_cancel_button.invoke()
        root.update()
        assert controls._strip_pending is None and src.read_bytes()==before_bytes
        assert proof.strip.part_key not in {key for _,key in app.final_scene_view._hole_pick_artists}

        if vertical:
            controls._strip_axis_picker.current(1)
        controls.strip_fields['seam'].set('195' if vertical else '130')
        controls.strip_preview_button.invoke()
        assert controls._strip_pending is not None, controls.status.get()
        controls.strip_confirm_button.invoke()
        root.update()
        assert host.project_controller.committed_snapshot()==candidate, controls.status.get()
        path=tmp_path/'strip-created.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(path))
        app.project_file_menu.invoke(2)
        root.update()
        assert read_project(path)['snapshot']==candidate and not errors
        open_project(path)

        if vertical:
            controls=app._wire_pull_source_controls
            assert controls.strip_axis.get()=='上下'
            assert '需通過 Engine 來源驗證' in str(controls._check_banner.cget('text'))
            parts = app._phase6_committed_source_result.geometry
            assert parts.part(proof.strip.part_key).formed_world_triangles==proof.strip.world_triangles
            # Same geometry and axis but out-of-recipe screw: real saved project still cannot reach any chooser.
            rows = tuple(dict(group_id=f'nonstandard-{i}',cover_index=i,host_u=130.,host_v=v,
                              cover_slot_width_mm=9.,cover_slot_length_mm=13.,
                              cover_slot_rotation_deg=i*90,strip_diameter_mm=5.1)
                         for i,v in enumerate((185.,205.)))
            unchecked,_=api.confirm_wire_pull_operator_left_shared_opening_strip_check(
                before,expected_snapshot=before,identity=('box_body','left'),seam_v=195.,
                strip_thickness_mm=3.,screw_rows=rows)
            refused=write_project(tmp_path/'nonstandard-v.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':unchecked})
            open_project(refused)
            for chooser in ('asksaveasfilename','askdirectory'):
                monkeypatch.setattr(filedialog,chooser,lambda **kw:pytest.fail('V CHECK reaches export chooser'))
            app.output_export_button.invoke(); root.update()
            message = errors.pop()
            assert '固定條' in message and '不可正式出圖' in message and 'WIRE_PULL_' not in message
            assert 'WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY' in caplog.text
            assert not list(tmp_path.glob('*.dxf'))
            open_project(path)
        # The ordinary Main button publishes all seven qualified source pieces together.
        from collections import Counter
        import ezdxf
        from ae_engine.composed_panel_dxf import _actual_signature, _scene_bounds, _source_signature, _translated

        chooser_calls = []
        formal = tmp_path/'shared-strip.dxf'
        monkeypatch.setattr(filedialog, 'asksaveasfilename',
                            lambda **kw: chooser_calls.append('file') or str(formal))
        monkeypatch.setattr(filedialog, 'askdirectory',
                            lambda **kw: chooser_calls.append('directory') or '')
        monkeypatch.setattr(messagebox, 'showinfo', lambda *a, **kw: None)
        app.output_export_button.invoke(); root.update()
        assert not errors, errors
        assert chooser_calls == ['file']
        assert list(tmp_path.glob('*.dxf')) == [formal]
        receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=candidate)
        assert receipt.manufacturing_blocker is None and receipt.composed_output
        drawing = ezdxf.readfile(formal)
        assert drawing.units == 4 and not drawing.audit().errors
        parts = {part.part_key: part for part in app._phase6_committed_source_result.geometry.parts}
        assert tuple(parts) == receipt.part_keys and len(parts) == 7
        labels = [entity for entity in drawing.modelspace().query('MTEXT') if entity.dxf.layer == 'CHECK']
        assert Counter(e.text for e in labels) == Counter({**dict.fromkeys(parts, 1), '拉線箱': 1})
        expected = Counter()
        strip_bores = []
        for name, part in parts.items():
            label = next(e for e in labels if e.text == name)
            assert label.dxf.insert.y == -20
            scene = part.render_data.scene
            x0, y0, _, _ = _scene_bounds(scene)
            pieces = [_translated(p, label.dxf.insert.x - x0, -y0)
                      for p in scene.primitives if p.layer != 'CHECK']
            expected.update(_source_signature(p) for p in pieces)
            if name == proof.strip.part_key:
                from ae_engine.sheetmetal_drawing import CirclePrimitive
                strip_bores = [_source_signature(p) for p in pieces if isinstance(p, CirclePrimitive)
                               and p.layer == 'CUTTING' and p.radius == 2.65]
        actual = Counter(_actual_signature(e) for e in drawing.modelspace() if e.dxf.layer != 'CHECK')
        assert actual == expected
        assert len(strip_bores) == 2 and all(actual[p] == 1 for p in strip_bores)

        published = formal.read_bytes(), formal.stat().st_mtime_ns
        saved = path.read_bytes()

        def changed_after_picker(**kw):
            path.write_bytes(saved + bytes((10,)))
            return str(formal)

        monkeypatch.setattr(filedialog, 'asksaveasfilename', changed_after_picker)
        try:
            caplog.clear()
            app.output_export_button.invoke(); root.update()
            message = errors.pop()
            assert "專案來源已變更" in message and "重新開啟專案" in message
            assert "WIRE_PULL_SAVED_SOURCE_CHANGED" not in message
            assert "WIRE_PULL_SAVED_SOURCE_CHANGED" in caplog.text
            assert (formal.read_bytes(), formal.stat().st_mtime_ns) == published
        finally:
            path.write_bytes(saved)
        controls=app._wire_pull_source_controls
        controls.strip_remove_button.invoke()
        root.update()
        assert controls._strip_pending is not None, controls.status.get()
        assert host.project_controller.committed_snapshot()==candidate
        controls.strip_cancel_button.invoke()
        assert host.project_controller.committed_snapshot()==candidate
        controls.strip_remove_button.invoke()
        controls.strip_confirm_button.invoke()
        root.update()
        assert host.project_controller.committed_snapshot()==before, controls.status.get()
        assert src.read_bytes()==before_bytes and not errors
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
@pytest.mark.parametrize('version',(11,40))
def test_main_saved_single_seam_parent_fold_preview_cancel_save_open(tmp_path,monkeypatch,version,caplog):
    import gui
    from tests.test_issue3509_left_shared_opening_strip_project import _shared_fold_source
    from tests.test_issue3508_primary_part_dimensions_and_angles import _menu_choice,_settle
    source,check=_shared_fold_source('u_check' if version==11 else 'l_check')
    path=write_project(tmp_path/'shared-parent-fold.p6fold',
                       {'schema':PROJECT_SCHEMA,'snapshot':source})
    old=path.read_bytes()
    errors=[];callbacks=[]
    root=tk.Tk()
    root.report_callback_exception=lambda *args:callbacks.append(args[-1])
    monkeypatch.setattr(messagebox,'showerror',lambda _title,msg,**kw:errors.append(msg))
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        designer,controller=host.fold_designer_app,host.project_controller
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(path))
        designer.project_file_menu.invoke(0);root.update()
        ctl=designer._wire_pull_source_controls
        ctl.assembly_opening_mode_button.invoke()
        _menu_choice(designer.part_choice_menu,'封頭');root.update()
        assert designer._phase6_3d_display_mode=='single'
        assert all(b.instate(('!disabled',)) for b in (ctl.preview_button,ctl.confirm_button,ctl.cancel_button))
        i=next(i for i,row in enumerate(designer.bend_ui.get_active_dict()['X'])
               if row.get('phase6_key')=='yl1')
        def stage():
            v=designer.bend_ui.controls[i]['len'];v.set(str(int(v.get())+3));_settle(root)
            assert ctl._preview is not None,ctl.status.get()
            assert controller.committed_snapshot()==source
            assert ctl._preview[1]['wire_pull_standard']['version']==version
            assert len(ctl._preview[2].geometry.parts)==7
        stage();candidate=ctl._preview[1]
        assert api.project_wire_pull_left_shared_opening_strip_check_view(candidate).screw_pairs==check.screw_pairs
        assert ctl.cancel_button.invoke();root.update()
        assert controller.committed_snapshot()==source and path.read_bytes()==old
        stage();path.write_bytes(old+b'\n')
        try:
            assert not ctl.confirm_button.invoke() and controller.committed_snapshot()==source
        finally:
            path.write_bytes(old)
        assert ctl.cancel_button.invoke();root.update()
        stage();assert ctl.confirm_button.invoke(),ctl.status.get()
        root.update();assert controller.committed_snapshot()==candidate
        target=tmp_path/'after.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(target))
        designer.project_file_menu.invoke(2);root.update()
        assert read_project(target)['snapshot']==candidate
        monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(target))
        designer.project_file_menu.invoke(0);root.update()
        assert controller.committed_snapshot()==candidate
        assert path.read_bytes()==old
        ctl=designer._wire_pull_source_controls
        assert ctl.activate_part(check.strip.part_key);root.update()
        assert ctl.preview_button.instate(('disabled',))
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:pytest.fail('CHECK reached chooser'))
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('CHECK reached chooser'))
        saved_before = target.read_bytes(), target.stat().st_mtime_ns
        caplog.clear()
        designer.output_export_button.invoke();root.update()
        blocker=('WIRE_PULL_SHARED_OPENING_STRIP_CHECK_ONLY' if version==11 else
                 'WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY')
        expected = '共開口固定條' if version==11 else '固定條形狀'
        assert len(errors)==1
        message=errors.pop()
        assert expected in message and '不可正式出圖' in message
        assert 'WIRE_PULL_' not in message and blocker in caplog.text
        assert not errors and not callbacks
        assert (target.read_bytes(), target.stat().st_mtime_ns)==saved_before
        assert controller.committed_snapshot()==candidate and path.read_bytes()==old
    finally:
        root.destroy()


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform.startswith('linux') and not os.environ.get('DISPLAY'),
                    reason='requires native Tk display')
@pytest.mark.parametrize('explicit',[False,True],ids=['formal-u','check-l'])
def test_main_saved_shared_strip_defaults_keep_owner(tmp_path, monkeypatch, explicit, caplog):
    import gui
    import ezdxf
    from ae_engine.contracts import FoldProfileSegment as Segment
    base=make(25.,3.)
    kwargs=dict(identity=('box_body','left'),seam_u=130.,strip_thickness_mm=2.,
        cover_thickness_mm=2.,screws=(StripScrewPlacement('a',0,117.,180.,9.,13.,0,5.3),
                                     StripScrewPlacement('b',1,143.,180.,9.,13.,90,5.3)))
    if explicit:
        kwargs['profile']=(Segment(12.,-90.,phase6_key='left_leg'),Segment(48.,core='W',phase6_key='seat'))
    source,view=api.confirm_wire_pull_left_shared_opening_strip_check(base,expected_snapshot=base,**kwargs)
    path=write_project(tmp_path/'original.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':source})
    data=path.read_bytes()
    errors=[]; root=tk.Tk(); root.report_callback_exception=lambda *a:errors.append(a)
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**kw:errors.append(a))
    monkeypatch.setattr(messagebox,'showinfo',lambda *a,**kw:None)
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**kw:True)
    try:
        host=gui.Phase6PrimaryApplication(root);root.update()
        app,controller=host.fold_designer_app,host.project_controller
        def opened(p):
            monkeypatch.setattr(filedialog,'askopenfilename',lambda **kw:str(p))
            app.project_file_menu.invoke(0);root.update()
            if not app.parameter_settings_window.winfo_viewable():
                app.parameter_lock_button.invoke();root.update()
            c=app._wire_pull_source_controls._hole_defaults_controls
            assert c.entries['anchor_near'].instate(['!disabled'])
            return c
        c=opened(path)
        def preview():
            c.fields['anchor_near'].set('110')
            c.anchor_face_vars['rear'].set(False)
            c.anchor_face_vars['lid'].set(True)
            assert c.preview_button.invoke()==1,c.status.get()
            root.update()
        preview()
        assert controller.committed_snapshot()==source
        assert c.cancel_button.invoke()==1,c.status.get()
        root.update()
        assert controller.committed_snapshot()==source
        preview()
        assert c.confirm_button.invoke()==1,c.status.get()
        root.update()
        candidate=controller.committed_snapshot()
        row=candidate['wire_pull_standard']
        assert row['version']==(40 if explicit else 11)
        assert row['options']['defaults']['anchor_near']==110.
        restored=api.project_wire_pull_left_shared_opening_strip_check_view(candidate)
        assert restored.strip.world_triangles==view.strip.world_triangles and restored.screw_pairs==view.screw_pairs
        dest=tmp_path/'changed.p6fold'
        monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(dest))
        app.project_file_menu.invoke(2);root.update()
        assert read_project(dest)['snapshot']==candidate
        opened(dest)
        assert not errors,errors
        if explicit:
            monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:pytest.fail('CHECK reached DXF chooser'))
            monkeypatch.setattr(filedialog,'askdirectory',lambda **kw:pytest.fail('CHECK reached DXF chooser'))
            app.output_export_button.invoke();root.update()
            assert errors[-1] == ("正式 DXF 出圖來源不可用", "這種共開口固定條形狀目前只供檢查，不可正式出圖；請保留檢查專案或先撤除固定條。")
            assert "WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_CHECK_ONLY" in caplog.text
        else:
            output=tmp_path/'one.dxf'
            monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **kw:str(output))
            app.output_export_button.invoke();root.update()
            assert not errors,errors
            doc=ezdxf.readfile(output);assert doc.units==4 and not doc.audit().errors
        assert path.read_bytes()==data
    finally:
        root.destroy()
