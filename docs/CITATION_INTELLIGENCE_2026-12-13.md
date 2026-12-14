# Citation Intelligence Depth (P1), 2026-12-13

Status: implemented and validated on **synthetic engineering fixtures only**. Nothing here measures
real-world recall or precision against provider data. The P1 items come from
`docs/COMPETITIVE_FEATURE_GAP_AUDIT_2026-11-25.md`. The "Important implementation boundaries" in that
audit still apply: coverage goes with every graph, the graph stays an induced graph, co-citation is not
agreement, and there is no Scite-equivalence claim.

## 1. Research basis

| Topic | Practice adopted | Source |
|---|---|---|
| Cursor pagination | OpenAlex: start with `cursor=*` and follow `meta.next_cursor` until it is null. 100 per page is the supported maximum. Following past the first page needs an API key. | OpenAlex paging docs: https://help.openalex.org/api/paging/ and https://developers.openalex.org/guides/page-through-results |
| Offset pagination | Semantic Scholar `/paper/{id}/references` and `/citations` take `offset`/`limit` and return `next`. The existing `providers._request` already spaces requests at least 1 s apart (one request per second). | Semantic Scholar Graph API docs, https://api.semanticscholar.org/api-docs/graph. **Not re-verified in this session:** the page fetch was blocked, so the `offset`/`limit`/`next` shape is taken from the documented field names and checked only against mocked payloads. Existing pacing is in `providers.py`. |
| Crossref reference DOIs | Reference DOIs carry `doi-asserted-by` (`publisher` or `crossref`). We keep it as per-edge provenance. Crossref matching reruns over time, so a reference with no match today may get one later. | Crossref REST API docs: https://github.com/crossref/rest-api-doc and https://crossref.org/documentation/retrieve-metadata/retrieving-identifiers-for-deposited-references/ |
| DOI error classes | Invalid DOIs in Crossref references usually have prefix errors (resolver URLs) or suffix errors (trailing punctuation, extra paths). We strip the prefix errors and trailing punctuation only. We leave suffix paths such as `/full` alone because they can be valid DOI characters. | Identifying and correcting invalid citations due to DOI errors in Crossref data: https://arxiv.org/pdf/2111.11263 |
| Author name disambiguation | The two failure modes are homonymy (different people, same name) and synonymy (same person, different name strings). Co-author and affiliation relations are the main signals. ORCID is authoritative where present, but coverage is limited. | Graph-based methods for Author Name Disambiguation: a survey (PeerJ CS 1536): https://peerj.com/articles/cs-1536 |
| ORCID validity | ISO 7064 MOD 11-2 check digit. | ORCID identifier structure (ISO 7064 11,2), implemented in `authors.normalize_orcid`. |
| Co-occurrence normalization | Raw co-citation and coupling counts depend on how large each item is. We add Salton's cosine (count / sqrt(n_a·n_b)) as a normalized companion. | van Eck & Waltman (2009), "How to normalize co-occurrence data?", JASIST 60(8):1635-1651: https://econpapers.repec.org/RePEc:bla:jamist:v:60:y:2009:i:8:p:1635-1651 |
| Scite | Citation statements are a proprietary, partner-sourced index. We provide an interface only. | https://scite.ai/api (as cited in the gap audit) |

## 2. Design (extends the existing modules, no parallel graph)

All new code is in `src/sycophancy_search/citation_intelligence/`. It reuses
`citation_graph.build_citation_graph` for the analytics and `providers._get` for network access, which
brings the host allowlist, Semantic Scholar pacing, Retry-After handling, the size cap and the cache.

* **`identity.py`**: conservative identity resolution for works.
  * The hierarchy is `doi_exact` (0.98) > `provider_id_exact` (OpenAlex/S2/PMID/arXiv, 0.95) >
    `title_year_first_author` (0.70).
  * Metadata matching needs a non-generic title of at least 3 tokens, an exact year and the same
    first-author family name.
  * If identifiers disagree anywhere in a candidate cluster (for example A~B by DOI, B~C by OpenAlex,
    A≠C by DOI), the whole group **fails closed**: every record stays separate and is flagged
    `identifier_conflict_kept_separate`.
  * Same-title records that were not merged are reported as `possible_duplicate_unmerged`.
  * Clustering uses union-find over identifier keys, so the result is independent of input order.
