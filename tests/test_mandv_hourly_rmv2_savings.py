"""towt_savings_hourly(model="towt_rmv2") (0.113): the LBNL RMV2.0 TOWT as an opt-in hourly
savings baseline. Synthetic fixtures only; the default model is unchanged."""

import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from camber.mandv.caltrack import HOURLY_MODELS, towt_savings_hourly  # noqa: E402
from camber.mandv.towt import TOWTModel  # noqa: E402
from camber.mandv.towt_rmv2 import TOWTRMV2Model, fit_towt_rmv2  # noqa: E402


def _hourly(weeks=14, seed=0, start="2024-01-01"):
    idx = pd.date_range(start, periods=weeks * 7 * 24, freq="1h")
    rng = np.random.default_rng(seed)
    occ = (idx.dayofweek < 5) & (idx.hour >= 8) & (idx.hour < 18)
    t = 60 + 15 * np.sin((idx.hour - 9) / 24 * 2 * np.pi) + rng.normal(0, 1, len(idx))
    e = 10.0 + 20.0 * occ + np.clip(t - 68, 0, None) * 0.8 + rng.normal(0, 0.5, len(idx))
    return pd.Series(e, index=idx), pd.Series(t, index=idx)


def _split(e, t, weeks_base=10):
    cut = e.index[0] + pd.Timedelta(weeks=weeks_base)
    return e[e.index < cut], t[t.index < cut], e[e.index >= cut], t[t.index >= cut]


def test_default_model_is_unchanged():
    be, bt, re_, rt = _split(*_hourly())
    a = towt_savings_hourly(be, bt, re_, rt)
    b = towt_savings_hourly(be, bt, re_, rt, model="towt", clip_negative=False)
    assert isinstance(a.model, TOWTModel)
    assert a.baseline_model == "towt"
    assert a.as_dict() == b.as_dict()


def test_rmv2_model_fits_the_rmv2_towt_and_recovers_a_saving():
    be, bt, re_, rt = _split(*_hourly())
    res = towt_savings_hourly(be, bt, re_ * 0.9, rt, model="towt_rmv2")
    assert isinstance(res.model, TOWTRMV2Model)
    assert res.baseline_model == "towt_rmv2"
    assert res.as_dict()["baseline_model"] == "towt_rmv2"
    assert res.baseline_p == res.model.n_params > 0
    assert res.n_tow_bins == 168
    assert res.savings.savings_pct == pytest.approx(0.10, abs=0.01)
    assert np.isfinite(res.savings.fractional_uncertainty)


def test_rmv2_model_is_graded_for_extrapolation():
    """The fit records its (mode x temperature) support, so coverage is evaluated, not skipped."""
    be, bt, re_, rt = _split(*_hourly())
    res = towt_savings_hourly(be, bt, re_, rt, model="towt_rmv2")
    assert res.savings.coverage["tier"] == "in_range"
    hot = towt_savings_hourly(be, bt, re_, rt + 40.0, model="towt_rmv2")
    assert hot.savings.coverage["tier"] in ("moderate", "severe")


def test_rmv2_fit_record_and_n_params_survive_as_dict():
    e, t = _hourly(weeks=6)
    m = fit_towt_rmv2(e, t)
    back = TOWTRMV2Model.from_dict(m.as_dict())
    assert back.n_params == m.n_params > 0
    assert back._fit_record is not None
    np.testing.assert_allclose(
        back.predict(e.index, t.to_numpy()), m.predict(e.index, t.to_numpy())
    )


def test_rmv2_clips_by_default_and_can_be_told_not_to():
    be, bt, re_, rt = _split(*_hourly())
    clipped = towt_savings_hourly(be, bt, re_, rt, model="towt_rmv2")
    raw = towt_savings_hourly(be, bt, re_, rt, model="towt_rmv2", clip_negative=False)
    # a load well above zero never clips, so the two agree here
    assert clipped.savings.avoided_energy == pytest.approx(raw.savings.avoided_energy)


def test_rmv2_needs_units_for_celsius_data():
    e, t = _hourly()
    be, bt, re_, rt = _split(e, (t - 32) * 5 / 9)
    res = towt_savings_hourly(be, bt, re_, rt, model="towt_rmv2", units="degC")
    assert res.baseline_model == "towt_rmv2"
    assert res.model.units == "degC"


def test_unknown_model_is_refused():
    be, bt, re_, rt = _split(*_hourly())
    assert HOURLY_MODELS == ("towt", "towt_rmv2")
    with pytest.raises(ValueError, match="model must be one of"):
        towt_savings_hourly(be, bt, re_, rt, model="caltrack_hourly")


def test_rmv2_results_say_their_fit_statistics_are_optimistic():
    be, bt, re_, rt = _split(*_hourly())
    rmv2 = towt_savings_hourly(be, bt, re_, rt, model="towt_rmv2")
    towt = towt_savings_hourly(be, bt, re_, rt)
    assert any(c.startswith("RMV2.0 TOWT: its local fits") for c in rmv2.savings.caveats)
    assert not any("RMV2.0" in c for c in towt.savings.caveats)
