# PoB2 的 headless（還沒做成工具）

跑 PoB2 headless、量使用者從遊戲匯入的角色時讀這一份。「架起來」做一次；「量匯入的角色」每次量都照步驟做；後面幾節是步驟裡會查的參考。

這一份的實測都在 PoB2 portable 版：v0.24.0（2026-12-11，預設角色配一把弓〔實測：2026-12-11，PoB2 v0.24.0〕）到 v0.26.0（2026-12-20，匯入的 71 級角色）。

## 架起來

要架之前先問使用者；已經架好、使用者用過的，直接用，不用再問。架法：把和使用者的 PoB2 同版本的官方 release zip 解到一個新資料夾，加上下面說的兩個檔。不複製使用者的 PoB2 資料夾：portable 版的 `Settings.xml`（含登入）和 `Builds` 都在裡面。也不直接跑那個資料夾：PoB2 會自動更新，版本會跟著變。

- **缺的檔。** release 的 zip 沒有 `HeadlessWrapper.lua` 和 `_SimpleGraphic.def.lua`，從 PoB2 github 同一個 tag 拿。實測走的就是 release 加這兩個檔；release 的 `manifest.xml` 有 branch 和 platform，所以 `devMode` 是 false。git checkout 的結構和 PoE1 的 PoB 一樣是 `src/` 加 `runtime/`，沒跑過，它會進 `Launch.lua` 的 dev mode。
- **用 release 的檔跑。** 不用 git checkout。工作目錄是新資料夾的根目錄，`LUA_PATH=lua/?.lua;lua/?/init.lua;;`，`LUA_CPATH=?.dll;;`。實測用的是 PoE1 引擎那一套 LuaJIT 2.1。
- **第一行的 `#@`。** 和 PoE1 一樣：用一個先在檔案開頭加 `--` 再載入的 runfile，並讓 `dofile = runfile`。
- **build 碼。** `Inflate`、`Deflate` 是回傳空字串的 stub。讀 build 碼要用 FFI 接 exe 旁邊的 `zlib1.dll`，作法和 PoE1 的 `tools/lua/bc_headless.lua` 一樣。用這個 FFI 的 `Deflate` 壓出 build 碼再讀回來，數字完全一樣；GUI 或 pobb.in 匯出的碼沒讀過。
- **寫檔。** headless 的 `userPath` 是 `/`（磁碟根目錄）。實測沒有寫任何東西進去，也沒有寫進複本；存檔和存設定的路徑沒測過。
- **主控台訊息。** `missing node N` 是 `Classes/PassiveTree.lua` 印的。說 GUI 也會印、不影響數字，是讀原始碼推的〔推論〕：沒看過 GUI 的輸出，也沒查斷掉的連線會影響什麼。
- **讀原始碼、沒跑過的〔推論〕。** 啟動出錯時 `HeadlessWrapper.lua` 會呼叫 `io.read` 等輸入，所以跑的時候關掉 stdin，不然會卡住。`lcurl.safe` 被換成 stub，pobb.in、poe.ninja 的連結要在 PoB 外面抓成 build 碼的文字再餵進去。
- **天賦樹。** v0.24.0 只有 0_1 到 0_5 的樹，v0.25.0 起有 1_0（[10](10_PoE2.md) 第五節）。headless 算的是檔裡存的 `treeVersion`。
- **跟著 GUI 更新。** PoB2 自動更新後，兩個 headless 檔要換成新 tag 的（v0.24.0、v0.25.0、v0.26.0 這兩個檔都一樣，git hash 相同，2026-12-17 查；版本一樣時只要改 `bc_calc.lua` 的 `WRAPPER_VERSION`）。讀 `manifest.xml` 版本號時不要假設屬性順序：v0.25.0 的 `<Version>` 把 `branch` 放在 `number` 前面，寫死 `<Version number=` 的比對會讀到 nil〔實測：2026-12-12，PoB2 v0.25.0〕。
- **腳本放哪。** 自己寫的量測腳本放在 scratchpad，不放進 PoB2 資料夾。`HeadlessWrapper.lua` 會改掉全域的 `arg`：要讀命令列參數，在載入它之前先存起來〔實測：2026-12-20，PoB2 v0.26.0〕。

