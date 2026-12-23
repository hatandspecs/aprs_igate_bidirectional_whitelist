#!/usr/bin/env python3
"""Robustness checks on the W3YA-1 population analysis, added after review. Read-only.

    python w3ya_robustness.py LOGDIR --trials trials.csv.gz --out DIR

Runs in the aprs_analysis env. Four checks:

1. DETECTION. A relay my receiver misses reads as a refusal. For every
   transmission that a downstream digipeater proves W3YA-1 relayed, was W3YA-1's
   own copy decoded here? Broken down by the length W3YA-1 emitted and by how
   busy the channel was, so a detection gap that tracks length or congestion
   would show.
2. TRANSMITTER-LEVEL UNCERTAINTY. Frame-content clustering leaves station mix
   unaccounted for, and KE4MHE-10 supplies over half the trials. The shared-
   cliff L50s are re-estimated with a two-level bootstrap (transmitters, then
   frames within each transmitter), and the main odds ratios with standard
   errors clustered on transmitter.
3. SURVIVORSHIP. The analysis kept only transmitters W3YA-1 relayed at least
   once. Rates by length band are recomputed with every transmitter included.
4. THE ZERO COUNT AT 97 B AND UP, as distinct frames and transmitters, with a
   rule-of-three bound on each, since copies of one frame are not independent.
"""
import argparse, collections, os

import numpy as np
import pandas as pd
from scipy import special, optimize

from digi_relay_audit import logfiles
from w3ya_modem_population import load_groups, build_trials, chain, ts_seconds
from w3ya_variables import clustered, unseparate
import w3ya_models as wm

DIGI = "W3YA-1"
RNG = np.random.default_rng(20261129)
BANDS = [0, 82, 88, 92, 96, 999]
BLAB = ["<=82", "83-88", "89-92", "93-96", ">=97"]


def rate(k, n):
    return f"{k:,} of {n:,} ({100 * k / n:.1f}%)" if n else "-"


def detection(groups, R):
    R("## 1. Detection of W3YA-1's own copy when a downstream digipeater proves it relayed\n")
    when = collections.defaultdict(int)
    for gi, (_, cs) in enumerate(groups):
        for f in cs:
            if f.ts:
                when[int(ts_seconds(f.ts))] += 1
    rows = []
    for gi, (_, cs) in enumerate(groups):
        down = [f for f in cs if DIGI in chain(f) and chain(f)[-1] != DIGI]
        if not down:
            continue
        heard = any(chain(f) and chain(f)[-1] == DIGI for f in cs)
        f = down[0]
        ch = chain(f)
        after = len(ch) - ch.index(DIGI) - 1
        L_emit = f.on_air - 7 * after          # each later digipeater assumed to have inserted its call
        busy = np.nan
        tsl = [ts_seconds(c.ts) for c in cs if c.ts]
        if tsl:
            t0 = int(min(tsl))
            own = sum(1 for c in cs if c.ts and t0 <= ts_seconds(c.ts) <= t0 + 3)
            busy = sum(when[s] for s in range(t0, t0 + 4)) - own
        rows.append(dict(L=L_emit, heard=int(heard), busy=busy))
    d = pd.DataFrame(rows)
    d["band"] = pd.cut(d.L, BANDS, labels=BLAB)
    R(f"{len(d):,} transmissions proven relayed by a later digipeater; W3YA-1's copy decoded in "
      f"{rate(int(d.heard.sum()), len(d))}. Emitted length estimated as the downstream copy minus "
      "7 B per later digipeater.\n")
    R("| W3YA-1 emitted length | Decoded here |")
    R("|---|---|")
    for b, g in d.groupby("band", observed=True):
        R(f"| {b} B | {rate(int(g.heard.sum()), len(g))} |")
    t = d.dropna(subset=["busy"])
    t["busy_c"] = pd.cut(t.busy, [-1, 0, 1, 999], labels=["0", "1", "2+"])
    R("\n| Other frames heard in the 4 s from the original copy (timestamped half) | Decoded here |")
    R("|---|---|")
    for b, g in t.groupby("busy_c", observed=True):
        R(f"| {b} | {rate(int(g.heard.sum()), len(g))} |")
    R("")
    return d


