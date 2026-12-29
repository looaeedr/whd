---
whd_doc_role: CURRENT
whd_contract: phase6-dimension-semantics
whd_canonical: null
whd_schema: WHD_DOC_META_V1
whd_doc_id: WHD-SOP-PHASE6-DIMENSION-SEMANTICS
---
# Phase6 尺寸語意與標準截角母規則

## [CURRENT] 名稱與 Family 補償硬性對照

- `OVERLAY = 貼外`。
- `INSERT_OVERLAY = 嵌入貼外`。
- `包覆貼外 = 高階 preset`。
- `WRAP = 下方局部包覆 Joint`；**包覆貼外 ≠ OVERLAY ≠ WRAP**。
- Receiving EndCap D core = `D - 2T`。
- Vault EndCap D core = `D - 3T`。
- `40×23 + 16×4` 只能標為 linked-FW INSERT_OVERLAY fixture，不能套用到純貼外。
- **[CURRENT，2026-12-10]** `ENDCAP_TOP_OVERLAY_STANDARD_V1@4` 適用有前折、X 向左右不折的純貼外，不限箱型。沒做側折即 `side_fold = 0`；截角主寬用對應側的箱身成形包外 FW，主深保留既有 `ytop1 + FW料長 − T`。
- **[HISTORICAL]** `ENDCAP_TOP_OVERLAY_STANDARD_V1@3` 的 `40×39 + 15×2` 僅記舊規則（T2、名義側折15、FW料長25、前折16）。不能當 @4 範例答案，也不代表貼外實際有側折。

> **狀態：最高優先級機械語意規格（2026-08-30 使用者逐條確認）**
>
> 本文件專門固化 Phase6 最容易被 AI 混淆的三件事：
>
> 1. **包外尺寸 / 料尺寸 / 成形後板件尺寸**到底是哪一層；
> 2. **STANDARD 標準截角**如何由折彎線自然得到；
> 3. `INSERT / OVERLAY / INSERT_OVERLAY / WRAP / RETAIN / EXTRA_CUT` 如何只能從 STANDARD 衍生，禁止每一種類型自己發明一套截角公式。
>
> 若本文件與 2026-08-30 以前的 `CONTEXT.md`、`截角類型.md`、WHD 幾何規範、Certified Registry 舊公式說明或舊 regression 數值衝突，**以本文件的「尺寸語意與 STANDARD 母規則」為準**。舊數值可保留作歷史 fixture/evidence，但不得反過來推翻本文件已確認的物理語意。

---

# 0. 先讀：禁止再混用的詞彙

## 0.1 「包外尺寸」不是「外側包覆」

這兩個詞只有中文字接近，機械意義完全不同：

- **包外尺寸**：尺寸量法。表示折彎成形後，量外側面所得的尺寸。
- **外側包覆 `WRAP`**：裝配 / Joint 語意。表示某板件在指定位置包覆另一板件，並依該位置的目標面形成局部截角/留肉/多切。

**禁止**看到「包外」兩字就判斷 `WRAP=True`。

**禁止**因為 `WRAP` 開啟就把 15 料改成 18、19、20。折邊的料尺寸與其包外尺寸有自己的固定轉換；WRAP 是另外一層裝配語意。

---

## 0.2 「貼外 `OVERLAY`」不是「包外尺寸」

- `OVERLAY` 是組合語意。
- 「包外尺寸」是尺寸語意。
- `OVERLAY` 的核心物理意義是：**指定的成形面要和對方的目標面齊（面齊）**。

因此不能把 `OVERLAY` 粗暴翻譯成「沒有折彎，所以直接用 W」，也不能把所有 `+T / +2T` 都叫作 OVERLAY 補償。

---

## 0.3 「料尺寸」與「包外尺寸」一定分欄保存

同一段板金必須能同時知道：

- 操作員/成形語意的包外尺寸；
- 板材上實際直線段的料尺寸；
- 折彎方向；
- 左右兩端目前實際存在幾條相鄰折彎；
- 由哪一條規則把包外轉成料。

**禁止**把包外值直接塞進 Fold Profile 的 material `len`，再由另一層重複加 T。

---

## 0.4 對話中的尺寸省略規則（AI 必須遵守）

### UI / 操作員輸入欄位

使用者在 GUI / 操作員輸入層看到的 W/H/D/FW 等尺寸，依本專案約定是**包外尺寸**。

例如：

```text
W=400
H=500
D=200
```

表示完整箱體的包外目標尺寸。

### 討論折邊時未特別說「包外」

如果使用者在製造討論中只說：

```text
左右折 15
內邊框 16
FW 25
```

而**沒有特別說「包外」**，一律先按**料尺寸**理解。

例如 T=2：

```text
料 15 -> 若只有 1 個相鄰折彎 -> 包外 17
料 16 -> 若只有 1 個相鄰折彎 -> 包外 18
料 25 -> 若左右各有 1 個折彎 -> 包外 29
```

這條語言約定非常重要。AI 禁止把「使用者沒說包外的 15」自動當成包外 15。

---

# 1. 全系統尺寸分層

所有 Family、所有板件都使用同一套尺寸層級。不得把這套規則寫成「Receiving 專屬」。

## 1.1 第一層：整體輸入包外尺寸

典型：

```text
W / H / D
```

例如：

```text
W=400, H=500, D=200, T=2
```

代表組裝完成後整個箱體的包外目標。

### 拉線箱左側單片外貼平板蓋（2026-12-02 使用者確認）

此單一操作保留原箱體輸入尺寸。W637 拉線箱加裝左側 T4 外貼平板蓋時，箱身仍為 W637，蓋板沿原箱身左側 Engine MountFace／外皮貼合，成品包外寬為 W641；不得縮窄箱身或移動既有箱身、封頭、封尾、前蓋。H、D 與其他原板位置維持原來源。本例的平板尺寸須從原側面實際外皮投影，沿既有平板外貼 1 mm 平面間隙求得；此為左側操作的已確認例外，不推廣成其他面、折邊蓋、內嵌蓋或開孔的通用規則。

---

## 1.2 第二層：各板件自己的成形包外尺寸

