import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "select_tests", Path(__file__).resolve().parents[1] / "scripts" / "select_tests.py")
selector = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(selector)


@pytest.fixture
def repo(tmp_path):
    files = {
        "src/pkg/__init__.py": "",
        "src/pkg/low.py": "X = 1\n",
        "src/pkg/high.py": "from .low import X\n",
        "src/pkg/other.py": "Y = 2\n",
        "src/pkg/lonely.py": "Z = 3\n",
        "src/pkg/data.json": "{}",
        "app.py": "from pkg import other\n",
        "tests/test_high.py": "from pkg import high\n",
        "tests/test_app.py": "APP = 'app.py'\n",
        "tests/test_data.py": "NAME = 'data.json'\n",
        "src/pkg/shared.py": "W = 4\n",
        "bench/helper.py": "from pkg import extra\n",
        "src/pkg/extra.py": "V = 5\n",
        "tests/test_bench.py": "import helper\n",
        "tests/api/conftest.py": "from pkg import shared\n",
        "tests/api/test_route.py": "def test_route(client):\n    pass\n",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


@pytest.mark.parametrize("changed, expected", [
    ("src/pkg/low.py", ["tests/test_high.py"]),      # indirect import
    ("src/pkg/other.py", ["tests/test_app.py"]),     # through a file loaded by name
    ("src/pkg/data.json", ["tests/test_data.py"]),   # data file named in a test
    ("tests/test_high.py", ["tests/test_high.py"]),
    ("docs/notes.md", []),
    ("src/pkg/shared.py", ["tests/api/test_route.py"]),  # reached through a conftest fixture
    ("src/pkg/extra.py", ["tests/test_bench.py"]),       # through a bare-name helper import
])
def test_selects_linked_tests(repo, changed, expected):
    assert selector.select([changed], repo)[0] == expected


@pytest.mark.parametrize("changed", [
    "src/pkg/lonely.py",            # nothing tests it
    "src/pkg/deleted.py",
    "src/pkg/__init__.py",
    "requirements.txt",
    "tests/conftest.py",
    ".github/workflows/ci.yml",
    "unknown.cfg",
])
def test_falls_back_to_everything_when_unsure(repo, changed):
    assert selector.select([changed], repo)[0] == [selector.ALL]


def test_one_unsure_file_widens_the_whole_selection(repo):
    assert selector.select(["src/pkg/low.py", "src/pkg/lonely.py"], repo)[0] == [selector.ALL]
