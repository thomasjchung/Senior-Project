"""
Pattern rules and entry triggers.

A strategy's entry signal on a bar is: its indicator conditions (AND/OR) AND
every pattern rule. Rules are long setups, evaluated on completed candles only.

The trigger decides when and at what price the trade is entered:
  close            at the signal candle's close
  break_high       on the next candle, once price trades above the signal candle's high
  confirmed_break  like break_high, but the signal candle must also close above
                   the previous candle's high (a confirmation candle)
"""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from backtest.evaluator import conditions_mask
from indicators.calculator import compute_indicators
from indicators.definitions import make_col_name

# Parameter defaults and allowed (min, max) per rule type
RULE_PARAMS = {
    # The move up, then a pullback that keeps most of the gain
    "pullback": {
        "lookback": (20, 3, 60),          # candles to look back for the move up
        "min_move_pct": (3.0, 0, 1000),   # size of the move up, % from its low
        "min_retrace_pct": (0.0, 0, 100),
        "max_retrace_pct": (50.0, 0, 100),
        "min_bars": (1, 1, 60),           # pullback length in candles
        "max_bars": (6, 1, 60),
    },
    # Green candles trade more volume than red ones
    "green_volume": {"lookback": (10, 2, 100), "ratio": (1.0, 0, 100)},
    # Price stays above a line (VWAP / EMA / SMA) for the last N candles
    "holds_above": {"line": ("VWAP", None, None), "length": (9, 1, 500), "bars": (5, 1, 100), "use": ("close", None, None)},
    # No candle with a long upper wick in the last N candles
    "no_topping_tail": {"bars": (3, 1, 100), "max_wick_pct": (50.0, 0, 100)},
    # Close above the highest high of the previous N candles
    "breakout": {"lookback": (20, 2, 500)},
    # Volume at least N× the average of the previous candles
    "volume_spike": {"lookback": (20, 2, 500), "multiple": (2.0, 0, 1000)},
    "candle_pattern": {"pattern": ("bullish_engulfing", None, None)},
    # Dips to a moving line and closes back above it (dynamic support)
    "line_bounce": {"line": ("EMA", None, None), "length": (20, 1, 500), "tolerance_pct": (0.5, 0, 50)},
    # Dips to the lowest low of the previous N candles and closes green
    "support_bounce": {"lookback": (50, 5, 500), "tolerance_pct": (1.0, 0, 50)},
    # Opening range (first N minutes after 9:30 ET). "breakout": the day's first close
    # above the range high. "first_candle": the range closed green (Zarattini & Aziz).
    "opening_range": {"minutes": (5, 1, 120), "entry": ("breakout", None, None), "stop_at": ("low", None, None)},
    # Bullish fair value gap (ICT): a candle's low is above the high two candles back.
    # Passes on the first later candle that dips into the gap without closing below it.
    "fair_value_gap": {"lookback": (20, 2, 500), "min_gap_pct": (0.05, 0, 50), "stop_below": ("first_candle", None, None)},
    # Sell-side liquidity sweep (a new low under the level), then a close above the
    # high before the sweep (change of character). Passes until `window` candles after the sweep.
    "liquidity_sweep": {"level": ("swing_low", None, None), "swing": (10, 2, 200), "window": (20, 2, 500)},
    # Only candles starting between these New York times, as HHMM
    "time_window": {"start": (930, 0, 2359), "end": (1100, 0, 2359)},
}
CHOICES = {
    "line": {"VWAP", "EMA", "SMA"},
    "use": {"close", "low"},
    "pattern": {"bullish_engulfing", "hammer", "three_green"},
    "entry": {"breakout", "first_candle"},
    "stop_at": {"low", "mid"},
    "stop_below": {"first_candle", "gap"},
    "level": {"swing_low", "prev_day_low"},
}
HHMM = {"start", "end"}
# Rules that supply a stop level (the "setup low" stop); with several, the last one is used
LEVEL_RULES = {"pullback", "opening_range", "fair_value_gap", "liquidity_sweep"}
TRIGGERS = {"close", "break_high", "confirmed_break"}
# "pullback_low" is the setup low from any LEVEL_RULES rule (named before the others existed)
STOP_TYPES = {"percent", "pullback_low", "signal_low"}
ET = "America/New_York"


