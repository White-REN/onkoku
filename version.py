"""版本号唯一来源。

之前散在三处：`gui.py` 的 `APP_VERSION`、`qtui/window.py` 侧边栏写死的
`v2.7.0`、`installer/onkoku.iss` 的 `#define AppVersion`。改版本时漏掉任何
一处，界面上显示的和安装包文件名就对不上。

现在统一从这里读：
- `gui.py`（旧 Tk 界面）直接导入
- `qtui/window.py` 拼成 `v2.7.0 · OFFLINE`
- `build.py` 传给 ISCC：`/DAppVersion=2.7.0`，覆盖 iss 里的默认值
"""

APP_VERSION = "2.7.0"
