#!/bin/bash
# 用 launchd 管理后台运行：登录后自动启动、崩溃后自动拉起。
#
# 用法：scripts/launchd.sh install | uninstall | start | stop | restart | status | log
set -euo pipefail

LABEL="local.yt-discord-presence"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="$PROJECT_DIR/.venv/bin/python"
LOG_FILE="$PROJECT_DIR/presence.log"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

xml_escape() {
  local s="$1"
  s="${s//&/&amp;}"; s="${s//</&lt;}"; s="${s//>/&gt;}"
  printf '%s' "$s"
}

is_loaded() { launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; }

write_plist() {
  mkdir -p "$(dirname "$PLIST")"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(xml_escape "$PYTHON")</string>
    <string>$(xml_escape "$PROJECT_DIR/main.py")</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$(xml_escape "$PROJECT_DIR")</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>LOG_FILE</key>
    <string>$(xml_escape "$LOG_FILE")</string>
    <key>PYTHONUNBUFFERED</key>
    <string>1</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <!-- 正常退出（exit 0）不拉起；崩溃或出错退出才拉起 -->
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <!-- 两次拉起之间至少间隔 30 秒，避免配置错误时疯狂重启 -->
  <key>ThrottleInterval</key>
  <integer>30</integer>
  <!-- 正常运行时日志写在 LOG_FILE；这里只接住启动阶段的报错（如 import 失败） -->
  <key>StandardErrorPath</key>
  <string>$(xml_escape "$PROJECT_DIR/presence.launchd.err")</string>
  <key>ProcessType</key>
  <string>Background</string>
</dict>
</plist>
EOF
  plutil -lint "$PLIST" >/dev/null
}

cmd="${1:-}"
case "$cmd" in
  install)
    if [[ ! -x "$PYTHON" ]]; then
      echo "找不到 $PYTHON，请先按 README 创建 .venv 并安装依赖" >&2
      exit 1
    fi
    if ! is_loaded && pgrep -f "python.*main.py" >/dev/null; then
      echo "检测到有不归 launchd 管理的 main.py 在运行，请先停止它（避免出现两个进程）：" >&2
      pgrep -fl "python.*main.py" >&2
      exit 1
    fi
    is_loaded && launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    write_plist
    launchctl bootstrap "$DOMAIN" "$PLIST"
    echo "已安装并启动：$PLIST"
    echo "日志：$LOG_FILE"
    ;;
  uninstall)
    if is_loaded; then launchctl bootout "$DOMAIN/$LABEL"; fi
    rm -f "$PLIST"
    echo "已停止并移除 $LABEL"
    ;;
  start)
    is_loaded || { echo "未安装，先运行：$0 install" >&2; exit 1; }
    launchctl kickstart "$DOMAIN/$LABEL"
    echo "已启动"
    ;;
  stop)
    # 发 SIGTERM：程序清除 Discord 状态后以 0 退出，launchd 不会拉起（直到下次登录或 start）
    is_loaded || { echo "未安装" >&2; exit 1; }
    launchctl kill SIGTERM "$DOMAIN/$LABEL" 2>/dev/null || true
    echo "已停止（下次登录或运行 $0 start 时再启动）"
    ;;
  restart)
    is_loaded || { echo "未安装，先运行：$0 install" >&2; exit 1; }
    launchctl kickstart -k "$DOMAIN/$LABEL"
    echo "已重启"
    ;;
  status)
    if is_loaded; then
      launchctl print "$DOMAIN/$LABEL" | grep -E "^$(printf '\t')(state|pid|last exit code|runs) =" || true
    else
      echo "未安装"
    fi
    ;;
  log)
    exec tail -f "$LOG_FILE"
    ;;
  *)
    echo "用法：$0 install | uninstall | start | stop | restart | status | log" >&2
    exit 1
    ;;
esac
