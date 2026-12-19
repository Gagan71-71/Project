# Seven evidence gaps: research, integration and build (2026-12-19)

Branch `causal/evidence-gaps`, stacked on draft PR #245 (`causal/evidence-quality-weighting`). Draft only; a
person merges.

## What was asked

Research seven gaps that most AI research tools leave open, see how they fit the causal engine as built, build
them, test them on real PubMed and ClinicalTrials.gov data with a separate Claude as judge, and report honestly.
Gagan added: each piece of evidence shows a short snippet that expands to the exact sentence and number it rests
on.

## Research summary

A tool is credited with a feature only where a page we read says so. Full notes and every URL read are in the
project's task notes (`gap_research.md`); the main sources are listed at the end.

| Gap | Established method | Existing tools (verified only) | Engine before this branch |
|---|---|---|---|
| 1 Honest abstention | GRADE imprecision (Guyatt 2011, GRADE 6): interval crosses the decision threshold, below optimal information size, interval includes RR < 0.75 or > 1.25. Selective prediction (Kamath 2020: a separate calibrator answers more at the same accuracy). | Consensus drops unsure papers quietly; ScholarQA tends to use loosely relevant evidence. No tool read gives "insufficient" with reasons. | Floor abstains to INSUFFICIENT_EVIDENCE; LightGBM gate abstains per reading. No reasons listed. |
| 2 Non-significant is not "no effect" | Altman & Bland 1995; interval-based judgement (GRADE 6); CONSORT for non-inferiority/equivalence (Piaggio 2012). Spin in null trials: Boutron 2010, 58% of abstract conclusions in 72 null trials. | None verified. | Rule R2 and the verdict floor stop "refuted" from a null result. No reading of how wide the null is. |
| 3 Evidence over time | Medical reversal (Prasad 2013: 146 of 363 NEJM trials of established practice reversed it); cumulative meta-analysis (Lau 1992); living reviews. PubMed CommentsCorrections relations (RetractionIn, ErratumIn, ExpressionOfConcernIn, UpdateIn). | Scite shows notices and contrasting citations; retraction flags inconsistent across tools (Tay 2025). No tool verified to label superseded findings. | PR #245: integrity tags and `mark_superseded` among the top papers, no population check. |
| 4 Unpublished trials | Registry vs publication matching. Ross 2012: 46% of NIH trials published within 30 months. Jones 2013: 29% of large trials unpublished, 78% of those with no registry results. Huser & Cimino: PubMed [si] NCT links are precise, but a missing link is not proof (44% found by manual search). | TrialsTracker family audits sponsors, not a clinical question. Trialstreamer lists linking as future work. | `representation_audit` share-of-positive signal only. |
| 5 Who was in the trials | GRADE indirectness (GRADE 8). CKD exclusions common in CV trials (Coca 2006: 56%). PICO extraction (EBM-NLP). | Consensus shows population tables; mismatch flag not described. | Rerank checks the question's population fit; nothing about a particular patient. |
| 6 Funding and spin | Lundh 2017 Cochrane: industry sponsorship RR 1.27 for favourable results, 1.34 for favourable conclusions; ordinary risk-of-bias items miss it. Automated spin (DeSpin, Koroleva 2020). | None verified to use funding or spin in a verdict. | Nothing. |
| 7 Traceable verdicts | SciFact rationale sentences; Evidence Inference spans. | Consensus quotes sentences; ScholarQA maps excerpts; Elicit shows quotes. None verified to cite down to the effect estimate and interval. | Floor already checks each statement's sentence id and number. No snippet/expand view, no offsets. |

What we could not read: ClinicalTrials.gov API v2 documentation (JavaScript page), Undermind's whitepaper
(robots.txt), the text of Altman & Bland 1995. API v2 field names were taken from a third-party reference and match
the live connector data.

## Integration plan as built

One new deterministic module, `src/sycophancy_search/evidence_appraisal.py`, runs at the end of
`causal_llm_pipeline.run` and writes `out["appraisal"]`. It changes no prompt, so Claude's rerank and adjudication
calls are the same as on #245, and it never changes the verdict. It reuses what exists:

- the sentence sheets (now with character offsets) and the rule parser's effect readings;
- #245's design ladder, sample size and integrity tags (`evidence_quality`);
- the rerank's verified population fit (for reversals).

| Gap | Function | Output |
|---|---|---|
| 1 | `abstention_reasons` | NO_MATCHING_TRIAL, NO_CHECKED_NUMBER, CI_INCLUDES_NO_EFFECT, INCONSISTENT, INDIRECT_ONLY, FLOOR_HELD_BACK, SMALL_INFORMATION, each with sentences or papers |
| 2 | `interpret_null` | not_null / non_inferiority_shown / equivalence_shown (stated margin) / no_important_difference (inside 0.75 to 1.25) / inconclusive / unreadable |
| 3 | `evidence_timeline` | papers by year, the standing reading by year, reversals only when both populations were verified |
| 4 | `registry_audit` | each registered trial as published_in_pool / published_not_in_pool (a retrieval gap) / registry_results_only / no_publication_found / not_due; participants without publication; risk serious / some / low / unknown |
| 5 | `applicability` | for a described patient (age, sex, eGFR): inside / outside per trial from registry limits, then abstract |
| 6 | `funding`, `spin` | funding line and registry sponsor (industry or not, with basis); spin: positive conclusion with a non-significant primary outcome, trend language |
| 7 | `evidence_cards`, `verify_cards` | snippet, then expand: PMID, DOI, link, sentence, its offsets in the abstract, the number and its offsets, rule reading, null reading, checks; a mechanical re-check of every offset |
| all | `certainty` | GRADE-style level with domains; labelled as an automated estimate, not an expert rating |

