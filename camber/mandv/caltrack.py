"""Whole-building NMEC savings on CAMBER's own baselines, and the deprecated CalTRACK-named entry
points (0.105, #156).

CAMBER's M&V pieces implement the IPMVP Option-C *normalized metered energy consumption*
workflow; this module assembles them into one call per interval:

| function                      | baseline model                                              |
|-------------------------------|-------------------------------------------------------------|
| `daily_changepoint_savings`   | `models.best_model` change-point on daily energy (BIC pick) |
| `towt_savings_hourly`         | `towt.fit_towt`, the LBNL time-of-week & temperature model  |

Both report avoided energy with the ASHRAE Guideline 14 Annex-B band
(`stats.avoided_energy_savings`). **Neither is a CalTRACK method.** The faithful CalTRACK 2.0
Daily, Billing and Hourly methods are :func:`camber.mandv.caltrack_daily.caltrack_daily_savings`,
:func:`~camber.mandv.caltrack_daily.caltrack_billing_savings` and
:func:`camber.mandv.caltrack_hourly.caltrack_hourly_savings`.

Until 0.105 the two functions here were called ``caltrack_savings`` and
``caltrack_savings_hourly`` (results ``NMECResult`` and ``HourlyNMECResult``). Those names stay as
deprecated aliases that return the same numbers and warn (removal in 1.0); they were never
CalTRACK-comparable, which is why they were renamed rather than repointed.
"""

from __future__ import annotations

import inspect
import math
import warnings
from dataclasses import asdict, dataclass, field, fields
from typing import Any

import numpy as np
import pandas as pd

from .._deprecation import deprecated
from ..ingest.quality import outlier_mask
from .coverage import ExtrapolationPolicy
from .intervalfit import _frame_caveats, daily_energy_vs_temp, hourly_energy_vs_temp
from .models import N_PARAMS, best_model
from .nonroutine import residual_outliers
from .stats import (
    SavingsResult,
    _t_value,
    avoided_energy_savings,
    cv_rmse_max_for,
    fit_stats,
    lag1_autocorrelation,
)
from .sufficiency import InsufficientBaseline, baseline_need
from .towt import TOWTAtIndex, _check_unseen, fit_towt, hour_of_week
from .towt_rmv2 import fit_towt_rmv2

#: The baselines :func:`towt_savings_hourly` fits (0.113): CAMBER's TOWT and the LBNL RMV2.0 one.
HOURLY_MODELS = ("towt", "towt_rmv2")
#: The savings bands :func:`towt_savings_hourly` offers (0.114, #346): G14 alone, or G14 and the
#: spread of the baseline's held-out block totals.
HOURLY_BANDS = ("g14", "drift")
_CV_FOLDS = 6  # contiguous blocks of the baseline, each held out once (0.114, #346)
_CV_MIN_FOLDS = 3  # fewer scored folds than this and there is no out-of-sample estimate
_RMV2_FIT_CAVEAT = (
    "RMV2.0 TOWT: its local fits follow the baseline period closely, so its in-sample CV(RMSE) "
    "is optimistic (on BDG2, about 0.7 of its next-year error); the G14 gate and band use its "
    "blocked out-of-sample CV(RMSE) and rho instead (baseline_cv_rmse_oos). With them, on BDG2 "
    "(2016 to 2017) its 90% G14 band covered a zero saving 19% of the time against 20% for "
    "CAMBER's TOWT: both far short of 90% (see band='drift')"
)
_RMV2_NO_CV_CAVEAT = (
    "RMV2.0 TOWT: the out-of-sample error could not be estimated (fewer than "
    f"{_CV_MIN_FOLDS} of {_CV_FOLDS} held-out blocks fitted), so the G14 gate and band use its "
    "in-sample CV(RMSE), which is optimistic; read the band as a lower bound"
)
_DRIFT_CAVEAT = (
    "band='drift': the band adds, in quadrature, t({df}) times the spread of the baseline's "
    "{k} held-out block totals (actual minus predicted, over actual) times the projected "
    "baseline: the level changes a building goes through that the G14 band, built on hourly "
    "noise, leaves out. It assumes the reporting period drifts as much as the baseline's blocks "
    "did. On BDG2 (2016 to 2017, nothing installed) it covered a zero saving 83% (RMV2.0) to 87% "
    "(CAMBER's TOWT) of the time at 90%, against about 20% for the G14 band alone"
)
_DRIFT_NO_CV_CAVEAT = (
    "band='drift': the baseline's held-out block totals could not be scored (fewer than "
    f"{_CV_MIN_FOLDS} of {_CV_FOLDS} blocks fitted), so there is no drift band"
)


