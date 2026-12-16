# Tester access and security model (roadmap section 7, gates G1 and G10)

This note describes how the Research Workspace controls who can use it, what
each person can see, and what is recorded, so that a small closed group of
external testers could use it. It covers authentication, roles, workspace
isolation, secret handling, abuse limits, the audit log, and data export,
deletion and retention. It ends with what still needs a human decision.

It contains no deployment or hosting steps. Hosting is not authorised. Nothing
here is a production security sign-off.

## Two modes

| Mode | When | What changes |
|------|------|--------------|
| **Local single-user mode (default)** | `FORMIDABLE_ACCESS_DIR` is not set | Nothing changes for the existing local user. The app has no sign-in. The REST API keeps its one shared `RESEARCH_API_TOKEN` and binds to loopback by default. The only new behaviour is that API and MCP responses are scrubbed of configured secret values. |
| **Invitation mode** | `FORMIDABLE_ACCESS_DIR` names a private directory | Every app visit and API call needs a personal session. Roles, workspace isolation, abuse limits and the audit log apply. The MCP server refuses the tools that read workspace data. |

The access directory holds `access.json` (accounts, invites, sessions, ownership)
and `audit.jsonl`. Keep it outside the repository; `data/access/` is git-ignored
in case it is placed there. Files are written with owner-only permissions.

## Components

All code is in `src/sycophancy_search/access_control/`. `app.py` and `api_server.py` call it.

| Module | Control |
|--------|---------|
| `accounts.py` | Invitation-only accounts, passphrases (scrypt), sessions with absolute and idle expiry, revocation, lockout |
| `roles.py` | Roles, permissions, API route table and app page table, all deny-by-default |
| `workspace_scope.py` | Resource ownership and `ScopedWorkspaceStore`, the per-workspace view of the store |
| `response_guard.py` | Scrubs configured secret values from responses and hides engineering detail from testers |
| `abuse.py` | Per-user rate limits, daily quotas, upload limits and the concurrency budget |
| `audit.py` | Append-only, hash-chained audit log |
| `retention.py` | Workspace export, deletion and retention |
| `gate.py` | `AccessControl`, the facade that selects the mode |
| `app_support.py` | Upload and action checks for the Streamlit app, with no Streamlit import |

`scripts/access_admin.py` is a host-side tool for the first workspace and the
first administrator invite (see "Bootstrapping"). It changes local files only.

## Authentication

* **Invitation only.** An account exists only after an administrator creates an
  invite for one email, role and workspace, and that email redeems it. The raw
  invite code is 256 random bits, shown once, and stored only as a SHA-256 hash.
  It is single use, expires (7 days by default, `FORMIDABLE_INVITE_TTL_MINUTES`)
  and can be revoked. A used, expired, revoked or guessed code, or a code
  redeemed with a different email, is refused with the same message.
* **Passphrases** must be 12 to 1024 characters. They are stored as scrypt
  (n=2^14, r=8, p=1) with a per-user salt. After 5 failed sign-ins the account
  is locked for 15 minutes. An unknown email, a wrong passphrase and a disabled
  account get the same message after the same amount of work.
* **Sessions** are random bearer tokens, stored only as SHA-256 hashes. A session
  ends 12 hours after sign-in (`FORMIDABLE_SESSION_TTL_MINUTES`), after 60
  minutes without use (`FORMIDABLE_SESSION_IDLE_MINUTES`), on sign-out, or when
  revoked. Revocation can target one session or all of a user's sessions.
  Disabling a user, changing their role or deleting their workspace ends their
  sessions at once. Each request checks the session again, so the effect is
  immediate in both the app and the API.
* A session is bound to one workspace. A user invited to two workspaces chooses
  one at sign-in.

## Roles and authorisation

Permissions are granted only by the tables in `roles.py`. An unknown role,
permission, API route or app page is denied.

| Permission | tester | researcher | operator | administrator |
|------------|:-:|:-:|:-:|:-:|
| Search, projects, chats, uploads, evidence tools, maps | yes | yes | yes | yes |
| Export own workspace; see model names in research outputs (Evidence Lab, Scientific Assurance) | | yes | yes | yes |
| Diagnostics, prompts, gateway/verifier configuration, Settings page, audit log, revoke sessions in own workspace | | | yes | yes |
| Invites, users and roles, workspaces, deletion, whole-store backup and restore, retention | | | | yes |

