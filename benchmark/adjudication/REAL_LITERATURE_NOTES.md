# real_pairs.v1 — curation notes

Status: provisional, curated by an LLM on 2026-12-17. Every PMID, DOI, year, journal and title came from PubMed `get_article_metadata` results fetched in this session. Findings are paraphrased from PubMed abstracts only. No full text was read. Licence and access came from PubMed `get_copyright_status`: none of the 18 articles reported an open-access licence. Three have free PMC copies (PMC3731075, PMC2665940, PMC4551392) but no OA licence. All are recorded as `abstract_only`.

## Search queries used (PubMed search_articles)
- `Risks and benefits of estrogen plus progestin in healthy postmenopausal women Women's Health Initiative randomized controlled trial`
- `Grodstein[Author] postmenopausal hormone therapy coronary heart disease Nurses' Health Study`
- `Hernán observational studies analyzed like randomized experiments postmenopausal hormone therapy coronary heart disease`
- `intensive versus conventional glucose control critically ill NICE-SUGAR`
- `van den Berghe intensive insulin therapy critically ill patients 2001`
- `Griesdale intensive insulin therapy mortality critically ill meta-analysis NICE-SUGAR`
- `Effects of intensive glucose lowering in type 2 diabetes ACCORD` (2008)
- `Intensive blood glucose control and vascular outcomes in patients with type 2 diabetes ADVANCE` (2008)
- `Long-term effects of intensive glucose lowering on cardiovascular outcomes ACCORD`
- `Intensive blood-glucose control with sulphonylureas or insulin compared with conventional treatment UKPDS 33`
- `10-year follow-up of intensive glucose control in type 2 diabetes Holman`
- `effect of vitamin E and beta carotene on the incidence of lung cancer and other cancers in male smokers`
- `Lack of effect of long-term supplementation with beta carotene on the incidence of malignant neoplasms and cardiovascular disease`
- `Randomised controlled trial of vitamin E in patients with coronary disease Cambridge Heart Antioxidant Study`
- `Vitamin E supplementation and cardiovascular events in high-risk patients Heart Outcomes Prevention Evaluation`
- `Nissen rosiglitazone myocardial infarction death cardiovascular causes`
- `rosiglitazone RECORD cardiovascular outcomes open-label trial Home`
- `Hydroxychloroquine and azithromycin as a treatment of COVID-19 open-label non-randomized clinical trial Gautret`
- `Effect of Hydroxychloroquine in Hospitalized Patients with Covid-19 RECOVERY`
- `Empagliflozin cardiovascular outcomes and mortality in type 2 diabetes` (2015)
- `Dapagliflozin and cardiovascular outcomes in type 2 diabetes DECLARE-TIMI 58` (2019)

Note: the ACCORD 2008 PMID (18539917) was not in the ACCORD search hits. I fetched it by metadata lookup, and the record returned matched the expected title, journal and trial. It is verified by metadata, not found by search.

## Candidates considered and rejected
- **Gautret 2020 HCQ+azithromycin (PMID 32205204) vs RECOVERY HCQ (PMID 33031652).** This was planned as DIFFERENT_OUTCOME (viral load vs 28-day mortality) / methodological. Rejected because PubMed metadata shows Gautret 2020 was **retracted** (Int J Antimicrob Agents 2025;65:107416). A retracted source should not anchor a benchmark item. RECOVERY was verified but is left unused.
- **ACCORD 2008 vs ACCORD 5-year follow-up (PMID 21366473)** as DIFFERENT_TIME_HORIZON. Rejected because the follow-up shows the same direction (mortality HR 1.19 vs 1.22). There is no apparent disagreement. UKPDS 33 vs UKPDS 80 was used instead.
- **Grodstein 2000 Ann Intern Med NHS (PMID 11119394)** as the observational HRT source. I chose the 1996 NEJM paper instead because it reports estrogen+progestin specifically, matching the WHI arm. The 2000 paper reports a pooled current-user RR of 0.61 and a combined-therapy CVD RR of 0.91, which is less clean.
- **NHS 1996 vs WHI as DIRECT_CONTRADICTION.** Rejected: the designs, ages and estimands differ (see REAL-CON-01/02).
- **van den Berghe vs NICE-SUGAR as DIRECT_CONTRADICTION.** Rejected: they differ in setting (surgical vs mixed ICU), comparator glucose target and mortality time point. It is labelled POSSIBLE_CONTRADICTION.
- No pair met the DIRECT_CONTRADICTION criteria, so the set has zero.

## Caveats / doubts
- UKPDS 33 (PMID 9742976) has **no DOI in PubMed metadata**. The doi field is left empty on purpose, not filled from memory. Its PubMed abstract is truncated.
- The abstracts for NHS 1996, UKPDS 33 and Nissen 2007 carry PubMed correction notices. The numbers are taken as shown in the current abstract.
- EMPA-REG: the abstract does not state the share of patients with established CVD. The DIFFERENT_POPULATION call (REAL-CON-10) rests partly on the DECLARE abstract (10,186 of 17,160 without ASCVD). It could arguably be HETEROGENEITY, since the MACE CIs overlap.
- REAL-CON-02 and REAL-CON-06 also involve shared cohorts. COHORT_OVERLAP is a secondary feature there, and the primary label was chosen as the more explanatory one.
- REAL-CON-04 (NICE-SUGAR vs Griesdale) is the review-vs-primary item.
- All classifications rest on abstracts only. A full-text check would raise confidence for REAL-CON-03, -05, -08 and -10.
