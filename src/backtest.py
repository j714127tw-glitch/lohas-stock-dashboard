"""無未來函數（Rolling Window）歷史回測引擎。

支援兩種主要策略：
1. 短天期正斜率波段策略（0.5 年 / 1 年正斜率 + 位階 1 買進 -> 相對悲觀線 TL-1SD 賣出）
2. 長天期（3.5 年）金字塔分批進出策略（位階 2 建倉、位階 1 加碼，位階 5/6 分批停利，支援通道/週KD濾網）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Literal, Optional

import numpy as np
import pandas as pd

from src.indicators import (
    classify_five_line_level,
    compute_lohas_channel,
    compute_weekly_kd,
)


@dataclass
class TradeRecord:
    date: pd.Timestamp
    action: str  # "買進" / "賣出"
    reason: str
    price: float
    shares: float
    amount: float
    level: int
    cash_after: float
    equity_after: float


@dataclass
class BacktestResult:
    equity_curve: pd.DataFrame  # 含 Close, StrategyEquity, BenchmarkEquity, Level, SlopePositive
    trades: List[TradeRecord]
    initial_capital: float
    final_equity: float
    total_return_pct: float
    cagr_pct: float
    max_drawdown_pct: float
    benchmark_return_pct: float
    benchmark_cagr_pct: float
    benchmark_mdd_pct: float
    win_rate_pct: float
    total_round_trips: int
    trade_count: int


def _calc_mdd(equity_series: pd.Series) -> float:
    """計算最大回撤（%）。"""
    if equity_series.empty:
        return 0.0
    roll_max = equity_series.cummax()
    dd = (equity_series - roll_max) / roll_max * 100.0
    return float(dd.min())


def _rolling_five_line_signals(
    df_daily: pd.DataFrame,
    years: float,
    start_idx: int,
) -> pd.DataFrame:
    """
    對每個交易日（從 start_idx 開始）計算當下無未來函數的五線譜位階與斜率。
    """
    dates = df_daily.index
    closes = df_daily["Close"].to_numpy(dtype=float)
    window_days = int(round(years * 365))

    n_total = len(df_daily)
    levels = np.full(n_total, 0, dtype=int)
    slopes = np.full(n_total, np.nan, dtype=float)
    tl_arr = np.full(n_total, np.nan, dtype=float)
    m1_arr = np.full(n_total, np.nan, dtype=float)
    m2_arr = np.full(n_total, np.nan, dtype=float)
    p1_arr = np.full(n_total, np.nan, dtype=float)
    p2_arr = np.full(n_total, np.nan, dtype=float)

    left_ptr = 0
    for i in range(start_idx, n_total):
        target_start = dates[i] - pd.Timedelta(days=window_days)
        while left_ptr < i and dates[left_ptr] < target_start:
            left_ptr += 1

        win_len = i - left_ptr + 1
        if win_len < 30:
            continue

        y = closes[left_ptr : i + 1]
        x = np.arange(win_len, dtype=float)
        x_mean = (win_len - 1) * 0.5
        y_mean = float(np.mean(y))
        dx = x - x_mean
        denom = float(np.sum(dx * dx))
        if denom == 0:
            continue

        slope = float(np.sum(dx * (y - y_mean)) / denom)
        intercept = y_mean - slope * x_mean
        tl = slope * x + intercept
        sd = float(np.std(y - tl, ddof=1))

        cur_tl = float(tl[-1])
        cur_m1 = cur_tl - sd
        cur_m2 = cur_tl - 2.0 * sd
        cur_p1 = cur_tl + sd
        cur_p2 = cur_tl + 2.0 * sd
        cur_price = float(y[-1])

        levels[i] = classify_five_line_level(
            cur_price, cur_m2, cur_m1, cur_tl, cur_p1, cur_p2
        )
        slopes[i] = slope
        tl_arr[i] = cur_tl
        m1_arr[i] = cur_m1
        m2_arr[i] = cur_m2
        p1_arr[i] = cur_p1
        p2_arr[i] = cur_p2

    return pd.DataFrame(
        {
            "Close": closes,
            "Level": levels,
            "Slope": slopes,
            "TL": tl_arr,
            "TL_M1": m1_arr,
            "TL_M2": m2_arr,
            "TL_P1": p1_arr,
            "TL_P2": p2_arr,
        },
        index=dates,
    )


def run_backtest(
    df_daily: pd.DataFrame,
    strategy_mode: Literal["short_term", "pyramid_long"] = "short_term",
    staff_years: float = 1.0,
    backtest_years: float = 5.0,
    initial_capital: float = 1_000_000.0,
    use_channel_filter: bool = False,
    use_kd_filter: bool = False,
    require_positive_slope: bool = True,
    short_sell_target: Literal["TL_M1", "TL", "TL_P1"] = "TL_M1",
    tier2_alloc_pct: float = 30.0,
    tier1_alloc_pct: float = 70.0,
    pyramid_sell_mode: Literal["split_5_6", "all_5", "all_6"] = "split_5_6",
    fee_rate: float = 0.001425,
    tax_rate: float = 0.003,
) -> BacktestResult:
    """執行無未來函數的滾動視窗回測。"""
    if df_daily.empty or len(df_daily) < 120:
        raise ValueError("歷史資料不足，無法執行回測。")

    end_date = df_daily.index[-1]
    bt_start_target = end_date - pd.Timedelta(days=int(round(backtest_years * 365)))

    # 確保有足夠歷史緩衝來計算最早回測日的五線譜
    earliest_needed = bt_start_target - pd.Timedelta(days=int(round(staff_years * 365)))
    if df_daily.index[0] > earliest_needed:
        # 若資料不夠長，從可以開始算五線譜的第一天起算
        start_idx = int(np.searchsorted(df_daily.index, df_daily.index[0] + pd.Timedelta(days=int(round(staff_years * 365)))))
    else:
        start_idx = int(np.searchsorted(df_daily.index, bt_start_target))

    start_idx = max(start_idx, 30)
    if start_idx >= len(df_daily) - 10:
        raise ValueError("可用於回測的交易日不足，請縮短回測年數或五線譜計算區間。")

    sig_df = _rolling_five_line_signals(df_daily, years=staff_years, start_idx=start_idx)

    # 預先計算週線樂活通道與週 KD，並對齊至日線（僅向前填值，確保無未來函數）
    channel_res = compute_lohas_channel(df_daily)
    kd_res = compute_weekly_kd(df_daily)

    sig_df["ChannelLevel"] = channel_res.df["Level"].reindex(sig_df.index).ffill().fillna(2)
    sig_df["WeekK"] = kd_res.df["K"].reindex(sig_df.index).ffill().fillna(50.0)
    sig_df["WeekD"] = kd_res.df["D"].reindex(sig_df.index).ffill().fillna(50.0)

    bt_df = sig_df.iloc[start_idx:].copy()
    bt_df = bt_df[bt_df["Level"] > 0]
    if bt_df.empty:
        raise ValueError("回測區間無有效訊號。")

    cash = float(initial_capital)
    shares = 0.0
    avg_cost = 0.0
    bought_tier2 = False
    bought_tier1 = False
    sold_tier5 = False

    trades: List[TradeRecord] = []
    round_trip_profits: List[float] = []
    strategy_equities: List[float] = []

    first_price = float(bt_df["Close"].iloc[0])
    bench_shares = initial_capital / first_price

    for dt, row in bt_df.iterrows():
        price = float(row["Close"])
        lvl = int(row["Level"])
        slope_pos = bool(row["Slope"] > 0)
        ch_lvl = int(row["ChannelLevel"])
        wk_k = float(row["WeekK"])
        wk_d = float(row["WeekD"])

        # 濾網檢查
        channel_ok = (not use_channel_filter) or (ch_lvl >= 2)
        kd_ok = (not use_kd_filter) or (wk_k < 35.0 or wk_k > wk_d)
        slope_ok = (not require_positive_slope) or slope_pos

        if strategy_mode == "short_term":
            # 短天期（0.5Y / 1Y）：正斜率 + 位階 1 買進 -> 反彈至目標線賣出
            if shares == 0.0 and lvl == 1 and slope_ok and channel_ok and kd_ok:
                buy_shares = cash / (price * (1.0 + fee_rate))
                cost = buy_shares * price * (1.0 + fee_rate)
                if buy_shares > 0 and cost <= cash + 1e-6:
                    cash -= cost
                    shares += buy_shares
                    avg_cost = cost / shares
                    trades.append(
                        TradeRecord(
                            date=dt,
                            action="買進",
                            reason=f"正斜率位階 1 進場",
                            price=price,
                            shares=buy_shares,
                            amount=cost,
                            level=lvl,
                            cash_after=cash,
                            equity_after=cash + shares * price,
                        )
                    )
            elif shares > 0.0:
                target_price = float(row[short_sell_target])
                if price >= target_price:
                    gross = shares * price
                    net = gross * (1.0 - fee_rate - tax_rate)
                    profit = net - shares * avg_cost
                    round_trip_profits.append(profit)
                    cash += net
                    sold_shares = shares
                    shares = 0.0
                    avg_cost = 0.0
                    label_map = {"TL_M1": "相對悲觀線(-1SD)", "TL": "趨勢線(TL)", "TL_P1": "相對樂觀線(+1SD)"}
                    trades.append(
                        TradeRecord(
                            date=dt,
                            action="賣出",
                            reason=f"觸及{label_map[short_sell_target]}停利",
                            price=price,
                            shares=sold_shares,
                            amount=net,
                            level=lvl,
                            cash_after=cash,
                            equity_after=cash,
                        )
                    )

        else:
            # 長天期金字塔分批進出（3.5 年）
            # 1) 位階 2 建第一批
            if not bought_tier2 and lvl == 2 and slope_ok and channel_ok and kd_ok and cash > 1000:
                alloc_cash = min(cash, initial_capital * (tier2_alloc_pct / 100.0))
                if alloc_cash > 1000:
                    buy_shares = alloc_cash / (price * (1.0 + fee_rate))
                    cost = buy_shares * price * (1.0 + fee_rate)
                    total_cost_before = shares * avg_cost
                    cash -= cost
                    shares += buy_shares
                    avg_cost = (total_cost_before + cost) / shares
                    bought_tier2 = True
                    trades.append(
                        TradeRecord(
                            date=dt,
                            action="買進",
                            reason=f"金字塔第 1 批（位階 2，{tier2_alloc_pct:.0f}%）",
                            price=price,
                            shares=buy_shares,
                            amount=cost,
                            level=lvl,
                            cash_after=cash,
                            equity_after=cash + shares * price,
                        )
                    )

            # 2) 位階 1 加碼第二批
            if not bought_tier1 and lvl == 1 and slope_ok and channel_ok and kd_ok and cash > 1000:
                alloc_cash = min(cash, initial_capital * (tier1_alloc_pct / 100.0))
                if alloc_cash > 1000:
                    buy_shares = alloc_cash / (price * (1.0 + fee_rate))
                    cost = buy_shares * price * (1.0 + fee_rate)
                    total_cost_before = shares * avg_cost
                    cash -= cost
                    shares += buy_shares
                    avg_cost = (total_cost_before + cost) / shares
                    bought_tier1 = True
                    trades.append(
                        TradeRecord(
                            date=dt,
                            action="買進",
                            reason=f"金字塔第 2 批加碼（位階 1，{tier1_alloc_pct:.0f}%）",
                            price=price,
                            shares=buy_shares,
                            amount=cost,
                            level=lvl,
                            cash_after=cash,
                            equity_after=cash + shares * price,
                        )
                    )

            # 3) 停利出場
            if shares > 0.0:
                if pyramid_sell_mode == "all_5" and lvl >= 5:
                    gross = shares * price
                    net = gross * (1.0 - fee_rate - tax_rate)
                    round_trip_profits.append(net - shares * avg_cost)
                    cash += net
                    sold_shares = shares
                    shares = 0.0
                    avg_cost = 0.0
                    bought_tier2 = bought_tier1 = sold_tier5 = False
                    trades.append(
                        TradeRecord(
                            date=dt,
                            action="賣出",
                            reason="觸及位階 5（+1SD）全數停利",
                            price=price,
                            shares=sold_shares,
                            amount=net,
                            level=lvl,
                            cash_after=cash,
                            equity_after=cash,
                        )
                    )
                elif pyramid_sell_mode == "all_6" and lvl >= 6:
                    gross = shares * price
                    net = gross * (1.0 - fee_rate - tax_rate)
                    round_trip_profits.append(net - shares * avg_cost)
                    cash += net
                    sold_shares = shares
                    shares = 0.0
                    avg_cost = 0.0
                    bought_tier2 = bought_tier1 = sold_tier5 = False
                    trades.append(
                        TradeRecord(
                            date=dt,
                            action="賣出",
                            reason="觸及位階 6（+2SD）全數停利",
                            price=price,
                            shares=sold_shares,
                            amount=net,
                            level=lvl,
                            cash_after=cash,
                            equity_after=cash,
                        )
                    )
                elif pyramid_sell_mode == "split_5_6":
                    if lvl == 5 and not sold_tier5:
                        sell_shares = shares * 0.5
                        gross = sell_shares * price
                        net = gross * (1.0 - fee_rate - tax_rate)
                        round_trip_profits.append(net - sell_shares * avg_cost)
                        cash += net
                        shares -= sell_shares
                        sold_tier5 = True
                        trades.append(
                            TradeRecord(
                                date=dt,
                                action="賣出",
                                reason="觸及位階 5（+1SD）分批賣出 50%",
                                price=price,
                                shares=sell_shares,
                                amount=net,
                                level=lvl,
                                cash_after=cash,
                                equity_after=cash + shares * price,
                            )
                        )
                    elif lvl >= 6:
                        gross = shares * price
                        net = gross * (1.0 - fee_rate - tax_rate)
                        round_trip_profits.append(net - shares * avg_cost)
                        cash += net
                        sold_shares = shares
                        shares = 0.0
                        avg_cost = 0.0
                        bought_tier2 = bought_tier1 = sold_tier5 = False
                        trades.append(
                            TradeRecord(
                                date=dt,
                                action="賣出",
                                reason="觸及位階 6（+2SD）全數出清",
                                price=price,
                                shares=sold_shares,
                                amount=net,
                                level=lvl,
                                cash_after=cash,
                                equity_after=cash,
                            )
                        )

        strategy_equities.append(cash + shares * price)

    bt_df["StrategyEquity"] = strategy_equities
    bt_df["BenchmarkEquity"] = bt_df["Close"] * bench_shares

    actual_years = max((bt_df.index[-1] - bt_df.index[0]).days / 365.25, 0.01)
    final_eq = float(bt_df["StrategyEquity"].iloc[-1])
    bench_final_eq = float(bt_df["BenchmarkEquity"].iloc[-1])

    total_ret = (final_eq / initial_capital - 1.0) * 100.0
    cagr = ((final_eq / initial_capital) ** (1.0 / actual_years) - 1.0) * 100.0
    mdd = _calc_mdd(bt_df["StrategyEquity"])

    bench_ret = (bench_final_eq / initial_capital - 1.0) * 100.0
    bench_cagr = ((bench_final_eq / initial_capital) ** (1.0 / actual_years) - 1.0) * 100.0
    bench_mdd = _calc_mdd(bt_df["BenchmarkEquity"])

    wins = sum(1 for p in round_trip_profits if p > 0)
    total_rt = len(round_trip_profits)
    win_rate = (wins / total_rt * 100.0) if total_rt > 0 else 0.0

    return BacktestResult(
        equity_curve=bt_df,
        trades=trades,
        initial_capital=initial_capital,
        final_equity=final_eq,
        total_return_pct=total_ret,
        cagr_pct=cagr,
        max_drawdown_pct=mdd,
        benchmark_return_pct=bench_ret,
        benchmark_cagr_pct=bench_cagr,
        benchmark_mdd_pct=bench_mdd,
        win_rate_pct=win_rate,
        total_round_trips=total_rt,
        trade_count=len(trades),
    )
