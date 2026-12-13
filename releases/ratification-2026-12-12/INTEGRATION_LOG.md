# Ratification Candidate — Integration Log

- Hotfix branch: `hotfix/ratification-2026-12-12`
- Starting `main` SHA: `d8734670b2b1a792c2d17f9baa0ef305c4bfe2c9`
- Branch created from the exact `main` SHA above.
- Initial feature inventory recorded in `RELEASE_MANIFEST.json`.
- No feature branches have been merged into this hotfix branch yet.
- No validation has been claimed or run on this candidate.
- The selected application baseline is PR #86 at `cde7516d87973c1d62e4ff37453803484a3bc0c3`; it remains a draft PR and is not yet integrated here.
- PR #11 is non-draft but its integration branch is divergent from current `main`; it is not imported blindly.
- Draft/experimental feature branches are recorded as candidates, not silently promoted.

## Next operations

1. Review and promote the exact feature set for this ratification candidate.
2. Integrate in dependency order, recording merge commits and conflicts.
3. Freeze the resulting tree SHA.
4. Run the full release validation matrix on that exact SHA.
5. Open a reconciliation PR to `main` only after all mandatory gates pass and branch protections are verified.

## Integration 1 — PR #94

- Source branch: `integration/release-candidate-2026-12-01`
- Source SHA: `82ecf37928a16483e4e05782f439537033c7144d`
- Integration PR: [#94](https://github.com/Gagan71-71/Project/pull/94)
- Merge commit: `e1d22cda7110201fdd5d293e689795ef73957580`
- Result: merged into `hotfix/ratification-2026-12-12` after GitHub reported a clean merge and the source commit's Research Workspace CI, Security Platform CI and Browser E2E workflows passed.
- This imports the existing consolidated application foundation only. It does not ratify scientific claims or authorize reconciliation to `main`.

## Integration 2 — PR #97

- Source branch: `research/scientific-adjudication-dataset-kit-2026-12-12`
- Exact source SHA: `cde7516d87973c1d62e4ff37453803484a3bc0c3`
- Source relationship: 495 commits ahead of PR #11's consolidated release candidate, with no source-side divergence.
- Integration PR: [#97](https://github.com/Gagan71-71/Project/pull/97)
- Merge commit: `d764bae1a94ef18b065f766ba83565efec742d12` (first parent: hotfix; second parent: exact PR #86 source SHA).
- Tree resolution: selected PR #86 tree is canonical for common application and shared CI files. The hotfix-only failure responder, repair workflow, Mac diagnostic workflows, hosted ratification validation workflow, Claude repair instructions and four release artifacts are carried forward.
- Result: integration PR opened; full hosted validation is running. This is not yet merged into the hotfix branch.
- No scientific ratification, `main` reconciliation or deployment is implied.

## Integration 2 — PR #97 completed

- Source branch: `research/scientific-adjudication-dataset-kit-2026-12-12`
- Exact source SHA: `cde7516d87973c1d62e4ff37453803484a3bc0c3`
- Integration PR: [#97](https://github.com/Gagan71-71/Project/pull/97)
- Source integration commit: `d764bae1a94ef18b065f766ba83565efec742d12`
- Hotfix merge commit: `c40b17a4172d93a8602c218b1faadc8a9f8c770f`
- Final merge tree: `9f3910f64105aa7221cd779384201156561a5d99`
- Validation: [Actions run #49079540495](https://github.com/Gagan71-71/Project/actions/runs/49079540495) passed all six jobs. The tested PR head tree and final merge tree are identical.
- The selected application baseline is now integrated into the hotfix. Additional latest feature branches and the complete release gates remain outstanding.
- No scientific ratification, `main` reconciliation or deployment is implied.
