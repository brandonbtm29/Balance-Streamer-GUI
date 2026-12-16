"""The fitting engine behind the Analysis section (2.4): equations, flow over a stretch, Flow set,
and finding where the flow is steady."""

import numpy as np
import pytest

from balance_streamer import fitting
from balance_streamer.fitting import FitError


def _run(minutes=10.0, per_minute=60, start=3.0):
    return start + np.arange(int(minutes * per_minute) + 1) / per_minute


# --- the equations ----------------------------------------------------------------------------


def test_linear_fit_gives_the_slope_as_flow():
    t = _run()
    m = 250 + 0.8 * (t - t[0])
    r = fitting.fit(fitting.LINEAR, t, m)
    assert r.flow == pytest.approx(0.8)
    assert dict((n, v) for n, v, _ in r.params) == pytest.approx({"a": 250, "b": 0.8})
    assert r.r2 == pytest.approx(1.0)
    assert r.flow_meaning == "slope"


def test_curve_fit_gives_the_mean_slope():
    t = _run(minutes=8)
    tt = t - t[0]
    m = 100 + 0.5 * tt + 0.02 * tt**2
    r = fitting.fit(fitting.CURVE, t, m)
    values = {n: v for n, v, _ in r.params}
    assert values == pytest.approx({"a": 100, "b": 0.5, "c": 0.02})
    assert r.flow == pytest.approx(0.5 + 0.02 * 8)  # (m(8) - m(0)) / 8


def test_approach_to_steady_flow_finds_q_and_tau():
    rng = np.random.default_rng(1)
    t = _run(minutes=20, per_minute=30)
    tt = t - t[0]
    m = 50 + 0.8 * (tt - 2.5 * (1 - np.exp(-tt / 2.5))) + rng.normal(0, 0.002, len(t))
    r = fitting.fit(fitting.APPROACH, t, m)
    values = {n: v for n, v, _ in r.params}
    assert values["Q"] == pytest.approx(0.8, rel=0.01)
    assert values["τ"] == pytest.approx(2.5, rel=0.05)
    assert r.flow == pytest.approx(values["Q"])
    assert all(err is not None for _, _, err in r.params)


def test_custom_equation_with_named_parameters():
    t = _run(minutes=15, per_minute=20)
    tt = t - t[0]
    m = 10 + 0.7 * tt + 3 * np.exp(-tt / 4)
    r = fitting.fit(fitting.CUSTOM, t, m, custom="m = m0 + Q*t + A*exp(-t/k)")
    values = {n: v for n, v, _ in r.params}
    assert list(values) == ["m0", "Q", "A", "k"]  # in the order they're written
    assert values == pytest.approx({"m0": 10, "Q": 0.7, "A": 3, "k": 4}, rel=1e-3)
    assert r.equation == "m = m0 + Q*t + A*exp(-t/k)"
    assert r.flow == pytest.approx((m[-1] - m[0]) / 15, rel=1e-3)


def test_custom_equation_accepts_typed_maths_signs():
    t = _run(minutes=5, per_minute=10)
    tt = t - t[0]
    r = fitting.fit(fitting.CUSTOM, t, 2 + 0.1 * tt**2, custom="a + b·t^2")
    assert {n: v for n, v, _ in r.params} == pytest.approx({"a": 2, "b": 0.1})


@pytest.mark.parametrize(
    "text, words",
    [
        ("", "Type an equation"),
        ("a + (", "Can't read"),
        ("__import__('os').system('x')", "Functions allowed"),
        ("a.real + t", "only"),
        ("t[0] + a", "only"),
        ("t + 2", "at least one parameter"),
        ("exp * a", "is a function"),
        ("_x * t", "can't be a parameter"),
        ("a + b + c + d + f + g + h + i + j", "At most"),
        ("open(a)", "Functions allowed"),
        ("a if t else b", "only"),
        ("lambda: a", "only"),
    ],
)
def test_unsafe_or_unreadable_equations_are_refused(text, words):
    with pytest.raises(FitError, match=words):
        fitting.compile_equation(text)


