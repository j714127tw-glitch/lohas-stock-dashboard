"""樂活五線譜・樂活通道・週KD・共振與回測系統（Streamlit 互動儀表板）。"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from src.backtest import run_backtest
from src.chart_component import build_echarts_html
from src.data_fetcher import (
    fetch_fundamentals,
    fetch_stock_history,
    is_tw_symbol,
    search_tw_stocks,
)
from src.health.config import DB_PATH, STYLE_WEIGHTS
from src.health.data_fetcher import resolve_finmind_token
from src.health.database import get_setting, init_db, set_setting
from src.health.eps_revision import (
    INST_EPS_HISTORY_PATH,
    import_inst_history_from_files,
    load_inst_eps_history,
    merge_snapshot_into_history,
)
from src.health.stockman_sync import (
    load_slim_snapshot,
    parse_stockman_csv_bytes,
    save_slim_snapshot,
    sync_from_gdrive,
)
from src.health.ui import (
    render_batch_health_tab,
    render_health_tab,
    render_market_temperature_tab,
    render_position_sizing_tab,
)
from src.indicators import (
    compute_best_signal_streak,
    compute_bias,
    compute_five_line,
    compute_mtm,
    compute_obv,
    evaluate_resonance,
)
from src.scanner import LATEST_SCAN_PATH, run_batch_scan
from src.us_scanner import LATEST_US_SCAN_PATH, run_us_batch_scan

st.set_page_config(
    page_title="台股樂活五線譜與共振回測系統",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# 自訂 CSS 讓卡片與手機版排版更清晰
st.markdown(
    """
    <style>
    .metric-card {
        background-color: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 14px 16px;
        margin-bottom: 8px;
        min-height: 178px;
    }
    .card-cool {
        background-color: #f0fdf4;
        border: 1px solid #bbf7d0;
        border-left: 5px solid #16a34a;
    }
    .card-hot {
        background-color: #fef2f2;
        border: 1px solid #fecaca;
        border-left: 5px solid #dc2626;
    }
    .card-good {
        background-color: #f0fdfa;
        border: 1px solid #99f6e4;
        border-left: 5px solid #0d9488;
    }
    .card-warn {
        background-color: #fffbeb;
        border: 1px solid #fde68a;
        border-left: 5px solid #d97706;
    }
    .metric-title {
        font-size: 0.85rem;
        color: #64748b;
        margin-bottom: 4px;
    }
    .metric-value {
        font-size: 1.15rem;
        font-weight: 700;
        color: #0f172a;
    }
    .metric-sub {
        font-size: 0.8rem;
        color: #475569;
        margin-top: 2px;
    }
    .badge-ok {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        background-color: #dcfce7;
        color: #166534;
        font-weight: 600;
        font-size: 0.85rem;
    }
    .badge-warn {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        background-color: #fef9c3;
        color: #854d0e;
        font-weight: 600;
        font-size: 0.85rem;
    }
    .badge-off {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        background-color: #f1f5f9;
        color: #475569;
        font-weight: 600;
        font-size: 0.85rem;
    }
    /* 第二層巢狀子頁籤（個股體質 7 個子頁籤）獨立底色區隔，避免與上方主頁籤誤按 */
    div[data-testid="stTabs"] div[data-testid="stTabs"] div[role="tablist"] {
        background-color: #eef4ff;
        border: 1px solid #bfdbfe;
        border-radius: 10px;
        padding: 6px 8px;
        gap: 6px;
        flex-wrap: wrap;
    }
    div[data-testid="stTabs"] div[data-testid="stTabs"] button[role="tab"] {
        background-color: #ffffff;
        border: 1px solid #cbd5e1;
        border-radius: 8px;
        padding: 5px 12px;
        color: #1e293b;
        font-size: 0.88rem;
        font-weight: 500;
        transition: all 0.15s ease;
    }
    div[data-testid="stTabs"] div[data-testid="stTabs"] button[role="tab"]:hover {
        background-color: #dbeafe;
        border-color: #93c5fd;
        color: #1d4ed8;
    }
    div[data-testid="stTabs"] div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
        background-color: #2563eb;
        border-color: #1d4ed8;
        color: #ffffff;
        font-weight: 700;
    }
    div[data-testid="stTabs"] div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] p {
        color: #ffffff !important;
    }
    div[data-testid="stTabs"] div[data-testid="stTabs"] div[data-baseweb="tab-highlight"] {
        display: none;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _build_unified_hovertemplate() -> str:
    """建立統一順序的跨圖表懸停提示格式。"""
    return (
        "<b>%{x|%Y/%m/%d}</b><br>"
        "<span style='color:#0f172a;'>●</span> 還原收盤：<b>%{customdata[0]:.2f}</b><br>"
        "<span style='color:#64748b;'>●</span> 原始收盤：%{customdata[1]:.2f}<br>"
        "─────────────<br>"
        "<span style='color:#dc2626;'>●</span> 樂觀 (+2SD)：%{customdata[2]:.2f}<br>"
        "<span style='color:#f59e0b;'>●</span> 相對樂觀 (+1SD)：%{customdata[3]:.2f}<br>"
        "<span style='color:#475569;'>●</span> 趨勢 (TL)：%{customdata[4]:.2f}<br>"
        "<span style='color:#10b981;'>●</span> 相對悲觀 (-1SD)：%{customdata[5]:.2f}<br>"
        "<span style='color:#2563eb;'>●</span> 悲觀 (-2SD)：%{customdata[6]:.2f}<br>"
        "─────────────<br>"
        "<span style='color:#0d9488;'>●</span> 通道上緣：%{customdata[7]:.2f}<br>"
        "<span style='color:#ea580c;'>●</span> 20週均線：%{customdata[8]:.2f}<br>"
        "<span style='color:#0d9488;'>●</span> 通道下緣：%{customdata[9]:.2f}<br>"
        "─────────────<br>"
        "<span style='color:#2563eb;'>●</span> 週 K：%{customdata[10]:.1f}<br>"
        "<span style='color:#f97316;'>●</span> 週 D：%{customdata[11]:.1f}"
        "<extra></extra>"
    )


def plot_synced_charts(
    res: FiveLineResult,
    df_daily: pd.DataFrame,
    df_ch: pd.DataFrame,
    df_kd: pd.DataFrame,
    title_prefix: str,
    touch_inspect_mode: bool = True,
) -> go.Figure:
    """繪製三圖同步縮放圖表（樂活五線譜 + 樂活通道 + 週KD），並提供跨圖貫穿十字線與底部日期拉桿。"""
    df_staff = res.df.copy()
    start_dt = df_staff.index[0]
    end_dt = df_staff.index[-1]

    # 準備日線對齊的所有數據（確保任意位置移動皆可顯示完整三種表格數值）
    if "RawClose" in df_daily.columns:
        df_staff["RawClose"] = df_daily["RawClose"].reindex(df_staff.index).ffill().bfill()
    else:
        df_staff["RawClose"] = df_staff["Close"]

    df_staff["UB"] = df_ch["UB"].reindex(df_staff.index).ffill().bfill()
    df_staff["MA20"] = df_ch["MA20"].reindex(df_staff.index).ffill().bfill()
    df_staff["LB"] = df_ch["LB"].reindex(df_staff.index).ffill().bfill()
    df_staff["WeekK"] = df_kd["K"].reindex(df_staff.index).ffill().bfill()
    df_staff["WeekD"] = df_kd["D"].reindex(df_staff.index).ffill().bfill()

    custom_cols = [
        "Close", "RawClose",
        "TL_P2", "TL_P1", "TL", "TL_M1", "TL_M2",
        "UB", "MA20", "LB",
        "WeekK", "WeekD",
    ]
    daily_customdata = df_staff[custom_cols].to_numpy()

    ch_sub = df_ch.loc[(df_ch.index >= start_dt) & (df_ch.index <= end_dt)]
    kd_sub = df_kd.loc[(df_kd.index >= start_dt) & (df_kd.index <= end_dt)]

    hover_tpl = _build_unified_hovertemplate()

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.05,
        row_heights=[0.44, 0.34, 0.22],
        subplot_titles=(
            f"樂活五線譜（{res.years:g}年：{start_dt:%Y/%m/%d} ~ {end_dt:%Y/%m/%d}）",
            "樂活通道（週線 4 位階）",
            "週 KD（9 週）",
        ),
    )

    # --- Row 1: 樂活五線譜 ---
    lines_cfg = [
        ("TL_P2", f"樂觀 (+2SD) {res.latest_p2:.2f}", "#dc2626", "solid", 1.6, res.latest_p2, "樂觀"),
        ("TL_P1", f"相對樂觀 (+1SD) {res.latest_p1:.2f}", "#f59e0b", "solid", 1.5, res.latest_p1, "相對樂觀"),
        ("TL", f"趨勢線 (TL) {res.latest_tl:.2f}", "#475569", "dash", 1.6, res.latest_tl, "趨勢"),
        ("TL_M1", f"相對悲觀 (-1SD) {res.latest_m1:.2f}", "#10b981", "solid", 1.5, res.latest_m1, "相對悲觀"),
        ("TL_M2", f"悲觀 (-2SD) {res.latest_m2:.2f}", "#2563eb", "solid", 1.6, res.latest_m2, "悲觀"),
    ]
    for col, name, color, dash, width, _, _ in lines_cfg:
        fig.add_trace(
            go.Scatter(
                x=df_staff.index,
                y=df_staff[col],
                mode="lines",
                name=name,
                line=dict(color=color, width=width, dash=dash),
                hoverinfo="skip",
            ),
            row=1,
            col=1,
        )

    fig.add_trace(
        go.Scatter(
            x=df_staff.index,
            y=df_staff["Close"],
            mode="lines",
            name=f"還原收盤 {res.latest_close:.2f}",
            line=dict(color="#0f172a", width=2.0),
            customdata=daily_customdata,
            hovertemplate=hover_tpl,
        ),
        row=1,
        col=1,
    )

    # --- Row 2: 樂活通道（繪製平滑週線 + 透明日線負責 1 天 1 格統一提示） ---
    latest_ub = float(ch_sub["UB"].iloc[-1]) if not ch_sub.empty else float(df_staff["UB"].iloc[-1])
    latest_ma20 = float(ch_sub["MA20"].iloc[-1]) if not ch_sub.empty else float(df_staff["MA20"].iloc[-1])
    latest_lb = float(ch_sub["LB"].iloc[-1]) if not ch_sub.empty else float(df_staff["LB"].iloc[-1])

    if not ch_sub.empty:
        latest_ch = ch_sub.iloc[-1]
        fig.add_trace(
            go.Scatter(
                x=ch_sub.index,
                y=ch_sub["UB"],
                mode="lines",
                name=f"通道上緣 {latest_ub:.2f}",
                line=dict(color="#0d9488", width=1.6),
                hoverinfo="skip",
            ),
            row=2,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=ch_sub.index,
                y=ch_sub["LB"],
                mode="lines",
                name=f"通道下緣 {latest_lb:.2f}",
                line=dict(color="#0d9488", width=1.6),
                fill="tonexty",
                fillcolor="rgba(13, 148, 136, 0.08)",
                hoverinfo="skip",
            ),
            row=2,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=ch_sub.index,
                y=ch_sub["MA20"],
                mode="lines",
                name=f"20週均線 {latest_ma20:.2f}",
                line=dict(color="#ea580c", width=1.6, dash="dash"),
                hoverinfo="skip",
            ),
            row=2,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=ch_sub.index,
                y=ch_sub["Close"],
                mode="lines",
                name=f"週收盤 {latest_ch['Close']:.2f}",
                line=dict(color="#0f172a", width=1.8),
                hoverinfo="skip",
                showlegend=False,
            ),
            row=2,
            col=1,
        )

    # Row 2 透明日線錨點（確保 1 天 1 格顯示統一數據卡片，不影響平滑週線視覺）
    fig.add_trace(
        go.Scatter(
            x=df_staff.index,
            y=df_staff["Close"],
            mode="lines",
            line=dict(color="rgba(0,0,0,0)", width=0),
            opacity=0,
            customdata=daily_customdata,
            hovertemplate=hover_tpl,
            showlegend=False,
        ),
        row=2,
        col=1,
    )

    # --- Row 3: 週 KD（繪製平滑週線 + 透明日線負責 1 天 1 格統一提示） ---
    latest_k = float(kd_sub["K"].iloc[-1]) if not kd_sub.empty else float(df_staff["WeekK"].iloc[-1])
    latest_d = float(kd_sub["D"].iloc[-1]) if not kd_sub.empty else float(df_staff["WeekD"].iloc[-1])

    if not kd_sub.empty:
        fig.add_trace(
            go.Scatter(
                x=kd_sub.index,
                y=kd_sub["K"],
                mode="lines",
                name=f"週 K ({latest_k:.1f})",
                line=dict(color="#2563eb", width=1.8),
                hoverinfo="skip",
            ),
            row=3,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=kd_sub.index,
                y=kd_sub["D"],
                mode="lines",
                name=f"週 D ({latest_d:.1f})",
                line=dict(color="#f97316", width=1.8),
                hoverinfo="skip",
            ),
            row=3,
            col=1,
        )

    # Row 3 透明日線錨點（確保 1 天 1 格顯示統一數據卡片）
    fig.add_trace(
        go.Scatter(
            x=df_staff.index,
            y=df_staff["WeekK"],
            mode="lines",
            line=dict(color="rgba(0,0,0,0)", width=0),
            opacity=0,
            customdata=daily_customdata,
            hovertemplate=hover_tpl,
            showlegend=False,
        ),
        row=3,
        col=1,
    )

    fig.add_hline(y=80, line_dash="dot", line_color="#ef4444", row=3, col=1)
    fig.add_hline(y=20, line_dash="dot", line_color="#10b981", row=3, col=1)

    # 右側線條末端標籤（五線譜）
    for _, _, color, _, _, val, short_lbl in lines_cfg:
        fig.add_annotation(
            x=1.005,
            xref="x domain",
            y=val,
            yref="y",
            text=f"{short_lbl} {val:.2f}",
            showarrow=False,
            xanchor="left",
            font=dict(size=10, color=color),
        )

    # 右側線條末端標籤（樂活通道）
    for val_ch, lbl_txt, clr in [
        (latest_ub, "上緣", "#0d9488"),
        (latest_ma20, "20週均", "#ea580c"),
        (latest_lb, "下緣", "#0d9488"),
    ]:
        fig.add_annotation(
            x=1.005,
            xref="x2 domain",
            y=val_ch,
            yref="y2",
            text=f"{lbl_txt} {val_ch:.2f}",
            showarrow=False,
            xanchor="left",
            font=dict(size=10, color=clr),
        )

    # 快捷時間按鈕（綁定在主軸 xaxis3 上以確保所有區間與 rangeslider 同步）+ 底部日期拉桿
    rangeselector_cfg = dict(
        buttons=[
            dict(count=1, label="1M", step="month", stepmode="backward"),
            dict(count=3, label="3M", step="month", stepmode="backward"),
            dict(count=6, label="6M", step="month", stepmode="backward"),
            dict(count=1, label="YTD", step="year", stepmode="todate"),
            dict(count=1, label="1Y", step="year", stepmode="backward"),
            dict(step="all", label="All"),
        ],
        bgcolor="#f8fafc",
        activecolor="#0f766e",
        font=dict(size=11),
        x=0,
        y=1.045,
    )

    fig.update_layout(
        height=880,
        margin=dict(l=8, r=92, t=58, b=16),
        showlegend=False,
        dragmode=False if touch_inspect_mode else "zoom",
        hovermode="x",
        hoversubplots="axis",
        hoverlabel=dict(
            bgcolor="rgba(255, 255, 255, 0.96)",
            bordercolor="#cbd5e1",
            font=dict(size=12, color="#0f172a"),
            align="left",
        ),
        plot_bgcolor="#ffffff",
        xaxis3=dict(
            rangeselector=rangeselector_cfg,
            rangeslider=dict(
                visible=True,
                thickness=0.05,
                bgcolor="#f1f5f9",
                bordercolor="#cbd5e1",
                borderwidth=1,
            ),
            type="date",
        ),
    )

    # 跨圖對齊垂直十字線與網格
    fig.update_xaxes(
        type="date",
        showgrid=True,
        gridcolor="#f1f5f9",
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikethickness=1,
        spikecolor="#64748b",
        spikedash="dot",
    )
    fig.update_yaxes(showgrid=True, gridcolor="#f1f5f9")
    fig.update_yaxes(range=[0, 100], row=3, col=1)

    return fig


