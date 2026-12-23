#!/usr/bin/env python3
"""What W3YA-1's own transmissions say about its TNC, read from my receiver.

Written for `hamradio-source/_articles/w3ya-kpc3-clock-and-deviation-2026-12.md`
after the digipeater's manager sent the KPC-3+ settings on 2026-12-18.
Reads Dire Wolf console logs (the `frames-*.log.gz` archive chunks); transmits
nothing.

  1. Beacon period. W3YA-1 is configured for a position beacon every 10
     minutes (LT1 and LT2 every 30, offset 10; LT3 and LT4 hourly). Single-slot
     gaps between consecutive beacons measure its clock. K3DNA (same APN391
     firmware) and WO3T-1 are the controls.
  2. Copy rate. Gaps are rounded to whole slots, so slots = beacons heard +
     beacons missed. The same rule is applied to WO3T-1's hourly ID beacon and
     its 30-minute WIDE2-1 position beacon.
  3. Runs of consecutive misses against what independent misses would give.
  4. Audio level and mark/space ratio per digipeater, from Dire Wolf's
     "audio level = L(M/S)" line ahead of each frame.
  5. Daily clock stretch against daily copy rate, with channel load and
     temperature (N3DXC's weather station) as candidate common causes.
  6. Beacon regularity for every digipeater: each distinct beacon a station
     sends itself, heard direct, with at least 40 copies. Its period is the
     median of the gaps within 10% of the most common gap; a gap is "on the
     grid" when it lies within 2% of the period (at least 0.15 min) of a
     whole multiple of it. The figure takes, per digipeater, the stream with
     the most copies among those at least 90% on the grid, or the best
     available when none is. If the most common gap is a multiple of the
     period (two beacons interleaved), the period is divided by 2, 3 or 4,
     never below the shortest gap seen. W3YA-1's panel uses its no-path
     beacon, the one its settings schedule every 10 minutes.
  7. The beacon train as a clock signal (W3YA-1 against three controls):
     the full autocorrelogram (every pair of copies, not only neighbors); the
     width of each autocorrelogram peak against its lag, pooled and within a
     day, which says what kind of noise the clock has; the serial correlation
     of successive one-slot gaps; per-day periods by epoch folding (Rayleigh
     test) and least squares, and the observed-minus-calculated (O-C) timing
     residuals they leave; and gap length against channel load.

Usage:
  w3ya_kpc_health.py FRAMES OUTDIR [MAPDIR]
FRAMES holds frames-*.log.gz. OUTDIR gets the figures. MAPDIR, if given, gets
the folium map (needs folium: the analysis env in environment-analysis.yml).
Timestamps are the log's local time (EST); "day" means a local calendar day.
"""
import collections
import datetime as dt
import glob
import gzip
import math
import os
import re
import statistics as st
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import pearsonr, rankdata, spearmanr

FIRST_DAY, LAST_DAY = "2026-11-09", "2026-12-16"   # full local days in the archive
# My receive audio gain changed at 2026-12-09 02:24 UTC (21:24 EST on 12-08,
# docs/station/OPERATIONS.md). Audio levels are compared only before it, inside one gain
# window; counts and timing use the whole span.
LEVEL_END = dt.datetime(2026, 12, 8, 21, 24)

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"

STATION = (40.7708, -77.7917)        # my iGate, grid-square center
POS = {                              # from each digipeater's own beacon
    "W3YA-1": (40.7173, -77.8922), "K3DNA": (40.5383, -77.7506),
    "WO3T-1": (40.4967, -78.1320), "KE4MHE-10": (41.1995, -77.4315),
    "W3VO-1": (40.5680, -78.4448), "N3SNN-3": (41.3883, -78.1263),
    "N3DXC-2": (40.7968, -78.9695), "W3TM-10": (40.798, -77.849),
}
FIRMWARE = {"W3YA-1": "KPC-3+ APN391", "K3DNA": "KPC-3+ APN391",
            "WO3T-1": "UIDIGI 1.9 ROM", "W3VO-1": "UIDIGI 1.9 ROM",
            "KE4MHE-10": "PLXDigi", "N3SNN-3": "PLXDigi", "N3DXC-2": "PLXDigi",
            "W3TM-10": "other"}

FRAME = re.compile(r'^\[(\S+) (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)[^\]]*\] (\S+?)>([^:]*):(.*)$')
LEVEL = re.compile(r'^(Digipeater )?(\S+) audio level = (\d+)\((\d+)/(\d+)\)')
WX = re.compile(r'_\d{3}/\d{3}g\d{3}t(-?\d{2,3})')


