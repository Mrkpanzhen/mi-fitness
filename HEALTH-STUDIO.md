# 脉间 · Mi Health Studio

在 Windows 上查看小米运动健康历史，不需要云端 UI、Node 或外部图表服务。仪表盘只监听本机的 127.0.0.1。界面、报表和 CLI 都读同一个 SQLite 数据库；演示记录使用独立数据库。

## Windows 桌面版

双击 **MiHealthStudio.exe** 打开独立窗口，不会启动外部浏览器或弹终端。应用与同目录的 `_internal` 文件夹需一起保留。需要系统安装 Microsoft Edge WebView2 Runtime。

- 普通启动使用原来的本地 SQLite 数据库。加 **--demo** 可预览独立的模拟数据。
- 在「数据同步」里选择**在客户端扫码**，或**选择已有凭证**，再选择你自己的共享记录。不要选择其他亲友。
- 连接后建议先同步 30 天，再按需补到 365 天（以小米实际共享时间范围为准）。
- 开发者可以在仓库根目录执行 **scripts/build-desktop.ps1** 打包。原来的命令行方式仍保留给本地 agent，也可作为开发预览方式。

也可以用命令行，在项目目录运行：

~~~powershell
uv run mi-fitness-studio serve --demo --port 8766 --open
uv run --extra cli python -m mi_fitness.studio_setup
uv run mi-fitness-studio serve --open
uv run mi-fitness-studio sync --days 7
uv run mi-fitness-studio query --days 30
uv run mi-fitness-studio query --days 90 --end 2026-12-04
~~~

## 数据库和 agent

Windows 默认路径：%LOCALAPPDATA%\MiHealthStudio\health.sqlite3；演示库是同目录的 demo.sqlite3。SQLite 本身未加密，建议使用带设备加密、仅自己使用的系统账户；不要把数据库、备份、凭证或报告上传到共享仓库。

- 推荐 agent 使用 **query**。它只读，返回 JSON，包含日期范围、时区、是否演示、日指标、测量事件和同步提示，不含 UID 或凭证。
- 也可通过 **SQLite mode=ro** 查询视图 **daily_metrics**（每天一行）和 **measurement_events**（按测量时间）。原始字段与睡眠片段保留在 **recordings.payload**，便于本机分析。
- 日期按 UTC+08:00；睡眠按设备上报日归档，片段保留前晚入睡和次日醒来的时间戳。缺失是 NULL/无记录，真实 0（例如设备明确上报 0 步）不会被当成缺失。
- 睡眠、步数、心率、血氧、活动热量、站立、强度主要是日聚合；体重和血压使用 SDK 可取得的测量记录。不是设备的逐秒数据，不能保证拉到超过共享范围或上游未返回的记录。
- 每次只同步显式选择的一个 UID。不同账号请分别用 **--db** 建库，不混用。配置信息和 token 都留在本机。不能登录、未共享、部分时间超出范围会显示提示，不会以 0 补数据。

界面不会自行诊断，也没有接入自动健康建议或云端模型。已有的健康任务未更改。
