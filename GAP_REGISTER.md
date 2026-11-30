# Gap Register — Phase 1.4.2

This register distinguishes implemented local features from optional capability activation and external/hosted architecture. A test pass is not scientific validation.

| ID | Gap / requirement | Classification | Status | Closure condition |
|---|---|---|---|---|
| G-01 | Project/chat path traversal | Local security | Closed | Identifier validation and API/store regression tests |
| G-02 | Cross-process local workspace lost updates | Local reliability | Closed | FileLock and multiprocessing regression |
| G-03 | Multi-document extraction not persisted by default | Local product feature | Closed in 1.4.2 | Original PDFs, extracted page text, evidence chunks and report saved to project when selected |
| G-04 | Page/table/image provenance in collection workflow | Local product feature | Improved in 1.4.2 | Page text, extraction method, detected tables and embedded-image inventory retained; visual interpretation still requires review |
| G-05 | Evidence synthesis scientific correctness | Scientific validation | Open | Independent expert-labelled benchmark, calibrated model and human adjudication |
| G-06 | Semantic retrieval and reranking | Optional model capability | Partially available by design | Install/configure supported local models and benchmark; lexical fallback remains available |
| G-07 | Scanned PDF OCR accuracy | External/tool-dependent validation | Open | Test diverse scanned PDFs with installed Tesseract and expert ground truth |
| G-08 | DNS rebinding / connection pinning for generic URL audit | Security engineering | Open / restricted | Implement connection-pinned egress or enforced proxy/firewall; do not expose arbitrary public URL fetches until closed |
| G-09 | Publisher-specific correction/retraction coverage | External data coverage | Open | Integrate permitted publisher/registry feeds and measure coverage; current Crossref/OpenAlex/PubMed signals are not exhaustive |
| G-10 | Hosted multi-tenant service | Separate product architecture | Not implemented | Identity provider, tenant-scoped authorization, transactional database, migrations, secrets management, deployment controls, load/security tests |
| G-11 | Live scholarly provider reliability | External validation | Open | Network-enabled provider contract and rate-limit tests |
| G-12 | Interactive UI/browser workflows | External validation | Open | Install supported dependencies and execute Playwright E2E on supported browser engines |
| G-13 | Native macOS/Windows execution | External validation | Open | Execute launch/install/backup/restore on native OS environments |
| G-14 | PRI/IASR/retrieval scientific quality | Scientific validation | Open | Blind multi-domain expert labels, adjudication and retrieval/interpretation metrics |
| G-15 | Live model prompt-injection and output quality | External/security validation | Open | Test configured model endpoints with adversarial documents and human scoring |
| G-16 | Autonomous workspace copy and subprocess credential exposure | Local security | Closed in source handoff | Secret/config/generated-file exclusion, allowlisted child environment, shell-free argv execution and regression tests; no OS sandbox is provided |
| G-17 | Untrusted configured agent execution | Security/operations | Open / restricted | Agent process still has the host user's filesystem permissions; use a dedicated OS/container sandbox before running untrusted agents |
| G-18 | Native macOS launcher mode and package setup | Local packaging | Addressed; native run unverified | Both `.command` files are executable and use editable package installation; verify on a supported macOS host |

## Release boundary

Phase 1.4.2 closes the local persistence gap in the multi-document evidence workflow. The application remains a controlled local evaluation build. The open items above are not marked complete, and no claim of zero remaining gaps, production certification, exhaustive publication surveillance, complete semantic recall or scientific correctness is made.


## Cloud-agent branch follow-up

- **G-08 remains Open / restricted.** The browser audit now applies its allowlist/request guard at Playwright context scope, including top-level navigation pages. Regression tests cover URL policy decisions. This is a partial mitigation only: HTTP and browser connections are still not pinned to the DNS address that was validated. Closure still requires connection-pinned egress or an enforced proxy/firewall plus network-level tests.
