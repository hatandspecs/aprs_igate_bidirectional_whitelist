#!/usr/bin/env python3
"""Does this station decode fewer packets when the channel is busier?

Reference transmissions are digipeater beacons sent on fixed timers. A beacon
stream is one station's direct (unrelayed) frames of one APRS type and one
length; within it, the gap between two decoded beacons is a whole number of
periods, and each period with nothing decoded is one beacon sent and missed.

For every beacon slot, decoded or missed, the covariate is the channel load
from everyone else: the fraction of the WINDOW seconds either side of the
slot during which a frame from any other sender was on the air, as decoded
here (events.csv.gz from channel_load.py).

Only gaps that fit a whole number of periods to within TOL are used, and at
most MAXK periods long, so a station switched off for hours does not count
as a run of misses. A stream is used only if it keeps time: median residual
of 5 s or less and 80% of its gaps usable. A stream whose period is
mis-estimated (an hourly beacon read as half-hourly) fails that test rather
than inventing a miss in every gap.

Usage:
  channel_load_decode.py OUTDIR      (reads OUTDIR/events.csv.gz, writes OUTDIR/slots.csv)
"""
import os
import sys

import numpy as np
import pandas as pd

STATIONS = ("WO3T-1", "W3TM-10", "W3VO-1", "N3DXC-2", "KE4MHE-10", "K3DNA", "N3SNN-3", "W3YA-1")
MIN_STREAM = 100       # decoded beacons, for a stream to be used
WINDOW = 60.0          # seconds either side of the slot
RES = 0.1              # occupancy grid, seconds
MAXK = 6               # longest gap used, in periods
TOL = 20.0             # seconds a gap may differ from a whole number of periods


def period(t):
    gaps = np.diff(t)
    p0 = np.median(gaps[gaps > 0])
    p = p0
    for _ in range(3):      # refine against gaps of several periods
        k = np.round(gaps / p)
        ok = (k >= 1) & (np.abs(gaps - k * p) < TOL)
        p = np.sum(gaps[ok]) / np.sum(k[ok])
    return p


def slots(t, p):
    """Decoded beacons plus inferred missed ones: (time, decoded)."""
    out = [(t[0], 1)]
    for a, b in zip(t, t[1:]):
        g = b - a
        k = int(round(g / p))
        if k < 1 or k > MAXK or abs(g - k * p) > TOL:
            out.append((b, -1))           # an unusable gap: restart here
            continue
        for j in range(1, k):
            out.append((a + j * p, 0))
        out.append((b, 1))
    return [(s, d if d >= 0 else 1) for s, d in out]


# Stations whose beacons run on a clock that drifts, so a single fixed period
# does not fit. W3YA-1's KPC-3+ schedules beacons on its own time-of-day clock,
# about 25% slow and wandering about 2% within a day (AGENTS.md, "W3YA-1's
# own settings"). Only its 91-byte stream is used: one beacon per period.
# Its 84-byte stream interleaves two schedules and is left out.
DRIFTING = {("W3YA-1", "!", 91)}
DRIFT_TOL = 0.03       # a gap may differ from k local periods by 3% of the gap
DRIFT_WIN = 21         # neighboring one-period gaps used for the local period


def slots_drift(t):
    """Like slots(), but against a local period: the median of nearby gaps
    that are one period long, so a slowly drifting clock still fits."""
    gaps = np.diff(t)
    p = np.median(gaps[gaps > 0])
    one = np.abs(gaps - p) < 0.1 * p
    loc = (pd.Series(np.where(one, gaps, np.nan))
           .rolling(DRIFT_WIN, center=True, min_periods=3).median().ffill().bfill().values)
    out = [(t[0], 1)]
    for a, b, lp in zip(t, t[1:], loc):
        g = b - a
        k = int(round(g / lp))
        if k < 1 or k > MAXK or abs(g - k * lp) > max(TOL, DRIFT_TOL * g):
            out.append((b, 1))            # an unusable gap: restart here
            continue
        for j in range(1, k):
            out.append((a + j * g / k, 0))
        out.append((b, 1))
    return out, p


def occupancy(ev, t0, n):
    cnt = np.zeros(n + 2, np.int32)
    i0 = np.clip(((ev["s"] - t0) / RES).astype(int), 0, n)
    i1 = np.clip(((ev["e"] - t0) / RES).astype(int), 0, n)
    np.add.at(cnt, i0, 1)
    np.add.at(cnt, i1, -1)
    busy = (np.cumsum(cnt)[:n] > 0).astype(np.float64)
    return np.concatenate([[0.0], np.cumsum(busy)])     # prefix sums


def main(out):
    ev = pd.read_csv(os.path.join(out, "events.csv.gz"), parse_dates=["t", "start", "end"])
    epoch = pd.Timestamp(0, tz="UTC")
    for col, src in (("s", "start"), ("e", "end"), ("tt", "t")):
        ev[col] = (ev[src] - epoch).dt.total_seconds()
    t0 = ev["s"].min() - WINDOW - 1
    n = int((ev["e"].max() + WINDOW + 1 - t0) / RES) + 1
    direct = ev[(ev["kind"] == "rx") & (~ev["relay"])]
    rows = []
    for st in STATIONS:
        pre = occupancy(ev[ev["sender"] != st], t0, n)
        for (dti, nb), g in direct[direct["src"] == st].groupby(["dti", "nbytes"]):
            if len(g) < MIN_STREAM:
                continue
            t = np.sort(g["tt"].values)
            if (st, dti, nb) in DRIFTING:
                sl_, p = slots_drift(t)
                for s_, dec in sl_:
                    a_ = int((s_ - WINDOW - t0) / RES)
                    b_ = int((s_ + WINDOW - t0) / RES)
                    rows.append(dict(station=st, stream=f"{st} {dti} {nb}B", period_s=round(p, 1),
                                     t=pd.Timestamp(s_, unit="s", tz="UTC"), decoded=dec,
                                     load_pct=100 * (pre[b_] - pre[a_]) / (b_ - a_),
                                     level=g["level"].median()))
                continue
            p = period(t)
            if p < 300:            # bursts, not a timed beacon
                continue
            gaps = np.diff(t)
            k = np.round(gaps / p)
            res = np.abs(gaps - k * p)
            usable = (k >= 1) & (k <= MAXK) & (res <= TOL)
            if np.median(res) > 5 or usable.mean() < 0.8:
                print(f"skipped {st} {dti} {nb}B: not on a fixed timer "
                      f"(median |residual| {np.median(res):.0f} s, {usable.mean():.0%} of gaps usable)")
                continue
            for s, dec in slots(t, p):
                a = int((s - WINDOW - t0) / RES)
                b = int((s + WINDOW - t0) / RES)
                load = (pre[b] - pre[a]) / (b - a)
                rows.append(dict(station=st, stream=f"{st} {dti} {nb}B", period_s=round(p, 1),
                                 t=pd.Timestamp(s, unit="s", tz="UTC"), decoded=dec,
                                 load_pct=100 * load, level=g["level"].median()))
    sl = pd.DataFrame(rows)
    sl.to_csv(os.path.join(out, "slots.csv"), index=False)
    summ = sl.groupby("stream").agg(period=("period_s", "first"), slots=("decoded", "size"),
                                    decoded=("decoded", "sum"), level=("level", "first"))
    summ["rate"] = (summ["decoded"] / summ["slots"]).round(3)
    print(summ.to_string())
    return sl


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
