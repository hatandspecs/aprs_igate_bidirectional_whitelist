#!/usr/bin/env python3
"""Santa tracker runs, every copy this station decoded, for the blog article
`aprs-returning-digipeaters-2026-12` (update of 2026-12-19).

Runs are found in the dated packet logs: each UTC day with packets from SANTAE,
SANTAW or SANTAA is one run. Nothing about them is hard-coded except the tracker
calls, so the December 24 event is picked up by rerunning this.

Writes to OUTDIR:
  aprs_returning_digipeaters_2026-12_santa_map.html
      every run on one map: color is the path a copy arrived by, shape is the
      tracker (circle SANTAE, square SANTAW). The layer control is a tree,
      tracker > day > path, so a tracker, a day or one path can be switched.
  aprs_returning_digipeaters_2026-12_santa_runs_map.html
      the same copies colored by run, for the overview figure.
  aprs_returning_digipeaters_2026-12_santa_<tracker>_<mmdd>_map.html
      one run, colored by path, in the style of the 2026-12-16 SANTAE figure.
and prints a table per run: copies by path, transmissions, direct reach.

Map positions follow returning_digis_maps.py: this station at its grid-square
center, digipeaters at their own beacons, W3TM-10 to 3 decimals.

Usage:
  santa_maps.py LOGS OUTDIR
"""
import collections
import csv
import datetime as dt
import glob
import os
import sys

import folium
from folium.plugins import TreeLayerControl

from returning_digis_maps import (DIGIS, HOME_ROUNDED, PATH_STYLE, STATION, km,
                                  label, legend, station)

TRACKERS = ("SANTAE", "SANTAW", "SANTAA")
SHAPE = {"SANTAE": "circle", "SANTAW": "square", "SANTAA": "diamond"}
SHAPE_WORD = {"circle": "circles", "square": "squares", "diamond": "diamonds"}
GLYPH = {"circle": "&#9679;", "square": "&#9632;", "diamond": "&#9670;"}


def shapes_line(trackers):
    """Legend line naming each tracker's shape, e.g. 'Circles: SANTAE. Squares: SANTAW'."""
    return ". ".join(f"{SHAPE_WORD[SHAPE[t]].capitalize()}: {t}" for t in trackers)
STYLE = dict(PATH_STYLE)
STYLE["N3DXC-2"] = ("Through N3DXC-2", "#b8860b", 3.5)
RUN_COLORS = ["#d62728", "#2a7ae2", "#14b88a", "#8a4fd8", "#f07a2a", "#555555"]
TX_WINDOW_S = 8           # relays land 0-5 s after the direct copy; the tracker sends every 15 s
PREFIX = "aprs_returning_digipeaters_2026-12"


def load(logs):
    rows = []
    for f in sorted(glob.glob(os.path.join(logs, "*.log"))):
        with open(f, newline="", errors="replace") as fh:
            for r in csv.DictReader(fh):
                if r.get("source") not in TRACKERS:
                    continue
                heard = (r.get("heard") or "").rstrip("?")   # Dire Wolf marks guesses
                t = dt.datetime.fromisoformat(r["isotime"].replace("Z", "+00:00"))
                rows.append(dict(
                    tracker=r["source"], day=t.date().isoformat(), t=t,
                    path="direct" if heard == r["source"] else heard,
                    lat=float(r["latitude"]) if r.get("latitude") else None,
                    lon=float(r["longitude"]) if r.get("longitude") else None,
                    key=(r["latitude"], r["longitude"], r["speed"], r["course"],
                         r["comment"], r["status"])))
    return rows


def transmissions(copies):
    """Group one run's copies into transmissions: same content within TX_WINDOW_S."""
    groups = []
    open_by_key = {}
    for c in sorted(copies, key=lambda c: c["t"]):
        g = open_by_key.get(c["key"])
        if g and (c["t"] - g[0]["t"]).total_seconds() <= TX_WINDOW_S:
            g.append(c)
        else:
            g = [c]
            groups.append(g)
            open_by_key[c["key"]] = g
    return groups


def runs_of(rows):
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["tracker"], r["day"])].append(r)
    return dict(sorted(by.items(), key=lambda kv: kv[0][1]))


def short_day(day):
    d = dt.date.fromisoformat(day)
    return f"{d:%b} {d.day}"


