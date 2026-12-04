# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Household-cluster inference for paired model-version comparisons.

Notation follows ``research/m0/PROTOCOL_REVISIONS.md`` section 2.

* ``d_i = 1[v2 correct] - 1[v1 correct]`` for person ``i``.
* For slice ``S`` and household ``g``: ``U_g = sum of d_i`` over people of ``g`` in ``S`` and
  ``n_g`` = number of people of ``g`` in ``S``. Only households with ``n_g > 0`` are clusters
  of the slice; ``G`` counts them.
* ``Delta_S = sum(U_g) / sum(n_g)`` (person-weighted mean paired difference).
* All tests are one-sided for ``H1: Delta_S < 0``.

Do not replace any of this by person-level counts passed to a binomial test: that assumes
people in a household are independent (``PROTOCOL_REVISIONS.md`` section 2, last paragraph).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

import numpy as np
from scipy import stats

# Fixed so that the wild-bootstrap weight stream does not depend on memory settings. Part of the
# RNG contract documented in ``wild_cluster_bootstrap_family``.
WCR_ROWS_PER_CHUNK = 1024
TIE_TOLERANCE = 1e-9


@dataclass(frozen=True)
class ClusterScores:
    """Per-household sufficient statistics for one slice, ordered by sorted household id."""

    household_ids: np.ndarray
    U: np.ndarray
    n: np.ndarray

    @property
    def G(self) -> int:
        return int(self.n.size)

    @property
    def N(self) -> int:
        return int(self.n.sum())

    @property
    def delta(self) -> float:
        return float(self.U.sum() / self.n.sum()) if self.n.size else float("nan")


@dataclass(frozen=True)
class TestResult:
    method: str
    delta: float
    se: float
    t: float
    df: float
    p: float
    G: int
    N: int
    degenerate: bool = False
    note: str = ""
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        out = {
            "method": self.method,
            "delta": self.delta,
            "se": self.se,
            "t": self.t,
            "df": self.df,
            "p": self.p,
            "G": self.G,
            "N": self.N,
            "degenerate": self.degenerate,
        }
        if self.note:
            out["note"] = self.note
        if self.extra:
            out.update(self.extra)
        return out


def cluster_scores(household_ids, d, in_slice=None) -> ClusterScores:
    """Aggregate person-level paired differences into household cluster scores.

    ``household_ids`` may be any sortable labels (for PUMS, ``SERIALNO`` strings). Households
    are returned in ascending sorted order, which is part of the RNG contract for every
    bootstrap below.
    """
    household_ids = np.asarray(household_ids)
    d = np.asarray(d, dtype=np.float64)
    if household_ids.shape != d.shape or d.ndim != 1:
        raise ValueError("household_ids and d must be 1-D arrays of equal length")
    if not np.all(np.isin(d, (-1.0, 0.0, 1.0))):
        raise ValueError("d must take values in {-1, 0, 1}")
    if in_slice is not None:
        in_slice = np.asarray(in_slice, dtype=bool)
        if in_slice.shape != d.shape:
            raise ValueError("in_slice must match d")
        household_ids = household_ids[in_slice]
        d = d[in_slice]
    uniq, inverse = np.unique(household_ids, return_inverse=True)
    U = np.bincount(inverse, weights=d, minlength=uniq.size)
    n = np.bincount(inverse, minlength=uniq.size).astype(np.float64)
    return ClusterScores(household_ids=uniq, U=U, n=n)


def _as_arrays(U, n) -> tuple[np.ndarray, np.ndarray]:
    U = np.asarray(U, dtype=np.float64)
    n = np.asarray(n, dtype=np.float64)
    if U.shape != n.shape or U.ndim != 1:
        raise ValueError("U and n must be 1-D arrays of equal length")
    keep = n > 0
    return U[keep], n[keep]


def _degenerate(method: str, U, n, note: str) -> TestResult:
    N = int(n.sum())
    delta = float(U.sum() / N) if N else float("nan")
    return TestResult(method, delta, float("nan"), float("nan"), float("nan"), 1.0, int(n.size), N,
                      degenerate=True, note=note)