def test_huge_powers_fail_quickly_instead_of_hanging():
    with pytest.raises(FitError):
        fitting.fit(fitting.CUSTOM, [0, 1, 2, 3], [0, 1, 2, 3], custom="a*t + 9**9**9")


def test_a_fit_that_cannot_work_says_so():
    with pytest.raises(FitError, match="Fewer than 2"):
        fitting.fit(fitting.LINEAR, [1.0], [2.0])
    with pytest.raises(FitError, match="same time"):
        fitting.fit(fitting.LINEAR, [1.0, 1.0], [2.0, 3.0])
    with pytest.raises(FitError, match="at least 3"):
        fitting.fit(fitting.CURVE, [0, 1], [0, 1])
    with pytest.raises(FitError, match="need at least"):
        fitting.fit(fitting.CUSTOM, [0, 1], [0, 1], custom="a + b*t + c*t^2")


def test_params_text_shows_errors_when_known():
    r = fitting.fit(fitting.LINEAR, [0, 1, 2, 3], [0, 1.1, 1.9, 3.05])
    assert r.params_text().startswith("a = ")
    assert "±" in r.params_text()


# --- the flow over a stretch, and Flow set ----------------------------------------------------


def test_flow_stats_over_a_stretch():
    s = fitting.flow_stats([0, 1, 2, 3], [10, 10.8, 11.6, 12.4], [None, 0.78, 0.8, 0.82])
    assert s["readings"] == 4 and s["flow_n"] == 3
    assert s["avg_flow"] == pytest.approx(0.8)
    assert s["flow_mean"] == pytest.approx(0.8)
    assert s["flow_sd"] == pytest.approx(0.02)
    assert (s["flow_min"], s["flow_max"]) == pytest.approx((0.78, 0.82))


def test_flow_stats_without_smoothed_flow():
    s = fitting.flow_stats([0, 1], [5, 6], [None, None])
    assert s["flow_n"] == 0 and np.isnan(s["flow_mean"])


@pytest.mark.parametrize(
    "text, value",
    [("0.80", 0.8), ("0.80 mL/min", 0.8), (".5", 0.5), ("1e-1", 0.1), ("", None), ("n/a", None)],
)
def test_flow_set_is_read_from_the_token(text, value):
    assert fitting.parse_number(text) == value


def test_deviation_from_flow_set():
    assert fitting.deviation(0.82, 0.80) == pytest.approx(2.5)
    assert fitting.deviation(0.82 * 0.997, 0.80, density=0.997) == pytest.approx(2.5)
    assert fitting.deviation(0.8, None) is None
    assert fitting.deviation(0.8, 0.8, unit="oz") is None
    assert fitting.deviation(0.8, 0.8, density=0) is None


# --- finding a steady stretch -----------------------------------------------------------------


def test_finds_the_steady_stretch_between_start_up_and_a_change():
    rng = np.random.default_rng(7)
    t = np.arange(0, 30, 1 / 60)  # 30 min at one reading a second
    flow = np.where(t < 5, 0.8 * t / 5, np.where(t < 22, 0.8, 1.2))  # ramp, steady, faster
    m = 200 + np.cumsum(flow) / 60 + rng.normal(0, 0.001, len(t))
    start, end = fitting.find_steady(t, m, tol=0.05, min_minutes=2)
    assert 4.5 <= start <= 6.5
    assert 21.0 <= end <= 22.5


def test_no_steady_stretch_in_a_steady_ramp():
    t = np.arange(0, 10, 1 / 60)
    m = 0.5 * t**2  # the flow keeps rising
    assert fitting.find_steady(t, m, tol=0.02, min_minutes=3) is None


def test_no_flow_is_not_steady_flow():
    t = np.arange(0, 10, 1 / 60)
    assert fitting.find_steady(t, np.full(len(t), 120.0)) is None


def test_too_short_a_run_for_a_steady_stretch():
    assert fitting.find_steady([0, 0.5, 1], [0, 0.4, 0.8], min_minutes=2) is None
