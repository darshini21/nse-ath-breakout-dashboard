"""Long monthly history (back to 2000) so monthly and quarterly RSI(14) have enough warm-up.

Our daily history covers ~10 years, which leaves only ~40 quarterly bars: too few for a
Wilder RSI(14) to match a charting site. Upstox serves monthly candles from 2000 in one
request, so we keep that series per stock and use it for the months BEFORE our daily data
starts; from there on the monthly bars are still resampled from the daily history, so the
recent bars (and the live roll-forward) are exactly what the daily data says.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

import pandas as pd

from . import config as C
from . import upstox
from .indicators import to_monthly

MON = C.DATA / "monthly"
MON.mkdir(parents=True, exist_ok=True)
REFRESH_DAYS = 30          # the long prefix only matters for warm-up: refresh it monthly


def _path(symbol: str):
    return MON / f"{symbol}.parquet"


def load_monthly_long(symbol: str) -> pd.DataFrame | None:
    p = _path(symbol)
    if not p.exists():
        return None
    df = pd.read_parquet(p)
    df["date"] = pd.to_datetime(df["date"])
    # a few old Upstox monthly bars carry zero prices: drop them rather than poison the RSI
    return df[(df[["open", "high", "low", "close"]] > 0).all(axis=1)].reset_index(drop=True)


def update_monthly(universe: pd.DataFrame, workers: int = 3, force: bool = False):
    rows = list(universe.itertuples(index=False))
    todo = []
    for r in rows:
        p = _path(r.symbol)
        if force or not p.exists() or (time.time() - p.stat().st_mtime) > REFRESH_DAYS * 86400:
            todo.append(r)
    if not todo:
        print(f"Monthly history: all {len(rows)} stocks current.")
        return

    def one(r):
        df = upstox.monthly_candles(r.upstox_key, date(2000, 1, 1), date.today())
        if df.empty:
            return False
        df.to_parquet(_path(r.symbol), index=False)
        return True

    ok = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for f in as_completed([ex.submit(one, r) for r in todo]):
            try:
                ok += bool(f.result())
            except Exception:
                pass
    print(f"Monthly history: {ok}/{len(todo)} stocks fetched (from 2000).")


def monthly_bars(symbol: str, daily: pd.DataFrame) -> pd.DataFrame:
    """Monthly bars: long Upstox series for months before the daily data starts, then
    months resampled from the daily history."""
    dm = to_monthly(daily)
    long = load_monthly_long(symbol)
    if long is None or long.empty or dm.empty:
        return dm
    first = dm["date"].iloc[0].to_period("M")
    prefix = long[long["date"].dt.to_period("M") < first]
    if prefix.empty:
        return dm
    # only splice if both series are on the same price basis (same split/bonus adjustment)
    lp = long.assign(per=long["date"].dt.to_period("M")).set_index("per")["close"]
    dp = dm.assign(per=dm["date"].dt.to_period("M")).set_index("per")["close"]
    common = lp.index.intersection(dp.index)
    if len(common) and abs(float((lp[common] / dp[common]).median()) - 1) > 0.02:
        return dm
    return pd.concat([prefix[dm.columns], dm], ignore_index=True)
