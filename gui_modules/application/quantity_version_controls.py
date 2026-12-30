"""Quantity presentation delegates edits to the existing version owner."""
from dataclasses import dataclass
import logging
import tkinter as tk
from tkinter import ttk, messagebox


@dataclass
class QuantityVersionControls:
    frame: object
    versions: object
    count_var: object
    totals_var: object
    ports: object
    refreshing: bool = False

    def refresh(self):
        payload = self.ports["snapshot"]()
        if payload is None:
            self.frame.pack_forget()
            return
        self.refreshing = True
        try:
            self.versions.delete(*self.versions.get_children())
            rows = payload["versions"]
            for index, row in enumerate(rows, 1):
                self.versions.insert("", "end", iid=row["version_id"],
                                     values=(f"孔型版本 {index}", row["piece_count"]))
            selected = payload["selected_version_id"]
            self.versions.selection_set(selected)
            self.versions.focus(selected)
            self.count_var.set(str(payload["selected_piece_count"]))
            self.totals_var.set(
                f'版本數：{payload["version_count"]}    總件數：{payload["total_piece_count"]}'
            )
        finally:
            self.refreshing = False

    def select(self, event=None):
        ids = self.versions.selection()
        payload = self.ports["snapshot"]()
        if not self.refreshing and payload and ids and ids[0] != payload["selected_version_id"]:
            self.ports["select"](ids[0])
            self.refresh()

    def add(self):
        self.ports["add"]()
        self.refresh()

    def delete(self):
        payload = self.ports["snapshot"]()
        if not payload["can_delete_selected"]:
            messagebox.showinfo("孔型版本", "至少保留一個孔型版本", parent=self.frame)
            return False
        confirmed = messagebox.askyesno("刪除孔型版本", "刪除目前選取的孔型版本？", parent=self.frame)
        result = self.ports["delete"](confirmed)
        self.refresh()
        return result

    def edit_holes(self, role):
        try:
            return self.ports["holes"](role)
        except ValueError as exc:
            # A Receiving quantity session without a common box needs explicit
            # initialization; do not leak an uncaught Tk callback traceback.
            logging.getLogger(__name__).warning("Quantity hole editor rejected: %s", exc, exc_info=True)
            detail = str(exc)
            if detail == "目前未連接既有 Hole Editor":
                guidance = "目前無法開啟孔位編輯器，請重新開啟折彎設計畫面後再試。"
            elif detail == "共用箱體尚未初始化":
                guidance = "共用箱體尚未初始化，請先完成共用箱體設定。"
            elif detail == "目前不是數量模式":
                guidance = "目前不是數量模式，請切換至數量模式。"
            elif detail.startswith("孔型版本不存在"):
                guidance = "所選孔型版本已不存在，請重新選取版本。"
            else:
                guidance = "孔位編輯來源無效，請核對共用箱體與選取的孔型版本後再試。"
            messagebox.showwarning("孔位編輯未開啟", guidance, parent=self.frame)
            return False

    def commit_count(self, event=None):
        try:
            self.ports["count"](self.count_var.get())
        except ValueError as exc:
            logging.getLogger(__name__).warning("Quantity count update rejected: %s", exc, exc_info=True)
            detail = str(exc)
            if detail == "件數必須為正整數":
                guidance = "件數必須為正整數，請重新輸入。"
            elif detail in ("QUANTITY_VERSION_SOURCE_DRIFT", "QUANTITY_VERSION_SELECTED_ID_DRIFT", "QUANTITY_VERSION_CHANGED_DURING_VALIDATION", "QUANTITY_VERSION_COMMITTED_SOURCE_DRIFT"):
                guidance = "孔型版本來源已變更，請重新選取版本後再修改件數。"
            elif detail in ("目前不是數量模式", "QUANTITY_VERSION_SOURCE_REQUIRED"):
                guidance = "目前數量模式來源無效，請重新選取數量模式。"
            elif detail.startswith("不能輸出 DXF："):
                guidance = "有孔型版本的封頭或封尾孔位越界或失效，請核對各版本孔位後再修改件數。"
            else:
                guidance = "件數未能更新，請核對目前孔型版本及輸入件數後再試。"
            messagebox.showwarning("件數未更新", guidance, parent=self.frame)
            self.refresh()
            return False
        self.refresh()
        return True


def build_quantity_controls(parent, ports, *, embedded_endcap=False):
    frame = ttk.Frame(parent)
    buttons = ttk.Frame(frame)
    buttons.pack(fill=tk.X)
    tree = ttk.Treeview(frame, columns=("version", "count"), show="headings", height=3, selectmode="browse")
    for key, label, width in (("version", "孔型版本", 140), ("count", "件數", 70)):
        tree.heading(key, text=label)
        tree.column(key, width=width)
    tree.pack(fill=tk.X)
    count = tk.StringVar(master=frame)
    totals = tk.StringVar(master=frame)
    controls = QuantityVersionControls(frame, tree, count, totals, ports)
    ttk.Button(buttons, text="－孔型版本", command=controls.delete).pack(side=tk.LEFT)
    ttk.Button(buttons, text="＋孔型版本", command=controls.add).pack(side=tk.LEFT)
    row = ttk.Frame(frame)
    row.pack(fill=tk.X)
    ttk.Label(row, text="件數").pack(side=tk.LEFT)
    entry = ttk.Entry(row, textvariable=count, width=8)
    entry.pack(side=tk.LEFT)
    entry.bind("<Return>", controls.commit_count)
    entry.bind("<FocusOut>", controls.commit_count)
    controls.count_entry = entry
    for role, label in (("head", "封頭孔"), ("tail", "封尾孔")):
        if embedded_endcap:
            ttk.Label(row, text=label).pack(side=tk.LEFT, padx=(5, 0))
            ttk.Button(row, text="編輯",
                       command=lambda role=role: controls.edit_holes(role)).pack(side=tk.LEFT)
        else:
            ttk.Button(row, text=label,
                       command=lambda role=role: controls.edit_holes(role)).pack(side=tk.LEFT)
    ttk.Label(frame, textvariable=totals).pack(anchor="w")
    tree.bind("<<TreeviewSelect>>", controls.select)
    return controls
