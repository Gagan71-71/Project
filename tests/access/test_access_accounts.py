"""Invitation-only accounts and sessions (authentication)."""
from __future__ import annotations

from datetime import timedelta

import pytest

from sycophancy_search.access_control import AccessDenied, AuthenticationRequired, LimitExceeded

from conftest import PASS, make_user


@pytest.fixture
def ws(access):
    return access.accounts.create_workspace("Alpha lab")["id"]


def test_invite_token_is_stored_only_as_a_hash(access, ws):
    token, invite = access.accounts.create_invite("a@x.example", "tester", ws, created_by="admin")
    raw = access.accounts.path.read_text(encoding="utf-8")
    assert token not in raw and "token_hash" in raw
    assert "token_hash" not in invite and token not in str(access.accounts.list_invites())


def test_invite_is_single_use(access, ws):
    token, _ = access.accounts.create_invite("a@x.example", "tester", ws, created_by="admin")
    access.accounts.redeem_invite(token, "a@x.example", PASS)
    with pytest.raises(AuthenticationRequired):
        access.accounts.redeem_invite(token, "a@x.example", PASS)


def test_expired_invite_is_refused(access, ws, clock):
    token, _ = access.accounts.create_invite("a@x.example", "tester", ws, created_by="admin",
                                             ttl=timedelta(hours=1))
    clock.advance(hours=1, seconds=1)
    with pytest.raises(AuthenticationRequired):
        access.accounts.redeem_invite(token, "a@x.example", PASS)


def test_revoked_invite_and_wrong_email_are_refused(access, ws):
    token, invite = access.accounts.create_invite("a@x.example", "tester", ws, created_by="admin")
    with pytest.raises(AuthenticationRequired):
        access.accounts.redeem_invite(token, "someone-else@x.example", PASS)
    access.accounts.revoke_invite(invite["id"])
    with pytest.raises(AuthenticationRequired):
        access.accounts.redeem_invite(token, "a@x.example", PASS)
    with pytest.raises(AuthenticationRequired):
        access.accounts.redeem_invite("guessed-token", "a@x.example", PASS)


def test_invite_requires_known_role_and_active_workspace(access, ws):
    with pytest.raises(ValueError):
        access.accounts.create_invite("a@x.example", "superuser", ws, created_by="admin")
    with pytest.raises(ValueError):
        access.accounts.create_invite("a@x.example", "tester", "ws_000000000000", created_by="admin")


def test_uninvited_user_cannot_sign_in(access, ws):
    with pytest.raises(AuthenticationRequired) as caught:
        access.accounts.login("nobody@x.example", PASS)
    make_user(access, ws, "a@x.example", "tester")
    with pytest.raises(AuthenticationRequired) as wrong:
        access.accounts.login("a@x.example", "wrong passphrase!!")
    # Same public message for "no such account" and "wrong passphrase".
    assert caught.value.public_message == wrong.value.public_message


def test_passphrase_policy_and_hashing(access, ws):
    token, _ = access.accounts.create_invite("a@x.example", "tester", ws, created_by="admin")
    with pytest.raises(ValueError):
        access.accounts.redeem_invite(token, "a@x.example", "short")
    user = access.accounts.redeem_invite(token, "a@x.example", PASS)
    assert "password" not in user
    raw = access.accounts.path.read_text(encoding="utf-8")
    assert PASS not in raw and '"alg": "scrypt"' in raw


def test_failed_logins_lock_the_account(access, ws, clock):
    make_user(access, ws, "a@x.example", "tester")
    for _ in range(access.accounts.policy.max_failed_logins):
        with pytest.raises(AuthenticationRequired):
            access.accounts.login("a@x.example", "wrong passphrase!!")
    with pytest.raises(LimitExceeded):
        access.accounts.login("a@x.example", PASS)
    clock.advance(minutes=16)
    token, principal = access.accounts.login("a@x.example", PASS)
    assert principal.role == "tester" and token


def test_session_token_is_hashed_and_resolves(access, ws):
    make_user(access, ws, "a@x.example", "researcher")
    token, principal = access.accounts.login("a@x.example", PASS)
    assert token not in access.accounts.path.read_text(encoding="utf-8")
    resolved = access.accounts.authenticate(token)
    assert (resolved.user_id, resolved.role, resolved.workspace_id) == (principal.user_id, "researcher", ws)
    assert all("token_hash" not in row for row in access.accounts.list_sessions())


def test_session_absolute_expiry(access, ws, clock):
    make_user(access, ws, "a@x.example", "tester")
    token, _ = access.accounts.login("a@x.example", PASS)
    for _ in range(12):  # stay active so the idle timeout never fires
        clock.advance(minutes=59)
        access.accounts.authenticate(token)
    clock.advance(minutes=13)
    with pytest.raises(AuthenticationRequired):
        access.accounts.authenticate(token)


def test_session_idle_expiry(access, ws, clock):
    make_user(access, ws, "a@x.example", "tester")
    token, _ = access.accounts.login("a@x.example", PASS)
    clock.advance(minutes=61)
    with pytest.raises(AuthenticationRequired):
        access.accounts.authenticate(token)


def test_revoked_session_is_refused(access, ws):
    make_user(access, ws, "a@x.example", "tester")
    token, principal = access.accounts.login("a@x.example", PASS)
    other, _ = access.accounts.login("a@x.example", PASS)
    assert access.accounts.revoke_session(principal.session_id)
    with pytest.raises(AuthenticationRequired):
        access.accounts.authenticate(token)
    access.accounts.authenticate(other)  # only that session ended
    assert access.accounts.revoke_user_sessions(principal.user_id) == 1
    with pytest.raises(AuthenticationRequired):
        access.accounts.authenticate(other)


def test_disabled_user_is_denied_and_signed_out(access, ws):
    user = make_user(access, ws, "a@x.example", "tester")
    token, _ = access.accounts.login("a@x.example", PASS)
    access.accounts.set_user_status(user["id"], "disabled")
    with pytest.raises(AuthenticationRequired):
        access.accounts.authenticate(token)
    with pytest.raises(AuthenticationRequired):
        access.accounts.login("a@x.example", PASS)


def test_role_change_ends_existing_sessions(access, ws):
    user = make_user(access, ws, "a@x.example", "tester")
    token, _ = access.accounts.login("a@x.example", PASS)
    access.accounts.set_user_role(user["id"], "researcher")
    with pytest.raises(AuthenticationRequired):
        access.accounts.authenticate(token)
    assert access.accounts.login("a@x.example", PASS)[1].role == "researcher"


def test_login_to_unassigned_workspace_is_denied(access, ws):
    other = access.accounts.create_workspace("Beta lab")["id"]
    make_user(access, ws, "a@x.example", "tester")
    with pytest.raises(AccessDenied):
        access.accounts.login("a@x.example", PASS, workspace_id=other)


def test_second_invite_adds_membership_without_new_account(access, ws):
    other = access.accounts.create_workspace("Beta lab")["id"]
    first = make_user(access, ws, "a@x.example", "tester")
    token, _ = access.accounts.create_invite("a@x.example", "tester", other, created_by="admin")
    second = access.accounts.redeem_invite(token, "a@x.example", "any other passphrase")
    assert first["id"] == second["id"] and set(second["workspaces"]) == {ws, other}
    assert access.accounts.login("a@x.example", PASS, workspace_id=other)[1].workspace_id == other
