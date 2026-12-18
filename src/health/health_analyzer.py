from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from src.health.config import (
    CONSTRUCTION_INDUSTRIES,
    CYCLICAL_INDUSTRIES,
    FINANCIAL_INDUSTRIES,
    FOUR_TRAGIC_STOCKS,
    HIGH_TURNOVER_INDUSTRIES,
    HOLDING_KEYWORDS,
    STYLE_WEIGHTS,
)
from src.health.schemas import (
    CashFlowRow,
    DimensionScore,
    DuPontRow,
    EmilyChecklistItem,
    GovernanceSnapshot,
    Layer0Profile,
    ProfitabilityRow,
    RedFlagItem,
    RevenueRow,
    TurnoverRow,
)


def _div(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def _pct(a: float | None, b: float | None) -> float | None:
    v = _div(a, b)
    return round(v * 100.0, 2) if v is not None else None


def _rnd(v: float | None, digits: int = 2) -> float | None:
    return round(v, digits) if v is not None else None


def _billions(v: float | None) -> float | None:
    return round(v / 1e8, 2) if v is not None else None


def _calc_dupont_row(rec: dict[str, Any]) -> DuPontRow:
    rev = rec.get("revenue")
    op_inc = rec.get("operating_income")
    pretax = rec.get("pretax_income")
    ni = rec.get("net_income")
    p_ni = rec.get("parent_net_income") if rec.get("parent_net_income") is not None else ni
    avg_a = rec.get("avg_assets") or rec.get("total_assets")
    avg_eq = rec.get("avg_equity") or rec.get("equity")
    avg_peq = rec.get("avg_parent_equity") or avg_eq

    roe = (p_ni / avg_peq * 100.0) if (p_ni is not None and avg_peq and avg_peq > 0) else None
    roa = (ni / avg_a * 100.0) if (ni is not None and avg_a and avg_a > 0) else None
    tax_burden = (ni / pretax) if (ni is not None and pretax is not None and pretax > 0) else None
    non_op_ratio = (pretax / op_inc) if (pretax is not None and op_inc is not None and op_inc > 0) else None
    op_margin = (op_inc / rev * 100.0) if (op_inc is not None and rev and rev > 0) else None
    asset_turnover = (rev / avg_a) if (rev is not None and avg_a and avg_a > 0) else None
    eq_mult = (avg_a / avg_eq) if (avg_a is not None and avg_eq and avg_eq > 0) else None

    return DuPontRow(
        period=rec["period"],
        roe_pct=_rnd(roe, 2),
        roa_pct=_rnd(roa, 2),
        tax_burden=_rnd(tax_burden, 3),
        non_op_ratio=_rnd(non_op_ratio, 3),
        operating_margin_pct=_rnd(op_margin, 2),
        asset_turnover=_rnd(asset_turnover, 3),
        equity_multiplier=_rnd(eq_mult, 2),
    )


def _calc_turnover_row(rec: dict[str, Any]) -> TurnoverRow:
    rev = rec.get("revenue")
    cogs = rec.get("cogs")
    avg_ar = rec.get("avg_receivables") if rec.get("avg_receivables") is not None else rec.get("receivables")
    avg_inv = rec.get("avg_inventories") if rec.get("avg_inventories") is not None else rec.get("inventories")
    avg_ap = rec.get("avg_payables") if rec.get("avg_payables") is not None else rec.get("payables")

    dso = (365.0 / (rev / avg_ar)) if (rev and rev > 0 and avg_ar and avg_ar > 0) else None
    dio = (365.0 / (cogs / avg_inv)) if (cogs and cogs > 0 and avg_inv and avg_inv > 0) else None
    dpo = (365.0 / (cogs / avg_ap)) if (cogs and cogs > 0 and avg_ap and avg_ap > 0) else None

    op_cycle = None
    if dso is not None or dio is not None:
        op_cycle = (dso or 0.0) + (dio or 0.0)

    ccc = None
    if op_cycle is not None:
        ccc = op_cycle - (dpo or 0.0)

    ta = rec.get("total_assets")
    tl = rec.get("total_liabilities")
    eq = rec.get("equity")
    ca = rec.get("current_assets")
    cl = rec.get("current_liabilities")
    inv = rec.get("inventories") or 0.0
    pretax = rec.get("pretax_income")
    int_exp = rec.get("interest_expense") or 0.0
    ret_earn = rec.get("retained_earnings")
    mcap = rec.get("market_cap")

    eq_ratio = (eq / ta * 100.0) if (eq is not None and ta and ta > 0) else None
    debt_ratio = (tl / ta * 100.0) if (tl is not None and ta and ta > 0) else None
    cur_ratio = (ca / cl * 100.0) if (ca is not None and cl and cl > 0) else None
    quick_ratio = ((ca - inv) / cl * 100.0) if (ca is not None and cl and cl > 0) else None

    ebit = (pretax + int_exp) if pretax is not None else None
    int_cov = (ebit / int_exp) if (ebit is not None and int_exp > 0) else None

    z_score = None
    z_dp = None
    if (
        ta and ta > 0
        and tl and tl > 0
        and ca is not None and cl is not None
        and ret_earn is not None
        and ebit is not None
        and mcap is not None
    ):
        x1 = (ca - cl) / ta
        x2 = ret_earn / ta
        x3 = ebit / ta
        x4 = mcap / tl
        x5 = (rev / ta) if rev is not None else 0.0
        z_score = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4 + 1.0 * x5
        z_dp = 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4

    return TurnoverRow(
        period=rec["period"],
        dso_days=_rnd(dso, 1),
        dio_days=_rnd(dio, 1),
        dpo_days=_rnd(dpo, 1),
        operating_cycle_days=_rnd(op_cycle, 1),
        ccc_days=_rnd(ccc, 1),
        equity_ratio_pct=_rnd(eq_ratio, 2),
        debt_ratio_pct=_rnd(debt_ratio, 2),
        current_ratio_pct=_rnd(cur_ratio, 2),
        quick_ratio_pct=_rnd(quick_ratio, 2),
        interest_coverage=_rnd(int_cov, 2),
        z_score=_rnd(z_score, 2),
        z_double_prime=_rnd(z_dp, 2),
    )


def _calc_profitability_row(
    rec: dict[str, Any],
    shares: float | None,
    prev_rec: dict[str, Any] | None = None,
) -> ProfitabilityRow:
    rev = rec.get("revenue")
    gp = rec.get("gross_profit")
    opex = rec.get("opex")
    op_inc = rec.get("operating_income")
    non_op = rec.get("non_op_income")
    pretax = rec.get("pretax_income")
    tax = rec.get("tax")
    ni = rec.get("net_income")
    p_ni = rec.get("parent_net_income") if rec.get("parent_net_income") is not None else ni
    eps = rec.get("eps")
    sh = rec.get("shares") or shares

    rev_yoy = None
    p_ni_yoy = None
    eps_yoy = None
    if prev_rec:
        if rev is not None and prev_rec.get("revenue") and prev_rec["revenue"] > 0:
            rev_yoy = (rev - prev_rec["revenue"]) / prev_rec["revenue"] * 100.0
        prev_pni = prev_rec.get("parent_net_income")
        if p_ni is not None and prev_pni and abs(prev_pni) > 0:
            p_ni_yoy = (p_ni - prev_pni) / abs(prev_pni) * 100.0
        prev_eps = prev_rec.get("eps")
        if eps is not None and prev_eps and abs(prev_eps) > 0:
            eps_yoy = (eps - prev_eps) / abs(prev_eps) * 100.0

    return ProfitabilityRow(
        period=rec["period"],
        revenue_billion=_billions(rev),
        gross_margin_pct=_pct(gp, rev),
        opex_ratio_pct=_pct(opex, rev),
        operating_margin_pct=_pct(op_inc, rev),
        non_op_revenue_ratio_pct=_pct(non_op, rev),
        pretax_margin_pct=_pct(pretax, rev),
        effective_tax_rate_pct=_pct(tax, pretax) if (pretax and pretax > 0) else None,
        consolidated_net_margin_pct=_pct(ni, rev),
        parent_net_margin_pct=_pct(p_ni, rev),
        eps=_rnd(eps, 2),
        rev_per_share=_rnd(_div(rev, sh), 2),
        op_income_per_share=_rnd(_div(op_inc, sh), 2),
        revenue_yoy_pct=_rnd(rev_yoy, 2),
        parent_net_income_yoy_pct=_rnd(p_ni_yoy, 2),
        eps_yoy_pct=_rnd(eps_yoy, 2),
    )


def _calc_cashflow_row(rec: dict[str, Any]) -> CashFlowRow:
    ocf = rec.get("ocf")
    icf = rec.get("icf")
    fcf_fin = rec.get("fcf_fin")
    fcf = rec.get("free_cash_flow")
    p_ni = rec.get("parent_net_income") if rec.get("parent_net_income") is not None else rec.get("net_income")
    rev = rec.get("revenue")
    avg_ppe = rec.get("avg_ppe") or rec.get("ppe")

    ocf_to_ni = (ocf / p_ni * 100.0) if (ocf is not None and p_ni and p_ni > 0) else None
    fcf_to_ni = (fcf / p_ni * 100.0) if (fcf is not None and p_ni and p_ni > 0) else None
    ppe_turn = (rev / avg_ppe) if (rev is not None and avg_ppe and avg_ppe > 0) else None

    return CashFlowRow(
        period=rec["period"],
        ocf_billion=_billions(ocf),
        icf_billion=_billions(icf),
        fcf_fin_billion=_billions(fcf_fin),
        free_cash_flow_billion=_billions(fcf),
        parent_net_income_billion=_billions(p_ni),
        ocf_to_ni_pct=_rnd(ocf_to_ni, 1),
        fcf_to_ni_pct=_rnd(fcf_to_ni, 1),
        fixed_asset_turnover=_rnd(ppe_turn, 2),
    )


def build_layer0_profile(bundle: dict[str, Any], norm: dict[str, Any]) -> Layer0Profile:
    """第 0 層：產業路由與基本資格閘門。"""
    info = bundle["stock_info"]
    sid = str(info.get("stock_id", "")).strip()
    name = str(info.get("stock_name", "")).strip()
    industry = str(info.get("industry_category", "")).strip()
    market = str(bundle.get("market", "twse")).lower()
    extra = bundle.get("profile_extra", {}) or {}

    listing_date = extra.get("listing_date")
    listing_years = None
    if listing_date:
        try:
            dt = datetime.strptime(listing_date, "%Y-%m-%d").date()
            listing_years = round((datetime.now().date() - dt).days / 365.25, 1)
        except ValueError:
            listing_years = None
    elif norm["annual_records"]:
        first_yr = int(norm["annual_records"][0]["period"])
        listing_years = float(max(1, datetime.now().year - first_yr + 1))

    capital_ntd = extra.get("capital")
    ttm = norm.get("ttm")
    if not capital_ntd and ttm and ttm.get("capital_stock"):
        capital_ntd = ttm["capital_stock"]
    capital_billion = round(capital_ntd / 1e8, 2) if capital_ntd else None

    latest_price = norm.get("latest_price")
    issued_shares = bundle.get("issued_shares")
    mcap_billion = (
        round(latest_price * issued_shares / 1e8, 2)
        if (latest_price is not None and issued_shares)
        else None
    )

    foreign_country = str(extra.get("foreign_country", "")).strip()
    is_ky_or_tdr = (
        "-KY" in name.upper()
        or sid.startswith("91")
        or (bool(foreign_country) and foreign_country not in ("－", "-", "中華民國", "台灣", "Taiwan"))
    )
    is_cyclical = industry in CYCLICAL_INDUSTRIES

    if industry == "ETF" or sid.startswith("00"):
        track = "etf"
        track_label = "ETF 標的（不適用個股財報體質評分）"
        skip = True
        rec_val = "股價光譜 / 景氣對策燈號存股法"
    elif industry in FINANCIAL_INDUSTRIES:
        track = "financial"
        track_label = "金融保險業（專屬負債特性，跳過製造業體質公式）"
        skip = True
        rec_val = "淨值評價法 (PB 河流圖) + 紅綠燈股利法"
    elif industry in CONSTRUCTION_INDUSTRIES:
        track = "construction"
        track_label = "建材營造業（完工入帳波動大，跳過一般體質公式）"
        skip = True
        rec_val = "淨值評價法 (PB 河流圖)"
    elif industry == "投資控股業" or (
        any(k in name for k in HOLDING_KEYWORDS) and industry in ("其他", "其他業", "")
    ):
        track = "holding"
        track_label = "控股公司（跳過一般體質評分）"
        skip = True
        rec_val = "淨值評價法 (PB 河流圖) + 股利法"
    else:
        is_high_turnover = industry in HIGH_TURNOVER_INDUSTRIES
        if not is_high_turnover and ttm:
            ap = ttm.get("payables") or 0.0
            tl = ttm.get("total_liabilities") or 0.0
            if tl > 0 and (ap / tl) >= 0.30:
                is_high_turnover = True
        if is_high_turnover:
            track = "high_turnover"
            track_label = "高周轉／代工零售軌道（啟用負 CCC 與應付帳款結構豁免）"
        else:
            track = "standard"
            track_label = "標準產業體質軌道（一般製造／科技／服務業）"
        skip = False
        rec_val = "淨值評價法 (PB 河流圖)" if is_cyclical else "本益比河流圖 + 5年長期價值 / 紅綠燈混合法"

    risk_tags: list[str] = []
    if is_cyclical:
        risk_tags.append("景氣循環股（不適用本益比估價，請用 PB 法）")
    if sid in FOUR_TRAGIC_STOCKS:
        risk_tags.append(FOUR_TRAGIC_STOCKS[sid])
    if is_ky_or_tdr:
        risk_tags.append("KY / 外國註冊或 TDR 標的（艾蜜莉列為高警覺類股）")
    if listing_years is not None and listing_years < 7:
        risk_tags.append(f"上市櫃未滿 7 年（目前約 {listing_years} 年）")
    if capital_billion is not None and capital_billion < 50:
        risk_tags.append(f"股本小於 50 億（目前 {capital_billion:.1f} 億，小型股波動較大）")
    bvps = norm.get("latest_bvps")
    if bvps is not None and bvps < 10:
        risk_tags.append(f"每股淨值低於 10 元（目前 {bvps:.2f} 元，注意信用交易風險）")

    return Layer0Profile(
        stock_id=sid,
        stock_name=name,
        market=market,
        industry_category=industry,
        track=track,
        track_label=track_label,
        skip_standard_health=skip,
        recommended_valuation=rec_val,
        listing_date=listing_date,
        listing_years=listing_years,
        capital_billion=capital_billion,
        latest_price=latest_price,
        latest_price_date=norm.get("latest_price_date"),
        market_cap_billion=mcap_billion,
        book_value_per_share=_rnd(bvps, 2),
        is_ky_or_tdr=is_ky_or_tdr,
        is_cyclical=is_cyclical,
        risk_tags=risk_tags,
    )


def analyze_stock_health(
    bundle: dict[str, Any],
    norm: dict[str, Any],
    style: str = "balanced",
    custom_weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """執行第 0～2 層完整個股體質診斷、紅旗掃描、5 階層杜邦與艾蜜莉 10 項檢核。"""
    profile = build_layer0_profile(bundle, norm)
    annual_recs = norm["annual_records"]
    ttm = norm.get("ttm")
    q_is: pd.DataFrame = norm["q_is"]
    monthly_rev: list[dict[str, Any]] = norm["monthly_revenue"]
    div_by_year: dict[int, dict[str, float]] = norm["dividends_by_year"]
    weekly_df: pd.DataFrame = norm["weekly_prices"]

    all_recs = list(annual_recs) + ([ttm] if ttm else [])
    dupont_rows = [_calc_dupont_row(r) for r in all_recs]
    cashflow_rows = [_calc_cashflow_row(r) for r in all_recs]
    turnover_rows = [_calc_turnover_row(r) for r in all_recs]

    prof_annual: list[ProfitabilityRow] = []
    for idx, r in enumerate(annual_recs):
        prev = annual_recs[idx - 1] if idx > 0 else None
        prof_annual.append(_calc_profitability_row(r, bundle.get("issued_shares"), prev))
    if ttm:
        prev_full = annual_recs[-1] if annual_recs else None
        prof_annual.append(_calc_profitability_row(ttm, bundle.get("issued_shares"), prev_full))

    prof_quarterly: list[ProfitabilityRow] = []
    if not q_is.empty:
        q_indices = list(q_is.index)
        tail_qs = q_indices[-8:]
        q_bs: pd.DataFrame = norm["q_bs"]
        for qd in tail_qs:
            row_s = q_is.loc[qd]
            yr, rest = int(qd[:4]), qd[4:]
            yoy_qd = f"{yr - 1}{rest}"
            sh = None
            if not q_bs.empty and qd in q_bs.index and pd.notna(q_bs.loc[qd].get("capital_stock")):
                sh = float(q_bs.loc[qd]["capital_stock"]) / 10.0
            rec_q = {
                "period": qd,
                "revenue": float(row_s["revenue"]) if pd.notna(row_s["revenue"]) else None,
                "gross_profit": float(row_s["gross_profit"]) if pd.notna(row_s["gross_profit"]) else None,
                "opex": float(row_s["opex"]) if pd.notna(row_s["opex"]) else None,
                "operating_income": float(row_s["operating_income"]) if pd.notna(row_s["operating_income"]) else None,
                "non_op_income": float(row_s["non_op_income"]) if pd.notna(row_s["non_op_income"]) else None,
                "pretax_income": float(row_s["pretax_income"]) if pd.notna(row_s["pretax_income"]) else None,
                "tax": float(row_s["tax"]) if pd.notna(row_s["tax"]) else None,
                "net_income": float(row_s["net_income"]) if pd.notna(row_s["net_income"]) else None,
                "parent_net_income": float(row_s["parent_net_income"]) if pd.notna(row_s["parent_net_income"]) else None,
                "eps": float(row_s["eps"]) if pd.notna(row_s["eps"]) else None,
                "shares": sh,
            }
            prev_q_rec = None
            if yoy_qd in q_is.index:
                ps = q_is.loc[yoy_qd]
                prev_q_rec = {
                    "revenue": float(ps["revenue"]) if pd.notna(ps["revenue"]) else None,
                    "parent_net_income": float(ps["parent_net_income"]) if pd.notna(ps["parent_net_income"]) else None,
                    "eps": float(ps["eps"]) if pd.notna(ps["eps"]) else None,
                }
            prof_quarterly.append(_calc_profitability_row(rec_q, bundle.get("issued_shares"), prev_q_rec))

    dir_hold = bundle.get("director_holding_ratio_pct")
    dir_pledge = bundle.get("director_pledge_ratio_pct")
    foreign_hold = bundle.get("foreign_holding_ratio_pct")
    combined_hold = None
    if dir_hold is not None or foreign_hold is not None:
        combined_hold = round((dir_hold or 0.0) + (foreign_hold or 0.0), 2)

    inst_df = pd.DataFrame(bundle.get("institutional", []))
    inst_20d = None
    inst_60d = None
    if not inst_df.empty and {"date", "buy", "sell"}.issubset(inst_df.columns):
        inst_df["net"] = pd.to_numeric(inst_df["buy"], errors="coerce").fillna(0) - pd.to_numeric(
            inst_df["sell"], errors="coerce"
        ).fillna(0)
        daily_inst = inst_df.groupby("date")["net"].sum().sort_index()
        inst_20d = float(daily_inst.tail(20).sum())
        inst_60d = float(daily_inst.tail(60).sum())

    large_400_1000_pct = None
    large_note = "一般 FinMind 註冊帳號免付費即可使用完整財報；集保 400/1000 張大戶需 Sponsor 等級，系統改以外資與三大法人籌碼輔助"
    hsp = bundle.get("holding_shares_per", [])
    if hsp:
        hdf = pd.DataFrame(hsp)
        if not hdf.empty and {"date", "HoldingSharesLevel", "percent"}.issubset(hdf.columns):
            latest_hdate = hdf["date"].max()
            sub = hdf[hdf["date"] == latest_hdate]
            p = profile.latest_price or 0.0
            levels = (
                ["400-600", "600-800", "800-1000", "more than 1000"]
                if p > 50
                else ["more than 1000"]
            )
            large_400_1000_pct = round(
                float(sub[sub["HoldingSharesLevel"].isin(levels)]["percent"].astype(float).sum()), 2
            )
            large_note = f"資料日 {latest_hdate}（{'股價>50 看 400張以上' if p > 50 else '股價≤50 看 1000張以上'}）"

    ma60w_price = None
    ma60w_slope = None
    ma60w_status = "資料不足"
    weekly_series: list[dict[str, Any]] = []
    if not weekly_df.empty:
        tail_w = weekly_df.tail(120)
        for _, wr in tail_w.iterrows():
            weekly_series.append(
                {
                    "date": wr["date_str"],
                    "close": round(float(wr["close"]), 2),
                    "ma60w": round(float(wr["ma60w"]), 2) if pd.notna(wr["ma60w"]) else None,
                }
            )
        valid_ma = weekly_df.dropna(subset=["ma60w"])
        if len(valid_ma) >= 5:
            last_c = float(valid_ma["close"].iloc[-1])
            last_ma = float(valid_ma["ma60w"].iloc[-1])
            prev_ma = float(valid_ma["ma60w"].iloc[-5])
            ma60w_price = round(last_ma, 2)
            ma60w_slope = round((last_ma - prev_ma) / prev_ma * 100.0, 2) if prev_ma > 0 else 0.0
            diff_pct = (last_c - last_ma) / last_ma * 100.0 if last_ma > 0 else 0.0
            if diff_pct <= -5.0:
                ma60w_status = f"轉折警戒（跌破 60 週線 {abs(diff_pct):.1f}% ≥ 5%）"
            elif last_c >= last_ma and ma60w_slope > 0:
                ma60w_status = "多頭站上且 60 週線翻揚"
            elif last_c >= last_ma:
                ma60w_status = "站上 60 週線（均線走平/待翻揚）"
            else:
                ma60w_status = f"位於 60 週線下方 ({diff_pct:.1f}%)"

    governance = GovernanceSnapshot(
        director_holding_ratio_pct=dir_hold,
        director_pledge_ratio_pct=dir_pledge,
        foreign_holding_ratio_pct=foreign_hold,
        combined_insider_inst_pct=combined_hold,
        inst_net_buy_20d_shares=inst_20d,
        inst_net_buy_60d_shares=inst_60d,
        large_holder_400_1000_pct=large_400_1000_pct,
        large_holder_note=large_note,
        ma60w_price=ma60w_price,
        ma60w_slope_pct=ma60w_slope,
        ma60w_status=ma60w_status,
        weekly_series=weekly_series,
    )

    rev_schema_rows = [
        RevenueRow(
            date=r["date"],
            year=r["year"],
            month=r["month"],
            revenue_billion=r["revenue_billion"],
            ma3_billion=r["ma3_billion"],
            ma12_billion=r["ma12_billion"],
            ma_diff_billion=r["ma_diff_billion"],
            yoy_pct=r["yoy_pct"],
            ytd_yoy_pct=r["ytd_yoy_pct"],
            is_cny_jan=r["is_cny_jan"],
        )
        for r in monthly_rev
    ]

    latest_dupont = dupont_rows[-1] if dupont_rows else DuPontRow(period="N/A")
    latest_turn = turnover_rows[-1] if turnover_rows else TurnoverRow(period="N/A")
    latest_prof = prof_annual[-1] if prof_annual else ProfitabilityRow(period="N/A")
    latest_cf = cashflow_rows[-1] if cashflow_rows else CashFlowRow(period="N/A")

    if profile.skip_standard_health:
        special_flags: list[RedFlagItem] = []
        if profile.track == "financial":
            roe_v = latest_dupont.roe_pct
            if roe_v is not None and roe_v < 5:
                special_flags.append(
                    RedFlagItem(
                        code="FIN_LOW_ROE",
                        title="金融業 ROE 偏低",
                        severity="warning",
                        value_display=f"{roe_v:.2f}%",
                        threshold_display="≥ 8%",
                        description="金融業不適用一般製造業負債與現金流指標，建議聚焦 ROE 穩定度、資本適足率與 PB 河流圖。",
                    )
                )
        if dir_pledge is not None and dir_pledge > 33.0:
            special_flags.append(
                RedFlagItem(
                    code="HIGH_PLEDGE",
                    title="董監股票質押比過高",
                    severity="critical",
                    value_display=f"{dir_pledge:.1f}%",
                    threshold_display="< 33%",
                    description="內部人設質比例偏高，須留意股價大幅修正時之斷頭或經營權壓力。",
                )
            )
        return {
            "profile": profile,
            "style": style,
            "style_label": STYLE_WEIGHTS.get(style, STYLE_WEIGHTS["balanced"])["label"],
            "total_score": 0.0,
            "grade": "N/A",
            "grade_label": f"不適用標準評分（{profile.track_label}）",
            "critical_flag_count": sum(1 for f in special_flags if f.severity == "critical"),
            "warning_flag_count": sum(1 for f in special_flags if f.severity == "warning"),
            "red_flags": special_flags,
            "exemptions_applied": [f"第 0 層產業分流：{profile.track_label}，已自動跳過一般製造/服務業體質評分與 Z-Score。"],
            "dimensions": [],
            "emily_raw_passed": 0,
            "emily_adjusted_passed": 0,
            "emily_checklist": [],
            "business_quadrant": {"label": "特殊產業軌道", "op_margin_pct": latest_dupont.operating_margin_pct, "asset_turnover": latest_dupont.asset_turnover},
            "dupont_annual": dupont_rows,
            "profitability_annual": prof_annual,
            "profitability_quarterly": prof_quarterly,
            "cashflow_annual": cashflow_rows,
            "turnover_annual": turnover_rows,
            "revenue_monthly": rev_schema_rows,
            "governance": governance,
        }

    red_flags: list[RedFlagItem] = []
    exemptions_applied: list[str] = []

    hist_5y_turn = [r for r in turnover_rows[:-1]][-5:] if len(turnover_rows) > 1 else turnover_rows
    hist_5y_recs = annual_recs[-5:]

    ttm_ni = ttm.get("parent_net_income") if ttm else None
    neg_ccc_exempt = (
        latest_turn.current_ratio_pct is not None
        and latest_turn.current_ratio_pct < 100.0
        and ttm_ni is not None and ttm_ni > 0
        and latest_turn.ccc_days is not None and latest_turn.ccc_days < 0
    )
    if neg_ccc_exempt:
        exemptions_applied.append(
            f"負 CCC 現金牛豁免（統一超模式）：流動比率雖為 {latest_turn.current_ratio_pct:.1f}% (<100%)，但獲利為正且 CCC 為 {latest_turn.ccc_days:.1f} 天（先收現金、晚付貨款），不列為償債地雷。"
        )

    ap_val = (ttm.get("payables") or 0.0) if ttm else 0.0
    tl_val = (ttm.get("total_liabilities") or 0.0) if ttm else 0.0
    ap_share = (ap_val / tl_val * 100.0) if tl_val > 0 else 0.0
    int_cov_ok = latest_turn.interest_coverage is None or latest_turn.interest_coverage >= 3.0
    high_turnover_debt_exempt = (
        latest_turn.debt_ratio_pct is not None
        and latest_turn.debt_ratio_pct >= 50.0
        and (ap_share >= 30.0 or profile.track == "high_turnover")
        and int_cov_ok
    )
    if high_turnover_debt_exempt:
        exemptions_applied.append(
            f"高周轉/應付帳款結構豁免（鴻海模式）：負債比雖為 {latest_turn.debt_ratio_pct:.1f}% (≥50%)，但應付帳款佔總負債 {ap_share:.1f}% 且利息保障倍數安全，屬供應鏈商業信用而非銀行借款危機。"
        )

    if (latest_turn.z_score is not None and latest_turn.z_score < 1.81) or (
        latest_turn.z_double_prime is not None and latest_turn.z_double_prime < 1.1
    ):
        red_flags.append(
            RedFlagItem(
                code="Z_SCORE_DANGER",
                title="破產預警模型進入危險區（Z / Z''）",
                severity="critical",
                value_display=f"Z={latest_turn.z_score}, Z''={latest_turn.z_double_prime}",
                threshold_display="Z ≥ 1.81 且 Z'' ≥ 1.1",
                description="Z 值或剔除週轉率扭曲的 Z'' 值跌破安全警戒線，需高度警覺財務結構與償債壓力（光洋科模式）。",
            )
        )

    if latest_turn.interest_coverage is not None:
        if latest_turn.interest_coverage < 3.0:
            red_flags.append(
                RedFlagItem(
                    code="INT_COV_CRITICAL",
                    title="利息保障倍數低於銀行聯貸紅線",
                    severity="critical",
                    value_display=f"{latest_turn.interest_coverage:.2f} 倍",
                    threshold_display="≥ 3.0 倍（建議 ≥ 5 倍）",
                    description="獲利相對於利息費用不足 3 倍，實務上易觸發銀行抽銀根或聯貸違約條款。",
                )
            )
        elif latest_turn.interest_coverage < 5.0:
            red_flags.append(
                RedFlagItem(
                    code="INT_COV_WARN",
                    title="利息保障倍數偏低",
                    severity="warning",
                    value_display=f"{latest_turn.interest_coverage:.2f} 倍",
                    threshold_display="≥ 5.0 倍",
                    description="利息覆蓋能力低於艾蜜莉標準（5 倍），升息或獲利波動時壓力較大。",
                )
            )

    cum_ocf_5y = sum(r["ocf"] for r in hist_5y_recs if r.get("ocf") is not None)
    cum_ni_5y = sum((r.get("parent_net_income") or r.get("net_income") or 0.0) for r in hist_5y_recs)
    cum_ocf_ni_5y = (cum_ocf_5y / cum_ni_5y * 100.0) if cum_ni_5y > 0 else None

    if ttm_ni is not None and ttm_ni > 0 and ttm and ttm.get("ocf") is not None and ttm["ocf"] < 0:
        red_flags.append(
            RedFlagItem(
                code="FAKE_PROFIT_OCF_NEG",
                title="帳面賺錢但營業現金流為負（盈餘含金量紅旗）",
                severity="critical",
                value_display=f"TTM 淨利 {_billions(ttm_ni)} 億 / OCF {_billions(ttm['ocf'])} 億",
                threshold_display="OCF > 0 且 OCF/淨利 ≥ 50%",
                description="《看財報不抓狂》經典昇陽科模式：稅後賺錢但未收回真現金，合理懷疑塞貨或應收/存貨異常積壓。",
            )
        )
    elif cum_ocf_ni_5y is not None and cum_ocf_ni_5y < 50.0:
        red_flags.append(
            RedFlagItem(
                code="LOW_CUM_OCF_QUALITY",
                title="近 5 年累積盈餘含金量過低",
                severity="warning",
                value_display=f"{cum_ocf_ni_5y:.1f}%",
                threshold_display="≥ 50%（佳 > 100%）",
                description="過去 5 年累計營業現金流不及稅後淨利一半，盈餘品質偏弱。",
            )
        )

    ar_inv = ((ttm.get("receivables") or 0.0) + (ttm.get("inventories") or 0.0)) if ttm else 0.0
    ttm_rev = ttm.get("revenue") if ttm else None
    bloat_ratio = (ar_inv / ttm_rev * 100.0) if (ttm_rev and ttm_rev > 0) else None
    avg_dso_5y = pd.Series([r.dso_days for r in hist_5y_turn if r.dso_days is not None]).mean()
    avg_dio_5y = pd.Series([r.dio_days for r in hist_5y_turn if r.dio_days is not None]).mean()
    dso_jump = (
        latest_turn.dso_days is not None and pd.notna(avg_dso_5y) and avg_dso_5y > 0
        and (latest_turn.dso_days - avg_dso_5y) / avg_dso_5y > 0.15
    )
    dio_jump = (
        latest_turn.dio_days is not None and pd.notna(avg_dio_5y) and avg_dio_5y > 0
        and (latest_turn.dio_days - avg_dio_5y) / avg_dio_5y > 0.15
    )
    if bloat_ratio is not None and bloat_ratio >= 30.0 and (dso_jump or dio_jump):
        red_flags.append(
            RedFlagItem(
                code="BLOAT_AND_TURNOVER",
                title="營收灌水疑慮且收現/銷貨天數同步惡化",
                severity="critical",
                value_display=f"灌水比 {bloat_ratio:.1f}% / DSO={latest_turn.dso_days}天 / DIO={latest_turn.dio_days}天",
                threshold_display="灌水比 < 30% 且天數不顯著攀升",
                description="應收帳款與存貨占營收逾 30%，且週轉天數比 5 年均值拉長逾 15%（力成/宏達電預警模式）。",
            )
        )

    if not q_is.empty and len(q_is) >= 2:
        last_ops = q_is["operating_income"].dropna().tail(3)
        neg_streak = 0
        for v in reversed(list(last_ops)):
            if v < 0:
                neg_streak += 1
            else:
                break
        if neg_streak >= 2:
            red_flags.append(
                RedFlagItem(
                    code="CORE_OP_LOSS_STREAK",
                    title="本業營業利益連續虧損",
                    severity="critical",
                    value_display=f"連續 {neg_streak} 季虧損",
                    threshold_display="本業穩定獲利",
                    description="本業連續多季虧損，符合艾蜜莉「真地雷／體質壞了」警戒徵兆。",
                )
            )

    if latest_dupont.non_op_ratio is not None:
        if latest_dupont.non_op_ratio > 1.5:
            red_flags.append(
                RedFlagItem(
                    code="NON_OP_INFLATED",
                    title="獲利高度仰賴業外灌水（業外貢獻比過高）",
                    severity="warning",
                    value_display=f"{latest_dupont.non_op_ratio:.2f} 倍",
                    threshold_display="0.8 ~ 1.2（越近 1 越好）",
                    description="稅前淨利大幅高於營業利益，估價前務必確認並扣除一次性處分或業外收益（防假低本益比）。",
                )
            )
        elif latest_dupont.non_op_ratio < 0.7:
            red_flags.append(
                RedFlagItem(
                    code="NON_OP_DRAG",
                    title="業外虧損嚴重拖累本業獲利",
                    severity="warning",
                    value_display=f"{latest_dupont.non_op_ratio:.2f} 倍",
                    threshold_display="0.8 ~ 1.2",
                    description="須檢視財報附註確認屬短期匯損/評價波動（假地雷），或轉投資長期失血（如鴻海認列夏普）。",
                )
            )

    if (
        latest_prof.consolidated_net_margin_pct is not None
        and latest_prof.parent_net_margin_pct is not None
        and (latest_prof.consolidated_net_margin_pct - latest_prof.parent_net_margin_pct) >= 3.0
    ):
        diff_nc = latest_prof.consolidated_net_margin_pct - latest_prof.parent_net_margin_pct
        red_flags.append(
            RedFlagItem(
                code="NCI_DILUTION",
                title="非控制權益占比高，合併淨利率大於母公司實質淨利率",
                severity="info",
                value_display=f"合併 {latest_prof.consolidated_net_margin_pct:.1f}% vs 母公司 {latest_prof.parent_net_margin_pct:.1f}%（差 {diff_nc:.1f}%）",
                threshold_display="差額 < 3%",
                description="《看財報不抓狂》葡萄王/葡眾提醒：高獲利子公司若未 100% 持股，分析必須看「歸屬母公司淨利」。",
            )
        )

    cum_fcf_5y = sum(r["free_cash_flow"] for r in hist_5y_recs if r.get("free_cash_flow") is not None)
    recent_5_years = [int(r["period"]) for r in hist_5y_recs]
    paid_cash_recently = any(div_by_year.get(y, {}).get("cash", 0.0) > 0 for y in recent_5_years)
    if hist_5y_recs and cum_fcf_5y < 0 and paid_cash_recently:
        red_flags.append(
            RedFlagItem(
                code="NEGATIVE_FCF_DIVIDEND",
                title="近 5 年累積自由現金流為負卻仍配發現金股息",
                severity="warning",
                value_display=f"5年累積 FCF {_billions(cum_fcf_5y)} 億",
                threshold_display="5年累積 FCF > 0",
                description="賺的現金不足以支應資本支出，仍借債或靠增資硬發股利（注意「給你1毛、要回1塊」風險）。",
            )
        )

    cap_inflation_pct = None
    if len(annual_recs) >= 5:
        c_old = annual_recs[-5].get("capital_stock")
        c_new = (ttm.get("capital_stock") if ttm else None) or annual_recs[-1].get("capital_stock")
        if c_old and c_old > 0 and c_new is not None:
            cap_inflation_pct = (c_new - c_old) / c_old * 100.0
            if cap_inflation_pct >= 20.0:
                red_flags.append(
                    RedFlagItem(
                        code="CAPITAL_INFLATION",
                        title="近 5 年股本膨脹比率過高（印股票換鈔票風險）",
                        severity="warning",
                        value_display=f"+{cap_inflation_pct:.1f}%",
                        threshold_display="< 20%",
                        description="頻繁現金增資、配股或可轉債稀釋股本，若獲利未同步放大將壓抑長期 EPS。",
                    )
                )

    if dir_pledge is not None and dir_pledge > 33.0:
        red_flags.append(
            RedFlagItem(
                code="DIRECTOR_HIGH_PLEDGE",
                title="董監事股票質押比超過 33%（嚴格紅線）",
                severity="critical",
                value_display=f"{dir_pledge:.1f}%",
                threshold_display="< 33%",
                description="依艾蜜莉原則：董監設質比率過高屬於嚴格不放寬的治理風險，須注意大股東財務槓桿。",
            )
        )

    ppe_vals = [r.fixed_asset_turnover for r in cashflow_rows if r.fixed_asset_turnover is not None]
    if len(ppe_vals) >= 4:
        if ppe_vals[-1] < ppe_vals[-2] < ppe_vals[-3] and ppe_vals[-1] < 0.7 * ppe_vals[0]:
            red_flags.append(
                RedFlagItem(
                    code="PPE_TURNOVER_DROP",
                    title="固定資產週轉率連續下滑（擴廠折舊反噬警訊）",
                    severity="warning",
                    value_display=f"{ppe_vals[-3]:.2f} → {ppe_vals[-2]:.2f} → {ppe_vals[-1]:.2f}",
                    threshold_display="趨勢持平或上升",
                    description="《看財報不抓狂》茂迪警示：設備投資後營收未等比跟上，小心產能利用率低落與折舊壓垮毛利率。",
                )
            )

    score_a = 0.0
    a_details: list[dict[str, Any]] = []
    profit_years = sum(1 for r in annual_recs[-10:] if (r.get("eps") or 0) > 0)
    years_checked = len(annual_recs[-10:])
    roe_5y = [r.roe_pct for r in dupont_rows[:-1] if r.roe_pct is not None][-5:]
    roe_gt5_cnt = sum(1 for x in roe_5y if x > 5.0)
    roe_gt10_cnt = sum(1 for x in roe_5y if x > 10.0)

    if years_checked > 0:
        win_rate = profit_years / years_checked
        pts_profit_yrs = 25.0 if profit_years >= max(1, years_checked - 1) else round(25.0 * win_rate, 1)
    else:
        pts_profit_yrs = 0.0
    score_a += pts_profit_yrs
    a_details.append({"指標": f"近 {years_checked} 年賺錢年數", "數值": f"{profit_years}/{years_checked} 年", "基準": "至少 9/10 年"})

    if roe_5y:
        if roe_gt10_cnt >= min(4, len(roe_5y)):
            pts_roe = 25.0
        elif roe_gt5_cnt == len(roe_5y):
            pts_roe = 20.0
        else:
            pts_roe = round(20.0 * (roe_gt5_cnt / len(roe_5y)), 1)
    else:
        pts_roe = 0.0
    score_a += pts_roe
    a_details.append({"指標": "TTM ROE / 近5年>5%年數", "數值": f"{latest_dupont.roe_pct}% ({roe_gt5_cnt}/{len(roe_5y)}年)", "基準": "近5年皆>5%（佳>10%）"})

    pts_dupont = 0.0
    nop = latest_dupont.non_op_ratio
    if nop is not None:
        if 0.85 <= nop <= 1.20:
            pts_dupont += 15.0
        elif 0.70 <= nop <= 1.40:
            pts_dupont += 10.0
        else:
            pts_dupont += 3.0
    tb = latest_dupont.tax_burden
    if tb is not None:
        if 0.70 <= tb <= 0.95:
            pts_dupont += 10.0
        elif 0.60 <= tb <= 1.00:
            pts_dupont += 6.0
        else:
            pts_dupont += 2.0
    score_a += pts_dupont
    a_details.append({"指標": "5階層杜邦（業外比 / 稅賦比）", "數值": f"{nop} / {tb}", "基準": "業外比≈1 / 稅賦比 0.75~0.9"})

    opm = latest_dupont.operating_margin_pct
    at = latest_dupont.asset_turnover
    if opm is not None and at is not None:
        high_margin = opm >= 10.0
        high_turn = at >= 0.8
        if high_margin and high_turn:
            quad = "厚利多銷（夢幻護城河型）"
            pts_quad = 15.0
        elif (not high_margin) and high_turn:
            quad = "薄利多銷（規模與效率型）"
            pts_quad = 12.0
        elif high_margin and (not high_turn):
            quad = "厚利少銷（重資本／利基品牌型）"
            pts_quad = 12.0
        else:
            quad = "薄利低銷（紅色警戒象限）" if opm < 5.0 else "中低利潤／中低周轉"
            pts_quad = 4.0 if opm < 5.0 else 8.0
    else:
        quad = "資料不足"
        pts_quad = 0.0

    pts_3c = 5.0
    tri_note = "資料不足"
    if len(prof_quarterly) >= 5:
        q_cur = prof_quarterly[-1]
        q_prev = prof_quarterly[-2]
        q_yoy = prof_quarterly[-5]
        opm_series = [q.operating_margin_pct for q in prof_quarterly[:-1] if q.operating_margin_pct is not None]
        avg_opm_8q = sum(opm_series) / len(opm_series) if opm_series else None
        if q_cur.operating_margin_pct is not None:
            beats = 0
            if q_prev.operating_margin_pct is not None and q_cur.operating_margin_pct >= q_prev.operating_margin_pct:
                beats += 1
            if q_yoy.operating_margin_pct is not None and q_cur.operating_margin_pct >= q_yoy.operating_margin_pct:
                beats += 1
            if avg_opm_8q is not None and q_cur.operating_margin_pct >= avg_opm_8q:
                beats += 1
            pts_3c = round(10.0 * (beats / 3.0), 1)
            tri_note = f"最新季營益率勝出 {beats}/3 項基準 (QoQ/YoY/8Q均)"
    score_a += pts_quad + pts_3c
    a_details.append({"指標": "商業模式四象限", "數值": quad, "基準": "避開薄利低銷 (<5%)"})
    a_details.append({"指標": "近季獲利三比法則", "數值": tri_note, "基準": "不低於 QoQ/YoY/8Q均"})

    score_b = 0.0
    b_details: list[dict[str, Any]] = []
    pts_ocf = 0.0
    if ttm and ttm.get("ocf") is not None and ttm["ocf"] > 0:
        pts_ocf += 15.0
    if cum_ocf_ni_5y is not None:
        if cum_ocf_ni_5y >= 100.0:
            pts_ocf += 25.0
        elif cum_ocf_ni_5y >= 70.0:
            pts_ocf += 18.0
        elif cum_ocf_ni_5y >= 50.0:
            pts_ocf += 12.0
    score_b += pts_ocf
    b_details.append({"指標": "5年累積 OCF / 稅後淨利", "數值": f"{_rnd(cum_ocf_ni_5y, 1)}%", "基準": "> 100% 優 / ≥ 50% 可"})

    cum_fcf_ni_5y = (cum_fcf_5y / cum_ni_5y * 100.0) if (cum_ni_5y > 0 and hist_5y_recs) else None
    pts_fcf = 0.0
    if hist_5y_recs:
        if cum_fcf_5y > 0:
            pts_fcf = 30.0 if (cum_fcf_ni_5y is not None and cum_fcf_ni_5y >= 40.0) else 22.0
        elif ttm and ttm.get("free_cash_flow") is not None and ttm["free_cash_flow"] > 0:
            pts_fcf = 10.0
    score_b += pts_fcf
    b_details.append({"指標": "5年累積自由現金流", "數值": f"{_billions(cum_fcf_5y)} 億 ({_rnd(cum_fcf_ni_5y,1)}%)", "基準": "> 0"})

    reinvest_ratio = None
    if len(annual_recs) >= 4:
        nc_latest = (ttm.get("noncurrent_assets") if ttm else None) or annual_recs[-1].get("noncurrent_assets")
        nc_prev = annual_recs[-2].get("noncurrent_assets") if len(annual_recs) >= 2 else None
        ni_4y = sum((r.get("net_income") or 0.0) for r in annual_recs[-4:])
        if nc_latest is not None and nc_prev is not None and ni_4y > 0:
            reinvest_ratio = (nc_latest - nc_prev) / ni_4y * 100.0
    pts_reinv = 15.0 if (reinvest_ratio is not None and reinvest_ratio < 200.0) else (8.0 if reinvest_ratio is None else 0.0)
    score_b += pts_reinv
    b_details.append({"指標": "盈餘再投資比率", "數值": f"{_rnd(reinvest_ratio, 1)}%" if reinvest_ratio is not None else "N/A", "基準": "< 200%"})

    pts_ppe = 0.0
    ppe_now = latest_cf.fixed_asset_turnover
    if ppe_now is not None:
        if ppe_now >= 1.0:
            pts_ppe += 10.0
        elif ppe_now >= 0.5:
            pts_ppe += 6.0
        else:
            pts_ppe += 2.0
    if latest_cf.fcf_fin_billion is not None and latest_cf.fcf_fin_billion <= 0:
        pts_ppe += 5.0
    score_b += pts_ppe
    b_details.append({"指標": "固定資產週轉率 / 理財現金流", "數值": f"{ppe_now} 次 / {latest_cf.fcf_fin_billion} 億", "基準": "> 1 次 / 理財常態≤0"})

    score_c = 0.0
    c_details: list[dict[str, Any]] = []
    c_exemptions: list[str] = []
    if neg_ccc_exempt:
        c_exemptions.append("負 CCC 現金牛豁免（流動比不扣分）")
    if high_turnover_debt_exempt:
        c_exemptions.append("應付帳款/高周轉產業負債比豁免")

    pts_ccc = 15.0
    avg_ccc_5y = pd.Series([r.ccc_days for r in hist_5y_turn if r.ccc_days is not None]).mean()
    if latest_turn.ccc_days is not None:
        if latest_turn.ccc_days < 0:
            pts_ccc = 30.0
        elif pd.notna(avg_ccc_5y) and latest_turn.ccc_days <= avg_ccc_5y * 1.1:
            pts_ccc = 24.0
        elif not dso_jump and not dio_jump:
            pts_ccc = 18.0
        else:
            pts_ccc = 6.0
    score_c += pts_ccc
    c_details.append({"指標": "CCC 現金轉換循環", "數值": f"{latest_turn.ccc_days} 天 (5年均 {_rnd(float(avg_ccc_5y),1) if pd.notna(avg_ccc_5y) else 'N/A'})", "基準": "越短/負數越佳，不顯著拉長"})

    pts_debt = 0.0
    dr = latest_turn.debt_ratio_pct
    if dr is not None:
        if dr < 50.0:
            pts_debt = 25.0
        elif high_turnover_debt_exempt:
            pts_debt = 20.0
        elif dr < 65.0:
            pts_debt = 12.0
        else:
            pts_debt = 3.0
    score_c += pts_debt
    c_details.append({"指標": "負債比率 / 自有資本率", "數值": f"{dr}% / {latest_turn.equity_ratio_pct}%", "基準": "負債比 < 50%（代工/應付帳款結構可豁免）"})

    pts_liq = 0.0
    cr = latest_turn.current_ratio_pct
    qr = latest_turn.quick_ratio_pct
    if neg_ccc_exempt:
        pts_liq = 20.0
    elif cr is not None:
        if cr >= 200.0 and (qr is None or qr >= 100.0):
            pts_liq = 20.0
        elif cr >= 100.0 and (qr is None or qr >= 100.0):
            pts_liq = 16.0
        elif cr >= 100.0:
            pts_liq = 10.0
    score_c += pts_liq
    c_details.append({"指標": "流動比率 / 速動比率", "數值": f"{cr}% / {qr}%", "基準": "流動>100%(佳>200%) / 速動>100%"})

    pts_z = 0.0
    ic = latest_turn.interest_coverage
    if ic is None or ic >= 5.0:
        pts_z += 10.0
    elif ic >= 3.0:
        pts_z += 5.0

    z1, z2 = latest_turn.z_score, latest_turn.z_double_prime
    if z1 is not None and z2 is not None:
        if z1 > 2.99 and z2 > 2.6:
            pts_z += 15.0
        elif z1 >= 1.81 and z2 >= 1.1:
            pts_z += 9.0
    score_c += pts_z
    c_details.append({"指標": "雙 Z 破產模型 / 利息保障倍數", "數值": f"Z={z1}, Z''={z2} / {ic if ic is not None else '無利息負債'}", "基準": "Z>2.99, Z''>2.6 / ≥5倍"})

    score_d = 0.0
    d_details: list[dict[str, Any]] = []
    latest_rev = monthly_rev[-1] if monthly_rev else None
    latest_non_jan = next((r for r in reversed(monthly_rev) if not r["is_cny_jan"]), latest_rev)

    pts_ma_rev = 15.0
    if latest_rev and latest_rev["ma_diff_billion"] is not None:
        if latest_rev["ma_diff_billion"] > 0:
            pts_ma_rev = 35.0
        elif latest_rev["ma3_billion"] and latest_rev["ma12_billion"] and latest_rev["ma_diff_billion"] > -0.05 * latest_rev["ma12_billion"]:
            pts_ma_rev = 20.0
        else:
            pts_ma_rev = 8.0
    score_d += pts_ma_rev
    d_details.append(
        {
            "指標": "月營收 3M vs 12M 均線",
            "數值": f"{latest_rev['ma3_billion']}億 vs {latest_rev['ma12_billion']}億" if latest_rev else "N/A",
            "基準": "3M 均線 ≥ 12M 均線（黃金交叉/旺季動能）",
        }
    )

    pts_ytd_rev = 15.0
    ytd_yoy = latest_non_jan.get("ytd_yoy_pct") if latest_non_jan else None
    if ytd_yoy is not None:
        if ytd_yoy >= 10.0:
            pts_ytd_rev = 35.0
        elif ytd_yoy > 0:
            pts_ytd_rev = 26.0
        elif ytd_yoy > -10.0:
            pts_ytd_rev = 12.0
        else:
            pts_ytd_rev = 4.0
    score_d += pts_ytd_rev
    cny_note = "（1月受春節干擾，看前一完整累計月）" if (latest_rev and latest_rev["is_cny_jan"]) else ""
    d_details.append({"指標": "累計營收 YoY%" + cny_note, "數值": f"{ytd_yoy}%" if ytd_yoy is not None else "N/A", "基準": "> 0%（佳 ≥ 10%）"})

    pts_cat = 15.0
    gm_rising_2q = False
    if len(prof_quarterly) >= 3:
        gms = [q.gross_margin_pct for q in prof_quarterly[-3:]]
        if all(x is not None for x in gms) and gms[2] > gms[1] > gms[0]:
            gm_rising_2q = True
            pts_cat = 25.0
    diverge_note = "正常同步"
    if latest_prof.eps_yoy_pct is not None and latest_prof.parent_net_income_yoy_pct is not None:
        if abs(latest_prof.eps_yoy_pct - latest_prof.parent_net_income_yoy_pct) >= 15.0:
            diverge_note = f"注意股本變動差（EPS YoY {latest_prof.eps_yoy_pct}% vs 淨利 YoY {latest_prof.parent_net_income_yoy_pct}%）"
    if cap_inflation_pct is None or cap_inflation_pct < 20.0:
        pts_cat = min(30.0, pts_cat + 5.0)
    score_d += pts_cat
    d_details.append({"指標": "毛利率連2季上升催化", "數值": "是（財報驚喜訊號）" if gm_rising_2q else "否", "基準": "連2季上升為結構轉強"})
    d_details.append({"指標": "真實獲利 vs 股數變動核對", "數值": diverge_note, "基準": "防減資假成長/配股假衰退"})

    score_e = 0.0
    e_details: list[dict[str, Any]] = []
    if combined_hold is not None:
        pts_hold = 35.0 if combined_hold >= 33.0 else round(35.0 * (combined_hold / 33.0), 1)
    else:
        pts_hold = 18.0
    score_e += pts_hold
    e_details.append({"指標": "董監 + 外資持股合計", "數值": f"{combined_hold}%" if combined_hold is not None else "N/A", "基準": "> 33%"})

    if dir_pledge is not None:
        if dir_pledge == 0:
            pts_pledge = 35.0
        elif dir_pledge < 15.0:
            pts_pledge = 30.0
        elif dir_pledge < 33.0:
            pts_pledge = 22.0
        else:
            pts_pledge = 0.0
    else:
        pts_pledge = 18.0
    score_e += pts_pledge
    e_details.append({"指標": "董監事股票質押比", "數值": f"{dir_pledge}%" if dir_pledge is not None else "N/A", "基準": "< 33%（越低越好）"})

    pts_inst = 15.0
    if inst_20d is not None and inst_60d is not None:
        if inst_20d > 0 and inst_60d > 0:
            pts_inst = 30.0
        elif inst_20d > 0 or inst_60d > 0:
            pts_inst = 22.0
        else:
            pts_inst = 10.0
    score_e += pts_inst
    e_details.append(
        {
            "指標": "三大法人近 20 / 60 日動向",
            "數值": f"{int(inst_20d/1000):+,}張 / {int(inst_60d/1000):+,}張" if inst_20d is not None else "N/A",
            "基準": "買超為加分",
        }
    )
    if (
        dir_hold is not None and dir_hold < 10.0
        and latest_turn.equity_ratio_pct is not None and latest_turn.equity_ratio_pct > 65.0
    ):
        red_flags.append(
            RedFlagItem(
                code="TAKEOVER_TARGET_WARN",
                title="低董監持股＋高自有資本（潛在被併購標的提醒）",
                severity="info",
                value_display=f"董監持股 {dir_hold}% / 自有資本率 {latest_turn.equity_ratio_pct}%",
                threshold_display="董監適度持股",
                description="《看財報不抓狂》矽品模式：財務過度保守且經營者持股偏低，易受外部併購狙擊。",
            )
        )

    w_cfg = STYLE_WEIGHTS.get(style, STYLE_WEIGHTS["balanced"])
    weights = {
        "A_profitability": (custom_weights or {}).get("A_profitability", w_cfg["A_profitability"]),
        "B_cashflow": (custom_weights or {}).get("B_cashflow", w_cfg["B_cashflow"]),
        "C_structure": (custom_weights or {}).get("C_structure", w_cfg["C_structure"]),
        "D_momentum": (custom_weights or {}).get("D_momentum", w_cfg["D_momentum"]),
        "E_governance": (custom_weights or {}).get("E_governance", w_cfg["E_governance"]),
    }
    w_sum = sum(weights.values()) or 100.0
    norm_w = {k: v / w_sum * 100.0 for k, v in weights.items()}

    dims = [
        DimensionScore(
            key="A_profitability",
            name="A. 獲利能力與商業模式",
            score=round(score_a, 1),
            weight=round(norm_w["A_profitability"], 1),
            weighted_contribution=round(score_a * norm_w["A_profitability"] / 100.0, 2),
            summary=f"5階層杜邦 ROE={latest_dupont.roe_pct}%、{quad}",
            details=a_details,
        ),
        DimensionScore(
            key="B_cashflow",
            name="B. 現金流品質與資本效率",
            score=round(score_b, 1),
            weight=round(norm_w["B_cashflow"], 1),
            weighted_contribution=round(score_b * norm_w["B_cashflow"] / 100.0, 2),
            summary=f"5年累積 OCF/NI={_rnd(cum_ocf_ni_5y, 1)}%、累積 FCF={_billions(cum_fcf_5y)}億",
            details=b_details,
        ),
        DimensionScore(
            key="C_structure",
            name="C. 營運週轉與財務結構",
            score=round(score_c, 1),
            weight=round(norm_w["C_structure"], 1),
            weighted_contribution=round(score_c * norm_w["C_structure"] / 100.0, 2),
            summary=f"CCC={latest_turn.ccc_days}天、負債比={latest_turn.debt_ratio_pct}%、Z''={latest_turn.z_double_prime}",
            details=c_details,
            exemptions=c_exemptions,
        ),
        DimensionScore(
            key="D_momentum",
            name="D. 營收動能與真實成長",
            score=round(score_d, 1),
            weight=round(norm_w["D_momentum"], 1),
            weighted_contribution=round(score_d * norm_w["D_momentum"] / 100.0, 2),
            summary=f"累計營收 YoY={ytd_yoy}%、毛利連2季升={'是' if gm_rising_2q else '否'}",
            details=d_details,
        ),
        DimensionScore(
            key="E_governance",
            name="E. 公司治理與籌碼底氣",
            score=round(score_e, 1),
            weight=round(norm_w["E_governance"], 1),
            weighted_contribution=round(score_e * norm_w["E_governance"] / 100.0, 2),
            summary=f"董監+外資={combined_hold}%、質押比={dir_pledge}%",
            details=e_details,
        ),
    ]

    total_score = round(sum(d.weighted_contribution for d in dims), 1)
    critical_cnt = sum(1 for f in red_flags if f.severity == "critical")
    warning_cnt = sum(1 for f in red_flags if f.severity == "warning")

    if total_score >= 80:
        grade, grade_label = "A", "A 優質體質"
    elif total_score >= 65:
        grade, grade_label = "B", "B 穩健良好"
    elif total_score >= 50:
        grade, grade_label = "C", "C 尚可觀察"
    else:
        grade, grade_label = "D", "D 警戒偏弱"

    if critical_cnt > 0:
        grade_label += f"（含 {critical_cnt} 項重大紅旗須覆核）"

    core_income_ratio = None
    if ttm and ttm.get("operating_income") is not None and ttm.get("pretax_income") is not None:
        if ttm["pretax_income"] > 0:
            core_income_ratio = ttm["operating_income"] / ttm["pretax_income"] * 100.0

    non_op_loss_ratio = 0.0
    item5_pass = True
    if ttm:
        nop_v = ttm.get("non_op_income")
        p_ni_v = ttm.get("net_income")
        if p_ni_v is not None and p_ni_v <= 0:
            non_op_loss_ratio = 100.0
            item5_pass = False
        elif nop_v is not None and nop_v < 0 and p_ni_v and p_ni_v > 0:
            non_op_loss_ratio = abs(nop_v) / p_ni_v * 100.0
            item5_pass = non_op_loss_ratio < 20.0

    recent_10_years = [int(r["period"]) for r in annual_recs[-10:]]
    div_years_cnt = sum(
        1 for y in recent_10_years
        if (div_by_year.get(y, {}).get("cash", 0.0) + div_by_year.get(y, {}).get("stock", 0.0)) > 0
    )

    item1_raw = profit_years >= max(1, years_checked - 1) if years_checked > 0 else False
    item2_raw = (reinvest_ratio is None or reinvest_ratio < 200.0) and (profile.stock_id not in FOUR_TRAGIC_STOCKS)
    item3_raw = (
        (profile.listing_years is None or profile.listing_years >= 7.0)
        and (profile.capital_billion is None or profile.capital_billion > 50.0)
        and (profile.book_value_per_share is None or profile.book_value_per_share > 15.0)
    )
    item4_raw = core_income_ratio is not None and (80.0 < core_income_ratio <= 125.0)
    item5_raw = item5_pass
    item6_raw = bloat_ratio is not None and bloat_ratio < 30.0
    item6_adj = item6_raw or (bloat_ratio is not None and bloat_ratio <= 32.0 and not dso_jump and not dio_jump)
    item7_raw = (
        (ttm is not None and (ttm.get("ocf") or -1) > 0)
        and (ttm is not None and (ttm.get("free_cash_flow") or -1) > 0)
        and (div_years_cnt >= max(1, len(recent_10_years) - 2))
    )
    item8_raw = (
        (latest_turn.debt_ratio_pct is not None and latest_turn.debt_ratio_pct < 50.0)
        and (latest_turn.current_ratio_pct is not None and latest_turn.current_ratio_pct > 100.0)
        and (latest_turn.quick_ratio_pct is not None and latest_turn.quick_ratio_pct > 100.0)
        and (latest_turn.interest_coverage is None or latest_turn.interest_coverage >= 5.0)
        and (latest_turn.z_score is None or latest_turn.z_score > 1.81)
    )
    debt_ok_adj = (latest_turn.debt_ratio_pct is not None and latest_turn.debt_ratio_pct < 50.0) or high_turnover_debt_exempt
    liq_ok_adj = (
        (latest_turn.current_ratio_pct is not None and latest_turn.current_ratio_pct > 100.0 and (latest_turn.quick_ratio_pct is None or latest_turn.quick_ratio_pct > 100.0))
        or neg_ccc_exempt
    )
    ic_ok_adj = latest_turn.interest_coverage is None or latest_turn.interest_coverage >= 3.0
    z_ok_adj = latest_turn.z_score is None or latest_turn.z_score > 1.81
    item8_adj = debt_ok_adj and liq_ok_adj and ic_ok_adj and z_ok_adj

    item9_raw = cap_inflation_pct is None or cap_inflation_pct < 20.0
    item10_raw = (
        (combined_hold is None or combined_hold > 33.0)
        and (dir_pledge is None or dir_pledge < 33.0)
    )

    emily_rows = [
        (1, "是否年年賺錢？", item1_raw, item1_raw, [{"指標": f"近{years_checked}年獲利年數", "數值": f"{profit_years}/{years_checked}", "標準": "≥9/10年"}], ""),
        (2, "是否為燒錢慘業？", item2_raw, item2_raw, [{"指標": "盈餘再投資比率", "數值": f"{_rnd(reinvest_ratio,1)}%", "標準": "<200% 且非四大慘業"}], ""),
        (3, "是否體質幼弱？", item3_raw, item3_raw, [
            {"指標": "上市年數", "數值": f"{profile.listing_years}年", "標準": "≥7年"},
            {"指標": "股本", "數值": f"{profile.capital_billion}億", "標準": ">50億"},
            {"指標": "每股淨值", "數值": f"{profile.book_value_per_share}元", "標準": ">15元"},
        ], ""),
        (4, "是否靠副業賺錢？", item4_raw, item4_raw, [{"指標": "本業收入比率", "數值": f"{_rnd(core_income_ratio,1)}%", "標準": ">80%"}], ""),
        (5, "是否業外虧損？", item5_raw, item5_raw, [{"指標": "業外損失比率", "數值": f"{_rnd(non_op_loss_ratio,1)}%", "標準": "<20%"}], ""),
        (6, "是否營收大灌水？", item6_raw, item6_adj, [{"指標": "營收灌水比率", "數值": f"{_rnd(bloat_ratio,1)}%", "標準": "<30%"}], "僅微幅越界且週轉穩定" if (not item6_raw and item6_adj) else ""),
        (7, "是否現金斷水流？", item7_raw, item7_raw, [
            {"指標": "TTM 營業/自由現金流", "數值": f"{_billions(ttm.get('ocf')) if ttm else None} / {_billions(ttm.get('free_cash_flow')) if ttm else None} 億", "標準": ">0"},
            {"指標": "近10年配息次數", "數值": f"{div_years_cnt}/{len(recent_10_years)}年", "標準": "≥8/10年"},
        ], ""),
        (8, "是否欠錢壓力大？", item8_raw, item8_adj, [
            {"指標": "負債比 / 流動比 / 速動比", "數值": f"{latest_turn.debt_ratio_pct}% / {latest_turn.current_ratio_pct}% / {latest_turn.quick_ratio_pct}%", "標準": "<50% / >100% / >100%"},
            {"指標": "利息保障 / Z值", "數值": f"{latest_turn.interest_coverage} / {latest_turn.z_score}", "標準": "≥5倍 / >1.81"},
        ], "套用負CCC或高周轉應付帳款豁免" if (not item8_raw and item8_adj) else ""),
        (9, "是否印股票換鈔票？", item9_raw, item9_raw, [{"指標": "近5年股本膨脹比", "數值": f"{_rnd(cap_inflation_pct,1)}%", "標準": "<20%"}], ""),
        (10, "內行人是否持有？", item10_raw, item10_raw, [
            {"指標": "董監+外資持股", "數值": f"{combined_hold}%", "標準": ">33%"},
            {"指標": "董監質押比", "數值": f"{dir_pledge}%", "標準": "<33%（嚴格不放寬）"},
        ], ""),
    ]

    emily_checklist = [
        EmilyChecklistItem(
            item_no=no,
            name=nm,
            raw_passed=rp,
            adjusted_passed=ap,
            status_label="正常" if rp else ("豁免通過" if ap else "警示"),
            metrics=mets,
            note=nt,
        )
        for no, nm, rp, ap, mets, nt in emily_rows
    ]

    return {
        "profile": profile,
        "style": style,
        "style_label": w_cfg["label"],
        "total_score": total_score,
        "grade": grade,
        "grade_label": grade_label,
        "critical_flag_count": critical_cnt,
        "warning_flag_count": warning_cnt,
        "red_flags": red_flags,
        "exemptions_applied": exemptions_applied,
        "dimensions": dims,
        "emily_raw_passed": sum(1 for x in emily_checklist if x.raw_passed),
        "emily_adjusted_passed": sum(1 for x in emily_checklist if x.adjusted_passed),
        "emily_checklist": emily_checklist,
        "business_quadrant": {
            "label": quad,
            "op_margin_pct": opm,
            "asset_turnover": at,
        },
        "dupont_annual": dupont_rows,
        "profitability_annual": prof_annual,
        "profitability_quarterly": prof_quarterly,
        "cashflow_annual": cashflow_rows,
        "turnover_annual": turnover_rows,
        "revenue_monthly": rev_schema_rows,
        "governance": governance,
    }
