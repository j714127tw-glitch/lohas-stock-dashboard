from __future__ import annotations

from typing import Any

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.indicators import detect_ma_crossovers


def radar_dimensions_chart(dimensions: list[dict[str, Any]]) -> go.Figure:
    labels = [d["name"] for d in dimensions]
    scores = [d["score"] for d in dimensions]
    if labels:
        labels = labels + [labels[0]]
        scores = scores + [scores[0]]
    fig = go.Figure(
        data=[
            go.Scatterpolar(
                r=scores,
                theta=labels,
                fill="toself",
                name="體質分數",
                line=dict(color="#1f77b4", width=2.5),
                fillcolor="rgba(31, 119, 180, 0.25)",
            )
        ]
    )
    fig.update_layout(
        polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
        showlegend=False,
        height=360,
        margin=dict(l=40, r=40, t=35, b=25),
        title="五大體質維度雷達圖",
    )
    return fig


def dupont_chart(dupont_rows: list[dict[str, Any]]) -> go.Figure:
    periods = [r["period"] for r in dupont_rows]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(x=periods, y=[r.get("roe_pct") for r in dupont_rows], name="ROE (%)", marker_color="#2b6cb0"),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=periods,
            y=[r.get("operating_margin_pct") for r in dupont_rows],
            name="本業利潤率 (%)",
            mode="lines+markers",
            line=dict(color="#dd6b20", width=2.5),
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=periods,
            y=[r.get("asset_turnover") for r in dupont_rows],
            name="資產周轉率 (倍)",
            mode="lines+markers",
            line=dict(color="#2f855a", width=2, dash="dot"),
        ),
        secondary_y=True,
    )
    fig.add_trace(
        go.Scatter(
            x=periods,
            y=[r.get("equity_multiplier") for r in dupont_rows],
            name="財務槓桿 (倍)",
            mode="lines+markers",
            line=dict(color="#805ad5", width=2),
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title="5 階層杜邦核心因子長期趨勢",
        height=380,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=60, b=30),
    )
    fig.update_yaxes(title_text="百分比 (%)", secondary_y=False)
    fig.update_yaxes(title_text="倍數 (x)", secondary_y=True)
    return fig


def quadrant_chart(points: list[dict[str, Any]], title: str = "商業模式四象限定位") -> go.Figure:
    fig = go.Figure()
    for pt in points:
        x = pt.get("asset_turnover")
        y = pt.get("op_margin_pct")
        if x is None or y is None:
            continue
        fig.add_trace(
            go.Scatter(
                x=[x],
                y=[y],
                mode="markers+text",
                text=[pt.get("label", "")],
                textposition="top center",
                marker=dict(size=14, color=pt.get("color", "#2b6cb0")),
                name=pt.get("label", ""),
            )
        )
    fig.add_hline(y=10.0, line_dash="dash", line_color="gray", annotation_text="本業利潤率 10%")
    fig.add_hline(y=5.0, line_dash="dot", line_color="red", annotation_text="5% 警戒線")
    fig.add_vline(x=0.8, line_dash="dash", line_color="gray", annotation_text="周轉率 0.8x")
    fig.add_annotation(x=1.4, y=22, text="厚利多銷", showarrow=False, font=dict(color="green"))
    fig.add_annotation(x=1.4, y=2.5, text="薄利多銷", showarrow=False, font=dict(color="orange"))
    fig.add_annotation(x=0.35, y=22, text="厚利少銷", showarrow=False, font=dict(color="blue"))
    fig.add_annotation(x=0.35, y=2.5, text="薄利低銷(避開)", showarrow=False, font=dict(color="red"))
    fig.update_layout(
        title=title,
        xaxis_title="資產使用效率（總資產周轉率 倍）",
        yaxis_title="本業利潤率 (%)",
        height=380,
        showlegend=False,
        margin=dict(l=40, r=30, t=50, b=40),
    )
    return fig


