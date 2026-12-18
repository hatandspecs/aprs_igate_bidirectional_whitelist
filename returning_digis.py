#!/usr/bin/env python3
"""Four digipeaters that left in November and came back on 2026-12-17.

Reproduces every number and figure in the blog article
`aprs-returning-digipeaters-2026-12` from three inputs:

  LOGS    Direwolf's dated packet log, one CSV per UTC day (`logs/` on the Pi).
          The `heard` column names the station each frame was copied from;
          a trailing `?` (Direwolf's guess) is stripped, which matters: without
          it KE4MHE-10 counts 685 on 12-05 instead of 4,007.
  FRAMES  The archiver's console-log chunks (`archive/frames/*.log.gz`). Used
          only for weather: the decoded CSV drops the weather fields, the raw
          frame keeps them (`_ddd/sssgGGGtTTT...hHHbBBBBB`).
  RAOB    Radiosonde soundings for KPIT and KIAD as CSV from the Iowa
          Environmental Mesonet. `--fetch` downloads them.

"Relayed by X" means `heard == X` and `source != X`: a frame from somebody
else that this station copied from X's transmitter. X's own beacons are
counted separately, split by whether they were copied from X directly or
through another digipeater.

Usage:
  returning_digis.py LOGS FRAMES RAOB OUT [--fetch]
"""
import collections
import csv
import datetime as dt
import glob
import gzip
import math
import os
import re
import sys
import urllib.request

FOUR = ("K3DNA", "W3VO-1", "N3SNN-3", "N3DXC-2")
STATION = (40.7708, -77.7917)          # grid-square center, as beaconed
LOCAL = dt.timedelta(hours=-5)          # EST; the whole window is standard time
START, END = "2026-11-01", "2026-12-17"  # UTC days, inclusive; 12-18 is partial
EVENT_RETURN = "2026-12-17"


def load_logs(logs):
    rows = []
    for f in sorted(glob.glob(os.path.join(logs, "2026-1[12]-*.log"))):
        day = os.path.basename(f)[:10]
        if not (START <= day <= END):
            continue
        with open(f, newline="", errors="replace") as fh:
            for r in csv.DictReader(fh):
                r = {k: (v or "") for k, v in r.items() if k}
                r["hd"] = r["heard"].rstrip("?")
                r["day"] = r["isotime"][:10]
                if not re.fullmatch(r"\d{4}-\d\d-\d\d", r["day"]):
                    continue    # a few lines broken by a newline inside a comment
                rows.append(r)
    return rows


