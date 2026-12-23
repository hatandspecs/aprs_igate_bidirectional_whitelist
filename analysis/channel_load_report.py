#!/usr/bin/env python3
"""Numbers, tables and figures for the channel-load article.

Reads OUTDIR/events.csv.gz and coverage.csv (channel_load.py) and slots.csv
(channel_load_decode.py). Writes OUTDIR/report.txt and OUTDIR/fig_*.png.

Definitions used throughout:
  * Busy fraction (the article's "channel load"): the share of covered time
    during which at least one transmission decoded here was on the air.
    Computed exactly from the merged intervals, so two overlapping frames
    count once.
  * Offered load G: total airtime of decoded transmissions divided by time.
    It counts an overlap twice; the collision models are written in G.
    For random (Poisson) traffic the two are related by busy = 1 - exp(-G).

Periods (local dates, America/New_York):
  november  Nov 9 to Dec 6   KE4MHE-10 relaying to this station
  early_dec Dec 8 to Dec 16  KE4MHE-10 silent here
  now       Dec 17 to Dec 20 N3DXC-2, N3SNN-3, W3VO-1 and K3DNA back
Dec 7 is the changeover and belongs to none.

Usage:
  channel_load_report.py OUTDIR
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

TZ = "America/New_York"
PERIODS = {
    "november":  ("2026-11-09", "2026-12-06", "Nov 9 to Dec 6"),
    "early_dec": ("2026-12-08", "2026-12-16", "Dec 8 to Dec 16"),
    "now":       ("2026-12-17", "2026-12-20", "Dec 17 to Dec 20"),
}
STRONG = ("WO3T-1", "KE4MHE-10")
TAU = 0.30          # carrier-sense collision window, seconds (IK2PIH uses 0.3 s)
WINDOW = 60         # seconds either side of a beacon for its load
MAX_MEAS = 25       # highest load the measured curve is reported at

# dataviz reference palette, light mode, categorical slots in order
PAL = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
GRAY = "#8c8c8c"
INK = "#191919"
INK2 = "#666666"

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
    "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.8, "axes.axisbelow": True,
    "figure.dpi": 150, "savefig.bbox": "tight", "legend.frameon": False,
})


# Windows docs/station/OPERATIONS.md marks as not comparable for channel load or decoding:
# the 11-29 preamble and path sweeps, and the 12-18 off-rate baud test.
EXCLUDE = [("2026-11-29 16:43", "2026-11-29 18:42"), ("2026-12-18 23:32", "2026-12-19 00:33")]
EXCLUDE = [(pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")) for a, b in EXCLUDE]


def excluded(t):
    bad = np.zeros(len(t), bool)
    for a, b in EXCLUDE:
        bad |= (t >= a) & (t < b)
    return bad


def load_inputs(out):
    ev = pd.read_csv(os.path.join(out, "events.csv.gz"), parse_dates=["t", "start", "end"])
    cov = pd.read_csv(os.path.join(out, "coverage.csv"), parse_dates=["start", "end"])
    sl = pd.read_csv(os.path.join(out, "slots.csv"), parse_dates=["t"])
    rows = []                       # cut the excluded windows out of coverage
    for _, r in cov.iterrows():
        pieces = [(r["start"], r["end"])]
        for a, b in EXCLUDE:
            nxt = []
            for x, y in pieces:
                if b <= x or a >= y:
                    nxt.append((x, y))
                else:
                    if x < a:
                        nxt.append((x, a))
                    if b < y:
                        nxt.append((b, y))
            pieces = nxt
        rows += [dict(start=x, end=y) for x, y in pieces]
    cov = pd.DataFrame(rows)
    sl = sl[~excluded(sl["t"])].copy()
    ev["local_day"] = ev["t"].dt.tz_convert(TZ).dt.date.astype(str)
    sl["local_day"] = sl["t"].dt.tz_convert(TZ).dt.date.astype(str)
    return ev, cov, sl


def period_of(day):
    for k, (a, b, _) in PERIODS.items():
        if a <= day <= b:
            return k
    return None


def _measure(starts, ends, grid):
    """Length of the union of intervals before each time in grid (exact)."""
    o = np.argsort(starts)
    s, e = starts[o], ends[o]
    ms, me = [s[0]], [e[0]]
    for x, y in zip(s[1:], e[1:]):          # merge overlaps
        if x <= me[-1]:
            me[-1] = max(me[-1], y)
        else:
            ms.append(x)
            me.append(y)
    ms, me = np.array(ms), np.array(me)
    cum = np.concatenate([[0.0], np.cumsum(me - ms)])
    i = np.searchsorted(ms, grid, side="right")      # intervals starting at or before t
    full = cum[np.maximum(i - 1, 0)]
    part = np.where(i > 0, np.clip(grid - ms[np.maximum(i - 1, 0)], 0,
                                   me[np.maximum(i - 1, 0)] - ms[np.maximum(i - 1, 0)]), 0)
    return np.where(i > 0, full + part, 0.0)


def minute_busy(ev, cov, txd=None):
    """Busy fraction and offered load per covered minute, computed exactly from
    the intervals. txd re-times the preamble if given."""
    epoch = pd.Timestamp(0, tz="UTC")
    end = (ev["end"] - epoch).dt.total_seconds().values
    air = ev["air_s"].values if txd is None else (ev["data_s"].values + txd + 0.03)
    start = end - air
    t0 = np.floor(start.min() / 60) * 60
    m = int((end.max() - t0) // 60)
    grid = t0 + 60 * np.arange(m + 1)
    busy = np.diff(_measure(start, end, grid)) / 60
    # offered: total airtime inside each minute, overlaps counted twice
    o_s = np.sort(start)
    o_e = np.sort(end)
    def total_before(t):
        n_started = np.searchsorted(o_s, t, side="right")
        n_ended = np.searchsorted(o_e, t, side="right")
        cs = np.concatenate([[0.0], np.cumsum(o_s)])
        ce = np.concatenate([[0.0], np.cumsum(o_e)])
        # sum over started of (min(t, e) - s) = sum(ended e) + (started - ended) * t - sum(started s)
        return ce[n_ended] + (n_started - n_ended) * t - cs[n_started]
    offered = np.diff(total_before(grid)) / 60
    idx = pd.to_datetime(grid[:-1], unit="s", utc=True)
    df = pd.DataFrame({"busy": 100 * busy, "offered": 100 * offered}, index=idx)
    keep = np.zeros(m, bool)
    for _, r in cov.iterrows():        # whole minutes inside a covered stretch only
        keep |= (idx >= r["start"].ceil("min")) & (idx + pd.Timedelta(minutes=1) <= r["end"])
    df = df[keep]
    df["local_day"] = df.index.tz_convert(TZ).date.astype(str)
    df["period"] = df["local_day"].map(period_of)
    df["hour"] = df.index.tz_convert(TZ).hour
    return df


def wilson(k, n, z=1.96):
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


# ---- collision models, in offered load G ---------------------------------
def g_from_busy(b):
    return -np.log(1 - b)


def p_aloha(g):
    """Pure ALOHA, equal-length frames: no other start within one frame time
    either side of mine, P = exp(-2G)."""
    return np.exp(-2 * g)


def p_csma(g, a):
    """1-persistent unslotted CSMA (Kleinrock and Tobagi 1975): throughput S
    divided by offered load G is the share of transmissions that succeed."""
    g = np.asarray(g, float)
    num = g * (1 + g + a * g * (1 + g + a * g / 2)) * np.exp(-g * (1 + 2 * a))
    den = g * (1 + 2 * a) - (1 - np.exp(-a * g)) + (1 + a * g) * np.exp(-g * (1 + a))
    with np.errstate(invalid="ignore", divide="ignore"):
        p = num / den / g
    return np.where(g == 0, 1.0, p)


OWN = "KD3CCO-10"
DIGIS = ("WO3T-1", "W3YA-1", "KE4MHE-10")


def own_beacons(ev):
    """Routine position beacons from this station (path WIDE1-1, '!' report,
    71 to 73 bytes), the load around each from every other station's frames,
    and whether a digipeater's relay of it was decoded within 10 s."""
    epoch = pd.Timestamp(0, tz="UTC")
    b = ev[(ev["kind"] == "tx") & (ev["src"] == OWN) & (ev["sender"] == OWN) & (ev["dti"] == "!")
           & (ev["path"] == "WIDE1-1") & ev["nbytes"].between(71, 73)].copy()
    t = (b["end"] - epoch).dt.total_seconds().values
    o = ev[ev["src"] != OWN]
    oe = (o["end"] - epoch).dt.total_seconds().values
    os_ = oe - o["air_s"].values
    m = _measure(os_, oe, np.concatenate([t - WINDOW, t + WINDOW]))
    b["load"] = 100 * (m[len(t):] - m[:len(t)]) / (2 * WINDOW)
    r = ev[(ev["kind"] == "rx") & (ev["src"] == OWN) & ev["relay"]]
    rt = (r["end"] - epoch).dt.total_seconds().values
    rs = r["sender"].values
    o2 = np.argsort(rt)
    rt, rs = rt[o2], rs[o2]
    lo = np.searchsorted(rt, t, side="right")
    hi = np.searchsorted(rt, t + 10, side="right")
    heard = [set(rs[i:j]) for i, j in zip(lo, hi)]
    b["any"] = [int(len(h) > 0) for h in heard]
    for d in DIGIS:
        b[d.replace("-", "_")] = [int(d in h) for h in heard]
    b["hour"] = b["t"].dt.tz_convert(TZ).dt.hour
    b["period"] = b["local_day"].map(period_of)
    return b


