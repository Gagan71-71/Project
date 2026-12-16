#!/usr/bin/env python3
"""Host-side administration for invitation mode (FORMIDABLE_ACCESS_DIR).

Whoever can run this script on the host already controls the data directory,
so it is the trust root used to create the first workspace and the first
administrator invite. Invite codes are printed once and never stored.

  python scripts/access_admin.py --access-dir DIR create-workspace "Pilot testers"
  python scripts/access_admin.py --access-dir DIR invite you@example.org administrator ws_xxxxxxxxxxxx
  python scripts/access_admin.py --access-dir DIR assign-project project_xxxxxxxxxxxx ws_xxxxxxxxxxxx
  python scripts/access_admin.py --access-dir DIR users | sessions | workspaces
  python scripts/access_admin.py --access-dir DIR revoke-user user_xxxxxxxxxxxx
  python scripts/access_admin.py --access-dir DIR verify-audit
  python scripts/access_admin.py --access-dir DIR retention

This script changes local files only; it starts no server and deploys nothing.
"""
from __future__ import annotations
import argparse, json, os, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from sycophancy_search.access_control import AccessControl, apply_retention  # noqa: E402

def main(argv=None) -> int:
    parser=argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--access-dir",default=os.getenv("FORMIDABLE_ACCESS_DIR",""),help="defaults to FORMIDABLE_ACCESS_DIR")
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("create-workspace").add_argument("name")
    invite=sub.add_parser("invite"); invite.add_argument("email"); invite.add_argument("role"); invite.add_argument("workspace_id")
    assign=sub.add_parser("assign-project"); assign.add_argument("project_id"); assign.add_argument("workspace_id")
    for name in ("users","sessions","workspaces","verify-audit","retention"): sub.add_parser(name)
    sub.add_parser("revoke-user").add_argument("user_id")
    args=parser.parse_args(argv)
    if not args.access_dir:
        parser.error("set --access-dir or FORMIDABLE_ACCESS_DIR")
    access=AccessControl.from_directory(args.access_dir)
    actor={"actor":"host-cli","role":"administrator"}
    if args.command=="create-workspace":
        row=access.accounts.create_workspace(args.name,created_by="host-cli")
        access.audit.record("admin.change",detail={"action":"workspace_create","workspace":row["id"]},**actor)
        print(json.dumps(row,indent=2))
    elif args.command=="invite":
        token,row=access.accounts.create_invite(args.email,args.role,args.workspace_id,created_by="host-cli")
        access.audit.record("auth.invite_created",detail={"invite_id":row["id"],"role":row["role"],"invite_workspace":args.workspace_id},**actor)
        print(json.dumps(row,indent=2))
        print(f"\nInvitation code (shown once, send it privately): {token}")
    elif args.command=="assign-project":
        access.registry.assign("project",args.project_id,args.workspace_id)
        access.audit.record("admin.change",detail={"action":"assign_project","project":args.project_id,"workspace":args.workspace_id},**actor)
        print(f"{args.project_id} -> {args.workspace_id}")
    elif args.command=="users": print(json.dumps(access.accounts.list_users(),indent=2))
    elif args.command=="sessions": print(json.dumps(access.accounts.list_sessions(),indent=2))
    elif args.command=="workspaces": print(json.dumps(access.accounts.list_workspaces(),indent=2))
    elif args.command=="revoke-user":
        count=access.accounts.revoke_user_sessions(args.user_id,reason="revoked_by:host-cli")
        access.audit.record("auth.session_revoked",detail={"user_id":args.user_id,"count":count},**actor)
        print(f"Revoked {count} session(s).")
    elif args.command=="verify-audit":
        result=access.audit.verify(); print(json.dumps(result,indent=2))
        return 0 if result["ok"] else 1
    elif args.command=="retention":
        result=apply_retention(access.accounts,access.audit)
        access.audit.record("retention.apply",detail=result,**actor); print(json.dumps(result,indent=2))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
