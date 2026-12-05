# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Run the frozen M0 Simulation Gate cells (see SIMULATION_GATE.md) and evaluate G1-G4.

Synthetic data only. Usage from the repository root:

    uv run python research/m0/simulation/run_gate.py --workers 4
    uv run python research/m0/simulation/run_gate.py --cells N1 V1 --reps 200   # smoke run

Completed chunks are cached under ``--work-dir`` so an interrupted run resumes where it
stopped. Only full runs at the frozen repetition count are written to ``results/``.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

import numpy as np  # noqa: E402
import scipy  # noqa: E402
from scipy import stats  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from sliceaudit.simulation.dgp import (  # noqa: E402
    PARTIAL_A,
    PARTIAL_B,
    Design,
    Generator,
)
from sliceaudit.simulation.replay import (  # noqa: E402
    METHODS,
    ReplaySettings,
    coverage_once,
    prespecified_once,
    replay_once,
)

# Root seed and primary interval per gate revision (SIMULATION_GATE.md, SIMULATION_GATE_R1.md).
REVISIONS = {
    "original": {"root_seed": 20261130, "primary_interval": "boot", "subdir": ""},
    "R1": {"root_seed": 20261201, "primary_interval": "cr2", "subdir": "R1"},
}
FROZEN_REPS = 20_000
ALPHA = 0.05
G1_MAX_UPPER = 0.055
G2_MAX_UPPER = 0.055
G3_MAX_POINT = 1.2 * ALPHA / 6
G4_MIN_LOWER = 0.94
REPLICATION_BOOTSTRAP_DRAWS = 9_999
REPLICATION_BOOTSTRAP_BATCH = 128
PARTIAL = {"S-A": PARTIAL_A, "S-B": PARTIAL_B}

NULL_CELLS = {
    "N1": (0, Design(G=300, icc=0.15, rho_o=0.5)),
    "N2": (1, Design(G=300, icc=0.30, rho_o=0.1)),
    "N3": (2, Design(G=300, icc=0.30, rho_o=0.5, sizes="right_skewed")),
    "N4": (3, Design(G=300, icc=0.30, rho_o=0.5, rho_m=1.0)),
    "N5": (4, Design(G=300, icc=0.15, rho_o=0.5, q=0.03)),
    "N6": (5, Design(G=200, icc=0.15, rho_o=0.5)),
    "N7": (6, Design(G=1000, icc=0.15, rho_o=0.5, effects=PARTIAL)),
    "N8": (7, Design(G=5000, icc=0.15, rho_o=0.5, effects=PARTIAL)),
    # Supplementary, added under deviation D1 (SIMULATION_GATE.md): prespecified family.
    "N8b": (8, Design(G=5000, icc=0.15, rho_o=0.5, effects=PARTIAL)),
}
PRESPECIFIED_CELLS = {"N8b"}
COVERAGE_CELLS = {
    "V1": (100, Design(G=300, icc=0.15, effects=PARTIAL)),
    "V2": (101, Design(G=300, icc=0.30, sizes="right_skewed", effects=PARTIAL)),
    "V3": (102, Design(G=300, icc=0.15, q=0.03, effects=PARTIAL)),
    "V4": (103, Design(G=200, icc=0.15, effects=PARTIAL)),
    "V5": (104, Design(G=5000, icc=0.15, effects=PARTIAL)),
}