What a tester cannot see:

* **Pages:** Evidence Lab (it shows local-verifier configuration), Scientific
  Assurance (its manifests embed prompts and model identifiers), Settings and
  Access Admin are hidden. Forcing the page in session state sends the tester
  back to New Research.
* **API responses:** keys such as `model`, `model_diagnostics`, `diagnostics`,
  `capability_status`, `prompt`, `system_prompt`, `gateway_url`, `base_url`,
  `telemetry` and `traceback` are removed. (`endpoint` is kept, because facet
  provenance and clinical records use it for research data. Configured
  endpoint and proxy values are scrubbed for every role.) Configured model names are
  replaced. Provider error strings become a count ("2 source(s) did not
  respond"). Unexpected errors return "The request could not be processed."
  instead of the exception text.
* **App:** model-diagnostic warnings and provider error text in the facet status
  table are hidden.

Researchers keep model names in research outputs, because reproducibility
manifests need them. Operators see diagnostics. No role ever sees secret values
(next section).

## Workspace isolation

Projects (investigations, with their searches, results and artefacts), chats,
stored documents, research maps and project monitor snapshots belong to
exactly one workspace. Ownership is recorded in the access store, so the
existing workspace file format is unchanged.

* `ScopedWorkspaceStore` exposes only an allowlist of store methods. Each method
  that takes a project or chat id checks ownership first. An id from another
  workspace, an unassigned id or a malformed id gives `NotInWorkspace`, which
  the API returns as **404 Not found**, so other workspaces' ids are not
  confirmed. Whole-store operations such as backup and restore are not
  reachable through it.
* The API checks `project_id` against the session's workspace before any route
  code runs, and audits each refusal as `access.denied`.
* Project names are unique store-wide, but a name clash with another
  workspace's project does not reveal that project.
* Projects that existed before invitation mode was turned on belong to no
  workspace and are invisible until an administrator assigns them
  (`scripts/access_admin.py assign-project`). The same applies to files
  restored from a whole-store backup.
* The MCP stdio server has no per-user sessions. In invitation mode it refuses
  `list_projects`, `get_project_context`, `build_roadmap` and
  `get_citation_map`. Its stateless tools keep working.

## Secrets never reach the browser or API clients

* `configured_secret_values()` collects the value of every environment variable
  whose name is credential-like (the shared `secret_redaction.is_secret_key`
  rule), plus proxy, gateway, endpoint, base-URL and verifier-URL variables.
  Values shorter than 8 characters are ignored.
* Every API response, in both modes, passes through `scrub_payload`. It
  replaces those exact values anywhere in the body, then applies the shared
  pattern redactor. Before sending, the server checks the raw body with
  `find_secret_leaks`. If a configured value is still present, it sends a 500
  "Response withheld" instead. MCP tool results and errors are scrubbed the
  same way. Workspace exports scrub every JSON member.
* Two responses deliberately carry a credential to its owner: the session
  token returned at sign-in, and the invite code returned to the administrator
  who created it. These skip the pattern redactor but still get the exact-value
  scrub.
* The app shows environment variable *names* on the Settings page (operator and
  above), never their values.

## Abuse controls

Per role (`abuse.DEFAULT_PROFILES`). Each value can be overridden with
`FORMIDABLE_<ROLE>_<FIELD>`, for example `FORMIDABLE_TESTER_DAILY_EXPENSIVE=30`.

| Limit | tester | researcher | operator / administrator |
|-------|-------:|-----------:|-------------------------:|
| Requests per minute | 60 | 120 | 240 |
| Expensive requests per minute (search, model-backed evidence tools) | 6 | 20 | 40 |
| Requests per day | 1,000 | 5,000 | 10,000 |
| Expensive requests per day | 60 | 400 | 1,000 |
| Largest single upload | 10 MB | 25 MB | 25 MB |
| Upload volume per day | 100 MB | 500 MB | 1,000 MB |
| Expensive jobs running at once | 1 | 2 | 4 |

Sign-in and invite redemption are limited to 10 attempts per minute per client
(per IP address in the API, per email in the app). A global cap of 8
concurrent expensive jobs applies across all users. Refusals return 429 with
`Retry-After` (413 for an oversized upload) and are audited as
`limit.exceeded`. In the app, every file uploader goes through the same
per-role check. Each file is counted once per session, although Streamlit
re-runs the script on every interaction. The existing per-format limits in
`dataset_upload` and `visual_upload` still apply on top.

## Audit log

`audit.jsonl` is append-only. Each line holds `seq`, `at` (UTC), `event`,
`outcome` (`success`, `failure` or `denied`), `actor` (user id), `role`,
`workspace_id`, `session_ref`, `resource` (kind and id), `client` and a bounded
`detail`. Lines are SHA-256 chained, so `verify()` detects an edited, removed
or reordered line.

Events: `auth.login`, `auth.login_failed`, `auth.logout`,
`auth.invite_created`, `auth.invite_redeemed`, `auth.invite_revoked`,
`auth.session_revoked`, `auth.session_rejected`, `data.access`, `data.upload`,
`data.export`, `data.delete`, `admin.change`, `investigation.action`,
`access.denied`, `limit.exceeded` and `retention.apply`.

The log never holds invite codes, session tokens, passphrases or configured
secret values. `detail` goes through the same scrubber, secret-named keys are
dropped, and strings are capped at 300 characters. A user's activity can be
rebuilt from `actor` and `session_ref` (test
`test_api_actions_are_reconstructable_per_user`). Operators can read their own
workspace's entries (`GET /v1/admin/audit`, Access Admin page). Administrators
can read all entries.

Limit: the chain proves the file is internally consistent, not that it is
complete. Someone who can rewrite the whole file can rebuild the chain.
Copying the log somewhere the application cannot rewrite is a deployment
decision.

## Export, deletion and retention, per workspace

**Export.** Researchers and above can export their workspace: "Export this
workspace" in the app sidebar, or `POST /v1/workspace/export`. The ZIP holds
the workspace's projects (with searches, results, artefacts and review
corrections), chats, stored documents, research maps and project monitor
snapshots. It also holds `manifest.json`, which lists each member's SHA-256.
JSON members are secret-scrubbed. The export contains no accounts, sessions,
invites, audit log or credentials. Nothing is kept on the server, so exports
need no retention rule. Every export is audited as `data.export`.

