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
- The workspace copy excludes `.env` and other secrets, cloud/SSH credentials, caches, logs and build artifacts while preserving `.env.example`, tests, benchmark fixtures and research data.
- The current run's report directory is excluded from its own nested workspace copy; previous run reports are retained.
- To enable model-assisted coding, set `RESEARCH_AGENT_COMMAND` to an executable and argv understood inside a prebuilt image, plus `RESEARCH_AGENT_CONTAINER_IMAGE`; optionally select `docker` or `podman` with `RESEARCH_AGENT_CONTAINER_RUNTIME`. Shell operators are unsupported.
- Agent, test and benchmark commands run only in a container with networking disabled, a read-only root filesystem, dropped capabilities, no-new-privileges, resource limits and the isolated workspace as the only writable mount. The host environment is allowlisted and contains no inherited API credentials. The image must already contain the required tools; the runner does not pull/install it. The image reference must be immutable and use `image-name@sha256:<64 lowercase hex characters>`; mutable tags are rejected. Workspace paths containing commas or newline characters are rejected because the container mount syntax is comma-delimited.
- If Docker/Podman or the image is unavailable, agent generation and tests are marked blocked. There is no host-process fallback. No API credentials are mounted into the container, so network-dependent coding agents are intentionally unsupported.
- This boundary reduces access to host files and network. It is not a substitute for reviewing the container runtime, image provenance or the host's container-daemon security.
- If no source patch is generated, the runner reports `build_not_executed`; if isolation is unavailable it records a blocker rather than claiming implementation or tests ran.
- Publication means a local release candidate with checksums. Public deployment, package registry publishing, GitHub pushes and irreversible production changes remain disabled by default and require separately configured credentials and explicit policy.
- No cycle runs after this chat unless you launch it locally or schedule it on a machine that remains available.
