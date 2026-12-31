"""Real Main project controller, Engine, and single-file export callback."""
from types import SimpleNamespace

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from gui_modules.project import export_actions
from gui_modules.project_actions import _source_view_result
from phase6_project_controller import Phase6ProjectController
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_three_cover_fixed_pair_project import HOST, IDS, PAIRS, source


def test_three_cover_main_controller_reopens_actual_v19(tmp_path, source):
    v19, p19 = source
    controller=Phase6ProjectController(read_project=read_project, write_project=write_project,
                                       schema=PROJECT_SCHEMA,route_wire_pull=True)
    payload, routed=controller.load(p19)
    assert payload['snapshot']==routed==v19
    committed, _, rows=controller.load_wire_pull_preview(p19,snapshot=routed)
    assert committed==v19 and len(rows)==7


def test_three_cover_main_reopen_routes_check_and_formal_to_exact_writer(tmp_path, source, monkeypatch, caplog):
    v19, _ = source
    check=api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
        v19,expected_snapshot=v19,identity=HOST,pair_rows=PAIRS)
    formal=api.confirm_wire_pull_three_independent_cover_manufacturing_source(
        check,expected_snapshot=check,identity=HOST,manufacturing_confirmed=True)
    controller=Phase6ProjectController(read_project=read_project, write_project=write_project,
                                       schema=PROJECT_SCHEMA,route_wire_pull=True)
    target=tmp_path/'main-triplet.dxf'
    chooser=[]
    red=[]
    monkeypatch.setattr(export_actions.filedialog,'askdirectory',lambda **_: pytest.fail('split chooser used'))
    monkeypatch.setattr(export_actions.filedialog,'asksaveasfilename',lambda **_: chooser.append(True) or str(target))
    monkeypatch.setattr(export_actions.messagebox,'showerror',lambda title, message, **_: red.append(message))
    monkeypatch.setattr(export_actions.messagebox,'showinfo',lambda *_, **__: None)
    monkeypatch.setattr(export_actions.messagebox,'askyesno',lambda *_, **__: True)
    controls=SimpleNamespace(_require_current_source=lambda:None)
    designer=SimpleNamespace(_wire_pull_source_controls=controls)
    host=SimpleNamespace(project_controller=controller,fold_designer_app=designer,root=None)

    def open_project(snapshot, name):
        p=write_project(tmp_path/name,{'schema':PROJECT_SCHEMA,'snapshot':snapshot})
        _, routed=controller.load(p)
        view, dimensions = _source_view_result(host,routed)
        committed, _, rows=controller.load_wire_pull_preview(p,snapshot=routed)
        assert committed==snapshot
        assert len(rows)==len(view.geometry.parts)==7
        assert all((a[0],a[1])==(b.part_key,b.render_data) for a,b in zip(rows,view.geometry.parts))
        assert dimensions==(641,411,223,3)
        assert 'left_independent_cover:'+IDS[2] in {part.part_key for part in view.geometry.parts}
        designer._phase6_input_snapshot=committed
        designer._phase6_committed_source_result=view
        return view

    check_view=open_project(check,'paired-check.p6fold')
    check_path=tmp_path/'paired-check.p6fold'
    before=check_path.read_bytes(),check_path.stat().st_mtime_ns
    caplog.clear()
    export_actions._export_primary_wire_pull_saved_dxf(host,designer,check_view)
    assert not chooser and red and '配對孔' in red[-1] and '不可正式出圖' in red[-1]
    assert 'WIRE_PULL_' not in red[-1]
    assert 'WIRE_PULL_LEFT_THREE_INDEPENDENT_COVER_FIXED_PAIRS_CHECK_ONLY' in caplog.text
    assert not target.exists() and (check_path.read_bytes(),check_path.stat().st_mtime_ns)==before
    assert controller.committed_snapshot()==check
    red.clear()
    view=open_project(formal,'formal.p6fold')
    export_actions._export_primary_wire_pull_saved_dxf(host,designer,view)
    assert chooser==[True] and not red, red
    assert list(tmp_path.glob('*.dxf'))==[target]
    saved=ezdxf.readfile(target)
    assert saved.header['$INSUNITS']==4 and not saved.audit().errors
