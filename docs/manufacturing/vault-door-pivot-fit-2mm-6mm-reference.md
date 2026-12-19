---
whd_doc_role: REFERENCE
whd_contract: vault-door-pivot-fit-confirmed-mechanics
whd_canonical: 個人AI檔案庫/第二層_專案與SOP/04_WHD鈑金展開幾何引擎規範.md
whd_schema: WHD_DOC_META_V1
---

# WHD 金庫型外門：2 mm 後鈕片／Ø6 栓子／上下樞軸孔位

## Problem Statement

原 `門.dxf` 的上孔 Ø8.5、下孔 Ø6.4 和原 `封頭尾.dxf` 的 Ø6.4 不能只把孔心重合就當作可裝配：**外門內側有 2 mm 後鈕片，佔去上 Ø8.5 孔的一側有效直徑**。原封頭尾孔也不一定正確，不能當不可更動的加工定位 authority。

## Confirmed Product Rules（使用者已確認）

1. 金庫型外門關閉時**門正面與箱體前框正面齊平**（比較外側實體皮，不是 T 中面）。
2. **上、下、左、右各 3.5 mm 門縫**。成品門板尺寸須由箱體包外 W/H、真正 FW/板厚、開口及四向縫導出；不能用展開外框代替成形包外。
3. 後鈕片在**外門內側**，厚 **2 mm**。上孔原本 **Ø8.5**，可選 **Ø8.4**；下門孔與封頭／封尾配對孔為 **Ø6.4**；栓子 **Ø6**。
4. 上孔有效直徑：`8.5 − 2 = 6.5 mm`；選 Ø8.4 則為 `6.4 mm`。對 Ø6 栓子，理論直徑餘隙分別 `0.5 / 0.4 mm`，理論徑向餘隙分別 `0.25 / 0.2 mm`。
5. **樞軸的 Ø6 栓子中心線，才是對位 authority。** 封頭右孔、封尾右孔與下門孔沿同一樞軸；上門 Ø8.5 的圓心因後鈕片需偏離栓子軸，**不可要求四孔圓心重合**。
6. 2 mm 後鈕片從上孔 **箱內側（世界 −Z）**侵入時，將剩餘 6.5 mm 淨寬置中的栓子中心朝 **+Z** 偏移 1 mm；因此 `Z(上門孔中心) = Z(栓軸) − 1 mm`。這是上孔圓心與軸線的偏心，**不是門板整片位移**。

## Coordinate / Semantic Contract（不得模糊）

- 世界座標原點：箱體**成形包外**中心；X 向右、Y 向上、Z 向箱體前方。
- `W/H/D/FW`：操作者成形包外 mm；`T`：鈑材實際厚度；`後鈕片厚2`：**另一實體片**的厚度，不能擅自與外門 T 合併。
- `door_front_world_z`：門關閉時外門正面**外皮**，與前框**外皮**同面；此基準案例 `D=150 ⇒ Z=+75`。
- `door_mid_world_z`：門板鈑材中面，此基準案例 `75 − T/2 = 74`，不能把中面 Z=74 當正面齊平。
- `pin_axis_world_x/z`：以已解析真實封頭／封尾配對孔構成的 **共同世界樞軸線**；既有基準 DXF 孔中心不保證正確。**Z=66 是來源候選，不是所有箱體的常數**。
- `head/tail hole world center`：必須各自折後裝配投影；**封頭與封尾不可拿同一面 2D 孔直接複製或鏡像取代**。
- `upper_door_hole_world`：上門孔的**幾何大圓圓心**；它不等於 `pin_axis`。以內側鈕片佔孔、中心放置栓子，`upper.center.z = pin_axis.z − plate_thickness/2`。
- `lower_door_hole_world`：下門 Ø6.4 小孔與栓軸同心。四邊 3.5 對門板的 X/Y 整體位置有約束，**不可為了湊孔改變門板裝配位移**。
- `effective_upper_diameter`：上孔幾何直徑扣掉鈕片佔用量，**只在已確定的橫截面方向有效**；不得偷把 DXF 上孔切割直徑從 Ø8.5 改寫為 Ø6.5。


## 已存裝配來源限定（2026-12-18）

本版 `verify_saved_vault_endcap_pivot_world_sources` 不驗未知組法。先用 `project_path`／`expected_source_sha256` 重新讀取專案並由現有 Engine 組件重建真板件，傳入的 DTO 僅能與已存來源比對。讀已保存的 `AssemblyIntent`、Joint provenance、CornerType，並走 `edge_relation_for_part`、`corner_policy_from_payload` 和 `resolve_endcap_occupied_height_offset`。**已驗範圍為 legacy 預設與 source 一致的 INSERT_OVERLAY**；真 **INSERT** 會有 T=2 的 inward offset，不能繼續用舊 skin 的 Y±249 代表正確實孔；真 **WRAP_OVERLAY** 會改變 CUTTING／材料實體，也不能當舊真孔。自訂 Corner／保存 Joint 覆寫亦全部 fail closed，不用固定 ±2 mm 修點、不要把被 normalization 擦掉的原始 Joint 視為沒有編輯。對未支援組法回 `VAULT_PIVOT_SAVED_ASSEMBLY_UNSUPPORTED`，加工資格維持 false。

