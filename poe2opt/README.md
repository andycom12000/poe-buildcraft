# poe2opt：PoE2 天賦樹優化器（實驗中）

用 Path of Building（PoE2 版，以下簡稱 PoB2）的引擎，替一份 build 找更好的天賦樹，連兩組武器的天賦點一起算。**還在實驗階段，不隨 plugin 發佈**：plugin 只裝 `plugins/buildcraft/`，這個資料夾不會被裝進去。

## 需要什麼

- 一份 PoB2 的 git checkout：引擎要從它的 `src` 跑。需要改引擎時用 fork，改好的版本放在 fork 的分支上。
- `luajit.exe`。
- Python 3.10 以上。

路徑寫在 `poe2opt/local.json`。這個檔案不進 git，因為裡面是本機的路徑：

```json
{
  "engine": "<PoB2 checkout>/src",
  "luajit": "<luajit.exe>",
  "work": "<放產出和 log 的資料夾>",
  "fixtures": "<測資資料夾>",
  "builds": "<要放給使用者看的 PoB2 Builds 資料夾（deliver.py 用）>"
}
```

每一項也可以改用環境變數設定：`POE2OPT_ENGINE`、`POE2OPT_LUAJIT`、`POE2OPT_WORK`、`POE2OPT_FIXTURES`、`POE2OPT_BUILDS`。

同一個程序裡同時活著的 PoB worker 最多 8 個（`engine.MAX_WORKERS`），超過會丟 `WorkerLimit`。實驗要用更多時，設 `POE2OPT_MAX_WORKERS`。

## 檔案