# --- Session State 初始化 ---
init_db(DB_PATH)
if "symbol" not in st.session_state:
    st.session_state["symbol"] = "0050"
if "staff_years" not in st.session_state:
    st.session_state["staff_years"] = 3.5
if "search_matches" not in st.session_state:
    st.session_state["search_matches"] = []

# --- 側邊欄：個股體質評分風格與 FinMind Token 設定 ---
with st.sidebar:
    st.header("🏥 體質引擎設定")
    tok_val, tok_src = resolve_finmind_token(db_path=DB_PATH)
    if tok_val:
        st.success(f"🟢 FinMind Token 已啟用\n來源：{tok_src}（600 次/小時）")
    else:
        st.warning("🟡 未偵測到 FinMind Token（免登入 300 次/小時，建議填入個人免費 Token）")

    style_options = {
        "balanced": "均衡型（預設：嚴守排雷＋5階層杜邦）",
        "defensive": "穩健存股防禦型（高配息／低負債權重）",
        "growth": "價值成長進攻型（高動能／本業獲利權重）",
    }
    health_style = st.selectbox(
        "體質評分風格",
        options=list(style_options.keys()),
        format_func=lambda k: style_options[k],
        index=0,
    )

    with st.expander("進階權重微調", expanded=False):
        base_w = STYLE_WEIGHTS[health_style]
        use_custom_w = st.checkbox("啟用自訂維度權重", value=False)
        w_a = st.slider("A. 獲利與商業模式", 5, 50, int(base_w["A_profitability"]))
        w_b = st.slider("B. 現金流與資本效率", 5, 50, int(base_w["B_cashflow"]))
        w_c = st.slider("C. 週轉與財務結構", 5, 50, int(base_w["C_structure"]))
        w_d = st.slider("D. 營收動能與真實成長", 5, 50, int(base_w["D_momentum"]))
        w_e = st.slider("E. 治理與籌碼底氣", 5, 50, int(base_w["E_governance"]))
        custom_health_weights = (
            {
                "A_profitability": w_a,
                "B_cashflow": w_b,
                "C_structure": w_c,
                "D_momentum": w_d,
                "E_governance": w_e,
            }
            if use_custom_w
            else None
        )

    with st.expander("本機 FinMind Token 設定（選填）", expanded=False):
        cur_db_tok = get_setting("finmind_token", "", db_path=DB_PATH)
        tok_in = st.text_input("貼上個人 FinMind Token（本機儲存）", value=cur_db_tok, type="password")
        enable_sponsor = st.checkbox(
            "我有 FinMind Sponsor 等級（啟用集保400/1000張大戶）",
            value=get_setting("enable_sponsor_holding_per", "0", db_path=DB_PATH) == "1",
        )
        if st.button("儲存 Token 設定"):
            set_setting("finmind_token", tok_in.strip(), db_path=DB_PATH)
            set_setting("enable_sponsor_holding_per", "1" if enable_sponsor else "0", db_path=DB_PATH)
            st.success("已儲存設定！")
            st.rerun()

    st.divider()
    st.subheader("📦 阿勳最新名單快照")
    sm_snap = load_slim_snapshot()
    if sm_snap:
        ms_sb = sm_snap["market_summary"]
        st.caption(
            f"🟢 資料日：`{sm_snap.get('data_date') or '-'}`｜共 **{ms_sb['total_stocks']}** 檔\n"
            f"安全價以下：**{ms_sb['below_safe_pct']:.1f}%** ({ms_sb['below_safe_count']} 檔)"
        )
    else:
        st.caption("🟡 尚未載入精簡快照，請點下方同步。")

    eps_hist = load_inst_eps_history()
    h_dates = eps_hist.get("dates") or []
    if h_dates:
        st.caption(f"📊 機構 EPS 歷史：**{len(h_dates)}** 交易日（`{h_dates[0]}` ~ `{h_dates[-1]}`）")
    else:
        st.caption("📊 機構 EPS 歷史：尚未建立（同步或上傳後自動累積）")

    if st.button("🔄 立即從雲端同步最新名單", use_container_width=True):
        with st.spinner("正在從 Google Drive 下載並精簡壓縮（約 3~8 秒）..."):
            try:
                sync_from_gdrive()
                st.success("精簡快照與機構 EPS 歷史已更新！")
                st.rerun()
            except Exception as exc:
                st.error(f"雲端同步失敗：{exc}")

    with st.expander("手動上傳最新名單.csv（備援）", expanded=False):
        up_csv = st.file_uploader("選擇最新名單.csv", type=["csv"], key="upload_stockman_csv")
        if up_csv is not None:
            try:
                snap = parse_stockman_csv_bytes(up_csv.read(), source_label=f"upload:{up_csv.name}")
                save_slim_snapshot(snap)
                merge_snapshot_into_history(snap)
                st.success(f"匯入完成！共 {snap['market_summary']['total_stocks']} 檔（資料日 {snap['data_date']}），並已同步併入機構 EPS 歷史。")
                st.rerun()
            except Exception as exc:
                st.error(f"匯入失敗：{exc}")

    with st.expander("📚 批次補齊歷史機構 EPS（CSV / ZIP）", expanded=False):
        st.caption("可一次多選多份歷史 `最新名單.csv`，或直接上傳包含多個 CSV 的 `.zip` 壓縮檔（僅萃取機構 EPS 與家數，檔體超小）。")
        up_hist_files = st.file_uploader(
            "上傳歷史 CSV 或 ZIP",
            type=["csv", "zip"],
            accept_multiple_files=True,
            key="upload_inst_eps_history_files",
        )
        if up_hist_files:
            if st.button("📥 合併匯入機構 EPS 歷史", use_container_width=True, key="btn_merge_inst_hist"):
                with st.spinner("正在解析並稀疏壓縮歷史機構 EPS..."):
                    try:
                        blobs = [(f.name, f.getvalue()) for f in up_hist_files]
                        res_h = import_inst_history_from_files(blobs)
                        msg = (
                            f"已處理 {res_h['files_processed']} 檔，新增 {res_h['dates_added']} 個交易日，"
                            f"目前累計 **{res_h['total_dates']}** 日（{res_h['first_date']} ~ {res_h['last_date']}）。"
                        )
                        cur_d = (sm_snap.get("data_date") or "").replace("/", "-") if sm_snap else ""
                        if len(cur_d) == 8 and cur_d.isdigit():
                            cur_d = f"{cur_d[:4]}-{cur_d[4:6]}-{cur_d[6:8]}"
                        if res_h.get("newest_csv_bytes") and res_h.get("newest_date") and res_h["newest_date"] > cur_d:
                            new_snap = parse_stockman_csv_bytes(res_h["newest_csv_bytes"], source_label=f"history:{res_h['newest_csv_name']}")
                            save_slim_snapshot(new_snap)
                            msg += f" 並已順便更新快照至 `{res_h['newest_date']}`！"
                        st.success(msg)
                    except Exception as exc:
                        st.error(f"批次匯入失敗：{exc}")
        if INST_EPS_HISTORY_PATH.exists():
            st.download_button(
                "⬇️ 下載 inst_eps_history.json（可上傳至 GitHub）",
                data=INST_EPS_HISTORY_PATH.read_bytes(),
                file_name="inst_eps_history.json",
                mime="application/json",
                use_container_width=True,
                key="btn_dl_inst_eps_hist",
            )

