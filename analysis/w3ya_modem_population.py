#!/usr/bin/env python3
"""Which transmitters' long frames does W3YA-1 relay? Read-only; transmits nothing.

    ./w3ya_modem_population.py <dir-of-direwolf-logs> [--digi W3YA-1]

The 2026-11-26 matrix found that at 89 B on air, the FT5DR and FTX-1 internal
TNCs got through W3YA-1 (9 of 52) and Direwolf with a USB sound card did not
(0 of 44). This asks the same question of every other transmitter on the
channel, from the frame archive alone.

THE UNIT IS ONE TRANSMISSION BY ONE TRANSMITTER, MEASURED FROM ITS OWN COPY
    The transmitter of a copy is its last used callsign, or the source when
    nothing is used yet. A digipeater relaying someone else's frame is
    therefore a transmitter too, which matters: it gives the same radio's own
    beacons and its relays of other people's frames, over the same path into
    W3YA-1.

    A trial is a copy heard here from transmitter X whose next unused path
    entry is a hop W3YA-1 would take (WIDEn-N with N >= 1, or W3YA-1 by name).
    Its on-air length as heard is exactly the frame W3YA-1 heard from X, so no
    length is estimated. Relayed means some copy of the same (source, info)
    within WINDOW s shows W3YA-1 immediately after X.

    Excluded: copies where W3YA-1 is already in the used path. W3YA-1 has
    no duplicate filter (it relays the same frame once direct and again off
    KE4MHE-10), so a relay from one transmitter does not excuse a refusal
    from another, and those are kept.

CONTROLS
    - A transmitter is scored only if W3YA-1 relayed it at least once, which
      shows it is in range. Each is then its own control across lengths.
    - The W3YA-1 -> this receiver link is shared by every transmitter, so a
      long frame lost on its way HERE costs every class equally. Compare
      between transmitters at the same length, not absolute rates.

WHAT IT CANNOT SEE
    - Tocall names the software, not the modem. It is read from the
      transmitter's own beacons; Mic-E destinations carry latitude, not a
      tocall.
    - A transmission W3YA-1 relayed but nobody else did, heard here only via
      W3YA-1, has no trial copy and is not counted. That loses relays, not
      refusals, so rates here are if anything low, at every length alike.
"""
import argparse, collections, re, sys
from datetime import datetime
from math import comb

from digi_relay_audit import iter_frames, logfiles, used_digis, real_calls

WINDOW = 30
# Frames before 2026-11-08T22:05 carry no timestamp, so copies are grouped by
# position instead. Calibrated on the timestamped half (2026-11-28): copies of
# one transmission arrive a median 1 and at most 24 received frames apart, and
# a 10-frame window keeps 99.86% of them while merging 3.3% of later repeats
# into the earlier one. Check any change with --group time against
# --group frames --timestamped-only.
FRAME_WINDOW = 10
ME = {"KD3CCO-10", "KD3CCO-7", "KD3CCO-8", "KD3CCO-9"}
HOP = re.compile(r"^WIDE[1-7]-[1-7]$", re.I)
MICE = re.compile(r"^[0-9A-LP-Z]{6}$")

def is_mice(dest):
    """Mic-E puts latitude in the destination, in digits, A-L and P-Z. Real
    tocalls start AP, and A and P are both legal Mic-E characters, so the
    character class alone calls APDW17 a Mic-E latitude. A Mic-E destination
    starting AP would need custom message bits on both of its first two
    digits; treat AP as a tocall."""
    d = dest.split("-")[0].upper()
    return bool(MICE.match(d)) and not d.startswith("AP")

def ts_seconds(ts):
    return datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").timestamp()

def fisher_greater(a, b, c, d):
    """One-sided Fisher exact p that row 1 (a of a+b) has the higher rate."""
    n1, n2, k = a + b, c + d, a + c
    return sum(comb(n1, x) * comb(n2, k - x)
               for x in range(a, min(n1, k) + 1)) / comb(n1 + n2, k)

BUCKETS = ("<=82", "83-88", "89-92", "93-96", ">=97")
def bucket(L):
    for hi, b in ((82, "<=82"), (88, "83-88"), (92, "89-92"), (96, "93-96")):
        if L <= hi:
            return b
    return ">=97"

def chain(f):
    """Real callsigns that have handled this copy, in order, upper case."""
    return [c.upper() for c in real_calls(used_digis(f))]

def load_groups(files, group="frames", timestamped_only=False, me=ME, frames=None):
    """Group received copies into transmissions.

    Returns (groups, tocall, span, n_untimed). Each group is [pos, [copies]].
    tocall maps a source to the destination field of its first direct,
    non-Mic-E copy. Files are separate windows and are never grouped across.
    `frames` replaces iter_frames(files) when a caller needs to see each frame
    as it is read (w3ya_variables.py attaches Dire Wolf's audio lines that way).
    """
    groups, open_, tocall = [], {}, {}
    span = [None, None]
    n_untimed = 0
    idx, cur = 0, None
    for f in (iter_frames(files) if frames is None else frames):
        if f.kind != "rx":
            continue
        if f.file != cur:
            cur, idx = f.file, idx + 10 * FRAME_WINDOW
        idx += 1                # counts every received frame, as the calibration did
        if f.src in me:
            continue
        if not f.ts and (group == "time" or timestamped_only):
            continue
        if not chain(f) and not is_mice(f.dest):
            tocall.setdefault(f.src, f.dest)
        if f.ts:
            span[0] = f.ts if span[0] is None else min(span[0], f.ts)
            span[1] = f.ts if span[1] is None else max(span[1], f.ts)
        else:
            n_untimed += 1
        if group == "time":
            pos, win = ts_seconds(f.ts), WINDOW
        else:
            pos, win = idx, FRAME_WINDOW
        key = (f.src, f.info)
        g = open_.get(key)
        if g is None or pos - g[0] > win:
            g = open_[key] = [pos, []]
            groups.append(g)
        g[0] = pos
        g[1].append(f)
    return groups, tocall, span, n_untimed

