from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class Layer0Profile(BaseModel):
    stock_id: str
    stock_name: str
    market: str
    industry_category: str
    track: str
    track_label: str
    skip_standard_health: bool
    recommended_valuation: str
    listing_date: str | None = None
    listing_years: float | None = None
    capital_billion: float | None = None
    latest_price: float | None = None
    latest_price_date: str | None = None
    market_cap_billion: float | None = None
    book_value_per_share: float | None = None
    is_ky_or_tdr: bool = False
    is_cyclical: bool = False
    risk_tags: list[str] = Field(default_factory=list)


class RedFlagItem(BaseModel):
    code: str
    title: str
    severity: str
    value_display: str
    threshold_display: str
    description: str


class DimensionScore(BaseModel):
    key: str
    name: str
    score: float
    max_score: float = 100.0
    weight: float
    weighted_contribution: float
    summary: str
    details: list[dict[str, Any]] = Field(default_factory=list)
    exemptions: list[str] = Field(default_factory=list)


class EmilyChecklistItem(BaseModel):
    item_no: int
    name: str
    raw_passed: bool
    adjusted_passed: bool
    status_label: str
    metrics: list[dict[str, Any]] = Field(default_factory=list)
    note: str = ""


class DuPontRow(BaseModel):
    period: str
    roe_pct: float | None = None
    roa_pct: float | None = None
    tax_burden: float | None = None
    non_op_ratio: float | None = None
    operating_margin_pct: float | None = None
    asset_turnover: float | None = None
    equity_multiplier: float | None = None


class ProfitabilityRow(BaseModel):
    period: str
    revenue_billion: float | None = None
    gross_margin_pct: float | None = None
    opex_ratio_pct: float | None = None
    operating_margin_pct: float | None = None
    non_op_revenue_ratio_pct: float | None = None
    pretax_margin_pct: float | None = None
    effective_tax_rate_pct: float | None = None
    consolidated_net_margin_pct: float | None = None
    parent_net_margin_pct: float | None = None
    eps: float | None = None
    rev_per_share: float | None = None
    op_income_per_share: float | None = None
    revenue_yoy_pct: float | None = None
    parent_net_income_yoy_pct: float | None = None
    eps_yoy_pct: float | None = None


class CashFlowRow(BaseModel):
    period: str
    ocf_billion: float | None = None
    icf_billion: float | None = None
    fcf_fin_billion: float | None = None
    free_cash_flow_billion: float | None = None
    parent_net_income_billion: float | None = None
    ocf_to_ni_pct: float | None = None
    fcf_to_ni_pct: float | None = None
    fixed_asset_turnover: float | None = None


class TurnoverRow(BaseModel):
    period: str
    dso_days: float | None = None
    dio_days: float | None = None
    dpo_days: float | None = None
    operating_cycle_days: float | None = None
    ccc_days: float | None = None
    equity_ratio_pct: float | None = None
    debt_ratio_pct: float | None = None
    current_ratio_pct: float | None = None
    quick_ratio_pct: float | None = None
    interest_coverage: float | None = None
    z_score: float | None = None
    z_double_prime: float | None = None


class RevenueRow(BaseModel):
    date: str
    year: int
    month: int
    revenue_billion: float
    ma3_billion: float | None = None
    ma12_billion: float | None = None
    ma_diff_billion: float | None = None
    yoy_pct: float | None = None
    ytd_yoy_pct: float | None = None
    is_cny_jan: bool = False


class GovernanceSnapshot(BaseModel):
    director_holding_ratio_pct: float | None = None
    director_pledge_ratio_pct: float | None = None
    foreign_holding_ratio_pct: float | None = None
    combined_insider_inst_pct: float | None = None
    inst_net_buy_20d_shares: float | None = None
    inst_net_buy_60d_shares: float | None = None
    large_holder_400_1000_pct: float | None = None
    large_holder_note: str = ""
    ma60w_price: float | None = None
    ma60w_slope_pct: float | None = None
    ma60w_status: str = "資料不足"
    weekly_series: list[dict[str, Any]] = Field(default_factory=list)


class ValuationMethodRow(BaseModel):
    key: str
    name: str
    cheap: float | None = None
    reasonable: float | None = None
    expensive: float | None = None
    is_outlier: bool = False
    outlier_reason: str = ""
    applicable: bool = True


class RiverBandPoint(BaseModel):
    date: str
    close: float
    eps_ttm: float | None = None
    bvps: float | None = None
    min_line: float | None = None
    p25_line: float | None = None
    p50_line: float | None = None
    p75_line: float | None = None
    max_line: float | None = None


class ValuationResult(BaseModel):
    current_price: float | None = None
    ttm_eps: float | None = None
    latest_bvps: float | None = None
    latest_dividend: float | None = None
    avg_10y_dividend: float | None = None
    current_yield_pct: float | None = None
    current_pe: float | None = None
    current_pb: float | None = None
    psr: float | None = None
    psr_status: str = "資料不足"
    default_discount: float = 0.85
    applied_discount: float = 0.85
    red_light_methods: list[ValuationMethodRow] = Field(default_factory=list)
    red_light_avg: dict[str, float | None] = Field(default_factory=dict)
    red_light_discounted: dict[str, float | None] = Field(default_factory=dict)
    red_light_zone: str = "無法判定"
    pe_river_zone: str = "無法判定"
    pe_river_trend: str = "無法判定"
    pe_multiples: dict[str, float | None] = Field(default_factory=dict)
    pe_river_series: list[RiverBandPoint] = Field(default_factory=list)
    pb_river_zone: str = "無法判定"
    pb_river_trend: str = "無法判定"
    pb_multiples: dict[str, float | None] = Field(default_factory=dict)
    pb_river_series: list[RiverBandPoint] = Field(default_factory=list)
    five_year_model: dict[str, Any] = Field(default_factory=dict)
    forward_eps_model: dict[str, Any] = Field(default_factory=dict)


class AnalyzeResponse(BaseModel):
    profile: Layer0Profile
    style: str
    style_label: str
    total_score: float
    grade: str
    grade_label: str
    critical_flag_count: int
    warning_flag_count: int
    red_flags: list[RedFlagItem]
    exemptions_applied: list[str]
    dimensions: list[DimensionScore]
    emily_raw_passed: int
    emily_adjusted_passed: int
    emily_checklist: list[EmilyChecklistItem]
    business_quadrant: dict[str, Any]
    dupont_annual: list[DuPontRow]
    profitability_annual: list[ProfitabilityRow]
    profitability_quarterly: list[ProfitabilityRow]
    cashflow_annual: list[CashFlowRow]
    turnover_annual: list[TurnoverRow]
    revenue_monthly: list[RevenueRow]
    governance: GovernanceSnapshot
    valuation: ValuationResult
    qualitative_note: dict[str, Any]
    data_warnings: list[str] = Field(default_factory=list)


class BatchScanRow(BaseModel):
    stock_id: str
    stock_name: str
    industry_category: str
    track_label: str
    latest_price: float | None = None
    total_score: float
    grade: str
    critical_flag_count: int
    emily_adjusted_passed: int
    roe_ttm_pct: float | None = None
    operating_margin_pct: float | None = None
    asset_turnover: float | None = None
    equity_multiplier: float | None = None
    non_op_ratio: float | None = None
    tax_burden: float | None = None
    ccc_days: float | None = None
    ocf_to_ni_pct: float | None = None
    z_double_prime: float | None = None
    business_quadrant: str = ""
    pe_river_zone: str = ""
    five_year_mos_pct: float | None = None
    red_light_zone: str = ""
    error: str | None = None
