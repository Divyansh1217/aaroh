"""Tier 0: embargoed walk-forward validation with a hard acceptance gate.

The point of this module is to make "it got better" a measurable claim instead
of a feeling.

Every parameter change, every new signal, every threshold — before it is
allowed into the strategy it is scored on blocks of history that were **never
used to choose it**. The train window is only there so a future fitted model
has somewhere to fit; the test block is embargoed, meaning the first `embargo`
bars of it are thrown away so no decision can lean on a bar the model just
fitted against.

Acceptance gate (both must hold):

* out-of-sample information coefficient > ``MIN_IC`` (0.05)
* out-of-sample profit factor > ``MIN_PF`` (1.2)

Fail either one and the change is rejected — however good the in-sample number
looked. That is the whole discipline.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..core import paper
from ..core.signal import RiskLimits, build_thesis

MIN_IC = 0.05
MIN_PF = 1.2


def _block_trades(symbol, df, start, end, limits, config, embargo, entry_ok=None):
    """Run the paper rules over one embargoed block, entering only inside it."""
    pos = None
    trades = []
    cash = 0.0
    comps, fwds = [], []

    for j in range(start, end):
        window = df.iloc[:j + 1]
        bar = df.iloc[j]
        th = build_thesis(symbol, window, limits)

        if j >= start + embargo and j + config.horizon < len(df):
            fwds.append(float(df["close"].iloc[j + config.horizon] /
                              df["close"].iloc[j] - 1))
            comps.append(th.composite)

        if pos is None:
            if j >= start + embargo and th.direction == "BUY" and (th.qty or 0) > 0:
                if entry_ok is not None and not entry_ok(window, th):
                    continue
                pos = {"qty": float(th.qty), "entry": float(th.price),
                       "entry_ts": window.index[-1].isoformat(timespec="seconds"),
                       "stop": th.stop, "target": th.target, "held": 0}
            continue

        after = window[window.index > pd.Timestamp(pos["entry_ts"])]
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
        cash += (xp - entry) * qty - cost
        trades.append({"entry_ts": pos["entry_ts"], "reason": reason,
                       "pnl": (xp - entry) * qty - cost})
        pos = None

    if pos is not None:  # force-close anything still open at the block end
        qty, entry = pos["qty"], pos["entry"]
        xp = float(df["close"].iloc[end - 1])
        cost = (entry * qty * (config.cost_buy_pct + config.slippage_pct) / 100
                + xp * qty * (config.cost_sell_pct + config.slippage_exit_pct) / 100)
        cash += (xp - entry) * qty - cost
        trades.append({"entry_ts": pos["entry_ts"], "reason": "block_end",
                       "pnl": (xp - entry) * qty - cost})

    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] <= 0]
    gw, gl = sum(wins), abs(sum(losses))
    ic = float(np.corrcoef(comps, fwds)[0, 1]) if len(comps) > 10 and np.std(comps) else None
    return {
        "start": int(start), "end": int(end),
        "trades": len(trades),
        "net_pnl": round(cash, 2),
        "win_rate": round(len(wins) / len(trades) * 100, 1) if trades else None,
        "profit_factor": round(gw / gl, 2) if gl else None,
        "ic": round(ic, 4) if ic is not None else None,
        "n_ic": len(comps),
    }


def run_walkforward(symbol, df, limits, config, train_bars=250, test_bars=60,
                    step=60, embargo=5, entry_ok=None) -> dict:
    if len(df) < train_bars + test_bars + embargo:
        return {"symbol": symbol, "error": "not enough history",
                "need": train_bars + test_bars + embargo, "have": len(df)}

    blocks = []
    i = train_bars
    while i + test_bars <= len(df):
        blocks.append(_block_trades(symbol, df, i, i + test_bars, limits, config,
                                  embargo, entry_ok))
        i += step

    trades = sum(b["trades"] for b in blocks)
    net = sum(b["net_pnl"] for b in blocks)
    ics = [b["ic"] for b in blocks if b.get("ic") is not None]
    mean_ic = round(float(np.mean(ics)), 4) if ics else None

    pfs = [b["profit_factor"] for b in blocks if b.get("profit_factor")]
    mean_pf = round(float(np.mean(pfs)), 2) if pfs else None

    passed = bool(mean_ic is not None and mean_ic > MIN_IC
                  and mean_pf is not None and mean_pf > MIN_PF)
    # A refusal-based strategy can be worth running without the score being
    # predictive: refusing bad trades changes the P&L, not the IC. So report a
    # second, weaker verdict on the strategy itself. It is weaker — a handful
    # of lucky trades can clear it — which is why the IC gate stays primary.
    strat_ok = bool(net > 0 and mean_pf is not None and mean_pf > MIN_PF)
    return {
        "symbol": symbol,
        "blocks": len(blocks),
        "train_bars": train_bars,
        "test_bars": test_bars,
        "step": step,
        "embargo": embargo,
        "oos_trades": trades,
        "oos_net_pnl": round(net, 2),
        "oos_return_pct": round(net / config.capital * 100, 2),
        "oos_mean_ic": mean_ic,
        "oos_mean_pf": mean_pf,
        "gate": {"min_ic": MIN_IC, "min_pf": MIN_PF, "passed": passed},
        "strategy_verdict": {
            "passed": strat_ok,
            "reading": ("OOS profitable with PF > "
                        f"{MIN_PF} — tradeable as a refusal strategy, but the "
                        "score itself is not predictive"),
        },
        "block_results": blocks,
    }


def acceptance(oos: dict) -> tuple[bool, str]:
    """One-line verdict for the CLI."""
    if "error" in oos:
        return False, f"cannot evaluate: {oos['error']}"
    g = oos["gate"]
    if g["passed"]:
        return True, (f"PASS — OOS IC {oos['oos_mean_ic']:+.3f} > {MIN_IC}, "
                      f"PF {oos['oos_mean_pf']} > {MIN_PF}")
    why = []
    if oos["oos_mean_ic"] is None or oos["oos_mean_ic"] <= MIN_IC:
        why.append(f"OOS IC {oos['oos_mean_ic']} <= {MIN_IC}")
    if oos["oos_mean_pf"] is None or oos["oos_mean_pf"] <= MIN_PF:
        why.append(f"OOS PF {oos['oos_mean_pf']} <= {MIN_PF}")
    return False, "REJECT — " + ", ".join(why)
