"""Telegram Bot 推播通知模組。"""

from __future__ import annotations

import os
from typing import List, Optional, Tuple

import requests


EXCLUDED_TELEGRAM_CATEGORIES = {"槓桿/反向", "債券型"}


def _format_item_line(r: dict) -> str:
    """格式化單檔標的推播列。"""
    kd_tag = "金叉" if r.get("kd_golden_cross") else ("偏冷" if r.get("kd_oversold") else "")
    kd_str = f"KD {r['week_k']:.0f}/{r['week_d']:.0f}" + (f"({kd_tag})" if kd_tag else "")
    ch_tag = "站回下緣" if r.get("channel_just_reclaimed") else f"通{r['channel_level']}"
    cat = r.get("category", "")
    tag_type = f"ETF・{cat}" if r["type"] == "ETF" and cat else ("ETF" if r["type"] == "ETF" else "權值股")
    ma60_tag = f"｜{r['ma60w_cross_tag']}" if r.get("ma60w_cross") in ("breakout", "breakdown") and r.get("ma60w_cross_tag") else ""
    base_line = (
        f"• <b>{r['code']} {r['name']}</b> [{tag_type}] 現價 <code>{r['close']:.2f}</code>\n"
        f"  3.5Y位階<b>{r['staff_35y_level']}</b>(R² {r['staff_35y_r2']:.2f})｜{ch_tag}｜{kd_str}{ma60_tag}"
    )
    if r.get("type") == "STOCK" and r.get("health_grade"):
        track = r.get("health_track", "standard")
        if track == "financial":
            base_line += "\n  🏦 體質：金融軌道（建議看PB河流與配息）"
        elif track in ("construction", "holding"):
            base_line += "\n  🏗️ 體質：特殊軌道（建議看PB河流）"
        else:
            grade = r.get("health_grade", "-")
            score = r.get("health_score", 0.0)
            crit = int(r.get("health_critical_flags", 0) or 0)
            emily = int(r.get("health_emily_passed", 0) or 0)
            if crit > 0:
                base_line += f"\n  🚨 體質 <b>{grade}({score:.0f}分)</b>｜<b>{crit}項重大紅旗</b>｜艾{emily}/10"
            else:
                base_line += f"\n  🏥 體質 <b>{grade}({score:.0f}分)</b>｜✅0紅旗｜艾{emily}/10"
    return base_line


