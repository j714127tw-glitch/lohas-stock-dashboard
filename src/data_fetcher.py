"""台股（含 ETF）資料擷取與中文名稱對照模組。"""

from __future__ import annotations

import time
from typing import Dict, Optional, Tuple

import pandas as pd
import requests
import yfinance as yf

# 簡易記憶體快取，避免重複打外部 API
_NAME_MAP_CACHE: Dict[str, str] = {}
_NAME_MAP_TS: float = 0.0
_PRICE_CACHE: Dict[Tuple[str, str], Tuple[float, pd.DataFrame, str]] = {}
_FUNDAMENTAL_CACHE: Dict[str, Tuple[float, dict]] = {}

# 常見標的備援中文名稱（當證交所 OpenAPI 無法連線時使用）
FALLBACK_NAMES: Dict[str, str] = {
    "0050": "元大台灣50",
    "0056": "元大高股息",
    "006208": "富邦台50",
    "00878": "國泰永續高股息",
    "00919": "群益台灣精選高息",
    "00929": "復華台灣科技優息",
    "00713": "元大台灣高息低波",
    "00679B": "元大美債20年",
    "00687B": "國泰20年美債",
    "2330": "台積電",
    "2317": "鴻海",
    "2454": "聯發科",
    "2308": "台達電",
    "2881": "富邦金",
    "2882": "國泰金",
    "2891": "中信金",
    "6669": "緯穎",
}


def get_tw_stock_name_map() -> Dict[str, str]:
    """取得台股上市櫃代號與中文名稱對照表（快取 12 小時）。"""
    global _NAME_MAP_CACHE, _NAME_MAP_TS
    now = time.time()
    if _NAME_MAP_CACHE and (now - _NAME_MAP_TS) < 43200:
        return _NAME_MAP_CACHE

    name_map = dict(FALLBACK_NAMES)

    # 1. 證交所上市每日行情 OpenAPI（含上市股票與 ETF）
    try:
        resp = requests.get(
            "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL",
            timeout=6,
        )
        if resp.status_code == 200:
            for item in resp.json():
                code = str(item.get("Code", "")).strip()
                name = str(item.get("Name", "")).strip()
                if code and name:
                    name_map[code] = name
    except Exception:
        pass

    # 2. 櫃買中心上櫃每日行情 OpenAPI（含上櫃股票與債券 ETF）
    try:
        resp = requests.get(
            "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes",
            timeout=6,
        )
        if resp.status_code == 200:
            for item in resp.json():
                code = str(item.get("SecuritiesCompanyCode", "")).strip()
                name = str(item.get("CompanyName", "")).strip()
                if code and name:
                    name_map[code] = name
    except Exception:
        pass

    _NAME_MAP_CACHE = name_map
    _NAME_MAP_TS = now
    return name_map


def search_tw_stocks(query: str, max_results: int = 20) -> list[Tuple[str, str]]:
    """
    依代號或中文名稱（支援部分關鍵字模糊比對）搜尋台股與 ETF。
    完全使用記憶體快取字典比對，不消耗外部 API 額度。
    """
    q = query.strip().upper()
    if not q:
        return []

    name_map = get_tw_stock_name_map()
    exact_code: list[Tuple[str, str]] = []
    exact_name: list[Tuple[str, str]] = []
    prefix_match: list[Tuple[str, str]] = []
    partial_match: list[Tuple[str, str]] = []

    for code, name in name_map.items():
        c_up = code.upper()
        n_up = name.upper()
        if c_up == q:
            exact_code.append((code, name))
        elif n_up == q:
            exact_name.append((code, name))
        elif c_up.startswith(q) or n_up.startswith(q):
            prefix_match.append((code, name))
        elif q in c_up or q in n_up:
            partial_match.append((code, name))

    prefix_match.sort(key=lambda x: (len(x[0]), x[0]))
    partial_match.sort(key=lambda x: (len(x[1]), x[0]))
    combined = exact_code + exact_name + prefix_match + partial_match
    return combined[:max_results]


def is_tw_symbol(raw_symbol: str) -> bool:
    """判斷是否為台股（數字開頭或明確帶有 .TW / .TWO）。"""
    s = raw_symbol.strip().upper()
    if s.endswith(".TW") or s.endswith(".TWO"):
        return True
    return len(s) > 0 and s[0].isdigit()


def resolve_symbol_candidates(raw_symbol: str) -> list[str]:
    """將使用者輸入的代號轉換為 yfinance 候選代碼清單（自動區分台股與美股）。"""
    s = raw_symbol.strip().upper()
    if not s:
        return []
    if s.endswith(".TW") or s.endswith(".TWO"):
        return [s]
    if s[0].isdigit():
        return [f"{s}.TW", f"{s}.TWO"]
    # 純英文字母（如 AAPL, NVDA, VOO, BRK-B）直接視為美股代號
    return [s]


