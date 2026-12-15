"""Regression tests for real CodeSearchNet AST retrieval."""
from run_codesearchnet_benchmark import (
    ast_profile, feature_vector, ranking_metrics, row_to_pair, strip_docstrings,
)


def test_ast_profile_extracts_python_structure():
    p = ast_profile("def authorize(x):\n    return gateway.send(x.token)\n")
    assert p["valid"] == 1.0
    assert "authorize" in p["functions"]
    assert "send" in p["calls"]
    assert "token" in p["attrs"]
    assert p["nodes"] > 0


def test_ast_profile_fails_closed_on_invalid_code():
    p = ast_profile("def broken(:")
    assert p["valid"] == 0.0
    assert p["calls"] == set()
    assert p["functions"] == set()


def test_feature_vector_has_fixed_finite_shape():
    features = feature_vector("authorize payment", "def authorize(payment): return payment", 2.5)
    assert len(features) == 11
    assert all(float(x) == float(x) for x in features)


def test_row_to_pair_accepts_supported_code_search_net_fields():
    pair = row_to_pair({
        "sha": "abc", "docstring": "Find user by id",
        "func_code_string": "def find_user(user_id): return db.get(user_id)",
        "repo": "org/repo", "path": "src/users.py",
    })
    assert pair["id"] == "abc"
    assert "Find user" in pair["query"]
    assert "def find_user" in pair["code"]


def test_row_to_pair_rejects_missing_code_or_query():
    assert row_to_pair({"docstring": "Only text"}) is None
    assert row_to_pair({"func_code_string": "def x(): pass"}) is None


def test_ranking_metrics_perfect_result():
    qrels = {"q": {"positive"}}
    ranked = {"q": ["positive", "negative"]}
    result = ranking_metrics(qrels, ranked)
    assert result["ndcg@10"] == 1.0
    assert result["recall@10"] == 1.0
    assert result["mrr@10"] == 1.0


def test_ranking_metrics_missed_positive_is_zero():
    qrels = {"q": {"positive"}}
    ranked = {"q": ["negative"]}
    result = ranking_metrics(qrels, ranked)
    assert result["ndcg@10"] == 0.0
    assert result["recall@10"] == 0.0
    assert result["mrr@10"] == 0.0


def test_ranking_metrics_empty_qrels_are_finite():
    result = ranking_metrics({}, {})
    assert result == {"queries": 0, "ndcg@10": 0.0, "recall@10": 0.0, "mrr@10": 0.0}


def test_load_pairs_falls_back_to_secondary_dataset(monkeypatch):
    import run_codesearchnet_benchmark as benchmark

    calls = []

    class FakeDataset(list):
        def shuffle(self, seed):
            return self

        def select(self, indices):
            return FakeDataset(self[i] for i in indices)

    rows = [
        {"sha": str(i), "docstring": f"Find record {i}",
         "func_code_string": f"def find_record_{i}(): return {i}"}
        for i in range(100)
    ]

    def fake_load_dataset(builder, data_files, split):
        assert builder == "parquet"
        pattern = data_files[split]
        source_id = next(src["id"] for src in benchmark.DATASET_SOURCES
                         if src["files"].format(split=split) == pattern)
        calls.append(source_id)
        if source_id == benchmark.DATASET_IDS[0]:
            raise RuntimeError("mirror unavailable")
        return FakeDataset(rows)

    monkeypatch.setattr(benchmark, "load_dataset", fake_load_dataset)
    pairs = benchmark.load_pairs("train", 100, 42)
    assert len(pairs) == 100
    assert calls == list(benchmark.DATASET_IDS)
    assert benchmark.ACTIVE_DATASET_ID == benchmark.DATASET_IDS[1]


def test_dataset_sources_are_namespaced_parquet_files():
    import run_codesearchnet_benchmark as benchmark

    for source in benchmark.DATASET_SOURCES:
        namespace, _, name = source["id"].partition("/")
        assert namespace and name, source["id"]
        assert source["files"].startswith(f"hf://datasets/{source['id']}")
        assert "{split}" in source["files"]


def test_row_to_pair_reads_official_code_search_net_columns():
    code = (
        "def get_user(user_id):\n"
        '    """Fetch the user record by id."""\n'
        "    return db.get(user_id)\n"
    )
    pair = row_to_pair({
        "repository_name": "org/repo",
        "func_path_in_repository": "src/users.py",
        "func_documentation_string": "Fetch the user record by id.",
        "func_code_string": code,
        "func_code_url": "https://github.com/org/repo/blob/abc/src/users.py#L1-L3",
    })
    assert pair is not None
    assert pair["query"] == "Fetch the user record by id."
    assert pair["id"].endswith("#L1-L3")
    assert pair["repo"] == "org/repo"
    assert pair["path"] == "src/users.py"
    # The query text must not leak into the indexed code document.
    assert "Fetch the user record" not in pair["code"]
    assert "return db.get(user_id)" in pair["code"]


def test_strip_docstrings_removes_multiline_docstrings_and_stays_parseable():
    import ast

    code = (
        "    def area(self, r):\n"
        '        """Compute the area.\n'
        "\n"
        "        Uses pi times r squared.\n"
        '        """\n'
        "        return 3.14 * r * r\n"
    )
    stripped = strip_docstrings(code)
    assert "Compute the area" not in stripped
    assert "pi times" not in stripped
    assert "return 3.14 * r * r" in stripped
    ast.parse(stripped)
    assert ast_profile(stripped)["valid"] == 1.0


def test_strip_docstrings_keeps_docstring_only_function_valid():
    import ast

    stripped = strip_docstrings('def noop():\n    """Do nothing."""\n')
    assert "Do nothing" not in stripped
    ast.parse(stripped)


def test_strip_docstrings_leaves_code_without_docstring_and_invalid_code_unchanged():
    plain = "def add(a, b):\n    return a + b\n"
    assert strip_docstrings(plain) == plain
    broken = "def broken(:\n"
    assert strip_docstrings(broken) == broken
