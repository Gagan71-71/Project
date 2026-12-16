# Facet-specific PRI contracts and IASR relationships

Module: `src/sycophancy_search/facet_reasoning.py`. Tests: `tests/reasoning/`.
This doc covers gap G7 in `docs/MULTI_FACET_ACCEPTANCE_GAP_CLOSURE.md`: PRI and IASR were written for papers.

## What PRI and IASR are in this repository

The repository never spells out either acronym. They are defined by what they do:

- **PRI**: corpus-grounded research directions (`model_orchestration.model_assisted_pri`). Each direction must cite supplied record IDs and verbatim evidence-unit quotes.
- **IASR**: interpretation alignment (`model_orchestration.model_assisted_iasr`, `intent_alignment.py`). Each record is scored against each interpretation of the question, with an evidence status built only from verified quotes.

Before this change, `model_assisted_pri_items` and `model_assisted_iasr_items` turned every facet record into a paper-shaped dictionary. So a journal, patent or registry entry could carry a "supported" stance as if it were a paper.

This layer adds two things:

- a **PRI contract** for each record, which says what that record may ground;
- typed **IASR atomic relationships** between records, and between a record and a claim.

Both are deterministic and rule-based. No model is called, and no summary takes the place of evidence.

## PRI contract (`build_pri_contract`)

Each `FacetPRIContract` holds:

- **identity**: identifiers exactly as the record carries them, plus separate normalized `match_keys` used only for exact matching;
- **authority category**;
- **evidence eligibility**: the claim scopes the record may and may not evidence;
- **provenance chain**: retrieval, verification, mirror and licence-statement steps;
- **completeness**: `complete`, `partial` or `identity_missing`, with the missing fields;
- **access and licence state**;
- **quality limitations**.

Every decision comes with explicit `Reason(code, detail)` entries.

| Facet | Authority category | May evidence | Never evidences | Typical limitations |
|---|---|---|---|---|
| article | `scholarly_publication` or `preprint` | record existence, bibliographic facts, scientific findings (verbatim passages only) | findings when the record is retracted or has a title only | preprint not peer reviewed; peer-review status not verified |
| dataset | `data_repository_record` | record existence, bibliographic facts, **its own contents** | scientific findings (these need the analysis that used the data) | contents known from declared metadata only (not ingested); version not stated |
| journal | `venue_registry_record` | record existence, venue metadata | **any scientific claim**; article or venue quality (indexing is not a quality verdict) | DOAJ status unknown is not a verdict; checksum-invalid ISSNs rejected |
| patent | `patent_office_record` | what was claimed or filed (who, when); legal status only with a named register source | **that the invention works**; scientific findings | application not granted; legal status unknown; claims not retrieved |
| primary source | its source class | depends on the class (below) | depends on the class | mirror, not the issuing body; identity not verified at the issuer |

What each primary-source class may evidence:

- `regulatory_record`: regulatory action and official statements
- `official_government_publication`: official statements and regulatory action
- `official_institutional_publication`: official statements
- `company_disclosure`: official statements
- `clinical_trial_registry_record`: trial registration; sponsor-reported results only when `has_results` is true
- `court_record`: court record content
- `patent_office_record`: what was claimed or filed
- `official_dataset`: dataset contents
- `original_research`: scientific findings
- `secondary_reporting`, `commentary_or_opinion` and `unknown_source_class`: record existence only

Restricted access (paywalled, login-restricted or embargoed) adds `restricted_access_metadata_only`: text must not be reconstructed from it. A missing licence statement adds `licence_unknown`. No licence is ever inferred.

## IASR atomic relationships

`AtomicRelationship` holds:

- `relation`;
- source and target records, or a target claim;
- `basis`: `identifier_match`, `source_declared` or `evidence_statement`;
- `direction`: `directed` or `symmetric`;
- verbatim `evidence` references (record, field, value);
- a `temporal` check;
- `population`, `intervention`, `comparator` and `outcome` when known;
- a `confidence` descriptor: `exact_identifier_match`, `source_declared_relation`, `verbatim_quote_verified` or `abstained`;
- an optional `causal` assessment;
- `abstained`, `missing_evidence` and `reasons`.

| Relation | Direction | Built from | Temporal check |
|---|---|---|---|
| `describes_same_work` | symmetric | the same normalized DOI, PMID, NCT, OpenAlex ID, exact patent publication number (kind code included), document ID or Zenodo ID; the same ISSN only between journal records; DataCite `IsIdenticalTo` | none |
| `cites` | citing → cited | Crossref `reference[].DOI`, OpenAlex `referenced_works`, `citation_edges`, DataCite `Cites`/`References`/`IsCitedBy`/`IsReferencedBy`, DOIs in patent non-patent citations, patent citation numbers | a record cannot cite a later one (flagged as `violation`) |
| `uses_dataset` | article, patent or primary source → dataset | `extension.dataset_identifiers` / native `datasets_used` | none |
| `published_in` | article or dataset → journal | checksum-valid ISSN in the record (`ISSN`, `issn`, `extension.venue_issn`), DataCite `IsPublishedIn`. **Never by venue name.** | none |
| `registers_trial` | trial registry record → article or dataset | NCT IDs in the article's metadata (Crossref `clinical-trial-number`, `clinical_trial_numbers`, `trial_registration_ids`, `extension.trial_registry_ids`) | none (trials may be registered retrospectively) |
| `claims_priority_to` | patent → priority patent | `extension.priority_claims` application or publication numbers | the priority document must be filed no later (flagged) |
| `regulates` | primary source → any record | a source-declared `entity_edges` entry | none |
| `supplements`, `is_version_of`, `derived_from`, `part_of` | as DataCite states | DataCite/Zenodo `related_identifiers` | `is_version_of`: a new version cannot predate the one it revises |
| `supports`, `contradicts` | record → claim | **only** `assess_claim_relationship` with a verbatim `EvidenceStatement` | a source cannot evidence events after its own date (abstains) |