組合方式會先決定「某一片板件成形後本身應該多大」。

**這一步發生在料尺寸換算之前。**

例如 D=200、T=2：

- 箱身深度包外 = 200。
- 封頭 / 封尾為了裝入並保持各面正確，成形主面深度包外 = **198**。

已確認：這個 198 是**封頭 / 封尾自己的成形包外深度**，不是由 200 直接扣折彎數所得的料尺寸。

也就是：

```text
整體輸入 D=200
    -> 箱身成形包外 D=200
    -> EndCap 成形包外主面 D=198
    -> 再依 EndCap 自己的實際折彎 topology 換算料尺寸
```

**禁止**把「板件因裝配關係先變成 198」和「折彎換料再扣 T」混成同一步。

---

## 1.3 第三層：料尺寸

料尺寸是板材展平時，每一個直線材料段的實際長度。

全系統通則：

```text
料尺寸 = 包外尺寸 - (該材料段目前實際相鄰折彎數 × T)
```

相鄰折彎數由**當下真正存在的 Topology**決定：

- 0 個相鄰折彎 -> 扣 0T
- 1 個相鄰折彎 -> 扣 1T
- 2 個相鄰折彎 -> 扣 2T

若一條折彎被刪除，該折彎線消失的同時，左右相鄰材料段的「相鄰折彎數」也必須立即重新判定並重算料尺寸。

**禁止**刪掉 BEND 線但沿用原本 `-2T` 的 material length。

---

## 1.4 正負號只表示折彎方向

例如操作員語意：

```text
-24
```

其中：

- 尺寸大小 = 24
- `-` 只表示折彎方向 / orientation
- 負號不參與料長加減
- material segment length 必須是正長度

---

# 2. 展開尺寸與折彎線位置

## 2.1 展開總尺寸不另發明公式

每一段先由包外尺寸轉成正確料尺寸後：

```text
展開總長 = 所有料尺寸段直接相加
```

折彎線位置也是同一份料尺寸的 cumulative sum。

例如料尺寸：

```text
22 / 346 / 16
```

則：

```text
第一條 BEND = 22
第二條 BEND = 22 + 346 = 368
材料最外緣 = 22 + 346 + 16 = 384
```

**展開總尺寸與折彎線位置必須使用同一份料尺寸段。**

禁止：

- UI 算一套展開總長；
- 2D BEND 再算另一套 cumulative sum；
- 3D 再自己反推一次。

---

## 2.2 截角 / 開孔不改展開 W×H

例如原始展開料是：

```text
400 × 500
```

角落切掉 15×15，展開尺寸仍是：

```text
400 × 500
```

截角、止裂、孔洞、局部挖料：

- 會改 material polygon shape；
- 會改面積；
- **不會改原本由料尺寸段累加得到的 blank W×H。**

因此禁止用「截角後 final material polygon 的 bbox 變小」反推 blank W×H。

只有以下情況才重算 blank：

- 包外段尺寸改變；
- 折彎 Topology 改變；
- 實體板件拆分方式改變。

---

## 2.3 二件式 / 三件式必須逐片算

多片結構不得先算整體箱身展開，再從整體結果切分。

每一片實體板件都必須：

```text
自己的包外段
-> 自己當下存在的 Fold Topology
-> 自己的料尺寸段
-> 自己的 BEND cumulative sum
-> 自己的展開 W×H
```

至少要分別保存：

### 二件式

- 左箱身 blank
- 右箱身 blank

### 三件式 W 分割

- 左片 blank
- 中片 blank
- 右片 blank

### 三件式側背分離

- 左側板 blank
- 後面板 blank
- 右側板 blank

### 其他

- Head blank
- Tail blank
- Door / Base / Indicator 等每片各自 blank

禁止只有一個「箱身總展開料」去猜多片尺寸。

---

# 3. 後面板（Receiving 側背分離）

## 3.1 後面板是完全平板

使用者已確認：

> **後面板完全沒有折彎。**

所以：

- 不進 BA / BD / K-factor；
- 不套「每相鄰折彎扣 T」；
- 成形平板尺寸就是裁料尺寸。

---

## 3.2 後面板寬度

已確認公式：

```text
BackPanelWidth = W - T - T - 0.5T
               = W - 2.5T
```

例如：

```text
W=800, T=2
BackPanelWidth = 800 - 5 = 795
```

舊程式 / 舊文件的：

```text
W - 0.5T = 799
```

**已被本規則判定為錯誤舊規則，不得再作正式 Source of Truth。**

---

## 3.3 後面板高度

後面板高度依 Head / Tail 組合後對外部高度的占用決定：

```text
BackPanelHeight
= H
- HeadOutsideOccupancy
- TailOutsideOccupancy
```

目前已確認的端部外占語意：

- INSERT：0T
- OVERLAY：1T
- INSERT_OVERLAY：1T

例如 H=1600、T=2：

- INSERT + INSERT -> 1600
- OVERLAY + INSERT -> 1598
- INSERT + OVERLAY -> 1598
- OVERLAY + OVERLAY -> 1596
- INSERT_OVERLAY + INSERT -> 1598
- INSERT_OVERLAY + INSERT_OVERLAY -> 1596

因後面板完全平板，所以這個寬 × 高即為該片平板裁料尺寸。

---

# 4. EndCap / Tail Y 方向完整尺寸鏈

以下用使用者確認的例子：

```text
整體輸入 D=200
T=2
```

## 4.1 四段物理語意

Y 向由外到內/另一側依現有程式名稱對應：

| 程式名稱 | 實際物理意義 |
|---|---|
| `ytop1` | 內邊框，放門 |
| `FW` | 邊框 |
| `D` 主面 | 箱子的深度主面 |
| `ybottom1` | 與箱身接觸、焊接的折邊 |

---

## 4.2 已確認的包外與料尺寸

T=2 時：

### 內邊框 `ytop1`

```text
料 = 16
包外 = 18
```

### FW 邊框

```text
料 = 25
包外 = 29
```

### EndCap 深度主面

整體輸入 D=200，但 EndCap 自己的成形主面包外深度：

```text
198
```