# --- 頂部導覽與查詢列 ---
st.title("📈 台股樂活五線譜・個股體質健檢・共振回測系統")
st.caption("技術位階（還原價五線譜/通道/週KD）× 基本面體質排雷（5階層杜邦/CCC/雙Z/艾蜜莉10項/河流圖與5年長期價值）")

col_in, col_btn, col_quick = st.columns([2.2, 0.9, 4.9])
with col_in:
    input_sym = st.text_input(
        "輸入台股代號/中文或美股代號",
        value=st.session_state["symbol"],
        placeholder="例如：0050、國巨、VOO、NVDA",
        label_visibility="collapsed",
    )
with col_btn:
    if st.button("🔍 查詢", use_container_width=True, type="primary"):
        raw_q = input_sym.strip()
        if raw_q:
            # 若看起來像標準台股/ETF代號（純英數或含 .TW/.TWO），直接查該代號
            clean_q = raw_q.upper()
            if clean_q.isascii() and (clean_q.replace(".", "").isalnum()):
                st.session_state["symbol"] = clean_q
                st.session_state["search_matches"] = []
            else:
                matches = search_tw_stocks(raw_q, max_results=20)
                if len(matches) == 1:
                    st.session_state["symbol"] = matches[0][0]
                    st.session_state["search_matches"] = []
                elif len(matches) > 1:
                    st.session_state["search_matches"] = matches
                else:
                    st.session_state["search_matches"] = []
                    st.warning(f"找不到包含「{raw_q}」的台股或 ETF，請嘗試其他關鍵字或直接輸入代號。")

