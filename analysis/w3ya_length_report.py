#!/usr/bin/env python3
"""Frame length at W3YA-1 over the whole gateway archive. Read-only; transmits nothing.

    python w3ya_length_report.py LOGDIR --tocalls tocalls.yaml --out DIR

Needs matplotlib (the terminal_map env has it). Writes four figures and a
Markdown file of tables to DIR:

  1. w3ya_input_lengths.png   lengths W3YA-1 relayed, as it heard them
  2. heard_lengths.png        every frame this gateway decoded, same span
  3. w3ya_relay_probability.png  P(relay) against length heard
  4. tables.md                the statistics, and the refusals by transmitter

The tocall table is Dire Wolf's copy of the aprs.fi device registry (CC BY-SA
2.0, maintained by OH7LZB). It is not vendored; extract it from the image:

    docker run --rm --entrypoint cat aprs-igate:latest \\
        /usr/share/direwolf/tocalls.yaml > tocalls.yaml

DEFINITIONS (shared with w3ya_modem_population.py, which owns the grouping)
    Transmission: copies of one (source, info) within FRAME_WINDOW received
    frames. Transmitter of a copy: its last used callsign, else the source.
    Input length: the on-air length of the frame W3YA-1 heard, i.e. of the
    transmitter's own copy. Emitted length: W3YA-1's copy as heard here.

INPUT LENGTH OF A RELAY, two ways
    exact     the predecessor's own copy is in the same transmission, so its
              on-air length is the input, with nothing inferred.
    inferred  no predecessor copy was heard. W3YA-1 inserts its callsign (7
              bytes) when it consumes a WIDEn-N hop and adds nothing when the
              path named it. A WIDE entry right after W3YA-1 in its copy means
              a consumed WIDEn-N, so input = emitted - 7, else emitted. The
              rule is checked against every exact pair and the agreement is
              printed; it is not assumed.

This station's own calls (ME) are excluded throughout: its traffic includes
deliberate length sweeps aimed at the cliff, which would weight the very bins
in question.
"""
import argparse, collections, math, os, re, statistics
from datetime import datetime, timezone

from digi_relay_audit import logfiles, iter_frames
from w3ya_modem_population import (load_groups, build_trials, chain, ME, is_mice,
                                   FRAME_WINDOW)

LIMIT = 240          # longer "frames" on this channel are corrupt decodes
POS = re.compile(r"(\d{2})(\d{2}\.\d{2})([NS]).(\d{3})(\d{2}\.\d{2})([EW])")
WIDE = re.compile(r"^WIDE\d(-\d)?$", re.I)
DHM = re.compile(r"[@/](\d{2})(\d{2})(\d{2})z")
HW_HINTS = ("WX3in1", "KPC-3", "KPC3", "UIDIGI", "UIdigi", "Direwolf", "DireWolf",
            "Dire Wolf", "iGateMini", "TinyTrak", "OpenTracker", "Argent", "aprx")

# Modem type, only where the hardware is unambiguous. Everything else stays
# "not established" rather than guessed.
def modem_of(vendor, model):
    v, m = (vendor or "").lower(), (model or "").lower()
    if "kantronics" in v:
        return "hardware modem (KPC)"
    if "uidigi" in m:
        return "hardware modem (TNC2-class)"
    if "direwolf" in m:
        return "software (sound card)"
    return "not established"

# ---------------------------------------------------------------- tocalls
def load_tocalls(path):
    """Minimal reader for the tocalls: section of tocalls.yaml."""
    out, cur, section = [], None, None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            s = line.rstrip("\n")
            if s and not s.startswith((" ", "#", "-")) and s.endswith(":"):
                section = s[:-1]
                continue
            if section != "tocalls":
                continue
            m = re.match(r"^\s*-\s*tocall:\s*(\S+)", s)
            if m:
                cur = {"tocall": m.group(1)}
                out.append(cur)
                continue
            m = re.match(r"^\s+(vendor|model|os|class):\s*(.+)$", s)
            if m and cur is not None:
                cur[m.group(1)] = m.group(2).strip()
    return out

