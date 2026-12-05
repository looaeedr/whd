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
        app.load_phase6_project(project_path, open_designer=False)
        root.update()
        assert app.fold_designer_app is None
        assert export(tmp_path / "after") == before
        assert old == {path.name: (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
                       for path in (tmp_path / "before").glob("*.dxf")}
    finally:
        root.destroy()
