"""The neutral-band classifier, ported and put through the embargoed gate.

Borrowed from the sibling ``okk/mcp`` project: predict a 3-class label over a
5-day horizon with a ±1.5% dead zone, using an 18-feature frame and an
expanding-window ``TimeSeriesSplit``.

The difference is the evaluation. ``okk/mcp`` reports a cross-validated F1
score, which is a statement about *fit* and says nothing about whether the
signal makes money. This module:

* features are built with sentinel's own indicator layer (same definitions,
  same NaN conventions);
* the **last fold is embargoed** — it is never used for any choice, and only
  its trades are reported as out-of-sample;
* the OOS result is charged sentinel's real 0.4612% round trip;
* the predicted BUY probability is correlated with the forward return, so a
  classifier that separates classes without predicting direction is caught.

Run it: ``python run.py classify``.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import f1_score, accuracy_score

from ..core import execution, indicators as ind

FEATURES = [
    "rsi14", "rsi7", "price_vs_sma50", "price_vs_sma200", "vol_surge",
    "macd_line", "macd_signal", "macd_hist", "macd_cross",
    "bb_pctb", "bb_bandwidth", "atr_pct", "adx", "plus_di", "minus_di",
    "ann_vol", "mom_10", "mom_20",
]


def feature_frame(df: pd.DataFrame) -> pd.DataFrame:
    close, vol = df["close"], df["volume"]
    line, sig, hist = ind.macd(close)
    mid, up, lo = ind.bollinger(close)
    adx_v, pdi, mdi = ind.adx(df)
    vol_sma = ind.sma(vol, 20)
    out = pd.DataFrame(index=df.index)
    out["rsi14"] = ind.rsi(close, 14)
    out["rsi7"] = ind.rsi(close, 7)
    out["price_vs_sma50"] = (close - ind.sma(close, 50)) / ind.sma(close, 50) * 100
    out["price_vs_sma200"] = (close - ind.sma(close, 200)) / ind.sma(close, 200) * 100
    out["vol_surge"] = vol / vol_sma
    out["macd_line"] = line
    out["macd_signal"] = sig
    out["macd_hist"] = hist
    out["macd_cross"] = (line > sig).astype(float)
    out["bb_pctb"] = (close - lo) / (up - lo)
    out["bb_bandwidth"] = ind.bollinger_bandwidth(close)
    out["atr_pct"] = ind.atr(df, 14) / close * 100
    out["adx"] = adx_v
    out["plus_di"] = pdi
    out["minus_di"] = mdi
    out["ann_vol"] = close.pct_change().rolling(20).std() * np.sqrt(252)
    out["mom_10"] = close / close.shift(10) - 1
    out["mom_20"] = close / close.shift(20) - 1
    return out.replace([np.inf, -np.inf], np.nan)


def labels(close: pd.Series, horizon: int = 5, band: float = 0.015) -> pd.Series:
    """0 = SELL, 1 = HOLD (inside the dead zone), 2 = BUY."""
    fwd = close.shift(-horizon) / close - 1
    out = pd.Series(1.0, index=close.index)
    out[fwd < -band] = 0.0
    out[fwd > band] = 2.0
    return out


def _simulate(df: pd.DataFrame, buy_prob: pd.Series, limits, config,
              band_prob: float = 0.5) -> dict:
    """Trade the predicted BUY class at the close, exit on the stop/target."""
    from ..core.paper import PaperTracker
    from ..core.signal import build_thesis

    tr = PaperTracker(limits, config)
    trades = []
    pos = None
    for i in range(len(df) - 1):
        bar = df.iloc[i]
        if pos is None:
            if buy_prob.iloc[i] < band_prob:
                continue
            th = build_thesis("X", df.iloc[:i + 1], limits)
            if th.direction != "BUY" or not th.qty:
                continue
            pos = {"qty": float(th.qty), "entry": float(bar["close"]),
                   "stop": th.stop, "target": th.target,
                   "ts": df.index[i].isoformat(timespec="seconds"), "held": 0}
            continue
        after = df.iloc[i + 1:]
        new = after.iloc[pos["held"]:]
        if new.empty:
            continue
        xp = reason = None
        held = pos["held"]
        for b in new.itertuples():
            if pos["stop"] is not None and float(b.low) <= float(pos["stop"]):
                xp, reason = float(pos["stop"]), "stop"
                break
            if pos["target"] is not None and float(b.high) >= float(pos["target"]):
                xp, reason = float(pos["target"]), "target"
                break
            held += 1
        if xp is None and held >= config.horizon:
            xp, reason = float(new.iloc[-1]["close"]), "horizon"
        pos["held"] = held
        if xp is None:
            continue
        qty, entry = pos["qty"], pos["entry"]
        cost = (entry * qty * (config.cost_buy_pct + config.slippage_pct) / 100
                + xp * qty * (config.cost_sell_pct + config.slippage_exit_pct) / 100)
        trades.append({"pnl": (xp - entry) * qty - cost, "reason": reason})
        pos = None
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gw, gl = sum(t["pnl"] for t in wins), abs(sum(t["pnl"] for t in losses))
    return {"trades": len(trades), "net": round(sum(t["pnl"] for t in trades), 2),
            "win_rate": round(len(wins) / len(trades) * 100, 1) if trades else None,
            "profit_factor": round(gw / gl, 2) if gl else None}


def evaluate(df: pd.DataFrame, limits, config, horizon: int = 5,
             band: float = 0.015, folds: int = 5,
             embargo: int = 5) -> dict:
    X = feature_frame(df)
    y = labels(df["close"], horizon, band)
    data = X[FEATURES].copy()
    data["_y"] = y
    data = data.dropna()
    if len(data) < folds * 60:
        return {"available": False, "reason": "not enough history", "have": len(data)}

    splits = list(TimeSeriesSplit(n_splits=folds).split(data))
    fold_metrics = []
    for tr_idx, te_idx in splits:
        Xtr, Xte = data.iloc[tr_idx][FEATURES], data.iloc[te_idx][FEATURES]
        ytr, yte = data.iloc[tr_idx]["_y"], data.iloc[te_idx]["_y"]
        m = RandomForestClassifier(n_estimators=200, max_depth=10,
                                   class_weight="balanced", random_state=42, n_jobs=-1)
        m.fit(Xtr, ytr)
        pred = m.predict(Xte)
        fold_metrics.append({
            "train": len(tr_idx), "test": len(te_idx),
            "accuracy": round(accuracy_score(yte, pred), 4),
            "f1_macro": round(f1_score(yte, pred, average="macro"), 4),
        })

    # embargoed final fold: the last block, and the first `embargo` bars dropped
    tr_idx, te_idx = splits[-1]
    cut = te_idx[0] + embargo
    Xtr, ytr = data.iloc[tr_idx][FEATURES], data.iloc[tr_idx]["_y"]
    oos = data.iloc[cut:te_idx[-1] + 1]
    m = RandomForestClassifier(n_estimators=200, max_depth=10,
                               class_weight="balanced", random_state=42, n_jobs=-1)
    m.fit(Xtr, ytr)
    proba = pd.Series(m.predict_proba(oos[FEATURES])[:, -1], index=oos.index)
    pred = pd.Series(m.predict(oos[FEATURES]), index=oos.index)

    close = df["close"]
    fwd = (close.shift(-horizon) / close - 1).reindex(oos.index)
    ok = fwd.notna() & proba.notna()
    ic = (round(float(proba[ok].corr(fwd[ok])), 4) if ok.sum() > 20
          and proba[ok].std() and fwd[ok].std() else None)

    sim = _simulate(df.loc[oos.index], proba, limits, config)
    return {
        "available": True,
        "samples": len(data),
        "folds": fold_metrics,
        "cv_accuracy": round(float(np.mean([f["accuracy"] for f in fold_metrics])), 4),
        "cv_f1_macro": round(float(np.mean([f["f1_macro"] for f in fold_metrics])), 4),
        "embargoed_bars": len(oos),
        "oos_accuracy": round(accuracy_score(oos["_y"], pred), 4),
        "oos_f1_macro": round(f1_score(oos["_y"], pred, average="macro"), 4),
        "oos_buy_probability_ic": ic,
        "oos_simulation": sim,
        "features": m.feature_importances_.round(4).tolist(),
        "feature_names": FEATURES,
    }
