# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Unit tests for the household-cluster inference engine.

Run from the repository root: ``python -m unittest discover -s tests -t .``
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sliceaudit.inference import (  # noqa: E402
    cluster_bootstrap_ci,
    cluster_scores,
    cr1_test,
    cr2_components,
    cr2_test,
    holm,
    mcnemar_exact_sensitivity,
    sign_flip_screen,
    wild_cluster_bootstrap_family,
)


def _random_clustered(rng, G, max_size=6, q=0.3):
    sizes = rng.integers(1, max_size + 1, size=G)
    hh = np.repeat(np.arange(G), sizes)
    u = rng.random(hh.size)
    d = np.where(u < q / 2, -1, np.where(u > 1 - q / 2, 1, 0)).astype(float)
    return hh, d


def _matrix_cr2_reference(hh, d):
    """Textbook CR2 + Bell-McCaffrey/Imbens-Kolesar df with explicit N x N matrices.

    Written independently of the closed form: inverse square roots by eigendecomposition and
    df from the eigenvalues of G'G.
    """
    N = d.size
    X = np.ones((N, 1))
    XtX_inv = np.linalg.inv(X.T @ X)
    H = X @ XtX_inv @ X.T
    beta = XtX_inv @ X.T @ d
    e = d - (X @ beta)
    clusters = np.unique(hh)
    meat = 0.0
    Gmat = []
    IminusH = np.eye(N) - H
    for g in clusters:
        idx = np.flatnonzero(hh == g)
        Hgg = H[np.ix_(idx, idx)]
        w, V = np.linalg.eigh(np.eye(idx.size) - Hgg)
        A = V @ np.diag(w ** -0.5) @ V.T
        s = X[idx].T @ A @ e[idx]
        meat = meat + float(s @ s)
        col = IminusH[:, idx] @ A @ X[idx] @ XtX_inv[:, 0]
        Gmat.append(col)
    Gmat = np.column_stack(Gmat)
    var = float(XtX_inv[0, 0] ** 2 * meat)
    lam = np.linalg.eigvalsh(Gmat.T @ Gmat)
    df = lam.sum() ** 2 / np.sum(lam ** 2)
    return float(beta[0]), np.sqrt(var), df


class ClusterScoreTests(unittest.TestCase):
    def test_scores_sorted_and_summed(self):
        hh = np.array(["b", "a", "b", "c", "a"])
        d = np.array([1, -1, 0, -1, -1])
        cs = cluster_scores(hh, d)
        self.assertEqual(list(cs.household_ids), ["a", "b", "c"])
        np.testing.assert_array_equal(cs.U, [-2, 1, -1])
        np.testing.assert_array_equal(cs.n, [2, 2, 1])
        self.assertAlmostEqual(cs.delta, -2 / 5)

    def test_slice_mask_drops_households_outside_slice(self):
        hh = np.array([1, 1, 2, 3])
        d = np.array([1, -1, -1, 1])
        cs = cluster_scores(hh, d, np.array([True, False, True, False]))
        np.testing.assert_array_equal(cs.household_ids, [1, 2])
        np.testing.assert_array_equal(cs.n, [1, 1])

    def test_rejects_non_paired_values(self):
        with self.assertRaises(ValueError):
            cluster_scores([1, 2], [0.5, 1])


class CR1Tests(unittest.TestCase):
    def test_matches_hand_formula(self):
        U = np.array([-2.0, 1.0, -1.0, 0.0, -1.0])
        n = np.array([2.0, 2.0, 1.0, 3.0, 1.0])
        G, N = 5, 9
        delta = U.sum() / N
        V = G / (G - 1) * np.sum((U - delta * n) ** 2) / N ** 2
        res = cr1_test(U, n)
        self.assertAlmostEqual(res.delta, delta)
        self.assertAlmostEqual(res.se, np.sqrt(V))
        self.assertAlmostEqual(res.p, stats.t.cdf(delta / np.sqrt(V), G - 1))
        self.assertEqual(res.df, G - 1)

    def test_zero_size_households_are_not_clusters(self):
        U = np.array([-1.0, 0.0, 1.0, -1.0])
        n = np.array([1.0, 0.0, 2.0, 1.0])
        self.assertEqual(cr1_test(U, n).G, 3)
        self.assertAlmostEqual(cr1_test(U, n).p, cr1_test(U[n > 0], n[n > 0]).p)

    def test_degenerate_cases_are_conservative(self):
        self.assertTrue(cr1_test([-1.0], [1.0]).degenerate)
        res = cr1_test([0.0, 0.0, 0.0], [1.0, 2.0, 1.0])
        self.assertTrue(res.degenerate)
        self.assertEqual(res.p, 1.0)

    def test_independent_people_reduce_to_one_sample_t(self):
        # With singleton households CR1 equals the usual SE up to sqrt(N/(N-1)) factors.
        rng = np.random.default_rng(1)
        d = rng.choice([-1.0, 0.0, 1.0], size=400, p=[0.1, 0.8, 0.1])
        res = cr1_test(d, np.ones_like(d))
        self.assertAlmostEqual(res.se, d.std(ddof=1) / np.sqrt(d.size), places=12)


