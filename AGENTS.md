---
whd_doc_role: CURRENT
whd_contract: agent-startup-process
whd_canonical: null
whd_schema: WHD_DOC_META_V1
---

# WHD 開發與本地整合規則

## GUI 僅負責操作／輸入，製造唯一由引擎 API 負責硬閘門 `GUI_ENGINE_API_OWNERSHIP_HARD_GATE_V1`

- **所有箱型／所有功能，不限門板**：金庫型、受電箱、每個實體板件、數量／套／連／Bay、孔、折、截角、組合、2D、3D、DXF 及 Save→Reload 都適用。GUI（`gui.py`、`gui_modules/`、`fold_designer_bridge.py`、`phase6_*.py`）只負責操作者輸入、欄位型別／格式檢查、操作選取、API 呼叫、結果／錯誤呈現；不得持有任何製造公式、成品尺寸推導、板件身分判定、展開孔位／折彎補償、DXF 製造或第二份 canonical geometry。
- **唯一單向鏈**：GUI → immutable request/PartSpec/Context → Engine 公開 API（或經驗證的外部 Worker operation）→ Family/Topology/Policy/Certified Registry → canonical FinalScene／實體板件／製造結果 → GUI 顯示。Engine 不得反向依賴 GUI/Tk；GUI 不得呼叫 `ae_engine.ae.export_*`、私有 `sheetmetal_*`、`ezdxf`、製造計算或未認證的 fallback。
- **缺 API 就回引擎補，不讓 GUI 製造**：先實作 Engine API、schema、capability 與定向測試；未完成時 GUI 明確顯示 unsupported/error，不能自推答案或將預覽當作出圖。金庫型／受電箱的每個功能都要能由 API request→response 測試證實；`feature_catalog`、33 組功能盤點、內部 helper、UI 操作存在，不等於已接線／已獲製造授權。資料來源權威仍由 CURRENT 07、Factory Policy、Certified Registry、基準檔負責。
- **PR 硬閘門**：`tools/gui_engine_api_boundary_gate.py` 對 exact base→head 變更做 AST 反向依賴、GUI 引擎私有 import、低層 DXF、製造函式與製造數值計算的新增違規檢查；`.github/workflows/whd-gui-engine-api-boundary.yml` 執行 CI 與負向案例測試。既有違規先阻止新增、逐步遷回引擎；這個靜態門檻**不保證所有語意違規都會被掃到**，必須搭配 Engine contract／Save→Reload／2D／3D／DXF 測試及 review。
- **平台不可繞過條件**：GitHub `localX` Ruleset 需將 `GUI Engine API Ownership Gate` 設為 required status check，禁止 PR 以外直接推送；未設定前只能宣稱 CI 運作，不得宣稱受 GitHub 分支保護強制。治理照常先合 `localX`，正式 X 仍需當次 `/推推`。
- **唯一 CURRENT 架構規範**：`個人AI檔案庫/第二層_專案與SOP/04_WHD鈑金展開幾何引擎規範.md`；`HEADLESS_API.md` 只是 REFERENCE API 說明。
- **WHD API／製造必讀 `CADSPLIT_WHD_API_REFERENCE_READ_GATE_V1`**：涉及 **WHD API、Engine、Family、金庫型、受電箱、Bridge、CADSplit、製造／DXF 出圖或版本相容性**，施工前從同一 GitHub `localX` SHA **先讀** `個人AI檔案庫/第二層_專案與SOP/04_WHD鈑金展開幾何引擎規範.md`（唯一 CURRENT）**全文**，再讀 `docs/integrations/WHD_CADSplit_API_架構與權威整合_REFERENCE_v5.1.md`（REFERENCE）**全文**；不能只讀摘要。**使用者規範優先，REFERENCE 不得取代 CURRENT／Registry；CADSplit 現有程式缺陷不能改寫產品規則。** 每次施工前於 `SOURCE_READ_EVIDENCE` 說明 repo/ref／**完整 Git commit SHA**、文件路徑與**相關章節**、受影響程式及**權威判斷**；未讀／衝突則 `SOURCE_READ_PRECONDITION_FAILED`，不得宣稱已核對或施工。沿用 `SOURCE_READ_BEFORE_MUTATION_V1`，無新 SOP、收據或 CI。
- **安裝版 WHD Worker／EXE 退役硬閘門**：2026-11-01 起，`integration_cli/cadsplit_worker.py` 只保留 source-only fail-closed wire boundary；禁止恢復 `WHD-Engine.exe` packaging、`--installation-id`、`_private_installed`、DPAPI/HMAC installer custody 或 public installed certification。舊 #2375/#2381/#2382 與 Git history 只能作 HISTORICAL evidence；若未來重新需要外部 executable/installer，必須有新的明確使用者決策、CURRENT owner 與 exact-SHA 驗收，且只能消費 WHD Engine 公開 API。


## 批次修改 → 本地定向測試 → 單次完整 PR CI `BATCHED_FAST_FEEDBACK_THEN_CANONICAL_CI_V1`

- 同一個 Bug 或可獨立驗收的小功能，先完成**同一批**相關程式、真正的 RED 重現與最小修復，確定需要的單元、GUI、DXF/Save→Reload、製造測試；用 `tools/quick_test.py` 在**實際有權操作的工作區**跑定向 RED→GREEN，必要時做受影響模組整合驗證，通過後原則上**一次 commit／push／PR 提交候選**，再交 GitHub 跑**一輪 exact HEAD 完整必要驗收**。不得每改一個檔就先丟一次完整產品 CI；若新 SHA 是 CI 失敗修正，仍須新 SHA 的完整必要 CI，不沿用舊 GREEN。
- Windows 使用者可在自己的 `Z:\localX` 執行 `WHD_quick_test.bat --test tests/test_example.py::test_case`，或在已修改測試檔時 `WHD_quick_test.bat --auto`；`--auto --test <真實 node-id>` 會合併自動找到的全部修改測試和明確指定的測試，不得以後者覆蓋前者；雲端/GitHub 施工者在**合法已授權的雲端執行器**用 `python tools/quick_test.py --test ...`。沒有真正執行就標 `TARGETED_NOT_RUN`，不得把命令產生、`--dry-run` 或 CI 之外的結果冒充實測；這**不**授權 AI 讀取／操作 Windows、DC、RC 或任意本機 shell。未指定可判斷 BUG 的測試時 fail-closed `NEEDS_EXPLICIT_TEST`，先補真重現。
- `tools/quick_test.py` **只選擇和執行本地 pytest**，保留 `tools/change_test_profile.py::build_fast_feedback` 的原有安全選路，不做 git add、commit、push 或製造資料修改；禁止本地測試綠燈取代 GitHub `WHD Product Regression`、治理獨立安全閘門、exact SHA／PR 與必要 Windows 人工驗收。
- 一般產品 PR 的唯一**完整產品回歸主入口**仍是 `.github/workflows/whd-product-regression.yml`，現行 18 分片及所有 canonical selectors 必跑，不使用過期「42+1」歷史清單削減現有測試。歷史舊四套專項不再列為現行開發流程的盤點、遷移或合併前置。現行產品 PR 只以 `WHD Product Regression` 作為完整產品回歸主入口，必須覆蓋 root Python、`integration_cli/**`、幾何／GUI、製造來源基準與依賴變更；治理、安全與正式發布的必要獨立閘門仍保留，完整 canonical 製造驗收不可縮減。
- 現有 `cancel-in-progress: true` 只取消**同一 PR 的舊 head**，不取消其他 PR；既有 `setup-python cache: pip` 與 Xvfb 安裝探測沿用，不另建快取系統。提交前盡量成批完成 RED→GREEN 減少被取消的完整回歸與重複環境建立。
- CI RED 立即定位 failed node，留在同一 Issue／PR 做定向回修；CI GREEN 經 scope、exact SHA、base drift、mergeable 核對後直接安全合併遠端 `localX`、回讀與原 Issue 收尾，不把「等下一步指令」當停止理由。正式 `X` 只由當次 `/推推` 發布；本機 `Z:\localX` 是否同步、GUI/UAT 是否已做均按真實證據回報。

## 日常施工來源硬閘門 `LOCALX_DEVELOPMENT_SOURCE_AUTHORITY_V1`

- **唯一日常施工與治理修改基準是 GitHub `localX`**：啟動時明確取得 `ref=localX` 的最新 HEAD，讀同一 HEAD 的 `AGENTS.md`／CURRENT Skill／產品程式與規格。新工作分支從此 HEAD 建立，既有分支先核對與最新 `localX` 的差異；產品／治理 PR 的 base 預設 `localX`，通過 exact SHA CI 後合回 GitHub `localX`。
- `X=cleanup/2d-3d-sync` **只在正式發布、發版前比較及其受信任 gate 查核時讀取**；X 的舊 `AGENTS.md` 不得覆蓋 `localX` 的施工／技能／環境選路。X-only 提交不得默默 merge、rebase 或複製到 `localX`。沒有當次 `/推推` 不可發布 X。
- GitHub repository default `main` 是歷史分支；GitHub fetch/search 未指定 ref 或無法證明所讀分支／HEAD 時不能當成施工證據，必須重讀 `localX`。使用 CoreELEC/RC/DC 不是因為 `localX` 需要本機 checkout，而只在當次使用者明確選擇對應裝置與操作並通過外部核准時採用；一般 `/派工`、BUG 修復、QA、治理改動不探測 CoreELEC。
- 舊 `NON_PRODUCT_GOVERNANCE_DIRECT_X` 僅供歷史事件分類；現在治理變更也先走 `localX`，不因治理白名單繞過正式 X 的當次 `/推推`（使用者驗收與發布授權）或受信任發布閘門。

- **Draft 開發階段與最終驗收分級（#3721）**：僅 `localX` Draft 產品 PR 跑既有 exact HEAD 定向／治理檢查，Canonical Product Regression 明確維持未通過；完成開發後由執行者標記 Ready for review，該事件啟動同一 exact HEAD 的原 18 分片、完整 JUnit、52 項 CPR/AC 與所有必要 CI。再有新 SHA 仍需該 SHA 完整驗收。禁止把 Draft 跳過分片當作 GREEN／合併依據；正式 X 不採 Draft 快速路徑，仍依原發布硬閘門。既有合法 GREEN 重用之嚴格條件不變。

