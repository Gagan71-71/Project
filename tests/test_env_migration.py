from dotenv import dotenv_values

from sycophancy_search.env_migration import rename_legacy_proxy_name

OLD, NEW = "SYCO_PUBLIC_EGRESS_PROXY", "PUBLIC_EGRESS_PROXY"
URL = "http://proxy.example:3128"


def _env(tmp_path, text):
    path = tmp_path / ".env"
    path.write_bytes(text.encode())
    return path


def test_old_name_is_renamed_and_other_lines_are_untouched(tmp_path):
    path = _env(tmp_path, f"# note about {OLD}\r\nA=1\r\n{OLD}={URL}\r\nB=2\r\n")
    assert rename_legacy_proxy_name(path) is True
    assert path.read_bytes() == f"# note about {OLD}\r\nA=1\r\n{NEW}={URL}\r\nB=2\r\n".encode()
    assert rename_legacy_proxy_name(path) is False  # second start changes nothing


def test_empty_template_line_does_not_override_the_renamed_value(tmp_path):
    path = _env(tmp_path, f"{OLD}={URL}\n{NEW}=\n")
    assert rename_legacy_proxy_name(path) is True
    assert dotenv_values(path) == {NEW: URL}


def test_a_value_under_the_new_name_wins(tmp_path):
    text = f"{OLD}={URL}\n{NEW}=http://newer.example:8080\n"
    path = _env(tmp_path, text)
    assert rename_legacy_proxy_name(path) is False
    assert path.read_text() == text


def test_nothing_to_rename(tmp_path):
    for text in (f"{OLD}=\n", f"# {OLD}={URL}\n", "A=1\n"):
        path = _env(tmp_path, text)
        assert rename_legacy_proxy_name(path) is False
        assert path.read_text() == text
    assert rename_legacy_proxy_name(tmp_path / "missing.env") is False
