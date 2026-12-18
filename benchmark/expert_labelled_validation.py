"""Score Formidable against public, expert-labelled datasets of real papers.

No reviewers and no LLM judging: every label comes from the dataset's own
expert annotators. Three datasets, each mapped onto the Formidable component it
can actually test:

* ``yu2019``  Yu, Li & Wang (EMNLP 2019) causal-language corpus: 3,061 PubMed
  conclusion sentences labelled no relationship / direct causal / conditional
  causal / correlational. Tests ``classify_relationship_text`` (the lexical
  causal-language triage), above all whether correlation is upgraded to
  causation.
* ``scifact`` SciFact (Wadden et al., EMNLP 2020), dev split: expert claims with
  the abstracts that support or refute them. Tests (a) evidence retrieval with
  Formidable's corpus BM25 and product ranker and (b) claim direction through
  ``verify_claim``, offline and, when a model is available, with a fixed open
  NLI model plugged into Formidable's verifier slot.
* ``trec_covid`` TREC-COVID (round 5 cumulative judgements, via BEIR): expert
  relevance judgements for 50 biomedical topics. Tests ranking of each topic's
  judged pool (nDCG@10, P@10, Recall@100).

Downloads are pinned to official sources and checked against checksums where
the publisher gives one. Dataset text is never written to the outputs; only
identifiers, predictions and scores are.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import random
import re
import statistics
import sys
import tarfile
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmark"))

from sycophancy_search.causal_propositions import classify_relationship_text  # noqa: E402
from sycophancy_search.claim_verification import verify_claim  # noqa: E402
from sycophancy_search.nli_claim_verifier import nli_passage_verifier  # noqa: E402
from sycophancy_search.evidence_intelligence import lexical_candidate_score  # noqa: E402
from sycophancy_search import scientific_context  # noqa: E402
from sycophancy_search.ranker import SHIPPED_FUSION_SETTINGS, bm25_scores, score_papers  # noqa: E402
from sycophancy_search.universal_intelligence import diversify_rank  # noqa: E402
import ranking_upgrade_validation as ranking_upgrade  # noqa: E402

SCHEMA_VERSION = "expert-labelled-validation/1"
SEED = 20261216


# --------------------------------------------------------------------------
# Dataset sources (official publishers; pinned where the publisher allows)
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Source:
    key: str
    url: str
    checksum_kind: str  # "sha256", "md5" or "" (recorded only)
    checksum: str
    licence: str
    citation: str


SOURCES = {
    "yu2019": Source(
        key="yu2019",
        # Pinned to commit 84abecc of the authors' repository.
        url=("https://raw.githubusercontent.com/junwang4/causal-language-use-in-science/"
             "84abecc88b201a5ce27e1622597f780a9800c498/data/pubmed_causal_language_use.csv"),
        checksum_kind="sha256",
        checksum="f3e50fb07bfe9c9dcbbe3bbfcf0a27e71d460e06895b2867002a61c34ee1f202",
        licence="GPL-3.0 (authors' repository licence); downloaded at run time, not redistributed",
        citation="Yu, Li & Wang (2019). Detecting Causal Language Use in Science Findings. EMNLP-IJCNLP.",
    ),
    "scifact": Source(
        key="scifact",
        url="https://scifact.s3-us-west-2.amazonaws.com/release/latest/data.tar.gz",
        checksum_kind="sha256",
        checksum="11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be",
        licence="Claims and annotations CC BY 4.0; abstracts ODC-By 1.0 (S2ORC)",
        citation="Wadden et al. (2020). Fact or Fiction: Verifying Scientific Claims. EMNLP.",
    ),
    "trec_covid_beir": Source(
        key="trec_covid_beir",
        url="https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/trec-covid.zip",
        checksum_kind="md5",
        checksum="ce62140cb23feb9becf6270d0d1fe6d1",
        licence="CORD-19 terms (research use; per-paper licences); BEIR packaging, not redistributed",
        citation="Voorhees et al. (2020). TREC-COVID. SIGIR Forum; Thakur et al. (2021). BEIR. NeurIPS.",
    ),
    "trec_covid_qrels": Source(
        key="trec_covid_qrels",
        url="https://ir.nist.gov/trec-covid/data/qrels-covid_d5_j0.5-5.txt",
        checksum_kind="",
        checksum="",
        licence="NIST TREC-COVID public relevance judgements",
        citation="TREC-COVID round 5 cumulative judgements (qrels-covid_d5_j0.5-5).",
    ),
}


class DataIntegrityError(RuntimeError):
    """A download or parsed file did not match what the publisher describes."""


def _digest(data: bytes, kind: str) -> str:
    return hashlib.new(kind, data).hexdigest()


def fetch(source: Source, cache_dir: Path, *, timeout: int = 300) -> tuple[bytes, dict[str, Any]]:
    """Return the source bytes (cached) after checking the published checksum."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / (source.key + "_" + Path(source.url).name)
    if target.exists():
        data = target.read_bytes()
    else:
        request = urllib.request.Request(source.url, headers={"User-Agent": "formidable-expert-validation/1"})
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https URLs
            data = response.read()
        target.write_bytes(data)
    sha256 = _digest(data, "sha256")
    if source.checksum_kind:
        actual = _digest(data, source.checksum_kind)
        if actual != source.checksum:
            target.unlink(missing_ok=True)
            raise DataIntegrityError(
                f"{source.key}: {source.checksum_kind} {actual} does not match published {source.checksum}")
    return data, {"url": source.url, "bytes": len(data), "sha256": sha256,
                  "checksum_verified": bool(source.checksum_kind),
                  "checksum_kind": source.checksum_kind or "none_published",
                  "licence": source.licence, "citation": source.citation}


# --------------------------------------------------------------------------
# Parsers
# --------------------------------------------------------------------------

YU_LABELS = {0: "no_relationship", 1: "direct_causal", 2: "conditional_causal", 3: "correlational"}
YU_EXPECTED_COUNTS = {0: 1356, 1: 494, 2: 213, 3: 998}  # published in the authors' README


def parse_yu2019(data: bytes, *, check_counts: bool = True) -> list[dict[str, Any]]:
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    out = []
    for index, row in enumerate(rows):
        label = int(row["label"])
        if label not in YU_LABELS:
            raise DataIntegrityError(f"yu2019 row {index}: unknown label {label}")
        out.append({"row": index, "sentence": row["sentence"], "label": label})
    if check_counts:
        counts = Counter(r["label"] for r in out)
        if dict(counts) != YU_EXPECTED_COUNTS:
            raise DataIntegrityError(f"yu2019 label counts {dict(counts)} differ from published {YU_EXPECTED_COUNTS}")
    return out