@dataclass
class DailyNMECResult:
    """Whole-building NMEC savings on a daily change-point baseline: the fit plus avoided energy
    (the result of :func:`daily_changepoint_savings`; called ``NMECResult`` before 0.105)."""

    model_kind: str  # change-point family chosen for the baseline
    baseline_cv_rmse: float  # baseline fit CV(RMSE), fraction
    baseline_nmbe: float  # baseline fit NMBE (net determination bias)
    baseline_r2: float
    baseline_n: int  # baseline days used (after any NRE exclusion)
    savings: SavingsResult  # avoided energy + fractional savings uncertainty
    n_non_routine_excluded: int = 0  # baseline days dropped as non-routine events
    baseline_rho: float | None = None  # lag-1 residual autocorrelation; None if not estimable
    baseline_accepted: bool | None = None  # meets the G14 daily CV(RMSE) gate
    cv_rmse_max: float | None = None  # the gate it was judged against

    def as_dict(self) -> dict:
        """Return the result (with the nested savings) as a plain dict."""
        d = asdict(self)
        d["savings"] = self.savings.as_dict()
        return d


def daily_changepoint_savings(
    baseline_energy: pd.Series,
    baseline_temp: pd.Series,
    reporting_energy: pd.Series,
    reporting_temp: pd.Series,
    *,
    confidence: float = 0.90,
    min_days: int = 60,
    rate_is_energy_rate: bool = False,
    exclude_non_routine: bool = False,
    nre_z: float = 3.5,
    extrapolation: ExtrapolationPolicy | None = None,
    min_coverage: float = 0.9,
    timezone: str | None = None,
) -> DailyNMECResult:
    """IPMVP Option-C avoided energy use on a daily change-point baseline.

    Fits a change-point baseline on daily energy vs daily-mean temperature (the best of the
    2P..5P families by BIC, :func:`camber.mandv.models.best_model`), projects it onto the
    reporting period's weather, and reports avoided energy use with ASHRAE G14 Annex-B
    fractional savings uncertainty. **This is not CalTRACK Daily** (no balance-point grid search,
    adjusted-R^2 selection or CalTRACK sufficiency rules): for that, use
    :func:`camber.mandv.caltrack_daily.caltrack_daily_savings`. Called ``caltrack_savings``
    before 0.105; the old name is a deprecated alias. ``*_energy`` are interval
    meter series and ``*_temp`` the matching outdoor temperatures;
    ``rate_is_energy_rate`` marks energy that is a rate (BTU/hr) rather than per-
    interval energy.

    With ``exclude_non_routine`` the baseline is screened for non-routine events
    (days whose residual is a robust outlier at modified-z > ``nre_z``); those days
    are dropped and the baseline refit, so a shutdown or anomaly doesn't skew it.

    The reporting period's temperatures are checked against the baseline's fitted range
    (``extrapolation``, see :func:`camber.mandv.stats.avoided_energy_savings`): a severe
    extrapolation declines the saving by default. A baseline shorter than 365 days carries a
    caveat, since it cannot span a full weather year. (CalTRACK itself prescribes no extrapolation
    test; this is a CAMBER policy.)

    A baseline under ``min_days`` raises :class:`camber.mandv.sufficiency.InsufficientBaseline`
    (a ``ValueError``, message unchanged) whose ``.need`` says how much more data is needed.

    Days whose meter data cover less than ``min_coverage`` of the day are dropped from both periods
    and temperatures outside the plausible outdoor range are treated as missing (0.105; see
    :func:`~camber.mandv.intervalfit.daily_energy_vs_temp`, which also takes ``timezone``); the
    savings caveats count both.
    """
    kw: dict[str, Any] = {
        "rate_is_energy_rate": rate_is_energy_rate,
        "min_coverage": min_coverage,
        "timezone": timezone,
    }
    base = daily_energy_vs_temp(baseline_energy, baseline_temp, **kw)
    notes = _frame_caveats(base, "baseline")
    if len(base) < min_days:
        raise InsufficientBaseline(
            f"need >= {min_days} baseline days, got {len(base)}",
            baseline_need("daily", len(base), min_n=min_days),
        )

    excluded = 0
    if exclude_non_routine:
        m0 = best_model(base["oat"].to_numpy(), base["energy"].to_numpy())
        nre = residual_outliers(base["energy"], base["oat"], m0, z=nre_z)
        excluded = int(nre.sum())
        if excluded:
            base = base[~nre.to_numpy()]

    model = best_model(base["oat"].to_numpy(), base["energy"].to_numpy())
    p = N_PARAMS[model.kind]
    # the daily frame is on a regular grid, so the residuals' lag-1 autocorrelation is meaningful
    # and feeds the savings band's effective-sample-size correction
    st = fit_stats(
        base["energy"].to_numpy(),
        model.predict(base["oat"].to_numpy()),
        p,
        cv_rmse_max=cv_rmse_max_for("daily"),
        time_index=base.index,
    )

    rep = daily_energy_vs_temp(reporting_energy, reporting_temp, **kw)
    notes += _frame_caveats(rep, "reporting")
    if rep.empty:
        raise ValueError("no usable reporting-period data")
    savings = avoided_energy_savings(
        model,
        rep["oat"].to_numpy(),
        rep["energy"].to_numpy(),
        cv_rmse=st.cv_rmse,
        n_baseline=st.n,
        p_baseline=p,
        confidence=confidence,
        rho=st.rho_lag1,
        extrapolation=extrapolation,
    )
    span = (base.index.max() - base.index.min()).days + 1 if len(base) else 0
    if span < 365:
        savings.caveats.append(
            f"the baseline spans {span} days (< 365): it cannot cover a full weather year, so "
            "reporting conditions outside it are more likely"
        )
    savings.caveats.extend(notes)

    return DailyNMECResult(
        model_kind=model.kind,
        baseline_cv_rmse=st.cv_rmse,
        baseline_nmbe=st.nmbe,
        baseline_r2=st.r2,
        baseline_n=st.n,
        baseline_rho=st.rho_lag1,
        savings=savings,
        n_non_routine_excluded=excluded,
        baseline_accepted=bool(st.accept),
        cv_rmse_max=cv_rmse_max_for("daily"),
    )


