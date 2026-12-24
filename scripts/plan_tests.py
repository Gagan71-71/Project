"""Plan the tests for a task with a free local Ollama model. Advice only; nothing is edited or run.

    python scripts/plan_tests.py "add a pin option to the chat menu"

The model suggests files and test ideas from file names alone. The linked tests come from
select_tests.py, which follows imports. Without Ollama, files are matched by name.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

from select_tests import select  # noqa: E402
from sycophancy_search.local_chat_client import DEFAULT_MODEL, DEFAULT_URL, LocalChatClient  # noqa: E402

SYSTEM = ('You plan software tests. Given a task and a list of files, reply with JSON: '
          '{"files": [up to 6 paths copied from the list], "tests_to_add": [up to 6 short sentences]}')


def candidates(root: Path) -> list[str]:
    found = [p.relative_to(root).as_posix()
             for folder in ("src", "scripts", "autonomous_control") for p in (root / folder).rglob("*.py")]
    return sorted(found + [name for name in ("app.py", "api_server.py", "mcp_server.py") if (root / name).exists()])


def by_name(task: str, files: list[str], limit: int = 6) -> list[str]:
    words = {w for w in re.findall(r"[a-z]{4,}", task.lower())}
    scored = sorted((-sum(w in f.lower() for w in words), f) for f in files)
    return [f for score, f in scored if score][:limit]


def plan(task: str, client, root: Path = ROOT) -> dict:
    files = candidates(root)
    chosen, ideas, source = [], [], "file names only (no local model)"
    if client.available():
        try:
            reply = client.complete_json(SYSTEM, {"task": task, "files": files})
            chosen = [f for f in reply.get("files") or [] if f in files][:6]  # drop invented paths
            ideas = [str(i) for i in reply.get("tests_to_add") or []][:6]
            source = f"local model {client.model}"
        except Exception as exc:  # advice must never block the deterministic part
            print(f"# local model failed: {type(exc).__name__}", file=sys.stderr)
    chosen = chosen or by_name(task, files)
    tests = select(chosen, root)[0] if chosen else ["tests"]
    return {"source": source, "files": chosen, "tests_to_run": tests, "tests_to_add": ideas}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("task")
    args = parser.parse_args(argv)
    client = LocalChatClient(os.getenv("SYCO_LOCAL_LLM_URL", DEFAULT_URL),
                             os.getenv("SYCO_LOCAL_LLM_MODEL", DEFAULT_MODEL))
    result = plan(args.task, client)
    print(f"Suggested by: {result['source']}")
    for heading, key in (("Likely files", "files"), ("Tests to run", "tests_to_run"),
                         ("Tests to consider adding", "tests_to_add")):
        print(f"\n{heading}:")
        print("\n".join(f"  {row}" for row in result[key]) or "  none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
