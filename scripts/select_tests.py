"""Pick the test files that a change can affect.

    python scripts/select_tests.py                 # changes against origin/main, incl. uncommitted
    python scripts/select_tests.py path/a.py ...   # explicit files
    python scripts/select_tests.py --run           # run the selection with pytest

Selection follows imports (directly and indirectly) and file names quoted in tests.
It is a fast first check, not a replacement for the full suite in CI. Whenever it
cannot tell what a change affects, it selects everything.
"""
from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

ALL = "tests"
# A change to any of these can alter how every test behaves.
GLOBAL_NAMES = {"conftest.py", "__init__.py", "pyproject.toml", "requirements.txt"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "build", "dist"}


def is_test(path: str) -> bool:
    name = Path(path).name
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")) \
        and path.startswith(("tests/", ".github/"))


def module_name(path: str) -> str:
    parts = list(Path(path).with_suffix("").parts)
    if parts[0] == "src":
        parts = parts[1:]
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def imported_names(path: str, tree: ast.AST) -> set[str]:
    package = module_name(path).split(".")
    if Path(path).name != "__init__.py":
        package = package[:-1]
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            stem = ".".join(base + ([node.module] if node.module else []))
            names.add(stem)
            names.update(f"{stem}.{alias.name}".lstrip(".") for alias in node.names)
    return names


def build_graph(root: Path):
    sources = {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8", errors="replace")
               for p in root.rglob("*.py")
               if not SKIP_DIRS.intersection(p.relative_to(root).parts)}
    modules = {module_name(path): path for path in sources}
    # Scripts and helpers are often imported by bare name after a sys.path insert.
    bare: dict[str, set[str]] = {}
    for path in sources:
        bare.setdefault(Path(path).stem, set()).add(path)
    uses: dict[str, set[str]] = {}
    for path, text in sources.items():
        try:
            tree = ast.parse(text)
        except SyntaxError:
            uses[path] = set()
            continue
        uses[path] = set()
        for name in imported_names(path, tree):
            if name in modules:
                uses[path].add(modules[name])
            elif name in bare:
                uses[path].update(bare[name])
        # Files loaded by name: AppTest.from_file("app.py"), import_module("api_server"), subprocesses.
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 200:
                value = node.value
                if value in modules:
                    uses[path].add(modules[value])
                elif value.endswith(".py"):
                    uses[path].update(s for s in sources if s == value or s.endswith("/" + value))
    # Shared fixtures: a test also depends on every conftest.py above it.
    conftests = [p for p in sources if Path(p).name == "conftest.py"]
    for path in sources:
        if is_test(path):
            uses[path].update(c for c in conftests if Path(c).parent in Path(path).parents)
    return sources, uses


def select(changed: list[str], root: Path) -> tuple[list[str], str]:
    """Return (test paths, reason). [ALL] means run everything; [] means nothing to run."""
    sources, uses = build_graph(root)
    affected: set[str] = set()
    extra: set[str] = set()
    for path in changed:
        name = Path(path).name
        # benchmark/ modules are loaded by computed paths that cannot be followed.
        if name in GLOBAL_NAMES or path.startswith((".github/workflows/", "benchmark/")):
            return [ALL], f"{path} can affect every test"
        if path.endswith(".py"):
            if path not in sources:
                return [ALL], f"{path} was deleted or cannot be read"
            affected.add(path)
            continue
        mentions = {s for s, text in sources.items() if re.search(re.escape(name), text)}
        if not mentions:
            if path.endswith(".md"):
                continue
            return [ALL], f"nothing shows which tests use {path}"
        affected.update(mentions)
        extra.update(s for s in mentions if is_test(s))

    users: dict[str, set[str]] = {}
    for user, used in uses.items():
        for target in used:
            users.setdefault(target, set()).add(user)

    selected = set(extra)
    for start in affected:
        seen, queue = {start}, [start]
        while queue:
            for user in users.get(queue.pop(), ()):
                if user not in seen:
                    seen.add(user)
                    queue.append(user)
        found = {s for s in seen if is_test(s)}
        if not found and not start.endswith(".md"):
            return [ALL], f"no test is linked to {start}"
        selected.update(found)
    return sorted(selected), f"{len(selected)} test file(s) linked to {len(changed)} changed file(s)"


def changed_files(root: Path, base: str) -> list[str]:
    def git(*args: str) -> list[str]:
        return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                              text=True).stdout.splitlines()
    merge_base = git("merge-base", base, "HEAD")[0]
    return sorted(set(git("diff", "--name-only", "--no-renames", merge_base)
                      + git("ls-files", "--others", "--exclude-standard")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", help="changed files (default: ask git)")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--run", action="store_true", help="run the selected tests")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    changed = args.files or changed_files(root, args.base)
    tests, reason = select(changed, root)
    print(f"# {reason}", file=sys.stderr)
    print("\n".join(tests))
    if args.run and tests:
        return subprocess.call([sys.executable, "-m", "pytest", "-q", *tests], cwd=root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
