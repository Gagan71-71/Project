# Connect the Research Workspace to Claude Desktop (local MCP)

The project includes a read-only Model Context Protocol (MCP) stdio server. It exposes literature search, project reading, roadmap generation, claim assessment, scientific extraction, evidence-linked contradiction analysis, IASR, PRI and citation-map generation. It does not expose project deletion, file writes, credential access or arbitrary shell execution.

## Prerequisites
1. Complete the local app installation using `INSTALL_AND_RUN.md`.
2. Configure `.env` if you want model-backed claim verification. The MCP server reads the same environment variables as the app.
3. Keep the project folder in a stable location. Do not place `.env` in a shared/public directory.

## Claude Desktop configuration
Add an MCP server entry to Claude Desktop's configuration file. Replace `/ABSOLUTE/PATH/TO/PROJECT` with the extracted project folder path.

macOS example:
```json
{
  "mcpServers": {
    "research-workspace": {
      "command": "/ABSOLUTE/PATH/TO/PROJECT/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/TO/PROJECT/mcp_server.py"],
      "cwd": "/ABSOLUTE/PATH/TO/PROJECT"
    }
  }
}
```

Windows example (adjust the path):
```json
{
  "mcpServers": {
    "research-workspace": {
      "command": "C:\\ABSOLUTE\\PATH\\TO\\PROJECT\\.venv\\Scripts\\python.exe",
      "args": ["C:\\ABSOLUTE\\PATH\\TO\\PROJECT\\mcp_server.py"],
      "cwd": "C:\\ABSOLUTE\\PATH\\TO\\PROJECT"
    }
  }
}
```

Restart Claude Desktop and inspect the available tools. Tool availability depends on the Claude Desktop MCP client version and its configuration format.

## Available tools
- `search_literature`: live scholarly metadata search (network and provider limits apply).
- `list_projects`: list local projects.
- `get_project_context`: read a project's stored data.
- `build_roadmap`: create a roadmap from project context.
- `verify_claim`: assess a claim against supplied evidence using the configured verifier.
- `investigate_study_pair`: deterministic comparison of study descriptors and follow-up questions.
- `extract_scientific_evidence`: model-assisted extraction from caller-supplied page text, requiring quote/page provenance.
- `investigate_evidence_linked_contradiction`: cautious hypotheses requiring evidence IDs from both studies.
- `run_iasr`: model-assisted interpretation alignment over a supplied corpus.
- `run_pri`: model-assisted candidate directions grounded in supplied corpus record IDs.
- `get_citation_map`: build a descriptive citation graph from a saved project.

## Boundaries
- This is a local stdio MCP server, not a hosted REST API.
- Search results are metadata discovery, not proof of completeness or truth.
- Model-backed outputs are advisory and require researcher review. IASR scores are not calibrated probabilities; PRI directions are not proof of field-wide gaps or novelty. The evidence-linked contradiction tool requires passages from both studies and does not establish causality.
- The server is read-only with respect to workspace projects. It runs with the operating-system permissions of the user launching Claude Desktop; protect the project folder accordingly.
- Do not connect untrusted MCP clients or share the project directory with untrusted users.
