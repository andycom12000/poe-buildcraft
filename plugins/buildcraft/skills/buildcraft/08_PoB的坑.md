# PoB 和資料來源的坑

這份是兩件事的唯一出處：PoB 算出來的數字是什麼意思、哪裡會算錯；價格和參考 build 從哪裡拿、各自的限制。量數字、讀別人的 build、查價之前，讀相關的那一節。

觀察的版本是 PoB 2.68 到 2.69（3.30 賽季）。新版 PoB 可能修掉其中幾條；量到和這裡不同時，寫進筆記檔（SKILL.md 第 5 節）。

## 一、PoB 數字的意思

- **兩種 DPS。** `TotalDPS` 只算擊中，叫「擊中 DPS」；`CombinedDPS` 加上流血和穿刺，叫「合計 DPS」。兩個都報，講明哪個是哪個。
- **引擎和 PoB 同一版。** 量數字的引擎和使用者的 PoB 不同版時，數字和 PoB 面板對不上。工具發現不一致會停下來，印出換版本的兩行 git 指令；PoB 自動更新之後最常遇到。
- **存檔裡的 `<PlayerStat>`** 是使用者最後一次在 PoB 存檔時面板上的數字，之後改了設定沒存就對不上。一個近戰 build 的檔，它和引擎重算的合計 DPS、擊中 DPS、EHP、生命完全相同〔實測：2026-12-08，PoB 2.68 存的檔，用 2.69.0 的引擎重算〕。pob MCP 的作者量過一隻施法 build，同一版的引擎和 PoB 視窗差了約 6%（施法速度 10.6 對 10.35），原因沒寫〔資料：pob-mcp 的 `building-character-dossiers` skill〕。所以一張表裡的絕對值和差值各用同一個來源，不把 `<PlayerStat>` 和引擎的數字放在同一列比。
- **魔力。** PoB 對付不起魔力的技能照樣算滿 DPS。拿 `ManaCost` 和 `ManaUnreserved` 比（`measure.py` 會查主技能）。被觸發的法術自己付魔力〔資料：Mark_GGG，見 [06](06_來源.md) 第三節〕：把那個法術設成主技能讀它的消耗，再和主技能的加起來。
- **插槽顏色。** PoB 照寶石在技能組裡的順序對應插槽：第三顆對第三個插槽。同色只給那顆寶石 +10% 品質（規則在 [04](04_版本變更.md) 第一節），所以品質 20% 的寶石放錯色，和品質 0 的放對色量起來一樣〔實測〕。檔裡的插槽顏色來自匯入的資料，不一定和遊戲裡相同。
- **插槽和連結。** PoB 不數插槽也不數連結，通過檢查的配置不一定塞得進那件裝備。寶石放哪一件，照使用者每一件實際的插槽數、顏色、連結排。
- **守護技能在 EHP 裡。** EHP 和最大承傷含已啟用守護技能的吸收量。熔岩護盾可以佔 EHP 的一半；它持續 3 秒、冷卻 4 秒，開著的時候冷卻不回〔實測〕。比坦度時，守護技能開、關各量一次。
- **物理減傷的上限。** PoB 算 EHP 用的那一擊，物理減傷到 90% 就封頂（耐力球多的時候常常到）。這時護甲類的升級只反映在物理最大承傷，EHP 不變甚至略降〔實測〕。評估護甲類升級時，EHP 和物理最大承傷都報，耐力球滿和掉光各量一次。
- **觸發輔助的等級上限。** PoB 不檢查。受傷時施放 1 級只輔助需求等級 38 以下的技能（熔岩護盾 7 級需求 37、8 級需求 40），PoB 照樣把連著它的 16 級熔岩護盾算成自動施放〔實測〕。說一個技能是自動的之前，對引擎 `Data/Skills/sup_str.lua` 和 `act_str.lua` 裡兩顆寶石的等級需求。
- **寶石等級可以設過頭。** PoB 讓寶石設到超過能練到的等級，不會警告。建議「把某顆寶石練上去」之前，對 `Gems.lua` 的 `naturalMaxLevel`：啟蒙練到 3 級就停，4 級只能汙染，5 級在遊戲裡沒有，PoB 卻照算〔實測，2026-12-09〕。
- **觸發的冷卻是一階一階的。** PoB 把觸發的冷卻往上取到伺服器 tick（0.033 秒）的整數倍〔資料：PoB `Modules/CalcTriggers.lua`、`Modules/Data.lua` 的 `ServerTickTime`〕。冷卻回復要跨過下一階才有用，差一點就是零。評估冷卻回復時換上去量，不照百分比估。
- **感電的效果。** PoB 只自動套用「必定」感電的來源；靠機率的，要在設定頁勾「Is the enemy Shocked?」並填效果，才算進 DPS〔資料：PoB `Modules/ConfigOptions.lua`，`conditionShockEffect` 的說明〕。所以元素 build 的 DPS 可能少算；攻略也可能把效果填得很高。量之前看設定頁這幾格，報數字時寫出用了多少效果。
- **設定頁的勾選會撐住效果。** 「Are you Fortified?」（`buffFortification`）勾著時，PoB 不管有沒有護體來源都算 20 層護體。拿掉一個技能、輔助或物品之前，查設定頁有沒有替它撐著效果的勾選（`buff…`、`condition…`、`use…Charges` 這類），一起關掉再量。
- **魔血（Mageblood）。** PoB 一律套用最左邊四瓶魔法功能藥劑，不管藥劑勾不勾。要量沒有它的版本：刪掉腰帶那一行、取消勾選藥劑。`dissect.py` 有「Belt (Mageblood) with every flask off」那一列。
- **近期使用戰吼次數（# of Warcries Used Recently）。** 攻略的設定算的是每一次按下的戰吼。只有自動戰吼時，是 4 秒 ÷ `IntimidatingCryCooldown` × 自動竭盡的戰吼數。天梯匯出的檔這一欄是空的，等於 0。天賦樹上有訓誡者（Admonisher）時才有影響。
- **戰法戰吼（Battlemage's Cry）。** 竭盡的攻擊會觸發被它輔助的法術，所以連著它的詛咒是自動的。說一個插著的法術是手放的之前，讀它連結的寶石。
- **詛咒。** 物品附帶的技能（「擊中時施加脆弱詛咒」這類）自己是一個技能組，使用者的檔裡可能被停用；PoB 把那個詛咒當 1 級。同時有物品的詛咒和同一個詛咒的高等寶石時，PoB 只算物品的；要量寶石，刪掉物品那一行。
- **沒解析的詞綴。** 有些異能固定詞綴 PoB 不解析，算成什麼都沒有（「擊中時 x% 機率威嚇敵人 4 秒」「被震地戰吼竭盡的攻擊增加 x% 傷害」這類）。pob MCP 的 `lua_simulate` 把它們列成 unrecognised。
- **「6 米內有稀有或傳奇敵人時」的詞綴。** 「… while a Rare or Unique Enemy is within 6 metres」（武器的工藝和隱匿詞綴）PoB 不解析，量到 0。要算進去，改寫成 PoB 認得的「… while a Rare or Unique Enemy is Nearby」。敵人設成頭目時條件就成立，設定頁 `multiplierNearbyRareOrUniqueEnemies` 填 0 或 1 結果一樣〔實測：2026-12-11〕。不要把條件刪掉：刪掉後武器上的「increased Attack Speed」被當成只算這把武器的攻速，量太高。遊戲裡這條應該是全域的（推論：stat id `attack_speed_+%_if_rare_or_unique_enemy_nearby` 沒有 `local_`，PoB `Data/StatDescriptions/stat_descriptions.lua`）〔實測：2026-12-11，雙手斧的工藝攻速 20%：刪條件 +13.6%，改寫 +8.8%，不算 +1.4%〕。
- **穿刺的層數。** 設定頁「# of Impales on enemy」沒填時，PoB 算滿層（5 層）〔資料：PoB `Modules/CalcPerform.lua`，`Multiplier:ImpaleStacks` 沒有時補上最大值〕。一個穿刺持續 8 秒、跟著之後的 5 下擊中〔資料：PoB `Data/Misc.lua` 的 `impaled_debuff_base_duration_ms` 8000、`impaled_debuff_number_of_reflected_hits` 5〕，所以要每 8 秒打中 5 下以上才是滿層；攻擊慢、常停手的 build，比較裝備時也量 3 層和 1 層（`multiplierImpalesOnEnemy`），報範圍〔實測：2026-12-11，一把 22% 穿刺的斧：5 層 +19.9%，3 層 +15.4%，1 層 +11.0%〕。
- **自傷。** 創造迴聲（Echoes of Creation）的 `SelfHitDamage` 套用護甲、物理減傷和受到傷害的修正，不套用「受到擊中的物理傷害 −N」。續航淨值怎麼算在 [03](03_擴張與升級.md) 第 4 步。
- **放大詞綴的附魔。** 「N% increased Explicit ... Modifier magnitudes」只放大帶 `{tags:...}` 的行。從角色匯入的物品沒有 tags，加上附魔量到 0%；把受影響的行手動乘上倍率再量。交易站上已經帶這個附魔的掛單相反：顯示的數值已經放大過，照抄進去量，不要再乘（一把帶 8% 附魔的斧，再乘一次會把 +19% 量成 +31%）。拿不準時對兩樣：數值有沒有超過那條詞綴最高階的上限（`Data/ModExplicit.lua`）；照抄算出來的物理 DPS 落在交易站 `pdps` 門檻的哪一邊（交易站和 PoB 都把武器品質和物理詞綴相乘）。
- **紋身和符文之結。** 天賦樹 `<Spec>` 底下的 `<Override nodeId="...">` 把整個節點換掉，那個節點的專精選項不算。說一顆天賦或專精沒有作用、或要改選之前，先看那個節點有沒有 Override。從 poe.ninja 拿的檔會帶著天梯玩家的紋身：列出來，算進成本。
- **第三個戒指欄。** 點了未見之手（無名血裔），PoB 才算第三個戒指欄裡的物品〔資料：PoB `Modules/CalcSetup.lua`〕。同步來的檔已經有一行空的 `<Slot itemId="0" name="Ring 3"/>`；另外加一行 Ring 3 會被它蓋掉，量起來什麼都沒變，要取代那一行〔實測：2026-12-10〕。
- **荒野蠻怒（奧莎比血裔的荒野之熊）。** PoB 只當成設定頁的勾選（`buffWildSavagery`），不算覆蓋率；盛怒照設定頁的固定值算。荒野之熊在盛怒滿的時候清空盛怒，所以「荒野蠻怒開著、盛怒全滿」在遊戲裡幾乎不會同時成立。報荒野蠻怒開、關兩個數字，盛怒用新上限的一半左右〔資料：PoB `Modules/ConfigOptions.lua`、`Modules/CalcPerform.lua`〕。
- **額外的能量護盾當作一直是滿的。** 腐化之魂（輝煌的虛榮奉多里亞尼之名時的基石：「獲得最大生命 15% 的額外能量護盾」「50% 非混沌傷害略過能量護盾」）這類給生命型角色一層能量護盾的東西，PoB 的 EHP 照滿的算〔實測：2026-12-12，一隻生命型野蠻人 EHP +8.0%〕。能量護盾被打到、生命被打到都會打斷回充〔社群：poewiki 能量護盾頁〕，身上有持續扣血的效果時（鮮血狂怒、正義之火、流血），那層護盾開打後扣光就回不來，持續的戰鬥裡約等於 0〔推論〕。報這類數字時寫明有沒有持續扣血，有就報 0 到 PoB 數字的範圍。
- **拿掉參考角色的永恆珠寶不等於它的價值。** 把參考角色那一格珠寶清空，範圍裡的基石會變回原本的基石，種子給的抗性、偷取這些也一起沒了，量出來的差混了好幾樣東西〔實測：2026-12-12，三份天梯角色拿掉輝煌的虛榮 EHP −8% 到 −29%，其中一份抗性掉到上限以下〕。要知道它給自己的角色多少，把那顆珠寶複製到自己的樹上同一個插槽、點同樣的路徑再量。
- **自己寫的運算式模組。** 專案的 `tools` 資料夾裡有和 plugin 工具同名的轉跑檔（`levers.py` 這類）。給 `measure.py` 用的暫存模組如果把專案的 `tools` 插到 `sys.path` 最前面，`measure.py` 後面 `import levers` 會拿到轉跑檔，整個跑一次 `levers.py` 然後報「unrecognized arguments」〔實測：2026-12-11〕。暫存模組 `import _plugin` 之後呼叫 `_plugin.first()`，或把路徑加在最後面。
- **工藝台的詞綴和同一組的詞綴。** PoB 讓一件物品同時有兩條同一組（`group`）的詞綴，不會警告；遊戲裡已經有那一組詞綴的物品做不出那條工藝。量「換一條工藝」之前，查 `Data/ModMaster.lua` 那條工藝的 `group`，對照物品上現有的詞綴〔實測：2026-12-12，頭盔已有火抗，量了把工藝換成火抗，遊戲裡做不出來；改量火焰與冰冷抗性（`FireAndColdResistance`，另一組）〕。
- **`leafcost.lua` 不看屬性需求。** 它每一列的損失只算 DPS、EHP、抗性和魔力；拿掉一顆力量點讓力量低於裝備需求，那一列照樣列出來。用它挑要退的點之後，整組用 `measure.py` 再量一次（它會查屬性需求）〔實測：2026-12-12，退力量葉 25531 後力量 292，胸甲要 293〕。
- **穿刺（Perforate）的血姿態。** `perforateSpikeOverlap` 上限是技能的最大尖刺數，DPS 和它成正比；報 1 根和全部重疊的範圍。
- **Vaal 寶石。** XML 的 `enableGlobal1` 是 Vaal 技能，`enableGlobal2` 是一般版。
- **多組 Loadout 的檔。** 引擎量的是指定的那一組；攻略檔不指定時，常常量到的是練等階段。先確認量的是哪一組。

