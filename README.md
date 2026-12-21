# Chrome YT Music/Video → Discord Rich Presence

把 Chrome 里 YouTube Music 网页版正在播放的歌，显示成 Discord 的 “Listening to（歌名、歌手、专辑封面、进度条）” 状态；把正在看的 YouTube 视频网页版显示成 “Watching（标题、频道、缩略图，不显示时长）”。仅支持 macOS，需要 Python 3.10+。

<p align="center">
  <img src="docs/images/dc_presence.png" alt="Discord 个人资料中的效果：正在听 YouTube Music（歌名、歌手、专辑封面、进度条），正在观看 YouTube Video（标题、频道、缩略图）" width="411">
</p>

## 工作原理

```
Chrome (music.youtube.com / www.youtube.com/watch，跳过无痕窗口)
   │  
   │  AppleScript 让标签页执行 JS：navigator.mediaSession + <video>
   ▼
chrome_reader.py  ──►  main.py（每 2 秒轮询，检测切歌/暂停/拖进度）
                           │  
                           │  只在状态变化时推送
                           ▼
                 discord_presence.py（pypresence，本地 IPC 连 Discord 客户端）
```

| 文件 | 作用 |
| --- | --- |
| `chrome_reader.py` | 读取标题、歌手/频道、专辑、封面 URL、进度、时长、是否暂停、是否广告 |
| `discord_presence.py` | 组装 Rich Presence，按来源切换 Discord 应用 |
| `main.py` | 主循环，变化检测、Discord 断线重连 |
| `config.py` | 配置项，可用 `.env` 文件或环境变量覆盖 |
| `.env.example` | 本地配置模板，复制为 `.env`（不会上传到 git） |

## 准备