## 讀數字

- **輸出的欄位。** 實測確認有這幾個，名字和 PoE1 一樣：`TotalDPS`、`CombinedDPS`、`FullDPS`、`WithBleedDPS`、`WithPoisonDPS`、`WithIgniteDPS`、`TotalEHP`、`Life`、`EnergyShield`。一下最多能吃多少是 `PhysicalMaximumHitTaken`、`FireMaximumHitTaken`、`ColdMaximumHitTaken`、`LightningMaximumHitTaken`、`ChaosMaximumHitTaken`（2026-12-19 起用過）。沒看到穿刺的欄位。其他欄位不能照 PoE1 的名字假設：名字不對時讀到的是 nil，不會報錯，所以每一個要用的欄位先確認讀得到值。合計 DPS 加了哪些，照 [10](10_PoE2.md) 第三節寫出來。
- **主技能實際的等級。** `build.calcsTab.mainEnv.player.mainSkill.activeEffect.level`。物品給的技能，這個數字和 XML 的 `level` 可能不一樣（「物品給的技能」那一節）。

## 量匯入的角色

使用者自己的檔只讀：每一步都在 scratchpad 的複本上改。PoB2 匯入時會改掉幾項設定（下一節），照原樣跑的數字不能直接報。

1. **對同步。** 看 `Builds` 裡角色檔的修改時間和 `<Build level=…>`，和角色現況檔的「最後一次同步」比；比現況檔、交接筆記新的同步，以新的為準。`poe_api_response.json` 每次下載都會被覆寫，存的是最後下載的那個角色：確認名字和等級對得上要量的檔。完成條件：講得出量的是哪一次同步（時間、等級）。
2. **複本。** 把角色檔複製到 scratchpad。完成條件：之後每一步都只改複本。
3. **勾選型任務。** 照 `poe_api_response.json` 的 `passives.hashes`，刪掉做完的任務那幾行 `boolean="false"`（hash 對照在下一節）。完成條件：勾選型的 9 個 hash 都對過。
4. **選項型任務。** 被清掉時檔裡什麼都沒有。選了哪一個看 API 的 `passives.skill_overrides`（下一節「hash 對照」）；讀不出來時，從上一次量的複本抄 `string=` 那幾行，也沒有就問使用者。漏補時防禦會低估：Tribal Medicine 的 30% 護甲、閃避、能量護盾，讓能量護盾型角色少 8%（2026-12-20：3,466 對 3,758）。完成條件：選項型的 7 個，每個都補了值，或寫明「沒做」「不知道選了什麼」。
5. **抗性懲罰。** 設成和遊戲面板對得上的那一個，例如第 4 章打完是 -50%：`<Input name="resistancePenalty" number="-50"/>`。檔裡沒有這一項就是 -60%。完成條件：寫出設了多少、根據是什麼。
6. **條件。** 「近期消耗過元素灌注」「近期冰緩／點燃／感電過敵人」預設沒勾（「PoB2 怎麼算」的灌注、迴響兩條）。build 吃得到時兩個數字都報。完成條件：每個條件都寫明勾了沒。
7. **物品給的技能。** 找沒有 `source` 的假技能組（「物品給的技能」那一節）：有的話把輔助搬回物品那組，關掉假的。完成條件：主技能是真的那組，報的是 PoB 實際用的等級。
8. **跑和核對。** 用架好的 `bc_calc.lua` 跑複本，要比很多個變化時照「一次比很多個變化」寫腳本。精魂、三抗和遊戲面板對一次；生命、能量護盾、精魂和上一次同步量的比，差很多先找原因（漏了第 4 步最常見）。完成條件：報數字時列出第 3 到 7 步設了什麼、和什麼對過。
9. **留存。** 量過的複本和那一次的 `poe_api_response.json` 各存一份到不會被清掉的資料夾，現況檔寫出路徑：scratchpad 會被清，`Builds` 裡的角色檔每次同步都會被蓋掉，下一次量要從這份抄第 4 步。完成條件：現況檔寫的路徑上有這份複本。