def profitability_margins_chart(rows: list[dict[str, Any]], title: str) -> go.Figure:
    periods = [r["period"] for r in rows]
    fig = go.Figure()
    for field, name, color in [
        ("gross_margin_pct", "毛利率 (%)", "#2b6cb0"),
        ("operating_margin_pct", "營業利益率 (%)", "#dd6b20"),
        ("pretax_margin_pct", "稅前淨利率 (%)", "#38a169"),
        ("parent_net_margin_pct", "母公司稅後淨利率 (%)", "#805ad5"),
    ]:
        fig.add_trace(
            go.Scatter(
                x=periods,
                y=[r.get(field) for r in rows],
                mode="lines+markers",
                name=name,
                line=dict(color=color, width=2.2),
            )
        )
    fig.update_layout(
        title=title,
        yaxis_title="比率 (%)",
        height=360,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=55, b=30),
    )
    return fig


def cashflow_chart(rows: list[dict[str, Any]]) -> go.Figure:
    periods = [r["period"] for r in rows]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Bar(x=periods, y=[r.get("ocf_billion") for r in rows], name="營業現金流 (億)", marker_color="#3182ce"), secondary_y=False)
    fig.add_trace(go.Bar(x=periods, y=[r.get("icf_billion") for r in rows], name="投資現金流 (億)", marker_color="#ed8936"), secondary_y=False)
    fig.add_trace(go.Bar(x=periods, y=[r.get("free_cash_flow_billion") for r in rows], name="自由現金流 (億)", marker_color="#38a169"), secondary_y=False)
    fig.add_trace(
        go.Scatter(
            x=periods,
            y=[r.get("ocf_to_ni_pct") for r in rows],
            name="盈餘含金量 OCF/淨利 (%)",
            mode="lines+markers",
            line=dict(color="#805ad5", width=2.5),
        ),
        secondary_y=True,
    )
    fig.add_hline(y=0, line_color="gray", line_width=1)
    fig.update_layout(
        title="三大現金流與盈餘含金量趨勢",
        barmode="group",
        height=390,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=60, b=30),
    )
    fig.update_yaxes(title_text="新台幣 (億元)", secondary_y=False)
    fig.update_yaxes(title_text="OCF / 淨利 (%)", secondary_y=True)
    return fig


def ccc_chart(rows: list[dict[str, Any]]) -> go.Figure:
    periods = [r["period"] for r in rows]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=periods, y=[r.get("dso_days") for r in rows], name="平均收現天數 (DSO)", mode="lines+markers"))
    fig.add_trace(go.Scatter(x=periods, y=[r.get("dio_days") for r in rows], name="平均銷貨天數 (DIO)", mode="lines+markers"))
    fig.add_trace(go.Scatter(x=periods, y=[r.get("dpo_days") for r in rows], name="平均付款天數 (DPO)", mode="lines+markers"))
    fig.add_trace(
        go.Bar(
            x=periods,
            y=[r.get("ccc_days") for r in rows],
            name="CCC 現金轉換循環 (天)",
            marker_color="rgba(56, 161, 105, 0.45)",
        )
    )
    fig.add_hline(y=0, line_color="gray", line_dash="dot")
    fig.update_layout(
        title="CCC 現金轉換循環與三大週轉天數",
        yaxis_title="天數",
        height=370,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=55, b=30),
    )
    return fig


def z_score_chart(rows: list[dict[str, Any]]) -> go.Figure:
    periods = [r["period"] for r in rows]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=periods, y=[r.get("z_score") for r in rows], name="Z 值（製造業）", mode="lines+markers", line=dict(color="#2b6cb0", width=2.5)))
    fig.add_trace(go.Scatter(x=periods, y=[r.get("z_double_prime") for r in rows], name="Z'' 值（全產業/剔除週轉率）", mode="lines+markers", line=dict(color="#dd6b20", width=2.5)))
    fig.add_hline(y=1.81, line_dash="dash", line_color="#2b6cb0", annotation_text="Z 危險線 1.81")
    fig.add_hline(y=1.1, line_dash="dash", line_color="#dd6b20", annotation_text="Z'' 危險線 1.10")
    fig.update_layout(
        title="Altman 雙破產模型（Z 值 與 Z'' 值）長期走勢",
        yaxis_title="分數",
        height=350,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=55, b=30),
    )
    return fig