def build_telegram_messages(
    payload: dict,
    mode: str = "intraday",
    dashboard_url: str = "",
    max_items_per_section: int = 15,
) -> List[str]:
    """將嚴選後的掃描結果組裝為符合 Telegram 4096 字元限制的推播訊息。"""
    mode_label = "13:00 盤中預警" if mode == "intraday" else "收盤校正總結"
    header = (
        f"📈 <b>台股樂活五線譜嚴選日報（{mode_label}）</b>\n"
        f"🕒 時間：{payload['scan_time']}\n"
        f"🔎 掃描：{payload['evaluated_count']} 檔（全市場 ETF + 市值前 200 大）\n"
        f"🎯 嚴選條件：R²≥0.70｜通道位階2｜週K&lt;25｜排除槓桿/債券｜個股附體質排雷\n"
        f"━━━━━━━━━━━━━━━━━━\n"
    )

    items = payload.get("items", [])

    # 套用嚴選基礎濾網（排除槓桿/反向與債券型，保留總經原物料與其餘原型標的）
    def _pass_strict(r: dict) -> bool:
        if r.get("category") in EXCLUDED_TELEGRAM_CATEGORIES:
            return False
        if r.get("staff_35y_r2", 0) < 0.70:
            return False
        if r.get("channel_level") != 2:
            return False
        if r.get("week_k", 100) >= 25.0:
            return False
        return True

    strict_items = [r for r in items if _pass_strict(r)]

    # 1. S 級全共振（0.5Y / 1Y / 3.5Y 全正斜率 + 3.5Y 位階 1~2 + 通道 2 + 週K<25）
    tier_s_list = [r for r in strict_items if r.get("resonance_tier") == "S"]
    # 2. A 級長多缺角買點（3.5Y 正斜率 + 位階 1~2 + 通道 2 + 週K<25）
    tier_a_list = [r for r in strict_items if r.get("resonance_tier") == "A"]
    # 3. 短天期正斜率位階 1 波段訊號（同樣符合嚴選濾網）
    short_buy_list = [
        r for r in strict_items
        if r.get("is_short_buy") and r.get("resonance_tier") not in ("S", "A")
    ]

    sections: List[str] = []

    if tier_s_list:
        lines = [f"🏆 <b>S級全週期共振（{len(tier_s_list)} 檔）</b>"]
        for r in tier_s_list[:max_items_per_section]:
            lines.append(_format_item_line(r))
        if len(tier_s_list) > max_items_per_section:
            lines.append(f"<i>...另有 {len(tier_s_list) - max_items_per_section} 檔，請至儀表板查看</i>")
        sections.append("\n".join(lines))
    else:
        sections.append("🏆 <b>S級全週期共振</b>：今日無符合條件標的")

    if tier_a_list:
        lines = [f"🔥 <b>A級長多缺角買點（{len(tier_a_list)} 檔）</b>"]
        for r in tier_a_list[:max_items_per_section]:
            lines.append(_format_item_line(r))
        if len(tier_a_list) > max_items_per_section:
            lines.append(f"<i>...另有 {len(tier_a_list) - max_items_per_section} 檔，請至儀表板查看</i>")
        sections.append("\n".join(lines))
    else:
        sections.append("🔥 <b>A級長多缺角買點</b>：今日無符合條件標的")

    if short_buy_list:
        lines = [f"⚡ <b>短天期(0.5Y/1Y)正斜率位階1（{len(short_buy_list)} 檔）</b>"]
        for r in short_buy_list[:max_items_per_section]:
            lines.append(_format_item_line(r))
        if len(short_buy_list) > max_items_per_section:
            lines.append(f"<i>...另有 {len(short_buy_list) - max_items_per_section} 檔</i>")
        sections.append("\n".join(lines))

    # 4. 本週剛突破／跌破 60 週均線（排除槓桿／債券類，不限 R² 與通道條件）
    def _format_ma60_line(r: dict) -> str:
        cat = r.get("category", "")
        tag_type = f"ETF・{cat}" if r.get("type") == "ETF" and cat else ("ETF" if r.get("type") == "ETF" else "權值股")
        ma60_val = f"{r['ma60w_price']:.2f}" if r.get("ma60w_price") is not None else "-"
        line = (
            f"• <b>{r['code']} {r['name']}</b> [{tag_type}] 現價 <code>{r['close']:.2f}</code> "
            f"vs 60W <code>{ma60_val}</code>"
        )
        if r.get("type") == "STOCK" and r.get("health_grade"):
            line += f"｜體質 {r['health_grade']}({r.get('health_score', 0):.0f}分)"
        return line

    ma60_pool = [
        r for r in items
        if r.get("category") not in EXCLUDED_TELEGRAM_CATEGORIES
        and r.get("ma60w_cross_weeks_ago") == 0
    ]
    ma60_breakouts = [r for r in ma60_pool if r.get("ma60w_cross") == "breakout"]
    ma60_breakdowns = [r for r in ma60_pool if r.get("ma60w_cross") == "breakdown"]

    if ma60_breakouts:
        lines = [f"🔺 <b>本週剛突破 60 週均線・中期轉多（{len(ma60_breakouts)} 檔）</b>"]
        for r in ma60_breakouts[:max_items_per_section]:
            lines.append(_format_ma60_line(r))
        if len(ma60_breakouts) > max_items_per_section:
            lines.append(f"<i>...另有 {len(ma60_breakouts) - max_items_per_section} 檔</i>")
        sections.append("\n".join(lines))

    if ma60_breakdowns:
        lines = [f"🔻 <b>本週剛跌破 60 週均線・轉空警戒（{len(ma60_breakdowns)} 檔）</b>"]
        for r in ma60_breakdowns[:max_items_per_section]:
            lines.append(_format_ma60_line(r))
        if len(ma60_breakdowns) > max_items_per_section:
            lines.append(f"<i>...另有 {len(ma60_breakdowns) - max_items_per_section} 檔</i>")
        sections.append("\n".join(lines))

    footer = ""
    if dashboard_url:
        footer = f"\n🔗 <a href='{dashboard_url}'>開啟互動式儀表板與回測系統</a>"

    # 分段確保不超過 3800 字元
    messages: List[str] = []
    current = header
    for sec in sections:
        candidate = current + "\n\n" + sec if current != header else current + sec
        if len(candidate) > 3600:
            messages.append(current)
            current = sec
        else:
            current = candidate
    current = current + footer
    messages.append(current)
    return messages