1. **建 Discord 应用**：打开 [Discord Developer Portal](https://discord.com/developers/applications)，点击 New Application。
   - `YouTube Music`：命名 `YouTube Music`，复制 **Application ID**，粘贴到 `YT_MUSIC_CLIENT_ID`。
   - `YouTube Video`：命名 `YouTube Video`，复制 **Application ID**，粘贴到 `YT_VIDEO_CLIENT_ID`。
2. **Chrome 设置**：菜单栏 **显示 → 开发者 → 允许 Apple 事件中的 JavaScript**（View → Developer → Allow JavaScript from Apple Events）。
3. **自动化权限**：首次运行时 macOS 会询问是否允许终端控制 Google Chrome，点允许。若误点拒绝，去 系统设置 → 隐私与安全性 → 自动化 里打开。
4. **Discord 设置**：用户设置 → 活动隐私 → 打开「与他人分享你的活动状态」。

## 运行

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 在 .env 中填写自己的 Application ID
cp .env.example .env
open -e .env

# 先单独测试能否读到歌曲信息（YT Music 里放一首歌）
.venv/bin/python chrome_reader.py

.venv/bin/python main.py
```

## 后台运行与管理

### 推荐：用 launchd（登录后自动启动）

```bash
scripts/launchd.sh install     # 安装并立即启动；以后每次登录自动启动，崩溃后自动拉起
scripts/launchd.sh status      # 查看状态（state = running 即在运行）
scripts/launchd.sh restart     # 改了代码或 .env 之后重启
scripts/launchd.sh log         # 实时查看日志（Ctrl+C 退出查看，不影响主程序）
scripts/launchd.sh uninstall   # 停止并移除（会先清除 Discord 上的状态）
```

- 日志写到项目目录下的 `presence.log`（超过 1 MB 自动轮转，最多保留 `presence.log.1`、`presence.log.2`）。启动阶段的报错（比如依赖没装）在 `presence.launchd.err`。
- 程序出错退出时 launchd 会每 30 秒重新拉起一次。如果是配置错误（比如两个 ID 都没填），日志里会反复出现同一条报错，改好 `.env` 后 `restart` 即可。
- 已经用下面的 `nohup` 方式在跑的话，先 `pkill -f "python.*main.py"` 停掉再 `install`，脚本会检查。

### 临时运行：nohup

关掉终端也会继续运行，但重启电脑后不会自动启动。

```bash
# 启动（后台）
LOG_FILE=presence.log nohup .venv/bin/python main.py > /dev/null 2>&1 &

# 停止（会先清除 Discord 上的状态再退出）
pkill -f "python.*main.py"

# 查看是否在运行（有输出 = 在运行；出现多行说明重复启动了，先停止再启动）
pgrep -fl "python.*main.py"
```

## 调试

```bash
# 1. 单独测试读取 Chrome：打印当前曲目，没在放歌时为 None
.venv/bin/python chrome_reader.py

# 2. 前台运行，日志直接打印到终端（先停止后台进程，避免两个同时运行）
pkill -f "python.*main.py"; .venv/bin/python main.py

# 3. 临时修改配置，不改 config.py
POLL_INTERVAL=1 SHOW_BUTTON=false .venv/bin/python main.py

# 4. 检查 Discord 客户端的本地 IPC 管道是否存在（没有输出 = Discord 没开）
ls "$TMPDIR"discord-ipc-*

# 5. 检查 AppleScript 能否控制 Chrome（应输出 Chrome 窗口数）
osascript -e 'tell application "Google Chrome" to count windows'

# 6. 查看当前生效的配置
.venv/bin/python -c "import config; print({k: v for k, v in vars(config).items() if k.isupper()})"
```

| 日志 / 现象 | 原因 |
| --- | --- |
| `Chrome 未允许 AppleScript 执行 JavaScript` | Chrome 菜单栏 显示 → 开发者 → 允许 Apple 事件中的 JavaScript |
| `没有控制 Chrome 的权限` | 系统设置 → 隐私与安全性 → 自动化，允许终端/VS Code 控制 Google Chrome |
| 一直 `等待 Discord 客户端启动…` | Discord 桌面版没开（网页版不行），可用上面第 4 条检查 |
| 有 `更新` 日志但 Discord 上看不到 | Discord 用户设置 → 活动隐私 没打开，或 Application ID 不对 |
| `AppleScript 无法识别 Chrome 的命令`（-2741） | Chrome 刚重启或更新过。持续 60 秒后程序会自动重启自己，一般无需处理 |
| `chrome_reader.py` 输出 `None` | 没有 music.youtube.com 标签页，或页面还没开始播放 |

## 配置

以下变量都可以写在 `.env` 里（`KEY=VALUE`，一行一个），也可以作为环境变量传入，两个 ID 至少要填一个，环境变量优先。

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `YT_MUSIC_CLIENT_ID` | 空 | YouTube Music 用的 Discord 应用 ID，留空 = 不显示音乐 |
| `YT_VIDEO_CLIENT_ID` | 空 | YouTube Video 用的 Discord 应用 ID，留空 = 不显示视频 |
| `CHROME_APP` | `Google Chrome` | 也可以是 `Google Chrome Beta` 等 |
| `READ_ERROR_GRACE` | `30` | 读取 Chrome 连续出错超过 N 秒才清除卡片；之前保持原状态，避免偶发超时导致闪烁 |
| `POLL_INTERVAL` | `2` | 轮询间隔（秒） |
| `SEEK_THRESHOLD` | `3` | 进度偏差超过 N 秒视为拖动，重新同步进度条 |
| `FALLBACK_IMAGE` | 空 | 封面不可用时的备用图（开发者后台 Art Assets 里上传的 key） |
| `LOG_FILE` | 空 | 日志文件路径；留空 = 输出到终端 |
| `SHOW_BUTTON` | `true` | 显示 “Listen on YouTube Music” / “Watch on YouTube” 按钮（自己看不到，别人能看到） |

## 已知限制

- 自己看不到按钮，这是 Discord 的行为。
- 封面 URL 超过 256 字符时 Discord 不接受，会改用 `FALLBACK_IMAGE`。
- 播放广告时保持原来的状态不变，广告结束后继续同步。
- 视频不显示当前时长和总时长；但 Discord 可能会自己显示一个从 0:00 开始的「已持续时间」，这是 Discord 客户端的行为，无法关闭。
- 音乐和视频是两张独立的卡片，可以同时显示。规则相同：播放中显示，**一暂停卡片就消失**，继续播放后重新出现。
- 视频只读取 `youtube.com/watch` 页面（忽略 Shorts、首页预览）；所有无痕窗口都跳过。
- Discord 对状态更新有频率限制（约 20 秒 5 次），频繁拖进度时更新可能会延迟。

