#!/usr/bin/env python3
"""MTGA macOS 简体中文一键汉化与自动更新器。

核心原理：
1. 自动识别本机 Steam / Epic / 自定义目录中的 MTGA.app。
2. 对接 Windows 汉化自动更新接口 (https://package.lenitatis.com/version.json)，
   每次游戏启动时静默检查本地游戏版本/完整性与远端汉化版本；无更新时完全静默。
3. 有更新时仅弹窗一次；确认后全程带原生进度条自动完成：
   - 自动退出游戏 -> 下载并校验远端汉化包 -> 备份当前官方文件
   - 将最新简体中文注入当前版本 Raw_ClientLocalization 与 Raw_CardDatabase
   - 用 UnityPy 将归档的中文字体母本移植至当前版本的 3 个官方字体包，并修正 UnityFS CRC
   - 同步更新 Data/resources.assets 中的 LocLibraryData 文本与字体阴影材质
   - 重新 ad-hoc 签名 MTGA.app 并自动重启游戏
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import warnings
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

warnings.filterwarnings("ignore", category=Warning, module="UnityPy")

HOME = Path.home()
ROOT = HOME / "Library/Application Support/MTGA_CN_AutoUpdater"
VENV_PY = ROOT / "venv/bin/python"
PROGRESS_UI = ROOT / "progress_ui"
DONOR_DIR = ROOT / "font_donor"
BACKUPS_DIR = ROOT / "backups"
CACHE_DIR = ROOT / "cache"
STATE_FILE = ROOT / "state.json"
CONFIG_FILE = ROOT / "config.json"
MEMO_FILE = ROOT / "memo.json"
LOG_FILE = ROOT / "updater.log"
LOCK_FILE = ROOT / "update.lock"

SYNTH_LOC_ID_BASE = 900_000_000

DEFAULT_CONFIG: dict[str, object] = {
    "show_card_meta": True,
    "show_card_memo": False,
    "draft_overlay_enabled": True,
    "draft_advanced_rating": True,
    "draft_always_premier": True,
    "draft_user_skill_level": "all",
    "draft_min_games": 200,
    "check_disconnection": True,
}

RARITY_CN: dict[int, str] = {
    0: "特殊",
    1: "基本地",
    2: "普通(C)",
    3: "非凡(U)",
    4: "稀有(R)",
    5: "秘稀(M)",
}

RARITY_SHORT_CN: dict[int, str] = {
    0: "特殊",
    1: "基本地",
    2: "普通",
    3: "非凡",
    4: "稀有",
    5: "秘稀",
}

REMOTE_VERSION_URL = "https://package.lenitatis.com/version.json"
STEAM_APP_ID = "2141910"
FALLBACK_UNITY_VERSION = "6000.3.14f1"

KANA_RE = re.compile(r"[\u3040-\u30ff]")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
TAG_RE = re.compile(r"<[^>]+>")
ENUS_CJK_LIMIT = 30

FONT_BUNDLE_KEYS = {
    "field_font": "Bucket_Card.FieldFont_0_",
    "material_settings": "Bucket_Card.FontMaterialSettings_0_",
    "fonts": "Fonts_",
}

TMP_DEP_MARKERS = ("Fonts_", "FieldFont_0_", "FontMaterialSettings_0_", "Shader_TMP_SDF_")

BLEED_ZERO_FLOATS = {
    "_GlowInner",
    "_GlowOuter",
    "_GlowOffset",
    "_GlowPower",
    "_UnderlayDilate",
    "_UnderlayOffsetX",
    "_UnderlayOffsetY",
    "_UnderlaySoftness",
    "_OutlineWidth",
}


@dataclass
class GameInstall:
    game_dir: Path
    app_path: Path
    downloads_dir: Path
    data_dir: Path
    launcher: str  # "steam" or "epic" or "standalone"

    @property
    def raw_dir(self) -> Path:
        return self.downloads_dir / "Raw"

    @property
    def bundle_dir(self) -> Path:
        return self.downloads_dir / "AssetBundle"

    @property
    def plist_path(self) -> Path:
        return self.app_path / "Contents/Info.plist"


def log(msg: str) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    print(msg, flush=True)


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_state(state: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def load_config() -> dict[str, object]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.is_file():
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in cfg:
                        cfg[k] = v
        except (OSError, json.JSONDecodeError):
            pass
    return cfg


def save_config(cfg: dict[str, object]) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    merged = dict(DEFAULT_CONFIG)
    for k, v in cfg.items():
        if k in merged:
            merged[k] = v
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CONFIG_FILE)


def load_memo_map(memo_path: Path = MEMO_FILE) -> dict[str, str]:
    if not memo_path.is_file():
        return {}
    try:
        raw = json.loads(memo_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, str] = {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                name = str(item.get("name", "")).strip()
                memo = str(item.get("memo", "")).strip()
                if name and memo:
                    out[name.lower()] = memo
    elif isinstance(raw, dict):
        for k, v in raw.items():
            name = str(k).strip()
            memo = str(v).strip()
            if name and memo:
                out[name.lower()] = memo
    return out


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().upper()


def notify(text: str, title: str = "万智牌汉化") -> None:
    subprocess.run(
        ["osascript", "-e", f"display notification {json.dumps(text, ensure_ascii=False)} with title {json.dumps(title, ensure_ascii=False)}"],
        check=False,
        capture_output=True,
    )


class ProgressReporter:
    """Streams live progress to native Cocoa progress_ui, with osascript/stdout fallback."""

    def __init__(self, use_ui: bool = True) -> None:
        self.proc: subprocess.Popen[bytes] | None = None
        if use_ui and PROGRESS_UI.exists() and os.access(PROGRESS_UI, os.X_OK):
            try:
                self.proc = subprocess.Popen(
                    [str(PROGRESS_UI)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                self.proc = None

    def _send(self, payload: dict) -> None:
        if self.proc and self.proc.stdin and self.proc.poll() is None:
            try:
                line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
            except OSError:
                pass

    def update(self, percent: float, title: str, detail: str = "", indeterminate: bool = False) -> None:
        log(f"[{percent:5.1f}%] {title}" + (f" - {detail}" if detail else ""))
        self._send(
            {
                "percent": float(percent),
                "title": title,
                "detail": detail,
                "indeterminate": indeterminate,
                "done": False,
                "error": False,
            }
        )

    def finish(self, title: str, detail: str = "") -> None:
        log(f"[100.0%] {title}" + (f" - {detail}" if detail else ""))
        self._send(
            {
                "percent": 100.0,
                "title": title,
                "detail": detail,
                "indeterminate": False,
                "done": True,
                "error": False,
            }
        )
        if self.proc:
            if self.proc.stdin:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.terminate()

    def fail(self, title: str, detail: str) -> None:
        log(f"[ERROR] {title}: {detail}")
        if self.proc and self.proc.poll() is None:
            self._send(
                {
                    "percent": 0.0,
                    "title": title,
                    "detail": detail,
                    "indeterminate": False,
                    "done": False,
                    "error": True,
                }
            )
            if self.proc.stdin:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
        else:
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    f'display dialog {json.dumps(title + "\n\n" + detail, ensure_ascii=False)} buttons {{"好"}} default button "好" with icon caution with title "万智牌汉化"',
                ],
                check=False,
            )


# ---------------------------------------------------------------------------
# Game discovery & process management
# ---------------------------------------------------------------------------


def _build_game_install(game_dir: Path) -> GameInstall | None:
    app_path = game_dir / "MTGA.app"
    if not (app_path / "Contents/Info.plist").is_file():
        return None
    data_dir = app_path / "Contents/Resources/Data"
    if not data_dir.is_dir():
        return None
    steam_dl = game_dir / "MTGA_Data/Downloads"
    epic_dl = HOME / "Library/Application Support/com.wizards.mtga/Downloads"
    if steam_dl.is_dir():
        return GameInstall(game_dir, app_path, steam_dl, data_dir, "steam")
    if epic_dl.is_dir():
        return GameInstall(game_dir, app_path, epic_dl, data_dir, "epic")
    # Freshly installed Steam game before Downloads created? Still check Steam parent
    if "steamapps" in game_dir.parts:
        return GameInstall(game_dir, app_path, steam_dl, data_dir, "steam")
    return GameInstall(game_dir, app_path, epic_dl, data_dir, "epic")


def detect_game_installations() -> list[GameInstall]:
    candidates: list[Path] = []
    state = load_state()
    if state.get("game_dir"):
        candidates.append(Path(state["game_dir"]))

    # 1. Steam default + custom libraryfolders.vdf
    steam_root = HOME / "Library/Application Support/Steam"
    steam_libs = [steam_root]
    vdf = steam_root / "steamapps/libraryfolders.vdf"
    if vdf.is_file():
        for m in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace")):
            steam_libs.append(Path(m.replace("\\\\", "\\")))
    for lib in steam_libs:
        candidates.append(lib / "steamapps/common/MTGA")

    # 2. Epic Games / standard paths
    candidates.extend(
        [
            Path("/Users/Shared/Epic Games/MagicTheGathering"),
            Path("/Applications/MTGA"),
            HOME / "Applications/MTGA",
        ]
    )

    # 3. Spotlight fallback
    try:
        out = subprocess.check_output(
            ["mdfind", "kMDItemFSName == 'MTGA.app'"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        for line in out.splitlines():
            p = Path(line.strip())
            s = str(p)
            if any(skip in s for skip in ("/.Trash/", "/Downloads/", "/MTGA_CN_", "/backups/", "/pre_repair", "/work/")):
                continue
            if p.name == "MTGA.app":
                candidates.append(p.parent)
    except (OSError, subprocess.SubprocessError):
        pass

    found: list[GameInstall] = []
    seen: set[Path] = set()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        gi = _build_game_install(resolved)
        if gi is not None:
            found.append(gi)
    return found


def resolve_game(game_dir_arg: str | None = None, interactive: bool = True) -> GameInstall:
    if game_dir_arg:
        gi = _build_game_install(Path(game_dir_arg).expanduser().resolve())
        if gi is None:
            raise SystemExit(f"指定目录中未找到有效的 MTGA.app：{game_dir_arg}")
        return gi
    found = detect_game_installations()
    if len(found) == 1:
        return found[0]
    if not found:
        if not interactive:
            raise SystemExit("未自动检测到《万智牌竞技场》安装目录。")
        res = subprocess.run(
            ["osascript", "-e", 'POSIX path of (choose folder with prompt "未自动找到《万智牌竞技场》，请选择 MTGA 游戏文件夹")'],
            text=True,
            capture_output=True,
        )
        chosen = (res.stdout or "").strip()
        if not chosen:
            raise SystemExit("未选择游戏目录")
        p = Path(chosen)
        if p.name == "MTGA.app":
            p = p.parent
        gi = _build_game_install(p)
        if gi is None:
            raise SystemExit(f"所选文件夹中没有 MTGA.app：{chosen}")
        return gi
    # Multiple found: prefer the one recorded in state or Steam
    state_dir = load_state().get("game_dir")
    for gi in found:
        if state_dir and str(gi.game_dir) == state_dir:
            return gi
    if not interactive:
        return found[0]
    names = [str(gi.game_dir) for gi in found]
    script = (
        "set choice to choose from list "
        + json.dumps(names, ensure_ascii=False)
        + ' with prompt "检测到多个《万智牌竞技场》目录，请选择一个" with title "万智牌汉化"\n'
        'if choice is false then return ""\nreturn item 1 of choice\n'
    )
    chosen = subprocess.check_output(["osascript", "-e", script], text=True).strip()
    if not chosen:
        raise SystemExit("未选择游戏目录")
    gi = _build_game_install(Path(chosen))
    assert gi is not None
    return gi


def game_version(gi: GameInstall) -> str:
    return subprocess.check_output(
        ["defaults", "read", str(gi.plist_path), "CFBundleShortVersionString"],
        text=True,
    ).strip()


def mtga_pids() -> set[int]:
    out = subprocess.run(
        ["pgrep", "-f", "MTGA.app/Contents/MacOS/MTGA"],
        text=True,
        capture_output=True,
    )
    return {int(tok) for tok in (out.stdout or "").split() if tok.isdigit()}


def stop_game() -> None:
    if not mtga_pids():
        return
    subprocess.run(
        ["osascript", "-e", 'tell application "MTGA" to quit'],
        check=False,
        capture_output=True,
    )
    for _ in range(25):
        if not mtga_pids():
            return
        time.sleep(0.3)
    for pid in mtga_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    for _ in range(15):
        if not mtga_pids():
            return
        time.sleep(0.3)
    for pid in mtga_pids():
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    time.sleep(0.5)


def launch_game(gi: GameInstall) -> None:
    if gi.launcher == "steam":
        subprocess.run(["open", f"steam://rungameid/{STEAM_APP_ID}"], check=False)
    else:
        subprocess.run(["open", str(gi.app_path)], check=False)


def codesign_app(gi: GameInstall) -> None:
    subprocess.check_call(
        ["codesign", "--force", "--sign", "-", "--timestamp=none", str(gi.app_path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.check_call(
        ["codesign", "--verify", "--strict", str(gi.app_path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def set_game_language_japanese() -> None:
    """Set MTGA client language preference to ja-JP (where Simplified Chinese lives)."""
    subprocess.run(
        ["defaults", "write", "com.wizards.mtga", "ClientLanguage", "-string", "ja-JP"],
        check=False,
        capture_output=True,
    )
    subprocess.run(
        ["defaults", "write", "com.wizards.mtga", "HasDoneInitalLanguageSelect", "-int", "1"],
        check=False,
        capture_output=True,
    )
    log("已自动将游戏语言配置切换为日语栏（简体中文）")


# ---------------------------------------------------------------------------
# Manifest & SQLite inspection / injection
# ---------------------------------------------------------------------------


def latest_manifests(downloads_dir: Path) -> list[Path]:
    """Return ONLY the newest main Manifest_*.mtga and newest Manifest_Localization_*.mtga by mtime."""
    loc_manifests = sorted(
        downloads_dir.glob("Manifest_Localization_*.mtga"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    main_manifests = sorted(
        [
            p
            for p in downloads_dir.glob("Manifest_*.mtga")
            if not p.name.startswith(("Manifest_Localization_", "Manifest_Audio_"))
        ],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    out: list[Path] = []
    if main_manifests:
        out.append(main_manifests[0])
    if loc_manifests:
        out.append(loc_manifests[0])
    return out


def manifest_matches(downloads_dir: Path, prefix: str) -> list[str]:
    pattern = re.compile(rf"{re.escape(prefix)}[0-9a-fA-F\-]+\.mtga")
    found: list[str] = []
    for manifest in latest_manifests(downloads_dir):
        try:
            text = manifest.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for name in pattern.findall(text):
            if name not in found:
                found.append(name)
    return found


def active_manifest_signature(downloads_dir: Path) -> tuple[tuple[str, int, int], ...]:
    sig: list[tuple[str, int, int]] = []
    for p in latest_manifests(downloads_dir):
        try:
            st = p.stat()
            sig.append((p.name, int(st.st_mtime), int(st.st_size)))
        except OSError:
            continue
    return tuple(sig)


def resolve_manifest_file(downloads_dir: Path, subdir: str, prefix: str) -> Path | None:
    folder = downloads_dir / subdir
    if not folder.is_dir():
        return None
    named = [folder / n for n in manifest_matches(downloads_dir, prefix) if (folder / n).is_file()]
    if len(named) == 1:
        return named[0]
    if len(named) > 1:
        return max(named, key=lambda p: p.stat().st_mtime)
    files = sorted(folder.glob(f"{prefix}*.mtga"))
    if len(files) == 1:
        return files[0]
    if files:
        return max(files, key=lambda p: p.stat().st_mtime)
    return None


def connect_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def sqlite_ok(path: Path) -> bool:
    con = connect_ro(path)
    try:
        row = con.execute("PRAGMA quick_check").fetchone()
        return bool(row) and row[0] == "ok"
    finally:
        con.close()


def script_sample(path: Path) -> tuple[int, int]:
    con = connect_ro(path)
    try:
        rows = con.execute(
            "SELECT jaJP FROM Loc WHERE jaJP IS NOT NULL AND length(jaJP) > 20 LIMIT 500"
        ).fetchall()
    finally:
        con.close()
    kana = cjk = 0
    for (text,) in rows:
        kana += len(KANA_RE.findall(text or ""))
        cjk += len(CJK_RE.findall(text or ""))
    return kana, cjk


def enus_cjk_rows(path: Path) -> int:
    con = connect_ro(path)
    try:
        rows = con.execute("SELECT enUS FROM Loc WHERE enUS IS NOT NULL").fetchall()
    finally:
        con.close()
    return sum(1 for (en,) in rows if en and CJK_RE.search(en))


def looks_chinese(path: Path) -> bool:
    kana, cjk = script_sample(path)
    if cjk < 1000:
        return False
    return kana / (kana + cjk) < 0.02


def card_db_looks_chinese(path: Path) -> bool:
    con = connect_ro(path)
    try:
        rows = con.execute(
            "SELECT Loc FROM Localizations_jaJP WHERE Formatted=1 AND Loc IS NOT NULL AND length(Loc) > 10 LIMIT 500"
        ).fetchall()
    finally:
        con.close()
    kana = cjk = 0
    for (text,) in rows:
        kana += len(KANA_RE.findall(text or ""))
        cjk += len(CJK_RE.findall(text or ""))
    if cjk < 500:
        return False
    return kana / (kana + cjk) < 0.05


def is_chinese_text(text: str | None) -> bool:
    if not text or not CJK_RE.search(text):
        return False
    kana = len(KANA_RE.findall(text))
    cjk = len(CJK_RE.findall(text))
    return cjk > 0 and kana / (kana + cjk) < 0.05


def _open_sqlite_bytes(blob: bytes) -> tuple[sqlite3.Connection, Path | None]:
    con = sqlite3.connect(":memory:")
    if hasattr(con, "deserialize"):
        try:
            con.deserialize(blob)
            return con, None
        except sqlite3.Error:
            pass
    con.close()
    fd, tmp_name = tempfile.mkstemp(suffix=".mtga")
    os.close(fd)
    tmp_path = Path(tmp_name)
    tmp_path.write_bytes(blob)
    return connect_ro(tmp_path), tmp_path


def inject_localization_db(win_loc_bytes: bytes, target_loc_path: Path) -> tuple[int, dict[str, str]]:
    src, tmp_path = _open_sqlite_bytes(win_loc_bytes)
    dst = sqlite3.connect(target_loc_path)
    try:
        zh_map: dict[str, str] = {}
        for key, zh in src.execute("SELECT Key, jaJP FROM Loc WHERE jaJP IS NOT NULL AND jaJP != ''"):
            if is_chinese_text(zh):
                zh_map[key] = zh
        updates = [(zh, key) for key, zh in zh_map.items()]
        dst.executemany("UPDATE Loc SET jaJP=? WHERE Key=?", updates)
        changed = dst.total_changes
        dst.commit()
    finally:
        dst.close()
        src.close()
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    if not sqlite_ok(target_loc_path):
        raise RuntimeError(f"注入后 {target_loc_path.name} SQLite 完整性校验失败")
    return changed, zh_map


def inject_card_db(win_card_bytes: bytes, target_card_path: Path) -> int:
    src, tmp_path = _open_sqlite_bytes(win_card_bytes)
    dst = sqlite3.connect(target_card_path)
    try:
        rows = src.execute(
            "SELECT LocId, Loc FROM Localizations_jaJP WHERE Formatted=1 AND Loc IS NOT NULL AND Loc != ''"
        ).fetchall()
        f1_updates: list[tuple[str, int]] = []
        plain_updates: list[tuple[str, int]] = []
        for loc_id, zh in rows:
            if not zh or zh.startswith("#"):
                continue
            f1_updates.append((zh, loc_id))
            plain = TAG_RE.sub("", zh)
            plain_updates.append((plain, loc_id))

        dst.executemany(
            "UPDATE Localizations_jaJP SET Loc=? WHERE LocId=? AND Formatted=1",
            f1_updates,
        )
        dst.executemany(
            "UPDATE Localizations_jaJP SET Loc=? WHERE LocId=? AND Formatted IN (0, 2, 3)",
            plain_updates,
        )
        changed = dst.total_changes
        dst.commit()
    finally:
        dst.close()
        src.close()
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    if not sqlite_ok(target_card_path):
        raise RuntimeError(f"注入后 {target_card_path.name} SQLite 完整性校验失败")
    return changed


def strip_card_extras(card_db_path: Path) -> int:
    """Restore any cards previously modified by apply_card_extras."""
    dst = sqlite3.connect(card_db_path)
    restored = 0
    try:
        tables = {
            r[0]
            for r in dst.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('_mtga_cn_card_extras_backup', '_mtga_cn_flavor_backup')"
            )
        }
        if "_mtga_cn_card_extras_backup" in tables:
            cols = {r[1] for r in dst.execute("PRAGMA table_info(_mtga_cn_card_extras_backup)")}
            if "OrigArtistCredit" in cols:
                dst.execute(
                    """
                    UPDATE Cards
                    SET AbilityIds = (SELECT OrigAbilityIds FROM _mtga_cn_card_extras_backup b WHERE b.GrpId = Cards.GrpId),
                        FlavorTextId = (SELECT OrigFlavorTextId FROM _mtga_cn_card_extras_backup b WHERE b.GrpId = Cards.GrpId),
                        ArtistCredit = (SELECT OrigArtistCredit FROM _mtga_cn_card_extras_backup b WHERE b.GrpId = Cards.GrpId)
                    WHERE GrpId IN (SELECT GrpId FROM _mtga_cn_card_extras_backup)
                    """
                )
            else:
                dst.execute(
                    """
                    UPDATE Cards
                    SET AbilityIds = (SELECT OrigAbilityIds FROM _mtga_cn_card_extras_backup b WHERE b.GrpId = Cards.GrpId),
                        FlavorTextId = (SELECT OrigFlavorTextId FROM _mtga_cn_card_extras_backup b WHERE b.GrpId = Cards.GrpId)
                    WHERE GrpId IN (SELECT GrpId FROM _mtga_cn_card_extras_backup)
                    """
                )
            restored += dst.total_changes
            dst.execute("DROP TABLE _mtga_cn_card_extras_backup")

        if "_mtga_cn_flavor_backup" in tables:
            dst.execute(
                """
                UPDATE Cards
                SET FlavorTextId = COALESCE(
                    (SELECT OrigFlavorTextId FROM _mtga_cn_flavor_backup b WHERE b.GrpId = Cards.GrpId),
                    FlavorTextId
                )
                WHERE GrpId IN (SELECT GrpId FROM _mtga_cn_flavor_backup)
                """
            )
            restored += dst.total_changes
            dst.execute("DROP TABLE _mtga_cn_flavor_backup")

        dst.execute("DELETE FROM Localizations_jaJP WHERE LocId >= ?", (SYNTH_LOC_ID_BASE,))
        dst.execute("DELETE FROM Localizations_enUS WHERE LocId >= ?", (SYNTH_LOC_ID_BASE,))
        dst.commit()
    finally:
        dst.close()
    if not sqlite_ok(card_db_path):
        raise RuntimeError(f"还原牌面附加信息后 {card_db_path.name} SQLite 完整性校验失败")
    return restored


def apply_card_extras(
    card_db_path: Path,
    show_meta: bool,
    show_memo: bool,
    memo_map: dict[str, str] | None = None,
) -> int:
    """Render set/rarity/collector# cleanly in bottom ArtistCredit bar (leaving AbilityIds untouched) and memo notes in FlavorTextId."""
    strip_card_extras(card_db_path)
    active_memo = memo_map if (show_memo and memo_map) else {}
    if not show_meta and not active_memo:
        return 0

    dst = sqlite3.connect(card_db_path)
    injected = 0
    try:
        dst.execute(
            "CREATE TABLE IF NOT EXISTS _mtga_cn_card_extras_backup "
            "(GrpId INTEGER PRIMARY KEY, OrigAbilityIds TEXT, OrigFlavorTextId INTEGER NOT NULL, OrigArtistCredit TEXT)"
        )
        ja_loc: dict[int, str] = {
            int(lid): (txt or "")
            for lid, txt in dst.execute("SELECT LocId, Loc FROM Localizations_jaJP WHERE Formatted = 1")
        }
        en_loc: dict[int, str] = {
            int(lid): (txt or "")
            for lid, txt in dst.execute("SELECT LocId, Loc FROM Localizations_enUS WHERE Formatted = 1")
        }

        rows = dst.execute(
            "SELECT GrpId, ExpansionCode, Rarity, CollectorNumber, TitleId, AbilityIds, FlavorTextId, ArtistCredit "
            "FROM Cards WHERE IsToken = 0"
        ).fetchall()

        backup_rows: list[tuple[int, str | None, int, str | None]] = []
        ja_inserts: list[tuple[int, int, str]] = []
        en_inserts: list[tuple[int, int, str]] = []
        card_updates: list[tuple[str | None, int, int]] = []

        idx = 0
        for grp_id, exp_code, rarity, col_num, title_id, orig_ab, orig_flavor_id, orig_artist in rows:
            new_artist = orig_artist
            if show_meta:
                exp = (exp_code or "").strip()
                rar = RARITY_SHORT_CN.get(int(rarity or 0), str(rarity))
                num = (col_num or "").strip()
                tag = f"{exp} {rar}" + (f" #{num}" if num else "")
                orig_artist_clean = (orig_artist or "").strip()
                new_artist = f"{tag} · {orig_artist_clean}" if orig_artist_clean else tag

            new_flavor_id = int(orig_flavor_id or 1)
            if active_memo:
                t_id = int(title_id or 0)
                en_clean = TAG_RE.sub("", en_loc.get(t_id, "")).strip().lower()
                ja_clean = TAG_RE.sub("", ja_loc.get(t_id, "")).strip().lower()
                memo_txt = active_memo.get(en_clean) or active_memo.get(ja_clean)
                if memo_txt:
                    idx += 1
                    new_loc_id = SYNTH_LOC_ID_BASE + idx
                    orig_fl = int(orig_flavor_id or 1)
                    base_ja = ja_loc.get(orig_fl, "").strip() if orig_fl != 1 else ""
                    base_en = en_loc.get(orig_fl, "").strip() if orig_fl != 1 else ""
                    memo_rich = f"<i>备注：{memo_txt}</i>"
                    combined_ja = f"{base_ja}\n{memo_rich}" if base_ja else memo_rich
                    plain_ja = TAG_RE.sub("", combined_ja)

                    ja_inserts.append((new_loc_id, 1, combined_ja))
                    ja_inserts.append((new_loc_id, 0, plain_ja))
                    if base_en:
                        en_inserts.append((new_loc_id, 1, base_en))
                        en_inserts.append((new_loc_id, 0, TAG_RE.sub("", base_en)))
                    new_flavor_id = new_loc_id

            if new_artist != orig_artist or new_flavor_id != int(orig_flavor_id or 1):
                backup_rows.append((int(grp_id), orig_ab, int(orig_flavor_id or 1), orig_artist))
                card_updates.append((new_artist, new_flavor_id, int(grp_id)))

        if card_updates:
            dst.executemany(
                "INSERT INTO _mtga_cn_card_extras_backup (GrpId, OrigAbilityIds, OrigFlavorTextId, OrigArtistCredit) VALUES (?, ?, ?, ?)",
                backup_rows,
            )
            if ja_inserts:
                dst.executemany(
                    "INSERT OR REPLACE INTO Localizations_jaJP (LocId, Formatted, Loc) VALUES (?, ?, ?)",
                    ja_inserts,
                )
            if en_inserts:
                dst.executemany(
                    "INSERT OR REPLACE INTO Localizations_enUS (LocId, Formatted, Loc) VALUES (?, ?, ?)",
                    en_inserts,
                )
            dst.executemany(
                "UPDATE Cards SET ArtistCredit=?, FlavorTextId=? WHERE GrpId=?",
                card_updates,
            )
            injected = len(card_updates)
        dst.commit()
    finally:
        dst.close()
    if not sqlite_ok(card_db_path):
        raise RuntimeError(f"写入牌面附加信息后 {card_db_path.name} SQLite 完整性校验失败")
    return injected


