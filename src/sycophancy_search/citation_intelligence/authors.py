"""Conservative author disambiguation and a co-author network built on it.

Rules (precision over recall; homonyms must not merge):

1. A syntactically valid ORCID (ISO 7064 mod 11-2 checksum) is authoritative:
   mentions with the same ORCID are one person; different ORCIDs are never merged.
2. Without ORCID, two mentions on *different* works are linked only when
   (a) the normalized family name and the full first given name agree (initials
   alone never link), (b) middle initials, where both are present, agree,
   (c) they share two co-authors by full-name key, or one co-author plus a
   normalized affiliation (a single shared co-author *name* is weak evidence
   because that name is itself undisambiguated), and (d) their
   affiliations do not contradict each other (both present and disjoint blocks
   the link). Shared affiliation alone is NOT sufficient (large institutions
   contain homonyms).
3. A mention without ORCID that would link to more than one ORCID entity, or
   a linked component that ends up containing two ORCIDs, is not merged:
   all its non-ORCID mentions stay as separate singletons flagged ``ambiguous``.
4. Mentions of the same work reported by several providers are collapsed by
   ORCID or by identical full-name key, unless a single provider record lists
   that name twice (genuine same-name co-authors stay separate).

Provider-assigned author IDs (e.g. OpenAlex author IDs) are themselves
algorithmic and are recorded but not used to merge.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any

from .identity import _UnionFind, resolve_identities, split_person_name, _norm_name_text

SCHEMA_VERSION = "coauthor_network/1.0"
_ORCID_RX = re.compile(r"([0-9]{4})-?([0-9]{4})-?([0-9]{4})-?([0-9]{3}[0-9X])$", re.I)


def normalize_orcid(value: Any) -> str:
    """Return ``0000-0000-0000-000X`` form if the checksum is valid, else ""."""
    # NFKC folds full-width digits/letters to ASCII before the ASCII-only check.
    text = unicodedata.normalize("NFKC", str(value or "")).strip().upper()
    text = text.removeprefix("HTTPS://ORCID.ORG/").removeprefix("HTTP://ORCID.ORG/").removeprefix("ORCID:").strip()
    m = _ORCID_RX.fullmatch(text)
    if not m:
        return ""
    digits = "".join(m.groups())
    total = 0
    for ch in digits[:-1]:
        total = (total + int(ch)) * 2
    check = (12 - total % 11) % 11
    expected = "X" if check == 10 else str(check)
    if digits[-1] != expected:
        return ""
    return "-".join(m.groups())


def _name_key(name: Any) -> dict[str, Any]:
    family, given = split_person_name(name)
    first = given[0] if given else ""
    full = bool(family) and len(first) > 1
    middle = tuple(t[0] for t in given[1:])
    return {"family": family, "first": first, "middle_initials": middle, "full": full,
            "key": f"{family}|{first}" if full else ""}


def _affiliations(item: dict[str, Any]) -> set[str]:
    out = set()
    raw = item.get("affiliations") or item.get("institutions") or item.get("affiliation") or []
    if isinstance(raw, (str, dict)):
        raw = [raw]
    for a in raw:
        if isinstance(a, dict):
            a = a.get("display_name") or a.get("name") or a.get("raw_affiliation_string") or ""
        norm = _norm_name_text(a).replace(",", " ")
        norm = " ".join(norm.split())
        if norm:
            out.add(norm)
    for s in item.get("raw_affiliation_strings") or []:
        norm = " ".join(_norm_name_text(s).replace(",", " ").split())
        if norm:
            out.add(norm)
    return out


def _author_items(record: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Return author items or None when the record supplies no author list."""
    for field in ("authorships", "authors", "author"):
        # An empty list is "no author data", not "a work with zero authors".
        if field not in record or record[field] in (None, "", [], ()):
            continue
        raw = record[field]
        if isinstance(raw, str):
            raw = [a for a in raw.split(";") if a.strip()]
        items = []
        for a in raw if isinstance(raw, list) else []:
            if isinstance(a, dict):
                inner = a.get("author") if isinstance(a.get("author"), dict) else {}
                name = (a.get("display_name") or a.get("name") or inner.get("display_name")
                        or " ".join(filter(None, [a.get("given"), a.get("family")])))
                orcid = a.get("orcid") or a.get("ORCID") or inner.get("orcid")
                items.append({"name": str(name or "").strip(), "orcid_raw": orcid, "affiliations": _affiliations(a),
                              "provider_author_id": inner.get("id") or a.get("authorId")})
            else:
                items.append({"name": str(a).strip(), "orcid_raw": None, "affiliations": set(),
                              "provider_author_id": None})
        return items
    return None