@dataclass
class TOWTHourlyResult:
    """Hourly NMEC savings on a TOWT baseline, plus the fit and the shape of the model (the result
    of :func:`towt_savings_hourly`; called ``HourlyNMECResult`` before 0.105).

    ``model`` (0.105) is the fitted :class:`~camber.mandv.towt.TOWTModel` (or, with
    ``baseline_model="towt_rmv2"``, :class:`~camber.mandv.towt_rmv2.TOWTRMV2Model`), so the
    baseline can be projected again (``model.predict(index, temp)``); it is not part of
    :meth:`as_dict`."""

    baseline_cv_rmse: float
    baseline_nmbe: float
    baseline_r2: float
    baseline_n: int  # baseline HOURS used
    baseline_p: int  # effective parameters (TOWT design rank)
    n_tow_bins: int  # hour-of-week bins present at fit, of 168
    occ_split: bool
    n_temp_segments: int
    savings: SavingsResult
    baseline_accepted: bool  # meets the G14 hourly CV(RMSE) gate
    cv_rmse_max: float  # the gate it was judged against
    baseline_rho: float | None = None
    n_non_routine_days_excluded: int = 0
    model: Any = field(default=None, repr=False, compare=False)
    baseline_model: str = "towt"  # 0.113: which TOWT was fitted (HOURLY_MODELS)
    # 0.114 (#346): the baseline's blocked out-of-sample error (``_CV_FOLDS`` contiguous blocks,
    # each predicted by a fit on the rest), which RMV2.0's band and gate use and band="drift"
    # adds to; None when it was not computed or could not be
    band: str = "g14"  # HOURLY_BANDS
    baseline_cv_rmse_oos: float | None = None
    baseline_rho_oos: float | None = None
    n_cv_folds: int = 0  # held-out blocks scored
    g14_uncertainty: float | None = None  # the G14 part of the band (energy, at the confidence)
    drift_uncertainty: float | None = None  # band="drift": the held-out block totals' part

    def as_dict(self) -> dict:
        """Return the result (with the nested savings, without the model) as a plain dict."""
        d = {}
        for f in fields(self):
            if f.name == "model":
                continue
            v = getattr(self, f.name)
            d[f.name] = v.as_dict() if f.name == "savings" else v
        return d


