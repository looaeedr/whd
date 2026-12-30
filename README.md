---
whd_doc_role: REFERENCE
whd_contract: repo-overview
whd_canonical: null
whd_schema: WHD_DOC_META_V1
---
<!-- WHD_DOC_ROLE role=REFERENCE contract=repo-overview -->
> **[REFERENCE]** 本 README 只提供專案概覽；現行架構摘要以 CURRENT 規範及公開 Engine API 為依據，不取代正式製造契約。
> Current authority pointers：
- `個人AI檔案庫/第二層_專案與SOP/09_WHD_Canonical_Authority_Map.md` — contract/role ownership map。
- `個人AI檔案庫/第二層_專案與SOP/04_WHD鈑金展開幾何引擎規範.md` — 現行 `ae_engine` 製造架構、公開 API 與 Certified Registry boundary。
- `AGENTS.md`（日常施工明確讀取 `ref=localX`，正式發布查核才讀取 X `cleanup/2d-3d-sync`）— `/派工` 雲端施工、使用者當次明確 `/接手` RC 施工、治理白名單 PR、產品 `localX` 與當次 `/推推` 正式發布的 CURRENT 權限／驗收入口；舊 Phase6 Preflight receipt 已退役，GitHub 預設分支為 `localX`；歷史 `main` 不是現行權威，預設分支不取代明確 ref 與發布授權。

# WHD 板金展開自動化系統 (Sheet-Metal Unfolding Geometry Engine)

WHD 鈑金展開自動化系統是一套專為鈑金箱體加工設計的 2D 自動展開與 DXF 生成引擎。本系統已全面揚棄傳統「硬編碼頂點陣列 (Hardcoded Vertex Arrays)」與「單一零件獨立座標演算法」的舊式做法，採用現代幾何拓撲 (Topology) 與布林運算 (Shapely Polygon Boolean) 的核心架構。

---

## 核心製造責任與資料流

WHD Engine（`ae_engine/`）是唯一製造權威。箱型差異由 Cabinet Family 與 ManufacturingPolicy 管理，實體板件的身分、折彎與裝配由 Topology 定義。現行資料流如下：

```text
操作輸入／已保存 Project（可信 canonical state）
    ↓
Cabinet Family + physical-part Topology + Fold／Assembly Intent
    ↓
ManufacturingPolicy + ManufacturingContext／PartSpec
    ↓
Certified Registry／Family policy resolution
    ↓
Engine authoritative Final Material + BEND + Features + FinalScene
    ↓
同源 2D 展開／單板與組合 3D／符合資格的 DXF／Save → Reload
```

- 公開 Python 製造入口為 [`ae_engine/manufacturing_api.py`](ae_engine/manufacturing_api.py) 與 [`ae_engine/contracts.py`](ae_engine/contracts.py)。以 `ManufacturingResolveRequest` 送入既有實體來源，由 Engine 回傳 `ManufacturingResolveResult`，正式出圖走公開 Engine writer。
- WHD GUI 負責操作輸入、選取、格式檢查、呼叫 Engine、顯示結果與錯誤；不另算折彎、孔位、截角或 DXF。CADSplit 的整合目標是使用同一公開 API；只存在介面或可預覽並不代表端到端製造接線完成。
- Certified Registry 命中時採用已認證規則；未命中或來源不足須沿既有候選驗證與拒絕流程。CHECK／預覽不是正式製造資格，禁止以第二套公式或回退出口冒充正式結果。
- 早期 `sheetmetal_geometry.py → ae.py → gui.py`（Layer A/B/C）為歷史架構，不是現行製造責任鏈。完整規範以 [AI 庫 04《WHD 鈑金展開幾何引擎規範》](./個人AI檔案庫/第二層_專案與SOP/04_WHD鈑金展開幾何引擎規範.md) 的 CURRENT 內容為準。

---

## 目前的板件與組合範圍

以下為程式中已有的板件／操作類別，不表示任意箱型、尺寸、來源及組合已取得正式製造資格；實際能力仍由 Engine Family、公開 API、實體身分及來源驗證決定。

- 門板、延伸門板及多門格。
- 箱身、延伸箱身、受電箱分片箱身。
- 封頭／封尾（依各自 Family／PartSpec）。
- 指示燈盒、小門與底板（含受電箱 NFB 適用配置）。
- 中隔板（Divider）、內門板及內門框。
- 自訂折彎板件及適用的固定片、蓋板。
- 多 Set／Bay 受電箱組合、聯接及適用的拉線箱開口／蓋件。

單板件不需要 Set／Bay 時不強制建立；已實作類別不能取代每個適用製造操作的資格驗證。

---

## 金庫型封頭／封尾裝配基準

預設「嵌入貼外」：封頭裝箱身上端，封尾裝下端。以每片板件自身為準，上方 FW 邊貼外；左右和下方嵌入箱身。驗 V 前先用未開 V 的預設裝配對位；下方 V 只換所選下角，上方靠邊框的留肉按已確認案例留平，不能跟中段一起折。成形包外從實體外皮量，不用板厚中心距。接法與驗收細節以 [AI 庫 07《Phase6 尺寸語意與標準截角母規則》§13](./個人AI檔案庫/第二層_專案與SOP/07_Phase6尺寸語意與標準截角母規則.md#13-insert_overlay嵌入貼外) 為準。

---

## 🚀 快速開始

### 環境需求

- Python 3.12：目前產品 CI 與 Windows x64 打包使用的版本；不宣稱未驗證的最低 Python 版本。
- Tkinter（桌面 GUI）、Shapely、ezdxf、jsonschema、rfc8785；依 `requirements.txt` 安裝必要依賴，實際桌面／測試需依既有 CI 與 GUI 環境安裝相關套件。
- Windows 正式 EXE 打包依現行官方 Release workflow，與開發環境分開。

### 安裝依賴

```bash
python -m pip install -r requirements.txt
```

### 啟動 GUI（開發環境）

```bash
python gui.py
```

### 定向測試

依工單和 `AGENTS.md` 使用 `tools/quick_test.py` 指定實際測試；完整產品回歸以 GitHub Actions 的 WHD Product Regression canonical 測試與分片為準，不以任意本機 `pytest` 宣稱全部驗收。

---

## 📖 系統文件與交接指南

現行權威入口以本頁開頭 AGENTS.md、AI 庫 04／07／09 為準：

- [AGENTS.md](AGENTS.md) — 施工、驗收、明確 ref 及發布權限。
- [handoff/00_AI_HANDOFF_README.md](handoff/00_AI_HANDOFF_README.md) — 相容入口，僅導向 CURRENT 規範。
- 其他 handoff 架構／工廠規則／零件對照／開發規範屬歷史快照，不作現行製造權威。

---

## 📄 授權與維護
© WHD Sheet Metal Automation System. All rights reserved.
