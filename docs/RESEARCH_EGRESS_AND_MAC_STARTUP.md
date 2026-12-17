# Research-source egress and Mac startup

**Status:** implemented on `feature/research-source-expansion`; Mac acceptance is the owner's to run.

## What changed

| Piece | File | What it does |
|---|---|---|
| Source registry | `src/sycophancy_search/research_source_registry.v1.json` | Every research source (41): category, access class, auth, credential names, rate-limit policy, egress hosts, operations, provenance fields, licensing, adapter, acceptance status. |
| Inventory | `docs/RESEARCH_SOURCE_INVENTORY.md` | Generated from the registry (`python -m sycophancy_search.source_registry inventory`). |
| Egress manifest | `config/egress/research_providers_domains.txt` | The exact hosts Squid must allow. Generated from the registry (`python -m sycophancy_search.source_registry manifest`); a test fails if it drifts, contains a wildcard, a URL, a duplicate, or a restricted source's host. |
| Updater | `scripts/ops/configure_research_egress.sh` (+ `scripts/ops/research_egress_acl.py`) | Brings the active Squid's research ACL in step with the manifest. |
| Mac startup | `formidable.sh` step 2 | Runs the updater with `--apply --start` on every start (macOS only). |
| Cloud acceptance | `.github/workflows/research-source-acceptance.yml` | Runs every source on a GitHub-hosted runner through its own Squid on 127.0.0.1. Never uses the Mac. |
| Harness | `scripts/providers/research_source_acceptance.py` | Per-source live acceptance, OpenAlex baseline, cross-provider comparison, claim-verifier stage. |

## How the updater edits Squid

`configure_research_egress.sh` never rewrites `squid.conf`. It:

1. finds Squid and the settings file it runs with (the running process's `-f`, then `squid -k parse`, then the usual Homebrew and Linux paths; `--conf` overrides);
2. finds the research ACL: `research_domains` (or `--acl-name`), else the `dstdomain` ACL that already lists `api.openalex.org` or `api.crossref.org`. It must be used by an `http_access allow` rule. If it cannot tell, it stops with exit 3 and changes nothing;
3. works out which manifest hosts the ACL does not already cover (a leading-dot entry such as `.ebi.ac.uk` covers `www.ebi.ac.uk`);
4. writes those hosts, and only those, between `# BEGIN formidable-research-providers` and `# END formidable-research-providers`, right after the ACL's last line (or inside the ACL's domain-list file when the ACL reads one). Every other line stays byte-for-byte the same. Running it again changes nothing;
5. backs the file up (`<file>.bak-research-<time>`), runs `squid -k parse`, and puts the backup back without reloading if the check shows a new error;
6. reloads with `squid -k reconfigure` only when something changed and Squid is running with that file; with `--start` it starts Squid if it is not running (`brew services start squid` when Homebrew manages that file, else `squid -f <file>`);
7. tests each manifest host with an HTTPS `CONNECT` through the proxy (no credentials are sent) and checks that `example.com` is refused. The proxy address is never printed.

Modes: `--check` (report only), `--dry-run` (show the exact diff), `--apply`. Exit codes: 0 ok, 1 hosts missing / failed validation / refused host, 3 could not identify Squid, its settings or the research ACL (nothing changed), 64 usage. If the settings file is not writable it stops and explains that `sudo` is needed; it never calls `sudo` itself.

No API key is involved: keys stay in `.env` or GitHub secrets and never appear in these scripts, the manifest, shell history or the logs.

## Commands for the Mac (one line each)

From the repository folder (`cd ~/Project` first if that is where it is):

```
git fetch origin && git checkout feature/research-source-expansion && git pull --ff-only
```
```
bash scripts/ops/configure_research_egress.sh --check
```
```
bash scripts/ops/configure_research_egress.sh --dry-run
```
```
bash scripts/ops/configure_research_egress.sh --apply
```
```
bash formidable.sh --check
```
```
git checkout main
```

The last line goes back to `main` after the check. The updater was tested against Squid 6.14 on Linux (check, dry-run, apply, idempotent re-apply, rejected edit restored, unwritable file, start, refused host); it has not yet run on the Mac's Homebrew Squid.

`--check` and `--dry-run` change nothing. `--apply` makes the backup first. If `--check` stops with exit 3 because it could not identify the settings file or the ACL, add `--conf /opt/homebrew/etc/squid.conf` (or the path it printed) and, if needed, `--acl-name <name>`. To undo, copy the newest `.bak-research-…` file back over `squid.conf` and run `squid -k reconfigure`.

## Cloud acceptance (no Mac)

Superseded by `docs/RESEARCH_EGRESS_RUNBOOK.md`, which describes the current contract: cloud
runners are the primary path with a job-scoped Squid on 127.0.0.1 plus the shared policy
(`config/egress/squid.policy.conf`), the harness runs as an isolated user that cannot bypass
Squid, pull requests get no secrets, trusted runs on `main` get the provider keys, and the Mac
is a fallback that only the owner activates (`scripts/ops/mac_squid_*.sh`).
