"""通过本地 Discord 客户端的 RPC（IPC 管道）设置 Rich Presence。

音乐和视频各用一个 Discord 应用、各一条连接（应用名决定 “Listening to / Watching <应用名>”），
所以两张卡片可以同时显示、互不影响。
"""

from __future__ import annotations

import socket
import time

from pypresence import ActivityType, Presence, StatusDisplayType
from pypresence.exceptions import PyPresenceException

from chrome_reader import Track

# Discord 对文本字段的限制：2~128 个字符；图片 URL 最长 256。
_MAX_TEXT = 128
_MAX_IMAGE_URL = 256

# Discord 没开时的重连退避：失败后等 2、4、8… 秒再试，最多 30 秒
_RETRY_MIN = 2.0
_RETRY_MAX = 30.0


def _text(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip()
    if len(s) < 2:
        s = s + " " * (2 - len(s))  # 太短会被 Discord 拒绝，用空格补齐
    if len(s) > _MAX_TEXT:
        s = s[: _MAX_TEXT - 1] + "…"
    return s


def _close_loop(rpc: Presence) -> None:
    loop = getattr(rpc, "loop", None)
    if loop is not None and not loop.is_closed():
        try:
            loop.close()
        except Exception:
            pass


class DiscordPresence:
    def __init__(self, client_id: str, fallback_image: str | None = None, show_button: bool = True):
        self.client_id = client_id
        self.fallback_image = fallback_image
        self.show_button = show_button
        self._rpc: Presence | None = None
        self._retry_delay = 0.0  # 0 = 上次没有失败，可以立即连接
        self._next_try = 0.0  # 在这个时间（time.monotonic）之前不再尝试连接

    @property
    def connected(self) -> bool:
        return self._rpc is not None

    def ensure(self) -> bool | None:
        """确保连着 Discord。

        返回 None = 连不上（Discord 没开）；True = 刚建立新连接；False = 已经连着。
        """
        if self._rpc:
            if self._alive():
                return False
            # Discord 被关掉或重启了：丢掉旧连接，下面立即重连
            self._drop()
        now = time.monotonic()
        if now < self._next_try:
            return None  # 退避中，暂不重试
        rpc = Presence(self.client_id)
        try:
            rpc.connect()
        except (PyPresenceException, ConnectionError, FileNotFoundError, OSError):
            # pypresence 连接失败时不会关闭它新建的事件循环，这里手动关掉，避免泄漏文件描述符
            _close_loop(rpc)
            self._retry_delay = min(max(self._retry_delay * 2, _RETRY_MIN), _RETRY_MAX)
            self._next_try = now + self._retry_delay
            return None
        self._rpc = rpc
        self._retry_delay = self._next_try = 0.0
        return True

    def _alive(self) -> bool:
        """不读走数据，只“偷看”一下 socket：对方关闭连接时会读到 EOF。"""
        try:
            fd = self._rpc.sock_writer.get_extra_info("socket").fileno()
            with socket.fromfd(fd, socket.AF_UNIX, socket.SOCK_STREAM) as s:
                return s.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) != b""
        except BlockingIOError:
            return True  # 没有数据可读 = 连接正常
        except (OSError, AttributeError, ValueError):
            return False

    def _drop(self) -> None:
        if self._rpc:
            try:
                self._rpc.close()
            except Exception:
                pass
            finally:
                _close_loop(self._rpc)  # close() 发送数据失败时不会关事件循环
        self._rpc = None

    def _call(self, method: str, **kwargs) -> bool:
        if not self._rpc:
            return False
        try:
            getattr(self._rpc, method)(**kwargs)
            return True
        except (PyPresenceException, ConnectionError, BrokenPipeError, OSError, RuntimeError):
            # 管道断开（比如 Discord 被关掉），下次循环会重连
            self._drop()
            return False

    def show(self, track: Track) -> bool:
        is_video = track.source == "video"
        image = track.artwork if track.artwork and len(track.artwork) <= _MAX_IMAGE_URL else self.fallback_image

        kwargs: dict = dict(
            activity_type=ActivityType.WATCHING if is_video else ActivityType.LISTENING,
            # 成员列表里显示 “Listening to / Watching <标题>” 而不是应用名
            status_display_type=StatusDisplayType.DETAILS,
            details=_text(track.title),
            state=_text(track.artist),
            large_image=image,
            large_text=_text(track.album) if track.album else None,
        )

        # 音乐给时间戳：Discord 会据此显示进度条并自动走动。
        # 视频不显示当前时长/总时长，所以不给时间戳。
        if not is_video and track.duration > 0:
            now_ms = int(time.time() * 1000)
            start = now_ms - int(track.position * 1000)
            kwargs["start"] = start
            kwargs["end"] = start + int(track.duration * 1000)

        if self.show_button and track.url.startswith("https://"):
            label = "Watch on YouTube" if is_video else "Listen on YouTube Music"
            kwargs["buttons"] = [{"label": label, "url": track.url}]

        return self._call("update", **kwargs)

    def clear(self) -> bool:
        return self._call("clear")

    def close(self) -> None:
        self.clear()
        self._drop()