## 【不得違反】GUI／CADSplit 製造資料／製造／輸出責任鏈

`GUI／CADSplit 操作來源（來源可不同、Engine 契約相同） → WHD 公開 Engine API〔Family／Policy／Topology／Set-Bay（需要時）〕 → PartSpec／FinalScene → 同源 2D／3D／DXF → 正式驗證`

**五條不可違反的硬規則（使用者 2026-11-02 確認）**
1. **唯一製造權威**：GUI／CADSplit 只提供操作或來源資料，**絕不可自行決定製造幾何**；製造由 WHD Engine 負責。
2. **唯一製造結果**：同一 Family、Part、Operation 與等價可信來源，在同版 Engine 必須使用**相同適用公開 API 契約與 canonical 製造結果**；不可依 caller 分流。
3. **箱型差異只在 Engine**：Family／Policy／Topology／正式 Registry 決定金庫型、受電箱差異；**GUI、CADSplit、Bridge 禁止第二套公式／製造出口**。
4. **Set/Bay 按需存在**：涉及多盤或裝配的實體 Set／Bay 拓樸及身份由 Engine 管理；**獨立單板件不需也不得被強迫建立 Set/Bay**。
5. **輸出不可分裂**：2D、3D、DXF 必須由同一 canonical FinalScene／核准等價製造幾何衍生，**不可各算各的**；驗證幾何、來源、DXF Save→Reload／reopen（依操作適用範圍）。

- **新增箱型同一套工作區／製造模型**：依 CURRENT 04 §1.1，任何新增或改接的箱型（含拉線箱）須接既有主畫面箱型選擇、板件工作區、專案控制器及適用的公開 Engine／PartSpec／FinalScene 製造鏈。2D、截角／避空、3D、DXF 同源，只在 Engine 的 Family／Topology／Policy／Registry 擴充真差異。另開專用工作區、複製模型或製造路徑、只加選單／改旗標、以舊箱型 fallback 或解除資格拒絕冒充共用，一律不得驗收或合併。須附真主工作區、Save→Open、同源幾何與既有箱型不退化證據；詳見 CURRENT 04。

**PartSpec 是製造資料契約而非固定呼叫時序。** 它可以由公開 API 接收為已確認輸入，也可以由 Engine 依來源、Family／Policy 解析建立；上方為**責任鏈，不是強制 API 先被呼叫、PartSpec 才能建立的執行順序**。單板和 Set/Bay／批次／NFB 按操作使用既有適用的公開 API，不強迫全用一個函式。合法板件逐件製造與驗證，缺資料逐件報錯，整套完整性再由 Engine 核對 Set/Bay／BOM／裝配。現行 source-only external CLI 的未認證拒絕維持，不能用它否決已具備的正式 Python Engine API，也不得繞過其資格保護。

**資料提供者：** GUI 收操作／Project；CADSplit 收原 DXF／CSV／尺寸／孔位／來源關聯與已確認設定。**唯一製造者：** WHD Engine 公開 API＋Family／Policy／Topology。**同源輸出：** 2D／3D／DXF 依 Engine canonical 結果，GUI／CADSplit 只呈現或操作輸出，不能自製幾何。以上是 AI 庫 04 CURRENT 強制規則；未實測雙來源等價 Request、DXF reopen、失敗隔離，不得宣稱 CADSplit 全面打通。


**真孔來源再硬化（#3654）**：製造候選不得把無身分的世界座標當 Head/Tail 孔源。公開 `verify_saved_vault_endcap_pivot_world_sources` 強制同一 `AssemblyScenePart` 的 CUTTING 基準孔身分、保存/重開見證、實際 Final Material 穿孔及 `build_joint_world_geometry` 正反 WorldSkin 四點 UV 投影；頭尾、左右、保存後孔源漂移、包外內偽世界軸均拒絕。回傳 `VERIFIED_ENDCAP_SOURCE_ONLY` 且 `manufacturing_authorized=False`；不代表實體銷行程、後鈕片、門縫或正式 DXF 放行。詳見同專案 REFERENCE。


**#3654 已存 AssemblyIntent／Joint／CornerType occupancy 來源硬閘門（本次退修）**：唯一信任根是有預期 SHA-256 的真 \`.p6fold\` Save/Open；舊 API caller 提供的 \`AssemblyScenePart\`／板厚／CUTTING／WorldSkin／世界 tuple 都只可比對，不是保存源。本候選可驗的是「未編輯的 legacy 預設」及與真 Engine 對照一致的 **INSERT_OVERLAY**；已存 **INSERT** 須使用 native \`resolve_endcap_occupied_height_offset\` 產生的向內 T 佔用，現有 legacy WorldSkin 少了該來源投影，必須拒絕 \`VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED\`；**WRAP_OVERLAY** 的真料形狀與舊候選不同、孔可能只是畫圈，亦同樣拒絕；自訂／手工 Corner、未證實的保存 Joint 覆寫不得藉讀檔自動 normalization 掩蓋。先讀存檔原 Joint provenance，再用既有 \`edge_relation_for_part\`、\`corner_policy_from_payload\`、\`resolve_endcap_occupied_height_offset\` 核對；不得新增固定 ±2 mm 或 bbox 例外。INSERT_OVERLAY 的採用只代表真孔來源投影，不代表銷長／開闔／加工授權。原合法 DXF、門與封頭尾不動，\`manufacturing_authorized=False\`。

## 金庫型外門 2 mm 後鈕片／Ø6 栓軸／四邊門縫硬閘門 `VAULT_DOOR_PIVOT_FIT_HARD_GATE_V1`

- **已確認機械語意**：外門關閉後正面**外皮**與箱體前框正面外皮齊平；上／下／左／右各留 **3.5 mm**。用 W/H/D/FW 成形包外、真實 Fold/BEND 和 T 算成品門外框／平面，不以展開料外框、中面或原孔位推定門的裝配位置，也不得為了湊孔位移動整片門。
- **後鈕片不是門板 T**：外門**內側另有 2 mm 後鈕片**，佔掉上門 **Ø8.5**（使用者也允許 Ø8.4）孔徑的一側；配 **Ø6 栓子**，有效孔徑 `8.5−2=6.5`（選 Ø8.4 則6.4），下門孔與封頭／封尾配對孔是 **Ø6.4**。上孔仍為真 Ø8.5 CUTTING，不得改切 Ø6.5。
- **先對栓軸、不是孔對孔**：世界座標箱體中心原點，X 右／Y 上／Z 前；後鈕片從**內側 −Z**佔上孔時，為將 Ø6 栓子置於剩餘孔寬中央，`Z(上門大孔圓心)=Z(栓軸)−1 mm`，下門孔與封頭／封尾配對孔才應沿栓軸 X/Z 同軸。上孔大圓心與栓軸 **不能直接重合**；原基準封頭尾的 `Z=66` 只是**候選來源數值**，不是通用設計常數或認證加工基準。
- **Engine 唯一所有權與硬拒絕**：候選只由公開 `ae_engine.manufacturing_api.project_vault_door_pivot_candidate` 計算，接受 Head/Tail 世界孔位候選、真實折邊與門尺寸；**tuple 座標不是實體來源證明**，超出 W/H/D 成形包外（如 H550 卻 Y=±400）立即拒絕；即使坐標在包外內也須另由真實 Head/Tail WorldSkin／CUTTING 特徵回查來源。輸出只可為 `UNVERIFIED_ASSEMBLY_CANDIDATE`、`manufacturing_authorized=False`；頭尾軸不共線、四縫不符、表面不齊平、2 mm 佔孔方向錯、上孔與栓軸誤同心、孔超出材料／直徑不容 Ø6 均須拒絕。 `require_vault_door_pivot_manufacturing_qualification` 對候選一律 fail closed；**禁止把候選座標直接寫回原基準、Project、CUTTING/DXF 或宣稱可加工**。
- **正式放行證據**：另由真正同源 Engine 外門／封頭／封尾／後鈕片／Ø6 栓子成形實體驗上下穿銷、可轉動／不干涉、真四邊 3.5／正面齊平、Save→Reload、2D／3D 與正式 DXF 真寫出重開；未達成仍為未認證候選，不得讓 GUI/CADSplit 另開計算或略過 gate。詳見 AI 庫 04 CURRENT 的同名條款及 `docs/manufacturing/vault-door-pivot-fit-2mm-6mm-reference.md`。與其他 Family、既有無此候選的 DXF 匯出無關。

## WHD 3D 一律以成形包外尺寸為基準硬閘門 `WHD_3D_OUTSIDE_DIMENSION_HARD_GATE_V1`

