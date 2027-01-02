"""Wire-pull source inputs mounted in the existing Primary global settings.

Only operator input and view selection live here. The Primary controller owns
committed state; the common resolver owns material, faces, joints and mesh.
"""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4
import tkinter as tk
from tkinter import messagebox, ttk

from ae_engine import manufacturing_api as api
from gui_modules.application.wire_pull_operator_copy import (
    DUAL_FASTENER_CHECK_GUIDANCE, fixed_group_error_text, folded_cover_error_text,
    folded_cover_width_error_text,
    head_tail_fastener_manufacturing_source_error_text,
    folded_pair_withdrawal_error_text, opposed_seal_error_text, single_cover_seal_error_text,
    strip_error_text, withdrawal_error_text, part_fold_error_text,
    rear_cover_transaction_error_text, ordinary_source_error_text,
    three_cover_source_error_text, side_anchor_error_text, manual_hole_error_text,
    multiple_cover_operation_error_text,
    head_tail_cover_preview_text, head_tail_cover_error_text, rear_corner_error_text,
    head_tail_fastener_band_preview_text, head_tail_fastener_band_error_text,
    three_cover_preview_text, three_cover_preview_error_text, independent_cover_error_text,
    left_pair_error_text, left_pair_saved_warning_text,
)


_REAR_FACE = ('box_body', 'rear')
_RIGHT_FACE = ('box_body', 'right')
_LEFT_FACE = ('box_body', 'left')
_HEAD_FACE = ('head', 'outer')
_TAIL_FACE = ('tail', 'outer')
_SAVED_STRIP_PARENT_FOLD_VERSIONS = (11, 25, 30, 32, 40)
_FACE_LABELS = {
    ('lid', 'outer'): '前面',
    ('head', 'outer'): '封頭上面',
    ('tail', 'outer'): '封尾下面',
    _REAR_FACE: '後面',
    ('box_body', 'left'): '左側',
    ('box_body', 'right'): '右側',
}


# Presentation labels only. The original IDs still go to the Engine.
_FOLD_CHECK_CHOICES = {
    'face': {'左面': 'left', '右面': 'right'},
    'edge': {'U 起點邊': 'u_min', 'V 終點邊': 'v_max'},
    'axis': {'沿 X 軸': 'X', '沿 Y 軸': 'Y'},
    'relation': {'貼外': 'OVERLAY', '嵌入': 'INSERT'},
}


