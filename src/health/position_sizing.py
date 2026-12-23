"""左側資金配置引擎：融合版連續加速曲線（含防碎單門檻）、小艾離散 4 批對照與自動四重財報煞車。"""

from __future__ import annotations

from typing import Any

from src.health.eps_revision import compute_inst_revision_signal, expand_stock_inst_history

EMILY_STEP_DEFS: tuple[tuple[int, float, float, float], ...] = (
    # (批次, 跌幅%, 單批佔上限比例, 累計佔上限比例)
    (1, 0.0, 0.10, 0.10),
    (2, 10.0, 0.20, 0.30),
    (3, 20.0, 0.30, 0.60),
    (4, 30.0, 0.40, 1.00),
)


def _emily_cum_ratio(drop_pct: float) -> float:
    if drop_pct >= 30.0:
        return 1.00
    if drop_pct >= 20.0:
        return 0.60
    if drop_pct >= 10.0:
        return 0.30
    return 0.10


def compute_allocation_plan(
    *,
    total_capital: float,
    business_light: str = "red",
    role: str = "stock",
    etf_share_pct: float = 60.0,
    custom_budget: float = 0.0,
    base_ratio_pct: float = 10.0,
    anchor_price: float = 0.0,
    current_price: float = 0.0,
    existing_holding_val: float = 0.0,
    curve_invested_val: float = 0.0,
    mode: str = "hybrid_curve",
    exponent_p: float = 1.5,
    d_max_pct: float = 30.0,
    min_trigger_pct: float = 5.0,
    hard_brake_active: bool = False,
    brake_reasons: list[str] | None = None,
) -> dict[str, Any]:
    """計算總資金景氣控倉、融合版連續曲線、小艾 4 批對照表與當日下單行動建議。"""
    cap = max(0.0, float(total_capital or 0.0))
    is_red = business_light == "red"
    defense_cash = round(cap / 3.0, 2) if is_red else 0.0
    investable_capital = round(cap - defense_cash, 2)

    if role == "stock":
        role_cap = investable_capital * 0.20
    elif role == "etf":
        role_cap = investable_capital * max(0.0, min(100.0, float(etf_share_pct))) / 100.0
    else:
        role_cap = max(0.0, float(custom_budget or 0.0))
    role_cap = round(role_cap, 2)

    existing_val = max(0.0, float(existing_holding_val or 0.0))
    effective_cap = round(max(0.0, role_cap - existing_val), 2)
    other_reserved = round(max(0.0, investable_capital - role_cap), 2)

    eff_base_pct = max(0.0, min(100.0, float(base_ratio_pct)))
    direct_budget = round(effective_cap * eff_base_pct / 100.0, 2)
    curve_budget = round(max(0.0, effective_cap - direct_budget), 2)

    anchor = max(0.0, float(anchor_price or 0.0))
    price = max(0.0, float(current_price or 0.0))
    drop_pct = round(max(0.0, (anchor - price) / anchor * 100.0), 2) if (anchor > 0 and price > 0) else 0.0

    d_max = max(5.0, float(d_max_pct or 30.0))
    exp_p = max(0.5, float(exponent_p or 1.5))
    invested = max(0.0, float(curve_invested_val or 0.0))

    # 1. 連續加速曲線進度
    curve_ratio = (min(1.0, drop_pct / d_max) ** exp_p) if drop_pct > 0 else 0.0
    curve_target = round(curve_budget * curve_ratio, 2)
    curve_total_target = round(direct_budget + curve_target, 2)
    curve_raw_delta = round(max(0.0, curve_target - invested), 2)

    # 2. 小艾離散 4 批進度
    emily_cum_r = _emily_cum_ratio(drop_pct)
    emily_total_target = round(effective_cap * emily_cum_r, 2)
    emily_curve_target = round(max(0.0, emily_total_target - direct_budget), 2)
    emily_raw_delta = round(max(0.0, emily_curve_target - invested), 2)

    # 依所選模式決定主建議目標與差額
    if mode == "emily_steps":
        active_target_total = emily_total_target
        active_curve_target = emily_curve_target
        raw_delta = emily_raw_delta
    else:
        active_target_total = curve_total_target
        active_curve_target = curve_target
        raw_delta = curve_raw_delta

    direct_shares = int(direct_budget // price) if price > 0 else 0
    direct_buy_est = round(direct_shares * price, 2) if price > 0 else 0.0

    min_trig_pct = max(0.0, float(min_trigger_pct or 0.0))
    min_trigger_amt = round(effective_cap * min_trig_pct / 100.0, 2)
    shortfall_to_trigger = 0.0
    recommended_buy = 0.0
    recommended_shares = 0

    reasons = list(brake_reasons or [])
    if hard_brake_active:
        action_status = "braked"
        action_title = "🛑 基本面硬煞車啟動｜暫停本次加碼"
        action_detail = "、".join(reasons) if reasons else "體質或營收未通過檢查，依紀律暫停向下攤平。"
    elif effective_cap <= 0:
        action_status = "cap_full"
        action_title = "🚫 既有持有金額已達本檔上限"
        action_detail = f"本檔上限 {role_cap:,.0f} 元，既有持有 {existing_val:,.0f} 元，已無剩餘可投入額度。"
    elif anchor <= 0 or price <= 0:
        action_status = "invalid_price"
        action_title = "ℹ️ 請設定有效的基準價與現價"
        action_detail = "基準價與現價皆須大於 0 才能計算跌幅與建議股數。"
    elif price >= anchor:
        action_status = "above_anchor"
        action_title = "✅ 股價位於基準價之上（未回檔）"
        action_detail = (
            f"尚未觸發左側加碼；若要建立第一批底倉，額度約 {direct_budget:,.0f} 元"
            + (f"（可買 {direct_shares:,} 股，約 {direct_buy_est:,.0f} 元）。" if direct_shares > 0 else "（目前金額不足買進 1 股）。")
        )
    elif raw_delta <= 0:
        action_status = "already_deployed"
        action_title = "✅ 已投入金額已達目前目標進度"
        action_detail = f"目前跌幅 -{drop_pct:.2f}%，曲線目標 {active_curve_target:,.0f} 元，您已投入 {invested:,.0f} 元，無需再補。"
    elif mode == "hybrid_curve" and min_trig_pct > 0 and raw_delta < min_trigger_amt:
        action_status = "below_min_trigger"
        shortfall_to_trigger = round(min_trigger_amt - raw_delta, 2)
        action_title = "⏸️ 未達防碎單最小觸發門檻（暫緩）"
        action_detail = (
            f"目前理論應補買 {raw_delta:,.0f} 元，尚未達到最小門檻 {min_trigger_amt:,.0f} 元"
            f"（單檔上限 {min_trig_pct:.1f}%，尚差 {shortfall_to_trigger:,.0f} 元），避免頻繁碎單交易。"
        )
    elif raw_delta < price:
        action_status = "under_one_share"
        action_title = "⚠️ 應補買金額不足買進 1 股"
        action_detail = (
            f"本次應補買 {raw_delta:,.0f} 元，但現價每股 {price:,.2f} 元（不足 1 股）。"
            "建議持續累積本金，或改選較低價位／ETF 標的執行。"
        )
    else:
        action_status = "buy"
        recommended_shares = int(raw_delta // price)
        recommended_buy = round(recommended_shares * price, 2)
        mode_lbl = "融合版連續曲線" if mode == "hybrid_curve" else "小艾離散 4 批"
        action_title = f"🎯 今日可執行補買：{recommended_shares:,} 股（約 {recommended_buy:,.0f} 元）"
        action_detail = (
            f"模式：{mode_lbl}｜距基準價跌幅 -{drop_pct:.2f}%｜"
            f"理論差額 {raw_delta:,.0f} 元，換算整股／零股 {recommended_shares:,} 股（餘額 {raw_delta - recommended_buy:,.0f} 元）。"
        )

    # 小艾 4 批 vs 加速曲線對照表
    emily_schedule: list[dict[str, Any]] = []
    for batch_no, d_pct, step_r, cum_r in EMILY_STEP_DEFS:
        trig_price = round(anchor * (1.0 - d_pct / 100.0), 2) if anchor > 0 else 0.0
        step_amt = round(effective_cap * step_r, 2)
        cum_amt = round(effective_cap * cum_r, 2)
        step_shares = int(step_amt // trig_price) if trig_price > 0 else 0
        c_r = (min(1.0, d_pct / d_max) ** exp_p) if d_pct > 0 else 0.0
        c_cum_amt = round(direct_budget + curve_budget * c_r, 2)
        emily_schedule.append(
            {
                "batch": f"第 {batch_no} 批",
                "drop_pct": d_pct,
                "trigger_price": trig_price,
                "emily_step_pct": round(step_r * 100.0, 0),
                "emily_step_amt": step_amt,
                "emily_step_shares": step_shares,
                "emily_cum_pct": round(cum_r * 100.0, 0),
                "emily_cum_amt": cum_amt,
                "curve_cum_amt": c_cum_amt,
                "diff_amt": round(c_cum_amt - cum_amt, 2),
                "reached": drop_pct >= d_pct if anchor > 0 else False,
            }
        )

    # 連續曲線 vs 小艾階梯圖點位（0% ~ max(d_max, 30%)）
    chart_max_d = int(max(30, round(d_max)))
    curve_points: list[dict[str, Any]] = []
    for d_i in range(0, chart_max_d + 1):
        c_r = (min(1.0, d_i / d_max) ** exp_p) if d_i > 0 else 0.0
        curve_points.append(
            {
                "drop_pct": d_i,
                "price": round(anchor * (1.0 - d_i / 100.0), 2) if anchor > 0 else 0.0,
                "curve_total": round(direct_budget + curve_budget * c_r, 2),
                "emily_total": round(effective_cap * _emily_cum_ratio(float(d_i)), 2),
            }
        )

    return {
        "total_capital": cap,
        "business_light": business_light,
        "defense_cash": defense_cash,
        "investable_capital": investable_capital,
        "role": role,
        "role_cap": role_cap,
        "other_reserved": other_reserved,
        "existing_holding_val": existing_val,
        "effective_cap": effective_cap,
        "direct_budget": direct_budget,
        "direct_shares": direct_shares,
        "direct_buy_est": direct_buy_est,
        "curve_budget": curve_budget,
        "curve_invested_val": invested,
        "curve_remaining": round(max(0.0, curve_budget - invested), 2),
        "anchor_price": anchor,
        "current_price": price,
        "drop_pct": drop_pct,
        "mode": mode,
        "exponent_p": exp_p,
        "d_max_pct": d_max,
        "min_trigger_pct": min_trig_pct,
        "min_trigger_amt": min_trigger_amt,
        "curve_target": curve_target,
        "curve_total_target": curve_total_target,
        "curve_raw_delta": curve_raw_delta,
        "emily_total_target": emily_total_target,
        "emily_curve_target": emily_curve_target,
        "emily_raw_delta": emily_raw_delta,
        "active_target_total": active_target_total,
        "active_curve_target": active_curve_target,
        "raw_delta": raw_delta,
        "shortfall_to_trigger": shortfall_to_trigger,
        "recommended_buy": recommended_buy,
        "recommended_shares": recommended_shares,
        "action_status": action_status,
        "action_title": action_title,
        "action_detail": action_detail,
        "emily_schedule": emily_schedule,
        "curve_points": curve_points,
    }


def evaluate_position_brakes(
    stock_id: str,
    health_data: dict[str, Any] | None = None,
    sm: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """自動評估小艾與阿勳四重基本面煞車器（完全不額外消耗 FinMind API）。"""
    sid = stock_id.strip().upper()
    if sid.startswith("00"):
        return {
            "is_etf": True,
            "has_cached_health": False,
            "emily_ok": True,
            "rev_yoy_ok": True,
            "dio_warning": False,
            "inst_eps_warning": False,
            "hard_brake_default": False,
            "hard_reasons": [],
            "soft_warnings": [],
            "summary_metrics": {},
        }

    emily_ok: bool | None = None
    rev_yoy_ok: bool | None = None
    dio_warning = False
    hard_reasons: list[str] = []
    soft_warnings: list[str] = []
    summary: dict[str, Any] = {}

    if health_data:
        prof = health_data.get("profile") or {}
        if not prof.get("skip_standard_health"):
            passed = int(health_data.get("emily_adjusted_passed", 10))
            warn_cnt = max(0, 10 - passed)
            emily_ok = warn_cnt <= 3
            summary["emily_passed"] = passed
            summary["emily_warnings"] = warn_cnt
            if not emily_ok:
                hard_reasons.append(f"艾蜜莉 10 項體質警示達 {warn_cnt} 項（超過 3 項上限，僅通過 {passed}/10）")
        else:
            emily_ok = True
            summary["emily_passed"] = None
            summary["emily_note"] = "特殊軌道免檢"

        revs = health_data.get("revenue_monthly") or []
        if revs:
            last_rev = revs[-1]
            yoy = last_rev.get("yoy_pct")
            summary["latest_rev_date"] = last_rev.get("date")
            summary["latest_rev_yoy"] = yoy
            if yoy is not None:
                rev_yoy_ok = float(yoy) >= 0.0
                if not rev_yoy_ok:
                    hard_reasons.append(f"最新月營收（{last_rev.get('date')}）年減 {yoy:.2f}%（YoY < 0）")

        turnovers = health_data.get("turnover_annual") or []
        dios = [r.get("dio_days") for r in turnovers[-3:] if r.get("dio_days") is not None]
        if len(dios) >= 3:
            summary["dio_series"] = [round(float(x), 1) for x in dios]
            if float(dios[-1]) > float(dios[-2]) > float(dios[-3]):
                dio_warning = True
                soft_warnings.append(
                    f"存貨週轉天數（DIO）連兩期上升（{dios[-3]:.1f} → {dios[-2]:.1f} → {dios[-1]:.1f} 天），留意存貨去化與毛利壓力"
                )
        elif len(dios) == 2:
            summary["dio_series"] = [round(float(x), 1) for x in dios]
            if float(dios[-1]) > float(dios[-2]):
                soft_warnings.append(
                    f"最新存貨週轉天數（DIO）微升（{dios[-2]:.1f} → {dios[-1]:.1f} 天），續觀察下一期是否連升"
                )

    # 機構預估 EPS 歷史修訂檢查（完全免費）
    inst_pts = expand_stock_inst_history(sid)
    inst_sig = compute_inst_revision_signal(
        inst_pts,
        latest_snapshot_eps=(sm.get("inst_eps") if sm else None),
        latest_snapshot_date=(sm.get("date") if sm else None),
        latest_snapshot_count=(sm.get("inst_count") if sm else None),
    )
    inst_eps_warning = inst_sig.get("severity") in ("danger", "warning")
    summary["inst_eps_status"] = inst_sig.get("status")
    summary["inst_eps_severity"] = inst_sig.get("severity")
    summary["inst_eps_dd_peak"] = inst_sig.get("drawdown_from_peak_pct")
    if inst_eps_warning:
        soft_warnings.append(f"機構預估 EPS 警示：{inst_sig.get('status')}（{inst_sig.get('detail')}）")

    return {
        "is_etf": False,
        "has_cached_health": bool(health_data),
        "emily_ok": emily_ok if emily_ok is not None else True,
        "rev_yoy_ok": rev_yoy_ok if rev_yoy_ok is not None else True,
        "dio_warning": dio_warning,
        "inst_eps_warning": inst_eps_warning,
        "hard_brake_default": bool(hard_reasons),
        "hard_reasons": hard_reasons,
        "soft_warnings": soft_warnings,
        "summary_metrics": summary,
    }
