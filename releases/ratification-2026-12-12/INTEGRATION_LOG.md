# Ratification Candidate — Integration Log

- Repository: [Gagan71-71/Project](https://github.com/Gagan71-71/Project)
- Hotfix branch: `hotfix/ratification-2026-12-12`
- Starting `main` SHA: `d8734670b2b1a792c2d17f9baa0ef305c4bfe2c9`
- Branch created from that exact `main` SHA.
- This is a provisional integration candidate; no final release freeze or ratification has occurred.

## Integration 1 — PR #94

- Source: `integration/release-candidate-2026-12-01`
- Exact source SHA: `82ecf37928a16483e4e05782f439537033c7144d`
- [Integration PR #94](https://github.com/Gagan71-71/Project/pull/94)
- Hotfix merge commit: `e1d22cda7110201fdd5d293e689795ef73957580`
- Result: merged as the consolidated application foundation.

## Integration 2 — PR #97

- Source: `research/scientific-adjudication-dataset-kit-2026-12-12`
- Exact source SHA: `cde7516d87973c1d62e4ff37453803484a3bc0c3`
- [Integration PR #97](https://github.com/Gagan71-71/Project/pull/97)
- Source integration commit: `d764bae1a94ef18b065f766ba83565efec742d12`
- Hotfix merge commit: `c40b17a4172d93a8602c218b1faadc8a9f8c770f`
- Conflict policy: selected application tree is canonical for common application/shared CI files; hotfix-only default-branch failure responder/repair workflows, Mac diagnostic workflows, hosted ratification validation workflow and release artifacts were preserved.
- Final merge tree: `9f3910f64105aa7221cd779384201156561a5d99`
- [Validation run #49079540495](https://github.com/Gagan71-71/Project/actions/runs/49079540495) passed all six hosted jobs.

## Integration 3 — PR #98

- Source: `engineering/autonomy-control-plane-m0-m1-2026-12-12`
- Exact source SHA: `1729f4d209b25146457a807b10383620939335a4`
- [Integration PR #98](https://github.com/Gagan71-71/Project/pull/98)
- Source integration candidate: `f6bb882597bec7fbef5f36e61e9c2c95e226d530`
- Hotfix merge commit: `6e27459287a7b8045198ee3d5f7ad63669e55c7a`
- Final merge tree: `a95607546d08c605667aed244d8f8fda63545511`
- Includes normalized workflow event contract, strict schema, fork/workflow allowlist, immutable idempotent GitHub contents ledger, trusted `workflow_run` ledger consumer, unit tests, Mac inventory script and setup guide.
- [Validation run #49080000845](https://github.com/Gagan71-71/Project/actions/runs/49080000845) passed all six hosted jobs: Python 3.11/3.12/3.13, Chromium E2E, dependency security and benchmark fixture security.
- The validation run tested source tree `a2be5a868cce2bc2da16b0c643ed82d8c64c77f2`; the final merge tree adds release/state documentation only, not source code.
- The event consumer is not active until reconciled to the default branch. Ollama gateway and repair controller remain unimplemented.

## External egress evidence

- [Tailscale/Squid smoke run #49043870272](https://github.com/Gagan71-71/Project/actions/runs/49043870272): 31 PASS, 3 NOT_TESTED. OIDC preflight passed; Mac peer reachable via DERP; Tailscale runner identity and proxy port 3128 worked; allow/deny destination tests passed.
- [Real-corpus run #49043870172](https://github.com/Gagan71-71/Project/actions/runs/49043870172): OIDC preflight passed, but later the Mac at `100.115.174.34` did not answer the Tailscale ping. The run also emitted an error annotation that `SEMANTIC_SCHOLAR_API_KEY` is required.
- Public open-proxy exposure was not tested from an external network vantage.

## Remaining integration and ratification work

1. Integrate the latest PR #85 egress/real-corpus candidate after host reachability and provider-key blockers are addressed; retain exact source SHA and rerun the full gate.
2. Review test-only/legacy branches for any unique value not already present in the selected application tree; do not re-import superseded code.
3. Complete the Ollama gateway, triage-only controller and safe repair controller.
4. Run the full release matrix, live-provider/real-corpus tests, egress negative tests and independent scientific adjudication on the frozen candidate.
5. Verify/configure branch protections and open a human-reviewed reconciliation PR to `main` only after every mandatory gate passes.

No scientific ratification, reconciliation to `main` or deployment is implied by the integrations above.