| 檔案 | 做什麼 |
|---|---|
| `lua/opt_worker.lua` | 常駐的 luajit process：載入 build 一次，接著用 JSON 一行一行接收候選天賦樹（和換掉的輔助寶石），回傳數字 |
| `engine.py` | 啟動 worker，以及多個 worker 平行計算的 `Pool`；同時活著的 worker 數有上限 |
| `tree.py` | 天賦樹的圖、PoB2 的連通規則（武器組點的路徑）、點數、候選樹和原樹的差異 |
| `buildxml.py` | 讀寫 build 檔裡的天賦頁和技能組的寶石，檔案其他部分原樣保留 |
| `lint.py` | 檢查一棵樹：連通、點數、keystone 不能放武器組、屬性點有沒有選屬性、PoB 解析不了的點；最後由 PoB 自己載入一次，兩邊結果必須一致 |
| `fixtures.py` | 從多頁的攻略檔切出單頁測資、補昇華點、把指定技能改成只勾第 2 組、打開 Config 的勾選項；`compare` 把幾個結果加成新的天賦頁，方便在 PoB 裡切換比較 |
| `objective.py` | 目標函數（`sum`：PoB 的 DPS 直接相加；`orb`：Orb of Storms 的球循環模型）和限制條件（EHP、屬性需求、精魂、抗性、法力；限制檔可以再加其他數字的下限，例如最多承受多大的一下混沌傷害）。評估時附了 `uptime.py` 的模型，目標就是各種敵人狀態的時間平均 |
| `uptime.py` | 敵人有多少時間處於感電、冰凍：用樹自己的機率、累積和每秒擊數算，取代 build Config 的勾選；同一棵樹在幾種 Config 下各算一次再按時間平均。模型檔列出打得到敵人的技能和命中比例；`upkeep` 列出要一直重放的技能（詛咒、Firestorm、Mana Tempest 等），扣掉重放的施法時間、魔力和生命，詛咒接不上時按在場時間平均。沒算切換武器組的時間；build 的 Config 裡勾著、模型沒管的條件照樣當成一直成立，`limits.py write --model` 會列出來。`suite.py`（測資的 `model`）、`optimize.py --model`、`coverage.py --model` 會用 |
| `coverage.py` | build 的每個點，評估有沒有給分：拿掉一個點，看目標或限制的數字變不變；分成有分、倒扣、只動到沒在看的數字、完全沒變。給 `--limits`、`--model` 時列出改評估前後的差別。評估改得好不好看這個，不看目標變高 |
| `givenup.py` | 一棵樹和攻略相比放棄了什麼：回復、暈眩門檻、最多承受多大的一下、移動速度，和每個技能的範圍、持續時間、連鎖。只並排列出，不換算成傷害，也不當限制；`--coverage` 給 `coverage.py` 的輸出時，列出攻略裡沒有分數的點各棵樹有沒有點 |
| `search.py` | 搜尋共用的部分（經 worker pool 評估並快取、限制條件、釘住的點、退點預算）和第一版搜尋 v1：每步逐一用 PoB 評估路徑加退點 |
| `search2.py` | 第二版搜尋 v2（預設）：每個 modKey 只用 PoB 評估一次單點效果，用加總估計大量改動，PoB 只驗證估計最好的幾個；估計會違反限制條件的改動加一條修復路徑；局部最佳後從最好的樹打亂幾處（含換 pool）重新搜尋；`skip_zero` 時，量過完全沒效果的點之後同一個 pool 一起量一次，有變化才拆開量；`shakes` 時每次打亂改成一次打亂幾棵、用 `kick_threads` 條執行緒同時長回來，留最好的；重啟的結果先比合不合格，再比數值 |
| `optimize.py` | 在退點預算內搜尋更好的天賦樹（`--algo v2\|v1`、`--restarts`）；結果寫回 build 檔、PoB 重新載入比對、跑 lint |
| `curve.py` | DPS–EHP 取捨曲線：同一個搜尋在幾個 EHP 下限（預設 100/95/90/85%）各跑一次，共用評估快取，每一點從上一點的結果出發；每棵樹都 lint、重新載入，合成一個每點一頁的 build 檔 |
| `keystones.py` | 搜尋的外圈：維持原本的 keystone、拿掉一個、加上一個附近的 keystone，每個情境各跑一次搜尋並排在一起比較；不替使用者挑 keystone，列出每個 keystone 的原文讓使用者判斷 PoB 算不到的代價；`--jobs`（預設 3）個情境同時在同一個 worker pool 上跑，結果和一個一個跑相同 |
| `budget.py` | 改動預算階梯：允許的改動數 10、20、30、不限各跑一次，每一階從上一階的樹出發；`--scratch` 再從 build 的骨架（起點、昇華、釘住的點）整棵重長。表格列出目標和限制都沒讀的欄位（混沌抗性、暈眩與異常門檻、移動速度、迴避），看搜尋免費犧牲了什麼 |
| `topdown.py` | Top-down 搜尋：局部搜尋之後，用 PoB 量整棵樹的價值地圖（每個超出局部搜尋範圍的 notable，連同通往它的路徑），把最有希望的幾個實際搬過去（加路徑、退最便宜的點）再跑局部搜尋，有變好就接受、重新量；最後照常隨機重啟。`--baseline` 用同樣設定跑原本的搜尋對照（`--baseline-restarts` 對齊評估次數），`--scratch` 從骨架重長。**實驗性**：評估次數對齊後，看不出比多做重啟的 search2 好（p8 從 build、p7/p8/p6 從骨架重長，各 2–3 個 seed） |
| `mechanics.py` | 機制輪廓：從啟用的寶石（PoB 的技能類型）、裝備詞綴和設定，整理出 build 用到的機制，再比對每個 notable 和 keystone 的文字，和 PoB 量到的單點價值並列：機制相關且有增益、機制相關但量到 0（條件沒開、還沒用的機制、PoB 沒模擬）、有增益但屬於通用加成；並標出每個點的條件和看起來相關的設定。`--base start` 從職業起點和昇華量，提名要留的點（解析不全、keystone、量到 0 的 notable，都要和 build 的機制相關），並列出 build 自己的釘住點有哪些沒被提名、為什麼（roadmap E0） |
| `bench.py` | 量搜尋的品質和速度：固定的任務（從 build 改進、打亂 K 點後找回、拿掉 N 點後重長），每次搜尋達到的分數對實際秒數 |
| `fidelity.py` | 量快速計算和 PoB 完整重算的差距，以及每個加速旗標的誤差 |
| `identical.py` | 比對兩次 `bench.py`／`keystones.py`／`topdown.py` 的結果 JSON：時間以外全部相同才 exit 0。效能改動前後各跑一次同樣的指令再比 |
| `compare.py` | 判定兩種做法誰比較好：評估次數差超過 10% 或少於 3 個 seed 就說「不能下結論」，seed 範圍重疊就說「看不出差別」 |
| `linearity.py` | 線性近似測試（roadmap S0）：從 build 隨機改動 Δ 點，用單點價值相加（絕對值、log 兩種）估計，和 PoB 實際算的比；每個 Δ 輸出排名相關、誤差、估計前 10% 在 PoB 的排名，以及估計成立到多大的 Δ |
| `suite.py` | 固定的量測基準（roadmap M）：測資 × 從 build／從骨架／從起點（zero：攻略的釘住點；bare：要留的點的檔案，roadmap E0）× seed，一個指令跑完、輸出一張表；測資清單放在測資資料夾的 `suite.json`；兩種以上做法時每格附 `compare.py` 的判定；有其他 luajit 程序時時間只當參考；每格最好的樹寫檔、lint、重新載入 |
| `gems.py` | 換 DPS 技能的輔助寶石（roadmap C1），天賦樹和裝備不動：一格換一格，每輪用 PoB 評估每格 × 每個候選，再把增益疊上去、每次都由 PoB 確認；限制條件和天賦樹相同。PoB 量不到價值的寶石（拿掉不掉分、也不更靠近限制）和有 PoB 跳過的機制的寶石（如 Unleash）釘住；會讀 build 裡被隱藏的 Config 的寶石（如 Rising Tempest）預設不放，只列出單獨放進去的增益。輸出每組換掉和換上的寶石原文、單獨換這組的增益、法力前後；結果寫檔、PoB 重新載入，每個欄位都要相同 |
| `alternate.py` | 天賦樹和輔助寶石輪流（roadmap C2）：先只搜天賦樹（和 search2 相同），再換寶石、再搜樹……到兩邊都不變；每一步都要更好才接受。限制條件和釘住的點、寶石，每一輪都用 build 本身的。`suite.py --methods search2,c2,seq` 比較：`seq` 是對照組，樹多做重啟、寶石換一次 |
| `plan.py` | ILP 規劃層（roadmap I，實驗中）：search2 的局部搜尋卡住時，重新量半徑內每個點的單點價值，建 0/1 整數規劃（log 估計、限制相加、一步最多退加 `step` 點、每個點要有離起點更近的已選鄰點），用 scipy 的 HiGHS 求出幾個方案，PoB 算過取最好的合格改進；方案缺限制時照 PoB 的量測收緊再解。需要 scipy；`solver='highs'` 另外需要 highspy（較新的 HiGHS，p8 的模型快 1.7 倍）。加速開關：`lazy` 方案一個一個解到 PoB 認可為止、`memo` 規劃過的樹直接用上次的答案（逐位相同）、`at_once` 方案缺限制時先收緊再解下一個，和 search2 的 `skip_zero`、`kick_threads`（重啟的各次換路線用執行緒同時跑，樹不變），`lazy`、`memo`、`skip_zero`、`kick_threads` 合起來是 `suite.py` 的 `ilpfast`；再把半徑縮到 4、開 `at_once` 和 `shakes` 是 `ilpwide`。`ilpfast` 再加下面這幾個是 `ilpmax`：`reach` 拿掉沒有更遠的點需要的過路點、`solver='highs'`（兩者最佳值不變但可能挑另一個同分方案）、`early` 根節點的方案 PoB 認可就停、`dedupe` 同一輪不再換節點重試 PoB 判缺限制的同一種增益。lazy 和這些都可能改變最後停在哪個局部最佳，所以看 p6/p7/p8 × 起點 × seed 的整組平均。指令列：從一棵樹規劃一步，和 search2 的一輪局部搜尋比較。`suite.py --methods search2,ilp` 跑完整比較 |
| `limits.py` | 絕對限制設定（roadmap L）：`write` 把 build 的相對限制（EHP、屬性缺口、精魂、抗性、淨魔力／生命）寫成可以手動改的 JSON，取整時讓 build 留在合格範圍內；`default` 不讀 build，寫出預設值（三抗 75、屬性不缺、精魂不為負、淨魔力和淨生命不為負，EHP 下限由參數給；roadmap E0）；`check` 列出每個 build 在檔案上的每條限制和合不合格。`alternate.py`、`budget.py`、`gems.py`、`plan.py` 用 `--limits FILE` 取代 build 的相對限制，`suite.py` 用 case 的 `limits` |
| `keep.py` | 要留的點的檔案（roadmap E0）：搜尋不能拿掉、從起點一定接上的點，和搜尋可以點的 keystone，取代從 build 的樹算出來的釘住點。`pins` 把 build 自己的釘住點寫成這種檔案，用來對照 `suite.py` 的 bare 起點和 zero 起點 |
| `deliver.py` | 把檔案放進使用者的 PoB2 Builds：名字要 `bc_` 開頭、已有同名檔就另存 `_v2`、`_v3`、內容只能 ASCII；每次都記在 `<work>/delivered.tsv` |

## 測試

```
python dev/check_all.py                                   # 不需要 PoB 的部分；改到 lua/ 或 engine.py 時也跑引擎測試
python -m unittest discover -s poe2opt/tests              # 全部，包含需要引擎和測資的（沒設定就跳過）
```

## 規則

- 評估一律用 PoB 的一般計算；加速旗標只能拿來粗篩，而且**不能**用在武器組天賦點上：加速模式會沿用第一次呼叫時組好的另一組武器環境，第 2 組點的增減會算錯，連正負號都可能錯。
- 每個產出的天賦樹都要寫回 build 檔、由 PoB 重新載入跑完整計算，再過一次 lint，才算數。
