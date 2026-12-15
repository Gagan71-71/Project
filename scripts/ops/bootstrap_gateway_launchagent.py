#!/usr/bin/env python3
"""Replace the Project gateway LaunchAgent without racing launchd teardown."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

LABEL = "com.project.autonomy.ollama-gateway"


def run(command: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, text=True, capture_output=True, timeout=timeout, check=False)


def redact_file(path: Path, secret: str) -> None:
    if not path.exists():
        return
    content = path.read_text(errors="replace")
    if secret:
        content = content.replace(secret, "[REDACTED]")
    content = re.sub(r"(?i)(Bearer\\s+)[A-Za-z0-9._~+/=-]+", r"\\1[REDACTED]", content)
    content = re.sub(r"(?i)(OLLAMA_GATEWAY_TOKEN\\s*[=:]\\s*)[^\\s,]+", r"\\1[REDACTED]", content)
    path.write_text(content)


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: bootstrap_gateway_launchagent.py PLIST REPORT_DIR", file=sys.stderr)
        return 2
    plist = str(Path(sys.argv[1]).expanduser())
    report = Path(sys.argv[2])
    report.mkdir(parents=True, exist_ok=True)
    launchctl = os.environ.get("LAUNCHCTL_BIN", "launchctl")
    uid = str(os.getuid())
    wait_seconds = float(os.environ.get("LAUNCHD_REMOVE_WAIT_SECONDS", "30"))
    poll_interval = float(os.environ.get("LAUNCHD_POLL_INTERVAL_SECONDS", "1"))
    secret = os.environ.get("OLLAMA_GATEWAY_TOKEN", "")

    # This LaunchAgent has previously run in gui/<uid>; use user/<uid> only
    # when the GUI domain is unavailable on this host/session.
    available = {
        candidate: run([launchctl, "print", candidate]).returncode == 0
        for candidate in (f"gui/{uid}", f"user/{uid}")
    }
    domain = f"gui/{uid}" if available[f"gui/{uid}"] else f"user/{uid}"
    if not available[domain]:
        (report / "launchd-domain-error.txt").write_text(
            f"Neither gui/{uid} nor user/{uid} launchd domain is available.\\n"
        )
        return 1
    (report / "launchd-domain.txt").write_text(f"service_domain={domain}\\n")

    service = f"{domain}/{LABEL}"
    if run([launchctl, "print", service]).returncode == 0:
        # launchd teardown is asynchronous. Never bootstrap until print confirms
        # that the old registration has disappeared from this same domain.
        bootout = run([launchctl, "bootout", service])
        (report / "launchd-bootout.txt").write_text(bootout.stdout + bootout.stderr)
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if run([launchctl, "print", service]).returncode != 0:
                break
            time.sleep(poll_interval)
        else:
            (report / "launchd-removal-error.txt").write_text(
                f"Timed out waiting for {service} to disappear after bootout.\\n"
            )
            for filename, command in {
                "launchd-domain-state.txt": [launchctl, "print", domain],
                "launchd-service-state.txt": [launchctl, "print", service],
            }.items():
                result = run(command)
                (report / filename).write_text(result.stdout + result.stderr)
            for path in report.glob("launchd-*.txt"):
                redact_file(path, secret)
            return 1

    bootstrap = run([launchctl, "bootstrap", domain, plist])
    (report / "launchd-bootstrap-error.txt").write_text(bootstrap.stderr)
    if bootstrap.returncode != 0:
        diagnostics = {
            "launchd-domain-state.txt": [launchctl, "print", domain],
            "launchd-service-state.txt": [launchctl, "print", service],
            "launchd-disabled-services.txt": [launchctl, "print-disabled", domain],
        }
        for filename, command in diagnostics.items():
            result = run(command)
            (report / filename).write_text(result.stdout + result.stderr)
        log_command = shutil.which("log") or ("/usr/bin/log" if Path("/usr/bin/log").exists() else None)
        if log_command:
            try:
                log = run([
                    log_command, "show", "--last", "10m", "--style", "compact",
                    "--info", "--debug", "--predicate",
                    f'process == "launchd" OR eventMessage CONTAINS[c] "{LABEL}"',
                ], timeout=60)
                (report / "launchd-unified-log.txt").write_text(log.stdout + log.stderr)
            except (OSError, subprocess.TimeoutExpired) as exc:
                (report / "launchd-unified-log.txt").write_text(f"Unified log collection failed: {exc}\\n")
        else:
            (report / "launchd-unified-log.txt").write_text("Unified log utility unavailable.\\n")
        for path in report.glob("launchd-*.txt"):
            redact_file(path, secret)
        print(f"launchd bootstrap failed in {domain}; diagnostics saved", file=sys.stderr)
        return bootstrap.returncode or 1

    print(f"service_domain={domain}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