def towt_savings_hourly(
    baseline_energy: pd.Series,
    baseline_temp: pd.Series,
    reporting_energy: pd.Series,
    reporting_temp: pd.Series,
    *,
    confidence: float = 0.90,
    min_hours: int = 24 * 60,
    min_obs_per_bin: int = 4,
    rate_is_energy_rate: bool = False,
    exclude_non_routine: bool = False,
    nre_z: float = 3.5,
    n_temp_segments: int = 6,
    occ_split: bool = True,
    extrapolation: ExtrapolationPolicy | None = None,
    timezone: str | None = None,
    unseen: str = "raise",
    clip_negative: bool | None = None,
    model: str = "towt",
    units: str = "degF",
    band: str = "g14",
) -> TOWTHourlyResult:
    """Hourly NMEC / IPMVP Option-C avoided energy on a **TOWT** baseline.

    The hourly counterpart to :func:`daily_changepoint_savings`. Called
    ``caltrack_savings_hourly`` before 0.105; the old name is a deprecated alias. The result
    carries the fitted model (``result.model``). Fits a Time-of-Week & Temperature model
    (:func:`camber.mandv.towt.fit_towt`, the LBNL Mathieu et al. formulation) on hourly baseline
    energy vs temperature, projects it onto the reporting period, and reports avoided energy with
    the G14 Annex-B band.

    **This is not the CalTRACK Hourly specification.** That method prescribes per-calendar-month
    segmented models, six *fixed* temperature bin edges, and occupancy from a month x hour-of-week
    lookup derived from a preliminary model's residuals; CAMBER implements it as
    :func:`camber.mandv.caltrack_hourly.caltrack_hourly_savings`. The TOWT here is a single pooled
    model with quantile-spaced breakpoints and load-median occupancy. The numbers are defensible
    IPMVP Option-C savings on a published baseline model; they are not eemeter-comparable, and
    this function does not claim to be.

    **Sufficiency is about coverage, not row count.** A TOWT design has a column per hour-of-week
    bin, so a bin observed once is a fitted level carrying no information. ``min_hours`` sets a
    floor on total length and ``min_obs_per_bin`` on each of the 168 bins; both must pass. (The
    50-observation guard inside ``fit_towt`` is far too weak to be the constraint here.)

    **Expect a band comparable to the daily method, not a tighter one.** Hourly residuals are
    strongly serially correlated -- rho around 0.85 is ordinary -- and the effective-sample-size
    correction bites hard: measured on a 20-week synthetic, n=3360 hours becomes n_eff=282 and the
    band goes from 1.6% at rho=0 to 9.7% at rho=0.85. More data at a finer interval does not buy
    proportionally more certainty, and a band that ignored this would be the overconfident one.

    ``exclude_non_routine`` screens at **day** level, not hour level: hourly residuals are
    heavier-tailed, and trimming individual hours on residual magnitude would bias CV(RMSE) down
    and so narrow the band -- the dishonest direction. Whole days are excluded or none.

    Reporting hours are checked against the baseline's (occupancy mode x temperature cell) support
    (:func:`camber.mandv.coverage.towt_coverage`); a severe extrapolation declines by default. TOWT
    holds its temperature response flat beyond the fitted range, so it is flagged but never
    widened.

    A baseline under ``min_hours``, missing hour-of-week bins, or with bins under
    ``min_obs_per_bin`` raises :class:`camber.mandv.sufficiency.InsufficientBaseline` (a
    ``ValueError``, message unchanged) whose ``.need`` says how much more data is needed, and a
    reporting period in hour-of-week bins the baseline never saw raises ``ValueError``.
    ``unseen="fallback"`` (0.105, #154; opt-in) accepts a baseline missing some bins (each bin
    present still needs ``min_obs_per_bin``) and predicts reporting hours in them by
    :meth:`~camber.mandv.towt.TOWTModel.predict`'s fallback rule; coverage grades those hours
    unsupported and the savings caveats count them. ``clip_negative=True`` (0.105, #155;
    opt-in) sets negative reporting projections to zero; the band stays on the unclipped
    projection and a caveat counts them.

    ``timezone`` (0.105, #158) places the hours on the site's clock, so a daylight-saving
    fall-back hour is two hours, not one counted twice (see
    :func:`~camber.mandv.intervalfit.hourly_energy_vs_temp`); without it duplicate stamps are
    averaged into one hour. Implausible temperatures are treated as missing. The savings caveats
    count what either step merged or dropped.

    **The baseline model** (0.113, opt-in). ``model="towt"`` (the default) is the CAMBER TOWT
    above. ``model="towt_rmv2"`` fits the LBNL RMV2.0 TOWT
    (:func:`camber.mandv.towt_rmv2.fit_towt_rmv2`, hour-of-week intervals), the recommended
    hourly baseline (docs/MANDV.md); ``units`` is the temperature unit it needs for its fixed
    knots (``"degF"`` or ``"degC"``), and ``n_temp_segments`` / ``occ_split`` do not apply to it.
    Its prediction averages local fits weighted toward the end of the baseline (see that
    function's horizon note). Its band uses the same G14 expression, counting the parameters of
    one local fit (the rank of the shared design): the ensemble has no single parameter count.
    Its local fits follow the baseline closely, so its baseline CV(RMSE), the G14 gate and the
    band are optimistic, and every result says so in a caveat (docs/MANDV.md, "Choosing an hourly
    baseline").
    ``clip_negative`` defaults to each model's own rule: off for ``"towt"``, and for
    ``"towt_rmv2"`` RMV2.0's clipping of every local prediction at zero.

    **RMV2.0's out-of-sample error** (0.114, #346). Its local fits follow the baseline closely,
    so its in-sample CV(RMSE) understates its prediction error (on BDG2, 2016 to 2017, about 0.7
    of its next-year error, against 0.9 for CAMBER's TOWT). Its band and the CV(RMSE) part of
    the G14 gate therefore use a blocked cross-validation: the baseline is cut into six
    contiguous blocks, each is predicted by a fit on the other five, and the CV(RMSE) and lag-1
    rho of those predictions (``baseline_cv_rmse_oos``, ``baseline_rho_oos``) replace the
    in-sample ones (a median 26.0% on BDG2, against 27.9% in the next year). R^2 and NMBE are
    still judged in sample: out of sample NMBE is the drift below, never near G14's 0.5%.
    ``baseline_cv_rmse`` stays the in-sample figure. CAMBER's TOWT keeps its in-sample
    statistics.

    **The band** (0.114, #346, opt-in). ``band="g14"`` (the default) is the G14 band above.
    ``band="drift"`` adds to it, in quadrature, ``t(k-1)`` times the standard deviation of the
    ``k`` held-out block totals' errors (actual minus predicted, over actual) times the
    projected baseline (``drift_uncertainty``; ``g14_uncertainty`` is the G14 part). A year
    ahead, a real building's error is mostly a change of level -- a schedule, a tenant, a
    failing control -- that hourly residuals do not show, and the G14 band leaves it out: on
    BDG2, with nothing installed, the 90% G14 band covered a zero saving about 20% of the time
    for either model, and the drift band 83 to 87%, at about ten times the width. It assumes
    the reporting period drifts as much as the baseline's blocks did, and it is for screening
    real portfolios before their non-routine events are known; a baseline adjusted for its
    non-routine events can use the G14 band.
    """
    if model not in HOURLY_MODELS:
        raise ValueError(f"model must be one of {HOURLY_MODELS}, got {model!r}")
    if band not in HOURLY_BANDS:
        raise ValueError(f"band must be one of {HOURLY_BANDS}, got {band!r}")
    if clip_negative is None:
        clip_negative = model == "towt_rmv2"

    def fit(energy, oat):
        if model == "towt_rmv2":
            return fit_towt_rmv2(energy, oat, units=units)
        return fit_towt(energy, oat, n_temp_segments=n_temp_segments, occ_split=occ_split)

    kw: dict[str, Any] = {"rate_is_energy_rate": rate_is_energy_rate, "timezone": timezone}
    base = hourly_energy_vs_temp(baseline_energy, baseline_temp, **kw)
    notes = _frame_caveats(base, "baseline")
    if len(base) < min_hours:
        raise InsufficientBaseline(
            f"need >= {min_hours} baseline hours, got {len(base)}",
            baseline_need("hourly", len(base), min_n=min_hours),
        )
    allow_missing = _check_unseen(unseen) == "fallback"
    _require_bin_coverage(base.index, min_obs_per_bin, allow_missing=allow_missing)

    excluded = 0
    if exclude_non_routine:
        m0 = fit(base["energy"], base["oat"])
        resid = base["energy"].to_numpy() - m0.predict(base.index, base["oat"].to_numpy())
        # screen whole days: an NRE is a day-level event (a shutdown, an occupancy change), and
        # trimming single hours on residual size would quietly narrow the uncertainty band
        daily = pd.Series(resid, index=base.index).groupby(base.index.normalize()).mean()
        bad_days = set(daily.index[outlier_mask(daily, cutoff=nre_z).to_numpy()])
        if bad_days:
            keep = ~pd.Index(base.index.normalize()).isin(bad_days)
            excluded = int(len(bad_days))
            base = base[keep]
            _require_bin_coverage(base.index, min_obs_per_bin, allow_missing=allow_missing)

    fitted = fit(base["energy"], base["oat"])
    cv_max = cv_rmse_max_for("hourly")
    yhat = _predict_fit(fitted, base.index, base["oat"].to_numpy(), clip_negative)
    st = fit_stats(
        base["energy"].to_numpy(), yhat, fitted.n_params, cv_rmse_max=cv_max, time_index=base.index
    )
    oos = _blocked_cv(base, fit, clip_negative) if model == "towt_rmv2" or band == "drift" else None
    cv_band, rho_band, accepted = st.cv_rmse, st.rho_lag1, bool(st.accept)
    if model == "towt_rmv2" and oos is not None:
        cv_band, rho_band = oos.cv_rmse, oos.rho
        # the CV(RMSE) part of the gate out of sample; R^2 and NMBE in sample, as for TOWT
        rest = fit_stats(base["energy"].to_numpy(), yhat, fitted.n_params, cv_rmse_max=math.inf)
        accepted = bool(rest.accept) and oos.cv_rmse <= cv_max

    rep = hourly_energy_vs_temp(reporting_energy, reporting_temp, **kw)
    notes += _frame_caveats(rep, "reporting")
    if rep.empty:
        raise ValueError("no usable reporting-period data")
    if not allow_missing and not fitted.covers(rep.index):
        raise ValueError(
            "the baseline does not cover the reporting period's hour-of-week schedule; "
            "projecting anyway would silently under-predict the baseline (see TOWTModel.predict)"
        )

    savings = avoided_energy_savings(
        TOWTAtIndex(fitted, rep.index, unseen=unseen, clip_negative=clip_negative),
        rep["oat"].to_numpy(),
        rep["energy"].to_numpy(),
        cv_rmse=cv_band,
        n_baseline=st.n,
        p_baseline=fitted.n_params,
        confidence=confidence,
        rho=rho_band,
        extrapolation=extrapolation,
    )
    g14_unc = savings.abs_uncertainty
    drift = _add_drift(savings, oos, confidence) if band == "drift" else None
    if len(fitted.bins) < 168:
        savings.caveats.append(
            f"the baseline covers {len(fitted.bins)} of 168 hour-of-week bins (unseen='fallback')"
        )
    if model == "towt_rmv2":
        savings.caveats.append(_RMV2_FIT_CAVEAT if oos is not None else _RMV2_NO_CV_CAVEAT)
    savings.caveats.extend(notes)

    return TOWTHourlyResult(
        baseline_cv_rmse=st.cv_rmse,
        baseline_nmbe=st.nmbe,
        baseline_r2=st.r2,
        baseline_n=st.n,
        baseline_p=fitted.n_params,
        n_tow_bins=int(len(fitted.bins)),
        occ_split=bool(fitted.split) if model == "towt" else fitted.occ_bins is not None,
        n_temp_segments=int(len(fitted.breakpoints) - 1),
        savings=savings,
        baseline_accepted=accepted,
        cv_rmse_max=cv_max,
        baseline_rho=st.rho_lag1,
        n_non_routine_days_excluded=excluded,
        model=fitted,
        baseline_model=model,
        band=band,
        baseline_cv_rmse_oos=None if oos is None else round(oos.cv_rmse, 4),
        baseline_rho_oos=None if oos is None or oos.rho is None else round(oos.rho, 4),
        n_cv_folds=0 if oos is None else len(oos.block_nmbe),
        g14_uncertainty=g14_unc,
        drift_uncertainty=drift,
    )


