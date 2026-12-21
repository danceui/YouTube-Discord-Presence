"""主循环：定时读取 Chrome 里的 YT Music / YouTube，状态变化时同步到 Discord。

音乐和视频各一张卡片、各用一个 Discord 应用，同时显示、互不影响。
规则：播放中显示；暂停、关闭标签页、没在播放 → 卡片消失；广告期间保持不变。
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import signal
import sys
import time

import config
from chrome_reader import ChromeDictionaryError, ChromeReaderError, Track, read_now_playing
from discord_presence import DiscordPresence

log = logging.getLogger("yt-presence")

# 连续出现 -2741 超过这么多秒后自动重启本进程（Chrome 重启后旧进程可能一直无法恢复）
RESTART_AFTER = 60

_NAMES = {"music": "音乐", "video": "视频"}


class Syncer:
    """负责一个来源（music 或 video）的一张卡片。"""

    def __init__(self, source: str, presence: DiscordPresence):
        self.source = source
        self.name = _NAMES[source]
        self.presence = presence
        self.last: Track | None = None  # 当前显示在 Discord 上的内容，None = 没显示
        self.last_at = 0.0  # 上一次推送的时间
        self.waiting_logged = False
        self.in_ad = False

    def _expected_position(self, now: float) -> float:
        assert self.last is not None
        return self.last.position + (now - self.last_at)

    def needs_update(self, track: Track, now: float) -> str | None:
        """返回需要更新的原因；不需要更新时返回 None。"""
        if self.last is None:
            return "start"
        if track.key != self.last.key:
            return "changed"
        if self.source == "video":
            return None  # 视频不显示进度，不需要跟踪时长和拖动
        if abs(track.duration - self.last.duration) > 1:
            return "duration changed"  # 刚切歌时 duration 可能先是 NaN
        if abs(track.position - self._expected_position(now)) > config.SEEK_THRESHOLD:
            return "seek"
        return None

    def hide(self, reason: str) -> None:
        if self.last is not None:
            log.info("%s卡片消失（%s）", self.name, reason)
            self.presence.clear()
        self.last = None

    def sync(self, track: Track | None, now: float) -> None:
        # 广告：保持当前状态不变，等广告结束
        if track is not None and track.is_ad:
            if not self.in_ad:
                log.info("%s广告中，暂不更新", self.name)
                self.in_ad = True
            return
        self.in_ad = False

        if track is None:
            self.hide("没有在播放")
            return
        if track.paused:
            self.hide("已暂停")
            return

        conn = self.presence.ensure()
        if conn is None:
            if not self.waiting_logged:
                log.info("等待 Discord 客户端启动…")
                self.waiting_logged = True
            self.last = None
            return
        if conn:
            log.info("已连接 Discord（%s）", self.name)
            self.waiting_logged = False
            self.last = None  # 新连接后强制重新推送

        reason = self.needs_update(track, now)
        if reason is None:
            return
        if self.presence.show(track):
            log.info("更新%s（%s）：%s - %s", self.name, reason, track.title, track.artist)
            self.last, self.last_at = track, now


def _setup_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if config.LOG_FILE:
        handlers = [
            logging.handlers.RotatingFileHandler(
                config.LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
            )
        ]
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(message)s",
        datefmt="%m-%d %H:%M:%S" if config.LOG_FILE else "%H:%M:%S",
        handlers=handlers,
    )


def _restart() -> None:
    """用同样的参数重新启动本进程（PID 不变）。"""
    logging.shutdown()
    os.execv(sys.executable, [sys.executable, os.path.abspath(sys.argv[0]), *sys.argv[1:]])


def main() -> int:
    _setup_logging()

    if not config.YT_MUSIC_CLIENT_ID and not config.YT_VIDEO_CLIENT_ID:
        log.error("请先设置 YT_MUSIC_CLIENT_ID 和/或 YT_VIDEO_CLIENT_ID：cp .env.example .env 后填入（见 README）")
        return 1
    if sys.platform != "darwin":
        log.error("目前只支持 macOS（依赖 AppleScript 读取 Chrome）")
        return 1

    syncers: list[Syncer] = []
    if config.YT_MUSIC_CLIENT_ID:
        syncers.append(
            Syncer("music", DiscordPresence(config.YT_MUSIC_CLIENT_ID, config.FALLBACK_IMAGE, config.SHOW_BUTTON))
        )
    else:
        log.info("未设置 YT_MUSIC_CLIENT_ID，只显示 YouTube 视频")
    if config.YT_VIDEO_CLIENT_ID:
        syncers.append(
            Syncer("video", DiscordPresence(config.YT_VIDEO_CLIENT_ID, config.FALLBACK_IMAGE, config.SHOW_BUTTON))
        )
    else:
        log.info("未设置 YT_VIDEO_CLIENT_ID，只显示 YouTube Music")

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)

    log.info("启动，按 Ctrl+C 退出")
    last_error: str | None = None  # 同一个错误只记一次日志
    error_since: float | None = None  # 连续读取出错的起始时间（任意错误）
    dict_error_since: float | None = None  # 连续出现 -2741 的起始时间
    restart = False
    try:
        while True:
            now = time.time()
            try:
                playing = read_now_playing(
                    config.CHROME_APP,
                    include_music=bool(config.YT_MUSIC_CLIENT_ID),
                    include_youtube=bool(config.YT_VIDEO_CLIENT_ID),
                )
                if last_error is not None:
                    log.info("读取 Chrome 恢复正常")
                last_error, error_since, dict_error_since = None, None, None
            except ChromeReaderError as e:
                if str(e) != last_error:
                    log.warning("%s", e)
                    last_error = str(e)
                if isinstance(e, ChromeDictionaryError):
                    dict_error_since = dict_error_since or now
                    if now - dict_error_since >= RESTART_AFTER:
                        log.warning("持续 %d 秒无法控制 Chrome，自动重启本程序", RESTART_AFTER)
                        restart = True
                        break
                else:
                    dict_error_since = None
                error_since = error_since or now
                if now - error_since < config.READ_ERROR_GRACE:
                    # 偶发出错（如 osascript 超时）：保持卡片原样，下一轮再试
                    time.sleep(config.POLL_INTERVAL)
                    continue
                playing = {}  # 持续出错：当作没在播放，清除卡片
            for s in syncers:
                s.sync(playing.get(s.source), now)
            time.sleep(config.POLL_INTERVAL)
    except KeyboardInterrupt:
        log.info("退出，清除状态")
    except Exception:
        log.exception("意外错误，程序退出")
        raise
    finally:
        for s in syncers:
            s.presence.close()
    if restart:
        _restart()
    return 0


if __name__ == "__main__":
    sys.exit(main())