with col_quick:
    quick_list = ["0050", "0056", "2330", "VOO", "QQQ", "NVDA"]
    q_cols = st.columns(len(quick_list))
    for idx, q_sym in enumerate(quick_list):
        if q_cols[idx].button(q_sym, use_container_width=True):
            st.session_state["symbol"] = q_sym
            st.session_state["search_matches"] = []
            st.rerun()

# 若關鍵字符合多筆標的，顯示候選切換列
if st.session_state["search_matches"]:
    m_col1, m_col2 = st.columns([3, 1])
    with m_col1:
        selected_match = st.selectbox(
            f"找到 {len(st.session_state['search_matches'])} 筆相符標的，請選擇：",
            options=[f"{code} {name}" for code, name in st.session_state["search_matches"]],
        )
    with m_col2:
        st.write("")
        st.write("")
        if st.button("載入此標的", use_container_width=True):
            st.session_state["symbol"] = selected_match.split(" ")[0]
            st.session_state["search_matches"] = []
            st.rerun()

active_symbol = st.session_state["symbol"]

# --- 讀取資料與計算 ---
try:
    with st.spinner(f"正在載入 {active_symbol} 歷史還原股價與計算指標..."):
        df_daily, resolved_ticker, display_name = fetch_stock_history(active_symbol, period="10y")
except Exception as exc:
    st.error(f"無法載入「{active_symbol}」資料：{exc}")
    st.stop()

# --- 歷史觀察基準日（時光機：不消耗額外 API / Token） ---
latest_dt = df_daily.index[-1]
min_obs_idx = min(250, max(0, len(df_daily) - 1))
min_obs_dt = df_daily.index[min_obs_idx]
obs_key = f"obs_date_{resolved_ticker}"


def _reset_obs_date(k: str, target_date) -> None:
    st.session_state[k] = target_date


tm_col1, tm_col2, tm_col3 = st.columns([2.2, 1.0, 4.8])
with tm_col1:
    obs_date = st.date_input(
        "🕰️ 觀察基準日（時光機）",
        value=latest_dt.date(),
        min_value=min_obs_dt.date(),
        max_value=latest_dt.date(),
        key=obs_key,
        help="預設為最新交易日；選擇過去任一天即可真實還原「當天當下」的五線譜斜率、位階與訊號（完全排除未來資料，不消耗額外查詢次數）。",
    )
with tm_col2:
    st.write("")
    st.write("")
    if obs_date < latest_dt.date():
        st.button(
            "⏮️ 回到今日",
            use_container_width=True,
            on_click=_reset_obs_date,
            args=(obs_key, latest_dt.date()),
        )
with tm_col3:
    if obs_date < latest_dt.date():
        st.write("")
        st.warning(f"🕰️ 時光機模式：目前模擬回到 **{obs_date:%Y/%m/%d}** 當下的真實數據（已隱藏該日之後的未來資料，0 額外查詢消耗）")

df_view = df_daily.loc[: pd.Timestamp(obs_date)].copy()
if len(df_view) < 30:
    df_view = df_daily.copy()

try:
    resonance = evaluate_resonance(df_view)
except Exception as exc:
    st.error(f"計算指標失敗（可能該基準日之前歷史資料不足）：{exc}")
    st.stop()