@dataclass(frozen=True)
class _BlockedCV:
    """The baseline's blocked out-of-sample error (0.114, #346)."""

    cv_rmse: float  # RMSE of the held-out predictions over their mean actual
    rho: float | None  # lag-1 autocorrelation of the held-out residuals
    block_nmbe: tuple  # per scored block: (actual - predicted) summed, over actual summed


def _blocked_cv(base: pd.DataFrame, fit, clip_negative: bool, k: int = _CV_FOLDS):
    """Cut ``base`` into ``k`` contiguous blocks of rows and predict each with ``fit`` on the
    rest; ``None`` when fewer than ``_CV_MIN_FOLDS`` blocks could be fitted and scored.

    Contiguous, not shuffled: hourly residuals are strongly autocorrelated, so a held-out hour
    between two training hours is nearly in sample. A block's hours of the week that its training
    rows never saw are predicted by the fallback rule (``unseen="fallback"``)."""
    n = len(base)
    y = base["energy"].to_numpy(dtype="float64")
    t = base["oat"].to_numpy(dtype="float64")
    pred = np.full(n, np.nan)
    nmbe = []
    edges = np.linspace(0, n, k + 1).astype(int)
    for a, b in zip(edges[:-1], edges[1:]):
        keep = np.ones(n, dtype=bool)
        keep[a:b] = False
        try:
            m = fit(base["energy"][keep], base["oat"][keep])
            p = np.asarray(
                m.predict(base.index[a:b], t[a:b], unseen="fallback", clip_negative=clip_negative),
                dtype="float64",
            )
        except (ValueError, np.linalg.LinAlgError):
            continue  # a block whose remainder cannot be fitted is not scored
        ok = np.isfinite(p) & np.isfinite(y[a:b])
        total = float(y[a:b][ok].sum())
        if not ok.any() or total == 0:
            continue
        pred[a:b] = p
        nmbe.append(float((y[a:b][ok] - p[ok]).sum() / total))
    ok = np.isfinite(pred) & np.isfinite(y)
    if len(nmbe) < _CV_MIN_FOLDS or not ok.any() or y[ok].mean() == 0:
        return None
    r = y[ok] - pred[ok]
    rho = lag1_autocorrelation(r, index=base.index[ok])
    return _BlockedCV(float(np.sqrt(np.mean(r * r)) / y[ok].mean()), rho, tuple(nmbe))


