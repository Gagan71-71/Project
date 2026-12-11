# Independent Research Workspace — Validation 1.5

## Scope

This release reruns the existing test suite, expands real-source coverage, performs a 10,000-URL synthetic scale exercise, and records what could and could not be tested in the isolated build environment.

## Results

- Pytest regression suite: **271 passed** after adding independently parameterized real-literature case checks, source-inventory completeness, and an optional installed-Chromium DOM smoke test.
- Synthetic disagreement benchmark: **50/50** expected classifications, each represented as an individual case test. Eight expected-label categories are present.
- Real literature directional audit: **32/32** Table 2 rows from Klein et al. (2018), *Many Labs 2*, matched the declared CI-direction rule.
- Nature article licence/parser test: `NO_KNOWN_BLOCKER`; declared licence `CC-BY-4.0`; attribution condition retained; no false `ACCESS_TERMS_ALSO_APPLY` condition.
- Article evidence chunking: four page-labelled chunks created from selected publisher-derived text, pages 1159, 1161, 1163 and 1165; selected key claim present.
- Synthetic 10,000-link scale: 10,000 mocked HTTP rows processed; 250 representative domains selected; tier-1 mocked processing 0.2481 seconds; sample selection 0.0297 seconds.
- Chromium system binary 144: headless launch and DOM smoke test passed.
- Python compilation and ZIP integrity: passed.

## Defect found and corrected

The prior real literature fixture contained 30 of the 32 displayed rows in Table 2. It omitted the two subgroup rows for “Construing actions as choices” (WEIRD and less-WEIRD samples). The source page displays both rows at the end of Table 2. The fixture and tests now include both, resulting in 32/32 displayed rows. The paper reports 28 unique effects; four effects are split into subgroup rows in the table. The fixture does not represent 32 independent publications.

## Real-source evidence

1. Klein et al. (2018), publisher full text, DOI `10.1177/2515245918810225`, Table 2. The source page reports 28 effects and Table 2 displays subgroup rows for correspondence bias, preferences for formal versus intuitive reasoning, cardinal direction and socioeconomic status, and construing actions as choices. Positive effect sizes are explicitly described as effects consistent with the original study direction.
2. Ibrahim, Hafner & Rocher (2026), Nature, DOI `10.1038/s41586-026-10410-0`. Publisher article page reports CC BY 4.0 and contains the title, authors, abstract and findings. The licence parser was tested against the publisher's explicit licence statement.
3. Creative Commons Attribution 4.0 deed: attribution, licence link and indication of changes are required. The article's third-party credit lines remain a separate rights review.

## What the real-data result means — and does not mean

The 32 Many Labs 2 checks validate transcription and a deterministic directional classification based on published point estimates and 95% confidence intervals. They are **not 32 expert-adjudicated scientific contradictions**, not 32 independent papers, and not a gold-standard claim-verification dataset. The normal-approximation difference analysis uses an independence assumption and is a statistical screen, not a substitute for a heterogeneity-aware meta-analysis or expert contextual assessment.

The publisher page states the Many Labs 2 study included 28 effects, 125 samples, 15,305 participants and 36 countries/territories. This validation does not independently reconstruct all participant-level data or perform a new representation audit of the complete study dataset.

## Browser and live-network limitations

- Chromium 144 system binary: launch and local DOM smoke passed.
- Playwright WebKit and Firefox binaries: not installed.
- Microsoft Edge channel: not installed.
- Safari application/macOS ITP: not tested. Playwright WebKit is not Safari certification.
- Browser CORS checks against real external endpoints: not run.
- External HTTP requests from the build container: DNS/network access unavailable. Publisher pages were independently inspected through web retrieval, but that is not a local runtime link-check execution.
- The 10,000-link exercise uses mocked HTTP results; it measures local pipeline/sampling overhead, **not** real network throughput.
- Streamlit/browser UI interaction: not run; Streamlit is not installed in this build environment.
- Full Nature PDF bytes: not downloaded into the build environment. Selected publisher-derived, page-labelled text was used for chunking tests.

## Acceptance status

**Software regression:** passed.

**Synthetic scenario suite:** passed.

**Real publisher-table transcription and directional-rule checks:** passed, with the scope limitations above.

**Independent expert adjudication / calibrated scientific accuracy / full four-browser live compatibility / 10,000-link live throughput:** not established.

Do not describe this release as gold-standard scientifically validated or as outperforming competitors. Those claims require blinded expert labels, representative multi-topic datasets, live browser execution and comparable external benchmarks.