**Deletion.** Only administrators can delete, from the Access Admin page or
with `POST /v1/admin/workspace/delete`. The exact workspace name must be typed
as confirmation. Deletion permanently removes the workspace's project, chat
and monitor files and its document and research-map folders. It also releases
the ownership records, revokes the workspace's sessions and open invites,
removes the membership from users, and marks the workspace `deleted`. Other
workspaces are untouched (test
`test_delete_removes_data_sessions_and_access_only_for_that_workspace`). The
audit entries about the workspace are kept, because they hold ids, not
content.

Recommended order: export, hand the export to the workspace owner, then delete.

**Retention** (`apply_retention`: Access Admin page, `POST /v1/admin/retention/apply`
or `scripts/access_admin.py retention`):

| Record | Kept for |
|--------|----------|
| Ended (expired or revoked) session records | 30 days after they ended |
| Used, revoked or expired invite records | 30 days |
| Audit entries | 365 days. Older entries are removed, the chain is rebuilt, and a `retention.apply` marker records how many were removed |
| Research data | Until the workspace is deleted. There is no automatic expiry, because the right period is a human decision (see below) |

Known gap: whole-store backups (administrator only) contain every workspace,
including data deleted later. Treat backup files as confidential and apply
your own deletion schedule to them.

## Bootstrapping, local files only

1. Set `FORMIDABLE_ACCESS_DIR` to a private directory.
2. `python scripts/access_admin.py create-workspace "Pilot testers"`
3. `python scripts/access_admin.py invite you@example.org administrator <workspace id>`.
   This prints the invite code once.
4. Redeem it in the app ("Accept an invitation"), then sign in. Further invites
   are created from the Access Admin page.
