"""配置项。

优先级：环境变量 > 项目目录下的 .env 文件 > 下面的默认值。
个人的 Application ID 放在 .env 里（已被 .gitignore 忽略，不会上传），格式参考 .env.example。
"""

import os
from pathlib import Path


def _load_env_file(path: Path) -> None:
    """读取简单的 KEY=VALUE 文件；已存在的环境变量不会被覆盖。"""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_env_file(Path(__file__).resolve().parent / ".env")

# 在 https://discord.com/developers/applications 新建应用，复制 Application ID。
# 应用名就是 Discord 里显示的 “Listening to <应用名>”，建议起名 “YouTube Music”。
# 留空则不读取 YouTube Music（此时 YT_VIDEO_CLIENT_ID 必须填）。
YT_MUSIC_CLIENT_ID = os.getenv("YT_MUSIC_CLIENT_ID", "")

# 第二个 Discord 应用，用于 YouTube 视频（显示为 “Watching <应用名>”），建议起名 “YouTube”。
# 留空则不读取 YouTube 视频，只显示 YouTube Music。
YT_VIDEO_CLIENT_ID = os.getenv("YT_VIDEO_CLIENT_ID", "")

# 读取的浏览器（AppleScript 里的应用名），也可以是 "Google Chrome Beta" 等。
# 不叫 BROWSER：那是 Python webbrowser 模块和很多命令行工具共用的标准环境变量，容易被误读。
CHROME_APP = os.getenv("CHROME_APP", "Google Chrome")

# 读取 Chrome 连续出错超过多少秒才清除 Discord 卡片；在此之前保持原状态，避免偶发超时导致卡片闪烁
READ_ERROR_GRACE = float(os.getenv("READ_ERROR_GRACE", "30"))

# 轮询间隔（秒）
POLL_INTERVAL = float(os.getenv("POLL_INTERVAL", "2"))

# 拖动进度超过多少秒视为 seek，需要重新同步进度条
SEEK_THRESHOLD = float(os.getenv("SEEK_THRESHOLD", "3"))

# 封面 URL 不可用时的备用图：可以是你在开发者后台 Rich Presence → Art Assets 上传的图片 key，留空则不显示
FALLBACK_IMAGE = os.getenv("FALLBACK_IMAGE", "") or None

# 是否显示 “Listen on YouTube Music” / “Watch on YouTube” 按钮（只有别人能看到，自己看不到）
SHOW_BUTTON = os.getenv("SHOW_BUTTON", "true").lower() in ("1", "true", "yes")

# 日志文件：留空 = 输出到终端；设置后写入该文件，超过 1 MB 自动轮转（保留 2 个旧文件）
LOG_FILE = os.getenv("LOG_FILE", "")