## 二、pob MCP 的工具

- 報給使用者的數字用 `tools/measure.py` 這類腳本量。pob MCP 留著做四件事：塗抹的候選和路徑（`find_best_anointment`、`find_path_to_node`）、詞綴階級（`find_affix_tiers`、`classify_item_affixes`）、匯入 pobb.in 連結或 PoB 代碼、分享前更新檔案的 `<PlayerStat>`。
- MCP 不比對引擎和 PoB 的版本（腳本會）。引用從 MCP 拿到的數字之前，自己比一次兩邊的 `manifest.xml`。
- **Builds 的路徑有非英文字時（例如 Windows 帳號名是中文），`lua_save_build` 存不了檔**，回 `Illegal byte sequence`；匯入本身成功〔實測〕。改法：抓 `https://pobb.in/<id>/raw` 的代碼，base64url 解開再 zlib 解壓成 XML，用 `tools/pobxml.py` 的 `write_build` 存成新檔。`measure.py` 這些腳本在這種路徑下照常能用〔實測：路徑含中文的乾淨安裝〕。
- hook 會擋 MCP 寫到使用者自己的檔：`lua_save_build` 存回已經存在的檔（MCP 存回它載入的那個檔不需要 `overwrite`）、`save_tree`、`set_build_notes`、`restore_snapshot`。要改就先存成 `bc_` 開頭的新檔，在新檔上改。
- hook 也擋在 Builds 資料夾裡開子資料夾的工具：`snapshot_build`（`.pob-mcp/snapshots`）、`save_config_preset`（`.pob-mcp-presets`）、`output_directory` 不是 `"."` 的 `export_build`（`.pob-mcp/exports`）。PoB 的 build 清單會列出 Builds 底下每一個資料夾，點開頭的也列〔資料：PoB `Modules/BuildListHelpers.lua`〕。已經有這些資料夾時，告訴使用者，刪不刪由他決定。
- `batch_modify` 的 `set_flask_active` 和 `toggle_flask` 回報成功，數字卻不變。`lua_simulate` 的 `toggleFlask` 對一瓶有效；多瓶就改 XML。
- `lua_simulate` 帶星團珠寶的 `itemText` 一律顯示 unchanged，判斷不了星團的替換。星團節點的 id 從 65536 起；描述替換之前和改完之後，各列一次 `build.spec.nodes`（名字、`alloc`），因為改名一個核心天賦可能讓核心天賦換到別的 id。
- 屬性需求不足，MCP 只有 `lua_simulate` 會報；`measure.py` 每次都查。
- `lua_load_build` 會套用自動等級。
- **永恆珠寶。** 範圍裡的天賦換成什麼，引擎要用 zlib 解開資料表才查得到：大天賦都要查，輝煌連小天賦也查，PoB 標 Abyss 的五種每一個改動都查。解不開時那些天賦維持原樣，計算照常跑完，不會停下來。不查表的部分照算，例如激進的信仰把屬性小天賦換成 +10 奉獻〔資料：PoB `Classes/PassiveSpec.lua`〕。
  - `measure.py` 這些腳本用 PoB 自己附的 `zlib1.dll`（`tools/lua/bc_headless.lua`），找不到就停下來報錯〔實測：2026-12-08，激進的信仰。以前的腳本沒換掉範圍裡一個 +30 智慧的大天賦，智慧多算 30 點〕。doctor 的 `zlib` 那一行檢查這件事。
  - pob MCP 用名字找 `zlib1`，找不找得到看 PATH〔資料：pob-mcp `lua/vanilla_stdio_bridge.lua`〕。找不到時一樣查不到表，載入帶輝煌（Glorious Vanity）的 build 還會清空引擎的 `GloriousVanity.bin`（用 `python tools/rebuild_gv.py` 復原）。帶永恆珠寶的 build，數字用 `measure.py` 量。
