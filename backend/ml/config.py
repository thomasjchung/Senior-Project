"""
Settings shared by the offline ML experiments. Edit here, then re-run.

Periods
  DEV      used for everything that involves choosing: model training,
           walk-forward cross-validation, threshold choice, parameter search.
  LOCKBOX  looked at once, by evaluate.py, after every choice is frozen.

The lockbox is the most recent data. Note that the base strategy itself was
designed in the midterm while looking at Aug-Oct 2026, so the lockbox partly
overlaps data that influenced the *baseline* (not the ML or the optimizer).
To get a fully untouched lockbox, download older market history (e.g. 2025,
see `python -m ml.download_history`) and point LOCKBOX at it.
"""
import copy
import os
from pathlib import Path

ROOT = Path(__file__).parent
# ML_RESULTS_DIR=... keeps a run's outputs elsewhere (the app reads the same variable)
RESULTS_DIR = Path(os.environ.get("ML_RESULTS_DIR", ROOT / "results"))
CACHE_DIR = ROOT / "cache"

TIMEFRAME = "5Min"
INITIAL_CAPITAL = 10_000.0

DEV = ("2026-01-01", "2026-08-31")
LOCKBOX = ("2026-09-01", "2026-11-12")

# Walk-forward folds over DEV (expanding window, test on the next block of days)
CV_FOLDS = 5
EMBARGO_DAYS = 1  # trading days dropped between training and test data

# Realistic costs for $3-$20 small caps: each fill moves against the trade by
# max(10 bps, 2 cents) -- roughly half of a typical spread -- with no commission
# (Alpaca is commission-free).
COSTS = {"commission_per_share": 0.0, "slippage_bps": 10.0, "slippage_cents": 2.0}
NO_COSTS = {"commission_per_share": 0.0, "slippage_bps": 0.0, "slippage_cents": 0.0}

# Lose at most 1% of equity when a stop is hit, never committing more than 25% of cash
SIZING = {"sizing": "risk", "risk_per_trade_pct": 1.0, "position_size_pct": 25.0}

ROSS_CRITERIA = {
    "min_price": 3, "max_price": 20, "min_change_pct": 30, "min_rvol": 5,
    "min_volume": None, "max_float": 10_000_000, "avg_volume_days": 30,
    "include_unknown_float": False,
}

# The midterm's best development configuration ("Tuned": 5Min, break of the
# signal candle's high, pre-market allowed, 2:1), the baseline every ML variant
# is compared against.
BASE_STRATEGY = {
    "name": "Momentum pullback (tuned)",
    "style": "ross_momentum",
    "direction": "long",
    "universe": {"type": "scanner", "regular_hours_only": False, "criteria": ROSS_CRITERIA},
    "entry_rules": [
        {"type": "pullback", "params": {"max_retrace_pct": 50, "lookback": 20, "min_bars": 1, "max_bars": 6, "min_move_pct": 3}},
        {"type": "green_volume", "params": {"ratio": 1, "lookback": 10}},
        {"type": "holds_above", "params": {"line": "VWAP", "bars": 5, "use": "close"}},
        {"type": "holds_above", "params": {"line": "EMA", "length": 9, "bars": 5, "use": "close"}},
        {"type": "no_topping_tail", "params": {"max_wick_pct": 50, "bars": 3}},
    ],
    "entry_conditions": [], "exit_conditions": [], "logic": "AND",
    "entry_trigger": "break_high",
    "stop_type": "pullback_low",
    "reward_risk": 2,
    "exit_end_of_day": True,
    **SIZING,
    **COSTS,
}

# Meta-labeling needs many signals, so its *primary* strategy is a high-recall
# version of the base: a looser scanner and only the core pullback setup. The
# filters dropped here (green volume, VWAP/EMA holds, topping tails) become
# features, so the model can learn whether they help instead of us hard-coding them.
PRIMARY_CRITERIA = {**ROSS_CRITERIA, "min_change_pct": 20, "min_rvol": 3}
PRIMARY_STRATEGY = {
    **copy.deepcopy(BASE_STRATEGY),
    "name": "Momentum pullback (primary, high recall)",
    "universe": {"type": "scanner", "regular_hours_only": False, "criteria": PRIMARY_CRITERIA},
    "entry_rules": [
        {"type": "pullback", "params": {"max_retrace_pct": 60, "lookback": 20, "min_bars": 1, "max_bars": 8, "min_move_pct": 3}},
    ],
    # Stops within 1% of the entry are skipped: with 2-cent slippage per fill their
    # costs alone approach or exceed the planned risk (the first dev run found
    # trades losing up to 400R this way, which swamped every R statistic)
    "min_risk_pct": 1.0,
}


def strategy_dict(base: dict, **overrides) -> dict:
    d = copy.deepcopy(base)
    d.update(overrides)
    return d


# Frozen 2026-12-06, before the lockbox was evaluated: the exploration variants
# (ml/explore.py ledger names) that go to the lockbox alongside the base,
# optimized and ML-filtered strategies.
#   1. the plain fixes from the first dev run (min stop 1%, no signals after 13:30)
#   2. the only variant passing the pre-set promotion rule
#   3. the most stable variant (positive in both DEV halves, profitable without its top 3 trades)
LOCKBOX_CANDIDATES = [
    "fixed, signals 400-1330, break_high",
    "fixed + 04:00-13:30, exit on close below VWAP | hot market: gappers over prior 10 days above their running median",
    "opening range breakout 30min, stop at range mid, 2.0R | hot market: gappers over prior 10 days above their running median",
]
