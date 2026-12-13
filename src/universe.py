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


def classify_etf(code: str, name: str) -> str:
    """根據台股 ETF 代號與名稱自動分類為 8 大特色類別。"""
    c = code.strip().upper()
    n = name.strip()

    # 1. 槓桿 / 反向（優先判斷，避免被誤分到市值或原物料）
    if (
        c.endswith("L")
        or c.endswith("R")
        or any(k in n for k in ["正2", "反1", "反2", "2X", "槓桿", "反向"])
    ):
        return "槓桿/反向"

    # 2. 債券型
    if (
        c.endswith("B")
        or any(k in n for k in ["美債", "公債", "債", "國債", "投等", "金融債", "公司債"])
    ):
        return "債券型"

    # 3. 總經原物料（原型期貨，不含正2/反1）
    if (
        c.endswith("U")
        or any(k in n for k in ["黃金", "白銀", "石油", "原油", "黃豆", "銅", "原物料", "美元"])
    ):
        return "總經原物料"

    # 4. 主動式
    if c.endswith("A") or "主動" in n:
        return "主動式"

    # 5. 高股息
    if any(k in n for k in ["高股息", "高息", "優息", "息收", "低波", "股息", "高填息", "雙息"]):
        return "高股息"

    # 6. 市值型 / 大盤指數
    if any(
        k in n
        for k in [
            "台灣50", "臺灣50", "台50", "市值", "藍籌", "標普500", "S&P500", "S&P 500",
            "那斯達克", "NASDAQ", "道瓊", "費城半導體", "FANG", "美國TOP", "全球", "MSCI",
            "中型100", "公司治理", "永續", "旗艦", "加權", "50",
        ]
    ):
        return "市值型"

    # 7. 海外市場型
    if any(
        k in n
        for k in [
            "中國", "A50", "滬深", "陸股", "香港", "恒生", "日經", "日本", "東證",
            "歐洲", "德國", "印度", "越南", "韓國", "東協", "亞太", "美國", "美股",
        ]
    ):
        return "海外市場型"

    # 8. 其餘歸類為主題型（AI、半導體、電動車、5G、金融、太空、航太等）
    return "主題型"


def fetch_tw_universe(top_n_stocks: int = 200) -> Tuple[List[dict], dict]:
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
                        etf_name = name or code
                        etf_items[code] = {
                            "code": code,
                            "ticker": f"{code}.TW",
                            "name": etf_name,
                            "type": "ETF",
                            "category": classify_etf(code, etf_name),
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
                        "category": "權值股",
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
                        etf_name = name or code
                        etf_items[code] = {
                            "code": code,
                            "ticker": f"{code}.TWO",
                            "name": etf_name,
                            "type": "ETF",
                            "category": classify_etf(code, etf_name),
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
                        "category": "權值股",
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