def match_tocall(table, dest):
    """Most specific registry entry: ? any char, n digit, * any tail."""
    d = dest.split("-")[0].upper()
    best, score = None, -1
    for e in table:
        pat = e["tocall"]
        if "*" not in pat and len(pat) != len(d):
            continue
        sc = 0
        for i, ch in enumerate(pat):
            if ch == "*":
                break
            if i >= len(d):
                sc = -1
                break
            if ch == "?" or (ch == "n" and d[i].isdigit()):
                continue
            if ch.upper() != d[i]:
                sc = -1
                break
            sc += 1                 # literal characters make an entry more specific
        if sc > score:
            best, score = e, sc
    return best

# ---------------------------------------------------------------- helpers
def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"),) * 3
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return p, max(0.0, c - h), min(1.0, c + h)

def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(h))

def parse_pos(info):
    if not info or info[0] not in "!=/@":
        return None
    m = POS.search(info[:40])
    if not m:
        return None
    lat = int(m.group(1)) + float(m.group(2)) / 60
    lon = int(m.group(4)) + float(m.group(5)) / 60
    lat = -lat if m.group(3) == "S" else lat
    lon = -lon if m.group(6) == "W" else lon
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon

def to_utc(ts):
    return datetime.strptime(ts[:24], "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc)

def archive_start(path):
    """Start of an untimestamped log, from the DDHHMMz stamps stations put in
    their own packets: the median of the first 25, which outvotes the odd
    station with a wrong clock without reaching hours into the file (the
    first 400 frames of the 2026-10-22 log carry stamps from 13:00 to 15:29
    plus three outliers days away). Good to tens of minutes; the month and
    year come from the file name."""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", os.path.basename(path))
    y, mo, fday = int(m.group(1)), int(m.group(2)), int(m.group(3))
    stamps = []
    for f in iter_frames([path]):
        if f.kind != "rx":
            continue
        s = DHM.search(f.info[:12])
        if s:
            stamps.append(s.groups())
        if len(stamps) >= 25:
            break
    keys = sorted(a + b + c for a, b, c in stamps)
    k = keys[len(keys) // 2]
    d, h, mi = int(k[:2]), int(k[2:4]), int(k[4:6])
    if d > fday:                     # stamp is from the previous month
        mo, y = (mo - 1, y) if mo > 1 else (12, y - 1)
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc)

# ---------------------------------------------------------------- analysis
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logdir")
    ap.add_argument("--tocalls", required=True)
    ap.add_argument("--out", default="w3ya_length_report")
    ap.add_argument("--digi", default="W3YA-1")
    a = ap.parse_args()
    DIGI = a.digi.upper()
    os.makedirs(a.out, exist_ok=True)
    table = load_tocalls(a.tocalls)

    files = logfiles(a.logdir)
    groups, _, span, n_untimed = load_groups(files)
    t0 = archive_start(files[0])
    t1 = to_utc(span[1])
    # Dates only: the start is an estimate good to tens of minutes.
    span_txt = "%s to %s UTC" % (t0.strftime("%Y-%m-%d"), t1.strftime("%Y-%m-%d"))
    days = (t1 - t0).total_seconds() / 86400

    # ---- per-transmitter facts from direct copies: tocalls, hints, positions
    tocalls = collections.defaultdict(collections.Counter)
    tocalls_any = collections.defaultdict(collections.Counter)   # via digipeaters too
    hints = collections.defaultdict(collections.Counter)
    positions = collections.defaultdict(list)
    heard = []                                   # every copy's on-air length
    for _, copies in groups:
        for f in copies:
            heard.append(f.on_air)
            if not is_mice(f.dest):
                tocalls_any[f.src.upper()][f.dest.upper()] += 1
            if chain(f):
                continue
            src = f.src.upper()
            if not is_mice(f.dest):
                tocalls[src][f.dest.upper()] += 1
            for h in HW_HINTS:
                if h.lower() in f.info.lower():
                    hints[src][h] += 1
            p = parse_pos(f.info)
            if p:
                positions[src].append(p)

    def where(x):
        ps = positions.get(x)
        if not ps:
            return None
        return (statistics.median(p[0] for p in ps), statistics.median(p[1] for p in ps))
    home = where(DIGI)

    def dist(x):
        p = where(x)
        return km(home, p) if (p and home) else None

    def device(x):
        # Destination survives digipeating, so a source never heard direct
        # still has a tocall from its relayed copies (not for Mic-E).
        tc = tocalls.get(x) or tocalls_any.get(x)
        if not tc:
            return "?", "?", "not established", ""
        top = tc.most_common()
        e = match_tocall(table, top[0][0])
        name = " ".join(filter(None, (e.get("vendor"), e.get("model")))) if e else "unregistered"
        modem = modem_of(e.get("vendor"), e.get("model")) if e else "not established"
        alltc = ", ".join("%s %d" % (t, n) for t, n in top[:3])
        return alltc, name, modem, ", ".join(hints[x]) if x in hints else ""

    # ---- 1. input lengths of W3YA-1's relays
    relays = []          # (input_len, exact, emitted)
    agree = collections.Counter()
    for _, copies in groups:
        own = {}
        for f in copies:
            ch = chain(f)
            if ch and ch[-1] == DIGI:
                pred = ch[-2] if len(ch) > 1 else f.src.upper()
                own.setdefault(pred, f)
        if not own:
            continue
        pred_copy = {}
        for f in copies:
            ch = chain(f)
            if DIGI in ch:
                continue
            pred_copy.setdefault(ch[-1] if ch else f.src.upper(), f)
        for pred, w in own.items():
            i = [d.upper() for d in w.digis].index(DIGI)
            nxt = w.digis[i + 1] if i + 1 < len(w.digis) else ""
            inferred = w.on_air - (7 if WIDE.match(nxt) else 0)
            if pred in pred_copy:
                exact = pred_copy[pred].on_air
                agree[exact == inferred] += 1
                relays.append((exact, True, w.on_air))
            else:
                relays.append((inferred, False, w.on_air))

    # ---- 3/4. trials
    trials = build_trials(groups, DIGI)
    in_range = {t[0] for t in trials if t[2]}
    scored = [t for t in trials if t[0] in in_range]
    unscored = [t for t in trials if t[0] not in in_range]

    md = []
    def out(s=""):
        md.append(s)
        print(s)

    out("# W3YA-1 frame length report")
    out()
    out("Archive: %d logs, %s (%.1f days). %d frames carry no timestamp; the "
        "start is estimated from stations' own packet timestamps." % (len(files), span_txt, days, n_untimed))
    out("Excludes this station's own calls: %s." % ", ".join(sorted(ME)))
    out()
    out("## 1. Lengths W3YA-1 relayed, as it heard them")
    out()
    nex = sum(1 for r in relays if r[1])
    out("%d relays heard here: %d exact (predecessor's own copy heard), %d inferred."
        % (len(relays), nex, len(relays) - nex))
    out("Inference rule against the exact pairs: %d of %d agree (%.2f%%)."
        % (agree[True], agree[True] + agree[False], 100 * agree[True] / max(1, sum(agree.values()))))
    ins = [r[0] for r in relays]
    out("Input length: min %d, median %d, max %d B. Emitted: max %d B."
        % (min(ins), statistics.median(ins), max(ins), max(r[2] for r in relays)))
    out()
    out("## 2. Every frame this gateway heard, same span")
    out()
    over = sum(1 for L in heard if L > LIMIT)
    out("%d copies; median %d B, 90th percentile %d B; %d over %d B (corrupt decodes) not plotted."
        % (len(heard), statistics.median(heard), sorted(heard)[int(0.9 * len(heard))], over, LIMIT))
    max_in = max(ins)
    out("Share of heard copies longer than %d B (the longest input W3YA-1 relayed): %.1f%%."
        % (max_in, 100 * sum(1 for L in heard if max_in < L <= LIMIT) / len(heard)))
    out()

    # ---- 3. probability
    out("## 3. P(relay) against length heard")
    out()
    out("%d trials from %d transmitters W3YA-1 relayed at least once (a further %d "
        "trials from %d transmitters it never relayed are excluded as out of range)."
        % (len(scored), len(in_range), len(unscored), len({t[0] for t in unscored})))
    out()
    bands = [(0, 82), (83, 88), (89, 92), (93, 96), (97, LIMIT)]
    out("| Length heard | All in-range transmitters | 95% CI | Excluding KE4MHE-10 | 95% CI |")
    out("|---|---|---|---|---|")
    for lo, hi in bands:
        r = [t for t in scored if lo <= t[1] <= hi]
        r2 = [t for t in r if t[0] != "KE4MHE-10"]
        k, n = sum(t[2] for t in r), len(r)
        k2, n2 = sum(t[2] for t in r2), len(r2)
        p, l, u = wilson(k, n)
        p2, l2, u2 = wilson(k2, n2)
        lab = "<= 82 B" if lo == 0 else (">= 97 B" if hi == LIMIT else "%d to %d B" % (lo, hi))
        out("| %s | %d of %d (%.1f%%) | %.1f to %.1f%% | %d of %d (%.1f%%) | %.1f to %.1f%% |"
            % (lab, k, n, 100 * p, 100 * l, 100 * u, k2, n2, 100 * p2, 100 * l2, 100 * u2))
    out()
    out("By the modem of the transmitter W3YA-1 heard (registry device of its "
        "most-used tocall; a station heard under several tocalls is classed by "
        "the first and flagged in section 4):")
    out()
    out("| Transmitter modem | Transmitters | <= 82 B | 83 to 88 B | 89 to 96 B | >= 97 B |")
    out("|---|---|---|---|---|---|")
    bym = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
    members = collections.defaultdict(set)
    for x, L, rel, is_own, f in scored:
        tc, name, modem, _ = device(x)
        cls = modem if modem != "not established" else (
            "Microsat (modem not established)" if name.startswith("Microsat") else "other or unknown")
        b = "<=82" if L <= 82 else "83-88" if L <= 88 else "89-96" if L <= 96 else ">=97"
        bym[cls][b][0] += 1
        bym[cls][b][1] += rel
        members[cls].add(x)
    for cls in sorted(bym):
        cells = []
        for b in ("<=82", "83-88", "89-96", ">=97"):
            n, k = bym[cls][b]
            cells.append("%d of %d" % (k, n) if n else "-")
        out("| %s | %s | %s |" % (cls, ", ".join(sorted(members[cls])), " | ".join(cells)))
    out()
    out("Per byte across the edge, all in-range transmitters:")
    out()
    out("| Length | Relayed | Rate |")
    out("|---|---|---|")
    for L in range(78, 101):
        r = [t for t in scored if t[1] == L]
        if r:
            k = sum(t[2] for t in r)
            out("| %d | %d of %d | %.0f%% |" % (L, k, len(r), 100 * k / len(r)))
    out()

    out("Every relay at >= 89 B, by the transmitter W3YA-1 heard and the frame's original source:")
    out()
    out("| Transmitter | Original source | Relays >= 89 B | Lengths | Of how many such frames |")
    out("|---|---|---|---|---|")
    pair = collections.defaultdict(lambda: [0, 0, set()])
    for x, L, rel, is_own, f in scored:
        if L >= 89:
            c = pair[(x, f.src.upper())]
            c[1] += 1
            if rel:
                c[0] += 1
                c[2].add(L)
    for (x, s_), (k, n, Ls) in sorted(pair.items(), key=lambda kv: -kv[1][0]):
        if k:
            out("| %s | %s | %d | %s | %d |" % (x, s_, k, ", ".join(map(str, sorted(Ls))), n))
    out()

    # ---- 4. refusals by transmitter
    out("## 4. Frames W3YA-1 did not relay, by transmitter")
    out()
    per = collections.defaultdict(lambda: {"rel": [], "ref": [], "own_ref": 0, "srcs": collections.Counter()})
    for x, L, rel, is_own, f in scored:
        d = per[x]
        (d["rel"] if rel else d["ref"]).append(L)
        if not rel:
            d["own_ref"] += is_own
            if not is_own:
                d["srcs"][f.src.upper()] += 1
    out("| Transmitter | km from W3YA-1 | Tocalls heard | Registry device | Modem | Not relayed | of which >= 89 B | Relayed | of which <= 82 B | Longest relayed |")
    out("|---|---|---|---|---|---|---|---|---|---|")
    for x in sorted(per, key=lambda x: -len(per[x]["ref"])):
        d = per[x]
        tc, name, modem, hint = device(x)
        dk = dist(x)
        long_ref = [L for L in d["ref"] if L >= 89]
        out("| %s | %s | %s | %s%s | %s | %d | %d | %d | %d | %s |"
            % (x, "%.0f" % dk if dk is not None else "?", tc, name,
               " (beacon says %s)" % hint if hint else "", modem, len(d["ref"]), len(long_ref),
               len(d["rel"]), sum(1 for L in d["rel"] if L <= 82),
               max(d["rel"]) if d["rel"] else "-"))
    out()
    out("Where the refused frames originated, when the transmitter was relaying for "
        "someone else (top 12 sources of refused frames >= 89 B):")
    out()
    src_long = collections.Counter()
    for x, L, rel, is_own, f in scored:
        if not rel and not is_own and L >= 89:
            src_long[f.src.upper()] += 1
    out("| Original source | Refused >= 89 B | Registry device |")
    out("|---|---|---|")
    for s, n in src_long.most_common(12):
        out("| %s | %d | %s |" % (s, n, device(s)[1]))
    out("| (%d sources in all) | %d | |" % (len(src_long), sum(src_long.values())))
    out()
    out("Transmitters W3YA-1 never relayed at any length (treated as out of range):")
    out()
    nev = collections.Counter(t[0] for t in unscored)
    out("| Transmitter | Trials | km from W3YA-1 | Registry device |")
    out("|---|---|---|---|")
    for x, n in nev.most_common():
        dk = dist(x)
        out("| %s | %d | %s | %s |" % (x, n, "%.0f" % dk if dk is not None else "?", device(x)[1]))

    with open(os.path.join(a.out, "tables.md"), "w") as fh:
        fh.write("\n".join(md) + "\n")

    plots(a.out, relays, heard, scored, span_txt, max(ins))

# ---------------------------------------------------------------- figures
INK, INK2, MUTED, GRID, AXIS, SURF = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7", "#fcfcfb"
S1, S2 = "#2a78d6", "#eb6834"

def style(ax):
    ax.set_facecolor(SURF)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)