def disambiguate_authors(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Cluster author mentions into conservative person entities."""
    clean = [r if isinstance(r, dict) else {} for r in records]
    works = resolve_identities(clean)
    rec2work = works["record_to_cluster"]
    stats = {"records": len(records), "records_without_author_list": 0, "mentions_raw": 0,
             "mentions_without_name": 0, "invalid_orcids": 0, "orcid_conflicts_within_work": 0}

    # Step 0: collect raw mentions and collapse cross-provider duplicates within a work.
    per_work: dict[str, list[dict[str, Any]]] = {}
    for i, r in enumerate(clean):
        items = _author_items(r)
        if items is None or i not in rec2work:
            stats["records_without_author_list"] += 1
            continue
        names_in_record = [_name_key(it["name"])["key"] for it in items]
        for pos, it in enumerate(items):
            stats["mentions_raw"] += 1
            if not it["name"]:
                stats["mentions_without_name"] += 1
                continue
            orcid = normalize_orcid(it["orcid_raw"]) if it["orcid_raw"] else ""
            if it["orcid_raw"] and not orcid:
                stats["invalid_orcids"] += 1
            nk = _name_key(it["name"])
            per_work.setdefault(rec2work[i], []).append({
                "work": rec2work[i], "name": it["name"], "orcid": orcid, "name_key": nk,
                "affiliations": it["affiliations"], "provider_author_id": it["provider_author_id"],
                "dup_name_in_record": bool(nk["key"]) and names_in_record.count(nk["key"]) > 1})
    mentions: list[dict[str, Any]] = []
    for work in sorted(per_work):
        raw = sorted(per_work[work], key=lambda m: (m["name_key"]["key"], m["orcid"], m["name"],
                                                    sorted(m["affiliations"])))
        uf = _UnionFind(len(raw))
        for a in range(len(raw)):
            for b in range(a + 1, len(raw)):
                ma, mb = raw[a], raw[b]
                if ma["orcid"] and mb["orcid"]:
                    if ma["orcid"] == mb["orcid"]:
                        uf.union(a, b)
                    continue
                if (ma["name_key"]["key"] and ma["name_key"]["key"] == mb["name_key"]["key"]
                        and not ma["dup_name_in_record"] and not mb["dup_name_in_record"]):
                    uf.union(a, b)
        for members in uf.groups(range(len(raw))).values():
            ms = [raw[m] for m in members]
            orcids = sorted({m["orcid"] for m in ms if m["orcid"]})
            if len(orcids) > 1:
                stats["orcid_conflicts_within_work"] += 1
                mentions.extend(ms)  # keep separate; do not collapse
                continue
            base = dict(ms[0])
            base["orcid"] = orcids[0] if orcids else ""
            base["affiliations"] = set().union(*(m["affiliations"] for m in ms))
            base["names_seen"] = sorted({m["name"] for m in ms})
            mentions.append(base)
    for m in mentions:
        m.setdefault("names_seen", [m["name"]])

    # Co-author name keys per work (full-name keys only).
    work_names: dict[str, set[str]] = {}
    for m in mentions:
        if m["name_key"]["key"]:
            work_names.setdefault(m["work"], set()).add(m["name_key"]["key"])

    n = len(mentions)
    order = sorted(range(n), key=lambda i: (mentions[i]["name_key"]["key"], mentions[i]["orcid"], mentions[i]["work"],
                                            mentions[i]["name"], sorted(mentions[i]["affiliations"])))
    mentions = [mentions[i] for i in order]
    uf = _UnionFind(n)
    by_orcid: dict[str, int] = {}
    for i, m in enumerate(mentions):
        if m["orcid"]:
            j = by_orcid.setdefault(m["orcid"], i)
            if j != i:
                uf.union(i, j)

    def compatible(a, b) -> bool:
        ka, kb = a["name_key"], b["name_key"]
        if not (ka["key"] and ka["key"] == kb["key"]) or a["work"] == b["work"]:
            return False
        if ka["middle_initials"] and kb["middle_initials"] and ka["middle_initials"] != kb["middle_initials"]:
            return False
        if a["affiliations"] and b["affiliations"] and not (a["affiliations"] & b["affiliations"]):
            return False
        shared = (work_names.get(a["work"], set()) & work_names.get(b["work"], set())) - {ka["key"]}
        # Co-author names are themselves undisambiguated, so one shared name is
        # weak evidence: require two shared co-authors, or one plus a shared affiliation.
        return len(shared) >= 2 or (len(shared) >= 1 and bool(a["affiliations"] & b["affiliations"]))

    by_name: dict[str, list[int]] = {}
    for i, m in enumerate(mentions):
        if m["name_key"]["key"]:
            by_name.setdefault(m["name_key"]["key"], []).append(i)
    ambiguous: set[int] = set()
    rule_links: list[tuple[int, int]] = []
    for name, idxs in by_name.items():
        # Candidate pairs must share at least one co-author name: index by it
        # instead of comparing every same-name pair (avoids O(n^2) on common names).
        bucket: dict[str, list[int]] = {}
        for x in idxs:
            for co in work_names.get(mentions[x]["work"], set()) - {name}:
                bucket.setdefault(co, []).append(x)
        candidates: dict[int, set[int]] = {}
        for members in bucket.values():
            for x in members:
                candidates.setdefault(x, set()).update(members)
        for x in idxs:
            if mentions[x]["orcid"]:
                continue
            cands = sorted(y for y in candidates.get(x, ()) if y != x and compatible(mentions[x], mentions[y]))
            orcid_targets = {mentions[y]["orcid"] for y in cands if mentions[y]["orcid"]}
            if len(orcid_targets) > 1:
                ambiguous.add(x)
                continue
            rule_links.extend((x, y) for y in cands)
    for x, y in rule_links:
        if x not in ambiguous and y not in ambiguous:
            uf.union(x, y)
    # Fail closed: components with >1 ORCID are split back.
    comps = uf.groups(range(n))
    final_uf = _UnionFind(n)
    for members in comps.values():
        orcids = {mentions[m]["orcid"] for m in members if mentions[m]["orcid"]}
        if len(orcids) > 1:
            for m in members:
                if not mentions[m]["orcid"]:
                    ambiguous.add(m)
            for o in orcids:
                group = [m for m in members if mentions[m]["orcid"] == o]
                for g in group[1:]:
                    final_uf.union(group[0], g)
        else:
            for m in members[1:]:
                final_uf.union(members[0], m)

    entities = []
    raw_entities = []
    for members in final_uf.groups(range(n)).values():
        ms = [mentions[m] for m in members]
        orcid = next((m["orcid"] for m in ms if m["orcid"]), "")
        if orcid:
            basis = "orcid" if all(m["orcid"] for m in ms) else "orcid_plus_name_coauthor_rule"
            eid = "orcid:" + orcid
        else:
            basis = "name_coauthor_rule" if len(ms) > 1 else "singleton"
            payload = sorted([m["work"], m["name"]] for m in ms)
            eid = "author:" + hashlib.sha256(json.dumps(payload).encode()).hexdigest()[:16]
        flags = sorted({"ambiguous_not_merged"} if any(m in ambiguous for m in members) else set())
        if any(not m["name_key"]["full"] for m in ms) and not orcid:
            flags.append("initials_only_name_not_linked")
        raw_entities.append((eid, {"entity_id": eid, "display_name": sorted(ms, key=lambda m: (-len(m["name"]), m["name"]))[0]["name"],
                                   "orcid": orcid or None, "basis": basis,
                                   "works": sorted({m["work"] for m in ms}), "mention_count": len(ms),
                                   "names_seen": sorted({x for m in ms for x in m["names_seen"]}),
                                   "affiliations": sorted(set().union(*(m["affiliations"] for m in ms))),
                                   "flags": flags}, members))
    raw_entities.sort(key=lambda x: (x[0], x[1]["works"], x[1]["names_seen"]))
    seen: dict[str, int] = {}
    mention_entity: dict[int, str] = {}
    for eid, ent, members in raw_entities:
        c = seen.get(eid, 0)
        seen[eid] = c + 1
        if c:
            ent["entity_id"] = f"{eid}#{c + 1}"
        for m in members:
            mention_entity[m] = ent["entity_id"]
        entities.append(ent)
    coverage = {
        **stats,
        "works": len(works["clusters"]),
        "works_with_author_lists": len(per_work),
        "mentions_after_within_work_collapse": n,
        "mentions_with_valid_orcid": sum(1 for m in mentions if m["orcid"]),
        "orcid_coverage": {"numerator": sum(1 for m in mentions if m["orcid"]), "denominator": n,
                           "rate": (sum(1 for m in mentions if m["orcid"]) / n) if n else 0.0},
        "mentions_linked_by_name_coauthor_rule": sum(1 for m in range(n) if not mentions[m]["orcid"] and
                                                     any(e["entity_id"] == mention_entity[m] and e["mention_count"] > 1
                                                         for e in entities)),
        "ambiguous_mentions_kept_separate": len(ambiguous),
        "initials_only_mentions": sum(1 for m in mentions if not m["name_key"]["full"]),
        "entities": len(entities),
        "singleton_entities": sum(1 for e in entities if e["mention_count"] == 1),
    }
    return {"entities": sorted(entities, key=lambda e: e["entity_id"]),
            "mentions": [{"work": mentions[i]["work"], "name": mentions[i]["name"], "entity_id": mention_entity[i]}
                         for i in range(n)],
            "coverage": coverage}


def build_coauthor_network(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Co-author network over disambiguated entities and deduplicated works.

    Always runs :func:`disambiguate_authors` first; a co-author edge joins two
    distinct entities that appear on the same (identity-resolved) work.
    """
    dis = disambiguate_authors(records)
    by_work: dict[str, set[str]] = {}
    for m in dis["mentions"]:
        by_work.setdefault(m["work"], set()).add(m["entity_id"])
    weights: dict[tuple[str, str], set[str]] = {}
    for work, ents in by_work.items():
        ordered = sorted(ents)
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                weights.setdefault((a, b), set()).add(work)
    edges = [{"author_a": a, "author_b": b, "shared_works": len(w), "works": sorted(w)}
             for (a, b), w in sorted(weights.items(), key=lambda x: (-len(x[1]), x[0]))]
    coverage = dict(dis["coverage"])
    coverage["coauthor_edges"] = len(edges)
    return {"schema_version": SCHEMA_VERSION, "disambiguation_performed": True,
            "nodes": dis["entities"], "edges": edges, "coverage": coverage,
            "limitations": [
                "Author entities are conservative: one real person may appear as several entities (missed links), "
                "by design, to avoid merging homonyms.",
                "Co-authorship is computed only over supplied records; it is not a complete collaboration history.",
                "Validated on synthetic engineering fixtures only; real-world disambiguation accuracy is unmeasured.",
            ]}
