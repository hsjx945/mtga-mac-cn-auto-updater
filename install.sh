#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_SUPPORT="$HOME/Library/Application Support"
ROOT="$APP_SUPPORT/MTGA_CN_AutoUpdater"
PLIST_PATH="$HOME/Library/LaunchAgents/com.mtga.cn-autoupdater.plist"
OLD_PLIST="$HOME/Library/LaunchAgents/com.tiny.mtga-cn-watch.plist"
OLD_ROOT="$APP_SUPPORT/MTGA_CN_updater"

SKIP_INITIAL_UPDATE=0
for arg in "$@"; do
  if [[ "$arg" == "--skip-initial-update" ]]; then
    SKIP_INITIAL_UPDATE=1
  fi
done

echo "=========================================="
echo "  万智牌：竞技场 (MTGA) macOS 一键汉化安装"
echo "=========================================="

find_python() {
  local candidates=(
    "/opt/homebrew/opt/python@3.14/bin/python3.14"
    "/opt/homebrew/bin/python3"
    "/usr/local/bin/python3"
    "/Library/Frameworks/Python.framework/Versions/Current/bin/python3"
    "$(command -v python3 2>/dev/null || true)"
  )
  for py in "${candidates[@]}"; do
    if [[ -n "$py" && -x "$py" ]]; then
      if "$py" -c 'import sys, venv; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
        echo "$py"
        return 0
      fi
    fi
  done
  return 1
}

PYTHON_BIN="$(find_python || true)"
if [[ -z "$PYTHON_BIN" ]]; then
  echo "未检测到 Python 3.10+。"
  if command -v brew >/dev/null 2>&1; then
    echo "正在通过 Homebrew 安装 Python..."
    brew install python
    PYTHON_BIN="$(find_python || true)"
  fi
fi

if [[ -z "$PYTHON_BIN" ]]; then
  osascript -e 'display dialog "未检测到 Python 3.10 或更高版本。\n\n请先安装 Python（例如运行 brew install python 或从 python.org 下载安装），然后再双击本安装脚本。" buttons {"好"} default button "好" with icon caution with title "万智牌汉化"' >/dev/null 2>&1 || true
  exit 1
fi

echo "[1/6] 使用 Python: $PYTHON_BIN"
mkdir -p "$ROOT/src" "$ROOT/font_donor" "$ROOT/backups" "$ROOT/cache"

echo "[2/6] 部署汉化程序与中文字体母本..."
cp "$SCRIPT_DIR/src/mtga_auto_cn.py" "$ROOT/mtga_auto_cn.py"
cp "$SCRIPT_DIR/src/progress_ui.m" "$ROOT/src/progress_ui.m"
if [[ -f "$SCRIPT_DIR/使用说明（先看这个）.txt" ]]; then
  cp "$SCRIPT_DIR/使用说明（先看这个）.txt" "$ROOT/使用说明.txt"
fi
chmod +x "$ROOT/mtga_auto_cn.py"

if [[ -f "$SCRIPT_DIR/assets/font_donor.tar.xz" ]]; then
  rm -rf "$ROOT/font_donor"
  mkdir -p "$ROOT/font_donor"
  tar -xJf "$SCRIPT_DIR/assets/font_donor.tar.xz" -C "$ROOT/font_donor"
else
  echo "错误：缺少 assets/font_donor.tar.xz"
  exit 1
fi

echo "[3/6] 配置独立 Python 虚拟环境并安装依赖 (UnityPy / lz4)..."
if [[ ! -x "$ROOT/venv/bin/python" ]]; then
  "$PYTHON_BIN" -m venv "$ROOT/venv"
fi
if ! "$ROOT/venv/bin/python" -c "import UnityPy, lz4.block" >/dev/null 2>&1; then
  "$ROOT/venv/bin/pip" install --upgrade pip >/dev/null
  "$ROOT/venv/bin/pip" install UnityPy lz4
fi

echo "[4/6] 编译原生 macOS 进度窗口 (progress_ui)..."
if command -v clang >/dev/null 2>&1; then
  if ! clang -O2 -fobjc-arc -framework Cocoa -framework Foundation -o "$ROOT/progress_ui" "$ROOT/src/progress_ui.m" 2>/dev/null; then
    echo "提示：未能编译原生进度窗口，将使用系统通知替代进度显示。"
  fi
fi

echo "[5/6] 清理旧版监听并安装新的后台自动更新服务..."
if [[ -f "$OLD_PLIST" ]]; then
  launchctl bootout "gui/$(id -u)" "$OLD_PLIST" >/dev/null 2>&1 || true
  rm -f "$OLD_PLIST"
fi
pkill -f "MTGA_CN_updater/mtga_cn.py" >/dev/null 2>&1 || true
if [[ -d "$OLD_ROOT" ]]; then
  rm -rf "$OLD_ROOT"
fi

cat > "$ROOT/手动检查更新汉化.command" <<'CMD'
#!/usr/bin/env bash
"$HOME/Library/Application Support/MTGA_CN_AutoUpdater/venv/bin/python" \
  "$HOME/Library/Application Support/MTGA_CN_AutoUpdater/mtga_auto_cn.py" check-and-prompt --relaunch
CMD
chmod +x "$ROOT/手动检查更新汉化.command"

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST_PATH" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.mtga.cn-autoupdater</string>
  <key>ProgramArguments</key>
  <array>
    <string>$ROOT/venv/bin/python</string>
    <string>$ROOT/mtga_auto_cn.py</string>
    <string>watch</string>
  </array>
  <key>KeepAlive</key>
  <true/>
  <key>RunAtLoad</key>
  <true/>
  <key>ProcessType</key>
  <string>Interactive</string>
  <key>ThrottleInterval</key>
  <integer>10</integer>
  <key>StandardOutPath</key>
  <string>$ROOT/launchd.log</string>
  <key>StandardErrorPath</key>
  <string>$ROOT/launchd.log</string>
</dict>
</plist>
PLIST

launchctl bootout "gui/$(id -u)" "$PLIST_PATH" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$(id -u)" "$PLIST_PATH"

if [[ "$SKIP_INITIAL_UPDATE" -eq 0 ]]; then
  echo "[6/6] 正在自动搜索游戏目录并执行一键汉化..."
  "$ROOT/venv/bin/python" "$ROOT/mtga_auto_cn.py" auto-update --relaunch
else
  echo "[6/6] 已跳过首次汉化执行（--skip-initial-update）。"
fi

echo ""
echo "安装完成！现在你可以放心删除当前下载的文件夹。"
echo "以后每次打开《万智牌竞技场》都会静默检查更新，有新版汉化时会自动弹窗并一键完成更新。"
