#!/usr/bin/env python3
"""Two folium maps for the blog article `aprs-returning-digipeaters-2026-12`.

  1. The digipeaters in that article, relative to this station.
  2. SANTAE's test run on 2026-12-16, every copy my station decoded, colored
     by the path it arrived by: directly from the tracker, or through which
     digipeater.

Positions:
  * This station is plotted at its grid-square center, the position it
    beacons, never more precisely.
  * Digipeaters on mountaintop sites are plotted where their own beacons put
    them, which is public on every APRS map.
  * W3TM-10 is plotted to 3 decimals (about 100 m), at its operator's
    preference: the position is public in his own beacon.

Usage:
  returning_digis_maps.py LOGS OUTDIR [ZOOMDIR]
ZOOMDIR, if given, also gets a closer SANTAE view around State College, used
only to make the static figure.
Writes OUTDIR/aprs_returning_digipeaters_2026-12_digis_map.html and
OUTDIR/aprs_returning_digipeaters_2026-12_santae_map.html.
"""
import csv
import glob
import math
import os
import sys

import folium

STATION = ("My iGate, KD3CCO-10 (grid-square center)", 40.7708, -77.7917)

# name: (lat, lon, role, color, note). Positions from each station's own
# beacon in the dated log, 2026-11-01 to 2026-12-17.
DIGIS = {
    "K3DNA":     (40.5383, -77.7506, "returned", "#8a4fd8", "Lewistown, 146.910"),
    "W3VO-1":    (40.5680, -78.4448, "returned", "#8a4fd8", "Wopsy Mountain, Altoona"),
    "N3SNN-3":   (41.3883, -78.1263, "returned", "#8a4fd8", "Cameron County"),
    "N3DXC-2":   (40.7968, -78.9695, "returned", "#8a4fd8", ""),
    "KE4MHE-10": (41.1995, -77.4315, "gone", "#2a7ae2", "not relaying to me since Dec 7"),
    "WO3T-1":    (40.4967, -78.1320, "steady", "#f07a2a", "Tussey Mountain"),
    "W3YA-1":    (40.7173, -77.8922, "steady", "#14b88a", "Pine Grove Mountain"),
    "KC3DES-10": (40.2830, -78.8415, "new", "#b0479c", "new Dec 11, repeater objects"),
}
HOME_ROUNDED = {"W3TM-10": (round(40.7975, 3), round(-77.849, 3))}

PATH_STYLE = {              # path: (label, color, radius) -- largest drawn first
    "direct":  ("Copied directly from SANTAE", "#d62728", 9),
    "WO3T-1":  ("Through WO3T-1", "#f07a2a", 7),
    "W3YA-1":  ("Through W3YA-1", "#14b88a", 5),
    "W3TM-10": ("Through W3TM-10", "#2a7ae2", 3.5),
    "W3VO-1":  ("Through W3VO-1", "#8a4fd8", 3.5),
}


