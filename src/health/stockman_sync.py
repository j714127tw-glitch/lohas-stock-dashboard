"""阿勳 Google Drive `最新名單.csv` 自動下載、精簡快照與市場/產業水位統計模組。"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from src.health.config import DATA_DIR
from src.health.eps_revision import (
    INST_EPS_HISTORY_PATH,
    import_inst_history_from_files,
    merge_snapshot_into_history,
    seed_inst_history_from_workbench_db,
)

GDRIVE_FOLDER_URL = "https://drive.google.com/drive/folders/1-5xjbQ9Agl64D6onqxLkDVwtA79UUUjB"
DEFAULT_LATEST_LIST_FILE_ID = "1dfGT2gz433dQ_A5mO1gluP7S8ig38NQ7"
SLIM_SNAPSHOT_PATH = DATA_DIR / "stockman_slim.json"
TW_TZ = timezone(timedelta(hours=8))

ZONE_ORDER = {"低估": 0, "偏低": 1, "合理": 2, "偏高": 3, "高估": 4, "警示": 5, "尚無水位": 6}
VALID_ZONES = {"低估", "偏低", "合理", "偏高", "高估", "警示"}

_MEM_CACHE: dict[str, Any] = {"mtime": None, "data": None}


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


def _to_pct_from_decimal(val: Any, digits: int = 2) -> float | None:
    v = _to_float(val)
    if v is None:
        return None
    return round(v * 100.0, digits)


def _rnd(val: float | None, digits: int = 2) -> float | None:
    return round(val, digits) if val is not None else None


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


def discover_gdrive_file_id(folder_url: str = GDRIVE_FOLDER_URL, target_name: str = "最新名單.csv") -> str:
    """從公開 Google Drive 資料夾動態解析 `最新名單.csv` 的檔案 ID；失敗則退回預設備援 ID。"""
    try:
        resp = requests.get(folder_url, timeout=15)
        if resp.status_code == 200:
            text = resp.text
            # 嚴格比對「最新名單.csv」（避免誤抓 ver2）
            for m in re.finditer(re.escape(target_name), text):
                start = max(0, m.start() - 400)
                end = min(len(text), m.end() + 200)
                snippet = text[start:end]
                ids = re.findall(r'data-id="([a-zA-Z0-9_-]{25,45})"', snippet)
                for fid in ids:
                    if fid and fid != "1-5xjbQ9Agl64D6onqxLkDVwtA79UUUjB":
                        return fid
                plain_ids = re.findall(r'"([a-zA-Z0-9_-]{28,40})"', snippet)
                for fid in reversed(plain_ids):
                    if fid != "1-5xjbQ9Agl64D6onqxLkDVwtA79UUUjB" and not re.search(r"-\d+$", fid):
                        return fid
                ssk_ids = re.findall(r'ssk=[\'"][^"\']*:([a-zA-Z0-9_-]{28,40})-\d+-\d+', snippet)
                for fid in ssk_ids:
                    if fid != "1-5xjbQ9Agl64D6onqxLkDVwtA79UUUjB":
                        return fid
    except Exception:
        pass
    return DEFAULT_LATEST_LIST_FILE_ID


def download_stockman_csv_bytes(file_id: str | None = None, timeout: int = 60) -> tuple[bytes, str]:
    """免登入串流下載 Google Drive 上的 `最新名單.csv`。"""
    fid = file_id or discover_gdrive_file_id()
    url = f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t"
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    content = resp.content
    head = content[:200].decode("utf-8", errors="ignore").lower()
    if "<html" in head or "<!doctype" in head:
        raise RuntimeError(f"Google Drive 回傳 HTML 而非 CSV（可能遇到驗證頁或檔案 ID 變更：{fid}）")
    return content, fid


def _find_dated_cols(headers: list[str], suffix: str) -> list[tuple[str, str]]:
    """找出所有 `YYYYMMDD<suffix>` 欄位並依日期升冪排序，回傳 [(date_str, col_name), ...]。"""
    pat = re.compile(rf"^(\d{{8}}){re.escape(suffix)}$")
    found: list[tuple[str, str]] = []
    for h in headers:
        m = pat.match(h)
        if m:
            found.append((m.group(1), h))
    found.sort(key=lambda x: x[0])
    return found


def compute_safe_circle(
    inst_eps: float,
    pe_safe: float,
    pe_reasonable: float,
    pe_watch: float,
    years: int = 0,
    annual_growth_pct: float = 0.0,
) -> dict[str, float]:
    """阿勳追價安全圈公式（未折現）：目標價 = 機構預估 EPS × 本益比倍數 × (1 + g)^N。"""
    factor = (1.0 + annual_growth_pct / 100.0) ** years if years > 0 else 1.0
    return {
        "safe": round(inst_eps * pe_safe * factor, 2),
        "reasonable": round(inst_eps * pe_reasonable * factor, 2),
        "watch": round(inst_eps * pe_watch * factor, 2),
    }


def _build_summaries(stocks: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    zone_counts: dict[str, int] = {z: 0 for z in ("低估", "偏低", "合理", "偏高", "高估", "警示", "尚無水位")}
    by_industry: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in stocks.values():
        z = item.get("price_zone") or "尚無水位"
        if z not in VALID_ZONES:
            z = "尚無水位"
        zone_counts[z] += 1
        ind = (item.get("industry") or "").strip() or "未分類"
        by_industry[ind].append(item)

    total = len(stocks)
    has_zone = total - zone_counts["尚無水位"]
    below_safe = zone_counts["低估"] + zone_counts["偏低"]
    above_high = zone_counts["偏高"] + zone_counts["高估"] + zone_counts["警示"]

    market_summary = {
        "total_stocks": total,
        "has_zone_count": has_zone,
        "below_safe_count": below_safe,
        "below_safe_pct": round(below_safe / has_zone * 100.0, 1) if has_zone else 0.0,
        "above_high_count": above_high,
        "above_high_pct": round(above_high / has_zone * 100.0, 1) if has_zone else 0.0,
        "zone_counts": zone_counts,
    }

    industry_summary: list[dict[str, Any]] = []
    for ind, items in by_industry.items():
        if ind == "未分類":
            continue
        iz_total = len(items)
        iz_has = sum(1 for x in items if (x.get("price_zone") in VALID_ZONES))
        iz_cool = sum(1 for x in items if x.get("price_zone") in ("低估", "偏低"))
        iz_hot = sum(1 for x in items if x.get("price_zone") in ("偏高", "高估", "警示"))
        sorted_codes = sorted(
            items,
            key=lambda x: (
                ZONE_ORDER.get(x.get("price_zone") or "尚無水位", 6),
                -(x.get("pe_mos_pct") if x.get("pe_mos_pct") is not None else -9999.0),
            ),
        )
        industry_summary.append(
            {
                "industry": ind,
                "total": iz_total,
                "has_zone": iz_has,
                "cool_count": iz_cool,
                "cool_pct": round(iz_cool / iz_has * 100.0, 1) if iz_has else 0.0,
                "hot_count": iz_hot,
                "hot_pct": round(iz_hot / iz_has * 100.0, 1) if iz_has else 0.0,
                "stock_codes": [x["code"] for x in sorted_codes],
            }
        )

    industry_summary.sort(key=lambda x: (-x["total"], x["industry"]))
    return market_summary, industry_summary


def parse_stockman_csv_bytes(raw_bytes: bytes, source_label: str = "gdrive") -> dict[str, Any]:
    """解析 `最新名單.csv` 位元組並壓縮為輕量全市場精簡快照（約 600~900 KB）。"""
    text = _decode_csv_bytes(raw_bytes)
    reader = csv.DictReader(io.StringIO(text))
    headers = list(reader.fieldnames or [])
    if not headers or "代碼" not in headers:
        raise ValueError("CSV 缺少必要欄位 `代碼`，請確認上傳的是阿勳 `最新名單.csv`。")

    tdcc_1000_cols = _find_dated_cols(headers, "1000張以上佔集保比率(%)")
    tdcc_400_cols = _find_dated_cols(headers, "400張以上佔集保比率(%)")
    conc_5d_cols = _find_dated_cols(headers, "近5日籌碼集中度")
    conc_20d_cols = _find_dated_cols(headers, "近20日籌碼集中度")

    stocks: dict[str, dict[str, Any]] = {}
    latest_data_date = ""

    for row in reader:
        code = str(row.get("代碼", "")).strip()
        if not code:
            continue
        dt_str = str(row.get("日期", "")).strip()
        if dt_str and dt_str > latest_data_date:
            latest_data_date = dt_str

        raw_zone = str(row.get("價格區間", "")).strip()
        price_zone = raw_zone if raw_zone in VALID_ZONES else "尚無水位"

        # 集保 400 / 1000 張大戶與連 4 週變化
        tdcc_1000_pct = None
        tdcc_1000_chg_4w = None
        tdcc_down_4w = False
        vals_1000 = [(d, _to_float(row.get(c))) for d, c in tdcc_1000_cols[-6:]]
        vals_1000 = [(d, v) for d, v in vals_1000 if v is not None]
        if vals_1000:
            tdcc_1000_pct = round(vals_1000[-1][1], 2)
            if len(vals_1000) >= 5:
                tdcc_1000_chg_4w = round(vals_1000[-1][1] - vals_1000[-5][1], 2)
                w5 = [v for _, v in vals_1000[-5:]]
                tdcc_down_4w = all(w5[i] < w5[i - 1] for i in range(1, 5))

        tdcc_400_pct = None
        vals_400 = [_to_float(row.get(c)) for _, c in tdcc_400_cols[-3:]]
        vals_400 = [v for v in vals_400 if v is not None]
        if vals_400:
            tdcc_400_pct = round(vals_400[-1], 2)

        conc_5d = None
        for _, c in reversed(conc_5d_cols[-5:]):
            v = _to_float(row.get(c))
            if v is not None:
                conc_5d = round(v, 2)
                break

        conc_20d = None
        for _, c in reversed(conc_20d_cols[-5:]):
            v = _to_float(row.get(c))
            if v is not None:
                conc_20d = round(v, 2)
                break

        stocks[code] = {
            "code": code,
            "name": str(row.get("名稱", "")).strip(),
            "date": dt_str,
            "industry": str(row.get("產業", "")).strip(),
            "recommended_method": str(row.get("建議評價方法", "")).strip(),
            "price": _rnd(_to_float(row.get("價格"))),
            "price_zone": price_zone,
            "pe_river_dir": str(row.get("河流圖_PE", "")).strip(),
            "pb_river_dir": str(row.get("河流圖_PB", "")).strip(),
            "pe_mos_pct": _rnd(_to_float(row.get("盈餘評價法_潛在報酬"))),
            "pb_mos_pct": _rnd(_to_float(row.get("淨值評價法_潛在報酬"))),
            "pe_discount": str(row.get("盈餘評價法_安全折扣", "")).strip(),
            "pb_discount": str(row.get("淨值評價法_安全折扣", "")).strip(),
            "pe_min": _rnd(_to_float(row.get("本益比倍數_最低"))),
            "pe_p25": _rnd(_to_float(row.get("本益比倍數_P25"))),
            "pe_p50": _rnd(_to_float(row.get("本益比倍數_中位數"))),
            "pe_p75": _rnd(_to_float(row.get("本益比倍數_P75"))),
            "pe_max": _rnd(_to_float(row.get("本益比倍數_最高"))),
            "pb_p25": _rnd(_to_float(row.get("股價淨值比倍數_P25"))),
            "pb_p50": _rnd(_to_float(row.get("股價淨值比倍數_中位數"))),
            "pb_p75": _rnd(_to_float(row.get("股價淨值比倍數_P75"))),
            "pe_cheap": _rnd(_to_float(row.get("低估價_PE"))),
            "pe_safe": _rnd(_to_float(row.get("安全價_PE"))),
            "pe_reasonable": _rnd(_to_float(row.get("合理價_PE"))),
            "pe_watch": _rnd(_to_float(row.get("觀望價_PE"))),
            "pe_high": _rnd(_to_float(row.get("高估價_PE"))),
            "pb_safe": _rnd(_to_float(row.get("安全價_PB"))),
            "pb_reasonable": _rnd(_to_float(row.get("合理價_PB"))),
            "ttm_est_eps": _rnd(_to_float(row.get("近12月預估EPS"))),
            "inst_eps": _rnd(_to_float(row.get("機構預估EPS"))),
            "inst_count": _to_int(row.get("機構預估家數")),
            "inst_growth_pct": _to_pct_from_decimal(row.get("成長力")),
            "forward_pe": _rnd(_to_float(row.get("預估本益比"))),
            "peg": _rnd(_to_float(row.get("本益成長比"))),
            "petr": _rnd(_to_float(row.get("本益報酬比"))),
            "eps_cagr_3y_pct": _to_pct_from_decimal(row.get("EPS複合成長率(3年)")),
            "eps_cagr_5y_pct": _to_pct_from_decimal(row.get("EPS複合成長率(5年)")),
            "reval_growth_3y_pct": _to_pct_from_decimal(row.get("重估成長力(參考3年)")),
            "reval_growth_5y_pct": _to_pct_from_decimal(row.get("重估成長力(參考5年)")),
            "eps_growth_streak": _to_int(row.get("連續N年EPS成長")),
            "avg_5y_yield_pct": _rnd(_to_float(row.get("近5年平均現金殖利率%"))),
            "attention": str(row.get("關注度", "")).strip(),
            "chip_force": str(row.get("籌碼力道", "")).strip(),
            "major_5d": _rnd(_to_float(row.get("近5日主力買賣超")), 1),
            "major_20d": _rnd(_to_float(row.get("近20日主力買賣超")), 1),
            "major_streak_days": _to_int(row.get("主力連續買賣天數")),
            "insider_status": str(row.get("內部人持股", "")).strip(),
            "insider_1m_pct": _rnd(_to_float(row.get("近1月內部持股%"))),
            "conc_5d": conc_5d,
            "conc_20d": conc_20d,
            "tdcc_400_pct": tdcc_400_pct,
            "tdcc_1000_pct": tdcc_1000_pct,
            "tdcc_1000_chg_4w": tdcc_1000_chg_4w,
            "tdcc_down_4w": tdcc_down_4w,
        }

    market_summary, industry_summary = _build_summaries(stocks)
    return {
        "schema_version": 1,
        "source": source_label,
        "data_date": latest_data_date,
        "synced_at": datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "tdcc_date": tdcc_1000_cols[-1][0] if tdcc_1000_cols else "",
        "conc_date": conc_5d_cols[-1][0] if conc_5d_cols else "",
        "market_summary": market_summary,
        "industry_summary": industry_summary,
        "stocks": stocks,
    }


def save_slim_snapshot(snapshot: dict[str, Any], path: Path = SLIM_SNAPSHOT_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    _MEM_CACHE["mtime"] = None
    _MEM_CACHE["data"] = None
    return path


def load_slim_snapshot(path: Path = SLIM_SNAPSHOT_PATH) -> dict[str, Any] | None:
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    if _MEM_CACHE["mtime"] == mtime and _MEM_CACHE["data"] is not None:
        return _MEM_CACHE["data"]
    data = json.loads(path.read_text(encoding="utf-8"))
    _MEM_CACHE["mtime"] = mtime
    _MEM_CACHE["data"] = data
    return data


def get_stockman_entry(stock_id: str, path: Path = SLIM_SNAPSHOT_PATH) -> dict[str, Any] | None:
    snap = load_slim_snapshot(path)
    if not snap:
        return None
    return snap.get("stocks", {}).get(stock_id.strip().upper())


def sync_from_gdrive(path: Path = SLIM_SNAPSHOT_PATH, file_id: str | None = None) -> dict[str, Any]:
    raw_bytes, used_id = download_stockman_csv_bytes(file_id=file_id)
    snapshot = parse_stockman_csv_bytes(raw_bytes, source_label=f"gdrive:{used_id}")
    save_slim_snapshot(snapshot, path=path)
    if path == SLIM_SNAPSHOT_PATH:
        merge_snapshot_into_history(snapshot, path=INST_EPS_HISTORY_PATH)
    return snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description="同步阿勳 `最新名單.csv` 並產出精簡快照與機構 EPS 歷史 JSON")
    parser.add_argument("--from-local", type=str, default="", help="從本機 CSV 路徑解析（測試用）")
    parser.add_argument("--file-id", type=str, default="", help="指定 Google Drive File ID")
    parser.add_argument("--out", type=str, default=str(SLIM_SNAPSHOT_PATH), help="輸出 JSON 路徑")
    parser.add_argument("--import-history", type=str, default="", help="批次匯入歷史 CSV/ZIP/資料夾至 inst_eps_history.json")
    parser.add_argument("--seed-workbench-db", type=str, default="", help="自 tw-stock-workbench 的 workbench.db 匯入機構 EPS 歷史")
    args = parser.parse_args()

    if args.seed_workbench_db:
        res = seed_inst_history_from_workbench_db(args.seed_workbench_db, out_path=INST_EPS_HISTORY_PATH)
        cur_snap = load_slim_snapshot(Path(args.out))
        if cur_snap:
            hist = merge_snapshot_into_history(cur_snap, path=INST_EPS_HISTORY_PATH)
            res["merged_snapshot_date"] = cur_snap.get("data_date", "")
            res["total_dates"] = len(hist.get("dates", []))
            res["last_date"] = hist["dates"][-1] if hist.get("dates") else res["last_date"]
        size_kb = INST_EPS_HISTORY_PATH.stat().st_size / 1024.0
        print(
            f"種子匯入完成 | 來源 {res['source_rows']} 筆 | 涵蓋 {res['total_dates']} 日 "
            f"({res['first_date']} ~ {res['last_date']}) | 共 {res['stocks_count']} 檔 | "
            f"輸出 {INST_EPS_HISTORY_PATH} ({size_kb:.1f} KB)"
        )
        return

    if args.import_history:
        target = Path(args.import_history)
        if not target.exists():
            raise FileNotFoundError(f"找不到路徑：{target}")
        blobs: list[tuple[str, bytes]] = []
        if target.is_dir():
            for fp in sorted(target.rglob("*")):
                if fp.is_file() and fp.suffix.lower() in (".csv", ".zip"):
                    blobs.append((fp.name, fp.read_bytes()))
        else:
            blobs.append((target.name, target.read_bytes()))
        res = import_inst_history_from_files(blobs, path=INST_EPS_HISTORY_PATH)
        # 若匯入檔案有比現有精簡快照更新的日期，同步更新快照
        cur_snap = load_slim_snapshot(Path(args.out))
        cur_date = (cur_snap.get("data_date") or "").replace("/", "-") if cur_snap else ""
        if len(cur_date) == 8 and cur_date.isdigit():
            cur_date = f"{cur_date[:4]}-{cur_date[4:6]}-{cur_date[6:8]}"
        if res.get("newest_csv_bytes") and res.get("newest_date") and res["newest_date"] > cur_date:
            new_snap = parse_stockman_csv_bytes(res["newest_csv_bytes"], source_label=f"history:{res['newest_csv_name']}")
            save_slim_snapshot(new_snap, path=Path(args.out))
            print(f"已順便更新精簡快照至最新日期 {res['newest_date']}")
        size_kb = INST_EPS_HISTORY_PATH.stat().st_size / 1024.0
        print(
            f"歷史補齊完成 | 處理 {res['files_processed']} 檔 | 新增 {res['dates_added']} 日 | "
            f"累計 {res['total_dates']} 日 ({res['first_date']} ~ {res['last_date']}) | "
            f"輸出 {INST_EPS_HISTORY_PATH} ({size_kb:.1f} KB)"
        )
        return

    out_path = Path(args.out)
    t0 = time.time()
    if args.from_local:
        raw = Path(args.from_local).read_bytes()
        snap = parse_stockman_csv_bytes(raw, source_label=f"local:{Path(args.from_local).name}")
        save_slim_snapshot(snap, path=out_path)
        if out_path == SLIM_SNAPSHOT_PATH:
            merge_snapshot_into_history(snap, path=INST_EPS_HISTORY_PATH)
    else:
        snap = sync_from_gdrive(path=out_path, file_id=args.file_id or None)

    size_kb = out_path.stat().st_size / 1024.0
    ms = snap["market_summary"]
    print(
        f"同步完成 ({time.time() - t0:.1f}s) | 資料日 {snap['data_date']} | "
        f"共 {ms['total_stocks']} 檔 | 安全價以下 {ms['below_safe_count']} 檔 ({ms['below_safe_pct']}%) | "
        f"輸出 {out_path} ({size_kb:.1f} KB)"
    )


if __name__ == "__main__":
    main()
