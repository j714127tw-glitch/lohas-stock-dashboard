from __future__ import annotations

from typing import Any

import pandas as pd

from src.health.config import LARGE_CAP_PRESETS
from src.health.eps_revision import compute_forward_eps_series_from_norm
from src.health.schemas import Layer0Profile, RiverBandPoint, ValuationMethodRow, ValuationResult
from src.health.stockman_sync import get_stockman_entry


def _rnd(v: float | None, d: int = 2) -> float | None:
    return round(v, d) if v is not None else None


def _compute_river(
    prices_df: pd.DataFrame,
    series_dates: list[str],
    series_vals: list[float],
    metric_type: str,
) -> tuple[str, str, dict[str, float | None], list[RiverBandPoint]]:
    """建立近 5 年 PE 或 PB 價值河流圖與位階/趨勢判定。"""
    if prices_df.empty or not series_dates:
        return "無法判定", "無法判定", {}, []

    val_df = pd.DataFrame({"date": pd.to_datetime(series_dates), "metric": series_vals}).dropna()
    if val_df.empty:
        return "無法判定", "無法判定", {}, []

    p = prices_df[["date", "close"]].copy().sort_values("date")
    cutoff = p["date"].max() - pd.Timedelta(days=365 * 5 + 15)
    p = p[p["date"] >= cutoff].copy()
    if p.empty:
        return "無法判定", "無法判定", {}, []

    merged = pd.merge_asof(p, val_df.sort_values("date"), on="date", direction="backward").dropna(subset=["metric"])
    if merged.empty:
        return "無法判定", "無法判定", {}, []

    merged["multiple"] = merged["close"] / merged["metric"]
    if metric_type == "pe":
        valid = merged[(merged["metric"] > 0) & (merged["multiple"] > 1.0) & (merged["multiple"] < 80.0)]
    else:
        valid = merged[(merged["metric"] > 0) & (merged["multiple"] > 0.1) & (merged["multiple"] < 30.0)]

    if len(valid) < 20:
        return "無法判定", "無法判定", {}, []

    q_min = float(valid["multiple"].quantile(0.02))
    q_p25 = float(valid["multiple"].quantile(0.25))
    q_p50 = float(valid["multiple"].quantile(0.50))
    q_p75 = float(valid["multiple"].quantile(0.75))
    q_max = float(valid["multiple"].quantile(0.98))

    multiples = {
        "min": round(q_min, 2),
        "p25": round(q_p25, 2),
        "p50": round(q_p50, 2),
        "p75": round(q_p75, 2),
        "max": round(q_max, 2),
    }

    merged["ymw"] = merged["date"].dt.to_period("W")
    sampled = merged.groupby("ymw", as_index=False).last().sort_values("date")

    points: list[RiverBandPoint] = []
    for _, row in sampled.iterrows():
        m = float(row["metric"])
        if m <= 0:
            points.append(RiverBandPoint(date=row["date"].strftime("%Y-%m-%d"), close=round(float(row["close"]), 2)))
            continue
        points.append(
            RiverBandPoint(
                date=row["date"].strftime("%Y-%m-%d"),
                close=round(float(row["close"]), 2),
                eps_ttm=round(m, 2) if metric_type == "pe" else None,
                bvps=round(m, 2) if metric_type == "pb" else None,
                min_line=round(m * q_min, 2),
                p25_line=round(m * q_p25, 2),
                p50_line=round(m * q_p50, 2),
                p75_line=round(m * q_p75, 2),
                max_line=round(m * q_max, 2),
            )
        )

    latest_pt = points[-1]
    zone = "無法判定"
    if latest_pt.p50_line is not None:
        c = latest_pt.close
        if c <= latest_pt.min_line:
            zone = "低估區間"
        elif c <= latest_pt.p25_line:
            zone = "偏低（價值）區間"
        elif c <= latest_pt.p50_line:
            zone = "合理偏低區間"
        elif c <= latest_pt.p75_line:
            zone = "合理偏高區間"
        elif c <= latest_pt.max_line:
            zone = "偏高區間"
        else:
            zone = "高估警戒區間"

    trend = "持平"
    valid_pts = [pt for pt in points if pt.p50_line is not None]
    if len(valid_pts) >= 52:
        now_mid = valid_pts[-1].p50_line
        yr_ago_mid = valid_pts[-52].p50_line
        if yr_ago_mid and yr_ago_mid > 0:
            chg = (now_mid - yr_ago_mid) / yr_ago_mid * 100.0
            if chg >= 5.0:
                trend = f"向上 (+{chg:.1f}%)"
            elif chg <= -5.0:
                trend = f"向下 ({chg:.1f}%，慎防價值陷阱)"
            else:
                trend = f"持平 ({chg:+.1f}%)"

    return zone, trend, multiples, points


