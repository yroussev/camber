"""towt_savings_hourly (0.114, #346): RMV2.0's band and G14 gate on its blocked out-of-sample error,
and the opt-in drift band (``band="drift"``) for both hourly models. Synthetic fixtures only."""

import math
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from camber.mandv.caltrack import (  # noqa: E402
    _CV_FOLDS,
    HOURLY_BANDS,
    _blocked_cv,
    towt_savings_hourly,
)
from camber.mandv.stats import _t_value  # noqa: E402
from camber.mandv.towt import fit_towt  # noqa: E402


def _hourly(weeks=24, seed=0, drift=0.0, start="2024-01-01"):
    """A weekday-occupied building; ``drift`` is a level change per week (a fraction of the
    occupied load), the kind of slow change hourly residuals do not show."""
    idx = pd.date_range(start, periods=weeks * 7 * 24, freq="1h")
    rng = np.random.default_rng(seed)
    occ = (idx.dayofweek < 5) & (idx.hour >= 8) & (idx.hour < 18)
    t = 60 + 15 * np.sin((idx.hour - 9) / 24 * 2 * np.pi) + rng.normal(0, 1, len(idx))
    week = (idx - idx[0]).days // 7
    level = 1.0 + drift * np.sin(week / 3.0)
    e = (10.0 + 20.0 * occ) * level + np.clip(t - 68, 0, None) * 0.8 + rng.normal(0, 0.5, len(idx))
    return pd.Series(e, index=idx), pd.Series(t, index=idx)


def _split(e, t, weeks_base=16):
    cut = e.index[0] + pd.Timedelta(weeks=weeks_base)
    return e[e.index < cut], t[t.index < cut], e[e.index >= cut], t[t.index >= cut]


def test_default_is_g14_and_the_towt_band_is_unchanged():
    be, bt, re_, rt = _split(*_hourly())
    res = towt_savings_hourly(be, bt, re_, rt)
    assert HOURLY_BANDS == ("g14", "drift")
    assert res.band == "g14"
    # CAMBER's TOWT under G14 computes no out-of-sample error: nothing about it changed
    assert res.baseline_cv_rmse_oos is None and res.n_cv_folds == 0
    assert res.drift_uncertainty is None
    assert res.g14_uncertainty == res.savings.abs_uncertainty


def test_rmv2_band_and_gate_use_its_out_of_sample_error():
    be, bt, re_, rt = _split(*_hourly(drift=0.15))
    res = towt_savings_hourly(be, bt, re_, rt, model="towt_rmv2")
    assert res.n_cv_folds == _CV_FOLDS
    # its local fits follow the drift in sample; held out, they cannot
    assert res.baseline_cv_rmse_oos > res.baseline_cv_rmse
    assert res.baseline_rho_oos is not None
    assert res.savings.rho == pytest.approx(res.baseline_rho_oos, abs=1e-4)
    assert any("out-of-sample CV(RMSE)" in c for c in res.savings.caveats)
    # the gate's CV(RMSE) part is the out-of-sample one
    cv_only = res.baseline_cv_rmse_oos <= res.cv_rmse_max
    assert res.baseline_accepted is False or cv_only


def test_rmv2_out_of_sample_band_is_wider_than_its_in_sample_one():
    from camber.mandv.stats import avoided_energy_savings
    from camber.mandv.towt import TOWTAtIndex

    be, bt, re_, rt = _split(*_hourly(drift=0.15))
    res = towt_savings_hourly(be, bt, re_, rt, model="towt_rmv2")
    at = TOWTAtIndex(res.model, re_.index, clip_negative=True)
    from camber.mandv.stats import fit_stats

    st = fit_stats(be.to_numpy(), res.model.predict(be.index, bt.to_numpy()), res.baseline_p,
                   time_index=be.index)  # fmt: skip
    insample = avoided_energy_savings(at, rt.to_numpy(), re_.to_numpy(), cv_rmse=st.cv_rmse,
                                      n_baseline=st.n, p_baseline=res.baseline_p,
                                      rho=st.rho_lag1)  # fmt: skip
    assert res.savings.abs_uncertainty > insample.abs_uncertainty


