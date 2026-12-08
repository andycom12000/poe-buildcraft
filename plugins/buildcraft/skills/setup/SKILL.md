---
name: setup
description: 安裝 buildcraft 的量測工具（PoB 引擎、LuaJIT、pob MCP），一步一步裝到 doctor 全部 PASS。只支援 Windows。
disable-model-invocation: true
---

# buildcraft 安裝

目標：在使用者現在開著的資料夾（以下叫**專案資料夾**）裝好第 3 級工具，讓 `buildcraft` skill 能用 PoB 引擎量數字。完成條件只有一個：第 9 步的 doctor 全部 PASS，範例 build 的數字和預期一樣。

plugin 的工具在 `${CLAUDE_PLUGIN_ROOT}/tools/`。指令一律在專案資料夾執行，工具靠專案資料夾的 `.mcp.json` 找到路徑。

**每一步的規矩。**
- 安裝程式、下載檔案、clone repo 之前，先跟使用者說要裝什麼、裝到哪裡，等使用者說好再做。
- 已經裝好的就跳過，只確認版本。
- 每一步結束時，用一句話跟使用者報告做了什麼。
- 卡住時，把錯誤訊息原文給使用者看，再提出下一步。

## 1. 程式

跑 `python --version`、`git --version`、`node --version`。

| 缺的 | 需要的版本 | 安裝指令（PowerShell） |
|---|---|---|
| Python | 3.9 以上 | `winget install Python.Python.3.12` |
| Git | 任何版本 | `winget install Git.Git` |
| Node | 20 以上 | `winget install OpenJS.NodeJS.LTS` |

裝完如果指令還是找不到，請使用者重開 Claude Code，讓新的 PATH 生效，再從這一步繼續。

完成條件：三個指令都印出版本，而且版本夠新。

## 2. 找到使用者的 PoB

要找兩個資料夾：PoB 的**安裝資料夾**（有 `manifest.xml` 和 `Path of Building.exe`），和 **Builds 資料夾**（存 build 檔）。

- 安裝版：安裝資料夾通常是 `%APPDATA%\Path of Building Community`，Builds 是 `%USERPROFILE%\Documents\Path of Building\Builds`。
- 免安裝版（portable）：兩個都在使用者解壓縮的地方，Builds 就在安裝資料夾底下。
- 先查上面兩個預設位置。找不到，就問使用者 PoB 放在哪裡。
- 使用者在 PoB 的 Options 改過 build 存放位置時，以那個位置為準。問使用者，不要讀 `Settings.xml`。那個檔有帳號的 token，plugin 的 hook 也會擋。

從 `manifest.xml` 的 `<Version ... number="X.Y.Z"` 讀出 PoB 的版本。

完成條件：安裝資料夾裡有 `manifest.xml`，Builds 資料夾存在，版本號記下來了。

## 3. 工具資料夾

PoB 引擎、LuaJIT 和 pob MCP 放在同一個資料夾。預設是 `%USERPROFILE%\Tools`，問使用者要不要換。下面用 `<Tools>` 代表它。

## 4. PoB 引擎

```
git clone https://github.com/PathOfBuildingCommunity/PathOfBuilding.git "<Tools>\PathOfBuilding"
git -C "<Tools>\PathOfBuilding" checkout v<第 2 步的版本>
```

引擎的版本一定要和使用者的 PoB 一樣，不然量出來的數字和 PoB 面板對不上。

完成條件：`<Tools>\PathOfBuilding\src\HeadlessWrapper.lua` 存在，`git -C "<Tools>\PathOfBuilding" describe --tags` 印出 `v<版本>`。

## 5. LuaJIT

PoB 附的 `lua51.dll` 不能單獨跑，要另外一個命令列版的 LuaJIT 2.1。plugin 的 GitHub Release 附了一份編好的：

```
Invoke-WebRequest https://github.com/andycom12000/poe-buildcraft/releases/download/v0.1.0/luajit-2.1-63c8f1a-win64.zip -OutFile "$env:TEMP\luajit.zip"
(Get-FileHash "$env:TEMP\luajit.zip" -Algorithm SHA256).Hash
```

