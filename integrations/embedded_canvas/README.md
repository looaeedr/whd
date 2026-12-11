# WHD 加速畫布 (Windows x64 隔離原型)

此分支不取代 WHD、CADCraft 或 DXF 入口。原 Tk GUI 上的拉線箱標準組合體（保存來源 v1／v4／v5）工具列可以選「加速畫布試用」，在既有畫布區內顯示同一份已確認的 Engine DrawingScene 和世界實體三角網格。內部選板只改觀看焦點，不送出製造動作；需要開口、套蓋、CADCraft 或其他原 3D 選面操作時，先「切回原畫布」。原程式仍持有專案與操作狀態。

## 本機隔離試用

- Windows x64、已安裝的 Evergreen WebView2 Runtime、Node/npm、Windows .NET Framework 4.x 的 x64 C# 編譯器。
- 只把官方 NuGet `Microsoft.Web.WebView2` **1.0.2210.55** 解壓到工作區，只使用 SDK 提供的型別和 loader；不需安裝 SDK，也不在 WHD 啟動時下載任何東西。產品部署前另行更新與審查 SDK 版本。
- 在此資料夾執行 `powershell -File .\build.ps1 -SdkRoot <解壓後的SDK資料夾>`。只在目前 PowerShell 行程設定 `$env:WHD_EMBEDDED_CANVAS_ROOT=(Resolve-Path .\dist).Path`，再以該 shell 啟動原 WHD。
- 未設定該環境變數時完全不出現試用按鈕；Linux 不啟用。工具啟動失敗、WebGL 不可用、切換專案或進入非組合狀態時回到原畫布。
- 組合視圖的 2D/3D 不重解算、不更改 Project 或 DXF。WebView2 以本機虛擬來源讀取暫存場景，不開 LAN/HTTP 埠、不載入 CDN、不需要瀏覽器帳號。前端唯一傳回訊號是啟動成功／失敗。結束時收回本次宿主與暫存。
- 不追求取代原編輯工作流：目前試用的是檢視、拖曳旋轉、縮放、板件高亮、切換展開和隱藏板件。相機及顯示狀態不寫入專案，換來源時需重新啟用。

## Native Vault pilot

The existing Assembly panel also offers the opt-in preview for a saved standard
Vault project. It consumes the matching visible drawing and mesh from the
native assembly render, not a second geometry calculation. Unsupported sheet
identities, diagnostics, an unfinished edit, or a changed project keep or
restore the original canvas. Saved Receiving Set/Bay assemblies use the same opt-in button. The original
selector retains ownership, and changing the active Set/Bay closes the preview.
Quantity mode or a Receiving assembly without a verified Set/Bay source stays
on its original renderer. Display-only EAR/PAD have no selectable 2D drawing.

Focused Windows verification after building and setting the environment
variable above:

    python tools/quick_test.py --test tests/test_prototype_embedded_vault_r5.py --test tests/test_prototype_embedded_wire_pull_canvas.py
