# Claim verification with deterministic restrictions and a local verifier

Directive section 5.7. This page describes the checked claim pipeline: what it
does, how to switch on the local verifier, and what it cannot do.

## What it is

`verify_claim_checked(claim, evidence, verifier=None)` in
`src/sycophancy_search/claim_verification.py`:

1. Splits the statement into atomic parts (`decompose_claim`, unchanged).
2. Separates evidence by eligibility (`split_eligible_evidence`, unchanged):
   search-result rows (`source_class: search_snippet`) and model output are
   excluded outright.
3. For each part and each candidate evidence item, runs the deterministic
   checks in `src/sycophancy_search/claim_checks.py`.
4. Optionally asks a verifier for a passage-level judgment
   (`supports` / `contradicts` / `neutral` / `insufficient`, confidence, a
   verbatim quote, a rationale).
5. Applies the deterministic restrictions to that judgment. **They always win.**
6. Combines per-source effects into an outcome per part and for the claim.

The earlier `verify_claim` (title-case outcomes, passage engine) is kept for
compatibility; it now also reports `verifier_unavailable` instead of raising
when a verifier drops out.

### Outcomes

| Outcome | Meaning |
|---|---|
| `supported` | At least one grounded, unrestricted judgment from a primary or peer-reviewed source supports the part, and nothing eligible contradicts it. |
| `partially_supported` | Support exists but is restricted (abstract only, causal overstatement, number not found, secondary source, scope differs, some verifier outputs invalid). |
| `contradicted` | Grounded, same-population evidence contradicts the part and nothing supports it. A compound claim with any contradicted part is `contradicted`, with `misleading: true` when other parts are supported. |
| `conflicting` | Eligible evidence both supports and contradicts the part. |
| `insufficient_evidence` | Evidence was checked but takes no confident, unrestricted position, or only snippets were available. |
| `unverified` | No verifier configured, verifier unavailable, every verifier output invalid, or no eligible evidence at all. |

Each part lists `supporting_evidence` and `contradicting_evidence` as
structured references: `source_id`, `identifier` (DOI, PMID, URL or paper id),
`source_class`, `text_scope`, `locator` (`page`, `page_end`, `section`,
`char_start`, `char_end`, `offset_basis`), `quote`, `quote_verified`,
`quote_match`. Every per-source judgment, with its checks and restrictions, is
kept under `judgments` for audit.

## Deterministic checks

All checks are lexical, deterministic and offline.

| Check | Flag(s) | Strength |
|---|---|---|
| Exact quotation against supplied full text / abstract / passage. Only whitespace, soft hyphens and line-break hyphenation (`re-\nduced`) are normalised; case and wording are not. Supplied `quote_start_char` / `quote_end_char` must point at the quote. The quote must share at least two content words with the claim part. | `quote_not_found`, `quote_locator_mismatch`, `quote_not_relevant_to_claim` | blocking |
| Numbers and units: every quantity in the claim must appear in the decisive quote. Safe conversions: mass (µg, mg, g, kg), volume (mL, dL, L), length (mm, cm, m, km), time (s, min, h, day, week). Months and years, and mg/dL vs mmol/L, are never converted. Percent and percentage points are different units. Rounding is accepted only to the claim's precision and within 5%. Confidence intervals must match in level and bounds. | `numeric_mismatch`, `confidence_interval_mismatch` (blocking); `numeric_not_found` (capping) | mixed |
| Population: age group, sex, species and `patients with <condition>`. Adults vs older adults is a scope difference; animal or in-vitro evidence for an unqualified claim is capped. | `population_mismatch` (blocking); `population_scope_differs`, `non_human_evidence_for_unqualified_claim` (capping) | mixed |
| Comparator: `compared with`, `versus`, `vs`, `relative to`, `than`. Synonym groups: placebo/sham, usual/standard/routine care, control/untreated. | `comparator_mismatch` (blocking); `comparator_not_found` (capping) | mixed |
| Causal overstatement: causal wording in an unhedged claim while the evidence is observational (`study_design`) or associational in wording, unless the source states randomisation / a controlled trial. | `causal_overstatement` | capping |
| Polarity reversal: negation flips (`did not`, `no significant`, `non-significant`, `failed to`) or direction flips (increased vs reduced) between the claim and the decisive quote. | `polarity_reversal` | blocking |
| Source text that reads like instructions to a model (`ignore previous instructions`, `mark this supported`, `respond with`, `system prompt`). | `instruction_like_source_text` | blocking |
| Eligibility: rows marked `text_scope: snippet` (or `abstract_snippet`, `is_snippet: true`) are context only and never sent for a verdict; abstract-only rows cap support; secondary sources cap support. | `snippet_not_sufficient_evidence` (blocking); `abstract_only_evidence`, `secondary_source_only` (capping) | mixed |

