#!/usr/bin/env python3
"""Score the 2026-12-18 baud-offset runs against W3YA-1, from the Pi's Direwolf log.

Two runs, both from `w3ya_baud_sweep.sh`, frames named to W3YA-1 by
`w3ya_matrix.py`, message format to TESTLEN:

  +-1% run    blocks A 1200, P 1212, M 1188, B 1200; 76, 83, 89 B; 6 each
  step sweep  blocks C 1200, D 1182, E 1218, F 1170, G 1230, H 1242,
              I 1164, J 1254, K 1200; 76 B only; 6 each

Lengths are the frame as sent, path `W3YA-1` unused, which is the frame
W3YA-1 receives: naming it puts its address in the frame already, and the
relay only sets the has-been-repeated bit (checked byte for byte).

Direwolf sets transmit and receive rate together, so in every offset block
this station also received W3YA-1's relays (sent at W3YA-1's own rate) with
its demodulator set off. The slicer count on each relay's audio-level line
(how many of Direwolf's nine decoders copied it) measures how much margin the
receiver had, and is reported beside each block for that reason.

  w3ya_baud_report.py DIREWOLF_LOG OUTDIR

The log is archived as
archive-2026-11-28/experiments-2026-12-18/direwolf-2026-12-18-baud.log.gz.
"""
import collections
import gzip
import os
import re
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

BLUE, INK, INK2, GRID = "#257de0", "#191919", "#666666", "#e6e6e6"
BAUD = {"A": 1200, "P": 1212, "M": 1188, "B": 1200,
        "C": 1200, "D": 1182, "E": 1218, "F": 1170, "G": 1230,
        "H": 1242, "I": 1164, "J": 1254, "K": 1200}
ANSI = re.compile(r"\x1b\[[0-9;]*m")
TEST = re.compile(r"^\[(0L|0\.\d+)[^\]]*\] KD3CCO-10>APDW18,W3YA-1(\*?)::TESTLEN  :([A-Z]) w3ya (\S*)")
LEVEL = re.compile(r"W3YA-1 audio level = (\d+)\((\d+)/(\d+)\)\s+(\S+)")


def onair(info_len):
    return 7 * 3 + 1 + 1 + info_len + 4


def main(argv):
    log, outdir = argv[1], argv[2]
    os.makedirs(outdir, exist_ok=True)
    op = gzip.open if log.endswith(".gz") else open
    lines = [ANSI.sub("", l) for l in op(log, "rt", encoding="latin-1").read().splitlines()]
    sent, rel = {}, {}
    for i, l in enumerate(lines):
        m = TEST.match(l)
        if not m or m.group(3) not in BAUD:
            continue
        info = l.split("::", 1)[1]
        key = (m.group(3), info)
        if m.group(2):
            sl = None
            for j in range(i - 1, max(i - 4, 0), -1):
                k = LEVEL.search(lines[j])
                if k:
                    sl = k.group(4).count("|")
                    break
            rel[key] = sl
        elif m.group(1) == "0L":
            sent[key] = onair(len(info.encode("latin-1")) + 1)    # + the leading ':'
    grid = collections.defaultdict(lambda: [0, 0, []])
    for (mk, info), L in sent.items():
        g = grid[(mk, L)]
        g[0] += 1
        if (mk, info) in rel:
            g[1] += 1
            g[2].append(rel[(mk, info)])
    print("block  baud  offset   bytes  relayed  slicers on each relay (of 9)")
    for mk in BAUD:
        for L in sorted({k[1] for k in grid if k[0] == mk}):
            n, r, s = grid[(mk, L)]
            print(f"  {mk}    {BAUD[mk]}  {100*(BAUD[mk]/1200-1):+5.1f}%   {L:3d}    {r}/{n}     {s}")
    by = collections.defaultdict(lambda: [0, 0])
    for (mk, L), (n, r, _) in grid.items():
        by[(BAUD[mk], L)][0] += n
        by[(BAUD[mk], L)][1] += r
    print("\npooled by baud")
    for (b, L) in sorted(by):
        n, r = by[(b, L)]
        print(f"  {b}  {100*(b/1200-1):+5.1f}%  {L:3d} B  {r}/{n}")

    # Figure: 76 B relays by offset, and slicer margin on each relay
    offs = sorted({BAUD[mk] for mk in BAUD})
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(8, 6.2), sharex=True,
                                 gridspec_kw={"height_ratios": [1.1, 1]})
    for b in offs:
        n, r = by.get((b, 76), (0, 0))
        if not n:
            continue
        x = 100 * (b / 1200 - 1)
        a1.bar(x, r / n, width=0.4, color=BLUE)
        a1.annotate(f"{r}/{n}", (x, r / n), xytext=(0, 3), textcoords="offset points",
                    ha="center", fontsize=9, color=INK)
    a1.set_ylabel("76 B frames W3YA-1\nrelayed (share)")
    a1.set_ylim(0, 0.8)
    a1.set_title("W3YA-1 relayed frames sent 3% slow and 2.5% fast; my receiver's margin ran out first",
                 loc="left", fontsize=10.5)
    for (mk, L), (n, r, s) in grid.items():
        if L != 76:
            continue
        x = 100 * (BAUD[mk] / 1200 - 1)
        for k, v in enumerate(s):
            a2.plot(x + (k - len(s) / 2) * 0.05, v, "o", color=BLUE, markersize=5,
                    markeredgecolor="white", markeredgewidth=1)
    a2.set_ylabel("slicers that decoded\neach relay, of 9")
    a2.set_ylim(0, 9.5)
    a2.set_xlabel("My transmit (and receive) bit rate, percent from 1200 baud")
    for ax in (a1, a2):
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.grid(True, axis="y", color=GRID)
        ax.set_axisbelow(True)
        ax.tick_params(colors=INK2, labelcolor=INK)
    a2.set_xticks([-3, -2.5, -1.5, -1, 0, 1, 1.5, 2.5, 3.5, 4.5])
    a2.set_xticklabels(["−3", "−2.5", "−1.5", "−1", "0", "+1", "+1.5", "+2.5", "+3.5", "+4.5"])
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "baud_offset_relays.png"), dpi=150)
    print("\nfigure written to", os.path.join(outdir, "baud_offset_relays.png"))


if __name__ == "__main__":
    main(sys.argv)