def tx_level(d, R):
    R("## 2. Transmitter-level uncertainty\n")
    s = d.copy()
    s["hop"] = np.where(s.alias2 == "WIDE1-1", "WIDE1-1", "WIDE2-n and other")
    ti = pd.factorize(s.tx)[0]
    hi = (s.hop == "WIDE2-n and other").astype(int).to_numpy()
    L = s.L.to_numpy()
    y = s.relayed.to_numpy().astype(float)
    ntx = ti.max() + 1
    cell = (ti * 2 + hi) * 300 + np.minimum(L, 299)
    key = pd.factorize(s.tx + "|" + s.content)[0]
    tx_of_key = pd.Series(ti).groupby(key).first().to_numpy()
    keys_by_tx = [np.nonzero(tx_of_key == t)[0] for t in range(ntx)]

    def fit(w, th0=None):
        k = np.bincount(cell, weights=w * y, minlength=ntx * 600)
        n = np.bincount(cell, weights=w, minlength=ntx * 600)
        idx = np.nonzero(n)[0]
        t_, h_, L_, k_, n_ = idx // 600, (idx // 300) % 2, idx % 300, k[idx], n[idx]
        def nll(th):
            pl = special.expit(th[:ntx])[t_]
            l50, ls = th[ntx:ntx + 2][h_], th[ntx + 2:][h_]
            p = np.clip(pl * (1 - special.expit((L_ - l50) / np.exp(ls))), 1e-9, 1 - 1e-9)
            return -np.sum(k_ * np.log(p) + (n_ - k_) * np.log(1 - p))
        if th0 is None:
            th0 = np.r_[np.full(ntx, -1.0), [85.0, 90.0], [np.log(2)] * 2]
        bnd = [(-10, 10)] * ntx + [(55, 130)] * 2 + [(np.log(0.2), np.log(20))] * 2
        return optimize.minimize(nll, th0, method="L-BFGS-B", bounds=bnd).x

    th = fit(np.ones(len(y)))
    boots = []
    for _ in range(150):
        ct = np.bincount(RNG.integers(0, ntx, ntx), minlength=ntx)
        wk = np.zeros(key.max() + 1)
        for t in np.nonzero(ct)[0]:
            ks = keys_by_tx[t]
            if len(ks):
                wk[ks] += ct[t] * np.bincount(RNG.integers(0, len(ks), len(ks)), minlength=len(ks))
        w = wk[key]
        b = fit(w, th)
        boots.append(b[ntx:ntx + 2])
    B = np.array(boots)
    q = lambda v: np.percentile(v, [2.5, 97.5])
    R(f"Shared-cliff fit, {ntx} transmitters. Two-level bootstrap, 150 resamples: transmitters "
      "with replacement, then that transmitter's frames with replacement.\n")
    R("| Hop | L50 | 95% CI, frames only (published) | 95% CI, transmitters then frames |")
    R("|---|---|---|---|")
    pub = {"WIDE1-1": "78.9 to 87.8 B", "WIDE2-n and other": "89.0 to 93.3 B"}
    for j, h in enumerate(["WIDE1-1", "WIDE2-n and other"]):
        lo, hi2 = q(B[:, j])
        R(f"| {h} | {th[ntx + j]:.1f} B | {pub[h]} | {lo:.1f} to {hi2:.1f} B |")
    lo, hi2 = q(B[:, 1] - B[:, 0])
    R(f"\nL50 difference: {th[ntx + 1] - th[ntx]:.1f} B, published 95% CI 4.6 to 13.3; "
      f"transmitter-level 95% CI {lo:.1f} to {hi2:.1f} B.\n")

    R("Odds ratios, relay ~ spline(length) + transmitter + variable, trials of 96 B or less, "
      "standard errors clustered on frame content (published) and on transmitter:\n")
    R("| Variable | Effect | OR | 95% CI, frame clusters | 95% CI, transmitter clusters | Transmitters |")
    R("|---|---|---|---|---|---|")
    base = d[d.L.le(96)].copy()
    specs = [("message vs other type", "is_msg", None, "is_msg"),
             ("WIDE1-1 vs other hop", "is_w1", None, "is_w1"),
             ("gap 1 to 2 s vs 6 to 30 s", "C(tx_gap, Treatment('6-30 s'))", "timed",
              "C(tx_gap, Treatment('6-30 s'))[T.1-2 s]"),
             ("per other frame within 1 s", "busy_1s", "timed", "busy_1s")]
    base["is_msg"] = (base.dtype == "message").astype(int)
    base["is_w1"] = (base.hop_alias == "WIDE1-1").astype(int)
    for label, term, need, coef in specs:
        t = base.dropna(subset=["day"]) if need else base
        t = unseparate(t, "tx")
        f = f"relayed ~ bs(L, df=4) + C(tx) + {term}"
        r1, _ = clustered(f, t, [])
        import statsmodels.api as sm, statsmodels.formula.api as smf
        r2 = smf.glm(f, t, family=sm.families.Binomial()).fit(
            cov_type="cluster", cov_kwds={"groups": pd.factorize(t.tx)[0]})
        b = r1.params[coef]
        c1 = np.exp(b + np.array([-1.96, 1.96]) * r1.bse[coef])
        c2 = np.exp(b + np.array([-1.96, 1.96]) * r2.bse[coef])
        R(f"| {label} | | {np.exp(b):.2f} | {c1[0]:.2f} to {c1[1]:.2f} | {c2[0]:.2f} to {c2[1]:.2f} | {t.tx.nunique()} |")
    R("")


