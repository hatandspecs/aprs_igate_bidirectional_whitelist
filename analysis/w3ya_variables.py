#!/usr/bin/env python3
"""What besides length predicts whether W3YA-1 relays a frame? Read-only.

    python w3ya_variables.py LOGDIR --tocalls tocalls.yaml --out DIR

Needs pandas and statsmodels: run it in the repeater_monitoring env. Writes
DIR/variables.md, DIR/variables_or.png and DIR/trials.csv.gz (one row per
trial, every variable, for anyone who wants to slice it differently).

THE TRIAL is the one w3ya_modem_population.build_trials defines: one frame
from one transmitter, measured from that transmitter's own copy as heard
here, with a next hop W3YA-1 would take, from a transmitter W3YA-1 relayed at
least once. This station's own calls are excluded.

EVERY VARIABLE KNOWABLE FROM THE LOG, per trial
  The frame       on-air length; information-field length; path entries;
                  APRS data type; and, from the AX.25 bits rebuilt exactly
                  (addresses, control, PID, info, FCS): stuffed bits, tone-
                  transition density (NRZI: every 0 bit is a tone change),
                  and the fewest transitions in any 64-bit window, which is
                  the stretch a DPLL with no error correction coasts through.
  The path        the alias W3YA-1 would consume; how many stations had
                  already handled the frame (0 = heard from its source).
  The transmitter identity; registry device and modem class; distance from
                  W3YA-1. These are fixed per station, so they are tested
                  WITHOUT the per-transmitter control, which would absorb them.
  The source      registry device of the frame's own tocall.
  The signal HERE Dire Wolf's line before each decode: audio level, mark and
                  space tone levels (twist), and how many of its 9 slicers
                  decoded the frame. These describe the transmitter-to-here
                  path; they bear on W3YA-1 only through what the transmitter
                  itself puts out, its twist above all.
  Time/channel    local hour; day; copies heard from other stations within
                  1 s (collision proxy) and in the 10 s before; whether
                  W3YA-1 was itself heard transmitting within 1 s, split into
                  relaying this same transmission from someone else and
                  sending something different. Timestamped half only.

METHOD
  Frames of 97 B or more are excluded from the models: none was relayed, so
  they carry no information about anything but length. For each variable:
    1. relay rate by level, inside each length band;
    2. logistic regression, relay ~ spline(length) + transmitter + variable,
       against the same model without the variable: adjusted odds ratios and
       a likelihood-ratio p. Bonferroni over the variables tested.
  Transmitters with no variation in the modeled range are dropped from the
  fixed-effect models, since they cannot inform a within-station estimate.
"""
import argparse, collections, gzip, math, os, re, warnings, zlib
from datetime import datetime

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats

from digi_relay_audit import parse_line, logfiles
from w3ya_modem_population import load_groups, build_trials, chain, is_mice, ts_seconds
from w3ya_length_report import load_tocalls, match_tocall, modem_of, parse_pos, km, wilson

AUDIO = re.compile(r"audio level = (\d+)\((\d+)/(\d+)\)\s+([_|]{9})")
BANDS = [(0, 82, "<=82"), (83, 88, "83-88"), (89, 96, "89-96")]
# Count variables are mostly zero, so quartiles collapse; bin them explicitly.
COUNT_BINS = {"busy_1s": ([-1, 0, 1, 99], ["0", "1", "2+"]),
              "load_10s": ([-1, 0, 1, 2, 4, 999], ["0", "1", "2", "3-4", "5+"]),
              "slicers": ([-1, 3, 5, 7, 9], ["1-3", "4-5", "6-7", "8-9"]),
              "tx_burst_10s": ([-1, 0, 1, 2, 99], ["0", "1", "2", "3+"])}
DTYPE = {"!": "position", "=": "position", "/": "position+time", "@": "position+time",
         ";": "object", ")": "item", ":": "message", ">": "status", "T": "telemetry",
         "_": "weather", "`": "Mic-E", "'": "Mic-E", "}": "third-party",
         "$": "raw GPS", "<": "capabilities", "{": "user-defined"}

