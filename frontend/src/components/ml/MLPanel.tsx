import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getMlResults } from "../../api/ml";
import type {
  EvaluatedStrategy, EvaluationResult, ExploreResult, ExploreVariant, MetaLabelResult, MlResults, OptimizeResult, RunStatus, TradeStats,
} from "../../types/ml";
import { EquityChart, SweepChart, type Series } from "./charts";
import { Bars, Card, Cards, Note, Section, Table, type Column } from "./ui";
import { num, pct, tone } from "./format";

type View = "overview" | "meta" | "optimize" | "explore" | "lockbox";
const VIEWS: { key: View; label: string }[] = [
  { key: "overview", label: "Overview" },
  { key: "meta", label: "Meta-labeling (RQ3)" },
  { key: "optimize", label: "Optimization (RQ2, RQ4)" },
  { key: "explore", label: "Exploration" },
  { key: "lockbox", label: "Lockbox (RQ5)" },
];

const MODEL_NAMES: Record<string, string> = {
  logistic_regression: "Logistic regression",
  xgboost: "XGBoost",
  random_forest: "Random forest",
};

export default function MLPanel() {
  const [view, setView] = useState<View>("overview");
  const { data, error, isLoading } = useQuery({
    queryKey: ["ml-results"],
    queryFn: getMlResults,
    // Follow a run in progress
    refetchInterval: (q) => (q.state.data?.status?.running ? 10_000 : false),
  });

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", overflow: "hidden" }}>
      <div style={{ display: "flex", gap: "4px", padding: "8px 16px", borderBottom: "1px solid var(--color-border)" }}>
        {VIEWS.map((v) => (
          <button
            key={v.key}
            onClick={() => setView(v.key)}
            style={{
              background: view === v.key ? "var(--color-surface2)" : "transparent",
              color: view === v.key ? "var(--color-text)" : "var(--color-muted)",
              padding: "4px 12px",
            }}
          >
            {v.label}
          </button>
        ))}
      </div>
      <div style={{ flex: 1, overflowY: "auto", padding: "18px 20px" }}>
        {isLoading && <Note>Loading results…</Note>}
        {error && <Note>Couldn't load ML results: {String((error as Error).message)}</Note>}
        {data && view === "overview" && <Overview data={data} />}
        {data && view === "meta" && (data.meta_label ? <MetaView meta={data.meta_label} data={data} /> : <Missing step="meta_label" />)}
        {data && view === "optimize" && (data.optimize ? <OptimizeView opt={data.optimize} /> : <Missing step="optimize" />)}
        {data && view === "explore" && (data.explore ? <ExploreView ex={data.explore} /> : <Missing step="explore" />)}
        {data && view === "lockbox" && (data.evaluation ? <LockboxView ev={data.evaluation} /> : <Missing step="evaluate" />)}
      </div>
    </div>
  );
}

function Missing({ step }: { step: string }) {
  return (
    <Note>
      No results yet for <b>{step}</b>. Run the pipeline from <code>backend/</code> (see the Overview tab), or just this step with{" "}
      <code>python -m ml.{step}</code>.
    </Note>
  );
}

// ------------------------------------------------------------------ overview

