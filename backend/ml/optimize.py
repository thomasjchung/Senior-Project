"""
RQ4 - Systematic parameter optimization of the base strategy, and RQ2 - how
sensitive it is to its thresholds. DEV period only.

1. Sensitivity: vary one parameter at a time around the midterm values.
2. Walk-forward optimization: for each month m of DEV after the first few,
   search parameters on all earlier months (Bayesian TPE and plain random
   search, same budget), then trade the best ones in month m. Stitching the
   test months together gives an honest out-of-sample record of "optimize,
   then trade".
3. Final search on all of DEV; its best parameters go to evaluate.py for the
   lockbox. Every trial's daily results feed White's Reality Check: given how
   many variants were tried, is the best one's edge distinguishable from luck?

Objective: t-statistic of the per-trade R multiple (net of costs), which rewards
a consistent edge over a few lucky trades; under MIN_TRADES trades scores badly.

    python -m ml.optimize [--trials 40] [--final-trials 120]
"""
import argparse
import copy
import time

import numpy as np
import optuna

from ml import config
from ml.common import (bootstrap_mean, daily_series, days_between, equity_points, gated_sessions, log,
                       reality_check, setup_logging, strategy_from, summarize, trade_stats, write_result)
from backtest.universe import prepare_sessions, simulate

MIN_TRADES = 30
MIN_TRAIN_MONTHS = 3

# name: (kind, low, high, midterm value). None for max_risk_pct means "no limit".
SPACE = {
    "max_retrace_pct": ("float", 30, 75, 50),
    "min_move_pct": ("float", 1, 15, 3),
    "max_bars": ("int", 2, 12, 6),
    "lookback": ("int", 10, 40, 20),
    "green_ratio": ("float", 0.5, 2.0, 1.0),
    "vwap_bars": ("int", 1, 10, 5),
    "ema_bars": ("int", 1, 10, 5),
    "max_wick_pct": ("float", 25, 90, 50),
    "reward_risk": ("float", 1.0, 4.0, 2.0),
    "max_risk_pct": ("float", 5, 50, 50),
    "entry_trigger": ("cat", ["break_high", "confirmed_break"], None, "break_high"),
    # Added after the first dev run: closest allowed stop (0 = none, the midterm value)
    # and the New York time window signals may fire in (04:00-16:00 = no limit)
    "min_risk_pct": ("float", 0, 4, 0),
    "start_time": ("cat", [400, 930], None, 400),
    "end_time": ("cat", [1030, 1130, 1230, 1330, 1430, 1600], None, 1600),
}
BASE_PARAMS = {k: v[3] for k, v in SPACE.items()}


def apply(params: dict) -> dict:
    """Base strategy with these parameter values."""
    s = copy.deepcopy(config.BASE_STRATEGY)
    p = {**BASE_PARAMS, **params}
    rules = s["entry_rules"]
    rules[0]["params"].update(max_retrace_pct=p["max_retrace_pct"], min_move_pct=p["min_move_pct"],
                              max_bars=int(p["max_bars"]), lookback=int(p["lookback"]))
    rules[1]["params"]["ratio"] = p["green_ratio"]
    rules[2]["params"]["bars"] = int(p["vwap_bars"])
    rules[3]["params"]["bars"] = int(p["ema_bars"])
    rules[4]["params"]["max_wick_pct"] = p["max_wick_pct"]
    s["reward_risk"] = p["reward_risk"]
    s["max_risk_pct"] = p["max_risk_pct"] if p["max_risk_pct"] < 50 else None
    s["entry_trigger"] = p["entry_trigger"]
    s["min_risk_pct"] = p["min_risk_pct"] or None
    if (p["start_time"], p["end_time"]) != (400, 1600):
        rules.append({"type": "time_window", "params": {"start": int(p["start_time"]), "end": int(p["end_time"])}})
    return s


