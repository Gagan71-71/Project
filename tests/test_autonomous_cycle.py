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
    names={".env", ".env.local", ".env.example", ".aws", ".ssh", ".azure", ".kube", ".config", ".docker",
           ".netrc", ".npmrc", ".pypirc", ".git-credentials", "secrets.toml", "credentials.json",
           "service.pem", "private.key", "state.tfstate", "build", "dist", "package.egg-info",
           "run.log", "__pycache__", "data", "benchmark", "tests"}
    ignored=runner.workspace_copy_ignore("/workspace",names)
    assert {".env", ".env.local", ".aws", ".ssh", ".azure", ".kube", ".config", ".docker",
            ".netrc", ".npmrc", ".pypirc", ".git-credentials", "secrets.toml", "credentials.json",
            "service.pem", "private.key", "state.tfstate", "build", "dist",
            "package.egg-info", "run.log", "__pycache__"} <= ignored
    assert ".env.example" not in ignored
    assert not ({"data", "benchmark", "tests"} & ignored)

def test_isolated_copy_excludes_docker_cli_credential_helpers(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    docker_config = source / ".docker"
    docker_config.mkdir()
    (docker_config / "config.json").write_text(json.dumps({"credsStore": "untrusted-helper"}))
    (source / "app.py").write_text("print(1)\\n")
    destination = tmp_path / "isolated"

    runner.copy_workspace_safely(source, destination)

    assert not (destination / ".docker").exists()
    assert (destination / "app.py").read_text() == "print(1)\\n"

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


def test_agent_container_never_pulls_image_during_agent_execution(tmp_path):
    image = "research-agent@sha256:" + "e" * 64
    command = runner.container_agent_command("docker", image, ["agent"], tmp_path)

    assert "--pull=never" in command
    assert command.index("--pull=never") < command.index(image)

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

    # The delegating wrapper preserves the host dir_fd capability. Keep the
    # platform capability probe aligned with the wrapped os.open used below.
    supported_dir_fd = set(os.supports_dir_fd)
    monkeypatch.setattr(runner.os, "open", swap_before_open)
    monkeypatch.setattr(runner.os, "supports_dir_fd", supported_dir_fd | {swap_before_open})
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
        active_fd = getattr(runner, "_ACTIVE_RUN_OUTPUT_FD", None)
        runner._ACTIVE_RUN_OUTPUT_FD = None
        runner._ACTIVE_RUN_OUTPUT = None
        if active_fd is not None:
            import os
            os.close(active_fd)

    assert not list((runner_home / "reports").glob("*/isolated_workspace"))

def test_partial_copy_cleanup_stays_anchored_when_destination_parent_path_is_replaced(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("safe")

    destination_parent = tmp_path / "destination-parent"
    destination_parent.mkdir()
    outside_parent = tmp_path / "outside-parent"
    outside_parent.mkdir()
    outside_destination = outside_parent / "isolated"
    outside_destination.mkdir()
    sentinel = outside_destination / "do-not-delete.txt"
    sentinel.write_text("outside data")

    moved_parent = tmp_path / "destination-parent-moved"

    def fail_after_replacing_parent(_source_fd, _destination_fd, _source_display):
        destination_parent.rename(moved_parent)
        destination_parent.symlink_to(outside_parent, target_is_directory=True)
        raise ValueError("injected copy failure after destination creation")

    monkeypatch.setattr(runner, "_copy_directory_fd", fail_after_replacing_parent)
    try:
        runner.copy_workspace_safely(source, destination_parent / "isolated")
    except ValueError as exc:
        assert "injected copy failure" in str(exc)
    else:
        raise AssertionError("injected workspace copy failure was not propagated")

    assert destination_parent.is_symlink()
    assert not (moved_parent / "isolated").exists()
    assert sentinel.read_text() == "outside data"



def test_timed_out_container_is_killed_and_cleanup_is_verified(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    output.mkdir()
    workspace = tmp_path / "workspace"
    (workspace / ".docker").mkdir(parents=True)
    (workspace / ".docker" / "config.json").write_text('{"credsStore":"untrusted-helper"}')
    container_id = "a" * 64
    control_file = []
    ps_calls = 0
    calls = []

    def assert_host_cli_home(kwargs):
        host_home = Path(kwargs["env"]["HOME"])
        assert control_file
        assert kwargs["cwd"] == str(host_home)
        assert host_home == Path("/dev/fd") / kwargs["cwd"].rsplit("/", 1)[1]
        control_fd = int(kwargs["cwd"].rsplit("/", 1)[1])
        assert control_fd in kwargs["pass_fds"]
        assert runner.stat.S_ISDIR(runner.os.fstat(control_fd).st_mode)
        assert host_home != workspace
        assert workspace not in host_home.parents
        assert "DOCKER_CONFIG" not in kwargs["env"]
        assert "XDG_CONFIG_HOME" not in kwargs["env"]
        assert "CONTAINERS_AUTH_FILE" not in kwargs["env"]
        assert "REGISTRY_AUTH_FILE" not in kwargs["env"]

    def fake_run(command, **kwargs):
        nonlocal ps_calls
        calls.append((command, kwargs))
        if command[1] == "run":
            cidfile = Path(command[command.index("--cidfile") + 1])
            assert cidfile == Path("container.id")
            control_dirs = list(output.glob(".container-control-*"))
            assert len(control_dirs) == 1
            cidfile = control_dirs[0] / cidfile
            control_file.append(cidfile)
            assert_host_cli_home(kwargs)
            assert command[command.index("--label") + 1].startswith("autonomous-cycle-")
            cidfile.write_text(container_id)
            raise subprocess.TimeoutExpired(command, kwargs["timeout"], output="partial agent output")
        if command[1] == "ps":
            assert_host_cli_home(kwargs)
            ps_calls += 1
            stdout = container_id + "\n" if ps_calls == 1 else ""
            return subprocess.CompletedProcess(command, 0, stdout=stdout)
        if command[1] == "kill":
            assert_host_cli_home(kwargs)
            assert command[-1] == container_id
            return subprocess.CompletedProcess(command, 0, stdout=container_id)
        raise AssertionError(f"Unexpected runtime command: {command}")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    result = runner.run_container_process(
        ["docker", "run", "--rm", "agent@sha256:" + "a" * 64],
        "docker",
        output,
        timeout=5,
        cwd=workspace,
        env={
            "PATH": "/usr/bin",
            "HOME": str(workspace),
            "DOCKER_CONFIG": str(workspace / ".docker"),
            "XDG_CONFIG_HOME": str(workspace / ".config"),
            "CONTAINERS_AUTH_FILE": str(workspace / "auth.json"),
        },
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    assert result.returncode == 124
    assert "no container with this invocation label remains" in result.stdout
    assert any(command[1] == "kill" for command, _ in calls)
    assert all(kwargs.get("shell") is False for _, kwargs in calls)
    assert control_file and not control_file[0].exists()
    assert list(output.glob(".container-control-*")) == []


def test_timed_out_container_is_discovered_by_label_without_cidfile(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    output.mkdir()
    container_id = "b" * 64
    ps_calls = 0

    def fake_run(command, **kwargs):
        nonlocal ps_calls
        if command[1] == "run":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        if command[1] == "ps":
            ps_calls += 1
            stdout = container_id + "\n" if ps_calls == 1 else ""
            return subprocess.CompletedProcess(command, 0, stdout=stdout)
        if command[1] == "kill":
            assert command[-1] == container_id
            return subprocess.CompletedProcess(command, 0, stdout=container_id)
        raise AssertionError(f"Unexpected runtime command: {command}")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    result = runner.run_container_process(
        ["podman", "run", "--rm", "agent@sha256:" + "b" * 64],
        "podman",
        output,
        timeout=1,
        cwd=tmp_path,
        env={"PATH": "/usr/bin"},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    assert result.returncode == 124
    assert ps_calls == 2
    assert list(output.glob(".container-control-*")) == []


def test_timed_out_container_cleanup_uncertainty_fails_closed_and_preserves_record(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    output.mkdir()
    container_id = "c" * 64
    ps_calls = 0

    def fake_run(command, **kwargs):
        nonlocal ps_calls
        if command[1] == "run":
            cidfile = Path(command[command.index("--cidfile") + 1])
            assert cidfile == Path("container.id")
            control_dirs = list(output.glob(".container-control-*"))
            assert len(control_dirs) == 1
            (control_dirs[0] / cidfile).write_text(container_id)
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        if command[1] == "ps":
            ps_calls += 1
            return subprocess.CompletedProcess(command, 0, stdout=container_id + "\n")
        if command[1] == "kill":
            return subprocess.CompletedProcess(command, 1, stdout="kill denied")
        raise AssertionError(f"Unexpected runtime command: {command}")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    result = runner.run_container_process(
        ["docker", "run", "--rm", "agent@sha256:" + "c" * 64],
        "docker",
        output,
        timeout=1,
        cwd=tmp_path,
        env={"PATH": "/usr/bin"},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    records = list(output.glob(".container-control-*/container.id"))
    assert result.returncode == 125
    assert "cleanup could not be confirmed" in result.stdout
    assert len(records) == 1
    assert records[0].read_text() == container_id
    records[0].unlink()
    records[0].parent.rmdir()


def test_timed_out_container_never_follows_replaced_cidfile_symlink(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    output.mkdir()
    container_id = "d" * 64
    outside = tmp_path / "outside-id.txt"
    outside.write_text("outside sentinel")
    ps_calls = 0

    def fake_run(command, **kwargs):
        nonlocal ps_calls
        if command[1] == "run":
            cidfile = Path(command[command.index("--cidfile") + 1])
            assert cidfile == Path("container.id")
            control_dirs = list(output.glob(".container-control-*"))
            assert len(control_dirs) == 1
            (control_dirs[0] / cidfile).symlink_to(outside)
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        if command[1] == "ps":
            ps_calls += 1
            stdout = container_id + "\n" if ps_calls == 1 else ""
            return subprocess.CompletedProcess(command, 0, stdout=stdout)
        if command[1] == "kill":
            assert command[-1] == container_id
            return subprocess.CompletedProcess(command, 0, stdout=container_id)
        raise AssertionError(f"Unexpected runtime command: {command}")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    result = runner.run_container_process(
        ["docker", "run", "--rm", "agent@sha256:" + "d" * 64],
        "docker",
        output,
        timeout=1,
        cwd=tmp_path,
        env={"PATH": "/usr/bin"},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    assert result.returncode == 124
    assert outside.read_text() == "outside sentinel"
    assert list(output.glob(".container-control-*")) == []


def test_timeout_does_not_kill_unlabelled_id_from_mutable_cidfile(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    output.mkdir()
    unrelated_id = "e" * 64
    ps_calls = 0
    killed = []

    def fake_run(command, **kwargs):
        nonlocal ps_calls
        if command[1] == "run":
            cidfile_name = command[command.index("--cidfile") + 1]
            control_dirs = list(output.glob(".container-control-*"))
            assert len(control_dirs) == 1
            (control_dirs[0] / cidfile_name).write_text(unrelated_id)
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        if command[1] == "ps":
            ps_calls += 1
            return subprocess.CompletedProcess(command, 0, stdout="")
        if command[1] == "kill":
            killed.append(command[-1])
            return subprocess.CompletedProcess(command, 0, stdout=command[-1])
        raise AssertionError(f"Unexpected runtime command: {command}")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    result = runner.run_container_process(
        ["docker", "run", "--rm", "agent@sha256:" + "e" * 64],
        "docker",
        output,
        timeout=1,
        cwd=tmp_path,
        env={"PATH": "/usr/bin"},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    assert result.returncode == 124
    assert ps_calls == 2
    assert killed == []
    assert list(output.glob(".container-control-*")) == []



def test_container_control_paths_remain_anchored_when_output_path_is_replaced(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    output.mkdir()
    moved = tmp_path / "reports-original"
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("outside sentinel")
    extra_fd = runner.os.open(str(sentinel), runner.os.O_RDONLY)
    observed = {}

    def fake_run(command, **kwargs):
        control_home = kwargs["cwd"]
        assert control_home.startswith("/dev/fd/")
        control_fd = int(control_home.rsplit("/", 1)[1])
        assert control_fd in kwargs["pass_fds"]
        assert extra_fd in kwargs["pass_fds"]
        assert kwargs["env"]["HOME"] == control_home
        assert kwargs["env"]["USERPROFILE"] == control_home
        descriptor_info = runner.os.fstat(control_fd)
        assert runner.stat.S_ISDIR(descriptor_info.st_mode)
        # macOS devfs does not guarantee stat(/dev/fd/N) has the same inode
        # tuple as fstat(N); the inherited descriptor remains the security anchor.
        if sys.platform != "darwin":
            path_info = runner.os.stat(control_home)
            assert (descriptor_info.st_dev, descriptor_info.st_ino) == (
                path_info.st_dev, path_info.st_ino
            )

        control_dirs = list(output.glob(".container-control-*"))
        assert len(control_dirs) == 1
        control_name = control_dirs[0].name
        cidfile = Path(command[command.index("--cidfile") + 1])
        assert cidfile == Path("container.id")

        output.rename(moved)
        output.symlink_to(outside, target_is_directory=True)
        (moved / control_name / cidfile).write_text("f" * 64)

        original_record = moved / control_name / "container.id"
        assert original_record.read_text() == "f" * 64
        assert not (outside / "container.id").exists()
        observed["control_name"] = control_name
        return subprocess.CompletedProcess(command, 0, stdout="completed")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    try:
        result = runner.run_container_process(
            ["docker", "run", "--rm", "agent@sha256:" + "f" * 64],
            "docker",
            output,
            timeout=1,
            cwd=tmp_path,
            env={"PATH": "/usr/bin"},
            pass_fds=(extra_fd,),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    finally:
        runner.os.close(extra_fd)

    assert result.returncode == 0
    assert observed["control_name"]
    assert sentinel.read_text() == "outside sentinel"
    assert not (outside / "container.id").exists()
    assert not (moved / observed["control_name"]).exists()

def _activate_test_run_output(output_path, output_fd):
    runner._ACTIVE_RUN_OUTPUT = output_path
    runner._ACTIVE_RUN_OUTPUT_FD = output_fd


def _close_test_run_output(output_fd):
    runner._ACTIVE_RUN_OUTPUT_FD = None
    runner._ACTIVE_RUN_OUTPUT = None
    import os
    os.close(output_fd)


def test_run_output_rejects_symlinked_reports_directory(tmp_path):
    base = tmp_path / "runner"
    base.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("outside data")
    (base / "reports").symlink_to(outside, target_is_directory=True)

    try:
        runner._create_run_output("run-1", base)
    except ValueError as exc:
        assert "reports path" in str(exc)
    else:
        raise AssertionError("symlinked reports directory was accepted")

    assert sentinel.read_text() == "outside data"
    assert not (outside / "run-1").exists()


def test_run_output_rejects_preexisting_symlinked_run_directory(tmp_path):
    base = tmp_path / "runner"
    reports = base / "reports"
    reports.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("outside data")
    (reports / "run-1").symlink_to(outside, target_is_directory=True)

    try:
        runner._create_run_output("run-1", base)
    except ValueError as exc:
        assert "already exists" in str(exc)
    else:
        raise AssertionError("pre-existing run-output symlink was reused")

    assert sentinel.read_text() == "outside data"


def test_run_artifact_write_remains_anchored_after_reports_path_replacement(tmp_path):
    base = tmp_path / "runner"
    base.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("outside data")
    output, output_fd = runner._create_run_output("run-1", base)
    moved_reports = base / "reports-original"
    try:
        (base / "reports").rename(moved_reports)
        (base / "reports").symlink_to(outside, target_is_directory=True)
        _activate_test_run_output(output, output_fd)
        runner.write_json(output / "summary.json", {"status": "safe"})
        assert json.loads((moved_reports / "run-1" / "summary.json").read_text()) == {"status": "safe"}
        assert not (outside / "summary.json").exists()
        assert sentinel.read_text() == "outside data"
    finally:
        _close_test_run_output(output_fd)


def test_run_artifact_writer_rejects_path_traversal(tmp_path):
    base = tmp_path / "runner"
    base.mkdir()
    output, output_fd = runner._create_run_output("run-1", base)
    try:
        _activate_test_run_output(output, output_fd)
        try:
            runner._write_run_output_text("../outside.txt", "unsafe")
        except ValueError as exc:
            assert "single safe filename" in str(exc)
        else:
            raise AssertionError("run artifact path traversal was accepted")
        assert not (base / "outside.txt").exists()
    finally:
        _close_test_run_output(output_fd)


def test_release_archive_rejects_agent_created_symlink_without_reading_target(tmp_path):
    base = tmp_path / "runner"
    base.mkdir()
    output, output_fd = runner._create_run_output("run-1", base)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "ordinary.txt").write_text("safe")
    outside = tmp_path / "host-secret.txt"
    outside.write_text("must not be read by release packaging")
    (workspace / "leak.txt").symlink_to(outside)
    try:
        _activate_test_run_output(output, output_fd)
        try:
            runner._create_release_artifacts(workspace)
        except ValueError as exc:
            assert "symlink is not allowed" in str(exc)
        else:
            raise AssertionError("release packaging followed an agent-created symlink")
        assert outside.read_text() == "must not be read by release packaging"
        assert not (output / "release_candidate.zip").exists()
        assert not (output / "release_manifest.json").exists()
    finally:
        _close_test_run_output(output_fd)


def test_release_archive_manifest_hashes_match_descriptor_read_contents(tmp_path):
    import hashlib
    import zipfile

    base = tmp_path / "runner"
    base.mkdir()
    output, output_fd = runner._create_run_output("run-1", base)
    workspace = tmp_path / "workspace"
    nested = workspace / "nested"
    nested.mkdir(parents=True)
    (workspace / "alpha.txt").write_text("alpha evidence")
    (nested / "beta.txt").write_text("beta evidence")
    try:
        _activate_test_run_output(output, output_fd)
        manifest = runner._create_release_artifacts(workspace)
        by_path = {entry["path"]: entry for entry in manifest}
        assert set(by_path) == {"alpha.txt", "nested/beta.txt"}
        assert by_path["alpha.txt"]["sha256"] == hashlib.sha256(b"alpha evidence").hexdigest()
        assert by_path["nested/beta.txt"]["bytes"] == len(b"beta evidence")
        with zipfile.ZipFile(output / "release_candidate.zip") as archive:
            assert archive.read("alpha.txt") == b"alpha evidence"
            assert archive.read("nested/beta.txt") == b"beta evidence"
    finally:
        _close_test_run_output(output_fd)
