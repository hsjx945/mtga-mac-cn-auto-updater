#!/usr/bin/env python3
"""MTGA macOS 简体中文助手后台引擎：
1. 监听 ~/Library/Logs/Wizards Of The Coast/MTGA/Player.log，实现 17Lands 轮抽实时评分悬浮窗与断线提醒。
2. 提供剪贴板卡表「中文 <-> 英文」一键互转。
3. 接收原生 macOS 菜单栏 (mtga_helper_ui) 的配置切换指令，触发卡牌系列/稀有度/备注注入与刷新。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mtga_auto_cn as core

HOME = Path.home()
PLAYER_LOG_PATH = HOME / "Library/Logs/Wizards Of The Coast/MTGA/Player.log"
CACHE_17LANDS_DIR = core.CACHE_DIR / "17lands"
ASSISTANT_LOG = core.ROOT / "assistant.log"
MEMO_TEMPLATE_PATHS = [
    core.ROOT / "memo.json.template",
    Path(__file__).resolve().parent.parent / "assets/memo.json.template",
]

COLOR_NUM_MAP = {"1": "W", "2": "U", "3": "B", "4": "R", "5": "G"}
WUBRG_ORDER = "WUBRG"
COLOR_PAIR_CN = {
    "": "全色组",
    "W": "纯白 (W)",
    "U": "纯蓝 (U)",
    "B": "纯黑 (B)",
    "R": "纯红 (R)",
    "G": "纯绿 (G)",
    "WU": "蓝白 (WU)",
    "WB": "黑白 (WB)",
    "WR": "红白 (WR)",
    "WG": "绿白 (WG)",
    "UB": "蓝黑 (UB)",
    "UR": "红蓝 (UR)",
    "UG": "蓝绿 (UG)",
    "BR": "红黑 (BR)",
    "BG": "黑绿 (BG)",
    "RG": "红绿 (RG)",
}

RARITY_SHORT = {0: "特殊", 1: "地", 2: "普通", 3: "非凡", 4: "稀有", 5: "秘稀"}

DECK_HEADERS_TO_EN = {
    "套牌": "Deck",
    "牌组": "Deck",
    "主牌": "Deck",
    "备牌": "Sideboard",
    "指挥官": "Commander",
    "行侣": "Companion",
    "关于": "About",
}
DECK_HEADERS_TO_ZH = {
    "Deck": "套牌",
    "Sideboard": "备牌",
    "Commander": "指挥官",
    "Companion": "行侣",
    "About": "关于",
}
DECK_LINE_RE = re.compile(r"^(\s*)(\d+)\s+(.+?)(?:\s+\(([A-Za-z0-9]+)\)\s+([A-Za-z0-9\-]+))?\s*$")

DISCONNECT_PATTERNS = (
    "MatchDoorConnectionState",
    "SocketException",
    "ConnectionLost",
    "Disconnected from",
    "Attempting to reconnect",
    "GREConnection",
)


def alog(msg: str) -> None:
    core.ROOT.mkdir(parents=True, exist_ok=True)
    try:
        with ASSISTANT_LOG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def normalize_card_name(name: str) -> str:
    s = core.TAG_RE.sub("", name or "")
    s = s.replace("///", "//")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def canonical_wubrg(colors: str) -> str:
    chars = {c for c in colors.upper() if c in WUBRG_ORDER}
    return "".join(c for c in WUBRG_ORDER if c in chars)


def _format_rating_fields(
    overall: dict | None,
    pair: dict | None,
    base_overall: dict[str, float],
    base_pair: dict[str, float],
    min_games: int,
    advanced: bool,
) -> dict:
    games = int((overall or {}).get("ever_drawn_game_count") or 0)
    gihwr = (overall or {}).get("ever_drawn_win_rate")
    iwd = (overall or {}).get("drawn_improvement_win_rate")
    ata = (overall or {}).get("avg_pick")

    low_sample = games < min_games or gihwr is None

    def cmp_high(val: float | None, avg: float | None, is_low: bool) -> str:
        if val is None or is_low or avg is None:
            return "neutral"
        if val >= avg + 0.002:
            return "good"
        if val <= avg - 0.002:
            return "bad"
        return "neutral"

    def cmp_low(val: float | None, avg: float | None, is_low: bool) -> str:
        if val is None or is_low or avg is None:
            return "neutral"
        if val <= avg - 0.15:
            return "good"
        if val >= avg + 0.15:
            return "bad"
        return "neutral"

    p_games = int((pair or {}).get("ever_drawn_game_count") or 0) if pair else 0
    p_gihwr = (pair or {}).get("ever_drawn_win_rate") if pair else None
    p_low = p_games < max(50, min_games // 2) or p_gihwr is None

    if low_sample:
        gihwr_str = f"{gihwr * 100:.1f}%?" if gihwr is not None else "暂无"
        iwd_str = f"{iwd * 100:+.1f}%?" if iwd is not None else "-"
        ata_str = f"{ata:.1f}" if ata is not None else "-"
    else:
        gihwr_str = f"{gihwr * 100:.1f}%"
        iwd_str = f"{iwd * 100:+.1f}%" if iwd is not None else "-"
        ata_str = f"{ata:.1f}" if ata is not None else "-"

    pair_gihwr_str = ""
    if advanced and pair is not None:
        if p_gihwr is not None:
            pair_gihwr_str = f"{p_gihwr * 100:.1f}%" + ("?" if p_low else "")
        else:
            pair_gihwr_str = "-"

    return {
        "games": games,
        "low_sample": bool(low_sample),
        "gihwr": float(gihwr) if gihwr is not None else None,
        "gihwr_str": gihwr_str,
        "gihwr_cmp": cmp_high(gihwr, base_overall.get("avg_gihwr"), low_sample),
        "pair_games": p_games,
        "pair_gihwr": float(p_gihwr) if p_gihwr is not None else None,
        "pair_gihwr_str": pair_gihwr_str,
        "pair_gihwr_cmp": cmp_high(p_gihwr, base_pair.get("avg_gihwr"), p_low) if pair else "neutral",
        "iwd": float(iwd) if iwd is not None else None,
        "iwd_str": iwd_str,
        "iwd_cmp": cmp_high(iwd, base_overall.get("avg_iwd"), low_sample),
        "ata": float(ata) if ata is not None else None,
        "ata_str": ata_str,
        "ata_cmp": cmp_low(ata, base_overall.get("avg_ata"), low_sample),
    }


class CardDBIndex:
    """In-memory index over active MTGA Raw_CardDatabase_*.mtga."""

    def __init__(self) -> None:
        self.db_path: Path | None = None
        self.db_mtime: float = 0.0
        self._last_find_ts: float = 0.0
        self.by_grp_id: dict[int, dict] = {}
        self.zh_to_en: dict[str, str] = {}
        self.en_to_zh: dict[str, str] = {}
        self.en_canonical: dict[str, str] = {}

    def _find_db_path(self) -> Path | None:
        now = time.monotonic()
        if self.db_path and self.db_path.is_file() and (now - self._last_find_ts) < 3.0:
            return self.db_path
        try:
            gi = core.resolve_game(interactive=False)
            p = core.resolve_manifest_file(gi.downloads_dir, "Raw", "Raw_CardDatabase_")
            if p and p.is_file():
                self._last_find_ts = now
                return p
        except SystemExit:
            pass
        return None

    def ensure_loaded(self, force_path: Path | None = None) -> bool:
        path = force_path or self._find_db_path()
        if path is None or not path.is_file():
            return False
        mtime = path.stat().st_mtime
        if self.db_path == path and self.db_mtime == mtime and self.by_grp_id:
            return True

        con = core.connect_ro(path)
        try:
            rows = con.execute(
                """
                SELECT c.GrpId, c.ExpansionCode, c.Rarity, c.CollectorNumber, c.Colors, c.IsPrimaryCard,
                       COALESCE(en.Loc, ''), COALESCE(ja.Loc, '')
                FROM Cards c
                LEFT JOIN Localizations_enUS en ON en.LocId = c.TitleId AND en.Formatted = 1
                LEFT JOIN Localizations_jaJP ja ON ja.LocId = c.TitleId AND ja.Formatted = 1
                WHERE c.IsToken = 0
                """
            ).fetchall()
        finally:
            con.close()

        by_grp: dict[int, dict] = {}
        zh_to_en: dict[str, str] = {}
        en_to_zh: dict[str, str] = {}
        en_canon: dict[str, str] = {}

        # Sort so IsPrimaryCard=1 wins ties
        rows_sorted = sorted(rows, key=lambda r: int(r[5] or 0), reverse=True)
        for grp_id, exp_code, rarity, col_num, colors_raw, _is_primary, en_raw, ja_raw in rows_sorted:
            en_clean = normalize_card_name(en_raw)
            ja_clean = normalize_card_name(ja_raw) or en_clean
            color_letters = canonical_wubrg(
                "".join(COLOR_NUM_MAP.get(tok.strip(), "") for tok in str(colors_raw or "").split(","))
            )
            by_grp[int(grp_id)] = {
                "grp_id": int(grp_id),
                "en_name": en_clean,
                "zh_name": ja_clean,
                "expansion": (exp_code or "").strip(),
                "rarity": int(rarity or 0),
                "rarity_short": RARITY_SHORT.get(int(rarity or 0), "?"),
                "rarity_cn": core.RARITY_CN.get(int(rarity or 0), "?"),
                "collector_number": (col_num or "").strip(),
                "colors": color_letters,
            }
            if en_clean:
                en_key = en_clean.lower()
                en_canon.setdefault(en_key, en_clean)
                if ja_clean:
                    en_to_zh.setdefault(en_key, ja_clean)
                    zh_to_en.setdefault(ja_clean, en_clean)
                    zh_to_en.setdefault(ja_clean.lower(), en_clean)
                    # Also index half-width vs full-width slash variants
                    if "//" in ja_clean:
                        zh_to_en.setdefault(ja_clean.replace("//", "///"), en_clean)
                    if "//" in en_clean:
                        en_canon.setdefault(en_clean.replace("//", "///").lower(), en_clean)
                        en_to_zh.setdefault(en_clean.replace("//", "///").lower(), ja_clean)

        self.db_path = path
        self.db_mtime = mtime
        self.by_grp_id = by_grp
        self.zh_to_en = zh_to_en
        self.en_to_zh = en_to_zh
        self.en_canonical = en_canon
        return True

    def lookup_grp(self, grp_id: int) -> dict | None:
        self.ensure_loaded()
        return self.by_grp_id.get(int(grp_id))


def convert_decklist_text(text: str, direction: str, db_index: CardDBIndex) -> tuple[str, int, int]:
    """Convert decklist text between Simplified Chinese and English."""
    db_index.ensure_loaded()
    out_lines: list[str] = []
    converted = 0
    total_cards = 0

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if direction == "to-en" and stripped in DECK_HEADERS_TO_EN:
            out_lines.append(DECK_HEADERS_TO_EN[stripped])
            continue
        if direction == "to-zh" and stripped in DECK_HEADERS_TO_ZH:
            out_lines.append(DECK_HEADERS_TO_ZH[stripped])
            continue

        m = DECK_LINE_RE.match(raw_line)
        if not m:
            out_lines.append(raw_line)
            continue

        indent, qty, raw_name, set_code, col_num = m.groups()
        norm = normalize_card_name(raw_name)
        total_cards += 1
        target_name = None

        if direction == "to-en":
            target_name = (
                db_index.zh_to_en.get(norm)
                or db_index.zh_to_en.get(norm.lower())
                or db_index.en_canonical.get(norm.lower())
            )
        else:
            target_name = db_index.en_to_zh.get(norm.lower())
            if not target_name and norm in db_index.zh_to_en:
                target_name = norm

        if target_name and target_name != raw_name.strip():
            converted += 1
            final_name = target_name
        else:
            final_name = raw_name.strip()

        suffix = f" ({set_code}) {col_num}" if (set_code and col_num) else ""
        out_lines.append(f"{indent}{qty} {final_name}{suffix}")

    trailing_nl = "\n" if text.endswith("\n") else ""
    return "\n".join(out_lines) + trailing_nl, converted, total_cards


def cmd_convert_deck(direction: str) -> None:
    if direction not in ("to-en", "to-zh"):
        raise SystemExit("用法: convert-deck <to-en|to-zh>")
    res = subprocess.run(["pbpaste"], text=True, capture_output=True)
    src_text = res.stdout or ""
    if not src_text.strip():
        core.notify("剪贴板为空，请先复制游戏内导出的卡表文本。")
        return

    db = CardDBIndex()
    if not db.ensure_loaded():
        core.notify("未找到本地卡牌库 Raw_CardDatabase，无法转换卡表。")
        return

    converted_text, converted_cnt, total_cards = convert_decklist_text(src_text, direction, db)
    if total_cards == 0:
        core.notify("剪贴板中未识别到有效的卡表格式（示例：4 闪电击）。")
        return

    subprocess.run(["pbcopy"], input=converted_text, text=True, check=False)
    label = "英文" if direction == "to-en" else "简体中文"
    core.notify(f"剪贴板卡表已转为{label}（匹配 {converted_cnt}/{total_cards} 条）")


class SeventeenLandsClient:
    """Fetches and caches 17Lands limited card statistics."""

    TTL_SECONDS = 12 * 3600

    def __init__(self, cache_dir: Path = CACHE_17LANDS_DIR) -> None:
        self.cache_dir = cache_dir
        self._mem: dict[tuple[str, str, str, str], list[dict]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def map_format(raw_event_type: str, always_premier: bool) -> str:
        et = (raw_event_type or "").strip()
        if always_premier and et in ("QuickDraft", "BotDraft", "MWM", "Draft"):
            return "PremierDraft"
        if et == "BotDraft":
            return "QuickDraft"
        if et in ("PremierDraft", "TradDraft", "QuickDraft", "PickTwoDraft", "Sealed", "TradSealed"):
            return et
        if "PickTwo" in et:
            return "PickTwoDraft"
        if "Trad" in et:
            return "TradDraft"
        if "Quick" in et or "Bot" in et:
            return "QuickDraft"
        return "PremierDraft"

    def _cache_path(self, exp: str, fmt: str, user_group: str, colors: str) -> Path:
        ug = user_group or "all"
        cl = colors or "all"
        safe_exp = re.sub(r"[^A-Za-z0-9_-]", "", exp)
        safe_fmt = re.sub(r"[^A-Za-z0-9_-]", "", fmt)
        return self.cache_dir / f"{safe_exp}_{safe_fmt}_{ug}_{cl}.json"

    def _fetch_http(self, url: str) -> list[dict]:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "MTGA-Mac-CN-Assistant/1.1.0",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            return payload["data"]
        if isinstance(payload, list):
            return payload
        return []

    def get_card_ratings(
        self,
        expansion: str,
        raw_event_type: str,
        always_premier: bool = True,
        user_group: str = "all",
        colors: str = "",
    ) -> tuple[list[dict], str, str | None]:
        """Returns (rows, resolved_format, warning_message_or_none)."""
        fmt = self.map_format(raw_event_type, always_premier)
        exp = expansion.strip().upper()
        cl = canonical_wubrg(colors) if colors else ""
        # Empirically verified on 17lands.com/api/card_data:
        # user_group (top/middle/bottom) cannot be combined with colors=... (returns []).
        ug = user_group.lower() if (user_group and user_group.lower() in ("top", "middle", "bottom") and not cl) else "all"

        key = (exp, fmt, ug, cl)
        with self._lock:
            if key in self._mem:
                return self._mem[key], fmt, None

        cpath = self._cache_path(exp, fmt, ug, cl)
        if cpath.is_file() and (time.time() - cpath.stat().st_mtime) < self.TTL_SECONDS:
            try:
                rows = json.loads(cpath.read_text(encoding="utf-8"))
                if isinstance(rows, list):
                    with self._lock:
                        self._mem[key] = rows
                    return rows, fmt, None
            except (OSError, json.JSONDecodeError):
                pass

        params = {
            "expansion": exp,
            "event_type": fmt,
            "time_period": "ALL_TIME",
        }
        if ug != "all":
            params["user_group"] = ug
        if cl:
            params["colors"] = cl
        url = "https://www.17lands.com/api/card_data?" + urllib.parse.urlencode(params)

        rows: list[dict] = []
        warning: str | None = None
        try:
            rows = self._fetch_http(url)
            if not rows and fmt == "PickTwoDraft":
                # Fallback if 17Lands doesn't have PickTwo data for an older set
                params["event_type"] = "PremierDraft"
                rows = self._fetch_http("https://www.17lands.com/api/card_data?" + urllib.parse.urlencode(params))
                if rows:
                    warning = f"17Lands 暂无 {exp} PickTwo 数据，已回退显示 PremierDraft"
            if not rows:
                fb_params = {"expansion": exp, "format": fmt, "start_date": "2020-01-01", "end_date": "2030-12-31"}
                if cl:
                    fb_params["colors"] = cl
                rows = self._fetch_http("https://www.17lands.com/card_ratings/data?" + urllib.parse.urlencode(fb_params))
        except Exception as exc:
            alog(f"17Lands 请求失败 ({url}): {exc}")
            if cpath.is_file():
                try:
                    rows = json.loads(cpath.read_text(encoding="utf-8"))
                    warning = "网络请求 17Lands 超时，当前显示本地缓存数据"
                except (OSError, json.JSONDecodeError):
                    rows = []
            if not rows:
                warning = f"连接 17Lands 失败：{exc}"

        if rows:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = cpath.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, cpath)
            with self._lock:
                self._mem[key] = rows

        return rows, fmt, warning


def _index_ratings(rows: list[dict], min_games: int) -> tuple[dict[int, dict], dict[str, dict], dict[str, float]]:
    by_id: dict[int, dict] = {}
    by_name: dict[str, dict] = {}
    gihwr_vals: list[float] = []
    iwd_vals: list[float] = []
    ata_vals: list[float] = []

    for row in rows:
        mid = row.get("mtga_id")
        if mid is not None:
            by_id[int(mid)] = row
        nm = normalize_card_name(str(row.get("name", ""))).lower()
        if nm:
            by_name[nm] = row

        games = int(row.get("ever_drawn_game_count") or 0)
        if games >= min_games:
            if row.get("ever_drawn_win_rate") is not None:
                gihwr_vals.append(float(row["ever_drawn_win_rate"]))
            if row.get("drawn_improvement_win_rate") is not None:
                iwd_vals.append(float(row["drawn_improvement_win_rate"]))
            if row.get("avg_pick") is not None:
                ata_vals.append(float(row["avg_pick"]))

    # Fallback baseline if threshold filtered everything out (e.g. brand-new set on day 1)
    if not gihwr_vals:
        for row in rows:
            if row.get("ever_drawn_win_rate") is not None:
                gihwr_vals.append(float(row["ever_drawn_win_rate"]))
            if row.get("drawn_improvement_win_rate") is not None:
                iwd_vals.append(float(row["drawn_improvement_win_rate"]))
            if row.get("avg_pick") is not None:
                ata_vals.append(float(row["avg_pick"]))

    baseline = {
        "avg_gihwr": sum(gihwr_vals) / len(gihwr_vals) if gihwr_vals else None,
        "avg_iwd": sum(iwd_vals) / len(iwd_vals) if iwd_vals else None,
        "avg_ata": sum(ata_vals) / len(ata_vals) if ata_vals else None,
    }
    return by_id, by_name, {k: v for k, v in baseline.items() if v is not None}


def infer_color_pair(picked_grp_ids: list[int], db_index: CardDBIndex) -> str:
    counts: Counter[str] = Counter()
    colored_picks = 0
    for gid in picked_grp_ids:
        info = db_index.lookup_grp(gid)
        if not info:
            continue
        cols = info.get("colors", "")
        if cols:
            colored_picks += 1
            for ch in cols:
                counts[ch] += 1
    if colored_picks < 3 or not counts:
        return ""
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], WUBRG_ORDER.index(kv[0])))
    first_c, first_n = ranked[0]
    chosen = first_c
    if len(ranked) >= 2:
        second_c, second_n = ranked[1]
        if second_n >= 2 or second_n >= first_n * 0.25:
            chosen += second_c
    return canonical_wubrg(chosen)


def build_pack_payload(
    expansion: str,
    raw_event_type: str,
    pack_num: int,
    pick_num: int,
    pack_grp_ids: list[int],
    picked_grp_ids: list[int],
    color_override: str,
    cfg: dict,
    db_index: CardDBIndex,
    client: SeventeenLandsClient,
    memo_map: dict[str, str],
    detailed_logs_enabled: bool | None = None,
) -> dict:
    db_index.ensure_loaded()
    advanced = bool(cfg.get("draft_advanced_rating", True))
    always_premier = bool(cfg.get("draft_always_premier", True))
    user_group = str(cfg.get("draft_user_skill_level", "all"))
    min_games = int(cfg.get("draft_min_games", 200))

    overall_rows, resolved_fmt, warn1 = client.get_card_ratings(
        expansion=expansion,
        raw_event_type=raw_event_type,
        always_premier=always_premier,
        user_group=user_group,
        colors="",
    )
    overall_by_id, overall_by_name, base_overall = _index_ratings(overall_rows, min_games)

    inferred = infer_color_pair(picked_grp_ids, db_index)
    if color_override == "ALL":
        effective_colors = ""
    elif color_override and color_override != "AUTO":
        effective_colors = canonical_wubrg(color_override)
    else:
        effective_colors = inferred

    pair_by_id: dict[int, dict] = {}
    pair_by_name: dict[str, dict] = {}
    base_pair: dict[str, float] = {}
    warn2 = None
    if advanced and effective_colors:
        pair_rows, _, warn2 = client.get_card_ratings(
            expansion=expansion,
            raw_event_type=raw_event_type,
            always_premier=always_premier,
            user_group="all",
            colors=effective_colors,
        )
        pair_by_id, pair_by_name, base_pair = _index_ratings(pair_rows, max(50, min_games // 2))

    cards_out: list[dict] = []
    for gid in pack_grp_ids:
        cinfo = db_index.lookup_grp(gid) or {
            "grp_id": int(gid),
            "en_name": f"Card #{gid}",
            "zh_name": f"未知卡牌 #{gid}",
            "expansion": expansion,
            "rarity": 0,
            "rarity_short": "?",
            "rarity_cn": "?",
            "collector_number": "",
            "colors": "",
        }
        en_key = normalize_card_name(cinfo["en_name"]).lower()
        zh_key = normalize_card_name(cinfo["zh_name"]).lower()
        ov = overall_by_id.get(int(gid)) or overall_by_name.get(en_key)
        pr = (pair_by_id.get(int(gid)) or pair_by_name.get(en_key)) if (advanced and effective_colors) else None

        stats = _format_rating_fields(ov, pr, base_overall, base_pair, min_games, advanced)
        memo_txt = memo_map.get(en_key) or memo_map.get(zh_key) or ""
        cards_out.append(
            {
                "grp_id": int(gid),
                "zh_name": cinfo["zh_name"],
                "en_name": cinfo["en_name"],
                "rarity": cinfo["rarity"],
                "rarity_short": cinfo["rarity_short"],
                "rarity_cn": cinfo["rarity_cn"],
                "collector_number": cinfo["collector_number"],
                "expansion": cinfo["expansion"] or expansion,
                "colors": cinfo["colors"] or "-",
                "memo": memo_txt,
                **stats,
            }
        )

    def sort_key(item: dict) -> tuple:
        primary = item["pair_gihwr"] if (advanced and effective_colors and item.get("pair_gihwr") is not None) else item.get("gihwr")
        has_score = primary is not None
        return (
            1 if (has_score and not item["low_sample"]) else (0 if has_score else -1),
            primary if primary is not None else -1.0,
            item["iwd"] if item.get("iwd") is not None else -1.0,
        )

    cards_out.sort(key=sort_key, reverse=True)

    warnings_list = []
    if detailed_logs_enabled is False:
        warnings_list.append("检测到 MTGA 详细日志未开启：请在游戏「设置 → 账号」中勾选「详细日志（插件支持）」，否则无法自动识别轮抽包。")
    for w in (warn1, warn2):
        if w and w not in warnings_list:
            warnings_list.append(w)

    fmt_cn = {
        "PremierDraft": "真人轮抓",
        "TradDraft": "传统轮抓",
        "QuickDraft": "快速轮抓",
        "PickTwoDraft": "选二轮抓",
    }.get(resolved_fmt, resolved_fmt)

    avg_g = base_overall.get("avg_gihwr")
    avg_i = base_overall.get("avg_iwd")
    avg_a = base_overall.get("avg_ata")
    baseline_str = (
        f"系列均值: GIHWR {avg_g * 100:.1f}% | IWD {avg_i * 100:+.1f}% | ATA {avg_a:.1f}"
        if (avg_g is not None and avg_i is not None and avg_a is not None)
        else "数据来源: 17Lands.com"
    )
    if inferred and color_override in ("", "AUTO"):
        color_badge = f"自动推断色组: {COLOR_PAIR_CN.get(inferred, inferred)}（已选 {len(picked_grp_ids)} 张）"
    elif effective_colors:
        color_badge = f"当前筛选色组: {COLOR_PAIR_CN.get(effective_colors, effective_colors)}"
    else:
        color_badge = f"全色组统计（已选 {len(picked_grp_ids)} 张）"

    return {
        "type": "draft_pack",
        "expansion": expansion,
        "format": resolved_fmt,
        "format_cn": fmt_cn,
        "pack_num": pack_num,
        "pick_num": pick_num,
        "title": f"{expansion} {fmt_cn} · P{pack_num}P{pick_num}",
        "color_badge": color_badge,
        "inferred_colors": inferred,
        "effective_colors": effective_colors,
        "color_override": color_override or "AUTO",
        "advanced": advanced,
        "user_group": user_group,
        "baseline_str": baseline_str,
        "warning": " ".join(warnings_list),
        "cards": cards_out,
    }


def _extract_json_objects(line: str) -> list[dict]:
    objs: list[dict] = []
    start = line.find("{")
    if start == -1:
        return objs
    dec = json.JSONDecoder()
    pos = start
    n = len(line)
    while pos < n:
        idx = line.find("{", pos)
        if idx == -1:
            break
        try:
            obj, end_idx = dec.raw_decode(line, idx)
            if isinstance(obj, dict):
                objs.append(obj)
            pos = end_idx
        except json.JSONDecodeError:
            pos = idx + 1
    return objs


def _extract_expansion_from_event(event_name: str) -> tuple[str, str]:
    """Extract (event_type, expansion_code) from EventName like PremierDraft_FDN_20241112."""
    parts = [p for p in re.split(r"[_\-]", event_name or "") if p]
    fmt = "PremierDraft"
    if parts:
        p0 = parts[0]
        if any(k in p0 for k in ("QuickDraft", "BotDraft", "PremierDraft", "TradDraft", "PickTwoDraft", "MWM")):
            fmt = p0
    exp = ""
    for p in parts[1:]:
        if re.fullmatch(r"[A-Z0-9]{3,5}", p) and not p.isdigit():
            exp = p
            break
    return fmt, exp


class PlayerLogMonitor:
    """Stateful parser and tailer for MTGA Player.log."""

    def __init__(self) -> None:
        self.detailed_logs_enabled: bool | None = None
        self.current_event_name: str = ""
        self.current_expansion: str = ""
        self.current_event_type: str = "PremierDraft"
        self.current_pack_num: int = 1
        self.current_pick_num: int = 1
        self.current_pack_ids: list[int] = []
        self.picked_ids: list[int] = []
        self.in_draft: bool = False
        self.in_match: bool = False
        self.last_disconnect_notify: float = 0.0

        self._last_inode: int | None = None
        self._offset: int = 0
        self._buf: str = ""
        self._brace_buf: list[str] = []
        self._brace_depth: int = 0

    def process_line(self, line: str) -> dict | None:
        """Feed one Player.log line; returns an event dict if a notable transition occurred."""
        s = line.strip()
        if not s:
            return None

        if "DETAILED LOGS: DISABLED" in s:
            self.detailed_logs_enabled = False
            return {"event": "detailed_logs_status", "enabled": False}
        if "DETAILED LOGS: ENABLED" in s:
            self.detailed_logs_enabled = True
            return {"event": "detailed_logs_status", "enabled": True}

        if any(pat in s for pat in DISCONNECT_PATTERNS) and ("Disconnect" in s or "Exception" in s or "Lost" in s or "reconnect" in s):
            if self.in_match:
                now = time.time()
                if now - self.last_disconnect_notify >= 60.0:
                    self.last_disconnect_notify = now
                    return {"event": "disconnect"}

        if "MatchGameRoomStateType_Playing" in s:
            self.in_match = True
            self.in_draft = False
            return {"event": "draft_hide"}
        if "MatchGameRoomStateType_MatchCompleted" in s:
            self.in_match = False

        # Support both single-line JSON and pretty-printed multi-line JSON blocks in Player.log
        json_candidates: list[dict] = []
        if not self._brace_buf:
            if s.startswith("{") and s.endswith("}"):
                json_candidates = _extract_json_objects(s)
            elif "{" in s and "}" in s and s.count("{") <= s.count("}"):
                json_candidates = _extract_json_objects(s)
            elif "{" in s:
                self._brace_buf = [line]
                self._brace_depth = line.count("{") - line.count("}")
        else:
            self._brace_buf.append(line)
            self._brace_depth += line.count("{") - line.count("}")
            if self._brace_depth <= 0 or len(self._brace_buf) > 400:
                block = "".join(self._brace_buf)
                self._brace_buf.clear()
                self._brace_depth = 0
                json_candidates = _extract_json_objects(block)

        # Also catch event name annotations on non-JSON prefix lines
        m_ev = re.search(r'"?(?:EventName|InternalEventName)"?\s*[:=]\s*"?((?:PremierDraft|TradDraft|QuickDraft|PickTwoDraft|BotDraft)_[A-Za-z0-9_]+)"?', s)
        if m_ev:
            self.current_event_name = m_ev.group(1)
            self.current_event_type, exp = _extract_expansion_from_event(self.current_event_name)
            if exp:
                self.current_expansion = exp

        for obj in json_candidates:
            ev = self._handle_json_obj(obj)
            if ev is not None:
                return ev
        return None

    def _handle_json_obj(self, obj: dict) -> dict | None:
        # Unwrap payload/request strings if MTGA wraps JSON as a nested string
        for k in ("Payload", "payload", "request", "Request"):
            v = obj.get(k)
            if isinstance(v, str) and v.strip().startswith("{"):
                try:
                    sub = json.loads(v)
                    if isinstance(sub, dict):
                        res = self._handle_json_obj(sub)
                        if res is not None:
                            return res
                except json.JSONDecodeError:
                    pass
            elif isinstance(v, dict):
                res = self._handle_json_obj(v)
                if res is not None:
                    return res

        # 1. Event name tracking
        for k in ("EventName", "InternalEventName"):
            if isinstance(obj.get(k), str) and "Draft" in obj[k]:
                self.current_event_name = obj[k]
                self.current_event_type, exp = _extract_expansion_from_event(obj[k])
                if exp:
                    self.current_expansion = exp

        # 2. Match room state inside JSON
        room = obj.get("matchGameRoomStateChangedEvent") or obj.get("MatchGameRoomStateChangedEvent")
        if isinstance(room, dict):
            st = str((room.get("gameRoomInfo") or {}).get("stateType", ""))
            if "Playing" in st:
                self.in_match = True
                if self.in_draft:
                    self.in_draft = False
                    return {"event": "draft_hide"}
            elif "MatchCompleted" in st:
                self.in_match = False

        # 3. Draft pack notification: Premier / Trad / PickTwo (`DraftPack` or `PackCards`)
        pack_raw = obj.get("DraftPack")
        if pack_raw is None and isinstance(obj.get("PackCards"), str):
            pack_raw = [tok for tok in obj["PackCards"].split(",") if tok]
        if isinstance(pack_raw, list) and pack_raw:
            pack_ids = [int(x) for x in pack_raw if str(x).isdigit()]
            if pack_ids:
                pack_num = int(obj.get("PackNumber") or obj.get("SelfPack") or 1)
                pick_num = int(obj.get("PickNumber") or obj.get("SelfPick") or 1)
                if isinstance(obj.get("PickedCards"), list):
                    self.picked_ids = [int(x) for x in obj["PickedCards"] if str(x).isdigit()]
                elif pack_num == 1 and pick_num == 1 and len(self.picked_ids) > 10:
                    self.picked_ids = []
                self.current_pack_num = pack_num
                self.current_pick_num = pick_num
                self.current_pack_ids = pack_ids
                self.in_draft = True
                return {
                    "event": "draft_pack",
                    "pack_num": pack_num,
                    "pick_num": pick_num,
                    "pack_ids": pack_ids,
                }

        # 4. Draft status completion (Quick/Bot draft)
        if str(obj.get("DraftStatus", "")) == "Draft.Complete":
            self.in_draft = False
            return {"event": "draft_hide"}

        # 5. Player / Bot pick notification (`GrpId` or `GrpIds` or `CardId`)
        picked_now: list[int] = []
        if "GrpId" in obj and ("Pack" in obj or "Pick" in obj or "DraftId" in obj):
            if str(obj["GrpId"]).isdigit():
                picked_now.append(int(obj["GrpId"]))
        elif "GrpIds" in obj and isinstance(obj["GrpIds"], list) and ("Pack" in obj or "Pick" in obj or "DraftId" in obj):
            picked_now.extend(int(x) for x in obj["GrpIds"] if str(x).isdigit())
        elif "CardId" in obj and ("PackNumber" in obj or "PickNumber" in obj):
            if str(obj["CardId"]).isdigit():
                picked_now.append(int(obj["CardId"]))

        if picked_now:
            self.picked_ids.extend(picked_now)
            return {"event": "draft_pick", "grp_ids": picked_now}

        return None

    def poll_file(self, log_path: Path = PLAYER_LOG_PATH, initial_tail: bool = False) -> list[dict]:
        """Read newly appended lines from Player.log; detect log rotation/truncation."""
        if not log_path.is_file():
            return []
        try:
            st = log_path.stat()
        except OSError:
            return []

        events: list[dict] = []
        rotated = self._last_inode != st.st_ino or st.st_size < self._offset
        if rotated:
            self._last_inode = st.st_ino
            self._offset = 0
            self._buf = ""
            self._brace_buf.clear()
            self._brace_depth = 0

        try:
            with log_path.open("r", encoding="utf-8", errors="replace") as f:
                if rotated and initial_tail and st.st_size > 256 * 1024:
                    # Scan first 16KB for DETAILED LOGS flag, then jump to last 256KB
                    head = f.read(16 * 1024)
                    for hline in head.splitlines():
                        ev = self.process_line(hline)
                        if ev and ev.get("event") == "detailed_logs_status":
                            events.append(ev)
                    f.seek(max(0, st.st_size - 256 * 1024))
                    f.readline()  # align to next full line
                else:
                    f.seek(self._offset)
                chunk = f.read()
                self._offset = f.tell()
        except OSError:
            return events

        if not chunk:
            return events

        self._buf += chunk
        lines = self._buf.splitlines(keepends=True)
        if lines and not lines[-1].endswith(("\n", "\r")):
            self._buf = lines.pop()
        else:
            self._buf = ""

        for ln in lines:
            ev = self.process_line(ln)
            if ev is not None:
                events.append(ev)
        return events


class AssistantDaemon:
    def __init__(self) -> None:
        self.cfg = core.load_config()
        self.db_index = CardDBIndex()
        self.client = SeventeenLandsClient()
        self.monitor = PlayerLogMonitor()
        self.color_override = "AUTO"
        self.last_pack_ctx: dict | None = None
        self.ui_lock = threading.Lock()
        self.stop_event = threading.Event()
        self._mtga_was_running = bool(core.mtga_pids())

    def send_ui(self, payload: dict) -> None:
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with self.ui_lock:
            try:
                sys.stdout.write(line)
                sys.stdout.flush()
            except BrokenPipeError:
                self.stop_event.set()

    def send_state(self) -> None:
        self.cfg = core.load_config()
        self.send_ui(
            {
                "type": "state",
                "config": self.cfg,
                "detailed_logs_enabled": self.monitor.detailed_logs_enabled,
            }
        )

    def _emit_current_pack(self) -> None:
        if not self.last_pack_ctx or not self.cfg.get("draft_overlay_enabled", True):
            return
        ctx = self.last_pack_ctx
        memo_map = core.load_memo_map() if self.cfg.get("show_card_memo") else {}
        payload = build_pack_payload(
            expansion=ctx["expansion"],
            raw_event_type=ctx["event_type"],
            pack_num=ctx["pack_num"],
            pick_num=ctx["pick_num"],
            pack_grp_ids=ctx["pack_ids"],
            picked_grp_ids=ctx["picked_ids"],
            color_override=self.color_override,
            cfg=self.cfg,
            db_index=self.db_index,
            client=self.client,
            memo_map=memo_map,
            detailed_logs_enabled=self.monitor.detailed_logs_enabled,
        )
        self.send_ui(payload)

    def _infer_pack_expansion(self, pack_ids: list[int]) -> str:
        if self.monitor.current_expansion:
            return self.monitor.current_expansion
        exps = Counter()
        for gid in pack_ids:
            info = self.db_index.lookup_grp(gid)
            if info and info.get("expansion"):
                exps[info["expansion"]] += 1
        return exps.most_common(1)[0][0] if exps else "FDN"

    def _handle_card_extras_change(self) -> None:
        try:
            gi = core.resolve_game(interactive=False)
        except SystemExit:
            core.notify("未找到 MTGA 游戏目录，配置已保存，下次更新汉化时自动生效。")
            return
        targets = core.current_target_files(gi)
        card_db = targets.get("card")
        if not card_db or not card_db.is_file():
            core.notify("未找到本地卡牌库，配置已保存。")
            return

        if core.mtga_pids():
            script = (
                'display dialog "卡牌显示设置已保存。\\n\\n需要重启《万智牌竞技场》才能在牌面上立即生效，是否现在自动重启？" '
                'buttons {"稍后手动重开", "立即重启游戏"} default button "立即重启游戏" with title "万智牌汉化"'
            )
            res = subprocess.run(["osascript", "-e", script], text=True, capture_output=True)
            if "立即重启游戏" not in (res.stdout or ""):
                core.notify("牌面设置已保存，将在下次重启或更新游戏时应用。")
                return
            relaunch = True
        else:
            relaunch = False

        try:
            core.cmd_apply_card_extras(gi, relaunch=relaunch)
            state_txt = "已开启" if (self.cfg.get("show_card_meta") or self.cfg.get("show_card_memo")) else "已还原为官方原样"
            core.notify(f"牌面附加信息{state_txt}！")
        except Exception as exc:
            alog(f"apply_card_extras 失败: {exc}")
            core.notify(f"应用牌面设置失败：{exc}")

    @staticmethod
    def _collector_num_key(card: dict) -> tuple[int, int]:
        m = re.match(r"^(\d+)", str(card.get("collector_number", "")))
        return (int(m.group(1)) if m else 999999, int(card.get("grp_id", 0)))

    def _trigger_preview_pack(self) -> None:
        self.db_index.ensure_loaded()
        target_set = None
        for candidate in ("FDN", "TRK", "ECL", "DFT", "DSK", "BLB"):
            matches = [c for c in self.db_index.by_grp_id.values() if c["expansion"] == candidate and c["rarity"] in (2, 3, 4, 5)]
            if len(matches) >= 30:
                target_set = candidate
                break
        if not target_set:
            by_exp = Counter(c["expansion"] for c in self.db_index.by_grp_id.values() if c["expansion"])
            target_set = by_exp.most_common(1)[0][0] if by_exp else "FDN"

        pool = sorted(
            [c for c in self.db_index.by_grp_id.values() if c["expansion"] == target_set and c["rarity"] in (2, 3, 4, 5)],
            key=self._collector_num_key,
        )
        rares = [c["grp_id"] for c in pool if c["rarity"] in (4, 5)][:1]
        uncs = [c["grp_id"] for c in pool if c["rarity"] == 3][:3]
        coms = [c["grp_id"] for c in pool if c["rarity"] == 2][:11]
        pack_ids = rares + uncs + coms
        picked = [c["grp_id"] for c in pool if "W" in c["colors"]][:2] + [
            c["grp_id"] for c in pool if "U" in c["colors"]
        ][:2]

        self.last_pack_ctx = {
            "expansion": target_set,
            "event_type": "PremierDraft",
            "pack_num": 1,
            "pick_num": 5,
            "pack_ids": pack_ids,
            "picked_ids": picked,
        }
        self._emit_current_pack()

    def _ensure_memo_file(self) -> Path:
        if not core.MEMO_FILE.is_file():
            core.ROOT.mkdir(parents=True, exist_ok=True)
            copied = False
            for tpl in MEMO_TEMPLATE_PATHS:
                if tpl.is_file():
                    core.MEMO_FILE.write_text(tpl.read_text(encoding="utf-8"), encoding="utf-8")
                    copied = True
                    break
            if not copied:
                sample = [{"name": "Lightning Bolt", "memo": "示例备注：1费打3直伤"}]
                core.MEMO_FILE.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        return core.MEMO_FILE

    def handle_ui_command(self, cmd_obj: dict) -> None:
        cmd = cmd_obj.get("cmd")
        if cmd == "get_state":
            self.send_state()
        elif cmd == "set_config":
            key = str(cmd_obj.get("key", ""))
            val = cmd_obj.get("value")
            if key in core.DEFAULT_CONFIG:
                self.cfg[key] = val
                core.save_config(self.cfg)
                self.send_state()
                if key in ("show_card_meta", "show_card_memo"):
                    threading.Thread(target=self._handle_card_extras_change, daemon=True).start()
                elif key == "draft_overlay_enabled":
                    if not val:
                        self.send_ui({"type": "draft_hide"})
                    elif self.last_pack_ctx:
                        threading.Thread(target=self._emit_current_pack, daemon=True).start()
                elif key in ("draft_advanced_rating", "draft_always_premier", "draft_user_skill_level", "draft_min_games"):
                    if self.last_pack_ctx and self.cfg.get("draft_overlay_enabled", True):
                        threading.Thread(target=self._emit_current_pack, daemon=True).start()
        elif cmd == "set_color_filter":
            self.color_override = str(cmd_obj.get("colors", "AUTO"))
            if self.last_pack_ctx and self.cfg.get("draft_overlay_enabled", True):
                threading.Thread(target=self._emit_current_pack, daemon=True).start()
        elif cmd == "preview_draft":
            threading.Thread(target=self._trigger_preview_pack, daemon=True).start()
        elif cmd == "convert_deck":
            direction = str(cmd_obj.get("direction", "to-en"))
            threading.Thread(target=cmd_convert_deck, args=(direction,), daemon=True).start()
        elif cmd == "open_memo":
            p = self._ensure_memo_file()
            subprocess.run(["open", "-t", str(p)], check=False)
        elif cmd == "check_update":
            py = str(core.VENV_PY if core.VENV_PY.exists() else sys.executable)
            script = str(Path(__file__).resolve().parent / "mtga_auto_cn.py")
            if not Path(script).is_file():
                script = str(core.ROOT / "mtga_auto_cn.py")
            subprocess.Popen([py, script, "check-and-prompt", "--relaunch"], start_new_session=True)
        elif cmd == "open_logs":
            core.ROOT.mkdir(parents=True, exist_ok=True)
            subprocess.run(["open", str(core.ROOT)], check=False)

    def _stdin_loop(self) -> None:
        while not self.stop_event.is_set():
            line = sys.stdin.readline()
            if not line:
                self.stop_event.set()
                break
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    self.handle_ui_command(obj)
            except Exception as exc:
                alog(f"处理 UI 指令失败: {exc}")

    def run(self) -> None:
        alog("MTGA 助手后台服务已启动")
        t = threading.Thread(target=self._stdin_loop, daemon=True)
        t.start()

        first_poll = True
        self.monitor.poll_file(PLAYER_LOG_PATH, initial_tail=True)
        self.send_state()
        first_poll = False

        while not self.stop_event.is_set():
            running = bool(core.mtga_pids())
            if self._mtga_was_running and not running:
                self.monitor.in_match = False
                if self.monitor.in_draft:
                    self.monitor.in_draft = False
                    self.send_ui({"type": "draft_hide"})
            self._mtga_was_running = running

            events = self.monitor.poll_file(PLAYER_LOG_PATH, initial_tail=first_poll)
            for ev in events:
                kind = ev.get("event")
                if kind == "detailed_logs_status":
                    self.send_state()
                elif kind == "disconnect":
                    if self.cfg.get("check_disconnection", True):
                        core.notify(
                            "检测到可能已掉线，请按 Ctrl 测试是否可开启全控，若无响应请及时重启游戏重连。",
                            title="MTGA 掉线提醒",
                        )
                elif kind == "draft_hide":
                    self.send_ui({"type": "draft_hide"})
                elif kind == "draft_pack":
                    exp = self._infer_pack_expansion(ev["pack_ids"])
                    self.last_pack_ctx = {
                        "expansion": exp,
                        "event_type": self.monitor.current_event_type or "PremierDraft",
                        "pack_num": ev["pack_num"],
                        "pick_num": ev["pick_num"],
                        "pack_ids": ev["pack_ids"],
                        "picked_ids": list(self.monitor.picked_ids),
                    }
                    if self.cfg.get("draft_overlay_enabled", True):
                        threading.Thread(target=self._emit_current_pack, daemon=True).start()
            time.sleep(0.5)


def cmd_test_assistant() -> None:
    print("1. 检查本地卡牌库索引...")
    db = CardDBIndex()
    assert db.ensure_loaded(), "未找到本地 Raw_CardDatabase"
    print(f"   已加载 {len(db.by_grp_id)} 张非衍生物卡牌")

    # 2. Test decklist CN <-> EN round-trip
    bolt_zh = db.en_to_zh.get("lightning bolt")
    assert bolt_zh, "未找到 Lightning Bolt 的中文映射"
    sample_zh_deck = f"套牌\n4 {bolt_zh}\n备牌\n2 {bolt_zh}\n"
    en_out, cnt1, tot1 = convert_decklist_text(sample_zh_deck, "to-en", db)
    assert "Deck" in en_out and "Sideboard" in en_out and "4 Lightning Bolt" in en_out and cnt1 == 2 and tot1 == 2, en_out
    zh_back, cnt2, tot2 = convert_decklist_text(en_out, "to-zh", db)
    assert "套牌" in zh_back and "备牌" in zh_back and f"4 {bolt_zh}" in zh_back and cnt2 == 2 and tot2 == 2, zh_back
    print(f"2. 卡表转换测试通过: 4 {bolt_zh} <-> 4 Lightning Bolt")

    # 3. Test live 17Lands fetch + caching + rating calculation
    client = SeventeenLandsClient()
    fdn_cards = sorted(
        [c for c in db.by_grp_id.values() if c["expansion"] == "FDN" and c["rarity"] in (2, 3, 4, 5)],
        key=AssistantDaemon._collector_num_key,
    )
    assert len(fdn_cards) >= 15, "本地数据库缺少 FDN 卡牌"
    w_cards = [c["grp_id"] for c in fdn_cards if "W" in c["colors"]][:2]
    u_cards = [c["grp_id"] for c in fdn_cards if "U" in c["colors"]][:2]
    pack_cards = [c["grp_id"] for c in fdn_cards[:15]]

    # Feed mock Player.log lines
    mon = PlayerLogMonitor()
    ev_log = mon.process_line("DETAILED LOGS: ENABLED")
    assert ev_log == {"event": "detailed_logs_status", "enabled": True}
    ev_name = mon.process_line('{"EventName": "PremierDraft_FDN_20241112"}')
    assert mon.current_expansion == "FDN"
    for gid in w_cards + u_cards:
        mon.process_line(json.dumps({"Pack": 1, "Pick": 1, "GrpId": gid}))
    ev_pack = mon.process_line(json.dumps({"PackNumber": 1, "PickNumber": 5, "DraftPack": pack_cards}))
    assert ev_pack and ev_pack["event"] == "draft_pack" and len(ev_pack["pack_ids"]) == 15

    payload = build_pack_payload(
        expansion=mon.current_expansion,
        raw_event_type=mon.current_event_type,
        pack_num=ev_pack["pack_num"],
        pick_num=ev_pack["pick_num"],
        pack_grp_ids=ev_pack["pack_ids"],
        picked_grp_ids=mon.picked_ids,
        color_override="AUTO",
        cfg=dict(core.DEFAULT_CONFIG),
        db_index=db,
        client=client,
        memo_map={"lightning bolt": "测试备注"},
        detailed_logs_enabled=mon.detailed_logs_enabled,
    )
    rated = [c for c in payload["cards"] if c.get("gihwr") is not None]
    pair_rated = [c for c in payload["cards"] if c.get("pair_gihwr") is not None]
    assert payload["inferred_colors"] == "WU", f"期望推断为 WU，实际={payload['inferred_colors']}"
    assert len(rated) >= 10, f"17Lands FDN 有效评分过少: {len(rated)}/15"
    print(
        f"3. 17Lands 轮抽测试通过: {payload['title']} | {payload['color_badge']} | "
        f"有效评分 {len(rated)}/15, WU色组评分 {len(pair_rated)}/15 | Top1={payload['cards'][0]['zh_name']} ({payload['cards'][0]['gihwr_str']})"
    )

    # 4. Disconnection detection
    mon.process_line("MatchGameRoomStateType_Playing")
    ev_dc = mon.process_line("MatchDoorConnectionState changed: Disconnected from server")
    assert ev_dc and ev_dc["event"] == "disconnect", "断线检测未触发"
    print("4. 对局断线日志识别测试通过")
    print("ASSISTANT SELF-TEST PASSED")


def main(argv: list[str]) -> None:
    if len(argv) < 2:
        raise SystemExit("用法: daemon | convert-deck <to-en|to-zh> | test-assistant")
    cmd = argv[1]
    if cmd == "daemon":
        AssistantDaemon().run()
    elif cmd == "convert-deck":
        direction = argv[2] if len(argv) > 2 else "to-en"
        cmd_convert_deck(direction)
    elif cmd == "test-assistant":
        cmd_test_assistant()
    else:
        raise SystemExit(f"未知命令：{cmd}")


if __name__ == "__main__":
    main(sys.argv)
