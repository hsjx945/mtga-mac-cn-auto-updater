#!/usr/bin/env bash
set -euo pipefail

ROOT="$HOME/Library/Application Support/MTGA_CN_AutoUpdater"
PLIST_PATH="$HOME/Library/LaunchAgents/com.mtga.cn-autoupdater.plist"
HELPER_PLIST_PATH="$HOME/Library/LaunchAgents/com.mtga.cn-helper.plist"

echo "正在停止后台自动更新与菜单栏助手服务..."
if [[ -f "$HELPER_PLIST_PATH" ]]; then
  launchctl bootout "gui/$(id -u)" "$HELPER_PLIST_PATH" >/dev/null 2>&1 || true
  rm -f "$HELPER_PLIST_PATH"
fi
if [[ -f "$PLIST_PATH" ]]; then
  launchctl bootout "gui/$(id -u)" "$PLIST_PATH" >/dev/null 2>&1 || true
  rm -f "$PLIST_PATH"
fi
pkill -f "MTGA_CN_AutoUpdater/mtga_helper_ui" >/dev/null 2>&1 || true
pkill -f "MTGA_CN_AutoUpdater/mtga_assistant.py" >/dev/null 2>&1 || true
pkill -f "MTGA_CN_AutoUpdater/mtga_auto_cn.py" >/dev/null 2>&1 || true

if [[ -x "$ROOT/venv/bin/python" && -f "$ROOT/mtga_auto_cn.py" && -d "$ROOT/backups" ]]; then
  ANS="$(osascript -e 'button returned of (display dialog "是否顺便把《万智牌竞技场》还原为官方原版文件？" buttons {"仅卸载更新器", "还原官方原版并卸载"} default button "还原官方原版并卸载" with title "卸载万智牌汉化")' 2>/dev/null || echo "仅卸载更新器")"
  if [[ "$ANS" == "还原官方原版并卸载" ]]; then
    "$ROOT/venv/bin/python" "$ROOT/mtga_auto_cn.py" rollback || true
  fi
fi

rm -rf "$ROOT"
echo "卸载完成。"
osascript -e 'display dialog "《万智牌竞技场》自动汉化更新器与菜单栏助手已卸载完成。" buttons {"好"} default button "好" with title "万智牌汉化"' >/dev/null 2>&1 || true
