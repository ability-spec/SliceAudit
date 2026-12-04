# M0 Simulation Gate: frozen acceptance criteria

**Status: criteria frozen 2026-11-30, before any run of the code that evaluates them.**
This file is committed before the inference engine and its results, so the git history shows
that the cells, thresholds and seeds below were fixed first. If any of them changes after a
result has been seen, the change must be recorded in the deviation log at the end of this file
together with the reason, and every affected cell must be re-run in full.

Passing this gate means only that the confirmation p-values and the primary interval behave as
claimed **on the synthetic designs below**. It does not freeze the preregistration, does not
settle the owner TODOs in `prereg.yaml`, and does not authorise opening discovery or
confirmation data. G0 additionally needs the owner decisions listed in
`PROTOCOL_REVISIONS.md` section 8.

## What is being tested

The end-to-end replay of the registered pipeline on synthetic household-clustered data:

1. Draw an independent **discovery** sample and **confirmation** sample of `G` households each.
2. For two scenarios (S-A, S-B) that share the same households and slice memberships, draw
   per-person paired correctness differences `d_i = 1[v2 correct] - 1[v1 correct]`.
3. Discovery: a candidate slice is eligible when `n_S >= n_floor`, it has at least 10 household
   clusters (technical guard only), and `Delta_S < 0`. Rank eligible slices by the most negative
   CR2 t-statistic; greedily select up to `k = 3` per scenario, skipping a candidate whose
   person-level Jaccard overlap with an already selected slice exceeds 0.5.
4. Commit the selection, then test each selected slice once on the confirmation sample with
   each candidate one-sided p-value method. A selected slice that is ineligible on the
   confirmation sample (below `n_floor` or fewer than 10 clusters) gets `p = 1`.
5. Apply Holm at `alpha = 0.05` across the whole selected family (both scenarios, at most 6).

Candidate confirmatory p-value methods (all are computed in every repetition, on the same data):

| Id | Method |
|---|---|
| `cr1` | Cluster-robust Wald t, ratio-estimator sandwich with `G/(G-1)`, one-sided t with `G-1` df (prereg primary candidate) |
| `cr2` | Bell-McCaffrey CR2 variance with Satterthwaite degrees of freedom (Imbens-Kolesar form, working independence) |
| `wcr` | Null-restricted wild-cluster bootstrap-t, Rademacher weights, `B = 9,999`, studentized with CR1, lower-tail p with plus-one correction |

Primary interval: household-cluster (pairs) bootstrap percentile interval for the
person-weighted `Delta_S`, two-sided 95%, `B = 1,999`, resampling whole households.

## Synthetic design

Common settings unless a cell overrides them:

| Setting | Value |
|---|---|
| Candidate slices per scenario | 6, prevalences 0.45, 0.40, 0.35, 0.35, 0.30, 0.30 |
| Slice membership | Gaussian copula; equicorrelated latent overlap `rho_o`; household share of the latent `rho_m = 0.5` |
| Household size profile | `moderate`: sizes 1-6 with probabilities 0.25, 0.30, 0.17, 0.15, 0.08, 0.05 |
| Paired outcome | Household Dirichlet over (broken, tie, corrected) with mean (q/2, 1-q, q/2), concentration `1/ICC - 1`, so the household ICC of `d` equals ICC exactly before slice effects |
| Discordance rate `q` | 0.10 |
| Slice effects | Person-level tilt `s_i = sum_k beta_k 1[i in S_k]`, with `beta` solved exactly from the bivariate-normal co-membership matrix so every slice's marginal mean equals its target |
| Alternative effect | -2 percentage points on slices {0, 2, 4} in S-A and {1, 3, 5} in S-B (partial-null cells only) |
| `n_floor` | 200 people |
| Other size profiles | `right_skewed`: sizes 1-12, probabilities 0.30, 0.24, 0.13, 0.10, 0.07, 0.05, 0.04, 0.03, 0.02, 0.01, 0.005, 0.005 |

These are synthetic choices. They are not estimated from ACS PUMS and do not reproduce the
dependence of AGEP, WKHP, SCHL, COW, OCCP or RELP.

### Null cells (20,000 repetitions each)

| Cell | Null | G per split | ICC | `rho_o` | Sizes | Other |
|---|---|---:|---:|---:|---|---|
| N1 | complete | 300 | 0.15 | 0.5 | moderate | baseline |
| N2 | complete | 300 | 0.30 | 0.1 | moderate | worst screening upper bound so far |
| N3 | complete | 300 | 0.30 | 0.5 | right_skewed | heavy household sizes |
| N4 | complete | 300 | 0.30 | 0.5 | moderate | `rho_m = 1.0` (household-constant membership) |
| N5 | complete | 300 | 0.15 | 0.5 | moderate | sparse discordance `q = 0.03` |
| N6 | complete | 200 | 0.15 | 0.5 | moderate | slices near `n_floor`, about 70-110 clusters |
| N7 | partial | 1,000 | 0.15 | 0.5 | moderate | 3 null + 3 alternative per scenario |
| N8 | partial | 5,000 | 0.15 | 0.5 | moderate | the cell that showed 7/100 FWER in screening |