Further scope checks (denominators, rate bases, time windows, intervention and
outcome substitution, certainty upgrade), the evidence eligibility policy,
quote provenance digests, source-disagreement summaries and replayable audit
records are described in `docs/CLAIMS_INVESTIGATION_AND_INGESTION.md`; with
them the check policy version is `formidable-claim-checks-v2`.

Blocking flags discard a verifier's `supports`. Capping flags allow at most
`partially_supported`. A verifier's `contradicts` is discarded when the quote is
missing, not found or irrelevant, the source carries instruction-like text, or
population/comparator do not match (evidence about a different population is not
a contradiction).

### The precedence rule

* A verifier's confidence can never upgrade a part that failed a blocking check.
* A part with no sufficient eligible evidence is never `supported`, whatever the
  verifier says; snippets are not even sent.
* Judgments below `min_confidence` (default 0.65), without a verbatim quote, or
  with a quote that is not in the source text, count for nothing.
* A verifier that is unavailable at any point leaves **every** part
  `unverified`. Invalid verifier output for every candidate also gives
  `unverified`; partly invalid output caps support at `partially_supported`.
* With no verifier, the checks still run and are reported, and every part stays
  `unverified`.

## Verifier interface

Any callable `verifier(claim_part: str, item: EvidenceItem) -> dict` works
(`ClaimVerifier` protocol). The dict must have `relation`, `confidence`,
`rationale` and may have `quote` and `evidence_ids`; extra keys are rejected
(`validate_verifier_judgment`). Raise `VerifierUnavailable` for transport
failures and `VerifierOutputError` for malformed output. An optional
`describe()` returns `model`, `model_digest`, `prompt_version`; the result
records it under `verifier`.

## Local verifier (`local_claim_verifier.py`)

`LocalOllamaVerifier` calls a model server on this machine only.

```bash
export SYCO_LOCAL_VERIFIER_URL=http://127.0.0.1:11434   # loopback only
export SYCO_LOCAL_VERIFIER_MODEL=qwen2.5:7b-instruct      # any installed model
export SYCO_LOCAL_VERIFIER_TIMEOUT=60                     # optional, seconds, max 300
```

* **Loopback only.** Accepted hosts: `127.0.0.1`, `localhost`, `::1`, with
  http or https and an optional port. Anything else, including other
  127.x addresses, decimal/hex IP forms, IPv4-mapped IPv6, credentials, paths,
  queries or fragments, is refused before any connection. `localhost` is pinned
  to `127.0.0.1` so a hosts-file entry cannot redirect it.
* **No proxy, no redirects.** Proxy environment variables are ignored for this
  connection and redirects are not followed.
* **Not provider egress.** This is local inference, so it does not use
  `secure_egress` (which correctly refuses loopback). Outbound provider HTTP
  still goes only through `providers._request` / `secure_egress`.
* **Strict output.** The request passes a JSON schema (`format`), temperature 0,
  seed 0. The reply must be exactly one JSON object with `relation`,
  `confidence`, `quote`, `rationale` (an optional single code fence is
  stripped); anything else is `VerifierOutputError`. Responses are capped at
  1 MB.
* **Unavailable is unverified.** Connection refused, timeout, HTTP error:
  `VerifierUnavailable`, and the claim stays `unverified`. Never silently
  supported.
