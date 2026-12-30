"""What a project already holds about its papers, as input for the assistant and for drafting.

Pure and offline. Everything comes from the saved project and is labelled by origin: the
researcher's own focus, notes and review, or a model's earlier reading. None of it is
citable evidence; answers still cite passages of the papers themselves.
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterable, Mapping

from . import paper_checks as pc
from . import section_analysis as sa

USES = ("Supports my argument", "Challenges my argument", "Method to reuse", "Background", "Dataset to reuse")
DECISIONS = ("Include in my study", "Exclude from my study")
MAX_CHARS = 6000  # keeps the record well inside the local model's 8192-token window
MODEL_READING = "model reading, draft, not reviewed"
MODEL_READING_FINAL = "model reading, saved as final by the researcher"


def _clip(value: Any, limit: int = 240) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def focus_of(item: Mapping[str, Any]) -> dict[str, Any]:
    """The researcher's own focus on a saved paper; empty when none was written."""
    saved = item.get("focus") or {}
    out: dict[str, Any] = {k: _clip(saved.get(k), 400) for k in ("question", "points", "careful")
                           if str(saved.get(k) or "").strip()}
    uses = [u for u in saved.get("uses") or [] if u in USES]
    if uses:
        out["uses"] = uses
    if saved.get("decision") in DECISIONS:
        out["decision"] = saved["decision"]
        if str(saved.get("reason") or "").strip():
            out["reason"] = _clip(saved["reason"], 400)
    return out


def decision_counts(items: list[Mapping[str, Any]]) -> dict[str, int]:
    """How many saved papers the researcher included, excluded, or has not decided on."""
    made = [focus_of(item).get("decision") for item in items]
    include, exclude = (made.count(choice) for choice in DECISIONS)
    return {"include": include, "exclude": exclude, "undecided": len(made) - include - exclude}


def _analysis(item: Mapping[str, Any]) -> dict[str, Any]:
    rows = [h for h in item.get("history") or []
            if h.get("kind") == "Full paper analysis" and h.get("status") != "failed" and h.get("result")]
    if not rows:
        return {}
    entry = max(rows, key=lambda h: (h.get("status") == "final", h.get("at", "")))
    result = entry["result"]
    out: dict[str, Any] = {"status": MODEL_READING_FINAL if entry.get("status") == "final" else MODEL_READING}
    claims = [{"claim": _clip(c.get("statement")), "page": c.get("page")}
              for c in result.get("claims") or [] if c.get("statement")]
    causal = [{"claim": _clip(f"{c.get('cause')} → {c.get('effect')} ({c.get('relationship_type')})"),
               "page": c.get("page")} for c in result.get("causal") or [] if c.get("cause")]
    sections = [{"about": name, "finding": _clip(row.get("summary"), 160), "page": row.get("page")}
                for name, found in (result.get("sections") or {}).items() for row in found or []]
    counts = [{"about": b.get("section"), "by": _clip(b.get("group_by"), 80), "imbalance": b.get("level"),
               "counts": _clip(", ".join(f"{g['label']} {g['count']}" for g in b.get("groups") or []), 160),
               "page": b.get("page")} for b in sa.sample_counts(result)]
    out.update({k: v[:8] for k, v in (("group_counts", counts), ("claims", claims), ("causal_claims", causal),
                                      ("methods_and_data", sections)) if v})
    study = {k: v for k, v in (result.get("study") or {}).items() if v not in (None, "")}
    study.update(item.get("integrity_corrections") or {})  # the researcher's correction wins
    if study:
        out["study_facts"] = {k: _clip(v, 100) for k, v in study.items()}
    return out


def _review(item: Mapping[str, Any]) -> dict[str, Any]:
    """What the researcher judged, corrected or dismissed."""
    out: dict[str, Any] = {}
    appraisal = item.get("appraisal") or {}
    ratings = [{"concern": name.replace("_", " "), "risk": row.get("risk"), "reason": _clip(row.get("rationale"))}
               for name, row in (appraisal.get("domains") or {}).items()]
    if ratings:
        out["appraisal"] = {"reviewer": appraisal.get("reviewer_id"), "ratings": ratings}
    if item.get("integrity_corrections"):
        out["corrections"] = {k: _clip(v, 100) for k, v in item["integrity_corrections"].items()}
    if item.get("resolved_warnings"):
        out["warnings_resolved"] = [_clip(v, 120) for v in item["resolved_warnings"].values()]
    return out


def paper_record(item: Mapping[str, Any], note: str = "") -> dict[str, Any]:
    """Everything saved about one paper besides its own text."""
    record: dict[str, Any] = {"title": _clip(item.get("title") or "Untitled paper", 160), "year": item.get("year")}
    if item.get("from_project"):
        record["from_project"] = item["from_project"]
    if pc.is_retracted(item):
        record["retracted"] = True
    warnings = [_clip(w.get("text"), 160) for w in pc.open_warnings(item)] if item.get("paper_check") else []
    if warnings:
        record["open_warnings"] = warnings
    if focus_of(item):
        record["researcher_focus"] = focus_of(item)
    note = note or item.get("researcher_note")
    if str(note or "").strip():
        record["researcher_note"] = _clip(note, 400)
    if _review(item):
        record["human_review"] = _review(item)
    if _analysis(item):
        record["earlier_analysis"] = _analysis(item)
    return record


