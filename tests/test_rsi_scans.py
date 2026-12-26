"""Checks for the Chartink RSI scans (Rocket, Pin Point, MBS). Run: python -m tests.test_rsi_scans

Builds synthetic price paths that should (and should not) trigger each scan, and checks the
live roll-forward matches an exact RSI recompute on every timeframe, including quarterly."""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.indicators import rsi, rsi_state, to_weekly, to_monthly, to_quarterly
from app.malkan import MalkanParams, rsi_scans, _tf_state


def daily_from_closes(closes, start="2012-01-02"):
    days = pd.bdate_range(start, periods=len(closes))
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame({"date": days, "open": c, "high": c * 1.002, "low": c * 0.998, "close": c, "volume": 100000})


def roll(st, ltp, new_bar, n=14):
    G, L, C = (st["g_last"], st["l_last"], st["last_close"]) if new_bar else (st["g_prev"], st["l_prev"], st["prev_close"])
    d = ltp - C
    G2, L2 = (G * (n - 1) + max(d, 0)) / n, (L * (n - 1) + max(-d, 0)) / n
    return 100 - 100 / (1 + G2 / L2)


def scan(daily):
    m = to_monthly(daily)
    return rsi_scans(daily, to_weekly(daily), m, to_quarterly(m), MalkanParams())


def test_roll_matches_exact():
    rng = np.random.default_rng(3)
    daily = daily_from_closes(100 * np.exp(np.cumsum(rng.normal(0.0006, 0.015, 2600))))
    for bars in (daily, to_weekly(daily), to_monthly(daily), to_quarterly(to_monthly(daily))):
        st = _tf_state(bars, 14)
        exact = float(rsi(bars["close"]).iloc[-1])
        rolled = roll(st, float(bars["close"].iloc[-1]), new_bar=False)
        assert abs(exact - rolled) < 1e-6, (exact, rolled)
    print("live roll == exact RSI on D/W/M/Q: ok")


def expected_hits(r, p=MalkanParams()):
    s = r["rsi_state"]; d, w, m, q = s["D"], s["W"], s["M"], s.get("Q")
    mw = m["rsi"] > p.rsi_hi and w["rsi"] > p.rsi_hi
    return {
        "rocket": mw and d["rsi_prev"] <= p.rocket_level < d["rsi"],
        "pinpoint": mw and d["rsi_prev"] < p.pin_level < d["rsi"],
        "mbs": q is not None and m["rsi_prev"] < p.mbs_prev_below and m["rsi"] > p.mbs_now_above and q["rsi"] > p.mbs_q_above,
    }


def test_pinpoint_and_rocket():
    # noisy uptrend (monthly & weekly RSI stay high), then a short dip of varying depth, then one up day
    rng = np.random.default_rng(11)
    up = list(100 * np.exp(np.cumsum(rng.normal(0.0016, 0.011, 2400))))
    seen = {"rocket": 0, "pinpoint": 0}
    for days in (3, 4, 5, 6):
        for dip in (0.004, 0.008, 0.012, 0.016, 0.02):
            for jump in (1.01, 1.02, 1.03, 1.04, 1.05):
                path = up + [up[-1] * (1 - dip) ** i for i in range(1, days + 1)]
                r = scan(daily_from_closes(path + [path[-1] * jump]))
                if r is None:
                    continue
                assert r["hits"] == expected_hits(r), (days, dip, jump, r["hits"], expected_hits(r))
                for k in seen:
                    seen[k] += r["hits"][k]
    print("hits on the sweep:", seen)
    assert seen["pinpoint"] > 0 and seen["rocket"] > 0, seen
    print("pin point / rocket: hits match the rules, and both fire: ok")


def test_downtrend_never_hits():
    rng = np.random.default_rng(5)
    r = scan(daily_from_closes(100 * np.exp(np.cumsum(rng.normal(-0.0008, 0.012, 2400)))))
    assert r is None or not any(r["hits"].values()), r and r["hits"]
    print("steady downtrend: no hits ok")


if __name__ == "__main__":
    for fn in (test_roll_matches_exact, test_pinpoint_and_rocket, test_downtrend_never_hits):
        fn()
    print("all rsi scan checks passed")
