# 项目长期记忆

## 协作规则（必须遵守）

- **改完代码不要自动构建、不要自动安装。** 做完改动后停下等用户明确指令。
  构建和安装是用户的决定，不是交付的一部分。
  - 构建：`python build.py`
  - 安装：`installer/output/Onkoku-<版本>-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`
- 版本号在 `gui.py` 的 `APP_VERSION` 和 `installer/onkoku.iss` 的 `AppVersion`，
  两处必须同步改。
- 结论要一致：如果实测/分析得出“某方案不划算”，就不要再把它做完，
  先向用户确认。

## 环境事实

- 应用运行时：`%LOCALAPPDATA%\Programs\Onkoku\runtime`（ffmpeg / whisper / llama）
- 模型：`%LOCALAPPDATA%\Programs\Onkoku\models`（whisper）与
  `%LOCALAPPDATA%\Onkoku\models`（翻译 gguf）
- 构建前如果 `dist/Onkoku` 存在，要**先移走**再构建（直接删会被批量删除策略拦下）
- 测试样片：`%TEMP%\logo_work\anime.mkv`（21 分钟）、`clip2.mkv`（12 分钟）