* **`reconciliation.py`**: `reconcile_citation_edges` resolves every reference entry against the
  identity clusters. Each entry lands in exactly one bucket: edge, self-citation, ambiguous, external or
  unparseable. If the buckets don't add up to the number of entries observed, the function raises
  instead of emitting a graph.
  * Each edge carries its provenance: provider, a hash of the raw reference, the match basis,
    `doi-asserted-by` and the origin.
  * Edge confidence is `min(best target-match score, identity confidence of the citing cluster)`.
  * `corroboration` is `k/n`: providers asserting the edge over providers that reported references for
    the citing work. Providers are **not** treated as independent votes because they share upstream
    sources.
  * `build_reconciled_citation_graph` passes the reconciled nodes and edges to the existing
    `build_citation_graph` through an explicit `graph_node_id`. That stops the graph's DOI/OpenAlex
    alias logic from re-merging works that were deliberately kept separate. It then attaches per-edge
    provenance and the `coverage.reconciliation` denominators.
* **`expansion.py`**: `expand_citation_frontier` runs a breadth-first expansion.
  * Hard bounds: `max_depth`, `max_nodes`, `max_requests`, `max_pages_per_work`, plus a circuit breaker
    (`max_consecutive_errors`).
  * Stops on cursor repeat or cycle. Malformed pages and fetch errors are marked incomplete, and error
    messages are not copied into the output.
  * An alias index over all identifiers stops the same work from being expanded twice. Each provider is
    given an identifier it accepts (`PROVIDER_FETCH_IDS`).
  * Every event goes to a full audit trail.
  * Fetchers: `openalex_fetch_page` (cursor, `cited_by:`/`cites:`), `semantic_scholar_fetch_page`
    (offset) and `crossref_fetch_page` (inline `reference`, backward only). All of them go through
    `providers._get`; no rate limiting is duplicated.
  * `expansion_observations` feeds the expansion results into reconciliation.
* **`authors.py`**: `disambiguate_authors` and then `build_coauthor_network`. The network is only ever
  built from disambiguated entities, over works that have already been identity-resolved.
  * **A valid ORCID decides identity.** Different ORCIDs never merge.
  * **Without ORCID, two mentions link only when all of these hold:**
    * the family name and full first given name match;
    * the middle initials are compatible;
    * they share ≥2 co-author names, or ≥1 co-author name plus a shared affiliation;
    * their affiliations don't contradict each other.
  * **Some links are never made:**
    * initials-only names;
    * a mention that has evidence for two ORCIDs;
    * a linked component that would hold two ORCIDs. Its non-ORCID mentions are split back out and
      flagged `ambiguous_not_merged`.
  * **Duplicate mentions are collapsed carefully.** Mentions of the same work from several providers are
    collapsed, unless one provider record lists the same name twice.
* **`scite.py`**: `SciteAdapter` refuses (`SciteUnavailable`) unless it has an API key, an explicit
  `permitted_use_confirmed=True` and an operator-supplied licensed `transport`. `api.scite.ai` is not on
  the egress allowlist. `parse_scite_statements` accepts only statements that have a snippet, a source
  DOI and the matching target DOI. It counts every rejection by reason and never generates statements.
* **`citation_graph.py`**: small additive changes.
  * `_norm_doi` handles `doi:`, `doi.org/` without a scheme, `www.doi.org` and `%2F`.
  * `paper_key` honours `graph_node_id`.
  * A `coverage` block now has explicit numerators and denominators.
  * Co-citation and coupling rows gain `salton_cosine`.
  * `schema_version` stays `1.1` because these fields are additive.

**Coverage goes with every output.** The base graph, reconciled graph, expansion and co-author network
each return a `coverage` dict with denominators:
* reference-list coverage and in-corpus resolution, each as numerator/denominator;
* counts of ambiguous, external and unparseable references;
* edges reported by one provider vs several, and metadata-only edges;
* edges that a reporting provider did not list;
* unexpanded or incomplete works and truncated results;
* ORCID coverage and ambiguous author mentions.