# ------------------------------------------------------------ log reading
def iter_with_audio(paths, audio):
    """iter_frames, plus Dire Wolf's audio line for each RX frame, stored in
    audio[id(frame)] = (level, mark, space, slicer_bar). The audio line is the
    line immediately before the frame; anything else between them voids it."""
    for p in paths:
        base = os.path.basename(p)
        op = gzip.open if p.endswith(".gz") else open
        with op(p, "rt", encoding="latin-1") as fh:
            prev = None
            for line in fh:
                line = line.rstrip("\r\n")
                m = AUDIO.search(line)
                if m:
                    prev = m.groups()
                    continue
                f = parse_line(line, base)
                if f is None:
                    if line.strip():
                        prev = None
                    continue
                if prev and f.kind == "rx":
                    audio[id(f)] = prev
                prev = None
                yield f

# ------------------------------------------------------------ AX.25 bits
def _addr(call, last, hbit):
    base, _, ssid = call.partition("-")
    ssid = int(ssid) if ssid.isdigit() else 0
    out = bytes(((ord(c) << 1) & 0xFE) for c in base.upper().ljust(6)[:6])
    return out + bytes([0x60 | ((ssid & 0x0F) << 1) | (0x80 if hbit else 0) | (1 if last else 0)])

def ax25_bytes(f):
    calls = [f.dest, f.src] + f.digis
    out = b""
    for i, c in enumerate(calls):
        h = (i == 0) or (i >= 2 and i - 2 <= f.used_to)   # dest C bit; repeated digis
        out += _addr(c, i == len(calls) - 1, h)
    out += b"\x03\xf0" + f.info.encode("latin-1", "replace")
    crc = 0xFFFF
    for b in out:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    crc ^= 0xFFFF
    return out + bytes([crc & 0xFF, crc >> 8])

def bit_stats(frame):
    """Stuffed bits, transition density, fewest transitions in 64 bits."""
    bits, ones, stuffed = [], 0, 0
    for b in frame:
        for k in range(8):                       # LSB first
            bit = (b >> k) & 1
            bits.append(bit)
            if bit:
                ones += 1
                if ones == 5:
                    bits.append(0)
                    stuffed += 1
                    ones = 0
            else:
                ones = 0
    z = np.fromiter((1 - x for x in bits), dtype=np.int8)   # 0 bit = transition
    win = np.convolve(z, np.ones(64, dtype=np.int8), "valid") if len(z) >= 64 else z
    return stuffed, float(z.mean()), int(win.min()), len(bits)

# ------------------------------------------------------------ models
def wald(res, prefixes):
    """Cluster-robust Wald p for every parameter starting with any prefix."""
    names = [n for n in res.params.index if any(n.startswith(p) for p in prefixes)]
    if not names:
        return float("nan")
    R = np.zeros((len(names), len(res.params)))
    for i, n in enumerate(names):
        R[i, list(res.params.index).index(n)] = 1
    try:
        return float(res.wald_test(R, scalar=True).pvalue)
    except Exception:
        return float("nan")

def unseparate(d, c):
    """Merge levels that cannot be estimated -- under 30 trials, or no relays,
    or nothing but relays -- into one level, and drop it if that level is
    still separated. Separated levels send a coefficient to infinity and make
    any Wald test on it meaningless; the rate tables still show them."""
    g = d.groupby(c, observed=True).relayed.agg(["sum", "count"])
    bad = g[(g["count"] < 30) | (g["sum"] == 0) | (g["sum"] == g["count"])].index
    if len(bad):
        d = d.copy()
        d[c] = d[c].astype(str).where(~d[c].isin(bad), "_sparse")
        sp = d[d[c] == "_sparse"].relayed
        if len(sp) and (sp.sum() == 0 or sp.sum() == len(sp) or len(sp) < 30):
            d = d[d[c] != "_sparse"]
    return d

def clustered(formula, d, prefixes):
    """Binomial GLM with standard errors clustered on frame content."""
    groups = pd.factorize(d["content"])[0]
    res = smf.glm(formula, d, family=sm.families.Binomial()).fit(
        cov_type="cluster", cov_kwds={"groups": groups})
    return res, (wald(res, prefixes) if prefixes else float("nan"))

