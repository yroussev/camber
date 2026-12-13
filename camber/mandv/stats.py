"""Fit statistics, model acceptance, and savings uncertainty (ASHRAE Guideline 14).

Goodness-of-fit metrics for a change-point model, the ASHRAE G14 / IPMVP model-
acceptance thresholds, and avoided-energy savings with fractional savings
uncertainty (FSU). numpy-only.

**Two uncertainty kernels, and the boundary is physical, not modular.** What matters is whether the
savings difference contains *measured* reporting energy:

* ``measured - projected`` (Option C avoided energy, Option B isolation) carries the reporting
  period's own residual noise, which averages down over ``m`` reporting points. This is the ASHRAE
  G14 Annex-B / Reddy & Claridge (2000) form, :func:`_fsu_measured`.
* ``projected - projected`` (normalized annual consumption, Option D) contains **no measured
  energy at all** -- only parameter error, which is common to every projected period and therefore
  does *not* average down. Its uncertainty is independent of how many periods you project onto, so
  applying the measured kernel there would be badly wrong at long horizons. This is
  :func:`_rel_unc_projected`.

The two have **different provenance**, deliberately. The measured kernel is the published G14
expression, constant and all. The projected kernel is plain OLS average leverage
(``CV * sqrt(p/n)``) -- textbook regression theory, cited as such, rather than carrying G14's
empirical ``1.26`` across to a formula it was never derived for.

Serial correlation inflates both identically, via the effective sample size
``n' = n(1-rho)/(1+rho)`` (:func:`_n_effective`) that G14 Annex-B recommends, with ``rho`` the lag-1
autocorrelation of the model residuals (:func:`lag1_autocorrelation`).

References: ASHRAE Guideline 14-2014 Annex B and Reddy & Claridge (2000), as reproduced in the
public BPA/LBNL/NYSERDA M&V guides (the ASHRAE text itself is paywalled and was not consulted);
IPMVP. Metrics: R2, RMSE, CV(RMSE), NMBE / net determination bias, F-stat, and FSU.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

from .coverage import (
    ExtrapolationPolicy,
    _fsu_factor,
    _with_used,
    assess_coverage,
)


@dataclass
class FitStats:
    """Goodness-of-fit metrics plus the G14 model-acceptance verdict."""

    n: int
    p: int  # number of model parameters
    r2: float
    rmse: float
    cv_rmse: float  # CV(RMSE) as a fraction (0.20 = 20%)
    nmbe: float  # normalized mean bias error (net determination bias), fraction
    f_stat: float
    accept: bool  # meets G14 thresholds
    notes: str
    # Lag-1 autocorrelation of the residuals; None when it could not be estimated (too few adjacent
    # pairs, or no time_index was supplied). Feeds the FSU effective-sample-size correction.
    rho_lag1: float | None = None
    # p-value of the overall F-test F(p-1, n-p) (None when p = 1 or it cannot be computed), and
    # the adjusted R^2 1 - (1-R^2)(n-1)/(n-p)
    f_pvalue: float | None = None
    adj_r2: float | None = None

    def as_dict(self):
        """Return as a plain dict."""
        return asdict(self)


# CV(RMSE) acceptance thresholds by modeling interval. Finer resolution carries more
# non-temperature scatter, so the threshold is looser. ASHRAE Guideline 14-2014 gives the monthly
# (15%) and hourly (30%) values; the **daily 30% tier is CAMBER's interpolation**, not a G14
# value, so a daily verdict means "meets CAMBER's daily tier".
_CV_RMSE_MAX = {"monthly": 0.15, "daily": 0.30, "hourly": 0.30}


def cv_rmse_max_for(interval: str) -> float:
    """CV(RMSE) acceptance threshold for a modeling interval (G14 monthly / hourly).

    ``interval`` in {"monthly","daily","hourly"}; unknown -> 0.20 (a middle value). The monthly
    (15%) and hourly (30%) values are ASHRAE Guideline 14's; the daily 30% is CAMBER's
    interpolation, not a G14 value.
    Judging an hourly model by the monthly gate is incorrect -- use this.
    """
    return _CV_RMSE_MAX.get(interval, 0.20)


def _time_array(index) -> np.ndarray:
    """``index`` as an array; a tz-aware ``DatetimeIndex`` (an hourly frame on the site's clock,
    0.105) as its UTC instants, which numpy holds without a zone. Anything else is unchanged."""
    if getattr(index, "tz", None) is not None and hasattr(index, "asi8"):
        return np.asarray(index.asi8).view("datetime64[ns]")
    return np.asarray(index)


def _fmt(x, spec: str) -> str:
    """``x`` formatted with ``spec``, or ``"undefined"`` when it is missing or not finite (a
    constant meter has no R2): a summary never says "nan" (0.111, #304)."""
    try:
        if x is not None and np.isfinite(float(x)):
            return format(float(x), spec)
    except (TypeError, ValueError):
        pass
    return "undefined"


def _unmet(label: str, x, spec: str, op: str, limit: str) -> str:
    """One unmet acceptance criterion: ``R2 0.19 < 0.75``, or ``R2 undefined (must be at least
    0.75)`` when there is no value to compare."""
    shown = _fmt(x, spec)
    if shown == "undefined":
        need = "at least" if op == "<" else "at most"
        return f"{label} undefined (must be {need} {limit})"
    return f"{label} {shown} {op} {limit}"


def fit_stats(
    y,
    yhat,
    p: int,
    cv_rmse_max: float = 0.20,
    r2_min: float = 0.75,
    nmbe_max: float = 0.005,
    *,
    time_index=None,
    weights=None,
) -> FitStats:
    """Goodness-of-fit + G14 acceptance for observed ``y`` vs predicted ``yhat``.

    Default thresholds are the common ASHRAE G14 / IPMVP guidance for monthly/
    energy models: CV(RMSE) <= 20%, R^2 >= 0.75, |NMBE| <= 0.5%. Hourly models use
    a looser CV(RMSE) (see ``cv_rmse_max_for``).

    Pass ``time_index`` (aligned to ``y``) to also estimate the residuals' lag-1 autocorrelation
    into ``rho_lag1``, which the savings-uncertainty kernels need. It is required rather than
    optional-in-spirit: this function drops non-finite rows, which compresses the array and would
    otherwise make non-adjacent residuals look neighbouring. Without it ``rho_lag1`` stays ``None``
    and any band computed from this fit is reported as unadjusted.

    ``weights`` (aligned to ``y``; provisional, 0.92) gives the statistics of a weighted fit --
    for bills, their day counts (:mod:`camber.mandv.billing`). With the weights normalised to
    mean 1: SSE and SST are weighted, the mean is the weighted mean (total energy over total days
    for bills), NMBE is the weighted residual sum -- the bias of the bill totals -- and ``rho`` is
    estimated on the standardised residuals ``sqrt(w) * r``. ``n`` stays the number of rows
    (bills). Equal weights are neutral: the unweighted statistics, byte for byte.
    """
    from .models import fit_weights

    y = np.asarray(y, dtype=float)
    yhat = np.asarray(yhat, dtype=float)
    m = np.isfinite(y) & np.isfinite(yhat)
    idx = None if time_index is None else _time_array(time_index)[m]
    w, _scale = fit_weights(weights, m)
    y, yhat = y[m], yhat[m]
    n = len(y)
    if n <= p:
        raise ValueError("need n > p for statistics")
    resid = y - yhat
    if w is None:
        sse = float(resid @ resid)
        ybar = float(y.mean())
        sst = float(((y - ybar) ** 2).sum())
        rsum = resid.sum()
        resid_std = resid
    else:
        sse = float((w * resid) @ resid)
        ybar = float((w * y).sum() / w.sum())
        sst = float((w * (y - ybar) ** 2).sum())
        rsum = (w * resid).sum()
        resid_std = np.sqrt(w) * resid
    r2 = 1.0 - sse / sst if sst > 0 else float("nan")
    # RMSE with the regression dof correction (n - p), per G14
    rmse = float(np.sqrt(sse / (n - p)))
    cv_rmse = rmse / ybar if ybar != 0 else float("nan")
    nmbe = float(rsum / ((n - p) * ybar)) if ybar != 0 else float("nan")
    # overall F: (explained/p-1) / (residual/(n-p))
    ssr = sst - sse
    f_stat = (ssr / (p - 1)) / (sse / (n - p)) if (p > 1 and sse > 0) else float("nan")

    ok = (
        np.isfinite(cv_rmse)
        and cv_rmse <= cv_rmse_max
        and np.isfinite(r2)
        and r2 >= r2_min
        and np.isfinite(nmbe)
        and abs(nmbe) <= nmbe_max
    )
    notes = []
    # each figure from the rounded value the result carries, so a summary that also states it
    # gives the same digits (0.195 read "R2 0.20" there and "R2 0.19 < 0.75" here, #314); an
    # undefined one says what it had to meet instead of comparing a word to a number
    if not (np.isfinite(cv_rmse) and cv_rmse <= cv_rmse_max):
        notes.append(_unmet("CV(RMSE)", round(cv_rmse, 4), ".1%", ">", f"{cv_rmse_max:.0%}"))
    if not (np.isfinite(r2) and r2 >= r2_min):
        notes.append(_unmet("R2", round(r2, 4), ".2f", "<", f"{r2_min}"))
    if not (np.isfinite(nmbe) and abs(nmbe) <= nmbe_max):
        notes.append(_unmet("|NMBE|", abs(round(nmbe, 5)), ".2%", ">", f"{nmbe_max:.1%}"))
    f_p = _f_sf(f_stat, p - 1, n - p) if (p > 1 and np.isfinite(f_stat)) else float("nan")
    adj = 1.0 - (1.0 - r2) * (n - 1) / (n - p) if np.isfinite(r2) else float("nan")
    return FitStats(
        n=n,
        p=p,
        r2=round(r2, 4),
        rmse=round(rmse, 4),
        cv_rmse=round(cv_rmse, 4),
        nmbe=round(nmbe, 5),
        f_stat=round(f_stat, 2) if np.isfinite(f_stat) else float("nan"),
        accept=bool(ok),
        notes="; ".join(notes) or "meets G14 thresholds",
        rho_lag1=(None if idx is None else lag1_autocorrelation(resid_std, index=idx)),
        f_pvalue=float(f"{f_p:.4g}") if np.isfinite(f_p) else None,
        adj_r2=round(adj, 4) if np.isfinite(adj) else None,
    )


@dataclass
class SavingsResult:
    """Avoided energy with G14 Annex-B fractional savings uncertainty.

    ``coverage`` grades how well the baseline covers the reporting drivers
    (:mod:`camber.mandv.coverage`). When it is ``severe`` and the policy declines, ``declined`` is
    true, ``declined_reason`` says why, and the savings fields are ``None`` -- only
    ``reporting_actual`` (a measurement, not a projection) stays. ``fsu_extrapolation_factor`` is
    the parameter-variance factor ``k`` the band was widened by for a moderate extrapolation.
    """

    avoided_energy: float | None  # baseline-projected minus actual, summed; None when declined
    baseline_projected: float | None
    reporting_actual: float
    savings_pct: float | None  # of projected baseline
    fractional_uncertainty: float | None  # ASHRAE G14 Annex-B, fraction of savings (at conf)
    confidence: float
    abs_uncertainty: float | None  # +/- energy at the confidence level
    # None = autocorrelation could not be estimated (never 0.0, which would assert independence)
    rho: float | None = None
    fsu_autocorrelation_adjusted: bool = False
    n_effective: float | None = None  # effective independent baseline points after the rho
    coverage: dict | None = None  # camber.mandv.coverage.Coverage.as_dict()
    declined: bool = False
    declined_reason: str | None = None
    caveats: list = field(default_factory=list)
    fsu_extrapolation_factor: float | None = None
    kernel: str = "g14"  # the uncertainty kernel that produced the band ("g14" | "exact")
    # 0.114: the degrees of freedom of the band's t, so a caller that recovers the variance from
    # the band (camber.mandv.adjustments) divides by the same t; None when t was the normal one
    df: int | None = None

    def as_dict(self):
        """Return as a plain dict."""
        return asdict(self)


# Two-sided Student-t critical values by degrees of freedom, for the confidence levels the M&V
# layer supports. The large-sample (normal) limit is the `None` row. A monthly model has df as low
# as 7, where the normal approximation understates t by ~15% -- in the *dishonest* direction -- so
# the table is df-aware rather than a single large-sample constant.
_T_BY_DF: dict = {
    0.80: {5: 1.476, 10: 1.372, 20: 1.325, 30: 1.310, 60: 1.296, 120: 1.289, None: 1.282},
    0.90: {5: 2.015, 10: 1.812, 20: 1.725, 30: 1.697, 60: 1.671, 120: 1.658, None: 1.645},
    0.95: {5: 2.571, 10: 2.228, 20: 2.086, 30: 2.042, 60: 2.000, 120: 1.980, None: 1.960},
}


def _t_value(confidence: float, df: int | None = None) -> float:
    """Two-sided t critical value at ``confidence``, for ``df`` degrees of freedom.

    The table above is a fast path for 80/90/95% at the ``df`` it lists (and keeps those values
    exactly as they were). Any other ``df``, and any other ``confidence`` in (0, 1) -- 68% for the
    G14 reporting criterion, 99% -- is the exact Student-t quantile, solved from the incomplete-beta
    tail :func:`_t_sf` (the normal quantile when ``df`` is unknown). Outside (0, 1) raises
    ``ValueError`` rather than substituting a level.

    Until 0.114 a ``df`` between table rows took the next row *up*, a smaller ``t`` and so a
    narrower band (a monthly model's 7 df read t(10), 1.812 at 90% for 1.895).
    """
    if not (isinstance(confidence, (int, float)) and 0.0 < float(confidence) < 1.0):
        raise ValueError(f"confidence must be in (0, 1), got {confidence!r}")
    row = _T_BY_DF.get(round(confidence, 2))
    if row is None:
        return _t_quantile_two_sided(float(confidence), df)
    if df is None or df <= 0:
        return row[None]
    if df in row:
        return row[df]
    return _t_quantile_two_sided(float(confidence), df)


def _t_quantile_two_sided(confidence: float, df: int | float | None) -> float:
    """``t`` with ``P(|T| <= t) = confidence``: exact, by bisection on :func:`_t_sf`."""
    from statistics import NormalDist

    tail = (1.0 - confidence) / 2.0
    z = NormalDist().inv_cdf(1.0 - tail)
    if df is None or df <= 0:
        return float(z)
    lo, hi = 0.0, max(2.0 * z, 1.0)
    while _t_sf(hi, df) > tail:  # the t quantile exceeds the normal one; widen until bracketed
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if _t_sf(mid, df) > tail:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12 * max(1.0, hi):
            break
    return float(0.5 * (lo + hi))


def _n_effective(n: float, rho: float) -> float:
    """Effective independent sample size ``n(1-rho)/(1+rho)`` (G14 Annex-B, lag-1 autocorrelation).

    ``rho`` at or above 1 leaves no independent information; the caller reports ``nan`` rather than
    an arbitrarily large band.
    """
    if not np.isfinite(rho) or rho <= 0.0:
        return float(n)
    if rho >= 1.0:
        return 0.0
    return float(n) * (1.0 - rho) / (1.0 + rho)


def _fsu_measured(
    cv_rmse: float,
    *,
    n_fit: int,
    m_report: int,
    savings_fraction: float,
    confidence: float = 0.90,
    rho: float = 0.0,
    p_fit: int | None = None,
) -> float:
    """G14 Annex-B FSU where the savings difference contains **measured** reporting energy.

        FSU = t * 1.26 * CV * sqrt( (n/n') * (1 + 2/n) * (1/m) ) / F

    ``(n / n')`` is written as a literal factor rather than pre-simplified to ``(1+rho)/(1-rho)`` so
    the expression reads term-for-term against the published one. Note the direction: more
    autocorrelation means a smaller ``n'``, a larger ``n/n'``, and a **wider** band.

    The ``1.26`` is the published Reddy & Claridge empirical constant and is deliberately not
    revisited here -- changing it would decouple this from the citable form. (Sun & Baltazar's
    later refinement replaces it with a polynomial in the number of reporting months; out of scope.)
    """
    n_eff = _n_effective(n_fit, rho)
    F = abs(savings_fraction) if np.isfinite(savings_fraction) else float("nan")
    if not (np.isfinite(F) and F > 0 and m_report > 0 and n_eff > 0 and np.isfinite(cv_rmse)):
        return float("nan")
    df = None if p_fit is None else int(n_fit) - int(p_fit)
    t = _t_value(confidence, df)
    bracket = (n_fit / n_eff) * (1.0 + 2.0 / n_fit) * (1.0 / m_report)
    return float(t * 1.26 * cv_rmse * np.sqrt(bracket) / F)


def _rel_unc_projected(cv_rmse: float, *, n_fit: int, p_fit: int, rho: float = 0.0) -> float:
    """Relative uncertainty of a **projected** total -- no measured energy on either side.

        rel = CV * sqrt( (n/n') * (p/n) )

    A normalized-year or calibrated-simulation total is model output only, so it carries parameter
    error alone. That error is shared by every projected period, which is why this does **not**
    depend on how many periods are projected onto -- measured directly, the spread of a projected
    total is flat across m over a 730x range. Applying the measured kernel here would be roughly 4x
    too narrow at 8760 hourly periods, i.e. overconfident.

    ``p/n`` is the average leverage of an OLS fit: plain regression theory, cited as such. G14's
    empirical ``1.26`` is deliberately **not** carried over -- it was derived for the measured case,
    and borrowing it here would be an uncited constant. This form runs ~1.3x conservative against
    simulation, which is the right side of the line.
    """
    n_eff = _n_effective(n_fit, rho)
    if not (np.isfinite(cv_rmse) and n_fit > 0 and p_fit > 0 and n_eff > 0):
        return float("nan")
    return float(cv_rmse * np.sqrt((n_fit / n_eff) * (p_fit / n_fit)))


# Neighbouring monthly / billing periods: calendar months are 28-31 days apart and utility billing
# cycles 25-35, so the 1% spacing test that suits hourly and daily rows admits too few monthly pairs
# (issue #51). When the modal spacing is month-like, any spacing inside this window is adjacent.
_MONTHLY_STEP_DAYS = (25.0, 36.0)
_NS_PER_DAY = 86_400e9


def lag1_autocorrelation(
    residuals,
    *,
    index=None,
    min_points: int = 30,
    period_start=None,
    period_end=None,
):
    """Lag-1 autocorrelation of model residuals, or ``None`` when it cannot be estimated.

    ``rho`` feeds the effective-sample-size correction both FSU kernels use. Returning ``None``
    rather than ``0.0`` is deliberate: ``0.0`` *asserts* that residuals are independent, which is
    exactly the kind of untested negative the honesty convention in :mod:`camber.rules.base`
    forbids. A caller that gets ``None`` reports the band as unadjusted and says so.

    Only genuinely adjacent pairs are used. A non-finite residual invalidates the pairs on **both**
    sides of it, so a gap never silently glues its neighbours together; pass ``index`` (a
    DatetimeIndex) and only pairs one modal sampling interval apart are admitted, which matters
    because the M&V paths drop days routinely (``dropna``, non-routine exclusion).

    Without ``index`` the residuals are assumed to be in time order and evenly spaced -- true for
    the aggregated daily/hourly frames the M&V layer fits, but the caller owns that.

    **Monthly and billing rows** (0.90.1, issue #51). When the modal spacing of ``index`` is
    month-like (25-36 days), neighbouring rows are adjacent whenever their spacing is inside that
    window -- calendar months (28-31 days) and billing cycles differ by more than 1%. With explicit
    ``period_start`` / ``period_end`` (one per row, e.g. a bill's read dates) a pair is adjacent
    when the periods are **contiguous**: the next period starts at most one day after the previous
    one ends (both "ends 31 Jan, starts 31 Jan" and "ends 31 Jan, starts 1 Feb" conventions).
    Hourly and daily spacing is judged exactly as before.

    A negative estimate is clamped to ``0.0``: it would *narrow* the band, and narrowing on the
    strength of a noisy negative is the overconfident direction. The estimator is also biased
    slightly toward zero in small samples (at n=30, about -0.09 at a true rho of 0.4), i.e. toward
    under-correcting, which is why ``min_points`` defaults to 30.
    """
    r = np.asarray(residuals, dtype=float)
    if r.ndim != 1 or len(r) < 2:
        return None
    ok = np.isfinite(r)
    pair = ok[:-1] & ok[1:]  # a NaN kills the pairs on both sides of it
    if index is not None:
        # a tz-aware index (an hourly frame on the site's clock, 0.105) as its UTC instants
        idx = _time_array(index)
        if len(idx) != len(r):
            raise ValueError("index must be the same length as residuals")
        try:
            deltas = np.diff(idx.astype("datetime64[ns]")).astype("float64")
        except (TypeError, ValueError):
            deltas = None
        if deltas is not None and len(deltas):
            finite = deltas[np.isfinite(deltas) & (deltas > 0)]
            if len(finite):
                step = float(np.median(finite))
                adjacent = np.abs(deltas - step) <= 0.01 * step
                lo, hi = (d * _NS_PER_DAY for d in _MONTHLY_STEP_DAYS)
                if lo <= step <= hi:  # calendar months / billing cycles
                    adjacent |= (deltas >= lo) & (deltas <= hi)
                pair &= adjacent
    if period_start is not None or period_end is not None:
        pair &= _contiguous_periods(period_start, period_end, len(r))
    if int(pair.sum()) < max(3, int(min_points)):
        return None
    a, b = r[:-1][pair], r[1:][pair]
    if a.std() == 0 or b.std() == 0:
        return None
    rho = float(np.corrcoef(a, b)[0, 1])
    if not np.isfinite(rho):
        return None
    return max(0.0, rho)


_RHO_UNKNOWN_CAVEAT = (
    "residual lag-1 autocorrelation could not be estimated (too few adjacent residual pairs, "
    "or no time index), so the band assumes independent residuals (rho = 0); if the residuals "
    "are autocorrelated, as monthly and billing residuals often are, the band is too narrow"
)


def _contiguous_periods(period_start, period_end, n: int):
    """Pair mask: row ``i+1`` starts at most one day after row ``i`` ends (and not before it)."""
    if period_start is None or period_end is None:
        raise ValueError("period_start and period_end must be given together")
    import pandas as pd

    st, en = pd.DatetimeIndex(period_start), pd.DatetimeIndex(period_end)
    if len(st) != n or len(en) != n:
        raise ValueError("period_start / period_end must be the same length as residuals")
    gap = st[1:] - en[:-1]
    ok = np.asarray(gap.notna())
    days = np.where(ok, gap.to_numpy(dtype="timedelta64[ns]").astype("int64"), -1) / _NS_PER_DAY
    return ok & (days >= 0) & (days <= 1.0)


def avoided_energy_savings(
    baseline_model,
    T_report,
    y_report,
    *,
    cv_rmse: float,
    n_baseline: int,
    p_baseline: int,
    confidence: float = 0.90,
    rho: float | None = None,
    extrapolation: ExtrapolationPolicy | None = None,
    kernel: str = "g14",
    days=None,
) -> SavingsResult:
    """IPMVP Option-C avoided energy use with G14 Annex-B fractional uncertainty.

    Projects the baseline model onto the reporting-period temperatures, subtracts
    actual reporting energy, and sums. Fractional savings uncertainty per ASHRAE
    G14 Annex-B (see :func:`_fsu_measured`):

        Delta_E/E_save = t * (1.26 * CV) * sqrt( (n/n') * (1 + 2/n) * (1/m) ) / F

    where F = savings fraction, m = reporting points, n the baseline points and
    n' = n(1-rho)/(1+rho) the effective independent count. More autocorrelation means a **wider**
    band.

    ``rho`` is the lag-1 autocorrelation of the residuals; :func:`lag1_autocorrelation` estimates
    it, and :class:`~camber.mandv.stats.FitStats` carries it as ``rho_lag1``. Strictly the
    *reporting*-period residuals are wanted, but those are contaminated by the saving itself, so the
    baseline fit's rho is used -- the standard substitution, stated here rather than left implicit.
    Passing ``None`` leaves the band unadjusted and records that on the result.

    **Extrapolation.** The reporting drivers are checked against the baseline's fitted support
    (:func:`camber.mandv.coverage.assess_coverage`, policy ``extrapolation``, default
    :class:`~camber.mandv.coverage.ExtrapolationPolicy`). ``in_range`` leaves every number as it
    was; ``moderate`` adds a caveat and, for linear-in-parameters baselines, widens the FSU by the
    parameter-variance factor ``k``; ``severe`` **declines** the saving (numbers ``None``) unless
    the policy says ``decline=False``. Reporting rows without a finite projection or actual energy
    are excluded from the sums and counted (``coverage["n_used"]`` vs ``["n_report"]``), not
    dropped silently; the caveat also says how many had no finite projection (0.105, #159: a
    missing or screened temperature). When no reporting row is left the saving is **declined**
    with a reason (0.105), not reported as zero. A TOWT baseline bound with
    :class:`~camber.mandv.towt.TOWTAtIndex` ``(unseen="fallback", clip_negative=True)``
    (0.105, #154 / #155) adds a caveat counting the rows it filled or clipped.

    **Kernel.** ``kernel="g14"`` (the default) is the G14 expression above. ``kernel="exact"`` is
    the OLS projection variance of the baseline at the reporting drivers,
    ``Var = kappa * s2 * (g'Ag + m)`` with ``g`` the sum of the reporting design rows and ``A`` the
    baseline ``(X'X)^-1`` (:mod:`camber.mandv._design`), at ``t`` on the fit's ``n - p`` degrees
    of freedom. It already carries the leverage of the reporting conditions, so it is never
    widened again: ``fsu_extrapolation_factor`` is 1.0. It needs a model fitted by CAMBER (one that
    records ``(X'X)^-1`` and ``s2``); with ``rho=None`` it uses the rho the fit recorded from a
    ``time_index``, where the G14 kernel stays unadjusted.

    **Billing periods** (provisional, 0.92). ``days`` (aligned to the reporting rows) says each
    row is a bill of that many days whose ``y_report`` is energy **per day**: the totals are then
    ``sum(days * value)``, the G14 kernel counts ``m`` bills, the exact kernel sums the design
    rows weighted by days with the noise of ``sum(days)`` days, and the energy share outside the
    support is weighted by days. ``None`` (the default) is the unweighted sum, as before.
    """
    _check_kernel(kernel)
    pol = extrapolation or ExtrapolationPolicy()
    T_report = np.asarray(T_report, dtype=float)
    y_report = np.asarray(y_report, dtype=float)
    n_report = int(len(y_report))
    proj_all = np.asarray(baseline_model.predict(T_report), dtype=float)
    pcounts = getattr(baseline_model, "predict_counts", None)  # a TOWTAtIndex's (0.105)
    y_all = y_report
    mask = np.isfinite(proj_all) & np.isfinite(y_report)
    d_all = None if days is None else _days_array(days, n_report)
    if d_all is not None:
        mask &= np.isfinite(d_all)
    proj, y_report = proj_all[mask], y_report[mask]
    m = len(y_report)
    if d_all is None:
        base_sum = float(proj.sum())
        rep_sum = float(y_report.sum())
    else:
        base_sum = float((proj * d_all[mask]).sum())
        rep_sum = float((y_report * d_all[mask]).sum())
    avoided = base_sum - rep_sum
    savings_pct = avoided / base_sum if base_sum != 0 else float("nan")

    rho_used = 0.0 if rho is None or not np.isfinite(rho) else float(rho)
    rho_known = rho is not None
    df_band = None if p_baseline is None else int(n_baseline) - int(p_baseline)
    if kernel == "exact":
        abs_exact, rho_x, df_band = _exact_band(
            baseline_model, T_report, mask, rho, confidence, days=d_all
        )
        frac_unc = abs_exact / abs(avoided) if avoided else float("nan")
        rho_known = rho_x is not None
        rho_used = 0.0 if rho_x is None else max(0.0, float(rho_x))
    else:
        frac_unc = _fsu_measured(
            cv_rmse,
            n_fit=n_baseline,
            m_report=m,
            savings_fraction=savings_pct if savings_pct != 0 else float("nan"),
            confidence=confidence,
            rho=rho_used,
            p_fit=p_baseline,
        )
    abs_unc = abs(avoided) * frac_unc if np.isfinite(frac_unc) else float("nan")
    n_eff = _n_effective(n_baseline, rho_used)

    proj_energy = proj_all if d_all is None else proj_all * d_all
    cov = _with_used(
        assess_coverage(baseline_model, T_report, projected=proj_energy, policy=pol), n_report, m
    )
    caveats = list(cov.caveats)
    if m < n_report:
        # 0.105 (#159): say how many had no projection -- a missing or screened temperature (a
        # TOWT row with no temperature now projects NaN rather than its time-of-week level)
        n_no_proj = int((~np.isfinite(proj_all)).sum())
        caveats.append(
            f"{n_report - m} of {n_report} reporting rows were excluded from the savings sums "
            "(no finite baseline projection or actual energy)"
            + (
                f"; {n_no_proj} of them had no finite baseline projection (a missing or "
                "implausible temperature)"
                if n_no_proj
                else ""
            )
        )
    caveats += _predict_count_caveats(pcounts)
    k = None
    if kernel == "exact":
        k = 1.0  # the leverage of the reporting drivers is already inside the exact kernel
    elif cov.tier in ("moderate", "severe"):
        k = _fsu_factor(
            baseline_model,
            T_report[mask],
            m=m,
            projected_kernel=False,
            policy=pol,
            days=None if d_all is None else d_all[mask],
        )
        frac_unc, note = _widen(frac_unc, k, pol, towt="unit" in cov.info)
        if note:
            caveats.append(note)
        abs_unc = abs(avoided) * frac_unc if np.isfinite(frac_unc) else float("nan")
    declined = cov.tier == "severe" and pol.decline
    if kernel == "g14":
        caveats.append(_G14_CAVEAT)
    if not rho_known:
        caveats.append(_RHO_UNKNOWN_CAVEAT)

    res = SavingsResult(
        avoided_energy=round(avoided, 2),
        baseline_projected=round(base_sum, 2),
        reporting_actual=round(rep_sum, 2),
        savings_pct=round(savings_pct, 4) if np.isfinite(savings_pct) else float("nan"),
        fractional_uncertainty=round(frac_unc, 4) if np.isfinite(frac_unc) else float("nan"),
        confidence=confidence,
        abs_uncertainty=round(abs_unc, 2) if np.isfinite(abs_unc) else float("nan"),
        rho=round(rho_used, 4) if rho_known else None,
        fsu_autocorrelation_adjusted=bool(rho_known and rho_used > 0.0),
        n_effective=round(n_eff, 2) if np.isfinite(n_eff) else None,
        coverage=cov.as_dict(),
        caveats=caveats,
        fsu_extrapolation_factor=None if k is None else round(k, 4),
        kernel=kernel,
        df=None if df_band is None or df_band <= 0 else int(df_band),
    )
    if declined:
        _decline(res, cov.reason)
    if m == 0 and n_report:
        # 0.105: nothing to sum is not a saving of zero (as CalTRACK Hourly, #167)
        n_no_proj = int((~np.isfinite(proj_all)).sum())
        n_no_y = int((np.isfinite(proj_all) & ~np.isfinite(y_all)).sum())
        why = [
            f"{n} {what}"
            for n, what in (
                (n_no_proj, "without a finite baseline projection"),
                (n_no_y, "without actual energy"),
            )
            if n
        ]
        _decline(
            res,
            f"no reporting row could be projected with usage to compare ({n_report} row(s)"
            + (": " + ", ".join(why) if why else "")
            + "; a missing or implausible temperature has no projection)",
        )
    return res


def _predict_count_caveats(counts) -> list:
    """Caveats for a TOWT projection's opt-in fallback and clipping counts (0.105, #154/#155)."""
    if not isinstance(counts, dict):
        return []
    out = []
    n_fb, n_none = int(counts.get("n_unseen_fallback", 0)), int(counts.get("n_unseen_unfilled", 0))
    if n_fb or n_none:
        n_mean = int(counts.get("n_unseen_hour_mean", 0))
        out.append(
            f"{n_fb + n_none} reporting row(s) fall in hour-of-week bins the baseline never saw; "
            f"unseen='fallback' predicted {n_fb - n_mean} from the nearest day's bin of the same "
            f"hour and occupancy class and {n_mean} from the hour-of-day mean"
            + (f", and left {n_none} without a prediction" if n_none else "")
            + ". They are not fitted levels, and coverage grades them unsupported"
        )
    n_clip = int(counts.get("n_clipped", 0))
    if n_clip:
        out.append(
            f"{n_clip} negative baseline projection(s) were set to zero (clip_negative=True); "
            "the uncertainty band is computed on the unclipped projection"
        )
    n_local = int(counts.get("n_local_clipped", 0))
    if n_local:
        # 0.113: the RMV2.0 TOWT clips each local fit at zero before averaging them (#178)
        out.append(
            f"{n_local} reporting row(s) had at least one RMV2.0 local fit clipped at zero before "
            "the local fits were averaged"
        )
    return out


_KERNELS = ("g14", "exact")

# The calibration caveat every G14-kernel result carries (a maintainer decision on #21). G14 stays
# the default kernel; seeded Monte Carlo (tests/test_mandv_mc_coverage.py) shows its bands are not
# calibrated even with a correct model. Text only: no gated metric reads it.
_G14_CAVEAT = (
    "G14 kernel: in simulation this band under-covers even with a correct model (about 82-88% "
    "at nominal 90% on a year of daily data), while kernel='exact' is on target; use "
    "kernel='exact' for calibrated bands (the default is to be revisited at 1.0)"
)
_G14_PROJECTED_CAVEAT = (
    "G14 kernel (CAMBER's projected CV*sqrt(p/n) per model): in simulation this band is "
    "conservative, about 99-100% at nominal 90%, while kernel='exact' is on target; use "
    "kernel='exact' for calibrated bands (the default is to be revisited at 1.0)"
)


def _check_kernel(kernel: str) -> None:
    if kernel not in _KERNELS:
        raise ValueError(f"unknown kernel {kernel!r}; use one of {_KERNELS}")


def _days_array(days, n: int) -> np.ndarray:
    """``days`` as a float array of ``n`` values (billing rows), or ``ValueError``."""
    d = np.asarray(days, dtype=float).ravel()
    if len(d) != n:
        raise ValueError(f"days has {len(d)} values for {n} rows")
    if np.any(d[np.isfinite(d)] <= 0):
        raise ValueError("days must be positive")
    return d


def _exact_band(model, drivers, rows, rho, confidence: float, days=None) -> tuple:
    """``(abs_uncertainty, rho_used, df)`` of a measured-minus-projected saving by the exact
    kernel: ``t(df) * sqrt(V_param + V_noise)`` of ``model`` at ``drivers[rows]`` (bills of
    ``days`` days when given)."""
    from ._design import projection_variance

    pv = projection_variance(model, drivers, rows=rows, rho=rho, days=days)
    var = pv.v_param + pv.v_noise
    t = _t_value(confidence, pv.df)
    band = t * math.sqrt(var) if np.isfinite(var) and var >= 0 else float("nan")
    return band, pv.rho, pv.df


_DECLINED_FIELDS = (
    "savings",
    "projected",
    "avoided_energy",
    "baseline_projected",
    "savings_pct",
    "fractional_uncertainty",
    "abs_uncertainty",
)


def _decline(res, reason: str | None) -> None:
    """Blank a result's projected numbers under the honesty convention (measurements stay)."""
    res.declined = True
    res.declined_reason = reason
    for name in _DECLINED_FIELDS:
        if hasattr(res, name):
            setattr(res, name, None)


def _widen(frac_unc: float, k: float | None, pol: ExtrapolationPolicy, *, towt=False) -> tuple:
    """Apply the extrapolation factor ``k`` to a fractional uncertainty; return (frac, caveat)."""
    if k is None and towt:
        return frac_unc, (
            "TOWT coverage is flagged, never widened: the model is not linear in a driver it "
            "could extrapolate, so the band is left as fitted"
        )
    if k is None:
        return frac_unc, (
            "the uncertainty band is not widened for extrapolation: this baseline has no linear "
            "design to measure it against"
        )
    if not pol.widen_fsu:
        return frac_unc, f"FSU not widened (policy widen_fsu=False); the factor would be x{k:.3f}"
    if k <= 1.0:
        return frac_unc, (
            f"FSU not widened (factor x{k:.3f}): the extrapolated points sit where clamping them "
            "into the support leaves the projection's parameter variance unchanged (a flat segment)"
        )
    return frac_unc * k, (
        f"FSU widened x{k:.3f} for extrapolation: the parameter variance of the projected total at "
        "the reporting drivers vs at the drivers clamped into the baseline support (conditional on "
        "the fitted change points)"
    )


# --------------------------------------------------------------------------- t / F distributions


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the regularized incomplete beta, by the modified Lentz method.

    The even/odd coefficients of DLMF 8.17.22; converges quickly for ``x < (a+1)/(a+b+2)``.
    """
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 1000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-15:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta ``I_x(a, b)`` (stdlib only; DLMF 8.17.22 continued fraction).

    Evaluated directly for ``x < (a+1)/(a+b+2)`` and through the symmetry
    ``I_x(a, b) = 1 - I_{1-x}(b, a)`` otherwise, so each branch converges fast and a small tail
    probability keeps its relative precision.
    """
    if not (a > 0 and b > 0) or math.isnan(x):
        return float("nan")
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_front = (
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    front = math.exp(ln_front)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def _t_sf(t: float, df: float) -> float:
    """Upper-tail probability ``P(T > t)`` of Student's t with ``df`` (> 0, may be fractional)."""
    if not (df > 0) or math.isnan(t):
        return float("nan")
    if math.isinf(t):
        return 0.0 if t > 0 else 1.0
    tail = 0.5 * _betainc(df / 2.0, 0.5, df / (df + t * t))
    return tail if t >= 0 else 1.0 - tail


def _t_two_sided_p(t: float, df: float) -> float:
    """Two-sided p-value ``P(|T| > |t|)``."""
    return min(1.0, 2.0 * _t_sf(abs(t), df))


def _f_sf(f: float, d1: float, d2: float) -> float:
    """Upper-tail probability ``P(F > f)`` of the F distribution with ``(d1, d2)`` df."""
    if not (d1 > 0 and d2 > 0) or math.isnan(f):
        return float("nan")
    if f <= 0.0:
        return 1.0
    if math.isinf(f):
        return 0.0
    return _betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


# --------------------------------------------------------------------------- regression tests

_CP_CAVEAT = (
    "slope p-values are conditional on the grid-searched change point(s), which are treated as "
    "fixed (the ASHRAE G14 convention, per BPA/SBW 2017 §2.3.1); the search makes them optimistic"
)


@dataclass
class RegressionTests:
    """Coefficient and overall significance tests of an OLS fit (the SEP validity inputs).

    ``coef`` / ``se`` / ``t`` / ``p`` are per design column (``names``), with two-sided p-values
    from Student's t on ``df = n - n_params`` degrees of freedom; ``n_params`` counts the design
    columns **plus** any grid-searched change points, consistent with :func:`fit_stats`. ``f_stat``
    / ``f_p`` are the overall F-test ``F(n_params - 1, df)``. ``relevant`` names the relevant
    variables -- the non-constant columns (slopes), not the intercept or a change point.

    ``rho`` is the residuals' lag-1 autocorrelation (``None`` without a ``time_index``).
    ``p_rho_adjusted`` / ``f_p_rho_adjusted`` repeat the tests with the variance inflated by
    ``kappa = (1+rho)/(1-rho)`` and the degrees of freedom reduced to ``n' - n_params``, with
    ``n' = n(1-rho)/(1+rho)``; ``None`` when ``rho`` is unknown or ``n' <= n_params``. SEP's own
    tests assume independent residuals, so both are reported. ``conditional_on_change_points`` is
    true when change points were searched: the slope p-values are then conditional on them, and
    optimistic.
    """

    names: tuple
    coef: tuple
    se: tuple
    t: tuple
    p: tuple
    f_stat: float | None
    f_p: float | None
    r2: float
    adj_r2: float | None
    n: int
    n_params: int
    df: int
    relevant: tuple
    rho: float | None = None
    p_rho_adjusted: tuple | None = None
    f_p_rho_adjusted: float | None = None
    conditional_on_change_points: bool = False
    caveats: list = field(default_factory=list)

    def as_dict(self) -> dict:
        """Return as a plain, JSON-safe dict (non-finite numbers become ``None``)."""
        return _json_safe(asdict(self))


def _json_safe(x):
    if isinstance(x, dict):
        return {k: _json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_safe(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return float(x) if np.isfinite(x) else None
    if isinstance(x, np.integer):
        return int(x)
    return x


def _fin(x) -> float | None:
    return float(x) if x is not None and np.isfinite(x) else None


def regression_tests(
    X,
    y,
    *,
    names,
    time_index=None,
    n_change_points: int = 0,
    conditional: bool | None = None,
    weights=None,
) -> RegressionTests:
    """t-tests per coefficient and the overall F-test of an OLS fit of ``y`` on design ``X``.

    ``X`` is the full design (``n x k``; include the constant column for a model with an
    intercept), ``names`` one name per column. ``n_change_points`` counts parameters that were
    grid-searched rather than solved by least squares (a change point, a balance point): they cost
    a degree of freedom each and count in the F-test's ``p`` -- ``F(p - 1, n - p)`` with the change
    point counted in ``p``, as :func:`fit_stats` does -- and make the slope p-values conditional on
    them (``conditional`` overrides that flag, e.g. for a searched degree-day balance point that is
    not counted). Non-finite rows are dropped. Pass ``time_index`` (aligned to ``y``) to also get
    ``rho`` and the rho-adjusted p-values.

    Distribution tails are computed in the standard library: a regularized incomplete beta
    evaluated by its continued fraction (modified Lentz; DLMF 8.17.22), so t and F p-values need
    no SciPy.

    ``weights`` (provisional, 0.92; bills' day counts) makes it the weighted least-squares fit:
    ``(X'WX)^-1``, the weighted SSE and SST (weights normalised to mean 1) and ``rho`` on the
    standardised residuals. Equal weights are neutral.
    """
    from .models import fit_weights

    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    y = np.asarray(y, dtype=float).ravel()
    names = tuple(str(nm) for nm in names)
    if X.shape[0] != len(y):
        raise ValueError(f"X has {X.shape[0]} rows but y has {len(y)}")
    if len(names) != X.shape[1]:
        raise ValueError(f"{len(names)} names for {X.shape[1]} design columns")
    ok = np.isfinite(y) & np.all(np.isfinite(X), axis=1)
    idx = None if time_index is None else _time_array(time_index)[ok]
    w, _scale = fit_weights(weights, ok)
    X, y = X[ok], y[ok]
    n, k = X.shape
    n_params = k + int(n_change_points)
    df = n - n_params
    if df < 1:
        raise ValueError(f"need n > parameters for tests (n={n}, parameters={n_params})")
    if w is None:
        A = np.linalg.pinv(X.T @ X)
        beta = A @ (X.T @ y)
        resid = y - X @ beta
        sse = float(resid @ resid)
        resid_std = resid
    else:
        Xw = X * w[:, None]
        A = np.linalg.pinv(X.T @ Xw)
        beta = A @ (Xw.T @ y)
        resid = y - X @ beta
        sse = float((w * resid) @ resid)
        resid_std = np.sqrt(w) * resid
    s2 = sse / df
    se = np.sqrt(np.clip(np.diag(A) * s2, 0.0, None))
    with np.errstate(divide="ignore", invalid="ignore"):
        tt = np.where(se > 0, beta / se, np.where(beta == 0, 0.0, np.inf * np.sign(beta)))
    p = tuple(_t_two_sided_p(float(v), df) for v in tt)
    if w is None:
        sst = float(((y - y.mean()) ** 2).sum())
    else:
        ybar = float((w * y).sum() / w.sum())
        sst = float((w * (y - ybar) ** 2).sum())
    r2 = 1.0 - sse / sst if sst > 0 else float("nan")
    adj = 1.0 - (1.0 - r2) * (n - 1) / df if np.isfinite(r2) else float("nan")
    constant = np.all(np.isclose(X, X[:1], rtol=0.0, atol=0.0), axis=0) & np.any(X != 0, axis=0)
    relevant = tuple(nm for nm, c in zip(names, constant) if not c)
    f_stat = f_p = None
    if n_params > 1 and sse > 0 and np.isfinite(sst):
        f_stat = max(0.0, ((sst - sse) / (n_params - 1)) / s2)
        f_p = _f_sf(f_stat, n_params - 1, df)
    elif n_params > 1 and sse == 0:
        f_stat, f_p = float("inf"), 0.0
    rho = None if idx is None else lag1_autocorrelation(resid_std, index=idx)
    p_adj = f_adj = None
    caveats = []
    if rho is not None:
        n_eff = _n_effective(n, rho)
        df_adj = n_eff - n_params
        if df_adj > 0:
            kappa = (1.0 + rho) / (1.0 - rho)
            p_adj = tuple(_t_two_sided_p(float(v) / math.sqrt(kappa), df_adj) for v in tt)
            if f_stat is not None:
                f_adj = _f_sf(f_stat / kappa, n_params - 1, df_adj)
        else:
            caveats.append(
                f"rho-adjusted tests not computed: the effective sample size n'={n_eff:.1f} "
                f"leaves no degrees of freedom for {n_params} parameters"
            )
    cond = bool(n_change_points > 0) if conditional is None else bool(conditional)
    if cond:
        caveats.append(_CP_CAVEAT)
    return RegressionTests(
        names=names,
        coef=tuple(float(b) for b in beta),
        se=tuple(float(v) for v in se),
        t=tuple(float(v) for v in tt),
        p=p,
        f_stat=_fin(f_stat),
        f_p=_fin(f_p),
        r2=float(r2),
        adj_r2=_fin(adj),
        n=int(n),
        n_params=int(n_params),
        df=int(df),
        relevant=relevant,
        rho=rho,
        p_rho_adjusted=p_adj,
        f_p_rho_adjusted=_fin(f_adj),
        conditional_on_change_points=cond,
        caveats=caveats,
    )


# Expected coefficient signs of the change-point kinds whose physics fixes them: a heating arm
# (energy rising as it gets colder, design column max(0, Tc - T)) and a cooling arm (max(0, T - Tc))
# both have positive slopes. 2P and 4P slopes can legitimately take either sign, so they have none.
_LOGICAL_SIGNS = {
    "3PC": {"cool_slope": 1},
    "3PCZ": {"cool_slope": 1},
    "3PH": {"heat_slope": 1},
    "3PHZ": {"heat_slope": 1},
    "5P": {"heat_slope": 1, "cool_slope": 1},
    "5PZ": {"heat_slope": 1, "cool_slope": 1},
}


def model_regression_tests(model, drivers, y, *, time_index=None, weights=None) -> RegressionTests:
    """:func:`regression_tests` for a fitted change-point, degree-day or driver model.

    Rebuilds the model's own design at ``drivers`` (from its fit record), so the coefficients
    reproduce the fit. A change-point model's change points count as parameters and make the slope
    p-values conditional on them; a degree-day model's balance point is searched too, so its tests
    are flagged conditional (it is not counted, matching the model's own ``fit.p``). Raises
    ``TypeError`` for a model without a linear design record (TOWT, categorical, duck-typed).
    ``weights`` are passed to :func:`regression_tests` (a weighted fit's own weights).
    """
    from ._design import design_names, design_rows

    X = design_rows(model, drivers)
    names = design_names(model)
    spec = model._fit_record.design
    n_cp = len(spec[2]) if spec[0] in ("cp", "cpd") else 0
    if spec[0] == "bdd":  # 0.94 (#72): the fitted degree-day bases count, like change points
        n_cp = int(spec[3]) if len(spec) > 3 else 0
    return regression_tests(
        X,
        y,
        names=names,
        time_index=time_index,
        n_change_points=n_cp,
        conditional=True if spec[0] == "dd" else None,
        weights=weights,
    )


def logical_signs(model) -> dict | None:
    """The coefficient signs physics fixes for a change-point ``model`` (``None`` if none do).

    Heating and cooling arms (3P, 5P and their zero-intercept variants) must slope upward away
    from the change point, and a degree-day model's heating / cooling slopes must be positive
    (0.90.1, issue #59); pass the result as ``signs=`` to :func:`sep_validity`.
    """
    spec = getattr(getattr(model, "_fit_record", None), "design", None)
    if spec and spec[0] == "dd":
        dd = {"heating": ("heating_slope",), "cooling": ("cooling_slope",)}
        cols = dd.get(spec[1], ("heating_slope", "cooling_slope"))
        return {c: 1 for c in cols}
    if spec and spec[0] == "bdd":  # 0.94 (#72): degree-day slopes on bills are positive
        legs = {"DD-H": ("heating_slope",), "DD-C": ("cooling_slope",)}
        return {c: 1 for c in legs.get(spec[1], ("heating_slope", "cooling_slope"))}
    if not spec or spec[0] not in ("cp", "cpd") or not spec[2]:
        return None  # includes the 5P -> 2P fallback, whose line may slope either way
    signs = _LOGICAL_SIGNS.get(spec[1])
    return dict(signs) if signs else None


@dataclass
class Validity:
    """The DOE SEP model-validity verdict (SEP 50001 M&V Protocol 2019 Ed. 2 §6.4.1).

    ``sep_valid`` is the protocol-literal verdict (independent residuals, as SEP assumes and the
    EnPI tool computes); ``sep_valid_rho_adjusted`` repeats it with the rho-adjusted p-values
    (``None`` when ``rho`` is unknown). ``failures`` / ``failures_rho_adjusted`` list the tests
    that failed. This is a separate verdict from the ASHRAE G14 ``FitStats.accept`` gate, which
    governs savings claims.
    """

    sep_valid: bool
    failures: list
    sep_valid_rho_adjusted: bool | None = None
    failures_rho_adjusted: list = field(default_factory=list)
    caveats: list = field(default_factory=list)

    def as_dict(self) -> dict:
        """Return as a plain dict."""
        return asdict(self)


def _sep_checks(tests: RegressionTests, p: tuple, f_p, signs: dict | None) -> list:
    fails = []
    pv = {nm: pi for nm, pi in zip(tests.names, p)}
    rel = [nm for nm in tests.relevant]
    if f_p is None or not f_p < 0.10:
        fails.append("F-test p >= 0.10" if f_p is not None else "F-test not available")
    if not rel:
        fails.append("no relevant variable")
    else:
        weak = [nm for nm in rel if not pv[nm] < 0.20]
        if weak:
            fails.append(f"relevant variable(s) with p >= 0.20: {', '.join(weak)}")
        if not any(pv[nm] < 0.10 for nm in rel):
            fails.append("no relevant variable with p < 0.10")
    if not (np.isfinite(tests.r2) and tests.r2 >= 0.50):
        fails.append(f"R2 {tests.r2:.3f} < 0.50")
    coef = dict(zip(tests.names, tests.coef))
    for nm, sgn in (signs or {}).items():
        if not coef[nm] * sgn > 0:
            fails.append(
                f"{nm} coefficient {coef[nm]:.4g} is not {'positive' if sgn > 0 else 'negative'}"
            )
    return fails


def sep_validity(tests: RegressionTests, *, signs: dict | None = None) -> Validity:
    """DOE SEP validity of a regression (SEP 2019 Ed. 2 §6.4.1; the same in SEP 2012 §3.4.5).

    A model is valid when the overall F-test has p < 0.10, every relevant variable has p < 0.20,
    at least one relevant variable has p < 0.10, R² >= 0.50, and the coefficients are consistent
    with a logical understanding of the process. Relevant variables are ``tests.relevant`` -- the
    slopes, never the intercept or a change point. ``signs`` maps a column name to its expected
    sign (+1 / -1); :func:`logical_signs` supplies them for change-point kinds whose physics fixes
    them. Without ``signs`` the sign test is not run, and a caveat says so.

    SEP's tests assume independent residuals. The verdict is computed as written (reproducible
    against the DOE EnPI tool) and again on the rho-adjusted p-values when ``tests.rho`` is known;
    a caveat flags any disagreement.
    """
    if signs:
        unknown = sorted(set(signs) - set(tests.names))
        if unknown:
            raise ValueError(
                f"signs name unknown column(s) {unknown}; columns: {list(tests.names)}"
            )
        bad = {nm: s for nm, s in signs.items() if s not in (1, -1)}
        if bad:
            raise ValueError(f"signs must be +1 or -1, got {bad}")
    fails = _sep_checks(tests, tests.p, tests.f_p, signs)
    caveats = list(tests.caveats)
    if not signs:
        caveats.append(
            "coefficient signs not checked (SEP also requires coefficients consistent with a "
            "logical understanding of the process); pass signs= to check them"
        )
    v_adj = None
    fails_adj: list = []
    if tests.p_rho_adjusted is not None:
        fails_adj = _sep_checks(tests, tests.p_rho_adjusted, tests.f_p_rho_adjusted, signs)
        v_adj = not fails_adj
        if v_adj != (not fails):
            caveats.append(
                f"the SEP verdict changes once residual autocorrelation (rho={tests.rho:.2f}) is "
                f"accounted for: valid as written {not fails}, rho-adjusted {v_adj}"
            )
    elif tests.rho is None:
        caveats.append("rho-adjusted verdict not computed: no time index, so rho is unknown")
    return Validity(
        sep_valid=not fails,
        failures=fails,
        sep_valid_rho_adjusted=v_adj,
        failures_rho_adjusted=fails_adj,
        caveats=caveats,
    )