# ---------------------------------------------------------------------------
# UnityFS CRC forging & UnityPy asset patching
# ---------------------------------------------------------------------------


def expected_crc(name: str) -> int | None:
    m = re.search(r"_([0-9a-fA-F]{8})-", name)
    return int(m.group(1), 16) if m else None


def _align16(n: int) -> int:
    return (n + 15) & ~15


def _file_size_off(data: bytes) -> int:
    i = data.index(b"\x00", 12) + 1
    i = data.index(b"\x00", i) + 1
    return i


def parse_unityfs(data: bytes) -> dict:
    if data[:8] != b"UnityFS\x00":
        raise RuntimeError("不是有效的 UnityFS 文件")
    version = struct.unpack_from(">I", data, 8)[0]
    i = _file_size_off(data)
    file_size, ci, ui, flags = struct.unpack_from(">QIII", data, i)
    header_end = i + 20
    comp = flags & 0x3F
    info_off = _align16(header_end) if version >= 7 else header_end
    raw = data[info_off : info_off + ci]
    if comp == 0:
        info = raw
    elif comp in (2, 3):
        import lz4.block

        info = lz4.block.decompress(raw, uncompressed_size=ui)
    else:
        raise RuntimeError(f"不支持的 UnityFS header 压缩类型：{comp}")
    p = 16
    bcount = struct.unpack_from(">I", info, p)[0]
    p += 4
    blocks = []
    fields = []
    for _ in range(bcount):
        fields.append(info_off + p if comp == 0 else None)
        usize, csize, bflags = struct.unpack_from(">IIH", info, p)
        p += 10
        blocks.append((usize, csize, bflags))
    return {"version": version, "flags": flags, "file_size": file_size, "blocks": blocks, "fields": fields, "ci": ci}