# --- 標的大標題與最新價格 ---
latest_price = float(df_view["Close"].iloc[-1])
prev_price = float(df_view["Close"].iloc[-2]) if len(df_view) >= 2 else latest_price
chg = latest_price - prev_price
chg_pct = (chg / prev_price * 100.0) if prev_price > 0 else 0.0
latest_date_str = df_view.index[-1].strftime("%Y/%m/%d")
base_code = resolved_ticker.split(".")[0]

h_col1, h_col2 = st.columns([3, 2])
with h_col1:
    us_fund = None
    if not is_tw_symbol(resolved_ticker):
        us_fund = fetch_fundamentals(resolved_ticker)
        if us_fund.get("short_name") and display_name == base_code:
            display_name = str(us_fund["short_name"])

    st.subheader(f"{base_code} {display_name}（{resolved_ticker}）")
    chg_color = "#dc2626" if chg > 0 else ("#16a34a" if chg < 0 else "#475569")
    currency_prefix = "" if is_tw_symbol(resolved_ticker) else "$"
    st.markdown(
        f"<span style='font-size:2rem;font-weight:800;'>{currency_prefix}{latest_price:.2f}</span> "
        f"<span style='font-size:1rem;font-weight:600;color:{chg_color};'>"
        f"({chg:+.2f} / {chg_pct:+.2f}%)</span> "
        f"<span style='color:#64748b;font-size:0.9rem;'>{latest_date_str} 還原收盤價</span>",
        unsafe_allow_html=True,
    )
    if us_fund is not None:
        f_parts = []
        if us_fund.get("trailing_pe") is not None:
            f_parts.append(f"目前本益比 (PE): **{us_fund['trailing_pe']:.1f}**")
        if us_fund.get("forward_pe") is not None:
            f_parts.append(f"預估本益比 (Forward PE): **{us_fund['forward_pe']:.1f}**")
        if us_fund.get("pb") is not None:
            f_parts.append(f"淨值比 (PB): **{us_fund['pb']:.2f}**")
        if us_fund.get("revenue_growth_pct") is not None:
            f_parts.append(f"營收年增率: **{us_fund['revenue_growth_pct']:+.1f}%**")
        if f_parts:
            st.caption("📊 美股基本面體檢｜" + " ｜ ".join(f_parts))