def cr1_test(U, n) -> TestResult:
    """Prereg primary candidate: CR1 ratio-estimator sandwich, one-sided t with ``G - 1`` df.

    ``V = G/(G-1) * sum_g (U_g - Delta n_g)^2 / (sum_g n_g)^2``.
    A slice with fewer than two clusters or zero residual variance returns ``p = 1`` and
    ``degenerate = True`` (conservative; eligibility guards should exclude such slices).
    """
    U, n = _as_arrays(U, n)
    G = U.size
    if G < 2:
        return _degenerate("cr1", U, n, "fewer than two clusters")
    N = n.sum()
    delta = U.sum() / N
    r = U - delta * n
    rss = float(np.dot(r, r))
    if rss <= 0.0:
        return _degenerate("cr1", U, n, "zero residual variance")
    se = np.sqrt(G / (G - 1) * rss) / N
    t = delta / se
    df = G - 1
    p = float(stats.t.cdf(t, df))
    return TestResult("cr1", float(delta), float(se), float(t), float(df), p, G, int(N))


def cr2_components(n) -> tuple[np.ndarray, float]:
    """Return the CR2 scaling ``1 / (1 - n_g / N)`` and the Satterthwaite df.

    For the intercept-only regression of ``d_i`` on 1 with household clusters, the hat-matrix
    block is ``H_gg = J_{n_g} / N``. Its only non-unit eigenvalue is ``1 - n_g / N`` on the
    vector of ones, so the CR2 adjustment ``(I - H_gg)^{-1/2}`` multiplies the household score
    by ``1 / sqrt(1 - n_g / N)``.

    Degrees of freedom follow Bell and McCaffrey (2002) in the Imbens and Kolesar (2016) form,
    under the working model ``Omega = I``. With ``s_g = sqrt(1 - n_g / N)`` the G x G matrix
    ``M = G'G`` is ``diag(a) - c c'`` with ``a_g = n_g / (N^2 s_g^2)`` and
    ``c_g = n_g / (N^{3/2} s_g)``, so ``df = tr(M)^2 / tr(M^2)`` is available in O(G).
    ``tests/test_inference.py`` checks this against the explicit N x N matrix computation.
    """
    n = np.asarray(n, dtype=np.float64)
    N = n.sum()
    one_minus_h = 1.0 - n / N
    a = n / (N * N * one_minus_h)
    c2 = n * n / (N ** 3 * one_minus_h)
    tr_m = a.sum() - c2.sum()
    tr_m2 = float(np.dot(a, a) - 2.0 * np.dot(a, c2) + c2.sum() ** 2)
    df = tr_m * tr_m / tr_m2
    return 1.0 / one_minus_h, float(df)


def cr2_test(U, n) -> TestResult:
    """Bell-McCaffrey CR2 variance with Satterthwaite df; one-sided lower-tail t-test."""
    U, n = _as_arrays(U, n)
    G = U.size
    if G < 2:
        return _degenerate("cr2", U, n, "fewer than two clusters")
    N = n.sum()
    delta = U.sum() / N
    r = U - delta * n
    scale, df = cr2_components(n)
    rss = float(np.dot(r * r, scale))
    if rss <= 0.0:
        return _degenerate("cr2", U, n, "zero residual variance")
    se = np.sqrt(rss) / N
    t = delta / se
    p = float(stats.t.cdf(t, df))
    return TestResult("cr2", float(delta), float(se), float(t), float(df), p, G, int(N))


def _rademacher_chunks(rng: np.random.Generator, B: int, G: int):
    """Yield Rademacher weight blocks, ``WCR_ROWS_PER_CHUNK`` rows at a time, row-major."""
    done = 0
    while done < B:
        rows = min(WCR_ROWS_PER_CHUNK, B - done)
        bits = rng.integers(0, 2, size=(rows, G), dtype=np.int8)
        yield bits.astype(np.float64) * 2.0 - 1.0
        done += rows


