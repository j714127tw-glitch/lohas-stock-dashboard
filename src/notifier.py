"""Telegram Bot 推播通知模組。"""

from __future__ import annotations

import os
from typing import List, Optional, Tuple

import requests


def _format_item_line(r: dict) -> str:
    """格式化單檔標的推播列。"""
    kd_tag = "金叉" if r.get("kd_golden_cross") else ("偏冷" if r.get("kd_oversold") else "")
    kd_str = f"KD {r['week_k']:.0f}/{r['week_d']:.0f}" + (f"({kd_tag})" if kd_tag else "")
    ch_tag = "站回下緣" if r.get("channel_just_reclaimed") else f"通{r['channel_level']}"
    tag_type = "ETF" if r["type"] == "ETF" else "股"
    return (
        f"• <b>{r['code']} {r['name']}</b> [{tag_type}] 現價 <code>{r['close']:.2f}</code>\n"
        f"  3.5Y位階<b>{r['staff_35y_level']}</b>(R² {r['staff_35y_r2']:.2f})｜{ch_tag}｜{kd_str}"
    )


def build_telegram_messages(
    payload: dict,
    mode: str = "intraday",
    dashboard_url: str = "",
    max_items_per_section: int = 15,
) -> List[str]:
    """將掃描結果組裝為符合 Telegram 4096 字元限制的多則訊息。"""
    mode_label = "13:00 盤中預警" if mode == "intraday" else "收盤校正總結"
    header = (
        f"📈 <b>台股樂活五線譜日報（{mode_label}）</b>\n"
        f"🕒 時間：{payload['scan_time']}\n"
        f"🔎 掃描：{payload['evaluated_count']} 檔（全市場 ETF + 市值前 300 大）\n"
        f"━━━━━━━━━━━━━━━━━━\n"
    )

    items = payload.get("items", [])

    # 1. 強勢多週期共振買點
    resonant_list = [
        r for r in items
        if r.get("is_resonant") and r.get("staff_35y_r2", 0) >= 0.4
    ]
    # 2. 短天期正斜率位階 1 波段訊號
    short_buy_list = [
        r for r in items
        if r.get("is_short_buy") and not r.get("is_resonant")
    ]
    # 3. 3.5年正斜率低位階觀察名單（R² >= 0.6）
    low_zone_list = [
        r for r in items
        if r.get("staff_35y_pos_slope")
        and r.get("staff_35y_level") in (1, 2)
        and not r.get("is_resonant")
        and r.get("staff_35y_r2", 0) >= 0.6
    ]

    sections: List[str] = []

    if resonant_list:
        lines = [f"🔥 <b>多週期共振買點（{len(resonant_list)} 檔）</b>"]
        for r in resonant_list[:max_items_per_section]:
            lines.append(_format_item_line(r))
        if len(resonant_list) > max_items_per_section:
            lines.append(f"<i>...另有 {len(resonant_list) - max_items_per_section} 檔，請至儀表板查看</i>")
        sections.append("\n".join(lines))
    else:
        sections.append("🔥 <b>多週期共振買點</b>：今日無符合條件標的")

    if short_buy_list:
        lines = [f"⚡ <b>短天期(0.5Y/1Y)正斜率位階1（{len(short_buy_list)} 檔）</b>"]
        for r in short_buy_list[:max_items_per_section]:
            lines.append(_format_item_line(r))
        if len(short_buy_list) > max_items_per_section:
            lines.append(f"<i>...另有 {len(short_buy_list) - max_items_per_section} 檔</i>")
        sections.append("\n".join(lines))

    if low_zone_list:
        lines = [f"💎 <b>3.5Y 正斜率低位階觀察（R²≥0.6，共 {len(low_zone_list)} 檔）</b>"]
        for r in low_zone_list[:10]:
            lines.append(_format_item_line(r))
        if len(low_zone_list) > 10:
            lines.append(f"<i>...另有 {len(low_zone_list) - 10} 檔</i>")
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
