from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from src.health.config import DB_PATH, DEFAULT_WATCHLISTS

_DB_LOCK = threading.RLock()


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """取得執行緒安全的 SQLite 連線並確保資料表已初始化。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    """初始化 SQLite 資料表與預設觀察名單。"""
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS api_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    fetched_at REAL NOT NULL,
                    ttl_seconds INTEGER NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS qualitative_notes (
                    stock_id TEXT PRIMARY KEY,
                    industry_cagr REAL DEFAULT 8.0,
                    moat_checks_json TEXT DEFAULT '{}',
                    is_leader INTEGER DEFAULT 0,
                    bad_news_type TEXT DEFAULT 'none',
                    notes TEXT DEFAULT '',
                    buy_plan_json TEXT DEFAULT '{}',
                    updated_at REAL NOT NULL
                )
                """
            )
            # 相容既有資料庫，若無 buy_plan_json 欄位則安全新增
            cols = {r["name"] for r in cur.execute("PRAGMA table_info(qualitative_notes)").fetchall()}
            if "buy_plan_json" not in cols:
                cur.execute("ALTER TABLE qualitative_notes ADD COLUMN buy_plan_json TEXT DEFAULT '{}'")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS watchlists (
                    name TEXT PRIMARY KEY,
                    stock_ids_json TEXT NOT NULL,
                    is_preset INTEGER DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            now = time.time()
            for name, ids in DEFAULT_WATCHLISTS.items():
                cur.execute(
                    """
                    INSERT OR IGNORE INTO watchlists (name, stock_ids_json, is_preset, updated_at)
                    VALUES (?, ?, 1, ?)
                    """,
                    (name, json.dumps(ids, ensure_ascii=False), now),
                )
            conn.commit()
        finally:
            conn.close()


def cache_get(cache_key: str, db_path: Path = DB_PATH, ignore_ttl: bool = False) -> Any | None:
    """讀取快取；若過期則回傳 None（除非 ignore_ttl=True 作為離線備援）。"""
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            row = conn.execute(
                "SELECT payload_json, fetched_at, ttl_seconds FROM api_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if not row:
                return None
            if not ignore_ttl and (time.time() - row["fetched_at"] > row["ttl_seconds"]):
                return None
            return json.loads(row["payload_json"])
        finally:
            conn.close()


def cache_set(cache_key: str, payload: Any, ttl_seconds: int, db_path: Path = DB_PATH) -> None:
    """寫入或更新 API 快取。"""
    serialized = json.dumps(payload, ensure_ascii=False)
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                INSERT INTO api_cache (cache_key, payload_json, fetched_at, ttl_seconds)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    fetched_at = excluded.fetched_at,
                    ttl_seconds = excluded.ttl_seconds
                """,
                (cache_key, serialized, time.time(), ttl_seconds),
            )
            conn.commit()
        finally:
            conn.close()


def get_qualitative_note(stock_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """取得單股質化檢核與利空判斷筆記。"""
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            row = conn.execute(
                "SELECT * FROM qualitative_notes WHERE stock_id = ?", (stock_id,)
            ).fetchone()
            if not row:
                return {
                    "stock_id": stock_id,
                    "industry_cagr": 8.0,
                    "moat_checks": {
                        "high_capital": False,
                        "tech_patent": False,
                        "regulation_license": False,
                        "switching_cost": False,
                        "rd_leading": False,
                    },
                    "is_leader": False,
                    "bad_news_type": "none",
                    "notes": "",
                    "updated_at": None,
                }
            return {
                "stock_id": row["stock_id"],
                "industry_cagr": row["industry_cagr"],
                "moat_checks": json.loads(row["moat_checks_json"] or "{}"),
                "is_leader": bool(row["is_leader"]),
                "bad_news_type": row["bad_news_type"],
                "notes": row["notes"],
                "updated_at": row["updated_at"],
            }
        finally:
            conn.close()


def upsert_qualitative_note(
    stock_id: str,
    industry_cagr: float,
    moat_checks: dict[str, bool],
    is_leader: bool,
    bad_news_type: str,
    notes: str,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """儲存或更新單股質化檢核筆記。"""
    now = time.time()
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                INSERT INTO qualitative_notes (
                    stock_id, industry_cagr, moat_checks_json, is_leader,
                    bad_news_type, notes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(stock_id) DO UPDATE SET
                    industry_cagr = excluded.industry_cagr,
                    moat_checks_json = excluded.moat_checks_json,
                    is_leader = excluded.is_leader,
                    bad_news_type = excluded.bad_news_type,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                (
                    stock_id,
                    industry_cagr,
                    json.dumps(moat_checks, ensure_ascii=False),
                    int(is_leader),
                    bad_news_type,
                    notes,
                    now,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    return get_qualitative_note(stock_id, db_path)


def list_watchlists(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """列出所有觀察名單。"""
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            rows = conn.execute(
                "SELECT name, stock_ids_json, is_preset, updated_at FROM watchlists ORDER BY is_preset DESC, name ASC"
            ).fetchall()
            return [
                {
                    "name": r["name"],
                    "stock_ids": json.loads(r["stock_ids_json"]),
                    "is_preset": bool(r["is_preset"]),
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
        finally:
            conn.close()


def upsert_watchlist(name: str, stock_ids: list[str], db_path: Path = DB_PATH) -> dict[str, Any]:
    """建立或更新觀察名單。"""
    cleaned: list[str] = []
    for sid in stock_ids:
        s = sid.strip()
        if s and s not in cleaned:
            cleaned.append(s)
    now = time.time()
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                INSERT INTO watchlists (name, stock_ids_json, is_preset, updated_at)
                VALUES (?, ?, 0, ?)
                ON CONFLICT(name) DO UPDATE SET
                    stock_ids_json = excluded.stock_ids_json,
                    updated_at = excluded.updated_at
                """,
                (name, json.dumps(cleaned, ensure_ascii=False), now),
            )
            conn.commit()
        finally:
            conn.close()
    return {"name": name, "stock_ids": cleaned, "is_preset": False, "updated_at": now}


def delete_watchlist(name: str, db_path: Path = DB_PATH) -> bool:
    """刪除觀察名單。"""
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            cur = conn.execute("DELETE FROM watchlists WHERE name = ?", (name,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def set_setting(key: str, value: str, db_path: Path = DB_PATH) -> None:
    """儲存系統設定。"""
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, value, time.time()),
            )
            conn.commit()
        finally:
            conn.close()


def get_setting(key: str, default: str = "", db_path: Path = DB_PATH) -> str:
    """讀取系統設定。"""
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default
        finally:
            conn.close()


def get_buy_plan(stock_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """讀取單股「我的買進計畫卡」。"""
    init_db(db_path)
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            row = conn.execute(
                "SELECT buy_plan_json FROM qualitative_notes WHERE stock_id = ?", (stock_id,)
            ).fetchone()
            if not row or not row["buy_plan_json"]:
                return {}
            return json.loads(row["buy_plan_json"])
        finally:
            conn.close()


def upsert_buy_plan(stock_id: str, plan: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    """儲存單股「我的買進計畫卡」，保留既有質化筆記。"""
    init_db(db_path)
    now = time.time()
    serialized = json.dumps(plan, ensure_ascii=False)
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            existing = conn.execute(
                "SELECT stock_id FROM qualitative_notes WHERE stock_id = ?", (stock_id,)
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE qualitative_notes SET buy_plan_json = ?, updated_at = ? WHERE stock_id = ?",
                    (serialized, now, stock_id),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO qualitative_notes (
                        stock_id, industry_cagr, moat_checks_json, is_leader,
                        bad_news_type, notes, buy_plan_json, updated_at
                    ) VALUES (?, 8.0, '{}', 0, 'none', '', ?, ?)
                    """,
                    (stock_id, serialized, now),
                )
            conn.commit()
        finally:
            conn.close()
    return plan


def get_position_sizing_global(db_path: Path = DB_PATH) -> dict[str, Any]:
    """讀取全域資金配置設定（總本金、景氣燈號等）。"""
    init_db(db_path)
    raw = get_setting("position_sizing_global", "", db_path=db_path)
    if not raw:
        return {"total_capital": 200000.0, "business_light": "red", "etf_share_pct": 60.0}
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"total_capital": 200000.0, "business_light": "red", "etf_share_pct": 60.0}


def save_position_sizing_global(cfg: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    """儲存全域資金配置設定至 app_settings。"""
    init_db(db_path)
    set_setting("position_sizing_global", json.dumps(cfg, ensure_ascii=False), db_path=db_path)
    return cfg


def get_position_plan(stock_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """讀取單股左側資金配置與記帳資料（存於 buy_plan_json['position_plan']）。"""
    bp = get_buy_plan(stock_id, db_path=db_path)
    pp = bp.get("position_plan") if isinstance(bp, dict) else None
    return dict(pp) if isinstance(pp, dict) else {}


def upsert_position_plan(stock_id: str, plan: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    """儲存單股左側資金配置與記帳資料，完整保留既有買進計畫卡其他欄位。"""
    bp = get_buy_plan(stock_id, db_path=db_path)
    if not isinstance(bp, dict):
        bp = {}
    bp["position_plan"] = dict(plan)
    upsert_buy_plan(stock_id, bp, db_path=db_path)
    return dict(plan)


def export_user_data(db_path: Path = DB_PATH) -> dict[str, Any]:
    """匯出所有質化檢核筆記、買進計畫、資金配置與自訂觀察名單（供 Streamlit Cloud 休眠備份）。"""
    init_db(db_path)
    pos_global = get_position_sizing_global(db_path=db_path)
    with _DB_LOCK:
        conn = get_connection(db_path)
        try:
            notes = conn.execute("SELECT * FROM qualitative_notes").fetchall()
            wls = conn.execute("SELECT * FROM watchlists WHERE is_preset = 0").fetchall()
            return {
                "exported_at": time.time(),
                "position_sizing_global": pos_global,
                "qualitative_notes": [
                    {
                        "stock_id": r["stock_id"],
                        "industry_cagr": r["industry_cagr"],
                        "moat_checks": json.loads(r["moat_checks_json"] or "{}"),
                        "is_leader": bool(r["is_leader"]),
                        "bad_news_type": r["bad_news_type"],
                        "notes": r["notes"],
                        "buy_plan": json.loads(r["buy_plan_json"] or "{}"),
                    }
                    for r in notes
                ],
                "custom_watchlists": [
                    {
                        "name": r["name"],
                        "stock_ids": json.loads(r["stock_ids_json"] or "[]"),
                    }
                    for r in wls
                ],
            }
        finally:
            conn.close()


def import_user_data(payload: dict[str, Any], db_path: Path = DB_PATH) -> tuple[int, int]:
    """匯入質化檢核筆記、買進計畫、資金配置與自訂觀察名單 JSON，回傳 (匯入筆記數, 匯入名單數)。"""
    init_db(db_path)
    if isinstance(payload.get("position_sizing_global"), dict):
        save_position_sizing_global(payload["position_sizing_global"], db_path=db_path)
    note_cnt = 0
    wl_cnt = 0
    for item in payload.get("qualitative_notes", []):
        sid = str(item.get("stock_id", "")).strip()
        if not sid:
            continue
        upsert_qualitative_note(
            stock_id=sid,
            industry_cagr=float(item.get("industry_cagr", 8.0)),
            moat_checks=dict(item.get("moat_checks", {})),
            is_leader=bool(item.get("is_leader", False)),
            bad_news_type=str(item.get("bad_news_type", "none")),
            notes=str(item.get("notes", "")),
            db_path=db_path,
        )
        if item.get("buy_plan"):
            upsert_buy_plan(sid, dict(item["buy_plan"]), db_path=db_path)
        note_cnt += 1

    for wl in payload.get("custom_watchlists", []):
        name = str(wl.get("name", "")).strip()
        ids = [str(x).strip() for x in wl.get("stock_ids", []) if str(x).strip()]
        if name and ids:
            upsert_watchlist(name, ids, db_path=db_path)
            wl_cnt += 1

    return note_cnt, wl_cnt