5. To bring existing local projects into a workspace:
   `python scripts/access_admin.py assign-project <project id> <workspace id>`.

The host-side script is the trust root. Anyone who can run it already
controls the data directory.

## Tests

`tests/access/` (offline; the API tests bind to 127.0.0.1 on an ephemeral port,
model-backed routes are monkeypatched, nothing calls a provider or a model):

| File | Covers |
|------|--------|
| `test_access_accounts.py` | invite hashing, single use, expiry, revocation, email binding; uninvited login; passphrase policy; lockout; session hashing, absolute and idle expiry, revocation; disabled user; role change; workspace binding |
| `test_access_roles.py` | deny-by-default; tester lacks every engineering/admin permission; every `/v1/...` path in `api_server.py` is in the route table; every app page has a permission |
| `test_access_workspace_isolation.py` | scoped store for every mutating method; legacy projects invisible; chats; name clash; API cross-workspace id substitution returns 404 and is audited |
| `test_access_api.py` | sign-in flow; 401, 403 and 404 behaviour; tester response filtering; operator diagnostics; **every route as every role scanned for configured secret values**, including exports and the stores; rate limits, quotas, concurrency, login throttling; scoped export; local mode unchanged |
| `test_access_audit.py` | per-user timeline reconstruction; admin and invite events without tokens; upload and action auditing; tamper detection; scrubbing and bounding; purge |
| `test_access_retention.py` | export manifest and checksums; deletion confirmation and scope; retention of records |
| `test_access_response_guard.py` | secret-value discovery, scrubbing that leaves prose intact, role views that keep research fields |
| `test_access_abuse.py` | window, quota reset at UTC midnight, upload limits, concurrency release and global cap, env overrides |
| `test_access_app.py` | app sign-in gate; navigation per role; forced hidden page; every visible page rendered for tester, operator and administrator and scanned for secrets; revoked session; sign-out; invite redemption form |
| `test_access_mcp.py` | MCP workspace tools refused in invitation mode, kept in local mode; errors scrubbed |
| `test_access_admin_cli.py` | bootstrap of the first administrator |

## Residual risks (accepted for a closed test, recorded here)

* Rate limits, quotas and the concurrency budget are held in process memory.
  A restart resets them, and the Streamlit app and the API server do not share
  counters. Login lockout is persistent, because it is stored with the account.
* `access.json` is a single JSON file under a file lock. It is meant for tens
  of users on one host, not for a multi-host service.
* The API speaks plain HTTP. In invitation mode it refuses to bind to anything
  but loopback unless `RESEARCH_API_ALLOW_REMOTE_BIND=1` is set, which should
  happen only once TLS sits in front of it. That is a deployment decision and
  has not been taken here.
* Passphrase reset is not implemented. An administrator can disable an account
  and issue a new invite for a different email. A proper reset flow belongs
  with the MFA and identity decision below.
* Security headers (HSTS, CSP) and Streamlit's own XSRF and CORS settings are
  part of hosting configuration and were not changed.
* Uploaded documents are exported byte for byte and are not secret-scrubbed.
* The audit chain is not anchored outside the host (see "Audit log").

## What still needs a human

| Item | Who | Status |
|------|-----|--------|
| Hosting or private staging deployment | Gagan | **Not authorised.** No deployment steps were added. Until it is authorised, everything above runs locally only. |
| MFA choice (TOTP, WebAuthn/passkeys, or an external identity provider such as an OIDC SSO in front of the app), and with it passphrase reset | Gagan | DEFERRED. This needs a product and security decision. The session and role layer here does not depend on which option is chosen. |
| Tester confidentiality terms (NDA or tester agreement, data-handling terms, what testers may upload) | Gagan, with counsel | DEFERRED. These are legal terms, not engineering. |
| External exposure scan (ports, TLS, headers, authentication bypass, rate limits as seen from outside) after any deployment | Gagan or a named reviewer | BLOCKED_EXTERNAL. It needs a deployed instance, which does not exist. |
| Research-data retention period (how long tester data is kept before deletion) | Gagan, with counsel | DEFERRED. The mechanism exists; the period is a policy decision. |
| Off-host audit log storage | Gagan | DEFERRED. This is a deployment decision. |
