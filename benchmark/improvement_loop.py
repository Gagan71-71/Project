#!/usr/bin/env python3
"""Experiment ledger for the improvement loop: baseline, hypotheses, ablations, gates, stopping.

Rules enforced in code rather than left to discipline:

* The baseline is written once and never overwritten.
* Experiments are compared on the development split. The holdout split may be scored once per
  experiment, and only after the experiment has been frozen (its config hash recorded); a second
  holdout look is refused.
* A change is kept only if it improves the target metric on development, adds no critical error,
  regresses no tracked metric beyond tolerance, and does not lose on holdout.
* The loop stops when gates are met, the budget is spent, or no tested change helped.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import adjudication_cases as ac

TRACKED = ("status", "direction", "class", "direct_vs_heterogeneity", "locators", "direction_when_determinable")
TOLERANCE = 0.0          # any drop in a tracked metric counts as a regression
DEFAULT_BUDGET = 6       # experiments per run

# Failure -> complementary components to try. Hypotheses only; each must earn its place in an ablation.
PAIRINGS = {
    "wrong_direction": ["proposition-level effect extraction", "intervention/comparator/outcome role alignment",
                        "direction-specific scientific NLI check"],
    "unsupported_causal_upgrade": ["study-design gate before SUPPORTED", "association-language detector",
                                   "evidence sufficiency classifier"],
    "false_direct_contradiction": ["estimand matching (population, outcome, time, dose)", "confidence-interval overlap",
                                   "heterogeneity classifier"],
    "missed_direct_contradiction": ["direction extraction per source before comparison", "comparability check"],
    "nonsignificance_as_equivalence": ["CI-width / margin check", "abstention policy for imprecise nulls"],
    "double_counted_cohort": ["cohort identity resolver (site, years, sample size, registry id)"],
    "fabricated_source": ["citation-level provenance check against supplied source ids"],
    "status_wrong": ["evidence sufficiency classifier", "independent verification pass"],
    "class_wrong": ["contradiction taxonomy classifier with scope differences surfaced"],
    "no_quote_selected": ["looser quote selection (synonyms, outcome paraphrase)", "query expansion of entity names"],
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.rows = [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()] if self.path.exists() else []

    def _append(self, row: dict[str, Any]) -> dict[str, Any]:
        row = {"at_utc": now(), **row}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        self.rows.append(row)
        return row

    def baseline(self) -> dict[str, Any] | None:
        return next((r for r in self.rows if r["kind"] == "baseline"), None)

    def record_baseline(self, candidate: str, scores: Mapping[str, Any], *, commit: str, manifest_sha256: str) -> dict[str, Any]:
        if self.baseline():
            raise RuntimeError("baseline already recorded; it is immutable")
        return self._append({"kind": "baseline", "candidate": candidate, "commit": commit, "manifest_sha256": manifest_sha256,
                             "dev": split_metrics(scores, candidate, "development"), "errors": crit(scores, candidate, "development")})

    def experiments(self) -> list[dict[str, Any]]:
        return [r for r in self.rows if r["kind"] == "experiment"]

    def record_experiment(self, exp_id: str, *, hypothesis: Mapping[str, Any], config: Mapping[str, Any],
                          scores: Mapping[str, Any], candidate: str, commit: str, target: str = "status",
                          runtime_seconds: float = 0.0) -> dict[str, Any]:
        if any(r["exp_id"] == exp_id for r in self.experiments()):
            raise RuntimeError(f"experiment {exp_id} already recorded")
        base = self.baseline()
        if not base:
            raise RuntimeError("record the baseline first")
        dev, errs = split_metrics(scores, candidate, "development"), crit(scores, candidate, "development")
        verdict = decide(base["dev"], base["errors"], dev, errs, target)
        return self._append({"kind": "experiment", "exp_id": exp_id, "hypothesis": dict(hypothesis), "config": dict(config),
                             "config_sha256": ac.canonical_hash(config), "commit": commit, "candidate": candidate,
                             "dev": dev, "errors": errs, "verdict": verdict, "runtime_seconds": runtime_seconds})

    def record_holdout(self, exp_id: str, scores: Mapping[str, Any], candidate: str,
                       baseline_scores: Mapping[str, Any]) -> dict[str, Any]:
        exp = next((r for r in self.experiments() if r["exp_id"] == exp_id), None)
        if not exp:
            raise RuntimeError("holdout may only score a recorded (frozen) experiment")
        if any(r["kind"] == "holdout" and r["exp_id"] == exp_id for r in self.rows):
            raise RuntimeError(f"holdout already used for {exp_id}; a second look is refused")
        new, old = split_metrics(scores, candidate, "holdout"), split_metrics(baseline_scores, candidate, "holdout")
        new_e, old_e = crit(scores, candidate, "holdout"), crit(baseline_scores, candidate, "holdout")
        v = decide(old, old_e, new, new_e, exp["verdict"]["target"])
        return self._append({"kind": "holdout", "exp_id": exp_id, "baseline": old, "new": new, "verdict": v,
                             "generalises": v["keep"] or (not v["regressions"] and not v["new_critical_errors"])})

    def record_stop(self, reason: str, *, detail: str, escalation: list[str]) -> dict[str, Any]:
        """Close the run with an explicit reason and what would be needed to continue."""
        return self._append({"kind": "stop", "reason": reason, "detail": detail, "escalation": escalation})

    def stop_reason(self, *, budget: int = DEFAULT_BUDGET, gates_met: bool = False) -> str | None:
        exps = self.experiments()
        if gates_met:
            return "gates_met"
        if len(exps) >= budget:
            return "budget_exhausted"
        recent = exps[-3:]
        if len(recent) == 3 and not any(r["verdict"]["keep"] for r in recent):
            return "no_improvement_in_last_3"
        return None


def split_metrics(scores: Mapping[str, Any], candidate: str, split: str) -> dict[str, float | None]:
    rows = [p for p in scores["candidates"].get(candidate, {}).get("per_case", []) if p["split"] == split]
    if not rows:
        return {}
    out = {"status": sum(p["status_ok"] for p in rows) / len(rows), "direction": sum(p["direction_ok"] for p in rows) / len(rows)}
    con = [p for p in rows if p["class_ok"] is not None]
    if con:
        out["class"] = sum(p["class_ok"] for p in con) / len(con)
    out["n"] = len(rows)
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in out.items()}


def crit(scores: Mapping[str, Any], candidate: str, split: str) -> dict[str, int]:
    rows = [p for p in scores["candidates"].get(candidate, {}).get("per_case", []) if p["split"] == split]
    return dict(Counter(e for p in rows for e in p["critical_errors"]))


def decide(old: Mapping[str, Any], old_e: Mapping[str, int], new: Mapping[str, Any], new_e: Mapping[str, int],
           target: str) -> dict[str, Any]:
    regressions = [k for k in TRACKED if k in old and k in new and old[k] is not None and new[k] is not None
                   and new[k] < old[k] - TOLERANCE]
    added = {k: new_e.get(k, 0) - old_e.get(k, 0) for k in set(new_e) | set(old_e) if new_e.get(k, 0) > old_e.get(k, 0)}
    gain = (new.get(target) or 0) - (old.get(target) or 0)
    keep = gain > 0 and not regressions and not added
    return {"target": target, "gain": round(gain, 4), "regressions": regressions, "new_critical_errors": added, "keep": keep}


def hypotheses(scores: Mapping[str, Any], candidate: str, split: str = "development") -> list[dict[str, Any]]:
    """Pairing hypotheses from the observed failures, most frequent first. Uses development cases only."""
    rows = [p for p in scores["candidates"].get(candidate, {}).get("per_case", []) if p["split"] == split]
    failures = Counter()
    examples: dict[str, list[str]] = {}
    for p in rows:
        kinds = list(p["critical_errors"])
        if not p["status_ok"]:
            kinds.append("status_wrong")
        if p["class_ok"] is False:
            kinds.append("class_wrong")
        if p.get("quotes_cited") == 0 and p["got"].get("causal_status") == "INSUFFICIENT_EVIDENCE":
            kinds.append("no_quote_selected")
        for k in kinds:
            failures[k] += 1
            examples.setdefault(k, []).append(p["case_id"])
    return [{"failure": k, "count": n, "cases": examples[k][:8], "pairings": PAIRINGS.get(k, []),
             "acceptance": "development gain on the target metric, no new critical error, no tracked regression, "
                           "then no loss on the one-time holdout"} for k, n in failures.most_common()]