def km(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return 6371.0 * math.acos(min(1.0, c))


def label(m, lat, lon, text, color="#1f2328", dy=-14):
    folium.Marker(
        (lat, lon),
        icon=folium.DivIcon(
            icon_size=(220, 18), icon_anchor=(-8, -dy),
            html=f'<div style="font: 600 12px sans-serif; color:{color}; '
                 f'text-shadow: 0 0 3px #fff, 0 0 3px #fff; white-space:nowrap">{text}</div>'),
    ).add_to(m)


def station(m, size=11):
    _, lat, lon = STATION
    folium.RegularPolygonMarker(
        (lat, lon), number_of_sides=5, radius=size, rotation=-18,
        color="#000", weight=1.5, fill=True, fill_color="#d62728", fill_opacity=1,
        tooltip=STATION[0]).add_to(m)
    label(m, lat, lon, "My iGate", "#000")


def legend(m, title, items):
    rows = "".join(
        f'<div><span style="display:inline-block;width:12px;height:12px;border-radius:6px;'
        f'background:{c};margin-right:6px;vertical-align:middle"></span>{t}</div>'
        for t, c in items)
    html = (f'<div style="position:fixed;bottom:44px;left:12px;z-index:9999;background:#fff;'
            f'padding:8px 10px;border:1px solid #bbb;border-radius:4px;font:12px sans-serif;'
            f'line-height:1.6"><b>{title}</b>{rows}</div>')
    m.get_root().html.add_child(folium.Element(html))


def digis_map(out):
    m = folium.Map(location=(40.80, -78.15), zoom_start=9, tiles="OpenStreetMap",
                   control_scale=True)
    me = (STATION[1], STATION[2])
    for name, (lat, lon, role, color, note) in DIGIS.items():
        d = km(me, (lat, lon))
        dash = None if role in ("returned", "steady") else "6 6"
        folium.PolyLine([me, (lat, lon)], color=color, weight=2.5, opacity=0.8,
                        dash_array=dash, tooltip=f"{name}: {d:.0f} km").add_to(m)
        folium.CircleMarker((lat, lon), radius=7, color="#000", weight=1, fill=True,
                            fill_color=color, fill_opacity=1,
                            tooltip=f"{name}, {d:.0f} km. {note}").add_to(m)
        label(m, lat, lon, f"{name} ({d:.0f} km)", color)
    station(m)
    legend(m, "Digipeaters and my iGate", [
        ("Back since Dec 15 to 17: K3DNA, W3VO-1, N3SNN-3, N3DXC-2", "#8a4fd8"),
        ("KE4MHE-10, not relaying to me since Dec 7 (dashed)", "#2a7ae2"),
        ("WO3T-1, steady throughout", "#f07a2a"),
        ("W3YA-1, steady throughout", "#14b88a"),
        ("KC3DES-10, new Dec 11 (dashed)", "#b0479c"),
        ("My iGate, grid-square center", "#d62728"),
    ])
    path = os.path.join(out, "aprs_returning_digipeaters_2026-12_digis_map.html")
    m.save(path)
    return path


def santae_map(logs, out, center=(40.66, -78.05), zoom=10, name="santae"):
    rows = []
    with open(os.path.join(logs, "2026-12-16.log"), newline="", errors="replace") as fh:
        for r in csv.DictReader(fh):
            if r.get("source") != "SANTAE" or not r.get("latitude"):
                continue
            hd = (r.get("heard") or "").rstrip("?")
            rows.append((("direct" if hd == "SANTAE" else hd),
                         float(r["latitude"]), float(r["longitude"]), r["isotime"]))
    m = folium.Map(location=center, zoom_start=zoom, tiles="OpenStreetMap",
                   control_scale=True)
    counts = {}
    for path, (lab, color, radius) in PATH_STYLE.items():
        pts = [r for r in rows if r[0] == path]
        counts[path] = len(pts)
        g = folium.FeatureGroup(name=f"{lab} ({len(pts)})")
        for _, lat, lon, t in pts:
            folium.CircleMarker((lat, lon), radius=radius, color=color, weight=1.5,
                                fill=True, fill_color=color, fill_opacity=0.55,
                                tooltip=f"{lab}, {t[11:19]} UTC").add_to(g)
        g.add_to(m)
    other = [r for r in rows if r[0] not in PATH_STYLE]
    assert not other, f"unstyled paths: {set(r[0] for r in other)}"

    for digi in ("WO3T-1", "W3YA-1", "W3VO-1"):
        lat, lon = DIGIS[digi][:2]
        color = PATH_STYLE[digi][1]
        folium.RegularPolygonMarker((lat, lon), number_of_sides=3, radius=10, color="#000",
                                    weight=1, fill=True, fill_color=color, fill_opacity=1,
                                    tooltip=digi).add_to(m)
        label(m, lat, lon, digi, color)
    lat, lon = HOME_ROUNDED["W3TM-10"]
    folium.RegularPolygonMarker((lat, lon), number_of_sides=3, radius=10, color="#000",
                                weight=1, fill=True, fill_color=PATH_STYLE["W3TM-10"][1],
                                fill_opacity=1,
                                tooltip="W3TM-10").add_to(m)
    label(m, lat, lon, "W3TM-10", PATH_STYLE["W3TM-10"][1], dy=6)
    station(m)
    folium.LayerControl(collapsed=False).add_to(m)
    legend(m, f"SANTAE, Dec 16 2026, {len(rows)} copies decoded", [
        (f"{PATH_STYLE[p][0]} ({counts[p]})", PATH_STYLE[p][1]) for p in PATH_STYLE
    ] + [("Triangles: those digipeaters. Pentagon: my iGate", "#555")])
    path = os.path.join(out, f"aprs_returning_digipeaters_2026-12_{name}_map.html")
    m.save(path)
    return path, counts


def main(argv):
    if len(argv) not in (3, 4):
        sys.exit(__doc__)
    logs, out = argv[1:3]
    os.makedirs(out, exist_ok=True)
    print(digis_map(out))
    print(*santae_map(logs, out))
    if len(argv) == 4:      # a closer view around State College, for a static figure only
        print(*santae_map(logs, argv[3], center=(40.785, -77.86), zoom=13, name="santae_zoom"))


if __name__ == "__main__":
    main(sys.argv)
