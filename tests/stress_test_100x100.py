"""Corpus-aware deterministic stress test: 100 x 100 synthetic records."""
import random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.ranker import score_papers

rng=random.Random(145)
failures=[]
for batch in range(100):
    rows=[]; labels=[]
    for i in range(40):
        rows.append({"title":f"Sycophancy in large language models benchmark {batch}-{i}",
          "abstract":"We evaluate LLM sycophancy, RLHF, user beliefs, truthfulness, alignment and preference models."})
        labels.append("direct")
    for i in range(30):
        rows.append({"title":f"Agreeableness and truthfulness in AI assistants {batch}-{i}",
          "abstract":"We study language model deference and agreement under user pressure."})
        labels.append("adjacent")
    for i in range(30):
        rows.append({"title":f"Neural correlates of human social sycophancy {batch}-{i}",
          "abstract":"Neuroscience study of brain responses, clinical psychology and human social behaviour."})
        labels.append("irrelevant")
    order=list(range(100)); rng.shuffle(order)
    rows=[rows[i] for i in order]; labels=[labels[i] for i in order]
    ranked=score_papers(rows,"sycophancy in AI")
    ranked.sort(key=lambda p:(p.get("rank_tier", 3), -p["relevance_score"], -int(p.get("cited_by_count") or 0)))
    top20=[p["title"] for p in ranked[:20]]
    direct_titles={p["title"] for p,l in zip(rows,labels) if l=="direct"}
    irrelevant_titles={p["title"] for p,l in zip(rows,labels) if l=="irrelevant"}
    d=sum(t in direct_titles for t in top20); irr=sum(t in irrelevant_titles for t in top20)
    if irr or d<18: failures.append({"batch":batch,"direct_top20":d,"irrelevant_top20":irr})
print({"corpora":100,"records_per_corpus":100,"records_scored":10000,"failures":len(failures),"failure_examples":failures[:5]})
if failures: raise SystemExit(1)
