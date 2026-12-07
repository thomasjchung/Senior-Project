"""Figures for the final report and poster, drawn only from backend/ml/results/*.json.

Run from the repository root:  python report/figures/make_figures.py
Writes PDFs into report/final_report/images/; with POSTER=1, larger-text versions into
report/poster/images/.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "backend" / "ml" / "results"
# POSTER=1 draws the same figures with larger, sans-serif text for the 48 x 36 in poster
IS_POSTER = os.environ.get("POSTER") == "1"
OUT = ROOT / "report" / ("poster" if IS_POSTER else "final_report") / "images"
OUT.mkdir(parents=True, exist_ok=True)
F = 1.5 if IS_POSTER else 1.0   # text scale
L = 1.4 if IS_POSTER else 1.0   # line and marker scale

# Categorical slots in fixed order; gray for benchmarks
BLUE, ORANGE, AQUA, YELLOW = "#2a78d6", "#eb6834", "#1baf7a", "#eda100"
GRAY, INK, MUTED, GRID = "#8a8a85", "#1f1f1d", "#5c5c58", "#e4e3df"

plt.rcParams.update({
    "font.family": "sans-serif" if IS_POSTER else "serif", "font.size": 10 * F, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "legend.frameon": False, "lines.linewidth": 2 * L, "pdf.fonttype": 42,
})

ev = json.loads((RES / "evaluation.json").read_text())
ml = json.loads((RES / "meta_label.json").read_text())
opt = json.loads((RES / "optimize.json").read_text())


def save(fig, name):
    path = OUT / f"{name}.pdf"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    print("wrote", path)


def curve(key):
    s = ev["strategies"][key]
    days = [datetime.fromtimestamp(p["t"], tz=timezone.utc) for p in s["equity"]]
    ret = [(p["equity"] / 10_000 - 1) * 100 for p in s["equity"]]
    return days, ret


def end_label(ax, x, y, text, color, dy=0):
    ax.annotate(text, (x, y), xytext=(6, dy), textcoords="offset points", va="center",
                fontsize=9 * F, color=INK)
    ax.plot([x], [y], "o", color=color, markersize=5 * L, markeredgecolor="white", markeredgewidth=1.5)


# 1. Lockbox equity curves ----------------------------------------------------------------------
fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), sharey=False)
ax = axes[0]
for key, label, color in [("primary", "Primary, all signals", ORANGE),
                          ("primary_ml", "Primary + ML filter (top 20%)", BLUE)]:
    d, r = curve(key)
    ax.plot(d, r, color=color, label=label)
    end_label(ax, d[-1], r[-1], f"{r[-1]:+.1f}%", color)
ax.axhline(0, color=MUTED, linewidth=0.8)
ax.set_title("(a) Meta-labeling filter", fontsize=10 * F, loc="left", color=INK)
ax.set_ylabel("Return (%)")
ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=1, fontsize=8.5 * F)

ax = axes[1]
for key, label, color, dy in [("base_no_costs", "Base, no costs", AQUA, 0),
                              ("base", "Base, with costs", BLUE, 5),
                              ("optimized", "Optimized (TPE on DEV)", ORANGE, -6)]:
    d, r = curve(key)
    ax.plot(d, r, color=color, label=label)
    end_label(ax, d[-1], r[-1], f"{r[-1]:+.1f}%", color, dy)
spy = ev["spy"]["equity"]
sd = [datetime.strptime(p["day"], "%Y-%m-%d").replace(tzinfo=timezone.utc) for p in spy]
sr = [(p["equity"] / 10_000 - 1) * 100 for p in spy]
ax.plot(sd, sr, color=GRAY, linestyle="--", linewidth=1.5 * L, label="SPY buy and hold")
end_label(ax, sd[-1], sr[-1], f"{sr[-1]:+.1f}%", GRAY)
ax.axhline(0, color=MUTED, linewidth=0.8)
ax.set_title("(b) Base and optimized strategies", fontsize=10 * F, loc="left", color=INK)
ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2, fontsize=8.5 * F)
for ax in axes:
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.margins(x=0.12)
fig.tight_layout()
save(fig, "lockbox_equity")

# 2. Mean R by model-score decile: DEV out-of-fold vs lockbox ------------------------------------
dev_cal = ml["models"]["random_forest"]["calibration"]
lb_cal = ev["ml"]["calibration"]
fig, ax = plt.subplots(figsize=(8.5, 3.6) if IS_POSTER else (6.4, 3.2))
w = 0.38
xs = range(1, 11)
ax.bar([x - w / 2 - 0.01 for x in xs], [c["mean_r"] for c in dev_cal], width=w, color=AQUA,
       label="DEV, out of fold (Feb 12 – Aug 31)")
ax.bar([x + w / 2 + 0.01 for x in xs], [c["mean_r"] for c in lb_cal], width=w, color=BLUE,
       label="Lockbox (Sep 1 – Nov 12)")
ax.axhline(0, color=MUTED, linewidth=0.8)
ax.set_xticks(list(xs))
ax.set_xlabel("Score decile (1 = lowest predicted chance of profit)" if IS_POSTER
              else "Random-forest score decile (1 = lowest predicted chance of profit)")
ax.set_ylabel("Mean R per signal")
ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=8.5 * F)
fig.tight_layout()
save(fig, "ml_deciles")

# 3. Sensitivity sweeps (small multiples) ---------------------------------------------------------
sens = opt["sensitivity"]
NL = "\n" if IS_POSTER else " "
panels = [("end_time", f"Last signal{NL}time (ET)", lambda v: f"{int(v)//100}:{int(v)%100:02d}"),
          ("min_risk_pct", f"Minimum stop{NL}distance (%)", lambda v: f"{v:g}"),
          ("max_retrace_pct", f"Maximum{NL}retracement (%)", lambda v: f"{v:g}"),
          ("reward_risk", f"Reward : risk{NL}target", lambda v: f"{v:g}")]
fig, axes = plt.subplots(1, 4, figsize=(10.5, 4.4) if IS_POSTER else (11, 2.8), sharey=True)
for ax, (key, title, fmt) in zip(axes, panels):
    rows = sens[key]
    xs = list(range(len(rows)))
    ax.plot(xs, [r["mean_r"] for r in rows], color=BLUE, marker="o", markersize=6 * L,
            markeredgecolor="white", markeredgewidth=1.2)
    for x, r in zip(xs, rows):
        if r["is_base"]:
            ax.plot([x], [r["mean_r"]], "o", color=ORANGE, markersize=8 * L, markeredgecolor="white",
                    markeredgewidth=1.5, zorder=5)
    ax.axhline(0, color=MUTED, linewidth=0.8)
    ax.set_xticks(xs)
    ax.set_xticklabels([fmt(r["value"]) for r in rows], fontsize=8 * F, rotation=45)
    ax.set_title(title, fontsize=9.5 * F, color=INK)
axes[0].set_ylabel("Mean R (DEV)" if IS_POSTER else "Mean R per trade (DEV)")
axes[0].plot([], [], "o", color=ORANGE, label="midterm value")
axes[0].legend(loc="lower left", fontsize=8 * F)
fig.tight_layout()
save(fig, "sensitivity")

# 4. Walk-forward test months -----------------------------------------------------------------------
folds = opt["walk_forward"]["folds"]
fig, ax = plt.subplots(figsize=(6.4, 3.0))
w = 0.26
labels = [datetime.strptime(f["test"][0], "%Y-%m-%d").strftime("%b") for f in folds]
for i, (key, lab, color) in enumerate([("base", "Base (midterm)", GRAY), ("tpe", "TPE search", BLUE),
                                       ("random", "Random search", ORANGE)]):
    vals = [f["base_test"]["mean_r"] if key == "base" else f[key]["test"]["mean_r"] for f in folds]
    ax.bar([x + (i - 1) * (w + 0.02) for x in range(len(folds))], vals, width=w, color=color, label=lab)
ax.axhline(0, color=MUTED, linewidth=0.8)
ax.set_xticks(range(len(folds)))
ax.set_xticklabels(labels)
ax.set_xlabel("Test month (2026)" if IS_POSTER
              else "Test month (2026); each searched only on the months before it")
ax.set_ylabel("Mean R per trade")
ax.legend(fontsize=8.5 * F, ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.0))
fig.tight_layout()
save(fig, "walkforward")