- 沒有 MCP 工具能改紋身或符文之結，要改 XML 的 `<Override>`。
- MCP 的詞綴比對（`classify_item_affixes`，`tools/affixes.mjs` 用它）會把部分工藝台詞綴的前後綴判錯；混合詞綴有兩種讀法時不給空格數。`levers.py` 照詞綴表重數。PoB 的詞綴表不收它不計算的行（例如物品稀有度），那種行「沒有詞綴池」不代表什麼。

## 三、一個檔裡的多組 Loadout，和匯入角色

- 標題相同的天賦樹 `<Spec>`、`<ItemSet>`、`<SkillSet>`、`<ConfigSet>`，在 PoB 的 Loadouts 下拉選單裡是同一組。MCP 不會建；`tools/pobxml.py` 的 `cut_loadout`、`sets`、`used_ids` 在文字層處理。`mainSocketGroup` 和 `level` 屬於整個檔，不屬於某一組。
- **匯入角色會弄壞別組**〔資料：PoB 的 `Classes/ImportTab.lua`〕。匯入的物品會覆蓋檔裡第一個 `Unique ID:` 相同的物品，並裝上那個 id，於是另一組的那一件變成共用的；下一次勾「Delete equipment」匯入，就把它刪掉，天賦樹上的珠寶和星團節點跟著不見。匯入也會把等級改成手動（Manual），並把 `mainSocketGroup` 改回主技能在遊戲物品順序裡的位置。
- **作法：**
  - 專門一組 Loadout 給同步用（例如標題「Sync - import character here」），只有這一組的物品保留 `Unique ID:` 行；其他每一組都用自己的物品副本，拿掉那一行。使用者只匯入到這一組。
  - 所有技能組照匯入產生的順序排（胸甲、鞋子、頭盔、手套、武器、物品附帶的技能），主技能組的編號跟著它。某一件沒有寶石或連結斷開時，編號會位移。
  - 使用者同步之後：請他把等級切回自動；檢查每一組有沒有空格、節點數對不對、主技能對不對（`measure.py` 對主技能沒有傷害的階段報 FAIL）。
  - PoB 存檔時會改寫物品文字（加 `LevelReq`、重算護甲、補上物品附帶技能的名字）。使用者存檔之後，比較兩組用量的，不拿文字和備份比。