def compute_valuation(
    profile: Layer0Profile,
    norm: dict[str, Any],
    cagr: float = 8.0,
    discount_override: float | None = None,
    base_eps_override: float | None = None,
) -> ValuationResult:
    """第 4 層估價外掛：艾蜜莉紅綠燈、PE/PB 河流圖、阿勳 5 年長期價值、PSR。"""
    price = norm.get("latest_price")
    ttm = norm.get("ttm")
    ttm_eps = ttm.get("eps") if ttm else None
    latest_bvps = norm.get("latest_bvps")
    annual_recs = norm["annual_records"]
    div_by_year: dict[int, dict[str, float]] = norm["dividends_by_year"]
    prices_df: pd.DataFrame = norm["prices_df"]

    yearly_divs = [
        (y, round(v["cash"] + v["stock"], 3))
        for y, v in sorted(div_by_year.items())
        if (v["cash"] + v["stock"]) > 0
    ]
    latest_div = yearly_divs[-1][1] if yearly_divs else None
    last_10_divs = [d for _, d in yearly_divs[-10:]]
    avg_10y_div = round(sum(last_10_divs) / len(last_10_divs), 3) if last_10_divs else None

    current_yield = (latest_div / price * 100.0) if (latest_div and price and price > 0) else None
    current_pe = (price / ttm_eps) if (price and ttm_eps and ttm_eps > 0) else None
    current_pb = (price / latest_bvps) if (price and latest_bvps and latest_bvps > 0) else None

    psr = None
    psr_status = "資料不足"
    if price and ttm and ttm.get("revenue") and ttm.get("shares"):
        rev_ps = ttm["revenue"] / ttm["shares"]
        if rev_ps > 0:
            psr = price / rev_ps
            if psr < 0.75:
                psr_status = f"{psr:.2f} 倍（費雪嚴格便宜 < 0.75）"
            elif psr < 1.0:
                psr_status = f"{psr:.2f} 倍（一般便宜 < 1.0）"
            else:
                psr_status = f"{psr:.2f} 倍（≥ 1.0）"

    if profile.track == "etf":
        default_discount = 1.0
    elif profile.stock_id in LARGE_CAP_PRESETS or (profile.capital_billion is not None and profile.capital_billion >= 100):
        default_discount = 0.90
    else:
        default_discount = 0.85
    applied_discount = discount_override if discount_override is not None else default_discount

    methods: list[ValuationMethodRow] = []
    methods.append(
        ValuationMethodRow(
            key="div_current",
            name="股利法（當期）",
            cheap=_rnd(latest_div * 15) if latest_div else None,
            reasonable=_rnd(latest_div * 20) if latest_div else None,
            expensive=_rnd(latest_div * 30) if latest_div else None,
            applicable=not profile.is_cyclical and latest_div is not None,
        )
    )
    methods.append(
        ValuationMethodRow(
            key="div_10y",
            name="股利法（近10年平均）",
            cheap=_rnd(avg_10y_div * 15) if avg_10y_div else None,
            reasonable=_rnd(avg_10y_div * 20) if avg_10y_div else None,
            expensive=_rnd(avg_10y_div * 30) if avg_10y_div else None,
            applicable=not profile.is_cyclical and avg_10y_div is not None,
        )
    )

    p_years = [r for r in annual_recs[-10:] if r.get("min_price") and r.get("avg_price") and r.get("max_price")]
    if p_years:
        hp_c = sum(r["min_price"] for r in p_years) / len(p_years)
        hp_r = sum(r["avg_price"] for r in p_years) / len(p_years)
        hp_e = sum(r["max_price"] for r in p_years) / len(p_years)
        methods.append(
            ValuationMethodRow(
                key="hist_price",
                name=f"歷年股價法（近{len(p_years)}年）",
                cheap=round(hp_c, 2),
                reasonable=round(hp_r, 2),
                expensive=round(hp_e, 2),
                applicable=True,
            )
        )
    else:
        methods.append(ValuationMethodRow(key="hist_price", name="歷年股價法", applicable=False))

    pe_years = [
        r for r in p_years
        if r.get("eps") and r["eps"] > 0 and (r["avg_price"] / r["eps"]) < 100.0
    ]
    if pe_years and ttm_eps and ttm_eps > 0:
        min_pe_avg = sum(r["min_price"] / r["eps"] for r in pe_years) / len(pe_years)
        avg_pe_avg = sum(r["avg_price"] / r["eps"] for r in pe_years) / len(pe_years)
        max_pe_avg = sum(r["max_price"] / r["eps"] for r in pe_years) / len(pe_years)
        methods.append(
            ValuationMethodRow(
                key="pe_method",
                name=f"本益比法（近{len(pe_years)}年）",
                cheap=round(ttm_eps * min_pe_avg, 2),
                reasonable=round(ttm_eps * avg_pe_avg, 2),
                expensive=round(ttm_eps * max_pe_avg, 2),
                applicable=(not profile.is_cyclical) and profile.track not in ("financial", "construction"),
            )
        )
    else:
        methods.append(ValuationMethodRow(key="pe_method", name="本益比法", applicable=False))

    pb_years = []
    for r in p_years:
        peq = r.get("parent_equity") or r.get("equity")
        sh = r.get("shares")
        if peq and peq > 0 and sh and sh > 0:
            bv = peq / sh
            if bv > 0:
                pb_years.append((r["min_price"] / bv, r["avg_price"] / bv, r["max_price"] / bv))
    if pb_years and latest_bvps and latest_bvps > 0:
        min_pb_avg = sum(x[0] for x in pb_years) / len(pb_years)
        avg_pb_avg = sum(x[1] for x in pb_years) / len(pb_years)
        max_pb_avg = sum(x[2] for x in pb_years) / len(pb_years)
        methods.append(
            ValuationMethodRow(
                key="pb_method",
                name=f"股價淨值比法（近{len(pb_years)}年）",
                cheap=round(latest_bvps * min_pb_avg, 2),
                reasonable=round(latest_bvps * avg_pb_avg, 2),
                expensive=round(latest_bvps * max_pb_avg, 2),
                applicable=True,
            )
        )
    else:
        methods.append(ValuationMethodRow(key="pb_method", name="股價淨值比法", applicable=False))

    app_cheaps = [m.cheap for m in methods if m.applicable and m.cheap is not None and m.cheap > 0]
    if len(app_cheaps) >= 3:
        med_cheap = float(pd.Series(app_cheaps).median())
        for m in methods:
            if m.applicable and m.cheap is not None and med_cheap > 0:
                dev = abs(m.cheap - med_cheap) / med_cheap
                if dev > 0.35:
                    m.is_outlier = True
                    m.outlier_reason = f"便宜價偏離中位數 {dev*100:.0f}%"

    chosen = [m for m in methods if m.applicable and not m.is_outlier and m.cheap is not None]
    if not chosen:
        chosen = [m for m in methods if m.applicable and m.cheap is not None]

    rl_avg: dict[str, float | None] = {"cheap": None, "reasonable": None, "expensive": None}
    rl_disc: dict[str, float | None] = {"cheap": None, "reasonable": None, "expensive": None}
    rl_zone = "無法判定"
    if chosen:
        rl_avg["cheap"] = round(sum(m.cheap for m in chosen if m.cheap is not None) / len(chosen), 2)
        rl_avg["reasonable"] = round(sum(m.reasonable for m in chosen if m.reasonable is not None) / len(chosen), 2)
        rl_avg["expensive"] = round(sum(m.expensive for m in chosen if m.expensive is not None) / len(chosen), 2)
        rl_disc = {k: round(v * applied_discount, 2) if v is not None else None for k, v in rl_avg.items()}
        if price is not None and rl_disc["cheap"] is not None:
            if price <= rl_disc["cheap"]:
                rl_zone = "綠燈（便宜價以下）"
            elif price <= rl_disc["reasonable"]:
                rl_zone = "黃燈（便宜～合理區間）"
            elif price <= rl_disc["expensive"]:
                rl_zone = "橙燈（合理～昂貴區間）"
            else:
                rl_zone = "紅燈（昂貴價以上）"

    q_is: pd.DataFrame = norm["q_is"]
    q_bs: pd.DataFrame = norm["q_bs"]
    pe_dates: list[str] = []
    pe_vals: list[float] = []
    pb_dates: list[str] = []
    pb_vals: list[float] = []

    if not q_is.empty and "eps" in q_is.columns:
        eps_ttm_s = q_is["eps"].rolling(4).sum().dropna()
        pe_dates = list(eps_ttm_s.index.astype(str))
        pe_vals = [float(x) for x in eps_ttm_s.values]

    if not q_bs.empty:
        for dt, row in q_bs.iterrows():
            peq = row.get("parent_equity")
            cap = row.get("capital_stock")
            sh = (float(cap) / 10.0) if pd.notna(cap) and cap > 0 else norm.get("issued_shares")
            if pd.notna(peq) and sh and sh > 0:
                pb_dates.append(str(dt))
                pb_vals.append(float(peq) / float(sh))

    pe_zone, pe_trend, pe_mults, pe_series = _compute_river(prices_df, pe_dates, pe_vals, "pe")
    pb_zone, pb_trend, pb_mults, pb_series = _compute_river(prices_df, pb_dates, pb_vals, "pb")

    eff_eps = base_eps_override if base_eps_override is not None else ttm_eps
    five_year_model: dict[str, Any] = {
        "base_eps": _rnd(eff_eps, 2),
        "cagr_pct": round(cagr, 2),
        "eps_5y": None,
        "target_pe_p50": pe_mults.get("p50"),
        "target_pe_p75": pe_mults.get("p75"),
        "target_pe_used": None,
        "value_p50": None,
        "value_p75": None,
        "margin_of_safety_p50_pct": None,
        "margin_of_safety_p75_pct": None,
        "status": "無法計算（EPS 非正數或缺乏歷史本益比）",
    }
    if eff_eps and eff_eps > 0 and pe_mults.get("p50"):
        eps_5y = eff_eps * ((1.0 + cagr / 100.0) ** 5)
        pe50 = pe_mults["p50"]
        pe75 = pe_mults.get("p75") or pe50
        v50 = eps_5y * pe50
        v75 = eps_5y * pe75
        mos50 = ((v50 - price) / price * 100.0) if (price and price > 0) else None
        mos75 = ((v75 - price) / price * 100.0) if (price and price > 0) else None
        used_pe = pe75 if cagr >= 15.0 else pe50
        used_mos = mos75 if cagr >= 15.0 else mos50
        if used_mos is not None:
            if used_mos >= 100.0:
                status_str = f"高階達標（安全邊際 {used_mos:.1f}% ≥ 100%）"
            elif used_mos >= 80.0:
                status_str = f"價值覺醒達標（安全邊際 {used_mos:.1f}% ≥ 80%，含配息可望翻倍）"
            elif used_mos > 0:
                status_str = f"具正安全邊際（{used_mos:.1f}%），但未達 80% 翻倍標準"
            else:
                status_str = f"股價已提前反映 5 年價值（安全邊際 {used_mos:.1f}% < 0%）"
        else:
            status_str = "已完成 5 年長期價值試算"

        five_year_model.update(
            {
                "eps_5y": round(eps_5y, 2),
                "target_pe_used": used_pe,
                "value_p50": round(v50, 2),
                "value_p75": round(v75, 2),
                "margin_of_safety_p50_pct": _rnd(mos50, 1),
                "margin_of_safety_p75_pct": _rnd(mos75, 1),
                "status": status_str,
            }
        )

    forward_eps_model: dict[str, Any] = {}
    try:
        sm_entry = get_stockman_entry(profile.stock_id)
        inst_eps_val = sm_entry.get("inst_eps") if sm_entry else None
        forward_eps_model = compute_forward_eps_series_from_norm(
            norm,
            months_limit=36,
            inst_est_eps=inst_eps_val,
        )
    except Exception:
        forward_eps_model = {}

    return ValuationResult(
        current_price=_rnd(price, 2),
        ttm_eps=_rnd(ttm_eps, 2),
        latest_bvps=_rnd(latest_bvps, 2),
        latest_dividend=_rnd(latest_div, 2),
        avg_10y_dividend=_rnd(avg_10y_div, 2),
        current_yield_pct=_rnd(current_yield, 2),
        current_pe=_rnd(current_pe, 2),
        current_pb=_rnd(current_pb, 2),
        psr=_rnd(psr, 2),
        psr_status=psr_status,
        default_discount=default_discount,
        applied_discount=applied_discount,
        red_light_methods=methods,
        red_light_avg=rl_avg,
        red_light_discounted=rl_disc,
        red_light_zone=rl_zone,
        pe_river_zone=pe_zone,
        pe_river_trend=pe_trend,
        pe_multiples=pe_mults,
        pe_river_series=pe_series,
        pb_river_zone=pb_zone,
        pb_river_trend=pb_trend,
        pb_multiples=pb_mults,
        pb_river_series=pb_series,
        five_year_model=five_year_model,
        forward_eps_model=forward_eps_model,
    )
