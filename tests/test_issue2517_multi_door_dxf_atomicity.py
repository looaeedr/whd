"""#2517: physical multi-door DXF transaction regression."""

import hashlib
from pathlib import Path

import pytest

from tests.test_multi_door_gui import make_app


def test_multi_door_export_rolls_back_on_late_real_dxf_collision(tmp_path, monkeypatch):
    """A real Engine DXF racing the final publish must survive unchanged."""
    import os
    from types import SimpleNamespace

    import ezdxf

    from ae_engine import manufacturing_api as api
    from ae_engine import manufacturing_export
    from ae_engine.contracts import DoorPartSpec, ManufacturingContext
    from gui_modules.project import export_actions

    class Host:
        def get_door_layout_cells(self):
            return [
                SimpleNamespace(column_index=0, row_index=index)
                for index in range(2)
            ]

        def _manufacturing_context(self, *, draw_stock):
            return ManufacturingContext(draw_stock=draw_stock, overwrite=False)

        def _door_layout_part_spec(self, cell, val):
            return DoorPartSpec(
                width=500, height=300, thickness=2, frame_width=25,
                model_name="金庫型",
            )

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
            Host(), output, {}, draw_stock=False,
        )

    assert raced["fingerprint"] == fingerprint(later)
    assert not first.exists()
    assert {path.name for path in output.iterdir()} == {later.name}

    monkeypatch.setattr(manufacturing_export.os, "link", real_link)
    later.unlink()
    assert export_actions.export_multi_door_layout_dxfs(
        Host(), output, {}, draw_stock=False,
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
