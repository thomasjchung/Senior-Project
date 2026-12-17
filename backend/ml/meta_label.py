"""
RQ3 - Meta-labeling (Lopez de Prado): can a model tell which of the primary
strategy's signals are worth taking?

Walk-forward, purged cross-validation on the DEV period only:
  * days are split into CV_FOLDS + 1 consecutive blocks; fold k trains on all
    blocks before k (dropping EMBARGO_DAYS days at the boundary) and tests on block k
  * every trade closes the same day, so no label spans the train/test boundary
  * the probability cut-off for "take the trade" is set from the *training* fold's
    predictions (take the top q of signals), so the test fold is never peeked at

Reported: classification metrics, calibration, permutation feature importance,
and - what matters - the trading result of only taking approved signals, both
per signal and as a portfolio backtest (one position at a time).

The chosen model and take-fraction are refit on all DEV data and saved for
evaluate.py to apply to the lockbox.

    python -m ml.meta_label
"""
import pickle
import time

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from ml import config, dataset
from ml.common import (days_between, equity_points, gated_sessions, log, selection_test, setup_logging,
                       strategy_from, summarize, write_result)
from ml.features import FEATURE_DESCRIPTIONS, FEATURES
from backtest.universe import prepare_sessions, simulate

TAKE_FRACTIONS = [1.0, 0.8, 0.6, 0.5, 0.4, 0.3, 0.2]
MIN_TRADES = 30
MODEL_PATH = config.RESULTS_DIR / "meta_model.pkl"

MODELS = {
    "logistic_regression": make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
        LogisticRegression(C=0.1, max_iter=5000),
    ),
    "xgboost": XGBClassifier(
        n_estimators=300, max_depth=3, learning_rate=0.03, subsample=0.8, colsample_bytree=0.7,
        min_child_weight=10, reg_lambda=5.0, eval_metric="logloss", n_jobs=4, random_state=0,
    ),
    "random_forest": make_pipeline(
        SimpleImputer(strategy="median"),
        RandomForestClassifier(n_estimators=400, min_samples_leaf=25, max_features=0.3, n_jobs=-1, random_state=0),
    ),
}


def make_folds(days: list[str], k: int, embargo: int) -> list[tuple[list[str], list[str]]]:
    """Expanding-window walk-forward folds over consecutive blocks of trading days."""
    blocks = np.array_split(np.array(days), k + 1)
    folds = []
    for i in range(1, k + 1):
        train = list(np.concatenate(blocks[:i]))
        if embargo:
            train = train[:-embargo]
        folds.append((train, list(blocks[i])))
    return folds


def r_stats(r: np.ndarray) -> dict:
    n = len(r)
    if n == 0:
        return {"trades": 0, "win_rate": None, "mean_r": None, "sum_r": 0.0, "t_stat": None}
    sd = r.std(ddof=1) if n > 1 else 0
    return {
        "trades": int(n),
        "win_rate": round(float((r > 0).mean() * 100), 1),
        "mean_r": round(float(r.mean()), 3),
        "sum_r": round(float(r.sum()), 1),
        "t_stat": round(float(r.mean() / sd * np.sqrt(n)), 2) if sd > 0 else None,
    }


def classification(y: np.ndarray, p: np.ndarray) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    both = len(np.unique(y)) == 2
    return {
        "n": int(len(y)),
        "positive_rate": round(float(y.mean()), 4),
        "auc": round(float(roc_auc_score(y, p)), 4) if both else None,
        "log_loss": round(float(log_loss(y, p, labels=[0, 1])), 4),
        # Log loss of always predicting the base rate, for comparison
        "log_loss_base_rate": round(float(log_loss(y, np.full_like(p, y.mean()), labels=[0, 1])), 4) if both else None,
        "brier": round(float(brier_score_loss(y, p)), 4),
    }


