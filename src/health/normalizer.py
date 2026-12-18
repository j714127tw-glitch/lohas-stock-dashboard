from __future__ import annotations

from collections import defaultdict
from typing import Any

import pandas as pd


def _pivot_finmind(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """將 FinMind 長格式 (date, type, value) 轉為以 date 排序的寬格式 DataFrame。"""
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if "date" not in df.columns or "type" not in df.columns or "value" not in df.columns:
        return pd.DataFrame()
    df = df[~df["type"].astype(str).str.endswith("_per")].copy()
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    wide = df.pivot_table(index="date", columns="type", values="value", aggfunc="last")
    wide = wide.sort_index()
    wide.index = wide.index.astype(str)
    return wide


def _col(df: pd.DataFrame, *names: str) -> pd.Series:
    if df.empty:
        return pd.Series(dtype=float)
    for name in names:
        if name in df.columns:
            return pd.to_numeric(df[name], errors="coerce")
    return pd.Series(float("nan"), index=df.index, dtype=float)


def _sum_cols(df: pd.DataFrame, names: list[str]) -> pd.Series:
    if df.empty:
        return pd.Series(dtype=float)
    present = [n for n in names if n in df.columns]
    if not present:
        return pd.Series(float("nan"), index=df.index, dtype=float)
    return df[present].apply(pd.to_numeric, errors="coerce").fillna(0.0).sum(axis=1)


def _quarter_of(date_str: str) -> tuple[int, int]:
    year = int(date_str[:4])
    month = int(date_str[5:7])
    q = (month - 1) // 3 + 1
    return year, q


def deaccumulate_ytd_cashflows(cf_wide: pd.DataFrame) -> pd.DataFrame:
    """將 FinMind 年度累計 (YTD) 現金流量表還原為單季現金流量。"""
    if cf_wide.empty:
        return cf_wide.copy()
    cf_sorted = cf_wide.sort_index().copy()
    out = pd.DataFrame(index=cf_sorted.index, columns=cf_sorted.columns, dtype=float)
    prev_by_year: dict[int, tuple[int, pd.Series]] = {}
    for dt in cf_sorted.index:
        year, q = _quarter_of(dt)
        row = cf_sorted.loc[dt]
        if q == 1 or year not in prev_by_year:
            out.loc[dt] = row
        else:
            prev_q, prev_row = prev_by_year[year]
            if q > prev_q:
                out.loc[dt] = row - prev_row
            else:
                out.loc[dt] = row
        prev_by_year[year] = (q, row)
    return out


def normalize_financial_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """把原始 API bundle 轉換為乾淨、統一的財報、營收、股利、股價序列。"""
    is_raw = _pivot_finmind(bundle.get("financial_statements", []))
    bs_raw = _pivot_finmind(bundle.get("balance_sheet", []))
    cf_ytd = _pivot_finmind(bundle.get("cash_flows", []))
    cf_qtr = deaccumulate_ytd_cashflows(cf_ytd)

    q_dates = sorted(set(is_raw.index) | set(bs_raw.index))
    q_is = pd.DataFrame(index=q_dates)
    if not is_raw.empty:
        q_is["revenue"] = _col(is_raw, "Revenue").reindex(q_dates)
        q_is["cogs"] = _col(is_raw, "CostOfGoodsSold").reindex(q_dates)
        q_is["gross_profit"] = _col(is_raw, "GrossProfit").reindex(q_dates)
        q_is["opex"] = _col(is_raw, "OperatingExpenses").reindex(q_dates)
        q_is["operating_income"] = _col(is_raw, "OperatingIncome").reindex(q_dates)
        q_is["non_op_income"] = _col(is_raw, "TotalNonoperatingIncomeAndExpense").reindex(q_dates)
        q_is["pretax_income"] = _col(is_raw, "PreTaxIncome").reindex(q_dates)
        q_is["tax"] = _col(is_raw, "TAX").reindex(q_dates)
        q_is["net_income"] = _col(is_raw, "IncomeAfterTaxes", "IncomeFromContinuingOperations").reindex(q_dates)
        q_is["parent_net_income"] = _col(
            is_raw, "EquityAttributableToOwnersOfParent", "IncomeAfterTaxes"
        ).reindex(q_dates)
        q_is["non_controlling"] = _col(is_raw, "NoncontrollingInterests").reindex(q_dates)
        q_is["eps"] = _col(is_raw, "EPS").reindex(q_dates)

        missing_nop = q_is["non_op_income"].isna() & q_is["pretax_income"].notna() & q_is["operating_income"].notna()
        q_is.loc[missing_nop, "non_op_income"] = q_is.loc[missing_nop, "pretax_income"] - q_is.loc[missing_nop, "operating_income"]
        missing_cogs = q_is["cogs"].isna() & q_is["revenue"].notna() & q_is["gross_profit"].notna()
        q_is.loc[missing_cogs, "cogs"] = q_is.loc[missing_cogs, "revenue"] - q_is.loc[missing_cogs, "gross_profit"]

    q_bs = pd.DataFrame(index=q_dates)
    if not bs_raw.empty:
        q_bs["total_assets"] = _col(bs_raw, "TotalAssets").reindex(q_dates)
        q_bs["current_assets"] = _col(bs_raw, "CurrentAssets").reindex(q_dates)
        q_bs["noncurrent_assets"] = _col(bs_raw, "NoncurrentAssets").reindex(q_dates)
        q_bs["current_liabilities"] = _col(bs_raw, "CurrentLiabilities").reindex(q_dates)
        q_bs["total_liabilities"] = _col(bs_raw, "Liabilities", "TotalLiabilities").reindex(q_dates)
        q_bs["equity"] = _col(bs_raw, "Equity", "EquityAttributableToOwnersOfParent").reindex(q_dates)
        q_bs["parent_equity"] = _col(bs_raw, "EquityAttributableToOwnersOfParent", "Equity").reindex(q_dates)
        q_bs["cash"] = _col(bs_raw, "CashAndCashEquivalents").reindex(q_dates)
        q_bs["receivables"] = _sum_cols(
            bs_raw, ["AccountsReceivableNet", "AccountsReceivableDuefromRelatedPartiesNet"]
        ).reindex(q_dates)
        q_bs["inventories"] = _col(bs_raw, "Inventories").reindex(q_dates)
        q_bs["payables"] = _sum_cols(
            bs_raw, ["AccountsPayable", "AccountsPayableToRelatedParties"]
        ).reindex(q_dates)
        q_bs["ppe"] = _col(bs_raw, "PropertyPlantAndEquipment").reindex(q_dates)
        q_bs["retained_earnings"] = _col(bs_raw, "RetainedEarnings").reindex(q_dates)
        q_bs["capital_stock"] = _col(bs_raw, "CapitalStock", "OrdinaryShare").reindex(q_dates)

        missing_liab = q_bs["total_liabilities"].isna() & q_bs["total_assets"].notna() & q_bs["equity"].notna()
        q_bs.loc[missing_liab, "total_liabilities"] = q_bs.loc[missing_liab, "total_assets"] - q_bs.loc[missing_liab, "equity"]
        missing_nc = q_bs["noncurrent_assets"].isna() & q_bs["total_assets"].notna() & q_bs["current_assets"].notna()
        q_bs.loc[missing_nc, "noncurrent_assets"] = q_bs.loc[missing_nc, "total_assets"] - q_bs.loc[missing_nc, "current_assets"]

    q_cf = pd.DataFrame(index=q_dates)
    if not cf_qtr.empty:
        q_cf["ocf"] = _col(
            cf_qtr, "CashFlowsFromOperatingActivities", "NetCashInflowFromOperatingActivities"
        ).reindex(q_dates)
        q_cf["icf"] = _col(cf_qtr, "CashProvidedByInvestingActivities").reindex(q_dates)
        q_cf["fcf_fin"] = _col(cf_qtr, "CashFlowsProvidedFromFinancingActivities").reindex(q_dates)
        q_cf["capex_ppe"] = _col(cf_qtr, "PropertyAndPlantAndEquipment").reindex(q_dates).abs()
        q_cf["interest_expense"] = _col(cf_qtr, "InterestExpense", "PayTheInterest").reindex(q_dates).abs()
        q_cf["depreciation"] = _col(cf_qtr, "Depreciation").reindex(q_dates).abs()
        q_cf["free_cash_flow"] = q_cf["ocf"] + q_cf["icf"]

    price_rows = bundle.get("prices", [])
    prices_df = pd.DataFrame(price_rows)
    if not prices_df.empty:
        prices_df["date"] = pd.to_datetime(prices_df["date"])
        for c in ("open", "max", "min", "close", "Trading_Volume"):
            if c in prices_df.columns:
                prices_df[c] = pd.to_numeric(prices_df[c], errors="coerce")
        prices_df = prices_df.dropna(subset=["close"]).sort_values("date").reset_index(drop=True)
        prices_df["year"] = prices_df["date"].dt.year
        latest_price = float(prices_df["close"].iloc[-1])
        latest_price_date = prices_df["date"].iloc[-1].strftime("%Y-%m-%d")

        weekly = (
            prices_df.set_index("date")["close"]
            .resample("W-FRI")
            .last()
            .dropna()
            .to_frame()
        )
        weekly["ma60w"] = weekly["close"].rolling(60, min_periods=20).mean()
        weekly = weekly.reset_index()
        weekly["date_str"] = weekly["date"].dt.strftime("%Y-%m-%d")
    else:
        prices_df = pd.DataFrame()
        weekly = pd.DataFrame()
        latest_price = None
        latest_price_date = None

    rev_rows = bundle.get("month_revenue", [])
    rev_df = pd.DataFrame(rev_rows)
    monthly_records: list[dict[str, Any]] = []
    if not rev_df.empty:
        rev_df["revenue"] = pd.to_numeric(rev_df["revenue"], errors="coerce")
        rev_df["revenue_year"] = pd.to_numeric(rev_df["revenue_year"], errors="coerce").astype(int)
        rev_df["revenue_month"] = pd.to_numeric(rev_df["revenue_month"], errors="coerce").astype(int)
        rev_df = rev_df.dropna(subset=["revenue"]).sort_values(["revenue_year", "revenue_month"]).reset_index(drop=True)
        rev_df["ma3"] = rev_df["revenue"].rolling(3).mean()
        rev_df["ma12"] = rev_df["revenue"].rolling(12).mean()
        rev_df["ma_diff"] = rev_df["ma3"] - rev_df["ma12"]

        rev_lookup = {
            (int(r["revenue_year"]), int(r["revenue_month"])): float(r["revenue"])
            for _, r in rev_df.iterrows()
        }
        ytd_lookup: dict[tuple[int, int], float] = {}
        running_year = None
        running_sum = 0.0
        for _, r in rev_df.iterrows():
            y, m, val = int(r["revenue_year"]), int(r["revenue_month"]), float(r["revenue"])
            if running_year != y:
                running_year = y
                running_sum = 0.0
            running_sum += val
            ytd_lookup[(y, m)] = running_sum

            prev_val = rev_lookup.get((y - 1, m))
            yoy_pct = ((val - prev_val) / prev_val * 100.0) if prev_val and prev_val > 0 else None

            prev_ytd = ytd_lookup.get((y - 1, m))
            ytd_yoy_pct = ((running_sum - prev_ytd) / prev_ytd * 100.0) if prev_ytd and prev_ytd > 0 else None

            monthly_records.append(
                {
                    "date": f"{y}-{m:02d}",
                    "year": y,
                    "month": m,
                    "revenue": val,
                    "revenue_billion": round(val / 1e8, 3),
                    "ma3_billion": round(float(r["ma3"]) / 1e8, 3) if pd.notna(r["ma3"]) else None,
                    "ma12_billion": round(float(r["ma12"]) / 1e8, 3) if pd.notna(r["ma12"]) else None,
                    "ma_diff_billion": round(float(r["ma_diff"]) / 1e8, 3) if pd.notna(r["ma_diff"]) else None,
                    "yoy_pct": round(yoy_pct, 2) if yoy_pct is not None else None,
                    "ytd_yoy_pct": round(ytd_yoy_pct, 2) if ytd_yoy_pct is not None else None,
                    "is_cny_jan": m == 1,
                }
            )

    div_by_year: dict[int, dict[str, float]] = defaultdict(lambda: {"cash": 0.0, "stock": 0.0})
    for row in bundle.get("dividends", []):
        dt = str(row.get("CashExDividendTradingDate") or row.get("StockExDividendTradingDate") or row.get("date") or "")
        if len(dt) >= 4 and dt[:4].isdigit():
            yr = int(dt[:4])
        else:
            continue
        cash = float(row.get("CashEarningsDistribution") or 0.0) + float(row.get("CashStatutorySurplus") or 0.0)
        stock = float(row.get("StockEarningsDistribution") or 0.0) + float(row.get("StockStatutorySurplus") or 0.0)
        div_by_year[yr]["cash"] += cash
        div_by_year[yr]["stock"] += stock

    issued_shares = bundle.get("issued_shares")
    if not issued_shares and not q_bs.empty and "capital_stock" in q_bs.columns:
        last_cap = q_bs["capital_stock"].dropna()
        if not last_cap.empty:
            issued_shares = float(last_cap.iloc[-1]) / 10.0

    years_in_is = sorted({int(d[:4]) for d in q_is.index}) if not q_is.empty else []
    full_years: list[int] = []
    for y in years_in_is:
        qs = [d for d in q_is.index if d.startswith(f"{y}-")]
        if len(qs) == 4 and any(d.endswith("-12-31") for d in qs):
            full_years.append(y)

    annual_records: list[dict[str, Any]] = []
    for y in full_years:
        qs = [d for d in q_is.index if d.startswith(f"{y}-")]
        q_end = f"{y}-12-31"
        q_prev_end = f"{y - 1}-12-31"
        is_y = q_is.loc[qs]
        cf_y = q_cf.loc[[d for d in qs if d in q_cf.index]] if not q_cf.empty else pd.DataFrame()
        bs_end = q_bs.loc[q_end] if q_end in q_bs.index else pd.Series(dtype=float)
        bs_prev = q_bs.loc[q_prev_end] if q_prev_end in q_bs.index else pd.Series(dtype=float)

        def _avg_bs(col: str) -> float | None:
            v1 = bs_end.get(col)
            v0 = bs_prev.get(col)
            if pd.notna(v1) and pd.notna(v0):
                return float((v1 + v0) / 2.0)
            if pd.notna(v1):
                return float(v1)
            return None

        if not cf_ytd.empty and q_end in cf_ytd.index:
            ocf_val = _col(cf_ytd, "CashFlowsFromOperatingActivities", "NetCashInflowFromOperatingActivities").get(q_end)
            icf_val = _col(cf_ytd, "CashProvidedByInvestingActivities").get(q_end)
            fcf_fin_val = _col(cf_ytd, "CashFlowsProvidedFromFinancingActivities").get(q_end)
            int_val = _col(cf_ytd, "InterestExpense", "PayTheInterest").get(q_end)
            int_val = abs(float(int_val)) if pd.notna(int_val) else float(cf_y["interest_expense"].sum(min_count=1)) if not cf_y.empty else None
        else:
            ocf_val = cf_y["ocf"].sum(min_count=1) if not cf_y.empty else None
            icf_val = cf_y["icf"].sum(min_count=1) if not cf_y.empty else None
            fcf_fin_val = cf_y["fcf_fin"].sum(min_count=1) if not cf_y.empty else None
            int_val = cf_y["interest_expense"].sum(min_count=1) if not cf_y.empty else None

        py = prices_df[prices_df["year"] == y] if not prices_df.empty else pd.DataFrame()
        avg_p = float(py["close"].mean()) if not py.empty else None
        max_p = float(py["max"].max()) if not py.empty and "max" in py else (float(py["close"].max()) if not py.empty else None)
        min_p = float(py["min"].min()) if not py.empty and "min" in py else (float(py["close"].min()) if not py.empty else None)

        cap_stock = bs_end.get("capital_stock")
        yr_shares = (float(cap_stock) / 10.0) if pd.notna(cap_stock) and cap_stock > 0 else issued_shares
        avg_mcap = (avg_p * yr_shares) if (avg_p is not None and yr_shares) else None

        annual_records.append(
            {
                "period": str(y),
                "revenue": float(is_y["revenue"].sum(min_count=1)) if pd.notna(is_y["revenue"].sum(min_count=1)) else None,
                "cogs": float(is_y["cogs"].sum(min_count=1)) if pd.notna(is_y["cogs"].sum(min_count=1)) else None,
                "gross_profit": float(is_y["gross_profit"].sum(min_count=1)) if pd.notna(is_y["gross_profit"].sum(min_count=1)) else None,
                "opex": float(is_y["opex"].sum(min_count=1)) if pd.notna(is_y["opex"].sum(min_count=1)) else None,
                "operating_income": float(is_y["operating_income"].sum(min_count=1)) if pd.notna(is_y["operating_income"].sum(min_count=1)) else None,
                "non_op_income": float(is_y["non_op_income"].sum(min_count=1)) if pd.notna(is_y["non_op_income"].sum(min_count=1)) else None,
                "pretax_income": float(is_y["pretax_income"].sum(min_count=1)) if pd.notna(is_y["pretax_income"].sum(min_count=1)) else None,
                "tax": float(is_y["tax"].sum(min_count=1)) if pd.notna(is_y["tax"].sum(min_count=1)) else None,
                "net_income": float(is_y["net_income"].sum(min_count=1)) if pd.notna(is_y["net_income"].sum(min_count=1)) else None,
                "parent_net_income": float(is_y["parent_net_income"].sum(min_count=1)) if pd.notna(is_y["parent_net_income"].sum(min_count=1)) else None,
                "eps": float(is_y["eps"].sum(min_count=1)) if pd.notna(is_y["eps"].sum(min_count=1)) else None,
                "ocf": float(ocf_val) if pd.notna(ocf_val) else None,
                "icf": float(icf_val) if pd.notna(icf_val) else None,
                "fcf_fin": float(fcf_fin_val) if pd.notna(fcf_fin_val) else None,
                "free_cash_flow": float(ocf_val + icf_val) if pd.notna(ocf_val) and pd.notna(icf_val) else None,
                "interest_expense": float(int_val) if int_val is not None and pd.notna(int_val) else 0.0,
                "total_assets": float(bs_end.get("total_assets")) if pd.notna(bs_end.get("total_assets")) else None,
                "avg_assets": _avg_bs("total_assets"),
                "current_assets": float(bs_end.get("current_assets")) if pd.notna(bs_end.get("current_assets")) else None,
                "noncurrent_assets": float(bs_end.get("noncurrent_assets")) if pd.notna(bs_end.get("noncurrent_assets")) else None,
                "current_liabilities": float(bs_end.get("current_liabilities")) if pd.notna(bs_end.get("current_liabilities")) else None,
                "total_liabilities": float(bs_end.get("total_liabilities")) if pd.notna(bs_end.get("total_liabilities")) else None,
                "equity": float(bs_end.get("equity")) if pd.notna(bs_end.get("equity")) else None,
                "avg_equity": _avg_bs("equity"),
                "parent_equity": float(bs_end.get("parent_equity")) if pd.notna(bs_end.get("parent_equity")) else None,
                "avg_parent_equity": _avg_bs("parent_equity"),
                "cash": float(bs_end.get("cash")) if pd.notna(bs_end.get("cash")) else None,
                "receivables": float(bs_end.get("receivables")) if pd.notna(bs_end.get("receivables")) else None,
                "avg_receivables": _avg_bs("receivables"),
                "inventories": float(bs_end.get("inventories")) if pd.notna(bs_end.get("inventories")) else None,
                "avg_inventories": _avg_bs("inventories"),
                "payables": float(bs_end.get("payables")) if pd.notna(bs_end.get("payables")) else None,
                "avg_payables": _avg_bs("payables"),
                "ppe": float(bs_end.get("ppe")) if pd.notna(bs_end.get("ppe")) else None,
                "avg_ppe": _avg_bs("ppe"),
                "retained_earnings": float(bs_end.get("retained_earnings")) if pd.notna(bs_end.get("retained_earnings")) else None,
                "capital_stock": float(cap_stock) if pd.notna(cap_stock) else None,
                "shares": yr_shares,
                "avg_price": avg_p,
                "max_price": max_p,
                "min_price": min_p,
                "market_cap": avg_mcap,
            }
        )

    ttm_record: dict[str, Any] | None = None
    if len(q_is) >= 4:
        last4 = list(q_is.index[-4:])
        q_latest = last4[-1]
        y_l, m_l, d_l = int(q_latest[:4]), int(q_latest[5:7]), int(q_latest[8:10])
        q_yoy_prev = f"{y_l - 1}-{m_l:02d}-{d_l:02d}"
        is_t = q_is.loc[last4]
        cf_t = q_cf.loc[[d for d in last4 if d in q_cf.index]] if not q_cf.empty else pd.DataFrame()
        bs_end = q_bs.loc[q_latest] if q_latest in q_bs.index else pd.Series(dtype=float)
        bs_prev = q_bs.loc[q_yoy_prev] if q_yoy_prev in q_bs.index else pd.Series(dtype=float)

        def _avg_ttm_bs(col: str) -> float | None:
            v1 = bs_end.get(col)
            v0 = bs_prev.get(col)
            if pd.notna(v1) and pd.notna(v0):
                return float((v1 + v0) / 2.0)
            if pd.notna(v1):
                return float(v1)
            return None

        cap_stock = bs_end.get("capital_stock")
        ttm_shares = (float(cap_stock) / 10.0) if pd.notna(cap_stock) and cap_stock > 0 else issued_shares
        latest_mcap = (latest_price * ttm_shares) if (latest_price is not None and ttm_shares) else None
        ocf_t = cf_t["ocf"].sum(min_count=1) if not cf_t.empty else None
        icf_t = cf_t["icf"].sum(min_count=1) if not cf_t.empty else None
        fcf_fin_t = cf_t["fcf_fin"].sum(min_count=1) if not cf_t.empty else None
        int_t = cf_t["interest_expense"].sum(min_count=1) if not cf_t.empty else 0.0

        ttm_record = {
            "period": f"TTM ({q_latest})",
            "latest_quarter": q_latest,
            "revenue": float(is_t["revenue"].sum(min_count=1)) if pd.notna(is_t["revenue"].sum(min_count=1)) else None,
            "cogs": float(is_t["cogs"].sum(min_count=1)) if pd.notna(is_t["cogs"].sum(min_count=1)) else None,
            "gross_profit": float(is_t["gross_profit"].sum(min_count=1)) if pd.notna(is_t["gross_profit"].sum(min_count=1)) else None,
            "opex": float(is_t["opex"].sum(min_count=1)) if pd.notna(is_t["opex"].sum(min_count=1)) else None,
            "operating_income": float(is_t["operating_income"].sum(min_count=1)) if pd.notna(is_t["operating_income"].sum(min_count=1)) else None,
            "non_op_income": float(is_t["non_op_income"].sum(min_count=1)) if pd.notna(is_t["non_op_income"].sum(min_count=1)) else None,
            "pretax_income": float(is_t["pretax_income"].sum(min_count=1)) if pd.notna(is_t["pretax_income"].sum(min_count=1)) else None,
            "tax": float(is_t["tax"].sum(min_count=1)) if pd.notna(is_t["tax"].sum(min_count=1)) else None,
            "net_income": float(is_t["net_income"].sum(min_count=1)) if pd.notna(is_t["net_income"].sum(min_count=1)) else None,
            "parent_net_income": float(is_t["parent_net_income"].sum(min_count=1)) if pd.notna(is_t["parent_net_income"].sum(min_count=1)) else None,
            "eps": float(is_t["eps"].sum(min_count=1)) if pd.notna(is_t["eps"].sum(min_count=1)) else None,
            "ocf": float(ocf_t) if pd.notna(ocf_t) else None,
            "icf": float(icf_t) if pd.notna(icf_t) else None,
            "fcf_fin": float(fcf_fin_t) if pd.notna(fcf_fin_t) else None,
            "free_cash_flow": float(ocf_t + icf_t) if pd.notna(ocf_t) and pd.notna(icf_t) else None,
            "interest_expense": float(int_t) if pd.notna(int_t) else 0.0,
            "total_assets": float(bs_end.get("total_assets")) if pd.notna(bs_end.get("total_assets")) else None,
            "avg_assets": _avg_ttm_bs("total_assets"),
            "current_assets": float(bs_end.get("current_assets")) if pd.notna(bs_end.get("current_assets")) else None,
            "noncurrent_assets": float(bs_end.get("noncurrent_assets")) if pd.notna(bs_end.get("noncurrent_assets")) else None,
            "current_liabilities": float(bs_end.get("current_liabilities")) if pd.notna(bs_end.get("current_liabilities")) else None,
            "total_liabilities": float(bs_end.get("total_liabilities")) if pd.notna(bs_end.get("total_liabilities")) else None,
            "equity": float(bs_end.get("equity")) if pd.notna(bs_end.get("equity")) else None,
            "avg_equity": _avg_ttm_bs("equity"),
            "parent_equity": float(bs_end.get("parent_equity")) if pd.notna(bs_end.get("parent_equity")) else None,
            "avg_parent_equity": _avg_ttm_bs("parent_equity"),
            "cash": float(bs_end.get("cash")) if pd.notna(bs_end.get("cash")) else None,
            "receivables": float(bs_end.get("receivables")) if pd.notna(bs_end.get("receivables")) else None,
            "avg_receivables": _avg_ttm_bs("receivables"),
            "inventories": float(bs_end.get("inventories")) if pd.notna(bs_end.get("inventories")) else None,
            "avg_inventories": _avg_ttm_bs("inventories"),
            "payables": float(bs_end.get("payables")) if pd.notna(bs_end.get("payables")) else None,
            "avg_payables": _avg_ttm_bs("payables"),
            "ppe": float(bs_end.get("ppe")) if pd.notna(bs_end.get("ppe")) else None,
            "avg_ppe": _avg_ttm_bs("ppe"),
            "retained_earnings": float(bs_end.get("retained_earnings")) if pd.notna(bs_end.get("retained_earnings")) else None,
            "capital_stock": float(cap_stock) if pd.notna(cap_stock) else None,
            "shares": ttm_shares,
            "avg_price": latest_price,
            "market_cap": latest_mcap,
        }

    latest_bvps = None
    if not q_bs.empty:
        last_bs_row = q_bs.iloc[-1]
        peq = last_bs_row.get("parent_equity")
        cap = last_bs_row.get("capital_stock")
        sh = (float(cap) / 10.0) if pd.notna(cap) and cap > 0 else issued_shares
        if pd.notna(peq) and sh and sh > 0:
            latest_bvps = float(peq) / float(sh)

    return {
        "q_is": q_is,
        "q_bs": q_bs,
        "q_cf": q_cf,
        "annual_records": annual_records,
        "ttm": ttm_record,
        "monthly_revenue": monthly_records,
        "dividends_by_year": dict(sorted(div_by_year.items())),
        "prices_df": prices_df,
        "weekly_prices": weekly,
        "latest_price": latest_price,
        "latest_price_date": latest_price_date,
        "latest_bvps": latest_bvps,
        "issued_shares": issued_shares,
    }
