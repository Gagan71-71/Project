"""Streamlit app in invitation mode: sign-in gate, role-filtered navigation, no secrets rendered.

Local single-user mode (no FORMIDABLE_ACCESS_DIR) is covered unchanged by
tests/test_streamlit_navigation.py.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sycophancy_search.access_control import AccessStore, find_secret_leaks

PASS = "correct horse battery staple"
ROOT = Path(__file__).resolve().parents[2]
# Page ids in grouped navigation order (Start, Evidence & Analysis, Plan & Write, Workspace).
ALL_PAGES = ("Projects", "New Research", "Research Facets", "Access & Evidence", "Evidence Lab", "Scientific Assurance",
             "Systematic Review", "Research Map", "Write", "Chats", "Settings", "Access Admin")
SECRETS = {"RESEARCH_LLM_API_KEY": "sk-test-app-secret-abcdefghijklmnop",
           "RESEARCH_LLM_ENDPOINT": "https://gateway.internal-lab.example/v1",
           "SYCO_PUBLIC_EGRESS_PROXY": "http://squid.internal-lab.example:3128",
           "SYCO_LOCAL_VERIFIER_URL": "http://127.0.0.1:11434/v1"}


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    app_copy = tmp_path / "app.py"
    shutil.copy2(ROOT / "app.py", app_copy)
    shutil.copytree(ROOT / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    access_dir = tmp_path / "access"
    monkeypatch.setenv("FORMIDABLE_ACCESS_DIR", str(access_dir))
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("RESEARCH_LLM_MODEL", "llama-3.1-70b-instruct-q4")
    accounts = AccessStore(access_dir)
    ws = accounts.create_workspace("Alpha lab")["id"]
    for role in ("tester", "researcher", "operator", "administrator"):
        token, _ = accounts.create_invite(f"{role}@alpha.example", role, ws, created_by="test")
        accounts.redeem_invite(token, f"{role}@alpha.example", PASS)
    return app_copy, accounts


def _run(app_copy):
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(app_copy)).run(timeout=60)


def _sign_in(app, email, passphrase=PASS):
    app.text_input(key="access_email").input(email)
    app.text_input(key="access_passphrase").input(passphrase)
    next(b for b in app.button if b.label == "Sign in").click()
    return app.run(timeout=60)


def _nav(app):
    # Page ids come from the stable button keys; button labels are display names.
    return [b.key[len("nav_"):] for b in app.sidebar.button if (b.key or "").startswith("nav_")]


def _rendered(app):
    """Every rendered element's protobuf as text (labels, values, captions, tables)."""
    out = []

    def walk(node):
        proto = getattr(node, "proto", None)
        if proto is not None:
            out.append(str(proto))
        for child in getattr(node, "children", {}).values():
            walk(child)
    walk(app._tree)
    text = "\n".join(out)
    assert text, "nothing rendered; the scan would be vacuous"
    return text


def test_unauthenticated_visitor_sees_only_sign_in(app_env):
    app_copy, _ = app_env
    app = _run(app_copy)
    assert not app.exception
    assert _nav(app) == [] and any(b.label == "Sign in" for b in app.button)
    rendered = _rendered(app)
    assert "Alpha" not in rendered and "Invitation code" in rendered


def test_wrong_passphrase_is_refused(app_env):
    app_copy, _ = app_env
    app = _sign_in(_run(app_copy), "tester@alpha.example", "wrong passphrase!!")
    assert _nav(app) == [] and app.error and "not correct" in app.error[0].value


# Sidebar entries per role. The evidence tools open from papers, Research Map and Write
# are the two views of "Plan & Write", and Source Tools ("Research Facets") opens from
# New Research, so none of them is a sidebar entry; which of them a role may open is
# checked in test_pages_reached_from_the_work_follow_role_permissions.
@pytest.mark.parametrize("role,expected", [
    ("tester", ["New Research", "Plan & Write", "Projects", "Chats", "Plugins", "Trash"]),
    ("researcher", ["New Research", "Plan & Write", "Projects", "Chats", "Plugins", "Trash"]),
    ("operator", ["New Research", "Plan & Write", "Projects", "Chats", "Settings", "Plugins", "Trash", "Access Admin"]),
    ("administrator", ["New Research", "Plan & Write", "Projects", "Chats", "Settings", "Plugins", "Trash",
                       "Access Admin"]),
])
def test_navigation_is_filtered_by_role(app_env, role, expected):
    app_copy, _ = app_env
    app = _sign_in(_run(app_copy), f"{role}@alpha.example")
    assert not app.exception
    assert _nav(app) == expected


