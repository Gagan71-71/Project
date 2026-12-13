# Reconciliation Record

**Status: BLOCKED — not eligible for reconciliation to `main`.**

- Current `main` SHA observed at release start: `d8734670b2b1a792c2d17f9baa0ef305c4bfe2c9`.
- Hotfix branch: `hotfix/ratification-2026-12-12`.
- Hotfix base: exact `main` SHA above.
- Branch protection: GitHub branch listing reported `protected: false`; the branch-protection endpoint returned 403 for the connected integration. Owner-side configuration and verification are required.
- Integrated: PR #11 consolidated foundation and PR #86 selected application baseline.
- Pending integration: PR #92 control plane is in candidate PR #98; PR #85 egress/real-corpus candidate remains blocked on Mac reachability/provider-key evidence.
- Candidate SHA/tree: not frozen.
- Full release validation: application/control-plane hosted gates passed, but live-provider/real-corpus, final egress and scientific acceptance remain outstanding.
- Human ratification: pending.
- Reconciliation PR to `main`: not opened.
- Merge to `main`: not authorized.
- Deployment: not authorized.

This record must be updated only with verifiable commit IDs, check-run URLs, reviewer decisions and the exact reconciliation PR. A green partial gate is not a release ratification.
