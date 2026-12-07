"""
Exploration ledger: strategy variants tried after the first dev run, on DEV only.

Searching many variants will always turn up one that looks good on the data it
was searched on, so this script keeps an honest record:
  * every variant ever run is stored in results/explore.json (nothing is dropped)
  * each is reported on DEV's first half (Jan-Apr) and second half (May-Aug)
    separately; an edge that only shows in one half is likely noise
  * White's Reality Check is computed over *all* variants in the ledger, so the
    best one's p-value accounts for how many were tried

Promotion rule, fixed before any variant was run: mean R > 0 in both halves,
at least 25 trades in each half, and the full-DEV per-trade t-statistic > 1.
Promoted variants are candidates for the one-time lockbox evaluation.

    python -m ml.explore                 # run every family not yet in the ledger
    python -m ml.explore exits setups    # (re)run some families
"""
import argparse
import copy
import time

import numpy as np

from ml import config
from ml.common import (bootstrap_mean, daily_series, days_between, gated_sessions, log, read_result, reality_check,
                       run, setup_logging, summarize, trade_stats, write_result)

H1 = ("2026-01-01", "2026-04-30")
H2 = ("2026-05-01", "2026-08-31")
MIN_TRADES_HALF = 25
MIN_T_FULL = 1.0

# Midterm base strategy + the two fixes from the first dev run
FIXED = {**copy.deepcopy(config.BASE_STRATEGY), "min_risk_pct": 1.0}
CORE = {"type": "pullback", "params": {"max_retrace_pct": 50, "lookback": 20, "min_bars": 1, "max_bars": 6, "min_move_pct": 3}}


def window(start: int, end: int) -> dict:
    return {"type": "time_window", "params": {"start": start, "end": end}}


def exit_below(indicator: str, length: int | None = None) -> dict:
    return {"indicator": indicator, "params": {"length": length} if length else {},
            "operator": "price_crosses_below_indicator", "value": None}


def variant(base: dict, name: str, rules_extra=(), **overrides) -> dict:
    s = copy.deepcopy(base)
    s["name"] = name
    s["entry_rules"] = s["entry_rules"] + list(rules_extra)
    s.update(overrides)
    return s


def with_criteria(base: dict, **criteria) -> dict:
    s = copy.deepcopy(base)
    s["universe"]["criteria"] = {**s["universe"]["criteria"], **criteria}
    return s


def setup(name: str, rules: list, **overrides) -> dict:
    """A different setup on the same scanner universe, with the same costs, sizing and exits."""
    return variant({**FIXED, "entry_rules": []}, name, rules, **overrides)