def _add_drift(savings: SavingsResult, oos, confidence: float) -> float | None:
    """Widen ``savings``'s band by the held-out block totals' spread (``band="drift"``, 0.114,
    #346); return that part (energy), or ``None`` when there is none to add."""
    if savings.declined or savings.avoided_energy is None or savings.baseline_projected is None:
        return None  # declined: no saving, so no band
    if oos is None:
        savings.abs_uncertainty = float("nan")
        savings.fractional_uncertainty = float("nan")
        savings.caveats.append(_DRIFT_NO_CV_CAVEAT)
        return None
    k = len(oos.block_nmbe)
    t = _t_value(savings.confidence, k - 1)
    drift = t * float(np.std(oos.block_nmbe, ddof=1)) * abs(float(savings.baseline_projected))
    g14 = savings.abs_uncertainty
    total = math.hypot(g14, drift) if g14 is not None and math.isfinite(g14) else float("nan")
    avoided = float(savings.avoided_energy)
    savings.abs_uncertainty = round(total, 2) if math.isfinite(total) else float("nan")
    savings.fractional_uncertainty = (
        round(total / abs(avoided), 4) if avoided and math.isfinite(total) else float("nan")
    )
    savings.caveats.append(_DRIFT_CAVEAT.format(df=k - 1, k=k))
    return round(drift, 2)