def header(fig, title, subtitle):
    """Title and subtitle as figure text, left-aligned, clear of the axes."""
    fig.text(0.012, 0.975, title, color=INK, fontsize=12, va="top", ha="left")
    fig.text(0.012, 0.925, subtitle, color=INK2, fontsize=9, va="top", ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.89))

def plots(outdir, relays, heard, scored, span_txt, max_in):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # 1. relayed input lengths, exact stacked under inferred
    fig, ax = plt.subplots(figsize=(8, 4.2), facecolor=SURF)
    style(ax)
    bins = range(min(r[0] for r in relays), max_in + 2)
    ex = [r[0] for r in relays if r[1]]
    inf = [r[0] for r in relays if not r[1]]
    ax.hist([ex, inf], bins=bins, stacked=True, color=[S1, S2],
            edgecolor=SURF, linewidth=0.6,
            label=["exact: sender's own copy heard (n=%d)" % len(ex),
                   "inferred from W3YA-1's copy (n=%d)" % len(inf)])
    ax.set_xlabel("On-air length W3YA-1 heard (bytes)", color=INK2)
    ax.set_ylabel("Frames relayed", color=INK2)
    ax.legend(frameon=False, fontsize=9, labelcolor=INK2, loc="upper left")
    header(fig, "Frame lengths W3YA-1 relayed, as it heard them",
           "n = %d relays, other stations only, %s" % (len(relays), span_txt))
    fig.savefig(os.path.join(outdir, "w3ya_input_lengths.png"), dpi=150)
    plt.close(fig)

    # 2. everything heard
    fig, ax = plt.subplots(figsize=(8, 4.2), facecolor=SURF)
    style(ax)
    h = [L for L in heard if L <= LIMIT]
    ax.hist(h, bins=range(0, LIMIT + 2), color=S1, edgecolor=SURF, linewidth=0.3)
    ax.axvline(max_in + 0.5, color=INK2, linewidth=1, linestyle=(0, (3, 2)))
    top = ax.get_ylim()[1]
    longer = 100 * sum(1 for L in h if L > max_in) / len(h)
    ax.annotate("longest frame W3YA-1 relayed: %d B\n%.0f%% of copies heard are longer"
                % (max_in, longer), xy=(max_in + 0.5, top * 0.8), xytext=(150, top * 0.8),
                color=INK2, fontsize=9, va="center",
                arrowprops=dict(arrowstyle="-", color=MUTED, linewidth=0.8))
    ax.set_xlabel("On-air length as heard (bytes)", color=INK2)
    ax.set_ylabel("Copies decoded", color=INK2)
    header(fig, "Every frame this gateway decoded, same span",
           "n = %d copies from other stations, %s; %d over %d B not shown"
           % (len(h), span_txt, len(heard) - len(h), LIMIT))
    fig.savefig(os.path.join(outdir, "heard_lengths.png"), dpi=150)
    plt.close(fig)

    # 3. probability with Wilson intervals, 4-byte bins; n per bin underneath
    width = 4
    edges = list(range(40, 161, width))
    fig, (ax, axn) = plt.subplots(2, 1, figsize=(8, 5.6), facecolor=SURF, sharex=True,
                                  gridspec_kw={"height_ratios": [3, 1.2]})
    for a_ in (ax, axn):
        style(a_)
    series = [("all in-range transmitters", lambda t: True, S1, "o"),
              ("excluding KE4MHE-10", lambda t: t[0] != "KE4MHE-10", S2, "s")]
    for k_, (lab, keep, col, mk) in enumerate(series):
        xs, ps, lo, hi, ns = [], [], [], [], []
        for e in edges:
            r = [t for t in scored if keep(t) and e <= t[1] < e + width]
            n = len(r)
            if n < 10:
                continue
            p, l, u = wilson(sum(t[2] for t in r), n)
            xs.append(e + width / 2 + (k_ - 0.5) * 0.8)
            ps.append(100 * p); ns.append(n)
            lo.append(max(0.0, 100 * (p - l))); hi.append(max(0.0, 100 * (u - p)))
        ax.errorbar(xs, ps, yerr=[lo, hi], fmt=mk, color=col, markersize=5,
                    elinewidth=1.2, capsize=0, label=lab, markeredgecolor=SURF)
        axn.bar([x for x in xs], ns, width=0.8 * width / 2, color=col, edgecolor=SURF, linewidth=0.5)
    ax.set_ylabel("Relayed (%), 95% Wilson CI", color=INK2)
    ax.set_ylim(-2, 70)
    ax.legend(frameon=False, fontsize=9, labelcolor=INK2, loc="upper right")
    axn.set_yscale("log")
    axn.set_ylabel("Trials", color=INK2)
    axn.set_xlabel("On-air length W3YA-1 heard (bytes)", color=INK2)
    header(fig, "Probability W3YA-1 relays a frame, by length it heard",
           "n = %d trials, %s; 4-byte bins with n >= 10" % (len(scored), span_txt))
    fig.savefig(os.path.join(outdir, "w3ya_relay_probability.png"), dpi=150)
    plt.close(fig)

if __name__ == "__main__":
    main()
