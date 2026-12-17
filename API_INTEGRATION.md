# REST API integration

A small REST API is available through `api_server.py`. It is read-only except for saved collections.

## Start
Configure a long random `RESEARCH_API_TOKEN` in `.env`, then run:

```bash
.venv/bin/python api_server.py
```

On Windows:

```bat
.venv\Scripts\python.exe api_server.py
```

By default it binds to `127.0.0.1:8765`. `/health` is unauthenticated for local health checks. All `/v1/*` endpoints require `Authorization: Bearer YOUR_TOKEN`.

## Endpoints
- `GET /v1/tools` — list available endpoints.
- `GET /v1/projects` — list project IDs and names.
- `POST /v1/search` — body: `{"query":"...","iterations":2,"per_provider":20,"top_k":20}`.
- `POST /v1/project/context` — body: `{"project_id":"project_..."}`.
- `POST /v1/project/roadmap` — body: `{"project_id":"project_...","mode":"Research paper / journal article"}`.
- `POST /v1/evidence/verify` — claim assessment against caller-supplied evidence. Requires configured model credentials.
- `POST /v1/evidence/extract` — body: `{"pages":[{"evidence_id":"E1","page":1,"text":"..."}]}`. Returns quote-validated claims and study descriptors. Requires configured model credentials.
- `POST /v1/evidence/contradiction` — two study descriptors plus evidence arrays from both studies. Requires configured model credentials.
- `POST /v1/iasr` — question, interpretations and retrieved paper records. Returns source-ID-constrained model alignment scores.
- `POST /v1/pri` — question and retrieved paper records. Returns corpus-grounded candidate research directions.
- `POST /v1/project/citation-map` — project ID; builds a descriptive citation graph from saved and searched records.
- `POST /v1/evidence/context` — body: `{"record":{...},"claim":"exact sentence"}`. Reads a claim with its paper's context. No model needed.

### Saved collections
Every body needs `project_id`; all but the first two need `collection_id`.

| Route (`POST /v1/project/collections…`) | Extra fields | Permission in invitation mode |
|---|---|---|
| (no suffix) | | `project.read` |
| `/create` | `name`, optional `description`, `tags`, `request_id` | `project.write` |
| `/get` | | `project.read` |
| `/update` | any of `name`, `description`, `tags`, `archived` | `project.write` |
| `/add` | `records` | `project.write` |
| `/remove` | `record_id` | `project.write` |
| `/recover` | | `project.write` |
| `/delete` | | `project.write` |
| `/analyse` | optional `proposition` | `project.read` |
| `/export` | `format`, optional `proposition` | `project.read` |

`format` is one of `study_guide`, `executive_brief`, `evidence_report`, `slides`, `narration`. The file is returned as
`data_base64` with its `sha256`. Send the same `request_id` again to retry a create safely.

## Security
The only project mutation is on saved collections. There are no arbitrary file endpoints. Request bodies are limited to 2 MB and JSON content type; model-backed endpoints require an explicitly configured HTTPS model endpoint and credentials. Keep it bound to localhost unless it is placed behind a correctly configured HTTPS reverse proxy and network access is intentionally enabled. A non-local bind is refused unless `RESEARCH_API_TOKEN` is set. Do not expose the development server directly to the public internet. Rotate the token if it is disclosed.