def clopper_pearson(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    if n == 0:
        return float("nan"), float("nan")
    a = (1 - level) / 2
    lo = 0.0 if k == 0 else float(stats.beta.ppf(a, k, n - k + 1))
    hi = 1.0 if k == n else float(stats.beta.ppf(1 - a, k + 1, n - k))
    return lo, hi


def replication_cluster_bootstrap_ci(
    rows: list[dict], method: str, count_key: str, *, draws: int = REPLICATION_BOOTSTRAP_DRAWS,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile CI for a pooled null-test rate, resampling whole simulation replications.

    Null tests within one replay share discovery/selection and confirmation data, so they are
    not independent Bernoulli observations. The independent Monte Carlo units are replay
    replications. Each bootstrap draw resamples those units and recomputes the ratio of total
    rejections to total null tests, preserving all within-replication dependence and weighting
    replications by their number of selected null tests.
    """
    if draws < 1:
        raise ValueError("draws must be positive")
    if not rows:
        return float("nan"), float("nan")
    ordered = sorted(rows, key=lambda row: row["rep"])
    denominators = np.asarray([row["n_null"] for row in ordered], dtype=np.int64)
    numerators = np.asarray(
        [row["methods"][method][count_key] for row in ordered], dtype=np.int64
    )
    if np.any(denominators < 0) or np.any(numerators < 0) or np.any(numerators > denominators):
        raise ValueError("replication counts must satisfy 0 <= rejections <= null tests")
    if int(denominators.sum()) == 0:
        return float("nan"), float("nan")

    rng = np.random.default_rng(seed)
    rates = np.empty(draws, dtype=np.float64)
    n_reps = len(ordered)
    for start in range(0, draws, REPLICATION_BOOTSTRAP_BATCH):
        stop = min(draws, start + REPLICATION_BOOTSTRAP_BATCH)
        sampled = rng.integers(0, n_reps, size=(stop - start, n_reps))
        den = denominators[sampled].sum(axis=1)
        num = numerators[sampled].sum(axis=1)
        rates[start:stop] = np.divide(
            num, den, out=np.full(stop - start, np.nan, dtype=np.float64), where=den > 0
        )
    finite = rates[np.isfinite(rates)]
    if finite.size == 0:
        return float("nan"), float("nan")
    lo, hi = np.quantile(finite, [0.025, 0.975])
    return float(lo), float(hi)


def _seed(root: int, index: int, rep: int) -> np.random.SeedSequence:
    return np.random.SeedSequence(root, spawn_key=(index, rep))


def _null_chunk(cell: str, start: int, stop: int, root: int) -> dict:
    index, design = NULL_CELLS[cell]
    gen = Generator(design)
    settings = ReplaySettings()
    acc = {"reps": 0, "family_size_sum": 0, "empty_family": 0, "n_null": 0, "n_alt": 0,
           "reps_with_alt": 0, "ineligible_at_confirmation": 0,
           "methods": {m: {} for m in METHODS}, "replicate_rows": []}
    for rep in range(start, stop):
        once = prespecified_once if cell in PRESPECIFIED_CELLS else replay_once
        out = once(gen, settings, _seed(root, index, rep))
        acc["reps"] += 1
        acc["family_size_sum"] += out["family_size"]
        acc["empty_family"] += int(out["family_size"] == 0)
        acc["n_null"] += out["n_null"]
        acc["n_alt"] += out["n_alt"]
        acc["reps_with_alt"] += int(out["n_alt"] > 0)
        acc["ineligible_at_confirmation"] += out.get("n_ineligible_at_confirmation", 0)
        acc["replicate_rows"].append({
            "rep": rep,
            "n_null": out["n_null"],
            "methods": {
                m: {
                    "null_raw_reject_alpha": out["methods"][m].get("null_raw_reject_alpha", 0),
                    "null_raw_reject_alpha_over_6": out["methods"][m].get(
                        "null_raw_reject_alpha_over_6", 0
                    ),
                }
                for m in METHODS
            },
        })
        for m in METHODS:
            for key, val in out["methods"][m].items():
                acc["methods"][m][key] = acc["methods"][m].get(key, 0) + val
    return acc


def _coverage_chunk(cell: str, start: int, stop: int, root: int) -> dict:
    index, design = COVERAGE_CELLS[cell]
    gen = Generator(design)
    settings = ReplaySettings()
    acc: dict = {"reps": 0, "slices": {}}
    for rep in range(start, stop):
        out = coverage_once(gen, settings, _seed(root, index, rep))
        acc["reps"] += 1
        for sl, vals in out.items():
            tgt = acc["slices"].setdefault(sl, {})
            for key, val in vals.items():
                tgt[key] = tgt.get(key, 0) + val
    return acc


def _merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for key, val in b.items():
        if isinstance(val, dict):
            out[key] = _merge(out.get(key, {}), val)
        elif isinstance(val, list):
            out[key] = out.get(key, []) + val
        else:
            out[key] = out.get(key, 0) + val
    return out


def run_cell(cell: str, reps: int, chunk: int, workers: int, work_dir: Path, root: int) -> dict:
    kind = "null" if cell in NULL_CELLS else "coverage"
    fn = _null_chunk if kind == "null" else _coverage_chunk
    # Old cache chunks do not contain per-replication counts.
    cache = work_dir / f"{cell}_{reps}_repcluster_v1"
    cache.mkdir(parents=True, exist_ok=True)
    todo, parts = [], []
    for start in range(0, reps, chunk):
        stop = min(reps, start + chunk)
        path = cache / f"{start:06d}_{stop:06d}.json"
        if path.exists():
            parts.append(json.loads(path.read_text()))
        else:
            todo.append((start, stop, path))
    t0 = time.time()
    if todo:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(fn, cell, s, e, root): p for s, e, p in todo}
            for fut in as_completed(futs):
                res = fut.result()
                futs[fut].write_text(json.dumps(res))
                parts.append(res)
    total: dict = {}
    for p in parts:
        total = _merge(total, p)
    if kind == "null":
        total["replicate_rows"] = sorted(total.get("replicate_rows", []), key=lambda row: row["rep"])
        if len(total["replicate_rows"]) != reps:
            raise RuntimeError(
                f"expected {reps} replication rows for {cell}, got {len(total['replicate_rows'])}"
            )
        if len({row["rep"] for row in total["replicate_rows"]}) != reps:
            raise RuntimeError(f"duplicate replication IDs in cached chunks for {cell}")
    total["wall_seconds_this_session"] = round(time.time() - t0, 1)
    return total


def summarise_null(cell: str, raw: dict, *, bootstrap_seed: int = 0) -> dict:
    _, design = NULL_CELLS[cell]
    R = raw["reps"]
    res = {"cell": cell, "kind": "null", "design": _design_dict(design), "reps": R,
           "mean_family_size": raw["family_size_sum"] / R,
           "empty_family_share": raw["empty_family"] / R,
           "null_tests": raw["n_null"], "alternative_tests": raw["n_alt"],
           "ineligible_at_confirmation": raw["ineligible_at_confirmation"], "methods": {}}
    for m in METHODS:
        c = raw["methods"][m]
        fw = c.get("family_false_reject", 0)
        r05 = c.get("null_raw_reject_alpha", 0)
        r6 = c.get("null_raw_reject_alpha_over_6", 0)
        fw_ci = clopper_pearson(fw, R)
        # Keep the historical iid interval as a legacy diagnostic. The candidate G2
        # interval resamples independent replay replications, not dependent slice tests.
        m05_ci = clopper_pearson(r05, raw["n_null"])
        m05_rep_ci = replication_cluster_bootstrap_ci(
            raw["replicate_rows"], m, "null_raw_reject_alpha", seed=bootstrap_seed
        )
        m6_ci = clopper_pearson(r6, raw["n_null"])
        m6_point = r6 / raw["n_null"] if raw["n_null"] else float("nan")
        entry = {
            "fwer": fw / R, "fwer_ci": fw_ci, "fwer_count": fw,
            "marginal_alpha": r05 / raw["n_null"] if raw["n_null"] else float("nan"),
            "marginal_alpha_ci": m05_ci, "marginal_alpha_count": r05,
            "marginal_alpha_replication_ci": m05_rep_ci,
            "marginal_alpha_replication_ci_method": "percentile bootstrap over independent replay replications",
            "marginal_alpha_over_6": m6_point, "marginal_alpha_over_6_ci": m6_ci,
            "marginal_alpha_over_6_count": r6,
            "degenerate": c.get("degenerate", 0),
            "G1": fw_ci[1] <= G1_MAX_UPPER,
            "G2": raw["n_null"] > 0 and m05_ci[1] <= G2_MAX_UPPER,
            "G2_replication_candidate": raw["n_null"] > 0 and m05_rep_ci[1] <= G2_MAX_UPPER,
            "G3": raw["n_null"] > 0 and m6_point <= G3_MAX_POINT,
        }
        if raw["n_alt"]:
            entry["power_any_selected_alternative"] = (c.get("any_alt_reject", 0)
                                                       / raw["reps_with_alt"])
            entry["power_per_selected_alternative"] = c.get("alt_rejections", 0) / raw["n_alt"]
        entry["pass"] = bool(entry["G1"] and entry["G2"] and entry["G3"])
        res["methods"][m] = entry
    return res


def summarise_coverage(cell: str, raw: dict, primary: str = "boot") -> dict:
    _, design = COVERAGE_CELLS[cell]
    res = {"cell": cell, "kind": "coverage", "design": _design_dict(design),
           "reps": raw["reps"], "primary_interval": primary, "slices": {}}
    ok = True
    for sl in sorted(raw["slices"]):
        v = raw["slices"][sl]
        n_eval = v.get("evaluated", 0)
        cov = v.get("boot_cover", 0)
        ci = clopper_pearson(cov, n_eval)
        j = int(sl[1:])
        entry = {
            "true_delta": design.effects["S-A"][j], "evaluated": n_eval,
            "boot_coverage": cov / n_eval if n_eval else float("nan"), "boot_coverage_ci": ci,
            "boot_miss_low": v.get("boot_miss_low", 0), "boot_miss_high": v.get("boot_miss_high", 0),
            "cr2_t_coverage": v.get("cr2_cover", 0) / n_eval if n_eval else float("nan"),
            "mean_boot_width": v.get("boot_width", 0.0) / n_eval if n_eval else float("nan"),
            "cr2_t_coverage_ci": clopper_pearson(v.get("cr2_cover", 0), n_eval),
            "cr2_miss_low": v.get("cr2_miss_low", 0), "cr2_miss_high": v.get("cr2_miss_high", 0),
            "cr2_degenerate": v.get("cr2_degenerate", 0),
            "mean_cr2_width": v.get("cr2_width", 0.0) / n_eval if n_eval else float("nan"),
        }
        primary_ci = entry["boot_coverage_ci"] if primary == "boot" else entry["cr2_t_coverage_ci"]
        entry["G4"] = n_eval > 0 and primary_ci[0] >= G4_MIN_LOWER
        ok = ok and entry["G4"]
        res["slices"][sl] = entry
    res["pass"] = ok
    return res


def _design_dict(design: Design) -> dict:
    d = asdict(design)
    d["effects"] = {k: list(v) for k, v in design.effects.items()}
    d["prevalence"] = list(design.prevalence)
    return d


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cells", nargs="*", default=list(NULL_CELLS) + list(COVERAGE_CELLS))
    ap.add_argument("--reps", type=int, default=FROZEN_REPS)
    ap.add_argument("--chunk", type=int, default=250)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--revision", choices=sorted(REVISIONS), default="R1")
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()
    rev = REVISIONS[args.revision]
    root = rev["root_seed"]
    args.work_dir = args.work_dir or HERE / ".work" / rev["subdir"]
    args.out_dir = args.out_dir or HERE / "results" / rev["subdir"]

    frozen = args.reps == FROZEN_REPS
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for cell in args.cells:
        t0 = time.time()
        raw = run_cell(cell, args.reps, args.chunk, args.workers, args.work_dir, root)
        summary = (summarise_null(
                       cell, raw, bootstrap_seed=root + NULL_CELLS[cell][0] + 900_000
                   ) if cell in NULL_CELLS
                   else summarise_coverage(cell, raw, rev["primary_interval"]))
        if cell in NULL_CELLS:
            summary["replication_bootstrap_draws"] = REPLICATION_BOOTSTRAP_DRAWS
            summary["replication_bootstrap_seed"] = root + NULL_CELLS[cell][0] + 900_000
            summary["G2_replication_candidate_is_binding"] = False
        summary["revision"] = args.revision
        summary["frozen_rep_count"] = frozen
        summary["environment"] = {"python": platform.python_version(), "numpy": np.__version__,
                                  "scipy": scipy.__version__, "platform": platform.platform()}
        summary["root_seed"] = root
        summary["wall_seconds"] = round(time.time() - t0, 1)
        if frozen:
            (args.out_dir / f"{cell}.json").write_text(json.dumps(summary, indent=2) + "\n")
        brief = ({m: (round(v["fwer"], 4), [round(x, 4) for x in v["fwer_ci"]],
                      round(v["marginal_alpha"], 4), round(v["marginal_alpha_over_6"], 5),
                      v["pass"]) for m, v in summary["methods"].items()}
                 if cell in NULL_CELLS else
                 {s: (round(v["boot_coverage"], 4), round(v["cr2_t_coverage"], 4),
                      [round(x, 4) for x in v["cr2_t_coverage_ci"]], v["G4"])
                  for s, v in summary["slices"].items()})
        print(cell, summary["wall_seconds"], "s", json.dumps(brief), flush=True)


if __name__ == "__main__":
    main()