def unity_crc(data: bytes) -> int:
    h = parse_unityfs(data)
    header_end = _file_size_off(data) + 20
    start = _align16(header_end) if h["version"] >= 7 else header_end
    cursor = start + h["ci"]
    if h["flags"] & 0x200:
        cursor = _align16(cursor)
    parts = []
    for usize, csize, bflags in h["blocks"]:
        chunk = data[cursor : cursor + csize]
        kind = bflags & 0x3F
        if kind == 0:
            dec = chunk
        elif kind in (2, 3):
            import lz4.block

            dec = lz4.block.decompress(chunk, uncompressed_size=usize)
        else:
            raise RuntimeError(f"不支持的块压缩类型：{kind}")
        parts.append(dec)
        cursor += csize
    return zlib.crc32(b"".join(parts)) & 0xFFFFFFFF


def _forge_suffix(blob: bytes, target: int) -> bytes:
    poly = 0xEDB88320
    crc_table = []
    for n in range(256):
        c = n
        for _ in range(8):
            c = (c >> 1) ^ poly if c & 1 else c >> 1
        crc_table.append(c & 0xFFFFFFFF)

    def step(crc: int, b: int) -> int:
        return (crc_table[(crc ^ b) & 0xFF] ^ (crc >> 8)) & 0xFFFFFFFF

    def inv_step(crc_out: int, b: int) -> int:
        for low in range(256):
            idx = low ^ b
            x = (crc_out ^ crc_table[idx]) & 0xFFFFFFFF
            if x & 0xFF000000:
                continue
            return ((x << 8) | low) & 0xFFFFFFFF
        raise RuntimeError("CRC 逆向求解失败")

    reg = (zlib.crc32(blob) & 0xFFFFFFFF) ^ 0xFFFFFFFF
    want = (target & 0xFFFFFFFF) ^ 0xFFFFFFFF
    fwd = {}
    for b0 in range(256):
        c1 = step(reg, b0)
        for b1 in range(256):
            fwd[step(c1, b1)] = (b0, b1)
    for b2 in range(256):
        for b3 in range(256):
            mid = inv_step(inv_step(want, b3), b2)
            hit = fwd.get(mid)
            if hit is not None:
                suffix = bytes((hit[0], hit[1], b2, b3))
                if (zlib.crc32(blob + suffix) & 0xFFFFFFFF) == (target & 0xFFFFFFFF):
                    return suffix
    raise RuntimeError("未能找到匹配的 CRC 校验尾缀")


def forge_uncompressed(data: bytes, target: int) -> bytes:
    if unity_crc(data) == target:
        return data
    h = parse_unityfs(data)
    if len(h["blocks"]) != 1 or h["fields"][0] is None:
        raise RuntimeError("仅支持单块未压缩 UnityFS 修正 CRC")
    usize, csize, bflags = h["blocks"][0]
    if (bflags & 0x3F) != 0 or usize != csize:
        raise RuntimeError("字体包不是单块未压缩格式")
    header_end = _file_size_off(data) + 20
    start = _align16(header_end) if h["version"] >= 7 else header_end
    cursor = start + h["ci"]
    if h["flags"] & 0x200:
        cursor = _align16(cursor)
    blob = data[cursor : cursor + usize]
    suffix = _forge_suffix(blob, target)
    out = bytearray(data)
    struct.pack_into(">II", out, h["fields"][0], usize + 4, csize + 4)
    struct.pack_into(">Q", out, _file_size_off(data), len(data) + 4)
    out.extend(suffix)
    got = unity_crc(bytes(out))
    if got != target:
        raise RuntimeError(f"CRC 修正校验不一致：{got:08x} != {target:08x}")
    return bytes(out)