### What the builder refuses or abstains on

- **No matching record.** A declared identifier with no record in the corpus becomes an `unresolved` abstention that names the missing identifier.
- **Unmapped relation types.** DataCite types with no mapping (for example `IsDocumentedBy`) are listed under `refused` with their verbatim values.
- **Wrong facet pair.** A relation that breaks its facet constraint (for example `regulates` declared by an article) is refused.
- **Declared stances.** A declared `supports` or `contradicts` edge is refused, because a stance needs a verified statement.
- **Dates that conflict.** A stated link whose dates conflict is kept, but flagged with `temporal_conflict`.

### Claim stance (`assess_claim_relationship`)

The steps run in this order. The assessment abstains at the first step that fails, and names the missing evidence:

1. The record's PRI contract must make the claim's scope eligible. For example, a journal, patent or dataset never evidences a `scientific_finding`.
2. A statement must exist, belong to this record, and appear verbatim in its abstract, full text, evidence passages or patent claims. Titles never count.
3. Temporal check: the source date against the claim's `event_date`.
4. Population, intervention, comparator and outcome: if the claim and the statement both give a value and they differ, it abstains.
5. Causal claims only (`cause` and `effect` set): the statement must name both terms explicitly. Both must appear in the quote, the quote's language must be causal under `causal_propositions.classify_relationship_text` (not associational, null or hedged), the stated order must match the quote (passive "caused by" and "due to" are handled), and the direction must match the claim.

A causal assessment always lists alternative explanations: unmeasured confounding, reverse causation, selection or attrition bias, measurement error and chance. The direction is recorded as the source's own statement, not as established causality.

### No-keyword-causality guard

- `build_cross_facet_relationships` never reads titles, keywords, names or embeddings.
- `AtomicRelationship` raises when its basis is a similarity basis (`title_similarity`, `keyword_overlap`, `embedding_similarity`, `shared_author`, and so on).
- `AtomicRelationship` raises when causal direction rests on anything other than an evidence statement.
- Tests check that three records with identical titles and keywords produce no links.

## Integration with `model_orchestration`

`model_assisted_pri_items` and `model_assisted_iasr_items` call the model exactly as before: same prompt, same payload, same quote validation. Facet grounding is then added after the call, but only when every item is a facet-typed `UnifiedResearchItem`. Plain paper dictionaries get the unchanged paper-shaped output.

**IASR rows** gain `facet_grounding`. If a record that cannot evidence scientific findings (journal, patent, dataset, registry entry and so on) gets a `supported`, `partially_supported` or `contradicted` status from the model:

- the status is set to `insufficient_evidence`;
- the model's status is kept in `scope_limited_model_status`;
- `facet_downgrade_reason` names the scopes the record can evidence.

`facet_scope_downgrades` counts these changes.

**PRI directions** gain `supporting_records`, the grounding of each record a direction cites. A `grounding_note` is added when every supporting record is scope-limited: the direction is then a landscape observation, not a finding-based direction.

**Both** gain `facet_reasoning`, which holds every contract, relationship, unresolved reference and refusal, and `output_shape: "facet_specific"`.

To use the layer directly, without a model: `facet_reasoning_report(items, claims, statements)`.

## Deterministic and model-assisted parts

| Part | Kind |
|---|---|
| PRI contracts, eligibility, completeness, access and licence state | deterministic rules |
| Cross-facet relationships | deterministic, exact identifiers or source-declared relations only |
| Claim stance, temporal and context checks, causal-direction guard | deterministic; needs a supplied verbatim statement |
| Where statements come from | from a person, or from model extraction such as `extract_scientific_evidence`, whose quotes are already validated. The layer validates the quote again and never trusts the stance alone. |
| PRI directions and IASR alignment scores | model-assisted (unchanged); post-checked by the facet layer |

## Limits

- **Prompt wording.** The model prompt still describes "scholarly records". Facet grounding is enforced after the call, not in the prompt.
- **Lexical checks.** Quote matching and the causal-language check are lexical. Complex negation, scope and double negation still need human or gatekeeper review. A passive sentence the guard does not recognize leads to abstention, not a guess.
- **Absent links prove nothing.** Relationships exist only for identifiers that the providers actually return. OpenAlex `referenced_works` and `openalex_id` are returned today, so citations between OpenAlex-retrieved articles resolve. But the adapters do not request Crossref `reference`, `clinical-trial-number` or patent priority claims, and PatentsView is paused upstream. Many real links will therefore show as absent or unresolved. An absent link is not evidence that no relationship exists.
- **Date precision.** Dates are compared at their common precision. When both fall in the same year or month, the order is `indeterminate`, not a violation.
- **Not a scientific verdict.** Eligibility rules describe what a kind of record *can* evidence. They do not grade study quality or validity.
- **Not yet validated.** The rules have not been validated against a human-labelled cross-facet set. The G7 acceptance items (adversarial prompt-injection fixtures, human review) remain DEFERRED.