該主面上下兩端都有實際折彎，因此：

```text
料 = 198 - 2T
    = 194
```

### 下方焊接折邊 `ybottom1`

```text
料 = 15
包外 = 17
```

---

## 4.3 Y 向總展開料

```text
16 + 25 + 194 + 15 = 250
```

所以：

```text
Y blank = 250
```

BEND cumulative position 亦由同一鏈得到。

---

# 5. EndCap / Tail X 方向：INSERT 基準

以下以：

```text
W=400
T=2
```

## 5.1 左右焊接折邊

左右 X 折邊物理語意與 Y 下方焊接折邊相同。

未特別說包外時：

```text
左右折 15 = 料尺寸 15
```

T=2、單一相鄰折彎時：

```text
包外 = 17
```

---

## 5.2 INSERT 下 X 主面成形包外

箱身整體包外 W=400。

封頭 / 封尾要嵌入箱身內：

```text
EndCap X 主面成形包外 = W - 2T
                       = 396
```

注意：396 是**板件成形包外**，不是料尺寸。

主面左右兩端都有折彎：

```text
X 主面料 = 396 - 2T
         = 392
```

所以一般 INSERT、有左右折彎時：

```text
15 + 392 + 15 = 422
```

因此：

```text
X blank = 422
```

---

## 5.3 同片折線處的板厚與成形包外（2026-12-18 使用者確認）

同一片料、同一道折線的兩側相鄰折面，各自加厚後在折線接合區有共同占位，本來就是折彎成形的厚度語意。這是同一份材料，成形實體只能計一次，不是兩片板互撞；不得因這個中間重合削掉留肉或加大截角。

使用者確認的 **T2 驗收例**：在實際兩端都有相鄰折彎、各計一個 T 的基準，`442 + 2T = 446 mm`；單一相鄰折彎的折邊料長 15，`15 + T = 17 mm`。446 與 17 才是各例成形外皮的包外量測。上述是有指定折彎拓撲的例子，不能硬套到無折、缺一側、不同 Family／Joint 或已經是包外的尺寸。禁止重複補 T 或把此尺寸差當成折彎補償量。

接合與碰撞驗收依 CURRENT 04／AGENTS 的 `WHD_SAME_SHEET_BEND_SOLID_GATE_V1`；本段不改動原截角母規則或發明新的 R／BA、留肉尺寸。

---

# 6. OVERLAY X 向：必須保留兩層不同的 +2T 語意

這是 AI 最容易再次混掉的地方。

已確認的正確鏈：

```text
X 主面料 = 392
```

原本左右有折彎，因此先補回**原本折彎造成的包外補償**：

```text
392 + 左1T + 右1T = 396
```

這個 396 是原本的**成形包外基準**，即使左右 X BEND 在 OVERLAY 下消失，這個成形基準不能被抹掉或重新定義。

之後才套 `OVERLAY` 的「面齊」裝配語意：

```text
396 + 貼外語意 2T = 400
```

所以完整鏈是：

```text
392 料
 -> +2T（原本左右折彎的包外補償）
 -> 396 成形包外基準
 -> +2T（OVERLAY 面齊語意）
 -> 400 與箱身外框面齊
```

**這兩個 +2T 絕對不是同一件事。**

禁止簡化成：

```text
沒有折彎，所以 X=W
```

即使最後數字碰巧等於 W，這種簡寫會失去製造語意，之後必然造成回歸。

---

# 7. STANDARD：所有截角的唯一母體

## 7.1 STANDARD 永遠不變

使用者已確認：

> STANDARD 之所以叫 STANDARD，就是它「死死的」固定在那裡。
>
> 它不代表每一種工法都一定最好看、最好裝、最有間隙；它是永遠不變、永遠可以回復與比較的幾何母體。

因此：

```text
ActualCorner
= STANDARD
+ Semantic Delta
```

而不是：

```text
INSERT 有一套獨立公式
OVERLAY 再有一套獨立公式
INSERT_OVERLAY 再有一套獨立公式
WRAP 再有一套獨立公式
```

任何 CornerType / Assembly Intent 的調整值都必須能說清楚：

- 從 STANDARD 哪一個區段出發；
- 為什麼要少切（留肉）；
- 為什麼要多切；
- 目標是面齊還是進內緣；
- delta 是多少；
- delta 是否可調。

---

## 7.2 STANDARD 的幾何定義

**標準截法 = 從材料外緣截到該方向「最內部的折彎線」。**

不是第一條折彎線。

不是某個 CornerType 自己定義的固定尺寸。

不是 3D solver 任意給的一個 bbox。

---

# 8. EndCap / Tail STANDARD 範例

沿用 T=2、Y 料鏈：

```text
內邊框 = 16
FW = 25
D主面 = 194
下折 = 15
Y總料 = 250
```

X 左右折料：

```text
15
```

## 8.1 上方 STANDARD

Y 向最內部折彎線距外緣：

```text
16 + 25 = 41
```

X 向側折：

```text
15
```

所以：

```text
上方 STANDARD = 15 × 41
```

---

## 8.2 下方 STANDARD

X 側折：15。

Y 下折：15。

所以：

```text
下方 STANDARD = 15 × 15
```

---

# 9. STANDARD 截角後不同 X 區段的成形包外狀態

這一節是理解 INSERT / OVERLAY / 二級截角的關鍵。

Y 總料：

```text
250
```

上方 STANDARD：41。

下方 STANDARD：15。

若只看最外側 X=0~15 的截角帶：

```text
250 - 41 - 15 = 194
```

但是**不能把整個上方截角區都簡化成 194**。

因為 X 向還存在 FW 的 25 料寬區段。

完整分區：

## 9.1 X = 0 ~ 15

上、下對應折彎都在截角區被切掉：

```text
成形包外狀態 = 194
```

---

## 9.2 X = 15 ~ 40

`40 = 15 + FW料25`

這個 FW 區段：

- 上方折彎在 STANDARD 截角區被切掉；
- 下方折彎仍存在。

因此：

```text
194 + 1T = 196
```

所以 STANDARD 在 FW 區段形成：

```text
196 包外
```

---