def _unity_load(src: Path | bytes):
    import UnityPy
    from UnityPy import config

    config.FALLBACK_UNITY_VERSION = FALLBACK_UNITY_VERSION
    return UnityPy.load(str(src) if isinstance(src, Path) else src)


def _unity_str_bytes(text: bytes) -> bytes:
    pad = (4 - (len(text) % 4)) % 4
    return struct.pack("<I", len(text)) + text + (b"\x00" * pad)


def _replace_unity_string(buf: bytes, old_bytes: bytes, new_bytes: bytes) -> bytes:
    old_chunk = _unity_str_bytes(old_bytes)
    new_chunk = _unity_str_bytes(new_bytes)
    if old_chunk in buf:
        return buf.replace(old_chunk, new_chunk, 1)
    if _unity_str_bytes(new_bytes) in buf:
        return buf
    raise RuntimeError(f"未在字体对象中找到字符串 {old_bytes!r}")


def _enable_dynamic_os(buf: bytes) -> bytes:
    idx = -1
    for render_mode in (4165, 4121):
        pos = buf.find(struct.pack("<I", render_mode))
        if pos != -1 and pos + 32 <= len(buf):
            pop_mode = struct.unpack_from("<I", buf, pos + 24)[0]
            if pop_mode in (1, 2):
                idx = pos
                break
    if idx == -1:
        raise RuntimeError("未找到 TMP_FontAsset m_AtlasRenderMode 标记")
    out = bytearray(buf)
    struct.pack_into("<I", out, idx + 24, 2)  # DynamicOS
    struct.pack_into("<I", out, idx + 28, 1)  # m_IsMultiAtlasTexturesEnabled
    return bytes(out)


DYNAMIC_FALLBACK_SPECS: dict[str, list[tuple[bytes, bytes]]] = {
    "Font_Default_JP_DynamicFallback": [(b"DFMaruGothic Std W3", b"Hiragino Sans GB W3")],
    "Font_Title_JP_DynamicFallback": [(b"Motoya Aporo Std", b"Hiragino Sans GB")],
    "Font_Default_DynamicFallback": [(b"Gotham Narrow", b"Hiragino Sans GB"), (b"Medium", b"W3")],
    "Font_Title_DynamicFallback": [(b"Beleren2016", b"Hiragino Sans GB"), (b"Bold", b"W6")],
}


def _monobehaviour_name(obj) -> str:
    raw = obj.get_raw_data()
    if len(raw) < 36:
        return ""
    nlen = struct.unpack_from("<I", raw, 28)[0]
    if 0 < nlen < 200 and 32 + nlen <= len(raw):
        return raw[32 : 32 + nlen].decode("utf-8", errors="ignore")
    return ""


def patch_dynamic_fallbacks(env) -> int:
    patched = 0
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        raw = obj.get_raw_data()
        name = _monobehaviour_name(obj)
        replacements = DYNAMIC_FALLBACK_SPECS.get(name)
        if not replacements:
            continue
        buf = raw
        for old_b, new_b in replacements:
            buf = _replace_unity_string(buf, old_b, new_b)
        buf = _enable_dynamic_os(buf)
        obj.set_raw_data(buf)
        patched += 1
    return patched


def apply_font_material_fixes(env) -> int:
    changed = 0
    for obj in env.objects:
        if obj.type.name != "Material":
            continue
        mat = obj.read()
        name = getattr(mat, "m_Name", "")
        if not name.startswith(("Font_Default", "Font_Title", "LiberationSans")):
            continue
        is_cjk_atlas = name.startswith(("Font_Default", "Font_Title")) and not any(
            tag in name for tag in ("_KR", "_RU", "_Phyrexian")
        )
        props = mat.m_SavedProperties
        modified = False
        new_floats = []
        for k, v in props.m_Floats:
            nv = v
            if k in BLEED_ZERO_FLOATS:
                nv = 0.0
            elif is_cjk_atlas and k == "_GradientScale":
                nv = 5.0
            elif is_cjk_atlas and k in {"_TextureWidth", "_TextureHeight"}:
                nv = 2048.0
            elif is_cjk_atlas and k in {"_ScaleRatioA", "_ScaleRatioB", "_ScaleRatioC"}:
                nv = 1.0
            if nv != v:
                modified = True
            new_floats.append((k, nv))
        props.m_Floats = new_floats
        for k, color in props.m_Colors:
            if k in {"_UnderlayColor", "_GlowColor"} and color.a != 0.0:
                color.a = 0.0
                modified = True
        if modified:
            mat.save()
            changed += 1
    return changed