with h_col2:
    best_ok, best_streak, best_missing = compute_best_signal_streak(df_view)
    if best_ok:
        st.markdown(
            f"<div style='text-align:right;padding-top:6px;'>"
            f"<span class='badge-ok' style='font-size:0.95rem;padding:6px 14px;'>★ 最佳訊號成立（3.5 年）｜已連續 {best_streak} 個交易日</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
    else:
        miss_txt = "、".join(best_missing[:3])
        st.markdown(
            f"<div style='text-align:right;padding-top:6px;'>"
            f"<span class='badge-off'>⚪ A級最佳訊號未成立（{miss_txt}）</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

    if resonance.is_resonant:
        st.markdown(
            f"<div style='text-align:right;padding-top:6px;'>"
            f"<span class='badge-ok'>🔥 符合多週期共振買點（評分 {resonance.resonance_score}/5）</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
    elif resonance.in_buy_zone:
        st.markdown(
            f"<div style='text-align:right;padding-top:6px;'>"
            f"<span class='badge-warn'>👀 處於低位階，等待斜率或動能共振（評分 {resonance.resonance_score}/5）</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"<div style='text-align:right;padding-top:6px;'>"
            f"<span class='badge-off'>⚪ 目前非低位階共振區（評分 {resonance.resonance_score}/5）</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

st.divider()

# --- 七個主要分頁 ---
tab_overview, tab_scan, tab_market, tab_health, tab_batch, tab_backtest, tab_sizing = st.tabs(
    [
        "📊 指標總覽與圖表",
        "📡 每日掃描清單（ETF + 前200大）",
        "🌡️ 市場水位與產業冷熱",
        "🏥 個股體質與追價安全圈",
        "🔎 多股體質批次與同業橫比",
        "🧪 策略回測系統（無未來函數）",
        "💰 左側資金配置與分批",
    ]
)

with tab_overview:
    # 區間選擇器
    yr_options = [0.5, 1.0, 3.5, 5.0]
    selected_years = st.radio(
        "選擇樂活五線譜觀察區間",
        options=yr_options,
        index=yr_options.index(3.5),
        format_func=lambda y: f"{y:g} 年",
        horizontal=True,
    )

    try:
        current_staff = compute_five_line(df_view, years=selected_years)
    except ValueError as e:
        st.warning(str(e))
        current_staff = resonance.staff_35y

    # 四張核心摘要卡片
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        lvl = current_staff.level
        if lvl in (1, 2):
            staff_cls = "metric-card card-cool"
            staff_badge = "❄️ 偏冷低估"
        elif lvl in (5, 6):
            staff_cls = "metric-card card-hot"
            staff_badge = "🔥 偏熱高估"
        else:
            staff_cls = "metric-card"
            staff_badge = "⚖️ 合理區間"

        cv_val = current_staff.cv_pct
        cv_hint = "波動溫和" if cv_val < 10 else ("波動適中" if cv_val <= 25 else "波動較大")
        st.markdown(
            f"""
            <div class="{staff_cls}">
                <div class="metric-title">五線譜位置（{current_staff.years:g}年）｜{staff_badge}</div>
                <div class="metric-value">{current_staff.level_label}</div>
                <div class="metric-sub">趨勢線 TL: {current_staff.latest_tl:.2f}｜CV: {cv_val:.1f}%（{cv_hint}）</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c2:
        ch = resonance.channel
        if ch.level in (1, 4):
            ch_cls = "metric-card card-warn"
            ch_badge = "⚠️ 警告（偏離通道）"
        else:
            ch_cls = "metric-card card-good"
            ch_badge = "✅ GOOD（通道內）"
        reclaim_txt = "｜🔥 剛站回通道內" if ch.just_reclaimed_lb else ""
        wk_date_str = ch.latest_week_date.strftime("%m/%d")
        if ch.last_below_lb_weeks_ago is None:
            below_txt = f"近 {ch.total_weeks} 週未曾跌破"
        elif ch.last_below_lb_weeks_ago == 0:
            below_txt = f"本週跌破（{ch.last_below_lb_date:%Y/%m/%d}）"
        else:
            below_txt = f"{ch.last_below_lb_weeks_ago} 週前（{ch.last_below_lb_date:%Y/%m/%d} 那週）"

        if ch.last_above_ub_weeks_ago is None:
            above_txt = f"近 {ch.total_weeks} 週未曾突破"
        elif ch.last_above_ub_weeks_ago == 0:
            above_txt = f"本週突破（{ch.last_above_ub_date:%Y/%m/%d}）"
        else:
            above_txt = f"{ch.last_above_ub_weeks_ago} 週前（{ch.last_above_ub_date:%Y/%m/%d} 那週）"

        st.markdown(
            f"""
            <div class="{ch_cls}">
                <div class="metric-title">樂活通道（4位階）｜{ch_badge}</div>
                <div class="metric-value">{ch.level_label}</div>
                <div class="metric-sub">距上緣 {ch.dist_ub_pct:+.1f}%｜距下緣 {ch.dist_lb_pct:+.1f}%{reclaim_txt}</div>
                <div class="metric-sub" style="margin-top:6px;line-height:1.45;">
                    週收盤位階：上週 {ch.prev_level} → 本週 {ch.level}（至 {wk_date_str}）<br/>
                    上次跌破下緣：{below_txt}<br/>
                    上次突破上緣：{above_txt}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c3:
        kd = resonance.weekly_kd
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-title">週 KD（9週）</div>
                <div class="metric-value">K {kd.latest_k:.1f} / D {kd.latest_d:.1f}</div>
                <div class="metric-sub">{' · '.join(kd.status_tags)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c4:
        slope_icon = "📈 正斜率" if current_staff.is_positive_slope else "📉 負斜率"
        r2 = current_staff.r_squared
        r2_hint = "🟢 解釋力佳" if r2 >= 0.6 else ("🟡 解釋力普通" if r2 >= 0.3 else "🔴 解釋力弱")
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-title">趨勢線斜率 & 解釋力 R²｜{r2_hint}</div>
                <div class="metric-value">R² = {r2:.3f}</div>
                <div class="metric-sub">{slope_icon}（年化 {current_staff.annual_slope_pct:+.1f}%）</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with st.expander("📖 新手判讀小抄：怎麼用 R² 與 CV 篩選好標的？", expanded=False):
        st.markdown(
            """
            - **決定係數 $R^2$（趨勢線準不準？）**：範圍 `0 ~ 1`，越接近 1 代表股價越乖乖沿著直線趨勢走。**建議優先挑選 `R² ≥ 0.6` 且為「正斜率」的標的**（若負斜率又高 $R^2$ 代表一路規律下跌，請避開）。
            - **變異係數 $CV$（股價波動大不大？）**：衡量上下震盪幅度。**`8% ~ 20%`** 最理想（有價差又不過度劇烈）；`< 6%` 波動極小較適合長抱領息；`> 25%` 震盪劇烈，建議嚴格分批並搭配通道濾網。
            - **看盤黃金口訣**：`3.5Y 正斜率` ＋ `R² ≥ 0.6` ＋ `五線譜 ❄️ 位階 1~2` ＋ `通道 ✅ GOOD`（若通道亮 `⚠️ 警告` 代表正跌出通道外，建議等站回下緣再進場）。
            """
        )

    # 多週期共振檢核表
    with st.expander("🧭 多週期共振狀態總覽（0.5年 / 1年 / 3.5年）", expanded=True):
        rows = []
        for label, obj in [
            ("0.5 年（短線）", resonance.staff_05y),
            ("1.0 年（中短線）", resonance.staff_1y),
            ("3.5 年（半循環基準）", resonance.staff_35y),
        ]:
            if obj is None:
                continue
            rows.append(
                {
                    "週期": label,
                    "斜率方向": "🟢 正斜率 ↑" if obj.is_positive_slope else "🔴 負斜率 ↓",
                    "年化斜率": f"{obj.annual_slope_pct:+.1f}%",
                    "目前位階": obj.level_label,
                    "R² 解釋力": f"{obj.r_squared:.3f}",
                    "悲觀(-2SD)": f"{obj.latest_m2:.2f}",
                    "相對悲觀(-1SD)": f"{obj.latest_m1:.2f}",
                    "趨勢(TL)": f"{obj.latest_tl:.2f}",
                }
            )
        st.dataframe(
            pd.DataFrame(rows),
            use_container_width=True,
            hide_index=True,
            height=(len(rows) * 35 + 40),
        )
        st.markdown(" **檢核說明：** " + " ｜ ".join(resonance.reasons))

    # 6 圖同步聯動圖表（ECharts：五線譜 + 通道 + 週KD + OBV + MTM + 乖離率BIAS）
    obv_res = compute_obv(df_view)
    mtm_res = compute_mtm(df_view)
    bias_res = compute_bias(df_view, short_period=5, long_period=50)
    echarts_html = build_echarts_html(
        current_staff,
        df_view,
        resonance.channel.df,
        resonance.weekly_kd.df,
        obv_res.df,
        mtm_res.df,
        f"{base_code} {display_name}",
        df_bias=bias_res.df,
    )
    components.html(echarts_html, height=1325, scrolling=False)

with tab_market:
    render_market_temperature_tab()

with tab_health:
    render_health_tab(
        stock_id=base_code,
        display_name=display_name,
        df_daily=df_daily,
        style=health_style,
        custom_weights=custom_health_weights,
    )

with tab_batch:
    render_batch_health_tab(style=health_style)

with tab_backtest:
    st.markdown("#### ⚙️ 策略參數設定（採用滾動視窗 Rolling Window，絕無未來函數）")

    b_col1, b_col2, b_col3 = st.columns(3)
    with b_col1:
        strategy_label = st.selectbox(
            "選擇回測策略",
            options=[
                "短天期正斜率波段（位階1買進 → 相對悲觀線賣出）",
                "長天期金字塔分批（位階2建倉 / 位階1加碼 → 位階5/6停利）",
            ],
        )
        is_short = strategy_label.startswith("短天期")
        strategy_mode = "short_term" if is_short else "pyramid_long"

    with b_col2:
        if is_short:
            bt_staff_years = st.radio("五線譜週期", [0.5, 1.0], index=1, format_func=lambda x: f"{x:g} 年", horizontal=True)
            sell_target_label = st.selectbox(
                "賣出目標線",
                ["相對悲觀線 (-1SD)", "趨勢線 (TL)", "相對樂觀線 (+1SD)"],
                index=0,
            )
            sell_map = {
                "相對悲觀線 (-1SD)": "TL_M1",
                "趨勢線 (TL)": "TL",
                "相對樂觀線 (+1SD)": "TL_P1",
            }
            short_sell_target = sell_map[sell_target_label]
            tier2_pct, tier1_pct, pyramid_sell_mode = 30.0, 70.0, "split_5_6"
        else:
            bt_staff_years = 3.5
            st.info("使用 3.5 年五線譜作為長天期金字塔基準")
            tier2_pct = st.slider("位階 2（-2SD ~ -1SD）初次投入資金比例 (%)", 10, 70, 30, 5)
            tier1_pct = float(100 - tier2_pct)
            st.caption(f"位階 1（-2SD 以下）加碼剩餘比例：{tier1_pct:.0f}%")
            p_sell_label = st.selectbox(
                "停利出場方式",
                ["分批停利（位階5賣50%，位階6全賣）", "觸及位階 5（+1SD）全數賣出", "觸及位階 6（+2SD）全數賣出"],
            )
            p_sell_map = {
                "分批停利（位階5賣50%，位階6全賣）": "split_5_6",
                "觸及位階 5（+1SD）全數賣出": "all_5",
                "觸及位階 6（+2SD）全數賣出": "all_6",
            }
            pyramid_sell_mode = p_sell_map[p_sell_label]
            short_sell_target = "TL_M1"

    with b_col3:
        bt_years = st.slider("回測期間（年）", 1, 7, 5)
        init_cap = st.number_input("初始資金（新台幣）", min_value=100_000, max_value=100_000_000, value=1_000_000, step=100_000)
        req_pos_slope = st.checkbox("僅在五線譜呈「正斜率」時買進", value=True)
        use_ch_filter = st.checkbox("啟用樂活通道濾網（跌破下緣時暫停買進）", value=False)
        use_kd_filter = st.checkbox("啟用週 KD 濾網（K < 35 或黃金交叉才買）", value=False)

    try:
        bt_res = run_backtest(
            df_daily=df_daily,
            strategy_mode=strategy_mode,
            staff_years=bt_staff_years,
            backtest_years=float(bt_years),
            initial_capital=float(init_cap),
            use_channel_filter=use_ch_filter,
            use_kd_filter=use_kd_filter,
            require_positive_slope=req_pos_slope,
            short_sell_target=short_sell_target,
            tier2_alloc_pct=float(tier2_pct),
            tier1_alloc_pct=float(tier1_pct),
            pyramid_sell_mode=pyramid_sell_mode,
        )

        # 績效摘要指標
        m1, m2, m3, m4 = st.columns(4)
        m1.metric(
            "策略總報酬率",
            f"{bt_res.total_return_pct:+.2f}%",
            delta=f"對比買進持有 {bt_res.benchmark_return_pct:+.2f}%",
        )
        m2.metric(
            "策略年化報酬 (CAGR)",
            f"{bt_res.cagr_pct:+.2f}%",
            delta=f"買進持有 {bt_res.benchmark_cagr_pct:+.2f}%",
        )
        m3.metric(
            "最大回撤 (MDD)",
            f"{bt_res.max_drawdown_pct:.2f}%",
            delta=f"買進持有 {bt_res.benchmark_mdd_pct:.2f}%",
            delta_color="inverse",
        )
        m4.metric(
            "勝率 / 交易次數",
            f"{bt_res.win_rate_pct:.1f}%",
            delta=f"共 {bt_res.trade_count} 筆買賣（{bt_res.total_round_trips} 次已平倉）",
        )

        # 資金曲線比較圖
        eq_df = bt_res.equity_curve
        fig_eq = go.Figure()
        fig_eq.add_trace(
            go.Scatter(
                x=eq_df.index,
                y=eq_df["StrategyEquity"],
                mode="lines",
                name="策略總資產",
                line=dict(color="#0f766e", width=2.4),
            )
        )
        fig_eq.add_trace(
            go.Scatter(
                x=eq_df.index,
                y=eq_df["BenchmarkEquity"],
                mode="lines",
                name="買進並持有 (Buy & Hold)",
                line=dict(color="#94a3b8", width=1.8, dash="dash"),
            )
        )
        fig_eq.update_layout(
            title="資金曲線比較（已計入手續費 0.1425% 與證交稅 0.3%）",
            height=360,
            margin=dict(l=12, r=12, t=42, b=12),
            hovermode="x unified",
            legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0),
            plot_bgcolor="#ffffff",
        )
        st.plotly_chart(fig_eq, use_container_width=True)

        # 買賣訊號點位圖
        fig_sig = go.Figure()
        fig_sig.add_trace(
            go.Scatter(
                x=eq_df.index,
                y=eq_df["Close"],
                mode="lines",
                name="還原收盤價",
                line=dict(color="#334155", width=1.8),
            )
        )
        buys = [t for t in bt_res.trades if t.action == "買進"]
        sells = [t for t in bt_res.trades if t.action == "賣出"]
        if buys:
            fig_sig.add_trace(
                go.Scatter(
                    x=[t.date for t in buys],
                    y=[t.price for t in buys],
                    mode="markers",
                    name="買進訊號",
                    marker=dict(symbol="triangle-up", size=12, color="#dc2626"),
                    text=[t.reason for t in buys],
                    hovertemplate="%{x|%Y/%m/%d}<br>買進: %{y:.2f}<br>%{text}<extra></extra>",
                )
            )
        if sells:
            fig_sig.add_trace(
                go.Scatter(
                    x=[t.date for t in sells],
                    y=[t.price for t in sells],
                    mode="markers",
                    name="賣出訊號",
                    marker=dict(symbol="triangle-down", size=12, color="#16a34a"),
                    text=[t.reason for t in sells],
                    hovertemplate="%{x|%Y/%m/%d}<br>賣出: %{y:.2f}<br>%{text}<extra></extra>",
                )
            )
        fig_sig.update_layout(
            title="歷史買賣點位標記",
            height=320,
            margin=dict(l=12, r=12, t=42, b=12),
            hovermode="x unified",
            legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0),
            plot_bgcolor="#ffffff",
        )
        st.plotly_chart(fig_sig, use_container_width=True)

        # 交易明細表
        with st.expander(f"📋 交易明細紀錄（共 {len(bt_res.trades)} 筆）", expanded=False):
            if bt_res.trades:
                trade_rows = [
                    {
                        "日期": t.date.strftime("%Y/%m/%d"),
                        "動作": "🔴 買進" if t.action == "買進" else "🟢 賣出",
                        "原因": t.reason,
                        "成交價": round(t.price, 2),
                        "股數": round(t.shares, 1),
                        "成交金額": f"{t.amount:,.0f}",
                        "當時位階": f"位階 {t.level}",
                        "交易後總資產": f"{t.equity_after:,.0f}",
                    }
                    for t in bt_res.trades
                ]
                st.dataframe(pd.DataFrame(trade_rows), use_container_width=True, hide_index=True)
            else:
                st.info("此條件設定在回測期間內未觸發任何買賣訊號，可嘗試放寬濾網或拉長回測年數。")

    except Exception as exc:
        st.warning(f"回測執行失敗：{exc}")

with tab_scan:
    scan_market = st.radio(
        "選擇掃描市場",
        ["🇹🇼 台股（ETF + 前200大）", "🇺🇸 美股（精選ETF + 前100大龍頭）"],
        horizontal=True,
    )
    is_us_scan = scan_market.startswith("🇺🇸")

    if is_us_scan:
        st.markdown("#### 🇺🇸 美股精選 ETF ＋ 前 100 大龍頭每日掃描總覽")
        s_top1, s_top2 = st.columns([3, 1])
        with s_top1:
            st.caption("資料來源：台灣時間週二至週六 08:00 美股收盤後自動更新（對達標標的自動附帶本益比、預估 PE 與營收成長率）。")
        with s_top2:
            if st.button("🔄 立即掃描美股", use_container_width=True):
                with st.spinner("正在批次抓取並計算美股精選清單（約需 20~35 秒）..."):
                    run_us_batch_scan()
                st.success("美股掃描完成！")
                st.rerun()
        active_scan_path = Path(LATEST_US_SCAN_PATH)
    else:
        st.markdown("#### 📡 全市場台股 ETF ＋ 市值前 200 大每日掃描總覽")
        s_top1, s_top2 = st.columns([3, 1])
        with s_top1:
            st.caption("資料來源：每日 13:00（盤中預警）與 14:30（收盤校正）由 GitHub Actions 自動更新，亦可於本機手動立即掃描。")
        with s_top2:
            if st.button("🔄 立即掃描台股", use_container_width=True):
                with st.spinner("正在批次抓取並計算全市場 ETF 與市值前 200 大（約需 30~50 秒）..."):
                    run_batch_scan(top_n_stocks=200)
                st.success("台股掃描完成！")
                st.rerun()
        active_scan_path = Path(LATEST_SCAN_PATH)

    if not active_scan_path.exists():
        st.info("尚未產生此市場的掃描紀錄，請點擊右上角「🔄 立即掃描」按鈕建立第一份掃描報告。")
    else:
        scan_data = json.loads(active_scan_path.read_text(encoding="utf-8"))
        scan_items = scan_data.get("items", [])

        bo_cnt = int(scan_data.get("ma60w_breakout_count", sum(1 for x in scan_items if x.get("ma60w_cross") == "breakout")))
        bd_cnt = int(scan_data.get("ma60w_breakdown_count", sum(1 for x in scan_items if x.get("ma60w_cross") == "breakdown")))
        sm1, sm2, sm3, sm4, sm5 = st.columns(5)
        sm1.metric("最後掃描時間", scan_data.get("scan_time", "-").split(" ")[0], delta=scan_data.get("scan_time", "-").split(" ")[-1])
        sm2.metric("有效評估檔數", f"{scan_data.get('evaluated_count', 0)} 檔")
        sm3.metric("🏆/🔥 S+A 嚴選共振", f"{sum(1 for x in scan_items if x.get('resonance_tier') in ('S', 'A'))} 檔")
        sm4.metric("⚡ 短天期正斜率位階1", f"{scan_data.get('short_buy_count', 0)} 檔")
        sm5.metric("60W線突破 / 跌破", f"🔺{bo_cnt} / 🔻{bd_cnt}", "近 2 週交叉")

        f_col1, f_col2, f_col3, f_col4 = st.columns([1.0, 1.3, 1.6, 1.1])
        with f_col1:
            type_filter = st.radio("標的類型", ["全部", "僅 ETF", "僅個股"], horizontal=True)
        with f_col2:
            cat_options = [
                "🎯 排除槓桿與債券（保留原物料）",
                "全部類別",
                "市值型",
                "高股息",
                "主動式",
                "主題型",
                "海外市場型",
                "總經原物料",
                "債券型",
                "槓桿/反向",
                "權值股",
                "美股龍頭",
            ]
            cat_filter = st.selectbox("特色分類篩選", cat_options, index=0)
        with f_col3:
            sig_filter = st.selectbox(
                "訊號條件篩選",
                [
                    "🎯 嚴選買點（S/A級 + 通道2 + 週K<25）",
                    "🏆 S 級：全週期正斜率共振",
                    "🔥 A 級：長多缺角（3.5Y正 + 週K<25）",
                    "⚡ 短天期(0.5Y/1Y)正斜率位階 1",
                    "🔺 近2週突破 60 週均線（中期轉多）",
                    "🔻 近2週跌破 60 週均線（中期轉空）",
                    "💎 3.5Y 正斜率且位階 1 或 2",
                    "📋 顯示全部掃描結果",
                ],
                index=0,
            )
        with f_col4:
            min_r2 = st.slider("3.5Y 最小 R² 門檻", 0.0, 0.9, 0.70, 0.05)

        is_ma60_filter = sig_filter.startswith("🔺") or sig_filter.startswith("🔻")
        filtered = []
        for it in scan_items:
            if type_filter == "僅 ETF" and it.get("type") != "ETF":
                continue
            if type_filter == "僅個股" and it.get("type") != "STOCK":
                continue

            cat = it.get("category", "ETF" if it.get("type") == "ETF" else "權值股")
            if cat_filter.startswith("🎯"):
                if cat in ("槓桿/反向", "債券型"):
                    continue
            elif cat_filter != "全部類別" and cat != cat_filter:
                continue

            if not is_ma60_filter and it.get("staff_35y_r2", 0) < min_r2:
                continue

            tier = it.get("resonance_tier", "")
            if sig_filter.startswith("🎯"):
                if not (tier in ("S", "A") and it.get("channel_level") == 2 and it.get("week_k", 100) < 25.0):
                    continue
            elif sig_filter.startswith("🏆") and tier != "S":
                continue
            elif sig_filter.startswith("🔥") and tier != "A":
                continue
            elif sig_filter.startswith("⚡") and not it.get("is_short_buy"):
                continue
            elif sig_filter.startswith("🔺") and it.get("ma60w_cross") != "breakout":
                continue
            elif sig_filter.startswith("🔻") and it.get("ma60w_cross") != "breakdown":
                continue
            elif sig_filter.startswith("💎") and not (
                it.get("staff_35y_pos_slope") and it.get("staff_35y_level") in (1, 2)
            ):
                continue
            filtered.append(it)

        r2_note = "（60W 交叉篩選不受 R² 門檻限制）" if is_ma60_filter else ""
        st.caption(f"符合條件共 **{len(filtered)}** 檔{r2_note}")
        if filtered:
            tier_display = {"S": "🏆 S級", "A": "🔥 A級", "": "-"}
            rows_display = []
            for x in filtered:
                row_dict = {
                    "代號": x["code"],
                    "名稱": x["name"],
                    "分類": x.get("category", x["type"]),
                    "現價": x["close"],
                    "3.5Y位階": f"位階 {x['staff_35y_level']}",
                    "3.5Y斜率": "🟢 正" if x["staff_35y_pos_slope"] else "🔴 負",
                    "R²": x["staff_35y_r2"],
                    "1Y斜率": "🟢 正" if x.get("staff_1y_pos_slope") else "🔴 負",
                    "0.5Y斜率": "🟢 正" if x.get("staff_05y_pos_slope") else "🔴 負",
                    "樂活通道": f"位階 {x['channel_level']}" + (" (剛站回)" if x.get("channel_just_reclaimed") else ""),
                    "週K/D": f"{x['week_k']:.1f} / {x['week_d']:.1f}",
                    "共振分級": tier_display.get(x.get("resonance_tier", ""), "-"),
                    "評分": f"{x['resonance_score']}/5",
                }
                if is_us_scan:
                    row_dict["本益比"] = f"{x['trailing_pe']:.1f}" if x.get("trailing_pe") is not None else "-"
                    row_dict["預估PE"] = f"{x['forward_pe']:.1f}" if x.get("forward_pe") is not None else "-"
                    row_dict["營收成長"] = f"{x['revenue_growth_pct']:+.1f}%" if x.get("revenue_growth_pct") is not None else "-"
                else:
                    row_dict["60W均線"] = x.get("ma60w_cross_tag", "-")
                    row_dict["體質排雷"] = x.get("health_summary_tag", "-") if x.get("type") == "STOCK" else "ETF"
                rows_display.append(row_dict)

            df_show = pd.DataFrame(rows_display)
            st.dataframe(df_show, use_container_width=True, hide_index=True)

            # 一鍵切換查看明細
            jump_col1, jump_col2 = st.columns([3, 1])
            with jump_col1:
                pick_code = st.selectbox(
                    "快速跳轉查看單檔完整圖表、體質健檢與回測",
                    options=[f"{x['code']} {x['name']}" for x in filtered],
                )
            with jump_col2:
                st.write("")
                st.write("")
                if st.button("📈 切換到此標的", use_container_width=True, type="primary"):
                    picked_code = pick_code.split(" ")[0]
                    st.session_state["symbol"] = picked_code
                    if not picked_code.startswith("00"):
                        st.session_state.setdefault("loaded_health_codes", set()).add(picked_code)
                    st.rerun()
        else:
            st.info("目前篩選條件下無符合標的，可試著調低 R² 門檻或切換篩選條件。")

with tab_sizing:
    render_position_sizing_tab(
        stock_id=base_code,
        display_name=display_name,
        current_price=latest_price,
        resonance=resonance,
        df_daily=df_view,
        style=health_style,
    )
