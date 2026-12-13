"""Explicit operator input for body pairs on an existing saved mixed source."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import logging
import tkinter as tk
from tkinter import ttk, messagebox

from ae_engine import manufacturing_api as api


_LOGGER = logging.getLogger(__name__)


def _diagnostic(error):
    # The raw error remains available for technical diagnosis only.
    _LOGGER.error('Mixed body-pair source rejected: %s', error, exc_info=(type(error), error, error.__traceback__))
    code = str(error)
    if 'SOURCE_CHANGED' in code or 'SOURCE_STALE' in code:
        return '專案來源已變更；請重新開啟專案並再次輸入配對孔。'
    if code.startswith('WIRE_PULL_MIXED_PAIR_') or code.startswith('WIRE_PULL_MIXED_U_STRIP_SCREW_'):
        return '配對孔格式、位置或材料不符合條件；請檢查各組資料後重新確認。'
    if code in ('請依指定格式輸入每組資料。', '請輸入箱身配對孔資料。'):
        return '配對孔資料格式不正確；請檢查每組欄位後重新輸入。'
    if code in ('請先存檔並確認四蓋固定條來源。', '請先確認或取消目前變更。'):
        return code
    return '無法確認配對孔來源；請檢查資料並重新開啟專案後再試。'


class WirePullMixedBodyPairsControls:
    def __init__(self, host, source_controls):
        self.host = host
        self.designer = host.fold_designer_app
        self.controller = host.project_controller
        self.source_controls = source_controls
        self.frame = ttk.LabelFrame(source_controls.frame, text='四蓋箱身配對孔', padding=4)
        self.frame.pack(fill='x', pady=4)
        ttk.Label(self.frame, text='逐組輸入識別、蓋板編號、U、V、長孔寬、長孔長、方向角、底孔直徑；以分號分隔。', wraplength=490).pack(anchor='w')
        self.rows = tk.StringVar(self.frame, value='')
        self.entry = ttk.Entry(self.frame, textvariable=self.rows, width=60)
        self.entry.pack(fill='x')
        self.button = ttk.Button(self.frame, text='確認箱身配對孔並建立出圖來源', command=self.confirm)
        self.button.pack(anchor='w')
        self.status = tk.StringVar(self.frame, value='請先存檔並確認四蓋固定條來源，再輸入箱身配對孔。')
        ttk.Label(self.frame, textvariable=self.status, wraplength=490).pack(anchor='w')

    def restore(self, snapshot):
        self.rows.set('')
        version = snapshot.get('wire_pull_standard', {}).get('version')
        self.frame.pack_forget()
        if version in (1, 25, 30, 31, 32, 33):
            self.frame.pack(fill='x', pady=4)
        if version == 25:
            self.status.set('請輸入箱身配對孔，確認後另存專案；孔位由系統驗證。')
            self.entry.state(('!disabled',))
            self.button.state(('!disabled',))
        elif version in (30, 32):
            self.status.set(('平板' if version == 32 else 'L 型') + '主固定條已存；請輸入四片蓋板的明示箱身配對孔，再確認正式來源。')
            self.entry.state(('!disabled',))
            self.button.state(('!disabled',))
        elif version in (31, 33):
            record = snapshot.get('wire_pull_standard', {}).get('left_mixed_flat_primary_formal' if version == 33 else 'left_mixed_l_primary_formal', {})
            self.rows.set('; '.join(','.join(map(str, (
                row['group_id'], row['cover_id'].rsplit('_', 1)[-1], row['host_u'], row['host_v'],
                row['cover_slot_width_mm'], row['cover_slot_length_mm'],
                row['cover_slot_rotation_deg'], row['strip_diameter_mm'],
            ))) for row in record.get('body_screw_rows', ())))
            self.status.set(('平板' if version == 33 else 'L 型') + '正式配對孔已確認。重新開啟專案時會重算，正式出圖只產生一份合圖 DXF。')
            self.entry.state(('disabled',))
            self.button.state(('disabled',))
        else:
            self.status.set('請先存檔並確認四蓋固定條來源，再輸入箱身配對孔。')
            self.entry.state(('disabled',))
            self.button.state(('disabled',))

    def close(self):
        if self.frame.winfo_exists():
            self.frame.destroy()

    def _rows(self):
        result = []
        for group in self.rows.get().split(';'):
            if not group.strip():
                continue
            fields = [x.strip() for x in group.split(',')]
            if len(fields) != 8 or fields[1] not in ('1','2','3','4'):
                raise ValueError('請依指定格式輸入每組資料。')
            key, cover, u, v, width, length, angle, diameter = fields
            result.append(dict(group_id=key, strip_id='box_body', cover_id='left_mixed_cover_'+cover,
                host_u=float(u), host_v=float(v), cover_slot_width_mm=float(width),
                cover_slot_length_mm=float(length), cover_slot_rotation_deg=int(angle),
                strip_diameter_mm=float(diameter)))
        if not result:
            raise ValueError('請輸入箱身配對孔資料。')
        return result

    def confirm(self):
        controls = self.source_controls
        try:
            controls._require_current_source()
            source = self.controller.committed_snapshot()
            version = source.get('wire_pull_standard', {}).get('version')
            if version not in (25, 30, 32):
                raise ValueError('請先存檔並確認四蓋固定條來源。')
            if controls._dirty or controls._preview is not None or self.controller.has_draft:
                raise ValueError('請先確認或取消目前變更。')
            entered = self.rows.get()
            rows = self._rows()
            path, digest = controls._mixed_strip_saved_state(source)
            epoch = self.controller.project_load_epoch
            if not messagebox.askyesno('確認配對孔來源', '確認以輸入的箱身配對孔建立出圖來源？', default='no', parent=self.frame):
                self.status.set('已取消確認，專案未變更。')
                return False
            if version == 32:
                candidate = api.confirm_wire_pull_left_mixed_flat_manufacturing_source(
                    source, expected_snapshot=source, body_screw_rows=rows, manufacturing_confirmed=True)
                proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_flat_manufacturing_workspace(candidate)
            elif version == 30:
                candidate = api.confirm_wire_pull_left_mixed_l_manufacturing_source(
                    source, expected_snapshot=source, body_screw_rows=rows,
                    manufacturing_confirmed=True)
                proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_l_manufacturing_workspace(candidate)
            else:
                candidate = api.confirm_wire_pull_left_mixed_u_strip_manufacturing_source(
                    source, expected_snapshot=source, identity=('box_body','left'),
                    body_screw_rows=rows, manufacturing_confirmed=True)
                proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_manufacturing_workspace(candidate)
            controls._require_current_source()
            if (self.rows.get() != entered or self.controller.project_load_epoch != epoch
                    or self.controller.committed_snapshot() != source
                    or Path(self.controller.project_path or '') != path
                    or sha256(path.read_bytes()).hexdigest() != digest):
                raise ValueError('WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED')
            # Render before committing, then recheck the file and visible
            # fields: either can change while rendering processes UI events.
            old_proposal, old_result = controls.proposal, controls._committed_result
            old_dimensions = getattr(self.designer, '_phase6_committed_source_dimensions', None)
            try:
                controls._display(proposal, result, confirmed=True, display_dimensions=dimensions)
                controls._require_current_source()
                if (self.rows.get() != entered or self.controller.project_load_epoch != epoch
                        or self.controller.committed_snapshot() != source
                        or Path(self.controller.project_path or '') != path
                        or sha256(path.read_bytes()).hexdigest() != digest):
                    raise ValueError('WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED')
                self.controller.confirm_designer(candidate)
            except Exception:
                controls._display(old_proposal, old_result, confirmed=True, display_dimensions=old_dimensions)
                raise
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            controls.restore(candidate)
            self.restore(candidate)
            controls.status.set('L 型主條與箱身配對孔來源已確認；請另存後正式出圖。'
                                if version == 30 else '配對孔來源已確認；請先儲存，再正式出圖。')
            return True
        except Exception as exc:
            self.status.set(_diagnostic(exc))
            return False
