# -*- coding: utf-8 -*-
"""Sync this quantitative trading repository into an Obsidian knowledge vault.

Generates structured Obsidian Flavored Markdown notes, Obsidian Bases (.base),
JSON Canvas (.canvas) visual maps, and a Knap CLI template from live workspace
artifacts (`version/`, `策略版本记录.md`, and root `*_optimize_result.json` /
`*_best_params.json` files).

Usage:
    python3 sync_obsidian_vault.py
    python3 sync_obsidian_vault.py --validate
    python3 sync_obsidian_vault.py --vault-dir "D:\\MyObsidianVault\\量化策略" --canvas-prefix "量化策略/"
"""

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import yaml
except ImportError:
    yaml = None

REPO_ROOT = Path(__file__).resolve().parent
VAULT_DIR = REPO_ROOT / "obsidian_vault"
CANVAS_FILE_PREFIX = ""
VERSION_DIR = REPO_ROOT / "version"
VERSION_LOG_PATH = REPO_ROOT / "策略版本记录.md"

ETF_CATALOG: Dict[str, Dict[str, Any]] = {
    "159622.SZ": {
        "code": "159622",
        "name": "创新药ETF",
        "note": "159622.SZ",
        "aliases": ["159622", "159622.SZ", "创新药ETF"],
        "market": "SZ",
        "notes": "仓库内迭代最密集的高弹性主战标的，覆盖 K012 15m/30m/60m、趋势线 S11 30m/60m 与 XGBoost 60m。",
    },
    "159949.SZ": {
        "code": "159949",
        "name": "创业板50ETF",
        "note": "159949.SZ",
        "aliases": ["159949", "159949.SZ", "创业板50ETF"],
        "market": "SZ",
        "notes": "策略覆盖最全的标的：XGBoost 30m/60m、趋势线 60m、RUMI、Dual Thrust、VWAP 日线/60m、日内枢轴马丁、RSI/MACD 背离。",
    },
    "588200.SH": {
        "code": "588200",
        "name": "科创芯片ETF",
        "note": "588200.SH",
        "aliases": ["588200", "588200.SH", "科创芯片ETF"],
        "market": "SH",
        "notes": "高波动芯片标的，重点用于 K012 30m/60m、Trend Finder ATR、趋势线与 XGBoost 参数研究。",
    },
    "515880.SH": {
        "code": "515880",
        "name": "通信ETF",
        "note": "515880.SH",
        "aliases": ["515880", "515880.SH", "通信ETF"],
        "market": "SH",
        "notes": "用于 K012 60m 与 Trend Finder ATR 策略迁移验证。",
    },
    "513120.SH": {
        "code": "513120",
        "name": "港股创新药ETF",
        "note": "513120.SH",
        "aliases": ["513120", "513120.SH"],
        "market": "SH",
        "notes": "由 159622 K012 60m v7.4 横向迁移的跨市场标的（513120K01260m/）。",
    },
    "512710.SH": {
        "code": "512710",
        "name": "军工龙头ETF",
        "note": "512710.SH",
        "aliases": ["512710", "512710.SH", "军工龙头ETF"],
        "market": "SH",
        "notes": "由 159622 K012 60m v7.4 横向迁移的行业标的（512710K01260m/）。",
    },
    "MULTI_ETF": {
        "code": "MULTI",
        "name": "多标的ETF轮动池",
        "note": "多标的ETF轮动池",
        "aliases": ["多标的轮动池", "ETF轮动池", "MULTI_ETF"],
        "market": "CN",
        "notes": "涵盖宽基、成长、行业与跨境 ETF 候选池，用于 ETF 效率动量轮动 5m、二阶斜率轮动与本地 T40 轮动。",
    },
}

CODE_TO_SYMBOL = {
    "159622": "159622.SZ",
    "159949": "159949.SZ",
    "588200": "588200.SH",
    "515880": "515880.SH",
    "513120": "513120.SH",
    "512710": "512710.SH",
}

STRATEGY_CATEGORY_RULES: List[Tuple[str, str]] = [
    ("vwap", "VWAP/K012"),
    ("XGBoost", "XGBoost机器学习"),
    ("趋势线", "趋势线突破"),
    ("动量轮动", "ETF动量轮动"),
    ("轮动二阶", "ETF动量轮动"),
    ("RUMI", "RUMI趋势"),
    ("dual_thrust", "DualThrust"),
    ("枢轴", "日内枢轴马丁"),
    ("背离", "指标背离"),
    ("TrendFinder", "TrendFinder"),
    ("PriceCenterSlope", "斜率趋势"),
    ("数轴点", "枢轴点"),
    ("菜场大妈", "多因子选股"),
]

ACTIVE_LIVE_FAMILIES = {
    "159622vwap30m",
    "159622vwap60m",
    "ETF动量轮动5m",
    "XGBoost159949策略60m再预测覆盖",
    "趋势线策略_159622_60m买2条",
    "趋势线策略_159949_60m买2条",
}

CANDIDATE_FAMILIES = {
    "159622vwap15m",
    "vwap58820060m",
    "vwap58820030m",
    "vwap51588060m",
    "vwap51312060m",
    "vwap51271060m",
    "vwap日线",
    "XGBoost159622策略60m再预测覆盖",
    "RUMI策略",
    "159949日内枢轴马丁",
    "ETF轮动二阶",
}


def deterministic_hex_id(seed: str) -> str:
    """Return a deterministic 16-char lowercase hex ID for JSON Canvas."""
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return '""'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text == "":
        return '""'
    needs_quote = (
        text.startswith(("[", "{", "'", '"', "-", "?", ":", "@", "`", "!", "*", "&", "%", "#"))
        or any(ch in text for ch in (": ", " #", "\n", '"', "'", "[", "]", "{", "}", ","))
        or text.lower() in ("true", "false", "null", "yes", "no", "on", "off")
        or bool(re.match(r"^\d{4}-\d{2}-\d{2}$", text))
        or text.isdigit()
    )
    if needs_quote:
        escaped = text.replace("'", "''")
        return f"'{escaped}'"
    return text


def yaml_dump_frontmatter(data: Dict[str, Any]) -> str:
    if yaml is not None:
        dumped = yaml.safe_dump(
            data,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
            width=120,
        ).strip()
        return f"---\n{dumped}\n---\n"

    lines: List[str] = []
    for k, v in data.items():
        if isinstance(v, list):
            lines.append(f"{k}:")
            for item in v:
                lines.append(f"- {_yaml_scalar(item)}")
        else:
            lines.append(f"{k}: {_yaml_scalar(v)}")
    return "---\n" + "\n".join(lines) + "\n---\n"


def infer_category(name: str) -> str:
    low = name.lower()
    for keyword, category in STRATEGY_CATEGORY_RULES:
        if keyword.lower() in low:
            return category
    return "其他策略"


def infer_symbol_from_text(text: str) -> str:
    for code, symbol in CODE_TO_SYMBOL.items():
        if code in text:
            return symbol
    if any(k in text for k in ("轮动", "T40", "菜场大妈")):
        return "MULTI_ETF"
    return "159949.SZ" if "dual_thrust" in text.lower() or "rumi" in text.lower() else "MULTI_ETF"


def infer_period_from_text(text: str, code_period: str = "") -> str:
    if code_period:
        return code_period
    for p in ("5m", "15m", "30m", "60m"):
        if p in text.lower():
            return p
    if any(k in text for k in ("日线", "daily", "枢轴")):
        return "1d" if "日线" in text or "daily" in text.lower() else "5m"
    return "60m"