FAMILIES = {
    # The first run's diagnosis: tight stops, late-day signals, the break_high trigger
    "fixes": lambda: [
        variant(FIXED, f"fixed, signals {a}-{b}, {trig}", [window(a, b)] if (a, b) != (400, 1600) else [], entry_trigger=trig)
        for (a, b) in [(400, 1600), (400, 1330), (400, 1130), (930, 1330), (1030, 1330)]
        for trig in ("break_high", "confirmed_break")
    ] + [
        variant(FIXED, f"fixed, min stop {m}%", min_risk_pct=m) for m in (2.0, 3.0)
    ] + [
        variant(FIXED, "fixed, signal-candle-low stop", stop_type="signal_low"),
    ],
    # Exits: smaller/larger targets, no target (ride to the close), trail on a line
    "exits": lambda: [
        variant(FIXED, f"fixed + 04:00-13:30, target {rr}R", [window(400, 1330)], reward_risk=rr)
        for rr in (1.0, 1.5, 3.0)
    ] + [
        variant(FIXED, "fixed + 04:00-13:30, no target, exit on close below EMA9", [window(400, 1330)],
                reward_risk=None, exit_conditions=[exit_below("EMA", 9)]),
        variant(FIXED, "fixed + 04:00-13:30, no target, exit on close below VWAP", [window(400, 1330)],
                reward_risk=None, exit_conditions=[exit_below("VWAP")]),
        variant(FIXED, "fixed + 04:00-13:30, 2R target or close below EMA9", [window(400, 1330)],
                exit_conditions=[exit_below("EMA", 9)]),
        variant(FIXED, "fixed + 04:00-13:30, no target, hold to the close", [window(400, 1330)], reward_risk=None),
    ],
    # Other well-known intraday setups on the same gappers
    "setups": lambda: [
        setup(f"opening range breakout {m}min, stop at range {at}, {rr}R",
              [{"type": "opening_range", "params": {"minutes": m, "entry": "breakout", "stop_at": at}}],
              entry_trigger="close", reward_risk=rr)
        for m in (5, 15, 30) for at in ("low", "mid") for rr in (1.5, 2.0)
    ] + [
        setup("opening range first candle green (Zarattini-Aziz), 5min",
              [{"type": "opening_range", "params": {"minutes": 5, "entry": "first_candle", "stop_at": "low"}}],
              entry_trigger="close", reward_risk=None),
        setup("VWAP bounce", [{"type": "line_bounce", "params": {"line": "VWAP", "tolerance_pct": 0.5}}, window(930, 1330)],
              stop_type="signal_low"),
        setup("EMA9 bounce above VWAP", [{"type": "line_bounce", "params": {"line": "EMA", "length": 9, "tolerance_pct": 0.5}},
                                         {"type": "holds_above", "params": {"line": "VWAP", "bars": 3, "use": "close"}},
                                         window(930, 1330)], stop_type="signal_low"),
        setup("fair value gap fill", [{"type": "fair_value_gap", "params": {"lookback": 20, "min_gap_pct": 1.0}},
                                      window(930, 1330)]),
        setup("liquidity sweep of swing low", [{"type": "liquidity_sweep", "params": {"swing": 10, "window": 6}},
                                               window(930, 1330)]),
        setup("high-of-day breakout on volume", [{"type": "breakout", "params": {"lookback": 30}},
                                                  {"type": "volume_spike", "params": {"lookback": 20, "multiple": 2}},
                                                  window(930, 1330)], stop_type="signal_low"),
    ],
    # Narrower scanner universes (subsets of the base universe, so no new downloads)
    "universe": lambda: [
        with_criteria(variant(FIXED, f"fixed + 04:00-13:30, {label}", [window(400, 1330)]), **crit)
        for label, crit in [
            ("price $5-20", {"min_price": 5}),
            ("price $3-10", {"max_price": 10}),
            ("change >= 50%", {"min_change_pct": 50}),
            ("float <= 5M", {"max_float": 5_000_000}),
            ("relative volume >= 10x", {"min_rvol": 10}),
        ]
    ],
    # The first families lost in Jan-Apr and made money in May-Aug almost across
    # the board, and May-Aug had more gappers per day. Can a filter that only
    # uses information available at the time (no hindsight) tell the two apart?
    "regime": lambda: [
        {**strat, "name": f"{strat['name']} | {label}", "regime": regime}
        for strat in REGIME_BASES()
        for label, regime in [
            ("hot market: gappers over prior 5 days above their running median", {"kind": "hot_market", "days": 5}),
            ("hot market: gappers over prior 10 days above their running median", {"kind": "hot_market", "days": 10}),
            ("setup working: last 20 signals' mean R > 0", {"kind": "trailing_edge", "n": 20}),
            ("setup working: last 50 signals' mean R > 0", {"kind": "trailing_edge", "n": 50}),
        ]
    ],
    # Robustness check of the most stable candidate so far (ORB 30min, stop at range
    # mid, 2R, hot-market filter): does the edge survive nearby settings, or is it one lucky point?
    "orb_neighbourhood": lambda: [
        {**setup(f"ORB {m}min, stop at range {at}, {rr}R | hot market {d}d",
                 [{"type": "opening_range", "params": {"minutes": m, "entry": "breakout", "stop_at": at}}],
                 entry_trigger="close", reward_risk=rr),
         "regime": {"kind": "hot_market", "days": d}}
        for m, at, rr, d in [
            (30, "mid", 2.0, 20), (30, "mid", 1.5, 10), (30, "mid", 2.5, 10), (30, "mid", 3.0, 10),
            (20, "mid", 2.0, 10), (45, "mid", 2.0, 10), (60, "mid", 2.0, 10), (30, "low", 2.0, 10),
            (15, "mid", 2.0, 10), (15, "low", 2.0, 10),
        ]
    ],
}


def REGIME_BASES() -> list[dict]:
    return [
        variant(FIXED, "fixed + 04:00-13:30", [window(400, 1330)]),
        variant(FIXED, "fixed + 04:00-13:30, exit on close below VWAP", [window(400, 1330)],
                reward_risk=None, exit_conditions=[exit_below("VWAP")]),
        setup("opening range breakout 30min, stop at range mid, 2.0R",
              [{"type": "opening_range", "params": {"minutes": 30, "entry": "breakout", "stop_at": "mid"}}],
              entry_trigger="close", reward_risk=2.0),
    ]


