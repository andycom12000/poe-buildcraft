# poe-buildcraft

公開 repo，分成三塊：

| 資料夾 | 是什麼 | 發佈給使用者 |
|---|---|---|
| `plugins/buildcraft/` | PoE1 配裝的 Claude Code plugin，加上 PoE2 的規則文件；使用者從 marketplace 安裝 | 是 |
| `poe2opt/` | PoE2 天賦樹優化器，實驗中。規則在 `poe2opt/CLAUDE.md`，改那裡的程式或跑比較之前先讀 | 否 |
| `dev/` | 不需要 PoB 的測試和文件檢查 | 否 |

## commit 之前

- 跑 `python dev/check_all.py`，全部通過才 commit。它跑 plugin 工具的單元測試、`dev/check_docs.py`（文件、連結、私人字詞），以及 `claude plugin validate`。
- 改 `plugins/buildcraft/` 的文件之前，先讀 `dev/check_docs.py` 開頭的說明：哪些行是引述，要逐字保留；哪些標題被其他檔案連結；哪些詞不能用。

## 公開 repo

- 程式碼、文件、commit message、PR 說明只寫相對路徑和通用名稱。本機路徑、使用者名稱、帳號、角色名都留在 repo 外。`check_docs.py` 的 PRIVATE 檢查會掃 working tree，但不掃 commit message 和 PR 說明。
- 只存在作者電腦上的東西（攻略資料、測資、研究筆記、私人規則）放 `.buildcraft/`，它在 `.gitignore` 裡。
- 在作者的電腦上：碰 PoB2 的資料夾、使用者的 build 檔、上游 PoB2，或做優化器的工作之前，先讀 `.buildcraft/CLAUDE.md`。從主 checkout 開的 session 不會自動載入它。

## 慣例

- 文件、訊息、commit message 用繁體中文（台灣用語）。commit 標題的格式是「範圍：做了什麼」，例如 `poe2opt：…`、`PoB 的坑：…`。
- 主 checkout 可能有好幾個 session 同時在用，裡面可能有別人還沒 commit 的改動。自己的工作開分支、在 worktree 裡做（目前用過 `.buildcraft/wt/` 和 `.claude/worktrees/`）。在主 checkout 只用 `git add <路徑>` 加自己的檔案，不用 `git add -A`、`commit -a` 或沒加標籤的 `git stash`。

## plugin 的 guard hook 在這裡不生效

`plugins/buildcraft/hooks/hooks.json` 的 guard，會擋下直接改使用者 PoB build 檔、整份讀 `Settings.xml` 的動作。但它只認得 `.mcp.json` 裡有 pob 伺服器的專案資料夾。這個 repo 沒有 `.mcp.json`，所以在這裡碰真的 PoB 資料夾時，沒有 guard 會擋，要自己守住那些規則。
