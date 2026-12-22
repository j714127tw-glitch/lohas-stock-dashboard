"""全市場台股 ETF + 市值前 300 大批次掃描引擎。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import yfinance as yf

from src.health.service import quick_health_summary
from src.indicators import compute_weekly_ma60_cross, evaluate_resonance
from src.notifier import send_scan_report_telegram
from src.universe import fetch_tw_universe

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
LATEST_SCAN_PATH = DATA_DIR / "latest_scan.json"
TW_TZ = timezone(timedelta(hours=8))


def _extract_ticker_df(batch_df: pd.DataFrame, ticker: str, is_single: bool) -> pd.DataFrame:
    """從 yf.download 的批次結果抽取出單一標的的標準 OHLCV DataFrame。"""
    if batch_df is None or batch_df.empty:
        return pd.DataFrame()

    if is_single:
        sub = batch_df.copy()
    else:
        if not isinstance(batch_df.columns, pd.MultiIndex):
            return pd.DataFrame()
        if ticker not in batch_df.columns.get_level_values(0):
            return pd.DataFrame()
        sub = batch_df[ticker].copy()

    required_cols = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in sub.columns for c in required_cols):
        return pd.DataFrame()

    sub = sub[required_cols].dropna(subset=["Close"]).copy()
    if sub.empty:
        return sub

    if sub.index.tz is not None:
        sub.index = sub.index.tz_localize(None)
    sub.index = pd.to_datetime(sub.index).normalize()
    sub = sub[~sub.index.duplicated(keep="last")].sort_index()
    return sub


def _is_strict_stock_candidate(r: dict) -> bool:
    """判斷是否為符合嚴選條件且須執行體質排雷之個股。"""
    if r.get("type") != "STOCK":
        return False
    if r.get("staff_35y_r2", 0) < 0.70:
        return False
    if r.get("channel_level") != 2:
        return False
    if r.get("week_k", 100) >= 25.0:
        return False
    return bool(r.get("resonance_tier") in ("S", "A") or r.get("is_short_buy"))


def enrich_candidates_with_health(
    results: List[dict],
    max_health_enrich: int = 20,
) -> int:
    """僅針對嚴選候選個股補跑基本面體質排雷，避免打爆 FinMind API 限流。"""
    candidates = [r for r in results if _is_strict_stock_candidate(r)]
    if len(candidates) < max_health_enrich:
        seen = {r["code"] for r in candidates}
        for r in results:
            if len(candidates) >= max_health_enrich:
                break
            if r.get("type") == "STOCK" and r["code"] not in seen and r.get("resonance_tier") in ("S", "A"):
                candidates.append(r)
                seen.add(r["code"])

    enriched = 0
    for r in candidates[:max_health_enrich]:
        summary = quick_health_summary(r["code"])
        if summary:
            r.update(summary)
            enriched += 1
    return enriched


def run_batch_scan(
    top_n_stocks: int = 200,
    limit: Optional[int] = None,
    chunk_size: int = 50,
    min_trading_days: int = 250,
    enrich_health: bool = True,
    max_health_enrich: int = 20,
) -> dict:
    """
    批次下載全市場 ETF 與市值前 300 大個股，計算五線譜、通道、週KD與共振狀態，
    並將結果儲存至 data/latest_scan.json。
    """
    items, universe_stats = fetch_tw_universe(top_n_stocks=top_n_stocks)
    if limit is not None and limit > 0:
        items = items[:limit]

    item_by_ticker: Dict[str, dict] = {x["ticker"]: x for x in items}
    tickers = list(item_by_ticker.keys())

    results: List[dict] = []
    failed_count = 0
    skipped_short_history = 0

    for i in range(0, len(tickers), chunk_size):
        chunk = tickers[i : i + chunk_size]
        try:
            batch_df = yf.download(
                tickers=chunk,
                period="4y",
                auto_adjust=True,
                group_by="ticker",
                threads=True,
                progress=False,
            )
        except Exception:
            failed_count += len(chunk)
            continue

        is_single = len(chunk) == 1
        for tk in chunk:
            meta = item_by_ticker[tk]
            try:
                df = _extract_ticker_df(batch_df, tk, is_single=is_single)
                if len(df) < min_trading_days:
                    skipped_short_history += 1
                    continue

                res = evaluate_resonance(df)
                ma60 = compute_weekly_ma60_cross(df)
                s35 = res.staff_35y
                s1 = res.staff_1y
                s05 = res.staff_05y
                ch = res.channel
                kd = res.weekly_kd

                is_short_buy = bool(
                    (s05 is not None and s05.is_positive_slope and s05.level == 1)
                    or (s1 is not None and s1.is_positive_slope and s1.level == 1)
                )

                results.append(
                    {
                        "code": meta["code"],
                        "ticker": tk,
                        "name": meta["name"],
                        "type": meta["type"],
                        "category": meta.get("category", "ETF" if meta["type"] == "ETF" else "權值股"),
                        "date": df.index[-1].strftime("%Y-%m-%d"),
                        "close": round(float(df["Close"].iloc[-1]), 2),
                        "staff_35y_years": s35.actual_years,
                        "staff_35y_level": s35.level,
                        "staff_35y_pos_slope": s35.is_positive_slope,
                        "staff_35y_annual_slope": round(s35.annual_slope_pct, 1),
                        "staff_35y_r2": round(s35.r_squared, 3),
                        "staff_35y_m2": round(s35.latest_m2, 2),
                        "staff_35y_m1": round(s35.latest_m1, 2),
                        "staff_35y_tl": round(s35.latest_tl, 2),
                        "staff_1y_level": s1.level if s1 else None,
                        "staff_1y_pos_slope": s1.is_positive_slope if s1 else None,
                        "staff_05y_level": s05.level if s05 else None,
                        "staff_05y_pos_slope": s05.is_positive_slope if s05 else None,
                        "channel_level": ch.level,
                        "channel_just_reclaimed": ch.just_reclaimed_lb,
                        "channel_lb": round(ch.latest_lb, 2),
                        "channel_ub": round(ch.latest_ub, 2),
                        "week_k": round(kd.latest_k, 1),
                        "week_d": round(kd.latest_d, 1),
                        "kd_golden_cross": kd.is_golden_cross,
                        "kd_oversold": kd.is_oversold,
                        "is_resonant": res.is_resonant,
                        "resonance_tier": res.resonance_tier,
                        "is_short_buy": is_short_buy,
                        "resonance_score": res.resonance_score,
                        **ma60,
                    }
                )
            except Exception:
                failed_count += 1

    # 依綜合評分與 R² 排序
    results.sort(
        key=lambda r: (
            1 if r["is_resonant"] else 0,
            r["resonance_score"],
            r["staff_35y_r2"],
        ),
        reverse=True,
    )

    # 方式 B：僅對少數嚴選共振候選個股進行體質排雷補註
    health_enriched_count = 0
    if enrich_health and max_health_enrich > 0:
        health_enriched_count = enrich_candidates_with_health(results, max_health_enrich=max_health_enrich)

    now_tw = datetime.now(TW_TZ)
    payload = {
        "scan_time": now_tw.strftime("%Y-%m-%d %H:%M:%S"),
        "universe_stats": universe_stats,
        "evaluated_count": len(results),
        "skipped_short_history": skipped_short_history,
        "failed_count": failed_count,
        "resonant_count": sum(1 for r in results if r["is_resonant"]),
        "low_zone_count": sum(1 for r in results if r["staff_35y_pos_slope"] and r["staff_35y_level"] in (1, 2)),
        "short_buy_count": sum(1 for r in results if r["is_short_buy"]),
        "ma60w_breakout_count": sum(1 for r in results if r.get("ma60w_cross") == "breakout"),
        "ma60w_breakdown_count": sum(1 for r in results if r.get("ma60w_cross") == "breakdown"),
        "health_enriched_count": health_enriched_count,
        "items": results,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LATEST_SCAN_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="台股樂活五線譜與通道全市場掃描")
    parser.add_argument("--top-n", type=int, default=200, help="納入市值前 N 大個股（預設 200）")
    parser.add_argument("--limit", type=int, default=None, help="僅測試前 N 檔（開發測試用）")
    parser.add_argument("--notify", action="store_true", help="掃描完成後發送 Telegram 通知")
    parser.add_argument("--mode", type=str, default="intraday", choices=["intraday", "close"], help="掃描時段標籤")
    parser.add_argument("--dashboard-url", type=str, default="", help="附加於通知底部的儀表板網址")
    parser.add_argument("--no-health", action="store_true", help="停用嚴選個股體質排雷補註")
    args = parser.parse_args()

    payload = run_batch_scan(
        top_n_stocks=args.top_n,
        limit=args.limit,
        enrich_health=not args.no_health,
    )
    print(
        f"掃描完成：{payload['scan_time']} | "
        f"有效評估 {payload['evaluated_count']} 檔 | "
        f"共振 {payload['resonant_count']} 檔 | "
        f"短天期波段買點 {payload['short_buy_count']} 檔 | "
        f"個股體質排雷 {payload.get('health_enriched_count', 0)} 檔"
    )

    if args.notify:
        ok, msg = send_scan_report_telegram(
            payload,
            mode=args.mode,
            dashboard_url=args.dashboard_url,
        )
        print(f"Telegram 推播結果: {ok} - {msg}")
        if not ok:
            sys.exit(1)


if __name__ == "__main__":
    main()
