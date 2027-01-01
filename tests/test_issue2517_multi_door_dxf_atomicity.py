"""#2517: physical multi-door DXF transaction regression."""

import hashlib
from pathlib import Path

import pytest

from tests.test_multi_door_gui import make_app


def test_multi_door_export_rolls_back_on_late_real_dxf_collision(tmp_path, monkeypatch):
    """A real Engine DXF racing the final publish must survive unchanged."""
    import os

    import ezdxf

    from ae_engine import manufacturing_api as api
    from ae_engine import manufacturing_export
    from ae_engine.contracts import DoorPartSpec, ManufacturingContext
    from gui_modules.project import export_actions

    values = dict(w=500, h=600, t=2, fw=25, door_gap_w=2, door_gap_h=2,
                  door_fold_l=10, door_fold_r=10, door_fold_t=10, door_fold_b=10)

    class Host:
        door_layout_features = {}
        door_layout_indicator_states = {}

        def get_door_layout_cells(self):
            return api.door_layout_cells([(500, [300, 300])],
                                         total_width=500, total_height=600)

        def _manufacturing_context(self, *, draw_stock):
            return ManufacturingContext(draw_stock=draw_stock, overwrite=False)

        def _baseline_source_model(self):
            return "金庫型"

        def _manual_corner_policy(self, *_):
            return None

        def _door_material_frame_width(self, fw, _t):
            return fw

        def _export_authoritative_part(self, spec, output_path, context):
            return api.generate_part(spec, output_path, context)

    output = tmp_path / "output"
    output.mkdir()
    competing_source = tmp_path / "real-competing-door.dxf"
    api.generate_part(
        DoorPartSpec(
            width=440, height=300, thickness=2, frame_width=25,
            model_name="金庫型",
        ),
        competing_source,
        ManufacturingContext(overwrite=False),
    )

    first = output / "door_c1_r1.dxf"
    later = output / "door_c1_r2.dxf"

    def fingerprint(path):
        stat = path.stat()
        return hashlib.sha256(path.read_bytes()).hexdigest(), stat.st_mtime_ns

    real_link = os.link
    raced = {}

    def create_late_competitor(stage_path, destination, *args, **kwargs):
        if (Path(destination) == later
                and ".whd-multi-door-stage-" in str(stage_path)
                and not raced):
            real_link(competing_source, later)
            raced["fingerprint"] = fingerprint(later)
        return real_link(stage_path, destination, *args, **kwargs)

    monkeypatch.setattr(manufacturing_export.os, "link", create_late_competitor)
    with pytest.raises(FileExistsError):
        export_actions.export_multi_door_layout_dxfs(
            Host(), output, values, draw_stock=False,
        )

    assert raced["fingerprint"] == fingerprint(later)
    assert not first.exists()
    assert {path.name for path in output.iterdir()} == {later.name}

    monkeypatch.setattr(manufacturing_export.os, "link", real_link)
    later.unlink()
    assert export_actions.export_multi_door_layout_dxfs(
        Host(), output, values, draw_stock=False,
    ) == [first.name, later.name]
    for path in (first, later):
        document = ezdxf.readfile(path)
        assert document.units == 4
        assert not document.audit().errors


@pytest.mark.parametrize(
    "existing_names",
    [
        (),
        ("door_c1_r1.dxf",),
        ("door_c1_r2.dxf",),
        ("door_c1_r1.dxf", "door_c1_r2.dxf"),
    ],
    ids=("none-exist", "first-exists", "later-exists", "both-exist"),
)
def test_no_designer_multi_door_compat_export_is_atomic_and_preserves_existing(
    tmp_path, existing_names,
):
    """The real Tk no-designer line-483 route cannot publish only early cells."""
    import ezdxf

    from gui_modules.project import export_actions
    from ae_engine.contracts import ManufacturingContext

    root, app = make_app()
    try:
        assert getattr(app, "fold_designer_app", None) is None
        app.w_var.set("500")
        app.h_var.set("600")
        app.multi_door_enabled_var.set(True)
        app.set_door_layout_columns([(500, [300, 300])])
        app._manufacturing_context = lambda *, draw_stock: ManufacturingContext(
            draw_stock=draw_stock, overwrite=False,
        )

        original_files = {}
        for name in existing_names:
            path = tmp_path / name
            payload = ("keep original " + name).encode("utf-8")
            path.write_bytes(payload)
            stat = path.stat()
            original_files[name] = (
                hashlib.sha256(payload).hexdigest(), stat.st_mtime_ns, payload,
            )

        flags = {
            "box_body": False, "head": False, "tail": False, "door": True,
            "base_plate": False, "indicator_box": False, "indicator_door": False,
        }
        names, errors = export_actions._export_selected_parts(
            app, str(tmp_path), app.get_float_values(), flags, False,
        )

        if existing_names:
            assert names == []
            assert errors and "door_c1_r" in "\n".join(errors)
            assert {path.name for path in tmp_path.iterdir()} == set(existing_names)
        else:
            assert errors == []
            assert names == ["door_c1_r1.dxf", "door_c1_r2.dxf"]
            for name in names:
                ezdxf.readfile(tmp_path / name)

        for name, (digest, mtime_ns, payload) in original_files.items():
            path = tmp_path / name
            assert path.read_bytes() == payload
            assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
            assert path.stat().st_mtime_ns == mtime_ns
        assert not list(tmp_path.glob(".whd-multi-door-stage-*"))
    finally:
        root.destroy()