def _predict_fit(model, index, temp, clip_negative: bool) -> np.ndarray:
    """The baseline's prediction over its own hours, with the clipping its projection will use."""
    if getattr(model, "kind", None) == "towt_rmv2":
        return model.predict(index, temp, clip_negative=clip_negative)
    return model.predict(index, temp)


def _require_bin_coverage(index, min_obs_per_bin: int, *, allow_missing: bool = False) -> None:
    """Raise unless every hour-of-week bin present carries at least ``min_obs_per_bin`` samples
    (and, unless ``allow_missing``, all 168 bins are present)."""
    tow = hour_of_week(pd.DatetimeIndex(index))
    present, counts = np.unique(tow, return_counts=True)
    if len(present) < 168 and not allow_missing:
        raise InsufficientBaseline(
            f"baseline covers only {len(present)} of 168 hour-of-week bins; a TOWT baseline "
            "cannot project onto the hours it never saw",
            baseline_need("hourly", len(present), min_n=168, unit="hour-of-week bins"),
        )
    thin = int((counts < min_obs_per_bin).sum())
    if thin:
        # each further week of data adds one observation to every bin
        raise InsufficientBaseline(
            f"{thin} hour-of-week bin(s) have fewer than {min_obs_per_bin} observations; "
            "each bin is a fitted level, so a thinly-observed one carries no information",
            baseline_need(
                "hourly",
                int(counts.min()),
                min_n=min_obs_per_bin,
                unit="observations per hour-of-week bin",
                days_per_unit=7.0,
            ),
        )


