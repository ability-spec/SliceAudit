# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Discovery selection, the selection commit, and the one-shot confirmation replay.

The firewall is procedural: ``discover`` sees only the discovery sample, ``commit_selection``
writes ``selection.json`` and its SHA-256, and ``confirm`` refuses to run unless the selection
file still matches the hash recorded at commit time. The confirmation sample is then tested
once, Holm-adjusted across the whole family, and written to an evidence record.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

from sliceaudit.inference import (
    cluster_bootstrap_ci,
    cluster_scores,
    cr1_test,
    cr2_test,
    holm,
    mcnemar_exact_sensitivity,
    wild_cluster_bootstrap_family,
)

TECHNICAL_MIN_CLUSTERS = 10  # simulation safeguard; the production minimum is an owner TODO


@dataclass(frozen=True)
class Candidate:
    scenario: str
    slice: str
    n: int
    G: int
    delta: float
    t: float
    eligible: bool


def jaccard(a: np.ndarray, b: np.ndarray) -> float:
    a = np.asarray(a, dtype=bool)
    b = np.asarray(b, dtype=bool)
    union = np.count_nonzero(a | b)
    return float(np.count_nonzero(a & b) / union) if union else 0.0


def rank_and_select(candidates: Sequence[Candidate], masks: Mapping[str, np.ndarray], k: int,
                    max_jaccard: float = 0.5) -> list[Candidate]:
    """Greedy selection within one scenario.

    Eligible candidates are ranked by the most negative cluster-aware t-statistic (ties broken
    by slice name for determinism). A candidate is skipped when its person-level Jaccard overlap
    with any already selected slice exceeds ``max_jaccard``.
    """
    pool = sorted((c for c in candidates if c.eligible), key=lambda c: (c.t, c.slice))
    chosen: list[Candidate] = []
    for c in pool:
        if len(chosen) >= k:
            break
        if any(jaccard(masks[c.slice], masks[s.slice]) > max_jaccard for s in chosen):
            continue
        chosen.append(c)
    return chosen


def screen_candidates(scenario: str, household_ids, d, masks: Mapping[str, np.ndarray],
                      n_floor: int, min_clusters: int = TECHNICAL_MIN_CLUSTERS) -> list[Candidate]:
    """Discovery statistics for every candidate slice of one scenario (CR2 t for ranking)."""
    out = []
    for name in sorted(masks):
        cs = cluster_scores(household_ids, d, masks[name])
        res = cr2_test(cs.U, cs.n)
        eligible = (cs.N >= n_floor and cs.G >= min_clusters and not res.degenerate
                    and res.delta < 0)
        out.append(Candidate(scenario, name, cs.N, cs.G, res.delta, res.t, eligible))
    return out


def discover(household_ids, d_by_scenario: Mapping[str, np.ndarray],
             masks: Mapping[str, np.ndarray], *, n_floor: int, k: int,
             max_jaccard: float = 0.5, definitions: Mapping[str, object] | None = None,
             protocol_id: str = "") -> dict:
    """Run discovery on the discovery sample only and return a selection record."""
    selected = []
    screened = {}
    for scenario in sorted(d_by_scenario):
        cands = screen_candidates(scenario, household_ids, d_by_scenario[scenario], masks, n_floor)
        screened[scenario] = [c.__dict__ for c in cands]
        for c in rank_and_select(cands, masks, k, max_jaccard):
            entry = {"scenario": scenario, "slice": c.slice, "discovery_n": c.n,
                     "discovery_G": c.G, "discovery_delta": c.delta, "discovery_t_cr2": c.t}
            if definitions is not None:
                entry["definition"] = definitions[c.slice]
            selected.append(entry)
    return {"protocol_id": protocol_id, "n_floor": n_floor, "k": k, "max_jaccard": max_jaccard,
            "selected": selected, "screened": screened}


def _canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=float).encode("utf-8")


def commit_selection(selection: dict, path: Path) -> str:
    """Write ``selection.json`` canonically and a sibling ``.sha256``; return the digest."""
    path = Path(path)
    payload = dict(selection)
    payload["committed_at_utc"] = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    data = _canonical(payload)
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    path.with_name(path.name + ".sha256").write_text(f"{digest}  {path.name}\n", encoding="utf-8")
    return digest