def test_no_designer_gui_export_discards_staged_multi_door_after_later_cell_error(
    tmp_path, monkeypatch,
):
    """The normal Tk button route stages line-483 output before final publish."""
    from gui_modules.project import export_actions

    root, app = make_app()
    try:
        assert getattr(app, "fold_designer_app", None) is None
        app.w_var.set("500")
        app.h_var.set("600")
        app.multi_door_enabled_var.set(True)
        app.set_door_layout_columns([(500, [300, 300])])
        app.export_z_var.set(False)
        app.export_head_var.set(False)
        app.export_tail_var.set(False)
        app.export_door_var.set(True)
        app.export_base_plate_var.set(False)
        app.export_ib_var.set(False)
        app.export_ib_door_var.set(False)

        monkeypatch.setattr(export_actions.filedialog, "askdirectory", lambda **_: str(tmp_path))
        errors = []
        monkeypatch.setattr(
            export_actions.messagebox, "showerror",
            lambda title, message, **_: errors.append((title, message)),
        )
        monkeypatch.setattr(export_actions.messagebox, "showinfo", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(export_actions.messagebox, "showwarning", lambda *_args, **_kwargs: None)

        outer_publish_calls = []

        def record_outer_publish(*args, **kwargs):
            outer_publish_calls.append((args, kwargs))
            raise AssertionError("outer staged publication must not run after a cell error")

        monkeypatch.setattr(
            export_actions, "_commit_staged_project_export", record_outer_publish,
        )

        original_export = app._export_authoritative_part
        attempted_paths = []

        def fail_on_later_cell(spec, output_path, context=None):
            path = Path(output_path)
            attempted_paths.append(path)
            if path.name == "door_c1_r2.dxf":
                raise OSError("injected later-cell serialization failure")
            return original_export(spec, output_path, context)

        monkeypatch.setattr(app, "_export_authoritative_part", fail_on_later_cell)
        app.export_selected_dxf()

        assert len(attempted_paths) == 2
        assert all(
            path.parent.name.startswith(".whd-multi-door-stage-")
            for path in attempted_paths
        )
        outer_stages = {path.parent.parent for path in attempted_paths}
        assert len(outer_stages) == 1
        outer_stage, = outer_stages
        assert outer_stage.name.startswith(".whd-export-stage-")
        assert outer_stage.parent == tmp_path
        assert all(path.parent.parent == outer_stage for path in attempted_paths)
        assert errors and "injected later-cell serialization failure" in errors[0][1]
        assert outer_publish_calls == []
        assert not outer_stage.exists()
        assert all(not path.parent.exists() for path in attempted_paths)
        assert list(tmp_path.iterdir()) == []
    finally:
        root.destroy()


def test_indicator_compat_main_modal_batch_and_late_failure(tmp_path, monkeypatch):
    """Main stages all selections and preserves existing files through its modal."""
    import ezdxf
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from gui_modules.project import export_actions

    root, app = make_app()
    try:
        assert app.fold_designer_app is None
        app.w_var.set("1100"); app.h_var.set("1800")
        app.is_indicator_box_var.set(True)
        app.on_indicator_box_toggle()
        app.multi_door_enabled_var.set(True)
        app.set_door_layout_columns([(600, [600, 500, 700]), (500, [800, 1000])])
        for key in ("0:0", "1:1"):
            app._apply_multi_door_indicator_state(key, {
                "mode": "indicator_box", "layers": 1, "groups": [1, 2, 2, 2, 2, 2],
                "offset_x": 0, "offset_y": 0, "is_box_dist": False,
            })
        app.door_layout_indicator_box_features["0:0"] = [
            CircleFeature(5.0, FeatureAnchor.PANEL_CENTER, Vec2(0, 0))
        ]
        for var in (app.export_z_var, app.export_head_var, app.export_tail_var,
                    app.export_door_var, app.export_base_plate_var):
            var.set(False)
        app.export_ib_var.set(True); app.export_ib_door_var.set(True)
        monkeypatch.setattr(export_actions.filedialog, "askdirectory", lambda **_: str(tmp_path))
        events = []
        monkeypatch.setattr(export_actions.messagebox, "showerror", lambda t, m, **_: events.append(("error", m)))
        monkeypatch.setattr(export_actions.messagebox, "showinfo", lambda t, m, **_: events.append(("info", m)))
        monkeypatch.setattr(export_actions.messagebox, "showwarning", lambda t, m, **_: events.append(("warning", m)))
        monkeypatch.setattr(export_actions.messagebox, "askyesno", lambda t, m, **_: events.append(("ask", t)) or False)
        app.export_selected_dxf()
        files = sorted(tmp_path.glob("*.dxf"))
        assert len(files) == 4 and any(k == "info" for k, _ in events), events
        for path in files:
            doc = ezdxf.readfile(path)
            assert doc.units == 4 and not doc.audit().errors
        before = {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in files}
        events.clear()
        app.export_selected_dxf()
        assert ("ask", "DXF 檔名已存在") in events, events
        assert not any(kind == "info" for kind, _ in events)
        assert {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in files} == before
        monkeypatch.setattr(export_actions.messagebox, "askyesno", lambda t, m, **_: events.append(("ask", t)) or True)
        events.clear()
        app.export_selected_dxf()
        assert ("ask", "DXF 檔名已存在") in events and any(kind == "info" for kind, _ in events), events
        for path in files:
            doc = ezdxf.readfile(path)
            assert doc.units == 4 and not doc.audit().errors
        before = {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in files}
        original = app._export_authoritative_part
        calls = []
        def fail_second(spec, path, context):
            calls.append(path)
            if len(calls) == 2:
                raise PermissionError("indicator second write refused")
            return original(spec, path, context)
        monkeypatch.setattr(app, "_export_authoritative_part", fail_second)
        events.clear()
        app.export_selected_dxf()
        assert len(calls) == 2 and any("indicator second write refused" in msg for kind, msg in events if kind == "error"), events
        assert not any(kind == "ask" for kind, _ in events)
        assert {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in tmp_path.glob("*.dxf")} == before
        assert sorted(p.name for p in tmp_path.iterdir()) == sorted(before)
    finally:
        root.destroy()


def test_engine_draws_each_distinct_cell_from_its_own_source(tmp_path):
    import ezdxf
    from ae_engine import manufacturing_api as api
    from ae_engine.contracts import ManufacturingContext
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor, Vec2

    cells = api.door_layout_cells([(610, [400]), (590, [400])],
                                  total_width=1200, total_height=400)
    values = dict(w=1200, h=400, t=2, fw=25, door_gap_w=2, door_gap_h=2,
                  door_fold_l=10, door_fold_r=10, door_fold_t=10, door_fold_b=10)
    a = CircleFeature(7.0, FeatureAnchor.PANEL_CENTER, Vec2(-31, 17))
    b = CircleFeature(11.0, FeatureAnchor.PANEL_CENTER, Vec2(45, -23))
    features = {"0:0": [a], (1, 0): [b]}
    opts = dict(model_name="金庫型", door_layout_features=features,
                door_layout_indicator_states={})
    plan = api.plan_operator_multi_door_layout_export(cells, values, **opts)
    assert tuple(name for name, _ in plan) == ("door_c1_r1.dxf", "door_c2_r1.dxf")
    assert [(spec.width, spec.height) for _, spec in plan] == [(610, 400), (590, 400)]
    assert [spec.features for _, spec in plan] == [(a,), (b,)]
    observed = []
    for name, spec in plan:
        path = tmp_path / name
        api.generate_part(spec, path, ManufacturingContext(overwrite=False))
        dxf = ezdxf.readfile(path)
        assert dxf.units == 4 and not dxf.audit().errors
        (hole,) = [circle for circle in dxf.modelspace().query('CIRCLE[layer=="CUTTING"]')
                   if circle.dxf.radius in (3.5, 5.5)]
        observed.append((tuple(hole.dxf.center)[:2], hole.dxf.radius))
    assert [radius for _, radius in observed] == [3.5, 5.5]
    assert observed[0][0] == pytest.approx((327.5, 194.0))
    assert observed[1][0] == pytest.approx((227.0, 154.0))
    assert features == {"0:0": [a], (1, 0): [b]}
    with pytest.raises(ValueError, match="DOOR_LAYOUT_EXPORT_DUPLICATE_CELL"):
        api.plan_operator_multi_door_layout_export((cells[0], cells[0]), values, **opts)
    features["1:0"] = [a]
    with pytest.raises(ValueError, match="DOOR_LAYOUT_FEATURE_AMBIGUOUS_CELL_SOURCE"):
        api.plan_operator_multi_door_layout_export(cells, values, **opts)


def test_no_designer_export_after_save_open_keeps_both_authored_cells(tmp_path, monkeypatch):
    _native_no_designer_save_open_both_authored_cells(tmp_path,monkeypatch)


@pytest.mark.requires_tk_display
def test_no_designer_reopen_same_wh_with_dirty_entry_keeps_both_authored_cells(tmp_path,monkeypatch):
    _native_no_designer_save_open_both_authored_cells(tmp_path,monkeypatch,dirty_before_open=True)


def _native_no_designer_save_open_both_authored_cells(tmp_path, monkeypatch, *, dirty_before_open=False):
    """Both real CUTTING sources survive Main Save/Open without swapping identities."""
    import ezdxf
    from tkinter import filedialog, messagebox
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor, Vec2
    from gui_modules.project import export_actions

    root, app = make_app()
    try:
        app.baseline_var.set("自訂")
        app.w_var.set("1200")
        app.h_var.set("900")
        app.multi_door_enabled_var.set(True)
        app.set_door_layout_columns([(600, [900]), (600, [900])])
        app.door_layout_features["0:0"] = [
            CircleFeature(13.0, FeatureAnchor.PANEL_CENTER, Vec2(-80, 35)),
        ]
        app.door_layout_features["1:0"] = [
            CircleFeature(17.0, FeatureAnchor.PANEL_CENTER, Vec2(65, -40)),
        ]
        app._apply_multi_door_indicator_state("0:0", {
            "mode": "indicator", "layers": 1, "groups": [1, 2, 2, 2, 2, 2],
            "offset_x": 0.0, "offset_y": 0.0, "is_box_dist": False,
        })

        flags = {key: key == "door" for key in (
            "box_body", "head", "tail", "door", "base_plate", "indicator_box", "indicator_door",
        )}

        def export(folder):
            names, errors = export_actions._export_selected_parts(
                app, str(folder), app.get_float_values(), flags, False,
            )
            assert not errors
            assert names == ["door_c1_r1.dxf", "door_c2_r1.dxf"]
            observed = []
            for name in names:
                dxf = ezdxf.readfile(folder / name)
                assert dxf.units == 4 and not dxf.audit().errors
                observed.append(sorted(
                    (circle.dxf.radius, *tuple(circle.dxf.center)[:2])
                    for circle in dxf.modelspace().query('CIRCLE[layer=="CUTTING"]')
                ))
            return observed

        before = export(tmp_path / "before")
        assert [len(row) for row in before] == [6, 1]
        holes = [next(item for item in row if item[0] == radius)
                 for row, radius in zip(before, (6.5, 8.5))]
        assert holes[0][1:] != holes[1][1:]
        old = {path.name: (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
               for path in (tmp_path / "before").glob("*.dxf")}
        project_path = tmp_path / "two-cells.p6fold"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_: str(project_path))
        monkeypatch.setattr(messagebox, "showinfo", lambda *_, **__: None)
        assert app.save_phase6_project_as()
        assert project_path.is_file()

        app.door_layout_features.clear()
        app.door_layout_indicator_states.clear()
        project_stamp=(hashlib.sha256(project_path.read_bytes()).hexdigest(),project_path.stat().st_mtime_ns)
        if dirty_before_open:
            app.h_var.set("nan")
            assert app.settings_service.snapshot()["h"]==900.
            assert app.h_var.get()=="nan"
        app.load_phase6_project(project_path, open_designer=False)
        assert app.h_var.get()=="900"
        assert (hashlib.sha256(project_path.read_bytes()).hexdigest(),project_path.stat().st_mtime_ns)==project_stamp
        root.update()
        assert app.fold_designer_app is None
        assert export(tmp_path / "after") == before
        assert old == {path.name: (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
                       for path in (tmp_path / "before").glob("*.dxf")}
    finally:
        root.destroy()


def _assert_delete_last_door_row_keeps_true_dxf(host, tmp_path, *, check_bad_totals=True):
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    from ae_engine import manufacturing_api as api
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from gui_modules.project import export_actions

    values=dict(w=1000,h=600,t=2,fw=25,door_gap_w=2,door_gap_h=2,
                door_fold_l=10,door_fold_r=10,door_fold_t=10,door_fold_b=10)
    host.w_var.set("1000");host.h_var.set("600")
    host.set_door_layout_columns([(400,[600]),(600,[600])])
    left=CircleFeature(5.,FeatureAnchor.PANEL_CENTER,Vec2(0,0))
    right=CircleFeature(7.,FeatureAnchor.PANEL_CENTER,Vec2(0,0))
    host.door_layout_features={"0:0":[left],"1:0":[right]}
    assert host.door_layout_columns[0]["height_auto"]==[False]
    def export(name):
        folder=tmp_path/name
        names=export_actions.export_multi_door_layout_dxfs(host,folder,values)
        assert names==["door_c1_r1.dxf","door_c2_r1.dxf"]
        return tuple(folder/n for n in names)
    def tags(path):
        doc=ezdxf.readfile(path);assert doc.units==4 and not doc.audit().errors
        result=[]
        for e in doc.modelspace():
            result.append((e.dxftype(),e.dxf.layer,
                         tuple((t.code,str(t.value)) for t in TagCollector.dxftags(e) if t.code not in (5,330))))
        return result,tuple(e.dxf.radius for e in doc.modelspace() if e.dxftype()=="CIRCLE" and e.dxf.layer=="CUTTING")
    before=export("before")
    original={p:(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in before}
    assert 2.5 in tags(before[0])[1] and 3.5 in tags(before[1])[1]
    control=host.door_layout_columns
    features={key:tuple(rows) for key,rows in host.door_layout_features.items()}
    # Two distinct refusal modes: an invalid total and a remaining physical
    # partition which cannot fit the changed total after the desired deletion.
    for invalid in (("nan","350") if check_bad_totals else ()):
        host.h_var.set(invalid)
        with pytest.raises(ValueError):
            host.remove_door_layout_height(0,0)
        with pytest.raises(ValueError):
            host.remove_door_layout_column(0)
        assert host.door_layout_columns is control
        assert {key:tuple(rows) for key,rows in host.door_layout_features.items()}==features
        assert all((hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)==v for p,v in original.items())
    host.h_var.set("600")
    direct=api.plan_operator_door_grid_deletion(host._door_layout_controller_columns(),
            total_width=1000,total_height=600,operation="delete_row",column_index=0,row_index=0)
    assert direct.columns[0].heights==(600.,) and direct.columns[0].height_auto==(True,)
    host.remove_door_layout_height(0,0)
    assert host.get_door_layout_columns()==[(400.,[600.]),(600.,[600.])]
    assert host.door_layout_columns[0]["height_auto"]==[True]
    assert host.door_layout_features=={"1:0":[right]}
    after=export("after")
    assert tags(after[1])==tags(before[1])
    original_left,old_circles=tags(before[0]);new_left,new_circles=tags(after[0])
    from collections import Counter
    assert Counter(old_circles)-Counter(new_circles)==Counter({2.5:1})
    assert not (Counter(new_circles)-Counter(old_circles))
    removed=Counter(original_left)-Counter(new_left)
    assert sum(removed.values())==1 and not (Counter(new_left)-Counter(original_left))
    one,=removed
    assert one[:2]==("CIRCLE","CUTTING") and (40,"2.5") in one[2]
    assert all((hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)==v for p,v in original.items())


def _make_tcl_door_host(monkeypatch):
    """Real Tcl state with the actual host callbacks and Engine exporter."""
    import tkinter as tk
    from types import SimpleNamespace,MethodType
    from ae_engine import manufacturing_api as api
    from ae_engine.contracts import ManufacturingContext
    from gui_modules.application import door_layout_host_adapter as g
    root=tk.Tcl();monkeypatch.setattr(tk,"_default_root",root)
    host=SimpleNamespace(w_var=tk.StringVar(master=root,value="1000"),
        h_var=tk.StringVar(master=root,value="600"),
        door_layout_selected_var=tk.StringVar(master=root,value="0:0"),
        door_layout_columns=[],door_layout_features={},door_layout_indicator_states={},
        door_layout_indicator_box_features={},door_layout_indicator_door_features={},
        door_layout_handle_edges={},_on_door_layout_value_changed=lambda **kw:None,
        refresh_door_layout_status=lambda:None,draw_preview=lambda:None,
        _manufacturing_context=lambda *,draw_stock:ManufacturingContext(draw_stock=draw_stock,overwrite=False),
        _baseline_source_model=lambda:"金庫型",_manual_corner_policy=lambda *a:None,
        _door_material_frame_width=lambda fw,t:fw,
        _export_authoritative_part=lambda spec,path,ctx:api.generate_part(spec,path,ctx))
    for name in ("_new_door_layout_column","_recompute_door_layout_remainders",
            "_door_layout_controller_columns","_remap_door_layout_owned_data",
            "get_door_layout_columns","get_door_layout_cells","set_door_layout_columns",
            "remove_door_layout_height","remove_door_layout_column",
            "commit_door_layout_width","commit_door_layout_height","_reject_door_layout_dimension"):
        setattr(host,name,MethodType(getattr(g,name),host))
    host._door_layout_number_text=g._door_layout_number_text
    host._parse_layout_value=g._parse_layout_value
    return root,host


def test_last_fixed_door_row_recomputed_before_physical_remap_and_dxf(tmp_path,monkeypatch):
    root,host=_make_tcl_door_host(monkeypatch)
    _assert_delete_last_door_row_keeps_true_dxf(host,tmp_path)


@pytest.mark.requires_tk_display
def test_native_last_fixed_door_row_recomputed_before_physical_remap_and_dxf(tmp_path):
    root,host=make_app()
    try:
        host.multi_door_enabled_var.set(True)
        _assert_delete_last_door_row_keeps_true_dxf(host,tmp_path,check_bad_totals=False)
    finally:root.destroy()


def _assert_dimension_commit_other_axis_rejected(host, tmp_path, monkeypatch):
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    from ae_engine import manufacturing_api as api
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor
    from ae_engine.sheetmetal_geometry import Vec2
    from gui_modules.project import export_actions
    from gui_modules.parts.panels import door

    warnings = []
    monkeypatch.setattr(door.messagebox, "showwarning", lambda title, msg: warnings.append(msg))
    host.w_var.set("1000")
    host.h_var.set("600")
    host.set_door_layout_columns([(400, [300])])
    host.door_layout_features = {
        "0:0": [CircleFeature(5., FeatureAnchor.PANEL_CENTER, Vec2(0, 0))],
        "1:0": [CircleFeature(7., FeatureAnchor.PANEL_CENTER, Vec2(0, 0))],
    }
    values = dict(w=1000, h=600, t=2, fw=25, door_gap_w=2, door_gap_h=2,
                  door_fold_l=10, door_fold_r=10, door_fold_t=10, door_fold_b=10)
    def snapshot():
        return tuple((c["width_var"].get(),c["width_committed"],c["width_auto"],
                      tuple(v.get() for v in c["height_vars"]),
                      tuple(c["height_committed"]),tuple(c["height_auto"]))
                     for c in host.door_layout_columns)
    def export(name):
        folder = tmp_path / name
        names = export_actions.export_multi_door_layout_dxfs(host, folder, values)
        result = {}
        for n in names:
            path = folder / n
            doc = ezdxf.readfile(path)
            assert doc.units == 4 and not doc.audit().errors
            result[n] = tuple(tuple((t.code,str(t.value)) for t in TagCollector.dxftags(e)
                               if t.code not in (5,330)) for e in doc.modelspace())
        return result
    original = snapshot()
    features = {k:tuple(v) for k,v in host.door_layout_features.items()}
    original_keys = tuple(api.door_layout_part_key(c) for c in host.get_door_layout_cells())
    before = export("before-opposite-axis")
    files = {p:(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
             for p in (tmp_path / "before-opposite-axis").glob("*.dxf")}
    assert len(before) == 3
    # Invalid H with a real attempted promotion of automatic W; inverse
    # operation uses a real automatic row and invalid W. No synthetic geometry.
    host.h_var.set("nan")
    row = host.door_layout_columns[1]
    row["width_var"].set("500")
    assert host.commit_door_layout_width(1) is False
    assert "H" in warnings[-1]
    assert snapshot() == original
    host.h_var.set("600")
    host.w_var.set("nan")
    row = host.door_layout_columns[0]
    row["height_vars"][1].set("200")
    assert host.commit_door_layout_height(0,1) is False
    assert "W" in warnings[-1]
    assert snapshot() == original
    host.w_var.set("1000")
    assert tuple(api.door_layout_part_key(c) for c in host.get_door_layout_cells()) == original_keys
    assert {k:tuple(v) for k,v in host.door_layout_features.items()} == features
    assert export("after-opposite-axis") == before
    assert all((hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)==v for p,v in files.items())
    # Once both axes are valid, the exact same two actions are allowed;
    # original fixed stock and identity are preserved, not reset on rejection.
    host.door_layout_columns[1]["width_var"].set("500")
    assert host.commit_door_layout_width(1) is True
    host.door_layout_columns[0]["height_vars"][1].set("200")
    assert host.commit_door_layout_height(0,1) is True
    assert host.get_door_layout_columns() == [(400.,[300.,200.,100.]),(500.,[600.]),(100.,[600.])]
    assert {k:tuple(v) for k,v in host.door_layout_features.items()} == features
    after = export("accepted-opposite-axis")
    assert len(after) == 5
    assert after["door_c1_r1.dxf"] == before["door_c1_r1.dxf"]


def test_real_tcl_auto_door_grid_commit_with_invalid_opposite_axis(tmp_path,monkeypatch):
    root,host = _make_tcl_door_host(monkeypatch)
    _assert_dimension_commit_other_axis_rejected(host,tmp_path,monkeypatch)


@pytest.mark.requires_tk_display
def test_native_auto_door_grid_commit_with_invalid_opposite_axis(tmp_path,monkeypatch):
    root,host=make_app()
    try:
        host.multi_door_enabled_var.set(True)
        _assert_dimension_commit_other_axis_rejected(host,tmp_path,monkeypatch)
    finally:
        root.destroy()


def test_saved_same_dimension_restore_repairs_dirty_tcl_wh_before_door_grid(tmp_path,monkeypatch):
    """Same saved W/H must replace invalid live entry text, not lose the grid."""
    import tkinter as tk
    from phase6_project_file import PROJECT_SCHEMA,read_project,write_project
    from phase6_settings_center import SettingsService
    from ae_engine import manufacturing_api as api
    from tests.test_phase6_settings_center import _fake_ae
    from gui_modules.application import lifecycle,state_sync
    from ae_engine.sheetmetal_features import CircleFeature,FeatureAnchor,Vec2
    from gui_modules.project import export_actions
    from ezdxf.lldxf.tagwriter import TagCollector
    import ezdxf

    root,host=_make_tcl_door_host(monkeypatch)
    host.settings_service=SettingsService(_fake_ae(tmp_path))
    host.w_var.set("400");host.h_var.set("600")
    host._setting_var_map=lambda:{"w":host.w_var,"h":host.h_var}
    host._fold_designer_number_text=lambda x:str(float(x)).removesuffix(".0")
    host.base_plate_all_same_var=tk.BooleanVar(master=root,value=True)
    host.base_plate_shrink_same_var=tk.StringVar(master=root,value="55")
    events=[]
    host._request_phase6_update=lambda reason:events.append(reason)
    host._settings_sync_guard=False
    # Actual Settings trace rejects invalid text, leaves committed numeric mm.
    for key,var in host._setting_var_map().items():
        var.trace_add("write",lambda *_,k=key,v=var:state_sync.on_main_setting_var_changed(host,k,v))
    source=read_project(Path(__file__).parent/"fixtures"/"vault_overlay_w400_t2_fw25.p6fold")["snapshot"]
    source={**source,"multi_door_enabled":True,"door_layout_columns":[[200.,[600.]],[200.,[600.]]]}
    authored={
        "0:0":[CircleFeature(5.,FeatureAnchor.PANEL_CENTER,Vec2(-30,0))],
        "1:0":[CircleFeature(7.,FeatureAnchor.PANEL_CENTER,Vec2(30,0))],
    }
    source["part_features"]=api.project_fold_designer_snapshot_part_features(
        source,source["part_features"],authored)
    path=write_project(tmp_path/"same-wh.p6fold",{"schema":PROJECT_SCHEMA,"snapshot":source})
    saved=read_project(path)["snapshot"]
    original=(hashlib.sha256(path.read_bytes()).hexdigest(),path.stat().st_mtime_ns)
    host.set_door_layout_columns(saved["door_layout_columns"])
    host.door_layout_features=api.project_operator_door_layout_cell_features_from_parts(
        saved["door_layout_columns"],saved["part_features"])
    assert host.door_layout_features==authored
    values=dict(w=400,h=600,t=2,fw=25,door_gap_w=2,door_gap_h=2,
                door_fold_l=10,door_fold_r=10,door_fold_t=10,door_fold_b=10)
    def export(name):
        folder=tmp_path/name
        names=export_actions.export_multi_door_layout_dxfs(host,folder,values)
        assert names==["door_c1_r1.dxf","door_c2_r1.dxf"]
        result=[]
        for n in names:
            doc=ezdxf.readfile(folder/n)
            assert doc.units==4 and not doc.audit().errors
            result.append(tuple(tuple((t.code,str(t.value)) for t in TagCollector.dxftags(e)
                            if t.code not in (5,330)) for e in doc.modelspace()))
        return result
    before=export("before")
    evidence={p:(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
              for p in (tmp_path/"before").glob("*.dxf")}
    writes=[]
    host.w_var.trace_add("write",lambda *_:writes.append("w"))
    host.h_var.trace_add("write",lambda *_:writes.append("h"))
    host.h_var.set("nan")
    assert host.settings_service.snapshot()["h"]==600.
    writes.clear()
    model=host.door_layout_columns
    host.door_layout_selected_var.set("1:0")
    with pytest.raises(ValueError,match="H 包外尺寸"):
        host.set_door_layout_columns([(100,[600]),(300,[600])])
    assert host.door_layout_columns is model and host.door_layout_selected_var.get()=="1:0"
    # Real lifecycle settings commit used by Main project restore. Reopening
    # the same valid value must not leave invalid raw Tk text in the grid.
    host.door_layout_features.clear()
    reloaded=read_project(path)["snapshot"]
    lifecycle._apply_fold_designer_live_settings(host,{"w":reloaded["settings"]["w"],"h":reloaded["settings"]["h"]})
    host.set_door_layout_columns(reloaded["door_layout_columns"])
    host.door_layout_features=api.project_operator_door_layout_cell_features_from_parts(
        reloaded["door_layout_columns"],reloaded["part_features"])
    assert host.door_layout_features==authored
    assert host.h_var.get()=="600" and writes==["h"] and events==["geometry"]
    assert export("after")==before
    assert (hashlib.sha256(path.read_bytes()).hexdigest(),path.stat().st_mtime_ns)==original
    assert all((hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)==v for p,v in evidence.items())
    writes.clear();events.clear()
    # Equal valid entry text must not trigger another write/update; an
    # explicitly invalid incoming source also must not silently restore mm.
    lifecycle._apply_fold_designer_live_settings(host,{"w":400.,"h":600.})
    assert writes==[] and events==[]
    host.h_var.set("nan");writes.clear()
    lifecycle._apply_fold_designer_live_settings(host,{"h":"nan"})
    assert host.h_var.get()=="nan" and writes==[] and events==[]


def _assert_auto_width_column_keeps_authored_height(host,tmp_path,monkeypatch,*,native=False):
    """The actual height Entry callback is editable even on an auto-width column."""
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    from ae_engine import manufacturing_api as api
    from ae_engine.sheetmetal_features import CircleFeature,FeatureAnchor,Vec2
    from phase6_project_file import PROJECT_SCHEMA,read_project,write_project
    from gui_modules.parts.panels import door
    from gui_modules.project import export_actions
    warnings=[]
    monkeypatch.setattr(door.messagebox,"showwarning",lambda title,msg:warnings.append(msg))
    host.w_var.set("400");host.h_var.set("600")
    host.set_door_layout_columns([(160,[600])])
    authored={"0:0":[CircleFeature(5.,FeatureAnchor.PANEL_CENTER,Vec2(0,0))],
              "1:0":[CircleFeature(7.,FeatureAnchor.PANEL_CENTER,Vec2(0,0))]}
    host.door_layout_features=authored.copy()
    values=dict(w=400,h=600,t=2,fw=25,door_gap_w=2,door_gap_h=2,
                door_fold_l=10,door_fold_r=10,door_fold_t=10,door_fold_b=10)
    def fp(p):return hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
    def export(name):
        folder=tmp_path/name
        names=export_actions.export_multi_door_layout_dxfs(host,folder,values)
        result={}
        for n in names:
            doc=ezdxf.readfile(folder/n);assert doc.units==4 and not doc.audit().errors
            result[n]=(tuple(tuple((t.code,str(t.value)) for t in TagCollector.dxftags(e)
                             if t.code not in (5,330)) for e in doc.modelspace()),
                       tuple(c.dxf.radius for c in doc.modelspace().query('CIRCLE[layer=="CUTTING"]')))
        return result
    before=export("before")
    protected={p:fp(p) for p in (tmp_path/"before").glob("*.dxf")}
    assert len(before)==2
    c=host.door_layout_columns[1]
    assert c["width_auto"] and c["height_auto"]==[True]
    c["height_vars"][0].set("250")
    assert host.commit_door_layout_height(1,0) is True
    assert host.get_door_layout_columns()==[(160.,[600.]),(240.,[250.,350.])]
    assert host.door_layout_columns[1]["width_auto"]
    assert host.door_layout_columns[1]["height_auto"]==[False,True]
    assert host.door_layout_features==authored
    # Original projection and public Engine both retain the authored H when
    # the W remainder is recomputed, rather than fabricating a full-height row.
    resolved=api.recompute_door_layout(host._door_layout_controller_columns(),
        total_width=400,total_height=600,selected_key="1:1")
    assert resolved.columns[1].heights==(250.,350.) and resolved.columns[1].width_auto
    from dataclasses import replace
    columns=host._door_layout_controller_columns()
    promotion=api.validate_door_layout_width_commit(columns,1,400,200)
    assert promotion.valid and not promotion.keep_auto
    promoted=api.recompute_door_layout((columns[0],replace(columns[1],width=200,width_auto=False)),
        total_width=400,total_height=600,selected_key="1:1")
    assert [(c.width,c.heights,c.width_auto) for c in promoted.columns]==[
        (160.,(600.,),False),(200.,(250.,350.),False),(40.,(600.,),True)]
    # Consuming the whole remaining column must not discard authored H or
    # transfer its drill source silently, even if the proposed W is legal alone.
    model=host.door_layout_columns
    host.door_layout_columns[0]["width_var"].set("400")
    assert host.commit_door_layout_width(0) is False
    assert warnings and "自動欄" in warnings[-1]
    assert host.door_layout_columns is model
    assert host.get_door_layout_columns()==[(160.,[600.]),(240.,[250.,350.])]
    assert host.door_layout_features==authored
    with pytest.raises(ValueError,match="自動欄"):
        api.recompute_door_layout(host._door_layout_controller_columns(),total_width=160,total_height=600,selected_key="1:0")
    for width, remainder in (("170",230.),("160",240.)):
        host.door_layout_columns[0]["width_var"].set(width)
        assert host.commit_door_layout_width(0) is True
        assert host.get_door_layout_columns()==[(float(width),[600.]),(remainder,[250.,350.])]
        assert host.door_layout_columns[1]["width_auto"]
    after=export("after")
    assert len(after)==3 and after["door_c1_r1.dxf"]==before["door_c1_r1.dxf"]
    assert 3.5 in after["door_c2_r1.dxf"][1] and 3.5 not in after["door_c2_r2.dxf"][1]
    assert 2.5 not in after["door_c2_r2.dxf"][1]
    protected.update({p:fp(p) for p in (tmp_path/"after").glob("*.dxf")})
    path=tmp_path/"authored-auto-width.p6fold"
    if native:
        from tkinter import filedialog,messagebox
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(path))
        monkeypatch.setattr(messagebox,"showinfo",lambda *a,**kw:None)
        assert host.save_phase6_project_as()
    else:
        source=read_project(Path(__file__).parent/"fixtures/vault_overlay_w400_t2_fw25.p6fold")["snapshot"]
        source={**source,"multi_door_enabled":True,"door_layout_columns":host.get_door_layout_columns()}
        source["part_features"]=api.project_fold_designer_snapshot_part_features(source,source["part_features"],host.door_layout_features)
        write_project(path,{"schema":PROJECT_SCHEMA,"snapshot":source})
    saved=read_project(path)["snapshot"]
    assert api.project_operator_saved_door_layout_columns(saved["door_layout_columns"])==[[160.,[600.]],[240.,[250.,350.]]]
    protected[path]=fp(path)
    host.door_layout_features.clear()
    if native:
        host.load_phase6_project(path,open_designer=False)
        host.root.update()
    else:
        host.set_door_layout_columns(saved["door_layout_columns"])
        host.door_layout_features=api.project_operator_door_layout_cell_features_from_parts(
            saved["door_layout_columns"],saved["part_features"])
    assert {k:v for k,v in host.door_layout_features.items() if v}==authored
    assert not host.door_layout_features.get("1:1")
    assert export("reopened")==after
    assert all(fp(p)==v for p,v in protected.items())


def test_real_tcl_auto_width_column_keeps_authored_height(tmp_path,monkeypatch):
    root,host=_make_tcl_door_host(monkeypatch)
    _assert_auto_width_column_keeps_authored_height(host,tmp_path,monkeypatch)


@pytest.mark.requires_tk_display
def test_native_auto_width_column_keeps_authored_height(tmp_path,monkeypatch):
    root,host=make_app()
    try:
        host.baseline_var.set("自訂")
        host.multi_door_enabled_var.set(True)
        _assert_auto_width_column_keeps_authored_height(host,tmp_path,monkeypatch,native=True)
    finally:
        root.destroy()


def _assert_auto_door_owned_cell_cannot_disappear(host, tmp_path, monkeypatch, *, native=False, only_axis=None):
    """Dimension edits cannot implicitly delete or later resurrect a drilled remainder."""
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor, Vec2
    from ae_engine import manufacturing_api as api
    from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
    from gui_modules.parts.panels import door
    from gui_modules.project import export_actions

    warnings = []
    monkeypatch.setattr(door.messagebox, "showwarning", lambda title, msg: warnings.append(msg))
    host.w_var.set("400")
    host.h_var.set("600")
    values = dict(w=400, h=600, t=2, fw=25, door_gap_w=2, door_gap_h=2,
                  door_fold_l=10, door_fold_r=10, door_fold_t=10, door_fold_b=10)
    def export(folder):
        files = export_actions.export_multi_door_layout_dxfs(host, folder, values)
        result = {}
        for name in files:
            doc = ezdxf.readfile(folder/name)
            assert doc.units == 4 and not doc.audit().errors
            result[name] = (
                tuple(tuple((t.code, t.value) for t in TagCollector.dxftags(e)
                            if t.code not in (5, 330)) for e in doc.modelspace()),
                tuple(e.dxf.radius for e in doc.modelspace().query('CIRCLE[layer=="CUTTING"]')),
            )
        return result
    failures = []
    for axis, columns, owner, fixed, consumes, retained in (
        ("width", [(160, [600])], "1:0", "160", "400", "door_c2_r1.dxf"),
        ("height", [(400, [250])], "0:1", "250", "600", "door_c1_r2.dxf"),
    ):
        if only_axis is not None and axis != only_axis:
            continue
        host.door_layout_features.clear()
        host.set_door_layout_columns(columns)
        for key, diameter in (("0:0", 5.), (owner, 7.)):
            hole = CircleFeature(diameter, FeatureAnchor.PANEL_CENTER, Vec2(0, 0))
            if native:
                # Use the live editor's existing sync callback; direct
                # test assignment to one mirror would bypass saved Workspace
                # ownership after a project is opened.
                captured = {}
                def capture(*args, **kwargs):
                    captured.update(kwargs)
                monkeypatch.setattr(host, "_open_unified_hole_editor", capture)
                c, r = (int(x) for x in key.split(":"))
                host.open_door_layout_cell_editor(c, r)
                assert "sync_callback" in captured
                captured["feature_list_override"][:] = [hole]
                captured["sync_callback"]()
                part_key = api.door_layout_part_key(
                    api.resolve_operator_door_layout_cell(host.get_door_layout_cells(), c, r))
                assert host.workspace_controller.part_features_snapshot()[part_key] == [hole]
            else:
                host.door_layout_features[key] = [hole]
        before = export(tmp_path / (axis + "-before"))
        assert 3.5 in before[retained][1]
        old = {p: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
               for p in (tmp_path / (axis + "-before")).glob("*.dxf")}
        host.door_layout_selected_var.set(owner)
        model = host.door_layout_columns
        original = host.get_door_layout_columns()
        features = {key: list(rows) for key, rows in host.door_layout_features.items()}
        def entry():
            c = host.door_layout_columns[0]
            return c["width_var"] if axis == "width" else c["height_vars"][0]
        def commit():
            return host.commit_door_layout_width(0) if axis == "width" else host.commit_door_layout_height(0, 0)
        warnings.clear()
        entry().set(consumes)
        ok = commit()
        if ok:
            squeezed = export(tmp_path / (axis + "-squeezed"))
            entry().set(fixed)
            assert commit()
            restored = export(tmp_path / (axis + "-restored"))
            # Record how the real original writer lost then reattached the
            # still-present source when the same positional key reappeared.
            failures.append((axis, sorted(squeezed), retained in restored,
                             3.5 in restored[retained][1], owner in host.door_layout_features))
        else:
            assert warnings and "門片" in warnings[-1] and "刪除" in warnings[-1]
            assert host.door_layout_columns is model
            assert host.door_layout_selected_var.get() == owner
            assert host.get_door_layout_columns() == original
            assert host.door_layout_features == features
            assert export(tmp_path / (axis + "-after-reject")) == before
            # A legal dimension edit leaving the original physical cell
            # present is still accepted; reverting recovers identical tags.
            entry().set(str(float(fixed) + 10))
            assert commit()
            assert 3.5 in export(tmp_path / (axis + "-legal"))[retained][1]
            entry().set(fixed)
            assert commit()
            path = tmp_path / (axis + "-preserved.p6fold")
            if native:
                from tkinter import filedialog, messagebox
                monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(path))
                monkeypatch.setattr(messagebox, "showinfo", lambda *a, **kw: None)
                assert host.save_phase6_project_as()
                host.load_phase6_project(path, open_designer=False)
                host.root.update()
            else:
                source = read_project(Path(__file__).parent/"fixtures/vault_overlay_w400_t2_fw25.p6fold")["snapshot"]
                source = {**source, "multi_door_enabled": True,
                          "door_layout_columns": host.get_door_layout_columns()}
                source["part_features"] = api.project_fold_designer_snapshot_part_features(
                    source, source["part_features"], host.door_layout_features,
                )
                write_project(path, {"schema": PROJECT_SCHEMA, "snapshot": source})
                saved = read_project(path)["snapshot"]
                host.set_door_layout_columns(saved["door_layout_columns"])
                host.door_layout_features = api.project_operator_door_layout_cell_features_from_parts(
                    saved["door_layout_columns"], saved["part_features"],
                )
            assert {key: rows for key, rows in host.door_layout_features.items() if rows} == features
            assert export(tmp_path / (axis + "-reopened")) == before
        assert all((hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) == v
                   for p, v in old.items())
    assert not failures, failures


def test_real_tcl_auto_door_owned_cell_cannot_disappear(tmp_path, monkeypatch):
    root, host = _make_tcl_door_host(monkeypatch)
    _assert_auto_door_owned_cell_cannot_disappear(host, tmp_path, monkeypatch)


@pytest.mark.requires_tk_display
def test_native_auto_door_owned_cell_cannot_disappear(tmp_path, monkeypatch):
    for axis in ("width", "height"):
        root, host = make_app()
        try:
            host.baseline_var.set("自訂")
            host.multi_door_enabled_var.set(True)
            with monkeypatch.context() as scope:
                _assert_auto_door_owned_cell_cannot_disappear(
                    host, tmp_path, scope, native=True, only_axis=axis)
        finally:
            root.destroy()


def test_existing_orphaned_door_hole_cannot_be_silently_omitted_on_save_or_export(tmp_path, monkeypatch):
    """Old implicit remainder removal must not silently omit its remaining source."""
    import ezdxf
    from ae_engine import manufacturing_api as api
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor, Vec2
    from gui_modules.project import export_actions
    from phase6_project_file import read_project

    root, host = _make_tcl_door_host(monkeypatch)
    host.w_var.set("400")
    host.h_var.set("600")
    host.set_door_layout_columns([(400, [600])])
    retained = CircleFeature(5., FeatureAnchor.PANEL_CENTER, Vec2(0, 0))
    orphaned = CircleFeature(7., FeatureAnchor.PANEL_CENTER, Vec2(0, 0))
    host.door_layout_features = {"0:0": [retained]}
    values = dict(w=400,h=600,t=2,fw=25,door_gap_w=2,door_gap_h=2,
                  door_fold_l=10,door_fold_r=10,door_fold_t=10,door_fold_b=10)
    folder = tmp_path / "existing"
    assert export_actions.export_multi_door_layout_dxfs(host, folder, values) == ["door_c1_r1.dxf"]
    existing = folder / "door_c1_r1.dxf"
    before = (hashlib.sha256(existing.read_bytes()).hexdigest(), existing.stat().st_mtime_ns)
    real = ezdxf.readfile(existing)
    assert real.units == 4 and not real.audit().errors
    source = read_project(Path(__file__).parent/"fixtures/vault_overlay_w400_t2_fw25.p6fold")["snapshot"]
    source = {**source, "multi_door_enabled": True, "door_layout_columns": host.get_door_layout_columns()}
    # This is the exact store left by the pre-fix dimension edit: cell 1:0
    # disappeared but its true drill source remained in Main.
    host.door_layout_features["1:0"] = [orphaned]
    original = {k: list(v) for k,v in host.door_layout_features.items()}
    failures = []
    try:
        api.project_fold_designer_snapshot_part_features(source, source["part_features"], host.door_layout_features)
    except ValueError as exc:
        assert "門片" in str(exc) and "來源" in str(exc)
    else:
        failures.append("save silently omitted orphan")
    try:
        export_actions.export_multi_door_layout_dxfs(host, tmp_path/"new", values)
    except ValueError as exc:
        assert "門片" in str(exc) and "來源" in str(exc)
    else:
        failures.append("export silently omitted orphan")
    assert not failures, failures
    assert not (tmp_path/"new").exists()
    assert host.door_layout_features == original
    assert (hashlib.sha256(existing.read_bytes()).hexdigest(), existing.stat().st_mtime_ns) == before


def test_real_tcl_total_door_owner_trace_status_stays_chinese(monkeypatch):
    """The main W/H traces protects both physical-face and inner-door owners."""
    import tkinter as tk
    from types import MethodType, SimpleNamespace
    from ae_engine import manufacturing_api as api
    from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor, Vec2
    from gui_modules.application import door_layout_host_adapter as adapter
    from gui_modules.parts.panels.door import refresh_door_layout_status
    from phase6_workspace_controller import Phase6WorkspaceController

    for axis, kind in (("width", "face"), ("width", "inner"),
                       ("height", "face"), ("height", "inner")):
        with monkeypatch.context() as scope:
            root, host = _make_tcl_door_host(scope)
            host.w_var.set("500")
            host.h_var.set("800")
            host.multi_door_enabled_var = tk.BooleanVar(master=root, value=True)
            host.workspace_controller = Phase6WorkspaceController()
            host.receiving_inner_doors = []
            width_case = axis == "width"
            cell_key = "1:0" if width_case else "0:1"
            stable_id = api.receiving_inner_door_stable_id_for_cell(cell_key)
            host.set_door_layout_columns([(300, [400, 400] if width_case else [400])])
            host.door_layout_selected_var.set(cell_key)
            c, r = (int(v) for v in cell_key.split(":"))
            physical_key = api.door_layout_part_key(api.resolve_operator_door_layout_cell(
                host.get_door_layout_cells(), c, r))
            if kind == "face":
                host.workspace_controller.replace_part_face_features({
                    physical_key: {"outer": [CircleFeature(
                        7., FeatureAnchor.PANEL_CENTER, Vec2(0, 0))]}
                })
            else:
                host.receiving_inner_doors = [{"cell_key": cell_key, "stable_id": stable_id}]
            model = host.door_layout_columns
            before = (host.get_door_layout_columns(),
                      host.workspace_controller.part_face_features_snapshot(),
                      list(host.receiving_inner_doors))
            host._on_total_door_dimension_changed = MethodType(
                adapter._on_total_door_dimension_changed, host)
            messages = []
            host.door_layout_status_label = SimpleNamespace(
                config=lambda **kw: messages.append(kw["text"]))
            host.refresh_door_layout_status = lambda: refresh_door_layout_status(host)
            var = host.w_var if width_case else host.h_var
            trace = var.trace_add("write", lambda *args: host._on_total_door_dimension_changed())
            try:
                var.set("300" if width_case else "400")
                assert host.door_layout_columns is model
                assert host.door_layout_selected_var.get() == cell_key
                assert (host.get_door_layout_columns(),
                        host.workspace_controller.part_face_features_snapshot(),
                        host.receiving_inner_doors) == before
                with pytest.raises(ValueError):
                    host.get_door_layout_cells()
                assert "配置待修正" in messages[-1]
                assert "門格" in messages[-1] and "調整" in messages[-1]
                assert "door layout" not in messages[-1] and "expected" not in messages[-1]
                var.set("500" if width_case else "800")
                host.refresh_door_layout_status()
                assert "配置有效" in messages[-1]
                assert (host.get_door_layout_columns(),
                        host.workspace_controller.part_face_features_snapshot(),
                        host.receiving_inner_doors) == before
            finally:
                var.trace_remove("write", trace)