def parse_version_log() -> Tuple[List[Dict[str, str]], List[Tuple[int, str]]]:
    """Parse markdown table rows in 策略版本记录.md and detect duplicate rows."""
    rows: List[Dict[str, str]] = []
    seen_keys: Dict[Tuple[str, str, str], int] = {}
    duplicates: List[Tuple[int, str]] = []

    if not VERSION_LOG_PATH.exists():
        return rows, duplicates

    lines = VERSION_LOG_PATH.read_text(encoding="utf-8").splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.startswith("| ---"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 5:
            continue
        if cells[0] == "日期":
            continue
        dt_str, strategy, version_file, source_file, note = cells[:5]
        version_file_clean = version_file.strip("`")
        source_file_clean = source_file.strip("`")
        row = {
            "line": str(idx),
            "date": dt_str,
            "strategy": strategy,
            "version_file": version_file_clean,
            "source_file": source_file_clean,
            "note": note,
        }
        rows.append(row)
        dup_key = (dt_str, strategy, version_file_clean)
        if dup_key in seen_keys:
            duplicates.append((idx, f"{dt_str} | {strategy} | {version_file_clean}"))
        else:
            seen_keys[dup_key] = idx
    return rows, duplicates


def scan_python_strategy_meta(path: Path) -> Dict[str, Any]:
    """Extract OSS, symbol, period, and live-ops hardening features from a .py file."""
    txt = read_text_auto(path)
    buckets = re.findall(
        r"OSS_BUCKET_NAME\s*=\s*(?:os\.environ\.get\([^,]+,\s*)?[\"\']([^\"\'\n]+)[\"\']",
        txt,
    )
    prefixes = re.findall(
        r"OSS_(?:OBJECT_)?PREFIX\s*=\s*(?:os\.environ\.get\([^,]+,\s*)?[\"\']([^\"\'\n]+)[\"\']",
        txt,
    )
    periods = re.findall(r"BAR_PERIOD\s*=\s*[\"\']([^\"\']+)[\"\']", txt)
    snames = re.findall(r"STRATEGY_NAME\s*=\s*[\"\']([^\"\']+)[\"\']", txt)
    symbols = re.findall(
        r"(?:TARGET_CODE|STOCK_CODE|ETF_CODE|SYMBOL)\s*=\s*[\"\'](\d{6}\.(?:SH|SZ|OF))[\"\']",
        txt,
    )

    bucket = next((b for b in buckets if b != "OSS_BUCKET_NAME"), "")
    prefix = next((p for p in prefixes if p != "OSS_OBJECT_PREFIX"), "")
    period = periods[0] if periods else ""
    strategy_name = snames[0] if snames else ""
    symbol = symbols[0] if symbols else ""

    return {
        "oss_bucket": bucket,
        "oss_prefix": prefix,
        "oss_enabled": bool(prefix or bucket),
        "bar_period": period,
        "strategy_name": strategy_name,
        "symbol": symbol,
        "uses_append_tradelog": "tradelog_a.txt" in txt or "AppendObject" in txt or "append" in txt.lower() and "position=" in txt.lower(),
        "uses_delayed_put": "OSS_PUT_AFTER_DEAL_SEC" in txt or "LIVE_ROTATION_OSS_FLUSH_DELAY_SEC" in txt,
        "uses_after_hours_49": "PRTP_AFTER_FIX_PRICE" in txt or "prType=49" in txt or "= 49" in txt,
        "uses_ast_fix": "Lib/ast.py" in txt or ("ast" in txt and "importlib.util.spec_from_file_location" in txt),
        "uses_t1_guard": "buy_date" in txt or "today_buy_date" in txt or "T+1" in txt,
    }


def collect_strategy_families(
    version_rows: List[Dict[str, str]],
) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]], List[str]]:
    """Scan version/<family>/ directories and match rows from 策略版本记录.md."""
    families: List[Dict[str, Any]] = []
    prefix_owners: Dict[str, List[str]] = defaultdict(list)
    unlogged_latest: List[str] = []

    logged_files = {r["version_file"] for r in version_rows}

    for fam_dir in sorted(VERSION_DIR.iterdir(), key=lambda p: p.name):
        if not fam_dir.is_dir():
            continue
        fam_name = fam_dir.name
        py_files = sorted(
            [
                p
                for p in fam_dir.iterdir()
                if p.is_file()
                and p.suffix == ".py"
                and not p.name.startswith("import ")
                and not p.name.startswith("写入")
            ],
            key=lambda p: p.name,
        )
        if not py_files:
            continue

        dated_files = [p for p in py_files if re.match(r"^\d{8}_", p.name)]
        latest_file = dated_files[-1] if dated_files else py_files[-1]
        meta = scan_python_strategy_meta(latest_file)

        # Also check matching working copy in version/<fam_name>.py if present
        working_copy = VERSION_DIR / f"{fam_name}.py"
        if working_copy.exists():
            wc_meta = scan_python_strategy_meta(working_copy)
            if wc_meta["oss_prefix"] and not meta["oss_prefix"]:
                meta = wc_meta

        # Extract date from filename if available
        m_date = re.match(r"^(\d{4})(\d{2})(\d{2})_", latest_file.name)
        latest_date = f"{m_date.group(1)}-{m_date.group(2)}-{m_date.group(3)}" if m_date else "2026-09-01"

        symbol = meta["symbol"] or infer_symbol_from_text(fam_name)
        if symbol not in ETF_CATALOG:
            symbol = infer_symbol_from_text(fam_name)
        period = infer_period_from_text(fam_name, meta["bar_period"])
        category = infer_category(fam_name)

        if fam_name in ACTIVE_LIVE_FAMILIES:
            status = "实盘主力"
        elif fam_name in CANDIDATE_FAMILIES:
            status = "实盘候选"
        elif meta["oss_enabled"]:
            status = "实验验证"
        else:
            status = "研究归档"

        # Match rows from 策略版本记录.md belonging strictly to version/<fam_name>/
        matched_rows = [
            r
            for r in version_rows
            if f"version/{fam_name}/" in r["version_file"]
        ]

        latest_rel = f"version/{fam_name}/{latest_file.name}"
        if latest_rel not in logged_files and dated_files:
            unlogged_latest.append(latest_rel)

        # Track OSS prefix ownership for conflict detection
        if meta["oss_prefix"]:
            prefix_owners[meta["oss_prefix"]].append(fam_name)

        # Also detect if working_copy has a DIFFERENT prefix from latest snapshot
        working_copy_prefix = ""
        if working_copy.exists():
            wc_meta = scan_python_strategy_meta(working_copy)
            working_copy_prefix = wc_meta["oss_prefix"]
            if working_copy_prefix and working_copy_prefix != meta["oss_prefix"]:
                prefix_owners[working_copy_prefix].append(f"{fam_name} (工作版 version/{fam_name}.py)")

        families.append(
            {
                "name": fam_name,
                "category": category,
                "symbol": symbol,
                "etf_note": ETF_CATALOG[symbol]["note"],
                "period": period,
                "status": status,
                "snapshot_count": len(py_files),
                "latest_file": latest_rel,
                "latest_date": latest_date,
                "working_copy": f"version/{fam_name}.py" if working_copy.exists() else "",
                "working_copy_prefix": working_copy_prefix,
                "oss_bucket": meta["oss_bucket"] or ("quantlily" if meta["oss_enabled"] else ""),
                "oss_prefix": meta["oss_prefix"],
                "oss_enabled": meta["oss_enabled"],
                "strategy_name": meta["strategy_name"] or fam_name,
                "uses_append_tradelog": meta["uses_append_tradelog"],
                "uses_delayed_put": meta["uses_delayed_put"],
                "uses_after_hours_49": meta["uses_after_hours_49"],
                "uses_ast_fix": meta["uses_ast_fix"],
                "uses_t1_guard": meta["uses_t1_guard"],
                "matched_rows": matched_rows,
            }
        )

    # Annotate prefix conflicts
    conflicts: Dict[str, List[str]] = {
        pf: owners for pf, owners in prefix_owners.items() if len(owners) > 1
    }
    for fam in families:
        pf = fam["oss_prefix"]
        wcpf = fam["working_copy_prefix"]
        conflict_peers: List[str] = []
        if pf and pf in conflicts:
            conflict_peers.extend([o for o in conflicts[pf] if o != fam["name"]])
        if wcpf and wcpf in conflicts:
            conflict_peers.extend(
                [o for o in conflicts[wcpf] if not o.startswith(fam["name"])]
            )
        fam["oss_prefix_conflict"] = bool(conflict_peers)
        fam["oss_conflict_peers"] = sorted(set(conflict_peers))

    return families, conflicts, unlogged_latest


