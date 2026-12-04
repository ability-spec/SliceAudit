# M0 Simulation Gate: results of the frozen run

**Run:** 2026-11-30, 20,000 repetitions per cell, criteria and seeds as committed in
[`SIMULATION_GATE.md`](SIMULATION_GATE.md) before the run. Full tables:
[`GATE_TABLES.md`](GATE_TABLES.md). Raw per-cell outputs: [`results/`](results/).
Synthetic data only: no ACS PUMS row, discovery or confirmation partition, model or prediction
was read.

## Decision: NOT PASSED

The gate is **not passed** under the frozen rule, and it would still not pass if the owner
accepted deviation D1. **M0.2 stays blocked.** Two separate things fail:

1. **The registered primary interval undercovers in small samples (G4).** The household
   percentile bootstrap covers the true `Delta_S = -0.02` only 93.5%–94.4% of the time in the
   four cells with 200–300 households (V1–V4). Its lower bounds fall below the 94% threshold
   in 11 of 12 such slice-cells. At `Delta_S = 0` it covers 94.6%–95.3%, and at G = 5,000 (V5)
   it passes everywhere (94.7%–95.2%). The misses are roughly balanced between the two sides
   except under sparse discordance (V3), where the interval sits too high more often. The cause
   is not yet diagnosed.
2. **No p-value method meets G2/G3 in all eight frozen null cells.** N8 can't be evaluated:
   discovery at G = 5,000 almost always picked the three true alternatives in each scenario,
   so across all 20,000 repetitions the families held only 15 true-null tests (deviation D1). With
   D1 accepted (N8b in place of N8), the wild-cluster bootstrap (`wcr`) meets G1–G3 in every
   cell. CR1 and CR2 fail G2 in N7 on precision: 385 of 7,514 null tests rejected (5.12%,
   interval 4.64%–5.65%, threshold on the upper bound 5.5%).

## What the evidence does show

- **The confirmation tests are not anti-conservative anywhere they could be measured.** Across
  N1–N7 and N8b, Holm family-wise error ranges from 0.66% to 4.16%. The highest upper bound is
  4.45% (N4, `wcr`), against the 5.5% bound. Pointwise size at 0.05 ranges 3.34%–5.21%, and at
  the first Holm step (0.05/6 = 0.833%) 0.33%–0.89%.
- **The earlier screening alarm at G = 5,000 (7/100 FWER) does not reproduce.** In N8b, the
  prespecified-family version of that cell, FWER is 3.91% (3.65%–4.19%) for CR1 and CR2 and
  3.94% (3.68%–4.22%) for `wcr`, with pointwise size 4.96%–4.99% over 60,000 null tests.
- **CR1 and CR2 behave almost identically**, and both are slightly liberal at 0.05 in the
  heavy-household cell N3 (5.21% and 5.11%), still inside G2. CR2/Satterthwaite is never more
  liberal than CR1.
- **`wcr` is conservative under sparse discordance.** In N5 (`q = 0.03`) its size at 0.05 is
  3.34% against 5.05% for CR1. With few non-zero household scores many replicates tie the
  observed statistic, and the registered rule counts ties against rejection. This costs power.
- **Power after selection and Holm** at a -2 pp effect: 63% chance of confirming at least one
  selected regression at G = 1,000 (N7), and about 100% at G = 5,000 (N8), for every method.
- **The CR2-t interval** (reported, not registered as primary) covers 94.7%–95.4% in every
  coverage slice-cell. Its lower bounds would meet the G4 threshold everywhere.

## Engine verification

- **CR1 and CR2/Satterthwaite** match R `clubSandwich` 0.5.10 on 58 synthetic slices with
  17–193 clusters. The largest relative SE error is 3.2e-15 and the largest df error 5.0e-13.
  This closes the "independent package cross-check of CR2" item from the previous status
  report. See [`results/crosscheck_clubsandwich.json`](results/crosscheck_clubsandwich.json).
- **The wild-cluster bootstrap** matches `wildboottest` 0.3.2 (WCR11) up to Monte Carlo error
  in all 16 sampled cases with G = 60–300. In the 16 fully enumerated small-G cases, the
  package's p-value always lies between SliceAudit's strict and tie-counting values; the
  package itself has no tie tolerance. See
  [`results/crosscheck_wildboottest.json`](results/crosscheck_wildboottest.json).
- **A defect was found and fixed before the frozen run.** Replicates that tie the observed
  t-statistic in exact arithmetic were being classified by rounding noise. In one small case
  this turned a true p of about 1/8 into 0.0005. Ties are now compared with a relative
  tolerance of 1e-9. `tests/test_inference.py` holds a regression test that fails without the
  fix.
- 38 unit tests cover the engine, selection, firewall and generator. The generator's marginal
  slice means hit their targets within 0.004, and its household ICC hits 0.30 within 0.02.

## Deviations (full text in `SIMULATION_GATE.md`)

- **D1.** N8 never selected a true null, so N8b (a prespecified family at G = 5,000) was added
  before the frozen runs. The owner decides whether N8b may stand in for N8.
- **D2.** N7 was re-run at 100,000 repetitions as a precision check after its frozen result.
  This does not change the decision. Over 37,416 null tests, size at 0.05 was 5.11%
  (4.89%–5.34%) for CR1, 5.11% (4.88%–5.33%) for CR2 and 5.04% (4.82%–5.27%) for `wcr`. All
  three meet G1–G3 at this precision. The frozen CR1/CR2 failure in N7 was Monte Carlo
  imprecision, not demonstrated inflation, but the slight excess over 5% persists. See
  [`results/N7_D2_100k.json`](results/N7_D2_100k.json).

## What it would take to pass

These are protocol decisions for the owner. None of them can be made by re-reading these
results:

1. **Primary interval.** Either adopt the CR2/Satterthwaite t interval as primary, or keep a
   bootstrap and change it, for example to a studentized cluster bootstrap. Then re-run V1–V5
   under a **new root seed**, since these seeds have now been seen.
2. **Primary confirmatory p-value.** `wcr` is the only method that met G1–G3 everywhere (with
   D1). CR1 is the prereg's named candidate. Choose one, and decide whether the D2 result is
   enough to keep CR1 or CR2 in contention.
3. **N8 versus N8b.** Accept or reject D1.
4. **Still open from before:** `delta`, `n_floor`, `k`, eligible features, the minimum cluster
   count (10 is a technical guard only), constant-dollar sensitivity, and fixed-threshold
   sensitivity.

## Limits

- Slice membership comes from a Gaussian copula with equal pairwise overlap. It does not
  reproduce the dependence among ACS AGEP, WKHP, SCHL, COW, OCCP and RELP.
- Household sizes are synthetic profiles. They have not been estimated from the train
  partition.
- S-A and S-B share households and slice memberships but have conditionally independent
  outcomes. Holm is valid under any dependence, so this affects power, not validity.
- Ineligible-at-confirmation slices get `p = 1`. In N6 that happened to 9,232 of 39,026
  selected tests, which partly explains that cell's low size (3.6%–3.8%).
- Survey weights (`PWGTP`) and replicate weights are not part of any cell.
