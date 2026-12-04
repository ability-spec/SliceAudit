# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SliceAudit contributors
"""SliceAudit statistical core.

The core depends only on NumPy and SciPy. It never imports the ManimGX renderer, and it never
reads PUMS data by itself: callers pass arrays or data frames they are allowed to touch.
"""

from sliceaudit.inference import (
    ClusterScores,
    TestResult,
    cluster_bootstrap_ci,
    cluster_scores,
    cr1_test,
    cr2_test,
    holm,
    mcnemar_exact_sensitivity,
    sign_flip_screen,
    wild_cluster_bootstrap_family,
)

__all__ = [
    "ClusterScores",
    "TestResult",
    "cluster_bootstrap_ci",
    "cluster_scores",
    "cr1_test",
    "cr2_test",
    "holm",
    "mcnemar_exact_sensitivity",
    "sign_flip_screen",
    "wild_cluster_bootstrap_family",
]