def _intent(project: Mapping[str, Any]) -> dict[str, Any]:
    """Saved questions and the intent-alignment (IASR) and research-direction (PRI) runs."""
    out: dict[str, Any] = {}
    questions = list(dict.fromkeys(_clip(s.get("query"), 200) for s in project.get("searches") or [] if s.get("query")))
    if questions:
        out["searched_questions"] = questions[-8:]
    alignment = []
    for run in (project.get("iasr_runs") or [])[-3:]:
        result = run.get("result") or {}
        for evaluation in result.get("evaluations") or []:
            ranked = sorted(evaluation.get("papers") or [], key=lambda r: -(r.get("alignment_score_0_100") or 0))
            alignment.append({"interpretation": _clip(evaluation.get("interpretation")),
                              "best_aligned": [{"paper_id": r.get("paper_id"), "score": r.get("alignment_score_0_100"),
                                                "status": r.get("evidence_status")} for r in ranked[:3]]})
    if alignment:
        out["intent_alignment"] = alignment[-6:]
    return out


def _other_analyses(project: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for artifact in project.get("artifacts") or []:
        payload = artifact.get("payload") or {}
        if artifact.get("type") == "source_document" or payload.get("history_id"):
            continue  # documents are read as paper text; history results are listed with their paper
        row: dict[str, Any] = {"kind": str(artifact.get("type") or "").replace("_", " "),
                               "title": _clip(artifact.get("title"), 120)}
        summary = payload.get("summary")
        if isinstance(summary, Mapping) and summary.get("verdict"):
            row["verdict"] = summary["verdict"]
        if payload.get("question"):
            row["question"] = _clip(payload["question"], 160)
        if payload.get("review_corrections"):
            row["human_corrections"] = [_clip(json.dumps(c, ensure_ascii=False, default=str), 200)
                                        for c in payload["review_corrections"][-3:]]
        rows.append(row)
    return rows[-12:]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.casefold())}


def _size(data: Any) -> int:
    return len(json.dumps(data, ensure_ascii=False, default=str))


def project_context(project: Mapping[str, Any] | None, papers: Iterable[Mapping[str, Any]], *,
                    question: str = "", notes: Mapping[str, str] | None = None,
                    max_chars: int = MAX_CHARS) -> dict[str, Any]:
    """The record for these papers plus the project's intent and other analyses, within ``max_chars``.

    Papers that share words with the question come first. When the record is too large,
    model output is dropped before anything the researcher wrote.
    """
    project, notes, asked = project or {}, notes or {}, _words(question)
    records = []
    for item in papers:
        record = paper_record(item, notes.get(str(item.get("id")), ""))
        if set(record) - {"title", "year", "from_project"}:
            records.append(record)
    records.sort(key=lambda r: -len(asked & _words(json.dumps(r, default=str))))
    context: dict[str, Any] = {"project": project.get("name"), **_intent(project),
                               "papers": records, "other_analyses": _other_analyses(project)}
    context = json.loads(json.dumps(context, ensure_ascii=False, default=str))
    trimmed = False

    def drop(key: str) -> bool:
        for record in reversed(context["papers"]):
            if record.get("earlier_analysis", {}).pop(key, None) is not None:
                return True
        return False

    for key in ("methods_and_data", "group_counts", "study_facts", "causal_claims", "claims"):
        while _size(context) > max_chars and drop(key):
            trimmed = True
    for key in ("other_analyses", "searched_questions", "intent_alignment", "papers"):
        while _size(context) > max_chars and context.get(key):
            context[key].pop()
            trimmed = True
    if trimmed:
        context["note"] = "Part of the project record was left out to fit the model."
    return {k: v for k, v in context.items() if v}


def listing(context: Mapping[str, Any]) -> list[str]:
    """The record as plain lines, for showing it without a model."""
    lines = []
    for record in context.get("papers") or []:
        name = record["title"] + (f" [{record['from_project']}]" if record.get("from_project") else "")
        if record.get("retracted"):
            lines.append(f"{name}: RETRACTED.")
        focus = record.get("researcher_focus") or {}
        if focus:
            lines.append(f"{name}: your focus: " + "; ".join(
                ", ".join(v) if isinstance(v, list) else str(v) for v in focus.values()))
        if record.get("researcher_note"):
            lines.append(f"{name}: your note: {record['researcher_note']}")
        review = record.get("human_review") or {}
        for row in (review.get("appraisal") or {}).get("ratings", []):
            lines.append(f"{name}: your appraisal: {row['concern']}, {row['risk']} ({row['reason']})")
        for key, value in (review.get("corrections") or {}).items():
            lines.append(f"{name}: your correction: {key.replace('_', ' ')} = {value}")
        analysis = record.get("earlier_analysis") or {}
        for claim in (analysis.get("claims") or [])[:3]:
            lines.append(f"{name}: {analysis['status']}: {claim['claim']} (p. {claim['page']})")
    for run in context.get("intent_alignment") or []:
        lines.append(f"Intent alignment: {run['interpretation']}")
    return lines
