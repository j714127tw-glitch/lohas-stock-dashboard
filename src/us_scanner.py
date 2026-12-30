"""美股精選 ETF + 前 100 大龍頭二階段漏斗掃描引擎。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import yfinance as yf

from src.data_fetcher import fetch_fundamentals
from src.indicators import evaluate_resonance
from src.notifier import send_us_scan_report_telegram
from src.scanner import _extract_ticker_df
from src.us_universe import fetch_us_universe

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
LATEST_US_SCAN_PATH = DATA_DIR / "latest_us_scan.json"
TW_TZ = timezone(timedelta(hours=8))


def run_us_batch_scan(
    limit: Optional[int] = None,
    chunk_size: int = 40,
    min_trading_days: int = 250,
) -> dict:
    """
    二階段漏斗掃描美股：
      第一階段：批次下載 4 年還原股價，計算五線譜、樂活通道、週KD與共振分級。
      第二階段：僅針對符合嚴選技術面條件之標的抓取基本面（PE / Forward PE / 營收成長率）。
    """
    items, universe_stats = fetch_us_universe()
    if limit is not None and limit > 0:
        items = items[:limit]

    item_by_ticker: Dict[str, dict] = {x["ticker"]: x for x in items}
    tickers = list(item_by_ticker.keys())

    results: List[dict] = []
    failed_count = 0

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
                    continue

                res = evaluate_resonance(df)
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
                        "category": meta["category"],
                        "date": df.index[-1].strftime("%Y-%m-%d"),
                        "close": round(float(df["Close"].iloc[-1]), 2),
                        "staff_35y_years": s35.actual_years,
                        "staff_35y_level": s35.level,
                        "staff_35y_pos_slope": s35.is_positive_slope,
                        "staff_35y_annual_slope": round(s35.annual_slope_pct, 1),
                        "staff_35y_r2": round(s35.r_squared, 3),
                        "staff_1y_level": s1.level if s1 else None,
                        "staff_1y_pos_slope": s1.is_positive_slope if s1 else None,
                        "staff_05y_level": s05.level if s05 else None,
                        "staff_05y_pos_slope": s05.is_positive_slope if s05 else None,
                        "channel_level": ch.level,
                        "channel_just_reclaimed": ch.just_reclaimed_lb,
                        "week_k": round(kd.latest_k, 1),
                        "week_d": round(kd.latest_d, 1),
                        "kd_golden_cross": kd.is_golden_cross,
                        "kd_oversold": kd.is_oversold,
                        "is_resonant": res.is_resonant,
                        "resonance_tier": res.resonance_tier,
                        "is_short_buy": is_short_buy,
                        "resonance_score": res.resonance_score,
                        "trailing_pe": None,
                        "forward_pe": None,
                        "pb": None,
                        "revenue_growth_pct": None,
                    }
                )
            except Exception:
                failed_count += 1

    # 第二階段：只針對通過嚴選技術門檻的標的抓取基本面（節省請求與時間）
    for r in results:
        if r.get("category") == "債券型":
            continue
        is_candidate = (
            r.get("staff_35y_r2", 0) >= 0.70
            and r.get("channel_level") == 2
            and r.get("week_k", 100) < 25.0
            and (r.get("resonance_tier") in ("S", "A") or r.get("is_short_buy"))
        )
        if is_candidate:
            fund = fetch_fundamentals(r["ticker"])
            r["trailing_pe"] = fund.get("trailing_pe")
            r["forward_pe"] = fund.get("forward_pe")
            r["pb"] = fund.get("pb")
            r["revenue_growth_pct"] = fund.get("revenue_growth_pct")

    results.sort(
        key=lambda r: (
            1 if r["resonance_tier"] == "S" else (1 if r["resonance_tier"] == "A" else 0),
            r["resonance_score"],
            r["staff_35y_r2"],
        ),
        reverse=True,
    )

    now_tw = datetime.now(TW_TZ)
    payload = {
        "scan_time": now_tw.strftime("%Y-%m-%d %H:%M:%S"),
        "universe_stats": universe_stats,
        "evaluated_count": len(results),
        "failed_count": failed_count,
        "resonant_count": sum(1 for r in results if r["is_resonant"]),
        "tier_sa_count": sum(1 for r in results if r["resonance_tier"] in ("S", "A")),
        "short_buy_count": sum(1 for r in results if r["is_short_buy"]),
        "items": results,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LATEST_US_SCAN_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="美股樂活五線譜與通道精選掃描")
    parser.add_argument("--limit", type=int, default=None, help="僅測試前 N 檔（開發測試用）")
    parser.add_argument("--notify", action="store_true", help="掃描完成後發送 Telegram 通知")
    parser.add_argument("--dashboard-url", type=str, default="", help="附加於通知底部的儀表板網址")
    args = parser.parse_args()

    payload = run_us_batch_scan(limit=args.limit)
    print(
        f"美股掃描完成：{payload['scan_time']} | "
        f"有效評估 {payload['evaluated_count']} 檔 | "
        f"S/A嚴選 {payload['tier_sa_count']} 檔 | "
        f"短天期波段 {payload['short_buy_count']} 檔"
    )

    if args.notify:
        ok, msg = send_us_scan_report_telegram(
            payload,
            dashboard_url=args.dashboard_url,
        )
        print(f"Telegram 推播結果: {ok} - {msg}")
        if not ok:
            sys.exit(1)


if __name__ == "__main__":
    main()