## 匯入時 PoB2 改掉的設定

- **照原樣跑。** 使用者從遊戲匯入的 16 級角色（存成 XML）照原樣跑，DPS、生命、能量護盾、抗性都和檔裡 GUI 存下的 `PlayerStat` 一樣〔實測：2026-12-13，PoB2 v0.25.0，樹 1_0〕。
- **哪個按鈕會改。** 匯入頁每按一次「Passive Tree and Jewels」，PoB2 就改寫抗性懲罰和任務獎勵的設定，手動改過的也蓋掉；「Items and Skills」不動它們〔資料：PoB2 v0.25.0 `Classes/ImportTab.lua` 的 `ImportPassiveTreeAndJewels`；待裝的 0.26.0 和 2026-12-15 的 dev 分支同樣寫法〕。
- **抗性懲罰 `resistancePenalty`。** 程式想照估出的章節設，可是它只認數字和 `"Endgame"`，`Modules/Build.lua` 存的是 `"Act 3"` 這種字串，所以一律設成終局 -60%。-60% 是預設值，不存進檔：檔裡沒有這一項就是 -60%。選項是第 1 章 0% 到終局 -60%，每章 -10%，章節的標籤是 PoB2 自己的。和遊戲面板對過一次：剛打完第 4 章的 57 級角色，做完的任務照 hash 勾好，設 -50%（PoB 標成「Act 6」）時精魂和三抗和遊戲面板完全一樣（60，42／40／71）；設 -40%（標成「Act 5」）時火、冰各多 10〔實測：2026-12-17，PoB2 v0.26.0，使用者看遊戲面板〕。所以不要照 PoB 的章節標籤選，選和遊戲面板對得上的那一個。第 5、6 章和地圖還會不會再扣，沒查。
- **任務獎勵**（+30 精魂、+10% 冰抗等）。`ImportQuestRewardConfig` 拿角色資料的 `passives.quest_stats` 比對，對不到的勾全部取消，選項型的（Medallion、Venom Draught 等）設回「Nothing」。1.0 的回應裡，`quest_stats` 只剩 `30 [BrokenFace|Broken Boss Faces]` 一行，獎勵在 `passives.hashes` 裡，是隱藏的被動，id 開頭是 `QuestFlagRewardPassive`（例如 34570 是貝伊拉的 +10% 冰抗，46213、14354 是兩個 +30 精魂）。說是 1.0 從 `quest_stats` 搬過去的是推論：沒看過 0.5 的回應的 `hashes`。PoB2 只看 `quest_stats`，樹上沒有的 hash 在 `PassiveSpec:ImportFromNodeList` 裡被略過，所以獎勵全被取消〔資料：2026-12-14 匯入 42 級角色時 PoB2 存下的 `poe_api_response.json`。它有 8 個 hash 不在 PoB2 的 1_0 樹，也不在 GGG 的 `poe2-skilltree-export`（1.0.0 preview）裡，都在 RePoE 1.0.0.4 的 `passive_skill_trees/Default.json`；第三方專案 pob4agents 2026-12-15 也記下 WeGame 的回應有同樣的搬家〕。同一個角色 16 級時就被取消過，那時遊戲面板有 30 精魂〔實測：2026-12-13，使用者看遊戲面板〕。所以做了哪些任務，看 `poe_api_response.json` 的 `hashes` 就知道。
- **hash 對照。** 查 RePoE `Default.json` 裡 id 以 `QuestFlagRewardPassive` 開頭的 19 個節點，對到 PoB2 的哪一個勾照 pob4agents 的 `quest_passives.ts`（GPL，只參考對照，不抄程式）。RePoE 抓得到的路徑是 `https://repoe-fork.github.io/poe2/passive_skill_trees/Default.json`，節點在 `passives` 底下，鍵是 hash 字串；`passive_skills.json`、`passive_skills.min.json` 是 404（2026-12-18）。固定獎勵的 9 個數值和 PoB2 的 `QuestRewards.lua` 對得上。
  - 勾選型的 9 個：34570 Beira、46213 King In The Mists、17386 Candlemass、49308 Sisters of Garukhan、14354 Ignagduk、49123 Blackjaw、9654 第 4 章 Silent Hall（+5% 魔力），加上第 5 章的兩個，PoB2 掛在幕間的標籤下：48343 神秘藥罈（+5% 生命）是「Interlude 2 Khari Crossing Molten Shrine」，55625 寶石殼顱骨（+40 精魂）是「Interlude 3 Kriar Village Lythara」。
  - 選項型的 7 個：22820 Medallion、52660 Venom Draught、30762／61559／7855 三個紋身（Tawhoa、Tasalio、Ngamahu）、61963 Karui Lesson（PoB2 的 Tribal Medicine）、64768 Goddess of Justice。做了的會出現在 `skill_overrides`，鍵是 hash，值的 `stats` 是選的那一個：2026-12-20 的回應 7 個都有，拿掉 `[Key|顯示]` 標記和 Global 一字後，和 PoB2 `Data/QuestRewards.lua` 的 `Options` 逐行對得上〔資料：2026-12-20，71 級角色的回應〕。2026-12-18 記過一次這些值是 `null`，那時選了哪一個要問使用者。同一天也發現：手抄的複本把 Medallion 抄錯了一次，從 API 讀比從上一個複本抄可靠。
  - PoB2 的「Qimah Seven Pillars」在 RePoE 1.0 找不到對應的任務被動〔資料：RePoE `Default.json`，2026-12-18，62 級角色的回應有 16 個任務 hash〕。
  - `Data/QuestRewards.lua` 最後是照 0.5 改的，RePoE 1.0 的任務被動裡有三個它沒有（Vorana's Boon 全抗 +5%、Uhtred's Boon +10 精魂、Medved's Boon 生命和魔力各 5% 增加），是哪個任務給的沒查。
