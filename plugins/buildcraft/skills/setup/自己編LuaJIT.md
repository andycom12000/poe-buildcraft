# 自己編 LuaJIT（Windows）

給不想下載 Release 裡編好的執行檔的人。要下載好幾 GB 的編譯工具，大約半小時。

1. 安裝 Visual Studio Build Tools，勾「使用 C++ 的桌面開發」：`winget install Microsoft.VisualStudio.2022.BuildTools`，安裝程式打開後勾選那一項。
2. clone LuaJIT 的 v2.1 分支：`git clone -b v2.1 https://github.com/LuaJIT/LuaJIT.git "<Tools>\luajit-src"`。新版 PoB 的原始碼可能要很新的 v2.1 才讀得懂，所以用分支最新的那一版。
3. 開始功能表打開「x64 Native Tools Command Prompt for VS 2022」，在裡面跑：
   ```
   cd /d "<Tools>\luajit-src\src"
   msvcbuild.bat
   ```
4. 編好的 `luajit.exe` 和 `lua51.dll` 在 `<Tools>\luajit-src\src`。`.mcp.json` 的 `POB_CMD` 指向這裡的 `luajit.exe`。

`msvcbuild.bat` 說找不到 `minilua` 或 `buildvm` 時，表示這個命令列設了 `NoDefaultCurrentDirectoryInExePath`。把 bat 裡呼叫這兩個程式的地方改成 `.\minilua` 和 `.\buildvm` 再編。

完成條件：`luajit -v` 印出 `LuaJIT 2.1`，回到設定第 9 步跑 doctor。