## 9.3 X > 40

上下折彎都存在：

```text
194 + 2T = 198
```

即正常 EndCap 主面成形包外：

```text
198
```

因此同一片板，從外往內自然形成：

```text
194 -> 196 -> 198
```

這不是三套公式，而是 STANDARD + 實際還存在的折彎所自然形成的三個區段狀態。

---

# 10. OVERLAY（貼外）上方截角語意

## 10.1 貼外的母語意 = 面齊

`OVERLAY` 的核心不是「少一條折彎」或「固定 +T」。

核心是：

> **指定的成形面要和對方的目標面齊。**

---

## 10.2 上方截角後的中間段（2026-12-10 使用者確認）

**中間段 + 左箱身包外 FW + 右箱身包外 FW = 輸入 W**。

同一 W、左右包外 FW 相同時，有側折／無側折的中間段必須相同。左右 FW 不同時，分別取同側成形尺寸，不得把其中一側乘二。驗收讀取 Engine 的 CUTTING 與實際有限 BEND 所界定的中間段，並用折後 3D 查干涉。展開總寬、截角起點及單側切除寬在不同拓撲下可以不同；不可拿它們冒充中間段，也不延伸折線補答案。

- 平 X 純貼外：左右沒有實際側折，不可從預設、基準檔或舊存檔挪用名義 `yl1/yr1` 當作現行 `side_fold`。成形包外 FW 由箱身同側實際 Fold Profile 和板厚解析，不寫死尺寸、不按箱型名稱分流。
- 成形包外 FW 不是展開 FW 料長：以具備兩端折邊的已驗案例，FW 料長 25、T2，成形包外 FW 為 29。W400 左右各 29 得中間段 342；料長 30、T3 左右各 36 得 328。這兩組數值是回歸樣例，不是預設。
- STEP 深度留肉仍只依貼外接合面：前折 16、FW 料長 25、T2 時主深 39。成形 FW 不能寫回料長欄位；也不能為了避撞改 W 或改另一端的工法。
- 縮小截角可能露出原先被切掉的孔。折後干涉驗證、2D 與 DXF 使用同一份 PartSpec 原始孔與材料，保留既有一致性與干涉拒絕，不以綠燈標籤取代真相交證據。

---

## 10.3 下方此時不跟著留肉

使用者已確認：

> 下方不是跟該目標面齊，所以**不能因為上方 OVERLAY 留肉，就把下方也一起留肉**。

因此在這個上方 OVERLAY 語意中：

```text
下方 STANDARD 15×15 保持不變
```

**禁止**把「貼外 = 上下各留 1T」當成通則。

留肉必須看**哪個局部面需要面齊**。

---

# 11. INSERT（嵌入）上方截角語意

## 11.1 嵌入的母語意 = 進到對方內緣

以 D=200、T=2：

箱身內緣：

```text
196
```

STANDARD 在 FW 區段也自然是：

```text
196
```

但嵌入不能只是「剛好等於內緣」；工法上需要進得去，所以：

> **INSERT 在 FW 區段相對 STANDARD 做多切，使該區段成形包外 < 196。**

---

## 11.2 INSERT 仍是一級截角

非常重要：

**INSERT 有多切，不代表它變成二級截角。**

若幾何仍只有一個連續的一級切除輪廓，就仍是單級 / 一級截角。

禁止把「FW 區段需要多切」錯叫成「INSERT 二級截角」。

---

## 11.3 INSERT 預設多切量目前不得猜

已確認的是：

- 作用區：STANDARD 的 FW 區段；
- 方向：多切；
- 目的：讓 196 變成 `<196`；
- 數值可以依工法調整。

**本次對話沒有重新確認 INSERT 的正式預設多切量。**

因此 AI / 程式修改前不得自行把 `0.5T`、`1T` 或其他歷史值宣告為新標準；必須回查已認證資料或向使用者確認。

---

# 12. 二級截角的正確定義

## 12.1 二級截角不是「某個參數存在」

二級截角只有在**實際 CUTTING 幾何出現第二個階梯 / 第二個獨立切除區**時才叫二級。

以下都**不能**單獨證明它是二級：

- 有 `secondary_retain_t` 欄位；
- 有 0.5T；
- 有 FW；
- 有多切；
- 有 INSERT。

---

## 12.2 STANDARD 自然分區是理解基礎，但不等於自動二級

STANDARD 會因多條折彎線形成：

```text
194 / 196 / 198
```

不同 X 區段。

這些區段是**成形狀態分區**。

只有當最終 CUTTING 真正形成第二個 step / L shape / secondary band，才是幾何上的二級截角。

---

## 12.3 `0.5T` 不能被偷換成「二級截角定義」

歷史資料中有 `secondary_retain_t=0.5T` 等參數。

它只能代表某一已認證工法在 secondary 區域的**可調 delta / 留肉量**。

禁止寫成：

```text
二級截角 = 0.5T
```

更禁止把 0.5T 套到 INSERT 一級截角。

---

# 13. INSERT_OVERLAY（嵌入貼外）

## [CURRENT] 金庫型封頭／封尾：先核對預設裝配，再改局部 V

- **預設裝配基準**：新開金庫型、未開 V，採 `INSERT_OVERLAY`（嵌入貼外）。封頭裝在箱身上端、封尾裝在下端。對每片封頭／封尾，按**板件自身**的邊義：上方 FW 邊是 `TOP=OVERLAY`（貼外）；左、右和下方是 `LEFT/RIGHT/BOTTOM=INSERT`（嵌入箱身）。板件自身的上方邊不可誤讀為世界座標的箱頂；封尾單件的對接邊也不是要在封尾自身焊邊或補面閉合。
- **下方 V 只取代所選下角的原截角**：#3317 的左右下角 V 以同一原始展開料和既有 BEND 生成；每角保留兩條向內收斂的斜切邊，不得以 L 形直角缺口或單倒角代替。原上框接法、非選區 CUTTING／BEND、箱身與裝配位置不得跟著變。在 #3317 已確認的上框留肉案例，靠邊框的兩側留肉保持在原平面，只有中段按原折線折；不得把留肉一起折起，或因下方採 V 就更動上方留肉。
- **中心距不是成形包外**：T2 的左右板厚中心到中心若為 394 mm，兩側各加 1 mm 才是包外 396 mm。按既有左右嵌入語意，W400／T2 案例的 X 主面三個量是原料 392 mm、含兩側 15 mm 折邊的展開寬 422 mm、成形包外 396 mm。量包外必須讀兩側實體外皮，不得拿中心線數值當包外，也不得為了湊數放寬下料或拉伸 3D。
- **驗收順序**：先以未開 V 的原 Engine 預設組裝確認零件、接邊與安裝位置；再由使用者確認的同源 2D 比對指定下角 V 的逐折 3D；最後原位裝回相同箱身檢查貼合。不能用單片網格接邊或局部切面貼合代替箱身裝配驗收；CHECK 不等於正式出圖核准。