- **檔裡怎麼存。** 勾選型的只存沒勾的（`boolean="false"`），選項型只存選了的（`string="…"`，兩行的獎勵在字串裡換行），選項型被清掉時檔裡什麼都沒有。
- **精魂。** 精魂不夠時，常駐技能在 PoB 裡不會算進去。`poe_api_response.json` 已經被別的角色覆寫時，備案是看 `PlayerStat` 的 `Spirit` 減 `SpiritUnreserved`：這是 PoB 認為保留的量，遊戲裡那些技能開著，面板精魂就不會比它少，可以猜漏勾了幾個 +30 精魂的任務。
- **上游。** 2026-12-15 已向上游回報：任務獎勵是 PoB2 issue 2835，抗性懲罰是 2836。匯入前先看這兩個 issue 修了沒，修好之前照「量匯入的角色」的步驟處理。

## PoB2 怎麼算

- **詛咒。** 詛咒的技能組開著時，PoB 把詛咒當成一直掛在敵人身上，算進主技能的 DPS〔實測：2026-12-13，元素要害 7 級讓餘燼齊射從 632 變 825〕。遊戲裡詛咒要手動放，報數字時寫出含不含詛咒，和上一次比也要用同一種。寒霜爆的曝曬也一樣算成一直掛著。
- **敵人的抗性會被詛咒減掉。** 2026-12-18 量的角色：敵人火抗 29（`enemyIsBoss` 用預設），上了元素要害 -26，剩約 3%；主樹已有 8% 穿透，PoB 的穿透只減到 0，所以再加 3 個穿透小點量出來是 0。說「穿透沒用」之前，用 `enemyDB:Sum("BASE", nil, "FireResist")` 加上 `ElementalResist` 看敵人實際的抗性。
- **魔力暴風（Mana Tempest）。** 技能組開著時，PoB 當成一直站在暴風裡〔實測：2026-12-14，33 級，關掉魔力暴風，餘燼齊射含詛咒從 1465 變 984〕。遊戲裡要站在裡面、而且一直耗魔力才有：報數字時寫出來。
- **烈焰之牆。** 對穿過它的投射物的加成，PoB 沒算〔實測：同一次，關掉烈焰之牆，餘燼齊射的 DPS 不變〕。
- **武器天賦（weapon set passives）。** 存在 `<Spec>` 底下的 `<WeaponSet1 nodes=…>`、`<WeaponSet2 …>`，那些點也列在 `nodes` 裡，PoB2 只在算那一套武器的技能時套用〔資料：`Modules/CalcSetup.lua`〕。
  - 匯入時每個技能組都標成 `set1="true" set2="true" set3="true"`，看不出玩家把技能分到哪一套，所以第 2 套的天賦（例如曝曬效果）不會進第 1 套主技能的 DPS。把寒霜爆改成只在第 2 套，PoB2 v0.25.0 的餘燼齊射數字也一樣〔實測：2026-12-14，33 級〕：報數字時把這一塊列成沒算進去。
  - 要估它的價值，把第 2 套的點連同路徑上的點整串改標成第 1 套：只改幾個核心天賦時，PoB 只算到其中一部分〔實測：同一次，只改 4 個曝曬點 +6%，連路徑上的元素傷害一起改 +23%，元素傷害自己只有 +3%；推測是路徑沒連上的點不算，沒查原始碼〕。
  - 套用到的那一套 PoB 有算：拿掉第 1 套的三個迴盪，餘燼齊射掉 18%〔實測：2026-12-18，PoB2 0.26.0〕。
  - 同一個角色前一次同步的檔沒有 `<WeaponSet>`，那些點被當成一般天賦，前後兩次的數字不能直接比。
