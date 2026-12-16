# damai-help

Windows 本地网页控制台，通过 USB、ADB 和 Appium 操作安卓手机上的大麦 App。当前源码版本为 1.2.3。

> **开始抢票会提交真实订单。** 使用前请核对演出、票档、数量、实名观演人及免密设置。已过开票时间时可能立即执行。停止任务无法撤销已发出的订单。请遵守平台规则。

## Windows 便携版

从 [Releases](https://github.com/ty-No-1/damai-help/releases) 下载 Windows x64 Portable ZIP，完整解压到可写目录，双击 `DamaiHelper.exe`。运行前请先停止其他版本上的任务。

### 1.2.3 更新

- 对明确的重试按钮，每次重新识别位置，同一按钮最短重试间隔从 550 毫秒缩短至 200 毫秒。实际间隔受页面加载和识别速度影响。
- 检测到收银台后停止点击，即使之后出现重试提示也只读等待。程序不会重复提交状态不明的订单。
- 便携版使用空白配置，首次运行请重新设置开票时间和张数。

### 1.2.2 更新

- 补充“立即购票”入口，优先识别原生购买栏中的单行文字，退回详情页后重新查找按钮。
- 识别期间切换页面时丢弃旧坐标。已标定的用户手动进入选票页后，可等待张数加载并接续操作，提交前核对演出、场次、价格和张数。
- 增加页面识别和首条购买指令的耗时日志。实际出票以平台订单为准。

## 从源码启动

准备 Windows 10/11 x64、Python 3.11、Node.js、JDK 和 Android SDK。请设置 JAVA_HOME 和 ANDROID_HOME，把 adb 和 npm 加入 PATH。测试环境版本见 [BUILD-INFO.json](BUILD-INFO.json)。

在项目根目录用 PowerShell 执行以下命令。已安装 Appium 和 UiAutomator2 的用户可跳过对应安装步骤。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm install -g appium@4.1.0
appium driver install uiautomator2@10.8.5
adb devices
.\start.bat
```

连接一台已开启 USB 调试的手机，在手机上授权电脑，并登录大麦。首次启动会从 `config.example.jsonc` 创建本地 `config.jsonc`。默认 1 张，开票时间留空。控制台默认使用 http://127.0.0.1:8787/，端口被占用时自动顺延。

手机缺少组件时，可先运行 `提取手机组件.bat`，从本机 Appium 安装目录提取 APK。检查手机组件目录后运行 `安装手机组件.bat`。已安装的设备无需重复操作。

## 使用

- **标定** 在已预约页面读取选中场次、票档及开抢时间。演出详情页只标定购买入口。购票张数以网页设置为准。
- **持续监听** 每轮检测后等待 5 秒，读取当前页面，不主动刷新库存或下单。关闭网页后仍在运行，点击停止监听结束。
- **开始抢票** 从目标演出详情页启动。程序使用手机上已选的场次和票档，调整数量并尝试提交。实名观演人需自行选好。缺货时转只读监听。
- **支付** 可能点击待付款订单的「去支付」。遇到应用锁、身份验证或订单状态不明时请本人核实。程序不输入密码，无法保证有票或到达支付页。

## 离线测试

以下测试使用模拟页面，不连接手机或下单。

```powershell
.\.venv\Scripts\python.exe -m unittest test_startup test_watch test_purchase
.\.venv\Scripts\python.exe bench_grab.py
```

## 构建和发布

- 本地控制台构建需要在虚拟环境安装 PyInstaller，然后运行 `build-local.ps1`。输出在 dist 目录，仍需本地运行环境。
- Windows 便携包构建需要一份完整的离线运行环境目录，包含 runtime、drivers、手机组件及其 checksums.json 等文件。将之前的便携包解压到独立路径，用 Python 3.11 运行 `python packaging/build_portable.py "D:\DamaiHelper-1.2.2"`。输出目录 release/DamaiHelper-1.2.3 必须尚未存在。
- 源码仓库不携带运行时、APK、个人配置和调试截图。请将便携 ZIP 作为 GitHub Release 附件单独发布。

## 来源与许可

基于 [barley-automation-tool](https://gitee.com/luozhiqiang520/barley-automation-tool) 修改。保留原作者版权声明，详见 [BSD 3-Clause 许可证](LICENSE)。第三方依赖分别遵循各自的许可证。
