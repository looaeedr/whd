import pytest
from pathlib import Path
from hashlib import sha256
from tests.test_multi_door_gui import make_app
from ae_engine.sheetmetal_features import CircleFeature, FeatureAnchor, Vec2
import ezdxf
from tkinter import filedialog,messagebox

def test_no_designer_main_export_rejects_late_cell_hole_drift(tmp_path,monkeypatch):
    root,app=make_app()
    try:
        app.baseline_var.set("自訂")
        app.w_var.set("1200");app.h_var.set("900")
        app.multi_door_enabled_var.set(True)
        app.set_door_layout_columns([(600,[900]),(600,[900])])
        app.door_layout_features["0:0"]=[CircleFeature(13.,FeatureAnchor.PANEL_CENTER,Vec2(-80,35))]
        app.door_layout_features["1:0"]=[CircleFeature(17.,FeatureAnchor.PANEL_CENTER,Vec2(65,-40))]
        for k in ("export_z_var","export_head_var","export_tail_var","export_door_var","export_base_plate_var","export_ib_var","export_ib_door_var"):
            getattr(app,k).set(k=="export_door_var")
        app.draw_stock_var.set(False)
        root.update()
        assert app.fold_designer_app is None
        errors=[];successes=[];callbacks=[]
        root.report_callback_exception=lambda *args:callbacks.append(args[-1])
        monkeypatch.setattr(messagebox,"showerror",lambda title,detail,**kw:errors.append((title,detail)))
        monkeypatch.setattr(messagebox,"showinfo",lambda title,detail,**kw:successes.append((title,detail)))
        monkeypatch.setattr(messagebox,"askyesno",lambda *a,**kw:True)
        first=tmp_path/"first";first.mkdir()
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(first))
        app.export_selected_dxf()
        root.update()
        assert not errors and not callbacks and successes,(errors,callbacks,successes)
        expected={"door_c1_r1.dxf":6.5,"door_c2_r1.dxf":8.5}
        old={}
        for name,radius in expected.items():
            path=first/name;doc=ezdxf.readfile(path)
            assert doc.units==4 and not doc.audit().errors
            assert [c.dxf.radius for c in doc.modelspace().query('CIRCLE[layer=="CUTTING"]')]==[radius]
            old[path]=(sha256(path.read_bytes()).hexdigest(),path.stat().st_mtime_ns)
        # Real cell edit in the actual folder chooser. A changed source must
        # require a new export confirmation, not silently publish new tooling.
        second=tmp_path/"changed";second.mkdir()
        def choose_changed(**kw):
            app.door_layout_features["1:0"]=[CircleFeature(23.,FeatureAnchor.PANEL_CENTER,Vec2(65,-40))]
            return str(second)
        monkeypatch.setattr(filedialog,"askdirectory",choose_changed)
        app.export_selected_dxf();root.update()
        for path in second.glob("*.dxf"):
            doc=ezdxf.readfile(path)
            print("LATE_DXF",path.name,[c.dxf.radius for c in doc.modelspace().query('CIRCLE[layer=="CUTTING"]')],doc.units,len(doc.audit().errors))
        print("LATE_RESULT",errors,successes)
        assert errors and not callbacks and not tuple(second.glob("*.dxf")),"RED: chooser changed live cell hole yet published DXFs"
        assert all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==v for f,v in old.items())

        # A fresh action after the edit is valid. Do not freeze the former
        # source forever or silently synthesize the previous hole.
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(second))
        count=len(errors); app.export_selected_dxf();root.update()
        assert len(errors)==count and not callbacks
        door2=second/"door_c2_r1.dxf"
        assert [q.dxf.radius for q in ezdxf.readfile(door2).modelspace().query('CIRCLE[layer=="CUTTING"]')]==[11.5]
        second_fingerprints={f:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in second.glob("*.dxf")}
        assert len(second_fingerprints)==2

        # The same authored cell changes after physical DXFs have been staged,
        # just before invoking the real atomic publisher (not a fake writer).
        from gui_modules.project import export_actions
        original_commit=export_actions._commit_staged_project_export
        def late_commit(*args,**kw):
            app.door_layout_features["1:0"]=[CircleFeature(29.,FeatureAnchor.PANEL_CENTER,Vec2(65,-40))]
            return original_commit(*args,**kw)
        monkeypatch.setattr(export_actions,"_commit_staged_project_export",late_commit)
        app.export_selected_dxf();root.update()
        assert len(errors)==count+1 and not callbacks
        assert all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==v for f,v in second_fingerprints.items())
        monkeypatch.setattr(export_actions,"_commit_staged_project_export",original_commit)

        # Re-save, reopen without Designer and exercise true Main again.
        project_path=tmp_path/"actual-two-cells.p6fold"
        monkeypatch.setattr(filedialog,"asksaveasfilename",lambda **kw:str(project_path))
        assert app.save_phase6_project_as()
        app.load_phase6_project(project_path,open_designer=False);root.update()
        assert app.fold_designer_app is None
        for k in ("export_z_var","export_head_var","export_tail_var","export_door_var","export_base_plate_var","export_ib_var","export_ib_door_var"):
            getattr(app,k).set(k=="export_door_var")
        reopened=tmp_path/"reopened";reopened.mkdir()
        monkeypatch.setattr(filedialog,"askdirectory",lambda **kw:str(reopened))
        app.export_selected_dxf();root.update()
        assert len(errors)==count+1 and not callbacks, (errors,callbacks)
        assert [q.dxf.radius for q in ezdxf.readfile(reopened/"door_c2_r1.dxf").modelspace().query('CIRCLE[layer=="CUTTING"]')]==[14.5]
        assert all(ezdxf.readfile(f).units==4 and not ezdxf.readfile(f).audit().errors for f in reopened.glob("*.dxf"))
        prior={f:(sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns) for f in reopened.glob("*.dxf")}
        # Even reopening the identical bytes during the chooser retires the
        # operation source and requires the user to select output again.
        epoch=app.project_controller.project_load_epoch
        def reopen_during_chooser(**kw):
            app.load_phase6_project(project_path,open_designer=False)
            root.update()
            assert app.project_controller.project_load_epoch!=epoch
            return str(reopened)
        monkeypatch.setattr(filedialog,"askdirectory",reopen_during_chooser)
        app.export_selected_dxf();root.update()
        assert len(errors)==count+2 and not callbacks
        assert all((sha256(f.read_bytes()).hexdigest(),f.stat().st_mtime_ns)==v for f,v in prior.items())
    finally:
        root.destroy()

