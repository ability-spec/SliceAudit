# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""One repetition of the discovery -> selection -> confirmation replay, and coverage reps.

The replay calls the same engine functions as real use (``screen_candidates``,
``rank_and_select``, ``cr1_test``, ``cr2_test``, ``wild_cluster_bootstrap_family``, ``holm``,
``cluster_bootstrap_ci``). It never shares data between discovery and confirmation: they are
independent ``Generator.draw`` calls.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from sliceaudit.inference import (
    cluster_bootstrap_ci,
    cr1_test,
    cr2_t_interval,
    cr2_test,
    holm,
    wild_cluster_bootstrap_family,
)
from sliceaudit.selection import TECHNICAL_MIN_CLUSTERS, rank_and_select, screen_candidates
from sliceaudit.simulation.dgp import Design, Generator

METHODS = ("cr1", "cr2", "wcr")


@dataclass(frozen=True)
class ReplaySettings:
    n_floor: int = 200
    k: int = 3
    max_jaccard: float = 0.5
    alpha: float = 0.05
    wcr_B: int = 9999
    ci_B: int = 1999


def child_seeds(seed: np.random.SeedSequence, k: int) -> list[np.random.SeedSequence]:
    """Derive ``k`` children without mutating ``seed`` (``spawn`` is stateful)."""
    return [np.random.SeedSequence(seed.entropy, spawn_key=tuple(seed.spawn_key) + (i,))
            for i in range(k)]


def _slice_names(K: int) -> list[str]:
    return [f"s{j}" for j in range(K)]


def replay_once(gen: Generator, settings: ReplaySettings, seed: np.random.SeedSequence) -> dict:
    """Return per-method counts for one repetition."""
    des: Design = gen.design
    disc_seed, conf_seed, wcr_seed = child_seeds(seed, 3)
    names = _slice_names(des.K)

    # Discovery sample only.
    disc = gen.draw(np.random.default_rng(disc_seed))
    disc_masks = {nm: disc.membership[:, j] for j, nm in enumerate(names)}
    family = []  # (scenario, slice index)
    for scenario in sorted(des.effects):
        cands = screen_candidates(scenario, disc.household, disc.d[scenario], disc_masks,
                                  settings.n_floor)
        for c in rank_and_select(cands, disc_masks, settings.k, settings.max_jaccard):
            family.append((scenario, names.index(c.slice)))

    out = {"family_size": len(family), "methods": {}}
    if not family:
        for m in METHODS:
            out["methods"][m] = _empty_counts()
        out["n_null"] = 0
        out["n_alt"] = 0
        return out

    # Confirmation sample, drawn only after the family is fixed.
    conf = gen.draw(np.random.default_rng(conf_seed))
    return _confirm_family(des, settings, conf, family, wcr_seed, out)


def prespecified_once(gen: Generator, settings: ReplaySettings, seed: np.random.SeedSequence,
                      scenario: str = "S-A") -> dict:
    """Confirmation-only replay of a prespecified family: every slice of one scenario.

    Used for the supplementary cell N8b (see the deviation log in SIMULATION_GATE.md), where
    discovery selection at high power never selects a true-null slice.
    """
    des: Design = gen.design
    _, conf_seed, wcr_seed = child_seeds(seed, 3)
    family = [(scenario, j) for j in range(des.K)]
    conf = gen.draw(np.random.default_rng(conf_seed))
    return _confirm_family(des, settings, conf, family, wcr_seed,
                           {"family_size": len(family), "methods": {}})


