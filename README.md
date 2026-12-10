# poe-buildcraft

Path of Exile 1 配裝（buildcraft）的 Claude Code plugin，繁體中文。用 Path of Building（PoB）的引擎量數字，讓 Claude 照一套固定的步驟幫你：

- 從零設計一套 build；
- 讀懂、評價、比較別人的 build（攻略、pobb.in、天梯角色）；
- 把參考 build 擴張成你買得起的升級階梯，每一件都查當天的交易站掛單；
- 檢查還有哪些提升手段沒用上（勢力、催化劑、汙染、附魔、寶石……）；
- 查一條機制或一份攻略是不是過期。

規則照 3.30 賽季寫，近戰攻擊、生命型的 build 最合用。**只支援 Windows。**

**Path of Exile 2（流亡黯道2）只有規則，沒有工具。** 從 0.2.0 起多了一份 PoE2 的規則（`plugins/buildcraft/skills/buildcraft/10_PoE2.md`）：怎麼分辨 PoE1 和 PoE2、兩款同名不同物的東西、搶先體驗的攻略在 1.0 哪裡過期、PoE2 的繁中名詞。它是 1.0 正式版上線前照改版說明寫的。上面那些量數字、查掛單的工具都只認 PoE1；PoE2 的數字要你在 PoB 的 PoE2 版（Path of Building Community (PoE2)）裡改好存檔，Claude 讀存檔裡的數字。

## 安裝

需要：Windows、Claude Code、已經裝好的 PoB（Path of Building Community）。其他東西（Python、Git、Node、PoB 引擎、LuaJIT、pob MCP）由安裝步驟帶你裝。

### 1. 裝 plugin

開一個資料夾當工作資料夾（例如 `文件\poe`），在那個資料夾開 Claude Code，把下面這段話貼給它：

```
請幫我安裝 Claude Code plugin：https://github.com/andycom12000/poe-buildcraft
在目前這個資料夾用 project scope 安裝，依序執行：
  claude plugin marketplace add andycom12000/poe-buildcraft --scope project
  claude plugin install buildcraft@poe-buildcraft --scope project
裝好之後，跑 claude plugin list 確認 buildcraft@poe-buildcraft 是 enabled，然後提醒我重開 Claude Code，再輸入 /buildcraft:setup。
```

想自己打指令也可以：在工作資料夾的終端機跑上面那兩行 `claude plugin ...`。

### 2. 裝量數字的工具

重開 Claude Code（同一個工作資料夾），輸入：

```
/buildcraft:setup
```

這個指令只有你能叫，Claude 不會自己跑。它會一步一步帶你裝，每次要安裝或下載東西之前都會先問你。大約十到二十分鐘，大部分是下載。最後跑 `doctor`，看到 `0 FAIL` 就是裝好了。

裝完再重開一次 Claude Code，第一次會問要不要啟用專案的 MCP 伺服器 `pob`，選允許。

### 3. 開始用

在工作資料夾直接問，例如：

```
用 buildcraft 流程讀這個 build：〈pobb.in 連結〉，換到預設的尺上，告訴我能不能照抄。
```

```
我的角色叫〈名字〉，預算 10 神聖石，下一步該買什麼？
```

第一次講到你自己的角色時，Claude 會請你在 PoB 匯入角色，並在工作資料夾建一份 `<角色>_現況.md`，之後每一輪都從那裡接著做。

## 更新

```
claude plugin marketplace update poe-buildcraft
claude plugin update buildcraft@poe-buildcraft --scope project
```

更新之後重開 Claude Code。PoB 自動更新時，量數字的引擎也要跟著換版本：工具會停下來，印出要跑的兩行 git 指令。

## 你的資料放在哪裡

- 角色的現況、階段數字、手段評估、筆記：工作資料夾裡的 `.md` 檔。
- Claude 做的 PoB 檔：PoB 的 Builds 資料夾，檔名 `bc_` 開頭。你自己的 build 檔只讀不改。
- plugin 有一個 hook，擋住直接改 Builds 資料夾的檔案，也擋住整份讀取 PoB 的 `Settings.xml`（裡面有帳號的 token）。

## 回饋

Claude 每次學到新東西（過期的機制、犯過的錯、新的名詞），會寫進工作資料夾的 `buildcraft_筆記.md`。歡迎把裡面的內容貼到 [issues](https://github.com/andycom12000/poe-buildcraft/issues)，規則會跟著改。

## 授權

MIT，見 [LICENSE](LICENSE)。Release 附的 LuaJIT 執行檔是 [LuaJIT](https://luajit.org/) 2.1（MIT），授權檔在壓縮檔裡。PoB 引擎和 pob MCP 由安裝步驟從它們自己的 GitHub 下載，各自的授權見各自的 repo。

## 開發

```
python -X utf8 dev/check_all.py
```

跑工具的單元測試、文件檢查和 `claude plugin validate`。引擎相關的檢查是 `plugins/buildcraft/tools/doctor.py`，要在裝好工具的工作資料夾跑。