class CR2Tests(unittest.TestCase):
    def test_closed_form_matches_matrix_reference(self):
        rng = np.random.default_rng(20261130)
        for trial in range(25):
            G = int(rng.integers(4, 40))
            hh, d = _random_clustered(rng, G, max_size=int(rng.integers(1, 8)))
            if np.all(d == d[0]):
                continue
            cs = cluster_scores(hh, d)
            res = cr2_test(cs.U, cs.n)
            beta, se, df = _matrix_cr2_reference(hh, d)
            self.assertAlmostEqual(res.delta, beta, places=12)
            self.assertAlmostEqual(res.se, se, places=12, msg=f"trial {trial}")
            self.assertAlmostEqual(res.df, df, places=8, msg=f"trial {trial}")

    def test_equal_sizes_give_g_minus_one_df(self):
        _, df = cr2_components(np.full(17, 3.0))
        self.assertAlmostEqual(df, 16.0, places=10)

    def test_unbiased_under_working_model(self):
        # E[V_CR2] = sigma^2 / N exactly when people are iid; check by averaging.
        rng = np.random.default_rng(3)
        n = rng.integers(1, 6, size=30).astype(float)
        hh = np.repeat(np.arange(30), n.astype(int))
        N = hh.size
        vals = []
        for _ in range(4000):
            y = rng.standard_normal(N)
            U = np.bincount(hh, weights=y)
            Delta = U.sum() / N
            scale, _ = cr2_components(n)
            vals.append(np.sum((U - Delta * n) ** 2 * scale) / N ** 2)
        self.assertAlmostEqual(np.mean(vals) * N, 1.0, delta=0.03)


