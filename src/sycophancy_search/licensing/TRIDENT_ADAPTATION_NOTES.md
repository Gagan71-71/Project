# Licence triage integration — provenance and limitations

This engine vendors/adapts the `licence.py` v0.2.3 and pinned SPDX 3.25.0 list from the user-provided `Trident-licence-checking.zip` (bundle dated 2026-11-23). The bundle describes the upstream Trident change as an open, unmerged pull request. This integration is therefore a research prototype adaptation, not a claim of upstream approval or production legal clearance.

## Behaviour in this engine

- Only explicit licence declarations or supplied licence text are evaluated.
- Open-access labels, a downloadable PDF, a DOI, and a reachable landing page are not treated as reuse permission.
- Missing licence evidence becomes `UNKNOWN_HOLD`.
- For `UNKNOWN_HOLD`, the paper summary includes author names, a supplied author email if present, and a contact route. If no email exists in metadata, it links to the publisher/repository landing page and instructs the researcher to contact the corresponding author for written permission. No email address is fabricated.
- Every paper summary carries a disclaimer: automated evidence-based risk screen, not legal advice or permission.
- `REVIEW` is not clearance. `NOT_PERMITTED` is scoped to the intended uses passed to the triage function.

## Important known limitation inherited from Trident v0.2.3

The supplied Trident bundle explicitly reports unresolved review finding N10 (high) and N11 (medium) in its round-4 validation. In particular, a licence file with a permissive licence plus additional restrictive wording can be misclassified, and a mention of another licence can trigger a false restriction. The supplied README says a further fix round was not run. The 104/104 upstream self-tests pass, but those tests do not close N10/N11. Accordingly this module is labelled advisory/experimental and MUST NOT be used as an automated legal approval gate. Human review is required for any full-text reuse, redistribution, commercial use, or ambiguous/conflicting licence.

The paper-level integration also has limited licence evidence in the available Engine/Consensus/Scopus exports: none of the three frozen CSVs includes a populated explicit licence field. Therefore every row is correctly held as `UNKNOWN_HOLD`; this is not evidence that the papers are unlicensed in fact. It means licence evidence was absent from these exports.
