from __future__ import annotations

from pathlib import Path

from src.health.charts import position_sizing_curve_chart
from src.health.database import (
    export_user_data,
    get_buy_plan,
    get_position_plan,
    get_position_sizing_global,
    import_user_data,
    init_db,
    save_position_sizing_global,
    upsert_buy_plan,
    upsert_position_plan,
)
from src.health.position_sizing import compute_allocation_plan, evaluate_position_brakes


def test_emily_capital_caps_and_under_one_share():
    # 10 萬紅燈，智邦 1620 元：可用 66,667 × 20% = 13,333.33，第一批 10% = 1,333.33 (< 1620)
    p10 = compute_allocation_plan(
        total_capital=100_000,
        business_light="red",
        role="stock",
        base_ratio_pct=10.0,
        anchor_price=1620.0,
        current_price=1458.0,  # -10%
        mode="emily_steps",
    )
    assert round(p10["role_cap"]) == 13333
    assert p10["direct_shares"] == 0
    assert p10["action_status"] == "buy"  # -10% 時小艾曲線應補買 2,666.67 >= 1,458 (1股)
    assert p10["recommended_shares"] == 1

    # 10 萬紅燈，-10% 之前（如 -6%）且不設防碎單門檻 -> 不足 1 股
    p10_small = compute_allocation_plan(
        total_capital=100_000,
        business_light="red",
        role="stock",
        base_ratio_pct=10.0,
        anchor_price=1620.0,
        current_price=1522.8,  # -6%
        mode="hybrid_curve",
        min_trigger_pct=0.0,
    )
    assert p10_small["action_status"] == "under_one_share"

    # 50 萬紅燈 -> 上限約 66,667；100 萬紅燈 -> 上限約 133,333
    p50 = compute_allocation_plan(total_capital=500_000, business_light="red", role="stock", anchor_price=1620.0, current_price=1620.0)
    assert round(p50["role_cap"]) == 66667
    assert p50["direct_shares"] == 4

    p100 = compute_allocation_plan(total_capital=1_000_000, business_light="red", role="stock", anchor_price=1620.0, current_price=1620.0)
    assert round(p100["role_cap"]) == 133333
    assert p100["direct_shares"] == 8

    # 綠燈解除 1/3 現金保留 -> 100 萬上限恢復 20 萬
    p100_g = compute_allocation_plan(total_capital=1_000_000, business_light="green", role="stock", anchor_price=1620.0, current_price=1620.0)
    assert p100_g["defense_cash"] == 0.0
    assert p100_g["role_cap"] == 200_000.0


def test_hybrid_curve_minus_6_and_min_trigger_guard():
    # 100 萬紅燈：上限 133,333.33，底倉 10% = 13,333.33，曲線預備金 = 120,000
    # -6% 跌幅時：曲線比小艾離散多補 ~8.1% (超過 5% 門檻 -> buy)
    p6 = compute_allocation_plan(
        total_capital=1_000_000,
        business_light="red",
        role="stock",
        base_ratio_pct=10.0,
        anchor_price=100.0,
        current_price=94.0,
        mode="hybrid_curve",
        exponent_p=1.5,
        d_max_pct=30.0,
        min_trigger_pct=5.0,
    )
    assert p6["emily_raw_delta"] == 0.0  # 小艾 -6% 未達 -10% 不出手
    assert p6["curve_raw_delta"] > 10_000.0
    assert p6["action_status"] == "buy"

    # -1% 小波動 -> 攔截防碎單
    p1 = compute_allocation_plan(
        total_capital=1_000_000,
        business_light="red",
        role="stock",
        base_ratio_pct=10.0,
        anchor_price=100.0,
        current_price=99.0,
        mode="hybrid_curve",
        exponent_p=1.5,
        d_max_pct=30.0,
        min_trigger_pct=5.0,
    )
    assert p1["action_status"] == "below_min_trigger"
    assert p1["shortfall_to_trigger"] > 0

    # 圖表建立檢查
    fig = position_sizing_curve_chart(p6["curve_points"], p6["drop_pct"], p6["active_target_total"], mode="hybrid_curve")
    assert len(fig.data) == 3


def test_existing_holding_cap_and_hard_brake():
    p_full = compute_allocation_plan(
        total_capital=1_000_000,
        business_light="red",
        role="stock",
        existing_holding_val=150_000,
        anchor_price=100.0,
        current_price=80.0,
    )
    assert p_full["effective_cap"] == 0.0
    assert p_full["action_status"] == "cap_full"

    p_brk = compute_allocation_plan(
        total_capital=1_000_000,
        business_light="red",
        role="stock",
        anchor_price=100.0,
        current_price=80.0,
        hard_brake_active=True,
        brake_reasons=["月營收年減"],
    )
    assert p_brk["action_status"] == "braked"
    assert p_brk["recommended_buy"] == 0.0


def test_evaluate_position_brakes_etf_and_stock():
    b_etf = evaluate_position_brakes("0050")
    assert b_etf["is_etf"] is True
    assert b_etf["hard_brake_default"] is False

    health_bad = {
        "profile": {"skip_standard_health": False},
        "emily_adjusted_passed": 6,  # 4 項警示 > 3
        "revenue_monthly": [{"date": "2026-11", "yoy_pct": -5.2}],
        "turnover_annual": [{"dio_days": 60.0}, {"dio_days": 70.0}, {"dio_days": 80.0}],
    }
    b_bad = evaluate_position_brakes("2345", health_data=health_bad)
    assert b_bad["emily_ok"] is False
    assert b_bad["rev_yoy_ok"] is False
    assert b_bad["dio_warning"] is True
    assert b_bad["hard_brake_default"] is True
    assert len(b_bad["hard_reasons"]) == 2


def test_position_sizing_db_backup_preserves_buy_plan(tmp_path: Path):
    db1 = tmp_path / "p1.db"
    db2 = tmp_path / "p2.db"
    init_db(db1)
    init_db(db2)

    upsert_buy_plan("2345", {"target_price": 1458.0, "reason": "測試保留"}, db_path=db1)
    save_position_sizing_global({"total_capital": 500_000.0, "business_light": "green", "etf_share_pct": 55.0}, db_path=db1)
    upsert_position_plan(
        "2345",
        {"role": "stock", "anchor_price": 1620.0, "curve_invested_val": 12000.0, "trades": [{"date": "2026-12-23", "price": 1500.0, "shares": 8, "amount": 12000.0, "note": "第一補"}]},
        db_path=db1,
    )

    assert get_buy_plan("2345", db_path=db1)["target_price"] == 1458.0
    assert get_position_plan("2345", db_path=db1)["curve_invested_val"] == 12000.0

    exported = export_user_data(db_path=db1)
    import_user_data(exported, db_path=db2)

    assert get_position_sizing_global(db_path=db2)["total_capital"] == 500_000.0
    assert get_position_sizing_global(db_path=db2)["business_light"] == "green"
    assert get_buy_plan("2345", db_path=db2)["target_price"] == 1458.0
    assert get_position_plan("2345", db_path=db2)["curve_invested_val"] == 12000.0
    assert len(get_position_plan("2345", db_path=db2)["trades"]) == 1