原生啟動核對（2026-12-02）：金庫型 W400／H600／D250／T2，未開 V；Engine 回讀封頭與封尾各 `TOP=OVERLAY`、`BOTTOM/LEFT/RIGHT=INSERT`。[#3317](https://github.com/looaeedr/whd/issues/3317) 追蹤局部 V 驗收，不把此尺寸案例升格為所有箱型或所有 V 的固定值。

## 13.1 不得從名稱猜「左 INSERT、右 OVERLAY」

使用者已確認：

- 同一片板可能同時存在嵌入與貼外語意；
- 左右通常相同，但可以不同；
- 標準情況 X 左右預設仍是嵌入；
- `INSERT_OVERLAY` 的關鍵不是把整片簡化成「左一種、右一種」。

---

## 13.2 真正差異發生在 STANDARD 的局部區段 / FW 折彎線周邊

已確認：

> 嵌入貼外的「貼外」語意與 FW 折彎線附近的留肉有關；不能把 STANDARD 全部切到底。

因此 `INSERT_OVERLAY` 必須表示為：

```text
STANDARD
+ 局部 INSERT（進內緣 -> 多切）
+ 局部 OVERLAY（面齊 -> 留肉）
```

而不是一條完全獨立的 dead formula。

---

## 13.3 本次尚未重新確認的內容

本次語意釐清**尚未把 INSERT_OVERLAY 的每一個 secondary 預設 delta 重新逐值確認**。

因此下列歷史值不得因為存在舊程式就自動升格為本文件的新確認值：

- `secondary_retain_t=0.5T`
- `secondary_depth_t=2T`
- 任何固定 primary/secondary dead dimensions

在真正修改 production registry 前，必須用本文件的 STANDARD 分區語意重新對照並取得使用者確認或明確的既有認證證據。

---

# 14. Receiving 下方 WRAP（「包覆貼外」preset 的下方局部包覆 Joint）

## 14.1 WRAP 是局部下方 Joint 語意

- 不屬於上方 `INSERT / OVERLAY / INSERT_OVERLAY` 高階組合方式。
- 發生在受電箱封頭 / 封尾的**下方**。
- 目標是和**側板的指定成形面齊 / 包覆該接合區**。

其高階物理原則仍與 OVERLAY 的「面齊」一致，但：

- 位置不同；
- target 不同；
- STANDARD 不同；
- CUTTING topology 可形成 L 型 / 二級。

禁止把 `WRAP` 與「包外尺寸」混在一起。

---

## 14.2 下方 STANDARD 不變

下方母體：

```text
15 × 15
```

WRAP 只能在這個 STANDARD 上衍生。

不能把 WRAP 的 28×14 說成新的 STANDARD。

---

## 14.3 目前已確認的 WRAP L 型例子

當：

```text
側折料 = 15
側板後折料 = 15
下折料 = 15
X 預留 = 2
Y 預留 = 1
```

則既有 L 型衍生幾何：

```text
Primary U = 15 + 15 - 2 = 28
Primary V = 15 - 1 = 14
Secondary U = 15
Secondary depth = 1
```

即：

```text
28×14 + 15×1
```

正確語意是：

```text
STANDARD 15×15
 -> 因下方 WRAP 要與側板面齊 / 包覆接合
 -> 在側板後折方向延伸避讓
 -> 同時保留指定預留肉
 -> 形成 L 型 / 二級衍生角
```

**28×14 + 15×1 是 STANDARD 的衍生結果，不是 STANDARD 本體。**

---

# 第五種：V 型斜接截角（V-Notch / V-Miter Relief）

- **名義展開幾何**：在兩道實體折彎線交會的角位，從板材同一側的外邊界向內切除一個 V 形缺口。每個 V 必須由 **兩條斜切邊**組成；兩個起點位於同側外邊界，向內收斂於兩道折線的交點（名義尖端）。不得用單斜邊倒角取代，不得反向開口，也不得把既有四邊形截角只改一條邊就視為 V。
- **兩邊折彎與角位獨立**：逐角以真實 BEND 辨識相鄰折邊，由操作者指定第一折，第一折為 90°，第二折依該板件實際設定的角度與方向；不可用 X/Y 或左右位置預設先折邊。左、右角各依自身開口外緣和折彎／接合幾何求解，不以另一角的結果代用。
- **角度依折後接合求解**：V 夾角與兩條斜切邊的位置，須由實際折彎線、折角、方向、折序與折後斜切面接合關係求得；兩條斜切邊可不對稱。90° V 及固定開口尺寸都不是通用值。展開以相同 X/Y 毫米比例呈現；同一份 Engine 幾何供 2D、3D、DXF，不得各算一套。
- **正式加工邊界**：以原始未切毛坯來源替換既有截角，未指定幾何保持原樣；不得由已切輪廓假定仍有材料。依實際板厚 T、各折內 R 與 BA 修正展開，檢查實體不穿透、有效斜切面符合指定密合要求、剩料足以加工。底部避裂開口另判定，不等於有效接縫不合。未驗證的幾何只可列作候選，不得輸出正式加工圖。
- 實作、工廠量測及驗收追蹤見 [#3317](https://github.com/looaeedr/whd/issues/3317)；個別板件尺寸僅為工單驗收案例，不是截角母規則。

---

# 15. 「面齊」與「進內緣」是兩個最重要的 Assembly 語意

## 15.1 面齊

代表：

```text
此局部成形面最終要與 target face 齊平
```

若 STANDARD 下該區域比 target face 短：

```text
留肉 = target - standard_formed_result
```

典型：OVERLAY、局部 WRAP。

---

## 15.2 進內緣

代表：

```text
此局部成形區要進入 target 的 inside boundary
```

若 STANDARD 剛好卡在內緣或仍太大：

```text
相對 STANDARD 多切
```

典型：INSERT。

---

## 15.3 Registry 應保存「語意 + delta」，不是只存答案

已認證規則至少應能回答：

- STANDARD 是哪一個基準角；
- 哪個 segment/band 被調整；
- 目標語意：`FACE_FLUSH` / `INSIDE_CLEARANCE` / `RETAIN` / `EXTRA_CUT` / `WRAP`；
- target face / inside boundary 是誰；
- delta 如何由 T / 可調參數得到；
- 最終 topology level；
- 使用者可調值；
- rule revision / evidence。

禁止只存：

```text
40×23
29×39
28×14
```

這些只能是某組 fixture 的結果證據。

---

# 16. 展開尺寸資料化規則

使用者已明確要求：**展開尺寸必須進資料庫 / `.p6fold`，不能每個畫面當下亂重算。**

每一片 physical sheet 必須保存等價資料。以下欄位名稱是**建議 schema 名稱**，實作可依現有 `.p6fold` schema 命名，但語意與資訊不可省略：

```text
unfolded_blank:
  width
  height
  source_revision
  segment_chain_x
  segment_chain_y
  bend_positions_x
  bend_positions_y
  formed_dimensions_reference
  topology_fingerprint
```

其中每一個 segment 建議至少保存：

```text
name
physical_role
outside_dimension
material_dimension
bend_count_left_or_before
bend_count_right_or_after
bend_direction
source
```

對完全平板（例如 Receiving 後面板）：

```text
bend_count = 0
formed size = material size = blank size
```

---

## 16.1 UI / 2D / 3D / Assembly 不得各算一次

正確：

```text
canonical dimension model
 -> physical piece material segment chain
 -> blank record
 -> 2D / single 3D / assembly 3D / save-reload 共讀
```

禁止：

```text
2D formatter 自己加
3D renderer 自己量 bbox
assembly 又重算一次
save/reload 只存顯示字串
```

---

# 17. 使用者已確認的 Receiving 操作員尺寸串

下列串：

```text
-24 / 24 / 29 / 350 / 800 / 350 / 29 / 18
```

使用者已確認：

> **全部都是包外尺寸。**

不能直接當 material `len`。

以 T=2、依相鄰折彎數反推 material segments 時，必須由實際 topology 計算；不能因為此串出現在 Receiving defaults 就直接把 29、18 塞成料長。

歷史錯誤例：

```text
把包外 29 存成料 29
 -> renderer / profile 又補 2T
 -> 顯示成包外 33
```

這種資料層混用必須視為阻斷性 Bug。

---

# 18. AI 最容易重犯的錯誤（禁止事項）

## 18.1 把包外尺寸當外側包覆

錯：

```text
「包外 18」=> WRAP 開啟
```

正：

```text
包外 18 = 尺寸量法
WRAP = Joint / assembly relation
```

---

## 18.2 把 16 / 18 當成兩種工法尺寸

錯：

```text
一般=16、包覆=18
```

正：

```text
16 = 料尺寸
18 = T=2 時同一折的包外尺寸
```

與 WRAP 無關。

---

## 18.3 把 FW=25 / 29 當成兩套 FW

錯：

```text
Vault FW=25
Receiving FW=29
```

若語意未標明，這種寫法會混層。

正確要寫清：

```text
FW料=25
在兩側折彎、T=2時包外=29
```

若 UI 顯示 29，內部 material len 不能再存 29 後重複補 T。

---

## 18.4 把 W/H/D 直接當每片板件料尺寸

錯：

```text
D=200 => EndCap material D=200
```

正：

```text
整體輸入 D=200
-> 箱身包外=200
-> EndCap 自己成形包外=198
-> EndCap 主面 material=194（兩側折彎存在時）
```

---

## 18.5 把 STANDARD 截到第一條折彎線

錯：

```text
上角 15×16
```

正：

```text
STANDARD 截到最內部折彎線
上方 = 15 × (16+25) = 15×41
下方 = 15×15
```

---

## 18.6 把 41 重新命名成 FW

錯：

```text
FW=41
```

正：

```text
16 是內邊框料
25 是 FW 料
41 只是兩段 cumulative span / STANDARD Y depth
```

物理 role 不得因相加而消失。

---

## 18.7 把 OVERLAY 簡化成「沒有 X BEND，所以 blank W = W」

數值可能碰巧對，但語意錯。

正確鏈必須保留：

```text
392 material
-> +2T 原折彎包外補償
-> 396 formed baseline
-> +2T OVERLAY 面齊語意
-> 400 final flush result
```

---

## 18.8 把所有消失的折彎都補成留肉

錯。

只有**該局部面需要面齊**時，才依目標面做留肉。

例如已確認上方 OVERLAY：

- FW 區段留肉回 198；
- 下方不是同面目標，因此下方 STANDARD 15×15 不跟著留肉。

---

## 18.9 把 INSERT 的多切叫二級截角

錯。

INSERT 可以在 STANDARD 的 FW 區段做多切，但若最終幾何仍是一個連續切除輪廓，就是一級截角。

二級必須真的有第二個 step / band / L shape。

---

## 18.10 把 0.5T 當「二級截角本體」

錯。

0.5T 只能是某個已認證 secondary semantic 的 delta / retain parameter。

---

## 18.11 看到 3D 算出的數字就覆蓋 STANDARD

錯。

STANDARD 是死的母體。

3D 可：

- 驗證；
- 找未知 assembly relation 的 provisional evidence；
- 驗證面齊 / 內緣 / 零非法穿透。

3D 不可：

- 把 STANDARD 15×41 改成另一個 dead size；
- 看到 collision bbox 就重新定義 CornerType；
- 覆蓋已確認的尺寸語意。

---

# 19. 實作前強制檢查順序

任何人 / AI 要修改尺寸、Fold、Corner、Registry、3D 前，必須依序回答：

1. 這個使用者數字是**整體輸入包外、板件成形包外、還是料尺寸**？
2. 如果使用者沒說「包外」，依對話語言約定是否應視為料尺寸？
3. 這個 material segment 左右目前各有沒有實際折彎？
4. 包外 -> 料應扣幾個 T？
5. 該方向全部料尺寸累加是多少？
6. BEND cumulative positions 是否就是同一份 segment 累加？
7. STANDARD 的最內部折彎線在哪裡？
8. 此處 STANDARD 截掉後，不同 band 還剩幾條折彎、形成多少包外？
9. Assembly Intent 的目標是：
   - 面齊？
   - 進內緣？
   - 單純留肉？
   - 單純多切？
   - 下方 WRAP？
10. Semantic delta 是作用在哪一個 band？
11. 最終 CUTTING 是否真的形成第二級？沒有就不能叫二級。
12. blank W×H 是否仍由 segment chain 得到，而不是截角後 bbox？
13. 多片結構是否逐片計算？
14. Save / Reload 是否保存每片 blank 與 topology fingerprint？

如果以上任何一題答不出來：

> **停止修改，先向使用者確認。禁止猜。**

---

# 20. 目前仍需使用者確認、不得擅自補齊的項目

本文件只寫入本次已確認內容。以下仍不得自行猜：

1. INSERT 在 FW 區段的正式預設多切量究竟是多少；
2. INSERT_OVERLAY 每一個 secondary step 的正式預設 delta / depth 是否沿用歷史 0.5T / 2T；
3. 任何新的 Family 若有不同 target face / inside boundary，必須先確認其實際裝配面；
4. 未來若導入新的折彎物理模型，不得在未確認前改寫本文件的「包外 / 料 / STANDARD / 面齊 / 內緣」語意。

---

# 21. 一句話 Source of Truth

> **先分清楚整體包外、板件成形包外與料尺寸；料尺寸只由實際 Fold Topology 轉換；STANDARD 永遠截到最內部折彎線且永不改；INSERT / OVERLAY / INSERT_OVERLAY / WRAP 全部只能在 STANDARD 的局部 band 上用「進內緣 / 面齊 / 留肉 / 多切」語意做 delta；展開尺寸與 BEND 線只讀同一份料尺寸鏈。**


---

# 22. 規格書中的數值證據邊界（2026-09-08）

## 22.1 同數值不代表 3D 成形面已經對齊

Receiving 已確認：

- 操作員 `FW` 是正面框寬的成品包外尺寸；
- 預設 `FW=29`；
- 中隔操作員尺寸串 `18 / FW / 106 / 17` 的第二段使用同一 FW 尺寸語意。

但「箱身 FW=29」與「中隔 FW=29」只證明**尺寸語意與數值來源相同**。

若產品要求兩者面齊，assembly contract 還必須明確指出：

1. 箱身 FW 的哪一個折後 physical face；
2. 中隔 FW 的哪一個折後 physical face；
3. 兩者的 flush / mating relation；
4. 由這個 face relation 推導 world placement。

禁止只靠 `Z=0`、`D/2`、bbox center、renderer origin 或「兩個數字一樣」宣告面齊。

## 22.2 Probe 數值不得當 CUTTING / placement oracle

任何由當次程式執行得到的：

- world coordinate；
- collision depth；
- bbox；
- penetration band；
- solver offset；

若沒有獨立的產品／機械 Source of Truth，只能列為 **RED / diagnostic evidence**。

本次曾出現的 `174`、`121`、`47/26` 即屬此類；不得直接寫成中隔正式 placement 或截角規格。

## 22.3 正確順序

```text
先確認 physical face relation
-> 確認尺寸層級（包外 / 成形 / 料）
-> 建立 assembly datum
-> 推導 placement
-> 再跑 collision / relief
-> 最後把數值結果當驗證證據
```

不得反過來：

```text
先跑出一個數字
-> 把數字寫進測試
-> 再把測試當產品規格證據
```


---

# 23. 共用尺寸語意的 Scope Gate（2026-09-08）

## 23.1 先判斷 Scope，再定義名詞

任何尺寸／語意出現在單一 Family 的任務中，都不能因此直接視為 Family 專屬。

對下列類型：

- `FW`
- `W/H/D`
- `T`
- CornerType / Assembly Intent
- outside / formed / material dimension
- Fold Profile semantic key

必須先查：

```text
shared/global definition
→ each Family adapter / representation
→ each part consumer
→ Fold/material conversion
→ 2D/3D/DXF
→ save/reload
→ cross-Family tests/fixtures
```

再決定它是：

- 全域共用語意；
- Family-specific policy；
- 單一板件局部語意。

## 23.2 FW 的 scope 已確認不是 Receiving 專屬

`FW` 的全域語意是：

> **Frame Width / 邊框寬度／框寬，是箱體正面門框的成品幾何基準尺寸。**

Receiving 與 Vault/金庫型都使用 FW。

不同的是**dimension space / representation**，不是 FW 的物理語意本身：

```text
Receiving:
  operator FW = 包外 29
  T=2 時對應 material = 25

Vault / 金庫型既有路徑:
  stored / engine FW material = 25
  T=2、兩側折彎時 formed occupation = 29
```

因此禁止寫：

```text
Receiving FW 的正式定義 = ...
```

來取代全域定義。

正確文件結構應為：

```text
全系統 FW 正式定義
→ 受電箱 3D 輸入區的 FW 欄位
→ 該欄位使用的 dimension representation / material 轉換
→ Vault / 金庫型對應 FW 欄位與 representation
→ 各板件如何消費 FW
```

注意：**「3D 輸入區」是 UI location，不是「FW 輸入語意」。**

## 23.3 Family value 不能反推 global definition

即使目前某 Family 有：

```text
FW = 29
```

也只能先說：

```text
此 Family 此 dimension space 的 FW value = 29
```

不能直接推成：

```text
FW 就是 Receiving 的 29 mm 包外
```

同理，看到 Vault `FW=25` 也不能推成「FW 正式定義就是料 25」。

## 23.4 規格前最低交叉驗證

若名詞已知／疑似跨 Family，共用規格至少要有：

1. shared/global source；
2. 當前 Family；
3. 另一個 Family 的實作或測試；
4. dimension-space 對照；
5. consumer chain 對照。

少任一項，都只能標成「局部查讀」，不得宣稱「完整 Source of Truth 已確認」。


---

# 24. UI 輸入位置與尺寸語意必須分離（2026-09-08）

## 24.1 受電箱 FW 是在 3D 輸入區操作

受電箱的 FW 欄位位於**3D 輸入區**。

這句話只描述：

```text
UI location = 3D 輸入區
field = FW
```

不代表存在一個叫做「把受電箱 3D FW 欄位誤當成另一套語意」的新 domain semantic。

## 24.2 FW 語意仍只有全域 Frame Width

```text
semantic = FW / Frame Width / 框寬
```

UI 可以有：

- 3D 輸入區；
- 設定面板；
- Fold Editor；
- 其他操作入口。

但 UI surface 不會因此建立新的 FW semantic。

## 24.3 正確描述方式

正確：

```text
受電箱 3D 輸入區的 FW 欄位目前輸入/顯示 29。
該值在目前受電箱 dimension representation 中為包外值；
後續再依實際 topology 轉成 material。
```

錯誤：

```text
把「3D 輸入區的 FW=29」誤寫成另一套 FW 定義
```

因為前者把 **UI location / value / dimension space** 分開，後者錯把 UI 入口當成 domain semantic。


---

# 25. Receiving Divider FW 面齊的已驗證 placement 規則（2026-09-08）

## 25.1 已證明的實體關係

Receiving Divider 的四段成形尺寸仍是：

```text
18 / FW / 106 / 17
```

其中第二段是全系統同一個 `FW / Frame Width`。

T48-1 不再以 `Z=0`、`D/2`、`106/2` 或 probe world coordinate 定位中隔，而是直接以**折後實體幾何**建立 placement：

1. 從 Receiving Divider family Fold Contract 取得哪一段是 FW。
2. 從實際 Divider Fold Profile 求 FW segment 與 core segment 的折後位置。
3. 從 family Assembly Coordinate Contract 取得 Box Body 正面 physical skin 與 `inward_vector`。
4. 由 Box Body 正面 skin + T 求其鈑金中面。
5. 令 Divider 的 FW 鈑金中面與 Box Body FW 鈑金中面重合。
6. 同時要求「從 Divider FW segment 走向 core segment」的世界方向必須與 family `inward_vector` 同向。

因此 placement 同時包含：

```text
FACE FLUSH
+
CORE POINTS INWARD
```

只做到其中一個都不算正確。

## 25.2 為什麼不能只平移

若只把兩個 FW 面移到同一平面、卻沒有檢查 core 的方向，中隔仍可能從正面 FW 面往箱外延伸。

因此正式規則不是：

```text
找到一個 Z 讓 FW 數字看起來相同
```

而是：

```text
actual Divider FW folded face
  mate to
actual Box Body FW folded face
AND
Divider FW -> core direction == family inward_vector
```

## 25.3 驗收方式

正式 acceptance 必須直接量實體 skin / plane：

- Box Body 左右 FW physical skins 必須互相一致；
- Divider FW physical skins 必須與上述 Box Body FW skins 共面；
- 修改 D、FW、T 後重新推導，仍必須共面；
- Divider core 必須留在箱體內側，而不是越過正面往外伸。

任何當次 world coordinate（例如診斷輸出的 skin plane 數字或 placement offset）都只屬測試 evidence，**不得寫成產品固定值**。

T48-1 remote acceptance：run `34167721816`，`18 passed / 0 failed`，且 `config.ini` SHA256 前後一致。

---

## 受電箱中間雙折底板：上下折與左右第二折包外對等（2026-10-30）

適用範圍僅為 Receiving **CENTER_DOUBLE_SIDE_FOLD 中間底板**；LEFT_FLAT_SIDE／RIGHT_FLAT_SIDE 仍依各自原圖使用上、下 20 mm 料長，不能共用 CENTER 的折長。

**使用者確認之成形尺寸關係**：中間底板上折、下折的各自包外尺寸，必須等於左、右**第二折**各自的包外尺寸。同一塊 T 厚板、依各段實際相鄰折彎數計算：

- 選定 NFB 的深淺面深差 `delta = deep_depth - shallow_depth`，是 NFB 面對面的差值，**不是**「上／下折包外」的直接數值。
- X 左／右第二折料長 `x_material = delta - T`；該段兩側各有一條折彎，所以 `x_outside = x_material + 2T = delta + T`。
- Y 上／下折料長 `y_material = x_material + T = delta`；末端只有一條相鄰折彎，所以 `y_outside = y_material + T = delta + T`。
- 因此 `top_outside = bottom_outside = left_second_outside = right_second_outside`。T2、士林 107/72 範例：X 第二折料 33、包外 **37**；Y 上下折料 35、包外 **37**；兩者不可誤寫成包外 35。
- 原始《受電箱底板 (2).dxf》三型對照：左／右側底板各自上下 BEND 離邊 20 mm，**中間底板上下 BEND 離邊 35 mm**（範例深差 35）。DXF 的源幾何量測是與使用者上述機械定義一致的驗證證據，不反向建立其他新公式。
- CENTER 上下折的製造 Y BEND、3D Y Profile、Fold Editor 的料長／包外及製造展開 Y segments 必須共享**該型式自己的**折長，而不是套用 LEFT／RIGHT 的 20 mm。歷史序列化 BEND／Profile 識別字若包含 `_20`，只是相容 ID，**不能**當尺寸真值。

既有 NFB 實體 Z 面對面深差 `delta` 及板件操作包外 `delta+T` 是不同量測空間，不得互相偷換；上述平面折段包外對等亦不授權把 Z datum 或 3D 實體位置直接改為包外值。