- **灌注：「近期消耗過元素灌注」**（`conditionInfusionConsumedRecently`）預設沒勾，帶這個條件的天賦都不算。build 有在消耗灌注時（例如風暴漩渦留下閃電灌注痕跡、餘燼齊射消耗它），兩個數字都報，勾了的那個當上限：「近期」是過去 4 秒（poe2db `Recently`），灌注不是一直有〔實測：同一次，勾上之後餘燼齊射不含詛咒 1172 變 1417〕。PoB 不分灌注種類，哪個技能吃得到哪一種要自己對：風暴漩渦消失時留閃電痕跡，寒霜爆引爆時留冰痕跡，虹吸元素在冰凍、點燃、感電時各有機率留冰、火、閃電痕跡；餘燼齊射、烈焰之牆只吃閃電，電球吃冰，彗星吃火，烈炎風暴三種都吃。關鍵天賦元素之相把你產生的痕跡換成下一種（火變電、電變冰、冰變火），所以點了之後風暴漩渦的痕跡餵不到餘燼齊射，改成餵電球〔資料：PoB2 0.26.0 `Data/Skills` 的技能敘述、poe2db Siphon_Elements、Frost_Bomb，2026-12-18〕。
- **迴響：「近期冰緩／點燃／感電過敵人」**（`conditionChilledEnemyRecently` 等三個）也預設沒勾：武器天賦的三個迴響（Echoing Frost／Thunder／Flames）不算進去，勾了餘燼齊射 +19%〔實測：2026-12-18，62 級，PoB2 v0.26.0〕。報數字時同灌注那一條，兩個都報。
- **PoB2 0.26.0 不算的天賦。** 「消耗 100% 最大魔力後獲得元素統治者」這類拿統治者的點，解析不了，等於沒有（元素統治者照 poe2db 是法術元素傷害 25% 更多，10 秒）；奔放（Effervescent）只算固定 4% 施放速度，「過去 8 秒每種法術」那段沒解析。比天賦時在物品上加一行等效詞綴（例如「25% more Spell Damage」「12% increased Cast Speed」）量「效果在身上」的上限，兩個數字都報。

## 物品給的技能