def monthly_revenue_chart(rows: list[dict[str, Any]]) -> go.Figure:
    cross_info = detect_ma_crossovers(rows, "date", "ma3_billion", "ma12_billion")
    tail = rows[-36:]
    dates = [r["date"] for r in tail]
    date_set = set(dates)
    bo_pts = [ev for ev in cross_info["breakouts"] if ev["x"] in date_set]
    bd_pts = [ev for ev in cross_info["breakdowns"] if ev["x"] in date_set]

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.1, row_heights=[0.6, 0.4])
    fig.add_trace(go.Bar(x=dates, y=[r["revenue_billion"] for r in tail], name="單月營收 (億)", marker_color="rgba(49,130,206,0.35)"), row=1, col=1)
    fig.add_trace(go.Scatter(x=dates, y=[r["ma3_billion"] for r in tail], name="3個月均線", line=dict(color="#e53e3e", width=2.2)), row=1, col=1)
    fig.add_trace(go.Scatter(x=dates, y=[r["ma12_billion"] for r in tail], name="12個月均線", line=dict(color="#2b6cb0", width=2.2)), row=1, col=1)

    if bo_pts:
        fig.add_trace(
            go.Scatter(
                x=[p["x"] for p in bo_pts],
                y=[p["fast"] for p in bo_pts],
                mode="markers",
                name="3M突破12M",
                marker=dict(symbol="triangle-up", size=12, color="#dc2626", line=dict(color="white", width=1)),
                hovertext=[f"{p['x']} 🔺3M突破12M<br>3M均線: {p['fast']:.2f} 億<br>12M均線: {p['slow']:.2f} 億" for p in bo_pts],
                hovertemplate="%{hovertext}<extra></extra>",
            ),
            row=1,
            col=1,
        )
    if bd_pts:
        fig.add_trace(
            go.Scatter(
                x=[p["x"] for p in bd_pts],
                y=[p["fast"] for p in bd_pts],
                mode="markers",
                name="3M跌破12M",
                marker=dict(symbol="triangle-down", size=12, color="#16a34a", line=dict(color="white", width=1)),
                hovertext=[f"{p['x']} 🔻3M跌破12M<br>3M均線: {p['fast']:.2f} 億<br>12M均線: {p['slow']:.2f} 億" for p in bd_pts],
                hovertemplate="%{hovertext}<extra></extra>",
            ),
            row=1,
            col=1,
        )

    fig.add_trace(go.Bar(x=dates, y=[r["yoy_pct"] for r in tail], name="單月 YoY (%)", marker_color="rgba(237,137,54,0.6)"), row=2, col=1)
    fig.add_trace(go.Scatter(x=dates, y=[r["ytd_yoy_pct"] for r in tail], name="累計營收 YoY (%)", line=dict(color="#2f855a", width=2.2)), row=2, col=1)
    fig.add_hline(y=0, line_color="gray", line_width=1, row=2, col=1)
    fig.update_layout(
        title="月營收長短期均線（3M vs 12M）與累計年增率",
        height=470,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=60, b=30),
    )
    return fig


def weekly_ma60_chart(series: list[dict[str, Any]]) -> go.Figure:
    cross_info = detect_ma_crossovers(series, "date", "close", "ma60w")
    bo_pts = cross_info["breakouts"]
    bd_pts = cross_info["breakdowns"]
    dates = [r["date"] for r in series]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=dates, y=[r["close"] for r in series], name="週收盤價", line=dict(color="#2d3748", width=2)))
    fig.add_trace(go.Scatter(x=dates, y=[r["ma60w"] for r in series], name="60 週均線", line=dict(color="#dd6b20", width=2.3)))
    if bo_pts:
        fig.add_trace(
            go.Scatter(
                x=[p["x"] for p in bo_pts],
                y=[p["fast"] for p in bo_pts],
                mode="markers",
                name="突破 60W 線",
                marker=dict(symbol="triangle-up", size=12, color="#dc2626", line=dict(color="white", width=1)),
                hovertext=[f"{p['x']} 🔺突破 60W<br>週收盤: {p['fast']:.2f} 元<br>60W均線: {p['slow']:.2f} 元" for p in bo_pts],
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )
    if bd_pts:
        fig.add_trace(
            go.Scatter(
                x=[p["x"] for p in bd_pts],
                y=[p["fast"] for p in bd_pts],
                mode="markers",
                name="跌破 60W 線",
                marker=dict(symbol="triangle-down", size=12, color="#16a34a", line=dict(color="white", width=1)),
                hovertext=[f"{p['x']} 🔻跌破 60W<br>週收盤: {p['fast']:.2f} 元<br>60W均線: {p['slow']:.2f} 元" for p in bd_pts],
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )
    fig.update_layout(
        title="價值催化劑：週線收盤價 vs. 60 週均線",
        yaxis_title="價格 (元)",
        height=360,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=55, b=30),
    )
    return fig


def river_chart(series: list[dict[str, Any]], title: str) -> go.Figure:
    dates = [r["date"] for r in series]
    fig = go.Figure()
    for field, name, color in [
        ("max_line", "最高 (高估警戒)", "#e53e3e"),
        ("p75_line", "P75 (偏高)", "#ed8936"),
        ("p50_line", "P50 (合理中軸)", "#ecc94b"),
        ("p25_line", "P25 (偏低價值)", "#48bb78"),
        ("min_line", "最低 (低估)", "#3182ce"),
    ]:
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=[r.get(field) for r in series],
                name=name,
                line=dict(color=color, width=1.4, dash="dot"),
            )
        )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=[r["close"] for r in series],
            name="實際股價",
            line=dict(color="#1a202c", width=2.5),
        )
    )
    fig.update_layout(
        title=title,
        yaxis_title="價格 (元)",
        height=400,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=60, b=30),
    )
    return fig