function Overview({ data }: { data: MlResults }) {
  return (
    <>
      <Section title="Status">
        <StatusBlock status={data.status} log={data.log_tail} />
      </Section>

      <Section
        title="Approach"
        subtitle="The machine-learning work runs offline, outside the app, and only reports results here. Every step uses the backtest engine itself, with transaction costs and risk-based position sizing."
      >
        <ol style={{ fontSize: "13px", lineHeight: 1.7, margin: 0, paddingLeft: "18px", maxWidth: "860px" }}>
          <li>
            <b>Data.</b> The development period (DEV) is used for every choice. The most recent months are a <b>lockbox</b>, examined once at the end.
            The scanner universe is point-in-time, as in the app.
          </li>
          <li>
            <b>Meta-labeling (RQ3).</b> A high-recall version of the momentum pullback strategy generates signals. Each one becomes a row of candlestick,
            indicator, volume and scanner features, labelled by whether the trade made money after costs. Logistic regression, XGBoost and a random forest are trained with
            walk-forward cross-validation and learn which signals to take. They are judged by the trading result of the signals they approve, not just accuracy.
          </li>
          <li>
            <b>Parameter optimization (RQ2, RQ4).</b> One-at-a-time sensitivity sweeps of each threshold. Then Bayesian (TPE) and random search, re-run walk-forward
            (optimize on past months, trade the next). White's Reality Check asks whether the best of all variants tried beats chance.
          </li>
          <li>
            <b>Lockbox (RQ5).</b> The base, optimized and ML-filtered strategies, and SPY, on data none of them were developed on, with bootstrap confidence intervals.
          </li>
        </ol>
      </Section>

      {data.dataset && (
        <Section title="Development dataset">
          <Cards>
            <Card label="DEV period" value={`${data.dataset.periods.dev[0]} → ${data.dataset.periods.dev[1]}`} />
            <Card label="Lockbox period" value={`${data.dataset.periods.lockbox[0]} → ${data.dataset.periods.lockbox[1]}`} />
            <Card label="Signals" value={String(data.dataset.dev.signals)} hint={`${data.dataset.dev.symbols ?? "–"} stocks, ${data.dataset.dev.stock_days ?? "–"} stock-days`} />
            <Card label="Profitable after costs" value={pct((data.dataset.dev.positive_rate ?? 0) * 100, 1, false)} />
            <Card label="Mean R per signal" value={num(data.dataset.dev.mean_r, 3, true)} color={tone(data.dataset.dev.mean_r)} />
          </Cards>
        </Section>
      )}

      {data.evaluation && (
        <Section title="Headline: lockbox results" subtitle="Details are in the Lockbox tab.">
          <StrategyTable rows={Object.values(data.evaluation.strategies)} compact />
        </Section>
      )}

      <Section title="Running the pipeline">
        <pre style={{ fontSize: "12px", background: "var(--color-surface)", border: "1px solid var(--color-border)", borderRadius: "6px", padding: "10px 12px", margin: 0, overflowX: "auto" }}>
{`cd backend
pip install -r ml/requirements.txt          # once
nohup python -m ml.run_all > ml/results/run_all.out 2>&1 &   # ~1 hour

# or step by step
python -m ml.dataset
python -m ml.meta_label
python -m ml.optimize --trials 40 --final-trials 120
python -m ml.evaluate        # opens the lockbox: run once, at the end`}
        </pre>
      </Section>
    </>
  );
}

function StatusBlock({ status, log }: { status: RunStatus | null; log: string[] }) {
  if (!status) return <Note>The pipeline hasn't been run yet.</Note>;
  const color = { pending: "var(--color-muted)", running: "var(--color-accent)", done: "var(--color-green)", failed: "var(--color-red)" };
  return (
    <>
      <Cards>
        <Card
          label="State"
          value={status.running ? "Running" : status.stale ? "Stopped unexpectedly" : status.steps.some((s) => s.state === "failed") ? "Failed" : "Finished"}
          color={status.running ? "var(--color-accent)" : status.stale ? "var(--color-red)" : undefined}
          hint={`started ${new Date(status.started_at).toLocaleString()}`}
        />
        {status.steps.map((s) => (
          <Card
            key={s.name}
            label={s.name}
            value={s.state}
            color={color[s.state]}
            hint={s.error ?? (s.seconds != null ? `${Math.round(s.seconds / 60)} min` : undefined)}
          />
        ))}
      </Cards>
      {status.running && log.length > 0 && (
        <pre style={{ fontSize: "11px", color: "var(--color-muted)", background: "var(--color-surface)", border: "1px solid var(--color-border)", borderRadius: "6px", padding: "8px 10px", margin: 0, overflowX: "auto" }}>
          {log.join("\n")}
        </pre>
      )}
    </>
  );
}

// ------------------------------------------------------------------ meta-labeling

const statCols = <T,>(get: (r: T) => TradeStats | null | undefined, prefix = ""): Column<T>[] => [
  { label: `${prefix}Trades`, render: (r) => get(r)?.trades ?? "–" },
  { label: `${prefix}Win %`, render: (r) => num(get(r)?.win_rate, 1) },
  { label: `${prefix}Mean R`, render: (r) => <span style={{ color: tone(get(r)?.mean_r) }}>{num(get(r)?.mean_r, 3, true)}</span> },
  { label: `${prefix}t`, title: "t-statistic of the mean R", render: (r) => num(get(r)?.t_stat, 2) },
];