- **能不能自己放。** 傳奇物品「賦予技能」給的技能，先確認能不能自己放，再拿它和技能寶石比。觸發版（擊殺、暴擊時才放）不能自己放，只幫清圖。四個地方看得出來：poe2db 物品頁滑過技能名稱，標籤有「觸發」；PoB2 `Data/Skills` 的 skillTypes 有 `InbuiltTrigger`；交易站的 stat id 帶 `triggered`；遊戲 API 的技能標籤有 `[Trigger]`。2026-12-19 的例子：地縛者（Earthbound）的「賦予技能：等級 X 電球」是擊殺感電敵人時觸發的，使用者問能不能拿它代替切電球寶石，答案是不能。
- **等級和孔數。** 物品給的技能等級看物品等級，寶石等級的上限看角色等級，孔數看技能等級（10–14 級 3 孔、15–19 級 4 孔、20 級 5 孔）。兩張對照表在 poe2db 完美工匠石（`Perfect_Jewellers_Orb`）頁的 Character level skill scaling、Item level skill scaling。1.0 起工匠石也能用在物品給的技能上。寫「升到幾級多一孔」之前先對這張表，也看使用者那顆現在插了幾個輔助。
- **PoB2 會壓低等級。** PoB2 照角色等級和屬性，把物品給的技能壓到構得到的最高等級（`Modules/CalcSetup.lua` 的 `getGrantedSkillLevel`）。在 XML 裡改 `level` 沒有用，計算時會被蓋回去。遊戲 API 寫的是物品本身的等級和需求，例如 18 級、要角色 78 級。報數字時寫 PoB 實際用的等級（「讀數字」那一節）；遊戲裡會不會也壓低〔未驗證〕。2026-12-20 的例子：71 級角色、地縛者給 18 級電球，PoB 算 16 級，前一次寫「複本改成 18 級量」沒有生效。
- **假技能組。** 物品給的觸發技能插了輔助時，PoB2 匯入會多一個沒有 `source` 的技能組，裝著同名的一般技能（能自己放）和那些輔助；物品自己那組（`source="Item:…"`）反而沒有輔助。量的時候把輔助搬回 `source` 那組，再關掉假的那組。主技能選到假的那組會算出不存在的 DPS：2026-12-20 的例子是 9,003，觸發版本身只能比每一下的擊中。
- **交易站。** trade2 的 fetch 結果裡，物品給的技能在 `grantedSkills`（不在 implicitMods），屬性需求可能沒有 `requirements` 欄位。

## 物品和精魂

- **符文。** PoB2 的符文看物品文字的 `Rune:` 那一行。量「沒有這個符文」時，要連 `Rune:` 一起刪，只刪 `{enchant}{rune}` 詞綴數字不會變。
- **每一段要多少精魂。** 看 PoB2 `Data/Skills/*.lua` 每個技能的 `spiritReservationFlat`，也可以跑攻略那一組，看 `Spirit` 減 `SpiritUnreserved`。攻略頁的留言說要多少不要採用。

## 防禦

- **「被一下秒掉」。** 報各傷害類型「一下最多能吃多少」（「讀數字」那一節的五個欄位），不要只報 EHP。抗性只動元素那三個；能量護盾型角色的物理就是生命加能量護盾，要靠加總量或心靈昇華（Mind Over Matter，扣完能量護盾先扣魔力）。2026-12-19 的例子：心靈昇華 2 點讓五種都 +26%，魔力回復減半〔實測：PoB2 0.26.0〕。
- **能量護盾型角色要不要「順便疊護甲、閃避」。** 拿同等級、同樣詞綴數的純能量護盾底子和混合底子各量一次一下最多能吃多少，並查底子的力量、敏捷需求夠不夠。2026-12-19 的例子：混合的能量護盾少四成，物理一下能吃的反而少 9–11%，屬性需求也不夠〔實測：PoB2 0.26.0〕。

## 比天賦樹

