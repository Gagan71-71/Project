#!/usr/bin/env python3
"""Plan and render the research-provider section of a Squid allowlist.

Used by scripts/ops/configure_research_egress.sh. Standard library only, and
written for the Python 3.9 that ships with macOS.

It reads the live squid.conf (joining backslash continuations and following
``dstdomain "/path/file"`` lists), finds the research ACL, works out which
manifest hosts that ACL does not already cover, and renders the new contents of
exactly one file with a managed block:

    # BEGIN formidable-research-providers ...
    acl research_domains dstdomain api.core.ac.uk
    ...
    # END formidable-research-providers

Everything outside the managed block is copied byte for byte. Running it again
with the same manifest changes nothing. It never prints proxy addresses or
credentials (squid.conf lines other than acl/http_access are never echoed).

Exit codes: 0 success, 3 the research ACL or its http_access rule could not be
identified (nothing written), 64 usage error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

BEGIN = "# BEGIN formidable-research-providers (managed by scripts/ops/configure_research_egress.sh; do not edit)"
END = "# END formidable-research-providers"
ANCHOR_HOSTS = ("api.openalex.org", "api.crossref.org")
DEFAULT_ACL_NAMES = ("research_domains", "research_providers")
HOST_RE = re.compile(r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$")


class PlanError(Exception):
    pass


def read_manifest(path: str) -> List[str]:
    hosts: List[str] = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            if not HOST_RE.match(line):
                raise PlanError("Manifest line is not one exact lower-case host name (wildcards and URLs are refused).")
            if line in hosts:
                raise PlanError("Manifest lists a host twice.")
            hosts.append(line)
    if not hosts:
        raise PlanError("Manifest is empty.")
    return hosts


def _strip_block(lines: List[str]) -> Tuple[List[str], Optional[Tuple[int, int]]]:
    """Return the lines with our managed block removed, and where it was (0-based, inclusive)."""
    start = end = None
    for i, line in enumerate(lines):
        if line.rstrip("\n") == BEGIN and start is None:
            start = i
        elif line.rstrip("\n") == END and start is not None:
            end = i
            break
    if start is None:
        return lines, None
    if end is None:
        raise PlanError("Found the start of the managed block but not its end; fix the file by hand first.")
    return lines[:start] + lines[end + 1:], (start, end)


def parse_directives(lines: List[str]) -> List[Dict[str, object]]:
    """Join continuation lines; return directives with their tokens and last physical line (0-based)."""
    out: List[Dict[str, object]] = []
    buf, first = "", None
    for i, raw in enumerate(lines):
        line = raw.rstrip("\n")
        if not buf and line.lstrip().startswith("#"):
            continue
        cont = bool(re.search(r"\\\s*$", line))
        if cont:
            line = re.sub(r"\\\s*$", "", line)
        if first is None:
            first = i
        buf += " " + line
        if not cont:
            text = buf.split(" #", 1)[0] if " #" in buf else buf
            tokens = text.split()
            if tokens:
                out.append({"tokens": tokens, "first": first, "last": i})
            buf, first = "", None
    if buf.strip():
        out.append({"tokens": buf.split(), "first": first, "last": len(lines) - 1})
    return out


def covers(entry: str, host: str) -> bool:
    entry = entry.lower()
    if entry == host:
        return True
    if entry.startswith("."):
        return host == entry[1:] or host.endswith(entry)
    return False


def _file_values(path: str) -> List[str]:
    values: List[str] = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.split("#", 1)[0].strip()
            if line:
                values.extend(line.split())
    return values


def plan(conf: str, manifest: str, acl_name: Optional[str] = None) -> Dict[str, object]:
    hosts = read_manifest(manifest)
    with open(conf, encoding="utf-8") as fh:
        conf_lines = fh.readlines()
    base_lines, conf_block = _strip_block(conf_lines)
    directives = parse_directives(base_lines)
    acls: Dict[str, Dict[str, object]] = {}
    allowed_acls = set()
    for d in directives:
        tok = d["tokens"]
        if tok[0] == "acl" and len(tok) >= 3 and tok[2] == "dstdomain":
            entry = acls.setdefault(tok[1], {"values": [], "files": [], "last": d["last"]})
            entry["last"] = d["last"]
            for v in tok[3:]:
                if v.startswith("-"):
                    continue
                if v.startswith('"') and v.endswith('"') and len(v) > 2:
                    entry["files"].append(v.strip('"'))
                else:
                    entry["values"].append(v.lower())
        elif tok[0] == "http_access" and len(tok) >= 3 and tok[1] == "allow":
            allowed_acls.update(t.lstrip("!") for t in tok[2:] if not t.startswith("!"))
    name = acl_name
    if name is None:
        name = next((n for n in DEFAULT_ACL_NAMES if n in acls), None)
    if name is None:
        for n, entry in acls.items():
            vals = list(entry["values"])
            for f in entry["files"]:
                if os.path.isfile(f):
                    vals.extend(_file_values(f))
            if any(covers(v, a) for v in vals for a in ANCHOR_HOSTS):
                name = n
                break
    if name is None or name not in acls:
        raise PlanError("Could not identify the research dstdomain ACL (pass --acl-name, or list api.openalex.org "
                        "or api.crossref.org in it first). Nothing was changed.")
    entry = acls[name]
    if name not in allowed_acls:
        raise PlanError(f"ACL {name} is not used by any 'http_access allow' rule, so adding hosts to it would have "
                        "no effect. Nothing was changed.")
    files = [f for f in entry["files"]]
    for f in files:
        if not os.path.isfile(f):
            raise PlanError(f"ACL {name} reads a domain list file that does not exist.")
    mode = "file" if files and not entry["values"] else "inline"
    target = files[0] if mode == "file" else conf
    # What the ACL already lists outside our block.
    listed = list(entry["values"])
    file_block = None
    for f in files:
        with open(f, encoding="utf-8") as fh:
            flines = fh.readlines()
        stripped, blk = _strip_block(flines)
        if f == target:
            file_block = blk
        for raw in stripped:
            line = raw.split("#", 1)[0].strip()
            if line:
                listed.extend(v.lower() for v in line.split())
    covered = [h for h in hosts if any(covers(v, h) for v in listed)]
    missing = [h for h in hosts if h not in covered]
    block = conf_block if mode == "inline" else file_block
    # Hosts our managed block already allows (read from the unstripped target file).
    in_block: List[str] = []
    if block is not None:
        with open(target, encoding="utf-8") as fh:
            tlines = fh.readlines()
        for raw in tlines[block[0] + 1:block[1]]:
            words = raw.split("#", 1)[0].split()
            if mode == "inline" and words[:3] == ["acl", name, "dstdomain"]:
                in_block.extend(w.lower() for w in words[3:])
            elif mode == "file":
                in_block.extend(w.lower() for w in words)
    not_yet = [h for h in missing if h not in in_block]
    return {"acl_name": name, "mode": mode, "target": target, "insert_after_line": entry["last"] + 1,
            "manifest_hosts": hosts, "covered_hosts": covered, "missing_hosts": missing,
            "managed_block_present": block is not None, "managed_block_hosts": in_block,
            "not_yet_allowed": not_yet,
            "other_acls_on_target": sorted(n for n in acls if n != name)}


def render(conf: str, manifest: str, acl_name: Optional[str] = None) -> Tuple[Dict[str, object], str]:
    p = plan(conf, manifest, acl_name)
    target = str(p["target"])
    with open(target, encoding="utf-8") as fh:
        lines = fh.readlines()
    base, _ = _strip_block(lines)
    missing = list(p["missing_hosts"])
    block: List[str] = []
    if missing:
        block.append(BEGIN + "\n")
        for h in missing:
            block.append(f"acl {p['acl_name']} dstdomain {h}\n" if p["mode"] == "inline" else f"{h}\n")
        block.append(END + "\n")
    if p["mode"] == "inline":
        # insert_after_line was computed on the conf without our block, so it indexes `base`.
        at = int(p["insert_after_line"])
        new = base[:at] + block + base[at:]
    else:
        if base and not base[-1].endswith("\n"):
            base[-1] += "\n"
        new = base + block
    return p, "".join(new)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["plan", "render"])
    ap.add_argument("--conf", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--acl-name")
    ap.add_argument("--output", help="render: write the new target file here (never in place)")
    args = ap.parse_args(argv)
    try:
        if args.command == "plan":
            print(json.dumps(plan(args.conf, args.manifest, args.acl_name), indent=1))
            return 0
        if not args.output:
            print("render needs --output", file=sys.stderr)
            return 64
        p, text = render(args.conf, args.manifest, args.acl_name)
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(json.dumps(p, indent=1))
        return 0
    except PlanError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stdout)
        return 3
    except OSError as exc:
        print(json.dumps({"error": f"Could not read a Squid file ({exc.__class__.__name__})."}), file=sys.stdout)
        return 3


if __name__ == "__main__":
    sys.exit(main())