- **所有 3D 處理都必須使用「包外」尺寸基準**：適用全部 Family／實體板件及獨立單片、折後 3D、第一折／第二折、組合定位、接合面／干涉／碰撞、尺寸顯示與 3D 幾何驗收。所謂「包外」是**折彎成形後由外側實體表面量測的尺寸**，不是展開料長、板厚中性面、折線中心距，也**不是** `WRAP` 外側包覆或 `OVERLAY` 貼外；不可因本閘門自動啟用或改變任何 Joint／Corner 模式。
- **正確的資料順序**：依操作者及 Family／Assembly／Joint 的真實來源先確認整體包外 W/H/D/FW，再由 Engine 判定該實體板件**自己的成形包外尺寸**；以當下真正存在的 Fold／BEND Topology 和板厚 T，沿用 CURRENT 07 的既有包外↔料尺寸轉換及真正的折彎幾何，建立同源、有厚度且材料連續的 3D 實體。**3D 最終外表面／外包絡須對應成形包外**，不得把 material `len` 直接當包外，也不得在料長、3D 位移或顯示階段重複加減 T。
- **封頭尾外高與裝配定位必須同源**：依 CURRENT 07 §3.3 與 Engine 已解析的各端 CornerType，純嵌入（INSERT）外占 0T，貼外（OVERLAY）與嵌入貼外（INSERT_OVERLAY）各占 1T。箱身實高 = 整體包外 H − 上端外占 − 下端外占。純嵌入封頭／尾的外皮須各對齊箱身端緣，厚度朝內；貼外或嵌入貼外須保持原外占。組合顯示、接觸／干涉與回折驗證共用同一 Engine 定位，不准用縮箱身、改 CUTTING／BEND 或渲染位移掩蓋錯誤。真來源回歸須分別量箱身、兩端板皮與整體包外，涵蓋上下均嵌入、均貼外、均嵌入貼外及上下不同；例如 H600/T2 的純嵌入箱身和包外均須為 600 mm，不得變成 596 或 604 mm。
- **對話尺寸語意不得改寫**：GUI／操作者 W/H/D/FW 已定義為包外；使用者討論折邊只說「折 15／16／25」而未特別指定包外時，仍依 CURRENT 07 視為**料尺寸**，須由真正的折彎拓樸轉換成其對應的成形包外尺寸。不能藉「3D 一律包外」將使用者說的料 15 偷改成包外 15。
- **折後驗證不可偷換基準**：涉及 V 型斜接、折序、接縫與穿透時，必須根據同一片真實板料及有限 BEND，使角料隨第一、第二折實際移動，再於成形包外的實體座標系檢查兩個切面、剩料、接觸和穿透；不得用各自獨立的靜態折邊、無厚度表面、只改 X/Y 標籤、錯誤補償或展開料長冒充已核對的 3D 包外密合。
- **來源不明即拒稱驗證完成**：查不到 Engine／CURRENT 07 對該板件的包外、料長、T 或 Fold／BEND 轉換依據時，標 `3D_OUTSIDE_DIMENSION_UNVERIFIED`，具體指出缺項；不得自行猜補償、改尺寸或宣稱 3D 已折後密合。此閘門約束 **3D 建模與驗收的基準**，不額外要求 CAM／實體試折作為模型分析的前提，也不憑文字直接解鎖正式加工 DXF。
- **唯一語意權威**：`個人AI檔案庫/第二層_專案與SOP/07_Phase6尺寸語意與標準截角母規則.md` §0–2 及 `04_WHD鈑金展開幾何引擎規範.md` 的同源 Engine／FinalScene、實體外包絡規則。此文字閘門不授權 GUI、3D renderer 或測試自行建立第二套補償／幾何公式。

## 同片折彎接合與干涉驗收硬閘門 `WHD_SAME_SHEET_BEND_SOLID_GATE_V1`

- **先確認同片、同一道有限 BEND，再驗成形實體。** 同一物理板件經這道折線相鄰的折面，分別加厚時在正常接合區重合，只是建模中間結果。同一片料的折彎接合須成為連續、只計一次的實體；不得用中間重合面積／體積單獨判退、扣留肉或反推截角。不能用「同片」或「相鄰」一律略過檢查。
- **缺同源接合或最終碰撞證據，不得驗收／合併所涉幾何變更。** 驗證原 CUTTING、有限 BEND、原切邊及留肉對應，量實體成形包外，分別檢查折端接合區之外的自穿透、同片非相鄰區和不同物理板件的真實干涉；合法貼合另列。真實正反例都要驗，不能只驗中間探針、畫面或整體包框，也不能關閉掃描、放寬容差或把已含厚度的實體再次加厚。
- **尺寸與執行權威**：AI 庫 CURRENT 07 §5.3、CURRENT 04 同名硬閘門、`phase6-corner-3d-model-integrity` 技能。未驗保持未驗定或既有 CHECK／出口限制。本閘門不新增加工資格、不變更正式 DXF/CNC 出口。

## WHD 既有板件原樣繪圖硬閘門 `WHD_EXISTING_PART_AS_IS_DRAWING_GATE_V1`

- **適用情境**：使用者只要求「畫出／給我看／對照」WHD 既有箱型的板件（封頭、封尾、箱身、中隔、門、底板、內門等）及折邊、截角、孔位，交付的是 **Engine 同源的原樣視圖**，不是自由設計、猜形狀或加工圖。**先區分「一般既有板件」與「指定某個實際工件」**，不得一律要求使用者提供 Project。
- **一般既有板件，不要求 Project**：只要問 WHD 原有的某種板件、未指明實際工件／專案，直接選定該箱型／Family，經 **WHD 現有公開 Engine／Family／Policy** 建立或解析該板件 canonical PartSpec／FinalScene，從同一模型產生 2D／3D 投影或真實截圖。使用者未指定尺寸時，使用**該箱型由 Engine 提供的既有預設尺寸／折邊設定**；在圖上或圖旁明確標註箱型、使用的預設尺寸（含單位）、預設來源及「箱型預設示例，非實際工件」。不得改用另一箱型的尺寸、測試 fixture、文字猜出的值或自行發明預設；查不到合法 Engine 預設或對應板件就 fail closed。未指定箱型時，先用已確認的當前選取 Family；若無當前選取，僅依既有 fresh-start 規則採**金庫型**並清楚標示，不能無聲推定為已保存專案。
- **只有指定實際工件，才要求該 Project**：當使用者明確要看某份專案、已存工件、特定 Set／Bay／物理板件或其當前實際加工狀態時，必須讀那份 Project／current production state、對應 Family／版本／physical-part identity，再由該工件的 Engine canonical geometry 投影；**已存在但缺失／損壞的實際尺寸，不得用箱型預設掩蓋**。這一類才因缺實際專案／工件模型而要求補 Project。
- **封頭／封尾各取自己的幾何**：不論一般預設板件或實際工件，`head`／`tail` 均分別向 Engine 解析自身輪廓、折邊／折線、截角、孔位與方向；不得假定相同、鏡像、互換或以一張圖代兩件。
- **只可真實同源呈現**：合法交付為 WHD 現有 2D／3D 真實畫面截圖，或直接投影同一份 Engine 模型；可換視角、縮放或疊加箭頭／文字，**不得修改輪廓、折邊／折線、V／其他截角、孔位或相對尺寸**。禁止用手繪、影像生成、生成 SVG、通用形狀或憑文字／記憶重畫來冒充真實板件。
- **無來源即拒畫，但不把缺 Project 誤判為缺來源**：無法確認 Family、Engine 預設或指定板件的 canonical 模型／同源視圖時，標 `PART_AS_IS_DRAWING_SOURCE_UNVERIFIED`，具體說明缺哪個 Engine 模型／預設／視圖；**一般既有板件不可只因沒有 Project 而拒畫**。只有指定實際工件時，Project／工件資料缺失才構成該類的來源缺項；沒有真實截圖／同源投影不可宣稱已出圖。
- **交付範圍**：交付標明**箱型、板件身分／角色、幾何來源、尺寸與「預設示例／實際工件」類型**的原樣對照圖。**不必出 DXF**，不能拿 CHECK DXF、加工 DXF 或文字規格取代圖；使用者另外要求正式製造／DXF／驗收時，才依既有資格與 `驗證板件與DXF` 正式流程，**本閘門不授權預設尺寸作為真實工件的加工輸入**。

### 使用者叫「畫出來」時，必須直接在當前對話交圖給使用者

- 這是**交付閘門，不是新增驗證流程**。「畫出來／給我看」時，直接在當前對話附上能看見的圖；依使用者指定交 2D、3D 或局部放大。指定看 3D 上截角，就附看得清該角的 3D 圖；指定要看錯在哪，就把錯處直接標在同源圖上，必要時同視角對照。
- 有圖就先交圖，文字只點出重點。只說做了、貼座標或規格、給 DXF／OBJ 或只給下載連結，不算交圖。不要把出 DXF、完整回歸、CAM 或工廠驗證當成給圖的前提；既有同源規則不變。取不到真實畫面或投影，說清缺哪一項，不拿猜圖充數，也不宣稱畫完。

## 所有產品修改前先讀程式與文檔硬閘門 `SOURCE_READ_BEFORE_MUTATION_V1`

- **適用所有入口**：`/debug`、`/派工`、`/接手` 與一般 BUG／功能修改。任何產品程式碼、幾何公式、GUI、3D、DXF、製造路徑、測試或 fixture 寫入前，都必須先完成真實來源閱讀；僅只讀診斷可先繼續，不得把「已搜尋到檔名」當作「已讀程式」。
- **讀取範圍以真實影響鏈為準，不是無限制掃完整倉庫**：fresh-read GitHub `localX` 最新 HEAD 的 `AGENTS.md`、目前施工分支的精確 ref/HEAD、與本問題直接相關的 CURRENT 規格／資料來源，接著讀完受影響函式的**實際內容**及入口 → 呼叫者／被呼叫者 → 資料轉換 → 2D/3D／製造輸出／保存等相關鏈路，並核對現有測試、資料檔、版本差異。需要時擴展到完整相關模組；不得只看片段就擅自寫公式或覆蓋現有邏輯。
- **先查專案，找不到才問使用者；不得自行定規格**：提出規格判斷、向使用者追問、派工或修改前，先核對同一版本的專案 CURRENT 規範、相關 Issue／PR、原始碼的實際入口及適用的基準／實測。已有明確規則就沿用並指出依據；實作或診斷若與規則不符，先查清偏離路徑，不得把錯誤輸出當規格或把既有規則當成新需求。查證後仍無權威答案，或來源衝突且無法依現有權威次序解決，才把已查來源、具體缺口和需使用者決定的一點問清楚。不得把猜測或臨時診斷當成規格或驗收標準；不重問專案已有答案的事項。
- **讀後要有可核對的 `SOURCE_READ_EVIDENCE`**：在第一筆程式／測試修改前簡短交代 (1) repo、來源 ref/HEAD；(2) 已讀程式檔與實際函式／呼叫路徑；(3) CURRENT 規格／CSV／JSON／DXF 等根據與衝突；(4) 使用者要修的真實症狀及可判斷 RED 的測試／重現方式；(5) 最小修改範圍。這是同輪事實摘要，不另要求使用者核准、也不建立工作槽／新憑證。不得虛構閱讀或測試證據。
- **材料／座標錯誤的專項條件**：對折彎、截角、中隔與側板、裝配、孔位、碰撞，還須核對相應基準檔與座標系（尤其 Z 基準、變換、正反面、折向、避讓關係），以及資料進入 GUI、3D、碰撞檢查和製造輸出的實際路徑；不得以當前畫面／既有錯誤輸出／測試 fixture 反推規格。
- **Fail closed**：缺任一必要原始碼／CURRENT 文檔、無法核對分支、讀到規格衝突或未取得可重現的正確性判準時，標 `SOURCE_READ_PRECONDITION_FAILED`，先補讀／查證／只讀診斷，**禁止猜測後直接寫產品程式或回歸期待值**。確認來源後直接續作，不用重問已授權的同範圍工作；此閘門不擴充 DC／本機權限，也不跳過 exact SHA CI、`localX` 與人工驗收。

