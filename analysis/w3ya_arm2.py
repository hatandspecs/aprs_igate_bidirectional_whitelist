#!/usr/bin/env python3
"""Archive tests of the W3YA-1 hypotheses that need no transmissions. Read-only.

    python w3ya_arm2.py LOGDIR --trials-dir DIR [--out DIR]

Runs in the aprs_analysis env (statsmodels, pandas). LOGDIR is the archive
the population analysis used; --trials-dir holds variables_<DIGI>/trials.csv.gz
from `w3ya_variables.py --digi <DIGI>` for the comparison digipeaters.

H3  Collisions and bursts: is the cost specific to W3YA-1? The same model,
    relay ~ spline(length) + transmitter + gap + busy count, clustered on
    frame content, fitted for W3YA-1 and for each comparison digipeater.
H4  Messages: what kind of message frames are refused, and does timing
    (bursts, collisions, other copies of the same frame nearby) explain it?
H5  Frame-specific factors: (a) is the NJ3T-4 93 B against W3NEP-2 95 B
    contrast a sharp byte edge or something about those frames; (b) do other
    stations' copies of the same frame within 3 s cost relays?
H6  The rise after 2026-11-23: does it hold within each transmitter, and did
    my receiver's view of W3YA-1 change at the same time?

Every model is restricted to timestamped trials of 96 B or less unless it
says otherwise, matching w3ya_variables.py.
"""
import argparse, collections, os, re, zlib

import numpy as np
import pandas as pd

from digi_relay_audit import logfiles
from w3ya_modem_population import load_groups, build_trials, chain, ts_seconds
from w3ya_variables import iter_with_audio, clustered, unseparate, DTYPE

DIGI = "W3YA-1"
POST = "2026-11-23"
TELEM = re.compile(r"^(PARM|UNIT|EQNS|BITS)\.")


def msg_kind(src, info):
    """Sort an APRS message frame (`:` + 9-char addressee + `:` + text)."""
    if len(info) < 11 or info[10] != ":":
        return "malformed"
    to, text = info[1:10].strip().upper(), info[11:]
    if TELEM.match(text):
        return "telemetry definition"
    if to.startswith(("BLN", "NWS", "SKY", "CWA")):
        return "bulletin"
    if re.match(r"^(ack|rej)[A-Za-z0-9}]{1,5}\s*$", text):
        return "ack or reject"
    if to == src.upper():
        return "addressed to itself"
    return "person to person"


def or_ci(res, name):
    b, se = res.params[name], res.bse[name]
    return np.exp(b), np.exp(b - 1.96 * se), np.exp(b + 1.96 * se), res.pvalues[name]


def rate(s):
    return f"{int(s.sum())} of {len(s)} ({100 * s.mean():.0f}%)" if len(s) else "-"


def build(logdir):
    files = logfiles(logdir)
    audio = {}
    groups, _, _, _ = load_groups(files, frames=iter_with_audio(files, audio))
    when = collections.defaultdict(list)            # second -> [(transmitter, group)]
    for gi, (_, cs) in enumerate(groups):
        for f in cs:
            if f.ts:
                ch = chain(f)
                when[int(ts_seconds(f.ts))].append((ch[-1] if ch else f.src.upper(), gi))
    gid = {id(f): gi for gi, (_, cs) in enumerate(groups) for f in cs}

    rows = []
    for x, L, rel, own, f in build_trials(groups, DIGI):
        if not f.ts:
            continue
        gi, t = gid[id(f)], int(ts_seconds(f.ts))
        own_prev = [t - s for s in range(t - 30, t) for (y, g) in when[s] if y == x and g != gi]
        gap = min(own_prev) if own_prev else None
        d = DTYPE.get(f.info[:1], "other") if f.info else "empty"
        rows.append(dict(
            tx=x, L=L, relayed=int(rel), src=f.src.upper(), day=f.ts[:10],
            content="%s|%08x" % (f.src.upper(), zlib.crc32(f.info.encode("latin-1", "replace"))),
            dtype=d, kind=msg_kind(f.src, f.info) if d == "message" else d,
            hop=f.digis[f.used_to + 1].upper(),
            tx_gap=("> 30 s" if gap is None else "1-2 s" if gap <= 2 else
                    "3-5 s" if gap <= 5 else "6-30 s"),
            busy_1s=sum(1 for s in (t - 1, t, t + 1) for (y, g) in when[s]
                        if y not in (x, DIGI) and g != gi),
            # other transmitters' copies of THIS transmission within 3 s,
            # i.e. other digipeaters relaying the same frame at the same moment
            same_3s=sum(1 for s in range(t - 3, t + 4) for (y, g) in when[s]
                        if g == gi and y not in (x, DIGI)),
        ))
    df = pd.DataFrame(rows)
    inr = set(df.loc[df.relayed == 1, "tx"])
    df = df[df.tx.isin(inr)].copy()

    # W3YA-1 as my receiver hears it: audio level of its own direct beacons,
    # and whether I decode its relay when a downstream digipeater proves it.
    lvl, proof = [], []
    for _, cs in groups:
        for f in cs:
            if f.src.upper() == DIGI and not chain(f) and f.ts and id(f) in audio:
                lvl.append((f.ts[:10], int(audio[id(f)][0])))
        down = [f for f in cs if DIGI in chain(f) and chain(f)[-1] != DIGI and f.ts]
        if down:
            heard = any(chain(f) and chain(f)[-1] == DIGI for f in cs)
            proof.append((min(f.ts for f in down)[:10], int(heard)))
    return df, pd.DataFrame(lvl, columns=["day", "level"]), pd.DataFrame(proof, columns=["day", "heard"])