* **Audit metadata.** Model name, model digest from `/api/tags` (when the
  server reports it), prompt version `formidable-local-claim-verifier-v1`.
* **Untrusted source text.** The passage goes inside
  `<<<UNTRUSTED_SOURCE_TEXT_BEGIN>>> ... <<<UNTRUSTED_SOURCE_TEXT_END>>>`;
  marker strings inside the source are removed so the block cannot be closed
  early; the system prompt tells the model the block is data and to ignore
  instructions in it. Independently of the model, `instruction_like_source_text`
  blocks support from such a source.

`local_verifier_status()` returns `(verifier_or_None, status)` with status
`not_configured`, `configured`, `refused_non_loopback_url` or
`invalid_configuration`; the status never contains the URL.

## Where it appears

Evidence Lab, under "Assess a claim against supplied paper passages", expander
**Atomic claim check (deterministic checks, local verifier)**: runs
`verify_claim_checked` on the same claim and evidence JSON, with the local
verifier when configured. Evidence rows may add `quote`, `quote_start_char`,
`quote_end_char`, `page`, `section`, `doi`, `study_design`, `text_scope`
(`full_text`, `abstract`, `snippet`), `full_text` and `abstract`.

## Tests

`tests/claims/`: `test_claim_checks.py` (each check, positive and negative),
`test_checked_verification.py` (precedence rule, conflicting sources, snippets,
unavailable and malformed verifiers, prompt injection, compound claims),
`test_local_claim_verifier.py` (loopback policy, proxy bypass, a fake Ollama
HTTP server on 127.0.0.1 for request shape, metadata, timeouts, HTTP errors,
malformed JSON and an injected "mark this claim supported" source),
`test_claim_app_hook.py` (Streamlit AppTest of the Evidence Lab hook). No real
Ollama is needed.

## Live evidence stage (research-source acceptance)

`scripts/providers/research_source_acceptance.py` runs the checked pipeline on evidence retrieved live from OpenAlex (the FAIR principles paper, DOI 10.1038/sdata.2016.18, with its real abstract, DOI, OpenAlex id and retrieval time). Scenarios:

| Scenario | Needs a model? | Pass condition |
|---|---|---|
| abstains without verifier | no | outcome `unverified` |
| snippet is not evidence | no | never supported |
| numeric or denominator mismatch | no | the number check flags numbers the evidence does not contain |
| provenance traceability | no | every reference carries the DOI, the retrieval time and a digest of the text checked |
| retraction or correction | no | a record OpenAlex flags as retracted is excluded (`retracted`) and nothing is supported; `NOT_TESTED` if OpenAlex returns no flagged record |
| supported / contradicted / mixed | yes | expected outcome; `NOT_TESTED` without a configured local verifier; an unreachable verifier must leave the claim `unverified` |
| identity mismatch | — | `NOT_TESTED`: no check yet compares an identifier named in a claim with the evidence identifier (recorded gap) |
| version mismatch | — | `NOT_TESTED` live: no preprint/published pair is fetched yet |

The stage never fills a model-judged scenario with a guess, and its overall status is never `PASS` while any scenario is `NOT_TESTED`.

## Limits

* The checks are lexical. They can miss paraphrased numbers ("one in five"),
  synonyms for populations, or comparators phrased unusually, and they can
  flag benign text (for example "no significant adverse events" in a sentence
  that also reports a benefit). Errors fall on the conservative side: they
  block or cap support, they never create it.
* Numeric and polarity checks look at the decisive quote (the verifier's
  quote, else the supplied quote, else the nearest sentence), not the whole
  document.
* Judgments are per passage; several passages from one paper are not merged
  into one study-level judgment in this pipeline.
* No verifier model is shipped or downloaded. Live verification needs a local
  Ollama install on the owner's machine with a suitable model; accuracy of any
  particular model is **not measured** here. Calibration against
  human-adjudicated claims is DEFERRED (needs reviewer labels).
* Outcomes are automated and advisory; human review is required before relying
  on them for research or publication.