def km(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    c = (math.sin(p1) * math.sin(p2)
         + math.cos(p1) * math.cos(p2) * math.cos(math.radians(b[1] - a[1])))
    return 6371.0 * math.acos(min(1.0, c))


def load(frames_dir):
    """Every decoded frame once, with the audio-level line that preceded it."""
    seen, rows = set(), []
    for f in sorted(glob.glob(os.path.join(frames_dir, "*.log.gz"))):
        pend = None
        for line in gzip.open(f, "rt", encoding="latin-1", errors="replace"):
            m = LEVEL.match(line)
            if m:
                pend = (m.group(2), int(m.group(3)), int(m.group(4)), int(m.group(5)), bool(m.group(1)))
                continue
            m = FRAME.match(line)
            if not m:
                continue
            chan, t, src, path, info = m.groups()
            if chan.startswith("0L"):            # my own transmissions
                pend = None
                continue
            key = (t, src, path, info)
            if key in seen:
                pend = None
                continue
            seen.add(key)
            rows.append(dict(T=dt.datetime.fromisoformat(t), src=src, path=path, info=info, lvl=pend))
            pend = None
    rows.sort(key=lambda r: r["T"])
    return [r for r in rows if FIRST_DAY <= r["T"].strftime("%Y-%m-%d") <= LAST_DAY]


def direct(r):
    return "*" not in r["path"]


def gaps_min(ts):
    return [(b - a).total_seconds() / 60 for a, b in zip(ts, ts[1:])]


def copy_rate(ts, slot):
    """Heard and total slots, counting each gap as round(gap/slot) slots."""
    slots = 1 + sum(max(1, round(g / slot)) for g in gaps_min(ts))
    return len(ts), slots


def runs(ts, slot):
    c = collections.Counter(max(1, round(g / slot)) - 1 for g in gaps_min(ts))
    return c


def w3ya_beacons(rows):
    out = collections.defaultdict(list)
    for r in rows:
        if r["src"] == "W3YA-1" and r["path"].startswith("APN391") and direct(r) and r["info"].startswith("!4043"):
            out[r["path"][6:] or "direct"].append(r["T"])
    # The hourly WIDE2-1 and WIDE2-2 beacons sometimes fall due together and go
    # out 1 to 5 s apart (16 times in the archive). They fill one schedule slot,
    # so the second is dropped from the combined train; counted as its own slot
    # it would add a phantom slot and shift every later slot number by one.
    merged = []
    for t in sorted(t for k in ("direct", ",WIDE2-1", ",WIDE2-2") for t in out[k]):
        if not merged or (t - merged[-1]).total_seconds() >= 60:
            merged.append(t)
    out["all"] = merged
    return out


def series(rows, src, pred):
    return sorted({r["T"] for r in rows if r["src"] == src and direct(r) and pred(r)})


def single_slot(ts, lo=10.8, hi=14.5):
    return [g for g in gaps_min(ts) if lo < g < hi]


def style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(INK2)
    ax.tick_params(colors=INK2, labelcolor=INK)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def main(argv):
    if len(argv) < 3:
        sys.exit(__doc__)
    frames, outdir = argv[1], argv[2]
    mapdir = argv[3] if len(argv) > 3 else None
    os.makedirs(outdir, exist_ok=True)
    rows = load(frames)
    print(f"frames {len(rows)}  window {FIRST_DAY} to {LAST_DAY} (local days)")

    # 1. Beacon period --------------------------------------------------------
    b = w3ya_beacons(rows)
    slot = st.median(single_slot(b["direct"]))
    hourly = [g for k in (",WIDE2-1", ",WIDE2-2") for g in gaps_min(b[k]) if 65 < g < 85]
    print("\n1. BEACON PERIOD")
    print(f"W3YA-1 position beacons heard: direct {len(b['direct'])}, WIDE2-1 {len(b[',WIDE2-1'])}, WIDE2-2 {len(b[',WIDE2-2'])}")
    print(f"W3YA-1 10-minute slot measures {slot:.2f} min (n={len(single_slot(b['direct']))} single-slot gaps), x{slot/10:.3f}")
    print(f"W3YA-1 hourly beacons measure {st.median(hourly):.1f} min (n={len(hourly)}), x{st.median(hourly)/60:.3f}")
    k3 = series(rows, "K3DNA", lambda r: r["info"].startswith("!"))
    print("K3DNA gaps, most common (min):", collections.Counter(round(g, 1) for g in gaps_min(k3)).most_common(6), f"n beacons={len(k3)}")
    wo_id = series(rows, "WO3T-1", lambda r: r["path"].startswith("UIDIGI"))
    wo_pos = series(rows, "WO3T-1", lambda r: r["path"] == "APNU3B,WIDE2-1" and r["info"].startswith("!"))
    wo_id_p = st.median([g for g in gaps_min(wo_id) if 55 < g < 65])
    wo_pos_p = st.median([g for g in gaps_min(wo_pos) if 25 < g < 35])
    print(f"WO3T-1 ID beacon period {wo_id_p:.2f} min, WIDE2-1 position beacon {wo_pos_p:.2f} min")

    # 2. Copy rate ------------------------------------------------------------
    print("\n2. COPY RATE (heard / slots, slots from rounded gaps)")
    cr = {}
    for name, ts, s in (("W3YA-1 position beacons", b["all"], slot),
                        ("WO3T-1 hourly ID beacon", wo_id, wo_id_p),
                        ("WO3T-1 WIDE2-1 position beacon", wo_pos, wo_pos_p)):
        h, n = copy_rate(ts, s)
        cr[name] = (h, n)
        print(f"  {name:32} {h:5d} of {n:5d} = {100*h/n:5.1f}%")
    h, n = cr["W3YA-1 position beacons"]
    share = {"direct": 4 / 6, ",WIDE2-1": 1 / 6, ",WIDE2-2": 1 / 6}
    for k, on_air in (("direct", 86), (",WIDE2-1", 93), (",WIDE2-2", 93)):
        print(f"  W3YA-1 {k:9} ({on_air} B on air): {len(b[k])} of ~{n*share[k]:.0f} = {100*len(b[k])/(n*share[k]):.0f}%")

    # 3. Runs -----------------------------------------------------------------
    print("\n3. RUNS OF CONSECUTIVE MISSES, W3YA-1")
    rc = runs(b["all"], slot)
    p = 1 - h / n
    ngap = sum(rc.values())
    run_rows = []
    for k in range(0, 9):
        exp = ngap * (1 - p) * p ** k
        run_rows.append((k, rc.get(k, 0), exp))
        print(f"  {k} missed in a row: observed {rc.get(k,0):5d}  independent {exp:7.1f}")
    print(f"  9 or more: {sum(c for k, c in rc.items() if k >= 9)}")

    # 4. Audio level ----------------------------------------------------------
    print(f"\n4. AUDIO LEVEL AND MARK/SPACE RATIO (own frames heard direct, {FIRST_DAY} to {LEVEL_END} EST, one receive-gain window)")
    lv = collections.defaultdict(list)
    for r in rows:
        if r["T"] < LEVEL_END and r["lvl"] and not r["lvl"][4] and r["lvl"][0] == r["src"] and direct(r):
            lv[r["src"]].append(r["lvl"])
    levels = []
    for name in POS:
        v = lv.get(name, [])
        if len(v) < 30:
            continue
        L = [x[1] for x in v]
        tw = [20 * math.log10(x[2] / x[3]) for x in v if x[2] > 0 and x[3] > 0]
        q = st.quantiles(L, n=10)
        d = km(STATION, POS[name])
        levels.append((name, st.median(L), q[0], q[-1], st.median(tw), d, len(v)))
        print(f"  {name:10} {FIRMWARE[name]:15} {d:5.0f} km  n={len(v):6d}  level median {st.median(L):4.0f} (p10 {q[0]:.0f}, p90 {q[-1]:.0f})  mark/space {st.median(tw):+.1f} dB")

    # 5. Daily ----------------------------------------------------------------
    print("\n5. DAILY: CLOCK STRETCH, COPY RATE, LOAD, TEMPERATURE")
    byday = collections.defaultdict(list)
    for t in b["all"]:
        byday[t.strftime("%Y-%m-%d")].append(t)
    load_ = collections.Counter(r["T"].strftime("%Y-%m-%d") for r in rows)
    temp = collections.defaultdict(list)
    for r in rows:
        if r["src"] == "N3DXC":
            m = WX.search(r["info"])
            if m:
                temp[r["T"].strftime("%Y-%m-%d")].append(int(m.group(1)))
    daily = []
    for d in sorted(byday):
        dts = [t for t in b["direct"] if t.strftime("%Y-%m-%d") == d]
        g = single_slot(dts)
        if len(g) < 5:
            continue
        s = st.median(g)
        expected = 24 * 60 / s
        daily.append(dict(day=d, slot=s, heard=len(byday[d]), copy=len(byday[d]) / expected,
                          load=load_[d], temp=st.mean(temp[d]) if len(temp[d]) > 40 else None))
    for r in daily:
        tt = f"{r['temp']:.0f}F" if r["temp"] is not None else "  - "
        print(f"  {r['day']}  slot {r['slot']:.2f}  heard {r['heard']:3d}  copy {100*r['copy']:3.0f}%  frames {r['load']:6d}  {tt}")
    S = [r["slot"] for r in daily]
    C = [r["copy"] for r in daily]
    Ld = [r["load"] for r in daily]
    rho = spearmanr(S, C)
    print(f"  days {len(daily)}; Spearman stretch vs copy {rho.statistic:+.2f} (p={rho.pvalue:.1e})")
    x, y, z = rankdata(S), rankdata(C), rankdata(Ld)

    def resid(a, c):
        A = np.vstack([c, np.ones_like(c)]).T
        return a - A @ np.linalg.lstsq(A, a, rcond=None)[0]
    pr = pearsonr(resid(x, z), resid(y, z))
    print(f"  partial (load held constant) {pr.statistic:+.2f} (p={pr.pvalue:.1e})")
    r_l = spearmanr(Ld, S)
    print(f"  Spearman load vs stretch {r_l.statistic:+.2f} (p={r_l.pvalue:.2f})")
    tdays = [r for r in daily if r["temp"] is not None]
    r_t = spearmanr([r["temp"] for r in tdays], [r["slot"] for r in tdays])
    print(f"  Spearman temperature vs stretch {r_t.statistic:+.2f} (p={r_t.pvalue:.2f}), {len(tdays)} days")
    print(f"  daily slot range {min(S):.2f} to {max(S):.2f} min (x{min(S)/10:.3f} to x{max(S)/10:.3f})")
    wk = collections.defaultdict(list)
    for a, c in zip(b["direct"], b["direct"][1:]):
        g = (c - a).total_seconds() / 60
        if 10.8 < g < 14.5:
            wk[a.strftime("%G-W%V")].append(g)
    print("  weekly slot:", ", ".join(f"{k} {st.median(v):.2f}" for k, v in sorted(wk.items())))
    hr = collections.defaultdict(list)
    for a, c in zip(b["direct"], b["direct"][1:]):
        g = (c - a).total_seconds() / 60
        if 10.8 < g < 14.5:
            hr[(a + (c - a) / 2).hour].append(g)
    q = [st.median(hr[h]) for h in range(0, 6)]
    m_ = [st.median(hr[h]) for h in range(10, 17)]
    print(f"  slot 00-05 local {st.median(q):.2f} min, 10-16 local {st.median(m_):.2f} min")

    # Figures -----------------------------------------------------------------
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10.5, "text.color": INK,
                         "axes.labelcolor": INK, "axes.titlesize": 11.5, "axes.titleweight": "bold"})

    # Fig 1: beacon intervals, W3YA-1 against K3DNA
    fig, axes = plt.subplots(2, 1, figsize=(9, 5.6), sharex=True)
    bins = np.arange(0, 75.25, 0.25)
    for ax, ts, name, color, nom in ((axes[0], b["direct"], "W3YA-1 (direct position beacons, set to every 10 min)", BLUE, slot),
                                     (axes[1], k3, "K3DNA (same KPC-3+ firmware)", ORANGE, 10)):
        ax.hist([g for g in gaps_min(ts) if g < 75], bins=bins, color=color, edgecolor="white", linewidth=0.3)
        for k in range(1, 8):
            ax.axvline(10 * k, color=INK2, linestyle=(0, (3, 3)), linewidth=0.9)
        ax.set_title(name, loc="left")
        ax.set_ylabel("Gaps")
        style(ax)
    axes[0].annotate(f"median {slot:.2f} min", xy=(slot, axes[0].get_ylim()[1] * 0.85), xytext=(slot + 3, axes[0].get_ylim()[1] * 0.85),
                     color=INK, fontsize=10, arrowprops=dict(arrowstyle="-", color=INK2))
    axes[1].set_xlabel("Minutes between consecutive beacons heard (dashed lines: whole multiples of 10 min)")
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "beacon_intervals.png"), dpi=150)
    plt.close(fig)

    # Fig 2: audio level by digipeater
    levels.sort(key=lambda r: r[1])
    fig, ax = plt.subplots(figsize=(9, 4.2))
    for i, (name, med, p10, p90, tw, d, nn) in enumerate(levels):
        c = BLUE if name == "W3YA-1" else INK2
        ax.plot([p10, p90], [i, i], color=c, linewidth=2, solid_capstyle="round")
        ax.plot(med, i, "o", color=c, markersize=8, markeredgecolor="white", markeredgewidth=2)
        ax.text(64, i, f"{d:.0f} km, {FIRMWARE[name]}", va="center", color=INK2, fontsize=9.5)
    ax.set_yticks(range(len(levels)), [r[0] for r in levels])
    ax.set_xlim(0, 90)
    ax.set_xlabel("Dire Wolf audio level at my receiver (dot: median; bar: 10th to 90th percentile)")
    ax.set_title("W3YA-1 is the quietest of the eight digipeaters my receiver hears", loc="left")
    style(ax)
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "audio_level_by_digi.png"), dpi=150)
    plt.close(fig)

    # Fig 3: copy rate, and runs of misses
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 4.2), gridspec_kw=dict(width_ratios=[1, 1.3]))
    names = list(cr)
    vals = [100 * cr[k][0] / cr[k][1] for k in names]
    a1.barh(range(len(names)), vals, color=[BLUE, AQUA, AQUA], height=0.5)
    for i, k in enumerate(names):
        a1.text(vals[i] + 1, i, f"{vals[i]:.0f}%  ({cr[k][0]:,} of {cr[k][1]:,})", va="center", fontsize=9.5, color=INK)
    a1.set_yticks(range(len(names)), ["W3YA-1\nposition beacons\n(10 km)", "WO3T-1\nhourly ID\n(42 km)", "WO3T-1\nWIDE2-1 beacon\n(42 km)"])
    a1.set_xlim(0, 135)
    a1.set_xticks([0, 25, 50, 75, 100])
    a1.invert_yaxis()
    a1.set_xlabel("Beacons decoded at my receiver (%)")
    a1.set_title("Copy rate", loc="left")
    style(a1)
    a1.grid(axis="y", visible=False)
    ks = [r[0] for r in run_rows]
    a2.bar(ks, [max(r[1], 0.5) for r in run_rows], color=BLUE, width=0.6, label="Observed")
    a2.plot(ks, [r[2] for r in run_rows], "o", color=INK, markersize=7, markeredgecolor="white", markeredgewidth=1.5,
            label="Expected if each beacon fails independently")
    a2.set_yscale("log")
    a2.set_xlabel("W3YA-1 beacons missed in a row")
    a2.set_ylabel("Times seen")
    a2.set_title("W3YA-1's misses are independent", loc="left")
    a2.legend(frameon=False, fontsize=9.5)
    style(a2)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "beacon_copy_rate.png"), dpi=150)
    plt.close(fig)

    # Fig 4: daily stretch and copy rate, two stacked panels sharing dates
    days = [dt.date.fromisoformat(r["day"]) for r in daily]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 5.4), sharex=True)
    a1.plot(days, [100 * (r["slot"] / 10 - 1) for r in daily], color=BLUE, linewidth=2, marker="o", markersize=4)
    a1.set_ylabel("Clock slow by (%)")
    a1.set_title("W3YA-1's clock error, per day (from its 10-minute beacon slot)", loc="left")
    a2.plot(days, [100 * r["copy"] for r in daily], color=BLUE, linewidth=2, marker="o", markersize=4)
    a2.set_ylabel("Beacons decoded (%)")
    a2.set_title("Share of W3YA-1's beacons my receiver decoded, per day", loc="left")
    for a in (a1, a2):
        style(a)
    import matplotlib.dates as mdates
    a2.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO))
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%b %-d"))
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "clock_and_copy_daily.png"), dpi=150)
    plt.close(fig)

    # Fig 5: daily scatter
    fig, ax = plt.subplots(figsize=(6.4, 4.6))
    ax.plot([100 * (s / 10 - 1) for s in S], [100 * c for c in C], "o", color=BLUE, markersize=8,
            markeredgecolor="white", markeredgewidth=2)
    ax.set_xlabel("W3YA-1 clock slow by (%), per day")
    ax.set_ylabel("W3YA-1 beacons decoded (%), per day")
    ax.set_title(f"Slower clock, fewer beacons decoded\nSpearman {rho.statistic:+.2f}, {len(daily)} days", loc="left")
    style(ax)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "clock_vs_copy.png"), dpi=150)
    plt.close(fig)
    print("\nfigures written to", outdir)

    regularity(rows, outdir)
    timing(rows, b["all"], slot, daily, outdir)

    if mapdir:
        write_map(levels, mapdir)