def survivorship(groups, R):
    R("## 3. Survivorship: every transmitter, relayed or not\n")
    tr = build_trials(groups, DIGI)
    df = pd.DataFrame([dict(tx=x, L=L, relayed=int(r)) for x, L, r, own, f in tr])
    inr = set(df.loc[df.relayed == 1, "tx"])
    out = df[~df.tx.isin(inr)]
    R(f"{df.tx.nunique()} transmitters offered W3YA-1 a frame; {len(inr)} were relayed at least once. "
      f"The other {out.tx.nunique()} supplied {len(out)} trials.\n")
    df["band"] = pd.cut(df.L, BANDS, labels=BLAB)
    R("| Length | In-range transmitters only (published) | Every transmitter |")
    R("|---|---|---|")
    for b, g in df.groupby("band", observed=True):
        gi = g[g.tx.isin(inr)]
        R(f"| {b} B | {rate(int(gi.relayed.sum()), len(gi))} | {rate(int(g.relayed.sum()), len(g))} |")
    R("")


def zero_bound(d, R):
    R("## 4. The zero count at 97 B and up\n")
    z = d[d.L >= 97]
    nc, nt = z.content.nunique(), z.tx.nunique()
    R(f"{len(z):,} trials, {nc:,} distinct frames, {nt} transmitters, 0 relays.\n")
    R("| Counting unit | n | Approximate 95% upper bound on the relay rate (3/n) |")
    R("|---|---|---|")
    for lab, n in (("trials (copies)", len(z)), ("distinct frames", nc), ("transmitters", nt)):
        R(f"| {lab} | {n:,} | {300 / n:.3g}% |")
    R("\nThe rule of three assumes independent units. Copies of one frame are not; distinct frames "
      "from one transmitter are closer to it; transmitters closer still.\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logdir")
    ap.add_argument("--trials", required=True)
    ap.add_argument("--out", default="robustness")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    R = wm.Report(os.path.join(a.out, "robustness.md"))
    R("# Robustness checks on the W3YA-1 population analysis\n")
    groups, _, _, _ = load_groups(logfiles(a.logdir))
    detection(groups, R)
    d = wm.load(a.trials)
    tx_level(d, R)
    survivorship(groups, R)
    zero_bound(d, R)
    R.save()


if __name__ == "__main__":
    main()
