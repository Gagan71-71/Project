#!/usr/bin/env python3
"""Prepare equal-size top-50 and blinded common-pool human review files.

This script does not assign relevance labels. It freezes each platform's supplied
ranking, deduplicates the union, randomizes the review order, and leaves human
labels blank to prevent model self-evaluation.
"""
from __future__ import annotations
import argparse, hashlib, re
from pathlib import Path
import pandas as pd

def norm_title(value):
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())

def load(path, platform):
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    aliases = {c.lower().strip(): c for c in df.columns}
    def pick(*names):
        for n in names:
            if n in aliases: return aliases[n]
        return None
    title = pick("title", "paper", "article title")
    if not title: raise ValueError(f"{platform}: no title column in {path}")
    rank = pick("original_rank", "rank", "position", "result_rank")
    doi = pick("doi")
    abstract = pick("abstract", "summary", "key takeaway", "key_takeaway")
    url = pick("url", "consensus url", "link", "paper url")
    year = pick("year", "publication year", "pubyear")
    authors = pick("authors", "author")
    venue = pick("venue", "journal", "source", "publication")
    out = pd.DataFrame({
        "platform": platform, "title": df[title],
        "doi": df[doi] if doi else "", "abstract_or_takeaway": df[abstract] if abstract else "",
        "url": df[url] if url else "", "year": df[year] if year else "",
        "authors": df[authors] if authors else "", "venue": df[venue] if venue else "",
        "_input_order": range(len(df))
    })
    out = out[out.title.astype(str).str.strip() != ""].copy()
    if rank:
        out["_rank"] = pd.to_numeric(df.loc[out.index, rank], errors="coerce")
        out = out.sort_values(["_rank", "_input_order"], na_position="last")
    else:
        out["_rank"] = out["_input_order"] + 1
    out["original_rank"] = range(1, len(out) + 1)
    return out.drop(columns=["_input_order", "_rank"])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--consensus", required=True)
    ap.add_argument("--scopus", required=True)
    ap.add_argument("--out", default="benchmark/equal_top50_review")
    args = ap.parse_args()
    outdir = Path(args.out); outdir.mkdir(parents=True, exist_ok=True)
    frames = [
        load(args.engine, "Engine"),
        load(args.consensus, "Consensus"),
        load(args.scopus, "Scopus")
    ]
    input_counts = [len(frame) for frame in frames]
    top = []
    for frame in frames:
        chosen = frame.head(50).copy()
        chosen.to_csv(outdir / f"{chosen.platform.iloc[0].lower()}_top50.csv", index=False)
        top.append(chosen)
    pooled = pd.concat(top, ignore_index=True)
    pooled["_title_key"] = pooled.title.map(norm_title)
    pooled["_doi_key"] = pooled.doi.str.lower().str.replace(r"^https?://(dx\\.)?doi\\.org/", "", regex=True).str.strip()
    pooled["_key"] = pooled["_doi_key"].where(pooled["_doi_key"] != "", pooled["_title_key"])
    # Preserve source/rank mapping in a separate key file, not in the blind review sheet.
    records = []
    key_records = []
    for key, group in pooled.groupby("_key", sort=False):
        first = group.iloc[0]
        review_id = hashlib.sha1(key.encode()).hexdigest()[:10]
        records.append({
            "review_id": review_id,
            "title": first.title, "doi": next((x for x in group.doi if x), ""),
            "abstract_or_takeaway": next((x for x in group.abstract_or_takeaway if x), ""),
            "url": next((x for x in group.url if x), ""),
            "year": next((x for x in group.year if x), ""),
            "authors": next((x for x in group.authors if x), ""),
            "venue": next((x for x in group.venue if x), ""),
            "human_label": "", "reviewer_reason": "", "adjudication_status": "unreviewed"
        })
        key_records.append({
            "review_id": review_id,
            "appears_in": "; ".join(sorted(set(group.platform))),
            "engine_rank": next((str(x) for x in group.loc[group.platform=="Engine","original_rank"]), ""),
            "consensus_rank": next((str(x) for x in group.loc[group.platform=="Consensus","original_rank"]), ""),
            "scopus_rank": next((str(x) for x in group.loc[group.platform=="Scopus","original_rank"]), "")
        })
    review = pd.DataFrame(records)
    review["_shuffle"] = review.review_id.map(lambda x: hashlib.sha256(("blind-v1"+x).encode()).hexdigest())
    review = review.sort_values("_shuffle").drop(columns="_shuffle")
    review.to_csv(outdir / "common_pool_blind_human_review.csv", index=False)
    pd.DataFrame(key_records).to_csv(outdir / "reviewer_blinding_key_DO_NOT_SHARE.csv", index=False)
    pd.DataFrame([{
        "platform": f.platform.iloc[0], "records_in_input": count,
        "top50_exported": min(50, len(f))
    } for f, count in zip(frames, input_counts)]).to_csv(
        outdir / "equal_top50_manifest.csv", index=False)
    print(f"Prepared top-50 exports for 3 platforms; {len(review)} unique works in common pool.")
    print(f"Review files: {outdir.resolve()}")
    print("Human labels are intentionally blank; do not use model labels as ground truth.")

if __name__ == "__main__": main()