## 3. Synthetic validation (`tests/test_citation_intelligence_depth.py`)

All fixtures are labelled `synthetic engineering data`. DOIs use test prefixes (10.5555), and names and
titles are invented. Live APIs are never called; the fetchers are tested against a monkeypatched
`providers._get`.

| Test type | Cases | Examples |
|---|---:|---|
| Unit | 46 | DOI normalization (20), ORCID checksum (8), title normalization (4), pairwise identity verdicts, checked in both directions (14) |
| Edge / boundary | 27 | empty or partial provider data (6), node/request/page/depth bounds, invalid seeds, min-confidence, ASCII-only DOI digits, explicit empty reference lists, input non-mutation, 2,000-record / 9,000-mention scale |
| Adversarial | 42 | homonyms (ORCID and non-ORCID), DOI casing/prefix/percent variants, transitive identifier conflicts, erratum vs original, retraction notice vs original, retracted records, duplicate records, cycles, self-citations, repeating and A→B→A cursors, homonym co-author pairs, same name twice on one paper |
| Property / invariant | 41 | identity and reconciliation order-independence (20 random corpora × shuffles), idempotence under duplication (6), accounting always balanced and no node with two DOIs (6), frontier ≤ node and request bounds on random graphs (8), fixed point (1) |
| Determinism | 6 | repeated expansion with permuted seeds, reconciled-graph JSON equality, co-author network under permutations |
| Integration | 15 | expansion → observations → reconciled graph → standard analytics; OpenAlex, S2 and Crossref fetchers via patched `providers._get`; coverage present on every output; Salton cosine |
| Failure mode | 27 | fetch error (message redacted), circuit breaker, malformed page not treated as empty, unidentifiable results counted, invalid bounds rejected, fetchers reject bad IDs with no network call, Scite refusal (5 configurations), Scite transport failure, malformed Scite payload |
| **Total** | **204** | |

Full suite under CI-equivalent conditions (non-root, umask 022): **1227 passed, 31 skipped**.

## 4. Gaps found → root cause → fix → regression test

The first run of the suite and some targeted probing found the following.

| # | Symptom | Root cause | Fix | Regression test(s) |
|---|---|---|---|---|
| G1 | The base graph did not link references written `DOI:10.x/…`, `doi.org/10.x/…`, `https://doi.org/10.x%2F…` or `doi: 10.x/…` (4 failing cases). | `citation_graph._norm_doi` stripped only four scheme-qualified resolver prefixes and never decoded percent-encoding. Those are exactly the "prefix error" class in Crossref data. | Extended the prefix list, stripped whitespace after the prefix, and decoded the string when it contains `%2F`. | `test_regression_base_graph_resolves_doi_prefix_variants[*]` |
| G2 | A seed known by OpenAlex ID that came back later with a DOI as well became a second node and was expanded again, which wasted budget and duplicated edges. | Expansion keys came from the strongest identifier on *that* record (DOI before OpenAlex), and there was no alias index. Keys therefore drifted as identifiers were added. | An alias index over every identifier seen. Later identifiers are registered on the existing node. | `test_regression_expansion_merges_identifier_variants_of_same_work` |
| G3 | A node known only by DOI was sent to the OpenAlex fetcher, which needs a W-ID. That raised an error, counted as a fetch error, and could trip the circuit breaker. | The default `fetch_id` just took the value after the namespace of the internal key, ignoring what the provider accepts. | `PROVIDER_FETCH_IDS` per provider (S2 falls back to `DOI:`/`PMID:`/`ARXIV:` prefixes). Nodes with no ID the provider accepts are marked `incomplete_no_fetchable_identifier` without a request. | `test_regression_expansion_uses_provider_specific_identifier`, `test_regression_semantic_scholar_falls_back_to_prefixed_doi` |
| G4 | Duplicate seeds were skipped silently. | A bare `continue` with no counter. | Added a `duplicate_seeds` counter (and their identifiers are merged into the existing node). | `test_regression_duplicate_seeds_counted` |
| G5 | Records with `authorships: []` were counted as having author lists, which inflated the author-coverage denominator. | `_author_items` treated an empty list as data that had been supplied. | An empty list now counts as no author data. | `test_authors_records_without_author_lists_counted` |
| G6 | `10.５５５５/abc` (full-width registrant digits) was accepted as a DOI. A full-width ORCID passed the checksum but stayed non-ASCII, so it never matched its ASCII form. | Python `\d` matches every Unicode decimal digit. | ASCII `[0-9]` in the DOI and ORCID patterns, plus NFKC folding for ORCIDs before validation. | `test_regression_doi_prefix_must_be_ascii_digits[*]`, `test_regression_fullwidth_orcid_normalized_to_ascii` |
| G7 | Two unrelated "Wei Wang"s, each with an unrelated "Ana Silva" co-author, were merged into one entity, and the two Ana Silvas were merged too. | Co-author evidence compares co-author **name keys**, which are themselves not disambiguated. One shared common name is weak, circular evidence. | Linking needs ≥2 shared co-authors, or 1 shared co-author plus a shared affiliation. | `test_regression_homonym_pair_sharing_only_a_homonym_coauthor_not_merged`, `test_regression_two_shared_coauthors_link_without_affiliation` |
| G8 | Comparing same-name author mentions was O(n²) (≈1.4 s for 1,500 mentions of one name, and it grows quadratically). | Every pair within a name group was compared. | Candidate pairs are drawn from a bucket index keyed on shared co-author names. | `test_boundary_large_inputs_complete_quickly` (9,000 mentions + 2,000 records, now ≈2 s) |