def relay_preds(copies, digi):
    """Transmitters the digipeater relayed this transmission from."""
    preds = set()
    for f in copies:
        ch = chain(f)
        for i, c in enumerate(ch):
            if c == digi:
                preds.add(ch[i - 1] if i else f.src.upper())
    return preds

def build_trials(groups, digi):
    """One trial per (transmission, transmitter) the digipeater could have relayed.

    Returns [(transmitter, on_air, relayed, own_frame, copy)], where copy is the
    transmitter's own copy as heard here, so on_air is what the digipeater heard.
    """
    trials = []
    for _, copies in groups:
        preds = relay_preds(copies, digi)
        seen = set()
        for f in copies:
            ch = chain(f)
            if digi in ch:
                continue
            x = ch[-1] if ch else f.src.upper()
            if x in seen or x == digi or f.src.upper() == digi:
                continue        # a digipeater neither relays itself nor its own frames back
            nxt = f.digis[f.used_to + 1] if f.used_to + 1 < len(f.digis) else None
            if nxt is None or not (HOP.match(nxt) or nxt.upper() == digi):
                continue
            seen.add(x)
            trials.append((x, f.on_air, x in preds, not ch, f))
    return trials

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logdir")
    ap.add_argument("--digi", default="W3YA-1")
    ap.add_argument("--group", choices=("frames", "time"), default="frames",
                    help="frames (default): every line, copies within FRAME_WINDOW "
                         "received frames of each other are one transmission. "
                         "time: timestamped lines only, copies within WINDOW s.")
    ap.add_argument("--timestamped-only", action="store_true",
                    help="with --group frames, skip lines without a -T timestamp; "
                         "for checking frames grouping against time grouping")
    a = ap.parse_args()
    DIGI = a.digi.upper()

    files = logfiles(a.logdir)
    groups, tocall, span, n_untimed = load_groups(files, a.group, a.timestamped_only)
    print("%d transmissions from other stations, %d logs, grouped by %s; "
          "timestamped span %s .. %s, plus %d untimestamped frames"
          % (len(groups), len(files), a.group, span[0][:19], span[1][:19], n_untimed))
    trials = build_trials(groups, DIGI)

    in_range = {t[0] for t in trials if t[2]}
    scored = [t for t in trials if t[0] in in_range]
    print("%d trials from %d transmitters; %d transmitters relayed by %s at least once, "
          "%d trials from them\n" % (len(trials), len({t[0] for t in trials}),
                                    len(in_range), DIGI, len(scored)))

    per = collections.defaultdict(lambda: {b: [0, 0] for b in BUCKETS})
    own = collections.defaultdict(lambda: {b: [0, 0] for b in BUCKETS})
    oth = collections.defaultdict(lambda: {b: [0, 0] for b in BUCKETS})
    mx = collections.defaultdict(int)
    for x, L, rel, is_own, _ in scored:
        b = bucket(L)
        for t in (per[x], own[x] if is_own else oth[x]):
            t[b][0] += 1
            t[b][1] += rel
        if rel:
            mx[x] = max(mx[x], L)

    def cell(c):
        return "%d/%d" % (c[1], c[0]) if c[0] else "-"

    print("=== %s relay rate by transmitter, length as W3YA-1 heard it ===" % DIGI)
    print("%-11s %-8s %10s %10s %10s %10s %10s %7s"
          % ("transmitter", "tocall", *(b + " B" for b in BUCKETS), "max rel"))
    order = sorted(per, key=lambda x: -sum(v[0] for v in per[x].values()))
    for x in order:
        p = per[x]
        print("%-11s %-8s %10s %10s %10s %10s %10s %7s"
              % (x, tocall.get(x, "?")[:8], *(cell(p[b]) for b in BUCKETS), mx.get(x, "-")))
        if sum(own[x][b][0] for b in BUCKETS) and sum(oth[x][b][0] for b in BUCKETS):
            for lab, t in (("  own", own[x]), ("  for others", oth[x])):
                print("%-20s %10s %10s %10s %10s %10s" % (lab, *(cell(t[b]) for b in BUCKETS)))

    tot = {b: [sum(per[x][b][0] for x in per), sum(per[x][b][1] for x in per)] for b in BUCKETS}
    print("%-11s %-8s %10s %10s %10s %10s %10s" % ("all", "", *(cell(tot[b]) for b in BUCKETS)))

    dw = [x for x in per if tocall.get(x, "").upper().startswith("APDW")]
    if dw:
        d = {b: [sum(per[x][b][0] for x in dw), sum(per[x][b][1] for x in dw)] for b in BUCKETS}
        o = {b: [tot[b][0] - d[b][0], tot[b][1] - d[b][1]] for b in BUCKETS}
        print("\nDirewolf (APDW) transmitters: %s" % ", ".join(sorted(dw)))
        for b in BUCKETS:
            if d[b][0] and o[b][0]:
                p = fisher_greater(o[b][1], o[b][0] - o[b][1], d[b][1], d[b][0] - d[b][1])
                print("  %-6s everyone else %s, Direwolf %s, one-sided Fisher p = %.3g"
                      % (b, cell(o[b]), cell(d[b]), p))

if __name__ == "__main__":
    sys.exit(main())