def _confirm_family(des, settings, conf, family, wcr_seed, out) -> dict:
    G = conf.G
    U = np.empty((G, len(family)))
    n = np.empty((G, len(family)))
    is_null = np.empty(len(family), dtype=bool)
    for col, (scenario, j) in enumerate(family):
        mask = conf.membership[:, j]
        d = conf.d[scenario].astype(np.float64)
        U[:, col] = np.bincount(conf.household, weights=d * mask, minlength=G)
        n[:, col] = np.bincount(conf.household, weights=mask.astype(np.float64), minlength=G)
        is_null[col] = des.effects[scenario][j] == 0.0

    eligible = np.array([(n[:, c].sum() >= settings.n_floor)
                         and ((n[:, c] > 0).sum() >= TECHNICAL_MIN_CLUSTERS)
                         for c in range(len(family))])
    results = {
        "cr1": [cr1_test(U[:, c], n[:, c]) for c in range(len(family))],
        "cr2": [cr2_test(U[:, c], n[:, c]) for c in range(len(family))],
        "wcr": wild_cluster_bootstrap_family(U, n, settings.wcr_B,
                                             np.random.default_rng(wcr_seed)),
    }
    alpha = settings.alpha
    m_family = len(family)
    for m, res in results.items():
        p = np.where(eligible, [r.p for r in res], 1.0)
        degenerate = np.array([r.degenerate for r in res])
        _, reject = holm(p, alpha)
        out["methods"][m] = {
            "family_false_reject": int(np.any(reject & is_null)),
            "any_alt_reject": int(np.any(reject & ~is_null)),
            "alt_rejections": int(np.sum(reject & ~is_null)),
            "null_raw_reject_alpha": int(np.sum((p <= alpha) & is_null)),
            "null_raw_reject_alpha_over_6": int(np.sum((p <= alpha / 6) & is_null)),
            "degenerate": int(np.sum(degenerate & eligible)),
        }
    out["n_null"] = int(is_null.sum())
    out["n_alt"] = int((~is_null).sum())
    out["n_ineligible_at_confirmation"] = int((~eligible).sum())
    out["m_family"] = m_family
    return out


def _empty_counts() -> dict:
    return {"family_false_reject": 0, "any_alt_reject": 0, "alt_rejections": 0,
            "null_raw_reject_alpha": 0, "null_raw_reject_alpha_over_6": 0, "degenerate": 0}


def coverage_once(gen: Generator, settings: ReplaySettings, seed: np.random.SeedSequence,
                  scenario: str = "S-A") -> dict:
    """Coverage of the primary bootstrap interval and the CR2 t interval for every slice."""
    des: Design = gen.design
    data_seed, ci_seed = child_seeds(seed, 2)
    sample = gen.draw(np.random.default_rng(data_seed))
    ci_rng = np.random.default_rng(ci_seed)
    G = sample.G
    d = sample.d[scenario].astype(np.float64)
    res = {}
    for j in range(des.K):
        truth = des.effects[scenario][j]
        mask = sample.membership[:, j]
        U = np.bincount(sample.household, weights=d * mask, minlength=G)
        n = np.bincount(sample.household, weights=mask.astype(np.float64), minlength=G)
        if (n > 0).sum() < TECHNICAL_MIN_CLUSTERS:
            res[f"s{j}"] = {"evaluated": 0}
            continue
        boot = cluster_bootstrap_ci(U, n, settings.ci_B, ci_rng)
        cr2 = cr2_t_interval(U, n)
        res[f"s{j}"] = {
            "evaluated": 1,
            "boot_cover": int(boot["lower"] <= truth <= boot["upper"]),
            "boot_miss_low": int(truth < boot["lower"]),
            "boot_miss_high": int(truth > boot["upper"]),
            "cr2_cover": int((not cr2["degenerate"]) and cr2["lower"] <= truth <= cr2["upper"]),
            "cr2_miss_low": int((not cr2["degenerate"]) and truth < cr2["lower"]),
            "cr2_miss_high": int((not cr2["degenerate"]) and truth > cr2["upper"]),
            "cr2_degenerate": int(cr2["degenerate"]),
            "cr2_width": (cr2["upper"] - cr2["lower"]) if not cr2["degenerate"] else 0.0,
            "boot_width": boot["upper"] - boot["lower"],
        }
    return res