def peer_dupont_comparison_chart(rows: list[dict[str, Any]]) -> go.Figure:
    ok = [r for r in rows if not r.get("error")]
    names = [f"{r['stock_id']} {r['stock_name']}" for r in ok]
    fig = make_subplots(
        rows=1,
        cols=3,
        subplot_titles=("ROE (%)", "本業利潤率 (%)", "資產周轉率 (倍)"),
    )
    fig.add_trace(go.Bar(x=names, y=[r.get("roe_ttm_pct") for r in ok], name="ROE", marker_color="#2b6cb0"), row=1, col=1)
    fig.add_trace(go.Bar(x=names, y=[r.get("operating_margin_pct") for r in ok], name="本業利潤率", marker_color="#dd6b20"), row=1, col=2)
    fig.add_trace(go.Bar(x=names, y=[r.get("asset_turnover") for r in ok], name="資產周轉率", marker_color="#2f855a"), row=1, col=3)
    fig.update_layout(title="同業 / 觀察名單 5 階層杜邦核心因子橫比", height=360, showlegend=False, margin=dict(l=25, r=25, t=60, b=40))
    return fig


def market_water_level_chart(market_summary: dict[str, Any]) -> go.Figure:
    zones = ["低估", "偏低", "合理", "偏高", "高估", "警示"]
    colors = ["#1d4ed8", "#16a34a", "#eab308", "#f97316", "#dc2626", "#7f1d1d"]
    counts = [market_summary.get("zone_counts", {}).get(z, 0) for z in zones]
    fig = go.Figure(
        data=[
            go.Bar(
                x=zones,
                y=counts,
                marker_color=colors,
                text=[f"{c} 檔" for c in counts],
                textposition="outside",
            )
        ]
    )
    fig.update_layout(
        title="全市場六階水位分布（不含尚無水位標的）",
        yaxis_title="檔數",
        height=340,
        margin=dict(l=30, r=30, t=55, b=30),
    )
    return fig


def industry_heat_chart(industries: list[dict[str, Any]], mode: str = "cool") -> go.Figure:
    if mode == "cool":
        sorted_inds = sorted(industries, key=lambda x: (-x["cool_pct"], -x["cool_count"]))[:12]
        y_vals = [x["cool_pct"] for x in sorted_inds][::-1]
        color = "#16a34a"
        title = "偏低以下佔比最高（Top 12 偏冷細分產業）"
    else:
        sorted_inds = sorted(industries, key=lambda x: (-x["hot_pct"], -x["hot_count"]))[:12]
        y_vals = [x["hot_pct"] for x in sorted_inds][::-1]
        color = "#dc2626"
        title = "偏高以上佔比最高（Top 12 偏熱細分產業）"

    labels = [f"{x['industry']} ({x['has_zone']}檔)" for x in sorted_inds][::-1]
    fig = go.Figure(
        data=[
            go.Bar(
                x=y_vals,
                y=labels,
                orientation="h",
                marker_color=color,
                text=[f"{v:.1f}%" for v in y_vals],
                textposition="outside",
            )
        ]
    )
    fig.update_layout(
        title=title,
        xaxis_title="佔比 (%)",
        xaxis=dict(range=[0, 110]),
        height=390,
        margin=dict(l=16, r=32, t=50, b=30),
    )
    return fig


