"""Source-only save/reopen on the same v20 assembly; formal output stays closed."""
from copy import deepcopy
from pathlib import Path

import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


@pytest.fixture
def saved_dual_check(tmp_path):
    spec=WirePullBoxSpec(637,411,223,3)
    p=api.propose_wire_pull_holes(spec)
    p=api.set_wire_pull_head_opening(p, flat_bounds=(90,70,150,110))
    p=api.set_wire_pull_tail_opening(p, flat_bounds=(95,65,150,105))
    base=api.build_wire_pull_project_snapshot(spec,p)
    for side in ('head','tail'):
        base=api.edit_wire_pull_head_tail_flat_cover_source(
            base,expected_snapshot=base,identity=(side,'outer'),enabled=True)

    def save(name, snapshot):
        return Path(write_project(tmp_path/name,{'schema':PROJECT_SCHEMA,'snapshot':snapshot}))

    old_path=save('dual.p6fold',base)
    old=old_path.read_bytes()
    source=read_project(old_path)['snapshot']
    _, view=api.project_wire_pull_head_tail_flat_cover_source(source)
    bands={c.identity:dict(band_id=c.identity[0],overlay_joint=c.geometry.joints[-1].to_dict(),
           band_polygon_uv=((90,115),(365,115),(365,145),(90,145)),centerline_uv=((100,130),(355,130)))
           for c in view.cover_checks}
    confirm=api.confirm_wire_pull_dual_endcap_fastener_check_source
    saved_path = save('paired.p6fold',confirm(source,expected_snapshot=source,bands=bands))
    opened = read_project(saved_path)['snapshot']
    return old_path, old, saved_path, opened


def test_dual_fastener_check_main_controller_reopen_and_writer_block(tmp_path, monkeypatch, saved_dual_check):
    old_path, old, saved_path, opened = saved_dual_check
    from gui_modules.project_actions import _source_view_result
    from gui_modules.project.export_actions import _export_primary_wire_pull_saved_dxf
    from gui_modules.project import export_actions
    from phase6_project_controller import Phase6ProjectController
    from types import SimpleNamespace

    result, dimensions = _source_view_result(None, opened)
    assert dimensions == (637,417,223,3)
    assert result.diagnostics.warnings == ('WIRE_PULL_DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY',)
    assert len(result.geometry.parts)==6
    ctl=Phase6ProjectController(read_project=read_project,write_project=write_project,schema=PROJECT_SCHEMA,route_wire_pull=True)
    _, routed=ctl.load(saved_path)
    opened_again, _, renders=ctl.load_wire_pull_preview(saved_path,snapshot=routed)
    assert opened_again==opened and len(renders)==6
    assert all(a==(b.part_key,b.render_data) for a,b in zip(renders,result.geometry.parts))
    controls=SimpleNamespace(_require_current_source=lambda:None)
    designer=SimpleNamespace(_wire_pull_source_controls=controls,_phase6_input_snapshot=opened,
                              _phase6_committed_source_result=result)
    host=SimpleNamespace(project_controller=ctl,root=None,fold_designer_app=designer)
    messages=[]
    monkeypatch.setattr(export_actions.messagebox,'showerror',lambda _title, msg, **_: messages.append(msg))
    monkeypatch.setattr(export_actions.filedialog,'askdirectory',lambda **_: pytest.fail('CHECK opened directory chooser'))
    monkeypatch.setattr(export_actions.filedialog,'asksaveasfilename',lambda **_: pytest.fail('CHECK opened save chooser'))
    _export_primary_wire_pull_saved_dxf(host,designer,result)
    assert len(messages) == 1
    assert '確認雙蓋正式配對孔' in messages[0]
    assert '另存' in messages[0]
    assert 'WIRE_PULL_' not in messages[0]
    assert old_path.read_bytes()==old
    assert not list(tmp_path.glob('*.dxf'))
