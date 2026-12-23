from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import pandas as pd
import streamlit as st

from src.health.charts import (
    cashflow_chart,
    ccc_chart,
    dupont_chart,
    forward_eps_bar_chart,
    industry_heat_chart,
    inst_eps_history_chart,
    market_water_level_chart,
    monthly_revenue_chart,
    peer_dupont_comparison_chart,
    position_sizing_curve_chart,
    profitability_margins_chart,
    quadrant_chart,
    radar_dimensions_chart,
    river_chart,
    weekly_ma60_chart,
    z_score_chart,
)
from src.health.config import DB_PATH
from src.health.database import (
    delete_watchlist,
    export_user_data,
    get_buy_plan,
    get_position_plan,
    get_position_sizing_global,
    get_qualitative_note,
    import_user_data,
    list_watchlists,
    save_position_sizing_global,
    upsert_buy_plan,
    upsert_position_plan,
    upsert_qualitative_note,
    upsert_watchlist,
)
from src.health.eps_revision import (
    compute_inst_revision_signal,
    evaluate_safe_circle_guardrails,
    expand_stock_inst_history,
)
from src.health.position_sizing import (
    compute_allocation_plan,
    evaluate_position_brakes,
)
from src.health.service import analyze_stock, batch_scan_health, has_cached_health
from src.health.stockman_sync import (
    compute_safe_circle,
    get_stockman_entry,
    load_slim_snapshot,
)
from src.indicators import detect_ma_crossovers


