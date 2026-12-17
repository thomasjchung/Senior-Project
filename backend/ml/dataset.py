"""
Meta-labeling dataset (RQ3): one row per entry signal of the primary strategy.

Each signal is traded on its own with the backtest engine's Book (same stop,
target, end-of-day exit and costs as a real backtest), so the label is exactly
what taking that trade would have earned:
    r      result in multiples of the planned risk, net of costs
    label  1 if r > 0 (the trade made money after costs)
Features come from the signal candle, i.e. only what was known when the order
was placed.

    python -m ml.dataset            # builds the dev dataset
"""
import argparse
import time

import numpy as np
import pandas as pd

from ml import config
from ml.common import gated_sessions, log, setup_logging, strategy_from, write_result
from ml.features import FEATURES, bar_features
from backtest.engine import Book
from backtest.universe import prepare_sessions


def simulate_trade(strategy, session: dict, i: int) -> dict | None:
    """Trade the signal at bar i of a session alone, exactly as the portfolio simulation would."""
    rows, tradable = session["rows"], session["tradable"]
    book = Book(strategy, 1_000_000.0)
    if not book.enter(rows[i], rows[i]["ts"], symbol=session["symbol"]):
        return None  # the setup's stop is unusable (or too far away)
    last = tradable[-1]
    for j in tradable[tradable > i]:
        if book.position is None:
            break
        row = rows[j]
        if book.check_stops(row, row["ts"]):
            break
        if row["exit_signal"]:
            book.close(float(row["close"]), row["ts"], "signal")
        elif j == last:
            book.close(float(row["close"]), row["ts"], "end_of_day")
    if book.position is not None:  # data ended before the session did
        book.close(float(rows[tradable[-1]]["close"]), rows[tradable[-1]]["ts"], "end_of_data")
    return book.trades[0]


def build(strategy_d: dict, start: str, end: str) -> pd.DataFrame:
    strategy = strategy_from(strategy_d)
    gated = [g for g in gated_sessions(strategy_d, start, end) if start <= g["day"] <= end]
    sessions = prepare_sessions(strategy, gated)
    signal_shift = 0 if strategy.entry_trigger == "close" else 1

    out = []
    for s in sessions:
        rows, tradable = s["rows"], s["tradable"]
        entries = [i for i in tradable[:-1] if rows[i]["enter"]]
        if not entries:
            continue
        feats = bar_features(s["frame"], s)
        for n_before, i in enumerate(entries):
            trade = simulate_trade(strategy, s, i)
            if trade is None:
                continue
            signal = i - signal_shift
            row = {k: feats.at[signal, k] for k in feats.columns}
            price, stop = float(rows[i]["enter_price"]), float(rows[i]["enter_stop"])
            row["risk_pct"] = (price - stop) / price * 100 if np.isfinite(stop) else np.nan
            row["entry_gap_pct"] = (price / float(rows[signal]["high"]) - 1) * 100 if signal_shift else 0.0
            row["signals_today"] = n_before
            out.append({
                "symbol": s["symbol"], "day": s["day"], "ts": int(rows[i]["ts"]),
                **row,
                "r": trade.get("r_multiple", 0.0), "label": int(trade["pnl"] > 0),
                "exit_reason": trade["exit_reason"], "exit_ts": trade["exit_ts"],
            })
    df = pd.DataFrame(out)
    if not df.empty:
        df = df.sort_values(["ts", "symbol"]).reset_index(drop=True)
        df = df[["symbol", "day", "ts", *FEATURES, "r", "label", "exit_reason", "exit_ts"]]
    return df


def dataset_path(period: str):
    return config.RESULTS_DIR / f"dataset_{period}.csv"


def load(period: str, rebuild: bool = False) -> pd.DataFrame:
    path = dataset_path(period)
    if path.exists() and not rebuild:
        return pd.read_csv(path)
    start, end = config.DEV if period == "dev" else config.LOCKBOX
    t = time.time()
    log.info("building %s dataset %s..%s", period, start, end)
    df = build(config.PRIMARY_STRATEGY, start, end)
    config.RESULTS_DIR.mkdir(exist_ok=True)
    df.to_csv(path, index=False)
    log.info("  %d signals, %.1f%% profitable after costs, mean R %.3f (%.0fs)",
             len(df), df["label"].mean() * 100 if len(df) else 0, df["r"].mean() if len(df) else 0, time.time() - t)
    return df


def describe(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"signals": 0}
    return {
        "signals": len(df),
        "stock_days": int(df.groupby(["symbol", "day"]).ngroups),
        "symbols": int(df["symbol"].nunique()),
        "days": int(df["day"].nunique()),
        "first_day": df["day"].min(),
        "last_day": df["day"].max(),
        "positive_rate": round(float(df["label"].mean()), 4),
        "mean_r": round(float(df["r"].mean()), 4),
        "exit_reasons": df["exit_reason"].value_counts().to_dict(),
        "feature_missing_pct": {k: round(float(df[k].isna().mean() * 100), 1) for k in FEATURES if df[k].isna().any()},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true", help="rebuild even if the CSV exists")
    args = ap.parse_args()
    setup_logging("dataset")
    # Only the development data; evaluate.py builds the lockbox dataset when it's time to look
    dev = load("dev", args.rebuild)
    write_result("dataset", {
        "primary_strategy": config.PRIMARY_STRATEGY,
        "periods": {"dev": config.DEV, "lockbox": config.LOCKBOX},
        "dev": describe(dev),
    })


if __name__ == "__main__":
    main()
