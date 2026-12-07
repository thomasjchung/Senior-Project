// Results written by the offline ML scripts in backend/ml (see backend/ml/README.md)
import type { EquityPoint } from "./backtest";

export interface TradeStats {
  trades: number;
  win_rate: number | null;
  mean_r: number | null;
  median_r?: number | null;
  sum_r: number;
  t_stat: number | null;
  profit_factor?: number | null;
  pnl?: number;
  pnl_ex_top3?: number;
}

export interface Summary extends TradeStats {
  return_pct: number;
  max_drawdown_pct: number;
  sharpe: number;
}

export interface BootstrapMean {
  mean: number | null;
  ci_low: number | null;
  ci_high: number | null;
  p_value: number | null;
}

export interface SelectionTest {
  chosen: number;
  mean_r_chosen: number | null;
  mean_r_random: number | null;
  p_value: number | null;
}

export interface Classification {
  n: number;
  positive_rate: number;
  auc: number | null;
  log_loss: number;
  log_loss_base_rate: number | null;
  brier: number;
}

export interface CalibrationBin {
  decile: number;
  n: number;
  mean_p: number;
  win_rate: number;
  mean_r: number;
}

export interface StepStatus {
  name: string;
  state: "pending" | "running" | "done" | "failed";
  started_at?: string;
  finished_at?: string;
  seconds?: number;
  error?: string;
}

export interface RunStatus {
  running: boolean;
  stale?: boolean;
  started_at: string;
  finished_at: string | null;
  steps: StepStatus[];
}

export interface DatasetDescription {
  signals: number;
  stock_days?: number;
  symbols?: number;
  days?: number;
  first_day?: string;
  last_day?: string;
  positive_rate?: number;
  mean_r?: number;
  exit_reasons?: Record<string, number>;
}

export interface DatasetResult {
  generated_at: string;
  periods: { dev: [string, string]; lockbox: [string, string] };
  dev: DatasetDescription;
}

export interface ModelResult {
  folds: (Classification & {
    fold: number; train_from: string; train_to: string; test_from: string; test_to: string; train_n: number;
  })[];
  oof: Classification;
  take_fractions: { take_fraction: number; signals: TradeStats; portfolio: Summary; vs_random: SelectionTest | null }[];
  calibration: CalibrationBin[];
  importance: { feature: string; auc_drop: number; description: string }[];
  equity_curves: Record<string, EquityPoint[]>;
}

export interface MetaLabelResult {
  generated_at: string;
  approach: Record<string, string>;
  dev_period: [string, string];
  oof_period: [string, string];
  features: { name: string; description: string }[];
  baseline_oof: {
    primary_unfiltered: Summary;
    base_strategy: Summary;
    equity_primary: EquityPoint[];
    equity_base: EquityPoint[];
  };
  models: Record<string, ModelResult>;
  selected: {
    model: string;
    take_fraction: number;
    threshold: number;
    coefficients: { feature: string; coef: number }[] | null;
  };
  runtime_s: number;
}

export interface SweepPoint {
  value: number | string;
  is_base: boolean;
  trades: number;
  mean_r: number | null;
  t_stat: number | null;
  profit_factor: number | null;
  return_pct: number;
}

export interface FoldSearch {
  best_params: Record<string, number | string>;
  train_score: number;
  train_trades: number;
  test: TradeStats;
}

export interface OptimizeResult {
  generated_at: string;
  approach: Record<string, string | number>;
  space: Record<string, { kind: string; low: number | string[]; high: number | null; base: number | string }>;
  dev_period: [string, string];
  base_dev: Summary;
  sensitivity: Record<string, SweepPoint[]>;
  walk_forward: {
    folds: { train: [string, string]; test: [string, string]; base_test: TradeStats; tpe: FoldSearch; random: FoldSearch }[];
    test_period: [string, string] | null;
    out_of_sample: Record<"tpe" | "random" | "base", TradeStats & { daily_r: BootstrapMean }>;
  };
  final: {
    best_params: Record<string, number | string>;
    best_score: number;
    best_dev: Summary;
    best_equity: EquityPoint[];
    base_equity: EquityPoint[];
    param_importance: Record<string, number>;
    reality_check: {
      models: number;
      days: number;
      best_mean_daily_r: number;
      p_value_reality_check: number;
      p_value_naive_best: number;
    };
    trials: { number: number; score: number; trades: number; mean_r: number | null }[];
  };
  runtime_s: number;
}

export interface EvaluatedStrategy extends Summary {
  label: string;
  note: string;
  daily_r: BootstrapMean;
  exposure: number;
  equity: EquityPoint[];
}

export interface EvaluationResult {
  generated_at: string;
  lockbox: [string, string];
  trading_days: number;
  costs: Record<string, number>;
  sizing: Record<string, number | string>;
  strategies: Record<string, EvaluatedStrategy>;
  ml: {
    model?: string;
    take_fraction?: number;
    classification?: Classification;
    approved_signals?: TradeStats;
    rejected_signals?: TradeStats;
    calibration?: CalibrationBin[];
    vs_random?: SelectionTest;
    filter_minus_unfiltered_daily_r?: BootstrapMean;
  };
  spy: { return_pct: number; exposure_matched: Record<string, number> } | null;
  dev_reference: Record<string, (TradeStats & { return_pct?: number }) | null | false>;
  runtime_s: number;
}

export interface ExploreVariant {
  family: string;
  name: string;
  h1: TradeStats;
  h2: TradeStats;
  full: Summary;
  promoted: boolean;
}

export interface ExploreResult {
  generated_at: string;
  approach: { halves: { h1: [string, string]; h2: [string, string] }; promotion_rule: string; reality_check: string };
  variants: ExploreVariant[];
  reality_check: {
    models: number;
    days: number;
    best_name: string;
    best_mean_daily_r: number;
    p_value_reality_check: number;
    p_value_naive_best: number;
  };
  promoted: string[];
}

export interface MlResults {
  status: RunStatus | null;
  log_tail: string[];
  dataset: DatasetResult | null;
  meta_label: MetaLabelResult | null;
  optimize: OptimizeResult | null;
  evaluation: EvaluationResult | null;
  explore: ExploreResult | null;
}
