from __future__ import annotations

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "stock_health.db"

FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"
TWSE_PROFILE_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
TPEX_PROFILE_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O"
TWSE_DIRECTOR_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap11_L"
TPEX_DIRECTOR_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap11_O"

FINANCIAL_INDUSTRIES = {
    "金融業",
    "金融保險業",
    "金融保險",
    "銀行業",
    "證券期貨業",
    "保險業",
}

CONSTRUCTION_INDUSTRIES = {
    "建材營造",
    "建材營造業",
    "營建業",
}

HIGH_TURNOVER_INDUSTRIES = {
    "貿易百貨",
    "貿易百貨業",
    "電腦及週邊設備業",
    "電腦及周邊設備業",
    "電子通路業",
    "其他電子業",
    "觀光餐旅",
    "觀光事業",
    "通信網路業",
}

CYCLICAL_INDUSTRIES = {
    "水泥工業",
    "水泥業",
    "塑膠工業",
    "塑膠業",
    "紡織纖維",
    "紡織業",
    "造紙工業",
    "造紙業",
    "鋼鐵工業",
    "鋼鐵業",
    "橡膠工業",
    "橡膠業",
    "航運業",
    "化學工業",
    "玻璃陶瓷",
    "油電燃氣業",
    "建材營造",
    "建材營造業",
}

FOUR_TRAGIC_STOCKS = {
    "2408": "四大慘業（DRAM/記憶體）",
    "2344": "四大慘業（記憶體）",
    "2337": "四大慘業（記憶體）",
    "2409": "四大慘業（面板）",
    "3481": "四大慘業（面板）",
    "6116": "四大慘業（面板）",
    "6244": "四大慘業（太陽能）",
    "6443": "四大慘業（太陽能）",
    "3576": "四大慘業（太陽能）",
    "3691": "四大慘業（太陽能）",
    "2393": "四大慘業（LED）",
    "3714": "四大慘業（LED）",
    "2448": "四大慘業（LED）",
}

LARGE_CAP_PRESETS = {
    "2330", "2317", "2454", "2308", "2382", "2412", "3045", "4904",
    "2912", "5903", "2881", "2882", "2884", "2885", "2886", "2891",
    "2892", "2880", "5880", "3231", "4938", "2347", "2395", "2376",
    "3711", "6239", "1216", "1101", "1102", "1301", "1303", "2002",
    "9910", "9904", "9917", "1707", "3023",
}

HOLDING_KEYWORDS = ("控股", "投控", "金控")

STYLE_WEIGHTS = {
    "balanced": {
        "label": "均衡型（預設）",
        "A_profitability": 25,
        "B_cashflow": 25,
        "C_structure": 20,
        "D_momentum": 15,
        "E_governance": 15,
    },
    "defensive": {
        "label": "穩健存股防禦型",
        "A_profitability": 20,
        "B_cashflow": 25,
        "C_structure": 25,
        "D_momentum": 10,
        "E_governance": 20,
    },
    "growth": {
        "label": "價值成長進攻型",
        "A_profitability": 30,
        "B_cashflow": 20,
        "C_structure": 15,
        "D_momentum": 25,
        "E_governance": 10,
    },
}

DEFAULT_WATCHLISTS = {
    "經典驗證組": ["2330", "2912", "2317", "1707", "2886"],
    "艾蜜莉精選藍籌": ["2330", "2308", "2412", "2912", "2317", "3045", "4904", "9917", "1707", "6239"],
    "電子代工五哥": ["2317", "2382", "3231", "2324", "4938"],
    "電信三雄": ["2412", "3045", "4904"],
    "半導體同業": ["2330", "2303", "2454", "3034", "3711"],
    "金融存股組": ["2886", "2892", "2884", "2891", "2881"],
}

CACHE_TTL_MARKET = 24 * 3600
CACHE_TTL_FUNDAMENTAL = 12 * 3600
CACHE_TTL_PRICE = 4 * 3600
