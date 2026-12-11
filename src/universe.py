"""台股掃描標的清單模組：自動取得「全市場台股 ETF + 市值前 300 大上市櫃個股」。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

import requests

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
UNIVERSE_CACHE_PATH = DATA_DIR / "universe_cache.json"


def _is_tw_etf(code: str) -> bool:
    """判斷是否為台股 ETF（00 開頭，4~6 碼，例如 0050, 00679B, 00937B）。"""
    if not code.startswith("00"):
        return False
    return 4 <= len(code) <= 6


def fetch_tw_universe(top_n_stocks: int = 300) -> Tuple[List[dict], dict]:
    """
    從證交所與櫃買中心 OpenAPI 動態取得：
      1. 全市場台股 ETF（上市 + 上櫃）
      2. 市值前 top_n_stocks 大上市櫃個股

    Returns:
        (items, stats)
        items 每個元素為 {"code": "0050", "ticker": "0050.TW", "name": "元大台灣50", "type": "ETF"|"STOCK", "market_cap": float}
    """
    etf_items: Dict[str, dict] = {}
    stock_items: Dict[str, dict] = {}

    # 1. 上市每日行情（含價格）與公司基本資料（含實收資本額）
    twse_prices: Dict[str, Tuple[str, float]] = {}
    try:
        r = requests.get("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", timeout=10)
        if r.status_code == 200:
            for row in r.json():
                code = str(row.get("Code", "")).strip()
                name = str(row.get("Name", "")).strip()
                close_str = str(row.get("ClosingPrice", "")).replace(",", "").strip()
                try:
                    price = float(close_str)
                except ValueError:
                    price = 0.0
                if code:
                    twse_prices[code] = (name, price)
                    if _is_tw_etf(code):
                        etf_items[code] = {
                            "code": code,
                            "ticker": f"{code}.TW",
                            "name": name or code,
                            "type": "ETF",
                            "market_cap": 0.0,
                        }
    except Exception:
        pass

    try:
        r = requests.get("https://openapi.twse.com.tw/v1/opendata/t187ap03_L", timeout=10)
        if r.status_code == 200:
            for row in r.json():
                code = str(row.get("公司代號", "")).strip()
                if not code or _is_tw_etf(code) or code not in twse_prices:
                    continue
                cap_str = str(row.get("實收資本額", "")).replace(",", "").strip()
                try:
                    capital = float(cap_str)
                except ValueError:
                    capital = 0.0
                name, price = twse_prices[code]
                if capital > 0 and price > 0:
                    # 台灣面額多為 10 元，市值 ≈ (實收資本額 / 10) * 股價
                    mkt_cap = (capital / 10.0) * price
                    stock_items[code] = {
                        "code": code,
                        "ticker": f"{code}.TW",
                        "name": name or str(row.get("公司簡稱", code)).strip(),
                        "type": "STOCK",
                        "market_cap": mkt_cap,
                    }
    except Exception:
        pass

    # 2. 上櫃每日行情與公司基本資料
    tpex_prices: Dict[str, Tuple[str, float]] = {}
    try:
        r = requests.get("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes", timeout=10)
        if r.status_code == 200:
            for row in r.json():
                code = str(row.get("SecuritiesCompanyCode", "")).strip()
                name = str(row.get("CompanyName", "")).strip()
                close_str = str(row.get("Close", "")).replace(",", "").strip()
                try:
                    price = float(close_str)
                except ValueError:
                    price = 0.0
                if code:
                    tpex_prices[code] = (name, price)
                    if _is_tw_etf(code) and code not in etf_items:
                        etf_items[code] = {
                            "code": code,
                            "ticker": f"{code}.TWO",
                            "name": name or code,
                            "type": "ETF",
                            "market_cap": 0.0,
                        }
    except Exception:
        pass

    try:
        r = requests.get("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O", timeout=10)
        if r.status_code == 200:
            for row in r.json():
                code = str(row.get("SecuritiesCompanyCode", "")).strip()
                if not code or _is_tw_etf(code) or code not in tpex_prices or code in stock_items:
                    continue
                cap_str = str(row.get("PaidinCapital", "")).replace(",", "").strip()
                try:
                    capital = float(cap_str)
                except ValueError:
                    capital = 0.0
                name, price = tpex_prices[code]
                if capital > 0 and price > 0:
                    mkt_cap = (capital / 10.0) * price
                    stock_items[code] = {
                        "code": code,
                        "ticker": f"{code}.TWO",
                        "name": name or str(row.get("CompanyAbbreviation", code)).strip(),
                        "type": "STOCK",
                        "market_cap": mkt_cap,
                    }
    except Exception:
        pass

    # 若線上 API 失敗且已有快取，則讀取快取
    if not etf_items and not stock_items and UNIVERSE_CACHE_PATH.exists():
        cached = json.loads(UNIVERSE_CACHE_PATH.read_text(encoding="utf-8"))
        return cached.get("items", []), cached.get("stats", {})

    # 依市值排序取前 top_n_stocks 大個股
    sorted_stocks = sorted(stock_items.values(), key=lambda x: x["market_cap"], reverse=True)[:top_n_stocks]
    sorted_etfs = sorted(etf_items.values(), key=lambda x: x["code"])

    all_items = sorted_etfs + sorted_stocks
    stats = {
        "etf_count": len(sorted_etfs),
        "stock_count": len(sorted_stocks),
        "total_count": len(all_items),
    }

    # 儲存快取備援
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UNIVERSE_CACHE_PATH.write_text(
        json.dumps({"stats": stats, "items": all_items}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return all_items, stats
