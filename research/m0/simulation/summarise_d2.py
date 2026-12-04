# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""Summarise deviation D2: N7 re-run at 100,000 repetitions (precision check only).

    uv run python research/m0/simulation/run_gate.py --cells N7 --reps 100000
    uv run python research/m0/simulation/summarise_d2.py

Reads the cached chunks under ``.work/N7_100000`` and writes ``results/N7_D2_100k.json``.
This result is reported alongside the frozen decision and never replaces it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_gate import _merge, summarise_null  # noqa: E402


def main() -> None:
    chunks = sorted((HERE / ".work" / "N7_100000").glob("*.json"))
    total: dict = {}
    for path in chunks:
        total = _merge(total, json.loads(path.read_text()))
    if total.get("reps") != 100_000:
        raise SystemExit(f"expected 100,000 repetitions, found {total.get('reps')}")
    summary = summarise_null("N7", total)
    summary["note"] = ("Deviation D2 precision extension; seeds 0-99,999 of seed index 6. "
                       "Not used for the frozen gate decision.")
    out = HERE / "results" / "N7_D2_100k.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    for m, e in summary["methods"].items():
        print(m, summary["null_tests"], e["marginal_alpha_count"], round(e["marginal_alpha"], 5),
              [round(x, 5) for x in e["marginal_alpha_ci"]], round(e["marginal_alpha_over_6"], 5),
              round(e["fwer"], 5), e["G1"], e["G2"], e["G3"])


if __name__ == "__main__":
    main()
