"""Fitting an equation to the readings in a stretch of a run (Analysis section). No Qt here.

``fit`` fits one of MODELS to mass against time, ``flow_stats`` sums up the smoothed flow over
the stretch, ``find_steady`` suggests the longest stretch where the flow holds steady, and
``deviation`` compares a flow with the Flow set token. Times are minutes, and t in an equation
counts from the start of the stretch.
"""

import ast
import math
import re
from collections import deque
from dataclasses import dataclass

import numpy as np
from scipy import optimize, stats

LINEAR = "Linear"
CURVE = "Curve (quadratic)"
APPROACH = "Approach to steady flow"
CUSTOM = "Custom equation"
MODELS = (LINEAR, CURVE, APPROACH, CUSTOM)

EQUATIONS = {
    LINEAR: "m = a + b·t",
    CURVE: "m = a + b·t + c·t²",
    APPROACH: "m = m0 + Q·(t − τ·(1 − e^(−t/τ)))",
}
# What a model's "flow" is.
FLOW_MEANING = {
    LINEAR: "slope",
    CURVE: "mean slope",
    APPROACH: "steady flow Q",
    CUSTOM: "mean slope",
}
MODEL_TIPS = {
    LINEAR: "A straight line: the flow is its slope. For a steady flow.",
    CURVE: "A parabola, for a flow that speeds up or slows down evenly: the flow is its mean slope.",
    APPROACH: "Flow that rises to a steady value Q with time constant τ, as after starting the pump: "
    "the flow is Q.",
    CUSTOM: "Your own equation in t (minutes from the start of the stretch): every other name is a "
    "parameter to fit.",
}

FUNCTIONS = {
    "exp": np.exp,
    "log": np.log,
    "ln": np.log,
    "log10": np.log10,
    "sqrt": np.sqrt,
    "abs": np.abs,
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "tanh": np.tanh,
}
CONSTANTS = {"pi": math.pi, "e": math.e}
MAX_PARAMS = 8
_OPERATORS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.UAdd, ast.USub)


class FitError(ValueError):
    """A fit that can't be done, in words for the person fitting."""


@dataclass
class FitResult:
    model: str
    equation: str
    params: list  # (name, value, standard error), in the equation's order
    r2: float
    rmse: float
    flow: float  # mass per minute: what FLOW_MEANING says
    curve: np.ndarray  # the fitted mass at each reading

    @property
    def flow_meaning(self):
        return FLOW_MEANING[self.model]

    def params_text(self):
        parts = []
        for name, value, err in self.params:
            if err is not None and np.isfinite(err):
                parts.append(f"{name} = {value:.6g} ± {err:.2g}")
            else:
                parts.append(f"{name} = {value:.6g}")
        return ", ".join(parts)


# --- custom equations --------------------------------------------------------------------------


class _Floats(ast.NodeTransformer):
    """Whole numbers become floats, so 9**9**9 overflows at once instead of running for ever."""

    def visit_Constant(self, node):
        if isinstance(node.value, int) and not isinstance(node.value, bool):
            return ast.copy_location(ast.Constant(float(node.value)), node)
        return node


def compile_equation(text):
    """A typed equation in t, read safely (numbers, + − × ÷ ^, the FUNCTIONS, pi and e; any
    other name is a parameter). Returns (function(t, *params), parameter names)."""
    src = (text or "").strip()
    if "=" in src:  # "m = a + b*t"
        src = src.split("=", 1)[1].strip()
    for typed, python in (("^", "**"), ("·", "*"), ("×", "*"), ("−", "-"), ("÷", "/")):
        src = src.replace(typed, python)
    if not src:
        raise FitError("Type an equation in t, for example a + b*t + c*exp(-t/d).")
    if len(src) > 300:
        raise FitError("That equation is too long (300 characters at most).")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as e:
        raise FitError(f"Can't read that equation ({e.msg}).") from None

    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Expression, ast.Load, *_OPERATORS)):
            continue
        if isinstance(node, ast.BinOp) and isinstance(node.op, _OPERATORS):
            continue
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, _OPERATORS):
            continue
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            continue
        if isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Name)
                and node.func.id in FUNCTIONS
                and len(node.args) == 1
                and not node.keywords
            ):
                continue
            raise FitError("Functions allowed: " + ", ".join(FUNCTIONS) + " (one number each).")
        if isinstance(node, ast.Name):
            if node.id in FUNCTIONS:
                if id(node) in called:
                    continue
                raise FitError(f"{node.id} is a function: write {node.id}(...).")
            if node.id == "t" or node.id in CONSTANTS:
                continue
            if node.id.startswith("_"):
                raise FitError(f"{node.id} can't be a parameter name.")
            found.append((node.col_offset, node.id))
            continue
        raise FitError("Equations can use numbers, t, parameters, + − * / ^ and the functions only.")

    names = []
    for _, name in sorted(found):
        if name not in names:
            names.append(name)
    if not names:
        raise FitError("The equation needs at least one parameter to fit, for example a + b*t.")
    if len(names) > MAX_PARAMS:
        raise FitError(f"At most {MAX_PARAMS} parameters ({len(names)} found: {', '.join(names)}).")

    code = compile(ast.fix_missing_locations(_Floats().visit(tree)), "<equation>", "eval")
    base = {"__builtins__": {}, **FUNCTIONS, **CONSTANTS}

    def func(t, *params):
        env = dict(base, t=t)
        env.update(zip(names, (np.float64(p) for p in params), strict=True))
        with np.errstate(all="ignore"):
            y = eval(code, env)  # noqa: S307 - the tree was checked above: no names but these
        return np.broadcast_to(np.asarray(y, dtype=float), np.shape(t)).astype(float)

    return func, names


