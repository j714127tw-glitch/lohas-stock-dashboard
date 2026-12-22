from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from src.data_fetcher import fetch_stock_history
from src.health.config import DB_PATH
from src.health.data_fetcher import convert_external_prices_df, resolve_finmind_token
from src.health.database import export_user_data, import_user_data, init_db, set_setting, upsert_qualitative_note, upsert_watchlist
from src.health.service import analyze_stock, quick_health_summary
from src.notifier import build_telegram_messages


def test_token_priority_env_over_sqlite(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_health.db"
    init_db(test_db)
    set_setting("finmind_token", "db_token_123", db_path=test_db)
    monkeypatch.delenv("FINMIND_TOKEN", raising=False)

    tok1, src1 = resolve_finmind_token(db_path=test_db)
    assert tok1 == "db_token_123"
    assert "本機" in src1

    monkeypatch.setenv("FINMIND_TOKEN", "env_token_456")
    tok2, src2 = resolve_finmind_token(db_path=test_db)
    assert tok2 == "env_token_456"
    assert "環境變數" in src2


def test_external_yfinance_rawclose_reuse_on_2330():
    df_daily, _, _ = fetch_stock_history("2330", period="10y")
    converted = convert_external_prices_df(df_daily)
    assert len(converted) >= 200
    res = analyze_stock("2330", external_prices_df=df_daily)
    assert res.profile.stock_id == "2330"
    assert res.total_score >= 70.0
    assert len(res.valuation.pe_river_series) > 20


def test_quick_health_summary_benchmarks():
    s2330 = quick_health_summary("2330")
    assert s2330 is not None
    assert s2330["health_grade"] == "A"
    assert "紅旗" in s2330["health_summary_tag"]

    s2912 = quick_health_summary("2912")
    assert s2912 is not None
    assert s2912["health_emily_passed"] == 10

    s2886 = quick_health_summary("2886")
    assert s2886 is not None
    assert s2886["health_track"] == "financial"
    assert "金融" in s2886["health_summary_tag"]


def test_telegram_messages_include_health_summary():
    payload = {
        "scan_time": "2026-12-18 13:00:00",
        "evaluated_count": 3,
        "items": [
            {
                "code": "2330",
                "name": "台積電",
                "type": "STOCK",
                "category": "權值股",
                "close": 1000.0,
                "staff_35y_level": 2,
                "staff_35y_r2": 0.88,
                "channel_level": 2,
                "channel_just_reclaimed": False,
                "week_k": 18.0,
                "week_d": 22.0,
                "kd_golden_cross": True,
                "kd_oversold": True,
                "resonance_tier": "S",
                "is_short_buy": False,
                "health_grade": "A",
                "health_score": 92.0,
                "health_critical_flags": 0,
                "health_emily_passed": 10,
                "health_track": "standard",
            },
            {
                "code": "9999",
                "name": "示範警訊股",
                "type": "STOCK",
                "category": "權值股",
                "close": 50.0,
                "staff_35y_level": 1,
                "staff_35y_r2": 0.75,
                "channel_level": 2,
                "channel_just_reclaimed": False,
                "week_k": 15.0,
                "week_d": 20.0,
                "kd_golden_cross": False,
                "kd_oversold": True,
                "resonance_tier": "A",
                "is_short_buy": False,
                "health_grade": "D",
                "health_score": 42.0,
                "health_critical_flags": 2,
                "health_emily_passed": 4,
                "health_track": "standard",
            },
            {
                "code": "0050",
                "name": "元大台灣50",
                "type": "ETF",
                "category": "市值型",
                "close": 180.0,
                "staff_35y_level": 2,
                "staff_35y_r2": 0.90,
                "channel_level": 2,
                "channel_just_reclaimed": False,
                "week_k": 20.0,
                "week_d": 25.0,
                "kd_golden_cross": False,
                "kd_oversold": False,
                "resonance_tier": "S",
                "is_short_buy": False,
            },
        ],
    }
    msgs = build_telegram_messages(payload, mode="intraday", dashboard_url="https://example.streamlit.app")
    text = "\n".join(msgs)
    assert "🏥 體質 <b>A(92分)</b>｜✅0紅旗｜艾10/10" in text
    assert "🚨 體質 <b>D(42分)</b>｜<b>2項重大紅旗</b>｜艾4/10" in text
    assert "0050 元大台灣50" in text


def test_backup_export_import_roundtrip(tmp_path: Path):
    db1 = tmp_path / "db1.db"
    db2 = tmp_path / "db2.db"
    init_db(db1)
    init_db(db2)
    upsert_qualitative_note("2330", 15.0, {"high_capital": True}, True, "none", "測試筆記", db_path=db1)
    upsert_watchlist("我的核心股", ["2330", "2912"], db_path=db1)

    exported = export_user_data(db_path=db1)
    n_cnt, w_cnt = import_user_data(exported, db_path=db2)
    assert n_cnt == 1
    assert w_cnt == 1
