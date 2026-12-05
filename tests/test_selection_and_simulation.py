# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Tests for discovery selection, the commit firewall, and the synthetic generator."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sliceaudit.selection import (  # noqa: E402
    Candidate,
    commit_selection,
    confirm,
    discover,
    jaccard,
    next_attempt,
    rank_and_select,
    record_attempt,
)
from sliceaudit.simulation.dgp import (  # noqa: E402
    PARTIAL_A,
    PARTIAL_B,
    Design,
    Generator,
    co_membership,
    solve_tilts,
)
from sliceaudit.simulation.replay import ReplaySettings, coverage_once, replay_once  # noqa: E402
from research.m0.simulation.run_gate import replication_cluster_bootstrap_ci  # noqa: E402


class SelectionTests(unittest.TestCase):
    def test_jaccard(self):
        a = np.array([1, 1, 0, 0], bool)
        b = np.array([1, 0, 1, 0], bool)
        self.assertAlmostEqual(jaccard(a, b), 1 / 3)
        self.assertEqual(jaccard(np.zeros(3, bool), np.zeros(3, bool)), 0.0)

    def test_greedy_skips_overlapping_and_ineligible(self):
        masks = {
            "a": np.array([1, 1, 1, 1, 0, 0, 0, 0], bool),
            "b": np.array([1, 1, 1, 0, 0, 0, 0, 0], bool),  # Jaccard(a, b) = 0.75
            "c": np.array([0, 0, 0, 0, 1, 1, 1, 1], bool),
            "d": np.array([0, 0, 0, 0, 0, 0, 1, 1], bool),
        }
        cands = [
            Candidate("S-A", "a", 300, 50, -0.03, -3.0, True),
            Candidate("S-A", "b", 300, 50, -0.04, -2.5, True),
            Candidate("S-A", "c", 300, 50, -0.01, -1.0, True),
            Candidate("S-A", "d", 100, 50, -0.10, -9.0, False),
        ]
        chosen = rank_and_select(cands, masks, k=3, max_jaccard=0.5)
        self.assertEqual([c.slice for c in chosen], ["a", "c"])

    def test_k_limits_selection(self):
        masks = {s: np.eye(4, dtype=bool)[i] for i, s in enumerate("abcd")}
        cands = [Candidate("S-A", s, 300, 50, -0.01, -float(i), True) for i, s in
                 enumerate("abcd")]
        self.assertEqual(len(rank_and_select(cands, masks, k=2)), 2)


class FirewallTests(unittest.TestCase):
    def _sample(self, seed):
        gen = Generator(Design(G=400, effects={"S-A": PARTIAL_A, "S-B": PARTIAL_B}))
        return gen.draw(np.random.default_rng(seed))

    def test_commit_confirm_roundtrip_and_tamper_refusal(self):
        disc = self._sample(1)
        masks = {f"s{j}": disc.membership[:, j] for j in range(6)}
        sel = discover(disc.household, disc.d, masks, n_floor=150, k=3,
                       definitions={k: {"synthetic": k} for k in masks})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "selection.json"
            digest = commit_selection(sel, path)
            self.assertTrue((Path(tmp) / "selection.json.sha256").read_text().startswith(digest))
            conf = self._sample(2)
            cmasks = {f"s{j}": conf.membership[:, j] for j in range(6)}
            ev = confirm(path, digest, conf.household, conf.d, cmasks, method="cr1",
                         alpha=0.05, wcr_B=199, ci_B=199, seed=7)
            self.assertEqual(ev["family_size"], len(sel["selected"]))
            for t in ev["tests"]:
                self.assertIn("p_holm", t)
                self.assertEqual(t["mcnemar_person_level"]["label"],
                                 "sensitivity_only_not_confirmatory")
            json.dumps(ev)  # evidence record must be serialisable
            data = json.loads(path.read_text())
            data["k"] = 99
            path.write_text(json.dumps(data))
            with self.assertRaises(PermissionError):
                confirm(path, digest, conf.household, conf.d, cmasks, method="cr1",
                        alpha=0.05, seed=7)

    def test_attempt_ledger_spends_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "attempt_ledger.md"
            self.assertEqual(next_attempt(ledger), (1, 0.05))
            record_attempt(ledger, 1, "abc", "first")
            A, alpha = next_attempt(ledger)
            self.assertEqual(A, 2)
            self.assertAlmostEqual(alpha, 0.025)