# --- fitting ------------------------------------------------------------------------------------


def _goodness(m, curve):
    resid = m - curve
    ss_res = float(np.sum(resid**2))
    ss_tot = float(np.sum((m - m.mean()) ** 2))
    if ss_tot > 0:
        r2 = 1.0 - ss_res / ss_tot
    else:
        r2 = 1.0 if ss_res == 0 else 0.0
    return r2, math.sqrt(ss_res / len(m))


def _errors(cov, n):
    try:
        errs = np.sqrt(np.diag(cov))
    except (TypeError, ValueError):
        return [None] * n
    return [float(e) if np.isfinite(e) else None for e in errs]


def fit(model, t, m, custom=""):
    """Fit ``model`` to mass ``m`` (any unit) against time ``t`` (minutes)."""
    t = np.asarray(t, dtype=float)
    m = np.asarray(m, dtype=float)
    ok = np.isfinite(t) & np.isfinite(m)
    t, m = t[ok], m[ok]
    if len(t) < 2:
        raise FitError("Fewer than 2 readings to fit.")
    tt = t - t[0]
    span = float(tt[-1])
    if span <= 0:
        raise FitError("The readings to fit all have the same time.")

    try:
        if model == LINEAR:
            r = stats.linregress(tt, m)
            params = [
                ("a", float(r.intercept), float(r.intercept_stderr)),
                ("b", float(r.slope), float(r.stderr)),
            ]
            curve = r.intercept + r.slope * tt
            flow = float(r.slope)
            equation = EQUATIONS[LINEAR]
        elif model == CURVE:
            if len(t) < 3:
                raise FitError("A curve needs at least 3 readings.")
            try:
                coef, cov = np.polyfit(tt, m, 2, cov=True)
                errs = _errors(cov, 3)
            except (ValueError, np.linalg.LinAlgError):  # too few readings for the error estimate
                coef, errs = np.polyfit(tt, m, 2), [None] * 3
            c, b, a = (float(x) for x in coef)
            params = [("a", a, errs[2]), ("b", b, errs[1]), ("c", c, errs[0])]
            curve = a + b * tt + c * tt**2
            flow = b + c * span  # the slope b + 2ct, averaged over the stretch
            equation = EQUATIONS[CURVE]
        elif model == APPROACH:
            if len(t) < 4:
                raise FitError("Approach to steady flow needs at least 4 readings.")

            def approach(x, m0, q, tau):
                return m0 + q * (x - tau * (1.0 - np.exp(-x / tau)))

            half = tt >= span / 2
            q0 = float(np.polyfit(tt[half], m[half], 1)[0]) if half.sum() >= 2 else (m[-1] - m[0]) / span
            p, cov = optimize.curve_fit(
                approach,
                tt,
                m,
                p0=[float(m[0]), q0, span / 5],
                bounds=([-np.inf, -np.inf, span * 1e-4], [np.inf, np.inf, span * 100]),
                maxfev=20000,
            )
            errs = _errors(cov, 3)
            params = [("m0", float(p[0]), errs[0]), ("Q", float(p[1]), errs[1]), ("τ", float(p[2]), errs[2])]
            curve = approach(tt, *p)
            flow = float(p[1])
            equation = EQUATIONS[APPROACH]
        elif model == CUSTOM:
            func, names = compile_equation(custom)
            if len(t) < len(names) + 1:
                raise FitError(f"{len(names)} parameters need at least {len(names) + 1} readings.")
            p, cov = optimize.curve_fit(func, tt, m, p0=np.ones(len(names)), maxfev=20000)
            errs = _errors(cov, len(names))
            params = [(n, float(v), e) for n, v, e in zip(names, p, errs, strict=True)]
            curve = func(tt, *p)
            ends = func(np.array([0.0, span]), *p)
            flow = float((ends[1] - ends[0]) / span)
            equation = "m = " + (custom.split("=", 1)[1] if "=" in custom else custom).strip()
        else:
            raise FitError(f"Unknown equation: {model}.")
    except FitError:
        raise
    except (RuntimeError, ValueError, TypeError, ArithmeticError, np.linalg.LinAlgError) as e:
        raise FitError(f"Couldn't fit {model.lower()} to these readings ({e}).") from None

    curve = np.asarray(curve, dtype=float)
    if not np.all(np.isfinite(curve)) or not np.isfinite(flow):
        raise FitError(f"Couldn't fit {model.lower()} to these readings (the curve isn't finite).")
    r2, rmse = _goodness(m, curve)
    return FitResult(model, equation, params, r2, rmse, flow, curve)