- 這套作法經過一次真的 GUI 匯入〔實測：15 組的檔，其他 14 組在等級切回之後數字完全相同〕。「某一件沒有寶石，編號位移」的情況還沒遇過。

## 四、PoB 的資料檔

都在引擎 checkout 的 `src/Data/` 底下（`.mcp.json` 的 `POB_PATH`）。

- **工藝台配方：`ModMaster.lua`。** 標 `unveiled_mod` 的要先揭露（所有「元素＋混沌」雙抗、「Damage while Leeching」這類）；沒標的是一般配方（單抗 29–35%、雙元素抗 17–20%、手套攻擊速度 7–12%）。工藝台沒有單混沌抗性。
- **異能固定詞綴：`ModEldritch.lua`。** 機制在 [07](07_提升手段.md) 第二節的「固定詞綴」。一條詞綴的權重 ÷ 那個部位、那一種、那一階的總權重 = p，期望要 1/p 顆異能灰燼或異能靈液；乘上那一階的價格。
- **一般詞綴：`ModExplicit.lua`。** 替空格量候選詞綴之前，從這裡查那個部位、那個物品等級能出的最高階和權重，不憑印象寫數值。
- **3.30 聯盟的臟器（viscera）：`Viscera.lua`。** 是 `Head`、`Body`、`Arm`、`Leg` 四格的物品；交易站的 `viscera` 分類，多數約 1 混沌石。

