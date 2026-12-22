from __future__ import annotations

from pathlib import Path

from src.health.database import (
    export_user_data,
    get_buy_plan,
    import_user_data,
    init_db,
    upsert_buy_plan,
)
from src.health.stockman_sync import (
    SLIM_SNAPSHOT_PATH,
    compute_safe_circle,
    get_stockman_entry,
    load_slim_snapshot,
)


def test_slim_snapshot_exists_and_compact():
    assert SLIM_SNAPSHOT_PATH.exists()
    size_mb = SLIM_SNAPSHOT_PATH.stat().st_size / (1024 * 1024)
    assert size_mb < 3.0

    snap = load_slim_snapshot()
    assert snap is not None
    ms = snap["market_summary"]
    assert ms["total_stocks"] > 1500
    assert ms["has_zone_count"] > 1000
    assert 0.0 <= ms["below_safe_pct"] <= 100.0
    assert len(snap["industry_summary"]) >= 20


def test_2330_slim_fields_and_percentage_conversion():
    e = get_stockman_entry("2330")
    assert e is not None
    assert e["industry"] == "電子上游-IC-代工"
    assert e["inst_eps"] is not None and e["inst_eps"] > 50
    # 小數轉百分比確認（如 0.39 -> 39.0，非 0.39）
    assert e["inst_growth_pct"] is not None and e["inst_growth_pct"] > 5.0
    assert e["eps_cagr_3y_pct"] is not None and e["eps_cagr_3y_pct"] > 5.0
    assert e["tdcc_1000_pct"] is not None and 0 < e["tdcc_1000_pct"] <= 100


def test_safe_circle_formula_matches_cmoney_web():
    # 實測比對 CMoney Web 版 2330（機構 EPS 147.41，倍數 18.96 / 24.79 / 28.66）
    y0 = compute_safe_circle(147.41, 18.96, 24.79, 28.66, years=0, annual_growth_pct=10.0)
    assert y0 == {"safe": 2794.89, "reasonable": 3654.29, "watch": 4224.77}

    y3 = compute_safe_circle(147.41, 18.96, 24.79, 28.66, years=3, annual_growth_pct=10.0)
    assert y3 == {"safe": 3720.0, "reasonable": 4863.87, "watch": 5623.17}

    y5_10 = compute_safe_circle(147.41, 18.96, 24.79, 28.66, years=5, annual_growth_pct=10.0)
    assert y5_10 == {"safe": 4501.2, "reasonable": 5885.28, "watch": 6804.04}

    y5_20 = compute_safe_circle(147.41, 18.96, 24.79, 28.66, years=5, annual_growth_pct=20.0)
    assert y5_20 == {"safe": 6954.59, "reasonable": 9093.05, "watch": 10512.58}


def test_buy_plan_backup_roundtrip(tmp_path: Path):
    db1 = tmp_path / "b1.db"
    db2 = tmp_path / "b2.db"
    init_db(db1)
    init_db(db2)
    upsert_buy_plan(
        "2330",
        {"target_price": 2000.0, "reason": "長期價值還有空間（3～5 年安全圈）", "next_check": "等財報出來"},
        db_path=db1,
    )
    assert get_buy_plan("2330", db_path=db1)["target_price"] == 2000.0

    exported = export_user_data(db_path=db1)
    n_cnt, _ = import_user_data(exported, db_path=db2)
    assert n_cnt == 1
    assert get_buy_plan("2330", db_path=db2)["target_price"] == 2000.0
