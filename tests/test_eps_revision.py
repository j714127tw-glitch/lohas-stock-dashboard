from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pandas as pd

from src.health.charts import forward_eps_bar_chart, inst_eps_history_chart
from src.health.eps_revision import (
    INST_EPS_HISTORY_PATH,
    compute_forward_eps_series_from_norm,
    compute_inst_revision_signal,
    evaluate_safe_circle_guardrails,
    expand_stock_inst_history,
    import_inst_history_from_files,
    load_inst_eps_history,
    merge_daily_inst_eps,
    save_inst_eps_history,
)


def test_sparse_compression_and_out_of_order_backfill(tmp_path: Path):
    hist = {"schema_version": 1, "dates": [], "updated_at": "", "stocks": {}}
    # 先存 12-10、12-16、12-21（刻意跳過 12-15）
    merge_daily_inst_eps(hist, "2026-12-10", {"2330": (147.0, 62), "2344": (47.0, 29)})
    merge_daily_inst_eps(hist, "2026-12-16", {"2330": (147.0, 62), "2344": (46.0, 29)})
    merge_daily_inst_eps(hist, "2026-12-21", {"2330": (147.0, 62), "2344": (46.0, 29)})
    # 亂序補檔 12-15（2330 當天不同數值）
    merge_daily_inst_eps(hist, "2026-12-15", {"2330": (145.5, 60), "2344": (47.5, 29)})

    p = tmp_path / "hist.json"
    save_inst_eps_history(hist, path=p)
    loaded = load_inst_eps_history(path=p)
    assert loaded["dates"] == ["2026-12-10", "2026-12-15", "2026-12-16", "2026-12-21"]

    tsmc = expand_stock_inst_history("2330", hist=loaded)
    assert [(x["date"], x["inst_eps"]) for x in tsmc] == [
        ("2026-12-10", 147.0),
        ("2026-12-15", 145.5),
        ("2026-12-16", 147.0),  # 確認原本 12-16 沒被 12-15 污染
        ("2026-12-21", 147.0),
    ]

    wb = expand_stock_inst_history("2344", hist=loaded)
    assert [(x["date"], x["inst_eps"]) for x in wb] == [
        ("2026-12-10", 47.0),
        ("2026-12-15", 47.5),
        ("2026-12-16", 46.0),
        ("2026-12-21", 46.0),
    ]


def test_import_zip_and_csv_batch(tmp_path: Path):
    csv1 = "代碼,日期,機構預估EPS,機構預估家數\n2330,20261211,148.0,62\n".encode("utf-8-sig")
    csv2 = "代碼,日期,機構預估EPS,機構預估家數\n2330,20261212,149.2,63\n".encode("utf-8-sig")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("最新名單20261212.csv", csv2)
        zf.writestr("最新名單20261211.csv", csv1)

    out_p = tmp_path / "batch_hist.json"
    res = import_inst_history_from_files([("history.zip", buf.getvalue())], path=out_p)
    assert res["files_processed"] == 2
    assert res["dates_added"] == 2
    assert res["first_date"] == "2026-12-11"
    assert res["last_date"] == "2026-12-12"
    assert res["newest_date"] == "2026-12-12"


def test_inst_revision_signal_classification():
    # 台積電型：持續上修
    up_pts = [
        {"date": "2026-10-16", "inst_eps": 136.02, "inst_count": 64},
        {"date": "2026-11-02", "inst_eps": 141.59, "inst_count": 64},
        {"date": "2026-12-01", "inst_eps": 147.41, "inst_count": 62},
    ]
    sig_up = compute_inst_revision_signal(up_pts)
    assert sig_up["severity"] == "success"
    assert "上修" in sig_up["status"]

    # 華邦電型：曾上修後明顯反轉下修（見頂）
    peak_pts = [
        {"date": "2026-10-16", "inst_eps": 43.66, "inst_count": 28},
        {"date": "2026-11-10", "inst_eps": 47.61, "inst_count": 29},
        {"date": "2026-12-08", "inst_eps": 45.80, "inst_count": 29},
    ]
    sig_peak = compute_inst_revision_signal(peak_pts)
    assert sig_peak["severity"] == "danger"
    assert "見頂" in sig_peak["status"]

    # 持續下修型
    down_pts = [
        {"date": "2026-10-16", "inst_eps": 10.0, "inst_count": 10},
        {"date": "2026-11-15", "inst_eps": 9.4, "inst_count": 10},
        {"date": "2026-12-15", "inst_eps": 8.9, "inst_count": 10},
    ]
    sig_down = compute_inst_revision_signal(down_pts)
    assert sig_down["severity"] == "danger"
    assert "下修" in sig_down["status"]


