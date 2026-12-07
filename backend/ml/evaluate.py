"""
RQ5 - Final comparison on the LOCKBOX period, which nothing before this script
has looked at. Run it once, after meta_label.py and optimize.py; re-running
after changing anything because of what it showed turns the lockbox into
development data.

Compared, all with realistic costs and risk-based sizing:
  base strategy (midterm tuned)          and the same without costs
  optimized strategy (optimize.py)
  primary strategy, every signal
  primary strategy, ML-approved signals only (meta_label.py)
  SPY buy-and-hold, and scaled to the strategies' market exposure

For each: trade statistics, a block-bootstrap 95% CI for the mean daily R, and
the p-value that the mean daily R is <= 0. The ML filter is also tested
against its own unfiltered primary strategy (paired by day).

    python -m ml.evaluate
"""
import pickle
import time
from contextlib import closing


from ml import config, dataset, meta_label
from ml.common import (bootstrap_mean, selection_test, daily_series, days_between, equity_points, gated_sessions, log,
                       read_result, run, setup_logging, strategy_from, summarize, write_result)
from ml.explore import regime_filter
from ml.meta_label import classification, r_stats
from backtest.universe import prepare_sessions, simulate
from scanner.market_db import connect


def spy_benchmark(start: str, end: str) -> dict | None:
    with closing(connect()) as conn:
        rows = conn.execute("SELECT day, close FROM daily_bars WHERE symbol = 'SPY' AND day BETWEEN date(?, '-7 day') AND ? ORDER BY day",
                            (start, end)).fetchall()
    before = [r["close"] for r in rows if r["day"] < start]
    during = [r for r in rows if r["day"] >= start]
    if not before or not during:
        return None
    ret = during[-1]["close"] / before[-1] - 1
    return {"return_pct": round(ret * 100, 2),
            "equity": [{"day": r["day"], "equity": round(config.INITIAL_CAPITAL * r["close"] / before[-1], 2)} for r in during]}


def exposure(trades: list[dict], days: list[str]) -> float:
    """Average share of starting capital in the market during the 6.5-hour regular session."""
    if not trades or not days:
        return 0.0
    dollar_seconds = sum(t["shares"] * t["entry_price"] * (t["exit_ts"] - t["entry_ts"]) for t in trades)
    return dollar_seconds / (config.INITIAL_CAPITAL * len(days) * 6.5 * 3600)


