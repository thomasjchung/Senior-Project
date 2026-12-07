"""
Features for meta-labeling, computed per bar from information available at that
bar's close. For breakout entries the decision is made on the *signal candle*
(the bar before the fill), so dataset.py takes features from that bar.
"""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from indicators.calculator import compute_indicators

ET = "America/New_York"

FEATURE_DESCRIPTIONS = {
    "body": "Candle body as a share of its range (+ green, - red)",
    "upper_wick": "Upper wick as a share of the range",
    "lower_wick": "Lower wick as a share of the range",
    "range_pct": "Candle range, % of close",
    "close_pos": "Where the close sits in the range (0 low, 1 high)",
    "ret_1": "Return over the last candle, %",
    "ret_3": "Return over the last 3 candles, %",
    "ret_6": "Return over the last 6 candles, %",
    "ret_12": "Return over the last 12 candles, %",
    "dist_vwap": "Distance from VWAP, %",
    "dist_ema9": "Distance from the 9 EMA, %",
    "dist_ema20": "Distance from the 20 EMA, %",
    "ema9_slope": "9 EMA change over 3 candles, %",
    "rsi14": "RSI (14)",
    "macd_hist": "MACD histogram, % of price",
    "stoch_k": "Stochastic %K (14, 3)",
    "atr14_pct": "Average true range (14), % of price",
    "volatility12": "Std. dev. of 1-candle returns over 12 candles, %",
    "vol_ratio20": "Volume vs. the previous 20 candles' average",
    "log_dollar_vol": "log10 dollar volume of the candle",
    "change_pct": "% change from the previous close (scanner)",
    "rvol_so_far": "Day volume so far / average daily volume (scanner)",
    "dist_hod": "Distance below the high of day, %",
    "gap_pct": "Day's first open vs. previous close, %",
    "minutes": "Minutes since 9:30 ET (negative = pre-market)",
    "log_price": "log10 price",
    "log_float": "log10 float (today's value)",
    "max_wick3": "Largest upper wick share in the last 3 candles (topping tail rule)",
    "green_red_vol10": "Avg green-candle volume / avg red-candle volume, 10 candles (green volume rule)",
    "above_vwap5": "Closes at/above VWAP in the last 5 candles (VWAP hold rule)",
    "above_ema9_5": "Closes at/above the 9 EMA in the last 5 candles (EMA hold rule)",
    "retrace_pct": "Pullback depth, % of the move up (pullback rule)",
    "move_pct": "Size of the move up before the pullback, %",
    "pullback_bars": "Candles since the swing high",
    "risk_pct": "Stop distance, % of entry",
    "entry_gap_pct": "Fill above the signal candle's high, %",
    "signals_today": "Earlier signals on this stock today",
}
FEATURES = list(FEATURE_DESCRIPTIONS)


def _pullback_stats(df: pd.DataFrame, lookback: int = 20) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(retrace %, move %, bars since high) per candle, as in backtest.setups._pullback."""
    hi, lo = df["high"].to_numpy(float), df["low"].to_numpy(float)
    n = len(hi)
    retrace, move_pct, bars = (np.full(n, np.nan) for _ in range(3))
    if n < lookback:
        return retrace, move_pct, bars
    wh, wl = sliding_window_view(hi, lookback), sliding_window_view(lo, lookback)
    rows = np.arange(len(wh))
    h = lookback - 1 - np.argmax(wh[:, ::-1], axis=1)
    high = wh[rows, h]
    low_before = np.minimum.accumulate(wl, axis=1)[rows, h]
    low_after = np.minimum.accumulate(wl[:, ::-1], axis=1)[:, ::-1]
    b = lookback - 1 - h
    low = np.where(b > 0, low_after[rows, np.minimum(h + 1, lookback - 1)], high)
    with np.errstate(divide="ignore", invalid="ignore"):
        retrace[lookback - 1:] = (high - low) / (high - low_before) * 100
        move_pct[lookback - 1:] = (high - low_before) / low_before * 100
    bars[lookback - 1:] = b
    return retrace, move_pct, bars


def bar_features(df: pd.DataFrame, session: dict) -> pd.DataFrame:
    """Feature columns for every bar of one stock-day."""
    df = df.copy()
    compute_indicators(df, [
        {"indicator": "VWAP", "params": {}},
        {"indicator": "EMA", "params": {"length": 9}},
        {"indicator": "EMA", "params": {"length": 20}},
        {"indicator": "RSI", "params": {"length": 14}},
        {"indicator": "MACD_HIST", "params": {}},
        {"indicator": "STOCH_K", "params": {}},
    ])
    o, h, l, c, v = (df[k].astype(float) for k in ("open", "high", "low", "close", "volume"))
    rng = (h - l).where(h > l)
    f = pd.DataFrame(index=df.index)
    f["body"] = (c - o) / rng
    f["upper_wick"] = (h - np.maximum(o, c)) / rng
    f["lower_wick"] = (np.minimum(o, c) - l) / rng
    f["range_pct"] = (h - l) / c * 100
    f["close_pos"] = (c - l) / rng
    for k in (1, 3, 6, 12):
        f[f"ret_{k}"] = (c / c.shift(k) - 1) * 100
    f["dist_vwap"] = (c / df["VWAP"] - 1) * 100
    f["dist_ema9"] = (c / df["EMA_9"] - 1) * 100
    f["dist_ema20"] = (c / df["EMA_20"] - 1) * 100
    f["ema9_slope"] = (df["EMA_9"] / df["EMA_9"].shift(3) - 1) * 100
    f["rsi14"] = df["RSI_14"]
    f["macd_hist"] = df["MACD_HIST_12_26_9"] / c * 100
    f["stoch_k"] = df["STOCH_K_14_3_3"]
    tr = pd.concat([h - l, (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
    f["atr14_pct"] = tr.rolling(14).mean() / c * 100
    f["volatility12"] = c.pct_change().rolling(12).std() * 100
    f["vol_ratio20"] = v / v.shift(1).rolling(20, min_periods=5).mean()
    f["log_dollar_vol"] = np.log10(c * v + 1)

    t = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert(ET)
    on_day = t.dt.strftime("%Y-%m-%d") == session["day"]
    f["change_pct"] = df["change_pct"]
    f["rvol_so_far"] = v.where(on_day, 0).cumsum() / session["avg_volume"] if session["avg_volume"] else np.nan
    f["dist_hod"] = (c / h.where(on_day).cummax() - 1) * 100
    first_open = o[on_day].iloc[0] if on_day.any() else np.nan
    f["gap_pct"] = (first_open / session["prev_close"] - 1) * 100
    f["minutes"] = (t.dt.hour * 60 + t.dt.minute) - (9 * 60 + 30)
    f["log_price"] = np.log10(c)
    f["log_float"] = np.log10(session["float"]) if session.get("float") else np.nan

    f["max_wick3"] = f["upper_wick"].rolling(3).max()
    green, red = c > o, c < o
    g_avg = (v * green).rolling(10).sum() / green.rolling(10).sum().replace(0, np.nan)
    r_avg = (v * red).rolling(10).sum() / red.rolling(10).sum().replace(0, np.nan)
    f["green_red_vol10"] = g_avg / r_avg
    f["above_vwap5"] = (c >= df["VWAP"]).astype(float).rolling(5).sum()
    f["above_ema9_5"] = (c >= df["EMA_9"]).astype(float).rolling(5).sum()
    f["retrace_pct"], f["move_pct"], f["pullback_bars"] = _pullback_stats(df)
    return f
