import { makeRule } from "./rules";
import { makeBlankCriteria, SCAN_PRESETS } from "./scanner";
import { makeBlankStrategy, type Condition, type StrategyConfig } from "./strategy";

// Starting points for a strategy. Each fills in rules the user can then adjust.
export interface StrategyStyle {
  id: string;
  name: string;
  description: string;
  hint?: string; // shown once picked, e.g. a suggested timeframe
  build: () => StrategyConfig;
}

const MACD: Record<string, number> = { fast: 12, slow: 26, signal: 9 };
const momentumEntry: Condition[] = [
  { indicator: "MACD_HIST", params: MACD, operator: "crosses_above", value: 0 },
  { indicator: "RSI", params: { length: 14 }, operator: ">", value: 50 },
];

const base = (name: string, style: string): StrategyConfig => ({ ...makeBlankStrategy(), name, style, entry_conditions: [] });

export const STRATEGY_STYLES: StrategyStyle[] = [
  {
    id: "ross_momentum",
    name: "Momentum pullback (Ross Cameron)",
    description:
      "Scanner small caps that pull back less than half the move, then buy the break of a confirmation candle's high.",
    hint: "Built for 1Min or 5Min candles on scanner matches. Stop at the pullback low, target 2× the risk, flat by the close.",
    build: () => ({
      ...base("Momentum pullback", "ross_momentum"),
      universe: { type: "scanner", criteria: { ...SCAN_PRESETS[0].criteria }, regular_hours_only: true },
      entry_rules: [
        makeRule("pullback", { max_retrace_pct: 50 }),
        makeRule("green_volume"),
        makeRule("holds_above", { line: "VWAP", bars: 5 }),
        makeRule("holds_above", { line: "EMA", length: 9, bars: 5 }),
        makeRule("no_topping_tail"),
      ],
      entry_trigger: "confirmed_break",
      stop_type: "pullback_low",
      reward_risk: 2,
      exit_end_of_day: true,
    }),
  },
  {
    id: "connors_rsi2",
    name: "RSI(2) mean reversion (Larry Connors)",
    description: "In a long-term uptrend, buy a sharp short-term dip and sell on the first bounce.",
    hint:
      "From Connors & Alvarez, Short Term Trading Strategies That Work. Daily candles on an index ETF like SPY; the 200-day average needs about a year of data before signals start. No stop, as in the book.",
    build: () => ({
      ...base("RSI(2) mean reversion", "connors_rsi2"),
      position_size_pct: 100,
      entry_conditions: [
        { indicator: "SMA", params: { length: 200 }, operator: "price_above_indicator", value: null },
        { indicator: "RSI", params: { length: 2 }, operator: "<", value: 10 },
      ],
      exit_conditions: [{ indicator: "SMA", params: { length: 5 }, operator: "price_above_indicator", value: null }],
    }),
  },
  {
    id: "aziz_orb",
    name: "Opening range breakout (Andrew Aziz)",
    description: "Stocks in play that break above their first 5 minutes' high while above VWAP.",
    hint:
      "From How to Day Trade for a Living. 1Min or 5Min candles on scanner matches. Stop at the range low, target 2× the risk, flat by the close.",
    build: () => ({
      ...base("Opening range breakout", "aziz_orb"),
      universe: { type: "scanner", criteria: { ...makeBlankCriteria(), min_price: 5, min_change_pct: 8, min_rvol: 2, min_volume: 1_000_000 }, regular_hours_only: true },
      entry_rules: [
        makeRule("time_window", { start: 935, end: 1130 }),
        makeRule("holds_above", { line: "VWAP", bars: 1 }),
        makeRule("opening_range", { minutes: 5, entry: "breakout" }),
      ],
      stop_type: "pullback_low",
      reward_risk: 2,
      exit_end_of_day: true,
    }),
  },
  {
    id: "aziz_orb_study",
    name: "5-minute ORB on QQQ (Zarattini & Aziz study)",
    description: "If the first 5-minute candle is green, buy at its close; stop at its low, target 10× the risk.",
    hint:
      "Replicates the long side of Zarattini & Aziz (2023), \"Can Day Trading Really Be Profitable?\". 5Min candles on QQQ; whatever is open at the close is sold.",
    build: () => ({
      ...base("5-minute ORB (study)", "aziz_orb_study"),
      position_size_pct: 100,
      entry_rules: [makeRule("opening_range", { minutes: 5, entry: "first_candle" })],
      stop_type: "pullback_low",
      reward_risk: 10,
      exit_end_of_day: true,
    }),
  },
  {
    id: "ict_silver_bullet",
    name: "Silver Bullet fair value gap (ICT)",
    description: "Between 10 and 11 a.m. ET, buy the first dip back into a bullish fair value gap.",
    hint:
      "The Inner Circle Trader's Silver Bullet window. 1Min or 5Min candles on SPY or QQQ. Stop under the gap's first candle, target 2× the risk, flat by the close.",
    build: () => ({
      ...base("Silver Bullet", "ict_silver_bullet"),
      position_size_pct: 100,
      entry_rules: [makeRule("time_window", { start: 1000, end: 1100 }), makeRule("fair_value_gap")],
      stop_type: "pullback_low",
      reward_risk: 2,
      exit_end_of_day: true,
    }),
  },
  {
    id: "tjr_sweep",
    name: "Liquidity sweep + fair value gap (TJR)",
    description: "After a sweep of a recent low and a break of structure, buy the retest of a fair value gap.",
    hint:
      "TJR's model, simplified to one timeframe. 1Min or 5Min candles on SPY or QQQ during the New York morning. Stop at the sweep low, target 2× the risk, flat by the close.",
    build: () => ({
      ...base("Sweep + fair value gap", "tjr_sweep"),
      position_size_pct: 100,
      entry_rules: [
        makeRule("time_window", { start: 930, end: 1130 }),
        makeRule("fair_value_gap"),
        makeRule("liquidity_sweep", { swing: 12, window: 30 }), // last, so the sweep low is the stop
      ],
      stop_type: "pullback_low",
      reward_risk: 2,
      exit_end_of_day: true,
    }),
  },
  {
    id: "breakout",
    name: "Breakout",
    description: "Buy a close above the recent high on a volume spike.",
    hint: "Stop under the breakout candle, target 2× the risk.",
    build: () => ({
      ...base("Breakout", "breakout"),
      entry_rules: [makeRule("breakout"), makeRule("volume_spike")],
      entry_trigger: "close",
      stop_type: "signal_low",
      reward_risk: 2,
    }),
  },
  {
    id: "fibonacci",
    name: "Fibonacci retracement",
    description: "Buy when a pullback holds the 38.2%–61.8% retracement zone and price breaks back up.",
    hint: "Stop at the pullback low, target 2× the risk.",
    build: () => ({
      ...base("Fibonacci retracement", "fibonacci"),
      entry_rules: [makeRule("pullback", { min_retrace_pct: 38.2, max_retrace_pct: 61.8, lookback: 30, max_bars: 10 })],
      entry_trigger: "break_high",
      stop_type: "pullback_low",
      reward_risk: 2,
    }),
  },
  {
    id: "support_resistance",
    name: "Support & resistance",
    description: "Buy a bounce off the recent low (support) once price breaks the bounce candle's high.",
    hint: "Stop under the bounce candle, target 2× the risk.",
    build: () => ({
      ...base("Support bounce", "support_resistance"),
      entry_rules: [makeRule("support_bounce")],
      entry_trigger: "break_high",
      stop_type: "signal_low",
      reward_risk: 2,
    }),
  },
  {
    id: "dynamic_sr",
    name: "Dynamic support (moving average)",
    description: "In an uptrend, buy a dip to the 20 EMA that closes back above it.",
    hint: "Trend filter: price above the 50 SMA. Stop under the bounce candle, target 2× the risk.",
    build: () => ({
      ...base("Moving-average bounce", "dynamic_sr"),
      entry_conditions: [{ indicator: "SMA", params: { length: 50 }, operator: "price_above_indicator", value: null }],
      entry_rules: [makeRule("line_bounce", { line: "EMA", length: 20 })],
      entry_trigger: "break_high",
      stop_type: "signal_low",
      reward_risk: 2,
    }),
  },
  {
    id: "candlestick",
    name: "Candlestick pattern",
    description: "Buy the break of a bullish engulfing (or hammer) candle's high.",
    hint: "Stop under the pattern candle, target 2× the risk.",
    build: () => ({
      ...base("Candlestick pattern", "candlestick"),
      entry_rules: [makeRule("candle_pattern")],
      entry_trigger: "break_high",
      stop_type: "signal_low",
      reward_risk: 2,
    }),
  },
  {
    id: "momentum",
    name: "Indicator momentum",
    description: "Buy when MACD turns positive with RSI above 50; sell when MACD turns negative.",
    hint: "Indicator conditions only, with a 3% stop.",
    build: () => ({
      ...base("Indicator momentum", "momentum"),
      entry_conditions: momentumEntry,
      exit_conditions: [{ indicator: "MACD_HIST", params: MACD, operator: "crosses_below", value: 0 }],
      stop_loss_pct: 3,
    }),
  },
  {
    id: "custom",
    name: "Start from scratch",
    description: "An empty strategy: add your own rules, indicator conditions and risk settings.",
    build: () => ({ ...base("New Strategy", "custom") }),
  },
];

export const styleById = (id?: string) => STRATEGY_STYLES.find((s) => s.id === id);
