"""基於 Apache ECharts 的三圖同步聯動組件（樂活五線譜 + 樂活通道 + 週KD）。

特色：
1. 三張子圖透過 axisPointer.link 實現 100% 同步垂直虛線與日期對齊。
2. 支援 1M / 3M / 6M / YTD / 1Y / All 快捷切換與底部日期拉桿。
3. 支援手機觸控優化：手指按壓左右滑動時僅移動三圖垂直虛線與日期標籤，放開手指才顯示完整數據卡。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import pandas as pd

from src.indicators import FiveLineResult


def build_echarts_html(
    res: FiveLineResult,
    df_daily: pd.DataFrame,
    df_ch: pd.DataFrame,
    df_kd: pd.DataFrame,
    df_obv: pd.DataFrame,
    df_mtm: pd.DataFrame,
    title_prefix: str,
    df_bias: Optional[pd.DataFrame] = None,
) -> str:
    """產生可直接嵌入 Streamlit components.v1.html 的 6 圖同步聯動互動圖表 HTML。"""
    df_staff = res.df.copy()
    start_dt = df_staff.index[0]
    end_dt = df_staff.index[-1]

    if "RawClose" in df_daily.columns:
        df_staff["RawClose"] = df_daily["RawClose"].reindex(df_staff.index).ffill().bfill()
    else:
        df_staff["RawClose"] = df_staff["Close"]

    # 對齊通道、週KD、OBV 與 MTM 到每日索引（用於跨圖統一數據卡與 1 天 1 格查價）
    df_staff["UB"] = df_ch["UB"].reindex(df_staff.index).ffill().bfill()
    df_staff["MA20"] = df_ch["MA20"].reindex(df_staff.index).ffill().bfill()
    df_staff["LB"] = df_ch["LB"].reindex(df_staff.index).ffill().bfill()
    df_staff["WeekK"] = df_kd["K"].reindex(df_staff.index).ffill().bfill()
    df_staff["WeekD"] = df_kd["D"].reindex(df_staff.index).ffill().bfill()
    df_staff["OBV"] = df_obv["OBV"].reindex(df_staff.index).ffill().bfill()
    df_staff["OBV_MA5"] = df_obv["OBV_MA5"].reindex(df_staff.index).ffill().bfill()
    df_staff["OBV_MA20"] = df_obv["OBV_MA20"].reindex(df_staff.index).ffill().bfill()
    df_staff["MTM40"] = df_mtm["MTM40"].reindex(df_staff.index).ffill().bfill()
    df_staff["MTM60"] = df_mtm["MTM60"].reindex(df_staff.index).ffill().bfill()
    if df_bias is not None and not df_bias.empty:
        df_staff["BIAS5"] = df_bias["BIAS5"].reindex(df_staff.index).ffill().bfill()
        df_staff["BIAS50"] = df_bias["BIAS50"].reindex(df_staff.index).ffill().bfill()
    else:
        df_staff["BIAS5"] = 0.0
        df_staff["BIAS50"] = 0.0

    # 週線資料映射回每日日期（僅在週線點位有值，其餘為 null 搭配 connectNulls=true，保持曲線平滑！）
    ch_sub = df_ch.loc[(df_ch.index >= start_dt) & (df_ch.index <= end_dt)]
    kd_sub = df_kd.loc[(df_kd.index >= start_dt) & (df_kd.index <= end_dt)]

    dates = [d.strftime("%Y/%m/%d") for d in df_staff.index]

    def _to_list(series: pd.Series, digits: int = 2) -> List[Any]:
        return [None if pd.isna(v) else round(float(v), digits) for v in series]

    def _to_weekly_sparse(weekly_df: pd.DataFrame, col: str, digits: int = 2) -> List[Any]:
        s = weekly_df[col].reindex(df_staff.index)
        return [None if pd.isna(v) else round(float(v), digits) for v in s]

    # 預先組裝每日統一數據卡資料
    payload: Dict[str, Any] = {
        "dates": dates,
        "close": _to_list(df_staff["Close"]),
        "raw_close": _to_list(df_staff["RawClose"]),
        "tl_p2": _to_list(df_staff["TL_P2"]),
        "tl_p1": _to_list(df_staff["TL_P1"]),
        "tl": _to_list(df_staff["TL"]),
        "tl_m1": _to_list(df_staff["TL_M1"]),
        "tl_m2": _to_list(df_staff["TL_M2"]),
        # 每日對齊後的值（供數據卡用）
        "ub_d": _to_list(df_staff["UB"]),
        "ma20_d": _to_list(df_staff["MA20"]),
        "lb_d": _to_list(df_staff["LB"]),
        "wk_d": _to_list(df_staff["WeekK"], 1),
        "wd_d": _to_list(df_staff["WeekD"], 1),
        "obv": _to_list(df_staff["OBV"], 0),
        "obv_ma5": _to_list(df_staff["OBV_MA5"], 0),
        "obv_ma20": _to_list(df_staff["OBV_MA20"], 0),
        "mtm40": _to_list(df_staff["MTM40"], 2),
        "mtm60": _to_list(df_staff["MTM60"], 2),
        "bias5": _to_list(df_staff["BIAS5"], 2),
        "bias50": _to_list(df_staff["BIAS50"], 2),
        # 週線稀疏點（搭配 connectNulls: true 繪製平滑週線）
        "ch_close": _to_weekly_sparse(ch_sub, "Close", 2),
        "ch_ub": _to_weekly_sparse(ch_sub, "UB", 2),
        "ch_ma20": _to_weekly_sparse(ch_sub, "MA20", 2),
        "ch_lb": _to_weekly_sparse(ch_sub, "LB", 2),
        "kd_k": _to_weekly_sparse(kd_sub, "K", 1),
        "kd_d": _to_weekly_sparse(kd_sub, "D", 1),
        "latest": {
            "p2": round(res.latest_p2, 2),
            "p1": round(res.latest_p1, 2),
            "tl": round(res.latest_tl, 2),
            "m1": round(res.latest_m1, 2),
            "m2": round(res.latest_m2, 2),
            "ub": round(float(ch_sub["UB"].iloc[-1]), 2) if not ch_sub.empty else 0,
            "ma20": round(float(ch_sub["MA20"].iloc[-1]), 2) if not ch_sub.empty else 0,
            "lb": round(float(ch_sub["LB"].iloc[-1]), 2) if not ch_sub.empty else 0,
        },
        "title_staff": f"樂活五線譜（{res.years:g}年：{start_dt:%Y/%m/%d} ~ {end_dt:%Y/%m/%d}）",
    }

    data_json = json.dumps(payload, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
<script src="https://cdn.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js"></script>
<style>
  * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans TC", sans-serif; }}
  body {{ margin: 0; padding: 0; background: #ffffff; color: #0f172a; }}
  .toolbar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 4px 4px 8px 4px;
  }}
  .btn-group {{ display: flex; gap: 4px; flex-wrap: wrap; }}
  .range-btn {{
    border: 1px solid #cbd5e1;
    background: #f8fafc;
    color: #334155;
    padding: 4px 10px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }}
  .range-btn.active {{
    background: #0f766e;
    color: #ffffff;
    border-color: #0f766e;
  }}
  .hint-pill {{
    font-size: 12px;
    color: #475569;
    background: #f1f5f9;
    padding: 4px 10px;
    border-radius: 999px;
  }}
  #chart-wrap {{
    position: relative;
    width: 100%;
    height: 1260px;
    touch-action: pan-y;
  }}
  #main-chart {{
    width: 100%;
    height: 100%;
  }}
  /* 手機按壓移動時顯示的輕量日期膠囊 */
  #drag-date-pill {{
    display: none;
    position: fixed;
    top: 10px;
    left: 50%;
    transform: translateX(-50%);
    background: rgba(15, 118, 110, 0.94);
    color: #ffffff;
    padding: 5px 14px;
    border-radius: 999px;
    font-size: 13px;
    font-weight: 700;
    z-index: 1000;
    box-shadow: 0 2px 8px rgba(0,0,0,0.18);
    pointer-events: none;
  }}
  /* 放開手指或滑鼠懸停時顯示的統一數據卡 */
  #data-card {{
    display: none;
    position: absolute;
    top: 8px;
    left: 12px;
    background: rgba(255, 255, 255, 0.96);
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    padding: 10px 12px;
    font-size: 12px;
    line-height: 1.55;
    color: #0f172a;
    box-shadow: 0 4px 14px rgba(15, 23, 42, 0.12);
    z-index: 999;
    min-width: 195px;
    pointer-events: auto;
  }}
  #data-card .card-header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-weight: 700;
    font-size: 13px;
    margin-bottom: 4px;
    border-bottom: 1px solid #e2e8f0;
    padding-bottom: 3px;
  }}
  #data-card .close-btn {{
    cursor: pointer;
    color: #64748b;
    font-size: 14px;
    padding: 0 4px;
  }}
  .sep {{ border-top: 1px dashed #e2e8f0; margin: 4px 0; }}
  .dot {{ display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 5px; }}
  .row-item {{ display: flex; justify-content: space-between; gap: 10px; }}
  /* 當前所在欄位的水平虛線與 Y 軸數值標籤 */
  #h-crosshair {{
    display: none;
    position: absolute;
    left: 48px;
    border-top: 1.2px dashed #64748b;
    pointer-events: none;
    z-index: 500;
  }}
  #h-ylabel {{
    display: none;
    position: absolute;
    left: 2px;
    transform: translateY(-50%);
    background: #0f766e;
    color: #ffffff;
    font-size: 10px;
    font-weight: 600;
    padding: 2px 5px;
    border-radius: 4px;
    pointer-events: none;
    z-index: 501;
    white-space: nowrap;
  }}
</style>
</head>
<body>
<div class="toolbar">
  <div class="btn-group">
    <button class="range-btn" onclick="setRange('1M', this)">1M</button>
    <button class="range-btn" onclick="setRange('3M', this)">3M</button>
    <button class="range-btn" onclick="setRange('6M', this)">6M</button>
    <button class="range-btn" onclick="setRange('YTD', this)">YTD</button>
    <button class="range-btn" onclick="setRange('1Y', this)">1Y</button>
    <button class="range-btn active" onclick="setRange('ALL', this)">All</button>
  </div>
  <div class="hint-pill">📱 手機按住左右滑動對齊六圖虛線，放開顯示數據卡</div>
</div>

<div id="drag-date-pill"></div>

<div id="chart-wrap">
  <div id="main-chart"></div>
  <div id="h-crosshair"></div>
  <div id="h-ylabel"></div>
  <div id="data-card"></div>
</div>

<script>
const D = {data_json};
const chartDom = document.getElementById('main-chart');
const cardDom = document.getElementById('data-card');
const pillDom = document.getElementById('drag-date-pill');
const hLineDom = document.getElementById('h-crosshair');
const hLabelDom = document.getElementById('h-ylabel');
const chart = echarts.init(chartDom);

const isMobile = window.innerWidth < 640;
const rightMargin = isMobile ? 68 : 95;

function fmt(v, digits = 2) {{
  return (v === null || v === undefined) ? '-' : Number(v).toFixed(digits);
}}

function fmtInt(v) {{
  return (v === null || v === undefined) ? '-' : Math.round(Number(v)).toLocaleString('en-US');
}}

function renderCard(idx) {{
  if (idx < 0 || idx >= D.dates.length) return;
  const dt = D.dates[idx];
  cardDom.innerHTML = `
    <div class="card-header">
      <span>${{dt}}</span>
      <span class="close-btn" onclick="hideCard()">✕</span>
    </div>
    <div class="row-item"><span><i class="dot" style="background:#0f172a"></i>還原收盤</span><b>${{fmt(D.close[idx])}}</b></div>
    <div class="row-item"><span><i class="dot" style="background:#64748b"></i>原始收盤</span><span>${{fmt(D.raw_close[idx])}}</span></div>
    <div class="sep"></div>
    <div class="row-item"><span><i class="dot" style="background:#dc2626"></i>樂觀 (+2SD)</span><span>${{fmt(D.tl_p2[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#f59e0b"></i>相對樂觀 (+1SD)</span><span>${{fmt(D.tl_p1[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#475569"></i>趨勢 (TL)</span><span>${{fmt(D.tl[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#10b981"></i>相對悲觀 (-1SD)</span><span>${{fmt(D.tl_m1[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#2563eb"></i>悲觀 (-2SD)</span><span>${{fmt(D.tl_m2[idx])}}</span></div>
    <div class="sep"></div>
    <div class="row-item"><span><i class="dot" style="background:#0d9488"></i>通道上緣</span><span>${{fmt(D.ub_d[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#ea580c"></i>20週均線</span><span>${{fmt(D.ma20_d[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#0d9488"></i>通道下緣</span><span>${{fmt(D.lb_d[idx])}}</span></div>
    <div class="sep"></div>
    <div class="row-item"><span><i class="dot" style="background:#2563eb"></i>週 K / D</span><span>${{fmt(D.wk_d[idx], 1)}} / ${{fmt(D.wd_d[idx], 1)}}</span></div>
    <div class="sep"></div>
    <div class="row-item"><span><i class="dot" style="background:#f97316"></i>OBV (今)</span><span>${{fmtInt(D.obv[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#5ED8E4"></i>OBV (5日)</span><span>${{fmtInt(D.obv_ma5[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#A81FC7"></i>OBV (20日)</span><span>${{fmtInt(D.obv_ma20[idx])}}</span></div>
    <div class="sep"></div>
    <div class="row-item"><span><i class="dot" style="background:#f97316"></i>MTM (40日)</span><span>${{fmt(D.mtm40[idx])}}</span></div>
    <div class="row-item"><span><i class="dot" style="background:#5ED8E4"></i>MTM (60日)</span><span>${{fmt(D.mtm60[idx])}}</span></div>
    <div class="sep"></div>
    <div class="row-item"><span><i class="dot" style="background:#3b82f6"></i>BIAS (5日)</span><span>${{fmt(D.bias5[idx])}}%</span></div>
    <div class="row-item"><span><i class="dot" style="background:#34d399"></i>BIAS (50日)</span><span>${{fmt(D.bias50[idx])}}%</span></div>
  `;
  cardDom.style.display = 'block';
}}

function hideCard() {{
  cardDom.style.display = 'none';
  hLineDom.style.display = 'none';
  hLabelDom.style.display = 'none';
}}

function hideHorizontalCrosshair() {{
  hLineDom.style.display = 'none';
  hLabelDom.style.display = 'none';
}}

function updateHorizontalCrosshair(clientX, clientY) {{
  const rect = chartDom.getBoundingClientRect();
  const px = clientX - rect.left;
  const py = clientY - rect.top;

  for (let g = 0; g < 6; g++) {{
    if (chart.containPixel({{ gridIndex: g }}, [px, py])) {{
      const pt = chart.convertFromPixel({{ gridIndex: g }}, [px, py]);
      if (!pt || isNaN(pt[1])) break;
      const yVal = pt[1];
      let txt = '';
      if (g === 2) {{
        txt = yVal.toFixed(1);
      }} else if (g === 3) {{
        txt = Math.abs(yVal) >= 10000 ? (yVal / 10000).toFixed(1) + '萬' : Math.round(yVal).toLocaleString('en-US');
      }} else if (g === 5) {{
        txt = yVal.toFixed(2) + '%';
      }} else {{
        txt = yVal.toFixed(2);
      }}
      hLineDom.style.top = py + 'px';
      hLineDom.style.right = rightMargin + 'px';
      hLineDom.style.display = 'block';

      hLabelDom.innerText = txt;
      hLabelDom.style.top = py + 'px';
      hLabelDom.style.display = 'block';
      return;
    }}
  }}
  hideHorizontalCrosshair();
}}

const option = {{
  animation: false,
  axisPointer: {{
    link: [{{ xAxisIndex: 'all' }}],
    lineStyle: {{ color: '#64748b', width: 1.2, type: 'dashed' }},
    label: {{ backgroundColor: '#0f766e', fontSize: 11 }}
  }},
  tooltip: {{
    trigger: 'axis',
    triggerOn: 'none', // 由我們精準控制電腦懸停與手機放開顯示
    showContent: false, // 關閉原生重複提示框，統一使用順序正確的自訂數據卡
    axisPointer: {{
      type: 'line',
      lineStyle: {{ color: '#64748b', width: 1.2, type: 'dashed' }}
    }}
  }},
  title: [
    {{ text: D.title_staff, left: 6, top: 2, textStyle: {{ fontSize: 13, fontWeight: 700, color: '#0f172a' }} }},
    {{ text: '樂活通道（週線 4 位階）', left: 6, top: '26.8%', textStyle: {{ fontSize: 13, fontWeight: 700, color: '#0f172a' }} }},
    {{ text: '週 KD（9 週）', left: 6, top: '45.8%', textStyle: {{ fontSize: 13, fontWeight: 700, color: '#0f172a' }} }},
    {{ text: 'OBV 能量潮（橘 今天 / 青綠 5日 / 紫 20日）', left: 6, top: '58.5%', textStyle: {{ fontSize: 13, fontWeight: 700, color: '#0f172a' }} }},
    {{ text: 'MTM 動量指標（橘 40日 / 青綠 60日）', left: 6, top: '71.0%', textStyle: {{ fontSize: 13, fontWeight: 700, color: '#0f172a' }} }},
    {{ text: '乖離率 BIAS（藍 5日 / 綠 50日）', left: 6, top: '83.5%', textStyle: {{ fontSize: 13, fontWeight: 700, color: '#0f172a' }} }}
  ],
  grid: [
    {{ left: 48, right: rightMargin, top: 26, height: '21.5%' }},
    {{ left: 48, right: rightMargin, top: '29.2%', height: '14.5%' }},
    {{ left: 48, right: rightMargin, top: '48.2%', height: '8.2%' }},
    {{ left: 48, right: rightMargin, top: '60.8%', height: '8.0%' }},
    {{ left: 48, right: rightMargin, top: '73.3%', height: '8.0%' }},
    {{ left: 48, right: rightMargin, top: '85.8%', height: '8.0%' }}
  ],
  xAxis: [
    {{
      type: 'category', gridIndex: 0, data: D.dates, boundaryGap: false,
      axisLine: {{ lineStyle: {{ color: '#cbd5e1' }} }}, axisLabel: {{ show: false }},
      axisPointer: {{ show: true, label: {{ show: false }} }}
    }},
    {{
      type: 'category', gridIndex: 1, data: D.dates, boundaryGap: false,
      axisLine: {{ lineStyle: {{ color: '#cbd5e1' }} }}, axisLabel: {{ show: false }},
      axisPointer: {{ show: true, label: {{ show: false }} }}
    }},
    {{
      type: 'category', gridIndex: 2, data: D.dates, boundaryGap: false,
      axisLine: {{ lineStyle: {{ color: '#cbd5e1' }} }}, axisLabel: {{ show: false }},
      axisPointer: {{ show: true, label: {{ show: false }} }}
    }},
    {{
      type: 'category', gridIndex: 3, data: D.dates, boundaryGap: false,
      axisLine: {{ lineStyle: {{ color: '#cbd5e1' }} }}, axisLabel: {{ show: false }},
      axisPointer: {{ show: true, label: {{ show: false }} }}
    }},
    {{
      type: 'category', gridIndex: 4, data: D.dates, boundaryGap: false,
      axisLine: {{ lineStyle: {{ color: '#cbd5e1' }} }}, axisLabel: {{ show: false }},
      axisPointer: {{ show: true, label: {{ show: false }} }}
    }},
    {{
      type: 'category', gridIndex: 5, data: D.dates, boundaryGap: false,
      axisLine: {{ lineStyle: {{ color: '#cbd5e1' }} }},
      axisLabel: {{ color: '#64748b', fontSize: 11, showMaxLabel: true }},
      axisPointer: {{ show: true, label: {{ show: true }} }}
    }}
  ],
  yAxis: [
    {{ scale: true, gridIndex: 0, splitLine: {{ lineStyle: {{ color: '#f1f5f9' }} }}, axisLabel: {{ color: '#64748b', fontSize: 11 }} }},
    {{ scale: true, gridIndex: 1, splitLine: {{ lineStyle: {{ color: '#f1f5f9' }} }}, axisLabel: {{ color: '#64748b', fontSize: 11 }} }},
    {{ min: 0, max: 100, interval: 50, gridIndex: 2, splitLine: {{ lineStyle: {{ color: '#f1f5f9' }} }}, axisLabel: {{ color: '#64748b', fontSize: 11 }} }},
    {{
      scale: true, gridIndex: 3, splitNumber: 2,
      splitLine: {{ lineStyle: {{ color: '#f1f5f9' }} }},
      axisLabel: {{
        color: '#64748b', fontSize: 10,
        formatter: (v) => Math.abs(v) >= 10000 ? (v / 10000).toFixed(0) + '萬' : v
      }}
    }},
    {{ scale: true, gridIndex: 4, splitNumber: 2, splitLine: {{ lineStyle: {{ color: '#f1f5f9' }} }}, axisLabel: {{ color: '#64748b', fontSize: 10 }} }},
    {{ scale: true, gridIndex: 5, splitNumber: 2, splitLine: {{ lineStyle: {{ color: '#f1f5f9' }} }}, axisLabel: {{ color: '#64748b', fontSize: 10, formatter: (v) => v + '%' }} }}
  ],
  dataZoom: [
    {{
      type: 'slider',
      xAxisIndex: [0, 1, 2, 3, 4, 5],
      startValue: 0,
      endValue: {max(len(dates) - 1, 0)},
      bottom: 4,
      height: 24,
      borderColor: '#cbd5e1',
      fillerColor: 'rgba(15, 118, 110, 0.15)',
      handleStyle: {{ color: '#0f766e' }}
    }}
  ],
  series: [
    // Grid 0: 五線譜
    {{
      name: '樂觀', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: D.tl_p2, showSymbol: false,
      lineStyle: {{ color: '#dc2626', width: 1.5 }},
      endLabel: {{ show: true, formatter: () => '樂觀 ' + D.latest.p2, color: '#dc2626', fontSize: 10 }}
    }},
    {{
      name: '相對樂觀', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: D.tl_p1, showSymbol: false,
      lineStyle: {{ color: '#f59e0b', width: 1.4 }},
      endLabel: {{ show: true, formatter: () => '相對樂觀 ' + D.latest.p1, color: '#f59e0b', fontSize: 10 }}
    }},
    {{
      name: '趨勢', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: D.tl, showSymbol: false,
      lineStyle: {{ color: '#475569', width: 1.5, type: 'dashed' }},
      endLabel: {{ show: true, formatter: () => '趨勢 ' + D.latest.tl, color: '#475569', fontSize: 10 }}
    }},
    {{
      name: '相對悲觀', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: D.tl_m1, showSymbol: false,
      lineStyle: {{ color: '#10b981', width: 1.4 }},
      endLabel: {{ show: true, formatter: () => '相對悲觀 ' + D.latest.m1, color: '#10b981', fontSize: 10 }}
    }},
    {{
      name: '悲觀', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: D.tl_m2, showSymbol: false,
      lineStyle: {{ color: '#2563eb', width: 1.5 }},
      endLabel: {{ show: true, formatter: () => '悲觀 ' + D.latest.m2, color: '#2563eb', fontSize: 10 }}
    }},
    {{
      name: '還原收盤', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: D.close, showSymbol: false,
      lineStyle: {{ color: '#0f172a', width: 1.9 }}
    }},

    // Grid 1: 樂活通道（使用平滑週線 connectNulls: true）
    {{
      name: '通道上緣', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: D.ch_ub, connectNulls: true, showSymbol: false,
      lineStyle: {{ color: '#0d9488', width: 1.6 }},
      endLabel: {{ show: true, formatter: () => '上緣 ' + D.latest.ub, color: '#0d9488', fontSize: 10 }}
    }},
    {{
      name: '20週均線', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: D.ch_ma20, connectNulls: true, showSymbol: false,
      lineStyle: {{ color: '#ea580c', width: 1.5, type: 'dashed' }},
      endLabel: {{ show: true, formatter: () => '20週均 ' + D.latest.ma20, color: '#ea580c', fontSize: 10 }}
    }},
    {{
      name: '通道下緣', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: D.ch_lb, connectNulls: true, showSymbol: false,
      lineStyle: {{ color: '#0d9488', width: 1.6 }},
      endLabel: {{ show: true, formatter: () => '下緣 ' + D.latest.lb, color: '#0d9488', fontSize: 10 }}
    }},
    {{
      name: '週收盤', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: D.ch_close, connectNulls: true, showSymbol: false,
      lineStyle: {{ color: '#0f172a', width: 1.8 }}
    }},

    // Grid 2: 週 KD（使用平滑週線 connectNulls: true）
    {{
      name: '週K', type: 'line', xAxisIndex: 2, yAxisIndex: 2, data: D.kd_k, connectNulls: true, showSymbol: false,
      lineStyle: {{ color: '#2563eb', width: 1.7 }},
      markLine: {{
        silent: true,
        symbol: 'none',
        label: {{ show: false }},
        data: [
          {{ yAxis: 80, lineStyle: {{ color: '#ef4444', type: 'dotted', width: 1.2 }} }},
          {{ yAxis: 20, lineStyle: {{ color: '#10b981', type: 'dotted', width: 1.2 }} }}
        ]
      }}
    }},
    {{
      name: '週D', type: 'line', xAxisIndex: 2, yAxisIndex: 2, data: D.kd_d, connectNulls: true, showSymbol: false,
      lineStyle: {{ color: '#f97316', width: 1.7 }}
    }},

    // Grid 3: OBV 能量潮（今橘 / 5日青綠 / 20日紫）
    {{
      name: 'OBV今', type: 'line', xAxisIndex: 3, yAxisIndex: 3, data: D.obv, showSymbol: false,
      lineStyle: {{ color: '#f97316', width: 1.7 }}
    }},
    {{
      name: 'OBV5日', type: 'line', xAxisIndex: 3, yAxisIndex: 3, data: D.obv_ma5, showSymbol: false,
      lineStyle: {{ color: '#5ED8E4', width: 1.5 }}
    }},
    {{
      name: 'OBV20日', type: 'line', xAxisIndex: 3, yAxisIndex: 3, data: D.obv_ma20, showSymbol: false,
      lineStyle: {{ color: '#A81FC7', width: 1.5 }}
    }},

    // Grid 4: MTM 動量指標（40日橘 / 60日青綠）
    {{
      name: 'MTM40', type: 'line', xAxisIndex: 4, yAxisIndex: 4, data: D.mtm40, showSymbol: false,
      lineStyle: {{ color: '#f97316', width: 1.7 }},
      markLine: {{
        silent: true,
        symbol: 'none',
        label: {{ show: false }},
        data: [{{ yAxis: 0, lineStyle: {{ color: '#64748b', type: 'dotted', width: 1.2 }} }}]
      }}
    }},
    {{
      name: 'MTM60', type: 'line', xAxisIndex: 4, yAxisIndex: 4, data: D.mtm60, showSymbol: false,
      lineStyle: {{ color: '#5ED8E4', width: 1.5 }}
    }},

    // Grid 5: 乖離率 BIAS（藍 5日 / 綠 50日）
    {{
      name: 'BIAS5', type: 'line', xAxisIndex: 5, yAxisIndex: 5, data: D.bias5, showSymbol: false,
      lineStyle: {{ color: '#3b82f6', width: 1.6 }},
      markLine: {{
        silent: true,
        symbol: 'none',
        label: {{ show: false }},
        data: [{{ yAxis: 0, lineStyle: {{ color: '#64748b', type: 'dotted', width: 1.2 }} }}]
      }}
    }},
    {{
      name: 'BIAS50', type: 'line', xAxisIndex: 5, yAxisIndex: 5, data: D.bias50, showSymbol: false,
      lineStyle: {{ color: '#34d399', width: 1.5 }}
    }}
  ]
}};

chart.setOption(option);

// 計算觸控或滑鼠 X 座標對應的日期索引
function getIndexFromClientX(clientX) {{
  const rect = chartDom.getBoundingClientRect();
  const px = clientX - rect.left;
  const pt = chart.convertFromPixel({{ seriesIndex: 5 }}, [px, 100]);
  if (!pt || isNaN(pt[0])) return -1;
  return Math.max(0, Math.min(D.dates.length - 1, Math.round(pt[0])));
}}

let isTouching = false;
let lastTouchIdx = -1;
let lastTouchX = 0;
let lastTouchY = 0;

function positionCard(clientX, clientY) {{
  const rect = chartDom.getBoundingClientRect();
  const isLeftHalf = (clientX - rect.left) < (rect.width * 0.5);
  if (isLeftHalf) {{
    cardDom.style.left = 'auto';
    cardDom.style.right = (rightMargin + 8) + 'px';
  }} else {{
    cardDom.style.right = 'auto';
    cardDom.style.left = '52px';
  }}
  // 垂直跟隨游標或手指所在那一欄，並確保完整留在容器內
  const relY = clientY - rect.top;
  const cardH = cardDom.offsetHeight || 340;
  const maxTop = Math.max(8, rect.height - cardH - 40);
  const targetTop = Math.max(8, Math.min(maxTop, relY - cardH * 0.35));
  cardDom.style.top = targetTop + 'px';
}}

// 電腦滑鼠移動：即時同步五圖垂直虛線 + 所在欄位水平虛線 + 數據卡
chartDom.addEventListener('mousemove', (e) => {{
  if (isTouching) return;
  updateHorizontalCrosshair(e.clientX, e.clientY);
  const idx = getIndexFromClientX(e.clientX);
  if (idx >= 0) {{
    chart.dispatchAction({{ type: 'showTip', seriesIndex: 5, dataIndex: idx }});
    renderCard(idx);
    positionCard(e.clientX, e.clientY);
  }}
}});

chartDom.addEventListener('mouseleave', () => {{
  if (!isTouching) {{
    chart.dispatchAction({{ type: 'hideTip' }});
    hideCard();
  }}
}});

// 手機觸控：按壓移動時顯示貫穿五圖的垂直虛線 + 所在欄位水平虛線，放開手指才顯示數據卡！
chartDom.addEventListener('touchstart', (e) => {{
  if (e.touches.length !== 1) return;
  const rect = chartDom.getBoundingClientRect();
  const relY = e.touches[0].clientY - rect.top;
  // 若按在最底部 dataZoom 拉桿區（最後 40px），交由拉桿原生拖曳處理
  if (relY > rect.height - 40) return;

  isTouching = true;
  hideCard();
  lastTouchX = e.touches[0].clientX;
  lastTouchY = e.touches[0].clientY;
  updateHorizontalCrosshair(lastTouchX, lastTouchY);
  const idx = getIndexFromClientX(lastTouchX);
  if (idx >= 0) {{
    lastTouchIdx = idx;
    chart.dispatchAction({{ type: 'showTip', seriesIndex: 5, dataIndex: idx }});
    pillDom.innerText = '📅 ' + D.dates[idx] + '（放開顯示數據）';
    pillDom.style.display = 'block';
  }}
}}, {{ passive: true }});

chartDom.addEventListener('touchmove', (e) => {{
  if (!isTouching || e.touches.length !== 1) return;
  e.preventDefault(); // 防止左右滑動查價時頁面亂捲動或縮放
  lastTouchX = e.touches[0].clientX;
  lastTouchY = e.touches[0].clientY;
  updateHorizontalCrosshair(lastTouchX, lastTouchY);
  const idx = getIndexFromClientX(lastTouchX);
  if (idx >= 0) {{
    lastTouchIdx = idx;
    chart.dispatchAction({{ type: 'showTip', seriesIndex: 5, dataIndex: idx }});
    pillDom.innerText = '📅 ' + D.dates[idx] + '（放開顯示數據）';
  }}
}}, {{ passive: false }});

chartDom.addEventListener('touchend', () => {{
  if (!isTouching) return;
  isTouching = false;
  pillDom.style.display = 'none';
  if (lastTouchIdx >= 0) {{
    chart.dispatchAction({{ type: 'showTip', seriesIndex: 5, dataIndex: lastTouchIdx }});
    renderCard(lastTouchIdx);
    positionCard(lastTouchX, lastTouchY);
  }}
}});

// 快捷區間切換
function setRange(tag, btnEl) {{
  document.querySelectorAll('.range-btn').forEach(b => b.classList.remove('active'));
  if (btnEl) btnEl.classList.add('active');

  const n = D.dates.length;
  if (n === 0) return;
  const lastStr = D.dates[n - 1];
  const lastDate = new Date(lastStr.replace(/\\//g, '-'));
  let target = new Date(lastDate);

  if (tag === 'ALL') {{
    chart.dispatchAction({{ type: 'dataZoom', dataZoomIndex: 0, startValue: 0, endValue: n - 1 }});
    return;
  }} else if (tag === '1M') {{
    target.setMonth(target.getMonth() - 1);
  }} else if (tag === '3M') {{
    target.setMonth(target.getMonth() - 3);
  }} else if (tag === '6M') {{
    target.setMonth(target.getMonth() - 6);
  }} else if (tag === '1Y') {{
    target.setFullYear(target.getFullYear() - 1);
  }} else if (tag === 'YTD') {{
    target = new Date(lastDate.getFullYear(), 0, 1);
  }}

  const y = target.getFullYear();
  const m = String(target.getMonth() + 1).padStart(2, '0');
  const d = String(target.getDate()).padStart(2, '0');
  const targetStr = `${{y}}/${{m}}/${{d}}`;

  let startIdx = D.dates.findIndex(dt => dt >= targetStr);
  if (startIdx < 0) startIdx = 0;

  chart.dispatchAction({{
    type: 'dataZoom',
    dataZoomIndex: 0,
    startValue: startIdx,
    endValue: n - 1
  }});
}}

window.addEventListener('resize', () => chart.resize());
</script>
</body>
</html>
"""
    return html
