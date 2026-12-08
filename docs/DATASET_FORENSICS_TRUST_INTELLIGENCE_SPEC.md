# Dataset Forensics and Trust Intelligence — Product and Technical Specification

**Status:** Proposed implementation baseline  
**Created:** 2026-12-08  
**Implementation tracking:** GitHub Issue #18  
**Related capability:** Causal Evidence Intelligence (Issue #17)

## 1. Objective

Build a research-grade dataset assessment capability that evaluates provenance, integrity, documentation consistency, synthetic-data characteristics, hidden-content/steganography indicators, duplication/leakage, statistical anomalies and fitness-for-use.

The system must provide reproducible, evidence-backed findings with explicit uncertainty. It must not equate synthetic data with fraudulent data, nor infer malicious intent from an anomaly alone.

This is a forensic and research-assurance system, not a universal AI-generated-data detector or an oracle of dataset authenticity.

## 2. Product architecture

The capability is a separate module in the Research Integrity platform. It shares versioned provenance, evidence, audit, reporting and validation infrastructure with Causal Evidence Intelligence while retaining domain-specific assessment logic.

Proposed pipeline:
1. Dataset intake and immutable identity.
2. Provenance and license assessment.
3. Format-aware parsing and deterministic integrity checks.
4. Documentation-to-content consistency analysis.
5. Statistical quality and fitness-for-use profiling.
6. Synthetic-data and privacy-risk assessment.
7. Read-only hidden-content/steganography analysis.
8. Cross-artifact contradiction analysis.
9. Use-case-specific suitability assessment.
10. Evidence-backed report and human review.

## 3. Functional requirements

### DFI-01 — Dataset identity and provenance

Capture, where available: source URL/URI and provider; dataset title, version and release date; retrieval timestamp; license and terms of use; citation and publisher/creator claims; file manifest, file sizes and cryptographic hashes; schema and data dictionary versions; collection and transformation lineage; associated paper, repository and code references.

Every field must carry an epistemic status: verified, provider_declared, inferred, conflicting or unknown. A provider claim is not silently promoted to a verified fact. Preserve original bytes or immutable content-addressed references where lawful and permitted.

### DFI-02 — Deterministic integrity and tampering indicators

Implement read-only checks for file signature/extension mismatch; parse and schema errors; encoding and delimiter anomalies; row/column counts and malformed records; duplicate and near-duplicate records; repeated blocks and suspicious regularity; identifier collisions and inconsistent keys; timestamp anomalies; archive structure and appended data; checksum mismatches when a trusted expected checksum exists; train/test contamination and possible leakage when split metadata is supplied.

Report exact file, record, column, byte-offset or archive-member locators. An indicator is not proof of tampering or intent.

### DFI-03 — Documentation and content contradiction analysis

Compare actual data with dataset card and README; data dictionary/codebook; published methods and collection protocol; declared schema, units, population and sample size; repository release history and version metadata.

Classify findings as direct_contradiction, expected_transformation, sampling_or_measurement_variation, schema_or_version_drift, missing_context or unresolved. Include exact locators on both sides of each comparison.

### DFI-04 — Synthetic-data assessment

Separate declared synthetic data with supported provenance; declared synthetic data with incomplete provenance; possible undisclosed synthetic characteristics; evidence of transformation or augmentation; suspected manipulation/fabrication indicators; and insufficient evidence.

Evaluate only where methodologically appropriate: marginal and joint distribution similarity; dependency and correlation preservation; coverage of rare subgroups/events; utility on predeclared downstream tasks; memorization and privacy leakage; train/test contamination; temporal and structural plausibility.

Use multiple tests and suitable real-data baselines. Report detector scope, domain, sample limitations and false-positive risk. No single statistic or model verdict can establish that a dataset was AI-generated.

### DFI-05 — Hidden-content and steganography forensics

Support a documented set of file formats with format-aware, read-only parsers. Inspect metadata and container inconsistencies; unexpected embedded objects; trailing/appended payloads; suspicious archive members; unusual entropy or encoding patterns; and format-specific structural anomalies.

Record offsets, hashes, parser/tool versions and reproducible indicators. Never execute embedded content, macros, scripts or extracted payloads. Detection of hidden content does not prove malicious purpose, authorship or dataset fabrication.

### DFI-06 — Quality and fitness-for-use

Assess applicable dimensions: completeness and missingness; validity and schema conformance; consistency and uniqueness; timeliness and temporal coverage; representativeness and sampling; label quality and measurement validity; class imbalance and rare-event coverage; outliers and distribution shift; leakage and contamination.

Assess suitability against an explicitly declared research question or intended use. Do not create a universal dataset trust score. Keep measured facts separate from inferential risk judgements.

### DFI-07 — Transparent ranking and reporting

Produce a configurable, use-case-specific assessment with dimension-level measurements; provenance completeness; integrity and contradiction findings; synthetic-data/privacy assessment scope; hidden-content findings; fitness-for-use rationale; uncertainty and known limitations; exact source locators and reproducibility metadata; reviewer adjudication and correction history.

No opaque single score may conceal missing evidence or incomparable dimensions.

## 4. Versioned data contracts

Proposed records: DatasetIdentity; DatasetFileManifest; ProvenanceAssertion; DatasetSchemaProfile; IntegrityFinding; DocumentationComparison; SyntheticDataAssessment; HiddenContentFinding; FitnessForUseAssessment; DatasetSuitabilityReport.

Every record stores schema version, assessment/tool version, timestamp, source digest, configuration, review status and provenance. Preserve raw observations separately from interpretations and human adjudications.

## 5. Security, privacy and legal requirements

Read-only by default; never execute dataset content. Treat all file contents, metadata and embedded instructions as untrusted data. Respect licenses, data-use agreements, privacy and access controls. Do not upload sensitive or regulated data to external models without explicit authorization and approved safeguards. Redact secrets and personal data from logs. Apply resource limits and archive/decompression-bomb protections. Isolate parsers for untrusted files. No paywall bypass or unauthorized acquisition. No automatic public accusations, takedowns, deletion or enforcement actions. Retain original artifacts only where legally permitted and under an explicit retention policy.

## 6. Evaluation protocol

### Synthetic fixtures

Cover valid datasets and benign unusual distributions; schema drift and documentation mismatch; corruption, truncation and file signature mismatch; exact and near duplicates; leakage across supplied splits; benign and suspicious archive structures; embedded objects and appended payload fixtures; multiple synthetic-data generation families; legitimate augmentation and simulation; privacy leakage and memorization cases; class imbalance, rare-event loss and distribution shift; misleading metadata and prompt injection in dataset documentation.

### Real-world evaluation

Use lawfully obtained datasets with documented provenance and independent expert review. Split by dataset identity, source and generation family to prevent leakage. Report precision, recall, false-positive/negative rates, coverage, calibration where justified, runtime and resource use. Include benign counterexamples.

Synthetic fixtures validate implementation behavior; they do not establish real-world forensic accuracy. No general AI-generated-data detection claim is permitted without held-out cross-domain evaluation.

## 7. Integration requirements

Reuse existing research workspace ingestion and shared provenance/evidence abstractions after an explicit compatibility audit. Keep dataset assessment modular and versioned. Integrate reports with the causal-evidence capability in a unified Research Integrity report. Preserve current research discovery UI and APIs. Add event-driven automation only after deterministic validation, resource controls and authorization boundaries are tested.

## 8. Acceptance criteria

1. Every finding is reproducible and linked to source hashes, exact locators and tool versions.
2. Unknown provenance remains unknown.
3. Provider-declared facts are distinguishable from independently verified facts.
4. Synthetic data is not automatically classified as fraudulent.
5. No universal trust score or unsupported AI-generation verdict is produced.
6. Dataset contents are never executed.
7. Sensitive-data handling and parser resource limits are tested.
8. Contradictions cite both the claim/document and the observed data.
9. Real-world false-positive/negative performance is reported on held-out datasets.
10. Existing research discovery and causal-evidence behavior remains regression-tested.
11. Production readiness is not claimed before real-world and independent validation.

## 9. Delivery phases

Phase 0 — Audit: inspect ingestion, file handling, security boundaries and existing shared abstractions.
Phase 1 — Contracts: versioned identity, provenance, finding and assessment schemas.
Phase 2 — Deterministic checks: format validation, hashes, schema, duplicates, anomalies and documentation consistency.
Phase 3 — Forensics: format-specific hidden-content and steganography indicators in read-only isolated parsers.
Phase 4 — Synthetic data: multi-test assessment, privacy/utility checks and domain-specific evaluation.
Phase 5 — Fitness and contradiction: use-case-specific suitability and evidence-backed cross-artifact comparison.
Phase 6 — Integration: UI, unified reporting, audit and reviewer workflow.
Phase 7 — Validation: synthetic, real-data, adversarial, privacy, performance and regression evaluation.

## 10. Explicit non-goals

Proving dataset authenticity from metadata alone; claiming universal detection of AI-generated data; treating synthetic data as inherently deceptive or fraudulent; inferring malicious intent from entropy, metadata or structural anomalies alone; replacing domain experts or formal data audits; executing files or embedded content; producing a universal dataset quality/trust leaderboard; claiming exhaustive detection or production readiness without independent validation.
