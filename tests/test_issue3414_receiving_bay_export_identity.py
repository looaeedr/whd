"""Main grouped export must reject cross-Bay data without overwriting verified DXFs."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import tkinter as tk
from tkinter import filedialog, messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api, receiving_dxf_groups
from gui import BoxCalculatorGUI
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3414_saved_c_divider_source import KEY, actual_sources


@pytest.mark.parametrize(('mode', 'later_only'), [
    pytest.param('carrier', False, id='carrier'),
    pytest.param('content', False, id='content'),
    pytest.param('content', True, id='single-later-bay'),
])
def test_native_same_topology_bay_swap_preserves_existing_dxfs(
    actual_sources, tmp_path, monkeypatch, caplog, mode, later_only,
):
    # Compare repeated writes to the same destination even across a clock minute.
    monkeypatch.setattr(receiving_dxf_groups, '_taipei_output_stamp', lambda: '202612161409')
    snapshot=deepcopy(actual_sources[0][0])
    snapshot['receiving_layout']=api.resize_receiving_operator_topology_with_removed_ids(snapshot['receiving_layout'],set_index=0,bay_count=4)[0]
    source=write_project(tmp_path/'four.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':snapshot})
    before_source=(source.read_bytes(),source.stat().st_mtime_ns); snapshot=read_project(source)['snapshot']
    owners=[api.open_receiving_horizontal_divider_owner_receipt(snapshot,KEY,set_index=0,bay_index=i) for i in range(4)]
    assert len({x.owner_id for x in owners})==4
    for name in ('showinfo','showwarning'):
        monkeypatch.setattr(messagebox,name,lambda *a,**k:None)
    errors=[]
    monkeypatch.setattr(messagebox,'showerror',lambda *a,**k:errors.append(a))
    monkeypatch.setattr(messagebox,'askyesno',lambda *a,**k:True)
    if tk._default_root is not None:
        grab=tk._default_root.grab_current()
        if grab is not None: grab.grab_release()
    root=tk.Tk(); host=BoxCalculatorGUI(root)
    try:
        host.load_phase6_project(source,open_designer=True);root.update()
        assert not errors
        assert host.receiving_dxf_group_mode_var.get()=='ALL'
        output=tmp_path/'out';output.mkdir()
        for attr in ('export_head_var','export_tail_var','export_door_var','export_base_plate_var','export_ib_var','export_ib_door_var'):
            getattr(host,attr).set(False)
        host.export_z_var.set(True)
        monkeypatch.setattr(filedialog,'askdirectory',lambda **kwargs: str(output))
        host.export_selected_dxf()
        assert not errors, errors
        def contents(): return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in output.iterdir() if p.is_file()}
        before=contents();assert len(before)==2
        for path in output.glob('*.dxf'):
            doc=ezdxf.readfile(path);assert doc.header['$INSUNITS']==4 and not doc.audit().errors
        visited=[]
        original=api.export_grouped_receiving_multibay_dxf
        def inject(saved,**kwargs):
            provider=kwargs['physical_bay_geometry_provider']
            def swapped(si,bi):
                visited.append(bi)
                own=provider(si,bi)
                if later_only:
                    if bi != 2:
                        return own
                elif bi not in (1, 2):
                    return own
                foreign = provider(si, 3 - bi)
                return foreign if mode=='carrier' else replace(own,geometry=foreign.geometry)
            return original(saved,**{**kwargs,'physical_bay_geometry_provider':swapped})
        monkeypatch.setattr(api,'export_grouped_receiving_multibay_dxf',inject)
        host.export_selected_dxf()
        assert errors == [('輸出失敗', '受電箱選取的板件與欄位不符。請重新開啟專案，確認欄位與板件後再出圖。')], errors
        assert any('RECEIVING_BAY_EXPORT_IDENTITY_MISMATCH' in record.message for record in caplog.records)
        assert visited == ([0, 1, 2] if later_only else [0, 1]), visited
        assert contents()==before
        assert (source.read_bytes(),source.stat().st_mtime_ns)==before_source
        assert {p.name for p in output.iterdir()} == set(before)
        errors.clear()
        monkeypatch.setattr(api,'export_grouped_receiving_multibay_dxf',original)
        host.export_selected_dxf()
        assert not errors, errors
        assert set(contents()) == set(before)
        for path in output.glob('*.dxf'):
            assert path.stat().st_mtime_ns != before[path.name][1]
            doc=ezdxf.readfile(path)
            assert doc.header['$INSUNITS']==4 and not doc.audit().errors
        assert (source.read_bytes(), source.stat().st_mtime_ns) == before_source
    finally:
        root.destroy()
