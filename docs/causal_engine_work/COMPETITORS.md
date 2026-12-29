# How competitors are wired, compared with our engine

Read on 2026-12-29 from public pages, mostly search excerpts. Vendor claims are not independently checked.
**No head-to-head run exists, so "ours is better" or "ours is worse" overall is not proven.**

| Tool | How it is wired | Source |
|---|---|---|
| Consensus | Meaning search plus keyword search over 400M+ papers; reorder by recency, citations, journal; a larger model reorders the top 20; AI reads and summarises; retracted papers excluded | [help page](https://help.consensus.app/en/articles/9922673-how-consensus-works) |
| Elicit | Gather, screen titles/abstracts, optional full-text screen, extract to a table, report | [support](https://support.elicit.com/en/articles/14759154-systematic-reviews-in-elicit) |
| scite | A trained model labels each citing sentence supporting, mentioning or contrasting | [paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC8608186) |
| PaperQA2 (open source) | Agent searches repeatedly, follows citations, summarises and reorders text chunks, checks contradictions | [code](https://github.com/future-house/paper-qa) |
| Causaly | Life-science knowledge graph of cause-effect links with supporting and opposing evidence | [page](https://www.causaly.com/research-applications/bio-graph) |
| OpenEvidence | Medicine only, licensed publisher content, cited answers | vendor and third-party summaries |

One independent preprint reported that Elicit's search found 158 of 5,285 studies
([medRxiv](https://www.medrxiv.org/content/10.64898/2026.10.02.26364621v1), not peer reviewed).

## Ours, from the code
- Six search sources: OpenAlex, Crossref, Semantic Scholar, arXiv, Europe PMC, PubMed.
- NeuroSync can read open-access full text for its top papers; the chat path reads up to 20 abstracts.
- Verdict levels, quote checking, safeguard checks and abstention (see GUARDRAILS.md).
- A citation graph of retrieved papers. No step was found that follows citations to fetch new papers.

## Where we stand (a reading of the designs, not a measurement)
- **Possibly ahead:** explicit causal verdict rules that can refuse to answer.
- **Behind:** corpus size, searching more than once, following citations, reordering passages.
- **Also behind, by our own test:** strict rules gave 0 of 16 correct firm verdicts in every stream.
- **Energy:** two web searches found no energy causal-evidence tool. That is not proof none exists.

## What to borrow, in order (each must pass the batch gate)
1. Passage reorder and summary before judging (PaperQA2).
2. A second search round plus citation following (PaperQA2).
3. Full text in the chat path too.
4. Table extraction of effect size, interval and design per paper (Elicit).
5. Supporting/contrasting labels from citing papers (scite idea, our own model).
6. One name per concept across papers, for energy first (Causaly idea).

1 to 3 change what the engine reads, so they need retrieval tests as well as the case sets above.
The repo's `benchmark/competitive_benchmark_programme.py` can hold a real head-to-head once someone
collects competitor answers from their own accounts.