## 五、交易站

- **預設走公開查詢 API**，用 `python -I tools/tradeq.py`（用法在它的開頭）。回應不是 HTTP 200 就停下來回報，就算是自己的查詢寫錯也一樣，下一筆先不送。
- **一個指令一筆查詢，不接管線。** `a | b && c` 的 `&&` 看的是 `b` 的結束碼，`a` 失敗了 `c` 照樣送出。要截短輸出就先存檔再看。新寫的查詢第一筆單獨跑。
- **stat id 只從 `tradeq.py --find` 拿**（交易站自己的清單）。從 PoB 的 `tradeHashes` 抄的，交易站不一定認得，會回 400。
- **預設只查 Instant Buyout**（`tradeq.py` 的預設，`status` 是 `securable`）；`--all` 才含要密語賣家的掛單。給使用者的連結也一樣。要算進密語掛單時寫明，並標出點名的每一條是哪一種。
- **回報寫價格和詞綴，不寫賣家和帳號名字。** 說明掛單來自 API、連結沒有在瀏覽器打開過。交易站網頁會出現驗證畫面，留給使用者自己處理。
- **篩選的數字和掛單上印的不是同一把尺。** 護甲篩選把品質補到 20% 算；「總生命」含力量給的；「總抗性」含工藝。建模之前，把掛單換算成「品質補滿、要換掉的工藝拿掉」的樣子再量。規格要「洗出來的」詞綴時，`explicit.` 的條件之外，加一個 `not` 群組排除同一條 stat 的 `crafted.` id。
- **說「沒有貨」之前**，固定詞綴、一般詞綴、破裂詞綴三種寫法都查，並限定稀有度，不然傳奇會混進筆數。
- **沒有成功送過的篩選寫法**排到最後查；查不到確定寫法的那一項標「沒查價」。
- **可堆疊的入場物品**（頭目碎片、異界尊師的文書這類）沒有 Instant Buyout 的物品掛單，在大宗交易所（`tradeq.py --exchange <id>`，都要密語）和遊戲內的通貨交易所買。遊戲內交易所的價格看 poedb 那個物品頁的「24h Value」（`/us/` 是國際服的經濟，`/tw/` 是台服的）；繁中名稱從 `/tw/` 頁拿。
- **大宗交易所的密語價**常是遊戲內交易所的 3 到 5 倍，不拿來算做裝成本；便宜的通貨用 poe.ninja 的匯率對一次。
- **便宜的常見物品**在 Instant Buyout 有底價（一般的花崗岩藥劑約 5 混沌石）；照價格排序時，最前面幾筆可能是用別種通貨標價的。