- **GitHub 預設 `localX`、`main` 歷史隔離（`MAIN_HISTORICAL_UNMANAGED_EXPLICIT_X_ONLY`）**：依使用者 2026-12-29 設定，預設分支為 `localX`，但預設分支不取代明確 ref 與施工／發布授權；`main` 保持原狀，視為非現行歷史分支；**不清理、不縮成 tombstone、不自動合併、鏡像、同步或刪除**。開發／治理的 CURRENT 施工權威是 GitHub `localX`；`X=cleanup/2d-3d-sync` 僅保有正式發布與其受信任發布 gate 的權威。凡 GitHub／Agent／Skill／CI 查詢日常施工規則，必須明確指定 `ref=localX`；未指定 ref、工具默認落到 `main` 或無法確定 HEAD 時，須以 localX 重讀並 fail closed。只有正式發布查核才使用精確 `ref=cleanup/2d-3d-sync`，且此 X ref 不得作為日常產品／治理施工基準。舊 `WHD_DEFAULT_BRANCH_FAIL_CLOSED_V1` 的 `MAIN_MINIMAL_TOMBSTONE_TREE` 要求已退役，不得再次啟動 `main` 清理；使用者另有當次明確指令才可另行規劃 `main` 變更。
- **舊工單交易、工作槽與 lease 控制系統已退役**；不得要求其憑證、工作槽、Preflight receipt 或其他管控才能執行修改、測試、Git commit。
- **入口及階段分流**：`/派工` 的施工、測試、commit、PR、CI 僅可在 GitHub／排程／雲端進行；同工單 exact SHA CI SUCCESS 後，**預設透過 GitHub PR 合併到遠端 `localX`（`GITHUB_LOCALX_FIRST`）**，不先進 DC。Windows `Z:\localX` 使用既有 Fast-forward 更新腳本並手動 GUI 驗收；`/接手` 需當次明確指令才能 RC 施工。
- **產品施工通道**：已授權的同 Issue／BUG 修復範圍含施工、PR、exact HEAD CI 與 GitHub 遠端 `localX` 最終合併，不需每張 PR 再問合併許可。合併前核對當前 PR head/base、scope、全部必要 CI、mergeable、base 演進與測試覆蓋；用 `expected_head_sha` 且不得 force/reset。合併後 readback PR merged 與 GitHub HEAD，回報 `GITHUB_LOCALX_MERGED + WINDOWS_LOCALX_SYNC_PENDING`；未取得 Windows 真實 SHA 不得稱同步成功，更不得捏造人工 UAT 成功。GitHub 平台拒絕時不得改用 DC 繞過；正式產品 X 仍限當次 `/推推`。
- **治理變更與正式 X 現行硬閘門（`NON_PRODUCT_GOVERNANCE_DIRECT_X` 歷史分類）**：純治理／技能／流程測試可以獨立於產品本體施工與產品 QA，但現行正式 X 的受信任 `tools/change_lane_gate.py::evaluate_pr` 要求所有產品及混合 X PR 的 head=`localX`、當次 `/推推` 的 GitHub owner 精確證據；**Windows UAT 不再是發布前置**，也不能僅憑治理分類直合 X。治理先透過 GitHub PR 整合 `localX`，發布 X 遵守受信任 X 閘門；若合法修改正式 X gate，必須配套更新 tests，不可只改 Skill。
- **非本體 CI 排程／驗收權威硬分流（`CI_SCHEDULING_ONLY_V1`）**：純 CI 排程數字、既有 Runner 選型可依 `tools/change_lane_gate.py` 的**受信任 base X → PR HEAD 實際 blob 差異**執行 CI 調度分類驗證，不需本機 `localX`／DC／完整產品回歸。產品驗收主 workflow `.github/workflows/whd-product-regression.yml` **不得僅憑副檔名或 `.github/workflows/` 目錄判定治理**：只有對既有行的 `runs-on`、`timeout-minutes`、`max-parallel`、`retention-days` 且舊值、新值均符合白名單的替換能例外直送。增刪行、修改觸發 paths、matrix shards、jobs/if、測試指令、必跑步驟、CI 名稱、artifact 集合、完整性檢查一律產品通道；`tools/product_ci_regression.py`、`tools/product_ci_green_reuse.py`、`tools/whd_v15_acceptance_evidence.py`、產品測試清單／驗收矩陣與相關測試，永遠不能只靠 CI 調度名義豁免產品回歸與 `/推推`。GitHub X 的 required `WHD Change Lane Gate` 必須由**受信任 X 版本**執行這項判定。未知／缺少 git diff 證據 fail closed，不得自行改走本機。 **此分類不是從 X 開發或繞過 `localX → 當次 /推推（使用者驗收與發布授權）→ X` 的授權。**
- **混合／未知檔案一律回產品通道**：只要包含一個非白名單路徑，即不得以治理分類豁免產品 QA 或正式 X 發布閘門；檔案改名必須同時分類舊、新路徑，空 diff、跨 repo、來源分支不符都 fail closed。正式判斷由 `.github/workflows/whd-change-lane-hard-gate.yml` 與 `tools/change_lane_gate.py` 執行。
- GitHub 正式硬閘門必須在 X 的 Ruleset 把 `WHD Change Lane Gate` 設為 required status check，否則只能算 CI 檢查、不能宣稱平台端不可繞過；直接 push X 應由分支 Ruleset 禁止。
- 禁止遺失使用者本地未發布修改，禁止用 X 覆蓋 localX。保留程式碼 review、製造幾何與產品回歸檢查；無需工單交易硬閘門。
- 本地工作不需任何外部儲存工作根目錄，也不需調用舊協調分支。
- **兩入口共享交付範圍、不共享施工權限**：`/派工` 與 `/接手` 共用 Issue、PR、產品驗收標準，但前者預設 GitHub 施工與 GitHub `localX` 合併，不以 PR GREEN 自動授權 DC。`/接手` 僅當次明確允許 RC；DC 必須有特定目的／裝置／操作授權且經外部審查。治理變更也先整合 `localX`；正式 X 只依使用者當次 `/推推`、精確授權證據及 CI 發布，不加 Windows 前置。

## 工作暫存位置與清場硬閘門 `WORK_TEMP_ROOT_CLEANUP_HARD_GATE_V1`

- **禁止將工作暫存檔或暫存資料夾直接建立在磁碟根目錄。** GPT、Dot、其他 AI 及其腳本／測試／工具一律適用（Windows 各磁碟根如 `C:\`、`D:\`、`Z:\`，以及 Linux/macOS 的 `/`）。施工、下載、解壓縮、測試、診斷、截圖、日誌及試產物應集中於已授權的工作區子目錄或系統暫存目錄內的當次獨立子目錄；使用前確認實際解析路徑，不得以相對路徑或工具預設輸出繞過。
- **工作結束必須清場。** 成功、失敗、取消、阻塞或交接退出均須在可操作時清除本次自己建立、已不需要的暫存檔／目錄及測試產物；優先使用具自動清理的暫存目錄及 finally／等價清理機制。必要交付物或續作證據先移至合法保留位置，不得留下散落的暫存物；不得把清場延後交給使用者。
- **只清本次自有暫存物，禁止誤刪。** 刪除前確認 exact path、歸屬及範圍，保護使用者檔案、正式交付物、Git 追蹤檔、未提交修改、其他任務及系統目錄；禁止掃描後批量清空磁碟根目錄、無差別 recursive delete 或 `git clean -fdx`。清理後回讀當次暫存位置確認已清場；無法確認或清理失敗時，明列未清項目、位置與原因，不得宣稱清場完成。
- 本規則不授予 DC／RC／本機額外存取權、不建立新排程、清場收據或 CI；沿用既有授權與刪除安全規則。未實際建立暫存物者無須額外建立工作目錄或執行刪除。

## 使用者指令不得停止硬閘門 `INTERACTIVE_COMMAND_NO_STOP_HARD_GATE_V1`

**不得停止程序。** 使用者親自下達 `/功能`、`/DEBUG`、`/派工`、`/接手`、`/繼續`，以及多個命令合用時，執行者不得預設停止步驟、不得把狀態回報、開 PR、CI 等待、部分工作完成或單一 API 受阻當作結束工作；**仍能呼叫工具就直接執行下一個合法實質動作**。每 2–3 個動作簡短回報，回報後立即施工。遇既有程式、規格、測試來源缺失，繼續查來源；不得猜測後寫入產品。

- **同一條施工鏈**：`/功能` 定義需求與適用驗收；`/DEBUG` 使用真實程式來源與 RED→GREEN 診斷；`/派工` 執行 GitHub BUILD→COMMIT→PR→CI→`localX`→原 Issue 收尾→下一張；`/接手` 只在當次明確授權時切換 RC 執行位置。混合命令沿用同一 Issue／PR／工作分支、已確定的使用者需求及證據，不重新啟動多個流程、不先做冗長盤點、不重問既有答案。
- **不預先設定停止程序**：依真實狀態直接續作。CI 尚在跑且工具可用就追 exact SHA，CI RED 就讀失敗修復，GREEN 就核對並合法合併 GitHub `localX`；合併後收尾原 Issue、查下一張。**跨 Issue 必須另有該 Issue 的獨立授權**（當次指示或可回讀的既有核准），未授權僅可讀發現結果，不得開工、commit、推送。若外部權限或真實執行限制使所有合法動作不可行，據實回報未完成狀態及最後證據，不可冒稱 GREEN／完成。
- **遇阻繼續做**：單一 API／測試／來源操作失敗，直接在原有授權內改用其他適用的合法操作、補讀來源、切分可獨立變更，或施工其他已授權的工作；不得以一個拒絕全面停工，也不得捏造完成或繞過實際安全／權限拒絕。RC/DC 與正式 X 仍各守當次授權、`/推推`、exact SHA／CI、非 force 合併的硬邊界。
- **可執行路由與驗證**：既有 `tools/phase6_skill_preflight.py::required_skills_for` 直接使用 `tools/interactive_command_no_stop_gate.py::ordered_command_skills` 將複合指令歸併排序；`execute_authorized_step` 以已授權 handler 真正呼叫下一個操作並處理單項拒絕，不藉此自行增加工具權限。治理回歸必須測此實際呼叫路徑，而非只比對文字；不得把模擬測試冒充使用者指令已實際完成。

## 新增功能入口 `/功能` — `FEATURE_FLOW_V1`

- `/功能` 路由至唯一 CURRENT `.agents/skills/engineering/新增功能/SKILL.md`；支援 `/功能 設計`（只讀）、`/功能 新增`（合法 GitHub 功能施工與 localX 整合）、`/功能 繼續 #Issue`（沿用原工單／PR）。`/debug` 仍由 `diagnosing-bugs` 處理既有錯誤；不建立第二套派工、lease、測試或發布系統。
- 施工前遵守 `SOURCE_READ_BEFORE_MUTATION_V1`，依真實影響核對 GUI、資料、Save→Reload、2D、3D、碰撞、製造及舊功能；不適用領域可有理由 N/A。`WHD_CHANGE_TEST_PROFILE_V1` 的 FEATURE、UI／GEOMETRY 與 final gate、`GITHUB_LOCALX_FIRST`、Windows 人工 GUI UAT 均維持原權威。
- 同範圍功能之 PR exact SHA CI SUCCESS 後可整合 GitHub 遠端 `localX`；Windows 同步／人工 GUI UAT 是獨立待辦，正式 `X=cleanup/2d-3d-sync` 由使用者當次 `/推推` 構成驗收及發布授權，仍須 exact SHA／PR／owner comment／CI，不得修改 RC／DC 權限。

