#!/usr/bin/env python3
"""Seven models of whether W3YA-1 relays a frame. Read-only.

    conda run -n aprs_analysis python w3ya_models.py TRIALS_CSV --out DIR [--only N,N]

TRIALS_CSV is the trials.csv.gz that w3ya_variables.py writes: one row per
trial, every variable. Sections, each writing into DIR/models.md:

  1  dose-response     P = plateau * (1 - logistic((L - L50) / s)), per
                       group, with cluster-bootstrap CIs. Separates how well
                       W3YA-1 hears a station (plateau) from where the length
                       cliff sits (L50).
  2  mixed effects     Bayesian logistic regression, crossed random
                       intercepts for transmitter, frame content and day.
  3  Firth             penalized logistic regression, so levels with zero
                       relays get finite estimates instead of being dropped.
  4  conditional logit matched on frame content: identical frames arriving
                       by different paths, so content cancels exactly.
  5  trend tests       ordered variables as one trend term, plus the
                       departure from a straight trend.
  6  GAM               penalized smooths for continuous variables and time,
                       with a separate length curve per hop alias.
  7  boosting + SHAP   exploratory: gradient boosting, cross-validated with
                       frame content kept within a fold.

Trials repeat (one beacon is thousands of trials), so every interval here is
either a cluster bootstrap over frame content, clustered standard errors on
frame content, or a model with frame content as a random effect. Where one
is not, the section says so.
"""
import argparse, math, os, warnings

import numpy as np
import pandas as pd
from scipy import optimize, special, stats

warnings.simplefilter("ignore")
RNG = np.random.default_rng(20261128)
BOOT = 300

# ------------------------------------------------------------------ data
def load(path):
    d = pd.read_csv(path)
    d["content_code"] = pd.factorize(d.content)[0]
    d["alias2"] = d.hop_alias.where(d.hop_alias.isin(["WIDE1-1", "WIDE2-1"]), "other")
    d["band5"] = pd.cut(d.L, [0, 82, 88, 92, 96, 999],
                        labels=["<=82", "83-88", "89-92", "93-96", ">=97"]).astype(str)
    vc = d.dtype.value_counts()
    d["dtype_c"] = d.dtype.where(d.dtype.map(vc) >= 100, "other")
    if d.day.notna().any():
        t0 = pd.to_datetime(d.day.dropna()).min()
        d["t_days"] = (pd.to_datetime(d.day) - t0).dt.days + d.hour.fillna(0) / 24
    gap_order = {"1-2 s": 0, "3-5 s": 1, "6-30 s": 2, "> 30 s": 3}
    d["tx_gap_score"] = d.tx_gap.map(gap_order)
    d["hops_score"] = d.hops_before.clip(upper=3)
    d["burst_score"] = d.tx_burst_10s.clip(upper=3)
    d["busy_score"] = d.busy_1s.clip(upper=2)
    d["load_score"] = pd.cut(d.load_10s, [-1, 0, 1, 2, 4, 999], labels=False)
    d["slicer_score"] = pd.cut(d.slicers, [-1, 3, 5, 7, 9], labels=False)
    return d

class Report:
    def __init__(self, path):
        self.path, self.lines = path, []
    def __call__(self, s=""):
        self.lines.append(s)
        print(s)
    def save(self):
        with open(self.path, "w") as fh:
            fh.write("\n".join(self.lines) + "\n")

# ------------------------------------------------------------------ plots
INK, INK2, MUTED, GRID, AXIS, SURF = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7", "#fcfcfb"
S1, S2, S3 = "#2a78d6", "#eb6834", "#1baf7a"

def plt_setup():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt

def style(ax):
    ax.set_facecolor(SURF)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)

def header(fig, title, subtitle, top=0.89):
    fig.text(0.012, 0.985, title, color=INK, fontsize=12, va="top")
    fig.text(0.012, 0.985 - 0.05 * (6 / fig.get_figheight()), subtitle, color=INK2, fontsize=9, va="top")
    fig.tight_layout(rect=(0, 0, 1, top))

# ============================================================ 1 dose-response
def dr_prob(theta, L):
    pl, l50, ls = theta
    return special.expit(pl) * (1 - special.expit((L - l50) / math.exp(ls)))

def dr_fit(L, k, n, start=None):
    """MLE on counts aggregated by length. theta = (logit plateau, L50, log s)."""
    def nll(th):
        p = np.clip(dr_prob(th, L), 1e-9, 1 - 1e-9)
        return -np.sum(k * np.log(p) + (n - k) * np.log(1 - p))
    p0 = (k[L <= 82].sum() + 0.5) / (n[L <= 82].sum() + 1)
    th0 = start if start is not None else (special.logit(p0), 88.0, math.log(2.0))
    r = optimize.minimize(nll, th0, method="L-BFGS-B",
                          bounds=[(-8, 8), (60, 130), (math.log(0.2), math.log(20))])
    return r.x, r.fun