function MetaView({ meta, data }: { meta: MetaLabelResult; data: MlResults }) {
  const [model, setModel] = useState(meta.selected.model);
  const m = meta.models[model];
  const q = meta.selected.take_fraction;

  const equity: Series[] = useMemo(() => [
    { label: "Base strategy", points: meta.baseline_oof.equity_base, color: "#94a3b8" },
    { label: "Primary, all signals", points: meta.baseline_oof.equity_primary, color: "#f59e0b" },
    { label: `Primary + ${MODEL_NAMES[model] ?? model}, top ${Math.round(q * 100)}%`, points: m.equity_curves[String(q)] ?? [], color: "#3b82f6" },
  ], [meta, m, model, q]);

  return (
    <>
      <Section
        title="Setup"
        subtitle={<>
          Primary strategy: <b>{meta.approach.primary_strategy}</b>. Label: {meta.approach.label}. Cross-validation: {meta.approach.cv}. Threshold: {meta.approach.threshold_rule}.
          Model choice: {meta.approach.selection_rule}. Out-of-fold period {meta.oof_period[0]} → {meta.oof_period[1]}.
        </>}
      >
        {data.dataset && (
          <Cards>
            <Card label="DEV signals" value={String(data.dataset.dev.signals)} />
            <Card label="Base rate (profitable)" value={pct((data.dataset.dev.positive_rate ?? 0) * 100, 1, false)} />
            <Card label="Selected" value={`${MODEL_NAMES[meta.selected.model] ?? meta.selected.model}`} hint={`takes the top ${Math.round(q * 100)}% of signals`} />
          </Cards>
        )}
      </Section>

      <Section title="Model comparison (out-of-fold)" subtitle="AUC 0.5 is chance. Log loss should be below the log loss of always predicting the base rate.">
        <Table
          rows={Object.entries(meta.models)}
          highlight={([name]) => name === meta.selected.model}
          columns={[
            { label: "Model", align: "left", render: ([name]) => MODEL_NAMES[name] ?? name },
            { label: "AUC", render: ([, r]) => num(r.oof.auc, 3) },
            { label: "Log loss", render: ([, r]) => num(r.oof.log_loss, 4) },
            { label: "Base-rate log loss", render: ([, r]) => num(r.oof.log_loss_base_rate, 4) },
            { label: "Brier", render: ([, r]) => num(r.oof.brier, 4) },
            { label: "Folds AUC", render: ([, r]) => r.folds.map((f) => num(f.auc, 2)).join(" / ") },
          ]}
        />
      </Section>

      <div style={{ marginBottom: "12px", display: "flex", alignItems: "center", gap: "8px", fontSize: "12px" }}>
        <span style={{ color: "var(--color-muted)" }}>Model details:</span>
        <select value={model} onChange={(e) => setModel(e.target.value)}>
          {Object.keys(meta.models).map((k) => <option key={k} value={k}>{MODEL_NAMES[k] ?? k}</option>)}
        </select>
      </div>

      <Section
        title="Trading only the approved signals"
        subtitle="Each row takes the top q of signals by predicted probability; the cut-off comes from the training fold. 'Signal' columns treat every approved signal as its own trade. 'Portfolio' columns are a real backtest, one position at a time. Because the average signal loses, trading less helps by itself. 'p vs random' checks whether the model picks better signals than a random subset of the same size."
      >
        <Table
          rows={m.take_fractions}
          highlight={(r) => model === meta.selected.model && r.take_fraction === q}
          columns={[
            { label: "Take", align: "left", render: (r) => (r.take_fraction === 1 ? "all (no filter)" : `top ${Math.round(r.take_fraction * 100)}%`) },
            ...statCols((r: (typeof m.take_fractions)[number]) => r.signals, "Signal "),
            {
              label: "p vs random",
              title: "Share of random picks of the same number of signals with a mean R at least as good (lower = the model picks better than chance)",
              render: (r) => num(r.vs_random?.p_value, 3),
            },
            { label: "Port. trades", render: (r) => r.portfolio.trades },
            { label: "Return", render: (r) => <span style={{ color: tone(r.portfolio.return_pct) }}>{pct(r.portfolio.return_pct)}</span> },
            { label: "PF", title: "profit factor", render: (r) => num(r.portfolio.profit_factor, 2) },
            { label: "Max DD", render: (r) => pct(r.portfolio.max_drawdown_pct) },
          ]}
        />
        <div style={{ height: 12 }} />
        <EquityChart series={equity} />
      </Section>

      <Section title="Does a higher score mean a better trade?" subtitle="Out-of-fold signals sorted into deciles by predicted probability. A useful model shows mean R rising from left to right.">
        <div style={{ display: "flex", gap: "12px", flexWrap: "wrap" }}>
          <SweepChart title="Mean R by score decile" width={340} height={150}
            points={m.calibration.map((b) => ({ x: `D${b.decile}`, y: b.mean_r, note: `${b.n} signals` }))} />
          <SweepChart title="Win rate by decile (vs. predicted)" width={340} height={150}
            points={m.calibration.map((b) => ({ x: `D${b.decile}`, y: b.win_rate, note: `predicted ${num(b.mean_p, 2)}` }))} />
        </div>
      </Section>

      <Section title="Feature importance" subtitle="Drop in out-of-fold AUC when a feature is shuffled (permutation importance, averaged over folds). Values near zero mean the feature doesn't help.">
        <Bars items={m.importance.slice(0, 15).map((f) => ({ label: f.feature, value: f.auc_drop, title: f.description }))} format={(v) => num(v, 4)} />
      </Section>

      {meta.selected.coefficients && model === "logistic_regression" && (
        <Section title="Logistic regression coefficients (final model)" subtitle="On standardized features. Positive values raise the predicted chance of a profitable trade.">
          <Bars items={meta.selected.coefficients.map((c) => ({ label: c.feature, value: c.coef }))} />
        </Section>
      )}
    </>
  );
}