def test_drift_band_adds_the_block_spread_in_quadrature():
    be, bt, re_, rt = _split(*_hourly(drift=0.15))
    for model in ("towt", "towt_rmv2"):
        g = towt_savings_hourly(be, bt, re_ * 0.9, rt, model=model)
        d = towt_savings_hourly(be, bt, re_ * 0.9, rt, model=model, band="drift")
        assert d.band == "drift" and d.n_cv_folds == _CV_FOLDS
        assert d.savings.avoided_energy == g.savings.avoided_energy  # the saving is the same
        assert d.g14_uncertainty == g.savings.abs_uncertainty  # and so is the G14 part
        assert d.drift_uncertainty > 0
        assert d.savings.abs_uncertainty == pytest.approx(
            math.hypot(d.g14_uncertainty, d.drift_uncertainty), abs=0.02
        )
        frac = d.savings.abs_uncertainty / abs(d.savings.avoided_energy)
        assert d.savings.fractional_uncertainty == pytest.approx(frac, abs=1e-4)
        assert any("band='drift'" in c for c in d.savings.caveats)
        assert d.as_dict()["drift_uncertainty"] == d.drift_uncertainty


def test_drift_band_is_t_times_the_block_spread_times_the_baseline():
    be, bt, re_, rt = _split(*_hourly(drift=0.15))
    res = towt_savings_hourly(be, bt, re_, rt, band="drift")
    base = pd.DataFrame({"energy": be, "oat": bt})
    oos = _blocked_cv(base, lambda e, t: fit_towt(e, t), clip_negative=False)
    want = (
        _t_value(0.90, _CV_FOLDS - 1)
        * np.std(oos.block_nmbe, ddof=1)
        * abs(res.savings.baseline_projected)
    )
    assert res.drift_uncertainty == pytest.approx(want, rel=1e-3)


def test_more_drift_in_the_baseline_widens_the_drift_band():
    steady = towt_savings_hourly(*_split(*_hourly(drift=0.0)), band="drift")
    drifting = towt_savings_hourly(*_split(*_hourly(drift=0.2)), band="drift")
    assert drifting.drift_uncertainty > 3 * steady.drift_uncertainty


def test_blocked_cv_holds_out_contiguous_blocks():
    """Each block is predicted by a fit that never saw it: a level step confined to one block is
    an error there, not something the fit absorbed."""
    e, t = _hourly(weeks=18)
    e = e.copy()
    n = len(e)
    a, b = 2 * n // _CV_FOLDS, 3 * n // _CV_FOLDS
    e.iloc[a:b] += 20.0
    oos = _blocked_cv(pd.DataFrame({"energy": e, "oat": t}), fit_towt, clip_negative=False)
    assert len(oos.block_nmbe) == _CV_FOLDS
    # the held-out step is under-predicted; the other blocks, whose fits saw it, over-predicted
    assert oos.block_nmbe[2] > 0.3
    assert all(x < 0 for i, x in enumerate(oos.block_nmbe) if i != 2)


def test_blocked_cv_needs_three_scored_blocks():
    def fails(e, t):
        raise ValueError("cannot fit")

    e, t = _hourly(weeks=12)
    assert _blocked_cv(pd.DataFrame({"energy": e, "oat": t}), fails, clip_negative=False) is None


def test_no_out_of_sample_estimate_says_so(monkeypatch):
    import camber.mandv.caltrack as ct

    monkeypatch.setattr(ct, "_blocked_cv", lambda *a, **k: None)
    be, bt, re_, rt = _split(*_hourly())
    r = towt_savings_hourly(be, bt, re_, rt, model="towt_rmv2")
    assert r.baseline_cv_rmse_oos is None and r.n_cv_folds == 0
    assert any("could not be estimated" in c for c in r.savings.caveats)
    d = towt_savings_hourly(be, bt, re_, rt, band="drift")
    assert d.drift_uncertainty is None and not np.isfinite(d.savings.abs_uncertainty)
    assert any("no drift band" in c for c in d.savings.caveats)


def test_unknown_band_is_refused():
    be, bt, re_, rt = _split(*_hourly())
    with pytest.raises(ValueError, match="band must be one of"):
        towt_savings_hourly(be, bt, re_, rt, band="wide")