def render_health_tab(
    stock_id: str,
    display_name: str,
    df_daily: pd.DataFrame | None,
    style: str,
    custom_weights: dict[str, float] | None = None,
) -> None:
    """渲染單股體質診斷與估價外掛頁籤（內建 ETF 跳過與 Lazy Load 省額度機制）。"""
    sid = stock_id.strip().upper()
    if sid.startswith("00"):
        st.info(
            f"📌 **{sid} {display_name}** 為 ETF 標的，不適用個股財報體質評分（0 次 FinMind 呼叫）。\n\n"
            "建議直接切換至「📊 指標總覽與圖表」與「🧪 策略回測系統」，搭配樂活五線譜、通道與週 KD 進行波段或長期佈局。"
        )
        return

    loaded_set: set[str] = st.session_state.setdefault("loaded_health_codes", set())
    cached_ok = has_cached_health(sid)
    sm = get_stockman_entry(sid)

    if sm:
        tdcc_tag = f"{sm['tdcc_1000_pct']:.2f}%" if sm.get("tdcc_1000_pct") is not None else "-"
        tdcc_chg = f"4週 {sm['tdcc_1000_chg_4w']:+.2f}%" if sm.get("tdcc_1000_chg_4w") is not None else ""
        with st.container(border=True):
            st.caption(f"⚡ **阿勳最新名單精簡快照**（資料日 `{sm.get('date') or '-'}`｜0 FinMind 額度消耗）｜細分產業：**{sm.get('industry') or '-'}**｜建議評價法：**{sm.get('recommended_method') or '-'}**")
            sc1, sc2, sc3, sc4, sc5, sc6 = st.columns(6)
            sc1.metric("水位 / 河向", f"{sm.get('price_zone') or '-'}", f"PE河:{sm.get('pe_river_dir') or '-'} / PB河:{sm.get('pb_river_dir') or '-'}")
            sc2.metric("機構預估 EPS", f"{sm['inst_eps']:.2f}" if sm.get("inst_eps") is not None else "-", f"{sm.get('inst_count') or 0} 家機構")
            sc3.metric("預估成長力 / PEG", f"{sm['inst_growth_pct']:.1f}%" if sm.get("inst_growth_pct") is not None else "-", f"PEG {sm.get('peg') or '-'} / PETR {sm.get('petr') or '-'}")
            sc4.metric("PE / PB 潛在報酬", f"{sm['pe_mos_pct']:.1f}%" if sm.get("pe_mos_pct") is not None else "-", f"PB {sm['pb_mos_pct']:.1f}%" if sm.get("pb_mos_pct") is not None else "")
            sc5.metric("關注度 / 籌碼力道", f"{sm.get('attention') or '-'}", f"{sm.get('chip_force') or '-'}")
            sc6.metric("千張大戶佔比", tdcc_tag, ("🚨連4週減少 " if sm.get("tdcc_down_4w") else "") + tdcc_chg)

    col_h1, col_h2 = st.columns([3.5, 1.5])
    with col_h1:
        if cached_ok:
            st.caption(f"🟢 {sid} {display_name} 財報已在快取內（本次顯示不消耗 FinMind 額度，已自動複用五線譜股價）")
        else:
            st.caption(f"🟡 {sid} {display_name} 尚未載入財報；採按需載入設計，平常看五線譜不會消耗 FinMind 額度。")
    with col_h2:
        force_refresh = st.button("🔄 重抓最新財報", key=f"btn_refresh_{sid}", use_container_width=True)
        if force_refresh:
            loaded_set.add(sid)

    if (sid not in loaded_set) and (not cached_ok):
        st.markdown(
            f"""
            <div style="background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;padding:18px;margin:8px 0;">
                <h4 style="margin:0 0 8px 0;">🏥 按需執行 {sid} {display_name} 個股體質深度健檢</h4>
                <p style="margin:0;color:#475569;font-size:0.92rem;">
                    按下下方按鈕後，系統將抓近 10 年財報、月營收與董監籌碼（複用五線譜現有股價，僅耗 <b>7 次</b> FinMind 額度並快取 12 小時），
                    一次產出：五大維度體質分級、紅旗排雷、5 階層杜邦、CCC、雙 Z 模型、艾蜜莉 10 項評估與河流圖／5 年長期價值試算。
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button(f"🚀 執行 {sid} {display_name} 個股體質健檢", type="primary", key=f"btn_load_{sid}"):
            loaded_set.add(sid)
            st.rerun()
        return

    with st.spinner(f"正在診斷 {sid} {display_name} 財報體質與安全邊際..."):
        try:
            res = analyze_stock(
                stock_id=sid,
                style=style,
                custom_weights=custom_weights,
                force_refresh=force_refresh,
                external_prices_df=df_daily,
            )
            data = res.model_dump()
        except Exception as exc:
            st.error(f"分析 `{sid}` 體質失敗：{exc}")
            return

    prof = data["profile"]
    val = data["valuation"]
    gov = data["governance"]

    if data.get("data_warnings"):
        with st.expander("⚠️ 資料連線與備援提示", expanded=False):
            for w in data["data_warnings"]:
                st.warning(w)

    st.caption(f"第 0 層產業路由：**{prof['track_label']}** ｜ 建議估價法：**{prof['recommended_valuation']}**")

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("最新股價", f"{prof['latest_price']} 元" if prof.get("latest_price") else "N/A", prof.get("latest_price_date") or "")
    m2.metric("體質總分 / 等級", f"{data['total_score']} 分 ({data['grade']})" if not prof["skip_standard_health"] else "特殊軌道", data["grade_label"] if prof["skip_standard_health"] else data["style_label"])
    m3.metric("重大紅旗 / 警戒", f"{data['critical_flag_count']} 紅 / {data['warning_flag_count']} 黃")
    m4.metric("艾蜜莉 10 項體質", f"{data['emily_adjusted_passed']}/10 正常" if not prof["skip_standard_health"] else "不適用", f"原始 {data['emily_raw_passed']}/10" if not prof["skip_standard_health"] else "")
    m5.metric("商業模式象限", data["business_quadrant"].get("label", "N/A").split("（")[0])
    m6.metric("PE / PB / 殖利率", f"{val.get('current_pe') or '-'}x / {val.get('current_pb') or '-'}x", f"殖利率 {val.get('current_yield_pct') or '-'}%")

    if prof.get("risk_tags"):
        st.info("🏷️ **基本資格與風險標籤**：" + " ｜ ".join(prof["risk_tags"]))

    sub_tabs = st.tabs([
        "1️⃣ 總覽與紅旗",
        "2️⃣ 獲利與 5 階層杜邦",
        "3️⃣ 現金流品質",
        "4️⃣ 週轉與雙 Z 結構",
        "5️⃣ 營收與籌碼 60W線",
        "6️⃣ 估價外掛與河流圖",
        "7️⃣ 質化與利空筆記",
    ])

    with sub_tabs[0]:
        if data["exemptions_applied"]:
            for ex in data["exemptions_applied"]:
                st.success(f"🛡️ **系統聯動豁免生效**：{ex}")

        if data["red_flags"]:
            st.subheader("🚨 第 1 層：重大紅旗與風險提醒")
            for rf in data["red_flags"]:
                msg = f"**{rf['title']}**｜現況：`{rf['value_display']}`（基準：`{rf['threshold_display']}`）\n\n{rf['description']}"
                if rf["severity"] == "critical":
                    st.error(f"🔴 {msg}")
                elif rf["severity"] == "warning":
                    st.warning(f"🟡 {msg}")
                else:
                    st.info(f"🔵 {msg}")
        else:
            st.success("✅ 第 1 層重大紅旗掃描：未觸發任何重大財務危機或假帳紅旗。")

        if not prof["skip_standard_health"]:
            c1, c2 = st.columns([1.05, 1.35])
            with c1:
                st.plotly_chart(radar_dimensions_chart(data["dimensions"]), use_container_width=True)
            with c2:
                st.subheader("第 2 層：五大體質維度明細")
                for dim in data["dimensions"]:
                    with st.expander(f"{dim['name']} — **{dim['score']} 分**（權重 {dim['weight']}%，貢獻 {dim['weighted_contribution']}）", expanded=False):
                        st.caption(dim["summary"])
                        if dim.get("exemptions"):
                            st.info("已套用豁免：" + "、".join(dim["exemptions"]))
                        st.dataframe(pd.DataFrame(dim["details"]), use_container_width=True, hide_index=True)

            st.subheader("艾蜜莉 10 大體質評估法對照表（原始判定 vs. 聯動豁免）")
            em_rows = [
                {
                    "項次": item["item_no"],
                    "評估項目": item["name"],
                    "狀態": item["status_label"],
                    "指標實測與標準": "；".join(f"{m['指標']}: {m['數值']} (標準 {m['標準']})" for m in item["metrics"]),
                    "覆核備註": item["note"],
                }
                for item in data["emily_checklist"]
            ]
            st.dataframe(pd.DataFrame(em_rows), use_container_width=True, hide_index=True)

    with sub_tabs[1]:
        st.subheader("阿勳「5 階層杜邦分析法」拆解（資產與權益採期初期末平均）")
        c1, c2 = st.columns([1.4, 1])
        with c1:
            st.plotly_chart(dupont_chart(data["dupont_annual"]), use_container_width=True)
        with c2:
            bq = data["business_quadrant"]
            st.plotly_chart(
                quadrant_chart(
                    [{"label": f"{prof['stock_id']} {prof['stock_name']}", "op_margin_pct": bq.get("op_margin_pct"), "asset_turnover": bq.get("asset_turnover"), "color": "#e53e3e"}],
                    title=f"商業模式定位：{bq.get('label', '')}",
                ),
                use_container_width=True,
            )
        st.dataframe(
            pd.DataFrame(data["dupont_annual"]).rename(
                columns={
                    "period": "期間",
                    "roe_pct": "ROE(%)",
                    "roa_pct": "ROA(%)",
                    "tax_burden": "稅賦優勢",
                    "non_op_ratio": "業外貢獻比",
                    "operating_margin_pct": "本業利潤率(%)",
                    "asset_turnover": "資產周轉率(倍)",
                    "equity_multiplier": "財務槓桿(倍)",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

        st.subheader("《看財報不抓狂》損益表完整 8 率與每股獲利核對")
        view_freq = st.radio("檢視週期", ["年度 + TTM", "近 8 季單季（三比法則）"], horizontal=True, key=f"freq_{sid}")
        prof_rows = data["profitability_annual"] if view_freq == "年度 + TTM" else data["profitability_quarterly"]
        st.plotly_chart(profitability_margins_chart(prof_rows, f"獲利四率趨勢（{view_freq}）"), use_container_width=True)
        st.dataframe(
            pd.DataFrame(prof_rows).rename(
                columns={
                    "period": "期間",
                    "revenue_billion": "營收(億)",
                    "gross_margin_pct": "毛利率%",
                    "opex_ratio_pct": "費用率%",
                    "operating_margin_pct": "營益率%",
                    "non_op_revenue_ratio_pct": "業外佔營收%",
                    "pretax_margin_pct": "稅前淨利率%",
                    "effective_tax_rate_pct": "有效稅率%",
                    "consolidated_net_margin_pct": "合併淨利率%",
                    "parent_net_margin_pct": "母公司淨利率%",
                    "eps": "EPS(元)",
                    "rev_per_share": "每股營收",
                    "op_income_per_share": "每股營益",
                    "revenue_yoy_pct": "營收YoY%",
                    "parent_net_income_yoy_pct": "母公司淨利YoY%",
                    "eps_yoy_pct": "EPS YoY%",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    with sub_tabs[2]:
        st.subheader("三大現金流量表與盈餘含金量（單季 YTD 精確還原）")
        st.plotly_chart(cashflow_chart(data["cashflow_annual"]), use_container_width=True)
        st.dataframe(
            pd.DataFrame(data["cashflow_annual"]).rename(
                columns={
                    "period": "期間",
                    "ocf_billion": "營業現金流(億)",
                    "icf_billion": "投資現金流(億)",
                    "fcf_fin_billion": "理財現金流(億)",
                    "free_cash_flow_billion": "自由現金流(億)",
                    "parent_net_income_billion": "歸母淨利(億)",
                    "ocf_to_ni_pct": "盈餘含金量 OCF/NI(%)",
                    "fcf_to_ni_pct": "FCF/NI(%)",
                    "fixed_asset_turnover": "固定資產週轉率(倍)",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    with sub_tabs[3]:
        st.subheader("CCC 現金轉換循環（存貨週轉率採 營業成本÷存貨）與雙破產 Z 模型")
        c1, c2 = st.columns(2)
        with c1:
            st.plotly_chart(ccc_chart(data["turnover_annual"]), use_container_width=True)
        with c2:
            st.plotly_chart(z_score_chart(data["turnover_annual"]), use_container_width=True)
        st.dataframe(
            pd.DataFrame(data["turnover_annual"]).rename(
                columns={
                    "period": "期間",
                    "dso_days": "收現天數(DSO)",
                    "dio_days": "銷貨天數(DIO)",
                    "dpo_days": "付款天數(DPO)",
                    "operating_cycle_days": "營業週期(天)",
                    "ccc_days": "CCC天數",
                    "equity_ratio_pct": "自有資本率(%)",
                    "debt_ratio_pct": "負債比率(%)",
                    "current_ratio_pct": "流動比率(%)",
                    "quick_ratio_pct": "速動比率(%)",
                    "interest_coverage": "利息保障(倍)",
                    "z_score": "Z值(製造)",
                    "z_double_prime": "Z''值(全產業)",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    with sub_tabs[4]:
        st.subheader("月營收 3M / 12M 均線與累計 YoY（1 月標記春節效應）")
        if data["revenue_monthly"]:
            rev_cross = detect_ma_crossovers(data["revenue_monthly"], "date", "ma3_billion", "ma12_billion")
            rev_ev = rev_cross["latest_event"]
            if rev_ev is not None:
                m_ago = rev_ev["periods_ago"]
                if m_ago <= 1:
                    if rev_ev["type"] == "breakout":
                        st.success(f"🔺 **月營收均線突破提示**：3 個月均線於 `{rev_ev['x']}` 向上突破 12 個月均線（距今 {m_ago} 個月），營收動能轉強！")
                    else:
                        st.warning(f"🔻 **月營收均線跌破提示**：3 個月均線於 `{rev_ev['x']}` 向下跌破 12 個月均線（距今 {m_ago} 個月），請留意營收動能轉弱！")
                else:
                    state_txt = "多頭排列（3M > 12M）" if rev_cross["current_state"] == "above" else "空頭排列（3M < 12M）"
                    ev_txt = "突破 12M" if rev_ev["type"] == "breakout" else "跌破 12M"
                    st.info(f"ℹ️ **月營收均線狀態**：目前為 **{state_txt}**｜最近一次交叉：`{rev_ev['x']}` 3M {ev_txt}（已持續 {m_ago} 個月）")
            elif rev_cross["current_state"] != "unknown":
                state_txt = "多頭排列（3M > 12M）" if rev_cross["current_state"] == "above" else "空頭排列（3M < 12M）"
                st.info(f"ℹ️ **月營收均線狀態**：目前為 **{state_txt}**（期間內無交叉紀錄）")

            st.plotly_chart(monthly_revenue_chart(data["revenue_monthly"]), use_container_width=True)
            rev_df = pd.DataFrame(data["revenue_monthly"][-24:][::-1]).rename(
                columns={
                    "date": "年月",
                    "revenue_billion": "單月營收(億)",
                    "ma3_billion": "3M均線(億)",
                    "ma12_billion": "12M均線(億)",
                    "ma_diff_billion": "3M-12M差額(億)",
                    "yoy_pct": "單月YoY(%)",
                    "ytd_yoy_pct": "累計YoY(%)",
                    "is_cny_jan": "1月春節效應",
                }
            )
            st.dataframe(rev_df.drop(columns=["year", "month"], errors="ignore"), use_container_width=True, hide_index=True)

        st.subheader("公司治理、法人籌碼與 60 週均線催化劑")
        g1, g2, g3, g4 = st.columns(4)
        g1.metric("董監持股比", f"{gov['director_holding_ratio_pct']}%" if gov.get("director_holding_ratio_pct") is not None else "N/A")
        g2.metric("董監質押比（紅線<33%）", f"{gov['director_pledge_ratio_pct']}%" if gov.get("director_pledge_ratio_pct") is not None else "N/A")
        g3.metric("外資持股比 / 合計", f"{gov.get('foreign_holding_ratio_pct') or '-'}% / {gov.get('combined_insider_inst_pct') or '-'}%")
        g4.metric("60 週均線狀態", f"{gov.get('ma60w_price') or '-'} 元", gov.get("ma60w_status", ""))

        if sm:
            st.markdown("##### 📦 阿勳 `最新名單.csv` 加值籌碼（免費解鎖大戶分級與主力集中度）")
            if sm.get("tdcc_down_4w"):
                st.error("🛡️ **盾牌紀律警訊**：千張大戶持股比例已**連續 4 週減少**，追高或續抱須提高警覺！")
            c_s1, c_s2, c_s3, c_s4, c_s5 = st.columns(5)
            c_s1.metric("關注度 / 籌碼力道", sm.get("attention") or "-", sm.get("chip_force") or "-")
            c_s2.metric("近 5 / 20 日主力", f"{sm.get('major_5d') or '-'} 張", f"20日 {sm.get('major_20d') or '-'} 張")
            c_s3.metric("5 / 20 日集中度", f"{sm.get('conc_5d') if sm.get('conc_5d') is not None else '-'}%", f"20日 {sm.get('conc_20d') if sm.get('conc_20d') is not None else '-'}%")
            c_s4.metric("400 張以上大戶", f"{sm.get('tdcc_400_pct') if sm.get('tdcc_400_pct') is not None else '-'}%", f"內部人：{sm.get('insider_status') or '-'}")
            c_s5.metric("1000 張以上大戶", f"{sm.get('tdcc_1000_pct') if sm.get('tdcc_1000_pct') is not None else '-'}%", f"近4週 {sm['tdcc_1000_chg_4w']:+.2f}%" if sm.get("tdcc_1000_chg_4w") is not None else "")
        else:
            st.caption(f"集保大戶說明：{gov.get('large_holder_note', '')}")

        if gov.get("weekly_series"):
            w_cross = detect_ma_crossovers(gov["weekly_series"], "date", "close", "ma60w")
            w_ev = w_cross["latest_event"]
            if w_ev is not None:
                w_ago = w_ev["periods_ago"]
                if w_ago <= 1:
                    if w_ev["type"] == "breakout":
                        st.success(f"🔺 **60 週均線突破提示**：週線收盤價於 `{w_ev['x']}`（距今 {w_ago} 週）由下往上突破 60 週均線，中期趨勢轉多！")
                    else:
                        st.warning(f"🔻 **60 週均線跌破提示**：週線收盤價於 `{w_ev['x']}`（距今 {w_ago} 週）由上往下跌破 60 週均線，中期趨勢轉空請留意風控！")
                else:
                    pos_txt = "60 週均線上方（偏多）" if w_cross["current_state"] == "above" else "60 週均線下方（偏空）"
                    ev_txt = "突破 60W" if w_ev["type"] == "breakout" else "跌破 60W"
                    st.info(f"ℹ️ **60 週均線狀態**：目前位於 **{pos_txt}**｜最近一次交叉：`{w_ev['x']}` {ev_txt}（已維持 {w_ago} 週）")
            elif w_cross["current_state"] != "unknown":
                pos_txt = "60 週均線上方（偏多）" if w_cross["current_state"] == "above" else "60 週均線下方（偏空）"
                st.info(f"ℹ️ **60 週均線狀態**：目前位於 **{pos_txt}**（圖表區間內無交叉紀錄）")

            st.plotly_chart(weekly_ma60_chart(gov["weekly_series"]), use_container_width=True)

    with sub_tabs[5]:
        st.subheader("第 4 層：獨立估價外掛模組（體質與估值分離）")
        st.caption(f"PSR 股價營收比：**{val['psr_status']}** ｜ 紅綠燈：**{val['red_light_zone']}** ｜ PE河流：**{val['pe_river_zone']}**（{val['pe_river_trend']}）｜ PB河流：**{val['pb_river_zone']}**（{val['pb_river_trend']}）")

        st.markdown("#### 1. 艾蜜莉紅綠燈混合估價法（可勾選剔除極端值與調整安全邊際）")
        col_rl1, col_rl2 = st.columns([2, 1])
        with col_rl2:
            disc_val = st.slider(
                "安全邊際折數",
                min_value=0.50,
                max_value=1.00,
                value=float(val["default_discount"]),
                step=0.05,
                key=f"disc_{sid}",
            )
            enabled_keys: list[str] = []
            for m in val["red_light_methods"]:
                if m["cheap"] is None:
                    continue
                default_on = m["applicable"] and (not m["is_outlier"])
                label = m["name"] + (f" ⚠️({m['outlier_reason']})" if m["is_outlier"] else (" (非建議)" if not m["applicable"] else ""))
                if st.checkbox(label, value=default_on, key=f"rl_{sid}_{m['key']}"):
                    enabled_keys.append(m["key"])

        with col_rl1:
            rl_df = pd.DataFrame(
                [
                    {
                        "估價子法": m["name"],
                        "便宜價": m["cheap"],
                        "合理價": m["reasonable"],
                        "昂貴價": m["expensive"],
                        "極端值/備註": m["outlier_reason"] if m["is_outlier"] else ("適用" if m["applicable"] else "不建議"),
                    }
                    for m in val["red_light_methods"]
                ]
            )
            st.dataframe(rl_df, use_container_width=True, hide_index=True)

            selected_methods = [m for m in val["red_light_methods"] if m["key"] in enabled_keys and m["cheap"] is not None]
            if selected_methods:
                avg_c = round(sum(m["cheap"] for m in selected_methods) / len(selected_methods), 2)
                avg_r = round(sum(m["reasonable"] for m in selected_methods) / len(selected_methods), 2)
                avg_e = round(sum(m["expensive"] for m in selected_methods) / len(selected_methods), 2)
                dc, dr, de = round(avg_c * disc_val, 2), round(avg_r * disc_val, 2), round(avg_e * disc_val, 2)
                r1, r2, r3, r4 = st.columns(4)
                r1.metric("目前股價", f"{val['current_price']} 元")
                r2.metric(f"折後便宜價 ({disc_val:.2f}折)", f"{dc} 元", f"平均 {avg_c}")
                r3.metric(f"折後合理價 ({disc_val:.2f}折)", f"{dr} 元", f"平均 {avg_r}")
                r4.metric(f"折後昂貴價 ({disc_val:.2f}折)", f"{de} 元", f"平均 {avg_e}")

        st.markdown("#### 2. 近 5 年價值河流圖（本益比 & 股價淨值比）")
        rc1, rc2 = st.columns(2)
        with rc1:
            if val["pe_river_series"]:
                st.plotly_chart(river_chart(val["pe_river_series"], f"本益比河流圖｜目前：{val['pe_river_zone']}"), use_container_width=True)
            else:
                st.info("EPS 為負或歷史區間不足，無法繪製本益比河流圖。")
        with rc2:
            if val["pb_river_series"]:
                st.plotly_chart(river_chart(val["pb_river_series"], f"股價淨值比河流圖｜目前：{val['pb_river_zone']}"), use_container_width=True)
            else:
                st.info("淨值資料不足，無法繪製股價淨值比河流圖。")

        st.markdown("#### 3. 📊 雙軌預估 EPS 條狀圖與見頂轉折預警（0 額外 API 額度）")
        st.caption("左圖以既有月營收＋季報即時推估近 36 個月今／明年 EPS（Hermit 三層混合法）；右圖追蹤阿勳 `最新名單.csv` 每日機構預估 EPS 歷史，偵測「由上修轉下修／見頂反轉」訊號。")

        fwd_model = val.get("forward_eps_model") or {}
        fwd_series = fwd_model.get("series") or []
        fwd_rev = fwd_model.get("revision") or {}
        fwd_gauge = fwd_model.get("gauge")
        fwd_gauge_inst = fwd_model.get("gauge_inst")
        norm_eps_3y = fwd_model.get("normal_eps_3y_median")
        norm_eps_5y = fwd_model.get("normal_eps_5y_median")

        inst_daily_pts = expand_stock_inst_history(sid)
        inst_sig = compute_inst_revision_signal(
            inst_daily_pts,
            latest_snapshot_eps=(sm.get("inst_eps") if sm else None),
            latest_snapshot_date=(sm.get("date") if sm else None),
            latest_snapshot_count=(sm.get("inst_count") if sm else None),
        )

        # 頂部機構修訂轉折燈號
        sig_msg = f"**機構預估修訂燈號：{inst_sig['status']}**｜{inst_sig['detail']}"
        if inst_sig["severity"] == "danger":
            st.error(f"🔴 {sig_msg}")
        elif inst_sig["severity"] == "warning":
            st.warning(f"🟡 {sig_msg}")
        elif inst_sig["severity"] == "success":
            st.success(f"🟢 {sig_msg}")
        else:
            st.info(f"🔵 {sig_msg}")

        em1, em2, em3, em4 = st.columns(4)
        em1.metric(
            "機構最新預估 EPS",
            f"{inst_sig['latest_eps']:.2f} 元" if inst_sig.get("latest_eps") is not None else "-",
            f"{inst_sig.get('latest_count') or 0} 家｜{inst_sig.get('latest_date') or '-'}",
        )
        dd_pk = inst_sig.get("drawdown_from_peak_pct")
        em2.metric(
            "距波段高點變化",
            f"{dd_pk:+.2f}%" if dd_pk is not None else "-",
            f"高點 {inst_sig['peak_eps']:.2f} ({inst_sig['peak_date']})" if inst_sig.get("peak_eps") is not None else "無資料",
        )
        em3.metric(
            "自估今年 EPS (3M修訂)",
            f"{fwd_series[-1]['est_eps']:.2f} 元" if (fwd_series and fwd_series[-1].get("est_eps") is not None) else "-",
            f"{fwd_rev.get('this_dir', '持平')} {fwd_rev['this_pct']:+.2f}%" if fwd_rev.get("this_pct") is not None else fwd_rev.get("this_dir", "持平"),
        )
        next_pe_note = ""
        if fwd_gauge_inst:
            next_pe_note = f"機構前瞻PE {fwd_gauge_inst['current_pe']}x ({fwd_gauge_inst['label']})"
        elif fwd_gauge:
            next_pe_note = f"自估前瞻PE {fwd_gauge['current_pe']}x ({fwd_gauge['label']})"
        em4.metric(
            "自估明年 EPS (3M修訂)",
            f"{fwd_series[-1]['est_next_eps']:.2f} 元" if (fwd_series and fwd_series[-1].get("est_next_eps") is not None) else "-",
            (f"{fwd_rev.get('next_dir', '持平')} {fwd_rev['next_pct']:+.2f}%｜" if fwd_rev.get("next_pct") is not None else "") + next_pe_note,
        )
        if fwd_rev.get("next_decline"):
            st.warning(f"⚠️ **自估模型提醒**：明年自估 EPS 相較今年呈現下滑（`{fwd_rev.get('next_growth_pct', 0):+.2f}%`），請留意獲利成長放緩風險。")

        ec1, ec2 = st.columns(2)
        with ec1:
            if fwd_series:
                st.plotly_chart(
                    forward_eps_bar_chart(
                        fwd_series,
                        inst_eps_latest=inst_sig.get("latest_eps"),
                    ),
                    use_container_width=True,
                )
            else:
                st.info("月營收或季報歷史資料不足，暫無法繪製自估前瞻 EPS 條狀圖。")
        with ec2:
            if inst_sig.get("points"):
                st.plotly_chart(
                    inst_eps_history_chart(
                        inst_sig["points"],
                        prices_df=df_daily,
                    ),
                    use_container_width=True,
                )
            else:
                st.info("尚無此標的的機構預估 EPS 歷史紀錄，可於左側邊欄同步或批次上傳歷史最新名單。")

        st.markdown("#### 4. 🎯 追價安全圈（今年 ＋ 看 0～5 年後・未折現）")
        st.caption("公式：`目標價 = 預估 EPS × 本益比倍數（安全/合理/觀望） × (1 + 每年成長率)^幾年後`｜若將 EPS 改填 **FactSet 2028 中位數**，建議「幾年後」設 0 避免重複複利。")

        # 參考指標標尺列（優先取最新名單精簡快照）
        if sm:
            ref_cols = st.columns(5)
            ref_cols[0].metric("機構預估 EPS", f"{sm['inst_eps']:.2f}" if sm.get("inst_eps") is not None else "-", f"{sm.get('inst_count') or 0} 家預估")
            ref_cols[1].metric("機構預估成長力", f"{sm['inst_growth_pct']:.1f}%" if sm.get("inst_growth_pct") is not None else "-", f"預估PE {sm.get('forward_pe') or '-'}")
            ref_cols[2].metric("歷史 EPS 複合成長", f"3Y {sm.get('eps_cagr_3y_pct') or '-'}%", f"5Y {sm.get('eps_cagr_5y_pct') or '-'}%")
            ref_cols[3].metric("重估成長力", f"3Y {sm.get('reval_growth_3y_pct') or '-'}%", f"5Y {sm.get('reval_growth_5y_pct') or '-'}%")
            ref_cols[4].metric("PEG / PETR", f"{sm.get('peg') or '-'} / {sm.get('petr') or '-'}", f"連{sm.get('eps_growth_streak') or '-'}年成長")

        next_yr = pd.Timestamp.now().year + 2
        factset_q = quote(f"{display_name} {sid} 機構預估 {next_yr} EPS 中位數 FactSet")
        cagr_kw_base = (sm.get("industry") if sm and sm.get("industry") else prof.get("industry_category", ""))
        cagr_q = quote(f"{cagr_kw_base} {display_name} CAGR growth 2026 2030 Gartner IDC")

        base_inst_eps = (sm.get("inst_eps") if sm else None) or inst_sig.get("latest_eps")

        # 防呆 1：FactSet 後年（如 2028）EPS 檢核欄
        fc1, fc2 = st.columns([1.7, 1.3])
        with fc1:
            st.markdown(
                f"🔍 **外部查證捷徑**："
                f"[查 {display_name} {next_yr} FactSet EPS 中位數](https://www.google.com/search?q={factset_q}) ｜ "
                f"[查國外細分產業未來 5 年 CAGR 市調](https://www.google.com/search?q={cagr_q})"
            )
            st.caption("實戰提示（阿勳直播）：查得後年 FactSet 中位數後填入右側欄位，系統將自動比對是否低於未來 1 年預估 EPS（高峰已過警訊）。")
        with fc2:
            factset_future_eps = st.number_input(
                f"FactSet {next_yr} EPS 中位數（選填，檢核高峰）",
                min_value=0.0,
                value=0.0,
                step=0.1,
                format="%.2f",
                key=f"sc_fs_{sid}",
            )

        # 防呆 3：景氣循環股辨識與常態 EPS 快捷切換
        auto_cyc = bool(
            prof.get("is_cyclical")
            or ("淨值" in (sm.get("recommended_method") or "") if sm else False)
            or ("PB" in (sm.get("recommended_method") or "").upper() if sm else False)
            or (not val["pe_river_series"])
        )
        cyc_c1, cyc_c2 = st.columns([1.2, 2.2])
        with cyc_c1:
            treat_as_cyclical = st.checkbox(
                "🔄 以景氣循環股檢視（改用常態 EPS 校正）",
                value=auto_cyc,
                key=f"sc_cyc_{sid}",
            )
        with cyc_c2:
            eps_src_opts = ["機構預估 EPS", "近3年常態中位數", "近5年常態中位數", "手動 / FactSet"]
            default_src_idx = 1 if (treat_as_cyclical and norm_eps_3y is not None) else 0
            eps_src_mode = st.radio(
                "安全圈基準 EPS 來源",
                eps_src_opts,
                index=default_src_idx,
                horizontal=True,
                key=f"sc_eps_mode_{sid}",
            )

        if treat_as_cyclical:
            st.info(
                f"🧭 **景氣循環股防呆提醒**：高景氣期低本益比容易造成估值陷阱，建議優先參考上方 **股價淨值比 (PB) 河流圖**"
                f"（目前位階：**{val['pb_river_zone']}**），並改用常態 EPS（近 3 年中位數 `{norm_eps_3y if norm_eps_3y is not None else '-'}` 元／近 5 年中位數 `{norm_eps_5y if norm_eps_5y is not None else '-'}` 元）試算安全價。"
            )

        # 自動帶入預設值（key 包含 eps_src_mode 確保切換時即時刷新）
        if eps_src_mode == "近3年常態中位數" and norm_eps_3y is not None:
            selected_eps_default = float(norm_eps_3y)
        elif eps_src_mode == "近5年常態中位數" and norm_eps_5y is not None:
            selected_eps_default = float(norm_eps_5y)
        elif eps_src_mode == "手動 / FactSet" and factset_future_eps > 0:
            selected_eps_default = float(factset_future_eps)
        else:
            selected_eps_default = float((sm.get("inst_eps") if sm else None) or val.get("ttm_eps") or 0.0)

        default_pe_safe = float((sm.get("pe_p25") if sm else None) or val["pe_multiples"].get("p25") or 12.0)
        default_pe_mid = float((sm.get("pe_p50") if sm else None) or val["pe_multiples"].get("p50") or val.get("current_pe") or 15.0)
        default_pe_watch = float((sm.get("pe_p75") if sm else None) or val["pe_multiples"].get("p75") or 20.0)

        sc_a1, sc_a2, sc_a3, sc_a4 = st.columns([1.4, 1, 1, 1])
        with sc_a1:
            sim_eps = st.number_input(
                f"套用預估 EPS（{eps_src_mode}）",
                value=selected_eps_default,
                step=0.1,
                format="%.2f",
                key=f"sc_eps_{sid}_{eps_src_mode}",
            )
        with sc_a2:
            sim_pe_safe = st.number_input("安全倍數 (P25)", value=default_pe_safe, min_value=1.0, max_value=150.0, step=0.5, key=f"sc_pe25_{sid}")
        with sc_a3:
            sim_pe_mid = st.number_input("合理倍數 (P50)", value=default_pe_mid, min_value=1.0, max_value=150.0, step=0.5, key=f"sc_pe50_{sid}")
        with sc_a4:
            sim_pe_watch = st.number_input("觀望倍數 (P75)", value=default_pe_watch, min_value=1.0, max_value=150.0, step=0.5, key=f"sc_pe75_{sid}")

        sc_b1, sc_b2, sc_b3 = st.columns([1.4, 1.8, 1])
        with sc_b1:
            sim_years = st.slider("幾年後（0 = 今年三個價）", min_value=0, max_value=5, value=0, step=1, key=f"sc_yr_{sid}")
        with sc_b2:
            preset_opts = ["0%", "5%", "10%", "保守8折(重估5Y)", "自己填"]
            g_choice = st.radio("每年成長率快捷選擇（成長率由你決定）", preset_opts, index=2, horizontal=True, key=f"sc_gmode_{sid}")
        with sc_b3:
            qual_note = data["qualitative_note"]
            if g_choice == "0%":
                sim_g = 0.0
            elif g_choice == "5%":
                sim_g = 5.0
            elif g_choice == "10%":
                sim_g = 10.0
            elif g_choice == "保守8折(重估5Y)":
                reval5 = (sm.get("reval_growth_5y_pct") if sm else None)
                sim_g = round(min(25.0, max(0.0, (reval5 * 0.8))) , 1) if reval5 is not None else 8.0
            else:
                sim_g = float(qual_note.get("industry_cagr", 8.0))
            sim_cagr = st.number_input("套用年成長率 (%)", value=float(sim_g), min_value=-50.0, max_value=80.0, step=0.5, key=f"sc_gval_{sid}_{g_choice}")

        cur_price = val.get("current_price") or (sm.get("price") if sm else None)
        if sim_eps > 0:
            tri = compute_safe_circle(sim_eps, sim_pe_safe, sim_pe_mid, sim_pe_watch, years=sim_years, annual_growth_pct=sim_cagr)
            lbl_prefix = "今年" if sim_years == 0 else f"{sim_years} 年後（未折現）"
            diff_safe_pct = ((cur_price - tri["safe"]) / tri["safe"] * 100.0) if (cur_price and tri["safe"] > 0) else None
            diff_txt = f"比安全價 {'便宜' if diff_safe_pct <= 0 else '貴'} {abs(diff_safe_pct):.1f}%" if diff_safe_pct is not None else ""
            s1, s2, s3, s4 = st.columns(4)
            s1.metric(f"{lbl_prefix} 安全價", f"{tri['safe']:,.2f} 元", diff_txt)
            s2.metric(f"{lbl_prefix} 合理價", f"{tri['reasonable']:,.2f} 元")
            s3.metric(f"{lbl_prefix} 觀望價", f"{tri['watch']:,.2f} 元")
            mos_mid = ((tri["reasonable"] - cur_price) / cur_price * 100.0) if (cur_price and cur_price > 0) else None
            s4.metric("合理價潛在空間", f"{mos_mid:+.1f}%" if mos_mid is not None else "-", "✅ ≥80% 達標" if (mos_mid is not None and mos_mid >= 80) else "")

            # 執行追價安全圈三大防呆綜合判定
            guard = evaluate_safe_circle_guardrails(
                current_price=cur_price,
                safe_price=tri["safe"],
                base_inst_eps=base_inst_eps,
                factset_future_eps=(factset_future_eps if factset_future_eps > 0 else None),
                ma60w_price=gov.get("ma60w_price"),
                tdcc_down_4w=bool(sm.get("tdcc_down_4w")) if sm else False,
                major_20d=(sm.get("major_20d") if sm else None),
                chip_force=(sm.get("chip_force") if sm else None),
                is_cyclical=treat_as_cyclical,
                recommended_method=(sm.get("recommended_method") if sm else None),
                has_pe_river=bool(val["pe_river_series"]),
            )
            if guard["peak_passed"] is True:
                st.error(f"🚨 **高峰已過／獲利轉衰警訊**：{guard['peak_message']}")
            elif guard["peak_passed"] is False:
                st.success(f"✅ **成長延續確認**：{guard['peak_message']}")

            if guard["falling_knife_alert"]:
                st.warning(
                    "⚠️ **價值浮現但左側防接刀提醒**：目前股價雖低於試算安全價，但以下條件尚未轉強，建議設觀察價等待或分批佈局：\n- "
                    + "\n- ".join(guard["falling_knife_reasons"])
                )

            # 保守 / 基準 / 樂觀 敏感度對照表（模糊的正確）
            if sim_years > 0:
                sens_rows = []
                for lbl_s, dg in [("保守 (g-3%)", -3.0), ("基準 (g)", 0.0), ("樂觀 (g+3%)", 3.0)]:
                    g_s = round(sim_cagr + dg, 1)
                    t_s = compute_safe_circle(sim_eps, sim_pe_safe, sim_pe_mid, sim_pe_watch, years=sim_years, annual_growth_pct=g_s)
                    mos_s = ((t_s["reasonable"] - cur_price) / cur_price * 100.0) if (cur_price and cur_price > 0) else None
                    sens_rows.append(
                        {
                            "情境": lbl_s,
                            "假設年成長": f"{g_s:.1f}%",
                            "安全價 (P25)": f"{t_s['safe']:,.2f}",
                            "合理價 (P50)": f"{t_s['reasonable']:,.2f}",
                            "觀望價 (P75)": f"{t_s['watch']:,.2f}",
                            "合理價空間": f"{mos_s:+.1f}%" if mos_s is not None else "-",
                        }
                    )
                st.dataframe(pd.DataFrame(sens_rows), use_container_width=True, hide_index=True)

            # 我的買進計畫卡
            with st.expander("📝 我的買進計畫卡（儲存至 SQLite，可透過 JSON 備份還原）", expanded=False):
                bp = get_buy_plan(sid, db_path=DB_PATH)
                with st.form(key=f"bp_form_{sid}"):
                    bp1, bp2, bp3 = st.columns(3)
                    with bp1:
                        bp_target = st.number_input("我想買在（元）", value=float(bp.get("target_price") or tri["safe"]), step=0.5, format="%.2f")
                    with bp2:
                        reason_opts = [
                            "不選",
                            "股價落在偏低區間",
                            "河流圖向上",
                            "條件瞄準對準了",
                            "長期價值還有空間（3～5 年安全圈）",
                            "熱門股，等它回落",
                            "其他",
                        ]
                        cur_r = bp.get("reason", "不選")
                        bp_reason = st.selectbox("買的理由", reason_opts, index=reason_opts.index(cur_r) if cur_r in reason_opts else 0)
                    with bp3:
                        next_opts = [
                            "不選",
                            "等股價到想買價",
                            "等財報出來",
                            "等河流圖轉向",
                            "等條件對準",
                            "每個月例行看一次",
                            "其他",
                        ]
                        cur_n = bp.get("next_check", "不選")
                        bp_next = st.selectbox("下次什麼時候再看", next_opts, index=next_opts.index(cur_n) if cur_n in next_opts else 0)
                    if st.form_submit_button("💾 儲存買進計畫"):
                        upsert_buy_plan(
                            sid,
                            {
                                "target_price": bp_target,
                                "reason": bp_reason,
                                "next_check": bp_next,
                                "snapshot_eps": sim_eps,
                                "snapshot_years": sim_years,
                                "snapshot_growth": sim_cagr,
                            },
                            db_path=DB_PATH,
                        )
                        st.success(f"已儲存 {sid} 的買進計畫（目標 {bp_target:.2f} 元）！")

    with sub_tabs[6]:
        st.subheader("第 3 層：半自動化質化檢核與利空辨識筆記")
        q_cur = get_qualitative_note(sid, db_path=DB_PATH)
        moat_cur = q_cur.get("moat_checks", {})
        with st.form(key=f"qual_form_{sid}"):
            qc1, qc2 = st.columns(2)
            with qc1:
                in_cagr = st.number_input("所屬產業未來 5～10 年預估 CAGR (%)", value=float(q_cur.get("industry_cagr", 8.0)), min_value=-30.0, max_value=100.0, step=0.5)
                in_leader = st.checkbox("確認為該細分領域前 1～3 大龍頭廠", value=bool(q_cur.get("is_leader", False)))
                bad_opts = {
                    "none": "無重大利空",
                    "fake_systematic": "假地雷：系統性風險／大盤股災（可分批承接）",
                    "fake_temporary": "假地雷：短期匯損／原物料／一次性事件（可分批承接）",
                    "watchlist": "留校察看：頻繁增減資／私募／不務正業",
                    "true_decay": "真地雷：本業衰退／產品被取代／誠信問題（應剔除）",
                }
                cur_bad = q_cur.get("bad_news_type", "none")
                in_bad = st.selectbox(
                    "利空屬性檢驗（艾蜜莉真假地雷判定）",
                    options=list(bad_opts.keys()),
                    format_func=lambda k: bad_opts[k],
                    index=list(bad_opts.keys()).index(cur_bad) if cur_bad in bad_opts else 0,
                )
            with qc2:
                st.write("**護城河與高進入門檻檢核（《價值覺醒》）**")
                m_cap = st.checkbox("高資本密集度", value=bool(moat_cur.get("high_capital", False)))
                m_tech = st.checkbox("技術與專利障礙", value=bool(moat_cur.get("tech_patent", False)))
                m_reg = st.checkbox("法規與特許執照限制", value=bool(moat_cur.get("regulation_license", False)))
                m_sw = st.checkbox("高客戶轉換成本", value=bool(moat_cur.get("switching_cost", False)))
                m_rd = st.checkbox("研發投入領先同業", value=bool(moat_cur.get("rd_leading", False)))

            in_notes = st.text_area("研究筆記（營收結構、法說會關鍵字、一次性損益備註）", value=q_cur.get("notes", ""), height=130)
            if st.form_submit_button("💾 儲存質化檢核筆記"):
                upsert_qualitative_note(
                    stock_id=sid,
                    industry_cagr=in_cagr,
                    moat_checks={
                        "high_capital": m_cap,
                        "tech_patent": m_tech,
                        "regulation_license": m_reg,
                        "switching_cost": m_sw,
                        "rd_leading": m_rd,
                    },
                    is_leader=in_leader,
                    bad_news_type=in_bad,
                    notes=in_notes,
                    db_path=DB_PATH,
                )
                st.success(f"已儲存 {sid} 的質化檢核與利空筆記！")


def render_batch_health_tab(style: str) -> None:
    """渲染多股體質批次掃描、同業 5 階層杜邦橫比與 JSON 備份頁籤。"""
    st.markdown("#### 🔎 多股體質批次掃描與同業 5 階層杜邦橫比")
    st.caption("💡 建議單次掃描 ≤ 25 檔以節省 FinMind API 額度（已快取個股不重覆消耗額度）。")

    watchlists = list_watchlists(db_path=DB_PATH)
    wl_map = {w["name"]: w for w in watchlists}

    c_wl1, c_wl2, c_wl3 = st.columns([1.6, 2, 1])
    with c_wl1:
        wl_name = st.selectbox("選擇觀察名單", options=list(wl_map.keys()), key="batch_wl_select")
    with c_wl2:
        default_str = ", ".join(wl_map[wl_name]["stock_ids"]) if wl_name in wl_map else "2330, 2912, 2317"
        ids_text = st.text_input("編輯或自訂掃描代碼（逗號分隔）", value=default_str, key="batch_ids_input")
    with c_wl3:
        batch_cagr = st.number_input("批次估價 CAGR (%)", value=8.0, min_value=-10.0, max_value=50.0, step=1.0, key="batch_cagr")

    parsed_ids = [s.strip().upper() for s in ids_text.replace("，", ",").split(",") if s.strip()]

    with st.expander("管理觀察名單與雲端 JSON 備份／還原（防止 Streamlit Cloud 休眠重置筆記）", expanded=False):
        nc1, nc2, nc3 = st.columns([2, 1, 1])
        with nc1:
            save_wl_name = st.text_input("名單名稱", value=wl_name, key="batch_save_wl_name")
        with nc2:
            st.write("")
            if st.button("儲存名單", key="btn_save_wl"):
                if save_wl_name.strip() and parsed_ids:
                    upsert_watchlist(save_wl_name.strip(), parsed_ids, db_path=DB_PATH)
                    st.success(f"已儲存「{save_wl_name}」")
                    st.rerun()
        with nc3:
            st.write("")
            if st.button("刪除此名單", key="btn_del_wl"):
                if wl_name in wl_map and not wl_map[wl_name]["is_preset"]:
                    delete_watchlist(wl_name, db_path=DB_PATH)
                    st.success(f"已刪除「{wl_name}」")
                    st.rerun()
                else:
                    st.warning("內建預設名單不可刪除，可另存新名單。")

        st.divider()
        bk1, bk2 = st.columns(2)
        with bk1:
            backup_json = json.dumps(export_user_data(db_path=DB_PATH), ensure_ascii=False, indent=2)
            st.download_button(
                "⬇️ 匯出質化筆記與自訂名單 (JSON)",
                data=backup_json,
                file_name="stock_health_backup.json",
                mime="application/json",
            )
        with bk2:
            uploaded = st.file_uploader("⬆️ 匯入還原 JSON 備份檔", type=["json"], key="upload_health_backup")
            if uploaded is not None:
                try:
                    payload = json.loads(uploaded.read().decode("utf-8"))
                    n_cnt, w_cnt = import_user_data(payload, db_path=DB_PATH)
                    st.success(f"已還原 {n_cnt} 筆質化筆記與 {w_cnt} 個自訂名單！")
                except Exception as exc:
                    st.error(f"匯入失敗：{exc}")

    force_b = st.checkbox("批次強制重新抓取最新 API 資料", value=False, key="batch_force_refresh")
    if len(parsed_ids) > 25:
        st.warning(f"目前共有 {len(parsed_ids)} 檔，建議拆成 ≤ 25 檔分批執行以保護每小時 API 額度。")

    if st.button("🚀 開始批次體質掃描與同業比較", type="primary", key="btn_run_batch"):
        with st.spinner(f"正在掃描 {len(parsed_ids)} 檔個股..."):
            res_batch = batch_scan_health(parsed_ids, style=style, cagr=batch_cagr, force_refresh=force_b)
            st.session_state["last_batch_result"] = res_batch

    batch_res = st.session_state.get("last_batch_result")
    if batch_res:
        rows = batch_res["rows"]
        medians = batch_res["peer_medians"]
        st.subheader("同業 5 階層杜邦中位數基準")
        pm1, pm2, pm3, pm4, pm5, pm6 = st.columns(6)
        pm1.metric("ROE 中位數", f"{medians.get('roe_ttm_pct')}%")
        pm2.metric("本業利潤率中位數", f"{medians.get('operating_margin_pct')}%")
        pm3.metric("資產周轉率中位數", f"{medians.get('asset_turnover')}x")
        pm4.metric("財務槓桿中位數", f"{medians.get('equity_multiplier')}x")
        pm5.metric("業外貢獻比中位數", f"{medians.get('non_op_ratio')}")
        pm6.metric("稅賦比中位數", f"{medians.get('tax_burden')}")

        df_b = pd.DataFrame(rows).rename(
            columns={
                "stock_id": "代碼",
                "stock_name": "名稱",
                "industry_category": "產業",
                "latest_price": "股價",
                "total_score": "體質總分",
                "grade": "等級",
                "critical_flag_count": "重大紅旗數",
                "emily_adjusted_passed": "艾蜜莉通過",
                "roe_ttm_pct": "ROE%",
                "operating_margin_pct": "本業利潤率%",
                "asset_turnover": "周轉率",
                "equity_multiplier": "槓桿",
                "non_op_ratio": "業外比",
                "ccc_days": "CCC天數",
                "ocf_to_ni_pct": "含金量%",
                "z_double_prime": "Z''值",
                "business_quadrant": "商業模式",
                "pe_river_zone": "PE河流位階",
                "five_year_mos_pct": "5年安全邊際%",
                "red_light_zone": "紅綠燈",
            }
        )
        show_cols = [c for c in ["代碼", "名稱", "產業", "股價", "體質總分", "等級", "重大紅旗數", "艾蜜莉通過", "ROE%", "本業利潤率%", "周轉率", "槓桿", "業外比", "CCC天數", "含金量%", "Z''值", "商業模式", "PE河流位階", "5年安全邊際%", "紅綠燈", "error"] if c in df_b.columns]
        st.dataframe(df_b[show_cols], use_container_width=True, hide_index=True)

        c_b1, c_b2 = st.columns([1.3, 1])
        with c_b1:
            st.plotly_chart(peer_dupont_comparison_chart(rows), use_container_width=True)
        with c_b2:
            q_pts = [
                {
                    "label": f"{r['stock_id']} {r['stock_name']}",
                    "op_margin_pct": r.get("operating_margin_pct"),
                    "asset_turnover": r.get("asset_turnover"),
                    "color": "#e53e3e" if r.get("critical_flag_count", 0) > 0 else "#2b6cb0",
                }
                for r in rows
                if not r.get("error")
            ]
            st.plotly_chart(quadrant_chart(q_pts, title="同業商業模式四象限比較"), use_container_width=True)

        jump_options = [f"{r['stock_id']} {r['stock_name']}" for r in rows if not r.get("error")]
        if jump_options:
            jc1, jc2 = st.columns([3, 1])
            with jc1:
                jump_pick = st.selectbox("快速切換該股同步檢視五線譜與體質健檢", jump_options, key="batch_jump_pick")
            with jc2:
                st.write("")
                st.write("")
                if st.button("📈 切換到此標的", key="btn_batch_jump", use_container_width=True, type="primary"):
                    picked = jump_pick.split(" ")[0]
                    st.session_state["symbol"] = picked
                    st.session_state.setdefault("loaded_health_codes", set()).add(picked)
                    st.rerun()


def render_market_temperature_tab() -> None:
    """渲染「全市場水位溫度計＆細分產業冷熱排行」主頁籤（0 FinMind 額度消耗）。"""
    st.markdown("#### 🌡️ 全市場水位溫度計與細分產業冷熱排行")
    snap = load_slim_snapshot()
    if not snap:
        st.info(
            "尚未載入阿勳 `最新名單.csv` 精簡快照。\n\n"
            "請點擊左側邊欄的 **「🔄 立即從雲端同步最新名單」**（自動從 Google Drive 抓取並壓縮），或手動上傳 `最新名單.csv`。"
        )
        return

    ms = snap["market_summary"]
    inds = snap["industry_summary"]
    stocks = snap["stocks"]

    st.caption(
        f"資料基準日：**`{snap.get('data_date') or '-'}`** ｜ "
        f"集保大戶日：`{snap.get('tdcc_date') or '-'}` ｜ "
        f"同步時間：`{snap.get('synced_at') or '-'}` ｜ "
        "0 次 FinMind API 消耗"
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("全市場總檔數", f"{ms['total_stocks']} 檔", f"具水位 {ms['has_zone_count']} 檔")
    k2.metric("安全價以下（低估＋偏低）", f"{ms['below_safe_count']} 檔", f"佔 {ms['below_safe_pct']:.1f}%")
    k3.metric("偏高以上（偏高＋高估＋警示）", f"{ms['above_high_count']} 檔", f"佔 {ms['above_high_pct']:.1f}%")
    zc = ms.get("zone_counts", {})
    k4.metric("低估 / 合理 / 警示", f"{zc.get('低估', 0)} / {zc.get('合理', 0)} / {zc.get('警示', 0)}")

    st.plotly_chart(market_water_level_chart(ms), use_container_width=True)

    min_cnt = st.slider("細分產業最小有水位檔數（過濾極小冷門分類）", min_value=1, max_value=20, value=3, key="mkt_min_ind_cnt")
    eligible_inds = [x for x in inds if x["has_zone"] >= min_cnt]

    c_cool, c_hot = st.columns(2)
    with c_cool:
        st.plotly_chart(industry_heat_chart(eligible_inds, mode="cool"), use_container_width=True)
    with c_hot:
        st.plotly_chart(industry_heat_chart(eligible_inds, mode="hot"), use_container_width=True)

    st.markdown("##### 🔎 點選細分產業檢視全部個股（依水位由低→高排序）")
    sorted_for_pick = sorted(eligible_inds, key=lambda x: (-x["cool_pct"], -x["has_zone"]))
    if not sorted_for_pick:
        st.info("目前篩選條件下無符合產業。")
        return

    ind_labels = [
        f"{x['industry']}（偏低以下 {x['cool_pct']:.1f}%｜偏高以上 {x['hot_pct']:.1f}%｜共 {x['has_zone']} 檔）"
        for x in sorted_for_pick
    ]
    pick_idx = st.selectbox("選擇細分產業", range(len(sorted_for_pick)), format_func=lambda i: ind_labels[i], key="mkt_ind_pick")
    sel_ind = sorted_for_pick[pick_idx]

    tbl_rows = []
    for code in sel_ind["stock_codes"]:
        it = stocks.get(code)
        if not it:
            continue
        tbl_rows.append(
            {
                "代碼": it["code"],
                "名稱": it["name"],
                "水位": it["price_zone"],
                "河向(PE)": it["pe_river_dir"],
                "股價": it["price"],
                "PE潛在報酬%": it["pe_mos_pct"],
                "機構EPS": it["inst_eps"],
                "預估成長%": it["inst_growth_pct"],
                "PEG": it["peg"],
                "5Y殖利率%": it["avg_5y_yield_pct"],
                "關注度": it["attention"],
                "籌碼力道": it["chip_force"],
                "千張大戶%": it["tdcc_1000_pct"],
                "大戶4週差": it["tdcc_1000_chg_4w"],
            }
        )
    st.dataframe(pd.DataFrame(tbl_rows), use_container_width=True, hide_index=True)

    jump_opts = [f"{r['代碼']} {r['名稱']}（{r['水位']}）" for r in tbl_rows]
    if jump_opts:
        jc1, jc2 = st.columns([3, 1])
        with jc1:
            j_pick = st.selectbox("一鍵跳轉查看該股五線譜、追價安全圈與體質健檢", jump_opts, key="mkt_jump_pick")
        with jc2:
            st.write("")
            st.write("")
            if st.button("📈 切換到此標的", key="btn_mkt_jump", use_container_width=True, type="primary"):
                p_code = j_pick.split(" ")[0]
                st.session_state["symbol"] = p_code
                st.rerun()


def render_position_sizing_tab(
    stock_id: str,
    display_name: str,
    current_price: float,
    resonance: Any,
    df_daily: pd.DataFrame | None,
    style: str,
) -> None:
    """渲染第 7 分頁：左側資金配置與分批（融合版加速曲線＋防碎單＋小艾 4 批對照＋自動財報煞車）。"""
    sid = stock_id.strip().upper()
    is_etf = sid.startswith("00")
    sm = get_stockman_entry(sid) if not is_etf else None

    g_cfg = get_position_sizing_global(db_path=DB_PATH)
    s_plan = get_position_plan(sid, db_path=DB_PATH)

    st.markdown(f"#### 💰 左側資金配置與分批試算（{sid} {display_name}）")
    st.caption(
        "融合 **小艾景氣燈號控倉（紅燈留 1/3 現金、個股封頂 20%）** ＋ "
        "**左側加速曲線 $C(x)=x^p$** ＋ **防碎單最小觸發門檻**，並保留 **小艾 9/8/7 折離散 4 批** 一鍵切換與對照（0 額外 API 消耗）。"
    )

    # 一鍵範本列（透過 version key 確保切換時表單數值立即刷新）
    ver = int(st.session_state.get("ps_form_ver", 0))
    tpl_override: dict[str, Any] = st.session_state.get("ps_tpl_override") or {}

    def _apply_tpl(cfg: dict[str, Any]) -> None:
        st.session_state["ps_tpl_override"] = cfg
        st.session_state["ps_form_ver"] = int(st.session_state.get("ps_form_ver", 0)) + 1

    st.caption("⚡ **快速範本**：")
    tc1, tc2, tc3, tc4, tc5 = st.columns([1, 1, 1, 1, 2])
    if tc1.button("20萬核心ETF", use_container_width=True, key="ps_tpl_20e"):
        _apply_tpl({"total_capital": 200000.0, "business_light": "red", "role": "etf", "etf_share_pct": 60.0, "base_ratio_pct": 50.0, "exponent_p": 1.5, "d_max_pct": 30.0, "min_trigger_pct": 5.0, "mode": "hybrid_curve"})
        st.rerun()
    if tc2.button("20萬小艾個股", use_container_width=True, key="ps_tpl_20s"):
        _apply_tpl({"total_capital": 200000.0, "business_light": "red", "role": "stock", "etf_share_pct": 60.0, "base_ratio_pct": 10.0, "exponent_p": 1.5, "d_max_pct": 30.0, "min_trigger_pct": 5.0, "mode": "hybrid_curve"})
        st.rerun()
    if tc3.button("50萬小艾個股", use_container_width=True, key="ps_tpl_50s"):
        _apply_tpl({"total_capital": 500000.0, "business_light": "red", "role": "stock", "etf_share_pct": 60.0, "base_ratio_pct": 10.0, "exponent_p": 1.5, "d_max_pct": 30.0, "min_trigger_pct": 5.0, "mode": "hybrid_curve"})
        st.rerun()
    if tc4.button("100萬智邦範例", use_container_width=True, key="ps_tpl_100s"):
        _apply_tpl({"total_capital": 1000000.0, "business_light": "red", "role": "stock", "etf_share_pct": 60.0, "base_ratio_pct": 10.0, "exponent_p": 1.5, "d_max_pct": 30.0, "min_trigger_pct": 5.0, "mode": "emily_steps"})
        st.rerun()
    if tpl_override and tc5.button("↩️ 恢復已儲存設定", key="ps_tpl_reset"):
        st.session_state["ps_tpl_override"] = {}
        st.session_state["ps_form_ver"] = ver + 1
        st.rerun()

    def _pick(key: str, default: Any) -> Any:
        if key in tpl_override:
            return tpl_override[key]
        if key in s_plan:
            return s_plan[key]
        if key in g_cfg:
            return g_cfg[key]
        return default

    default_role = "etf" if is_etf else "stock"
    default_base = 50.0 if is_etf else 10.0

    # --- ① 總資金與景氣燈號安全閥 ---
    with st.container(border=True):
        st.markdown("##### ① 總資金與景氣燈號安全閥")
        c1, c2, c3, c4 = st.columns([1.2, 1.5, 1.3, 1.2])
        with c1:
            total_capital = st.number_input(
                "手邊總投資本金（元）",
                min_value=10000.0,
                max_value=100_000_000.0,
                value=float(_pick("total_capital", 200000.0)),
                step=10000.0,
                format="%.0f",
                key=f"ps_cap_{ver}",
            )
        with c2:
            light_opts = ["red", "green"]
            cur_light = str(_pick("business_light", "red"))
            light_val = st.radio(
                "台灣景氣燈號（控總現金）",
                options=light_opts,
                index=light_opts.index(cur_light) if cur_light in light_opts else 0,
                format_func=lambda k: "🔴 黃紅/紅燈 (≥32分，留1/3現金)" if k == "red" else "🟢 綠燈以下 (≤31分，全額可用)",
                key=f"ps_light_{ver}",
            )
        with c3:
            role_opts = ["etf", "stock", "custom"]
            cur_role = str(tpl_override.get("role", s_plan.get("role", default_role)))
            role_val = st.selectbox(
                "標的定位角色",
                options=role_opts,
                index=role_opts.index(cur_role) if cur_role in role_opts else (0 if is_etf else 1),
                format_func=lambda k: {
                    "etf": "📊 核心 ETF（可調佔比）",
                    "stock": "🏢 衛星個股（小艾20%上限）",
                    "custom": "🎛️ 自訂本檔上限",
                }[k],
                key=f"ps_role_{sid}_{ver}",
            )
        with c4:
            etf_share_pct = float(_pick("etf_share_pct", 60.0))
            custom_budget = float(s_plan.get("custom_budget", total_capital * 0.2))
            if role_val == "etf":
                etf_share_pct = st.number_input(
                    "ETF 佔可用資金 (%)",
                    min_value=5.0,
                    max_value=100.0,
                    value=etf_share_pct,
                    step=5.0,
                    key=f"ps_etf_pct_{sid}_{ver}",
                )
            elif role_val == "custom":
                custom_budget = st.number_input(
                    "自訂本檔上限（元）",
                    min_value=0.0,
                    max_value=100_000_000.0,
                    value=float(custom_budget),
                    step=5000.0,
                    format="%.0f",
                    key=f"ps_cust_{sid}_{ver}",
                )
            else:
                st.metric("單檔規則上限", "可用資金 × 20%", "紅燈=總本金 13.3%")

    # --- ② 基準價快選與分批模式參數 ---
    with st.container(border=True):
        st.markdown("##### ② 基準價、分批模式與曲線參數")
        anchor_candidates: dict[str, float] = {"目前現價": round(float(current_price), 2)}
        if resonance is not None:
            if getattr(resonance, "staff_35y", None) is not None and resonance.staff_35y.latest_m1 > 0:
                anchor_candidates["3.5Y 五線譜 -1SD"] = round(float(resonance.staff_35y.latest_m1), 2)
            if getattr(resonance, "channel", None) is not None and resonance.channel.latest_lb > 0:
                anchor_candidates["樂活通道下緣"] = round(float(resonance.channel.latest_lb), 2)
        if sm and sm.get("pe_safe") and float(sm["pe_safe"]) > 0:
            anchor_candidates["追價安全圈安全價"] = round(float(sm["pe_safe"]), 2)
        anchor_candidates["手動輸入"] = float(s_plan.get("anchor_price", round(float(current_price), 2)))

        a_opts = list(anchor_candidates.keys())
        saved_anchor_mode = s_plan.get("anchor_mode", "目前現價")
        ac1, ac2, ac3 = st.columns([2.2, 1.0, 1.5])
        with ac1:
            anchor_mode = st.radio(
                "左側計算基準價（100% 起算點）",
                options=a_opts,
                index=a_opts.index(saved_anchor_mode) if saved_anchor_mode in a_opts else 0,
                horizontal=True,
                key=f"ps_amode_{sid}_{ver}",
            )
        with ac2:
            anchor_price = st.number_input(
                "基準價（元）",
                min_value=0.01,
                value=float(anchor_candidates[anchor_mode]),
                step=0.5,
                format="%.2f",
                key=f"ps_anchor_{sid}_{anchor_mode}_{ver}",
            )
        with ac3:
            mode_opts = ["hybrid_curve", "emily_steps"]
            cur_mode = str(tpl_override.get("mode", s_plan.get("mode", "hybrid_curve")))
            mode_val = st.radio(
                "執行模式（可隨時對照）",
                options=mode_opts,
                index=mode_opts.index(cur_mode) if cur_mode in mode_opts else 0,
                format_func=lambda k: "📈 融合版（曲線＋防碎單）" if k == "hybrid_curve" else "🪜 小艾離散 4 批（9/8/7折）",
                key=f"ps_mode_{sid}_{ver}",
            )

        p1, p2, p3, p4 = st.columns(4)
        with p1:
            base_ratio_pct = st.slider(
                "第一批／底倉比例 (%)",
                min_value=0,
                max_value=80,
                value=int(round(float(tpl_override.get("base_ratio_pct", s_plan.get("base_ratio_pct", default_base))))),
                step=5,
                key=f"ps_base_{sid}_{ver}",
            )
        with p2:
            exponent_p = st.slider(
                "曲線加速指數 p",
                min_value=0.8,
                max_value=2.5,
                value=float(tpl_override.get("exponent_p", s_plan.get("exponent_p", 1.5))),
                step=0.1,
                help="p=1 為等比線性；p=1.5 越跌買越重（最貼近小艾 1:2:3:4）；p=2 更重壓深跌區。",
                key=f"ps_exp_{sid}_{ver}",
            )
        with p3:
            d_max_pct = st.slider(
                "極限跌幅 D_max (%)",
                min_value=15,
                max_value=50,
                value=int(round(float(tpl_override.get("d_max_pct", s_plan.get("d_max_pct", 30.0))))),
                step=5,
                key=f"ps_dmax_{sid}_{ver}",
            )
        with p4:
            min_trigger_pct = st.slider(
                "防碎單門檻（%上限）",
                min_value=0.0,
                max_value=15.0,
                value=float(tpl_override.get("min_trigger_pct", s_plan.get("min_trigger_pct", 5.0))),
                step=0.5,
                help="僅在融合版生效：應補買差額須達「本檔可用上限 × 此百分比」才建議出手，設 0 則關閉。",
                key=f"ps_trig_{sid}_{ver}",
            )

        h1, h2 = st.columns(2)
        with h1:
            existing_holding_val = st.number_input(
                "既有持有金額（元，會併入單檔上限扣除）",
                min_value=0.0,
                value=float(s_plan.get("existing_holding_val", 0.0)),
                step=1000.0,
                format="%.0f",
                key=f"ps_exist_{sid}_{ver}",
            )
        with h2:
            curve_invested_val = st.number_input(
                "本波曲線已投入金額（元，已執行加碼總額）",
                min_value=0.0,
                value=float(s_plan.get("curve_invested_val", 0.0)),
                step=1000.0,
                format="%.0f",
                key=f"ps_inv_{sid}_{ver}",
            )

    # --- ③ 自動四重基本面煞車器（0 額外 FinMind 消耗） ---
    health_data_cached: dict[str, Any] | None = None
    if not is_etf:
        loaded_set: set[str] = st.session_state.setdefault("loaded_health_codes", set())
        if has_cached_health(sid):
            try:
                health_data_cached = analyze_stock(
                    stock_id=sid,
                    style=style,
                    external_prices_df=df_daily,
                ).model_dump()
            except Exception:
                health_data_cached = None

    brakes = evaluate_position_brakes(sid, health_data=health_data_cached, sm=sm)
    hard_brake_active = False
    manual_brake_reasons: list[str] = []

    if not is_etf:
        with st.container(border=True):
            bc_top1, bc_top2 = st.columns([3.2, 1.3])
            with bc_top1:
                st.markdown("##### ③ 自動四重基本面煞車器（個股必看）")
            with bc_top2:
                if not brakes["has_cached_health"]:
                    if st.button("🚀 載入財報啟用完整煞車", key=f"ps_load_hp_{sid}", use_container_width=True):
                        loaded_set.add(sid)
                        try:
                            analyze_stock(stock_id=sid, style=style, external_prices_df=df_daily)
                            st.rerun()
                        except Exception as exc:
                            st.error(f"載入財報失敗：{exc}")
                else:
                    st.caption("🟢 已自動連線財報快取（0 API）")

            b1, b2, b3, b4 = st.columns(4)
            with b1:
                chk_emily = st.checkbox(
                    "10 項體質警示 ≤ 3 項",
                    value=bool(brakes["emily_ok"]),
                    key=f"ps_brk_emily_{sid}_{int(bool(brakes['has_cached_health']))}",
                )
            with b2:
                chk_rev = st.checkbox(
                    "最新月營收未年減 (YoY≥0)",
                    value=bool(brakes["rev_yoy_ok"]),
                    key=f"ps_brk_rev_{sid}_{int(bool(brakes['has_cached_health']))}",
                )
            with b3:
                bm = brakes["summary_metrics"]
                dio_list = bm.get("dio_series")
                dio_txt = " → ".join(f"{x:.1f}" for x in dio_list) if dio_list else "未載入財報"
                st.metric("DIO 存貨天數", dio_txt if dio_list else "-", "連升警戒" if brakes["dio_warning"] else "正常/觀察")
            with b4:
                st.metric(
                    "機構 EPS 動能",
                    bm.get("inst_eps_status") or "-",
                    f"距高點 {bm['inst_eps_dd_peak']:+.2f}%" if bm.get("inst_eps_dd_peak") is not None else "",
                )

            if not chk_emily:
                manual_brake_reasons.append("10 項體質警示超過 3 項")
            if not chk_rev:
                manual_brake_reasons.append("最新月營收年減衰退")
            hard_brake_active = bool(manual_brake_reasons)

            for sw in brakes["soft_warnings"]:
                st.warning(f"⚠️ {sw}")
    else:
        st.caption("ℹ️ ETF 標的免除個股 10 項體質與月營收煞車，專注執行左側紀律分批即可。")

    # --- 核心試算 ---
    plan = compute_allocation_plan(
        total_capital=total_capital,
        business_light=light_val,
        role=role_val,
        etf_share_pct=etf_share_pct,
        custom_budget=custom_budget,
        base_ratio_pct=float(base_ratio_pct),
        anchor_price=anchor_price,
        current_price=float(current_price),
        existing_holding_val=existing_holding_val,
        curve_invested_val=curve_invested_val,
        mode=mode_val,
        exponent_p=exponent_p,
        d_max_pct=float(d_max_pct),
        min_trigger_pct=min_trigger_pct,
        hard_brake_active=hard_brake_active,
        brake_reasons=manual_brake_reasons,
    )

    # --- ④ 全景資金條 ＋ 今日下單行動卡 ＋ 對照曲線圖 ---
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("總投資本金", f"{plan['total_capital']:,.0f} 元", "紅燈留1/3" if light_val == "red" else "綠燈全額")
    k2.metric("景氣防禦現金", f"{plan['defense_cash']:,.0f} 元", f"可用 {plan['investable_capital']:,.0f}")
    k3.metric("本檔規則上限", f"{plan['role_cap']:,.0f} 元", f"扣既有後剩 {plan['effective_cap']:,.0f}")
    k4.metric("底倉 / 曲線彈藥", f"{plan['direct_budget']:,.0f} / {plan['curve_budget']:,.0f}", f"距基準 -{plan['drop_pct']:.2f}%")

    status = plan["action_status"]
    banner_txt = f"**{plan['action_title']}**\n\n{plan['action_detail']}"
    if status == "buy":
        st.success(banner_txt)
    elif status in ("braked", "cap_full"):
        st.error(banner_txt)
    elif status in ("below_min_trigger", "under_one_share"):
        st.warning(banner_txt)
    else:
        st.info(banner_txt)

    st.plotly_chart(
        position_sizing_curve_chart(
            plan["curve_points"],
            current_drop_pct=plan["drop_pct"],
            current_target_total=plan["active_target_total"],
            mode=mode_val,
        ),
        use_container_width=True,
    )

    st.markdown("##### 📊 小艾 9/8/7 折離散 4 批 vs. 融合版加速曲線對照表")
    df_sched = pd.DataFrame(
        [
            {
                "批次": r["batch"],
                "觸發跌幅": f"-{r['drop_pct']:.0f}%",
                "觸發價位": f"{r['trigger_price']:,.2f}",
                "小艾單批金額": f"{r['emily_step_amt']:,.0f}",
                "約可買股數": f"{r['emily_step_shares']:,}",
                "小艾累計目標": f"{r['emily_cum_amt']:,.0f} ({r['emily_cum_pct']:.0f}%)",
                "曲線累計目標": f"{r['curve_cum_amt']:,.0f}",
                "曲線−小艾": f"{r['diff_amt']:+,.0f}",
                "狀態": "✅ 已觸達" if r["reached"] else "⏳ 等待中",
            }
            for r in plan["emily_schedule"]
        ]
    )
    st.dataframe(df_sched, use_container_width=True, hide_index=True)

    # --- ⑤ 儲存設定與單筆加碼記帳 ---
    sc_col1, sc_col2 = st.columns([1.4, 2.6])
    with sc_col1:
        if st.button("💾 儲存本金與本標的設定", type="primary", use_container_width=True, key=f"ps_save_{sid}"):
            save_position_sizing_global(
                {
                    "total_capital": total_capital,
                    "business_light": light_val,
                    "etf_share_pct": etf_share_pct,
                },
                db_path=DB_PATH,
            )
            upsert_position_plan(
                sid,
                {
                    "role": role_val,
                    "etf_share_pct": etf_share_pct,
                    "custom_budget": custom_budget,
                    "anchor_mode": anchor_mode,
                    "anchor_price": anchor_price,
                    "mode": mode_val,
                    "base_ratio_pct": float(base_ratio_pct),
                    "exponent_p": float(exponent_p),
                    "d_max_pct": float(d_max_pct),
                    "min_trigger_pct": float(min_trigger_pct),
                    "existing_holding_val": float(existing_holding_val),
                    "curve_invested_val": float(curve_invested_val),
                    "trades": list(s_plan.get("trades") or []),
                },
                db_path=DB_PATH,
            )
            st.session_state["ps_tpl_override"] = {}
            st.success(f"已儲存 {sid} 的左側資金配置與全域本金設定！（可至「多股體質批次」匯出 JSON 備份）")

    with st.expander("➕ 記錄本次已執行買進（自動累加至曲線已投入金額）", expanded=False):
        with st.form(key=f"ps_trade_form_{sid}"):
            tf1, tf2, tf3 = st.columns(3)
            with tf1:
                t_price = st.number_input("成交單價（元）", min_value=0.01, value=float(current_price), step=0.5, format="%.2f")
            with tf2:
                t_shares = st.number_input("成交股數", min_value=1, value=max(1, int(plan["recommended_shares"] or 1)), step=1)
            with tf3:
                t_note = st.text_input("備註", value=f"跌幅 -{plan['drop_pct']:.1f}% 補買")
            if st.form_submit_button("✅ 新增買進紀錄並更新已投入"):
                amt = round(float(t_price) * int(t_shares), 2)
                trades = list(s_plan.get("trades") or [])
                trades.append(
                    {
                        "date": pd.Timestamp.now().strftime("%Y-%m-%d"),
                        "price": round(float(t_price), 2),
                        "shares": int(t_shares),
                        "amount": amt,
                        "note": t_note.strip(),
                    }
                )
                new_inv = round(float(curve_invested_val) + amt, 2)
                upsert_position_plan(
                    sid,
                    {
                        **s_plan,
                        "role": role_val,
                        "anchor_mode": anchor_mode,
                        "anchor_price": anchor_price,
                        "mode": mode_val,
                        "base_ratio_pct": float(base_ratio_pct),
                        "exponent_p": float(exponent_p),
                        "d_max_pct": float(d_max_pct),
                        "min_trigger_pct": float(min_trigger_pct),
                        "existing_holding_val": float(existing_holding_val),
                        "curve_invested_val": new_inv,
                        "trades": trades,
                    },
                    db_path=DB_PATH,
                )
                st.session_state["ps_form_ver"] = ver + 1
                st.success(f"已記錄買進 {int(t_shares):,} 股（金額 {amt:,.0f} 元），累計已投入更新為 {new_inv:,.0f} 元！")
                st.rerun()

        trades_list = list(s_plan.get("trades") or [])
        if trades_list:
            st.dataframe(
                pd.DataFrame(trades_list).rename(
                    columns={"date": "日期", "price": "成交價", "shares": "股數", "amount": "金額", "note": "備註"}
                ),
                use_container_width=True,
                hide_index=True,
            )
