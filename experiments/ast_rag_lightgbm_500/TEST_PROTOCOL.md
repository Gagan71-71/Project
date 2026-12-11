# 500-query experiment test protocol

The benchmark is an isolated retrieval experiment, not a production feature.

## Dataset design
- 500 query groups, deterministically generated from 20 task families.
- 10 code candidates per query: direct support, explicit contradiction/bypass, adjacent context, and hard negatives.
- 70% training / 30% held-out split by query ID, never by individual candidate.
- LightGBM receives only structural and lexical candidate features; labels and polarity are excluded from the feature matrix.

## Reported measures
- nDCG@5 and MRR for graded ranking quality.
- Recall@5 for directly relevant evidence.
- Counterevidence coverage@5 to detect loss of contradiction candidates.
- AST parse success and total elapsed time.

## Known boundary
The generated corpus is intentionally controlled. It cannot establish performance on arbitrary Python repositories, non-Python languages, PDFs, academic prose, or live research questions. The result is a screening experiment only.
