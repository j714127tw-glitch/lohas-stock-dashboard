"""快速驗證資料擷取、指標計算（對照 0050）與回測引擎。"""

from src.data_fetcher import fetch_stock_history
from src.indicators import evaluate_resonance
from src.backtest import run_backtest


def main() -> None:
    df, ticker, name = fetch_stock_history("0050", period="10y")
    last_c = df["Close"].iloc[-1]
    print(f"Ticker: {ticker} {name}, rows: {len(df)}, last: {df.index[-1].date()}, close={last_c:.2f}")

    res = evaluate_resonance(df)
    s35 = res.staff_35y
    print(
        f"3.5Y: {s35.start_date.date()} ~ {s35.end_date.date()} ({s35.trading_days}d), "
        f"R2={s35.r_squared:.3f}, CV={s35.cv_pct:.2f}%, level={s35.level}"
    )
    print(
        f"  +2SD={s35.latest_p2:.2f}, +1SD={s35.latest_p1:.2f}, TL={s35.latest_tl:.2f}, "
        f"-1SD={s35.latest_m1:.2f}, -2SD={s35.latest_m2:.2f}"
    )
    ch = res.channel
    print(f"Channel: UB={ch.latest_ub:.2f}, MA20={ch.latest_ma20:.2f}, LB={ch.latest_lb:.2f}, level={ch.level}")
    kd = res.weekly_kd
    print(f"Weekly KD: K={kd.latest_k:.1f}, D={kd.latest_d:.1f}, tags={kd.status_tags}")
    print(f"Resonance: {res.is_resonant}, score={res.resonance_score}")

    bt1 = run_backtest(df, strategy_mode="short_term", staff_years=1.0, backtest_years=5.0)
    print(
        f"BT short_term 1Y: ret={bt1.total_return_pct:.2f}%, bench={bt1.benchmark_return_pct:.2f}%, "
        f"trades={bt1.trade_count}, mdd={bt1.max_drawdown_pct:.2f}%"
    )
    bt2 = run_backtest(df, strategy_mode="pyramid_long", staff_years=3.5, backtest_years=5.0)
    print(
        f"BT pyramid_long 3.5Y: ret={bt2.total_return_pct:.2f}%, bench={bt2.benchmark_return_pct:.2f}%, "
        f"trades={bt2.trade_count}, mdd={bt2.max_drawdown_pct:.2f}%"
    )


if __name__ == "__main__":
    main()
