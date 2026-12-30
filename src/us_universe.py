"""美股精選標的清單模組：精選美股/原物料 ETF + S&P 500 / Nasdaq 100 前 100 大龍頭。"""

from __future__ import annotations

from typing import List, Tuple

# 精選美股與全球代表性 ETF（含分類）
US_CURATED_ETFS: List[Tuple[str, str, str]] = [
    # (代號, 顯示名稱, 分類)
    ("VOO", "Vanguard S&P 500 ETF", "市值型"),
    ("SPY", "SPDR S&P 500 ETF", "市值型"),
    ("VTI", "Vanguard 整體美股", "市值型"),
    ("VT", "Vanguard 全世界股票", "市值型"),
    ("QQQ", "Invesco 那斯達克100", "市值型"),
    ("QQQM", "Invesco 那斯達克100(低費率)", "市值型"),
    ("DIA", "SPDR 道瓊工業指數", "市值型"),
    ("IWM", "iShares 羅素2000小型股", "市值型"),
    ("ACWI", "iShares MSCI 全球指數", "市值型"),
    ("SMH", "VanEck 半導體 ETF", "主題型"),
    ("SOXX", "iShares 費城半導體", "主題型"),
    ("XLK", "SPDR 科技類股", "主題型"),
    ("XLF", "SPDR 金融類股", "主題型"),
    ("XLV", "SPDR 醫療保健", "主題型"),
    ("XLE", "SPDR 能源類股", "主題型"),
    ("XLI", "SPDR 工業類股", "主題型"),
    ("XLY", "SPDR 非必需消費", "主題型"),
    ("XLP", "SPDR 必需消費", "主題型"),
    ("XLU", "SPDR 公用事業", "主題型"),
    ("XLC", "SPDR 通訊服務", "主題型"),
    ("ITA", "iShares 美國航太國防", "主題型"),
    ("IBB", "iShares 生技指數", "主題型"),
    ("SCHD", "Schwab 美國紅利高股息", "高股息"),
    ("VYM", "Vanguard 高股息", "高股息"),
    ("VIG", "Vanguard 股息成長", "高股息"),
    ("EFA", "iShares 已開發市場(美加外)", "海外市場型"),
    ("EEM", "iShares 新興市場", "海外市場型"),
    ("VGK", "Vanguard 歐洲股市", "海外市場型"),
    ("EWJ", "iShares 日本股市", "海外市場型"),
    ("INDA", "iShares 印度股市", "海外市場型"),
    ("GLD", "SPDR 黃金 ETF", "總經原物料"),
    ("IAU", "iShares 黃金信託", "總經原物料"),
    ("SLV", "iShares 白銀信託", "總經原物料"),
    ("USO", "United States 石油基金", "總經原物料"),
    ("COPX", "Global X 銅礦 ETF", "總經原物料"),
    ("TLT", "iShares 20年期以上美債", "債券型"),
    ("IEF", "iShares 7-10年期美債", "債券型"),
    ("BND", "Vanguard 美國總體債券", "債券型"),
    ("LQD", "iShares 投資級公司債", "債券型"),
]

