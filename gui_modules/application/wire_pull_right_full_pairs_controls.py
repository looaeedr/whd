"""Explicit right-cover pairs in the existing parameter workspace."""
from copy import deepcopy
import logging
import tkinter as tk
from tkinter import ttk
from ae_engine import manufacturing_api as api

log=logging.getLogger(__name__)
IDS=('right_shared_opening_cover_a','right_shared_opening_cover_b')

class RightFullPairsControls:
    def __init__(self, owner):
        self.owner=owner; self.pending=None; self.withdrawal_candidate=None; self._restoring=False
        self.inputs=[]
        self.frame=ttk.LabelFrame(owner._right_strip_frame,text='右側雙蓋｜明示配對孔與正式確認')
        ttk.Label(self.frame,text='座標以右側實體面為基準（毫米）；請逐片輸入。').pack(anchor='w')
        self.fields=[]
        for index in range(2):
            r=ttk.Frame(self.frame);r.pack(anchor='w');ttk.Label(r,text=f'蓋板 {index+1}').pack(side='left');fields={}
            for key,label in (('u0','角 U1'),('v0','角 V1'),('u1','角 U2'),('v1','角 V2'),('rotation','起始角度'),('group','補孔識別'),('u','補孔 U'),('v','補孔 V'),('angle','補孔角度')):
                ttk.Label(r,text=label).pack(side='left');v=fields[key]=tk.StringVar(owner.frame);entry=ttk.Entry(r,textvariable=v,width=6);entry.pack(side='left');self.inputs.append(entry);v.trace_add('write',self._changed)
            self.fields.append(fields)
        r=ttk.Frame(self.frame);r.pack(anchor='w');ttk.Label(r,text='最大孔距（毫米）').pack(side='left');self.pitch=tk.StringVar(owner.frame);entry=ttk.Entry(r,textvariable=self.pitch,width=7);entry.pack(side='left');self.inputs.append(entry);self.pitch.trace_add('write',self._changed)
        self.preview_button=ttk.Button(r,text='預覽右側配對孔',command=self.preview);self.preview_button.pack(side='left')
        self.cancel_button=ttk.Button(r,text='取消預覽',command=self.cancel);self.cancel_button.pack(side='left')
        self.confirm_button=ttk.Button(r,text='確認正式配對孔',command=self.confirm);self.confirm_button.pack(side='left')
        self.withdraw_preview_button=ttk.Button(r,text='預覽撤回正式配對孔',command=self.preview_withdrawal);self.withdraw_preview_button.pack(side='left')
        self.withdraw_confirm_button=ttk.Button(r,text='確認撤回正式配對孔',command=self.confirm_withdrawal);self.withdraw_confirm_button.pack(side='left')
        self.refresh()

    def refresh(self):
        version=(getattr(self.owner,'_source_snapshot',None) or {}).get('wire_pull_standard',{}).get('version')
        show=version in (37,39) and not getattr(self.owner,'_dirty',False) and not self.owner.controller.has_draft
        if show and not self.frame.winfo_manager(): self.frame.pack(fill='x')
        elif not show and self.frame.winfo_manager(): self.frame.pack_forget()
        self.confirm_button.state(('!disabled',) if show and version==37 and self.pending else ('disabled',))
        self.preview_button.state(('!disabled',) if show and version==37 and self.pending is None else ('disabled',))
        self.cancel_button.state(('!disabled',) if self.pending is not None else ('disabled',))
        self.withdraw_preview_button.state(('!disabled',) if show and version==39 and self.pending is None else ('disabled',))
        self.withdraw_confirm_button.state(('!disabled',) if show and version==39 and self.withdrawal_candidate is not None else ('disabled',))
        for widget in self.inputs:
            widget.state(('!disabled',) if show and version==37 else ('disabled',))

    def restore_formal_fields(self, record):
        self._restoring=True
        try:
            self.pitch.set(str(record['max_pitch_mm']))
            for index,(key,fields) in enumerate(zip(IDS,self.fields)):
                bounds=record['bounds_by_cover'][key]
                for name,value in zip(('u0','v0','u1','v1'),bounds['corner_centers_uv']):
                    fields[name].set(str(value))
                fields['rotation'].set(str(bounds['first_rotation_deg']))
                row,=tuple(r for r in record['extra_screw_rows'] if r['cover_index']==index)
                for name,field in (('group','group_id'),('u','host_u'),('v','host_v'),('angle','cover_slot_rotation_deg')):
                    fields[name].set(str(row[field]))
        finally:
            self._restoring=False

    def _changed(self,*_):
        if not self._restoring and self.pending is not None:
            self.cancel();self.owner.status.set('輸入已變更；請重新預覽。')

    def _options(self,source):
        rows=source['wire_pull_standard']['right_shared_strip_check']['screws'];bounds={};extras=[]
        for i,fields in enumerate(self.fields):
            get=lambda k:fields[k].get().strip()
            candidates=[r for r in rows if r['cover_index']==i]
            if len(candidates)!=1: raise ValueError('existing pair source')
            old=candidates[0];group=get('group')
            if not group: raise ValueError('group required')
            bounds[IDS[i]]={'corner_centers_uv':tuple(float(get(k)) for k in ('u0','v0','u1','v1')),'first_rotation_deg':int(get('rotation'))}
            extras.append(dict(group_id=group,cover_index=i,host_u=float(get('u')),host_v=float(get('v')),
                cover_slot_width_mm=old['cover_slot_width_mm'],cover_slot_length_mm=old['cover_slot_length_mm'],
                cover_slot_rotation_deg=int(get('angle')),strip_diameter_mm=old['strip_diameter_mm']))
        return dict(bounds_by_cover=bounds,max_pitch_mm=float(self.pitch.get()),extra_screw_rows=extras)

    def preview(self):
        o=self.owner
        try:
            o._require_current_source();source=o.controller.committed_snapshot()
            if (source.get('wire_pull_standard',{}).get('version')!=37 or o._dirty or o.controller.has_draft or o._preview is not None): raise ValueError('source stale')
            opts=self._options(source);guard=o._mixed_strip_saved_state(source)
            proposal,result,_=api.preview_wire_pull_right_full_pairs_workspace(source,expected_snapshot=o._source_snapshot,**opts)
            o._mixed_strip_guard=guard;o._require_mixed_strip_saved_state();o._require_current_source()
            o._mesh_selected_face=('box_body','right')
            o._display(proposal,result,confirmed=True,keep_selected_opening=True)
            self.pending=(deepcopy(source),deepcopy(opts),result);o._right_strip_pending=(result,frozenset());o._preview=(proposal,source,result)
            o.status.set('配對孔預覽尚未確認；取消可保留原專案。')
            o._right_strip_timer=o.frame.after(250,o._watch_right_strip);self.refresh();return True
        except (ValueError,TypeError,KeyError,OverflowError,OSError):
            log.exception('Right full pairs preview rejected');o._mixed_strip_guard=None;o.status.set('輸入或來源無法驗證；請檢查各蓋座標、補孔及孔距。');return False

    def cancel(self):
        o=self.owner
        if self.pending is None:return False
        if o._right_strip_timer is not None:o.frame.after_cancel(o._right_strip_timer);o._right_strip_timer=None
        was_withdrawal=self.withdrawal_candidate is not None
        self.pending=None;self.withdrawal_candidate=None;o._right_strip_pending=None;o._preview=None;o._mixed_strip_guard=None
        if was_withdrawal:o._check_banner.grid_remove()
        o._display(o._committed_proposal,o._committed_result,confirmed=True,keep_selected_opening=True)
        o.status.set('已取消配對孔預覽，保留原專案。');self.refresh();return True

    def clear_on_open(self):
        o=self.owner
        if o._right_strip_timer is not None:o.frame.after_cancel(o._right_strip_timer);o._right_strip_timer=None
        self.pending=None;self.withdrawal_candidate=None;o._right_strip_pending=None;o._preview=None;o._mixed_strip_guard=None

    def preview_withdrawal(self):
        o=self.owner
        try:
            from pathlib import Path
            o._require_current_source(); source=o.controller.committed_snapshot()
            if (source.get('wire_pull_standard',{}).get('version')!=39 or o._dirty
                    or o.controller.has_draft or o._preview is not None
                    or not o.controller.project_path):
                raise ValueError('source stale')
            path=Path(o.controller.project_path)
            candidate,(proposal,result,_),digest=api.preview_wire_pull_saved_right_full_pairs_withdrawal(
                path,snapshot=source,expected_snapshot=o._source_snapshot)
            o._mixed_strip_guard=(path,digest)
            o._require_mixed_strip_saved_state();o._require_current_source()
            self.withdrawal_candidate=deepcopy(candidate)
            self.pending=(deepcopy(source),None,result)
            o._right_strip_pending=(result,frozenset());o._preview=(proposal,deepcopy(candidate),result)
            o._mesh_selected_face=('box_body','right')
            o._display(proposal,result,confirmed=True,keep_selected_opening=True)
            o._check_banner.configure(text='撤回正式配對孔預覽：保留雙蓋、固定條及封頭尾；尚未確認，不可正式出圖。')
            o._check_banner.grid(row=2,column=0,columnspan=5,sticky='w')
            o.status.set('撤回預覽尚未確認；取消可保留原正式專案。')
            o._right_strip_timer=o.frame.after(250,o._watch_right_strip);self.refresh();return True
        except (ValueError,TypeError,KeyError,OverflowError,OSError):
            log.exception('Right full pairs withdrawal preview rejected')
            if self.pending is not None:self.cancel()
            else:o._mixed_strip_guard=None
            o.status.set('無法預覽撤回；請核對已存專案並重新開啟。');return False

    def confirm_withdrawal(self):
        o=self.owner
        if self.pending is None or self.withdrawal_candidate is None:return False
        try:
            expected,_,preview=self.pending
            o._require_current_source();o._require_mixed_strip_saved_state()
            source=o.controller.committed_snapshot()
            if (o._dirty or o.controller.has_draft or o._preview is None
                    or o._preview[1]!=self.withdrawal_candidate):
                raise ValueError('draft changed')
            candidate,(proposal,result,_)=api.withdraw_wire_pull_right_full_pairs_manufacturing_source(
                source,expected_snapshot=expected,include_workspace=True,
                expected_withdrawn_snapshot=self.withdrawal_candidate)
            if result.geometry!=preview.geometry:raise ValueError('preview changed')
            o._require_mixed_strip_saved_state();o._require_current_source()
            self.clear_on_open();o._commit_right_strip_view(candidate,proposal,result)
            o.status.set('已撤回正式配對孔，保留原雙蓋及固定條；請儲存專案。此配置僅供檢查。');return True
        except (ValueError,TypeError,KeyError,OverflowError,OSError):
            log.exception('Right full pairs withdrawal rejected');self.cancel()
            o.status.set('來源或預覽已變更；請重新開啟並預覽撤回。');return False

    def confirm(self):
        o=self.owner
        if self.pending is None or self.withdrawal_candidate is not None:return False
        try:
            source,opts,preview=self.pending;o._require_current_source();o._require_mixed_strip_saved_state()
            if o._dirty or o.controller.has_draft or self._options(source)!=opts:raise ValueError('draft changed')
            candidate=api.confirm_wire_pull_right_full_pairs_manufacturing_source(source,expected_snapshot=o._source_snapshot,manufacturing_confirmed=True,**opts)
            proposal,result,_=api.project_wire_pull_right_full_pairs_workspace(candidate)
            if result.geometry!=preview.geometry:raise ValueError('preview changed')
            o._require_mixed_strip_saved_state();o._require_current_source()
            self.clear_on_open();o._commit_right_strip_view(candidate,proposal,result)
            o.status.set('已確認右側配對孔；請另存專案後使用正式出圖。');return True
        except (ValueError,TypeError,KeyError,OverflowError,OSError):
            log.exception('Right full pairs confirmation rejected');self.cancel();o.status.set('來源或輸入已變更；請重新開啟並預覽。');return False