def send_telegram_text(
    text: str,
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
) -> Tuple[bool, str]:
    """發送單則 HTML 格式 Telegram 訊息（支援以逗號分隔多個 Chat ID 或群組/頻道 ID）。"""
    token = (bot_token or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    raw_cids = (chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()

    if not token or not raw_cids:
        return False, "未設定 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID 環境變數。"

    cid_list = [c.strip() for c in raw_cids.split(",") if c.strip()]
    if not cid_list:
        return False, "TELEGRAM_CHAT_ID 格式無效。"

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    errors: List[str] = []
    for cid in cid_list:
        try:
            resp = requests.post(
                url,
                json={
                    "chat_id": cid,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
                timeout=15,
            )
            if not (resp.status_code == 200 and resp.json().get("ok")):
                errors.append(f"ChatID {cid} 錯誤 ({resp.status_code}): {resp.text}")
        except Exception as exc:
            errors.append(f"ChatID {cid} 連線失敗: {exc}")

    if errors:
        return False, "；".join(errors)
    return True, f"已成功發送至 {len(cid_list)} 個接收對象"


def send_scan_report_telegram(
    payload: dict,
    mode: str = "intraday",
    dashboard_url: str = "",
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
) -> Tuple[bool, str]:
    """組裝並發送完整掃描日報至 Telegram。"""
    msgs = build_telegram_messages(payload, mode=mode, dashboard_url=dashboard_url)
    for m in msgs:
        ok, err = send_telegram_text(m, bot_token=bot_token, chat_id=chat_id)
        if not ok:
            return False, err
    return True, f"已成功發送 {len(msgs)} 則 Telegram 通知"


def _format_us_item_line(r: dict) -> str:
    """格式化單檔美股推播列（含基本面 PE / Forward PE / 營收成長）。"""
    kd_tag = "金叉" if r.get("kd_golden_cross") else ("偏冷" if r.get("kd_oversold") else "")
    kd_str = f"KD {r['week_k']:.0f}/{r['week_d']:.0f}" + (f"({kd_tag})" if kd_tag else "")
    ch_tag = "站回下緣" if r.get("channel_just_reclaimed") else f"通{r['channel_level']}"
    cat = r.get("category", "")
    tag_type = f"ETF・{cat}" if r["type"] == "ETF" and cat else ("ETF" if r["type"] == "ETF" else "美股龍頭")

    base_line = (
        f"• <b>{r['code']} {r['name']}</b> [{tag_type}] 現價 <code>${r['close']:.2f}</code>\n"
        f"  3.5Y位階<b>{r['staff_35y_level']}</b>(R² {r['staff_35y_r2']:.2f})｜{ch_tag}｜{kd_str}"
    )

    fund_parts: List[str] = []
    if r.get("trailing_pe") is not None:
        fund_parts.append(f"PE {r['trailing_pe']:.1f}")
    if r.get("forward_pe") is not None:
        fund_parts.append(f"預估PE {r['forward_pe']:.1f}")
    if r.get("revenue_growth_pct") is not None:
        fund_parts.append(f"營收 {r['revenue_growth_pct']:+.1f}%")

    if fund_parts:
        base_line += "\n  📊 " + "｜".join(fund_parts)
    return base_line


def build_us_telegram_messages(
    payload: dict,
    dashboard_url: str = "",
    max_items_per_section: int = 15,
) -> List[str]:
    """將美股嚴選掃描結果組裝為 Telegram 推播訊息（含基本面摘要）。"""
    header = (
        f"🇺🇸 <b>美股樂活五線譜早報（08:00 收盤嚴選）</b>\n"
        f"🕒 時間：{payload['scan_time']}\n"
        f"🔎 掃描：{payload['evaluated_count']} 檔（精選美股ETF + 前100大龍頭）\n"
        f"🎯 嚴選條件：R²≥0.70｜通道位階2｜週K&lt;25｜排除債券\n"
        f"━━━━━━━━━━━━━━━━━━\n"
    )

    items = payload.get("items", [])

    def _pass_strict(r: dict) -> bool:
        if r.get("category") in EXCLUDED_TELEGRAM_CATEGORIES:
            return False
        if r.get("staff_35y_r2", 0) < 0.70:
            return False
        if r.get("channel_level") != 2:
            return False
        if r.get("week_k", 100) >= 25.0:
            return False
        return True

    strict_items = [r for r in items if _pass_strict(r)]
    tier_s_list = [r for r in strict_items if r.get("resonance_tier") == "S"]
    tier_a_list = [r for r in strict_items if r.get("resonance_tier") == "A"]
    short_buy_list = [
        r for r in strict_items
        if r.get("is_short_buy") and r.get("resonance_tier") not in ("S", "A")
    ]

    sections: List[str] = []

    if tier_s_list:
        lines = [f"🏆 <b>S級全週期共振（{len(tier_s_list)} 檔）</b>"]
        for r in tier_s_list[:max_items_per_section]:
            lines.append(_format_us_item_line(r))
        sections.append("\n".join(lines))
    else:
        sections.append("🏆 <b>S級全週期共振</b>：今日無符合條件標的")

    if tier_a_list:
        lines = [f"🔥 <b>A級長多缺角買點（{len(tier_a_list)} 檔）</b>"]
        for r in tier_a_list[:max_items_per_section]:
            lines.append(_format_us_item_line(r))
        sections.append("\n".join(lines))
    else:
        sections.append("🔥 <b>A級長多缺角買點</b>：今日無符合條件標的")

    if short_buy_list:
        lines = [f"⚡ <b>短天期(0.5Y/1Y)正斜率位階1（{len(short_buy_list)} 檔）</b>"]
        for r in short_buy_list[:max_items_per_section]:
            lines.append(_format_us_item_line(r))
        sections.append("\n".join(lines))

    footer = ""
    if dashboard_url:
        footer = f"\n🔗 <a href='{dashboard_url}'>開啟互動式儀表板與回測系統</a>"

    messages: List[str] = []
    current = header
    for sec in sections:
        candidate = current + "\n\n" + sec if current != header else current + sec
        if len(candidate) > 3600:
            messages.append(current)
            current = sec
        else:
            current = candidate
    current = current + footer
    messages.append(current)
    return messages


def send_us_scan_report_telegram(
    payload: dict,
    dashboard_url: str = "",
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
) -> Tuple[bool, str]:
    """組裝並發送美股掃描早報至 Telegram。"""
    msgs = build_us_telegram_messages(payload, dashboard_url=dashboard_url)
    for m in msgs:
        ok, err = send_telegram_text(m, bot_token=bot_token, chat_id=chat_id)
        if not ok:
            return False, err
    return True, f"已成功發送 {len(msgs)} 則美股 Telegram 通知"