def main():
    setup_logging("evaluate")
    t0 = time.time()
    start, end = config.LOCKBOX
    days = days_between(start, end)
    log.info("LOCKBOX %s..%s (%d trading days)", start, end, len(days))

    rows = {}

    def add(key: str, label: str, result: dict, note: str = ""):
        rows[key] = {"label": label, "note": note, **summarize(result),
                     "daily_r": bootstrap_mean(daily_series(result["trades"], days)),
                     "exposure": round(exposure(result["trades"], days), 4),
                     "equity": equity_points(result)}
        log.info("  %-28s %s", label, {k: rows[key][k] for k in ("trades", "mean_r", "profit_factor", "return_pct")})

    base_gated = gated_sessions(config.BASE_STRATEGY, start, end)
    add("base", "Base (midterm tuned)", run(config.BASE_STRATEGY, base_gated, start, end))
    add("base_no_costs", "Base, no costs", run({**config.BASE_STRATEGY, **config.NO_COSTS}, base_gated, start, end),
        "same trades without slippage")

    opt = read_result("optimize")
    if opt:
        add("optimized", "Optimized (TPE on DEV)", run(opt["optimized_strategy"], base_gated, start, end),
            "parameters chosen on DEV by optimize.py")
    else:
        log.warning("no optimize.json; skipping the optimized strategy")

    # Exploration candidates frozen in config.LOCKBOX_CANDIDATES before this ran
    ledger = {v["name"]: v for v in (read_result("explore") or {}).get("variants", [])}
    for i, name in enumerate(getattr(config, "LOCKBOX_CANDIDATES", []), 1):
        v = ledger.get(name)
        if v is None:
            log.warning("candidate %r is not in the exploration ledger; skipped", name)
            continue
        s = v["strategy"]
        gated = gated_sessions(s, start, end)
        entry_filter = None
        if s.get("regime"):
            # The hot-market filter's running median uses DEV history, then the lockbox days as they pass
            history = [g for g in gated_sessions(s, *config.DEV) if g["day"] < start]
            entry_filter = regime_filter(s, s["regime"], history + gated, (start, end))
        add(f"candidate_{i}", f"Candidate {i}: {name}", run(s, gated, start, end, entry_filter=entry_filter),
            f"from the exploration ledger; DEV full t = {v['full']['t_stat']}, H1/H2 mean R = "
            f"{v['h1']['mean_r']}/{v['h2']['mean_r']}")

    primary = strategy_from(config.PRIMARY_STRATEGY)
    prim_gated = [g for g in gated_sessions(config.PRIMARY_STRATEGY, start, end) if start <= g["day"] <= end]
    sessions = prepare_sessions(primary, prim_gated)
    unfiltered = simulate(primary, sessions, start, end, config.INITIAL_CAPITAL)
    add("primary", "Primary, all signals", unfiltered, "high-recall version the model filters")

    ml = {}
    if meta_label.MODEL_PATH.exists():
        with open(meta_label.MODEL_PATH, "rb") as f:
            saved = pickle.load(f)
        lock = dataset.load("lockbox")
        p = saved["model"].predict_proba(lock[saved["features"]])[:, 1]
        approved = p >= saved["threshold"]
        key_of = {(s, int(t)): i for i, (s, t) in enumerate(zip(lock["symbol"], lock["ts"]))}

        def allow(session, row):
            i = key_of.get((session["symbol"], int(row["ts"])))
            return i is not None and bool(approved[i])

        filtered = simulate(primary, sessions, start, end, config.INITIAL_CAPITAL, entry_filter=allow)
        add("primary_ml", f"Primary + ML filter ({saved['name']})", filtered,
            f"takes signals scoring in the top {saved['take_fraction']:.0%} of DEV")
        y, r = lock["label"].to_numpy(), lock["r"].to_numpy()
        diff = daily_series(filtered["trades"], days) - daily_series(unfiltered["trades"], days)
        ml = {
            "model": saved["name"], "take_fraction": saved["take_fraction"], "threshold": saved["threshold"],
            "classification": classification(y, p),
            "approved_signals": r_stats(r[approved]),
            "rejected_signals": r_stats(r[~approved]),
            "calibration": meta_label.calibration(p, y, r) if len(lock) >= 20 else [],
            # Fewer trades alone helps when the average signal loses; is the model better than a random pick?
            "vs_random": selection_test(r, approved),
            "filter_minus_unfiltered_daily_r": bootstrap_mean(diff),
        }
        log.info("  ML on lockbox: AUC %s; approved %s vs rejected %s", ml["classification"]["auc"],
                 ml["approved_signals"]["mean_r"], ml["rejected_signals"]["mean_r"])
    else:
        log.warning("no meta_model.pkl; skipping the ML-filtered strategy")

    spy = spy_benchmark(start, end)
    if spy:
        spy["exposure_matched"] = {k: round(spy["return_pct"] * v["exposure"], 2) for k, v in rows.items()}

    # DEV numbers for the same strategies, to show what survived contact with new data
    meta = read_result("meta_label")
    dev_reference = {
        "base": opt and opt.get("base_dev"),
        "optimized": opt and opt["final"]["best_dev"],
        "optimized_walk_forward": opt and opt["walk_forward"]["out_of_sample"].get("tpe"),
        "primary_oof": meta and meta["baseline_oof"]["primary_unfiltered"],
        "primary_ml_oof": meta and next(
            (row["portfolio"] for row in meta["models"][meta["selected"]["model"]]["take_fractions"]
             if row["take_fraction"] == meta["selected"]["take_fraction"]), None),
    }

    write_result("evaluation", {
        "lockbox": [start, end],
        "trading_days": len(days),
        "costs": config.COSTS,
        "sizing": config.SIZING,
        "strategies": rows,
        "ml": ml,
        "spy": spy,
        "dev_reference": dev_reference,
        "runtime_s": round(time.time() - t0),
    })


if __name__ == "__main__":
    main()
