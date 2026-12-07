"""Data loading, simulation helpers, statistics and result I/O for the ML scripts."""
import hashlib
import json
import logging
import math
import pickle
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

# Run from backend/ as `python -m ml.<script>`; make the backend importable either way
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=RuntimeWarning)

from backtest.universe import gate_sessions, load_universe, prepare_sessions, simulate  # noqa: E402
from scanner.criteria import ScanCriteria  # noqa: E402
from scanner.history import trading_days  # noqa: E402
from strategies.models import StrategyConfig  # noqa: E402
from strategies.validator import validate_strategy  # noqa: E402
from ml import config  # noqa: E402

log = logging.getLogger("ml")
ET = ZoneInfo("America/New_York")


def setup_logging(name: str) -> None:
    config.RESULTS_DIR.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    root = logging.getLogger("ml")
    root.setLevel(logging.INFO)
    if not root.handlers:
        for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(config.RESULTS_DIR / f"{name}.log")):
            h.setFormatter(fmt)
            root.addHandler(h)
    for noisy in ("optuna", "yfinance", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


# ---------------------------------------------------------------- data

def strategy_from(d: dict) -> StrategyConfig:
    errors = validate_strategy(d)
    if errors:
        raise ValueError(f"invalid strategy {d.get('name')}: {errors}")
    return StrategyConfig.from_dict(d)


def gated_sessions(strategy_d: dict, start: str, end: str) -> list[dict]:
    """
    Point-in-time scanner sessions for a strategy's universe over [start, end].
    Strategy-rule independent, so cached on disk (intraday bars and floats are
    downloaded once by the backend's own loaders).
    """
    universe = strategy_d["universe"]
    criteria = ScanCriteria.from_dict(universe["criteria"])
    rth = bool(universe.get("regular_hours_only", True))
    key = json.dumps([criteria.to_dict(), rth, config.TIMEFRAME, start, end], sort_keys=True)
    path = config.CACHE_DIR / f"sessions_{start}_{end}_{hashlib.md5(key.encode()).hexdigest()[:10]}.pkl"
    if path.exists():
        with open(path, "rb") as f:
            return pickle.load(f)
    log.info("loading scanner universe %s..%s (first time: downloads intraday bars and floats)", start, end)
    t = time.time()
    data = load_universe(criteria, config.TIMEFRAME, start, end, max_candidate_days=None)
    gated = gate_sessions(data, criteria, rth)
    log.info("  %d candidate stock-days, %d sessions (%.0fs)", len(data["cands"]), len(gated), time.time() - t)
    config.CACHE_DIR.mkdir(exist_ok=True)
    with open(path, "wb") as f:
        pickle.dump(gated, f)
    return gated


def run(strategy_d: dict, gated: list[dict], start: str, end: str, entry_filter=None,
        sessions: list[dict] | None = None) -> dict:
    """Portfolio backtest of one strategy on (a date slice of) gated sessions."""
    s = strategy_from(strategy_d)
    if sessions is None:
        sessions = prepare_sessions(s, [g for g in gated if start <= g["day"] <= end])
    else:
        sessions = [x for x in sessions if start <= x["day"] <= end]
    return simulate(s, sessions, start, end, config.INITIAL_CAPITAL, entry_filter=entry_filter)


def days_between(start: str, end: str) -> list[str]:
    return trading_days(start, end)


# ---------------------------------------------------------------- statistics

def trade_stats(trades: list[dict]) -> dict:
    """Per-trade statistics, in R multiples (net of costs) and dollars."""
    n = len(trades)
    if n == 0:
        return {"trades": 0, "win_rate": None, "mean_r": None, "median_r": None, "sum_r": 0.0,
                "t_stat": None, "profit_factor": None, "pnl": 0.0, "pnl_ex_top3": 0.0}
    r = np.array([t.get("r_multiple", 0.0) for t in trades], float)
    pnl = np.array([t["pnl"] for t in trades], float)
    gross_win, gross_loss = pnl[pnl > 0].sum(), -pnl[pnl <= 0].sum()
    sd = r.std(ddof=1) if n > 1 else 0.0
    return {
        "trades": n,
        "win_rate": round(float((pnl > 0).mean() * 100), 1),
        "mean_r": round(float(r.mean()), 3),
        "median_r": round(float(np.median(r)), 3),
        "sum_r": round(float(r.sum()), 2),
        "t_stat": round(float(r.mean() / sd * math.sqrt(n)), 2) if sd > 0 else None,
        "profit_factor": round(float(gross_win / gross_loss), 2) if gross_loss > 0 else None,
        "pnl": round(float(pnl.sum()), 2),
        # The midterm found profits hinge on a few trades: what's left without the best three?
        "pnl_ex_top3": round(float(np.sort(pnl)[:-3].sum()), 2) if n > 3 else 0.0,
    }


def summarize(result: dict) -> dict:
    m = result["metrics"]
    return {
        **trade_stats(result["trades"]),
        "return_pct": m["total_return_pct"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "sharpe": m["sharpe_ratio"],
    }


def daily_series(trades: list[dict], days: list[str], value: str = "r_multiple") -> np.ndarray:
    """Sum of a trade value per trading day (0 on days without trades), by exit day."""
    idx = {d: i for i, d in enumerate(days)}
    out = np.zeros(len(days))
    for t in trades:
        d = datetime.fromtimestamp(t["exit_ts"], tz=ET).strftime("%Y-%m-%d")
        if d in idx:
            out[idx[d]] += t.get(value, 0.0) or 0.0
    return out


def stationary_bootstrap(n: int, reps: int, mean_block: float, rng: np.random.Generator) -> np.ndarray:
    """Politis-Romano stationary bootstrap: (reps, n) index arrays that resample blocks of days."""
    p = 1.0 / mean_block
    idx = np.empty((reps, n), dtype=int)
    idx[:, 0] = rng.integers(0, n, reps)
    new_block = rng.random((reps, n)) < p
    starts = rng.integers(0, n, (reps, n))
    for t in range(1, n):
        idx[:, t] = np.where(new_block[:, t], starts[:, t], (idx[:, t - 1] + 1) % n)
    return idx


def bootstrap_mean(x: np.ndarray, reps: int = 2000, mean_block: float = 5, seed: int = 0) -> dict:
    """95% CI of the mean daily value and the one-sided p-value of mean <= 0."""
    x = np.asarray(x, float)
    if len(x) < 5:
        return {"mean": None, "ci_low": None, "ci_high": None, "p_value": None}
    idx = stationary_bootstrap(len(x), reps, mean_block, np.random.default_rng(seed))
    means = x[idx].mean(axis=1)
    centered = means - x.mean()
    return {
        "mean": round(float(x.mean()), 4),
        "ci_low": round(float(np.percentile(means, 2.5)), 4),
        "ci_high": round(float(np.percentile(means, 97.5)), 4),
        "p_value": round(float((centered >= x.mean()).mean()), 4),
    }


def selection_test(r: np.ndarray, chosen: np.ndarray, reps: int = 5000, seed: int = 0) -> dict:
    """
    Does a filter pick better trades than chance? Compares the mean R of the chosen
    signals with the mean R of random subsets of the same size (permutation test).
    Needed because when the average signal loses, *any* filter that trades less
    looks better than no filter.
    """
    r, chosen = np.asarray(r, float), np.asarray(chosen, bool)
    k = int(chosen.sum())
    if k == 0 or k == len(r):
        return {"chosen": k, "mean_r_chosen": None, "mean_r_random": None, "p_value": None}
    rng = np.random.default_rng(seed)
    random_means = np.array([r[rng.choice(len(r), k, replace=False)].mean() for _ in range(reps)])
    observed = r[chosen].mean()
    return {
        "chosen": k,
        "mean_r_chosen": round(float(observed), 4),
        "mean_r_random": round(float(random_means.mean()), 4),
        "p_value": round(float((random_means >= observed).mean()), 4),
    }


def reality_check(matrix: np.ndarray, reps: int = 2000, mean_block: float = 5, seed: int = 0) -> dict:
    """
    White's (2000) Reality Check. matrix is (days, models) of daily performance
    relative to the benchmark (here: not trading, so 0). Tests H0: the best
    model has no edge, accounting for how many models were tried. Compared with
    the naive p-value of the best model tested alone.
    """
    f = np.asarray(matrix, float)
    n, k = f.shape
    means = f.mean(axis=0)
    stat = math.sqrt(n) * means.max()
    best = int(means.argmax())
    idx = stationary_bootstrap(n, reps, mean_block, np.random.default_rng(seed))
    boot = np.stack([f[i].mean(axis=0) for i in idx])  # (reps, k)
    rc_stats = math.sqrt(n) * (boot - means).max(axis=1)
    naive = math.sqrt(n) * (boot[:, best] - means[best])
    return {
        "models": k,
        "days": n,
        "best_model": best,
        "best_mean_daily_r": round(float(means[best]), 4),
        "p_value_reality_check": round(float((rc_stats >= stat).mean()), 4),
        "p_value_naive_best": round(float((naive >= stat).mean()), 4),
    }


# ---------------------------------------------------------------- results

def write_result(name: str, data: dict) -> Path:
    config.RESULTS_DIR.mkdir(exist_ok=True)
    path = config.RESULTS_DIR / f"{name}.json"
    data = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **data}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(_clean(data), indent=1))
    tmp.replace(path)
    log.info("wrote %s", path)
    return path


def read_result(name: str) -> dict | None:
    path = config.RESULTS_DIR / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else None


def _clean(o):
    """JSON-safe: numpy types to Python, NaN/inf to null."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        v = float(o)
        return v if math.isfinite(v) else None
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o


def equity_points(result: dict, every: int = 1) -> list[dict]:
    """Equity curve as [{t, equity}] for charts."""
    return result["equity_curve"][::every]