def to_pct(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return round(f * 100.0, 2)


def to_round(val: Any, digits: int = 2) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return round(float(val), digits)
    except (TypeError, ValueError):
        return None


def match_experiment_family(stem: str) -> str:
    low = stem.lower()
    if low.startswith("159622_k012_15m"):
        return "159622vwap15m"
    if low.startswith("159622_k012_30m"):
        return "159622vwap30m"
    if low.startswith("159622_k012_v7"):
        return "159622vwap60m"
    if low.startswith("159622_trendline"):
        return "趋势线策略_159622_60m买2条"
    if low.startswith("159622_xgb60m"):
        return "XGBoost159622策略60m再预测覆盖"
    if low.startswith("159949_trendline") or low.startswith("159949_quad_ols") or low.startswith("trendline_optimize_159949"):
        return "趋势线策略_159949_60m买2条"
    if low.startswith("159949_xgb60m"):
        return "XGBoost159949策略60m再预测覆盖"
    if low.startswith("159949_divergence"):
        return "159949日线RSI背离"
    if low.startswith("512710_k012"):
        return "vwap51271060m"
    if low.startswith("513120_k012"):
        return "vwap51312060m"
    if low.startswith("515880_k012"):
        return "vwap51588060m"
    if low.startswith("588200_k012_30m"):
        return "vwap58820030m"
    if low.startswith("588200_k012"):
        return "vwap58820060m"
    if low.startswith("dual_thrust"):
        return "dual_thrust策略"
    if low.startswith("rumi"):
        return "RUMI策略"
    if low.startswith("trend_finder_optimize_588200"):
        return "TrendFinder515880_ATR"
    if low.startswith("trendline_optimize_588200"):
        return "趋势线策略_159949_60m买2条"
    return ""


def collect_optimization_experiments(valid_family_names: set) -> List[Dict[str, Any]]:
    """Parse root *_optimize*result*.json and rumi_*_best_params.json files."""
    candidates = sorted(
        set(
            list(REPO_ROOT.glob("*optimize*result*.json"))
            + list(REPO_ROOT.glob("rumi_*_best_params.json"))
        ),
        key=lambda p: p.name,
    )
    experiments: List[Dict[str, Any]] = []

    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue

        stem = path.stem
        raw_code = str(data.get("code") or "")
        csv_hint = str(data.get("csv") or data.get("source") or (data.get("meta") or {}).get("csv") or "")
        symbol = CODE_TO_SYMBOL.get(raw_code) or infer_symbol_from_text(stem + " " + csv_hint)
        if symbol not in ETF_CATALOG:
            symbol = "159949.SZ"

        period = infer_period_from_text(stem + " " + csv_hint)
        category = infer_category(stem.replace("k012", "vwap").replace("xgb", "XGBoost").replace("quad_ols", "趋势线").replace("trendline", "趋势线").replace("divergence", "背离").replace("trend_finder", "TrendFinder"))
        family = match_experiment_family(stem)
        if family not in valid_family_names:
            family = ""

        gen_raw = str(data.get("generated_at") or data.get("generated_at_utc") or "")
        m_dt = re.match(r"^(\d{4}-\d{2}-\d{2})", gen_raw)
        run_date = m_dt.group(1) if m_dt else "2026-08-30"

        bars = data.get("bars") or (data.get("meta") or {}).get("n_bars")
        date_range = data.get("range") or data.get("data_range") or []
        if not date_range and isinstance(data.get("meta"), dict):
            ts = data["meta"].get("time_start")
            te = data["meta"].get("time_end")
            if ts and te:
                date_range = [ts, te]
        split_valid = str(data.get("split_valid_from") or data.get("split_date") or "")

        best = data.get("best") if isinstance(data.get("best"), dict) else {}
        best_params = data.get("best_params") if isinstance(data.get("best_params"), dict) else {}
        best_stats = data.get("best_stats") if isinstance(data.get("best_stats"), dict) else {}
        bh = data.get("buy_hold") if isinstance(data.get("buy_hold"), dict) else {}

        # Extract metrics across the multiple JSON schemas used in this repo
        cagr_full: Optional[float] = None
        cagr_valid: Optional[float] = None
        max_dd_full: Optional[float] = None
        max_dd_valid: Optional[float] = None
        sharpe_full: Optional[float] = None
        score_blend: Optional[float] = None
        n_trades: Optional[int] = None
        total_return_pct: Optional[float] = None

        if "cagr_full" in best:
            cagr_full = to_pct(best.get("cagr_full"))
            cagr_valid = to_pct(best.get("cagr_valid"))
            max_dd_full = to_pct(best.get("max_dd_full"))
            max_dd_valid = to_pct(best.get("max_dd_valid"))
            sharpe_full = to_round(best.get("sharpe_full"), 2)
            score_blend = to_round(best.get("score_blend") or best.get("score_full"), 2)
            n_trades = int(best["n_trades_full"]) if best.get("n_trades_full") is not None else None
        elif "ann_return" in best:
            cagr_full = to_pct(best.get("ann_return"))
            max_dd_full = to_pct(best.get("max_dd"))
            sharpe_full = to_round(best.get("sharpe"), 2)
            score_blend = to_round(best.get("score"), 3)
            n_trades = int(best["trades"]) if best.get("trades") is not None else None
        elif isinstance(best.get("full"), dict):
            full_s = best["full"]
            valid_s = best.get("valid") or {}
            cagr_full = to_pct(full_s.get("cagr"))
            cagr_valid = to_pct(valid_s.get("cagr"))
            max_dd_full = to_pct(full_s.get("max_dd"))
            max_dd_valid = to_pct(valid_s.get("max_dd"))
            sharpe_full = to_round(full_s.get("sharpe"), 2)
            score_blend = to_round(best.get("combo_score") or full_s.get("score"), 2)
            n_trades = int(full_s["n_trades"]) if full_s.get("n_trades") is not None else None
        elif "total_return" in best:
            total_return_pct = to_pct(best.get("total_return"))
            max_dd_full = to_pct(best.get("max_drawdown"))
            sharpe_full = to_round(best.get("sharpe_daily") or best.get("sharpe_bar"), 2)
            n_trades = int(best["n_trades"]) if best.get("n_trades") is not None else None
            # Estimate annualized CAGR if date_range spans >= 1 year
            if len(date_range) == 2 and best.get("total_return") is not None:
                try:
                    d0 = datetime.fromisoformat(str(date_range[0])[:10])
                    d1 = datetime.fromisoformat(str(date_range[1])[:10])
                    yrs = max((d1 - d0).days / 365.25, 0.25)
                    cagr_full = round(((1.0 + float(best["total_return"])) ** (1.0 / yrs) - 1.0) * 100.0, 2)
                except Exception:
                    cagr_full = None
        elif best_stats:
            total_return_pct = to_pct(best_stats.get("total_return"))
            max_dd_full = to_pct(best_stats.get("max_drawdown"))
            sharpe_full = to_round(best_stats.get("sharpe_daily") or best_stats.get("sharpe_bar"), 2)
            n_trades = int(best_stats["n_trades"]) if best_stats.get("n_trades") is not None else None
            if len(date_range) == 2 and best_stats.get("total_return") is not None:
                try:
                    d0 = datetime.fromisoformat(str(date_range[0])[:10])
                    d1 = datetime.fromisoformat(str(date_range[1])[:10])
                    yrs = max((d1 - d0).days / 365.25, 0.25)
                    cagr_full = round(((1.0 + float(best_stats["total_return"])) ** (1.0 / yrs) - 1.0) * 100.0, 2)
                except Exception:
                    cagr_full = None

        bh_cagr_pct = to_pct(bh.get("cagr")) if bh else None
        bh_max_dd_pct = to_pct(bh.get("max_dd")) if bh else None

        # Extract clean parameter dictionary (exclude metric keys)
        metric_keys = {
            "score_full", "score_train", "score_valid", "score_blend", "score_low_dd",
            "cagr_full", "cagr_valid", "max_dd_full", "max_dd_valid", "max_dd_blend",
            "sharpe_full", "n_trades_full", "final_full", "n_stop", "n_override",
            "ann_return", "sharpe", "max_dd", "win_rate", "trades", "avg_hold_hours",
            "end_value", "score", "total_return", "max_drawdown", "sharpe_daily",
            "sharpe_bar", "final_equity", "n_trades", "train", "valid", "full",
            "buy_signals_full", "sell_signals_full", "combo_score",
        }
        param_source = best_params if best_params else best
        clean_params = {
            k: v
            for k, v in param_source.items()
            if k not in metric_keys and not isinstance(v, (dict, list))
        }

        experiments.append(
            {
                "note_name": stem,
                "json_file": path.name,
                "symbol": symbol,
                "etf_note": ETF_CATALOG[symbol]["note"],
                "family": family,
                "category": category,
                "period": period,
                "run_date": run_date,
                "bars": int(bars) if bars is not None else None,
                "range_start": str(date_range[0])[:10] if len(date_range) >= 1 else "",
                "range_end": str(date_range[1])[:10] if len(date_range) >= 2 else "",
                "split_valid": split_valid[:10] if split_valid else "",
                "rules": str(data.get("rules") or data.get("align") or data.get("objective") or ""),
                "cagr_pct": cagr_full,
                "cagr_valid_pct": cagr_valid,
                "max_dd_pct": max_dd_full,
                "max_dd_valid_pct": max_dd_valid,
                "sharpe": sharpe_full,
                "score_blend": score_blend,
                "n_trades": n_trades,
                "total_return_pct": total_return_pct,
                "bh_cagr_pct": bh_cagr_pct,
                "bh_max_dd_pct": bh_max_dd_pct,
                "params": clean_params,
            }
        )

    return experiments


def write_strategy_notes(
    families: List[Dict[str, Any]],
    experiments: List[Dict[str, Any]],
) -> None:
    out_dir = VAULT_DIR / "01-策略家族"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()

    exps_by_family: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for exp in experiments:
        if exp["family"]:
            exps_by_family[exp["family"]].append(exp)

    for fam in families:
        rel_exps = exps_by_family.get(fam["name"], [])
        best_cagr = max(
            [e["cagr_pct"] for e in rel_exps if e["cagr_pct"] is not None],
            default=None,
        )
        best_mdd = min(
            [e["max_dd_pct"] for e in rel_exps if e["max_dd_pct"] is not None],
            default=None,
        )

        cat_tag = fam["category"].replace("/", "-").replace(" ", "-")
        fm: Dict[str, Any] = {
            "title": fam["name"],
            "type": "strategy-family",
            "category": fam["category"],
            "symbol": fam["symbol"],
            "etf": f"[[{fam['etf_note']}]]",
            "period": fam["period"],
            "status": fam["status"],
            "snapshot_count": fam["snapshot_count"],
            "latest_date": fam["latest_date"],
            "latest_file": fam["latest_file"],
            "strategy_name": fam["strategy_name"],
            "oss_enabled": fam["oss_enabled"],
            "oss_bucket": fam["oss_bucket"] or "",
            "oss_prefix": fam["oss_prefix"] or "",
            "oss_prefix_conflict": fam["oss_prefix_conflict"],
            "append_tradelog": fam["uses_append_tradelog"],
            "delayed_put": fam["uses_delayed_put"],
            "after_hours_49": fam["uses_after_hours_49"],
            "t1_guard": fam["uses_t1_guard"],
            "experiment_count": len(rel_exps),
            "tags": ["strategy", f"strategy/{cat_tag}", f"period/{fam['period']}"],
        }
        if best_cagr is not None:
            fm["best_cagr_pct"] = best_cagr
        if best_mdd is not None:
            fm["best_max_dd_pct"] = best_mdd

        lines: List[str] = [yaml_dump_frontmatter(fm)]
        lines.append(f"# {fam['name']}\n")
        lines.append(
            f"- **策略类别**：{fam['category']}  \n"
            f"- **交易标的**：[[{fam['etf_note']}|{fam['symbol']} {ETF_CATALOG[fam['symbol']]['name']}]]  \n"
            f"- **K 线周期**：`{fam['period']}`  \n"
            f"- **当前状态**：`{fam['status']}`  \n"
            f"- **最新快照**：`{fam['latest_file']}`（共 `{fam['snapshot_count']}` 个历史快照）\n"
        )

        if fam["oss_prefix_conflict"]:
            peers_md = "、".join(fam["oss_conflict_peers"])
            conflict_prefix = (
                fam["working_copy_prefix"]
                if fam["working_copy_prefix"]
                and fam["working_copy_prefix"] != fam["oss_prefix"]
                else fam["oss_prefix"]
            )
            lines.append(
                "\n> [!danger] 检测到 Aliyun OSS 前缀冲突（高危实盘风险）\n"
                f"> 当前策略前缀 `{conflict_prefix}` 与 **{peers_md}** 重复！\n"
                "> 若两个策略同时在 `quantlily` 桶运行实盘，将互相覆盖 `position.json` 导致账本错乱。\n"
                "> 请立即按照 [[Aliyun OSS 账本与隔离规范]] 为其分配独立 `OSS_OBJECT_PREFIX` 与 `STRATEGY_NAME`。\n"
            )
        elif fam["oss_enabled"]:
            lines.append(
                "\n> [!success] Aliyun OSS 独立账本已配置\n"
                f"> Bucket：`{fam['oss_bucket']}` ｜ Prefix：`{fam['oss_prefix']}` ｜ 策略备注：`{fam['strategy_name']}`。\n"
                "> 遵循 [[Aliyun OSS 账本与隔离规范]] 与 [[QMT 实盘防坑手册]]。\n"
            )
        else:
            lines.append(
                "\n> [!info] 本地/回测研究策略\n"
                "> 最新快照尚未接入 Aliyun OSS HTTP 账本；上线实盘前请参照 [[Aliyun OSS 账本与隔离规范]] 补齐独立前缀与延迟写入。\n"
            )

        lines.append("\n## 实盘工程化特性检查\n")
        lines.append("")
        lines.append("| 检查项 | 状态 | 说明 |")
        lines.append("| --- | --- | --- |")
        lines.append(f"| OSS HTTP V1 账本 | {'已启用' if fam['oss_enabled'] else '未启用'} | Bucket `{fam['oss_bucket'] or '—'}` / Prefix `{fam['oss_prefix'] or '—'}` |")
        lines.append(f"| AppendObject 日志 (`tradelog_a.txt`) | {'已接入' if fam['uses_append_tradelog'] else '未接入'} | 避免 GET+PUT 历史全文触发非法 IP |")
        lines.append(f"| 成交后延迟 PUT (`OSS_PUT_AFTER_DEAL_SEC`) | {'已接入' if fam['uses_delayed_put'] else '未接入'} | 防止委托成交与定时器叠加写 OSS |")
        lines.append(f"| 15:00 盘后定价 (`prType=49`) | {'已支持' if fam['uses_after_hours_49'] else '未启用'} | 收盘 K 线在 15:00~15:30 窗口即时执行 |")
        lines.append(f"| T+1 / 买入日冻结保护 | {'已接入' if fam['uses_t1_guard'] else '未检测到'} | 避免实盘当日买入信号误触发卖出 |")
        lines.append(f"| QMT `pandas/ast` 启动修复 | {'已包含' if fam['uses_ast_fix'] else '未包含'} | 规避一创 QMT 残缺 `ast` 模块崩溃 |")

        if rel_exps:
            lines.append("\n## 关联参数优化实验\n")
            lines.append("")
            lines.append("| 实验档案 | 运行日期 | 全样本 CAGR (%) | 全样本 MaxDD (%) | 夏普 | 交易笔数 |")
            lines.append("| --- | --- | ---: | ---: | ---: | ---: |")
            for exp in sorted(rel_exps, key=lambda x: (x["cagr_pct"] or -999), reverse=True):
                cagr_s = f"{exp['cagr_pct']:.2f}" if exp["cagr_pct"] is not None else "—"
                mdd_s = f"{exp['max_dd_pct']:.2f}" if exp["max_dd_pct"] is not None else "—"
                sh_s = f"{exp['sharpe']:.2f}" if exp["sharpe"] is not None else "—"
                tr_s = str(exp["n_trades"]) if exp["n_trades"] is not None else "—"
                lines.append(
                    f"| [[{exp['note_name']}\\|{exp['note_name']}]] | {exp['run_date']} | {cagr_s} | {mdd_s} | {sh_s} | {tr_s} |"
                )

        if fam["matched_rows"]:
            lines.append("\n## 版本迭代记录（同步自 `策略版本记录.md`）\n")
            lines.append("")
            lines.append("| 日期 | 版本标签 | 快照文件 | 关键变更说明 |")
            lines.append("| --- | --- | --- | --- |")
            for r in fam["matched_rows"][-15:]:
                short_file = Path(r["version_file"]).name
                note_clean = r["note"].replace("|", "\\|")
                lines.append(f"| {r['date']} | {r['strategy']} | `{short_file}` | {note_clean} |")

        lines.append("\n## 相关导航\n")
        lines.append("- 返回 [[00-研究工作台]]")
        lines.append("- 打开数据库：[[策略家族总览.base]] ｜ [[参数优化排行榜.base]]")
        lines.append("- 查看可视化总图：[[策略架构与演进总图.canvas]] ｜ [[核心策略演进路线.canvas]]\n")

        (out_dir / f"{fam['name']}.md").write_text("\n".join(lines), encoding="utf-8")


def write_experiment_notes(experiments: List[Dict[str, Any]]) -> None:
    out_dir = VAULT_DIR / "02-参数优化实验"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()

    for exp in experiments:
        cat_tag = exp["category"].replace("/", "-").replace(" ", "-")
        fm: Dict[str, Any] = {
            "title": exp["note_name"],
            "type": "optimization-result",
            "source_json": exp["json_file"],
            "symbol": exp["symbol"],
            "etf": f"[[{exp['etf_note']}]]",
            "category": exp["category"],
            "period": exp["period"],
            "run_date": exp["run_date"],
            "tags": ["optimization", f"strategy/{cat_tag}", f"period/{exp['period']}"],
        }
        if exp["family"]:
            fm["strategy_family"] = f"[[{exp['family']}]]"
        if exp["bars"] is not None:
            fm["bars"] = exp["bars"]
        if exp["cagr_pct"] is not None:
            fm["cagr_pct"] = exp["cagr_pct"]
        if exp["cagr_valid_pct"] is not None:
            fm["cagr_valid_pct"] = exp["cagr_valid_pct"]
        if exp["max_dd_pct"] is not None:
            fm["max_dd_pct"] = exp["max_dd_pct"]
        if exp["max_dd_valid_pct"] is not None:
            fm["max_dd_valid_pct"] = exp["max_dd_valid_pct"]
        if exp["sharpe"] is not None:
            fm["sharpe"] = exp["sharpe"]
        if exp["score_blend"] is not None:
            fm["score_blend"] = exp["score_blend"]
        if exp["n_trades"] is not None:
            fm["n_trades"] = exp["n_trades"]
        if exp["bh_cagr_pct"] is not None:
            fm["bh_cagr_pct"] = exp["bh_cagr_pct"]
        if exp["bh_max_dd_pct"] is not None:
            fm["bh_max_dd_pct"] = exp["bh_max_dd_pct"]

        lines: List[str] = [yaml_dump_frontmatter(fm)]
        lines.append(f"# {exp['note_name']}\n")
        fam_link = f"[[{exp['family']}]]" if exp["family"] else "未归属特定目录"
        lines.append(
            f"- **来源文件**：`{exp['json_file']}`  \n"
            f"- **关联策略家族**：{fam_link}  \n"
            f"- **标的 / 周期**：[[{exp['etf_note']}|{exp['symbol']} {ETF_CATALOG[exp['symbol']]['name']}]] / `{exp['period']}`  \n"
            f"- **样本区间**：`{exp['range_start'] or '—'}` ~ `{exp['range_end'] or '—'}`（验证集切分：`{exp['split_valid'] or '—'}`，K 线数：`{exp['bars'] or '—'}`）\n"
        )

        if exp["rules"]:
            lines.append(f"\n> [!abstract] 优化口径与规则\n> {exp['rules']}\n")

        lines.append("\n## 绩效总览\n")
        lines.append("")
        lines.append("| 指标 | 最优参数表现 | 买入持有基准 |")
        lines.append("| --- | ---: | ---: |")
        lines.append(
            f"| 全样本年化 CAGR (%) | {exp['cagr_pct'] if exp['cagr_pct'] is not None else '—'} | {exp['bh_cagr_pct'] if exp['bh_cagr_pct'] is not None else '—'} |"
        )
        lines.append(
            f"| 验证集年化 CAGR (%) | {exp['cagr_valid_pct'] if exp['cagr_valid_pct'] is not None else '—'} | — |"
        )
        lines.append(
            f"| 全样本最大回撤 MaxDD (%) | {exp['max_dd_pct'] if exp['max_dd_pct'] is not None else '—'} | {exp['bh_max_dd_pct'] if exp['bh_max_dd_pct'] is not None else '—'} |"
        )
        lines.append(
            f"| 验证集最大回撤 MaxDD (%) | {exp['max_dd_valid_pct'] if exp['max_dd_valid_pct'] is not None else '—'} | — |"
        )
        lines.append(
            f"| 夏普比率 | {exp['sharpe'] if exp['sharpe'] is not None else '—'} | — |"
        )
        lines.append(
            f"| 交易笔数 | {exp['n_trades'] if exp['n_trades'] is not None else '—'} | 1 |"
        )

        if exp["params"]:
            lines.append("\n## 最优参数组合\n")
            lines.append("")
            lines.append("| 参数名 | 最优值 |")
            lines.append("| --- | --- |")
            for k, v in exp["params"].items():
                lines.append(f"| `{k}` | `{v}` |")

        lines.append("\n## 返回索引\n")
        lines.append("- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]\n")
        (out_dir / f"{exp['note_name']}.md").write_text("\n".join(lines), encoding="utf-8")


def write_etf_notes(
    families: List[Dict[str, Any]],
    experiments: List[Dict[str, Any]],
) -> None:
    out_dir = VAULT_DIR / "03-标的档案"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()

    for symbol, info in ETF_CATALOG.items():
        fam_list = [f for f in families if f["symbol"] == symbol]
        exp_list = [e for e in experiments if e["symbol"] == symbol]

        fm = {
            "title": f"{symbol} {info['name']}",
            "type": "etf-profile",
            "symbol": symbol,
            "market": info["market"],
            "aliases": info["aliases"],
            "strategy_count": len(fam_list),
            "experiment_count": len(exp_list),
            "tags": ["etf", f"market/{info['market']}"],
        }

        lines: List[str] = [yaml_dump_frontmatter(fm)]
        lines.append(f"# {symbol} {info['name']}\n")
        lines.append(f"> [!info] 标的定位\n> {info['notes']}\n")

        lines.append("## 动态策略家族视图（内嵌 Obsidian Base）\n")
        lines.append(
            "```base\n"
            "filters:\n"
            "  and:\n"
            '    - \'type == "strategy-family"\'\n'
            '    - \'symbol == this.symbol\'\n'
            "properties:\n"
            "  note.category:\n"
            '    displayName: "策略类别"\n'
            "  note.period:\n"
            '    displayName: "周期"\n'
            "  note.status:\n"
            '    displayName: "状态"\n'
            "  note.oss_prefix:\n"
            '    displayName: "OSS 前缀"\n'
            "  note.snapshot_count:\n"
            '    displayName: "快照数"\n'
            "views:\n"
            "  - type: table\n"
            '    name: "关联策略家族"\n'
            "    sort:\n"
            "      - property: snapshot_count\n"
            "        direction: DESC\n"
            "    order:\n"
            "      - file.name\n"
            "      - category\n"
            "      - period\n"
            "      - status\n"
            "      - oss_prefix\n"
            "      - snapshot_count\n"
            "```\n"
        )

        if exp_list:
            lines.append("## 动态参数优化对比（内嵌 Obsidian Base）\n")
            lines.append(
                "```base\n"
                "filters:\n"
                "  and:\n"
                '    - \'type == "optimization-result"\'\n'
                '    - \'symbol == this.symbol\'\n'
                "formulas:\n"
                "  calmar: 'if(cagr_pct && max_dd_pct && max_dd_pct > 0, (cagr_pct / max_dd_pct).round(2), \"\")'\n"
                "properties:\n"
                "  note.period:\n"
                '    displayName: "周期"\n'
                "  note.cagr_pct:\n"
                '    displayName: "CAGR (%)"\n'
                "  note.max_dd_pct:\n"
                '    displayName: "MaxDD (%)"\n'
                "  formula.calmar:\n"
                '    displayName: "Calmar"\n'
                "  note.sharpe:\n"
                '    displayName: "Sharpe"\n'
                "views:\n"
                "  - type: table\n"
                '    name: "参数优化排行榜"\n'
                "    sort:\n"
                "      - property: cagr_pct\n"
                "        direction: DESC\n"
                "    order:\n"
                "      - file.name\n"
                "      - period\n"
                "      - cagr_pct\n"
                "      - max_dd_pct\n"
                "      - formula.calmar\n"
                "      - sharpe\n"
                "    summaries:\n"
                "      cagr_pct: Average\n"
                "      max_dd_pct: Min\n"
                "```\n"
            )

        lines.append("## 静态索引（便于反向链接与图谱浏览）\n")
        for f in fam_list:
            lines.append(f"- 策略家族：[[{f['name']}]]（`{f['period']}` / `{f['status']}`）")
        for e in exp_list[:12]:
            cagr_s = f"CAGR {e['cagr_pct']}%" if e["cagr_pct"] is not None else "待补全"
            lines.append(f"- 优化实验：[[{e['note_name']}]]（{cagr_s}）")

        lines.append("\n- 返回 [[00-研究工作台]]\n")
        (out_dir / f"{info['note']}.md").write_text("\n".join(lines), encoding="utf-8")


def write_runbook_notes(
    families: List[Dict[str, Any]],
    conflicts: Dict[str, List[str]],
    duplicates: List[Tuple[int, str]],
    unlogged_latest: List[str],
) -> None:
    out_dir = VAULT_DIR / "04-实盘运维与规范"
    out_dir.mkdir(parents=True, exist_ok=True)

    today_str = date.today().isoformat()

    # 1. Aliyun OSS Ledger & Isolation Runbook (with live audit results!)
    oss_fm = {
        "title": "Aliyun OSS 账本与隔离规范",
        "type": "runbook",
        "oss_bucket": "quantlily",
        "updated": today_str,
        "conflict_count": len(conflicts),
        "tags": ["live-ops", "oss", "audit"],
    }
    oss_lines = [
        yaml_dump_frontmatter(oss_fm),
        "# Aliyun OSS 账本与隔离规范\n",
        "> [!important] 统一 Bucket 铁律（来自仓库 `AGENTS.md`）\n"
        "> 所有实盘策略 `OSS_BUCKET_NAME` 一律固定为 ==`quantlily`==，Endpoint 为 `https://quantlily.oss-cn-shanghai.aliyuncs.com`。\n"
        "> 策略之间**严格通过不同的 `OSS_OBJECT_PREFIX` 与 `STRATEGY_NAME` 隔离账本**，严禁换桶或共用前缀。\n",
    ]

    if conflicts:
        conflict_callout = ["> [!danger] 本次自动审计发现 OSS 前缀冲突"]
        for pf, owners in sorted(conflicts.items()):
            conflict_callout.append(f"> - 前缀 `{pf}` 被多个策略共用：**{'**、**'.join(owners)}**")
        conflict_callout.append(
            "> 请在上线实盘前为冲突策略分配独立前缀，避免 `position.json` 互相覆盖！"
        )
        oss_lines.append("\n" + "\n".join(conflict_callout) + "\n")

    oss_lines.extend(
        [
            "\n## HTTP + V1 签名标准（无 `oss2` 依赖）\n",
            "QMT 精简 Python 环境常缺少 `oss2` 或限制本地 FileIO，实盘策略统一采用 `requests` + 经典 V1 HMAC-SHA1 签名：\n",
            "",
            "| 要素 | 规范 |",
            "| --- | --- |",
            "| Endpoint | `https://quantlily.oss-cn-shanghai.aliyuncs.com` |",
            "| Object URL | `endpoint + '/' + urllib.parse.quote(object_key, safe='/')` |",
            "| Canonical Resource | `/quantlily/<object_key>` |",
            "| 持仓账本 | `<OSS_OBJECT_PREFIX>position.json`（含 `_available_cash`、`buy_date`、`trs_stop`） |",
            "| 交易日志 | `<OSS_OBJECT_PREFIX>tradelog_a.txt`（推荐 `AppendObject` 只追加，禁止 GET 全文再 PUT） |",
            "| 密钥管理 | 读取 `OSS_ACCESS_KEY_ID` / `OSS_ACCESS_KEY_SECRET` 环境变量，严禁明文入库 |",
            "\n## 当前全部已配置 OSS 前缀清单\n",
            "",
            "| 策略家族 | 标的 | OSS 前缀 | 冲突状态 | 日志模式 |",
            "| --- | --- | --- | --- | --- |",
        ]
    )

    for fam in sorted([f for f in families if f["oss_enabled"]], key=lambda x: x["oss_prefix"]):
        flag = "[冲突]" if fam["oss_prefix_conflict"] else "[独立]"
        prefix_disp = f"`{fam['oss_prefix']}`"
        if fam["working_copy_prefix"] and fam["working_copy_prefix"] != fam["oss_prefix"]:
            prefix_disp += f"（工作版：`{fam['working_copy_prefix']}`）"
        log_mode = "AppendObject (`tradelog_a.txt`)" if fam["uses_append_tradelog"] else "PUT (`tradelog.txt`)"
        oss_lines.append(
            f"| [[{fam['name']}\\|{fam['name']}]] | [[{fam['etf_note']}\\|{fam['symbol']}]] | {prefix_disp} | {flag} | {log_mode} |"
        )

    oss_lines.extend(
        [
            "\n## 关联文档\n",
            "- [[QMT 实盘防坑手册]]",
            "- [[策略家族总览.base#OSS 账本与冲突审计]]",
            "- [[00-研究工作台]]\n",
        ]
    )
    (out_dir / "Aliyun OSS 账本与隔离规范.md").write_text("\n".join(oss_lines), encoding="utf-8")

    # 2. QMT Live-Ops Playbook (distilled from 190+ real incident fixes in 策略版本记录.md)
    qmt_fm = {
        "title": "QMT 实盘防坑手册",
        "type": "runbook",
        "updated": today_str,
        "tags": ["live-ops", "qmt", "checklist"],
    }
    qmt_lines = [
        yaml_dump_frontmatter(qmt_fm),
        "# QMT 实盘防坑手册\n",
        "本手册提炼自 `策略版本记录.md` 中数十次实盘故障排查与版本演进（覆盖 [[ETF动量轮动5m]]、[[XGBoost159949策略60m再预测覆盖]]、[[159622vwap30m]]、[[159622vwap60m]]、[[趋势线策略_159622_60m买2条]]）。\n",
        "\n## 1. 防一创「非法 IP」停策略（最高频实盘坑）\n",
        "> [!warning] 核心触发原因\n"
        "> 在 `deal_callback`、整点训练定时器或 2s flush 中高频连续执行 OSS `GET + PUT`（尤其是拉取整份 `tradelog.txt` 再上传），会触发券商风控判为「非法 IP」直接停掉策略。\n",
        "- `deal_callback` **只更新内存账本**，绝不直连网络 PUT；统一交给主线程 2s flush 定时器。\n"
        "- 成交后延迟写入：`OSS_PUT_AFTER_DEAL_SEC = 60`（未到点直接跳过，禁止在回调内 `sleep`）。\n"
        "- 同一轮 flush 只写 `position.json` 或 `tradelog`，PUT 最小间隔 ≥ 2.5~3.0s。\n"
        "- 日志改用 `AppendObject` 长期追加单一 `tradelog_a.txt`，**彻底禁止 GET 历史全文**。\n",
        "\n## 2. T+1 / T+2 仓位与重启一致性\n",
        "- 实盘只读 OSS 账本仓位（避免与手工仓或其他策略混仓），但买入预算取 `min(柜台可用, OSS._available_cash) × POSITION_CASH_PCT × 0.999`。\n"
        "- 账本必须持久化 `buy_date` 与 `trs_stop`：买入当日跳过跟踪止损与破线卖（A 股 ETF T+1），重启后 `trs_stop = max(OSS, 最新锚价)`。\n"
        "- XGBoost 60m 重启时保留 `last_trained` 标记：已训本根不再重训补单；早盘不把昨日 15:00 的 `last_trained` 清空。\n",
        "\n## 3. 15:00 收盘 K 线与盘口扫单\n",
        "- 15:00 收盘信号走当日 **15:00~15:30 盘后定价**（`passorder` `prType=49` / `PRTP_AFTER_FIX_PRICE`），右边界需包含 `15:30:59.999999`，过窗口自动作废不隔夜补单。\n"
        "- 盘中限价扫单优先覆盖 3~5 档盘口并控制滑点上限（如 `LIVE_SWEEP_MAX_PCT=0.3%`），超时撤单重挂前须先重算可卖量与 T+1 冻结状态。\n",
        "\n## 4. QMT 运行环境兼容修复\n",
        "- **残缺 `ast` 崩溃**：一创 QMT 执行策略时可能注入残缺 `ast` 导致 `import pandas` 报 `module 'ast' has no attribute 'mod'`，须在导入前从标准库 `Lib/ast.py` 强制重载完整 `ast`。\n"
        "- **旧版 pandas 兼容**：避免 `Rolling.rank` 等高版本方法，改用窗口手工分位计算。\n"
        "- **规避 `lxml` 崩溃**：引用 Tushare 时用 `importlib.util.spec_from_file_location` 加载 `DataApi`。\n",
        "\n## 5. 本次 `策略版本记录.md` 同步健康检查\n",
        f"- 重复记录行数：`{len(duplicates)}` 条"
        + (f"（第 {duplicates[0][0]} 行：`{duplicates[0][1]}`）" if duplicates else "（无重复）")
        + "\n"
        + f"- `version/` 中尚未登记至 `策略版本记录.md` 的最新快照：`{len(unlogged_latest)}` 个\n",
    ]
    if unlogged_latest:
        qmt_lines.append("")
        for item in unlogged_latest[:10]:
            qmt_lines.append(f"  - `{item}`")
    qmt_lines.extend(
        [
            "\n## 关联导航\n",
            "- [[Aliyun OSS 账本与隔离规范]]",
            "- [[核心策略演进路线.canvas]]",
            "- [[00-研究工作台]]\n",
        ]
    )
    (out_dir / "QMT 实盘防坑手册.md").write_text("\n".join(qmt_lines), encoding="utf-8")


def write_bases() -> None:
    """Write valid Obsidian Bases (.base) YAML files with explicit quoting."""
    strategy_base_yaml = """filters:
  and:
    - 'file.ext == "md"'
    - 'type == "strategy-family"'

formulas:
  oss_badge: 'if(oss_prefix_conflict, "[冲突]", if(oss_enabled, "[独立]", "[本地]"))'
  hardening_score: '(if(oss_enabled, 1, 0) + if(append_tradelog, 1, 0) + if(delayed_put, 1, 0) + if(t1_guard, 1, 0) + if(after_hours_49, 1, 0)).toString() + "/5"'
  calmar_est: 'if(best_cagr_pct && best_max_dd_pct && best_max_dd_pct > 0, (best_cagr_pct / best_max_dd_pct).round(2), "")'

properties:
  note.category:
    displayName: "策略类别"
  note.symbol:
    displayName: "标的"
  note.period:
    displayName: "周期"
  note.status:
    displayName: "状态"
  note.snapshot_count:
    displayName: "快照数"
  note.latest_date:
    displayName: "最近更新"
  note.oss_prefix:
    displayName: "OSS 前缀"
  note.best_cagr_pct:
    displayName: "最优 CAGR (%)"
  note.best_max_dd_pct:
    displayName: "最低回撤 (%)"
  formula.oss_badge:
    displayName: "OSS 审计"
  formula.hardening_score:
    displayName: "实盘完备度"
  formula.calmar_est:
    displayName: "最优 Calmar"

views:
  - type: table
    name: "全部策略家族"
    groupBy:
      property: category
      direction: ASC
    sort:
      - property: snapshot_count
        direction: DESC
      - property: latest_date
        direction: DESC
    order:
      - file.name
      - symbol
      - period
      - status
      - snapshot_count
      - latest_date
      - formula.oss_badge
      - formula.hardening_score
      - best_cagr_pct
    summaries:
      snapshot_count: Sum
      best_cagr_pct: Max

  - type: table
    name: "OSS 账本与冲突审计"
    filters:
      and:
        - 'oss_enabled == true'
    sort:
      - property: oss_prefix_conflict
        direction: DESC
      - property: oss_prefix
        direction: ASC
    order:
      - file.name
      - symbol
      - oss_prefix
      - formula.oss_badge
      - append_tradelog
      - delayed_put
      - t1_guard
      - after_hours_49
      - formula.hardening_score
    summaries:
      oss_prefix_conflict: Checked
      append_tradelog: Checked
      delayed_put: Checked

  - type: kanban
    name: "生命周期看板"
    groupBy:
      property: note.status
      direction: ASC
    groupOrder:
      - "实盘主力"
      - "实盘候选"
      - "实验验证"
      - "研究归档"
    order:
      - file.name
      - symbol
      - period
      - formula.oss_badge
      - snapshot_count

  - type: cards
    name: "策略画廊"
    sort:
      - property: snapshot_count
        direction: DESC
    order:
      - file.name
      - category
      - symbol
      - status
      - formula.oss_badge
      - formula.calmar_est
"""

    opt_base_yaml = """filters:
  and:
    - 'file.ext == "md"'
    - 'type == "optimization-result"'

formulas:
  calmar: 'if(cagr_pct && max_dd_pct && max_dd_pct > 0, (cagr_pct / max_dd_pct).round(2), "")'
  alpha_vs_bh: 'if(cagr_pct && bh_cagr_pct, (cagr_pct - bh_cagr_pct).round(2), "")'
  valid_calmar: 'if(cagr_valid_pct && max_dd_valid_pct && max_dd_valid_pct > 0, (cagr_valid_pct / max_dd_valid_pct).round(2), "")'
  tier: 'if(cagr_pct && max_dd_pct && max_dd_pct > 0 && (cagr_pct / max_dd_pct) >= 2.0, "A级", if(cagr_pct && max_dd_pct && max_dd_pct > 0 && (cagr_pct / max_dd_pct) >= 1.0, "B级", "观察"))'

properties:
  note.symbol:
    displayName: "标的"
  note.category:
    displayName: "策略类别"
  note.period:
    displayName: "周期"
  note.run_date:
    displayName: "运行日期"
  note.cagr_pct:
    displayName: "全样本 CAGR (%)"
  note.max_dd_pct:
    displayName: "全样本 MaxDD (%)"
  note.cagr_valid_pct:
    displayName: "验证集 CAGR (%)"
  note.max_dd_valid_pct:
    displayName: "验证集 MaxDD (%)"
  note.sharpe:
    displayName: "Sharpe"
  note.n_trades:
    displayName: "交易笔数"
  note.bh_cagr_pct:
    displayName: "B&H CAGR (%)"
  formula.calmar:
    displayName: "Calmar"
  formula.alpha_vs_bh:
    displayName: "超额 CAGR (%)"
  formula.valid_calmar:
    displayName: "验证 Calmar"
  formula.tier:
    displayName: "评级"

views:
  - type: table
    name: "全量优化排行榜"
    sort:
      - property: formula.calmar
        direction: DESC
      - property: cagr_pct
        direction: DESC
    order:
      - file.name
      - symbol
      - category
      - period
      - formula.tier
      - cagr_pct
      - max_dd_pct
      - formula.calmar
      - sharpe
      - formula.alpha_vs_bh
      - n_trades
    summaries:
      cagr_pct: Average
      max_dd_pct: Min
      sharpe: Max

  - type: table
    name: "高卡玛策略榜"
    filters:
      and:
        - 'cagr_pct >= 20'
        - 'max_dd_pct <= 25'
    sort:
      - property: formula.calmar
        direction: DESC
    order:
      - file.name
      - symbol
      - period
      - cagr_pct
      - max_dd_pct
      - formula.calmar
      - cagr_valid_pct
      - max_dd_valid_pct
      - sharpe
    summaries:
      cagr_pct: Average
      max_dd_pct: Average
      sharpe: Average

  - type: table
    name: "按标的分组对比"
    groupBy:
      property: symbol
      direction: ASC
    sort:
      - property: cagr_pct
        direction: DESC
    order:
      - file.name
      - category
      - period
      - cagr_pct
      - max_dd_pct
      - formula.calmar
      - bh_cagr_pct
      - formula.alpha_vs_bh
    summaries:
      cagr_pct: Max
      max_dd_pct: Min

  - type: table
    name: "样本外验证榜"
    filters:
      and:
        - 'cagr_valid_pct > 0'
    sort:
      - property: cagr_valid_pct
        direction: DESC
    order:
      - file.name
      - symbol
      - period
      - cagr_valid_pct
      - max_dd_valid_pct
      - formula.valid_calmar
      - cagr_pct
      - sharpe
    summaries:
      cagr_valid_pct: Average
      max_dd_valid_pct: Min
"""

    (VAULT_DIR / "策略家族总览.base").write_text(strategy_base_yaml, encoding="utf-8")
    (VAULT_DIR / "参数优化排行榜.base").write_text(opt_base_yaml, encoding="utf-8")


def write_canvases(conflicts: Dict[str, List[str]]) -> None:
    """Write two spec-compliant JSON Canvas 1.0 files with CJK-friendly widths."""
    # Canvas 1: Architecture & Strategy-to-ETF-to-Infra Map
    nodes_1: List[Dict[str, Any]] = []
    edges_1: List[Dict[str, Any]] = []

    def add_node(lst: List[Dict[str, Any]], key: str, payload: Dict[str, Any]) -> str:
        nid = deterministic_hex_id(key)
        node = {"id": nid}
        node.update(payload)
        lst.append(node)
        return nid

    def add_edge(
        lst: List[Dict[str, Any]],
        key: str,
        src: str,
        dst: str,
        from_side: str = "right",
        to_side: str = "left",
        label: str = "",
        color: Optional[str] = None,
    ) -> None:
        edge: Dict[str, Any] = {
            "id": deterministic_hex_id(key),
            "fromNode": src,
            "fromSide": from_side,
            "toNode": dst,
            "toSide": to_side,
            "toEnd": "arrow",
        }
        if label:
            edge["label"] = label
        if color:
            edge["color"] = color
        lst.append(edge)

    # Groups first (lowest z-index)
    add_node(
        nodes_1,
        "c1_grp_etf",
        {"type": "group", "x": 0, "y": 0, "width": 460, "height": 1120, "label": "一、核心交易标的池 (ETF)", "color": "5"},
    )
    add_node(
        nodes_1,
        "c1_grp_strat",
        {"type": "group", "x": 580, "y": 0, "width": 520, "height": 1120, "label": "二、主力实盘与候选策略家族", "color": "4"},
    )
    add_node(
        nodes_1,
        "c1_grp_infra",
        {"type": "group", "x": 1220, "y": 0, "width": 520, "height": 640, "label": "三、QMT 实盘与 Aliyun OSS 基础设施", "color": "6"},
    )
    add_node(
        nodes_1,
        "c1_grp_audit",
        {"type": "group", "x": 1220, "y": 700, "width": 520, "height": 420, "label": "四、本次自动审计发现（实盘高危预警）", "color": "1"},
    )

    # Column 1: ETF File Nodes (CJK width = 380)
    fp = CANVAS_FILE_PREFIX
    etf_159622 = add_node(
        nodes_1,
        "c1_etf_159622",
        {"type": "file", "x": 40, "y": 60, "width": 380, "height": 220, "file": f"{fp}03-标的档案/159622.SZ.md", "color": "5"},
    )
    etf_159949 = add_node(
        nodes_1,
        "c1_etf_159949",
        {"type": "file", "x": 40, "y": 320, "width": 380, "height": 220, "file": f"{fp}03-标的档案/159949.SZ.md", "color": "5"},
    )
    etf_588200 = add_node(
        nodes_1,
        "c1_etf_588200",
        {"type": "file", "x": 40, "y": 580, "width": 380, "height": 220, "file": f"{fp}03-标的档案/588200.SH.md", "color": "5"},
    )
    etf_multi = add_node(
        nodes_1,
        "c1_etf_multi",
        {"type": "file", "x": 40, "y": 840, "width": 380, "height": 220, "file": f"{fp}03-标的档案/多标的ETF轮动池.md", "color": "5"},
    )

    # Column 2: Strategy Family File Nodes (CJK width = 440)
    st_159622_vwap30 = add_node(
        nodes_1,
        "c1_st_159622_vwap30",
        {"type": "file", "x": 620, "y": 60, "width": 440, "height": 180, "file": f"{fp}01-策略家族/159622vwap30m.md", "color": "4"},
    )
    st_159622_tl = add_node(
        nodes_1,
        "c1_st_159622_tl",
        {"type": "file", "x": 620, "y": 270, "width": 440, "height": 180, "file": f"{fp}01-策略家族/趋势线策略_159622_60m买2条.md", "color": "4"},
    )
    st_159949_xgb = add_node(
        nodes_1,
        "c1_st_159949_xgb",
        {"type": "file", "x": 620, "y": 480, "width": 440, "height": 180, "file": f"{fp}01-策略家族/XGBoost159949策略60m再预测覆盖.md", "color": "4"},
    )
    st_588200_vwap30 = add_node(
        nodes_1,
        "c1_st_588200_vwap30",
        {"type": "file", "x": 620, "y": 690, "width": 440, "height": 180, "file": f"{fp}01-策略家族/vwap58820030m.md", "color": "1"},
    )
    st_etf_rot = add_node(
        nodes_1,
        "c1_st_etf_rot",
        {"type": "file", "x": 620, "y": 900, "width": 440, "height": 180, "file": f"{fp}01-策略家族/ETF动量轮动5m.md", "color": "4"},
    )

    # Column 3: Infra File Nodes + Live Audit Text Node
    infra_oss = add_node(
        nodes_1,
        "c1_infra_oss",
        {"type": "file", "x": 1260, "y": 60, "width": 440, "height": 250, "file": f"{fp}04-实盘运维与规范/Aliyun OSS 账本与隔离规范.md", "color": "6"},
    )
    infra_qmt = add_node(
        nodes_1,
        "c1_infra_qmt",
        {"type": "file", "x": 1260, "y": 350, "width": 440, "height": 250, "file": f"{fp}04-实盘运维与规范/QMT 实盘防坑手册.md", "color": "6"},
    )

    conflict_lines = ["## OSS 前缀冲突预警\n"]
    for pf, owners in sorted(conflicts.items()):
        conflict_lines.append(f"- `{pf}`：\n  {' vs '.join(owners)}")
    conflict_lines.append("\n**处置建议**：上线前立即拆分独立 `OSS_OBJECT_PREFIX` 与 `STRATEGY_NAME`，杜绝双写 `position.json`。")
    audit_node = add_node(
        nodes_1,
        "c1_audit_risk",
        {"type": "text", "x": 1260, "y": 760, "width": 440, "height": 320, "text": "\n".join(conflict_lines), "color": "1"},
    )

    # Edges
    add_edge(edges_1, "c1_e1", etf_159622, st_159622_vwap30, label="30m K012", color="5")
    add_edge(edges_1, "c1_e2", etf_159622, st_159622_tl, label="60m 趋势线 S11", color="5")
    add_edge(edges_1, "c1_e3", etf_159949, st_159949_xgb, label="60m 滚动预测", color="5")
    add_edge(edges_1, "c1_e4", etf_588200, st_588200_vwap30, label="30m K012", color="5")
    add_edge(edges_1, "c1_e5", etf_multi, st_etf_rot, label="5m 效率动量", color="5")

    add_edge(edges_1, "c1_e6", st_159622_vwap30, infra_oss, label="159622K01230m/", color="6")
    add_edge(edges_1, "c1_e7", st_159622_tl, infra_oss, label="159622Trendline60m/", color="6")
    add_edge(edges_1, "c1_e8", st_159949_xgb, infra_qmt, label="60s 延迟 PUT + T+1", color="6")
    add_edge(edges_1, "c1_e9", st_etf_rot, infra_qmt, label="AppendObject 日志", color="6")
    add_edge(edges_1, "c1_e10", st_588200_vwap30, audit_node, label="前缀撞车 159622K01230m/", color="1")
    add_edge(edges_1, "c1_e11", st_etf_rot, audit_node, label="V3 前缀与二阶轮动撞车", color="1")

    (VAULT_DIR / "策略架构与演进总图.canvas").write_text(
        json.dumps({"nodes": nodes_1, "edges": edges_1}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Canvas 2: Four Flagship Strategy Evolution Timelines
    nodes_2: List[Dict[str, Any]] = []
    edges_2: List[Dict[str, Any]] = []

    tracks = [
        (
            "track_k012",
            "路线 A：K012 VWAP（159622 / 588200）",
            "4",
            0,
            [
                ("v1~v5 基础版", "文华 K012 60m\nOSS HTTP V1 账本\n15:00 prType=49 盘后定价"),
                ("v6~v7.4 实盘加固", "T+2 持仓与卖出当根不买\ntrs_stop 写 OSS\n修复 pandas/ast + 60s 延迟 PUT"),
                ("30m v1.2~v2.0", "网格最优 50/5/5/12\nCAGR 34.4% / MDD 10.8%\n深跌距离武装反弹通道"),
                ("30m v2.4 最新版", "T+1 硬止损 3.0%\n3 档限价扫单降滑点\n3年年化 +43.4% / MDD -11.2%"),
            ],
        ),
        (
            "track_tl",
            "路线 B：趋势线 S11（159622 / 159949）",
            "5",
            340,
            [
                ("v1~v2.3 波动窗", "ATR% 弹性回看 24~160 根\n多触点 + 连续确认\n网格优 159949 CAGR 27.2%"),
                ("v2.5~v2.8 OSS 实盘", "只读 OSS 账本 + 人工线\n159622 60m CAGR 27.5% / MDD 12.8%\n五档覆盖 + T+1 冻结"),
                ("30m v2.5aj~ap", "结构位随高量柱下移\n左峰突破根量能 1.5x\n低于结构位禁买 + 紧邻孕线过滤"),
                ("30m v2.6e 干净版", "TRS 6% + T0 禁计\nFib 0.03/0.25 精调\n3年 +362.8% / MDD -7.7% / Calmar 8.69"),
            ],
        ),
        (
            "track_xgb",
            "路线 C：XGBoost 60m 滚动预测（159949 / 159622）",
            "6",
            680,
            [
                ("v1~v4.2 账本化", "纯 OSS 账本 `_available_cash`\n净值预算 -> 一次性全仓买卖\n保留 5 元买满整手"),
                ("v5~v5.4.6 防非法 IP", "增强 K 线/均线/波动特征\n`tradelog_a.txt` AppendObject\n成交后 60s 延迟 PUT"),
                ("v5.4.12~v5.4.14 稳态", "已训本根不重训不补单\n补齐实盘 T+1 `buy_date`\n早盘保留昨日 `last_trained`"),
                ("v5.5~v5.5.2 无覆盖分支", "关闭再预测覆盖 + 硬止损 8%\nLOOKBACK=80, WINDOW=150, p=0.55\n卖出只看 OSS 账本仓位"),
            ],
        ),
        (
            "track_rot",
            "路线 D：ETF 效率动量轮动 5m",
            "2",
            1020,
            [
                ("v1~v8 信号成型", "09:40 交易价 + 止损当日不买回\n持仓动量下降退出\n沪深 300 震荡空仓过滤"),
                ("v9~v25 OSS 纯账本", "纯 HTTP V1 账本脱离柜台\n连续 2 根 5m 收盘破线止损\n卖单指定价 10s 超时重挂"),
                ("v31~v36.7 实盘抗压", "等柜台资金覆盖再买\ntick 抬价 + 60s 延迟 PUT\n`tradelog_a.txt` 追加日志"),
                ("v36.11~v36.12 进化", "换仓得分滞后 / 震荡持仓保护\n20 日波动率仓位缩放 25%~100%\n保持 V2 独立前缀隔离"),
            ],
        ),
    ]

    for t_key, t_label, t_color, y_base, stages in tracks:
        add_node(
            nodes_2,
            f"c2_grp_{t_key}",
            {"type": "group", "x": 0, "y": y_base, "width": 1920, "height": 280, "label": t_label, "color": t_color},
        )
        prev_id: Optional[str] = None
        for idx, (st_title, st_body) in enumerate(stages):
            x_pos = 40 + idx * 470
            nid = add_node(
                nodes_2,
                f"c2_{t_key}_{idx}",
                {
                    "type": "text",
                    "x": x_pos,
                    "y": y_base + 50,
                    "width": 410,
                    "height": 190,
                    "text": f"### {st_title}\n\n{st_body}",
                    "color": t_color,
                },
            )
            if prev_id is not None:
                add_edge(edges_2, f"c2_e_{t_key}_{idx}", prev_id, nid, color=t_color)
            prev_id = nid

    (VAULT_DIR / "核心策略演进路线.canvas").write_text(
        json.dumps({"nodes": nodes_2, "edges": edges_2}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_knap_template() -> None:
    tpl_dir = VAULT_DIR / "templates"
    tpl_dir.mkdir(parents=True, exist_ok=True)
    template = """---
{{ title | yaml_property:"title" }}
type: optimization-result
{{ code | yaml_property:"symbol" }}
{{ generated_at | yaml_property:"run_date" }}
{{ bars | yaml_property:"bars" }}
tags:
  - optimization
  - knap-generated
---

# {{ title | trim }}

{% if rules %}
> [!abstract] 回测口径
> {{ rules }}
{% endif %}

## 核心指标

| 指标 | 全样本最优 | 买入持有基准 |
| --- | ---: | ---: |
| CAGR | {{ best.cagr_full }} | {{ buy_hold.cagr }} |
| MaxDD | {{ best.max_dd_full }} | {{ buy_hold.max_dd }} |
| Sharpe | {{ best.sharpe_full }} | {{ buy_hold.sharpe }} |
| 交易笔数 | {{ best.n_trades_full }} | {{ buy_hold.n_trades }} |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
"""
    (tpl_dir / "optimize_result.knap.md").write_text(template, encoding="utf-8")


def write_home_dashboard(
    families: List[Dict[str, Any]],
    experiments: List[Dict[str, Any]],
    conflicts: Dict[str, List[str]],
    duplicates: List[Tuple[int, str]],
    unlogged_latest: List[str],
) -> None:
    today_str = date.today().isoformat()
    oss_count = sum(1 for f in families if f["oss_enabled"])
    total_snapshots = sum(f["snapshot_count"] for f in families)

    fm = {
        "title": "量化策略研究与实盘工作台",
        "type": "moc",
        "updated": today_str,
        "strategy_families": len(families),
        "total_snapshots": total_snapshots,
        "optimization_experiments": len(experiments),
        "oss_conflict_count": len(conflicts),
        "tags": ["moc", "quant-workspace", "obsidian"],
    }

    lines = [
        yaml_dump_frontmatter(fm),
        "# 量化策略研究与实盘工作台\n",
        "欢迎来到由 `sync_obsidian_vault.py` 从当前工作区（`version/`、`策略版本记录.md`、30+ 份 `*_optimize_result.json`）自动构建的 **Obsidian 知识库与实时审计中心**。\n",
        f"> [!abstract] 工作区资产总览（同步日期：{today_str}）\n"
        f"> - **策略家族**：`{len(families)}` 个（覆盖 `{total_snapshots}` 个历史版本快照，其中 `{oss_count}` 个已接入 `quantlily` OSS 账本）\n"
        f"> - **参数优化实验**：`{len(experiments)}` 份结构化回测 JSON 已入库（支持 Calmar / 超额收益动态公式排序）\n"
        f"> - **自动健康审计**：发现 ==`{len(conflicts)}` 处 OSS 前缀冲突==、`{len(duplicates)}` 条版本表重复行、`{len(unlogged_latest)}` 个未登记最新快照\n",
    ]

    if conflicts:
        home_callout = [
            "> [!danger] 高优先级实盘行动项：立即修复 OSS 前缀冲突",
            "> 详见 [[Aliyun OSS 账本与隔离规范]] 与下方嵌入式审计视图：",
        ]
        for pf, owners in sorted(conflicts.items()):
            home_callout.append(f"> - `{pf}` 被 **{'** 与 **'.join(owners)}** 共用")
        lines.append("\n" + "\n".join(home_callout) + "\n")

    lines.extend(
        [
            "\n## 1. 可视化白板（JSON Canvas）\n",
            "- [[策略架构与演进总图.canvas]] — 一图打通 **ETF 标的 → 策略家族 → OSS/QMT 运维规范 → 实时冲突预警**\n"
            "- [[核心策略演进路线.canvas]] — 4 条主力策略线（K012 VWAP / 趋势线 S11 / XGBoost 60m / ETF 动量轮动）版本演进流程图\n",
            "\n## 2. 嵌入式动态数据库（Obsidian Bases）\n",
            "### OSS 账本与冲突审计\n",
            "![[策略家族总览.base#OSS 账本与冲突审计]]\n",
            "### 高卡玛参数优化榜（CAGR ≥ 20% 且 MaxDD ≤ 25%）\n",
            "![[参数优化排行榜.base#高卡玛策略榜]]\n",
            "\n## 3. 核心标的档案（内置按标的动态过滤视图）\n",
            "",
            "| 标的档案 | 名称 | 市场 | 策略家族数 | 优化实验数 |",
            "| --- | --- | --- | ---: | ---: |",
        ]
    )

    for sym, info in ETF_CATALOG.items():
        fc = sum(1 for f in families if f["symbol"] == sym)
        ec = sum(1 for e in experiments if e["symbol"] == sym)
        lines.append(
            f"| [[{info['note']}\\|{sym}]] | {info['name']} | {info['market']} | {fc} | {ec} |"
        )

    lines.extend(
        [
            "\n## 4. 实盘运维与规范手册\n",
            "- [[Aliyun OSS 账本与隔离规范]] — `quantlily` 统一桶规范、HTTP V1 签名、全量前缀台账与冲突审计\n"
            "- [[QMT 实盘防坑手册]] — 防一创非法 IP、AppendObject、60s 延迟 PUT、T+1/T+2、15:00 `prType=49` 与 `pandas/ast` 修复\n",
            "\n## 5. 持续同步命令\n",
            "每次新增策略快照或跑完网格搜参 JSON 后，在仓库根目录执行：\n",
            "```bash\n"
            "python3 sync_obsidian_vault.py --validate\n"
            "```\n",
            "若本机安装了 Knap CLI，也可用 `obsidian_vault/templates/optimize_result.knap.md` 直接渲染单份或批量优化 JSON。\n",
        ]
    )

    (VAULT_DIR / "00-研究工作台.md").write_text("\n".join(lines), encoding="utf-8")


def validate_vault() -> Tuple[bool, List[str], Dict[str, int]]:
    """Validate all Markdown frontmatter/wikilinks, Bases YAML, and JSON Canvas files."""
    errors: List[str] = []
    stats = {
        "md_files": 0,
        "base_files": 0,
        "canvas_files": 0,
        "wikilinks_checked": 0,
        "canvas_nodes": 0,
        "canvas_edges": 0,
    }

    # Build lookup of valid targets inside VAULT_DIR
    all_files = [p for p in VAULT_DIR.rglob("*") if p.is_file()]
    valid_stems = set()
    valid_names = set()
    valid_rel_paths = set()
    for p in all_files:
        rel = p.relative_to(VAULT_DIR).as_posix()
        valid_rel_paths.add(rel)
        valid_names.add(p.name)
        if p.suffix == ".md":
            valid_stems.add(p.stem)

    # 1. Validate Markdown notes + inline ```base``` blocks
    wikilink_re = re.compile(r"!?\[\[([^\]]+)\]\]")
    inline_base_re = re.compile(r"```base\n([\s\S]*?)```")
    tag_re = re.compile(r"^[A-Za-z0-9_\-/\u4e00-\u9fff]+$")
    inline_bases_checked = 0
    for md_path in sorted(VAULT_DIR.rglob("*.md")):
        if "templates" in md_path.parts:
            continue
        stats["md_files"] += 1
        txt = md_path.read_text(encoding="utf-8")
        if not txt.startswith("---\n"):
            errors.append(f"[MD] Missing YAML frontmatter: {md_path.relative_to(VAULT_DIR)}")
        else:
            parts = txt.split("\n---\n", 1)
            if len(parts) < 2:
                errors.append(f"[MD] Unclosed YAML frontmatter: {md_path.relative_to(VAULT_DIR)}")
            elif yaml is not None:
                try:
                    fm = yaml.safe_load(parts[0][4:])
                    if not isinstance(fm, dict):
                        errors.append(f"[MD] Frontmatter is not a mapping: {md_path.relative_to(VAULT_DIR)}")
                    else:
                        for tag in fm.get("tags") or []:
                            if not isinstance(tag, str) or tag.isdigit() or not tag_re.match(tag):
                                errors.append(f"[MD] Invalid tag '{tag}' in {md_path.relative_to(VAULT_DIR)}")
                except yaml.YAMLError as exc:
                    errors.append(f"[MD] Invalid YAML frontmatter in {md_path.relative_to(VAULT_DIR)}: {exc}")

        for bm in inline_base_re.finditer(txt):
            inline_bases_checked += 1
            if yaml is not None:
                try:
                    bdata = yaml.safe_load(bm.group(1))
                    if not isinstance(bdata, dict) or not bdata.get("views"):
                        errors.append(f"[INLINE-BASE] Missing views in {md_path.relative_to(VAULT_DIR)}")
                except yaml.YAMLError as exc:
                    errors.append(f"[INLINE-BASE] Invalid YAML in {md_path.relative_to(VAULT_DIR)}: {exc}")

        # Strip fenced code blocks before checking wikilinks
        body_no_code = re.sub(r"```[\s\S]*?```", "", txt)
        for m in wikilink_re.finditer(body_no_code):
            raw_target = m.group(1)
            # Handle escaped pipe inside tables (`Note\|Alias`) or normal (`Note|Alias`)
            target = raw_target.split("|")[0].rstrip("\\").split("#")[0].strip()
            if not target:
                continue
            stats["wikilinks_checked"] += 1
            if target not in valid_stems and target not in valid_names and target not in valid_rel_paths:
                errors.append(
                    f"[MD] Broken wikilink '[[{raw_target}]]' in {md_path.relative_to(VAULT_DIR)}"
                )
    stats["inline_bases_checked"] = inline_bases_checked

    # 2. Validate Obsidian Bases (.base)
    valid_view_types = {"table", "cards", "list", "map", "kanban"}
    for base_path in sorted(VAULT_DIR.rglob("*.base")):
        stats["base_files"] += 1
        if yaml is None:
            continue
        try:
            data = yaml.safe_load(base_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            errors.append(f"[BASE] YAML parse error in {base_path.name}: {exc}")
            continue

        if not isinstance(data, dict):
            errors.append(f"[BASE] Root is not a mapping: {base_path.name}")
            continue

        defined_formulas = set((data.get("formulas") or {}).keys())
        props = data.get("properties") or {}
        for k, v in props.items():
            if not (k.startswith("note.") or k.startswith("formula.") or k.startswith("file.")):
                errors.append(f"[BASE] Property key '{k}' in {base_path.name} must be prefixed with note./formula./file.")
            if k.startswith("formula.") and k.split(".", 1)[1] not in defined_formulas:
                errors.append(f"[BASE] Undefined formula '{k}' in properties of {base_path.name}")
            if isinstance(v, dict) and v.get("displayName") == "":
                errors.append(f"[BASE] Empty displayName for '{k}' in {base_path.name}")

        views = data.get("views") or []
        if not views:
            errors.append(f"[BASE] No views defined in {base_path.name}")
        for vw in views:
            vtype = vw.get("type")
            if vtype not in valid_view_types:
                errors.append(f"[BASE] Invalid view type '{vtype}' in {base_path.name}")
            if vtype == "kanban" and "groupBy" not in vw:
                errors.append(f"[BASE] Kanban view '{vw.get('name')}' missing groupBy in {base_path.name}")
            for s in vw.get("sort") or []:
                if s.get("direction") not in ("ASC", "DESC"):
                    errors.append(f"[BASE] Invalid sort direction '{s.get('direction')}' in {base_path.name}")
                sprop = str(s.get("property") or "")
                if sprop.startswith("formula.") and sprop.split(".", 1)[1] not in defined_formulas:
                    errors.append(f"[BASE] Undefined sort formula '{sprop}' in {base_path.name}")
            for col in vw.get("order") or []:
                if str(col).startswith("formula.") and str(col).split(".", 1)[1] not in defined_formulas:
                    errors.append(f"[BASE] Undefined order formula '{col}' in {base_path.name}")

    # 3. Validate JSON Canvas (.canvas)
    hex16_re = re.compile(r"^[0-9a-f]{16}$")
    valid_sides = {"top", "right", "bottom", "left"}
    valid_ends = {"none", "arrow"}
    valid_presets = {"1", "2", "3", "4", "5", "6"}
    hex_color_re = re.compile(r"^#[0-9A-Fa-f]{6}$")

    for canvas_path in sorted(VAULT_DIR.rglob("*.canvas")):
        stats["canvas_files"] += 1
        try:
            data = json.loads(canvas_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"[CANVAS] JSON parse error in {canvas_path.name}: {exc}")
            continue

        nodes = data.get("nodes") or []
        edges = data.get("edges") or []
        seen_ids = set()
        node_ids = set()

        for n in nodes:
            stats["canvas_nodes"] += 1
            nid = n.get("id", "")
            if not hex16_re.match(nid):
                errors.append(f"[CANVAS] Non-16-hex node id '{nid}' in {canvas_path.name}")
            if nid in seen_ids:
                errors.append(f"[CANVAS] Duplicate id '{nid}' in {canvas_path.name}")
            seen_ids.add(nid)
            node_ids.add(nid)

            for req in ("type", "x", "y", "width", "height"):
                if req not in n:
                    errors.append(f"[CANVAS] Node '{nid}' missing '{req}' in {canvas_path.name}")
            ntype = n.get("type")
            if ntype not in ("text", "file", "link", "group"):
                errors.append(f"[CANVAS] Invalid node type '{ntype}' in {canvas_path.name}")
            if ntype == "text" and "text" not in n:
                errors.append(f"[CANVAS] Text node '{nid}' missing 'text' in {canvas_path.name}")
            if ntype == "file":
                fpath = n.get("file", "")
                local_fpath = fpath[len(CANVAS_FILE_PREFIX):] if CANVAS_FILE_PREFIX and fpath.startswith(CANVAS_FILE_PREFIX) else fpath
                if local_fpath not in valid_rel_paths:
                    errors.append(f"[CANVAS] File node '{nid}' references missing file '{fpath}' in {canvas_path.name}")
            if ntype == "link" and "url" not in n:
                errors.append(f"[CANVAS] Link node '{nid}' missing 'url' in {canvas_path.name}")
            col = n.get("color")
            if col is not None and col not in valid_presets and not hex_color_re.match(str(col)):
                errors.append(f"[CANVAS] Invalid color '{col}' on node '{nid}' in {canvas_path.name}")

        for e in edges:
            stats["canvas_edges"] += 1
            eid = e.get("id", "")
            if not hex16_re.match(eid):
                errors.append(f"[CANVAS] Non-16-hex edge id '{eid}' in {canvas_path.name}")
            if eid in seen_ids:
                errors.append(f"[CANVAS] Duplicate edge id '{eid}' in {canvas_path.name}")
            seen_ids.add(eid)

            if e.get("fromNode") not in node_ids:
                errors.append(f"[CANVAS] Edge '{eid}' dangling fromNode '{e.get('fromNode')}' in {canvas_path.name}")
            if e.get("toNode") not in node_ids:
                errors.append(f"[CANVAS] Edge '{eid}' dangling toNode '{e.get('toNode')}' in {canvas_path.name}")
            if "fromSide" in e and e["fromSide"] not in valid_sides:
                errors.append(f"[CANVAS] Edge '{eid}' invalid fromSide '{e['fromSide']}' in {canvas_path.name}")
            if "toSide" in e and e["toSide"] not in valid_sides:
                errors.append(f"[CANVAS] Edge '{eid}' invalid toSide '{e['toSide']}' in {canvas_path.name}")
            if "fromEnd" in e and e["fromEnd"] not in valid_ends:
                errors.append(f"[CANVAS] Edge '{eid}' invalid fromEnd '{e['fromEnd']}' in {canvas_path.name}")
            if "toEnd" in e and e["toEnd"] not in valid_ends:
                errors.append(f"[CANVAS] Edge '{eid}' invalid toEnd '{e['toEnd']}' in {canvas_path.name}")

    return len(errors) == 0, errors, stats


def main() -> int:
    global VAULT_DIR, CANVAS_FILE_PREFIX
    parser = argparse.ArgumentParser(description="Build and validate the Obsidian quant vault.")
    parser.add_argument(
        "--vault-dir",
        type=Path,
        default=REPO_ROOT / "obsidian_vault",
        help="Target local directory for the Obsidian vault (or a subfolder inside an existing vault).",
    )
    parser.add_argument(
        "--canvas-prefix",
        default="",
        help="Vault-root relative folder prefix for Canvas file nodes when syncing into a subfolder of an existing vault (e.g. '量化策略/').",
    )
    parser.add_argument("--validate", action="store_true", help="Run full Obsidian spec validation after syncing.")
    parser.add_argument("--validate-only", action="store_true", help="Skip regeneration and only validate the target vault directory.")
    args = parser.parse_args()

    VAULT_DIR = args.vault_dir.resolve()
    prefix_clean = args.canvas_prefix.strip().replace("\\", "/")
    if prefix_clean and not prefix_clean.endswith("/"):
        prefix_clean += "/"
    CANVAS_FILE_PREFIX = prefix_clean

    if not args.validate_only:
        VAULT_DIR.mkdir(parents=True, exist_ok=True)
        version_rows, duplicates = parse_version_log()
        families, conflicts, unlogged_latest = collect_strategy_families(version_rows)
        valid_family_names = {f["name"] for f in families}
        experiments = collect_optimization_experiments(valid_family_names)

        write_strategy_notes(families, experiments)
        write_experiment_notes(experiments)
        write_etf_notes(families, experiments)
        write_runbook_notes(families, conflicts, duplicates, unlogged_latest)
        write_bases()
        write_canvases(conflicts)
        write_knap_template()
        write_home_dashboard(families, experiments, conflicts, duplicates, unlogged_latest)

        print(f"Synced Obsidian vault at: {VAULT_DIR}")
        print(f"  - Strategy family notes:    {len(families)}")
        print(f"  - Optimization notes:       {len(experiments)}")
        print(f"  - ETF profile hubs:         {len(ETF_CATALOG)}")
        print(f"  - OSS prefix conflicts:     {len(conflicts)}")
        for pf, owners in sorted(conflicts.items()):
            print(f"      * {pf}: {' vs '.join(owners)}")
        print(f"  - Version log duplicates:   {len(duplicates)}")
        print(f"  - Unlogged latest snapshots:{len(unlogged_latest)}")

    if args.validate or args.validate_only:
        ok, errors, stats = validate_vault()
        print("\nValidation summary:")
        print(f"  - Markdown notes checked:   {stats['md_files']}")
        print(f"  - Wikilinks verified:       {stats['wikilinks_checked']}")
        print(f"  - Bases (.base) verified:   {stats['base_files']} (+ {stats.get('inline_bases_checked', 0)} inline ```base``` blocks)")
        print(f"  - Canvases (.canvas):       {stats['canvas_files']} ({stats['canvas_nodes']} nodes, {stats['canvas_edges']} edges)")
        if ok:
            print("  - Result: PASS (0 errors)")
            return 0
        print(f"  - Result: FAIL ({len(errors)} errors)")
        for err in errors:
            print(f"      ! {err}")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