def suggest(trial: optuna.Trial) -> dict:
    out = {}
    for k, (kind, lo, hi, _) in SPACE.items():
        if kind == "float":
            out[k] = trial.suggest_float(k, lo, hi)
        elif kind == "int":
            out[k] = trial.suggest_int(k, lo, hi)
        else:
            out[k] = trial.suggest_categorical(k, lo)
    return out


def score(trades: list[dict]) -> float:
    st = trade_stats(trades)
    if st["trades"] < MIN_TRADES or st["t_stat"] is None:
        return -5.0 + st["trades"] / MIN_TRADES  # infeasible; nudge toward more trades
    return st["t_stat"]


class Evaluator:
    """Backtests parameter sets on a window of DEV, reusing the loaded sessions."""

    def __init__(self, gated: list[dict]):
        self.gated = gated

    def run(self, params: dict, start: str, end: str) -> dict:
        s = strategy_from(apply(params))
        sessions = prepare_sessions(s, [g for g in self.gated if start <= g["day"] <= end])
        return simulate(s, sessions, start, end, config.INITIAL_CAPITAL)


def search(ev: Evaluator, start: str, end: str, trials: int, sampler: str, seed: int, keep_days=None):
    """Returns (study, {trial number: daily R series}) for a search on [start, end]."""
    smp = optuna.samplers.TPESampler(seed=seed, n_startup_trials=min(15, trials // 3)) if sampler == "tpe" \
        else optuna.samplers.RandomSampler(seed=seed)
    study = optuna.create_study(direction="maximize", sampler=smp)
    study.enqueue_trial(BASE_PARAMS)  # the midterm configuration is always one of the candidates
    daily = {}

    def objective(trial):
        params = suggest(trial)
        res = ev.run(params, start, end)
        st = trade_stats(res["trades"])
        trial.set_user_attr("trades", st["trades"])
        trial.set_user_attr("mean_r", st["mean_r"])
        if keep_days is not None:
            daily[trial.number] = daily_series(res["trades"], keep_days)
        return score(res["trades"])

    study.optimize(objective, n_trials=trials, show_progress_bar=False)
    return study, daily


def sensitivity(ev: Evaluator, start: str, end: str) -> dict:
    """One-at-a-time sweeps around the midterm values (RQ2)."""
    out = {}
    for k, (kind, lo, hi, base) in SPACE.items():
        if kind == "cat":
            values = lo
        elif kind == "int":
            values = sorted(set(np.linspace(lo, hi, 6).round().astype(int).tolist() + [base]))
        else:
            values = sorted(set(np.round(np.linspace(lo, hi, 6), 2).tolist() + [base]))
        rows = []
        for v in values:
            res = ev.run({k: v}, start, end)
            st = trade_stats(res["trades"])
            rows.append({"value": v, "is_base": v == base, "trades": st["trades"], "mean_r": st["mean_r"],
                         "t_stat": st["t_stat"], "profit_factor": st["profit_factor"],
                         "return_pct": res["metrics"]["total_return_pct"]})
        out[k] = rows
        log.info("  sensitivity %s: mean R %s", k, [r["mean_r"] for r in rows])
    return out


def month_blocks(days: list[str]) -> list[list[str]]:
    months = {}
    for d in days:
        months.setdefault(d[:7], []).append(d)
    return list(months.values())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=40, help="trials per walk-forward fold and sampler")
    ap.add_argument("--final-trials", type=int, default=120, help="trials for the final search on all of DEV")
    ap.add_argument("--skip-sensitivity", action="store_true")
    args = ap.parse_args()
    setup_logging("optimize")
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    t0 = time.time()

    dev_start, dev_end = config.DEV
    ev = Evaluator([g for g in gated_sessions(config.BASE_STRATEGY, dev_start, dev_end) if dev_start <= g["day"] <= dev_end])
    days = days_between(dev_start, dev_end)

    base_dev = ev.run({}, dev_start, dev_end)
    log.info("base strategy on DEV: %s", trade_stats(base_dev["trades"]))

    sens = {}
    if not args.skip_sensitivity:
        log.info("sensitivity sweeps")
        sens = sensitivity(ev, dev_start, dev_end)

    # Walk-forward: optimize on the months before, trade the next month
    months = month_blocks(days)
    folds, oos = [], {"tpe": [], "random": [], "base": []}
    for i in range(MIN_TRAIN_MONTHS, len(months)):
        tr_start, tr_end = months[0][0], months[i - 1][-1]
        te_start, te_end = months[i][0], months[i][-1]
        fold = {"train": [tr_start, tr_end], "test": [te_start, te_end]}
        base_test = ev.run({}, te_start, te_end)
        oos["base"] += base_test["trades"]
        fold["base_test"] = trade_stats(base_test["trades"])
        for sampler in ("tpe", "random"):
            t = time.time()
            study, _ = search(ev, tr_start, tr_end, args.trials, sampler, seed=i)
            best = study.best_trial
            test = ev.run(best.params, te_start, te_end)
            oos[sampler] += test["trades"]
            fold[sampler] = {"best_params": best.params, "train_score": round(best.value, 3),
                             "train_trades": best.user_attrs.get("trades"), "test": trade_stats(test["trades"])}
            log.info("  WF %s->%s %s: train t=%.2f, test %s (%.0fs)", tr_end, te_start, sampler, best.value,
                     fold[sampler]["test"], time.time() - t)
        folds.append(fold)

    wf_days = [d for m in months[MIN_TRAIN_MONTHS:] for d in m]
    walk_forward = {
        "folds": folds,
        "test_period": [wf_days[0], wf_days[-1]] if wf_days else None,
        "out_of_sample": {k: {**trade_stats(v), "daily_r": bootstrap_mean(daily_series(v, wf_days))}
                          for k, v in oos.items()},
    }

    # Final search on all of DEV (used for the lockbox), keeping every trial's daily R for the Reality Check
    log.info("final search on all of DEV (%d trials)", args.final_trials)
    study, daily = search(ev, dev_start, dev_end, args.final_trials, "tpe", seed=0, keep_days=days)
    best = study.best_trial
    best_res = ev.run(best.params, dev_start, dev_end)
    matrix = np.column_stack([daily[k] for k in sorted(daily)])
    rc = reality_check(matrix)
    log.info("best on DEV: t=%.2f %s; Reality Check p=%.3f (naive p=%.3f)", best.value, trade_stats(best_res["trades"]),
             rc["p_value_reality_check"], rc["p_value_naive_best"])

    try:
        importance = {k: round(float(v), 4) for k, v in optuna.importance.get_param_importances(study).items()}
    except Exception as e:  # needs enough completed trials
        log.warning("parameter importance failed: %s", e)
        importance = {}

    trials = [{"number": t.number, "score": round(t.value, 3), "trades": t.user_attrs.get("trades"),
               "mean_r": t.user_attrs.get("mean_r"), "params": t.params}
              for t in study.trials if t.value is not None]

    write_result("optimize", {
        "approach": {
            "objective": f"t-statistic of per-trade R (net of costs), at least {MIN_TRADES} trades",
            "samplers": "Optuna TPE (Bayesian) vs. random search, same budget; midterm values always trial 0",
            "walk_forward": f"expanding window, train on >= {MIN_TRAIN_MONTHS} months, test on the next month",
            "trials_per_fold": args.trials,
            "final_trials": args.final_trials,
        },
        "space": {k: {"kind": v[0], "low": v[1], "high": v[2], "base": v[3]} for k, v in SPACE.items()},
        "dev_period": config.DEV,
        "base_dev": summarize(base_dev),
        "sensitivity": sens,
        "walk_forward": walk_forward,
        "final": {
            "best_params": best.params,
            "best_score": round(best.value, 3),
            "best_dev": summarize(best_res),
            "best_equity": equity_points(best_res),
            "base_equity": equity_points(base_dev),
            "param_importance": importance,
            "reality_check": rc,
            "trials": trials,
        },
        "optimized_strategy": apply(best.params),
        "runtime_s": round(time.time() - t0),
    })


if __name__ == "__main__":
    main()
