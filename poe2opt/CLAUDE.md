# poe2opt

模組表、測試指令和兩條評估規則在 `README.md`。這份寫程式碼看不出來的慣例。

## 比較兩種做法

- 「A 比 B 好」的結論照 `compare.py` 的判定寫：它會檢查評估次數有沒有對齊、seed 夠不夠，差距在 seed 範圍內時判「看不出差別」。計算量沒對齊時，增加對照組的重啟次數（例如 `topdown.py --baseline-restarts`）再跑。
- 測資涵蓋 p6、p7、p8，各從 build 和從骨架（`--scratch`）出發。
- 一個指令跑完：`suite.py --methods A,B`（3 個 seed、每格附 `compare.py` 的判定、計時條件寫在表下）。新做法加進它的 `METHODS`。
- 代表成品的時間，要在沒有其他 PoB 程序、Windows 節能關掉（`engine.full_speed`，預設就關）時量。其他情況量到的時間，標明條件，只當參考。

已經有兩個結論因為沒照這樣比而被推翻：top-down 的增益，和把節能誤判成別的程式搶 CPU。

## 效能改動

- 結果要**逐位元相同**：改之前和改之後，各用 `bench.py` 的固定任務跑一次，`identical.py` 比對兩份 JSON，exit 0 才算。
- `engine` 擋下超過 8 個同時活著的 worker；`POE2OPT_MAX_WORKERS` 只給實驗用。加 worker 是最後手段，先找其他加速方式。

## 陷阱

- `dev/tests` 會 import 的模組，頂層只 import 純 Python 的模組。`engine` 放進 `main()` 裡 import：`dev/check_all.py` 同時載入 plugin 的 `measure.py`，兩個 `engine` 撞名，會出現 ImportError。
- 限制條件全部相對於起始 build（`objective.Limits`）。從骨架或其他樹出發時（有 `start` 就必須給 `budget_from`），通常傳 build 的樹，改動數才會從 build 算起。
- PoB 量出的單點價值只能拿來排候選：increased 會互相稀釋、more 會互相放大，條件和門檻也不線性。任何改動都要等 PoB 算過整棵樹才接受。

## 本機的東西

- 公開 repo 的規則在 root 的 `CLAUDE.md`。這裡的本機路徑只放 `local.json`（gitignore）。
- 攻略資料、測資、研究筆記只存在作者電腦上，放在主 checkout 的 `.buildcraft/`（從 worktree 是 `../../`）。改搜尋行為、目標或限制之前，先讀研究筆記首頁 `.buildcraft/research/poe2_tree_optimizer_整理.md` 和 `notes/搜尋陷阱.md`。

## 引擎 fork

- 引擎是 PoB2 的 fork，跑 `bc/release` 分支：上游的 release 加上我們的修正。
- fork 的 commit message 不寫上游的 issue 或 PR 編號（`dev/install_hooks.py` 裝在 fork 的 commit-msg hook 會擋）。
- 要送到上游的東西（PR、issue、留言）都由使用者本人送出。上游規定 AI 不能開 PR，也不能代寫 PR 說明。
