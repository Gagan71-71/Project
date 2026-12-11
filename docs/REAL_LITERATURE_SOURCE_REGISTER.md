# Real Literature Source Register

## Primary 30-case source
Klein, R. A., et al. (2018). *Many Labs 2: Investigating Variation in Replicability Across Samples and Settings*. Advances in Methods and Practices in Psychological Science. DOI: 10.1177/2515245918810225. Publisher full text: https://journals.sagepub.com/doi/10.1177/2515245918810225

The 32 rows in `benchmark/disagreement/real_literature_32_cases.json` are transcribed from Table 2 in the publisher full text. The paper reports 28 effects; four effect-specific subgroup splits are represented separately, giving all 32 displayed comparison rows. The table provides original estimates and 95% CIs, pooled replication estimates and 95% CIs, and the article states that positive effect sizes indicate effects consistent with the original study direction.

The table includes examples of same-direction replication, attenuated effects, replication estimates whose CIs include zero, and estimates in the opposite direction. The paper also reports heterogeneity analyses; 11 of 28 effects showed significant heterogeneity by its Q test, and the article cautions against attributing observed differences to sample/setting moderators without testing them.

## Additional methodological sources used to shape the audit
1. Open Science Collaboration (2015), *Estimating the reproducibility of psychological science*. DOI: 10.1126/science.aac4716. https://doi.org/10.1126/science.aac4716
2. Hagger et al. (2016), *A Multilab Preregistered Replication of the Ego-Depletion Effect*. DOI: 10.1177/1745691616652873. https://doi.org/10.1177/1745691616652873
3. Dang et al. (2021), *A Multilab Replication of the Ego Depletion Effect*. DOI: 10.1177/1948550619887702. https://doi.org/10.1177/1948550619887702
4. Vohs et al. (2021), *A Multisite Preregistered Paradigmatic Test of the Ego-Depletion Effect*. DOI: 10.1177/0956797621989733. https://doi.org/10.1177/0956797621989733
5. Salcher-Konrad et al. (2024), *Treatment Effects in Randomized and Nonrandomized Studies of Pharmacological Interventions: A Meta-Analysis*. DOI: 10.1001/jamanetworkopen.2024.36230. https://doi.org/10.1001/jamanetworkopen.2024.36230
6. Wang et al. (2025), *SciVer: Evaluating Foundation Models for Multimodal Scientific Claim Verification*. DOI: 10.18653/v1/2025.acl-long.420. https://aclanthology.org/2025.acl-long.420/
7. Wan et al. (2026), *Retrieving Facts or Reinforcing Beliefs? Towards Understanding Confirmation Bias in RAG Systems for Scientific Claim Verification*. DOI: 10.18653/2026.emnlp-main.44. https://aclanthology.org/2026.emnlp-main.44/

## Limitations
The 30-case dataset is source-table grounded and its CI-based directional triage is unit-tested. It is not an expert-adjudicated gold standard. The CI rule does not perform a formal test of the difference between original and replication estimates, and it does not account for all design, measurement, dependence, multiplicity, or transportability issues. A nonsignificant result is not treated as proof of no effect.