def h3(out, df, trials_dir):
    out.append("## H3. Collisions and bursts at W3YA-1 and at three other digipeaters\n")
    out.append("Same model for each digipeater: relay ~ spline(length) + transmitter + "
               "gap since the transmitter's previous frame + other frames within 1 s, "
               "timestamped trials of 96 B or less, standard errors clustered on frame "
               "content. For the comparison digipeaters the trial tables come from "
               "`w3ya_variables.py --digi`.\n")
    out.append("| Digipeater | Trials | Rate, gap 1-2 s | Rate, gap 6-30 s | OR gap 1-2 s vs 6-30 s | 95% CI | OR per other frame within 1 s | 95% CI |")
    out.append("|---|---|---|---|---|---|---|---|")
    sets = [(DIGI, df)]
    for d in ("KE4MHE-10", "WO3T-1", "K3DNA"):
        p = os.path.join(trials_dir, f"variables_{d}", "trials.csv.gz")
        if os.path.exists(p):
            sets.append((d, pd.read_csv(p)))
    for name, t in sets:
        t = t[t.L.le(96) & t.day.notna() & t.tx_gap.notna()].copy()
        t = unseparate(t, "tx")
        try:
            res, _ = clustered("relayed ~ bs(L, df=4) + C(tx) + C(tx_gap, Treatment('6-30 s')) + busy_1s",
                               t, ["C(tx_gap"])
            g = or_ci(res, "C(tx_gap, Treatment('6-30 s'))[T.1-2 s]")
            b = or_ci(res, "busy_1s")
            out.append(f"| {name} | {len(t)} | {rate(t[t.tx_gap == '1-2 s'].relayed)} | "
                       f"{rate(t[t.tx_gap == '6-30 s'].relayed)} | {g[0]:.2f} | {g[1]:.2f} to {g[2]:.2f} | "
                       f"{b[0]:.2f} | {b[1]:.2f} to {b[2]:.2f} |")
        except Exception as e:
            out.append(f"| {name} | {len(t)} | model failed: {type(e).__name__} | | | | | |")
    out.append("")


def h4(out, df):
    out.append("## H4. Which message frames are refused, and whether timing explains it\n")
    m = df[df.dtype == "message"]
    out.append("Message frames by kind, all timestamped lengths:\n")
    out.append("| Kind | Trials | Transmitters | 82 B or less | 83 to 96 B | Gap 1-2 s share | Another copy of the same frame within 3 s, share |")
    out.append("|---|---|---|---|---|---|---|")
    for k, s in m.groupby("kind"):
        out.append(f"| {k} | {len(s)} | {s.tx.nunique()} | {rate(s[s.L <= 82].relayed)} | "
                   f"{rate(s[(s.L > 82) & (s.L <= 96)].relayed)} | {100 * (s.tx_gap == '1-2 s').mean():.0f}% | "
                   f"{100 * (s.same_3s > 0).mean():.0f}% |")
    out.append("")
    iso = df[(df.L <= 82) & df.tx_gap.isin(["6-30 s", "> 30 s"]) & (df.busy_1s == 0) & (df.same_3s == 0)]
    out.append("Isolated frames only (82 B or less, gap over 5 s, nothing else within 1 s, "
               "no other copy of the same frame within 3 s):\n")
    out.append("| Type | Relayed |")
    out.append("|---|---|")
    for k in ("position", "Mic-E", "status", "telemetry", "message"):
        out.append(f"| {k} | {rate(iso[iso.dtype == k].relayed)} |")
    for k in sorted(set(iso.loc[iso.dtype == 'message', 'kind'])):
        out.append(f"| message: {k} | {rate(iso[iso.kind == k].relayed)} |")
    out.append("")
    t = df[df.L.le(96)].copy()
    t["is_msg"] = (t.dtype == "message").astype(int)
    t = unseparate(t, "tx")
    for label, f in (("length, transmitter", "relayed ~ bs(L, df=4) + C(tx) + is_msg"),
                     ("plus gap, busy, same-frame copies",
                      "relayed ~ bs(L, df=4) + C(tx) + is_msg + C(tx_gap, Treatment('6-30 s')) + busy_1s + same_3s")):
        res, _ = clustered(f, t, ["is_msg"])
        o = or_ci(res, "is_msg")
        out.append(f"- Message OR, adjusted for {label}: {o[0]:.3f} (95% CI {o[1]:.3f} to {o[2]:.3f}), p = {o[3]:.2g}")
    out.append("")


