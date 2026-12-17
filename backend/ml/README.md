# Offline ML experiments

These scripts answer RQ2–RQ5 from the proposal. They run outside the app,
reuse the backtest engine and scanner universe, and write JSON results to
`ml/results/`, which the app's **ML** tab displays. Nothing here can be run
from the UI.

| Step | Script | Question | Output |
|---|---|---|---|
| 1 | `ml.dataset` | – | `dataset_dev.csv`: one row per signal of the primary strategy, with features and the trade's net R |
| 2 | `ml.meta_label` | RQ3 | Meta-labeling: logistic regression, XGBoost and a random forest, with purged walk-forward CV. Saves `meta_model.pkl` |
| 3 | `ml.optimize` | RQ2, RQ4 | Sensitivity sweeps, walk-forward TPE vs. random search, final search and White's Reality Check |
| 4 | `ml.evaluate` | RQ5 | The lockbox: base, optimized and ML-filtered strategies plus SPY, with bootstrap CIs. **Run once, at the end** |

## Running

```bash
cd backend
pip install -r ml/requirements.txt

# everything, in the background (~1 hour; the first run also downloads intraday bars and floats)
nohup python -m ml.run_all > ml/results/run_all.out 2>&1 &
tail -f ml/results/run_all.log          # or watch the ML tab

# development steps only, keeping the lockbox unopened
nohup python -m ml.run_all --no-lockbox > ml/results/run_all.out 2>&1 &

# individual steps
python -m ml.dataset [--rebuild]
python -m ml.meta_label
python -m ml.optimize --trials 40 --final-trials 120
python -m ml.explore [family ...]        # strategy-variant ledger (see below)
python -m ml.evaluate
```

`ML_RESULTS_DIR=/some/dir` writes a run's results somewhere else. Start the
backend with the same variable to view them in the app.

## Settings

Everything is in `ml/config.py`: the DEV and LOCKBOX periods, the walk-forward
folds, costs (slippage of max(10 bps, 2¢) per fill), risk-based sizing (1% of
equity at risk per trade, at most 25% of cash), the base strategy (the midterm's
"tuned" configuration) and the high-recall primary strategy used for meta-labeling.

Scanner sessions are cached in `ml/cache/` per period and criteria. Delete
the folder after changing the universe or downloading new data.

## Methodology notes

- **No look-ahead.** Features come from the signal candle (the bar before a
  breakout fill), and the scanner universe is point-in-time, as in the app. Labels
  come from simulating each signal with the engine's own `Book`.
- **Purging.** Every trade is closed by the end of its day, so labels never span
  days. The walk-forward folds also drop a 1-day embargo before each test block.
- **Thresholds** for "take this signal" are quantiles of the *training* fold's
  predictions, so test folds are never used to tune them.
- **Selection** of model, take fraction and parameters uses DEV only. The
  lockbox is read only by `evaluate.py`. Re-running it after changing something
  because of what it showed turns the lockbox into development data.
- **Random-pick test.** The average signal loses, so trading less improves
  results by itself. `p vs random` compares the model's picks with random subsets
  of the same size.
- **Floats** are today's values (only current floats exist) and the session
  cache freezes the ones fetched on the first run. The backend refreshes floats
  weekly, so re-running an old app backtest can select slightly different stocks.
- **Lockbox caveat.** The base strategy was designed in the midterm on Aug–Oct
  2026, which overlaps the default lockbox. For a fully untouched lockbox,
  download older history (`python -m ml.download_history 2025-01-01 2025-10-31`)
  and point `LOCKBOX` at it.

## Exploration ledger (`explore.py`)

After the first dev run found no edge, further variants were tried on DEV
(fixes for tight stops and late-day signals, exit rules, other setups, narrower
universes, and market-regime filters). To keep this honest:

- every variant is kept in `results/explore.json` and shown in the ML tab's
  Exploration view, including the ones that failed;
- each is reported on DEV's two halves (Jan-Apr, May-Aug) separately;
- a promotion rule was fixed before running anything (mean R > 0 in both halves,
  >= 25 trades in each, full-DEV t > 1);
- White's Reality Check runs over the whole ledger.

The variants sent to the lockbox were frozen in `config.LOCKBOX_CANDIDATES`
before `evaluate.py` ran. The first run's results are kept in
`results/archive/run1_2026-12-02/`.

Changes after the first run: `min_risk_pct` (skip stops closer than this % below
entry) was added to the engine and the primary strategy uses 1%. The optimizer
also searches `min_risk_pct` and a signal time window. The meta-labeling
selection rule changed from the highest t-statistic to the highest mean R,
because with every variant losing, the t-statistic picked the noisiest one.
