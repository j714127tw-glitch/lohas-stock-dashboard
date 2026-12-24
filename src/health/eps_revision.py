"""雙軌預估 EPS 模型、稀疏機構預估歷史庫、見頂轉折預警與追價安全圈三大防呆。"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median, stdev
from typing import Any, Sequence

from src.health.config import DATA_DIR

INST_EPS_HISTORY_PATH = DATA_DIR / "inst_eps_history.json"
TW_TZ = timezone(timedelta(hours=8))

_HIST_CACHE: dict[str, Any] = {"path": None, "mtime": None, "data": None}
_RE_DATE_8 = re.compile(r"(\d{8})")


def _now_tw_str() -> str:
    return datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).replace(",", "").replace("%", "").strip()
    if not s or s in ("-", "－", "N/A", "nan", "None", "#DIV/0!", "#VALUE!", "#N/A"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_int(val: Any) -> int | None:
    v = _to_float(val)
    return int(round(v)) if v is not None else None


def _decode_csv_bytes(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp950", "big5"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def normalize_date_str(dt: Any) -> str | None:
    """將 YYYYMMDD / YYYY/MM/DD / YYYY-MM-DD 統一轉成 YYYY-MM-DD。"""
    if dt is None:
        return None
    s = str(dt).strip().replace("/", "-")
    if not s:
        return None
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return None


def _empty_history() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "dates": [],
        "updated_at": "",
        "stocks": {},
    }


def load_inst_eps_history(path: Path = INST_EPS_HISTORY_PATH) -> dict[str, Any]:
    """讀取稀疏機構預估 EPS 歷史 JSON（含 mtime 快取）。"""
    p = Path(path)
    if not p.exists():
        return _empty_history()
    mtime = p.stat().st_mtime
    if (
        _HIST_CACHE["path"] == str(p)
        and _HIST_CACHE["mtime"] == mtime
        and _HIST_CACHE["data"] is not None
    ):
        return _HIST_CACHE["data"]
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return _empty_history()
        raw.setdefault("schema_version", 1)
        raw.setdefault("dates", [])
        raw.setdefault("updated_at", "")
        raw.setdefault("stocks", {})
    except Exception:
        return _empty_history()
    _HIST_CACHE["path"] = str(p)
    _HIST_CACHE["mtime"] = mtime
    _HIST_CACHE["data"] = raw
    return raw


def save_inst_eps_history(
    hist: dict[str, Any], path: Path = INST_EPS_HISTORY_PATH
) -> Path:
    """以精簡格式儲存稀疏機構預估 EPS 歷史 JSON 並清除記憶體快取。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    hist["dates"] = sorted({d for d in hist.get("dates", []) if d})
    hist["updated_at"] = _now_tw_str()
    hist["schema_version"] = 1
    p.write_text(
        json.dumps(hist, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    _HIST_CACHE["path"] = None
    _HIST_CACHE["mtime"] = None
    _HIST_CACHE["data"] = None
    return p


def _compact_points(pts: Sequence[Sequence[Any]]) -> list[list[Any]]:
    """依日期排序並壓縮為稀疏變動點：保留首日、數值(EPS/家數)變動日與末日。"""
    if not pts:
        return []
    # 同日以後寫者為準
    dedup: dict[str, list[Any]] = {}
    for pt in pts:
        d = normalize_date_str(pt[0])
        if not d:
            continue
        eps = round(float(pt[1]), 2)
        cnt = int(pt[2]) if len(pt) > 2 and pt[2] is not None else None
        dedup[d] = [d, eps, cnt]
    ordered = [dedup[d] for d in sorted(dedup.keys())]
    if len(ordered) <= 2:
        return ordered
    out: list[list[Any]] = []
    n = len(ordered)
    for i, item in enumerate(ordered):
        if i == 0 or i == n - 1:
            out.append(item)
        elif item[1] != ordered[i - 1][1] or item[2] != ordered[i - 1][2]:
            out.append(item)
    return out


def expand_stock_inst_history(
    stock_id: str,
    hist: dict[str, Any] | None = None,
    path: Path = INST_EPS_HISTORY_PATH,
) -> list[dict[str, Any]]:
    """在該股 [first_date, last_date] 區間內依 hist['dates'] 向前填補還原每日序列。"""
    sid = stock_id.strip().upper()
    h = hist if hist is not None else load_inst_eps_history(path=path)
    pts = h.get("stocks", {}).get(sid) or []
    if not pts:
        return []

    point_map: dict[str, tuple[float, int | None]] = {}
    for pt in pts:
        d = normalize_date_str(pt[0])
        if not d:
            continue
        eps = round(float(pt[1]), 2)
        cnt = int(pt[2]) if len(pt) > 2 and pt[2] is not None else None
        point_map[d] = (eps, cnt)

    if not point_map:
        return []

    pt_dates = sorted(point_map.keys())
    first_d, last_d = pt_dates[0], pt_dates[-1]
    all_dates = sorted(set(h.get("dates", [])) | set(pt_dates))
    window_dates = [d for d in all_dates if first_d <= d <= last_d]

    expanded: list[dict[str, Any]] = []
    cur_eps: float | None = None
    cur_cnt: int | None = None
    for d in window_dates:
        if d in point_map:
            cur_eps, cur_cnt = point_map[d]
        if cur_eps is not None:
            expanded.append(
                {
                    "date": d,
                    "inst_eps": cur_eps,
                    "inst_count": cur_cnt,
                }
            )
    return expanded


def merge_daily_inst_eps(
    hist: dict[str, Any],
    date_str: str,
    day_entries: dict[str, tuple[float, int | None]],
) -> int:
    """合併單日機構預估 EPS 至 hist（支援順時序追加與亂序補檔 backfill）。"""
    d_norm = normalize_date_str(date_str)
    if not d_norm or not day_entries:
        return 0

    old_dates = sorted(set(hist.get("dates", [])))
    stocks: dict[str, list[list[Any]]] = hist.setdefault("stocks", {})
    updated_count = 0

    for raw_sid, (raw_eps, raw_cnt) in day_entries.items():
        sid = raw_sid.strip().upper()
        if not sid or raw_eps is None:
            continue
        eps = round(float(raw_eps), 2)
        if eps == 0.0:
            continue
        cnt = int(raw_cnt) if raw_cnt is not None else None

        existing = stocks.get(sid) or []
        if not existing:
            stocks[sid] = [[d_norm, eps, cnt]]
            updated_count += 1
            continue

        last_existing_d = existing[-1][0]
        if d_norm > last_existing_d:
            # 順時序快速追加
            new_pts = list(existing) + [[d_norm, eps, cnt]]
            stocks[sid] = _compact_points(new_pts)
        else:
            # 亂序補檔或覆寫既有日期：先依 old_dates 展開保留原本數值，再覆寫 d_norm 並重新壓縮
            pt_map: dict[str, list[Any]] = {
                pt[0]: [pt[0], round(float(pt[1]), 2), pt[2] if len(pt) > 2 else None]
                for pt in existing
            }
            first_d = existing[0][0]
            expanded_map: dict[str, list[Any]] = {}
            cur_val: list[Any] | None = None
            for od in old_dates:
                if od < first_d or od > last_existing_d:
                    continue
                if od in pt_map:
                    cur_val = pt_map[od]
                if cur_val is not None:
                    expanded_map[od] = [od, cur_val[1], cur_val[2]]
            # 確保既有點都保留（即使 old_dates 遺漏）
            for k, v in pt_map.items():
                expanded_map.setdefault(k, v)
            expanded_map[d_norm] = [d_norm, eps, cnt]
            stocks[sid] = _compact_points(list(expanded_map.values()))
        updated_count += 1

    if updated_count > 0 and d_norm not in old_dates:
        old_dates.append(d_norm)
        hist["dates"] = sorted(old_dates)
    return updated_count


def merge_snapshot_into_history(
    snapshot: dict[str, Any],
    path: Path = INST_EPS_HISTORY_PATH,
) -> dict[str, Any]:
    """從 stockman_slim 快照萃取機構預估 EPS 並合併寫入稀疏歷史 JSON。"""
    if not snapshot or not isinstance(snapshot, dict):
        return load_inst_eps_history(path=path)
    data_date = normalize_date_str(snapshot.get("data_date"))
    if not data_date:
        return load_inst_eps_history(path=path)

    day_entries: dict[str, tuple[float, int | None]] = {}
    for code, item in (snapshot.get("stocks") or {}).items():
        eps = item.get("inst_eps")
        if eps is None:
            continue
        f_eps = _to_float(eps)
        if f_eps is None or f_eps == 0.0:
            continue
        cnt = _to_int(item.get("inst_count"))
        day_entries[code] = (round(f_eps, 2), cnt)

    hist = load_inst_eps_history(path=path)
    if day_entries:
        merge_daily_inst_eps(hist, data_date, day_entries)
        save_inst_eps_history(hist, path=path)
    return hist


def extract_inst_eps_from_csv_bytes(
    raw_bytes: bytes,
) -> tuple[str | None, dict[str, tuple[float, int | None]]]:
    """輕量解析單份 `最新名單.csv` 中的日期、代碼、機構預估EPS與機構預估家數。"""
    text = _decode_csv_bytes(raw_bytes)
    reader = csv.DictReader(io.StringIO(text))
    headers = list(reader.fieldnames or [])
    if not headers or "代碼" not in headers or "機構預估EPS" not in headers:
        return None, {}

    latest_date: str | None = None
    entries: dict[str, tuple[float, int | None]] = {}
    for row in reader:
        code = str(row.get("代碼", "")).strip().upper()
        if not code:
            continue
        d_norm = normalize_date_str(row.get("日期"))
        if d_norm and (latest_date is None or d_norm > latest_date):
            latest_date = d_norm
        eps = _to_float(row.get("機構預估EPS"))
        if eps is None or eps == 0.0:
            continue
        cnt = _to_int(row.get("機構預估家數"))
        entries[code] = (round(eps, 2), cnt)
    return latest_date, entries


def _filename_sort_key(name: str) -> str:
    m = _RE_DATE_8.search(name)
    return m.group(1) if m else name


def import_inst_history_from_files(
    csv_blobs: list[tuple[str, bytes]],
    path: Path = INST_EPS_HISTORY_PATH,
) -> dict[str, Any]:
    """批次匯入多份 CSV 或 ZIP 壓縮檔內的歷史最新名單，合併寫入一次。"""
    expanded_csvs: list[tuple[str, bytes]] = []
    for fname, blob in csv_blobs:
        low = fname.lower()
        if low.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(blob), "r") as zf:
                for member in sorted(zf.namelist(), key=_filename_sort_key):
                    if member.lower().endswith(".csv") and not Path(member).name.startswith("._"):
                        expanded_csvs.append((Path(member).name, zf.read(member)))
        elif low.endswith(".csv"):
            expanded_csvs.append((Path(fname).name, blob))

    expanded_csvs.sort(key=lambda x: _filename_sort_key(x[0]))
    hist = load_inst_eps_history(path=path)
    dates_before = set(hist.get("dates", []))

    files_processed = 0
    seen_dates: list[str] = []
    newest_date: str | None = None
    newest_csv_bytes: bytes | None = None
    newest_csv_name: str | None = None

    for name, raw in expanded_csvs:
        d_norm, entries = extract_inst_eps_from_csv_bytes(raw)
        if not d_norm:
            m = _RE_DATE_8.search(name)
            d_norm = normalize_date_str(m.group(1)) if m else None
        if not d_norm or not entries:
            continue
        merge_daily_inst_eps(hist, d_norm, entries)
        files_processed += 1
        seen_dates.append(d_norm)
        if newest_date is None or d_norm >= newest_date:
            newest_date = d_norm
            newest_csv_bytes = raw
            newest_csv_name = name

    if files_processed > 0:
        save_inst_eps_history(hist, path=path)

    all_dates = sorted(hist.get("dates", []))
    dates_added = len(set(all_dates) - dates_before)
    return {
        "files_processed": files_processed,
        "dates_added": dates_added,
        "first_date": all_dates[0] if all_dates else "",
        "last_date": all_dates[-1] if all_dates else "",
        "total_dates": len(all_dates),
        "newest_date": newest_date or "",
        "newest_csv_name": newest_csv_name or "",
        "newest_csv_bytes": newest_csv_bytes,
    }


def seed_inst_history_from_workbench_db(
    db_path: Path | str,
    out_path: Path = INST_EPS_HISTORY_PATH,
) -> dict[str, Any]:
    """從 tw-stock-workbench 的 workbench.db 匯入既有機構預估 EPS 歷史。"""
    src = Path(db_path)
    if not src.exists():
        raise FileNotFoundError(f"找不到資料庫：{src}")

    con = sqlite3.connect(str(src))
    try:
        rows = con.execute(
            "SELECT stock_id, date, inst_est_eps, inst_est_count "
            "FROM inst_eps_history ORDER BY date, stock_id"
        ).fetchall()
    finally:
        con.close()

    by_date: dict[str, dict[str, tuple[float, int | None]]] = defaultdict(dict)
    for sid, dt, eps, cnt in rows:
        d_norm = normalize_date_str(dt)
        if not d_norm or eps is None:
            continue
        f_eps = round(float(eps), 2)
        if f_eps == 0.0:
            continue
        i_cnt = int(cnt) if cnt is not None else None
        by_date[d_norm][str(sid).strip().upper()] = (f_eps, i_cnt)

    hist = load_inst_eps_history(path=out_path)
    dates_before = set(hist.get("dates", []))
    for d in sorted(by_date.keys()):
        merge_daily_inst_eps(hist, d, by_date[d])
    save_inst_eps_history(hist, path=out_path)

    all_dates = sorted(hist.get("dates", []))
    return {
        "source_rows": len(rows),
        "dates_imported": len(by_date),
        "dates_added": len(set(all_dates) - dates_before),
        "total_dates": len(all_dates),
        "stocks_count": len(hist.get("stocks", {})),
        "first_date": all_dates[0] if all_dates else "",
        "last_date": all_dates[-1] if all_dates else "",
        "out_path": str(out_path),
    }


def compute_inst_revision_signal(
    daily_points: Sequence[dict[str, Any]],
    *,
    latest_snapshot_eps: float | None = None,
    latest_snapshot_date: str | None = None,
    latest_snapshot_count: int | None = None,
) -> dict[str, Any]:
    """分析機構預估 EPS 歷史軌跡並輸出上修／持平／高檔反轉見頂燈號。"""
    pts = [
        {
            "date": normalize_date_str(p.get("date")) or str(p.get("date")),
            "inst_eps": round(float(p["inst_eps"]), 2),
            "inst_count": p.get("inst_count"),
        }
        for p in daily_points
        if p.get("inst_eps") is not None
    ]
    pts.sort(key=lambda x: x["date"])

    # 若快照有更新日期且尚未寫入歷史檔，暫時補在尾端供當下判斷
    snap_d = normalize_date_str(latest_snapshot_date)
    if latest_snapshot_eps is not None and snap_d:
        if not pts or snap_d > pts[-1]["date"]:
            pts.append(
                {
                    "date": snap_d,
                    "inst_eps": round(float(latest_snapshot_eps), 2),
                    "inst_count": latest_snapshot_count,
                }
            )

    if not pts:
        return {
            "days_count": 0,
            "status": "無機構歷史資料",
            "severity": "info",
            "detail": "尚未累積該股的機構預估 EPS 歷史紀錄。",
            "first_date": "",
            "latest_date": "",
            "first_eps": None,
            "latest_eps": None,
            "latest_count": None,
            "peak_eps": None,
            "peak_date": "",
            "trough_eps": None,
            "trough_date": "",
            "drawdown_from_peak_pct": None,
            "overall_chg_pct": None,
            "chg_20d_pct": None,
            "chg_60d_pct": None,
            "points": [],
        }

    first_pt = pts[0]
    latest_pt = pts[-1]
    peak_pt = max(pts, key=lambda x: x["inst_eps"])
    trough_pt = min(pts, key=lambda x: x["inst_eps"])

    def _pct_chg(cur: float, base: float) -> float | None:
        if abs(base) < 1e-6:
            return None
        return round((cur - base) / abs(base) * 100.0, 2)

    drawdown_pct = _pct_chg(latest_pt["inst_eps"], peak_pt["inst_eps"])
    overall_chg_pct = _pct_chg(latest_pt["inst_eps"], first_pt["inst_eps"])
    base_20 = pts[max(0, len(pts) - 21)]
    base_60 = pts[max(0, len(pts) - 61)]
    chg_20d_pct = _pct_chg(latest_pt["inst_eps"], base_20["inst_eps"])
    chg_60d_pct = _pct_chg(latest_pt["inst_eps"], base_60["inst_eps"])

    if len(pts) < 2:
        status, severity = "歷史天數不足", "info"
        detail = f"目前僅有 1 天機構紀錄（{latest_pt['date']}），累積更多天數後即可判斷修訂方向。"
    else:
        was_revised_up = (
            peak_pt["date"] > first_pt["date"]
            and peak_pt["inst_eps"] > first_pt["inst_eps"] * 1.015
        )
        dd = drawdown_pct if drawdown_pct is not None else 0.0
        c20 = chg_20d_pct if chg_20d_pct is not None else 0.0
        ov = overall_chg_pct if overall_chg_pct is not None else 0.0

        if was_revised_up and dd <= -3.0:
            status, severity = "明顯見頂下修（由上修轉下修）", "danger"
            detail = (
                f"預估曾上修至 {peak_pt['inst_eps']:.2f} "
                f"({peak_pt['date']})，近期回落 {dd:.2f}% 至 {latest_pt['inst_eps']:.2f}，須留意獲利動能見頂反轉。"
            )
        elif was_revised_up and dd <= -0.8:
            status, severity = "高檔反轉下修（留意見頂訊號）", "warning"
            detail = (
                f"預估曾上修至 {peak_pt['inst_eps']:.2f} ({peak_pt['date']})，"
                f"目前已自高點回落 {dd:.2f}% 至 {latest_pt['inst_eps']:.2f}，建議搭配 FactSet 2028 EPS 雙重確認。"
            )
        elif c20 <= -1.5 or ov <= -3.0:
            status, severity = "機構持續下修", "danger"
            detail = (
                f"近 20 日變動 {c20:+.2f}%、期間累計 {ov:+.2f}%，機構預估趨勢向下，慎防低本益比價值陷阱。"
            )
        elif dd <= -0.5 or c20 <= -0.5:
            status, severity = "小幅下修留意", "warning"
            detail = (
                f"距波段高點 {dd:+.2f}%（近 20 日 {c20:+.2f}%），短期出現輕微下修跡象，建議持續追蹤。"
            )
        elif c20 >= 1.5 or ov >= 1.5:
            status, severity = "機構持續上修", "success"
            detail = (
                f"機構預估近 20 日 {c20:+.2f}%（累計 {ov:+.2f}%），獲利預期持續調升、動能正向。"
            )
        else:
            status, severity = "高檔持平／穩定", "info"
            detail = (
                f"近 20 日變動 {c20:+.2f}%、距波段高點 {dd:+.2f}%，機構共識目前維持穩定。"
            )

    return {
        "days_count": len(pts),
        "status": status,
        "severity": severity,
        "detail": detail,
        "first_date": first_pt["date"],
        "latest_date": latest_pt["date"],
        "first_eps": first_pt["inst_eps"],
        "latest_eps": latest_pt["inst_eps"],
        "latest_count": latest_pt.get("inst_count"),
        "peak_eps": peak_pt["inst_eps"],
        "peak_date": peak_pt["date"],
        "trough_eps": trough_pt["inst_eps"],
        "trough_date": trough_pt["date"],
        "drawdown_from_peak_pct": drawdown_pct,
        "overall_chg_pct": overall_chg_pct,
        "chg_20d_pct": chg_20d_pct,
        "chg_60d_pct": chg_60d_pct,
        "points": pts,
    }


# ---------------------------------------------------------------------------
# 自估月度前瞻 EPS 序列（移植並適配自 tw-stock-workbench/src/eps_model.py）
# ---------------------------------------------------------------------------

def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


def _estimate_annual_revenue_k(
    monthly_revs: Sequence[tuple[str, float]],
    ytd_rev_yoy: float | None = None,
) -> tuple[float | None, float]:
    if not monthly_revs:
        return None, 0.0
    sorted_revs = sorted(monthly_revs, key=lambda x: x[0])
    rev_map = {ym: val for ym, val in sorted_revs}
    latest_ym = sorted_revs[-1][0]
    latest_year = int(latest_ym[:4])
    latest_month = int(latest_ym[5:7])

    ytd_vals = [
        rev_map[f"{latest_year}-{m:02d}"]
        for m in range(1, latest_month + 1)
        if f"{latest_year}-{m:02d}" in rev_map
    ]
    if len(ytd_vals) < latest_month:
        trailing_12m = sum(v for _, v in sorted_revs[-12:]) if len(sorted_revs) >= 12 else None
        if trailing_12m is not None:
            g = _clamp((ytd_rev_yoy / 100.0) if ytd_rev_yoy is not None else 0.0, -0.35, 0.50)
            return trailing_12m * (1.0 + g), g
        return None, 0.0

    cur_ytd = sum(ytd_vals)
    prev_ytd = sum(
        rev_map[f"{latest_year - 1}-{m:02d}"]
        for m in range(1, latest_month + 1)
        if f"{latest_year - 1}-{m:02d}" in rev_map
    )
    prev_full = sum(
        rev_map[f"{latest_year - 1}-{m:02d}"]
        for m in range(1, 13)
        if f"{latest_year - 1}-{m:02d}" in rev_map
    )
    recent_3m = [v for _, v in sorted_revs[-3:]]
    run_rate_est = cur_ytd + (12 - latest_month) * mean(recent_3m)

    if latest_month >= 3 and prev_ytd > 0 and prev_full > 0:
        raw_ratio = cur_ytd / prev_ytd
        if 0.5 <= raw_ratio <= 2.5:
            seasonal_est = prev_full * raw_ratio
            est_rev = 0.5 * run_rate_est + 0.5 * seasonal_est
            return est_rev, _clamp(raw_ratio - 1.0, -0.35, 0.60)
        return run_rate_est, _clamp(raw_ratio - 1.0, -0.35, 0.60)

    trailing_12m = sum(v for _, v in sorted_revs[-12:]) if len(sorted_revs) >= 12 else None
    if trailing_12m is not None:
        g = _clamp((ytd_rev_yoy / 100.0) if ytd_rev_yoy is not None else 0.0, -0.35, 0.50)
        return trailing_12m * (1.0 + g), g
    return None, 0.0


def _pick_adjusted_net_margin(
    quarters: Sequence[dict[str, float | None]],
) -> float | None:
    valid_q = [q for q in quarters if q.get("net_margin") is not None]
    if not valid_q:
        return None
    recent_4 = valid_q[-4:]
    latest = recent_4[-1]
    nm_latest = latest["net_margin"]
    op_latest = latest.get("op_margin")
    nm_4q = mean(q["net_margin"] for q in recent_4 if q["net_margin"] is not None)
    assert nm_latest is not None
    blended_nm = 0.4 * nm_4q + 0.6 * nm_latest
    if op_latest is not None and op_latest > 0 and blended_nm > op_latest + 12.0:
        conservative_nm = op_latest * 0.80
        blended_nm = 0.5 * blended_nm + 0.5 * conservative_nm
    return blended_nm


def _estimate_point_eps(
    *,
    capital_yi: float | None,
    monthly_revs: Sequence[tuple[str, float]],
    quarters: Sequence[dict[str, Any]],
) -> tuple[float | None, float | None]:
    est_rev_k, implied_growth = _estimate_annual_revenue_k(monthly_revs)
    adj_nm = _pick_adjusted_net_margin(quarters)
    valid_q_eps = [q["eps"] for q in quarters if q.get("eps") is not None]
    ttm_eps = sum(valid_q_eps[-4:]) if len(valid_q_eps) >= 4 else None

    self_eps: float | None = None
    if est_rev_k and adj_nm is not None and capital_yi and capital_yi > 0:
        raw_eps = (est_rev_k * adj_nm) / (capital_yi * 1_000_000.0)
        if ttm_eps is not None and ttm_eps > 0 and raw_eps > 0:
            self_eps = round(0.7 * raw_eps + 0.3 * ttm_eps, 2)
        else:
            self_eps = round(raw_eps, 2)
    elif ttm_eps is not None:
        self_eps = round(ttm_eps, 2)

    self_next_eps: float | None = None
    if self_eps is not None:
        if self_eps > 0:
            cons_g = _clamp(implied_growth * 0.6, -0.20, 0.25)
            self_next_eps = round(self_eps * (1.0 + cons_g), 2)
        else:
            self_next_eps = round(self_eps, 2)
    return self_eps, self_next_eps


def _prev_ym(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def _quarter_available_ym(quarter: str) -> str:
    y = int(quarter[:4])
    q = int(quarter[5])
    if q == 1:
        return f"{y}-05"
    if q == 2:
        return f"{y}-08"
    if q == 3:
        return f"{y}-11"
    return f"{y + 1}-03"


def _classify_revision(
    cur: float | None, prev: float | None, threshold_pct: float = 1.5
) -> tuple[str, float | None]:
    if cur is None or prev is None or abs(prev) < 1e-6:
        return "持平", None
    pct = round(((cur - prev) / abs(prev)) * 100.0, 2)
    if pct > threshold_pct:
        return "上修", pct
    if pct < -threshold_pct:
        return "下修", pct
    return "持平", pct


def compute_eps_revision_signals(series: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """對比近 3 個月前的自估今/明年 EPS，判定上修／持平／下修與明年衰退訊號。"""
    if not series:
        return {
            "this_dir": "持平",
            "next_dir": "持平",
            "this_pct": None,
            "next_pct": None,
            "next_decline": False,
            "next_growth_pct": None,
            "base_ym": "",
        }
    latest = series[-1]
    base_idx = max(0, len(series) - 4)
    base = series[base_idx]
    this_dir, this_pct = _classify_revision(latest.get("est_eps"), base.get("est_eps"))
    next_dir, next_pct = _classify_revision(latest.get("est_next_eps"), base.get("est_next_eps"))

    e_this = latest.get("est_eps")
    e_next = latest.get("est_next_eps")
    next_decline = False
    next_growth_pct = None
    if e_this is not None and e_next is not None and abs(e_this) > 1e-6:
        next_growth_pct = round(((e_next - e_this) / abs(e_this)) * 100.0, 2)
        next_decline = e_next < e_this

    return {
        "this_dir": this_dir,
        "next_dir": next_dir,
        "this_pct": this_pct,
        "next_pct": next_pct,
        "next_decline": next_decline,
        "next_growth_pct": next_growth_pct,
        "base_ym": base.get("ym", ""),
    }


def _pe_zone_label(z: float) -> str:
    if z <= -1.5:
        return "便宜"
    if z <= -0.5:
        return "偏低"
    if z <= 0.5:
        return "合理"
    if z <= 1.5:
        return "偏高"
    return "昂貴"


def _compute_normal_eps_medians(annual_records: Sequence[dict[str, Any]]) -> tuple[float | None, float | None]:
    """計算近 3 年與近 5 年常態 EPS 中位數（優先取正數年度；若全非正則取全部中位數）。"""
    def _med(n: int) -> float | None:
        recent = [r.get("eps") for r in annual_records[-n:] if r.get("eps") is not None]
        if not recent:
            return None
        pos = [float(x) for x in recent if float(x) > 0]
        if pos:
            return round(float(median(pos)), 2)
        return round(float(median([float(x) for x in recent])), 2)

    return _med(3), _med(5)


def compute_forward_eps_series_from_norm(
    norm: dict[str, Any],
    *,
    months_limit: int = 36,
    inst_est_eps: float | None = None,
) -> dict[str, Any]:
    """從樂活系統既有的 norm 字典計算近 36 個月自估月度前瞻 EPS 與 PE 水位指標。"""
    import pandas as pd

    # 1. 月營收轉 (YYYY-MM, 千元)
    monthly_revs: list[tuple[str, float]] = []
    for r in norm.get("monthly_revenue") or []:
        ym = str(r.get("date") or "")[:7]
        rev_ntd = r.get("revenue")
        if len(ym) == 7 and rev_ntd is not None:
            monthly_revs.append((ym, float(rev_ntd) / 1000.0))

    # 2. 季損益表轉季報列表
    q_is: pd.DataFrame = norm.get("q_is") if norm.get("q_is") is not None else pd.DataFrame()
    quarters: list[dict[str, Any]] = []
    if isinstance(q_is, pd.DataFrame) and not q_is.empty:
        for dt_idx, row in q_is.sort_index().iterrows():
            ds = str(dt_idx)
            if len(ds) < 7 or not ds[:4].isdigit() or not ds[5:7].isdigit():
                continue
            y, m = int(ds[:4]), int(ds[5:7])
            q_num = (m - 1) // 3 + 1
            q_label = f"{y}Q{q_num}"
            rev = float(row["revenue"]) if pd.notna(row.get("revenue")) else None
            op_inc = float(row["operating_income"]) if pd.notna(row.get("operating_income")) else None
            pni = (
                float(row["parent_net_income"])
                if pd.notna(row.get("parent_net_income"))
                else (float(row["net_income"]) if pd.notna(row.get("net_income")) else None)
            )
            eps = float(row["eps"]) if pd.notna(row.get("eps")) else None
            nm = (pni / rev * 100.0) if (pni is not None and rev and rev > 0) else None
            om = (op_inc / rev * 100.0) if (op_inc is not None and rev and rev > 0) else None
            quarters.append(
                {
                    "quarter": q_label,
                    "net_margin": nm,
                    "op_margin": om,
                    "eps": eps,
                }
            )

    # 3. 股本（億元）
    capital_yi: float | None = None
    q_bs: pd.DataFrame = norm.get("q_bs") if norm.get("q_bs") is not None else pd.DataFrame()
    if isinstance(q_bs, pd.DataFrame) and not q_bs.empty and "capital_stock" in q_bs.columns:
        cap_s = q_bs["capital_stock"].dropna()
        if not cap_s.empty and float(cap_s.iloc[-1]) > 0:
            capital_yi = float(cap_s.iloc[-1]) / 1e8
    if capital_yi is None:
        issued_shares = norm.get("issued_shares")
        if issued_shares and float(issued_shares) > 0:
            capital_yi = (float(issued_shares) * 10.0) / 1e8

    # 4. 月底收盤價
    month_close: dict[str, float] = {}
    prices_df = norm.get("prices_df")
    if isinstance(prices_df, pd.DataFrame) and not prices_df.empty and "close" in prices_df.columns:
        pdf = prices_df.sort_values("date")
        for _, prow in pdf.iterrows():
            dt_val = prow.get("date")
            c_val = prow.get("close")
            if pd.isna(dt_val) or pd.isna(c_val):
                continue
            ym = pd.Timestamp(dt_val).strftime("%Y-%m")
            month_close[ym] = float(c_val)

    norm_3y, norm_5y = _compute_normal_eps_medians(norm.get("annual_records") or [])

    if not month_close:
        return {
            "series": [],
            "revision": compute_eps_revision_signals([]),
            "gauge": None,
            "gauge_next": None,
            "gauge_inst": None,
            "normal_eps_3y_median": norm_3y,
            "normal_eps_5y_median": norm_5y,
        }

    sorted_months = sorted(month_close.keys())[-months_limit:]
    q_with_avail = [(q, _quarter_available_ym(q["quarter"])) for q in quarters]

    series: list[dict[str, Any]] = []
    for ym in sorted_months:
        close_p = round(month_close[ym], 2)
        rev_cutoff = _prev_ym(ym)
        avail_revs = [(m, v) for m, v in monthly_revs if m <= rev_cutoff]
        avail_qs = [q for q, avail_ym in q_with_avail if avail_ym <= ym]

        est_eps, est_next = _estimate_point_eps(
            capital_yi=capital_yi,
            monthly_revs=avail_revs,
            quarters=avail_qs,
        )
        if not avail_revs and len(avail_qs) >= 8:
            ttm_now = sum(q["eps"] for q in avail_qs[-4:] if q.get("eps") is not None)
            ttm_prev = sum(q["eps"] for q in avail_qs[-8:-4] if q.get("eps") is not None)
            if ttm_prev > 0 and ttm_now > 0:
                g = _clamp((ttm_now / ttm_prev - 1.0) * 0.5, -0.20, 0.25)
                est_next = round(ttm_now * (1.0 + g), 2)

        pe_this = round(close_p / est_eps, 2) if (est_eps and est_eps > 0) else None
        pe_next = round(close_p / est_next, 2) if (est_next and est_next > 0) else None
        series.append(
            {
                "ym": ym,
                "close": close_p,
                "est_eps": est_eps,
                "est_next_eps": est_next,
                "est_pe": pe_this,
                "est_next_pe": pe_next,
            }
        )

    valid_pes = [p["est_pe"] for p in series if p["est_pe"] is not None and 0 < p["est_pe"] <= 100]
    valid_next_pes = [p["est_next_pe"] for p in series if p["est_next_pe"] is not None and 0 < p["est_next_pe"] <= 100]

    gauge: dict[str, Any] | None = None
    gauge_next: dict[str, Any] | None = None
    gauge_inst: dict[str, Any] | None = None

    latest_pe = series[-1]["est_pe"]
    latest_next_pe = series[-1]["est_next_pe"]
    latest_close = series[-1]["close"]

    if len(valid_pes) >= 6 and latest_pe is not None and latest_pe > 0:
        avg_pe = mean(valid_pes)
        sd_pe = stdev(valid_pes) if len(valid_pes) >= 2 else 0.0
        z = round((latest_pe - avg_pe) / sd_pe, 2) if sd_pe > 0.01 else 0.0
        gauge = {
            "z_score": z,
            "label": _pe_zone_label(z),
            "current_pe": latest_pe,
            "mean_pe": round(avg_pe, 2),
            "sd_pe": round(sd_pe, 2),
            "months": len(valid_pes),
        }
        if len(valid_next_pes) >= 6 and latest_next_pe is not None and latest_next_pe > 0:
            avg_next = mean(valid_next_pes)
            sd_next = stdev(valid_next_pes) if len(valid_next_pes) >= 2 else 0.0
            z_next_own = round((latest_next_pe - avg_next) / sd_next, 2) if sd_next > 0.01 else 0.0
            z_next_base = round((latest_next_pe - avg_pe) / sd_pe, 2) if sd_pe > 0.01 else 0.0
            gauge_next = {
                "z_score": z_next_base,
                "label": _pe_zone_label(z_next_base),
                "z_score_own": z_next_own,
                "label_own": _pe_zone_label(z_next_own),
                "current_pe": latest_next_pe,
                "mean_pe": round(avg_pe, 2),
                "sd_pe": round(sd_pe, 2),
                "months": len(valid_next_pes),
            }
        if inst_est_eps and inst_est_eps > 0 and latest_close > 0:
            inst_pe = round(latest_close / inst_est_eps, 2)
            z_inst = round((inst_pe - avg_pe) / sd_pe, 2) if sd_pe > 0.01 else 0.0
            gauge_inst = {
                "z_score": z_inst,
                "label": _pe_zone_label(z_inst),
                "current_pe": inst_pe,
                "inst_est_eps": round(inst_est_eps, 2),
            }

    return {
        "series": series,
        "revision": compute_eps_revision_signals(series),
        "gauge": gauge,
        "gauge_next": gauge_next,
        "gauge_inst": gauge_inst,
        "normal_eps_3y_median": norm_3y,
        "normal_eps_5y_median": norm_5y,
    }


# ---------------------------------------------------------------------------
# 追價安全圈三大直播防呆檢核
# ---------------------------------------------------------------------------

def evaluate_safe_circle_guardrails(
    *,
    current_price: float | None,
    safe_price: float | None,
    base_inst_eps: float | None,
    factset_future_eps: float | None = None,
    ma60w_price: float | None = None,
    tdcc_down_4w: bool = False,
    major_20d: float | None = None,
    chip_force: str | None = None,
    is_cyclical: bool = False,
    recommended_method: str | None = None,
    has_pe_river: bool = True,
) -> dict[str, Any]:
    """評估阿勳直播三大防呆：高峰已過、左側接刀風險、景氣循環常態 EPS 提醒。"""
    # 防呆 1：FactSet 後年（如 2028）EPS vs 未來 1 年機構 EPS
    peak_passed: bool | None = None
    future_vs_base_pct: float | None = None
    peak_message = ""
    if factset_future_eps is not None and factset_future_eps > 0 and base_inst_eps is not None and base_inst_eps > 0:
        future_vs_base_pct = round((factset_future_eps - base_inst_eps) / base_inst_eps * 100.0, 2)
        if factset_future_eps < base_inst_eps:
            peak_passed = True
            peak_message = (
                f"FactSet 後年 EPS ({factset_future_eps:.2f}) 低於未來 1 年機構預估 ({base_inst_eps:.2f})，"
                f"差距 {future_vs_base_pct:+.1f}% → 獲利高峰可能已過，切勿直接套用高峰 EPS 計算安全價。"
            )
        else:
            peak_passed = False
            peak_message = (
                f"FactSet 後年 EPS ({factset_future_eps:.2f}) 高於未來 1 年機構預估 ({base_inst_eps:.2f}) "
                f"{future_vs_base_pct:+.1f}%，獲利維持成長軌跡。"
            )

    # 防呆 2：便宜價 × 趨勢 × 籌碼防接刀
    falling_knife_reasons: list[str] = []
    if current_price is not None and safe_price is not None and safe_price > 0 and current_price <= safe_price:
        if ma60w_price is not None and ma60w_price > 0 and current_price < ma60w_price:
            falling_knife_reasons.append(f"股價低於 60 週均線（{current_price:,.2f} < {ma60w_price:,.2f}，中期偏空）")
        if tdcc_down_4w:
            falling_knife_reasons.append("千張大戶持股連 4 週減少")
        if major_20d is not None and major_20d < 0:
            falling_knife_reasons.append(f"近 20 日主力賣超（{major_20d:,.1f} 張）")
        cf = (chip_force or "").strip()
        if cf and any(k in cf for k in ("賣", "空", "弱", "出")):
            falling_knife_reasons.append(f"籌碼力道偏弱（{cf}）")

    # 防呆 3：景氣循環股辨識
    rec = (recommended_method or "").strip()
    is_cyclical_alert = bool(
        is_cyclical
        or ("淨值" in rec)
        or ("PB" in rec.upper())
        or (not has_pe_river)
    )
    cyclical_reasons: list[str] = []
    if is_cyclical:
        cyclical_reasons.append("系統判定為景氣循環屬性")
    if "淨值" in rec or "PB" in rec.upper():
        cyclical_reasons.append(f"阿勳名單建議評價法為「{rec}」")
    if not has_pe_river:
        cyclical_reasons.append("PE 河流圖無法判定（獲利波動過大或曾虧損）")

    return {
        "peak_passed": peak_passed,
        "future_vs_base_pct": future_vs_base_pct,
        "peak_message": peak_message,
        "falling_knife_alert": bool(falling_knife_reasons),
        "falling_knife_reasons": falling_knife_reasons,
        "is_cyclical_alert": is_cyclical_alert,
        "cyclical_reasons": cyclical_reasons,
    }
