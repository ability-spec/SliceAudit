# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Independent package cross-check of CR1 and CR2/Satterthwaite against R clubSandwich.

Requires ``Rscript`` with the ``clubSandwich`` package (for example Ubuntu
``apt-get install r-cran-clubsandwich``). Synthetic data only. Writes
``results/crosscheck_clubsandwich.json``.

    uv run python research/m0/simulation/crosscheck_clubsandwich.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from sliceaudit.inference import cluster_scores, cr1_test, cr2_test  # noqa: E402
from sliceaudit.simulation.dgp import Design, Generator, PARTIAL_A, PARTIAL_B  # noqa: E402

R_SCRIPT = HERE / "clubsandwich_reference.R"


def r_reference(hh, d) -> tuple[float, float, float, float]:
    with tempfile.TemporaryDirectory() as tmp:
        csv = Path(tmp) / "data.csv"
        np.savetxt(csv, np.column_stack([hh, d]), delimiter=",", header="hh,d", comments="",
                   fmt=["%d", "%d"])
        out = subprocess.run(["Rscript", str(R_SCRIPT), str(csv)], check=True,
                             capture_output=True, text=True).stdout.strip().splitlines()[-1]
    se2, df2, t2, se1 = (float(x) for x in out.split(","))
    return se2, df2, t2, se1


def main() -> None:
    rng = np.random.default_rng(20261130)
    rows = []
    designs = [
        Design(G=40, sizes="moderate"),
        Design(G=120, sizes="right_skewed", icc=0.3),
        Design(G=300, sizes="moderate", effects={"S-A": PARTIAL_A, "S-B": PARTIAL_B}),
        Design(G=80, sizes="moderate", q=0.03),
    ]
    for i in range(60):
        des = designs[i % len(designs)]
        s = Generator(des).draw(rng)
        j = int(rng.integers(0, des.K))
        mask = s.membership[:, j]
        hh = s.household[mask]
        d = s.d["S-A"][mask].astype(int)
        if hh.size < 3 or np.all(d == d[0]):
            continue
        cs = cluster_scores(hh, d)
        r1, r2 = cr1_test(cs.U, cs.n), cr2_test(cs.U, cs.n)
        se2, df2, t2, se1 = r_reference(hh, d)
        rows.append({
            "case": i, "G": cs.G, "N": cs.N, "sizes": des.sizes,
            "cr2_se_rel_err": abs(r2.se - se2) / se2,
            "cr2_df_abs_err": abs(r2.df - df2),
            "cr2_df": r2.df,
            "cr2_t_abs_err": abs(r2.t - t2),
            "cr1_se_rel_err": abs(r1.se - se1) / se1,
        })
    summary = {
        "reference": "R clubSandwich vcovCR(type='CR2'), coef_test(test='Satterthwaite'); "
                     "vcovCR(type='CR1') for CR1",
        "cases": len(rows),
        "max_cr2_se_rel_err": max(r["cr2_se_rel_err"] for r in rows),
        "max_cr2_df_abs_err": max(r["cr2_df_abs_err"] for r in rows),
        "max_cr2_t_abs_err": max(r["cr2_t_abs_err"] for r in rows),
        "max_cr1_se_rel_err": max(r["cr1_se_rel_err"] for r in rows),
        "G_range": [min(r["G"] for r in rows), max(r["G"] for r in rows)],
        "rows": rows,
    }
    r_version = subprocess.run(
        ["Rscript", "-e", "cat(R.version.string, as.character(packageVersion('clubSandwich')))"],
        capture_output=True, text=True).stdout.strip()
    summary["r_and_clubsandwich_version"] = r_version
    out = HERE / "results" / "crosscheck_clubsandwich.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=2))


if __name__ == "__main__":
    main()