# --------------------------------------------------------------------------- deprecated names
# The pre-0.105 names. Each returns exactly what its renamed function returns, as an instance of
# the old class (a subclass of the new one, so isinstance() checks against either name hold).


@deprecated(since="0.105", remove_in="1.0", use="camber.mandv.caltrack.DailyNMECResult")
class NMECResult(DailyNMECResult):
    """Deprecated name of :class:`DailyNMECResult`."""


@deprecated(since="0.105", remove_in="1.0", use="camber.mandv.caltrack.TOWTHourlyResult")
class HourlyNMECResult(TOWTHourlyResult):
    """Deprecated name of :class:`TOWTHourlyResult`."""


def _as_legacy(cls, res):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return cls(**{f.name: getattr(res, f.name) for f in fields(res)})


@deprecated(since="0.105", remove_in="1.0", use="camber.mandv.caltrack.daily_changepoint_savings")
def caltrack_savings(*args, **kwargs) -> DailyNMECResult:
    """Deprecated name of :func:`daily_changepoint_savings` (a daily change-point baseline, not
    CalTRACK Daily: see :func:`camber.mandv.caltrack_daily.caltrack_daily_savings`)."""
    return _as_legacy(NMECResult, daily_changepoint_savings(*args, **kwargs))


@deprecated(since="0.105", remove_in="1.0", use="camber.mandv.caltrack.towt_savings_hourly")
def caltrack_savings_hourly(*args, **kwargs) -> TOWTHourlyResult:
    """Deprecated name of :func:`towt_savings_hourly` (a pooled TOWT baseline, not CalTRACK
    Hourly: see :func:`camber.mandv.caltrack_hourly.caltrack_hourly_savings`)."""
    return _as_legacy(HourlyNMECResult, towt_savings_hourly(*args, **kwargs))


caltrack_savings.__signature__ = inspect.signature(daily_changepoint_savings)  # type: ignore[attr-defined]
caltrack_savings_hourly.__signature__ = inspect.signature(towt_savings_hourly)  # type: ignore[attr-defined]