# --- the flow over a stretch, and Flow set --------------------------------------------------------


def flow_stats(t, m, flow):
    """The smoothed flow (the app's flow column, None where there is none) over a stretch,
    and the plain mass change per minute."""
    t = np.asarray(t, dtype=float)
    m = np.asarray(m, dtype=float)
    f = np.array([np.nan if v is None else v for v in flow], dtype=float)
    f = f[np.isfinite(f)]
    span = float(t[-1] - t[0]) if len(t) else 0.0
    out = {
        "readings": int(len(t)),
        "minutes": span,
        "mass_change": float(m[-1] - m[0]) if len(m) else float("nan"),
        "avg_flow": float((m[-1] - m[0]) / span) if span > 0 else float("nan"),
        "flow_n": int(len(f)),
        "flow_mean": float("nan"),
        "flow_sd": float("nan"),
        "flow_min": float("nan"),
        "flow_max": float("nan"),
    }
    if len(f):
        out.update(
            flow_mean=float(f.mean()),
            flow_sd=float(f.std(ddof=1)) if len(f) > 1 else 0.0,
            flow_min=float(f.min()),
            flow_max=float(f.max()),
        )
    return out


def parse_number(text):
    """The first number in a token value such as "0.80" or "0.80 mL/min" (None if none)."""
    match = re.search(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", text or "")
    return float(match.group()) if match else None


def deviation(flow, flow_set, density=1.0, unit="g"):
    """How far a mass flow (unit/min) is from Flow set (mL/min), in percent. None when it can't
    be said: no Flow set, a unit other than g, or a density that isn't a positive number."""
    if flow_set is None or flow_set <= 0 or not density or density <= 0 or unit != "g":
        return None
    if flow is None or not np.isfinite(flow):
        return None
    return (flow / density - flow_set) / flow_set * 100.0


# --- finding a steady stretch ---------------------------------------------------------------------


def find_steady(t, m, tol=0.05, min_minutes=2.0):
    """The longest stretch (start, end in minutes) where the flow stays within ±tol of its mean,
    for at least ``min_minutes``; None if there is none. The run is cut into short windows
    (at least 10 readings and min_minutes/4 long); each window's slope is the flow there."""
    t = np.asarray(t, dtype=float)
    m = np.asarray(m, dtype=float)
    ok = np.isfinite(t) & np.isfinite(m)
    t, m = t[ok], m[ok]
    if len(t) < 6 or t[-1] - t[0] < min_minutes or tol <= 0:
        return None
    dt = float(np.median(np.diff(t)))
    if dt <= 0:
        return None
    width = max(10 * dt, min_minutes / 4.0)
    starts = t[0] + width * np.arange(int((t[-1] - t[0]) // width) + 1)
    lo = np.searchsorted(t, starts, side="left")
    hi = np.searchsorted(t, starts + width, side="left")
    slopes = np.full(len(starts), np.nan)
    for k, (a, b) in enumerate(zip(lo, hi, strict=True)):
        if b - a >= 3:
            x = t[a:b] - t[a:b].mean()
            denom = float(np.dot(x, x))
            if denom > 0:
                slopes[k] = float(np.dot(x, m[a:b] - m[a:b].mean()) / denom)

    best = None  # (first window, last window)
    first, total = 0, 0.0
    highs, lows = deque(), deque()
    for j, s in enumerate(slopes):
        if not np.isfinite(s):
            first, total = j + 1, 0.0
            highs.clear()
            lows.clear()
            continue
        total += s
        while highs and slopes[highs[-1]] <= s:
            highs.pop()
        highs.append(j)
        while lows and slopes[lows[-1]] >= s:
            lows.pop()
        lows.append(j)
        while first <= j:
            mean = total / (j - first + 1)
            if (
                mean != 0
                and slopes[highs[0]] - mean <= tol * abs(mean)
                and mean - slopes[lows[0]] <= tol * abs(mean)
            ):
                break
            total -= slopes[first]
            first += 1
            while highs and highs[0] < first:
                highs.popleft()
            while lows and lows[0] < first:
                lows.popleft()
        if first <= j and (best is None or j - first >= best[1] - best[0]):
            best = (first, j)  # ties go to the later stretch: steady at the end of a check
    if best is None:
        return None
    start, end = float(t[lo[best[0]]]), float(t[hi[best[1]] - 1])
    if end - start < min_minutes * 0.999:
        return None
    return start, end
