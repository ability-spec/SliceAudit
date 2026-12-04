# M0 Simulation Gate, revision R1: frozen acceptance criteria

**Status: frozen 2026-12-01, before any R1 run.** The owner approved this revision on
2026-12-01 after reading [`GATE_RESULTS.md`](GATE_RESULTS.md) (the original gate, NOT PASSED).
This file is committed before the code changes and the runs that evaluate it. Any later change
goes in the deviation log below, and every affected cell is then re-run in full.

R1 does not rewrite history. The original criteria in [`SIMULATION_GATE.md`](SIMULATION_GATE.md)
and their NOT PASSED result stay as they are.

## What changes in R1

| Item | Original gate | R1 |
|---|---|---|
| Primary confirmatory p-value | any one of `cr1`, `cr2`, `wcr` could qualify | **`wcr` only**: null-restricted wild-cluster bootstrap-t, Rademacher, `B = 9,999`, CR1 studentization, ties counted against rejection within relative tolerance 1e-9, plus-one lower-tail p-value |
| Primary interval | household percentile bootstrap, `B = 1,999` | **CR2/Satterthwaite t interval**, two-sided 95%: `Delta_S +/- t_{0.975, df_Satt} * se_CR2` |
| N8 | binding for G1-G3 | binding for **G1 only** (deviation D1 accepted) |
| N8b | supplementary | **binding for G1-G3** |
| Root seed | `20261130` | **`20261201`**, because every original seed has been seen |

`cr1`, `cr2` and the percentile bootstrap are still computed and reported as secondary results.
They do not enter the R1 decision.

## What does not change

The design, the cells N1-N8, N8b and V1-V5, the selection procedure, `n_floor = 200`,
`k = 3`, Jaccard 0.5, the Holm family, 20,000 repetitions per cell, and the thresholds:

- **G1.** Holm FWER (strong FWER in partial-null cells): upper bound `<= 0.055`.
- **G2.** Size at 0.05 among selected true-null tests: upper bound `<= 0.055`.
- **G3.** Size at 0.05/6 among selected true-null tests: point estimate `<= 0.0100`.
- **G4.** Coverage of the primary interval: lower bound `>= 0.94`, for every slice in every
  coverage cell.

All intervals on Monte Carlo rates are exact Clopper-Pearson 95% intervals.

## R1 gate decision

The gate **passes under R1** when `wcr` meets G1 in N1-N8, G2 and G3 in N1-N7 and N8b, and G1 in
N8b, **and** the CR2/Satterthwaite t interval meets G4 for every slice in V1-V5. Otherwise it is
**not passed**, and the report names each cell and rule that failed.

Passing R1 does not freeze the preregistration and does not authorise opening discovery or
confirmation data. The owner TODOs in `prereg.yaml` (`delta`, `n_floor`, `k`, features, the
minimum cluster count, constant-dollar and fixed-threshold sensitivities) remain open.

## Randomness

Cell `j` (N1-N8 = 0-7, N8b = 8, V1-V5 = 100-104) uses
`numpy.random.SeedSequence(20261201, spawn_key=(j, rep))` for repetition `rep`. Each cell is
run once in full. No seed is re-drawn, and no cell is dropped or added after results are seen.

## Deviation log

None yet.