def stream_stats(ts):
    g = [x for x in gaps_min(ts) if 0.5 < x < 200]
    if not g:
        return None
    mode = collections.Counter(round(x, 1) for x in g).most_common(1)[0][0]
    P = st.median([x for x in g if abs(x - mode) <= 0.1 * mode])

    def on_grid(per):
        return sum(1 for x in g if round(x / per) >= 1
                   and abs(x / per - round(x / per)) * per <= max(0.02 * per, 0.15)) / len(g)
    best = (P, on_grid(P))
    # Two beacons interleaved make the commonest gap a multiple of the period.
    # Try P/2 to P/4, never shorter than the shortest gap seen, and keep the
    # longest one that puts 90% of gaps on its grid.
    for k in (2, 3, 4):
        per = P / k
        if per < 0.95 * min(g) or best[1] >= 0.9:
            break
        if on_grid(per) >= 0.9:
            best = (per, on_grid(per))
    return best[0], best[1], g


def regularity(rows, outdir):
    print("\n6. BEACON REGULARITY, EVERY DIGIPEATER (own beacons heard direct, >= 40 copies)")
    streams = collections.defaultdict(set)
    for r in rows:
        if r["src"] in POS and direct(r) and not r["info"].startswith("}"):
            streams[(r["src"], r["path"], r["info"][:20])].add(r["T"])
    stats = []
    for key, ts in sorted(streams.items()):
        if len(ts) < 40:
            continue
        ss = stream_stats(sorted(ts))
        if ss:
            P, on, g = ss
            stats.append((key, len(ts), P, on, g))
            print(f"  {key[0]:10} {key[1][:22]:22} {key[2]!r:24} copies {len(ts):5d}  period {P:6.2f} min"
                  f"  nearest whole minute {round(P):3d}  ratio {P/round(P):.4f}  on grid {100*on:3.0f}%")
    pick = {}
    for key, n, P, on, g in stats:
        cur = pick.get(key[0])
        score = (on >= 0.9, n if on >= 0.9 else on)
        if cur is None or score > cur[0]:
            pick[key[0]] = (score, key, n, P, on, g)
    w = [x for x in stats if x[0][0] == "W3YA-1" and x[0][1] == "APN391"]
    if w:
        key, n, P, on, g = w[0]
        pick["W3YA-1"] = (None, key, n, P, on, g)
    order = ["W3YA-1"] + sorted((k for k in pick if k != "W3YA-1"), key=lambda k: pick[k][3])
    fig, axes = plt.subplots(len(order), 1, figsize=(9, 1.55 * len(order) + 0.6), sharex=False)
    for ax, name in zip(axes, order):
        _, key, n, P, on, g = pick[name]
        nominal = 10 if name == "W3YA-1" else round(P)
        span = 4.3 * nominal
        bw = max(0.1, nominal / 80)
        ax.hist([x for x in g if x < span], bins=np.arange(0, span + bw, bw),
                color=BLUE if name == "W3YA-1" else INK2, edgecolor="none")
        for k in range(1, 5):
            ax.axvline(k * nominal, color=INK2, linestyle=(0, (3, 3)), linewidth=0.8)
        label = "position beacon" if key[2].startswith(("!", "=", "@", "4")) else (
            "ID beacon" if key[1].startswith("UIDIGI") else ("telemetry" if ":" in key[2][:1] else "status"))
        path = key[1].split(",", 1)[1] if "," in key[1] else "no path"
        ax.set_title(f"{name}, {label} ({path}): every {P:.2f} min, {100*on:.0f}% of gaps on that grid, {n} heard",
                     loc="left", fontsize=10)
        ax.set_xlim(0, span)
        ax.set_yticks([])
        style(ax)
        ax.grid(axis="y", visible=False)
    axes[-1].set_xlabel("Minutes between consecutive copies heard. Dashed lines: whole multiples of the nominal period")
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "beacon_intervals_all.png"), dpi=150)
    plt.close(fig)