def test_forward_eps_series_and_charts():
    # 建立 36 個月的合成月營收與季報資料
    months = pd.date_range("2023-01-01", periods=36, freq="MS")
    monthly_rev = [
        {"date": d.strftime("%Y-%m"), "revenue": 10_000_000_000.0 * (1 + 0.01 * i)}
        for i, d in enumerate(months)
    ]
    q_dates = pd.date_range("2022-03-31", periods=15, freq="QE-DEC")
    q_is = pd.DataFrame(
        {
            "revenue": [30_000_000_000.0] * len(q_dates),
            "operating_income": [6_000_000_000.0] * len(q_dates),
            "parent_net_income": [5_000_000_000.0] * len(q_dates),
            "eps": [2.0 + 0.05 * i for i in range(len(q_dates))],
        },
        index=[d.strftime("%Y-%m-%d") for d in q_dates],
    )
    q_bs = pd.DataFrame({"capital_stock": [10_000_000_000.0]}, index=[q_is.index[-1]])
    prices = pd.DataFrame(
        {
            "date": pd.date_range("2023-01-01", "2025-12-31", freq="B"),
        }
    )
    prices["close"] = 100.0 + (prices.index % 30) * 0.8

    norm = {
        "monthly_revenue": monthly_rev,
        "q_is": q_is,
        "q_bs": q_bs,
        "prices_df": prices,
        "issued_shares": 1_000_000_000.0,
        "annual_records": [
            {"year": 2021, "eps": 4.0},
            {"year": 2022, "eps": 5.5},
            {"year": 2023, "eps": 6.0},
            {"year": 2024, "eps": 8.0},
            {"year": 2025, "eps": 10.0},
        ],
    }
    res = compute_forward_eps_series_from_norm(norm, months_limit=36, inst_est_eps=11.0)
    assert len(res["series"]) == 36
    assert res["normal_eps_3y_median"] == 8.0
    assert res["normal_eps_5y_median"] == 6.0
    assert res["gauge"] is not None
    assert res["gauge_inst"] is not None

    fig1 = forward_eps_bar_chart(res["series"], inst_eps_latest=11.0)
    assert len(fig1.data) >= 3
    fig2 = inst_eps_history_chart(
        [
            {"date": "2025-12-29", "inst_eps": 10.8, "inst_count": 20},
            {"date": "2025-12-30", "inst_eps": 11.0, "inst_count": 21},
        ],
        prices_df=prices,
    )
    assert len(fig2.data) >= 2


def test_safe_circle_guardrails():
    # 華邦電情境：FactSet 2028 EPS < 未來1年機構 EPS ＋ 景氣循環建議淨值法
    g1 = evaluate_safe_circle_guardrails(
        current_price=102.5,
        safe_price=350.52,
        base_inst_eps=47.17,
        factset_future_eps=46.6,
        ma60w_price=120.0,
        tdcc_down_4w=True,
        major_20d=-5000.0,
        chip_force="賣壓增加",
        is_cyclical=False,
        recommended_method="淨值評價法(PB)",
        has_pe_river=False,
    )
    assert g1["peak_passed"] is True
    assert g1["falling_knife_alert"] is True
    assert len(g1["falling_knife_reasons"]) >= 3
    assert g1["is_cyclical_alert"] is True

    # 台積電情境：成長延續 ＋ 非循環 ＋ 站上60週線
    g2 = evaluate_safe_circle_guardrails(
        current_price=2020.0,
        safe_price=2795.0,
        base_inst_eps=147.41,
        factset_future_eps=185.81,
        ma60w_price=1996.0,
        tdcc_down_4w=False,
        major_20d=12000.0,
        chip_force="偏多",
        is_cyclical=False,
        recommended_method="盈餘評價法(PE)",
        has_pe_river=True,
    )
    assert g2["peak_passed"] is False
    assert g2["falling_knife_alert"] is False
    assert g2["is_cyclical_alert"] is False


def test_real_inst_eps_history_file():
    assert INST_EPS_HISTORY_PATH.exists()
    size_mb = INST_EPS_HISTORY_PATH.stat().st_size / (1024 * 1024)
    assert size_mb < 1.5

    hist = load_inst_eps_history()
    dates = hist["dates"]
    assert len(dates) >= 39
    assert dates[0] <= "2026-10-16"
    assert dates[-1] >= "2026-12-21"

    for sid in ("2330", "2317", "2344"):
        pts = expand_stock_inst_history(sid, hist=hist)
        assert len(pts) >= 30
        sig = compute_inst_revision_signal(pts)
        assert sig["days_count"] == len(pts)
        assert sig["latest_eps"] is not None