印出的雜湊要是 `7C5900D61DF21986B41DC5905B3BE6F64A8CB7769137A69B48DEEAF8B4068E02`。不一樣就刪掉那個檔、停下來告訴使用者，不解壓、不執行。一樣才解壓：

```
Expand-Archive "$env:TEMP\luajit.zip" -DestinationPath "<Tools>"
```

解壓後是 `<Tools>\luajit\luajit.exe`。跑 `& "<Tools>\luajit\luajit.exe" -v`。

- 說找不到 `VCRUNTIME140.dll`，或程式直接結束、什麼都沒印：缺 Microsoft Visual C++ 執行階段。用 `winget install Microsoft.VCRedist.2015+.x64` 安裝，再試一次。
- 使用者不想下載別人編的執行檔時，照 [自己編LuaJIT.md](自己編LuaJIT.md) 自己編。

完成條件：`luajit -v` 印出 `LuaJIT 2.1`。

## 6. pob MCP

```
git clone https://github.com/ianderse/pob-mcp.git "<Tools>\pob-mcp"
git -C "<Tools>\pob-mcp" checkout 1acd6d8
```

接著在 `<Tools>\pob-mcp` 裡依序跑 `npm install` 和 `npm run build`。

釘在 commit `1acd6d8`（pob-mcp 1.0.1）。換到別版，行為可能和這套規則寫的不一樣。

完成條件：`<Tools>\pob-mcp\build\index.js` 存在。

## 7. 專案資料夾的設定

在專案資料夾寫 `.mcp.json`。專案資料夾已經有 `.mcp.json` 時，只加上 `pob` 這一項，其他伺服器原樣留著。路徑用第 2 到 6 步找到的實際路徑，JSON 裡的反斜線要寫成兩個：

```json
{
  "mcpServers": {
    "pob": {
      "command": "node",
      "args": ["<Tools>\\pob-mcp\\build\\index.js"],
      "env": {
        "POB_LUA_ENABLED": "true",
        "POB_CMD": "<Tools>\\luajit\\luajit.exe",
        "POB_PATH": "<Tools>\\PathOfBuilding\\src",
        "POB_DIRECTORY": "<Builds 資料夾>",
        "POB_TIMEOUT_MS": "60000"
      }
    }
  }
}
```

Builds 資料夾的上一層沒有 `manifest.xml` 時（安裝版就是這樣），在專案資料夾另外寫 `buildcraft.json`，填上安裝資料夾：

```json
{ "pob_gui": "<PoB 的安裝資料夾>" }
```

寫之前把內容給使用者看過。`buildcraft.json` 的其他欄位寫在 `${CLAUDE_PLUGIN_ROOT}/tools/paths.py` 的開頭。

完成條件：兩個檔的 JSON 都讀得進來，裡面每一個路徑都存在。

## 8. 天賦珠寶的資料表

剛 clone 的引擎只有壓縮過的分割檔。在專案資料夾跑：

```
python "${CLAUDE_PLUGIN_ROOT}/tools/rebuild_gv.py"
```

完成條件：印出 `wrote ...GloriousVanity.bin`。

## 9. doctor

```
python "${CLAUDE_PLUGIN_ROOT}/tools/doctor.py"
```

doctor 每一行印 PASS、WARN 或 FAIL。FAIL 的那一行會寫出要做什麼；照做以後再跑一次。`version` FAIL 時，它會印兩行 git 指令，用來把引擎換到和 PoB 一樣的版本，先問過使用者再跑。

完成條件：最後一行是 `0 FAIL`，`example` 那一行是 PASS。

## 10. 收尾

跟使用者說：

- 重開 Claude Code，或在這個資料夾開新的 session，讓 pob MCP 載入。第一次會問要不要啟用專案的 MCP 伺服器 `pob`，選允許。
- 之後在這個資料夾直接問配裝的問題，`buildcraft` skill 會自己接手。
- PoB 自動更新之後，引擎要跟著換版本。工具發現版本不一致會停下來，印出要跑的兩行 git 指令。
