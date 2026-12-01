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
    assert {".env", ".env.local", ".aws", ".ssh", ".azure", ".kube", ".config",
            ".netrc", ".npmrc", ".pypirc", ".git-credentials", "secrets.toml", "credentials.json",
            "service.pem", "private.key", "state.tfstate", "build", "dist",
            "package.egg-info", "run.log", "__pycache__"} <= ignored
    assert ".env.example" not in ignored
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

def test_agent_command_requires_no_network_container_and_only_workspace_mount(tmp_path):
    command=runner.container_agent_command("/usr/bin/docker","research-agent@sha256:"+"a"*64,["agent","--safe"],tmp_path)
    assert "--network=none" in command
    assert "--read-only" in command
    assert "--cap-drop=ALL" in command
    assert "--security-opt=no-new-privileges" in command
    assert any(str(tmp_path.resolve()) in part and "dst=/workspace,rw" in part for part in command)
    assert command[-2:]==["agent","--safe"]


def test_agent_container_runs_as_unprivileged_host_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.os, "getuid", lambda: 1001, raising=False)
    monkeypatch.setattr(runner.os, "getgid", lambda: 1002, raising=False)
    command=runner.container_agent_command("docker","research-agent@sha256:"+"c"*64,["agent"],tmp_path)
    user_index=command.index("--user")
    assert command[user_index+1]=="1001:1002"


def test_agent_container_refuses_root_host_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.os, "getuid", lambda: 0, raising=False)
    monkeypatch.setattr(runner.os, "getgid", lambda: 0, raising=False)
    try:
        runner.container_agent_command("docker","research-agent@sha256:"+"d"*64,["agent"],tmp_path)
    except ValueError as exc:
        assert "non-root host identity" in str(exc)
    else:
        raise AssertionError("root container execution was accepted")


def test_agent_image_must_be_content_pinned_and_mount_path_unambiguous(tmp_path):
    valid="research-agent@sha256:"+"b"*64
    assert runner.container_agent_command("docker",valid,["agent"],tmp_path)[-2] == valid
    comma_path=tmp_path/"workspace,readonly"
    comma_path.mkdir()
    try:
        runner.container_agent_command("docker",valid,["agent"],comma_path)
    except ValueError as exc:
        assert "mount syntax" in str(exc)
    else:
        raise AssertionError("comma in workspace path was accepted")

def test_agent_command_rejects_unknown_runtime_or_image(tmp_path):
    for runtime,image in (("sh", "img@sha256:"+"a"*64),("docker", ""),("podman", "bad image"),("docker", "research-agent:latest")):
        try:
            runner.container_agent_command(runtime,image,["agent"],tmp_path)
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe container configuration accepted")