def load_committed_selection(path: Path, expected_sha256: str) -> dict:
    data = Path(path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected_sha256:
        raise PermissionError(
            f"selection file hash {digest} does not match the committed hash {expected_sha256}; "
            "confirmation refused")
    return json.loads(data)


@contextmanager
def _locked_ledger(ledger_path: Path):
    """Serialize ledger updates across processes on Windows and POSIX."""
    ledger_path = Path(ledger_path)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = ledger_path.with_name(ledger_path.name + ".lock")
    with lock_path.open("a+b") as lock_file:
        if os.name == "nt":
            import msvcrt

            lock_file.seek(0)
            if not lock_file.read(1):
                lock_file.seek(0)
                lock_file.write(b"0")
                lock_file.flush()
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _ledger_rows(ledger_path: Path) -> list[str]:
    if not ledger_path.exists():
        return []
    return [line for line in ledger_path.read_text(encoding="utf-8").splitlines()
            if re.match(r"^\| attempt \d+ \|", line)]


def next_attempt(ledger_path: Path) -> tuple[int, float]:
    """Return the next attempt number and its Bonferroni-style alpha allocation."""
    ledger_path = Path(ledger_path)
    with _locked_ledger(ledger_path):
        A = len(_ledger_rows(ledger_path)) + 1
        return A, 0.05 / A


def _reserve_attempt(ledger_path: Path, selection_sha256: str,
                     requested_alpha: float | None) -> tuple[int, float]:
    """Atomically spend an attempt and prevent reuse of a committed selection hash.

    A reserved attempt remains spent if confirmation later fails. This is deliberately
    conservative: a failed run must not permit another look at the same holdout at the
    previous alpha level.
    """
    ledger_path = Path(ledger_path)
    with _locked_ledger(ledger_path):
        rows = _ledger_rows(ledger_path)
        for line in rows:
            columns = [part.strip() for part in line.split("|")]
            if len(columns) >= 5 and columns[3] == selection_sha256:
                raise PermissionError(
                    "this committed selection has already been used for confirmation"
                )
        A = len(rows) + 1
        alpha_attempt = 0.05 / A
        if requested_alpha is not None and not math.isclose(
            float(requested_alpha), alpha_attempt, rel_tol=1e-12, abs_tol=1e-15
        ):
            raise ValueError(
                f"alpha must match the ledger allocation for attempt {A}: {alpha_attempt}"
            )
        if not ledger_path.exists():
            ledger_path.write_text(
                "# Attempt ledger\n\n| attempt | when (UTC) | selection sha256 | summary |\n"
                "|---|---|---|---|\n",
                encoding="utf-8",
            )
        when = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
        with ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(
                f"| attempt {A} | {when} | {selection_sha256} | "
                f"reserved; alpha={alpha_attempt:.12g} |\n"
            )
        return A, alpha_attempt


def record_attempt(ledger_path: Path, A: int, selection_sha256: str, summary: str) -> None:
    """Append a manually recorded attempt; confirm reserves attempts automatically."""
    ledger_path = Path(ledger_path)
    with _locked_ledger(ledger_path):
        if not ledger_path.exists():
            ledger_path.write_text(
                "# Attempt ledger\n\n| attempt | when (UTC) | selection sha256 | summary |\n"
                "|---|---|---|---|\n",
                encoding="utf-8",
            )
        when = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
        with ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(f"| attempt {A} | {when} | {selection_sha256} | {summary} |\n")


def confirm(selection_path: Path, expected_sha256: str, household_ids,
            d_by_scenario: Mapping[str, np.ndarray], masks: Mapping[str, np.ndarray], *,
            method: str, alpha: float | None = None, wcr_B: int = 9999, ci_B: int = 1999,
            seed: int, ledger_path: Path | None = None,
            min_clusters: int = TECHNICAL_MIN_CLUSTERS) -> dict:
    """Test every committed slice once on the confirmation sample and Holm-adjust the family.

    ``method`` is the frozen confirmatory p-value (``cr1``, ``cr2`` or ``wcr``); the other two
    and the person-level McNemar are reported as labelled sensitivities. Returns the evidence
    record (a JSON-serialisable dict).
    """
    if method not in ("cr1", "cr2", "wcr"):
        raise ValueError("method must be one of cr1, cr2, wcr")
    selection_path = Path(selection_path)
    selection = load_committed_selection(selection_path, expected_sha256)
    if ledger_path is None:
        ledger_path = selection_path.parent / "attempt_ledger.md"
    attempt, alpha_attempt = _reserve_attempt(ledger_path, expected_sha256, alpha)
    n_floor = int(selection["n_floor"])
    ss = np.random.SeedSequence(seed)
    wcr_seed, ci_seed = ss.spawn(2)
    ci_rng = np.random.default_rng(ci_seed)

    household_ids = np.asarray(household_ids)
    all_hh, inverse = np.unique(household_ids, return_inverse=True)
    rows = []
    U_cols, n_cols = [], []
    for entry in selection["selected"]:
        d = np.asarray(d_by_scenario[entry["scenario"]], dtype=np.float64)
        mask = np.asarray(masks[entry["slice"]], dtype=bool)
        U = np.bincount(inverse, weights=d * mask, minlength=all_hh.size)
        n = np.bincount(inverse, weights=mask.astype(np.float64), minlength=all_hh.size)
        U_cols.append(U)
        n_cols.append(n)
        rows.append((entry, d, mask))

    wcr = []
    if rows:
        wcr = wild_cluster_bootstrap_family(np.column_stack(U_cols), np.column_stack(n_cols),
                                            wcr_B, np.random.default_rng(wcr_seed))
    tests = []
    for i, (entry, d, mask) in enumerate(rows):
        U, n = U_cols[i], n_cols[i]
        r1, r2 = cr1_test(U, n), cr2_test(U, n)
        by_method = {"cr1": r1, "cr2": r2, "wcr": wcr[i]}
        eligible = r1.N >= n_floor and r1.G >= min_clusters
        primary_p = by_method[method].p if eligible else 1.0
        tests.append({
            "scenario": entry["scenario"], "slice": entry["slice"], "eligible": eligible,
            "primary_method": method, "p": primary_p,
            "results": {k: v.as_dict() for k, v in by_method.items()},
            "ci_household_bootstrap": cluster_bootstrap_ci(U, n, ci_B, ci_rng),
            "mcnemar_person_level": mcnemar_exact_sensitivity(d[mask]),
        })
    adjusted, reject = holm([t["p"] for t in tests], alpha_attempt)
    for t, a, r in zip(tests, adjusted, reject):
        t["p_holm"] = float(a)
        t["reject"] = bool(r)
    return {"selection_sha256": expected_sha256, "attempt": attempt,
            "alpha_attempt": alpha_attempt, "method": method, "family_size": len(tests),
            "seed": seed, "tests": tests}