@pytest.mark.parametrize("change",["feature_bool_alias","feature_number","owner_scope"])
def test_engine_selected_operator_source_rejects_typed_cell_drift(change):
    from ae_engine import manufacturing_api as api
    from copy import deepcopy
    # Use actual Feature objects; normal equality alone aliases bool and int.
    src={"door_layout_features":{"1:0":[CircleFeature(17.,FeatureAnchor.PANEL_CENTER,Vec2(65,-40))]}}
    other=deepcopy(src)
    if change=="feature_bool_alias":
        from dataclasses import replace
        feature=src["door_layout_features"]["1:0"][0]
        src["door_layout_features"]["1:0"]=[replace(feature,diameter=1)]
        other=deepcopy(src)
        other["door_layout_features"]["1:0"]=[replace(feature,diameter=True)]
        assert src==other
    elif change=="feature_number":
        other["door_layout_features"]["1:0"]=[CircleFeature(23.,FeatureAnchor.PANEL_CENTER,Vec2(65,-40))]
    else:
        other["door_layout_features"]["0:0"]=other["door_layout_features"].pop("1:0")
    api.require_current_selected_export_operator_source(src,src)
    with pytest.raises(ValueError,match="DXF 即時操作來源已變更"):
        api.require_current_selected_export_operator_source(src,other)