## 六、poe.ninja

- 價格照物品名字算，不分洗值。洗值有差的傳奇和所有稀有物品，用交易站。
- pob MCP 的 `get_currency_rates` 只給通貨。其他物品的價格看 poe.ninja 的經濟頁面。
- 公開天梯角色的 PoB 代碼：`https://poe.ninja/poe1/pob/raw/overview/code?account=<帳號>&name=<角色>&overview=<聯盟>&type=exp`（PoB 自己用的那一個），base64url 再 zlib 解開是 XML。這種檔帶著角色主人的設定、紋身和藥劑，照 [02](02_讀懂與評價.md) 第三節換到同一把尺再比。

- **用 poe.ninja 的匯率估賣價會偏高。**一批結晶生靈之力在通貨交換實際賣到的，是 poe.ninja 換算的 76%（2026-12-10，18,810 個賣 1306 混沌石）。估刷圖收入時講明是行情換算，請使用者賣一批回報實際數字，之後用實賣價算。

## 七、論壇和 poedb 的原文

- 字句有關係時，用瀏覽器打開讀全文（內建瀏覽器的 `navigate` 再 `get_page_text`）。WebFetch 和網頁摘要只拿來找網址：摘要會漏句子，也會讀錯。
- GGG 員工（例如 Mark_GGG）會在官方論壇回答機制問題。寫「沒驗證」之前先搜一次；查一條機制的順序在 [04](04_版本變更.md) 的「怎麼查一條機制」。

