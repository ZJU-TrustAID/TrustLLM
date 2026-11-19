# -*- coding: utf-8 -*-
"""The chapter's shared detection and plotting policy; no model imports."""
from __future__ import annotations

import math
from copy import deepcopy
from statistics import NormalDist

from datamark.audit import stats

DETECTION_ALPHA = 0.01


def decision_fields(p: float | None, alpha: float = DETECTION_ALPHA) -> dict:
    """Use one threshold for the published decision and statistical details."""
    valid = (isinstance(p, (int, float)) and not isinstance(p, bool)
             and math.isfinite(p) and 0 <= p <= 1)
    return {"alpha": alpha,
            "decision": ("watermarked" if p < alpha else "clean") if valid else None}


def normalize_detection(detection: dict, alpha: float = DETECTION_ALPHA) -> dict:
    """Recalculate alpha-dependent values without changing stored observations.

    Reports are read as evidence, never overwritten by the demo builders.  The
    previous threshold and its quantile recover the standard error at the best
    precision available in old reports; newer reports store it explicitly.
    """
    result = deepcopy(detection)
    detail = result.setdefault("detail", {})
    if "threshold_delta" in detail:
        df = int(detail.get("df", 0) or 0)
        standard_error = detail.get("standard_error")
        if standard_error is None:
            previous_alpha = detail.get("alpha", result.get("alpha"))
            if df < 1 and detail["threshold_delta"] == 0:
                standard_error = 0.0
            elif df < 1 or not isinstance(previous_alpha, (int, float)) or not 0 < previous_alpha < 1:
                raise ValueError("A mean-difference threshold requires its degrees of freedom and alpha")
            else:
                standard_error = float(detail["threshold_delta"]) / stats.t_quantile(1 - previous_alpha, df)
        if not math.isfinite(standard_error) or standard_error < 0:
            raise ValueError("Invalid standard error for mean-difference threshold")
        detail["standard_error"] = standard_error
        critical = stats.t_quantile(1 - alpha, df) if df >= 1 else NormalDist().inv_cdf(1 - alpha)
        detail["threshold_delta"] = round(critical * standard_error, 6)
    result.update(decision_fields(result.get("p_value"), alpha))
    detail["alpha"] = alpha
    for item in (result, detail):
        item.pop("source_alpha", None)
        item.pop("source_decision", None)
    evidence = detail.get("evidence", {})
    if evidence.get("kind") == "cumulative":
        evidence["band_alpha"] = alpha
        evidence["critical_z"] = NormalDist().inv_cdf(1 - alpha / 2)
    return result
