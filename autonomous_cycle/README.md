# Autonomous Research-to-Release Cycle

This module turns a research prompt into a reproducible, auditable cycle:

1. Scope and acceptance criteria
2. Literature and standards research (OpenAlex + Crossref; optional providers)
3. Source verification and evidence ledger
4. Gap analysis and implementation proposal
5. Isolated build workspace / patch proposal
6. Test and benchmark execution
7. Regression gate and release-candidate packaging
8. Publish locally with manifest, logs, checksums and report

## Run

```bash
python autonomous_cycle/runner.py --prompt "Improve semantic evidence alignment and contradiction detection"
```

Run a supplied prompt file:

```bash
python autonomous_cycle/runner.py --prompt-file autonomous_cycle/example_prompt.txt
```

The cycle writes a timestamped folder under `autonomous_cycle/reports/`.

## Important operating model

- Research uses public scholarly APIs and respects provider rate limits.
- Research output is an evidence ledger, not an assertion that the literature is exhaustive.
- The default build stage produces an implementation specification and isolated patch workspace. It does not silently modify production source.
- To enable model-assisted coding, set `RESEARCH_AGENT_COMMAND` to a trusted local executable and arguments; it must accept a prompt on stdin and write changes only under the supplied workspace. The runner parses this value as argv and does not invoke a shell, so shell operators and expansions are not supported.
- The isolated workspace excludes `.env` and `.env.*`, local cloud/SSH credential directories, common credential/private-key files, caches, logs and build artifacts. Agent and test subprocesses receive an allowlisted environment without inherited API credentials, with `HOME` set to the isolated workspace.
- Do not place credentials in `RESEARCH_AGENT_COMMAND` arguments or the research prompt. Credentials needed by an agent must be provisioned through a separate trusted, least-privilege mechanism that is outside the runner's inherited environment.
- This is not an OS sandbox. A configured executable still runs as the current user and could access other host files allowed by OS permissions. Only configure trusted executables; use an OS/container sandbox for untrusted code.
- Tests execute against the isolated workspace. If no source patch is generated, the runner reports `build_not_executed` rather than pretending implementation happened.
- Publication means a local release candidate with checksums. Public deployment, package registry publishing, GitHub pushes and irreversible production changes remain disabled by default and require separately configured credentials and explicit policy.
- No cycle runs after this chat unless you launch it locally or schedule it on a machine that remains available.