def fetch_fundamentals(ticker_sym: str, cache_ttl_sec: int = 21600) -> dict:
    """
    透過 yfinance 取得單檔標的之基本面體檢指標（目前本益比、預估本益比、淨值比、營收/獲利成長率）。
    內建 6 小時記憶體快取，任何欄位缺失皆安全回傳 None。
    """
    now = time.time()
    if ticker_sym in _FUNDAMENTAL_CACHE:
        ts, cached = _FUNDAMENTAL_CACHE[ticker_sym]
        if (now - ts) < cache_ttl_sec:
            return dict(cached)

    result: dict = {
        "short_name": None,
        "trailing_pe": None,
        "forward_pe": None,
        "pb": None,
        "revenue_growth_pct": None,
        "earnings_growth_pct": None,
        "quote_type": None,
    }
    try:
        info = yf.Ticker(ticker_sym).info or {}
        result["short_name"] = info.get("shortName") or info.get("longName")
        result["quote_type"] = info.get("quoteType")
        if info.get("trailingPE") is not None:
            result["trailing_pe"] = round(float(info["trailingPE"]), 2)
        if info.get("forwardPE") is not None:
            result["forward_pe"] = round(float(info["forwardPE"]), 2)
        if info.get("priceToBook") is not None:
            result["pb"] = round(float(info["priceToBook"]), 2)
        if info.get("revenueGrowth") is not None:
            result["revenue_growth_pct"] = round(float(info["revenueGrowth"]) * 100.0, 1)
        if info.get("earningsGrowth") is not None:
            result["earnings_growth_pct"] = round(float(info["earningsGrowth"]) * 100.0, 1)
    except Exception:
        pass

    _FUNDAMENTAL_CACHE[ticker_sym] = (now, dict(result))
    return result


def fetch_stock_history(
    raw_symbol: str,
    period: str = "10y",
    cache_ttl_sec: int = 300,
) -> Tuple[pd.DataFrame, str, str]:
    """
    抓取台股（含 ETF）還原開高低收日線資料。

    Returns:
        (df, resolved_ticker, display_name)
        df 欄位包含: Open, High, Low, Close, Volume（索引為無時區的 DatetimeIndex）
    Raises:
        ValueError: 若找不到該股票或資料為空
    """
    clean_input = raw_symbol.strip().upper()
    if not clean_input:
        raise ValueError("請輸入有效的台股或 ETF 代號（例如 0050、2330）。")

    cache_key = (clean_input, period)
    now = time.time()
    if cache_key in _PRICE_CACHE:
        ts, cached_df, cached_ticker = _PRICE_CACHE[cache_key]
        if (now - ts) < cache_ttl_sec and not cached_df.empty:
            name_map = get_tw_stock_name_map()
            base_code = cached_ticker.split(".")[0]
            display_name = name_map.get(base_code, base_code)
            return cached_df.copy(), cached_ticker, display_name

    candidates = resolve_symbol_candidates(clean_input)
    df = pd.DataFrame()
    resolved_ticker = ""
    yf_short_name: Optional[str] = None

    for ticker_sym in candidates:
        try:
            tk = yf.Ticker(ticker_sym)
            hist = tk.history(period=period, auto_adjust=False, actions=False)
            if hist is not None and not hist.empty and len(hist) >= 30:
                df = hist
                resolved_ticker = ticker_sym
                try:
                    info = tk.fast_info
                    _ = info  # 僅確保連線有效
                except Exception:
                    pass
                break
        except Exception:
            continue

    if df.empty or not resolved_ticker:
        raise ValueError(f"找不到代號「{clean_input}」的台股或美股歷史資料，請確認代號是否正確。")

    # 標準化索引與欄位（同時保留原始收盤價 RawClose 與還原開高低收）
    df = df.copy()
    if "Adj Close" in df.columns and not df["Adj Close"].isna().all():
        raw_close = df["Close"].astype(float)
        adj_close = df["Adj Close"].astype(float)
        factor = (adj_close / raw_close.replace(0, float("nan"))).fillna(1.0)
        df["RawClose"] = raw_close
        df["Open"] = df["Open"].astype(float) * factor
        df["High"] = df["High"].astype(float) * factor
        df["Low"] = df["Low"].astype(float) * factor
        df["Close"] = adj_close
    else:
        df["RawClose"] = df["Close"].astype(float)

    df = df[["Open", "High", "Low", "Close", "RawClose", "Volume"]].copy()
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    df.index = pd.to_datetime(df.index).normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["Close"])

    _PRICE_CACHE[cache_key] = (now, df.copy(), resolved_ticker)

    name_map = get_tw_stock_name_map()
    base_code = resolved_ticker.split(".")[0]
    if is_tw_symbol(resolved_ticker):
        display_name = name_map.get(base_code, yf_short_name or base_code)
    else:
        # 美股：若有快取基本面名稱則直接帶入，否則先顯示美股代號（或可於需要時補充）
        cached_fund = _FUNDAMENTAL_CACHE.get(resolved_ticker)
        if cached_fund and cached_fund[1].get("short_name"):
            display_name = str(cached_fund[1]["short_name"])
        else:
            display_name = yf_short_name or base_code

    return df, resolved_ticker, display_name