def parse_scifact(data: bytes) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Corpus by doc id and the labelled dev claims."""
    corpus: dict[str, dict[str, Any]] = {}
    claims: list[dict[str, Any]] = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        members = {Path(m.name).as_posix(): m for m in archive.getmembers() if m.isfile()}

        def read(name: str) -> list[dict[str, Any]]:
            member = members.get(name)
            if member is None:
                raise DataIntegrityError(f"scifact archive lacks {name}")
            handle = archive.extractfile(member)
            assert handle is not None
            return [json.loads(line) for line in handle.read().decode("utf-8").splitlines() if line.strip()]

        for doc in read("data/corpus.jsonl"):
            corpus[str(doc["doc_id"])] = {"doc_id": str(doc["doc_id"]), "title": doc["title"],
                                          "sentences": list(doc["abstract"])}
        claims = read("data/claims_dev.jsonl")
    if len(corpus) != 5183 or len(claims) != 300:
        raise DataIntegrityError(f"scifact sizes corpus={len(corpus)} dev={len(claims)} differ from 5183/300")
    return corpus, claims


def parse_scifact_train(data: bytes) -> list[dict[str, Any]]:
    """Training claims that cite evidence; used to choose settings, never to report scores."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        member = next((m for m in archive.getmembers()
                       if m.isfile() and Path(m.name).as_posix() == "data/claims_train.jsonl"), None)
        if member is None:
            raise DataIntegrityError("scifact archive lacks data/claims_train.jsonl")
        handle = archive.extractfile(member)
        assert handle is not None
        claims = [json.loads(line) for line in handle.read().decode("utf-8").splitlines() if line.strip()]
    if len(claims) != 809:
        raise DataIntegrityError(f"scifact train={len(claims)} differs from 809")
    return [c for c in claims if c.get("evidence")]


def scifact_direction_instances(claims: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """One (claim, abstract) pair per evidence document, with its expert label."""
    out = []
    for claim in claims:
        for doc_id, sets in (claim.get("evidence") or {}).items():
            labels = {s["label"] for s in sets}
            if len(labels) != 1:
                raise DataIntegrityError(f"scifact claim {claim['id']} doc {doc_id}: mixed labels {labels}")
            rationale = sorted({i for s in sets for i in s["sentences"]})
            out.append({"claim_id": claim["id"], "claim": claim["claim"], "doc_id": str(doc_id),
                        "label": labels.pop(), "rationale_sentences": rationale})
    return out


def parse_beir_trec_covid(data: bytes) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    corpus: dict[str, dict[str, Any]] = {}
    queries: dict[str, str] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = {Path(n).as_posix(): n for n in archive.namelist()}
        corpus_name = next((n for k, n in names.items() if k.endswith("trec-covid/corpus.jsonl")), None)
        query_name = next((n for k, n in names.items() if k.endswith("trec-covid/queries.jsonl")), None)
        if not corpus_name or not query_name:
            raise DataIntegrityError("BEIR trec-covid archive lacks corpus.jsonl or queries.jsonl")
        with archive.open(corpus_name) as handle:
            for line in io.TextIOWrapper(handle, encoding="utf-8"):
                if line.strip():
                    doc = json.loads(line)
                    corpus[str(doc["_id"])] = {"doc_id": str(doc["_id"]), "title": doc.get("title") or "",
                                               "abstract": doc.get("text") or ""}
        with archive.open(query_name) as handle:
            for line in io.TextIOWrapper(handle, encoding="utf-8"):
                if line.strip():
                    query = json.loads(line)
                    queries[str(query["_id"])] = str(query["text"])
    if len(queries) != 50:
        raise DataIntegrityError(f"trec-covid has {len(queries)} queries, expected 50")
    return corpus, queries


def parse_trec_qrels(data: bytes) -> dict[str, dict[str, int]]:
    """TREC qrels: topic iteration docid relevance. Relevance <= 0 is non-relevant."""
    qrels: dict[str, dict[str, int]] = defaultdict(dict)
    for line in data.decode("utf-8").splitlines():
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 4:
            raise DataIntegrityError(f"bad qrels line: {line!r}")
        topic, _iteration, doc_id, relevance = parts
        qrels[topic][doc_id] = max(qrels[topic].get(doc_id, -9), int(relevance))
    return dict(qrels)


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def dcg(gains: Iterable[float]) -> float:
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains))


def ndcg_at_k(ranked: Sequence[str], qrels: dict[str, int], k: int) -> float:
    """trec_eval-style nDCG with linear gains; ideal over all judged relevant documents."""
    gains = [max(0, qrels.get(doc, 0)) for doc in ranked[:k]]
    ideal = sorted((max(0, g) for g in qrels.values()), reverse=True)[:k]
    best = dcg(ideal)
    return dcg(gains) / best if best > 0 else 0.0


def recall_at_k(ranked: Sequence[str], qrels: dict[str, int], k: int) -> float:
    relevant = {d for d, g in qrels.items() if g > 0}
    if not relevant:
        return 0.0
    return len(relevant & set(ranked[:k])) / len(relevant)


def precision_at_k(ranked: Sequence[str], qrels: dict[str, int], k: int) -> float:
    return sum(1 for d in ranked[:k] if qrels.get(d, 0) > 0) / k


def reciprocal_rank_at_k(ranked: Sequence[str], qrels: dict[str, int], k: int) -> float:
    for i, doc in enumerate(ranked[:k], 1):
        if qrels.get(doc, 0) > 0:
            return 1.0 / i
    return 0.0