class WildClusterBootstrapTests(unittest.TestCase):
    def test_deterministic_given_seed(self):
        rng = np.random.default_rng(5)
        hh, d = _random_clustered(rng, 60)
        cs = cluster_scores(hh, d)
        a = wild_cluster_bootstrap_family(cs.U, cs.n, 999, np.random.default_rng(11))[0].p
        b = wild_cluster_bootstrap_family(cs.U, cs.n, 999, np.random.default_rng(11))[0].p
        self.assertEqual(a, b)

    def test_family_columns_match_single_runs_with_same_weights(self):
        rng = np.random.default_rng(7)
        hh, d = _random_clustered(rng, 80)
        G = 80
        m1 = rng.random(hh.size) < 0.5
        m2 = rng.random(hh.size) < 0.4
        U = np.column_stack([np.bincount(hh, weights=d * m, minlength=G) for m in (m1, m2)])
        n = np.column_stack([np.bincount(hh, weights=m.astype(float), minlength=G)
                             for m in (m1, m2)])
        fam = wild_cluster_bootstrap_family(U, n, 2048, np.random.default_rng(9))
        single = wild_cluster_bootstrap_family(U[:, :1], n[:, :1], 2048,
                                               np.random.default_rng(9))
        self.assertEqual(fam[0].p, single[0].p)

    def test_matches_brute_force_replicates(self):
        rng = np.random.default_rng(13)
        hh, d = _random_clustered(rng, 25)
        cs = cluster_scores(hh, d)
        B = 300
        res = wild_cluster_bootstrap_family(cs.U, cs.n, B, np.random.default_rng(17))[0]
        weights = np.random.default_rng(17).integers(0, 2, size=(B, cs.G), dtype=np.int8)
        weights = weights.astype(float) * 2 - 1
        t_obs = cr1_test(cs.U, cs.n).t
        tstars = [cr1_test(w * cs.U, cs.n).t for w in weights]
        expected = (1 + sum(t <= t_obs for t in tstars)) / (B + 1)
        self.assertAlmostEqual(res.p, expected)

    def test_exact_ties_count_against_rejection(self):
        # Three households carry all the signal, so only 2^3 = 8 distinct replicates exist and
        # the all-plus pattern (probability 1/8) reproduces t_obs exactly in exact arithmetic.
        # Before the tie tolerance, rounding in the expanded sums put that tie on the wrong
        # side and this case returned p = 0.0005 instead of about 1/8.
        U = np.array([-2.0, 0.0, -1.0, 0.0, -1.0])
        n = np.array([2.0, 4.0, 3.0, 1.0, 4.0])
        cons = wild_cluster_bootstrap_family(U, n, 4000, np.random.default_rng(1))[0].p
        strict = wild_cluster_bootstrap_family(U, n, 4000, np.random.default_rng(1),
                                               tie_rule="strict")[0].p
        self.assertAlmostEqual(cons, 1 / 8, delta=0.02)
        self.assertAlmostEqual(strict, 1 / 4001)

    def test_p_value_bounds(self):
        rng = np.random.default_rng(19)
        hh, d = _random_clustered(rng, 40)
        cs = cluster_scores(hh, d)
        p = wild_cluster_bootstrap_family(cs.U, cs.n, 99, np.random.default_rng(1))[0].p
        self.assertGreaterEqual(p, 1 / 100)
        self.assertLessEqual(p, 1.0)

    def test_degenerate_slice_gets_p_one(self):
        U = np.zeros((10, 1))
        n = np.ones((10, 1))
        res = wild_cluster_bootstrap_family(U, n, 99, np.random.default_rng(0))[0]
        self.assertTrue(res.degenerate)
        self.assertEqual(res.p, 1.0)

    def test_strong_regression_is_detected(self):
        rng = np.random.default_rng(23)
        sizes = rng.integers(1, 4, size=200)
        hh = np.repeat(np.arange(200), sizes)
        d = rng.choice([-1.0, 0.0, 1.0], size=hh.size, p=[0.25, 0.7, 0.05])
        cs = cluster_scores(hh, d)
        res = wild_cluster_bootstrap_family(cs.U, cs.n, 999, np.random.default_rng(2))[0]
        self.assertLess(res.p, 0.01)


class IntervalTests(unittest.TestCase):
    def test_bootstrap_interval_contains_estimate(self):
        rng = np.random.default_rng(29)
        hh, d = _random_clustered(rng, 100)
        cs = cluster_scores(hh, d)
        ci = cluster_bootstrap_ci(cs.U, cs.n, 999, np.random.default_rng(1))
        self.assertLess(ci["lower"], cs.delta)
        self.assertGreater(ci["upper"], cs.delta)

    def test_bootstrap_is_deterministic(self):
        U = np.array([1.0, -1.0, 0.0, -2.0, 1.0])
        n = np.array([1.0, 2.0, 1.0, 3.0, 2.0])
        a = cluster_bootstrap_ci(U, n, 199, np.random.default_rng(4))
        b = cluster_bootstrap_ci(U, n, 199, np.random.default_rng(4))
        self.assertEqual(a, b)


class HolmTests(unittest.TestCase):
    def test_known_example(self):
        adj, rej = holm([0.01, 0.04, 0.03, 0.005], 0.05)
        np.testing.assert_allclose(adj, [0.03, 0.06, 0.06, 0.02])
        np.testing.assert_array_equal(rej, [True, False, False, True])

    def test_monotone_and_capped(self):
        adj, _ = holm([0.9, 0.8, 0.7], 0.05)
        np.testing.assert_allclose(adj, [1.0, 1.0, 1.0])

    def test_empty_family(self):
        adj, rej = holm([], 0.05)
        self.assertEqual(adj.size, 0)
        self.assertEqual(rej.size, 0)


class SensitivityTests(unittest.TestCase):
    def test_mcnemar_is_labelled_sensitivity(self):
        out = mcnemar_exact_sensitivity(np.array([-1, -1, -1, 0, 1]))
        self.assertEqual(out["broken"], 3)
        self.assertEqual(out["corrected"], 1)
        self.assertEqual(out["label"], "sensitivity_only_not_confirmatory")

    def test_sign_flip_screen_is_context_only(self):
        out = sign_flip_screen(np.array([-1.0, -2.0, 0.0, 1.0]), np.ones(4), 199,
                               np.random.default_rng(0))
        self.assertEqual(out["label"], "context_only_not_confirmatory")
        self.assertTrue(0 < out["p_one_sided"] <= 1)


if __name__ == "__main__":
    unittest.main()