### Coverage cells (20,000 repetitions each)

Prespecified slices, no discovery selection. Scenario S-A of the partial-null design, so three
slices have true `Delta_S = -0.02` and three have `Delta_S = 0`. Coverage is evaluated for every
slice with at least 10 clusters in the repetition.

| Cell | G | ICC | Sizes | Other |
|---|---:|---:|---|---|
| V1 | 300 | 0.15 | moderate | |
| V2 | 300 | 0.30 | right_skewed | |
| V3 | 300 | 0.15 | moderate | `q = 0.03` |
| V4 | 200 | 0.15 | moderate | |
| V5 | 5,000 | 0.15 | moderate | |

## Acceptance rules

All intervals on Monte Carlo rates are exact Clopper-Pearson 95% intervals.

- **G1 (family-wise error, binding).** In every null cell, the Holm family-wise error rate
  (complete null) or strong FWER (any false rejection among true-null selected tests, partial
  null) has upper bound `<= 0.055`.
- **G2 (marginal size, binding).** In every null cell, the rejection rate at `alpha = 0.05`
  among selected true-null confirmation tests has upper bound `<= 0.055`.
- **G3 (tail size, binding).** In every null cell, the rejection rate at `alpha / 6` (the
  first Holm step) among selected true-null confirmation tests has point estimate
  `<= 1.2 * alpha / 6 = 0.0100`.
- **G4 (coverage, binding).** In every coverage cell and for every slice, the primary interval's
  coverage has lower bound `>= 0.94`.
- **Reported, not binding:** power (any selected alternative rejected; per selected
  alternative), mean family size, the share of repetitions with an empty family, CR2-t interval
  coverage, and per-method degenerate-variance counts.

**Gate decision.** The Simulation Gate passes when at least one p-value method meets G1-G3 in
all eight null cells **and** the primary interval meets G4 in all five coverage cells. If only a
method other than `cr1` passes, the gate passes *conditional on* an owner-approved protocol
revision that names that method as primary. Otherwise the gate is **not passed**, and the
report says which cell and rule failed.

## Randomness and reproducibility

- Root seed `20261130`. Cell `j` (N1..N8 = 0..7, V1..V5 = 100..104) uses
  `numpy.random.SeedSequence(20261130, spawn_key=(j,))`, spawned once per repetition.
- Within a repetition, household IDs are integers sorted ascending, and every vector of cluster
  scores and every bootstrap weight matrix is ordered by that sort.
- Every cell is run in full once. No seed is re-drawn, and no cell is dropped or added after
  results are seen.

## Deviation log

### D1 (2026-11-30, after a 200-repetition smoke run, before the frozen runs)

**What was seen.** In the smoke run, N8 (G = 5,000, partial null) selected the three
alternative slices in each scenario every time and never selected a true-null slice. With no
true-null test in the family, strong FWER is trivially 0 and G2/G3 have no data: the
Clopper-Pearson interval for 0 rejections out of 0 tests is [0, 1].

**What stays frozen.** N8 is run and reported exactly as specified. Read literally, its G2 and
G3 upper bound or point estimate cannot be shown to meet the thresholds, so **N8 fails G2/G3 by
non-evaluability, and under the frozen decision rule the gate cannot pass.** This file does not
re-label that as a pass.

**What is added.** A supplementary cell **N8b**: the same design as N8, but confirmation-only
with a prespecified family of all six S-A slices (three true nulls at 0, three at -2 pp), Holm
across the six, same p-value methods, same eligibility, same rules G1-G3. Seed index 8. Because
discovery and confirmation samples are independent, selection cannot change the conditional
null distribution of a confirmation p-value, so N8b tests exactly the property N8 was meant to
test at G = 5,000.

**Owner decision needed.** Whether N8b may stand in for N8 on G2/G3. Results are reported both
ways.

### D2 (2026-11-30, after the frozen N7 result)

**What was seen.** In N7 (G = 1,000, partial null) discovery mostly selects alternatives, so the
20,000 repetitions produced only 7,514 true-null confirmation tests. CR1 and CR2 rejected 385 of
them at 0.05 (5.12%, interval 4.64%–5.65%) and fail G2 on the upper bound; WCR rejected 372
(4.95%, upper 5.47%) and passes.

**What is added.** A precision extension: N7 re-run at 100,000 repetitions (seeds 0-99,999 of
the same seed index, so the frozen 20,000 are its first fifth). It is reported to show whether
the CR1/CR2 failure is inflation or Monte Carlo imprecision. **It does not change the frozen
decision**, which uses the 20,000-repetition result only.

**Result (recorded after the run).** 37,416 null tests. Size at 0.05: CR1 5.11%
(4.89%–5.34%), CR2 5.11% (4.88%–5.33%), `wcr` 5.04% (4.82%–5.27%). All three meet G1–G3 at
this precision.
