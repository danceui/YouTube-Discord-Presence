"""从 Chrome 中的 YouTube Music / YouTube 标签页读取当前播放信息（仅 macOS）。

原理：用 AppleScript 让 Chrome 在匹配的标签页里执行一段 JS，
读取 navigator.mediaSession.metadata（标题/歌手或频道/专辑/封面）和 <video> 元素
（进度/时长/是否暂停），以 JSON 返回。

- 跳过无痕窗口
- YouTube 只匹配 /watch 页面（Shorts、首页预览等不读取）
- 正在播放广告的标签页会被标记为 is_ad

前提：Chrome 菜单「显示 → 开发者 → 允许 Apple 事件中的 JavaScript」需要打开。
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass

MUSIC_PREFIX = "https://music.youtube.com"
VIDEO_PREFIX = "https://www.youtube.com/watch"

# 在页面里执行的 JS。只用单引号，方便嵌进 AppleScript 字符串。
_PAGE_JS = r"""
(() => {
  const source = location.hostname === 'music.youtube.com' ? 'music' : 'video';
  const m = navigator.mediaSession && navigator.mediaSession.metadata;
  const v = document.querySelector('#movie_player video') || document.querySelector('video');
  if (!v) return 'null';
  const isAd = !!document.querySelector('.html5-video-player.ad-showing, .ad-showing');
  if (isAd) return JSON.stringify({source: source, is_ad: true});
  if (!m || !m.title) return 'null';
  const art = Array.from(m.artwork || [])
    .sort((a, b) => (parseInt(b.sizes) || 0) - (parseInt(a.sizes) || 0))[0];
  const link = document.querySelector('ytmusic-player-bar a.ytp-title-link, a.ytp-title-link');
  return JSON.stringify({
    source: source,
    is_ad: false,
    title: m.title,
    artist: m.artist || '',
    album: m.album || '',
    artwork: art ? art.src : null,
    position: v.currentTime,
    duration: v.duration,
    paused: v.paused,
    url: (link && link.href) || location.href,
  });
})()
"""


@dataclass(frozen=True)
class Track:
    source: str  # "music" = YouTube Music，"video" = YouTube 视频
    title: str
    artist: str  # 视频时为频道名
    album: str
    artwork: str | None
    position: float  # 秒
    duration: float  # 秒，未知或直播时为 0
    paused: bool
    url: str
    is_ad: bool = False

    @property
    def key(self) -> tuple[str, str, str, str]:
        """用来判断是否切换了歌曲/视频。"""
        return (self.source, self.title, self.artist, self.album)


class ChromeReaderError(RuntimeError):
    pass


class ChromeDictionaryError(ChromeReaderError):
    """AppleScript 加载不到 Chrome 的脚本词典（-2741）。

    常见于 Chrome 重启/更新之后：长时间运行的进程可能一直无法恢复，重启本程序即可。
    """


def _build_applescript(browser: str, include_music: bool, include_youtube: bool) -> str:
    js = _PAGE_JS.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    prefixes = [p for p, on in ((MUSIC_PREFIX, include_music), (VIDEO_PREFIX, include_youtube)) if on]
    url_test = " or ".join(f'u starts with "{p}"' for p in prefixes) or "false"
    return f'''
if application "{browser}" is not running then return ""
set output to ""
tell application "{browser}"
    repeat with w in windows
        if mode of w is not "incognito" then
            repeat with t in tabs of w
                set u to URL of t
                if {url_test} then
                    set output to output & (execute t javascript "{js}") & linefeed
                end if
            end repeat
        end if
    end repeat
end tell
return output
'''


def _parse(raw: dict) -> Track:
    duration = raw.get("duration")
    return Track(
        source=raw.get("source") or "music",
        title=raw.get("title") or "",
        artist=raw.get("artist") or "",
        album=raw.get("album") or "",
        artwork=raw.get("artwork"),
        position=float(raw.get("position") or 0),
        # NaN/Infinity（加载中、直播）在 JSON 中会变成 null
        duration=float(duration) if isinstance(duration, (int, float)) else 0.0,
        paused=bool(raw.get("paused")),
        url=raw.get("url") or MUSIC_PREFIX,
        is_ad=bool(raw.get("is_ad")),
    )


def _pick(tracks: list[Track]) -> Track | None:
    """同一来源有多个标签页时选一个：非广告且正在播放的优先。

    只有广告标签页时返回那个广告（调用方据此保持原状态不变）。
    """
    real = [t for t in tracks if not t.is_ad]
    if real:
        return min(real, key=lambda t: t.paused)
    return tracks[0] if tracks else None


def read_now_playing(
    browser: str = "Google Chrome",
    include_youtube: bool = False,
    timeout: float = 5.0,
    include_music: bool = True,
) -> dict[str, Track | None]:
    """按来源返回当前播放内容：{"music": Track|None, "video": Track|None}。

    没有匹配的标签页或没在播放时，对应的值为 None。
    """
    try:
        proc = subprocess.run(
            ["osascript", "-"],
            input=_build_applescript(browser, include_music, include_youtube),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        raise ChromeReaderError("osascript 超时") from e

    if proc.returncode != 0:
        err = proc.stderr.strip()
        if "JavaScript" in err and ("Apple" in err or "turned off" in err or "关闭" in err):
            raise ChromeReaderError(
                "Chrome 未允许 AppleScript 执行 JavaScript。请在 Chrome 菜单中打开："
                "显示 → 开发者 → 允许 Apple 事件中的 JavaScript"
            )
        if "-1743" in err or "Not authorized" in err:
            raise ChromeReaderError(
                "没有控制 Chrome 的权限。请在 系统设置 → 隐私与安全性 → 自动化 中，"
                "允许你的终端/IDE 控制 Google Chrome"
            )
        if "-2741" in err:
            raise ChromeDictionaryError(f"AppleScript 无法识别 Chrome 的命令（Chrome 可能刚重启或更新）：{err}")
        raise ChromeReaderError(err or f"osascript 退出码 {proc.returncode}")

    tracks: list[Track] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line or line in ("null", "missing value"):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            tracks.append(_parse(data))

    return {src: _pick([t for t in tracks if t.source == src]) for src in ("music", "video")}


if __name__ == "__main__":
    # 单独运行可用来调试：python chrome_reader.py
    for src, track in read_now_playing(include_youtube=True).items():
        print(f"{src}: {track}")
