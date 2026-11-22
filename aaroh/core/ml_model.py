"""Random Forest prediction model, trained and evaluated honestly.

The model answers one question: is the forward 20-day return positive? It is
trained on an expanding walk-forward window and scored out of sample on every
block it did not see.

Two numbers matter and both are reported:

* **IC** — rank correlation between the predicted probability and the realised
  forward return. This is the number that says whether the model has any signal
  at all. Near zero means none.
* **accuracy vs base rate** — a classifier that scores below the base rate is
  worse than always guessing the majority class.

MLflow tracks the runs when it is importable and ``AAROH_MLFLOW`` points at a
tracking directory; without it the evaluation still runs and prints.

Honest result on this data, measured over five years of NSE large-caps: IC is
near zero and accuracy sits at the base rate. The model does not beat buy and
hold, and ``run.py ml`` says so rather than hiding it.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import features

DEFAULT_PARAMS = {
    "n_estimators": 300,
    "max_depth": 6,
    "min_samples_leaf": 25,
    "max_features": "sqrt",
    "random_state": 42,
    "n_jobs": -1,
}

TRAIN_BLOCK = 250      # bars in the initial training window
TEST_BLOCK = 60        # bars scored before the window expands again


def _mlflow():
    """Return a started MLflow run, or None when it is unavailable."""
    import os
    try:
        import mlflow
    except Exception:                       # noqa: BLE001 - optional dependency
        return None
    tracking = os.getenv("AAROH_MLFLOW", str(Path(__file__).resolve().parents[2] / "data" / "mlflow"))
    tracking = Path(tracking).resolve()
    tracking.mkdir(parents=True, exist_ok=True)
    # SQLite backend: one URI serves both the tracking store and the model
    # registry. A plain path or file:// URI leaves the registry unconfigured.
    db = tracking / "mlflow.db"
    mlflow.set_tracking_uri(f"sqlite:///{db.as_posix()}")
    mlflow.set_experiment(os.getenv("AAROH_MLFLOW_EXPERIMENT", "aaroh-quant"))
    return mlflow


def _spearman(a, b) -> float:
    """Rank correlation, NaN-safe."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    m = ~(np.isnan(a) | np.isnan(b))
    if m.sum() < 5:
        return float("nan")
    from scipy.stats import spearmanr
    r = spearmanr(a[m], b[m])[0]
    return float(r) if r is not None and np.isfinite(r) else float("nan")


def walk_forward(df: pd.DataFrame, params: dict | None = None,
                 horizon: int = features.HORIZON) -> dict:
    """Expanding-window train/test. Every scored bar is out of sample."""
    from sklearn.ensemble import RandomForestClassifier

    params = {**DEFAULT_PARAMS, **(params or {})}
    f = features.build_frame(df)
    f = f.iloc[features.MIN_BARS:]
    f = f.replace([np.inf, -np.inf], np.nan).dropna(subset=features.FEATURE_NAMES)
    f = f[f["fwd_ret"].notna()]
    if len(f) < TRAIN_BLOCK + TEST_BLOCK:
        return {"error": f"need {TRAIN_BLOCK + TEST_BLOCK} rows, have {len(f)}"}

    X = f[features.FEATURE_NAMES].to_numpy()
    y = f["target"].to_numpy()
    fwd = f["fwd_ret"].to_numpy()

    preds, actuals, labels = [], [], []
    i = TRAIN_BLOCK
    while i < len(f):
        clf = RandomForestClassifier(**params)
        clf.fit(X[:i], y[:i])
        j = min(i + TEST_BLOCK, len(f))
        proba = clf.predict_proba(X[i:j])[:, 1]
        preds.extend(proba.tolist())
        actuals.extend(fwd[i:j].tolist())
        labels.extend(y[i:j].tolist())
        i = j

    preds = np.array(preds)
    actuals = np.array(actuals)
    labels = np.array(labels)
    ic = _spearman(preds, actuals)
    base_rate = float(labels.mean())
    calls = (preds > 0.5).astype(int)
    acc = float((calls == labels).mean())
    # A long-only baseline: always in the market over the same bars.
    long_ret = float(actuals.mean())
    # What the model's own calls would have earned, long when it says up.
    call_ret = float(actuals[calls == 1].mean()) if (calls == 1).any() else 0.0

    return {
        "rows": int(len(f)),
        "scored": int(len(preds)),
        "horizon": horizon,
        "ic": round(ic, 4),
        "accuracy": round(acc, 4),
        "base_rate": round(base_rate, 4),
        "long_only_mean_ret": round(long_ret, 4),
        "model_call_mean_ret": round(call_ret, 4),
        "params": {k: v for k, v in params.items() if k != "n_jobs"},
        "features": list(features.FEATURE_NAMES),
        "predictions": preds.tolist(),
        "actuals": actuals.tolist(),
    }


def feature_importance(df: pd.DataFrame, params: dict | None = None) -> list[dict]:
    """Fit once on the full frame and rank the features by importance."""
    from sklearn.ensemble import RandomForestClassifier

    params = {**DEFAULT_PARAMS, **(params or {})}
    X, y = features.feature_matrix(df)
    if len(X) < 200:
        return []
    clf = RandomForestClassifier(**params)
    clf.fit(X.to_numpy(), y.to_numpy())
    order = np.argsort(clf.feature_importances_)[::-1]
    return [{"feature": FEATURE_NAMES[i],
             "importance": round(float(clf.feature_importances_[i]), 4)}
            for i in order]


FEATURE_NAMES = features.FEATURE_NAMES


def evaluate(symbols: dict[str, pd.DataFrame], params: dict | None = None,
             log: bool = True) -> dict:
    """Walk-forward every symbol, then pool the out-of-sample predictions."""
    ml = _mlflow() if log else None
    run = None
    if ml is not None:
        run = ml.start_run(run_name="aaroh-walk-forward")

    rows, all_pred, all_actual = [], [], []
    try:
        for sym, df in symbols.items():
            try:
                r = walk_forward(df, params)
            except Exception as e:          # noqa: BLE001
                r = {"error": f"{type(e).__name__}: {e}"}
            r["symbol"] = sym
            rows.append(r)
            if "error" not in r:
                all_pred.extend(r.pop("predictions"))
                all_actual.extend(r.pop("actuals"))

        pooled_ic = _spearman(all_pred, all_actual) if all_pred else float("nan")
        result = {
            "symbols": rows,
            "pooled_ic": round(pooled_ic, 4),
            "n_scored": len(all_pred),
            "params": {**DEFAULT_PARAMS, **(params or {})},
        }
        if ml is not None and run is not None:
            ml.log_params({k: v for k, v in result["params"].items() if k != "n_jobs"})
            ml.log_metrics({"pooled_ic": pooled_ic, "n_scored": len(all_pred)})
            for r in rows:
                if "error" not in r:
                    ml.log_metrics({f"{r['symbol']}_ic": r["ic"],
                                    f"{r['symbol']}_acc": r["accuracy"]})
        return result
    finally:
        if ml is not None and run is not None:
            ml.end_run()


def to_json(result: dict) -> str:
    return json.dumps(result, indent=2, default=str)