# 7. The beacon train as a clock signal -----------------------------------------
def slot_numbers(ts, P, brk_slots=12):
    """Number each copy by its schedule slot: gaps rounded to whole periods, as
    in the copy rate. A gap of more than `brk_slots` periods starts a new
    segment, and pairs are only formed inside one segment. For a clock that
    wanders, a long gap makes the count ambiguous (the pulsar timers' "phase
    connection" problem): W3YA-1's period ranges over about +-0.7 min a slot,
    so after 4 missed slots the drift can approach half a slot. W3YA-1 is
    therefore numbered only across runs of up to 4 misses."""
    brk = brk_slots * P
    s = np.array([t.timestamp() for t in ts]) / 60
    n, seg = np.zeros(len(s), int), np.zeros(len(s), int)
    for i in range(1, len(s)):
        g = s[i] - s[i - 1]
        seg[i] = seg[i - 1] + (g > brk)
        n[i] = 0 if g > brk else n[i - 1] + max(1, round(g / P))
    return s, n, seg


def lsq_period(s, n):
    A = np.vstack([n - n[0], np.ones(len(n))]).T
    (per, c), *_ = np.linalg.lstsq(A, s - s[0], rcond=None)
    return per, (s - s[0]) - (A @ np.array([per, c]))


def fold_period(s, lo, hi, step):
    """Epoch folding: the trial period that stacks arrival phases most tightly
    (largest Rayleigh statistic Z = |sum exp(2 pi i phase)|^2 / N)."""
    best = (None, -1)
    for per in np.arange(lo, hi, step):
        ph = 2 * np.pi * (s % per) / per
        z = (np.cos(ph).sum() ** 2 + np.sin(ph).sum() ** 2) / len(s)
        if z > best[1]:
            best = (per, z)
    return best