**Test expectation corrected (not a code gap).** The first "chain bridging two ORCIDs" fixture
expected a mention to stay unlinked. The rules legitimately link it, because its only candidate was one
ORCID holder. That test was renamed `test_authors_mention_evidenced_for_two_orcids_stays_separate`. A
real bridging fixture was added in its place (`test_authors_chain_bridging_two_orcids_fails_closed`),
where each mention has one ORCID candidate but the chain would join two. After G7, the author fixtures
that depended on the looser rule gained a shared affiliation so they still exercise their original
intent.

## 5. Remaining limitations

* **Synthetic tests do not establish real-world recall or precision.** They show the logic is
  conservative, bounded, deterministic and accounted for. Measuring reconciliation precision/recall and
  author-merge error rates needs a labelled real sample, for example DOI-resolved OpenAlex/S2/Crossref
  seeds with hand-checked edges.
* **The design favours precision, so recall is lower.**
  * Translated or subtitle-variant titles are reported as ambiguous rather than merged.
  * Online-first vs print years that differ by one are reported as ambiguous rather than merged.
  * One real person may show up as several author entities.
* **DOI suffix errors are not cleaned** (`/full`, `/abstract`, attached PMIDs), on purpose. Such
  references fall into "external".
* **Some identity signals are coarse or unused.**
  * The first-author signal is the family name only.
  * OpenAlex author IDs are recorded but not used for merging, because they are algorithmic themselves.
* **Co-author evidence is still name-based.** A pair of homonyms who share two homonymous co-authors and
  an affiliation could still merge. Such coincidences are rare, but the risk is not zero.
* **Expansion keys are not identity-resolved across namespaces until reconciliation**, for example S2
  hex IDs vs OpenAlex W-IDs for the same work. Run `expansion_observations` → `reconcile_citation_edges`
  before any analysis.
* **Rate awareness comes from `providers._request`.** That gives Semantic Scholar 1 request/s and
  Retry-After/backoff on 429/5xx everywhere. Expansion adds request budgets and a circuit breaker. There
  is no OpenAlex-specific inter-request delay: OpenAlex is bounded only by `max_requests`.
  OpenAlex cursor paging past page 1 needs `OPENALEX_API_KEY` (per the OpenAlex docs).
* **The Scite adapter cannot run** until an operator supplies a licensed transport. Coverage relative to
  Scite's index is unmeasured.
* **The UI is not wired up yet.** `app.py` still calls `build_citation_graph` (see the recommended change
  below).