# ------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logdir")
    ap.add_argument("--tocalls", required=True)
    ap.add_argument("--out", default="w3ya_variables")
    ap.add_argument("--digi", default="W3YA-1")
    a = ap.parse_args()
    DIGI = a.digi.upper()
    os.makedirs(a.out, exist_ok=True)
    table = load_tocalls(a.tocalls)

    files = logfiles(a.logdir)
    audio = {}
    groups, _, span, n_untimed = load_groups(files, frames=iter_with_audio(files, audio))

    # station facts from direct copies
    tocalls, pos = collections.defaultdict(collections.Counter), collections.defaultdict(list)
    for _, cs in groups:
        for f in cs:
            if chain(f):
                continue
            if not is_mice(f.dest):
                tocalls[f.src.upper()][f.dest.upper()] += 1
            p = parse_pos(f.info)
            if p:
                pos[f.src.upper()].append(p)
    def where(x):
        ps = pos.get(x)
        return (float(np.median([p[0] for p in ps])), float(np.median([p[1] for p in ps]))) if ps else None
    home = where(DIGI)
    def dev(x):
        tc = tocalls.get(x)
        if not tc:
            return "unknown", "not established"
        e = match_tocall(table, tc.most_common(1)[0][0])
        if not e:
            return "unregistered", "not established"
        name = " ".join(filter(None, (e.get("vendor"), e.get("model"))))
        return name, modem_of(e.get("vendor"), e.get("model"))
    def src_dev(dest):
        if is_mice(dest):
            return "Mic-E (device in payload)"
        e = match_tocall(table, dest)
        return " ".join(filter(None, (e.get("vendor"), e.get("model")))) if e else "unregistered"

    # time index of every copy, and of W3YA-1's own transmissions
    when = collections.defaultdict(list)          # second -> [(transmitter, group id)]
    w3ya_tx = collections.defaultdict(list)       # second -> [(group id, predecessor)]
    w3ya_by_key = collections.defaultdict(list)   # (src, info) -> [(t, group id, predecessor)]
    for gi, (_, cs) in enumerate(groups):
        for f in cs:
            if not f.ts:
                continue
            t = int(ts_seconds(f.ts))
            ch = chain(f)
            x = ch[-1] if ch else f.src.upper()
            when[t].append((x, gi))
            if x == DIGI:
                pr = ch[-2] if len(ch) > 1 else f.src.upper()
                w3ya_tx[t].append((gi, pr))
                w3ya_by_key[(f.src.upper(), f.info)].append((t, gi, pr))

    gid = {id(f): gi for gi, (_, cs) in enumerate(groups) for f in cs}
    rows = []
    for x, L, rel, own, f in build_trials(groups, DIGI):
        gi = gid[id(f)]
        fr = ax25_bytes(f)
        stuffed, dens, minwin, nbits = bit_stats(fr)
        nxt = f.digis[f.used_to + 1].upper()
        alias = nxt if nxt != DIGI else "W3YA-1 by name"
        r = dict(tx=x, L=L, relayed=int(rel), own=int(own), src=f.src.upper(),
                 content="%s|%08x" % (f.src.upper(), zlib.crc32(f.info.encode("latin-1", "replace"))),
                 info_len=f.infolen, path_entries=len(f.digis),
                 dtype=DTYPE.get(f.info[:1], "other") if f.info else "empty",
                 hop_alias=alias, hops_before=len(chain(f)),
                 stuffed=stuffed, trans_density=dens, min_trans_64=minwin,
                 bytes_check=len(fr) - (L - 2), src_device=src_dev(f.dest))
        r["tx_device"], r["tx_modem"] = dev(x)
        p = where(x)
        r["tx_km"] = km(home, p) if (p and home) else np.nan
        au = audio.get(id(f))
        if au:
            lvl, mk, sp, bar = au
            r["audio"] = int(lvl)
            r["twist_db"] = 20 * math.log10(int(mk) / int(sp)) if int(mk) and int(sp) else np.nan
            r["slicers"] = bar.count("|")
        if f.ts:
            t = int(ts_seconds(f.ts))
            r["hour"] = int(f.ts[11:13])
            r["day"] = f.ts[:10]
            r["busy_1s"] = sum(1 for s in (t - 1, t, t + 1) for (y, g) in when[s]
                               if y not in (x, DIGI) and g != gi)
            r["load_10s"] = sum(1 for s in range(t - 10, t) for (y, g) in when[s] if y != DIGI)
            # Bursts from the SAME transmitter, which busy_1s and load_10s leave
            # out: a half-duplex digipeater still sending its relay of the first
            # frame of a burst is deaf to the next one.
            own_prev = [t - s for s in range(t - 30, t) for (y, g) in when[s] if y == x and g != gi]
            r["tx_burst_10s"] = sum(1 for dt in own_prev if dt <= 10)
            gap = min(own_prev) if own_prev else None
            r["tx_gap"] = ("> 30 s" if gap is None else "1-2 s" if gap <= 2 else
                           "3-5 s" if gap <= 5 else "6-30 s")
            near = [(g, pr) for s in (t - 1, t, t + 1) for (g, pr) in w3ya_tx[s]]
            r["w3ya_tx_same"] = int(any(g == gi and pr != x for g, pr in near))
            r["w3ya_tx_other"] = int(any(g != gi for g, pr in near))
            # Duplicate history. Already: W3YA-1 relayed this same transmission
            # from a different transmitter at or before this copy. Recent: how
            # long since W3YA-1 last sent the same source and information field
            # in an EARLIER transmission (message retries, repeated beacons).
            hist = w3ya_by_key.get((f.src.upper(), f.info), [])
            r["w3ya_already"] = int(any(g == gi and pr != x and tt <= t for tt, g, pr in hist))
            prior = [t - tt for tt, g, pr in hist if g != gi and tt < t]
            gap = min(prior) if prior else None
            r["w3ya_recent"] = ("never or > 600 s" if gap is None or gap > 600 else
                                "<= 30 s" if gap <= 30 else "31 to 60 s" if gap <= 60 else
                                "61 to 600 s")
            r["hour_block"] = ["00-05", "06-11", "12-17", "18-23"][int(f.ts[11:13]) // 6]
        rows.append(r)

    df = pd.DataFrame(rows)
    inr = set(df.loc[df.relayed == 1, "tx"])
    df = df[df.tx.isin(inr)].copy()
    df.to_csv(os.path.join(a.out, "trials.csv.gz"), index=False)
    bad = int((df.bytes_check != 0).sum())

    md = []
    def out(s=""):
        md.append(s)
        print(s)

    out("# What predicts a W3YA-1 relay, besides length")
    out()
    out("%d trials from %d in-range transmitters; %d with a Dire Wolf audio line, "
        "%d timestamped. Rebuilt AX.25 length disagrees with the logged length on %d."
        % (len(df), df.tx.nunique(), df.audio.notna().sum(), df.hour.notna().sum(), bad))
    out("Frames of 97 B or more (%d, none relayed) are excluded from everything below."
        % (df.L >= 97).sum())
    out()
    m = df[df.L <= 96].copy()
    m["band"] = pd.cut(m.L, [0, 82, 88, 96], labels=["<=82", "83-88", "89-96"])

    # collapse rare categories
    for c in ("w3ya_tx_same", "w3ya_tx_other", "w3ya_already"):
        m[c] = m[c].map({0: "no", 1: "yes"})
    for c in ("dtype", "hop_alias", "src_device", "tx_device", "tx_modem"):
        vc = m[c].value_counts()
        m[c] = m[c].where(m[c].map(vc) >= 100, "other (<100 trials)")
    m["hops_before"] = m.hops_before.clip(upper=3).astype(str).replace("3", "3+")
    m["path_entries"] = m.path_entries.clip(upper=5).astype(str).replace("5", "5+")

    categorical = ["dtype", "hop_alias", "hops_before", "path_entries", "src_device",
                   "tx_device", "tx_modem", "w3ya_tx_same", "w3ya_tx_other",
                   "w3ya_already", "w3ya_recent", "hour_block", "day", "tx_gap"]
    continuous = {"info_len": 10, "stuffed": 1, "trans_density": 0.01, "min_trans_64": 1,
                  "audio": 5, "twist_db": 1, "slicers": 1, "busy_1s": 1, "load_10s": 1,
                  "tx_km": 10, "tx_burst_10s": 1}
    station_level = {"tx_device", "tx_modem", "tx_km"}
    timed = {"busy_1s", "load_10s", "hour_block", "day", "w3ya_tx_same", "w3ya_tx_other",
             "w3ya_already", "w3ya_recent", "tx_gap", "tx_burst_10s"}

    # ---- descriptive: rate by level inside each band
    out("## Relay rate by variable, inside each length band")
    out()
    for c in categorical + list(continuous):
        d = m[m[c].notna()].copy()
        if c in COUNT_BINS:
            edges, labels = COUNT_BINS[c]
            d["lvl"] = pd.cut(d[c], edges, labels=labels)
        elif c in continuous:
            try:
                d["lvl"] = pd.qcut(d[c], 4, duplicates="drop")
            except ValueError:
                continue
        else:
            d["lvl"] = d[c]
        out("**%s**%s" % (c, " (timestamped half)" if c in timed else ""))
        out()
        out("| %s | <= 82 B | 83 to 88 B | 89 to 96 B |" % c)
        out("|---|---|---|---|")
        for lvl, g in d.groupby("lvl", observed=True):
            cells = []
            for b in ("<=82", "83-88", "89-96"):
                gb = g[g.band == b]
                cells.append("%d/%d (%.0f%%)" % (gb.relayed.sum(), len(gb), 100 * gb.relayed.mean())
                             if len(gb) else "-")
            out("| %s | %s |" % (lvl, " | ".join(cells)))
        out()

    # ---- models
    tests = categorical + list(continuous)
    alpha = 0.05 / (2 * len(tests))
    warnings.simplefilter("ignore")

    def fit(d, c, fe):
        """LR test and odds ratios for one variable. Returns (n, p, rows)."""
        d = d[d[c].notna()].copy()
        if fe:
            var = d.groupby("tx").relayed.agg(["min", "max"])
            d = d[d.tx.isin(var[var["min"] != var["max"]].index)]
        if d[c].nunique() < 2 or len(d) < 50:
            return len(d), float("nan"), []
        base = "relayed ~ bs(L, df=4)" + (" + C(tx)" if fe else "")
        if c in continuous:
            d["_v"] = d[c] / continuous[c]
            term, ref = "_v", None
        else:
            d = unseparate(d, c)
            if d[c].nunique() < 2:
                return len(d), float("nan"), []
            ref = d[c].value_counts().index[0]
            term = "C(%s, Treatment(reference=%r))" % (c, ref)
        m1, p = clustered(base + " + " + term, d, [term])
        ci = m1.conf_int()
        rows = []
        for t in m1.params.index:
            if not t.startswith(term) or not np.isfinite(ci.loc[t]).all() or abs(m1.params[t]) > 30:
                continue
            lab = ("per %g" % continuous[c]) if ref is None else \
                  "%s vs %s" % (re.sub(r".*\[T\.(.*)\]$", r"\1", t), ref)
            n_lvl = len(d) if ref is None else int((d[c] == re.sub(r".*\[T\.(.*)\]$", r"\1", t)).sum())
            rows.append((lab, math.exp(m1.params[t]), *(math.exp(v) for v in ci.loc[t]), n_lvl))
        return len(d), p, rows

    ranges = [("all lengths to 96 B", m), ("83 to 96 B only", m[m.L >= 83])]
    out("Trials are not independent: the same frame content repeats, W3NEP-2's "
        "95-byte frame %d times. Standard errors are clustered on frame content "
        "(source plus information field, %d distinct contents among %d trials) and "
        "the tests are cluster-robust Wald tests, so a beacon that repeats a "
        "thousand times counts as one cluster, not a thousand observations."
        % (int((m.src == "W3NEP-2").sum()), m.content.nunique(), len(m)))
    out()
    out("## Adjusted effect of each variable")
    out()
    out("relay ~ spline(length, 4 df) + transmitter + variable, Wald test on the "
        "variable's terms, fitted twice: over every length up to 96 B, and over 83 to 96 B "
        "alone, where the cliff is. Station-level variables (\\*) are fitted without "
        "the transmitter term. OR is per the unit shown for continuous variables and "
        "against the most common level for categorical ones; levels under 30 trials are "
        "not listed. Bonferroni over %d tests: p < %.5f." % (2 * len(tests), alpha))
    out()
    forest, summary = [], []
    for c in tests:
        fe = c not in station_level
        out("**%s**%s%s" % (c, " \\*" if not fe else "", " (timestamped half)" if c in timed else ""))
        out()
        out("| Range | Trials | Effect | Level n | OR | 95% CI | LR p |")
        out("|---|---|---|---|---|---|---|")
        for rname, d in ranges:
            try:
                n, p, rows = fit(d, c, fe)
            except Exception as e:
                out("| %s | | model failed: %s | | | | |" % (rname, type(e).__name__))
                continue
            sig = p < alpha
            summary.append((c, rname, n, p, sig))
            shown = [r for r in rows if r[4] >= 30]
            if not shown:
                out("| %s | %d | (no level with 30 trials) | | | | %s |" % (rname, n, "%.2g" % p))
            for i, (lab, o, lo, hi, nl) in enumerate(shown):
                out("| %s | %s | %s | %d | %.2f | %.2f to %.2f | %s |"
                    % (rname if i == 0 else "", n if i == 0 else "", lab, nl, o, lo, hi,
                       ("%.2g%s" % (p, " pass" if sig else "")) if i == 0 else ""))
                if c in continuous or c in ("w3ya_tx_same", "w3ya_tx_other", "w3ya_already"):
                    forest.append(("%s (%s)" % (c, "all" if rname.startswith("all") else "83-96"),
                                   o, lo, hi, sig))
        out()

    out("## Summary")
    out()
    out("| Variable | All lengths to 96 B: p | 83 to 96 B: p |")
    out("|---|---|---|")
    by = collections.defaultdict(dict)
    for c, rname, n, p, sig in summary:
        by[c][rname] = ("%.2g%s" % (p, " pass" if sig else "")) if p == p else "-"
    for c in tests:
        out("| %s%s | %s | %s |" % (c, " \\*" if c in station_level else "",
                                   by[c].get(ranges[0][0], "-"), by[c].get(ranges[1][0], "-")))
    out()

    # ---- joint model: every within-station variable at once, timestamped half
    # One representative per entangled family: data type stands for content
    # (source device and the bit-pattern variables follow from it), hop alias
    # for the path (hops_before and path_entries follow from it given the
    # station). w3ya_recent has 10 trials inside 60 s and cannot be estimated.
    within = ["dtype", "hop_alias", "w3ya_already", "w3ya_tx_same", "w3ya_tx_other",
              "busy_1s", "load_10s", "tx_burst_10s", "audio", "twist_db", "slicers",
              "min_trans_64", "hour_block"]
    d = m.dropna(subset=within).copy()
    for c in within:
        if c not in continuous:
            d = unseparate(d, c)
    var = d.groupby("tx").relayed.agg(["min", "max"])
    d = d[d.tx.isin(var[var["min"] != var["max"]].index)]
    terms = []
    for c in within:
        if c in continuous:
            d["_" + c] = d[c] / continuous[c]
            terms.append("_" + c)
        else:
            terms.append("C(%s, Treatment(reference=%r))" % (c, d[c].value_counts().index[0]))
    full, _ = clustered("relayed ~ bs(L, df=4) + C(tx) + " + " + ".join(terms), d, [])
    out("## Joint model, every within-station variable at once")
    out()
    out("Representatives only: data type stands in for content (source device and the "
        "bit-pattern measures follow from it), hop alias for the path (hops before and "
        "path entries follow from it once the station is fixed); fitting all of them "
        "together makes the covariance singular. Duplicate history within 60 s is left "
        "out: 10 trials.")
    out()
    out("Timestamped half, %d trials, %d transmitters, %d distinct contents. Each row is "
        "a cluster-robust Wald test on one variable's terms inside the full model: what "
        "that variable adds given all the others." % (len(d), d.tx.nunique(), d.content.nunique()))
    out()
    out("| Variable | Wald p, given all others |")
    out("|---|---|")
    for c, t in zip(within, terms):
        p = wald(full, [t])
        out("| %s | %s |" % (c, ("%.2g%s" % (p, " pass" if p < alpha else "")) if p == p else "-"))
    out()

    with open(os.path.join(a.out, "variables.md"), "w") as fh:
        fh.write("\n".join(md) + "\n")
    plot_forest(forest, os.path.join(a.out, "variables_or.png"), len(m))

def plot_forest(forest, path, n):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from w3ya_length_report import style, header, S1, MUTED, INK2, SURF
    forest = [f for f in forest if np.isfinite(f[2]) and np.isfinite(f[3]) and f[3] / max(f[2], 1e-9) < 1e6]
    fig, ax = plt.subplots(figsize=(8, 0.42 * len(forest) + 1.6), facecolor=SURF)
    style(ax)
    ax.yaxis.grid(False)
    ax.xaxis.grid(True, color="#e1e0d9", linewidth=0.6)
    for i, (c, o, lo, hi, sig) in enumerate(forest):
        ax.plot([lo, hi], [i, i], color=S1 if sig else MUTED, linewidth=2)
        ax.plot([o], [i], "o" if sig else "s", color=S1 if sig else MUTED, markersize=6,
                markeredgecolor=SURF)
    ax.axvline(1, color=INK2, linewidth=0.8)
    ax.set_xscale("log")
    ax.set_yticks(range(len(forest)))
    ax.set_yticklabels([f[0] for f in forest])
    ax.invert_yaxis()
    ax.set_xlabel("Adjusted odds ratio of a relay, 95% CI (filled: passes Bonferroni)", color=INK2)
    header(fig, "Which variables move W3YA-1's relay odds, length and station held fixed",
           "n = %d trials of 96 B or less; continuous variables per the unit in the table" % n)
    fig.savefig(path, dpi=150)
    plt.close(fig)

if __name__ == "__main__":
    main()