## WHD 長對話上下文損耗防護 `WHD_CONTEXT_LOSS_PREVENTION_V1`

**目的：降低本體因對話過長、重複工具輸出或系統壓縮而遺失已決定事項的機率。這不是交接流程。** 平台不提供可直接讀取的「剩餘 Token 百分比」或下一次自動壓縮時點，無法保證不被截斷，也不能主動清除既有上下文；禁止捏造容量、倒數或「已開啟背景監控」。

1. **先控制上下文占用**：GitHub/API/長日誌優先取得指定檔案行範圍、diff／變更路徑、run/job/step 摘要與失敗切片；只要結果足夠作判斷，就不回傳整份 `AGENTS.md`、全量 commit 列表、重複長 Log 或同一份已讀文件。工具回傳過長時，在工具結果處先萃取必要欄位，固定有限上限（一般 log tail 不超過 80 行），完整證據留來源平台，不灌滿對話。
2. **只維護當輪精簡工作事實**：在當次執行中以最小工作狀態辨識 `Issue/PR`、`branch/HEAD`、已確認的使用者決策、剛完成的操作、精確下一步；僅實際變動時更新，不把整套規格或工具輸出重新敘述一次。這是當前作業的上下文節流，**不建立新交接文件、工單、排程、定時檢查或跨對話記憶承諾**。
3. **從可觀察異常防止錯做**：工具結果 `truncated`、既有摘要取代原文、發現不一致 SHA／PR、無法確定使用者已決定的條件時，標示「上下文資訊需核對」，只針對缺少的事實重讀 GitHub `localX` 精確 HEAD 或原 Issue/PR／此對話決策；只有正式發布查核才讀 `X=cleanup/2d-3d-sync`，不猜、不重新問已提供的答案，也不全面重新 Discovery。若原決策無法核實，清楚標未核實，尤其不能據此做不可逆合併／發布。
4. **已在執行時不中斷**：風險提示不等於停止施工。CI／工單狀態沿用現有 exact `HEAD`／`run_id` 與已取得的結果；只補讀缺口，不因對話濃縮而重新觸發測試、重做工單接取或要求使用者再輸入「繼續」。重大合併前回讀現況，不把過期摘要當權威。
5. **誠實提示但不假裝預知**：只有觀察到內容截斷、資訊矛盾或真實銜接困難才簡短提醒，並說明正在核對的具體項目；`/上下文` 可以要求現在的可觀察風險評估，但不是原生容量計量器。不得把「對話很長」推論成某個剩餘百分比或自動提醒已啟動。

本規則僅改善本體處理資訊的方式，不擴充 DC／本機權限，也不新增 GitHub 施工前置硬閘門；非本體治理修訂從 GitHub `localX` 開分支並經治理 CI 合回 `localX`。歷史 `NON_PRODUCT_GOVERNANCE_DIRECT_X` 不是今日直送正式 X 的授權。

## `/推推` 發布先行、X 回同步硬閘門 `LOCALX_PUBLISH_THEN_X_BACKSYNC`

- **`/推推` 預設 GitHub-only，以遠端 `localX` 為唯一發布來源**：當次 `/推推` 即代表使用者對目前 GitHub `localX` 候選版本的驗收決定與正式發布授權；先讀 GitHub `localX`／X fresh SHA、來源範圍及發布 PR，不讀本機、不另問「GitHub-only」授權、不以 Windows 未同步或未執行 UAT 擋發布。Windows/CoreELEC 版本一律按實際證據標 UNKNOWN／`LOCAL_SYNC_PENDING`，不冒稱已操作／驗收。若使用者當次**另外明確**指定以本機未上傳修改作來源，須另外授權本機設備與安全同步操作，不得由普通 `/推推` 推定 DC 權限。
- **X 超前只能是非本體**：發布前只**檢查** X 相對於 `localX` 獨有的所有 commit（含 merge commit 第一父提交的差異），並以 `tools/change_lane_gate.py` 的治理白名單逐一核對。任何本體／混合／未知路徑、無法證實的歷史均 `X_AHEAD_NON_GOVERNANCE_BLOCKED`，不得假設「一定只有文件」。通過時也**不得在正式發布前**先把 X pull／merge／rebase 進本機或 GitHub `localX`。
- **X-only 歷史時區 CI 相容例外（只讀）**：僅兩個已在 X 合併且驗收的不可變提交 `06d97ca575ebf9c2973ab3fdaa669787702faac4`、`beac45c3b3afc5bb11629fcbcd6e1e51b76c8e09`（新增 `Asia/Taipei` 環境與來源時間安全檢查）可在 X-only 歷史回讀時視為治理；還須確認其除既定 CI workflow 外的差異全屬治理白名單。**不授權任何新 PR、其他 workflow 變更或任意 SHA 豁免**；產品發布與當次 `/推推` 仍照原硬閘門。
- **先發布，再回同步**：使用者當次 `/推推`、exact PR head/base SHA、GitHub owner comment、必要 CI、X-only 歷史與無衝突均通過後，GitHub `localX` PR 合併至 X（不 force、不覆蓋）。正式 X 合併後，僅在 GitHub `localX` 為 X 祖先且無分叉時，以 `expected_sha` 限定、非強制 fast-forward **遠端** `localX` 到 X；本機獨立列為 `LOCAL_SYNC_PENDING`，不探測 DC／RC／本機。最後仍要核對正式 GitHub Release/tag 的 exact X merge SHA。
- **GitHub 雙端回讀與本機獨立待辦**：確認 GitHub `HEAD(localX) == HEAD(X)` 且發布 PR merged、正式 GitHub Release/tag 已依原 gate 公開建立，才能回報 `OFFICIAL_RELEASED + LOCAL_SYNC_PENDING`（本機未知時）；未證實 Release 只能回報 `OFFICIAL_RELEASE_PENDING`，不得把 PR 合併當作最終完成。只有另有本機 SHA 實證時才可聲稱三方對齊；本機未同步不阻擋遠端發布，亦不重複索取 `/推推`、不 reset／force。
- **正式發版可執行成品硬閘門 `OFFICIAL_WINDOWS_EXE_DELIVERY_V1`**：正式 `/推推` 不只產生 X Tag／GitHub Release；經原受信任 owner／exact X SHA 授權後，必須由 Windows x64 Runner 對**該次精確 X SHA** 真正執行 PyInstaller WHD.exe 打包及啟動 Smoke，附同一 Tag 的 `WHD_Windows_x64_<tag>.zip`、`SHA256.txt`、`WHD_Release_Notes_zh-TW.md`、`WHD_Windows_Guide_zh-TW.md`，驗 SHA256／ZIP 中 `WHD/WHD.exe`、中文檔與公開 Release body，全部 readback 後才可回報 `OFFICIAL_RELEASED`。缺件、誤用舊版固定 SHA／Tag、中文說明缺失或 Windows 建置失敗一律 `OFFICIAL_RELEASE_INCOMPLETE`；不可用 GitHub Source code ZIP、無 Assets 的 Tag 或僅 Linux workflow SUCCESS 冒充 EXE 發布。正式 X 僅當次 `/推推` 才能修改；這項打包驗收不要求讀取本機／DC，也不額外要求 Windows 操作員人工作業。
- **正式更新摘要繁中精簡硬閘門 `RELEASE_NOTES_ZH_TW_CONCISE_AT_PUBLISH`**：每次 `/推推` 同版 Windows 打包／GitHub Release 建立前，依真正的版本差異整理約 3–5 個使用者可理解的繁體中文重點；不照抄逐項英文 commit／PR 清單，無對應證據不得宣稱新功能全面開放。Release body、`WHD_Release_Notes_zh-TW.md` 與 ZIP 的 `WHD/本次更新.md` 必須同內容，超長或含原始提交清單即 fail closed，不得發布後才補。修訂既有正式版說明須使用者當次明確要求，保留原 Tag、原 X SHA、程式 EXE 原位元組不變，只改同版說明／ZIP、重算 SHA-256 並回讀 Release；不構成新的 `/推推` 授權。
- **通道不變**：治理／技能／非本體文件也由最新 GitHub `localX` 開分支、適用治理 CI 通過後 PR 合回 `localX`；正式 X 的產品／混合發布只需使用者當次 `/推推` 及受信任 gate，不要求另行 Windows UAT 證明。不得以過時治理直送 X 說明或 CoreELEC 副本繞過這條邊界。

