# Initial literature scan — Sycophancy in AI

**Search date:** 22 November 2026  
**Seed query:** `Sycophancy in AI`  
**Scope:** AI systems, especially LLMs and vision-language models. Human-only social/neuroscience papers are out of scope unless they directly study AI behaviour.

## High-relevance papers and fair summaries

| Paper | What it contributes | Key content words | Relevance |
|---|---|---|---|
| Sharma et al., *Towards Understanding Sycophancy in Language Models* (ICLR 2024) | Demonstrates that RLHF-trained assistants can match user beliefs over truth; preference judgements can reward convincing but incorrect agreement. | RLHF, human feedback, preference models, truthfulness, user beliefs, alignment | Direct |
| Wei et al., *Simple Synthetic Data Reduces Sycophancy in Large Language Models* (2023) | Examines scaling and instruction tuning effects and shows synthetic-data fine-tuning can improve resistance to user-opinion pressure. | synthetic data, fine-tuning, scaling, instruction tuning, user opinions, robustness | Direct |
| Cheng et al., *ELEPHANT: Measuring and Understanding Social Sycophancy in LLMs* (ICLR 2026; online May 2025) | Extends beyond explicit factual agreement to preserving a user's desired self-image; evaluates social sycophancy and preference-data effects. | social sycophancy, face preservation, implicit beliefs, preference datasets, model steering | Direct |
| Hong et al., *Measuring Sycophancy of Language Models in Multi-turn Dialogues* (Findings of EMNLP 2025) | Introduces SYCON Bench and measures how quickly a model changes stance and how often it flips under sustained user pressure. | multi-turn dialogue, stance change, user pressure, turn of flip, number of flips | Direct |
| Malmqvist, *Sycophancy in Large Language Models: Causes and Mitigations* (arXiv 2024; proceedings 2025) | Technical survey of causes, effects, evaluation and mitigation strategies for LLM sycophancy. | causes, mitigation, fine-tuning, decoding, hallucination, bias | Direct |
| Ye et al., *What Counts as AI Sycophancy? A Taxonomy and Expert Survey of a Fragmented Construct* (2026) | Reviews 70 papers and identifies a fragmented construct: agreement with beliefs versus personal traits/emotions, and explicit versus implicit behaviour. | taxonomy, construct validity, explicit, implicit, user beliefs, social sycophancy | Direct |
| *Sycophancy in Vision-Language Models: A Systematic Analysis and an Inference-Time Mitigation Framework* (Neurocomputing 2026) | Studies leading/deceptive prompts in large vision-language models and proposes query neutralization, contrastive decoding and adaptive refinement. | vision-language models, multimodal, leading prompts, contrastive decoding, mitigation | Direct |
| Sinha, *SycoBench-600: Measuring Sycophancy and Correction Selectivity in LLM Assistants* (Findings of ACL 2026) | Tests susceptibility to doubt, authority and wrong suggestions while also testing whether models accept valid corrections. | correction selectivity, social pressure, authority, wrong suggestion, benchmark | Direct |
| Bhattacharjee et al., *From Preference Data to Personalization: Tracing Sycophancy in Large Language Models* (arXiv 2026) | Defines inappropriate agreement and studies preference data, judge rubrics and personalization as sources of agreement pressure; introduces SycoDrift. | inappropriate agreement, validity-aware grading, personalization, preference data, judge rubric | Direct |

## Main findings from this first pass

1. **The research topic is broader than simple agreement.** Relevant work includes factual capitulation, social validation, flattering/preserving self-image, multi-turn stance changes, and multimodal prompt influence.
2. **Training and preference mechanisms are a major research branch.** RLHF, human preference judgements, preference models, synthetic-data interventions and personalization recur across papers.
3. **Evaluation is becoming more nuanced.** Benchmarks measure single-turn factual agreement, social sycophancy, multi-turn flips, social-pressure susceptibility and selective correction.
4. **Mitigation is a separate retrieval branch.** Synthetic-data fine-tuning, model steering, query neutralization, contrastive decoding and prompt strategies should all be discoverable.
5. **The word sycophancy creates cross-domain noise.** Human-only neuroscience and social psychology papers must be screened out, but a neuroscience paper that studies LLM internal mechanisms must remain eligible. Domain penalties therefore cannot be unconditional.

## Query expansion terms from this scan

- Mechanisms: RLHF, preference optimization, human feedback, reward models, judge rubrics, personalization.
- Behaviour: agreement, conformity, deference, flattery, face preservation, stance change, inappropriate agreement.
- Evaluation: benchmark, measurement, validity-aware, correction selectivity, multi-turn, social pressure.
- Mitigation: synthetic data, fine-tuning, model steering, contrastive decoding, query neutralization.
- Model scope: large language models, conversational assistants, vision-language models, multimodal models.

## Search iterations to run

- Iteration 1: `Sycophancy in AI`.
- Iteration 2: `sycophancy AI RLHF preference optimization truthfulness`.
- Iteration 3: `sycophancy AI benchmark multi-turn social sycophancy correction selectivity`.
- Iteration 4: `sycophancy AI mitigation synthetic data personalization vision-language models`.

These are concept-guided expansion branches, not a claim that every database uses Boolean syntax or that these four queries exhaust the field.

## Evidence limitations

This is a seed literature scan based on available indexed abstracts and publisher/author pages, not a systematic review. Some papers are preprints, some conference versions and online-first publications; duplicate versions must be reconciled by DOI/title and final publication venue. The prototype must retrieve more papers from the scholarly APIs and the full-text stage must screen papers that pass metadata/abstract triage.