class WirePullSourceControls:
    def __init__(self, host):
        self.host = host
        self.designer = designer = host.fold_designer_app
        self.controller = host.project_controller
        from gui_modules.application.receiving_scroll_view import make_scrollable_frame
        self._scroll_host, self.frame, self._scroll_viewport = make_scrollable_frame(
            designer.parameter_settings_window, tk=tk, ttk=ttk, width=620, height=480,
        )
        self.show_in_parameter_window()
        designer.parameter_lock_button.state(("!disabled",))
        self.fields = {name: designer.left_global_vars[key] for name, key in
                       zip(('width', 'height', 'depth', 'thickness'), ('w', 'h', 'd', 't'))}
        self._parked_dimensions = tuple(var.get() for var in self.fields.values())
        # Reuse the ordinary W/H/D/T entries. The legacy settings callback is
        # already gated by the source-result mode, not a second geometry owner.
        for cell in designer.left_global_cells.values():
            for widget in cell.winfo_children():
                if isinstance(widget, ttk.Entry):
                    widget.state(('!disabled',))
        self._opening_override_widgets = []
        self._opening_manual_override = tk.BooleanVar(self.frame, value=False)
        from gui_modules.application.wire_pull_hole_defaults_controls import WirePullHoleDefaultsControls
        self._hole_defaults_controls = WirePullHoleDefaultsControls(self)
        ttk.Checkbutton(self.frame, text="進階：手動開口 U/V（預設用 FW）",
                        variable=self._opening_manual_override,
                        command=self._sync_opening_override_visibility).pack(anchor="w")
        self.front_seal_enabled = tk.BooleanVar(self.frame)
        self.front_seal_button = ttk.Checkbutton(
            self.frame, text='前蓋封印孔', variable=self.front_seal_enabled,
            command=self._front_seal_changed,
        )
        self.front_seal_button.pack(anchor='w')
        self._side_anchor_frame = ttk.LabelFrame(self.frame, text='實體板面壁虎孔｜座標 (mm)')
        self._side_anchor_frame.pack(fill='x')
        self.side_anchor_face = tk.StringVar(self.frame, value='左側')
        # Display names map to explicit physical identities, never geometric calculations.
        self._wall_anchor_faces = {'左側': ('box_body', 'left'), '右側': ('box_body', 'right'),
                                   '後側': ('box_body', 'rear'),
                                   '封頭外側': ('head', 'outer'), '封尾外側': ('tail', 'outer'),
                                   '蓋板外側': ('lid', 'outer')}
        row = ttk.Frame(self._side_anchor_frame); row.pack(anchor='w')
        ttk.Label(row, text='實體面').pack(side='left')
        self.side_anchor_face_picker = ttk.Combobox(row, textvariable=self.side_anchor_face,
                                                     values=tuple(self._wall_anchor_faces), state='readonly', width=10)
        self.side_anchor_face_picker.pack(side='left')
        self.side_anchor_face_picker.bind('<<ComboboxSelected>>', lambda _: self._side_anchor_face_changed())
        # Keep original control identities for existing UV callers. Only their
        # displayed coordinate labels change for the rear's World XY source.
        self.side_anchor_fields = {axis:tk.StringVar(self.frame) for axis in ('U','V')}
        self.side_anchor_axis_labels = {axis:tk.StringVar(self.frame, value=axis) for axis in ('U','V')}
        self.side_anchor_space = tk.StringVar(self.frame, value='原板 U/V')
        ttk.Label(row, textvariable=self.side_anchor_space).pack(side='left')
        self._side_anchor_entries = []
        for axis, variable in self.side_anchor_fields.items():
            ttk.Label(row, textvariable=self.side_anchor_axis_labels[axis]).pack(side='left')
            entry = ttk.Entry(row, textvariable=variable, width=7); entry.pack(side='left')
            self._side_anchor_entries.append(entry)
        self.side_anchor_add_button = ttk.Button(row, text='預覽新增', command=lambda: self._stage_side_anchor('add'))
        self.side_anchor_add_button.pack(side='left')
        groups = ttk.Frame(self._side_anchor_frame); groups.pack(anchor='w')
        self.side_anchor_group = tk.StringVar(self.frame)
        self.side_anchor_group_picker = ttk.Combobox(groups, textvariable=self.side_anchor_group, state='readonly', width=20)
        self.side_anchor_group_picker.pack(side='left')
        self.side_anchor_group_picker.bind('<<ComboboxSelected>>', lambda _: self._show_side_anchor_group())
        self.side_anchor_move_button = ttk.Button(groups, text='預覽移動', command=lambda: self._stage_side_anchor('move'))
        self.side_anchor_remove_button = ttk.Button(groups, text='預覽撤除', command=lambda: self._stage_side_anchor('remove'))
        self.side_anchor_move_button.pack(side='left'); self.side_anchor_remove_button.pack(side='left')
        self._side_anchor_widgets = (self.side_anchor_face_picker, self.side_anchor_group_picker,
                                     *self._side_anchor_entries, self.side_anchor_add_button,
                                     self.side_anchor_move_button, self.side_anchor_remove_button)
        self._side_anchor_pending = None
        self.rear_opening_enabled = tk.BooleanVar(self.frame)
        self.rear_face_bounds = tk.StringVar(self.frame)
        self.status = tk.StringVar(self.frame)
        self._corner_preview_active = False
        self._head_corner_pending = None
        self._tail_corner_pending = None
        self._head_corner_frame = ttk.LabelFrame(self.frame, text='封頭後側兩角｜截角尺寸（T 倍數）')
        self.head_corner_amount = tk.StringVar(self.frame)
        ttk.Label(self._head_corner_frame, text='截角類型不變；確認後可保存 CHECK，不可正式出圖。').pack(anchor='w')
        corner_row = ttk.Frame(self._head_corner_frame)
        corner_row.pack(anchor='w')
        ttk.Entry(corner_row, textvariable=self.head_corner_amount, width=9).pack(side='left')
        self.head_corner_preview_button = ttk.Button(
            corner_row, text='預覽截角', command=self.preview_head_corner)
        self.head_corner_preview_button.pack(side='left')
        self.head_corner_confirm_button = ttk.Button(
            corner_row, text='確認截角', command=self.confirm_head_corner)
        self.head_corner_confirm_button.pack(side='left')
        ttk.Button(corner_row, text='預覽還原原截角',
                   command=lambda: self.preview_head_corner(withdraw=True)).pack(side='left')
        ttk.Button(corner_row, text='取消截角預覽', command=self.cancel_head_corner).pack(side='left')
        self._tail_corner_frame = ttk.LabelFrame(self.frame, text='封尾後側兩角｜截角尺寸（T 倍數）')
        self.tail_corner_amount = tk.StringVar(self.frame)
        ttk.Label(self._tail_corner_frame, text='沿用既有截角種類；確認後可保存 CHECK，不可正式出圖。').pack(anchor='w')
        tail_corner_row = ttk.Frame(self._tail_corner_frame)
        tail_corner_row.pack(anchor='w')
        ttk.Entry(tail_corner_row, textvariable=self.tail_corner_amount, width=9).pack(side='left')
        self.tail_corner_preview_button = ttk.Button(
            tail_corner_row, text='預覽截角', command=self.preview_tail_corner)
        self.tail_corner_preview_button.pack(side='left')
        self.tail_corner_confirm_button = ttk.Button(
            tail_corner_row, text='確認截角', command=self.confirm_tail_corner)
        self.tail_corner_confirm_button.pack(side='left')
        ttk.Button(tail_corner_row, text='預覽還原原截角',
                   command=lambda: self.preview_tail_corner(withdraw=True)).pack(side='left')
        ttk.Button(tail_corner_row, text='取消截角預覽', command=self.cancel_tail_corner).pack(side='left')
        self._strip_pending = None
        self._mixed_strip_guard = None
        self._right_strip_pending = None
        self._right_strip_timer = None
        self._right_strip_frame = ttk.LabelFrame(self.frame, text='右側開口｜雙蓋與 U 型固定條')
        row = ttk.Frame(self._right_strip_frame)
        row.pack(anchor='w')
        self.right_strip_fields = {}
        self._right_strip_input_widgets = []
        for key, label in (('seam', '分割 U 座標（毫米）'), ('strip_t', '固定條厚度（毫米）'), ('cover_t', '蓋板一厚度（毫米）'), ('cover_t_b', '蓋板二厚度（毫米，空白同一）')):
            ttk.Label(row, text=label).pack(side='left')
            var = self.right_strip_fields[key] = tk.StringVar(self.frame)
            entry = ttk.Entry(row, textvariable=var, width=6)
            entry.pack(side='left')
            self._right_strip_input_widgets.append(entry)
        self.right_strip_use_screws = tk.BooleanVar(self.frame, value=False)
        screw_toggle = ttk.Checkbutton(self._right_strip_frame, text='明示兩組配對孔', variable=self.right_strip_use_screws)
        screw_toggle.pack(anchor='w')
        self._right_strip_input_widgets.append(screw_toggle)
        self.right_strip_screw_fields = []
        for i in range(2):
            row = ttk.Frame(self._right_strip_frame)
            row.pack(anchor='w')
            ttk.Label(row, text=f'蓋板 {i+1}').pack(side='left')
            fields = {}
            for key, label in (('u', 'U'), ('v', 'V'), ('slot_width', '長孔寬'), ('slot_length', '長孔長'), ('angle', '角度'), ('diameter', '條孔徑')):
                ttk.Label(row, text=label).pack(side='left')
                var = fields[key] = tk.StringVar(self.frame)
                entry = ttk.Entry(row, textvariable=var, width=5)
                entry.pack(side='left')
                self._right_strip_input_widgets.append(entry)
            self.right_strip_screw_fields.append(fields)
        self._right_strip_status_label = ttk.Label(self._right_strip_frame, text='僅供檢查，不可正式出圖。')
        self._right_strip_status_label.pack(anchor='w')
        row = ttk.Frame(self._right_strip_frame)
        row.pack(anchor='w')
        self.right_strip_preview_button = ttk.Button(row, text='預覽右側雙蓋與固定條', command=self.preview_right_strip)
        self.right_strip_preview_button.pack(side='left')
        ttk.Button(row, text='取消右側預覽', command=self.cancel_right_strip).pack(side='left')
        self.right_strip_confirm_button = ttk.Button(row, text='確認右側檢查', command=self.confirm_right_strip)
        self.right_strip_confirm_button.pack(side='left')
        self.right_strip_withdraw_button = ttk.Button(row, text='撤除右側檢查', command=self.withdraw_right_strip)
        self.right_strip_withdraw_button.pack(side='left')
        for var in (*self.right_strip_fields.values(), self.right_strip_use_screws, *(v for row in self.right_strip_screw_fields for v in row.values())):
            var.trace_add('write', self._right_strip_changed)
        from gui_modules.application.wire_pull_right_full_pairs_controls import RightFullPairsControls
        self._right_full_pairs = RightFullPairsControls(self)
        self._strip_frame = ttk.LabelFrame(self.frame, text='左側共用開口｜折邊固定條')
        self._strip_input_row = ttk.Frame(self._strip_frame)
        self._strip_input_row.pack(anchor='w')
        self.strip_axis = tk.StringVar(self.frame, value='左右')
        ttk.Label(self._strip_input_row, text='分割方向').pack(side='left')
        self._strip_axis_picker = ttk.Combobox(
            self._strip_input_row, textvariable=self.strip_axis, values=('左右','上下','混合'), state='readonly', width=5)
        self._strip_axis_picker.pack(side='left')
        self.strip_fields = {}
        for key, label in (('seam', '分割座標 mm'), ('thickness', '固定條厚度 mm')):
            ttk.Label(self._strip_input_row, text=label).pack(side='left')
            var = self.strip_fields[key] = tk.StringVar(self.frame)
            ttk.Entry(self._strip_input_row, textvariable=var, width=7).pack(side='left')
        self.strip_profile = tk.StringVar(self.frame, value='既有 U 型')
        ttk.Label(self._strip_input_row, text='固定條型式').pack(side='left')
        self._strip_profile_picker = ttk.Combobox(
            self._strip_input_row, textvariable=self.strip_profile,
            values=('既有 U 型', '平板', 'L 左折', 'L 右折'), state='readonly', width=9)
        self._strip_profile_picker.pack(side='left')
        self.strip_profile_fields = {}
        for key, label in (('seat', '座板料長 mm'), ('leg', '折邊料長 mm')):
            ttk.Label(self._strip_input_row, text=label).pack(side='left')
            var = self.strip_profile_fields[key] = tk.StringVar(self.frame)
            ttk.Entry(self._strip_input_row, textvariable=var, width=7).pack(side='left')
        self._strip_screw_frame = ttk.Frame(self._strip_frame)
        self._strip_screw_frame.pack(anchor='w')
        self.strip_screw_fields = []
        for i in range(2):
            row = ttk.Frame(self._strip_screw_frame)
            row.pack(anchor='w')
            ttk.Label(row, text=f'第 {i+1} 片蓋板').pack(side='left')
            fields = {}
            for key, label in (('u', 'U'), ('v', 'V'), ('slot_width', '長孔寬'),
                               ('slot_length', '長孔長'), ('angle', '角度'), ('diameter', '固定條孔徑')):
                ttk.Label(row, text=label).pack(side='left')
                var = fields[key] = tk.StringVar(self.frame)
                ttk.Entry(row, textvariable=var, width=5).pack(side='left')
            self.strip_screw_fields.append(fields)
        self._strip_hint = ttk.Label(
            self._strip_frame, text='從組合體選左面；蓋板使用箱體 TH。單向分割每片指定一組。')
        self._strip_hint.pack(anchor='w')
        self._mixed_strip_inputs_frame = ttk.Frame(self._strip_frame)
        self.mixed_strip_seam_v = tk.StringVar(self.frame)
        self.mixed_strip_priority = tk.StringVar(self.frame, value='自動')
        self.mixed_strip_rows = tk.StringVar(self.frame)
        self._mixed_strip_widget_row = ttk.Frame(self._mixed_strip_inputs_frame)
        self._mixed_strip_widget_row.pack(anchor='w')
        ttk.Label(self._mixed_strip_widget_row, text='V 分割座標 mm').pack(side='left')
        self._mixed_strip_seam_entry = ttk.Entry(
            self._mixed_strip_widget_row, textvariable=self.mixed_strip_seam_v, width=7)
        self._mixed_strip_seam_entry.pack(side='left')
        ttk.Label(self._mixed_strip_widget_row, text='連續條優先').pack(side='left')
        self._mixed_strip_priority_picker = ttk.Combobox(
            self._mixed_strip_widget_row, textvariable=self.mixed_strip_priority,
            values=('自動', 'U', 'V'), state='readonly', width=5)
        self._mixed_strip_priority_picker.pack(side='left')
        ttk.Label(self._mixed_strip_inputs_frame, wraplength=535,
                  text='混合分割：上方輸入 U。配對孔逐組以分號隔開：群組,條,蓋,U,V,槽寬,槽長,角度,孔徑。'
                       '條為 主／低段／高段，蓋為 1–4。未指定不排孔。').pack(anchor='w')
        self._mixed_strip_rows_entry = ttk.Entry(
            self._mixed_strip_inputs_frame, textvariable=self.mixed_strip_rows, width=70)
        self._mixed_strip_rows_entry.pack(fill='x')
        self._strip_axis_picker.bind('<<ComboboxSelected>>', lambda _: self._refresh_strip_controls())
        self._l_row = ttk.Frame(self._strip_frame)
        self._seam_edit_row = ttk.Frame(self._strip_frame)
        self.seam_edit_axis = tk.StringVar(self.frame)
        self.seam_edit_value = tk.StringVar(self.frame)
        ttk.Label(self._seam_edit_row, text='調整分割座標').pack(side='left')
        self.seam_edit_picker = ttk.Combobox(self._seam_edit_row, textvariable=self.seam_edit_axis,
                                             values=('U', 'V'), state='readonly', width=4)
        self.seam_edit_picker.pack(side='left')
        self.seam_edit_entry = ttk.Entry(self._seam_edit_row, textvariable=self.seam_edit_value, width=8)
        self.seam_edit_entry.pack(side='left')
        ttk.Label(self._seam_edit_row, text='毫米').pack(side='left')
        self.strip_seam_button = ttk.Button(self._seam_edit_row, text='預覽調整分割',
                                            command=lambda: self.preview_strip(change_seam=True))
        self.strip_seam_button.pack(side='left')
        self.l_side = tk.StringVar(self.frame)
        self.l_seat = tk.StringVar(self.frame)
        self.l_leg = tk.StringVar(self.frame)
        ttk.Label(self._l_row, text='主條樣式').pack(side='left')
        self.l_picker = ttk.Combobox(self._l_row, textvariable=self.l_side, width=5,
                                      values=('左折', '右折', '平板'), state='readonly')
        self.l_picker.pack(side='left')
        ttk.Label(self._l_row, text='座板料長（毫米）').pack(side='left')
        self.l_seat_entry = ttk.Entry(self._l_row, textvariable=self.l_seat, width=7)
        self.l_seat_entry.pack(side='left')
        ttk.Label(self._l_row, text='折邊料長（毫米）').pack(side='left')
        self.l_leg_entry = ttk.Entry(self._l_row, textvariable=self.l_leg, width=7)
        self.l_leg_entry.pack(side='left')
        row = ttk.Frame(self._strip_frame)
        row.pack(anchor='w')
        self.strip_preview_button = ttk.Button(row, text='預覽固定條', command=self.preview_strip)
        self.strip_direction_button = ttk.Button(row, text='預覽變更連續方向', command=lambda: self.preview_strip(change_direction=True))
        self.strip_remove_button = ttk.Button(row, text='預覽撤除固定條', command=lambda: self.preview_strip(remove=True))
        self.strip_confirm_button = ttk.Button(row, text='確認固定條變更', command=self.confirm_strip)
        self.strip_cancel_button = ttk.Button(row, text='取消固定條預覽', command=self.cancel_strip)
        for widget in (self.strip_preview_button, self.strip_direction_button, self.strip_remove_button,
                       self.strip_confirm_button, self.strip_cancel_button):
            widget.pack(side='left')
        self.rear_opening_fields = {}
        rear = ttk.Frame(self.frame)
        rear.pack(fill='x')
        self.rear_button = ttk.Checkbutton(rear, text='後側開口', variable=self.rear_opening_enabled)
        self.rear_button.pack(side='left')
        for key, label in zip(('left', 'bottom', 'right', 'top'), ('U左','V下','U右','V上')):
            self._opening_override_widgets.append(ttk.Label(rear, text=label))
            var = self.rear_opening_fields[key] = tk.StringVar(self.frame)
            self._opening_override_widgets.append(ttk.Entry(rear, textvariable=var, width=6))
        ttk.Label(self.frame, textvariable=self.rear_face_bounds).pack(anchor='w')
        self.right_opening_enabled = tk.BooleanVar(self.frame)
        self.right_face_bounds = tk.StringVar(self.frame)
        self.right_opening_fields = {}
        right = ttk.Frame(self.frame)
        right.pack(fill='x')
        self.right_button = ttk.Checkbutton(
            right, text='右側開口', variable=self.right_opening_enabled,
        )
        self.right_button.pack(side='left')
        for key, label in zip(('left', 'bottom', 'right', 'top'), ('U左','V下','U右','V上')):
            self._opening_override_widgets.append(ttk.Label(right, text=label))
            var = self.right_opening_fields[key] = tk.StringVar(self.frame)
            self._opening_override_widgets.append(ttk.Entry(right, textvariable=var, width=6))
        ttk.Label(self.frame, textvariable=self.right_face_bounds).pack(anchor='w')
        self.left_opening_enabled = tk.BooleanVar(self.frame)
        self.left_face_bounds = tk.StringVar(self.frame)
        self.left_opening_fields = {}
        left_side = ttk.Frame(self.frame)
        left_side.pack(fill='x')
        self.left_button = ttk.Checkbutton(
            left_side, text='左側開口', variable=self.left_opening_enabled,
        )
        self.left_button.pack(side='left')
        for key, label in zip(('left', 'bottom', 'right', 'top'), ('U左','V下','U右','V上')):
            self._opening_override_widgets.append(ttk.Label(left_side, text=label))
            var = self.left_opening_fields[key] = tk.StringVar(self.frame)
            self._opening_override_widgets.append(ttk.Entry(left_side, textvariable=var, width=6))
        ttk.Label(self.frame, textvariable=self.left_face_bounds).pack(anchor='w')
        self.head_opening_enabled = tk.BooleanVar(self.frame)
        self.head_face_bounds = tk.StringVar(self.frame)
        self.head_opening_fields = {}
        head = ttk.Frame(self.frame)
        head.pack(fill='x')
        self.head_opening_button = ttk.Checkbutton(
            head, text='封頭上面開口', variable=self.head_opening_enabled,
        )
        self.head_opening_button.pack(side='left')
        for key, label in zip(('left', 'bottom', 'right', 'top'), ('U左','V下','U右','V上')):
            self._opening_override_widgets.append(ttk.Label(head, text=label))
            var = self.head_opening_fields[key] = tk.StringVar(self.frame)
            self._opening_override_widgets.append(ttk.Entry(head, textvariable=var, width=6))
        ttk.Label(self.frame, textvariable=self.head_face_bounds).pack(anchor='w')
        self.tail_opening_enabled = tk.BooleanVar(self.frame)
        self.tail_face_bounds = tk.StringVar(self.frame)
        self.tail_opening_fields = {}
        tail = ttk.Frame(self.frame)
        tail.pack(fill='x')
        self.tail_opening_button = ttk.Checkbutton(
            tail, text='封尾下面開口', variable=self.tail_opening_enabled,
        )
        self.tail_opening_button.pack(side='left')
        for key, label in zip(('left', 'bottom', 'right', 'top'), ('U左','V下','U右','V上')):
            self._opening_override_widgets.append(ttk.Label(tail, text=label))
            var = self.tail_opening_fields[key] = tk.StringVar(self.frame)
            self._opening_override_widgets.append(ttk.Entry(tail, textvariable=var, width=6))
        ttk.Label(self.frame, textvariable=self.tail_face_bounds).pack(anchor='w')
        cover = ttk.Frame(self.frame)
        cover.pack(fill='x')
        self.cover_enabled = tk.BooleanVar(self.frame)
        self.cover_thickness = tk.StringVar(self.frame)
        self.cover_button = ttk.Checkbutton(cover, text='後面平板外貼蓋', variable=self.cover_enabled)
        self.cover_button.pack(side='left')
        self.cover_thickness_entry = ttk.Entry(cover, textvariable=self.cover_thickness, width=6)
        left_cover=ttk.Frame(self.frame)
        left_cover.pack(fill='x')
        self.left_cover_enabled=tk.BooleanVar(self.frame)
        self.left_cover_thickness=tk.StringVar(self.frame)
        self.left_cover_button=ttk.Checkbutton(left_cover,text='左側平板外貼蓋',
                                                variable=self.left_cover_enabled)
        self.left_cover_button.pack(side='left')
        self.left_cover_thickness_entry=ttk.Entry(left_cover,textvariable=self.left_cover_thickness,width=6)
        right_cover=ttk.Frame(self.frame)
        right_cover.pack(fill='x')
        self.right_cover_enabled=tk.BooleanVar(self.frame)
        self.right_cover_thickness=tk.StringVar(self.frame)
        self.right_cover_button=ttk.Checkbutton(right_cover,text='右側平板外貼蓋',
                                                 variable=self.right_cover_enabled)
        self.right_cover_button.pack(side='left')
        self.right_cover_thickness_entry=ttk.Entry(right_cover,textvariable=self.right_cover_thickness,width=6)
        self._left_opening_widgets = tuple(w for w in left_side.winfo_children() if isinstance(w, (ttk.Entry, ttk.Checkbutton)))
        self._raw_widgets = [w for row in (rear, right, left_side, head, tail)
                             for w in row.winfo_children() if isinstance(w, (ttk.Entry, ttk.Checkbutton))]
        self._raw_widgets.extend(w for cell in designer.left_global_cells.values()
                                 for w in cell.winfo_children() if isinstance(w, ttk.Entry))
        bar = ttk.Frame(self.frame)
        bar.pack(fill='x')
        self.preview_button = ttk.Button(bar, text='預覽開口／尺寸', command=self.preview)
        self.confirm_button = ttk.Button(bar, text='確認', command=self.confirm)
        self.cancel_button = ttk.Button(bar, text='取消', command=self.cancel)
        self.manual_holes_button = ttk.Button(bar, text='編輯所選板件人工孔', command=self.open_manual_holes)
        for button in (self.preview_button, self.confirm_button, self.cancel_button,
                       self.manual_holes_button):
            button.pack(side='left')
        fixed_groups = ttk.LabelFrame(
            self.frame, text='固定成對孔組（多選；箱身與外蓋同步）', padding=(4, 3),
        )
        fixed_groups.pack(fill='x', pady=(4, 0))
        self.fixed_group_list = tk.Listbox(
            fixed_groups, height=4, width=46, selectmode=tk.EXTENDED,
            exportselection=False,
        )
        self.fixed_group_list.pack(side='left', fill='both', expand=True)
        fixed_group_actions = ttk.Frame(fixed_groups)
        fixed_group_actions.pack(side='left', fill='y', padx=(4, 0))
        self.remove_fixed_groups_button = ttk.Button(
            fixed_group_actions, text='批次刪除', command=self.remove_fixed_groups,
        )
        self.remove_fixed_groups_button.pack(fill='x', pady=(0, 2))
        self.restore_fixed_groups_button = ttk.Button(
            fixed_group_actions, text='復原所選', command=self.restore_fixed_groups,
        )
        self.restore_fixed_groups_button.pack(fill='x')
        self._fixed_group_rows = ()
        folded = ttk.LabelFrame(self.frame, text='左面折邊蓋（僅檢視）')
        folded.pack(fill='x', pady=(4,0))
        self.fold_check_fields = {name: tk.StringVar(self.frame) for name in
                                  ('face','edge','axis','angle','relation','fold_length','core_length','span','thickness')}
        for name, label in (
            ('face', '面'), ('edge', '邊'), ('axis', '軸'), ('angle', '角度'), ('relation', '接合'),
        ):
            choices = ('-90', '90') if name == 'angle' else tuple(_FOLD_CHECK_CHOICES[name])
            ttk.Label(folded, text=label).pack(side='left')
            ttk.Combobox(folded, textvariable=self.fold_check_fields[name], values=choices,
                         state='readonly', width=7).pack(side='left')
        dims = ttk.Frame(self.frame); dims.pack(fill='x')
        for name,label in (('fold_length','折料'),('core_length','主料'),('span','跨度'),('thickness','厚度')):
            ttk.Label(dims,text=label).pack(side='left')
            ttk.Entry(dims,textvariable=self.fold_check_fields[name],width=6).pack(side='left')
        actions=ttk.Frame(self.frame);actions.pack(fill='x')
        self.fold_add_preview_button=ttk.Button(actions,text='預覽折蓋',command=self.preview_fold_check)
        self.fold_remove_preview_button=ttk.Button(actions,text='預覽撤蓋',command=self.preview_fold_withdraw)
        self.fold_confirm_button=ttk.Button(actions,text='確認折蓋變更',command=self.confirm_fold_check)
        self.fold_cancel_button=ttk.Button(actions,text='取消折蓋變更',command=self.cancel_fold_check)
        for button in (self.fold_add_preview_button,self.fold_remove_preview_button,self.fold_confirm_button,self.fold_cancel_button):
            button.pack(side='left')
        self._fold_check_pending=None
        pairs=ttk.LabelFrame(self.frame,text='左蓋配對孔檢視')
        pairs.pack(fill='x',pady=(4,0))
        self.left_pair_fields={name:tk.StringVar(self.frame) for name in
            ('group','host_type','host_diameter','host_u','host_v','cover_type','cover_diameter',
             'cover_u','cover_v','cover_slot_width','cover_slot_length','cover_slot_direction')}
        for side,label in (('host','箱身左面'),('cover','左蓋外面')):
            row=ttk.Frame(pairs);row.pack(fill='x')
            ttk.Label(row,text=label).pack(side='left')
            ttk.Label(row,text='孔型').pack(side='left')
            choices = ('圓孔',) if side == 'host' else ('圓孔', '長條孔')
            ttk.Combobox(row,textvariable=self.left_pair_fields[side+'_type'],values=choices,state='readonly',width=6).pack(side='left')
            for suffix,text in (('diameter','直徑'),('u','U'),('v','V')):
                ttk.Label(row,text=text).pack(side='left')
                ttk.Entry(row,textvariable=self.left_pair_fields[side+'_'+suffix],width=6).pack(side='left')
        slot=ttk.Frame(pairs);slot.pack(fill='x')
        for name,label in (('cover_slot_width','長條孔寬'),('cover_slot_length','長')):
            ttk.Label(slot,text=label).pack(side='left')
            ttk.Entry(slot,textvariable=self.left_pair_fields[name],width=6).pack(side='left')
        ttk.Label(slot,text='方向').pack(side='left')
        ttk.Combobox(slot,textvariable=self.left_pair_fields['cover_slot_direction'],
                     values=('沿 U','沿 V'),state='readonly',width=6).pack(side='left')
        row=ttk.Frame(pairs);row.pack(fill='x')
        ttk.Label(row,text='配對識別').pack(side='left')
        ttk.Entry(row,textvariable=self.left_pair_fields['group'],width=12).pack(side='left')
        self.left_pair_preview_button=ttk.Button(row,text='預覽配對',command=self.preview_left_pair)
        self.left_pair_remove_button=ttk.Button(row,text='預覽撤配對',command=self.preview_left_pair_withdraw)
        self.left_pair_confirm_button=ttk.Button(row,text='確認配對變更',command=self.confirm_left_pair)
        self.left_pair_cancel_button=ttk.Button(row,text='取消配對變更',command=self.cancel_left_pair)
        for button in (self.left_pair_preview_button,self.left_pair_remove_button,self.left_pair_confirm_button,self.left_pair_cancel_button):
            button.pack(side='left')
        self.folded_pair_manufacturing_button = ttk.Button(
            pairs, text='確認折邊蓋正式加工', command=self.confirm_folded_pair_manufacturing)
        self._left_pair_pending=None
        self._folded_pair_pending = None
        self._folded_pair_timer = None
        self._folded_pair_view = ttk.Frame(pairs)
        self._folded_pair_canvases = []
        for label in ('箱身左面', '左折蓋'):
            box = ttk.LabelFrame(self._folded_pair_view, text=label)
            box.pack(side='left', fill='both', expand=True)
            canvas = tk.Canvas(box, height=165, width=255, background='#191b22', highlightthickness=0)
            canvas.pack(fill='both', expand=True)
            self._folded_pair_canvases.append(canvas)
        for var in self.left_pair_fields.values():
            var.trace_add('write', self._folded_pair_input_changed)
        self._left_seal_frame = ttk.LabelFrame(self.frame, text='左蓋封印孔')
        self._left_seal_frame.pack(fill='x')
        self.left_seal_enabled = tk.BooleanVar(self.frame)
        self.left_seal_positions = tk.StringVar(self.frame)
        self._seal_enabled_widget=ttk.Checkbutton(self._left_seal_frame,text='啟用左蓋封印孔',
                        variable=self.left_seal_enabled)
        self._seal_enabled_widget.pack(anchor='w')
        self.left_seal_auto = tk.BooleanVar(self.frame)
        self.left_seal_offset = tk.StringVar(self.frame)
        self.left_seal_flip = tk.BooleanVar(self.frame)
        mode=ttk.Frame(self._left_seal_frame);mode.pack(fill='x')
        self._seal_auto_widget=ttk.Checkbutton(mode,text='依實際開口留邊排孔',variable=self.left_seal_auto)
        self._seal_auto_widget.pack(side='left')
        self.rear_seal_rail=tk.StringVar(self.frame)
        self._seal_rear_rail=ttk.Combobox(mode,textvariable=self.rear_seal_rail,width=7,
                                         values=('水平','垂直'),state='readonly')
        ttk.Label(mode,text='沿邊距角端（mm）').pack(side='left')
        ttk.Entry(mode,textvariable=self.left_seal_offset,width=7).pack(side='left')
        ttk.Checkbutton(mode,text='換對角',variable=self.left_seal_flip).pack(side='left')
        self._seal_position_label=ttk.Label(self._left_seal_frame,text='識別,U,V（毫米），以分號分隔；以左側實體面為基準')
        self._seal_position_label.pack(anchor='w')
        self._seal_position_entry=ttk.Entry(self._left_seal_frame,textvariable=self.left_seal_positions)
        self._seal_position_entry.pack(fill='x')
        row=ttk.Frame(self._left_seal_frame);row.pack(fill='x')
        self._seal_action_row=row
        self.left_seal_preview_button=ttk.Button(row,text='預覽封印',command=self.preview_left_seal)
        self.left_seal_confirm_button=ttk.Button(row,text='確認封印',command=self.confirm_left_seal)
        self.left_seal_cancel_button=ttk.Button(row,text='取消封印變更',command=self.cancel_fold_check)
        self.left_seal_remove_button=ttk.Button(row,text='預覽撤除設定',
            command=lambda:self.preview_left_seal(remove=True))
        for widget in (self.left_seal_preview_button,self.left_seal_confirm_button,
                       self.left_seal_cancel_button,self.left_seal_remove_button):
            widget.pack(side='left')
        self._left_seal_pending=None
        self._check_banner = tk.Label(designer.left_global_controls, text='折邊蓋 CHECK：僅供檢視，未授權正式 DXF 出圖。',
                                      fg='#a00000', font=('TkDefaultFont', 11, 'bold'), wraplength=480)
        self.dual_fastener_formal_confirm_button = ttk.Button(
            self.frame, text='確認雙蓋正式配對孔',
            command=self.confirm_dual_fastener_manufacturing,
        )
        ttk.Label(self.frame, textvariable=self.status, wraplength=480).pack(anchor='w')
        selection = ttk.Frame(self.frame)
        selection.pack(fill='x')
        ttk.Label(selection, text='3D 實體面').pack(side='left')
        self._mesh_face_selector = ttk.Combobox(selection, state='readonly', width=18)
        self._mesh_face_selector.configure(values=('未選取',))
        self._mesh_face_selector.current(0)
        self._mesh_face_selector.pack(side='left')
        self._mesh_face_selector.bind('<<ComboboxSelected>>', self._from_list)
        self._mesh_confirm_face_button = ttk.Button(selection, text='確認選取', command=self._confirm_face)
        self._mesh_cancel_face_button = ttk.Button(selection, text='取消選取', command=self._cancel_face)
        self._mesh_confirm_face_button.pack(side='left')
        self._mesh_cancel_face_button.pack(side='left')
        self._mesh_selected_face = self._confirmed_face = None
        self._edited_opening_face = None
        self._face_selection_opening_draft = None
        self._writing_face_selection_draft = False
        self._geometry = None
        self._identities = ()
        self._artist_colors = {}
        self._press = None
        self._loading = False
        self._preview = None
        self._flat_cover_fold_edit = None
        self._head_tail_check_pending = None
        self._head_tail_fastener_band_pending = None
        self._head_tail_fastener_band_committed_check = None
        self._head_fastener_manufacturing_pending = None
        self._head_tail_fastener_band_markers = []
        self._head_tail_fastener_band_draw_connection = None
        self._fixed_pair_check = None
        self._pending_part_fold_edit = None
        self._dirty_fields = set()
        self._dirty = False
        self._draft_removed = ()
        self._source_snapshot = None
        self._source_epoch = None
        canvas = self.axis.figure.canvas
        panel = designer._phase6_assembly_panel_owner
        self._assembly_cover_actions = ttk.Frame(panel.host)
        self._assembly_cover_actions.pack(fill='x', before=panel.canvas.master, pady=(0, 4))
        mode_row = ttk.Frame(self._assembly_cover_actions)
        mode_row.pack(fill='x')
        action_row = ttk.Frame(self._assembly_cover_actions)
        action_row.pack(fill='x')
        self._assembly_face_mode = tk.StringVar(master=panel.host, value='opening')
        self.assembly_opening_mode_button = ttk.Radiobutton(mode_row, text='開口選面', variable=self._assembly_face_mode, value='opening', command=self._assembly_face_mode_changed)
        self.assembly_cover_mode_button = ttk.Radiobutton(mode_row, text='套蓋選面', variable=self._assembly_face_mode, value='cover', command=self._assembly_face_mode_changed)
        for button in (self.assembly_opening_mode_button, self.assembly_cover_mode_button):
            button.pack(side='left')
        from .embedded_wire_pull_canvas import install_embedded_canvas
        self.embedded_canvas = install_embedded_canvas(self, mode_row)
        self.assembly_cover_preview_button = ttk.Button(action_row, text='預覽所選面蓋板', command=self._preview_assembly_cover)
        self.assembly_cover_confirm_button = ttk.Button(action_row, text='確認蓋板', command=self.confirm)
        self.assembly_cover_cancel_button = ttk.Button(action_row, text='取消預覽', command=self.cancel)
        for button in (self.assembly_cover_preview_button, self.assembly_cover_confirm_button, self.assembly_cover_cancel_button):
            button.pack(side='left')
        self.head_tail_fastener_band_id = tk.StringVar(master=panel.host)
        self.head_tail_fastener_band_polygon = tk.StringVar(master=panel.host)
        self.head_tail_fastener_band_centerline = tk.StringVar(master=panel.host)
        self._head_tail_fastener_band_frame = ttk.LabelFrame(
            self._assembly_cover_actions, text='封頭／封尾固定帶 CHECK（來源保存後重算）',
        )
        ttk.Label(
            self._head_tail_fastener_band_frame,
            text='座標使用所選真實 MountFace 的 U,V；由操作者明示，沒有預設位置。'
                 '確認只保存來源輸入；Save/Open 重新計算，不新增加工孔。',
            wraplength=340,
        ).pack(anchor='w')
        band_id_row = ttk.Frame(self._head_tail_fastener_band_frame)
        band_id_row.pack(fill='x')
        ttk.Label(band_id_row, text='固定帶 ID').pack(side='left')
        self.head_tail_fastener_band_id_entry = ttk.Entry(
            band_id_row, textvariable=self.head_tail_fastener_band_id, width=24,
        )
        self.head_tail_fastener_band_id_entry.pack(side='left', fill='x', expand=True)
        ttk.Label(
            self._head_tail_fastener_band_frame,
            text='固定帶多邊形 U,V;U,V;…',
        ).pack(anchor='w')
        self.head_tail_fastener_band_polygon_entry = ttk.Entry(
            self._head_tail_fastener_band_frame,
            textvariable=self.head_tail_fastener_band_polygon,
        )
        self.head_tail_fastener_band_polygon_entry.pack(fill='x')
        ttk.Label(
            self._head_tail_fastener_band_frame,
            text='中心線兩端 U,V;U,V',
        ).pack(anchor='w')
        self.head_tail_fastener_band_centerline_entry = ttk.Entry(
            self._head_tail_fastener_band_frame,
            textvariable=self.head_tail_fastener_band_centerline,
        )
        self.head_tail_fastener_band_centerline_entry.pack(fill='x')
        fastener_actions = ttk.Frame(self._head_tail_fastener_band_frame)
        fastener_actions.pack(fill='x')
        self.head_tail_fastener_band_preview_button = ttk.Button(
            fastener_actions, text='預覽固定帶 CHECK',
            command=self.preview_head_tail_fastener_band_check,
        )
        self.head_tail_fastener_band_preview_button.pack(side='left')
        self.head_tail_fastener_band_confirm_button = ttk.Button(
            fastener_actions, text='確認並保存 CHECK 輸入',
            command=self.confirm_head_tail_fastener_band_check,
        )
        self.head_tail_fastener_band_confirm_button.pack(side='left')
        self.head_tail_fastener_band_cancel_button = ttk.Button(
            fastener_actions, text='取消 CHECK',
            command=self.cancel_head_tail_fastener_band_check,
        )
        self.head_tail_fastener_band_cancel_button.pack(side='left')
        self._head_fastener_manufacturing_frame = ttk.LabelFrame(
            self._head_tail_fastener_band_frame,
            text='封頭／封尾正式加工（由已保存 v17 CHECK 另行確認）',
        )
        ttk.Label(
            self._head_fastener_manufacturing_frame,
            text='下方預覽仍是 v17 CHECK。只有再次明確確認後，Engine 才建立所選面的 v18 正式來源；'
                 '未確認 v17 仍不授權正式出圖。',
            wraplength=340,
        ).pack(anchor='w')
        manufacturing_actions = ttk.Frame(self._head_fastener_manufacturing_frame)
        manufacturing_actions.pack(fill='x')
        self.head_fastener_manufacturing_preview_button = ttk.Button(
            manufacturing_actions, text='預覽已保存封頭 CHECK',
            command=self.preview_head_fastener_manufacturing,
        )
        self.head_fastener_manufacturing_preview_button.pack(side='left')
        self.head_fastener_manufacturing_confirm_button = ttk.Button(
            manufacturing_actions, text='另行確認封頭正式加工',
            command=self.confirm_head_fastener_manufacturing,
        )
        self.head_fastener_manufacturing_confirm_button.pack(side='left')
        self.head_fastener_manufacturing_cancel_button = ttk.Button(
            manufacturing_actions, text='取消加工預覽',
            command=self.cancel_head_fastener_manufacturing_preview,
        )
        self.head_fastener_manufacturing_cancel_button.pack(side='left')
        self._head_fastener_manufacturing_frame.pack_forget()
        self._head_tail_fastener_band_view = ttk.LabelFrame(
            self._head_tail_fastener_band_frame, text='Engine 2D CHECK（mm）',
        )
        self._head_tail_fastener_band_view.pack(fill='x', pady=(3, 0))
        self._head_tail_fastener_host_canvas = tk.Canvas(
            self._head_tail_fastener_band_view, width=320, height=105,
            background='#162534', highlightthickness=0,
        )
        ttk.Label(
            self._head_tail_fastener_band_view, text='箱身／封頭或封尾實體面',
        ).pack(anchor='w')
        self._head_tail_fastener_host_canvas.pack(fill='x', expand=True)
        self._head_tail_fastener_cover_canvas = tk.Canvas(
            self._head_tail_fastener_band_view, width=320, height=105,
            background='#162534', highlightthickness=0,
        )
        ttk.Label(
            self._head_tail_fastener_band_view, text='外貼蓋板',
        ).pack(anchor='w')
        self._head_tail_fastener_cover_canvas.pack(fill='x', expand=True)
        self._head_tail_fastener_band_frame.pack_forget()
        self._independent_pending = None
        self._independent_detached_pending = None
        self._independent_detached_timer = None
        self.independent_cover_placements = tk.StringVar(master=panel.host)
        self.independent_cover_remove_id = tk.StringVar(master=panel.host)
        self._independent_frame = ttk.LabelFrame(self._assembly_cover_actions, text='左側獨立雙蓋 CHECK')
        self._independent_input_label = ttk.Label(self._independent_frame,
            text='開口 ID,U0,V0,U1,V1,板厚；各列以分號分隔', wraplength=300)
        self._independent_input_label.pack(anchor='w')
        self.independent_cover_entry = ttk.Entry(self._independent_frame,
                                                  textvariable=self.independent_cover_placements)
        self.independent_cover_entry.pack(fill='x')
        row = ttk.Frame(self._independent_frame)
        row.pack(fill='x')
        self.independent_cover_preview_button = ttk.Button(row, text='預覽雙蓋',
                                                           command=self.preview_independent_covers)
        self.independent_cover_confirm_button = ttk.Button(row, text='確認預覽',
                                                           command=self.confirm_independent_covers)
        self.independent_cover_cancel_button = ttk.Button(row, text='取消',
                                                          command=self.cancel_independent_covers)
        for button in (self.independent_cover_preview_button, self.independent_cover_confirm_button,
                       self.independent_cover_cancel_button):
            button.pack(side='left')
        remove_row = ttk.Frame(self._independent_frame)
        remove_row.pack(fill='x')
        self.independent_cover_remove_picker = ttk.Combobox(
            remove_row, textvariable=self.independent_cover_remove_id, state='readonly', width=15)
        self.independent_cover_remove_picker.pack(side='left')
        self.independent_cover_remove_button = ttk.Button(remove_row, text='預覽撤除所選蓋',
            command=lambda: self.preview_independent_covers(remove=True))
        self.independent_cover_remove_button.pack(side='left')
        self._independent_fixed_frame = ttk.LabelFrame(self._independent_frame, text='單蓋普通配對孔 CHECK')
        self.independent_fixed_id = tk.StringVar(master=panel.host)
        self.independent_fixed_bounds = tk.StringVar(master=panel.host)
        self.independent_fixed_rotation = tk.StringVar(master=panel.host)
        fixed_row = ttk.Frame(self._independent_fixed_frame)
        fixed_row.pack(fill='x')
        ttk.Label(fixed_row, text='已裝開口 ID').pack(side='left')
        self.independent_fixed_picker = ttk.Combobox(fixed_row,
            textvariable=self.independent_fixed_id, state='readonly', width=15)
        self.independent_fixed_picker.pack(side='left')
        ttk.Label(self._independent_fixed_frame, text='四角孔中心 U0,V0,U1,V1（mm）',
                  wraplength=300).pack(anchor='w')
        self.independent_fixed_entry = ttk.Entry(self._independent_fixed_frame,
                                                  textvariable=self.independent_fixed_bounds)
        self.independent_fixed_entry.pack(fill='x')
        fixed_action = ttk.Frame(self._independent_fixed_frame)
        fixed_action.pack(fill='x')
        ttk.Label(fixed_action, text='起始槽向').pack(side='left')
        self.independent_fixed_rotation_picker = ttk.Combobox(fixed_action, values=('0', '90'),
            textvariable=self.independent_fixed_rotation, state='readonly', width=5)
        self.independent_fixed_rotation_picker.pack(side='left')
        self.independent_fixed_preview_button = ttk.Button(fixed_action, text='預覽配對孔',
            command=lambda: self.preview_independent_covers(fixed_pairs=True))
        self.independent_fixed_preview_button.pack(side='left')
        self.independent_fixed_collect_button = ttk.Button(fixed_action, text='記錄此蓋',
            command=self.record_three_independent_pair_row)
        self.independent_formal_confirm_button = ttk.Button(self._independent_frame,
            text='確認三蓋正式配對孔', command=self.confirm_three_independent_manufacturing)
        self._independent_detached_view = ttk.LabelFrame(self._independent_frame,
            text='三片 Engine 2D CHECK（非加工圖）')
        self._independent_detached_part = tk.StringVar(master=panel.host)
        self._independent_detached_picker = ttk.Combobox(self._independent_detached_view,
            textvariable=self._independent_detached_part, state='readonly')
        self._independent_detached_picker.pack(fill='x')
        self._independent_detached_picker.bind('<<ComboboxSelected>>',
            lambda _event: self._draw_independent_detached_part())
        self._independent_detached_canvas = tk.Canvas(self._independent_detached_view,
            width=310, height=125, background='#162534', highlightthickness=0)
        self._independent_detached_canvas.pack(fill='x')
        self._assembly_status_label = ttk.Label(
            self._assembly_cover_actions, textvariable=self.status, wraplength=340,
        )
        self._assembly_status_label.pack(fill='x')
        self._connections = [canvas.mpl_connect('button_press_event', self._on_press),
                             canvas.mpl_connect('button_release_event', self._on_release),
                             canvas.mpl_connect('draw_event', self._update_head_tail_fastener_band_markers)]
        self._traces = [
            (var, var.trace_add('write', lambda *_args, field=name: self._changed(field)))
            for name, var in self.fields.items()
        ]
        self._traces.extend(
            (var, var.trace_add('write', lambda *_args, face=face: self._changed(opening_face=face)))
            for face, enabled, fields in (
                (_REAR_FACE, self.rear_opening_enabled, self.rear_opening_fields),
                (_RIGHT_FACE, self.right_opening_enabled, self.right_opening_fields),
                (_LEFT_FACE, self.left_opening_enabled, self.left_opening_fields),
                (_HEAD_FACE, self.head_opening_enabled, self.head_opening_fields),
                (_TAIL_FACE, self.tail_opening_enabled, self.tail_opening_fields),
            )
            for var in (enabled, *fields.values())
        )
        self._head_tail_fastener_band_traces = [
            (var, var.trace_add('write', self._head_tail_fastener_band_input_changed))
            for var in (self.head_tail_fastener_band_id,
                        self.head_tail_fastener_band_polygon,
                        self.head_tail_fastener_band_centerline)
        ]

        self._traces.extend((var, var.trace_add('write', lambda *_: self._cover_changed()))
                            for var in (self.cover_enabled, self.cover_thickness,
                                        self.left_cover_enabled,self.left_cover_thickness,
                                        self.right_cover_enabled,self.right_cover_thickness))
        self._traces.append((self.independent_cover_placements,
            self.independent_cover_placements.trace_add('write', self._independent_detached_input_changed)))
        self._raw_widgets.extend((self.manual_holes_button, self.remove_fixed_groups_button,
                                  self.restore_fixed_groups_button))

    def _cover_transaction(self):
        committed = getattr(self, '_committed_proposal', None)
        standard = (self.controller.committed_snapshot() or {}).get('wire_pull_standard', {})
        return bool(self.cover_enabled.get() or self.left_cover_enabled.get() or self.right_cover_enabled.get() or
                    standard.get('version') in (16, 17, 20, 38) or
                    (committed is not None and committed.spec.rear_flat_cover_thickness_mm is not None) or
                    (committed is not None and committed.spec.left_flat_cover_thickness_mm is not None) or
                    (committed is not None and committed.spec.right_flat_cover_thickness_mm is not None) or
                    (self._preview is not None and (
                        self._preview[0].spec.rear_flat_cover_thickness_mm is not None
                        or self._preview[0].spec.left_flat_cover_thickness_mm is not None
                        or self._preview[0].spec.right_flat_cover_thickness_mm is not None)))

    def _saved_rear_manual_part(self):
        snapshot = self.controller.committed_snapshot() or {}
        return api.wire_pull_saved_rear_manual_editor_part(
            snapshot, getattr(getattr(self, "_committed_result", None), "geometry", None),
            self._mesh_selected_face,
        )

    def _refresh_saved_rear_manual_holes(self):
        raw = (self.controller.committed_snapshot() or {}).get("wire_pull_standard", {})
        if raw.get("version") == 3:
            enabled = (not self._dirty and self._preview is None
                       and self._saved_rear_manual_part() is not None)
            self.manual_holes_button.state(("!disabled",) if enabled else ("disabled",))

    def _lock_raw_controls(self):
        state = ('disabled',) if self._cover_transaction() else ('!disabled',)
        for widget in self._raw_widgets:
            widget.state(state)
        raw = self.controller.committed_snapshot().get('wire_pull_standard', {})
        editable_seal = raw.get('version') == 1 and not self._cover_transaction()
        self.front_seal_button.state(('!disabled',) if editable_seal else ('disabled',))
        if self._cover_transaction() and raw.get('version') == 3:
            for widget in self._left_opening_widgets:
                widget.state(('!disabled',))
        self.cover_thickness_entry.state(('!disabled',) if self.cover_enabled.get() else ('disabled',))
        self.left_cover_thickness_entry.state(('!disabled',) if self.left_cover_enabled.get() else ('disabled',))
        self.right_cover_thickness_entry.state(('!disabled',) if self.right_cover_enabled.get() else ('disabled',))
        self._refresh_saved_rear_manual_holes()

    def _front_seal_changed(self):
        self._dirty = True
        self.status.set('前蓋封印孔設定已變更；請預覽、確認或取消。')

    def _cover_changed(self):
        if self._loading:
            return
        self._dirty = True
        self._lock_raw_controls()
        self.status.set('外蓋來源已變更；預覽／確認或取消。')

    @property
    def axis(self):
        return self.designer.final_scene_view.renderer.ax3d

    def _sync_opening_override_visibility(self):
        show = self._opening_manual_override.get()
        for widget in self._opening_override_widgets:
            if show:
                widget.pack(side="left")
            elif widget.winfo_manager() == "pack":
                widget.pack_forget()

    def show_in_parameter_window(self):
        for name in ("settings_center", "assembly_diagnostics_frame"):
            widget = getattr(self.designer, name, None)
            if widget is not None and widget.winfo_manager() == "pack":
                widget.pack_forget()
        if not self._scroll_host.winfo_manager():
            self._scroll_host.pack(fill="both", expand=True, padx=10, pady=(2, 8))
        self.designer.parameter_settings_window.title("3D 參數設定｜拉線箱")
        if hasattr(self, '_head_corner_frame'):
            self._refresh_head_corner_controls()
            self._refresh_tail_corner_controls()

    def _refresh_head_corner_controls(self):
        source = self._source_snapshot or {}
        eligible = (self.designer.designer_workspace.active_part == 'head'
                    and source.get('wire_pull_standard', {}).get('version') in (1, 10)
                    and self.proposal.spec.head_form == 'folded')
        if eligible and not self._head_corner_frame.winfo_manager():
            first = self.frame.pack_slaves()[0]
            self._head_corner_frame.pack(fill='x', before=first)
        elif not eligible:
            self._head_corner_frame.pack_forget()

    def _refresh_tail_corner_controls(self):
        source = self._source_snapshot or {}
        eligible = (self.designer.designer_workspace.active_part == 'tail'
                    and source.get('wire_pull_standard', {}).get('version') in (1, 36)
                    and self.proposal.spec.tail_form == 'folded')
        if eligible and not self._tail_corner_frame.winfo_manager():
            first = self.frame.pack_slaves()[0]
            self._tail_corner_frame.pack(fill='x', before=first)
        elif not eligible:
            self._tail_corner_frame.pack_forget()

    @staticmethod
    def _tail_corner_error_text(exc):
        return rear_corner_error_text(exc, part='tail')

    def preview_head_corner(self, *, withdraw=False):
        try:
            self._require_current_source()
            if self.designer.designer_workspace.active_part != 'head':
                raise ValueError('請先選取封頭。')
            if (self._dirty or self.controller.has_draft
                    or (self._preview is not None and not self._corner_preview_active)):
                raise ValueError('請先確認或取消目前變更。')
            snapshot = self.controller.committed_snapshot()
            amount = None if withdraw else float(self.head_corner_amount.get())
            candidate, proposal, result = self._solve_head_corner(snapshot, amount)
            self._preview = (proposal, candidate, result)
            self._head_corner_pending = (deepcopy(snapshot), amount, candidate)
            self._corner_preview_active = True
            self._display(proposal, result, render=False)
            self._bind_active_part_profiles('head', result)
            self._check_banner.configure(text='封頭截角僅供預覽，未授權正式 DXF 出圖。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set('截角預覽已更新；未修改已確認的專案。')
            return True
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            self.status.set(rear_corner_error_text(exc, part='head'))
            return False

    def _solve_head_corner(self, snapshot, amount):
        if amount is not None:
            return api.confirm_wire_pull_head_rear_corner_check(snapshot, amount_t=amount)
        candidate = api.withdraw_wire_pull_head_rear_corner_check(snapshot)
        proposal, _ = api.restore_wire_pull_project_snapshot(candidate)
        result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=candidate))
        return candidate, proposal, result

    def confirm_head_corner(self):
        try:
            self._require_current_source()
            if (self._head_corner_pending is None or self._dirty or self.controller.has_draft
                    or self.designer.designer_workspace.active_part != 'head'):
                raise ValueError('請先對目前封頭重新預覽截角。')
            source, amount, candidate = self._head_corner_pending
            if source != self.controller.committed_snapshot():
                raise ValueError('WIRE_PULL_HEAD_REAR_CORNER_CHECK_SOURCE_CHANGED')
            if amount is not None and amount != float(self.head_corner_amount.get()):
                raise ValueError('截角尺寸已變更，請先重新預覽。')
            again, proposal, result = self._solve_head_corner(source, amount)
            if again != candidate:
                raise ValueError('WIRE_PULL_HEAD_REAR_CORNER_CHECK_SOURCE_CHANGED')
            self.controller.confirm_designer(again)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(again))
            self.designer._phase6_committed_source_result = result
            self.restore(again)
            self._display(proposal, result, confirmed=True, render=False)
            self._bind_active_part_profiles('head', result)
            self.status.set('已確認並可存檔；封頭截角僅供檢查，未授權正式出圖。' if amount is not None
                            else '已還原原截角；可儲存原製造來源。')
            return True
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            self.status.set(rear_corner_error_text(exc, part='head'))
            return False

    def cancel_head_corner(self):
        if self._corner_preview_active:
            self.cancel()
            self.status.set('已取消截角預覽，還原原幾何。')

    def preview_tail_corner(self, *, withdraw=False):
        try:
            self._require_current_source()
            if self.designer.designer_workspace.active_part != 'tail':
                raise ValueError('請先選取封尾。')
            if (self._dirty or self.controller.has_draft
                    or (self._preview is not None and not self._corner_preview_active)):
                raise ValueError('請先確認或取消目前變更。')
            snapshot = self.controller.committed_snapshot()
            amount = None if withdraw else float(self.tail_corner_amount.get())
            candidate, proposal, result = self._solve_tail_corner(snapshot, amount)
            self._preview = (proposal, candidate, result)
            self._tail_corner_pending = (deepcopy(snapshot), amount, candidate)
            self._corner_preview_active = True
            self._display(proposal, result, render=False)
            self._bind_active_part_profiles('tail', result)
            self._check_banner.configure(text='封尾截角僅供預覽，未授權正式 DXF 出圖。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set('封尾截角預覽已更新；未修改已確認的專案。')
            return True
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            self.status.set(self._tail_corner_error_text(exc))
            return False

    def _solve_tail_corner(self, snapshot, amount):
        if amount is not None:
            return api.confirm_wire_pull_tail_rear_corner_check(snapshot, amount_t=amount)
        candidate = api.withdraw_wire_pull_tail_rear_corner_check(snapshot)
        proposal, _ = api.restore_wire_pull_project_snapshot(candidate)
        result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=candidate))
        return candidate, proposal, result

    def confirm_tail_corner(self):
        try:
            self._require_current_source()
            if (self._tail_corner_pending is None or self._dirty or self.controller.has_draft
                    or self.designer.designer_workspace.active_part != 'tail'):
                raise ValueError('請先對目前封尾重新預覽截角。')
            source, amount, candidate = self._tail_corner_pending
            if source != self.controller.committed_snapshot():
                raise ValueError('WIRE_PULL_TAIL_REAR_CORNER_CHECK_SOURCE_CHANGED')
            if amount is not None and amount != float(self.tail_corner_amount.get()):
                raise ValueError('截角尺寸已變更，請先重新預覽。')
            again, proposal, result = self._solve_tail_corner(source, amount)
            if again != candidate:
                raise ValueError('WIRE_PULL_TAIL_REAR_CORNER_CHECK_SOURCE_CHANGED')
            self.controller.confirm_designer(again)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(again))
            self.designer._phase6_committed_source_result = result
            self.restore(again)
            self._display(proposal, result, confirmed=True, render=False)
            self._bind_active_part_profiles('tail', result)
            self.status.set('已確認並可存檔；封尾截角僅供檢查，未授權正式出圖。' if amount is not None
                            else '已還原原截角；可儲存原製造來源。')
            return True
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            self.status.set(self._tail_corner_error_text(exc))
            return False

    def cancel_tail_corner(self):
        if self._corner_preview_active:
            self.cancel()
            self.status.set('已取消封尾截角預覽，還原原幾何。')


    def _restore_right_strip_fields(self, record):
        """Display the existing persisted right strip operator fields verbatim."""
        individual = record.get('cover_thickness_by_id_mm')
        self._right_strip_restoring = True
        try:
            self.right_strip_fields['seam'].set(str(record['seam_u']))
            self.right_strip_fields['strip_t'].set(str(record['strip_thickness_mm']))
            if individual is None:
                self.right_strip_fields['cover_t'].set(str(record['cover_thickness_mm']))
                self.right_strip_fields['cover_t_b'].set('')
            else:
                self.right_strip_fields['cover_t'].set(str(individual['right_shared_opening_cover_a']))
                self.right_strip_fields['cover_t_b'].set(str(individual['right_shared_opening_cover_b']))
            screws = record['screws']
            self.right_strip_use_screws.set(bool(screws))
            for index, fields in enumerate(self.right_strip_screw_fields):
                matching = tuple(row for row in screws if row['cover_index'] == index)
                row = matching[0] if matching else None
                for name, key in (
                    ('u', 'host_u'), ('v', 'host_v'), ('slot_width', 'cover_slot_width_mm'),
                    ('slot_length', 'cover_slot_length_mm'), ('angle', 'cover_slot_rotation_deg'),
                    ('diameter', 'strip_diameter_mm'),
                ):
                    fields[name].set('' if row is None else str(row[key]))
        finally:
            self._right_strip_restoring = False

    def _refresh_right_strip_controls(self):
        self._right_full_pairs.refresh()
        source = self._source_snapshot or {}
        version = source.get('wire_pull_standard', {}).get('version')
        ready = not self._dirty and not self.controller.has_draft
        show = ready and (version in (37, 38, 39) or (
            version in (1, 24) and self._source_opening_bounds[1] is not None
            and self._mesh_selected_face == _RIGHT_FACE and self._confirmed_face == _RIGHT_FACE))
        self._right_strip_status_label.configure(text=('正式配對孔已確認；撤回預覽不可正式出圖。'
                                                       if version == 39 else '僅供檢查，不可正式出圖。'))
        for widget in (*self._right_strip_input_widgets, self.right_strip_preview_button):
            widget.state(('disabled',) if version in (37, 38, 39) else ('!disabled',))
        self.right_strip_confirm_button.state(
            ('!disabled',) if show and version == 24 and self._right_strip_pending is not None else ('disabled',))
        self.right_strip_withdraw_button.state(('!disabled',) if show and version == 37 else ('disabled',))
        if show and not self._right_strip_frame.winfo_manager():
            self._right_strip_frame.pack(fill='x', before=self.frame.pack_slaves()[0])
        elif not show and self._right_strip_frame.winfo_manager():
            self._right_strip_frame.pack_forget()

    def _right_strip_changed(self, *_args):
        if getattr(self, "_right_strip_restoring", False):
            return
        if self._right_strip_pending is not None:
            self.cancel_right_strip()
            self.status.set('右側輸入已變更；預覽已取消。')

    def _watch_right_strip(self):
        self._right_strip_timer = None
        if self._right_strip_pending is None:
            return
        try:
            self._require_current_source()
            self._require_mixed_strip_saved_state()
            if self._dirty or self.controller.has_draft:
                raise ValueError('WIRE_PULL_FIXED_GROUP_SOURCE_STALE')
        except (ValueError, TypeError, OSError):
            self.cancel_right_strip()
            self.status.set('右側來源已變更；預覽已取消。')
            return
        self._right_strip_timer = self.frame.after(250, self._watch_right_strip)

    def _right_strip_options(self):
        rows = []
        if self.right_strip_use_screws.get():
            for i, fields in enumerate(self.right_strip_screw_fields):
                rows.append(dict(group_id=f'right-{i+1}', cover_index=i,
                    host_u=float(fields['u'].get()), host_v=float(fields['v'].get()),
                    cover_slot_width_mm=float(fields['slot_width'].get()),
                    cover_slot_length_mm=float(fields['slot_length'].get()),
                    cover_slot_rotation_deg=int(fields['angle'].get()), strip_diameter_mm=float(fields['diameter'].get())))
        first = float(self.right_strip_fields['cover_t'].get())
        second_text = self.right_strip_fields['cover_t_b'].get().strip()
        thickness = ({'cover_thickness_by_id_mm': {
            'right_shared_opening_cover_a': first,
            'right_shared_opening_cover_b': float(second_text),
        }} if second_text else {'cover_thickness_mm': first})
        return dict(identity=_RIGHT_FACE, seam_u=float(self.right_strip_fields['seam'].get()),
                    strip_thickness_mm=float(self.right_strip_fields['strip_t'].get()),
                    **thickness, screw_rows=tuple(rows))

    def _commit_right_strip_view(self, snapshot, proposal, result):
        self.controller.confirm_designer(snapshot)
        self.designer._phase6_input_snapshot.clear()
        self.designer._phase6_input_snapshot.update(deepcopy(snapshot))
        self.designer._phase6_committed_source_result = result
        self.restore(snapshot)
        self._display(proposal, result, confirmed=True, keep_selected_opening=True)

    def confirm_right_strip(self):
        if self._right_strip_pending is None:
            return False
        try:
            self._require_current_source()
            self._require_mixed_strip_saved_state()
            source = self.controller.committed_snapshot()
            if (source['wire_pull_standard']['version'] != 24 or self._dirty or self.controller.has_draft
                    or self._mesh_selected_face != _RIGHT_FACE or self._confirmed_face != _RIGHT_FACE):
                raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
            candidate, (proposal, result, _) = api.confirm_wire_pull_right_shared_strip_check_source(
                source, expected_snapshot=self._source_snapshot, **self._right_strip_options())
            if result.geometry != self._right_strip_pending[0].geometry:
                raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
            self._require_mixed_strip_saved_state()
            self._require_current_source()
            self._commit_right_strip_view(candidate, proposal, result)
            self.status.set('已確認右側雙蓋與固定條檢查。請儲存專案；不可正式出圖。')
            return True
        except (ValueError, TypeError, KeyError, OverflowError, OSError):
            self.cancel_right_strip()
            self.status.set('右側來源或輸入已變更，請重新開啟專案，再預覽確認。')
            return False

    def withdraw_right_strip(self):
        try:
            self._require_current_source()
            source = self.controller.committed_snapshot()
            if (source['wire_pull_standard']['version'] != 37 or self._dirty
                    or self.controller.has_draft or self._preview is not None):
                return False
            prior = api.withdraw_wire_pull_right_shared_strip_check_source(
                source, expected_snapshot=self._source_snapshot)
            proposal, result, _, _ = api.project_wire_pull_dual_endcap_fastener_workspace(prior)
            self._require_current_source()
            self._commit_right_strip_view(prior, proposal, result)
            self.status.set('已撤除右側檢查，保留原本六件。請儲存專案。')
            return True
        except (ValueError, TypeError, KeyError, OverflowError, OSError):
            self.status.set('無法撤除右側檢查，請重新開啟專案。')
            return False

    def preview_right_strip(self):
        try:
            self._require_current_source()
            source = self.controller.committed_snapshot()
            if (self._dirty or self.controller.has_draft or self._preview is not None
                    or source.get('wire_pull_standard', {}).get('version') not in (1, 24)
                    or self._mesh_selected_face != _RIGHT_FACE or self._confirmed_face != _RIGHT_FACE
                    or self._source_opening_bounds[1] is None):
                raise ValueError('請先選取並確認已存檔的右側單一開口面。')
            if not self.controller.project_path:
                raise ValueError('請先儲存右側開口來源。')
            guard = self._mixed_strip_saved_state(source)
            proposal, result, _ = api.project_wire_pull_right_shared_opening_strip_workspace(
                source, expected_snapshot=self._source_snapshot, **self._right_strip_options())
            keys = frozenset(p.part_key for p in result.geometry.parts) - frozenset(p.part_key for p in self._committed_result.geometry.parts)
            if keys != frozenset(('right_shared_opening_cover_a', 'right_shared_opening_cover_b', 'right_shared_opening_u_strip')):
                raise ValueError('右側預覽板件來源不符。')
            self._mixed_strip_guard = guard
            self._right_strip_pending = (result, keys)
            self._preview = (proposal, source, result)
            self._display(proposal, result, confirmed=True, keep_selected_opening=True)
            self._check_banner.configure(text='右側雙蓋與固定條 CHECK：僅供預覽，不可正式出圖。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set('右側 CHECK 預覽；尚未修改專案。')
            self._right_strip_timer = self.frame.after(250, self._watch_right_strip)
            self._refresh_right_strip_controls()
            return True
        except (ValueError, TypeError, KeyError, OverflowError, OSError) as exc:
            if self._right_strip_pending is not None:
                self.cancel_right_strip()
            self.status.set(strip_error_text(exc))
            return False

    def cancel_right_strip(self):
        if self._right_full_pairs.pending is not None:
            return self._right_full_pairs.cancel()
        if self._right_strip_pending is None:
            return False
        if self._right_strip_timer is not None:
            self.frame.after_cancel(self._right_strip_timer)
            self._right_strip_timer = None
        self._right_strip_pending = None
        self._mixed_strip_guard = None
        self._preview = None
        snapshot = self.controller.committed_snapshot()
        try:
            result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(snapshot))
            # Restore captures the designer result as its committed baseline.
            # Install the original result before restore; never capture CHECK.
            self.designer._phase6_committed_source_result = result
            self.restore(snapshot)
            self._display(self.proposal, result, confirmed=True, keep_selected_opening=True)
            self.status.set('已取消右側 CHECK 預覽。')
            return True
        except (ValueError, TypeError, KeyError, OSError):
            self.designer._phase6_committed_source_result = None
            self.status.set('來源已變更，請重新開啟專案。')
            return False

    def _refresh_strip_controls(self):
        version = (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version')
        available = version == 1 and self._source_opening_bounds[2] is not None
        if version == 25:
            if not self._seam_edit_row.winfo_manager():
                self._seam_edit_row.pack(anchor='w', before=self._strip_hint)
        else:
            self._seam_edit_row.pack_forget()
        if (version in (11, 25, 26, 30, 31, 32, 33, 40) or available) and not self._strip_frame.winfo_manager():
            self._strip_frame.pack(fill='x', before=self.frame.pack_slaves()[0])
        elif version not in (11, 25, 26, 30, 31, 32, 33, 40) and not available:
            self._strip_frame.pack_forget()
        if version in (25, 30, 31, 32, 33):
            self._l_row.pack(anchor='w', before=self._strip_hint)
            self.l_picker.configure(state='readonly' if version == 25 else 'disabled')
            for entry in (self.l_seat_entry, self.l_leg_entry):
                entry.state(('!disabled',) if version == 25 else ('disabled',))
        else:
            self._l_row.pack_forget()
        self.strip_preview_button.configure(text='預覽主條' if version == 25 else '預覽固定條')
        self.strip_preview_button.state(('!disabled',) if available or version == 25 else ('disabled',))
        self.strip_remove_button.state(('!disabled',) if version in (11, 25, 26, 30, 32, 33, 40) else ('disabled',))
        self.strip_remove_button.configure(
            text='預覽撤回正式確認' if version == 33 else
                 '預覽還原 U 型主條' if version in (30, 32) else
                 '預覽撤除四蓋與固定條' if version == 26 else '預覽撤除固定條'
        )
        self._strip_axis_picker.configure(state='readonly' if available else 'disabled')
        self._strip_profile_picker.configure(state='readonly' if available else 'disabled')
        for frame in (self._strip_input_row, self._strip_screw_frame):
            for widget in frame.winfo_children():
                for entry in ([widget] if isinstance(widget, ttk.Entry) else widget.winfo_children()):
                    if isinstance(entry, ttk.Entry):
                        entry.state(('!disabled',) if available else ('disabled',))

        if self.strip_axis.get() == '混合':
            self._strip_screw_frame.pack_forget()
            if not self._mixed_strip_inputs_frame.winfo_manager():
                self._mixed_strip_inputs_frame.pack(fill='x', before=self._strip_hint)
        else:
            self._mixed_strip_inputs_frame.pack_forget()
            if not self._strip_screw_frame.winfo_manager():
                self._strip_screw_frame.pack(anchor='w', before=self._strip_hint)
        self._mixed_strip_priority_picker.configure(state='readonly' if available or version == 25 else 'disabled')
        self.strip_direction_button.state(('!disabled',) if version == 25 else ('disabled',))
        for entry in (self._mixed_strip_seam_entry, self._mixed_strip_rows_entry):
            entry.state(('!disabled',) if available else ('disabled',))

    _MIXED_STRIP_IDS = {'主': 'left_mixed_u_strip_primary', '低段': 'left_mixed_u_strip_branch_min',
                        '高段': 'left_mixed_u_strip_branch_max'}
    _MIXED_COVER_IDS = {str(n): f'left_mixed_cover_{n}' for n in range(1, 5)}

    def _strip_inputs(self):
        if self._source_snapshot['wire_pull_standard']['version'] == 25:
            if self.l_side.get() == '平板':
                return ('平板', float(self.l_seat.get()))
            side = {'左折': 'left', '右折': 'right'}.get(self.l_side.get())
            if not side:
                raise ValueError('WIRE_PULL_MIXED_L_SIDE_REQUIRED')
            return ('L', side, float(self.l_seat.get()), float(self.l_leg.get()))
        direction = self.strip_axis.get()
        profile_form = {'平板': 'flat', 'L 左折': 'left_l', 'L 右折': 'right_l'}.get(
            self.strip_profile.get())
        if profile_form is None and direction == '混合':
            rows = []
            for group in self.mixed_strip_rows.get().split(';'):
                if not group.strip():
                    continue
                key, strip, cover, u, v, width, length, angle, diameter = map(str.strip, group.split(','))
                rows.append(dict(group_id=key, strip_id=self._MIXED_STRIP_IDS[strip],
                                 cover_id=self._MIXED_COVER_IDS[cover], host_u=float(u), host_v=float(v),
                                 cover_slot_width_mm=float(width), cover_slot_length_mm=float(length),
                                 cover_slot_rotation_deg=int(angle), strip_diameter_mm=float(diameter)))
            return (direction, float(self.strip_fields['seam'].get()), float(self.mixed_strip_seam_v.get()),
                    float(self.strip_fields['thickness'].get()),
                    {'自動': None, 'U': 'u', 'V': 'v'}[self.mixed_strip_priority.get()], tuple(rows))
        if direction not in ('左右','上下'):
            raise ValueError('請先選擇分割方向。')
        screw_rows = tuple(tuple((int if field == 'angle' else float)(fields[field].get())
                                 for field in ('u', 'v', 'slot_width', 'slot_length', 'angle', 'diameter'))
                           for fields in self.strip_screw_fields)
        if profile_form is not None:
            seam = float(self.strip_fields['seam'].get())
            thickness = float(self.strip_fields['thickness'].get())
            seat = float(self.strip_profile_fields['seat'].get())
            leg_text = self.strip_profile_fields['leg'].get().strip()
            leg = float(leg_text) if leg_text else None
            return ('profile', profile_form, direction, seam, thickness, screw_rows, seat, leg)
        return (
            direction, float(self.strip_fields['seam'].get()), float(self.strip_fields['thickness'].get()),
            screw_rows,
        )

    def _solve_strip(self, source, inputs, *, identity):
        dimensions = None
        if inputs is not None and inputs[0] == '調整分割':
            candidate, _ = api.change_wire_pull_left_mixed_u_strip_project_check_seam(
                source, expected_snapshot=self._source_snapshot, axis=inputs[1], position=inputs[2])
            proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_workspace(candidate)
        elif inputs is not None and inputs[0] == '變更方向':
            candidate, _ = api.change_wire_pull_left_mixed_u_strip_project_check_priority(
                source, expected_snapshot=self._source_snapshot, priority=inputs[1])
            proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_workspace(candidate)
        elif inputs is not None and inputs[0] == '平板':
            candidate, _ = api.confirm_wire_pull_left_mixed_flat_primary_check(
                source, expected_snapshot=self._source_snapshot, identity=('box_body', 'left'), seat_mm=inputs[1])
            proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_flat_primary_workspace(candidate)
        elif inputs is None and source['wire_pull_standard']['version'] == 33:
            candidate = api.withdraw_wire_pull_left_mixed_flat_manufacturing_source(
                source, expected_snapshot=self._source_snapshot)
            proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_flat_primary_workspace(candidate)
        elif inputs is None and source['wire_pull_standard']['version'] == 32:
            candidate = api.withdraw_wire_pull_left_mixed_flat_primary_check(source, expected_snapshot=self._source_snapshot)
            proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_workspace(candidate)
        elif inputs is not None and inputs[0] == 'L':
            _, side, seat, leg = inputs
            candidate, _ = api.confirm_wire_pull_operator_l_primary_check(
                source, expected_snapshot=self._source_snapshot, side=side, seat_mm=seat, leg_mm=leg)
            proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_l_primary_workspace(candidate)
        elif inputs is not None and inputs[0] == 'profile':
            _, profile_form, direction, seam, thickness, rows, seat, leg = inputs
            screw_rows = tuple(dict(group_id=f'operator-{i+1}', cover_index=i, host_u=row[0],
                                    host_v=row[1], cover_slot_width_mm=row[2],
                                    cover_slot_length_mm=row[3], cover_slot_rotation_deg=row[4],
                                    strip_diameter_mm=row[5]) for i, row in enumerate(rows))
            candidate, _ = api.confirm_wire_pull_operator_left_shared_opening_strip_profile_check(
                source, expected_snapshot=self._source_snapshot, identity=identity,
                **({'seam_v': seam} if direction == '上下' else {'seam_u': seam}),
                strip_thickness_mm=thickness, screw_rows=screw_rows,
                profile_form=profile_form, seat_mm=seat, leg_mm=leg)
            proposal, result, _ = api.project_wire_pull_left_shared_opening_strip_workspace(candidate)
        elif inputs is None and source['wire_pull_standard']['version'] == 30:
            candidate = api.withdraw_wire_pull_left_mixed_l_primary_check(
                source, expected_snapshot=self._source_snapshot)
            proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_workspace(candidate)
        elif inputs is None:
            if source['wire_pull_standard']['version'] == 26:
                candidate = api.withdraw_wire_pull_left_mixed_u_strip_manufacturing_configuration(
                    source, expected_snapshot=self._source_snapshot)
            elif source['wire_pull_standard']['version'] == 25:
                candidate = api.withdraw_wire_pull_left_mixed_u_strip_project_check(
                    source, expected_snapshot=self._source_snapshot)
            else:
                candidate = api.withdraw_wire_pull_left_shared_opening_strip_check(source)
            proposal, _ = api.restore_wire_pull_project_snapshot(candidate)
            result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=candidate))
        elif inputs[0] == '混合':
            _, seam_u, seam_v, thickness, priority, screws = inputs
            candidate, _ = api.confirm_wire_pull_left_mixed_u_strip_project_check(
                source, expected_snapshot=self._source_snapshot, identity=identity,
                seam_u=seam_u, seam_v=seam_v, strip_thickness_mm=thickness,
                priority=priority, screw_rows=screws)
            proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_workspace(candidate)
        else:
            direction, seam, thickness, rows = inputs
            keys = ('host_u', 'host_v', 'cover_slot_width_mm', 'cover_slot_length_mm',
                    'cover_slot_rotation_deg', 'strip_diameter_mm')
            screws = tuple(dict(group_id=f'operator-{i+1}', cover_index=i, **dict(zip(keys, values)))
                           for i, values in enumerate(rows))
            candidate, _ = api.confirm_wire_pull_operator_left_shared_opening_strip_check(
                source, expected_snapshot=self._source_snapshot, identity=identity,
                **({'seam_v': seam} if direction=='上下' else {'seam_u': seam}),
                strip_thickness_mm=thickness, screw_rows=screws,
            )
            proposal, result, _ = api.project_wire_pull_left_shared_opening_strip_workspace(candidate)
        return candidate, proposal, result, dimensions

    def _mixed_strip_saved_state(self, source):
        from hashlib import sha256
        from pathlib import Path
        from phase6_project_file import read_project

        project_path = self.controller.project_path
        if not project_path:
            raise ValueError('請先儲存左側開口來源，再使用混合固定條。')
        path = Path(project_path)
        raw = path.read_bytes()
        if read_project(path)['snapshot'] != source or path.read_bytes() != raw:
            raise ValueError('WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED')
        return path, sha256(raw).hexdigest()

    def _require_mixed_strip_saved_state(self):
        from hashlib import sha256
        from pathlib import Path

        if self._mixed_strip_guard is not None:
            path, digest = self._mixed_strip_guard
            if Path(self.controller.project_path or '') != path or sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError('WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED')

    def preview_strip(self, *, remove=False, change_direction=False, change_seam=False):
        try:
            self._require_current_source()
            if self._dirty or self.controller.has_draft or self._preview is not None:
                raise ValueError('請先確認或取消目前變更。')
            source = self.controller.committed_snapshot()
            # v25 already binds the selected left face and the two original terminals.
            if not remove and source['wire_pull_standard']['version'] != 25 and (
                    source['wire_pull_standard']['version'] != 1
                               or self._mesh_selected_face != _LEFT_FACE
                               or self._confirmed_face != _LEFT_FACE):
                raise ValueError('請先在組合體確認已保存的左側開口面。')
            inputs = (('調整分割', {'U': 'u', 'V': 'v'}.get(self.seam_edit_axis.get()), float(self.seam_edit_value.get()))
                      if change_seam else ('變更方向', {'U': 'u', 'V': 'v'}.get(self.mixed_strip_priority.get()))
                      if change_direction else None if remove else self._strip_inputs())
            identity = self._mesh_selected_face
            guard = (self._mixed_strip_saved_state(source)
                     if source['wire_pull_standard']['version'] in (25, 26, 30, 32, 33) or (inputs and inputs[0] == '混合')
                     else None)
            candidate, proposal, result, dimensions = self._solve_strip(source, inputs, identity=identity)
            self._strip_pending = (source, candidate, inputs, identity)
            self._mixed_strip_guard = guard
            self._preview = (proposal, candidate, result)
            self._display(proposal, result, keep_selected_opening=True, display_dimensions=dimensions)
            self._check_banner.configure(text='固定條 CHECK 預覽：未確認，不可正式出圖。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set('固定條預覽已更新；尚未修改專案。')
            return True
        except (ValueError, TypeError, KeyError, OverflowError, OSError) as exc:
            self.status.set(strip_error_text(exc))
            return False

    def confirm_strip(self):
        try:
            self._require_current_source()
            if self._strip_pending is None or self._dirty or self.controller.has_draft:
                raise ValueError('請先重新預覽固定條。')
            source, candidate, inputs, identity = self._strip_pending
            if source != self.controller.committed_snapshot():
                raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
            # The additional CHECK parts intentionally have no production selection identities.
            # After rendering them, keep the already-validated source face pinned for replay.
            current_inputs = (('調整分割', {'U': 'u', 'V': 'v'}.get(self.seam_edit_axis.get()), float(self.seam_edit_value.get()))
                              if inputs and inputs[0] == '調整分割' else ('變更方向', {'U': 'u', 'V': 'v'}.get(self.mixed_strip_priority.get()))
                              if inputs and inputs[0] == '變更方向' else self._strip_inputs() if inputs is not None else None)
            if inputs is not None and (current_inputs != inputs
                                       or self._mesh_selected_face not in (None, identity)):
                raise ValueError('固定條輸入或所選面已變更，請重新預覽。')
            self._require_mixed_strip_saved_state()
            again, proposal, result, dimensions = self._solve_strip(source, inputs, identity=identity)
            self._require_mixed_strip_saved_state()
            if again != candidate:
                raise ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
            self.controller.confirm_designer(again)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(again))
            self.designer._phase6_committed_source_result = result
            self.restore(again)
            self._display(proposal, result, confirmed=True, display_dimensions=dimensions)
            if source['wire_pull_standard']['version'] == 33 and inputs is None:
                pairs = getattr(self.designer, '_wire_pull_mixed_body_pairs_controls', None)
                if pairs is not None:
                    pairs.restore(again)
                self.status.set('已撤回平板主固定條的正式確認；目前只供檢查，不可正式出圖。')
            elif any(v in (30, 32) for v in (source['wire_pull_standard']['version'], again['wire_pull_standard']['version'])):
                pairs = getattr(self.designer, '_wire_pull_mixed_body_pairs_controls', None)
                if pairs is not None:
                    pairs.restore(again)
                self.status.set('已還原原有 U 型主條與四蓋。' if inputs is None else
                                ('已確認平板主條，可另存檢查專案，不可正式出圖。' if inputs[0] == '平板'
                                 else '已確認 L 型主條，可另存檢查專案，不可正式出圖。'))
            elif inputs is None:
                self.status.set('已撤除固定條及分割蓋板。')
            elif again['wire_pull_standard']['version'] == 25:
                self.status.set('混合固定條 CHECK 已確認；可存檔，不可正式出圖。')
            else:
                self.status.set('固定條組件已確認；正式 DXF 需先存檔並通過 Engine 驗證。')
            return True
        except (ValueError, TypeError, KeyError, OverflowError, OSError) as exc:
            self.status.set(strip_error_text(exc))
            return False

    def cancel_strip(self):
        if self._strip_pending is None:
            return False
        try:
            self._require_current_source()
            self.designer._phase6_committed_source_result = self._committed_result
            snapshot = self.controller.committed_snapshot()
            version = snapshot['wire_pull_standard']['version']
            flat_projection = None
            if version == 30:
                dimensions = api.project_wire_pull_left_mixed_l_primary_workspace(snapshot)[3]
            elif version == 33:
                flat_projection = api.project_wire_pull_left_mixed_flat_manufacturing_workspace(snapshot)
                dimensions = flat_projection[3]
            elif version == 32:
                dimensions = api.project_wire_pull_left_mixed_flat_primary_workspace(snapshot)[3]
            elif version == 26:
                dimensions = api.project_wire_pull_left_mixed_u_strip_manufacturing_workspace(snapshot)[3]
            elif version == 25:
                dimensions = api.project_wire_pull_left_mixed_u_strip_workspace(snapshot)[3]
            else:
                dimensions = None
            self.restore(snapshot, flat_projection=flat_projection)
            self._display(self.proposal, self._committed_result, confirmed=True, display_dimensions=dimensions)
            self.status.set('已取消固定條預覽。')
            return True
        except (ValueError, TypeError, KeyError) as exc:
            self.status.set(strip_error_text(exc))
            return False

    def close(self):
        if self._right_strip_timer is not None:
            self.frame.after_cancel(self._right_strip_timer)
            self._right_strip_timer = None
        self._clear_folded_pair()
        self._clear_independent_detached()
        self._select(None)
        if getattr(self.designer, "_phase6_parameters_unlocked", False):
            self.designer.parameter_settings_close_button.invoke()
        for var, trace in self._traces:
            var.trace_remove('write', trace)
        for var, trace in self._head_tail_fastener_band_traces:
            var.trace_remove('write', trace)
        for cid in self._connections:
            self.axis.figure.canvas.mpl_disconnect(cid)
        for var, value in zip(self.fields.values(), self._parked_dimensions):
            var.set(value)
        self._check_banner.destroy()
        self._assembly_cover_actions.destroy()
        self._scroll_host.destroy()

    def _changed(self, field=None, *, opening_face=None):
        if self._loading:
            return
        self._edited_opening_face = opening_face
        if field in self.fields:
            self._dirty_fields.add(field)
        self._dirty = True
        # Opening a blank face-selection draft (or discarding it) is not
        # an operator edit of the confirmed face. Keep that selection for
        # Cancel; real dimension/opening edits still invalidate it.
        if not self._writing_face_selection_draft:
            self._confirmed_face = None
            self._select(None)
        self.status.set('設定已變更，請重新預覽／確認。')

    def _show_bounds(self, spec):
        displays = (
            (_REAR_FACE, self.rear_face_bounds),
            (_RIGHT_FACE, self.right_face_bounds),
            (_LEFT_FACE, self.left_face_bounds),
            (_HEAD_FACE, self.head_face_bounds),
            (_TAIL_FACE, self.tail_face_bounds),
        )
        try:
            topology = api.resolve_standard_cabinet_topology(spec)
            parts = {part_id: topology.part(part_id) for part_id in ('box_body', 'head', 'tail')}
        except (ValueError, TypeError, StopIteration):
            parts = {}
        for (part_id, face_id), variable in displays:
            label = _FACE_LABELS[(part_id, face_id)]
            part = parts.get(part_id)
            faces = () if part is None else tuple(
                face for face in part.mounting_faces if face.face_id == face_id
            )
            if len(faces) != 1:
                variable.set(f'尺寸有效後顯示{label}範圍')
                continue
            left, bottom, right, top = faces[0].flat_bounds
            variable.set(
                '%s範圍：U %.3f…%.3f；V %.3f…%.3f'
                % (label, left, right, bottom, top)
            )

    def restore(self, snapshot, *, dual_fastener_view=None, flat_projection=None):
        self._flat_cover_fold_edit = None
        self._right_full_pairs.clear_on_open()
        self._fold_width_pending = None
        self._unsaved_folded_pair_withdrawal = None
        self.dual_fastener_formal_confirm_button.pack_forget()
        self._clear_folded_pair()
        self._clear_independent_detached()
        # A project replacement invalidates every detached view receipt.  The
        # caller will render the newly loaded committed source after restore.
        if self._head_tail_check_pending is not None:
            self._head_tail_check_pending = None
            self._sync_assembly_cover_actions()
        self._head_tail_fastener_band_pending = None
        self._head_tail_fastener_band_committed_check = None
        self._head_fastener_manufacturing_pending = None
        self._remove_head_tail_fastener_band_markers()
        for canvas in (self._head_tail_fastener_host_canvas,
                       self._head_tail_fastener_cover_canvas):
            canvas.delete('all')
        for variable in (self.head_tail_fastener_band_id,
                         self.head_tail_fastener_band_polygon,
                         self.head_tail_fastener_band_centerline):
            variable.set('')
        is_fold_check = snapshot.get('wire_pull_standard', {}).get('version') in (8, 34)
        is_saved_fold_pair = snapshot.get('wire_pull_standard', {}).get('version') == 34
        is_formal_fold_pair = snapshot.get('wire_pull_standard', {}).get('version') == 35
        is_left_pair = snapshot.get('wire_pull_standard', {}).get('version') == 9
        is_corner_check = snapshot.get('wire_pull_standard', {}).get('version') == 10
        is_tail_corner_check = snapshot.get('wire_pull_standard', {}).get('version') == 36
        is_right_strip_check = snapshot.get('wire_pull_standard', {}).get('version') in (37, 38)
        is_right_corners_check = snapshot.get('wire_pull_standard', {}).get('version') == 38
        is_right_strip_formal = snapshot.get('wire_pull_standard', {}).get('version') == 39
        is_mixed_strip_check = snapshot.get('wire_pull_standard', {}).get('version') in (25, 26, 30)
        is_strip_check = snapshot.get('wire_pull_standard', {}).get('version') in (11, 25, 26, 30, 40)
        is_l_formal = snapshot.get('wire_pull_standard', {}).get('version') == 31
        is_flat = snapshot.get('wire_pull_standard', {}).get('version') in (32, 33)
        is_independent_check = snapshot.get('wire_pull_standard', {}).get('version') in (14, 19, 21, 22, 27)
        self._three_selected_cover = None
        standard=snapshot.get('wire_pull_standard', {})
        is_dual_fastener_check = standard.get('version') == 23
        is_dual_fastener_manufacturing = standard.get('version') == 24
        is_head_tail_check = standard.get('version') in (16, 17, 18, 20)
        is_head_tail_fastener_check = standard.get('version') == 17
        is_head_tail_fastener_manufacturing = standard.get('version') == 18
        is_left_seal=standard.get('version')==12
        is_right_seal=standard.get('version')==13
        is_rear_seal=standard.get('version')==15
        is_opposed_seal=standard.get('version') in (28,29)
        is_opposed_seal_formal = standard.get('version') == 29
        opposed_seal_controls=standard.get('version') in (6,28,29)
        self._seal_side=('rear' if standard.get('version') in (3,15) else
                         'right' if standard.get('version') in (5,6,13,28,29) else 'left')
        seal_side_label=self._seal_title()
        if self._seal_side=='rear':
            self._seal_auto_widget.pack_forget()
            self._seal_position_label.pack_forget()
            self._seal_position_entry.pack_forget()
            self._seal_rear_rail.pack(side='left')
        elif opposed_seal_controls:
            self._seal_rear_rail.pack_forget()
            self._seal_auto_widget.pack_forget()
            self._seal_position_label.pack_forget()
            self._seal_position_entry.pack_forget()
        else:
            self._seal_rear_rail.pack_forget()
            self._seal_auto_widget.pack(side='left')
            self._seal_position_label.pack(anchor='w',before=self._seal_action_row)
            self._seal_position_entry.pack(fill='x',before=self._seal_action_row)
        self._left_seal_frame.configure(text=seal_side_label+'蓋封印孔')
        self._seal_enabled_widget.configure(text='啟用'+seal_side_label+'蓋封印孔')
        self._seal_position_label.configure(text='識別,U,V（毫米），以分號分隔；以'+seal_side_label+'側實體面為基準')
        corner_amount = ''
        self.seam_edit_axis.set('')
        self.seam_edit_value.set('')
        self.l_side.set('')
        self.l_seat.set('')
        self.l_leg.set('')
        self.strip_profile.set('既有 U 型')
        self.strip_profile_fields['seat'].set('')
        self.strip_profile_fields['leg'].set('')
        if is_flat:
            project = (api.project_wire_pull_left_mixed_flat_manufacturing_workspace
                       if standard.get('version') == 33 else api.project_wire_pull_left_mixed_flat_primary_workspace)
            projection = flat_projection if standard.get('version') == 33 and flat_projection is not None else project(snapshot)
            self.proposal, _, self._source_opening_bounds, _, seat = projection
            self.l_side.set('平板')
            self.l_seat.set(str(seat))
        elif standard.get('version') == 30:
            self.proposal, _, self._source_opening_bounds, _, fields = (
                api.project_wire_pull_left_mixed_l_primary_workspace(snapshot))
            side, seat, leg = fields
            self.l_side.set({'left': '左折', 'right': '右折'}[side])
            self.l_seat.set(str(seat))
            self.l_leg.set(str(leg))
        elif is_l_formal:
            self.proposal, _, self._source_opening_bounds, _, fields = (
                api.project_wire_pull_left_mixed_l_manufacturing_workspace(snapshot))
            side, seat, leg = fields
            self.l_side.set({'left': '左折', 'right': '右折'}[side])
            self.l_seat.set(str(seat))
            self.l_leg.set(str(leg))
        elif is_corner_check:
            self.proposal, _, self._source_opening_bounds, corner_amount = api.project_wire_pull_head_rear_corner_check_view(snapshot)
        elif is_tail_corner_check:
            self.proposal, _, self._source_opening_bounds, corner_amount = api.project_wire_pull_tail_rear_corner_check_view(snapshot)
        elif is_right_strip_formal:
            self.proposal, _, self._source_opening_bounds = api.project_wire_pull_right_full_pairs_workspace(snapshot)
            self._restore_right_strip_fields(standard['right_shared_strip_check'])
            self._right_full_pairs.restore_formal_fields(standard['right_full_pairs_formal'])
        elif is_right_strip_check:
            project = (api.project_wire_pull_right_shared_corners_workspace if is_right_corners_check
                       else api.project_wire_pull_right_shared_strip_check_source)
            self.proposal, _, self._source_opening_bounds = project(snapshot)
            self._restore_right_strip_fields(standard['right_shared_strip_check'])
        elif is_mixed_strip_check:
            view = (api.project_wire_pull_left_mixed_u_strip_manufacturing_workspace
                    if snapshot['wire_pull_standard']['version'] == 26
                    else api.project_wire_pull_left_mixed_u_strip_workspace)
            self.proposal, _, self._source_opening_bounds, _ = view(snapshot)
        elif is_strip_check:
            self.proposal, _, self._source_opening_bounds = api.project_wire_pull_left_shared_opening_strip_workspace(snapshot)
        elif is_independent_check:
            view = (api.project_wire_pull_three_independent_covers_workspace if standard.get('version') in (19, 21, 22, 27)
                    else api.project_wire_pull_left_independent_covers_workspace)
            self.proposal, independent_result, self._source_opening_bounds = view(snapshot)
        elif is_opposed_seal_formal:
            self.proposal, _, self._source_opening_bounds, _ = api.project_wire_pull_opposed_right_seal_manufacturing_workspace(snapshot)
        elif is_opposed_seal:
            self.proposal, _, self._source_opening_bounds, _ = api.project_wire_pull_opposed_right_seal_workspace(snapshot)
        elif is_formal_fold_pair:
            self.proposal, _, self._source_opening_bounds, _ = (
                api.project_wire_pull_left_folded_cover_manufacturing_workspace(snapshot))
        elif is_fold_check:
            self.proposal, _, self._source_opening_bounds = api.project_wire_pull_folded_cover_check_view(snapshot)
        elif is_dual_fastener_check or is_dual_fastener_manufacturing:
            if dual_fastener_view is None:
                dual_fastener_view = api.project_wire_pull_dual_endcap_fastener_workspace(snapshot)
            self.proposal, _, self._source_opening_bounds, _ = dual_fastener_view
            self._head_tail_committed_check = None
        elif is_head_tail_check:
            self.proposal, self._source_opening_bounds = api.project_wire_pull_opening_controls(snapshot)
            if not is_head_tail_fastener_manufacturing:
                _, self._head_tail_committed_check = api.project_wire_pull_head_tail_flat_cover_source(snapshot)
            else:
                # v18 is replayed by the Engine's committed source resolver.
                # The v17 CHECK projection is deliberately not called with a
                # v18 record, and GUI code does not reconstruct manufacturing.
                self._head_tail_committed_check = None
            if is_head_tail_fastener_check:
                (_proposal, _cover_check,
                 self._head_tail_fastener_band_committed_check) = api.project_wire_pull_head_tail_fastener_band_check(snapshot)
        else:
            self.proposal, self._source_opening_bounds = api.project_wire_pull_opening_controls(snapshot)
        self._source_snapshot = deepcopy(snapshot)
        self._source_epoch = self.controller.project_load_epoch
        self._draft_removed = tuple(self.proposal.removed)
        self._committed_proposal = self.proposal
        self._committed_result = self.designer._phase6_committed_source_result
        self._loading = True
        try:
            for name, var in self.fields.items():
                var.set(str(float(getattr(self.proposal.spec, name))))
            bounds, right_bounds, left_bounds, head_bounds, tail_bounds = self._source_opening_bounds
            thickness = self.proposal.spec.rear_flat_cover_thickness_mm
            left_thickness = self.proposal.spec.left_flat_cover_thickness_mm
            right_thickness = self.proposal.spec.right_flat_cover_thickness_mm
            setting=standard.get(self._seal_side+'_flat_cover_seal_check', {}) if (is_left_seal or is_right_seal or is_rear_seal) else {}
            self.left_seal_enabled.set(setting.get('enabled',False))
            self.left_seal_positions.set('; '.join(f'{group},{u},{v}' for group,u,v in setting.get('positions',())))
            placement=setting.get('default_placement')
            self.left_seal_auto.set(placement is not None)
            self.left_seal_offset.set('' if placement is None else str(placement['rail_offset_mm']))
            self.left_seal_flip.set(self.proposal.options.opposite_diagonal if placement is None else placement['opposite_diagonal'])
            self.rear_seal_rail.set({'horizontal':'水平','vertical':'垂直'}.get(setting.get('rail_direction'),''))
            if is_rear_seal:
                self.left_seal_offset.set(str(setting['rail_offset_mm']))
                self.left_seal_flip.set(setting['opposite_diagonal'])
            if opposed_seal_controls:
                self.left_seal_auto.set(True)
                row = standard.get('opposed_right_seal_check', {})
                self.left_seal_enabled.set(row.get('enabled',False))
                self.left_seal_positions.set('')
                self.left_seal_offset.set(str(row['rail_offset_mm']) if is_opposed_seal else '')
                if is_opposed_seal:
                    self.left_seal_flip.set(row['opposite_diagonal'])
            self.front_seal_enabled.set(self.proposal.options.seal)
            self.cover_enabled.set(thickness is not None)
            self.cover_thickness.set('' if thickness is None else str(thickness))
            self.left_cover_enabled.set(left_thickness is not None)
            self.left_cover_thickness.set('' if left_thickness is None else str(left_thickness))
            self.right_cover_enabled.set(right_thickness is not None)
            self.right_cover_thickness.set('' if right_thickness is None else str(right_thickness))
            self.rear_opening_enabled.set(bounds is not None)
            self.right_opening_enabled.set(right_bounds is not None)
            self.left_opening_enabled.set(left_bounds is not None)
            self.head_opening_enabled.set(head_bounds is not None)
            self.tail_opening_enabled.set(tail_bounds is not None)
            if is_head_tail_fastener_check:
                band_record = standard['head_tail_fastener_band_check']
                self.head_tail_fastener_band_id.set(band_record['band_id'])
                self.head_tail_fastener_band_polygon.set('; '.join(
                    f'{u},{v}' for u, v in band_record['band_polygon_uv']))
                self.head_tail_fastener_band_centerline.set('; '.join(
                    f'{u},{v}' for u, v in band_record['centerline_uv']))
            for var, value in zip(self.rear_opening_fields.values(), bounds or ('',)*4):
                var.set(str(value))
            for var, value in zip(self.right_opening_fields.values(), right_bounds or ('',)*4):
                var.set(str(value))
            for var, value in zip(self.left_opening_fields.values(), left_bounds or ('',)*4):
                var.set(str(value))
            for var, value in zip(self.head_opening_fields.values(), head_bounds or ('',)*4):
                var.set(str(value))
            for var, value in zip(self.tail_opening_fields.values(), tail_bounds or ('',)*4):
                var.set(str(value))
        finally:
            self._loading = False
        if (self.proposal.spec.rear_flat_cover_thickness_mm is None
                and self.proposal.spec.left_flat_cover_thickness_mm is None
                and self.proposal.spec.right_flat_cover_thickness_mm is None):
            self._show_bounds(self.proposal.spec)
        elif (self.proposal.spec.left_flat_cover_thickness_mm is not None
              and self.proposal.spec.right_flat_cover_thickness_mm is not None):
            for var in (self.rear_face_bounds,self.left_face_bounds,self.right_face_bounds,
                        self.head_face_bounds,self.tail_face_bounds):
                var.set('左右外蓋使用原箱身面；原板編輯鎖定。')
        elif self.proposal.spec.right_flat_cover_thickness_mm is not None:
            self.right_face_bounds.set('右外蓋使用原箱身面；原板編輯鎖定。')
            for var in (self.rear_face_bounds,self.left_face_bounds,self.head_face_bounds,self.tail_face_bounds):
                var.set('右外蓋來源：原板編輯鎖定')
        elif self.proposal.spec.left_flat_cover_thickness_mm is not None:
            self.rear_face_bounds.set('左外蓋使用原箱身面；左側開口與其他原板編輯鎖定。')
            for var in (self.right_face_bounds,self.head_face_bounds,self.tail_face_bounds):
                var.set('左外蓋來源：其他原板編輯鎖定')
            measured = api.project_wire_pull_plain_overlay_view_dimensions(self._committed_result.geometry)
            if measured is None:
                self.left_face_bounds.set('Engine 左側外皮基準；包外尺寸依已解析組合體顯示。')
            else:
                self.left_face_bounds.set('Engine 左側外皮基準；W%.3f 箱身外貼 T%.3f 後包外 W%.3f。'
                    %(self.proposal.spec.width,left_thickness,measured[0]))
        else:
            self.rear_face_bounds.set('後開口 U/V 為原專案來源；已裝蓋時鎖定原板編輯。')
            for var in (self.right_face_bounds, self.head_face_bounds, self.tail_face_bounds):
                var.set('單後蓋來源：原板編輯鎖定')
            if snapshot.get('wire_pull_standard', {}).get('version') == 3:
                self.left_face_bounds.set('左側開口依原專案面 U/V 編輯；實際可用位置由 Engine 檢核。')
            else:
                self.left_face_bounds.set('單後蓋來源：原板編輯鎖定')
        self._edited_opening_face = None
        self._preview = None
        self._side_anchor_pending = None
        self.side_anchor_face.set('')
        self._side_anchor_face_changed()
        self._fold_check_pending = None
        self._corner_preview_active = False
        self._head_corner_pending = None
        self._tail_corner_pending = None
        self._strip_pending = None
        if self._right_strip_timer is not None:
            self.frame.after_cancel(self._right_strip_timer)
            self._right_strip_timer = None
        self._right_strip_pending = None
        self._mixed_strip_guard = None
        self._independent_pending = None
        self._refresh_independent_controls(snapshot)
        self._refresh_strip_controls()
        self.head_corner_amount.set(str(corner_amount))
        if is_tail_corner_check:
            self.tail_corner_amount.set(str(corner_amount))
        self._refresh_head_corner_controls()
        self._refresh_tail_corner_controls()
        self._left_seal_pending=None
        self.left_seal_remove_button.state(('!disabled',) if (is_left_seal or is_right_seal or is_rear_seal or is_opposed_seal) else ('disabled',))
        for widget in (self.left_pair_preview_button,self.left_pair_remove_button):
            widget.state(('!disabled',))
        self.left_pair_confirm_button.state(('disabled',) if standard.get('version') == 8 else ('!disabled',))
        if standard.get('version') == 8:
            self.left_pair_remove_button.state(('disabled',))
        if is_saved_fold_pair or is_formal_fold_pair:
            self.left_pair_preview_button.state(('disabled',))
        self.left_pair_remove_button.configure(
            text='預覽撤回正式確認' if is_formal_fold_pair else '預覽撤配對')
        if is_saved_fold_pair:
            self.folded_pair_manufacturing_button.pack(anchor='w')
        else:
            self.folded_pair_manufacturing_button.pack_forget()
        for widget in (self.fold_add_preview_button, self.fold_remove_preview_button, self.fold_confirm_button):
            widget.state(('disabled',) if (is_saved_fold_pair or is_formal_fold_pair) else ('!disabled',))
        if standard.get('version') in (3,4,5,6,9,12,13,15,28,29):
            if not self._left_seal_frame.winfo_manager():
                self._left_seal_frame.pack(fill='x')
        else:
            self._left_seal_frame.pack_forget()
        self._left_pair_pending = None
        self._pending_part_fold_edit = None
        self._face_selection_opening_draft = None
        self._dirty_fields.clear()
        self._dirty = False
        saved_head_tail_identity = standard.get('head_tail_flat_cover', {}).get('identity')
        selected = (tuple(saved_head_tail_identity)
                    if is_head_tail_check and isinstance(saved_head_tail_identity, list)
                    and tuple(saved_head_tail_identity) in self._identities
                    else _LEFT_FACE if is_saved_fold_pair or is_formal_fold_pair
                    else _RIGHT_FACE if right_bounds is not None
                    else _REAR_FACE if bounds is not None
                    else _HEAD_FACE if head_bounds is not None
                    else _TAIL_FACE if tail_bounds is not None
                    else None)
        self._mesh_selected_face = selected
        self._confirmed_face = None if (thickness is not None or left_thickness is not None or right_thickness is not None) else selected
        self._select(self._mesh_selected_face)
        self._refresh_fixed_group_list(self.proposal, snapshot=snapshot)
        self._lock_raw_controls()
        if is_right_strip_check:
            for widget in (self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button):
                widget.state(('disabled',))
            warning = ('右側雙蓋四角配對僅供檢查，不可正式出圖。' if is_right_corners_check
                       else '右側雙蓋與固定條已確認檢查，不可正式出圖。')
            self._check_banner.configure(text=warning)
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set(warning)
        elif is_strip_check:
            if is_mixed_strip_check:
                record = standard['left_mixed_u_strip_check']
                self.strip_axis.set('混合')
                self.strip_fields['seam'].set(str(record['seam_u']))
                self.strip_fields['thickness'].set(str(record['strip_thickness_mm']))
                self.mixed_strip_seam_v.set(str(record['seam_v']))
                self.mixed_strip_priority.set({None:'自動', 'u':'U', 'v':'V'}[record['priority']])
                strip_labels = {v:k for k, v in self._MIXED_STRIP_IDS.items()}
                strip_labels['box_body'] = '箱身'
                cover_labels = {v:k for k, v in self._MIXED_COVER_IDS.items()}
                fields = ('host_u','host_v','cover_slot_width_mm','cover_slot_length_mm',
                          'cover_slot_rotation_deg','strip_diameter_mm')
                rows = list(record['screw_rows'])
                if standard.get('version') == 26:
                    rows.extend(standard['left_mixed_u_strip_manufacturing']['body_screw_rows'])
                self.mixed_strip_rows.set('; '.join(','.join(map(str, (
                    row['group_id'], strip_labels[row['strip_id']], cover_labels[row['cover_id']],
                    *(row[key] for key in fields),
                ))) for row in rows))
                warning = ('L 型主固定條僅供檢查，可還原 U 型主條，不可正式出圖。'
                           if standard.get('version') == 30 else '四蓋固定條來源已確認；正式出圖需先存檔並由系統驗證。'
                           if standard.get('version') == 26
                           else '混合固定條 CHECK：可檢視與撤除，不可正式出圖。')
            elif standard.get('version') == 40:
                record = standard['left_shared_opening_strip_profile_check']
                self.strip_axis.set('上下' if record['seam_v'] is not None else '左右')
                profile = record['profile']
                if len(profile) == 1:
                    self.strip_profile.set('平板')
                elif profile[0]['phase6_key'] == 'left_leg':
                    self.strip_profile.set('L 左折')
                else:
                    self.strip_profile.set('L 右折')
                self.strip_profile_fields['seat'].set(str(
                    next(segment['length'] for segment in profile if segment['phase6_key'] == 'seat')))
                self.strip_profile_fields['leg'].set(str(
                    next((segment['length'] for segment in profile
                          if segment['phase6_key'] in ('left_leg', 'right_leg')), '')))
                self.strip_fields['seam'].set(str(record['seam_v'] if record['seam_v'] is not None
                                                  else record['seam_u']))
                self.strip_fields['thickness'].set(str(record['strip_thickness_mm']))
                warning = 'L 型／平板固定條 CHECK 已儲存，可檢視與撤除，不可正式出圖。'
            else:
                record = standard['left_shared_opening_strip_check']
                self.strip_axis.set('上下' if 'seam_v' in record else '左右')
                self.strip_profile.set('既有 U 型')
                warning = '固定條組件已儲存；正式 DXF 需通過 Engine 來源驗證。'
            self._refresh_strip_controls()
            self._check_banner.configure(text=warning)
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button,
                           self.cover_thickness_entry, self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            self.status.set(warning)
        elif is_l_formal or is_flat:
            l_row = standard['left_mixed_u_strip_check']
            # The saved L form and operator-entered body pairs remain visible
            # for review; Engine replay is the only geometry authority.
            self.strip_axis.set('混合')
            self.strip_fields['seam'].set(str(l_row['seam_u']))
            self.mixed_strip_seam_v.set(str(l_row['seam_v']))
            self.strip_fields['thickness'].set(str(l_row['strip_thickness_mm']))
            self.mixed_strip_priority.set({None: '自動', 'u': 'U', 'v': 'V'}[l_row['priority']])
            strip_labels = {v:k for k, v in self._MIXED_STRIP_IDS.items()}
            strip_labels['left_mixed_l_strip_primary'] = '主'
            strip_labels['left_mixed_flat_strip_primary'] = '主'
            strip_labels['box_body'] = '箱身'
            cover_labels = {v:k for k, v in self._MIXED_COVER_IDS.items()}
            rows = [dict(row, strip_id='left_mixed_flat_strip_primary' if is_flat else 'left_mixed_l_strip_primary')
                    for row in l_row['screw_rows']]
            if standard.get('version') in (31, 33):
                rows.extend(standard['left_mixed_flat_primary_formal' if is_flat else 'left_mixed_l_primary_formal']['body_screw_rows'])
            fields = ('host_u','host_v','cover_slot_width_mm','cover_slot_length_mm',
                      'cover_slot_rotation_deg','strip_diameter_mm')
            self.mixed_strip_rows.set('; '.join(','.join(map(str, (
                row['group_id'], strip_labels[row['strip_id']], cover_labels[row['cover_id']],
                *(row[key] for key in fields),
            ))) for row in rows))
            self._check_banner.configure(text=('平板主固定條僅供檢查，不可正式出圖。' if standard.get('version') == 32 else '主固定條與配對孔已正式確認。重新開啟專案時會重算，正式出圖只產生一份合圖 DXF。'))
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button,
                           self.cancel_button, self.cover_button, self.left_cover_button,
                           self.right_cover_button, self.cover_thickness_entry,
                           self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            self.status.set('平板主固定條僅供檢查；請另存後確認配對孔。' if standard.get('version') == 32 else '主固定條及配對孔已確認；可另存後正式出圖。')
        elif is_independent_check:
            warnings = independent_result.diagnostics.warnings
            if warnings == ('WIRE_PULL_LEFT_INDEPENDENT_COVERS_SAVED_EXPORT_REQUIRES_VALIDATION',):
                warning = '獨立蓋板來源已確認；正式 DXF 需通過 Engine 來源驗證。'
            else:
                warning = '獨立蓋板 CHECK：不可正式出圖。' + '、'.join(warnings)
            self._check_banner.configure(text=warning)
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button,
                           self.cover_thickness_entry, self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            self.status.set(warning)
        elif is_fold_check or is_formal_fold_pair:
            warning = ('左折邊蓋已確認正式加工；另存後可輸出單一合圖 DXF。' if is_formal_fold_pair
                       else '已讀回折邊蓋配對孔，僅供檢查，不可正式出圖。' if is_saved_fold_pair
                       else '折邊蓋 CHECK：僅供檢視，未授權正式 DXF 出圖。')
            self._check_banner.configure(text=warning)
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button,
                           self.cover_thickness_entry, self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            if standard.get('version') == 8:
                for widget in self._raw_widgets:
                    if isinstance(widget, ttk.Entry) and str(widget.cget('textvariable')) == str(self.fields['width']):
                        widget.state(('!disabled',))
                for widget in (self.preview_button, self.confirm_button, self.cancel_button):
                    widget.state(('!disabled',))
            self.status.set(warning)
        elif is_head_tail_fastener_manufacturing:
            formal_row = standard.get('head_fastener_manufacturing') or standard.get('tail_fastener_manufacturing') or {}
            label = '封尾' if (formal_row.get('identity') or [''])[0] == 'tail' else '封頭'
            warning = f'{label}配對孔正式來源已由 Engine 確認；Save/Open 會重驗，正式出圖走原合圖 DXF。'
            self._check_banner.configure(text=warning)
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button,
                           self.cover_thickness_entry, self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            self.status.set(warning)
        elif is_dual_fastener_check or is_dual_fastener_manufacturing:
            if is_dual_fastener_check:
                warning = DUAL_FASTENER_CHECK_GUIDANCE
                self.dual_fastener_formal_confirm_button.pack(fill='x')
            else:
                warning = '封頭／封尾雙蓋配對孔已正式確認；出圖由 Engine 重驗並輸出單一合圖 DXF。'
            self._check_banner.configure(text=warning)
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button,
                           self.cover_thickness_entry, self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            self.status.set(warning)
        elif is_head_tail_check:
            warning = ('封頭／封尾固定帶 CHECK 已保存，Save/Open 由 Engine 重算；'
                       '僅供檢視，未新增加工孔或授權正式 DXF 出圖。'
                       if is_head_tail_fastener_check else
                       '封頭／封尾外貼平板蓋 CHECK：來源可重播，僅供檢視，未授權正式 DXF 出圖。')
            self._check_banner.configure(text=warning)
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button,
                           self.cover_thickness_entry, self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            self.status.set(warning)
            if is_head_tail_fastener_check:
                check = self._head_tail_fastener_band_committed_check
                self._render_head_tail_fastener_band_check_scene(
                    self._head_tail_fastener_host_canvas, check.host_scene,
                )
                self._render_head_tail_fastener_band_check_scene(
                    self._head_tail_fastener_cover_canvas, check.cover_scene,
                )
                self._update_head_tail_fastener_band_markers()
        elif is_corner_check:
            self._check_banner.configure(text='封頭截角 CHECK：未授權正式 DXF 出圖。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button,
                           self.cover_thickness_entry, self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            self.status.set('已讀回封頭截角 CHECK；可調整尺寸或還原原截角。')
        elif is_tail_corner_check:
            self._check_banner.configure(text='封尾截角 CHECK：未授權正式 DXF 出圖。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button, self.cancel_button,
                           self.cover_button, self.left_cover_button, self.right_cover_button,
                           self.cover_thickness_entry, self.left_cover_thickness_entry, self.right_cover_thickness_entry):
                widget.state(('disabled',))
            self.status.set('已讀回封尾截角 CHECK；可調整尺寸或還原原截角。')
        elif is_opposed_seal_formal:
            for widget in (*self._raw_widgets, self.preview_button, self.confirm_button,
                           self.cancel_button, self.cover_button, self.left_cover_button,
                           self.right_cover_button, self.cover_thickness_entry,
                           self.left_cover_thickness_entry, self.right_cover_thickness_entry,
                           self.left_pair_preview_button, self.left_pair_remove_button):
                widget.state(('disabled',))
            self._check_banner.configure(text='右側封印已正式確認；另存專案後可輸出單一合圖 DXF。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set('右側封印已正式確認，左蓋不變。')
        elif is_left_seal or is_right_seal or is_rear_seal or is_opposed_seal:
            for widget in (*self._raw_widgets,self.preview_button,self.confirm_button,
                           self.cover_button,self.left_cover_button,self.right_cover_button,
                           self.cover_thickness_entry,self.left_cover_thickness_entry,self.right_cover_thickness_entry,
                           self.left_pair_preview_button,self.left_pair_remove_button):
                widget.state(('disabled',))
            warnings=self._committed_result.diagnostics.warnings
            if warnings:
                self._check_banner.configure(text=(
                    '雙蓋右側封印僅供檢查；啟用後按「確認封印」並存檔，即可出圖。' if is_opposed_seal
                    else seal_side_label+'蓋封印：'+ '、'.join(warnings)))
                self._check_banner.grid(row=2,column=0,columnspan=5,sticky='w')
            else:
                self._check_banner.grid_remove()
            self.status.set('已還原'+seal_side_label+'蓋封印設定。')
        elif is_left_pair:
            for widget in (self.preview_button,self.confirm_button,self.cancel_button,
                           self.cover_button,self.left_cover_button,self.right_cover_button):
                widget.state(('!disabled',))
            warning = left_pair_saved_warning_text(self._committed_result.diagnostics.warnings)
            if warning is not None:
                self._check_banner.configure(text=warning)
                self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
                self.status.set(warning)
            else:
                self._check_banner.grid_remove()
                self.status.set('已還原左蓋配對孔；正式出圖時仍須核對已存來源。')
        else:
            self._check_banner.grid_remove()
            for widget in (self.preview_button,self.confirm_button,self.cancel_button,
                           self.cover_button,self.left_cover_button,self.right_cover_button):
                widget.state(('!disabled',))
            self.status.set('已還原確認的專案來源。')
        self._hole_defaults_controls.restore(self.proposal, snapshot)
        self._sync_flat_cover_fold_buttons()

    def _seal_title(self):
        return {'left':'左','right':'右','rear':'後'}[self._seal_side]

    def _left_seal_inputs(self):
        if self._seal_side=='rear':
            if not self.left_seal_enabled.get():
                return False,'rear',None
            direction={'水平':'horizontal','垂直':'vertical'}.get(self.rear_seal_rail.get())
            if direction is None:
                raise ValueError('請選後蓋封印孔的水平或垂直留邊。')
            try:
                raw_offset=self.left_seal_offset.get().strip()
                offset=float(raw_offset) if raw_offset else None
            except ValueError:
                raise ValueError('封印孔距角端請輸入毫米數。') from None
            return True,'rear',(direction,offset,self.left_seal_flip.get())
        if self.left_seal_auto.get():
            raw_offset=self.left_seal_offset.get().strip()
            try:
                offset=float(raw_offset) if raw_offset else None
            except ValueError:
                raise ValueError('封印孔距角端請輸入毫米數。') from None
            return self.left_seal_enabled.get(),'default',(offset,self.left_seal_flip.get())
        raw=self.left_seal_positions.get().strip()
        positions=None
        if raw:
            try:
                positions=tuple((group.strip(),float(u),float(v)) for group,u,v in
                    (row.split(',') for row in raw.replace('；',';').split(';')))
            except ValueError:
                raise ValueError('封印孔格式：識別,U,V；每列一組。') from None
        return self.left_seal_enabled.get(),'explicit',positions

    def _left_seal_candidate(self,source,inputs,remove):
        # The original seal controls are shared; send only the selected side
        # identity and operator values to the corresponding public Engine port.
        version=source.get('wire_pull_standard',{}).get('version')
        if version in (6,28,29):
            if version == 29:
                source = api.withdraw_wire_pull_opposed_right_seal_manufacturing_source(
                    source, expected_snapshot=source)
            if remove:
                return api.withdraw_wire_pull_opposed_right_seal_check(source, expected_snapshot=source)
            enabled, mode, settings = inputs
            if mode != 'default':
                raise ValueError('請依右側開口留邊設定封印。')
            offset, opposite = settings
            return api.configure_wire_pull_opposed_right_seal_check(
                source, expected_snapshot=source, identity=_RIGHT_FACE, enabled=enabled,
                rail_offset_mm=offset, opposite_diagonal=opposite)
        if version in (3,15):
            if remove:
                return api.withdraw_wire_pull_rear_flat_cover_seal_pairs(source,expected_snapshot=source)
            if not inputs[0]:
                return api.configure_wire_pull_rear_flat_cover_seal_pairs(
                    source,expected_snapshot=source,identity=_REAR_FACE,enabled=False)
            direction,offset,opposite=inputs[2]
            return api.configure_wire_pull_rear_flat_cover_seal_pairs(
                source,expected_snapshot=source,identity=_REAR_FACE,rail_direction=direction,
                rail_offset_mm=offset,opposite_diagonal=opposite)
        right=version in (5,13)
        identity=_RIGHT_FACE if right else _LEFT_FACE
        if remove:
            withdraw=(api.withdraw_wire_pull_right_cover_seal_pairs_check if right else
                      api.withdraw_wire_pull_left_cover_seal_pairs_check)
            return withdraw(source,expected_snapshot=source)
        enabled,mode,settings=inputs
        if mode=='default':
            offset,opposite=settings
            configure=(api.configure_wire_pull_right_cover_default_seal_pairs if right else
                       api.configure_wire_pull_left_cover_default_seal_pairs)
            return configure(source,expected_snapshot=source,identity=identity,enabled=enabled,
                rail_offset_mm=offset,opposite_diagonal=opposite)[0]
        configure=(api.configure_wire_pull_right_cover_seal_pairs_check if right else
                   api.configure_wire_pull_left_cover_seal_pairs_check)
        return configure(source,expected_snapshot=source,identity=identity,enabled=enabled,positions=settings)[0]

    def _seal_candidate_view(self, candidate):
        if candidate['wire_pull_standard']['version'] == 29:
            proposal, result, _, dimensions = api.project_wire_pull_opposed_right_seal_manufacturing_workspace(candidate)
            return proposal, result, dimensions
        if candidate['wire_pull_standard']['version'] == 28:
            proposal, result, _, dimensions = api.project_wire_pull_opposed_right_seal_workspace(candidate)
            return proposal, result, dimensions
        proposal, result = self._fold_preview_result(candidate)
        return proposal, result, None

    def preview_left_seal(self,remove=False):
        from pathlib import Path
        from hashlib import sha256
        opposed = (self.controller.committed_snapshot() or {}).get('wire_pull_standard', {}).get('version') in (6,28,29)
        try:
            self._require_current_source()
            if self._dirty or self.controller.has_draft or self._preview is not None:
                raise ValueError('請先確認或取消目前變更。')
            source=self.controller.committed_snapshot()
            if source.get('wire_pull_standard',{}).get('version') not in (3,4,5,6,9,12,13,15,28,29):
                raise ValueError('請先確認一片符合條件的平蓋。')
            epoch=self.controller.project_load_epoch
            target=self.controller.project_path
            digest=sha256(Path(target).read_bytes()).hexdigest() if target else None
            inputs=None if remove else self._left_seal_inputs()
            candidate=self._left_seal_candidate(source,inputs,remove)
            proposal,result,dimensions=self._seal_candidate_view(candidate)
            self._left_seal_pending=(source,candidate,inputs,remove,epoch,target,digest)
            self._preview=(proposal,candidate,result)
            self._display(proposal,result,display_dimensions=dimensions)
            self.status.set(self._seal_title()+'蓋封印預覽，尚未確認。')
            return True
        except (OSError,ValueError,TypeError,OverflowError,KeyError) as exc:
            self.status.set(opposed_seal_error_text(exc) if opposed else single_cover_seal_error_text(exc))
            return False

    def confirm_left_seal(self):
        from pathlib import Path
        from hashlib import sha256
        opposed = (self.controller.committed_snapshot() or {}).get('wire_pull_standard', {}).get('version') in (6,28,29)
        try:
            self._require_current_source()
            if self._left_seal_pending is None:
                saved = self.controller.committed_snapshot() or {}
                standard = saved.get('wire_pull_standard', {})
                if standard.get('version') == 28 and standard['opposed_right_seal_check']['enabled']:
                    return self._confirm_saved_opposed_seal()
                raise ValueError('請先預覽側蓋封印變更。')
            source,candidate,inputs,remove,epoch,target,digest=self._left_seal_pending

            def ensure_current():
                if (self.controller.has_draft or self.controller.project_load_epoch!=epoch
                        or self.controller.project_path!=target or self.controller.committed_snapshot()!=source
                        or (target and sha256(Path(target).read_bytes()).hexdigest()!=digest)):
                    raise ValueError('WIRE_PULL_'+self._seal_side.upper()+'_SEAL_SOURCE_CHANGED')
                if not remove and self._left_seal_inputs()!=inputs:
                    raise ValueError('封印孔輸入已變更；請重新預覽。')

            ensure_current()
            again=self._left_seal_candidate(source,inputs,remove)
            if again!=candidate:
                raise ValueError('WIRE_PULL_'+self._seal_side.upper()+'_SEAL_SOURCE_CHANGED')
            if (again['wire_pull_standard']['version'] == 28
                    and again['wire_pull_standard']['opposed_right_seal_check']['enabled']):
                again = api.confirm_wire_pull_opposed_right_seal_manufacturing_source(
                    again, expected_snapshot=again, identity=_RIGHT_FACE, manufacturing_confirmed=True,
                )
            proposal,result,dimensions=self._seal_candidate_view(again)
            self._require_current_source()
            ensure_current()
            self.controller.confirm_designer(again)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(again))
            self.designer._phase6_committed_source_result=result
            self.restore(again)
            self._display(proposal,result,confirmed=True,display_dimensions=dimensions)
            label=self._seal_title()
            removed=remove or (inputs is not None and inputs[1]=='rear' and not inputs[0])
            if again['wire_pull_standard']['version'] == 29:
                self.status.set('已確認右側封印；存檔後可輸出單一合圖 DXF。')
            else:
                self.status.set('已撤除'+label+'蓋封印設定；請存檔。' if removed else '已確認'+label+'蓋封印設定；請存檔。')
            return True
        except (OSError,ValueError,TypeError,OverflowError,KeyError) as exc:
            self.status.set(opposed_seal_error_text(exc) if opposed else single_cover_seal_error_text(exc))
            return False

    def _left_pair_inputs(self):
        f=self.left_pair_fields
        try:
            cover_type=f['cover_type'].get()
            group=f['group'].get()
            if f['host_type'].get()!='圓孔' or cover_type not in ('圓孔','長條孔') or not group.strip():
                raise ValueError('配對的孔型或識別未指定。')

            def number(name):
                return float(f[name].get())

            def circle(side):
                return api.CircleFeature(number(side+'_diameter'), api.FeatureAnchor.ABSOLUTE_FINISHED_FACE,
                                         api.Vec2(number(side+'_u'),number(side+'_v')))

            if cover_type == '長條孔':
                rotation = {'沿 U': 0, '沿 V': 90}[f['cover_slot_direction'].get()]
                cover = api.build_wire_pull_left_pair_cover_slot_feature(
                    u=number('cover_u'), v=number('cover_v'), width_mm=number('cover_slot_width'),
                    length_mm=number('cover_slot_length'), rotation_deg=rotation,
                )
            else:
                cover = circle('cover')
            return dict(identity=_LEFT_FACE,group_id=group,axis=(1,0,0),
                        host_feature=circle('host'),cover_feature=cover)
        except (KeyError,ValueError,OverflowError):
            raise ValueError('請明示兩側孔型、尺寸、各自 U/V 與配對識別；長條孔須選方向。') from None

    def _left_pair_preview(self, remove):
        from pathlib import Path
        version = (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version')
        if version in (34, 35) and not remove:
            self.status.set('請先撤除已確認的折邊蓋配對孔。')
            return False
        if (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') == 8:
            if remove:
                self.status.set('左折蓋配對孔僅供檢視，沒有已保存配對可撤除。')
                return False
            return self._preview_folded_pair()
        try:
            self._require_current_source()
            if self._dirty or self.controller.has_draft or self._preview is not None:
                raise ValueError('請先確認或取消目前變更。')
            source=self.controller.committed_snapshot()
            epoch=self.controller.project_load_epoch
            path=self.controller.project_path
            inputs=None if remove else self._left_pair_inputs()
            digest=None
            if remove:
                if version in (34, 35):
                    saved_path, digest, source, epoch = self._head_tail_check_source_state()
                    path = str(saved_path)
                candidate = self._withdraw_left_pair_candidate(source)
            else:
                if not path:
                    raise ValueError('請先保存左蓋專案。')
                path=str(Path(path).absolute())
                digest=api.inspect_wire_pull_saved_export(path,expected_snapshot=source).source_sha256
                candidate=api.confirm_wire_pull_left_fixed_pair_source(path,expected_source_sha256=digest,**inputs)
            proposal,result=self._fold_preview_result(candidate)
            self._left_pair_pending=(deepcopy(source),candidate,inputs,remove,epoch,path,digest)
            self._preview=(proposal,candidate,result)
            self._display(proposal,result)
            self._check_banner.configure(text='左蓋配對孔預覽：尚未確認，不可正式出圖。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set('撤配對預覽；未確認。' if remove else '左蓋配對孔預覽；未確認，不能出圖。')
            return True
        except (OSError,ValueError,TypeError,OverflowError,KeyError) as exc:
            if (remove and version == 34
                    and str(exc) == 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED'
                    and self._folded_pair_withdrawal_needs_save()):
                self.status.set('請先存檔，再預覽撤回配對孔。')
            else:
                self.status.set(folded_pair_withdrawal_error_text(exc)
                                if remove and version in (34, 35) else left_pair_error_text(exc))
            return False

    def _folded_pair_withdrawal_needs_save(self):
        from hashlib import sha256
        from pathlib import Path

        receipt = self._unsaved_folded_pair_withdrawal
        raw_path = self.controller.project_path
        if receipt is None or not raw_path:
            return False
        path, digest, epoch, expected = receipt
        current = Path(raw_path).absolute()
        if (current != path or self.controller.project_load_epoch != epoch
                or self.controller.committed_snapshot() != expected
                or self._source_snapshot != expected):
            return False
        try:
            return sha256(current.read_bytes()).hexdigest() == digest
        except OSError:
            return False

    def preview_left_pair(self):
        return self._left_pair_preview(False)

    def preview_left_pair_withdraw(self):
        return self._left_pair_preview(True)

    @staticmethod
    def _withdraw_left_pair_candidate(source):
        if source.get('wire_pull_standard', {}).get('version') == 35:
            return api.withdraw_wire_pull_left_folded_cover_manufacturing_source(
                source, expected_snapshot=source)
        if source.get('wire_pull_standard', {}).get('version') == 34:
            return api.withdraw_wire_pull_left_folded_cover_fixed_pair_check_source(
                source, expected_snapshot=source)
        return api.withdraw_wire_pull_left_fixed_pair_source(source)

    def confirm_left_pair(self):
        if self._folded_pair_pending is not None:
            return self._confirm_folded_pair()
        from pathlib import Path
        from hashlib import sha256
        folded_withdrawal = False
        try:
            self._require_current_source()
            if self._left_pair_pending is None:
                raise ValueError('請先預覽配對變更。')
            source,candidate,inputs,remove,epoch,path,digest=self._left_pair_pending
            folded_withdrawal = remove and source['wire_pull_standard']['version'] in (34, 35)
            if (self.controller.has_draft or self.controller.project_load_epoch!=epoch or self.controller.committed_snapshot()!=source
                    or self._source_snapshot!=source or (not remove and str(Path(self.controller.project_path or '').absolute())!=path)):
                raise ValueError('WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED')
            if not remove and self._left_pair_inputs()!=inputs:
                raise ValueError('配對輸入已變更；請重新預覽。')
            if folded_withdrawal and (str(Path(self.controller.project_path or '').absolute()) != path
                                      or sha256(Path(path).read_bytes()).hexdigest() != digest):
                raise ValueError('WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED')
            again=(self._withdraw_left_pair_candidate(source) if remove else
                   api.confirm_wire_pull_left_fixed_pair_source(path,expected_source_sha256=digest,**inputs))
            if again!=candidate:
                raise ValueError('WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED')
            proposal,result=self._fold_preview_result(again)
            self._require_current_source()
            if (self.controller.has_draft or self.controller.project_load_epoch != epoch
                    or ((not remove or folded_withdrawal)
                        and (str(Path(self.controller.project_path or '').absolute()) != path
                             or sha256(Path(path).read_bytes()).hexdigest() != digest))):
                raise ValueError('WIRE_PULL_LEFT_PAIR_SOURCE_CHANGED')
            self.controller.confirm_designer(again)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(again))
            self.designer._phase6_committed_source_result=result
            self.restore(again)
            self._display(proposal,result,confirmed=True)
            if remove and source['wire_pull_standard']['version'] == 35:
                self._unsaved_folded_pair_withdrawal = (
                    Path(path).absolute(), digest, self.controller.project_load_epoch,
                    deepcopy(again),
                )
                self.status.set('已撤回正式確認，原配對孔保留為檢查來源。')
            else:
                if remove:
                    self.status.set('已撤除配對。')
                else:
                    warning = left_pair_saved_warning_text(result.diagnostics.warnings)
                    self.status.set('已確認左蓋配對孔；' + (
                        warning if warning is not None else '請儲存專案後再出圖。'
                    ))
            return True
        except (OSError,ValueError,TypeError,OverflowError,KeyError) as exc:
            self.status.set(folded_pair_withdrawal_error_text(exc)
                            if folded_withdrawal else left_pair_error_text(exc))
            return False

    def cancel_left_pair(self):
        if self._folded_pair_pending is not None:
            return self._cancel_folded_pair('已取消左折蓋配對孔檢視。')
        result=self.cancel_fold_check()
        if result:
            self.status.set('已取消配對變更。')
        return result

    def _preview_folded_pair(self):
        from gui_modules.drawing import render_drawing_scene
        from gui_modules.rendering.transforms import phase6_2d_material_viewport

        if self._folded_pair_pending is not None:
            self.status.set('請先取消目前配對孔檢視。')
            return False
        try:
            path, digest, source, epoch = self._head_tail_check_source_state()
            inputs = self._left_pair_inputs()
            inputs.pop('axis')
            check = api.propose_wire_pull_left_folded_cover_fixed_pair_check(
                path, expected_source_sha256=digest, **inputs)
            committed = self.designer._phase6_committed_source_result
            staged = (self.proposal, source, committed)
            pending = dict(path=path, source_sha256=digest, snapshot=source, epoch=epoch,
                           committed_result=committed, staged=staged, inputs=inputs)
            if check.source_sha256 != digest or not self._head_tail_check_source_is_current(pending):
                raise ValueError('配對孔來源已變更。')
            self._folded_pair_pending = pending
            self._preview = staged
            result = replace(committed, geometry=check.geometry,
                             diagnostics=replace(committed.diagnostics, warnings=(check.warning,)))
            self._render_head_tail_flat_cover_candidate(
                result, self.designer._phase6_committed_source_dimensions,
                scope='左折蓋配對孔檢視（非加工）')
            if self.designer.final_scene_view.cutting_mesh_error:
                raise ValueError('組合體顯示失敗。')
            self._folded_pair_view.pack(fill='x')
            for canvas, render in zip(self._folded_pair_canvases,
                                      (check.body.render_data, check.cover_render)):
                canvas.update_idletasks()
                if self._folded_pair_pending is not pending:
                    return False
                transform, *_ = phase6_2d_material_viewport(
                    render.material.bounds, max(1, canvas.winfo_width()), max(1, canvas.winfo_height()),
                    top_gutter=12, right_gutter=12, bottom_gutter=12, left_gutter=12)
                render_drawing_scene(canvas, render.scene, transform)
            self.left_pair_confirm_button.state(('!disabled',))
            self.status.set('左折蓋配對孔預覽：確認後可另存，僅供檢查，不可正式出圖。')
            self._folded_pair_timer = self.frame.after(250, self._watch_folded_pair)
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError, RuntimeError) as exc:
            self._cancel_folded_pair('無法檢視配對孔。')
            reason = str(exc)
            self.status.set(reason if not reason.isascii() else
                            '無法檢視配對孔；請檢查已存來源、孔型、位置及兩片實料。')
            return False

    def _confirm_folded_pair(self):
        pending = self._folded_pair_pending
        stale = '配對孔來源已變更，請重開專案並重新預覽。'
        try:
            if not self._head_tail_check_source_is_current(pending, staged=pending['staged']):
                raise ValueError(stale)
            inputs = self._left_pair_inputs()
            inputs.pop('axis')
            if inputs != pending['inputs']:
                raise ValueError('配對輸入已變更，請重新預覽。')
            source = pending['snapshot']
            joint = api.replay_wire_pull_folded_cover_check_source(source).joint
            candidate = api.confirm_wire_pull_left_folded_cover_fixed_pair_check_source(
                pending['path'], expected_source_sha256=pending['source_sha256'],
                overlay_joint=joint, **inputs)
            proposal, result = self._fold_preview_result(candidate)
            if not self._head_tail_check_source_is_current(pending, staged=pending['staged']):
                raise ValueError(stale)
            self._clear_folded_pair()
            self.controller.confirm_designer(candidate)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            self.restore(candidate)
            self._display(proposal, result, confirmed=True)
            self.status.set('已確認折邊蓋配對孔，可另存專案；僅供檢查，不可正式出圖。')
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError):
            self._cancel_folded_pair(stale)
            return False

    def confirm_folded_pair_manufacturing(self):
        """Confirm the sole saved left folded pair, not a transient mesh selection."""
        stale = '左折邊蓋來源已變更，請重開專案再確認。'
        try:
            path, digest, source, epoch = self._head_tail_check_source_state()
            # This dedicated action is scoped to the validated v34 record.
            # Generic face picking intentionally excludes folded-cover scenes.
            if source['wire_pull_standard']['version'] != 34:
                self.status.set('請先保存左側折邊蓋配對孔，再確認正式加工。')
                return False
            pending = dict(path=path, source_sha256=digest, snapshot=source, epoch=epoch,
                           committed_result=self.designer._phase6_committed_source_result)
            if not messagebox.askyesno(
                    '確認左折邊蓋正式加工',
                    '確認此已保存的配對孔用於正式加工？確認後請另存專案，再輸出單一合圖。'
                    '原檢查專案不會改寫。',
                    default='no', parent=getattr(self.host, 'root', None)):
                self.status.set('已取消正式加工確認；原專案未變。')
                return False
            if not self._head_tail_check_source_is_current(pending):
                raise ValueError(stale)
            pair = api.replay_wire_pull_left_folded_cover_fixed_pair_check_source(source)
            joint, = pair.geometry.joints_for('left-folded-cover')
            candidate = api.confirm_wire_pull_left_folded_cover_manufacturing_source(
                path, expected_source_sha256=digest, identity=_LEFT_FACE, group_id=pair.group_id,
                overlay_joint=joint, manufacturing_confirmed=True)
            proposal, result, _, dimensions = api.project_wire_pull_left_folded_cover_manufacturing_workspace(candidate)
            if not self._head_tail_check_source_is_current(pending):
                raise ValueError(stale)
            self.controller.confirm_designer(candidate)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            self.restore(candidate)
            self._display(proposal, result, confirmed=True, display_dimensions=dimensions)
            self.status.set('左折邊蓋已確認正式加工；另存後可輸出單一合圖 DXF。')
            return True
        except (OSError, ValueError, TypeError, KeyError):
            self.status.set(stale)
            return False

    def _watch_folded_pair(self):
        from hashlib import sha256
        from pathlib import Path

        self._folded_pair_timer = None
        pending = self._folded_pair_pending
        if pending is None:
            return
        try:
            self._require_current_source()
            path = Path(self.controller.project_path or '').absolute()
            current = (self._preview is pending['staged']
                       and self.controller.project_load_epoch == pending['epoch']
                       and self.designer._phase6_committed_source_result is pending['committed_result']
                       and not self.controller.has_draft and not self._dirty
                       and path == pending['path']
                       and sha256(path.read_bytes()).hexdigest() == pending['source_sha256'])
        except (OSError, ValueError, TypeError):
            current = False
        if not current:
            self._cancel_folded_pair('配對孔來源已變更，舊檢視已取消。')
        else:
            self._folded_pair_timer = self.frame.after(250, self._watch_folded_pair)

    def _folded_pair_input_changed(self, *_args):
        if self._folded_pair_pending is not None:
            self._cancel_folded_pair('配對輸入已變更，請重新預覽。')

    def _clear_folded_pair(self):
        pending = self._folded_pair_pending
        self._folded_pair_pending = None
        if self._folded_pair_timer is not None:
            self.frame.after_cancel(self._folded_pair_timer)
            self._folded_pair_timer = None
        if pending is None:
            return False
        if self._preview is pending['staged']:
            self._preview = None
        self.left_pair_confirm_button.state(('disabled',))
        for canvas in self._folded_pair_canvases:
            canvas.delete('all')
        self._folded_pair_view.pack_forget()
        return True

    def _cancel_folded_pair(self, reason):
        if not self._clear_folded_pair():
            return False
        import fold_designer_bridge as bridge
        bridge._phase6_render_committed_view(self.designer)
        self.status.set(reason)
        return True

    def _fold_inputs(self):
        f = self.fold_check_fields
        try:
            selection = {key: labels[f[key].get()] for key, labels in _FOLD_CHECK_CHOICES.items()}
        except KeyError:
            raise ValueError('請選擇蓋板面、折邊、折軸與接合方式。') from None
        try:
            return dict(selection, angle=float(f['angle'].get()),
                fold_length=float(f['fold_length'].get()), core_length=float(f['core_length'].get()),
                span=float(f['span'].get()), thickness=float(f['thickness'].get()))
        except (ValueError,OverflowError):
            raise ValueError('請明示折料、主料、跨度、厚度及角度。') from None

    def _fold_preview_result(self, candidate):
        if candidate['wire_pull_standard']['version'] == 35:
            proposal, result, _, _ = api.project_wire_pull_left_folded_cover_manufacturing_workspace(candidate)
        elif candidate['wire_pull_standard']['version'] in (8, 34):
            proposal,result,_=api.project_wire_pull_folded_cover_check_view(candidate)
        else:
            proposal,_=api.restore_wire_pull_project_snapshot(candidate)
            result=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=candidate))
        return proposal,result

    def _fold_preview(self, remove):
        try:
            self._require_current_source()
            if self._dirty or self.controller.has_draft or self._preview is not None:
                raise ValueError('請先確認或取消目前變更。')
            source=self.controller.committed_snapshot()
            inputs=None if remove else self._fold_inputs()
            candidate=(api.withdraw_wire_pull_folded_cover_check_source(source) if remove else
                       api.confirm_wire_pull_operator_folded_cover_check(source,**inputs))
            proposal,result=self._fold_preview_result(candidate)
            self._fold_check_pending=(deepcopy(source),candidate,inputs,remove)
            self._preview=(proposal,candidate,result)
            self._display(proposal,result)
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set('撤蓋預覽；未確認。' if remove else '折邊蓋預覽，尚未確認，不能出圖。')
            return True
        except (ValueError,TypeError,OverflowError,KeyError) as exc:
            self.status.set(folded_cover_error_text(exc));return False

    def preview_fold_check(self):
        return self._fold_preview(False)

    def preview_fold_withdraw(self):
        return self._fold_preview(True)

    def confirm_fold_check(self):
        try:
            self._require_current_source()
            if self._fold_check_pending is None:
                raise ValueError('請先預覽折蓋變更。')
            source,candidate,inputs,remove=self._fold_check_pending
            if self.controller.committed_snapshot()!=source or self._source_snapshot!=source:
                raise ValueError('WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED')
            if not remove and self._fold_inputs()!=inputs:
                raise ValueError('折蓋輸入已變更；請重新預覽。')
            again=(api.withdraw_wire_pull_folded_cover_check_source(source) if remove else
                   api.confirm_wire_pull_operator_folded_cover_check(source,**inputs))
            if again!=candidate:
                raise ValueError('WIRE_PULL_FOLD_CHECK_SOURCE_CHANGED')
            proposal,result=self._fold_preview_result(again)
            self.controller.confirm_designer(again)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(again))
            self.designer._phase6_committed_source_result=result
            self.restore(again)
            self._display(proposal,result,confirmed=True)
            self.status.set('已撤除折蓋。' if remove else '已確認左折邊蓋，僅供檢查，不能正式出圖。')
            return True
        except (ValueError,TypeError,OverflowError,KeyError) as exc:
            self.status.set(folded_cover_error_text(exc));return False

    def cancel_fold_check(self):
        if self._folded_pair_pending is not None:
            return self._cancel_folded_pair('已取消左折蓋配對孔檢視。')
        source=self.controller.committed_snapshot()
        opposed = (source or {}).get('wire_pull_standard', {}).get('version') in (6,28,29)
        try:
            proposal,result,dimensions=self._seal_candidate_view(source)
            self.designer._phase6_committed_source_result=result
            self.restore(source)
            self._display(proposal,result,confirmed=True,display_dimensions=dimensions)
            self.status.set('已取消封印變更。' if opposed else '已取消折蓋變更。')
            return True
        except (ValueError,TypeError,KeyError) as exc:
            version = (source or {}).get('wire_pull_standard', {}).get('version')
            present = (opposed_seal_error_text if opposed
                       else single_cover_seal_error_text if version in (3,4,5,9,12,13,15)
                       else folded_cover_error_text)
            self.status.set(present(exc));return False

    def _require_current_source(self, *, allow_hole_defaults_pending=False):
        defaults_controls = getattr(self, '_hole_defaults_controls', None)
        if (not allow_hole_defaults_pending and defaults_controls is not None
                and defaults_controls._pending is not None):
            raise ValueError('WIRE_PULL_HOLE_DEFAULTS_UNSAVED_PREVIEW')
        snapshot = self.controller.committed_snapshot()
        if (self._source_snapshot is None
                or self._source_epoch != self.controller.project_load_epoch
                or snapshot != self._source_snapshot
                or getattr(self.designer, '_phase6_input_snapshot', None) != self._source_snapshot
                or self.host.fold_designer_app is not self.designer
                or getattr(self.designer, '_wire_pull_source_controls', None) is not self):
            raise ValueError('WIRE_PULL_FIXED_GROUP_SOURCE_STALE')

    def _wall_anchor_coordinate_space(self, identity):
        if identity is None:
            return 'UV'
        return api.wire_pull_hole_addition_position_space('anchor', identity[1], identity[0])

    def _set_wall_anchor_coordinate_labels(self, space):
        labels = ('X', 'Y') if space == 'XY' else ('U', 'V')
        for variable, axis in zip(self.side_anchor_axis_labels.values(), labels):
            variable.set(axis)
        self.side_anchor_space.set('世界 X/Y' if space == 'XY' else '原板 U/V')

    def _side_anchor_face_changed(self):
        self.side_anchor_group.set('')
        self._set_wall_anchor_coordinate_labels(
            self._wall_anchor_coordinate_space(self._wall_anchor_faces.get(self.side_anchor_face.get())))
        for var in self.side_anchor_fields.values():
            var.set('')

    def _refresh_side_anchor_groups(self, proposal, snapshot):
        # Use actual Engine members rather than assuming only operator-added UV
        # records are groups. Factory rear anchors already exist in this proposal.
        active = tuple(dict.fromkeys(m.group_id for m in proposal.members if m.kind == 'anchor'))
        self.side_anchor_group_picker.configure(values=active)
        if self.side_anchor_group.get() not in active:
            self.side_anchor_group.set('')
        eligible = (snapshot or {}).get('wire_pull_standard', {}).get('version') == 1 and proposal.options.anchor
        for widget in self._side_anchor_widgets:
            widget.state(('!disabled',) if eligible else ('disabled',))

    def _show_side_anchor_group(self):
        proposal = self._preview[0] if self._preview is not None else self._committed_proposal
        group = self.side_anchor_group.get()
        if not group:
            return
        members = [m for m in proposal.members if m.group_id == group and m.kind == 'anchor']
        if len(members) != 1:
            raise ValueError('WIRE_PULL_SIDE_ANCHOR_SOURCE_CHANGED')
        identity = (members[0].part_key, members[0].face_id)
        label = next((text for text, key in self._wall_anchor_faces.items() if key == identity), None)
        if label is None:
            raise ValueError('WIRE_PULL_SIDE_ANCHOR_SOURCE_CHANGED')
        self.side_anchor_face.set(label)
        space, point = api.wire_pull_hole_group_position(proposal, group)
        if space != self._wall_anchor_coordinate_space(identity):
            raise ValueError('WIRE_PULL_SIDE_ANCHOR_SOURCE_CHANGED')
        self._set_wall_anchor_coordinate_labels(space)
        for var, value in zip(self.side_anchor_fields.values(), point):
            var.set(str(value))

    def _stage_side_anchor(self, operation):
        space = 'UV'
        try:
            self._require_current_source()
            if self._dirty or self._dirty_fields or self._pending_part_fold_edit is not None or self._cover_transaction():
                raise ValueError('請先確認或取消目前的尺寸／蓋板變更。')
            if self._preview is not None and self._preview[1] != self._side_anchor_pending:
                raise ValueError('請先確認或取消其他預覽。')
            base = self._preview[1] if self._preview is not None else self.controller.committed_snapshot()
            identity = self._wall_anchor_faces.get(self.side_anchor_face.get())
            if identity is None:
                raise ValueError('WIRE_PULL_ANCHOR_FACE_REQUIRED')
            space = self._wall_anchor_coordinate_space(identity)
            prefix = 'added:rear-anchor:' if space == 'XY' else 'added:side-anchor:'
            group = prefix+uuid4().hex if operation == 'add' else self.side_anchor_group.get()
            point = None if operation == 'remove' else tuple(float(v.get()) for v in self.side_anchor_fields.values())
            if space == 'XY':
                snapshot = api.edit_wire_pull_rear_wall_anchor_source(base, expected_snapshot=base,
                            operation=operation, identity=identity, group_id=group, world_xy=point)
            else:
                snapshot = api.edit_wire_pull_anchor_face_source(base, expected_snapshot=base,
                            operation=operation, identity=identity, group_id=group, face_uv=point)
            proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
            result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
            self._preview = (proposal,snapshot,result)
            self._side_anchor_pending = deepcopy(snapshot)
            self._draft_removed = tuple(proposal.removed)
            self._dirty = False
            self._display(proposal,result)
            self._refresh_fixed_group_list(proposal,snapshot=snapshot)
            if operation != 'remove':
                self.side_anchor_group.set(group)
                self._show_side_anchor_group()
            self.status.set('Engine 預覽實體板面壁虎孔；尚未確認。')
            return True
        except (ValueError, TypeError, OverflowError) as exc:
            self.status.set(side_anchor_error_text(exc, coordinate_space=space))
            return False

    def _refresh_fixed_group_list(self, proposal, *, snapshot=None):
        self._refresh_side_anchor_groups(proposal, snapshot or self._source_snapshot or self.controller.committed_snapshot())
        if proposal.spec.rear_flat_cover_thickness_mm is not None:
            source = snapshot or self._source_snapshot or self.controller.committed_snapshot()
            try:
                check = api.propose_wire_pull_rear_flat_cover_fixed_holes_check(
                    source, _REAR_FACE,
                )
            except (TypeError, ValueError, OverflowError) as exc:
                self._fixed_pair_check = None
                self._fixed_group_rows = ()
                self.fixed_group_list.delete(0, 'end')
                self.status.set(fixed_group_error_text(exc))
                return
            self._fixed_pair_check = check
            groups = tuple(dict.fromkeys(member.group_id for member in check.members))
            self._fixed_group_rows = tuple((group, 'candidate') for group in groups)
            self.fixed_group_list.delete(0, 'end')
            for group in groups:
                self.fixed_group_list.insert('end', f'Engine CHECK 候選  {group}')
            return

        self._fixed_pair_check = None
        active = tuple(dict.fromkeys(
            member.group_id for member in proposal.members if member.kind == 'fixed'
        ))
        added = tuple(addition.group_id for addition in proposal.additions
                      if addition.kind == 'fixed')
        removed = tuple(group for group in proposal.removed
                        if group.startswith('fixed:') or group in added)
        groups = tuple(dict.fromkeys((*active, *added, *removed)))
        removed_set = set(proposal.removed)
        self._fixed_group_rows = tuple((group, 'removed' if group in removed_set else 'active')
                                       for group in groups)
        self.fixed_group_list.delete(0, 'end')
        for group, state in self._fixed_group_rows:
            label = '已移除' if state == 'removed' else '現存'
            self.fixed_group_list.insert('end', f'{label}  {group}')

    def _selected_fixed_group_rows(self):
        return tuple(self._fixed_group_rows[index]
                     for index in self.fixed_group_list.curselection())

    def _stage_fixed_group_removals(self, removed):
        self._require_current_source()
        previous = self._draft_removed
        self._draft_removed = tuple(removed)
        try:
            candidate = self._candidate()
        except (ValueError, TypeError, OverflowError) as exc:
            self._draft_removed = previous
            self.status.set(fixed_group_error_text(exc))
            return False
        self._preview = candidate
        self._dirty = True
        self._display(candidate[0], candidate[2])
        self._refresh_fixed_group_list(candidate[0], snapshot=candidate[1])
        self.status.set('Engine 預覽；固定孔組批次變更尚未確認。')
        return True

    def remove_fixed_groups(self):
        try:
            self._require_current_source()
        except ValueError as exc:
            self.status.set(fixed_group_error_text(exc))
            return False
        selected = self._selected_fixed_group_rows()
        if not selected:
            self.status.set(fixed_group_error_text('WIRE_PULL_FIXED_GROUP_SELECTION_REQUIRED'))
            return False
        if len(selected) < 2:
            self.status.set(fixed_group_error_text('WIRE_PULL_FIXED_GROUP_BATCH_REQUIRED'))
            return False
        if any(state != 'active' for _, state in selected):
            self.status.set(fixed_group_error_text('WIRE_PULL_FIXED_GROUP_STATE_CHANGED'))
            return False
        return self._stage_fixed_group_removals(
            (*self._draft_removed, *(group for group, _ in selected)),
        )

    def restore_fixed_groups(self):
        try:
            self._require_current_source()
        except ValueError as exc:
            self.status.set(fixed_group_error_text(exc))
            return False
        selected = self._selected_fixed_group_rows()
        if not selected:
            self.status.set(fixed_group_error_text('WIRE_PULL_FIXED_GROUP_SELECTION_REQUIRED'))
            return False
        if len(selected) < 2:
            self.status.set(fixed_group_error_text('WIRE_PULL_FIXED_GROUP_BATCH_REQUIRED'))
            return False
        if any(state != 'removed' for _, state in selected):
            self.status.set(fixed_group_error_text('WIRE_PULL_FIXED_GROUP_STATE_CHANGED'))
            return False
        restored = {group for group, _ in selected}
        return self._stage_fixed_group_removals(
            tuple(group for group in self._draft_removed if group not in restored),
        )

    def _candidate(self):
        self._require_current_source()
        if self._left_seal_pending is not None or self._source_snapshot.get('wire_pull_standard',{}).get('version') in (12,13,15,28):
            raise ValueError('請先確認、取消或撤除蓋板封印設定，再編輯箱體。')
        seal = self.front_seal_enabled.get()
        if seal != self._committed_proposal.options.seal and (
            self._cover_transaction()
            or self.controller.committed_snapshot().get('wire_pull_standard', {}).get('version') != 1
        ):
            raise ValueError('請先確認或取消外蓋變更，再調整標準前蓋封印孔。')
        defaults = []
        explicit = []
        for identity, name, enabled, fields in (
            (_REAR_FACE, "REAR", self.rear_opening_enabled, self.rear_opening_fields),
            (_RIGHT_FACE, "RIGHT", self.right_opening_enabled, self.right_opening_fields),
            (_LEFT_FACE, "LEFT", self.left_opening_enabled, self.left_opening_fields),
            (_HEAD_FACE, "HEAD", self.head_opening_enabled, self.head_opening_fields),
            (_TAIL_FACE, "TAIL", self.tail_opening_enabled, self.tail_opening_fields),
        ):
            values = tuple(var.get().strip() for var in fields.values())
            if not enabled.get():
                explicit.append(None)
            elif all(values):
                explicit.append(tuple(float(value) for value in values))
            elif any(values):
                raise ValueError(f"WIRE_PULL_{name}_OPENING_BOUNDS_REQUIRED")
            elif self._source_opening_bounds[len(explicit)] is not None:
                # A saved FW-derived opening need not occupy the hidden U/V
                # inputs. Keep its confirmed Engine geometry on later edits.
                explicit.append(self._source_opening_bounds[len(explicit)])
            else:
                defaults.append((len(explicit), identity))
                explicit.append(None)
        bounds, right_bounds, left_bounds, head_bounds, tail_bounds = explicit
        if defaults and self._cover_transaction():
            raise ValueError("WIRE_PULL_DEFAULT_OPENING_SOURCE_UNSUPPORTED")
        if self._cover_transaction():
            # The confirmed source owns the opening, not the shortened body's UV.
            committed = self.controller.committed_snapshot()
            committed_spec = self._committed_proposal.spec
            unrelated_preview = (committed_spec.rear_flat_cover_thickness_mm is None
                                 and committed_spec.left_flat_cover_thickness_mm is None
                                 and committed_spec.right_flat_cover_thickness_mm is None
                                 and self._preview is not None
                                 and self._preview[0].spec.rear_flat_cover_thickness_mm is None
                                 and self._preview[0].spec.left_flat_cover_thickness_mm is None
                                 and self._preview[0].spec.right_flat_cover_thickness_mm is None
                                 and self._preview[1] != committed)
            if (self._pending_part_fold_edit is not None or self._dirty_fields
                    or unrelated_preview
                    or any(float(var.get()) != getattr(committed_spec, name)
                           for name, var in self.fields.items())
                    or self._draft_removed != tuple(self._committed_proposal.removed)
                    or (bounds, right_bounds, head_bounds, tail_bounds) != tuple(self._source_opening_bounds[i] for i in (0, 1, 3, 4))):
                raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')
            version=committed.get('wire_pull_standard',{}).get('version')
            if version in (3,7) and (self.left_cover_enabled.get()
                                      or committed_spec.left_flat_cover_thickness_mm is not None):
                if (not self.cover_enabled.get() or self.right_cover_enabled.get()
                        or left_bounds != self._source_opening_bounds[2]):
                    raise ValueError('WIRE_PULL_REAR_LEFT_PROJECT_EDIT_REQUIRED')
                if self.left_cover_enabled.get():
                    text=self.left_cover_thickness.get().strip()
                    snapshot=api.edit_wire_pull_left_flat_cover_source(committed,enabled=True,
                        cover_thickness_mm=float(text) if text else None)
                else:
                    snapshot=api.edit_wire_pull_left_flat_cover_source(committed,enabled=False)
                proposal,_=api.restore_wire_pull_project_snapshot(snapshot)
                result=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
                return proposal,snapshot,result
            if (self.right_cover_enabled.get() or self.left_cover_enabled.get()
                    or committed_spec.right_flat_cover_thickness_mm is not None
                    or committed_spec.left_flat_cover_thickness_mm is not None):
                if self.cover_enabled.get() or committed_spec.rear_flat_cover_thickness_mm is not None:
                    raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
                if left_bounds != self._source_opening_bounds[2]:
                    raise ValueError('WIRE_PULL_SIDE_COVER_PROJECT_SOURCE_REQUIRED')
                snapshot=committed
                controls=((self.left_cover_enabled,self.left_cover_thickness,
                           committed_spec.left_flat_cover_thickness_mm,api.edit_wire_pull_left_flat_cover_source),
                          (self.right_cover_enabled,self.right_cover_thickness,
                           committed_spec.right_flat_cover_thickness_mm,api.edit_wire_pull_right_flat_cover_source))
                # Withdraw first, then install or change thickness. Every step is
                # an immutable Engine candidate; Confirm commits only the result.
                for enabled,entry,prior,edit in controls:
                    if not enabled.get() and prior is not None:
                        snapshot=edit(snapshot,enabled=False)
                for enabled,entry,prior,edit in controls:
                    if enabled.get():
                        text=entry.get().strip()
                        requested=float(text) if text else None
                        if prior is None or (requested is not None and requested != prior):
                            snapshot=edit(snapshot,enabled=True,cover_thickness_mm=requested)
                proposal,_=api.restore_wire_pull_project_snapshot(snapshot)
                result=api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
                return proposal,snapshot,result
            if self.cover_enabled.get() and self.left_cover_enabled.get():
                raise ValueError('WIRE_PULL_MULTIPLE_FLAT_COVERS_UNSUPPORTED')
            if committed.get('wire_pull_standard', {}).get('version') == 3:
                text = self.cover_thickness.get().strip()
                if not self.cover_enabled.get():
                    if left_bounds != self._source_opening_bounds[2]:
                        raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')
                    snapshot = api.edit_wire_pull_rear_flat_cover_source(committed, enabled=False)
                elif text and float(text) != committed_spec.rear_flat_cover_thickness_mm:
                    raise ValueError('WIRE_PULL_REAR_FIXED_HOLES_PROJECT_EDIT_REQUIRED')
                elif left_bounds == self._source_opening_bounds[2]:
                    snapshot = committed
                else:
                    snapshot = api.edit_wire_pull_rear_fixed_left_opening_source(
                        committed, identity=self._mesh_selected_face or self._edited_opening_face, bounds=left_bounds)
            elif left_bounds != self._source_opening_bounds[2]:
                raise ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')
            elif self.cover_enabled.get():
                text = self.cover_thickness.get().strip()
                snapshot = api.edit_wire_pull_rear_flat_cover_source(
                    committed, enabled=True, cover_thickness_mm=float(text) if text else None)
            elif self._committed_proposal.spec.rear_flat_cover_thickness_mm is not None:
                snapshot = api.edit_wire_pull_rear_flat_cover_source(committed, enabled=False)
            else:
                snapshot = committed
            proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
            result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
            return proposal, snapshot, result
        committed = self.controller.committed_snapshot()
        if self._preview is not None:
            # A stale plain preview does not become an edit source for a
            # committed composed project merely because its record is v1.
            api.read_wire_pull_ordinary_edit_proposal(committed)
        source_snapshot = self._preview[1] if self._preview is not None else committed
        pending = self._pending_part_fold_edit
        if pending is not None:
            part_key, axis, rows = pending
            source_snapshot = api.edit_wire_pull_part_fold_source(
                source_snapshot, part_key, axis, rows,
                opening_bounds=(bounds, right_bounds, left_bounds, head_bounds, tail_bounds),
            )
        base = api.read_wire_pull_ordinary_edit_proposal(source_snapshot)
        source_values = {
            name: float(self.fields[name].get()) for name in self._dirty_fields
        }
        spec = replace(base.spec, **source_values) if source_values else base.spec
        self._show_bounds(spec)
        def propose(current):
            rear, right, left, head, tail = current
            return api.propose_wire_pull_holes_with_openings(
                spec, replace(base.options, seal=seal), rear_bounds=rear, right_bounds=right,
                left_bounds=left, head_bounds=head, tail_bounds=tail,
                **{key: getattr(base, key) for key in ("manual", "overrides", "additions", "sizes")},
                removed=self._draft_removed,
            )

        proposal = propose(explicit)
        if defaults:
            # The same draft Fold and dimensions supply the default, not the
            # previous project or a rectangle inferred in this widget.
            seed = api.build_wire_pull_project_snapshot(spec, proposal)
            for index, identity in defaults:
                explicit[index] = api.project_wire_pull_default_opening_bounds(
                    seed, identity=identity,
                )
            proposal = propose(explicit)
        if proposal.conflicts:
            raise ValueError('WIRE_PULL_HOLE_CONFLICT: ' + '; '.join(proposal.conflicts))
        snapshot = api.build_wire_pull_project_snapshot(spec, proposal)
        result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
        return proposal, snapshot, result

    def _refresh_independent_controls(self, snapshot):
        standard = snapshot.get('wire_pull_standard', {})
        version = standard.get('version')
        can_remove = version in (14, 19, 22)
        formal_removal = version == 22
        ids = ((api.project_wire_pull_three_independent_covers_check(snapshot) if version == 19
                else api.project_wire_pull_left_independent_covers_check(snapshot)).opening_ids if version in (14, 19) else ())
        count = len(api.project_wire_pull_left_split_openings(snapshot)) if version == 1 else 0
        self._three_pair_rows = {}
        self._three_pair_receipt = None
        collect_pairs = version == 19 and len(ids) == 3
        can_reattach = version == 19 and len(ids) < 3
        can_add = (version == 1 and count in (2, 3)) or can_reattach
        self._independent_frame.configure(text=(
            '左側獨立三蓋' if formal_removal else
            '左側獨立三蓋 CHECK' if count == 3 or version in (19, 21) else '左側獨立雙蓋 CHECK'))
        self._independent_input_label.configure(text=(
            '請在組合體選取要撤除的蓋板外皮。' if formal_removal
            else '開口 ID,U0,V0,U1,V1,板厚；各列以分號分隔'))
        if formal_removal:
            self.independent_cover_remove_picker.pack_forget()
        else:
            self.independent_cover_remove_picker.pack(side='left', before=self.independent_cover_remove_button)
        self.independent_cover_preview_button.configure(
            text='預覽補裝單蓋 CHECK' if version == 19 else '預覽三蓋 CHECK' if count == 3 else '預覽雙蓋')
        if version == 21:
            self.independent_formal_confirm_button.pack(fill='x')
        else:
            self.independent_formal_confirm_button.pack_forget()
        if can_add or can_remove or version == 21:
            if not self._independent_frame.winfo_manager():
                self._independent_frame.pack(fill='x')
        else:
            self._independent_frame.pack_forget()
        self.independent_cover_remove_picker.configure(values=ids)
        self.independent_cover_remove_id.set('')
        self.independent_fixed_picker.configure(values=ids)
        for variable in (self.independent_fixed_id, self.independent_fixed_bounds,
                         self.independent_fixed_rotation):
            variable.set('')
        self._independent_fixed_frame.configure(text='三蓋普通配對孔 CHECK' if collect_pairs else '單蓋普通配對孔 CHECK')
        if collect_pairs:
            self.independent_fixed_collect_button.pack(side='left', before=self.independent_fixed_preview_button)
        else:
            self.independent_fixed_collect_button.pack_forget()
        self.independent_fixed_picker.configure(state='disabled' if collect_pairs else 'readonly')
        if version == 14 or collect_pairs:
            if not self._independent_fixed_frame.winfo_manager():
                self._independent_fixed_frame.pack(fill='x')
        else:
            self._independent_fixed_frame.pack_forget()
        self.independent_fixed_preview_button.state(('!disabled',) if version == 14 or collect_pairs else ('disabled',))
        self.independent_cover_preview_button.state(('!disabled',) if can_add else ('disabled',))
        self.independent_cover_entry.state(('!disabled',) if can_add else ('disabled',))
        self.independent_cover_remove_button.state(('!disabled',) if can_remove else ('disabled',))
        for button in (self.independent_cover_confirm_button, self.independent_cover_cancel_button):
            button.state(('disabled',))

    def _confirm_saved_opposed_seal(self):
        """The same seal button can confirm an unchanged, saved old check."""
        path, digest, snapshot, epoch = self._head_tail_check_source_state()
        row = snapshot['wire_pull_standard']['opposed_right_seal_check']
        expected_inputs = (True, 'default', (row['rail_offset_mm'], row['opposite_diagonal']))
        if self._left_seal_inputs() != expected_inputs:
            raise ValueError('封印孔輸入已變更；請重新預覽。')
        receipt = dict(path=path, source_sha256=digest, snapshot=snapshot, epoch=epoch,
                       committed_result=self.designer._phase6_committed_source_result)
        candidate = api.confirm_wire_pull_opposed_right_seal_manufacturing_source(
            snapshot, expected_snapshot=snapshot, identity=_RIGHT_FACE,
            manufacturing_confirmed=True,
        )
        proposal, result, dimensions = self._seal_candidate_view(candidate)
        if not self._head_tail_check_source_is_current(receipt):
            raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
        self.controller.confirm_designer(candidate)
        self.designer._phase6_input_snapshot.clear()
        self.designer._phase6_input_snapshot.update(deepcopy(candidate))
        self.designer._phase6_committed_source_result = result
        self.restore(candidate)
        self._display(proposal, result, confirmed=True, display_dimensions=dimensions)
        self.status.set('已確認右側封印；存檔後可輸出單一合圖 DXF。')
        return True

    def confirm_dual_fastener_manufacturing(self):
        """Request explicit consent for both saved bands, without changing the original file."""
        try:
            if self.designer._phase6_3d_display_mode != 'assembly':
                raise ValueError('請回到 3D 組合體確認雙蓋。')
            path, digest, snapshot, epoch = self._head_tail_check_source_state()
            if snapshot['wire_pull_standard']['version'] != 23:
                raise ValueError('需先儲存封頭／封尾雙蓋配對孔 CHECK。')
            receipt = dict(path=path, source_sha256=digest, snapshot=snapshot, epoch=epoch,
                           committed_result=self.designer._phase6_committed_source_result)
            if not messagebox.askyesno(
                    '確認雙蓋正式配對孔',
                    '確認目前已存的封頭及封尾配對孔。之後請另存專案，再由出圖按鈕輸出單一合圖 DXF。',
                    default='no', parent=getattr(self.host, 'root', None)):
                self.status.set('已取消正式確認；原 CHECK 專案與 DXF 未變。')
                return False
            if (self.designer._phase6_3d_display_mode != 'assembly'
                    or not self._head_tail_check_source_is_current(receipt)):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            candidate = api.confirm_wire_pull_dual_endcap_fastener_manufacturing_source(
                snapshot, expected_snapshot=snapshot, identities=(_HEAD_FACE, _TAIL_FACE),
                manufacturing_confirmed=True,
            )
            view = api.project_wire_pull_dual_endcap_fastener_workspace(candidate)
            proposal, result, _, dimensions = view
            if (self.designer._phase6_3d_display_mode != 'assembly'
                    or not self._head_tail_check_source_is_current(receipt)):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            self.controller.confirm_designer(candidate)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            self.restore(candidate, dual_fastener_view=view)
            self._display(proposal, result, confirmed=True, display_dimensions=dimensions)
            self.status.set('已確認雙蓋正式配對孔。請另存專案，再輸出單一合圖 DXF。')
            return True
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            self.status.set(multiple_cover_operation_error_text(exc, three=False))
            return False

    def confirm_three_independent_manufacturing(self):
        """Require separate operator consent on the current saved all-cover CHECK."""
        try:
            if self.designer._phase6_3d_display_mode != 'assembly':
                raise ValueError('請回到 3D 組合體確認三蓋。')
            path, digest, snapshot, epoch = self._head_tail_check_source_state()
            if snapshot['wire_pull_standard']['version'] != 21:
                raise ValueError('需先儲存三蓋配對孔 CHECK。')
            pending = dict(path=path, source_sha256=digest, snapshot=snapshot, epoch=epoch,
                           committed_result=self.designer._phase6_committed_source_result)
            if not self._head_tail_check_source_is_current(pending):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            if not messagebox.askyesno(
                    '確認三蓋正式配對孔',
                    '確認後會建立三片蓋的正式配對孔來源。請另存專案，再用原出圖按鈕輸出單一合圖 DXF。',
                    default='no', parent=getattr(self.host, 'root', None)):
                self.status.set('已取消正式確認；原 CHECK 專案與 DXF 未變。')
                return False
            if (self.designer._phase6_3d_display_mode != 'assembly'
                    or not self._head_tail_check_source_is_current(pending)):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            candidate = api.confirm_wire_pull_three_independent_cover_manufacturing_source(
                snapshot, expected_snapshot=snapshot, identity=_LEFT_FACE, manufacturing_confirmed=True)
            proposal, result, _ = api.project_wire_pull_three_independent_covers_workspace(candidate)
            if (self.designer._phase6_3d_display_mode != 'assembly'
                    or not self._head_tail_check_source_is_current(pending)):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            self.controller.confirm_designer(candidate)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            self.restore(candidate)
            self._display(proposal, result, confirmed=True)
            split_controls = getattr(self.designer, '_wire_pull_split_controls', None)
            if split_controls is not None:
                split_controls.restore(candidate)
            self.status.set('已確認三蓋正式配對孔。請另存專案，再輸出單一合圖 DXF。')
            return True
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            self.status.set(multiple_cover_operation_error_text(exc, three=True))
            return False

    def record_three_independent_pair_row(self):
        try:
            self._require_current_source()
            source = self.controller.committed_snapshot()
            if (source['wire_pull_standard']['version'] != 19 or self._preview is not None
                    or self._dirty or self.controller.has_draft
                    or self._assembly_face_mode.get() != 'cover'
                    or self.designer._phase6_3d_display_mode != 'assembly'):
                raise ValueError('請在已確認的組合體 3D 選取蓋板，並先完成其他預覽。')
            key, bounds, rotation = self._independent_pair_fields()
            if key != self._three_selected_cover:
                raise ValueError('請在 3D 點選實體蓋板外皮。')
            if self._three_pair_receipt is None:
                path, digest, snapshot, epoch = self._head_tail_check_source_state()
                self._three_pair_receipt = dict(path=path, source_sha256=digest, snapshot=snapshot, epoch=epoch,
                    committed_result=self.designer._phase6_committed_source_result)
            elif not self._head_tail_check_source_is_current(self._three_pair_receipt):
                self._three_pair_rows.clear()
                self._three_pair_receipt = None
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            self._three_pair_rows[key] = (key, bounds, rotation)
            self.status.set(f'已記錄 {key}（{len(self._three_pair_rows)}/3）；尚未寫入專案。')
            return True
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            self.status.set(multiple_cover_operation_error_text(exc, three=True))
            return False

    def _independent_pair_fields(self):
        key = self.independent_fixed_id.get().strip()
        fields = tuple(field.strip() for field in self.independent_fixed_bounds.get().split(','))
        rotation = self.independent_fixed_rotation.get()
        if not key or len(fields) != 4 or rotation not in ('0', '90'):
            raise ValueError('請選已裝開口 ID，輸入 U0,V0,U1,V1 與起始槽向 0/90°。')
        return key, tuple(float(field) for field in fields), int(rotation)

    def _independent_inputs(self, remove, fixed_pairs=False):
        if fixed_pairs:
            if self.controller.committed_snapshot()['wire_pull_standard']['version'] == 19:
                if len(self._three_pair_rows) != 3:
                    raise ValueError('請在 3D 逐一選取並記錄三個已裝蓋板。')
                key = self.independent_fixed_id.get()
                if key and self._three_pair_rows.get(key) != self._independent_pair_fields():
                    raise ValueError('孔位欄位已變更；請先按「記錄此蓋」。')
                return tuple(self._three_pair_rows[key] for key in sorted(self._three_pair_rows))
            return self._independent_pair_fields()
        if remove:
            if self.controller.committed_snapshot().get('wire_pull_standard', {}).get('version') in (19, 22):
                if getattr(self, '_three_selected_cover', None) is None:
                    raise ValueError('請先點選實體蓋板。')
                return self._three_selected_cover
            return self.independent_cover_remove_id.get()
        rows = tuple(tuple(field.strip() for field in row.split(','))
                     for row in self.independent_cover_placements.get().replace('；', ';').split(';'))
        reattach = self.controller.committed_snapshot().get('wire_pull_standard', {}).get('version') == 19
        if len(rows) not in ((1,) if reattach else (2, 3)) or any(len(row) != 6 for row in rows):
            raise ValueError('請輸入一列未安裝蓋板：開口 ID,U0,V0,U1,V1,板厚。' if reattach
                             else '請輸入兩或三列：開口 ID,U0,V0,U1,V1,板厚。')
        return tuple((row[0], tuple(float(x) for x in row[1:5]), float(row[5])) for row in rows)

    @staticmethod
    def _solve_independent_preview(source, inputs, remove, face, fixed_pairs=False):
        if fixed_pairs:
            if source['wire_pull_standard']['version'] == 19:
                candidate = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
                    source, expected_snapshot=source, identity=face, pair_rows=inputs)
            else:
                key, bounds, rotation = inputs
                candidate = api.confirm_wire_pull_left_independent_cover_fixed_pairs_check_source(
                    source, expected_snapshot=source, identity=face, opening_id=key,
                    corner_centers_uv=bounds, first_rotation_deg=rotation)
        elif remove:
            withdraw = (api.withdraw_wire_pull_three_independent_cover_check_source
                        if source['wire_pull_standard']['version'] == 19
                        else api.withdraw_wire_pull_left_independent_cover_check_source)
            candidate = withdraw(source, expected_snapshot=source, opening_id=inputs)
        else:
            confirm = (api.confirm_wire_pull_three_independent_covers_check_source
                       if source['wire_pull_standard']['version'] == 19 or len(inputs) == 3
                       else api.confirm_wire_pull_left_independent_covers_check_source)
            candidate = confirm(source, expected_snapshot=source, identity=face, placements=inputs)
        if candidate['wire_pull_standard']['version'] in (19, 21):
            proposal, result, _ = api.project_wire_pull_three_independent_covers_workspace(candidate)
        elif candidate['wire_pull_standard']['version'] == 14:
            proposal, result, _ = api.project_wire_pull_left_independent_covers_workspace(candidate)
        else:
            proposal, _ = api.restore_wire_pull_project_snapshot(candidate)
            result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=candidate))
        return candidate, proposal, result

    def preview_independent_covers(self, *, remove=False, fixed_pairs=False):
        formal_removal = False
        three_source = (self._independent_detached_pending is not None
                        or (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') in (19, 21, 22))
        try:
            if self._independent_detached_pending is not None:
                if not self._independent_detached_is_current():
                    self._cancel_independent_detached(announce=False)
                    raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
                raise ValueError('請先取消三片 CHECK，再重新預覽。')
            self._require_current_source()
            if (self._dirty or self.controller.has_draft or self._preview is not None
                    or self.designer._phase6_3d_display_mode != 'assembly'):
                raise ValueError('請到 3D 組合體並先確認或取消目前變更。')
            source = self.controller.committed_snapshot()
            version = source['wire_pull_standard']['version']
            three_source = three_source or version in (19, 21, 22)
            formal_removal = remove and not fixed_pairs and version == 22
            is_three_pairs = fixed_pairs and version == 19
            face = _LEFT_FACE if is_three_pairs else self._mesh_selected_face
            if not remove and (self._assembly_face_mode.get() != 'cover' or face != _LEFT_FACE):
                raise ValueError('請使用套蓋選面，在 3D 組合體選擇箱身左側。')
            if fixed_pairs and (remove or version not in (14, 19)):
                raise ValueError('請先確認獨立蓋板，再預覽所選蓋的普通配對孔。')
            inputs = self._independent_inputs(remove, fixed_pairs)
            if not remove and not fixed_pairs:
                count = (len(api.project_wire_pull_left_split_openings(source))
                         if source['wire_pull_standard']['version'] == 1 else 0)
                if count == 3 or len(inputs) == 3:
                    if count != 3 or len(inputs) != 3:
                        raise ValueError('三片 CHECK 必須對應已儲存的三個開口 ID。')
                    return self._preview_independent_detached(inputs, face)
            saved_receipt = None
            if is_three_pairs:
                saved_receipt = self._three_pair_receipt
                if not self._head_tail_check_source_is_current(saved_receipt):
                    self._three_pair_rows.clear()
                    self._three_pair_receipt = None
                    raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            elif (version == 19 and not remove) or formal_removal:
                path, digest, original, epoch = self._head_tail_check_source_state()
                saved_receipt = dict(path=path, source_sha256=digest, snapshot=original, epoch=epoch,
                                     committed_result=self.designer._phase6_committed_source_result)
            dimensions = None
            if formal_removal:
                check, dimensions = api.project_wire_pull_three_independent_cover_manufacturing_withdrawal(
                    source, expected_snapshot=source, opening_id=inputs, include_envelope=True)
                committed = saved_receipt['committed_result']
                candidate, proposal = source, self.proposal
                result = replace(committed, geometry=check.geometry,
                                 diagnostics=replace(committed.diagnostics, warnings=(check.warning_code,)))
            else:
                candidate, proposal, result = self._solve_independent_preview(source, inputs, remove, face, fixed_pairs)
            if saved_receipt is not None and not self._head_tail_check_source_is_current(saved_receipt):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            self._preview = (proposal, candidate, result)
            if saved_receipt is not None:
                saved_receipt['staged'] = self._preview
            self._display(proposal, result, keep_selected_opening=True, keep_selected_face=fixed_pairs,
                          display_dimensions=dimensions)
            self._independent_pending = (
                source, candidate, inputs, remove, face, self._mesh_selected_face, fixed_pairs, saved_receipt,
            )
            for button in (self.independent_cover_confirm_button, self.independent_cover_cancel_button):
                button.state(('!disabled',))
            self._check_banner.configure(text='獨立蓋板預覽：未確認，不可正式出圖。')
            self._check_banner.grid(row=2, column=0, columnspan=5, sticky='w')
            self.status.set('配對孔預覽，還沒寫入專案。' if fixed_pairs else '獨立蓋板預覽，還沒寫入專案。')
            return True
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            if three_source and not formal_removal and str(exc) in ('WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED', 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE'):
                self.status.set(three_cover_source_error_text(exc))
                return False
            self.status.set(withdrawal_error_text(exc) if formal_removal
                            else independent_cover_error_text(exc, three=three_source))
            return False

    def confirm_independent_covers(self):
        if self._independent_detached_pending is not None:
            try:
                pending = self._independent_detached_pending
                if not self._independent_detached_is_current():
                    raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
                inputs = self._independent_inputs(False)
                candidate = api.confirm_wire_pull_three_independent_covers_check_source(
                    pending['snapshot'], expected_snapshot=pending['snapshot'],
                    identity=pending['identity'], placements=inputs)
                proposal, result, _ = api.project_wire_pull_three_independent_covers_workspace(candidate)
                if (result.geometry.parts != pending['check'].geometry.parts
                        or result.geometry.joints != pending['check'].geometry.joints):
                    raise ValueError('WIRE_PULL_PROJECT_SOURCE_CHANGED')
                if not self._independent_detached_is_current():
                    raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
                self.controller.confirm_designer(candidate)
                self.designer._phase6_input_snapshot.clear()
                self.designer._phase6_input_snapshot.update(deepcopy(candidate))
                self.designer._phase6_committed_source_result = result
                self._clear_independent_detached()
                self.restore(candidate)
                self._display(proposal, result, confirmed=True)
                split_controls = getattr(self.designer, '_wire_pull_split_controls', None)
                if split_controls is not None:
                    split_controls.restore(candidate)
                self.status.set('已確認三蓋 CHECK；請先儲存專案。')
                return True
            except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
                if str(exc) in ('WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED', 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE'):
                    self.status.set(three_cover_source_error_text(exc))
                    return False
                self.status.set(independent_cover_error_text(exc, three=True))
                return False
        formal_removal = False
        three_source = (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') in (19, 21, 22)
        try:
            self._require_current_source()
            if self._independent_pending is None or self._dirty or self.controller.has_draft:
                raise ValueError('請先重新預覽獨立蓋板。')
            source, candidate, inputs, remove, face, selected, fixed_pairs, saved_receipt = self._independent_pending
            formal_removal = remove and not fixed_pairs and source['wire_pull_standard']['version'] == 22
            three_source = source['wire_pull_standard']['version'] in (19, 21, 22)
            if (saved_receipt is not None and not self._head_tail_check_source_is_current(
                    saved_receipt, staged=saved_receipt['staged'], staged_display=True)):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            if (self.controller.committed_snapshot() != source or self._independent_inputs(remove, fixed_pairs) != inputs
                    or self._mesh_selected_face != selected
                    or (fixed_pairs and source['wire_pull_standard']['version'] == 14 and selected != face)
                    or self.designer._phase6_3d_display_mode != 'assembly'
                    or (not remove and self._assembly_face_mode.get() != 'cover')):
                raise ValueError('專案、所選面或蓋板輸入已變更，請重新預覽。')
            dimensions = None
            if formal_removal:
                again = api.confirm_wire_pull_three_independent_cover_manufacturing_withdrawal(
                    source, expected_snapshot=source, opening_id=inputs, withdrawal_confirmed=True)
                proposal, result, _, dimensions = api.project_wire_pull_three_independent_covers_workspace(
                    again, include_envelope=True)
                staged_geometry = saved_receipt['staged'][2].geometry
                if (staged_geometry.parts != result.geometry.parts
                        or staged_geometry.joints != result.geometry.joints):
                    raise ValueError('WIRE_PULL_PROJECT_SOURCE_CHANGED')
            else:
                again, proposal, result = self._solve_independent_preview(source, inputs, remove, face, fixed_pairs)
                if again != candidate:
                    raise ValueError('WIRE_PULL_PROJECT_SOURCE_CHANGED')
            if (saved_receipt is not None and not self._head_tail_check_source_is_current(
                    saved_receipt, staged=saved_receipt['staged'], staged_display=True)):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            self.controller.confirm_designer(again)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(again))
            self.designer._phase6_committed_source_result = result
            self.restore(again)
            self._display(proposal, result, confirmed=True, display_dimensions=dimensions)
            split_controls = getattr(self.designer, '_wire_pull_split_controls', None)
            if split_controls is not None:
                split_controls.restore(again)
            message = ('已撤除所選蓋板，另外兩片及其配對孔保留。' if formal_removal
                       else '已確認配對孔 CHECK。' if fixed_pairs else '已確認獨立蓋板變更。')
            if again['wire_pull_standard']['version'] in (14, 19, 21):
                message += self._check_banner.cget('text')
            self.status.set(message + '請先儲存專案。')
            return True
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            if three_source and not formal_removal and str(exc) in ('WIRE_PULL_SAVED_SOURCE_CHANGED', 'WIRE_PULL_PROJECT_SOURCE_CHANGED', 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE'):
                self.status.set(three_cover_source_error_text(exc))
                return False
            self.status.set(withdrawal_error_text(exc) if formal_removal
                            else independent_cover_error_text(exc, three=three_source))
            return False

    def cancel_independent_covers(self):
        if self._independent_detached_pending is not None:
            return self._cancel_independent_detached()
        if self._independent_pending is None:
            return False
        try:
            self._require_current_source()
            result = self._committed_result
            self.designer._phase6_committed_source_result = result
            snapshot = self.controller.committed_snapshot()
            dimensions = None
            if snapshot['wire_pull_standard']['version'] == 22:
                _, _, _, dimensions = api.project_wire_pull_three_independent_covers_workspace(
                    snapshot, include_envelope=True)
            self.restore(snapshot)
            self._display(self.proposal, result, confirmed=True, display_dimensions=dimensions)
            self.status.set('已取消獨立蓋板預覽，原專案未變更。')
            return True
        except (ValueError, TypeError, KeyError) as exc:
            three_source = (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') in (19, 21, 22)
            self.status.set(independent_cover_error_text(exc, three=three_source))
            return False

    def _preview_independent_detached(self, inputs, face):
        """Present the saved-source Engine receipt without staging a v14 source."""
        try:
            path, digest, source, epoch = self._head_tail_check_source_state()
            committed = self.designer._phase6_committed_source_result
            check = api.resolve_wire_pull_left_independent_flat_covers_check(
                path, expected_source_sha256=digest, identity=face, placements=inputs)
            if (check.source_sha256 != digest
                    or check.warning_code != 'WIRE_PULL_LEFT_INDEPENDENT_COVERS_CHECK_ONLY'):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            # This tuple contains only the original committed source/result;
            # it reserves the existing unsaved-preview gate, never a candidate
            # snapshot or manufacturing authority for the detached covers.
            staged = (self.proposal, source, committed)
            pending = dict(path=path, source_sha256=digest, snapshot=source,
                           epoch=epoch, identity=face, committed_result=committed,
                           check=check, inputs=self.independent_cover_placements.get(), staged=staged,
                           confirm_was_disabled=self.confirm_button.instate(('disabled',)))
            if not self._head_tail_check_source_is_current(pending) or self._mesh_selected_face != face:
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            self._independent_detached_pending = pending
            self._preview = staged
            # A display-only wrapper; all actual geometry is the Engine receipt.
            result = replace(committed, geometry=check.geometry,
                             diagnostics=replace(committed.diagnostics, warnings=(check.warning_code,)))
            self._render_head_tail_flat_cover_candidate(
                result, self.designer._phase6_committed_source_dimensions, scope='三片 CHECK（原箱體尺寸）')
            if self.designer.final_scene_view.cutting_mesh_error:
                raise ValueError(self.designer.final_scene_view.cutting_mesh_error)
            original_keys = {part.part_key for part in committed.geometry.parts}
            keys = tuple(part.part_key for part in check.geometry.parts if part.part_key not in original_keys)
            self._independent_detached_picker.configure(values=keys)
            self._independent_detached_part.set(keys[0])
            self._independent_detached_view.pack(fill='x')
            self._draw_independent_detached_part()
            self.confirm_button.state(('disabled',))
            self.independent_cover_confirm_button.state(('!disabled',))
            self.independent_cover_cancel_button.state(('!disabled',))
            self._sync_assembly_cover_actions()
            self.status.set(three_cover_preview_text(check.warning_code))
            self._independent_detached_timer = self._independent_frame.after(250, self._watch_independent_detached)
            return True
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError, IndexError) as exc:
            self._cancel_independent_detached(announce=False)
            self.status.set(three_cover_preview_error_text(exc))
            return False

    def _draw_independent_detached_part(self):
        from gui_modules.drawing import render_drawing_scene
        from gui_modules.rendering.transforms import phase6_2d_material_viewport

        pending = self._independent_detached_pending
        if pending is None:
            return
        canvas = self._independent_detached_canvas
        render = pending['check'].geometry.part(self._independent_detached_part.get()).render_data
        canvas.delete('all')
        canvas.update_idletasks()
        transform, *_ = phase6_2d_material_viewport(
            render.material.bounds, max(1, canvas.winfo_width()), max(1, canvas.winfo_height()),
            top_gutter=27, right_gutter=12, bottom_gutter=12, left_gutter=12)
        render_drawing_scene(canvas, render.scene, transform)
        canvas.create_text(8, 5, anchor='nw', fill='#f5f5f7', text='CHECK｜mm｜非加工圖')

    def _independent_detached_is_current(self):
        pending = self._independent_detached_pending
        return (pending is not None
                and self._mesh_selected_face == pending['identity']
                and self._assembly_face_mode.get() == 'cover'
                and self.designer._phase6_3d_display_mode == 'assembly'
                and self.independent_cover_placements.get() == pending['inputs']
                and self._head_tail_check_source_is_current(pending, staged=pending['staged']))

    def _watch_independent_detached(self):
        self._independent_detached_timer = None
        if self._independent_detached_pending is None:
            return
        if not self._independent_detached_is_current():
            self._cancel_independent_detached(announce=False)
            self.status.set(three_cover_source_error_text(ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')))
        else:
            self._independent_detached_timer = self._independent_frame.after(250, self._watch_independent_detached)

    def _independent_detached_input_changed(self, *_args):
        if self._independent_detached_pending is not None:
            self._cancel_independent_detached(announce=False)
            self.status.set('蓋板輸入已變更；請重新預覽三片 CHECK。')

    def _clear_independent_detached(self):
        pending = self._independent_detached_pending
        self._independent_detached_pending = None
        if self._independent_detached_timer is not None:
            self._independent_frame.after_cancel(self._independent_detached_timer)
            self._independent_detached_timer = None
        if pending is not None:
            if self._preview is pending['staged']:
                self._preview = None
            self.confirm_button.state(('disabled',) if pending['confirm_was_disabled'] else ('!disabled',))
            self.independent_cover_cancel_button.state(('disabled',))
            self.independent_cover_confirm_button.state(('disabled',))
        self._independent_detached_canvas.delete('all')
        self._independent_detached_view.pack_forget()
        self._independent_detached_picker.configure(values=())
        self._independent_detached_part.set('')
        return pending is not None

    def _cancel_independent_detached(self, *, announce=True):
        if not self._clear_independent_detached():
            return False
        self.independent_cover_cancel_button.state(('disabled',))
        self.independent_cover_confirm_button.state(('disabled',))
        self._sync_assembly_cover_actions()
        import fold_designer_bridge as bridge
        bridge._phase6_render_committed_view(self.designer)
        if announce:
            self.status.set('已取消三片 CHECK；原專案及正式 DXF 未變。')
        return True

    def _sync_dimension_fields(self, spec):
        self._loading = True
        try:
            for name, var in self.fields.items():
                value = str(float(getattr(spec, name)))
                if var.get() != value:
                    var.set(value)
        finally:
            self._loading = False

    @staticmethod
    def _profile_rows(part, axis):
        result = []
        for segment in getattr(part, axis.lower() + '_profile'):
            if isinstance(segment, dict):
                row = deepcopy(segment)
                row['len'] = float(row['len'])
            else:
                row = {'len': float(segment.length)}
                if segment.angle is not None:
                    row['angle'] = float(segment.angle)
                if segment.core is not None:
                    row['core'] = segment.core
                if segment.phase6_key is not None:
                    row['phase6_key'] = segment.phase6_key
                if segment.formed_length is not None:
                    row['formed_length'] = float(segment.formed_length)
            result.append(row)
        return result

    def _sync_flat_cover_fold_buttons(self):
        source = self.controller.committed_snapshot() or {}
        version = source.get('wire_pull_standard', {}).get('version')
        if type(version) is not int or version not in (2, 3, 16, 20, *_SAVED_STRIP_PARENT_FOLD_VERSIONS):
            return
        key = self.designer.designer_workspace.active_part
        active = (self.designer._phase6_3d_display_mode == 'single'
                  and self._flat_cover_fold_available(key))
        pending = getattr(self, '_flat_cover_fold_edit', None) is not None
        # A rear overlay already has normal assembly cover operations on
        # these same buttons. Only take over while in the selected Fold view
        # or a Fold transaction is pending; preserve the original controls.
        if version in (2, 3) and not active and not pending:
            return
        for name in ('preview_button', 'confirm_button', 'cancel_button'):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.state(('!disabled',) if active or (name == 'cancel_button' and pending)
                             else ('disabled',))

    def _flat_cover_fold_available(self, key):
        source = self.controller.committed_snapshot() or {}
        version = source.get('wire_pull_standard', {}).get('version')
        return (type(version) is int and version in (2, 3, 16, 20, *_SAVED_STRIP_PARENT_FOLD_VERSIONS)
                and (version not in _SAVED_STRIP_PARENT_FOLD_VERSIONS or not any(getattr(self, name, None) is not None
                                             for name in ('_strip_pending', '_right_strip_pending')))
                and self._assembly_face_mode.get() == 'opening'
                and key in ('box_body', 'head', 'tail', 'lid')
                and not any(getattr(self, name, None) is not None for name in (
                    '_head_tail_check_pending', '_head_tail_fastener_band_pending',
                    '_head_fastener_manufacturing_pending',
                )))

    def _v16_opening_inputs(self):
        # Snapshot only operator controls, not a manufacturing calculation.
        return tuple((enabled.get(), tuple(var.get() for var in fields.values()))
                     for enabled, fields in (
                         (self.rear_opening_enabled, self.rear_opening_fields),
                         (self.right_opening_enabled, self.right_opening_fields),
                         (self.left_opening_enabled, self.left_opening_fields),
                         (self.head_opening_enabled, self.head_opening_fields),
                         (self.tail_opening_enabled, self.tail_opening_fields),
                     ))

    def _mixed_fold_operator_inputs(self):
        # Raw GUI controls only; the saved physical owner is revalidated by Engine.
        return tuple(var.get() for var in (
            self.strip_axis, *self.strip_fields.values(), self.mixed_strip_seam_v,
            self.mixed_strip_rows, self.mixed_strip_priority, self.seam_edit_axis,
            self.seam_edit_value, self.l_side, self.l_seat, self.l_leg,
            self.strip_profile, *self.strip_profile_fields.values(),
            *(var for fields in self.strip_screw_fields for var in fields.values()),
        ))

    def _flat_cover_fold_current(self, pending, *, allow_dirty=False):
        rear_input = pending.get('rear_cover_inputs')
        cover_unchanged = (
            (rear_input[0] is True
             and (self.cover_enabled.get(), self.cover_thickness.get()) == rear_input)
            if rear_input is not None else not self.cover_enabled.get()
        )
        return (
            self._flat_cover_fold_available(pending['part_key'])
            and self.designer.designer_workspace.active_part == pending['part_key']
            and cover_unchanged
            and not (self.left_cover_enabled.get() or self.right_cover_enabled.get())
            and self.front_seal_enabled.get() == self._committed_proposal.options.seal
            and self._draft_removed == tuple(self._committed_proposal.removed)
            and self._v16_opening_inputs() == pending['opening_inputs']
            and ('mixed_inputs' not in pending or
                 self._mixed_fold_operator_inputs() == pending['mixed_inputs'])
            and self._head_tail_check_source_is_current(
                pending, staged=pending.get('preview'),
                staged_display=pending.get('preview') is not None,
                allow_fold_dirty=allow_dirty,
            )
        )

    @staticmethod
    def _checked_fold_source_changed(pending):
        version = pending['snapshot']['wire_pull_standard']['version']
        if version == 3:
            return ValueError('WIRE_PULL_REAR_FIXED_HOLES_SOURCE_CHANGED')
        if version == 2:
            return ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')
        if version == 11:
            return ValueError('WIRE_PULL_SHARED_STRIP_PROJECT_SOURCE_CHANGED')
        if version == 40:
            return ValueError('WIRE_PULL_SHARED_OPENING_STRIP_PROFILE_SOURCE_CHANGED')
        return ValueError('WIRE_PULL_MIXED_U_STRIP_PROJECT_SOURCE_CHANGED'
                          if 'mixed_inputs' in pending else 'WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED')

    def _stage_flat_cover_fold_inputs(self, key, axis, controls):
        if self._loading:
            return
        try:
            pending = getattr(self, '_flat_cover_fold_edit', None)
            if pending is None:
                path, digest, snapshot, epoch = self._head_tail_check_source_state()
                pending = {
                    'path': path, 'source_sha256': digest, 'snapshot': snapshot,
                    'epoch': epoch, 'committed_result': self._committed_result,
                    'part_key': key, 'axis': str(axis),
                    'opening_inputs': self._v16_opening_inputs(),
                }
                if snapshot['wire_pull_standard']['version'] in (2, 3):
                    pending['rear_cover_inputs'] = (self.cover_enabled.get(), self.cover_thickness.get())
                if snapshot['wire_pull_standard']['version'] in _SAVED_STRIP_PARENT_FOLD_VERSIONS:
                    pending['mixed_inputs'] = self._mixed_fold_operator_inputs()
            if (pending['part_key'] != key or pending['axis'] != str(axis)
                    or not self._flat_cover_fold_current(pending, allow_dirty=True)):
                raise self._checked_fold_source_changed(pending)
            rows = tuple({field: ctrl[field].get() for field in ('len', 'angle') if field in ctrl}
                         for ctrl in controls)
            if (pending.get('rows') == rows and self._preview is not None
                    and self._pending_part_fold_edit is None):
                return
            pending['rows'] = rows
            self._flat_cover_fold_edit = pending
            self._pending_part_fold_edit = (key, str(axis), rows)
            self._dirty = True
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.status.set(part_fold_error_text(exc))

    def _flat_cover_fold_candidate(self, pending):
        candidate = api.edit_wire_pull_part_fold_source(
            pending['snapshot'], pending['part_key'], pending['axis'], pending['rows'],
            opening_bounds=self._source_opening_bounds,
        )
        proposal, result, dimensions = self._checked_parent_fold_projection(candidate)
        return proposal, candidate, result, dimensions

    def _checked_parent_fold_projection(self, snapshot):
        version = snapshot['wire_pull_standard']['version']
        if version in (11, 40):
            proposal, result, _ = api.project_wire_pull_left_shared_opening_strip_workspace(snapshot)
            dimensions = None
        elif version == 25:
            proposal, result, _, dimensions = api.project_wire_pull_left_mixed_u_strip_workspace(snapshot)
        elif version == 30:
            proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_l_primary_workspace(snapshot)
        elif version == 32:
            proposal, result, _, dimensions, _ = api.project_wire_pull_left_mixed_flat_primary_workspace(snapshot)
        else:
            proposal, _, dimensions = self._head_tail_cover_view_source(snapshot)
            result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
        return proposal, result, dimensions

    def _preview_flat_cover_fold(self):
        pending = self._flat_cover_fold_edit
        try:
            if not self._flat_cover_fold_current(pending, allow_dirty=True):
                raise self._checked_fold_source_changed(pending)
            proposal, candidate, result, dimensions = self._flat_cover_fold_candidate(pending)
            if not self._flat_cover_fold_current(pending, allow_dirty=True):
                raise self._checked_fold_source_changed(pending)
            if candidate == pending['snapshot']:
                self._cancel_flat_cover_fold()
                return True
            self._preview = (proposal, candidate, result)
            pending['preview'] = self._preview
            pending['dimensions'] = dimensions
            self._pending_part_fold_edit = None
            self._dirty = False
            self._sync_dimension_fields(proposal.spec)
            self.designer._phase6_3d_display_mode = 'single'
            self._display(proposal, result, render=False, display_dimensions=dimensions,
                          keep_selected_face=True)
            self._bind_active_part_profiles(pending['part_key'], result)
            self._refresh_fixed_group_list(proposal, snapshot=candidate)
            self._sync_assembly_cover_actions()
            self.status.set('Engine 預覽原板尺寸；尚未確認，正式出圖仍須保存來源驗證。'
                            if candidate['wire_pull_standard']['version'] in (3, 11) else
                            'Engine 預覽原板尺寸；組合件仍僅供檢查，尚未確認。')
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError) as exc:
            self.status.set(part_fold_error_text(exc))
            return False

    def _confirm_flat_cover_fold(self):
        pending = self._flat_cover_fold_edit
        try:
            if (self._preview is None or self._pending_part_fold_edit is not None
                    or not self._flat_cover_fold_current(pending)):
                raise self._checked_fold_source_changed(pending)
            proposal, candidate, result, dimensions = self._flat_cover_fold_candidate(pending)
            if (candidate != self._preview[1] or result.geometry != self._preview[2].geometry
                    or dimensions != pending['dimensions'] or not self._flat_cover_fold_current(pending)):
                raise self._checked_fold_source_changed(pending)
            self.controller.confirm_designer(candidate)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self._source_snapshot = deepcopy(candidate)
            self._source_epoch = self.controller.project_load_epoch
            self._draft_removed = tuple(proposal.removed)
            self._committed_proposal, self._committed_result = proposal, result
            self.designer._phase6_committed_source_result = result
            self._flat_cover_fold_edit = self._preview = None
            self.restore(candidate)
            self.designer._phase6_3d_display_mode = 'single'
            self._display(proposal, result, confirmed=True, render=False,
                          display_dimensions=dimensions)
            self._bind_active_part_profiles(pending['part_key'], result)
            self.status.set('已確認原板尺寸；請存檔。正式出圖仍須通過 Engine 來源驗證。'
                            if candidate['wire_pull_standard']['version'] in (3, 11) else
                            '已確認原板尺寸；請存檔。組合件仍僅供檢查。')
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError) as exc:
            self.status.set(part_fold_error_text(exc))
            return False

    def _cancel_flat_cover_fold(self):
        key = self._flat_cover_fold_edit['part_key']
        snapshot = self.controller.committed_snapshot()
        self._flat_cover_fold_edit = self._preview = self._pending_part_fold_edit = None
        self._dirty = False
        self._dirty_fields.clear()
        proposal, result, dimensions = self._checked_parent_fold_projection(snapshot)
        self.designer._phase6_committed_source_result = result
        self.restore(snapshot)
        self.designer._phase6_3d_display_mode = 'single'
        self._display(proposal, result, confirmed=True, render=False,
                      display_dimensions=dimensions)
        self._bind_active_part_profiles(key, result)
        self.status.set('已取消原板尺寸變更；專案來源未變。')
        return True

    def stage_part_fold_inputs(self, axis, controls):
        if self._independent_detached_pending is not None:
            self._cancel_independent_detached(announce=False)
        if self._independent_pending is not None or (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') == 14:
            self.status.set('需先撤除獨立蓋板，再編輯原板件。')
            return
        version = (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version')
        if (self._right_strip_pending is not None or self._strip_pending is not None
                or (version in (11, 25, 30, 31, 32, 33, 40)
                    and (version not in _SAVED_STRIP_PARENT_FOLD_VERSIONS or not self._flat_cover_fold_available(
                        str(self.designer.designer_workspace.active_part or ''))))):
            self.status.set('需先撤除已儲存的固定條，再編輯原板件。')
            return
        if self._corner_preview_active or (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') in (10, 36):
            self.status.set('請先取消預覽或還原原截角。')
            return
        if (self.controller.committed_snapshot() or {}).get('wire_pull_standard', {}).get('version') in (8, 34, 35):
            self.status.set('折邊蓋 CHECK 僅供檢視；請先使用撤蓋交易。')
            return
        key = str(self.designer.designer_workspace.active_part or '')
        if self._flat_cover_fold_available(key):
            return self._stage_flat_cover_fold_inputs(key, axis, controls)
        if self._cover_transaction():
            self.status.set(part_fold_error_text(ValueError('WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED')))
            return
        rows = []
        for control in controls:
            row = {'len': control['len'].get()}
            if 'angle' in control:
                row['angle'] = control['angle'].get()
            rows.append(row)
        self._pending_part_fold_edit = (key, str(axis), tuple(rows))
        self._dirty = True

    def _bind_active_part_profiles(self, key, result=None):
        # Mounting legacy settings can seed W/H/D/T entries. This is a view
        # update, not an operator edit: retain the current face and draft.
        was_loading = self._loading
        self._loading = True
        try:
            return self._project_active_part_profiles(key, result)
        finally:
            self._loading = was_loading

    def _project_active_part_profiles(self, key, result):
        snapshot = self.controller.committed_snapshot() or {}
        check = snapshot.get('wire_pull_standard', {})
        check_part = (check.get('folded_cover_check', {}).get('joint', {}).get('subject_part')
                      if check.get('version') in (8, 34, 35) else None)
        result = result or (self._preview[2] if self._preview is not None
                            else self.designer._phase6_committed_source_result)
        geometry = getattr(result, 'geometry', None)
        if geometry is None:
            return False
        strip_version = check.get('version')
        if self._strip_pending is not None and self._preview is not None:
            strip_version = self._preview[1].get('wire_pull_standard', {}).get('version')
        right_key = ((self._right_strip_pending is not None and result is self._right_strip_pending[0]
                      and key in self._right_strip_pending[1])
                     or (strip_version == 37 and key in {
                         'right_shared_opening_cover_a', 'right_shared_opening_cover_b', 'right_shared_opening_u_strip'}))
        if key not in ('box_body','head','tail','lid') and key != check_part and not right_key and (
                strip_version not in (11, 25, 30, 31, 32, 33, 40) or key not in {p.part_key for p in geometry.parts}):
            return False
        import fold_designer_bridge as bridge

        app = self.designer
        workspace = app.designer_workspace
        part = geometry.part(key)
        profiles = {axis: self._profile_rows(part, axis) for axis in ('X', 'Y')}
        if not any(profiles.values()):
            return False
        app.state.profiles['X'] = bridge.clone_profile(profiles['X'])
        app.state.profiles['Y'] = bridge.clone_profile(profiles['Y'])
        tabs = [axis for axis in ('X', 'Y') if profiles[axis]]
        app.state.phase6_fold_ui_profiles = None
        app.state.phase6_fold_ui_vault_key = None
        app.state.phase6_fold_ui_tabs = tabs
        app.state.struct_mode = 'standard'
        app.state.active_bend = tabs[0]
        app.state.enable_y = bool(profiles['Y'])
        app.state.phase6_thickness = float(app._phase6_committed_source_dimensions[3])
        if app.v_ey.get() != app.state.enable_y:
            app.v_ey.set(app.state.enable_y)
        if app.v_mode.get() != 'standard':
            app.v_mode.set('standard')
        app.bend_ui.activate_standard_part_controls(app.v_mode)
        app.bend_ui.set_wire_pull_part_mode(True)
        app._phase6_3d_display_mode = 'single'
        navigation = bridge._phase6_workspace_navigation(app)
        navigation.set_active_part(key)
        navigation.set_selected_part(key)
        bridge._phase6_select_corner_data_part(app, key, refresh_view=False)
        dimension_values = {name: var.get() for name, var in self.fields.items()}
        bridge._phase6_hide_corner_data_canvas(app)
        bridge._phase6_mount_shared_content(app, 'single')
        bridge._navigation_view_project_active_part_selector(
            app, key=key, label=bridge._phase6_part_label(key), removable=False,
            refresh_part_button_states=getattr(app, '_refresh_part_button_states', None),
        )
        bridge._navigation_view_finalize_single_part_layout(
            app, settings_context=key,
            render_settings_context=lambda context: bridge._phase6_render_settings_context(app, context),
            pack_right_panel=lambda widget: bridge._phase6_pack_right_panel_above_canvas(app, widget),
            render_active_drawing_edge_controls=lambda: bridge._phase6_render_active_drawing_edge_controls(app),
            tk_both=bridge.original.tk.BOTH,
        )
        # The legacy Settings renderer can seed its parked cabinet defaults
        # while arranging the shared single-part area. Keep the P1 W/H/D/T
        # fields on the current Engine source instead of accepting that seed.
        for name, value in dimension_values.items():
            if self.fields[name].get() != value:
                self.fields[name].set(value)
        self._refresh_head_corner_controls()
        self._refresh_tail_corner_controls()
        bridge._phase6_render_committed_view(app)
        return True

    def activate_part(self, key):
        pending = getattr(self, '_flat_cover_fold_edit', None)
        if pending is not None and key != pending['part_key']:
            self._bind_active_part_profiles(pending['part_key'])
            self.status.set('請先確認或取消目前原板尺寸預覽，再切換板件。')
            return True
        if self._flat_cover_fold_available(key):
            previous_face = getattr(self, "_mesh_selected_face", None)
            if self.designer._phase6_3d_display_mode == 'assembly':
                self._cancel_face()
            bound = self._bind_active_part_profiles(key)
            snapshot = self.controller.committed_snapshot() or {}
            if bound and snapshot.get('wire_pull_standard', {}).get('version') == 3:
                # The original-part Fold view must retain the same physical
                # manual-hole selection contract as the assembly navigator.
                # The covered rear face is not the original body owner.
                geometry = self._committed_result.geometry
                eligible = tuple(face for face in self._identities
                                 if api.wire_pull_saved_rear_manual_editor_part(
                                     snapshot, geometry, face) == key)
                self._select(previous_face if previous_face in eligible else
                             (eligible[0] if eligible else None))
            self._sync_flat_cover_fold_buttons()
            return bound
        if self._cover_transaction():
            import fold_designer_bridge as bridge
            bridge._phase6_show_assembly(self.designer)
            snapshot = self.controller.committed_snapshot() or {}
            if snapshot.get("wire_pull_standard", {}).get("version") == 3:
                # The rear face is now occupied by the cover. A menu choice
                # of the original body must select its actual visible plate.
                geometry = self._committed_result.geometry
                identity = next((face for face in self._identities
                                 if api.wire_pull_selectable_face_render_part(geometry, face) == key), None)
            else:
                identity = next((face for face in self._identities if face[0] == key), None)
            cover_faces={'rear_flat_cover':_REAR_FACE,'left_flat_cover':_LEFT_FACE,'right_flat_cover':_RIGHT_FACE}
            self._select(cover_faces.get(key,identity))
            return True
        if self.designer._phase6_3d_display_mode == 'assembly':
            self._cancel_face()
        self._pending_part_fold_edit = None
        bound = self._bind_active_part_profiles(key)
        self._sync_flat_cover_fold_buttons()
        return bound

    def _display(self, proposal, result, *, confirmed=False, render=True,
                 keep_selected_opening=False, keep_selected_face=False, display_dimensions=None):
        import fold_designer_bridge as bridge
        self.proposal = proposal
        spec = proposal.spec
        self.designer._phase6_committed_source_result = result
        committed = self.controller.committed_snapshot() or {}
        if display_dimensions is not None:
            dimensions = display_dimensions
        elif committed.get('wire_pull_standard', {}).get('version') in (16, 17, 20):
            _, check = api.project_wire_pull_head_tail_flat_cover_source(committed)
            dimensions = (*check.preview_envelope_dimensions, spec.thickness)
        else:
            dimensions = (spec.width, spec.height, spec.depth, spec.thickness)
        self.designer._phase6_committed_source_dimensions = dimensions
        installed = (spec.rear_flat_cover_thickness_mm is not None
                     or spec.left_flat_cover_thickness_mm is not None
                     or spec.right_flat_cover_thickness_mm is not None)
        if installed:
            bounds = self._source_opening_bounds
        else:
            bounds = tuple(read(proposal) for read in (
                api.wire_pull_rear_opening_bounds, api.wire_pull_right_opening_bounds,
                api.wire_pull_left_opening_bounds, api.wire_pull_head_opening_bounds,
                api.wire_pull_tail_opening_bounds))
        self._displayed_opening_bounds = bounds
        opening_faces = tuple(face for face, value in zip(
            (_LEFT_FACE, _RIGHT_FACE, _REAR_FACE, _HEAD_FACE, _TAIL_FACE),
            (bounds[2], bounds[1], bounds[0], bounds[3], bounds[4])) if value is not None)
        workspace = self.designer.designer_workspace
        keys = tuple(part.part_key for part in result.geometry.parts)
        if set(workspace.available_parts) != set(keys):
            workspace.replace_available_parts(keys)
            if workspace.active_part not in keys:
                workspace.active_part = None
            self.designer._refresh_part_buttons()
            self.designer._phase6_3d_display_mode = 'assembly'
            render = True
        # During an edit keep the active opening, rather than jumping to an
        # older opening on another face. Restore and removal retain the fallback.
        requested = self._mesh_selected_face or self._edited_opening_face
        selected = (
            requested
            if ((keep_selected_opening and requested in opening_faces)
                or (keep_selected_face and requested in api.wire_pull_selectable_face_ids(result.geometry)))
            else next(iter(opening_faces), None)
        )
        self._mesh_selected_face = selected
        self._confirmed_face = selected if confirmed else None
        self._select(selected)
        if render:
            if getattr(self.designer, '_phase6_3d_display_mode', 'assembly') == 'single':
                bridge._phase6_render_committed_view(self.designer)
            else:
                bridge._phase6_show_assembly(self.designer)

    def _invalidate_fold_width_preview(self):
        pending = self._fold_width_pending
        if pending is None:
            return
        self._fold_width_pending = None
        if self._preview is None or self._preview[1] != pending[2]:
            return
        self._preview = None
        # Only restore the view we own. A switched project must not receive any
        # state from the old controls, even when its dimensions happen to match.
        if (self.host.fold_designer_app is self.designer
                and getattr(self.designer, '_wire_pull_source_controls', None) is self
                and self.controller.project_load_epoch == self._source_epoch
                and not self.controller.has_draft
                and self.controller.committed_snapshot() == self._source_snapshot
                and getattr(self.designer, '_phase6_input_snapshot', None) == self._source_snapshot):
            self.cancel()

    def _fold_width_source(self, expected=None):
        from hashlib import sha256
        from pathlib import Path
        from phase6_project_file import read_project

        try:
            self._require_current_source()
            source = self.controller.committed_snapshot()
            if source.get('wire_pull_standard', {}).get('version') != 8 or self.controller.has_draft:
                raise ValueError('目前不能編輯箱寬。')
            if not self.controller.project_path:
                raise ValueError('請先存檔，再變更箱寬。')
            path = Path(self.controller.project_path).absolute()
            raw = path.read_bytes()
            if read_project(path)['snapshot'] != source or path.read_bytes() != raw:
                raise ValueError('專案來源已變更，請重新開啟專案，再變更箱寬。')
            origin = path, sha256(raw).hexdigest(), self.controller.project_load_epoch, source
            if expected is not None and origin != expected:
                raise ValueError('專案來源已變更，請重新開啟專案，再變更箱寬。')
            return origin
        except (OSError, ValueError, TypeError, OverflowError, KeyError):
            self._invalidate_fold_width_preview()
            raise

    def _preview_fold_width(self):
        try:
            if (self._dirty_fields - {'width'} or self._pending_part_fold_edit is not None
                    or self._fold_check_pending is not None or self._folded_pair_pending is not None
                    or self._left_pair_pending is not None
                    or (self._preview is not None and self._fold_width_pending is None)):
                raise ValueError('請先取消其他設定變更，再編輯箱寬。')
            origin = self._fold_width_source()
            width = float(self.fields['width'].get())
            candidate = api.resize_wire_pull_folded_cover_check_width(origin[3], width=width)
            proposal, result = self._fold_preview_result(candidate)
            self._fold_width_source(origin)
            self._fold_width_pending = (origin, width, candidate)
            self._preview = (proposal, candidate, result)
            self._display(proposal, result)
            self.status.set('箱寬預覽，尚未確認。折邊蓋仍僅供檢查。')
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError) as exc:
            self.status.set(folded_cover_width_error_text(exc))
            return False

    def _confirm_fold_width(self):
        try:
            if self._fold_width_pending is None:
                raise ValueError('請先預覽箱寬。')
            origin, width, candidate = self._fold_width_pending
            if self._preview is None or self._preview[1] != candidate:
                raise ValueError('箱寬預覽已變更，請重新預覽。')
            self._fold_width_source(origin)
            if float(self.fields['width'].get()) != width or self._dirty_fields - {'width'}:
                raise ValueError('箱寬設定已變更，請重新預覽。')
            again = api.resize_wire_pull_folded_cover_check_width(origin[3], width=width)
            proposal, result = self._fold_preview_result(again)
            if again != candidate:
                self._invalidate_fold_width_preview()
                raise ValueError('專案來源已變更，請重新開啟專案，再變更箱寬。')
            self._fold_width_source(origin)
            self.controller.confirm_designer(again)
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(again))
            self.restore(again)
            self._display(proposal, result, confirmed=True)
            self.status.set('已確認箱寬。折邊蓋仍僅供檢查，不能正式出圖。')
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError) as exc:
            self.status.set(folded_cover_width_error_text(exc, confirm=True))
            return False

    def preview(self):
        if getattr(self, '_flat_cover_fold_edit', None) is not None:
            return self._preview_flat_cover_fold()
        if self._right_strip_pending is not None:
            self.status.set('請先取消右側 CHECK 預覽。')
            return False
        if (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') == 8:
            return self._preview_fold_width()
        if self._folded_pair_pending is not None:
            self.status.set('請先取消左折蓋配對孔檢視。')
            return False
        if self._independent_detached_pending is not None:
            self.status.set('請先取消三片 CHECK。')
            return False
        fold_edit_active = self._pending_part_fold_edit is not None
        try:
            if (self._assembly_face_mode.get() == 'cover'
                    and self._mesh_selected_face in (_HEAD_FACE, _TAIL_FACE)):
                raise ValueError('請使用組合體 3D「預覽所選面蓋板」執行封頭／封尾 CHECK。')
            if self._independent_pending is not None or (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') == 14:
                raise ValueError('請先取消獨立蓋板預覽或撤除蓋板。')
            if self._strip_pending is not None:
                raise ValueError('請先確認或取消固定條預覽。')
            if (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') in (11, 25, 30, 31, 32, 33, 40):
                raise ValueError('需先撤除已儲存的固定條，再編輯原板件。')
            if (self._corner_preview_active
                    or (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') in (10, 36)):
                raise ValueError('請先取消預覽或還原原截角。')
            if self._left_pair_pending is not None:
                raise ValueError('請先確認或取消配對預覽。')
            cover_transaction = self._cover_transaction()
            candidate = self._candidate()
            self._preview = candidate
            self._pending_part_fold_edit = None
            self._dirty_fields.clear()
            self._dirty = False
            self._sync_dimension_fields(candidate[0].spec)
            single_part = (self.designer._phase6_3d_display_mode == 'single'
                           and not self._cover_transaction())
            if not single_part:
                self.designer._phase6_3d_display_mode = 'assembly'
            self._display(candidate[0], candidate[2], render=not single_part,
                          keep_selected_opening=True)
            self._refresh_fixed_group_list(candidate[0], snapshot=candidate[1])
            if cover_transaction:
                self._lock_raw_controls()
            key = self.designer.designer_workspace.active_part
            if single_part and key:
                self._bind_active_part_profiles(key, candidate[2])
            self.status.set('Engine 預覽；未確認，不寫入專案。')
            return True
        except (ValueError, TypeError, OverflowError) as exc:
            if (str(exc) == 'WIRE_PULL_ORDINARY_EDIT_SOURCE_REQUIRED'
                    or (fold_edit_active and str(exc) != 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE')):
                self.status.set(part_fold_error_text(exc))
                return False
            if str(exc) == 'WIRE_PULL_REAR_COVER_PROJECT_SOURCE_REQUIRED':
                self.status.set(rear_cover_transaction_error_text(exc))
                return False
            self.status.set(
                fixed_group_error_text(exc)
                if str(exc) == 'WIRE_PULL_FIXED_GROUP_SOURCE_STALE' else ordinary_source_error_text(exc)
            )
            return False

    def preview_part_fold_inputs(self):
        if self._pending_part_fold_edit is None:
            import fold_designer_bridge as bridge
            return bridge._phase6_render_committed_view(self.designer)
        return self.preview()

    def confirm(self):
        if getattr(self, '_flat_cover_fold_edit', None) is not None:
            return self._confirm_flat_cover_fold()
        if self._right_strip_pending is not None:
            self.status.set('右側 CHECK 僅供預覽，不能確認。')
            return False
        if (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') == 8:
            return self._confirm_fold_width()
        if self._independent_detached_pending is not None:
            return self.confirm_independent_covers()
        if self._independent_pending is not None:
            return self.confirm_independent_covers()
        if (self._head_tail_check_pending is not None
                or ((self.controller.committed_snapshot() or {}).get('wire_pull_standard', {}).get('version') in (16, 20)
                    and self._assembly_face_mode.get() == 'cover')
                or (self._assembly_face_mode.get() == 'cover'
                    and self._mesh_selected_face in (_HEAD_FACE, _TAIL_FACE))):
            return self._confirm_head_tail_flat_cover_project()
        if self._strip_pending is not None:
            self.status.set('請使用固定條的確認按鈕。')
            return False
        if self._corner_preview_active:
            self.status.set('截角 CHECK 不能確認；請先取消預覽。')
            return False
        if self._fixed_pair_check is not None and self._selected_fixed_group_rows():
            return self._confirm_fixed_pair_selection()
        cover_transaction = self._cover_transaction()
        if not self.preview():
            return False
        proposal, snapshot, result = self._preview
        self.controller.confirm_designer(snapshot)
        self._source_snapshot = deepcopy(snapshot)
        self._source_epoch = self.controller.project_load_epoch
        self._draft_removed = tuple(proposal.removed)
        self.designer._phase6_input_snapshot.clear()
        self.designer._phase6_input_snapshot.update(deepcopy(snapshot))
        self._committed_proposal, self._committed_result = proposal, result
        self._preview = None
        self._side_anchor_pending = None
        self._pending_part_fold_edit = None
        self._dirty_fields.clear()
        self._dirty = False
        self._confirmed_face = self._mesh_selected_face
        if cover_transaction:
            self.restore(snapshot)
            self._display(proposal, result, confirmed=True)
        else:
            self._source_opening_bounds = self._displayed_opening_bounds
        key = self.designer.designer_workspace.active_part
        if key and self.designer._phase6_3d_display_mode == 'single':
            self._bind_active_part_profiles(key, result)
        self.status.set('已確認設定。')
        return True

    def _confirm_fixed_pair_selection(self):
        try:
            self._require_current_source()
        except ValueError as exc:
            self.status.set(fixed_group_error_text(exc))
            return False
        committed = self.controller.committed_snapshot()
        if (self._dirty or self._dirty_fields or self._pending_part_fold_edit is not None
                or (self._preview is not None and self._preview[1] != committed)):
            self.status.set(fixed_group_error_text('WIRE_PULL_REAR_FIXED_GROUP_SOURCE_CHANGED'))
            return False
        if self.controller.has_draft:
            self.status.set(fixed_group_error_text('WIRE_PULL_REAR_FIXED_GROUP_DRAFT_ACTIVE'))
            return False
        selected_group_ids = tuple(group for group, _state in self._selected_fixed_group_rows())
        try:
            self.controller.begin_designer(self.controller.committed_snapshot)
        except (TypeError, ValueError, RuntimeError) as exc:
            self.status.set(fixed_group_error_text(exc))
            return False
        try:
            confirmed = self.controller.confirm_wire_pull_rear_fixed_holes(
                identity=self._confirmed_face,
                selected_group_ids=selected_group_ids,
            )
        except (TypeError, ValueError, OverflowError) as exc:
            self.controller.cancel_designer()
            self.status.set(fixed_group_error_text(exc))
            return False

        result = api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=confirmed),
        )
        self.designer._phase6_committed_source_result = result
        self.designer._phase6_input_snapshot.clear()
        self.designer._phase6_input_snapshot.update(deepcopy(confirmed))
        self._preview = None
        self._pending_part_fold_edit = None
        self._dirty_fields.clear()
        self._dirty = False
        self.restore(confirmed)
        self._display(self.proposal, result, confirmed=True)
        self._confirmed_face = None
        self.status.set('已確認後蓋配對孔；請存檔後使用正式 DXF 出圖。')
        return True

    def open_manual_holes(self):
        """Open the ordinary detached editor on the current navigator selection."""
        from gui_modules.application.physical_part_hole_editor import _present_physical_sheet_editor
        from phase6_part_navigation import operator_part_label

        workspace = self.designer.designer_workspace
        snapshot = self.controller.committed_snapshot()
        paired = snapshot.get("wire_pull_standard", {}).get("version") == 3
        selected_face = self._mesh_selected_face if paired else None
        key = self._saved_rear_manual_part() if paired else workspace.active_part
        epoch = self.controller.project_load_epoch

        def require_current():
            if (self.host.fold_designer_app is not self.designer
                    or getattr(self.designer, "_wire_pull_source_controls", None) is not self
                    or self.designer.designer_workspace is not workspace
                    or self.controller.project_load_epoch != epoch
                    or self._dirty or self._preview is not None):
                raise ValueError("WIRE_PULL_MANUAL_HOLE_EDITOR_SOURCE_CHANGED")
            if paired:
                self._require_current_source()
                if key is None or self._mesh_selected_face != selected_face or self._saved_rear_manual_part() != key:
                    raise ValueError("WIRE_PULL_MANUAL_HOLE_PART_STALE")
            elif workspace.active_part != key:
                raise ValueError("WIRE_PULL_MANUAL_HOLE_EDITOR_SOURCE_CHANGED")

        try:
            require_current()
            opened = api.open_wire_pull_manual_hole_editor(self.controller.committed_snapshot(), key)
        except (TypeError, ValueError) as exc:
            self.status.set(manual_hole_error_text(exc))
            return None

        def confirm(pending):
            try:
                require_current()
                snapshot = api.apply_wire_pull_manual_hole_editor(
                    self.controller.committed_snapshot(), key, opened, pending,
                )
                result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
                proposal, _ = api.restore_wire_pull_project_snapshot(snapshot)
            except (TypeError, ValueError) as exc:
                raise ValueError(manual_hole_error_text(exc)) from exc
            self.controller.confirm_designer(snapshot)
            self._source_snapshot = deepcopy(snapshot)
            self._source_epoch = self.controller.project_load_epoch
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(snapshot))
            self._draft_removed = tuple(proposal.removed)
            self._committed_proposal, self._committed_result = proposal, result
            self._display(proposal, result, confirmed=True, keep_selected_face=paired)
            self._source_opening_bounds = self._displayed_opening_bounds
            self._refresh_fixed_group_list(proposal, snapshot=snapshot)
            self.status.set('已確認人工孔。')

        return _present_physical_sheet_editor(
            self.host, key, f'{operator_part_label(key)}人工孔',
            opened.context, opened.holes, None, confirm,
        )

    def cancel(self):
        if getattr(self, '_flat_cover_fold_edit', None) is not None:
            return self._cancel_flat_cover_fold()
        if self._right_strip_pending is not None:
            return self.cancel_right_strip()
        if (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') == 8:
            if self._fold_check_pending is not None and self._fold_width_pending is None:
                return self.cancel_fold_check()
            snapshot = self.controller.committed_snapshot()
            proposal, result = self._fold_preview_result(snapshot)
            self.restore(snapshot)
            self._display(proposal, result, confirmed=True)
            self.status.set('已取消箱寬變更。')
            return True
        if self._folded_pair_pending is not None:
            return self._cancel_folded_pair('已取消左折蓋配對孔檢視。')
        if self._independent_detached_pending is not None:
            return self._cancel_independent_detached()
        if self._head_tail_check_pending is not None:
            return self.cancel_head_tail_flat_cover_check()
        if self._independent_pending is not None:
            return self.cancel_independent_covers()
        if (self._source_snapshot or {}).get('wire_pull_standard', {}).get('version') == 14:
            return False
        if self._strip_pending is not None:
            return self.cancel_strip()
        key = self.designer.designer_workspace.active_part
        self.fixed_group_list.selection_clear(0, 'end')
        self._preview = None
        self._pending_part_fold_edit = None
        self._dirty_fields.clear()
        self._dirty = False
        snapshot = self.controller.committed_snapshot()
        if snapshot.get('wire_pull_standard', {}).get('version') == 10:
            _, result, _, _ = api.project_wire_pull_head_rear_corner_check_view(snapshot)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 36:
            _, result, _, _ = api.project_wire_pull_tail_rear_corner_check_view(snapshot)
        elif snapshot.get('wire_pull_standard', {}).get('version') == 37:
            _, result, _ = api.project_wire_pull_right_shared_strip_check_source(snapshot)
        else:
            result = api.resolve_manufacturing_request(api.ManufacturingResolveRequest(input_snapshot=snapshot))
        self.designer._phase6_committed_source_result = result
        self.restore(snapshot)
        single_part = self.designer._phase6_3d_display_mode == 'single'
        self._display(self.proposal, result, confirmed=True, render=not single_part)
        if single_part and key:
            self._bind_active_part_profiles(key, result)

    def sync_selection(self):
        if self._clear_folded_pair():
            self.status.set('組合體已重新顯示，配對孔檢視已取消。')
        # A committed redraw (visibility/navigation or another source action)
        # must not leave a detached 2D receipt beside the old 3D candidate.
        if self._independent_detached_pending is not None and self._clear_independent_detached():
            self.status.set('組合體已重新顯示；三片 CHECK 已失效。')
        result = self.designer._phase6_committed_source_result
        geometry = getattr(result, 'geometry', None)
        # The extra CHECK parts belong only to the displayed scene. Derive
        # selectable host faces from the original committed box topology.
        if (self._right_strip_pending is not None
                and result is self._right_strip_pending[0]):
            geometry = self._committed_result.geometry
        self._geometry = geometry
        snapshot = self.controller.committed_snapshot()
        self._three_cover_host_render_part = None
        if geometry is not None and (snapshot or {}).get('wire_pull_standard', {}).get('version') in (19, 21, 22, 27):
            try:
                self._three_cover_host_render_part = api.wire_pull_three_independent_cover_selection_part(
                    snapshot, geometry, _LEFT_FACE)
            except (TypeError, ValueError, KeyError):
                pass
            self._identities = (_LEFT_FACE,) if self._three_cover_host_render_part is not None else ()
        else:
            self._identities = api.wire_pull_selectable_face_ids(geometry) if geometry is not None else ()
        labels = tuple(_FACE_LABELS[identity] for identity in self._identities
                       if identity in _FACE_LABELS)
        self._mesh_face_selector.configure(values=('未選取', *labels))
        if self._mesh_selected_face not in self._identities:
            self._mesh_selected_face = None
        if self._confirmed_face not in self._identities:
            self._confirmed_face = None
        self._select(self._mesh_selected_face)

    def _select(self, value, *, activate_rear=False, activate_right=False,
                activate_left=False, activate_head=False, activate_tail=False):
        # A saved v39 withdrawal is tied to the committed pair source, not
        # an editable face. Sync may reset an unavailable right selector to
        # None; that redraw alone is not a new operator edit.
        redraw_withdrawal = (getattr(getattr(self, '_right_full_pairs', None), 'withdrawal_candidate', None) is not None
                             and value is None and not any((activate_rear, activate_right,
                                                           activate_left, activate_head, activate_tail)))
        if self._right_strip_pending is not None and value != _RIGHT_FACE and not redraw_withdrawal:
            self.cancel_right_strip()
        if self._independent_detached_pending is not None and value != _LEFT_FACE:
            self._cancel_independent_detached(announce=False)
        pending = self._head_tail_check_pending
        if pending is not None and value != pending['identity']:
            self.cancel_head_tail_flat_cover_check(announce=False)
        band_pending = self._head_tail_fastener_band_pending
        if band_pending is not None and value != band_pending['identity']:
            self.cancel_head_tail_fastener_band_check(announce=False)
        if value is not None and value not in self._identities:
            return
        version = (self.controller.committed_snapshot() or {}).get('wire_pull_standard', {}).get('version')
        if version in (14, 16, 17, 19, 21, 22, 27):
            # An installed independent CHECK is a read-only host for selection;
            # selecting a face must not start a new opening transaction.
            activate_rear = activate_right = activate_left = activate_head = activate_tail = False
        elif self._cover_transaction():
            activate_rear = activate_right = activate_head = activate_tail = False
            if version != 3:
                activate_left = False
        if activate_rear or activate_right or activate_left or activate_head or activate_tail:
            self._edited_opening_face = None
        previous = self._mesh_selected_face
        if (previous != value and self._face_selection_opening_draft == previous):
            self._discard_blank_face_opening(previous)
            self._face_selection_opening_draft = None
        if activate_rear and value == _REAR_FACE and not self.rear_opening_enabled.get():
            # A physical rear selection enters the existing opening transaction;
            # its bounds and all manufacturing validation still come from the
            # operator inputs and the existing public Engine proposal API.
            self._face_selection_opening_draft = value
            self._write_face_selection_draft(self.rear_opening_enabled, True)
        if activate_right and value == _RIGHT_FACE and not self.right_opening_enabled.get():
            # Right-side entry remains an operator-authored CUTTING source;
            # the Engine validates it against its actual right MountFace.
            self._face_selection_opening_draft = value
            self._write_face_selection_draft(self.right_opening_enabled, True)
        if activate_left and value == _LEFT_FACE and not self.left_opening_enabled.get():
            # Left-side bounds and material validation come from the same
            # public Engine proposal path as the other physical openings.
            self._face_selection_opening_draft = value
            self._write_face_selection_draft(self.left_opening_enabled, True)
        if activate_head and value == _HEAD_FACE and not self.head_opening_enabled.get():
            # Head bounds come from the actual Engine outer MountFace; the
            # dedicated source remains unqualified until a joint is verified.
            self._face_selection_opening_draft = value
            self._write_face_selection_draft(self.head_opening_enabled, True)
        if activate_tail and value == _TAIL_FACE and not self.tail_opening_enabled.get():
            # Tail bounds come from the actual Engine outer MountFace; the
            # dedicated source remains unqualified until a joint is verified.
            self._face_selection_opening_draft = value
            self._write_face_selection_draft(self.tail_opening_enabled, True)
        self._mesh_selected_face = value
        current = 0 if value is None else self._identities.index(value) + 1
        if self._mesh_face_selector['values']:
            self._mesh_face_selector.current(current)
        selected_part = (api.wire_pull_selectable_face_render_part(self._geometry, value)
                         if value is not None and self._geometry is not None else None)
        if version in (19, 21, 22, 27) and value == _LEFT_FACE:
            selected_part = getattr(self, '_three_cover_host_render_part', None)
        artists = {
            artist: key for artist, key in self.designer.final_scene_view._hole_pick_artists
            if key in {'lid', 'head', 'tail', 'box_body', 'rear_flat_cover', 'left_flat_cover', 'right_flat_cover'}
        }
        self._artist_colors = {
            artist: self._artist_colors.get(artist, artist.get_facecolor()[0].copy())
            for artist in artists
        }
        for artist, key in artists.items():
            base_color = self._artist_colors[artist]
            if key == 'box_body' and key == selected_part:
                # Use the existing rendered mesh order. If the scene was
                # superseded, do not apply a mask to another mesh or fall
                # back to painting the whole body.
                geometry = self._geometry
                rendered = self.designer.final_scene_view._formed_pick_meshes.get(artist)
                if (geometry is not None and rendered is not None
                        and rendered == geometry.part(key).formed_world_triangles):
                    indices = set(api.wire_pull_body_outer_face_triangle_indices(geometry, value))
                    artist.set_facecolor([
                        '#e8ad42' if i in indices else base_color for i in range(len(rendered))
                    ])
                else:
                    artist.set_facecolor(base_color)
            else:
                artist.set_facecolor('#e8ad42' if key == selected_part else base_color)
        self._sync_assembly_cover_actions()
        self._refresh_right_strip_controls()
        self._refresh_saved_rear_manual_holes()
        self.axis.figure.canvas.draw_idle()

    def _from_list(self, _event):
        index = self._mesh_face_selector.current()
        value = self._identities[index - 1] if 0 < index <= len(self._identities) else None
        if self._assembly_face_mode.get() == 'cover':
            self._select(value)
        else:
            self._select(
                value, activate_rear=True, activate_right=True, activate_left=True,
                activate_head=True, activate_tail=True,
            )

    def _discard_blank_face_opening(self, face):
        if face == _REAR_FACE:
            enabled, fields = self.rear_opening_enabled, self.rear_opening_fields
        elif face == _RIGHT_FACE:
            enabled, fields = self.right_opening_enabled, self.right_opening_fields
        elif face == _LEFT_FACE:
            enabled, fields = self.left_opening_enabled, self.left_opening_fields
        elif face == _HEAD_FACE:
            enabled, fields = self.head_opening_enabled, self.head_opening_fields
        elif face == _TAIL_FACE:
            enabled, fields = self.tail_opening_enabled, self.tail_opening_fields
        else:
            return
        if enabled.get() and all(not var.get().strip() for var in fields.values()):
            self._write_face_selection_draft(enabled, False)

    def _write_face_selection_draft(self, enabled, value):
        """Update a selection-owned blank checkbox without losing Cancel's target."""
        previous = self._writing_face_selection_draft
        self._writing_face_selection_draft = True
        try:
            enabled.set(value)
        finally:
            self._writing_face_selection_draft = previous

    def _confirm_face(self):
        self._confirmed_face = self._mesh_selected_face
        self._face_selection_opening_draft = None
        self._refresh_right_strip_controls()

    def _cancel_face(self):
        self._edited_opening_face = None
        selected = self._mesh_selected_face
        if selected == self._face_selection_opening_draft:
            self._discard_blank_face_opening(selected)
        self._face_selection_opening_draft = None
        self._select(self._confirmed_face)

    def _assembly_face_mode_changed(self):
        if getattr(self, '_flat_cover_fold_edit', None) is not None:
            self._assembly_face_mode.set('opening')
            self.status.set('請先確認或取消目前原板尺寸預覽，再切換套蓋選面。')
            return
        self._select(None)
        self._sync_assembly_cover_actions()
        self.status.set('請在組合體 3D 選取蓋板面。' if self._assembly_face_mode.get() == 'cover'
                        else '請在組合體 3D 選取開口面。')

    def _sync_assembly_cover_actions(self):
        self._sync_flat_cover_fold_buttons()
        preview = getattr(self, 'assembly_cover_preview_button', None)
        confirm = getattr(self, 'assembly_cover_confirm_button', None)
        cancel = getattr(self, 'assembly_cover_cancel_button', None)
        if preview is None or confirm is None or cancel is None:
            return
        if getattr(self, '_flat_cover_fold_edit', None) is not None:
            for widget in (preview, confirm, cancel):
                widget.state(('disabled',))
            return
        if self._independent_detached_pending is not None:
            preview.state(('disabled',))
            confirm.state(('disabled',))
            cancel.state(('!disabled',))
            return
        side_selection = (
            self._assembly_face_mode.get() == 'cover'
            and self._mesh_selected_face in (_HEAD_FACE, _TAIL_FACE)
        )
        pending = self._head_tail_check_pending is not None
        if side_selection:
            standard = (self.controller.committed_snapshot() or {}).get('wire_pull_standard', {})
            version = standard.get('version')
            identity = self._mesh_selected_face
            operation = self._head_tail_cover_operation(standard, identity)
            withdraw = operation == 'withdraw'
            side_label = '封頭' if identity == _HEAD_FACE else '封尾'
            if version == 18:
                formal_row = standard.get('head_fastener_manufacturing') or standard.get('tail_fastener_manufacturing') or {}
                label = '封尾' if (formal_row.get('identity') or [''])[0] == 'tail' else '封頭'
                preview.configure(text=f'已確認{label}正式加工來源')
                confirm.configure(text='正式來源已保存')
                preview.state(('disabled',))
                confirm.state(('disabled',))
                cancel.state(('disabled',))
                self._sync_head_tail_fastener_band_controls()
                return
            preview.configure(text=(f'預覽撤除{side_label}蓋' if withdraw
                                    else f'預覽{side_label}外貼蓋 CHECK'))
            pending_operation = None if not pending else self._head_tail_check_pending.get('operation')
            confirm.configure(text='確認撤除蓋板' if pending_operation == 'withdraw'
                              else '確認蓋板 CHECK')
            preview.state(('!disabled',) if operation is not None and not pending else ('disabled',))
            confirm.state(('!disabled',) if pending else ('disabled',))
            cancel.state(('!disabled',) if pending else ('disabled',))
            self._sync_head_tail_fastener_band_controls()
            return
        self._head_tail_fastener_band_frame.pack_forget()
        if self._head_tail_fastener_band_pending is not None:
            self.cancel_head_tail_fastener_band_check(announce=False)
        if self._head_fastener_manufacturing_pending is not None:
            self.cancel_head_fastener_manufacturing_preview(announce=False)
        preview.configure(text='預覽所選面蓋板')
        confirm.configure(text='確認蓋板')
        preview.state(('!disabled',))
        confirm.state(('!disabled',))
        cancel.state(('!disabled',))

    @staticmethod
    def _parse_explicit_uv_points(value, *, minimum):
        """Parse operator-authored U,V pairs; all geometry remains Engine-owned."""
        rows = tuple(part.strip() for part in value.split(';') if part.strip())
        if len(rows) < minimum:
            raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_INPUT_REQUIRED')
        points = []
        for row in rows:
            coordinates = tuple(part.strip() for part in row.split(','))
            if len(coordinates) != 2:
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_INPUT_INVALID')
            points.append(tuple(float(part) for part in coordinates))
        return tuple(points)

    def _sync_head_tail_fastener_band_controls(self):
        frame = getattr(self, '_head_tail_fastener_band_frame', None)
        if frame is None:
            return
        snapshot = self.controller.committed_snapshot() or {}
        standard = snapshot.get('wire_pull_standard', {})
        identity = self._mesh_selected_face
        side = identity[0] if identity in (_HEAD_FACE, _TAIL_FACE) else None
        installed_identity = standard.get('head_tail_flat_cover', {}).get('identity')
        panel = self.designer._phase6_assembly_panel_owner
        visible = bool(
            side and panel.visible_vars.get(side) is not None
            and panel.visible_vars[side].get()
            and panel.visible_vars.get(side + '_flat_cover') is not None
            and panel.visible_vars[side + '_flat_cover'].get()
        )
        allowed = (
            identity is not None
            and
            self._assembly_face_mode.get() == 'cover'
            and self.designer._phase6_3d_display_mode == 'assembly'
            and standard.get('version') in (16, 17)
            and installed_identity == list(identity)
            and visible
        )
        if allowed:
            frame.pack(fill='x', after=self.assembly_cover_cancel_button.master)
            readonly = standard.get('version') == 17
            state = ('disabled',) if readonly else ('!disabled',)
            for widget in (self.head_tail_fastener_band_id_entry,
                           self.head_tail_fastener_band_polygon_entry,
                           self.head_tail_fastener_band_centerline_entry,
                           self.head_tail_fastener_band_preview_button,
                           self.head_tail_fastener_band_confirm_button):
                widget.state(state)
            self.head_tail_fastener_band_confirm_button.state(
                ('disabled',) if readonly or self._head_tail_fastener_band_pending is None
                else ('!disabled',)
            )
            # Keep Preview live for v16 while a CHECK is pending: the button
            # handler must re-read the saved source and either preserve the
            # current view or clear it on drift. v17 stays read-only.
            self.head_tail_fastener_band_preview_button.state(
                ('disabled',) if readonly else ('!disabled',)
            )
            manufacturing_frame = self._head_fastener_manufacturing_frame
            manufacturing_pending = self._head_fastener_manufacturing_pending
            if readonly and identity in (_HEAD_FACE, _TAIL_FACE):
                label = '封頭' if identity == _HEAD_FACE else '封尾'
                manufacturing_frame.configure(text=f'{label}正式加工（由已保存 v17 CHECK 另行確認）')
                self.head_fastener_manufacturing_preview_button.configure(text=f'預覽已保存{label} CHECK')
                self.head_fastener_manufacturing_confirm_button.configure(text=f'另行確認{label}正式加工')
                manufacturing_frame.pack(fill='x', after=self._head_tail_fastener_band_view)
                self.head_fastener_manufacturing_preview_button.state(
                    ('disabled',) if manufacturing_pending is not None else ('!disabled',)
                )
                self.head_fastener_manufacturing_confirm_button.state(
                    ('!disabled',) if manufacturing_pending is not None else ('disabled',)
                )
                self.head_fastener_manufacturing_cancel_button.state(
                    ('!disabled',) if manufacturing_pending is not None else ('disabled',)
                )
            else:
                manufacturing_frame.pack_forget()
                for widget in (
                        self.head_fastener_manufacturing_preview_button,
                        self.head_fastener_manufacturing_confirm_button,
                        self.head_fastener_manufacturing_cancel_button):
                    widget.state(('disabled',))
                if manufacturing_pending is not None:
                    self.cancel_head_fastener_manufacturing_preview(announce=False)
        else:
            frame.pack_forget()
            for widget in (
                    self.head_fastener_manufacturing_preview_button,
                    self.head_fastener_manufacturing_confirm_button,
                    self.head_fastener_manufacturing_cancel_button):
                widget.state(('disabled',))
            if self._head_tail_fastener_band_pending is not None:
                self.cancel_head_tail_fastener_band_check(announce=False)
            if self._head_fastener_manufacturing_pending is not None:
                self.cancel_head_fastener_manufacturing_preview(announce=False)

    def _head_tail_fastener_band_input_changed(self, *_args):
        if self._head_tail_fastener_band_pending is not None:
            self.cancel_head_tail_fastener_band_check(announce=False)
            self.status.set('固定帶 CHECK 輸入已變更；請重新預覽。')

    @staticmethod
    def _head_tail_fastener_scene_bounds(scene):
        points = []
        for primitive in scene.primitives:
            if hasattr(primitive, 'points'):
                points.extend((point.x, point.y) for point in primitive.points)
            elif hasattr(primitive, 'p1') and hasattr(primitive, 'p2'):
                points.extend(((primitive.p1.x, primitive.p1.y),
                               (primitive.p2.x, primitive.p2.y)))
            elif hasattr(primitive, 'center') and hasattr(primitive, 'radius'):
                x, y, radius = primitive.center.x, primitive.center.y, primitive.radius
                points.extend(((x-radius, y-radius), (x+radius, y+radius)))
        if not points:
            raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_SCENE_EMPTY')
        xmin = min(point[0] for point in points)
        xmax = max(point[0] for point in points)
        ymin = min(point[1] for point in points)
        ymax = max(point[1] for point in points)
        if xmax <= xmin or ymax <= ymin:
            raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_SCENE_BOUNDS_INVALID')
        return xmin, ymin, xmax, ymax

    def _render_head_tail_fastener_band_check_scene(self, canvas, scene):
        from gui_modules.drawing import render_drawing_scene
        from gui_modules.rendering.transforms import phase6_2d_material_viewport

        if (not scene.primitives
                or any(primitive.layer != 'CHECK' for primitive in scene.primitives)):
            raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_SCENE_INVALID')
        bounds = self._head_tail_fastener_scene_bounds(scene)
        canvas.delete('all')
        canvas.update_idletasks()
        transform, *_ = phase6_2d_material_viewport(
            bounds, max(1, canvas.winfo_width()), max(1, canvas.winfo_height()),
            top_gutter=20, right_gutter=12, bottom_gutter=20, left_gutter=12,
        )
        render_drawing_scene(canvas, scene, transform)
        canvas.create_text(8, 6, anchor='nw', fill='#f5f5f7',
                           text='CHECK 僅供位置檢視｜非加工孔')

    def _remove_head_tail_fastener_band_markers(self):
        for marker in self._head_tail_fastener_band_markers:
            try:
                marker.remove()
            except (ValueError, AttributeError, NotImplementedError):
                # A Main Open may have replaced the assembly axes, leaving a
                # projected marker detached from its original Axes. Hide that
                # stale artist safely; a later replay will create fresh ones.
                try:
                    marker.set_visible(False)
                except AttributeError:
                    pass
        self._head_tail_fastener_band_markers.clear()

    def _update_head_tail_fastener_band_markers(self, _event=None):
        from mpl_toolkits.mplot3d import proj3d
        import matplotlib.patheffects as path_effects
        pending = self._head_tail_fastener_band_pending
        committed = self._head_tail_fastener_band_committed_check
        identity = pending['identity'] if pending is not None else (
            None if committed is None else committed.identity
        )
        check = pending['check'] if pending is not None else (
            committed
        )
        if (check is None or self._mesh_selected_face != identity
                or self.designer._phase6_3d_display_mode != 'assembly'):
            self._remove_head_tail_fastener_band_markers()
            return
        panel = self.designer._phase6_assembly_panel_owner
        side = identity[0]
        if (not panel.visible_vars.get(side) or not panel.visible_vars[side].get()
                or not panel.visible_vars.get(side + '_flat_cover')
                or not panel.visible_vars[side + '_flat_cover'].get()):
            self._remove_head_tail_fastener_band_markers()
            return
        inverse_axes = self.axis.transAxes.inverted()
        projected = []
        for point in check.cover_centers_world:
            px, py, _pz = proj3d.proj_transform(*point, self.axis.get_proj())
            display_x, display_y = self.axis.transData.transform((px, py))
            axes_x, axes_y = inverse_axes.transform((display_x, display_y))
            if not (-0.02 <= axes_x <= 1.02 and -0.02 <= axes_y <= 1.02):
                projected.append(None)
            else:
                projected.append((axes_x, axes_y))
        if len(self._head_tail_fastener_band_markers) != sum(
                position is not None for position in projected):
            self._remove_head_tail_fastener_band_markers()
            for position in projected:
                if position is None:
                    continue
                marker = self.axis.text2D(
                    *position, '×', transform=self.axis.transAxes,
                    color='#ffd60a', fontsize=11, fontweight='bold',
                    ha='center', va='center', zorder=10000, clip_on=False,
                    path_effects=[path_effects.withStroke(linewidth=2.5, foreground='#111820')],
                )
                self._head_tail_fastener_band_markers.append(marker)
            return
        for marker, position in zip(
                self._head_tail_fastener_band_markers,
                (position for position in projected if position is not None)):
            marker.set_position(position)

    def preview_head_tail_fastener_band_check(self):
        try:
            if (self._assembly_face_mode.get() != 'cover'
                    or self.designer._phase6_3d_display_mode != 'assembly'):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_ASSEMBLY_COVER_MODE_REQUIRED')
            identity = self._mesh_selected_face
            if identity not in (_HEAD_FACE, _TAIL_FACE):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_FACE_REQUIRED')
            old = self._head_tail_fastener_band_pending
            if old is not None:
                if not self._head_tail_check_source_is_current(old):
                    self.cancel_head_tail_fastener_band_check(announce=False)
                    raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
                self.status.set('請先取消目前固定帶 CHECK，再重新預覽。')
                return False
            path, digest, snapshot, epoch = self._head_tail_check_source_state()
            standard = snapshot.get('wire_pull_standard', {})
            if (standard.get('version') != 16
                    or standard.get('head_tail_flat_cover', {}).get('identity') != list(identity)):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SAVED_COVER_REQUIRED')
            if self._source_snapshot != snapshot:
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            cover_check = getattr(self, '_head_tail_committed_check', None)
            joints = () if cover_check is None else cover_check.geometry.joints
            if not joints:
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_OVERLAY_REQUIRED')
            overlay_joint = joints[-1]
            band_id = self.head_tail_fastener_band_id.get().strip()
            band_polygon_uv = self._parse_explicit_uv_points(
                self.head_tail_fastener_band_polygon.get(), minimum=3,
            )
            centerline_uv = self._parse_explicit_uv_points(
                self.head_tail_fastener_band_centerline.get(), minimum=2,
            )
            if len(centerline_uv) != 2 or not band_id:
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_INPUT_REQUIRED')
            committed_result = self.designer._phase6_committed_source_result
            check = api.preview_wire_pull_head_tail_fastener_band_check(
                path, expected_source_sha256=digest, identity=identity,
                band_id=band_id, band_polygon_uv=band_polygon_uv,
                centerline_uv=centerline_uv,
                overlay_joint=overlay_joint.to_dict()
                if hasattr(overlay_joint, 'to_dict') else overlay_joint,
            )
            if (check.source_sha256 != digest or check.identity != identity
                    or check.warning_code != 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY'):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_SOURCE_CHANGED')
            pending = {
                'path': path, 'source_sha256': digest,
                'snapshot': snapshot, 'epoch': epoch,
                'identity': identity, 'committed_result': committed_result,
                'check': check,
            }
            if (self._mesh_selected_face != identity
                    or not self._head_tail_check_source_is_current(pending)):
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            self._head_tail_fastener_band_pending = pending
            self._sync_head_tail_fastener_band_controls()
            self._render_head_tail_fastener_band_check_scene(
                self._head_tail_fastener_host_canvas, check.host_scene,
            )
            self._render_head_tail_fastener_band_check_scene(
                self._head_tail_fastener_cover_canvas, check.cover_scene,
            )
            self._update_head_tail_fastener_band_markers()
            self.axis.figure.canvas.draw_idle()
            self.status.set(head_tail_fastener_band_preview_text(check.warning_code))
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError, RuntimeError) as exc:
            self.cancel_head_tail_fastener_band_check(announce=False)
            self.status.set(head_tail_fastener_band_error_text(exc))
            return False

    def confirm_head_tail_fastener_band_check(self):
        """Commit only the explicit CHECK source inputs after source recheck."""
        pending = self._head_tail_fastener_band_pending
        if pending is None:
            self.status.set('請先預覽固定帶 CHECK，再確認來源輸入。')
            return False
        try:
            if (self._assembly_face_mode.get() != 'cover'
                    or self._mesh_selected_face != pending['identity']
                    or not self._head_tail_check_source_is_current(pending)):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SOURCE_CHANGED')
            check = pending['check']
            candidate = api.confirm_wire_pull_head_tail_fastener_band_check_source(
                pending['snapshot'], expected_snapshot=pending['snapshot'],
                identity=pending['identity'], band_id=check.band_id,
                band_polygon_uv=check.band_polygon_uv,
                centerline_uv=check.centerline_uv,
                overlay_joint=check.joint.to_dict(),
            )
            proposal, _cover_check, replayed = api.project_wire_pull_head_tail_fastener_band_check(
                candidate,
            )
            if (replace(replayed, source_sha256=check.source_sha256) != check
                    or replayed.warning_code != 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY'):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_REPLAY_CHANGED')
            result = api.resolve_manufacturing_request(
                api.ManufacturingResolveRequest(input_snapshot=candidate),
            )
            if result.geometry != pending['committed_result'].geometry:
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_BAND_SOURCE_CHANGED')

            self.controller.confirm_designer(candidate)
            self._head_tail_fastener_band_pending = None
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            self._source_snapshot = deepcopy(candidate)
            self._source_epoch = self.controller.project_load_epoch
            self._draft_removed = tuple(proposal.removed)
            self.restore(candidate)
            self._mesh_selected_face = pending['identity']
            self._display(proposal, result, confirmed=True, keep_selected_face=True)
            self._sync_head_tail_fastener_band_controls()
            self.status.set('已確認固定帶 CHECK 輸入；請另存專案。Save/Open 會由 Engine 重算，未新增加工孔或授權正式 DXF。')
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError, RuntimeError) as exc:
            if self._head_tail_fastener_band_pending is not None:
                self.cancel_head_tail_fastener_band_check(announce=False)
            self.status.set(head_tail_fastener_band_error_text(exc))
            return False

    def cancel_head_tail_fastener_band_check(self, *, announce=True):
        self._head_tail_fastener_band_pending = None
        self._remove_head_tail_fastener_band_markers()
        for canvas in (self._head_tail_fastener_host_canvas,
                       self._head_tail_fastener_cover_canvas):
            canvas.delete('all')
        self.axis.figure.canvas.draw_idle()
        self._sync_head_tail_fastener_band_controls()
        if announce:
            self.status.set('已取消固定帶 CHECK 預覽；專案與正式 DXF 未變。')
        return True

    def _head_tail_check_source_state(self):
        """Bind this view-only CHECK to the exact saved Main source revision."""
        from hashlib import sha256
        from pathlib import Path
        from phase6_project_file import read_project

        self._require_current_source()
        if (self._dirty or self._dirty_fields or self._preview is not None
                or self._pending_part_fold_edit is not None or self.controller.has_draft):
            raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_STALE')
        raw_path = self.controller.project_path
        if not raw_path:
            raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SAVED_PROJECT_REQUIRED')
        path = Path(raw_path).absolute()
        snapshot = deepcopy(self.controller.committed_snapshot())
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        if read_project(path)['snapshot'] != snapshot or path.read_bytes() != raw:
            raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED')
        return path, digest, snapshot, self.controller.project_load_epoch

    def _head_tail_check_source_is_current(self, pending, *, staged=None, staged_display=False,
                                           allow_fold_dirty=False):
        from hashlib import sha256
        from pathlib import Path
        from phase6_project_file import read_project

        try:
            self._require_current_source()
            path = Path(self.controller.project_path or '').absolute()
            raw = path.read_bytes()
            return (
                not self.controller.has_draft
                and (not self._dirty or allow_fold_dirty)
                and not self._dirty_fields
                and self._preview is staged
                and self.controller.project_load_epoch == pending['epoch']
                and self.controller.project_path is not None
                and path == pending['path']
                and self.controller.committed_snapshot() == pending['snapshot']
                and self._source_snapshot == pending['snapshot']
                and (not staged_display or (staged is not None
                     and self._committed_result is pending['committed_result']))
                and self.designer._phase6_committed_source_result is (
                    staged[2] if staged_display else pending['committed_result'])
                and sha256(raw).hexdigest() == pending['source_sha256']
                and read_project(path)['snapshot'] == pending['snapshot']
                and path.read_bytes() == raw
            )
        except (OSError, ValueError, TypeError, KeyError):
            return False

    def preview_head_fastener_manufacturing(self):
        """Recheck the saved v17 CHECK before the separate formal consent step."""
        try:
            identity = self._mesh_selected_face
            if (self._assembly_face_mode.get() != 'cover'
                    or self.designer._phase6_3d_display_mode != 'assembly'
                    or identity not in (_HEAD_FACE, _TAIL_FACE)):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_HEAD_FACE_REQUIRED')
            if self._head_fastener_manufacturing_pending is not None:
                if not self._head_fastener_manufacturing_source_is_current(
                        self._head_fastener_manufacturing_pending):
                    self.cancel_head_fastener_manufacturing_preview(announce=False)
                    raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
                self.status.set('請先取消目前正式來源預覽，再重新預覽。')
                return False
            path, digest, snapshot, epoch = self._head_tail_check_source_state()
            standard = snapshot.get('wire_pull_standard', {})
            if (standard.get('version') != 17
                    or standard.get('head_tail_flat_cover', {}).get('identity') != list(identity)):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_V17_SOURCE_REQUIRED')
            if self._source_snapshot != snapshot:
                raise ValueError('WIRE_PULL_SAVED_SOURCE_CHANGED')
            panel = self.designer._phase6_assembly_panel_owner
            if (not panel.visible_vars.get(identity[0])
                    or not panel.visible_vars[identity[0]].get()
                    or not panel.visible_vars.get(identity[0] + '_flat_cover')
                    or not panel.visible_vars[identity[0] + '_flat_cover'].get()):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_HEAD_HIDDEN')

            proposal, cover_check, band_check = api.project_wire_pull_head_tail_fastener_band_check(snapshot)
            if (band_check.identity != identity
                    or band_check.warning_code != 'WIRE_PULL_HEAD_TAIL_FASTENER_BAND_CHECK_ONLY'
                    or not cover_check.geometry.joints):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_CHECK_CHANGED')
            overlay_joint = band_check.joint.to_dict()
            pending = {
                'path': path, 'source_sha256': digest, 'snapshot': snapshot,
                'epoch': epoch, 'identity': identity,
                'committed_result': self.designer._phase6_committed_source_result,
                'proposal': proposal, 'cover_check': cover_check,
                'check': band_check, 'overlay_joint': overlay_joint,
            }
            if not self._head_fastener_manufacturing_source_is_current(pending):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED')
            self._head_fastener_manufacturing_pending = pending
            self._render_head_tail_fastener_band_check_scene(
                self._head_tail_fastener_host_canvas, band_check.host_scene,
            )
            self._render_head_tail_fastener_band_check_scene(
                self._head_tail_fastener_cover_canvas, band_check.cover_scene,
            )
            self._update_head_tail_fastener_band_markers()
            self.axis.figure.canvas.draw_idle()
            self._sync_head_tail_fastener_band_controls()
            self.status.set(
                '封頭／封尾 v17 固定帶仍是 CHECK；請另行確認正式加工。尚未建立 v18 來源或更改專案。'
            )
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError, RuntimeError) as exc:
            if self._head_fastener_manufacturing_pending is not None:
                self.cancel_head_fastener_manufacturing_preview(announce=False)
            self.status.set(head_tail_fastener_manufacturing_source_error_text(exc))
            return False

    def _head_fastener_manufacturing_source_is_current(self, pending):
        return (
            pending.get('identity') in (_HEAD_FACE, _TAIL_FACE)
            and self._assembly_face_mode.get() == 'cover'
            and self.designer._phase6_3d_display_mode == 'assembly'
            and self._mesh_selected_face == pending.get('identity')
            and self._head_tail_check_source_is_current(pending)
        )

    def confirm_head_fastener_manufacturing(self):
        """Explicitly promote only the saved head v17 CHECK through Engine v18."""
        pending = self._head_fastener_manufacturing_pending
        if pending is None:
            self.status.set('請先預覽已保存封頭 CHECK。')
            return False
        if not self._head_fastener_manufacturing_source_is_current(pending):
            self.cancel_head_fastener_manufacturing_preview(announce=False)
            presented = head_tail_fastener_manufacturing_source_error_text(
                ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED')
            )
            self.status.set(presented)
            return False
        identity = pending['identity']
        label = '封頭' if identity == _HEAD_FACE else '封尾'
        if not messagebox.askyesno(
                f'另行確認{label}正式加工',
                f'將以目前已保存的{label} v17 固定帶 CHECK 建立 v18 正式配對孔來源。'
                '確認後仍須另存專案；正式 DXF 會由 Engine 重驗並使用原合圖入口。',
                default='no', parent=getattr(self.host, 'root', None)):
            self.cancel_head_fastener_manufacturing_preview(announce=False)
            self.status.set(f'已取消{label}正式加工確認；原 v17 專案與 DXF 未變。')
            return False
        try:
            if not self._head_fastener_manufacturing_source_is_current(pending):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED')
            confirm_api = (api.confirm_wire_pull_head_fastener_manufacturing_source
                           if identity == _HEAD_FACE else api.confirm_wire_pull_tail_fastener_manufacturing_source)
            candidate = confirm_api(
                pending['snapshot'], expected_snapshot=pending['snapshot'],
                identity=pending['identity'], overlay_joint=pending['overlay_joint'],
                confirmed=True,
            )
            proposal, _opening_bounds = api.project_wire_pull_opening_controls(candidate)
            result = api.resolve_manufacturing_request(
                api.ManufacturingResolveRequest(input_snapshot=candidate),
            )
            if not self._head_fastener_manufacturing_source_is_current(pending):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FASTENER_MANUFACTURING_SOURCE_CHANGED')

            self.controller.confirm_designer(candidate)
            self._head_fastener_manufacturing_pending = None
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            self._source_snapshot = deepcopy(candidate)
            self._source_epoch = self.controller.project_load_epoch
            self._draft_removed = tuple(proposal.removed)
            self.restore(candidate)
            self._mesh_selected_face = identity
            self._display(proposal, result, confirmed=True, keep_selected_face=True)
            self._sync_head_tail_fastener_band_controls()
            self.status.set(
                f'已明確確認{label}配對孔正式來源；請另存專案。Save/Open 會由 Engine 重驗，'
                '正式 DXF 使用原合圖入口。舊 v17 未自動升級。'
            )
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError, RuntimeError) as exc:
            if self._head_fastener_manufacturing_pending is not None:
                self.cancel_head_fastener_manufacturing_preview(announce=False)
            self.status.set(head_tail_fastener_manufacturing_source_error_text(exc))
            return False

    def cancel_head_fastener_manufacturing_preview(self, *, announce=True):
        pending = self._head_fastener_manufacturing_pending
        self._head_fastener_manufacturing_pending = None
        if pending is not None and self._head_fastener_manufacturing_source_is_current(pending):
            check = pending['check']
            self._render_head_tail_fastener_band_check_scene(
                self._head_tail_fastener_host_canvas, check.host_scene,
            )
            self._render_head_tail_fastener_band_check_scene(
                self._head_tail_fastener_cover_canvas, check.cover_scene,
            )
            self._update_head_tail_fastener_band_markers()
        else:
            self._remove_head_tail_fastener_band_markers()
            self._head_tail_fastener_host_canvas.delete('all')
            self._head_tail_fastener_cover_canvas.delete('all')
        self.axis.figure.canvas.draw_idle()
        self._sync_head_tail_fastener_band_controls()
        if announce:
            self.status.set('已取消封頭正式加工預覽；專案及正式 DXF 未變。')
        return True

    def _render_head_tail_flat_cover_candidate(self, result, dimensions, *, scope):
        from phase6_final_scene_view import build_wire_pull_committed_view_request

        panel = self.designer._phase6_assembly_panel_owner
        visible_part_keys = panel.resolve_visibility(result.geometry.parts)[0]
        request = build_wire_pull_committed_view_request(
            result, dimensions, visible_part_keys, finished_dimensions_scope=scope,
        )
        # The Engine supplies the candidate's same physical rows and CHECK
        # render. This is a view-only request; committed source remains intact.
        self.designer.final_scene_view.render_view_only_request(request)

    @staticmethod
    def _head_tail_cover_operation(standard, identity):
        if identity not in (_HEAD_FACE, _TAIL_FACE):
            return None
        version = standard.get('version')
        if version == 1:
            return 'install'
        if version == 20:
            return 'withdraw'
        if version in (16, 17):
            saved_identity = standard.get('head_tail_flat_cover', {}).get('identity')
            if saved_identity == list(identity):
                return 'withdraw'
            if version == 16:
                return 'install'
        return None

    @staticmethod
    def _head_tail_cover_view_source(snapshot):
        check = None
        if snapshot.get('wire_pull_standard', {}).get('version') in (16, 17, 20):
            proposal, check = api.project_wire_pull_head_tail_flat_cover_source(snapshot)
            span = check.preview_envelope_dimensions
        else:
            proposal, _renders = api.restore_wire_pull_project_snapshot(snapshot)
            span = (proposal.spec.width, proposal.spec.height, proposal.spec.depth)
        return proposal, check, (*span, proposal.spec.thickness)

    def _preview_head_tail_flat_cover_check(self, identity):
        try:
            if self._head_tail_check_pending is not None:
                if not self._head_tail_check_source_is_current(self._head_tail_check_pending):
                    self.cancel_head_tail_flat_cover_check(announce=False)
                    raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED')
                self.status.set('請先確認或取消目前封頭／封尾蓋預覽。')
                return False
            if identity not in (_HEAD_FACE, _TAIL_FACE):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED')
            path, digest, snapshot, epoch = self._head_tail_check_source_state()
            standard = snapshot.get('wire_pull_standard', {})
            operation = self._head_tail_cover_operation(standard, identity)
            if operation is None:
                if standard.get('version') == 17:
                    raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_FACE_REQUIRED')
                raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_BASE_REQUIRED')
            enabled = operation == 'install'
            committed_result = self.designer._phase6_committed_source_result
            candidate = api.edit_wire_pull_head_tail_flat_cover_source(
                snapshot, expected_snapshot=snapshot, identity=identity, enabled=enabled,
            )
            proposal, check, dimensions = self._head_tail_cover_view_source(candidate)
            scope = '預覽包外（未確認）' if enabled else '預覽撤除（未確認）'
            result = api.resolve_manufacturing_request(
                api.ManufacturingResolveRequest(input_snapshot=candidate),
            )
            pending = {
                'path': path,
                'source_sha256': digest,
                'snapshot': snapshot,
                'epoch': epoch,
                'identity': identity,
                'operation': operation,
                'enabled': enabled,
                'candidate': candidate,
                'proposal': proposal,
                'result': result,
                'dimensions': dimensions,
                'scope': scope,
                'check': check,
                'committed_result': committed_result,
            }
            if (self._mesh_selected_face != identity
                    or not self._head_tail_check_source_is_current(pending)):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED')
            self._head_tail_check_pending = pending
            self._sync_assembly_cover_actions()
            self._render_head_tail_flat_cover_candidate(result, dimensions, scope=scope)
            self._select(identity)
            if operation == 'install':
                self.status.set(head_tail_cover_preview_text(check.warning_code))
            else:
                self.status.set('封頭／封尾外貼蓋撤除預覽；尚未確認，來源未變。')
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError, RuntimeError) as exc:
            if self._head_tail_check_pending is not None:
                self.cancel_head_tail_flat_cover_check(announce=False)
            self.status.set(head_tail_cover_error_text(exc))
            return False

    def cancel_head_tail_flat_cover_check(self, *, announce=True):
        if self._head_tail_check_pending is None:
            return False
        self._head_tail_check_pending = None
        self._sync_assembly_cover_actions()
        import fold_designer_bridge as bridge
        bridge._phase6_render_committed_view(self.designer)
        if announce:
            self.status.set('已取消封頭／封尾外貼蓋變更預覽；專案來源未變。')
        return True

    def _confirm_head_tail_flat_cover_project(self):
        pending = self._head_tail_check_pending
        if pending is None:
            self.status.set('請先在組合體 3D 預覽封頭／封尾蓋變更。')
            return False
        try:
            if (self._assembly_face_mode.get() != 'cover'
                    or self._mesh_selected_face != pending['identity']
                    or not self._head_tail_check_source_is_current(pending)):
                raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED')
            candidate = api.edit_wire_pull_head_tail_flat_cover_source(
                pending['snapshot'], expected_snapshot=pending['snapshot'],
                identity=pending['identity'], enabled=pending['enabled'],
            )
            if candidate != pending['candidate']:
                raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED')
            proposal, check, dimensions = self._head_tail_cover_view_source(candidate)
            if check != pending['check'] or dimensions != pending['dimensions']:
                raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED')
            result = api.resolve_manufacturing_request(
                api.ManufacturingResolveRequest(input_snapshot=candidate),
            )
            if result.geometry != pending['result'].geometry:
                raise ValueError('WIRE_PULL_HEAD_TAIL_FLAT_COVER_SOURCE_CHANGED')

            self.controller.confirm_designer(candidate)
            self._head_tail_check_pending = None
            self.designer._phase6_input_snapshot.clear()
            self.designer._phase6_input_snapshot.update(deepcopy(candidate))
            self.designer._phase6_committed_source_result = result
            self._source_snapshot = deepcopy(candidate)
            self._source_epoch = self.controller.project_load_epoch
            self._draft_removed = tuple(proposal.removed)
            self.restore(candidate)
            self._mesh_selected_face = pending['identity']
            self._display(proposal, result, confirmed=True, keep_selected_face=True)
            self._sync_assembly_cover_actions()
            if pending['enabled']:
                self.status.set('已確認封頭／封尾平板蓋 CHECK；請另存專案。未授權正式 DXF 出圖。')
            else:
                self.status.set('已確認撤除所選平板蓋；保留來源已由 Engine 重播。')
            return True
        except (OSError, ValueError, TypeError, OverflowError, KeyError, RuntimeError) as exc:
            if self._head_tail_check_pending is not None:
                self.cancel_head_tail_flat_cover_check(announce=False)
            self.status.set(head_tail_cover_error_text(exc))
            return False

    def _preview_assembly_cover(self):
        if self._assembly_face_mode.get() != 'cover':
            self.status.set('請先選擇套蓋選面模式。')
            return False
        if self.designer._phase6_3d_display_mode != 'assembly':
            self.status.set('請先回到組合體 3D。')
            return False
        face = self._mesh_selected_face
        if face in (_HEAD_FACE, _TAIL_FACE):
            return self._preview_head_tail_flat_cover_check(face)
        if face == _LEFT_FACE and self._independent_frame.winfo_manager():
            return self.preview_independent_covers()
        controls = {_LEFT_FACE: self.left_cover_enabled, _RIGHT_FACE: self.right_cover_enabled,
                    _REAR_FACE: self.cover_enabled}
        target = controls.get(face)
        if target is None:
            self.status.set('請先選擇支援的實體蓋板面。')
            return False
        if self._face_selection_opening_draft == face:
            self._discard_blank_face_opening(face)
            self._face_selection_opening_draft = None
        target.set(True)
        return self.preview()

    def _on_press(self, event):
        self._press = ((event.x, event.y) if event.inaxes is self.axis and event.button == 1 else None)

    def _on_release(self, event):
        start, self._press = self._press, None
        if (start is None or event.inaxes is not self.axis or event.button != 1
                or abs(event.x-start[0]) > 4 or abs(event.y-start[1]) > 4):
            return
        from mpl_toolkits.mplot3d import proj3d
        import numpy as np

        projected_x, projected_y = self.axis.transData.inverted().transform((event.x, event.y))
        inverse_projection = np.linalg.inv(self.axis.get_proj())
        clip_near = tuple(float(np.asarray(value).reshape(-1)[0]) for value in
                          proj3d.inv_transform(projected_x, projected_y, -1.0, inverse_projection))
        clip_far = tuple(float(np.asarray(value).reshape(-1)[0]) for value in
                         proj3d.inv_transform(projected_x, projected_y, 1.0, inverse_projection))
        direction = tuple(start - end for start, end in zip(clip_near, clip_far))
        geometry = self._geometry
        snapshot = self.controller.committed_snapshot()
        if snapshot.get('wire_pull_standard', {}).get('version') in (19, 21, 22, 27):
            if self.designer._phase6_3d_display_mode != 'assembly':
                return
            try:
                self._require_current_source()
                identity = api.pick_wire_pull_three_independent_cover_face(snapshot, geometry, clip_far, direction)
                part = api.wire_pull_three_independent_cover_selection_part(snapshot, geometry, identity)
                if self.designer.final_scene_view.pick_visible_part(event) != part:
                    identity = None
                self._select(identity if identity == _LEFT_FACE else None)
                self._three_selected_cover = identity[1] if identity and identity[0] == 'left_independent_cover' else None
                self.independent_cover_remove_id.set(self._three_selected_cover or '')
                if snapshot['wire_pull_standard']['version'] == 19:
                    key = self._three_selected_cover or ''
                    previous = self._three_pair_rows.get(key)
                    self.independent_fixed_id.set(key)
                    self.independent_fixed_bounds.set(','.join(map(str, previous[1])) if previous else '')
                    self.independent_fixed_rotation.set(str(previous[2]) if previous else '')
                version = snapshot['wire_pull_standard']['version']
                if version in (22, 27):
                    self.status.set(('已選取蓋板，可預覽撤除。' if version == 22 else '已選取保留的蓋板。')
                                    if self._three_selected_cover else '請選取實體蓋板外皮。')
                elif identity == _LEFT_FACE:
                    self.status.set('已選箱身左面；可預覽補裝缺少的蓋板。')
                else:
                    self.status.set('已選取蓋板：' + self._three_selected_cover if self._three_selected_cover else '請選取實體蓋板外皮。')
            except (TypeError, ValueError, KeyError):
                self._select(None)
                self._three_selected_cover = None
                self.independent_cover_remove_id.set('')
                self.independent_fixed_id.set('')
            return
        try:
            identity = api.pick_wire_pull_selectable_face(geometry, clip_far, direction)
        except (TypeError, ValueError):
            identity = None
        if self.designer._phase6_3d_display_mode != 'assembly':
            return
        hit_part = self.designer.final_scene_view.pick_visible_part(event)
        render_part = api.wire_pull_selectable_face_render_part(geometry, identity) if identity else None
        if hit_part is None or hit_part != render_part:
            identity = None
        if self._assembly_face_mode.get() == 'cover':
            self._select(identity)
        else:
            self._select(identity, activate_rear=True, activate_right=True, activate_left=True,
                         activate_head=True, activate_tail=True)
        if identity == _REAR_FACE:
            self.status.set('已選取箱身後面；可預覽所選面蓋板。' if self._assembly_face_mode.get() == 'cover' else '已選取箱身後面；輸入開口 U/V 範圍後可預覽。')
        elif identity == _RIGHT_FACE:
            self.status.set('已選取箱身右側；可預覽所選面蓋板。' if self._assembly_face_mode.get() == 'cover' else '已選取箱身右側；輸入右側 CUTTING U/V 範圍後可預覽。')
        elif identity == _LEFT_FACE:
            self.status.set('已選取箱身左側；可預覽所選面蓋板。' if self._assembly_face_mode.get() == 'cover' else '已選取箱身左側；輸入左側 CUTTING U/V 範圍後可預覽。')
        elif identity == _HEAD_FACE:
            self.status.set('已選取封頭上面；輸入開口 U/V 範圍後可預覽。')
        elif identity == _TAIL_FACE:
            self.status.set('已選取封尾下面；輸入開口 U/V 範圍後可預覽。')