- **poeplanner 的輿圖天賦樹連結不存選擇型天賦的選項。**連結解開只有節點編號，頁面上的統計也只寫「增加遭遇特定…的機率」。叫使用者照別人的樹點之前，把樹上要選的天賦列出來：作者的影片或文字有講就照講的，沒講就查選項給預設。選項在 poedb 的 `/us/Atlas_passive_skill`（選項列在那顆底下，`/tw/` 有繁中）；這份清單不全（惡意詞綴 Malignant Modifiers 就不在上面），所以也請使用者把遊戲裡要選的天賦名字報給你。地圖詞綴哪些是前綴、後綴、各給多少輿圖掉落加成，在 `/us/Maps_top_tier` 頁面裡 `new ModsView({...})` 的 `normal` 陣列。每顆天賦有自己的頁面（`/us/<英文名>`），上面的 PassiveSkillsHash 可以對連結裡的節點編號，確認那顆在不在樹上：連結 base64 解開，第 7 個位元組起每 2 個位元組一個編號，低位在前。

- **聖潔之花（豐收忌劫）可以洗出哪些詞綴**在 poedb `Harvest_league` 頁面的 HarvestTreeMods 表：8 條前綴、13 條後綴，沒有比重。`/tw/` 那一頁把 Sacred Fauna 也譯成聖潔之花，對照 `/us/` 才分得出來。

## 八、Solved Exile

<https://app.solvedexile.com> 是一個網頁版的配裝器，用自己的 Rust 引擎計算。來源和作者在 [06](06_來源.md) 第三節。

- **分工：PoB 量、Solved Exile 找候選。**
  - 報給使用者的數字和守門一律用 `measure.py`。Solved Exile 沒有 API 或命令列工具，接不進腳本；頁面上也看不到它對的是哪一版資料，所以 `engine.py` 那種版本比對做不了。
  - Solved Exile 用在 [07](07_提升手段.md) 第二節「先排、再掃」那兩步：Lab 的 Offense（209 顆輔助逐一換）、Upgrades（拿掉每一件、每一點；相鄰的天賦）、Defense（眾神殿、設定依賴、元素弱化）、Clusters（每一個星團核心天賦）、Forbidden（禁忌烈焰和禁忌血肉的組合）、右欄的 Timeless（永恆珠寶種子，可以直接查交易站）。
- **數字和 PoB 一致**〔實測，一次：2026-12-08，近戰物理 build 的兩個檔〕。Lv94 那個檔每一個數字都和 PoB 2.69.0 相同，包括擊中、流血、EHP、五種最大承傷、生命、魔力、屬性和回復。另一個 Lv89 的舊檔，EHP 和物理、火、冰的最大承傷差不到 1%，原因沒查。法術、召喚物、觸發類的 build 沒有對過。
- **標題的「Skill DPS」只算擊中。** 合計 DPS 要自己加：擊中 DPS 加上側欄的 Bleed DPS，有穿刺再加穿刺。
- **它的建議有 PoB 也有的盲點，另外還有自己的**〔實測，同一次〕。逐條要回 `measure.py` 重量：
  - **換掉一格時，設定頁的勾選照樣開著。** 拿護體輔助換集中效應輔助，它報 +17.1%；`buffFortification` 一起關掉之後，EHP −20%。
  - **嗜血輔助一樣量成 +17.1%。** 那是 `conditionEnemyBleeding` 還勾著的數字；嗜血會讓主技能不能造成流血，沒有別的流血來源時，實際是 −15.9%。
  - **Better passives 會建議拿掉功能性的專精。** 12% 魔力保留效率、戰吼給盛怒、充能持續時間、戰吼不竭盡位移技能，它都量成「No change」，就建議拿掉換成傷害點。保留效率拿掉之後，魔力不夠付技能消耗。
  - **頁面自己寫明的限制。** 屬性需求不夠照樣算生效；魔力保留不夠的光環照樣算；召喚物多出來的傷害還沒算；Lab 標 alpha。它也會建議召喚幽魂和魔像，不管有沒有寶石格。
- **它比 PoB 方便的地方。**
  - 物品頁每一條詞綴標出前綴或後綴、第幾階。pob MCP 的詞綴比對判錯（第二節）時，拿來對照。
  - 物品頁和 Upgrades 會列「拿掉這件少多少」。
  - Survival 會模擬特定頭目的招式（例如塑界者的球、重擊、光束），看打完剩多少生命。
- **貼 build 之前先問使用者。** 貼上去的是使用者整隻角色。它的隱私權政策（2026-11-28 版）寫：build 存在瀏覽器裡，但計算時會送到他們的計算伺服器；登入後選擇存到雲端的才會留在帳號裡。使用者同意的範圍只到那一輪。
