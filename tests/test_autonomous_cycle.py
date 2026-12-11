import json, subprocess, sys
from pathlib import Path
import importlib.util

ROOT=Path(__file__).resolve().parents[1]
RUNNER=ROOT/"autonomous_cycle"/"runner.py"
SPEC=importlib.util.spec_from_file_location("autonomous_cycle_runner",RUNNER)
runner=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)

def test_cycle_requires_prompt():
    p=subprocess.run([sys.executable,str(RUNNER)],capture_output=True,text=True)
    assert p.returncode != 0

def test_cycle_config_disables_unsafe_publication():
    cfg=json.loads((ROOT/"autonomous_cycle"/"config.json").read_text())
    assert cfg["allow_auto_merge"] is False
    assert cfg["allow_auto_public_publish"] is False
    assert cfg["release_mode"] == "local_candidate"

def test_cycle_has_explicit_human_approval_boundary():
    doc=(ROOT/"autonomous_cycle"/"README.md").read_text()
    assert "Public deployment" in doc
    assert "isolated workspace" in doc

def test_isolated_copy_excludes_secrets_credentials_and_generated_builds():
    names={".env", ".env.local", ".env.example", ".aws", ".ssh", ".azure", ".kube", ".config",
           ".netrc", ".npmrc", ".pypirc", ".git-credentials", "secrets.toml", "credentials.json",
           "service.pem", "private.key", "state.tfstate", "build", "dist", "package.egg-info",
           "run.log", "__pycache__", "data", "benchmark", "tests"}
    ignored=runner.workspace_copy_ignore("/workspace",names)
    assert {".env", ".env.local", ".env.example", ".aws", ".ssh", ".azure", ".kube", ".config",
            ".netrc", ".npmrc", ".pypirc", ".git-credentials", "secrets.toml", "credentials.json",
            "service.pem", "private.key", "state.tfstate", "build", "dist",
            "package.egg-info", "run.log", "__pycache__"} <= ignored
    assert not ({"data", "benchmark", "tests"} & ignored)

def test_child_environment_does_not_inherit_credentials_or_host_home():
    env=runner.safe_subprocess_env(Path("/isolated/workspace"),{
        "PATH":"/usr/bin", "HOME":"/Users/private", "OPENAI_API_KEY":"do-not-copy",
        "AWS_SECRET_ACCESS_KEY":"do-not-copy", "RESEARCH_API_TOKEN":"do-not-copy",
        "USERPROFILE":"C:\\Users\\private", "LANG":"C.UTF-8",
    })
    assert env["PATH"]=="/usr/bin"
    assert env["HOME"]=="/isolated/workspace"
    assert env["USERPROFILE"]=="/isolated/workspace"
    assert env["LANG"]=="C.UTF-8"
    assert not ({"OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "RESEARCH_API_TOKEN"} & env.keys())

def test_agent_command_is_argument_parsed_without_shell_semantics():
    assert runner.parse_agent_command('agent --workspace "two words"')==["agent","--workspace","two words"]
    assert runner.parse_agent_command("agent --literal 'a | b'")==["agent","--literal","a | b"]
    try:
        runner.parse_agent_command("   ")
    except ValueError:
        pass
    else:
        raise AssertionError("empty agent command accepted")
