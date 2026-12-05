# C001: replication-level uncertainty for G2

**Status: implemented as a diagnostic; not yet binding.**

## Problem

The G2 estimand is the pooled marginal rejection rate among selected true-null slice tests. Those tests are not independent Bernoulli observations: several may come from the same discovery and confirmation replay, share the selected family, and share the generated samples. The historical Clopper-Pearson interval treats the pooled tests as independent and can therefore understate Monte Carlo uncertainty.

## Candidate estimator

For replay replication r, retain the number of selected true-null tests n_r and the number of those tests rejected at 0.05, x_r. The point estimate remains the pooled rate:

    p_hat = sum_r x_r / sum_r n_r.

The candidate 95% interval resamples whole independent replay replications with replacement. For each bootstrap draw b, calculate:

    p_hat_b = sum_r* x_r* / sum_r* n_r*.

This preserves all dependence among null tests within a replay and retains the pooled-test estimand by weighting each resampled replay by its number of selected null tests. The implementation uses a deterministic seed and 9,999 percentile-bootstrap draws.

## Compatibility and gate status

- The historical marginal_alpha_ci and R1 G2 decision are retained unchanged for auditability.
- marginal_alpha_replication_ci and G2_replication_candidate are reported separately.
- The candidate result is explicitly non-binding. R1 remains the frozen NOT PASSED result.
- This code change does not authorize an R1 reinterpretation or M0.2.
- Before a new gate run, the owner must approve and freeze a new revision defining whether this interval replaces the historical G2 interval, the acceptance rule, and the required cells.
- New cache namespaces prevent old chunk files without per-replication counts from being reused.

## Validation

Unit tests cover deterministic output, interval bounds, invalid count rejection, and empty-null replications. Full CI must pass before the candidate is considered ready for a new frozen run.
