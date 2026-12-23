#!/usr/bin/env python3
"""Folium map of the digipeaters near my iGate, for the blog draft
`aprs-channel-load-2026-12`.

Each digipeater is joined to my iGate by a thin line. Color is the site
(mountaintop or residential fill-in). Each label gives the distance and the
number of other stations' packets it repeated to me over the log, counted from
OUTDIR/events.csv.gz (an rx frame whose sender is the digipeater and whose
source is someone else). Positions and the position rules are the ones in
returning_digis_maps.py: my iGate at its grid-square center, W3TM-10 to 3
decimals at its operator's preference, the mountaintop sites where their own
beacons put them.

Usage:
  channel_load_map.py OUTDIR
Writes OUTDIR/aprs_channel_load_2026-12_digipeaters_map.html.
"""
import os
import sys

import folium
import pandas as pd

from returning_digis_maps import DIGIS, HOME_ROUNDED, STATION, km, legend, station

NEAR = ["W3TM-10", "W3YA-1", "K3DNA", "WO3T-1", "KE4MHE-10", "W3VO-1", "N3SNN-3", "N3DXC-2"]
RESIDENTIAL = {"W3TM-10"}
LEFT = {"W3TM-10": 30, "W3YA-1": 6}   # label to the left, vertical anchor in px
COLOR = {"mountaintop": "#2a7ae2", "residential": "#f07a2a"}


def position(name):
    if name in HOME_ROUNDED:
        return HOME_ROUNDED[name]
    lat, lon = DIGIS[name][:2]
    return lat, lon


def relayed(out):
    ev = pd.read_csv(os.path.join(out, "events.csv.gz"), usecols=["kind", "src", "sender"])
    rx = ev[(ev["kind"] == "rx") & (ev["sender"] != ev["src"])]
    return rx["sender"].value_counts().reindex(NEAR, fill_value=0)


def label(m, lat, lon, name, d, n, left=None):
    """Two-line label: call and distance, then packets repeated. Right of the
    dot unless `left` (a vertical anchor in px) puts it to the left."""
    align, anchor = ("right", (178, left)) if left is not None else ("left", (-10, 16))
    html = (f'<div style="font: 12px/1.25 sans-serif; color:#1f2328; text-align:{align}; '
            f'text-shadow: 0 0 3px #fff, 0 0 3px #fff, 0 0 3px #fff; white-space:nowrap">'
            f'<b>{name}</b> {d:.0f} km<br>{n:,} packets</div>')
    folium.Marker((lat, lon), icon=folium.DivIcon(icon_size=(170, 32), icon_anchor=anchor,
                                                  html=html)).add_to(m)


def digis_map(out):
    counts = relayed(out)
    m = folium.Map(location=(40.85, -78.15), zoom_start=9, tiles="OpenStreetMap",
                   control_scale=True)
    me = (STATION[1], STATION[2])
    for name in NEAR:
        lat, lon = position(name)
        site = "residential" if name in RESIDENTIAL else "mountaintop"
        d, n = km(me, (lat, lon)), int(counts[name])
        tip = f"{name}: {d:.1f} km, {site}, {n:,} packets repeated to me"
        folium.PolyLine([me, (lat, lon)], color=COLOR[site], weight=2, opacity=0.9,
                        tooltip=tip).add_to(m)
        folium.CircleMarker((lat, lon), radius=7, color="#000", weight=1, fill=True,
                            fill_color=COLOR[site], fill_opacity=1, tooltip=tip).add_to(m)
        label(m, lat, lon, name, d, n, LEFT.get(name))   # crowded near my iGate: left
    station(m)
    legend(m, "Digipeaters near my iGate", [
        ("Mountaintop site", COLOR["mountaintop"]),
        ("Residential fill-in, antenna height unknown", COLOR["residential"]),
        ("My iGate, grid-square center", "#d62728"),
        ("Packets: other stations' packets it repeated to me, Nov 9 to Dec 20", "#888"),
    ])
    path = os.path.join(out, "aprs_channel_load_2026-12_digipeaters_map.html")
    m.save(path)
    print(counts.to_string())
    return path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(digis_map(sys.argv[1]))