def forward_eps_bar_chart(
    series: list[dict[str, Any]],
    inst_eps_latest: float | None = None,
    title: str = "自估月度前瞻 EPS 條狀圖（近 36 個月）vs 月底股價",
) -> go.Figure:
    """雙軸圖：左軸為今年／明年自估 EPS 條狀圖（可疊加機構最新預估虛線），右軸為月底收盤價。"""
    yms = [p["ym"] for p in series]
    eps_this = [p.get("est_eps") for p in series]
    eps_next = [p.get("est_next_eps") for p in series]
    closes = [p.get("close") for p in series]

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(x=yms, y=eps_this, name="今年自估 EPS", marker_color="#3b82f6", opacity=0.88),
        secondary_y=False,
    )
    fig.add_trace(
        go.Bar(x=yms, y=eps_next, name="明年自估 EPS", marker_color="#10b981", opacity=0.82),
        secondary_y=False,
    )
    if inst_eps_latest is not None and inst_eps_latest > 0:
        fig.add_hline(
            y=inst_eps_latest,
            line_dash="dash",
            line_color="#dc2626",
            annotation_text=f"機構最新 EPS {inst_eps_latest:.2f}",
            annotation_position="top left",
            secondary_y=False,
        )
    fig.add_trace(
        go.Scatter(
            x=yms,
            y=closes,
            name="月底收盤價",
            mode="lines+markers",
            line=dict(color="#0f172a", width=2.2),
            marker=dict(size=4),
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title=title,
        barmode="group",
        height=390,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=65, b=30),
    )
    fig.update_yaxes(title_text="EPS (元)", secondary_y=False)
    fig.update_yaxes(title_text="股價 (元)", secondary_y=True)
    return fig


def inst_eps_history_chart(
    daily_points: list[dict[str, Any]],
    prices_df: Any = None,
    title: str = "機構預估 EPS 歷史修訂軌跡 vs 收盤價",
) -> go.Figure:
    """雙軸圖：左軸為機構預估 EPS 條狀圖（台股配色：紅上修／綠下修／藍灰持平），右軸為收盤價折線。"""
    dates = [p["date"] for p in daily_points]
    eps_vals = [p["inst_eps"] for p in daily_points]
    counts = [p.get("inst_count") for p in daily_points]

    up_y: list[float | None] = []
    down_y: list[float | None] = []
    flat_y: list[float | None] = []
    up_hover: list[str] = []
    down_hover: list[str] = []
    flat_hover: list[str] = []

    for i, (d, val, c) in enumerate(zip(dates, eps_vals, counts)):
        if i == 0:
            diff_txt = "首日（無前日可比）"
            status = "flat"
        else:
            diff = val - eps_vals[i - 1]
            if diff > 0:
                diff_txt = f"較前日上修 {diff:+.2f} 元"
                status = "up"
            elif diff < 0:
                diff_txt = f"較前日下修 {diff:+.2f} 元"
                status = "down"
            else:
                diff_txt = "較前日持平"
                status = "flat"

        h_txt = (
            f"日期：{d}<br>機構預估 EPS：{val:.2f} 元（{diff_txt}）"
            f"<br>預估家數：{c if c is not None else '-'}"
        )
        up_y.append(val if status == "up" else None)
        down_y.append(val if status == "down" else None)
        flat_y.append(val if status == "flat" else None)
        up_hover.append(h_txt if status == "up" else "")
        down_hover.append(h_txt if status == "down" else "")
        flat_hover.append(h_txt if status == "flat" else "")

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=dates,
            y=up_y,
            name="機構 EPS 上修",
            marker_color="#dc2626",
            hovertext=up_hover,
            hovertemplate="%{hovertext}<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Bar(
            x=dates,
            y=down_y,
            name="機構 EPS 下修",
            marker_color="#16a34a",
            hovertext=down_hover,
            hovertemplate="%{hovertext}<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Bar(
            x=dates,
            y=flat_y,
            name="機構 EPS 持平",
            marker_color="#64748b",
            hovertext=flat_hover,
            hovertemplate="%{hovertext}<extra></extra>",
        ),
        secondary_y=False,
    )

    if prices_df is not None and len(dates) > 0:
        try:
            import pandas as pd

            pdf = prices_df.copy()
            price_col = "RawClose" if "RawClose" in pdf.columns else ("Close" if "Close" in pdf.columns else ("close" if "close" in pdf.columns else None))
            if price_col is not None:
                if "date" in pdf.columns:
                    idx_dates = pd.to_datetime(pdf["date"]).dt.strftime("%Y-%m-%d")
                else:
                    idx_dates = pd.to_datetime(pdf.index).strftime("%Y-%m-%d")
                price_map = {str(d): float(c) for d, c in zip(idx_dates, pdf[price_col]) if pd.notna(c)}
                aligned_closes = [price_map.get(d) for d in dates]
                if any(v is not None for v in aligned_closes):
                    fig.add_trace(
                        go.Scatter(
                            x=dates,
                            y=aligned_closes,
                            name="收盤價",
                            mode="lines+markers",
                            connectgaps=True,
                            line=dict(color="#0f172a", width=2.2),
                            marker=dict(size=4),
                        ),
                        secondary_y=True,
                    )
        except Exception:
            pass

    # 若 EPS 變化集中於窄區間，調整 Y 軸範圍讓上修/下修差異一目了然
    valid_e = [e for e in eps_vals if e is not None]
    if valid_e:
        emin, emax = min(valid_e), max(valid_e)
        pad = max((emax - emin) * 0.4, abs(emax) * 0.05, 0.5)
        low_y = max(0.0, emin - pad) if emin >= 0 else (emin - pad)
        fig.update_yaxes(range=[low_y, emax + pad], secondary_y=False)

    fig.update_layout(
        title=title,
        barmode="overlay",
        height=390,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=30, r=30, t=65, b=30),
    )
    fig.update_yaxes(title_text="機構預估 EPS (元)", secondary_y=False)
    fig.update_yaxes(title_text="收盤價 (元)", secondary_y=True)
    return fig


