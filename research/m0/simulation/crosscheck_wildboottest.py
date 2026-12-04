# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Independent package cross-check of the wild-cluster bootstrap against ``wildboottest``.

``wildboottest`` (the Python port of fwildclusterboot's WCR11) is not a SliceAudit dependency.
Run this in a separate environment that has it:

    uv venv .venv-crosscheck --python 3.13
    VIRTUAL_ENV=.venv-crosscheck uv pip install wildboottest==0.3.2 statsmodels
    .venv-crosscheck/bin/python research/m0/simulation/crosscheck_wildboottest.py

Both implementations impose the null, use Rademacher weights and CR1-type studentization, so
one-sided lower-tail p-values must agree up to Monte Carlo error. For ``G <= 13`` the package
enumerates all ``2^G`` weight vectors, which gives an exact reference. Synthetic data only.
Writes ``results/crosscheck_wildboottest.json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from wildboottest.wildboottest import WildboottestCL  # noqa: E402

from sliceaudit.inference import cluster_scores, wild_cluster_bootstrap_family  # noqa: E402
from sliceaudit.simulation.dgp import Design, Generator, PARTIAL_A, PARTIAL_B  # noqa: E402

B = 99_999


def package_p(hh, d) -> tuple[float, bool]:
    X = np.ones((d.size, 1))
    boot = WildboottestCL(X=X, Y=d.astype(float), cluster=hh, R=np.array([1.0]), B=B, seed=1,
                          parallel=False)
    boot.get_scores(bootstrap_type="11", impose_null=True, adj=True, cluster_adj=True)
    _, _, full = boot.get_weights(weights_type="rademacher")
    boot.get_numer()
    boot.get_denom()
    boot.get_tboot()
    boot.get_vcov()
    boot.get_tstat()
    boot.get_pvalue(pval_type="<")
    return float(np.squeeze(boot.pvalue)), bool(full)


def main() -> None:
    rng = np.random.default_rng(20261130)
    rows = []
    designs = [
        Design(G=10, sizes="moderate", effects={"S-A": PARTIAL_A, "S-B": PARTIAL_B}, q=0.4),
        Design(G=12, sizes="right_skewed", q=0.4),
        Design(G=60, sizes="moderate", effects={"S-A": PARTIAL_A, "S-B": PARTIAL_B}),
        Design(G=300, sizes="right_skewed", icc=0.3,
               effects={"S-A": PARTIAL_A, "S-B": PARTIAL_B}),
    ]
    for i in range(32):
        des = designs[i % len(designs)]
        s = Generator(des).draw(rng)
        hh, d = s.household, s.d["S-A"].astype(int)
        if np.all(d == d[0]):
            continue
        cs = cluster_scores(hh, d)
        ours = wild_cluster_bootstrap_family(cs.U, cs.n, B, np.random.default_rng(i))[0].p
        strict = wild_cluster_bootstrap_family(cs.U, cs.n, B, np.random.default_rng(i),
                                               tie_rule="strict")[0].p
        theirs, full = package_p(hh, d)
        # Compare like with like: strict ties, and undo the plus-one correction.
        strict_raw = (strict * (B + 1) - 1) / B
        mc_sd = np.sqrt(max(theirs * (1 - theirs), 1.0 / B) / B) * (1.0 if full else np.sqrt(2))
        rows.append({"case": i, "G": cs.G, "N": cs.N,
                     "clusters_with_nonzero_score": int(np.count_nonzero(cs.U)),
                     "p_sliceaudit_conservative": ours, "p_sliceaudit_strict_raw": strict_raw,
                     "p_wildboottest": theirs, "full_enumeration": full,
                     "abs_diff_strict": abs(strict_raw - theirs),
                     "z_strict": abs(strict_raw - theirs) / mc_sd,
                     "tie_mass": ours - strict,
                     # The package has no tie tolerance, so rounding can put some exact ties on
                     # either side. Its p must lie between our strict and conservative values.
                     "package_within_tie_bracket": bool(
                         strict_raw - 4 * mc_sd <= theirs <= ours + 4 * mc_sd)})
    summary = {
        "reference": "wildboottest 0.3.2 WildboottestCL, WCR11, impose_null, rademacher, "
                     "pval_type '<'",
        "B": B,
        "cases": len(rows),
        "comparison": "SliceAudit with tie_rule='strict' and the plus-one correction undone, "
                      "against the package's strict lower-tail p-value",
        "max_abs_diff_strict": max(r["abs_diff_strict"] for r in rows),
        "max_z_strict": max(r["z_strict"] for r in rows),
        "max_tie_mass": max(r["tie_mass"] for r in rows),
        "full_enumeration_cases": sum(r["full_enumeration"] for r in rows),
        "cases_with_z_strict_over_4": sum(r["z_strict"] > 4 for r in rows),
        "all_package_values_within_tie_bracket": all(r["package_within_tie_bracket"]
                                                     for r in rows),
        "rows": rows,
    }
    out = HERE / "results" / "crosscheck_wildboottest.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, default=lambda o: o.item()) + "\n",
                   encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=2,
                     default=lambda o: o.item()))
    for r in rows:
        print(r["G"], r["clusters_with_nonzero_score"], round(r["p_sliceaudit_strict_raw"], 5),
              round(r["p_wildboottest"], 5), r["full_enumeration"], round(r["z_strict"], 2),
              round(r["tie_mass"], 4))


if __name__ == "__main__":
    main()
