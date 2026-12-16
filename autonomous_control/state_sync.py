"""Optimistic, retrying writes of the durable queue on the ``autonomous-state`` branch.

Several workflows write the queue (prompt intake, supervisor, engineering runs,
merge-readiness). Each mutation is applied to a freshly fetched copy and pushed
as a fast-forward; when another writer won the race the push is rejected and the
mutation is re-applied to the new state. A rejected push never overwrites anyone.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from . import cloud_supervisor as queue

STATE_BRANCH = "autonomous-state"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
MAX_ATTEMPTS = 6


class StateSyncError(RuntimeError):
    pass


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], check=check, capture_output=True, text=True)


def mutate_file(path: Path, operation: Callable[[Any], Any], *, message: str,
                load: Callable[[Path], Any], save: Callable[[Path, Any], None],
                remote: str = "origin", sleep: Callable[[float], None] = time.sleep) -> Any:
    """Fetch, apply, commit and fast-forward push one JSON file of the state branch, retrying."""
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    repo = Path(_git(path.parent, "rev-parse", "--show-toplevel").stdout.strip())
    relative = path.relative_to(repo)
    for attempt in range(MAX_ATTEMPTS):
        _git(repo, "fetch", "--quiet", remote, f"refs/heads/{STATE_BRANCH}")
        _git(repo, "reset", "--quiet", "--hard", "FETCH_HEAD")
        data = load(path)
        result = operation(data)
        save(path, data)
        if not _git(repo, "status", "--porcelain", "--", str(relative)).stdout.strip():
            return result
        _git(repo, "add", "--", str(relative))
        _git(repo, "-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}",
             "commit", "--quiet", "-m", message[:200])
        pushed = _git(repo, "push", "--quiet", remote, f"HEAD:refs/heads/{STATE_BRANCH}", check=False)
        if pushed.returncode == 0:
            return result
        sleep(min(8.0, 0.5 * (2 ** attempt)))
    raise StateSyncError("autonomous-state stayed contended; mutation not applied")


def mutate_state(state_file: Path, operation: Callable[[dict[str, Any]], Any], *, message: str,
                 remote: str = "origin", sleep: Callable[[float], None] = time.sleep) -> Any:
    return mutate_file(state_file, operation, message=message, load=queue.load, save=queue.save,
                       remote=remote, sleep=sleep)


def prepare_worktree(directory: Path, seed: Path, *, remote: str = "origin") -> Path:
    """Create the state branch if missing, check it out at ``directory`` and init the queue.

    Run from a checkout of the trusted default branch. Returns the queue file path.
    """
    directory = Path(directory)
    here = Path.cwd()
    if not _git(here, "ls-remote", "--exit-code", "--heads", remote, STATE_BRANCH, check=False).stdout.strip():
        created = _git(here, "push", "--quiet", remote, f"HEAD:refs/heads/{STATE_BRANCH}", check=False)
        if created.returncode != 0 and not _git(here, "ls-remote", "--heads", remote, STATE_BRANCH).stdout.strip():
            raise StateSyncError("could not create the autonomous-state branch")
    _git(here, "fetch", "--quiet", remote, f"refs/heads/{STATE_BRANCH}")
    _git(here, "worktree", "add", "--quiet", "--detach", str(directory), "FETCH_HEAD")
    state_file = directory / "autonomous_control/runtime/queue.json"
    if not state_file.exists():
        seed_data = __import__("json").loads(Path(seed).read_text(encoding="utf-8"))

        # The first writer creates the file; a concurrent creator makes our push fail
        # and the retry then finds the file present.
        for attempt in range(MAX_ATTEMPTS):
            if state_file.exists():
                break
            queue.save(state_file, queue.initial_state(seed_data))
            _git(directory, "add", "--", "autonomous_control/runtime/queue.json")
            _git(directory, "-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}",
                 "commit", "--quiet", "-m", "autonomy: initialize durable cloud task queue")
            if _git(directory, "push", "--quiet", remote, f"HEAD:refs/heads/{STATE_BRANCH}", check=False).returncode == 0:
                break
            _git(directory, "fetch", "--quiet", remote, f"refs/heads/{STATE_BRANCH}")
            _git(directory, "reset", "--quiet", "--hard", "FETCH_HEAD")
            time.sleep(0.5 * (attempt + 1))
        else:
            raise StateSyncError("could not initialise the queue file")
    return state_file


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare",))
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--seed", type=Path, required=True)
    args = parser.parse_args(argv)
    print(prepare_worktree(args.dir, args.seed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