def position_sizing_curve_chart(
    curve_points: list[dict[str, Any]],
    current_drop_pct: float,
    current_target_total: float,
    mode: str = "hybrid_curve",
    title: str = "融合版加速曲線 vs. 小艾離散 4 批（1:2:3:4）對照圖",
) -> go.Figure:
    """繪製左側加速曲線與小艾 9/8/7 折階梯的累積投入金額對照圖，並標出目前位置。"""
    drops = [p["drop_pct"] for p in curve_points]
    prices = [p.get("price", 0.0) for p in curve_points]
    curve_vals = [p["curve_total"] for p in curve_points]
    emily_vals = [p["emily_total"] for p in curve_points]

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=drops,
            y=curve_vals,
            mode="lines",
            name="融合版連續加速曲線",
            line=dict(color="#2563eb", width=3.0 if mode == "hybrid_curve" else 2.0),
            fill="tozeroy",
            fillcolor="rgba(37, 99, 235, 0.10)",
            customdata=prices,
            hovertemplate="跌幅 -%{x:.0f}% (價 %{customdata:,.2f})<br>加速曲線累計：NT$ %{y:,.0f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=drops,
            y=emily_vals,
            mode="lines",
            name="小艾離散 4 批（1:2:3:4）",
            line=dict(color="#ea580c", width=3.0 if mode == "emily_steps" else 2.0, dash="dash", shape="hv"),
            customdata=prices,
            hovertemplate="跌幅 -%{x:.0f}% (價 %{customdata:,.2f})<br>小艾 4 批累計：NT$ %{y:,.0f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=[current_drop_pct],
            y=[current_target_total],
            mode="markers+text",
            name="目前位置",
            text=[f"  -{current_drop_pct:.1f}%"],
            textposition="top right",
            marker=dict(symbol="diamond", size=13, color="#dc2626", line=dict(color="white", width=1.5)),
            hovertemplate="目前跌幅 -%{x:.2f}%<br>目標累計投入：NT$ %{y:,.0f}<extra></extra>",
        )
    )
    fig.update_layout(
        title=title,
        xaxis_title="距基準價跌幅 (%)",
        yaxis_title="累積投入目標額 (元)",
        height=390,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=35, r=25, t=65, b=35),
    )
    fig.update_xaxes(ticksuffix="%")
    fig.update_yaxes(tickprefix="NT$ ", separatethousands=True)
    return fig