def pair_residuals(s, n, seg, per_of, kmax, day=None):
    """Residual (seconds) of every pair k slots apart from k periods. per_of(i)
    gives the period to use; with `day`, only pairs inside one local day."""
    out = collections.defaultdict(list)
    for i in range(len(s)):
        for j in range(i + 1, len(s)):
            k = n[j] - n[i]
            if seg[j] != seg[i] or k > kmax:
                break
            if day is not None and day[j] != day[i]:
                break
            out[k].append(60 * ((s[j] - s[i]) - k * per_of(i)))
    return out


def spread(x, clip):
    x = np.asarray(x)
    x = x[np.abs(x) < clip]
    return x.std(), len(x)


def timing(rows, w3ya, slot, daily, outdir):
    print("\n7. THE BEACON TRAIN AS A CLOCK SIGNAL")
    ctrl = {
        "W3TM-10": (series(rows, "W3TM-10", lambda r: r["path"].startswith("APSN01")
                           and r["info"].startswith("=4047.85N/07750.94W")), 30.03),
        "WO3T-1 position": (series(rows, "WO3T-1", lambda r: r["path"] == "APNU3B,WIDE2-1"
                                   and r["info"].startswith("!")), 29.88),
        "WO3T-1 ID": (series(rows, "WO3T-1", lambda r: r["path"].startswith("UIDIGI")), 60.0),
    }
    for name, (ts, per) in ctrl.items():          # each control's period: median one-slot gap
        ctrl[name] = (ts, st.median([g for g in gaps_min(ts) if abs(g - per) < 0.03 * per]))
        print(f"  {name:16} {len(ts):5d} copies, period {ctrl[name][1]:.3f} min")

    # 7a. Full autocorrelogram: every pair of copies up to 6 h apart
    lag_max, bw = 360, 0.25
    trains = [("W3YA-1", w3ya, BLUE), ("W3TM-10", ctrl["W3TM-10"][0], ORANGE),
              ("WO3T-1 position", ctrl["WO3T-1 position"][0], AQUA)]
    fig, axes = plt.subplots(3, 1, figsize=(9, 6.4), sharex=True)
    for ax, (name, ts, col) in zip(axes, trains):
        s = np.array([t.timestamp() for t in ts]) / 60
        d = []
        for i in range(len(s)):
            j = i + 1
            while j < len(s) and s[j] - s[i] < lag_max:
                d.append(s[j] - s[i])
                j += 1
        h, e = np.histogram(d, bins=np.arange(0, lag_max + bw, bw))
        nz = h > 0
        ax.vlines((e[:-1] + bw / 2)[nz], 0, h[nz] / len(s), color=col, linewidth=1)
        ax.set_title(f"{name}: {len(s)} copies, {len(d)} pairs", loc="left", fontsize=10)
        ax.set_ylabel("share of copies")
        style(ax)
        ax.grid(axis="x", visible=False)
        ax.set_ylim(0, None)
    axes[-1].set_xlim(0, lag_max)
    axes[-1].set_xticks(range(0, lag_max + 1, 30))
    axes[-1].set_xlabel("Lag between any two copies (minutes), in 15-second bins")
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "timing_autocorrelogram.png"), dpi=150)
    plt.close(fig)

    # 7b. Peak width against lag
    day_of = lambda ts: np.array([t.strftime("%Y-%m-%d") for t in ts])
    s, n, seg = slot_numbers(w3ya, slot, brk_slots=4.5)
    days = day_of(w3ya)
    raw = np.array([t.timestamp() for t in w3ya]) / 60     # for the share column: no numbering needed
    share = collections.Counter()
    for i in range(len(raw)):
        j = i + 1
        while j < len(raw) and raw[j] - raw[i] < 12.5 * slot:
            k = round((raw[j] - raw[i]) / slot)
            if abs(raw[j] - raw[i] - k * slot) < slot / 2:
                share[k] += 1
            j += 1
    # Each day's own period: least squares of arrival time on slot number, over
    # the day's longest stretch without an outage.
    per_day, longest = {}, {}
    for d in sorted(set(days)):
        segs = collections.Counter(seg[days == d])
        m = (days == d) & (seg == segs.most_common(1)[0][0])
        longest[d] = m
        per_day[d] = lsq_period(s[m], n[m])[0]
    kmax = 12
    pooled = pair_residuals(s, n, seg, lambda i: slot, kmax)
    within = pair_residuals(s, n, seg, lambda i: per_day[days[i]], kmax, day=days)
    print("  autocorrelogram peaks, W3YA-1 (k slots apart):")
    print("    k   lag min   share with a copy k later   width pooled s   width within-day s")
    W = {"W3YA-1, one period for all 38 days": [], "W3YA-1, each day's own period": []}
    for k in range(1, kmax + 1):
        wp, npk = spread(pooled[k], 60 * slot / 2)
        ww, _ = spread(within[k], 60 * slot / 2)
        W["W3YA-1, one period for all 38 days"].append((k * slot, wp))
        W["W3YA-1, each day's own period"].append((k * slot, ww))
        print(f"   {k:2d}   {k*slot:6.1f}   {share[k]/len(raw):.2f}   {wp:6.1f}   {ww:6.1f}")
    for name, (ts, per) in ctrl.items():
        cs, cn, cseg = slot_numbers(ts, per)
        kk = int(360 // per)
        res = pair_residuals(cs, cn, cseg, lambda i: per, kk)
        W[name] = [(k * per, spread(res[k], 120)[0]) for k in range(1, kk + 1)]
    expo = {}
    for name, pts in W.items():
        x, y = np.array(pts).T
        expo[name] = np.polyfit(np.log(x), np.log(np.maximum(y, 0.3)), 1)[0]
        print(f"  {name:36} width {y[0]:5.1f} s at {x[0]:5.1f} min to {y[-1]:5.1f} s at {x[-1]:5.1f} min;"
              f" grows as lag^{expo[name]:.2f}")
    fig, ax = plt.subplots(figsize=(8, 5.2))
    sty = {"W3YA-1, one period for all 38 days": (BLUE, (0, (4, 2))), "W3YA-1, each day's own period": (BLUE, "-"),
           "W3TM-10": (ORANGE, "-"), "WO3T-1 position": (AQUA, "-"), "WO3T-1 ID": (INK2, "-")}
    for name, pts in W.items():
        x, y = np.array(pts).T
        col, ls = sty[name]
        ax.plot(x, y, color=col, linestyle=ls, linewidth=2, marker="o", markersize=4)
        ax.annotate(f"{name} (lag^{expo[name]:.2f})", (x[-1], y[-1]), xytext=(6, 0),
                    textcoords="offset points", va="center", fontsize=9, color=INK)
    x0, y0 = 12.28, 18.0          # reference slopes, drawn from W3YA-1's first peak
    xr = np.array([x0, 220])
    for p_, lab in ((0, "slope 0: jitter only"), (0.5, "slope 1/2: random walk"), (1, "slope 1: drifting period")):
        ax.plot(xr, y0 * (xr / x0) ** p_, color=INK2, linewidth=1, alpha=0.6,
                linestyle=(0, (1, 2)), zorder=0)
        ax.annotate(lab, (xr[1], y0 * (xr[1] / x0) ** p_), xytext=(4, 0), textcoords="offset points",
                    va="center", fontsize=8, color=INK2)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(8, 1500)
    ax.set_ylim(0.3, 500)
    ax.set_xlabel("Lag (minutes), log scale")
    ax.set_ylabel("Peak width: standard deviation (seconds), log scale")
    ax.set_title("How fast each clock's timing error grows with lag", loc="left")
    style(ax)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "timing_width_vs_lag.png"), dpi=150)
    plt.close(fig)

    # 7c. Serial correlation of successive one-slot gaps
    def serial(ts, per, maxlag):
        t = np.array([x.timestamp() for x in ts]) / 60
        dd = day_of(ts)[1:]
        g = np.diff(t)
        g = np.where(np.round(g / per) == 1, g, np.nan)
        for d in set(dd):
            m = dd == d
            if np.isfinite(g[m]).sum():
                g[m] -= np.nanmean(g[m])
        out = []
        for L in range(1, maxlag + 1):
            a, c = g[:-L], g[L:]
            ok = np.isfinite(a) & np.isfinite(c) & (dd[:-L] == dd[L:])
            out.append((L, np.corrcoef(a[ok], c[ok])[0, 1], ok.sum()))
        return out
    sw = serial(w3ya, slot, 16)
    stm = serial(ctrl["W3TM-10"][0], ctrl["W3TM-10"][1], 6)
    print("  serial correlation of successive one-slot gaps, day means removed:")
    print("    W3YA-1 ", " ".join(f"{L}:{c:+.2f}" for L, c, _ in sw))
    print("    W3TM-10", " ".join(f"{L}:{c:+.2f}" for L, c, _ in stm))
    fig, ax = plt.subplots(figsize=(8, 4.4))
    for data, per, col, name in ((sw, slot, BLUE, "W3YA-1"), (stm, ctrl["W3TM-10"][1], ORANGE, "W3TM-10")):
        L, c, nn = np.array(data).T
        ax.plot(L * per / 60, c, color=col, linewidth=2, marker="o", markersize=6,
                markeredgecolor="white", markeredgewidth=1.5)
        ax.annotate(name, (L[-1] * per / 60, c[-1]), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=10, color=INK)
        band = 2 / np.sqrt(nn.min())
        if name == "W3YA-1":
            ax.axhspan(-band, band, color=col, alpha=0.10, linewidth=0)
        else:
            for yb in (-band, band):
                ax.axhline(yb, color=col, linewidth=1, linestyle=(0, (3, 3)))
    ax.axhline(0, color=INK2, linewidth=0.8)
    ax.set_xlabel("Hours between the two gaps compared")
    ax.set_ylabel("Correlation of gap lengths")
    ax.set_title("A long gap is followed by more long gaps on W3YA-1, not on W3TM-10", loc="left")
    ax.set_xlim(0, 3.6)
    style(ax)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "timing_gap_serial_correlation.png"), dpi=150)
    plt.close(fig)

    # 7d. Epoch folding per day, and the O-C residuals of each day's fit
    print("  per-day period: epoch folding against least squares against median single gap")
    fold = {}
    for d in sorted(set(days)):
        m = days == d
        fold[d] = fold_period(s[m] - s[m][0], 0.95 * slot, 1.06 * slot, 0.0005)
    dd = [r["day"] for r in daily]
    F = [fold[d][0] for d in dd]
    Lq = [per_day[d] for d in dd]
    Md = [r["slot"] for r in daily]
    Cp = [r["copy"] for r in daily]
    print(f"    folding vs median r={np.corrcoef(F, Md)[0, 1]:.2f}, least squares vs median r={np.corrcoef(Lq, Md)[0, 1]:.2f}")
    for lab, X in (("folded", F), ("least squares", Lq), ("median gap", Md)):
        rr = spearmanr(X, Cp)
        print(f"    daily copy rate vs {lab:13} period: Spearman {rr.statistic:+.2f} (p={rr.pvalue:.1e})")
    zf = [fold[d][1] / (days == d).sum() for d in dd]
    print(f"    Rayleigh Z/N per day {min(zf):.2f} to {max(zf):.2f}, median {np.median(zf):.2f}"
          " (1 = perfectly phase-locked, 0 = random)")
    wts, wper = ctrl["WO3T-1 position"]
    wd = day_of(wts)
    ws = np.array([t.timestamp() for t in wts]) / 60
    wz = [fold_period(ws[wd == d] - ws[wd == d][0], 0.995 * wper, 1.005 * wper, 0.0002)[1] / (wd == d).sum()
          for d in sorted(set(wd)) if (wd == d).sum() >= 20]
    print(f"    WO3T-1 position beacon, same test: Z/N per day {min(wz):.2f} to {max(wz):.2f}, median {np.median(wz):.2f}")
    oc = {}
    for d in sorted(set(days)):
        m = longest[d]
        _, r = lsq_period(s[m], n[m])
        oc[d] = (s[m], 60 * r)
    # Rank only days numbered without a break for at least 18 hours, so that a
    # short quiet stretch cannot pass for a steady day.
    rms = sorted((np.sqrt(np.mean(oc[d][1] ** 2)), d) for d in oc
                 if oc[d][0][-1] - oc[d][0][0] >= 18 * 60)
    print(f"    days with an 18-hour unbroken stretch: {len(rms)} of {len(oc)}")
    pick = [rms[0], rms[len(rms) // 2], rms[-1]]
    print("    O-C rms per day: " + ", ".join(f"{d} {v:.0f} s" for v, d in pick) + " (steadiest, median, worst)")
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.6), sharey=True)
    for ax, (v, d), lab in zip(axes, pick, ("steadiest day", "median day", "worst day")):
        t, r = oc[d]
        hrs = (t - t[0]) / 60 + (dt.datetime.fromtimestamp(t[0] * 60).hour
                                  + dt.datetime.fromtimestamp(t[0] * 60).minute / 60)
        ax.plot(hrs, r, "o", color=BLUE, markersize=5, markeredgecolor="white", markeredgewidth=1)
        ax.axhline(0, color=INK2, linewidth=0.8)
        ax.set_title(f"{lab}, {dt.date.fromisoformat(d):%b %-d}\nperiod {per_day[d]:.2f} min, rms {v:.0f} s",
                     loc="left", fontsize=10)
        ax.set_xlim(0, 24)
        ax.set_xticks(range(0, 25, 6))
        ax.set_xlabel("Local hour")
        style(ax)
    axes[0].set_ylabel("Arrived late (+) or early (-)\nagainst the day's fit (s)")
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "timing_o_minus_c.png"), dpi=150)
    plt.close(fig)

    # 7e. Gap length against channel load during the gap
    import bisect
    allf = sorted(r["T"].timestamp() for r in rows)
    G, Lr, Hh, D = [], [], [], []
    for a, c in zip(w3ya, w3ya[1:]):
        g = (c - a).total_seconds() / 60
        if round(g / slot) != 1:
            continue
        ta, tc = a.timestamp(), c.timestamp()
        G.append(g)
        Lr.append((bisect.bisect(allf, tc - 1) - bisect.bisect(allf, ta + 1)) / g)
        Hh.append(a.hour)
        D.append(a.strftime("%Y-%m-%d"))
    G, Lr, Hh, D = map(np.array, (G, Lr, Hh, D))

    def demed(y, groups):
        y = y.astype(float).copy()
        for grp in groups:
            for v in set(grp):
                m = grp == v
                y[m] -= np.median(y[m])
        return y
    r0 = spearmanr(G, Lr)
    r1 = spearmanr(demed(G, [D, Hh]), demed(Lr, [D, Hh]))
    print(f"  one-slot gaps {len(G)}: gap vs frames/min decoded here during it, Spearman {r0.statistic:+.2f} (p={r0.pvalue:.0e});"
          f" day and hour medians removed {r1.statistic:+.2f} (p={r1.pvalue:.0e})")
    # Neighboring gaps are correlated (7c), so the p-value above overstates the
    # evidence. Every twelfth gap, about 2.5 hours apart, is close to independent.
    for off in (0, 6):
        sub = slice(off, None, 12)
        r2 = spearmanr(demed(G, [D, Hh])[sub], demed(Lr, [D, Hh])[sub])
        print(f"    every 12th gap from {off}: n={len(G[sub])} Spearman {r2.statistic:+.2f} (p={r2.pvalue:.0e})")
    q = np.quantile(Lr, np.linspace(0, 1, 6))
    rowsq = []
    for i in range(5):
        m = (Lr >= q[i]) & (Lr <= q[i + 1]) if i == 4 else (Lr >= q[i]) & (Lr < q[i + 1])
        g = G[m]
        rowsq.append((q[i], q[i + 1], np.median(g), np.percentile(g, 25), np.percentile(g, 75), m.sum()))
        print(f"    load {q[i]:4.1f} to {q[i+1]:4.1f} frames/min: median gap {np.median(g):.2f} min (x{np.median(g)/10:.3f}),"
              f" quartiles {np.percentile(g,25):.2f} to {np.percentile(g,75):.2f}, n={m.sum()}")
    fig, ax = plt.subplots(figsize=(7.4, 4.4))
    for i, (lo, hi, med, q1, q3, nn) in enumerate(rowsq):
        ax.plot([i, i], [q1, q3], color=BLUE, linewidth=2, alpha=0.35, solid_capstyle="round")
        ax.plot(i, med, "o", color=BLUE, markersize=9, markeredgecolor="white", markeredgewidth=2)
        ax.annotate(f"{med:.2f}", (i, med), xytext=(10, 0), textcoords="offset points", va="center",
                    fontsize=9, color=INK)
    ax.set_xticks(range(5))
    ax.set_xticklabels([f"{lo:.1f} to {hi:.1f}" for lo, hi, *_ in rowsq])
    ax.set_xlabel("Frames per minute decoded at my receiver during the gap (fifths of all gaps)")
    ax.set_ylabel("Minutes between consecutive\nW3YA-1 beacons (one slot)")
    ax.set_title(f"Busier channel, longer gaps: Spearman {r1.statistic:+.2f} within days and hours", loc="left")
    ax.set_xlim(-0.5, 4.8)
    style(ax)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "timing_gap_vs_load.png"), dpi=150)
    plt.close(fig)


