# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Synthetic household-clustered paired-outcome generator for Simulation Gate cells.

Everything here is synthetic. Nothing reads ACS PUMS, Folktables, or model predictions.

Slice membership
    Latent ``z_ik = sqrt(rho_m) h_gk + sqrt(1 - rho_m) e_ik`` where the household part ``h_g``
    and the person part ``e_i`` are each equicorrelated normal vectors with correlation
    ``rho_o`` across slices. Person ``i`` is in slice ``k`` when ``z_ik > Phi^{-1}(1 - pi_k)``.
    Pairwise latent correlation is ``rho_o`` and ``rho_m`` is the household share.

Paired outcome
    Household probabilities of (broken, tie, corrected) are Dirichlet with mean
    ``(q/2, 1 - q, q/2)`` and concentration ``kappa = 1/ICC - 1``; this makes the household
    ICC of ``d`` equal ``ICC`` exactly in the absence of slice effects. A person first draws
    ``d0`` from the household probabilities. Slice effects then tilt the person: with
    probability ``|s_i|`` the outcome is replaced by ``sign(s_i)``, where
    ``s_i = sum_k beta_k 1[i in S_k]``. Household means are independent of membership, so
    ``E[d | i in S_j] = E[s_i | i in S_j] = sum_k beta_k P(S_k | S_j)`` and ``beta`` is solved
    exactly from bivariate-normal co-membership probabilities.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import stats

SIZE_PROFILES: dict[str, tuple[np.ndarray, np.ndarray]] = {
    "moderate": (np.arange(1, 7), np.array([0.25, 0.30, 0.17, 0.15, 0.08, 0.05])),
    "right_skewed": (np.arange(1, 13), np.array([0.30, 0.24, 0.13, 0.10, 0.07, 0.05, 0.04,
                                                0.03, 0.02, 0.01, 0.005, 0.005])),
    "balanced_2": (np.array([2]), np.array([1.0])),
}

DEFAULT_PREVALENCE = (0.45, 0.40, 0.35, 0.35, 0.30, 0.30)
NULL_EFFECTS = (0.0,) * 6
PARTIAL_A = (-0.02, 0.0, -0.02, 0.0, -0.02, 0.0)
PARTIAL_B = (0.0, -0.02, 0.0, -0.02, 0.0, -0.02)


@dataclass(frozen=True)
class Design:
    G: int
    icc: float = 0.15
    rho_o: float = 0.5
    rho_m: float = 0.5
    sizes: str = "moderate"
    q: float = 0.10
    prevalence: tuple = DEFAULT_PREVALENCE
    effects: dict = field(default_factory=lambda: {"S-A": NULL_EFFECTS, "S-B": NULL_EFFECTS})

    @property
    def K(self) -> int:
        return len(self.prevalence)


@dataclass
class Sample:
    household: np.ndarray  # household index per person, households are 0..G-1 (sorted)
    membership: np.ndarray  # N x K bool
    d: dict  # scenario -> int8 array of paired differences
    G: int


def co_membership(prevalence, rho: float) -> np.ndarray:
    """Matrix ``A[j, k] = P(S_k | S_j)`` under the Gaussian-copula membership model."""
    p = np.asarray(prevalence, dtype=np.float64)
    c = stats.norm.ppf(1.0 - p)
    K = p.size
    A = np.eye(K)
    if rho == 0.0:
        joint = np.outer(p, p)
    else:
        joint = np.empty((K, K))
        mvn = stats.multivariate_normal(mean=[0.0, 0.0], cov=[[1.0, rho], [rho, 1.0]])
        for j in range(K):
            for k in range(K):
                if j == k:
                    joint[j, k] = p[j]
                    continue
                # P(Z1 > c_j, Z2 > c_k) = P(-Z1 < -c_j, -Z2 < -c_k)
                joint[j, k] = mvn.cdf([-c[j], -c[k]])
    A = joint / p[:, None]
    np.fill_diagonal(A, 1.0)
    return A


def solve_tilts(prevalence, rho: float, targets) -> np.ndarray:
    A = co_membership(prevalence, rho)
    return np.linalg.solve(A, np.asarray(targets, dtype=np.float64))


class Generator:
    """Precomputes design constants and draws independent samples."""

    def __init__(self, design: Design):
        self.design = design
        self.sizes, self.size_p = SIZE_PROFILES[design.sizes]
        self.cut = stats.norm.ppf(1.0 - np.asarray(design.prevalence))
        self.beta = {s: solve_tilts(design.prevalence, design.rho_o, eff)
                     for s, eff in design.effects.items()}
        if not 0.0 < design.icc < 1.0:
            raise ValueError("icc must be in (0, 1)")
        self.kappa = 1.0 / design.icc - 1.0

    def _equicorrelated(self, rng, rows: int) -> np.ndarray:
        K, r = self.design.K, self.design.rho_o
        common = rng.standard_normal((rows, 1))
        own = rng.standard_normal((rows, K))
        return np.sqrt(r) * common + np.sqrt(1.0 - r) * own

    def draw(self, rng: np.random.Generator) -> Sample:
        des = self.design
        G = des.G
        hh_size = rng.choice(self.sizes, size=G, p=self.size_p)
        household = np.repeat(np.arange(G), hh_size)
        N = household.size
        z = (np.sqrt(des.rho_m) * self._equicorrelated(rng, G)[household]
             + np.sqrt(1.0 - des.rho_m) * self._equicorrelated(rng, N))
        membership = z > self.cut
        d = {}
        q = des.q
        alpha = self.kappa * np.array([q / 2.0, 1.0 - q, q / 2.0])
        for scenario in sorted(des.effects):
            probs = rng.dirichlet(alpha, size=G)[household]
            u = rng.random(N)
            d0 = np.where(u < probs[:, 0], -1, np.where(u >= 1.0 - probs[:, 2], 1, 0))
            s = membership.astype(np.float64) @ self.beta[scenario]
            if np.any(np.abs(s) > 1.0):
                raise ValueError("slice tilt outside [-1, 1]; effects too large for design")
            v = rng.random(N)
            d[scenario] = np.where(v < np.abs(s), np.sign(s), d0).astype(np.int8)
        return Sample(household=household, membership=membership, d=d, G=G)
