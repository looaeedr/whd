"""Real saved four-Bay Main export rejects cross-Bay carrier and scene swaps."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import tkinter as tk
from tkinter import messagebox

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from gui import BoxCalculatorGUI
from gui_modules.project import export_actions as actions
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue1502_single_button_full_csv_receiving_export import _flags
from tests.test_issue3414_saved_c_divider_source import KEY, actual_sources


@pytest.mark.parametrize('mode', ['carrier', 'content'])
def test_native_same_topology_bay_swap_preserves_existing_dxfs(actual_sources, tmp_path, monkeypatch, mode):
    snapshot=deepcopy(actual_sources[0][0])
    snapshot['receiving_layout']=api.resize_receiving_operator_topology_with_removed_ids(snapshot['receiving_layout'],set_index=0,bay_count=4)[0]
    source=write_project(tmp_path/'four.p6fold', {'schema':PROJECT_SCHEMA,'snapshot':snapshot})
    before_source=source.read_bytes(); snapshot=read_project(source)['snapshot']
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
        flags=_flags(box_body=True,head=False,tail=False,door=False,base_plate=False,indicator_box=False,indicator_door=False)
        output=tmp_path/'out';output.mkdir()
        names, errs=actions._export_selected_resolved_parts(host,str(output),flags)
        assert not errs and len(names)==2
        def contents(): return {p.name:(sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns) for p in output.iterdir() if p.is_file()}
        before=contents();assert len(before)==2
        for path in output.glob('*.dxf'):
            doc=ezdxf.readfile(path);assert doc.header['$INSUNITS']==4 and not doc.audit().errors
        original=api.export_grouped_receiving_multibay_dxf
        def inject(saved,**kwargs):
            provider=kwargs['physical_bay_geometry_provider']
            def swapped(si,bi):
                own=provider(si,bi)
                if bi not in (1,2): return own
                foreign=provider(si,3-bi)
                return foreign if mode=='carrier' else replace(own,geometry=foreign.geometry)
            return original(saved,**{**kwargs,'physical_bay_geometry_provider':swapped})
        monkeypatch.setattr(api,'export_grouped_receiving_multibay_dxf',inject)
        with pytest.raises(ValueError,match='^RECEIVING_BAY_EXPORT_IDENTITY_MISMATCH$'):
            actions._export_selected_resolved_parts(host,str(output),flags)
        assert contents()==before
        assert source.read_bytes()==before_source
    finally:
        root.destroy()