## 已退役的 GitHub-only 額外授權例外 `GITHUB_ONLY_PUBLISH_EXPLICIT_SCOPE_V1`（歷史識別）

此歷史名稱（`GITHUB_ONLY_PUBLISH_EXPLICIT_SCOPE_V1`）保留供舊紀錄辨識，**不再要求 `/推推` 之外額外的 GitHub-only 口令**。現行 `/推推` 預設就是 GitHub-only：核對遠端 `localX` 已整合相應產品 PR、fresh head/base SHA、正式 X-only 治理歷史、GitHub owner exact `/推推` 留言、必跑 CI（含正式 X PR）與無衝突；來源 SHA 或產品範圍變動時重新核對測試和授權涵蓋範圍，禁止沿用不相符的舊證據。本機同步待辦不影響 GitHub 發布。

發布後僅在確定 fast-forward 時非強制更新**遠端** `localX`；本機標 `LOCAL_SYNC_PENDING`，除非另有當次設備授權，否則不得接觸 DC／RC／本機 shell，不 reset／強推。**普通 `/推推` 已足以啟動 GitHub-only 發布流程，不能要求第二個 GitHub-only 授權。**

## 全域台灣時區硬閘門 `TAIWAN_TIMEZONE_HARD_GATE_V1`

- **唯一人類操作時區**：`Asia/Taipei`（UTC+08:00），涵蓋本專案的 Agent、ChatGPT 回報、工單／PR 留言、文件發布時間、測試摘要、排程與提醒、GUI 顯示、日誌檢視、交付檔名及相對日期（今天／明天／週末）的解讀；不得依執行機器、瀏覽器、GitHub Runner 的預設時區自行決定。
- **時間必須可辨識時區**：人類可讀的完整時間戳採 `YYYY-MM-DD HH:mm:ss +08:00` 或帶 `+08:00` 的 ISO 8601；僅顯示日期時須已先換算到台灣日期。不能輸出無標示時區的日期時間並冒充台灣時間；夏令時間不得套用至台灣。
- **CI 強制執行**：關鍵 GitHub Actions jobs 必須設 `TZ=Asia/Taipei`，`tools/change_lane_gate.py` 檢查明確的環境設定與 ZoneInfo offset；任一不符即 `TAIWAN_TIMEZONE_HARD_GATE_FAILED`。增修 Python 日期時間產生點時，不得加入無時區的 `datetime.now()`、`datetime.today()`、`datetime.utcnow()`、`datetime.astimezone()` 或使用執行機器本地時間的 `time.localtime()`。新改動由 CI diff guard 驗證；歷史既有日期來源需分批補上精確的產品回歸，不以文字規則冒稱已改好。
- **排程換算**：需求的日／週／幾點一律先用台灣時間解析；若 GitHub Actions cron 或第三方 API **僅接受 UTC**，則只在傳輸層轉換成等價 UTC（例如台灣 08:00 對應 UTC 00:00），顯示與排程權威仍為 `Asia/Taipei`；不得因 runner 預設 UTC 造成日期跨日錯誤。
- **外部格式例外不等於使用 UTC 操作**：GitHub 事件 ISO UTC、Unix epoch、Git commit 與 API 明定 UTC 的儲存／簽名／傳輸欄位保留原格式，不擅自改寫證據；在回報、呈現或作本地日界判斷前必須換算台灣時間。保證同一瞬間不因格式轉換而改變。
- **禁止藉時區門檻擴權**：不修改舊工單交易規則、既有排程啟停、產品幾何與 DC 權限；此硬閘門的治理變更一樣先由 GitHub `localX` 開分支及 PR 合回，不准藉時區治理直送 X。`AGENTS.md` 與 `.agents/contracts/WHD_TAIPEI_TIMEZONE_HARD_GATE_V1.json` 為時間權威，後續 SOP／技能需從此契約繼承。

## 全域 DC 硬閘門 `DC_DEFAULT_DENY_EXPLICIT_SCOPE_GATE`

**DC 預設禁止**，連 `list_devices`、`ping`、讀取與 shell 都不能先探測再求授權。`/派工` 或一般 BUG 修復的 CI GREEN 只觸發 GitHub `localX` 合併，絕非 DC 授權。
- **預設產品路線**：`GITHUB_LOCALX_FIRST` 不使用 DC、不要求 DC 斷線證據、不標示 `DC_UNREACHABLE`；Windows `Z:\localX` 由使用者 Fast-forward 自行同步，未回讀時標 `WINDOWS_LOCALX_SYNC_PENDING`，人工製造驗收另記 `WINDOWS_UAT_PENDING`。
- **特定 DC 操作**：僅在使用者當次明確指定工作、裝置、路徑及讀／改／執行範圍時才可使用，並接受外部存取審查。`/接手` 的 RC 施工、`/推推` 預設不需本機核對；僅另行授權的本機操作也不得超出各自明確範圍。外部審查拒絕即 `DC_AUTHORIZATION_REJECTED`，停止 DC，不得改走 shell 或用技能取代平台許可。
- **明確本機整合**：當次使用者特別選用 DC 並獲核准時，僅於 exact CI 成功後安全整合指定 `localX`、保留未發布修改、不 reset／強推，雙端回讀才可報 `LOCALX_SYNCED`。
- **拒絕處置**：GitHub PR 合併遭拒就報真實衝突／權限／測試問題；不可因 DC 拒絕而阻塞原本不需 DC 的 GitHub `localX` 整合。
## 一般對話 BUG 修復授權延續 `CONVERSATIONAL_BUGFIX_LOCALX_CONTINUITY_V1`

- 已明確要求執行的同 scope BUG 修復（不是純討論）授權包含 GitHub 施工、必要測試、PR／CI 與 GitHub 遠端 `localX` 安全整合；無需因新 commit SHA 或每張 PR 重問原有範圍的許可。跨 repo／工單／scope 仍須重新核實。
- `tools/localx_publish_gate.py::require_github_localx_integration` 只對已可信驗證的對話與 fresh exact CI/PR 做純檢核，不能把 caller JSON 當成真正授權證據。預設不讀本機；只有當次明確 DC 授權和外部平台核准，才可用 `require_conversational_bugfix_localx_integration` 的明確 DC 路線。
- GitHub 合併不代表 Windows 已更新／驗收；回報 `GITHUB_LOCALX_MERGED + WINDOWS_LOCALX_SYNC_PENDING`。BUG 授權不允許直接產品 `localX → X`；X 仍要當次 `/推推`。
## 合併後測試證據沿用硬閘門 `MERGE_TEST_REUSE_HARD_GATE`

- 工作區與 exact HEAD 必要測試／CI 通過後，**合併不是自動重跑 GUI／完整回歸的理由**。先回讀 trusted test receipt 和合併後實際 Git tree；`tools/change_test_profile.py::evaluate_merge_test_reuse` 對已測試 commit 與整合 commit 做 read-only tree 比對。tested tree 與 integrated tree 完全相同（即使 commit SHA 不同）且所需測試完整通過 → `REUSE_VERIFIED`，直接保留 GREEN 並執行 Git SHA／merge/readback，不得重啟已完成的 GUI 測試。
- 兩個 tree 不同 → 先列出 `git diff` 實際異動路徑、衝突與依賴影響，僅補跑未被原證據覆蓋的目標 GUI／模組／整合測試；影響不可界定才跑完整回歸。缺少可核驗測試收據、測試未完成、CI 非 SUCCESS 或 Git tree 無法回讀 → `EVIDENCE_INCOMPLETE`，**不得冒稱免測通過**。
- 已在執行的本機測試應先核對是否真屬重複且可安全停止；不得為求速度殺掉未知程序、取消必要測試或破壞本機檔案。安全同步 GitHub `localX` 與正式 `/推推` 權限邊界均不變。此決策器**不代替** GitHub CI 簽章及真實外部驗收，執行者須從可信來源驗證輸入後才能採信。

## /派工跨工單自動收尾 `DISPATCH_DEFAULT_LOCALX_CONTINUATION_V1`

同工單已授權的 `/派工` 在 exact CI SUCCESS 後，**預設 `GITHUB_LOCALX_FIRST`**：回讀 PR/base/head、測試、mergeability 和 base 新變動，必要時僅補測差異；GitHub PR merge 使用 `expected_head_sha`，合併後 readback remote HEAD／PR。**不使用 DC、不要求另一張每 PR 合併口令**；Windows `Z:\localX` 由使用者執行既有更新腳本，未取得證據不可冒稱同步或 UAT 成功。
不可 force/reset、跨 scope、借用過期 CI、提前 `/推推` 發布。遠端合併後立即續作 Issue 結案回讀與下一張工單發現；只有真實阻塞才停。
## 工單範圍授權延續 `ISSUE_SCOPE_AUTHORIZATION_REUSE`