def calibration(p: np.ndarray, y: np.ndarray, r: np.ndarray, bins: int = 10) -> list[dict]:
    """Signals sorted into deciles of predicted probability: does a higher score mean better trades?"""
    order = pd.qcut(pd.Series(p).rank(method="first"), bins, labels=False)
    out = []
    for b in range(bins):
        m = (order == b).to_numpy()
        out.append({"decile": b + 1, "n": int(m.sum()), "mean_p": round(float(p[m].mean()), 4),
                    "win_rate": round(float(y[m].mean()), 4), "mean_r": round(float(r[m].mean()), 3)})
    return out


def fit(model, X: pd.DataFrame, y: np.ndarray):
    m = clone(model)
    m.fit(X, y)
    return m


def main():
    setup_logging("meta_label")
    t0 = time.time()
    dev = dataset.load("dev")
    if len(dev) < 200:
        raise SystemExit(f"only {len(dev)} signals in DEV; widen the period or loosen PRIMARY_STRATEGY")
    X, y, r = dev[FEATURES], dev["label"].to_numpy(), dev["r"].to_numpy()

    days = days_between(*config.DEV)
    folds = make_folds(days, config.CV_FOLDS, config.EMBARGO_DAYS)
    oof_days = sorted(d for _, test in folds for d in test)
    oof_start, oof_end = oof_days[0], oof_days[-1]
    log.info("%d signals; %d walk-forward folds; out-of-fold period %s..%s", len(dev), len(folds), oof_start, oof_end)

    # Portfolio backtests reuse one set of prepared sessions
    primary = strategy_from(config.PRIMARY_STRATEGY)
    gated = [g for g in gated_sessions(config.PRIMARY_STRATEGY, *config.DEV) if oof_start <= g["day"] <= oof_end]
    sessions = prepare_sessions(primary, gated)
    baseline = simulate(primary, sessions, oof_start, oof_end, config.INITIAL_CAPITAL)
    base_strat = strategy_from(config.BASE_STRATEGY)
    base_gated = [g for g in gated_sessions(config.BASE_STRATEGY, *config.DEV) if oof_start <= g["day"] <= oof_end]
    base_result = simulate(base_strat, prepare_sessions(base_strat, base_gated), oof_start, oof_end, config.INITIAL_CAPITAL)

    key_of = {(s, int(t)): i for i, (s, t) in enumerate(zip(dev["symbol"], dev["ts"]))}
    results = {}
    for name, model in MODELS.items():
        log.info("model %s", name)
        oof_p = np.full(len(dev), np.nan)
        thresholds = {q: np.full(len(dev), np.nan) for q in TAKE_FRACTIONS}
        fold_rows, importances = [], []
        for k, (train_days, test_days) in enumerate(folds, 1):
            tr = dev["day"].isin(train_days).to_numpy()
            te = dev["day"].isin(test_days).to_numpy()
            if tr.sum() < 50 or te.sum() == 0 or len(np.unique(y[tr])) < 2:
                log.info("  fold %d skipped (%d train, %d test)", k, tr.sum(), te.sum())
                continue
            m = fit(model, X[tr], y[tr])
            p_tr, p_te = m.predict_proba(X[tr])[:, 1], m.predict_proba(X[te])[:, 1]
            oof_p[te] = p_te
            for q in TAKE_FRACTIONS:
                thresholds[q][te] = np.quantile(p_tr, 1 - q) if q < 1 else -np.inf
            row = {"fold": k, "train_from": train_days[0], "train_to": train_days[-1],
                   "test_from": test_days[0], "test_to": test_days[-1], "train_n": int(tr.sum()),
                   **classification(y[te], p_te)}
            fold_rows.append(row)
            log.info("  fold %d: train %d, test %d, AUC %s", k, tr.sum(), te.sum(), row["auc"])
            if len(np.unique(y[te])) == 2:
                pi = permutation_importance(m, X[te], y[te], scoring="roc_auc", n_repeats=5, random_state=k, n_jobs=1)
                importances.append(pi.importances_mean)

        have = ~np.isnan(oof_p)
        take_rows, curves = [], {}
        for q in TAKE_FRACTIONS:
            take = have & (oof_p >= thresholds[q])
            per_signal = r_stats(r[take])

            def allow(session, row, q=q):
                i = key_of.get((session["symbol"], int(row["ts"])))
                return i is not None and have[i] and oof_p[i] >= thresholds[q][i]

            port = simulate(primary, sessions, oof_start, oof_end, config.INITIAL_CAPITAL, entry_filter=allow)
            take_rows.append({"take_fraction": q, "signals": per_signal, "portfolio": summarize(port),
                              "vs_random": selection_test(r[have], take[have]) if q < 1 else None})
            curves[str(q)] = equity_points(port)

        imp = np.mean(importances, axis=0) if importances else np.zeros(len(FEATURES))
        results[name] = {
            "folds": fold_rows,
            "oof": classification(y[have], oof_p[have]),
            "take_fractions": take_rows,
            "calibration": calibration(oof_p[have], y[have], r[have]),
            "importance": sorted(
                ({"feature": f, "auc_drop": round(float(v), 4), "description": FEATURE_DESCRIPTIONS[f]}
                 for f, v in zip(FEATURES, imp)), key=lambda d: -d["auc_drop"]),
            "equity_curves": curves,
        }

    # Choose the model and take-fraction on DEV out-of-fold results only: highest
    # mean R per approved signal among filtered variants with enough trades. (The
    # first version maximized the t-statistic, which, when every variant loses,
    # favours the noisiest variant rather than the best one.)
    candidates = [
        (row["signals"]["mean_r"], name, row["take_fraction"])
        for name, res in results.items() for row in res["take_fractions"]
        if row["take_fraction"] < 1 and row["signals"]["trades"] >= MIN_TRADES and row["signals"]["mean_r"] is not None
    ]
    if not candidates:
        raise SystemExit("no filtered variant had enough trades")
    _, best_name, best_q = max(candidates)
    log.info("selected %s, taking the top %.0f%% of signals", best_name, best_q * 100)

    final = fit(MODELS[best_name], X, y)
    p_all = final.predict_proba(X)[:, 1]
    threshold = float(np.quantile(p_all, 1 - best_q))
    with open(MODEL_PATH, "wb") as f:
        pickle.dump({"model": final, "name": best_name, "features": FEATURES, "take_fraction": best_q,
                     "threshold": threshold, "trained_on": config.DEV}, f)

    coefs = None
    if best_name == "logistic_regression":
        lr = final[-1]
        names = list(final[0].get_feature_names_out(FEATURES)) if hasattr(final[0], "get_feature_names_out") else FEATURES
        coefs = sorted(({"feature": n, "coef": round(float(c), 4)} for n, c in zip(names, lr.coef_[0])),
                       key=lambda d: -abs(d["coef"]))[:20]

    write_result("meta_label", {
        "approach": {
            "primary_strategy": config.PRIMARY_STRATEGY["name"],
            "label": "1 if the trade made money after costs (r > 0)",
            "cv": f"{len(folds)} expanding walk-forward folds over DEV, {config.EMBARGO_DAYS}-day embargo",
            "threshold_rule": "take the top q of signals, cut-off from the training fold's predictions",
            "selection_rule": f"highest out-of-fold mean R per approved signal, at least {MIN_TRADES} trades",
        },
        "dev_period": config.DEV,
        "oof_period": [oof_start, oof_end],
        "features": [{"name": f, "description": FEATURE_DESCRIPTIONS[f]} for f in FEATURES],
        "baseline_oof": {
            "primary_unfiltered": summarize(baseline),
            "base_strategy": summarize(base_result),
            "equity_primary": equity_points(baseline),
            "equity_base": equity_points(base_result),
        },
        "models": results,
        "selected": {"model": best_name, "take_fraction": best_q, "threshold": threshold, "coefficients": coefs},
        "runtime_s": round(time.time() - t0),
    })


if __name__ == "__main__":
    main()
