"""The host-side bootstrap script creates a workspace and a single-use admin invite."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from sycophancy_search.access_control import AccessControl

ROOT = Path(__file__).resolve().parents[2]


def _cli():
    spec = importlib.util.spec_from_file_location("access_admin_cli", ROOT / "scripts" / "access_admin.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bootstrap_first_administrator(tmp_path, capsys):
    cli = _cli()
    directory = str(tmp_path / "access")
    assert cli.main(["--access-dir", directory, "create-workspace", "Pilot testers"]) == 0
    ws = json.loads(capsys.readouterr().out)["id"]
    assert cli.main(["--access-dir", directory, "invite", "owner@example.org", "administrator", ws]) == 0
    token = capsys.readouterr().out.rsplit(": ", 1)[1].strip()
    access = AccessControl.from_directory(directory)
    user = access.accounts.redeem_invite(token, "owner@example.org", "a long enough passphrase")
    assert user["role"] == "administrator"
    assert token not in (tmp_path / "access" / "access.json").read_text()
    assert token not in (tmp_path / "access" / "audit.jsonl").read_text()
    assert cli.main(["--access-dir", directory, "verify-audit"]) == 0
    assert cli.main(["--access-dir", directory, "assign-project", "project_0123456789ab", ws]) == 0
    assert access.registry.owner("project", "project_0123456789ab") == ws
