# poe-buildcraft

公開 repo，分成三塊：

| 資料夾 | 是什麼 | 發佈給使用者 |
|---|---|---|
| `plugins/buildcraft/` | PoE1 配裝的 Claude Code plugin，加上 PoE2 的規則文件；使用者從 marketplace 安裝 | 是 |
| `poe2opt/` | PoE2 天賦樹優化器，實驗中。規則在 `poe2opt/CLAUDE.md`，改那裡的程式或跑比較之前先讀 | 否 |
| `dev/` | 不需要 PoB 的測試和文件檢查 | 否 |

## commit 之前

- 跑 `python dev/check_all.py`，全部通過才 commit；它的開頭寫了跑哪些檢查。每個 clone 先跑一次 `python dev/install_hooks.py`：push 前自動跑 `check_all`，commit message 有私人字詞時擋下。PR 上 CI（`.github/workflows/check.yml`）也跑同一套。
- 改 `plugins/buildcraft/` 的文件之前，先讀 `dev/check_docs.py` 開頭的說明：哪些行是引述，要逐字保留；哪些標題被其他檔案連結；哪些詞不能用。

## 公開 repo

- 程式碼、文件、commit message、PR 說明只寫相對路徑和通用名稱。本機路徑、使用者名稱、帳號、角色名都留在 repo 外。`check_docs.py` 的 PRIVATE 檢查掃 working tree；commit message 由 hook 和 `check_all` 掃，PR 說明由 CI 掃。開 PR 前也可以自己跑 `python dev/check_docs.py --message <檔案>`。
- 只存在作者電腦上的東西（攻略資料、測資、研究筆記、私人規則）放 `.buildcraft/`，它在 `.gitignore` 裡。
- 在作者的電腦上：碰 PoB2 的資料夾、使用者的 build 檔、上游 PoB2，或做優化器的工作之前，先讀 `.buildcraft/CLAUDE.md`。從主 checkout 開的 session 不會自動載入它。

## 慣例

- 文件、訊息、commit message 用繁體中文（台灣用語）。commit 標題的格式是「範圍：做了什麼」，例如 `poe2opt：…`、`PoB 的坑：…`。
- 主 checkout 可能有好幾個 session 同時在用，裡面可能有別人還沒 commit 的改動。自己的工作開分支、在 worktree 裡做（目前用過 `.buildcraft/wt/` 和 `.claude/worktrees/`）。在主 checkout 只用 `git add <路徑>` 加自己的檔案，不用 `git add -A`、`commit -a` 或沒加標籤的 `git stash`。

## 這個 repo 的 Claude Code hook

`.claude/settings.json` 註冊了 `dev/hooks/claude_guard.py`，擋下：
- 寫進、複製進 PoB 的 Builds 資料夾（給使用者的檔案走 `poe2opt/deliver.py`）、整份讀任何 `Settings.xml`；
- 讀使用者自己角色的檔（`.buildcraft/local.json` 的 `character_files`：遊戲同步進來的 PoB 檔、PoB 存下的 API 回應）：角色的工作從角色自己的專案（`character_project`）開 session，那裡有它的快照、量測複本和檢查；要拿來當測資，從那裡的快照複製到 `.buildcraft/research/fixtures/`；
- 沒加標籤的 `git stash`、`git stash pop`；主 checkout 裡的 `git add -A`、`git commit -a` 這類會帶走別人改動的指令。

它只在從有這個檔案的 checkout 開的 session 生效，而且指令是用文字比對的。被擋時照它說的另一種做法做，不要繞過。