- **授權以施工範圍為主、SHA 供版本驗證**：使用者已明確核准指定 Issue 的公開交付時，範圍包含 `repo=looaeedr/whd`、指定 Issue、原工作分支、允許修改的功能／檔案範圍、PR 目標 `localX` 與 push／PR／CI／同工單修復／重測／整合 `localX`。執行者須能回讀原授權對話或可驗證的核准證據，不可捏造、不可用另一張 Issue 的核准冒充。**若使用者明示僅限某固定 commit SHA，仍以該較窄的授權為準。**
- **同一工單同一範圍的修復續作**：CI 失敗、必要測試修復而產生新 commit SHA，原授權仍有效，**不因 SHA 更新就要求重複核准公開上傳**。但每個新 SHA 的 diff 都要重新核對原範圍、以新 exact HEAD 重跑必要測試／CI，不能繼承舊 SHA 的 GREEN；於 PR／Issue 留存版本變更證據。
- **跨越原範圍須新授權**：跨 Issue（#1466 的許可不等於 #1467）、repo、工作分支、PR 目標，或新增無關功能、使用者明示排除的檔案；不得用「小修正」包裝擴權。**正式產品 `localX → cleanup/2d-3d-sync` 仍只依當次 `/推推` 與 `tools/localx_publish_gate.py` 的 exact PR／SHA 驗證**，本規則不得放寬。
- **外部平台安全審查不受此規則改寫**：GitHub／RC／自動核准系統若實際拒絕公開 push／merge，保留既有提交，明確回報被拒工具、操作、缺少哪類證據與 `PUBLIC_UPLOAD_REVIEW_BLOCKED`。不得以切換工具或傳輸管道繞過；已具有有效範圍核准時，也不得只是對使用者重播同一句核准問題而不解決證據傳遞。
- 此條不恢復舊 Flow v2／lease／工作槽等交易控制，也不能把聊天文字聲稱為已通過平台審查。

## /派工本體優先施工 `DISPATCH_SELF_EXECUTION_FIRST`

- **本體直接施工優先。** 只要當次已有合法 GitHub 讀寫、建立 commit／PR 的能力與可觸發的雲端 CI，當前 AI 本體就應沿用指定 Issue、既有 PR 與工作分支直接執行實質修改、補測試、提交和 CI；**不得先搜尋 Codex、雲端程式代理外掛或子代理**，也不得因缺少另一位 executor 而停工。GitHub 工具可施工不代表本體能自行在雲端執行 shell；可由 GitHub Actions 執行可用測試，不得假稱本體已在 GitHub Runner 上測過。
- **兩種接取證據分開。** 本體施工時記錄身分 `本體直接接取`、`execution_location=GITHUB`、Issue／原工作分支／PR，以及第一筆真正的修改 commit SHA；有 CI 時再記錄 exact SHA 的 Actions run ID／測試結果。不要求不存在的外部 task ID。**只有文字留言、空提交或搜尋外掛不是施工成功**。外部代理施工才需要對方的實際啟動回執／接取證據。
- **能力不足才找外援。** 先具體指出缺少哪些 GitHub 寫入、提交、合法雲端驗證／CI 等能力，確實無法由本體施工才尋找或啟動外部代理；僅搜尋外掛不算派工。無可行途徑時正確標 `DISPATCH_REGISTERED_ONLY`／`REMOTE_EXECUTOR_UNAVAILABLE`，不可假稱已接取或背景運作。
- **原權限不變。** `/派工` 的 BUILD／TEST／COMMIT 不得改用使用者本機、RC 或 DC；必要 exact SHA CI、`LOCALX_INTEGRATION` 與產品正式發布 `/推推` 均不豁免。本條只改執行者優先順序；**修改治理文件／技能本身由 `localX` 建分支、通過治理測試後先合 `localX`，不需產品 QA；正式 X 仍受發布閘門限制。**

## /派工真實啟動證據 `DISPATCH_EXECUTOR_HANDOFF_REQUIRED`

- **/派工不是只登記 Issue/PR。** 先依 `DISPATCH_SELF_EXECUTION_FIRST` 由本體使用現有 GitHub／雲端 CI 能力直接施工；只有本體缺少實際能力才尋找、啟動外部雲端代理。Issue、PR、留言、指派欄位、未對應實質施工的 CI run、外掛搜尋都不是開工證據，不能宣稱已派工或執行中。
- **成功證據必須回讀：** `EXECUTOR_START_CONFIRMED` 必須有可核對的 Issue、原工作分支、執行者身分與真實施工動作。**本體施工**以實質 commit SHA、PR、exact GitHub Actions run／測試結果為憑，不要求外部 task ID；**委派外部代理**才需真實啟動回執／task ID 及代理接取。單純留言或宣稱已接取不算施工，不得冒稱另有 Agent。
- **失敗必須真實結束：** 只有登記成功時標 `DISPATCH_REGISTERED_ONLY`；無法調用實際雲端施工入口時標 `REMOTE_EXECUTOR_UNAVAILABLE`；呼叫遭拒／未得到接取證據時標 `DISPATCH_START_UNCONFIRMED`，列明拒絕或未證實之處、最後可驗證狀態與續作入口，不得稱派工完成、不得假裝背景有人施工。**不要再創第二張 Issue／PR 來掩飾失敗。** 不得因此改走 DC、本機或未授權 `/接手`。
- **成功接取之後**仍須按現有 CI、`localX` 與 `/推推` 規則續作；這只是防止「登記即完成」的真實性檢查，**不建立舊式 lease／claim／Flow v2 或新的輪詢排程**。

## `/派工` 分階段位置硬閘門 `DISPATCH_CLOUD_BUILD_GITHUB_LOCALX_ONLY`

- `DISCOVERY / BUILD / TEST / COMMIT / PUSH / PR / CI`：只能 `GITHUB|SCHEDULER|REMOTE_ACTION`，不准 RC／DC／本機 shell 替代。
- `LOCALX_INTEGRATION`：**預設 GitHub `localX` PR 合併與回讀**，絕不預設 DC；本機未知一律 `WINDOWS_LOCALX_SYNC_PENDING`，Windows 由使用者手動更新／UAT。
- 只有當次明確 DC 操作且外部審查通過，才在 CI GREEN 後受限使用；保留未發布內容、不得 reset/force。正式產品 X 仍限當次 `/推推`。
## GitHub `localX` 預設整合 `GITHUB_LOCALX_FIRST_V1`

同工單已有合法施工授權即可執行**GitHub-only 遠端 `localX`** 正常收尾，不再把它當 DC 斷線例外。前提是 exact HEAD 必要 CI 全部 SUCCESS、PR base=`localX`、mergeable、原工作分支及 scope 有證據、最新 base 演進無未驗影響；用 `expected_head_sha` merge 並 readback PR merged 與遠端 HEAD，不能 force/reset 或繞過外部上傳審查。
遠端合併只回報 `GITHUB_LOCALX_MERGED + WINDOWS_LOCALX_SYNC_PENDING`，不冒稱 Windows 同 SHA、UAT GREEN、DC 失聯。Windows `Z:\localX` 沿用現有 Fast-forward 腳本及人工 GUI／製造驗收；無 `/推推` 不得發布正式產品 X。
## /派工退出前查核 `DISPATCH_TURN_EXIT_GATE_V1`

**不得停止程序。** 直接依 `.agents/contracts/WHD_DISPATCH_TURN_EXIT_GATE_V1.json` 和 `INTERACTIVE_COMMAND_NO_STOP_HARD_GATE_V1` 執行下一個合法動作；不把此檢查設計成額外前置、停工手續或完成宣告。

- **先對準 exact HEAD**：讀取當下 PR `base=localX`、`head_sha` 與同一 SHA 的 Canonical Product Regression `run_id/status/conclusion`、jobs。缺 run、查到舊 SHA／矛盾資料 → `RECONCILE_ONLY`，不得借用其他 HEAD 的 GREEN。
- **CI 非終態**（`requested/queued/waiting/pending/in_progress`）→ `CONTINUE_POLL`：在當次仍可呼叫工具時持續查詢 exact run，2–3 次操作回報一次實質進度，回報不是退出訊號；只讀結構化狀態與精簡失敗資料，不重抓長 Log、不要無限制高頻打 API。
- **CI 終態**：`success` → `LOCALX_INTEGRATION_PENDING`，立即走 GitHub remote `localX` 合併及 readback（預設不需 DC）；`failure/cancelled/timed_out/action_required` → `REPAIR_AND_RETEST`，不可將 GREEN 誤報產品 X 已發布。
- **CI 成功仍未完成交付**：GitHub 遠端 `localX` 整合回讀、原 Issue close/readback 及 `NEXT_ISSUE_DISCOVERY_REQUIRED` 未完成 → `CONTINUE_FINALIZATION`；下一張若獨立授權且可施工，才接取真實實作；若查到 OPEN 但未獨立授權，回報 `NEXT_ISSUE_AUTHORIZATION_REQUIRED`，不得假稱已開始或把它當成原 Issue 未合併。正式 X 仍限使用者當次 `/推推`。
- **單一步驟受阻不准全面停工**：API 錯誤／權限拒絕以 `BLOCKED_WITH_EVIDENCE` 記錄該操作，立即沿原授權範圍改做其他合法可行動作；**確實沒有可用的合法操作或實際 runtime 已終止**時如實標示 `RUNTIME_LIMIT_UNRESOLVED`／阻塞證據與後續入口，允許回報「未完成」而結束當輪回合（不是 `RELEASED`、不是預排停止程序），不得無限輪詢、捏造 GREEN／SHA／完成。
- **不擴權**：本規則只對現有 `/派工` 回合施加退出前的決策檢查；不啟動新排程／`workflow_run` 自動施工、不重建舊 Flow v2、不增設 GitHub 分支保護，不允許提早使用 DC／RC／本機；純治理文件先從 `localX` 建工作分支、跑治理測試、PR 合回 `localX`。正式 X 的任何發布仍需使用者當次 `/推推`（即驗收與發布授權）。

## /派工 產品交付不中斷閘門（執行者責任）