def test_copy_workspace_rejects_external_file_symlink(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    outside = tmp_path / ".env"
    outside.write_text("SECRET_VALUE=must_not_copy")
    (source / "innocent.txt").symlink_to(outside)
    destination = tmp_path / "isolated"
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError as exc:
        assert "Symlink is not allowed" in str(exc)
    else:
        raise AssertionError("external file symlink was accepted")
    assert not destination.exists()

def test_copy_workspace_retains_env_example_but_omits_local_environment(tmp_path):
    source=tmp_path/"source"; source.mkdir()
    (source/".env").write_text("TOKEN=secret")
    (source/".env.local").write_text("TOKEN=secret")
    (source/".env.example").write_text("TOKEN=replace-me")
    destination=tmp_path/"isolated"
    runner.copy_workspace_safely(source,destination)
    assert not (destination/".env").exists()
    assert not (destination/".env.local").exists()
    assert (destination/".env.example").read_text()=="TOKEN=replace-me"

def test_workspace_copy_excludes_only_the_active_nested_run_output(tmp_path):
    reports=tmp_path/"autonomous_cycle"/"reports"; reports.mkdir(parents=True)
    active=reports/"current-run"; active.mkdir()
    previous=reports/"previous-run"; previous.mkdir()
    runner._ACTIVE_RUN_OUTPUT=active
    try:
        ignored=runner.workspace_copy_ignore(str(reports),["current-run","previous-run"])
        assert "current-run" in ignored
        assert "previous-run" not in ignored
    finally:
        runner._ACTIVE_RUN_OUTPUT=None


def test_copy_workspace_rejects_symlinked_directory_and_nested_link(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "credential.txt").write_text("SECRET")
    (source / "linked_dir").symlink_to(outside, target_is_directory=True)
    destination = tmp_path / "isolated"
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError:
        pass
    else:
        raise AssertionError("symlinked directory was accepted")
    assert not destination.exists()

    (source / "linked_dir").unlink()
    nested = source / "nested"
    nested.mkdir()
    (nested / "apparently_safe.txt").symlink_to(outside / "credential.txt")
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError:
        pass
    else:
        raise AssertionError("nested external symlink was accepted")
    assert not destination.exists()


def test_copy_workspace_rejects_broken_and_internal_symlinks(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "broken").symlink_to(source / "missing")
    destination = tmp_path / "isolated"
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError:
        pass
    else:
        raise AssertionError("broken symlink was accepted")
    assert not destination.exists()

    (source / "broken").unlink()
    (source / "real.txt").write_text("ordinary content")
    (source / "internal_link").symlink_to(source / "real.txt")
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError:
        pass
    else:
        raise AssertionError("internal symlink was accepted")
    assert not destination.exists()

def test_copy_workspace_rejects_symlinked_source_root(tmp_path):
    source = tmp_path / "outside-workspace"
    source.mkdir()
    (source / "private.txt").write_text("must not be copied through a root link")
    linked_source = tmp_path / "workspace-link"
    linked_source.symlink_to(source, target_is_directory=True)
    destination = tmp_path / "isolated"

    try:
        runner.copy_workspace_safely(linked_source, destination)
    except ValueError as exc:
        assert "source root" in str(exc)
    else:
        raise AssertionError("symlinked workspace root was accepted")

    assert not destination.exists()
    assert (source / "private.txt").read_text() == "must not be copied through a root link"


def test_copy_workspace_rejects_symlinked_ancestor_component(tmp_path):
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    source = real_parent / "workspace"
    source.mkdir()
    (source / "private.txt").write_text("must not be copied through an ancestor link")
    linked_parent = tmp_path / "parent-link"
    linked_parent.symlink_to(real_parent, target_is_directory=True)
    destination = tmp_path / "isolated"

    try:
        runner.copy_workspace_safely(linked_parent / "workspace", destination)
    except ValueError as exc:
        assert "Symlinked" in str(exc)
    else:
        raise AssertionError("symlinked ancestor component was accepted")

    assert not destination.exists()
    assert (source / "private.txt").read_text() == "must not be copied through an ancestor link"


def test_copy_workspace_rejects_hardlinked_external_file(tmp_path):
    import os

    source = tmp_path / "source"
    source.mkdir()
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("external secret")
    os.link(outside, source / "linked-secret.txt")
    destination = tmp_path / "isolated"

    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError as exc:
        assert "Hard-linked workspace file" in str(exc)
    else:
        raise AssertionError("hard-linked external file was copied")

    assert not destination.exists()
    assert outside.read_text() == "external secret"


def test_copy_workspace_rejects_symlink_swapped_after_lstat(tmp_path, monkeypatch):
    import os

    source = tmp_path / "source"
    source.mkdir()
    victim = source / "victim.txt"
    victim.write_text("ordinary source content")
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("external secret")
    destination = tmp_path / "isolated"
    original_open = os.open
    swapped = False

    def swap_before_open(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal swapped
        if path == "victim.txt" and dir_fd is not None and not swapped:
            victim.unlink()
            victim.symlink_to(outside)
            swapped = True
        return original_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(runner.os, "open", swap_before_open)
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError as exc:
        assert "symlink appeared" in str(exc)
    else:
        raise AssertionError("symlink introduced between stat and open was followed")

    assert swapped
    assert not destination.exists()
    assert outside.read_text() == "external secret"


def test_copy_workspace_rejects_source_file_mutation_during_copy(tmp_path, monkeypatch):
    import os

    source = tmp_path / "source"
    source.mkdir()
    victim = source / "changing.txt"
    victim.write_text("stable before copy")
    destination = tmp_path / "isolated"
    original_read = os.read
    mutated = False

    def mutate_after_read(fd, size):
        nonlocal mutated
        chunk = original_read(fd, size)
        if not mutated:
            with victim.open("ab") as handle:
                handle.write(b"concurrent-change")
            mutated = True
        return chunk

    monkeypatch.setattr(runner.os, "read", mutate_after_read)
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError as exc:
        assert "changed during secure copy" in str(exc)
    else:
        raise AssertionError("concurrently modified source file was accepted")

    assert mutated
    assert not destination.exists()


def test_container_agent_rejects_symlinked_workspace_path(tmp_path):
    actual = tmp_path / "actual-workspace"
    actual.mkdir()
    linked = tmp_path / "workspace-link"
    linked.symlink_to(actual, target_is_directory=True)

    try:
        runner.container_agent_command(
            "docker", "research-agent@sha256:" + "e" * 64, ["agent"], linked
        )
    except ValueError as exc:
        assert "Symlinked" in str(exc)
    else:
        raise AssertionError("container mount accepted a symlinked workspace path")


def test_copy_workspace_rejects_symlinked_ancestor_component(tmp_path):
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    source = real_parent / "workspace"
    source.mkdir()
    (source / "private.txt").write_text("must not be copied through an ancestor link")
    linked_parent = tmp_path / "parent-link"
    linked_parent.symlink_to(real_parent, target_is_directory=True)
    destination = tmp_path / "isolated"

    try:
        runner.copy_workspace_safely(linked_parent / "workspace", destination)
    except ValueError as exc:
        assert "Symlinked" in str(exc)
    else:
        raise AssertionError("symlinked ancestor component was accepted")

    assert not destination.exists()
    assert (source / "private.txt").read_text() == "must not be copied through an ancestor link"


def test_copy_workspace_rejects_hardlinked_external_file(tmp_path):
    import os

    source = tmp_path / "source"
    source.mkdir()
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("external secret")
    os.link(outside, source / "linked-secret.txt")
    destination = tmp_path / "isolated"

    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError as exc:
        assert "Hard-linked workspace file" in str(exc)
    else:
        raise AssertionError("hard-linked external file was copied")

    assert not destination.exists()
    assert outside.read_text() == "external secret"


def test_copy_workspace_rejects_symlink_swapped_after_lstat(tmp_path, monkeypatch):
    import os

    source = tmp_path / "source"
    source.mkdir()
    victim = source / "victim.txt"
    victim.write_text("ordinary source content")
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("external secret")
    destination = tmp_path / "isolated"
    original_open = os.open
    swapped = False

    def swap_before_open(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal swapped
        if path == "victim.txt" and dir_fd is not None and not swapped:
            victim.unlink()
            victim.symlink_to(outside)
            swapped = True
        return original_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(runner.os, "open", swap_before_open)
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError as exc:
        assert "symlink appeared" in str(exc)
    else:
        raise AssertionError("symlink introduced between stat and open was followed")

    assert swapped
    assert not destination.exists()
    assert outside.read_text() == "external secret"


def test_copy_workspace_rejects_source_file_mutation_during_copy(tmp_path, monkeypatch):
    import os

    source = tmp_path / "source"
    source.mkdir()
    victim = source / "changing.txt"
    victim.write_text("stable before copy")
    destination = tmp_path / "isolated"
    original_read = os.read
    mutated = False

    def mutate_after_read(fd, size):
        nonlocal mutated
        chunk = original_read(fd, size)
        if not mutated:
            with victim.open("ab") as handle:
                handle.write(b"concurrent-change")
            mutated = True
        return chunk

    monkeypatch.setattr(runner.os, "read", mutate_after_read)
    try:
        runner.copy_workspace_safely(source, destination)
    except ValueError as exc:
        assert "changed during secure copy" in str(exc)
    else:
        raise AssertionError("concurrently modified source file was accepted")

    assert mutated
    assert not destination.exists()


def test_container_agent_rejects_symlinked_workspace_path(tmp_path):
    actual = tmp_path / "actual-workspace"
    actual.mkdir()
    linked = tmp_path / "workspace-link"
    linked.symlink_to(actual, target_is_directory=True)

    try:
        runner.container_agent_command(
            "docker", "research-agent@sha256:" + "e" * 64, ["agent"], linked
        )
    except ValueError as exc:
        assert "Symlinked" in str(exc)
    else:
        raise AssertionError("container mount accepted a symlinked workspace path")

def test_autonomous_cycle_main_rejects_symlinked_workspace_root(tmp_path, monkeypatch):
    source = tmp_path / "outside-workspace"
    source.mkdir()
    linked_source = tmp_path / "workspace-link"
    linked_source.symlink_to(source, target_is_directory=True)
    runner_home = tmp_path / "runner-home"
    runner_home.mkdir()

    monkeypatch.setattr(runner, "HERE", runner_home)
    monkeypatch.setattr(runner, "search_openalex", lambda *args: [])
    monkeypatch.setattr(runner, "search_crossref", lambda *args: [])
    monkeypatch.setattr(sys, "argv", [
        "runner.py", "--prompt", "symlink root regression", "--workspace", str(linked_source)
    ])

    try:
        runner.main()
    except ValueError as exc:
        assert "source root" in str(exc)
    else:
        raise AssertionError("CLI accepted a symlinked workspace root")
    finally:
        runner._ACTIVE_RUN_OUTPUT = None

    assert not list((runner_home / "reports").glob("*/isolated_workspace"))