def km(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return 6371.0 * math.acos(min(1.0, c))


WX = re.compile(
    r"^\[\S+ (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[-+]\d{4})\] ([A-Z0-9-]+)>[^:]*:"
    r"[@!=/](?:\d{6}[zh/])?\d{4}\.\d\d[NS].\d{5}\.\d\d[EW]_"
    r"(\d{3}|\.\.\.)/(\d{3}|\.\.\.)g(\d{3}|\.\.\.)t(-?\d{2,3}|\.\.\.).*?(?:h(\d\d))?b(\d{5})")


def load_weather(frames, station="N3DXC"):
    """Hourly-ish weather from one station's RF-received reports, by UTC minute."""
    out = {}
    for f in sorted(glob.glob(os.path.join(frames, "*.log.gz"))):
        with gzip.open(f, "rt", errors="replace") as fh:
            for line in fh:
                if not line.startswith("[0"):
                    continue
                m = WX.match(line)
                if not m or m.group(2) != station:
                    continue
                t = dt.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S%z")
                t = t.astimezone(dt.timezone.utc)
                num = lambda x: None if x is None or x.startswith(".") else int(x)
                out[t.strftime("%Y-%m-%dT%H:%M")] = dict(
                    ws=num(m.group(4)), g=num(m.group(5)), t=num(m.group(6)),
                    h=num(m.group(7)), b=int(m.group(8)) / 10)
    return out


def fetch_raob(raob):
    os.makedirs(raob, exist_ok=True)
    for st in ("KPIT", "KIAD"):
        url = ("https://mesonet.agron.iastate.edu/cgi-bin/request/raob.py?"
               f"station={st}&sts=2026-11-01T00:00Z&ets=2026-12-18T12:00Z")
        with urllib.request.urlopen(url, timeout=120) as r, \
                open(os.path.join(raob, f"{st}.csv"), "wb") as fh:
            fh.write(r.read())


def inversions(raob):
    """Per sounding: surface-based inversion strength in the lowest 2 km (C).

    inv = warmest temperature within 2 km above the surface, minus the surface
    temperature. 0 means temperature fell with height all the way up, as it
    normally does; 5 means a layer aloft was 5 C warmer than the ground.
    """
    res = {}
    for st in ("KPIT", "KIAD"):
        snd = collections.defaultdict(list)
        with open(os.path.join(raob, f"{st}.csv")) as fh:
            for r in csv.DictReader(fh):
                try:
                    z, t = float(r["height_m"]), float(r["tmpc"])
                except ValueError:
                    continue
                snd[r["validUTC"]].append((z, t))
        for when, lv in snd.items():
            lv = sorted(set(lv))
            if len(lv) < 4:
                continue
            z0, t0 = lv[0]
            res[(st, when)] = max(t for z, t in lv if z - z0 <= 2000) - t0
    return res


def fisher_greater(a, b, c, d):
    """One-tailed Fisher exact p for [[a, b], [c, d]], a large."""
    n1, n2, k = a + b, c + d, a + c
    tot = math.comb(n1 + n2, k)
    return sum(math.comb(n1, x) * math.comb(n2, k - x)
               for x in range(a, min(n1, k) + 1)) / tot


def main(argv):
    if len(argv) < 5:
        sys.exit(__doc__)
    logs, frames, raob, out = argv[1:5]
    if "--fetch" in argv:
        fetch_raob(raob)
    os.makedirs(out, exist_ok=True)
    rows = load_logs(logs)
    days = sorted({r["day"] for r in rows})

    # --- daily counts by path -------------------------------------------
    total = collections.Counter(r["day"] for r in rows)
    via = collections.Counter((r["hd"], r["day"]) for r in rows)
    relay4 = collections.Counter(r["day"] for r in rows
                                 if r["hd"] in FOUR and r["source"] != r["hd"])
    kc = collections.Counter(r["day"] for r in rows if r["source"] == "KC3DES-10")
    santa = collections.Counter(r["day"] for r in rows if r["source"] == "SANTAE")
    newpath = collections.Counter(r["day"] for r in rows
                                  if r["source"] not in ("KC3DES-10", "SANTAE")
                                  and r["hd"] in FOUR and r["source"] != r["hd"])
    print("UTC day     total  KE4MHE-10  WO3T-1  W3YA-1  relayed-by-four  KC3DES-10  SANTAE  rest")
    for d in days:
        if d >= "2026-12-01":
            rest = total[d] - kc[d] - santa[d] - newpath[d]
            print(f"{d} {total[d]:6d} {via[('KE4MHE-10', d)]:9d} {via[('WO3T-1', d)]:7d} "
                  f"{via[('W3YA-1', d)]:7d} {relay4[d]:15d} {kc[d]:10d} {santa[d]:7d} {rest:5d}")

    def mean(ds, c):
        return sum(c[d] for d in ds) / len(ds)
    a = [d for d in days if "2026-11-07" <= d <= "2026-11-18"]
    b = [d for d in days if "2026-11-23" <= d <= "2026-12-06"]
    print(f"\nmean/day Nov 7-18 vs Nov 23-Dec 6: total {mean(a, total):.0f} -> {mean(b, total):.0f}, "
          f"relayed by four {mean(a, relay4):.0f} -> {mean(b, relay4):.0f}")

    # --- each of the four ------------------------------------------------
    pos = {}
    for r in rows:
        # Objects (;) and items ()) carry the object's position, not the sender's.
        if r["source"] in FOUR + ("KC3DES-10", "KE4MHE-10", "WO3T-1", "W3YA-1", "SANTAE") \
                and r["dti"] not in (";", ")"):
            try:
                pos[r["source"]] = (float(r["latitude"]), float(r["longitude"]))
            except ValueError:
                pass
    print("\nstation   km  relays  own-direct  own-via-others  last >=10/h (Nov)  first relay Dec")
    for s in FOUR:
        rel = [r for r in rows if r["hd"] == s and r["source"] != s]
        own = [r for r in rows if r["source"] == s]
        hrs = collections.Counter(r["isotime"][:13] for r in rel if r["isotime"] < "2026-12-01")
        last = max(h for h, c in hrs.items() if c >= 10)
        dec = min(r["isotime"] for r in rel if r["isotime"] >= "2026-12-10")
        print(f"{s:9s} {km(STATION, pos[s]):4.0f} {len(rel):7d} "
              f"{sum(1 for r in own if r['hd'] == s):11d} {sum(1 for r in own if r['hd'] != s):15d}"
              f"  {last}  {dec}")
    gap = [d for d in days if "2026-11-30" <= d <= "2026-12-16"]
    for s in FOUR:
        ov = collections.Counter(r["day"] for r in rows if r["source"] == s and r["hd"] != s)
        print(f"  {s}: own beacons via other digipeaters, Nov 30-Dec 16, min/day "
              f"{min(ov[d] for d in gap)}, max/day {max(ov[d] for d in gap)}")
    for s in ("KC3DES-10", "KE4MHE-10", "SANTAE"):
        print(f"  {s}: {km(STATION, pos[s]):.0f} km")

    # --- time of day -----------------------------------------------------
    hod = collections.Counter()
    for r in rows:
        if r["hd"] in FOUR and r["source"] != r["hd"] and r["isotime"] < "2026-11-23":
            hod[(int(r["isotime"][11:13]) - 5) % 24] += 1
    n = sum(hod.values())
    night = sum(hod[h] for h in list(range(21, 24)) + list(range(0, 6)))
    day_ = sum(hod[h] for h in range(9, 18))
    print(f"\nNov 1-22 relays by the four: {n}; 21:00-05:59 local {night} ({100*night/n:.0f}%), "
          f"09:00-17:59 local {day_} ({100*day_/n:.0f}%)")
    ret = collections.Counter((int(r["isotime"][11:13]) - 5) % 24 for r in rows
                              if r["hd"] in FOUR and r["source"] != r["hd"]
                              and r["day"] == EVENT_RETURN)
    print("Dec 17 relays by local hour:", dict(sorted(ret.items())))

    # --- inversions vs overnight relays ------------------------------------
    inv = inversions(raob)
    overnight = collections.Counter()
    for r in rows:
        if r["hd"] in FOUR and r["source"] != r["hd"]:
            t = dt.datetime.fromisoformat(r["isotime"].replace("Z", "+00:00")) + LOCAL
            if t.hour >= 21:
                overnight[t.date()] += 1
            elif t.hour < 6:
                overnight[t.date() - dt.timedelta(days=1)] += 1
    nights = []
    d = dt.date(2026, 11, 1)
    while d <= dt.date(2026, 12, 15):
        when = (d + dt.timedelta(days=1)).isoformat() + " 12:00:00"
        vals = [inv[(st, when)] for st in ("KPIT", "KIAD") if (st, when) in inv]
        if vals:
            nights.append((d, overnight[d], sum(vals) / len(vals)))
        d += dt.timedelta(days=1)
    cut = dt.date(2026, 11, 22)
    strong_before = [x for x in nights if x[0] < cut and x[2] >= 5]
    strong_after = [x for x in nights if x[0] >= cut and x[2] >= 5]
    print("\nnights with morning inversion >= 5 C, before Nov 22:",
          [(x[0].isoformat()[5:], x[1], round(x[2], 1)) for x in strong_before])
    print("after:", [(x[0].isoformat()[5:], x[1], round(x[2], 1)) for x in strong_after])
    hi = 300
    a_ = sum(1 for x in strong_before if x[1] >= hi)
    c_ = sum(1 for x in strong_after if x[1] >= hi)
    p = fisher_greater(a_, len(strong_before) - a_, c_, len(strong_after) - c_)
    print(f"over {hi} relays: {a_} of {len(strong_before)} before, {c_} of {len(strong_after)} after; "
          f"one-tailed Fisher p = {p:.4f}")

    # --- surface weather, daily ---------------------------------------------
    wx = load_weather(frames)
    wd = collections.defaultdict(list)
    for k, v in wx.items():
        wd[k[:10]].append(v)
    print("\nUTC day  N3DXC tmin tmax  pressure  gust  | relayed by four")
    for d in days:
        if "2026-11-15" <= d <= "2026-11-25" or "2026-12-14" <= d:
            w = wd.get(d)
            if not w:
                continue
            T = [x["t"] for x in w if x["t"] is not None]
            G = [x["g"] for x in w if x["g"] is not None]
            print(f"{d[5:]}  {min(T):9d} {max(T):4d}  {sum(x['b'] for x in w)/len(w):8.1f} {max(G):5d}  | {relay4[d]:5d}")

    figures(out, rows, days, total, via, relay4, kc, nights, cut)


def figures(out, rows, days, total, via, relay4, kc, nights, cut):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    import numpy as np

    plt.rcParams.update({"font.size": 11, "axes.spines.top": False,
                         "axes.spines.right": False})
    X = [dt.date.fromisoformat(d) for d in days]
    blue, orange, green, purple, gray = "#2a7ae2", "#f07a2a", "#14b88a", "#8a4fd8", "#555555"

    # 1. daily by path
    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=120)
    ax.plot(X, [total[d] for d in days], color=gray, lw=2, label="All packets heard")
    ax.plot(X, [via[("KE4MHE-10", d)] for d in days], color=blue, lw=2, label="KE4MHE-10")
    ax.plot(X, [relay4[d] for d in days], color=purple, lw=2,
            label="Relayed by N3DXC-2, N3SNN-3, W3VO-1, K3DNA")
    ax.plot(X, [via[("WO3T-1", d)] for d in days], color=orange, lw=2, label="WO3T-1")
    ax.plot(X, [via[("W3YA-1", d)] for d in days], color=green, lw=2, label="W3YA-1")
    ax.plot(X, [kc[d] for d in days], color=purple, lw=1.5, ls=":", label="KC3DES-10's own packets")
    ax.axvspan(dt.date(2026, 11, 5), dt.date(2026, 11, 6), color="#eeeeee")
    ax.text(dt.date(2026, 11, 5), ax.get_ylim()[1] * 0.97, "my mast down", color=gray, fontsize=9, va="top")
    ax.set_ylabel("Packets heard per UTC day")
    ax.set_title("Packets my iGate heard, by the digipeater it heard them through, Nov 1 to Dec 17 2026",
                 loc="left", fontsize=12)
    ax.grid(axis="y", color="#e5e5e5")
    ax.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %-d"))
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=3, frameon=False, fontsize=9.5)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "daily_by_path.png"))
    plt.close(fig)

    # 2. heatmap, relays by the four, UTC day x local hour
    grid = np.zeros((24, len(days)))
    idx = {d: i for i, d in enumerate(days)}
    for r in rows:
        if r["hd"] in FOUR and r["source"] != r["hd"]:
            h = (int(r["isotime"][11:13]) - 5) % 24
            grid[h, idx[r["day"]]] += 1
    fig, ax = plt.subplots(figsize=(10, 4.6), dpi=120)
    im = ax.imshow(np.sqrt(grid), aspect="auto", origin="lower", cmap="Purples",
                   extent=[mdates.date2num(X[0]), mdates.date2num(X[-1]) + 1, 0, 24])
    ax.xaxis_date()
    ax.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %-d"))
    ax.set_yticks([0, 6, 12, 18, 24])
    ax.set_yticklabels(["00:00", "06:00", "12:00", "18:00", "24:00"])
    ax.set_ylabel("Local time (EST), hour received")
    ax.set_title("Packets relayed to my iGate by N3DXC-2, N3SNN-3, W3VO-1 and K3DNA, per hour",
                 loc="left", fontsize=12)
    cb = fig.colorbar(im, ax=ax, pad=0.01)
    ticks = [0, 10, 50, 100, 200, 400]
    cb.set_ticks([math.sqrt(t) for t in ticks])
    cb.set_ticklabels([str(t) for t in ticks])
    cb.set_label("Packets in the hour (square-root scale)")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "relays_by_hour.png"))
    plt.close(fig)

    # 3. inversion vs overnight relays
    fig, ax = plt.subplots(figsize=(8, 5), dpi=120)
    bx = [x for x in nights if x[0] < cut]
    ax_ = [x for x in nights if x[0] >= cut]
    ax.scatter([x[2] for x in bx], [x[1] for x in bx], color=purple, label="Nights of Nov 1 to Nov 21", zorder=3)
    ax.scatter([x[2] for x in ax_], [x[1] for x in ax_], facecolors="none", edgecolors=gray,
               label="Nights of Nov 22 to Dec 15", zorder=3)
    ax.axvline(5, color="#bbbbbb", ls="--", lw=1)
    ax.set_xlabel("Next-morning inversion strength, mean of Pittsburgh and Sterling 12Z soundings (\u00b0C)")
    ax.set_ylabel("Packets relayed by the four, 21:00 to 06:00 local")
    ax.set_title("Overnight relays against the morning temperature inversion", loc="left", fontsize=12)
    ax.grid(color="#eeeeee")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "inversion_vs_overnight.png"))
    plt.close(fig)


if __name__ == "__main__":
    main(sys.argv)
