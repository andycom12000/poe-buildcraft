# poe2opt

模組表、測試指令和兩條評估規則在 `README.md`。這份寫程式碼看不出來的慣例。

## 比較兩種做法

只有在下面都成立時，才能寫「A 比 B 好」：
- **對齊計算量**：兩邊的評估次數相當。不相當時，增加對照組的重啟次數（例如 `topdown.py --baseline-restarts`）。
- 每種情況至少 3 個 seed，報平均和範圍。差距落在 seed 之間的範圍內時，寫「看不出差別」。
- 測資涵蓋 p6、p7、p8，各從 build 和從骨架（`--scratch`）出發。
- 代表成品的時間，要在 ≤ 8 個 worker、沒有其他 PoB 程序、Windows 節能關掉（`engine.full_speed`，預設就關）時量。其他情況量到的時間，標明條件，只當參考。

已經有兩個結論因為沒照這樣比而被推翻：top-down 的增益，和把節能誤判成別的程式搶 CPU。

## 效能改動

- 結果要**逐位元相同**：同一個 seed，最終值和評估次數都一樣。改之前和改之後，各用 `bench.py` 的固定任務跑一次，比對兩份 JSON。
- 成品最多用 8 個 PoB worker；實驗時可以超過。加 worker 是最後手段，先找其他加速方式。

## 陷阱

- `dev/tests` 會 import 的模組，頂層只 import 純 Python 的模組。`engine` 放進 `main()` 裡 import：`dev/check_all.py` 同時載入 plugin 的 `measure.py`，兩個 `engine` 撞名，會出現 ImportError。
- 限制條件全部相對於起始 build（`objective.Limits`）。從骨架或其他樹出發時，`budget_from` 要傳 build 的樹，改動數才會從 build 算起。
- PoB 量出的單點價值只能拿來排候選：increased 會互相稀釋、more 會互相放大，條件和門檻也不線性。任何改動都要等 PoB 算過整棵樹才接受。
- 改到 `lua/` 或 `engine.py` 時，再跑一次 README 裡需要引擎的測試。

## 公開 repo

- 本機路徑只放 `local.json`（gitignore）。程式碼、文件、commit message 只寫相對路徑和通用名稱；使用者名稱、帳號、角色名一律不寫。
- commit 前跑 `python dev/check_all.py`：它的 PRIVATE 檢查會掃整個 working tree。
- 攻略資料、測資、研究筆記只存在作者電腦上，放在主 checkout 的 `.buildcraft/`（gitignore；從 worktree 是 `../../`）。改搜尋行為、目標或限制之前，先讀研究筆記首頁 `.buildcraft/research/poe2_tree_optimizer_整理.md` 和 `notes/搜尋陷阱.md`。

## 引擎 fork

- 引擎是 PoB2 的 fork，跑 `bc/release` 分支：上游的 release 加上我們的修正。
- fork 的 commit message 不寫上游的 issue 或 PR 編號。
- 要送到上游的東西（PR、issue、留言）都由使用者本人送出。上游規定 AI 不能開 PR，也不能代寫 PR 說明。