// ------------------------------------------------------------------ optimization

function OptimizeView({ opt }: { opt: OptimizeResult }) {
  const rc = opt.final.reality_check;
  const wf = opt.walk_forward;
  type WfRow = (typeof wf.folds)[number];
  const equity: Series[] = useMemo(() => [
    { label: "Midterm parameters", points: opt.final.base_equity, color: "#94a3b8" },
    { label: "Best of the final search (in-sample)", points: opt.final.best_equity, color: "#3b82f6" },
  ], [opt]);

  const bestSoFar = opt.final.trials.map((t, i, all) => ({
    x: String(t.number),
    y: Math.max(...all.slice(0, i + 1).map((u) => u.score)),
  }));

  return (
    <>
      <Section title="Sensitivity to each threshold (RQ2)"
        subtitle={`Mean R per trade on DEV (${opt.dev_period[0]} → ${opt.dev_period[1]}) as one parameter changes and the rest stay at their midterm values (orange). Hover a point for its value and trade count.`}>
        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
          {Object.entries(opt.sensitivity).map(([param, rows]) => (
            <SweepChart key={param} title={param}
              points={rows.map((r) => ({ x: String(r.value), y: r.mean_r, base: r.is_base, note: `${r.trades} trades, PF ${num(r.profit_factor, 2)}` }))} />
          ))}
        </div>
      </Section>

      <Section title="Walk-forward optimization (RQ4)"
        subtitle={`${opt.approach.walk_forward}. Each search had ${opt.approach.trials_per_fold} trials. Objective: ${opt.approach.objective}. The test months were never seen by the search that chose their parameters.`}>
        <Table<WfRow>
          rows={wf.folds}
          columns={[
            { label: "Test month", align: "left", render: (f) => f.test[0].slice(0, 7) },
            { label: "Trained on", align: "left", render: (f) => `${f.train[0].slice(0, 7)} → ${f.train[1].slice(0, 7)}` },
            ...statCols<WfRow>((f) => f.base_test, "Base "),
            { label: "TPE train t", render: (f) => num(f.tpe.train_score, 2) },
            ...statCols<WfRow>((f) => f.tpe.test, "TPE "),
            ...statCols<WfRow>((f) => f.random.test, "Random "),
          ]}
        />
        <div style={{ height: 12 }} />
        <Table
          rows={(["base", "tpe", "random"] as const).map((k) => ({ k, ...wf.out_of_sample[k] }))}
          columns={[
            { label: "All test months", align: "left", render: (r) => ({ base: "Midterm parameters", tpe: "TPE-optimized", random: "Random-search-optimized" }[r.k]) },
            ...statCols((r: TradeStats) => r),
            { label: "PF", render: (r) => num(r.profit_factor, 2) },
            { label: "Daily R, 95% CI", render: (r) => `${num(r.daily_r?.ci_low, 3)} … ${num(r.daily_r?.ci_high, 3)}` },
            { label: "p (mean ≤ 0)", render: (r) => num(r.daily_r?.p_value, 3) },
          ]}
        />
      </Section>

      <Section title="Final search on all of DEV and data snooping"
        subtitle={`${opt.approach.final_trials} TPE trials on all of DEV. Its best parameters go to the lockbox. White's Reality Check tests whether the best of all ${rc.models} variants beats not trading once the number of variants is accounted for. The naive p-value tests the best variant as if it were the only one.`}>
        <Cards>
          <Card label="Midterm parameters, DEV" value={`${num(opt.base_dev.mean_r, 3, true)} R`} hint={`${opt.base_dev.trades} trades, PF ${num(opt.base_dev.profit_factor, 2)}`} color={tone(opt.base_dev.mean_r)} />
          <Card label="Best found, DEV (in-sample)" value={`${num(opt.final.best_dev.mean_r, 3, true)} R`} hint={`${opt.final.best_dev.trades} trades, PF ${num(opt.final.best_dev.profit_factor, 2)}`} color={tone(opt.final.best_dev.mean_r)} />
          <Card label="Naive p-value of the best" value={num(rc.p_value_naive_best, 3)} />
          <Card label="Reality Check p-value" value={num(rc.p_value_reality_check, 3)} color={rc.p_value_reality_check < 0.05 ? "var(--color-green)" : "var(--color-red)"}
            hint={rc.p_value_reality_check < 0.05 ? "edge survives the multiple-testing correction" : "consistent with luck"} />
        </Cards>
        <EquityChart series={equity} height={220} />
        <div style={{ display: "flex", gap: "24px", flexWrap: "wrap", marginTop: "14px", alignItems: "flex-start" }}>
          <div style={{ width: "380px" }}>
            <div style={{ fontSize: "12px", color: "var(--color-muted)", marginBottom: "6px" }}>Parameter importance (fANOVA over the trials)</div>
            <Bars items={Object.entries(opt.final.param_importance).map(([k, v]) => ({ label: k, value: v }))} />
          </div>
          <SweepChart title="Best score so far, by trial" width={320} height={150} points={bestSoFar} />
          <div style={{ minWidth: "280px" }}>
            <Table
              rows={Object.keys(opt.space)}
              columns={[
                { label: "Parameter", align: "left", render: (k) => k },
                { label: "Midterm", render: (k) => String(opt.space[k].base) },
                { label: "Optimized", render: (k) => { const v = opt.final.best_params[k]; return typeof v === "number" && !Number.isInteger(v) ? num(v, 2) : String(v); } },
              ]}
            />
          </div>
        </div>
      </Section>
    </>
  );
}