@pytest.mark.parametrize("role,allowed", [
    ("tester", {"Research Facets", "Access & Evidence", "Systematic Review", "Research Map", "Write"}),
    ("researcher", {"Research Facets", "Access & Evidence", "Evidence Lab", "Scientific Assurance",
                    "Systematic Review", "Research Map", "Write"}),
])
def test_pages_reached_from_the_work_follow_role_permissions(app_env, role, allowed):
    app_copy, _ = app_env
    app = _sign_in(_run(app_copy), f"{role}@alpha.example")
    for page in ("Research Facets", "Access & Evidence", "Evidence Lab", "Scientific Assurance",
                 "Systematic Review", "Research Map", "Write"):
        app.session_state["page"] = page
        app.run(timeout=60)
        assert not app.exception, (role, page)
        expected = page if page in allowed else "New Research"  # a forbidden page cannot be forced
        assert app.session_state["page"] == expected, (role, page)


def test_tester_cannot_force_a_hidden_page(app_env):
    app_copy, _ = app_env
    app = _sign_in(_run(app_copy), "tester@alpha.example")
    app.session_state["page"] = "Settings"
    app.run(timeout=60)
    assert app.session_state["page"] == "New Research"
    assert not any(t.value == "Settings" for t in app.title)


def test_every_visible_page_renders_without_secrets_for_each_role(app_env):
    app_copy, _ = app_env
    from sycophancy_search.access_control.roles import can_view_page
    for role in ("tester", "operator", "administrator"):
        app = _sign_in(_run(app_copy), f"{role}@alpha.example")
        # Every page the role may open, including those reached from papers rather than the sidebar.
        pages = [p for p in ALL_PAGES + ("Plan & Write", "Plugins", "Trash") if can_view_page(role, p)]
        assert set(_nav(app)) <= set(pages)
        for page in pages:
            app.session_state["page"] = page
            app.run(timeout=60)
            assert not app.exception, (role, page)
            assert app.session_state["page"] == page, (role, page)
            rendered = _rendered(app)
            assert f"Signed in as {role}@alpha.example" in rendered
            assert find_secret_leaks(rendered, env=SECRETS) == [], (role, page)
            if role == "tester":
                assert "llama-3.1-70b" not in rendered and "SYCO_LOCAL_VERIFIER_URL" not in rendered, page


def test_revoked_session_returns_to_sign_in(app_env):
    app_copy, accounts = app_env
    app = _sign_in(_run(app_copy), "tester@alpha.example")
    assert _nav(app)
    for session in accounts.list_sessions():
        accounts.revoke_session(session["id"])
    app.run(timeout=60)
    assert _nav(app) == [] and any("session has ended" in w.value for w in app.warning)


def test_sign_out_revokes_the_session(app_env):
    app_copy, accounts = app_env
    app = _sign_in(_run(app_copy), "tester@alpha.example")
    app.button(key="access_sign_out").click().run(timeout=60)
    assert _nav(app) == []
    assert all(s["revoked_at"] for s in accounts.list_sessions())


def test_invitation_redeem_form_creates_an_account(app_env):
    app_copy, accounts = app_env
    ws = accounts.list_workspaces()[0]["id"]
    token, _ = accounts.create_invite("new@alpha.example", "tester", ws, created_by="test")
    app = _run(app_copy)
    app.text_input(key="access_invite_token").input(token)
    app.text_input(key="access_invite_email").input("new@alpha.example")
    app.text_input(key="access_new_passphrase").input(PASS)
    app.text_input(key="access_confirm_passphrase").input(PASS)
    next(b for b in app.button if b.label == "Create account").click()
    app.run(timeout=60)
    assert app.success and "Account created" in app.success[0].value
    assert any(u["email"] == "new@alpha.example" for u in accounts.list_users())
    assert token not in _rendered(app)