def dr_group(g):
    """Fit plus cluster bootstrap over frame content."""
    L = g.L.to_numpy()
    y = g.relayed.to_numpy()
    codes, cc = np.unique(g.content_code.to_numpy(), return_inverse=True)
    Lmax = int(L.max()) + 1
    k = np.bincount(L, weights=y, minlength=Lmax)
    n = np.bincount(L, minlength=Lmax).astype(float)
    Ls = np.arange(Lmax)
    keep = n > 0
    th, _ = dr_fit(Ls[keep], k[keep], n[keep])
    boots = []
    for _ in range(BOOT):
        w = np.bincount(RNG.integers(0, len(codes), len(codes)), minlength=len(codes))[cc]
        kb = np.bincount(L, weights=w * y, minlength=Lmax)
        nb = np.bincount(L, weights=w, minlength=Lmax)
        kk = nb > 0
        tb, _ = dr_fit(Ls[kk], kb[kk], nb[kk], start=th)
        boots.append(tb)
    return th, np.array(boots)

def shared_cliff(d):
    """Plateau per transmitter, L50 and width per hop group, by maximum
    likelihood on counts aggregated by (transmitter, hop, length); cluster
    bootstrap over frame content for the L50s."""
    s = d.copy()
    s["hop"] = np.where(s.alias2 == "WIDE1-1", "WIDE1-1", "WIDE2-n and other")
    hops = ["WIDE1-1", "WIDE2-n and other"]
    ti = pd.factorize(s.tx)[0]
    hi = (s.hop == hops[1]).astype(int).to_numpy()
    L = s.L.to_numpy()
    y = s.relayed.to_numpy().astype(float)
    ntx = ti.max() + 1
    cell = (ti * 2 + hi) * 300 + np.minimum(L, 299)
    codes, cc = np.unique(s.content_code.to_numpy(), return_inverse=True)

    def agg(w):
        k = np.bincount(cell, weights=w * y, minlength=ntx * 2 * 300)
        n = np.bincount(cell, weights=w, minlength=ntx * 2 * 300)
        idx = np.nonzero(n)[0]
        return idx // 600, (idx // 300) % 2, idx % 300, k[idx], n[idx]

    def fit(w, th0=None):
        t_, h_, L_, k_, n_ = agg(w)
        def nll(th):
            pl = special.expit(th[:ntx])[t_]
            l50, ls = th[ntx:ntx + 2][h_], th[ntx + 2:][h_]
            p = np.clip(pl * (1 - special.expit((L_ - l50) / np.exp(ls))), 1e-9, 1 - 1e-9)
            return -np.sum(k_ * np.log(p) + (n_ - k_) * np.log(1 - p))
        if th0 is None:
            th0 = np.r_[np.full(ntx, -1.0), [85.0, 90.0], [math.log(2)] * 2]
        bnd = [(-10, 10)] * ntx + [(55, 130)] * 2 + [(math.log(0.2), math.log(20))] * 2
        return optimize.minimize(nll, th0, method="L-BFGS-B", bounds=bnd).x

    w1 = np.ones(len(y))
    th = fit(w1)
    boots = []
    for _ in range(BOOT // 3):
        w = np.bincount(RNG.integers(0, len(codes), len(codes)), minlength=len(codes))[cc].astype(float)
        boots.append(fit(w, th)[ntx:ntx + 2])
    return {"l50": th[ntx:ntx + 2], "s": np.exp(th[ntx + 2:])}, np.array(boots), hops

def section_dose(d, R, out):
    R("## 1. Dose-response: plateau and cliff location")
    R()
    R("P(relay) = plateau x (1 - logistic((L - L50) / s)), fitted by maximum likelihood "
      "on every trial including those of 97 B and more, which pin the upper tail. "
      "Plateau is the relay rate for short frames, mostly a matter of how well W3YA-1 "
      "hears that transmitter. L50 is the length at which the rate falls to half the "
      "plateau. Intervals: %d cluster-bootstrap resamples of frame content, 2.5th to "
      "97.5th percentile." % BOOT)
    R()
    groups = [("all transmitters", d),
              ("hop WIDE1-1", d[d.alias2 == "WIDE1-1"]),
              ("hop WIDE2-1", d[d.alias2 == "WIDE2-1"]),
              ("own frames (hops before = 0)", d[d.hops_before == 0]),
              ("relayed for others (hops before >= 1)", d[d.hops_before >= 1]),
              ("position reports only", d[d.dtype == "position"])]
    res = {}
    R("| Group | Trials | Contents | Plateau | 95% CI | L50 (B) | 95% CI | Width s (B) |")
    R("|---|---|---|---|---|---|---|---|")
    for name, g in groups:
        th, b = dr_group(g)
        res[name] = (th, b)
        pl = special.expit(b[:, 0])
        R("| %s | %d | %d | %.1f%% | %.1f to %.1f%% | %.1f | %.1f to %.1f | %.1f |"
          % (name, len(g), g.content.nunique(), 100 * special.expit(th[0]),
             100 * np.percentile(pl, 2.5), 100 * np.percentile(pl, 97.5),
             th[1], np.percentile(b[:, 1], 2.5), np.percentile(b[:, 1], 97.5), math.exp(th[2])))
    R()
    dlt = res["hop WIDE2-1"][1][:, 1] - res["hop WIDE1-1"][1][:, 1]
    R("L50 for WIDE2-1 minus WIDE1-1: %.1f B, 95%% CI %.1f to %.1f (bootstrap, the two "
      "groups resampled independently)." % (res["hop WIDE2-1"][0][1] - res["hop WIDE1-1"][0][1],
                                            np.percentile(dlt, 2.5), np.percentile(dlt, 97.5)))
    R()

    # shared-cliff model: a plateau per transmitter, a cliff per hop alias
    R("**The pooled curves above mix stations.** Short WIDE1-1 frames come mostly from "
      "well-heard stations and long ones mostly from poorly heard ones, so a pooled "
      "curve folds each station's plateau into the length effect. The model that "
      "separates them gives every transmitter its own plateau and each hop alias one "
      "shared cliff: P = plateau(transmitter) x (1 - logistic((L - L50(hop)) / s(hop))). "
      "Intervals: %d cluster-bootstrap resamples." % (BOOT // 3))
    R()
    sh, boots_sh, hops = shared_cliff(d)
    R("| Hop | L50 (B) | 95% CI | Width s (B) |")
    R("|---|---|---|---|")
    for j, h in enumerate(hops):
        R("| %s | %.1f | %.1f to %.1f | %.1f |" % (h, sh["l50"][j], *np.percentile(boots_sh[:, j], [2.5, 97.5]),
                                                 sh["s"][j]))
    dl = boots_sh[:, 1] - boots_sh[:, 0]
    R()
    R("L50 difference, %s minus %s: %.1f B, 95%% CI %.1f to %.1f."
      % (hops[1], hops[0], sh["l50"][1] - sh["l50"][0], np.percentile(dl, 2.5), np.percentile(dl, 97.5)))
    R()

    # per transmitter
    R("Per transmitter, where it has at least 30 trials below 83 B, 30 at 83 B or more, "
      "and 10 relays:")
    R()
    R("| Transmitter | Trials | Plateau | L50 (B) | 95% CI | Identified? |")
    R("|---|---|---|---|---|---|")
    pts = []
    for tx, g in d.groupby("tx"):
        if (g.L <= 82).sum() < 30 or (g.L >= 83).sum() < 30 or g.relayed.sum() < 10:
            continue
        th, b = dr_group(g)
        lo, hi = np.percentile(b[:, 1], [2.5, 97.5])
        ident = hi - lo < 15
        R("| %s | %d | %.1f%% | %.1f | %.1f to %.1f | %s |"
          % (tx, len(g), 100 * special.expit(th[0]), th[1], lo, hi, "yes" if ident else "no, interval > 15 B"))
        pts.append((tx, special.expit(th[0]), th[1], lo, hi, ident))
    R()
    idp = [p for p in pts if p[5]]
    if idp:
        R("Across the %d transmitters with an identified L50, plateau runs %.0f%% to %.0f%% "
          "(a factor of %.1f) while L50 runs %.1f to %.1f B. A limit at the digipeater "
          "predicts the same L50 whatever the plateau; a signal-margin limit predicts that "
          "better-heard stations get longer frames through. %s"
          % (len(idp), 100 * min(q[1] for q in idp), 100 * max(q[1] for q in idp),
             max(q[1] for q in idp) / min(q[1] for q in idp),
             min(q[2] for q in idp), max(q[2] for q in idp),
             "Too few transmitters for a correlation test; the spread is the evidence."
             if len(idp) < 8 else ""))
        R()

    plt = plt_setup()
    fig, ax = plt.subplots(figsize=(8, 4.6), facecolor=SURF)
    style(ax)
    grid = np.arange(40, 131)
    for name, col, mk in (("hop WIDE1-1", S2, "s"), ("hop WIDE2-1", S1, "o")):
        g = [x for x in groups if x[0] == name][0][1]
        agg = g.groupby("L").relayed.agg(["sum", "count"])
        agg = agg[agg["count"] >= 20]
        ax.plot(agg.index, 100 * agg["sum"] / agg["count"], mk, color=col, markersize=4,
                alpha=0.55, markeredgecolor=SURF)
        th, b = res[name]
        curves = np.array([dr_prob(t, grid) for t in b])
        ax.fill_between(grid, 100 * np.percentile(curves, 2.5, 0), 100 * np.percentile(curves, 97.5, 0),
                        color=col, alpha=0.15, linewidth=0)
        ax.plot(grid, 100 * dr_prob(th, grid), color=col, linewidth=2)
        ax.text(th[1] + 1.5, 100 * dr_prob(th, th[1]) + 2, "%s  L50 %.0f B" % (name[4:], th[1]),
                color=INK2, fontsize=9)
    ax.set_xlabel("On-air length W3YA-1 heard (bytes)", color=INK2)
    ax.set_ylabel("Relayed (%)", color=INK2)
    header(fig, "Where W3YA-1's length cliff sits, by the hop it would take",
           "dose-response fit with 95% cluster-bootstrap band; dots are lengths with 20+ trials")
    fig.savefig(os.path.join(out, "m1_dose_response.png"), dpi=150)
    plt.close(fig)

    if pts:
        fig, ax = plt.subplots(figsize=(8, 4.6), facecolor=SURF)
        style(ax)
        for tx, pl, l50, lo, hi, ident in pts:
            col = S1 if ident else MUTED
            ax.plot([100 * pl] * 2, [lo, hi], color=col, linewidth=1.5)
            ax.plot([100 * pl], [l50], "o" if ident else "s", color=col, markersize=6, markeredgecolor=SURF)
            ax.text(100 * pl + 0.6, l50, tx, fontsize=8, color=INK2, va="center")
        ax.set_xlabel("Plateau: relay rate for short frames (%)", color=INK2)
        ax.set_ylabel("L50 (bytes), 95% CI", color=INK2)
        ax.set_ylim(70, 110)
        header(fig, "Does a better-heard station get longer frames through W3YA-1?",
               "one point per transmitter; grey: L50 not identified (interval wider than 15 B)")
        fig.savefig(os.path.join(out, "m1_plateau_vs_l50.png"), dpi=150)
        plt.close(fig)

# ============================================================ 2 mixed effects
def section_mixed(d, R, out):
    import bambi as bmb
    import arviz as az
    from patsy import dmatrix
    R("## 2. Mixed-effects logistic regression")
    R()
    s = d[(d.L <= 96) & d.day.notna()].copy()
    B = np.asarray(dmatrix("bs(L, df=4) - 1", s, return_type="dataframe"))
    for i in range(B.shape[1]):
        s["Ls%d" % i] = B[:, i]
    s["wide1"] = (s.alias2 == "WIDE1-1").astype(int)
    s["message"] = (s.dtype == "message").astype(int)
    s["burst"] = s.burst_score
    formula = ("relayed ~ " + " + ".join("Ls%d" % i for i in range(B.shape[1])) +
               " + wide1 + message + burst + (1|tx) + (1|content) + (1|day)")
    R("Timestamped trials of 96 B or less: %d trials, %d transmitters, %d contents, %d days. "
      "Fixed: length spline, WIDE1-1 hop, message type, same-transmitter burst count. "
      "Random intercepts, crossed: transmitter, frame content, day. NUTS, 2 chains x 600 "
      "draws after 600 tuning." % (len(s), s.tx.nunique(), s.content.nunique(), s.day.nunique()))
    R()
    model = bmb.Model(formula, s, family="bernoulli")
    idata = model.fit(draws=600, tune=600, chains=2, cores=2, random_seed=20261128,
                      progressbar=False, target_accept=0.9)
    # Save first: sampling takes minutes and a summary error must not cost it.
    try:
        idata.to_netcdf(os.path.join(out, "m2_posterior.nc"))
    except Exception as e:
        R("(posterior not saved: %s)" % type(e).__name__)
    post = idata["posterior"] if not hasattr(idata, "posterior") else idata.posterior

    def draws(name):
        """Posterior draws as (samples, ...) with chain and draw flattened."""
        da = post[name]
        v = np.asarray(da.values if hasattr(da, "values") else da)
        return v.reshape(-1, *v.shape[2:]), da

    def eti(v):
        """94% equal-tailed interval."""
        return np.percentile(v, 3, axis=0), np.percentile(v, 97, axis=0)

    try:
        rh = az.rhat(idata)
        rhat = max(float(np.nanmax(np.asarray(rh[v]))) for v in rh.data_vars) if hasattr(rh, "data_vars") \
            else float(np.nanmax(np.asarray(rh)))
        R("Largest R-hat over all parameters: %.3f (1.01 or below is converged)." % rhat)
    except Exception as e:
        R("R-hat not computed (%s)." % type(e).__name__)
    R()
    R("Intervals are 94% equal-tailed posterior intervals.")
    R()
    R("| Random effect | SD on the log-odds scale | 94% interval | Share of latent variance |")
    R("|---|---|---|---|")
    sig = {g: draws("1|%s_sigma" % g)[0] for g in ("tx", "content", "day")}
    tot = sum(v.mean() ** 2 for v in sig.values()) + math.pi ** 2 / 3
    for g, v in sig.items():
        lo, hi = eti(v)
        R("| %s | %.2f | %.2f to %.2f | %.0f%% |" % (g, v.mean(), lo, hi, 100 * v.mean() ** 2 / tot))
    R("| residual (logistic) | %.2f | | %.0f%% |" % (math.pi / math.sqrt(3), 100 * (math.pi ** 2 / 3) / tot))
    R()
    R("| Fixed effect | OR | 94% interval |")
    R("|---|---|---|")
    for t, lab in (("wide1", "WIDE1-1 hop vs any other"), ("message", "message vs any other type"),
                   ("burst", "per earlier frame from the same transmitter in 10 s")):
        v = draws(t)[0]
        lo, hi = eti(v)
        R("| %s | %.2f | %.2f to %.2f |" % (lab, math.exp(v.mean()), math.exp(lo), math.exp(hi)))
    R()
    v, da = draws("1|tx")
    dim = [d_ for d_ in da.dims if d_ not in ("chain", "draw")][0]
    names = [str(x) for x in da.coords[dim].values]
    mean = v.mean(0)
    lo, hi = eti(v)
    order = np.argsort(mean)
    R("Transmitter intercepts, shrunk toward the mean (log-odds, lowest and highest three):")
    R()
    R("| Transmitter | Intercept | 94% interval |")
    R("|---|---|---|")
    for i in list(order[:3]) + list(order[-3:]):
        R("| %s | %+.2f | %+.2f to %+.2f |" % (names[i], mean[i], lo[i], hi[i]))
    R()

# ============================================================ 3 Firth
def firth(X, y, maxit=60, tol=1e-7):
    """Firth-penalized logistic regression (Jeffreys prior). Returns beta, cov, pll."""
    b = np.zeros(X.shape[1])
    def pll_of(b):
        p = special.expit(X @ b)
        w = p * (1 - p)
        XtWX = X.T @ (X * w[:, None])
        sign, ld = np.linalg.slogdet(XtWX)
        ll = np.sum(y * np.log(np.clip(p, 1e-12, 1)) + (1 - y) * np.log(np.clip(1 - p, 1e-12, 1)))
        return ll + 0.5 * ld, p, w, XtWX
    cur, p, w, XtWX = pll_of(b)
    for _ in range(maxit):
        inv = np.linalg.pinv(XtWX)
        h = w * np.einsum("ij,jk,ik->i", X, inv, X)
        step = inv @ (X.T @ (y - p + h * (0.5 - p)))
        t = 1.0
        while True:
            new, p2, w2, X2 = pll_of(b + t * step)
            if new >= cur - 1e-9 or t < 1e-4:
                break
            t /= 2
        b = b + t * step
        done = abs(new - cur) < tol
        cur, p, w, XtWX = new, p2, w2, X2
        if done:
            break
    return b, np.linalg.pinv(XtWX), cur

def section_firth(d, R, out):
    from patsy import dmatrices
    R("## 3. Firth penalized logistic regression")
    R()
    R("Every trial at every length, separated levels kept. relay ~ length band x WIDE1-1 "
      "+ data type + transmitter. Firth's penalty keeps estimates finite where a cell has "
      "no relays. Intervals: %d cluster-bootstrap resamples of frame content, refitting "
      "the penalized model each time." % min(BOOT, 150))
    R()
    s = d.copy()
    s["wide1"] = (s.alias2 == "WIDE1-1").astype(int)
    f = ("relayed ~ C(band5, Treatment('<=82')) * wide1 + "
         "C(dtype_c, Treatment('position')) + C(tx)")
    y, X = dmatrices(f, s, return_type="dataframe")
    Xn, yn = X.to_numpy(), y.to_numpy().ravel()
    b, cov, pll = firth(Xn, yn)
    names = list(X.columns)
    want = [n for n in names if not n.startswith("C(tx)") and n != "Intercept"]
    codes, cc = np.unique(s.content_code.to_numpy(), return_inverse=True)
    boots = []
    for _ in range(min(BOOT, 150)):
        pick = RNG.integers(0, len(codes), len(codes))
        w = np.bincount(pick, minlength=len(codes))[cc]
        rows = np.repeat(np.arange(len(yn)), w)
        bb, _, _ = firth(Xn[rows], yn[rows], maxit=30)
        boots.append(bb)
    boots = np.array(boots)
    R("| Term | OR | 95% bootstrap CI | Trials in cell | Relayed in cell |")
    R("|---|---|---|---|---|")
    for n in want:
        i = names.index(n)
        col = Xn[:, i] != 0
        lab = (n.replace("C(band5, Treatment('<=82'))", "length ")
                .replace("C(dtype_c, Treatment('position'))", "type ")
                .replace("[T.", "").replace("]", "").replace(":wide1", " x WIDE1-1"))
        R("| %s | %.3g | %.3g to %.3g | %d | %d |"
          % (lab, math.exp(b[i]), math.exp(np.percentile(boots[:, i], 2.5)),
             math.exp(np.percentile(boots[:, i], 97.5)), col.sum(), int(yn[col].sum())))
    R()
    R("Reading the interaction rows: the WIDE1-1 row is its odds against other hops at "
      "82 B or less; each 'length x WIDE1-1' row is how much further WIDE1-1 falls in "
      "that band beyond what length does to everyone.")
    R()

# ============================================================ 4 conditional logit
def section_clogit(d, R, out):
    from statsmodels.discrete.conditional_models import ConditionalLogit
    R("## 4. Conditional logistic regression, matched on frame content")
    R()
    s = d[(d.L <= 96) & d.alias2.isin(["WIDE1-1", "WIDE2-1"])].copy()
    s["wide1"] = (s.alias2 == "WIDE1-1").astype(int)
    s["Lc"] = s.L - 82
    s["long"] = (s.L >= 83).astype(int)
    s["wide1_long"] = s.wide1 * s.long
    g = s.groupby("content")
    inf = g.relayed.transform(lambda v: 0 < v.mean() < 1) & g.wide1.transform(lambda v: 0 < v.mean() < 1)
    m = s[inf]
    R("Strata are identical frames (same source and information field). A stratum informs "
      "the hop effect only if it contains both a WIDE1-1 and a WIDE2-1 copy and both "
      "outcomes: %d strata, %d trials. Everything fixed within a frame, its content, type, "
      "bit pattern and source, cancels; what is left is the path, and the 7-byte length "
      "difference each inserted callsign makes." % (m.content.nunique(), len(m)))
    R()
    if m.content.nunique() < 5:
        R("Too few informative strata to fit.")
        R()
        return
    for lab, cols in (("hop only", ["wide1", "Lc"]),
                      ("hop, with a separate hop effect at 83 B or more", ["wide1", "wide1_long", "Lc"])):
        cols = [c for c in cols if m[c].nunique() > 1]
        r = ConditionalLogit(m.relayed, m[cols], groups=m.content).fit(disp=False)
        R("**%s**" % lab)
        R()
        R("| Term | OR | 95% CI | p |")
        R("|---|---|---|---|")
        ci = r.conf_int()
        for c in cols:
            if (abs(r.params[c]) > 15 or not np.isfinite(ci.loc[c]).all()
                    or ci.loc[c].abs().max() > 30):
                R("| %s | separated, see counts below | | |" % c)
                continue
            R("| %s | %.2f | %.2f to %.2f | %.2g |" % (c, math.exp(r.params[c]), math.exp(ci.loc[c, 0]),
                                                      math.exp(ci.loc[c, 1]), r.pvalues[c]))
        R()
    R("Inside the informative strata, by hop and length:")
    R()
    R("| Hop | <= 82 B | 83 to 96 B |")
    R("|---|---|---|")
    for h in ("WIDE1-1", "WIDE2-1"):
        cells = []
        for lo, hi in ((0, 82), (83, 96)):
            t = m[(m.alias2 == h) & (m.L >= lo) & (m.L <= hi)]
            cells.append("%d of %d" % (t.relayed.sum(), len(t)))
        R("| %s | %s |" % (h, " | ".join(cells)))
    R()
    R("Strata by length of the frame's shortest copy:")
    R()
    t = m.groupby("content").agg(Lmin=("L", "min"))
    R("| Shortest copy | Strata |")
    R("|---|---|")
    for lab, (lo, hi) in (("<= 82 B", (0, 82)), ("83 to 96 B", (83, 96))):
        R("| %s | %d |" % (lab, int(((t.Lmin >= lo) & (t.Lmin <= hi)).sum())))
    R()

# ============================================================ 5 trend tests
def section_trend(d, R, out):
    import statsmodels.api as sm
    import statsmodels.formula.api as smf
    R("## 5. Trend tests for ordered variables")
    R()
    R("Each ordered variable two ways, inside relay ~ spline(length) + transmitter, "
      "standard errors clustered on frame content, trials of 96 B or less: a single "
      "linear trend term (1 df), and the departure from that trend (the categorical terms "
      "beyond it). A significant trend with no departure means one straight step per level "
      "describes it. Cochran-Armitage is shown unadjusted for reference; it assumes "
      "independent trials, which these are not.")
    R()
    s = d[d.L <= 96].copy()
    var = s.groupby("tx").relayed.agg(["min", "max"])
    s = s[s.tx.isin(var[var["min"] != var["max"]].index)]
    rows = [("tx_burst_10s", "burst_score", "0, 1, 2, 3+ earlier frames in 10 s"),
            ("tx_gap", "tx_gap_score", "1-2, 3-5, 6-30, >30 s since the last"),
            ("hops_before", "hops_score", "0, 1, 2, 3+"),
            ("busy_1s", "busy_score", "0, 1, 2+ other frames within 1 s"),
            ("load_10s", "load_score", "0, 1, 2, 3-4, 5+ frames in 10 s"),
            ("slicers", "slicer_score", "1-3, 4-5, 6-7, 8-9 slicers decoding")]
    R("| Variable | Levels | Per-level OR (trend) | 95% CI | Trend p | Departure p | Cochran-Armitage p |")
    R("|---|---|---|---|---|---|---|")
    for name, sc, levels in rows:
        t = s[s[sc].notna()].copy()
        t["score"] = t[sc].astype(float)
        t["lvl"] = t[sc].astype(int).astype(str)
        groups = pd.factorize(t.content)[0]
        r1 = smf.glm("relayed ~ bs(L, df=4) + C(tx) + score", t, family=sm.families.Binomial()).fit(
            cov_type="cluster", cov_kwds={"groups": groups})
        # Orthogonal polynomial contrasts: .L is the linear trend, .Q, .C and
        # higher are the departure from it. (score + C(lvl) is rank-deficient.)
        t["lvl"] = pd.Categorical(t[sc].astype(int), ordered=True)
        r2 = smf.glm("relayed ~ bs(L, df=4) + C(tx) + C(lvl, Poly)", t, family=sm.families.Binomial()).fit(
            cov_type="cluster", cov_kwds={"groups": groups})
        dev = [n for n in r2.params.index if n.startswith("C(lvl, Poly)") and not n.endswith(".Linear")]
        R_ = np.zeros((len(dev), len(r2.params)))
        for i, n in enumerate(dev):
            R_[i, list(r2.params.index).index(n)] = 1
        try:
            pdev = float(r2.wald_test(R_, scalar=True).pvalue) if dev else float("nan")
        except Exception:
            pdev = float("nan")
        ct = t.groupby("score").relayed.agg(["sum", "count"])
        x, k, n = ct.index.to_numpy(float), ct["sum"].to_numpy(float), ct["count"].to_numpy(float)
        pbar = k.sum() / n.sum()
        T = np.sum(x * (k - n * pbar))
        V = pbar * (1 - pbar) * (np.sum(n * x ** 2) - np.sum(n * x) ** 2 / n.sum())
        pca = 2 * stats.norm.sf(abs(T) / math.sqrt(V)) if V > 0 else float("nan")
        ci = r1.conf_int().loc["score"]
        R("| %s | %s | %.2f | %.2f to %.2f | %.2g | %s | %.2g |"
          % (name, levels, math.exp(r1.params["score"]), math.exp(ci[0]), math.exp(ci[1]),
             r1.pvalues["score"], "%.2g" % pdev if pdev == pdev else "-", pca))
    R()

# ============================================================ 6 GAM
def section_gam(d, R, out):
    import statsmodels.api as sm
    from statsmodels.gam.api import GLMGam, BSplines
    R("## 6. Generalized additive model")
    R()
    s = d[(d.L <= 96) & d.day.notna()].dropna(subset=["audio", "load_10s", "t_days"]).copy()
    var = s.groupby("tx").relayed.agg(["min", "max"])
    s = s[s.tx.isin(var[var["min"] != var["max"]].index)].reset_index(drop=True)
    s["a2"] = s.alias2.where(s.alias2 != "other", "WIDE2-1")   # few 'other': fold in
    sm_cols = ["audio", "load_10s", "t_days"]
    smoother = BSplines(s[sm_cols], df=[6, 6, 10], degree=[3, 3, 3])   # not "bs": the formula uses bs()
    form = ("relayed ~ C(tx) + C(dtype_c, Treatment('position')) + burst_score + busy_score"
            " + bs(L, df=5):C(a2)")
    gam = GLMGam.from_formula(form, data=s, smoother=smoother, family=sm.families.Binomial())
    try:
        alpha, _ = gam.select_penweight(criterion="aic")
        how = "chosen by AIC"
    except Exception as e:
        alpha = np.array([1.0, 1.0, 1.0])
        how = "fixed at 1 because AIC selection failed (%s)" % type(e).__name__
    gam = GLMGam.from_formula(form, data=s, smoother=smoother, alpha=alpha, family=sm.families.Binomial())
    r = gam.fit()
    R("Timestamped trials of 96 B or less, %d trials. Penalized cubic B-spline smooths for "
      "audio level, 10-second channel load and time since the archive's first timestamp; "
      "a separate length curve for each hop alias; transmitter, data type, burst and "
      "1-second busy count as parametric terms. Penalty weights %s: %s. "
      "Standard errors are model-based, not clustered, so read this section for shapes."
      % (len(s), how, ", ".join("%s %.3g" % (c, a) for c, a in zip(sm_cols, alpha))))
    R()
    R("| Smooth | Effective df | Wald p (model-based) |")
    R("|---|---|---|")
    edf = r.edf
    names = list(r.params.index)
    for j, c in enumerate(sm_cols):
        idx = [i for i, n in enumerate(names) if n.startswith(c + "_s")]
        e = float(np.sum(edf[idx])) if len(edf) == len(names) else float("nan")
        Rm = np.zeros((len(idx), len(names)))
        for k, i in enumerate(idx):
            Rm[k, i] = 1
        try:
            p = float(r.wald_test(Rm, scalar=True).pvalue)
        except Exception:
            p = float("nan")
        R("| %s | %.1f | %.2g |" % (c, e, p))
    R()

    plt = plt_setup()
    fig, axes = plt.subplots(1, 4, figsize=(13, 3.6), facecolor=SURF)
    for j, c in enumerate(sm_cols):
        ax = axes[j]
        style(ax)
        try:
            r.plot_partial(j, cpr=False, ax=ax)
            for ln in ax.get_lines():
                ln.set_color(S1)
        except Exception:
            ax.text(0.5, 0.5, "plot failed", transform=ax.transAxes)
        ax.set_title(c, color=INK2, fontsize=10, loc="left")
        ax.set_xlabel("")
    ax = axes[3]
    style(ax)
    grid = np.arange(40, 97)
    base = s.iloc[[0]].copy()
    ref_tx = s.tx.value_counts().index[0]
    for a2, col in (("WIDE1-1", S2), ("WIDE2-1", S1)):
        rows = pd.concat([base] * len(grid), ignore_index=True)
        rows["L"], rows["a2"], rows["tx"] = grid, a2, ref_tx
        rows["dtype_c"], rows["burst_score"], rows["busy_score"] = "position", 0, 0
        for c in sm_cols:
            rows[c] = s[c].median()
        try:
            p = r.predict(rows, exog_smooth=rows[sm_cols])
            ax.plot(grid, 100 * np.asarray(p), color=col, linewidth=2, label=a2)
        except Exception as e:
            ax.text(0.1, 0.5, "predict failed: %s" % type(e).__name__, transform=ax.transAxes, fontsize=8)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK2)
    ax.set_title("length, by hop (%s, position)" % ref_tx, color=INK2, fontsize=10, loc="left")
    ax.set_ylabel("Relayed (%)", color=INK2)
    header(fig, "GAM partial effects on the log-odds of a relay, and the length curve by hop",
           "timestamped trials of 96 B or less; partial effects centered; right panel holds other terms at reference",
           top=0.82)
    fig.savefig(os.path.join(out, "m6_gam.png"), dpi=150)
    plt.close(fig)

# ============================================================ 7 boosting
FEATS_NUM = ["L", "info_len", "path_entries", "hops_before", "stuffed", "trans_density",
             "min_trans_64", "audio", "twist_db", "slicers", "busy_1s", "load_10s",
             "tx_burst_10s", "w3ya_already", "w3ya_tx_same", "w3ya_tx_other", "t_days", "tx_km"]
FEATS_CAT = ["tx", "dtype", "hop_alias", "src_device", "tx_gap", "hour_block"]

def section_boost(d, R, out):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.model_selection import GroupKFold
    from sklearn.metrics import roc_auc_score, log_loss
    R("## 7. Gradient boosting, exploratory")
    R()
    s = d.copy()
    X = s[FEATS_NUM].astype(float).copy()
    for c in FEATS_CAT:
        X[c] = pd.Categorical(s[c].fillna("missing")).codes
    y = s.relayed.to_numpy()
    groups = s.content_code.to_numpy()
    catmask = [c in FEATS_CAT for c in X.columns]
    def model():
        return HistGradientBoostingClassifier(max_iter=400, learning_rate=0.05, max_leaf_nodes=31,
                                              min_samples_leaf=40, l2_regularization=1.0,
                                              categorical_features=catmask, random_state=0)
    def cv(cols):
        oof = np.zeros(len(y))
        for tr, te in GroupKFold(n_splits=5).split(X, y, groups):
            m = HistGradientBoostingClassifier(max_iter=400, learning_rate=0.05, max_leaf_nodes=31,
                                               min_samples_leaf=40, l2_regularization=1.0,
                                               categorical_features=[c in FEATS_CAT for c in cols],
                                               random_state=0)
            m.fit(X.iloc[tr][cols], y[tr])
            oof[te] = m.predict_proba(X.iloc[te][cols])[:, 1]
        return roc_auc_score(y, oof), log_loss(y, np.clip(oof, 1e-6, 1 - 1e-6))
    R("Every trial, all lengths, %d features. Five-fold cross-validation with frame "
      "content kept inside one fold, so a repeated beacon cannot be learned in training "
      "and recognized in testing. Missing values (the untimestamped half) are handled by "
      "the trees natively." % X.shape[1])
    R()
    R("| Features | Out-of-fold AUC | Out-of-fold log loss |")
    R("|---|---|---|")
    for lab, cols in (("length only", ["L"]), ("length + transmitter", ["L", "tx"]),
                      ("all", list(X.columns))):
        auc, ll = cv(cols)
        R("| %s | %.3f | %.4f |" % (lab, auc, ll))
    R()

    full = model().fit(X, y)
    # Permutation importance on every held-out fold, averaged. SHAP's
    # TreeExplainer was tried and dropped: on this model it ranked
    # min_trans_64 first by a factor of five while permuting that feature
    # changed nothing, which points at its handling of the booster's native
    # categorical splits rather than at the data.
    imp = {c: [] for c in X.columns}
    for tr, te in GroupKFold(n_splits=5).split(X, y, groups):
        m = model().fit(X.iloc[tr], y[tr])
        base = log_loss(y[te], np.clip(m.predict_proba(X.iloc[te])[:, 1], 1e-6, 1 - 1e-6))
        for c in X.columns:
            Xp = X.iloc[te].copy()
            Xp[c] = RNG.permutation(Xp[c].to_numpy())
            imp[c].append(log_loss(y[te], np.clip(m.predict_proba(Xp)[:, 1], 1e-6, 1 - 1e-6)) - base)
    R("Permutation importance: the rise in out-of-fold log loss when one feature is "
      "shuffled, averaged over the five folds. Features that carry the same information "
      "share it, so a low number for one of a correlated pair does not mean it is "
      "irrelevant. SHAP values were computed and discarded: they contradicted the "
      "permutation importance outright (top-ranked feature with zero permutation effect), "
      "most likely from the explainer's handling of native categorical splits.")
    R()
    R("| Feature | Increase in log loss, mean | Range over folds |")
    R("|---|---|---|")
    for c, v in sorted(imp.items(), key=lambda kv: -np.mean(kv[1])):
        R("| %s | %.4f | %.4f to %.4f |" % (c, np.mean(v), min(v), max(v)))
    R()

    # partial dependence of length, by hop alias
    plt = plt_setup()
    fig, ax = plt.subplots(figsize=(8, 4.4), facecolor=SURF)
    style(ax)
    grid = np.arange(40, 131)
    for alias, col in (("WIDE1-1", S2), ("WIDE2-1", S1)):
        sub = X[s.hop_alias.to_numpy() == alias]
        if len(sub) > 2000:
            sub = sub.sample(2000, random_state=0)
        pd_ = []
        for L in grid:
            t = sub.copy()
            t["L"] = L
            pd_.append(full.predict_proba(t)[:, 1].mean())
        ax.plot(grid, 100 * np.array(pd_), color=col, linewidth=2, label="frames on %s" % alias)
    ax.legend(frameon=False, fontsize=9, labelcolor=INK2)
    ax.set_xlabel("On-air length set to (bytes)", color=INK2)
    ax.set_ylabel("Mean predicted relay probability (%)", color=INK2)
    header(fig, "Gradient boosting: what length does to each hop's frames",
           "partial dependence, averaged over up to 2,000 real frames per hop with only length changed")
    fig.savefig(os.path.join(out, "m7_boost_pd.png"), dpi=150)
    plt.close(fig)

# ------------------------------------------------------------------ main
SECTIONS = {1: section_dose, 2: section_mixed, 3: section_firth, 4: section_clogit,
            5: section_trend, 6: section_gam, 7: section_boost}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("trials")
    ap.add_argument("--out", default="w3ya_models")
    ap.add_argument("--only", default="1,2,3,4,5,6,7")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    d = load(a.trials)
    for n in [int(x) for x in a.only.split(",")]:
        R = Report(os.path.join(a.out, "m%d.md" % n))
        R("<!-- %d trials, %d contents, %d transmitters -->" % (len(d), d.content.nunique(), d.tx.nunique()))
        try:
            SECTIONS[n](d, R, a.out)
        except Exception as e:
            import traceback
            R("Section %d failed: %s" % (n, traceback.format_exc()))
        R.save()

if __name__ == "__main__":
    main()