# S&P 500 市值前 100 大 + Nasdaq 100 核心權值龍頭（含 ADR 代表）
US_TOP100_STOCKS: List[Tuple[str, str]] = [
    ("AAPL", "Apple 蘋果"),
    ("MSFT", "Microsoft 微軟"),
    ("NVDA", "NVIDIA 輝達"),
    ("AMZN", "Amazon 亞馬遜"),
    ("GOOGL", "Alphabet (Google)"),
    ("META", "Meta Platforms"),
    ("BRK-B", "Berkshire 波克夏"),
    ("TSLA", "Tesla 特斯拉"),
    ("AVGO", "Broadcom 博通"),
    ("TSM", "TSMC 台積電ADR"),
    ("LLY", "Eli Lilly 禮來"),
    ("WMT", "Walmart 沃爾瑪"),
    ("JPM", "JPMorgan 摩根大通"),
    ("V", "Visa 威士"),
    ("MA", "Mastercard 萬事達"),
    ("ORCL", "Oracle 甲骨文"),
    ("UNH", "UnitedHealth 聯合健康"),
    ("XOM", "Exxon Mobil 埃克森美孚"),
    ("COST", "Costco 好市多"),
    ("HD", "Home Depot 家得寶"),
    ("PG", "Procter & Gamble 寶僑"),
    ("JNJ", "Johnson & Johnson 嬌生"),
    ("NFLX", "Netflix 網飛"),
    ("BAC", "Bank of America 美國銀行"),
    ("ABBV", "AbbVie 艾伯維"),
    ("CRM", "Salesforce"),
    ("CVX", "Chevron 雪佛龍"),
    ("KO", "Coca-Cola 可口可樂"),
    ("PEP", "PepsiCo 百事可樂"),
    ("MRK", "Merck 默克"),
    ("TMO", "Thermo Fisher 賽默飛"),
    ("AMD", "AMD 超微"),
    ("ASML", "ASML 艾司摩爾"),
    ("ACN", "Accenture 埃森哲"),
    ("CSCO", "Cisco 思科"),
    ("ADBE", "Adobe 奧多比"),
    ("MCD", "McDonald's 麥當勞"),
    ("LIN", "Linde 林德氣體"),
    ("ABT", "Abbott 亞培"),
    ("WFC", "Wells Fargo 富國銀行"),
    ("IBM", "IBM"),
    ("GE", "GE Aerospace"),
    ("PM", "Philip Morris 菲利普莫里斯"),
    ("ISRG", "Intuitive Surgical 直覺外科"),
    ("NOW", "ServiceNow"),
    ("INTU", "Intuit"),
    ("QCOM", "Qualcomm 高通"),
    ("TXN", "Texas Instruments 德儀"),
    ("PLTR", "Palantir"),
    ("GS", "Goldman Sachs 高盛"),
    ("MS", "Morgan Stanley 摩根士丹利"),
    ("CAT", "Caterpillar 開拓重工"),
    ("RTX", "RTX 雷神科技"),
    ("AXP", "American Express 美國運通"),
    ("DIS", "Walt Disney 迪士尼"),
    ("AMGN", "Amgen 安進"),
    ("BKNG", "Booking Holdings"),
    ("VZ", "Verizon 威瑞森"),
    ("T", "AT&T"),
    ("PFE", "Pfizer 輝瑞"),
    ("NEE", "NextEra Energy"),
    ("LOW", "Lowe's 勞氏"),
    ("SPGI", "S&P Global 標普全球"),
    ("BLK", "BlackRock 貝萊德"),
    ("HON", "Honeywell 漢威聯合"),
    ("UNP", "Union Pacific 聯合太平洋"),
    ("UBER", "Uber 優步"),
    ("AMAT", "Applied Materials 應用材料"),
    ("LRCX", "Lam Research 科林研發"),
    ("KLAC", "KLA 科磊"),
    ("MU", "Micron 美光"),
    ("INTC", "Intel 英特爾"),
    ("SYK", "Stryker 史賽克"),
    ("COP", "ConocoPhillips 康菲石油"),
    ("ETN", "Eaton 伊頓"),
    ("LMT", "Lockheed Martin 洛克希德馬丁"),
    ("BA", "Boeing 波音"),
    ("NKE", "Nike 耐吉"),
    ("SBUX", "Starbucks 星巴克"),
    ("DE", "Deere & Co 強鹿"),
    ("SCHW", "Charles Schwab 嘉信理財"),
    ("C", "Citigroup 花旗"),
    ("PANW", "Palo Alto Networks"),
    ("CRWD", "CrowdStrike"),
    ("SNPS", "Synopsys 新思科技"),
    ("CDNS", "Cadence 益華電腦"),
    ("ANET", "Arista Networks"),
    ("ARM", "Arm Holdings"),
    ("MRVL", "Marvell 邁威爾"),
    ("APP", "AppLovin"),
    ("SPOT", "Spotify"),
    ("MELI", "MercadoLibre"),
    ("ISRG", "Intuitive Surgical"),
    ("GILD", "Gilead Sciences 吉利德"),
    ("VRTX", "Vertex 頂點製藥"),
    ("REGN", "Regeneron 再生元"),
    ("MDT", "Medtronic 美敦力"),
    ("TJX", "TJX Companies"),
    ("ELV", "Elevance Health"),
    ("CB", "Chubb 安達保險"),
    ("MMC", "Marsh McLennan"),
    ("SO", "Southern Company"),
    ("DUK", "Duke Energy"),
    ("PLD", "Prologis"),
    ("AMT", "American Tower"),
    ("EQIX", "Equinix"),
]


def fetch_us_universe() -> Tuple[List[dict], dict]:
    """回傳精選美股 ETF 與前 100 大市值龍頭清單。"""
    seen = set()
    items: List[dict] = []

    etf_count = 0
    for code, name, cat in US_CURATED_ETFS:
        if code in seen:
            continue
        seen.add(code)
        etf_count += 1
        items.append(
            {
                "code": code,
                "ticker": code,
                "name": name,
                "type": "ETF",
                "category": cat,
            }
        )

    stock_count = 0
    for code, name in US_TOP100_STOCKS:
        if code in seen:
            continue
        seen.add(code)
        stock_count += 1
        items.append(
            {
                "code": code,
                "ticker": code,
                "name": name,
                "type": "STOCK",
                "category": "美股龍頭",
            }
        )

    stats = {
        "etf_count": etf_count,
        "stock_count": stock_count,
        "total_count": len(items),
    }
    return items, stats