def mobile_sources(ev, kmh=10, share=0.10, at_least=3):
    """Stations that moved: of their own decoded position reports (third-party
    '}' frames excluded, since those carry someone else's position), at least
    `share` and at least `at_least` reports show `kmh` km/h or more. These are
    the stations that can use SmartBeaconing; fixed stations cannot."""
    pos = ev[(ev["kind"] == "rx") & ev["kmh"].notna() & (ev["dti"] != "}")]
    g = pos.groupby("src")["kmh"].agg(n="size", mv=lambda v: (v >= kmh).sum())
    return set(g[(g["mv"] >= at_least) & (g["mv"] / g["n"] >= share)].index), set(g.index)


def main(out):
    ev, cov, sl = load_inputs(out)
    rep = []
    say = rep.append

    # ---- airtime ------------------------------------------------------------
    rx = ev[ev["kind"] == "rx"]
    say("== Airtime of one transmission")
    say(f"frames decoded {len(rx):,}, sent {int((ev['kind'] == 'tx').sum()):,}")
    say(f"bytes: median {rx['nbytes'].median():.0f}, mean {rx['nbytes'].mean():.1f}; "
        f"airtime median {rx['air_s'].median():.3f} s, mean {rx['air_s'].mean():.3f} s")
    stuff = (rx["bits"] - 8 * rx["nbytes"] - 8) / (8 * rx["nbytes"])
    say(f"bit stuffing adds {100 * stuff.mean():.2f}% on average")
    say(f"relayed share of frames decoded: {100 * rx['relay'].mean():.1f}%")
    ex = rx[rx["nbytes"] == int(rx["nbytes"].median())].iloc[0]
    say(f"worked example: {ex['nbytes']} B frame, {ex['bits']} bits, data {ex['data_s']:.3f} s, "
        f"total {ex['air_s']:.3f} s with 0.30 s preamble and 0.03 s tail")
    mean_air = rx["air_s"].mean()

    # ---- load -----------------------------------------------------------------
    mb = minute_busy(ev, cov)
    say("\n== Busy fraction per period (whole covered minutes)")
    for k, (_, _, lab) in PERIODS.items():
        x = mb[mb["period"] == k]
        q = x["busy"].quantile([0.5, 0.9, 0.99])
        say(f"{k:10s} {lab:17s} minutes {len(x):6d}  busy mean {x['busy'].mean():5.2f}%  "
            f"offered {x['offered'].mean():5.2f}%  median minute {q[0.5]:5.2f}  "
            f"p90 {q[0.9]:5.2f}  p99 {q[0.99]:5.2f}  max {x['busy'].max():5.1f}  "
            f"minutes >=20%: {(x['busy'] >= 20).mean() * 100:.2f}%")
    say("busy mean by period, preamble 0.15 / 0.30 / 0.45 s:")
    for txd in (0.15, 0.45):
        mt = minute_busy(ev, cov, txd)
        say(f"  txd {txd}: " + ", ".join(f"{k} {mt[mt['period'] == k]['busy'].mean():.2f}%"
                                          for k in PERIODS))
    hours = mb.groupby(["period", "hour"])["busy"].mean().unstack(0)
    say("hour of day (local), busy mean:\n" + hours.round(1).to_string())

    # frames per day and contributors
    ev["period"] = ev["local_day"].map(period_of)
    say("\n== Contributors, share of offered load (percentage points of airtime)")
    for k in PERIODS:
        x = ev[(ev["period"] == k) & ~excluded(ev["t"])]
        secs = mb[mb["period"] == k].shape[0] * 60
        s = (x.groupby("sender")["air_s"].sum() / secs * 100).sort_values(ascending=False)
        say(f"{k}: frames/day {len(x) / (secs / 86400):,.0f}; " +
            ", ".join(f"{i} {v:.2f}" for i, v in s.head(6).items()) +
            f"; rest {s.iloc[6:].sum():.2f}")

    # busiest hours: whole clock hours with at least 55 covered minutes
    hr = mb.groupby(mb.index.floor("h")).agg(busy=("busy", "mean"), n=("busy", "size"),
                                              period=("period", "first"))
    hr = hr[hr["n"] >= 55]
    say("\n== Clock hours (55+ covered minutes)")
    for k in PERIODS:
        x = hr[hr["period"] == k]["busy"]
        say(f"{k:10s} hours {len(x):4d}  busiest {x.max():5.2f}% at "
            f"{x.idxmax().tz_convert(TZ):%b %d %H:00}  p95 {x.quantile(0.95):5.2f}%  "
            f"hours >=10%: {int((x >= 10).sum())}  >=15%: {int((x >= 15).sum())}")

    # moving stations (SmartBeaconing-capable) and their share
    mob, possrc = mobile_sources(ev)
    ev["mob"] = ev["src"].isin(mob)
    say(f"\n== Moving stations: {len(mob)} of {len(possrc)} stations with decoded positions")
    rx2 = ev[(ev["kind"] == "rx") & ~excluded(ev["t"])].copy()
    rx2["slot"] = rx2["t"].dt.floor("30s")
    for k in PERIODS:
        x = ev[(ev["period"] == k) & ~excluded(ev["t"])]
        secs = mb[mb["period"] == k].shape[0] * 60
        ps = set(x[(x["kind"] == "rx") & x["kmh"].notna() & (x["dti"] != "}")]["src"])
        orig = rx2[rx2["period"] == k].drop_duplicates(["src", "slot"])
        say(f"{k:10s} position stations {len(ps)}, moved {len(ps & mob)} ({100 * len(ps & mob) / len(ps):.0f}%); "
            f"share of transmissions {100 * orig['mob'].mean():.1f}%; share of airtime "
            f"{100 * x[x['mob']]['air_s'].sum() / x['air_s'].sum():.1f}% "
            f"({100 * x[x['mob']]['air_s'].sum() / secs:.2f} of {100 * x['air_s'].sum() / secs:.2f} points)")
    hourly = {}
    for k in PERIODS:
        x = ev[(ev["period"] == k) & ~excluded(ev["t"])]
        hrs = mb[mb["period"] == k].groupby("hour").size() / 60      # covered hours per clock hour
        cat = np.where(x["src"].str.startswith("SANTA"), "santa", np.where(x["mob"], "moving", "fixed"))
        h = x.groupby([x["t"].dt.tz_convert(TZ).dt.hour, cat])["air_s"].sum().unstack(fill_value=0)
        h = h.div(hrs * 3600, axis=0) * 100
        hourly[k] = h
        secs = mb[mb["period"] == k].shape[0] * 60
        ns = x[x["mob"] & ~x["src"].str.startswith("SANTA")]["air_s"].sum()
        say(f"{k:10s} moving stations other than the Santa trackers: {100 * ns / secs:.2f} points, "
            f"{100 * ns / x['air_s'].sum():.1f}% of airtime")
        say(f"{k:10s} moving-station load by local hour (points, Santa trackers excluded): " +
            " ".join(f"{i}:{v:.1f}" for i, v in h.get("moving", pd.Series(dtype=float)).items()))

    # ---- decode against load -----------------------------------------------
    say("\n== Decode rate of timed beacons against load (±60 s around each slot)")
    sl["period"] = sl["local_day"].map(period_of)
    sl["bin"] = np.minimum(sl["load_pct"] // 5 * 5, 25).astype(int)
    bins = []
    for st in STRONG + ("W3YA-1", "W3TM-10", "N3DXC-2"):
        x = sl[sl["station"] == st]
        for b, g in x.groupby("bin"):
            lo, hi = wilson(g["decoded"].sum(), len(g))
            bins.append(dict(station=st, bin=b, n=len(g), k=int(g["decoded"].sum()),
                             rate=g["decoded"].mean(), lo=lo, hi=hi))
    bins = pd.DataFrame(bins)
    say(bins.assign(rate=lambda d: (100 * d.rate).round(1), lo=lambda d: (100 * d.lo).round(1),
                    hi=lambda d: (100 * d.hi).round(1)).to_string(index=False))

    fits = {}
    for name, sub in [("strong", sl[sl["station"].isin(STRONG)])] + \
                     [(s, sl[sl["station"] == s]) for s in STRONG + ("W3YA-1", "W3TM-10", "N3DXC-2")]:
        f = "decoded ~ load_pct + C(stream)" if sub["stream"].nunique() > 1 else "decoded ~ load_pct"
        m = smf.logit(f, sub).fit(disp=0, cov_type="cluster",
                                  cov_kwds={"groups": pd.factorize(sub["local_day"])[0]})
        b, (lo, hi) = m.params["load_pct"], m.conf_int().loc["load_pct"]
        fits[name] = (m, b, lo, hi)
        say(f"{name:10s} slots {len(sub):6d} decoded {int(sub['decoded'].sum()):6d} "
            f"({100 * sub['decoded'].mean():.1f}%), odds ratio per +5 points "
            f"{np.exp(5 * b):.3f} (95% {np.exp(5 * lo):.3f} to {np.exp(5 * hi):.3f}), p {m.pvalues['load_pct']:.3g}, "
            f"days {sub['local_day'].nunique()}")

    say("\nWO3T-1 by period (the load halved after Dec 7):")
    w = sl[sl["station"] == "WO3T-1"]
    per = {}
    for k in PERIODS:
        g = w[w["period"] == k]
        lo, hi = wilson(g["decoded"].sum(), len(g))
        per[k] = (int(g["decoded"].sum()), len(g))
        say(f"  {k:10s} {int(g['decoded'].sum())}/{len(g)} = {100 * g['decoded'].mean():.2f}% "
            f"(95% {100 * lo:.2f} to {100 * hi:.2f}), mean load around slots {g['load_pct'].mean():.1f}%")
    (k1, n1), (k2, n2) = per["november"], per["early_dec"]
    _, pf = stats.fisher_exact([[k1, n1 - k1], [k2, n2 - k2]])
    say(f"  november vs early_dec: Fisher exact p {pf:.3g}; misses {n1 - k1} of {n1} vs {n2 - k2} of {n2}")

    # measured decode curve for strong stations: logistic in load, intercept
    # set so the curve passes through the observed rate at the observed mean
    # load, slope from the fit, interval from a day-cluster bootstrap
    s = sl[sl["station"].isin(STRONG)].copy()
    base = s["decoded"].mean()
    xbar = s["load_pct"].mean()
    days = s["local_day"].unique()
    rng = np.random.default_rng(20261220)
    boot = []
    by_day = {d: g for d, g in s.groupby("local_day")}
    for _ in range(400):
        pick = rng.choice(days, len(days), replace=True)
        bs = pd.concat([by_day[d] for d in pick])
        try:
            mm = smf.logit("decoded ~ load_pct + C(stream)", bs).fit(disp=0)
            boot.append(mm.params["load_pct"])
        except Exception:
            continue
    boot = np.array(boot)
    bl, bh = np.percentile(boot, [2.5, 97.5])
    bhat = fits["strong"][1]
    say(f"\nstrong-station slope per point of load: {bhat:.4f}, day-bootstrap 95% {bl:.4f} to {bh:.4f} "
        f"({len(boot)} resamples)")
    say(f"99.9th percentile of load around strong slots: {s['load_pct'].quantile(0.999):.1f}%; "
        f"slots above 25%: {int((s['load_pct'] > 25).sum())}")

    def measured(level, slope):
        lb = np.log(base / (1 - base))
        return 1 / (1 + np.exp(-(lb + slope * (np.asarray(level, float) - xbar))))

    # ---- own beacons into the digipeaters -------------------------------------
    ob = own_beacons(ev)
    ob = ob[ob["period"].notna() & ~excluded(ob["t"])].copy()
    ob["bin"] = np.minimum(ob["load"] // 5 * 5, 20).astype(int)
    say(f"\n== Own beacons relayed by a digipeater within 10 s, against load (±{WINDOW} s, other stations only)")
    say(f"beacons {len(ob)}, days {ob['local_day'].nunique()}, by period: "
        + ", ".join(f"{k} {int((ob['period'] == k).sum())}" for k in PERIODS))
    obins = []
    for b_, g in ob.groupby("bin"):
        row = dict(bin=b_, n=len(g))
        for c in ("any",) + tuple(d.replace("-", "_") for d in DIGIS):
            lo, hi = wilson(g[c].sum(), len(g))
            row[c], row[c + "_lo"], row[c + "_hi"] = g[c].mean(), lo, hi
        obins.append(row)
    obins = pd.DataFrame(obins)
    say(obins[["bin", "n", "any", "WO3T_1", "W3YA_1", "KE4MHE_10"]].assign(
        **{c: lambda d, c=c: (100 * d[c]).round(1) for c in ("any", "WO3T_1", "W3YA_1", "KE4MHE_10")}
    ).to_string(index=False))
    grp = pd.factorize(ob["local_day"])[0]
    for y in ("any", "WO3T_1", "W3YA_1"):
        for lab, rhs in (("load only", "load"), ("+ day", "load + C(local_day)"),
                         ("+ hour", "load + C(hour)"), ("+ day + hour", "load + C(local_day) + C(hour)")):
            try:
                m = smf.logit(f"{y} ~ {rhs}", ob).fit(disp=0, cov_type="cluster", cov_kwds={"groups": grp},
                                                     maxiter=200)
                b_, (lo, hi) = m.params["load"], m.conf_int().loc["load"]
                say(f"  {y:7s} {lab:13s} odds ratio per +5 points {np.exp(5 * b_):.3f} "
                    f"(95% {np.exp(5 * lo):.3f} to {np.exp(5 * hi):.3f}), p {m.pvalues['load']:.3g}")
            except Exception as e:
                say(f"  {y:7s} {lab:13s} fit failed: {e}")

    # own-beacon relay steps from now, day + hour model for "any"
    m = smf.logit("any ~ load + C(local_day) + C(hour)", ob).fit(
        disp=0, cov_type="cluster", cov_kwds={"groups": grp}, maxiter=200)
    ob_b, (ob_lo, ob_hi) = m.params["load"], m.conf_int().loc["load"]
    ob_base, ob_x = ob["any"].mean(), ob["load"].mean()
    def relay(L, b_):
        return 1 / (1 + np.exp(-(np.log(ob_base / (1 - ob_base)) + b_ * (L - ob_x))))
    now_b = mb[mb["period"] == "now"]["busy"].mean()
    say(f"own beacons relayed, overall {100 * ob_base:.1f}% at mean load {ob_x:.1f}%; "
        f"steps of 5 points from now ({now_b:.2f}%), day + hour model:")
    for k in range(-1, 4):
        L = now_b + 5 * k
        d = [100 * (relay(L, x) - relay(now_b, x)) for x in (ob_b, ob_lo, ob_hi)]
        say(f"  load {L:5.2f}%  relayed {100 * relay(L, ob_b):.1f}%  change {d[0]:+.1f} "
            f"(95% {min(d[1:]):+.1f} to {max(d[1:]):+.1f})")

    # ---- scenario table, steps of 5 points from the current load ------------
    a = TAU / mean_air
    a_fast = 0.10 / mean_air
    now_busy = mb[mb["period"] == "now"]["busy"].mean()
    nov_busy = mb[mb["period"] == "november"]["busy"].mean()
    say(f"\n== Scenarios (collision window a = {TAU} / {mean_air:.3f} = {a:.3f}; fast a = {a_fast:.3f})")
    say(f"current busy (now) {now_busy:.2f}%, november {nov_busy:.2f}%")
    # steps of 5 points from now (about one KE4MHE-10's worth of load each),
    # plus the loads this channel actually carried
    ed_busy = mb[mb["period"] == "early_dec"]["busy"].mean()
    marks = {now_busy: "now", ed_busy: "early_dec", nov_busy: "november"}
    levels = sorted(set([0.0, ed_busy, nov_busy] + [now_busy + 5 * k for k in range(-1, 10)]))
    rows = []
    for L in levels:
        g = g_from_busy(L / 100)
        r = dict(load=L, mark=marks.get(L, ""), sec_per_min=0.6 * L, G=100 * g,
                 aloha=100 * p_aloha(g), csma=100 * p_csma(g, a), csma_fast=100 * p_csma(g, a_fast))
        if L <= MAX_MEAS + 1:
            r.update(meas=100 * measured(L, bhat), meas_lo=100 * min(measured(L, bl), measured(L, bh)),
                     meas_hi=100 * max(measured(L, bl), measured(L, bh)))
        if L <= 21:
            r.update(relay=100 * relay(L, ob_b))
        rows.append(r)
    tab = pd.DataFrame(rows)
    for c in ("aloha", "csma", "csma_fast", "meas", "meas_lo", "meas_hi", "relay"):
        tab[f"lost_{c}"] = 100 - tab[c]
    now = tab[tab["mark"] == "now"].iloc[0]
    for c in ("aloha", "csma", "csma_fast", "meas"):
        tab[f"d_{c}"] = tab[c] - now[c]
    # interval of the change from now: the slope's bootstrap range
    d_meas = []
    for L in tab["load"]:
        if L <= MAX_MEAS + 1:
            v = [100 * (measured(L, sb) - measured(now_busy, sb)) for sb in boot]
            d_meas.append(np.percentile(v, [2.5, 97.5]))
        else:
            d_meas.append([np.nan, np.nan])
    tab["d_meas_lo"], tab["d_meas_hi"] = np.array(d_meas).T
    say(tab.round(2).to_string(index=False))
    say("relative steps of the current load (x0.75 ... x1.25):")
    for f in (0.75, 0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15, 1.2, 1.25):
        L = now_busy * f
        g = g_from_busy(L / 100)
        say(f"  x{f:.2f}: load {L:.2f}%  aloha {100 * p_aloha(g):.2f}  csma {100 * p_csma(g, a):.2f}"
            f"  csma_fast {100 * p_csma(g, a_fast):.2f}")
    # the two loads actually observed, side by side
    for k in PERIODS:
        L = mb[mb["period"] == k]["busy"].mean()
        g = g_from_busy(L / 100)
        say(f"  {k:10s} {L:5.2f}%  aloha {100 * p_aloha(g):.2f}  csma {100 * p_csma(g, a):.2f}"
            f"  csma_fast {100 * p_csma(g, a_fast):.2f}")
    tab.to_csv(os.path.join(out, "scenario.csv"), index=False)

    with open(os.path.join(out, "report.txt"), "w") as fh:
        fh.write("\n".join(rep) + "\n")
    print("\n".join(rep))

    figures(out, ev, mb, bins, tab, now_busy, nov_busy, obins, a, hourly)


def figures(out, ev, mb, bins, tab, now_busy, nov_busy, obins, a, hourly):
    # 1. daily offered load, stacked by the transmitter that put it on the air
    daily = ev[ev["local_day"].between("2026-11-09", "2026-12-19")]
    who = ["KE4MHE-10", "WO3T-1", "W3YA-1", "N3DXC-2", "KD3CCO-10"]
    daily = daily.assign(w=np.where(daily["sender"].isin(who), daily["sender"], "Everyone else"))
    cover = mb.groupby("local_day").size() * 60
    piv = daily.pivot_table(index="local_day", columns="w", values="air_s", aggfunc="sum").fillna(0)
    piv = piv.div(cover.reindex(piv.index), axis=0) * 100
    order = who + ["Everyone else"]
    labels = {"KD3CCO-10": "My iGate (KD3CCO-10)"}
    fig, ax = plt.subplots(figsize=(9, 4.2))
    x = pd.to_datetime(piv.index)
    bottom = np.zeros(len(piv))
    cols = PAL[:5] + [GRAY]
    for wname, col in zip(order, cols):
        v = piv.get(wname, pd.Series(0, index=piv.index)).values
        ax.bar(x, v, bottom=bottom, width=0.8, color=col, edgecolor="white", linewidth=0.6,
               label=labels.get(wname, wname))
        bottom += v
    ax.set_ylabel("Share of the day the channel carried\ndecoded transmissions (%)")
    ax.set_xlabel("Day (local, 2026)")
    ax.legend(ncol=3, loc="upper right", fontsize=8.5)
    ax.set_ylim(0, 17)
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b %-d"))
    fig.savefig(os.path.join(out, "fig_daily_load.png"))
    plt.close(fig)

    # 2. distribution of per-minute load, one panel per period
    fig, axes = plt.subplots(3, 1, figsize=(8, 6), sharex=True, sharey=True)
    edges = np.arange(0, 31, 2)
    for ax, (k, (_, _, lab)), col in zip(axes, PERIODS.items(), ["#4a5a6a"] * 3):
        v = mb[mb["period"] == k]["busy"]
        w = np.ones(len(v)) / len(v) * 100
        ax.hist(v.clip(upper=29.9), bins=edges, weights=w, color=col, edgecolor="white", linewidth=0.6)
        ax.axvline(v.mean(), color=INK, lw=1, ls="--")
        ax.text(0.99, 0.85, f"{lab}: {len(v):,} minutes, mean {v.mean():.1f}%, busiest {v.max():.0f}%",
                transform=ax.transAxes, ha="right", color=INK, fontsize=9)
        ax.set_ylabel("Minutes (%)")
    axes[-1].set_xlabel("Load in one minute: share of the minute with a decoded transmission on the air (%)\n"
                        "(minutes above 30% are counted in the last bar)")
    fig.savefig(os.path.join(out, "fig_minute_load.png"))
    plt.close(fig)

    # 3. decode rate against load, the four digipeaters with timed beacons,
    # nearest first (km from the FN10cs grid-square center)
    near = [("W3TM-10", 5.7, PAL[5]), ("W3YA-1", 10.3, PAL[2]),
            ("WO3T-1", 41.9, PAL[1]), ("KE4MHE-10", 56.4, PAL[0])]
    fig, axes = plt.subplots(2, 2, figsize=(10, 7.4), sharey=True, sharex=True)
    lv = np.linspace(0, 30, 61)
    for ax, (st, km, col) in zip(axes.flat, near):
        b = bins[bins["station"] == st]
        x = b["bin"] + 2.5
        ax.errorbar(x, 100 * b["rate"], yerr=[100 * (b["rate"] - b["lo"]), 100 * (b["hi"] - b["rate"])],
                    fmt="o", color=col, ms=6, capsize=3, lw=1.2, label="Measured")
        for xi, (_, r) in zip(x, b.iterrows()):
            ax.text(xi, 2, f"n={r['n']:,}", ha="center", va="bottom", fontsize=7, color=INK2)
        p0 = b.iloc[0]["rate"]
        g = g_from_busy(lv / 100)
        ax.plot(lv, 100 * p0 * p_aloha(g), color=INK, lw=1.4, ls=":", label="Model: cannot hear each other")
        ax.plot(lv, 100 * p0 * p_csma(g, a), color=INK2, lw=1.4, ls="--", label="Model: listen first (0.3 s)")
        ax.set_title(f"{st}, {km:.0f} km away", color=INK, fontsize=10)
        ax.set_xlim(0, 30)
        ax.set_ylim(0, 103)
    for ax in axes[1]:
        ax.set_xlabel("Load in the 2 minutes around the beacon (%)")
    for ax in axes[:, 0]:
        ax.set_ylabel("Beacons decoded (%)")
    fig.legend(*axes[0, 0].get_legend_handles_labels(), loc="lower center", ncol=3, fontsize=8.5,
               bbox_to_anchor=(0.5, -0.03))
    fig.savefig(os.path.join(out, "fig_decode_vs_load.png"))
    plt.close(fig)

    # 4. scenarios: packets lost out of 100, steps of 5 points from now
    ed_busy = mb[mb["period"] == "early_dec"]["busy"].mean()
    fig, ax = plt.subplots(figsize=(8.5, 4.6))
    ax.plot(tab["load"], tab["lost_aloha"], color=INK, lw=1.8, ls=":", marker="o", ms=4,
            label="Model: stations cannot hear each other")
    ax.plot(tab["load"], tab["lost_csma"], color=INK2, lw=1.8, ls="--", marker="o", ms=4,
            label="Model: stations listen first (0.3 s)")
    ax.plot(tab["load"], tab["lost_csma_fast"], color=GRAY, lw=1.8, ls="-.", marker="o", ms=4,
            label="Model: stations listen first (0.1 s)")
    obs = tab["meas"].notna()
    ax.fill_between(tab["load"][obs], tab["lost_meas_hi"][obs], tab["lost_meas_lo"][obs],
                    color=PAL[5], alpha=0.25, lw=0)
    ax.plot(tab["load"][obs], tab["lost_meas"][obs], color=PAL[5], lw=2, marker="o", ms=4,
            label="Measured: WO3T-1 and KE4MHE-10 into my receiver (band: 95% interval)")
    ax.axvspan(MAX_MEAS + 1, 56, color="#f2f2f2", lw=0, zorder=0)
    ax.text(MAX_MEAS + 1.8, 72, "Too rare here to measure", color=INK2, fontsize=8.5)
    for L, lab in ((ed_busy, "Early Dec"), (now_busy, "Now"), (nov_busy, "November")):
        ax.axvline(L, color=INK2, lw=0.8, ls="-", zorder=1)
        ax.text(L + 0.3, 66 if lab != "Now" else 60, f"{lab}\n{L:.1f}%", color=INK, fontsize=8, va="bottom")
    ax.set_xlabel("Channel load: share of time a packet is on the air (%)")
    ax.set_ylabel("Packets lost out of 100")
    ax.set_xticks(range(0, 56, 5))
    ax.set_xlim(-1, 56)
    ax.set_ylim(0, 80)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.15), fontsize=8.5, ncol=2)
    fig.savefig(os.path.join(out, "fig_scenarios.png"))
    plt.close(fig)

    # 6. load by hour of day, moving stations against everything else
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
    for ax, k in zip(axes, ("november", "now")):
        h = hourly[k].reindex(range(24), fill_value=0)
        z = pd.Series(0.0, index=h.index)
        rest, mv, sa = h.get("fixed", z), h.get("moving", z), h.get("santa", z)
        ax.bar(h.index, rest, color="#4a5a6a", width=0.8, edgecolor="white", linewidth=0.6,
               label="Fixed stations")
        ax.bar(h.index, mv, bottom=rest, color=PAL[3], width=0.8, edgecolor="white", linewidth=0.6,
               label="Stations seen moving")
        ax.bar(h.index, sa, bottom=rest + mv, color=PAL[5], width=0.8, edgecolor="white", linewidth=0.6,
               label="Santa tracker tests")
        ax.set_title(PERIODS[k][2], color=INK, fontsize=10)
        ax.set_xlabel("Hour of day (local)")
        ax.set_xticks(range(0, 24, 3))
    axes[0].set_ylabel("Load in that hour (%)")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=3, fontsize=8.5,
               bbox_to_anchor=(0.5, -0.12))
    fig.savefig(os.path.join(out, "fig_hourly_mobile.png"))
    plt.close(fig)

    # 5. own beacons relayed by a digipeater, against load
    fig, ax = plt.subplots(figsize=(8, 4.2))
    x = obins["bin"] + 2.5
    for (c, lab), col, dx in zip((("any", "Any digipeater"), ("W3YA_1", "W3YA-1"), ("WO3T_1", "WO3T-1")),
                                 (INK, PAL[2], PAL[1]), (-0.4, 0, 0.4)):
        ax.errorbar(x + dx, 100 * obins[c], yerr=[100 * (obins[c] - obins[c + "_lo"]),
                                                   100 * (obins[c + "_hi"] - obins[c])],
                    fmt="o-", color=col, ms=6, capsize=3, lw=1.4, label=lab)
    for xi, n in zip(x, obins["n"]):
        ax.text(xi, 3, f"n={n:,}", ha="center", fontsize=8, color=INK2)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{b}-{b + 5}" if b < 20 else "20+" for b in obins["bin"]])
    ax.set_xlabel("Load from other stations in the 2 minutes around the beacon (%)")
    ax.set_ylabel("Own beacons relayed (%)")
    ax.set_ylim(0, 100)
    ax.legend(loc="upper right", fontsize=8.5, ncol=3)
    fig.savefig(os.path.join(out, "fig_own_relayed.png"))
    plt.close(fig)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