// ------------------------------------------------------------------ exploration

const FAMILY_NAMES: Record<string, string> = {
  fixes: "Fixes from the first run",
  exits: "Exit rules",
  setups: "Other setups",
  universe: "Narrower universes",
  regime: "Market-regime filters",
  orb_neighbourhood: "Robustness: opening range breakout",
};

function ExploreView({ ex }: { ex: ExploreResult }) {
  const rc = ex.reality_check;
  const [h1, h2] = [ex.approach.halves.h1, ex.approach.halves.h2];
  const families = [...new Set(ex.variants.map((v) => v.family))];
  const half = (label: string, get: (v: ExploreVariant) => TradeStats): Column<ExploreVariant>[] => [
    { label: `${label} trades`, render: (v) => String(get(v).trades) },
    { label: `${label} mean R`, render: (v) => <span style={{ color: tone(get(v).mean_r) }}>{num(get(v).mean_r, 3, true)}</span> },
  ];
  const columns: Column<ExploreVariant>[] = [
    { label: "Variant", align: "left", render: (v) => v.name },
    ...half("H1", (v) => v.h1),
    ...half("H2", (v) => v.h2),
    { label: "Full t", render: (v) => num(v.full.t_stat, 2) },
    { label: "Return", render: (v) => <span style={{ color: tone(v.full.return_pct) }}>{pct(v.full.return_pct)}</span> },
    { label: "P&L w/o top 3", title: "profit without the three best trades", render: (v) => <span style={{ color: tone(v.full.pnl_ex_top3) }}>{num(v.full.pnl_ex_top3, 0, true)}</span> },
  ];

  return (
    <>
      <Section title="Every variant tried after the first run"
        subtitle={`All on DEV only, with costs and risk sizing. H1 = ${h1[0]} → ${h1[1]}, H2 = ${h2[0]} → ${h2[1]}. Promotion rule, fixed before running: ${ex.approach.promotion_rule}. Nothing is dropped from this list, so the Reality Check below counts every variant.`}>
        <Cards>
          <Card label="Variants tried" value={String(rc.models)} />
          <Card label="Passed the promotion rule" value={String(ex.promoted.length)} />
          <Card label="Naive p-value of the best" value={num(rc.p_value_naive_best, 3)} hint={rc.best_name} />
          <Card label="Reality Check p-value" value={num(rc.p_value_reality_check, 3)} color={rc.p_value_reality_check < 0.05 ? "var(--color-green)" : "var(--color-red)"}
            hint={rc.p_value_reality_check < 0.05 ? "edge survives the multiple-testing correction" : "consistent with luck"} />
        </Cards>
        <Note>Almost every variant loses in H1 and makes money in H2, which had more gappers per day. Filters that only trade after busy stretches of gappers (no hindsight) help across setups, but the remaining edges are small and partly rely on a few very large winners.</Note>
      </Section>
      {families.map((f) => (
        <Section key={f} title={FAMILY_NAMES[f] ?? f}>
          <Table rows={ex.variants.filter((v) => v.family === f)} columns={columns} highlight={(v) => v.promoted} />
        </Section>
      ))}
    </>
  );
}

