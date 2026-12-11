"""Real Tk/WebView2 scope and renderer parity for the Receiving canvas pilot."""
import hashlib
import json
import os
import sys
import time
import tkinter as tk

import pytest

from gui_modules.application.embedded_wire_pull_canvas import _drawing


@pytest.mark.requires_tk_display
@pytest.mark.skipif(sys.platform != "win32" or not os.getenv("WHD_EMBEDDED_CANVAS_ROOT"),
                    reason="requires explicitly provisioned Windows canvas host")
def test_saved_receiving_switches_four_scopes_without_retaining_old_surface(tmp_path):
    import fold_designer_bridge as b
    import gui
    from tests.test_issue2517_saved_two_sets_four_bays_bom_collision_gui_dxf import _saved_two_sets

    p, _, _, _ = _saved_two_sets(tmp_path)
    sha=hashlib.sha256(p.read_bytes()).hexdigest()
    root=tk.Tk(); host=gui.Phase6PrimaryApplication(root); control=None
    def until(predicate, duration=16):
        end=time.monotonic()+duration
        while time.monotonic()<end:
            root.update()
            if predicate(): return True
            time.sleep(.025)
        return False
    try:
        host.load_phase6_project(p,open_designer=True)
        app=host.fold_designer_app; ns=vars(b); comp=b._phase6_composition(app)
        b._phase6_show_assembly(app); root.update()
        control=app._phase6_vault_canvas_trial
        assert control.button.winfo_viewable()
        last=None; all_ids=set(); results=[]
        for si,bi in [(0,0),(0,1),(1,0),(1,1)]:
            select=comp.receiving_adapter(ns)
            select.select_set(si+1);select.select_bay(bi+1)
            comp.sync_receiving_current_bay(ns)
            app.submit_update_intent("geometry",commit=True)
            b._phase6_show_assembly(app)
            assert until(lambda:control._candidate() is not None), (control._session_context(),control.renderer.embedded_assembly_context)
            if last is not None:
                assert until(lambda:last.poll() is not None
                             and (control.session is None or control.session[2] is not last),5)
            frame=control._candidate()
            source=control._session_context()
            payload=json.loads(control._encode_candidate(frame))
            ids=set()
            for row,(key,scene,mesh) in zip(payload['parts'],frame[1],strict=True):
                part_id=json.loads(row['id'])
                assert part_id==[*source[-1],'part',key]
                assert row['flat']==json.loads(json.dumps([_drawing(q) for q in scene.primitives]))
                assert row['triangles']==json.loads(json.dumps(mesh))
                ids.add(row['id'])
            assert len(ids)==len(frame[1]) and not (ids&all_ids)
            all_ids.update(ids)
            for row,(key,role,mesh) in zip(payload['auxiliary'],frame[2],strict=True):
                assert json.loads(row['id'])==[*source[-1],role,key]
                assert 'flat' not in row
            assert until(lambda:control.session is not None and (control.session[0]/'ready').is_file()),control.owner.status.get()
            work,child,last,_=control.session
            assert child.winfo_viewable() and last.poll() is None
            assert json.loads((work/'site'/'scene.json').read_text(encoding='utf-8'))==payload
            results.append((source[-1],len(ids),len(payload['auxiliary'])))
        control.button.invoke()
        assert until(lambda:control.session is None and last.poll() is not None,5)
        assert len(all_ids)==44
        assert hashlib.sha256(p.read_bytes()).hexdigest()==sha
        assert all(physical == 11 and aux == 3 for _, physical, aux in results)
    finally:
        if control is not None: control.close()
        root.destroy()