def report(run, copies):
    tracker, day = run
    me = (STATION[1], STATION[2])
    paths = collections.Counter(c["path"] for c in copies)
    pos = collections.Counter(c["path"] for c in copies if c["lat"] is not None)
    tx = transmissions(copies)
    direct_only = sum(1 for g in tx if {c["path"] for c in g} == {"direct"})
    direct_and = sum(1 for g in tx if "direct" in {c["path"] for c in g}) - direct_only
    digi_only = collections.Counter(
        "+".join(sorted({c["path"] for c in g})) for g in tx
        if "direct" not in {c["path"] for c in g})
    d = sorted(km(me, (c["lat"], c["lon"])) for c in copies
               if c["path"] == "direct" and c["lat"] is not None)
    within10 = sum(1 for x in d if x <= 10)
    t0, t1 = min(c["t"] for c in copies), max(c["t"] for c in copies)
    hours = collections.Counter(c["t"].hour for c in copies)
    print(f"\n== {tracker} {day}: {t0:%H:%M:%S} to {t1:%H:%M:%S} UTC")
    print(f"   copies {len(copies)}, with a position {sum(pos.values())}")
    for p, n in paths.most_common():
        print(f"   {p:9s} {n:4d} copies, {pos[p]:4d} with a position")
    print(f"   transmissions {len(tx)}: copied directly {direct_only + direct_and} "
          f"({direct_only} directly only, {direct_and} directly and through a digipeater), "
          f"only through a digipeater {sum(digi_only.values())} {dict(digi_only.most_common())}")
    if d:
        print(f"   direct copies with a position: {len(d)}, within 10 km {within10}, "
              f"farthest {d[-1]:.1f} km")
    print("   copies by UTC hour:", dict(sorted(hours.items())))
    return paths, pos


def marker(tracker, lat, lon, radius, color, tooltip):
    if SHAPE[tracker] in ("square", "diamond"):
        return folium.RegularPolygonMarker(
            (lat, lon), number_of_sides=4, rotation=45 if SHAPE[tracker] == "square" else 0,
            radius=radius * 1.15,
            color=color, weight=1.5, fill=True, fill_color=color, fill_opacity=0.55,
            tooltip=tooltip)
    return folium.CircleMarker((lat, lon), radius=radius, color=color, weight=1.5,
                               fill=True, fill_color=color, fill_opacity=0.55,
                               tooltip=tooltip)


def digis(m, used):
    for digi in used:
        if digi in HOME_ROUNDED:
            lat, lon = HOME_ROUNDED[digi]
        elif digi in DIGIS:
            lat, lon = DIGIS[digi][:2]
        else:
            continue
        color = STYLE[digi][1]
        folium.RegularPolygonMarker((lat, lon), number_of_sides=3, radius=10, color="#000",
                                    weight=1, fill=True, fill_color=color, fill_opacity=1,
                                    tooltip=digi).add_to(m)
        label(m, lat, lon, digi, color, dy=6 if digi == "W3TM-10" else -14)


def new_map(points):
    m = folium.Map(tiles="OpenStreetMap", control_scale=True)
    lats = [p[0] for p in points] + [STATION[1]]
    lons = [p[1] for p in points] + [STATION[2]]
    m.fit_bounds([(min(lats), min(lons)), (max(lats), max(lons))], padding=(30, 30))
    return m


def used_digis(copies):
    return [p for p in STYLE if p != "direct" and any(c["path"] == p for c in copies)]


def path_layers(m, run, copies, prefix="", control=True):
    """One FeatureGroup per path. Returns [(path, label, count, group)]."""
    tracker, day = run
    layers = []
    for path, (lab, color, radius) in STYLE.items():
        pts = [c for c in copies if c["path"] == path and c["lat"] is not None]
        if not pts:
            continue
        if path == "direct":
            lab = f"Copied directly from {tracker}"
        g = folium.FeatureGroup(name=f"{prefix}{lab} ({len(pts)})", control=control)
        for c in pts:
            marker(tracker, c["lat"], c["lon"], radius, color,
                   f"{tracker}, {short_day(day)}, {lab}, {c['t']:%H:%M:%S} UTC").add_to(g)
        g.add_to(m)
        layers.append((path, lab, len(pts), g))
    other = {c["path"] for c in copies} - set(STYLE)
    assert not other, f"unstyled paths: {other}"
    return layers


def swatch(tracker, color):
    glyph = GLYPH[SHAPE[tracker]]
    return f'<span style="color:{color};font-size:15px">{glyph}</span>'


def run_map(run, copies, out):
    tracker, day = run
    pos = [(c["lat"], c["lon"]) for c in copies if c["lat"] is not None]
    m = new_map(pos)
    counts = {p: n for p, _, n, _ in path_layers(m, run, copies)}
    digis(m, used_digis(copies))
    station(m)
    folium.LayerControl(collapsed=False).add_to(m)
    items = []
    for p, n in counts.items():
        lab = f"Copied directly from {tracker}" if p == "direct" else STYLE[p][0]
        items.append((f"{lab} ({n})", STYLE[p][1]))
    shape = SHAPE_WORD[SHAPE[tracker]].capitalize()
    legend(m, f"{tracker}, {short_day(day)} 2026, {len(pos)} copies decoded", items + [
        (f"{shape}: {tracker} copies. Triangles: digipeaters. Pentagon: my iGate", "#555")])
    d = dt.date.fromisoformat(day)
    path = os.path.join(out, f"{PREFIX}_santa_{tracker.lower()}_{d:%m%d}_map.html")
    m.save(path)
    return path