## 真 CUTTING／WorldSkin 來源綁定（#2517／#3654 增量）

- **只認同片孔源**：公開 `manufacturing_api.verify_saved_vault_endcap_pivot_world_sources` 接收真 `AssemblyScenePart(box_body,head,tail)`，各 Head/Tail 擁有自身 `PartRenderData.scene`、`material`、X/Y Fold、placement；其 `CirclePrimitive` 必須是 `CUTTING`、`source_type=baseline_endcap_hole`、有穩定 `source_id`、Ø6.4，且同一 `material` 必須存在對應**挖空**的內環。只見一個圈，材料沒有穿孔就 FAIL。
- **Save/Open 實體核對**：`saved_cutting_circles` 是獨立保存／重開來源的原孔身分及 UV、半徑見證；與當下真 FinalScene source id、孔心及半徑不符即拒絕。頭、尾獨立核對，不用另一片的圓或鏡像代替。默認右側；左側只能明示選 `side=left`，不得混借。
- **世界孔心計算**：原圓心在 Flat UV 中屬被切掉的材料，不能直接拿一張三角形在洞內插值。沿真材料內環外側取四組相反的**實料**見證點，每點同時從該片 `build_joint_world_geometry` 的正、反 `MappedSkinTriangle.flat/world` 投影，再取皮膚中面，四點相對平均得孔的世界中面中心；四點投影不能一致定義平面或離開真材料，就拒絕。不得從舊 `Z=66`、bbox/offset 或送進來的世界 tuple 反算孔源。
- **假軸 hard gate**：即使候選仍在箱體成形包外內，任意 X/Y/Z 也不是孔。可選 `requested_head_world`、`requested_tail_world` 只作對照，與真 Head/Tail 來源映射中心不符即 `VAULT_PIVOT_ENDCAP_FAKE_WORLD_AXIS`；頭尾置換、左右置換、來源保存後變更、CUTTING 圓與材料孔不符均拒絕。
- **製造界線不變**：本 API 的結果固定 `status=VERIFIED_ENDCAP_SOURCE_ONLY`、`manufacturing_authorized=False`；真孔來源吻合**不等於**銷行程、後鈕片/Ø6 栓子、門外皮齊平、四縫、開闔完成。銷行程仍須量真三維材料遮擋；不可因單一孔穿透便宣稱 `|Y|273..275` 可穿銷。本批不改原門／封頭尾 DXF、正式製造或 #3317。

## Current State / RED Evidence（診斷，不是加工母規則）

來源 `looaeedr/whd@c1ff54e0f3ae63cdf502ac7ddae4bd0e7d1eb9f5` 的原始基準圖：門上孔 Ø8.5、門下孔 Ø6.4；封頭尾兩側 Ø6.4，原孔不是已驗的共同同軸保證。現行 Engine 的 `baseline_scene_adapters` 會把基準孔隨板件拉伸，這不會自動把 2 mm 後鈕片的實體佔孔與門縫、前框齊平、成形世界孔軸一起驗過。不能把 `old DXF hole == source of production hinge` 當作成功判準。

**來源界線修正：**本期 Head/Tail 世界孔輸入仍是「候選座標」而非已綁定真正 Engine WorldSkin／CUTTING 孔身份。超出 W/H/D 成形包外的孔（H550 卻 Y=±400）立即拒絕；在包外內也不代表其真的位於相應板料。正式解鎖須從 Head/Tail 本身的真孔與真 3D UV 組裝解析來源，不能只接受外部 tuple。\n\n以 **W500/H550/D150/T2/FW25、四邊 3.5、基準候選 `pin axis=(X210.5,Z66)`** 為**數值示例**，計得門成形包外 `435×485`、門正面 `Z75`、中面 `Z74`。這些是明確條件下的數值示例，**非所有金庫型的固定輸入**。

| 孔位 | 候選 X | 候選 Y | 候選 Z | 角色 |
|---|---:|---:|---:|---|
| 封頭右孔 Ø6.4 | 210.500 | +249.000 | 66.000 | 栓軸（來源候選） |
| 外門上孔 Ø8.5 | 210.500 | +240.500 | 65.000 | 圓心與栓軸差 1 mm |
| 外門下孔 Ø6.4 | 210.500 | −240.500 | 66.000 | 栓軸 |
| 封尾右孔 Ø6.4 | 210.500 | −249.000 | 66.000 | 栓軸（來源候選） |