def wild_cluster_bootstrap_family(U, n, B: int, rng: np.random.Generator,
                                  tie_rule: str = "conservative") -> list[TestResult]:
    """Null-restricted wild-cluster bootstrap-t for several slices with shared weights.

    ``U`` and ``n`` are ``G x K`` arrays over **all** households of the analysis sample (sorted by
    household id) and ``K`` slices; ``n[g, k] = 0`` means household ``g`` has nobody in slice
    ``k``. One Rademacher weight per household per replicate is shared by all slices, which is a
    valid joint bootstrap and makes the family cost one matrix product.

    Contract (proposed for freezing before G0):

    * Null imposition: ``H0: Delta_S = 0``, so the restricted cluster scores are ``U_g``
      themselves. Replicate scores are ``U*_g = w_g U_g`` with ``w_g`` Rademacher.
    * Studentization: each replicate is studentized with the same CR1 formula as the observed
      statistic, using unrestricted replicate residuals ``U*_g - Delta* n_g`` and
      ``G_k / (G_k - 1)`` where ``G_k`` counts households with ``n[g, k] > 0``.
    * p-value: ``(1 + #{t*_b <= t_obs}) / (B + 1)``; ties (within a relative tolerance of
      ``TIE_TOLERANCE``) count against rejection.
    * RNG: ``rng.integers(0, 2, size=(rows, G), dtype=int8)`` drawn in consecutive blocks of
      ``WCR_ROWS_PER_CHUNK`` rows, mapped to ``2 * bit - 1``.
    * A slice whose observed CR1 statistic is degenerate gets ``p = 1``.

    Ties matter: households with ``U_g = 0`` do not move under sign flips, so with sparse
    discordance many replicates reproduce ``t_obs`` exactly. ``tie_rule="strict"`` counts only
    ``t*_b < t_obs`` and exists solely to compare with packages that use that convention
    (``research/m0/simulation/crosscheck_wildboottest.py``); it is anti-conservative.
    """
    if tie_rule not in ("conservative", "strict"):
        raise ValueError("tie_rule must be 'conservative' or 'strict'")
    U = np.asarray(U, dtype=np.float64)
    n = np.asarray(n, dtype=np.float64)
    if U.ndim == 1:
        U = U[:, None]
        n = n[:, None]
    if U.shape != n.shape:
        raise ValueError("U and n must have the same shape")
    G_all, K = U.shape
    Gk = (n > 0).sum(axis=0).astype(np.float64)
    Nk = n.sum(axis=0)
    observed = [cr1_test(U[:, k], n[:, k]) for k in range(K)]
    live = np.array([not r.degenerate for r in observed])
    t_obs = np.array([r.t if not r.degenerate else np.nan for r in observed])

    counts = np.zeros(K)
    if live.any():
        Ul = U[:, live]
        nl = n[:, live]
        Un = Ul * nl
        sumU2 = (Ul * Ul).sum(axis=0)
        sumn2 = (nl * nl).sum(axis=0)
        N = Nk[live]
        factor = Gk[live] / (Gk[live] - 1.0)
        t_live = t_obs[live]
        stacked = np.hstack([Ul, Un])
        nlive = Ul.shape[1]
        acc = np.zeros(nlive)
        # Replicates that tie t_obs exactly in exact arithmetic can differ from it by rounding,
        # because t* is computed from expanded sums. Compare with a relative tolerance so that
        # such ties are classified by the tie rule, not by floating-point noise.
        tol = TIE_TOLERANCE * np.maximum(1.0, np.abs(t_live))
        for W in _rademacher_chunks(rng, B, G_all):
            prod = W @ stacked
            S1 = prod[:, :nlive]
            S2 = prod[:, nlive:]
            dstar = S1 / N
            rss = sumU2 - 2.0 * dstar * S2 + dstar * dstar * sumn2
            rss = np.maximum(rss, 0.0)
            se = np.sqrt(factor * rss) / N
            with np.errstate(divide="ignore", invalid="ignore"):
                tstar = np.where(se > 0, dstar / se, np.sign(dstar) * np.inf)
            # A replicate with dstar == 0 and se == 0 gives nan; count it as not extreme.
            if tie_rule == "conservative":
                acc += np.sum(tstar <= t_live + tol, axis=0)
            else:
                acc += np.sum(tstar < t_live - tol, axis=0)
        counts[live] = acc

    out = []
    for k, r in enumerate(observed):
        if r.degenerate:
            out.append(TestResult("wcr", r.delta, r.se, r.t, float("nan"), 1.0, r.G, r.N, True,
                                  r.note, {"B": B}))
            continue
        p = (1.0 + counts[k]) / (B + 1.0)
        out.append(TestResult("wcr", r.delta, r.se, r.t, float("nan"), float(p), r.G, r.N,
                              extra={"B": B}))
    return out