class GeneratorTests(unittest.TestCase):
    def test_co_membership_independent_case(self):
        A = co_membership([0.3, 0.4], 0.0)
        np.testing.assert_allclose(A, [[1.0, 0.4], [0.3, 1.0]])

    def test_households_sorted_and_contiguous(self):
        s = Generator(Design(G=50)).draw(np.random.default_rng(0))
        self.assertTrue(np.all(np.diff(s.household) >= 0))
        self.assertEqual(len(np.unique(s.household)), 50)

    def test_deterministic(self):
        gen = Generator(Design(G=80))
        a = gen.draw(np.random.default_rng(3))
        b = gen.draw(np.random.default_rng(3))
        np.testing.assert_array_equal(a.d["S-A"], b.d["S-A"])
        np.testing.assert_array_equal(a.membership, b.membership)

    def test_marginal_slice_targets_and_prevalence(self):
        des = Design(G=60000, effects={"S-A": PARTIAL_A, "S-B": PARTIAL_B})
        s = Generator(des).draw(np.random.default_rng(11))
        prev = s.membership.mean(axis=0)
        np.testing.assert_allclose(prev, des.prevalence, atol=0.01)
        for scen, eff in des.effects.items():
            d = s.d[scen].astype(float)
            means = [d[s.membership[:, j]].mean() for j in range(6)]
            np.testing.assert_allclose(means, eff, atol=0.004)

    def test_household_icc_matches_target_under_null(self):
        des = Design(G=40000, icc=0.30, sizes="balanced_2")
        s = Generator(des).draw(np.random.default_rng(5))
        d = s.d["S-A"].astype(float).reshape(-1, 2)
        icc = np.corrcoef(d[:, 0], d[:, 1])[0, 1]
        self.assertAlmostEqual(icc, 0.30, delta=0.02)

    def test_tilts_solve_linear_system(self):
        beta = solve_tilts([0.4, 0.3], 0.5, [-0.02, 0.0])
        A = co_membership([0.4, 0.3], 0.5)
        np.testing.assert_allclose(A @ beta, [-0.02, 0.0], atol=1e-12)


class ReplicationBootstrapTests(unittest.TestCase):
    def _rows(self):
        return [
            {"rep": 0, "n_null": 3, "methods": {"wcr": {
                "null_raw_reject_alpha": 1, "null_raw_reject_alpha_over_6": 0}}},
            {"rep": 1, "n_null": 1, "methods": {"wcr": {
                "null_raw_reject_alpha": 0, "null_raw_reject_alpha_over_6": 0}}},
            {"rep": 2, "n_null": 0, "methods": {"wcr": {
                "null_raw_reject_alpha": 0, "null_raw_reject_alpha_over_6": 0}}},
        ]

    def test_bootstrap_is_deterministic_and_bounded(self):
        rows = self._rows()
        a = replication_cluster_bootstrap_ci(
            rows, "wcr", "null_raw_reject_alpha", draws=500, seed=17
        )
        b = replication_cluster_bootstrap_ci(
            rows, "wcr", "null_raw_reject_alpha", draws=500, seed=17
        )
        self.assertEqual(a, b)
        self.assertLessEqual(0.0, a[0])
        self.assertLessEqual(a[0], a[1])
        self.assertLessEqual(a[1], 1.0)

    def test_bootstrap_rejects_invalid_replication_counts(self):
        rows = self._rows()
        rows[0]["methods"]["wcr"]["null_raw_reject_alpha"] = 4
        with self.assertRaises(ValueError):
            replication_cluster_bootstrap_ci(
                rows, "wcr", "null_raw_reject_alpha", draws=100, seed=1
            )

    def test_bootstrap_handles_no_null_tests(self):
        rows = [{"rep": 0, "n_null": 0, "methods": {"wcr": {
            "null_raw_reject_alpha": 0, "null_raw_reject_alpha_over_6": 0}}}]
        lo, hi = replication_cluster_bootstrap_ci(
            rows, "wcr", "null_raw_reject_alpha", draws=100, seed=1
        )
        self.assertTrue(np.isnan(lo))
        self.assertTrue(np.isnan(hi))


class ReplayTests(unittest.TestCase):
    def test_replay_counts_are_consistent(self):
        gen = Generator(Design(G=300, effects={"S-A": PARTIAL_A, "S-B": PARTIAL_B}))
        settings = ReplaySettings(wcr_B=199, ci_B=199)
        for child in np.random.SeedSequence(2).spawn(5):
            out = replay_once(gen, settings, child)
            self.assertLessEqual(out["family_size"], 6)
            self.assertEqual(out["n_null"] + out["n_alt"], out["family_size"])
            for m in ("cr1", "cr2", "wcr"):
                c = out["methods"][m]
                self.assertLessEqual(c["null_raw_reject_alpha_over_6"], c["null_raw_reject_alpha"])
                self.assertLessEqual(c["alt_rejections"], out["n_alt"])

    def test_replay_is_deterministic(self):
        gen = Generator(Design(G=300))
        settings = ReplaySettings(wcr_B=199)
        seed = np.random.SeedSequence(8)
        self.assertEqual(replay_once(gen, settings, seed), replay_once(gen, settings, seed))

    def test_coverage_once(self):
        gen = Generator(Design(G=300, effects={"S-A": PARTIAL_A, "S-B": PARTIAL_B}))
        out = coverage_once(gen, ReplaySettings(ci_B=199), np.random.SeedSequence(4))
        self.assertEqual(len(out), 6)
        for v in out.values():
            if v["evaluated"]:
                self.assertEqual(v["boot_cover"] + v["boot_miss_low"] + v["boot_miss_high"], 1)


if __name__ == "__main__":
    unittest.main()
