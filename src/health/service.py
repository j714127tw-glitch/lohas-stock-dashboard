from __future__ import annotations

from typing import Any

import pandas as pd

from src.health.config import DB_PATH
from src.health.data_fetcher import TaiwanStockDataFetcher
from src.health.database import cache_get, get_qualitative_note, init_db
from src.health.health_analyzer import analyze_stock_health
from src.health.normalizer import normalize_financial_bundle
from src.health.schemas import AnalyzeResponse, BatchScanRow
from src.health.valuation import compute_valuation


def has_cached_health(stock_id: str) -> bool:
    """檢查該檔個股核心財報是否已在有效 TTL 快取中（0 API 消耗檢查）。"""
    init_db(DB_PATH)
    sid = stock_id.strip().upper()
    return (
        cache_get(f"fm_financial_statements_{sid}", db_path=DB_PATH) is not None
        and cache_get(f"fm_balance_sheet_{sid}", db_path=DB_PATH) is not None
    )


def analyze_stock(
    stock_id: str,
    style: str = "balanced",
    custom_weights: dict[str, float] | None = None,
    cagr: float | None = None,
    discount: float | None = None,
    base_eps_override: float | None = None,
    force_refresh: bool = False,
    external_prices_df: pd.DataFrame | None = None,
) -> AnalyzeResponse:
    """執行完整單股體質評估與估價（直接呼叫核心引擎，不依賴 FastAPI）。"""
    init_db(DB_PATH)
    sid = stock_id.strip().upper()
    fetcher = TaiwanStockDataFetcher(db_path=DB_PATH)
    bundle = fetcher.fetch_stock_bundle(
        sid,
        force_refresh=force_refresh,
        external_prices_df=external_prices_df,
    )
    norm = normalize_financial_bundle(bundle)
    qual = get_qualitative_note(sid, db_path=DB_PATH)
    eff_cagr = cagr if cagr is not None else float(qual.get("industry_cagr", 8.0))

    health = analyze_stock_health(bundle, norm, style=style, custom_weights=custom_weights)
    val = compute_valuation(
        health["profile"],
        norm,
        cagr=eff_cagr,
        discount_override=discount,
        base_eps_override=base_eps_override,
    )

    return AnalyzeResponse(
        **health,
        valuation=val,
        qualitative_note=qual,
        data_warnings=bundle.get("warnings", []),
    )


def quick_health_summary(
    stock_id: str,
    style: str = "balanced",
    external_prices_df: pd.DataFrame | None = None,
) -> dict[str, Any] | None:
    """為每日掃描與 Telegram 推播產出精簡體質排雷摘要；失敗時安全回傳 None。"""
    try:
        res = analyze_stock(
            stock_id=stock_id,
            style=style,
            external_prices_df=external_prices_df,
        )
        p = res.profile
        if p.track == "financial":
            tag = "🏦 金融軌道"
        elif p.track in ("construction", "holding", "etf"):
            tag = f"🏗️ {p.track}"
        elif res.critical_flag_count > 0:
            tag = f"🚨 {res.grade}({res.total_score:.0f}分)｜{res.critical_flag_count}紅旗"
        else:
            tag = f"🏥 {res.grade}({res.total_score:.0f}分)｜0紅旗"

        return {
            "health_score": res.total_score,
            "health_grade": res.grade,
            "health_critical_flags": res.critical_flag_count,
            "health_warning_flags": res.warning_flag_count,
            "health_emily_passed": res.emily_adjusted_passed,
            "health_track": p.track,
            "health_pe_river_zone": res.valuation.pe_river_zone,
            "health_summary_tag": tag,
        }
    except Exception:
        return None


def batch_scan_health(
    stock_ids: list[str],
    style: str = "balanced",
    cagr: float = 8.0,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """多股批次體質掃描與同業 5 階層杜邦中位數計算。"""
    init_db(DB_PATH)
    rows: list[BatchScanRow] = []
    for raw_sid in stock_ids:
        sid = raw_sid.strip().upper()
        if not sid:
            continue
        try:
            res = analyze_stock(
                stock_id=sid,
                style=style,
                cagr=cagr,
                force_refresh=force_refresh,
            )
            ld = res.dupont_annual[-1] if res.dupont_annual else None
            lt = res.turnover_annual[-1] if res.turnover_annual else None
            lcf = res.cashflow_annual[-1] if res.cashflow_annual else None
            fy = res.valuation.five_year_model or {}
            mos = fy.get("margin_of_safety_p75_pct") if cagr >= 15.0 else fy.get("margin_of_safety_p50_pct")
            rows.append(
                BatchScanRow(
                    stock_id=res.profile.stock_id,
                    stock_name=res.profile.stock_name,
                    industry_category=res.profile.industry_category,
                    track_label=res.profile.track_label,
                    latest_price=res.profile.latest_price,
                    total_score=res.total_score,
                    grade=res.grade,
                    critical_flag_count=res.critical_flag_count,
                    emily_adjusted_passed=res.emily_adjusted_passed,
                    roe_ttm_pct=ld.roe_pct if ld else None,
                    operating_margin_pct=ld.operating_margin_pct if ld else None,
                    asset_turnover=ld.asset_turnover if ld else None,
                    equity_multiplier=ld.equity_multiplier if ld else None,
                    non_op_ratio=ld.non_op_ratio if ld else None,
                    tax_burden=ld.tax_burden if ld else None,
                    ccc_days=lt.ccc_days if lt else None,
                    ocf_to_ni_pct=lcf.ocf_to_ni_pct if lcf else None,
                    z_double_prime=lt.z_double_prime if lt else None,
                    business_quadrant=str(res.business_quadrant.get("label", "")),
                    pe_river_zone=res.valuation.pe_river_zone,
                    five_year_mos_pct=mos,
                    red_light_zone=res.valuation.red_light_zone,
                )
            )
        except Exception as exc:
            rows.append(
                BatchScanRow(
                    stock_id=sid,
                    stock_name=sid,
                    industry_category="",
                    track_label="擷取失敗",
                    total_score=0.0,
                    grade="ERR",
                    critical_flag_count=0,
                    emily_adjusted_passed=0,
                    error=str(exc),
                )
            )

    def _median(vals: list[float | None]) -> float | None:
        clean = sorted(v for v in vals if v is not None)
        if not clean:
            return None
        mid = len(clean) // 2
        if len(clean) % 2 == 1:
            return round(clean[mid], 3)
        return round((clean[mid - 1] + clean[mid]) / 2.0, 3)

    peer_medians = {
        "roe_ttm_pct": _median([r.roe_ttm_pct for r in rows]),
        "operating_margin_pct": _median([r.operating_margin_pct for r in rows]),
        "asset_turnover": _median([r.asset_turnover for r in rows]),
        "equity_multiplier": _median([r.equity_multiplier for r in rows]),
        "non_op_ratio": _median([r.non_op_ratio for r in rows]),
        "tax_burden": _median([r.tax_burden for r in rows]),
    }

    return {"rows": [r.model_dump() for r in rows], "peer_medians": peer_medians}
