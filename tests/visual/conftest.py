"""Fixtures for visual patent search tests. No real patent drawings are used or committed."""
import pytest

pytest.importorskip("PIL", reason="Pillow is needed for image features")

from visual_synth import write_corpus  # noqa: E402


@pytest.fixture
def synthetic_index(tmp_path):
    from sycophancy_search.visual_index import build_index_from_directory

    drawings, manifest = write_corpus(tmp_path / "corpus")
    index, rejected = build_index_from_directory(drawings, manifest, corpus_name="synthetic shapes",
                                                 approved_by="test owner", created_at="2026-01-01T00:00:00Z")
    assert rejected == []
    return index