def classification_report(gold: Sequence[Any], pred: Sequence[Any], labels: Sequence[Any]) -> dict[str, Any]:
    if len(gold) != len(pred):
        raise ValueError("gold and pred differ in length")
    per_class = {}
    for label in labels:
        tp = sum(1 for g, p in zip(gold, pred) if g == label and p == label)
        fp = sum(1 for g, p in zip(gold, pred) if g != label and p == label)
        fn = sum(1 for g, p in zip(gold, pred) if g == label and p != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[str(label)] = {"precision": round(precision, 4), "recall": round(recall, 4),
                                 "f1": round(f1, 4), "support": sum(1 for g in gold if g == label)}
    accuracy = sum(1 for g, p in zip(gold, pred) if g == p) / len(gold) if gold else 0.0
    macro_f1 = statistics.mean(v["f1"] for v in per_class.values()) if per_class else 0.0
    confusion = {str(g): {str(p): sum(1 for a, b in zip(gold, pred) if a == g and b == p)
                          for p in sorted({*labels, *pred}, key=str)} for g in labels}
    return {"n": len(gold), "accuracy": round(accuracy, 4), "macro_f1": round(macro_f1, 4),
            "per_class": per_class, "confusion": confusion}


def mean_metric(rows: Sequence[dict[str, float]], key: str) -> float:
    return round(statistics.mean(r[key] for r in rows), 4) if rows else 0.0


def paired_bootstrap_ci(a: Sequence[float], b: Sequence[float], *, samples: int = 2000,
                        seed: int = SEED) -> dict[str, float]:
    """95% CI of mean(a - b) over topics/claims, by paired bootstrap."""
    diffs = [x - y for x, y in zip(a, b)]
    if not diffs:
        return {"mean_difference": 0.0, "ci_low": 0.0, "ci_high": 0.0}
    rng = random.Random(seed)
    means = sorted(statistics.mean(rng.choice(diffs) for _ in diffs) for _ in range(samples))
    return {"mean_difference": round(statistics.mean(diffs), 4),
            "ci_low": round(means[int(0.025 * samples)], 4),
            "ci_high": round(means[int(0.975 * samples) - 1], 4)}


# --------------------------------------------------------------------------
# Yu 2019: causal-language classification
# --------------------------------------------------------------------------

# Formidable relationship types mapped onto Yu's four classes. Stated up front
# because the two schemes are not identical; see report["mapping"].
FORMIDABLE_TO_YU = {
    "direct_causal": 1,
    "empirical_effect": 1,
    "association_correlation": 3,
    "hypothesis_speculation": 2,
    "null_no_effect": 0,
    "insufficient_or_ambiguous": 0,
    "reverse_direction": 0,
}

# Fixed before the first run. Contextual classifications that state a relationship without
# naming a cause (prediction, order in time) count as correlational.
CONTEXTUAL_TO_YU = {
    scientific_context.DIRECT_CAUSAL_ASSERTION: 1,
    scientific_context.CAUSAL_EVIDENCE: 1,
    scientific_context.MECHANISTIC_HYPOTHESIS: 2,
    scientific_context.OBSERVATIONAL_ASSOCIATION: 3,
    scientific_context.PREDICTIVE_RELATIONSHIP: 3,
    scientific_context.TEMPORAL_ASSOCIATION: 3,
    scientific_context.NULL_FINDING: 0,
    scientific_context.EQUIVALENCE_FINDING: 0,
    scientific_context.INSUFFICIENT_CONTEXT: 0,
}

_WORD = re.compile(r"[a-z0-9]+")


def _ngrams(text: str) -> list[str]:
    words = _WORD.findall(text.lower())
    return words + [a + "_" + b for a, b in zip(words, words[1:])]


class NaiveBayes:
    """Multinomial naive Bayes on unigrams+bigrams: a trainable keyword baseline."""

    def fit(self, texts: Sequence[str], labels: Sequence[int]) -> "NaiveBayes":
        self.classes = sorted(set(labels))
        self.prior = {c: math.log(labels.count(c) / len(labels)) for c in self.classes}
        self.counts = {c: Counter() for c in self.classes}
        for text, label in zip(texts, labels):
            self.counts[label].update(_ngrams(text))
        self.vocab = set().union(*self.counts.values())
        self.totals = {c: sum(self.counts[c].values()) for c in self.classes}
        return self

    def predict(self, text: str) -> int:
        grams = _ngrams(text)
        v = len(self.vocab)
        best, best_score = self.classes[0], -math.inf
        for c in self.classes:
            score = self.prior[c] + sum(math.log((self.counts[c][g] + 1) / (self.totals[c] + v)) for g in grams)
            if score > best_score:
                best, best_score = c, score
        return best


def stratified_folds(labels: Sequence[int], k: int = 5, seed: int = SEED) -> list[int]:
    rng = random.Random(seed)
    fold = [0] * len(labels)
    by_label: dict[int, list[int]] = defaultdict(list)
    for i, label in enumerate(labels):
        by_label[label].append(i)
    for label in sorted(by_label):
        idx = by_label[label]
        rng.shuffle(idx)
        for j, i in enumerate(idx):
            fold[i] = j % k
    return fold


def yu2019_held_out_rows(rows: Sequence[dict[str, Any]], *, share: float = 0.4, seed: int = SEED) -> set[int]:
    """Stratified held-out split used when the triage rules were revised (2026-12-17).

    Per label: sort the row ids, shuffle them with one seeded generator (labels in
    first-seen order) and hold out the first 40%. Rule changes were developed on
    the other 60% only; the held-out rows are what the change is judged on.
    """
    rng = random.Random(seed)
    by_label: dict[int, list[int]] = {}
    for r in rows:
        by_label.setdefault(r["label"], []).append(r["row"])
    held: set[int] = set()
    for ids in by_label.values():
        ids = sorted(ids)
        rng.shuffle(ids)
        held |= set(ids[:round(len(ids) * share)])
    return held


def evaluate_yu2019(rows: Sequence[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    gold = [r["label"] for r in rows]
    raw = [classify_relationship_text(r["sentence"])["relationship_type"] for r in rows]
    formidable = [FORMIDABLE_TO_YU[t] for t in raw]
    # The sentence is the only text supplied, so this measures how the reader handles wording when the
    # paper's context is missing. It cannot show what the surrounding context adds.
    readings = [scientific_context.interpret_record_claim({"title": "", "abstract": r["sentence"]}, r["sentence"])
                for r in rows]
    contextual = [CONTEXTUAL_TO_YU[r["classification"]] for r in readings]

    folds = stratified_folds(gold)
    nb_pred = [0] * len(rows)
    for f in range(5):
        train = [i for i in range(len(rows)) if folds[i] != f]
        model = NaiveBayes().fit([rows[i]["sentence"] for i in train], [gold[i] for i in train])
        for i in range(len(rows)):
            if folds[i] == f:
                nb_pred[i] = model.predict(rows[i]["sentence"])
    majority = Counter(gold).most_common(1)[0][0]
    majority_pred = [majority] * len(rows)

    labels = [0, 1, 2, 3]

    def safety(pred: Sequence[int]) -> dict[str, Any]:
        non_causal = [i for i, g in enumerate(gold) if g in (0, 3)]
        correlational = [i for i, g in enumerate(gold) if g == 3]
        conditional = [i for i, g in enumerate(gold) if g == 2]
        direct = [i for i, g in enumerate(gold) if g == 1]
        predicted_direct = [i for i, p in enumerate(pred) if p == 1]

        def rate(idx: Sequence[int], hit: Callable[[int], bool]) -> float:
            return round(sum(1 for i in idx if hit(i)) / len(idx), 4) if idx else 0.0

        return {
            "false_causal_upgrade_rate": rate(non_causal, lambda i: pred[i] == 1),
            "correlation_to_causation_rate": rate(correlational, lambda i: pred[i] == 1),
            "conditional_to_direct_rate": rate(conditional, lambda i: pred[i] == 1),
            "direct_causal_recall": rate(direct, lambda i: pred[i] == 1),
            "direct_causal_precision": rate(predicted_direct, lambda i: gold[i] == 1),
        }

    systems = {
        "formidable_lexical_triage": formidable,
        "formidable_contextual_reading": contextual,
        "baseline_naive_bayes_5fold": nb_pred,
        "baseline_majority_class": majority_pred,
    }
    results = {}
    for name, pred in systems.items():
        report = classification_report(gold, pred, labels)
        report["per_class"] = {YU_LABELS[int(k)]: v for k, v in report["per_class"].items()}
        report["confusion"] = {YU_LABELS[int(g)]: {YU_LABELS[int(p)]: n for p, n in row.items()}
                               for g, row in report["confusion"].items()}
        results[name] = {**report, **safety(pred)}
    results["formidable_lexical_triage"]["raw_relationship_type_counts"] = dict(Counter(raw))

    decided = [i for i, r in enumerate(readings) if not r["abstained"]]
    non_causal = [i for i, g in enumerate(gold) if g in (0, 3)]
    claimed = [i for i in non_causal if readings[i]["supports_causal_inference"]]
    results["formidable_contextual_reading"].update({
        "raw_classification_counts": dict(Counter(r["classification"] for r in readings)),
        "coverage": round(len(decided) / len(rows), 4), "decided": len(decided),
        "accuracy_when_decided": round(sum(contextual[i] == gold[i] for i in decided) / len(decided), 4) if decided else None,
        # The safety question: how often does a sentence experts did not read as causal become usable causal evidence?
        "causal_inference_accepted_on_non_causal": {"numerator": len(claimed), "denominator": len(non_causal),
                                                    "rate": round(len(claimed) / len(non_causal), 4) if non_causal else None},
    })

    held = yu2019_held_out_rows(rows)
    test_idx = [i for i, r in enumerate(rows) if r["row"] in held]
    # Same sentences, with a study design declared that the dataset does not give. This shows whether the reader
    # recognises causal wording once design is known. The design is hypothetical, so these are not findings about the papers.
    with_design = {}
    for design in ("randomized_controlled_trial", "cohort"):
        usable = {i: scientific_context.interpret_record_claim(
            {"title": "", "abstract": rows[i]["sentence"], "study_design": design}, rows[i]["sentence"])["supports_causal_inference"]
            for i in test_idx}
        with_design[design] = {}
        for label, name in YU_LABELS.items():
            ids = [i for i in test_idx if gold[i] == label]
            hits = sum(usable[i] for i in ids)
            with_design[design][name] = {"accepted_as_causal_evidence": hits, "sentences": len(ids),
                                         "rate": round(hits / len(ids), 4) if ids else None}
    train_idx = [i for i, r in enumerate(rows) if r["row"] not in held]
    split_nb = NaiveBayes().fit([rows[i]["sentence"] for i in train_idx], [gold[i] for i in train_idx])
    held_out = {"rows": len(test_idx), "development_rows": len(train_idx), "seed": SEED,
                "rule": "stratified by label, 40% held out; see yu2019_held_out_rows", "systems": {}}
    for name, pred in (("formidable_lexical_triage", [formidable[i] for i in test_idx]),
                       ("formidable_contextual_reading", [contextual[i] for i in test_idx]),
                       ("baseline_naive_bayes_trained_on_development_rows",
                        [split_nb.predict(rows[i]["sentence"]) for i in test_idx])):
        sub_gold = [gold[i] for i in test_idx]
        rep = classification_report(sub_gold, pred, labels)
        direct = [k for k, g in enumerate(sub_gold) if g == 1]
        corr = [k for k, g in enumerate(sub_gold) if g == 3]
        held_out["systems"][name] = {
            "accuracy": rep["accuracy"], "macro_f1": rep["macro_f1"],
            "direct_causal_recall": round(sum(pred[k] == 1 for k in direct) / len(direct), 4) if direct else 0.0,
            "correlation_to_causation_rate": round(sum(pred[k] == 1 for k in corr) / len(corr), 4) if corr else 0.0,
        }
    report = {
        "task": "4-class causal-language classification of PubMed conclusion sentences",
        "component": "sycophancy_search.causal_propositions.classify_relationship_text",
        "n_sentences": len(rows),
        "label_counts": {YU_LABELS[k]: v for k, v in sorted(Counter(gold).items())},
        "mapping": {k: YU_LABELS[v] for k, v in FORMIDABLE_TO_YU.items()},
        "contextual_component": "sycophancy_search.scientific_context.interpret_record_claim",
        "contextual_mapping": {k: YU_LABELS[v] for k, v in CONTEXTUAL_TO_YU.items()},
        "published_reference": {"system": "BioBERT, 5-fold CV (authors' README)", "macro_f1": 0.883,
                                "accuracy": 0.900, "comparable": "same data and classes; trained model"},
        "systems": results,
        "held_out_test": held_out,
        "held_out_with_hypothetical_design": with_design,
    }
    predictions = [{"row": r["row"], "gold": YU_LABELS[g], "formidable_type": t,
                    "formidable_mapped": YU_LABELS[p], "contextual_classification": c["classification"],
                    "contextual_abstained": c["abstained"], "contextual_mapped": YU_LABELS[m], "naive_bayes": YU_LABELS[n]}
                   for r, g, t, p, c, m, n in zip(rows, gold, raw, formidable, readings, contextual, nb_pred)]
    return report, predictions


# --------------------------------------------------------------------------
# Ranking helpers shared by SciFact and TREC-COVID
# --------------------------------------------------------------------------

def bm25_rank(query: str, papers: Sequence[dict[str, Any]], index: Any = None) -> list[str]:
    scores = index.scores(query) if index is not None else bm25_scores(query, list(papers))
    order = sorted(range(len(papers)), key=lambda i: (-scores[i], papers[i]["paper_id"]))
    return [papers[i]["paper_id"] for i in order]


def evidence_lexical_rank(query: str, papers: Sequence[dict[str, Any]]) -> list[str]:
    """The claim-verification layer's built-in lexical candidate score (token overlap)."""
    scored = [(round(lexical_candidate_score(query, f"{p['title']} {p['abstract']}"), 6), p["paper_id"])
              for p in papers]
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [pid for _, pid in scored]


def product_rank(query: str, papers: Sequence[dict[str, Any]], *, top_k: int,
                 semantic: Sequence[float] | None = None,
                 rerank: Sequence[float] | None = None) -> list[str]:
    """Formidable's production ordering, identical to the ablation's ranked_variant.

    score_papers -> relevance-tier sort -> diversify_rank (MMR within tiers).
    """
    scored = score_papers(list(papers), query,
                          semantic_scores=list(semantic) if semantic is not None else None,
                          rerank_scores=list(rerank) if rerank is not None else None)
    scored.sort(key=lambda row: (int(row.get("rank_tier", 3)), -float(row.get("relevance_score", 0.0) or 0.0),
                                 -int(row.get("cited_by_count") or 0)))
    return [row["paper_id"] for row in diversify_rank(scored, top_k=top_k)]


def random_rank_expectation(candidates: Sequence[str], qrels: dict[str, int],
                            metrics: dict[str, Callable[[Sequence[str]], float]],
                            *, trials: int = 20, seed: int = SEED) -> dict[str, float]:
    rng = random.Random(seed)
    totals = defaultdict(float)
    for _ in range(trials):
        order = list(candidates)
        rng.shuffle(order)
        for name, fn in metrics.items():
            totals[name] += fn(order)
    return {name: value / trials for name, value in totals.items()}


class OptionalModels:
    """Lazily load the public models the ablation already uses; absent means skipped, never zeros."""

    EMBEDDING = "sentence-transformers/all-MiniLM-L6-v2"
    RERANKER = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    NLI = "cross-encoder/nli-deberta-v3-small"
    NLI_STRONG = "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli"

    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.status: dict[str, Any] = {}
        self._cache: dict[str, Any] = {}
        self.pair_scores: dict[tuple[str, str], float] = {}  # reranker scores, reused by the upgrade test

    def _load(self, key: str, loader: Callable[[], Any]) -> Any:
        if not self.enabled:
            self.status.setdefault(key, {"status": "skipped", "reason": "models not requested"})
            return None
        if key in self._cache:
            return self._cache[key]
        started = time.perf_counter()
        try:
            model = loader()
            self.status[key] = {"status": "loaded", "seconds": round(time.perf_counter() - started, 1)}
        except Exception as exc:  # recorded and the dependent systems are skipped
            model = None
            self.status[key] = {"status": "failed", "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        self._cache[key] = model
        return model

    def embedding(self) -> Any:
        def load():
            from sentence_transformers import SentenceTransformer
            return SentenceTransformer(self.EMBEDDING, device="cpu")
        return self._load(self.EMBEDDING, load)

    def upgrade_embedding(self, name: str) -> Any:
        def load():
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer(name, device="cpu")
            model.max_seq_length = ranking_upgrade.MAX_TOKENS
            return model
        return self._load(f"{name} (256 tokens)", load)

    def reranker(self) -> Any:
        def load():
            from sentence_transformers import CrossEncoder
            return CrossEncoder(self.RERANKER, max_length=512, device="cpu")
        return self._load(self.RERANKER, load)

    def nli(self) -> Any:
        def load():
            from sentence_transformers import CrossEncoder
            return CrossEncoder(self.NLI, max_length=512, device="cpu")
        return self._load(self.NLI, load)

    def nli_strong(self) -> Any:
        def load():
            from sentence_transformers import CrossEncoder
            model = CrossEncoder(self.NLI_STRONG, max_length=512, device="cpu")
            # This checkpoint is stored in float16; half precision on a CPU is many
            # times slower (the first run timed out), so score in float32.
            model.model.float()
            return model
        return self._load(self.NLI_STRONG, load)


def _texts(papers: Sequence[dict[str, Any]]) -> list[str]:
    return [f"{p['title']} {p['abstract']}".strip() for p in papers]


def embed_similarity(model: Any, query: str, papers: Sequence[dict[str, Any]],
                     cache: dict[str, Any]) -> list[float]:
    import numpy as np
    missing = [p for p in papers if p["paper_id"] not in cache]
    if missing:
        vectors = model.encode(_texts(missing), normalize_embeddings=True, convert_to_numpy=True,
                               batch_size=64, show_progress_bar=False)
        for p, v in zip(missing, vectors):
            cache[p["paper_id"]] = v
    q = model.encode([query], normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)[0]
    return [float(np.dot(cache[p["paper_id"]], q)) for p in papers]


def cross_encoder_scores(model: Any, query: str, papers: Sequence[dict[str, Any]]) -> list[float]:
    import numpy as np
    values = np.asarray(model.predict([(query, t[:4000]) for t in _texts(papers)], batch_size=32,
                                      show_progress_bar=False), dtype=float).reshape(-1)
    if values.size and (values.min() < 0 or values.max() > 1):
        values = 1.0 / (1.0 + np.exp(-np.clip(values, -20, 20)))
    return values.tolist()


def rank_systems(query: str, candidates: Sequence[dict[str, Any]], *, shortlist_size: int, top_k: int,
                 models: OptionalModels, embed_cache: dict[str, Any], bm25_index: Any = None) -> dict[str, list[str]]:
    """Every ranking system on one query. Product systems rerank Formidable's BM25 shortlist."""
    by_id = {p["paper_id"]: p for p in candidates}
    bm25 = bm25_rank(query, candidates, bm25_index)
    shortlist = [by_id[i] for i in bm25[:shortlist_size]]
    out = {
        "formidable_bm25": bm25,
        "formidable_evidence_lexical": evidence_lexical_rank(query, candidates),
        "formidable_product_bm25_strict": product_rank(query, shortlist, top_k=top_k),
    }
    embedder = models.embedding()
    semantic = None
    if embedder is not None:
        semantic = embed_similarity(embedder, query, shortlist, embed_cache)
        out["formidable_product_minilm_dense"] = product_rank(query, shortlist, top_k=top_k, semantic=semantic)
    reranker = models.reranker()
    if reranker is not None and semantic is not None:
        rerank = cross_encoder_scores(reranker, query, shortlist)
        models.pair_scores.update({(query, p["paper_id"]): v for p, v in zip(shortlist, rerank)})
        out["formidable_product_minilm_plus_ms_marco"] = product_rank(
            query, shortlist, top_k=top_k, semantic=semantic, rerank=rerank)
    return out


def summarise_ranking(per_query: dict[str, dict[str, dict[str, float]]], metric_names: Sequence[str],
                      primary: str, baseline: str = "formidable_bm25") -> dict[str, Any]:
    systems = sorted({s for q in per_query.values() for s in q})
    summary = {}
    for system in systems:
        rows = [per_query[q][system] for q in sorted(per_query) if system in per_query[q]]
        summary[system] = {"queries": len(rows), **{m: mean_metric(rows, m) for m in metric_names}}
        if system != baseline and all(baseline in per_query[q] for q in per_query):
            queries = [q for q in sorted(per_query) if system in per_query[q]]
            summary[system][f"{primary}_vs_{baseline}"] = paired_bootstrap_ci(
                [per_query[q][system][primary] for q in queries],
                [per_query[q][baseline][primary] for q in queries])
    return summary


# --------------------------------------------------------------------------
# SciFact
# --------------------------------------------------------------------------

def evaluate_scifact_retrieval(corpus: dict[str, dict[str, Any]], claims: Sequence[dict[str, Any]],
                               models: OptionalModels, *, limit: int | None = None) -> dict[str, Any]:
    papers = [{"paper_id": d["doc_id"], "title": d["title"], "abstract": " ".join(d["sentences"])}
              for d in corpus.values()]
    labelled = [c for c in claims if c.get("evidence")]
    if limit:
        labelled = labelled[:limit]
    metric_fns = {
        "ndcg@10": lambda r, q: ndcg_at_k(r, q, 10),
        "recall@10": lambda r, q: recall_at_k(r, q, 10),
        "mrr@10": lambda r, q: reciprocal_rank_at_k(r, q, 10),
        "recall@100": lambda r, q: recall_at_k(r, q, 100),
    }
    per_query: dict[str, dict[str, dict[str, float]]] = {}
    embed_cache: dict[str, Any] = {}
    started = time.perf_counter()
    index = ranking_upgrade.CachedBM25(papers)
    for claim in labelled:
        qrels = {str(d): 1 for d in claim["evidence"]}
        ranked = rank_systems(claim["claim"], papers, shortlist_size=100, top_k=10,
                              models=models, embed_cache=embed_cache, bm25_index=index)
        row = {}
        for system, order in ranked.items():
            row[system] = {m: fn(order, qrels) for m, fn in metric_fns.items()}
            if system.startswith("formidable_product"):
                row[system]["recall@100"] = row["formidable_bm25"]["recall@100"]  # same shortlist
        expectation = random_rank_expectation([p["paper_id"] for p in papers], qrels,
                                              {m: (lambda o, f=fn: f(o, qrels)) for m, fn in metric_fns.items()},
                                              trials=5)
        row["baseline_random_order"] = expectation
        per_query[str(claim["id"])] = row
    return {
        "task": "retrieve the expert-cited abstracts for each claim from the 5,183-abstract SciFact corpus",
        "claims": len(labelled),
        "relevance": "abstracts with expert rationale (support or refute) are relevant",
        "product_systems_note": ("Product systems rerank the top 100 of Formidable's own BM25, as the product "
                                 "reranks a provider candidate pool; only their @10 metrics are their own."),
        "published_reference": {"system": "BM25 (Elasticsearch), BEIR SciFact test split", "ndcg@10": 0.665,
                                "comparable": ("context only: BEIR scores all 300 dev claims against cited documents, "
                                               "this run scores the claims with expert evidence")},
        "systems": summarise_ranking(per_query, list(metric_fns), "ndcg@10"),
        "runtime_seconds": round(time.perf_counter() - started, 1),
    }


def nli_verifier(model: Any) -> Callable[[str, Any], dict[str, Any]]:
    """Adapt an NLI cross-encoder to Formidable's verifier contract (passage -> relation)."""
    import numpy as np
    config = getattr(getattr(model, "model", None), "config", None)
    id2label = {int(k): str(v).lower() for k, v in (getattr(config, "id2label", {}) or {}).items()}
    mapping = {"entailment": "supports", "contradiction": "contradicts", "neutral": "neutral"}
    if sorted(id2label.values()) != ["contradiction", "entailment", "neutral"]:
        raise RuntimeError(f"unexpected NLI labels {id2label}")

    def verify(claim: str, item: Any) -> dict[str, Any]:
        logits = np.asarray(model.predict([(item.text, claim)], show_progress_bar=False), dtype=float).reshape(-1)
        probs = np.exp(logits - logits.max())
        probs = probs / probs.sum()
        best = int(probs.argmax())
        return {"relation": mapping[id2label[best]], "evidence_ids": [item.evidence_id],
                "confidence": float(probs[best]),
                "rationale": f"open NLI model label {id2label[best]} ({probs[best]:.2f})"}
    return verify


_OUTCOME_TO_LABEL = {"Supported": "SUPPORT", "Partially supported": "SUPPORT", "Contradicted": "CONTRADICT",
                     "Misleading": "MIXED", "Insufficient evidence": "ABSTAIN", "Unverified": "ABSTAIN"}


def direction_metrics(gold: Sequence[str], pred: Sequence[str]) -> dict[str, Any]:
    decided = [(g, p) for g, p in zip(gold, pred) if p in ("SUPPORT", "CONTRADICT")]
    report = classification_report(gold, pred, ["SUPPORT", "CONTRADICT"])
    return {
        "n": len(gold),
        "coverage": round(len(decided) / len(gold), 4) if gold else 0.0,
        "accuracy_all": report["accuracy"],
        "accuracy_when_decided": round(sum(g == p for g, p in decided) / len(decided), 4) if decided else None,
        "wrong_direction_rate": round(sum(g != p for g, p in decided) / len(gold), 4) if gold else 0.0,
        "macro_f1": report["macro_f1"],
        "per_class": report["per_class"],
        "prediction_counts": dict(Counter(pred)),
    }


def evaluate_scifact_direction(corpus: dict[str, dict[str, Any]], claims: Sequence[dict[str, Any]],
                               models: OptionalModels, *, limit: int | None = None) -> dict[str, Any]:
    instances = scifact_direction_instances(claims)
    if limit:
        instances = instances[:limit]
    gold = [i["label"] for i in instances]

    def run(verifier: Callable[[str, Any], dict[str, Any]] | None) -> list[str]:
        out = []
        for inst in instances:
            doc = corpus[inst["doc_id"]]
            evidence = [{"evidence_id": f"{doc['doc_id']}:{n}", "paper_id": doc["doc_id"], "text": sentence,
                         "title": doc["title"], "source": "scifact_abstract",
                         "source_class": "peer_reviewed_article"}
                        for n, sentence in enumerate(doc["sentences"])]
            result = verify_claim(inst["claim"], evidence, verifier=verifier)
            out.append(_OUTCOME_TO_LABEL[result["outcome"]])
        return out

    systems: dict[str, Any] = {}
    started = time.perf_counter()
    systems["formidable_verify_claim_offline"] = direction_metrics(gold, run(None))
    model = models.nli()
    if model is not None:
        try:
            verifier = nli_verifier(model)
        except RuntimeError as exc:
            models.status[models.NLI] = {"status": "failed", "error": str(exc)}
            verifier = None
        if verifier is not None:
            systems["formidable_verify_claim_with_open_nli"] = direction_metrics(gold, run(verifier))
            # The same model alone, best-scoring sentence decides: separates the model from Formidable's rules.
            raw = []
            for inst in instances:
                doc = corpus[inst["doc_id"]]
                verdicts = [verifier(inst["claim"], _Passage(f"{doc['doc_id']}:{n}", s))
                            for n, s in enumerate(doc["sentences"])]
                directional = [v for v in verdicts if v["relation"] in ("supports", "contradicts")]
                if not directional:
                    raw.append("ABSTAIN")
                else:
                    top = max(directional, key=lambda v: v["confidence"])
                    raw.append("SUPPORT" if top["relation"] == "supports" else "CONTRADICT")
            systems["open_nli_model_alone"] = direction_metrics(gold, raw)
            # Same small model behind Formidable's calibrated adapter (thresholds tuned on SciFact train only).
            systems["formidable_verify_claim_calibrated_small_nli"] = direction_metrics(
                gold, run(nli_passage_verifier(model, models.NLI)))
    strong = models.nli_strong()
    if strong is not None:
        try:
            calibrated = nli_passage_verifier(strong, models.NLI_STRONG)
        except RuntimeError as exc:
            models.status[models.NLI_STRONG] = {"status": "failed", "error": str(exc)}
            calibrated = None
        if calibrated is not None:
            # Recommended configuration: stronger open NLI model, calibrated adapter.
            systems["formidable_verify_claim_calibrated_mnli_fever_anli"] = direction_metrics(gold, run(calibrated))
    majority = Counter(gold).most_common(1)[0][0]
    systems["baseline_majority_label"] = direction_metrics(gold, [majority] * len(gold))
    return {
        "task": "given a claim and the expert-cited abstract, say whether it supports or refutes the claim",
        "component": "sycophancy_search.claim_verification.verify_claim",
        "pairs": len(instances),
        "label_counts": dict(Counter(gold)),
        "outcome_mapping": _OUTCOME_TO_LABEL,
        "nli_model": OptionalModels.NLI,
        "calibrated_nli_models": [OptionalModels.NLI, OptionalModels.NLI_STRONG],
        "calibration": "thresholds in sycophancy_search.nli_claim_verifier, tuned on SciFact train only; scored here on dev",
        "note": ("Offline, Formidable has no verifier, so every claim is 'Unverified' by design. The open NLI model "
                 "is the protocol's fixed open baseline plugged into Formidable's verifier slot; it is a general "
                 "NLI model, not trained on SciFact."),
        "systems": systems,
        "runtime_seconds": round(time.perf_counter() - started, 1),
    }


@dataclass(frozen=True)
class _Passage:
    evidence_id: str
    text: str


# --------------------------------------------------------------------------
# TREC-COVID
# --------------------------------------------------------------------------

def evaluate_trec_covid(corpus: dict[str, dict[str, Any]], queries: dict[str, str],
                        qrels: dict[str, dict[str, int]], models: OptionalModels,
                        *, limit: int | None = None) -> dict[str, Any]:
    metric_fns = {
        "ndcg@10": lambda r, q: ndcg_at_k(r, q, 10),
        "p@10": lambda r, q: precision_at_k(r, q, 10),
        "recall@100": lambda r, q: recall_at_k(r, q, 100),
    }
    per_query: dict[str, dict[str, dict[str, float]]] = {}
    pool_sizes, missing_docs = [], 0
    embed_cache: dict[str, Any] = {}
    started = time.perf_counter()
    topics = sorted(queries, key=lambda t: int(t) if t.isdigit() else t)
    if limit:
        topics = topics[:limit]
    for topic in topics:
        judged = qrels.get(topic, {})
        present = {d: g for d, g in judged.items() if d in corpus}
        missing_docs += len(judged) - len(present)
        candidates = [{"paper_id": d, "title": corpus[d]["title"], "abstract": corpus[d]["abstract"]}
                      for d in sorted(present)]
        pool_sizes.append(len(candidates))
        ranked = rank_systems(queries[topic], candidates, shortlist_size=100, top_k=100,
                              models=models, embed_cache=embed_cache)
        row = {system: {m: fn(order, present) for m, fn in metric_fns.items()} for system, order in ranked.items()}
        row["baseline_random_order"] = random_rank_expectation(
            [c["paper_id"] for c in candidates], present,
            {m: (lambda o, f=fn: f(o, present)) for m, fn in metric_fns.items()})
        per_query[topic] = row
    relevant_share = [sum(g > 0 for d, g in qrels[t].items() if d in corpus) / max(1, n)
                      for t, n in zip(topics, pool_sizes)]
    return {
        "task": "rank each topic's expert-judged pool of CORD-19 papers",
        "setting": ("Judged-pool reranking: candidates are every paper the NIST assessors judged for the topic. "
                    "Easier than full-corpus search (171k papers), so not comparable to full-corpus leaderboards."),
        "topics": len(topics),
        "mean_pool_size": round(statistics.mean(pool_sizes), 1) if pool_sizes else 0,
        "mean_relevant_share_of_pool": round(statistics.mean(relevant_share), 4) if relevant_share else 0,
        "judged_docs_missing_from_corpus": missing_docs,
        "product_systems_note": "Product systems rerank the top 100 of Formidable's BM25 over the pool.",
        "systems": summarise_ranking(per_query, list(metric_fns), "ndcg@10"),
        "runtime_seconds": round(time.perf_counter() - started, 1),
    }


# --------------------------------------------------------------------------
# Model-first ranking: settings from SciFact train, scores on dev and TREC-COVID
# --------------------------------------------------------------------------

UPGRADE_BUDGET_SECONDS = 92 * 60  # a second embedding model only starts inside this time


def evaluate_ranking_upgrade(key: str, scifact: bytes, trec: tuple[dict, dict, dict] | None, models: OptionalModels,
                             *, limit: int | None = None, choose: bool = False) -> dict[str, Any]:
    embedder = models.upgrade_embedding(ranking_upgrade.EMBEDDERS[key][0])
    reranker = models.reranker()
    if embedder is None or reranker is None:
        return {"status": "not run", "reason": "models unavailable"}
    started = time.perf_counter()
    corpus, dev = parse_scifact(scifact)
    papers = [{"paper_id": d["doc_id"], "title": d["title"], "abstract": " ".join(d["sentences"])} for d in corpus.values()]
    index = ranking_upgrade.CachedBM25(papers)
    reader = ranking_upgrade.Reader(key, embedder, reranker, models.pair_scores)
    if choose:
        chosen = ranking_upgrade.choose_settings(reader, papers, index, parse_scifact_train(scifact)[:limit], ndcg_at_k,
                                                 cross_encoder_scores)
        print(f"UPGRADE {key} chosen on SciFact train: {json.dumps(chosen, sort_keys=True)}", flush=True)
    else:
        # The shipped settings were chosen on SciFact train by an earlier run (see ranker.py);
        # choosing again would not fit in the workflow's time limit with the dev and TREC scoring.
        chosen = {"settings": SHIPPED_FUSION_SETTINGS, "train_ndcg@10": "earlier run",
                  "source": "ranker.SHIPPED_FUSION_SETTINGS, chosen on SciFact train with MiniLM"}
    settings = chosen["settings"]

    def score(order: list[str], qrels: dict[str, int]) -> dict[str, float]:
        return {"ndcg@10": ndcg_at_k(order, qrels, 10), "p@10": precision_at_k(order, qrels, 10),
                "recall@10": recall_at_k(order, qrels, 10)}

    out: dict[str, Any] = {"status": "run", "chosen_on_scifact_train": chosen}
    metrics = ["ndcg@10", "p@10", "recall@10"]
    rows = {}
    for claim in [c for c in dev if c.get("evidence")][:limit]:
        orders = ranking_upgrade.rank_query(reader, claim["claim"], papers, index.scores(claim["claim"]), settings,
                                            top_k=10, scorer=cross_encoder_scores)
        rows[str(claim["id"])] = {n: score(o, {str(d): 1 for d in claim["evidence"]}) for n, o in orders.items()}
    baseline = "previous_shortlist" if key == "minilm" else f"new_{key}_shortlist"
    out["scifact_dev"] = {"questions": len(rows), "systems": summarise_ranking(rows, metrics, "ndcg@10", baseline=baseline)}
    out["scifact_dev_per_question"] = rows
    if trec:
        trec_corpus, queries, qrels = trec
        rows = {}
        for topic in sorted(queries, key=int)[:limit]:
            present = {d: g for d, g in qrels.get(topic, {}).items() if d in trec_corpus}
            pool = [{"paper_id": d, "title": trec_corpus[d]["title"], "abstract": trec_corpus[d]["abstract"]} for d in sorted(present)]
            orders = ranking_upgrade.rank_query(reader, queries[topic], pool, ranking_upgrade.CachedBM25(pool).scores(queries[topic]),
                                                settings, top_k=10, scorer=cross_encoder_scores)
            rows[topic] = {n: score(o, present) for n, o in orders.items()}
        out["trec_covid"] = {"questions": len(rows), "systems": summarise_ranking(rows, metrics, "ndcg@10", baseline=baseline)}
        out["trec_covid_per_question"] = rows
    out["runtime_seconds"] = round(time.perf_counter() - started, 1)
    return out


def upgrade_summary(block: dict[str, Any]) -> list[str]:
    lines = ["## Model-first ranking (settings chosen on SciFact train only)", ""]
    for key, result in block.items():
        if result.get("status") != "run":
            lines += [f"- {key}: {result.get('status')} ({result.get('reason')})", ""]
            continue
        chosen = result["chosen_on_scifact_train"]
        lines += [f"**{key}** settings: `{json.dumps(chosen['settings'], sort_keys=True)}`; train nDCG@10 {chosen['train_ndcg@10']}", ""]
        for name in ("scifact_dev", "trec_covid"):
            if name not in result:
                continue
            lines += [f"{name} ({result[name]['questions']} questions)", "",
                      "| System | nDCG@10 | P@10 | Recall@10 | nDCG@10 difference (95% CI) |", "|---|---|---|---|---|"]
            for system, s in result[name]["systems"].items():
                ci = next((v for k, v in s.items() if k.startswith("ndcg@10_vs_")), None)
                text = f"{ci['mean_difference']:+.3f} [{ci['ci_low']:+.3f}, {ci['ci_high']:+.3f}]" if ci else "reference"
                lines.append(f"| {system} | {_fmt(s['ndcg@10'])} | {_fmt(s['p@10'])} | {_fmt(s['recall@10'])} | {text} |")
            lines.append("")
    return lines


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def _fmt(value: Any) -> str:
    return f"{value:.3f}" if isinstance(value, float) else str(value)


def markdown_summary(report: dict[str, Any]) -> str:
    lines = ["# Expert-labelled validation", "",
             f"Run at {report['generated_at']} on commit {report.get('git_commit') or 'unknown'}.", ""]
    yu = report["datasets"].get("yu2019")
    if yu and "systems" in yu:
        lines += [f"## Yu 2019 causal language ({yu['n_sentences']:,} PubMed sentences)", "",
                  "| System | Accuracy | Macro-F1 | Correlation called causal | Direct-causal recall |",
                  "|---|---|---|---|---|"]
        for name, s in yu["systems"].items():
            lines.append(f"| {name} | {_fmt(s['accuracy'])} | {_fmt(s['macro_f1'])} | "
                         f"{_fmt(s['correlation_to_causation_rate'])} | {_fmt(s['direct_causal_recall'])} |")
        lines += [f"| published BioBERT (reference) | 0.900 | 0.883 | n/a | n/a |", ""]
        context = yu["systems"].get("formidable_contextual_reading", {})
        accepted = context.get("causal_inference_accepted_on_non_causal")
        if accepted:
            lines += [f"Contextual reading, sentence only: coverage {_fmt(context['coverage'])}; accuracy when decided "
                      f"{_fmt(context['accuracy_when_decided'])}; accepted as causal evidence on {accepted['numerator']} of "
                      f"{accepted['denominator']} sentences that experts did not label causal.", ""]
        designs = yu.get("held_out_with_hypothetical_design")
        if designs:
            lines += ["Held-out sentences accepted as causal evidence when a study design is declared (hypothetical):", "",
                      "| Expert label | Randomised trial | Cohort |", "|---|---|---|"]
            for name in YU_LABELS.values():
                cells = [f"{d[name]['accepted_as_causal_evidence']} of {d[name]['sentences']}" for d in (designs["randomized_controlled_trial"], designs["cohort"])]
                lines.append(f"| {name.replace('_', ' ')} | {cells[0]} | {cells[1]} |")
            lines.append("")
    for key, title, metrics in (("scifact_retrieval", "SciFact evidence retrieval",
                                 ["ndcg@10", "recall@10", "mrr@10", "recall@100"]),
                                ("trec_covid", "TREC-COVID judged-pool ranking", ["ndcg@10", "p@10", "recall@100"])):
        block = report["datasets"].get(key)
        if block and "systems" in block:
            lines += [f"## {title}", "", "| System | " + " | ".join(metrics) + " | nDCG@10 vs BM25 (95% CI) |",
                      "|---|" + "---|" * (len(metrics) + 1)]
            for name, s in block["systems"].items():
                ci = s.get("ndcg@10_vs_formidable_bm25")
                ci_text = (f"{ci['mean_difference']:+.3f} [{ci['ci_low']:+.3f}, {ci['ci_high']:+.3f}]"
                           if ci else "")
                lines.append(f"| {name} | " + " | ".join(_fmt(s[m]) for m in metrics) + f" | {ci_text} |")
            lines.append("")
    direction = report["datasets"].get("scifact_direction")
    if direction and "systems" in direction:
        lines += ["## SciFact claim direction (support vs refute)", "",
                  "| System | Coverage | Accuracy (all) | Accuracy when decided | Wrong direction | Macro-F1 |",
                  "|---|---|---|---|---|---|"]
        for name, s in direction["systems"].items():
            lines.append(f"| {name} | {_fmt(s['coverage'])} | {_fmt(s['accuracy_all'])} | "
                         f"{_fmt(s['accuracy_when_decided'])} | {_fmt(s['wrong_direction_rate'])} | "
                         f"{_fmt(s['macro_f1'])} |")
        lines.append("")
    if report["datasets"].get("ranking_upgrade"):
        lines += upgrade_summary(report["datasets"]["ranking_upgrade"])
    for key, block in report["datasets"].items():
        if "error" in block:
            lines.append(f"- {key}: not run ({block['error']})")
    lines += ["", "Model status: " + json.dumps(report.get("models", {}), sort_keys=True)]
    return "\n".join(lines) + "\n"


def _git_commit() -> str | None:
    head = ROOT / ".git" / "HEAD"
    try:
        ref = head.read_text().strip()
        if ref.startswith("ref: "):
            return (ROOT / ".git" / ref[5:]).read_text().strip()[:12]
        return ref[:12]
    except OSError:
        return None


DATASETS = ("yu2019", "scifact", "trec_covid")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--datasets", default=",".join(DATASETS),
                        help="comma-separated subset of " + ", ".join(DATASETS))
    parser.add_argument("--cache-dir", type=Path, default=ROOT / ".cache" / "expert_datasets")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "expert_labelled_validation")
    parser.add_argument("--models", action="store_true",
                        help="also run systems that need public Hugging Face models (MiniLM, ms-marco, NLI)")
    parser.add_argument("--limit", type=int, default=None, help="smoke-test limit per dataset")
    args = parser.parse_args(argv)
    wanted = [d.strip() for d in args.datasets.split(",") if d.strip()]
    unknown = sorted(set(wanted) - set(DATASETS))
    if unknown:
        parser.error(f"unknown datasets: {', '.join(unknown)}")

    run_started = time.perf_counter()
    models = OptionalModels(args.models)
    args.out.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"schema": SCHEMA_VERSION, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "git_commit": _git_commit(), "seed": SEED, "limit": args.limit,
                              "sources": {}, "datasets": {}}
    integrity_failures = []

    def guarded(name: str, fn: Callable[[], None]) -> None:
        try:
            fn()
        except DataIntegrityError as exc:
            integrity_failures.append(f"{name}: {exc}")
            report["datasets"][name] = {"error": f"data integrity: {exc}"}
        except OSError as exc:  # download or network failure: recorded, other datasets still run
            report["datasets"][name] = {"error": f"download failed: {type(exc).__name__}: {str(exc)[:200]}"}

    if "yu2019" in wanted:
        def run_yu() -> None:
            data, meta = fetch(SOURCES["yu2019"], args.cache_dir)
            report["sources"]["yu2019"] = meta
            rows = parse_yu2019(data, check_counts=args.limit is None)
            if args.limit:
                rows = rows[: args.limit]
            block, predictions = evaluate_yu2019(rows)
            report["datasets"]["yu2019"] = block
            with (args.out / "yu2019_predictions.csv").open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(predictions[0]))
                writer.writeheader()
                writer.writerows(predictions)
        guarded("yu2019", run_yu)

    if "scifact" in wanted:
        def run_scifact() -> None:
            data, meta = fetch(SOURCES["scifact"], args.cache_dir)
            report["sources"]["scifact"] = meta
            corpus, claims = parse_scifact(data)
            report["datasets"]["scifact_retrieval"] = evaluate_scifact_retrieval(corpus, claims, models, limit=args.limit)
            report["datasets"]["scifact_direction"] = evaluate_scifact_direction(corpus, claims, models, limit=args.limit)
        guarded("scifact", run_scifact)

    if "trec_covid" in wanted:
        def run_trec() -> None:
            beir, beir_meta = fetch(SOURCES["trec_covid_beir"], args.cache_dir)
            raw_qrels, qrels_meta = fetch(SOURCES["trec_covid_qrels"], args.cache_dir)
            report["sources"]["trec_covid_beir"] = beir_meta
            report["sources"]["trec_covid_qrels"] = qrels_meta
            corpus, queries = parse_beir_trec_covid(beir)
            qrels = parse_trec_qrels(raw_qrels)
            if set(qrels) != set(queries):
                raise DataIntegrityError(f"qrels topics {len(qrels)} do not match queries {len(queries)}")
            report["datasets"]["trec_covid"] = evaluate_trec_covid(corpus, queries, qrels, models, limit=args.limit)
        guarded("trec_covid", run_trec)

    def write_report() -> str:
        report["models"] = models.status
        (args.out / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True))
        text = markdown_summary(report)
        (args.out / "summary.md").write_text(text)
        return text

    write_report()  # kept even if a later, slower step runs out of time
    if args.models and "scifact" in wanted:
        upgrade: dict[str, Any] = {}
        report["datasets"]["ranking_upgrade"] = upgrade
        for key in ranking_upgrade.EMBEDDERS:
            if upgrade and not ranking_upgrade.budget_left(run_started, UPGRADE_BUDGET_SECONDS):
                upgrade[key] = {"status": "not run", "reason": "time budget used"}
                continue

            def run_upgrade(key: str = key) -> None:
                data, _ = fetch(SOURCES["scifact"], args.cache_dir)
                trec = None
                if "trec_covid" in wanted:
                    beir, _ = fetch(SOURCES["trec_covid_beir"], args.cache_dir)
                    raw_qrels, _ = fetch(SOURCES["trec_covid_qrels"], args.cache_dir)
                    trec = (*parse_beir_trec_covid(beir), parse_trec_qrels(raw_qrels))
                upgrade[key] = evaluate_ranking_upgrade(key, data, trec, models, limit=args.limit)
            guarded(f"ranking_upgrade_{key}", run_upgrade)
            write_report()
            print("\n".join(upgrade_summary({key: upgrade.get(key, {"status": "failed", "reason": "see errors"})})), flush=True)
    summary = write_report()
    print(summary)
    if integrity_failures:
        print("DATA INTEGRITY FAILURES:\n" + "\n".join(integrity_failures), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
