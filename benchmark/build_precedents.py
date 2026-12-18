"""Build precedent libraries (JSON lines) for ``causal_precedents`` from labelled case files.

    python benchmark/build_precedents.py cases OUT.jsonl CASES.jsonl [...]
    python benchmark/build_precedents.py taxonomy OUT.jsonl TAXONOMY.txt

A taxonomy file is the plain-text export of a worked-case taxonomy in which each case is a
``### CODE | family`` heading followed by a two-column table with rows such as "What it is",
"How it appears in text", "Correct verdict", "Correct relationship" and "Why". Only those fields
are read; anything else in the file (prose, code) is ignored and never executed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_STATUSES = {"SUPPORTED", "REFUTED", "INSUFFICIENT_EVIDENCE", "ASSOCIATION_ONLY", "CONTEXT_DEPENDENT"}


def from_cases(paths: list[Path]) -> list[dict]:
    out = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            case = json.loads(line)
            exp = case.get("expected") or {}
            if exp.get("causal_status") not in _STATUSES:
                continue
            prop = case.get("proposition") or {}
            text = " ".join([case.get("question", "")] + [str(prop.get(k) or "") for k in ("population", "exposure", "comparator", "outcome")]
                            + [f"{s.get('design', '')} {s.get('text', '')}" for s in case.get("sources", [])])
            out.append({"id": case["case_id"], "case_id": case["case_id"], "source": f"{path.name}",
                        "status": exp["causal_status"], "direction": exp.get("direction"),
                        "relationship": exp.get("contradiction_class"), "why": " ".join(exp.get("key_points", [])[-1:]),
                        "text": text})
    return out


_HEAD = re.compile(r"^###\s+([A-Z][A-Z0-9]*-\d+[A-Za-z]?)\s*\|\s*(\S+)")
_ROW = re.compile(r"^\|\s*\*\*([^*|]+)\*\*\s*\|\s*(.*?)\s*\|?\s*$")


def from_taxonomy(path: Path) -> list[dict]:
    out, cur = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _HEAD.match(line)
        if m:
            cur = {"code": m.group(1), "family": m.group(2), "fields": {}}
            out.append(cur)
            continue
        if cur is not None:
            r = _ROW.match(line)
            if r:
                cur["fields"][r.group(1).strip().lower()] = r.group(2).strip()
    rows = []
    for c in out:
        f = c["fields"]
        status = (f.get("correct verdict") or "").split()[0:1]
        if not status or status[0] not in _STATUSES:
            continue
        rel = (f.get("correct relationship") or "").split()[0:1]
        rel = rel[0] if rel and rel[0] not in {"N/A", "NA"} else None
        text = " ".join([c["family"].replace("_", " "), f.get("what it is", ""), f.get("how it appears in text", ""), f.get("why", ""), f.get("common mistake", "")])
        rows.append({"id": c["code"], "source": "taxonomy", "status": status[0], "direction": (f.get("correct direction") or "").split()[0:1][0] if f.get("correct direction") else None,
                     "relationship": rel, "why": f.get("why", "")[:300], "text": text})
    return rows


def main(argv: list[str]) -> int:
    kind, out, *inputs = argv
    rows = from_cases([Path(p) for p in inputs]) if kind == "cases" else from_taxonomy(Path(inputs[0]))
    target = Path(out)
    target.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} precedents written to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