沿用示例門折邊料長左19／右15／上15／下15、原有 90° 向內折的 Flat 映射，得到門下孔候選 Flat `(445, 7)`、上孔候選 Flat `(445, 505)`。**不得**把這兩對數字直接覆寫基準 DXF 或推廣至任意 W/H/D/FW/T；須由 Engine 以當下 Fold/BEND 算，且真原始材料是否容納整孔必須核對。

## Solution / Engine Hard Gate

- 以**公開 Engine API** 接受成形包外尺寸、真正門折線、分別已解析的封頭／封尾**世界 3D 孔中心**和後鈕片佔用側，計算候選；GUI/CADSplit 不得另寫製造公式。
- 計算前必須確認：四縫各3.5；門外皮與箱體前框外皮齊平；上孔 Ø8.5（或使用者允許 Ø8.4）／下孔 Ø6.4／封頭尾 Ø6.4／Ø6 栓子；2 mm 後鈕片由內側佔孔；頭尾孔**X/Z 軸線一致**；上下孔都落在真實板料與折邊容許區內。
- 錯誤包含：把 Ø8.5 上孔圓心與 Ø6 栓軸強迫相同、錯誤前後方向、頭尾 X/Z 不同軸、Z=66 硬寫成預設、四縫不是3.5、以中面代外皮、孔圈跨出板料、直徑負餘隙、非法 NaN/布林／未驗證來源。上述不得宣稱 **MATCHED / MANUFACTURING_READY**。
- 候選 API 輸出必須標記 **`UNVERIFIED_ASSEMBLY_CANDIDATE`、`manufacturing_authorized=False`**，加工資格 API 明確拒絕，不能讓 caller 把 bool 改成 True 放行。
- 正式製造的完整放行另需由**真實 Engine 幾何**核對：單片材質、外門／後鈕片相對世界位置、Ø6 栓子實體可裝入、軸線共線、裝配上下實際銷長與接觸、門開闔掃掠不干涉、前框齊平／四向 3.5、Save→Reload、2D/3D、真 DXF 寫出重開；在證據不足前保持 blocked。

## User Stories

- 設計者：輸入真 W/H/D/FW/T/折法與外門後鈕片，立即得到候選上下孔位置、明示偏心、餘隙，不能被現有孔誤導。
- 製造者：只有完成完整同源 3D 與 DXF 重新開檔驗證才取得製造資料，否則明確知道哪一條件未證明。
- 後續 AI：必須先讀本規格與 AGENTS、CURRENT 04，在同一世界座標比較栓軸，而非只比較各孔的 2D 421 mm 距離或四個圓心。

## Implementation Decisions

- Engine candidate owner：`ae_engine/vault_door_pivot_fit.py`；透過 `ae_engine.manufacturing_api` 公開。禁止 GUI 持有第二套偏心公式。
- 本期**不修改**原 `基準檔/金庫型/門.dxf`／`封頭尾.dxf`，不改正式製造出圖資格，也不把 `Z=66` 列為 canonical 固定常數；待真實後鈕片/栓子組裝驗過後才由既有 Engine 正式出圖鏈更新孔位。

## Testing Decisions

- 500/550/150/T2 示例的完整四孔 World 與兩孔 Flat 投影及上下有效餘隙。
- 負例：四縫變動、錯誤佔孔側、端孔不共軸、上 Ø6.4 冒充 Ø8.5、后鈕片非2、Z/front 不齊、頭尾世界來源缺失、孔破折邊、無法裝入 Ø6 栓子、NaN/Bool。
- Engine headless 定向 RED→GREEN；提交同 SHA 的 GitHub CI 完整產品回歸；不得以測試候選 PASS 冒充正式製造驗收。

## Out of Scope / Open Items

- `pin_axis Z=66` 仍為原封頭尾孔延用**候選**；原封頭尾孔可能也需修。未給出真實後鈕片接觸面、栓子軸承長度及門掃掠實體驗證前，不自定最終加工座標。
- 不更動門板折法、門框裝配或其他箱型；不在 GUI 新增公式，不動正式 X。

## Evidence / Traceability

- 使用者本次明確確認：上下左右 3.5 mm；關門正面齊平；外門內側 2 mm 後鈕片；上 Ø8.5／可 Ø8.4；Ø6 栓子；上下孔不單純孔對孔。
- 權威：`AGENTS.md`（3D 包外及 GUI/Engine 硬閘門）、AI 庫 CURRENT 04、CURRENT 07、`ae_engine/sheetmetal_part_adapters.py::calculate_door_finished_size`、`ae_engine/assembly_geometry_primitives.py`、`ae_engine/assembly_geometry_folded_mesh.py`、真 `基準檔/金庫型/{門,封頭尾}.dxf`。
- `AI協助.md` 的施工端／獨立驗證與 Dot 同串流程保持原樣，不以文件或留言當成產品施工完成。