def write_map(levels, mapdir):
    import folium
    os.makedirs(mapdir, exist_ok=True)
    m = folium.Map(location=(40.85, -78.15), zoom_start=9, tiles="OpenStreetMap", control_scale=True)
    lo, hi = 15, 50
    ramp = ["#c7defa", "#86b8f1", "#4f93e6", "#257de0", "#1a5aa6", "#103a6e"]   # one hue, light to dark

    def color(v):
        return ramp[min(len(ramp) - 1, max(0, int((v - lo) / (hi - lo) * len(ramp))))]
    for name, med, p10, p90, tw, d, nn in levels:
        lat, lon = POS[name]
        folium.CircleMarker((lat, lon), radius=9, color="#ffffff", weight=2, fill=True,
                            fill_color=color(med), fill_opacity=1,
                            tooltip=f"{name}: audio level {med:.0f}, {d:.0f} km, {FIRMWARE[name]}").add_to(m)
        left = name == "W3TM-10"            # its label would sit on my station's
        folium.Marker((lat, lon), icon=folium.DivIcon(
            icon_size=(240, 18), icon_anchor=(252, 8) if left else (-12, 8),
            html=f'<div style="font: 600 12px sans-serif; color:#191919; text-shadow: 0 0 3px #fff, 0 0 3px #fff; '
                 f'white-space:nowrap; text-align:{"right" if left else "left"}">{name}: level {med:.0f}, {d:.0f} km</div>')).add_to(m)
    folium.RegularPolygonMarker(STATION, number_of_sides=5, radius=11, rotation=-18, color="#000", weight=1.5,
                                fill=True, fill_color="#d62728", fill_opacity=1,
                                tooltip="My iGate, KD3CCO-10 (grid-square center)").add_to(m)
    folium.Marker(STATION, icon=folium.DivIcon(icon_size=(120, 18), icon_anchor=(-14, -6),
                  html='<div style="font: 600 12px sans-serif; color:#000; text-shadow: 0 0 3px #fff, 0 0 3px #fff">My iGate</div>')).add_to(m)
    sw = "".join(f'<span style="display:inline-block;width:22px;height:12px;background:{c}"></span>' for c in ramp)
    m.get_root().html.add_child(folium.Element(
        '<div style="position:fixed; bottom:44px; left:12px; z-index:9999; background:#fff; padding:8px 10px; '
        'border:1px solid #999; font: 12px sans-serif; color:#191919">'
        '<b>Median audio level at my receiver</b><br>'
        f'{sw}<br><span>{lo} or less</span><span style="float:right">{hi} or more</span><br>'
        '<span style="color:#666">Higher level means more deviation.</span></div>'))
    out = os.path.join(mapdir, "aprs_w3ya_kpc3_2026-12_levels_map.html")
    m.save(out)
    print("map written to", out)


if __name__ == "__main__":
    main(sys.argv)