// ------------------------------------------------------------------ lockbox

function StrategyTable({ rows, compact }: { rows: EvaluatedStrategy[]; compact?: boolean }) {
  const cols: Column<EvaluatedStrategy>[] = [
    { label: "Strategy", align: "left", render: (r) => <span title={r.note}>{r.label}</span> },
    ...statCols((r: EvaluatedStrategy) => r),
    { label: "PF", title: "profit factor", render: (r) => num(r.profit_factor, 2) },
    { label: "Return", render: (r) => <span style={{ color: tone(r.return_pct) }}>{pct(r.return_pct)}</span> },
  ];
  if (!compact) {
    cols.push(
      { label: "Max DD", render: (r) => pct(r.max_drawdown_pct) },
      { label: "Daily R, 95% CI", render: (r) => `${num(r.daily_r.ci_low, 3)} … ${num(r.daily_r.ci_high, 3)}` },
      { label: "p (mean ≤ 0)", render: (r) => num(r.daily_r.p_value, 3) },
      { label: "P&L w/o top 3", title: "profit without the three best trades", render: (r) => <span style={{ color: tone(r.pnl_ex_top3) }}>{num(r.pnl_ex_top3, 0, true)}</span> },
      { label: "Exposure", title: "average share of starting capital in the market during the 6.5-hour session", render: (r) => pct(r.exposure * 100, 1, false) },
    );
  }
  return <Table rows={rows} columns={cols} />;
}