Also fixed on #245's code because the new steps depend on them: sample size was read from "COVID-19" and similar
(lookbehind added), and a "Retraction Notice" publication type now counts as a notice.

## Known limits (before testing)

- Abstracts only: risk of bias is not assessed; spin rules see the abstract's words, not the full paper.
- Registry search terms decide which trials are audited; a broad condition search over-counts unrelated trials and
  a narrow one misses some. No outcome-switching check yet (registered vs reported primary outcome).
- Sponsor class from the connector is a name rule (the connector gives the name only); API v2 gives the class.
- Timeline covers the adjudicated top papers only.
- Applicability uses eligibility limits, not the age or kidney function of the people actually enrolled.

## Main sources read

Guyatt 2011 GRADE 6 and 8 (via PMC); Kamath 2020 (ACL); Boutron 2010 (JAMA, abstract); Otte 2022; Prasad 2013;
Lau 1992; Ross 2012 (NLM LHNCBC); Jones 2013; Huser & Cimino 2013; COMPare 2019; Lundh 2017 (Cochrane MR000033);
Koroleva 2020 (BioNLP); Wadden 2020 SciFact (EMNLP); DeYoung 2020 Evidence Inference 2.0 (BioNLP); NLM DataBank and
CommentsCorrections documentation; Consensus, Elicit, ScholarQA, OpenEvidence, Epistemonikos pages; Aaron Tay's
2025 tool comparisons; Stanford HAI on unsupported citations.

## Test on real data (code frozen at 754fe39, no changes after)

References were written at 08:10Z before any data was fetched (`gaps-test/references.json` in the project files).
Data: PubMed and the Clinical Trials connector only (direct API access is blocked from the test container). Pools:
G1 SGLT2 inhibitors and CKD progression (168 papers, 41 randomised registered trials, patient age 82, female,
eGFR 15); G2 spironolactone in HFpEF (127, 9); G3 estrogen plus progestin and CHD (138, no registry); G4
ivermectin and COVID-19 mortality (146 reused from the earlier test, 40). Claude's three calls per question were
answered by a fresh Claude per call. Three separate Claude judges checked the output against PubMed and the
registry. Some registry records were copied by hand by the collecting agent because the connector returned them
inline; the judges did not find copying errors but this is a possible source of error.

| Gap | Result |
|---|---|
| Verdicts (unchanged engine) | 3 right, 1 acceptable (G3: the floor held back "refuted, increase", which was the better answer) |
| 1 Reasons | true in 3 of 4; G1 listed none |
| 2 Null readings | 5 of 5 correct by the rule; TOPCAT's "no important difference" (0.77 to 1.04) is clinically debatable and not marked as borderline |
| 3 Timeline | 6 of 7 standing readings right; both "reversals" false (one read an absolute-risk sentence, one called no-difference-to-harm a reversal) |
| 4 Registry | strong links right (9 of 9 in pool; 2 of 5 out-of-pool links were background references the registry mislabels as results). Of 63 trials labelled without publication, 36 do have one (57% wrong): the check only looks in the pool and the registry's own references, not PubMed by NCT number. 22 of 77 audited trials were not about the question. TOGETHER was not in the registry search (platform trial, not COMPLETED). Retracted trial reports were counted as unpublished. Publication-bias "serious" in G1, G2, G4 is therefore not reliable. |
| 5 Patient fit | 10 of 15 checks right; overall should be "indirect" (eGFR 15 is below every trial's floor) but read "partly indirect": limits taken from outcome or subgroup sentences in abstracts, EMPA-KIDNEY's registry limit missed |
| 6 Funding / spin | industry readings 5 of 5 right, 2 non-industry left unknown; spin precision 5 to 7 of 9, 2 of 30 unflagged abstracts missed, recall roughly 35 to 45% |
| 7 Cards | 37 of 37 sentences at their offsets; 1 number check failed and was caught; 10 of 37 cards carry statements a reader would question (wrong drug, surrogate, design paper), which comes from the adjudicated statements, not the card mechanics; role label "points the other way" is confusing on a null verdict |
| Certainty | sensible only for G4; G3 rated "high" while the floor abstained |

### Fixes this calls for (not made: they would be written after seeing the scores)

1. Registry: look up each due trial in PubMed by NCT number (the [si] field and the text), then title and acronym;
   ignore RESULT references published before the trial started; mark retracted reports as retracted, not missing;
   keep only trials whose intervention, population and outcome match the question (the rerank fit check); include
   platform trials with any status when an arm is complete.
2. Patient fit: read limits from the registry's eligibility text first, including "≥20 and <45" style ranges;
   from an abstract, only from the METHODS sentence that describes eligibility.
3. Timeline: use only rule-verified statements of the main outcome; call a change from no difference to harm a
   "new harm signal", and a reversal only when an earlier significant result is overturned.
4. Certainty: never above "low" when the floor held back the model's verdict; leave publication bias "not
   assessed" until the registry check is fixed.
5. Cards: fall back to the parsed number when the cited value is a phrase; label roles relative to the question
   ("for", "against", "no clear difference").
6. Mark null readings within 0.05 of a threshold as borderline.
