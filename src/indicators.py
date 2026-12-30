"""樂活五線譜、樂活通道（4位階）、週KD 與多週期共振核心計算引擎。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


STAFF_LEVEL_LABELS: Dict[int, str] = {
    1: "位階 1（悲觀線以下）",
    2: "位階 2（悲觀 ～ 相對悲觀）",
    3: "位階 3（相對悲觀 ～ 趨勢）",
    4: "位階 4（趨勢 ～ 相對樂觀）",
    5: "位階 5（相對樂觀 ～ 樂觀）",
    6: "位階 6（樂觀線以上）",
}

CHANNEL_LEVEL_LABELS: Dict[int, str] = {
    1: "位階 1（通道下緣以下）",
    2: "位階 2（通道內・均線之下）",
    3: "位階 3（通道內・均線之上）",
    4: "位階 4（通道上緣以上）",
}


@dataclass
class FiveLineResult:
    years: float
    actual_years: float
    start_date: pd.Timestamp
    end_date: pd.Timestamp
    trading_days: int
    df: pd.DataFrame  # 含 Close, TL, TL_P1, TL_P2, TL_M1, TL_M2
    latest_close: float
    latest_tl: float
    latest_p1: float
    latest_p2: float
    latest_m1: float
    latest_m2: float
    slope: float  # 每日斜率
    annual_slope_pct: float  # 年化斜率 (%)
    r_squared: float
    cv_pct: float
    sd: float
    level: int  # 1 ~ 6
    level_label: str
    is_positive_slope: bool


def classify_five_line_level(
    price: float,
    m2: float,
    m1: float,
    tl: float,
    p1: float,
    p2: float,
) -> int:
    """根據目前價格判斷樂活五線譜位階（1~6，由低到高）。"""
    if price <= m2:
        return 1
    if price <= m1:
        return 2
    if price <= tl:
        return 3
    if price <= p1:
        return 4
    if price <= p2:
        return 5
    return 6


def compute_five_line(
    df_daily: pd.DataFrame,
    years: float = 3.5,
    end_date: Optional[pd.Timestamp] = None,
) -> FiveLineResult:
    """
    計算指定區間（年）的樂活五線譜。

    Args:
        df_daily: 日線 DataFrame（需有 Close 欄位與 DatetimeIndex）
        years: 計算區間年數（例如 0.5, 1, 3.5, 5）
        end_date: 基準截止日（預設為資料最後一天）
    """
    if df_daily.empty:
        raise ValueError("日線資料為空，無法計算五線譜。")

    if end_date is None:
        end_date = df_daily.index[-1]

    window_days = int(round(years * 365))
    target_start = end_date - pd.Timedelta(days=window_days)

    sub = df_daily.loc[(df_daily.index >= target_start) & (df_daily.index <= end_date)].copy()
    if len(sub) < 20:
        raise ValueError(f"區間資料不足（僅 {len(sub)} 個交易日），無法計算五線譜。")

    y = sub["Close"].to_numpy(dtype=float)
    n = len(y)
    x = np.arange(n, dtype=float)

    # 線性迴歸: y = slope * x + intercept
    slope, intercept = np.polyfit(x, y, 1)
    tl = slope * x + intercept

    residuals = y - tl
    sd = float(np.std(residuals, ddof=1)) if n > 1 else 0.0

    ss_res = float(np.sum(residuals ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

    mean_y = float(np.mean(y))
    cv_pct = (sd / mean_y * 100.0) if mean_y > 0 else 0.0

    # 年化斜率百分比（以 252 個交易日估算）
    annual_slope_pct = (slope * 252.0 / mean_y * 100.0) if mean_y > 0 else 0.0

    out_df = pd.DataFrame(
        {
            "Close": y,
            "TL": tl,
            "TL_P1": tl + sd,
            "TL_P2": tl + 2.0 * sd,
            "TL_M1": tl - sd,
            "TL_M2": tl - 2.0 * sd,
        },
        index=sub.index,
    )

    latest_close = float(y[-1])
    latest_tl = float(tl[-1])
    latest_p1 = float(tl[-1] + sd)
    latest_p2 = float(tl[-1] + 2.0 * sd)
    latest_m1 = float(tl[-1] - sd)
    latest_m2 = float(tl[-1] - 2.0 * sd)

    level = classify_five_line_level(
        latest_close, latest_m2, latest_m1, latest_tl, latest_p1, latest_p2
    )

    actual_years = max((sub.index[-1] - sub.index[0]).days / 365.25, 0.01)

    return FiveLineResult(
        years=years,
        actual_years=round(actual_years, 2),
        start_date=sub.index[0],
        end_date=sub.index[-1],
        trading_days=n,
        df=out_df,
        latest_close=latest_close,
        latest_tl=latest_tl,
        latest_p1=latest_p1,
        latest_p2=latest_p2,
        latest_m1=latest_m1,
        latest_m2=latest_m2,
        slope=float(slope),
        annual_slope_pct=float(annual_slope_pct),
        r_squared=float(r_squared),
        cv_pct=float(cv_pct),
        sd=sd,
        level=level,
        level_label=STAFF_LEVEL_LABELS[level],
        is_positive_slope=bool(slope > 0),
    )


def resample_to_weekly(df_daily: pd.DataFrame) -> pd.DataFrame:
    """將日線還原 OHLC 彙整為週線（以每週最後一個交易日為日期索引）。"""
    df = df_daily.copy()
    df["TradeDate"] = df.index
    weekly = df.resample("W-FRI").agg(
        {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
            "TradeDate": "last",
        }
    )
    weekly = weekly.dropna(subset=["Close", "TradeDate"])
    weekly.index = pd.DatetimeIndex(weekly["TradeDate"])
    weekly = weekly.drop(columns=["TradeDate"])
    return weekly


@dataclass
class ChannelResult:
    df: pd.DataFrame  # 含 Close, MA20, UB, LB, Level
    latest_close: float
    latest_ma20: float
    latest_ub: float
    latest_lb: float
    dist_ub_pct: float  # 收盤距離上緣 (%)
    dist_lb_pct: float  # 收盤距離下緣 (%)
    level: int  # 1 ~ 4
    prev_level: int  # 上週位階
    latest_week_date: pd.Timestamp
    last_below_lb_weeks_ago: Optional[int]  # 上次跌破下緣（位階 1）是幾週前
    last_below_lb_date: Optional[pd.Timestamp]
    last_above_ub_weeks_ago: Optional[int]  # 上次突破上緣（位階 4）是幾週前
    last_above_ub_date: Optional[pd.Timestamp]
    total_weeks: int
    level_label: str
    just_reclaimed_lb: bool  # 是否剛從下緣外站回通道內


def classify_channel_level(price: float, lb: float, ma20: float, ub: float) -> int:
    """根據目前價格判斷樂活通道位階（1~4，由低到高）。"""
    if price < lb:
        return 1
    if price < ma20:
        return 2
    if price <= ub:
        return 3
    return 4


def compute_lohas_channel(df_daily: pd.DataFrame, ma_weeks: int = 20) -> ChannelResult:
    """
    計算週線樂活通道（3條線、4個位階）。

    公式（依使用者規格）：
      - 中線 (MA20)：近 20 週收盤均線
      - 當週振幅比例：(週高 - 週低) / 週收
      - 上緣 (UB)：近 20 週「週高 * (1 + 2 * 當週振幅比例)」的平均
      - 下緣 (LB)：近 20 週「週低 * (1 - 2 * 當週振幅比例)」的平均
    """
    weekly = resample_to_weekly(df_daily)
    if len(weekly) < ma_weeks:
        raise ValueError(f"週線資料不足 {ma_weeks} 週，無法計算樂活通道。")

    amp_ratio = (weekly["High"] - weekly["Low"]) / weekly["Close"].replace(0, np.nan)
    raw_ub = weekly["High"] * (1.0 + 2.0 * amp_ratio)
    raw_lb = weekly["Low"] * (1.0 - 2.0 * amp_ratio)

    out = pd.DataFrame(index=weekly.index)
    out["Close"] = weekly["Close"]
    out["MA20"] = weekly["Close"].rolling(ma_weeks).mean()
    out["UB"] = raw_ub.rolling(ma_weeks).mean()
    out["LB"] = raw_lb.rolling(ma_weeks).mean()
    out = out.dropna()

    levels = [
        classify_channel_level(c, lb, ma, ub)
        for c, lb, ma, ub in zip(out["Close"], out["LB"], out["MA20"], out["UB"])
    ]
    out["Level"] = levels

    latest = out.iloc[-1]
    prev_level = int(out.iloc[-2]["Level"]) if len(out) >= 2 else int(latest["Level"])
    curr_level = int(latest["Level"])

    dist_ub_pct = ((latest["Close"] - latest["UB"]) / latest["UB"] * 100.0)
    dist_lb_pct = ((latest["Close"] - latest["LB"]) / latest["LB"] * 100.0)

    # 計算上次週收盤跌破下緣（Level == 1）與突破上緣（Level == 4）距今幾週
    total_weeks = len(out)
    last_below_weeks: Optional[int] = None
    last_below_dt: Optional[pd.Timestamp] = None
    last_above_weeks: Optional[int] = None
    last_above_dt: Optional[pd.Timestamp] = None

    lvl_series = out["Level"].to_numpy()
    idx_series = out.index
    for offset in range(total_weeks):
        pos = total_weeks - 1 - offset
        lv = int(lvl_series[pos])
        if last_below_weeks is None and lv == 1:
            last_below_weeks = offset
            last_below_dt = idx_series[pos]
        if last_above_weeks is None and lv == 4:
            last_above_weeks = offset
            last_above_dt = idx_series[pos]
        if last_below_weeks is not None and last_above_weeks is not None:
            break

    return ChannelResult(
        df=out,
        latest_close=float(latest["Close"]),
        latest_ma20=float(latest["MA20"]),
        latest_ub=float(latest["UB"]),
        latest_lb=float(latest["LB"]),
        dist_ub_pct=float(dist_ub_pct),
        dist_lb_pct=float(dist_lb_pct),
        level=curr_level,
        prev_level=prev_level,
        latest_week_date=out.index[-1],
        last_below_lb_weeks_ago=last_below_weeks,
        last_below_lb_date=last_below_dt,
        last_above_ub_weeks_ago=last_above_weeks,
        last_above_ub_date=last_above_dt,
        total_weeks=total_weeks,
        level_label=CHANNEL_LEVEL_LABELS[curr_level],
        just_reclaimed_lb=bool(prev_level == 1 and curr_level >= 2),
    )


@dataclass
class WeeklyKDResult:
    df: pd.DataFrame  # 含 K, D, RSV
    latest_k: float
    latest_d: float
    prev_k: float
    prev_d: float
    status_tags: List[str]
    is_golden_cross: bool
    is_death_cross: bool
    is_oversold: bool  # < 20
    is_overbought: bool  # > 80


def compute_weekly_kd(df_daily: pd.DataFrame, period: int = 9) -> WeeklyKDResult:
    """
    計算週 KD（9 週 RSV，K、D 各以 1/3 平滑）。
    """
    weekly = resample_to_weekly(df_daily)
    if len(weekly) < period + 2:
        raise ValueError(f"週線資料不足 {period + 2} 週，無法計算週 KD。")

    low_n = weekly["Low"].rolling(period).min()
    high_n = weekly["High"].rolling(period).max()
    denom = (high_n - low_n).replace(0, np.nan)
    rsv = ((weekly["Close"] - low_n) / denom * 100.0).fillna(50.0)

    k_vals = np.full(len(weekly), np.nan)
    d_vals = np.full(len(weekly), np.nan)

    k = 50.0
    d = 50.0
    for i in range(period - 1, len(weekly)):
        r = float(rsv.iloc[i])
        k = (2.0 / 3.0) * k + (1.0 / 3.0) * r
        d = (2.0 / 3.0) * d + (1.0 / 3.0) * k
        k_vals[i] = k
        d_vals[i] = d

    out = pd.DataFrame(
        {
            "Close": weekly["Close"],
            "RSV": rsv,
            "K": k_vals,
            "D": d_vals,
        },
        index=weekly.index,
    ).dropna()

    curr_k = float(out["K"].iloc[-1])
    curr_d = float(out["D"].iloc[-1])
    prev_k = float(out["K"].iloc[-2])
    prev_d = float(out["D"].iloc[-2])

    is_golden_cross = bool(prev_k <= prev_d and curr_k > curr_d)
    is_death_cross = bool(prev_k >= prev_d and curr_k < curr_d)
    is_oversold = bool(curr_k < 20.0)
    is_overbought = bool(curr_k > 80.0)

    tags: List[str] = []
    if is_golden_cross:
        tags.append("黃金交叉 ↑")
    elif is_death_cross:
        tags.append("死亡交叉 ↓")
    elif curr_k > curr_d:
        tags.append("K > D 偏多")
    else:
        tags.append("K < D 偏空")

    if is_oversold:
        tags.append("低檔偏冷 (<20)")
    elif is_overbought:
        tags.append("高檔偏熱 (>80)")

    return WeeklyKDResult(
        df=out,
        latest_k=curr_k,
        latest_d=curr_d,
        prev_k=prev_k,
        prev_d=prev_d,
        status_tags=tags,
        is_golden_cross=is_golden_cross,
        is_death_cross=is_death_cross,
        is_oversold=is_oversold,
        is_overbought=is_overbought,
    )


@dataclass
class OBVResult:
    df: pd.DataFrame  # 含 OBV, OBV_MA5, OBV_MA20（單位：張）
    latest_obv: float
    latest_ma5: float
    latest_ma20: float
    above_ma20: bool


def compute_obv(df_daily: pd.DataFrame, ma_short: int = 5, ma_long: int = 20) -> OBVResult:
    """
    計算日線 OBV（能量潮指標，換算為「張」= 股數 / 1000）與 5 日、20 日均線。
    """
    if df_daily.empty or len(df_daily) < ma_long:
        raise ValueError("日線資料不足，無法計算 OBV。")

    close = df_daily["Close"].to_numpy(dtype=float)
    vol_lots = df_daily["Volume"].to_numpy(dtype=float) / 1000.0  # 換算為張

    direction = np.zeros(len(close), dtype=float)
    diff = np.diff(close, prepend=close[0])
    direction[diff > 0] = 1.0
    direction[diff < 0] = -1.0

    obv_vals = np.cumsum(direction * vol_lots)
    out = pd.DataFrame(index=df_daily.index)
    out["OBV"] = obv_vals
    out["OBV_MA5"] = out["OBV"].rolling(ma_short).mean()
    out["OBV_MA20"] = out["OBV"].rolling(ma_long).mean()

    latest_obv = float(out["OBV"].iloc[-1])
    latest_ma5 = float(out["OBV_MA5"].iloc[-1]) if not pd.isna(out["OBV_MA5"].iloc[-1]) else latest_obv
    latest_ma20 = float(out["OBV_MA20"].iloc[-1]) if not pd.isna(out["OBV_MA20"].iloc[-1]) else latest_obv

    return OBVResult(
        df=out,
        latest_obv=latest_obv,
        latest_ma5=latest_ma5,
        latest_ma20=latest_ma20,
        above_ma20=bool(latest_obv >= latest_ma20),
    )


@dataclass
class MTMResult:
    df: pd.DataFrame  # 含 MTM40, MTM60
    latest_mtm40: float
    latest_mtm60: float
    above_zero: bool


def compute_mtm(df_daily: pd.DataFrame, period1: int = 40, period2: int = 60) -> MTMResult:
    """
    計算日線雙週期 MTM（動量指標）：MTM40 與 MTM60。
    """
    if df_daily.empty or len(df_daily) < period2 + 2:
        raise ValueError("日線資料不足，無法計算 MTM。")

    out = pd.DataFrame(index=df_daily.index)
    out["MTM40"] = df_daily["Close"] - df_daily["Close"].shift(period1)
    out["MTM60"] = df_daily["Close"] - df_daily["Close"].shift(period2)

    latest_mtm40 = float(out["MTM40"].iloc[-1]) if not pd.isna(out["MTM40"].iloc[-1]) else 0.0
    latest_mtm60 = float(out["MTM60"].iloc[-1]) if not pd.isna(out["MTM60"].iloc[-1]) else 0.0

    return MTMResult(
        df=out,
        latest_mtm40=latest_mtm40,
        latest_mtm60=latest_mtm60,
        above_zero=bool(latest_mtm40 > 0),
    )


@dataclass
class BIASResult:
    df: pd.DataFrame  # 含 BIAS5, BIAS50 (%)
    latest_bias5: float
    latest_bias50: float


def compute_bias(df_daily: pd.DataFrame, short_period: int = 5, long_period: int = 50) -> BIASResult:
    """
    計算日線乖離率 BIAS（%）：(Close - MA_N) / MA_N * 100，預設 5 日與 50 日。
    """
    if df_daily.empty or len(df_daily) < long_period:
        raise ValueError("日線資料不足，無法計算乖離率。")

    close = df_daily["Close"].astype(float)
    ma_s = close.rolling(short_period).mean()
    ma_l = close.rolling(long_period).mean()

    out = pd.DataFrame(index=df_daily.index)
    out["BIAS5"] = ((close - ma_s) / ma_s.replace(0, np.nan)) * 100.0
    out["BIAS50"] = ((close - ma_l) / ma_l.replace(0, np.nan)) * 100.0

    b5 = float(out["BIAS5"].iloc[-1]) if not pd.isna(out["BIAS5"].iloc[-1]) else 0.0
    b50 = float(out["BIAS50"].iloc[-1]) if not pd.isna(out["BIAS50"].iloc[-1]) else 0.0

    return BIASResult(
        df=out,
        latest_bias5=b5,
        latest_bias50=b50,
    )


@dataclass
class ResonanceSummary:
    staff_05y: Optional[FiveLineResult]
    staff_1y: Optional[FiveLineResult]
    staff_35y: FiveLineResult
    channel: ChannelResult
    weekly_kd: WeeklyKDResult
    short_positive: bool
    long_positive: bool
    in_buy_zone: bool  # 3.5Y 在位階 1 或 2
    is_resonant: bool  # 短中長期皆正斜率 且 3.5Y 在位階 1 or 2
    resonance_tier: str  # "S" (全週期正斜率+通道2), "A" (3.5Y正+位階1~2+通道2+週K<25), ""
    resonance_score: int  # 綜合評分 (0~5)
    reasons: List[str]


def evaluate_resonance(df_daily: pd.DataFrame) -> ResonanceSummary:
    """評估多週期（0.5Y / 1Y / 3.5Y）五線譜、樂活通道與週 KD 共振狀態。"""
    staff_35y = compute_five_line(df_daily, years=3.5)
    try:
        staff_1y: Optional[FiveLineResult] = compute_five_line(df_daily, years=1.0)
    except ValueError:
        staff_1y = None
    try:
        staff_05y: Optional[FiveLineResult] = compute_five_line(df_daily, years=0.5)
    except ValueError:
        staff_05y = None

    channel = compute_lohas_channel(df_daily)
    weekly_kd = compute_weekly_kd(df_daily)

    all_short_positive = bool(
        (staff_05y is not None and staff_05y.is_positive_slope)
        and (staff_1y is not None and staff_1y.is_positive_slope)
    )
    short_positive = bool(
        (staff_05y is not None and staff_05y.is_positive_slope)
        or (staff_1y is not None and staff_1y.is_positive_slope)
    )
    long_positive = staff_35y.is_positive_slope
    in_buy_zone = staff_35y.level in (1, 2)

    is_resonant = bool(short_positive and long_positive and in_buy_zone)

    resonance_tier = ""
    if long_positive and in_buy_zone and channel.level == 2:
        if all_short_positive:
            resonance_tier = "S"
        elif weekly_kd.latest_k < 25.0:
            resonance_tier = "A"

    reasons: List[str] = []
    score = 0
    if long_positive:
        score += 1
        reasons.append("✅ 3.5 年長期五線譜呈正斜率")
    else:
        reasons.append("❌ 3.5 年長期五線譜為負斜率")

    if short_positive:
        score += 1
        reasons.append("✅ 短中期（0.5 年或 1 年）五線譜呈正斜率")
    else:
        reasons.append("❌ 短中期（0.5 年與 1 年）皆為負斜率")

    if in_buy_zone:
        score += 1
        reasons.append(f"✅ 3.5 年股價位於低位階（{staff_35y.level_label}）")
    else:
        reasons.append(f"ℹ️ 3.5 年目前位於 {staff_35y.level_label}")

    if channel.level == 2 or channel.just_reclaimed_lb:
        score += 1
        reasons.append("✅ 樂活通道位於下緣之上偏低區（通道位階 2）")
    elif channel.level == 1:
        reasons.append("⚠️ 股價跌破樂活通道下緣（位階 1），留意黑天鵝風險，建議等站回下緣")

    if weekly_kd.is_oversold or weekly_kd.is_golden_cross:
        score += 1
        reasons.append(f"✅ 週 KD 偏低或黃金交叉（K={weekly_kd.latest_k:.1f}, D={weekly_kd.latest_d:.1f}）")

    return ResonanceSummary(
        staff_05y=staff_05y,
        staff_1y=staff_1y,
        staff_35y=staff_35y,
        channel=channel,
        weekly_kd=weekly_kd,
        short_positive=short_positive,
        long_positive=long_positive,
        in_buy_zone=in_buy_zone,
        is_resonant=is_resonant,
        resonance_tier=resonance_tier,
        resonance_score=score,
        reasons=reasons,
    )


def compute_best_signal_streak(
    df_daily: pd.DataFrame,
    max_lookback_days: int = 60,
) -> Tuple[bool, int, List[str]]:
    """
    計算「A 級嚴選最佳訊號（3.5年）」是否成立，以及截至最新交易日已連續成立幾天。

    A 級嚴選條件：
      1. 3.5 年五線譜呈正斜率
      2. 3.5 年五線譜解釋力 R² >= 0.70
      3. 3.5 年五線譜位階在 1 或 2
      4. 樂活通道位階為 2（通道內・均線之下）
      5. 週 K < 25
    """
    if df_daily.empty or len(df_daily) < 150:
        return False, 0, ["歷史資料不足"]

    ch_res = compute_lohas_channel(df_daily)
    kd_res = compute_weekly_kd(df_daily)

    ch_daily = ch_res.df["Level"].reindex(df_daily.index).ffill()
    kd_daily = kd_res.df["K"].reindex(df_daily.index).ffill()

    n = len(df_daily)

    def _check_day(idx: int) -> Tuple[bool, List[str]]:
        sub_df = df_daily.iloc[: idx + 1]
        try:
            s35 = compute_five_line(sub_df, years=3.5)
        except ValueError:
            return False, ["3.5年資料不足"]

        ch_lv = int(ch_daily.iloc[idx]) if not pd.isna(ch_daily.iloc[idx]) else 0
        wk_k = float(kd_daily.iloc[idx]) if not pd.isna(kd_daily.iloc[idx]) else 50.0

        missing: List[str] = []
        if not s35.is_positive_slope:
            missing.append("3.5Y 非正斜率")
        if s35.r_squared < 0.70:
            missing.append(f"R² ({s35.r_squared:.2f}) < 0.70")
        if s35.level not in (1, 2):
            missing.append(f"五線譜位階 {s35.level} (需 1~2)")
        if ch_lv != 2:
            missing.append(f"通道位階 {ch_lv} (需 2)")
        if wk_k >= 25.0:
            missing.append(f"週K {wk_k:.1f} ≥ 25")

        return len(missing) == 0, missing

    is_today_ok, today_missing = _check_day(n - 1)
    if not is_today_ok:
        return False, 0, today_missing

    streak = 1
    limit = max(0, n - max_lookback_days)
    for idx in range(n - 2, limit - 1, -1):
        ok, _ = _check_day(idx)
        if ok:
            streak += 1
        else:
            break

    return True, streak, []


def detect_ma_crossovers(
    rows: List[dict],
    x_key: str,
    fast_key: str,
    slow_key: str,
) -> dict:
    """偵測快線相對慢線的黃金交叉（突破）與死亡交叉（跌破）事件。"""
    valid: List[Tuple[int, object, float, float]] = []
    for idx, r in enumerate(rows):
        fv = r.get(fast_key)
        sv = r.get(slow_key)
        if fv is None or sv is None:
            continue
        if pd.isna(fv) or pd.isna(sv):
            continue
        valid.append((len(valid), r.get(x_key), float(fv), float(sv)))

    breakouts: List[dict] = []
    breakdowns: List[dict] = []
    all_events: List[dict] = []

    for i in range(1, len(valid)):
        _, _, prev_f, prev_s = valid[i - 1]
        cur_pos, cur_x, cur_f, cur_s = valid[i]
        if prev_f <= prev_s and cur_f > cur_s:
            ev = {
                "type": "breakout",
                "x": cur_x,
                "fast": round(cur_f, 3),
                "slow": round(cur_s, 3),
                "idx": cur_pos,
            }
            breakouts.append(ev)
            all_events.append(ev)
        elif prev_f >= prev_s and cur_f < cur_s:
            ev = {
                "type": "breakdown",
                "x": cur_x,
                "fast": round(cur_f, 3),
                "slow": round(cur_s, 3),
                "idx": cur_pos,
            }
            breakdowns.append(ev)
            all_events.append(ev)

    latest_event = None
    if all_events and valid:
        last_ev = all_events[-1]
        last_pos = valid[-1][0]
        latest_event = {
            "type": last_ev["type"],
            "x": last_ev["x"],
            "fast": last_ev["fast"],
            "slow": last_ev["slow"],
            "periods_ago": last_pos - last_ev["idx"],
        }

    current_state = "unknown"
    if valid:
        _, _, last_f, last_s = valid[-1]
        current_state = "above" if last_f >= last_s else "below"

    return {
        "breakouts": breakouts,
        "breakdowns": breakdowns,
        "latest_event": latest_event,
        "current_state": current_state,
    }


def compute_weekly_ma60_cross(df_daily: pd.DataFrame) -> dict:
    """由日線計算週線收盤價相對 60 週均線的位置與近期突破／跌破狀態（0 額外 API 消耗）。"""
    empty = {
        "ma60w_price": None,
        "ma60w_above": None,
        "ma60w_cross": "",
        "ma60w_cross_date": "",
        "ma60w_cross_weeks_ago": None,
        "ma60w_last_cross_type": "",
        "ma60w_cross_tag": "-",
    }
    if df_daily is None or df_daily.empty:
        return empty

    price_col = "RawClose" if "RawClose" in df_daily.columns else "Close"
    if price_col not in df_daily.columns:
        return empty

    weekly_close = df_daily[price_col].dropna().resample("W-FRI").last().dropna()
    if len(weekly_close) < 61:
        return empty

    ma60w = weekly_close.rolling(60).mean()
    valid_ma = ma60w.dropna()
    if len(valid_ma) < 2:
        return empty

    rows = [
        {
            "date": dt.strftime("%Y-%m-%d"),
            "close": float(weekly_close.loc[dt]),
            "ma60w": float(ma60w.loc[dt]) if not pd.isna(ma60w.loc[dt]) else None,
        }
        for dt in weekly_close.index
    ]
    cross = detect_ma_crossovers(rows, "date", "close", "ma60w")
    ma60w_price = round(float(valid_ma.iloc[-1]), 2)
    above = bool(cross["current_state"] == "above") if cross["current_state"] != "unknown" else None

    latest = cross["latest_event"]
    ma60w_cross = ""
    cross_date = ""
    weeks_ago: Optional[int] = None
    last_type = ""
    tag = "線上" if above is True else ("線下" if above is False else "-")

    if latest is not None:
        last_type = latest["type"]
        cross_date = str(latest["x"])
        weeks_ago = int(latest["periods_ago"])
        if weeks_ago in (0, 1):
            ma60w_cross = last_type
            if weeks_ago == 0 and last_type == "breakout":
                tag = "🔺本週突破60W"
            elif weeks_ago == 0 and last_type == "breakdown":
                tag = "🔻本週跌破60W"
            elif weeks_ago == 1 and last_type == "breakout":
                tag = "🔺近2週突破60W"
            elif weeks_ago == 1 and last_type == "breakdown":
                tag = "🔻近2週跌破60W"

    return {
        "ma60w_price": ma60w_price,
        "ma60w_above": above,
        "ma60w_cross": ma60w_cross,
        "ma60w_cross_date": cross_date,
        "ma60w_cross_weeks_ago": weeks_ago,
        "ma60w_last_cross_type": last_type,
        "ma60w_cross_tag": tag,
    }
