"""ChatGPT "Send to Project" intake: authentication, validation, replay, secrets, idempotency."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import cloud_supervisor as queue  # noqa: E402
from autonomous_control import prompt_intake as intake  # noqa: E402
from autonomous_control.engineering_pipeline import main as pipeline  # noqa: E402

NOW = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)
REPO = "Gagan71-71/Project"


def payload(**over):
    data = {"schema": intake.SUBMISSION_SCHEMA, "submission_id": "chatgpt-0001-abcd",
            "submitted_at": "2026-12-16T02:55:00Z", "source": "chatgpt-action",
            "title": "Add a docs page", "prompt": "Write a short page explaining the search CLI.",
            "acceptance_criteria": ["docs/cli.md exists"], "base_branch": "main", "mode": "engineering"}
    data.update(over)
    return data


def issue(body_payload=None, *, login="gagan", association="OWNER", user_type="User", number=7,
          title="[project-task] Add a docs page", body=None, created="2026-12-16T02:56:00Z"):
    if body is None:
        body = ("From ChatGPT\n\n```project-submission\n" + json.dumps(body_payload or payload()) + "\n```\n")
    return {"number": number, "title": title, "body": body, "created_at": created,
            "html_url": f"https://github.com/{REPO}/issues/{number}",
            "author_association": association, "user": {"login": login, "type": user_type}}


def parse(i, **kw):
    return intake.parse_issue(i, allowed_logins={"gagan"}, repository=REPO, now=kw.get("now", NOW))


def code_of(i, **kw):
    with pytest.raises(intake.IntakeRejected) as exc:
        parse(i, **kw)
    return exc.value.code


def test_valid_submission_preserves_identity_and_hashes():
    s = parse(issue())
    assert s["submission_id"] == "chatgpt-0001-abcd"
    assert s["submitted_at"] == "2026-12-16T02:55:00Z" and s["source"] == "chatgpt-action"
    assert len(s["content_sha256"]) == 64 and len(s["idempotency_key"]) == 64
    assert s["intake"] == {"issue_number": 7, "issue_url": f"https://github.com/{REPO}/issues/7",
                           "submitted_by": "gagan", "repository": REPO}


def test_only_allowlisted_owner_or_collaborator_users_are_accepted():
    assert code_of(issue(login="stranger")) == "unauthorized"
    assert code_of(issue(association="NONE")) == "unauthorized"
    assert code_of(issue(association="CONTRIBUTOR")) == "unauthorized"
    assert code_of(issue(user_type="Bot")) == "unauthorized"
    assert parse(issue(login="Gagan", association="COLLABORATOR"))["intake"]["submitted_by"] == "Gagan"


def test_non_submission_and_pull_requests_are_ignored():
    assert code_of(issue(title="Bug: something")) == "not_a_submission"
    pr = issue(); pr["pull_request"] = {"url": "x"}
    assert code_of(pr) == "invalid_event"


@pytest.mark.parametrize("over,code", [
    ({"schema": "other/v1"}, "invalid_body"),
    ({"submission_id": "short"}, "invalid_field"),
    ({"submission_id": "bad id with spaces"}, "invalid_field"),
    ({"base_branch": "release"}, "invalid_field"),
    ({"mode": "shell"}, "invalid_field"),
    ({"source": "scraper"}, "invalid_field"),
    ({"unexpected": 1}, "invalid_body"),
    ({"acceptance_criteria": ["x"] * 21}, "invalid_field"),
    ({"prompt": "x" * 20_001}, "too_large"),
    ({"prompt": ""}, "invalid_field"),
    ({"context": [{"label": "a", "content": "b", "extra": 1}]}, "invalid_field"),
])
def test_schema_and_field_validation(over, code):
    assert code_of(issue(payload(**over))) == code


def test_body_needs_exactly_one_json_block():
    assert code_of(issue(body="no block here")) == "invalid_body"
    two = "```project-submission\n{}\n```\n```project-submission\n{}\n```"
    assert code_of(issue(body=two)) == "invalid_body"
    assert code_of(issue(body="```project-submission\nnot json\n```")) == "invalid_body"
    assert code_of(issue(body="x" * 70_000)) == "too_large"


def test_replay_window_rejects_old_and_future_submissions():
    old = payload(submitted_at="2026-12-14T00:00:00Z")
    assert code_of(issue(old)) == "replay_window"
    future = payload(submitted_at="2026-12-16T05:00:00Z")
    assert code_of(issue(future)) == "replay_window"
    # Reprocessing an old issue later is anchored on the issue's creation time, within bounds.
    assert parse(issue(), now=NOW + timedelta(hours=3))["submission_id"]
    assert code_of(issue(), now=NOW + timedelta(days=3)) == "replay_window"


def test_missing_submitted_at_uses_githubs_issue_timestamp():
    data = payload(); del data["submitted_at"]
    assert parse(issue(data))["submitted_at"] == "2026-12-16T02:56:00Z"
    assert code_of(issue(data, created="2026-12-10T00:00:00Z")) == "replay_window"


@pytest.mark.parametrize("secret", [
    "ghp_" + "a1B2" * 9,
    "github_pat_" + "A1b2C3d4E5" * 6,
    "sk-ant-oat01-" + "x9Y8" * 10,
    "AKIA" + "ABCDEFGHIJKLMNOP",
    "-----BEGIN OPENSSH " + "PRIVATE KEY-----",
    "password = Sup3rSecretValue1234",
])
def test_credentials_are_rejected_and_never_echoed(secret):
    with pytest.raises(intake.IntakeRejected) as exc:
        parse(issue(payload(prompt=f"use this {secret} please")))
    assert exc.value.code == "credential_detected"
    assert secret not in str(exc.value)
    assert secret not in intake.redact_credentials(f"x {secret} y")


def test_ordinary_code_words_are_not_mistaken_for_credentials():
    s = parse(issue(payload(prompt="token = parse_token(value); password_field = form.get('password')")))
    assert s["prompt"].startswith("token =")


def test_control_characters_are_stripped_and_text_normalised():
    s = parse(issue(payload(prompt="Hello\x00\x07 woŕld")))
    assert "\x00" not in s["prompt"] and "\x07" not in s["prompt"]


def test_classification_uses_whole_words():
    base = {"context": [], "mode": "engineering"}
    assert intake.classify({**base, "title": "Fix the author name", "prompt": "in README"})["risk"] == "low"
    assert intake.classify({**base, "title": "x", "prompt": "change the OAuth token flow"})["risk"] == "high"
    assert intake.classify({**base, "title": "x", "prompt": "add an API endpoint"})["risk"] == "medium"
    assert intake.classify({**base, "title": "x", "prompt": "anything", "mode": "synthetic_e2e"})["risk"] == "low"


def test_acceptance_criteria_always_include_repository_gates():
    criteria = intake.derive_acceptance_criteria(parse(issue()))
    assert criteria[0] == "docs/cli.md exists"
    assert any("full pytest regression" in c for c in criteria)
    assert any("exact PR head SHA" in c for c in criteria)


def test_rendered_body_round_trips():
    s = parse(issue())
    again = parse(issue(body=intake.submission_body(s)))
    assert again["content_sha256"] == s["content_sha256"]


def _state(tmp_path):
    path = tmp_path / "queue.json"
    queue.save(path, queue.initial_state({"schema_version": 1, "queue_id": "t", "tasks": []}))
    return path


def _run_intake(tmp_path, state, i):
    ev = tmp_path / "event.json"; ev.write_text(json.dumps({"issue": i}))
    out = tmp_path / "decision.json"
    assert pipeline(["intake", "--event-file", str(ev), "--state", str(state), "--repository", REPO,
                     "--allowed-logins", "gagan,other", "--output", str(out), "--state-dry-run"]) == 0
    return json.loads(out.read_text())


def test_intake_cli_is_idempotent_and_deduplicates(tmp_path):
    state = _state(tmp_path)
    fresh = issue(created=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  body_payload=payload(submitted_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    first = _run_intake(tmp_path, state, fresh)
    assert first["accepted"] and first["code"] == "enqueued" and first["task_id"].startswith("ENG-")
    again = _run_intake(tmp_path, state, fresh)          # webhook redelivery / workflow re-run
    assert again["code"] == "duplicate" and again["task_id"] == first["task_id"]
    other_id = json.loads(json.dumps(fresh)); other_id["number"] = 8
    body = json.loads(fresh["body"].split("```project-submission\n")[1].split("\n```")[0])
    body["submission_id"] = "chatgpt-0002-efgh"
    other_id["body"] = "```project-submission\n" + json.dumps(body) + "\n```"
    dup = _run_intake(tmp_path, state, other_id)        # same request sent twice from ChatGPT
    assert dup["code"] == "duplicate" and dup["task_id"] == first["task_id"]
    tasks = [t for t in queue.load(state)["tasks"] if t["kind"] == queue.ENGINEERING_KIND]
    assert len(tasks) == 1


def test_intake_cli_records_rejections_without_queueing(tmp_path):
    state = _state(tmp_path)
    d = _run_intake(tmp_path, state, issue(login="stranger"))
    assert d == {"accepted": False, "code": "unauthorized", "issue_number": 7,
                 "message": d["message"], "redact": False}
    assert queue.load(state)["tasks"] == []


def test_task_records_hold_no_credentials_or_personal_metadata(tmp_path):
    state = _state(tmp_path)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _run_intake(tmp_path, state, issue(payload(submitted_at=now), created=now))
    task = queue.load(state)["tasks"][0]
    text = json.dumps(task)
    assert intake.find_credentials([text]) == []
    assert set(task["submission"]) == {"submission_id", "source", "submitted_at", "content_sha256",
                                       "mode", "issue_number", "issue_url", "submitted_by"}
