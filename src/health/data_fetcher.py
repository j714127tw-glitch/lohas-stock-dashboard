from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from src.health.config import (
    CACHE_TTL_FUNDAMENTAL,
    CACHE_TTL_MARKET,
    CACHE_TTL_PRICE,
    DB_PATH,
    FINMIND_URL,
    TPEX_DIRECTOR_URL,
    TPEX_PROFILE_URL,
    TWSE_DIRECTOR_URL,
    TWSE_PROFILE_URL,
)
from src.health.database import cache_get, cache_set, get_setting


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "").replace("%", "").strip()
    if not s or s in ("-", "－", "N/A", "nan", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_yyyymmdd(val: Any) -> str | None:
    if not val:
        return None
    s = str(val).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s
    return None


def _read_streamlit_secret(key: str) -> str:
    try:
        import streamlit as st

        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return ""


def resolve_finmind_token(explicit_token: str | None = None, db_path: Path = DB_PATH) -> tuple[str, str]:
    """依 4 層優先序讀取 FinMind Token，回傳 (token, 來源說明)。"""
    if explicit_token is not None and explicit_token.strip():
        return explicit_token.strip(), "參數傳入"

    env_tok = os.environ.get("FINMIND_TOKEN", "").strip()
    if env_tok:
        return env_tok, "環境變數 (FINMIND_TOKEN)"

    sec_tok = _read_streamlit_secret("FINMIND_TOKEN")
    if sec_tok:
        return sec_tok, "Streamlit Secrets"

    db_tok = get_setting("finmind_token", "", db_path=db_path).strip()
    if db_tok:
        return db_tok, "本機資料庫設定"

    return "", "未設定（免登入 300 次/小時）"


def convert_external_prices_df(df_daily: pd.DataFrame) -> list[dict[str, Any]]:
    """將 lohas-stock-dashboard 的 yfinance df_daily（含 RawClose）轉為 FinMind 相容價格序列。"""
    if df_daily is None or df_daily.empty or "RawClose" not in df_daily.columns:
        return []
    df = df_daily.copy().sort_index()
    cutoff = df.index.max() - pd.Timedelta(days=365 * 6 + 180)
    df = df[df.index >= cutoff]
    if len(df) < 200:
        return []

    raw_c = pd.to_numeric(df["RawClose"], errors="coerce")
    adj_c = pd.to_numeric(df["Close"], errors="coerce")
    factor = (raw_c / adj_c.replace(0, float("nan"))).fillna(1.0)
    raw_o = pd.to_numeric(df["Open"], errors="coerce") * factor
    raw_h = pd.to_numeric(df["High"], errors="coerce") * factor
    raw_l = pd.to_numeric(df["Low"], errors="coerce") * factor
    vol = pd.to_numeric(df["Volume"], errors="coerce").fillna(0)

    out: list[dict[str, Any]] = []
    for idx in range(len(df)):
        c = raw_c.iloc[idx]
        if pd.isna(c):
            continue
        dt_str = df.index[idx].strftime("%Y-%m-%d")
        out.append(
            {
                "date": dt_str,
                "open": float(raw_o.iloc[idx]) if pd.notna(raw_o.iloc[idx]) else float(c),
                "max": float(raw_h.iloc[idx]) if pd.notna(raw_h.iloc[idx]) else float(c),
                "min": float(raw_l.iloc[idx]) if pd.notna(raw_l.iloc[idx]) else float(c),
                "close": float(c),
                "Trading_Volume": float(vol.iloc[idx]),
            }
        )
    return out


class TaiwanStockDataFetcher:
    """台股公開資料與 FinMind REST API 擷取器（含 SQLite TTL 快取與外部股價複用）。"""

    def __init__(self, db_path: Path = DB_PATH, token: str | None = None):
        self.db_path = db_path
        resolved_tok, source_lbl = resolve_finmind_token(token, db_path=db_path)
        self.token = resolved_tok
        self.token_source = source_lbl
        self._session = requests.Session()

    def _get_json(self, url: str, params: dict[str, Any] | None = None, timeout: int = 18) -> Any:
        resp = self._session.get(url, params=params, timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def _fetch_cached(
        self,
        cache_key: str,
        ttl: int,
        fetcher_fn: Any,
        force_refresh: bool = False,
        warnings: list[str] | None = None,
    ) -> Any:
        if not force_refresh:
            cached = cache_get(cache_key, db_path=self.db_path)
            if cached is not None:
                return cached
        try:
            data = fetcher_fn()
            cache_set(cache_key, data, ttl, db_path=self.db_path)
            return data
        except Exception as exc:
            stale = cache_get(cache_key, db_path=self.db_path, ignore_ttl=True)
            if stale is not None:
                if warnings is not None:
                    warnings.append(f"{cache_key} 連線更新失敗，暫用舊快取（{exc}）")
                return stale
            if warnings is not None:
                warnings.append(f"{cache_key} 擷取失敗：{exc}")
            return None

    def _finmind_query(
        self,
        dataset: str,
        data_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"dataset": dataset}
        if data_id:
            params["data_id"] = data_id
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        if self.token:
            params["token"] = self.token
        payload = self._get_json(FINMIND_URL, params=params, timeout=22)
        status = payload.get("status", 200)
        msg = payload.get("msg", "")
        if status != 200:
            raise RuntimeError(f"FinMind {dataset} HTTP {status}: {msg}")
        return payload.get("data", [])

    def get_all_stock_info(self, force_refresh: bool = False, warnings: list[str] | None = None) -> list[dict[str, Any]]:
        data = self._fetch_cached(
            "finmind_all_stock_info",
            CACHE_TTL_MARKET,
            lambda: self._finmind_query("TaiwanStockInfo"),
            force_refresh=force_refresh,
            warnings=warnings,
        )
        return data or []

    def _get_twse_profiles(self, force_refresh: bool = False, warnings: list[str] | None = None) -> dict[str, dict[str, Any]]:
        def _load() -> dict[str, dict[str, Any]]:
            raw = self._get_json(TWSE_PROFILE_URL, timeout=20)
            out: dict[str, dict[str, Any]] = {}
            for row in raw:
                sid = str(row.get("公司代號", "")).strip()
                if sid:
                    out[sid] = {
                        "listing_date": _parse_yyyymmdd(row.get("上市日期")),
                        "capital": _safe_float(row.get("實收資本額")),
                        "issued_shares": _safe_float(row.get("已發行普通股數或TDR原股發行股數")),
                        "foreign_country": str(row.get("外國企業註冊地國", "")).strip(),
                    }
            return out

        return self._fetch_cached(
            "twse_profiles", CACHE_TTL_MARKET, _load, force_refresh=force_refresh, warnings=warnings
        ) or {}

    def _get_tpex_profiles(self, force_refresh: bool = False, warnings: list[str] | None = None) -> dict[str, dict[str, Any]]:
        def _load() -> dict[str, dict[str, Any]]:
            raw = self._get_json(TPEX_PROFILE_URL, timeout=20)
            out: dict[str, dict[str, Any]] = {}
            for row in raw:
                sid = str(row.get("SecuritiesCompanyCode", "")).strip()
                if sid:
                    out[sid] = {
                        "listing_date": _parse_yyyymmdd(row.get("DateOfListing")),
                        "capital": _safe_float(row.get("Paidin.Capital.NTDollars")),
                        "issued_shares": _safe_float(row.get("IssueShares")),
                        "foreign_country": str(row.get("Registration", "")).strip(),
                    }
            return out

        return self._fetch_cached(
            "tpex_profiles", CACHE_TTL_MARKET, _load, force_refresh=force_refresh, warnings=warnings
        ) or {}

    def _get_directors_summary(self, market: str, force_refresh: bool = False, warnings: list[str] | None = None) -> dict[str, dict[str, float]]:
        is_tpex = market.lower() == "tpex"
        cache_key = "tpex_directors" if is_tpex else "twse_directors"
        url = TPEX_DIRECTOR_URL if is_tpex else TWSE_DIRECTOR_URL

        def _load() -> dict[str, dict[str, float]]:
            raw = self._get_json(url, timeout=22)
            agg: dict[str, dict[str, float]] = {}
            for row in raw:
                sid = str(row.get("公司代號", "")).strip()
                if not sid:
                    continue
                held = _safe_float(row.get("目前持股")) or 0.0
                pledged = _safe_float(row.get("設質股數")) or 0.0
                entry = agg.setdefault(sid, {"held_shares": 0.0, "pledged_shares": 0.0})
                entry["held_shares"] += held
                entry["pledged_shares"] += pledged
            return agg

        return self._fetch_cached(
            cache_key, CACHE_TTL_MARKET, _load, force_refresh=force_refresh, warnings=warnings
        ) or {}

    def fetch_stock_bundle(
        self,
        stock_id: str,
        force_refresh: bool = False,
        external_prices_df: pd.DataFrame | None = None,
    ) -> dict[str, Any]:
        """併發取得單股所需全部財報、營收、股價、股利與董監籌碼資料。"""
        warnings: list[str] = []
        sid = stock_id.strip()
        today = datetime.now().date()
        start_10y = (today - timedelta(days=365 * 11)).strftime("%Y-%m-%d")
        start_6y = (today - timedelta(days=365 * 6 + 180)).strftime("%Y-%m-%d")
        start_5y = (today - timedelta(days=365 * 5 + 90)).strftime("%Y-%m-%d")
        start_1y = (today - timedelta(days=400)).strftime("%Y-%m-%d")

        info_list = self.get_all_stock_info(force_refresh=force_refresh, warnings=warnings)
        stock_info = next((r for r in info_list if str(r.get("stock_id", "")).strip() == sid), None)
        if not stock_info:
            direct = self._fetch_cached(
                f"fm_info_{sid}",
                CACHE_TTL_MARKET,
                lambda: self._finmind_query("TaiwanStockInfo", data_id=sid),
                force_refresh=force_refresh,
                warnings=warnings,
            )
            if direct:
                stock_info = direct[0]

        if not stock_info:
            raise ValueError(f"找不到台股代碼 `{sid}` 的基本資料，請確認代碼是否正確。")

        market = str(stock_info.get("type", "twse")).lower()
        reused_prices = convert_external_prices_df(external_prices_df) if external_prices_df is not None else []

        tasks: dict[str, tuple[int, Any]] = {
            "financial_statements": (
                CACHE_TTL_FUNDAMENTAL,
                lambda: self._finmind_query("TaiwanStockFinancialStatements", sid, start_10y),
            ),
            "balance_sheet": (
                CACHE_TTL_FUNDAMENTAL,
                lambda: self._finmind_query("TaiwanStockBalanceSheet", sid, start_10y),
            ),
            "cash_flows": (
                CACHE_TTL_FUNDAMENTAL,
                lambda: self._finmind_query("TaiwanStockCashFlowsStatement", sid, start_10y),
            ),
            "month_revenue": (
                CACHE_TTL_FUNDAMENTAL,
                lambda: self._finmind_query("TaiwanStockMonthRevenue", sid, start_5y),
            ),
            "dividends": (
                CACHE_TTL_FUNDAMENTAL,
                lambda: self._finmind_query("TaiwanStockDividend", sid, start_10y),
            ),
            "shareholding": (
                CACHE_TTL_PRICE,
                lambda: self._finmind_query("TaiwanStockShareholding", sid, start_1y),
            ),
            "institutional": (
                CACHE_TTL_PRICE,
                lambda: self._finmind_query("TaiwanStockInstitutionalInvestorsBuySell", sid, start_1y),
            ),
        }

        if not reused_prices:
            tasks["prices"] = (
                CACHE_TTL_PRICE,
                lambda: self._finmind_query("TaiwanStockPrice", sid, start_6y),
            )

        # 僅在用戶明確啟用 Sponsor 集保查詢時才打 TaiwanStockHoldingSharesPer，避免免費帳號白白噴 400
        if self.token and get_setting("enable_sponsor_holding_per", "0", db_path=self.db_path) == "1":
            tasks["holding_shares_per"] = (
                CACHE_TTL_PRICE,
                lambda: self._finmind_query("TaiwanStockHoldingSharesPer", sid, start_1y),
            )

        results: dict[str, Any] = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            future_map = {
                pool.submit(
                    self._fetch_cached,
                    f"fm_{key}_{sid}",
                    ttl,
                    fn,
                    force_refresh,
                    warnings,
                ): key
                for key, (ttl, fn) in tasks.items()
            }
            prof_future = pool.submit(
                self._get_tpex_profiles if market == "tpex" else self._get_twse_profiles,
                force_refresh,
                warnings,
            )
            dir_future = pool.submit(self._get_directors_summary, market, force_refresh, warnings)

            for fut in as_completed(future_map):
                key = future_map[fut]
                results[key] = fut.result() or []

            market_profiles = prof_future.result() or {}
            directors_map = dir_future.result() or {}

        if reused_prices:
            results["prices"] = reused_prices

        profile_extra = market_profiles.get(sid, {})
        director_extra = directors_map.get(sid, {})

        shareholding_rows = results.get("shareholding", [])
        latest_sh = shareholding_rows[-1] if shareholding_rows else {}
        issued_shares = _safe_float(latest_sh.get("NumberOfSharesIssued")) or profile_extra.get("issued_shares")
        foreign_ratio = _safe_float(latest_sh.get("ForeignInvestmentSharesRatio"))

        dir_held = director_extra.get("held_shares")
        dir_pledged = director_extra.get("pledged_shares")
        dir_holding_pct = None
        dir_pledge_pct = None
        if dir_held is not None and issued_shares and issued_shares > 0:
            dir_holding_pct = round(min(100.0, dir_held / issued_shares * 100.0), 2)
        if dir_held is not None and dir_held > 0 and dir_pledged is not None:
            dir_pledge_pct = round(min(100.0, dir_pledged / dir_held * 100.0), 2)

        return {
            "stock_info": stock_info,
            "market": market,
            "profile_extra": profile_extra,
            "issued_shares": issued_shares,
            "foreign_holding_ratio_pct": foreign_ratio,
            "director_holding_ratio_pct": dir_holding_pct,
            "director_pledge_ratio_pct": dir_pledge_pct,
            "financial_statements": results.get("financial_statements", []),
            "balance_sheet": results.get("balance_sheet", []),
            "cash_flows": results.get("cash_flows", []),
            "month_revenue": results.get("month_revenue", []),
            "dividends": results.get("dividends", []),
            "prices": results.get("prices", []),
            "institutional": results.get("institutional", []),
            "holding_shares_per": results.get("holding_shares_per", []),
            "has_token": bool(self.token),
            "reused_yfinance_prices": bool(reused_prices),
            "warnings": warnings,
        }