def rule_params(rule) -> dict:
    p = {k: d for k, (d, _, _) in RULE_PARAMS[rule.type].items()}
    p.update(rule.params or {})
    return p


def validate_rules(rules: list) -> list[str]:
    errors = []
    for i, r in enumerate(rules):
        if not isinstance(r, dict) or r.get("type") not in RULE_PARAMS:
            errors.append(f"rule[{i}] unknown type '{r.get('type') if isinstance(r, dict) else r}'")
            continue
        for k, v in (r.get("params") or {}).items():
            spec = RULE_PARAMS[r["type"]].get(k)
            if spec is None:
                errors.append(f"rule[{i}] unknown parameter '{k}'")
            elif k in CHOICES:
                if v not in CHOICES[k]:
                    errors.append(f"rule[{i}] {k} must be one of {sorted(CHOICES[k])}")
            elif not isinstance(v, (int, float)) or not spec[1] <= v <= spec[2]:
                errors.append(f"rule[{i}] {k} must be a number from {spec[1]} to {spec[2]}")
            elif k in HHMM and (v != int(v) or v % 100 >= 60):
                errors.append(f"rule[{i}] {k} must be a time as HHMM, e.g. 930")
    return errors


def _line(df: pd.DataFrame, p: dict) -> pd.Series:
    spec = {"indicator": p["line"], "params": {} if p["line"] == "VWAP" else {"length": int(p["length"])}}
    compute_indicators(df, [spec])
    return df[make_col_name(spec["indicator"], spec["params"])]


def _pullback(df: pd.DataFrame, p: dict) -> tuple[np.ndarray, np.ndarray]:
    """(passes, pullback low) per candle."""
    L = int(p["lookback"])
    hi, lo = df["high"].to_numpy(float), df["low"].to_numpy(float)
    n = len(hi)
    ok, pull_low = np.zeros(n, bool), np.full(n, np.nan)
    if n < L:
        return ok, pull_low

    wh, wl = sliding_window_view(hi, L), sliding_window_view(lo, L)  # row j covers candles j..j+L-1
    rows = np.arange(len(wh))
    h = L - 1 - np.argmax(wh[:, ::-1], axis=1)                       # latest candle at the high
    high = wh[rows, h]
    low_before = np.minimum.accumulate(wl, axis=1)[rows, h]          # start of the move up
    low_after = np.minimum.accumulate(wl[:, ::-1], axis=1)[:, ::-1]  # [:, k] = min low from k on
    bars = L - 1 - h
    low = np.where(bars > 0, low_after[rows, np.minimum(h + 1, L - 1)], np.nan)

    move = high - low_before
    with np.errstate(divide="ignore", invalid="ignore"):
        move_pct = move / low_before * 100
        retrace = (high - low) / move * 100
        passes = (
            (bars >= p["min_bars"]) & (bars <= p["max_bars"])
            & (move > 0) & (move_pct >= p["min_move_pct"])
            & (retrace >= p["min_retrace_pct"]) & (retrace <= p["max_retrace_pct"])
        )
    ok[L - 1:] = passes
    pull_low[L - 1:] = low
    return ok, pull_low