function LockboxView({ ev }: { ev: EvaluationResult }) {
  const strategies = Object.entries(ev.strategies);
  const equity: Series[] = useMemo(
    () => Object.values(ev.strategies).map((s) => ({ label: s.label, points: s.equity })),
    [ev],
  );
  const dev = ev.dev_reference;
  const decay = [
    { label: "Base (midterm tuned)", dev: dev.base, lock: ev.strategies.base },
    { label: "Optimized: in-sample on DEV", dev: dev.optimized, lock: ev.strategies.optimized },
    { label: "Optimized: walk-forward on DEV", dev: dev.optimized_walk_forward, lock: ev.strategies.optimized },
    { label: "Primary, all signals", dev: dev.primary_oof, lock: ev.strategies.primary },
    { label: "Primary + ML filter", dev: dev.primary_ml_oof, lock: ev.strategies.primary_ml },
  ].filter((r) => r.lock);
  const ml = ev.ml;

  return (
    <>
      <Section title={`Lockbox ${ev.lockbox[0]} → ${ev.lockbox[1]} (${ev.trading_days} trading days)`}
        subtitle={`All strategies with slippage of max(${ev.costs.slippage_bps} bps, ${ev.costs.slippage_cents}¢) per fill and risk-based sizing (${ev.sizing.risk_per_trade_pct}% of equity at risk, at most ${ev.sizing.position_size_pct}% of cash per position). CIs and p-values come from a stationary block bootstrap of daily R.`}>
        <StrategyTable rows={strategies.map(([, s]) => s)} />
        {ev.spy && (
          <div style={{ fontSize: "12px", color: "var(--color-muted)", marginTop: "8px" }}>
            SPY buy-and-hold: <b style={{ color: tone(ev.spy.return_pct) }}>{pct(ev.spy.return_pct)}</b>. Scaled to each strategy's market exposure:{" "}
            {Object.entries(ev.spy.exposure_matched).map(([k, v]) => `${ev.strategies[k]?.label ?? k} ${pct(v, 2)}`).join(" · ")}
          </div>
        )}
        <div style={{ height: 12 }} />
        <EquityChart series={equity} />
      </Section>

      {ml.classification && (
        <Section title={`ML filter on the lockbox (${MODEL_NAMES[ml.model ?? ""] ?? ml.model})`}
          subtitle="Signals the model approved compared with those it rejected, each treated as its own trade. The last card asks whether a random subset of the same size would have done as well.">
          <Cards>
            <Card label="AUC" value={num(ml.classification.auc, 3)} hint="0.5 = chance" />
            <Card label="Approved signals" value={`${num(ml.approved_signals?.mean_r, 3, true)} R`} color={tone(ml.approved_signals?.mean_r)} hint={`${ml.approved_signals?.trades} signals, win ${num(ml.approved_signals?.win_rate, 1)}%`} />
            <Card label="Rejected signals" value={`${num(ml.rejected_signals?.mean_r, 3, true)} R`} color={tone(ml.rejected_signals?.mean_r)} hint={`${ml.rejected_signals?.trades} signals, win ${num(ml.rejected_signals?.win_rate, 1)}%`} />
            <Card label="Better than a random pick?" value={`p = ${num(ml.vs_random?.p_value, 3)}`}
              color={ml.vs_random?.p_value != null && ml.vs_random.p_value < 0.05 ? "var(--color-green)" : undefined}
              hint={`random ${ml.vs_random?.chosen ?? "–"} signals average ${num(ml.vs_random?.mean_r_random, 3, true)} R`} />
          </Cards>
          {ml.calibration && ml.calibration.length > 0 && (
            <SweepChart title="Lockbox mean R by score decile" width={340} height={150}
              points={ml.calibration.map((b) => ({ x: `D${b.decile}`, y: b.mean_r, note: `${b.n} signals` }))} />
          )}
        </Section>
      )}

      <Section title="What survived: development vs. lockbox" subtitle="DEV figures are in-sample, or out-of-fold where noted. A large drop from DEV to the lockbox is the data-snooping effect the midterm found.">
        <Table
          rows={decay}
          columns={[
            { label: "Strategy", align: "left", render: (r) => r.label },
            ...statCols((r: (typeof decay)[number]) => (r.dev || null), "DEV "),
            ...statCols((r: (typeof decay)[number]) => r.lock, "Lockbox "),
          ]}
        />
      </Section>
    </>
  );
}
