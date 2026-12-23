"""Rename a setting in a local ``.env`` that was written before the setting was renamed."""
from __future__ import annotations

import re
from pathlib import Path

OLD_NAME = "SYCO_PUBLIC_EGRESS_PROXY"
NEW_NAME = "PUBLIC_EGRESS_PROXY"
_LINE = r"^[ \t]*(export[ \t]+)?{name}[ \t]*=(.*)$"


def rename_legacy_proxy_name(env_file: str | Path) -> bool:
    """Rewrite ``SYCO_PUBLIC_EGRESS_PROXY=`` as ``PUBLIC_EGRESS_PROXY=``. Returns True if the file changed.

    Nothing changes if the new name already has a value: the user's newer setting wins. An empty line for the
    new name (as copied from ``.env.example``) is dropped so it cannot override the renamed one.
    The value is never read into the process or checked here; secure egress validates it as usual.
    """
    path = Path(env_file)
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    lines = text.splitlines(keepends=True)
    old = re.compile(_LINE.format(name=OLD_NAME))
    new = re.compile(_LINE.format(name=NEW_NAME))

    def has_value(match):
        return bool(match and match.group(2).strip().strip("'\"").strip())

    if not any(has_value(old.match(line.rstrip("\r\n"))) for line in lines):
        return False
    if any(has_value(new.match(line.rstrip("\r\n"))) for line in lines):
        return False
    kept = [line for line in lines if not new.match(line.rstrip("\r\n"))]
    renamed = [line.replace(OLD_NAME, NEW_NAME, 1) if old.match(line.rstrip("\r\n")) else line for line in kept]
    try:
        path.write_bytes("".join(renamed).encode("utf-8"))
    except OSError:
        return False
    return True
