#!/usr/bin/env python3
"""Parked stops of the Santa trackers, for the blog article
`aprs-returning-digipeaters-2026-12`.

A parked tracker sends on a fixed interval, so it becomes a fixed test
transmitter: the interval slots between the first and last transmission
decoded at a stop estimate how many were sent, and the decoded transmissions
show how many arrived. The interval differs by tracker (SANTAW 15 s, SANTAE
17 s, SANTAA 11 s), so it is taken per run as the most common gap.

  stop          consecutive transmissions (santa_maps.transmissions) reporting
                speed 0, each within RADIUS_KM of the stop's first position
  sent          1 + sum over gaps of max(1, round(gap / interval))
  decoded       transmissions decoded at least once, any path
  direct        transmissions with a copy heard with no digipeater

This reproduces four of the six stops in the 2026-12-19 update exactly; the
two December 19 SANTAW stops come out a few transmissions different with the
same percentages.

Prints every stop of at least MIN_TX transmissions, nearest first.

Usage:
  santa_stops.py LOGS
"""
import collections
import math
import sys

from returning_digis_maps import STATION, km
from santa_maps import load, runs_of, short_day, transmissions

RADIUS_KM = 0.05
MIN_TX = 30


def bearing(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def interval(tx):
    gaps = [round((b[0]["t"] - a[0]["t"]).total_seconds()) for a, b in zip(tx, tx[1:])]
    return collections.Counter(gaps).most_common(1)[0][0]


def stops(copies):
    """Returns (interval_s, [stop, ...]), each stop a list of transmissions."""
    tx = sorted((g for g in transmissions(copies) if g[0]["lat"] is not None),
                key=lambda g: g[0]["t"])
    out, cur = [], []
    for g in tx:
        pos = (g[0]["lat"], g[0]["lon"])
        parked = g[0]["key"][2] in ("0.0", "0")
        if cur and (not parked or km((cur[0][0]["lat"], cur[0][0]["lon"]), pos) > RADIUS_KM):
            out.append(cur)
            cur = []
        if parked:
            cur.append(g)
    if cur:
        out.append(cur)
    return interval(tx), [s for s in out if len(s) >= MIN_TX]


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    me = (STATION[1], STATION[2])
    rows = []
    for (tracker, day), copies in runs_of(load(argv[1])).items():
        iv, found = stops(copies)
        for s in found:
            pos = (s[0][0]["lat"], s[0][0]["lon"])
            t0, t1 = s[0][0]["t"], s[-1][0]["t"]
            sent = 1 + sum(max(1, round((b[0]["t"] - a[0]["t"]).total_seconds() / iv))
                           for a, b in zip(s, s[1:]))
            direct = sum(1 for g in s if any(c["path"] == "direct" for c in g))
            rows.append((km(me, pos), tracker, day, bearing(me, pos), t0, t1, sent, len(s), direct))
    print("run              km   bearing  from-to UTC        minutes  sent  decoded      direct")
    for d, tracker, day, brg, t0, t1, sent, n, direct in sorted(rows):
        mins = (t1 - t0).total_seconds() / 60
        print(f"{tracker}, {short_day(day):6s} {d:5.1f}  {brg:5.0f}   {t0:%H:%M}-{t1:%H:%M}  {mins:6.0f}  "
              f"{sent:5d}  {n:4d} ({100 * n / sent:3.0f}%)  {direct:4d} ({100 * direct / sent:3.0f}%)")


if __name__ == "__main__":
    main(sys.argv)