def discover_tmp_font_bundles(downloads_dir: Path) -> list[Path]:
    ab_dir = downloads_dir / "AssetBundle"
    if not ab_dir.is_dir():
        return []
    manifests = sorted(
        [
            p
            for p in downloads_dir.glob("Manifest_*.mtga")
            if not p.name.startswith(("Manifest_Localization_", "Manifest_Audio_"))
        ],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    discovered: list[Path] = []
    seen: set[str] = set()
    core_prefixes = tuple(FONT_BUNDLE_KEYS.values())
    if manifests:
        try:
            data = json.loads(manifests[0].read_text(encoding="utf-8", errors="replace"))
            entries = data.get("Assets", data) if isinstance(data, dict) else data
            if isinstance(entries, list):
                for item in entries:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("Name", "")
                    if not name or not name.endswith(".mtga"):
                        continue
                    if name.startswith("Bucket_Card.Card_") or name.startswith(core_prefixes):
                        continue
                    deps = item.get("Dependencies") or []
                    if any(any(marker in d for marker in TMP_DEP_MARKERS) for d in deps):
                        p = ab_dir / name
                        if p.is_file() and name not in seen:
                            seen.add(name)
                            discovered.append(p)
        except (OSError, json.JSONDecodeError):
            discovered = []

    if not discovered:
        for pat in ("Bucket_Prefab.*.mtga", "Bucket_UI.*.mtga", "Bucket_Ability.*.mtga"):
            for p in sorted(ab_dir.glob(pat)):
                if p.name not in seen and not p.name.startswith(core_prefixes):
                    seen.add(p.name)
                    discovered.append(p)
    return sorted(discovered)


def patch_ui_prefab_bundles(
    prefab_paths: list[Path],
    backup_dir: Path | None = None,
    records: list[tuple[Path, Path | None]] | None = None,
    progress_cb: Callable[[int, int, Path], None] | None = None,
) -> list[Path]:
    modified_paths: list[Path] = []
    materials_fixed = 0
    total = len(prefab_paths)
    for idx, p in enumerate(prefab_paths, 1):
        if progress_cb:
            progress_cb(idx, total, p)
        try:
            env = _unity_load(p)
            fixed = apply_font_material_fixes(env)
        except Exception as exc:
            log(f"跳过无法解析的预制体包 {p.name}：{exc}")
            continue
        if fixed == 0:
            continue
        if backup_dir is not None and records is not None:
            bpath = backup_dir / p.name
            if not bpath.exists():
                shutil.copy2(p, bpath)
            records.append((p, bpath))
        raw = env.file.save(packer="none")
        crc = expected_crc(p.name)
        if crc is not None:
            raw = forge_uncompressed(raw, crc)
            if unity_crc(raw) != crc:
                raise RuntimeError(f"{p.name} CRC 校验失败")
        _ = _unity_load(raw)
        atomic_write_bytes(p, raw)
        modified_paths.append(p)
        materials_fixed += fixed

    if backup_dir is not None and records is not None:
        paths_file = backup_dir / "backup_paths.json"
        if paths_file.is_file():
            try:
                mapping = json.loads(paths_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                mapping = {}
            for i, p in enumerate(modified_paths):
                mapping[f"tmp_bundle_{i}"] = str(p)
            paths_file.write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"全量界面字体材质清理完成：扫描 {total} 个依赖包，实际修复 {len(modified_paths)} 个资源包 / {materials_fixed} 个字体材质")
    return modified_paths


def build_font_donor(mac_pack_dir: Path, official_dir: Path, out_donor_dir: Path, tar_xz_out: Path | None = None) -> dict:
    pack_bundles = mac_pack_dir / "AssetBundle"
    if not pack_bundles.is_dir():
        raise SystemExit(f"找不到汉化包 AssetBundle 目录：{pack_bundles}")

    out_donor_dir.mkdir(parents=True, exist_ok=True)
    blobs_dir = out_donor_dir / "blobs"
    blobs_dir.mkdir(parents=True, exist_ok=True)

    manifest_entries = []
    for key, prefix in FONT_BUNDLE_KEYS.items():
        mod_matches = sorted(pack_bundles.glob(f"{prefix}*.mtga"))
        off_matches = sorted(official_dir.glob(f"{prefix}*.mtga"))
        if not mod_matches or not off_matches:
            raise SystemExit(f"缺少 {prefix} 对比文件（mod={len(mod_matches)}, off={len(off_matches)}）")
        env_mod = _unity_load(mod_matches[0])
        env_off = _unity_load(off_matches[0])
        off_hashes = {o.path_id: hashlib.sha256(o.get_raw_data()).hexdigest() for o in env_off.objects}

        count = 0
        for obj in env_mod.objects:
            raw = obj.get_raw_data()
            h = hashlib.sha256(raw).hexdigest()
            if off_hashes.get(obj.path_id) == h:
                continue
            name = ""
            try:
                name = getattr(obj.read(), "m_Name", "")
            except Exception:
                pass
            blob_rel = f"blobs/{h}.bin"
            blob_path = out_donor_dir / blob_rel
            if not blob_path.exists():
                blob_path.write_bytes(raw)
            manifest_entries.append(
                {
                    "bundle_key": key,
                    "path_id": obj.path_id,
                    "type": obj.type.name,
                    "name": name,
                    "size": len(raw),
                    "sha256": h,
                    "blob": blob_rel,
                }
            )
            count += 1
        log(f"字体母本提取 [{key}]：{count} 个变更对象")

    manifest = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "object_count": len(manifest_entries),
        "entries": manifest_entries,
    }
    (out_donor_dir / "donor_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if tar_xz_out is not None:
        tar_xz_out.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(tar_xz_out, "w:xz", preset=6) as tf:
            tf.add(out_donor_dir / "donor_manifest.json", arcname="donor_manifest.json")
            for item in sorted(blobs_dir.glob("*.bin")):
                tf.add(item, arcname=f"blobs/{item.name}")
        log(f"已生成压缩母本归档：{tar_xz_out} ({tar_xz_out.stat().st_size / 1024 / 1024:.2f} MB)")

    return manifest


def patch_font_bundle(official_bundle_path: Path, bundle_key: str, donor_dir: Path = DONOR_DIR) -> bytes:
    manifest_path = donor_dir / "donor_manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"找不到字体母本清单：{manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = [e for e in manifest["entries"] if e["bundle_key"] == bundle_key]
    if not entries:
        raise RuntimeError(f"字体母本中没有 {bundle_key} 的条目")

    env = _unity_load(official_bundle_path)
    by_pid = {o.path_id: o for o in env.objects}
    by_type_name: dict[tuple[str, str], list] = {}
    for o in env.objects:
        if o.type.name in ("Texture2D", "Material", "MonoBehaviour", "Font"):
            nm = ""
            if o.type.name == "MonoBehaviour":
                try:
                    nm = _monobehaviour_name(o)
                except Exception:
                    nm = ""
            if not nm:
                try:
                    nm = getattr(o.read(), "m_Name", "")
                except Exception:
                    nm = ""
            by_type_name.setdefault((o.type.name, nm), []).append(o)

    replaced = 0
    for entry in entries:
        blob = (donor_dir / entry["blob"]).read_bytes()
        target_obj = by_pid.get(entry["path_id"])
        if target_obj is None or target_obj.type.name != entry["type"]:
            cands = by_type_name.get((entry["type"], entry["name"]), [])
            if len(cands) != 1:
                raise RuntimeError(
                    f"无法唯一匹配字体对象 {bundle_key} pid={entry['path_id']} {entry['type']}:{entry['name']!r}"
                )
            target_obj = cands[0]
        target_obj.set_raw_data(blob)
        replaced += 1

    if bundle_key == "fonts":
        dyn_count = patch_dynamic_fallbacks(env)
        if dyn_count < 4:
            raise RuntimeError(f"{official_bundle_path.name} 中仅匹配到 {dyn_count}/4 个动态回退字体")
    apply_font_material_fixes(env)

    raw_bundle = env.file.save(packer="none")
    target_crc = expected_crc(official_bundle_path.name)
    if target_crc is not None:
        raw_bundle = forge_uncompressed(raw_bundle, target_crc)
        if unity_crc(raw_bundle) != target_crc:
            raise RuntimeError(f"{official_bundle_path.name} CRC 校验失败")
    # Verify saved bundle loads cleanly
    _ = _unity_load(raw_bundle)
    log(f"字体包移植完成 [{bundle_key}]：{official_bundle_path.name}（替换 {replaced} 个对象）")
    return raw_bundle


def patch_resources_assets(official_resources_path: Path, loc_map: dict[str, str]) -> bytes:
    env = _unity_load(official_resources_path)
    loc_updated = 0
    for obj in env.objects:
        if obj.type.name == "TextAsset":
            ta = obj.read()
            if getattr(ta, "m_Name", "") == "LocLibraryData":
                raw_script = ta.m_Script
                text = raw_script.decode("utf-8", errors="replace") if isinstance(raw_script, bytes) else raw_script
                items = json.loads(text)
                for entry in items:
                    key = entry.get("Key")
                    zh = loc_map.get(key)
                    if not zh:
                        continue
                    translations = entry.get("Translations", [])
                    new_translations = []
                    for t in translations:
                        lang = t.get("Language")
                        if lang == "ja-JP":
                            new_translations.append({"Language": "ja-JP", "Translation": zh})
                            loc_updated += 1
                        else:
                            new_translations.append(t)
                    if not any(t.get("Language") == "ja-JP" for t in new_translations):
                        new_translations.append({"Language": "ja-JP", "Translation": zh})
                        loc_updated += 1
                    entry["Translations"] = new_translations
                ta.m_Script = json.dumps(items, ensure_ascii=False)
                ta.save()
                break

    mat_fixed = apply_font_material_fixes(env)
    out = env.file.save()
    _ = _unity_load(out)
    log(f"resources.assets 同步完成：LocLibraryData 更新 {loc_updated} 条，材质优化 {mat_fixed} 个")
    return out


def patch_sharedassets0(official_sharedassets0_path: Path) -> bytes:
    env = _unity_load(official_sharedassets0_path)
    dyn_count = patch_dynamic_fallbacks(env)
    if dyn_count < 4:
        raise RuntimeError(f"sharedassets0.assets 中仅匹配到 {dyn_count}/4 个动态回退字体")
    glow_fixed = apply_font_material_fixes(env)
    out = env.file.save()
    _ = _unity_load(out)
    log(f"sharedassets0.assets 同步完成：已启用 {dyn_count} 个系统简体中文字体回退，材质优化 {glow_fixed} 个")
    return out


# ---------------------------------------------------------------------------
# Remote Windows API & caching
# ---------------------------------------------------------------------------


def fetch_remote_manifest(timeout: float = 6.0) -> dict | None:
    try:
        req = urllib.request.Request(
            REMOTE_VERSION_URL,
            headers={"User-Agent": "MTGA-Mac-CN-AutoUpdater/1.0"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict) and data.get("sha256") and data.get("url"):
            data["sha256"] = str(data["sha256"]).strip().upper()
            return data
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        log(f"检查远端版本失败（离线或超时）：{exc}")
    return None


def download_remote_zip(
    url: str,
    sha256_hex: str,
    progress_cb: Callable[[float, str], None] | None = None,
) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached = CACHE_DIR / f"MtgaMod_{sha256_hex}.zip"
    if cached.is_file() and file_sha256(cached) == sha256_hex:
        if progress_cb:
            progress_cb(1.0, "命中本地缓存，跳过重复下载")
        return cached

    tmp = CACHE_DIR / f"MtgaMod_{sha256_hex}.downloading"
    req = urllib.request.Request(url, headers={"User-Agent": "MTGA-Mac-CN-AutoUpdater/1.0"})
    h = hashlib.sha256()
    downloaded = 0
    with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        last_report = 0.0
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out.write(chunk)
            h.update(chunk)
            downloaded += len(chunk)
            now = time.monotonic()
            if progress_cb and (now - last_report >= 0.12 or (total and downloaded >= total)):
                last_report = now
                if total > 0:
                    ratio = min(1.0, downloaded / total)
                    detail = f"{downloaded / 1048576:.1f} MB / {total / 1048576:.1f} MB"
                else:
                    ratio = 0.5
                    detail = f"已下载 {downloaded / 1048576:.1f} MB"
                progress_cb(ratio, detail)

    actual = h.hexdigest().upper()
    if actual != sha256_hex:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"汉化包 SHA-256 校验失败：期望 {sha256_hex}，实际 {actual}")

    os.replace(tmp, cached)
    # Keep only the newest 2 cached zips
    old_zips = sorted(CACHE_DIR.glob("MtgaMod_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in old_zips[2:]:
        old.unlink(missing_ok=True)
    return cached


# ---------------------------------------------------------------------------
# Backup & Atomic Transaction Helpers
# ---------------------------------------------------------------------------


def current_target_files(gi: GameInstall) -> dict[str, Path]:
    files: dict[str, Path] = {}
    loc = resolve_manifest_file(gi.downloads_dir, "Raw", "Raw_ClientLocalization_")
    card = resolve_manifest_file(gi.downloads_dir, "Raw", "Raw_CardDatabase_")
    if loc:
        files["loc"] = loc
    if card:
        files["card"] = card
    for key, prefix in FONT_BUNDLE_KEYS.items():
        p = resolve_manifest_file(gi.downloads_dir, "AssetBundle", prefix)
        if p:
            files[key] = p
    res = gi.data_dir / "resources.assets"
    if res.is_file():
        files["resources"] = res
    s0 = gi.data_dir / "sharedassets0.assets"
    if s0.is_file():
        files["sharedassets0"] = s0
    return files


def backup_files(files: dict[str, Path], stamp: str) -> tuple[Path, list[tuple[Path, Path | None]]]:
    bdir = BACKUPS_DIR / stamp
    bdir.mkdir(parents=True, exist_ok=True)
    records: list[tuple[Path, Path | None]] = []
    manifest_info: dict[str, str] = {}
    for key, dest in files.items():
        if dest.is_file():
            bpath = bdir / dest.name
            shutil.copy2(dest, bpath)
            records.append((dest, bpath))
            manifest_info[key] = str(dest)
        else:
            records.append((dest, None))
    (bdir / "backup_paths.json").write_text(
        json.dumps(manifest_info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return bdir, records


def prune_old_backups(keep_recent: int = 2) -> int:
    """Keep official-* backups forever, and prune older rolling backups beyond keep_recent."""
    if not BACKUPS_DIR.is_dir():
        return 0
    rolling = [
        p
        for p in BACKUPS_DIR.iterdir()
        if p.is_dir() and not p.name.startswith("official-")
    ]
    rolling.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for old_dir in rolling[keep_recent:]:
        shutil.rmtree(old_dir, ignore_errors=True)
        removed += 1
    if removed:
        log(f"已清理 {removed} 份过期临时备份（保留官方原版备份与最近 {keep_recent} 次更新备份）")
    return removed


def atomic_write_bytes(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".updating")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o755)
    os.replace(tmp, dest)


def rollback_records(records: list[tuple[Path, Path | None]], gi: GameInstall) -> None:
    touched_app = False
    for dest, bpath in reversed(records):
        if bpath and bpath.is_file():
            shutil.copy2(bpath, dest)
        if "MTGA.app" in dest.parts:
            touched_app = True
    if touched_app:
        try:
            codesign_app(gi)
        except Exception as exc:
            log(f"回滚后重签名失败：{exc}")


def record_patched_state(
    gi: GameInstall,
    remote_sha256: str | None,
    source_desc: str,
    modified_prefabs: list[Path] | None = None,
) -> None:
    targets = current_target_files(gi)
    patched_hashes = {
        k: {"name": p.name, "sha256": file_sha256(p)}
        for k, p in targets.items()
        if p.is_file()
    }
    state = load_state()
    if modified_prefabs is not None:
        patched_prefabs = {
            p.name.rsplit("_", 1)[0] + "_": {"name": p.name, "sha256": file_sha256(p)}
            for p in modified_prefabs
            if p.is_file()
        }
    else:
        patched_prefabs = state.get("patched_prefabs", {})
    state.update(
        {
            "game_dir": str(gi.game_dir),
            "launcher": gi.launcher,
            "game_version": game_version(gi),
            "patched_files": patched_hashes,
            "patched_prefabs": patched_prefabs,
            "source": source_desc,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
    )
    if remote_sha256:
        state["remote_sha256"] = remote_sha256
    save_state(state)


# ---------------------------------------------------------------------------
# Status / Update Need Evaluation
# ---------------------------------------------------------------------------


def check_update_status(gi: GameInstall, check_remote: bool = True) -> dict:
    version = game_version(gi)
    state = load_state()
    targets = current_target_files(gi)
    loc = targets.get("loc")
    card = targets.get("card")

    reasons: list[str] = []
    if loc is None or card is None:
        reasons.append(f"游戏 {version} 的本地资源尚未下载完毕")
    else:
        if not looks_chinese(loc):
            reasons.append("当前语言库为官方原文（未汉化）")
        elif enus_cjk_rows(loc) > ENUS_CJK_LIMIT:
            reasons.append("英文底本异常，需要重新注入")
        if not card_db_looks_chinese(card):
            reasons.append("当前卡牌库为官方原文（未汉化）")

    if state.get("game_version") and state.get("game_version") != version:
        reasons.append(f"游戏已从 {state['game_version']} 更新至 {version}")

    recorded = state.get("patched_files", {})
    rec_card = recorded.get("card")
    if card is not None and rec_card and rec_card.get("name") != card.name:
        reasons.append(f"卡牌库已更新为 {card.name}")

    for key in ("field_font", "material_settings", "fonts", "resources", "sharedassets0"):
        p = targets.get(key)
        if p is None:
            reasons.append(f"缺少游戏文件 {key}")
            continue
        rec = recorded.get(key)
        if not rec or rec.get("name") != p.name or rec.get("sha256") != file_sha256(p):
            reasons.append(f"游戏资源 {p.name} 已被官方更新或重置")
            break

    rec_prefabs = state.get("patched_prefabs", {})
    if not rec_prefabs:
        reasons.append("尚未应用全量界面字体发光与阴影修复")
    else:
        for pref_key, rec in rec_prefabs.items():
            p = resolve_manifest_file(gi.downloads_dir, "AssetBundle", pref_key)
            if p is None or rec.get("name") != p.name or rec.get("sha256") != file_sha256(p):
                reasons.append(f"界面字体材质包 {rec.get('name', pref_key)} 已被更新或重置")
                break

    remote = fetch_remote_manifest() if check_remote else None
    remote_sha = remote["sha256"] if remote else None
    if remote_sha and state.get("remote_sha256") != remote_sha:
        reasons.append("远端汉化服务器发布了新版汉化")

    # Deduplicate reasons cleanly while preserving order
    reasons = list(dict.fromkeys(reasons))
    return {
        "game_dir": str(gi.game_dir),
        "launcher": gi.launcher,
        "version": version,
        "loc_file": loc.name if loc else None,
        "card_file": card.name if card else None,
        "loc_is_chinese": bool(loc and looks_chinese(loc)),
        "card_is_chinese": bool(card and card_db_looks_chinese(card)),
        "remote": remote,
        "local_remote_sha256": state.get("remote_sha256"),
        "needs_update": bool(reasons),
        "reasons": reasons,
    }


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_status(gi: GameInstall) -> None:
    info = check_update_status(gi, check_remote=True)
    print(f"游戏目录: {info['game_dir']} ({info['launcher']})")
    print(f"游戏版本: {info['version']}")
    print(f"语言库:   {info['loc_file']} -> {'简体中文' if info['loc_is_chinese'] else '非简体中文'}")
    print(f"卡牌库:   {info['card_file']} -> {'简体中文' if info['card_is_chinese'] else '非简体中文'}")
    print(f"本地汉化 SHA-256: {info['local_remote_sha256'] or '未记录'}")
    if info["remote"]:
        print(f"远端最新 SHA-256: {info['remote']['sha256']}")
    else:
        print("远端最新 SHA-256: 无法连接或超时")
    if info["needs_update"]:
        print("状态: 需要更新 -> " + "；".join(info["reasons"]))
    else:
        print("状态: 已是最新汉化（启动游戏将保持静默）")


def _find_mac_pack_root(pack_dir: Path) -> Path:
    pack_dir = pack_dir.expanduser().resolve()
    for cand in (pack_dir, pack_dir / "payload/MTGA_Data/Downloads", pack_dir / "MTGA_Data/Downloads"):
        if (cand / "AssetBundle").is_dir() and (cand / "Raw").is_dir():
            return cand
    raise SystemExit(f"不是有效的 Mac 汉化包目录：{pack_dir}")


def cmd_install_mac_pack(gi: GameInstall, pack_dir: Path, record_remote_sha: bool, use_ui: bool) -> None:
    pack = _find_mac_pack_root(pack_dir)
    targets = current_target_files(gi)
    required_keys = ("loc", "card", "field_font", "material_settings", "fonts", "resources", "sharedassets0")
    for k in required_keys:
        if k not in targets:
            raise SystemExit(f"游戏目录缺少 {k}，请先正常打开一次游戏让官方资源下载完整")

    raw_loc_src = pack / "Raw" / targets["loc"].name
    raw_card_src = pack / "Raw" / targets["card"].name
    if not raw_loc_src.is_file() or not raw_card_src.is_file():
        raise SystemExit("该 Mac 汉化包的 Raw 文件名与当前游戏版本不一致，请直接使用 auto-update 自动适配。")

    hud = ProgressReporter(use_ui=use_ui)
    records: list[tuple[Path, Path | None]] = []
    try:
        hud.update(10, "正在安全退出游戏...", gi.app_path.name)
        stop_game()

        hud.update(22, "正在备份当前官方游戏文件...", "保留回滚副本以便随时还原")
        bdir, records = backup_files(targets, f"before-mac-pack-{datetime.now().strftime('%Y%m%d-%H%M%S')}")

        hud.update(36, "正在安装简体中文文本库...", targets["loc"].name)
        if not sqlite_ok(raw_loc_src) or not sqlite_ok(raw_card_src):
            raise RuntimeError("汉化包内 SQLite 数据库完整性检查未通过")
        atomic_write_bytes(targets["loc"], raw_loc_src.read_bytes())

        hud.update(48, "正在安装简体中文卡牌库...", targets["card"].name)
        atomic_write_bytes(targets["card"], raw_card_src.read_bytes())
        cfg = load_config()
        extra_cnt = apply_card_extras(
            targets["card"],
            bool(cfg.get("show_card_meta")),
            bool(cfg.get("show_card_memo")),
            load_memo_map(),
        )
        if extra_cnt:
            log(f"已为 {extra_cnt} 张卡牌注入牌面系列/稀有度或自定义备注")

        # Extract loc_map from installed loc DB for resources.assets LocLibraryData check
        for idx, (key, prefix) in enumerate(FONT_BUNDLE_KEYS.items()):
            pct = 58 + idx * 9
            src_bundle = pack / "AssetBundle" / targets[key].name
            if not src_bundle.is_file():
                raise RuntimeError(f"汉化包缺少字体文件：{targets[key].name}")
            hud.update(pct, "正在安装并优化中文字体包...", targets[key].name)
            env = _unity_load(src_bundle)
            if key == "fonts":
                dyn_count = patch_dynamic_fallbacks(env)
                if dyn_count < 4:
                    raise RuntimeError(f"{targets[key].name} 中仅匹配到 {dyn_count}/4 个动态回退字体")
            apply_font_material_fixes(env)
            data = env.file.save(packer="none")
            crc = expected_crc(targets[key].name)
            if crc is not None:
                data = forge_uncompressed(data, crc)
            atomic_write_bytes(targets[key], data)

        hud.update(84, "正在应用字体阴影优化与界面资源...", "Data/resources.assets & sharedassets0.assets")
        res_src = pack / "Data/resources.assets"
        if res_src.is_file():
            env_res = _unity_load(res_src)
            apply_font_material_fixes(env_res)
            atomic_write_bytes(targets["resources"], env_res.file.save())
        atomic_write_bytes(targets["sharedassets0"], patch_sharedassets0(targets["sharedassets0"]))

        prefab_paths = discover_tmp_font_bundles(gi.downloads_dir)
        modified_prefabs = patch_ui_prefab_bundles(
            prefab_paths,
            backup_dir=bdir,
            records=records,
            progress_cb=lambda idx, total, p: hud.update(
                88 + (idx / max(total, 1)) * 6.0,
                "正在全量扫描并清理界面/对局字体阴影...",
                f"({idx}/{total}) {p.name}",
            ),
        )

        hud.update(95, "正在重新签署应用签名与切换语言...", "codesign MTGA.app")
        codesign_app(gi)
        set_game_language_japanese()

        remote_sha = None
        if record_remote_sha:
            rem = fetch_remote_manifest()
            if rem:
                remote_sha = rem["sha256"]
        record_patched_state(gi, remote_sha, f"mac-pack:{pack.name}", modified_prefabs=modified_prefabs)
        prune_old_backups(keep_recent=2)
        hud.finish("汉化包安装完成！", f"已成功汉化《万智牌竞技场》{game_version(gi)}")
    except BaseException as exc:
        if records:
            rollback_records(records, gi)
        hud.fail("汉化安装失败（已自动回滚）", str(exc))
        raise


def _run_conversion_pipeline(
    zip_path: Path,
    targets: dict[str, Path],
    donor_dir: Path,
    prefab_paths: list[Path] | None = None,
    backup_dir: Path | None = None,
    records: list[tuple[Path, Path | None]] | None = None,
    hud: ProgressReporter | None = None,
) -> list[Path]:
    """Apply remote Windows localization zip onto target macOS files."""
    if hud:
        hud.update(45, "正在读取汉化包内容...", zip_path.name)
    with zipfile.ZipFile(zip_path) as zf:
        win_loc_bytes = zf.read("BepInEx/extras/Raw_ClientLocalization.mtga")
        win_card_bytes = zf.read("BepInEx/extras/Raw_CardDatabase.mtga")

    if hud:
        hud.update(56, "正在注入界面汉化文本...", targets["loc"].name)
    loc_changed, loc_map = inject_localization_db(win_loc_bytes, targets["loc"])
    log(f"界面文本注入更新 {loc_changed} 行，共有 {len(loc_map)} 条中文映射")

    if hud:
        hud.update(66, "正在注入牌面汉化文本...", targets["card"].name)
    card_changed = inject_card_db(win_card_bytes, targets["card"])
    log(f"卡牌文本注入更新 {card_changed} 行")
    cfg = load_config()
    extra_cnt = apply_card_extras(
        targets["card"],
        bool(cfg.get("show_card_meta")),
        bool(cfg.get("show_card_memo")),
        load_memo_map(),
    )
    if extra_cnt:
        log(f"已为 {extra_cnt} 张卡牌注入牌面系列/稀有度或自定义备注")

    for idx, key in enumerate(("field_font", "material_settings", "fonts")):
        pct = 74 + idx * 4
        if hud:
            hud.update(pct, "正在移植中文字体并修正校验...", targets[key].name)
        patched_bundle = patch_font_bundle(targets[key], key, donor_dir)
        atomic_write_bytes(targets[key], patched_bundle)

    if hud:
        hud.update(86, "正在同步早期界面文本与字体材质...", "resources.assets")
    patched_res = patch_resources_assets(targets["resources"], loc_map)
    atomic_write_bytes(targets["resources"], patched_res)

    if hud:
        hud.update(89, "正在修复系统简体中文动态字体回退...", "sharedassets0.assets")
    patched_s0 = patch_sharedassets0(targets["sharedassets0"])
    atomic_write_bytes(targets["sharedassets0"], patched_s0)

    if prefab_paths:
        return patch_ui_prefab_bundles(
            prefab_paths,
            backup_dir=backup_dir,
            records=records,
            progress_cb=(
                lambda idx, total, p: hud.update(
                    90 + (idx / max(total, 1)) * 4.5,
                    "正在全量扫描并清理界面/对局字体阴影...",
                    f"({idx}/{total}) {p.name}",
                )
            )
            if hud
            else None,
        )
    return []


def cmd_auto_update(gi: GameInstall, relaunch: bool, use_ui: bool, force: bool) -> None:
    if LOCK_FILE.exists():
        try:
            pid = int(LOCK_FILE.read_text().strip() or "0")
            if pid > 0:
                os.kill(pid, 0)
                raise SystemExit("已有另一个汉化更新任务正在运行")
        except (ValueError, OSError):
            pass
    ROOT.mkdir(parents=True, exist_ok=True)
    LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")

    hud = ProgressReporter(use_ui=use_ui)
    records: list[tuple[Path, Path | None]] = []
    try:
        hud.update(5, "正在检查游戏状态...", "若游戏正在运行将自动安全退出")
        stop_game()

        targets = current_target_files(gi)
        for k in ("loc", "card", "field_font", "material_settings", "fonts", "resources", "sharedassets0"):
            if k not in targets:
                raise RuntimeError(
                    f"未找到完整的游戏资源（缺少 {k}）。请先启动一次《万智牌竞技场》完成官方资源下载后再试。"
                )

        if not (DONOR_DIR / "donor_manifest.json").is_file():
            raise RuntimeError(f"缺少中文字体母本：{DONOR_DIR}")

        hud.update(10, "正在获取最新汉化版本信息...", REMOTE_VERSION_URL)
        remote = fetch_remote_manifest(timeout=10.0)
        if not remote:
            raise RuntimeError("无法连接汉化服务器（package.lenitatis.com），请检查网络或代理设置后重试。")

        hud.update(12, "正在从汉化服务器下载最新汉化包...", "准备连接腾讯云节点...")
        zip_path = download_remote_zip(
            remote["url"],
            remote["sha256"],
            progress_cb=lambda r, detail: hud.update(12 + r * 30.0, "正在下载最新汉化包...", detail),
        )

        prefab_paths = discover_tmp_font_bundles(gi.downloads_dir)

        hud.update(50, "正在备份当前游戏文件...", "保证更新失败时可完整回滚")
        bdir, records = backup_files(targets, f"auto-{datetime.now().strftime('%Y%m%d-%H%M%S')}")

        modified_prefabs = _run_conversion_pipeline(
            zip_path,
            targets,
            DONOR_DIR,
            prefab_paths=prefab_paths,
            backup_dir=bdir,
            records=records,
            hud=hud,
        )

        hud.update(95, "正在签署 MTGA.app 并自动设置游戏语言...", "codesign & ClientLanguage=ja-JP")
        codesign_app(gi)
        set_game_language_japanese()

        record_patched_state(gi, remote["sha256"], f"remote:{remote['sha256']}", modified_prefabs=modified_prefabs)
        prune_old_backups(keep_recent=2)

        if relaunch:
            hud.update(98, "正在重新打开《万智牌竞技场》...", "已自动切换为简体中文显示，无需手动设置")
            launch_game(gi)

        hud.finish("汉化更新完成！", f"当前版本 {game_version(gi)} 已汉化就绪")
        notify(f"《万智牌竞技场》{game_version(gi)} 汉化已更新完成！")
    except BaseException as exc:
        if records:
            rollback_records(records, gi)
        hud.fail("汉化更新失败（已自动回滚）", str(exc))
        raise
    finally:
        LOCK_FILE.unlink(missing_ok=True)


def cmd_apply_card_extras(gi: GameInstall, relaunch: bool = False) -> None:
    targets = current_target_files(gi)
    card_db = targets.get("card")
    if card_db is None or not card_db.is_file():
        raise SystemExit("未找到本地卡牌数据库 Raw_CardDatabase，请先启动一次游戏完成资源下载。")

    was_running = bool(mtga_pids())
    if was_running:
        stop_game()

    cfg = load_config()
    show_meta = bool(cfg.get("show_card_meta"))
    show_memo = bool(cfg.get("show_card_memo"))
    memo_map = load_memo_map()
    count = apply_card_extras(card_db, show_meta=show_meta, show_memo=show_memo, memo_map=memo_map)
    log(f"apply-card-extras 完成: show_meta={show_meta}, show_memo={show_memo}, updated={count}")

    if was_running or relaunch:
        launch_game(gi)


def cmd_rollback(gi: GameInstall, backup_dir_arg: str | None) -> None:
    if mtga_pids():
        stop_game()
    if backup_dir_arg:
        bdir = Path(backup_dir_arg).expanduser().resolve()
    else:
        candidates = sorted(BACKUPS_DIR.glob("official-*")) or sorted(BACKUPS_DIR.iterdir(), key=lambda p: p.stat().st_mtime)
        if not candidates:
            raise SystemExit("没有找到可还原的备份目录")
        bdir = candidates[0]
    paths_file = bdir / "backup_paths.json"
    if paths_file.is_file():
        mapping = json.loads(paths_file.read_text(encoding="utf-8"))
        for _, dest_str in mapping.items():
            dest = Path(dest_str)
            src = bdir / dest.name
            if src.is_file():
                atomic_write_bytes(dest, src.read_bytes())
                log(f"已还原：{dest}")
    else:
        targets = current_target_files(gi)
        for _, dest in targets.items():
            src = bdir / dest.name
            if src.is_file():
                atomic_write_bytes(dest, src.read_bytes())
                log(f"已还原：{dest}")
    codesign_app(gi)
    log("官方文件已还原并完成重签名。")


def downloads_settled(gi: GameInstall, quiet_seconds: float = 5.0) -> bool:
    """Return True only when official Manifest/Raw/Font downloads exist, aren't actively writing, and pass SQLite integrity."""
    dl = gi.downloads_dir
    if not dl.is_dir():
        return False
    for folder in (dl, dl / "Raw", dl / "AssetBundle"):
        if not folder.is_dir():
            return False
        try:
            for item in folder.iterdir():
                if item.name.endswith((".downloading", ".tmp", ".part")):
                    return False
        except OSError:
            return False

    manifests = latest_manifests(dl)
    if not manifests:
        return False

    targets = current_target_files(gi)
    for k in ("loc", "card", "field_font", "material_settings", "fonts", "resources", "sharedassets0"):
        if k not in targets:
            return False

    now = time.time()
    for p in [*manifests, targets["loc"], targets["card"], targets["field_font"], targets["material_settings"], targets["fonts"]]:
        try:
            if (now - p.stat().st_mtime) < quiet_seconds:
                return False
        except OSError:
            return False

    try:
        return sqlite_ok(targets["loc"]) and sqlite_ok(targets["card"])
    except sqlite3.Error:
        return False


def _prompt_user_update(reasons: list[str]) -> bool:
    reason_text = "；".join(reasons)
    msg = (
        f"检测到《万智牌竞技场》需要更新汉化：\n{reason_text}\n\n"
        "是否立即一键自动更新？（更新过程中会显示进度条，完成后自动重开游戏；"
        "若游戏界面正在下载官方补丁，请先等官方下载完成后再点更新）"
    )
    script = (
        "display dialog "
        + json.dumps(msg, ensure_ascii=False)
        + ' buttons {"稍后", "立即一键更新汉化"} default button "立即一键更新汉化" with title "万智牌汉化自动更新" giving up after 120'
    )
    res = subprocess.run(["osascript", "-e", script], text=True, capture_output=True)
    return "立即一键更新汉化" in (res.stdout or "")


def cmd_check_and_prompt(gi: GameInstall, relaunch: bool = False) -> None:
    info = check_update_status(gi, check_remote=True)
    if not info["needs_update"]:
        subprocess.run(
            [
                "osascript",
                "-e",
                f'display dialog {json.dumps(f"当前《万智牌竞技场》({info["version"]}) 已是最新简体中文汉化，无需更新。", ensure_ascii=False)} buttons {{"好"}} default button "好" with title "万智牌汉化"',
            ],
            check=False,
        )
        return
    if _prompt_user_update(info["reasons"]):
        cmd_auto_update(gi, relaunch=relaunch, use_ui=True, force=True)


def cmd_watch(gi: GameInstall) -> None:
    log(f"后台监听已启动：游戏目录={gi.game_dir} ({gi.launcher})")
    checked_pids: set[int] = set()
    pending_check_since: float | None = None
    last_manifest_sig: tuple[tuple[str, int, int], ...] = active_manifest_signature(gi.downloads_dir)
    dismissed_keys: set[tuple] = set()

    while True:
        try:
            current = mtga_pids()
            checked_pids &= current
            fresh = current - checked_pids
            if fresh:
                checked_pids |= fresh
                last_manifest_sig = active_manifest_signature(gi.downloads_dir)
                pending_check_since = time.monotonic()
            elif current:
                cur_sig = active_manifest_signature(gi.downloads_dir)
                if cur_sig != last_manifest_sig:
                    log("检测到官方 Manifest 资源清单发生变化，等待下载落盘稳定后再检查汉化...")
                    last_manifest_sig = cur_sig
                    pending_check_since = time.monotonic()
            else:
                pending_check_since = None

            if current and pending_check_since is not None:
                elapsed = time.monotonic() - pending_check_since
                version_changed = game_version(gi) != load_state().get("game_version")
                min_wait = 12.0 if version_changed else 1.5
                if elapsed >= min_wait and downloads_settled(gi, quiet_seconds=5.0):
                    pending_check_since = None
                    cur_sig = active_manifest_signature(gi.downloads_dir)
                    info = check_update_status(gi, check_remote=True)
                    if info["needs_update"]:
                        key = (info["version"], cur_sig, (info["remote"] or {}).get("sha256"))
                        if key not in dismissed_keys:
                            log(f"检测到需要更新汉化：{'；'.join(info['reasons'])}")
                            if _prompt_user_update(info["reasons"]):
                                subprocess.run(
                                    [
                                        str(VENV_PY if VENV_PY.exists() else sys.executable),
                                        str(Path(__file__).resolve()),
                                        "auto-update",
                                        "--relaunch",
                                        "--game-dir",
                                        str(gi.game_dir),
                                    ],
                                    check=False,
                                )
                                time.sleep(2.0)
                                checked_pids |= mtga_pids()
                                last_manifest_sig = active_manifest_signature(gi.downloads_dir)
                                pending_check_since = None
                                continue
                            dismissed_keys.add(key)
                    else:
                        log("检测到游戏运行/清单变化，汉化已是最新，保持静默")
        except Exception as exc:
            log(f"后台监听异常：{exc}")
        time.sleep(2.5)


def cmd_test_pipeline(official_dir: Path, tar_xz_path: Path | None) -> None:
    """End-to-end verification against a temporary sandbox copy of official files."""
    if not official_dir.is_dir():
        raise SystemExit(f"找不到官方备份目录：{official_dir}")

    with tempfile.TemporaryDirectory(prefix="mtga_pipeline_test_") as tmp_str:
        sandbox = Path(tmp_str)
        donor_dir = sandbox / "font_donor"
        if tar_xz_path and tar_xz_path.is_file():
            donor_dir.mkdir(parents=True, exist_ok=True)
            with tarfile.open(tar_xz_path, "r:xz") as tf:
                tf.extractall(donor_dir, filter="data")
        else:
            donor_dir = DONOR_DIR

        targets: dict[str, Path] = {}
        for key, prefix in (
            ("loc", "Raw_ClientLocalization_"),
            ("card", "Raw_CardDatabase_"),
            *FONT_BUNDLE_KEYS.items(),
        ):
            src = sorted(official_dir.glob(f"{prefix}*.mtga"))
            if not src:
                raise SystemExit(f"测试沙盒缺少：{prefix}")
            dst = sandbox / src[0].name
            shutil.copy2(src[0], dst)
            targets[key] = dst

        res_src = official_dir / "resources.assets"
        if not res_src.is_file():
            raise SystemExit("测试沙盒缺少 resources.assets")
        res_dst = sandbox / "resources.assets"
        shutil.copy2(res_src, res_dst)
        targets["resources"] = res_dst

        s0_src = official_dir / "sharedassets0.assets"
        if not s0_src.is_file():
            raise SystemExit("测试沙盒缺少 sharedassets0.assets")
        s0_dst = sandbox / "sharedassets0.assets"
        shutil.copy2(s0_src, s0_dst)
        targets["sharedassets0"] = s0_dst

        prefab_dsts: list[Path] = []
        for pat in (
            "Bucket_Prefab.VSScreenPrefab_0_*.mtga",
            "Bucket_UI.TimerPrefabs_0_*.mtga",
            "Bucket_Ability.BadgeView_0_*.mtga",
        ):
            hits = sorted(official_dir.glob(pat))
            if hits:
                dst = sandbox / hits[0].name
                shutil.copy2(hits[0], dst)
                prefab_dsts.append(dst)

        remote = fetch_remote_manifest(timeout=10.0)
        if not remote:
            raise SystemExit("无法请求 https://package.lenitatis.com/version.json")
        zip_path = download_remote_zip(remote["url"], remote["sha256"])

        # Verify official card DB starts non-Chinese before patching
        assert not card_db_looks_chinese(targets["card"]), "expected pristine official card DB before patching"

        _run_conversion_pipeline(zip_path, targets, donor_dir, prefab_paths=prefab_dsts, hud=None)

        # Assertions
        assert sqlite_ok(targets["loc"]), "loc quick_check failed"
        assert looks_chinese(targets["loc"]), "loc looks_chinese failed"
        assert enus_cjk_rows(targets["loc"]) <= ENUS_CJK_LIMIT, "enUS corrupted"
        assert sqlite_ok(targets["card"]), "card quick_check failed"
        assert card_db_looks_chinese(targets["card"]), "card_db_looks_chinese failed after injection"
        con_c = connect_ro(targets["card"])
        f1_zh = sum(
            1
            for (t,) in con_c.execute("SELECT Loc FROM Localizations_jaJP WHERE Formatted=1")
            if is_chinese_text(t)
        )
        f1_total = con_c.execute("SELECT COUNT(*) FROM Localizations_jaJP WHERE Formatted=1").fetchone()[0]
        con_c.close()
        assert f1_zh > 60000, f"Formatted=1 Chinese count too low: {f1_zh}/{f1_total}"

        for key in ("field_font", "material_settings", "fonts"):
            p = targets[key]
            crc = expected_crc(p.name)
            assert crc is not None
            assert unity_crc(p.read_bytes()) == crc, f"{p.name} CRC mismatch"
            ev_b = _unity_load(p)
            if key == "field_font":
                mb_names = {_monobehaviour_name(o) for o in ev_b.objects if o.type.name == "MonoBehaviour"}
                assert "Font_Default_JP" in mb_names, f"_monobehaviour_name failed on field_font: {mb_names}"
            elif key == "fonts":
                mb_names = {_monobehaviour_name(o) for o in ev_b.objects if o.type.name == "MonoBehaviour"}
                assert "Font_Title_USERNAME" in mb_names, f"_monobehaviour_name failed on fonts: {mb_names}"

        env_r = _unity_load(targets["resources"])
        loc_lib_cjk = 0
        for obj in env_r.objects:
            if obj.type.name == "TextAsset":
                ta = obj.read()
                if getattr(ta, "m_Name", "") == "LocLibraryData":
                    txt = ta.m_Script.decode("utf-8") if isinstance(ta.m_Script, bytes) else ta.m_Script
                    data = json.loads(txt)
                    assert len(data) > 500
                    loc_lib_cjk = len(CJK_RE.findall(txt))
                    break
        assert loc_lib_cjk > 10000, f"LocLibraryData CJK count too low: {loc_lib_cjk}"

        for label, check_path in [("sharedassets0.assets", targets["sharedassets0"]), ("Fonts bundle", targets["fonts"])]:
            env_chk = _unity_load(check_path)
            found_dyn = 0
            for obj in env_chk.objects:
                if obj.type.name != "MonoBehaviour":
                    continue
                raw = obj.get_raw_data()
                if len(raw) < 36:
                    continue
                nlen = struct.unpack_from("<I", raw, 28)[0]
                if 0 < nlen < 100 and 32 + nlen <= len(raw):
                    nm = raw[32 : 32 + nlen].decode("utf-8", errors="ignore")
                    if nm in DYNAMIC_FALLBACK_SPECS:
                        assert b"Hiragino Sans GB" in raw, f"{label} {nm} missing Hiragino Sans GB"
                        found_dyn += 1
            assert found_dyn == 4, f"{label} only had {found_dyn}/4 Hiragino fallbacks"

        for vp in prefab_dsts:
            crc = expected_crc(vp.name)
            assert crc is not None
            assert unity_crc(vp.read_bytes()) == crc, f"{vp.name} CRC mismatch"
            ev = _unity_load(vp)
            mats = {o.read().m_Name: dict(o.read().m_SavedProperties.m_Floats) for o in ev.objects if o.type.name == "Material"}
            if "VSScreenPrefab" in vp.name:
                assert mats["Font_Title - GlowOrange"]["_GlowOuter"] == 0.0
                assert mats["Font_Title - GlowOrange"]["_GlowPower"] == 0.0
                u = mats["Font_Title_USERNAME - Drop Shadow"]
                assert u["_TextureWidth"] == 2048.0 and u["_GradientScale"] == 5.0
                assert u["_UnderlayOffsetX"] == 0.0 and u["_UnderlayOffsetY"] == 0.0
            elif "TimerPrefabs" in vp.name or "BadgeView" in vp.name:
                g = mats["Font_Title - GlowOrange"]
                assert g["_GlowOuter"] == 0.0 and g["_GlowPower"] == 0.0 and g["_TextureWidth"] == 2048.0

        # Also test reversible card meta (ArtistCredit) + memo (FlavorTextId) injection & strip rollback in sandbox DB
        sample_memo = {"lightning bolt": "测试直伤备注"}
        injected_cnt = apply_card_extras(targets["card"], show_meta=True, show_memo=True, memo_map=sample_memo)
        assert injected_cnt > 20000, f"apply_card_extras too small: {injected_cnt}"
        assert sqlite_ok(targets["card"]), "card quick_check failed after apply_card_extras"
        con_e = connect_ro(targets["card"])
        bolt_row = con_e.execute(
            """
            SELECT c.ArtistCredit, c.AbilityIds, fl.Loc
            FROM Cards c
            JOIN Localizations_enUS en ON en.LocId = c.TitleId AND en.Formatted = 1
            LEFT JOIN Localizations_jaJP fl ON fl.LocId = c.FlavorTextId AND fl.Formatted = 1
            WHERE en.Loc = 'Lightning Bolt' AND c.IsToken = 0 LIMIT 1
            """
        ).fetchone()
        con_e.close()
        assert bolt_row and " · " in (bolt_row[0] or ""), f"unexpected bolt ArtistCredit: {bolt_row}"
        assert bolt_row[2] and "备注：测试直伤备注" in bolt_row[2], f"unexpected bolt memo flavor: {bolt_row}"

        restored_cnt = strip_card_extras(targets["card"])
        assert restored_cnt > 20000, f"strip_card_extras restore count too small: {restored_cnt}"
        con_s = connect_ro(targets["card"])
        leftover_ja = con_s.execute("SELECT COUNT(*) FROM Localizations_jaJP WHERE LocId >= ?", (SYNTH_LOC_ID_BASE,)).fetchone()[0]
        leftover_en = con_s.execute("SELECT COUNT(*) FROM Localizations_enUS WHERE LocId >= ?", (SYNTH_LOC_ID_BASE,)).fetchone()[0]
        bolt_restored = con_s.execute(
            """
            SELECT c.ArtistCredit FROM Cards c
            JOIN Localizations_enUS en ON en.LocId = c.TitleId AND en.Formatted = 1
            WHERE en.Loc = 'Lightning Bolt' AND c.IsToken = 0 LIMIT 1
            """
        ).fetchone()
        con_s.close()
        assert leftover_ja == 0 and leftover_en == 0, f"leftover synthetic LocIds after strip: ja={leftover_ja}, en={leftover_en}"
        assert bolt_restored and " · " not in (bolt_restored[0] or ""), f"ArtistCredit not restored: {bolt_restored}"

        print(
            f"PIPELINE TEST PASSED: remote_sha256={remote['sha256']}, "
            f"card_f1_zh={f1_zh}/{f1_total}, loc_lib_cjk={loc_lib_cjk}, "
            f"card_extras_roundtrip={injected_cnt}->{restored_cnt}, all bundle CRCs + dynamic Chinese fallbacks + prefab glow/shadow cleanup verified."
        )


def main(argv: list[str]) -> None:
    if len(argv) < 2:
        raise SystemExit(
            "用法: status | build-donor | install-mac-pack | auto-update | watch | check-and-prompt | rollback | test-pipeline"
        )
    cmd = argv[1]
    args = argv[2:]

    def pop_opt(flag: str) -> str | None:
        if flag in args:
            idx = args.index(flag)
            val = args[idx + 1]
            del args[idx : idx + 2]
            return val
        return None

    def pop_flag(flag: str) -> bool:
        if flag in args:
            args.remove(flag)
            return True
        return False

    game_dir_arg = pop_opt("--game-dir")
    tar_xz_arg = pop_opt("--tar-xz")
    use_ui = not pop_flag("--no-ui")
    relaunch = pop_flag("--relaunch")
    force = pop_flag("--force")
    record_remote_sha = pop_flag("--record-remote-sha")

    if cmd == "build-donor":
        if len(args) < 3:
            raise SystemExit("用法: build-donor <mac_pack_dir> <official_dir> <out_donor_dir> [--tar-xz <file>]")
        build_font_donor(
            Path(args[0]).expanduser().resolve(),
            Path(args[1]).expanduser().resolve(),
            Path(args[2]).expanduser().resolve(),
            Path(tar_xz_arg).expanduser().resolve() if tar_xz_arg else None,
        )
        return

    if cmd == "test-pipeline":
        off_dir = Path(args[0]).expanduser().resolve() if args else (BACKUPS_DIR / "official-2026.65.20")
        cmd_test_pipeline(off_dir, Path(tar_xz_arg).expanduser().resolve() if tar_xz_arg else None)
        return

    gi = resolve_game(game_dir_arg, interactive=(cmd not in ("watch", "status")))

    if cmd == "status":
        cmd_status(gi)
    elif cmd == "install-mac-pack":
        if not args:
            raise SystemExit("用法: install-mac-pack <mac_pack_dir> [--record-remote-sha] [--no-ui]")
        cmd_install_mac_pack(gi, Path(args[0]), record_remote_sha=record_remote_sha, use_ui=use_ui)
    elif cmd == "auto-update":
        cmd_auto_update(gi, relaunch=relaunch, use_ui=use_ui, force=force)
    elif cmd == "watch":
        cmd_watch(gi)
    elif cmd == "check-and-prompt":
        cmd_check_and_prompt(gi, relaunch=relaunch)
    elif cmd == "apply-card-extras":
        cmd_apply_card_extras(gi, relaunch=relaunch)
    elif cmd == "rollback":
        cmd_rollback(gi, args[0] if args else None)
    else:
        raise SystemExit(f"未知命令：{cmd}")


if __name__ == "__main__":
    main(sys.argv)
