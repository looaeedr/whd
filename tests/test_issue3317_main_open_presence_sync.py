"""A live non-V Designer must join the project loaded through Main."""
import os
import tkinter as tk
from tkinter import filedialog

import pytest

import gui
from phase6_project_file import read_project


def test_main_open_keeps_live_designer_presence_synchronized(tmp_path, monkeypatch):
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        pytest.skip("native WHD GUI requires a real Tk/Xvfb display")
    root = tk.Tk()
    root.withdraw()
    path = tmp_path / "presence.p6fold"
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_: str(path))
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_: str(path))
    try:
        main = gui.BoxCalculatorGUI(root)
        main._apply_existing_parts_from_fold_workspace(["box_body", "head", "tail"])
        designer = main.open_original_fold_designer()
        root.update()
        main.project_save_as_button.invoke()
        main.project_open_button.invoke()
        root.update()
        assert main.fold_designer_app is designer
        assert designer.remove_part("tail")
        root.update()
        assert set(designer.designer_workspace.available_parts) == {"box_body", "head"}
        assert set(main._phase6_current_existing_parts()) == {"box_body", "head"}
        main.project_save_as_button.invoke()
        assert set(read_project(path)["snapshot"]["existing_parts"]) == {"box_body", "head"}
    finally:
        root.destroy()
