from __future__ import annotations

import json
from typing import Any

import pandas as pd
import streamlit as st

from src.health.charts import (
    cashflow_chart,
    ccc_chart,
    dupont_chart,
    monthly_revenue_chart,
    peer_dupont_comparison_chart,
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
    get_qualitative_note,
    import_user_data,
    list_watchlists,
    upsert_qualitative_note,
    upsert_watchlist,
)
from src.health.service import analyze_stock, batch_scan_health, has_cached_health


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
        st.caption(f"集保大戶說明：{gov.get('large_holder_note', '')}")
        if gov.get("weekly_series"):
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

        st.markdown("#### 3. 阿勳「5 年長期價值 × 安全邊際」試算機")
        qual_note = data["qualitative_note"]
        fy_c1, fy_c2, fy_c3 = st.columns(3)
        with fy_c1:
            sim_eps = st.number_input("基期近 12 月 EPS（可手動扣一次性業外）", value=float(val["ttm_eps"] or 0.0), step=0.1, format="%.2f", key=f"eps_{sid}")
        with fy_c2:
            sim_cagr = st.number_input("預估未來 5 年產業 CAGR (%)", value=float(qual_note.get("industry_cagr", 8.0)), min_value=-20.0, max_value=80.0, step=1.0, key=f"cagr_{sid}")
        with fy_c3:
            default_pe = float((val["pe_multiples"].get("p75") if sim_cagr >= 15 else val["pe_multiples"].get("p50")) or val["current_pe"] or 15.0)
            sim_pe = st.number_input("目標本益比倍數 (P50~P75)", value=default_pe, min_value=1.0, max_value=100.0, step=0.5, key=f"pe_{sid}")

        if sim_eps > 0 and val.get("current_price"):
            eps_5y = sim_eps * ((1.0 + sim_cagr / 100.0) ** 5)
            lt_val = eps_5y * sim_pe
            mos_pct = (lt_val - val["current_price"]) / val["current_price"] * 100.0
            s1, s2, s3, s4 = st.columns(4)
            s1.metric("預估 5 年後 EPS", f"{eps_5y:.2f} 元")
            s2.metric("五年長期價值", f"{lt_val:.2f} 元")
            s3.metric("長期安全邊際", f"{mos_pct:.1f}%")
            s4.metric("達標判定", "✅ ≥80% 價值覺醒達標" if mos_pct >= 80 else ("🟡 正安全邊際" if mos_pct > 0 else "🔴 已提前反映"))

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