def _et(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(New York date, minutes since midnight) of each candle's start."""
    t = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert(ET)
    return t.dt.strftime("%Y-%m-%d").to_numpy(), (t.dt.hour * 60 + t.dt.minute).to_numpy()


def _is_intraday(df: pd.DataFrame) -> bool:
    gaps = np.diff(df["ts"].to_numpy())
    return len(gaps) > 0 and np.median(gaps) < 12 * 3600


def _opening_range(df: pd.DataFrame, p: dict) -> tuple[pd.Series, np.ndarray]:
    day, mins = _et(df)
    start = 9 * 60 + 30
    end = start + int(p["minutes"])
    in_range = pd.Series((mins >= start) & (mins < end), index=df.index)
    by_day = lambda s: s.groupby(day)
    hi = by_day(df["high"].where(in_range)).transform("max")
    lo = by_day(df["low"].where(in_range)).transform("min")
    level = (lo if p["stop_at"] == "low" else (hi + lo) / 2).to_numpy(float)

    if p["entry"] == "first_candle":
        # Signal on the range's last candle when the range closed above where it opened
        range_open = by_day(df["open"].where(in_range)).transform("first")
        last = in_range & ~in_range.shift(-1, fill_value=False)
        return last & (df["close"] > range_open), level

    after = pd.Series((mins >= end) & (mins < 16 * 60), index=df.index)
    cross = after & (df["close"] > hi) & ~(df["close"].shift(1) > hi)
    first = cross & (by_day(cross.astype(int)).cumsum() == 1)  # one breakout a day
    return first, level


def _fair_value_gap(df: pd.DataFrame, p: dict) -> tuple[np.ndarray, np.ndarray]:
    hi, lo, c = (df[k].to_numpy(float) for k in ("high", "low", "close"))
    day = _et(df)[0] if _is_intraday(df) else None  # intraday gaps don't span the overnight gap
    L, min_gap, n = int(p["lookback"]), p["min_gap_pct"], len(hi)
    ok, level = np.zeros(n, bool), np.full(n, np.nan)
    born, top, bottom, stop = -1, np.nan, np.nan, np.nan
    for i in range(2, n):
        if born >= 0:
            if i - born > L or c[i] < bottom or (day is not None and day[i] != day[born]):
                born = -1  # expired, or closed through the gap
            elif lo[i] <= top:
                ok[i], level[i] = True, stop
                born = -1  # only the first dip into a gap
        if lo[i] > hi[i - 2] and (lo[i] - hi[i - 2]) / c[i] * 100 >= min_gap and (day is None or day[i] == day[i - 2]):
            born, top, bottom = i, lo[i], hi[i - 2]
            stop = lo[i - 2] if p["stop_below"] == "first_candle" else bottom
    return ok, level


def _liquidity_sweep(df: pd.DataFrame, p: dict) -> tuple[np.ndarray, np.ndarray]:
    h, l = df["high"], df["low"]
    swing, W = int(p["swing"]), int(p["window"])
    if p["level"] == "prev_day_low":
        day = _et(df)[0]
        daily = l.groupby(day).min()
        level = pd.Series(day).map(daily.shift(1)).to_numpy(float)
    else:
        level = l.shift(1).rolling(swing).min().to_numpy(float)
    structure = h.shift(1).rolling(swing).max().to_numpy(float)  # high before the sweep
    hi, lo, c = h.to_numpy(float), l.to_numpy(float), df["close"].to_numpy(float)

    n = len(c)
    ok, stop = np.zeros(n, bool), np.full(n, np.nan)
    swept, sweep_low, target, shifted = -1, np.nan, np.nan, False
    for i in range(n):
        if swept >= 0 and i - swept > W:
            swept = -1
        if lo[i] < level[i] and (swept < 0 or lo[i] < sweep_low):
            swept, sweep_low, target, shifted = i, lo[i], structure[i], False
        if swept >= 0:
            shifted = shifted or c[i] > target
            if shifted:
                ok[i], stop[i] = True, sweep_low
    return ok, stop


def _rule_mask(df: pd.DataFrame, rule) -> tuple[pd.Series, np.ndarray | None]:
    """(passes per candle, stop level from the setup or None)."""
    p = rule_params(rule)
    o, h, l, c, v = df["open"], df["high"], df["low"], df["close"], df["volume"]
    green, red = c > o, c < o
    rng = h - l

    if rule.type == "pullback":
        ok, pull_low = _pullback(df, p)
        return pd.Series(ok, index=df.index), pull_low

    if rule.type == "green_volume":
        n = int(p["lookback"])
        g_vol, g_n = (v * green).rolling(n).sum(), green.rolling(n).sum()
        r_vol, r_n = (v * red).rolling(n).sum(), red.rolling(n).sum()
        ok = (r_n == 0) | ((g_n > 0) & (g_vol / g_n.where(g_n > 0) >= p["ratio"] * r_vol / r_n.where(r_n > 0)))
        return ok & g_n.notna(), None

    if rule.type == "holds_above":
        n = int(p["bars"])
        above = (df[p["use"]] >= _line(df, p)).astype(float)
        return above.rolling(n).sum() == n, None

    if rule.type == "no_topping_tail":
        wick = h - np.maximum(o, c)
        tail = ((rng > 0) & (wick / rng.where(rng > 0) * 100 > p["max_wick_pct"])).astype(float)
        return tail.rolling(int(p["bars"])).sum() == 0, None

    if rule.type == "breakout":
        return c > h.shift(1).rolling(int(p["lookback"])).max(), None

    if rule.type == "volume_spike":
        return v >= p["multiple"] * v.shift(1).rolling(int(p["lookback"])).mean(), None

    if rule.type == "candle_pattern":
        po, pc = o.shift(1), c.shift(1)
        if p["pattern"] == "bullish_engulfing":
            return (pc < po) & green & (o <= pc) & (c >= po), None
        if p["pattern"] == "hammer":
            r = rng.where(rng > 0)
            return ((np.minimum(o, c) - l) / r >= 0.6) & ((h - np.maximum(o, c)) / r <= 0.15), None
        # three_green: three green candles, each closing higher
        return green & green.shift(1, fill_value=False) & green.shift(2, fill_value=False) & (c > pc) & (pc > c.shift(2)), None

    if rule.type == "line_bounce":
        line = _line(df, p)
        return (l <= line * (1 + p["tolerance_pct"] / 100)) & (c > line) & green, None

    if rule.type == "support_bounce":
        support = l.shift(1).rolling(int(p["lookback"])).min()
        tol = p["tolerance_pct"] / 100
        return (l <= support * (1 + tol)) & (l >= support * (1 - tol)) & green, None

    if rule.type == "opening_range":
        ok, level = _opening_range(df, p)
        return ok, level

    if rule.type == "fair_value_gap":
        ok, level = _fair_value_gap(df, p)
        return pd.Series(ok, index=df.index), level

    if rule.type == "liquidity_sweep":
        ok, level = _liquidity_sweep(df, p)
        return pd.Series(ok, index=df.index), level

    if rule.type == "time_window":
        mins = _et(df)[1]
        hhmm = lambda v: int(v) // 100 * 60 + int(v) % 100
        return pd.Series((mins >= hhmm(p["start"])) & (mins < hhmm(p["end"])), index=df.index), None

    raise ValueError(f"unknown rule type {rule.type}")


def add_entry_columns(df: pd.DataFrame, strategy, gate: pd.Series | None = None) -> pd.DataFrame:
    """
    Adds `enter` (open a position on this candle), `enter_price` and
    `enter_stop` (stop-loss level from the setup, NaN for a percent stop).
    `gate` limits which candles may be signal candles (e.g. scanner matches).
    """
    if strategy.entry_conditions:
        signal = conditions_mask(df, strategy.entry_conditions, strategy.logic)
    else:
        signal = pd.Series(True, index=df.index)

    setup_low = None
    for rule in strategy.entry_rules:
        ok, low = _rule_mask(df, rule)
        signal &= ok.fillna(False).astype(bool)
        if low is not None:
            setup_low = low

    if strategy.entry_trigger == "confirmed_break":
        signal &= df["close"] > df["high"].shift(1)
    if gate is not None:
        signal &= gate

    if strategy.stop_type == "pullback_low" and setup_low is not None:
        stop = pd.Series(setup_low, index=df.index)
    elif strategy.stop_type == "signal_low":
        stop = df["low"]
    else:
        stop = pd.Series(np.nan, index=df.index)

    if strategy.entry_trigger == "close":
        df["enter"] = signal
        df["enter_price"] = df["close"]
        df["enter_stop"] = stop
    else:
        level = df["high"].shift(1)
        df["enter"] = signal.shift(1, fill_value=False) & (df["high"] > level)
        df["enter_price"] = np.maximum(df["open"], level)  # gap above the level fills at the open
        df["enter_stop"] = stop.shift(1)
    return df