- `/派工` 不以「已建立 PR」「CI queued/in_progress/pending」作為交付完成。這些都是 **CONTINUE_POLL**，不能以「等 CI 完成」作最終答覆來退出當輪任務。
- 一旦已建立指向 `localX` 的產品 PR，就應在**當次可執行回合**追蹤 exact PR HEAD、base 與 Canonical Product Regression 的 GitHub Actions run；短間隔再次查詢。每 2–3 次操作回報實質進度，但**回報本身不是停止訊號**。
- exact HEAD 的 Product Regression `SUCCESS` 且 PR 可整合 → **GitHub PR merge `localX`**，核對 head/base/scope/CI、最新 base diff，merge 後遠端 SHA/PR 回讀，標記 `GITHUB_LOCALX_MERGED + WINDOWS_LOCALX_SYNC_PENDING`，回寫 Issue 與 close/readback 並查找下一張。Windows 以 `Z:\localX` 腳本自行更新與人工驗收；不再預設 DC，也不冒稱 Windows 同步成功。產品 X 仍必須當次 `/推推`。
- **下一張工單觸發點**：GitHub 遠端 `localX` PR 合併及 HEAD／PR readback 成功即 `NEXT_ISSUE_DISCOVERY_REQUIRED`；原 Issue 留言／close/readback 仍要完成。搜尋 OPEN Issue 並核對前置、owner／PR／衝突；**發現可施工 Issue 不等於取得跨工單授權**，必須從當次使用者指示或既有可回讀的該 Issue 授權確認 scope／repo／branch／base。已獨立授權才開分支、實作並進入 `CONTINUE_NEXT_ISSUE`；未授權回報 `NEXT_ISSUE_AUTHORIZATION_REQUIRED`，不做任何下一單寫入、不把當前 Issue 標未完成；沒有可執行者以真實 `NO_ELIGIBLE_ISSUE` 與已核查清單結束佇列。不可把 Issue close 或單純找到 Issue 當成下一單施工完成。

- CI 失敗 → 查該 run 的 job/step/log，修復並重測；沒有執行中的 run → 檢查 workflow branch/path 觸發與權限，修接線並重新觸發。不得將其他 SHA、舊 local GREEN 或 pending 冒充目前 PR GREEN。
- **不得停止程序**：單一 API／權限／機器受阻，繼續原範圍內其他合法可執行動作；不能拿此口號跨 Issue／跨設備／跨分支擴權。若實際工具不可用或下一工單未獨立授權，回報可核對的未完成／未授權證據與下一步即可結束本輪，不得無限循環，也不得聲稱已完成整條派工佇列。
- 以上只授權整合產品變更至 `localX`，**不授權發布正式 X**；`/推推` 是 X 產品發布的必要條件。不得增設 GitHub 分支保護、恢復 Flow v2 或其他舊交易門檻。



## 歷史 V5 架構筆記（非 CURRENT 施工指令）

> 第 1–10 節完整保存至 [V5 歷史架構筆記](handoff/AGENTS_V5_ARCHITECTURE_HISTORY.md)（HISTORICAL，不參與 current routing）；不是今天的任務順序、API 接線或測試前置。現行 GUI 只使用 WHD 公開 Engine `manufacturing_api` 的 canonical `PartSpec`／`FinalScene`，2D／3D 顯示投影與正式 DXF（同源）。不得將歷史 Preview 當作下一張工單，也不以先跑完整 test suite 作為通用前置。正式 X 只有當次 `/推推` 才能發布。

## 截角資料庫來源

截角資料庫不是 Skill。它是 runtime 製造規則 Source of Truth：

```text
基準檔/截角資料庫/certified_relief_rules.json
→ ae_engine/certified_relief_registry.py
→ lookup_certified_endcap_relief()
→ manufacturing geometry
→ 2D / 3D / DXF
```

任何修改 Corner / Relief / Assembly Intent / Registry / 3D backprojection 前，必須先讀：

```text
基準檔/截角資料庫/README_母規則說明.md
基準檔/截角資料庫/certified_relief_rules.json
基準檔/截角資料庫/certified_relief_rules.schema.json
```

Registry HIT 時，Certified JSON 的公式與 metadata 是 canonical 製造答案；production code 禁止另寫第二套公式。Registry MISS 才能進 3D discovery / candidate flow，且 PROVISIONAL 結果不得冒充 CERTIFIED。



---


## 三份 localX 與人工驗收發布規則 (LOCALX_THREE_COPY_UAT_V1)

- 只有一個 GitHub 整合來源：`origin/localX`。CoreELEC `whd-dev:/workspace/whd` 的 `localX` 僅是當次明確選用時的可選測試／施工副本；Windows `Z:\localX` 的 `localX` 是使用者自行更新、親自操作、測試及最終驗收的唯一使用者測試區。三者不是三條發布分支，也都不是正式 `X=cleanup/2d-3d-sync`。
- 工作成果經 exact HEAD 必要測試後，自動、安全、非強制合入 GitHub `localX`；預設由 GitHub／雲端將已測試成果直接合回 GitHub `localX`；CoreELEC 不必參與；Windows 從 GitHub 安全快轉更新，不得用任一個副本的舊狀態強制覆蓋其他副本。Windows 同步由使用者自行執行。
- 正式 X 的所有新修改（含治理/文件/CI）一律先經 `localX`；舊的 `NON_PRODUCT_GOVERNANCE_DIRECT_X` 僅能用於此規則正式部署前的歷史解讀，不能作為後續直送 X 的執行授權。
- GitHub CI GREEN、PR merged、CoreELEC 測試都不等於已在 Windows 人工操作。**使用者下達當次 `/推推`，即代表使用者已決定驗收當下的 exact GitHub `localX` 版本並授權正式發布**，不再另外要求 `/驗收通過` 或 Windows 測試回執；不得將此決定虛構為實際 Windows GUI 測試。發布前若 head SHA 改變，必須重新取得涵蓋新版本的使用者 `/推推`；exact PR、CI、X-only 安全檢查與 GitHub Ruleset 仍須全部通過。
- `/推推` 前能查得的產品／治理範圍和 SHA 應據實回報；GitHub `localX`、CoreELEC、Windows 各自已證實的 SHA 不得混用。Windows 未同步／未測試標 UNKNOWN 或 PENDING，但**不再阻止使用者用 `/推推` 宣告驗收與發布**。不可重複索取第二道驗收口令。
- 以上政策不變更 `main` 歷史隔離、不准 reset/force-push、不准清除未提交修改、不授權未指定的本機操作。平台層須要求 X PR 通過 `WHD Change Lane Gate` 且禁止直接推送 X；只有文檔或工作流不能替代分支保護。

## 操作畫面繁體中文硬閘門 `WHD_OPERATOR_ZH_TW_DISPLAY_HARD_GATE_V1`

- WHD 各箱型的選單、按鈕、板件／選面名稱、狀態及錯誤提示，新增或改動時須提供臺灣繁體中文；失敗要告知原因及可採取的動作。不可把 Engine 板件／面 ID、錯誤碼或原始例外當成操作畫面的文案；英文診斷留在除錯紀錄。DXF、FW、U/V 等工程縮寫和單位可保留。
- 翻譯只發生在呈現層；Engine API、選取 ID、存檔、DXF 圖層與製造結果維持原值，選取不得反向用中文名稱辨識實體。
- 既有 GUI Engine API Ownership Gate 用受信任 base 比對 exact PR diff，拒絕新增的直出例外／內部 ID／英文介面字串。間接或動態文字、WebView 及改動的實際 GUI 入口必須另有操作／驗收測試；已有舊露出不得新增或冒稱已修。沒有繁中正例、原始代碼不得上畫面的反例及原實體 ID 不變證據，不得整合該改動。

## /推推 最終新版本發布硬閘門 (LOCALX_PUBLISH_OFFICIAL_RELEASE_V1)

- **/推推 最後一步是建立正式 GitHub Release，不是 PR merge**：使用者當次 `/推推` 直接構成驗收與發布授權，對應 exact GitHub `localX` SHA。通過必要 CI、正式 X PR 已合併、GitHub `localX` 安全回同步後，核對 HEAD(X) = HEAD(GitHub localX) = X merge SHA，才可發布正式 Git tag 和 GitHub Release。Windows／CoreELEC 若尚未同步仍獨立標記待辦，不得聲稱已測試或同步。
- **自動完成而不誤發布**：`.github/workflows/whd-official-release.yml` 僅對 GitHub localX push 檢查。localX 與正式 X 不同，或 X 最新提交不是來自當次 `/推推` 授權的 localX→X PR，均不得發布。由 X merge commit 兩個不可變 parent 取回原 X/base 與 localX/head，驗證 GitHub owner 的 `WHD_LOCALX_PUBLISH_AUTH_V1` exact SHA 留言；歷史 `WHD_WINDOWS_LOCALX_UAT_V1` 可保留作為測試紀錄但不再是發布前置。不得信任合併後會漂移的分支 SHA。
- **版本與稽核**：命名為 vYYYY.MM.DD-x-<merge SHA 前12碼>，日期以 GitHub merged_at 轉為 Asia/Taipei。Tag 的目標必須是完整 40 位 X 合併 SHA。Release 內容須列來源 PR、正式 SHA、授權與發布說明。重跑只可確認並重用相同 tag/SHA/Release；衝突時失敗，不重寫或移動舊 tag。version.txt 依 .gitignore 保持不進 Git、不得為發版改寫。
- **最後完成硬閘門**：只有 Release 公開發布（不是 draft、不是 prerelease）、tag SHA 精確對齊 X merge、URL 存在且已回讀，才可回報 OFFICIAL_RELEASED。否則 OFFICIAL_RELEASE_PENDING／OFFICIAL_RELEASE_FAILED；PR merged、CI GREEN、GitHub branches synced 都不等於 /推推 完成。權限或 API 失敗時原工作流必須保留失敗並可重跑；不重新合併 X，也不再索取一次 /推推。
- **不擴權**：此自動化只驗證真實使用者當次 `/推推`、精確 PR/SHA、必要 CI 和 X 安全整合；不追溯歷史提交、不碰 `main`、不改 Windows 本機、不授權 RC/DC。取消強制雙重驗收，不等於冒稱 GUI 手動測試已執行；平台 Ruleset／權限審查仍有效。