def regime_filter(s: dict, regime: dict, gated: list[dict], period: tuple[str, str] = config.DEV):
    """
    entry_filter(session, row) that only uses information from before the entry.
    `gated` may reach back before `period` (e.g. DEV history for the lockbox):
    the hot-market filter's running median then starts from that earlier history.
    """
    days = days_between(min(g["day"] for g in gated), period[1])
    if regime["kind"] == "hot_market":
        counts = np.array([sum(1 for g in gated if g["day"] == d) for d in days], float)
        n = regime["days"]
        hot = {}
        for i, d in enumerate(days):
            if i < n + 5:
                hot[d] = True  # not enough history yet: trade as normal
                continue
            recent = counts[i - n:i].mean()  # prior days only
            history = [counts[j - n:j].mean() for j in range(n, i)]
            hot[d] = recent > np.median(history)
        return lambda session, row: hot.get(session["day"], True)

    # trailing_edge: every signal of the strategy traded on its own ("shadow" trades);
    # a signal is allowed when the last n shadow trades that had already closed averaged R > 0
    from backtest.universe import prepare_sessions
    from ml.dataset import simulate_trade
    from ml.common import strategy_from
    strat = strategy_from(s)
    shadow = []
    for sess in prepare_sessions(strat, [g for g in gated if period[0] <= g["day"] <= period[1]]):
        for i in sess["tradable"][:-1]:
            if sess["rows"][i]["enter"]:
                t = simulate_trade(strat, sess, i)
                if t is not None:
                    shadow.append((t["exit_ts"], t.get("r_multiple", 0.0)))
    shadow.sort()
    exits = np.array([e for e, _ in shadow])
    rs = np.array([r for _, r in shadow])
    n = regime["n"]

    def allow(session, row):
        k = int(np.searchsorted(exits, row["ts"], side="left"))  # shadow trades closed before this candle
        return k < n or rs[k - n:k].mean() > 0
    return allow


def evaluate(s: dict, gated_cache: dict) -> dict:
    key = repr(sorted(s["universe"]["criteria"].items()))
    if key not in gated_cache:
        gated_cache[key] = gated_sessions(s, *config.DEV)
    gated = gated_cache[key]
    regime = s.get("regime")
    full = run(s, gated, *config.DEV, entry_filter=regime_filter(s, regime, gated) if regime else None)
    h1 = [t for t in full["trades"] if _day(t) <= H1[1]]
    h2 = [t for t in full["trades"] if _day(t) >= H2[0]]
    st1, st2, stf = trade_stats(h1), trade_stats(h2), summarize(full)
    promoted = bool(
        st1["trades"] >= MIN_TRADES_HALF and st2["trades"] >= MIN_TRADES_HALF
        and (st1["mean_r"] or 0) > 0 and (st2["mean_r"] or 0) > 0 and (stf["t_stat"] or 0) > MIN_T_FULL
    )
    return {"name": s["name"], "strategy": s, "h1": st1, "h2": st2, "full": stf, "promoted": promoted,
            "daily_r": daily_series(full["trades"], days_between(*config.DEV)).round(4).tolist()}


def _day(trade: dict) -> str:
    from datetime import datetime
    from ml.common import ET
    return datetime.fromtimestamp(trade["exit_ts"], tz=ET).strftime("%Y-%m-%d")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("families", nargs="*", help=f"some of {list(FAMILIES)}; default: those not yet run")
    args = ap.parse_args()
    setup_logging("explore")
    t0 = time.time()

    ledger = read_result("explore") or {"variants": []}
    done = {v["family"] for v in ledger["variants"]}
    families = args.families or [f for f in FAMILIES if f not in done]
    gated_cache = {}
    for fam in families:
        log.info("family %s", fam)
        ledger["variants"] = [v for v in ledger["variants"] if v["family"] != fam]
        for s in FAMILIES[fam]():
            t = time.time()
            row = {"family": fam, **evaluate(s, gated_cache)}
            ledger["variants"].append(row)
            log.info("  %-70s H1 %4s tr %6s R | H2 %4s tr %6s R | full t %5s %s (%.0fs)", row["name"][:70],
                     row["h1"]["trades"], row["h1"]["mean_r"], row["h2"]["trades"], row["h2"]["mean_r"],
                     row["full"]["t_stat"], "PROMOTED" if row["promoted"] else "", time.time() - t)

    variants = ledger["variants"]
    matrix = np.column_stack([v["daily_r"] for v in variants])
    rc = reality_check(matrix)
    best = variants[rc["best_model"]]
    rc["best_name"] = best["name"]
    rc["best_daily_r"] = bootstrap_mean(np.array(best["daily_r"]))
    log.info("%d variants in the ledger; best %s; Reality Check p=%.3f (naive %.3f)", len(variants), best["name"],
             rc["p_value_reality_check"], rc["p_value_naive_best"])
    write_result("explore", {
        "approach": {
            "halves": {"h1": H1, "h2": H2},
            "promotion_rule": f"mean R > 0 in both halves, >= {MIN_TRADES_HALF} trades in each, full-DEV t > {MIN_T_FULL}",
            "reality_check": "over every variant in the ledger (benchmark: not trading)",
        },
        "variants": variants,
        "reality_check": rc,
        "promoted": [v["name"] for v in variants if v["promoted"]],
        "runtime_s": round(time.time() - t0),
    })


if __name__ == "__main__":
    main()
