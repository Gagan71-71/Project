# Known limitations

Each limitation says what it affects, why, and what would remove it.

| # | Limitation | Effect | Cause | What removes it |
|---|---|---|---|---|
| L1 | No live request leaves the app | Every facet shows a blocked status; articles also fail live | Squid on the Mac is not listening (run 49831803679, `curl_exit=7`) | Start Squid on the Mac (Gagan) |
| L2 | Facet hosts are not on the Squid allowlist | Even with Squid up, the seven new hosts would be refused | Allowlist predates the facets | Approve and apply `docs/FACET_PROVIDER_EGRESS.md` (PR #172) |
| L3 | Patents need a key | Patents facet shows `blocked_missing_credential` | PatentSearch API requires `X-Api-Key` | Gagan requests the free key and adds `PATENTSVIEW_API_KEY` as a GitHub secret |
| L4 | Patent coverage is US only | No EPO, WIPO or other jurisdictions | Only PatentsView was implemented | Add another registry after its terms and access are assessed |
| L5 | Patent legal status is not shown | The app lists grants and applications but never claims enforceability | Legal status cannot be inferred from bibliographic metadata | A registry that publishes legal status events |
| L6 | No patent drawing corpus | Visual search works only on a local index someone builds | No licensed bulk drawing source selected | Choose a source with clear reuse terms, then build the index |
| L7 | Visual similarity is not infringement or novelty analysis | Results are labelled candidates with a legal caveat | Image similarity is not a legal test | By design |
| L8 | Claim verification needs a verifier model | Without one, every claim part stays Unverified | No model call is wired (zero budget, Claude limit) | Wire a verifier once a model is available; outcomes stay conservative |
| L9 | Ranking is not calibrated | Relevance and credibility scores are heuristics | No human labels yet | 25-case benchmark with gold labels |
| L10 | PRI and IASR are paper-shaped | Dataset, journal, patent and primary-source reasoning is generic | Gap G7 | Facet-specific reasoning contracts |
| L11 | Dataset and patent reuse terms are not assessed per source | Licence shows `unknown` unless the source states one | By policy, unknown stays unknown | Per-source terms review |
| L12 | Dataset readers are not in the UI yet | Profiles only from code | Wiring not done | Add an upload panel |
| L13 | Browser E2E cannot run in this container | New browser test verified only in CI | Chromium download blocked here | None needed; CI runs it |
| L14 | Three autonomous-cycle tests fail as root | Local runs only | Tests refuse a root host identity on purpose | Run as non-root (CI already does) |
| L15 | Autonomous loop cannot run live until Dec 18 | No live Claude QA cycle | Weekly Claude limit | Wait for reset |
| L16 | PR #170 and PR #166 both edit `providers._request` | Second to merge needs a small rebase | Parallel work | Rebase whichever lands second; map `ProxyTunnelRefused` to a facet status after #170 |
| L17 | Older open PRs (#118, #145, #125, #110) | #118 is likely superseded by merged #157 | Not owned by this task | Gagan decides whether to close them |