def all_runs_map(runs, out):
    """Layers as a tree, tracker > day > path, each node with a select-all box."""
    allpos = [(c["lat"], c["lon"]) for cs in runs.values() for c in cs if c["lat"] is not None]
    m = new_map(allpos)
    trackers = {}
    for run, copies in runs.items():
        tracker, day = run
        layers = path_layers(m, run, copies, control=False)
        n = sum(k for _, _, k, _ in layers)
        trackers.setdefault(tracker, []).append({
            "label": f"{short_day(day)} ({n} copies)",
            "select_all_checkbox": True,
            "collapsed": True,
            "children": [{"label": f"{swatch(tracker, STYLE[p][1])} "
                                   f"{'Copied directly' if p == 'direct' else lab} ({k})",
                          "layer": g} for p, lab, k, g in layers],
        })
    tree = {"label": "Santa trackers", "select_all_checkbox": "All", "children": [
        {"label": f"{t} ({SHAPE_WORD[SHAPE[t]]})",
         "select_all_checkbox": True, "children": days}
        for t, days in trackers.items()]}
    digis(m, used_digis([c for cs in runs.values() for c in cs]))
    station(m)
    TreeLayerControl(overlay_tree=tree, collapsed=False).add_to(m)
    items = [(STYLE[p][0] if p != "direct" else "Copied directly from the tracker", STYLE[p][1])
             for p in STYLE
             if any(c["path"] == p for cs in runs.values() for c in cs)]
    legend(m, "Santa trackers: color is the path", items + [
        (shapes_line(trackers), "#555"),
        ("Layers, top right: tracker, then day (+ opens it), then path", "#555"),
        ("Triangles: digipeaters. Pentagon: my iGate", "#555")])
    path = os.path.join(out, f"{PREFIX}_santa_map.html")
    m.save(path)
    return path


def digi_positions(copies):
    out = []
    for d in used_digis(copies):
        if d in HOME_ROUNDED:
            out.append(HOME_ROUNDED[d])
        elif d in DIGIS:
            out.append(DIGIS[d][:2])
    return out


def by_run_map(runs, out, focus=None, name="santa_runs"):
    """focus: a tracker call; the view then fits that tracker's copies only."""
    every = [c for cs in runs.values() for c in cs]
    allpos = [(c["lat"], c["lon"]) for c in every if c["lat"] is not None]
    if focus:
        m = new_map([(c["lat"], c["lon"]) for c in every
                     if c["tracker"] == focus and c["lat"] is not None])
    else:
        m = new_map(allpos + digi_positions(every))     # every digipeater on screen
    items = []
    for i, (run, copies) in enumerate(runs.items()):
        tracker, day = run
        color = RUN_COLORS[i % len(RUN_COLORS)]
        pts = [c for c in copies if c["lat"] is not None]
        lab = f"{tracker}, {short_day(day)} ({len(pts)} copies)"
        g = folium.FeatureGroup(name=lab)
        radius = max(3.0, 7.0 - 2.0 * i)   # earlier runs larger: overlaps show as rings
        for c in pts:
            marker(tracker, c["lat"], c["lon"], radius, color,
                   f"{tracker}, {short_day(day)}, {c['t']:%H:%M:%S} UTC").add_to(g)
        g.add_to(m)
        items.append((lab, color))
    digis(m, used_digis([c for cs in runs.values() for c in cs]))
    station(m)
    folium.LayerControl(collapsed=False).add_to(m)
    legend(m, "Santa tracker runs my iGate decoded", items + [
        (shapes_line(dict.fromkeys(t for t, _ in runs)), "#555"),
        ("Triangles: digipeaters. Pentagon: my iGate", "#555")])
    path = os.path.join(out, f"{PREFIX}_{name}_map.html")
    m.save(path)
    return path


def main(argv):
    if len(argv) != 3:
        sys.exit(__doc__)
    logs, out = argv[1:3]
    os.makedirs(out, exist_ok=True)
    runs = runs_of(load(logs))
    for run, copies in runs.items():
        report(run, copies)
        print(run_map(run, copies, out))
    print(all_runs_map(runs, out))
    print(by_run_map(runs, out))
    if any(t == "SANTAW" for t, _ in runs):     # a closer view, for a static figure only
        print(by_run_map(runs, out, focus="SANTAW", name="santa_runs_zoom"))
    if any(t == "SANTAA" for t, _ in runs):
        print(by_run_map(runs, out, focus="SANTAA", name="santa_runs_santaa_zoom"))


if __name__ == "__main__":
    main(sys.argv)