def cluster_bootstrap_ci(U, n, B: int, rng: np.random.Generator, level: float = 0.95) -> dict:
    """Household (pairs) cluster bootstrap percentile interval for ``Delta_S``.

    Whole households are resampled with replacement: replicate ``b`` draws ``G`` household
    positions with ``rng.integers(0, G, size=(B, G))`` over households sorted by id (one row per
    replicate). Each replicate keeps every person and both model outcomes of a drawn household.
    Quantiles use NumPy's default linear interpolation.
    """
    U, n = _as_arrays(U, n)
    G = U.size
    if G < 2:
        return {"lower": float("nan"), "upper": float("nan"), "B": B, "level": level,
                "degenerate": True}
    draws = rng.integers(0, G, size=(B, G))
    reps = U[draws].sum(axis=1) / n[draws].sum(axis=1)
    lo, hi = np.quantile(reps, [(1 - level) / 2, 1 - (1 - level) / 2])
    return {"lower": float(lo), "upper": float(hi), "B": B, "level": level, "degenerate": False}


def cr2_t_interval(U, n, level: float = 0.95) -> dict:
    """Two-sided CR2/Satterthwaite t interval (reported for comparison, not primary)."""
    res = cr2_test(U, n)
    if res.degenerate:
        return {"lower": float("nan"), "upper": float("nan"), "degenerate": True}
    q = stats.t.ppf(1 - (1 - level) / 2, res.df)
    return {"lower": res.delta - q * res.se, "upper": res.delta + q * res.se, "degenerate": False}


def holm(pvalues: Iterable[float], alpha: float = 0.05) -> tuple[np.ndarray, np.ndarray]:
    """Holm step-down. Returns ``(adjusted_p, reject)`` in the input order."""
    p = np.asarray(list(pvalues), dtype=np.float64)
    m = p.size
    if m == 0:
        return p, np.zeros(0, dtype=bool)
    order = np.argsort(p, kind="stable")
    adj_sorted = np.minimum(1.0, np.maximum.accumulate((m - np.arange(m)) * p[order]))
    adjusted = np.empty(m)
    adjusted[order] = adj_sorted
    return adjusted, adjusted <= alpha


def mcnemar_exact_sensitivity(d) -> dict:
    """Person-level exact McNemar, one-sided. Sensitivity only, never confirmatory.

    It treats people as independent, which the protocol does not assume.
    """
    d = np.asarray(d)
    corrected = int((d == 1).sum())
    broken = int((d == -1).sum())
    D = corrected + broken
    p = float(stats.binomtest(corrected, D, 0.5, alternative="less").pvalue) if D else 1.0
    return {"corrected": corrected, "broken": broken, "discordant": D, "p_one_sided": p,
            "label": "sensitivity_only_not_confirmatory"}


def sign_flip_screen(U, n, draws: int, rng: np.random.Generator) -> dict:
    """Household-level sign-flip screen of ``Delta_S`` (context only, not confirmatory).

    Null: household scores ``U_g`` are symmetric about zero. Statistic: ``sum(U_g)``. Lower-tail
    p-value with the plus-one correction.
    """
    U, n = _as_arrays(U, n)
    obs = U.sum()
    flips = rng.integers(0, 2, size=(draws, U.size), dtype=np.int8).astype(np.float64) * 2 - 1
    reps = flips @ U
    p = (1.0 + float(np.sum(reps <= obs))) / (draws + 1.0)
    return {"statistic": float(obs), "p_one_sided": p, "draws": draws,
            "label": "context_only_not_confirmatory"}
