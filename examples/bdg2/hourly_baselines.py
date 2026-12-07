"""BDG2 hourly baselines -- CAMBER's TOWT against the LBNL RMV2.0 TOWT on real meters (0.113).

Fits each hourly baseline of :func:`camber.mandv.caltrack.towt_savings_hourly` (``model="towt"``
and ``model="towt_rmv2"``) on a meter's 2016 hours and projects it onto 2017, on a seeded sample
of the Building Data Genome 2 cleaned electricity and chilled-water meters (CC-BY-SA 4.0). Nothing
was done to these buildings, so every 2017 difference is model error. Per meter and model:

* the 2017 prediction error, hourly CV(RMSE) and NMBE (actual minus predicted, over actual);
* the 2016 in-sample CV(RMSE) and whether it meets the G14 hourly gate;
* whether the 90% savings band covers zero (the placebo coverage of ``savings_benchmark.py``).

A meter qualifies with at least 7,900 hourly readings in each year (about 90%), a reading that
varies, and a site temperature. Hours whose hour of the week the baseline never saw are predicted
with ``unseen="fallback"`` for both models. Not gated: it reports, it does not fail.

    python examples/bdg2/hourly_baselines.py [--sample 300] [--jobs 8] [--json PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import warnings

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "_data", "bdg2")
SEED = 20261201
MIN_HOURS = 7900  # readings per year, about 90% of 8,760
MODELS = ("towt", "towt_rmv2")
DEFAULT_SAMPLE = 300  # electricity meters; chilled water takes half as many


def score_meter(job) -> dict:
    """Both models on one meter: ``job = (name, energy, temperature)``, hourly Series."""
    from camber.mandv.caltrack import towt_savings_hourly

    name, e, t = job
    out: dict = {"meter": name}
    base_e, base_t, rep_e, rep_t = e.loc["2016"], t.loc["2016"], e.loc["2017"], t.loc["2017"]
    idx = rep_e.dropna().index.intersection(rep_t.dropna().index)
    for m in MODELS:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                r = towt_savings_hourly(base_e, base_t, rep_e, rep_t, model=m, unseen="fallback")
            p = r.model.predict(idx, rep_t.loc[idx].to_numpy(), unseen="fallback")
        except (ValueError, np.linalg.LinAlgError) as ex:
            out[m] = {"error": f"{type(ex).__name__}: {ex}"[:120]}
            continue
        y = rep_e.loc[idx].to_numpy()
        ok = np.isfinite(p) & np.isfinite(y)
        y, p = y[ok], p[ok]
        s = r.savings
        covered = (
            None
            if s.avoided_energy is None or not np.isfinite(s.abs_uncertainty)
            else bool(abs(s.avoided_energy) <= s.abs_uncertainty)
        )
        out[m] = {
            "cv_2017": float(np.sqrt(np.mean((y - p) ** 2)) / y.mean()),
            "nmbe_2017": float((y - p).sum() / (len(y) * y.mean())),
            "cv_2016": float(r.baseline_cv_rmse),
            "accepted": bool(r.baseline_accepted),
            "band_covers_zero": covered,
        }
    return out


def jobs_for(meter: str, n: int, meta, weather) -> list:
    from camber.mandv.weather import c_to_f

    df = pd.read_csv(
        os.path.join(DATA, "cleaned", f"{meter}_cleaned.csv"), parse_dates=["timestamp"]
    ).set_index("timestamp")
    cols = [c for c in df.columns if c in meta.index]
    out = []
    for c in np.random.default_rng(SEED).permutation(cols):
        e = df[c]
        y16, y17 = e.loc["2016"], e.loc["2017"]
        if y16.count() < MIN_HOURS or y17.count() < MIN_HOURS:
            continue
        if not (y16.std() > 0 and y17.std() > 0 and y16.sum() > 0):
            continue
        site = meta.loc[c, "site_id"]
        t = weather[weather.site_id == site].set_index("timestamp")["airTemperature"]
        t = c_to_f(t[~t.index.duplicated()]).reindex(e.index)
        out.append((f"{meter}:{c}", e, t))
        if len(out) >= n:
            break
    return out


def summary(rows: list) -> dict:
    """Medians and shares per model, over the meters both models scored."""
    both = [r for r in rows if all("error" not in r[m] for m in MODELS)]
    out: dict = {"n_meters": len(rows), "n_scored": len(both)}
    for m in MODELS:
        v = [r[m] for r in both]
        cov = [x["band_covers_zero"] for x in v if x["band_covers_zero"] is not None]
        out[m] = {
            "cv_2017_median": float(np.median([x["cv_2017"] for x in v])),
            "abs_nmbe_2017_median": float(np.median([abs(x["nmbe_2017"]) for x in v])),
            "cv_2016_median": float(np.median([x["cv_2016"] for x in v])),
            "g14_accepted": float(np.mean([x["accepted"] for x in v])),
            "band_covers_zero": float(np.mean(cov)) if cov else None,
            "n_errors": sum("error" in r[m] for r in rows),
        }
    d_cv = [r["towt_rmv2"]["cv_2017"] - r["towt"]["cv_2017"] for r in both]
    d_nm = [abs(r["towt_rmv2"]["nmbe_2017"]) - abs(r["towt"]["nmbe_2017"]) for r in both]
    out["rmv2_better_cv"] = float(np.mean(np.array(d_cv) < 0))
    out["rmv2_better_abs_nmbe"] = float(np.mean(np.array(d_nm) < 0))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="BDG2: CAMBER TOWT vs LBNL RMV2.0 TOWT, 2016 -> 2017")
    ap.add_argument("--sample", type=int, default=DEFAULT_SAMPLE)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--json", metavar="PATH", help="write every meter's numbers and the summary")
    a = ap.parse_args(argv)
    meta = pd.read_csv(os.path.join(DATA, "metadata.csv")).set_index("building_id")
    weather = pd.read_csv(os.path.join(DATA, "weather.csv"), parse_dates=["timestamp"])
    result = {}
    for meter, n in (("electricity", a.sample), ("chilledwater", a.sample // 2)):
        work = jobs_for(meter, n, meta, weather)
        if a.jobs > 1:
            from concurrent.futures import ProcessPoolExecutor

            with ProcessPoolExecutor(max_workers=a.jobs) as ex:
                rows = list(ex.map(score_meter, work, chunksize=4))
        else:
            rows = [score_meter(j) for j in work]
        result[meter] = {"summary": summary(rows), "meters": rows}
    result["all"] = {
        "summary": summary(result["electricity"]["meters"] + result["chilledwater"]["meters"])
    }
    for k in ("electricity", "chilledwater", "all"):
        s = result[k]["summary"]
        print(f"{k}: {s['n_scored']} of {s['n_meters']} meters")
        for m in MODELS:
            x = s[m]
            cov = "n/a" if x["band_covers_zero"] is None else f"{x['band_covers_zero']:.1%}"
            print(
                f"  {m:<10} 2017 CV {x['cv_2017_median']:.1%}"
                f"  |NMBE| {x['abs_nmbe_2017_median']:.1%}"
                f"  2016 CV {x['cv_2016_median']:.1%}  G14 accepted {x['g14_accepted']:.0%}"
                f"  band covers 0 {cov}"
            )
        print(
            f"  RMV2.0 better on CV for {s['rmv2_better_cv']:.0%} of meters, "
            f"on |NMBE| for {s['rmv2_better_abs_nmbe']:.0%}"
        )
    if a.json:
        with open(a.json, "w") as f:
            json.dump(result, f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
