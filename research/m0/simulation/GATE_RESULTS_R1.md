# M0 Simulation Gate, revision R1: results

**Run:** 2026-12-01, root seed 20261201, 20,000 repetitions per cell. The criteria in
[`SIMULATION_GATE_R1.md`](SIMULATION_GATE_R1.md) were frozen and committed before the run.
Full tables are in [`GATE_TABLES_R1.md`](GATE_TABLES_R1.md) and raw outputs in
[`results/R1/`](results/R1/). Synthetic data only.

## Decision: NOT PASSED, on one cell

The R1 gate is **not passed**, so **M0.2 stays blocked**. Every rule passes except G2 and G3 in
**N7** (G = 1,000, partial null, discovery selection). In that cell the primary wild-cluster
bootstrap rejected 420 of 7,571 true-null tests at 0.05 (5.55%, interval 5.04%–6.09%) and 82
at 0.05/6 (1.08% against the 1.00% limit). CR1 and CR2 failed the same way (5.52% and 5.49%).

Everything else in R1 passes:

- **The new primary interval covers.** In all 30 slice-cells of V1–V5 the CR2/Satterthwaite t
  interval covers 94.65%–95.39%. Its lowest lower bound is 94.33%, against the 94% floor.
- **The old interval's failure replicates on fresh seeds.** The percentile bootstrap again
  covers only 93.4%–94.4% at `Delta = -0.02` with 200–300 households. That confirms the
  switch was needed and the original failure was not chance.
- **`wcr` passes G1–G3 in N1–N6 and N8b**, and G1 in N7 and N8. Family-wise error there ranges
  from 1.97% to 4.09%, with the highest upper bound 4.38%. Size at 0.05 ranges from 3.43% to
  5.09%.
- **The replacement cell N8b** (60,000 true-null tests at G = 5,000) gives size 5.09%
  (4.91%–5.27%) and FWER 4.09%.

## Is N7 real inflation or chance?

The evidence points both ways, and it cannot be settled from the runs that exist. The cell
design is my error.

- **N7 cannot reliably pass G2, even with a perfect test.** Discovery mostly selects the true
  alternatives, so 20,000 repetitions yield only about 7,500 null tests. At that count the
  upper confidence bound sits about 0.5 points above the estimate, so a test with exactly 5%
  size fails G2 **52%** of the time. I should have sized N7 by null tests, not repetitions.
- **This draw is also unusual on its own.** For an exactly calibrated test, at least 420
  rejections at 0.05 has probability 1.7%, and at least 82 at 0.05/6 has probability 1.2%.
- **Pooled across every N7 run, `wcr` looks nominal.** The 100,000-repetition D2 run (original
  seeds) and R1 (new seeds) do not overlap. Together they give 44,987 null tests with size
  5.13% (4.93%–5.34%) at 0.05 and 0.845% (0.76%–0.93%) at 0.05/6. Both would meet G2 and G3.
  This pooling is post hoc and does not change the frozen decision.
- **A biased generator is ruled out.** If the true-null slices were off zero by as little as
  -0.001, N8b would show it first, because its slices are five times larger. N8b's size is
  5.09%.
- **I know of no mechanism for selection-driven inflation here.** Discovery and confirmation
  use independent samples, so selecting a slice cannot shift its confirmation p-value. N7 is
  the only cell that combines G = 1,000 with selection, though, so a small design-specific
  effect is not excluded.

## What would settle it

**Proposed revision R2 (needs owner approval):** re-run only N7, frozen in advance, with a new
root seed and enough repetitions for at least 60,000 true-null tests. That is about 160,000
repetitions, roughly 40 minutes on 4 cores. Apply the same G1–G3 thresholds. All other R1
results stand, since each was a single frozen run that passed.

## Secondary results (not part of the decision)

- CR1 and CR2 track `wcr` closely in every cell. CR2/Satterthwaite is never more liberal than
  CR1. `wcr` is conservative under sparse discordance (N5: 3.43% against 5.16% for CR1).
- Power to confirm at least one selected -2 pp regression: 62.5% at G = 1,000, and 99.9% at
  G = 5,000.

## Limits

These are unchanged from [`GATE_RESULTS.md`](GATE_RESULTS.md). Membership is synthetic and
equicorrelated, household sizes are not estimated from ACS, scenario outcomes are conditionally
independent, and no survey weights are used.