- **屬性點。** PoB2 的 `TreeData/1_0/tree.lua` 把可以選力量、敏捷、智慧的屬性點都寫成「+5 to Strength」。實際選哪個存在每組 `<Spec>` 的 `<Overrides strNodes= dexNodes= intNodes=>`。報屬性需求或叫使用者點屬性點之前，先看 `Overrides`：電球彗星攻略第 6 章那 5 個點都選智慧，2026-12-17 小抄第一版照 `tree.lua` 寫成力量，寫錯了。
- **點的名稱、效果和連線。** 名稱和效果查 RePoE `Default.json`（「匯入時 PoB2 改掉的設定」的 hash 對照有路徑）：拿正規式從 PoB2 的 `TreeData/1_0/tree.lua` 切節點區塊，名稱對但效果會抓到別的節點的（2026-12-18 Affliction Enforcer 抓成加物理傷害，實際是點燃、感電、冰凍的機率）。連線查 `TreeData/<版本>/tree.lua` 每個點的 `connections`，反向的要自己掃一遍。
- **先算點數。** 武器套的點數 1 點在兩套各點一個，花的點數是「主天賦樹 + 兩套裡多的那套」（`Modules/Build.lua` 的 `EstimatePlayerProgress`）。武器套的上限等於任務給的點數。兩棵樹先照這個算出各花幾點，報差幾點，不然比出來的是點數差〔實測：2026-12-18，PoB2 0.26.0，比攻略碼和作者自己的天賦〕。設定差也先對好：敵人的抗性、武器套（「PoB2 怎麼算」那一節）。
- **路過的點。** 兩棵樹差一個路過的點（屬性點這類）時，先查它的連線再說「選哪個都行」或「可以不換」：它可能是後面武器套點的唯一入口。2026-12-18 的例子：攻略用來換掉元素之相的屬性點 38732，是第 2 套詛咒大師那串的入口（詛咒效果小點 42290 只接 38732 和 52254），不點它書的點接不過去；先前把洗元素之相寫成「遊戲裡驗過再決定」就錯了。
- **昇華的連線。** 一個核心可能要先點另一個核心才接得到。2026-12-19 的例子：女術者風暴編織者的風暴雕塑者（Shaper of Storms）接在二重打擊（Strike Twice）後面，兩個一起 4 點。
- **攻略分好幾個階段**（開荒的「進地圖」組、另一篇終局攻略）時，終局那棵當終點：中間階段要退、終局又會點回來的點不退，中間階段要點、終局又會退掉的點不點，洗點的錢只花在兩邊都有的點上。分段寫給使用者，每段寫出開始的條件（拿到哪件裝備、精魂多少、第幾次昇華）。2026-12-19 的例子：開荒 Spark Setup 要退強化屏障那串，終局樹留著，就不退。
- **洗點洗過頭**（例如照終局攻略多退了）時，先比三棵樹：原本的計畫、現在的、終局。終局也不要的點，不建議花金幣點回去，先用沒點的點補，補點只挑終局樹裡的點。2026-12-19 的例子：多退 12 點主樹，坦度沒變、電球少 24%，補 8 點主樹加 4 點武器天賦後回到 -12%，元素統治者在身上時追平。
- **要點防禦又沒有空的點。** 先找攻略自己後面階段會拿掉的點（比攻略各階段的天賦），再逐一拿掉「拿掉後其他點還連得上」的點量 DPS 和 EHP，報掉 0 的那幾個。

## 一次比很多個變化

`bc_calc.lua` 每跑一次都重新啟動 PoB，一次約 9 秒。要比幾十個變化（例如每一個輔助寶石各加一次），把啟動那段留著，改成讀一份檔案清單、每個檔各 `loadBuildFromXML` 一次再印數字：107 個檔約 38 秒〔實測：2026-12-14，PoB2 v0.25.0〕。加輔助寶石時用 `Data/Gems.lua` 的鍵當 `gemId`，並跳過和組裡已有的寶石同 `gemFamily` 的（遊戲裡同類別只能插一個）。PoB2 的階級是舊的（[10](10_PoE2.md) 第五節），比完再到 poe2db 查前幾名的階級。PoB2 換版本時寶石會改名或拿掉：v0.26.0 的 `Data/Gems.lua` 找不到 Fire Penetration I、Lightning Penetration、Inexorable Critical I、Projectile Acceleration I、Practical Magic I（2026-12-17）。候選名單對不到的會被略過，換版本後先看略過了哪些。

## 沒測過

GUI 或 pobb.in 匯出的 build 碼、永恆珠寶、`loadBuildFromJSON`、git checkout、pob MCP 能不能接 PoE2。用到其中一項時，先拿同一個檔和 PoB2 面板的數字對一次。

完成條件：headless 報的每一個數字都寫出 PoB2 版本、天賦樹版本和跑的是哪一個檔；量匯入的角色時，「量匯入的角色」九步的完成條件都達到；用到沒測過的項目時，已經和面板對過。
