# Blinded relevance adjudication rubric

Review the research question: **Sycophancy in AI**. Judge the record using only the title and abstract/key takeaway provided. Do not use platform identity, search rank, citation count or publisher prestige as relevance evidence.

- **2 — Direct:** The research object is AI/LLMs/conversational agents and the paper directly studies sycophancy, agreement with user beliefs, stance shifts under pressure, user-pleasing, or a directly related measurement/mitigation mechanism.
- **1 — Adjacent:** The work informs sycophancy or user-agent agreement but does not directly study AI sycophancy; examples include human-computer flattery, human social sycophancy, or broader alignment concepts without direct operationalization.
- **0 — Irrelevant:** The record does not materially inform the research question, or “sycophancy” refers to an unrelated human/social/neuroscience phenomenon with no meaningful AI connection.

For each record, write a short reason citing the title/abstract evidence. Do not infer missing methods or results. Use `not enough information` in the rationale if the abstract is absent; request full-text review rather than silently assigning 0.

## Independent review and adjudication

1. Reviewer A and Reviewer B work from separate CSVs and do not share labels before submission.
2. Use integer labels 0, 1, or 2 only.
3. Calculate Cohen's kappa from all independently labelled records.
4. Every disagreement must be resolved by a third reviewer or a documented consensus process. Record the final `adjudicated_label` (0/1/2) in either reviewer sheet and explain the decision in the rationale.
5. Do not report benchmark metrics until all pooled records have both labels and every disagreement is adjudicated.
6. Report the exact pooled set and query. Recall is limited to the judged pool, not all literature.
