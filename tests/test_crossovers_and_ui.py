from __future__ import annotations

import pandas as pd

from src.health.charts import monthly_revenue_chart, weekly_ma60_chart
from src.indicators import compute_weekly_ma60_cross, detect_ma_crossovers
from src.notifier import build_telegram_messages


def test_detect_ma_crossovers_basic():
    rows = [
        {"d": "2026-01", "f": 9.0, "s": 10.0},
        {"d": "2026-02", "f": 10.0, "s": 10.0},
        {"d": "2026-03", "f": 11.0, "s": 10.0},  # breakout
        {"d": "2026-04", "f": 12.0, "s": 10.5},
        {"d": "2026-05", "f": 10.0, "s": 10.8},  # breakdown
        {"d": "2026-06", "f": 9.5, "s": 10.7},
    ]
    res = detect_ma_crossovers(rows, "d", "f", "s")
    assert len(res["breakouts"]) == 1
    assert res["breakouts"][0]["x"] == "2026-03"
    assert len(res["breakdowns"]) == 1
    assert res["breakdowns"][0]["x"] == "2026-05"
    assert res["latest_event"] == {
        "type": "breakdown",
        "x": "2026-05",
        "fast": 10.0,
        "slow": 10.8,
        "periods_ago": 1,
    }
    assert res["current_state"] == "below"


def test_compute_weekly_ma60_cross_breakout_and_breakdown():
    # 建立 65 週資料（前 64 週穩定在 100，第 65 週突破或跌破）
    wk_dates = pd.date_range("2025-01-03", periods=65, freq="W-FRI")

    # 突破情境：先壓在 95，最後一週拉升至 120
    vals_up = [100.0] * 55 + [95.0] * 9 + [120.0]
    df_up = pd.DataFrame({"Close": vals_up}, index=wk_dates)
    r_up = compute_weekly_ma60_cross(df_up)
    assert r_up["ma60w_cross"] == "breakout"
    assert r_up["ma60w_cross_weeks_ago"] == 0
    assert r_up["ma60w_cross_tag"] == "🔺本週突破60W"
    assert r_up["ma60w_above"] is True

    # 跌破情境：先撐在 105，最後一週跌至 80
    vals_dn = [100.0] * 55 + [105.0] * 9 + [80.0]
    df_dn = pd.DataFrame({"Close": vals_dn}, index=wk_dates)
    r_dn = compute_weekly_ma60_cross(df_dn)
    assert r_dn["ma60w_cross"] == "breakdown"
    assert r_dn["ma60w_cross_weeks_ago"] == 0
    assert r_dn["ma60w_cross_tag"] == "🔻本週跌破60W"
    assert r_dn["ma60w_above"] is False


def test_charts_include_crossover_markers():
    rev_rows = [
        {"date": f"2025-{m:02d}", "revenue_billion": 100.0 + m, "ma3_billion": 95.0 if m < 4 else 110.0 if m < 9 else 98.0, "ma12_billion": 100.0, "yoy_pct": 5.0, "ytd_yoy_pct": 4.0}
        for m in range(1, 13)
    ]
    fig_rev = monthly_revenue_chart(rev_rows)
    names_rev = {tr.name for tr in fig_rev.data}
    assert "3M突破12M" in names_rev
    assert "3M跌破12M" in names_rev

    w_rows = [
        {"date": f"2026-01-{d:02d}", "close": 90.0 if d < 10 else (110.0 if d < 20 else 85.0), "ma60w": 100.0}
        for d in range(1, 25)
    ]
    fig_w = weekly_ma60_chart(w_rows)
    names_w = {tr.name for tr in fig_w.data}
    assert "突破 60W 線" in names_w
    assert "跌破 60W 線" in names_w


def test_telegram_includes_this_week_ma60_cross_and_excludes_bond():
    payload = {
        "scan_time": "2026-12-22 14:30:00",
        "evaluated_count": 3,
        "items": [
            {
                "code": "2330",
                "name": "台積電",
                "type": "STOCK",
                "category": "權值股",
                "close": 2050.0,
                "staff_35y_level": 2,
                "staff_35y_r2": 0.85,
                "channel_level": 2,
                "week_k": 20.0,
                "week_d": 22.0,
                "resonance_tier": "A",
                "ma60w_price": 2000.0,
                "ma60w_cross": "breakout",
                "ma60w_cross_weeks_ago": 0,
                "ma60w_cross_tag": "🔺本週突破60W",
                "health_grade": "A",
                "health_score": 88.0,
                "health_critical_flags": 0,
                "health_emily_passed": 8,
            },
            {
                "code": "2308",
                "name": "台達電",
                "type": "STOCK",
                "category": "權值股",
                "close": 1420.0,
                "staff_35y_level": 3,
                "staff_35y_r2": 0.55,
                "channel_level": 2,
                "week_k": 40.0,
                "week_d": 45.0,
                "resonance_tier": "",
                "ma60w_price": 1480.0,
                "ma60w_cross": "breakdown",
                "ma60w_cross_weeks_ago": 0,
                "ma60w_cross_tag": "🔻本週跌破60W",
            },
            {
                "code": "00679B",
                "name": "元大美債20年",
                "type": "ETF",
                "category": "債券型",
                "close": 29.5,
                "staff_35y_level": 2,
                "staff_35y_r2": 0.8,
                "channel_level": 2,
                "week_k": 20.0,
                "week_d": 22.0,
                "resonance_tier": "",
                "ma60w_price": 30.0,
                "ma60w_cross": "breakdown",
                "ma60w_cross_weeks_ago": 0,
                "ma60w_cross_tag": "🔻本週跌破60W",
            },
        ],
    }
    msgs = build_telegram_messages(payload, mode="close")
    joined = "\n".join(msgs)
    assert "本週剛突破 60 週均線・中期轉多（1 檔）" in joined
    assert "本週剛跌破 60 週均線・轉空警戒（1 檔）" in joined
    assert "2330 台積電" in joined
    assert "2308 台達電" in joined
    assert "00679B" not in joined
    assert "🔺本週突破60W" in joined