def h5(out, df):
    out.append("## H5. Frame-specific factors\n")
    k = df[(df.tx == "KE4MHE-10") & df.L.between(90, 96)]
    out.append("KE4MHE-10's relays for others, 90 to 96 B, by length and original source "
               "(sources with 20 or more trials):\n")
    out.append("| Length | Source | Relayed |")
    out.append("|---|---|---|")
    for (L, s), g in k.groupby(["L", "src"]):
        if len(g) >= 20:
            out.append(f"| {L} B | {s} | {rate(g.relayed)} |")
    out.append("")
    out.append("| Length | All sources through KE4MHE-10 |")
    out.append("|---|---|")
    for L, g in k.groupby("L"):
        out.append(f"| {L} B | {rate(g.relayed)} |")
    out.append("")
    for s, L in (("NJ3T-4", 93), ("W3NEP-2", 95)):
        g = k[(k.src == s) & (k.L == L)]
        if len(g):
            out.append(f"- {s} {L} B through KE4MHE-10: other copies of the same frame within 3 s, "
                       f"mean {g.same_3s.mean():.2f}; share with any {100 * (g.same_3s > 0).mean():.0f}%; "
                       f"other frames within 1 s, mean {g.busy_1s.mean():.2f}")
    t = df[df.L.le(96)].copy()
    t = unseparate(t, "tx")
    res, _ = clustered("relayed ~ bs(L, df=4) + C(tx) + C(dtype) + same_3s + busy_1s", t, ["same_3s"])
    o = or_ci(res, "same_3s")
    out.append(f"- Each other copy of the same frame within 3 s, adjusted for length, transmitter, "
               f"type and busy count: OR {o[0]:.2f} (95% CI {o[1]:.2f} to {o[2]:.2f}), p = {o[3]:.2g}, "
               f"{len(t)} trials")
    out.append("")


def h6(out, df, lvl, proof):
    out.append("## H6. The rise after 2026-11-23\n")
    t = df[df.L.le(96)].copy()
    t["post"] = (t.day >= POST).astype(int)
    t = unseparate(t, "tx")
    res, _ = clustered("relayed ~ bs(L, df=4) + C(tx) + post", t, ["post"])
    o = or_ci(res, "post")
    out.append(f"- Within transmitter and length: OR after against before {o[0]:.2f} "
               f"(95% CI {o[1]:.2f} to {o[2]:.2f}), p = {o[3]:.2g}, {len(t)} trials")
    for x in ("KE4MHE-10", "WO3T-1", "K3DNA", "N3SNN-3"):
        s = t[t.tx == x]
        if len(s):
            out.append(f"- {x}, 82 B or less: before {rate(s[(s.post == 0) & (s.L <= 82)].relayed)}, "
                       f"after {rate(s[(s.post == 1) & (s.L <= 82)].relayed)}")
    lvl["post"] = lvl.day >= POST
    proof["post"] = proof.day >= POST
    out.append(f"- W3YA-1's own direct beacons at my receiver, audio level median: before "
               f"{lvl[~lvl.post].level.median():.0f} (n {int((~lvl.post).sum())}), after "
               f"{lvl[lvl.post].level.median():.0f} (n {int(lvl.post.sum())})")
    out.append(f"- When a downstream digipeater proves W3YA-1 relayed a frame, I also decoded "
               f"W3YA-1's own copy: before {rate(proof[~proof.post].heard)}, after {rate(proof[proof.post].heard)}")
    out.append("")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logdir")
    ap.add_argument("--trials-dir", required=True)
    ap.add_argument("--out", default="arm2")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    df, lvl, proof = build(a.logdir)
    out = ["# Archive tests of H3 to H6\n",
           f"{len(df)} timestamped W3YA-1 trials from {df.tx.nunique()} transmitters, "
           f"{df.day.min()} to {df.day.max()}.\n"]
    h3(out, df, a.trials_dir)
    h4(out, df)
    h5(out, df)
    h6(out, df, lvl, proof)
    with open(os.path.join(a.out, "arm2.md"), "w") as fh:
        fh.write("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
