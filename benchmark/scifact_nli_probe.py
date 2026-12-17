"""Temporary probe: NLI probabilities for SciFact claim/abstract pairs (train and dev).

Prints a gzip+base64 JSON blob of numbers only (ids, labels, probabilities; no
dataset text) between markers so the calibration can be done offline from the
CI log. Not part of the product; removed once the verifier is calibrated.
"""
from __future__ import annotations

import argparse, base64, gzip, importlib.util, io, json, sys, tarfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("elv", ROOT / "benchmark" / "expert_labelled_validation.py")
elv = importlib.util.module_from_spec(spec); sys.modules["elv"] = elv; spec.loader.exec_module(elv)


def claims_split(data: bytes, name: str) -> list[dict]:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        handle = archive.extractfile(f"data/claims_{name}.jsonl")
        return [json.loads(l) for l in handle.read().decode("utf-8").splitlines() if l.strip()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", type=Path, default=ROOT / ".cache" / "expert_datasets")
    parser.add_argument("--models", default="cross-encoder/nli-deberta-v3-small,"
                                            "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    data, _ = elv.fetch(elv.SOURCES["scifact"], args.cache_dir)
    corpus, _ = elv.parse_scifact(data)
    pairs = []
    for split in ("train", "dev"):
        for claim in claims_split(data, split)[: args.limit]:
            evidence = claim.get("evidence") or {}
            for doc_id in claim.get("cited_doc_ids") or []:
                doc = corpus.get(str(doc_id))
                if doc is None:
                    continue
                sets = evidence.get(str(doc_id)) or []
                labels = {s["label"] for s in sets}
                label = labels.pop() if len(labels) == 1 else ("NEI" if not labels else "MIXED")
                rationale = sorted({i for s in sets for i in s["sentences"]})
                pairs.append({"split": split, "claim_id": claim["id"], "doc_id": str(doc_id), "label": label,
                              "rationale": rationale, "n_sent": len(doc["sentences"]),
                              "_claim": claim["claim"], "_sents": doc["sentences"], "_title": doc["title"]})
    print(f"pairs={len(pairs)}", flush=True)
    out = {"pairs": [{k: v for k, v in p.items() if not k.startswith("_")} for p in pairs], "models": {}}
    for name in [m for m in args.models.split(",") if m]:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        started = time.time()
        tok = AutoTokenizer.from_pretrained(name)
        model = AutoModelForSequenceClassification.from_pretrained(name).eval()
        id2label = {int(k): str(v).lower() for k, v in model.config.id2label.items()}
        order = [next(i for i, l in id2label.items() if l.startswith(x)) for x in ("entail", "neutral", "contra")]
        def probs(premises, hyps):
            # Batch by length so short sentences are not padded to abstract length.
            idx = sorted(range(len(premises)), key=lambda k: len(premises[k]) + len(hyps[k]))
            res = [None] * len(premises)
            for i in range(0, len(idx), 32):
                chunk = idx[i:i+32]
                enc = tok([premises[k] for k in chunk], [hyps[k] for k in chunk], truncation=True,
                          max_length=512, padding=True, return_tensors="pt")
                with torch.no_grad():
                    p = torch.softmax(model(**enc).logits, dim=-1).tolist()
                for k, r in zip(chunk, p):
                    res[k] = [round(r[j], 4) for j in order]
            return res
        prem, hyp, index = [], [], []
        for n, p in enumerate(pairs):
            for s, sent in enumerate(p["_sents"]):
                prem.append(sent); hyp.append(p["_claim"]); index.append((n, s))
            prem.append(p["_title"] + ". " + " ".join(p["_sents"])); hyp.append(p["_claim"]); index.append((n, -1))
        flat = probs(prem, hyp)
        sent_probs = [[None] * (p["n_sent"]) for p in pairs]
        abstract_probs = [None] * len(pairs)
        for (n, s), pr in zip(index, flat):
            if s < 0:
                abstract_probs[n] = pr
            else:
                sent_probs[n][s] = pr
        out["models"][name] = {"order": ["entailment", "neutral", "contradiction"], "sentences": sent_probs,
                               "abstract": abstract_probs, "seconds": round(time.time() - started, 1)}
        print(f"{name}: {len(flat)} pairs in {time.time() - started:.0f}s", flush=True)
        _dump(out)
    return 0


def _dump(out):
    # Printed after every model so a later timeout does not lose earlier results.
    blob = base64.b64encode(gzip.compress(json.dumps(out, separators=(",", ":")).encode())).decode()
    print("NLI_PROBE_BEGIN")
    for i in range(0, len(blob), 4000):
        print(blob[i:i+4000])
    print("NLI_PROBE_END", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
